"""Replicate the frozen cutoff and forecast queue on an independent population."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path

import numpy as np

from duration_uncertainty import DURATIONS, FORECAST
from reassess import isolated_fixture
from risk_lab import bootstrap
from service_replay import replay
from shadow_queue import (CUT, DAY, LABEL_AS_OF, SCENARIOS, START, STOP, counts,
                          fit_frozen_model, outcomes_at, requests_for, score_requests)
from staffing_study import schedule

SEED = 921
PROTOCOL = "9e069025431f6f7acaf8a131604acaa0f614928f"


def check_disjoint(old, fresh):
    overlap = {}
    for field in ("id", "account", "device", "merchant"):
        prior = {getattr(row, field) for row in old}
        current = {getattr(row, field) for row in fresh}
        overlap[field] = len((prior & current) - {None})
    if any(overlap.values()):
        raise ValueError(f"Overlapping development and evaluation populations: {overlap}")
    return overlap


def evaluate(rows, outcomes, accounts):
    by_day = defaultdict(list)
    for row in rows:
        by_day[row.arrival // DAY].append(row)
    threshold_ids = {row.id for row in rows if row.score >= CUT}
    admitted_ids = set()
    events = []
    breaches = 0
    for day in range(START, STOP):
        cases = by_day[day]
        choices = schedule(cases, day, carry=True, urgent=False, service_minutes=FORECAST)
        breaches += len(choices) > 3 + (day - START) % 2
        admitted_ids.update(choices)
        duration = {key: DURATIONS["primary"][sha256(f"{SEED}:{key}".encode()).digest()[0] & 1]
                    for key in choices}
        events.extend(replay(cases, choices, day, FORECAST, realized_minutes=duration))
    labels = outcomes_at(rows, outcomes)
    if len(labels) != len(rows):
        raise ValueError("Evaluation requires unique, mature authorizations")
    completion = Counter(dict.fromkeys(("on_time_fraud", "on_time_false_alarm", "late",
                                        "in_service_at_close", "waiting_at_close"), 0))
    for event in events:
        status = event["status"]
        if status == "on_time":
            status = "on_time_fraud" if labels[event["id"]] else "on_time_false_alarm"
        completion[status] += 1
    if sum(completion.values()) != len(admitted_ids) or breaches:
        raise ValueError("Admission accounting or daily capacity check failed")
    raw = counts(rows, threshold_ids, labels)
    interval = bootstrap(np.asarray([accounts[r.id] for r in rows]), np.asarray([labels[r.id] for r in rows]),
                         np.asarray([r.score for r in rows]), CUT, seed=SEED)
    return {"raw_cutoff": raw, "account_bootstrap": interval, "raw_by_account": {
                group: counts([r for r in rows if r.cold == cold], threshold_ids, labels)
                for group, cold in (("cold", True), ("established", False))},
            "forecast_admissions": counts(rows, admitted_ids, labels), "completion": dict(completion),
            "daily_budget_breaches": breaches,
            "meets_limits": raw["fpr"] is not None and raw["fpr"] <= .005 and raw["alerts_per_10000"] <= 75}


def run():
    old, development_labels, _ = isolated_fixture(904, 0)
    fresh, outcomes, digest = isolated_fixture(SEED, 500, entity_offset=1_000_000)
    overlap = check_disjoint(old, fresh)
    rows = score_requests(fresh, fit_frozen_model(old, development_labels))
    labels = {o.id: o for o in outcomes}
    accounts = {a.id: a.account for a in fresh}
    scenarios = {name: evaluate(list(requests_for(name, rows)), labels, accounts) for name in SCENARIOS}
    return dict(protocol=PROTOCOL, seed=SEED, fixture_sha256=digest, development_overlap=overlap,
                threshold=CUT, mature_as_of_day=LABEL_AS_OF, scenarios=scenarios,
                decision="replicate" if all(s["meets_limits"] for s in scenarios.values()) else "hold")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--output", type=Path, default=Path("build/fresh-shift-audit.json"))
    args = cli.parse_args()
    result = run()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    print(result["decision"], args.output)
