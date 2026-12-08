"""Evaluate a development-calibrated fallback for cold account authorizations."""
import argparse
import json
from pathlib import Path

import numpy as np

from cohort_replication import WIDTH, verify_namespace
from reassess import isolated_fixture
from shadow_queue import CUT, counts, fit_frozen_model, outcomes_at, score_requests

PROTOCOL = "4d7797bd7acf908ef888b32902c7a0f42b7e474f"
SEEDS = range(961, 985)
POLICIES = ("graph", "fallback")


def calibrate(rows, amounts):
    budget = len(rows) * 5 // 10_000
    eligible = sorted((amounts[r.id] for r in rows if r.cold and r.score < CUT), reverse=True)
    cutoff = eligible[budget] if budget < len(eligible) else 0
    return {"attempts": len(rows), "eligible": len(eligible), "budget": budget,
            "amount_cutoff_minor": cutoff, "selected": sum(v > cutoff for v in eligible)}


def compare(rows, amounts, labels, cutoff):
    graph = {r.id for r in rows if r.score >= CUT}
    cold = [r for r in rows if r.cold]
    additional = {r.id for r in cold if r.id not in graph and amounts[r.id] > cutoff}
    result = {}
    for name, selected in zip(POLICIES, (graph, graph | additional), strict=True):
        result[name] = {"overall": counts(rows, selected, labels), "cold": counts(cold, selected, labels)}
    result["added"] = len(additional)
    result["added_per_10000"] = 10_000 * len(additional) / len(rows)
    return result


def summarize(cohorts):
    pooled = {}
    for policy in POLICIES:
        pooled[policy] = {}
        for group in ("overall", "cold"):
            cells = {k: sum(c[policy][group][k] for c in cohorts) for k in ("tp", "fp", "tn", "fn")}
            tp, fp, tn, fn = (cells[k] for k in ("tp", "fp", "tn", "fn"))
            n = sum(cells.values())
            pooled[policy][group] = dict(**cells, n=n, positives=tp+fn, negatives=fp+tn,
                                         recall=tp/(tp+fn) if tp+fn else None,
                                         fpr=fp/(tn+fp) if tn+fp else None,
                                         alerts_per_10000=10_000*(tp+fp)/n if n else None)
    cold_positives = np.array([c["graph"]["cold"]["positives"] for c in cohorts])
    gained = np.array([c["fallback"]["cold"]["tp"] - c["graph"]["cold"]["tp"] for c in cohorts])
    draws = np.random.default_rng(961).integers(len(cohorts), size=(2000, len(cohorts)))
    denom = cold_positives[draws].sum(axis=1)
    valid = denom > 0
    lift = gained[draws].sum(axis=1)[valid] / denom[valid]
    global_failures = {p: [c["seed"] for c in cohorts if c[p]["overall"]["fpr"] > .005
                           or c[p]["overall"]["alerts_per_10000"] > 75] for p in POLICIES}
    extra_failures = [c["seed"] for c in cohorts if c["added_per_10000"] > 5]
    adequate = cold_positives.sum() >= 30 and np.count_nonzero(cold_positives) >= 8
    qualifies = adequate and gained.sum() > 0 and not global_failures["fallback"] and not extra_failures
    return {"pooled": pooled, "global_limit_failures": global_failures,
            "additional_budget_failures": extra_failures, "cold_positive_seeds": int(np.count_nonzero(cold_positives)),
            "cold_sample_adequate": bool(adequate), "undefined_resamples": int((~valid).sum()),
            "cold_incremental_recall_seed_bootstrap_95": np.quantile(lift,[.025,.975]).tolist() if len(lift) else None,
            "fallback_decision": "further shadow evaluation" if qualifies else "hold", "model_release": "hold"}


def fit_development():
    development, training_labels, digest = isolated_fixture(904, 0)
    verify_namespace(development, 904, 0)
    model = fit_frozen_model(development, training_labels)
    validation = score_requests(development, model, start_day=100, stop_day=135)
    calibration = calibrate(validation, {a.id: a.amount for a in development})
    return model, calibration, digest


def evaluate_seed(seed, model, cutoff):
    offset = (seed - 930) * WIDTH
    authorizations, outcomes, fixture_sha = isolated_fixture(seed, 500, entity_offset=offset)
    verify_namespace(authorizations, seed, offset)
    rows = score_requests(authorizations, model)
    labels = outcomes_at(rows, {o.id: o for o in outcomes})
    if len(rows) != 17_500 or len(labels) != len(rows):
        raise ValueError("Unexpected population or unavailable mature outcomes")
    result = compare(rows, {a.id: a.amount for a in authorizations}, labels, cutoff)
    return dict(seed=seed, fixture_sha256=fixture_sha, entity_offset=offset, **result)


def run():
    model, calibration, digest = fit_development()
    cohorts = [evaluate_seed(seed, model, calibration["amount_cutoff_minor"]) for seed in SEEDS]
    return dict(protocol=PROTOCOL, graph_cutoff=CUT, development_sha256=digest, calibration=calibration,
                cohorts=cohorts, **summarize(cohorts))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--output", type=Path, default=Path("build/cold-fallback.json"))
    path = cli.parse_args().output
    result = run()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    print(result["fallback_decision"], path)
