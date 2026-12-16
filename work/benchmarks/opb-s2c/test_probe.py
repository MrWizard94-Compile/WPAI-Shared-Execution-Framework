"""Portable negative controls. Positive controls require real delegation."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
import probe


class RefusalTests(unittest.TestCase):
    def test_unsupported_platform_refused_without_filesystem_mutation(self):
        with patch.object(probe.sys, "platform", "win32"), patch.object(Path, "mkdir") as mkdir:
            with self.assertRaises(probe.Unavailable):
                probe.delegated_scope()
            mkdir.assert_not_called()

    @unittest.skipUnless(sys.platform == "linux", "Linux-only ownership probe")
    def test_root_is_not_delegation(self):
        with patch.object(probe.os, "geteuid", return_value=0), patch.object(Path, "mkdir") as mkdir:
            with self.assertRaises(probe.Unavailable):
                probe.delegated_scope()
            mkdir.assert_not_called()

    def test_invalid_caps_before_creation(self):
        for memory, tasks in ((0, 1), (64*probe.MIB, 0), (64*probe.MIB, 65),
                              (64*probe.MIB+1, 1), (513*probe.MIB, 1)):
            with self.subTest(memory=memory, tasks=tasks), patch.object(Path, "mkdir") as mkdir:
                with self.assertRaises(ValueError):
                    probe.Job(Path("/not-a-real-scope"), memory, tasks)
                mkdir.assert_not_called()


if __name__ == "__main__":
    unittest.main()
