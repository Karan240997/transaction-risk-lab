"""Compare a single prespecified service-slot move with identical scores and capacity."""
from collections import Counter
import json
from pathlib import Path

from pending_priority import CUT, DAY, RULE, START, STOP, TTL, fit_frozen_model, isolated_fixture, scored_arms

SEEDS = range(1831, 1835)
PLAN = "c91c6b3953edabc9ffbe97a4b24283fc2917dc8b"
COLUMNS = ("served_tp", "served_fp", "expired_tp", "expired_fp", "served_wait_seconds")


def serve(alerts, slots):
    """The scheduler sees only arrival, score and identity."""
    alerts = sorted(alerts, key=lambda a: (a[0].ts, a[0].id))
    index = 0
    pending = []
    served = {}
    for close in slots:
        while index < len(alerts) and alerts[index][0].ts < close:
            pending.append(alerts[index])
            index += 1
        pending = [a for a in pending if close - a[0].ts <= TTL]
        if pending:
            winner = min(pending, key=lambda a: (-a[1], a[0].ts, a[0].id))
            pending.remove(winner)
            served[winner[0].id] = close - winner[0].ts
    return served


def compare(rows, scores, cut, labels, dominant, *, clocks=None):
    alerts = [(row, score) for row, score in zip(rows, scores, strict=True) if score >= cut]
    eligible_fraud = sum(labels[r.id] for r, _ in alerts)
    fraud = sum(labels.values())
    result = dict(attempts=len(rows), frauds=fraud, raw_alerts=len(alerts),
                  raw_fpr=(len(alerts)-eligible_fraud)/(len(rows)-fraud),
                  alerts_per_10000=len(alerts)*10000/len(rows))
    winners = {}
    days = range(START, STOP)
    if clocks is None:
        clocks = {"even": [6] * len(days), "peak": [1] * len(days)}
    for name, hours in clocks.items():
        slots = [day*DAY + h*3600 for day, hour in zip(days, hours, strict=True)
                 for h in (hour, 12, 18, 24)]
        served = serve(alerts, slots)
        winners[name] = set(served)
        merchants = {r.merchant: Counter() for r in rows}
        for r, _ in alerts:
            m = merchants[r.merchant]
            state = "expired"
            if r.id in served:
                m["served_wait_seconds"] += served[r.id]
                state = "served"
            m[state + ("_tp" if labels[r.id] else "_fp")] += 1
        total = sum(merchants.values(), Counter())
        assert sum(total[k] for k in COLUMNS[:4]) == len(alerts)
        result[name] = dict(staffed=len(slots), used=len(served), total=total,
                            outside_dominant_tp=total["served_tp"]-merchants.get(dominant, {}).get("served_tp", 0),
                            merchants=[[m, *(c[k] for k in COLUMNS)] for m,c in sorted(merchants.items())])
    result["discordant"] = {}
    first, second = clocks
    for a,b in ((first, second), (second, first)):
        only = winners[a] - winners[b]
        tp = sum(labels[key] for key in only)
        result["discordant"][a] = dict(tp=tp, fp=len(only)-tp)
    return result


def run():
    dev, outcomes, digest = isolated_fixture(904, 0)
    model = fit_frozen_model(dev, outcomes)
    cohorts = []
    for seed in SEEDS:
        arms = {}
        for arm, fixture, rows, labels, graph, rule in scored_arms(seed, model):
            # The stress fixture collapses the lowest 60 merchant IDs into the lowest ID.
            merchant = min(r.merchant for r in rows)
            arms[arm] = dict(graph=compare(rows,graph,CUT,labels,merchant),
                             velocity=compare(rows,rule,RULE,labels,merchant))
        cohorts.append(dict(seed=seed, fixture_sha256=fixture, arms=arms))
    pooled = {}
    for arm in ("ordinary", "concentrated"):
        pooled[arm] = {}
        for policy in ("graph", "velocity"):
            records = [c["arms"][arm][policy] for c in cohorts]
            pos = sum(r["frauds"] for r in records)
            summary = dict(frauds=pos, attempts=sum(r["attempts"] for r in records),
                           breached=[s for s,r in zip(SEEDS, records) if r["raw_fpr"] > .005 or r["alerts_per_10000"] > 75])
            for name in ("even","peak"):
                total = sum((r[name]["total"] for r in records), Counter())
                summary[name] = dict(total=total, recall=total["served_tp"]/pos,
                                     staffed=sum(r[name]["staffed"] for r in records),
                                     used=sum(r[name]["used"] for r in records),
                                     outside_dominant_tp=sum(r[name]["outside_dominant_tp"] for r in records),
                                     only_fraud=sum(r["discordant"][name]["tp"] for r in records))
            pooled[arm][policy] = summary
    return dict(protocol=PLAN, development_sha256=digest, merchant_columns=["merchant",*COLUMNS],
                cohorts=cohorts, pooled=pooled, release="hold")


if __name__ == "__main__":
    path = Path("build/peak-slot-study.json")
    path.parent.mkdir(exist_ok=True)
    report = run()
    path.write_text(json.dumps(report, separators=(",",":"), allow_nan=False)+"\n")
    print(json.dumps(report["pooled"], indent=2))
