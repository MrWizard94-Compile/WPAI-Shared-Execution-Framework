"""S3a real process interruption tests and fail-closed negative controls."""
from contextlib import closing
from dataclasses import replace
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from journal import ExecutionIdentity, Journal, JournalRefusal, digest, MAX_RESULT

RESULT = b"\x00verified computation\xff"
IDENTITY = ExecutionIdentity("owner","job","op.graph","1.0.0",digest(b"artifact"),
                             digest(b"policy"),digest(b"grant"),digest(b"input"),1)


def authority(identity, action):
    return identity == IDENTITY or identity == replace(IDENTITY,generation=2)


class DurableTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.journal = Journal(self.root,authority,create=True)

    def refusal(self, code, action):
        with self.assertRaises(JournalRefusal) as exc:
            action()
        self.assertEqual(exc.exception.code, code)

    def committed(self):
        self.journal.admit(IDENTITY,expected_generation=0)
        self.journal.start(IDENTITY)
        self.assertEqual(self.journal.commit_result(IDENTITY,RESULT),digest(RESULT))

    def test_transitions_duplicate_and_generation(self):
        self.committed()
        self.refusal("duplicate_delivery",lambda:self.journal.admit(IDENTITY,expected_generation=0))
        self.refusal("invalid_transition",lambda:self.journal.commit_result(IDENTITY,b"duplicate"))
        second=replace(IDENTITY,generation=2)
        self.refusal("stale_generation",lambda:self.journal.admit(second,expected_generation=1))
        self.refusal("result_mismatch",lambda:self.journal.acknowledge(IDENTITY,digest(b"wrong")))
        self.journal.acknowledge(IDENTITY,digest(RESULT))
        self.journal.retire(IDENTITY)
        self.journal.admit(second,expected_generation=1)
        self.assertEqual(self.journal.inspect(second).disposition,"UNRESOLVED")
        self.assertEqual(self.journal.inspect(IDENTITY).result,RESULT)

    def test_current_authority_and_substitution(self):
        self.committed()
        denied=Journal(self.root,lambda *_:False)
        self.refusal("authority_denied",lambda:denied.inspect(IDENTITY))
        self.refusal("authority_denied",lambda:denied.acknowledge(IDENTITY,digest(RESULT)))
        permissive=Journal(self.root,lambda *_:True)
        for field in ("operation_id","operation_version","artifact_sha256","policy_sha256","grant_sha256","input_sha256"):
            altered=replace(IDENTITY,**{field:digest(b"substitute") if field.endswith("sha256") else "other"})
            self.refusal("identity_mismatch",lambda:permissive.inspect(altered))
        self.assertEqual(permissive.inspect(replace(IDENTITY,owner="other")).disposition,"ABSENT")
        self.assertEqual(self.journal.inspect(IDENTITY).state,"COMMITTED")

    def test_cancellation_refusal_and_invalid_bounds(self):
        self.journal.admit(IDENTITY,expected_generation=0)
        self.journal.cancel_before_start(IDENTITY)
        self.assertEqual(self.journal.inspect(IDENTITY).disposition,"CANCELLED")
        self.refusal("invalid_transition",lambda:self.journal.start(IDENTITY))
        other=replace(IDENTITY,execution_id="other")
        j=Journal(self.root,lambda *_:True)
        j.admit(other,expected_generation=0)
        j.refuse_before_start(other)
        self.assertEqual(j.inspect(other).disposition,"REFUSED")
        third=replace(IDENTITY,execution_id="running")
        j.admit(third,expected_generation=0)
        j.start(third)
        self.refusal("invalid_transition",lambda:j.cancel_before_start(third))
        self.refusal("invalid_result",lambda:j.commit_result(third,b"x"*(MAX_RESULT+1)))
        self.assertEqual(j.inspect(third).disposition,"UNRESOLVED")

    def test_corrupt_result_or_missing_pair_refused(self):
        self.committed()
        path=self.root/"execution-v1.sqlite3"
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("UPDATE results SET payload=?",(b"tampered",))
        self.refusal("corrupt_record",lambda:self.journal.inspect(IDENTITY))
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("DELETE FROM results")
        self.refusal("corrupt_record",lambda:self.journal.inspect(IDENTITY))

    def test_private_store_handles_close_after_each_operation(self):
        # Windows cannot remove an open database. Explicitly remove the
        # private store after a full lifecycle and a cold inspection.
        self.committed()
        self.journal.acknowledge(IDENTITY,digest(RESULT))
        self.journal.retire(IDENTITY)
        self.assertEqual(Journal(self.root,authority).inspect(IDENTITY).result,RESULT)
        path=self.root/"execution-v1.sqlite3"
        path.unlink()
        self.assertFalse(path.exists())
        self.assertFalse((self.root/"execution-v1.sqlite3-journal").exists())

    def test_six_process_exit_windows_and_two_cold_reads(self):
        expected={
            "before_intent":("ABSENT",None),
            "after_intent":("UNRESOLVED","INTENT"),
            "before_commit":("UNRESOLVED","RUNNING"),
            "after_commit":("VERIFIED_RESULT","COMMITTED"),
            "after_ack":("VERIFIED_RESULT","ACKNOWLEDGED"),
            "after_retirement":("VERIFIED_RESULT","RETIRED"),
        }
        for phase,(disposition,state) in expected.items():
            with self.subTest(phase=phase), tempfile.TemporaryDirectory() as td:
                root=Path(td)
                Journal(root,authority,create=True)
                args=[sys.executable,"-B","-W","error",str(Path(__file__).resolve()),str(root)]
                p=subprocess.run(args+[phase],capture_output=True,timeout=10)
                self.assertEqual(p.returncode,73,p.stderr)
                cold=[]
                for _ in range(2):
                    p=subprocess.run(args+["inspect"],capture_output=True,timeout=10,check=True)
                    cold.append(json.loads(p.stdout))
                self.assertEqual(cold[0],cold[1])
                self.assertEqual((cold[0]["disposition"],cold[0]["state"]),(disposition,state))
                self.assertEqual(cold[0]["result_sha256"],digest(RESULT) if disposition=="VERIFIED_RESULT" else None)
                with closing(sqlite3.connect(root/"execution-v1.sqlite3")) as db:
                    self.assertEqual(db.execute("SELECT COUNT(*) FROM results").fetchone()[0],
                                     int(disposition=="VERIFIED_RESULT"))

    def test_two_processes_cannot_both_admit_or_commit(self):
        args=[sys.executable,"-B","-W","error",str(Path(__file__).resolve()),str(self.root)]
        def compete(phase):
            workers=[subprocess.Popen(args+[phase],stdout=subprocess.PIPE,stderr=subprocess.PIPE) for _ in range(2)]
            try:
                for p in workers:
                    p.communicate(timeout=10)
                self.assertEqual(sorted(p.returncode for p in workers),[0,42])
            finally:
                for p in workers:
                    if p.poll() is None:
                        p.kill()
                        p.communicate()
        compete("race_admit")
        self.journal.start(IDENTITY)
        compete("race_commit")
        self.assertEqual(self.journal.inspect(IDENTITY).result,RESULT)


def worker(root,phase):
    j=Journal(root,authority)
    if phase=="inspect":
        v=j.inspect(IDENTITY)
        print(json.dumps({"disposition":v.disposition,"state":v.state,"result_sha256":v.result_sha256}))
        return 0
    if phase in ("race_admit","race_commit"):
        try:
            if phase=="race_admit":
                j.admit(IDENTITY,expected_generation=0)
            else:
                j.commit_result(IDENTITY,RESULT)
        except JournalRefusal as exc:
            if exc.code in ("duplicate_delivery","invalid_transition"):
                return 42
            raise
        return 0
    if phase=="before_intent":
        os._exit(73)
    j.admit(IDENTITY,expected_generation=0)
    if phase=="after_intent":
        os._exit(73)
    j.start(IDENTITY)
    if phase=="before_commit":
        # Real interruption inside the same SQLite transaction, after private
        # result insertion but before COMMIT; OS termination must roll it back.
        with j._transaction() as db:
            db.execute("INSERT INTO results VALUES (?,?,?,?,?)",
                       (*j._key(IDENTITY),RESULT,digest(RESULT)))
            j._change(db,IDENTITY,"RUNNING","COMMITTED")
            os._exit(73)
    j.commit_result(IDENTITY,RESULT)
    if phase=="after_commit":
        os._exit(73)
    j.acknowledge(IDENTITY,digest(RESULT))
    if phase=="after_ack":
        os._exit(73)
    j.retire(IDENTITY)
    if phase=="after_retirement":
        os._exit(73)
    raise ValueError("unknown phase")


if __name__=="__main__":
    if len(sys.argv)==3:
        raise SystemExit(worker(Path(sys.argv[1]),sys.argv[2]))
    unittest.main()
