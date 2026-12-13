from fractions import Fraction
import json
from pathlib import Path
import unittest

from merchant_volume_shift import FACTORS, Funnel, attribution, encode_fraction, holdout_counts, pool, run


class VolumeShiftTest(unittest.TestCase):
    def test_one_factor_and_reverse_order(self):
        a, b = Funnel(200, 80, 40, 1), Funnel(200, 80, 40, 3)
        self.assertEqual(attribution(a, b)["contributions_per_10000"], dict(zip(FACTORS, (0, 0, 100))))
        c = Funnel(300, 90, 60, 6)
        ab, ba = (attribution(x, y)["contributions_per_10000"] for x, y in ((a, c), (c, a)))
        self.assertEqual(ab, {k: -v for k, v in ba.items()})
        self.assertEqual(sum(ab.values()), c.demand() - a.demand())

    def test_no_support_or_target_does_not_assign_undefined_conditional_rates(self):
        anchor = Funnel(20, 10, 5, 1)
        for empty in (Funnel(20, 0, 0, 0), Funnel(20, 10, 0, 0)):
            change = attribution(anchor, empty)
            self.assertIsNone(change["contributions_per_10000"])
            self.assertEqual(change["change_per_10000"], -500)
        with self.assertRaises(ValueError):
            Funnel(20, 10, 5, 6)

    def test_pooled_counts_have_attempt_weights_and_validate_decision_ledger(self):
        self.assertEqual(pool([Funnel(100, 10, 5, 1), Funnel(900, 150, 70, 3)]), Funnel(1000, 160, 75, 4))
        source = dict(targets={"missing": dict(target=9, supported=6, flagged=2)},
                      policies={"merchant": {"overall": dict(attempts=100, tp=4, fp=10)},
                                "graph": {"overall": dict(tp=4, fp=8)}},
                      extra_decisions={"merchant": [{"id": "one"}, {"id": "one"}]})
        with self.assertRaises(ValueError):
            holdout_counts(source)
        source["extra_decisions"]["merchant"][1]["id"] = "two"
        self.assertEqual(holdout_counts(source), Funnel(100, 9, 6, 2))

    def test_reproduce_frozen_report_and_exact_reconciliation(self):
        report = run()
        expected = json.loads((Path(__file__).resolve().parents[1] / "artifacts/merchant-volume-shift.json").read_text())
        self.assertEqual(json.loads(json.dumps(report, default=encode_fraction)), expected)
        self.assertEqual(report["comparison"]["change_per_10000"], Fraction(107, 42))
        for row in [report["comparison"], *report["cohorts"]]:
            self.assertEqual(sum(row["contributions_per_10000"].values()), row["change_per_10000"])
        self.assertEqual(len(report["cohorts"]), 24)
