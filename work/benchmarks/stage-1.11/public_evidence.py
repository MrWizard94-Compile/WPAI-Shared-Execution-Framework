"""Validate and reproduce the Stage 1.11 static publication without running a provider."""

import argparse
from datetime import date
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import re
from urllib.parse import urlsplit

from routes import (
    DISPROVEN, FIELDS, HOST_OWNED_APP_SERVER, PARTIAL, PINNED_EXTERNAL_AUTH_DESIGNATION,
    PROVEN, ROUTES, UNKNOWN,
)


ROOT = Path(__file__).resolve().parents[3]
OUTPUT = "outputs/stage-1.11"
BENCH = "work/benchmarks/stage-1.11"
PIN = "6ff1e1ca3b30fc8b914720681fcf5fe62e95f856"
BASE = "6df1d311015868947291cd9a6f189d39cd264a68"
RELEASE = "0.166.0"
TAG = "rust-v0.166.0"
TAG_OBJECT = "593389380740f7b4762771573c447ccfdc59742f"
ARCHIVE_SHA = "465226897b0327c7670faed3cdf92dd960718e8880ad18aeec51f455fb16dcb2"
LEDGER_SHA = "9e2ab60c36e4f423ff8404742eb92becaf999293c3977d3075d3b8fde38a5eaa"
HISTORY_SHA = "f853deea10601f4691c68b6eb809e177e74e42976cc9067ab954bf125a9cb9ac"
HISTORY_COUNT = 163
PUBLIC_CODE = "https://github.com/openai/codex"
PROJECT = "https://github.com/MrWizard94-Compile/WPAI-Shared-Execution-Framework"
DIGEST = re.compile(r"[a-f0-9]{64}")
IDENTIFIER = re.compile(r"[a-z][a-z0-9_]*")
PINNED_CLASSES = {"VERSION_MATCHED_SOURCE", "OFFICIAL_DOC_VERSION_MATCHED"}
APP_PROTOCOL_PATH = "codex-rs/app-server-protocol/src/protocol/v2/account.rs"
DERIVED_CLASSES = {"INFERENCE", "UNKNOWN"}
HISTORIC = "HISTORICAL_REPOSITORY_EVIDENCE"
ROLLING = "OFFICIAL_DOC_CURRENT_ONLY"
DOC_HOSTS = {"learn.chatgpt.com", "help.openai.com", "developers.openai.com"}
CLASSIFICATIONS = PINNED_CLASSES | DERIVED_CLASSES | {HISTORIC, ROLLING}
FINDINGS = {PROVEN, PARTIAL, UNKNOWN, DISPROVEN}
LEDGER_PATH = f"{OUTPUT}/source-ledger.json"
MATRIX_PATH = f"{OUTPUT}/route-matrix.json"
HISTORY_PATH = f"{OUTPUT}/historical.sha256"
MANIFEST_PATH = f"{OUTPUT}/manifest.sha256"
ARTIFACTS = sorted((
    LEDGER_PATH, MATRIX_PATH, HISTORY_PATH,
    f"{OUTPUT}/architecture.md", f"{OUTPUT}/handoff.md",
    f"{BENCH}/README.md", f"{BENCH}/public_evidence.py", f"{BENCH}/routes.py",
    f"{BENCH}/tests/test_public_evidence.py",
))
BOUNDARY = {
    "authorized_now": 0,
    "provider_processes_started": 0,
    "live_provider_sessions": 0,
    "provider_api_calls": 0,
    "account_or_config_changes": 0,
}
PROVIDERS = {"codex": "NO-GO", "antigravity": "NO-GO", "grok": "NO-GO"}


class EvidenceError(ValueError):
    """The reviewed static evidence and its generated artifacts disagree."""


def require(condition, message):
    if not condition:
        raise EvidenceError(message)


def sha(data):
    return sha256(data).hexdigest()


def canonical_json(data):
    return (json.dumps(data, ensure_ascii=True, indent=2) + "\n").encode("ascii")


def no_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def parse_json(data):
    return json.loads(data, object_pairs_hook=no_duplicate_keys)


def relative_path(path):
    parsed = PurePosixPath(path)
    return (
        str(parsed) == path and not parsed.is_absolute()
        and ":" not in path and "\\" not in path and ".." not in parsed.parts
    )


def validate_locator(claim, code, revision):
    ident = claim["id"]
    require(claim.get("revision") == revision, f"{ident}: wrong source revision")
    path = claim.get("path", "")
    symbol = claim.get("symbol", "")
    first = claim.get("line_start")
    last = claim.get("line_end")
    length = claim.get("line_count")
    require(relative_path(path) and bool(symbol), f"{ident}: missing source locator")
    require(all(type(n) is int for n in (first, last, length)) and 1 <= first <= last <= length,
            f"{ident}: invalid or missing source line range")
    require(claim.get("url") == f"{code}/blob/{revision}/{path}#L{first}-L{last}",
            f"{ident}: wrong source locator URL")
    require(DIGEST.fullmatch(claim.get("file_sha256", "")), f"{ident}: missing source file digest")


def validate_ledger(ledger, *, source_root=None, root=ROOT):
    envelope = {
        "schema_version": 1, "release": RELEASE, "source_commit": PIN,
        "project_baseline": BASE, "release_tag": TAG, "release_tag_object": TAG_OBJECT,
        "source_archive_sha256": ARCHIVE_SHA,
    }
    require(all(ledger.get(k) == v for k, v in envelope.items()), "Wrong frozen source or project baseline")
    claims = {}
    for claim in ledger["claims"]:
        ident = claim.get("id", "")
        kind = claim.get("classification")
        require(IDENTIFIER.fullmatch(ident) and ident not in claims, f"Invalid or duplicate claim ID: {ident}")
        require(kind in CLASSIFICATIONS, f"{ident}: unclassified claim or assumption")
        require(all(isinstance(claim.get(k), str) and claim[k].strip() for k in ("statement", "limit")),
                f"{ident}: statement or limit missing")
        if kind in PINNED_CLASSES:
            require("accessed_on" not in claim, f"{ident}: rolling documentation cannot prove pinned behavior")
            validate_locator(claim, PUBLIC_CODE, PIN)
            if source_root is not None:
                verify_source_file(Path(source_root), claim)
        elif kind == HISTORIC:
            validate_locator(claim, PROJECT, BASE)
            verify_source_file(root, claim)
        elif kind == ROLLING:
            url = urlsplit(claim.get("url", ""))
            require(url.scheme == "https" and url.netloc in DOC_HOSTS and claim.get("section"),
                    f"{ident}: invalid official documentation reference")
            require("revision" not in claim and "line_start" not in claim,
                    f"{ident}: rolling docs must carry no pinned attribution")
            accessed = claim.get("accessed_on", "")
            require(bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", accessed))
                    and date.fromisoformat(accessed).isoformat() == accessed,
                    f"{ident}: invalid access date")
        claims[ident] = claim
    for ident, claim in claims.items():
        if claim["classification"] in DERIVED_CLASSES:
            inputs = claim.get("inputs")
            require(isinstance(inputs, list) and inputs and set(inputs) <= claims.keys() - {ident},
                    f"{ident}: unclassified supporting assumptions")
    protocol = claims["app_protocol"]
    require(protocol["classification"] == "VERSION_MATCHED_SOURCE" and protocol.get("revision") == PIN
            and protocol.get("path") == APP_PROTOCOL_PATH
            and protocol.get("symbol") == "LoginAccountParams::ChatgptAuthTokens"
            and (protocol.get("line_start"), protocol.get("line_end")) == (98, 115),
            "app_protocol: expected the exact pinned ChatgptAuthTokens definition")
    require(PINNED_EXTERNAL_AUTH_DESIGNATION in protocol["statement"],
            "app_protocol: pinned internal-only/do-not-use designation is required")
    require(claims["app_current"]["classification"] == ROLLING,
            "app_current: rolling documentation must remain current-only")
    # Pin the human-reviewed statements as well as verifying their shape. Changing the text,
    # classification, provenance or limits requires a new review, even for a valid source link.
    require(sha(canonical_json(ledger)) == LEDGER_SHA, "Ledger differs from the reviewed evidence")
    return claims


def verify_source_file(root, claim):
    raw = (root / claim["path"]).read_bytes()
    ident = claim["id"]
    require(sha(raw) == claim["file_sha256"], f"{ident}: source bytes differ")
    lines = raw.decode("utf-8").splitlines()
    require(len(lines) == claim["line_count"], f"{ident}: source line count differs")
    if ident == "app_protocol":
        require([line.strip() for line in lines[97:98]] == [f"/// {PINNED_EXTERNAL_AUTH_DESIGNATION}"],
                "app_protocol: pinned source does not show the internal-only/do-not-use designation")


def build_matrix(claims):
    candidates = []
    for ident, (name, evidence, results) in ROUTES.items():
        require(len(results) == len(FIELDS), f"{ident}: wrong number of findings")
        require(all(state in FINDINGS and description for state, description in results),
                f"{ident}: unclassified route finding")
        require(bool(evidence) and set(evidence) <= claims.keys(), f"{ident}: unclassified route evidence")
        findings = {field: {"state": state, "detail": description}
                    for field, (state, description) in zip(FIELDS, results)}
        if ident == HOST_OWNED_APP_SERVER:
            findings["pinned_public_support"] = {
                "state": DISPROVEN,
                "detail": f"The pinned receiver is marked {PINNED_EXTERNAL_AUTH_DESIGNATION} "
                          "Rolling documentation about host-owned authentication cannot confer "
                          "public support on Codex 0.166.0.",
            }
        classes = sorted({claims[claim]["classification"] for claim in evidence})
        candidates.append({
            "id": ident,
            "candidate_mechanism": name,
            "findings": findings,
            "version_match_strength": (
                "PINNED_WITH_EXPLICIT_LIMITS" if PINNED_CLASSES.intersection(classes) else "CURRENT_ONLY"
            ),
            "evidence_provenance": list(evidence),
            "evidence_classes": classes,
            "remaining_unknowns": [field for field, value in findings.items()
                                   if value["state"] in {PARTIAL, UNKNOWN}],
            "eligible_for_future_proposal": all(value["state"] == PROVEN for value in findings.values()),
            "final_decision": "NO-GO",
            "director_approval": None,
        })
    return {
        "schema_version": 1,
        "codex_release": RELEASE,
        "pinned_source_commit": PIN,
        "codex_isolation": "PARTIAL_ISOLATION",
        "provider_routes": PROVIDERS,
        "boundary": BOUNDARY,
        "candidates": candidates,
    }


def validate_matrix(matrix, claims):
    expected = build_matrix(claims)
    candidates = matrix.get("candidates", [])
    require([row.get("id") for row in candidates] == list(ROUTES), "Missing, reordered or duplicate candidates")
    require(matrix.get("provider_routes") == PROVIDERS, "Stage 1.11 has no native route approval")
    boundary = matrix.get("boundary", {})
    require(boundary.keys() == BOUNDARY.keys() and all(type(value) is int and value == 0 for value in boundary.values()),
            "Native activity and authorization must remain zero")
    for row, reviewed in zip(candidates, expected["candidates"]):
        ident = row["id"]
        findings = row.get("findings", {})
        require(findings.keys() == reviewed["findings"].keys(), f"{ident}: missing or unexpected route field")
        require(all(value.get("state") in FINDINGS and value.get("detail") for value in findings.values()),
                f"{ident}: unclassified finding")
        all_proven = all(value["state"] == PROVEN for value in findings.values())
        require(row.get("final_decision") != "GO" or row.get("director_approval") is not None,
                f"{ident}: GO lacks a separate director approval")
        require(row.get("eligible_for_future_proposal") is all_proven,
                f"{ident}: eligibility disagrees with proof prerequisites")
        require(findings == reviewed["findings"], f"{ident}: finding differs from reviewed proof")
        require(row == reviewed, f"{ident}: decision or provenance differs from reviewed evidence")
    require(matrix == expected, "Matrix differs from the frozen Stage 1.11 scope")


def validate_history(root=ROOT):
    inventory = (root / HISTORY_PATH).read_bytes()
    require(sha(inventory) == HISTORY_SHA, "Historical inventory differs from the accepted baseline")
    lines = inventory.decode("ascii").splitlines()
    require(len(lines) == HISTORY_COUNT, "Unexpected number of historical files")
    for line in lines:
        digest, path = line.split("  ", 1)
        require(relative_path(path) and DIGEST.fullmatch(digest), "Malformed historical inventory")
        require(sha((root / path).read_bytes()) == digest, f"Historical file changed: {path}")


def stage_manifest(root=ROOT):
    return "".join(f"{sha((root / path).read_bytes())}  {path}\n" for path in ARTIFACTS).encode("ascii")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="Regenerate the matrix and publication manifest")
    parser.add_argument("--source-root", type=Path, help="Also verify the extracted public pinned source files")
    options = parser.parse_args()
    try:
        ledger = parse_json((ROOT / LEDGER_PATH).read_bytes())
        claims = validate_ledger(ledger, source_root=options.source_root)
        validate_history()
        matrix_bytes = canonical_json(build_matrix(claims))
        if options.write:
            (ROOT / MATRIX_PATH).write_bytes(matrix_bytes)
            (ROOT / MANIFEST_PATH).write_bytes(stage_manifest())
        actual_matrix = (ROOT / MATRIX_PATH).read_bytes()
        validate_matrix(parse_json(actual_matrix), claims)
        require(matrix_bytes == actual_matrix, "Route matrix does not reproduce byte-for-byte")
        require(stage_manifest() == (ROOT / MANIFEST_PATH).read_bytes(), "Publication manifest differs")
    except (ValueError, TypeError, KeyError, AttributeError, OSError) as error:
        parser.exit(1, f"Stage 1.11 verification failed: {error}\n")
    print(f"Verified {len(claims)} claims, {len(ROUTES)} NO-GO routes, {HISTORY_COUNT} historical files, "
          "and zero authorization/activity.")


if __name__ == "__main__":
    main()
