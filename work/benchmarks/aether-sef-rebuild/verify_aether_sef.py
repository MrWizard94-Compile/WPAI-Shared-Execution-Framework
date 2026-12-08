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
PINNED_AETHER_SHA = "28baa9e8f17c1c70b18d9303cc6abd5e87987aa7"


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

    return {
        "schema": "sef.aether-bridge/v1",
        "pinned_aether_sha": PINNED_AETHER_SHA,
        "forbidden_keys_checked": len(py_dp.FORBIDDEN_EXECUTABLE_KEYS),
        "run_states_checked": len(py_ec.RUN_STATES),
        "phase3_write_envelope": wres["written_sha256"],
        "phase3_class_c_guest_result": gres["result"],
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
