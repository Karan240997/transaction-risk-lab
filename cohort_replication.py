"""Prospectively replicate the locked threshold across fixed synthetic populations."""
import argparse
import json
from pathlib import Path

import numpy as np

from reassess import isolated_fixture
from shadow_queue import CUT, LABEL_AS_OF, counts, fit_frozen_model, outcomes_at, score_requests

SEEDS = range(931, 947)
PROTOCOL = "3781fafb494e6e2e83d1ddebf16e6f5a196b1cc1"
GROUPS = ("overall", "cold", "established")
WIDTH = 1_000_000


def verify_namespace(rows, seed, offset):
    ids = {row.id for row in rows}
    if len(ids) != len(rows) or any(not key.startswith(f"s{seed}:") for key in ids):
        raise ValueError("Duplicate or out-of-namespace event ID")
    for row in rows:
        for key in (row.account, row.device, row.merchant):
            if key is not None and not offset <= key < offset + WIDTH:
                raise ValueError("Entity outside reserved namespace")


def evaluate(seed, model):
    offset = (seed - 929) * WIDTH
    fresh, outcomes, digest = isolated_fixture(seed, 500, entity_offset=offset)
    verify_namespace(fresh, seed, offset)
    rows = score_requests(fresh, model)
    labels = outcomes_at(rows, {o.id: o for o in outcomes})
    if len(labels) != len(rows) or len(rows) != 17_500:
        raise ValueError("Unexpected evaluation population or immature outcome")
    selected = {row.id for row in rows if row.score >= CUT}
    groups = {"overall": rows, "cold": [r for r in rows if r.cold],
              "established": [r for r in rows if not r.cold]}
    metrics = {name: counts(group, selected, labels) for name, group in groups.items()}
    all_rows = metrics["overall"]
    return {"seed": seed, "fixture_sha256": digest, "entity_offset": offset,
            "counts": metrics, "meets_limits": all_rows["fpr"] <= .005 and all_rows["alerts_per_10000"] <= 75}


def summarize(cohorts):
    pooled = {}
    for group in GROUPS:
        cells = {k: sum(row["counts"][group][k] for row in cohorts)
                 for k in ("tp", "fp", "tn", "fn")}
        tp, fp, tn, fn = (cells[k] for k in ("tp", "fp", "tn", "fn"))
        n = tp + fp + tn + fn
        pooled[group] = dict(**cells, n=n, positives=tp + fn, negatives=fp + tn,
                             recall=tp / (tp + fn) if tp + fn else None,
                             fpr=fp / (fp + tn) if fp + tn else None,
                             alerts_per_10000=10_000 * (tp + fp) / n if n else None)

    cold = [row["counts"]["cold"] for row in cohorts]
    tp = np.array([row["tp"] for row in cold])
    positives = np.array([row["positives"] for row in cold])
    draws = np.random.default_rng(931).integers(len(cold), size=(2_000, len(cold)))
    denominators = positives[draws].sum(axis=1)
    valid = denominators > 0
    recall = tp[draws].sum(axis=1)[valid] / denominators[valid]
    seed_count = int((positives > 0).sum())
    adequate = pooled["cold"]["positives"] >= 30 and seed_count >= 8
    return {"pooled": pooled, "cold_evidence": {"seeds_with_positives": seed_count,
            "adequate_by_protocol": adequate, "bootstrap_unit": "seed cohort",
            "replicates": len(draws), "undefined": int((~valid).sum()),
            "recall_95_interval": np.quantile(recall, [.025, .975]).tolist() if len(recall) else None},
            "failed_seeds": [row["seed"] for row in cohorts if not row["meets_limits"]]}


def run():
    development, labels, _ = isolated_fixture(904, 0)
    verify_namespace(development, 904, 0)
    model = fit_frozen_model(development, labels)
    del development, labels
    prior, _, _ = isolated_fixture(921, 500, entity_offset=WIDTH)
    verify_namespace(prior, 921, WIDTH)
    del prior
    cohorts = [evaluate(seed, model) for seed in SEEDS]
    summary = summarize(cohorts)
    root = Path(__file__).resolve().parent / "artifacts"
    history = json.loads((root / "reassessment.json").read_text())
    replication = json.loads((root / "fresh-shift-audit.json").read_text())
    earlier = []
    for seed, metrics in ((905, history["graph_policy"]["test"]),
                          (921, replication["scenarios"]["ordinary"]["raw_cutoff"])):
        earlier.append({"seed": seed, "fpr": metrics["fpr"], "alerts_per_10000": metrics["alerts_per_10000"]})
    return {"protocol": PROTOCOL, "threshold": CUT, "mature_as_of_day": LABEL_AS_OF,
            "cohorts": cohorts, **summary, "historical_context_excluded_from_pool": earlier,
            "replication_decision": "hold" if summary["failed_seeds"] or not summary["cold_evidence"]["adequate_by_protocol"]
                                    else "further prospective review",
            "model_release": "hold"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("build/cohort-replication.json"))
    path = parser.parse_args().output
    report = run()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    print(report["replication_decision"], path)
