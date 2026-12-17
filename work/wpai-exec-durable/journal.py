"""S3a: opt-in durable execution identity and private result journal.

No registered operation, scheduling, retry, external effects or automatic replay.
Trusted host owns the private directory and provides current authority. SQLite
FULL transactions cover this database only; no claim of atomic external effects.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3


SCHEMA = 1
MAX_RESULT = 512 * 1024
MAX_GENERATION = 2**63 - 1
STATES = frozenset({"INTENT", "RUNNING", "COMMITTED", "ACKNOWLEDGED",
                    "RETIRED", "CANCELLED", "REFUSED"})
RESULT_STATES = frozenset({"COMMITTED", "ACKNOWLEDGED", "RETIRED"})


class JournalRefusal(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def refuse(code, message):
    raise JournalRefusal(code, message)


def digest(data):
    return sha256(data).hexdigest()


@dataclass(frozen=True)
class ExecutionIdentity:
    owner: str
    execution_id: str
    operation_id: str
    operation_version: str
    artifact_sha256: str
    policy_sha256: str
    grant_sha256: str
    input_sha256: str
    generation: int

    def __post_init__(self):
        for key in ("owner", "execution_id", "operation_id", "operation_version"):
            value = getattr(self, key)
            if type(value) is not str or not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", value):
                refuse("invalid_identity", key)
        for key in ("artifact_sha256", "policy_sha256", "grant_sha256", "input_sha256"):
            value = getattr(self, key)
            if type(value) is not str or not re.fullmatch(r"[0-9a-f]{64}", value):
                refuse("invalid_identity", key)
        if type(self.generation) is not int or not 1 <= self.generation <= MAX_GENERATION:
            refuse("invalid_generation", "Generation must be a positive signed 64-bit integer")

    def canonical(self):
        return json.dumps({"schema": SCHEMA, **asdict(self)}, sort_keys=True,
                          separators=(",", ":"), ensure_ascii=True).encode("ascii")


@dataclass(frozen=True)
class Recovery:
    disposition: str
    state: str | None
    identity_sha256: str
    result: bytes | None = None
    result_sha256: str | None = None


DDL = (
    """CREATE TABLE meta (schema_version INTEGER NOT NULL CHECK(schema_version=1))""",
    """CREATE TABLE executions (
         owner TEXT NOT NULL, execution_id TEXT NOT NULL, generation INTEGER NOT NULL,
         identity BLOB NOT NULL, identity_sha256 TEXT NOT NULL, state TEXT NOT NULL,
         PRIMARY KEY(owner, execution_id, generation),
         CHECK(generation >= 1),
         CHECK(state IN ('INTENT','RUNNING','COMMITTED','ACKNOWLEDGED','RETIRED','CANCELLED','REFUSED')))""",
    """CREATE TABLE results (
         owner TEXT NOT NULL, execution_id TEXT NOT NULL, generation INTEGER NOT NULL,
         payload BLOB NOT NULL, result_sha256 TEXT NOT NULL,
         PRIMARY KEY(owner, execution_id, generation),
         FOREIGN KEY(owner,execution_id,generation) REFERENCES executions(owner,execution_id,generation))""",
)


class Journal:
    """Single private host database. Authority callback is consulted every time.

    No request can select a database path. The host must provision the
    directory, ACLs and current authorization callback out of band. This
    class does not authenticate a caller or independently verify OS cleanup.
    """
    def __init__(self, directory: Path, authorize, *, create=False):
        if not callable(authorize):
            refuse("authority_required", "Current host authority callback required")
        self._authorize = authorize
        self._path = Path(directory).resolve(strict=True) / "execution-v1.sqlite3"
        if not self._path.parent.is_dir() or self._path.is_symlink():
            refuse("invalid_store", "Host-owned private directory required")
        if create:
            self._initialize()
        else:
            with self._connection() as db:
                self._schema(db)

    @contextmanager
    def _connection(self, *, create=False):
        mode = "rwc" if create else "rw"
        try:
            db = sqlite3.connect(self._path.as_uri() + "?mode=" + mode, uri=True,
                                 isolation_level=None, timeout=2.0)
        except sqlite3.Error as exc:
            raise JournalRefusal("store_unavailable", "Cannot open existing private journal") from exc
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA synchronous=FULL")
            if db.execute("PRAGMA synchronous").fetchone() != (2,):
                refuse("store_unavailable", "FULL durability setting unavailable")
            if db.execute("PRAGMA journal_mode").fetchone() != ("delete",):
                refuse("store_unavailable", "Expected rollback-journal mode")
            yield db
        except sqlite3.DatabaseError as exc:
            raise JournalRefusal("store_unavailable", "Journal database failure") from exc
        finally:
            db.close()

    @contextmanager
    def _transaction(self, *, create=False, write=True):
        with self._connection(create=create) as db:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            try:
                yield db
                db.execute("COMMIT")
            except BaseException:
                if db.in_transaction:
                    db.execute("ROLLBACK")
                raise

    def _initialize(self):
        with self._transaction(create=True) as db:
            objects = db.execute("SELECT name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall()
            if not objects:
                for statement in DDL:
                    db.execute(statement)
                db.execute("INSERT INTO meta VALUES (?)", (SCHEMA,))
            self._schema(db)

    @staticmethod
    def _schema(db):
        objects = db.execute("SELECT name,type FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall()
        if sorted(objects) != [("executions","table"),("meta","table"),("results","table")]:
            refuse("store_schema_mismatch", "Unknown schema or unexpected objects")
        if db.execute("SELECT schema_version FROM meta LIMIT 2").fetchall() != [(SCHEMA,)]:
            refuse("store_schema_mismatch", "Unsupported private journal version")

    def _authority(self, identity, action):
        if type(identity) is not ExecutionIdentity or self._authorize(identity, action) is not True:
            refuse("authority_denied", "Current host authority refused")

    @staticmethod
    def _key(identity):
        return identity.owner, identity.execution_id, identity.generation

    @staticmethod
    def _row(db, identity):
        key = Journal._key(identity)
        row = db.execute(
            "SELECT identity,identity_sha256,state FROM executions WHERE owner=? AND execution_id=? AND generation=?",
            key).fetchone()
        result = db.execute(
            "SELECT length(payload),result_sha256 FROM results WHERE owner=? AND execution_id=? AND generation=?",
            key).fetchone()
        if row is None:
            if result is not None:
                refuse("corrupt_record", "Orphaned result")
            return None, None
        stored, stored_digest, state = row
        if type(stored) is not bytes or digest(stored) != stored_digest or state not in STATES:
            refuse("corrupt_record", "Identity/state integrity failure")
        if stored != identity.canonical():
            refuse("identity_mismatch", "Requested identity differs from durable identity")
        if (state in RESULT_STATES) != (result is not None):
            refuse("corrupt_record", "State/result mismatch")
        if result is not None:
            size, expected = result
            if type(size) is not int or not 0 <= size <= MAX_RESULT:
                refuse("corrupt_record", "Result bound violated")
            payload, = db.execute(
                "SELECT payload FROM results WHERE owner=? AND execution_id=? AND generation=?", key).fetchone()
            if type(payload) is not bytes or digest(payload) != expected:
                refuse("corrupt_record", "Result digest mismatch")
            result = (payload, expected)
        return state, result

    @staticmethod
    def _latest(db, identity):
        return db.execute("SELECT generation,state FROM executions WHERE owner=? AND execution_id=? "
                          "ORDER BY generation DESC LIMIT 1", (identity.owner, identity.execution_id)).fetchone()

    def admit(self, identity, *, expected_generation):
        """Durable intent; duplicate delivery returns refusal, never launch."""
        self._authority(identity, "admit")
        if (type(expected_generation) is not int or expected_generation < 0
                or identity.generation != expected_generation + 1):
            refuse("stale_generation", "Generation must advance exactly once")
        with self._transaction() as db:
            self._schema(db)
            self._authority(identity, "admit")
            state, _ = self._row(db, identity)
            if state is not None:
                refuse("duplicate_delivery", "Execution generation already recorded")
            latest = self._latest(db, identity)
            if latest is None:
                if expected_generation != 0:
                    refuse("stale_generation", "Missing previous generation")
            elif latest != (expected_generation, "RETIRED"):
                refuse("stale_generation", "Previous generation is not retired")
            payload = identity.canonical()
            db.execute("INSERT INTO executions VALUES (?,?,?,?,?,?)",
                       (*self._key(identity), payload, digest(payload), "INTENT"))
            self._reserve_intent(db,identity)

    def _reserve_intent(self,db,identity):
        """Opt-in subclasses may reserve capacity in the admission transaction."""

    def _transition(self, identity, expected, target, action):
        self._authority(identity, action)
        with self._transaction() as db:
            self._schema(db)
            self._authority(identity, action)
            state, _ = self._row(db, identity)
            if state != expected:
                refuse("invalid_transition", f"Expected {expected}; found {state}")
            self._change(db, identity, expected, target)

    @staticmethod
    def _change(db, identity, expected, target):
        changed = db.execute("UPDATE executions SET state=? WHERE owner=? AND execution_id=? "
                             "AND generation=? AND state=?",
                             (target, *Journal._key(identity), expected)).rowcount
        if changed != 1:
            refuse("stale_generation", "Compare-and-set failed")

    def start(self, identity):
        """Record RUNNING before dispatch; the journal itself never dispatches."""
        self._transition(identity, "INTENT", "RUNNING", "start")

    def commit_result(self, identity, result):
        """Atomically commit bounded private result bytes and state.

        Result bytes are the sole transactional effect in S3a. A trusted caller
        must establish runtime result validity and cleanup independently.
        """
        self._authority(identity, "commit")
        if type(result) is not bytes or len(result) > MAX_RESULT:
            refuse("invalid_result", "Bounded immutable result bytes required")
        with self._transaction() as db:
            self._schema(db)
            self._authority(identity, "commit")
            state, _ = self._row(db, identity)
            if state != "RUNNING":
                refuse("invalid_transition", "Only RUNNING can commit")
            db.execute("INSERT INTO results VALUES (?,?,?,?,?)",
                       (*self._key(identity), result, digest(result)))
            self._change(db, identity, "RUNNING", "COMMITTED")
        return digest(result)

    def acknowledge(self, identity, expected_result_sha256):
        self._authority(identity, "acknowledge")
        with self._transaction() as db:
            self._schema(db)
            self._authority(identity, "acknowledge")
            state, result = self._row(db, identity)
            if state != "COMMITTED" or result is None:
                refuse("invalid_transition", "Committed result required")
            if expected_result_sha256 != result[1]:
                refuse("result_mismatch", "Acknowledgment must match committed digest")
            self._change(db, identity, "COMMITTED", "ACKNOWLEDGED")

    def retire(self, identity):
        self._transition(identity, "ACKNOWLEDGED", "RETIRED", "retire")

    def cancel_before_start(self, identity):
        self._transition(identity, "INTENT", "CANCELLED", "cancel")

    def refuse_before_start(self, identity):
        self._transition(identity, "INTENT", "REFUSED", "refuse")

    def inspect(self, identity):
        """Cold read only. Uncertain work is unresolved, never auto-replayed."""
        self._authority(identity, "inspect")
        with self._transaction(write=False) as db:
            self._schema(db)
            self._authority(identity, "inspect")
            state, result = self._row(db, identity)
            identity_hash = digest(identity.canonical())
            if state is None:
                return Recovery("ABSENT", None, identity_hash)
            if state in ("INTENT", "RUNNING"):
                return Recovery("UNRESOLVED", state, identity_hash)
            if state in RESULT_STATES:
                return Recovery("VERIFIED_RESULT", state, identity_hash, *result)
            return Recovery(state, state, identity_hash)
