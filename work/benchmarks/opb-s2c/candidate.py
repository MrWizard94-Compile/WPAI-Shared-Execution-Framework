"""S2c2a: opt-in SEF-context Linux execution candidate.

Not registered in the production backend table. Only reviewed host commands
in the exact scope verified by the qualification harness. No hostile-code
sandbox, same-UID escape guarantee, or autonomous scheduling authority.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import os
from pathlib import Path
import selectors
import subprocess
import sys
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "wpai-exec"))
from execution_backends import BackendRefusalError, ManagedCommandSpec, _validate_job_limits
from execution_core import ExecutionContext, WorkflowBudget
from shared_primitives import utc_now
from probe import Job, GATE, MOUNT, membership, read, verify_unit_identity, require, MIB

ALLOWED_ENV = frozenset({"PATH", "LANG", "LC_ALL", "TZ"})
MAX_STDIN = 2 * MIB
MAX_CAPTURE = 512 * 1024


@dataclass(frozen=True)
class LinuxJobOutcome:
    """Linux-specific evidence; do not substitute Win32 commit/process counters."""
    returncode: int
    stdout: bytes
    stderr: bytes
    stdout_truncated: bool
    stderr_truncated: bool
    stdin_bytes_written: int
    reason: str
    descendant_cleanup_required: bool
    kernel: dict
    verified_tree_cleanup: bool


class _LinuxCandidateSession:
    def __init__(self, scope: Path):
        self._scope = scope
        self._pid = os.getpid()
        self._lock = threading.Lock()
        self._poisoned = False
        self._assert_owner()

    def _assert_owner(self):
        if sys.platform != "linux" or os.geteuid() == 0 or os.getpid() != self._pid:
            raise BackendRefusalError("linux_scope_unavailable", "Non-root Linux scope owner required")
        scope = self._scope
        if scope == MOUNT or MOUNT not in scope.parents or scope.resolve() != scope or not scope.name.endswith(".scope"):
            raise BackendRefusalError("linux_scope_unavailable", "Exact delegated scope required")
        relative = "/" + scope.relative_to(MOUNT).as_posix()
        if membership() != relative + "/supervisor":
            raise BackendRefusalError("linux_scope_unavailable", "Supervisor membership mismatch")
        verify_unit_identity(scope, relative)
        if read(scope / "cgroup.procs") or not {"memory", "pids"} <= set(read(scope / "cgroup.subtree_control").split()):
            raise BackendRefusalError("linux_scope_unavailable", "Delegated scope controller state mismatch")
        if any(child.is_dir() and child.name != "supervisor" for child in scope.iterdir()):
            raise BackendRefusalError("linux_scope_unavailable", "Unretired or foreign job group present")

    @staticmethod
    def _validate(spec):
        if type(spec) is not ManagedCommandSpec:
            raise BackendRefusalError("invalid_command", "Trusted ManagedCommandSpec required")
        _validate_job_limits(spec.max_active_processes, spec.max_job_memory_bytes)
        if not spec.executable.is_file() or not spec.cwd.is_dir():
            raise BackendRefusalError("invalid_command", "Existing absolute executable and cwd required")
        if any(type(k) is not str or k not in ALLOWED_ENV or type(v) is not str or "\0" in v
               for k, v in spec.env.items()):
            raise BackendRefusalError("invalid_env_profile", "Linux candidate accepts only fixed OS environment keys")
        if type(spec.stdin_bytes) is not bytes or len(spec.stdin_bytes) > MAX_STDIN:
            raise BackendRefusalError("invalid_stdin", "Linux candidate input exceeds 2 MiB or is not bytes")
        if type(spec.max_output_bytes) is not int or not 1 <= spec.max_output_bytes <= MAX_CAPTURE:
            raise BackendRefusalError("invalid_capture", "Linux candidate capture must be 1–524288 bytes")
        for name in ("startup_timeout_seconds", "runtime_timeout_seconds", "shutdown_grace_seconds"):
            val = getattr(spec, name)
            if type(val) not in (int, float) or not math.isfinite(val) or not 0 < val <= 30:
                raise BackendRefusalError("invalid_timeout", "Linux candidate time limits must be finite and at most 30 seconds")

    def run(self, ctx: ExecutionContext, spec: ManagedCommandSpec) -> LinuxJobOutcome:
        # Serial candidate ownership, no arbitrary scope selection or production routing.
        if not self._lock.acquire(blocking=False):
            raise BackendRefusalError("linux_scope_busy", "Another managed job owns this scope")
        try:
            if self._poisoned:
                raise BackendRefusalError("linux_cleanup_unresolved", "Session cannot be reused after unresolved cleanup")
            self._assert_owner()
            self._validate(spec)
            return self._run(ctx, spec)
        finally:
            self._lock.release()

    def _launch_args(self, spec, gate_r):
        return ([str(Path(sys.executable).resolve()), "-I", "-S", "-B", "-c", GATE, str(gate_r),
                 str(spec.executable), *spec.args], (gate_r,))

    def _run(self, ctx, spec):
        if (ctx.host_reserve_subprocess is None) != (ctx.host_release_subprocess is None):
            raise BackendRefusalError("invalid_reservation", "Host reservation callbacks must be paired")
        if ctx.is_cancelled() or ctx.remaining_seconds() <= 0:
            raise BackendRefusalError("startup_interrupted", "Request cancelled or expired before reservation")
        step_id = ctx.current_step_id or "_class_b"
        deadline = time.monotonic() + min(spec.runtime_timeout_seconds, ctx.budget.command_deadline_seconds,
                                        ctx.remaining_seconds())
        startup_deadline = min(deadline, time.monotonic() + spec.startup_timeout_seconds)
        grace = min(spec.shutdown_grace_seconds, ctx.budget.cleanup_grace_seconds)
        limit = min(spec.max_output_bytes, ctx.budget.max_capture_bytes)
        ctx.process_tracker.reserve_launch("class_b:" + spec.env_profile_name, max_launches=ctx.budget.max_subprocesses)
        if ctx.host_reserve_subprocess is not None:
            ctx.host_reserve_subprocess()
        ctx.process_tracker.mark_started(step_id)
        job = proc = gate_r = gate_w = selector = None
        verified = False
        attached = False
        reason = "exit"
        descendant_cleanup = False
        written = 0
        streams = {}
        evidence = None
        try:
            selector = selectors.DefaultSelector()
            job = Job(self._scope, spec.max_job_memory_bytes, spec.max_active_processes)
            gate_r, gate_w = os.pipe()
            # Trusted trampoline executes before placement, but cannot exec the
            # workload until the supervisor proves exact membership and caps.
            argv, inherited = self._launch_args(spec, gate_r)
            proc = subprocess.Popen(
                argv, cwd=str(spec.cwd), env=dict(spec.env), stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0,
                pass_fds=inherited, close_fds=True)
            os.close(gate_r)
            gate_r = None
            job.attach(proc.pid)
            attached = True
            for stream, cap in ((proc.stdout, limit), (proc.stderr, min(65536, limit))):
                os.set_blocking(stream.fileno(), False)
                streams[stream] = [bytearray(), False, cap]
                selector.register(stream, selectors.EVENT_READ)
            os.set_blocking(proc.stdin.fileno(), False)
            if spec.stdin_bytes:
                selector.register(proc.stdin, selectors.EVENT_WRITE)
            else:
                proc.stdin.close()
            if ctx.is_cancelled() or ctx.remaining_seconds() <= 0 or time.monotonic() >= startup_deadline:
                raise BackendRefusalError("startup_interrupted", "Expired or cancelled before workload exec")
            os.write(gate_w, b"G")
            os.close(gate_w)
            gate_w = None
            while True:
                if ctx.is_cancelled():
                    reason = "cancelled"
                    break
                if ctx.remaining_seconds() <= 0 or time.monotonic() >= deadline:
                    reason = "timeout"
                    break
                if proc.poll() is not None:
                    descendant_cleanup = job.populated()
                    break
                for key, _ in selector.select(.01):
                    stream = key.fileobj
                    if stream is proc.stdin:
                        try:
                            written += os.write(stream.fileno(), spec.stdin_bytes[written:written + 16384])
                        except BlockingIOError:
                            continue
                        except BrokenPipeError:
                            selector.unregister(stream)
                            stream.close()
                            continue
                        if written == len(spec.stdin_bytes):
                            selector.unregister(stream)
                            stream.close()
                    else:
                        self._read(selector, stream, streams)
        finally:
            try:
                for fd in (gate_r, gate_w):
                    if fd is not None:
                        os.close(fd)
                if proc is not None and not proc.stdin.closed:
                    if selector is not None and proc.stdin in (key.fileobj for key in selector.get_map().values()):
                        selector.unregister(proc.stdin)
                    proc.stdin.close()
                if job is None:
                    # Failed creation may have left a group; never refund
                    # an unproven reservation. No workload has been launched.
                    raise RuntimeError("job creation not verified")
                if job.populated():
                    job.kill()
                if proc is not None:
                    if not attached and proc.poll() is None:
                        proc.kill()
                    proc.wait(timeout=grace)
                job.wait_empty(grace)
                if selector is not None:
                    end = time.monotonic() + grace
                    while selector.get_map():
                        if time.monotonic() >= end:
                            raise RuntimeError("inherited pipe EOF not verified")
                        for key, _ in selector.select(.01):
                            self._read(selector, key.fileobj, streams)
                evidence = job.evidence()
                if evidence["populated"] or evidence["pids_current"] != 0:
                    raise RuntimeError("kernel cleanup evidence inconsistent")
                job.path.rmdir()
                verified = True
            except Exception as exc:
                self._poisoned = True
                raise BackendRefusalError("linux_cleanup_unresolved", "Linux job cleanup was not verified") from exc
            finally:
                if selector is not None:
                    selector.close()
                if proc is not None:
                    for stream in (proc.stdin, proc.stdout, proc.stderr):
                        if stream is not None and not stream.closed:
                            stream.close()
                ctx.process_tracker.mark_terminated(step_id, verified=verified)
                if verified and ctx.host_release_subprocess is not None:
                    ctx.host_release_subprocess()
        return LinuxJobOutcome(proc.returncode, bytes(streams[proc.stdout][0]), bytes(streams[proc.stderr][0]),
                               streams[proc.stdout][1], streams[proc.stderr][1], written, reason,
                               descendant_cleanup, evidence, verified)

    @staticmethod
    def _read(selector, stream, streams):
        try:
            chunk = os.read(stream.fileno(), 16384)
        except BlockingIOError:
            return
        if not chunk:
            selector.unregister(stream)
            return
        sink = streams[stream]
        available = max(0, sink[2] - len(sink[0]))
        sink[0].extend(chunk[:available])
        sink[1] = sink[1] or len(chunk) > available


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
