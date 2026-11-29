"""Reconcile committed provider evidence without invoking a provider."""

import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import re


ROOT = Path(__file__).resolve().parents[3]
OUTPUT = "outputs/stage-1.14"
BENCH = "work/benchmarks/stage-1.14"
BASE = "583ecb5363d8a019497dc96a41f745cbba6d029d"
LAW = "0adf5ecee5f7f96ce3749944dc097a003731a6e9"
HISTORY_SHA = "9023238e69042fc8c923b3ac733ecdbd8410ce4a6d7c10d45024bb5eca654c47"
PRIOR_HISTORY = "outputs/stage-1.13/historical.sha256"
PRIOR_HISTORY_SHA = "7e2c4d3f2a4dc33ddfb423d06b4cb9e9869ab5e0f2d6e1bb4b965f41f2730c69"
PRIOR_MANIFEST = "outputs/stage-1.13/manifest.sha256"
PRIOR_MANIFEST_SHA = "5a0dfe145f1c78a3cf9a8506ee82b2b3a127c1dc48454ba811fa019af9a3d0a3"
LEDGER_SHA = "cac3d74dcd199a625ddee75274829da9ed9d8476f805fcee6a94e274db67740f"
CONTROL_EVENT = "unqualified_or_unapproved_search_tool"
INTERNAL_ONLY = "[UNSTABLE] FOR OPENAI INTERNAL USE ONLY - DO NOT USE."
HISTORICAL = "HISTORICAL_REPOSITORY_EVIDENCE"
PROVIDERS = {
    "codex": ("0.166.0", "codex.exe", "PARTIAL_ISOLATION"),
    "antigravity": ("1.5.18", "agy.exe", "UNKNOWN"),
    "grok": ("1.0.92", "grok.exe", "PARTIAL_ISOLATION"),
}
FIELDS = (
    "existing_subscription_compatibility",
    "token_acquisition_source",
    "ordinary_credentials_untouched",
    "persistent_credential_storage_untouched",
    "windows_credential_store_untouched",
    "refresh_ownership",
    "refresh_persistence_destination",
    "provider_side_session_device_effects",
    "configuration_and_tool_isolation",
    "worker_and_process_isolation",
    "pinned_release_support",
)
STATES = {"PROVEN", "PARTIAL", "UNKNOWN", "DISPROVEN"}
CLASSES = {
    "VERSION_MATCHED_SOURCE", "VERSION_MATCHED_STATIC_BINARY", "VERSION_MATCHED_OFFICIAL_DOC",
    "VERSION_MATCHED_RELEASE_METADATA", "OFFICIAL_DOC_OTHER_RELEASE",
    "OFFICIAL_DOC_CURRENT_ONLY", HISTORICAL, "INFERENCE", "UNKNOWN",
}
BOUNDARY = {
    "authorized_now": 0,
    "provider_processes_started": 0,
    "live_provider_sessions": 0,
    "provider_api_calls": 0,
    "account_or_config_changes": 0,
}
SOURCE_PATHS = {
    "stage17": "outputs/stage-1.7/isolation-matrix.json",
    "future": "outputs/stage-1.7/future-preflight-decisions.md",
    "grok_runner": "work/benchmarks/stage-1.2/agent_trials.py",
    "grok_control": "outputs/stage-1.2/runs/grok-control.json",
    "codex_ledger": "outputs/stage-1.11/source-ledger.json",
    "codex_routes": "outputs/stage-1.11/route-matrix.json",
    "antigravity_ledger": "outputs/stage-1.12/source-ledger.json",
    "antigravity_routes": "outputs/stage-1.12/route-matrix.json",
    "grok_ledger": "outputs/stage-1.13/source-ledger.json",
    "grok_routes": "outputs/stage-1.13/route-matrix.json",
}
# These references locate historical facts outside the three newer source ledgers.
EXTRA_RECORDS = {
    "record.future": {"artifact": "future", "line_start": 3, "line_end": 3},
    "record.grok_runner": {"artifact": "grok_runner", "line_start": 374, "line_end": 390},
    "record.grok_control": {"artifact": "grok_control", "pointer": "/out_of_scope_tool_events/0"},
}
LEDGER_PATH = f"{OUTPUT}/source-ledger.json"
PROVIDER_PATH = f"{OUTPUT}/provider-matrix.json"
ROUTE_PATH = f"{OUTPUT}/route-comparison.json"
HISTORY_PATH = f"{OUTPUT}/historical.sha256"
MANIFEST_PATH = f"{OUTPUT}/manifest.sha256"
ARTIFACTS = sorted((
    LEDGER_PATH, PROVIDER_PATH, ROUTE_PATH, HISTORY_PATH,
    f"{OUTPUT}/architecture.md", f"{OUTPUT}/handoff.md", f"{BENCH}/README.md",
    f"{BENCH}/public_evidence.py", f"{BENCH}/tests/test_public_evidence.py",
))
HEX64 = re.compile(r"[0-9a-f]{64}")
PATH_SEGMENT = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")


class EvidenceError(ValueError):
    """A frozen evidence or decision invariant failed."""


def require(condition, message):
    if not condition:
        raise EvidenceError(message)


def digest(raw):
    return sha256(raw).hexdigest()


def canonical_json(data):
    return (json.dumps(data, ensure_ascii=True, indent=2) + "\n").encode("ascii")


def parse_json(raw):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, f"Duplicate JSON key: {key}")
            result[key] = value
        return result
    return json.loads(raw, object_pairs_hook=unique)


def parse_inventory(raw):
    records = {}
    for line in raw.decode("ascii").splitlines():
        checksum, separator, path = line.partition("  ")
        require(separator and HEX64.fullmatch(checksum), "Malformed historical hash")
        parsed = PurePosixPath(path)
        require(str(parsed) == path and not parsed.is_absolute()
                and all(PATH_SEGMENT.fullmatch(part) and not part.endswith(".") for part in parsed.parts),
                f"Malformed or unsafe historical path: {path}")
        require(path not in records, f"Duplicate historical path: {path}")
        records[path] = checksum
    return records


def inventory_bytes(records):
    return "".join(f"{checksum}  {path}\n" for path, checksum in sorted(records.items())).encode("ascii")


def expected_history(root):
    prior = (root / PRIOR_HISTORY).read_bytes()
    published = (root / PRIOR_MANIFEST).read_bytes()
    require(digest(prior) == PRIOR_HISTORY_SHA and digest(published) == PRIOR_MANIFEST_SHA,
            "Frozen Stage 1.13 inventory or manifest differs")
    old = parse_inventory(prior)
    additions = parse_inventory(published)
    require(PRIOR_MANIFEST not in additions
            and all(path.startswith(("outputs/stage-1.13/", "work/benchmarks/stage-1.13/")) for path in additions),
            "Unexpected Stage 1.13 publication path")
    additions[PRIOR_MANIFEST] = PRIOR_MANIFEST_SHA
    require(not old.keys() & additions.keys(), "Prior and publication inventories overlap")
    return old | additions


def validate_history(root=ROOT):
    raw = (root / HISTORY_PATH).read_bytes()
    records = parse_inventory(raw)
    expected = expected_history(root)
    require(records == expected, "Historical inventory is incomplete or changed")
    require(raw == inventory_bytes(records) and digest(raw) == HISTORY_SHA,
            "Historical inventory differs from the frozen canonical bytes")
    for path, checksum in records.items():
        require(digest((root / path).read_bytes()) == checksum, f"Historical file changed: {path}")
    return records


def reference(artifact, pointer):
    return {"artifact": artifact, "pointer": pointer}


def zero_boundary(boundary):
    require(boundary.keys() == BOUNDARY.keys()
            and all(type(value) is int and value == 0 for value in boundary.values()),
            "Authorization and activity counters must all remain zero")


def envelope():
    return {"schema_version": 1, "project_baseline": BASE, "constitution": LAW,
            "assessment_type": "PROPOSAL_ONLY_NON_AUTHORIZING", "boundary": BOUNDARY}


def load_sources(ledger, history, root):
    require(ledger["artifacts"].keys() == SOURCE_PATHS.keys(), "Source artifact set differs")
    documents = {}
    for key, path in SOURCE_PATHS.items():
        row = ledger["artifacts"][key]
        require(row == {"revision": BASE, "path": path, "sha256": history[path]},
                f"{key}: wrong source artifact locator or SHA-256")
        raw = (root / path).read_bytes()
        require(digest(raw) == row["sha256"], f"{key}: source artifact bytes differ")
        documents[key] = parse_json(raw) if path.endswith(".json") else raw.decode("utf-8").splitlines()
    return documents


def historical_ref(ref):
    return {**ref, "classification": HISTORICAL}


def expected_source_references(documents):
    evidence = {}
    route_records = {}
    for provider in PROVIDERS:
        ledger_key = f"{provider}_ledger"
        route_key = f"{provider}_routes"
        for index, claim in enumerate(documents[ledger_key]["claims"]):
            key = f"{provider}.{claim['id']}"
            require(key not in evidence and claim["classification"] in CLASSES,
                    f"{key}: duplicate source claim or unknown class")
            evidence[key] = {**reference(ledger_key, f"/claims/{index}"),
                             "classification": claim["classification"]}
        for name, field in (("identity", "version"), ("historical_disposition", "classification")):
            evidence[f"record.{provider}.{name}"] = historical_ref(
                reference("stage17", f"/routes/{provider}/{field}")
            )
        records = {}
        for index, row in enumerate(documents[route_key]["candidates"]):
            ident = row["id"]
            require(ident not in records, f"{provider}: duplicate original route ID")
            records[ident] = historical_ref(reference(route_key, f"/candidates/{index}"))
        route_records[provider] = records
    for ident, ref in EXTRA_RECORDS.items():
        if "line_start" in ref:
            require(1 <= ref["line_start"] <= ref["line_end"] <= len(documents[ref["artifact"]]),
                    f"{ident}: invalid historical line range")
        evidence[ident] = historical_ref(ref)
    return evidence, route_records


def validate_counterexamples(documents):
    grok = documents["grok_control"]
    require(grok["arm"] == "control" and grok["out_of_scope_tool_events"] == [CONTROL_EVENT]
            and documents["grok_routes"]["historical_counterexample"] == {
                "path": SOURCE_PATHS["grok_control"], "event": CONTROL_EVENT, "arm": "control", "observed": True,
            }, "Historical Grok control search event missing")
    runner = "\n".join(documents["grok_runner"][373:390])
    require("auth.symlink_to(stock)" in runner and ".grok/auth.json" in runner and
            'auth = home / "auth.json"' in runner,
            "Historical Grok symbolic-link finding missing")
    codex = {c["id"]: c for c in documents["codex_ledger"]["claims"]}
    require(codex["app_protocol"]["classification"] == "VERSION_MATCHED_SOURCE"
            and INTERNAL_ONLY in codex["app_protocol"]["statement"]
            and codex["app_current"]["classification"] == "OFFICIAL_DOC_CURRENT_ONLY",
            "Pinned Codex internal-only boundary or rolling distinction missing")
    antigravity = documents["antigravity_ledger"]
    descriptions = {c["id"]: c for c in antigravity["claims"]}
    observed = antigravity["binary_observations"]
    require(descriptions["binary_wincred"]["classification"] == "VERSION_MATCHED_STATIC_BINARY"
            and observed["named_normal_credential_imports"] == []
            and any(row["literal"] == "CredReadW" and row["count_in_rdata"] > 0
                    for row in observed["markers"]["binary_wincred"]),
            "Antigravity static import and literal evidence differ")


def validate_ledger(ledger, history, root=ROOT):
    require(ledger["schema_version"] == 1 and ledger["project_baseline"] == BASE
            and ledger["constitution"] == LAW, "Wrong project baseline or Constitution revision")
    documents = load_sources(ledger, history, root)
    evidence, route_records = expected_source_references(documents)
    require(ledger["evidence"] == evidence, "Source locator or evidence classification differs")
    require(ledger["route_records"] == route_records, "Original route source locators differ")
    require(ledger["dimension_order"] == list(FIELDS), "Normalized proof dimensions differ")
    require(ledger["findings"].keys() == ledger["blockers"].keys() == PROVIDERS.keys(),
            "Provider findings or blockers incomplete")
    claims = ledger["claims"]
    for ident, finding in claims.items():
        require(finding["classification"] in {"INFERENCE", "UNKNOWN", HISTORICAL}
                and finding["statement"] and finding["evidence"]
                and set(finding["evidence"]) <= evidence.keys(), f"{ident}: ungrounded synthesis finding")
    for provider, findings in ledger["findings"].items():
        require(findings.keys() == set(FIELDS) and set(findings.values()) <= claims.keys()
                and ledger["blockers"][provider] and set(ledger["blockers"][provider]) <= claims.keys(),
                f"{provider}: incomplete normalized findings")
        require(all(claims[claim]["state"] in STATES for claim in findings.values()),
                f"{provider}: invalid proof status")
    validate_counterexamples(documents)
    # A locator alone cannot authorize a changed interpretation. Freeze the reviewed
    # explanations after verifying the independent links and critical raw records.
    require(digest(canonical_json(ledger)) == LEDGER_SHA, "Synthesis differs from reviewed evidence")
    return documents


def old_route(provider, documents):
    old = documents["stage17"]["routes"][provider]
    require(documents["stage17"]["constitution"] == LAW, "Prior Constitution pin differs")
    historical_boundary = documents["stage17"]["authorization"]
    zero_boundary({key: historical_boundary[key] for key in BOUNDARY})
    require(old["decision"] == "NO-GO" and old["authorized_sessions"] == 0
            and old["native_qualified"] is False and old["future_preflight_eligible"] is False,
            f"{provider}: historical disposition differs")
    return old


def provider_identity(provider, documents):
    version, executable, _ = PROVIDERS[provider]
    old = old_route(provider, documents)["version"]
    ledger = documents[f"{provider}_ledger"]
    matrix = documents[f"{provider}_routes"]
    require(old["historical"] == old["installed_record"] == version and old["executable"] == executable,
            f"{provider}: pinned provider version or executable differs")
    if provider == "codex":
        require(matrix["codex_release"] == ledger["release"] == version
                and ledger["source_commit"] == matrix["pinned_source_commit"] == old["matched_source"],
                "Codex pinned source identity differs")
        details = {"source_commit": ledger["source_commit"], "source_tag": ledger["release_tag"],
                   "reference": reference("codex_ledger", "/source_commit")}
    else:
        artifact = ledger["artifact"]
        require(matrix["release"] == ledger["version"] == version, f"{provider}: release identity differs")
        details = {"reference": reference(f"{provider}_ledger", "/artifact")}
        if provider == "antigravity":
            require(artifact["installer_executable"] == executable
                    and artifact["member_sha512"] == old["digest"], "Antigravity member identity differs")
            details.update(member=artifact["member"], member_sha512=artifact["member_sha512"],
                           release_revision=artifact["release_revision"], zip_sha256=artifact["zip_sha256"],
                           exact_implementation_source=None)
        else:
            require(artifact["installed_name"] == executable and artifact["sha256"] == old["digest"]
                    and artifact["build_marker"] == old["build_marker"], "Grok build identity differs")
            details.update(build_marker=artifact["build_marker"], file_bytes=artifact["file_bytes"],
                           exact_implementation_source=None, unmatched_mirror=ledger["mirror"]["source_rev"])
    return {"version": version, "windows_executable": executable,
            "historical_record": old, "historical_identity": f"record.{provider}.identity", "later_evidence": details}


def provider_disposition(provider, documents):
    old = old_route(provider, documents)
    current = documents[f"{provider}_routes"]
    historical = old["classification"]
    zero_boundary(current["boundary"])
    if provider == "codex":
        decision = current["provider_routes"]["codex"]
        classification = current["codex_isolation"]
    else:
        decision = current["provider_decision"]
        classification = current["historical_stage_1_7_classification"]
    require(historical == classification == PROVIDERS[provider][2] and decision == old["decision"],
            f"{provider}: provider decision or classification changed")
    return historical, decision


def provider_matrix(ledger, documents):
    rows = {}
    for provider in PROVIDERS:
        classification, decision = provider_disposition(provider, documents)
        counts = Counter(row["classification"] for row in documents[f"{provider}_ledger"]["claims"])
        rows[provider] = {
            "identity": provider_identity(provider, documents),
            "historical_classification": classification,
            "historical_source": f"record.{provider}.historical_disposition",
            "assessment_decision": decision,
            "proposal_eligible": False,
            "findings": {
                field: {"state": ledger["claims"][ident]["state"], "detail": ledger["claims"][ident]["statement"],
                        "synthesis_claim": ident, "source_claims": ledger["claims"][ident]["evidence"]}
                for field, ident in ledger["findings"][provider].items()
            },
            "blockers": [{"claim": ident, "detail": ledger["claims"][ident]["statement"]}
                         for ident in ledger["blockers"][provider]],
            "evidence_class_counts": dict(sorted(counts.items())),
            "boundary": BOUNDARY,
        }
    return {**envelope(), "providers": rows}


def normalized_route(provider, row, source):
    original = row["findings"]
    findings = {}
    mapped = set()
    for field in FIELDS:
        native = "pinned_public_support" if provider == "codex" and field == "pinned_release_support" else field
        if native in original:
            finding = original[native]
            require(finding["state"] in STATES, f"{provider}/{row['id']}: invalid source state")
            findings[field] = {**finding, "original_field": native,
                               "source": reference(source["artifact"], f"{source['pointer']}/findings/{native}")}
            mapped.add(native)
        else:
            require(
                (provider == "codex" and field in {
                    "windows_credential_store_untouched", "worker_and_process_isolation", "pinned_release_support"
                }) or (provider == "antigravity" and field == "ordinary_credentials_untouched"),
                f"{provider}/{row['id']}: unexpected missing source field {field}"
            )
            findings[field] = {
                "state": "UNKNOWN",
                "detail": "The accepted candidate has no dedicated finding that establishes this dimension.",
                "original_field": None,
                "source": reference(source["artifact"], source["pointer"]),
            }
    require(mapped == original.keys(), f"{provider}/{row['id']}: an original proof field was not mapped")
    decision = row["final_decision"] if provider == "codex" else row["decision"]
    require(decision == "NO-GO" and row["eligible_for_future_proposal"] is False
            and row["director_approval"] is None, f"{provider}/{row['id']}: unsupported promotion")
    return {
        "provider": provider,
        "id": row["id"],
        "mechanism": row["candidate_mechanism"] if provider == "codex" else row["mechanism"],
        "original_record": source,
        "original_route_conditions": row.get("route_conditions"),
        "original_version_match_strength": row.get("version_match_strength"),
        "original_claims": [f"{provider}.{ident}" for ident in row["evidence_provenance"]],
        "findings": findings,
        "unresolved_by_state": {
            state: [field for field, value in findings.items() if value["state"] == state]
            for state in ("DISPROVEN", "PARTIAL", "UNKNOWN")
        },
        "eligible_for_future_proposal": False,
        "decision": decision,
    }


def route_comparison(ledger, documents):
    rows = []
    for provider in PROVIDERS:
        provider_disposition(provider, documents)
        for row in documents[f"{provider}_routes"]["candidates"]:
            result = normalized_route(provider, row, ledger["route_records"][provider][row["id"]])
            require(set(result["original_claims"]) <= ledger["evidence"].keys(),
                    f"{provider}/{row['id']}: unlinked source claim")
            rows.append(result)
    return {
        **envelope(),
        "historical_counterexamples": ["note.grok_symbolic_link", "note.grok_control_search",
                                         "note.grok_lifecycle_boundary", "note.codex_internal_only"],
        "routes": rows,
    }


def validate_outputs(providers, routes, expected_providers, expected_routes):
    for doc in (providers, routes):
        zero_boundary(doc["boundary"])
    require(list(providers["providers"]) == list(PROVIDERS), "Provider records incomplete or reordered")
    for info in providers["providers"].values():
        zero_boundary(info["boundary"])
        require(info["findings"].keys() == set(FIELDS), "Provider proof dimensions incomplete")
    expected_ids = [(row["provider"], row["id"]) for row in expected_routes["routes"]]
    require([(row["provider"], row["id"]) for row in routes["routes"]] == expected_ids,
            "Candidate route missing, duplicated or reordered")
    require(routes.get("historical_counterexamples") == expected_routes["historical_counterexamples"],
            "Historical counterexample removed or changed")
    for row in routes["routes"]:
        require(row["findings"].keys() == set(FIELDS), "Route proof dimensions incomplete")
        require(row["decision"] == "NO-GO" and row["eligible_for_future_proposal"] is False,
                "Route decision or eligibility promoted")
    require(providers == expected_providers, "Provider identity, proof, blockers or provenance differ")
    require(routes == expected_routes, "Normalized route proof, source or conditions differ")


def stage_manifest(root=ROOT):
    return inventory_bytes({path: digest((root / path).read_bytes()) for path in ARTIFACTS})


def validate_manifest(raw, root=ROOT):
    require(raw == stage_manifest(root), "Publication manifest is incomplete or nondeterministic")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="Regenerate the two decisions and manifest offline")
    args = parser.parse_args()
    try:
        history = validate_history()
        ledger = parse_json((ROOT / LEDGER_PATH).read_bytes())
        documents = validate_ledger(ledger, history)
        providers = provider_matrix(ledger, documents)
        routes = route_comparison(ledger, documents)
        expected = {PROVIDER_PATH: canonical_json(providers), ROUTE_PATH: canonical_json(routes)}
        if args.write:
            for path, raw in expected.items():
                (ROOT / path).write_bytes(raw)
            (ROOT / MANIFEST_PATH).write_bytes(stage_manifest())
        observed = {path: (ROOT / path).read_bytes() for path in expected}
        validate_outputs(parse_json(observed[PROVIDER_PATH]), parse_json(observed[ROUTE_PATH]), providers, routes)
        require(observed == expected, "Decision JSON does not reproduce byte-for-byte")
        validate_manifest((ROOT / MANIFEST_PATH).read_bytes())
    except (AttributeError, KeyError, OSError, TypeError, ValueError) as error:
        parser.exit(1, f"Stage 1.14 verification failed: {error}\n")
    print(f"Verified {len(PROVIDERS)} provider records, {len(routes['routes'])} exact routes, "
          f"{len(history)} historical files and zero authorization/activity.")


if __name__ == "__main__":
    main()
