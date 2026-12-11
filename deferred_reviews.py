"""Reconsider budget-denied shadow reviews under an explicit waiting-room bound."""
import argparse
import json
from math import ceil
from pathlib import Path

from chronological_cap import (AMOUNT_CUTOFF, ARRIVALS_PER_CREDIT, CELLS, admit,
                               cold_recall_change, compare_operating_limits)
from cohort_replication import WIDTH, verify_namespace
from reassess import isolated_fixture
from shadow_queue import CUT, counts, fit_frozen_model, outcomes_at, score_requests

PROTOCOL = "5fbddecec6c91ebafe1bb857eee4c27fee7894ad"
SEEDS = range(1009, 1033)
WAIT_SECONDS = 6 * 3600
PENDING_LIMIT = 4
POLICIES = ("immediate", "deferred")


def defer(ordered, amounts):
    """Replay an already-ordered arrival stream without reading outcome labels."""
    pending = []
    ledger = []
    peak = spent = 0
    for ordinal, row in enumerate(ordered, 1):
        for case in pending:
            if case["deadline"] < row.arrival:
                case.update(reason="expired", decision_at=case["deadline"])
        pending = [case for case in pending if case["deadline"] >= row.arrival]

        earned = ordinal // ARRIVALS_PER_CREDIT
        while pending and earned > spent:
            pending.pop(0).update(reason="admitted_from_queue", decision_at=row.arrival, spent_at=ordinal)
            spent += 1

        if row.score >= CUT or not row.cold or amounts[row.id] <= AMOUNT_CUTOFF:
            continue
        case = dict(id=row.id, ordinal=ordinal, arrival=row.arrival,
                    deadline=min(row.arrival + WAIT_SECONDS, row.deadline))
        ledger.append(case)
        if spent < earned:
            case.update(reason="admitted_now", decision_at=row.arrival, spent_at=ordinal)
            spent += 1
        elif len(pending) == PENDING_LIMIT:
            case.update(reason="overflow", decision_at=row.arrival)
        else:
            pending.append(case)
            peak = max(peak, len(pending))

    for case in pending:
        case.update(reason="expired", decision_at=case["deadline"])
    return ledger, peak


def wait_stats(cases):
    delays = sorted(e["decision_at"] - e["arrival"] for e in cases)
    return dict(n=len(delays), median=delays[ceil(.5 * len(delays)) - 1] if delays else None,
                p95=delays[ceil(.95 * len(delays)) - 1] if delays else None,
                maximum=delays[-1] if delays else None)


def operations(ledger):
    spends = sorted(e["spent_at"] for e in ledger if "spent_at" in e)
    queued = [e for e in ledger if e["reason"] in ("admitted_from_queue", "expired")]
    return dict(admitted_now=sum(e["reason"] == "admitted_now" for e in ledger),
                admitted_from_queue=sum(e["reason"] == "admitted_from_queue" for e in ledger),
                expired=sum(e["reason"] == "expired" for e in ledger),
                overflow=sum(e["reason"] == "overflow" for e in ledger),
                cap_violations=sum(spent > ordinal // ARRIVALS_PER_CREDIT
                                   for spent, ordinal in enumerate(spends, 1)),
                time_violations=sum(not e["arrival"] <= e["decision_at"] <= e["deadline"] for e in ledger),
                all_wait_seconds=wait_stats(ledger), queued_wait_seconds=wait_stats(queued))


def evaluate(seed, model):
    offset = (seed - 930) * WIDTH
    auth, outcomes, digest = isolated_fixture(seed, 500, entity_offset=offset)
    verify_namespace(auth, seed, offset)
    rows = sorted(score_requests(auth, model), key=lambda r: (r.arrival, r.id))
    amounts = {a.id: a.amount for a in auth}
    graph, control = admit(rows, amounts)
    ledger, peak = defer(rows, amounts)
    labels = outcomes_at(rows, {o.id: o for o in outcomes})
    if len(labels) != len(rows) or len(rows) != 17_500:
        raise ValueError("Unexpected mature population")
    groups = {"overall": rows, "cold": [r for r in rows if r.cold]}
    selected = {"immediate": set(graph), "deferred": set(graph)}
    for e, original in zip(ledger, control, strict=True):
        if e["id"] != original["id"]:
            raise ValueError("Fallback eligibility changed")
        e["immediate_admitted"] = original["decision"] == "admitted"
        e["fraud"] = labels[e["id"]]
        if e["immediate_admitted"]:
            selected["immediate"].add(e["id"])
        if "spent_at" in e:
            selected["deferred"].add(e["id"])
    policies = {}
    for policy, ids in selected.items():
        policies[policy] = {}
        for name, group in groups.items():
            cells = counts(group, ids, labels)
            policies[policy][name] = {k: cells[k] for k in CELLS}
    return dict(seed=seed, fixture_sha256=digest, entity_offset=offset, policies=policies,
                peak_pending=peak, operations=operations(ledger), opportunities=ledger)


def summarize(cohorts):
    pooled, failures = compare_operating_limits(cohorts, POLICIES)
    evidence = cold_recall_change(cohorts, "immediate", "deferred", 1009)
    ledger = [e for c in cohorts for e in c["opportunities"]]
    queued = [e for e in ledger if e["reason"] in ("expired", "admitted_from_queue")]
    totals = {k: sum(c["operations"][k] for c in cohorts) for k in
              ("admitted_now", "admitted_from_queue", "expired", "overflow", "cap_violations", "time_violations")}
    added = [e for e in ledger if "spent_at" in e and not e["immediate_admitted"]]
    displaced = [e for e in ledger if "spent_at" not in e and e["immediate_admitted"]]
    gain = sum(e["fraud"] for e in added) - sum(e["fraud"] for e in displaced)
    peak = max(c["peak_pending"] for c in cohorts)
    passes = (evidence["cold_sample_adequate"] and gain > 0 and not failures["deferred"] and
              peak <= PENDING_LIMIT and not totals["cap_violations"] and not totals["time_violations"])
    return dict(pooled=pooled, global_limit_failures=failures, **evidence, totals=totals, peak_pending=peak,
                all_wait_seconds=wait_stats(ledger), queued_wait_seconds=wait_stats(queued),
                added=dict(n=len(added), fraud=sum(e["fraud"] for e in added)),
                displaced=dict(n=len(displaced), fraud=sum(e["fraud"] for e in displaced)),
                deferred_decision="further shadow evaluation" if passes else "hold", model_release="hold")


def run():
    old, outcomes, digest = isolated_fixture(904, 0)
    verify_namespace(old, 904, 0)
    model = fit_frozen_model(old, outcomes)
    cohorts = [evaluate(seed, model) for seed in SEEDS]
    return dict(protocol=PROTOCOL, development_sha256=digest, arrivals_per_credit=ARRIVALS_PER_CREDIT,
                max_wait_seconds=WAIT_SECONDS, pending_limit=PENDING_LIMIT, amount_cutoff=AMOUNT_CUTOFF,
                graph_cutoff=CUT, summary=summarize(cohorts), cohorts=cohorts)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("build/deferred-reviews.json"))
    path = parser.parse_args().output
    report = run()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    print(json.dumps(report["summary"], indent=2))
