"""Trace the graph alerts that gained a review opportunity on the later clock."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path

from merchant_abstention import schedule
from merchant_lead import prepare_cohort
from movable_slot_expiry import account, evaluate, labels_count, sum_counts, trial_clocks
from pending_priority import CUT, TTL, fit_frozen_model, isolated_fixture
from slot_divergence import slot_view

SOURCE = Path(__file__).parent / "artifacts/movable-slot-expiry.json"
SOURCE_HASH = "cf1dbf3b2ee8f131e0a858b6bda3770bdca182e2d80bf047f4e619c0f144adf6"
PROTOCOL = "7ee53503d6bcfa746452cd3d6ace89e8ce32181a"
ROUTINGS = ("preference", "ordinary")


def trace_target(row, traces, served, labels):
    slots = []
    for ordinal, states in enumerate(zip(*traces.values(), strict=True)):
        if any(row.id in slot["eligible"] for slot in states):
            views = {}
            for arm, slot in zip(traces, states, strict=True):
                views[arm] = dict(time=slot["time"], winner_fraud=labels.get(slot["winner"]),
                                  **slot_view(slot, row.id))
            slots.append(dict(ordinal=ordinal, arms=views))
    reviewed = {arm: row.id in ids for arm, ids in served.items()}
    preference, ordinary = reviewed["later_preference"], reviewed["later_ordinary"]
    if preference and ordinary:
        outcome = "both"
    elif preference:
        outcome = "preference_only"
    elif ordinary:
        outcome = "ordinary_only"
    else:
        outcome = "neither"
    return dict(id=row.id, event=row.ts, available=row.available, expires=row.ts + TTL,
                reviewed=reviewed, later_outcome=outcome, slots=slots)


def audit(seed, model, source):
    _, _, digest, days, slots, rows, labels, x = prepare_cohort(seed, schedule)
    if digest != source["source_sha256"]:
        raise ValueError("Source fixture changed")
    clocks, _ = trial_clocks(days, slots["immediate"])
    scores = model(x)
    if evaluate(rows, scores, CUT, labels, clocks) != source["graph"]:
        raise ValueError("Graph scorecard does not match the published clock comparison")
    alerts = [(row, score) for row, score in zip(rows, scores, strict=True) if score >= CUT]
    records, reachable, reviews, traces = {}, {}, {}, {}
    for clock, services in clocks.items():
        for routing in ROUTINGS:
            arm = f"{clock}_{routing}"
            queue = services if routing == "preference" else [(time, None) for time, _ in services]
            trace = []
            result, reachable[arm], reviews[arm] = account(alerts, queue, labels, trace=trace)
            traces[arm] = trace
            records[arm] = dict(staffed=result["staffed"], reviewed=labels_count(reviews[arm], labels))
        if reachable[f"{clock}_ordinary"] != reachable[f"{clock}_preference"]:
            raise ValueError("Routing changed the set of alerts with a first opportunity")
    newly_reachable = reachable["later_preference"] - reachable["original_preference"]
    if labels_count(newly_reachable, labels) != source["graph"]["paired"]["opportunity"]["gained"]:
        raise ValueError("New opportunity counts differ from the original clock comparison")
    cases = [trace_target(row, traces, reviews, labels) for row, _ in alerts
             if row.id in newly_reachable and labels[row.id]]
    return dict(seed=seed, arms=records, cases=cases)


def run():
    data = SOURCE.read_bytes()
    if sha256(data).hexdigest() != SOURCE_HASH:
        raise ValueError("Source scorecard hash mismatch")
    baseline = json.loads(data)
    dev, truth, digest = isolated_fixture(904, 0)
    if digest != baseline["development_sha256"]:
        raise ValueError("Development fixture changed")
    model = fit_frozen_model(dev, truth)
    cohorts = [audit(c["seed"], model, c) for c in baseline["cohorts"]]
    total = {arm: dict(staffed=sum(c["arms"][arm]["staffed"] for c in cohorts),
                       reviewed=sum_counts([c["arms"][arm]["reviewed"] for c in cohorts]))
             for arm in cohorts[0]["arms"]}
    outcomes = Counter(case["later_outcome"] for c in cohorts for case in c["cases"])
    return dict(protocol=PROTOCOL, source_sha256=SOURCE_HASH, cohorts=cohorts, total=total,
                subset={outcome: outcomes[outcome] for outcome in ("both", "preference_only", "ordinary_only", "neither")},
                release=baseline["release"])


if __name__ == "__main__":
    report = run()
    path = Path("build/clock-contention.json")
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    print(json.dumps({key: report[key] for key in ("total", "subset", "release")}, indent=2))
