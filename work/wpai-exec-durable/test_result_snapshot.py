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
