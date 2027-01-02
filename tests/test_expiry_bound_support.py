import json
from pathlib import Path
from types import SimpleNamespace
import unittest

from expiry_bound_support import TTL, WINDOW_SECONDS, run, summarize


class BoundSupportTests(unittest.TestCase):
    def test_exact_boundary_rank_and_shared_slot_denominators(self):
        now = 2 * TTL
        rows = {str(i): SimpleNamespace(id=str(i), ts=now - TTL + left)
                for i, left in enumerate((4000, WINDOW_SECONDS, WINDOW_SECONDS, 0))}
        trace = [dict(time=now, eligible=list(rows), winner="1"), dict(time=now, eligible=[], winner=None),
                 dict(time=now, eligible=["0", "1"], winner="1")]
        result = summarize(trace, rows)
        self.assertEqual((result["staffed"], result["contested"], result["appearances"], result["unique_eligible"]),
                         (3, 2, 6, 4))
        self.assertEqual(result["candidate_appearances"]["second_third"]["within_hour"], 3)
        self.assertEqual(result["changed_without_rank_bound"], 1)
        self.assertEqual(result["changed_without_window"], 0)
        result = summarize([dict(time=now-100, eligible=["0", "1"], winner="0")], rows)
        self.assertEqual(result["changed_without_window"], 1)

    def test_locked_artifact_and_band_partition(self):
        result = run()
        expected = Path(__file__).parents[1] / "artifacts/expiry-bound-support.json"
        self.assertEqual(result, json.loads(expected.read_text()))
        for record in result["pooled"].values():
            self.assertEqual(record["staffed"], 560)
            self.assertEqual(sum(sum(band.values()) for band in record["candidate_appearances"].values()),
                             record["appearances"])
            self.assertLessEqual(max(record["changed_without_rank_bound"], record["changed_without_window"]),
                                 record["contested"])
