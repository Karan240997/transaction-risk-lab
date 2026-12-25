import json
from pathlib import Path
import unittest

from merchant_rotation import DAY, infer_merchant, run, swap_merchants
from risk_lab import Authorization


class RotationTests(unittest.TestCase):
    @staticmethod
    def row(key, merchant, ts, available):
        return Authorization(key, ts, available, 1, 1, merchant, 100)

    def test_visible_completed_days_only_and_smallest_id_tie(self):
        mid = 10 * DAY
        rows = [self.row("a", 8, mid-3*DAY, mid-1), self.row("b", 2, mid-1, mid-1),
                self.row("c", 8, mid-1, mid), self.row("d", 8, mid-3*DAY-1, mid-2),
                self.row("e", 8, mid, mid)]
        self.assertEqual(infer_merchant(rows, mid), 2)
        self.assertIsNone(infer_merchant(rows[2:], mid))

    def test_identity_rotation_preserves_times_and_nonparticipants(self):
        rows = [self.row(str(i), m, ts, ts+2) for i, (m, ts) in enumerate(
            [(1, 9), (1, 10), (2, 10), (3, 11)])]
        changed = swap_merchants(rows, 1, 2, 10)
        self.assertEqual([r.merchant for r in changed], [1, 2, 1, 3])
        self.assertEqual([(r.id, r.ts, r.available) for r in changed],
                         [(r.id, r.ts, r.available) for r in rows])

    def test_frozen_scorecard(self):
        expected = Path(__file__).parents[1] / "artifacts/merchant-rotation.json"
        self.assertEqual(run(), json.loads(expected.read_text()))
