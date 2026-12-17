"""S3e2: terminal-before-start and independent orphan quota settlement."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest

from journal import JournalRefusal, digest
from quota_journal import QuotaRuntimeJournal
from test_runtime_journal import BINDING, IDENTITY, PACKET, RESULT
from test_orphan_cleanup import ORPHAN
from test_cleanup_journal import CANCEL


class SettlementTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.denied=set()
        self.calls=[]

    def coordinator(self,root=None,create=False):
        def forbidden(*args):
            self.calls.append(args)
            raise AssertionError("settlement dispatched")
        return QuotaRuntimeJournal(root or self.root,BINDING,lambda i,a:a not in self.denied,
                                   forbidden,forbidden,slots=1,create=create)

    def refusal(self,code,fn):
        with self.assertRaises(JournalRefusal) as e:
            fn()
        self.assertEqual(e.exception.code,code)

    def test_terminal_dispositions_release_only_with_distinct_authority(self):
        j=self.coordinator(create=True)
        for state,i in (("CANCELLED",IDENTITY),("REFUSED",replace(IDENTITY,execution_id="refused"))):
            j._journal.admit(i,expected_generation=0)
            action="cancel" if state=="CANCELLED" else "refuse"
            self.denied.add(action)
            self.refusal("authority_denied",lambda:j.terminate_before_start(i,state))
            self.denied.clear()
            checksum=j.terminate_before_start(i,state)
            cold=self.coordinator()
            self.assertEqual(cold.inspect_terminal(i),{"state":state,"terminal_sha256":checksum,"dispatch_started":False})
            self.assertEqual(cold.inspect_quota(i)["available"],0)
            self.refusal("release_unverified",lambda:cold.release_quota(i,checksum))
            self.refusal("release_unverified",lambda:cold.release_orphan_quota(i,checksum))
            self.refusal("result_mismatch",lambda:cold.release_terminal_quota(i,digest(b"wrong")))
            self.denied.add("release_terminal_quota")
            self.refusal("authority_denied",lambda:cold.release_terminal_quota(i,checksum))
            self.denied.clear()
            cold.release_terminal_quota(i,checksum)
            self.assertEqual(self.coordinator().inspect_quota(i)["available"],1)
            self.refusal("quota_already_released",lambda:cold.release_terminal_quota(i,checksum))
            self.refusal("duplicate_delivery",lambda:cold.execute(i,PACKET,expected_generation=0))
            self.refusal("stale_generation",lambda:cold.execute(replace(i,generation=2),PACKET,expected_generation=1))
            self.refusal("invalid_transition",lambda:cold._journal.start(i))
            self.assertNotIn("receipt",cold.inspect(i))
        self.assertEqual(self.calls,[])

    def test_orphan_requires_explicit_distinct_authority_and_witness(self):
        j=self.coordinator(create=True)
        j._journal.admit(IDENTITY,expected_generation=0)
        j._journal.start(IDENTITY)
        self.refusal("release_unverified",lambda:j.release_orphan_quota(IDENTITY,digest(b"guess")))
        checksum=j.reconcile_orphan(IDENTITY,ORPHAN)
        record=j.inspect(IDENTITY)
        self.assertEqual(j.inspect_quota(IDENTITY)["available"],0)
        self.refusal("release_unverified",lambda:j.release_quota(IDENTITY,checksum))
        self.refusal("release_unverified",lambda:j.release_terminal_quota(IDENTITY,checksum))
        self.denied.add("release_orphan_quota")
        self.refusal("authority_denied",lambda:j.release_orphan_quota(IDENTITY,checksum))
        self.denied.clear()
        self.refusal("result_mismatch",lambda:j.release_orphan_quota(IDENTITY,digest(b"wrong")))
        j.release_orphan_quota(IDENTITY,checksum)
        cold=self.coordinator()
        self.assertEqual(cold.inspect(IDENTITY),record)
        self.assertEqual(record["reservation_disposition"],"UNRESOLVED")
        self.assertEqual(cold.inspect_quota(IDENTITY)["available"],1)
        self.refusal("quota_already_released",lambda:cold.release_orphan_quota(IDENTITY,checksum))
        self.refusal("duplicate_delivery",lambda:cold.execute(IDENTITY,PACKET,expected_generation=0))
        self.refusal("stale_generation",lambda:cold.execute(replace(IDENTITY,generation=2),PACKET,expected_generation=1))
        self.refusal("cleanup_already_recorded",lambda:cold._journal.commit_result(IDENTITY,RESULT))
        self.assertEqual(self.calls,[])

    def test_start_vs_prestart_cancel_compare_and_set(self):
        j=self.coordinator(create=True)
        j._journal.admit(IDENTITY,expected_generation=0)
        barrier=threading.Barrier(2)
        def attempt(kind):
            cold=self.coordinator()
            barrier.wait(timeout=5)
            try:
                if kind=="start":
                    cold._journal.start(IDENTITY)
                else:
                    cold.terminate_before_start(IDENTITY,"CANCELLED")
                return kind
            except JournalRefusal as exc:
                return exc.code
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(attempt,("start","cancel")))
        self.assertEqual(results.count("invalid_transition"),1)
        state=j.inspect(IDENTITY)["state"]
        self.assertIn(state,("RUNNING","CANCELLED"))
        self.assertEqual(j.inspect_quota(IDENTITY)["available"],0)
        if state=="RUNNING":
            self.refusal("invalid_transition",lambda:j.inspect_terminal(IDENTITY))
            self.refusal("release_unverified",lambda:j.release_terminal_quota(IDENTITY,digest(b"guess")))

    def test_local_cleanup_cannot_use_orphan_authority(self):
        from cleanup_journal import checked_cleanup
        j=self.coordinator(create=True)
        j._journal.admit(IDENTITY,expected_generation=0)
        j._journal.start(IDENTITY)
        checksum=j._journal.record_cleanup(IDENTITY,checked_cleanup(BINDING,IDENTITY,CANCEL))
        self.refusal("release_unverified",lambda:j.release_orphan_quota(IDENTITY,checksum))
        j.release_quota(IDENTITY,checksum)
        self.assertEqual(j.inspect_quota(IDENTITY)["available"],1)

    def test_real_exit_around_terminal_release(self):
        code="""
import os,sys
from contextlib import contextmanager
from pathlib import Path
from quota_journal import QuotaRuntimeJournal
from test_runtime_journal import BINDING,IDENTITY
j=QuotaRuntimeJournal(Path(sys.argv[1]),BINDING,lambda *_:True,lambda *_:None,
                      lambda *_:False,slots=1)
checksum=j.inspect_terminal(IDENTITY)["terminal_sha256"]
if sys.argv[2]=="inside":
    original=j._journal._transaction
    @contextmanager
    def interrupt(**kwargs):
        with original(**kwargs) as db:
            yield db
            os._exit(73)
    j._journal._transaction=interrupt
j.release_terminal_quota(IDENTITY,checksum)
os._exit(73)
"""
        for phase in ("inside","after"):
            root=self.root/phase
            root.mkdir()
            j=self.coordinator(root,create=True)
            j._journal.admit(IDENTITY,expected_generation=0)
            checksum=j.terminate_before_start(IDENTITY,"CANCELLED")
            p=subprocess.run([sys.executable,"-B","-W","error","-c",code,str(root),phase],
                             cwd=str(Path(__file__).resolve().parent),capture_output=True,timeout=20)
            self.assertEqual(p.returncode,73,p.stderr.decode(errors="replace"))
            for _ in range(2):
                cold=self.coordinator(root)
                self.assertEqual(cold.inspect_terminal(IDENTITY)["terminal_sha256"],checksum)
                self.assertEqual(cold.inspect_quota(IDENTITY)["charge"],"HELD" if phase=="inside" else "RELEASED")


if __name__=="__main__":
    unittest.main()
