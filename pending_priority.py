"""Compare FIFO and score-priority service with identical thresholds, slots and expiry."""
from collections import Counter, defaultdict
import json
from pathlib import Path

import numpy as np

from merchant_capacity_study import BUCKET, concentrate
from cohort_replication import WIDTH, verify_namespace
from merchant_holdout import mature_labels
from merchant_threshold_study import RULE
from reassess import isolated_fixture
from risk_lab import DAY, features, velocity
from shadow_queue import CUT, LABEL_AS_OF, START, STOP, fit_frozen_model

TTL = 4 * 3600
SEEDS = range(1821, 1825)
PLAN = "4ec8d5fa05bfe90fb3f81230183e0f108c9027da"
OUTCOMES = ("served", "expired", "dropped")


def compare(rows, scores, cut, labels):
    buckets = defaultdict(list)
    for row, score in zip(rows, scores, strict=True):
        if score >= cut:
            buckets[row.ts // BUCKET].append((row, float(score)))

    totals = {k: Counter() for k in ("fifo", "priority")}
    ledger = {r.merchant: Counter() for r in rows}
    paired = Counter()
    for bucket, alerts in buckets.items():
        close = (bucket + 1) * BUCKET
        eligible = [a for a in alerts if close - a[0].ts <= TTL]
        first = min(eligible, key=lambda a: (a[0].ts, a[0].id), default=None)
        best = min(eligible, key=lambda a: (-a[1], a[0].ts, a[0].id), default=None)
        if first and best[0].id != first[0].id:
            paired["fifo_only_fraud" if labels[first[0].id] else "fifo_only_legitimate"] += 1
            paired["priority_only_fraud" if labels[best[0].id] else "priority_only_legitimate"] += 1
        for name, winner in (("fifo", first), ("priority", best)):
            counts = totals[name]
            for row, _ in alerts:
                wait = min(close - row.ts, TTL)
                counts["queue_seconds"] += wait
                if winner and row.id == winner[0].id:
                    stage = "served"
                    counts["served_wait_seconds"] += wait
                    ledger[row.merchant][name + ("_tp" if labels[row.id] else "_fp")] += 1
                elif close - row.ts > TTL:
                    stage = "expired"
                else:
                    stage = "dropped"
                counts[stage + ("_tp" if labels[row.id] else "_fp")] += 1
    alerts = sum(map(len, buckets.values()))
    count = totals["fifo"]
    fp = sum(count[k+"_fp"] for k in OUTCOMES)
    positives = sum(labels.values())
    for counts in totals.values():
        assert sum(counts[k+s] for k in OUTCOMES for s in ("_tp", "_fp")) == alerts
    assert sum(totals["fifo"]["served"+s] for s in ("_tp", "_fp")) == sum(
        totals["priority"]["served"+s] for s in ("_tp", "_fp"))
    return dict(attempts=len(rows), frauds=positives, raw_alerts=alerts, raw_fp=fp,
                raw_fpr=fp/(len(rows)-positives), raw_per_10000=alerts*10000/len(rows),
                totals=totals, paired=paired, merchants=[[m, c["fifo_tp"], c["fifo_fp"], c["priority_tp"], c["priority_fp"]]
                                                     for m,c in sorted(ledger.items())])


def scored_arms(seed, model):
    offset = (seed - 929) * WIDTH
    original, truth, digest = isolated_fixture(seed, 500, entity_offset=offset)
    verify_namespace(original, seed, offset)
    reference = None
    for arm in ("ordinary", "concentrated"):
        auth, outcomes = (original, truth) if arm == "ordinary" else concentrate(original, truth, offset)
        vectors = features(auth)
        rows = [r for r in auth if START*DAY <= r.ts < STOP*DAY]
        labels = mature_labels(rows, outcomes)
        if reference is not None and reference != labels:
            raise ValueError("Unequal paired cohort")
        reference = labels
        x = np.asarray([vectors[r.id] for r in rows], dtype=np.float32)
        yield arm, digest, rows, labels, np.asarray(model(x), dtype=float), velocity(x)


def evaluate(seed, model):
    arms = {}
    for arm, digest, rows, labels, graph, rule in scored_arms(seed, model):
        arms[arm] = dict(graph=compare(rows, graph, CUT, labels), velocity=compare(rows, rule, RULE, labels))
    return dict(seed=seed, fixture_sha256=digest, arms=arms)


def run():
    dev, outcomes, dev_digest = isolated_fixture(904, 0)
    model = fit_frozen_model(dev, outcomes)
    cohorts = [evaluate(seed, model) for seed in SEEDS]
    pooled = {}
    for arm in ("ordinary", "concentrated"):
        pooled[arm] = {}
        for policy in ("graph", "velocity"):
            records = [c["arms"][arm][policy] for c in cohorts]
            totals = {k: sum((r["totals"][k] for r in records), Counter()) for k in ("fifo", "priority")}
            pairs = sum((r["paired"] for r in records), Counter())
            pos = sum(r["frauds"] for r in records)
            recalls = {k: counts["served_tp"]/pos for k, counts in totals.items()}
            breached = [seed for seed, r in zip(SEEDS, records) if r["raw_fpr"] > .005 or r["raw_per_10000"] > 75]
            pooled[arm][policy] = dict(attempts=sum(r["attempts"] for r in records), frauds=pos, totals=totals,
                                       paired=pairs, served_recall=recalls, breached_seeds=breached)
    return dict(merchant_columns=["merchant", "fifo_tp", "fifo_fp", "priority_tp", "priority_fp"],
                protocol=PLAN, development_sha256=dev_digest, maturity_day=LABEL_AS_OF,
                thresholds=dict(graph=CUT, velocity=RULE), cohorts=cohorts, pooled=pooled, release="hold")


if __name__ == "__main__":
    dest = Path("build/pending-priority.json")
    dest.parent.mkdir(exist_ok=True)
    report = run()
    dest.write_text(json.dumps(report, sort_keys=True, indent=1, allow_nan=False) + "\n")
    print(json.dumps(report["pooled"], indent=2))
