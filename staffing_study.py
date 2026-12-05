"""Run the prospectively specified deadline and staffing experiment on seed 907."""
import argparse
from collections import defaultdict
import json
from pathlib import Path

from shadow_queue import (CUT, DAY, START, STOP, counts, dispatch, opportunity_times,
                          outcomes_at, scored_cohort)

PROTOCOL = "15db1c3350f2341eb11745d6c0df596a606ddbd2"


def schedule(rows, day, *, carry, urgent, service_minutes=None):
    """Return decision times. Only visibility, score and deadline affect ordering."""
    if service_minutes is not None and service_minutes < 0:
        raise ValueError("service duration must be nonnegative")
    free_at = day * DAY
    visible = defaultdict(list)
    seen = {}
    for row in rows:
        if row.arrival // DAY != day or row.visible < row.arrival or not row.arrival <= row.deadline < (day + 1) * DAY:
            raise ValueError("invalid case timing")
        if row.id in seen:
            if seen[row.id] != row:
                raise ValueError("conflicting redelivery")
            continue
        seen[row.id] = row
        if row.score >= CUT and row.visible <= row.deadline:
            visible[row.visible].append(row)

    ticks = set(opportunity_times(day, 3 + (day - START) % 2))
    pending = {}
    selected = {}
    credit = 0
    def priority(row):
        return (row.deadline if urgent else 0, -row.score, row.visible, row.id)

    for now in sorted(ticks | visible.keys()):
        pending.update((r.id, r) for r in visible[now])
        credit += int(now in ticks)
        if credit:
            live = sorted((r for r in pending.values() if r.deadline >= now), key=priority)
            if service_minutes is None:
                winners = live[:credit]
            else:
                start = max(now, free_at)
                duration = service_minutes * 60
                winners = []
                for row in live:
                    # An equal-score addition may precede a chosen case in FIFO replay.
                    trial = sorted([*winners, row], key=lambda case: (-case.score, case.id))
                    if all(start + slot * duration <= case.deadline
                           for slot, case in enumerate(trial, 1)):
                        winners = trial
                        if len(winners) == credit:
                            break
                free_at = start + len(winners) * duration
            for winner in winners:
                selected[winner.id] = now
                del pending[winner.id]
                credit -= 1
        if not carry:
            credit = 0
    return selected


def run():
    rows, by_id, digest = scored_cohort(907)
    days = defaultdict(list)
    for row in rows:
        days[row.arrival // DAY].append(row)
    labels = outcomes_at(rows, by_id)
    baseline = {}
    report = {}
    for carry, urgent in ((False, False), (False, True), (True, False), (True, True)):
        name = ("carry" if carry else "fixed") + ("_deadline" if urgent else "_score")
        selected = {}
        daily = []
        for day in range(START, STOP):
            choices = schedule(days[day], day, carry=carry, urgent=urgent)
            if not carry and not urgent and choices != dispatch(days[day], day, "scheduled_rank")[0]:
                raise AssertionError("fixed score diverged from experiment 003 scheduler")
            selected.update(choices)
            budget = 3 + (day - START) % 2
            daily.append(dict(day=day, budget=budget, used=len(choices), unused=budget-len(choices)))
        if name == "fixed_score":
            baseline = selected
        first = next((dict(id=r.id, visible=r.visible, deadline=r.deadline,
                           fixed_dispatch=baseline.get(r.id), policy_dispatch=selected.get(r.id))
                      for r in sorted(rows, key=lambda r: (r.arrival,r.id))
                      if baseline.get(r.id) != selected.get(r.id)), None)
        report[name] = dict(overall=counts(rows,set(selected),labels), daily=daily,
                            over_budget_days=sum(x["used"] > x["budget"] for x in daily),
                            unused_slots=sum(x["unused"] for x in daily), first_change=first)
    return dict(seed=907, protocol=PROTOCOL, fixture_sha256=digest, threshold=CUT,
                model_release="hold", policies=report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("build/staffing.json"))
    args = parser.parse_args()
    result = run()
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,indent=2,allow_nan=False)+"\n")
    for name, policy in result["policies"].items():
        print(name, policy["overall"], "unused slots", policy["unused_slots"])
