"""S3d1 portable contract tests; native outcome evidence is tested separately."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from pathlib import Path
import json
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest

from journal import Journal, JournalRefusal, digest
from runtime_journal import RuntimeJournal
from cleanup_journal import CleanupJournal, CleanupRuntimeJournal, checked_cleanup
from test_runtime_journal import BINDING, IDENTITY, OBS, PACKET, RESULT

CANCEL=replace(OBS,result=b"partial",reason="cancelled",returncode=-9)


class CleanupTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.allowed=True
        self.calls=[]

    def coordinator(self,observation=CANCEL,*,create=True):
        def dispatch(i,p):
            self.calls.append(i)
            return observation
        return CleanupRuntimeJournal(self.root,BINDING,lambda *_:self.allowed,
                                     dispatch,lambda *_:True,create=create)

    def refusal(self,code,fn):
        with self.assertRaises(JournalRefusal) as e:
            fn()
        self.assertEqual(e.exception.code,code)

    def cancel(self,j):
        self.refusal("execution_cancelled",lambda:j.execute(IDENTITY,PACKET,expected_generation=0))

    def test_cancel_reopen_and_no_retry_authority(self):
        j=self.coordinator()
        self.cancel(j)
        expected=j.inspect(IDENTITY)
        self.assertEqual(expected["state"],"RUNNING")
        self.assertEqual(expected["disposition"],"UNRESOLVED")
        self.assertEqual(expected["reservation_disposition"],"VERIFIED_LOCAL_RELEASE")
        self.assertEqual(expected["cleanup"]["evidence"]["reason"],"cancelled")
        self.assertNotIn("result",expected["cleanup"]["evidence"])
        self.assertNotIn("receipt",expected)
        cold=self.coordinator(create=False)
        self.assertEqual(cold.inspect(IDENTITY),expected)
        self.assertEqual(self.coordinator(create=False).inspect(IDENTITY),expected)
        self.refusal("duplicate_delivery",lambda:cold.execute(IDENTITY,PACKET,expected_generation=0))
        self.refusal("stale_generation",lambda:cold.execute(replace(IDENTITY,generation=2),PACKET,expected_generation=1))
        self.refusal("result_mismatch",lambda:cold.acknowledge(IDENTITY,expected["cleanup_sha256"]))
        self.refusal("invalid_transition",lambda:cold.retire(IDENTITY))
        self.refusal("cleanup_already_recorded",lambda:cold._journal.commit_result(IDENTITY,RESULT))
        self.refusal("cleanup_already_recorded",lambda:cold._journal.record_cleanup(IDENTITY,checked_cleanup(BINDING,IDENTITY,CANCEL)))
        self.assertEqual(cold.inspect(IDENTITY),expected)
        self.assertEqual(self.calls,[IDENTITY])

    def test_invalid_cleanup_remains_unresolved(self):
        for index,obs in enumerate((replace(CANCEL,verified_cleanup=False),replace(CANCEL,populated=True),
             replace(CANCEL,live_tasks=1),replace(CANCEL,unverified=1),replace(CANCEL,returncode=0),
             replace(CANCEL,reservations=("reserve",)),replace(CANCEL,launches=2),
             replace(CANCEL,memory_max=1),replace(CANCEL,truncated=True))):
            i=replace(IDENTITY,execution_id=f"bad-cleanup-{index}")
            j=self.coordinator(obs)
            self.refusal("invalid_cleanup_evidence",lambda:j.execute(i,PACKET,expected_generation=0))
            self.assertEqual(j.inspect(i),{"state":"RUNNING","disposition":"UNRESOLVED",
                                           "reservation_disposition":"UNRESOLVED"})

    def test_revoked_authority_at_reconciliation(self):
        def dispatch(i,p):
            self.allowed=False
            return CANCEL
        j=CleanupRuntimeJournal(self.root,BINDING,lambda *_:self.allowed,dispatch,lambda *_:True,create=True)
        self.refusal("authority_denied",lambda:j.execute(IDENTITY,PACKET,expected_generation=0))
        self.refusal("authority_denied",lambda:j.inspect(IDENTITY))
        self.allowed=True
        self.assertEqual(j.inspect(IDENTITY)["reservation_disposition"],"UNRESOLVED")

    def test_schema_isolation_and_success_receipt_parity(self):
        j=self.coordinator(OBS)
        receipt=j.execute(IDENTITY,PACKET,expected_generation=0)
        record=j.inspect(IDENTITY)
        self.assertEqual(record["receipt_sha256"],receipt)
        self.assertEqual(record["receipt"]["result_sha256"],digest(RESULT))
        self.assertNotIn("cleanup",record)
        self.refusal("store_schema_mismatch",lambda:Journal(self.root,lambda *_:True))
        self.refusal("store_schema_mismatch",lambda:Journal(self.root,lambda *_:True,create=True))
        j.acknowledge(IDENTITY,receipt)
        j.retire(IDENTITY)
        self.assertEqual(j.inspect(IDENTITY)["state"],"RETIRED")
        with tempfile.TemporaryDirectory() as td:
            old=Journal(Path(td),lambda *_:True,create=True)
            old.admit(IDENTITY,expected_generation=0)
            self.refusal("store_schema_mismatch",lambda:CleanupJournal(Path(td),lambda *_:True,create=True))
            self.assertEqual(old.inspect(IDENTITY).state,"INTENT")

    def test_corrupt_witness_and_identity_mismatch_refused(self):
        j=self.coordinator()
        self.cancel(j)
        self.refusal("identity_mismatch",lambda:j.inspect(replace(IDENTITY,input_sha256=digest(b"other"))))
        with closing(sqlite3.connect(self.root/"execution-v1.sqlite3")) as db:
            with db:
                db.execute("UPDATE cleanups SET payload=?",(b"bad",))
        self.refusal("corrupt_cleanup_evidence",lambda:j.inspect(IDENTITY))
        with closing(sqlite3.connect(self.root/"execution-v1.sqlite3")) as db:
            with db:
                db.execute("UPDATE cleanups SET cleanup_sha256=?",(digest(b"bad"),))
        self.refusal("corrupt_cleanup_evidence",lambda:j.inspect(IDENTITY))

    def test_atomic_conflict_between_result_and_cleanup(self):
        j=self.coordinator()
        store=j._journal
        store.admit(IDENTITY,expected_generation=0)
        store.start(IDENTITY)
        barrier=threading.Barrier(2)
        raw=checked_cleanup(BINDING,IDENTITY,CANCEL)
        def attempt(kind):
            barrier.wait(timeout=3)
            try:
                if kind=="cleanup":
                    store.record_cleanup(IDENTITY,raw)
                else:
                    store.commit_result(IDENTITY,RESULT)
                return kind,"won"
            except JournalRefusal as e:
                return kind,e.code
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=dict(pool.map(attempt,("cleanup","result")))
        self.assertEqual(list(results.values()).count("won"),1)
        record=store.inspect(IDENTITY)
        cleanup=store.inspect_cleanup(IDENTITY)
        if results["cleanup"]=="won":
            self.assertEqual(results["result"],"cleanup_already_recorded")
            self.assertEqual(record.state,"RUNNING")
            self.assertEqual(cleanup,(raw,digest(raw)))
        else:
            self.assertEqual(results["cleanup"],"invalid_transition")
            self.assertEqual(record.state,"COMMITTED")
            self.assertIsNone(cleanup)


    def test_real_process_exit_before_and_after_cleanup_commit(self):
        worker = """
import os,sys,json
from pathlib import Path
from journal import digest
from cleanup_journal import CleanupJournal,CleanupRuntimeJournal,checked_cleanup
from test_cleanup_journal import BINDING,IDENTITY,CANCEL
root=Path(sys.argv[1])
phase=sys.argv[2]
def authority(i,a):
    return i==IDENTITY
if phase=="inspect":
    def forbidden(*args):
        raise AssertionError("cold inspection dispatched")
    j=CleanupRuntimeJournal(root,BINDING,authority,forbidden,forbidden)
    print(json.dumps(j.inspect(IDENTITY),sort_keys=True))
else:
    store=CleanupJournal(root,authority)
    raw=checked_cleanup(BINDING,IDENTITY,CANCEL)
    if phase=="before_commit":
        with store._transaction() as db:
            store._schema(db)
            store._authority(IDENTITY,"reconcile_cleanup")
            state,_=store._row(db,IDENTITY)
            if state!="RUNNING":
                raise AssertionError("unexpected state")
            db.execute("INSERT INTO cleanups VALUES (?,?,?,?,?)",(*store._key(IDENTITY),raw,digest(raw)))
            os._exit(73)
    elif phase=="after_commit":
        store.record_cleanup(IDENTITY,raw)
        os._exit(73)
    raise AssertionError("unexpected worker phase")
"""
        def run(root,phase):
            return subprocess.run([sys.executable,"-B","-W","error","-c",worker,str(root),phase],
                                  cwd=str(Path(__file__).resolve().parent),capture_output=True,timeout=20)
        for phase in ("before_commit","after_commit"):
            root=self.root/phase
            root.mkdir()
            store=CleanupJournal(root,lambda *_:True,create=True)
            store.admit(IDENTITY,expected_generation=0)
            store.start(IDENTITY)
            result=run(root,phase)
            self.assertEqual(result.returncode,73,result.stderr.decode(errors="replace"))
            reads=[]
            for _ in range(2):
                result=run(root,"inspect")
                self.assertEqual(result.returncode,0,result.stderr.decode(errors="replace"))
                reads.append(json.loads(result.stdout))
            self.assertEqual(reads[0],reads[1])
            self.assertEqual(reads[0]["state"],"RUNNING")
            self.assertEqual(reads[0]["disposition"],"UNRESOLVED")
            self.assertNotIn("receipt",reads[0])
            if phase=="before_commit":
                self.assertEqual(reads[0]["reservation_disposition"],"UNRESOLVED")
                self.assertNotIn("cleanup",reads[0])
            else:
                self.assertEqual(reads[0]["reservation_disposition"],"VERIFIED_LOCAL_RELEASE")
                self.assertEqual(reads[0]["cleanup_sha256"],digest(checked_cleanup(BINDING,IDENTITY,CANCEL)))


if __name__=="__main__":
    unittest.main()
