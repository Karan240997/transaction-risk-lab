"""Attribute historical cold decisions; audit seven-day device evidence before outcome joins."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path

import numpy as np

from chronological_cap import AMOUNT_CUTOFF, ARRIVALS_PER_CREDIT
from cohort_replication import WIDTH, verify_namespace
from reassess import isolated_fixture
from risk_lab import BASE, DAY, GRAPH, MATURITY, features
from shadow_queue import CUT, LABEL_AS_OF, START, STOP, fit_frozen_model

ROOT = Path(__file__).resolve().parent / "artifacts"
PLAN = "157edc9abb31a5e478d969205630f347b22a892a"
SOURCES = {
    "cold-fallback": ("f08f95b4e403806b1d6410d6b7e374b0f60fecf4144d7c88748993278a6913d3", range(961, 985)),
    "chronological-cap": ("86abdccbfa094a7b706ddd49f72228dbc46081ab110e6fa1a2afa7f93754fec4", range(985, 1009)),
    "deferred-reviews": ("83ad1c464e9a61aa4b611d2ad7b8082b8fb4798d645f4711f15d697611d42c67", range(1009, 1033)),
}
CLASSES = ("legitimate", "fraud")
ADMITTED = ("admitted_now", "admitted_from_queue")
TERMINALS = (*ADMITTED, "before_first_credit", "credits_spent", "expired", "overflow")
SIGNALS = ("missing_device", "present_no_visible_link", "present_visible_link")
FIELDS = BASE + GRAPH


def reason(event, policy):
    if policy == "deferred":
        return event["reason"]
    if "decision" in event:
        return "admitted_now" if event["decision"] == "admitted" else event["decision"]
    if event["immediate_admitted"]:
        return "admitted_now"
    return "before_first_credit" if event["ordinal"] < ARRIVALS_PER_CREDIT else "credits_spent"


def partition(cohort, policy):
    """Reconcile the path with the frozen confusion matrix for each outcome."""
    paths = {}
    for label, name in enumerate(CLASSES):
        hit, miss = ("fp", "tn") if label == 0 else ("tp", "fn")
        if policy == "uncapped":
            cells = cohort["fallback"]["cold"]
            graph = cohort["graph"]["cold"][hit]
            terminal = Counter(admitted_now=cells[hit] - graph)
        else:
            cells = cohort["policies"][policy]["cold"]
            terminal = Counter(reason(e, policy) for e in cohort["opportunities"] if e["fraud"] == label)
            if set(terminal).difference(TERMINALS):
                raise ValueError("Unexpected terminal reason")
            graph = cells[hit] - sum(terminal[k] for k in ADMITTED)
            if "graph" in cohort["policies"] and graph != cohort["policies"]["graph"]["cold"][hit]:
                raise ValueError("Graph-only count differs from recorded control")
        path = dict(graph_hit=graph, amount_ineligible=cells[hit] + cells[miss] - graph - terminal.total(),
                    **{k: terminal[k] for k in TERMINALS})
        if min(path.values()) < 0 or sum(path.values()) != cells[hit] + cells[miss]:
            raise ValueError("Cold paths do not conserve the observed population")
        paths[name] = path
    return paths


def load_source(study):
    digest, seeds = SOURCES[study]
    raw = (ROOT / (study + ".json")).read_bytes()
    if sha256(raw).hexdigest() != digest:
        raise ValueError("Frozen source changed: " + study)
    cohorts = json.loads(raw)["cohorts"]
    if [c["seed"] for c in cohorts] != list(seeds):
        raise ValueError("Unexpected frozen seed population")
    return cohorts


def upstream(path):
    return {"graph_hit": path["graph_hit"], "amount_ineligible": path["amount_ineligible"],
            "amount_eligible": sum(path[k] for k in TERMINALS)}


def group_device(missing, linked):
    if missing and linked:
        raise ValueError("Missing device has a visible link")
    if missing:
        return "missing_device"
    return "present_visible_link" if linked else "present_no_visible_link"


def raw_device_support(cohort, model, paths):
    seed, offset = cohort["seed"], cohort["entity_offset"]
    if offset != (seed - 930) * WIDTH:
        raise ValueError("Unexpected entity namespace")
    auth, outcomes, digest = isolated_fixture(seed, 500, entity_offset=offset)
    verify_namespace(auth, seed, offset)
    if digest != cohort["fixture_sha256"]:
        raise ValueError("Raw fixture did not match published digest")
    snapshot = features(auth)
    held = [a for a in auth if START * DAY <= a.ts < STOP * DAY]
    x = np.asarray([snapshot[a.id] for a in held], dtype=np.float32)
    predictions = model(x)
    seen, missing, linked = (FIELDS.index(k) for k in ("account_seen", "device_missing", "device_known"))
    classified = {}
    for a, v, prediction in zip(held, x, predictions, strict=True):
        if v[seen]:
            continue
        if prediction >= CUT:
            gate = "graph_hit"
        else:
            gate = "amount_eligible" if a.amount > AMOUNT_CUTOFF else "amount_ineligible"
        classified[a.id] = (gate, group_device(v[missing], v[linked]))
    labels = {o.id: o for o in outcomes}
    as_of = LABEL_AS_OF * DAY
    if len(held) != 17_500 or any(a.ts + MATURITY > as_of or labels[a.id].available > as_of for a in held):
        raise ValueError("Raw population differs or has immature outcomes")
    support = {}
    for label, name in enumerate(CLASSES):
        cases = [g for key, g in classified.items() if labels[key].label == label]
        gates = Counter(gate for gate, _ in cases)
        if gates != Counter(upstream(paths[name])):
            raise ValueError("Raw classification disagrees with historical gates")
        device = Counter(signal for gate, signal in cases if gate == "amount_ineligible")
        support[name] = {k: device[k] for k in SIGNALS}
    return support


def sum_rows(rows):
    return {name: {k: sum(row[name][k] for row in rows) for k in rows[0][name]} for name in CLASSES}


def run():
    old, outcomes, _ = isolated_fixture(904, 0)
    model = fit_frozen_model(old, outcomes)
    study_results = {}
    all_gates = []
    signals = []
    for study in SOURCES:
        rows = []
        policies = {"cold-fallback": ["uncapped"], "chronological-cap": ["capped"],
                    "deferred-reviews": ["immediate", "deferred"]}[study]
        for c in load_source(study):
            paths = {p: partition(c, p) for p in policies}
            primary = paths[policies[0]]
            gates = {name: upstream(primary[name]) for name in CLASSES}
            if any(upstream(v[name]) != gates[name] for v in paths.values() for name in CLASSES):
                raise ValueError("Common upstream gates differ between paired policies")
            row = dict(seed=c["seed"], fixture_sha256=c["fixture_sha256"], paths=paths)
            if study == "deferred-reviews":
                row["device_support"] = raw_device_support(c, model, primary)
                signals.append(row["device_support"])
            rows.append(row)
            all_gates.append(gates)
        study_results[study] = dict(source_sha256=SOURCES[study][0],
                                    pooled_paths={p: sum_rows([v["paths"][p] for v in rows]) for p in policies},
                                    cohorts=rows)
    return dict(protocol=PLAN, historical_cohorts=len(all_gates), upstream=sum_rows(all_gates),
                device_audit_cohorts=len(signals), device_support=sum_rows(signals), studies=study_results,
                model_release="hold")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("build/cold-path.json"))
    path = parser.parse_args().output
    report = run()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    print(json.dumps({k: report[k] for k in ("upstream", "device_support")}, indent=2))
