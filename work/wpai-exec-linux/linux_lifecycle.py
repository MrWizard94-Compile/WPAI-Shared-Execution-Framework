"""Private Linux managed lifecycle engine for the reviewed-workload add-on."""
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

from execution_backends import BackendRefusalError, ManagedCommandSpec, _validate_job_limits
from execution_core import ExecutionContext, WorkflowBudget
from shared_primitives import utc_now
from linux_job import Job, MOUNT, membership, read, verify_unit_identity, MIB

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
        raise BackendRefusalError("reviewed_identity_required", "A reviewed native launch binding is required")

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

