"""Qualification-only unrestricted fixed fixture trampoline; not packaged."""
from __future__ import annotations
import sys
from pathlib import Path
import threading
import time
if "--installed-root" not in sys.argv:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "wpai-exec"))
from linux_lifecycle import (_LinuxCandidateSession as _BaseSession, LinuxJobOutcome,
    ManagedCommandSpec, ExecutionContext, WorkflowBudget, BackendRefusalError, utc_now, MAX_STDIN)
from probe import GATE, Job, require, MIB

class _LinuxCandidateSession(_BaseSession):
    def _launch_args(self, spec, gate_r):
        return ([str(Path(sys.executable).resolve()), "-I", "-S", "-B", "-c", GATE, str(gate_r),
                 str(spec.executable), *spec.args], (gate_r,))

def qualify_candidate(scope):
    """Native consumer tests through real SEF specs, budgets and trackers."""
    from dataclasses import replace
    from hashlib import sha256
    from types import MappingProxyType
    from unittest.mock import patch
    import tempfile
    from execution_backends import BackendRegistry

    session = _LinuxCandidateSession(scope)
    results = {}
    with tempfile.TemporaryDirectory(prefix="sef-linux-consumer-") as td:
        cwd = Path(td).resolve()
        def context(event=None, launches=4, capture=16384):
            reservations = []
            ctx = ExecutionContext(
                run_id="s2c2a", workflow_id="wpai.test.linux", workflow_version="1.0.0",
                host_id="test", caller_context={"adapter": "test"},
                budget=WorkflowBudget(deadline_seconds=15, command_deadline_seconds=5,
                                      max_subprocesses=launches, max_capture_bytes=capture),
                clock=time.monotonic, wall_clock=utc_now, external_cancellation=event,
                process_factory=lambda _: None,
                host_reserve_subprocess=lambda: reservations.append("reserve"),
                host_release_subprocess=lambda: reservations.append("release"))
            return ctx, reservations

        def spec(source, **kwargs):
            return ManagedCommandSpec(
                executable=Path(sys.executable).resolve(), args=("-I", "-S", "-B", "-c", source),
                cwd=cwd, env_profile_name="python_isolated_helper",
                env=MappingProxyType({"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}),
                max_job_memory_bytes=64*MIB, **kwargs)

        def clean(ctx, slots):
            require(slots == ["reserve", "release"], "verified slot accounting")
            require(not ctx.process_tracker.has_unverified_work(), "tracker reports unverified work")
            require(ctx.process_tracker.snapshot_counts()["active_processes"] == 0, "active tracker work")
            require(not list(scope.glob("job-*")), "job directory retained")

        def run(name, command, event=None, capture=16384):
            ctx, slots = context(event, capture=capture)
            result = session.run(ctx, command)
            clean(ctx, slots)
            require(result.verified_tree_cleanup, name + ": cleanup")
            results[name] = {"reason": result.reason, "returncode": result.returncode,
                             "stdout_bytes": len(result.stdout), "stdout_sha256": sha256(result.stdout).hexdigest(),
                             "stdout_truncated": result.stdout_truncated, "stdin_written": result.stdin_bytes_written,
                             "descendant_cleanup": result.descendant_cleanup_required,
                             "kernel": result.kernel, "reservation": slots}
            return result

        payload = bytes(range(256)) * 256
        echo = run("binary_roundtrip", spec("import sys; sys.stdout.buffer.write(sys.stdin.buffer.read())",
                                            stdin_bytes=payload), capture=len(payload))
        require(echo.stdout == payload and echo.stdin_bytes_written == len(payload), "binary parity")
        blocked = run("blocked_input_timeout", spec("import time; time.sleep(30)",
                                                     stdin_bytes=b"x"*MAX_STDIN, runtime_timeout_seconds=.6))
        require(blocked.reason == "timeout" and blocked.returncode == -9 and blocked.stdin_bytes_written < MAX_STDIN,
                "blocked input deadline")
        event = threading.Event()
        timer = threading.Timer(.6, event.set)
        timer.start()
        try:
            cancelled = run("blocked_input_cancel", spec("import time; time.sleep(30)",
                                                         stdin_bytes=b"x"*MAX_STDIN), event)
        finally:
            timer.cancel()
            timer.join()
        require(cancelled.reason == "cancelled" and cancelled.returncode == -9, "blocked input cancellation")
        memory = run("memory_denial", spec("x=bytearray(128*1024*1024); print('unexpected')"))
        require(memory.returncode == -9 and memory.kernel["memory_events"]["oom_kill"] > 0, "memory denial")
        tasks = run("task_denial", spec("import os,errno\ntry: os.fork()\nexcept OSError as e: print(e.errno)",
                                       max_active_processes=1))
        require(tasks.returncode == 0 and tasks.kernel["pids_events"]["max"] > 0, "task denial")
        detached = run("descendant_cleanup", spec("import os,time\np=os.fork()\nif p==0:\n os.setsid(); time.sleep(30)\nelse:\n print(p,flush=True)"))
        require(detached.returncode == 0 and detached.descendant_cleanup_required, "descendant retirement")
        flood = run("capture_budget", spec("import sys; sys.stdout.buffer.write(b'x'*131072)"), capture=4096)
        require(len(flood.stdout) == 4096 and flood.stdout_truncated, "context capture ceiling")

        ctx, slots = context()
        witness = cwd / "unexpected"
        with patch.object(Job, "attach", side_effect=OSError("injected attachment failure")):
            try:
                session.run(ctx, spec(f"import pathlib; pathlib.Path({str(witness)!r}).touch()"))
            except OSError as exc:
                require(str(exc) == "injected attachment failure", "attachment error identity")
            else:
                raise AssertionError("failed attachment admitted")
        require(not witness.exists(), "workload executed before admission")
        clean(ctx, slots)
        results["attachment_refusal"] = {"reservation": slots, "workload_executed": False}

        ctx, slots = context(launches=0)
        try:
            session.run(ctx, spec("raise AssertionError('must not execute')"))
        except RuntimeError as exc:
            require(str(exc) == "workflow_subprocess_budget_exceeded", "launch quota")
        else:
            raise AssertionError("launch quota ignored")
        require(not slots and not ctx.process_tracker.has_unverified_work(), "quota refusal effects")
        ctx, slots = context()
        try:
            session.run(ctx, replace(spec("raise AssertionError('must not execute')"),
                                     env=MappingProxyType({"LD_PRELOAD": "/invalid"})))
        except BackendRefusalError as exc:
            require(exc.code == "invalid_env_profile", "environment refusal")
        else:
            raise AssertionError("unsafe environment admitted")
        require(not slots and ctx.process_tracker.snapshot_counts()["total_launches"] == 0, "env refusal effects")
        try:
            BackendRegistry().resolve("class_b_constrained_subprocess")
        except BackendRefusalError as exc:
            require(exc.code == "unsupported_platform", "production denial")
        else:
            raise AssertionError("production Linux admitted")
        results["prelaunch_refusals"] = {"quota": True, "environment": True, "production": True}
    return results
