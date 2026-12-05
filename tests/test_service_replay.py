import json
from pathlib import Path
import unittest

from service_replay import replay, run
from shadow_queue import DAY, Request

ARTIFACTS = Path(__file__).resolve().parents[1] / "artifacts"


class ServiceReplayTest(unittest.TestCase):
    def test_fifo_close_and_deadline_boundaries(self):
        # Case b starts at 1 minute before close and still consumes its whole shift.
        a = Request("a", 0, 0, DAY - 60, 0.8, False)
        b = Request("b", 0, 0, DAY - 30, 0.7, False)
        c = Request("c", 0, 0, DAY - 1, 0.6, False)
        offers = {"c": DAY - 180, "b": DAY - 180, "a": DAY - 180}
        events = list(replay([a, b, c], offers, 0, 2))
        self.assertEqual([e["id"] for e in events], ["a", "b", "c"])
        self.assertEqual([e["status"] for e in events], ["on_time", "in_service_at_close", "waiting_at_close"])
        self.assertIsNone(events[-1]["start"])
        self.assertIsNone(events[1]["finish"])

    def test_completion_at_close_and_blocking_a_later_case(self):
        a = Request("a", 0, 0, DAY - 115, 0.7, False)
        b = Request("b", 0, 0, DAY - 1, 0.99, False)
        ev = list(replay([a, b], {"b": DAY - 119, "a": DAY - 120}, 0, 1))
        self.assertEqual([(e["id"], e["status"], e["finish"]) for e in ev],
                         [("a", "late", DAY - 60), ("b", "late", DAY)])

    def test_regenerate_and_match_instant_service_control(self):
        report = run()
        self.assertEqual(report, json.loads((ARTIFACTS / "service-replay.json").read_text()))
        previous = json.loads((ARTIFACTS / "staffing-replication.json").read_text())
        for cohort, original in zip(report["cohorts"], previous["cohorts"], strict=True):
            self.assertEqual(cohort["fixture_sha256"], original["fixture_sha256"])
            for policy, durations in cohort["scenarios"].items():
                old = original["policies"][policy]
                instant = durations["0"]
                self.assertEqual((instant["on_time"], instant["on_time_fraud"], instant["on_time_false_alarm"]),
                                 (old["selected"], old["tp"], old["fp"]))
                for result in durations.values():
                    self.assertEqual(result["admitted"], old["selected"])
                    self.assertEqual(result["admitted"], sum(result[k] for k in
                        ("on_time", "late", "in_service_at_close", "waiting_at_close")))
                    self.assertEqual(result["on_time"], sum(result[k] for k in
                        ("on_time_fraud", "on_time_false_alarm", "on_time_unknown")))
