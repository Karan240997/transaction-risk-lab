import json
from pathlib import Path
import unittest

from chronological_cap import AMOUNT_CUTOFF, POLICIES, SEEDS, admit, evaluate, summarize, summarize_admissions
from reassess import isolated_fixture
from shadow_queue import CUT, Request, fit_frozen_model

ARTIFACT = Path(__file__).resolve().parents[1] / "artifacts" / "chronological-cap.json"


class ChronologicalCapTest(unittest.TestCase):
    def test_credit_boundaries_ties_graph_hits_and_prefix_invariance(self):
        eligible = {1, 1999, 2000, 2001, 4000, 4001, 4002, 6000, 8000, 8001}
        rows = [Request(f"id{i:05d}", i // 3, i // 3, i // 3, CUT if i == 4000 else 0,
                        i in eligible and i != 4001) for i in range(1, 8002)]
        amounts = {r.id: AMOUNT_CUTOFF + 1 for r in rows}
        amounts["id04002"] = AMOUNT_CUTOFF
        graph, log = admit(iter(rows), amounts)
        self.assertEqual(graph, {"id04000"})
        self.assertEqual([(e["ordinal"], e["decision"]) for e in log], [
            (1, "before_first_credit"), (1999, "before_first_credit"), (2000, "admitted"),
            (2001, "credits_spent"), (6000, "admitted"), (8000, "admitted"), (8001, "admitted")])
        for end in (1, 1999, 2000, 2001, 4000, 7999):
            _, prefix = admit(iter(rows[:end]), amounts)
            self.assertEqual(prefix, [e for e in log if e["ordinal"] <= end])

    def test_only_earlier_accepted_legitimate_alerts_count_once(self):
        entries = [(1800, "before_first_credit", 1), (2000, "admitted", 0),
                   (2300, "credits_spent", 1), (2500, "credits_spent", 1),
                   (4100, "admitted", 0), (6010, "admitted", 1)]
        log = [dict(ordinal=i, decision=decision, fraud=label) for i, decision, label in entries]
        result = summarize_admissions(log, 8000)
        self.assertEqual((result["early_legitimate_before_later_denied_fraud"],
                          result["unused_credits"], result["cap_violations"]), (1, 1, 0))

    def test_frozen_ledger_reconciles_all_policies(self):
        report = json.loads(ARTIFACT.read_text())
        cohorts = report["cohorts"]
        self.assertEqual([c["seed"] for c in cohorts], list(SEEDS))
        self.assertEqual(len({c["fixture_sha256"] for c in cohorts}), len(SEEDS))
        for c in cohorts:
            log = c["opportunities"]
            self.assertEqual(len({e["id"] for e in log}), len(log))
            ordinals = [e["ordinal"] for e in log]
            self.assertEqual(sorted(set(ordinals)), ordinals)
            used = 0
            for e in log:
                can_spend = used < e["ordinal"] // 2000
                self.assertEqual(e["decision"] == "admitted", can_spend)
                used += int(can_spend)
            for policy in POLICIES:
                extra = [e for e in log if policy == "uncapped" or
                         (policy == "capped" and e["decision"] == "admitted")]
                for group in ("overall", "cold"):
                    base = c["policies"]["graph"][group]
                    current = c["policies"][policy][group]
                    self.assertEqual(sum(current.values()), sum(base.values()))
                    for cell, label in (("tp", 1), ("fp", 0)):
                        self.assertEqual(current[cell] - base[cell], sum(e["fraud"] == label for e in extra))
            self.assertEqual(c["admission_totals"], summarize_admissions(log, 17_500))
        self.assertEqual(report["summary"], summarize(cohorts))

    def test_regenerate_first_disjoint_cohort(self):
        old, outcomes, _ = isolated_fixture(904, 0)
        model = fit_frozen_model(old, outcomes)
        fixture = json.loads(ARTIFACT.read_text())["cohorts"][0]
        self.assertEqual(evaluate(SEEDS[0], model), fixture)
