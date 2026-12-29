import json
from pathlib import Path
from types import SimpleNamespace
import unittest

from pending_priority import TTL
from slot_divergence import run, trace_case


class SlotDivergenceTests(unittest.TestCase):
    def test_delayed_and_censored(self):
        row = SimpleNamespace(id="a", merchant=1, ts=100, available=101)
        def slot(time, winner, eligible):
            return dict(time=time, winner=winner, eligible=eligible, preference=None)
        arms = dict(immediate=[slot(102, "a", ["a"])], abstain=[slot(102, "b", ["b", "a"])])
        report = trace_case(row, arms)
        self.assertEqual(report["outcome"], "unresolved")
        self.assertEqual(report["opportunities"][0]["abstain"]["target_rank"], 2)
        arms["immediate"].append(slot(100 + TTL, None, []))
        arms["abstain"].append(slot(100 + TTL, "a", ["a"]))
        self.assertEqual(trace_case(row, arms)["outcome"], "delayed")

    def test_frozen_cases_and_both_service_clocks(self):
        report = run()
        path = Path(__file__).parents[1] / "artifacts/slot-divergence.json"
        self.assertEqual(report, json.loads(path.read_text()))
        self.assertEqual(len(report["checks"]), 8)
        for case in report["cases"]:
            self.assertGreater(case["next_slot_after_expiry"], case["expires"])
            self.assertEqual(case["outcome"], "permanently_displaced")
            self.assertLessEqual(case["first_cohort_divergence"]["time"], case["first_eligible_divergence"])
            for slot in case["opportunities"]:
                self.assertLess(case["available"], slot["time"])
                self.assertLessEqual(slot["time"], case["expires"])
