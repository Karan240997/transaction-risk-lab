"""Measure which expiry promotion bound constrained recorded queue decisions."""
import json
from hashlib import sha256
from pathlib import Path

from bounded_expiry import MAX_RANK, WINDOW_SECONDS, compare, promote
from merchant_abstention import schedule
from merchant_lead import prepare_cohort
from movable_slot_expiry import SCORERS, trial_clocks
from pending_priority import CUT, RULE, TTL, fit_frozen_model, isolated_fixture
from risk_lab import velocity

SOURCE = Path(__file__).parent / "artifacts/bounded-expiry.json"
SOURCE_HASH = "2ae0491c79b42a42494a42c2d0a8ff3cf9f8ba6abe85026a94e9cc9e6adf6814"
PROTOCOL = "20f4b65584c26541347fbe8118b9fada7ee301bd"
RANK_BANDS = ("first", "second_third", "fourth_or_lower")
TIME_BANDS = ("within_hour", "over_hour")
COUNTS = ("staffed", "nonempty", "contested", "appearances", "unique_eligible",
          "actual_overrides", "changed_without_rank_bound", "changed_without_window")


def summarize(trace, by_id):
    counts = dict.fromkeys(COUNTS, 0)
    table = {band: dict.fromkeys(TIME_BANDS, 0) for band in RANK_BANDS}
    seen = set()
    for slot in trace:
        counts["staffed"] += 1
        eligible = [by_id[key] for key in slot["eligible"]]
        if not eligible:
            continue
        now = slot["time"]
        winner = promote(eligible, now)
        if winner.id != slot["winner"]:
            raise ValueError("Recorded decision disagrees with the bounded rule")
        near = []
        for rank, row in enumerate(eligible, start=1):
            remaining = row.ts + TTL - now
            if remaining < 0:
                raise ValueError("Expired candidate in recorded queue")
            band = "first" if rank == 1 else "second_third" if rank <= MAX_RANK else "fourth_or_lower"
            within = remaining <= WINDOW_SECONDS
            table[band]["within_hour" if within else "over_hour"] += 1
            if within:
                near.append(row)
            seen.add(row.id)
        counts["nonempty"] += 1
        counts["contested"] += int(len(eligible) >= 2)
        counts["appearances"] += len(eligible)
        counts["actual_overrides"] += int(winner.id != eligible[0].id)
        earliest_near = min(near, key=lambda row: row.ts, default=eligible[0])
        earliest_top = min(eligible[:MAX_RANK], key=lambda row: row.ts)
        counts["changed_without_rank_bound"] += int(earliest_near.id != winner.id)
        counts["changed_without_window"] += int(earliest_top.id != winner.id)
    counts["unique_eligible"] = len(seen)
    return dict(**counts, candidate_appearances=table)


def pooled(records):
    counts = {k: sum(r[k] for r in records) for k in COUNTS}
    counts["candidate_appearances"] = {
        band: {time: sum(r["candidate_appearances"][band][time] for r in records) for time in TIME_BANDS}
        for band in RANK_BANDS}
    return counts


def run():
    data = SOURCE.read_bytes()
    if sha256(data).hexdigest() != SOURCE_HASH:
        raise ValueError("Original trial scorecard changed")
    source = json.loads(data)
    dev, truth, digest = isolated_fixture(904, 0)
    if digest != source["development_sha256"]:
        raise ValueError("Development fixture changed")
    model = fit_frozen_model(dev, truth)
    cohorts = []
    for expected in source["cohorts"]:
        seed = expected["seed"]
        _, _, fixture, days, schedules, rows, labels, x = prepare_cohort(seed, schedule)
        if fixture != expected["fixture_sha256"]:
            raise ValueError("Cohort fixture changed")
        clocks, _ = trial_clocks(days, schedules["immediate"])
        slots = [(time, None) for time, _ in clocks["later"]]
        by_id = {row.id: row for row in rows}
        record = dict(seed=seed)
        for name, scores, cut in (("graph", model(x), CUT), ("velocity", velocity(x), RULE)):
            trace = []
            if compare(rows, scores, cut, labels, slots, trace=trace) != expected[name]:
                raise ValueError(f"Original {name} trial changed for seed {seed}")
            record[name] = summarize(trace, by_id)
        cohorts.append(record)
    return dict(protocol=PROTOCOL, source_sha256=SOURCE_HASH, cohorts=cohorts,
                pooled={s: pooled([r[s] for r in cohorts]) for s in SCORERS}, release=source["release"])


if __name__ == "__main__":
    report = run()
    path = Path("build/expiry-bound-support.json")
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    print(json.dumps(report["pooled"], indent=2))
