"""Replay frozen dispatch decisions through one finite-capacity analyst per shift."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path

from shadow_queue import DAY, START, STOP, outcomes_at, scored_cohort
from staffing_replication import SEEDS
from staffing_study import schedule

PROTOCOL = "61ce243eca1d496cfa145ecce8bdc48390512acc"
MINUTES = (0, 60, 180)
POLICIES = ("fixed", "carry")
FIELDS = ("admitted", "on_time", "on_time_fraud", "on_time_false_alarm",
          "on_time_unknown", "late", "in_service_at_close", "waiting_at_close")


def replay(rows, admissions, day, minutes, *, realized_minutes=None):
    """Schedule without labels. An unfinished job occupies the worker until shift close."""
    if minutes < 0:
        raise ValueError("service duration must be nonnegative")
    opens = day * DAY
    closes = opens + DAY
    rows_by_id = {r.id: r for r in rows}
    free_at = opens
    sequence = sorted(admissions, key=lambda key: (admissions[key], -rows_by_id[key].score, key))
    for key in sequence:
        row = rows_by_id[key]
        admitted = admissions[key]
        if not opens <= row.arrival <= row.visible <= admitted <= row.deadline < closes:
            raise ValueError("admission outside shift or decision window")
        start = max(free_at, admitted)
        duration = minutes if realized_minutes is None else realized_minutes[key]
        if duration < 0:
            raise ValueError("realized duration must be nonnegative")
        finish = start + duration * 60
        if start >= closes:
            status = "waiting_at_close"
        elif finish > closes:
            status = "in_service_at_close"
        elif finish > row.deadline:
            status = "late"
        else:
            status = "on_time"
        free_at = finish
        yield dict(id=key, admitted=admitted, deadline=row.deadline, closes=closes,
                   start=start if start < closes else None,
                   finish=finish if finish <= closes else None, status=status)


def evaluate(seed):
    rows, history, digest = scored_cohort(seed)
    days = defaultdict(list)
    for row in rows:
        days[row.arrival // DAY].append(row)
    labels = outcomes_at(rows, history)
    scenarios = {}
    first_miss = None
    for policy in POLICIES:
        totals = {m: dict.fromkeys(FIELDS, 0) for m in MINUTES}
        for day in range(START, STOP):
            admissions = schedule(days[day], day, carry=policy == "carry", urgent=False)
            for minutes, summary in totals.items():
                for event in replay(days[day], admissions, day, minutes):
                    status = event["status"]
                    summary["admitted"] += 1
                    summary[status] += 1
                    if status == "on_time":
                        label = labels.get(event["id"])
                        field = {0: "on_time_false_alarm", 1: "on_time_fraud", None: "on_time_unknown"}[label]
                        summary[field] += 1
                    elif policy == "carry" and minutes == 60 and first_miss is None:
                        first_miss = event
        scenarios[policy] = {str(m): summary for m, summary in totals.items()}
    return dict(seed=seed, attempts=len(rows), mature_frauds=sum(labels.values()),
                fixture_sha256=digest, scenarios=scenarios, first_carry_miss_60min=first_miss)


def run():
    cohorts = [evaluate(seed) for seed in SEEDS]
    pooled = {}
    for policy in POLICIES:
        pooled[policy] = {}
        for minutes in map(str, MINUTES):
            sums = Counter()
            for cohort in cohorts:
                sums.update(cohort["scenarios"][policy][minutes])
            pooled[policy][minutes] = dict(sums)
    any_miss = any(p["60"]["on_time"] < p["60"]["admitted"] for p in pooled.values())
    return dict(protocol=PROTOCOL, cohorts=cohorts, pooled=pooled, model_release="hold",
                next_study="deadline-aware admission" if any_miss else "heterogeneous service durations")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("build/service-replay.json"))
    output = parser.parse_args().output
    report = run()
    output.parent.mkdir(exist_ok=True, parents=True)
    output.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    print("policy minutes admitted on-time-fraud on-time-false-alarm late in-service waiting")
    for policy, scenarios in report["pooled"].items():
        for duration, counts in scenarios.items():
            print(policy, duration, *(counts[k] for k in
                ("admitted", "on_time_fraud", "on_time_false_alarm", "late", "in_service_at_close", "waiting_at_close")))
    print("Next study:", report["next_study"])
