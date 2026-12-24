import json
from pathlib import Path
import unittest

from merchant_coverage import DAY, HOUR, START, TTL, allocate, repeated_shift, run
from risk_lab import Authorization, Outcome


class CoverageTests(unittest.TestCase):
    def test_preference_fallback_visibility_and_fixed_slots(self):
        def alert(key, merchant, age, delay, score):
            return Authorization(key, 5*HOUR-age, 5*HOUR-age+delay, 1, 1, merchant, 100), score
        alerts = [alert("dominant", 1, 100, 0, 10), alert("outside", 2, TTL, 0, 1),
                  alert("late", 2, 100, 100, 12), alert("expired", 2, TTL+1, 0, 20)]
        slots = [(5*HOUR, True)]
        self.assertEqual(allocate(alerts, slots, 1, True), ({"outside"}, 1))
        self.assertEqual(allocate(alerts, slots, 1, False), ({"dominant"}, 0))
        self.assertEqual(allocate(alerts, [(5*HOUR, False)], 1, True), ({"dominant"}, 0))
        self.assertEqual(allocate([alerts[0]], slots * 2, 1, True), ({"dominant"}, 0))

    def test_two_shift_boundaries_and_outcome_availability(self):
        rows = [Authorization(str(i), (START+i)*DAY, (START+i)*DAY+8, 2, 2, 1, 100)
                for i in (6, 7, 13, 14, 20, 21, 27, 28)]
        labels = [Outcome(r.id, 1, r.ts+3*DAY) for r in rows]
        moved, truth = repeated_shift(rows, labels, 1)
        self.assertEqual([(b.ts-a.ts)//HOUR for a,b in zip(rows,moved)], [0,8,8,0,0,8,8,0])
        self.assertTrue(all(o.available-r.ts == 3*DAY and r.available-r.ts == 8
                            for r,o in zip(moved,truth)))

    def test_frozen_scorecard(self):
        expected = Path(__file__).parents[1] / "artifacts/merchant-coverage.json"
        self.assertEqual(run(), json.loads(expected.read_text()))
