"""Unit tests for the live Aether-SEF rebuild qualification bridge."""
from __future__ import annotations

from pathlib import Path
import sys
import unittest

BRIDGE_DIR = Path(__file__).resolve().parents[1]
if str(BRIDGE_DIR) not in sys.path:
    sys.path.insert(0, str(BRIDGE_DIR))

from verify_aether_sef import resolve_aether_root, verify_parity


class AetherSefBridgeTests(unittest.TestCase):
    def test_live_aether_sef_differential_parity(self) -> None:
        aether_root = resolve_aether_root()
        report = verify_parity(aether_root)
        self.assertEqual(report["forbidden_keys_checked"], 25)
        self.assertEqual(report["run_states_checked"], 12)
        self.assertEqual(report["phase3_class_c_guest_result"], 42)
        self.assertTrue(report["hardening_checks_passed"])


if __name__ == "__main__":
    unittest.main()
