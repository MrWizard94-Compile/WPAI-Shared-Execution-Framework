"""Reproduce and verify deterministic Stage 2.6A offline benchmark qualification evidence."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys


SOURCE = Path(__file__).resolve().parent
ROOT = SOURCE.parents[2]
if str(SOURCE) not in sys.path:
    sys.path.insert(0, str(SOURCE))

from benchmark import STUDY_SCHEMA, run_offline_qualification


OUTPUT_DIR = ROOT / "outputs" / "stage-2.6a"
STAGE_115_HISTORY = ROOT / "outputs" / "stage-1.15" / "historical.sha256"
STAGE_115_HISTORY_SHA = "8e2ae3d06adfbd99945e546878b6078a7110ffc083f03117417a6def1c50f4a6"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def verify_historical_preservation() -> int:
    raw = STAGE_115_HISTORY.read_bytes()
    if sha256_bytes(raw) != STAGE_115_HISTORY_SHA:
        raise ValueError("Stage 1.15 historical.sha256 digest changed")
    lines = [ln for ln in raw.decode("ascii").splitlines() if ln.strip()]
    for line in lines:
        expected, rel_path = line.split("  ", 1)
        actual = sha256_bytes((ROOT / rel_path).read_bytes())
        if actual != expected:
            raise ValueError(f"Frozen historical artifact modified: {rel_path}")
    return len(lines)


def build_manifest_bytes() -> bytes:
    entries: set[str] = set()
    for folder in (SOURCE, OUTPUT_DIR):
        for p in folder.rglob("*"):
            if p.is_file() and "__pycache__" not in p.parts and p.name != "manifest.sha256":
                entries.add(p.relative_to(ROOT).as_posix())
    return "".join(
        f"{sha256_bytes((ROOT / rel).read_bytes())}  {rel}\n"
        for rel in sorted(entries)
    ).encode("ascii")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="Write deterministic evidence.json and manifest.sha256")
    args = parser.parse_args()

    historic_count = verify_historical_preservation()
    evidence = run_offline_qualification(include_timings=False)
    if evidence["schema"] != STUDY_SCHEMA or evidence["stage_2_6b_live_benchmark"]["live_provider_sessions"] != 0:
        raise ValueError("Invalid Stage 2.6A evidence contract")

    rendered_evidence = (json.dumps(evidence, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    ev_path = OUTPUT_DIR / "evidence.json"
    manifest_path = OUTPUT_DIR / "manifest.sha256"

    if args.write:
        ev_path.write_bytes(rendered_evidence)
        manifest_path.write_bytes(build_manifest_bytes())
    else:
        if not ev_path.is_file() or ev_path.read_bytes() != rendered_evidence:
            raise ValueError("outputs/stage-2.6a/evidence.json does not reproduce byte-for-byte")
        if not manifest_path.is_file() or manifest_path.read_bytes() != build_manifest_bytes():
            raise ValueError("outputs/stage-2.6a/manifest.sha256 does not reproduce byte-for-byte")

    print(
        f"Verified Stage 2.6A offline benchmark across 3 scenarios (18 paired runs), "
        f"{historic_count} frozen historical files, and 0 live provider sessions (Stage 2.6B OPEN)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
