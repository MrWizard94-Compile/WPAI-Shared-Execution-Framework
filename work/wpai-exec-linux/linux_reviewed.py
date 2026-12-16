"""Opt-in host-owned reviewed Aether workload interface, not public registry admission.

Host code supplies independently approved hashes and bytes. Data-only callers
cannot create a binding or select executable paths. The trusted host and its
loader/compiler remain in the trust boundary; this is not a hostile-code sandbox.
"""
from __future__ import annotations

from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
import fcntl
from hashlib import sha256
import os
from pathlib import Path
import re
import threading
from types import MappingProxyType

from linux_job import MIB, delegated_scope
from linux_lifecycle import (_LinuxCandidateSession, LinuxJobOutcome, ManagedCommandSpec,
                             ExecutionContext, BackendRefusalError, _validate_job_limits)

SEALS = fcntl.F_SEAL_SEAL | fcntl.F_SEAL_SHRINK | fcntl.F_SEAL_GROW | fcntl.F_SEAL_WRITE
ENV = MappingProxyType({"PATH": "/usr/bin:/bin", "LC_ALL": "C"})


def digest(data):
    return sha256(data).hexdigest()


def refuse(message):
    raise BackendRefusalError("reviewed_identity_required", message)


@dataclass(frozen=True)
class ReviewedAetherBinding:
    operation_id: str
    version: str
    gate_sha256: str
    vm_sha256: str
    artifact_sha256: str
    entry: str
    max_input_bytes: int
    max_output_bytes: int
    max_job_memory_bytes: int = 512*MIB
    max_active_processes: int = 8

    def __post_init__(self):
        for name in ("operation_id", "version", "entry"):
            value = getattr(self, name)
            if type(value) is not str or not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", value):
                refuse("Invalid reviewed binding identity")
        for name in ("gate_sha256", "vm_sha256", "artifact_sha256"):
            value = getattr(self, name)
            if type(value) is not str or not re.fullmatch(r"[0-9a-f]{64}", value):
                refuse("Exact lowercase SHA-256 required")
        if type(self.max_input_bytes) is not int or not 1 <= self.max_input_bytes <= 2*MIB:
            refuse("Invalid reviewed input bound")
        if type(self.max_output_bytes) is not int or not 1 <= self.max_output_bytes <= 512*1024:
            refuse("Invalid reviewed output bound")
        _validate_job_limits(self.max_active_processes, self.max_job_memory_bytes)


@contextmanager
def sealed_file(data, executable=False):
    if type(data) is not bytes or not 0 < len(data) <= 16*MIB:
        refuse("Invalid sealed artifact size")
    fd = os.memfd_create("sef-reviewed", os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING)
    try:
        with os.fdopen(os.dup(fd), "wb") as stream:
            stream.write(data)
        os.fchmod(fd, 0o500 if executable else 0o400)
        fcntl.fcntl(fd, fcntl.F_ADD_SEALS, SEALS)
        if fcntl.fcntl(fd, fcntl.F_GET_SEALS) & SEALS != SEALS:
            refuse("Sealed artifact verification failed")
        os.lseek(fd, 0, os.SEEK_SET)
        if digest(os.pread(fd, len(data), 0)) != digest(data):
            refuse("Sealed artifact digest mismatch")
        yield fd
    finally:
        os.close(fd)


def fd_path(fd):
    return Path(f"/proc/self/fd/{fd}")


class ReviewedLinuxSession(_LinuxCandidateSession):
    """Explicit host binding; single active invocation; no default admission."""
    def __init__(self, scope, cwd, binding, *, gate, vm, artifact):
        if type(binding) is not ReviewedAetherBinding:
            refuse("Host-reviewed binding required")
        for blob, expected in ((gate, binding.gate_sha256), (vm, binding.vm_sha256),
                               (artifact, binding.artifact_sha256)):
            if type(blob) is not bytes or not 0 < len(blob) <= 16*MIB or digest(blob) != expected:
                refuse("Reviewed artifact identity mismatch")
        self._binding = binding
        self._cwd = Path(cwd).resolve(strict=True)
        self._blobs = (gate, vm, artifact)
        self._invocation_lock = threading.Lock()
        self._bound = None
        self._fds = ()
        super().__init__(scope)

    @classmethod
    def from_fresh_delegated_scope(cls, cwd, binding, **blobs):
        # Trusted host bootstrap, not a workflow request or environment-selected path.
        # Verify artifact identities before scope mutation.
        if type(binding) is not ReviewedAetherBinding:
            refuse("Host-reviewed binding required")
        for name in ("gate", "vm", "artifact"):
            data = blobs.get(name)
            if type(data) is not bytes or not 0 < len(data) <= 16*MIB or digest(data) != getattr(binding, name+"_sha256"):
                refuse("Reviewed artifact identity mismatch")
        return cls(delegated_scope(), cwd, binding, **blobs)

    def _launch_args(self, spec, gate_r):
        if spec is not self._bound or self._bound is None or len(self._fds) != 4:
            refuse("Only the internally bound native command is admitted")
        for fd in self._fds:
            if fcntl.fcntl(fd, fcntl.F_GET_SEALS) & SEALS != SEALS:
                refuse("Sealed identity missing")
        return ([str(fd_path(self._fds[0])), str(gate_r), str(spec.executable), *spec.args],
                (gate_r, *self._fds))

    def run(self, ctx, spec):
        # Even an otherwise valid ManagedCommandSpec is not a caller authority.
        refuse("Direct command selection denied")

    def invoke(self, ctx: ExecutionContext, entry: str, packet: bytes) -> LinuxJobOutcome:
        binding = self._binding
        if entry != binding.entry or type(packet) is not bytes or not 1 <= len(packet) <= binding.max_input_bytes:
            refuse("Entry or packet outside reviewed binding")
        if not self._invocation_lock.acquire(blocking=False):
            raise BackendRefusalError("linux_scope_busy", "Reviewed session already owns an invocation")
        try:
            if self._poisoned:
                raise BackendRefusalError("linux_cleanup_unresolved", "Session cannot be reused after unresolved cleanup")
            with ExitStack() as stack:
                gate = stack.enter_context(sealed_file(self._blobs[0], True))
                vm = stack.enter_context(sealed_file(self._blobs[1], True))
                artifact = stack.enter_context(sealed_file(self._blobs[2]))
                input_fd = stack.enter_context(sealed_file(packet))
                self._fds = (gate, vm, artifact, input_fd)
                self._bound = ManagedCommandSpec(
                    executable=fd_path(vm), args=("call", str(fd_path(artifact)), binding.entry, str(fd_path(input_fd))),
                    cwd=self._cwd, env_profile_name="reviewed_aether",
                    env=ENV, startup_timeout_seconds=4, runtime_timeout_seconds=10,
                    shutdown_grace_seconds=2, max_output_bytes=binding.max_output_bytes,
                    max_job_memory_bytes=binding.max_job_memory_bytes,
                    max_active_processes=binding.max_active_processes)
                try:
                    return super().run(ctx, self._bound)
                finally:
                    self._bound = None
                    self._fds = ()
        finally:
            self._invocation_lock.release()
