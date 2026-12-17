"""S3e3: explicit permanent abandonment of a previously running execution.

A closure is a host-authorized lifecycle decision, not proof of application
failure, success, rollback, or external effect absence. Requires verified
cleanup AND settled logical capacity. Does not permit replay or a generation
advance. Preserve the historical RUNNING journal record and all evidence.
"""
import json

from journal import ExecutionIdentity, MAX_RESULT, digest, refuse
from runtime_journal import canonical
from cleanup_journal import decode_cleanup
from quota_journal import QuotaJournal, QuotaRuntimeJournal

CLOSURE_DDL="""CREATE TABLE closures (
    owner TEXT NOT NULL, execution_id TEXT NOT NULL, generation INTEGER NOT NULL,
    payload BLOB NOT NULL, closure_sha256 TEXT NOT NULL,
    PRIMARY KEY(owner,execution_id,generation),
    FOREIGN KEY(owner,execution_id,generation) REFERENCES executions(owner,execution_id,generation))"""


class ClosureJournal(QuotaJournal):
    _schema_version=4
    _extra_ddl=(CLOSURE_DDL,)
    _extra_tables=("closures",)

    def _closure_payload(self,db,identity):
        state,_=self._row(db,identity)
        if state!="RUNNING":
            refuse("closure_unverified","Previously running execution required")
        item=self._cleanup_row(db,identity)
        if item is None:
            refuse("closure_unverified","Verified retirement evidence required")
        raw,checksum=item
        cleanup=decode_cleanup(self._binding,identity,raw)
        quota=db.execute("SELECT state,evidence_sha256 FROM quota WHERE owner=? "
                         "AND execution_id=? AND generation=?",self._key(identity)).fetchone()
        if quota!=("RELEASED",checksum):
            refuse("closure_unverified","Logical capacity must already be settled")
        return canonical({"contract":"wpai.execution.abandonment.v1",
            "identity_sha256":digest(identity.canonical()),
            "binding_sha256":self._binding.policy_sha256,
            "cleanup_sha256":checksum,"cleanup_contract":cleanup["contract"],
            "quota_release_evidence_sha256":quota[1],
            "lifecycle_disposition":"TERMINAL_ABANDONED",
            "application_outcome":"UNRESOLVED","retry_authorized":False})

    def _read_closure(self,db,identity):
        key=self._key(identity)
        row=db.execute("SELECT length(payload),closure_sha256 FROM closures "
                       "WHERE owner=? AND execution_id=? AND generation=?",key).fetchone()
        if row is None:
            return None
        size,checksum=row
        if type(size) is not int or not 1<=size<=MAX_RESULT:
            refuse("corrupt_closure","Closure evidence bound")
        raw,=db.execute("SELECT payload FROM closures WHERE owner=? AND execution_id=? AND generation=?",key).fetchone()
        if type(raw) is not bytes or digest(raw)!=checksum or raw!=self._closure_payload(db,identity):
            refuse("corrupt_closure","Closure evidence mismatch")
        return {"closure_sha256":checksum,"closure":json.loads(raw)}

    def _schema(self,db):
        super()._schema(db)
        for raw,checksum in db.execute("SELECT e.identity,e.identity_sha256 FROM closures c "
                                      "JOIN executions e USING(owner,execution_id,generation)"):
            try:
                fields=json.loads(raw)
                fields.pop("schema")
                identity=ExecutionIdentity(**fields)
                if identity.canonical()!=raw or digest(raw)!=checksum or not self._binding.matches(identity):
                    refuse("corrupt_closure","Closure identity mismatch")
            except (ValueError,TypeError,KeyError,UnicodeError,RecursionError):
                refuse("corrupt_closure","Malformed closure identity")
            self._read_closure(db,identity)

    def abandon(self,identity,expected_cleanup_sha256):
        self._authority(identity,"abandon_execution")
        with self._transaction() as db:
            self._schema(db)
            self._authority(identity,"abandon_execution")
            if self._read_closure(db,identity) is not None:
                refuse("execution_already_abandoned","Immutable terminal decision already recorded")
            raw=self._closure_payload(db,identity)
            if json.loads(raw)["cleanup_sha256"]!=expected_cleanup_sha256:
                refuse("result_mismatch","Exact committed cleanup digest required")
            checksum=digest(raw)
            db.execute("INSERT INTO closures VALUES (?,?,?,?,?)",(*self._key(identity),raw,checksum))
        return checksum

    def inspect_closure(self,identity):
        self._authority(identity,"inspect")
        with self._transaction(write=False) as db:
            self._schema(db)
            self._authority(identity,"inspect")
            self._row(db,identity)
            return self._read_closure(db,identity)


class ClosureRuntimeJournal(QuotaRuntimeJournal):
    """Opt-in v4. Older readers refuse rather than omit terminal decisions."""
    _quota_type=ClosureJournal

    def abandon_execution(self,identity,expected_cleanup_sha256):
        return self._journal.abandon(identity,expected_cleanup_sha256)

    def inspect(self,identity):
        # Read the immutable terminal decision first. If present, cleanup and
        # settlement cannot subsequently change under the trusted store API.
        closure=self._journal.inspect_closure(identity)
        record=super().inspect(identity)
        if closure is not None:
            record.update(closure)
            record["lifecycle_disposition"]="TERMINAL_ABANDONED"
        return record
