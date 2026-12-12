import json
from pathlib import Path
import unittest

import numpy as np

from merchant_holdout import (CELLS, DEVICE, GROUPS, POLICIES, SEEDS, bootstrap, evaluate, mature_labels,
                              summarize, target_counts)
from reassess import isolated_fixture
from risk_lab import Authorization, DAY, MATURITY, Outcome
from shadow_queue import LABEL_AS_OF, fit_frozen_model

ARTIFACT = Path(__file__).resolve().parents[1] / "artifacts" / "merchant-holdout.json"


class MerchantHoldoutTest(unittest.TestCase):
    def test_maturity_boundary_and_duplicate_or_missing_rows(self):
        cutoff = LABEL_AS_OF * DAY
        row = Authorization("a", cutoff - MATURITY, cutoff - MATURITY, 1, 2, 3, 40)
        self.assertEqual(mature_labels([row], [Outcome("a", 0, cutoff)], 1), {"a": 0})
        for rows, outcomes, expected in (([row], [Outcome("a", 1, cutoff + 1)], 1),
                                         ([row, row], [Outcome("a", 0, cutoff)], 2), ([row], [], 1)):
            with self.assertRaises(ValueError):
                mature_labels(rows, outcomes, expected)

    def test_target_strata_distinguish_support_from_mature_yield(self):
        candidates = [("a", "missing", "insufficient_history", None),
                      ("b", "present_without_link", "supported", 6), ("c", "present_without_link", "supported", 2)]
        result = target_counts(candidates, {"b"}, {"a": 1, "b": 0, "c": 1})
        self.assertEqual(result["missing"]["target_fraud"], 1)
        self.assertEqual(result["missing"]["supported_fraud"], 0)
        self.assertEqual(result["present_without_link"],
                         dict(target=2, target_fraud=1, supported=2, supported_fraud=1, flagged=1, flagged_fraud=0))

    def test_bootstrap_demand_keeps_legacy_draws_and_counts(self):
        accounts = np.array([42, 42])
        labels = np.array([0, 1])
        flags = np.array([0, 1])
        legacy = bootstrap(accounts, labels, flags, .5, 1033)
        measured = bootstrap(accounts, labels, flags, .5, 1033, include_demand=True)
        self.assertEqual(measured.pop("alerts_per_10000_95_interval"), [5000., 5000.])
        self.assertEqual(measured, legacy)

    def test_frozen_cohorts_strata_changed_ids_and_pooling(self):
        report = json.loads(ARTIFACT.read_text())
        cohorts = report["cohorts"]
        self.assertEqual([c["seed"] for c in cohorts], list(SEEDS))
        self.assertEqual(len({c["fixture_sha256"] for c in cohorts}), len(SEEDS))
        for cohort in cohorts:
            policies = cohort["policies"]
            for name in POLICIES:
                groups = policies[name]
                self.assertEqual(groups["overall"]["attempts"], 17_500)
                for key in CELLS:
                    self.assertEqual(groups["overall"][key], groups["cold"][key] + groups["established"][key])
            ids = cohort["extra_decisions"]
            self.assertFalse({e["id"] for e in ids["merchant"]} & {e["id"] for e in ids["amount"]})
            for name, events in ids.items():
                self.assertEqual(len(events), len({e["id"] for e in events}))
                for key, label in (("tp", 1), ("fp", 0)):
                    extra = sum(e["fraud"] == label for e in events)
                    for group in ("overall", "cold"):
                        self.assertEqual(policies[name][group][key] - policies["graph"][group][key], extra)
            self.assertEqual(len(ids["merchant"]), sum(cohort["targets"][d]["flagged"] for d in DEVICE))
        self.assertEqual(report["summary"], summarize(cohorts))
        for p in POLICIES:
            for group in GROUPS:
                for cell in CELLS:
                    self.assertEqual(report["summary"]["pooled"][p][group][cell],
                                     sum(c["policies"][p][group][cell] for c in cohorts))

    def test_regenerate_first_holdout_from_raw_events(self):
        old, outcomes, _ = isolated_fixture(904, 0)
        expected = json.loads(ARTIFACT.read_text())["cohorts"][0]
        self.assertEqual(evaluate(SEEDS[0], fit_frozen_model(old, outcomes)), expected)
