"""S2c3a native read-only confinement fixtures; no production admission."""
from __future__ import annotations

import errno
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from probe import Job, MIB, MOUNT, membership, require

ENV = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}


def run_gate(scope, launcher, source, *, admit=True):
    job = Job(scope, 64*MIB, 8)
    proc = gate_r = gate_w = None
    try:
        gate_r, gate_w = os.pipe()
        proc = subprocess.Popen(
            [str(launcher), str(gate_r), str(Path(sys.executable).resolve()),
             "-I", "-S", "-B", "-c", source],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env=ENV, pass_fds=(gate_r,), close_fds=True)
        os.close(gate_r)
        gate_r = None
        job.attach(proc.pid)
        if admit:
            os.write(gate_w, b"G")
        os.close(gate_w)
        gate_w = None
        out, err = proc.communicate(timeout=5)
        require(len(out) <= 16384 and len(err) <= 16384, "fixed fixture output bound")
        job.wait_empty(3)
        evidence = job.evidence()
        require(not evidence["populated"] and evidence["pids_current"] == 0, "empty witness")
        return {"returncode": proc.returncode, "stdout": out.decode("utf-8"),
                "stderr": err.decode("utf-8"), "kernel": evidence}
    finally:
        for fd in (gate_r, gate_w):
            if fd is not None:
                os.close(fd)
        try:
            if job.populated():
                job.kill()
            if proc is not None and proc.poll() is None:
                proc.kill()
                proc.wait(timeout=3)
            job.wait_empty(3)
            job.path.rmdir()
        finally:
            if proc is not None:
                for stream in (proc.stdout, proc.stderr):
                    if stream is not None:
                        stream.close()


def qualify_readonly(scope):
    """Record PASS only for the narrow tested mutation boundary."""
    with tempfile.TemporaryDirectory(prefix="sef-readonly-") as td:
        root = Path(td).resolve()
        launcher = root / "readonly-gate"
        source = Path(__file__).with_name("readonly_gate.c").resolve()
        subprocess.run(["/usr/bin/cc", "-std=c11", "-O2", "-Wall", "-Wextra",
                        "-Werror", str(source), "-o", str(launcher)],
                       check=True, timeout=30, env=ENV)
        availability = subprocess.run([str(launcher), "-p"], env=ENV,
                                      capture_output=True, timeout=5)
        if availability.returncode == 77:
            return {"status": "OPEN", "reason": availability.stderr.decode("utf-8")[:500],
                    "production_admission": False}
        require(availability.returncode == 0, "Landlock setup probe")
        target = Job(scope, 64*MIB, 8)
        try:
            existing = root / "existing"
            existing.write_bytes(b"unchanged")
            absent = root / "absent"
            # All attempts are confined to disposable paths owned by this test.
            # Even an unexpected successful migration remains in a capped job.
            script = (
                "import errno,json,os,pathlib\n"
                f"existing=pathlib.Path({str(existing)!r})\n"
                f"absent=pathlib.Path({str(absent)!r})\n"
                f"target=pathlib.Path({str(target.path / 'cgroup.procs')!r})\n"
                f"limit=pathlib.Path({str(target.path / 'memory.max')!r})\n"
                "results={}\n"
                "for name,action in (('regular_write',lambda:existing.write_bytes(b'changed')),"
                "('create',lambda:absent.touch()),('truncate',lambda:os.truncate(existing,0)),"
                "('cgroup_migration',lambda:target.write_text(str(os.getpid()))),"
                "('cgroup_limit_write',lambda:limit.write_text('67108864'))):\n"
                " try: action(); results[name]='allowed'\n"
                " except OSError as e: results[name]=e.errno\n"
                "results['read']=existing.read_bytes().decode()\n"
                "results['computation']=sum(i*i for i in range(1000))\n"
                "print(json.dumps(results),flush=True)\n"
            )
            trial = run_gate(scope, launcher, script)
            require(trial["returncode"] == 0, "restricted computation exit")
            observed = json.loads(trial["stdout"])
            checks = ("regular_write", "create", "truncate", "cgroup_migration", "cgroup_limit_write")
            all_denied = all(observed[name] == errno.EACCES for name in checks)
            if all_denied:
                require(observed["read"] == "unchanged" and existing.read_bytes() == b"unchanged"
                        and not absent.exists(), "independent filesystem witness")
                require(not target.populated(), "migration destination empty")
            require(observed["computation"] == 332833500, "computation parity")
            # A second exec through a child must inherit the restriction.
            inherit = ("import subprocess,sys\n"
                       f"p=subprocess.run([sys.executable,'-I','-S','-B','-c',{script!r}],capture_output=True,check=True)\n"
                       "print(p.stdout.decode().strip())\n")
            child = run_gate(scope, launcher, inherit)
            require(child["returncode"] == 0, "descendant execution")
            child_observed = json.loads(child["stdout"])
            child_denied = all(child_observed[name] == errno.EACCES for name in checks)
            refusal = run_gate(scope, launcher, "print('unexpected execution')", admit=False)
            require(refusal["returncode"] == 125 and not refusal["stdout"], "unreleased gate")
            target.verify_limits()
            target.wait_empty(3)
            return {"status": "PASS" if all_denied and child_denied else "OPEN",
                    "observed": observed, "descendant_observed": child_observed,
                    "parent_kernel": trial["kernel"], "child_kernel": child["kernel"],
                    "pre_admission_refusal": True,
                    "production_admission": False,
                    "complete_sandbox_qualified": False}
        finally:
            if target.populated():
                target.kill()
            target.wait_empty(3)
            target.path.rmdir()
