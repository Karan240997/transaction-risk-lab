"""Compare the locked development merchant replacement to two policies on mature holdouts."""
import argparse
from fractions import Fraction
import json
from pathlib import Path

import numpy as np

from chronological_cap import CELLS, cold_recall_change, compare_operating_limits, metrics
from cohort_replication import WIDTH, verify_namespace
from merchant_volume import DEVICE, FIELDS, classify, measure, merchant_history
from reassess import isolated_fixture
from risk_lab import DAY, MATURITY, bootstrap, features
from shadow_queue import LABEL_AS_OF, START, STOP, counts, fit_frozen_model

PROTOCOL = "a541e0619710057c826431d314326f7277f5f318"
LOCK = Fraction(6731, 1406)
SEEDS = range(1033, 1057)
POLICIES = ("graph", "amount", "merchant")
GROUPS = ("overall", "cold", "established")


def mature_labels(rows, outcomes, expected=17_500):
    by_id = {o.id: o for o in outcomes}
    as_of = LABEL_AS_OF * DAY
    labels = {r.id: by_id[r.id].label for r in rows if r.id in by_id and
              r.ts + MATURITY <= as_of and by_id[r.id].available <= as_of}
    if len(rows) != expected or len(labels) != expected:
        raise ValueError("Expected the full prespecified population with distinct, mature labels")
    return labels


def target_counts(candidates, selected, labels):
    counts_by_device = {}
    for device in DEVICE:
        target = [key for key, d, _, _ in candidates if d == device]
        supported = [key for key, d, _, ratio in candidates if d == device and ratio is not None]
        flagged = selected.intersection(target)
        counts_by_device[device] = dict(target=len(target), target_fraud=sum(labels[k] for k in target),
                                        supported=len(supported), supported_fraud=sum(labels[k] for k in supported),
                                        flagged=len(flagged), flagged_fraud=sum(labels[k] for k in flagged))
    return counts_by_device


def evaluate(seed, model):
    offset = (seed - 930) * WIDTH
    auth, outcomes, digest = isolated_fixture(seed, 500, entity_offset=offset)
    verify_namespace(auth, seed, offset)
    snapshots = features(auth)
    rows = [a for a in auth if START * DAY <= a.ts < STOP * DAY]
    window = classify(rows, snapshots, model, merchant_history(auth))
    assessment = measure(window, LOCK)
    graph = set(assessment["graph_ids"])
    extras = {"amount": set(assessment["prior_amount_ids"]), "merchant": set(assessment["merchant_ids"])}
    if extras["amount"] & extras["merchant"] or graph & (extras["amount"] | extras["merchant"]):
        raise ValueError("Expected disjoint graph and fallback routes")
    selected = {"graph": graph, **{k: graph | ids for k, ids in extras.items()}}
    labels = mature_labels(rows, outcomes)
    known = FIELDS.index("account_seen")
    groups = {"overall": rows, "cold": [a for a in rows if not snapshots[a.id][known]],
              "established": [a for a in rows if snapshots[a.id][known]]}
    policies = {}
    for policy, ids in selected.items():
        policies[policy] = {}
        for group, members in groups.items():
            result = counts(members, ids, labels)
            cells = {k: result[k] for k in CELLS}
            policies[policy][group] = dict(**metrics(cells), fpr=result["fpr"])
    intervals = bootstrap(np.array([a.account for a in rows]), np.array([labels[a.id] for a in rows]),
                          np.array([a.id in selected["merchant"] for a in rows]), .5, seed, include_demand=True)
    ledger = {k: [dict(id=i, fraud=labels[i]) for i in sorted(ids)] for k, ids in extras.items()}
    return dict(seed=seed, fixture_sha256=digest, entity_offset=offset, policies=policies,
                targets=target_counts(window["targets"], extras["merchant"], labels), extra_decisions=ledger,
                extra_alerts_per_10000={k: 10_000 * len(ids) / len(rows) for k, ids in extras.items()},
                merchant_account_bootstrap=intervals)


def summarize(cohorts):
    pooled, global_failures = compare_operating_limits(cohorts, POLICIES, groups=GROUPS)
    totals = {}
    for device in DEVICE:
        totals[device] = {k: sum(c["targets"][device][k] for c in cohorts) for k in cohorts[0]["targets"][device]}
    extra_failures = {p: [c["seed"] for c in cohorts if c["extra_alerts_per_10000"][p] > 5]
                      for p in ("amount", "merchant")}
    coverage_failures = []
    for c in cohorts:
        target = sum(v["target"] for v in c["targets"].values())
        supported = sum(v["supported"] for v in c["targets"].values())
        if not target or supported * 5 < target * 4:
            coverage_failures.append(c["seed"])
    evidence = {p: cold_recall_change(cohorts, p, "merchant", 1033) for p in ("graph", "amount")}
    improved = all(pooled["merchant"]["cold"]["tp"] > pooled[p]["cold"]["tp"] for p in ("graph", "amount"))
    failed = sorted({c["seed"] for c in global_failures["merchant"]} |
                    set(extra_failures["merchant"]) | set(coverage_failures))
    passed = not failed and improved and evidence["graph"]["cold_sample_adequate"]
    return dict(pooled=pooled, targets=totals, global_failures=global_failures, extra_failures=extra_failures,
                coverage_failures=coverage_failures, merchant_failed_seeds=failed, cold_recall_change=evidence,
                next_step="further shadow evaluation" if passed else "hold", model_release="hold")


def run():
    auth, outcomes, digest = isolated_fixture(904, 0)
    verify_namespace(auth, 904, 0)
    model = fit_frozen_model(auth, outcomes)
    cohorts = [evaluate(seed, model) for seed in SEEDS]
    return dict(protocol=PROTOCOL, training_fixture_sha256=digest, merchant_ratio_cutoff=str(LOCK),
                label_as_of_day=LABEL_AS_OF, summary=summarize(cohorts), cohorts=cohorts)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("build/merchant-holdout.json"))
    path = parser.parse_args().output
    report = run()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    s = report["summary"]
    for policy, group in s["pooled"].items():
        print(policy, "overall", group["overall"]["tp"], group["overall"]["fp"], "cold", group["cold"]["tp"])
    print(s["next_step"], "failed seeds", s["merchant_failed_seeds"])
