from dataclasses import replace
from pathlib import Path
import tempfile
import unittest

from journal import Journal, JournalRefusal, MAX_RESULT, digest
from result_snapshot import ResultPin, read_pinned
from test_journal import IDENTITY, RESULT, authority


class ResultSnapshotTests(unittest.TestCase):
    def test_cold_pin_and_refusals(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            j = Journal(root, authority, create=True)
            pin = ResultPin(digest(IDENTITY.canonical()), digest(RESULT), len(RESULT))
            with self.assertRaises(JournalRefusal):
                read_pinned(j, IDENTITY, pin)
            j.admit(IDENTITY, expected_generation=0)
            j.start(IDENTITY)
            with self.assertRaises(JournalRefusal):
                read_pinned(j, IDENTITY, pin)
            j.commit_result(IDENTITY, RESULT)
            cold = Journal(root, authority)
            self.assertEqual(read_pinned(cold, IDENTITY, pin), RESULT)
            for other in (replace(pin, size=0), replace(pin, result_sha256=digest(b"wrong")),
                          replace(pin, identity_sha256=digest(b"other"))):
                with self.assertRaises(JournalRefusal) as exc:
                    read_pinned(cold, IDENTITY, other)
                self.assertEqual(exc.exception.code, "pin_mismatch")
            with self.assertRaises(JournalRefusal) as exc:
                read_pinned(Journal(root, lambda *_: False), IDENTITY, pin)
            self.assertEqual(exc.exception.code, "authority_denied")
            self.assertEqual(cold.inspect(IDENTITY).state, "COMMITTED")

    def test_pin_limits(self):
        for size in (-1, True, MAX_RESULT+1):
            with self.assertRaises(JournalRefusal):
                ResultPin("a"*64, "b"*64, size)
        with self.assertRaises(JournalRefusal):
            ResultPin("X"*64, "b"*64, 3)

    def test_retirement_blocks_current_but_preserves_history(self):
        from result_snapshot import read_current
        with tempfile.TemporaryDirectory() as directory:
            j = Journal(Path(directory), authority, create=True)
            pin = ResultPin(digest(IDENTITY.canonical()), digest(RESULT), len(RESULT))
            j.admit(IDENTITY, expected_generation=0)
            j.start(IDENTITY)
            j.commit_result(IDENTITY, RESULT)
            self.assertEqual(read_current(j, IDENTITY, pin), RESULT)
            j.acknowledge(IDENTITY, pin.result_sha256)
            self.assertEqual(read_current(j, IDENTITY, pin), RESULT)
            j.retire(IDENTITY)
            for generation in (1, 2):
                if generation == 2:
                    j.admit(replace(IDENTITY, generation=2), expected_generation=1)
                cold = Journal(Path(directory), authority)
                with self.assertRaises(JournalRefusal) as exc:
                    read_current(cold, IDENTITY, pin)
                self.assertEqual(exc.exception.code, "stale_result")
                self.assertEqual(read_pinned(cold, IDENTITY, pin), RESULT)

    def test_input_bound_read(self):
        from result_snapshot import read_for_input
        with tempfile.TemporaryDirectory() as directory:
            j = Journal(Path(directory), authority, create=True)
            pin = ResultPin(digest(IDENTITY.canonical()), digest(RESULT), len(RESULT))
            j.admit(IDENTITY, expected_generation=0)
            j.start(IDENTITY)
            j.commit_result(IDENTITY, RESULT)
            self.assertEqual(read_for_input(j, IDENTITY, pin, b"input"), RESULT)
            for bad in (b"inp", b"input ", b"ipnut", bytearray(b"input")):
                with self.assertRaises(JournalRefusal) as exc:
                    read_for_input(j, IDENTITY, pin, bad)
                self.assertEqual(exc.exception.code, "invalid_input" if type(bad) is bytearray else "input_mismatch")
            j.acknowledge(IDENTITY, pin.result_sha256)
            j.retire(IDENTITY)
            with self.assertRaises(JournalRefusal) as exc:
                read_for_input(j, IDENTITY, pin, b"input")
            self.assertEqual(exc.exception.code, "stale_result")
