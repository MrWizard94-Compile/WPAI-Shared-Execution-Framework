"""Mutation checks for the one-route evidence and immutable history."""

from copy import deepcopy
from hashlib import sha256, sha512
from io import BytesIO
from pathlib import Path
from runpy import run_path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import public_evidence as evidence


class EvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.history = evidence.validate_history()
        cls.ledger = evidence.parse_json((evidence.ROOT / evidence.LEDGER).read_bytes())
        cls.docs = evidence.validate_ledger(cls.ledger, cls.history)
        cls.matrix = evidence.route_matrix(cls.ledger, cls.docs)

    def ledger_rejected(self, ledger, message):
        with self.assertRaisesRegex(evidence.EvidenceError, message):
            evidence.validate_ledger(ledger, self.history)

    def matrix_rejected(self, matrix, message):
        with self.assertRaisesRegex(evidence.EvidenceError, message):
            evidence.validate_matrix(matrix, self.matrix)

    def test_wrong_baselines_rejected(self):
        for key in ("project_baseline", "constitution"):
            with self.subTest(key=key):
                ledger = deepcopy(self.ledger)
                ledger[key] = "0" * 40
                self.ledger_rejected(ledger, "Wrong project baseline")

    def test_version_and_artifact_digests_are_pinned(self):
        for key, alternate in (("version", "1.5.19"), ("archive_sha256", "0" * 64),
                               ("member_sha512", "0" * 128), ("member_size", 1)):
            with self.subTest(key=key):
                ledger = deepcopy(self.ledger)
                ledger["identity"][key] = alternate
                self.ledger_rejected(ledger, "Pinned executable or release identity")
        ledger = deepcopy(self.ledger)
        ledger["release"]["revision"] = "0" * 40
        self.ledger_rejected(ledger, "Official release metadata differs")

    def test_rolling_documentation_cannot_be_promoted(self):
        for promoted in (evidence.PINNED_DOC, evidence.STATIC, "VERSION_MATCHED_SOURCE"):
            with self.subTest(promoted=promoted):
                ledger = deepcopy(self.ledger)
                ledger["claims"]["rolling_auth"]["classification"] = promoted
                self.ledger_rejected(ledger, "evidence classification")

    def test_static_presence_and_absence_cannot_prove_runtime(self):
        ledger = deepcopy(self.ledger)
        ledger["claims"]["imports"]["limitation"] = "The import table proves the route never uses DPAPI."
        self.ledger_rejected(ledger, "cannot establish runtime nonuse")
        ledger = deepcopy(self.ledger)
        ledger["claims"]["resolver_calls"]["statement"] = "The CredReadW literal proves cache access in ACP."
        self.ledger_rejected(ledger, "Reviewed evidence")

    def test_new_process_does_not_prove_a_distinct_principal(self):
        ledger = deepcopy(self.ledger)
        ledger["claims"]["same_principal"]["limitation"] = "A new PID proves a separate Windows principal."
        self.ledger_rejected(ledger, "Process and principal distinction")

    def test_archival_auth_caveat_must_remain(self):
        ledger = deepcopy(self.ledger)
        ledger["claims"]["archive_cached"]["limitation"] = "This proves the actual cached credential source."
        self.ledger_rejected(ledger, "cached-sign-in limitation")
        ledger = deepcopy(self.ledger)
        ledger["historical_summary"]["control"]["auth_category"] = "Traced token load"
        self.ledger_rejected(ledger, "archived cached sign-in record")

    def test_missing_source_and_refresh_uncertainty_rejected(self):
        for field in ("token_acquisition_source", "refresh_ownership", "refresh_persistence_destination"):
            with self.subTest(field=field):
                ledger = deepcopy(self.ledger)
                row = ledger["findings"][field]
                row["evidence"] = [claim for claim in row["evidence"] if not claim.startswith("unknown_")]
                self.ledger_rejected(ledger, "uncertainty caveat removed")

    def test_pinned_source_caveats_must_remain(self):
        for key in ("public_pdb", "implementation_source", "reproducible_build_recipe"):
            with self.subTest(key=key):
                ledger = deepcopy(self.ledger)
                ledger["release"][key] = "assumed"
                self.ledger_rejected(ledger, "source or correspondence caveat")

    def test_any_unsupported_proof_state_change_is_rejected(self):
        for field in evidence.FIELDS:
            for state in ("PROVEN", "DISPROVEN"):
                with self.subTest(field=field, state=state):
                    ledger = deepcopy(self.ledger)
                    ledger["findings"][field]["state"] = state
                    self.ledger_rejected(ledger, "unsupported or incomplete proof")
                    matrix = deepcopy(self.matrix)
                    matrix["candidates"][0]["findings"][field]["state"] = state
                    self.matrix_rejected(matrix, "Pinned proof")

    def test_proof_dimensions_and_candidate_are_required(self):
        ledger = deepcopy(self.ledger)
        del ledger["findings"]["worker_and_process_isolation"]
        self.ledger_rejected(ledger, "Eleven proof dimensions")
        matrix = deepcopy(self.matrix)
        del matrix["candidates"][0]["findings"]["refresh_ownership"]
        self.matrix_rejected(matrix, "Eleven proof dimensions")
        for duplicates in (0, 2):
            matrix = deepcopy(self.matrix)
            matrix["candidates"] *= duplicates
            self.matrix_rejected(matrix, "Exactly one cached ACP candidate")

    def test_original_conditions_and_decision_are_retained(self):
        for key, val in (("decision", "GO"), ("eligible_for_future_proposal", True)):
            with self.subTest(key=key):
                matrix = deepcopy(self.matrix)
                matrix["candidates"][0][key] = val
                self.matrix_rejected(matrix, "decision or eligibility promoted")
        matrix = deepcopy(self.matrix)
        matrix["candidates"][0]["route_conditions"]["persistent_token_writeback"] = "NEVER"
        self.matrix_rejected(matrix, "Pinned proof")

    def test_activity_counters_are_exact_integer_zeros(self):
        for key in evidence.BOUNDARY:
            for value in (False, 1):
                with self.subTest(key=key, value=value):
                    matrix = deepcopy(self.matrix)
                    matrix["boundary"][key] = value
                    self.matrix_rejected(matrix, "counters must all remain zero")

    def test_history_cannot_drop_rename_or_change_protected_entries(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for path in (evidence.PRIOR_HISTORY, evidence.PRIOR_MANIFEST, evidence.HISTORY):
                (root / path).parent.mkdir(parents=True, exist_ok=True)
                (root / path).write_bytes((evidence.ROOT / path).read_bytes())
            target = next(iter(self.history))
            raw = evidence.inventory_bytes(self.history)
            records = dict(self.history)
            del records[target]
            (root / evidence.HISTORY).write_bytes(evidence.inventory_bytes(records))
            with self.assertRaisesRegex(evidence.EvidenceError, "inventory path or digest differs"):
                evidence.validate_history(root)
            records[target] = "f" * 64
            (root / evidence.HISTORY).write_bytes(evidence.inventory_bytes(records))
            with self.assertRaisesRegex(evidence.EvidenceError, "inventory path or digest differs"):
                evidence.validate_history(root)
            (root / evidence.HISTORY).write_bytes(raw)
            with self.assertRaises(FileNotFoundError):
                evidence.validate_history(root)
            (root / target).parent.mkdir(parents=True, exist_ok=True)
            (root / target).write_bytes(b"tampered")
            with self.assertRaisesRegex(evidence.EvidenceError, "Historical file changed"):
                evidence.validate_history(root)
            (root / evidence.PRIOR_MANIFEST).write_bytes(b"not the confirmed manifest")
            with self.assertRaisesRegex(evidence.EvidenceError, "manifest digest differs"):
                evidence.validate_history(root)

    def test_invalid_inventory_paths_and_digests_fail_closed(self):
        row = b"a" * 64 + b"  outputs/file\n"
        for raw, error in ((row * 2, "Duplicate historical path"),
                           (row.replace(b"file", b"../outside"), "unsafe historical path"),
                           (row[1:], "Malformed historical hash")):
            with self.subTest(error=error):
                with self.assertRaisesRegex(evidence.EvidenceError, error):
                    evidence.parse_inventory(raw)

    def test_source_locators_and_digests_are_checked(self):
        for field in ("path", "sha256", "revision"):
            with self.subTest(field=field):
                ledger = deepcopy(self.ledger)
                ledger["project_sources"]["harness"][field] = "other"
                self.ledger_rejected(ledger, "wrong source path, digest or revision")
        ledger = deepcopy(self.ledger)
        ledger["claims"]["go_keyring"]["refs"][0]["pointer"] = "/binary/missing"
        self.ledger_rejected(ledger, "Missing source pointer")
        ledger = deepcopy(self.ledger)
        ledger["claims"]["archive_spawn"]["refs"][0]["line_start"] = 1
        self.ledger_rejected(ledger, "Reviewed evidence")

    def test_nondeterministic_or_incomplete_publication_is_rejected(self):
        raw = evidence.manifest_bytes()
        rows = raw.splitlines(keepends=True)
        for damaged in (b"".join(rows[:-1]), b"".join(reversed(rows))):
            with self.assertRaisesRegex(evidence.EvidenceError, "nondeterministic or incomplete"):
                evidence.validate_manifest(damaged)
        candidate = deepcopy(self.matrix)
        del candidate["identity"]
        self.matrix_rejected(candidate, "Pinned proof")
        self.assertEqual((evidence.ROOT / evidence.MATRIX).read_bytes(), evidence.canonical_json(self.matrix))
        evidence.validate_manifest((evidence.ROOT / evidence.MANIFEST).read_bytes())

    def test_archive_and_member_gates_precede_inspection(self):
        verify = run_path(str(evidence.ROOT / evidence.INSPECTOR))["verified_member"]
        fake_member = b"an inert test payload"
        with BytesIO() as buffer:
            with ZipFile(buffer, "w") as package:
                package.writestr("test.bin", fake_member)
            raw = buffer.getvalue()
        params = {"ZIP_SIZE": len(raw), "ZIP_SHA256": sha256(raw).hexdigest(), "MEMBER": "test.bin",
                  "MEMBER_SIZE": len(fake_member), "MEMBER_SHA512": sha512(fake_member).hexdigest()}
        with TemporaryDirectory() as directory:
            path = Path(directory) / "research.zip"
            path.write_bytes(raw)
            with patch.dict(verify.__globals__, params):
                self.assertEqual(verify(path), fake_member)
            for key, value, message in (("ZIP_SHA256", "0" * 64, "Official ZIP"),
                                        ("MEMBER", "other.bin", "member identity"),
                                        ("MEMBER_SIZE", 0, "member identity"),
                                        ("MEMBER_SHA512", "0" * 128, "member size or SHA-512")):
                with self.subTest(key=key):
                    with patch.dict(verify.__globals__, params | {key: value}):
                        with self.assertRaisesRegex(ValueError, message):
                            verify(path)


if __name__ == "__main__":
    unittest.main()
