"""Evaluate completion-aware admission against the locked carryover policy."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path

from service_replay import MINUTES, replay
from shadow_queue import DAY, START, STOP, outcomes_at, scored_cohort
from staffing_replication import SEEDS
from staffing_study import schedule

PROTOCOL = "f8afc669c44151914706e89277ee4de94203b1b7"
METRICS = ("admitted", "on_time_fraud", "on_time_false_alarm", "on_time_unknown",
           "late", "in_service_at_close", "waiting_at_close", "unused_slots")


def evaluate(seed):
    rows, history, digest = scored_cohort(seed)
    days = defaultdict(list)
    for row in rows:
        days[row.arrival // DAY].append(row)
    labels = outcomes_at(rows, history)
    scenarios = {}
    for minutes in MINUTES:
        totals = {policy: Counter(dict.fromkeys(METRICS, 0)) for policy in ("control", "candidate")}
        gained, lost = [], []
        for day in range(START, STOP):
            budget = 3 + (day - START) % 2
            control = schedule(days[day], day, carry=True, urgent=False)
            candidate = schedule(days[day], day, carry=True, urgent=False, service_minutes=minutes)
            if minutes == 0 and candidate != control:
                raise AssertionError("zero-duration admissions changed")
            gained.extend(sorted(candidate.keys() - control.keys()))
            lost.extend(sorted(control.keys() - candidate.keys()))
            for name, choices in (("control", control), ("candidate", candidate)):
                if len(choices) > budget:
                    raise AssertionError("daily staffing budget exceeded")
                counts = totals[name]
                counts["admitted"] += len(choices)
                counts["unused_slots"] += budget - len(choices)
                for event in replay(days[day], choices, day, minutes):
                    status = event["status"]
                    if status == "on_time":
                        status = {1: "on_time_fraud", 0: "on_time_false_alarm",
                                  None: "on_time_unknown"}[labels.get(event["id"])]
                    elif name == "candidate":
                        raise AssertionError("admitted case would miss its deadline")
                    counts[status] += 1
        scenarios[str(minutes)] = {**totals, "gained_ids": gained, "lost_ids": lost}
    return dict(seed=seed, fixture_sha256=digest, attempts=len(rows),
                mature_frauds=sum(labels.values()), scenarios=scenarios)


def run():
    cohorts = [evaluate(seed) for seed in SEEDS]
    pooled = {}
    for duration in map(str, MINUTES):
        combined = {}
        for name in ("control", "candidate"):
            combined[name] = {metric: sum(c["scenarios"][duration][name][metric] for c in cohorts)
                              for metric in METRICS}
        pooled[duration] = combined
    primary = pooled["60"]
    advance = primary["candidate"]["on_time_fraud"] >= primary["control"]["on_time_fraud"]
    return dict(protocol=PROTOCOL, cohorts=cohorts, pooled=pooled, model_release="hold",
                next_study="uncertain service duration" if advance else "revisit admission design")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--output", type=Path, default=Path("build/feasible-admission.json"))
    dest = cli.parse_args().output
    result = run()
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    for minutes, policies in result["pooled"].items():
        for policy, counts in policies.items():
            print(minutes, policy, dict(counts))
    print("Next study:", result["next_study"])
