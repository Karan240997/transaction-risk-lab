import json
from pathlib import Path
import unittest

from late_close import Close, Counts, control_pages, delay, generate, replay, run
from sparse_monitor import monitor


class LateCloseTest(unittest.TestCase):
    def test_missing_feed_then_low_exposure_and_drain(self):
        days = [Counts(500, 7, 0)] * 8
        result = replay(days, {7: 2, 8: 1})
        self.assertEqual(result["evidence"][5], Close(6, "warmup", "warmup", 6))
        for source in (7, 8):
            self.assertEqual(result["evidence"][source-1], Close(source, "incomplete", "low_exposure", 9))
            self.assertEqual(result["daily"][source-1], Close(source, "incomplete", "clear", 9))
        with self.assertRaises(ValueError):
            replay(days, {8: -1})

    def test_prefix_visibility_and_final_parity_with_original_monitor(self):
        control, shifted = generate(1180)
        self.assertEqual(control[:14], shifted[:14])
        self.assertEqual(control[28:], shifted[28:])
        schedule = {4: 5, 5: 3, 10: 2, 13: 12}
        result = replay(shifted, schedule)
        for index, rule in enumerate(("daily", "evidence")):
            for c, flags in zip(result[rule], monitor(shifted), strict=True):
                original = flags[index]
                self.assertEqual(c.final == "flag", original is True)
                if original is None:
                    self.assertIn(c.final, ("warmup", "low_exposure"))
                target = c.source_day
                required = range(target, target+1) if rule == "daily" else range(max(1, target-6), target+1)
                ready = max(d + schedule.get(d, 0) for d in required)
                expected = target if c.final == "warmup" else max(target, ready)
                self.assertEqual(c.release_day, expected)
                self.assertEqual(c.initial == "incomplete", expected > target)

    def test_pages_collide_and_detection_cannot_backdate(self):
        closes = [Close(14, "incomplete", "flag", 15), Close(15, "incomplete", "flag", 18),
                  Close(16, "incomplete", "flag", 18), Close(28, "incomplete", "flag", 29)]
        self.assertEqual(control_pages(closes, 43), (3, 3))
        self.assertEqual(delay(closes), 4)
        self.assertIsNone(delay([closes[0], closes[-1]]))

    def test_full_artifact_regenerates(self):
        fixture = Path(__file__).resolve().parents[1] / "artifacts" / "late-close.json"
        self.assertEqual(json.dumps(run(), separators=(",", ":")) + "\n", fixture.read_text())
