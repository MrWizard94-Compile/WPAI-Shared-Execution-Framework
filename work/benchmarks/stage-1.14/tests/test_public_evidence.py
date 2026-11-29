"""Reject omitted evidence, unsupported promotion and publication drift."""

from copy import deepcopy
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import public_evidence as evidence


class EvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.history = evidence.validate_history()
        cls.ledger = evidence.parse_json((evidence.ROOT / evidence.LEDGER_PATH).read_bytes())
        cls.documents = evidence.validate_ledger(cls.ledger, cls.history)
        cls.providers = evidence.provider_matrix(cls.ledger, cls.documents)
        cls.routes = evidence.route_comparison(cls.ledger, cls.documents)

    def outputs(self, providers=None, routes=None):
        evidence.validate_outputs(
            self.providers if providers is None else providers,
            self.routes if routes is None else routes,
            self.providers, self.routes,
        )

    def mutate_route(self, provider, ident):
        routes = deepcopy(self.routes)
        row = next(r for r in routes["routes"] if (r["provider"], r["id"]) == (provider, ident))
        return routes, row

    def test_deleting_provider_rejected(self):
        providers = deepcopy(self.providers)
        del providers["providers"]["antigravity"]
        with self.assertRaisesRegex(evidence.EvidenceError, "Provider records incomplete"):
            self.outputs(providers=providers)

    def test_deleting_and_duplicating_routes_rejected(self):
        for operation in ("delete", "duplicate"):
            with self.subTest(operation=operation):
                routes = deepcopy(self.routes)
                if operation == "delete":
                    routes["routes"].pop()
                else:
                    routes["routes"].append(deepcopy(routes["routes"][0]))
                with self.assertRaisesRegex(evidence.EvidenceError, "Candidate route missing"):
                    self.outputs(routes=routes)

    def test_changing_pinned_version_rejected(self):
        providers = deepcopy(self.providers)
        providers["providers"]["grok"]["identity"]["version"] = "1.0.93"
        with self.assertRaisesRegex(evidence.EvidenceError, "Provider identity"):
            self.outputs(providers=providers)

    def test_partial_unknown_and_disproven_cannot_be_promoted(self):
        for provider, ident, field, state in (
            ("codex", "host_owned_app_server", "refresh_ownership", "PARTIAL"),
            ("antigravity", "acp_cached_cli", "refresh_persistence_destination", "UNKNOWN"),
            ("grok", "ordinary_auth_file", "ordinary_credentials_untouched", "DISPROVEN"),
        ):
            with self.subTest(provider=provider, state=state):
                routes, row = self.mutate_route(provider, ident)
                self.assertEqual(row["findings"][field]["state"], state)
                row["findings"][field]["state"] = "PROVEN"
                with self.assertRaisesRegex(evidence.EvidenceError, "Normalized route proof"):
                    self.outputs(routes=routes)

    def test_rolling_documentation_cannot_be_matched_implementation(self):
        ledger = deepcopy(self.ledger)
        claim = ledger["evidence"]["codex.app_current"]
        self.assertEqual(claim["classification"], "OFFICIAL_DOC_CURRENT_ONLY")
        claim["classification"] = "VERSION_MATCHED_SOURCE"
        with self.assertRaisesRegex(evidence.EvidenceError, "evidence classification differs"):
            evidence.validate_ledger(ledger, self.history)

    def test_grok_link_and_control_counterexamples_cannot_be_removed(self):
        for ident in ("note.grok_symbolic_link", "note.grok_control_search"):
            with self.subTest(ident=ident):
                routes = deepcopy(self.routes)
                routes["historical_counterexamples"].remove(ident)
                with self.assertRaisesRegex(evidence.EvidenceError, "Historical counterexample removed"):
                    self.outputs(routes=routes)
        documents = deepcopy(self.documents)
        documents["grok_control"]["out_of_scope_tool_events"] = []
        with self.assertRaisesRegex(evidence.EvidenceError, "Grok control search event missing"):
            evidence.validate_counterexamples(documents)
        documents = deepcopy(self.documents)
        documents["grok_runner"] = [
            row.replace("auth.symlink_to(stock)", "pass") for row in documents["grok_runner"]
        ]
        with self.assertRaisesRegex(evidence.EvidenceError, "Grok symbolic-link finding missing"):
            evidence.validate_counterexamples(documents)

    def test_codex_internal_only_protocol_cannot_be_public_handoff(self):
        routes, row = self.mutate_route("codex", "host_owned_app_server")
        support = row["findings"]["pinned_release_support"]
        self.assertEqual(support["state"], "DISPROVEN")
        self.assertEqual(support["original_field"], "pinned_public_support")
        support.update(state="PROVEN", detail="Public existing-grant handoff supported.")
        with self.assertRaisesRegex(evidence.EvidenceError, "Normalized route proof"):
            self.outputs(routes=routes)

    def test_negative_binary_observation_cannot_prove_nonuse(self):
        ledger = deepcopy(self.ledger)
        ledger["claims"]["note.antigravity_negative_scope"]["statement"] = "The build never uses WinCred or DPAPI."
        with self.assertRaisesRegex(evidence.EvidenceError, "reviewed evidence"):
            evidence.validate_ledger(ledger, self.history)
        providers = deepcopy(self.providers)
        finding = providers["providers"]["antigravity"]["findings"]["windows_credential_store_untouched"]
        self.assertEqual(finding["state"], "UNKNOWN")
        finding.update(state="PROVEN", detail="The import table proves nonuse.")
        with self.assertRaisesRegex(evidence.EvidenceError, "Provider identity, proof"):
            self.outputs(providers=providers)

    def test_proof_dimensions_required(self):
        providers = deepcopy(self.providers)
        del providers["providers"]["codex"]["findings"]["token_acquisition_source"]
        with self.assertRaisesRegex(evidence.EvidenceError, "Provider proof dimensions incomplete"):
            self.outputs(providers=providers)
        routes, row = self.mutate_route("grok", "ordinary_auth_file")
        del row["findings"]["worker_and_process_isolation"]
        with self.assertRaisesRegex(evidence.EvidenceError, "Route proof dimensions incomplete"):
            self.outputs(routes=routes)

    def test_missing_equivalence_defaults_to_unknown_with_source(self):
        routes, row = self.mutate_route("antigravity", "acp_cached_cli")
        finding = row["findings"]["ordinary_credentials_untouched"]
        self.assertEqual((finding["state"], finding["original_field"]), ("UNKNOWN", None))
        self.assertEqual(finding["source"]["pointer"], row["original_record"]["pointer"])
        finding.update(state="PROVEN", original_field="windows_credential_store_untouched")
        with self.assertRaisesRegex(evidence.EvidenceError, "Normalized route proof"):
            self.outputs(routes=routes)

    def test_eligibility_and_go_rejected(self):
        for key, value in (("eligible_for_future_proposal", True), ("decision", "GO")):
            with self.subTest(key=key):
                routes, row = self.mutate_route("codex", "host_owned_app_server")
                row[key] = value
                with self.assertRaisesRegex(evidence.EvidenceError, "decision or eligibility promoted"):
                    self.outputs(routes=routes)

    def test_all_authorization_counters_stay_zero(self):
        for counter in evidence.BOUNDARY:
            with self.subTest(counter=counter):
                routes = deepcopy(self.routes)
                routes["boundary"][counter] = 1
                with self.assertRaisesRegex(evidence.EvidenceError, "counters must all remain zero"):
                    self.outputs(routes=routes)
                providers = deepcopy(self.providers)
                providers["providers"]["codex"]["boundary"] = dict(evidence.BOUNDARY)
                providers["providers"]["codex"]["boundary"][counter] = False
                with self.assertRaisesRegex(evidence.EvidenceError, "counters must all remain zero"):
                    self.outputs(providers=providers)

    def test_historical_inventory_cannot_remove_or_change_rows(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for path in (evidence.PRIOR_HISTORY, evidence.PRIOR_MANIFEST, evidence.HISTORY_PATH):
                (root / path).parent.mkdir(parents=True, exist_ok=True)
                (root / path).write_bytes((evidence.ROOT / path).read_bytes())
            bad = dict(self.history)
            target = next(iter(bad))
            del bad[target]
            (root / evidence.HISTORY_PATH).write_bytes(evidence.inventory_bytes(bad))
            with self.assertRaisesRegex(evidence.EvidenceError, "inventory is incomplete or changed"):
                evidence.validate_history(root)
            bad[target] = "0" * 64
            (root / evidence.HISTORY_PATH).write_bytes(evidence.inventory_bytes(bad))
            with self.assertRaisesRegex(evidence.EvidenceError, "inventory is incomplete or changed"):
                evidence.validate_history(root)
            (root / evidence.HISTORY_PATH).write_bytes(evidence.inventory_bytes(self.history))
            (root / target).parent.mkdir(parents=True, exist_ok=True)
            (root / target).write_bytes(b"changed protected content")
            with self.assertRaisesRegex(evidence.EvidenceError, "Historical file changed"):
                evidence.validate_history(root)

    def test_traversal_duplicates_and_malformed_hashes_rejected(self):
        for raw, reason in (
            (b"a" * 64 + b"  outputs/../outside\n", "unsafe historical path"),
            (b"a" * 64 + b"  outputs\\outside\n", "unsafe historical path"),
            (b"not-a-hash  outputs/a\n", "Malformed historical hash"),
            ((b"a" * 64 + b"  outputs/a\n") * 2, "Duplicate historical path"),
        ):
            with self.subTest(reason=reason):
                with self.assertRaisesRegex(evidence.EvidenceError, reason):
                    evidence.parse_inventory(raw)

    def test_source_locator_digest_and_revisions_rejected(self):
        for key in ("path", "sha256", "revision"):
            with self.subTest(key=key):
                ledger = deepcopy(self.ledger)
                ledger["artifacts"]["grok_routes"][key] = "altered"
                with self.assertRaisesRegex(evidence.EvidenceError, "wrong source artifact locator"):
                    evidence.validate_ledger(ledger, self.history)
        ledger = deepcopy(self.ledger)
        ledger["evidence"]["codex.app_protocol"]["pointer"] = "/claims/0"
        with self.assertRaisesRegex(evidence.EvidenceError, "Source locator"):
            evidence.validate_ledger(ledger, self.history)

    def test_nondeterministic_or_incomplete_manifest_rejected(self):
        raw = evidence.stage_manifest()
        lines = raw.splitlines(keepends=True)
        for changed in (b"".join(lines[1:]), b"".join(reversed(lines))):
            with self.assertRaisesRegex(evidence.EvidenceError, "incomplete or nondeterministic"):
                evidence.validate_manifest(changed)

    def test_generated_publication_reproduces(self):
        root = evidence.ROOT
        for path, matrix in ((evidence.PROVIDER_PATH, self.providers), (evidence.ROUTE_PATH, self.routes)):
            self.assertEqual((root / path).read_bytes(), evidence.canonical_json(matrix))
        evidence.validate_manifest((root / evidence.MANIFEST_PATH).read_bytes())


if __name__ == "__main__":
    unittest.main()
