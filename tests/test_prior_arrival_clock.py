import json
from pathlib import Path
import unittest

from prior_arrival_clock import DAY, HOUR, displace, run, select_hour
from risk_lab import Authorization, Outcome


class PriorClockTests(unittest.TestCase):
    def test_prior_availability_eligible_hours_ties_and_empty(self):
        now = 4 * DAY

        def row(ts, available):
            return Authorization("case", ts, available, 1, 1, 1, 100)

        valid = [row(DAY+HOUR, now-1), row(DAY+4*HOUR, now-2)]
        invisible = [row(now, now), row(DAY-1, now-4),
                     row(DAY+4*HOUR, now), row(DAY+11*HOUR, now-1)]
        self.assertEqual(select_hour(valid + invisible, now), 2)
        self.assertEqual(select_hour(invisible, now), 6)
        self.assertEqual(select_hour(valid + [row(DAY+4*HOUR, now-1)], now), 5)

    def test_displacement_keeps_delays_and_unrelated_events(self):
        original = [Authorization("a", DAY-1, DAY+6, 1, 1, 1, 10),
                    Authorization("b", DAY+1, DAY+5, 1, 1, 1, 10),
                    Authorization("c", DAY+1, DAY+5, 1, 1, 2, 10)]
        outcomes = [Outcome(r.id, 1, r.ts + DAY) for r in original]
        moved, truth = displace(original, outcomes, 1, 1)
        self.assertEqual([r.ts-o.ts for r, o in zip(moved, original)], [0, 8*HOUR, 0])
        for before, after, label in zip(original, moved, truth, strict=True):
            self.assertEqual(after.available - after.ts, before.available - before.ts)
            self.assertEqual(label.available - after.ts, DAY)

    def test_fresh_replay(self):
        published = Path(__file__).parents[1] / "artifacts/prior-arrival-clock.json"
        measured = run()
        self.assertEqual(measured, json.loads(published.read_text()))
        for policy in measured["pooled"].values():
            for clock in ("fixed", "adaptive"):
                self.assertEqual(policy[clock]["staffed"], 560)
                totals = policy[clock]["total"]
                self.assertEqual(policy[clock]["used"], totals["served_tp"] + totals["served_fp"])
