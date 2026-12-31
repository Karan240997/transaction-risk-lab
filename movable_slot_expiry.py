"""Compare first service opportunities and realized reviews at equal capacity."""
import json
from pathlib import Path

from merchant_abstention import schedule
from merchant_coverage import allocate_slots
from merchant_lead import prepare_cohort
from pending_priority import CUT, DAY, LABEL_AS_OF, RULE, TTL, fit_frozen_model, isolated_fixture
from prior_arrival_clock import HOUR
from risk_lab import velocity

PROTOCOL = "53fc4f81a6d68d03e29436b06125692214b504f8"
SCORERS = ("graph", "velocity")
ARMS = ("original", "later")
STAGES = ("served", "eligible_unserved", "expired_without_opportunity", "censored_without_opportunity")


def trial_clocks(days, original):
    later = []
    changed = 0
    for day in days:
        midnight = day["day"] * DAY
        hour = day["movable_hour"]
        new_hour = min(hour + 2, 11)
        changed += int(hour != new_hour)
        later.extend((midnight + h * HOUR, day["estimates"]["immediate"] if h == new_hour else None)
                     for h in (new_hour, 12, 18, 24))
    if len(original) != len(later) or len(set(t for t, _ in later)) != len(later):
        raise ValueError("Unequal staffing or duplicate service clock")
    return {"original": original, "later": later}, changed


def labels_count(ids, labels):
    fraud = sum(labels[key] for key in ids)
    return dict(fraud=fraud, legitimate=len(ids) - fraud)


def account(alerts, slots, labels, *, trace=None):
    if trace is None:
        trace = []
    served, _ = allocate_slots(alerts, slots, trace=trace)
    eligible = {key for slot in trace for key in slot["eligible"]}
    close = slots[-1][0]
    stages = {stage: set() for stage in STAGES}
    stages["served"] = served
    stages["eligible_unserved"] = eligible - served
    for row, _ in alerts:
        if row.id not in eligible:
            stage = "expired_without_opportunity" if row.ts + TTL <= close else "censored_without_opportunity"
            stages[stage].add(row.id)
    if sum(map(len, stages.values())) != len(alerts):
        raise ValueError("Alert accounting does not reconcile")
    return dict(staffed=len(slots), unused=len(slots)-len(served),
                stages={k: labels_count(v, labels) for k, v in stages.items()}), eligible, served


def evaluate(rows, scores, cut, labels, clocks):
    alerts = [(row, score) for row, score in zip(rows, scores, strict=True) if score >= cut]
    demand = labels_count({row.id for row, _ in alerts}, labels)
    total_legitimate = len(rows) - sum(labels.values())
    raw_fpr = demand["legitimate"] / total_legitimate
    per_10000 = len(alerts) * 10000 / len(rows)
    result = dict(raw=demand, raw_fpr=raw_fpr, alerts_per_10000=per_10000,
                  breached=raw_fpr > .005 or per_10000 > 75)
    sets = {}
    for name in ARMS:
        result[name], eligible, served = account(alerts, clocks[name], labels)
        sets[name] = dict(opportunity=eligible, review=served)
    result["paired"] = {}
    for endpoint in ("opportunity", "review"):
        original, later = (sets[name][endpoint] for name in ARMS)
        result["paired"][endpoint] = dict(gained=labels_count(later-original, labels),
                                          lost=labels_count(original-later, labels))
    return result


def sum_counts(records):
    return {label: sum(r[label] for r in records) for label in ("fraud", "legitimate")}


def pool(cohorts, scorer):
    records = [c[scorer] for c in cohorts]
    pooled = dict(raw=sum_counts([r["raw"] for r in records]),
                  breached=[c["seed"] for c in cohorts if c[scorer]["breached"]])
    for arm in ARMS:
        pooled[arm] = {key: sum(r[arm][key] for r in records) for key in ("staffed", "unused")}
        pooled[arm]["stages"] = {stage: sum_counts([r[arm]["stages"][stage] for r in records]) for stage in STAGES}
    pooled["paired"] = {endpoint: {key: sum_counts([r["paired"][endpoint][key] for r in records])
                                   for key in ("gained", "lost")} for endpoint in ("opportunity", "review")}
    return pooled


def run():
    dev, truth, digest = isolated_fixture(904, 0)
    model = fit_frozen_model(dev, truth)
    cohorts = []
    for seed in range(1901, 1905):
        _, _, fixture, days, slots, rows, labels, x = prepare_cohort(seed, schedule)
        clocks, changed = trial_clocks(days, slots["immediate"])
        cohorts.append(dict(seed=seed, source_sha256=fixture, attempts=len(rows), fraud=sum(labels.values()),
                            days_changed=changed, original_hours=[d["movable_hour"] for d in days],
                            graph=evaluate(rows, model(x), CUT, labels, clocks),
                            velocity=evaluate(rows, velocity(x), RULE, labels, clocks)))
    pooled = {scorer: pool(cohorts, scorer) for scorer in SCORERS}
    return dict(protocol=PROTOCOL, development_sha256=digest, maturity_day=LABEL_AS_OF,
                thresholds=dict(graph=CUT, velocity=RULE), cohorts=cohorts, pooled=pooled,
                release="hold" if any(r["breached"] for r in pooled.values()) else "research_only")


if __name__ == "__main__":
    result = run()
    path = Path("build/movable-slot-expiry.json")
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    print(json.dumps(result["pooled"], indent=2))
