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

_installed = None
if "--installed-root" in sys.argv:
    _installed = Path(sys.argv[sys.argv.index("--installed-root")+1]).resolve(strict=True)
    sys.path.insert(0, str(_installed))
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "wpai-exec-linux"))
from linux_job import (MOUNT, MIB, Unavailable, read, write, counters, membership,
                       verify_unit_identity, delegated_scope, Job)

GATE = (
    "import os,sys;"
    "fd=int(sys.argv[1]); token=os.read(fd,1); os.close(fd);"
    "token==b'G' or sys.exit(125);"
    "os.execve(sys.argv[2],sys.argv[2:],dict(os.environ))"
)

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
    parser.add_argument("--installed-root", type=Path)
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
        if _installed is not None:
            import linux_job, linux_lifecycle, execution_backends
            for module in (linux_job, linux_lifecycle, execution_backends):
                require(Path(module.__file__).resolve().parent == _installed, "not clean installed module: "+module.__name__)
        result["sef_context_candidate"] = qualify_candidate(scope)
        from owner_loss import qualify_owner_loss
        result["owner_loss_candidate"] = qualify_owner_loss(scope)
        from readonly_boundary import qualify_readonly
        result["readonly_boundary_candidate"] = qualify_readonly(scope)
        if result["readonly_boundary_candidate"]["status"] == "PASS" and args.opb_root is not None:
            from reviewed_graph import qualify_reviewed_graph
            result["reviewed_graph_candidate"] = qualify_reviewed_graph(scope,args.opb_root.resolve(),args.aether_root.resolve())
            if _installed is not None:
                import linux_reviewed
                require(Path(linux_reviewed.__file__).resolve().parent == _installed, "reviewed route not installed")
                result["reviewed_graph_candidate"]["clean_installed_addon"] = True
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
