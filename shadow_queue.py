"""Model-backed prospective daily review replay for the prespecified experiment 003."""
from collections import defaultdict
from dataclasses import dataclass, replace
from hashlib import sha256
import argparse
import json
from pathlib import Path

import numpy as np

from reassess import fit_graph, isolated_fixture, view
from risk_lab import DAY, MATURITY, features, split

START, STOP, LABEL_AS_OF = 665, 700, 735
CUT = 0.5834505558013917
PROTOCOL = "c6bb40bef8941f8b417905495077416b404d1302"
SCENARIOS = ("ordinary", "release_burst", "cold_start_mix")
POLICIES = ("threshold", "arrival_cap", "scheduled_rank")


@dataclass(frozen=True)
class Request:
    id: str
    arrival: int
    visible: int
    deadline: int
    score: float
    cold: bool


def requests_for(scenario, requests):
    if scenario not in SCENARIOS:
        raise ValueError("unknown scenario")
    for row in requests:
        day_start = row.arrival // DAY * DAY
        index = day_start // DAY - START
        if scenario == "cold_start_mix" and not row.cold and sha256(row.id.encode()).digest()[0] % 3:
            continue
        if scenario == "release_burst" and index % 5 == 0 and row.arrival < day_start + 8*3600:
            yield replace(row, visible=day_start+8*3600)
        else:
            yield row


def opportunity_times(day, cap):
    return [day*DAY + k*DAY//cap - 1 for k in range(1, cap+1)]


def dispatch(rows, day, policy):
    """Return immutable day-level shadow decisions, without receiving any labels."""
    if policy not in POLICIES:
        raise ValueError("unknown policy")
    budget = 3 + ((day-START) % 2)
    by_id = {}
    for row in rows:
        if row.arrival//DAY != day or row.visible < row.arrival or row.deadline<row.arrival or row.deadline//DAY!=day:
            raise ValueError("request outside daily decision contract")
        if row.id in by_id and by_id[row.id] != row:
            raise ValueError("conflicting redelivery")
        by_id[row.id] = row
    eligible = [r for r in by_id.values() if r.score >= CUT]
    selected = {}
    if policy == "scheduled_rank":
        ticks = opportunity_times(day, budget)
        for ts in ticks:
            candidates = [r for r in eligible if r.id not in selected and r.visible<=ts<=r.deadline]
            if candidates:
                winner = min(candidates, key=lambda r: (-r.score,r.visible,r.id))
                selected[winner.id] = ts
        expired_before_opportunity = sum(not any(r.visible<=t<=r.deadline for t in ticks) for r in eligible)
    else:
        ordered = sorted((r for r in eligible if r.visible<=r.deadline), key=lambda r: (r.visible,r.id))
        if policy == "arrival_cap":
            ordered=ordered[:budget]
        selected = {r.id:r.visible for r in ordered}
        expired_before_opportunity=sum(r.visible>r.deadline for r in eligible)
    return selected, {"day":day,"n":len(by_id),"capacity":budget,"eligible":len(eligible),"selected":len(selected),
                      "over_budget":max(0,len(selected)-budget),
                      "eligible_unselected_at_close":len(eligible)-len(selected),
                      "expired_before_opportunity":expired_before_opportunity}


def outcomes_at(rows, by_id):
    return {r.id:by_id[r.id].label for r in rows if r.id in by_id
            and by_id[r.id].available<=LABEL_AS_OF*DAY and r.arrival+MATURITY<=LABEL_AS_OF*DAY}


def counts(rows, selected, labels):
    positives = {k for k,v in labels.items() if v==1}
    negatives = {k for k,v in labels.items() if v==0}
    ids = {r.id for r in rows}
    tp = len(selected & ids & positives)
    fp = len(selected & ids & negatives)
    pos = len(positives & ids)
    neg = len(negatives & ids)
    return dict(n=len(ids),positives=pos,negatives=neg,unknown=len(ids)-pos-neg,selected=len(selected&ids),
                tp=tp,fp=fp,tn=neg-fp,fn=pos-tp,selected_unknown=len((selected & ids) - labels.keys()),
                fpr=fp/neg if neg else None,recall=tp/pos if pos else None,
                alerts_per_10000=10000*len(selected&ids)/len(ids) if ids else None)


def evaluate_scenario(rows, by_id):
    days = defaultdict(list)
    for r in rows:
        days[r.arrival//DAY].append(r)
    results, decisions = {}, {}
    for policy in POLICIES:
        selected, daily = {}, []
        for day in range(START,STOP):
            take, daily_row = dispatch(days[day], day, policy)
            selected.update(take)
            daily.append(daily_row)
        decisions[policy] = selected
        labels = outcomes_at(rows,by_id)
        selected_ids = set(selected)
        results[policy] = {"overall":counts(rows,selected_ids,labels),"days_over_budget":sum(d["over_budget"]>0 for d in daily),
            "daily":daily,"by_account":{name:counts([r for r in rows if r.cold==cold],selected_ids,labels)
                                     for name,cold in (("cold_start",True),("established",False))}}
    return results, decisions


def fit_frozen_model(old, old_labels):
    train_rows = split([a for a in old if a.ts<70*DAY],old_labels)["train"]
    train_features = features([a for a in old if a.ts<70*DAY])
    x,y = view(train_rows,train_features)
    return fit_graph(x,y)


def score_requests(fresh, predict, *, start_day=START, stop_day=STOP):
    fresh_features = features(fresh)
    test = [a for a in fresh if start_day*DAY<=a.ts<stop_day*DAY]
    x = np.asarray([fresh_features[a.id] for a in test],dtype=np.float32)
    scores = predict(x)
    rows = [Request(a.id,a.ts,a.ts,min(a.ts+12*3600,(1+a.ts//DAY)*DAY-1),float(score),not bool(v[3]))
            for a,v,score in zip(test,x,scores,strict=True)]
    return rows


def scored_cohort(seed):
    """Score the ordinary evaluation days with the frozen experiment 003 model."""
    old, old_labels, _ = isolated_fixture(904,0)
    predict = fit_frozen_model(old, old_labels)
    fresh, outcomes, digest = isolated_fixture(seed,500)
    return score_requests(fresh, predict), {o.id:o for o in outcomes}, digest


def run():
    rows, by_id, digest = scored_cohort(906)
    report, schedules = {}, {}
    for name in SCENARIOS:
        report[name],schedules[name] = evaluate_scenario(list(requests_for(name,rows)),by_id)
    changed = []
    burst = list(requests_for("release_burst",rows))
    for row in burst:
        a = schedules["ordinary"]["scheduled_rank"].get(row.id)
        b = schedules["release_burst"]["scheduled_rank"].get(row.id)
        if a != b:
            changed.append({"id":row.id,"score":row.score,"day":row.arrival//DAY,
                     "arrival":row.arrival,"burst_visible":row.visible,"deadline":row.deadline,
                     "ordinary_dispatch":a,"burst_dispatch":b})
    return {"experiment":3,"protocol_commit":PROTOCOL,"seed":906,"fixture_sha256":digest,
            "threshold":CUT,"label_as_of_day":LABEL_AS_OF,"model_release":"hold","scenarios":report,
            "burst_schedule_differences":len(changed),"first_burst_difference":changed[0] if changed else None}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,default=Path("build/shadow_queue.json"))
    args=parser.parse_args()
    result=run()
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,indent=2,allow_nan=False)+"\n")
    for name,policies in result["scenarios"].items():
        print(name,[(k,v["overall"]["n"],v["overall"]["selected"],v["overall"]["tp"],
                     v["days_over_budget"]) for k,v in policies.items()])
    print("Burst changes:",result["burst_schedule_differences"])
