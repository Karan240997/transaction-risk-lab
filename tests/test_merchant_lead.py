from collections import Counter
import json
from pathlib import Path
import unittest

from merchant_lead import DAY, ROTATE, choose, run, split_burst, switches
from risk_lab import Authorization


class LeadTests(unittest.TestCase):
    def test_margin_tie_and_empty_history(self):
        self.assertEqual(choose(Counter({1: 12, 2: 12}), 2, 0), 1)
        self.assertEqual(choose(Counter({1: 21, 2: 12}), 2, 10), 2)
        self.assertEqual(choose(Counter({1: 22, 2: 12}), 2, 10), 1)
        self.assertEqual(choose(Counter(), 2, 10), 2)

    def test_estimator_switch_at_regime_boundary(self):
        days = [dict(day=ROTATE+i-1, designated=true, estimates={"x": estimate})
                for i, (true, estimate) in enumerate([(1, 1), (2, 1), (2, 2), (2, 1)])]
        self.assertEqual(switches(days, "x"),
                         dict(switches=2, wrong_switches=1, wrong_days=2, lag=1))

    def test_near_tie_split_flips_only_designated_merchants(self):
        cutoff = ROTATE * DAY
        pre = Authorization("same", cutoff-1, cutoff+1, 7, 8, 10, 100)
        post = Authorization("same", cutoff, cutoff+2, 7, 8, 10, 100)
        other = Authorization("other", cutoff, cutoff+2, 7, 8, 15, 100)
        changed = split_burst([pre, post, other], 10, 99)
        self.assertEqual({changed[0].merchant, changed[1].merchant}, {10, 99})
        self.assertEqual(changed[2], other)
        self.assertEqual([(r.ts, r.available) for r in changed], [(r.ts, r.available) for r in (pre, post, other)])

    def test_frozen_scorecard(self):
        expected = Path(__file__).parents[1] / "artifacts/merchant-lead.json"
        self.assertEqual(run(), json.loads(expected.read_text()))
