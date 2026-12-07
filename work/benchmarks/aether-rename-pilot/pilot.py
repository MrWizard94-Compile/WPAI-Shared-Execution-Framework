"""Offline SEF/Aether rename pilot, private to this benchmark host.

No production catalog, provider, MCP route or write operation is registered.
The machine operator supplies an independently built/pinned Aether CLI;
the SEF request can select only one of three frozen scenarios.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from time import perf_counter_ns
from types import MappingProxyType

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "wpai-exec"))
from execution_backends import ManagedCommandSpec, run_managed_subprocess
from execution_contracts import OperationDescriptor, OperationRegistry, ResourceBounds, parse_bounded_json
from execution_core import ExecutionHost, WorkflowBudget, WorkflowDefinition, WorkflowInputRef, WorkflowStep
from execution_policy import PolicyEngine, PolicyProfile, TargetDescriptor, TargetRegistry


AETHER_SHA = "08c90f0c7e95cba0191159792bec024df262aa0e"
PROJECT = "arena-inventory.project.json"
MAIN = "showcases/arena_inventory/main.ae"
LIB = "showcases/arena_inventory/stock.ae"
HASHES = {
    PROJECT: "f6af03765138f4e53c45e5f16b928b3dc41e86feb62c496243c82a02c565b450",
    MAIN: "671c0d746b22666272c0de660d08de95f84a639f3f100f719c717562acdf1aba",
    LIB: "d1e7c8569459ecdeb5ce2f05c56c7194c58b10e443a7698ed95a45792237c536",
}
BASE_ARTIFACT = "04f69c330efb56ec8371a544df6f111572bb8744081494b636c3f2c48054df1a"
CANDIDATE_ARTIFACT = "c64beda503aeef7239e4621e4cd240e5e307326a8d270d420f9b3e76021376bd"
TARGET = "aether_inventory_fixture"
FLOW = "wpai.pilot.aether_rename"
OP = "wpai.pilot.aether_rename_plan"
PROFILE = "aether_rename_pilot_offline"
VERSION = "1.0.0"
TRUST = "class_b_constrained_subprocess"
CAPS = ("local.fs.read", "process.aether_rename.exec")
MAX_OUTPUT = 8192
BOUND = 10.0
SCENARIOS = ("fresh", "stale", "collision")
INPUT = {"type": "object", "additionalProperties": False, "required": ["scenario"],
         "properties": {"scenario": {"type": "string", "enum": list(SCENARIOS)}}}
OUTPUT_PROPERTIES = {
    "disposition": {"type": "string", "enum": ["planned", "stale", "collision"]},
    "result_sha256": {"type": "string", "pattern": "^[a-f0-9]{64}$"},
    "stdout_bytes": {"type": "integer", "minimum": 0, "maximum": MAX_OUTPUT},
    "stderr_bytes": {"type": "integer", "minimum": 0, "maximum": MAX_OUTPUT},
}
def closed(properties):
    return {"type": "object", "additionalProperties": False,
            "required": list(properties), "properties": properties}


HEX = {"type": "string", "pattern": "^[a-f0-9]{64}$"}
EDIT = closed({
    "start_byte": {"type": "integer", "minimum": 0, "maximum": MAX_OUTPUT},
    "end_byte": {"type": "integer", "minimum": 0, "maximum": MAX_OUTPUT},
    "kind": {"type": "string", "enum": ["call", "declaration"]},
})
FILE = closed({
    "unit": {"type": "string", "enum": [MAIN, LIB]},
    "before_sha256": HEX, "after_sha256": HEX,
    "edits": {"type": "array", "minItems": 1, "maxItems": 1, "items": EDIT},
})
PLAN = closed({
    "schema": {"type": "string", "enum": ["aether.project-weave-rename-plan/v1"]},
    "project_sha256": HEX, "entry": {"type": "string", "enum": [MAIN]},
    "target": {"type": "string", "enum": [LIB]},
    "from": {"type": "string", "enum": ["total"]},
    "to": {"type": "string", "enum": ["combine"]},
    "baseline_aeth_sha256": HEX, "candidate_aeth_sha256": HEX, "plan_sha256": HEX,
    "files": {"type": "array", "minItems": 2, "maxItems": 2, "items": FILE},
})
OUTPUT = {"type": "object", "additionalProperties": False,
          "required": list(OUTPUT_PROPERTIES),
          "properties": {**OUTPUT_PROPERTIES, "plan": PLAN}}



def digest(data):
    return sha256(data).hexdigest()


def read_fixture(root):
    data = {}
    for rel, expected in HASHES.items():
        path = root / rel
        if (not path.is_file() or not path.resolve().is_relative_to(root)
                or path.stat().st_size > MAX_OUTPUT):
            raise ValueError("fixture file is absent, outside root or oversized")
        with path.open("rb") as handle:
            data[rel] = handle.read(MAX_OUTPUT + 1)
        if digest(data[rel]) != expected:
            raise ValueError("fixture SHA-256 does not match pinned Aether source")
    return data


def verify_binary(cli, expected):
    if (not re.fullmatch("[a-f0-9]{64}", expected) or not cli.is_file()
            or cli.suffix.lower() != ".exe" or cli.stat().st_size > 128 * 1024**2):
        raise ValueError("expected an operator-pinned Windows Aether executable")
    h = sha256()
    remaining = 128 * 1024**2
    with cli.open("rb") as handle:
        while chunk := handle.read(1024**2):
            remaining -= len(chunk)
            if remaining < 0:
                raise ValueError("executable exceeds operator input limit")
            h.update(chunk)
    if h.hexdigest() != expected:
        raise ValueError("Aether executable SHA-256 mismatch")


def command(scenario):
    if scenario not in SCENARIOS:
        raise ValueError("unknown frozen scenario")
    out = ("project", "rename-plan", PROJECT, LIB, "total",
           "quantity" if scenario == "collision" else "combine")
    return out + ("--expect-plan-sha256", "0" * 64) if scenario == "stale" else out


def expected_plan(data):
    # Independent snapshot oracle: exactly one literal declaration marker and
    # call marker in the pinned source, not the planner's reported spans.
    files = []
    for path, marker, prefix, kind in (
        (MAIN, b"call stock.total left right", b"call stock.", "call"),
        (LIB, b"export weave total [", b"export weave ", "declaration"),
    ):
        before = data[path]
        if before.count(marker) != 1:
            raise ValueError("oracle marker is not unique")
        start = before.index(marker) + len(prefix)
        end = start + len(b"total")
        modified = before[:start] + b"combine" + before[end:]
        files.append({"unit": path, "before_sha256": digest(before),
                      "after_sha256": digest(modified),
                      "edits": [{"start_byte": start, "end_byte": end, "kind": kind}]})
    plan = {"schema": "aether.project-weave-rename-plan/v1",
            "project_sha256": digest(data[PROJECT]), "entry": MAIN, "target": LIB,
            "from": "total", "to": "combine", "baseline_aeth_sha256": BASE_ARTIFACT,
            "candidate_aeth_sha256": CANDIDATE_ARTIFACT, "files": files}
    plan["plan_sha256"] = digest(json.dumps(plan, sort_keys=True, separators=(",", ":")).encode())
    return plan


def adjudicate(scenario, rc, stdout, stderr, data):
    if max(len(stdout), len(stderr)) > MAX_OUTPUT:
        raise ValueError("unexpected Aether output size")
    if scenario == "fresh":
        actual = parse_bounded_json(stdout)
        if rc or stderr or actual != expected_plan(data):
            raise ValueError("rename plan disagrees with pinned oracle")
        disposition = "planned"
        result = actual["plan_sha256"]
    else:
        message = {"stale": b"stale rename plan", "collision": b"name collision"}[scenario]
        if rc != 1 or stdout or message not in stderr:
            raise ValueError("Aether did not refuse the frozen request as expected")
        disposition = scenario
        # Only the classification is retained; raw error text stays local.
        result = digest(message)
    normalized = {"disposition": disposition, "result_sha256": result,
                  "stdout_bytes": len(stdout), "stderr_bytes": len(stderr)}
    if scenario == "fresh":
        normalized["plan"] = actual
    return normalized


def pilot_host(root, cli, pin, env):
    def checked_operation(ctx, inp):
        scenario = inp["scenario"]
        owned = ctx.resolve_target(TARGET).local_root
        if owned != root:
            raise ValueError("fixture binding mismatch")
        immutable = read_fixture(root)
        verify_binary(cli, pin)
        result = run_managed_subprocess(ctx, ManagedCommandSpec(
            executable=cli, args=command(scenario), cwd=root,
            env_profile_name="aether_pilot_minimal", env=MappingProxyType(env),
            runtime_timeout_seconds=BOUND, max_output_bytes=MAX_OUTPUT, max_active_processes=1,
        ))
        if (result.timed_out or result.cancelled or not result.verified_tree_cleanup
                or result.job_final_active_processes != 0 or result.stdout_truncated
                or result.stderr_truncated):
            raise RuntimeError("Aether subprocess bounds or cleanup not verified")
        if read_fixture(root) != immutable:
            raise RuntimeError("fixture changed during SEF invocation")
        return adjudicate(scenario, result.returncode, result.stdout, result.stderr, immutable)

    profile = PolicyProfile(
        profile_id=PROFILE, description="Offline read-only frozen Aether rename only",
        allowed_capabilities=frozenset(CAPS), allowed_targets=frozenset({TARGET}),
        allowed_data_classes=frozenset({"public_metadata"}), allowed_trust_classes=frozenset({TRUST}),
        allowed_workflows=frozenset({FLOW}), allowed_operations=frozenset({OP}),
        max_workflow_deadline_seconds=15, max_workflow_active_steps=1, max_workflow_subprocesses=1,
        required_hard_controls=("process_tree_termination", "pipe_capture_bound",
                                "subprocess_launch_quota", "argument_array_no_shell"),
    )
    targets = TargetRegistry((TargetDescriptor(TARGET, "Disposable pinned inventory fixture",
                                               local_root=root, data_class="public_metadata"),), seal=True)
    operation = OperationDescriptor(
        operation_id=OP, version=VERSION, description="Plan one frozen Aether inventory rename request",
        input_schema=INPUT, output_schema=OUTPUT, access_class="read_only_local",
        capabilities=CAPS, target_scope=TARGET,
        resources=ResourceBounds(max_input_bytes=256, max_output_bytes=MAX_OUTPUT,
                                 max_duration_seconds=12, max_subprocesses=1, trust_class=TRUST,
                                 enforcement_mode="hard_enforced_os_subprocess"),
        handler=checked_operation, error_behavior="strict_fail",
        cancellation_behavior="os_job_tree_kill", evidence_behavior="derived_projection",
        data_class="public_metadata",
    )
    flow = WorkflowDefinition(FLOW, VERSION, "One fixed read-only Aether planning operation",
                              INPUT, OUTPUT, (TARGET,), None, CAPS,
                              WorkflowBudget(deadline_seconds=15, command_deadline_seconds=BOUND,
                                             max_active_steps=1, max_subprocesses=1,
                                             max_capture_bytes=MAX_OUTPUT, max_result_bytes=MAX_OUTPUT),
                              (WorkflowStep("plan", OP, VERSION,
                                            inputs={"scenario": WorkflowInputRef("scenario")}),), "plan")
    return ExecutionHost(registry=OperationRegistry((operation,), seal=True), workflows=(flow,),
                         max_active_steps=1, max_owned_subprocesses=1,
                         policy_engine=PolicyEngine(target_registry=targets, profiles={PROFILE: profile}))


def assess(aether_root, cli, pin):
    if os.name != "nt":
        raise ValueError("live process-control qualification is Windows-only")
    original = read_fixture(aether_root)
    verify_binary(cli, pin)
    # No PATH, provider/account variables or implicit tools. The Windows
    # Job Object controls process lifetime, not filesystem or network ACLs.
    env = {"SystemRoot": os.environ["SystemRoot"]}
    rows = []
    with tempfile.TemporaryDirectory(prefix="sef-aether-pilot-") as temp:
        work = Path(temp).resolve()
        for rel, data in original.items():
            dest = work / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
        host = pilot_host(work, cli, pin, env)
        try:
            rejected = host.execute_workflow(FLOW, VERSION, {"scenario": "fresh", "path": "other"},
                                             policy=PROFILE)
            if (rejected.output is not None or rejected.state != "REFUSED"
                    or rejected.measurements.get("total_process_launches", 0) != 0):
                raise RuntimeError("unrecognized request fields were not rejected")
            for index, scenario in enumerate(SCENARIOS * 2):
                def direct():
                    before = perf_counter_ns()
                    immutable = read_fixture(work)
                    verify_binary(cli, pin)
                    result = subprocess.run((str(cli), *command(scenario)), cwd=work, env=env,
                                            capture_output=True, timeout=BOUND, shell=False)
                    if read_fixture(work) != immutable:
                        raise RuntimeError("fixture changed during direct invocation")
                    normalized = adjudicate(scenario, result.returncode, result.stdout, result.stderr, immutable)
                    return normalized, (perf_counter_ns() - before) / 1e6

                def via_sef():
                    before = perf_counter_ns()
                    run = host.execute_workflow(FLOW, VERSION, {"scenario": scenario}, policy=PROFILE)
                    ms = (perf_counter_ns() - before) / 1e6
                    if (run.output is None or run.state != "SUCCEEDED"
                            or run.measurements["total_process_launches"] != 1):
                        raise RuntimeError(f"SEF workflow did not complete: {run.to_execution_receipt()}")
                    return run.output, ms, run.to_execution_receipt()

                if index % 2 == 0:
                    (left, elapsed), (right, mediated, receipt) = direct(), via_sef()
                else:
                    (right, mediated, receipt), (left, elapsed) = via_sef(), direct()
                if left != right or read_fixture(work) != original:
                    raise RuntimeError("direct/SEF result or fixture bytes diverged")
                if {p.relative_to(work).as_posix() for p in work.rglob("*") if p.is_file()} != set(HASHES):
                    raise RuntimeError("unexpected file appeared in the fixture")
                rows.append({"scenario": scenario, "direct_calls": 1, "sef_calls": 1,
                             "order": "direct-first" if index % 2 == 0 else "sef-first",
                             "sef_result_envelope_bytes": len(json.dumps(
                                 {"output": right, "receipt": receipt},
                                 separators=(",", ":")).encode()),
                             "direct_ms": round(elapsed, 3), "sef_ms": round(mediated, 3),
                             "observed_cli_result": right, "sef_receipt": receipt})
        finally:
            clean = host.shutdown()
        if not clean["clean"]:
            raise RuntimeError("SEF cleanup did not complete")
    if read_fixture(aether_root) != original:
        raise RuntimeError("operator source fixture changed")
    return {"schema": "wpai.pilot.aether-rename/v1", "aether_source_pin": AETHER_SHA,
            "operator_pinned_cli_sha256": pin, "sessions": rows, "cleanup": clean,
            "live_provider_sessions": 0, "qualified_model_token_savings": None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--aether-root", type=Path, required=True,
                        help="operator-selected checkout; the three fixture bytes must match the pin")
    parser.add_argument("--aether-cli", type=Path, required=True,
                        help="trusted operator-built executable from the recorded Aether source pin")
    parser.add_argument("--cli-sha256", required=True,
                        help="independently recorded SHA-256 of that trusted executable")
    args = parser.parse_args()
    try:
        print(json.dumps(assess(args.aether_root.resolve(strict=True), args.aether_cli.resolve(strict=True),
                                args.cli_sha256), sort_keys=True))
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as err:
        parser.exit(1, f"Offline Aether pilot refused: {err}\n")


if __name__ == "__main__":
    main()
