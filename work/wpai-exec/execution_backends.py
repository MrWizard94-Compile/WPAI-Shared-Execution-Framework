"""Stage 2.5 execution trust boundaries, backend qualification, and Win32 Job Object Class B runner."""

from __future__ import annotations

import ctypes as c
from ctypes import wintypes as w
from dataclasses import dataclass
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from types import MappingProxyType
from typing import Any

from execution_contracts import (
    CONTROL_CLASSIFICATIONS,
    EXCLUDED_TRUST_CLASSES,
    OperationDescriptor,
)


IS_WINDOWS = sys.platform == "win32"
FORCED_JOB_EXIT_CODE = 124
WAIT_OBJECT_0 = 0x00000000
WAIT_TIMEOUT = 0x00000102
DEFAULT_JOB_MEMORY_BYTES = 512 * 1024 * 1024
MIN_JOB_MEMORY_BYTES = 32 * 1024 * 1024
MAX_JOB_ACTIVE_PROCESSES = 64
JOB_LIMIT_FLAGS = 0x2000 | 0x0008 | 0x0200  # kill-on-close, active processes, job-wide commit


class BackendRefusalError(ValueError):
    """Raised when an operation trust class, platform, or required control cannot be satisfied."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _require_windows_job_platform() -> None:
    if not IS_WINDOWS or sys.platform != "win32":
        raise BackendRefusalError(
            "unsupported_platform",
            f"Class B requires the qualified Win32 Job Object backend; platform {sys.platform!r} is unsupported",
        )


@dataclass(frozen=True)
class BackendCapabilities:
    """Explicit backend honesty contract stating enforced vs cooperative vs unavailable controls."""

    backend_id: str
    trust_classes: tuple[str, ...]
    supported_platforms: tuple[str, ...]
    granted_resources: tuple[str, ...]
    withheld_resources: tuple[str, ...]
    control_classifications: MappingProxyType[str, str]
    reservation_semantics: str
    cleanup_verification: str

    def __post_init__(self) -> None:
        for name, level in self.control_classifications.items():
            if level not in CONTROL_CLASSIFICATIONS:
                raise ValueError(f"Unknown control classification {level!r} for {name!r}")

    def supports_current_platform(self) -> bool:
        return sys.platform in self.supported_platforms or "any" in self.supported_platforms

    def public_metadata(self) -> dict[str, Any]:
        return {
            "backend_id": self.backend_id,
            "trust_classes": list(self.trust_classes),
            "supported_platforms": list(self.supported_platforms),
            "granted_resources": list(self.granted_resources),
            "withheld_resources": list(self.withheld_resources),
            "control_classifications": dict(self.control_classifications),
            "reservation_semantics": self.reservation_semantics,
            "cleanup_verification": self.cleanup_verification,
        }


# --- Win32 Job Object supervision for Class B constrained subprocesses ---

if IS_WINDOWS:
    _kernel32 = c.WinDLL("kernel32", use_last_error=True)

    class _IO_COUNTERS(c.Structure):
        _fields_ = [
            ("ReadOperationCount", c.c_ulonglong),
            ("WriteOperationCount", c.c_ulonglong),
            ("OtherOperationCount", c.c_ulonglong),
            ("ReadTransferCount", c.c_ulonglong),
            ("WriteTransferCount", c.c_ulonglong),
            ("OtherTransferCount", c.c_ulonglong),
        ]

    class _JOBOBJECT_BASIC_LIMIT_INFORMATION(c.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", c.c_longlong),
            ("PerJobUserTimeLimit", c.c_longlong),
            ("LimitFlags", w.DWORD),
            ("MinimumWorkingSetSize", c.c_size_t),
            ("MaximumWorkingSetSize", c.c_size_t),
            ("ActiveProcessLimit", w.DWORD),
            ("Affinity", c.c_size_t),
            ("PriorityClass", w.DWORD),
            ("SchedulingClass", w.DWORD),
        ]

    class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(c.Structure):
        _fields_ = [
            ("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
            ("IoInfo", _IO_COUNTERS),
            ("ProcessMemoryLimit", c.c_size_t),
            ("JobMemoryLimit", c.c_size_t),
            ("PeakProcessMemoryUsed", c.c_size_t),
            ("PeakJobMemoryUsed", c.c_size_t),
        ]

    class _JOBOBJECT_BASIC_ACCOUNTING_INFORMATION(c.Structure):
        _fields_ = [
            ("TotalUserTime", c.c_longlong),
            ("TotalKernelTime", c.c_longlong),
            ("ThisPeriodTotalUserTime", c.c_longlong),
            ("ThisPeriodTotalKernelTime", c.c_longlong),
            ("TotalPageFaultCount", w.DWORD),
            ("TotalProcesses", w.DWORD),
            ("ActiveProcesses", w.DWORD),
            ("TotalTerminatedProcesses", w.DWORD),
        ]

    _CreateJobObjectW = _kernel32.CreateJobObjectW
    _CreateJobObjectW.argtypes = [c.c_void_p, w.LPCWSTR]
    _CreateJobObjectW.restype = w.HANDLE

    _SetInformationJobObject = _kernel32.SetInformationJobObject
    _SetInformationJobObject.argtypes = [w.HANDLE, c.c_int, c.c_void_p, w.DWORD]
    _SetInformationJobObject.restype = w.BOOL

    _QueryInformationJobObject = _kernel32.QueryInformationJobObject
    _QueryInformationJobObject.argtypes = [w.HANDLE, c.c_int, c.c_void_p, w.DWORD, c.POINTER(w.DWORD)]
    _QueryInformationJobObject.restype = w.BOOL

    _AssignProcessToJobObject = _kernel32.AssignProcessToJobObject
    _AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    _AssignProcessToJobObject.restype = w.BOOL

    _TerminateJobObject = _kernel32.TerminateJobObject
    _TerminateJobObject.argtypes = [w.HANDLE, w.UINT]
    _TerminateJobObject.restype = w.BOOL

    _WaitForSingleObject = _kernel32.WaitForSingleObject
    _WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
    _WaitForSingleObject.restype = w.DWORD

    _CloseHandle = _kernel32.CloseHandle
    _CloseHandle.argtypes = [w.HANDLE]
    _CloseHandle.restype = w.BOOL


def _validate_job_limits(max_active_processes: int, max_job_memory_bytes: int) -> None:
    if type(max_active_processes) is not int or not 1 <= max_active_processes <= MAX_JOB_ACTIVE_PROCESSES:
        raise BackendRefusalError("invalid_process_limit", "Class B active process limit must be 1–64")
    if (type(max_job_memory_bytes) is not int or not MIN_JOB_MEMORY_BYTES <= max_job_memory_bytes <= DEFAULT_JOB_MEMORY_BYTES
            or max_job_memory_bytes % 4096 != 0):
        raise BackendRefusalError("invalid_job_memory_limit", "Class B job commit limit must be page-aligned, 32–512 MiB")


class _WindowsJobGuard:
    """Win32 Job Object with process-tree ownership and aggregate committed-memory cap."""

    def __init__(self, max_active_processes: int = 8, max_job_memory_bytes: int = DEFAULT_JOB_MEMORY_BYTES) -> None:
        self.handle: int | None = None
        _require_windows_job_platform()
        _validate_job_limits(max_active_processes, max_job_memory_bytes)
        self.max_active_processes = max_active_processes
        self.max_job_memory_bytes = max_job_memory_bytes
        job = _CreateJobObjectW(None, None)
        if not job:
            raise OSError(c.get_last_error(), "CreateJobObjectW failed")
        limits = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        limits.BasicLimitInformation.LimitFlags = JOB_LIMIT_FLAGS
        limits.BasicLimitInformation.ActiveProcessLimit = max_active_processes
        limits.JobMemoryLimit = max_job_memory_bytes
        self.handle = int(job)
        try:
            if not _SetInformationJobObject(job, 9, c.byref(limits), c.sizeof(limits)):
                raise OSError(c.get_last_error(), "SetInformationJobObject failed")
            self.verified_limits()
        except BaseException:
            self.close()
            raise

    def verified_limits(self) -> tuple[int, int, int]:
        """Read back configured caps and kernel-reported peak job commit."""
        handle = self._require_handle()
        info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        ret_len = w.DWORD()
        if not _QueryInformationJobObject(handle, 9, c.byref(info), c.sizeof(info), c.byref(ret_len)):
            raise OSError(c.get_last_error(), "QueryInformationJobObject extended limits failed")
        basic = info.BasicLimitInformation
        if (basic.LimitFlags & JOB_LIMIT_FLAGS != JOB_LIMIT_FLAGS
                or basic.LimitFlags & 0x1800  # no breakaway or silent breakaway
                or int(basic.ActiveProcessLimit) != self.max_active_processes
                or int(info.JobMemoryLimit) != self.max_job_memory_bytes):
            raise OSError("Job Object limit readback differs")
        return (int(basic.ActiveProcessLimit), int(info.JobMemoryLimit), int(info.PeakJobMemoryUsed))

    def _require_handle(self) -> int:
        _require_windows_job_platform()
        if self.handle is None:
            raise BackendRefusalError("job_guard_unavailable", "No owned Win32 Job Object handle")
        return self.handle

    def assign(self, proc_handle: int) -> None:
        handle = self._require_handle()
        if not _AssignProcessToJobObject(handle, proc_handle):
            raise OSError(c.get_last_error(), "AssignProcessToJobObject failed")

    def active_and_total(self) -> tuple[int, int]:
        handle = self._require_handle()
        info = _JOBOBJECT_BASIC_ACCOUNTING_INFORMATION()
        ret_len = w.DWORD()
        if not _QueryInformationJobObject(handle, 1, c.byref(info), c.sizeof(info), c.byref(ret_len)):
            raise OSError(c.get_last_error(), "QueryInformationJobObject failed")
        return (int(info.ActiveProcesses), int(info.TotalProcesses))

    def terminate(self, exit_code: int = FORCED_JOB_EXIT_CODE) -> bool:
        handle = self._require_handle()
        return bool(_TerminateJobObject(handle, exit_code))

    def wait_empty(self, timeout_seconds: float) -> bool:
        self._require_handle()
        deadline = time.monotonic() + max(0.0, timeout_seconds)
        while True:
            active, _ = self.active_and_total()
            if active == 0:
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.005)

    def close(self) -> None:
        if IS_WINDOWS and self.handle is not None:
            h, self.handle = self.handle, None
            _CloseHandle(h)


@dataclass(frozen=True)
class ManagedCommandSpec:
    """Trusted host-constructed specification for a Class B constrained subprocess invocation."""

    executable: Path
    args: tuple[str, ...]
    cwd: Path
    env_profile_name: str
    env: MappingProxyType[str, str]
    stdin_bytes: bytes = b""
    startup_timeout_seconds: float = 2.0
    runtime_timeout_seconds: float = 4.0
    shutdown_grace_seconds: float = 1.0
    max_output_bytes: int = 512 * 1024
    max_active_processes: int = 8
    max_job_memory_bytes: int = DEFAULT_JOB_MEMORY_BYTES

    def __post_init__(self) -> None:
        _validate_job_limits(self.max_active_processes, self.max_job_memory_bytes)
        if not isinstance(self.executable, Path) or not self.executable.is_absolute():
            raise BackendRefusalError("invalid_executable", "Class B executable must be an absolute Path")
        if type(self.args) is not tuple or any(type(a) is not str for a in self.args):
            raise BackendRefusalError("invalid_arguments", "Class B args must be a tuple of strings (no shell)")
        if not isinstance(self.cwd, Path) or not self.cwd.is_absolute():
            raise BackendRefusalError("invalid_cwd", "Class B cwd must be an absolute Path")
        if type(self.env_profile_name) is not str or not self.env_profile_name:
            raise BackendRefusalError("invalid_env_profile", "Class B env_profile_name required")
        if not isinstance(self.env, MappingProxyType):
            object.__setattr__(self, "env", MappingProxyType(dict(self.env)))


@dataclass(frozen=True)
class ManagedProcessOutcome:
    """Structured exit, pipe, and OS Job Object evidence from one Class B subprocess run."""

    returncode: int | None
    stdout: bytes
    stderr: bytes
    stdout_truncated: bool
    stderr_truncated: bool
    timed_out: bool
    cancelled: bool
    job_total_processes: int
    job_final_active_processes: int
    process_handle_signaled: bool
    pipes_closed_cleanly: bool
    verified_tree_cleanup: bool
    env_keys_passed: tuple[str, ...]
    descendant_cleanup_required: bool = False
    job_active_process_limit: int | None = None
    job_memory_limit_bytes: int | None = None
    job_peak_memory_bytes: int | None = None


def _drain_stream_bounded(stream: Any, limit: int, sink: list[bytes], flags: list[bool]) -> None:
    chunks: list[bytes] = []
    total = 0
    truncated = False
    try:
        while chunk := stream.read(16384):
            if total < limit:
                take = chunk[: limit - total]
                chunks.append(take)
                total += len(take)
            if len(chunk) > max(0, limit - (total - len(chunks[-1]) if chunks else 0)):
                truncated = True
            if total >= limit and len(chunk) > 0:
                # Check if extra bytes arrived past limit
                extra = stream.read(16384)
                if extra:
                    truncated = True
                    while stream.read(16384):
                        pass
                break
    except (OSError, ValueError):
        pass
    finally:
        try:
            stream.close()
        except OSError:
            pass
    sink.append(b"".join(chunks))
    flags.append(truncated)


def _feed_stdin(stream: Any, payload: bytes) -> None:
    # A blocked child must not prevent the supervisor from enforcing its deadline.
    try:
        if payload:
            stream.write(payload)
    except (OSError, ValueError):
        pass
    finally:
        try:
            stream.close()
        except (OSError, ValueError):
            pass


def _join_pumps(pumps: list[threading.Thread], grace: float) -> bool:
    deadline = time.monotonic() + grace
    for pump in pumps:
        pump.join(timeout=max(0.0, deadline - time.monotonic()))
    return not any(pump.is_alive() for pump in pumps)


def _retire_after_root_exit(job: _WindowsJobGuard, grace: float) -> bool:
    """Retire a finished root's job without mistaking lagging root accounting for a child.

    A job that has ever admitted another process takes the immediate forced
    cleanup path whenever active processes remain. Only a kernel-reported
    single-process job can wait for natural accounting retirement, bounded by
    the existing shutdown grace. Ambiguous or persistent activity still takes
    the forced path, and the caller must independently verify final emptiness.
    """
    active, total = job.active_and_total()
    if active == 0:
        return False
    if active == 1 and total == 1 and job.wait_empty(grace):
        return False
    job.terminate(FORCED_JOB_EXIT_CODE)
    return True


def run_managed_subprocess(ctx: Any, spec: ManagedCommandSpec) -> ManagedProcessOutcome:
    """Execute a Class B constrained subprocess with OS Job Object ownership, bounded pipes, and verified tree cleanup."""
    # Before touching context, reserving capacity or launching any child.
    _require_windows_job_platform()
    _validate_job_limits(spec.max_active_processes, spec.max_job_memory_bytes)
    step_id = ctx.current_step_id or "_class_b"
    ctx.process_tracker.reserve_launch(
        f"class_b:{spec.env_profile_name}",
        max_launches=ctx.budget.max_subprocesses,
    )
    if ctx.host_reserve_subprocess is not None:
        ctx.host_reserve_subprocess()

    effective_limit = min(spec.max_output_bytes, ctx.budget.max_capture_bytes)
    effective_timeout = min(spec.runtime_timeout_seconds, ctx.budget.command_deadline_seconds, ctx.remaining_seconds())
    if effective_timeout <= 0 or ctx.is_cancelled():
        if ctx.host_release_subprocess is not None:
            ctx.host_release_subprocess()
        return ManagedProcessOutcome(
            returncode=None,
            stdout=b"",
            stderr=b"",
            stdout_truncated=False,
            stderr_truncated=False,
            timed_out=effective_timeout <= 0 and not ctx.is_cancelled(),
            cancelled=ctx.is_cancelled(),
            job_total_processes=0,
            job_final_active_processes=0,
            process_handle_signaled=True,
            pipes_closed_cleanly=True,
            verified_tree_cleanup=True,
            env_keys_passed=tuple(sorted(spec.env.keys())),
        )

    deadline_mono = float(ctx.clock()) + effective_timeout
    grace = max(0.05, spec.shutdown_grace_seconds)
    try:
        job = _WindowsJobGuard(max_active_processes=spec.max_active_processes,
                               max_job_memory_bytes=spec.max_job_memory_bytes)
    except OSError as exc:
        # No process was created. Release only the successfully reserved host slot.
        if ctx.host_release_subprocess is not None:
            ctx.host_release_subprocess()
        raise BackendRefusalError("job_guard_unavailable", "Failed to create configured Win32 Job Object") from exc
    # CREATE_SUSPENDED (0x4) | CREATE_NO_WINDOW: assign before resuming the child.
    creationflags = 0x00000004 | getattr(subprocess, "CREATE_NO_WINDOW", 0)

    proc: subprocess.Popen[bytes] | None = None
    pumps: list[threading.Thread] = []
    owned_streams: list[Any] = []
    ctx.process_tracker.mark_started(step_id)
    verified_cleanup = False
    try:
        try:
            proc = subprocess.Popen(
                [str(spec.executable), *spec.args],
                cwd=str(spec.cwd),
                env=dict(spec.env),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                shell=False,
                creationflags=creationflags,
            )
        except OSError as exc:
            verified_cleanup = True
            raise BackendRefusalError("subprocess_launch_failed", f"Failed to launch approved executable: {exc.strerror or 'os_error'}") from exc

        try:
            job.assign(int(proc._handle))  # type: ignore[attr-defined]
            if ctx.is_cancelled() or min(deadline_mono - float(ctx.clock()), ctx.remaining_seconds()) <= 0:
                raise BackendRefusalError("startup_interrupted", "Managed launch cancelled or expired before resume")
            ntdll = c.WinDLL("ntdll", use_last_error=True)
            nt_resume = ntdll.NtResumeProcess
            nt_resume.argtypes = [w.HANDLE]
            nt_resume.restype = c.c_long
            status = nt_resume(int(proc._handle))  # type: ignore[attr-defined]
            if status != 0:
                raise OSError(f"NtResumeProcess returned {status:#x}")
        except OSError as exc:
            raise BackendRefusalError("job_attachment_failed", "Failed to attach or resume suspended managed process") from exc

        out_sink: list[bytes] = []
        out_trunc: list[bool] = []
        err_sink: list[bytes] = []
        err_trunc: list[bool] = []

        t_out = threading.Thread(
            target=_drain_stream_bounded,
            args=(proc.stdout, effective_limit, out_sink, out_trunc),
            name="sef-classb-stdout",
            daemon=True,
        )
        t_err = threading.Thread(
            target=_drain_stream_bounded,
            args=(proc.stderr, min(65536, effective_limit), err_sink, err_trunc),
            name="sef-classb-stderr",
            daemon=True,
        )
        t_in = threading.Thread(
            target=_feed_stdin,
            args=(proc.stdin, spec.stdin_bytes),
            name="sef-classb-stdin",
            daemon=True,
        )
        for pump, stream in ((t_out, proc.stdout), (t_err, proc.stderr), (t_in, proc.stdin)):
            pump.start()
            pumps.append(pump)
            owned_streams.append(stream)

        timed_out = False
        cancelled = False

        while proc.poll() is None:
            if ctx.is_cancelled():
                cancelled = True
                break
            rem = min(deadline_mono - float(ctx.clock()), ctx.remaining_seconds())
            if rem <= 0:
                timed_out = True
                break
            try:
                proc.wait(timeout=min(rem, 0.02))
            except subprocess.TimeoutExpired:
                continue

        if proc.poll() is None:
            job.terminate(FORCED_JOB_EXIT_CODE)
            try:
                proc.kill()
            except OSError:
                pass

        # The root's exit is not proof of tree exit. Terminate surviving descendants
        # before waiting on inherited pipes. Never wait for their voluntary exit.
        descendant_cleanup_required = False
        if proc.poll() is not None:
            descendant_cleanup_required = _retire_after_root_exit(job, grace)

        wait_res = _WaitForSingleObject(int(proc._handle), int(grace * 1000))  # type: ignore[attr-defined]
        proc_signaled = wait_res == WAIT_OBJECT_0
        if proc_signaled:
            try:
                proc.wait(timeout=0.1)
            except subprocess.TimeoutExpired:
                proc_signaled = False

        job_empty = job.wait_empty(grace)
        final_active, total_procs = job.active_and_total()
        active_limit, memory_limit, peak_memory = job.verified_limits()
        pipes_clean = _join_pumps(pumps, grace)

        verified_cleanup = bool(proc_signaled and job_empty and final_active == 0 and pipes_clean)
        return ManagedProcessOutcome(
            returncode=proc.returncode if proc_signaled else None,
            stdout=out_sink[0] if out_sink else b"",
            stderr=err_sink[0] if err_sink else b"",
            stdout_truncated=out_trunc[0] if out_trunc else False,
            stderr_truncated=err_trunc[0] if err_trunc else False,
            timed_out=timed_out,
            cancelled=cancelled,
            job_total_processes=total_procs,
            job_final_active_processes=final_active,
            process_handle_signaled=proc_signaled,
            pipes_closed_cleanly=pipes_clean,
            verified_tree_cleanup=verified_cleanup,
            env_keys_passed=tuple(sorted(spec.env.keys())),
            descendant_cleanup_required=descendant_cleanup_required,
            job_active_process_limit=active_limit,
            job_memory_limit_bytes=memory_limit,
            job_peak_memory_bytes=peak_memory,
        )
    except BaseException:
        # In particular, a failed assignment leaves a suspended process outside
        # the job. Kill the root independently, then establish both witnesses.
        if proc is not None:
            try:
                job.terminate()
                if proc.poll() is None:
                    proc.kill()
                proc.wait(timeout=grace)
                for stream in (proc.stdin, proc.stdout, proc.stderr):
                    if stream is not None and stream not in owned_streams:
                        stream.close()
                verified_cleanup = job.wait_empty(grace) and _join_pumps(pumps, grace)
            except (OSError, ValueError, subprocess.TimeoutExpired):
                verified_cleanup = False
        raise
    finally:
        job.close()
        ctx.process_tracker.mark_terminated(step_id, verified=verified_cleanup)
        if verified_cleanup and ctx.host_release_subprocess is not None:
            ctx.host_release_subprocess()


class ExecutionBackend:
    """Abstract base for SEF operation execution backends."""

    capabilities: BackendCapabilities

    def execute(self, ctx: Any, descriptor: OperationDescriptor, step_inputs: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError


class TrustedInProcessBackend(ExecutionBackend):
    """Class A backend for reviewed, built-in Python operations sharing ExecutionContext."""

    capabilities = BackendCapabilities(
        backend_id="builtin.class_a_in_process.v1",
        trust_classes=("trusted_builtin_in_process", "class_a_trusted_in_process"),
        supported_platforms=("any",),
        granted_resources=("execution_context", "host_mediated_process_service"),
        withheld_resources=("nested_scheduler", "implicit_write_authority"),
        control_classifications=MappingProxyType({
            "step_concurrency": "enforced_host_mediated",
            "input_output_size": "enforced_host_mediated",
            "subprocess_launch_quota": "enforced_host_mediated",
            "in_process_preemption": "cooperative_operation",
            "step_wall_clock": "observed_not_enforced",
            "memory_hard_cap": "unavailable",
            "filesystem_os_sandbox": "unavailable",
            "network_os_sandbox": "unavailable",
        }),
        reservation_semantics="Held until Python worker thread and any owned subprocesses are observed terminal.",
        cleanup_verification="Thread.is_alive() == False and ProcessLifecycleTracker.step_has_live_processes == False.",
    )

    def execute(self, ctx: Any, descriptor: OperationDescriptor, step_inputs: dict[str, Any]) -> dict[str, Any]:
        return descriptor.handler(ctx, step_inputs)


class ManagedSubprocessBackend(ExecutionBackend):
    """Class B backend executing approved subprocess helpers inside a Windows Job Object boundary."""

    capabilities = BackendCapabilities(
        backend_id="builtin.class_b_managed_subprocess.v1",
        trust_classes=("class_b_constrained_subprocess",),
        supported_platforms=("win32",),
        granted_resources=("approved_executable", "named_env_allowlist", "bounded_pipes", "os_job_tree_guard"),
        withheld_resources=("implicit_shell", "ambient_parent_env", "arbitrary_cwd", "write_authority"),
        control_classifications=MappingProxyType({
            "step_concurrency": "enforced_host_mediated",
            "input_output_size": "enforced_host_mediated",
            "subprocess_launch_quota": "enforced_host_mediated",
            "subprocess_timeout": "hard_enforced_os_or_backend",
            "process_tree_termination": "hard_enforced_os_or_backend",
            "pipe_capture_bound": "enforced_host_mediated",
            "environment_allowlist": "enforced_host_mediated",
            "argument_array_no_shell": "enforced_host_mediated",
            "in_process_preemption": "hard_enforced_os_or_backend",
            "memory_hard_cap": "hard_enforced_os_or_backend",
            "active_process_hard_cap": "hard_enforced_os_or_backend",
        }),
        reservation_semantics="Per managed job: 32–512 MiB aggregate committed memory; 1–64 active processes (default 8); held until verified tree and pump cleanup. Not a machine-wide or RSS cap.",
        cleanup_verification="WaitForSingleObject(proc)==WAIT_OBJECT_0, QueryInformationJobObject.ActiveProcesses==0, and all three pipe pumps terminal.",
    )

    def execute(self, ctx: Any, descriptor: OperationDescriptor, step_inputs: dict[str, Any]) -> dict[str, Any]:
        _require_windows_job_platform()
        return descriptor.handler(ctx, step_inputs)


class BackendRegistry:
    """Authoritative routing table mapping declared trust classes to qualified execution backends."""

    def __init__(self, backends: tuple[ExecutionBackend, ...] | None = None):
        self._by_trust: dict[str, ExecutionBackend] = {}
        self._backends: list[ExecutionBackend] = []
        for backend in backends or (TrustedInProcessBackend(), ManagedSubprocessBackend()):
            self.register(backend)

    def register(self, backend: ExecutionBackend) -> None:
        self._backends.append(backend)
        for trust_class in backend.capabilities.trust_classes:
            self._by_trust[trust_class] = backend

    def resolve(self, trust_class: str) -> ExecutionBackend:
        if trust_class in EXCLUDED_TRUST_CLASSES:
            raise BackendRefusalError(
                "untrusted_code_not_qualified",
                f"Trust class {trust_class!r} (Class C untrusted third-party code) is NO-GO and excluded",
            )
        backend = self._by_trust.get(trust_class)
        if backend is None:
            raise BackendRefusalError("unsupported_trust_class", f"No qualified backend for trust class {trust_class!r}")
        if not backend.capabilities.supports_current_platform():
            raise BackendRefusalError(
                "unsupported_platform",
                f"Backend {backend.capabilities.backend_id!r} is unsupported on {sys.platform!r}",
            )
        return backend

    def catalog(self) -> tuple[dict[str, Any], ...]:
        return tuple(
            b.capabilities.public_metadata()
            for b in sorted(self._backends, key=lambda item: item.capabilities.backend_id)
        )
