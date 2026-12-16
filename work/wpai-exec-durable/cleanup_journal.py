"""S3d1: opt-in v2 durable local cleanup evidence, not restart authority.

The v1 journal remains unchanged. A v2 store must be explicitly created in a
fresh private directory; neither reader accepts the other's schema. Execution
identity and successful-result encoding are unchanged. Cleanup evidence and
result commitment are mutually exclusive in the same SQLite transaction.
"""
from dataclasses import asdict, dataclass
import json
import re

from journal import DDL, MAX_RESULT, Journal, digest, refuse
from runtime_journal import Binding, Observation, RuntimeJournal, canonical

CLEANUP_CONTRACT = "wpai.execution.local-cleanup.v1"
ORPHAN_CONTRACT = "wpai.execution.orphan-kernel-retirement.v1"
SCHEMA_V2 = 2
CLEANUP_DDL = """CREATE TABLE cleanups (
    owner TEXT NOT NULL, execution_id TEXT NOT NULL, generation INTEGER NOT NULL,
    payload BLOB NOT NULL, cleanup_sha256 TEXT NOT NULL,
    PRIMARY KEY(owner, execution_id, generation),
    FOREIGN KEY(owner,execution_id,generation) REFERENCES executions(owner,execution_id,generation))"""


def checked_cleanup(binding, identity, observation):
    """Only host-observed Linux cancellation with complete local retirement."""
    if type(binding) is not Binding or not binding.matches(identity) or type(observation) is not Observation:
        refuse("invalid_cleanup_evidence", "Binding or observation mismatch")
    o=observation
    if (o.reason!="cancelled" or type(o.returncode) is not int or o.returncode!=-9
            or type(o.result) is not bytes or len(o.result)>binding.output_max
            or o.truncated is not False or o.stderr_empty is not True
            or o.verified_cleanup is not True or o.populated is not False
            or o.reservations!=("reserve","release")):
        refuse("invalid_cleanup_evidence", "Cancellation or cleanup not verified")
    for name in ("live_tasks","active","unverified","oom_kills","task_denials"):
        if type(getattr(o,name)) is not int or getattr(o,name)!=0:
            refuse("invalid_cleanup_evidence",name)
    if (type(o.launches) is not int or o.launches!=1
            or type(o.memory_max) is not int or o.memory_max!=binding.memory_max
            or type(o.tasks_max) is not int or o.tasks_max!=binding.tasks_max
            or type(o.memory_peak) is not int or not 0<=o.memory_peak<=binding.memory_max):
        refuse("invalid_cleanup_evidence","Resource witness mismatch")
    evidence=asdict(o)
    del evidence["result"]  # Partial output is never a committed application result.
    evidence["reservations"]=list(o.reservations)
    return canonical({"contract":CLEANUP_CONTRACT,
                      "identity_sha256":digest(identity.canonical()),
                      "binding_sha256":binding.policy_sha256,
                      "evidence":evidence})


@dataclass(frozen=True)
class OrphanObservation:
    """Surviving trusted scope owner's observations, never request JSON.

    The owner must retain exclusive control and bind the known invocation to
    its actual job before supervisor loss. This is not a discovery protocol,
    hostile-host attestation, or proof of an allocator refund.
    """
    identity_sha256: str
    scope_sha256: str
    job_id: str
    supervisor_pid: int
    native_pid: int
    supervisor_returncode: int
    child_exit_signal: int
    membership_verified: bool
    survived_supervisor_loss: bool
    child_pidfd_exit: bool
    child_reaped: bool
    group_removed: bool
    populated: bool
    members_empty: bool
    live_tasks: int
    memory_max: int
    tasks_max: int


def checked_orphan_cleanup(binding,identity,observation):
    if (type(binding) is not Binding or not binding.matches(identity)
            or type(observation) is not OrphanObservation):
        refuse("invalid_cleanup_evidence","Orphan binding or observation mismatch")
    o=observation
    if (o.identity_sha256!=digest(identity.canonical())
            or type(o.scope_sha256) is not str or not re.fullmatch(r"[0-9a-f]{64}",o.scope_sha256)
            or type(o.job_id) is not str or not re.fullmatch(r"job-[0-9a-f]{32}",o.job_id)):
        refuse("invalid_cleanup_evidence","Orphan identity or scope witness")
    for name in ("supervisor_pid","native_pid"):
        if type(getattr(o,name)) is not int or not 1<=getattr(o,name)<=2**31-1:
            refuse("invalid_cleanup_evidence",name)
    if (o.supervisor_pid==o.native_pid
            or type(o.supervisor_returncode) is not int or o.supervisor_returncode!=-9
            or type(o.child_exit_signal) is not int or o.child_exit_signal!=9):
        refuse("invalid_cleanup_evidence","Process exit identity")
    for name in ("membership_verified","survived_supervisor_loss","child_pidfd_exit",
                 "child_reaped","group_removed","members_empty"):
        if getattr(o,name) is not True:
            refuse("invalid_cleanup_evidence",name)
    if (o.populated is not False or type(o.live_tasks) is not int or o.live_tasks!=0
            or type(o.memory_max) is not int or o.memory_max!=binding.memory_max
            or type(o.tasks_max) is not int or o.tasks_max!=binding.tasks_max):
        refuse("invalid_cleanup_evidence","Kernel retirement or limits mismatch")
    return canonical({"contract":ORPHAN_CONTRACT,
                      "identity_sha256":digest(identity.canonical()),
                      "binding_sha256":binding.policy_sha256,
                      "evidence":asdict(o)})


def decode_cleanup(binding,identity,raw):
    from journal import JournalRefusal
    try:
        item=json.loads(raw)
        evidence=dict(item["evidence"])
        if item["contract"]==ORPHAN_CONTRACT:
            expected=checked_orphan_cleanup(binding,identity,OrphanObservation(**evidence))
        elif item["contract"]==CLEANUP_CONTRACT:
            if type(evidence["reservations"]) is not list:
                refuse("invalid_cleanup_evidence","Noncanonical reservations")
            evidence["reservations"]=tuple(evidence["reservations"])
            expected=checked_cleanup(binding,identity,Observation(result=b"",**evidence))
        else:
            refuse("invalid_cleanup_evidence","Unknown cleanup contract")
        if expected!=raw:
            refuse("invalid_cleanup_evidence","Noncanonical or substituted cleanup")
    except (ValueError,TypeError,KeyError,UnicodeError) as exc:
        raise JournalRefusal("corrupt_cleanup_evidence","Cleanup witness verification failed") from exc
    return item


class CleanupJournal(Journal):
    """New opt-in schema, same store path; no silent migration or shadow store."""
    def _initialize(self):
        with self._transaction(create=True) as db:
            objects=db.execute("SELECT name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall()
            if not objects:
                db.execute("CREATE TABLE meta (schema_version INTEGER NOT NULL CHECK(schema_version=2))")
                for statement in DDL[1:]:
                    db.execute(statement)
                db.execute(CLEANUP_DDL)
                db.execute("INSERT INTO meta VALUES (?)",(SCHEMA_V2,))
            self._schema(db)

    @staticmethod
    def _schema(db):
        objects=db.execute("SELECT name,type FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall()
        if sorted(objects)!=[("cleanups","table"),("executions","table"),("meta","table"),("results","table")]:
            refuse("store_schema_mismatch","Expected explicit v2 cleanup schema")
        if db.execute("SELECT schema_version FROM meta LIMIT 2").fetchall()!=[(SCHEMA_V2,)]:
            refuse("store_schema_mismatch","Unsupported private journal version")

    @staticmethod
    def _cleanup_row(db,identity):
        row=db.execute("SELECT length(payload),cleanup_sha256 FROM cleanups "
                       "WHERE owner=? AND execution_id=? AND generation=?",Journal._key(identity)).fetchone()
        if row is None:
            return None
        size,expected=row
        if type(size) is not int or not 1<=size<=MAX_RESULT:
            refuse("corrupt_cleanup_evidence","Cleanup witness bound")
        raw,=db.execute("SELECT payload FROM cleanups WHERE owner=? AND execution_id=? AND generation=?",
                        Journal._key(identity)).fetchone()
        if type(raw) is not bytes or digest(raw)!=expected:
            refuse("corrupt_cleanup_evidence","Cleanup digest mismatch")
        return raw,expected

    @staticmethod
    def _row(db,identity):
        state,result=Journal._row(db,identity)
        if CleanupJournal._cleanup_row(db,identity) is not None and state!="RUNNING":
            refuse("corrupt_cleanup_evidence","Cleanup conflicts with execution state")
        return state,result

    @staticmethod
    def _change(db,identity,expected,target):
        if CleanupJournal._cleanup_row(db,identity) is not None:
            refuse("cleanup_already_recorded","Cleanup evidence prevents result commitment or transition")
        Journal._change(db,identity,expected,target)

    def record_cleanup(self,identity,raw):
        return self._record_cleanup(identity,raw,"reconcile_cleanup",CLEANUP_CONTRACT)

    def record_orphan_cleanup(self,identity,raw):
        return self._record_cleanup(identity,raw,"reconcile_orphan_cleanup",ORPHAN_CONTRACT)

    def _record_cleanup(self,identity,raw,action,contract):
        self._authority(identity,action)
        if type(raw) is not bytes or not 1<=len(raw)<=MAX_RESULT:
            refuse("invalid_cleanup_evidence","Bounded immutable cleanup witness required")
        try:
            item=json.loads(raw)
            if type(item) is not dict or item.get("contract")!=contract or canonical(item)!=raw:
                refuse("invalid_cleanup_evidence","Wrong or noncanonical cleanup contract")
        except (ValueError,TypeError,UnicodeError,RecursionError):
            refuse("invalid_cleanup_evidence","Wrong or noncanonical cleanup contract")
        with self._transaction() as db:
            self._schema(db)
            self._authority(identity,action)
            state,_=self._row(db,identity)
            if state!="RUNNING":
                refuse("invalid_transition","Only unresolved RUNNING can record cleanup")
            if self._cleanup_row(db,identity) is not None:
                refuse("cleanup_already_recorded","Cleanup witness is immutable")
            db.execute("INSERT INTO cleanups VALUES (?,?,?,?,?)",
                       (*self._key(identity),raw,digest(raw)))
        return digest(raw)

    def inspect_cleanup(self,identity):
        self._authority(identity,"inspect")
        with self._transaction(write=False) as db:
            self._schema(db)
            self._authority(identity,"inspect")
            self._row(db,identity)
            return self._cleanup_row(db,identity)


class CleanupRuntimeJournal(RuntimeJournal):
    """Records verified local release without granting a durable refund.

    The execution remains RUNNING/UNRESOLVED. The witness is not a successful
    receipt, retry token, terminal cancellation, external-effect evidence or
    authority to allocate a new generation.
    """
    _journal_type=CleanupJournal

    def _finish(self,identity,packet,observation):
        if type(observation) is Observation and observation.reason=="cancelled":
            raw=checked_cleanup(self._binding,identity,observation)
            self._journal.record_cleanup(identity,raw)
            refuse("execution_cancelled","Verified local cleanup recorded; application outcome unresolved")
        return super()._finish(identity,packet,observation)

    def reconcile_orphan(self,identity,observation):
        """Explicit host-only action after independently verified retirement."""
        raw=checked_orphan_cleanup(self._binding,identity,observation)
        return self._journal.record_orphan_cleanup(identity,raw)

    def inspect(self,identity):
        item=self._journal.inspect_cleanup(identity)
        if item is None:
            return super().inspect(identity)
        raw,checksum=item
        cleanup=decode_cleanup(self._binding,identity,raw)
        record={"state":"RUNNING","disposition":"UNRESOLVED",
                "reservation_disposition":"VERIFIED_LOCAL_RELEASE",
                "cleanup_sha256":checksum,"cleanup":cleanup}
        if cleanup["contract"]==ORPHAN_CONTRACT:
            # The lost supervisor did not witness its local release callback.
            record["reservation_disposition"]="UNRESOLVED"
            record["resource_cleanup_disposition"]="VERIFIED_KERNEL_RETIREMENT"
        return record
