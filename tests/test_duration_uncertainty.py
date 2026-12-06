import json
from pathlib import Path
import unittest

from duration_uncertainty import run
from service_replay import replay
from shadow_queue import Request


class DurationUncertaintyTest(unittest.TestCase):
    def test_a_realized_overrun_delays_following_case(self):
        a = Request("a", 0, 0, 3600, .9, False)
        b = Request("b", 0, 0, 7200, .8, False)
        decisions = {"a": 0, "b": 3600}
        events = list(replay([a, b], decisions, 0, 60, realized_minutes={"a": 90, "b": 30}))
        self.assertEqual([(e["start"], e["finish"], e["status"]) for e in events],
                         [(0, 5400, "late"), (5400, 7200, "on_time")])

    def test_regenerate_and_reconcile_duration_scenarios(self):
        output = run()
        expected = Path(__file__).resolve().parents[1] / "artifacts/duration-uncertainty.json"
        self.assertEqual(output, json.loads(expected.read_text()))
        for cohort in output["cohorts"]:
            for scenario in cohort["scenarios"].values():
                for result in scenario.values():
                    counts = result["counts"]
                    outcomes = ("on_time_fraud", "on_time_false_alarm", "on_time_unknown",
                                "late", "waiting_at_close", "in_service_at_close")
                    self.assertEqual(sum(counts[k] for k in outcomes), counts["admitted"])
                    self.assertEqual(sum(result["minutes_per_admitted_case"].values()), counts["admitted"])
