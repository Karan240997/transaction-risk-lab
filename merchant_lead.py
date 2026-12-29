"""Evaluate a minimum switching lead on a synthetic near-tie stream."""
from collections import Counter, defaultdict
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path

import numpy as np

from cohort_replication import WIDTH, verify_namespace
from merchant_capacity_study import concentrate
from merchant_holdout import mature_labels
from merchant_rotation import ROTATE, evaluate, pool_reviews
from pending_priority import CUT, DAY, LABEL_AS_OF, RULE, START, STOP, fit_frozen_model, isolated_fixture
from prior_arrival_clock import HOUR, select_hour
from risk_lab import features, velocity

PROTOCOL = "cc75c87cd098f32a5d9d24abd8bc0d9c40fa1180"
MARGINS = {"immediate": 0, "minimum_lead": 10}


def split_burst(rows, first, second):
    if any(row.merchant == second for row in rows):
        raise ValueError("Second merchant must be unused")
    result = []
    for row in rows:
        if row.merchant == first:
            bucket = int.from_bytes(sha256(row.id.encode()).digest()[:8], "big") % 100
            leader, other = (first, second) if row.ts < ROTATE * DAY else (second, first)
            row = replace(row, merchant=leader if bucket < 52 else other)
        result.append(row)
    return result


def choose(counts, incumbent, margin):
    if not counts:
        return incumbent
    leader = min(counts, key=lambda key: (-counts[key], key))
    if incumbent is None or counts[leader] - counts[incumbent] >= margin:
        return leader
    return incumbent


def schedule(rows, first, second):
    return make_schedule(rows, first, second, MARGINS, lead_estimates)


def lead_estimates(counts, previous):
    return {name: choose(counts, previous[name], margin) for name, margin in MARGINS.items()}, {}


def make_schedule(rows, first, second, policies, estimate):
    by_day = defaultdict(list)
    for row in rows:
        by_day[row.ts // DAY].append(row)
    slots = {name: [] for name in policies}
    estimates = dict.fromkeys(policies)
    days = []
    for day in range(START, STOP):
        midnight = day * DAY
        prior = [row for d in range(day - 3, day) for row in by_day[d]
                 if row.available < midnight]
        counts = Counter(row.merchant for row in prior)
        hour = select_hour(prior, midnight)
        estimates, diagnostics = estimate(counts, estimates)
        for name in policies:
            slots[name].extend((midnight + h * HOUR, estimates[name] if h == hour else None)
                               for h in (hour, 12, 18, 24))
        days.append(dict(day=day, designated=first if day < ROTATE else second,
                         first_count=counts[first], second_count=counts[second],
                         estimates=estimates.copy(), movable_hour=hour, **diagnostics))
    return days, slots


def switches(days, policy):
    estimates = [d["estimates"][policy] for d in days]
    changes = [d for previous, d in zip(estimates, days[1:]) if previous is not None
               and d["estimates"][policy] is not None and previous != d["estimates"][policy]]
    return dict(switches=len(changes),
                wrong_switches=sum(d["estimates"][policy] != d["designated"] for d in changes),
                wrong_days=sum(d["estimates"][policy] != d["designated"] for d in days),
                lag=next((d["day"] - ROTATE for d in days if d["day"] >= ROTATE
                          and d["estimates"][policy] == d["designated"]), None))


def cohort(seed, model):
    result = evaluate_cohort(seed, model, schedule)
    return dict(seed=seed, original_sha256=result["original_sha256"], days=result["days"],
                estimates={name: switches(result["days"], name) for name in MARGINS},
                graph=result["graph"], velocity=result["velocity"])


def prepare_cohort(seed, scheduler):
    first = (seed - 929) * WIDTH
    second = first + WIDTH - 1
    rows, outcomes, digest = isolated_fixture(seed, 500, entity_offset=first)
    verify_namespace(rows, seed, first)
    rows, outcomes = concentrate(rows, outcomes, first)
    rows = split_burst(rows, first, second)
    days, slots = scheduler(rows, first, second)
    vectors = features(rows)
    holdout = [row for row in rows if START * DAY <= row.ts < STOP * DAY]
    labels = mature_labels(holdout, outcomes)
    x = np.asarray([vectors[row.id] for row in holdout], dtype=np.float32)
    return first, second, digest, days, slots, holdout, labels, x


def evaluate_cohort(seed, model, scheduler, *, include_fraud_ids=False):
    first, second, digest, days, slots, holdout, labels, x = prepare_cohort(seed, scheduler)
    return dict(seed=seed, original_sha256=digest, days=days,
                graph=evaluate(holdout, labels, model(x), CUT, slots, first, second,
                               include_fraud_ids=include_fraud_ids),
                velocity=evaluate(holdout, labels, velocity(x), RULE, slots, first, second,
                                  include_fraud_ids=include_fraud_ids))


def run():
    dev, truth, digest = isolated_fixture(904, 0)
    model = fit_frozen_model(dev, truth)
    cohorts = [cohort(seed, model) for seed in range(1871, 1875)]
    return dict(protocol=PROTOCOL, development_sha256=digest, maturity_day=LABEL_AS_OF,
                thresholds=dict(graph=CUT, velocity=RULE), margins=MARGINS, cohorts=cohorts,
                pooled=pool_reviews(cohorts, MARGINS), release="hold")


if __name__ == "__main__":
    result = run()
    path = Path("build/merchant-lead.json")
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(result, separators=(",", ":"), allow_nan=False) + "\n")
    print(json.dumps(result["pooled"], indent=2))
