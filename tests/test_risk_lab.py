import unittest

import numpy as np

from risk_lab import BASE, GRAPH, DAY, MATURITY, Authorization, Outcome, bootstrap, features, fixture, split, stats, threshold


class PointInTimeTests(unittest.TestCase):
    def test_future_and_same_timestamp_peers_do_not_change_prefix(self):
        first = [Authorization("first", 1, 1, 10, 5, 0, 100),
                 Authorization("second", 60, 60, 10, 5, 0, 200)]
        appended = [
            Authorization("same", 60, 60, 99, 5, 0, 250),
            Authorization("future", 70, 70, 9, 5, 0, 50_000),
        ]
        base = features(first)
        later = features(appended + first)
        self.assertEqual(base, {r.id: later[r.id] for r in first})
        self.assertEqual(later["second"][len(BASE) + GRAPH.index("device_accounts_7d")], 1)

    def test_sequence_snapshot_excludes_future_and_unavailable_then_includes_stable_order(self):
        rows = [Authorization("late", 10, 80, 10, 5, 0, 300),
                Authorization("available", 20, 20, 10, 5, 0, 200),
                Authorization("first_query", 60, 69, 10, 5, 0, 400),
                Authorization("next_query", 80, 80, 10, 5, 0, 500)]
        seq = {}
        f = features(rows, seq)
        np.testing.assert_allclose([v[0] for v in seq["next_query"] if v[2]], np.log1p([300,200,400])/12)
        self.assertEqual(sum(v[2] for v in seq["first_query"]), 1)
        self.assertEqual(f["first_query"][1], 1)

    def test_delayed_edge_becomes_visible_only_at_its_availability(self):
        rows = [Authorization("d", 2, 61, 9, 5, 0, 100),
                Authorization("q", 60, 60, 10, 5, 0, 100),
                Authorization("r", 61, 61, 11, 5, 0, 100)]
        result = features(rows)
        pos = len(BASE) + GRAPH.index("device_accounts_7d")
        self.assertEqual(result["q"][pos], 0)
        self.assertEqual(result["r"][pos], 2)

    def test_new_account_and_null_device_have_documented_fallback(self):
        f = features([Authorization("n", 60, 60, 10, None, 0, 199)])["n"]
        self.assertEqual(f[1:5], (0, 0, 0, 0))
        self.assertEqual(f[len(BASE):], (1, 0, 0, 0, 0, 0))
        self.assertTrue(np.isfinite(f).all())

    def test_delayed_old_event_outside_window_not_counted(self):
        result = features([Authorization("old", 1, 8*DAY, 9, 5, 0, 10),
                           Authorization("recent", 7 * DAY, 7 * DAY, 10, 5, 0, 15),
                           Authorization("current", 8 * DAY, 8 * DAY, 10, 5, 0, 10)])
        self.assertEqual(result["current"][len(BASE)+2], 1)

    def test_future_outcome_neither_enters_fit_nor_becomes_negative(self):
        a = Authorization("early", 60*DAY, 60*DAY, 10, 5, 0, 100)
        b = Authorization("reserved", 71*DAY, 71*DAY, 10, 5, 0, 100)
        self.assertEqual(split([a, b], [Outcome("early", 1, 101*DAY), Outcome("reserved", 0, 105*DAY)])["train"], [])
        self.assertEqual(split([a], [Outcome("early", 1, 60*DAY + MATURITY)])["train"], [(a, 1)])
        self.assertEqual(split([a], [])["train"], [])

    def test_feature_names_never_include_outcome_or_identifiers(self):
        self.assertFalse(set(BASE + GRAPH) & {"id", "account", "device", "merchant", "label", "available", "burst"})

    def test_fixture_is_deterministic_and_separate(self):
        a, b = fixture(5000, 904)
        self.assertEqual((a, b), fixture(5000, 904))
        self.assertEqual([r.id for r in a], [r.id for r in b])
        self.assertTrue(all(o.available >= z.ts + MATURITY for z, o in zip(a, b)))


class ThresholdTests(unittest.TestCase):
    def test_risk_ties_cannot_breach_cap(self):
        y = np.array([0]*200 + [1, 1])
        score = np.zeros(202)
        score[[0, 1, 200]] = .9
        score[201] = .95
        cut = threshold(y, score)
        m = stats(y, score, cut)
        self.assertEqual((m["tp"], m["fp"]), (1, 0))

    def test_test_fpr_is_observed_and_not_recalibrated(self):
        y = np.array([0]*200 + [1])
        score = np.linspace(0, 1, len(y))
        cut = threshold(y, score)
        self.assertEqual(stats(y, score, cut)["fp"], 1)
        self.assertEqual(stats(y, np.ones(len(y)), cut)["fp"], 200)

    def test_account_bootstrap_reproducible(self):
        y = np.array([0, 0, 1, 1])
        score = np.array([.2, .1, .9, .3])
        accounts = np.array([4, 4, 5, 6])
        r = bootstrap(accounts, y, score, .5, 904)
        self.assertEqual(r, bootstrap(accounts, y, score, .5, 904))
        self.assertEqual(r["unique_accounts"], 3)


if __name__ == "__main__":
    unittest.main()
