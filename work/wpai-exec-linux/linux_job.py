"""Linux cgroup-v2 host scope and kernel job primitives for reviewed execution."""
from __future__ import annotations

import errno
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid

MOUNT = Path("/sys/fs/cgroup")
MIB = 1024 * 1024


class Unavailable(RuntimeError):
    """Missing host prerequisite: never evidence of qualification."""


def read(path: Path) -> str:
    return path.read_text(encoding="ascii").strip()


def write(path: Path, value: str) -> None:
    with path.open("w", encoding="ascii") as stream:
        stream.write(value)


def counters(path: Path) -> dict[str, int]:
    return {key: int(value) for key, value in
            (line.split() for line in read(path).splitlines())}


def membership(pid: int | str = "self") -> str:
    lines = Path(f"/proc/{pid}/cgroup").read_text(encoding="ascii").splitlines()
    if len(lines) != 1 or not lines[0].startswith("0::/"):
        raise Unavailable("unified cgroup-v2 membership required")
    return lines[0][3:]


def verify_unit_identity(scope: Path, relative: str) -> dict[str, str]:
    """Bind process membership to the user's systemd delegation record."""
    runtime = f"/run/user/{os.geteuid()}"
    try:
        result = subprocess.run(
            ["/usr/bin/systemctl", "--user", "--no-pager", "show",
             "--property=Id,ActiveState,Delegate,ControlGroup", "--", scope.name],
            env={"PATH": "/usr/bin:/bin", "LANG": "C", "XDG_RUNTIME_DIR": runtime,
                 "DBUS_SESSION_BUS_ADDRESS": f"unix:path={runtime}/bus"},
            capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Unavailable(f"systemd identity query unavailable: {type(exc).__name__}") from exc
    if result.returncode:
        raise Unavailable(f"systemd identity query refused (exit {result.returncode})")
    rows = {}
    for line in result.stdout.splitlines():
        key, sep, value = line.partition("=")
        if not sep or key in rows:
            raise Unavailable("invalid systemd identity response")
        rows[key] = value
    expected = {"Id": scope.name, "ActiveState": "active",
                "Delegate": "yes", "ControlGroup": relative}
    if rows != expected:
        mismatches = sorted(key for key, value in expected.items() if rows.get(key) != value)
        raise Unavailable("systemd scope identity/delegation mismatch: " + ", ".join(mismatches or ["unexpected fields"]))
    try:
        marker = os.getxattr(scope, "user.delegate")
    except OSError as exc:
        if exc.errno not in {errno.ENODATA, errno.EOPNOTSUPP, errno.ENOSYS}:
            raise Unavailable(f"delegation marker read failed (errno {exc.errno})") from exc
        rows["marker"] = f"unavailable_errno_{exc.errno}"
    else:
        if marker != b"1":
            raise Unavailable("systemd delegation marker conflicts with manager identity")
        rows["marker"] = "verified"
    return rows


def delegated_scope(evidence: dict | None = None) -> Path:
    """Require actual cgroup2, non-root user, exact fresh delegated scope."""
    if evidence is None:
        evidence = {}
    if sys.platform != "linux" or os.geteuid() == 0:
        raise Unavailable("requires non-root Linux user delegation")
    rows = [line.split(" - ", 1) for line in
            Path("/proc/self/mountinfo").read_text().splitlines()]
    if not any(left.split()[3:5] == ["/", str(MOUNT)]
               and right.split()[0] == "cgroup2"
               and "rw" in left.split()[5].split(",") for left, right in rows):
        raise Unavailable("writable unified cgroup2 mount unavailable")
    relative = membership()
    scope = (MOUNT / relative.lstrip("/")).resolve()
    if scope == MOUNT or MOUNT not in scope.parents or not scope.name.endswith(".scope"):
        raise Unavailable("must run in a fresh explicitly delegated scope")
    evidence["unit"] = verify_unit_identity(scope, relative)
    check = "cgroup.type"
    try:
        if read(scope / check) != "domain":
            raise Unavailable("domain cgroup required")
        check = "cgroup.procs"
        members = set(read(scope / check).split())
        evidence["initial_member_count"] = len(members)
        if members != {str(os.getpid())}:
            raise Unavailable("scope is not exclusively owned by this probe")
        check = "child directory inventory"
        if any(path.is_dir() for path in scope.iterdir()):
            raise Unavailable("scope already contains children")
        check = "cgroup.controllers"
        controllers = set(read(scope / check).split())
        evidence["available_controllers"] = sorted(controllers)
        if not {"memory", "pids"} <= controllers:
            raise Unavailable("memory and pids controllers not delegated")
        for check in ("cgroup.procs", "cgroup.subtree_control"):
            if not os.access(scope / check, os.W_OK):
                raise Unavailable("delegated scope does not grant write access to " + check)
        if not os.access(scope, os.W_OK | os.X_OK):
            raise Unavailable("delegated scope does not grant child creation")
    except OSError as exc:
        raise Unavailable(f"scope prerequisite {check} failed (errno {exc.errno})") from exc
    # Only mutate this dedicated transient scope. Systemd retires the scope
    # after the probe exits; do not alter parent/global controller settings.
    supervisor = scope / "supervisor"
    check = "create supervisor leaf"
    try:
        supervisor.mkdir()
        check = "move supervisor"
        write(supervisor / "cgroup.procs", str(os.getpid()))
        if membership() != relative + "/supervisor" or read(scope / "cgroup.procs"):
            raise Unavailable("supervisor leaf membership was not established")
        check = "enable memory and pids controllers"
        write(scope / "cgroup.subtree_control", "+memory +pids")
        check = "controller readback"
        enabled = set(read(scope / "cgroup.subtree_control").split())
        evidence["enabled_controllers"] = sorted(enabled)
        if not {"memory", "pids"} <= enabled:
            raise Unavailable("controller enablement not established")
    except OSError as exc:
        raise Unavailable(f"{check} failed (errno {exc.errno})") from exc
    return scope


class Job:
    def __init__(self, scope: Path, memory: int, tasks: int):
        if type(memory) is not int or not 32*MIB <= memory <= 512*MIB or memory % 4096:
            raise ValueError("invalid memory limit")
        if type(tasks) is not int or not 1 <= tasks <= 64:
            raise ValueError("invalid task limit")
        self.path = scope / ("job-" + uuid.uuid4().hex)
        self.memory, self.tasks = memory, tasks
        self.path.mkdir()
        try:
            for key, value in (("memory.max", memory), ("memory.swap.max", 0),
                               ("memory.oom.group", 1), ("pids.max", tasks)):
                write(self.path / key, str(value))
            if not (self.path / "cgroup.kill").exists():
                raise Unavailable("cgroup.kill unavailable")
            self.verify_limits()
            if self.populated():
                raise RuntimeError("new job unexpectedly populated")
        except BaseException:
            self.path.rmdir()
            raise

    def verify_limits(self):
        for key, expected in (("memory.max", self.memory), ("memory.swap.max", 0),
                              ("memory.oom.group", 1), ("pids.max", self.tasks)):
            if read(self.path / key) != str(expected):
                raise RuntimeError("kernel limit readback mismatch: " + key)

    def populated(self) -> bool:
        return counters(self.path / "cgroup.events")["populated"] != 0

    def attach(self, pid: int):
        write(self.path / "cgroup.procs", str(pid))
        if membership(pid) != "/" + self.path.relative_to(MOUNT).as_posix():
            raise RuntimeError("process membership mismatch")
        if set(read(self.path / "cgroup.procs").split()) != {str(pid)}:
            raise RuntimeError("unexpected initial job membership")
        self.verify_limits()

    def kill(self):
        write(self.path / "cgroup.kill", "1")

    def wait_empty(self, seconds: float):
        deadline = time.monotonic() + seconds
        while self.populated():
            if time.monotonic() >= deadline:
                raise RuntimeError("unresolved cgroup population")
            time.sleep(.01)
        if read(self.path / "cgroup.procs") or int(read(self.path / "pids.current")) != 0:
            raise RuntimeError("inconsistent empty cgroup evidence")

    def evidence(self):
        self.verify_limits()
        return {"memory_max": self.memory, "tasks_max": self.tasks,
                "memory_events": counters(self.path / "memory.events"),
                "pids_events": counters(self.path / "pids.events"),
                "memory_peak": int(read(self.path / "memory.peak")),
                "populated": self.populated(),
                "pids_current": int(read(self.path / "pids.current"))}

