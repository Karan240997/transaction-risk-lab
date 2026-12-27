from collections import Counter
import json
from pathlib import Path
import unittest

from merchant_abstention import preferences, review_outcomes, run


class AbstentionTests(unittest.TestCase):
    def test_boundary_and_missing_history(self):
        for counts, immediate, filtered in [({}, None, None), ({3: 9}, 3, None),
                                            ({3: 10}, 3, 3), ({8: 20, 3: 20}, 3, None),
                                            ({8: 29, 3: 20}, 8, None), ({8: 30, 3: 20}, 8, 8)]:
            with self.subTest(counts=counts):
                estimates, _ = preferences(Counter(counts), {"abstain": 7})
                self.assertEqual(estimates, dict(immediate=immediate, abstain=filtered))

    def test_scorecard_and_accounting(self):
        actual = run()
        expected = Path(__file__).parents[1] / "artifacts/merchant-abstention.json"
        self.assertEqual(actual, json.loads(expected.read_text()))
        for c in actual["cohorts"]:
            for key in ("graph", "velocity"):
                record = c[key]
                for arm in ("abstain", "immediate"):
                    result = review_outcomes(record, arm)
                    self.assertGreaterEqual(min(result.values()), 0)
                    self.assertEqual(result["missed_fraud"] + result["fraud_reviews"], record["frauds"])
                    self.assertEqual(sum(result[k] for k in ("unused_slots", "fraud_reviews",
                                                            "legitimate_reviews")), 140)
