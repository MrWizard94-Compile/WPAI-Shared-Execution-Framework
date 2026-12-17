"""Portable closure policy qualification; native interruption is separate."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest

from journal import JournalRefusal, digest
from cleanup_journal import checked_cleanup
from closure_journal import ClosureRuntimeJournal
from quota_journal import QuotaRuntimeJournal
from test_runtime_journal import BINDING, IDENTITY, PACKET, RESULT
from test_orphan_cleanup import ORPHAN
from test_cleanup_journal import CANCEL


class ClosureTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.denied=set()

    def coordinator(self,root=None,create=False,kind=ClosureRuntimeJournal):
        def forbidden(*args):
            raise AssertionError("closure dispatched")
        return kind(root or self.root,BINDING,lambda i,a:a not in self.denied,
                    forbidden,forbidden,slots=1,create=create)

    def refusal(self,code,fn):
        with self.assertRaises(JournalRefusal) as e:
            fn()
        self.assertEqual(e.exception.code,code)

    def settled(self,j,i=IDENTITY,orphan=True):
        j._journal.admit(i,expected_generation=0)
        j._journal.start(i)
        if orphan:
            checksum=j.reconcile_orphan(i,replace(ORPHAN,identity_sha256=digest(i.canonical())))
            j.release_orphan_quota(i,checksum)
        else:
            checksum=j._journal.record_cleanup(i,checked_cleanup(BINDING,i,CANCEL))
            j.release_quota(i,checksum)
        return checksum

    def test_explicit_abandonment_preserves_evidence_and_never_replays(self):
        j=self.coordinator(create=True)
        for i,orphan in ((IDENTITY,True),(replace(IDENTITY,execution_id="local"),False)):
            checksum=self.settled(j,i,orphan)
            before=j.inspect(i)
            self.denied.add("abandon_execution")
            self.refusal("authority_denied",lambda:j.abandon_execution(i,checksum))
            self.denied.clear()
            self.refusal("result_mismatch",lambda:j.abandon_execution(i,digest(b"wrong")))
            closure=j.abandon_execution(i,checksum)
            cold=self.coordinator()
            record=cold.inspect(i)
            self.assertEqual(record["closure_sha256"],closure)
            self.assertEqual(record["lifecycle_disposition"],"TERMINAL_ABANDONED")
            self.assertEqual(record["closure"]["application_outcome"],"UNRESOLVED")
            self.assertIs(record["closure"]["retry_authorized"],False)
            self.assertEqual({k:record[k] for k in before},before)
            self.assertEqual(cold.inspect_quota(i)["available"],1)
            self.assertEqual(self.coordinator().inspect(i),record)
            self.refusal("execution_already_abandoned",lambda:cold.abandon_execution(i,checksum))
            self.refusal("duplicate_delivery",lambda:cold.execute(i,PACKET,expected_generation=0))
            self.refusal("stale_generation",lambda:cold.execute(replace(i,generation=2),PACKET,expected_generation=1))
            self.refusal("cleanup_already_recorded",lambda:cold._journal.commit_result(i,RESULT))
            self.assertNotIn("receipt",record)

    def test_requires_running_cleanup_and_settled_quota(self):
        j=self.coordinator(create=True)
        self.refusal("closure_unverified",lambda:j.abandon_execution(IDENTITY,digest(b"guess")))
        j._journal.admit(IDENTITY,expected_generation=0)
        self.refusal("closure_unverified",lambda:j.abandon_execution(IDENTITY,digest(b"guess")))
        j._journal.start(IDENTITY)
        self.refusal("closure_unverified",lambda:j.abandon_execution(IDENTITY,digest(b"guess")))
        checksum=j.reconcile_orphan(IDENTITY,ORPHAN)
        self.refusal("closure_unverified",lambda:j.abandon_execution(IDENTITY,checksum))
        self.assertNotIn("closure",j.inspect(IDENTITY))
        j.release_orphan_quota(IDENTITY,checksum)
        j.abandon_execution(IDENTITY,checksum)

    def test_concurrent_closure_is_immutable(self):
        j=self.coordinator(create=True)
        checksum=self.settled(j)
        barrier=threading.Barrier(2)
        def attempt(_):
            cold=self.coordinator()
            barrier.wait(timeout=5)
            try:
                return cold.abandon_execution(IDENTITY,checksum)
            except JournalRefusal as exc:
                return exc.code
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(attempt,range(2)))
        self.assertCountEqual(results,[j.inspect(IDENTITY)["closure_sha256"],"execution_already_abandoned"])

    def test_old_reader_and_corrupted_closure_fail_closed(self):
        j=self.coordinator(create=True)
        checksum=self.settled(j)
        j.abandon_execution(IDENTITY,checksum)
        self.refusal("store_schema_mismatch",lambda:self.coordinator(kind=QuotaRuntimeJournal))
        with closing(sqlite3.connect(self.root/"execution-v1.sqlite3")) as db:
            with db:
                db.execute("UPDATE closures SET payload=?",(b"{}",))
        self.refusal("corrupt_closure",lambda:self.coordinator())

    def test_real_exit_around_abandonment_commit(self):
        code="""
import os,sys
from contextlib import contextmanager
from pathlib import Path
from closure_journal import ClosureRuntimeJournal
from test_runtime_journal import BINDING,IDENTITY
j=ClosureRuntimeJournal(Path(sys.argv[1]),BINDING,lambda *_:True,lambda *_:None,
                        lambda *_:False,slots=1)
checksum=j.inspect(IDENTITY)["cleanup_sha256"]
if sys.argv[2]=="inside":
    original=j._journal._transaction
    @contextmanager
    def interrupt(**kwargs):
        with original(**kwargs) as db:
            yield db
            os._exit(73)
    j._journal._transaction=interrupt
j.abandon_execution(IDENTITY,checksum)
os._exit(73)
"""
        for phase in ("inside","after"):
            root=self.root/phase
            root.mkdir()
            j=self.coordinator(root,create=True)
            self.settled(j)
            before=j.inspect(IDENTITY)
            p=subprocess.run([sys.executable,"-B","-W","error","-c",code,str(root),phase],
                             cwd=str(Path(__file__).resolve().parent),capture_output=True,timeout=20)
            self.assertEqual(p.returncode,73,p.stderr.decode(errors="replace"))
            for _ in range(2):
                cold=self.coordinator(root)
                record=cold.inspect(IDENTITY)
                self.assertEqual({k:record[k] for k in before},before)
                self.assertEqual("closure" in record,phase=="after")
                self.assertEqual(cold.inspect_quota(IDENTITY)["available"],1)


if __name__=="__main__":
    unittest.main()
