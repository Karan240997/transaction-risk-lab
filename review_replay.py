"""Deterministic shadow review dispatch for one synthetic day; no banking integration."""
from dataclasses import asdict, dataclass, replace
import json

DAY_MINUTES = 1440
FLOOR = 60  # integer score points, not a calibrated probability
CAP = 3
TICKS = (4, 6, 8)


@dataclass(frozen=True)
class Attempt:
    id: str
    arrival: int
    visible: int
    score: int
    deadline: int
    sequence: int


ROWS = tuple(Attempt(*row, sequence=i) for i, row in enumerate([
    ("H", 0, 0, 99, 2), ("A", 0, 0, 61, 4), ("B", 1, 1, 63, 4),
    ("C", 2, 2, 70, 8), ("D", 3, 4, 95, 4), ("E", 5, 5, 90, 7),
    ("F", 7, 7, 85, 9), ("G", 8, 8, 59, 9),
]))
# Final synthetic outcomes are deliberately not part of the dispatch input.
FINAL_LABELS = {"H": 1, "A": 0, "B": 0, "C": 0, "D": 1, "E": 1, "F": 1, "G": 0}


def unique(rows):
    seen = {}
    for row in rows:
        if (not row.id or not 0 <= row.arrival <= row.visible < DAY_MINUTES
                or not row.arrival <= row.deadline < DAY_MINUTES
                or not 0 <= row.score <= 100 or row.sequence < 0):
            raise ValueError("invalid attempt for the synthetic day")
        if row.id in seen and row != seen[row.id]:
            raise ValueError(f"conflicting duplicate: {row.id}")
        seen[row.id] = row
    if len({r.sequence for r in seen.values()}) != len(seen):
        raise ValueError("source sequence must uniquely identify an attempt")
    return tuple(seen.values())


def priority(row):
    return (-row.score, row.sequence, row.id)


def replay(rows, policy, ticks=TICKS, capacity=CAP):
    """Dispatch never sees a score before visible, nor after the inclusive deadline."""
    rows = unique(rows)
    if capacity < 0:
        raise ValueError("capacity must be non-negative")
    result = []
    trace = []
    if policy == "hindsight":
        chosen = sorted((r for r in rows if r.score >= FLOOR), key=priority)[:capacity]
        return {"selected": [r.id for r in chosen], "trace": [], "online": False}
    if policy == "timed":
        if tuple(sorted(set(ticks))) != ticks or any(not 0 <= t < DAY_MINUTES for t in ticks):
            raise ValueError("ticks must be strictly increasing within the synthetic day")
    elif policy in ("threshold_only", "chronological_cap"):
        ticks = tuple(sorted({r.visible for r in rows}))
    else:
        raise ValueError(f"unknown policy: {policy}")
    for tick in ticks:
        remaining = capacity - len(result) if policy != "threshold_only" else None
        active = []
        reasons = {}
        for row in sorted(rows, key=lambda r: r.sequence):
            if row.id in result:
                reason = "already_selected"
            elif tick < row.arrival:
                continue  # an unarrived attempt must not appear in the trace
            elif tick > row.deadline:
                reason = "expired"
            elif tick < row.visible:
                reason = "score_not_visible"
            elif row.score < FLOOR:
                reason = "below_threshold"
            elif remaining is not None and remaining <= 0:
                reason = "capacity_exhausted"
            else:
                active.append(row)
                reason = "eligible_not_selected"
            reasons[row.id] = reason
        rank = priority if policy == "timed" else lambda r: (r.visible, r.sequence, r.id)
        ordered = sorted(active, key=rank)
        selected = ordered[:1] if policy == "timed" else ordered[:remaining]
        for row in selected:
            result.append(row.id)
            reasons[row.id] = "selected"
        trace.append({
            "minute": tick, "selected": [r.id for r in selected],
            "remaining_capacity": capacity - len(result) if remaining is not None else None,
            "reasons": reasons,
        })
    return {"selected": result, "trace": trace, "online": True}


def evaluate(result, mature_labels):
    """Join this already-matured evaluator view only after dispatch is frozen."""
    labels = [mature_labels.get(i) for i in result["selected"]]
    return {"labeled_positive": labels.count(1), "labeled_negative": labels.count(0),
            "label_unavailable": labels.count(None)}


def main():
    cases = {"on_time": ROWS, "delayed_score": tuple(
        replace(r, visible=5) if r.id == "D" else r for r in ROWS
    ), "exact_redelivery": ROWS + (ROWS[4],)}
    results = {}
    for case, rows in cases.items():
        results[case] = {}
        for policy in ("threshold_only", "chronological_cap", "timed", "hindsight"):
            result = replay(rows, policy)
            results[case][policy] = result | {"evaluation": evaluate(result, FINAL_LABELS)}
    print(json.dumps({"fixture": [asdict(row) for row in ROWS], "results": results}, indent=2))


if __name__ == "__main__":
    main()
