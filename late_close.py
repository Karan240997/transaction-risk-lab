"""Replay variable daily exposure and late feed manifests through locked monitors."""
import argparse
from collections import Counter
from dataclasses import asdict, dataclass
import json
from pathlib import Path
import random

from sparse_monitor import Counts, DAYS, FIRST, LAST, RULES, daily_alarm, episode_count, evidence_alarm, nearest_rank

PLAN = "d27681074ef7b809595154cdd59b945ed8489fa5"
VOLUMES = (100, 250, 500, 800, 1000, 650, 200)
LATE = {9: 1, 16: 2, 25: 1, 36: 2, 42: 1}
SEEDS = range(1165, 1229)


@dataclass(frozen=True)
class Close:
    source_day: int
    initial: str
    final: str
    release_day: int


def generate(seed):
    rng = random.Random(seed)
    control, injected = [], []
    for day in range(1, DAYS + 1):
        n = VOLUMES[(day - 1) % len(VOLUMES)]
        eligible = base = shifted = 0
        for _ in range(n):
            include, value = rng.random(), rng.random()
            if include < .02:
                eligible += 1
                base += value < .02
                shifted += value < (.08 if FIRST <= day <= LAST else .02)
        control.append(Counts(n, eligible, base))
        injected.append(Counts(n, eligible, shifted))
    return control, injected


def status(rule, target, available):
    if rule == "daily":
        counts = available.get(target)
        if counts is None:
            return "incomplete"
        alarm = daily_alarm(counts)
    else:
        if target < 7:
            return "warmup"
        window = [available.get(d) for d in range(target - 6, target + 1)]
        if None in window:
            return "incomplete"
        alarm = evidence_alarm(window)
        if alarm is None:
            return "low_exposure"
    return "flag" if alarm else "clear"


def replay(days, lateness):
    """Release complete manifests before evaluating open verdicts at each processing close."""
    if any(d < 1 or d > len(days) or delay < 0 for d, delay in lateness.items()):
        raise ValueError("Invalid manifest schedule")
    deliveries = {}
    for d, counts in enumerate(days, 1):
        deliveries.setdefault(d + lateness.get(d, 0), []).append((d, counts))
    pending, available = set(), {}
    verdicts = {rule: {} for rule in RULES}
    for today in range(1, max(deliveries, default=0) + 1):
        available.update(deliveries.get(today, ()))
        if today <= len(days):
            pending.update((rule, today) for rule in RULES)
        for rule, target in sorted(pending):
            final = status(rule, target, available)
            if final == "incomplete":
                continue
            initial = final if today == target else "incomplete"
            verdicts[rule][target] = Close(target, initial, final, today)
            pending.remove((rule, target))
    if pending:
        raise RuntimeError("A scheduled manifest never arrived")
    return {rule: [rows[d] for d in sorted(rows)] for rule, rows in verdicts.items()}


def control_pages(closes, horizon):
    pages = {c.release_day for c in closes if c.final == "flag"}
    return len(pages), episode_count([d in pages for d in range(1, horizon + 1)])


def delay(closes):
    emitted = [c.release_day for c in closes if c.final == "flag"
               and FIRST <= c.source_day <= c.release_day <= LAST]
    return min(emitted) - FIRST + 1 if emitted else None


def evaluate(seed, trace=False):
    streams = dict(zip(("control", "injected"), generate(seed), strict=True))
    metrics, history = {}, {}
    baseline = {}
    for timing, lateness in (("on_time", {}), ("late", LATE)):
        arms = {arm: replay(days, lateness) for arm, days in streams.items()}
        metrics[timing] = {}
        if trace:
            history[timing] = {arm: {rule: [asdict(c) for c in closes] for rule, closes in result.items()}
                               for arm, result in arms.items()}
        for rule in RULES:
            control = arms["control"][rule]
            pages, episodes = control_pages(control, DAYS + 1)
            tally = dict(control_page_days=pages, control_episodes=episodes,
                         injected_delay_days=delay(arms["injected"][rule]))
            for arm in arms:
                rows = arms[arm][rule]
                finals = [c.final for c in rows]
                if timing == "on_time":
                    baseline[arm, rule] = finals
                mismatch = sum(a != b for a, b in zip(finals, baseline[arm, rule], strict=True))
                if mismatch:
                    raise RuntimeError("Final verdict differs from complete source-day evaluation")
                waits = Counter(c.release_day - c.source_day for c in rows if c.initial == "incomplete")
                tally[arm] = dict(incomplete=sum(waits.values()), revised=sum(waits.values()),
                                  low_exposure=finals.count("low_exposure"), warmup=finals.count("warmup"),
                                  wait_days={str(k): v for k, v in sorted(waits.items())},
                                  final_mismatches=mismatch)
            metrics[timing][rule] = tally
    row = dict(seed=seed, metrics=metrics)
    if trace:
        row["trace"] = dict(source=[dict(day=i, final_manifest_day=i + LATE.get(i, 0),
                                         attempts=c.attempts, eligible=c.eligible,
                                         control_alerts=c.alerts, injected_alerts=s.alerts)
                                    for i, (c, s) in enumerate(zip(*streams.values(), strict=True), 1)],
                            closes=history)
    return row


def aggregate(rows):
    result = {}
    for timing in ("on_time", "late"):
        result[timing] = {}
        for rule in RULES:
            metrics = [r["metrics"][timing][rule] for r in rows]
            delays = [m["injected_delay_days"] for m in metrics if m["injected_delay_days"] is not None]
            combined = {k: sum(m[k] for m in metrics) for k in ("control_page_days", "control_episodes")}
            combined.update(detected=len(delays), streams=len(metrics), median_delay_days=nearest_rank(delays, .5),
                            p95_delay_days=nearest_rank(delays, .95))
            for arm in ("control", "injected"):
                totals = {k: sum(m[arm][k] for m in metrics)
                          for k in ("incomplete", "revised", "low_exposure", "warmup", "final_mismatches")}
                waits = Counter()
                for m in metrics:
                    waits.update(m[arm]["wait_days"])
                totals.update(wait_days=dict(sorted(waits.items())), max_revision_wait_days=max(map(int, waits), default=0))
                combined[arm] = totals
            result[timing][rule] = combined
    return result


def run():
    rows = [evaluate(seed, trace=seed == SEEDS.start) for seed in SEEDS]
    return dict(protocol=PLAN, weekly_attempts=VOLUMES, delayed_source_days=LATE,
                processing_days=DAYS + 1, model_release="hold", summary=aggregate(rows), streams=rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("build/late-close.json"))
    output = parser.parse_args().output
    scorecard = run()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(scorecard, separators=(",", ":")) + "\n")
    print(json.dumps(scorecard["summary"], indent=2))
