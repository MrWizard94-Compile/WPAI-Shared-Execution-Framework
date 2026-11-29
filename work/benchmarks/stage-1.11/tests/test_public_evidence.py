"""Mutation coverage for the frozen static assessment."""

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
        cls.ledger = evidence.parse_json((evidence.ROOT / evidence.LEDGER_PATH).read_bytes())
        cls.claims = evidence.validate_ledger(cls.ledger)
        cls.matrix = evidence.build_matrix(cls.claims)

    def mutate_claim(self, ident):
        ledger = deepcopy(self.ledger)
        claim = next(row for row in ledger["claims"] if row["id"] == ident)
        return ledger, claim

    def mutate_route(self, ident="host_owned_app_server"):
        matrix = deepcopy(self.matrix)
        route = next(row for row in matrix["candidates"] if row["id"] == ident)
        return matrix, route

    def test_current_document_relabelled_as_version_matched(self):
        self.assertEqual(self.claims["app_current"]["classification"], "OFFICIAL_DOC_CURRENT_ONLY")
        for classification in ("OFFICIAL_DOC_VERSION_MATCHED", "VERSION_MATCHED_SOURCE"):
            with self.subTest(classification=classification):
                ledger, claim = self.mutate_claim("app_current")
                claim["classification"] = classification
                with self.assertRaisesRegex(evidence.EvidenceError, "rolling documentation"):
                    evidence.validate_ledger(ledger)
                # Even disguised with a valid release locator, this claim remains current-only.
                forged = deepcopy(self.claims["app_protocol"])
                forged.update(id="app_current", classification=classification)
                claim.clear()
                claim.update(forged)
                with self.assertRaisesRegex(evidence.EvidenceError, "must remain current-only"):
                    evidence.validate_ledger(ledger)

    def test_protocol_is_pinned_and_internal_only(self):
        protocol = self.claims["app_protocol"]
        self.assertEqual(protocol["classification"], "VERSION_MATCHED_SOURCE")
        self.assertEqual(protocol["revision"], "6ff1e1ca3b30fc8b914720681fcf5fe62e95f856")
        self.assertEqual((protocol["line_start"], protocol["line_end"]), (98, 115))
        self.assertIn("[UNSTABLE] FOR OPENAI INTERNAL USE ONLY - DO NOT USE.", protocol["statement"])
        ledger, claim = self.mutate_claim("app_protocol")
        claim["revision"] = evidence.BASE
        with self.assertRaisesRegex(evidence.EvidenceError, "wrong source revision"):
            evidence.validate_ledger(ledger)

    def test_protocol_qualification_cannot_be_removed_or_weakened(self):
        designation = "[UNSTABLE] FOR OPENAI INTERNAL USE ONLY - DO NOT USE."
        for wording in ("", "Experimental", "[UNSTABLE] FOR OPENAI INTERNAL USE ONLY"):
            with self.subTest(wording=wording):
                ledger, claim = self.mutate_claim("app_protocol")
                claim["statement"] = claim["statement"].replace(designation, wording)
                with self.assertRaisesRegex(evidence.EvidenceError, "internal-only/do-not-use designation"):
                    evidence.validate_ledger(ledger)

    def test_wrong_source_revision(self):
        ledger, claim = self.mutate_claim("app_write")
        claim["revision"] = evidence.BASE
        with self.assertRaisesRegex(evidence.EvidenceError, "wrong source revision"):
            evidence.validate_ledger(ledger)

    def test_missing_source_locator(self):
        ledger, claim = self.mutate_claim("memory_store")
        del claim["line_start"]
        with self.assertRaisesRegex(evidence.EvidenceError, "source line range"):
            evidence.validate_ledger(ledger)

    def test_modified_claim_with_valid_locator(self):
        ledger, claim = self.mutate_claim("app_login")
        claim["statement"] = "Guaranteed safe existing subscription handoff."
        with self.assertRaisesRegex(evidence.EvidenceError, "reviewed evidence"):
            evidence.validate_ledger(ledger)

    def test_unclassified_assumption(self):
        ledger, claim = self.mutate_claim("first_party")
        claim["inputs"].append("unsupported_assumption")
        with self.assertRaisesRegex(evidence.EvidenceError, "unclassified supporting assumptions"):
            evidence.validate_ledger(ledger)

    def test_unknown_field_cannot_be_promoted(self):
        cases = {
            "existing_subscription_compatibility": "Proven eligible account.",
            "token_acquisition_source": "Safe access to existing in-memory authentication.",
            "refresh_persistence_destination": "All refresh storage is memory only.",
            "provider_side_session_device_effects": "The existing session cannot change.",
            "configuration_and_tool_isolation": "All effective policy and tools are isolated.",
        }
        for field, claim in cases.items():
            with self.subTest(field=field):
                matrix, route = self.mutate_route()
                route["findings"][field] = {"state": "PROVEN", "detail": claim}
                route["remaining_unknowns"].remove(field)
                with self.assertRaisesRegex(evidence.EvidenceError, "differs from reviewed proof"):
                    evidence.validate_matrix(matrix, self.claims)

    def test_host_public_support_cannot_be_promoted(self):
        matrix, route = self.mutate_route()
        support = route["findings"]["pinned_public_support"]
        self.assertEqual(support["state"], "DISPROVEN")
        self.assertFalse(route["eligible_for_future_proposal"])
        support.update(state="PROVEN", detail="The rolling guide proves public support in this release.")
        with self.assertRaisesRegex(evidence.EvidenceError, "differs from reviewed proof"):
            evidence.validate_matrix(matrix, self.claims)

    def test_pinned_support_is_a_required_proof_for_eligibility(self):
        for keep_support in (True, False):
            with self.subTest(keep_support=keep_support):
                matrix, route = self.mutate_route()
                for field, finding in route["findings"].items():
                    if field != "pinned_public_support":
                        finding["state"] = "PROVEN"
                route["remaining_unknowns"] = []
                route["eligible_for_future_proposal"] = True
                if keep_support:
                    error = "eligibility disagrees"
                else:
                    del route["findings"]["pinned_public_support"]
                    error = "route field"
                with self.assertRaisesRegex(evidence.EvidenceError, error):
                    evidence.validate_matrix(matrix, self.claims)

    def test_cannot_relabel_unknown_within_detail(self):
        matrix, route = self.mutate_route()
        route["findings"]["refresh_persistence_destination"]["detail"] = "Guaranteed memory only."
        with self.assertRaisesRegex(evidence.EvidenceError, "differs from reviewed proof"):
            evidence.validate_matrix(matrix, self.claims)

    def test_eligibility_requires_all_proof(self):
        matrix, route = self.mutate_route()
        route["eligible_for_future_proposal"] = True
        with self.assertRaisesRegex(evidence.EvidenceError, "eligibility disagrees"):
            evidence.validate_matrix(matrix, self.claims)

    def test_go_requires_separate_director_approval(self):
        matrix, route = self.mutate_route()
        route["final_decision"] = "GO"
        with self.assertRaisesRegex(evidence.EvidenceError, "GO lacks"):
            evidence.validate_matrix(matrix, self.claims)

    def test_unreviewed_record_does_not_allow_go(self):
        matrix, route = self.mutate_route()
        route.update(final_decision="GO", director_approval={"approved": True})
        with self.assertRaisesRegex(evidence.EvidenceError, "decision or provenance"):
            evidence.validate_matrix(matrix, self.claims)

    def test_every_candidate_and_finding_required(self):
        matrix, route = self.mutate_route()
        del route["findings"]["refresh_ownership"]
        with self.assertRaisesRegex(evidence.EvidenceError, "route field"):
            evidence.validate_matrix(matrix, self.claims)
        matrix["candidates"].pop()
        with self.assertRaisesRegex(evidence.EvidenceError, "Missing"):
            evidence.validate_matrix(matrix, self.claims)

    def test_zero_activity_and_authorization(self):
        for field in evidence.BOUNDARY:
            with self.subTest(field=field):
                matrix, _ = self.mutate_route()
                matrix["boundary"][field] = 1
                with self.assertRaisesRegex(evidence.EvidenceError, "must remain zero"):
                    evidence.validate_matrix(matrix, self.claims)

    def test_historical_content_cannot_change(self):
        source = evidence.ROOT / evidence.HISTORY_PATH
        with TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / evidence.HISTORY_PATH
            target.parent.mkdir(parents=True)
            raw = source.read_bytes()
            target.write_bytes(raw)
            first = root / raw.splitlines()[0].decode("ascii").split("  ", 1)[1]
            first.parent.mkdir(parents=True, exist_ok=True)
            first.write_bytes(b"changed")
            with self.assertRaisesRegex(evidence.EvidenceError, "Historical file changed"):
                evidence.validate_history(root)
            target.write_bytes(raw[:-1])
            with self.assertRaisesRegex(evidence.EvidenceError, "inventory differs"):
                evidence.validate_history(root)

    def test_publication_reproduces(self):
        root = evidence.ROOT
        evidence.validate_history()
        actual = (root / evidence.MATRIX_PATH).read_bytes()
        evidence.validate_matrix(evidence.parse_json(actual), self.claims)
        self.assertEqual(actual, evidence.canonical_json(self.matrix))
        self.assertEqual(evidence.stage_manifest(), (root / evidence.MANIFEST_PATH).read_bytes())


if __name__ == "__main__":
    unittest.main()
