import json
from pathlib import Path
import unittest

from fresh_shift_audit import check_disjoint, evaluate, run
from risk_lab import Authorization, Outcome
from shadow_queue import DAY, LABEL_AS_OF, START, Request


class FreshShiftAuditTest(unittest.TestCase):
    def test_shared_device_rejected_and_missing_device_allowed(self):
        old = Authorization("old", 0, 0, 1, 7, 5, 100)
        fresh = Authorization("new", 0, 0, 2, 7, 6, 100)
        with self.assertRaisesRegex(ValueError, "device"):
            check_disjoint([old], [fresh])
        missing = Authorization("x", 0, 0, 3, None, 9, 100)
        self.assertFalse(any(check_disjoint([old], [missing]).values()))

    def test_label_not_visible_by_as_of_is_rejected(self):
        ts = START * DAY
        request = Request("one", ts, ts, ts + 12 * 3600, .9, False)
        with self.assertRaisesRegex(ValueError, "mature"):
            evaluate([request], {"one": Outcome("one", 1, LABEL_AS_OF * DAY + 1)}, {"one": 1})

    def test_recompute_all_scenarios(self):
        path = Path(__file__).resolve().parents[1] / "artifacts/fresh-shift-audit.json"
        report = run()
        self.assertEqual(report, json.loads(path.read_text()))
        ordinary = report["scenarios"]["ordinary"]
        burst = report["scenarios"]["release_burst"]
        self.assertEqual(ordinary["raw_cutoff"], burst["raw_cutoff"])
        for scenario in report["scenarios"].values():
            raw, served = scenario["raw_cutoff"], scenario["forecast_admissions"]
            self.assertEqual(raw["n"], raw["tp"] + raw["fp"] + raw["tn"] + raw["fn"])
            self.assertEqual(served["selected"], sum(scenario["completion"].values()))
            self.assertEqual(raw["fp"], sum(x["fp"] for x in scenario["raw_by_account"].values()))
