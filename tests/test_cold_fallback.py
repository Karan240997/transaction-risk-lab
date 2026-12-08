import json
from pathlib import Path
import unittest

from cold_fallback import SEEDS, calibrate, compare, evaluate_seed, fit_development, summarize
from shadow_queue import CUT, Request


def row(key, cold=True, score=0):
    return Request(key, 0, 0, 0, score, cold)


class ColdFallbackTest(unittest.TestCase):
    def test_calibration_strict_boundary_ties_and_zero_budget(self):
        cases = [row(str(i)) for i in range(4000)]
        amounts = {r.id: 1 for r in cases}
        amounts.update({"0": 100, "1": 90, "2": 90})
        self.assertEqual(calibrate(cases, amounts), {"attempts":4000, "eligible":4000, "budget":2,
                                                   "amount_cutoff_minor":90, "selected":1})
        self.assertEqual(calibrate(cases[:1], amounts)["selected"], 0)

    def test_fallback_preserves_base_and_ignores_established_and_ties(self):
        cases = [row("base", score=CUT), row("tie"), row("cold"), row("est", cold=False)]
        amounts = dict(base=1, tie=5, cold=6, est=100)
        labels = dict(base=0, tie=1, cold=1, est=1)
        result = compare(cases, amounts, labels, 5)
        self.assertEqual((result["added"], result["graph"]["overall"]["fp"],
                          result["fallback"]["overall"]["tp"], result["fallback"]["overall"]["fp"]),
                         (1, 1, 1, 1))

    def test_published_cohorts_budget_and_pooling(self):
        report = json.loads((Path(__file__).resolve().parents[1] / "artifacts/cold-fallback.json").read_text())
        cohorts = report["cohorts"]
        self.assertEqual([c["seed"] for c in cohorts], list(SEEDS))
        self.assertEqual(len({c["fixture_sha256"] for c in cohorts}), len(SEEDS))
        for c in cohorts:
            g, f = c["graph"], c["fallback"]
            self.assertEqual(g["overall"]["n"], 17500)
            for field in ("tp", "fp"):
                self.assertEqual(f["overall"][field]-g["overall"][field], f["cold"][field]-g["cold"][field])
            self.assertEqual(c["added"], f["overall"]["selected"]-g["overall"]["selected"])
        summary = summarize(cohorts)
        self.assertEqual(summary, {key: report[key] for key in summary})

    def test_regenerate_calibration_and_first_holdout(self):
        report = json.loads((Path(__file__).resolve().parents[1] / "artifacts/cold-fallback.json").read_text())
        model, calibration, digest = fit_development()
        self.assertEqual((calibration, digest), (report["calibration"], report["development_sha256"]))
        self.assertEqual(evaluate_seed(SEEDS[0], model, calibration["amount_cutoff_minor"]), report["cohorts"][0])
