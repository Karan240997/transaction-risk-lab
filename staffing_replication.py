"""Replicate the preselected same-day staffing policy on fresh synthetic cohorts."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path

from shadow_queue import CUT, DAY, LABEL_AS_OF, START, STOP, counts, outcomes_at, scored_cohort
from staffing_study import schedule

SEEDS = (908, 909, 910)
PROTOCOL = "4c1ab7c3ccf088a51912768d1d164985c92e279e"
COUNT_FIELDS = ("n", "positives", "negatives", "unknown", "selected", "tp", "fp",
                "selected_unknown", "unused_slots", "over_budget_days")


def evaluate(seed):
    rows, history, digest = scored_cohort(seed)
    days = defaultdict(list)
    for row in rows:
        days[row.arrival // DAY].append(row)
    labels = outcomes_at(rows, history)
    results = {}
    selections = {}
    for policy in ("fixed", "carry"):
        selected = set()
        unused = overruns = 0
        for day in range(START, STOP):
            picks = schedule(days[day], day, carry=policy == "carry", urgent=False)
            budget = 3 + (day - START) % 2
            unused += max(0, budget - len(picks))
            overruns += len(picks) > budget
            selected.update(picks)
        selections[policy] = selected
        result = counts(rows, selected, labels)
        result.update(unused_slots=unused, over_budget_days=overruns)
        results[policy] = {field: result[field] for field in COUNT_FIELDS}

    differences = {}
    for policy, other in (("carry", "fixed"), ("fixed", "carry")):
        differences[policy + "_only"] = [
            {"id": key, "mature_label": labels.get(key)}
            for key in sorted(selections[policy] - selections[other])]
    return dict(seed=seed, fixture_sha256=digest, policies=results, **differences)


def decision(cohorts, totals):
    reasons = []
    for cohort in cohorts:
        d = cohort["policies"]
        if any(x["over_budget_days"] for x in d.values()):
            reasons.append(f"budget overrun on seed {cohort['seed']}")
        if d["carry"]["tp"] < d["fixed"]["tp"]:
            reasons.append(f"fewer mature positives on seed {cohort['seed']}")
    tp_gain = totals["carry"]["tp"] - totals["fixed"]["tp"]
    fp_gain = totals["carry"]["fp"] - totals["fixed"]["fp"]
    if tp_gain <= fp_gain:
        reasons.append("pooled additional positives do not outnumber additional false alarms")
    return {"next_simulation": "fixed" if reasons else "carry", "reasons": reasons}


def run():
    cohorts = [evaluate(seed) for seed in SEEDS]
    totals = {}
    for policy in ("fixed", "carry"):
        sums = Counter()
        for c in cohorts:
            sums.update(c["policies"][policy])
        totals[policy] = dict(sums)
    return dict(protocol=PROTOCOL, cutoff=CUT, label_as_of_day=LABEL_AS_OF,
                cohorts=cohorts, pooled=totals, decision=decision(cohorts, totals),
                model_release="hold")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("build/staffing-replication.json"))
    path = parser.parse_args().output
    result = run()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    print("seed   attempts   mature frauds   fixed TP/FP   carry TP/FP")
    for cohort in result["cohorts"]:
        fixed, carry = (cohort["policies"][p] for p in ("fixed", "carry"))
        print(f"{cohort['seed']:4} {fixed['n']:10} {fixed['positives']:14}"
              f"   {fixed['tp']:3}/{fixed['fp']:<3}       {carry['tp']:3}/{carry['fp']:<3}")
    print("Next simulation:", result["decision"]["next_simulation"])
    for reason in result["decision"]["reasons"]:
        print("-", reason)
