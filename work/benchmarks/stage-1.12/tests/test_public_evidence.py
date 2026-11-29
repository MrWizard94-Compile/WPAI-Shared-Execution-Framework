"""Reject unsafe conclusions and unverifiable inputs to the static assessment."""

from copy import deepcopy
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from inspect_package import inspect_archive, verify_member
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

    def test_current_text_cannot_become_pinned_source_or_docs(self):
        for kind in ("VERSION_MATCHED_SOURCE", "VERSION_MATCHED_OFFICIAL_DOC"):
            with self.subTest(kind=kind):
                ledger, claim = self.mutate_claim("silent_keyring")
                claim.update(classification=kind, applicable_version="1.5.18")
                with self.assertRaisesRegex(evidence.EvidenceError, "current documentation"):
                    evidence.validate_ledger(ledger)
                del claim["locator"]["accessed_on"]
                with self.assertRaises(evidence.EvidenceError):
                    evidence.validate_ledger(ledger)

    def test_wrong_windows_binary_hash(self):
        ledger = deepcopy(self.ledger)
        ledger["artifact"]["member_sha512"] = "0" * 128
        with self.assertRaisesRegex(evidence.EvidenceError, "SHA-512 mismatch"):
            evidence.validate_ledger(ledger)
        with self.assertRaisesRegex(ValueError, "executable SHA-512 differs"):
            verify_member(b"altered Windows package member")

    def test_wrong_windows_archive_rejected_before_zip_parsing(self):
        with TemporaryDirectory() as directory:
            package = Path(directory) / "unverified.zip"
            package.write_bytes(b"not a verified ZIP")
            with self.assertRaisesRegex(ValueError, "ZIP size or SHA-256 differs"):
                inspect_archive(package)

    def test_wrong_source_revision(self):
        for ident in ("pinned_release_notes", "historic_spawn"):
            with self.subTest(ident=ident):
                ledger, claim = self.mutate_claim(ident)
                claim["locator"]["revision"] = "0" * 40
                with self.assertRaisesRegex(evidence.EvidenceError, "wrong source revision"):
                    evidence.validate_ledger(ledger)

    def test_incomplete_source_locator(self):
        ledger, claim = self.mutate_claim("historic_selectors")
        del claim["locator"]["line_start"]
        with self.assertRaisesRegex(evidence.EvidenceError, "incomplete source locator"):
            evidence.validate_ledger(ledger)

    def test_invented_cli_source_cannot_substitute_for_release_notes(self):
        ledger, claim = self.mutate_claim("pinned_release_notes")
        claim["classification"] = "VERSION_MATCHED_SOURCE"
        with self.assertRaisesRegex(evidence.EvidenceError, "no independently established"):
            evidence.validate_ledger(ledger)

    def test_new_directories_workers_and_unknowns_cannot_prove_isolation(self):
        cases = (
            ("windows_keyring_reuse", "token_acquisition_source", "Names are scoped by app directory."),
            ("host_supplied_memory", "token_acquisition_source", "The host always has a memory-only token."),
            ("acp_cached_cli", "refresh_persistence_destination", "Renewal is isolated in the worker."),
            ("fresh_data_directory", "windows_credential_store_untouched", "Directory means unique Windows user."),
            ("acp_cached_cli", "worker_and_process_isolation", "Separate PID proves account and worker isolation."),
            ("acp_cached_cli", "provider_side_session_device_effects", "Existing clients cannot be affected."),
            ("fresh_data_directory", "configuration_and_tool_isolation", "All policy and tools are isolated."),
        )
        for ident, field, detail in cases:
            with self.subTest(route=ident, field=field):
                matrix, route = self.mutate_route(ident)
                route["findings"][field] = {"state": "PROVEN", "detail": detail}
                if field in route["unresolved"]:
                    route["unresolved"].remove(field)
                with self.assertRaisesRegex(evidence.EvidenceError, "differs from reviewed proof"):
                    evidence.validate_matrix(matrix, self.claims)

    def test_different_authorization_is_not_existing_subscription(self):
        for ident, field in (
            ("cli_browser_oauth", "token_acquisition_source"),
            ("acp_new_login", "token_acquisition_source"),
            ("gemini_api_key", "existing_subscription_compatibility"),
            ("cloud_adc", "existing_subscription_compatibility"),
        ):
            with self.subTest(route=ident):
                matrix, route = self.mutate_route(ident)
                route["findings"][field] = {"state": "PROVEN", "detail": "Reuses existing subscription grant."}
                with self.assertRaisesRegex(evidence.EvidenceError, "differs from reviewed proof"):
                    evidence.validate_matrix(matrix, self.claims)

    def test_cannot_upgrade_unknown_by_changing_only_detail(self):
        matrix, route = self.mutate_route("host_supplied_memory")
        route["findings"]["refresh_persistence_destination"]["detail"] = "Always uses memory."
        with self.assertRaisesRegex(evidence.EvidenceError, "differs from reviewed proof"):
            evidence.validate_matrix(matrix, self.claims)

    def test_cannot_promote_namespace_in_ledger_itself(self):
        ledger, claim = self.mutate_claim("namespace")
        claim.update(classification="INFERENCE", statement="The ordinary namespace is always untouched.")
        with self.assertRaisesRegex(evidence.EvidenceError, "reviewed evidence"):
            evidence.validate_ledger(ledger)

    def test_eligibility_requires_every_proof(self):
        matrix, route = self.mutate_route("host_supplied_memory")
        route["eligible_for_future_proposal"] = True
        with self.assertRaisesRegex(evidence.EvidenceError, "eligibility requires"):
            evidence.validate_matrix(matrix, self.claims)

    def test_go_requires_director_approval(self):
        matrix, route = self.mutate_route("acp_cached_cli")
        route["decision"] = "GO"
        with self.assertRaisesRegex(evidence.EvidenceError, "separate director approval"):
            evidence.validate_matrix(matrix, self.claims)
        route["director_approval"] = {"approved": True}
        with self.assertRaisesRegex(evidence.EvidenceError, "decision, requirements or provenance"):
            evidence.validate_matrix(matrix, self.claims)

    def test_zero_authorization_and_activity(self):
        for counter in evidence.BOUNDARY:
            with self.subTest(counter=counter):
                matrix = deepcopy(self.matrix)
                matrix["boundary"][counter] = 1
                with self.assertRaisesRegex(evidence.EvidenceError, "must remain zero"):
                    evidence.validate_matrix(matrix, self.claims)

    def test_protected_history_cannot_change(self):
        raw = (evidence.ROOT / evidence.HISTORY_PATH).read_bytes()
        with TemporaryDirectory() as directory:
            root = Path(directory)
            inventory = root / evidence.HISTORY_PATH
            inventory.parent.mkdir(parents=True)
            inventory.write_bytes(raw)
            first = root / raw.splitlines()[0].decode("ascii").split("  ", 1)[1]
            first.parent.mkdir(parents=True, exist_ok=True)
            first.write_bytes(b"changed historical artifact")
            with self.assertRaisesRegex(evidence.EvidenceError, "Historical file changed"):
                evidence.validate_history(root)
            inventory.write_bytes(raw[:-1])
            with self.assertRaisesRegex(evidence.EvidenceError, "inventory differs"):
                evidence.validate_history(root)

    def test_candidate_and_finding_completeness(self):
        matrix, route = self.mutate_route("acp_cached_cli")
        del route["findings"]["pinned_release_support"]
        with self.assertRaisesRegex(evidence.EvidenceError, "unrecognized proof gate"):
            evidence.validate_matrix(matrix, self.claims)
        matrix["candidates"].pop()
        with self.assertRaisesRegex(evidence.EvidenceError, "Missing or reordered"):
            evidence.validate_matrix(matrix, self.claims)

    def test_frozen_package_reproduces(self):
        root = evidence.ROOT
        evidence.validate_history()
        matrix = (root / evidence.MATRIX_PATH).read_bytes()
        evidence.validate_matrix(evidence.parse_json(matrix), self.claims)
        self.assertEqual(matrix, evidence.canonical_json(self.matrix))
        self.assertEqual((root / evidence.MANIFEST_PATH).read_bytes(), evidence.stage_manifest())


if __name__ == "__main__":
    unittest.main()
