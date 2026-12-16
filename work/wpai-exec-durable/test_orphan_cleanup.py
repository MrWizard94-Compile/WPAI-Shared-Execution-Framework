"""Portable S3d2 contract tests; actual kernel evidence comes from native CI."""
from dataclasses import replace
from pathlib import Path
import tempfile
import unittest

from journal import JournalRefusal, digest
from cleanup_journal import (CleanupRuntimeJournal, OrphanObservation,
                             checked_cleanup, checked_orphan_cleanup)
from test_cleanup_journal import CANCEL
from test_runtime_journal import BINDING, IDENTITY, PACKET, RESULT

ORPHAN=OrphanObservation(digest(IDENTITY.canonical()),digest(b"owned-scope"),
    "job-"+"a"*32,100,101,-9,9,True,True,True,True,True,False,True,0,
    BINDING.memory_max,BINDING.tasks_max)


class OrphanTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.denied=set()
        self.actions=[]
        self.calls=[]

    def authorize(self,i,a):
        self.actions.append(a)
        return i==IDENTITY and a not in self.denied

    def coordinator(self,create=False):
        def forbidden(*args):
            self.calls.append(args)
            raise AssertionError("recovery dispatched")
        return CleanupRuntimeJournal(self.root,BINDING,self.authorize,forbidden,forbidden,create=create)

    def running(self):
        j=self.coordinator(True)
        j._journal.admit(IDENTITY,expected_generation=0)
        j._journal.start(IDENTITY)
        return j

    def refusal(self,code,fn):
        with self.assertRaises(JournalRefusal) as e:
            fn()
        self.assertEqual(e.exception.code,code)

    def test_reconciliation_preserves_unknown_reservation_and_application(self):
        j=self.running()
        checksum=j.reconcile_orphan(IDENTITY,ORPHAN)
        record=j.inspect(IDENTITY)
        self.assertEqual(record["state"],"RUNNING")
        self.assertEqual(record["disposition"],"UNRESOLVED")
        self.assertEqual(record["reservation_disposition"],"UNRESOLVED")
        self.assertEqual(record["resource_cleanup_disposition"],"VERIFIED_KERNEL_RETIREMENT")
        self.assertEqual(record["cleanup_sha256"],checksum)
        self.assertNotIn("receipt",record)
        self.assertNotIn("reservations",record["cleanup"]["evidence"])
        for _ in range(2):
            self.assertEqual(self.coordinator().inspect(IDENTITY),record)
        self.refusal("duplicate_delivery",lambda:j.execute(IDENTITY,PACKET,expected_generation=0))
        self.refusal("result_mismatch",lambda:j.acknowledge(IDENTITY,checksum))
        self.refusal("invalid_transition",lambda:j.retire(IDENTITY))
        self.refusal("cleanup_already_recorded",lambda:j.reconcile_orphan(IDENTITY,ORPHAN))
        self.refusal("cleanup_already_recorded",lambda:j._journal.commit_result(IDENTITY,RESULT))
        self.assertEqual(self.calls,[])

    def test_incomplete_or_substituted_evidence_refused(self):
        j=self.running()
        for o in (replace(ORPHAN,identity_sha256=digest(b"other")),
                  replace(ORPHAN,job_id="../other"),replace(ORPHAN,scope_sha256="wrong"),
                  replace(ORPHAN,native_pid=ORPHAN.supervisor_pid),
                  replace(ORPHAN,supervisor_returncode=0),replace(ORPHAN,child_exit_signal=0),
                  replace(ORPHAN,membership_verified=False),replace(ORPHAN,survived_supervisor_loss=False),
                  replace(ORPHAN,child_pidfd_exit=False),replace(ORPHAN,child_reaped=False),
                  replace(ORPHAN,group_removed=False),replace(ORPHAN,populated=True),
                  replace(ORPHAN,members_empty=False),replace(ORPHAN,live_tasks=1),
                  replace(ORPHAN,memory_max=1),replace(ORPHAN,tasks_max=1)):
            with self.subTest(o=o):
                self.refusal("invalid_cleanup_evidence",lambda:j.reconcile_orphan(IDENTITY,o))
        self.assertEqual(j.inspect(IDENTITY),{"state":"RUNNING","disposition":"UNRESOLVED",
                                              "reservation_disposition":"UNRESOLVED"})

    def test_distinct_authority_and_cross_contract_refusal(self):
        j=self.running()
        self.denied.add("reconcile_orphan_cleanup")
        self.refusal("authority_denied",lambda:j.reconcile_orphan(IDENTITY,ORPHAN))
        raw=checked_orphan_cleanup(BINDING,IDENTITY,ORPHAN)
        self.refusal("invalid_cleanup_evidence",lambda:j._journal.record_cleanup(IDENTITY,raw))
        self.denied.clear()
        self.refusal("invalid_cleanup_evidence",lambda:j._journal.record_orphan_cleanup(
            IDENTITY,checked_cleanup(BINDING,IDENTITY,CANCEL)))
        self.denied.add("reconcile_cleanup")
        j.reconcile_orphan(IDENTITY,ORPHAN)
        self.assertIn("reconcile_orphan_cleanup",self.actions)
        self.denied.add("inspect")
        self.refusal("authority_denied",lambda:j.inspect(IDENTITY))

    def test_absent_intent_and_committed_cannot_reconcile(self):
        j=self.coordinator(True)
        self.refusal("invalid_transition",lambda:j.reconcile_orphan(IDENTITY,ORPHAN))
        j._journal.admit(IDENTITY,expected_generation=0)
        self.refusal("invalid_transition",lambda:j.reconcile_orphan(IDENTITY,ORPHAN))
        j._journal.start(IDENTITY)
        j._journal.commit_result(IDENTITY,RESULT)
        self.refusal("invalid_transition",lambda:j.reconcile_orphan(IDENTITY,ORPHAN))


if __name__=="__main__":
    unittest.main()
