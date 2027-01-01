import json
from pathlib import Path
from types import SimpleNamespace
import unittest

from bounded_expiry import MAX_RANK, SCORERS, TTL, WINDOW_SECONDS, promote, run
from merchant_coverage import allocate_slots


class ExpiryTests(unittest.TestCase):
    def test_window_bound_rank_bound_and_expiry_ties(self):
        now = 2 * TTL
        def case(key, remaining):
            return SimpleNamespace(id=key, ts=now + remaining - TTL, available=now - 1, merchant=0)
        first, second = case("a", WINDOW_SECONDS + 1), case("b", WINDOW_SECONDS)
        tie, fourth = case("c", WINDOW_SECONDS), case("d", 0)
        self.assertIs(promote([first, second, tie, fourth], now), second)
        self.assertIs(promote([first], now), first)
        self.assertIs(promote([first, second, fourth], now), fourth)
        late = case("late", 0)
        late.available = now
        served, _ = allocate_slots([(late, 9), (fourth, 8)], [(now, None)], priority=promote)
        self.assertEqual(served, {"d"})

    def test_frozen_cohorts_and_review_conservation(self):
        report = run()
        path = Path(__file__).parents[1] / "artifacts/bounded-expiry.json"
        self.assertEqual(report, json.loads(path.read_text()))
        for c in report["cohorts"]:
            for scorer in SCORERS:
                r = c[scorer]
                self.assertEqual(r["staffed"], 140)
                for arm in ("ordinary", "promoted"):
                    self.assertEqual(sum(r[arm].values()) + r["unused_" + arm], r["staffed"])
                for label in ("fraud", "legitimate"):
                    self.assertEqual(r["promoted"][label] - r["ordinary"][label], r["gained"][label] - r["lost"][label])
                for event in r["overrides"]:
                    self.assertIn(event["rank"], range(2, MAX_RANK + 1))
                    self.assertTrue(0 <= event["seconds_left"] <= WINDOW_SECONDS)
