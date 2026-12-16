"""Real OPB graph via durable runtime coordinator; no production activation."""
from pathlib import Path
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"wpai-exec-durable"))
from journal import ExecutionIdentity, JournalRefusal, digest
from runtime_journal import Binding, RuntimeJournal, observe_linux
from candidate import ExecutionContext, WorkflowBudget, utc_now
from probe import require, MIB


def qualify_durable_graph(session,work,gate,vm,artifact,execute,describe,reference,graphs,goal,rules):
    tasks=graphs["retry"]
    expected=reference(goal,rules,tasks)
    packets=[]
    class Capture:
        def native(self,entry,packet):
            require(entry=="network","entry")
            packets.append(packet)
            return expected
    execute(Capture(),goal,rules,describe(tasks),allow_search=True)
    require(len(packets)==1,"one graph packet")
    packet=packets[0]
    binding=Binding("wpai.opb.network","1.0.0",digest(artifact),digest(vm),digest(gate),
                    "network",digest(b"qualification-policy-v1"),digest(b"search-granted"),512*MIB,8,256)
    identity=ExecutionIdentity("qualification","durable-graph",binding.operation_id,binding.operation_version,
                               binding.artifact_sha256,binding.policy_sha256,binding.grant_sha256,digest(packet),1)
    approved=True
    calls=[]
    directory=work/"private-journal"
    directory.mkdir()
    def authorize(i,action):
        return approved and i==identity
    def dispatch(i,data):
        calls.append(i.execution_id)
        slots=[]
        ctx=ExecutionContext(run_id=i.execution_id,workflow_id=i.operation_id,
            workflow_version=i.operation_version,host_id="qualification",caller_context={"adapter":"test"},
            budget=WorkflowBudget(deadline_seconds=20,command_deadline_seconds=10,
                                  max_subprocesses=1,max_capture_bytes=4096),
            clock=time.monotonic,wall_clock=utc_now,external_cancellation=None,process_factory=lambda _:None,
            host_reserve_subprocess=lambda:slots.append("reserve"),host_release_subprocess=lambda:slots.append("release"))
        actual=session.invoke(ctx,"network",data)
        require(not ctx.process_tracker.has_unverified_work(),"tracker")
        return observe_linux(actual,ctx.process_tracker,slots)
    def oracle(i,data,result):
        return i==identity and data==packet and result==expected
    journal=RuntimeJournal(directory,binding,authorize,dispatch,oracle,create=True)
    receipt=journal.execute(identity,packet,expected_generation=0)
    def no_dispatch(*args):
        raise AssertionError("cold inspection dispatched")
    cold=RuntimeJournal(directory,binding,authorize,no_dispatch,oracle)
    first=cold.inspect(identity)
    second=RuntimeJournal(directory,binding,authorize,no_dispatch,oracle).inspect(identity)
    require(first==second and first["receipt"]["result_hex"]==expected.hex(),"durable oracle parity")
    require(first["receipt_sha256"]==receipt and first["reservation_disposition"]=="VERIFIED_RELEASE","durable cleanup receipt")
    try:
        cold.execute(identity,packet,expected_generation=0)
    except JournalRefusal as exc:
        require(exc.code=="duplicate_delivery","duplicate refusal")
    else:
        raise AssertionError("duplicate admitted")
    approved=False
    try:
        cold.inspect(identity)
    except JournalRefusal as exc:
        require(exc.code=="authority_denied","revoked authority")
    else:
        raise AssertionError("cached receipt granted authority")
    approved=True
    cold.acknowledge(identity,receipt)
    cold.retire(identity)
    retired=cold.inspect(identity)
    require(retired["state"]=="RETIRED" and len(calls)==1,"exactly one fixture invocation")
    from crash_graph import qualify_crashes
    crashes=qualify_crashes(work,packet,expected,session._scope)
    return {"status":"PASS","native_invocations":len(calls),"reference_equal":True,
            "cold_reopen_equal":True,"duplicate_refused":True,"revoked_authority_refused":True,
            "receipt_sha256":receipt,"receipt":retired["receipt"],"state":retired["state"],
            "crash_candidate":crashes}
