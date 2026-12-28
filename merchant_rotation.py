"""Measure lag and false reviews when a concentrated merchant changes identity."""
from collections import Counter, defaultdict
from dataclasses import replace
import json
from pathlib import Path

import numpy as np

from cohort_replication import WIDTH, verify_namespace
from merchant_capacity_study import concentrate
from merchant_coverage import allocate_slots
from merchant_holdout import mature_labels
from pending_priority import CUT, DAY, LABEL_AS_OF, RULE, START, STOP, fit_frozen_model, isolated_fixture
from prior_arrival_clock import HOUR, select_hour
from risk_lab import features, velocity

PLAN = "d48c821e02e568c1d5b8b56571721acca3a36075"
ROTATE = START + 14


def infer_merchant(history, midnight):
    counts = Counter(r.merchant for r in history if midnight - 3 * DAY <= r.ts < midnight
                     and r.available < midnight)
    return min(counts, key=lambda m: (-counts[m], m), default=None)


def swap_merchants(rows, first, second, cutoff):
    swap = {first: second, second: first}
    return [replace(r, merchant=swap[r.merchant]) if r.ts >= cutoff and r.merchant in swap else r
            for r in rows]


def schedule(rows, first, second):
    by_day = defaultdict(list)
    for r in rows:
        by_day[r.ts // DAY].append(r)
    days = []
    slots = {name: [] for name in ("priority", "fixed", "inferred")}
    for day in range(START, STOP):
        prior = [r for d in range(day - 3, day) for r in by_day[d]]
        mid = day * DAY
        hour = select_hour(prior, mid)
        inferred = infer_merchant(prior, mid)
        days.append(dict(day=day, inferred=inferred, true=first if day < ROTATE else second,
                         movable_hour=hour))
        for name, merchant in (("priority", None), ("fixed", first), ("inferred", inferred)):
            slots[name].extend((mid + h * HOUR, merchant if h == hour else None)
                               for h in (hour, 12, 18, 24))
    return days, slots


def evaluate(rows, labels, scores, cut, slots, first, second, *, include_fraud_ids=False):
    alerts = [(r, s) for r, s in zip(rows, scores, strict=True) if s >= cut]
    frauds = sum(labels.values())
    fp = sum(1 - labels[r.id] for r, _ in alerts)
    result = dict(attempts=len(rows), frauds=frauds, raw_alerts=len(alerts), raw_fp=fp,
                  raw_fpr=fp/(len(rows)-frauds), alerts_per_10000=10000*len(alerts)/len(rows))
    for name, services in slots.items():
        served, overrides = allocate_slots(alerts, services)
        counts = {k: dict.fromkeys(("inside_tp", "inside_fp", "outside_tp", "outside_fp"), 0)
                  for k in ("before", "after")}
        for r, _ in alerts:
            if r.id in served:
                before = r.ts < ROTATE * DAY
                dominant = first if before else second
                group = "inside" if r.merchant == dominant else "outside"
                counts["before" if before else "after"][group + ("_tp" if labels[r.id] else "_fp")] += 1
        assert sum(sum(period.values()) for period in counts.values()) == len(served) <= len(services)
        result[name] = dict(**counts, staffed=len(services), overrides=overrides)
        if include_fraud_ids:
            result[name]["fraud_ids"] = sorted(case for case in served if labels[case])
    return result


def cohort(seed, model):
    offset = (seed - 929) * WIDTH
    rows, outcomes, digest = isolated_fixture(seed, 500, entity_offset=offset)
    verify_namespace(rows, seed, offset)
    rows, outcomes = concentrate(rows, outcomes, offset)
    second = offset + 60
    rows = swap_merchants(rows, offset, second, ROTATE * DAY)
    days, slots = schedule(rows, offset, second)
    vectors = features(rows)
    holdout = [r for r in rows if START * DAY <= r.ts < STOP * DAY]
    labels = mature_labels(holdout, outcomes)
    x = np.asarray([vectors[r.id] for r in holdout], dtype=np.float32)
    lag = next((d["day"] - ROTATE for d in days if d["day"] >= ROTATE and
                d["inferred"] == second), None)
    return dict(seed=seed, original_sha256=digest, days=days, lag=lag,
                graph=evaluate(holdout, labels, model(x), CUT, slots, offset, second),
                velocity=evaluate(holdout, labels, velocity(x), RULE, slots, offset, second))


def pool_reviews(cohorts, schedules):
    pooled = {}
    for policy in ("graph", "velocity"):
        records = [c[policy] for c in cohorts]
        totals = {k: sum(r[k] for r in records) for k in ("attempts", "frauds", "raw_alerts", "raw_fp")}
        totals["breached"] = [c["seed"] for c in cohorts if c[policy]["raw_fpr"] > .005
                              or c[policy]["alerts_per_10000"] > 75]
        for name in schedules:
            totals[name] = {k: sum(r[name][k] for r in records) for k in ("staffed", "overrides")}
            for period in ("before", "after"):
                totals[name][period] = {k: sum(r[name][period][k] for r in records)
                                        for k in records[0][name][period]}
        pooled[policy] = totals
    return pooled


def run():
    dev, truth, digest = isolated_fixture(904, 0)
    model = fit_frozen_model(dev, truth)
    cohorts = [cohort(seed, model) for seed in range(1861, 1865)]
    pooled = pool_reviews(cohorts, ("priority", "fixed", "inferred"))
    return dict(protocol=PLAN, development_sha256=digest, rotate_day=ROTATE, maturity_day=LABEL_AS_OF,
                thresholds=dict(graph=CUT, velocity=RULE), cohorts=cohorts, pooled=pooled, release="hold")


if __name__ == "__main__":
    report = run()
    path = Path("build/merchant-rotation.json")
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(report, separators=(",", ":"), allow_nan=False) + "\n")
    print(json.dumps(report["pooled"], indent=2))
