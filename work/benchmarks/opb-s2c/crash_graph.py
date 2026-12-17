"""S3c1: actual reviewed OPB workload at durable process-exit boundaries.

The outer qualification scope owner survives. No arbitrary paths are accepted
from workflow callers: all inputs here are fixed, private CI fixture files.
Crash after reservation happens before job creation; the precommit crash
occurs after verified native cleanup, inside the uncommitted SQLite write.
Active workload/whole-owner loss is not qualified by these cases.
"""
from pathlib import Path
from contextlib import contextmanager
import ctypes
import json
import os
import signal
import subprocess
import sys
import threading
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
from cleanup_journal import CleanupJournal, CleanupRuntimeJournal, OrphanObservation
from quota_journal import QuotaJournal, QuotaRuntimeJournal
from closure_journal import ClosureJournal, ClosureRuntimeJournal
from owner_loss import wait_for, wait_readable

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
    fixture_ids={"crash-active-native":"wpai.test.native.active",
                 "cancel-active-native":"wpai.test.native.cancel",
                 "cancel-reconciled-native":"wpai.test.native.cancel.reconciled",
                 "crash-reconciled-native":"wpai.test.native.orphan.reconciled"}
    graph_fixture=directory.name in ("crash-real-graph","resume-real-graph","crash-quota-real-graph","crash-closed-real-graph")
    vm_name="s3d-graph-vm" if graph_fixture else ("s3c-active-vm" if directory.name in fixture_ids else "vm")
    vm=(work/vm_name).read_bytes()
    artifact=(work/"extended.aeth").read_bytes()
    packet=(work/"s3c-packet").read_bytes()
    expected=(work/"s3c-expected").read_bytes()
    binding=Binding(fixture_ids.get(directory.name,"wpai.opb.network"),"1.0.0",digest(artifact),digest(vm),digest(gate),
                    "network",digest(b"qualification-policy-v1"),digest(b"search-granted"),512*MIB,8,256)
    identity=ExecutionIdentity("qualification",directory.name,binding.operation_id,binding.operation_version,
                binding.artifact_sha256,binding.policy_sha256,binding.grant_sha256,digest(packet),1)
    return gate,vm,artifact,packet,expected,binding,identity


def worker(phase,work,directory):
    from runtime_journal import observe_linux
    gate,vm,artifact,packet,expected,binding,identity=fixture(work,directory)
    reconciled=directory.name=="cancel-reconciled-native"
    coordinator_type=CleanupRuntimeJournal if reconciled or directory.name in ("crash-reconciled-native","crash-real-graph","resume-real-graph") else RuntimeJournal
    if directory.name in ("crash-quota-real-graph","crash-closed-real-graph"):
        def coordinator_type(*args,**kwargs):
            cls=ClosureRuntimeJournal if directory.name=="crash-closed-real-graph" else QuotaRuntimeJournal
            return cls(*args,slots=1,**kwargs)
    def authority(i,action):
        return i==identity and action not in ("reconcile_orphan_cleanup","release_orphan_quota","abandon_execution")
    def oracle(i,data,result):
        return i==identity and data==packet and result==expected
    def forbidden(*args):
        raise AssertionError("recovery dispatched a workload")

    if phase in ("inspect","duplicate","inspect_quota"):
        j=coordinator_type(directory,binding,authority,forbidden,oracle)
        if phase=="duplicate":
            try:
                j.execute(identity,packet,expected_generation=0)
            except JournalRefusal as exc:
                require(exc.code=="duplicate_delivery","duplicate refusal")
                return 0
            raise AssertionError("duplicate admitted")
        record=j.inspect_quota(identity) if phase=="inspect_quota" else j.inspect(identity)
        print(json.dumps(record,sort_keys=True))
        return 0

    cancellation=threading.Event() if phase=="cancel_native" else None
    cancel_witness={}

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
            clock=time.monotonic,wall_clock=utc_now,external_cancellation=cancellation,process_factory=lambda _:None,
            host_reserve_subprocess=reserve,host_release_subprocess=lambda:slots.append("release"))
        relative=membership()
        require(relative.endswith("/supervisor"),"scope supervisor membership")
        scope=MOUNT/relative.lstrip("/")
        native_binding=ReviewedAetherBinding(binding.operation_id,binding.operation_version,
            binding.gate_sha256,binding.vm_sha256,binding.artifact_sha256,binding.entry,218,256)
        session=ReviewedLinuxSession(scope.parent,work,native_binding,gate=gate,vm=vm,artifact=artifact)
        if phase=="active_native":
            # Read the actual managed child's stdout using the installed engine.
            # Pause only the disposable supervisor after observing the marker.
            original_read=linux_lifecycle._LinuxCandidateSession._read
            def observe_active(selector,stream,streams):
                original_read(selector,stream,streams)
                if bytes(streams[stream][0])==b"S3C-ACTIVE\n":
                    with (directory/"active-witness").open("xb") as f:
                        f.write(b"S3C-ACTIVE\n")
                        f.flush()
                        os.fsync(f.fileno())
                    time.sleep(20)
                    raise AssertionError("outer owner failed to interrupt supervisor")
            with patch.object(linux_lifecycle._LinuxCandidateSession,"_read",staticmethod(observe_active)):
                session.invoke(ctx,"network",data)
            raise AssertionError("active fixture returned instead of being interrupted")
        if phase=="cancel_native":
            original_read=linux_lifecycle._LinuxCandidateSession._read
            def observe_and_cancel(selector,stream,streams):
                original_read(selector,stream,streams)
                if bytes(streams[stream][0])==b"S3C-ACTIVE\n" and not cancellation.is_set():
                    jobs=list(scope.parent.glob("job-*"))
                    require(len(jobs)==1,"exact cancellation job")
                    job=jobs[0]
                    members=linux_job.read(job/"cgroup.procs").split()
                    require(len(members)==1 and
                            membership(int(members[0]))=="/"+job.relative_to(MOUNT).as_posix() and
                            linux_job.counters(job/"cgroup.events")["populated"]==1,
                            "live native process before cancellation")
                    cancel_witness["live_before_request"]=True
                    cancellation.set()
            with patch.object(linux_lifecycle._LinuxCandidateSession,"_read",staticmethod(observe_and_cancel)):
                outcome=session.invoke(ctx,"network",data)
            observation=observe_linux(outcome,ctx.process_tracker,slots)
            require(cancellation.is_set() and cancel_witness.get("live_before_request") is True,
                    "native cancellation boundary reached")
            require(outcome.reason=="cancelled" and outcome.returncode==-signal.SIGKILL,
                    "real cancellation termination")
            require(outcome.stdout==b"S3C-ACTIVE\n" and not outcome.stderr
                    and not outcome.stdout_truncated and not outcome.stderr_truncated,
                    "native marker capture")
            require(outcome.verified_tree_cleanup and outcome.kernel["populated"] is False
                    and outcome.kernel["pids_current"]==0 and not list(scope.parent.glob("job-*")),
                    "cancelled job cleanup")
            require(slots==["reserve","release"] and observation.launches==1 and observation.active==0
                    and observation.unverified==0 and not ctx.process_tracker.has_unverified_work(),
                    "cancelled job reservation and tracker")
            cancel_witness.update({"reason":outcome.reason,"returncode":outcome.returncode,
                "kernel":outcome.kernel,"reservation":slots,"launches":observation.launches,
                "active":observation.active,"unverified":observation.unverified})
            return observation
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

    j=coordinator_type(directory,binding,authority,dispatch,oracle)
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
    if phase=="cancel_native":
        try:
            j.execute(identity,packet,expected_generation=0)
        except JournalRefusal as exc:
            expected_code="execution_cancelled" if reconciled else "invalid_runtime_evidence"
            require(exc.code==expected_code and cancel_witness.get("reason")=="cancelled",
                    "cancelled observation cannot become a success receipt")
        else:
            raise AssertionError("cancelled workload committed a successful receipt")
        record=j.inspect(identity)
        if reconciled:
            require(record["state"]=="RUNNING" and record["disposition"]=="UNRESOLVED"
                    and record["reservation_disposition"]=="VERIFIED_LOCAL_RELEASE"
                    and "receipt" not in record and record["cleanup"]["evidence"]["reason"]=="cancelled"
                    and record["cleanup"]["evidence"]["live_tasks"]==0,
                    "durable local cleanup is distinct from application result")
            try:
                j.acknowledge(identity,record["cleanup_sha256"])
            except JournalRefusal as exc:
                require(exc.code=="result_mismatch","cleanup is not a success receipt")
            else:
                raise AssertionError("cleanup acknowledged as application result")
        else:
            require(record=={"state":"RUNNING","disposition":"UNRESOLVED",
                             "reservation_disposition":"UNRESOLVED"},"conservative cancellation recovery")
        print(json.dumps({"status":"PASS","witness":cancel_witness,"recovery":record},sort_keys=True))
        return 0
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


@contextmanager
def orphan_reaper():
    # Linux child subreaper is process-local; scope it to this serial fixture.
    # Adopt the killed supervisor's child instead of relying on runner PID 1.
    libc=ctypes.CDLL(None,use_errno=True)
    previous=ctypes.c_int()
    def prctl(option,arg):
        if libc.prctl(option,arg,0,0,0)!=0:
            raise OSError(ctypes.get_errno(),"child subreaper prctl")
    prctl(37,ctypes.byref(previous))  # PR_GET_CHILD_SUBREAPER
    prctl(36,1)                     # PR_SET_CHILD_SUBREAPER
    try:
        yield
    finally:
        prctl(36,previous.value)


def reap_native(pid):
    deadline=time.monotonic()+3
    while True:
        got,status=os.waitpid(pid,os.WNOHANG)
        if got==pid:
            return status
        if time.monotonic()>=deadline:
            raise RuntimeError("adopted native process was not reaped")
        time.sleep(.01)


def wait_kernel_empty(job):
    # Population and task-charge retirement are distinct observations.
    deadline=time.monotonic()+3
    while True:
        sample={"populated":linux_job.counters(job/"cgroup.events")["populated"],
                "members":linux_job.read(job/"cgroup.procs"),
                "tasks":int(linux_job.read(job/"pids.current"))}
        if sample=={"populated":0,"members":"","tasks":0}:
            return sample
        if time.monotonic()>=deadline:
            raise RuntimeError("kernel cleanup unresolved: "+repr(sample))
        time.sleep(.01)


def qualify_active_native(work,scope,installed,*,reconciled=False,real_graph=False,quota=False,closure=False):
    with orphan_reaper():
        return _qualify_active_native(work,scope,installed,reconciled=reconciled,real_graph=real_graph,quota=quota,closure=closure)


def _qualify_active_native(work,scope,installed,*,reconciled=False,real_graph=False,quota=False,closure=False):
    """Qualify supervisor loss of a synthetic or instruction-stopped real graph.

    The synthetic fixture emits a marker and stays alive; the instrumented
    pinned VM stops at an actual instruction boundary. The surviving owner
    verifies membership and holds both pidfds. Whole-owner loss is not tested.
    """
    require(not list(scope.glob("job-*")),"active fixture requires empty owned scope")
    source=work/"s3c-active.c"
    source.write_text(
        '#include <unistd.h>\n'
        'int main(void) { if (write(1, "S3C-ACTIVE\\n", 11) != 11) return 2; '
        'for (;;) pause(); }\n',encoding="ascii")
    vm=work/"s3c-active-vm"
    subprocess.run(["/usr/bin/cc","-std=c11","-O2","-Wall","-Wextra","-Werror",
                    str(source),"-o",str(vm)],
                   env={"PATH":"/usr/bin:/bin","LC_ALL":"C"},timeout=30,check=True)
    require(not quota or (real_graph and reconciled),"quota case requires real reconciled graph")
    require(not closure or quota,"closure case requires durable quota")
    directory=work/("crash-closed-real-graph" if closure else ("crash-quota-real-graph" if quota else ("crash-real-graph" if real_graph else ("crash-reconciled-native" if reconciled else "crash-active-native"))))
    directory.mkdir()
    _,_,_,_,_,binding,identity=fixture(work,directory)
    if quota:
        store_type=ClosureJournal if closure else QuotaJournal
        store_type(directory,lambda i,a:i==identity,binding=binding,slots=1,create=True)
    else:
        store_type=CleanupJournal if reconciled else Journal
        store_type(directory,lambda i,a:i==identity,create=True)
    args=[sys.executable,"-B","-W","error",str(Path(__file__).resolve()),
          "--installed-root",str(installed),str(work),str(directory)]
    proc=owner_fd=child_fd=None
    pid=None
    reaped=False
    try:
        proc=subprocess.Popen(args+["after_commit" if real_graph else "active_native"],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        owner_fd=os.pidfd_open(proc.pid)
        witness=directory/"active-witness"
        if real_graph:
            stopped=wait_stopped_graph(scope,work,proc)
        else:
            wait_for(lambda: witness.exists() and witness.read_bytes()==b"S3C-ACTIVE\n",8)
        jobs=list(scope.glob("job-*"))
        require(len(jobs)==1,"exact active job")
        job=jobs[0]
        pids=linux_job.read(job/"cgroup.procs").split()
        require(len(pids)==1,"exact live native process")
        pid=int(pids[0])
        if real_graph:
            require(pid==stopped,"stopped graph identity")
        child_fd=os.pidfd_open(pid)
        require(membership(pid)=="/"+job.relative_to(MOUNT).as_posix(),"native membership")
        require(linux_job.counters(job/"cgroup.events")["populated"]==1,"native job populated")
        memory_max=int(linux_job.read(job/"memory.max"))
        tasks_max=int(linux_job.read(job/"pids.max"))
        require(memory_max==binding.memory_max and tasks_max==binding.tasks_max,"native job caps")
        scope_identity=digest((Path("/proc/sys/kernel/random/boot_id").read_text().strip()
                               +":"+str(scope.relative_to(MOUNT))).encode("ascii"))
        signal.pidfd_send_signal(owner_fd,signal.SIGKILL)
        wait_readable(owner_fd,3)
        proc.communicate(timeout=3)
        require(proc.returncode==-signal.SIGKILL,"supervisor death witnessed")
        require(linux_job.counters(job/"cgroup.events")["populated"]==1
                and linux_job.read(job/"cgroup.procs").split()==[str(pid)],"native survived supervisor death")
        before=json.loads(subprocess.run(args+["inspect"],capture_output=True,timeout=15,check=True).stdout)
        require(before["state"]=="RUNNING" and before["disposition"]=="UNRESOLVED"
                and before["reservation_disposition"]=="UNRESOLVED" and "receipt" not in before,
                "live orphan must remain unresolved")
        if quota:
            def cold_quota():
                return json.loads(subprocess.run(args+["inspect_quota"],capture_output=True,timeout=15,check=True).stdout)
            live_charge=cold_quota()
            require(live_charge["charge"]=="HELD" and live_charge["available"]==0,"live orphan holds capacity")
        linux_job.write(job/"cgroup.kill","1")
        wait_readable(child_fd,3)
        # pidfd readiness proves exit, not waitpid retirement. The independent
        # owner is now the child's adoptive parent and must reap it explicitly.
        status=reap_native(pid)
        reaped=True
        require(os.WIFSIGNALED(status) and os.WTERMSIG(status)==signal.SIGKILL,
                "adopted child kill status")
        cleanup=wait_kernel_empty(job)
        job.rmdir()
        expected=before
        settlement=None
        terminal=None
        cold_reads=3
        if reconciled:
            prior=json.loads(subprocess.run(args+["inspect"],capture_output=True,timeout=15,check=True).stdout)
            require(prior==before,"kernel retirement alone must not change journal")
            cold_reads+=1
            def forbidden(*args):
                raise AssertionError("independent reconciliation dispatched")
            def owner_authority(i,a):
                return i==identity and a in ("inspect","reconcile_orphan_cleanup","release_orphan_quota","release_quota","abandon_execution")
            if quota:
                cls=ClosureRuntimeJournal if closure else QuotaRuntimeJournal
                owner=cls(directory,binding,owner_authority,forbidden,forbidden,slots=1)
                require(cold_quota()==live_charge,"kernel retirement alone must not release quota")
            else:
                owner=CleanupRuntimeJournal(directory,binding,owner_authority,forbidden,forbidden)
            observation=OrphanObservation(digest(identity.canonical()),scope_identity,job.name,
                proc.pid,pid,proc.returncode,os.WTERMSIG(status),True,True,True,reaped,
                not job.exists(),bool(cleanup["populated"]),cleanup["members"]=="",
                cleanup["tasks"],memory_max,tasks_max)
            checksum=owner.reconcile_orphan(identity,observation)
            expected=owner.inspect(identity)
            require(expected["state"]=="RUNNING" and expected["disposition"]=="UNRESOLVED"
                    and expected["reservation_disposition"]=="UNRESOLVED"
                    and expected["resource_cleanup_disposition"]=="VERIFIED_KERNEL_RETIREMENT"
                    and expected["cleanup_sha256"]==checksum and "receipt" not in expected,
                    "independent cleanup must not invent callback release or application success")
            if quota:
                require(cold_quota()==live_charge,"durable orphan witness alone must not release quota")
                try:
                    owner.release_quota(identity,checksum)
                except JournalRefusal as exc:
                    require(exc.code=="release_unverified","generic release must refuse orphan evidence")
                else:
                    raise AssertionError("generic release accepted orphan evidence")
                if closure:
                    try:
                        owner.abandon_execution(identity,checksum)
                    except JournalRefusal as exc:
                        require(exc.code=="closure_unverified","unsettled quota must block closure")
                    else:
                        raise AssertionError("unsettled orphan closed")
                owner.release_orphan_quota(identity,checksum)
                released=cold_quota()
                require(released["charge"]=="RELEASED" and released["available"]==1
                        and released["release_evidence_sha256"]==checksum and cold_quota()==released,
                        "explicit orphan logical release survived cold processes")
                require(owner.inspect(identity)==expected,"quota settlement changed application or reservation")
                try:
                    owner.release_orphan_quota(identity,checksum)
                except JournalRefusal as exc:
                    require(exc.code=="quota_already_released","double orphan release refusal")
                else:
                    raise AssertionError("double orphan release admitted")
                settlement={"status":"PASS","held":live_charge,"released":released,
                            "generic_release_refused":True,"double_release_refused":True,
                            "callback_reservation_unresolved":True}
                if closure:
                    prior=expected
                    require("closure" not in owner.inspect(identity),"settlement alone must not abandon")
                    closure_hash=owner.abandon_execution(identity,checksum)
                    expected=owner.inspect(identity)
                    require(expected["closure_sha256"]==closure_hash
                            and expected["lifecycle_disposition"]=="TERMINAL_ABANDONED"
                            and expected["closure"]["retry_authorized"] is False
                            and expected["closure"]["application_outcome"]=="UNRESOLVED"
                            and all(expected[k]==v for k,v in prior.items())
                            and cold_quota()==released,"terminal closure preserved evidence")
                    try:
                        owner.abandon_execution(identity,checksum)
                    except JournalRefusal as exc:
                        require(exc.code=="execution_already_abandoned","repeat closure refusal")
                    else:
                        raise AssertionError("repeat closure admitted")
                    terminal={"status":"PASS","closure_sha256":closure_hash,
                              "unsettled_closure_refused":True,"repeat_closure_refused":True,
                              "application_outcome":"UNRESOLVED","retry_authorized":False}
        after=[json.loads(subprocess.run(args+["inspect"],capture_output=True,timeout=15,check=True).stdout)
               for _ in range(2)]
        require(expected==after[0]==after[1],"cold recovery evidence mismatch")
        subprocess.run(args+["duplicate"],capture_output=True,timeout=15,check=True)
        require(not (directory/"native-witness").exists() and not list(scope.glob("job-*")),
                "no committed native result or residual group")
        return {"status":"PASS","fixture_vm_sha256":binding.vm_sha256,
                "supervisor_exit":proc.returncode,"live_native_marker":not real_graph,
                "vm_instruction_stop_witness":real_graph,
                "native_survived_supervisor_loss":True,"independent_pidfd_exit":True,
                "kernel_empty_and_removed":True,"adopted_child_reaped":True,
                "child_exit_signal":os.WTERMSIG(status),"kernel_cleanup":cleanup,
                "cold_reads":cold_reads,"duplicate_refused":True,"quota_settlement":settlement,
                "terminal_closure":terminal,
                "recovery":expected,"durable_kernel_retirement":reconciled,
                "real_opb_graph":real_graph,"durable_refund":False,
                "whole_owner_loss_qualified":False}
    finally:
        try:
            if proc is not None:
                if proc.poll() is None:
                    proc.kill()
                proc.communicate(timeout=3)
            # The outer probe owns this dedicated scope and began with no jobs.
            # Clean up on failure, but never convert failed evidence to a pass.
            for job in scope.glob("job-*"):
                members={int(p) for p in linux_job.read(job/"cgroup.procs").split()}
                if pid is not None and not reaped:
                    members.add(pid)
                if linux_job.counters(job/"cgroup.events")["populated"]:
                    linux_job.write(job/"cgroup.kill","1")
                for member in members:
                    reap_native(member)
                    if member==pid:
                        reaped=True
                wait_kernel_empty(job)
                job.rmdir()
        finally:
            for fd in (owner_fd,child_fd):
                if fd is not None:
                    os.close(fd)


GRAPH_VM_SOURCE_SHA="07353d61c2e36bb328239aae52fff0bac4eb21b0a9cbab14338258112dbeef61"
GRAPH_STOP_AFTER=32


def build_stopping_graph_vm(work):
    """Pinned source plus one qualification-only instruction-boundary hook."""
    source=(work/"vm.c").read_bytes()
    require(digest(source)==GRAPH_VM_SOURCE_SHA,"pinned VM source")
    anchor=b"    while (fuel > 0) {\n        fuel--;"
    require(source.count(anchor)==1,"unique VM instruction loop")
    hook=(b"    while (fuel > 0) {\n"
          +f"        if (fuel == MAX_FUEL - {GRAPH_STOP_AFTER}u) {{ if (raise(SIGSTOP) != 0) goto fail_vm; }}\n".encode("ascii")
          +b"        fuel--;")
    # Only the instruction boundary is instrumented, not the graph or artifact.
    modified=b"#include <signal.h>\n"+source.replace(anchor,hook)
    path=work/"s3d-graph-vm.c"
    path.write_bytes(modified)
    vm=work/"s3d-graph-vm"
    subprocess.run(["/usr/bin/cc","-std=c99","-O2","-Wall","-Wextra","-Werror",str(path),"-o",str(vm)],
                   env={"PATH":"/usr/bin:/bin","LC_ALL":"C"},timeout=60,check=True)
    return {"original_source_sha256":digest(source),"instrumented_source_sha256":digest(modified),
            "instrumented_vm_sha256":digest(vm.read_bytes()),
            "artifact_sha256":digest((work/"extended.aeth").read_bytes()),
            "input_sha256":digest((work/"s3c-packet").read_bytes()),
            "completed_instructions_before_stop":GRAPH_STOP_AFTER}


def wait_stopped_graph(scope,work,proc):
    expected=digest((work/"s3d-graph-vm").read_bytes())
    deadline=time.monotonic()+8
    while time.monotonic()<deadline:
        require(proc.poll() is None,"graph supervisor exited before instruction stop")
        jobs=list(scope.glob("job-*"))
        if len(jobs)==1:
            try:
                pids=linux_job.read(jobs[0]/"cgroup.procs").split()
                if len(pids)==1:
                    pid=int(pids[0])
                    status=Path(f"/proc/{pid}/status").read_text()
                    state=next(line for line in status.splitlines() if line.startswith("State:")).split()[1]
                    if state=="T":
                        require(membership(pid)=="/"+jobs[0].relative_to(MOUNT).as_posix(),"stopped graph membership")
                        require(digest(Path(f"/proc/{pid}/exe").read_bytes())==expected,"stopped executable identity")
                        return pid
            except (FileNotFoundError,ProcessLookupError):
                pass
        time.sleep(.01)
    raise AssertionError("no stopped graph instruction boundary observed")


def qualify_graph_resume_control(work,scope,installed):
    directory=work/"resume-real-graph"
    directory.mkdir()
    _,_,_,_,expected,_,identity=fixture(work,directory)
    CleanupJournal(directory,lambda i,a:i==identity,create=True)
    args=[sys.executable,"-B","-W","error",str(Path(__file__).resolve()),
          "--installed-root",str(installed),str(work),str(directory)]
    require(not list(scope.glob("job-*")),"graph control requires empty scope")
    with orphan_reaper():
        proc=subprocess.Popen(args+["after_commit"],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        fd=None
        try:
            pid=wait_stopped_graph(scope,work,proc)
            fd=os.pidfd_open(pid)
            signal.pidfd_send_signal(fd,signal.SIGCONT)
            _,err=proc.communicate(timeout=20)
            require(proc.returncode==73,"resumed graph failed: "+err.decode(errors="replace")[:1000])
            wait_readable(fd,3)
            require(not list(scope.glob("job-*")),"resumed graph group not retired")
            require((directory/"native-witness").read_bytes()==expected,"resumed graph oracle parity")
            cold=json.loads(subprocess.run(args+["inspect"],capture_output=True,timeout=15,check=True).stdout)
            require(cold["state"]=="COMMITTED" and cold["receipt"]["result_hex"]==expected.hex(),
                    "resumed graph committed result parity")
            return {"status":"PASS","result_sha256":digest(expected),"receipt_sha256":cold["receipt_sha256"]}
        finally:
            try:
                if proc.poll() is None:
                    proc.kill()
                proc.communicate(timeout=3)
                for job in scope.glob("job-*"):
                    members={int(p) for p in linux_job.read(job/"cgroup.procs").split()}
                    if linux_job.counters(job/"cgroup.events")["populated"]:
                        linux_job.write(job/"cgroup.kill","1")
                    for member in members:
                        reap_native(member)
                    wait_kernel_empty(job)
                    job.rmdir()
            finally:
                if fd is not None:
                    os.close(fd)


def qualify_running_cancellation(work,scope,installed,*,reconciled=False):
    # Reuse the exact fixed native marker binary from the preceding loss case.
    # The operation identity is distinct; this is not an OPB graph cancellation.
    directory=work/("cancel-reconciled-native" if reconciled else "cancel-active-native")
    directory.mkdir()
    _,_,_,_,_,binding,identity=fixture(work,directory)
    store_type=CleanupJournal if reconciled else Journal
    store_type(directory,lambda i,a:i==identity,create=True)
    args=[sys.executable,"-B","-W","error",str(Path(__file__).resolve()),
          "--installed-root",str(installed),str(work),str(directory)]
    require(not list(scope.glob("job-*")),"cancellation fixture requires empty scope")
    proc=subprocess.run(args+["cancel_native"],capture_output=True,timeout=30)
    require(proc.returncode==0,"cancel worker failed: "+proc.stderr.decode(errors="replace")[:2000])
    report=json.loads(proc.stdout)
    require(report["status"]=="PASS","cancel worker result")
    cold=[json.loads(subprocess.run(args+["inspect"],capture_output=True,timeout=15,check=True).stdout)
          for _ in range(2)]
    require(cold[0]==cold[1]==report["recovery"],"cold cancellation journal mismatch")
    subprocess.run(args+["duplicate"],capture_output=True,timeout=15,check=True)
    require(not (directory/"native-witness").exists() and not list(scope.glob("job-*")),
            "cancelled workload must not commit or leave an active group")
    report.update({"cold_reads":2,"duplicate_refused":True,"real_opb_graph":False,
                   "durable_refund":False,"durable_cancelled_state":False,
                   "durable_local_cleanup":reconciled})
    return report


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
    active=qualify_active_native(work,scope,installed)
    cancellation=qualify_running_cancellation(work,scope,installed)
    cleanup=qualify_running_cancellation(work,scope,installed,reconciled=True)
    orphan=qualify_active_native(work,scope,installed,reconciled=True)
    graph_build=build_stopping_graph_vm(work)
    graph_control=qualify_graph_resume_control(work,scope,installed)
    graph_loss=qualify_active_native(work,scope,installed,reconciled=True,real_graph=True)
    require(graph_loss["fixture_vm_sha256"]==graph_build["instrumented_vm_sha256"]
            and graph_loss["vm_instruction_stop_witness"] and graph_control["status"]=="PASS",
            "instrumented graph identity and resumed oracle parity")
    quota_loss=qualify_active_native(work,scope,installed,reconciled=True,real_graph=True,quota=True)
    require(quota_loss["quota_settlement"]["status"]=="PASS" and quota_loss["fixture_vm_sha256"]==graph_build["instrumented_vm_sha256"],"actual graph orphan quota settlement")
    closed=qualify_active_native(work,scope,installed,reconciled=True,real_graph=True,quota=True,closure=True)
    require(closed["terminal_closure"]["status"]=="PASS" and closed["fixture_vm_sha256"]==graph_build["instrumented_vm_sha256"],"actual graph terminal closure")
    return {"status":"PASS","cases":cases,"active_native_fixture":active,
            "running_terminal_closure":closed,"orphan_quota_settlement":quota_loss,
            "instrumented_graph_interruption":{"status":"PASS","build":graph_build,"resume_control":graph_control,"loss":graph_loss},
            "durable_orphan_cleanup_fixture":orphan,
            "running_cancellation_fixture":cancellation,"durable_local_cleanup_fixture":cleanup,"whole_owner_loss_qualified":False,
            "active_workload_crash_qualified":False,"production_admission":False}


if __name__=="__main__":
    if len(sys.argv)!=6 or sys.argv[1]!="--installed-root":
        raise SystemExit("fixed qualification worker arguments required")
    installed = Path(sys.argv[2]).resolve(strict=True)
    for module in (linux_job, linux_lifecycle, linux_reviewed):
        require(Path(module.__file__).resolve().parent == installed,
                "worker did not load clean-installed module: " + module.__name__)
    raise SystemExit(worker(sys.argv[5],Path(sys.argv[3]),Path(sys.argv[4])))
