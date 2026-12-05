import unittest
from dataclasses import replace
from shadow_queue import DAY, START, Request, opportunity_times
from staffing_study import schedule


class StaffingTest(unittest.TestCase):
    day = START
    start = START * DAY
    first, second, end = opportunity_times(START,3)

    def case(self, id, visible, deadline, score=.9):
        return Request(id,self.start,visible,deadline,score,False)

    def test_last_second_and_no_borrowing(self):
        a = self.case("a",self.first+1,self.first+1)
        for carry,expected in [(False,{}),(True,{"a":self.first+1})]:
            self.assertEqual(schedule([a],self.day,carry=carry,urgent=True),expected)
        early = self.case("early",self.start,self.first-1)
        self.assertEqual(schedule([early],self.day,carry=True,urgent=True),{})

    def test_deadline_tie_and_duplicate(self):
        a = self.case("a",self.first,self.first,.8)
        b = self.case("b",self.first,self.second)
        self.assertEqual(schedule([b,a,a],self.day,carry=False,urgent=True),{"a":self.first,"b":self.second})
        self.assertEqual(schedule([a,b],self.day,carry=False,urgent=False),{"b":self.first})
        with self.assertRaises(ValueError):
            schedule([a,replace(a,score=.7)],self.day,carry=True,urgent=True)

    def test_two_banked_slots_and_day_boundary(self):
        rows = [self.case(k,self.second+1,self.end) for k in ("b","a","c","d")]
        self.assertEqual(schedule(rows,self.day,carry=True,urgent=True),
                         {"a":self.second+1,"b":self.second+1,"c":self.end})
        late = replace(rows[0],visible=self.end+1)
        self.assertEqual(schedule([late],self.day,carry=True,urgent=True),{})


class FrozenCohortRegression(unittest.TestCase):
    def test_reproduce_all_four_policies(self):
        import json
        from pathlib import Path
        from staffing_study import run

        recorded = Path(__file__).resolve().parents[1] / "artifacts" / "staffing.json"
        self.assertEqual(run(), json.loads(recorded.read_text()))
