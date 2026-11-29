"""Validate the non-authorizing Antigravity ACP investigation offline."""

import argparse
from collections import Counter
from pathlib import Path
from runpy import run_path
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[3]
PRIOR = run_path(str(ROOT / "work/benchmarks/stage-1.14/public_evidence.py"))
EvidenceError = PRIOR["EvidenceError"]
require = PRIOR["require"]
digest = PRIOR["digest"]
parse_inventory = PRIOR["parse_inventory"]
inventory_bytes = PRIOR["inventory_bytes"]
canonical_json = PRIOR["canonical_json"]
parse_json = PRIOR["parse_json"]
FIELDS = PRIOR["FIELDS"]
BOUNDARY = PRIOR["BOUNDARY"]
zero_boundary = PRIOR["zero_boundary"]
BASE = "ce95007343796b8c1e4a6f7b5713cc70f64a0f9a"
LAW = "0adf5ecee5f7f96ce3749944dc097a003731a6e9"
PRIOR_HISTORY = "outputs/stage-1.14/historical.sha256"
PRIOR_HISTORY_SHA = "9023238e69042fc8c923b3ac733ecdbd8410ce4a6d7c10d45024bb5eca654c47"
PRIOR_MANIFEST = "outputs/stage-1.14/manifest.sha256"
PRIOR_MANIFEST_SHA = "dbd965045e7b2fb8b154c6d8b637f8f5e1cd60d16106f9b1cd8fee389119633b"
HISTORY_SHA = "8e2ae3d06adfbd99945e546878b6078a7110ffc083f03117417a6def1c50f4a6"
LEDGER_SHA = "82a7be239cfbce869993e4e8f24f5408cfcf4824ffd4c42ca251472570ec9c12"
PROVIDER = "antigravity"
CANDIDATE = "acp_cached_cli"
OUTPUT = "outputs/stage-1.15"
BENCH = "work/benchmarks/stage-1.15"
LEDGER = f"{OUTPUT}/source-ledger.json"
HISTORY = f"{OUTPUT}/historical.sha256"
MATRIX = f"{OUTPUT}/route-matrix.json"
MANIFEST = f"{OUTPUT}/manifest.sha256"
INSPECTOR = f"{BENCH}/inspect_binary.py"
ARTIFACTS = (
    LEDGER, HISTORY, MATRIX, f"{OUTPUT}/architecture.md", f"{OUTPUT}/handoff.md", INSPECTOR,
    f"{BENCH}/README.md", f"{BENCH}/public_evidence.py", f"{BENCH}/tests/test_public_evidence.py",
)
SOURCE_PATHS = {
    "harness": "work/benchmarks/stage-1.2/agent_trials.py",
    "control": "outputs/stage-1.2/runs/antigravity-control.json",
    "treatment": "outputs/stage-1.2/runs/antigravity-treatment.json",
    "attempt": "outputs/stage-1.2/attempts/antigravity-control-attempt2.json",
    "original": "outputs/stage-1.12/route-matrix.json",
    "previous_ledger": "outputs/stage-1.12/source-ledger.json",
    "normalized": "outputs/stage-1.14/route-comparison.json",
}
HISTORICAL = "HISTORICAL_REPOSITORY_EVIDENCE"
STATIC = "VERSION_MATCHED_STATIC_BINARY"
PINNED_DOC = "VERSION_MATCHED_OFFICIAL_DOC"
CURRENT = "OFFICIAL_DOC_CURRENT_ONLY"
CLASSES = {
    HISTORICAL, STATIC, PINNED_DOC, CURRENT, "VERSION_MATCHED_RELEASE_METADATA",
    "OFFICIAL_DOC_OTHER_RELEASE", "INFERENCE", "UNKNOWN",
}
PARTIAL_FIELDS = {"existing_subscription_compatibility", "pinned_release_support"}
CACHED_LABEL = "existing signed-in Google Antigravity session"


def expected_history(root):
    prior = (root / PRIOR_HISTORY).read_bytes()
    manifest = (root / PRIOR_MANIFEST).read_bytes()
    require(digest(prior) == PRIOR_HISTORY_SHA and digest(manifest) == PRIOR_MANIFEST_SHA,
            "Stage 1.14 historical inventory or manifest digest differs")
    previous = parse_inventory(prior)
    additions = parse_inventory(manifest)
    require(PRIOR_MANIFEST not in additions and not previous.keys() & additions.keys()
            and all(path.startswith(("outputs/stage-1.14/", "work/benchmarks/stage-1.14/")) for path in additions),
            "Stage 1.14 publication scope differs")
    return previous | additions | {PRIOR_MANIFEST: PRIOR_MANIFEST_SHA}


def validate_history(root=ROOT):
    raw = (root / HISTORY).read_bytes()
    records = parse_inventory(raw)
    require(records == expected_history(root), "Historical inventory path or digest differs")
    require(raw == inventory_bytes(records) and digest(raw) == HISTORY_SHA, "Historical inventory bytes differ")
    for path, checksum in records.items():
        require(digest((root / path).read_bytes()) == checksum, f"Historical file changed: {path}")
    return records


def load_sources(ledger, history, root):
    sources = ledger["project_sources"]
    require(sources.keys() == SOURCE_PATHS.keys(), "Project source inventory differs")
    docs = {}
    for name, path in SOURCE_PATHS.items():
        require(sources[name] == {"path": path, "sha256": history[path], "revision": BASE},
                f"{name}: wrong source path, digest or revision")
        raw = (root / path).read_bytes()
        require(digest(raw) == history[path], f"{name}: project source bytes differ")
        docs[name] = parse_json(raw) if path.endswith(".json") else raw.decode("utf-8").splitlines()
    return docs


def identity_from_prior(earlier):
    art = earlier["artifact"]
    return {
        "version": earlier["version"], "installed_name": art["installer_executable"],
        "tag_revision": art["release_revision"], "archive_url": art["zip_url"], "archive_size": art["zip_bytes"],
        "archive_sha256": art["zip_sha256"], "member_name": art["member"], "member_size": art["member_bytes"],
        "member_sha512": art["member_sha512"],
    }


def validate_release(ledger, prior):
    identity = identity_from_prior(prior)
    require(ledger["identity"] == identity and identity["version"] == "1.5.18",
            "Pinned executable or release identity differs")
    release = ledger["release"]
    asset = release["asset"]
    require(release["tag"] == identity["version"] and release["revision"] == identity["tag_revision"]
            and release["tree_truncated"] is False and release["reviewed_commit_history"][0]["revision"] == release["revision"]
            and asset["id"] == 794515569 and asset["size"] == identity["archive_size"]
            and asset["digest"] == f"sha256:{identity['archive_sha256']}"
            and asset["browser_download_url"] == identity["archive_url"], "Official release metadata differs")
    require(release["implementation_source"] is None and release["public_pdb"] is None
            and release["reproducible_build_recipe"] is None and release["versioned_acp_credential_contract"] is None
            and release["dependency_lockfiles"] == [], "Pinned source or correspondence caveat removed")


def run_summary(run):
    return {
        "version": run["client_version"], "acp_protocol": run["acp_version"],
        "auth_category": run["auth_category"], "client_process": run["client_process"],
        "fixture_states": run["server_processes"], "fixture_operations": run["server_metrics"]["operations"],
        "fixture_start_stop": [{k: v for k, v in row.items() if k in ("event", "code", "worker_alive")}
                               for row in run["server_trace"] if row["event"] in ("start", "stop")],
        "unobserved_model_calls": run["model_calls"], "quota_delta": run["quota_delta"],
    }


def validate_archive(ledger, docs):
    for arm in ("control", "treatment"):
        expected = run_summary(docs[arm])
        require(ledger["historical_summary"][arm] == expected
                and expected["auth_category"] == CACHED_LABEL and expected["acp_protocol"] == 1,
                f"{arm}: archived cached sign-in record differs")
    require(docs["attempt"]["auth_category"] == "unavailable" and not docs["attempt"]["model_prompt_started"],
            "Earlier attempt caveat differs")
    harness = "\n".join(docs["harness"][241:371])
    require('"auth_category"] = "existing signed-in Google Antigravity session"' in harness
            and '"env": []' in harness and '"session/new"' in harness and '"--process-per-session"' not in harness,
            "Archived invocation or auth label caveat differs")
    limits = ledger["claims"]["archive_cached"]["limitation"]
    require("driver attribution" in limits and "credential-source trace" in limits,
            "Historical cached-sign-in limitation removed")


def pointer(document, value):
    require(value.startswith("/"), "Invalid JSON pointer")
    for token in value[1:].split("/"):
        name = token.replace("~1", "/").replace("~0", "~")
        if isinstance(document, list):
            require(name.isascii() and name.isdigit() and str(int(name)) == name
                    and int(name) < len(document), "Invalid JSON pointer index")
            document = document[int(name)]
        else:
            require(isinstance(document, dict) and name in document, f"Missing source pointer: {value}")
            document = document[name]
    return document


def validate_refs(ledger, docs):
    classes = {
        "archive_": HISTORICAL, "tag_": "VERSION_MATCHED_RELEASE_METADATA", "exact_": PINNED_DOC,
        "prior_": "OFFICIAL_DOC_OTHER_RELEASE", "binary_": STATIC, "imports": STATIC, "resolver_": STATIC,
        "go_": STATIC, "rolling_": CURRENT, "windows_": CURRENT, "same_": "INFERENCE", "unknown_": "UNKNOWN",
    }
    for ident, claim in ledger["claims"].items():
        expected = next((classification for prefix, classification in classes.items() if ident.startswith(prefix)), None)
        require(claim["classification"] in CLASSES and claim["classification"] == expected
                and claim["statement"] and claim["limitation"] and claim["refs"],
                f"{ident}: evidence classification or scope differs")
        for ref in claim["refs"]:
            if "pointer" in ref:
                pointer(docs[ref["artifact"]] if "artifact" in ref else ledger, ref["pointer"])
            elif "line_start" in ref:
                content = docs[ref["artifact"]]
                require(isinstance(content, list) and 1 <= ref["line_start"] <= ref["line_end"] <= len(content),
                        f"{ident}: invalid line locator")
            else:
                uri = urlsplit(ref["url"])
                require(uri.scheme == "https" and uri.hostname in {
                    "github.com", "api.github.com", "antigravity.google", "learn.microsoft.com",
                } and ref["section"], f"{ident}: external source locator differs")


def validate_binary(ledger):
    report = ledger["binary"]
    require(report["machine"] == "0x8664" and report["delay_imports"] == {
        "rva": 0, "size": 0, "file_offset": None, "libraries": [],
    }, "Unexpected PE machine or delay table")
    imported = {symbol["name"] for library in report["normal_imports"]["libraries"] for symbol in library["symbols"]
                if "name" in symbol}
    cred = report["literals"]["wincred_dpapi"]
    require(not imported & {name for name in cred if name.startswith(("Cred", "Crypt", "NCrypt"))}
            and all(cred[name] for name in ("CredReadW", "CredWriteW", "CredDeleteW", "CryptProtectData", "CryptUnprotectData"))
            and {"GetProcAddress", "LoadLibraryExW"} <= imported, "Pinned import or literal observations differ")
    require("cannot establish runtime nonuse" in ledger["claims"]["imports"]["limitation"],
            "Static absence cannot establish runtime nonuse")
    require("does not by itself" in ledger["claims"]["same_principal"]["limitation"],
            "Process and principal distinction removed")
    require(report["go_metadata"]["module_record_length"] == 0
            and report["debug"][0]["codeview"]["pdb_basename"] == "cli.pdb", "PE or Go provenance differs")
    require(all(row["candidate"] in report["rip_relative_byte_candidates"]
                for row in ledger["decoded_references"]), "Decoded reference lacks matching static candidate")


def validate_ledger(ledger, history, root=ROOT):
    require(ledger["schema_version"] == 1 and ledger["project_baseline"] == BASE
            and ledger["constitution"] == LAW and ledger["provider"] == PROVIDER and ledger["candidate"] == CANDIDATE,
            "Wrong project baseline, Constitution pin or candidate")
    docs = load_sources(ledger, history, root)
    validate_release(ledger, docs["previous_ledger"])
    validate_archive(ledger, docs)
    validate_refs(ledger, docs)
    validate_binary(ledger)
    proof = ledger["findings"]
    require(proof.keys() == set(FIELDS), "Eleven proof dimensions required")
    for field, row in proof.items():
        state = "PARTIAL" if field in PARTIAL_FIELDS else "UNKNOWN"
        require(row["state"] == state and row["detail"] and row["unresolved"] and row["evidence"]
                and set(row["evidence"]) <= ledger["claims"].keys(), f"{field}: unsupported or incomplete proof")
        require(state != "UNKNOWN" or any(ledger["claims"][claim]["classification"] == "UNKNOWN"
                                          for claim in row["evidence"]), f"{field}: uncertainty caveat removed")
    require(digest(canonical_json(ledger)) == LEDGER_SHA, "Reviewed evidence, locations or caveats differ")
    return docs


def route_matrix(ledger, docs):
    prior = docs["original"]["candidates"][4]
    normalized = docs["normalized"]["routes"][19]
    require(prior["id"] == normalized["id"] == CANDIDATE and normalized["provider"] == PROVIDER,
            "Historical candidate identity differs")
    require(prior["decision"] == normalized["decision"] == "NO-GO"
            and prior["eligible_for_future_proposal"] is normalized["eligible_for_future_proposal"] is False
            and normalized["original_route_conditions"] == prior["route_conditions"], "Historical decision differs")
    zero_boundary(docs["original"]["boundary"])
    zero_boundary(docs["normalized"]["boundary"])
    findings = {}
    for field in FIELDS:
        previous = normalized["findings"][field]["state"]
        current = ledger["findings"][field]
        require(current["state"] == previous, f"{field}: unsupported promotion or change")
        findings[field] = {**current, "previous_state": previous, "provenance": {
            "finding": f"/findings/{field}", "previous": f"/routes/19/findings/{field}",
            "previous_artifact": "normalized",
        }}
    class_counts = Counter(claim["classification"] for claim in ledger["claims"].values())
    return {
        "schema_version": 1, "project_baseline": BASE, "constitution": LAW,
        "assessment_type": "PROPOSAL_ONLY_NON_AUTHORIZING", "provider": PROVIDER,
        "identity": ledger["identity"], "boundary": BOUNDARY,
        "evidence_class_counts": {key: class_counts[key] for key in sorted(CLASSES | {"VERSION_MATCHED_SOURCE"})},
        "candidates": [{
            "id": CANDIDATE, "mechanism": prior["mechanism"],
            "route_conditions": prior["route_conditions"],
            "original": {"artifact": "original", "pointer": "/candidates/4"},
            "source_ledger": LEDGER, "findings": findings,
            "decision": "NO-GO", "eligible_for_future_proposal": False,
            "native_qualified": False, "live_preflight_authorized": False, "director_approval": None,
        }],
    }


def validate_matrix(actual, expected):
    zero_boundary(actual["boundary"])
    candidates = actual["candidates"]
    require(len(candidates) == 1 and candidates[0]["id"] == CANDIDATE, "Exactly one cached ACP candidate required")
    candidate = candidates[0]
    require(candidate["decision"] == "NO-GO" and candidate["eligible_for_future_proposal"] is False,
            "Candidate decision or eligibility promoted")
    require(candidate["findings"].keys() == set(FIELDS), "Eleven proof dimensions required")
    require(actual == expected, "Pinned proof, identity or candidate details differ")


def manifest_bytes(root=ROOT):
    return inventory_bytes({path: digest((root / path).read_bytes()) for path in ARTIFACTS})


def validate_manifest(raw, root=ROOT):
    require(raw == manifest_bytes(root), "Publication manifest is nondeterministic or incomplete")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="Reproduce route matrix and manifest")
    parser.add_argument("--archive", type=Path, help="Optionally remeasure the official ZIP")
    args = parser.parse_args()
    try:
        history = validate_history()
        ledger = parse_json((ROOT / LEDGER).read_bytes())
        docs = validate_ledger(ledger, history)
        if args.archive:
            inspect = run_path(str(ROOT / INSPECTOR))["inspect_archive"]
            require(inspect(args.archive) == ledger["binary"], "Verified binary measurements do not reproduce")
        expected = route_matrix(ledger, docs)
        canonical = canonical_json(expected)
        if args.write:
            (ROOT / MATRIX).write_bytes(canonical)
            (ROOT / MANIFEST).write_bytes(manifest_bytes())
        raw = (ROOT / MATRIX).read_bytes()
        validate_matrix(parse_json(raw), expected)
        require(raw == canonical, "Route matrix does not reproduce byte-for-byte")
        validate_manifest((ROOT / MANIFEST).read_bytes())
    except (AttributeError, IndexError, KeyError, OSError, TypeError, ValueError) as error:
        parser.exit(1, f"Stage 1.15 verification failed: {error}\n")
    print(f"Verified one cached ACP route, {len(ledger['claims'])} claims, {len(history)} historic files and zero activity.")


if __name__ == "__main__":
    main()
