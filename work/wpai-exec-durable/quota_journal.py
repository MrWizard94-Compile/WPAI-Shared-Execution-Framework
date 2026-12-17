"""S3e1: explicit durable logical quota, not an OS resource allocator.

One private v3 store has a fixed reviewed binding and bounded slot capacity.
Intent and slot charge share a transaction. A separately authorized release
requires durable verified result or local cancellation evidence. Unknown
work remains charged unless a distinct authorized settlement is supported.
"""
import json

from journal import DDL, ExecutionIdentity, RESULT_STATES, digest, refuse
from runtime_journal import Binding, canonical, decode_receipt
from cleanup_journal import (CLEANUP_DDL, CLEANUP_CONTRACT, ORPHAN_CONTRACT, CleanupJournal,
                             CleanupRuntimeJournal, decode_cleanup)

QUOTA_DDL="""CREATE TABLE quota (
    owner TEXT NOT NULL, execution_id TEXT NOT NULL, generation INTEGER NOT NULL,
    identity_sha256 TEXT NOT NULL, state TEXT NOT NULL,
    evidence_sha256 TEXT,
    PRIMARY KEY(owner,execution_id,generation),
    FOREIGN KEY(owner,execution_id,generation) REFERENCES executions(owner,execution_id,generation),
    CHECK(state IN ('HELD','RELEASED')),
    CHECK((state='HELD' AND evidence_sha256 IS NULL) OR
          (state='RELEASED' AND evidence_sha256 IS NOT NULL)))"""


TERMINAL_STATES=frozenset({"CANCELLED","REFUSED"})


def terminal_digest(identity,state):
    if state not in TERMINAL_STATES:
        refuse("invalid_transition","Pre-start terminal state required")
    return digest(canonical({"contract":"wpai.execution.prestart-terminal.v1",
                             "identity_sha256":digest(identity.canonical()),"state":state}))


class QuotaJournal(CleanupJournal):
    _schema_version=3
    _quota_contract="wpai.execution.quota.v1"
    _result_decoder=staticmethod(decode_receipt)
    _extra_ddl=()
    _extra_tables=()

    def __init__(self,directory,authorize,*,binding,slots,create=False):
        if type(binding) is not Binding or type(slots) is not int or not 1<=slots<=64:
            refuse("invalid_quota","Fixed reviewed binding and 1–64 slots required")
        self._binding=binding
        self._slots=slots
        self._policy=canonical({"contract":self._quota_contract,
            "binding_sha256":binding.policy_sha256,"slots":slots})
        super().__init__(directory,authorize,create=create)

    def _initialize(self):
        with self._transaction(create=True) as db:
            objects=db.execute("SELECT name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall()
            if not objects:
                db.execute(f"CREATE TABLE meta (schema_version INTEGER NOT NULL CHECK(schema_version={self._schema_version}), policy BLOB NOT NULL)")
                for statement in DDL[1:]:
                    db.execute(statement)
                db.execute(CLEANUP_DDL)
                db.execute(QUOTA_DDL)
                for statement in self._extra_ddl:
                    db.execute(statement)
                db.execute("INSERT INTO meta VALUES (?,?)",(self._schema_version,self._policy))
            self._schema(db)

    def _schema(self,db):
        objects=db.execute("SELECT name,type FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall()
        if sorted(objects)!=sorted((n,"table") for n in ("cleanups","executions","meta","quota","results",*self._extra_tables)):
            refuse("store_schema_mismatch","Expected explicit quota schema")
        if db.execute("SELECT schema_version,policy FROM meta LIMIT 2").fetchall()!=[(self._schema_version,self._policy)]:
            refuse("store_schema_mismatch","Fixed quota policy mismatch")
        # Every recorded execution must have exactly one charge, including
        # historical releases. Never count a missing/mismatched row as free.
        missing=db.execute("SELECT 1 FROM executions e LEFT JOIN quota q USING(owner,execution_id,generation) "
            "WHERE q.owner IS NULL OR q.identity_sha256!=e.identity_sha256 LIMIT 1").fetchone()
        if missing or db.execute("PRAGMA foreign_key_check").fetchone():
            refuse("corrupt_quota","Missing, substituted or orphaned charge")
        bad=db.execute("SELECT 1 FROM quota q JOIN executions e USING(owner,execution_id,generation) "
            "LEFT JOIN results r USING(owner,execution_id,generation) "
            "LEFT JOIN cleanups c USING(owner,execution_id,generation) "
            "WHERE (q.state='RELEASED' AND NOT ("
            "(e.state IN ('COMMITTED','ACKNOWLEDGED','RETIRED') AND r.result_sha256 IS NOT NULL AND q.evidence_sha256=r.result_sha256) "
            "OR (e.state='RUNNING' AND c.cleanup_sha256 IS NOT NULL AND q.evidence_sha256=c.cleanup_sha256) "
            "OR (e.state IN ('CANCELLED','REFUSED') AND q.evidence_sha256 IS NOT NULL))) "
            "OR q.state NOT IN ('HELD','RELEASED') LIMIT 1").fetchone()
        if bad:
            refuse("corrupt_quota","Release evidence mismatch")
        # A matching stored checksum alone cannot authorize reuse of capacity.
        for raw,checksum,evidence in db.execute(
                "SELECT e.identity,e.identity_sha256,q.evidence_sha256 FROM quota q "
                "JOIN executions e USING(owner,execution_id,generation) WHERE q.state='RELEASED'"):
            try:
                fields=json.loads(raw)
                fields.pop("schema")
                identity=ExecutionIdentity(**fields)
                if identity.canonical()!=raw or digest(raw)!=checksum or not self._binding.matches(identity):
                    refuse("corrupt_quota","Released identity mismatch")
            except (ValueError,TypeError,KeyError,UnicodeError,RecursionError):
                refuse("corrupt_quota","Malformed released identity")
            if self._verified_release(db,identity,mode="audit")!=evidence:
                refuse("corrupt_quota","Released witness mismatch")
        if db.execute("SELECT count(*) FROM quota WHERE state='HELD'").fetchone()[0]>self._slots:
            refuse("corrupt_quota","Capacity exceeded")

    def _reserve_intent(self,db,identity):
        if not self._binding.matches(identity):
            refuse("identity_mismatch","Quota binding mismatch")
        if identity.generation>1:
            prior=db.execute("SELECT state FROM quota WHERE owner=? AND execution_id=? AND generation=?",
                             (identity.owner,identity.execution_id,identity.generation-1)).fetchone()
            if prior!=("RELEASED",):
                refuse("quota_unreleased","Previous generation charge must be released")
        held=db.execute("SELECT count(*) FROM quota WHERE state='HELD'").fetchone()[0]
        if held>=self._slots:
            refuse("quota_exhausted","No durable logical capacity available")
        db.execute("INSERT INTO quota VALUES (?,?,?,?,?,NULL)",
                   (*self._key(identity),digest(identity.canonical()),"HELD"))

    def _verified_release(self,db,identity,*,mode="local"):
        state,result=self._row(db,identity)
        if mode in ("terminal","audit") and state in TERMINAL_STATES:
            return terminal_digest(identity,state)
        if mode in ("local","audit") and state in RESULT_STATES:
            raw,checksum=result
            self._result_decoder(self._binding,identity,raw)
            return checksum
        if state=="RUNNING":
            item=self._cleanup_row(db,identity)
            if item is not None:
                raw,checksum=item
                contract=decode_cleanup(self._binding,identity,raw)["contract"]
                if ((mode in ("local","audit") and contract==CLEANUP_CONTRACT)
                        or (mode in ("orphan","audit") and contract==ORPHAN_CONTRACT)):
                    return checksum
        refuse("release_unverified","No verified evidence for this release authority")

    def release(self,identity,expected_evidence_sha256):
        return self._release(identity,expected_evidence_sha256,"release_quota","local")

    def release_terminal(self,identity,expected_evidence_sha256):
        return self._release(identity,expected_evidence_sha256,"release_terminal_quota","terminal")

    def release_orphan(self,identity,expected_evidence_sha256):
        return self._release(identity,expected_evidence_sha256,"release_orphan_quota","orphan")

    def _release(self,identity,expected_evidence_sha256,action,mode):
        self._authority(identity,action)
        with self._transaction() as db:
            self._schema(db)
            self._authority(identity,action)
            checksum=self._verified_release(db,identity,mode=mode)
            if expected_evidence_sha256!=checksum:
                refuse("result_mismatch","Exact durable evidence digest required")
            count=db.execute("UPDATE quota SET state='RELEASED',evidence_sha256=? "
                "WHERE owner=? AND execution_id=? AND generation=? AND state='HELD'",
                (checksum,*self._key(identity))).rowcount
            if count!=1:
                refuse("quota_already_released","Charge not held")
        return checksum

    def inspect_quota(self,identity):
        self._authority(identity,"inspect")
        with self._transaction(write=False) as db:
            self._schema(db)
            self._authority(identity,"inspect")
            self._row(db,identity)
            row=db.execute("SELECT state,evidence_sha256 FROM quota "
                "WHERE owner=? AND execution_id=? AND generation=?",self._key(identity)).fetchone()
            if row is not None and row[0]=="RELEASED" and self._verified_release(db,identity,mode="audit")!=row[1]:
                refuse("corrupt_quota","Released evidence failed validation")
            held=db.execute("SELECT count(*) FROM quota WHERE state='HELD'").fetchone()[0]
            return {"charge":row[0] if row else "ABSENT",
                    "release_evidence_sha256":row[1] if row else None,
                    "capacity":self._slots,"held":held,"available":self._slots-held}


class QuotaRuntimeJournal(CleanupRuntimeJournal):
    """Host-selected v3 store. No implicit release on restart or dispatch."""
    _quota_type=QuotaJournal
    def __init__(self,directory,binding,authorize,dispatch,verify_result,*,slots,create=False):
        self._journal_type=lambda directory,auth,create=False:self._quota_type(
            directory,auth,binding=binding,slots=slots,create=create)
        super().__init__(directory,binding,authorize,dispatch,verify_result,create=create)

    def release_quota(self,identity,expected_evidence_sha256):
        return self._journal.release(identity,expected_evidence_sha256)

    def terminate_before_start(self,identity,disposition):
        """Trusted host only; INTENT compare-and-set excludes started work."""
        if disposition=="CANCELLED":
            self._journal.cancel_before_start(identity)
        elif disposition=="REFUSED":
            self._journal.refuse_before_start(identity)
        else:
            refuse("invalid_transition","Expected CANCELLED or REFUSED")
        return terminal_digest(identity,disposition)

    def inspect_terminal(self,identity):
        record=self._journal.inspect(identity)
        if record.state not in TERMINAL_STATES:
            refuse("invalid_transition","Pre-start terminal state required")
        return {"state":record.state,"terminal_sha256":terminal_digest(identity,record.state),
                "dispatch_started":False}

    def release_terminal_quota(self,identity,expected_evidence_sha256):
        return self._journal.release_terminal(identity,expected_evidence_sha256)

    def release_orphan_quota(self,identity,expected_evidence_sha256):
        """Release logical capacity only, not the lost supervisor's callback."""
        return self._journal.release_orphan(identity,expected_evidence_sha256)

    def inspect_quota(self,identity):
        return self._journal.inspect_quota(identity)
