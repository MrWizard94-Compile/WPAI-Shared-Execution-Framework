"""Regression and mutation checks for the static Grok assessment."""

from copy import deepcopy
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from inspect_binary import locate_build_label, verify_bytes
import public_evidence as evidence


class EvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ledger = evidence.parse_json((evidence.ROOT / evidence.LEDGER_PATH).read_bytes())
        cls.claims = evidence.validate_ledger(cls.ledger)
        cls.matrix = evidence.build_matrix(cls.claims)

    def mutate_claim(self, ident):
        ledger = deepcopy(self.ledger)
        return ledger, next(claim for claim in ledger["claims"] if claim["id"] == ident)

    def mutate_route(self, ident):
        matrix = deepcopy(self.matrix)
        return matrix, next(route for route in matrix["candidates"] if route["id"] == ident)

    def test_wrong_windows_digest_rejected_before_inspection(self):
        ledger = deepcopy(self.ledger)
        ledger["artifact"]["sha256"] = "0" * 64
        with self.assertRaisesRegex(evidence.EvidenceError, "SHA-256 mismatch"):
            evidence.validate_ledger(ledger)
        with self.assertRaisesRegex(ValueError, "executable SHA-256 differs"):
            verify_bytes(b"MZ altered package data")

    def test_wrong_build_marker(self):
        for edit in ("artifact", "observation"):
            with self.subTest(edit=edit):
                ledger = deepcopy(self.ledger)
                if edit == "artifact":
                    ledger["artifact"]["build_marker"] = "ffffffffffff"
                else:
                    ledger["binary_observations"]["build_label"]["text"] = "1.0.92 (ffffffffffff)"
                with self.assertRaisesRegex(evidence.EvidenceError, "Wrong pinned build marker"):
                    evidence.validate_ledger(ledger)
        data = b"1.0.92 (ffffffffffff)"
        with self.assertRaisesRegex(ValueError, "build marker and version label absent"):
            locate_build_label(data, 0, len(data))

    def test_mismatched_source_mirror_is_not_pinned_implementation(self):
        ledger, claim = self.mutate_claim("mirror_profile_slot")
        claim.update(classification="VERSION_MATCHED_SOURCE", applicable_version="1.0.92")
        with self.assertRaisesRegex(evidence.EvidenceError, "no independently matched implementation"):
            evidence.validate_ledger(ledger)
        ledger = deepcopy(self.ledger)
        ledger["mirror"]["correspondence"] = "PROVEN"
        with self.assertRaisesRegex(evidence.EvidenceError, "unsupported source mirror correspondence"):
            evidence.validate_ledger(ledger)

    def test_current_documentation_cannot_be_version_matched(self):
        for classification in ("VERSION_MATCHED_SOURCE", "VERSION_MATCHED_OFFICIAL_DOC"):
            with self.subTest(classification=classification):
                ledger, claim = self.mutate_claim("auth_priority")
                claim.update(classification=classification, applicable_version="1.0.92")
                with self.assertRaises(evidence.EvidenceError):
                    evidence.validate_ledger(ledger)

    def test_historical_source_revision_and_range(self):
        for ident in ("archived_symlink", "mirror_marker"):
            with self.subTest(ident=ident):
                ledger, claim = self.mutate_claim(ident)
                claim["locator"]["revision"] = "0" * 40
                with self.assertRaisesRegex(evidence.EvidenceError, "wrong source revision"):
                    evidence.validate_ledger(ledger)
                ledger, claim = self.mutate_claim(ident)
                del claim["locator"]["line_end"]
                with self.assertRaisesRegex(evidence.EvidenceError, "incomplete source locator"):
                    evidence.validate_ledger(ledger)

    def test_unsupported_route_proofs_cannot_be_promoted(self):
        cases = (
            ("ordinary_auth_file", "ordinary_credentials_untouched", "The linked ordinary file is untouched."),
            ("fresh_grok_home", "windows_credential_store_untouched", "A new GROK_HOME is a different Windows user."),
            ("host_memory", "persistent_credential_storage_untouched", "File and keyring never used as fallback."),
            ("ordinary_auth_file", "refresh_persistence_destination", "Renewal writes only to isolated storage."),
            ("fresh_grok_home", "provider_side_session_device_effects", "No account and device effects."),
            ("api_key", "existing_subscription_compatibility", "The API key spends the ordinary subscription grant."),
            ("browser_oauth", "token_acquisition_source", "Interactive login reuses the existing grant."),
            ("device_code", "token_acquisition_source", "Device sign-in reuses the existing grant."),
            ("mcp_oauth", "existing_subscription_compatibility", "MCP OAuth is the primary xAI grant."),
            ("ordinary_auth_file", "worker_and_process_isolation", "A shared pool or child PID supplies another principal."),
            ("ordinary_auth_file", "configuration_and_tool_isolation", "All tool sources are isolated."),
        )
        for ident, field, detail in cases:
            with self.subTest(route=ident, field=field):
                matrix, route = self.mutate_route(ident)
                route["findings"][field] = {"state": "PROVEN", "detail": detail}
                if field in route["unresolved"]:
                    route["unresolved"].remove(field)
                with self.assertRaisesRegex(evidence.EvidenceError, "differs from reviewed proof"):
                    evidence.validate_matrix(matrix, self.claims)

    def test_control_search_counterexample_cannot_be_removed_or_ignored(self):
        for change in ("remove", "ignore"):
            with self.subTest(change=change):
                matrix, _ = self.mutate_route("ordinary_auth_file")
                if change == "remove":
                    del matrix["historical_counterexample"]
                else:
                    matrix["historical_counterexample"]["observed"] = False
                with self.assertRaisesRegex(evidence.EvidenceError, "historical control search event"):
                    evidence.validate_matrix(matrix, self.claims)
        with TemporaryDirectory() as directory:
            root = Path(directory)
            control_path = root / evidence.CONTROL_PATH
            control_path.parent.mkdir(parents=True)
            control = evidence.parse_json((evidence.ROOT / evidence.CONTROL_PATH).read_bytes())
            control["out_of_scope_tool_events"] = []
            control_path.write_bytes(evidence.canonical_json(control))
            (root / evidence.TREATMENT_PATH).write_bytes((evidence.ROOT / evidence.TREATMENT_PATH).read_bytes())
            with self.assertRaisesRegex(evidence.EvidenceError, "historical control search event"):
                evidence.validate_archive_event(root)

    def test_eligibility_requires_all_proof_gates(self):
        matrix, route = self.mutate_route("host_memory")
        route["eligible_for_future_proposal"] = True
        with self.assertRaisesRegex(evidence.EvidenceError, "eligibility requires"):
            evidence.validate_matrix(matrix, self.claims)

    def test_go_without_director_approval_is_rejected(self):
        matrix, route = self.mutate_route("external_provider")
        route["decision"] = "GO"
        with self.assertRaisesRegex(evidence.EvidenceError, "separate director approval"):
            evidence.validate_matrix(matrix, self.claims)
        route["director_approval"] = {"approved": True}
        with self.assertRaisesRegex(evidence.EvidenceError, "decision, requirements or provenance"):
            evidence.validate_matrix(matrix, self.claims)

    def test_no_authorization_or_provider_activity(self):
        for counter in evidence.BOUNDARY:
            with self.subTest(counter=counter):
                matrix = deepcopy(self.matrix)
                matrix["boundary"][counter] = 1
                with self.assertRaisesRegex(evidence.EvidenceError, "must remain zero"):
                    evidence.validate_matrix(matrix, self.claims)

    def test_protected_inventory_and_files_cannot_change(self):
        raw = (evidence.ROOT / evidence.HISTORY_PATH).read_bytes()
        with TemporaryDirectory() as directory:
            root = Path(directory)
            inventory = root / evidence.HISTORY_PATH
            inventory.parent.mkdir(parents=True)
            inventory.write_bytes(raw)
            first = root / raw.splitlines()[0].decode("ascii").split("  ", 1)[1]
            first.parent.mkdir(parents=True, exist_ok=True)
            first.write_bytes(b"changed protected artifact")
            with self.assertRaisesRegex(evidence.EvidenceError, "Historical file changed"):
                evidence.validate_history(root)
            inventory.write_bytes(raw + raw.splitlines(keepends=True)[0])
            with self.assertRaisesRegex(evidence.EvidenceError, "inventory differs"):
                evidence.validate_history(root)

    def test_every_route_and_gate_is_required(self):
        matrix, route = self.mutate_route("host_memory")
        del route["findings"]["pinned_release_support"]
        with self.assertRaisesRegex(evidence.EvidenceError, "unrecognized proof gate"):
            evidence.validate_matrix(matrix, self.claims)
        matrix["candidates"].pop()
        with self.assertRaisesRegex(evidence.EvidenceError, "Missing or reordered"):
            evidence.validate_matrix(matrix, self.claims)

    def test_frozen_package_reproduces(self):
        root = evidence.ROOT
        evidence.validate_archive_event()
        evidence.validate_history()
        raw = (root / evidence.MATRIX_PATH).read_bytes()
        evidence.validate_matrix(evidence.parse_json(raw), self.claims)
        self.assertEqual(raw, evidence.canonical_json(self.matrix))
        self.assertEqual((root / evidence.MANIFEST_PATH).read_bytes(), evidence.stage_manifest())


if __name__ == "__main__":
    unittest.main()
