"""Replay the preregistered cold-start admission rule on disjoint mature cohorts."""
import argparse
import json
from pathlib import Path

import numpy as np

from cohort_replication import WIDTH, verify_namespace
from reassess import isolated_fixture
from shadow_queue import CUT, counts, fit_frozen_model, outcomes_at, score_requests

PROTOCOL = "b8cc80c6ae26859d232d1c886eeea6507d543263"
SEEDS = range(985, 1009)
AMOUNT_CUTOFF = 21_846
ARRIVALS_PER_CREDIT = 2_000
POLICIES = ("graph", "uncapped", "capped")
CELLS = ("tp", "fp", "tn", "fn")


def admit(ordered, amounts):
    """Consume the chronological stream once. Credits survive until cohort close."""
    graph = set()
    admissions = []
    spent = 0
    for ordinal, row in enumerate(ordered, 1):
        if row.score >= CUT:
            graph.add(row.id)
        elif row.cold and amounts[row.id] > AMOUNT_CUTOFF:
            earned = ordinal // ARRIVALS_PER_CREDIT
            if spent < earned:
                decision = "admitted"
                spent += 1
            else:
                decision = "before_first_credit" if earned == 0 else "credits_spent"
            admissions.append(dict(id=row.id, ordinal=ordinal, decision=decision))
    return graph, admissions


def summarize_admissions(log, attempts):
    admitted = [e for e in log if e["decision"] == "admitted"]
    denied_fraud = [e["ordinal"] for e in log if e["decision"] != "admitted" and e["fraud"]]
    last_denied_fraud = max(denied_fraud, default=0)
    totals = {"unused_credits": attempts // ARRIVALS_PER_CREDIT - len(admitted),
              "early_legitimate_before_later_denied_fraud": sum(
                  not e["fraud"] and e["ordinal"] < last_denied_fraud for e in admitted),
              "cap_violations": sum(spent > e["ordinal"] // ARRIVALS_PER_CREDIT
                                    for spent, e in enumerate(admitted, 1))}
    for reason in ("admitted", "before_first_credit", "credits_spent"):
        matching = [e for e in log if e["decision"] == reason]
        totals[reason] = len(matching)
        totals[reason + "_fraud"] = sum(e["fraud"] for e in matching)
    return totals


def metrics(cells):
    tp, fp, tn, fn = (cells[k] for k in CELLS)
    attempts, frauds, legitimate = tp + fp + tn + fn, tp + fn, fp + tn
    return dict(tp=tp, fp=fp, tn=tn, fn=fn, attempts=attempts, frauds=frauds, legitimate=legitimate,
                false_alarms_per_10000_legitimate=10_000 * fp / legitimate if legitimate else None,
                alerts_per_10000=10_000 * (tp + fp) / attempts if attempts else None,
                recall=tp / frauds if frauds else None)


def evaluate(seed, model):
    offset = (seed - 930) * WIDTH
    auth, outcomes, fixture_sha = isolated_fixture(seed, 500, entity_offset=offset)
    verify_namespace(auth, seed, offset)
    rows = sorted(score_requests(auth, model), key=lambda r: (r.arrival, r.id))
    graph, log = admit(rows, {a.id: a.amount for a in auth})
    labels = outcomes_at(rows, {o.id: o for o in outcomes})
    if len(rows) != 17_500 or len(labels) != len(rows):
        raise ValueError("Expected the entire prespecified cohort with mature labels")
    selected = {"graph": graph, "uncapped": graph | {e["id"] for e in log},
                "capped": graph | {e["id"] for e in log if e["decision"] == "admitted"}}
    for e in log:
        e["fraud"] = labels[e["id"]]
    groups = {"overall": rows, "cold": [r for r in rows if r.cold]}
    policies = {}
    for policy, ids in selected.items():
        policies[policy] = {}
        for group, subset in groups.items():
            measured = counts(subset, ids, labels)
            policies[policy][group] = {k: measured[k] for k in CELLS}
    return dict(seed=seed, fixture_sha256=fixture_sha, entity_offset=offset, policies=policies,
                admission_totals=summarize_admissions(log, len(rows)), opportunities=log)


def compare_operating_limits(cohorts, policies, *, groups=("overall", "cold")):
    pooled = {}
    failures = {}
    for p in policies:
        pooled[p] = {}
        failures[p] = []
        for group in groups:
            cells = {k: sum(c["policies"][p][group][k] for c in cohorts) for k in CELLS}
            pooled[p][group] = metrics(cells)
        for c in cohorts:
            m = metrics(c["policies"][p]["overall"])
            reasons = []
            if m["false_alarms_per_10000_legitimate"] > 50:
                reasons.append("false_alarms")
            if m["alerts_per_10000"] > 75:
                reasons.append("alert_demand")
            if reasons:
                failures[p].append({"seed": c["seed"], "reasons": reasons})

    return pooled, failures


def cold_recall_change(cohorts, control, candidate, random_seed):
    cold = [c["policies"][control]["cold"] for c in cohorts]
    positives = np.array([m["tp"] + m["fn"] for m in cold])
    gain = np.array([c["policies"][candidate]["cold"]["tp"] - m["tp"]
                     for c, m in zip(cohorts, cold, strict=True)])
    draws = np.random.default_rng(random_seed).integers(len(cohorts), size=(2_000, len(cohorts)))
    denominators = positives[draws].sum(axis=1)
    valid = denominators > 0
    lifts = gain[draws].sum(axis=1)[valid] / denominators[valid]
    sufficient = positives.sum() >= 30 and np.count_nonzero(positives) >= 8
    return dict(cohorts_with_cold_fraud=int(np.count_nonzero(positives)), cold_sample_adequate=bool(sufficient),
                cold_recall_gain_95=np.quantile(lifts, [.025, .975]).tolist() if len(lifts) else None,
                undefined_bootstrap_draws=int((~valid).sum()))


def summarize(cohorts):
    pooled, failures = compare_operating_limits(cohorts, POLICIES)
    evidence = cold_recall_change(cohorts, "graph", "capped", 985)
    totals = {k: sum(c["admission_totals"][k] for c in cohorts) for k in cohorts[0]["admission_totals"]}
    gain = pooled["capped"]["cold"]["tp"] - pooled["graph"]["cold"]["tp"]
    passes = evidence["cold_sample_adequate"] and gain > 0 and not failures["capped"] and not totals["cap_violations"]
    return dict(pooled=pooled, global_limit_failures=failures, admission_totals=totals, **evidence,
                capped_decision="further shadow evaluation" if passes else "hold", model_release="hold")


def run():
    old, outcomes, digest = isolated_fixture(904, 0)
    verify_namespace(old, 904, 0)
    model = fit_frozen_model(old, outcomes)
    cohorts = [evaluate(seed, model) for seed in SEEDS]
    return dict(protocol=PROTOCOL, development_sha256=digest, graph_cutoff=CUT,
                amount_cutoff_minor=AMOUNT_CUTOFF, arrivals_per_credit=ARRIVALS_PER_CREDIT,
                summary=summarize(cohorts), cohorts=cohorts)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("build/chronological-cap.json"))
    output = parser.parse_args().output
    report = run()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    for name, group in report["summary"]["pooled"].items():
        print(f'{name}: TP={group["overall"]["tp"]}, FP={group["overall"]["fp"]}, '
              f'cold TP={group["cold"]["tp"]}/{group["cold"]["frauds"]}')
    print(report["summary"]["capped_decision"], output)
