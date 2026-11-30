"""Tests for Stage 2.1 catalog/adapters, Stage 2.2 policy/budgets, Stage 2.3 W2 workflow, and Stage 2.7 reliability."""

from __future__ import annotations

import ast
import hashlib
from io import BytesIO, StringIO
import json
from pathlib import Path
from queue import Queue
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from zipfile import ZIP_STORED, ZipFile, ZipInfo

from execution_catalog import DECLARATIVE_PLAN_TOOL_NAME, WorkflowCatalog
from execution_contracts import OperationDescriptor, OperationRegistry, ResourceBounds
from execution_core import ExecutionHost, LiteralInput, WorkflowBudget, WorkflowDefinition, WorkflowStep
from execution_policy import (
    PolicyEngine,
    PolicyProfile,
    PolicyViolationError,
    SEF_LOCAL_OFFLINE_V1_POLICY,
    SEF_READONLY_V1_POLICY,
    TargetDescriptor,
    TargetRegistry,
    W1_COMPAT_POLICY,
    build_default_target_registry,
)
from release_integrity import (
    W2_CONTRACT,
    W2_FIELD_NAMES,
    W2_TOOL_NAME,
    W2_WORKFLOW_ID,
    build_w2_operations,
    build_w2_workflow_definition,
    compute_independent_w2_oracle,
)
import repo_health as repo
import wpai_exec as app


CLIENT = {"name": "sef-test-client", "version": "1.0"}


class _QueueIn:
    def __init__(self) -> None:
        self.lines: Queue[bytes] = Queue()
        self.rem = b""

    def readline(self, limit: int) -> bytes:
        if not self.rem:
            self.rem = self.lines.get()
        chunk, self.rem = self.rem[:limit], self.rem[limit:]
        return chunk


class _QueueOut:
    def __init__(self) -> None:
        self.lines: Queue[bytes] = Queue()

    def write(self, data: bytes | memoryview) -> int:
        raw = bytes(data)
        self.lines.put(raw)
        return len(raw)

    def flush(self) -> None:
        pass


def _open_mcp_session(test: unittest.TestCase, *, host: ExecutionHost | None = None, policy="sef_readonly_v1", version: str = app.MODERN):
    inc, out = _QueueIn(), _QueueOut()
    srv = app.Stdio(inc, out, host=host, policy=policy)
    codes: list[int] = []
    thr = threading.Thread(target=lambda: codes.append(srv.serve()), daemon=True)
    thr.start()

    def close() -> None:
        inc.lines.put(b"")
        thr.join(3)
        test.assertEqual(codes, [0])

    test.addCleanup(close)

    def send(method: str, req_id=None, **params):
        msg: dict[str, object] = {"jsonrpc": "2.0", "method": method, "params": params}
        if req_id is not None:
            msg["id"] = req_id
        inc.lines.put((json.dumps(msg) + "\n").encode("utf-8"))

    def reply():
        return json.loads(out.lines.get(timeout=4))

    meta = {"_meta": {app.META + "protocolVersion": app.MODERN, app.META + "clientCapabilities": {}}}
    if version == app.MODERN:
        send("server/discover", "init", **meta)
        reply()
        return send, reply, meta
    send("initialize", "init", protocolVersion=version, capabilities={}, clientInfo=CLIENT)
    reply()
    send("notifications/initialized")
    return send, reply, {}


def _create_clean_w2_fixture(root: Path, *, init_git: bool = True) -> None:
    (root / "docs").mkdir(parents=True, exist_ok=True)
    (root / ".github" / "workflows").mkdir(parents=True, exist_ok=True)
    (root / "outputs").mkdir(parents=True, exist_ok=True)

    readme = b"# Synthetic WPAI Fixture\n\nSee [Architecture](docs/arch.md) and [Agents](AGENTS.md).\n"
    agents = b"# Project Instructions\n\nRead [README](README.md).\n"
    arch = b"# Architecture\n\nBack to [Root README](../README.md).\n"
    (root / "README.md").write_bytes(readme)
    (root / "AGENTS.md").write_bytes(agents)
    (root / "docs" / "arch.md").write_bytes(arch)

    ci_yml = (
        b"name: Synthetic CI\n"
        b"permissions:\n"
        b"  contents: read\n"
        b"jobs:\n"
        b"  test:\n"
        b"    runs-on: windows-2025\n"
        b"    steps:\n"
        b"      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1\n"
        b"        with:\n"
        b"          persist-credentials: false\n"
        b"      - uses: actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0\n"
    )
    (root / ".github" / "workflows" / "ci.yml").write_bytes(ci_yml)

    # Create deterministic ZIP in outputs/sample-pkg.zip with embedded MANIFEST.sha256
    payload_bytes = b"deterministic package payload\n"
    inner_manifest = f"{hashlib.sha256(payload_bytes).hexdigest()}  payload.txt\n".encode("ascii")
    buf = BytesIO()
    with ZipFile(buf, "w", compression=ZIP_STORED) as zf:
        for name, content in (("pkg/MANIFEST.sha256", inner_manifest), ("pkg/payload.txt", payload_bytes)):
            zi = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            zi.create_system = 3
            zi.external_attr = 0o100644 << 16
            zf.writestr(zi, content)
    zip_bytes = buf.getvalue()
    (root / "outputs" / "sample-pkg.zip").write_bytes(zip_bytes)

    # Top-level MANIFEST.sha256 covering README.md, docs/arch.md, and outputs/sample-pkg.zip
    manifest_rows = []
    for rel in ("AGENTS.md", "README.md", "docs/arch.md", "outputs/sample-pkg.zip"):
        digest = hashlib.sha256((root / rel).read_bytes()).hexdigest()
        manifest_rows.append(f"{digest}  {rel}\n")
    (root / "MANIFEST.sha256").write_bytes("".join(manifest_rows).encode("ascii"))

    if init_git:
        env = repo.git_environment()
        subprocess.run(["git", "init", "-b", "main", str(root)], env=env, check=True, capture_output=True)
        subprocess.run(["git", "-C", str(root), "config", "user.name", "Fixture"], env=env, check=True)
        subprocess.run(["git", "-C", str(root), "config", "user.email", "fixture@wpai.local"], env=env, check=True)
        subprocess.run(["git", "-C", str(root), "add", "-A"], env=env, check=True)
        subprocess.run(["git", "-C", str(root), "commit", "-m", "Initial clean fixture"], env=env, check=True, capture_output=True)


def _make_fixture_host(sef_root: Path) -> ExecutionHost:
    targets = build_default_target_registry(sef_root=sef_root)
    policy_engine = PolicyEngine(target_registry=targets)
    return repo.create_execution_host(policy_engine=policy_engine)


class Stage21CatalogAndAdapterTests(unittest.TestCase):
    def test_discovery_filters_by_policy_is_deterministic_and_never_executes_handlers(self):
        called = False

        def poison(_ctx, _inp):
            nonlocal called
            called = True
            raise AssertionError("Discovery must never execute operation handlers")

        op = OperationDescriptor(
            operation_id="wpai.test.poison",
            version="1.0.0",
            description="Poison operation.",
            input_schema={"type": "object", "additionalProperties": False, "required": ["target"], "properties": {"target": {"type": "string"}}},
            output_schema={"type": "object", "additionalProperties": False, "required": ["contract", "status"], "properties": {"contract": {"type": "string"}, "status": {"type": "string"}}},
            access_class="pure_transform",
            capabilities=("transform.pure",),
            target_scope="sef_repository",
            resources=ResourceBounds(),
            handler=poison,
            error_behavior="strict_fail",
            cancellation_behavior="cooperative_check",
            evidence_behavior="derived_projection",
            data_class="public_metadata",
        )
        wf = WorkflowDefinition(
            workflow_id="wpai.test.poison_wf",
            version="1.0.0",
            description="Poison workflow.",
            input_schema={"type": "object", "additionalProperties": False, "required": ["target"], "properties": {"target": {"type": "string"}}},
            output_schema={"type": "object", "additionalProperties": False, "required": ["contract", "status"], "properties": {"contract": {"type": "string"}, "status": {"type": "string"}}},
            allowed_targets=("sef_repository",),
            target_input_field="target",
            allowed_capabilities=("transform.pure",),
            budget=WorkflowBudget(),
            steps=(WorkflowStep("s1", "wpai.test.poison", "1.0.0", inputs={"target": LiteralInput("sef_repository")}),),
            output_step_id="s1",
        )
        host = ExecutionHost(registry=OperationRegistry((op,), seal=True), workflows=(wf,))
        cat = app.build_default_catalog(host)
        from execution_catalog import WorkflowCatalogEntry
        cat.register(
            WorkflowCatalogEntry(
                public_name="poison_v1",
                workflow_id="wpai.test.poison_wf",
                version="1.0.0",
                contract_id="wpai.test.poison.v1",
                description="Poison entry.",
                annotations={"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False},
                mcp_output_schema=wf.output_schema,
                limitations=("Synthetic test limit.",),
            )
        )
        first = cat.list_workflows(policy="sef_readonly_v1")
        second = cat.list_workflows(policy="sef_readonly_v1")
        self.assertEqual(first, second)
        self.assertEqual([w["public_name"] for w in first], ["poison_v1"])
        self.assertEqual(cat.list_workflows(policy="w1_compat"), [])
        self.assertFalse(called)

    def test_cli_and_mcp_expose_identical_policy_filtered_capabilities_across_revisions(self):
        # 1. w1_compat exposes ONLY repo_health_v1
        w1_list = app.CATALOG.list_workflows(policy="w1_compat")
        self.assertEqual([w["public_name"] for w in w1_list], ["repo_health_v1"])
        self.assertEqual(app.CATALOG.mcp_tools_list(policy="w1_compat"), [app.TOOL_SPEC])

        # 2. sef_readonly_v1 exposes release_integrity_v1, repo_health_v1, and sef_submit_plan_v1
        ro_list = app.CATALOG.list_workflows(policy="sef_readonly_v1")
        self.assertEqual([w["public_name"] for w in ro_list], ["release_integrity_v1", "repo_health_v1"])
        ro_mcp_names = [t["name"] for t in app.CATALOG.mcp_tools_list(policy="sef_readonly_v1")]
        self.assertEqual(ro_mcp_names, ["release_integrity_v1", "repo_health_v1", DECLARATIVE_PLAN_TOOL_NAME])

        # 3. sef_local_offline_v1 hides repo_health_v1 (requires remote github capability) while exposing release_integrity_v1
        off_list = app.CATALOG.list_workflows(policy="sef_local_offline_v1")
        self.assertEqual([w["public_name"] for w in off_list], ["release_integrity_v1"])
        off_mcp_names = [t["name"] for t in app.CATALOG.mcp_tools_list(policy="sef_local_offline_v1")]
        self.assertEqual(off_mcp_names, ["release_integrity_v1", DECLARATIVE_PLAN_TOOL_NAME])

        # Verify CLI `catalog list` and `catalog inspect` match MCP across all 3 protocol revisions
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _create_clean_w2_fixture(root)
            host = _make_fixture_host(root)
            cat = app.build_default_catalog(host)

            buf = StringIO()
            with patch("sys.stdout", buf):
                rc = app.main(["catalog", "list", "--profile", "sef_readonly_v1", "--include-operations"], host=host, catalog=cat)
            self.assertEqual(rc, 0)
            cli_cat = json.loads(buf.getvalue())
            self.assertEqual([w["public_name"] for w in cli_cat["workflows"]], ["release_integrity_v1", "repo_health_v1"])
            self.assertEqual(len(cli_cat["operations"]), 27)

            buf_ins = StringIO()
            with patch("sys.stdout", buf_ins):
                rc_ins = app.main(["catalog", "inspect", "--name", "release_integrity_v1", "--profile", "sef_local_offline_v1"], host=host, catalog=cat)
            self.assertEqual(rc_ins, 0)
            inspected = json.loads(buf_ins.getvalue())
            self.assertEqual(inspected["workflow_id"], W2_WORKFLOW_ID)
            self.assertEqual(inspected["host_ceilings"]["cross_process_machine_wide"], False)

            # Inspecting repo_health_v1 under sef_local_offline_v1 is refused
            buf_den = StringIO()
            with patch("sys.stdout", buf_den):
                rc_den = app.main(["catalog", "inspect", "--name", "repo_health_v1", "--profile", "sef_local_offline_v1"], host=host, catalog=cat)
            self.assertEqual(rc_den, 2)
            self.assertEqual(json.loads(buf_den.getvalue())["status"], "REFUSED")

            # Invoke W2 via CLI `invoke` and via all 3 MCP protocol revisions and verify semantic equivalence
            buf_inv = StringIO()
            with patch("sys.stdout", buf_inv):
                rc_inv = app.main(
                    ["invoke", "--workflow", "release_integrity_v1", "--input-json", '{"target":"sef_repository"}', "--profile", "sef_local_offline_v1"],
                    host=host,
                    catalog=cat,
                )
            self.assertEqual(rc_inv, 0)
            cli_w2 = json.loads(buf_inv.getvalue())
            self.assertEqual((cli_w2["contract"], cli_w2["status"]), (W2_CONTRACT, "OK"))

            for mcp_ver in app.SUPPORTED:
                with self.subTest(mcp_version=mcp_ver):
                    send, reply, env = _open_mcp_session(self, host=host, policy="sef_local_offline_v1", version=mcp_ver)
                    send("tools/list", 10, **env)
                    listed = reply()["result"]["tools"]
                    self.assertEqual([t["name"] for t in listed], ["release_integrity_v1", DECLARATIVE_PLAN_TOOL_NAME])

                    # Calling hidden repo_health_v1 under offline policy returns -32602 Unknown tool without running anything
                    send("tools/call", 11, name="repo_health_v1", arguments={"project": "trackforge"}, **env)
                    self.assertEqual(reply()["error"]["code"], -32602)

                    send("tools/call", 12, name="release_integrity_v1", arguments={"target": "sef_repository"}, **env)
                    call_res = reply()["result"]
                    self.assertFalse(call_res["isError"])
                    mcp_w2 = call_res["structuredContent"]
                    self.assertEqual(mcp_w2["plan_digest"], cli_w2["plan_digest"])
                    self.assertEqual(
                        mcp_w2["facts"]["08_release_verdict"]["value"],
                        cli_w2["facts"]["08_release_verdict"]["value"],
                    )


class Stage22PolicyAndGovernanceTests(unittest.TestCase):
    def test_write_escalation_target_widening_missing_capability_and_unsupported_hard_controls_refused(self):
        # 1. PolicyProfile cannot be constructed with any write/delete/mutate/shell capability
        for bad_cap in ("local.fs.write", "remote.github.write", "process.shell", "code.dynamic", "repo.delete"):
            with self.assertRaises(PolicyViolationError) as p_ctx:
                PolicyProfile(
                    profile_id="bad_profile",
                    description="Invalid mutating profile.",
                    allowed_capabilities=frozenset({bad_cap}),
                    allowed_targets=frozenset({"internal"}),
                    allowed_data_classes=frozenset({"public_metadata"}),
                    allowed_trust_classes=frozenset({"class_a_trusted_in_process"}),
                )
            self.assertEqual(p_ctx.exception.code, "write_authority_prohibited")

        # 2. TargetDescriptor with read_only=False is rejected
        with self.assertRaises(PolicyViolationError) as t_ctx:
            TargetDescriptor("bad_target", "Mutating target", local_root=Path.cwd(), read_only=False)
        self.assertEqual(t_ctx.exception.code, "write_authority_prohibited")

        # 3. Offline policy refuses W1 before any step starts (missing github.read.trackforge)
        res_off = repo.HOST.execute_workflow(
            repo.WORKFLOW_ID,
            repo.WORKFLOW_VERSION,
            {"project": "trackforge"},
            policy=SEF_LOCAL_OFFLINE_V1_POLICY,
        )
        self.assertEqual((res_off.state, res_off.refusal_code), ("REFUSED", "missing_capability"))
        self.assertEqual(res_off.state_history, ("VALIDATING", "REFUSED"))
        self.assertEqual(len(res_off.steps), 0)

        # 4. Public-only data policy refuses private_repo_metadata target TrackForge before any step starts
        public_only_policy = PolicyProfile(
            profile_id="public_only",
            description="Allows only public_metadata and derived_summary.",
            allowed_capabilities=SEF_READONLY_V1_POLICY.allowed_capabilities,
            allowed_targets=frozenset({"internal", "trackforge", "sef_repository"}),
            allowed_data_classes=frozenset({"public_metadata", "derived_summary"}),
            allowed_trust_classes=SEF_READONLY_V1_POLICY.allowed_trust_classes,
        )
        res_priv = repo.HOST.execute_workflow(
            repo.WORKFLOW_ID,
            repo.WORKFLOW_VERSION,
            {"project": "trackforge"},
            policy=public_only_policy,
        )
        self.assertEqual((res_priv.state, res_priv.refusal_code), ("REFUSED", "denied_data_class"))

        # 5. Requesting an unenforceable hard control (memory_hard_cap or in_process_preemption on Class A) refuses preflight
        res_hard = repo.HOST.execute_workflow(
            W2_WORKFLOW_ID,
            "1.0.0",
            {"target": "sef_repository"},
            policy=SEF_READONLY_V1_POLICY,
            requested_hard_controls=("memory_hard_cap",),
        )
        self.assertEqual((res_hard.state, res_hard.refusal_code), ("REFUSED", "unsupported_hard_control"))

        res_preempt = repo.HOST.execute_workflow(
            W2_WORKFLOW_ID,
            "1.0.0",
            {"target": "sef_repository"},
            policy=SEF_READONLY_V1_POLICY,
            requested_hard_controls=("in_process_preemption",),
        )
        self.assertEqual((res_preempt.state, res_preempt.refusal_code), ("REFUSED", "unsupported_hard_control"))

        # 6. Budget exceeding policy ceiling refuses preflight
        tight_budget_policy = PolicyProfile(
            profile_id="tight_budget",
            description="2-second max deadline.",
            allowed_capabilities=SEF_READONLY_V1_POLICY.allowed_capabilities,
            allowed_targets=SEF_READONLY_V1_POLICY.allowed_targets,
            allowed_data_classes=SEF_READONLY_V1_POLICY.allowed_data_classes,
            allowed_trust_classes=SEF_READONLY_V1_POLICY.allowed_trust_classes,
            max_workflow_deadline_seconds=2.0,
        )
        res_bud = repo.HOST.execute_workflow(
            W2_WORKFLOW_ID,
            "1.0.0",
            {"target": "sef_repository"},
            policy=tight_budget_policy,
        )
        self.assertEqual((res_bud.state, res_bud.refusal_code), ("REFUSED", "budget_exceeds_policy"))


class Stage23SecondWorkflowAndReuseTests(unittest.TestCase):
    def test_core_modules_contain_zero_workflow_specific_branches(self):
        pkg_dir = Path(__file__).resolve().parents[1]
        core_files = (
            "execution_contracts.py",
            "execution_core.py",
            "execution_backends.py",
            "declarative_plans.py",
            "execution_catalog.py",
        )
        forbidden_literals = {
            "wpai.w1.repo_health",
            "wpai.w2.release_integrity",
            "repo_health_v1",
            "release_integrity_v1",
            "trackforge",
        }
        for fname in core_files:
            tree = ast.parse((pkg_dir / fname).read_text(encoding="utf-8"), filename=fname)
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    self.assertNotIn(
                        node.value,
                        forbidden_literals,
                        f"Domain-specific literal {node.value!r} leaked into core module {fname}",
                    )

    def test_w2_clean_planted_defects_and_gitless_fixtures_match_independent_oracle(self):
        # Case A: Clean Git + CI + Manifest + ZIP + Docs fixture
        with tempfile.TemporaryDirectory() as td_clean:
            clean_root = Path(td_clean)
            _create_clean_w2_fixture(clean_root, init_git=True)
            oracle_clean = compute_independent_w2_oracle(clean_root)
            self.assertEqual((oracle_clean["verdict"], oracle_clean["total_findings"]), ("clean", 0))

            host = _make_fixture_host(clean_root)
            run_clean = host.execute_workflow(
                W2_WORKFLOW_ID,
                "1.0.0",
                {"target": "sef_repository"},
                policy=SEF_LOCAL_OFFLINE_V1_POLICY,
            )
            self.assertEqual(run_clean.state, "SUCCEEDED")
            assert run_clean.output is not None
            facts = run_clean.output["facts"]
            self.assertEqual(tuple(facts.keys()), W2_FIELD_NAMES)
            self.assertEqual(facts["08_release_verdict"]["value"]["verdict"], oracle_clean["verdict"])
            self.assertEqual(facts["07_policy_findings"]["value"]["total_findings"], oracle_clean["total_findings"])
            self.assertEqual(facts["02_git_posture"]["value"]["head_sha"], oracle_clean["git_head_sha"])
            self.assertTrue(facts["02_git_posture"]["value"]["clean_all"])

            # Verify CLI --require-clean exits 0 on clean release snapshot
            cat_clean = app.build_default_catalog(host)
            with patch("sys.stdout", StringIO()):
                rc_clean_gate = app.main(
                    [W2_TOOL_NAME, "--target", "sef_repository", "--profile", "sef_local_offline_v1", "--require-clean"],
                    host=host,
                    catalog=cat_clean,
                )
            self.assertEqual(rc_clean_gate, 0)

        # Case B: Planted defects (unpinned CI action, missing persist-credentials, tampered manifest file, ZipSlip member, broken doc link)
        with tempfile.TemporaryDirectory() as td_bad:
            bad_root = Path(td_bad)
            _create_clean_w2_fixture(bad_root, init_git=False)

            # 1) Unpinned action + missing persist-credentials + write permission
            (bad_root / ".github" / "workflows" / "bad.yml").write_bytes(
                b"name: Bad\npermissions:\n  contents: write\njobs:\n  b:\n    runs-on: ubuntu-latest\n"
                b"    steps:\n      - uses: actions/checkout@v4\n"
            )
            # 2) Corrupt docs/arch.md after MANIFEST.sha256 was generated + add broken link
            (bad_root / "docs" / "arch.md").write_bytes(b"# Tampered\n\nBroken [link](missing-doc.md).\n")
            # 3) Add ZipSlip archive
            zbuf = BytesIO()
            with ZipFile(zbuf, "w", compression=ZIP_STORED) as zf:
                zf.writestr("../escape.txt", b"escape")
            (bad_root / "outputs" / "unsafe.zip").write_bytes(zbuf.getvalue())

            oracle_bad = compute_independent_w2_oracle(bad_root)
            self.assertEqual(oracle_bad["verdict"], "findings_present")
            self.assertGreaterEqual(oracle_bad["total_findings"], 5)

            host_bad = _make_fixture_host(bad_root)
            run_bad = host_bad.execute_workflow(
                W2_WORKFLOW_ID,
                "1.0.0",
                {"target": "sef_repository"},
                policy=SEF_LOCAL_OFFLINE_V1_POLICY,
            )
            # Git metadata is absent so 02_git_posture is unavailable -> overall run state is PARTIAL while core audits succeed!
            self.assertEqual(run_bad.state, "PARTIAL")
            assert run_bad.output is not None
            bad_facts = run_bad.output["facts"]
            self.assertEqual(bad_facts["02_git_posture"]["status"], "unavailable")
            self.assertEqual(bad_facts["02_git_posture"]["reason"], "git_metadata_absent")
            self.assertEqual(bad_facts["07_policy_findings"]["value"]["total_findings"], oracle_bad["total_findings"])
            self.assertEqual(bad_facts["08_release_verdict"]["value"]["verdict"], oracle_bad["verdict"])
            categories = {item["category"] for item in bad_facts["07_policy_findings"]["value"]["items"]}
            self.assertTrue({
                "ci_unpinned_action",
                "ci_missing_persist_credentials_false",
                "ci_broad_permissions",
                "manifest_hash_mismatch",
                "zip_unsafe_member",
                "doc_broken_link",
            }.issubset(categories))

            # Verify CLI --require-clean exits 2 when findings are present even though report status is OK
            cat_bad = app.build_default_catalog(host_bad)
            with patch("sys.stdout", StringIO()):
                rc_bad_gate = app.main(
                    [W2_TOOL_NAME, "--target", "sef_repository", "--profile", "sef_local_offline_v1", "--require-clean"],
                    host=host_bad,
                    catalog=cat_bad,
                )
            self.assertEqual(rc_bad_gate, 2)


class Stage27ReliabilityReceiptsAndShutdownTests(unittest.TestCase):
    def test_redacted_receipts_repeatable_reentry_and_host_shutdown(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _create_clean_w2_fixture(root, init_git=True)
            host = _make_fixture_host(root)
            cat = app.build_default_catalog(host)

            with patch.dict("os.environ", {"GH_TOKEN": "SYNTHETIC_PLACEHOLDER_GH_VALUE", "HF_TOKEN": "SYNTHETIC_PLACEHOLDER_HF_VALUE"}):
                # Repeat failed/refused and succeeded runs to prove zero reservation or context retention leaks
                for _ in range(3):
                    refused, _ = cat.invoke_public(
                        W2_TOOL_NAME,
                        {"target": "unregistered_target"},
                        policy="sef_readonly_v1",
                        include_receipt=True,
                    )
                    self.assertEqual(refused["status"], "DENIED")
                    self.assertEqual(refused["receipt"]["schema"], "wpai.execution_receipt.v1")

                    ok_payload, raw_json = cat.invoke_public(
                        W2_TOOL_NAME,
                        {"target": "sef_repository"},
                        policy="sef_readonly_v1",
                        include_receipt=True,
                    )
                    self.assertEqual(ok_payload["status"], "OK")
                    receipt = ok_payload["receipt"]
                    self.assertEqual(receipt["schema"], "wpai.execution_receipt.v1")
                    self.assertEqual(receipt["state"], "SUCCEEDED")
                    self.assertEqual(receipt["host_ceiling_scope"], "process_local_execution_host_instance")
                    self.assertNotIn("SYNTHETIC_PLACEHOLDER_GH_VALUE", raw_json)
                    self.assertNotIn("SYNTHETIC_PLACEHOLDER_HF_VALUE", raw_json)

            snap = host.accounting_snapshot()
            self.assertEqual(snap["active_runs"], 0)
            self.assertEqual(snap["active_steps"], 0)
            self.assertEqual(snap["active_owned_subprocesses"], 0)
            self.assertEqual(snap["total_step_acquisitions"], snap["total_step_releases"])
            self.assertEqual(len(host._live_contexts), 0)

            # Shut down host and verify subsequent requests refuse cleanly with host_shut_down
            shut = host.shutdown(grace_seconds=1.0)
            self.assertTrue(shut["clean"])
            self.assertTrue(host.is_shut_down)

            post_shut = host.execute_workflow(W2_WORKFLOW_ID, "1.0.0", {"target": "sef_repository"})
            self.assertEqual((post_shut.state, post_shut.refusal_code), ("REFUSED", "host_shut_down"))


if __name__ == "__main__":
    unittest.main()
