"""Validate the static evidence and reproducible Stage 1.12 decision artifacts."""

import argparse
from datetime import date
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import re
import struct
from urllib.parse import urlsplit
from zipfile import BadZipFile

from inspect_package import EXE_NAME, EXE_SHA512, EXE_SIZE, ZIP_NAME, ZIP_SHA256, ZIP_SIZE, inspect_archive
from routes import CONDITIONS, DISPROVEN, FIELDS, MAY, NO, PARTIAL, PROVEN, ROUTES, UNKNOWN, YES


ROOT = Path(__file__).resolve().parents[3]
OUTPUT = "outputs/stage-1.12"
BENCH = "work/benchmarks/stage-1.12"
BASE = "114e36c956ba9218e425fb267b9681ecfaa89813"
REVISION = "81cbba094c9c075ec930a5e6ee2cd6c958d2f952"
VERSION = "1.5.18"
HISTORY_COUNT = 173
HISTORY_SHA = "9ad99077978f871db047213bc00e37eec85bf997b2dff7615cef8b9c315673ad"
LEDGER_SHA = "f03c2c610d96686e788c60fb0d7bdd48a648a4b9cec0f0b08a9e41cf6d789976"
PROJECT = "https://github.com/MrWizard94-Compile/WPAI-Shared-Execution-Framework"
UPSTREAM = "https://github.com/google-antigravity/antigravity-cli"
UPDATER = "https://antigravity-cli-auto-updater-974169037036.us-central1.run.app/manifests/windows_amd64.json"
ZIP_URL = f"{UPSTREAM}/releases/download/{VERSION}/{ZIP_NAME}"
ASSET_URL = "https://api.github.com/repos/google-antigravity/antigravity-cli/releases/assets/794515569"
TREE_URL = f"https://api.github.com/repos/google-antigravity/antigravity-cli/git/trees/{REVISION}?recursive=1"
CHANGELOG_SHA = "17df432719850ecdb057d77e0aa4ef665ae962f9cbc1733dd5e3bd805e281c7e"
HEX64 = re.compile(r"[a-f0-9]{64}")
IDENTIFIER = re.compile(r"[a-z][a-z0-9_]*")
CURRENT_HOSTS = {"antigravity.google", "learn.microsoft.com", "docs.cloud.google.com", "developers.google.com"}
CURRENT = "OFFICIAL_DOC_CURRENT_ONLY"
HISTORICAL = "HISTORICAL_REPOSITORY_EVIDENCE"
STATIC = "VERSION_MATCHED_STATIC_BINARY"
PINNED_DOC = "VERSION_MATCHED_OFFICIAL_DOC"
PINNED_METADATA = "VERSION_MATCHED_RELEASE_METADATA"
OTHER_RELEASE = "OFFICIAL_DOC_OTHER_RELEASE"
DERIVED = {"INFERENCE", UNKNOWN}
FINDINGS = {PROVEN, PARTIAL, UNKNOWN, DISPROVEN}
ROUTE_CONDITIONS = {YES, NO, MAY, UNKNOWN}
LEDGER_PATH = f"{OUTPUT}/source-ledger.json"
MATRIX_PATH = f"{OUTPUT}/route-matrix.json"
HISTORY_PATH = f"{OUTPUT}/historical.sha256"
MANIFEST_PATH = f"{OUTPUT}/manifest.sha256"
ARTIFACTS = sorted((
    LEDGER_PATH, MATRIX_PATH, HISTORY_PATH,
    f"{OUTPUT}/architecture.md", f"{OUTPUT}/handoff.md",
    f"{BENCH}/README.md", f"{BENCH}/public_evidence.py", f"{BENCH}/routes.py",
    f"{BENCH}/inspect_package.py", f"{BENCH}/tests/test_public_evidence.py",
))
BOUNDARY = {
    "authorized_now": 0,
    "provider_processes_started": 0,
    "live_provider_sessions": 0,
    "provider_api_calls": 0,
    "account_or_config_changes": 0,
}


class EvidenceError(ValueError):
    """A reviewed evidence invariant failed."""


def require(condition, message):
    if not condition:
        raise EvidenceError(message)


def digest(raw):
    return sha256(raw).hexdigest()


def canonical_json(value):
    return (json.dumps(value, indent=2, ensure_ascii=True) + "\n").encode("ascii")


def parse_json(raw):
    def no_duplicate_keys(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, f"Duplicate JSON key: {key}")
            result[key] = value
        return result
    return json.loads(raw, object_pairs_hook=no_duplicate_keys)


def relative_path(path):
    parts = PurePosixPath(path)
    return (str(parts) == path and not parts.is_absolute() and ".." not in parts.parts
            and ":" not in path and "\\" not in path)


def validate_locator(claim, repository, revision, raw=None):
    ident = claim["id"]
    loc = claim["locator"]
    require(loc.get("revision") == revision, f"{ident}: wrong source revision")
    path = loc.get("path", "")
    first = loc.get("line_start")
    last = loc.get("line_end")
    total = loc.get("line_count")
    require(relative_path(path) and all(type(value) is int for value in (first, last, total))
            and 1 <= first <= last <= total, f"{ident}: incomplete source locator")
    require(loc.get("url") == f"{repository}/blob/{revision}/{path}#L{first}-L{last}",
            f"{ident}: wrong source URL")
    require(HEX64.fullmatch(loc.get("file_sha256", "")), f"{ident}: missing source digest")
    if raw is not None:
        require(digest(raw) == loc["file_sha256"] and len(raw.decode("utf-8").splitlines()) == total,
                f"{ident}: source bytes or line count differ")


def validate_artifact(artifact):
    require(artifact.get("recorded_manifest_sha512") == EXE_SHA512
            and artifact.get("member_sha512") == EXE_SHA512, "Windows package SHA-512 mismatch")
    expected = {
        "installer_executable": "agy.exe", "updater_manifest": UPDATER,
        "official_release": f"{UPSTREAM}/releases/tag/{VERSION}", "release_revision": REVISION,
        "asset_metadata": ASSET_URL, "zip_url": ZIP_URL, "zip_sha256": ZIP_SHA256,
        "zip_bytes": ZIP_SIZE, "member": EXE_NAME, "member_bytes": EXE_SIZE,
    }
    require(all(artifact.get(key) == value for key, value in expected.items()), "Wrong Windows release provenance")


def validate_claim(claim, root, changelog):
    ident = claim["id"]
    kind = claim["classification"]
    loc = claim["locator"]
    version = claim["applicable_version"]
    require(all(isinstance(claim.get(k), str) and claim[k].strip() for k in ("statement", "limitation")),
            f"{ident}: missing statement or limitation")
    require("accessed_on" not in loc or kind == CURRENT,
            f"{ident}: current documentation cannot be version-matched")
    if kind == CURRENT:
        url = urlsplit(loc.get("url", ""))
        require(version == "rolling" and url.scheme == "https"
                and (url.netloc in CURRENT_HOSTS or loc["url"] == UPDATER)
                and loc.get("section") and "revision" not in loc,
                f"{ident}: invalid current-only attribution")
        accessed = loc.get("accessed_on", "")
        require(date.fromisoformat(accessed).isoformat() == accessed, f"{ident}: invalid access date")
        return
    require(version == ("1.5.17" if kind == OTHER_RELEASE else VERSION),
            f"{ident}: wrong applicable version")
    if kind == HISTORICAL:
        validate_locator(claim, PROJECT, BASE)
        validate_locator(claim, PROJECT, BASE, (root / loc["path"]).read_bytes())
    elif kind in {PINNED_DOC, OTHER_RELEASE}:
        validate_locator(claim, UPSTREAM, REVISION, changelog)
        require(loc["path"] == "CHANGELOG.md" and loc["file_sha256"] == CHANGELOG_SHA,
                f"{ident}: unsupported exact release document")
    elif kind == PINNED_METADATA:
        require(loc.get("revision") == REVISION and loc.get("url") == TREE_URL and loc.get("section"),
                f"{ident}: wrong release metadata locator")
    elif kind == STATIC:
        require(loc.get("url") == ZIP_URL and loc.get("member") == EXE_NAME
                and loc.get("artifact_sha512") == EXE_SHA512 and loc.get("section"),
                f"{ident}: wrong static executable provenance")
    elif kind == "VERSION_MATCHED_SOURCE":
        raise EvidenceError(f"{ident}: no independently established matching CLI implementation source")
    else:
        require(kind in DERIVED and loc.get("section"), f"{ident}: unclassified evidence")


def validate_ledger(ledger, *, root=ROOT, changelog=None):
    require(all(ledger.get(key) == value for key, value in {
        "schema_version": 1, "project_baseline": BASE, "provider": "Google Antigravity CLI",
        "platform": "windows-x64", "version": VERSION,
    }.items()), "Wrong Stage 1.12 baseline or pinned version")
    validate_artifact(ledger["artifact"])
    claims = {}
    for claim in ledger["claims"]:
        ident = claim["id"]
        require(IDENTIFIER.fullmatch(ident) and ident not in claims, f"Invalid or duplicate claim: {ident}")
        validate_claim(claim, root, changelog)
        claims[ident] = claim
    for ident, claim in claims.items():
        if claim["classification"] in DERIVED:
            inputs = claim["locator"].get("claim_ids")
            require(isinstance(inputs, list) and inputs and set(inputs) <= claims.keys() - {ident},
                    f"{ident}: missing or unknown supporting claim")
    require(digest(canonical_json(ledger)) == LEDGER_SHA, "Ledger differs from the reviewed evidence")
    return claims


def build_matrix(claims):
    candidates = []
    for ident, (label, sources, conditions, results) in ROUTES.items():
        require(len(results) == len(FIELDS) and all(s in FINDINGS and detail for s, detail in results),
                f"{ident}: incomplete route findings")
        require(len(conditions) == len(CONDITIONS) and set(conditions) <= ROUTE_CONDITIONS,
                f"{ident}: incomplete route conditions")
        require(sources and set(sources) <= claims.keys(), f"{ident}: unknown provenance")
        findings = {field: {"state": state, "detail": detail}
                    for field, (state, detail) in zip(FIELDS, results)}
        candidates.append({
            "id": ident,
            "mechanism": label,
            "findings": findings,
            "route_conditions": dict(zip(CONDITIONS, conditions)),
            "evidence_provenance": list(sources),
            "unresolved": [field for field, finding in findings.items()
                           if finding["state"] in {UNKNOWN, PARTIAL}],
            "eligible_for_future_proposal": all(finding["state"] == PROVEN for finding in findings.values()),
            "decision": "NO-GO",
            "director_approval": None,
        })
    return {
        "schema_version": 1,
        "provider": "antigravity",
        "release": VERSION,
        "historical_stage_1_7_classification": UNKNOWN,
        "provider_decision": "NO-GO",
        "boundary": BOUNDARY,
        "candidates": candidates,
    }


def validate_matrix(matrix, claims):
    expected = build_matrix(claims)
    boundaries = matrix["boundary"]
    require(boundaries.keys() == BOUNDARY.keys()
            and all(type(value) is int and value == 0 for value in boundaries.values()),
            "Authorization and provider activity must remain zero")
    require(matrix["provider_decision"] == "NO-GO", "No director approval for an Antigravity GO")
    candidates = matrix["candidates"]
    require([item["id"] for item in candidates] == list(ROUTES), "Missing or reordered route")
    for item, reviewed in zip(candidates, expected["candidates"]):
        ident = item["id"]
        findings = item["findings"]
        require(findings.keys() == set(FIELDS), f"{ident}: missing or unrecognized proof gate")
        require(all(value.get("state") in FINDINGS and value.get("detail") for value in findings.values()),
                f"{ident}: invalid finding")
        require(item["decision"] != "GO" or item["director_approval"] is not None,
                f"{ident}: GO requires a separate director approval")
        all_proven = all(value["state"] == PROVEN for value in findings.values())
        require(item["eligible_for_future_proposal"] is all_proven,
                f"{ident}: eligibility requires every proof gate")
        require(findings == reviewed["findings"], f"{ident}: finding differs from reviewed proof")
        require(item == reviewed, f"{ident}: decision, requirements or provenance differ")
    require(matrix == expected, "Matrix differs from the frozen decision")


def validate_history(root=ROOT):
    raw = (root / HISTORY_PATH).read_bytes()
    require(digest(raw) == HISTORY_SHA, "Historical inventory differs from the accepted baseline")
    rows = raw.decode("ascii").splitlines()
    require(len(rows) == HISTORY_COUNT, "Unexpected historical inventory size")
    for row in rows:
        expected, path = row.split("  ", 1)
        require(relative_path(path) and HEX64.fullmatch(expected), "Malformed historical inventory")
        require(digest((root / path).read_bytes()) == expected, f"Historical file changed: {path}")


def stage_manifest(root=ROOT):
    return "".join(f"{digest((root / path).read_bytes())}  {path}\n" for path in ARTIFACTS).encode("ascii")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="Regenerate the route matrix and stage manifest")
    parser.add_argument("--archive", type=Path, help="Independently verify the public Windows release ZIP")
    parser.add_argument("--changelog", type=Path, help="Also verify exact pinned release-note bytes")
    args = parser.parse_args()
    try:
        ledger = parse_json((ROOT / LEDGER_PATH).read_bytes())
        claims = validate_ledger(ledger, changelog=args.changelog.read_bytes() if args.changelog else None)
        if args.archive:
            require(inspect_archive(args.archive) == ledger["binary_observations"],
                    "Pinned PE observations differ from reviewed evidence")
        validate_history()
        expected = canonical_json(build_matrix(claims))
        if args.write:
            (ROOT / MATRIX_PATH).write_bytes(expected)
            (ROOT / MANIFEST_PATH).write_bytes(stage_manifest())
        raw_matrix = (ROOT / MATRIX_PATH).read_bytes()
        validate_matrix(parse_json(raw_matrix), claims)
        require(raw_matrix == expected, "Route matrix does not reproduce byte-for-byte")
        require((ROOT / MANIFEST_PATH).read_bytes() == stage_manifest(), "Stage manifest differs")
    except (AttributeError, BadZipFile, KeyError, OSError, TypeError, ValueError, struct.error) as error:
        parser.exit(1, f"Stage 1.12 verification failed: {error}\n")
    print(f"Verified {len(claims)} claims, {len(ROUTES)} NO-GO routes, {HISTORY_COUNT} historical files, "
          "and zero authorization/activity.")


if __name__ == "__main__":
    main()
