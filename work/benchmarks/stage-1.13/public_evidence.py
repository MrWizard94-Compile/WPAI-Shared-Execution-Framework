"""Validate the static evidence and reproducible Stage 1.13 decision artifacts."""

import argparse
from datetime import date
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path, PurePosixPath
import re
import struct
from urllib.parse import urlsplit
from zipfile import BadZipFile, ZipFile

from inspect_binary import BUILD, BUILD_LABEL, FILE_BYTES, FILE_SHA256, VERSION, inspect_file
from routes import CONDITIONS, DISPROVEN, FIELDS, MAY, NO, PARTIAL, PROVEN, ROUTES, UNKNOWN, YES


ROOT = Path(__file__).resolve().parents[3]
OUTPUT = "outputs/stage-1.13"
BENCH = "work/benchmarks/stage-1.13"
BASE = "b699ea87f8abeee7cd0b351a5cc0968fc73c9a36"
MIRROR = "2bdd1d6a6369de0e8c68132ea4539e9abd9e14a8"
SOURCE_REV = "559751fdcec02d413e4c57c8832ab275e4f44980"
SOURCE_REV_SHA = "ef218bf538f31e240aff551a39d6d9a6564b03bb2a75c49f309bf46015ee3030"
MIRROR_SHA = "dbd918f18a2a013fd6379bb000a140f3c790509babb4c0f26f7bf453cb824afb"
HISTORY_COUNT = 249
HISTORY_SHA = "7e2c4d3f2a4dc33ddfb423d06b4cb9e9869ab5e0f2d6e1bb4b965f41f2730c69"
LEDGER_SHA = "9dc36cd0d91668d26948a687b62e13f845df6afb13d6996f226ebe23c03095e1"
PROJECT = "https://github.com/MrWizard94-Compile/WPAI-Shared-Execution-Framework"
UPSTREAM = "https://github.com/xai-org/grok-build"
ARTIFACT_URL = "https://x.ai/cli/grok-1.0.92-windows-x86_64.exe"
CHANGELOG_URL = "https://x.ai/changelog/build"
CONTROL_PATH = "outputs/stage-1.2/runs/grok-control.json"
TREATMENT_PATH = "outputs/stage-1.2/runs/grok-treatment.json"
CONTROL_EVENT = "unqualified_or_unapproved_search_tool"
PRIOR_INVENTORY = "outputs/stage-1.12/historical.sha256"
PRIOR_SHA = "9ad99077978f871db047213bc00e37eec85bf997b2dff7615cef8b9c315673ad"
HEX64 = re.compile(r"[a-f0-9]{64}")
IDENTIFIER = re.compile(r"[a-z][a-z0-9_]*")
CURRENT_HOSTS = {"docs.x.ai", "x.ai", "learn.microsoft.com"}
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
    f"{BENCH}/inspect_binary.py", f"{BENCH}/tests/test_public_evidence.py",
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


def validate_artifact(artifact, observations):
    require(artifact.get("sha256") == FILE_SHA256, "Windows executable SHA-256 mismatch")
    require(artifact.get("build_marker") == BUILD
            and observations["build_label"].get("text") == BUILD_LABEL,
            "Wrong pinned build marker")
    require(all(artifact.get(key) == value for key, value in {
        "installed_name": "grok.exe", "url": ARTIFACT_URL, "file_bytes": FILE_BYTES, "format": "PE32+ AMD64",
    }.items()) and observations["machine"] == "0x8664", "Wrong Windows release provenance")


def verify_mirror(path):
    archive = path.read_bytes()
    require(digest(archive) == MIRROR_SHA, "Wrong public mirror archive digest")
    return ZipFile(BytesIO(archive))


def validate_claim(claim, root, mirror_archive):
    ident = claim["id"]
    kind = claim["classification"]
    loc = claim["locator"]
    version = claim["applicable_version"]
    require(all(isinstance(claim.get(k), str) and claim[k].strip() for k in ("statement", "limitation")),
            f"{ident}: missing statement or limitation")
    if kind == "VERSION_MATCHED_SOURCE":
        raise EvidenceError(f"{ident}: no independently matched implementation for {BUILD}")
    if kind == CURRENT:
        url = urlsplit(loc.get("url", ""))
        require(version == "rolling" and url.scheme == "https" and url.netloc in CURRENT_HOSTS
                and loc.get("section") and "revision" not in loc and "release" not in loc,
                f"{ident}: invalid current-only attribution")
        accessed = loc.get("accessed_on", "")
        require(date.fromisoformat(accessed).isoformat() == accessed, f"{ident}: invalid access date")
    elif kind == HISTORICAL:
        origin = loc.get("repository")
        if origin == "project":
            require(version == VERSION, f"{ident}: wrong historical applicability")
            validate_locator(claim, PROJECT, BASE)
            validate_locator(claim, PROJECT, BASE, (root / loc["path"]).read_bytes())
        else:
            require(origin == "upstream_mirror" and version == "unmatched_mirror",
                    f"{ident}: invalid mirror applicability")
            validate_locator(claim, UPSTREAM, MIRROR)
            if mirror_archive is not None:
                raw = mirror_archive.read(f"grok-build-{MIRROR}/{loc['path']}")
                validate_locator(claim, UPSTREAM, MIRROR, raw)
                if ident == "mirror_marker":
                    require(raw.decode("ascii").strip() == SOURCE_REV, "Unexpected mirror SOURCE_REV")
    elif kind in {PINNED_DOC, OTHER_RELEASE}:
        proper_version = VERSION if kind == PINNED_DOC else "1.0.14"
        require(version == proper_version and loc.get("release") == proper_version
                and loc.get("url") == CHANGELOG_URL and loc.get("section", "").startswith(f"Grok Build {version}"),
                f"{ident}: current documentation cannot be promoted to a version-matched release note")
    elif kind in {PINNED_METADATA, STATIC}:
        require(version == VERSION and loc.get("url") == ARTIFACT_URL and loc.get("section")
                and loc.get("artifact_sha256") == FILE_SHA256 and loc.get("build_marker") == BUILD,
                f"{ident}: wrong static executable provenance")
    else:
        require(kind in DERIVED and version == VERSION and loc.get("section"), f"{ident}: unclassified evidence")


def validate_ledger(ledger, *, root=ROOT, mirror_archive=None):
    require(all(ledger.get(key) == value for key, value in {
        "schema_version": 1, "project_baseline": BASE, "provider": "Grok Build",
        "platform": "windows-x64", "version": VERSION,
    }.items()), "Wrong Stage 1.13 baseline or pinned version")
    validate_artifact(ledger["artifact"], ledger["binary_observations"])
    mirror = ledger["mirror"]
    require(mirror == {"repository": UPSTREAM, "revision": MIRROR, "source_rev": SOURCE_REV,
                       "archive_sha256": MIRROR_SHA, "source_rev_sha256": SOURCE_REV_SHA,
                       "correspondence": "UNESTABLISHED"}, "Wrong or unsupported source mirror correspondence")
    claims = {}
    for claim in ledger["claims"]:
        ident = claim["id"]
        require(IDENTIFIER.fullmatch(ident) and ident not in claims, f"Invalid or duplicate claim: {ident}")
        validate_claim(claim, root, mirror_archive)
        claims[ident] = claim
    for ident, claim in claims.items():
        if claim["classification"] in DERIVED:
            inputs = claim["locator"].get("claim_ids")
            require(isinstance(inputs, list) and inputs and set(inputs) <= claims.keys() - {ident},
                    f"{ident}: missing or unknown supporting claim")
    require(digest(canonical_json(ledger)) == LEDGER_SHA, "Ledger differs from the reviewed evidence")
    return claims


def validate_archive_event(root=ROOT):
    control = parse_json((root / CONTROL_PATH).read_bytes())
    treatment = parse_json((root / TREATMENT_PATH).read_bytes())
    require(control.get("arm") == "control" and control.get("out_of_scope_tool_events") == [CONTROL_EVENT],
            "The historical control search event cannot be removed or ignored")
    require(treatment.get("arm") == "treatment" and treatment.get("out_of_scope_tool_events") == []
            and treatment.get("client_tool_results") == [
                {"is_fixture": True, "has_result": True, "status": "completed"}
            ], "Historical treatment result differs")
    for record in (control, treatment):
        require(record.get("client_version") == f"grok {BUILD_LABEL}"
                and record.get("auth_category") == "existing xAI OAuth subscription session"
                and record.get("isolation", {}).get("credentials_source_referenced_not_copied") is True,
                "Historical version or ordinary credential reference differs")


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
        "provider": "grok",
        "release": VERSION,
        "historical_stage_1_7_classification": "PARTIAL_ISOLATION",
        "historical_counterexample": {"path": CONTROL_PATH, "event": CONTROL_EVENT,
                                      "arm": "control", "observed": True},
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
    require(matrix["provider_decision"] == "NO-GO", "No director approval for a Grok GO")
    require(matrix.get("historical_counterexample") == expected["historical_counterexample"],
            "The historical control search event cannot be removed or ignored")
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
    protected = {}
    for row in rows:
        expected, path = row.split("  ", 1)
        require(relative_path(path) and HEX64.fullmatch(expected) and path not in protected,
                "Malformed or duplicate historical inventory path")
        protected[path] = expected
        require(digest((root / path).read_bytes()) == expected, f"Historical file changed: {path}")
    prior = (root / PRIOR_INVENTORY).read_bytes()
    require(digest(prior) == PRIOR_SHA, "Stage 1.12 historical inventory differs")
    require(all(protected.get(path) == expected for expected, path in (
        line.split("  ", 1) for line in prior.decode("ascii").splitlines()
    )), "Earlier historical inventory entry missing")
    require("outputs/stage-1.12/manifest.sha256" in protected, "Stage 1.12 publication manifest missing")


def stage_manifest(root=ROOT):
    return "".join(f"{digest((root / path).read_bytes())}  {path}\n" for path in ARTIFACTS).encode("ascii")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="Regenerate the route matrix and stage manifest")
    parser.add_argument("--binary", type=Path, help="Repeat checksum-gated inspection of the public Windows executable")
    parser.add_argument("--mirror-archive", type=Path, help="Verify the frozen unmatched mirror source bytes")
    args = parser.parse_args()
    try:
        ledger = parse_json((ROOT / LEDGER_PATH).read_bytes())
        if args.mirror_archive:
            with verify_mirror(args.mirror_archive) as mirror_archive:
                claims = validate_ledger(ledger, mirror_archive=mirror_archive)
        else:
            claims = validate_ledger(ledger)
        if args.binary:
            require(inspect_file(args.binary) == ledger["binary_observations"],
                    "Pinned PE observations differ from reviewed evidence")
        validate_archive_event()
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
        parser.exit(1, f"Stage 1.13 verification failed: {error}\n")
    print(f"Verified {len(claims)} claims, {len(ROUTES)} NO-GO routes, {HISTORY_COUNT} historical files, "
          "and zero authorization/activity.")


if __name__ == "__main__":
    main()
