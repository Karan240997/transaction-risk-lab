import json
from pathlib import Path
import unittest

from cohort_replication import GROUPS, SEEDS, WIDTH, run, summarize, verify_namespace
from risk_lab import Authorization


def cohort(seed, cells, meets_limits=True):
    tp, fp, tn, fn = cells
    metrics = dict(tp=tp, fp=fp, tn=tn, fn=fn, positives=tp + fn)
    return {"seed": seed, "counts": {name: metrics for name in GROUPS}, "meets_limits": meets_limits}


class CohortReplicationTest(unittest.TestCase):
    def test_pool_uses_counts_and_keeps_a_failed_seed(self):
        report = summarize([cohort(931, (1, 0, 2, 0)), cohort(932, (0, 1, 3, 9), False)])
        self.assertEqual(report["pooled"]["cold"]["recall"], .1)
        self.assertEqual(report["pooled"]["overall"]["fpr"], 1 / 6)
        self.assertEqual(report["failed_seeds"], [932])
        self.assertFalse(report["cold_evidence"]["adequate_by_protocol"])

    def test_zero_cold_positives_leave_recall_undefined(self):
        result = summarize([cohort(931, (0, 0, 10, 0))])
        self.assertIsNone(result["pooled"]["cold"]["recall"])
        self.assertIsNone(result["cold_evidence"]["recall_95_interval"])
        self.assertEqual(result["cold_evidence"]["undefined"], 2000)

    def test_namespace_checks_upper_bound_and_event_prefix(self):
        valid = Authorization("s931:a", 0, 0, 2 * WIDTH, None, 3 * WIDTH - 1, 20)
        verify_namespace([valid], 931, 2 * WIDTH)
        with self.assertRaisesRegex(ValueError, "namespace"):
            verify_namespace([valid], 932, 2 * WIDTH)
        with self.assertRaisesRegex(ValueError, "namespace"):
            verify_namespace([valid], 931, WIDTH)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            verify_namespace([valid, valid], 931, 2 * WIDTH)

    def test_reproduce_entire_preregistered_replication(self):
        result = run()
        path = Path(__file__).resolve().parents[1] / "artifacts/cohort-replication.json"
        self.assertEqual(result, json.loads(path.read_text()))
        self.assertEqual([c["seed"] for c in result["cohorts"]], list(SEEDS))
        for row in result["cohorts"]:
            groups = row["counts"]
            for key in ("n", "tp", "fp", "tn", "fn"):
                self.assertEqual(groups["overall"][key], groups["cold"][key] + groups["established"][key])
