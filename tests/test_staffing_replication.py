import json
from pathlib import Path
import unittest

from staffing_replication import SEEDS, decision, run


class ReplicationTest(unittest.TestCase):
    def test_gate_preserves_loss_on_individual_seed(self):
        cohort = {"seed": 908, "policies": {
            "fixed": {"over_budget_days": 0, "tp": 5},
            "carry": {"over_budget_days": 0, "tp": 4}}}
        totals = {"fixed": {"tp": 10, "fp": 3}, "carry": {"tp": 15, "fp": 4}}
        self.assertEqual(decision([cohort], totals)["next_simulation"], "fixed")
        cohort["policies"]["carry"]["tp"] = 6
        self.assertEqual(decision([cohort], totals)["next_simulation"], "carry")
        totals["carry"]["fp"] = 8
        self.assertEqual(decision([cohort], totals)["next_simulation"], "fixed")

    def test_frozen_scorecard_and_membership(self):
        report = run()
        artifact = Path(__file__).resolve().parents[1] / "artifacts/staffing-replication.json"
        self.assertEqual(report, json.loads(artifact.read_text()))
        self.assertEqual(tuple(c["seed"] for c in report["cohorts"]), SEEDS)
        self.assertEqual(len({c["fixture_sha256"] for c in report["cohorts"]}), len(SEEDS))
        for c in report["cohorts"]:
            fixed, carry = (c["policies"][k] for k in ("fixed", "carry"))
            for key, label in (("tp", 1), ("fp", 0), ("selected_unknown", None)):
                def matches(rows):
                    return sum(r["mature_label"] == label for r in rows)
                self.assertEqual(carry[key] - fixed[key],
                                 matches(c["carry_only"]) - matches(c["fixed_only"]))
            self.assertEqual(fixed["selected"] + fixed["unused_slots"], 122)
            self.assertEqual(carry["selected"] + carry["unused_slots"], 122)
