"""Portable negative controls. Positive controls require real delegation."""
import errno
import subprocess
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

    @unittest.skipUnless(sys.platform == "linux", "Linux-only identity probe")
    def test_exact_manager_identity_with_optional_marker(self):
        scope = Path("/sys/fs/cgroup/test.scope")
        good = "Id=test.scope\nActiveState=active\nDelegate=yes\nControlGroup=/test.scope\n"
        for marker_error in (None, errno.ENODATA, errno.EOPNOTSUPP):
            with self.subTest(marker_error=marker_error), patch.object(
                probe.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, good, "")
            ) as command, patch.object(
                probe.os, "getxattr", return_value=b"1",
                side_effect=None if marker_error is None else OSError(marker_error, "marker missing")
            ), patch.object(Path, "mkdir") as mkdir:
                result = probe.verify_unit_identity(scope, "/test.scope")
                self.assertEqual(result["ControlGroup"], "/test.scope")
                self.assertEqual(result["marker"], "verified" if marker_error is None else f"unavailable_errno_{marker_error}")
                self.assertEqual(command.call_args.args[0][0], "/usr/bin/systemctl")
                mkdir.assert_not_called()

    @unittest.skipUnless(sys.platform == "linux", "Linux-only identity probe")
    def test_manager_identity_mismatch_refused_even_with_marker(self):
        scope = Path("/sys/fs/cgroup/test.scope")
        good = "Id=test.scope\nActiveState=active\nDelegate=yes\nControlGroup=/test.scope\n"
        for bad in (good.replace("Delegate=yes", "Delegate=no"),
                    good.replace("ControlGroup=/test.scope", "ControlGroup=/other.scope"),
                    good.replace("ActiveState=active", "ActiveState=inactive"),
                    good.replace("Id=test.scope", "Id=other.scope"),
                    good + "Delegate=yes\n"):
            with self.subTest(bad=bad), patch.object(
                probe.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, bad, "")
            ), patch.object(probe.os, "getxattr", return_value=b"1") as marker:
                with self.assertRaises(probe.Unavailable):
                    probe.verify_unit_identity(scope, "/test.scope")
                marker.assert_not_called()

    @unittest.skipUnless(sys.platform == "linux", "Linux-only identity probe")
    def test_contradictory_or_unreadable_marker_refused(self):
        good = "Id=test.scope\nActiveState=active\nDelegate=yes\nControlGroup=/test.scope\n"
        with patch.object(probe.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, good, "")):
            for error in (None, errno.EACCES):
                with self.subTest(error=error), patch.object(
                    probe.os, "getxattr", return_value=b"0",
                    side_effect=None if error is None else OSError(error, "access denied")
                ):
                    with self.assertRaises(probe.Unavailable):
                        probe.verify_unit_identity(Path("/sys/fs/cgroup/test.scope"), "/test.scope")

    def test_invalid_caps_before_creation(self):
        for memory, tasks in ((0, 1), (64*probe.MIB, 0), (64*probe.MIB, 65),
                              (64*probe.MIB+1, 1), (513*probe.MIB, 1)):
            with self.subTest(memory=memory, tasks=tasks), patch.object(Path, "mkdir") as mkdir:
                with self.assertRaises(ValueError):
                    probe.Job(Path("/not-a-real-scope"), memory, tasks)
                mkdir.assert_not_called()


if __name__ == "__main__":
    unittest.main()
