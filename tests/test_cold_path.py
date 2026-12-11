import json
from pathlib import Path
import unittest

from cold_path import (ADMITTED, CLASSES, SOURCES, TERMINALS, group_device, load_source, partition,
                       raw_device_support, reason, sum_rows, upstream)
from reassess import isolated_fixture
from shadow_queue import fit_frozen_model

ARTIFACT = Path(__file__).resolve().parents[1] / "artifacts/cold-path.json"


class ColdPathTest(unittest.TestCase):
    def test_preserve_graph_hits_and_residuals_from_aggregate_source(self):
        c = {"graph": {"cold": {"tp": 2, "fp": 1}}, "fallback": {"cold": {"tp": 3, "fp": 4, "tn": 9, "fn": 6}}}
        p = partition(c, "uncapped")
        self.assertEqual(upstream(p["fraud"]), {"graph_hit": 2, "amount_eligible": 1, "amount_ineligible": 6})
        self.assertEqual(upstream(p["legitimate"]), {"graph_hit": 1, "amount_eligible": 3, "amount_ineligible": 9})
        c["graph"]["cold"]["tp"] = 4
        with self.assertRaises(ValueError):
            partition(c, "uncapped")

    def test_paired_terminal_reasons_and_device_missingness(self):
        denied = {"immediate_admitted": False, "ordinal": 1999, "reason": "admitted_from_queue"}
        self.assertEqual(reason(denied, "immediate"), "before_first_credit")
        self.assertEqual(reason(denied, "deferred"), "admitted_from_queue")
        self.assertEqual(reason(dict(denied, ordinal=2000), "immediate"), "credits_spent")
        self.assertEqual(reason(dict(denied, reason="overflow"), "deferred"), "overflow")
        self.assertEqual(group_device(False, False), "present_no_visible_link")
        self.assertEqual(group_device(True, False), "missing_device")
        self.assertEqual(group_device(False, True), "present_visible_link")
        with self.assertRaises(ValueError):
            group_device(True, True)

    def test_each_terminal_partition_matches_frozen_confusion_counts(self):
        report = json.loads(ARTIFACT.read_text())
        population, devices, seen_seeds = [], [], set()
        for study, (digest, _) in SOURCES.items():
            result = report["studies"][study]
            self.assertEqual(digest, result["source_sha256"])
            source = load_source(study)
            self.assertEqual([v["seed"] for v in result["cohorts"]], [c["seed"] for c in source])
            for row, c in zip(result["cohorts"], source, strict=True):
                self.assertNotIn(row["seed"], seen_seeds)
                seen_seeds.add(row["seed"])
                self.assertEqual(row["fixture_sha256"], c["fixture_sha256"])
                for policy, paths in row["paths"].items():
                    cells = (c["fallback"] if policy == "uncapped" else c["policies"][policy])["cold"]
                    for name, hit, miss in (("fraud", "tp", "fn"), ("legitimate", "fp", "tn")):
                        v = paths[name]
                        self.assertTrue(all(x >= 0 for x in v.values()))
                        self.assertEqual(sum(v.values()), cells[hit] + cells[miss])
                        self.assertEqual(v["graph_hit"] + sum(v[k] for k in ADMITTED), cells[hit])
                        self.assertEqual(set(v), {"graph_hit", "amount_ineligible", *TERMINALS})
                primary = next(iter(row["paths"].values()))
                population.append({k: upstream(primary[k]) for k in CLASSES})
                if "device_support" in row:
                    devices.append(row["device_support"])
                    for k in CLASSES:
                        self.assertEqual(sum(devices[-1][k].values()), primary[k]["amount_ineligible"])
        self.assertEqual((len(seen_seeds), len(devices)), (72, 24))
        self.assertEqual((sum_rows(population), sum_rows(devices)), (report["upstream"], report["device_support"]))

    def test_rebuild_endpoint_signal_support_with_real_point_in_time_features(self):
        c = load_source("deferred-reviews")[-1]
        old, outcomes, _ = isolated_fixture(904, 0)
        support = raw_device_support(c, fit_frozen_model(old, outcomes), partition(c, "immediate"))
        expected = json.loads(ARTIFACT.read_text())["studies"]["deferred-reviews"]["cohorts"][-1]
        self.assertEqual(expected["device_support"], support)
