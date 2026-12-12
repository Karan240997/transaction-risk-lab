"""Reproducible, synthetic authorization risk experiment; never for real scoring."""
from __future__ import annotations

import argparse
from collections import defaultdict, deque
from dataclasses import dataclass
import heapq
import json
import os
from pathlib import Path
import platform
import time

import numpy as np
import sklearn
from sklearn.metrics import average_precision_score
import xgboost as xgb

DAY = 86_400
MATURITY = 30 * DAY
CUTOFFS = {"train": (0, 70, 100), "validation": (100, 135, 165), "test": (165, 200, 235)}
BASE = ["log_amount_minor", "account_attempts_1h", "account_amount_1h_log", "account_seen", "account_age_days", "hour_sin", "hour_cos"]
GRAPH = ["device_missing", "device_known", "device_accounts_7d", "account_devices_7d", "account_device_seen_7d", "device_attempts_1h"]


@dataclass(frozen=True)
class Authorization:
    id: str
    ts: int
    available: int
    account: int
    device: int | None
    merchant: int
    amount: int


@dataclass(frozen=True)
class Outcome:
    id: str
    label: int
    available: int


def fixture(n=100_000, seed=904, *, stop_day=200, outcome_stop_day=200):
    """Generate authorization and separate outcome tables. All IDs are invented."""
    rng = np.random.default_rng(seed)
    auth, outcome = [], []
    burst_count = rng.integers(2, 10, size=200)
    for i in range(n):
        ts = i * 200 * DAY // n
        day = ts // DAY
        if day >= stop_day:
            break
        # New accounts are added over time; a persistent core creates legitimate history.
        account = int(rng.integers(1400 + 13 * day))
        burst = (i % 211) < burst_count[day]
        if burst:
            account = (day * 13 + int(rng.integers(8))) % (1400 + 13 * day)
        selector = rng.random()
        if selector < .035:
            device = None
        elif burst and selector < .84:
            device = 80_000 + day % 11
        elif selector < .19:
            device = 50_000 + int(rng.integers(50))  # legitimate shared-device pool
        elif selector < .30:
            device = account * 2 + 1
        else:
            device = account * 2
        amount = int(np.clip(rng.lognormal(8.15 + .47 * burst, .9), 75, 320_000))
        merchant = int(rng.integers(120))
        base_prob = .003 + .009 * (amount > 22_000) + .005 * (merchant < 5)
        burst_prob = (.36 if selector < .84 and device is not None else .13)
        p = base_prob + (burst_prob if burst else 0)
        label = int(rng.random() < p)
        available = ts + int(rng.choice([0, 30, 240, 3 * DAY], p=[.72, .19, .06, .03]))
        label_at = ts + MATURITY + int(rng.integers(3 * DAY) if rng.random() < .08 else 0)
        row_id = f"auth_{i:06d}"
        auth.append(Authorization(row_id, ts, available, account, device, merchant, amount))
        if day < outcome_stop_day:
            outcome.append(Outcome(row_id, label, label_at))
    return auth, outcome


def features(auth, sequences=None):
    """Score before insert. Only strictly past and currently available rows count.

    The current authorization payload is synchronously available for scoring;
    'available' models ingestion delay into the historical store, not online
    arrival of the authorization itself. Same-timestamp peers never influence
    each other, even when scored consecutively.
    """
    events = sorted(auth, key=lambda a: (a.ts, a.id))
    arrival = sorted(events, key=lambda a: (a.available, a.ts, a.id))
    pending = []
    idx = 0
    ac, dv = defaultdict(deque), defaultdict(deque)
    first = {}
    out = {}
    for now in events:
        while idx < len(arrival) and arrival[idx].available <= now.ts:
            item = arrival[idx]
            heapq.heappush(pending, (item.ts, item.id, item))
            idx += 1
        while pending and pending[0][0] < now.ts:
            _, _, past = heapq.heappop(pending)
            first[past.account] = min(first.get(past.account, past.ts), past.ts)
            # Order by ingestion, not necessarily event time. Explicitly filter the windows.
            ac[past.account].append(past)
            if past.device is not None:
                dv[past.device].append(past)
        lo = now.ts - 7 * DAY
        acct = ac.get(now.account, ())
        device = dv.get(now.device, ()) if now.device is not None else ()
        for seq in (acct, device):
            while seq and seq[0].ts < lo:
                seq.popleft()
        a1 = [r for r in acct if now.ts - r.ts <= 3600]
        a_devices = {r.device for r in acct if r.ts >= lo and r.device is not None}
        d_accounts = {r.account for r in device if r.ts >= lo}
        d1 = sum(now.ts - r.ts <= 3600 for r in device)
        age = min(365, (now.ts - first[now.account]) / DAY) if now.account in first else 0
        if sequences is not None:
            hist = sorted((r for r in acct if r.ts >= lo), key=lambda r: (r.ts, r.id))[-8:]
            sequences[now.id] = [(0., 0., 0.)] * (8 - len(hist)) + [
                (np.log1p(r.amount) / 12., np.log1p((now.ts-r.ts)/3600) / 6., 1.)
                for r in hist
            ]
        phase = (now.ts % DAY) / DAY * 2 * np.pi
        out[now.id] = (np.log1p(now.amount), len(a1), np.log1p(sum(r.amount for r in a1)),
                       int(now.account in first), age, np.sin(phase), np.cos(phase),
                       int(now.device is None), int(bool(d_accounts)), len(d_accounts), len(a_devices),
                       int(now.device in a_devices), int(d1))
    return out


def split(auth, outcome):
    y = {row.id: row for row in outcome}
    folds = {}
    for name, (start, end, cutoff) in CUTOFFS.items():
        cohort = [a for a in auth if start * DAY <= a.ts < end * DAY]
        rows = [(a, y[a.id].label) for a in cohort if a.id in y and a.ts + MATURITY <= cutoff * DAY
                and y[a.id].available <= cutoff * DAY]  # do not relabel immature rows as negative
        folds[name] = rows
    return folds


def velocity(x):
    """Rule score; higher velocity/amount gets reviewed first."""
    return np.asarray(x[:, 1] + .6 * x[:, 0] + .15 * x[:, 2], dtype=np.float64)


def threshold(y, scores, budget=.005):
    """Maximize validation recall at a fixed FPR cap; keep tied scores together."""
    y, scores = np.asarray(y), np.asarray(scores, dtype=float)
    if not 0 <= budget <= 1 or len(y) != len(scores) or not np.isfinite(scores).all():
        raise ValueError("invalid operating-point input")
    negatives = sorted(scores[y == 0], reverse=True)
    if not negatives:
        raise ValueError("cannot fit FPR without negatives")
    slots = int(np.floor(len(negatives) * budget))
    return float(np.nextafter(negatives[slots], float("inf"))) if slots < len(negatives) else float(scores.min())


def stats(y, scores, cut):
    flag = scores >= cut
    tp = int(np.sum(flag & (y == 1))); fp = int(np.sum(flag & (y == 0)))
    pos = int(np.sum(y == 1)); neg = len(y) - pos
    return {"n": len(y), "tp": tp, "fp": fp, "tn": neg-fp, "fn": pos-tp,
            "fpr": fp / neg if neg else None, "recall": tp / pos if pos else None,
            "alerts_per_10000": 10000 * float(flag.mean()) if len(y) else None,
            "pr_auc_average_precision": float(average_precision_score(y, scores)) if pos else None}


def bootstrap(accounts, y, scores, cut, seed, repeats=200, *, include_demand=False):
    """Account-cluster percentile intervals for fixed decision threshold."""
    _, ids = np.unique(accounts, return_inverse=True)
    groups = int(ids.max()) + 1
    flag = scores >= cut
    masks = [(y == 1), (y == 0), (y == 1) & flag, (y == 0) & flag]
    counts = np.stack([np.bincount(ids, weights=mask.astype(int), minlength=groups) for mask in masks])
    rng = np.random.default_rng(seed)
    draws = [[], []]
    demand = []
    for _ in range(repeats):
        p, n, tp, fp = counts[:, rng.integers(groups, size=groups)].sum(axis=1)
        if p:
            draws[0].append(tp/p)
        if n:
            draws[1].append(fp/n)
        if include_demand:
            demand.append(10_000 * (tp + fp) / (p + n))
    result = {"repeat_count": repeats, "unique_accounts": groups, **{
        name: np.quantile(draw, [.025, .975]).tolist() if draw else None
        for name, draw in zip(("recall_95_interval", "fpr_95_interval"), draws)}}
    if include_demand:
        result["alerts_per_10000_95_interval"] = np.quantile(demand, [.025, .975]).tolist()
    return result


def predict_time(fn, x):
    for row in x[:30]:
        fn(row[None, :])
    ms = []
    for row in x[:350]:
        start = time.perf_counter_ns()
        fn(row[None, :])
        ms.append((time.perf_counter_ns() - start) / 1e6)
    return {"n": len(ms), "p95_ms": float(np.quantile(ms, .95)), "samples_ms": ms}


def run(n, seed, output, benchmark=True):
    auth, outcomes = fixture(n, seed)
    sequences = {}
    f = features(auth, sequences)
    folds = split(auth, outcomes)
    views = {key: (np.asarray([f[a.id] for a, _ in rows], dtype=np.float32),
                   np.asarray([y for _, y in rows], dtype=np.int8))
             for key, rows in folds.items()}
    train_x, train_y = views["train"]
    val_x, val_y = views["validation"]
    test_x, test_y = views["test"]
    accounts = np.asarray([a.account for a, _ in folds["test"]])
    from sequence_model import fit_encoder
    seq_truth = {key: np.asarray([sequences[a.id] for a, _ in rows], dtype=np.float32)
                 for key, rows in folds.items()}
    report, timings, case_data = {}, {}, {}
    for name, width in (("velocity", len(BASE)), ("xgboost_base", len(BASE)), ("xgboost_graph", len(BASE) + len(GRAPH)), ("pytorch_sequence", len(BASE))):
        matrices = {fold: np.ascontiguousarray(data[0][:, :width]) for fold, data in views.items()}
        if name == "pytorch_sequence":
            matrices = {fold: np.ascontiguousarray(np.column_stack((matrix, seq_truth[fold].reshape(len(matrix), -1))))
                        for fold, matrix in matrices.items()}
            fn, model_bytes = fit_encoder(matrices["train"], train_y, seed, width)
        elif name == "velocity":
            fn, model_bytes = velocity, 0  # rules have no serialized estimator
        else:
            model = xgb.XGBClassifier(n_estimators=120, max_depth=4, n_jobs=1,
                                      learning_rate=.075, subsample=.87,
                                      scale_pos_weight=8.0, random_state=seed,
                                      tree_method="hist", eval_metric="logloss")
            model.fit(np.ascontiguousarray(train_x[:, :width]), train_y)
            booster = model.get_booster()
            fn = booster.inplace_predict
            model_bytes = len(booster.save_raw(raw_format="ubj"))
        val = fn(matrices["validation"]).astype("float64")
        test = fn(matrices["test"]).astype("float64")
        cut = threshold(val_y, val)
        assert stats(val_y, val, cut)["fpr"] <= .005
        segment = {"new": test_x[:, 3] == 0, "established": test_x[:, 3] == 1}
        report[name] = {"validation": stats(val_y, val, cut), "test": stats(test_y, test, cut),
                        "test_by_account": {k: stats(test_y[m], test[m], cut) for k, m in segment.items() if any(m)},
                        "test_account_cluster_bootstrap": bootstrap(accounts, test_y, test, cut, seed),
                        "threshold": cut, "serialized_estimator_bytes": model_bytes}
        if benchmark:
            timings[name] = predict_time(fn, matrices["test"])
        case_data[name] = {"review": (test >= cut).tolist(), "scores": test.tolist()}
    # Pick only using historical validation results. Ties go to the simpler model.
    selected = max(report, key=lambda k: report[k]["validation"]["recall"] or 0)
    cases = []
    # Include reproducible examples across 4 decision/outcome cells; not a random sample.
    for actual in (0, 1):
        for decision in (False, True):
            indexes = [i for i, y in enumerate(test_y) if y == actual and case_data[selected]["review"][i] == decision][:4]
            for i in indexes:
                auth, y = folds["test"][i]
                cases.append({"id": auth.id, "day": auth.ts // DAY, "amount_minor": auth.amount,
                              "mature_outcome": y, "visible_sequence": sequences[auth.id], "features": dict(zip(BASE+GRAPH, map(float,test_x[i]))),
                              "decisions": {k: {"review": v["review"][i], "score": v["scores"][i]} for k,v in case_data.items()}})
    report = {"schema_version": 1, "fixture_size": n, "seed": seed,
              "maturity_days": 30, "cutoffs_days": CUTOFFS, "selection": selected,
              "validation_fpr_cap": .005, "models": report,
              "fixture_type": "synthetic", "illustrative_cases": cases}
    output.mkdir(parents=True, exist_ok=True)
    (output / "report.json").write_text(json.dumps(report, indent=2, allow_nan=False)+"\n")
    if benchmark:
        cpu = platform.processor()
        try:
            cpu = next(line.split(":", 1)[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines() if line.startswith("model name"))
        except (OSError, StopIteration):
            pass
        bench = {"python": platform.python_version(), "platform": platform.platform(),
                 "cpu": cpu, "logical_cpu_count": os.cpu_count(), "numpy": np.__version__,
                 "sklearn": sklearn.__version__, "xgboost": xgb.__version__, "torch": __import__("torch").__version__, "seed": seed,
                 "fixture_size": n, "mode": "single-row CPU prediction after warmup, excludes features and transport",
                 "latency": timings}
        (output / "benchmark.json").write_text(json.dumps(bench,indent=2)+"\n")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--n", type=int, default=100_000)
    parser.add_argument("--seed", type=int, default=904)
    parser.add_argument("--output", type=Path, default=Path("artifacts"))
    parser.add_argument("--skip-benchmark", action="store_true")
    args = parser.parse_args()
    if args.n < 5000:
        parser.error("--n must be at least 5000")
    report = run(args.n, args.seed, args.output, not args.skip_benchmark)
    for name, r in report["models"].items():
        t = r["test"]; v = r["validation"]
        print(f"{name:16} validation FPR {v['fpr']:.3%}; test n={t['n']:,}, FPR {t['fpr']:.3%}, recall {t['recall']:.3%}, TP/FP={t['tp']}/{t['fp']}")
    print(f"Selected on validation: {report['selection']}. Synthetic fixture only.")


if __name__ == "__main__":
    main()
