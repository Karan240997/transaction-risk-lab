import json
from pathlib import Path
import unittest

from abstention_replication import pair_frauds, run


class ReplicationTests(unittest.TestCase):
    def test_discordant_ids_can_cancel_in_counts(self):
        self.assertEqual(pair_frauds(["a", "b"], ["c", "b"]), dict(both=1, gained=["c"], lost=["a"]))
        with self.assertRaises(ValueError):
            pair_frauds([], ["c", "c"])

    def test_cohort_ledger_reproduces_committed_scorecard(self):
        actual = run()
        path = Path(__file__).parents[1] / "artifacts/abstention-replication.json"
        self.assertEqual(actual, json.loads(path.read_text()))
        for scorer, pooled in actual["pooled"].items():
            self.assertEqual(pooled["paired"]["net"],
                             pooled["abstain"]["fraud_reviews"] - pooled["immediate"]["fraud_reviews"])
            for cohort in actual["cohorts"]:
                pair = cohort[scorer]["paired_fraud_reviews"]
                self.assertTrue(set(pair["gained"]).isdisjoint(pair["lost"]))
                for arm in ("immediate", "abstain"):
                    counts = cohort[scorer][arm]
                    self.assertEqual(counts["fraud_reviews"] + counts["missed_fraud"], cohort[scorer]["frauds"])
                    self.assertEqual(counts["fraud_reviews"] + counts["legitimate_reviews"] +
                                     counts["unused_slots"], counts["staffed"])
