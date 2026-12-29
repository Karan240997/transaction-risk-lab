"""Explain the replicated discordant fraud IDs from the actual queue decisions."""
import json
from hashlib import sha256
from pathlib import Path

from abstention_replication import pair_frauds
from merchant_abstention import POLICIES, schedule
from merchant_coverage import allocate_slots
from merchant_lead import prepare_cohort
from pending_priority import CUT, RULE, TTL, fit_frozen_model, isolated_fixture
from risk_lab import velocity

SOURCE = Path(__file__).parent / "artifacts/abstention-replication.json"
SOURCE_HASH = "74c15bdc487857f633867c02455d3991c7692cd65b12243625dea75c6a3506e7"
PROTOCOL = "95efb0236b6b0165d2de54e38281670c1fdcb00e"


def slot_view(slot, case):
    eligible = slot["eligible"]
    rank = eligible.index(case) + 1 if case in eligible else None
    return dict(preference=slot["preference"], eligible_count=len(eligible), target_rank=rank,
                first_priority=eligible[0] if eligible else None, winner=slot["winner"])


def trace_case(row, arms):
    expiry = row.ts + TTL
    served = dict.fromkeys(POLICIES)
    first_divergence = next_after = None
    opportunities = []
    for a, b in zip(arms["immediate"], arms["abstain"], strict=True):
        time = a["time"]
        if time != b["time"]:
            raise ValueError("Paired service clocks differ")
        if a["winner"] != b["winner"] and first_divergence is None:
            first_divergence = dict(time=time, immediate=slot_view(a, row.id), abstain=slot_view(b, row.id))
        if time > expiry and next_after is None:
            next_after = time
        for name, slot in zip(POLICIES, (a, b), strict=True):
            if slot["winner"] == row.id:
                served[name] = time
        if row.id in a["eligible"] or row.id in b["eligible"]:
            opportunities.append(dict(time=time, immediate=slot_view(a, row.id), abstain=slot_view(b, row.id)))
    divergent = next((s["time"] for s in opportunities if s["immediate"]["winner"] != s["abstain"]["winner"]), None)
    if served["immediate"] == served["abstain"]:
        outcome = "same_review_time" if served["immediate"] is not None else "neither_reviewed"
    elif None not in served.values():
        outcome = "delayed"
    else:
        outcome = "permanently_displaced" if next_after is not None else "unresolved"
    return dict(id=row.id, merchant=row.merchant, event_time=row.ts, available=row.available, expires=expiry,
                first_cohort_divergence=first_divergence, first_eligible_divergence=divergent,
                opportunities=opportunities, served=served, next_slot_after_expiry=next_after, outcome=outcome)


def run():
    source = SOURCE.read_bytes()
    if sha256(source).hexdigest() != SOURCE_HASH:
        raise ValueError("Replication scorecard changed")
    baseline = json.loads(source)
    dev, truth, _ = isolated_fixture(904, 0)
    model = fit_frozen_model(dev, truth)
    checks, cases = [], []
    for cohort in baseline["cohorts"]:
        seed = cohort["seed"]
        _, _, digest, _, slots, rows, labels, x = prepare_cohort(seed, schedule)
        if digest != cohort["original_sha256"]:
            raise ValueError("Cohort differs from locked replication fixture")
        for scorer, scores, cut in (("graph", model(x), CUT), ("velocity", velocity(x), RULE)):
            alerts = [(row, score) for row, score in zip(rows, scores, strict=True) if score >= cut]
            traces, frauds = {}, {}
            for name in POLICIES:
                trace = []
                served, _ = allocate_slots(alerts, slots[name], trace=trace)
                frauds[name] = {key for key in served if labels[key]}
                traces[name] = trace
            paired = pair_frauds(frauds["immediate"], frauds["abstain"])
            if paired != cohort[scorer]["paired_fraud_reviews"]:
                raise ValueError("Review IDs differ from the published comparison")
            checks.append(dict(seed=seed, scorer=scorer, slots=len(traces["immediate"]), paired=paired))
            by_id = {row.id: row for row, _ in alerts}
            for change in ("gained", "lost"):
                cases.extend(dict(seed=seed, scorer=scorer, change=change, **trace_case(by_id[key], traces))
                             for key in paired[change])
    return dict(protocol=PROTOCOL, source_sha256=SOURCE_HASH, checks=checks, cases=cases, release=baseline["release"])


if __name__ == "__main__":
    report = run()
    path = Path("build/slot-divergence.json")
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    for case in report["cases"]:
        print(case["scorer"], case["id"], case["change"], case["outcome"], case["served"])
