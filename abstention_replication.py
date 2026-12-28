"""Replicate the ten-arrival abstention study and audit discordant review IDs."""
import json
from pathlib import Path

from merchant_abstention import replay, review_outcomes

PROTOCOL = "93d912fd7330f82b48c8ee7c11c16dafd017cf36"


def pair_frauds(immediate_ids, abstain_ids):
    control = set(immediate_ids)
    filtered = set(abstain_ids)
    if len(control) != len(immediate_ids) or len(filtered) != len(abstain_ids):
        raise ValueError("Duplicate fraud review in the same arm")
    return dict(both=len(control & filtered), gained=sorted(filtered - control),
                lost=sorted(control - filtered))


def run():
    report = replay(range(1891, 1895), PROTOCOL, include_fraud_ids=True)
    for scorer, summary in report["pooled"].items():
        gained = lost = 0
        for cohort in report["cohorts"]:
            record = cohort[scorer]
            pairs = pair_frauds(record["immediate"].pop("fraud_ids"), record["abstain"].pop("fraud_ids"))
            for arm, exclusive in (("immediate", "lost"), ("abstain", "gained")):
                counts = review_outcomes(record, arm)
                if counts["fraud_reviews"] != pairs["both"] + len(pairs[exclusive]):
                    raise ValueError("Paired fraud IDs disagree with the chronological review counts")
                record[arm].update(counts)
            record["paired_fraud_reviews"] = pairs
            gained += len(pairs["gained"])
            lost += len(pairs["lost"])
        summary["paired"] = dict(gained=gained, lost=lost, net=gained - lost)
    report["graph_positive_direction_repeated"] = report["pooled"]["graph"]["paired"]["net"] > 0
    return report


if __name__ == "__main__":
    report = run()
    path = Path("build/abstention-replication.json")
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(report, separators=(",", ":"), allow_nan=False) + "\n")
    for scorer, record in report["pooled"].items():
        print(scorer, record["paired"], "raw false alarms", record["raw_fp"], "of", record["raw_alerts"])
    print("Graph positive direction repeated:", report["graph_positive_direction_repeated"])
    print("Release:", report["release"])
