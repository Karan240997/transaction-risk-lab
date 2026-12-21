"""Replay frozen fraud thresholds under a shared six-hour review budget."""
from collections import Counter, defaultdict
from dataclasses import replace
import json
from pathlib import Path

import numpy as np

from cohort_replication import WIDTH, verify_namespace
from merchant_holdout import mature_labels
from merchant_threshold_study import RULE
from reassess import isolated_fixture
from risk_lab import DAY, features, velocity
from shadow_queue import CUT, LABEL_AS_OF, START, STOP, fit_frozen_model

PLAN = "d424c34cd92ee0bfb6e56c1c9b60345605e3d08f"
SEEDS = range(1811, 1815)
RATE_FIELDS = ("raw_fpr", "raw_alerts_per_10000", "review_yield", "effective_recall")
BUCKET = DAY // 4
FIELDS = ("attempts", "frauds", "raw_alerts", "reviewed_tp", "reviewed_fp", "dropped_tp", "dropped_fp")


def concentrate(auth, outcomes, offset):
    """Change merchant and clock only, preserving each event's original delays."""
    shifts = {}
    shifted = []
    for row in auth:
        if row.merchant < offset + 60:
            within = row.ts % DAY
            delta = within // 24 - within
            shifts[row.id] = delta
            row = replace(row, merchant=offset, ts=row.ts + delta, available=row.available + delta)
        shifted.append(row)
    return shifted, [replace(o, available=o.available + shifts.get(o.id, 0)) for o in outcomes]


def queue(rows, alerted):
    """Reserve the single service slot in each bucket for its first candidate."""
    occupied = set()
    reviewed = set()
    for row in rows:  # event time and ID order
        bucket = row.ts // BUCKET
        if row.id in alerted and bucket not in occupied:
            reviewed.add(row.id)
            occupied.add(bucket)
    return reviewed


def rates(c):
    reviewed = c["reviewed_tp"] + c["reviewed_fp"]
    legitimate = c["attempts"] - c["frauds"]
    return dict(raw_fpr=(c["reviewed_fp"] + c["dropped_fp"]) / legitimate if legitimate else None,
                raw_alerts_per_10000=10000 * c["raw_alerts"] / c["attempts"],
                review_yield=c["reviewed_tp"] / reviewed if reviewed else None,
                effective_recall=c["reviewed_tp"] / c["frauds"] if c["frauds"] else None)


def measure(rows, labels, flags):
    alerted = {r.id for r, flag in zip(rows, flags, strict=True) if flag}
    reviewed = queue(rows, alerted)
    merchants = defaultdict(Counter)
    for row in rows:
        c = merchants[row.merchant]
        c["attempts"] += 1
        c["frauds"] += labels[row.id]
        if row.id in alerted:
            c["raw_alerts"] += 1
            stage = "reviewed" if row.id in reviewed else "dropped"
            c[stage + ("_tp" if labels[row.id] else "_fp")] += 1
    total = {k: sum(c[k] for c in merchants.values()) for k in FIELDS}
    assert len(reviewed) <= (STOP - START) * 4
    assert total["raw_alerts"] == sum(total[k] for k in FIELDS[3:])
    # Fixed column order keeps the per-merchant ledger compact and reproducible.
    ledger = [[m, *(c[k] for k in FIELDS), *rates(c).values()] for m, c in sorted(merchants.items())]
    return dict(total=total, rates=rates(total), merchants=ledger)


def evaluate(seed, model):
    offset = (seed - 929) * WIDTH
    original, outcomes, digest = isolated_fixture(seed, 500, entity_offset=offset)
    verify_namespace(original, seed, offset)
    arms = {}
    original_labels = None
    for arm in ("ordinary", "concentrated"):
        auth, truth = (original, outcomes) if arm == "ordinary" else concentrate(original, outcomes, offset)
        snapshots = features(auth)
        rows = sorted((r for r in auth if START * DAY <= r.ts < STOP * DAY), key=lambda r:(r.ts, r.id))
        labels = mature_labels(rows, truth)
        if original_labels is not None and original_labels != labels:
            raise ValueError("Shift changed mature cohort membership or outcomes")
        original_labels = labels
        x = np.asarray([snapshots[r.id] for r in rows], dtype=np.float32)
        arms[arm] = dict(graph=measure(rows, labels, np.asarray(model(x), dtype=float) >= CUT),
                         velocity=measure(rows, labels, velocity(x) >= RULE))
    return dict(seed=seed, original_fixture_sha256=digest, arms=arms)


def run():
    development, outcomes, digest = isolated_fixture(904, 0)
    model = fit_frozen_model(development, outcomes)
    cohorts = [evaluate(seed, model) for seed in SEEDS]
    pooled = {}
    for arm in ("ordinary", "concentrated"):
        pooled[arm] = {}
        for policy in ("graph", "velocity"):
            total = Counter()
            breaches = []
            for cohort in cohorts:
                result = cohort["arms"][arm][policy]
                total.update(result["total"])
                if result["rates"]["raw_fpr"] > .005 or result["rates"]["raw_alerts_per_10000"] > 75:
                    breaches.append(cohort["seed"])
            pooled[arm][policy] = dict(total=total, rates=rates(total), breached_seeds=breaches)
    return dict(protocol=PLAN, thresholds=dict(graph=CUT, velocity=RULE), development_sha256=digest,
                mature_as_of_day=LABEL_AS_OF, merchant_columns=["merchant", *FIELDS, *RATE_FIELDS],
                cohorts=cohorts, pooled=pooled, model_release="hold")


if __name__ == "__main__":
    dest = Path("build/merchant-capacity-study.json")
    dest.parent.mkdir(exist_ok=True)
    result = run()
    dest.write_text(json.dumps(result, indent=1, allow_nan=False) + "\n")
    print(json.dumps(result["pooled"], indent=2))
