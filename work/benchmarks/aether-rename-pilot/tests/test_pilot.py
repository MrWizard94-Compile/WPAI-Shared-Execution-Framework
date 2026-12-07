from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pilot


class PilotContract(unittest.TestCase):
    def setUp(self):
        self.data = {
            pilot.PROJECT: b'{"schema":"aether.project/v1"}',
            pilot.MAIN: b"  yield call stock.total left right\n",
            pilot.LIB: b"export weave total [left: Whole] -> Whole:\n",
        }

    def test_oracle_checks_expected_site_and_artifact(self):
        actual = pilot.expected_plan(self.data)
        wire = json.dumps(actual).encode()
        result = pilot.adjudicate("fresh", 0, wire, b"", self.data)
        self.assertEqual(result["plan"], actual)
        self.assertEqual(actual["files"][0]["edits"],
                         [{"kind": "call", "start_byte": 19, "end_byte": 24}])
        actual["candidate_aeth_sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "pinned oracle"):
            pilot.adjudicate("fresh", 0, json.dumps(actual).encode(), b"", self.data)

    def test_frozen_refusals_and_unknown_operation_inputs(self):
        for name, marker in (("stale", b"stale rename plan"), ("collision", b"name collision")):
            self.assertEqual(pilot.adjudicate(name, 1, b"", marker, self.data)["disposition"], name)
            with self.assertRaisesRegex(ValueError, "did not refuse"):
                pilot.adjudicate(name, 0, b"", marker, self.data)
        with self.assertRaisesRegex(ValueError, "unknown frozen scenario"):
            pilot.command("project write")
        with TemporaryDirectory() as d:
            root = Path(d).resolve()
            host = pilot.pilot_host(root, root / "nonexistent.exe", "", {})
            try:
                for inp in ({"scenario": "fresh", "path": "elsewhere"}, {"scenario": "custom"}):
                    run = host.execute_workflow(pilot.FLOW, pilot.VERSION, inp, policy=pilot.PROFILE)
                    self.assertEqual(run.state, "REFUSED")
                    self.assertIsNone(run.output)
                    self.assertEqual(run.measurements.get("total_process_launches", 0), 0)
            finally:
                self.assertTrue(host.shutdown()["clean"])

    def test_changed_fixture_and_binary_pin_refused(self):
        with TemporaryDirectory() as d:
            root = Path(d).resolve()
            fixtures = {p: sha256(v).hexdigest() for p, v in self.data.items()}
            for path, raw in self.data.items():
                dst = root / path
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(raw)
            with patch.object(pilot, "HASHES", fixtures):
                self.assertEqual(pilot.read_fixture(root), self.data)
                (root / pilot.MAIN).write_bytes(b"unexpected")
                with self.assertRaisesRegex(ValueError, "not match"):
                    pilot.read_fixture(root)
            exe = root / "opted-in.exe"
            exe.write_bytes(b"test placeholder, not executed")
            pilot.verify_binary(exe, sha256(exe.read_bytes()).hexdigest())
            with self.assertRaisesRegex(ValueError, "mismatch"):
                pilot.verify_binary(exe, "0" * 64)
