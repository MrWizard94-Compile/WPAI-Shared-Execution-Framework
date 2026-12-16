"""OPB S1: refusal before effects on unqualified Class B platforms."""

from __future__ import annotations

import sys
import unittest
from unittest.mock import Mock, patch

import execution_backends as b


class ClassBPlatformAdmissionTests(unittest.TestCase):
    def assert_refused(self, operation, code="unsupported_platform"):
        with self.assertRaises(b.BackendRefusalError) as exc:
            operation()
        self.assertEqual(exc.exception.code, code)

    def check_unsupported(self):
        registry = b.BackendRegistry()
        backend = b.ManagedSubprocessBackend()
        context, descriptor, spec = Mock(), Mock(), Mock()
        with patch.object(b.subprocess, "Popen") as popen:
            self.assertFalse(backend.capabilities.supports_current_platform())
            self.assert_refused(lambda: registry.resolve("class_b_constrained_subprocess"))
            self.assert_refused(lambda: backend.execute(context, descriptor, {}))
            self.assert_refused(lambda: b.run_managed_subprocess(context, spec))
            self.assert_refused(b._WindowsJobGuard)
            popen.assert_not_called()
        self.assertEqual(context.mock_calls, [])
        self.assertEqual(descriptor.mock_calls, [])
        self.assertEqual(spec.mock_calls, [])
        self.assertIsInstance(registry.resolve("class_a_trusted_in_process"), b.TrustedInProcessBackend)
        self.assert_refused(lambda: registry.resolve("class_c_untrusted_third_party"), "untrusted_code_not_qualified")

    def test_catalog_declares_windows_only_and_scoped_memory_cap(self):
        row = next(r for r in b.BackendRegistry().catalog() if "class_b_constrained_subprocess" in r["trust_classes"])
        self.assertEqual(row["supported_platforms"], ["win32"])
        self.assertEqual(row["control_classifications"]["memory_hard_cap"], "hard_enforced_os_or_backend")
        self.assertEqual(row["control_classifications"]["active_process_hard_cap"], "hard_enforced_os_or_backend")
        self.assertIn("aggregate committed memory", row["reservation_semantics"])
        self.assertEqual(b.TrustedInProcessBackend.capabilities.control_classifications["memory_hard_cap"], "unavailable")

    def test_simulated_linux_macos_and_other_platforms_refuse_before_effects(self):
        for platform in ("linux", "darwin", "freebsd"):
            with self.subTest(platform=platform), patch.object(b.sys, "platform", platform), patch.object(b, "IS_WINDOWS", False):
                self.check_unsupported()

    def test_invalid_limits_refuse_before_os_admission(self):
        for active, memory, code in (
            (0, b.DEFAULT_JOB_MEMORY_BYTES, "invalid_process_limit"),
            (65, b.DEFAULT_JOB_MEMORY_BYTES, "invalid_process_limit"),
            (True, b.DEFAULT_JOB_MEMORY_BYTES, "invalid_process_limit"),
            (8, 0, "invalid_job_memory_limit"),
            (8, b.DEFAULT_JOB_MEMORY_BYTES + 4096, "invalid_job_memory_limit"),
            (8, b.MIN_JOB_MEMORY_BYTES + 1, "invalid_job_memory_limit"),
            (8, None, "invalid_job_memory_limit"),
        ):
            with self.subTest(active=active, memory=memory):
                self.assert_refused(lambda: b._validate_job_limits(active, memory), code)

    def test_catalog_filters_unsupported_workflows_without_launching(self):
        import wpai_exec as app
        from execution_policy import PolicyViolationError
        for platform in ("linux", "darwin", "freebsd"):
            with self.subTest(platform=platform), patch.object(b.sys, "platform", platform), patch.object(b.subprocess, "Popen") as launch:
                workflows = app.CATALOG.list_workflows(policy="sef_readonly_v1")
                self.assertEqual([row["public_name"] for row in workflows], ["repo_health_v1"])
                tools = app.CATALOG.mcp_tools_list(policy="sef_readonly_v1")
                self.assertIn("repo_health_v1", [row["name"] for row in tools])
                self.assertNotIn("release_integrity_v1", [row["name"] for row in tools])
                self.assertEqual(app.CATALOG.list_workflows(policy="sef_local_offline_v1"), [])
                with self.assertRaises(PolicyViolationError) as refusal:
                    app.CATALOG.inspect_capability("release_integrity_v1", policy="sef_readonly_v1")
                self.assertEqual(refusal.exception.code, "unauthorized_workflow")
                self.assert_refused(lambda: b.BackendRegistry().resolve("class_b_constrained_subprocess"))
                launch.assert_not_called()

    def test_actual_host_admission(self):
        if sys.platform == "win32":
            self.assertIsInstance(b.BackendRegistry().resolve("class_b_constrained_subprocess"), b.ManagedSubprocessBackend)
        else:
            self.check_unsupported()

    def test_absent_guard_cannot_claim_empty_or_terminated(self):
        guard = object.__new__(b._WindowsJobGuard)
        guard.handle = None
        with patch.object(b.sys, "platform", "win32"), patch.object(b, "IS_WINDOWS", True):
            for op in (lambda: guard.assign(1), guard.active_and_total, guard.terminate, lambda: guard.wait_empty(0)):
                self.assert_refused(op, "job_guard_unavailable")
        guard.close()


if __name__ == "__main__":
    unittest.main()
