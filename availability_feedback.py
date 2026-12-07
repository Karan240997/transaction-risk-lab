"""Compare observed reviewer availability with frozen forecast-based admissions."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import heapq
import json
from pathlib import Path

from duration_uncertainty import DURATIONS, FORECAST
from feasible_admission import METRICS
from service_replay import replay
from shadow_queue import CUT, DAY, START, STOP, opportunity_times, outcomes_at, scored_cohort
from staffing_replication import SEEDS
from staffing_study import schedule

PROTOCOL = "b30c00679c7d66dd8ae757cafbab12d3380e8566"
POLICIES = ("forecast", "feedback")


def idle_admissions(cases, day, realized):
    """Simulate arrivals, credit releases and observed completion events in clock order."""
    arrivals = defaultdict(list)
    for row in cases:
        if row.score >= CUT and row.visible <= row.deadline:
            arrivals[row.visible].append(row)
    ticks = set(opportunity_times(day, 3 + (day - START) % 2))
    clock = list(arrivals.keys() | ticks)
    heapq.heapify(clock)
    pending = {}
    selected = {}
    busy_until = None
    credit = 0
    while clock:
        now = heapq.heappop(clock)
        # A completion may coincide with an arrival or credit release.
        while clock and clock[0] == now:
            heapq.heappop(clock)
        if now >= (day + 1) * DAY:
            break
        pending.update((row.id, row) for row in arrivals.get(now, ()))
        credit += now in ticks
        if now == busy_until:
            busy_until = None
        if not credit or busy_until is not None:
            continue
        eligible = (r for r in pending.values() if now + FORECAST * 60 <= r.deadline)
        winner = min(eligible, key=lambda r: (-r.score, r.visible, r.id), default=None)
        if winner is None:
            continue
        selected[winner.id] = now
        del pending[winner.id]
        credit -= 1
        # Service becomes known to the simulator only after admission.
        duration = realized[winner.id]
        if duration <= 0:
            raise ValueError("feedback replay requires positive service duration")
        busy_until = now + duration * 60
        heapq.heappush(clock, busy_until)
    return selected


def evaluate(seed, reference):
    rows, history, digest = scored_cohort(seed)
    if (seed, digest) != (reference["seed"], reference["fixture_sha256"]):
        raise ValueError("cohort differs from experiment 008")
    labels = outcomes_at(rows, history)
    days = defaultdict(list)
    for row in rows:
        days[row.arrival // DAY].append(row)
    results = {}
    for scenario, durations in DURATIONS.items():
        counts = {p: Counter(dict.fromkeys(METRICS, 0)) for p in POLICIES}
        first_change = None
        for day in range(START, STOP):
            cases = days[day]
            realized = {r.id: durations[sha256(f"{seed}:{r.id}".encode()).digest()[0] & 1]
                        for r in cases if r.score >= CUT}
            forecast = schedule(cases, day, carry=True, urgent=False, service_minutes=FORECAST)
            feedback = idle_admissions(cases, day, realized)
            if first_change is None:
                closes = (day + 1) * DAY
                decisions = sorted((min(forecast.get(k, closes), feedback.get(k, closes)), k)
                                   for k in forecast.keys() | feedback.keys())
                for _, key in decisions:
                    if forecast.get(key) != feedback.get(key):
                        first_change = dict(day=day, id=key, forecast=forecast.get(key), feedback=feedback.get(key))
                        break
            for policy, admissions in zip(POLICIES, (forecast, feedback), strict=True):
                counter = counts[policy]
                budget = 3 + (day - START) % 2
                if len(admissions) > budget:
                    raise AssertionError("daily staffing limit exceeded")
                counter["admitted"] += len(admissions)
                counter["unused_slots"] += budget - len(admissions)
                for event in replay(cases, admissions, day, FORECAST, realized_minutes=realized):
                    if policy == "feedback" and event["admitted"] != event["start"]:
                        raise AssertionError("admitted work while reviewer occupied")
                    status = event["status"]
                    if status == "on_time":
                        status = {0: "on_time_false_alarm", 1: "on_time_fraud",
                                  None: "on_time_unknown"}[labels.get(event["id"])]
                    counter[status] += 1
        if dict(counts["forecast"]) != reference["scenarios"][scenario]["candidate"]["counts"]:
            raise ValueError("forecast baseline changed")
        results[scenario] = dict(counts=counts, first_change=first_change)
    return dict(seed=seed, attempts=len(rows), mature_frauds=sum(labels.values()),
                fixture_sha256=digest, scenarios=results)


def run():
    artifact = Path(__file__).resolve().parent / "artifacts/duration-uncertainty.json"
    cohorts = [evaluate(seed, ref) for seed, ref in zip(SEEDS, json.loads(artifact.read_text())["cohorts"], strict=True)]
    pooled = {s: {p: {k: sum(c["scenarios"][s]["counts"][p][k] for c in cohorts)
                      for k in METRICS} for p in POLICIES} for s in DURATIONS}
    baseline, candidate = (pooled["primary"][p] for p in POLICIES)
    miss_keys = ("late", "in_service_at_close", "waiting_at_close")
    qualifies = (sum(candidate[k] for k in miss_keys) < sum(baseline[k] for k in miss_keys)
                 and candidate["on_time_fraud"] >= baseline["on_time_fraud"]
                 and candidate["on_time_false_alarm"] <= baseline["on_time_false_alarm"])
    return dict(protocol=PROTOCOL, forecast_minutes=FORECAST, cohorts=cohorts, pooled=pooled,
                next_study="new disjoint scheduling cohort" if qualifies else "retain forecast baseline",
                model_release="hold")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("build/availability-feedback.json"))
    path = parser.parse_args().output
    report = run()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    print(json.dumps(report["pooled"], indent=2))
