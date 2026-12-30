import json
from pathlib import Path
from types import SimpleNamespace
import unittest

from movable_slot_expiry import ARMS, DAY, HOUR, SCORERS, TTL, account, run, trial_clocks


class ClockTests(unittest.TestCase):
    def test_delay_preserves_preferences_and_caps_before_noon(self):
        days = [dict(day=i, movable_hour=h, estimates={"immediate": 9}) for i, h in enumerate((1, 10, 11))]
        original = [(d["day"] * DAY + h * HOUR, 9 if h == d["movable_hour"] else None)
                    for d in days for h in (d["movable_hour"], 12, 18, 24)]
        clocks, changed = trial_clocks(days, original)
        self.assertEqual(changed, 2)
        self.assertEqual(clocks["later"][::4], [(3 * HOUR, 9), (DAY + 11 * HOUR, 9), (2 * DAY + 11 * HOUR, 9)])
        self.assertEqual([s for s in clocks["later"] if s[1] is None], [s for s in original if s[1] is None])

    def test_expiry_availability_and_censoring(self):
        def case(key, time, available):
            return SimpleNamespace(id=key, ts=time, available=available, merchant=1)
        now = TTL + 3
        alerts = [(case("at_expiry", 3, 4), 3), (case("waiting", 4, 5), 2),
                  (case("not_visible", 3, now), 1), (case("late", now, now), 1)]
        labels = {"at_expiry": 1, "waiting": 0, "not_visible": 0, "late": 1}
        record, eligible, served = account(alerts, [(now, None)], labels)
        self.assertEqual(served, {"at_expiry"})
        self.assertEqual(eligible, {"at_expiry", "waiting"})
        self.assertEqual(record["stages"]["expired_without_opportunity"], dict(fraud=0, legitimate=1))
        self.assertEqual(record["stages"]["censored_without_opportunity"], dict(fraud=1, legitimate=0))

    def test_locked_replay_and_conservation(self):
        result = run()
        path = Path(__file__).parents[1] / "artifacts/movable-slot-expiry.json"
        self.assertEqual(result, json.loads(path.read_text()))
        for c in result["cohorts"]:
            for scorer in SCORERS:
                record = c[scorer]
                for arm in ARMS:
                    self.assertEqual(record[arm]["staffed"], 140)
                    for label in record["raw"]:
                        self.assertEqual(sum(x[label] for x in record[arm]["stages"].values()), record["raw"][label])
                for label in record["raw"]:
                    a, b = (record[arm]["stages"] for arm in ARMS)
                    for endpoint, stages in (("opportunity", ("served", "eligible_unserved")), ("review", ("served",))):
                        paired = record["paired"][endpoint]
                        self.assertEqual(sum(b[k][label] - a[k][label] for k in stages),
                                         paired["gained"][label] - paired["lost"][label])
