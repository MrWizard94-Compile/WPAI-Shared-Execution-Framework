"""S2c2b: independent owner-loss and trust-boundary qualification.

Fixed local fixtures only. The external scope owner holds a pidfd for the
disposable supervisor and is the sole owner of job creation/removal.
No automatic restart, privilege changes, or production registry admission.
"""
from __future__ import annotations

import os
from pathlib import Path
import select
import signal
import subprocess
import sys
import time
import tempfile

from probe import Job, GATE, MIB, membership, MOUNT, read, require


def wait_readable(fd, seconds):
    poll = select.poll()
    poll.register(fd, select.POLLIN)
    if not poll.poll(int(seconds * 1000)):
        raise RuntimeError("bounded witness wait expired")


def wait_for(predicate, seconds):
    deadline = time.monotonic() + seconds
    while not predicate():
        if time.monotonic() >= deadline:
            raise RuntimeError("bounded fixture wait expired")
        time.sleep(.01)


# The disposable supervisor inherits only the read end of its launch gate.
# Its sole workload is a fixed Python fixture. The outer watchdog performs
# membership attachment and admission, so supervisor loss cannot leave an
# unknown group or require trusting a PID supplied by the workload.
SUPERVISOR = """
import os, subprocess, sys, time
gate=int(sys.argv[1])
if os.read(gate,1)!=b'G':
    sys.exit(125)
os.close(gate)
child=subprocess.Popen([sys.executable,'-I','-S','-B','-c',sys.argv[2]],
                       stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL,close_fds=True)
child.wait()
"""

def owner_loss_case(scope: Path, phase: str):
    job = Job(scope, 64*MIB, 8)
    proc = owner_fd = gate_r = gate_w = child_fd = None
    verified = False
    try:
        with tempfile.TemporaryDirectory(prefix="sef-owner-loss-") as td:
            witness = Path(td) / "child.pid"
            child = (
                "import os,pathlib,time\n"
                "os.setsid()\n"
                f"pathlib.Path({str(witness)!r}).write_text(str(os.getpid()),encoding='ascii')\n"
                "time.sleep(30)\n"
            )
            gate_r, gate_w = os.pipe()
            proc = subprocess.Popen(
                [sys.executable, "-I", "-S", "-B", "-c", SUPERVISOR, str(gate_r), child],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                env={"PATH":"/usr/bin:/bin","LANG":"C.UTF-8"},
                pass_fds=(gate_r,), close_fds=True)
            os.close(gate_r)
            gate_r = None
            owner_fd = os.pidfd_open(proc.pid)
            if phase != "before_attach":
                job.attach(proc.pid)
            if phase == "after_exec":
                os.write(gate_w,b"G")
                os.close(gate_w)
                gate_w = None
                wait_for(lambda: witness.exists() and bool(witness.read_text().strip()), 3)
                pid = int(witness.read_text())
                require(membership(pid) == "/" + job.path.relative_to(MOUNT).as_posix(),
                        "child membership before owner death")
                child_fd = os.pidfd_open(pid)
            # Actual abrupt SIGKILL, not a simulated exception/finally path.
            signal.pidfd_send_signal(owner_fd, signal.SIGKILL)
            wait_readable(owner_fd, 3)
            proc.wait(timeout=3)
            require(proc.returncode == -signal.SIGKILL, "supervisor kill witness")
            if gate_w is not None:
                os.close(gate_w)
                gate_w = None
            populated_after_death = job.populated()
            if phase == "after_exec":
                require(populated_after_death, "live descendant witness after supervisor loss")
            else:
                require(not witness.exists(), "pre-admission workload executed")
            if job.populated():
                job.kill()
            job.wait_empty(3)
            if child_fd is not None:
                wait_readable(child_fd, 3)
            evidence = job.evidence()
            require(not evidence["populated"] and evidence["pids_current"] == 0, "empty witness")
            job.path.rmdir()
            verified = True
            return {"phase":phase,"supervisor_exit":proc.returncode,
                    "populated_after_owner_death":populated_after_death,
                    "workload_started":witness.exists(),
                    "independent_child_exit":child_fd is not None,
                    "kernel":evidence,"removed":True}
    finally:
        for fd in (gate_r, gate_w):
            if fd is not None:
                os.close(fd)
        try:
            if not verified:
                if proc is not None and proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=3)
                if job.populated():
                    job.kill()
                job.wait_empty(3)
                job.path.rmdir()
        finally:
            for fd in (owner_fd, child_fd):
                if fd is not None:
                    os.close(fd)


def migration_boundary(scope: Path):
    """Measure a same-UID migration to an owned, separately bounded leaf.

    This is a negative control for the isolation claim, not an escape beyond
    the test scope. The destination is another disposable capped job; both
    remain under the watchdog and are killed/retired on every exit path.
    """
    origin = Job(scope,64*MIB,8)
    destination = None
    proc = gate_r = gate_w = child_fd = None
    try:
        destination = Job(scope,64*MIB,8)
        child = (
            "import os,pathlib,sys,time\n"
            f"target=pathlib.Path({str(destination.path / 'cgroup.procs')!r})\n"
            "try:\n"
            " target.write_text(str(os.getpid()),encoding='ascii')\n"
            " print('migrated',flush=True)\n"
            "except OSError as e:\n"
            " print('denied:'+str(e.errno),flush=True)\n"
            "time.sleep(30)\n"
        )
        gate_r,gate_w=os.pipe()
        proc=subprocess.Popen(
            [sys.executable,"-I","-S","-B","-c",GATE,str(gate_r),
             sys.executable,"-I","-S","-B","-c",child],
            env={"PATH":"/usr/bin:/bin","LANG":"C.UTF-8"},
            stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
            pass_fds=(gate_r,),close_fds=True)
        os.close(gate_r)
        gate_r=None
        child_fd=os.pidfd_open(proc.pid)
        origin.attach(proc.pid)
        os.write(gate_w,b"G")
        os.close(gate_w)
        gate_w=None
        wait_readable(proc.stdout.fileno(),3)
        response=proc.stdout.readline(64).decode("ascii").strip()
        actual=membership(proc.pid)
        expected_origin="/"+origin.path.relative_to(MOUNT).as_posix()
        expected_destination="/"+destination.path.relative_to(MOUNT).as_posix()
        migrated=response=="migrated"
        require((migrated and actual==expected_destination) or
                (response.startswith("denied:") and actual==expected_origin),
                "migration observation inconsistent")
        # In particular, do not confuse an empty original cgroup with
        # termination of the known workload identity.
        origin_empty_while_live=not origin.populated()
        require(origin_empty_while_live==migrated and proc.poll() is None,
                "origin emptiness versus live workload witness")
        if origin.populated():
            origin.kill()
        if destination.populated():
            destination.kill()
        wait_readable(child_fd,3)
        proc.wait(timeout=3)
        origin.wait_empty(3)
        destination.wait_empty(3)
        return {"migration_result":response,"same_uid_migration_observed":migrated,
                "origin_empty_while_workload_live":origin_empty_while_live,
                "both_groups_empty":True,"workload_exit":proc.returncode,
                "production_escape_prevention_qualified":False}
    finally:
        for fd in (gate_r,gate_w):
            if fd is not None:
                os.close(fd)
        try:
            for job in (origin,destination):
                if job is not None and job.populated():
                    job.kill()
            if proc is not None:
                if proc.poll() is None:
                    proc.kill()
                proc.wait(timeout=3)
            for job in (origin,destination):
                if job is not None:
                    job.wait_empty(3)
                    job.path.rmdir()
        finally:
            if proc is not None and proc.stdout is not None:
                proc.stdout.close()
            if child_fd is not None:
                os.close(child_fd)


def qualify_owner_loss(scope):
    if not hasattr(os,"pidfd_open") or not hasattr(signal,"pidfd_send_signal"):
        raise RuntimeError("pidfd witness unavailable; owner loss not qualified")
    results={phase:owner_loss_case(scope,phase)
             for phase in ("before_attach","after_attach","after_exec")}
    results["same_uid_boundary"]=migration_boundary(scope)
    require(not list(scope.glob("job-*")),"unretired fault-injection groups")
    return {"cases":results,"outer_watchdog_survived":True,
            "whole_scope_owner_loss_qualified":False,
            "production_admission":False}
