"""Evaluate a movable-slot merchant preference against identical service clocks."""
from collections import defaultdict
from dataclasses import replace
import json
from pathlib import Path

import numpy as np

from cohort_replication import WIDTH, verify_namespace
from merchant_capacity_study import concentrate
from merchant_holdout import mature_labels
from pending_priority import CUT, DAY, LABEL_AS_OF, RULE, START, STOP, TTL, fit_frozen_model, isolated_fixture
from prior_arrival_clock import HOUR, select_hour
from risk_lab import features, velocity

PLAN = "652a212b1b615f5f9517c3d72c8fa17149c96c82"
SEEDS = range(1851, 1855)
SHIFT_DAYS = frozenset(range(7, 14)) | frozenset(range(21, 28))


def repeated_shift(rows, outcomes, dominant):
    moved = {r.id for r in rows if r.merchant == dominant
             and (r.ts // DAY - START) in SHIFT_DAYS}
    return ([replace(r, ts=r.ts + 8*HOUR, available=r.available + 8*HOUR)
             if r.id in moved else r for r in rows],
            [replace(o, available=o.available + 8*HOUR) if o.id in moved else o for o in outcomes])


def allocate(alerts, slots, dominant, prefer_outside):
    preferences = ((time, dominant if movable and prefer_outside else None)
                   for time, movable in slots)
    return allocate_slots(alerts, preferences)


def allocate_slots(alerts, preferences, *, trace=None, priority=None):
    """A slot may prefer an eligible merchant other than its supplied ID."""
    served = set()
    overrides = 0
    # Static score ordering is shared by the ordinary and fallback paths.
    ranked = sorted(alerts, key=lambda a: (-a[1], a[0].ts, a[0].id))
    for time, dominant in preferences:
        eligible = [r for r, _ in ranked if r.id not in served and 0 < time-r.ts <= TTL
                    and r.available < time]
        if priority is not None and dominant is not None:
            raise ValueError("A slot cannot combine custom priority with a merchant preference")
        winner = eligible[0] if eligible else None
        if winner is not None and priority is not None:
            winner = priority(eligible, time)
        if winner is not None and dominant is not None and winner.merchant == dominant:
            winner = next((r for r in eligible if r.merchant != dominant), winner)
            overrides += int(winner.merchant != dominant)
        if winner is not None:
            served.add(winner.id)
        if trace is not None:
            trace.append(dict(time=time, preference=dominant, eligible=[row.id for row in eligible],
                              winner=winner.id if winner is not None else None))
    return served, overrides


def evaluate(rows, labels, scores, cut, slots, dominant):
    alerts = [(r, s) for r, s in zip(rows, scores, strict=True) if s >= cut]
    frauds = sum(labels.values())
    raw_fp = sum(1-labels[r.id] for r, _ in alerts)
    result = dict(attempts=len(rows), frauds=frauds, raw_alerts=len(alerts), raw_fp=raw_fp,
                  raw_fpr=raw_fp/(len(rows)-frauds), alerts_per_10000=10000*len(alerts)/len(rows))
    for name in ("priority", "coverage"):
        served, overrides = allocate(alerts, slots, dominant, name == "coverage")
        counts = dict.fromkeys(("inside_tp", "inside_fp", "outside_tp", "outside_fp"), 0)
        for r, _ in alerts:
            if r.id in served:
                group = "inside" if r.merchant == dominant else "outside"
                counts[group + ("_tp" if labels[r.id] else "_fp")] += 1
        assert len(served) == sum(counts.values()) <= len(slots)
        result[name] = dict(**counts, overrides=overrides, staffed=len(slots))
    return result


def cohort(seed, model):
    offset = (seed-929)*WIDTH
    rows, truth, digest = isolated_fixture(seed, 500, entity_offset=offset)
    verify_namespace(rows, seed, offset)
    rows, truth = concentrate(rows, truth, offset)
    rows, truth = repeated_shift(rows, truth, offset)
    by_day = defaultdict(list)
    for r in rows:
        by_day[r.ts // DAY].append(r)
    hours, slots = [], []
    for day in range(START, STOP):
        hour = select_hour((r for d in range(day-3, day) for r in by_day[d]), day*DAY)
        hours.append(hour)
        slots.extend((day*DAY+h*HOUR, h == hour) for h in (hour, 12, 18, 24))
    vectors = features(rows)
    holdout = [r for r in rows if START*DAY <= r.ts < STOP*DAY]
    x = np.asarray([vectors[r.id] for r in holdout], dtype=np.float32)
    labels = mature_labels(holdout, truth)
    return dict(seed=seed, original_sha256=digest, hours=hours,
                graph=evaluate(holdout, labels, model(x), CUT, slots, offset),
                velocity=evaluate(holdout, labels, velocity(x), RULE, slots, offset))


def run():
    dev, truth, digest = isolated_fixture(904, 0)
    model = fit_frozen_model(dev, truth)
    cohorts = [cohort(seed, model) for seed in SEEDS]
    pooled = {}
    for policy in ("graph", "velocity"):
        records = [c[policy] for c in cohorts]
        totals = {k: sum(r[k] for r in records) for k in ("attempts", "frauds", "raw_alerts", "raw_fp")}
        totals["breached"] = [c["seed"] for c in cohorts if c[policy]["raw_fpr"] > .005
                             or c[policy]["alerts_per_10000"] > 75]
        for name in ("priority", "coverage"):
            totals[name] = {k: sum(r[name][k] for r in records) for k in records[0][name]}
        pooled[policy] = totals
    return dict(protocol=PLAN, maturity_day=LABEL_AS_OF, thresholds=dict(graph=CUT, velocity=RULE),
                development_sha256=digest, cohorts=cohorts, pooled=pooled, release="hold")


if __name__ == "__main__":
    report = run()
    path = Path("build/merchant-coverage.json")
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(report, separators=(",", ":"), allow_nan=False) + "\n")
    print(json.dumps(report["pooled"], indent=2))
