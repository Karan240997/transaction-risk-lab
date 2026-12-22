import json
from pathlib import Path
import unittest

from merchant_capacity_study import BUCKET
from pending_priority import TTL, compare, run
from risk_lab import Authorization


class PriorityTests(unittest.TestCase):
    def test_deadline_and_late_high_score(self):
        # Deliberately unsorted. A request exactly at close belongs to the next bucket.
        arrivals = [("late", BUCKET-1, 8), ("at-ttl", BUCKET-TTL, 5),
                    ("expired", BUCKET-TTL-1, 12), ("next", BUCKET, 10)]
        rows = [Authorization(key, time, time, 1, 1, i, 100) for i,(key,time,_) in enumerate(arrivals)]
        labels = {r.id:int(r.id == "late") for r in rows}
        result = compare(rows, [a[2] for a in arrivals], 5, labels)
        self.assertEqual(result["totals"]["priority"]["served_tp"], 1)
        self.assertEqual(result["totals"]["fifo"]["served_tp"], 0)
        self.assertEqual(result["totals"]["priority"]["served_wait_seconds"], 1)
        self.assertEqual(result["totals"]["fifo"]["served_wait_seconds"], TTL)
        self.assertEqual(result["totals"]["priority"]["expired_fp"], 2)

    def test_score_tie(self):
        rows = [Authorization(k, BUCKET-3, BUCKET-3, 1, 1, 1, 100) for k in ("z", "a")]
        result = compare(rows, [2,2], 2, {"z":0,"a":1})
        self.assertEqual(result["totals"]["priority"]["served_tp"], 1)
        self.assertFalse(result["paired"])

    def test_fresh_scorecard(self):
        path = Path(__file__).parents[1] / "artifacts" / "pending-priority.json"
        self.assertEqual(json.loads(path.read_text()), run())
