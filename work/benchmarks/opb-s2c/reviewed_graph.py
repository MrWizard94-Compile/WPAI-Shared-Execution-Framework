"""S2c3b: reviewed OPB graph workload using sealed Linux artifacts.

Qualification-only route, not a general shell or production registry backend.
Build from exact OPB/Aether source identities outside the read-only job.
The managed job receives only sealed files and bounded standard streams.
"""
from __future__ import annotations

from hashlib import sha256
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from candidate import ExecutionContext, WorkflowBudget, BackendRefusalError, utc_now
from linux_reviewed import ReviewedAetherBinding, ReviewedLinuxSession
from probe import require, MIB

OPB_SHA = "6ce7124e922831e841533d1cae693ba8a723b01e"
AETHER_SHA = "a8d9ec541bdff26c697c367536490dfbc7afc8b2"
ENV = {"PATH": "/usr/bin:/bin", "LC_ALL": "C"}


def digest(data):
    return sha256(data).hexdigest()


def verify_checkout(root, expected):
    root = root.resolve(strict=True)
    actual = subprocess.check_output(["/usr/bin/git", "-C", str(root), "rev-parse", "HEAD"],
                                     env=ENV, timeout=10).decode().strip()
    require(actual == expected, "source revision mismatch")
    status = subprocess.check_output(["/usr/bin/git", "-C", str(root), "status", "--porcelain", "--untracked-files=all"],
                                     env=ENV, timeout=10)
    require(not status, "source checkout dirty")


class _SealedGraphSession:
    def __init__(self, scope, cwd, gate, vm, artifact):
        self.calls = []
        binding = ReviewedAetherBinding("wpai.opb.network","1.0.0",digest(gate),digest(vm),
                                        "2f90a6ffe45b9c5e7f963646ed8402c47037caf29066f83ea0917f3e86b77ba6",
                                        "network",218,256)
        self.session = ReviewedLinuxSession(scope,cwd,binding,gate=gate,vm=vm,artifact=artifact)
        # Substituted bytes must refuse before reaching any scope operation.
        for key, bad in (("gate",gate+b"x"),("vm",vm+b"x"),("artifact",artifact+b"x")):
            blobs={"gate":gate,"vm":vm,"artifact":artifact}
            blobs[key]=bad
            try:
                ReviewedLinuxSession(scope,cwd,binding,**blobs)
            except BackendRefusalError as exc:
                require(exc.code=="reviewed_identity_required","identity refusal")
            else:
                raise AssertionError("substituted bytes admitted")

    def run(self,ctx,spec):
        return self.session.run(ctx,spec)

    def native(self,entry,packet):
        if type(packet) is not bytes or not 163<=len(packet)<=218:
            raise BackendRefusalError("reviewed_identity_required","Invalid OPB packet shape")
        slots=[]
        ctx=ExecutionContext(
            run_id="s2c4",workflow_id="wpai.opb.reviewed.graph",workflow_version="1.0.0",
            host_id="test",caller_context={"adapter":"test"},
            budget=WorkflowBudget(deadline_seconds=20,command_deadline_seconds=10,
                                  max_subprocesses=1,max_capture_bytes=4096),
            clock=time.monotonic,wall_clock=utc_now,external_cancellation=None,
            process_factory=lambda _:None,
            host_reserve_subprocess=lambda:slots.append("reserve"),
            host_release_subprocess=lambda:slots.append("release"))
        result=self.session.invoke(ctx,entry,packet)
        require(result.reason=="exit" and result.returncode==0 and not result.stderr,"native graph execution")
        require(1<=len(result.stdout)<=256 and not result.stdout_truncated,"native response bound")
        require(result.verified_tree_cleanup and slots==["reserve","release"]
                and not ctx.process_tracker.has_unverified_work(),"verified accounting")
        self.calls.append({"entry":entry,"input_sha256":digest(packet),"output_sha256":digest(result.stdout),
                           "output_bytes":len(result.stdout),"reservation":slots,"kernel":result.kernel})
        return result.stdout


def qualify_reviewed_graph(scope, opb_root, aether_root):
    verify_checkout(opb_root, OPB_SHA)
    verify_checkout(aether_root, AETHER_SHA)
    sys.path.insert(0, str(opb_root.resolve()/"orchestration"))
    try:
        from persistent import compile_guest, Guest
        from graph_trial import workload, reference
        from configure import GRAPHS, describe, execute
        with tempfile.TemporaryDirectory(prefix="sef-reviewed-graph-") as td:
            work = Path(td).resolve()
            build = compile_guest(aether_root, work, "network")
            launcher = work/"readonly-gate"
            subprocess.run(["/usr/bin/cc","-std=c11","-O2","-Wall","-Wextra","-Werror",
                            str(Path(__file__).with_name("readonly_gate.c").resolve()),"-o",str(launcher)],
                           env=ENV,timeout=30,check=True)
            gate, vm, artifact = (launcher.read_bytes(),(work/"vm").read_bytes(),(work/"extended.aeth").read_bytes())
            session = _SealedGraphSession(scope,work,gate,vm,artifact)
            legacy = Guest(work)
            rows = []
            # Two deterministic development goals, each of the three existing
            # OPB graphs, plus one task-budget and one grant-denial control.
            for index, (_,goal,rules,_) in enumerate(workload(True)):
                if index == 2:
                    break
                for name,tasks in GRAPHS.items():
                    desc = describe(tasks)
                    expected = reference(goal,rules,tasks)
                    conventional_vm = execute(legacy,goal,rules,desc,allow_search=True)
                    actual = execute(session,goal,rules,desc,allow_search=True)
                    require(actual == expected == conventional_vm, "OPB graph parity: "+name)
                    rows.append({"goal":index,"graph":name,"result_hex":actual.hex(),"reference_equal":True})
            _,goal,rules,_ = next(workload(True))
            for label,grant,budget in (("task_budget",True,3),("grant_denied",False,12)):
                tasks = GRAPHS["retry"]
                actual = execute(session,goal,rules,describe(tasks),allow_search=grant,budget=budget)
                require(actual == reference(goal,rules,tasks,grant,budget=budget), label)
                rows.append({"control":label,"result_hex":actual.hex(),"reference_equal":True})
            require(len(rows)==8 and len(session.calls)==8, "exact graph coverage")
            try:
                session.native("executive", b"x"*180)
            except BackendRefusalError as exc:
                require(exc.code=="reviewed_identity_required","entry refusal")
            else:
                raise AssertionError("unreviewed entry admitted")
            try:
                session.run(None,None)
            except BackendRefusalError as exc:
                require(exc.code=="reviewed_identity_required","direct command refusal")
            else:
                raise AssertionError("direct command admitted")
            require(len(session.calls)==8,"refusal launched workload")
            # Capture the exact packet using the existing OPB adapter, not a
            # reimplementation of its wire format. Execute the same reviewed
            # workload once through the durable coordinator.
            from durable_graph import qualify_durable_graph
            durable = qualify_durable_graph(session.session, work, gate, vm, artifact,
                                            execute, describe, reference, GRAPHS, goal, rules)
            require(not list(scope.glob("job-*")),"unretired graph jobs")
            return {"status":"PASS","opb_sha":OPB_SHA,"aether_sha":AETHER_SHA,
                    "build":build,"gate_sha256":digest(gate),"vm_sha256":digest(vm),
                    "artifact_sha256":digest(artifact),"rows":rows,"calls":session.calls,
                    "entry_refused":True,"direct_command_refused":True,"production_admission":False,
                    "durable_runtime_candidate":durable}
    finally:
        sys.path.pop(0)
