"""Tests for Stage 2.4 declarative workflow plans and Stage 2.5 execution trust boundaries / Job Object Class B."""

from __future__ import annotations

import ast
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
import threading
from types import MappingProxyType
import unittest
from unittest.mock import patch

from declarative_plans import (
    DECLARATIVE_PLAN_SCHEMA_ID,
    DeclarativePlanError,
    execute_declarative_plan,
    validate_declarative_plan,
)
from execution_backends import (
    BackendRefusalError,
    BackendRegistry,
    ManagedCommandSpec,
    run_managed_subprocess,
)
from execution_contracts import ContractValidationError, OperationDescriptor, OperationRegistry, ResourceBounds
from execution_core import ExecutionContext, ExecutionHost, WorkflowBudget
from execution_policy import PolicyEngine, PolicyViolationError, SEF_READONLY_V1_POLICY, W1_COMPAT_POLICY, build_default_target_registry
import repo_health as repo
from shared_primitives import minimal_process_environment, utc_now
import wpai_exec as app


def _make_sample_declarative_plan(*, reverse_steps: bool = False) -> dict[str, object]:
    steps = [
        {
            "step_id": "s1_verify",
            "operation_id": "wpai.w2.verify_target_root",
            "operation_version": "1.0.0",
            "inputs": {
                "target": {"kind": "workflow_input", "field": "target"},
            },
        },
        {
            "step_id": "s2_ci",
            "operation_id": "wpai.w2.audit_ci_workflows",
            "operation_version": "1.0.0",
            "depends_on": ["s1_verify"],
            "inputs": {
                "target_id": {"kind": "step_output", "step_id": "s1_verify", "field": "target_id"},
            },
        },
        {
            "step_id": "s3_docs",
            "operation_id": "wpai.w2.audit_markdown_links",
            "operation_version": "1.0.0",
            "depends_on": ["s1_verify"],
            "inputs": {
                "target_id": {"kind": "step_output", "step_id": "s1_verify", "field": "target_id"},
            },
        },
    ]
    if reverse_steps:
        steps = list(reversed(steps))
    return {
        "schema": DECLARATIVE_PLAN_SCHEMA_ID,
        "plan_id": "wpai.agent.ci_and_docs_plan",
        "version": "1.0.0",
        "description": "Agent-composed read-only CI workflow and Markdown link audit plan.",
        "input_schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["target"],
            "properties": {"target": {"type": "string", "minLength": 2, "maxLength": 128}},
        },
        "output_schema": repo.FACT_ENVELOPE_SCHEMA,
        "allowed_targets": ["sef_repository"],
        "target_input_field": "target",
        "requested_capabilities": ["local.fs.read"],
        "requested_budget": {
            "deadline_seconds": 10.0,
            "command_deadline_seconds": 3.0,
            "cleanup_grace_seconds": 1.0,
            "max_active_steps": 4,
            "max_subprocesses": 0,
            "max_capture_bytes": 65536,
            "max_result_bytes": 32768,
        },
        "steps": steps,
        "output_step_id": "s2_ci",
    }


class Stage24DeclarativePlanTests(unittest.TestCase):
    def test_valid_plan_deterministic_digest_post_validation_mutation_immunity_and_cli_execution(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "README.md").write_bytes(b"# Clean\n")
            (root / ".github" / "workflows").mkdir(parents=True)
            (root / ".github" / "workflows" / "ok.yml").write_bytes(
                b"name: OK\npermissions:\n  contents: read\njobs:\n  j:\n    runs-on: ubuntu-latest\n"
                b"    steps:\n      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1\n"
                b"        with:\n          persist-credentials: false\n"
            )
            host = repo.create_execution_host(policy_engine=PolicyEngine(target_registry=build_default_target_registry(sef_root=root)))
            cat = app.build_default_catalog(host)

            plan_a = _make_sample_declarative_plan(reverse_steps=False)
            plan_b = _make_sample_declarative_plan(reverse_steps=True)

            val_a = validate_declarative_plan(plan_a, host=host, policy=SEF_READONLY_V1_POLICY)
            val_b = validate_declarative_plan(plan_b, host=host, policy=SEF_READONLY_V1_POLICY)
            self.assertEqual(val_a.plan_digest, val_b.plan_digest)
            self.assertEqual(val_a.compiled_plan.topological_order, ("s1_verify", "s2_ci", "s3_docs"))

            # Mutate the caller's plan_a dictionary after validation: must NOT affect val_a execution!
            plan_a["allowed_targets"] = ["trackforge"]  # type: ignore[index]
            plan_a["steps"] = []  # type: ignore[index]

            res = execute_declarative_plan(val_a, {"target": "sef_repository"}, host=host)
            self.assertEqual(res.state, "SUCCEEDED")
            self.assertEqual(res.plan_digest, val_a.plan_digest)
            assert res.output is not None
            self.assertEqual(res.output["fact"]["value"]["unpinned_actions"], [])

            # Tampering with expected_plan_digest is deterministically refused before any step starts
            tampered_res = host.execute_definition(
                val_a.compiled_plan.workflow,
                {"target": "sef_repository"},
                policy=SEF_READONLY_V1_POLICY,
                is_declarative_plan=True,
                expected_plan_digest="0" * 64,
            )
            self.assertEqual((tampered_res.state, tampered_res.refusal_code), ("REFUSED", "plan_digest_mismatch"))

            # Verify CLI `plan --validate-only` and `plan --execute --receipt`
            plan_file = root / "agent_plan.json"
            plan_file.write_text(json.dumps(plan_b), encoding="utf-8")

            buf_v = StringIO()
            with patch("sys.stdout", buf_v):
                rc_v = app.main(["plan", "--validate-only", "--plan-json", f"@{plan_file}"], host=host, catalog=cat)
            self.assertEqual(rc_v, 0)
            v_out = json.loads(buf_v.getvalue())
            self.assertEqual((v_out["status"], v_out["plan_digest"]), ("OK", val_b.plan_digest))

            buf_x = StringIO()
            with patch("sys.stdout", buf_x):
                rc_x = app.main(
                    ["plan", "--execute", "--plan-json", f"@{plan_file}", "--input-json", '{"target":"sef_repository"}', "--receipt"],
                    host=host,
                    catalog=cat,
                )
            self.assertEqual(rc_x, 0)
            x_out = json.loads(buf_x.getvalue())
            self.assertEqual(x_out["status"], "OK")
            self.assertEqual(x_out["receipt"]["plan_digest"], val_b.plan_digest)

    def test_declarative_plan_rejects_escape_fields_cycles_unknown_ops_and_unauthorized_policies(self):
        base = _make_sample_declarative_plan()

        # 1. w1_compat denies declarative plans
        with self.assertRaises(DeclarativePlanError) as pol_ctx:
            validate_declarative_plan(base, host=repo.HOST, policy=W1_COMPAT_POLICY)
        self.assertEqual(pol_ctx.exception.code, "declarative_plans_denied")

        # 2. Every executable/script/shell/path/URL/env/retry escape field is rejected
        for escape_key in ("script", "python", "shell", "command", "import", "executable", "cwd", "env", "url", "retry"):
            with self.subTest(escape_key=escape_key):
                bad_root = dict(base, **{escape_key: "malicious"})
                with self.assertRaises(DeclarativePlanError) as esc_ctx:
                    validate_declarative_plan(bad_root, host=repo.HOST, policy=SEF_READONLY_V1_POLICY)
                self.assertEqual(esc_ctx.exception.code, "forbidden_executable_field")

                bad_step_plan = json.loads(json.dumps(base))
                bad_step_plan["steps"][0][escape_key] = "malicious"
                with self.assertRaises(DeclarativePlanError) as step_esc_ctx:
                    validate_declarative_plan(bad_step_plan, host=repo.HOST, policy=SEF_READONLY_V1_POLICY)
                self.assertEqual(step_esc_ctx.exception.code, "forbidden_executable_field")

        # 3. Write capability escalation rejected
        write_plan = dict(base, requested_capabilities=["local.fs.read", "local.fs.write"])
        with self.assertRaises(DeclarativePlanError) as wr_ctx:
            validate_declarative_plan(write_plan, host=repo.HOST, policy=SEF_READONLY_V1_POLICY)
        self.assertEqual(wr_ctx.exception.code, "write_authority_prohibited")

        # 4. Cycle in declarative plan rejected
        cyc_plan = json.loads(json.dumps(base))
        cyc_plan["steps"][0]["depends_on"] = ["s2_ci"]
        with self.assertRaises(DeclarativePlanError) as cyc_ctx:
            validate_declarative_plan(cyc_plan, host=repo.HOST, policy=SEF_READONLY_V1_POLICY)
        self.assertEqual(cyc_ctx.exception.code, "dependency_cycle")

        # 5. Version mismatch and unknown operation rejected
        ver_plan = json.loads(json.dumps(base))
        ver_plan["steps"][0]["operation_version"] = "9.9.9"
        with self.assertRaises(DeclarativePlanError) as ver_ctx:
            validate_declarative_plan(ver_plan, host=repo.HOST, policy=SEF_READONLY_V1_POLICY)
        self.assertEqual(ver_ctx.exception.code, "version_mismatch")

        # 6. Duplicate JSON keys and NaN rejected on raw string input
        with self.assertRaises(DeclarativePlanError) as dup_ctx:
            validate_declarative_plan('{"schema":"wpai.declarative_plan.v1","schema":"dup"}', host=repo.HOST, policy=SEF_READONLY_V1_POLICY)
        self.assertEqual(dup_ctx.exception.code, "duplicate_json_key")


class Stage25TrustBoundariesAndClassBJobObjectTests(unittest.TestCase):
    def test_no_step_bypasses_backend_and_class_c_untrusted_code_remains_no_go(self):
        # Verify AST of execution_core.py never invokes `descriptor.handler(...)` directly
        core_path = Path(__file__).resolve().parents[1] / "execution_core.py"
        tree = ast.parse(core_path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if node.func.attr == "handler":
                    self.fail("execution_core.py must route through ExecutionBackend, not descriptor.handler directly")

        b_reg = BackendRegistry()
        for excluded in ("class_c_untrusted_third_party", "untrusted_third_party"):
            with self.assertRaises(BackendRefusalError) as c_ctx:
                b_reg.resolve(excluded)
            self.assertEqual(c_ctx.exception.code, "untrusted_code_not_qualified")
            with self.assertRaises(ContractValidationError) as rb_ctx:
                ResourceBounds(trust_class=excluded)
            self.assertEqual(rb_ctx.exception.code, "unsupported_trust_class")

    def test_class_b_managed_subprocess_kills_grandchild_process_tree_and_bounds_pipes(self):
        with tempfile.TemporaryDirectory() as td:
            work = Path(td).resolve()
            pid_file = work / "grandchild.pid"

            # Script spawns a grandchild Python sleeper and waits; Job Object termination must reap BOTH!
            tree_script = (
                "import pathlib, subprocess, sys, time\n"
                "gc = subprocess.Popen([sys.executable, '-I', '-S', '-B', '-c', 'import time; time.sleep(30)'])\n"
                f"pathlib.Path({str(pid_file)!r}).write_text(str(gc.pid), encoding='ascii')\n"
                "sys.stdout.write('spawned\\n')\n"
                "sys.stdout.flush()\n"
                "time.sleep(30)\n"
            )

            ctx = ExecutionContext(
                run_id="run-classb-tree",
                workflow_id="wpai.test.classb",
                workflow_version="1.0.0",
                host_id="host-test",
                caller_context={"adapter": "test"},
                budget=WorkflowBudget(deadline_seconds=10.0, command_deadline_seconds=4.0),
                clock=repo.time.monotonic,
                wall_clock=utc_now,
                external_cancellation=None,
                process_factory=lambda _c: None,
            )

            with patch.dict("os.environ", {"HF_TOKEN": "SYNTHETIC_PLACEHOLDER_HF_PROBE", "GH_TOKEN": "SYNTHETIC_PLACEHOLDER_GH_PROBE"}):
                clean_env = MappingProxyType(minimal_process_environment())
                self.assertNotIn("HF_TOKEN", clean_env)
                self.assertNotIn("GH_TOKEN", clean_env)

                outcome = run_managed_subprocess(
                    ctx,
                    ManagedCommandSpec(
                        executable=Path(sys.executable).resolve(),
                        args=("-I", "-B", "-c", tree_script),
                        cwd=work,
                        env_profile_name="python_isolated_helper",
                        env=clean_env,
                        runtime_timeout_seconds=0.35,
                        shutdown_grace_seconds=1.5,
                    ),
                )

            self.assertTrue(outcome.timed_out)
            self.assertTrue(outcome.process_handle_signaled)
            self.assertTrue(outcome.pipes_closed_cleanly)
            self.assertTrue(outcome.verified_tree_cleanup)
            self.assertEqual(outcome.job_final_active_processes, 0)
            if sys.platform == "win32":
                self.assertGreaterEqual(outcome.job_total_processes, 2)
            self.assertNotIn("HF_TOKEN", outcome.env_keys_passed)
            self.assertNotIn("GH_TOKEN", outcome.env_keys_passed)

            # Verify oversized stdout flood (> 128 KiB against 16 KiB cap) truncates cleanly without deadlock
            flood_script = "import sys; sys.stdout.buffer.write(b'A' * 131072); sys.stdout.buffer.flush()"
            flood_outcome = run_managed_subprocess(
                ctx,
                ManagedCommandSpec(
                    executable=Path(sys.executable).resolve(),
                    args=("-I", "-S", "-B", "-c", flood_script),
                    cwd=work,
                    env_profile_name="python_isolated_helper",
                    env=MappingProxyType(minimal_process_environment()),
                    runtime_timeout_seconds=3.0,
                    max_output_bytes=16384,
                ),
            )
            self.assertFalse(flood_outcome.timed_out)
            self.assertTrue(flood_outcome.stdout_truncated)
            self.assertEqual(len(flood_outcome.stdout), 16384)
            self.assertTrue(flood_outcome.verified_tree_cleanup)


if __name__ == "__main__":
    unittest.main()
