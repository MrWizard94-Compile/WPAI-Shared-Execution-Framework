"""S3e1 portable tests for durable logical quota, not native OS allocation."""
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
from cleanup_journal import CleanupJournal
from quota_journal import QuotaRuntimeJournal
from test_runtime_journal import BINDING, IDENTITY, OBS, PACKET
from test_cleanup_journal import CANCEL
from test_orphan_cleanup import ORPHAN


class QuotaTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.denied=set()
        self.calls=[]

    def coordinator(self,obs=OBS,*,slots=1,create=True,dispatch=None):
        def run(i,p):
            self.calls.append(i)
            return obs
        return QuotaRuntimeJournal(self.root,BINDING,lambda i,a:a not in self.denied,
                                   dispatch or run,lambda *_:True,slots=slots,create=create)

    def refusal(self,code,fn):
        with self.assertRaises(JournalRefusal) as e:
            fn()
        self.assertEqual(e.exception.code,code)

    def test_explicit_release_and_generation(self):
        j=self.coordinator()
        receipt=j.execute(IDENTITY,PACKET,expected_generation=0)
        self.assertEqual(j.inspect_quota(IDENTITY)["charge"],"HELD")
        second=replace(IDENTITY,execution_id="second")
        cold=self.coordinator(create=False)
        self.refusal("quota_exhausted",lambda:cold.execute(second,PACKET,expected_generation=0))
        self.assertEqual(cold.inspect(second)["disposition"],"ABSENT")
        self.refusal("result_mismatch",lambda:cold.release_quota(IDENTITY,digest(b"wrong")))
        self.denied.add("release_quota")
        self.refusal("authority_denied",lambda:cold.release_quota(IDENTITY,receipt))
        self.denied.clear()
        cold.acknowledge(IDENTITY,receipt)
        cold.retire(IDENTITY)
        gen2=replace(IDENTITY,generation=2)
        self.refusal("quota_unreleased",lambda:cold.execute(gen2,PACKET,expected_generation=1))
        cold.release_quota(IDENTITY,receipt)
        self.refusal("quota_already_released",lambda:cold.release_quota(IDENTITY,receipt))
        self.assertEqual(self.coordinator(create=False).inspect_quota(IDENTITY)["available"],1)
        cold.execute(gen2,PACKET,expected_generation=1)
        self.assertEqual(cold.inspect_quota(gen2)["held"],1)
        self.assertEqual(self.calls,[IDENTITY,gen2])

    def test_cancel_release_without_result_or_replay(self):
        j=self.coordinator(CANCEL)
        self.refusal("execution_cancelled",lambda:j.execute(IDENTITY,PACKET,expected_generation=0))
        cleanup=j.inspect(IDENTITY)
        self.assertEqual(j.inspect_quota(IDENTITY)["available"],0)
        j.release_quota(IDENTITY,cleanup["cleanup_sha256"])
        cold=self.coordinator(create=False)
        self.assertEqual(cold.inspect_quota(IDENTITY)["charge"],"RELEASED")
        self.assertEqual(cold.inspect(IDENTITY),cleanup)
        self.refusal("duplicate_delivery",lambda:cold.execute(IDENTITY,PACKET,expected_generation=0))
        self.refusal("stale_generation",lambda:cold.execute(replace(IDENTITY,generation=2),PACKET,expected_generation=1))

    def test_orphan_and_unknown_stay_charged(self):
        j=self.coordinator()
        j._journal.admit(IDENTITY,expected_generation=0)
        j._journal.start(IDENTITY)
        self.refusal("release_unverified",lambda:j.release_quota(IDENTITY,digest(b"guess")))
        cleanup=j.reconcile_orphan(IDENTITY,ORPHAN)
        self.refusal("release_unverified",lambda:j.release_quota(IDENTITY,cleanup))
        self.assertEqual(self.coordinator(create=False).inspect_quota(IDENTITY)["available"],0)

    def test_two_concurrent_admissions_cannot_overbook(self):
        j=self.coordinator()
        barrier=threading.Barrier(2)
        ids=[IDENTITY,replace(IDENTITY,execution_id="racing")]
        def attempt(i):
            cold=self.coordinator(create=False)
            barrier.wait(timeout=5)
            try:
                cold._journal.admit(i,expected_generation=0)
                return "won"
            except JournalRefusal as e:
                return e.code
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes=list(pool.map(attempt,ids))
        self.assertCountEqual(outcomes,["won","quota_exhausted"])
        self.assertEqual(j.inspect_quota(ids[0])["held"],1)
        self.assertEqual([j.inspect(i)["state"] for i in ids].count("INTENT"),1)

    def test_schema_policy_and_corruption_fail_closed(self):
        j=self.coordinator()
        receipt=j.execute(IDENTITY,PACKET,expected_generation=0)
        j.release_quota(IDENTITY,receipt)
        self.refusal("store_schema_mismatch",lambda:self.coordinator(slots=2,create=False))
        self.refusal("store_schema_mismatch",lambda:Journal(self.root,lambda *_:True))
        self.refusal("store_schema_mismatch",lambda:CleanupJournal(self.root,lambda *_:True))
        with closing(sqlite3.connect(self.root/"execution-v1.sqlite3")) as db:
            with db:
                db.execute("DELETE FROM quota")
        self.refusal("corrupt_quota",lambda:self.coordinator(create=False))

    def test_real_exit_inside_admission_and_after_commit(self):
        code="""
import os,sys
from pathlib import Path
from quota_journal import QuotaRuntimeJournal
from test_runtime_journal import BINDING,IDENTITY
j=QuotaRuntimeJournal(Path(sys.argv[1]),BINDING,lambda *_:True,lambda *_:None,
                      lambda *_:False,slots=1)
store=j._journal
if sys.argv[2]=="inside":
    original=store._reserve_intent
    def interrupt(db,i):
        original(db,i)
        os._exit(73)
    store._reserve_intent=interrupt
store.admit(IDENTITY,expected_generation=0)
os._exit(73)
"""
        for phase in ("inside","after"):
            root=self.root/phase
            root.mkdir()
            def reopen(create=False):
                return QuotaRuntimeJournal(root,BINDING,lambda *_:True,lambda *_:None,
                                           lambda *_:False,slots=1,create=create)
            reopen(True)
            p=subprocess.run([sys.executable,"-B","-W","error","-c",code,str(root),phase],
                             cwd=str(Path(__file__).resolve().parent),capture_output=True,timeout=20)
            self.assertEqual(p.returncode,73,p.stderr.decode(errors="replace"))
            for _ in range(2):
                cold=reopen()
                self.assertEqual(cold.inspect_quota(IDENTITY)["charge"],"ABSENT" if phase=="inside" else "HELD")
                self.assertEqual(cold.inspect(IDENTITY)["state"],None if phase=="inside" else "INTENT")


if __name__=="__main__":
    unittest.main()
