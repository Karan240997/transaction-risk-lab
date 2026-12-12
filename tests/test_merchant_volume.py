from fractions import Fraction
import json
from pathlib import Path
import unittest

import numpy as np

from merchant_volume import (AMOUNT_CUTOFF, FIELDS, choose_cutoff, classify, measure, merchant_history,
                             merchant_signal, run)
from risk_lab import Authorization, DAY, fixture
from shadow_queue import CUT

ARTIFACT = Path(__file__).resolve().parents[1] / "artifacts" / "merchant-volume.json"


def auth(key, ts, amount, merchant=1, available=None):
    return Authorization(key, ts, ts if available is None else available, 1, 1, merchant, amount)


class MerchantVolumeTest(unittest.TestCase):
    def test_visible_median_includes_start_boundary_and_excludes_same_time_late_and_foreign(self):
        now = 10 * DAY
        rows = [auth(str(i), now - 7 * DAY, i + 1, available=now) for i in range(20)]
        exclusions = [auth("too_old", now - 7 * DAY - 1, 10000), auth("same_time", now, 10000),
                      auth("late", now - 1, 10000, available=now + 1), auth("other", now - 1, 10000, merchant=2),
                      auth("nonpositive", now - 1, 0)]
        current = auth("current", now, 20)
        history = merchant_history(exclusions + rows[::-1])
        self.assertEqual(merchant_signal(current, history), ("supported", Fraction(40, 21)))
        self.assertEqual(merchant_signal(current, merchant_history(rows[:-1])), ("insufficient_history", None))
        self.assertEqual(merchant_signal(auth("missing", now, 20, None), history), ("missing_merchant", None))

    def test_threshold_preserves_ties_and_zero_budget(self):
        ratios = [Fraction(3), Fraction(4, 2), Fraction(6, 3), Fraction(1)]
        self.assertEqual(choose_cutoff(ratios, 2), 2)
        self.assertEqual(sum(r > choose_cutoff(ratios, 2) for r in ratios), 1)
        self.assertEqual(choose_cutoff(ratios, 4), 0)
        self.assertEqual(choose_cutoff(ratios, 0), max(ratios))
        self.assertIsNone(choose_cutoff([], 0))

    def test_graph_prior_amount_and_merchant_eligibility_do_not_overlap(self):
        names = ["graph", "prior", "established", "linked", "target"]
        rows = [auth(k, 10 * DAY, AMOUNT_CUTOFF + (k == "prior")) for k in names]
        values = {k: [0] * len(FIELDS) for k in names}
        values["established"][FIELDS.index("account_seen")] = 1
        values["linked"][FIELDS.index("device_known")] = 1
        history = merchant_history([auth(str(i), 10 * DAY - i - 1, 100) for i in range(20)])
        window = classify(rows, values, lambda _: np.array([CUT, 0, 0, 0, 0]), history)
        m = measure(window, Fraction(1))
        self.assertEqual((m["graph_ids"], m["prior_amount_ids"], m["merchant_ids"]),
                         (["graph"], ["prior"], ["target"]))
        self.assertEqual(m["alert_counts"]["graph_plus_both"], 3)

    def test_fixture_prefix_and_training_only_labels_match_original(self):
        full, labels = fixture(n=2000, seed=904)
        subset, training = fixture(n=2000, seed=904, stop_day=135, outcome_stop_day=70)
        self.assertEqual(subset, [a for a in full if a.ts < 135 * DAY])
        kept = {a.id for a in full if a.ts < 70 * DAY}
        self.assertEqual(training, [o for o in labels if o.id in kept])

    def test_regenerate_scorecard_and_separately_locked_calibration(self):
        expected = json.loads(ARTIFACT.read_text())
        self.assertEqual(run(), expected)
        calibration = run(calibration_only=True)
        self.assertEqual(calibration, {k: expected[k] for k in calibration})
        self.assertEqual(calibration["cutoff"], "6731/1406")
