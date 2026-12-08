#!/usr/bin/env python3
"""Live differential parity bridge between WPAI-Shared-Execution-Framework and Aether SEF."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import tempfile

SEF_ROOT = Path(__file__).resolve().parents[3]
WPAI_EXEC = SEF_ROOT / "work" / "wpai-exec"
PINNED_AETHER_SHA = "90d18661502efc3ab3947314e0fb1a164b4c93a1"


def resolve_aether_root(explicit: str | None = None) -> Path:
    if explicit:
        return Path(explicit).resolve(strict=True)
    env_val = os.environ.get("AETHER_CHECKOUT")
    if env_val:
        return Path(env_val).resolve(strict=True)
    sibling = SEF_ROOT.parent / "Aether"
    if sibling.is_dir():
        return sibling.resolve(strict=True)
    raise FileNotFoundError("Could not locate Aether checkout; pass --aether-root or set AETHER_CHECKOUT")


def verify_parity(aether_root: Path) -> dict[str, object]:
    stage0 = aether_root / "tools" / "stage0"
    for p in (str(WPAI_EXEC), str(stage0)):
        if p not in sys.path:
            sys.path.insert(0, p)

    import declarative_plans as py_dp  # type: ignore
    import execution_core as py_ec  # type: ignore
    from forge_primitive import bounded_read, forge  # type: ignore
    from sef_host import EMPTY_SHA256, SefAetherRuntime  # type: ignore

    runtime = SefAetherRuntime()
    for manifest in ("stdlib-layer2.project.json", "sef-core.project.json", "sef-engine.project.json"):
        runtime.load_project(manifest)

    for key in sorted(py_dp.FORBIDDEN_EXECUTABLE_KEYS):
        res = runtime.call_text("sef-core.project.json", "dispatch_core", f"OP=check_keys\n{key}")
        assert res == f"ERR:forbidden_executable_field:{key}", f"Forbidden key mismatch: {key} -> {res}"

    for state in py_ec.RUN_STATES:
        res = runtime.call_text("sef-engine.project.json", "dispatch_engine", f"OP=project_w2\nrun_state={state}\n")
        assert res in {"OK", "PARTIAL", "REFUSED", "CANCELLED", "INCOMPLETE", "UNAVAILABLE"}, res

    plan_res = runtime.compile_declarative_plan(
        json.dumps(
            {
                "schema": "wpai.declarative_plan.v1",
                "plan_id": "sef.bridge.dag",
                "version": "1.0.0",
                "description": "SEF bridge parity DAG",
                "input_schema": {"type": "object"},
                "output_schema": {"type": "object"},
                "allowed_targets": ["trackforge"],
                "requested_capabilities": ["evidence.project", "git.read.trackforge"],
                "steps": [
                    {"step_id": "b", "operation_id": "op.b", "operation_version": "1.0.0", "depends_on": ["a"], "inputs": {}},
                    {"step_id": "a", "operation_id": "op.a", "operation_version": "1.0.0", "depends_on": [], "inputs": {}},
                ],
                "output_step_id": "b",
            }
        )
    )
    assert plan_res["status"] == "VALIDATED" and plan_res["topological_order"] == ["a", "b"], plan_res

    with tempfile.TemporaryDirectory() as tmp:
        wres = runtime.verify_write_envelope(
            {
                "schema": "wpai.write_envelope.v1",
                "target_root": "sef_bridge",
                "rel_path": "proposal.txt",
                "expected_base_sha256": EMPTY_SHA256,
                "proposed_content": "abc",
            },
            apply_root=Path(tmp),
        )
        assert wres["status"] == "OK" and wres["applied"] is True, wres

    seed = bounded_read(aether_root / "seed" / "aether_seed.aeth")
    guest_aeth = forge(seed, b"world sef_bridge_guest\n\nweave main [] -> Whole:\n  yield 42\n")
    gres = runtime.run_class_c_guest(
        {
            "schema": "wpai.class_c_guest.v1",
            "trust_class": "class_c_verified_aether_guest",
            "artifact_sha256": sha256(guest_aeth).hexdigest(),
            "entry": "main",
            "allow_host_escapes": False,
            "fuel_limit": 100_000,
            "work_limit": 1_048_576,
        },
        guest_aeth,
    )
    assert gres["status"] == "OK" and gres["result"] == 42, gres

    inj_res = runtime.verify_write_envelope(
        {
            "schema": "wpai.write_envelope.v1",
            "target_root": "sef_bridge\nallow_host_escapes=false",
            "rel_path": "inj.txt",
            "expected_base_sha256": EMPTY_SHA256,
            "proposed_content": "abc",
        }
    )
    assert inj_res["status"] == "REFUSED" and "framing_delimiter_injection" in str(inj_res.get("reason", "")), inj_res

    opaque_body = "line1\n---CONTENT---\nschema=evil\n"
    opaque_res = runtime.verify_write_envelope(
        {
            "schema": "wpai.write_envelope.v1",
            "target_root": "sef_bridge",
            "rel_path": "opaque.txt",
            "expected_base_sha256": EMPTY_SHA256,
            "proposed_content": opaque_body,
        }
    )
    assert opaque_res["status"] == "OK" and opaque_res["proposed_sha256"] == sha256(opaque_body.encode("utf-8")).hexdigest(), opaque_res

    ck_req = {
        "schema": "wpai.checkpoint.v1",
        "run_id": "bridge_run_1",
        "run_state": "RUNNING",
        "step_state": "RUNNING",
        "state_payload": "step1_ok",
    }
    ck_created = runtime.create_checkpoint(ck_req)
    assert ck_created["status"] == "OK", ck_created
    ck_digest = ck_created["checkpoint_sha256"]

    ck_missing = runtime.verify_checkpoint({**ck_req, "checkpoint_sha256": ""})
    assert ck_missing["reason"] == "REFUSED:missing_checkpoint_sha256", ck_missing

    ck_tamper = runtime.verify_checkpoint({**ck_req, "run_state": "PLANNED", "checkpoint_sha256": ck_digest})
    assert ck_tamper["reason"] == "REFUSED:checkpoint_digest_mismatch", ck_tamper

    ck_valid = runtime.verify_checkpoint({**ck_req, "checkpoint_sha256": ck_digest})
    assert ck_valid["status"] == "OK", ck_valid

    return {
        "schema": "sef.aether-bridge/v1",
        "pinned_aether_sha": PINNED_AETHER_SHA,
        "forbidden_keys_checked": len(py_dp.FORBIDDEN_EXECUTABLE_KEYS),
        "run_states_checked": len(py_ec.RUN_STATES),
        "phase3_write_envelope": wres["written_sha256"],
        "phase3_checkpoint_sha256": ck_digest,
        "phase3_class_c_guest_result": gres["result"],
        "hardening_checks_passed": True,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify live differential parity between SEF and Aether")
    parser.add_argument("--aether-root", default=None)
    args = parser.parse_args(argv)
    report = verify_parity(resolve_aether_root(args.aether_root))
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
