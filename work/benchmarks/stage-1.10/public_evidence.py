"""Replay the Windows driver-loss jobs and verify the frozen publication."""

import argparse
from hashlib import sha256
import json
import platform

from boundary_110 import DRIVER_EXIT, MISSING, PHASES, ROOT, SOURCE, WITHHELD
from boundary import JOBS, OBSERVE_PROCESS, RECOVERED_EXIT, RECOVERY_MS, WITNESS_MASKS
from cases import driver_losses, normal_control
from contract import DATASET_HASH, PACKAGE_HASH, PLAN_HASH, parse, require
from journal import VALID_EXIT
from proof import BUDGET_NS, SCHEMA
from stage_boundary import STORAGE_LIMIT
from witness import rows, token


OUTPUT = ROOT / "outputs" / "stage-1.10"
BASE = "21302b51eec4b15932b4262aaea9d98d6048a6c5"
CONSTITUTION = "0adf5ecee5f7f96ce3749944dc097a003731a6e9"
MATRIX_HASH = "9b9f7e9ffa4e8bb7d9a34c251ff9aac3df797396a7383827a3365e881b8f0559"
HISTORY_HASH = "f3ebb6f390ab35101ac92e19abcac89eecc5ab788a9b27bf8979aefa81f8739e"
STAGE18_EVIDENCE = "fea6a6fa47ae6f35c4b304be195d07766b5002b9cdd74639d8402f7989b4a55c"
STAGE19_EVIDENCE = "2f5f20a1fef6b1ca531ce7733dbffd996320304ed6db1e933a51a5d4aeb9dd02"
STAGE19_MANIFEST = "983a263cf06e21b5ff9b46f628f082e8e6c45d5c4e5fb1bca84ce70336e43139"
STAGES = ("1.2", "1.3", "1.3.1", "1.4", "1.4.1", "1.5", "1.6", "1.7", "1.8", "1.9")
MEASURED = {"elapsed_ns", "exit_codes"}


def digest(data):
    return sha256(data).hexdigest()


def files(directory):
    return {path.relative_to(ROOT).as_posix() for path in directory.rglob("*")
            if path.is_file() and "__pycache__" not in path.parts}


def inventory(paths):
    return "".join(f"{digest((ROOT/path).read_bytes())}  {path}\n" for path in sorted(paths)).encode("ascii")


def verify_prior():
    historical = (OUTPUT/"historical.sha256").read_bytes()
    paths = set().union(*(files(ROOT/location/f"stage-{stage}")
                          for stage in STAGES for location in ("work/benchmarks", "outputs")))
    require(len(paths) == 150 and digest(historical) == HISTORY_HASH and historical == inventory(paths),
            "Accepted historical artifacts differ")
    for path, expected in (
        ("outputs/stage-1.3/repeatability-plan.json", PLAN_HASH),
        ("outputs/stage-1.7/isolation-matrix.json", MATRIX_HASH),
        ("outputs/stage-1.8/evidence.json", STAGE18_EVIDENCE),
        ("outputs/stage-1.9/evidence.json", STAGE19_EVIDENCE),
        ("outputs/stage-1.9/manifest.sha256", STAGE19_MANIFEST),
    ):
        require(digest((ROOT/path).read_bytes()) == expected, "Accepted baseline artifact differs")
    matrix = parse((ROOT/"outputs/stage-1.7/isolation-matrix.json").read_bytes())
    require(matrix["authorization"]["authorized_now"] == 0 and set(matrix["routes"]) == {"codex", "antigravity", "grok"}
            and all(route["decision"] == "NO-GO" and route["authorized_sessions"] == 0 and not route["native_qualified"]
                    for route in matrix["routes"].values()), "Frozen native authorization differs")
    return parse((ROOT/"outputs/stage-1.8/evidence.json").read_bytes())


def reference_capture(captured):
    timings = {}
    for case, (raw, _, _, _, _, result) in captured.items():
        events, _ = rows(raw)
        attachment = next(event["snapshot"] for event, _ in events if event["event"] == "driver_attachment")
        timings[case] = {**{key: result[key] for key in MEASURED}, "driver_snapshot": attachment}
    return {"python": platform.python_version(), "cases": timings}


def check_reference(reference, results):
    require(reference.keys() == {"python", "cases"} and reference["python"] in ("3.10.11", "3.14.3")
            and reference["cases"].keys() == results.keys(), "Invalid Windows reference")
    for case, item in reference["cases"].items():
        require(item.keys() == MEASURED | {"driver_snapshot"}
                and type(item["elapsed_ns"]) is int and 0 <= item["elapsed_ns"] <= BUDGET_NS
                and type(item["exit_codes"]) is dict
                and all(VALID_EXIT(value) for value in item["exit_codes"].values()), "Invalid measured recovery")
        replayed = results[case]["exit_codes"]
        require(item["exit_codes"] == replayed,
                f"{case}: archived exits {item['exit_codes']} differ from replayed exits {replayed}")
        snapshot = item["driver_snapshot"]
        if case == MISSING:
            require(snapshot is None, "Missing driver journal has a false snapshot")
        else:
            require(type(snapshot) is dict and snapshot.keys() == {"bytes", "sha256"} and type(snapshot["bytes"]) is int
                    and 0 < snapshot["bytes"] <= STORAGE_LIMIT and token(snapshot["sha256"]),
                    "Invalid driver snapshot")


def render(reference):
    prior = verify_prior()
    normal = normal_control()
    control = {name: normal[name] for name in ("outcome", "fixture_eof", "exit_codes", "wire", "final_job_accounting")}
    require(all(control[key] == prior["scenarios"]["normal"][key] for key in control if key != "exit_codes")
            and control["exit_codes"] == prior["measured_windows_reference"]["cases"]["normal"]["exit_codes"],
            "Frozen normal control differs")
    captured = driver_losses()
    results = {name: capture[-1] for name, capture in captured.items()}
    for case, result in results.items():
        require(result["valid"] and result["witness_alive_after_driver_exit"] and result["driver_exit"] == DRIVER_EXIT
                and result["driver_observation_access"] == OBSERVE_PROCESS and result["guard_termination_succeeded"]
                and result["guard_exit_requested"] == RECOVERED_EXIT and not result["driver_acknowledgment"]
                and not result["driver_journal_used_for_recovery"] and not result["driver_journal_preserved"]
                and result["outcome"] == result["fixture_eof"] == "unavailable"
                and result["elapsed_ns"] <= BUDGET_NS, "Live driver-loss recovery differs")
        if case == WITHHELD:
            require(result["recovery"] == "unsettled" and result["jobs"] is None, "Withheld accounting was inferred")
        else:
            require(result["recovery"] == "settled" and result["jobs"].keys() == set(JOBS)
                    and all(job["active"] == 0 and job["members"] == [] for job in result["jobs"].values()),
                    "Owned Windows jobs did not settle")
    reference = reference_capture(captured) if reference is None else reference
    check_reference(reference, results)
    return {
        "schema": "wpai.benchmark.driver-loss-public-evidence.v1", "witness_journal_schema": SCHEMA,
        "baseline": BASE, "constitution": CONSTITUTION, "historical_files_verified": 150,
        "stage_1_7_matrix_sha256": MATRIX_HASH, "stage_1_8_1_evidence_sha256": STAGE18_EVIDENCE,
        "stage_1_9_1_evidence_sha256": STAGE19_EVIDENCE, "stage_1_9_1_manifest_sha256": STAGE19_MANIFEST,
        "fixture": {"operation": "repo_health_v1", "package_sha256": PACKAGE_HASH, "dataset_sha256": DATASET_HASH},
        "witness_job_access": WITNESS_MASKS, "recovery_budget_ms": RECOVERY_MS, "normal_control": control,
        "driver_loss": {name: {**{key: value for key, value in result.items() if key not in MEASURED},
                               "exit_roles": sorted(result["exit_codes"])} for name, result in results.items()},
        "measured_windows_reference": reference,
        "authorization": {"authorized_now":0,"provider_processes_started":0,"live_provider_sessions":0,
                          "provider_api_calls":0,"account_or_config_changes":0,"native_qualification_started":False,
                          "routes":dict.fromkeys(("codex","antigravity","grok"), "NO-GO")},
    }


def require_bytes(path, expected, regenerate):
    if regenerate:
        path.write_bytes(expected)
    require(path.read_bytes() == expected, f"{path.name} did not reproduce")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--capture", action="store_true")
    modes.add_argument("--write", action="store_true")
    args = parser.parse_args()
    artifact = OUTPUT/"evidence.json"
    reference = None if args.capture else parse(artifact.read_bytes())["measured_windows_reference"]
    data = (json.dumps(render(reference), indent=2, sort_keys=True)+"\n").encode("ascii")
    regenerate = args.capture or args.write
    require_bytes(artifact, data, regenerate)
    paths = files(SOURCE) | {f"outputs/stage-1.10/{name}" for name in
                             ("architecture.md", "evidence.json", "handoff.md", "historical.sha256")}
    require_bytes(OUTPUT/"manifest.sha256", inventory(paths), regenerate)
    print(f"Verified the normal control, {len(PHASES)} driver-loss checkpoints, one withheld observation, "
          f"one missing driver journal, 150 frozen files and {len(paths)} Stage 1.10 hashes.")


if __name__ == "__main__":
    main()
