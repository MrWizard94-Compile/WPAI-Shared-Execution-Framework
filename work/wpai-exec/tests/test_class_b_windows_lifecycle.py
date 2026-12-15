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
from unittest.mock import patch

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


if __name__ == "__main__":
    unittest.main()
