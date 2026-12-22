import json
from pathlib import Path
import unittest

from peak_slot_study import TTL, run, serve
from risk_lab import Authorization


class PeakSlotTests(unittest.TestCase):
    def test_queue_clock_boundaries(self):
        def alert(key, ts, score):
            return Authorization(key, ts, ts, 1, 1, 1, 100), score

        slots = [TTL, TTL+1, TTL+2, 2*TTL+2]
        alerts = [alert("expired", -1, 20), alert("exact_ttl", 0, 15),
                  alert("b", TTL-1, 10), alert("a", TTL-1, 10),
                  alert("at_slot", TTL, 11), alert("last", 2*TTL+2, 30)]
        self.assertEqual(serve(alerts, slots),
                         {"exact_ttl": TTL, "at_slot": 1, "a": 3})

    def test_published_scorecard_and_conservation(self):
        report = run()
        path = Path(__file__).parents[1] / "artifacts" / "peak-slot-study.json"
        self.assertEqual(json.loads(path.read_text()), report)
        for cohort in report["cohorts"]:
            for policies in cohort["arms"].values():
                for record in policies.values():
                    for name in ("even", "peak"):
                        schedule = record[name]
                        total = schedule["total"]
                        self.assertEqual(schedule["staffed"], 140)
                        self.assertEqual(schedule["used"], total["served_tp"] + total["served_fp"])
                        self.assertLessEqual(schedule["used"], schedule["staffed"])
                        self.assertEqual(record["raw_alerts"], schedule["used"] +
                                         total["expired_tp"] + total["expired_fp"])
