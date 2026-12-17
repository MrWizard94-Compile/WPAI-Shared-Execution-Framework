"""Portable Windows receipt controls and real Windows Job Object integration."""
from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path
import os
import sys
import tempfile
import unittest

from journal import ExecutionIdentity, JournalRefusal, digest
from runtime_journal import Binding, checked_receipt
from quota_journal import QuotaRuntimeJournal
from windows_runtime_journal import (CONTRACT, WindowsObservation, WindowsRuntimeJournal,
    checked_windows_receipt, decode_windows_receipt, observe_windows)
from test_runtime_journal import BINDING, IDENTITY, OBS, PACKET, RESULT

WIN_OBS=WindowsObservation(result=RESULT,returncode=0,timed_out=False,cancelled=False,
    stdout_truncated=False,stderr_truncated=False,stderr_empty=True,process_handle_signaled=True,
    pipes_closed_cleanly=True,verified_tree_cleanup=True,descendant_cleanup_required=False,
    job_total_processes=1,job_final_active_processes=0,job_active_process_limit=BINDING.tasks_max,
    job_memory_limit_bytes=BINDING.memory_max,job_peak_memory_bytes=4096,launches=1,active=0,
    unverified=0,reservations=("reserve","release"))


class WindowsReceiptTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.allowed=True

    def refusal(self,code,fn):
        with self.assertRaises(JournalRefusal) as exc:
            fn()
        self.assertEqual(exc.exception.code,code)

    def coordinator(self,obs=WIN_OBS,*,create=False,verify=True):
        return WindowsRuntimeJournal(self.root,BINDING,lambda *_:self.allowed,
            lambda *_:obs,lambda *_:verify,slots=1,create=create)

    def test_distinct_receipt_and_store_contract(self):
        j=self.coordinator(create=True)
        checksum=j.execute(IDENTITY,PACKET,expected_generation=0)
        cold=self.coordinator()
        record=cold.inspect(IDENTITY)
        self.assertEqual(record["receipt"]["contract"],CONTRACT)
        self.assertEqual(record["receipt"]["result_hex"],RESULT.hex())
        self.assertEqual(cold.inspect_quota(IDENTITY)["available"],0)
        self.refusal("store_schema_mismatch",lambda:QuotaRuntimeJournal(
            self.root,BINDING,lambda *_:True,lambda *_:OBS,lambda *_:True,slots=1))
        self.refusal("corrupt_runtime_receipt",lambda:decode_windows_receipt(
            BINDING,IDENTITY,checked_receipt(BINDING,IDENTITY,OBS)))
        self.refusal("invalid_runtime_evidence",lambda:checked_windows_receipt(BINDING,IDENTITY,OBS))
        self.refusal("unsupported_cleanup_contract",lambda:cold.release_orphan_quota(IDENTITY,checksum))
        self.allowed=False
        self.refusal("authority_denied",lambda:cold.release_quota(IDENTITY,checksum))
        self.allowed=True
        cold.release_quota(IDENTITY,checksum)
        self.assertEqual(self.coordinator().inspect_quota(IDENTITY)["available"],1)
        self.refusal("quota_already_released",lambda:cold.release_quota(IDENTITY,checksum))
        self.refusal("duplicate_delivery",lambda:cold.execute(IDENTITY,PACKET,expected_generation=0))
        cold.acknowledge(IDENTITY,checksum)
        cold.retire(IDENTITY)
        self.assertEqual(self.coordinator().inspect(IDENTITY)["state"],"RETIRED")

    def test_native_evidence_negative_controls(self):
        mutations={"returncode":1,"timed_out":True,"cancelled":True,"stdout_truncated":True,
            "stderr_truncated":True,"stderr_empty":False,"process_handle_signaled":False,
            "pipes_closed_cleanly":False,"verified_tree_cleanup":False,"descendant_cleanup_required":True,
            "job_total_processes":2,"job_final_active_processes":1,"job_active_process_limit":1,
            "job_memory_limit_bytes":1,"job_peak_memory_bytes":0,"launches":2,"active":1,
            "unverified":1,"reservations":("reserve",),"result":b""}
        for field,value in mutations.items():
            with self.subTest(field=field):
                self.refusal("invalid_runtime_evidence",lambda:checked_windows_receipt(
                    BINDING,IDENTITY,replace(WIN_OBS,**{field:value})))
        self.refusal("corrupt_runtime_receipt",lambda:decode_windows_receipt(
            BINDING,replace(IDENTITY,execution_id="other"),checked_windows_receipt(BINDING,IDENTITY,WIN_OBS)))

    def test_failed_evidence_and_oracle_hold_capacity(self):
        j=self.coordinator(replace(WIN_OBS,cancelled=True),create=True)
        self.refusal("invalid_runtime_evidence",lambda:j.execute(IDENTITY,PACKET,expected_generation=0))
        record=self.coordinator().inspect(IDENTITY)
        self.assertEqual(record["disposition"],"UNRESOLVED")
        self.assertNotIn("receipt",record)
        self.refusal("release_unverified",lambda:j.release_quota(IDENTITY,digest(b"guess")))
        self.assertEqual(j.inspect_quota(IDENTITY)["available"],0)
        self.refusal("duplicate_delivery",lambda:j.execute(IDENTITY,PACKET,expected_generation=0))

    def test_oracle_refusal_holds_capacity(self):
        j=self.coordinator(create=True,verify=False)
        self.refusal("result_rejected",lambda:j.execute(IDENTITY,PACKET,expected_generation=0))
        self.assertEqual(j.inspect(IDENTITY)["state"],"RUNNING")
        self.assertEqual(j.inspect_quota(IDENTITY)["available"],0)


@unittest.skipUnless(sys.platform=="win32","Actual Win32 Job Object required")
class NativeWindowsReceiptTests(unittest.TestCase):
    def test_real_windows_job_receipt_and_quota(self):
        import json
        import time
        from types import MappingProxyType
        root=Path(__file__).resolve().parents[1]/"wpai-exec"
        sys.path.insert(0,str(root))
        try:
            import execution_backends as backend
            from execution_core import ExecutionContext, WorkflowBudget
            from shared_primitives import minimal_process_environment, utc_now
            self.assertEqual(Path(backend.__file__).resolve().parent,root.resolve())
            self.assertTrue(backend.IS_WINDOWS)
            # A Python launcher may introduce a second native process. Use a
            # directly compiled fixture instead of changing receipt semantics.
            source=Path(__file__).resolve().with_name("windows_receipt_helper.c")
            helper=os.environ.get("WPAI_WINDOWS_RECEIPT_HELPER")
            self.assertTrue(helper,"Native fixture must be compiled by qualification workflow")
            executable=Path(helper).resolve(strict=True)
            self.assertEqual(executable.name,"wpai-receipt-helper.exe")
            self.assertNotEqual(executable,Path(sys.executable).resolve())
            self.assertEqual(executable.read_bytes()[:2],b"MZ")
            env=MappingProxyType(minimal_process_environment())
            binding=Binding("wpai.test.windows.receipt","1.0.0",digest(source.read_bytes()),
                digest(executable.read_bytes()),digest(Path(backend.__file__).read_bytes()),
                "sha256",digest(b"qualification-windows-single-process-v1"),digest(b"test-grant"),
                128*1024**2,1,256)
            from windows_job_diagnostics import calibrate, trace_backend
            reports=[]
            with tempfile.TemporaryDirectory() as td:
                # A calibration failure must fail the test, but must not hide
                # the original backend lifecycle trace.
                with self.subTest(control="independent_native_calibration"):
                    calibrate(backend,executable,Path(td).resolve(),env)
                for label,packet in (("success",b"native-windows-input"),("failure",b"reject")):
                    directory=Path(td).resolve()/label
                    directory.mkdir()
                    identity=ExecutionIdentity("qualification",label,binding.operation_id,binding.operation_version,
                        binding.artifact_sha256,binding.policy_sha256,binding.grant_sha256,digest(packet),1)
                    calls=[]
                    def oracle(i,p,result):
                        return i==identity and p==packet and result==sha256(p).digest()
                    def forbidden(*args):
                        raise AssertionError("cold inspection dispatched")
                    def authority(i,a):
                        return i==identity
                    def cold():
                        return WindowsRuntimeJournal(directory,binding,authority,forbidden,oracle,slots=1)
                    def dispatch(i,data):
                        self.assertEqual(cold().inspect_quota(i)["available"],0)
                        self.assertEqual(digest(executable.read_bytes()),binding.vm_sha256)
                        self.assertEqual(digest(source.read_bytes()),binding.artifact_sha256)
                        self.assertEqual(digest(Path(backend.__file__).read_bytes()),binding.gate_sha256)
                        slots=[]
                        ctx=ExecutionContext(run_id=i.execution_id,workflow_id=i.operation_id,
                            workflow_version=i.operation_version,host_id="qualification",caller_context={"adapter":"test"},
                            budget=WorkflowBudget(deadline_seconds=20.0,command_deadline_seconds=10.0,
                                max_subprocesses=1,max_capture_bytes=4096),clock=time.monotonic,wall_clock=utc_now,
                            external_cancellation=None,process_factory=lambda _:None,
                            host_reserve_subprocess=lambda:slots.append("reserve"),
                            host_release_subprocess=lambda:slots.append("release"))
                        spec=backend.ManagedCommandSpec(executable=executable,
                            args=(),cwd=directory,
                            env_profile_name="native_receipt_helper",env=env,stdin_bytes=data,
                            runtime_timeout_seconds=10.0,max_output_bytes=binding.output_max,
                            max_active_processes=binding.tasks_max,max_job_memory_bytes=binding.memory_max)
                        with trace_backend(backend,label):
                            outcome=backend.run_managed_subprocess(ctx,spec)
                        calls.append(observe_windows(outcome,ctx.process_tracker,slots))
                        # Preserve measured native counters even if receipt validation
                        # subsequently refuses. This is diagnostic evidence, not a pass.
                        evidence=asdict(calls[-1])
                        evidence["result"]=evidence["result"].hex()
                        print("WINDOWS_NATIVE_OBSERVATION "+json.dumps(
                            {"case":label,"artifact_sha256":binding.artifact_sha256,"executable_sha256":binding.vm_sha256,"evidence":evidence},sort_keys=True),flush=True)
                        return calls[-1]
                    j=WindowsRuntimeJournal(directory,binding,authority,dispatch,oracle,slots=1,create=True)
                    if label=="success":
                        receipt=j.execute(identity,packet,expected_generation=0)
                        record=cold().inspect(identity)
                        self.assertEqual(record["receipt"]["result_hex"],sha256(packet).hexdigest())
                        self.assertEqual(record["receipt"]["contract"],CONTRACT)
                        self.assertEqual(cold().inspect(identity),record)
                        self.assertEqual(cold().inspect_quota(identity)["charge"],"HELD")
                        cold().release_quota(identity,receipt)
                        self.assertEqual(cold().inspect_quota(identity)["available"],1)
                        reports.append({"case":label,"receipt":record["receipt"],"receipt_sha256":receipt,
                            "quota":cold().inspect_quota(identity)})
                    else:
                        with self.assertRaises(JournalRefusal) as exc:
                            j.execute(identity,packet,expected_generation=0)
                        self.assertEqual(exc.exception.code,"invalid_runtime_evidence")
                        self.assertEqual(calls[0].returncode,3)
                        self.assertEqual(calls[0].job_total_processes,1)
                        self.assertEqual(calls[0].job_final_active_processes,0)
                        self.assertTrue(calls[0].verified_tree_cleanup)
                        self.assertEqual(cold().inspect(identity)["state"],"RUNNING")
                        self.assertEqual(cold().inspect_quota(identity)["available"],0)
                        reports.append({"case":label,"returncode":3,"quota":cold().inspect_quota(identity),
                            "application":cold().inspect(identity)})
                    with self.assertRaises(JournalRefusal) as exc:
                        cold().execute(identity,packet,expected_generation=0)
                    self.assertEqual(exc.exception.code,"duplicate_delivery")
                    self.assertEqual(len(calls),1)
            print("WINDOWS_NATIVE_RECEIPT_PASS "+json.dumps(reports,sort_keys=True),flush=True)
        finally:
            sys.path.remove(str(root))


if __name__=="__main__":
    unittest.main()
