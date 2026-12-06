"""Evaluate the frozen admission decisions under paired review-duration errors."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path

from feasible_admission import METRICS
from service_replay import replay
from shadow_queue import DAY, START, STOP, outcomes_at, scored_cohort
from staffing_replication import SEEDS
from staffing_study import schedule

PROTOCOL = "c885459a46fc8bf39686524af250abde0ac3888d"
FORECAST = 60
DURATIONS = {"calibration": (60, 60), "primary": (30, 90), "stress": (60, 120)}
POLICIES = ("control", "candidate")


def evaluate(seed, reference):
    rows, history, digest = scored_cohort(seed)
    if digest != reference["fixture_sha256"] or seed != reference["seed"]:
        raise ValueError("cohort differs from frozen comparison")
    labels = outcomes_at(rows, history)
    days = defaultdict(list)
    for row in rows:
        days[row.arrival // DAY].append(row)
    results = {}
    for scenario in DURATIONS:
        results[scenario] = {policy: {"counts": Counter(dict.fromkeys(METRICS, 0)),
                                      "minutes_per_admitted_case": Counter()} for policy in POLICIES}

    for day in range(START, STOP):
        cases = days[day]
        choices = {policy: schedule(cases, day, carry=True, urgent=False,
                                    service_minutes=FORECAST if policy == "candidate" else None)
                   for policy in POLICIES}
        assignments = {key: sha256(f"{seed}:{key}".encode()).digest()[0] & 1
                       for key in choices["control"].keys() | choices["candidate"].keys()}
        for scenario, values in DURATIONS.items():
            realized = {key: values[group] for key, group in assignments.items()}
            for policy, admissions in choices.items():
                result = results[scenario][policy]
                counts = result["counts"]
                counts["admitted"] += len(admissions)
                counts["unused_slots"] += 3 + (day - START) % 2 - len(admissions)
                for event in replay(cases, admissions, day, FORECAST, realized_minutes=realized):
                    key = event["id"]
                    status = event["status"]
                    if status == "on_time":
                        status = {1: "on_time_fraud", 0: "on_time_false_alarm",
                                  None: "on_time_unknown"}[labels.get(key)]
                    counts[status] += 1
                    result["minutes_per_admitted_case"][str(realized[key])] += 1
    for policy in POLICIES:
        if dict(results["calibration"][policy]["counts"]) != reference["scenarios"]["60"][policy]:
            raise ValueError("calibration differs from the frozen 60-minute forecast")
    return dict(seed=seed, attempts=len(rows), mature_frauds=sum(labels.values()),
                fixture_sha256=digest, scenarios=results)


def run():
    baseline = Path(__file__).resolve().parent / "artifacts/feasible-admission.json"
    references = json.loads(baseline.read_text())["cohorts"]
    cohorts = [evaluate(seed, ref) for seed, ref in zip(SEEDS, references, strict=True)]
    pooled = {}
    for scenario in DURATIONS:
        pooled[scenario] = {}
        for policy in POLICIES:
            totals = Counter()
            for cohort in cohorts:
                totals.update(cohort["scenarios"][scenario][policy]["counts"])
            pooled[scenario][policy] = dict(totals)
    candidate = pooled["primary"]["candidate"]
    misses = sum(candidate[key] for key in ("late", "in_service_at_close", "waiting_at_close"))
    return dict(protocol=PROTOCOL, forecast_minutes=FORECAST, cohorts=cohorts, pooled=pooled,
                next_study="observed workload feedback" if misses else "wider service duration range",
                model_release="hold")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--output", type=Path, default=Path("build/duration-uncertainty.json"))
    output = cli.parse_args().output
    report = run()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    print(json.dumps(report["pooled"], indent=2))
