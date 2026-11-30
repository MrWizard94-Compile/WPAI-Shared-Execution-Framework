"""Unit tests for Stage 2.6A offline benchmark qualification, unmatched-pair guards, and metric honesty."""

from __future__ import annotations

from pathlib import Path
import sys
import unittest

BENCH_DIR = Path(__file__).resolve().parents[1]
if str(BENCH_DIR) not in sys.path:
    sys.path.insert(0, str(BENCH_DIR))

from benchmark import STUDY_SCHEMA, run_offline_qualification, verify_pair_matching


class Stage26AOfflineBenchmarkTests(unittest.TestCase):
    def test_offline_qualification_reproduces_exact_oracles_and_keeps_live_metrics_unavailable(self):
        first = run_offline_qualification(include_timings=False)
        second = run_offline_qualification(include_timings=False)
        self.assertEqual(first, second)
        self.assertEqual(first["schema"], STUDY_SCHEMA)
        self.assertFalse(first["live_agent_efficiency_claimed"])
        self.assertFalse(first["generalized_savings_claimed"])

        live_gate = first["stage_2_6b_live_benchmark"]
        self.assertEqual(live_gate["status"], "OPEN")
        self.assertEqual(live_gate["live_provider_sessions"], 0)
        self.assertEqual(live_gate["authorized_now"], 0)

        w1 = first["workloads"]["w1_repo_health"]
        self.assertEqual(w1["pairs_completed"], 6)
        self.assertEqual(w1["metrics"]["control_caller_tool_calls"]["value"], 24)
        self.assertEqual(w1["metrics"]["treatment_caller_tool_calls"]["value"], 1)
        self.assertEqual(w1["metrics"]["oracle_accuracy"]["value"], 1.0)

        # Provider/model token telemetry must remain explicitly unavailable (None), never 0!
        for token_metric in (
            "agent_turns",
            "model_call_count",
            "model_input_tokens",
            "model_output_tokens",
            "reasoning_tokens",
            "provider_cost_usd",
        ):
            entry = w1["metrics"][token_metric]
            self.assertIsNone(entry["value"])
            self.assertEqual(entry["classification"], "unavailable")

        w2_clean = first["workloads"]["w2_clean_release"]
        self.assertEqual(w2_clean["oracle"]["verdict"], "clean")
        self.assertEqual(w2_clean["oracle"]["total_findings"], 0)
        self.assertEqual(w2_clean["metrics"]["control_caller_tool_calls"]["value"], 7)
        self.assertEqual(w2_clean["metrics"]["static_workflow_caller_tool_calls"]["value"], 1)
        self.assertEqual(w2_clean["metrics"]["declarative_plan_caller_tool_calls"]["value"], 1)

        w2_bad = first["workloads"]["w2_planted_findings"]
        self.assertEqual(w2_bad["oracle"]["verdict"], "findings_present")
        self.assertGreaterEqual(w2_bad["oracle"]["total_findings"], 5)

    def test_unmatched_snapshot_or_policy_pair_is_rejected(self):
        ok, reason = verify_pair_matching("a" * 64, "b" * 64, "sef_readonly_v1", "sef_readonly_v1")
        self.assertFalse(ok)
        self.assertEqual(reason, "source_snapshot_digest_mismatch")

        ok_pol, reason_pol = verify_pair_matching("a" * 64, "a" * 64, "w1_compat", "sef_readonly_v1")
        self.assertFalse(ok_pol)
        self.assertEqual(reason_pol, "policy_scope_mismatch")


if __name__ == "__main__":
    unittest.main()
