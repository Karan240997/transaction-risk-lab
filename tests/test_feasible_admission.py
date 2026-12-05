import json
from pathlib import Path
import unittest

from feasible_admission import run
from shadow_queue import DAY, START, Request, opportunity_times
from staffing_study import schedule


class FeasibleAdmissionTest(unittest.TestCase):
    opens = START * DAY
    first, second, last = opportunity_times(START, 3)

    def row(self, key, visible, deadline, score):
        return Request(key, self.opens, visible, deadline, score, False)

    def choices(self, rows, duration=1):
        return schedule(rows, START, carry=True, urgent=False, service_minutes=duration)

    def test_exact_deadline_and_credit_preserved_after_rejection(self):
        rows = [self.row("urgent", self.first, self.first+59, .99),
                self.row("later", self.first+1, self.first+61, .75)]
        self.assertEqual(self.choices(rows), {"later": self.first+1})
        self.assertEqual(self.choices(rows[:1]), {})

    def test_two_banked_slots_must_fit_fifo_workload(self):
        tick = self.second+1
        rows = [self.row("z", tick, tick+60, .9), self.row("a", tick, tick+119, .8)]
        self.assertEqual(self.choices(rows), {"z": tick})
        rows[1] = self.row("a", tick, tick+120, .8)
        self.assertEqual(self.choices(rows), {"z": tick, "a": tick})

    def test_tied_scores_use_visibility_for_admission_and_id_within_batch(self):
        earlier = self.row("z", self.first-2, self.first+60, .9)
        later = self.row("a", self.first-1, self.first+60, .9)
        self.assertEqual(self.choices([later, earlier]), {"z": self.first})
        tick = self.second+1
        tied = [self.row("z", tick, tick+60, .9), self.row("a", tick, tick+60, .9)]
        for order in (tied, list(reversed(tied))):
            self.assertEqual(self.choices(order), {"a": tick})

    def test_no_post_cutoff_work(self):
        self.assertEqual(self.choices([self.row("last", self.last, self.last, .99)]), {})

    def test_regenerate_scorecard_and_frozen_control(self):
        folder = Path(__file__).resolve().parents[1] / "artifacts"
        result = run()
        self.assertEqual(result, json.loads((folder / "feasible-admission.json").read_text()))
        frozen = json.loads((folder / "service-replay.json").read_text())
        for new, old in zip(result["cohorts"], frozen["cohorts"], strict=True):
            self.assertEqual(new["fixture_sha256"], old["fixture_sha256"])
            for minutes, scenario in new["scenarios"].items():
                for key, value in scenario["control"].items():
                    if key != "unused_slots":
                        self.assertEqual(value, old["scenarios"]["carry"][minutes][key])
