import json
from pathlib import Path
import unittest

from availability_feedback import idle_admissions, run
from shadow_queue import DAY, START, Request, opportunity_times


class FeedbackTest(unittest.TestCase):
    day = START
    _, tick, _ = opportunity_times(START, 3)

    def case(self, key, score, visible, deadline):
        return Request(key, self.day * DAY, visible, deadline, score, False)

    def test_only_observed_completion_can_trigger_next_start(self):
        start = self.tick + 1
        cases = [self.case(key, score, start, start + 3 * 3600)
                 for key, score in [('first', .95), ('second', .75)]]
        short = idle_admissions(cases, self.day, {'first': 30, 'second': 90})
        long = idle_admissions(cases, self.day, {'first': 90, 'second': 30})
        self.assertEqual(short, {'first': start, 'second': start + 1800})
        self.assertEqual(long, {'first': start, 'second': start + 5400})

    def test_visibility_at_completion_and_forecast_deadline_equality(self):
        start = self.tick + 1
        finish = start + 1800
        cases = [self.case('first', .96, start, start + 3600),
                 self.case('too-late', .98, start, start + 3599),
                 self.case('waiting', .77, start, start + 10800),
                 self.case('new', .91, finish, finish + 3600)]
        self.assertEqual(idle_admissions(cases, self.day, {'first': 30, 'new': 90}),
                         {'first': start, 'new': finish})

    def test_regenerate_scorecard(self):
        path = Path(__file__).resolve().parents[1] / 'artifacts/availability-feedback.json'
        self.assertEqual(run(), json.loads(path.read_text()))
