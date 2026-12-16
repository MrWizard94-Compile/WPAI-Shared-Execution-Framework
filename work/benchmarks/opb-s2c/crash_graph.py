"""S3c1: actual reviewed OPB workload at durable process-exit boundaries.

The outer qualification scope owner survives. No arbitrary paths are accepted
from workflow callers: all inputs here are fixed, private CI fixture files.
Crash after reservation happens before job creation; the precommit crash
occurs after verified native cleanup, inside the uncommitted SQLite write.
Active workload/whole-owner loss is not qualified by these cases.
"""
from pathlib import Path
import json
import os
import subprocess
import sys
import time
from unittest.mock import patch

# probe bootstraps the explicit clean-installed root before candidate imports.
# Fresh worker processes do not inherit the parent interpreter's sys.path.
# Regression: run 49851220519 failed before the first intended exit boundary.
from probe import require, MIB, membership, MOUNT
from candidate import ExecutionContext, WorkflowBudget, utc_now
from linux_reviewed import ReviewedAetherBinding, ReviewedLinuxSession
import linux_reviewed
import linux_lifecycle
import linux_job

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"wpai-exec-durable"))
from journal import Journal, ExecutionIdentity, JournalRefusal, digest
from runtime_journal import Binding, RuntimeJournal

PHASES = {
    "before_intent": ("ABSENT", None, "NOT_ESTABLISHED", 0),
    "after_intent": ("UNRESOLVED", "INTENT", "UNRESOLVED", 0),
    "after_start": ("UNRESOLVED", "RUNNING", "UNRESOLVED", 0),
    "after_reserve": ("UNRESOLVED", "RUNNING", "UNRESOLVED", 0),
    "before_commit": ("UNRESOLVED", "RUNNING", "UNRESOLVED", 1),
    "after_commit": ("VERIFIED_RESULT", "COMMITTED", "VERIFIED_RELEASE", 1),
    "after_ack": ("VERIFIED_RESULT", "ACKNOWLEDGED", "VERIFIED_RELEASE", 1),
    "after_retirement": ("VERIFIED_RESULT", "RETIRED", "VERIFIED_RELEASE", 1),
}


def fixture(work, directory):
    gate=(work/"readonly-gate").read_bytes()
    vm=(work/"vm").read_bytes()
    artifact=(work/"extended.aeth").read_bytes()
    packet=(work/"s3c-packet").read_bytes()
    expected=(work/"s3c-expected").read_bytes()
    binding=Binding("wpai.opb.network","1.0.0",digest(artifact),digest(vm),digest(gate),
                    "network",digest(b"qualification-policy-v1"),digest(b"search-granted"),512*MIB,8,256)
    identity=ExecutionIdentity("qualification",directory.name,binding.operation_id,binding.operation_version,
                binding.artifact_sha256,binding.policy_sha256,binding.grant_sha256,digest(packet),1)
    return gate,vm,artifact,packet,expected,binding,identity


def worker(phase,work,directory):
    from runtime_journal import observe_linux
    gate,vm,artifact,packet,expected,binding,identity=fixture(work,directory)
    def authority(i,action):
        return i==identity
    def oracle(i,data,result):
        return i==identity and data==packet and result==expected
    def forbidden(*args):
        raise AssertionError("recovery dispatched a workload")

    if phase in ("inspect","duplicate"):
        j=RuntimeJournal(directory,binding,authority,forbidden,oracle)
        if phase=="duplicate":
            try:
                j.execute(identity,packet,expected_generation=0)
            except JournalRefusal as exc:
                require(exc.code=="duplicate_delivery","duplicate refusal")
                return 0
            raise AssertionError("duplicate admitted")
        print(json.dumps(j.inspect(identity),sort_keys=True))
        return 0

    def dispatch(i,data):
        if phase=="after_start":
            os._exit(73)
        slots=[]
        def reserve():
            slots.append("reserve")
            if phase=="after_reserve":
                os._exit(73)
        ctx=ExecutionContext(run_id=i.execution_id,workflow_id=i.operation_id,
            workflow_version=i.operation_version,host_id="qualification",caller_context={"adapter":"test"},
            budget=WorkflowBudget(deadline_seconds=20,command_deadline_seconds=10,
                                  max_subprocesses=1,max_capture_bytes=4096),
            clock=time.monotonic,wall_clock=utc_now,external_cancellation=None,process_factory=lambda _:None,
            host_reserve_subprocess=reserve,host_release_subprocess=lambda:slots.append("release"))
        relative=membership()
        require(relative.endswith("/supervisor"),"scope supervisor membership")
        scope=MOUNT/relative.lstrip("/")
        native_binding=ReviewedAetherBinding(binding.operation_id,binding.operation_version,
            binding.gate_sha256,binding.vm_sha256,binding.artifact_sha256,binding.entry,218,256)
        session=ReviewedLinuxSession(scope.parent,work,native_binding,gate=gate,vm=vm,artifact=artifact)
        outcome=session.invoke(ctx,"network",data)
        require(not ctx.process_tracker.has_unverified_work(),"tracker cleanup")
        observation=observe_linux(outcome,ctx.process_tracker,slots)
        require(oracle(i,data,observation.result),"independent oracle")
        # Test-only witness, outside the guest, not transactional authority.
        # fsync before killing the worker makes the completed invocation count
        # independently observable; the journal alone determines recovery.
        with (directory/"native-witness").open("xb") as f:
            f.write(observation.result)
            f.flush()
            os.fsync(f.fileno())
        return observation

    j=RuntimeJournal(directory,binding,authority,dispatch,oracle)
    if phase=="before_intent":
        os._exit(73)
    if phase=="after_intent":
        j._journal.admit(identity,expected_generation=0)
        os._exit(73)
    def interrupt_commit(store,i,raw):
        store._authority(i,"commit")
        with store._transaction() as db:
            store._schema(db)
            state,_=store._row(db,i)
            require(state=="RUNNING","commit state")
            db.execute("INSERT INTO results VALUES (?,?,?,?,?)",(*store._key(i),raw,digest(raw)))
            store._change(db,i,"RUNNING","COMMITTED")
            os._exit(73)
    if phase=="before_commit":
        with patch.object(Journal,"commit_result",interrupt_commit):
            j.execute(identity,packet,expected_generation=0)
        raise AssertionError("commit interruption not reached")
    receipt=j.execute(identity,packet,expected_generation=0)
    if phase=="after_commit":
        os._exit(73)
    j.acknowledge(identity,receipt)
    if phase=="after_ack":
        os._exit(73)
    j.retire(identity)
    if phase=="after_retirement":
        os._exit(73)
    raise AssertionError("unknown phase")


def qualify_crashes(work,packet,expected,scope):
    (work/"s3c-packet").write_bytes(packet)
    (work/"s3c-expected").write_bytes(expected)
    installed=Path(linux_reviewed.__file__).resolve().parent
    cases={}
    for phase,(disposition,state,reservation,invocations) in PHASES.items():
        directory=work/("crash-"+phase)
        directory.mkdir()
        _,_,_,_,_,binding,identity=fixture(work,directory)
        Journal(directory,lambda i,a:i==identity,create=True)
        args=[sys.executable,"-B","-W","error",str(Path(__file__).resolve()),
              "--installed-root",str(installed),str(work),str(directory)]
        proc=subprocess.run(args+[phase],capture_output=True,timeout=30)
        require(proc.returncode==73,"unexpected crash exit: "+phase+" "+proc.stderr.decode(errors="replace")[:1000])
        require(not list(scope.glob("job-*")),"unexpected live job after "+phase)
        witness=directory/"native-witness"
        require(witness.exists()==bool(invocations),"invocation witness "+phase)
        if witness.exists():
            require(witness.read_bytes()==expected,"witness parity")
        cold=[]
        for _ in range(2):
            p=subprocess.run(args+["inspect"],capture_output=True,timeout=15,check=True)
            cold.append(json.loads(p.stdout))
        require(cold[0]==cold[1],"cold restart mismatch "+phase)
        record=cold[0]
        require((record["disposition"],record["state"],record["reservation_disposition"])==
                (disposition,state,reservation),"recovery disposition "+phase)
        if disposition=="VERIFIED_RESULT":
            require(record["receipt"]["result_hex"]==expected.hex(),"committed result parity")
        else:
            require("receipt" not in record,"uncommitted receipt exposed")
        if state is not None:
            subprocess.run(args+["duplicate"],capture_output=True,timeout=15,check=True)
        require(witness.exists()==bool(invocations),"recovery launched native workload")
        cases[phase]={"exit":proc.returncode,"cold_reads":2,"native_completion_witness":invocations,
                      "duplicate_refused":state is not None,"recovery":record}
    return {"status":"PASS","cases":cases,"whole_owner_loss_qualified":False,
            "active_workload_crash_qualified":False,"production_admission":False}


if __name__=="__main__":
    if len(sys.argv)!=6 or sys.argv[1]!="--installed-root":
        raise SystemExit("fixed qualification worker arguments required")
    installed = Path(sys.argv[2]).resolve(strict=True)
    for module in (linux_job, linux_lifecycle, linux_reviewed):
        require(Path(module.__file__).resolve().parent == installed,
                "worker did not load clean-installed module: " + module.__name__)
    raise SystemExit(worker(sys.argv[5],Path(sys.argv[3]),Path(sys.argv[4])))
