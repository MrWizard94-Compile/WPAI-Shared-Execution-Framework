"""Build or verify a deterministic wpai-exec distribution from a repository checkout."""

from __future__ import annotations

import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from zipfile import ZIP_STORED, ZipFile, ZipInfo


SOURCE = Path(__file__).resolve().parent
REPOSITORY = SOURCE.parents[1]
PACKAGE_FILES = (
    "README.md",
    "declarative_plans.py",
    "execution_backends.py",
    "execution_catalog.py",
    "execution_contracts.py",
    "execution_core.py",
    "execution_policy.py",
    "release_integrity.py",
    "repo_health.py",
    "shared_primitives.py",
    "wpai_exec.py",
)


def build_archive_bytes() -> bytes:
    members = {name: (SOURCE / name).read_bytes() for name in PACKAGE_FILES}
    w1_obj_repo = REPOSITORY / "outputs" / "W1-objective.txt"
    w1_obj_local = SOURCE / "W1-objective.txt"
    members["W1-objective.txt"] = (w1_obj_repo if w1_obj_repo.is_file() else w1_obj_local).read_bytes()
    for path in sorted((SOURCE / "tests").glob("test_*.py")):
        members[f"tests/{path.name}"] = path.read_bytes()
    members["MANIFEST.sha256"] = "".join(
        f"{sha256(content).hexdigest()}  {name}\n" for name, content in sorted(members.items())
    ).encode("ascii")

    output = BytesIO()
    with ZipFile(output, "w", compression=ZIP_STORED) as archive:
        for name, content in sorted(members.items()):
            info = ZipInfo(f"wpai-exec/{name}", date_time=(1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            archive.writestr(info, content)
    return output.getvalue()


def verify_archive(archive_path: Path, expected_bytes: bytes) -> str:
    if not archive_path.is_file():
        raise ValueError(f"Package archive missing: {archive_path}")
    actual_bytes = archive_path.read_bytes()
    expected_digest = sha256(expected_bytes).hexdigest()
    actual_digest = sha256(actual_bytes).hexdigest()
    if actual_bytes != expected_bytes:
        raise ValueError(
            f"Package archive does not reproduce byte-for-byte: {archive_path} "
            f"(actual={actual_digest}, expected={expected_digest})"
        )

    with tempfile.TemporaryDirectory(prefix="wpai-exec-verify-") as td:
        clean_dir = Path(td)
        with ZipFile(archive_path, "r") as zf:
            zf.extractall(clean_dir)
        installed_root = clean_dir / "wpai-exec"
        manifest_lines = (installed_root / "MANIFEST.sha256").read_text(encoding="ascii").splitlines()
        for line in manifest_lines:
            exp_sha, rel_name = line.split("  ", 1)
            file_sha = sha256((installed_root / rel_name).read_bytes()).hexdigest()
            if file_sha != exp_sha:
                raise ValueError(f"MANIFEST.sha256 mismatch in clean extraction for {rel_name}")

        proc = subprocess.run(
            [sys.executable, "-B", "-W", "error", "wpai_exec.py", "catalog", "list", "--profile", "sef_readonly_v1"],
            cwd=str(installed_root),
            check=True,
            capture_output=True,
            text=True,
        )
        catalog_doc = json.loads(proc.stdout)
        names = [w["public_name"] for w in catalog_doc.get("workflows", [])]
        if names != ["release_integrity_v1", "repo_health_v1"]:
            raise ValueError(f"Unexpected clean-install catalog workflows: {names!r}")
    return expected_digest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--output", type=Path, help="write deterministic archive to path")
    mode.add_argument("--verify", type=Path, help="verify existing archive reproduces byte-for-byte and runs cleanly")
    args = parser.parse_args()

    data = build_archive_bytes()
    if args.output is not None:
        args.output.write_bytes(data)
        print(sha256(data).hexdigest())
        return 0

    digest = verify_archive(args.verify, data)
    print(f"Verified reproducible wpai-exec archive {digest} and clean-install catalog discovery.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
