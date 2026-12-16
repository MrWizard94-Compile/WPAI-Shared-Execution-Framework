"""Portable contract tests. Real kernel results are separately tested in S2c CI."""
from dataclasses import replace
from pathlib import Path
import tempfile
import unittest

from journal import ExecutionIdentity, Journal, JournalRefusal, digest
from runtime_journal import Binding, Observation, RuntimeJournal

PACKET=b"input"
RESULT=b"result"
BINDING=Binding("op.graph","1.0.0",digest(b"artifact"),digest(b"vm"),digest(b"gate"),
                "network",digest(b"policy"),digest(b"grant"),64*1024**2,8,256)
IDENTITY=ExecutionIdentity("owner","job",BINDING.operation_id,BINDING.operation_version,
                           BINDING.artifact_sha256,BINDING.policy_sha256,BINDING.grant_sha256,digest(PACKET),1)
OBS=Observation(RESULT,"exit",0,False,True,True,False,0,BINDING.memory_max,
                BINDING.tasks_max,4096,0,0,1,0,0,("reserve","release"))


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.calls=[]
        self.allowed=True

    def coordinator(self,observation=OBS,verify=True,create=True):
        def dispatch(identity,packet):
            self.calls.append((identity,packet))
            return observation
        return RuntimeJournal(self.root,BINDING,lambda *_:self.allowed,dispatch,
                              lambda *_:verify,create=create)

    def refusal(self,code,fn):
        with self.assertRaises(JournalRefusal) as e:
            fn()
        self.assertEqual(e.exception.code,code)

    def test_commit_reopen_ack_retire_without_replay(self):
        j=self.coordinator()
        receipt=j.execute(IDENTITY,PACKET,expected_generation=0)
        for _ in range(2):
            cold=self.coordinator(create=False)
            record=cold.inspect(IDENTITY)
            self.assertEqual(record["reservation_disposition"],"VERIFIED_RELEASE")
            self.assertEqual(record["receipt"]["result_sha256"],digest(RESULT))
            self.assertEqual(record["receipt_sha256"],receipt)
        self.refusal("duplicate_delivery",lambda:cold.execute(IDENTITY,PACKET,expected_generation=0))
        self.refusal("result_mismatch",lambda:cold.acknowledge(IDENTITY,digest(RESULT)))
        cold.acknowledge(IDENTITY,receipt)
        cold.retire(IDENTITY)
        self.assertEqual(cold.inspect(IDENTITY)["state"],"RETIRED")
        self.assertEqual(len(self.calls),1)

    def test_binding_and_input_refusal_before_dispatch(self):
        j=self.coordinator()
        self.refusal("identity_mismatch",lambda:j.execute(IDENTITY,b"wrong",expected_generation=0))
        self.refusal("identity_mismatch",lambda:j.execute(replace(IDENTITY,policy_sha256=digest(b"other")),PACKET,expected_generation=0))
        self.assertEqual(j.inspect(IDENTITY)["disposition"],"ABSENT")
        self.assertEqual(self.calls,[])

    def test_bad_runtime_evidence_and_oracle_remain_unresolved(self):
        cases=[replace(OBS,verified_cleanup=False),replace(OBS,populated=True),
               replace(OBS,live_tasks=1),replace(OBS,reason="cancelled"),
               replace(OBS,reason="timeout"),replace(OBS,returncode=1),
               replace(OBS,truncated=True),replace(OBS,unverified=1),
               replace(OBS,reservations=("reserve",)),replace(OBS,launches=2),
               replace(OBS,memory_max=1),replace(OBS,oom_kills=1)]
        for i,obs in enumerate(cases):
            identity=replace(IDENTITY,execution_id=f"bad-{i}")
            j=self.coordinator(obs)
            self.refusal("invalid_runtime_evidence",lambda:j.execute(identity,PACKET,expected_generation=0))
            self.assertEqual(j.inspect(identity)["reservation_disposition"],"UNRESOLVED")
        j=self.coordinator(verify=False)
        self.refusal("result_rejected",lambda:j.execute(IDENTITY,PACKET,expected_generation=0))
        self.assertEqual(j.inspect(IDENTITY)["state"],"RUNNING")

    def test_revocation_after_dispatch_does_not_commit_or_refund(self):
        def dispatch(identity,packet):
            self.calls.append(identity)
            self.allowed=False
            return OBS
        j=RuntimeJournal(self.root,BINDING,lambda *_:self.allowed,dispatch,lambda *_:True,create=True)
        self.refusal("authority_denied",lambda:j.execute(IDENTITY,PACKET,expected_generation=0))
        self.allowed=True
        record=j.inspect(IDENTITY)
        self.assertEqual(record["state"],"RUNNING")
        self.assertEqual(record["reservation_disposition"],"UNRESOLVED")
        self.assertNotIn("receipt",record)
        self.refusal("duplicate_delivery",lambda:j.execute(IDENTITY,PACKET,expected_generation=0))
        self.assertEqual(len(self.calls),1)

    def test_revoked_authority_and_legacy_result(self):
        j=self.coordinator()
        self.allowed=False
        self.refusal("authority_denied",lambda:j.execute(IDENTITY,PACKET,expected_generation=0))
        self.assertEqual(self.calls,[])
        self.allowed=True
        old=Journal(self.root,lambda *_:True)
        old.admit(IDENTITY,expected_generation=0)
        old.start(IDENTITY)
        old.commit_result(IDENTITY,RESULT)
        self.refusal("corrupt_runtime_receipt",lambda:j.inspect(IDENTITY))
        self.refusal("corrupt_runtime_receipt",lambda:j.acknowledge(IDENTITY,digest(RESULT)))
        self.assertEqual(self.calls,[])


if __name__=="__main__":
    unittest.main()
