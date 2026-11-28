"""Replay the Windows witness-loss experiment and verify its frozen artifacts."""

import argparse
from hashlib import sha256
import json
import platform

from stage_boundary import PHASES, ROOT, SOURCE, STORAGE_LIMIT, WITNESS_EXIT
from contract import DATASET_HASH, PACKAGE_HASH, PLAN_HASH, parse, require
from fallback_contract import MASKS, NANOSECONDS, SCHEMA
from journal import VALID_EXIT
from scenarios import fault_cases, normal_control
from witness import rows, token


OUT = ROOT / "outputs" / "stage-1.9"
BASE = "42a6bbce98fe3b27604229dede034614f00b23dd"
CONSTITUTION = "0adf5ecee5f7f96ce3749944dc097a003731a6e9"
MATRIX_HASH = "9b9f7e9ffa4e8bb7d9a34c251ff9aac3df797396a7383827a3365e881b8f0559"
HISTORY_HASH = "27694907c24c26fac23c3c463db1dd4ca4ad74bdaa8f5e2f01ae5df6f2a7f554"
STAGE18_EVIDENCE = "fea6a6fa47ae6f35c4b304be195d07766b5002b9cdd74639d8402f7989b4a55c"
STAGES = ("1.2", "1.3", "1.3.1", "1.4", "1.4.1", "1.5", "1.6", "1.7", "1.8")
MEASURED = {"elapsed_ns", "exit_codes"}


def digest(data):
    return sha256(data).hexdigest()


def files(directory):
    return {path.relative_to(ROOT).as_posix() for path in directory.rglob("*")
            if path.is_file() and "__pycache__" not in path.parts}


def inventory(paths):
    return "".join(f"{digest((ROOT / path).read_bytes())}  {path}\n" for path in sorted(paths)).encode("ascii")


def verify_history():
    historical = (OUT / "historical.sha256").read_bytes()
    paths = set().union(*(files(ROOT / location / f"stage-{stage}")
                          for location in ("work/benchmarks", "outputs") for stage in STAGES))
    require(digest(historical) == HISTORY_HASH and inventory(paths) == historical, "Frozen stage source or evidence differs")
    plan = (ROOT / "outputs/stage-1.3/repeatability-plan.json").read_bytes()
    matrix = (ROOT / "outputs/stage-1.7/isolation-matrix.json").read_bytes()
    prior = (ROOT / "outputs/stage-1.8/evidence.json").read_bytes()
    require(digest(plan) == PLAN_HASH and digest(matrix) == MATRIX_HASH and digest(prior) == STAGE18_EVIDENCE,
            "Frozen plan, isolation matrix or Stage 1.8 evidence changed")
    isolate = parse(matrix)
    require(isolate["authorization"]["authorized_now"] == 0 and set(isolate["routes"]) == {"codex", "antigravity", "grok"}
            and all(route["decision"] == "NO-GO" and not route["native_qualified"] and route["authorized_sessions"] == 0
                    for route in isolate["routes"].values()), "Native authorization boundary changed")
    return len(paths), parse(prior)


def reference_sample(cases):
    sample = {}
    for case, (raw, _, result) in cases.items():
        metadata = next(row for row, _ in rows(raw)[0] if row["event"] == "witness_attachment")
        sample[case] = {**{key: result[key] for key in MEASURED}, "witness_snapshot": metadata["at_loss"]}
    return {"python": platform.python_version(), "cases": sample}


def check_reference(reference, cases):
    require(reference.keys() == {"python", "cases"} and reference["python"] in ("3.10.11", "3.14.3")
            and reference["cases"].keys() == cases.keys(), "Invalid Windows reference set")
    for case, sample in reference["cases"].items():
        current = cases[case]
        require(sample.keys() == MEASURED | {"witness_snapshot"}
                and type(sample["elapsed_ns"]) is int and 0 <= sample["elapsed_ns"] <= NANOSECONDS
                and sample["exit_codes"].keys() == current["exit_codes"].keys()
                and all(VALID_EXIT(value) for value in sample["exit_codes"].values()),
                "Invalid reference timing or exit evidence")
        witness = sample["witness_snapshot"]
        require(witness.keys() == {"bytes", "sha256"} and type(witness["bytes"]) is int
                and 0 < witness["bytes"] <= STORAGE_LIMIT and token(witness["sha256"]),
                "Invalid witness snapshot fingerprint")


def render(reference):
    count, prior = verify_history()
    normal = normal_control()
    control = {key: normal[key] for key in ("outcome", "fixture_eof", "exit_codes", "wire", "final_job_accounting")}
    require(all(control[key] == prior["scenarios"]["normal"][key]
                for key in ("outcome", "fixture_eof", "wire", "final_job_accounting"))
            and control["exit_codes"] == prior["measured_windows_reference"]["cases"]["normal"]["exit_codes"],
            "Accepted normal control differs")
    captured = fault_cases()
    cases = {case: result for case, (_, _, result) in captured.items()}
    require(all(result["witness_exit"] == WITNESS_EXIT and not result["controller_signaled_before_guard"]
                and result["guard_termination_succeeded"] and result["witness_journal"] == "incomplete"
                and result["witness_journal_preserved"] and result["fixture_eof"] == "unavailable"
                for result in cases.values()), "Live witness boundary or recovery differs")
    reference = reference_sample(captured) if reference is None else reference
    check_reference(reference, cases)
    return {
        "schema": "wpai.benchmark.driver-fallback-public-evidence.v1", "fallback_journal_schema": SCHEMA,
        "baseline": BASE, "constitution": CONSTITUTION, "stage_1_7_matrix_sha256": MATRIX_HASH,
        "stage_1_8_evidence_sha256": STAGE18_EVIDENCE, "historical_files_verified": count,
        "fixture": {"operation": "repo_health_v1", "package_sha256": PACKAGE_HASH, "dataset_sha256": DATASET_HASH},
        "driver_access": MASKS, "recovery_budget_ms": NANOSECONDS // 1_000_000, "normal_control": control,
        "witness_loss": {case: {**{key: value for key, value in result.items() if key not in MEASURED},
                                "exit_roles": sorted(result["exit_codes"])} for case, result in cases.items()},
        "measured_windows_reference": reference, "authorization": {
            "authorized_now": 0, "provider_processes_started": 0, "live_provider_sessions": 0, "provider_api_calls": 0,
            "account_or_config_changes": 0, "native_qualification_started": False,
            "routes": dict.fromkeys(("codex", "antigravity", "grok"), "NO-GO")},
    }


def check(path, data, write):
    if write:
        path.write_bytes(data)
    require(path.read_bytes() == data, f"{path.name} did not reproduce")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--capture", action="store_true")
    mode.add_argument("--write", action="store_true")
    args = parser.parse_args()
    evidence_path = OUT / "evidence.json"
    reference = None if args.capture else parse(evidence_path.read_bytes())["measured_windows_reference"]
    evidence = (json.dumps(render(reference), indent=2, sort_keys=True) + "\n").encode("ascii")
    check(evidence_path, evidence, args.write or args.capture)
    manifest = OUT / "manifest.sha256"
    paths = files(SOURCE) | {f"outputs/stage-1.9/{name}" for name in
                             ("architecture.md", "evidence.json", "handoff.md", "historical.sha256")}
    check(manifest, inventory(paths), args.write or args.capture)
    print(f"Verified Stage 1.8 normal control, {len(PHASES)} real witness losses, one withheld fixture observation, "
          f"137 frozen files and {len(paths)} Stage 1.9 hashes.")


if __name__ == "__main__":
    main()
