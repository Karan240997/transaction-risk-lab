"""Run the preregistered graph policy against one independent synthetic cohort."""
import argparse
from dataclasses import astuple, replace
import hashlib
import json
from pathlib import Path

import numpy as np
import xgboost as xgb

from risk_lab import DAY, MATURITY, bootstrap, features, fixture, split, stats, threshold, velocity

PROTOCOL = "469844da307f0b97b56f07e7cfe5a3b2af6136f5"
CAP = 75
TARGETS = (.002, .003, .004)


def summarize(labels, scores, cut):
    result = stats(labels, scores, cut)
    result["false_alarms_per_10000"] = 10000 * result["fp"] / len(labels) if len(labels) else None
    return result


def select(labels, scores):
    candidates = []
    for target in TARGETS:
        cut = threshold(labels, scores, target)
        metrics = summarize(labels, scores, cut)
        candidates.append({"target": target, "threshold": cut, "validation": metrics})
    eligible = [c for c in candidates if c["validation"]["alerts_per_10000"] <= CAP]
    chosen = max(eligible, key=lambda c: (c["validation"]["recall"] or 0,
                 -c["validation"]["alerts_per_10000"], c["threshold"])) if eligible else None
    return chosen, candidates


def isolated_fixture(seed, day_offset, *, entity_offset=0):
    auth, outcomes = fixture(100_000, seed)
    prefix = f"s{seed}:"
    shift = day_offset * DAY
    auth = [replace(a, id=prefix + a.id, ts=a.ts+shift, available=a.available+shift,
                    account=a.account+entity_offset, merchant=a.merchant+entity_offset,
                    device=None if a.device is None else a.device+entity_offset) for a in auth]
    outcomes = [replace(o, id=prefix+o.id, available=o.available+shift) for o in outcomes]
    digest = hashlib.sha256()
    for table, records in (("authorization", auth), ("outcome", outcomes)):
        for record in records:
            digest.update(json.dumps([table, *astuple(record)], separators=(",", ":")).encode())
            digest.update(b"\n")
    return auth, outcomes, digest.hexdigest()


def fresh_rows(auth, outcomes):
    labels = {o.id: o for o in outcomes}
    return [(a, labels[a.id].label) for a in auth
            if 415*DAY <= a.ts < 450*DAY and a.id in labels and a.ts + MATURITY <= 485*DAY
            and labels[a.id].available <= 485*DAY]


def view(rows, history):
    return (np.array([history[a.id] for a, _ in rows], dtype=np.float32),
            np.array([y for _, y in rows], dtype=np.int8))


def metrics(rows, x, y, scores, cut):
    by_account = {}
    for name, mask in (("cold_start", x[:, 3] == 0), ("established", x[:, 3] == 1)):
        by_account[name] = summarize(y[mask], scores[mask], cut)
    accounts = np.asarray([a.account for a, _ in rows])
    fp_indexes = np.flatnonzero((scores >= cut) & (y == 0))
    example = None
    if len(fp_indexes):
        i = fp_indexes[0]
        example = {"id": rows[i][0].id, "day": rows[i][0].ts // DAY, "score": float(scores[i]),
                   "label": int(y[i]), "threshold": cut}
    return {"threshold": cut, "test": summarize(y, scores, cut), "by_account": by_account,
            "account_bootstrap": bootstrap(accounts, y, scores, cut, seed=905, repeats=200),
            "first_false_alarm": example}


def fit_graph(train_x, train_y):
    graph = xgb.XGBClassifier(n_estimators=120, max_depth=4, n_jobs=1, learning_rate=.075,
                               subsample=.87, scale_pos_weight=8.0, random_state=904,
                               tree_method="hist", eval_metric="logloss")
    graph.fit(train_x, train_y)
    return graph.get_booster().inplace_predict


def run():
    source, old_labels, old_hash = isolated_fixture(904, 0)
    # Pass development-only rows and labels into the fold builder. No historical test view is read.
    trainable = [a for a in source if a.ts < 135*DAY]
    train_ids = {a.id for a in trainable}
    old_folds = split(trainable, [o for o in old_labels if o.id in train_ids])
    history = features(trainable)
    train_x, train_y = view(old_folds["train"], history)
    val_x, val_y = view(old_folds["validation"], history)
    predict = fit_graph(train_x, train_y)
    selected, candidates = select(val_y, predict(val_x).astype(np.float64))
    rule_cut = threshold(val_y, velocity(val_x))
    result = {"protocol_commit": PROTOCOL, "old_fixture_sha256": old_hash, "development_n": len(val_y),
              "training_n": len(train_y), "threshold_candidates": candidates, "selection": selected,
              "versions": {"numpy": np.__version__, "xgboost": xgb.__version__}}
    if selected is None:
        return {**result, "decision": "hold", "reason": "No validation candidate fits the review capacity."}
    fresh, outcomes, fresh_hash = isolated_fixture(905, 250)
    rows = fresh_rows(fresh, outcomes)
    test_x, test_y = view(rows, features(fresh))
    gr = metrics(rows, test_x, test_y, predict(test_x).astype(np.float64), selected["threshold"])
    vr = metrics(rows, test_x, test_y, velocity(test_x), rule_cut)
    tests = {"observed_fpr_at_most_0.005": gr["test"]["fpr"] <= .005,
             "alerts_per_10000_at_most_75": gr["test"]["alerts_per_10000"] <= CAP,
             "matches_rule_recall": gr["test"]["recall"] >= vr["test"]["recall"]}
    return {**result, "fresh_fixture_sha256": fresh_hash, "fresh_seed": 905,
            "day_boundaries": [415, 450, 485], "velocity_rule": vr, "graph_policy": gr,
            "decision_checks": tests, "decision": "replicate" if all(tests.values()) else "hold"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("build/reassessment.json"))
    args = parser.parse_args()
    result = run()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False)+"\n")
    print(result["decision"], args.output)
