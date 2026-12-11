import json
from pathlib import Path
import unittest
from unittest.mock import patch

from chronological_cap import AMOUNT_CUTOFF, CELLS
from deferred_reviews import SEEDS, WAIT_SECONDS, defer, evaluate, operations, summarize
from reassess import isolated_fixture
from shadow_queue import CUT, Request, fit_frozen_model

ARTIFACT = Path(__file__).resolve().parents[1] / "artifacts" / "deferred-reviews.json"


def row(key, ts, *, eligible=True, deadline=100_000, score=0):
    return Request(key, ts, ts, deadline, score, eligible)


def run_cases(rows, interval):
    with patch("deferred_reviews.ARRIVALS_PER_CREDIT", interval):
        return defer(iter(rows), {r.id: AMOUNT_CUTOFF + 1 for r in rows})


class DeferredReviewsTest(unittest.TestCase):
    def test_deadline_equality_fifo_precedence_and_subsequent_displacement(self):
        rows = [row("first", 0, deadline=3), row("second", 1, deadline=9),
                row("graph", 3, score=CUT), row("later", 3), row("dummy", 4, eligible=False),
                row("new", 9)]
        events, peak = run_cases(rows, 3)
        by_id = {e["id"]: e for e in events}
        self.assertNotIn("graph", by_id)
        self.assertEqual([(e["id"], e["spent_at"], e["decision_at"]) for e in events if "spent_at" in e],
                         [("first", 3, 3), ("second", 6, 9)])
        self.assertEqual(by_id["later"]["reason"], "expired")
        self.assertEqual(by_id["new"]["reason"], "expired")
        self.assertEqual(peak, 2)

    def test_exact_timer_after_silence_and_reject_at_capacity(self):
        rows = [row(str(i), i, deadline=10 if i == 1 else 100_000) for i in range(5)]
        rows.append(row("after-gap", WAIT_SECONDS + 20))
        events, peak = run_cases(rows, 6)
        by_id = {e["id"]: e for e in events}
        self.assertEqual((peak, by_id["4"]["reason"], by_id["4"]["decision_at"]), (4, "overflow", 4))
        self.assertEqual(by_id["0"]["decision_at"], WAIT_SECONDS)
        self.assertEqual(by_id["1"]["decision_at"], 10)
        self.assertEqual(by_id["after-gap"]["reason"], "admitted_now")
        self.assertEqual(by_id["after-gap"]["spent_at"], 6)

    def test_frozen_ledger_reconciles_labels_budget_and_latency(self):
        report = json.loads(ARTIFACT.read_text())
        cohorts = report["cohorts"]
        self.assertEqual([c["seed"] for c in cohorts], list(SEEDS))
        self.assertEqual(len({c["fixture_sha256"] for c in cohorts}), len(SEEDS))
        for c in cohorts:
            ledger = c["opportunities"]
            self.assertEqual(len(ledger), len({e["id"] for e in ledger}))
            spent = sorted(e["spent_at"] for e in ledger if "spent_at" in e)
            for used, ordinal in enumerate(spent, 1):
                self.assertLessEqual(used * 2000, ordinal)
            for group in ("overall", "cold"):
                a, b = (c["policies"][p][group] for p in ("immediate", "deferred"))
                self.assertEqual(sum(a[k] for k in CELLS), sum(b[k] for k in CELLS))
                for cell, label in (("tp", 1), ("fp", 0)):
                    changed = sum(int("spent_at" in e) - int(e["immediate_admitted"])
                                  for e in ledger if e["fraud"] == label)
                    self.assertEqual(b[cell] - a[cell], changed)
            self.assertEqual(operations(ledger), c["operations"])
            self.assertLessEqual(c["peak_pending"], 4)
            for e in ledger:
                self.assertLessEqual(e["arrival"], e["decision_at"])
                self.assertLessEqual(e["decision_at"], e["deadline"])
                self.assertLessEqual(e["deadline"] - e["arrival"], WAIT_SECONDS)
        self.assertEqual(summarize(cohorts), report["summary"])

    def test_reproduce_last_cohort_from_raw_events(self):
        old, outcomes, _ = isolated_fixture(904, 0)
        actual = evaluate(SEEDS[-1], fit_frozen_model(old, outcomes))
        expected = json.loads(ARTIFACT.read_text())["cohorts"][-1]
        self.assertEqual(actual, expected)
