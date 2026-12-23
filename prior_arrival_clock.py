"""Choose one daily service time from three completed days of authorizations."""
from collections import Counter, defaultdict
from dataclasses import replace
import json
from pathlib import Path

import numpy as np

from cohort_replication import WIDTH, verify_namespace
from merchant_capacity_study import concentrate
from merchant_holdout import mature_labels
from peak_slot_study import CUT, DAY, RULE, START, STOP, compare, fit_frozen_model, isolated_fixture
from risk_lab import features, velocity

PLAN = "b325e8f617468fdd8eb5d1df4a765cdc9cb2dfb7"
HOUR = 3600


def select_hour(prior_rows, midnight):
    counts = Counter((row.ts % DAY) // HOUR for row in prior_rows
                     if midnight - 3*DAY <= row.ts < midnight and row.available < midnight
                     and row.ts % DAY < 11*HOUR)
    if not counts:
        return 6
    return 1 + min(counts, key=lambda hour: (-counts[hour], hour))


def displace(rows, outcomes, merchant, shift_day):
    shifted = {r.id for r in rows if r.merchant == merchant and r.ts >= shift_day * DAY}
    return ([replace(r, ts=r.ts + 8*HOUR, available=r.available + 8*HOUR)
             if r.id in shifted else r for r in rows],
            [replace(o, available=o.available + 8*HOUR) if o.id in shifted else o for o in outcomes])


def cohort(seed, shift_day, model):
    offset = (seed - 929) * WIDTH
    original, truth, digest = isolated_fixture(seed, 500, entity_offset=offset)
    verify_namespace(original, seed, offset)
    rows, outcomes = concentrate(original, truth, offset)
    rows, outcomes = displace(rows, outcomes, offset, shift_day)
    by_day = defaultdict(list)
    for row in rows:
        by_day[row.ts // DAY].append(row)
    days = range(START, STOP)
    hours = [select_hour((r for d in range(day-3, day) for r in by_day[d]), day*DAY) for day in days]
    vectors = features(rows)
    holdout = [r for r in rows if START*DAY <= r.ts < STOP*DAY]
    labels = mature_labels(holdout, outcomes)
    x = np.asarray([vectors[r.id] for r in holdout], dtype=np.float32)
    results = {}
    for name, scores, cut in (("graph", model(x), CUT), ("velocity", velocity(x), RULE)):
        record = compare(holdout, scores, cut, labels, offset,
                         clocks={"fixed": [6]*len(days), "adaptive": hours})
        for clock in ("fixed", "adaptive"):
            schedule = record[clock]
            merchants = schedule.pop("merchants")
            schedule["outside_dominant_fp"] = sum(entry[2] for entry in merchants if entry[0] != offset)
        results[name] = record
    return dict(seed=seed, shift_day=shift_day, original_sha256=digest, hours=hours, results=results)


def run():
    dev, truth, digest = isolated_fixture(904, 0)
    model = fit_frozen_model(dev, truth)
    cohorts = [cohort(1841+i, START+days, model) for i, days in enumerate((10,14,18,22))]
    pooled = {}
    for name in ("graph", "velocity"):
        records = [c["results"][name] for c in cohorts]
        summary = dict(attempts=sum(r["attempts"] for r in records),
                       frauds=sum(r["frauds"] for r in records),
                       breached=[c["seed"] for c,r in zip(cohorts, records, strict=True)
                                 if r["raw_fpr"] > .005 or r["alerts_per_10000"] > 75])
        for clock in ("fixed", "adaptive"):
            recs = [r[clock] for r in records]
            summary[clock] = {k:sum(r[k] for r in recs)
                              for k in ("used","staffed","outside_dominant_fp","outside_dominant_tp")}
            summary[clock]["total"] = sum((r["total"] for r in recs), Counter())
        pooled[name] = summary
    return dict(protocol=PLAN, development_sha256=digest, cohorts=cohorts, pooled=pooled, release="hold")


if __name__ == "__main__":
    result = run()
    out = Path("build/prior-arrival-clock.json")
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(result, separators=(",",":"), allow_nan=False) + "\n")
    print(json.dumps(result["pooled"], indent=2))
