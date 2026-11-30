"""Independent, deliberately slow reference for point-in-time feature snapshots."""
import math
import random
import unittest

import numpy as np

from risk_lab import Authorization, DAY, features


def reference(rows, current):
    """Recompute from source, with no queues, heaps or state shared with the optimized path."""
    visible = [r for r in rows if r.ts < current.ts and r.available <= current.ts]
    account = [r for r in visible if r.account == current.account]
    device = [r for r in visible if current.device is not None and r.device == current.device]
    within_hour = [r for r in account if current.ts - r.ts <= 3600]
    within_week = [r for r in account if current.ts - r.ts <= 7 * DAY]
    devices = {r.device for r in within_week if r.device is not None}
    neighbors = {r.account for r in device if current.ts - r.ts <= 7 * DAY}
    phase = 2 * math.pi * (current.ts % DAY) / DAY
    vector = (
        math.log1p(current.amount), len(within_hour),
        math.log1p(sum(r.amount for r in within_hour)), int(bool(account)),
        min(365, (current.ts - min(r.ts for r in account)) / DAY) if account else 0,
        math.sin(phase), math.cos(phase), int(current.device is None),
        int(bool(neighbors)), len(neighbors), len(devices),
        int(current.device in devices), sum(current.ts - r.ts <= 3600 for r in device),
    )
    latest = sorted(within_week, key=lambda r: (r.ts, r.id))[-8:]
    seq = [(0., 0., 0.)] * (8 - len(latest))
    seq += [(math.log1p(r.amount) / 12, math.log1p((current.ts-r.ts) / 3600) / 6, 1.)
            for r in latest]
    return vector, seq


class SnapshotOracleTests(unittest.TestCase):
    def assert_matches_oracle(self, rows):
        sequences = {}
        vectors = features(rows, sequences)
        for row in rows:
            with self.subTest(id=row.id):
                vector, sequence = reference(rows, row)
                np.testing.assert_allclose(vectors[row.id], vector, rtol=0., atol=1e-12)
                np.testing.assert_allclose(sequences[row.id], sequence, rtol=0., atol=1e-12)

    def test_disordered_tied_and_delayed_authorizations(self):
        rng = random.Random(20261130)
        rows = []
        for i in range(384):
            ts = rng.randrange(9 * 24) * 3600
            rows.append(Authorization(
                f"a{i:04}", ts, ts + rng.choice([0, 0, 1, 3600, 8 * DAY]),
                rng.randrange(5), rng.choice([None, 1, 2, 3]), 0, rng.randrange(1, 10000),
            ))
        rng.shuffle(rows)
        self.assert_matches_oracle(rows)

    def test_window_edges_and_history_arrival_edges(self):
        t = 9 * DAY
        rows = [
            Authorization("week_outside", t-7*DAY-1, t-7*DAY-1, 1, 7, 0, 11),
            Authorization("week_exact", t-7*DAY, t-7*DAY, 1, 8, 0, 13),
            Authorization("hour_outside", t-3601, t-3601, 1, 9, 0, 17),
            Authorization("hour_exact", t-3600, t-3600, 1, 9, 0, 19),
            Authorization("arrival_exact", t-200, t, 2, 9, 0, 21),
            Authorization("arrival_after", t-199, t+1, 3, 9, 0, 23),
            Authorization("time_tie", t, t, 4, 9, 0, 29),
            Authorization("probe", t, t+1, 1, 9, 0, 31),
        ]
        self.assert_matches_oracle(list(reversed(rows)))
        probe = features(rows)["probe"]
        self.assertEqual(probe[1], 1)
        self.assertEqual(probe[9:13], (2, 2, 1, 2))


if __name__ == "__main__":
    unittest.main()
