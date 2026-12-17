"""S2a real Win32 lifecycle controls; not Linux Class B qualification."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from types import MappingProxyType
import unittest
from unittest.mock import Mock, patch

import execution_backends as b
from execution_core import ExecutionContext, WorkflowBudget
from shared_primitives import minimal_process_environment, utc_now


class WindowsLifecycleTests(unittest.TestCase):
    def context(self, cancellation=None):
        self.reservations = []
        return ExecutionContext(
            run_id="s2a", workflow_id="wpai.test.s2a", workflow_version="1.0.0",
            host_id="test", caller_context={"adapter": "test"},
            budget=WorkflowBudget(deadline_seconds=15.0, command_deadline_seconds=5.0),
            clock=time.monotonic, wall_clock=utc_now, external_cancellation=cancellation,
            process_factory=lambda _: None,
            host_reserve_subprocess=lambda: self.reservations.append("reserve"),
            host_release_subprocess=lambda: self.reservations.append("release"),
        )

    def spec(self, root, script, **kwargs):
        return b.ManagedCommandSpec(
            executable=Path(sys.executable).resolve(), args=("-I", "-S", "-B", "-c", script),
            cwd=root, env_profile_name="python_isolated_helper",
            env=MappingProxyType(minimal_process_environment()), **kwargs,
        )

    def assert_clean(self, ctx):
        self.assertEqual(self.reservations, ["reserve", "release"])
        self.assertFalse(ctx.process_tracker.has_unverified_work())
        self.assertEqual(ctx.process_tracker.snapshot_counts()["active_processes"], 0)

    def assert_pid_not_live(self, pid):
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        open_process = kernel.OpenProcess
        open_process.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        open_process.restype = wintypes.HANDLE
        handle = open_process(0x00100000, False, pid)  # SYNCHRONIZE
        if not handle:
            self.assertEqual(ctypes.get_last_error(), 87)  # invalid PID
            return
        try:
            self.assertEqual(b._WaitForSingleObject(handle, 0), b.WAIT_OBJECT_0)
        finally:
            b._CloseHandle(handle)

    def test_root_exit_accounting_lag_is_not_descendant_cleanup(self):
        # Deterministically exercise the accounting race without depending on
        # the timing of Win32 process-handle and Job Object notifications.
        job = Mock(spec=b._WindowsJobGuard)
        job.active_and_total.return_value = (1, 1)
        job.wait_empty.return_value = True
        self.assertFalse(b._retire_after_root_exit(job, 1.0))
        job.wait_empty.assert_called_once_with(1.0)
        job.terminate.assert_not_called()

    def test_root_exit_persistent_or_descendant_activity_forces_cleanup(self):
        for counts in ((1, 1), (1, 2), (2, 2), (1, 0)):
            with self.subTest(counts=counts):
                job = Mock(spec=b._WindowsJobGuard)
                job.active_and_total.return_value = counts
                job.wait_empty.return_value = False
                self.assertTrue(b._retire_after_root_exit(job, 1.0))
                job.terminate.assert_called_once_with(b.FORCED_JOB_EXIT_CODE)
                if counts == (1, 1):
                    job.wait_empty.assert_called_once_with(1.0)
                else:
                    job.wait_empty.assert_not_called()
        job = Mock(spec=b._WindowsJobGuard)
        job.active_and_total.return_value = (0, 2)
        self.assertFalse(b._retire_after_root_exit(job, 1.0))
        job.wait_empty.assert_not_called()
        job.terminate.assert_not_called()

    def test_single_root_real_exit_does_not_report_descendants(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            for _ in range(5):
                ctx = self.context()
                outcome = b.run_managed_subprocess(ctx, self.spec(root, "print('single root', flush=True)"))
                self.assertEqual(outcome.returncode, 0)
                self.assertEqual(outcome.job_total_processes, 1)
                self.assertEqual(outcome.job_final_active_processes, 0)
                self.assertFalse(outcome.descendant_cleanup_required)
                self.assertTrue(outcome.process_handle_signaled)
                self.assertTrue(outcome.pipes_closed_cleanly)
                self.assertTrue(outcome.verified_tree_cleanup)
                self.assert_clean(ctx)

    def test_root_exit_terminates_pipe_holding_descendant(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            witness = root / "descendant.pid"
            script = (
                "import pathlib, subprocess, sys\n"
                "child = subprocess.Popen([sys.executable, '-I', '-S', '-B', '-c', 'import time; time.sleep(30)'])\n"
                f"pathlib.Path({str(witness)!r}).write_text(str(child.pid), encoding='ascii')\n"
                "print('root complete', flush=True)\n"
            )
            ctx = self.context()
            outcome = b.run_managed_subprocess(ctx, self.spec(root, script, runtime_timeout_seconds=4.0))
            self.assertEqual(outcome.returncode, 0)
            self.assertFalse(outcome.timed_out)
            self.assertTrue(outcome.descendant_cleanup_required)
            self.assertGreaterEqual(outcome.job_total_processes, 2)
            self.assertEqual(outcome.job_final_active_processes, 0)
            self.assertTrue(outcome.verified_tree_cleanup)
            self.assertIn(b"root complete", outcome.stdout)
            self.assert_pid_not_live(int(witness.read_text(encoding="ascii")))
            self.assert_clean(ctx)

    def test_blocked_stdin_does_not_defeat_timeout_or_cancellation(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            for cancel in (False, True):
                with self.subTest(cancel=cancel):
                    event = threading.Event()
                    ctx = self.context(event)
                    timer = threading.Timer(0.5, event.set) if cancel else None
                    if timer is not None:
                        timer.start()
                    start = time.monotonic()
                    try:
                        result = b.run_managed_subprocess(ctx, self.spec(
                            root, "import time; time.sleep(30)", stdin_bytes=b"x" * (2 * 1024 * 1024),
                            runtime_timeout_seconds=4.0 if cancel else 0.5,
                        ))
                    finally:
                        if timer is not None:
                            timer.cancel()
                            timer.join()
                    self.assertLess(time.monotonic() - start, 10.0)
                    self.assertEqual(result.cancelled, cancel)
                    self.assertEqual(result.timed_out, not cancel)
                    self.assertTrue(result.verified_tree_cleanup)
                    self.assertTrue(result.pipes_closed_cleanly)
                    self.assert_clean(ctx)

    def test_failed_attachment_never_resumes_child_and_refunds_verified_slot(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            witness = root / "unexpected-execution"
            ctx = self.context()
            script = f"import pathlib; pathlib.Path({str(witness)!r}).touch()"
            with patch.object(b._WindowsJobGuard, "assign", side_effect=OSError("injected attachment failure")):
                with self.assertRaises(b.BackendRefusalError) as err:
                    b.run_managed_subprocess(ctx, self.spec(root, script))
            self.assertEqual(err.exception.code, "job_attachment_failed")
            self.assertFalse(witness.exists())
            self.assert_clean(ctx)

    def test_failed_job_creation_refuses_before_launch_and_refunds_slot(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            ctx = self.context()
            with patch.object(b, "_WindowsJobGuard", side_effect=OSError("injected job failure")), patch.object(subprocess, "Popen") as launch:
                with self.assertRaises(b.BackendRefusalError) as err:
                    b.run_managed_subprocess(ctx, self.spec(root, "raise AssertionError('must not run')"))
                launch.assert_not_called()
            self.assertEqual(err.exception.code, "job_guard_unavailable")
            self.assert_clean(ctx)


    def test_job_commit_limit_denies_large_allocation_and_allows_small_control(self):
        # VirtualAlloc MEM_RESERVE | MEM_COMMIT directly tests the kernel, not
        # a Python allocator heuristic or RSS observation.
        script = (
            "import ctypes as c, sys\n"
            "k=c.WinDLL('kernel32', use_last_error=True)\n"
            "alloc=k.VirtualAlloc; alloc.argtypes=[c.c_void_p,c.c_size_t,c.c_ulong,c.c_ulong]; alloc.restype=c.c_void_p\n"
            "p=alloc(None,int(sys.argv[1]),0x3000,4)\n"
            "print('allocated' if p else 'denied', flush=True)\n"
        )
        from dataclasses import replace
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            for size, expected in ((16, b"allocated"), (96, b"denied")):
                ctx = self.context()
                spec = self.spec(root, script, max_job_memory_bytes=64 * 1024 * 1024)
                result = b.run_managed_subprocess(ctx, replace(spec, args=spec.args + (str(size * 1024 * 1024),)))
                self.assertEqual(result.returncode, 0)
                self.assertEqual(result.stdout.strip(), expected)
                self.assertEqual(result.job_memory_limit_bytes, 64 * 1024 * 1024)
                self.assertEqual(result.job_active_process_limit, 8)
                self.assertGreater(result.job_peak_memory_bytes, 0)
                self.assertTrue(result.verified_tree_cleanup)
                self.assert_clean(ctx)

    def test_job_commit_limit_is_shared_across_processes(self):
        child = (
            "import ctypes as c\n"
            "a=c.WinDLL('kernel32').VirtualAlloc; a.argtypes=[c.c_void_p,c.c_size_t,c.c_ulong,c.c_ulong]; a.restype=c.c_void_p\n"
            "print('allocated' if a(None,48*1024*1024,0x3000,4) else 'denied',flush=True)\n"
        )
        parent = (
            "import ctypes as c, subprocess, sys\n"
            "a=c.WinDLL('kernel32').VirtualAlloc; a.argtypes=[c.c_void_p,c.c_size_t,c.c_ulong,c.c_ulong]; a.restype=c.c_void_p\n"
            "assert a(None,48*1024*1024,0x3000,4), 'parent allocation failed'\n"
            f"result=subprocess.run([sys.executable,'-I','-S','-B','-c',{child!r}],capture_output=True,check=True)\n"
            "print(result.stdout.decode().strip(),flush=True)\n"
        )
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            for cap, expected in ((160, b"allocated"), (80, b"denied")):
                ctx = self.context()
                result = b.run_managed_subprocess(ctx, self.spec(root, parent, max_job_memory_bytes=cap * 1024 * 1024))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.strip(), expected)
                self.assertGreaterEqual(result.job_total_processes, 2)
                self.assertEqual(result.job_memory_limit_bytes, cap * 1024 * 1024)
                self.assertTrue(result.verified_tree_cleanup)
                self.assert_clean(ctx)

    def test_active_process_limit_denies_child_with_positive_control(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td).resolve()
            for limit, expected in ((2, b"allocated"), (1, b"denied")):
                witness = root / f"child-{limit}"
                child = f"import pathlib; pathlib.Path({str(witness)!r}).touch()"
                parent = (
                    "import subprocess,sys\n"
                    "try:\n"
                    f" r=subprocess.run([sys.executable,'-I','-S','-B','-c',{child!r}],capture_output=True)\n"
                    " print('allocated' if r.returncode == 0 else 'denied',flush=True)\n"
                    "except OSError:\n"
                    " print('denied',flush=True)\n"
                )
                ctx = self.context()
                result = b.run_managed_subprocess(ctx, self.spec(root, parent, max_active_processes=limit))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.strip(), expected)
                self.assertEqual(witness.exists(), limit == 2)
                self.assertEqual(result.job_active_process_limit, limit)
                self.assertTrue(result.verified_tree_cleanup)
                self.assert_clean(ctx)


if __name__ == "__main__":
    unittest.main()
