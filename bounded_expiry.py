"""Compare score priority with bounded promotion before queue expiry."""
import json
from pathlib import Path

from merchant_abstention import schedule
from merchant_coverage import allocate_slots
from merchant_lead import prepare_cohort
from movable_slot_expiry import SCORERS, labels_count, sum_counts, trial_clocks
from pending_priority import CUT, LABEL_AS_OF, RULE, TTL, fit_frozen_model, isolated_fixture
from risk_lab import velocity

PROTOCOL = "77ff31a45db10d7f067929054eadaae7b3a6897b"
MAX_RANK = 3
WINDOW_SECONDS = 3600


def promote(eligible, now):
    near = (row for row in eligible[:MAX_RANK] if row.ts + TTL - now <= WINDOW_SECONDS)
    return min(near, key=lambda row: row.ts, default=eligible[0])


def compare(rows, scores, cut, labels, slots, *, trace=None):
    alerts = [(row, score) for row, score in zip(rows, scores, strict=True) if score >= cut]
    by_id = {row.id: row for row, _ in alerts}
    control, _ = allocate_slots(alerts, slots)
    if trace is None:
        trace = []
    challenger, _ = allocate_slots(alerts, slots, trace=trace, priority=promote)
    overrides = []
    for slot in trace:
        if slot["eligible"] and slot["winner"] != slot["eligible"][0]:
            winner = by_id[slot["winner"]]
            overrides.append(dict(time=slot["time"], chosen=winner.id, top=slot["eligible"][0],
                                  rank=1 + slot["eligible"].index(winner.id),
                                  seconds_left=winner.ts + TTL - slot["time"]))
    raw = labels_count(set(by_id), labels)
    raw_fpr = raw["legitimate"] / (len(rows) - sum(labels.values()))
    per_10000 = 10000 * len(alerts) / len(rows)
    return dict(raw=raw, raw_fpr=raw_fpr, alerts_per_10000=per_10000, breached=raw_fpr > .005 or per_10000 > 75,
                staffed=len(slots), ordinary=labels_count(control, labels), promoted=labels_count(challenger, labels),
                unused_ordinary=len(slots) - len(control), unused_promoted=len(slots) - len(challenger),
                gained=labels_count(challenger - control, labels), lost=labels_count(control - challenger, labels),
                overrides=overrides)


def pool(cohorts, scorer):
    records = [c[scorer] for c in cohorts]
    summary = {field: sum_counts([r[field] for r in records])
               for field in ("raw", "ordinary", "promoted", "gained", "lost")}
    summary.update({field: sum(r[field] for r in records) for field in ("staffed", "unused_ordinary", "unused_promoted")})
    summary["overrides"] = sum(len(r["overrides"]) for r in records)
    summary["fraud_review_change"] = summary["gained"]["fraud"] - summary["lost"]["fraud"]
    summary["breached"] = [c["seed"] for c in cohorts if c[scorer]["breached"]]
    return summary


def run():
    dev, truth, digest = isolated_fixture(904, 0)
    model = fit_frozen_model(dev, truth)
    cohorts = []
    for seed in range(1911, 1915):
        _, _, fixture, days, schedules, rows, labels, x = prepare_cohort(seed, schedule)
        clocks, _ = trial_clocks(days, schedules["immediate"])
        slots = [(time, None) for time, _ in clocks["later"]]
        cohorts.append(dict(seed=seed, fixture_sha256=fixture, attempts=len(rows), fraud=sum(labels.values()),
                            graph=compare(rows, model(x), CUT, labels, slots),
                            velocity=compare(rows, velocity(x), RULE, labels, slots)))
    pooled = {scorer: pool(cohorts, scorer) for scorer in SCORERS}
    return dict(protocol=PROTOCOL, development_sha256=digest, thresholds=dict(graph=CUT, velocity=RULE),
                maturity_day=LABEL_AS_OF, max_rank=MAX_RANK, window_seconds=WINDOW_SECONDS,
                cohorts=cohorts, pooled=pooled,
                release="hold" if any(r["breached"] for r in pooled.values()) else "research_only")


if __name__ == "__main__":
    report = run()
    path = Path("build/bounded-expiry.json")
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    print(json.dumps(report["pooled"], indent=2))
