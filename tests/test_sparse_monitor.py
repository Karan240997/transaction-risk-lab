import json
from pathlib import Path
import unittest

from sparse_monitor import Counts, critical_alerts, episode_count, monitor, run, simulate


class SparseMonitorTest(unittest.TestCase):
    def test_exact_binomial_gate_and_budget_equality(self):
        self.assertEqual(critical_alerts(3500), 5)
        self.assertEqual(critical_alerts(100), 1)
        self.assertEqual(next(monitor([Counts(2000, 10, 1)])), (False, None))
        history = [Counts(500, 7, 0)] * 6
        self.assertEqual(list(monitor(history + [Counts(500, 7, 5)]))[-1], (True, None))
        self.assertEqual(list(monitor(history + [Counts(500, 8, 4)]))[-1], (True, False))
        self.assertEqual(list(monitor(history + [Counts(500, 8, 5)]))[-1], (True, True))

    def test_only_current_prefix_enters_rules_and_window_rolls_off(self):
        stream = [Counts(500, 10, 5)] + [Counts(500, 10, 0)] * 10
        flags = list(monitor(stream))
        for end in range(len(stream) + 1):
            self.assertEqual(list(monitor(iter(stream[:end]))), flags[:end])
        self.assertEqual([e for _, e in flags[:8]], [None] * 6 + [True, False])
        self.assertEqual(episode_count([None, True, True, False, True, None, True]), 3)

    def test_paired_rng_and_phase_boundaries(self):
        control, shifted = simulate(1101)
        self.assertEqual(control[:14], shifted[:14])
        self.assertEqual(control[28:], shifted[28:])
        for a, b in zip(control, shifted, strict=True):
            self.assertEqual((a.attempts, a.eligible), (b.attempts, b.eligible))
            self.assertLessEqual(a.alerts, b.alerts)
        with self.assertRaises(ValueError):
            Counts(10, 1, 2)

    def test_recorded_replay_and_exposure(self):
        result = run()
        frozen = Path(__file__).resolve().parents[1] / "artifacts" / "sparse-monitor.json"
        self.assertEqual(result, json.loads(frozen.read_text()))
        for rule in result["summary"].values():
            self.assertEqual(rule["detected"] + rule["missed"], 64)
            self.assertEqual(rule["control_exposure_days"], 64 * 42)
        self.assertGreaterEqual(result["summary"]["evidence"]["control_unavailable"], 64 * 6)
