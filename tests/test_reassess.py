import unittest
import hashlib
import json
from pathlib import Path
import numpy as np
from risk_lab import DAY, Authorization, Outcome
from reassess import fresh_rows, select, summarize


class FollowUpTest(unittest.TestCase):
    def test_recorded_holdout_evidence(self):
        root = Path(__file__).resolve().parents[1]
        original = (root / "artifacts/report.json").read_bytes()
        self.assertEqual(hashlib.sha256(original).hexdigest(), "acaa64d4456e310c1dd9469550673da0506642407b722ee18a4daac41313a922")
        report = json.loads((root / "artifacts/reassessment.json").read_text())
        self.assertNotEqual(report["fresh_fixture_sha256"], report["old_fixture_sha256"])
        for key in ("velocity_rule", "graph_policy"):
            item = report[key]
            stats = item["test"]
            self.assertEqual(stats["n"], sum(stats[k] for k in ("tp", "tn", "fp", "fn")))
            for k in ("n", "tp", "tn", "fp", "fn"):
                self.assertEqual(stats[k], sum(s[k] for s in item["by_account"].values()))
        self.assertEqual(report["decision"], "replicate" if all(report["decision_checks"].values()) else "hold")

    def test_candidates_that_overload_review_abstain(self):
        y = np.array([0]*1000+[1]*100)
        scores = np.r_[np.arange(1000), [9999]*100]
        picked, candidates = select(y, scores)
        self.assertIsNone(picked)
        self.assertEqual(len(candidates), 3)

    def test_validation_selection_obeys_budget(self):
        y = np.array([0]*1000 + [1]*3)
        scores = np.r_[np.arange(1000), [999.5, 998.5, 997.5]]
        picked, _ = select(y, scores)
        self.assertEqual(picked["validation"]["tp"], 3)
        self.assertLessEqual(picked["validation"]["alerts_per_10000"], 75)

    def test_exclude_immature_missing_and_overlapping_rows(self):
        rows = [Authorization(str(i), day*DAY, day*DAY, 1, 1, 1, 10)
                for i, day in enumerate([414,415,449,449,450,440])]
        y = [Outcome("0",1,445*DAY), Outcome("1",1,445*DAY), Outcome("2",0,485*DAY),
             Outcome("3",1,485*DAY+1), Outcome("4",0,480*DAY)]
        self.assertEqual([a.id for a, _ in fresh_rows(rows,y)], ["1","2"])

    def test_fpr_and_false_alarm_workload_use_different_denominators(self):
        y = np.array([0,0,1,1]); s=np.array([.9,.1,.9,.1])
        m=summarize(y,s,.5)
        self.assertEqual(m["fpr"], .5)
        self.assertEqual(m["false_alarms_per_10000"], 2500)
