"""Paired queue replay with label-free abstention from merchant preference."""
import json
from pathlib import Path

from merchant_lead import evaluate_cohort, make_schedule
from merchant_rotation import pool_reviews
from pending_priority import CUT, LABEL_AS_OF, RULE, fit_frozen_model, isolated_fixture

PROTOCOL = "73161fa996955a75e1eddf93229ed2f4b9ea060b"
POLICIES = ("immediate", "abstain")
MIN_LEAD = 10


def preferences(counts, previous):
    top = sorted(counts, key=lambda merchant: (-counts[merchant], merchant))[:2]
    leader = top[0] if top else None
    lead_count = counts[leader] if top else 0
    runner_count = counts[top[1]] if len(top) == 2 else 0
    return (dict(immediate=leader, abstain=leader if lead_count - runner_count >= MIN_LEAD else None),
            dict(leader_count=lead_count, runner_up_count=runner_count))


def schedule(rows, first, second):
    return make_schedule(rows, first, second, POLICIES, preferences)


def review_outcomes(record, name):
    arm = record[name]
    reviews = [arm[phase] for phase in ("before", "after")]
    tp = sum(r["inside_tp"] + r["outside_tp"] for r in reviews)
    fp = sum(r["inside_fp"] + r["outside_fp"] for r in reviews)
    return dict(fraud_reviews=tp, legitimate_reviews=fp, missed_fraud=record["frauds"] - tp,
                unused_slots=arm["staffed"] - tp - fp)


def run():
    return replay(range(1881, 1885), PROTOCOL)


def replay(seeds, protocol, *, include_fraud_ids=False):
    dev, truth, digest = isolated_fixture(904, 0)
    model = fit_frozen_model(dev, truth)
    cohorts = [evaluate_cohort(seed, model, schedule, include_fraud_ids=include_fraud_ids) for seed in seeds]
    pooled = pool_reviews(cohorts, POLICIES)
    for record in pooled.values():
        for name in POLICIES:
            record[name].update(review_outcomes(record, name))
    ordinary = {name: sum(d["estimates"][name] is None for c in cohorts for d in c["days"])
                for name in POLICIES}
    return dict(protocol=protocol, development_sha256=digest, maturity_day=LABEL_AS_OF,
                thresholds=dict(graph=CUT, velocity=RULE), minimum_lead=MIN_LEAD, cohorts=cohorts,
                preference_free_movable_slots=ordinary, pooled=pooled,
                release="hold" if any(record["breached"] for record in pooled.values()) else "research_only")


if __name__ == "__main__":
    result = run()
    path = Path("build/merchant-abstention.json")
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(result, separators=(",", ":"), allow_nan=False) + "\n")
    print(json.dumps({key: result[key] for key in ("preference_free_movable_slots", "pooled", "release")},
                     indent=2))
