"""Measure merchant history coverage and raw demand on chronological development windows."""
import argparse
from bisect import bisect_left
from collections import Counter, defaultdict
from fractions import Fraction
import hashlib
import json
from pathlib import Path

import numpy as np

from chronological_cap import AMOUNT_CUTOFF
from risk_lab import BASE, DAY, GRAPH, features, fixture
from shadow_queue import CUT, fit_frozen_model

PROTOCOL = "9f0a842cf874769ab0259b9843db53107936a28b"
CAL_START, VERIFY_START, STOP = 100, 120, 135
MIN_PRIORS = 20
FIELDS = BASE + GRAPH
DEVICE = ("missing", "present_without_link")
SUPPORT = ("missing_merchant", "insufficient_history", "supported")


def merchant_history(rows):
    history = defaultdict(list)
    for row in rows:
        if row.merchant is not None and row.amount > 0:
            history[row.merchant].append((row.ts, row.available, row.amount))
    for observations in history.values():
        observations.sort()
    return history


def merchant_signal(row, history):
    if row.merchant is None:
        return "missing_merchant", None
    observations = history.get(row.merchant, [])
    start = bisect_left(observations, (row.ts - 7 * DAY,))
    stop = bisect_left(observations, (row.ts,))
    amounts = sorted(amount for _, available, amount in observations[start:stop] if available <= row.ts)
    if len(amounts) < MIN_PRIORS:
        return "insufficient_history", None
    middle = len(amounts) // 2
    median_twice = amounts[(len(amounts) - 1) // 2] + amounts[middle]
    return "supported", Fraction(2 * row.amount, median_twice)


def classify(rows, snapshots, model, history):
    values = np.asarray([snapshots[a.id] for a in rows], dtype=np.float32)
    scores = model(values)
    known, linked = (FIELDS.index(name) for name in ("account_seen", "device_known"))
    graph, prior_amount, targets = [], [], []
    for a, v, score in zip(rows, values, scores, strict=True):
        if score >= CUT:
            graph.append(a.id)
        elif not v[known]:
            if a.amount > AMOUNT_CUTOFF:
                prior_amount.append(a.id)
            elif not v[linked]:
                state, ratio = merchant_signal(a, history)
                targets.append((a.id, "missing" if a.device is None else "present_without_link", state, ratio))
    return dict(attempts=len(rows), graph=graph, prior_amount=prior_amount, targets=targets)


def choose_cutoff(ratios, budget):
    if not ratios:
        return None
    if len(ratios) <= budget:
        return Fraction(0)
    return sorted(ratios, reverse=True)[budget]


def measure(window, cutoff):
    attempts = window["attempts"]
    targets = window["targets"]
    support = Counter((device, state) for _, device, state, _ in targets)
    selected = [key for key, _, _, ratio in targets
                if ratio is not None and cutoff is not None and ratio > cutoff]
    supported = sum(support[d, "supported"] for d in DEVICE)
    amount = window["prior_amount"]
    graph = window["graph"]
    counts = {"graph_only": len(graph), "amount_extra": len(amount), "merchant_extra": len(selected),
              "stacked_extra": len(amount) + len(selected), "graph_plus_merchant": len(graph) + len(selected),
              "graph_plus_both": len(graph) + len(amount) + len(selected)}
    return dict(attempts=attempts, target=len(targets), supported=supported,
                coverage=supported / len(targets) if targets else None,
                by_device={d: {s: support[d, s] for s in SUPPORT} for d in DEVICE},
                additional_budget=attempts * 5 // 10_000, alert_counts=counts,
                alerts_per_10000={k: v * 10_000 / attempts for k, v in counts.items()},
                graph_ids=graph, prior_amount_ids=amount, merchant_ids=selected)


def run(calibration_only=False):
    stop = VERIFY_START if calibration_only else STOP
    auth, training_outcomes = fixture(seed=904, stop_day=stop, outcome_stop_day=70)
    model = fit_frozen_model(auth, training_outcomes)
    snapshots = features(auth)
    history = merchant_history(auth)
    train = classify([a for a in auth if CAL_START * DAY <= a.ts < VERIFY_START * DAY], snapshots, model, history)
    budget = train["attempts"] * 5 // 10_000
    cutoff = choose_cutoff([ratio for _, _, _, ratio in train["targets"] if ratio is not None], budget)
    report = dict(protocol=PROTOCOL, development_seed=904, training_outcome_stop_day=70,
                  calibration_days=[CAL_START, VERIFY_START], cutoff=str(cutoff) if cutoff is not None else None,
                  calibration=measure(train, cutoff))
    if calibration_only:
        return report
    verification = classify([a for a in auth if a.ts >= VERIFY_START * DAY], snapshots, model, history)
    measured = measure(verification, cutoff)
    gates = {"coverage_both_windows": all(v["target"] > 0 and v["supported"] * 5 >= v["target"] * 4
                                           for v in (report["calibration"], measured)),
             "nonempty_later_selection": bool(measured["merchant_ids"]),
             "later_incremental_budget": len(measured["merchant_ids"]) <= measured["additional_budget"],
             "later_total_workload_budget": measured["alert_counts"]["graph_plus_merchant"] * 10_000
                                           <= 75 * measured["attempts"]}
    return dict(**report, verification_days=[VERIFY_START, STOP], verification=measured,
                workload_gates=gates, next_step="prospective preregistration" if all(gates.values()) else "hold",
                model_release="hold")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--calibration-only", action="store_true")
    parser.add_argument("--output", type=Path, default=Path("build/merchant-volume.json"))
    args = parser.parse_args()
    report = run(args.calibration_only)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    print("calibration cutoff", report["cutoff"], "report sha256", hashlib.sha256(args.output.read_bytes()).hexdigest())
    if "verification" in report:
        print("later rates per 10,000", report["verification"]["alerts_per_10000"], report["next_step"])
