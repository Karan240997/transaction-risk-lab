"""Prospective paired comparison of two frozen policies on disjoint synthetic cohorts."""
import argparse
from collections import Counter
import json
from pathlib import Path

import numpy as np

from chronological_cap import CELLS, metrics
from cohort_replication import WIDTH, verify_namespace
from merchant_holdout import mature_labels
from reassess import isolated_fixture
from risk_lab import BASE, DAY, features, velocity
from shadow_queue import CUT, LABEL_AS_OF, START, STOP, fit_frozen_model

PLAN = "https://github.com/Karan240997/transaction-risk-lab/issues/1#issuecomment-7880813385"
SEEDS = range(1801, 1809)
RULE = 7.3548340797424325
GROUPS = ("overall", "high_volume", "cold")


def high_volume(auth, start=START * DAY):
    counts = Counter(a.merchant for a in auth if a.available < start and a.ts < start)
    return sorted(counts, key=lambda m: (-counts[m], m))[:12]


def cells(labels, selected):
    return dict(tp=int(sum(labels & selected)), fp=int(sum(~labels & selected)),
                tn=int(sum(~labels & ~selected)), fn=int(sum(labels & ~selected)))


def report_cells(c):
    result = metrics(c)
    result["fpr"] = c["fp"] / result["legitimate"] if result["legitimate"] else None
    return result


def describe(labels, graph, rule):
    return dict(graph=report_cells(cells(labels, graph)), rule=report_cells(cells(labels, rule)),
                paired_frauds=dict(both=int(sum(labels & graph & rule)),
                                   graph_only=int(sum(labels & graph & ~rule)),
                                   rule_only=int(sum(labels & ~graph & rule)),
                                   neither=int(sum(labels & ~graph & ~rule))))


def evaluate(seed, model):
    offset = (seed - 929) * WIDTH
    auth, outcomes, digest = isolated_fixture(seed, 500, entity_offset=offset)
    verify_namespace(auth, seed, offset)
    merchants = high_volume(auth)
    snapshots = features(auth)
    rows = [a for a in auth if START * DAY <= a.ts < STOP * DAY]
    x = np.array([snapshots[a.id] for a in rows], dtype=np.float32)
    graph = np.asarray(model(x), dtype=np.float64) >= CUT
    rule = velocity(x) >= RULE
    masks = dict(overall=np.ones(len(rows), dtype=bool), cold=x[:, BASE.index("account_seen")] == 0,
                 high_volume=np.isin([a.merchant for a in rows], merchants))
    labels_by_id = mature_labels(rows, outcomes)
    labels = np.array([labels_by_id[a.id] for a in rows], dtype=bool)
    return dict(seed=seed, fixture_sha256=digest, high_volume_merchants=merchants,
                groups={k: describe(labels[m], graph[m], rule[m]) for k, m in masks.items()})


def summarize(cohorts):
    draws = np.random.default_rng(1801).integers(len(cohorts), size=(2000, len(cohorts)))
    pooled = {}
    for group in GROUPS:
        samples = [c["groups"][group] for c in cohorts]
        paired = {k: sum(s["paired_frauds"][k] for s in samples) for k in samples[0]["paired_frauds"]}
        positives = np.array([s["graph"]["frauds"] for s in samples])
        gain = np.array([s["paired_frauds"]["graph_only"] - s["paired_frauds"]["rule_only"] for s in samples])
        denominator = positives[draws].sum(axis=1)
        valid = denominator > 0
        changes = gain[draws].sum(axis=1)[valid] / denominator[valid]
        pooled[group] = {p: report_cells({k: sum(s[p][k] for s in samples) for k in CELLS})
                         for p in ("graph", "rule")}
        pooled[group].update(paired_frauds=paired,
                             recall_delta=float(gain.sum()/positives.sum()) if positives.sum() else None,
                             recall_delta_95=np.quantile(changes, [.025,.975]).tolist() if len(changes) else None,
                             undefined_bootstraps=int(sum(~valid)), seeds_with_fraud=int(sum(positives > 0)),
                             sparse=bool(positives.sum() < 30 or sum(positives > 0) < 6))
    failed = {}
    for policy in ("graph", "rule"):
        failed[policy] = [c["seed"] for c in cohorts
                          if (c["groups"]["overall"][policy]["fpr"] > .005 or
                              c["groups"]["overall"][policy]["alerts_per_10000"] > 75)]
    return dict(pooled=pooled, failed_seeds=failed, decision={p: "hold" if seeds else "further shadow evaluation"
                                                              for p,seeds in failed.items()})


def run():
    development, outcomes, digest = isolated_fixture(904, 0)
    model = fit_frozen_model(development, outcomes)
    cohorts = [evaluate(seed, model) for seed in SEEDS]
    return dict(protocol=PLAN, graph_threshold=CUT, rule_threshold=RULE, development_sha256=digest,
                mature_as_of_day=LABEL_AS_OF, cohorts=cohorts, **summarize(cohorts), model_release="hold")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("build/merchant-threshold-study.json"))
    path = parser.parse_args().output
    report = run()
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    print(report["decision"], path)
