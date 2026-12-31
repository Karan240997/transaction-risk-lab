import json
from pathlib import Path
from types import SimpleNamespace
import unittest

from clock_contention import run, trace_target


class ContentionTests(unittest.TestCase):
    def test_slot_ordinal_matches_different_times_and_ranks(self):
        row = SimpleNamespace(id="a", ts=10, available=11)
        def slot(time, eligible, winner):
            return [dict(time=time, eligible=eligible, winner=winner, preference=None)]
        traces = dict(original_preference=slot(9, [], None), original_ordinary=slot(9, [], None),
                      later_preference=slot(12, ["b", "a"], "a"), later_ordinary=slot(12, ["b", "a"], "b"))
        served = {arm: {trace[0]["winner"]} for arm, trace in traces.items()}
        case = trace_target(row, traces, served, {"a": 1, "b": 0})
        self.assertEqual(case["later_outcome"], "preference_only")
        arms = case["slots"][0]["arms"]
        self.assertIsNone(arms["original_preference"]["winner_fraud"])
        self.assertEqual(arms["later_ordinary"]["target_rank"], 2)
        self.assertEqual(arms["later_ordinary"]["winner_fraud"], 0)

    def test_locked_scorecard_and_subset(self):
        report = run()
        self.assertEqual(report, json.loads((Path(__file__).parents[1] / "artifacts/clock-contention.json").read_text()))
        cases = [case for c in report["cohorts"] for case in c["cases"]]
        self.assertEqual(len(cases), 11)
        self.assertEqual(sum(report["subset"].values()), len(cases))
        for case in cases:
            self.assertTrue(case["slots"])
            self.assertFalse(case["reviewed"]["original_preference"] or case["reviewed"]["original_ordinary"])
            for slot in case["slots"]:
                self.assertTrue(all(slot["arms"][arm]["target_rank"] is None for arm in ("original_preference", "original_ordinary")))
