from pathlib import Path
import json
import unittest

from merchant_capacity_study import BUCKET, concentrate, measure, run
from risk_lab import Authorization, Outcome


def auth(key, time, merchant):
    return Authorization(key, time, time + 42, 1, 1, merchant, 100)


class ConcentratedCapacityTests(unittest.TestCase):
    def test_merchant_boundary_and_preserved_delays(self):
        rows = [auth("a", 86400 + 8640, 159), auth("b", 86400 + 8700, 160)]
        truth = [Outcome(row.id, 1, row.ts + 3000000) for row in rows]
        shifted, outcomes = concentrate(rows, truth, 100)
        self.assertEqual((shifted[0].ts, shifted[0].merchant), (86760, 100))
        self.assertEqual(shifted[0].available - shifted[0].ts, 42)
        self.assertEqual(outcomes[0].available - shifted[0].ts, 3000000)
        self.assertEqual((shifted[1],outcomes[1]), (rows[1],truth[1]))

    def test_queue_spans_merchants_and_expires_at_boundary(self):
        rows = [auth("a", 0, 1), auth("b", 0, 2), auth("c", BUCKET, 2)]
        result = measure(rows, {"a":0, "b":1, "c":1}, [True]*3)
        self.assertEqual(result["total"], dict(attempts=3, frauds=2, raw_alerts=3,
                         reviewed_tp=1, reviewed_fp=1, dropped_tp=1, dropped_fp=0))
        self.assertEqual(result["rates"]["effective_recall"], .5)

    def test_full_scorecard(self):
        path = Path(__file__).parents[1] / "artifacts" / "merchant-capacity-study.json"
        self.assertEqual(run(), json.loads(path.read_text()))
