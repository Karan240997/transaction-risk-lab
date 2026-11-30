from dataclasses import replace
import unittest

from review_replay import Attempt, FINAL_LABELS, ROWS, evaluate, replay


class ReviewReplayTests(unittest.TestCase):
    def test_all_policy_results_from_same_fixture(self):
        expected = {
            "threshold_only": ("HABCDEF", 4, 3),
            "chronological_cap": ("HAB", 1, 2),
            "timed": ("DEF", 3, 0),
            "hindsight": ("HDE", 3, 0),
        }
        for policy, (ids, positives, negatives) in expected.items():
            with self.subTest(policy=policy):
                actual = replay(ROWS, policy)
                self.assertEqual(actual["selected"], list(ids))
                self.assertEqual(evaluate(actual, FINAL_LABELS), {
                    "labeled_positive": positives, "labeled_negative": negatives,
                    "label_unavailable": 0,
                })
                self.assertEqual(actual["online"], policy != "hindsight")

    def test_inclusive_deadline_and_hidden_score(self):
        just_late = tuple(replace(r, visible=5) if r.id == "D" else r for r in ROWS)
        timely = replay(ROWS, "timed")
        delayed = replay(just_late, "timed")
        self.assertEqual(delayed["selected"], list("CEF"))
        self.assertEqual(timely["trace"][0]["reasons"]["D"], "selected")
        self.assertEqual(delayed["trace"][0]["reasons"]["D"], "score_not_visible")
        self.assertEqual(delayed["trace"][1]["reasons"]["D"], "expired")
        self.assertNotIn("E", delayed["trace"][0]["reasons"])

    def test_exact_delivery_idempotency_and_conflicting_duplicates(self):
        self.assertEqual(replay(ROWS, "timed"), replay(tuple(reversed(ROWS)) + (ROWS[4],), "timed"))
        with self.assertRaisesRegex(ValueError, "conflicting duplicate"):
            replay(ROWS + (replace(ROWS[4], score=97),), "timed")

    def test_ties_capacity_and_day_validation(self):
        rows = (Attempt("first", 0, 0, 66, 9, 1), Attempt("second", 0, 0, 66, 9, 2))
        result = replay(rows[::-1], "timed", ticks=(4, 6), capacity=1)
        self.assertEqual(result["selected"], ["first"])
        self.assertEqual(result["trace"][1]["reasons"]["second"], "capacity_exhausted")
        for ticks in ((4, 4), (6, 4), (1440,)):
            with self.assertRaises(ValueError):
                replay(rows, "timed", ticks=ticks)

    def test_unavailable_labels_are_not_negatives(self):
        result = replay(ROWS, "timed")
        self.assertEqual(evaluate(result, {"E": 1, "F": 0}), {
            "labeled_positive": 1, "labeled_negative": 1, "label_unavailable": 1,
        })
