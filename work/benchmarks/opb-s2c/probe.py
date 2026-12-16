"""S2c1 Linux cgroup-v2 qualification harness, not a registered SEF backend.

Only fixed, reviewed fixtures in a fresh explicitly delegated user scope.
No privilege elevation, process-group fallback, or untrusted-code claim.
"""
from __future__ import annotations

import argparse
import errno
import json
import os
from pathlib import Path
import selectors
import subprocess
import sys
import threading
import time
import uuid

MOUNT = Path("/sys/fs/cgroup")
MIB = 1024 * 1024
GATE = (
    "import os,sys;"
    "fd=int(sys.argv[1]); token=os.read(fd,1); os.close(fd);"
    "token==b'G' or sys.exit(125);"
    "os.execve(sys.argv[2],sys.argv[2:],dict(os.environ))"
)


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


def run_fixture(scope: Path, source: str, *, memory=64*MIB, tasks=8,
                timeout=3.0, cancellation=None, reject_attachment=False):
    """Run reviewed Python fixture after membership readback; bound capture.
    
    The trusted Python trampoline starts outside the job and waits on a pipe.
    Its pre-attachment interpreter allocations are NOT covered by the job.
    Only the workload exec and subsequent allocations are qualified here.
    """
    job = Job(scope, memory, tasks)
    proc = None
    attached = False
    gate_r = gate_w = None
    outcome = None
    streams = {}
    selector = selectors.DefaultSelector()
    deadline = time.monotonic() + timeout
    try:
        gate_r, gate_w = os.pipe()
        executable = str(Path(sys.executable).resolve())
        # No inherited LD/PYTHON variables or credentials; fixed fixture only.
        env = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}
        proc = subprocess.Popen(
            [executable, "-I", "-S", "-B", "-c", GATE, str(gate_r),
             executable, "-I", "-S", "-B", "-c", source],
            env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, pass_fds=(gate_r,), close_fds=True)
        os.close(gate_r)
        gate_r = None
        if reject_attachment:
            raise RuntimeError("injected pre-attachment failure")
        job.attach(proc.pid)
        attached = True
        if time.monotonic() >= deadline or (cancellation and cancellation.is_set()):
            raise RuntimeError("expired before workload admission")
        os.write(gate_w, b"G")
        os.close(gate_w)
        gate_w = None
        for stream in (proc.stdout, proc.stderr):
            os.set_blocking(stream.fileno(), False)
            selector.register(stream, selectors.EVENT_READ)
            streams[stream] = [bytearray(), False]
        reason = "exit"
        descendant_cleanup = False
        while True:
            if cancellation and cancellation.is_set():
                reason = "cancelled"
                break
            if time.monotonic() >= deadline:
                reason = "timeout"
                break
            if proc.poll() is not None:
                descendant_cleanup = job.populated()
                break
            for key, _ in selector.select(.01):
                drain(selector, key.fileobj, streams)
        # Even a normally exited root can leave detached descendants.
        if job.populated():
            job.kill()
        proc.wait(timeout=3)
        job.wait_empty(3)
        drain_deadline = time.monotonic() + 2
        while selector.get_map():
            if time.monotonic() >= drain_deadline:
                raise RuntimeError("unresolved inherited pipes")
            for key, _ in selector.select(.01):
                drain(selector, key.fileobj, streams)
        evidence = job.evidence()
        outcome = {"reason": reason, "returncode": proc.returncode,
                   "stdout": streams[proc.stdout][0].decode("utf-8", "replace"),
                   "stderr": streams[proc.stderr][0].decode("utf-8", "replace"),
                   "stdout_truncated": streams[proc.stdout][1],
                   "stderr_truncated": streams[proc.stderr][1],
                   "descendant_cleanup": descendant_cleanup, **evidence}
    finally:
        # Close the gate first. An unattached trampoline cannot exec.
        for fd in (gate_r, gate_w):
            if fd is not None:
                os.close(fd)
        try:
            if job.populated():
                job.kill()
            if proc is not None:
                if not attached and proc.poll() is None:
                    proc.kill()
                proc.wait(timeout=3)
            job.wait_empty(3)
            job.path.rmdir()
        finally:
            selector.close()
            if proc is not None:
                for stream in (proc.stdout, proc.stderr):
                    if stream is not None:
                        stream.close()
    if outcome is None:
        raise RuntimeError("missing outcome")
    return outcome


def drain(selector, stream, streams):
    try:
        chunk = os.read(stream.fileno(), 16384)
    except BlockingIOError:
        return
    if not chunk:
        selector.unregister(stream)
        return
    sink = streams[stream]
    available = max(0, 16384 - len(sink[0]))
    sink[0].extend(chunk[:available])
    sink[1] = sink[1] or len(chunk) > available


def require(condition, label):
    if not condition:
        raise AssertionError(label)


def qualify(scope: Path):
    results = {}
    def case(name, source, **options):
        result = run_fixture(scope, source, **options)
        require(not result["populated"] and result["pids_current"] == 0, name + ": cleanup")
        results[name] = result
        return result

    small = case("memory_positive", "x=bytearray(8*1024*1024); print(len(x))")
    require(small["returncode"] == 0 and small["stdout"].strip() == str(8*MIB), "small memory")
    big = case("memory_denial", "x=bytearray(128*1024*1024); print('unexpected')")
    require(big["returncode"] == -9 and big["memory_events"]["oom_kill"] > 0, "kernel OOM")
    fork = "import os; p=os.fork(); os._exit(0) if p==0 else os.waitpid(p,0); print('forked')"
    positive = case("tasks_positive", fork, tasks=2)
    require(positive["returncode"] == 0 and "forked" in positive["stdout"], "fork positive")
    denied = case("tasks_denial", "import os,errno\ntry: os.fork()\nexcept OSError as e: print(e.errno)\n", tasks=1)
    require(denied["returncode"] == 0 and denied["stdout"].strip() == str(errno.EAGAIN)
            and denied["pids_events"]["max"] > 0, "kernel task denial")
    detached = case("detached_child", "import os,time\np=os.fork()\nif p==0:\n os.setsid(); time.sleep(30)\nelse:\n print(p,flush=True)\n")
    require(detached["returncode"] == 0 and detached["descendant_cleanup"], "detached cleanup")
    timed = case("timeout", "import time; time.sleep(30)", timeout=.5)
    require(timed["reason"] == "timeout" and timed["returncode"] == -9, "timeout")
    event = threading.Event()
    timer = threading.Timer(.5, event.set)
    timer.start()
    try:
        cancelled = case("cancel", "import time; time.sleep(30)", cancellation=event)
    finally:
        timer.cancel()
        timer.join()
    require(cancelled["reason"] == "cancelled" and cancelled["returncode"] == -9, "cancel")
    flood = case("bounded_output", "import sys; sys.stdout.buffer.write(b'x'*131072)")
    require(flood["returncode"] == 0 and flood["stdout_truncated"] and len(flood["stdout"]) == 16384, "capture")
    try:
        run_fixture(scope, "raise AssertionError('must not execute')", reject_attachment=True)
    except RuntimeError as exc:
        require(str(exc) == "injected pre-attachment failure", "attachment refusal")
    else:
        raise AssertionError("attachment failure accepted")
    require(not list(scope.glob("job-*")), "job directories retained")
    return {"status": "PASS", "cases": results, "attachment_refusal": True,
            "production_admission": False}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--opb-root", type=Path)
    parser.add_argument("--aether-root", type=Path)
    args = parser.parse_args()
    if (args.opb_root is None) != (args.aether_root is None):
        parser.error("both pinned source roots are required together")
    evidence = {"platform": sys.platform, "python": sys.version.split()[0]}
    if sys.platform == "linux":
        evidence["kernel_release"] = os.uname().release
        evidence["effective_uid"] = os.geteuid()
    try:
        scope = delegated_scope(evidence)
        result = qualify(scope)
        from candidate import qualify_candidate
        result["sef_context_candidate"] = qualify_candidate(scope)
        from owner_loss import qualify_owner_loss
        result["owner_loss_candidate"] = qualify_owner_loss(scope)
        from readonly_boundary import qualify_readonly
        result["readonly_boundary_candidate"] = qualify_readonly(scope)
        if result["readonly_boundary_candidate"]["status"] == "PASS" and args.opb_root is not None:
            from reviewed_graph import qualify_reviewed_graph
            result["reviewed_graph_candidate"] = qualify_reviewed_graph(scope,args.opb_root.resolve(),args.aether_root.resolve())
        else:
            result["reviewed_graph_candidate"] = {"status":"OPEN","reason":"read-only boundary or pinned source roots unavailable","production_admission":False}
    except Unavailable as exc:
        result = {"status": "OPEN", "reason": str(exc), "production_admission": False}
    result["host_evidence"] = evidence
    args.report.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(result, sort_keys=True))
    return 0 if result["status"] == "PASS" else 77


if __name__ == "__main__":
    raise SystemExit(main())
