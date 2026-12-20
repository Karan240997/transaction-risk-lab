import json
from pathlib import Path
from types import SimpleNamespace
import unittest

import numpy as np

from merchant_threshold_study import CUT, RULE, GROUPS, describe, high_volume, run, summarize


class LockedStudyTests(unittest.TestCase):
    def test_historical_operating_points(self):
        historical = Path(__file__).parents[1] / "artifacts" / "reassessment.json"
        scorecard = json.loads(historical.read_text())
        self.assertEqual(scorecard["graph_policy"]["threshold"], CUT)
        self.assertEqual(scorecard["velocity_rule"]["threshold"], RULE)

    def test_as_of_volume_and_stable_ties(self):
        def auth(merchant, ts=4, available=4):
            return SimpleNamespace(merchant=merchant, ts=ts, available=available)
        rows = [auth(i) for i in range(13, 0, -1)]
        # Only the additional visible pre-window row may affect rank.
        rows += [auth(13), auth(12, available=5), auth(12, ts=5)]
        self.assertEqual(high_volume(rows, 5), [13, *range(1, 12)])

    def test_paired_intervals_and_undefined_sparse_segments(self):
        y = np.array([True, True, True, False])
        graph = np.array([True, True, False, True])
        rule = np.array([True, False, True, False])
        data = describe(y, graph, rule)
        self.assertEqual(data["paired_frauds"], dict(both=1, graph_only=1, rule_only=1, neither=0))
        empty = describe(y[:0], graph[:0], rule[:0])
        groups = {k: data if k != "cold" else empty for k in GROUPS}
        summary = summarize([dict(seed=1801, groups=groups)])
        self.assertEqual(summary["pooled"]["overall"]["recall_delta_95"], [0., 0.])
        self.assertTrue(summary["pooled"]["cold"]["sparse"])
        self.assertEqual(summary["pooled"]["cold"]["undefined_bootstraps"], 2000)
        self.assertIsNone(summary["pooled"]["cold"]["recall_delta_95"])
        self.assertEqual(summary["failed_seeds"], {"graph": [1801], "rule": [1801]})

    def test_reproduce_full_scorecard(self):
        expected = Path(__file__).parents[1] / "artifacts" / "merchant-threshold-study.json"
        self.assertEqual(run(), json.loads(expected.read_text()))
