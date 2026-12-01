from dataclasses import replace
import json
from pathlib import Path
from types import SimpleNamespace
import unittest

from shadow_queue import CUT, DAY, START, STOP, LABEL_AS_OF, Request, dispatch, counts, requests_for, outcomes_at, opportunity_times


class ShadowQueueTests(unittest.TestCase):
    def row(self, name, t=0, visible=None, deadline=DAY-1, score=.8):
        start=START*DAY
        return Request(name,start+t,start+(t if visible is None else visible),start+deadline,score,False)

    def test_visibility_deadline_and_tie_order(self):
        first=opportunity_times(START,3)[0]-START*DAY
        later=self.row("a",0,first+1,first+1,1.)
        x=self.row("X",0,first,first)
        y=self.row("Y",0,first,first)
        chosen,d=dispatch([y,later,x],START,"scheduled_rank")
        self.assertEqual(chosen,{"X":START*DAY+first})
        self.assertEqual(d["expired_before_opportunity"],1)

    def test_late_visibility_expired_and_duplicates(self):
        row=self.row("a",visible=7,deadline=6)
        duplicate=self.row("b")
        for policy in ("threshold","arrival_cap","scheduled_rank"):
            chosen,day=dispatch([row,duplicate,duplicate],START,policy)
            self.assertEqual(list(chosen),["b"])
            self.assertEqual(day["n"],2)
            with self.assertRaisesRegex(ValueError,"conflicting redelivery"):
                dispatch([row,replace(row,score=.99)],START,policy)

    def test_daily_cap_uncapped_comparator_and_no_rollover(self):
        rows=[self.row(str(i)) for i in range(5)]
        self.assertEqual(dispatch(rows,START,"threshold")[1]["over_budget"],2)
        for policy in ("arrival_cap","scheduled_rank"):
            self.assertEqual(len(dispatch(rows,START,policy)[0]),3)
            next_day=[replace(r,arrival=r.arrival+DAY,visible=r.visible+DAY,deadline=r.deadline+DAY) for r in rows]
            self.assertEqual(len(dispatch(next_day,START+1,policy)[0]),4)

    def test_burst_changes_visibility_without_reordering_event_time(self):
        a=self.row("a",10,score=CUT)
        b=self.row("b",8*3600)
        self.assertEqual(list(requests_for("release_burst",[a,b])),[replace(a,visible=START*DAY+8*3600),b])
        self.assertEqual(list(requests_for("ordinary",[a,b])),[a,b])
        self.assertEqual(list(requests_for("cold_start_mix",[replace(a,cold=True)])),[replace(a,cold=True)])

    def test_unknown_labels_preserve_denominator(self):
        a,b,c,d=[self.row(k) for k in 'abcd']
        labels=outcomes_at([a,b,c,d],{'a':SimpleNamespace(label=1,available=LABEL_AS_OF*DAY),
                                         'b':SimpleNamespace(label=0,available=LABEL_AS_OF*DAY+1),
                                         'd':SimpleNamespace(label=0,available=LABEL_AS_OF*DAY)})
        stats=counts([a,b,c,d],set('abd'),labels)
        self.assertEqual((stats['tp'],stats['fp'],stats['unknown'],stats['selected_unknown']),(1,1,2,1))

    def test_artifact_reconciles_all_cohorts_and_capacity(self):
        report=json.loads((Path(__file__).resolve().parents[1]/'artifacts/shadow_queue.json').read_text())
        self.assertEqual(report['model_release'],'hold')
        for policies in report["scenarios"].values():
            denoms=set()
            for policy,item in policies.items():
                totals=item["overall"]
                denoms.add((totals["n"],totals["positives"],totals["negatives"]))
                self.assertEqual(len(item["daily"]),STOP-START)
                self.assertEqual(totals["n"],sum(d["n"] for d in item["daily"]))
                self.assertEqual(totals["selected"],sum(d["selected"] for d in item["daily"]))
                for key in ("tp","fp","tn","fn","unknown","selected"):
                    self.assertEqual(totals[key],sum(s[key] for s in item["by_account"].values()))
                if policy != "threshold":
                    self.assertEqual(item["days_over_budget"],0)
            self.assertEqual(len(denoms),1)
