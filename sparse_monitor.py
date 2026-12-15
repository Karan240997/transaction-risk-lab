"""Replay two day-close monitoring rules on paired synthetic alert-count streams."""
import argparse
from collections import deque
from dataclasses import dataclass
from functools import lru_cache
import json
from math import ceil
from pathlib import Path
import random

PLAN = "8c6f831d01ae337857860fdfce072787b9968115"
SEEDS = range(1101, 1165)
FIRST, LAST, DAYS = 15, 28, 42
RULES = ("daily", "evidence")


@dataclass(frozen=True)
class Counts:
    attempts: int
    eligible: int
    alerts: int

    def __post_init__(self):
        if not 0 <= self.alerts <= self.eligible <= self.attempts or self.attempts == 0:
            raise ValueError("Expected nested counts and positive daily exposure")


@lru_cache(maxsize=128)
def critical_alerts(n):
    """Smallest k with P[Bin(n, 1/2000) >= k] <= 1/20, by integer arithmetic."""
    denominator = 2000 ** n
    tail = denominator
    mass = 1999 ** n  # unnormalized probability mass for zero alerts
    for k in range(n + 1):
        tail -= mass
        if 20 * tail <= denominator:
            return k + 1
        mass = mass * (n - k) // (1999 * (k + 1))
    raise ArithmeticError("Binomial distribution did not normalize")


def daily_alarm(day):
    return day.alerts * 2000 > day.attempts


def evidence_alarm(window):
    if len(window) != 7 or sum(day.eligible for day in window) < 50:
        return None
    return sum(day.alerts for day in window) >= critical_alerts(sum(day.attempts for day in window))


def monitor(days):
    """Yield daily and evidence flags at each close; None indicates insufficient evidence."""
    window = deque(maxlen=7)
    for day in days:
        window.append(day)
        yield daily_alarm(day), evidence_alarm(window)


def simulate(seed):
    rng = random.Random(seed)
    control, injected = [], []
    for day in range(1, DAYS + 1):
        shift = FIRST <= day <= LAST
        eligible = baseline = altered = 0
        for _ in range(500):
            include, value = rng.random(), rng.random()
            if include < .02:
                eligible += 1
                baseline += value < .02
                altered += value < (.08 if shift else .02)
        control.append(Counts(500, eligible, baseline))
        injected.append(Counts(500, eligible, altered))
    return control, injected


def nearest_rank(values, probability):
    return sorted(values)[ceil(len(values) * probability) - 1] if values else None


def episode_count(flags):
    return sum(flag is True and prior is not True for prior, flag in zip([None, *flags], flags))


def evaluate(seed):
    control, injected = simulate(seed)
    control_flags, injection_flags = list(monitor(control)), list(monitor(injected))
    records = [[c.attempts, c.eligible, c.alerts, s.alerts, *cf, *sf]
               for c, s, cf, sf in zip(control, injected, control_flags, injection_flags, strict=True)]
    observations = {}
    for i, rule in enumerate(RULES):
        c = [flags[i] for flags in control_flags]
        s = [flags[i] for flags in injection_flags]
        delay = next((j for j, flag in enumerate(s[FIRST - 1:LAST], 1) if flag), None)
        observations[rule] = dict(control_flag_days=c.count(True), control_episodes=episode_count(c),
                                  control_unavailable=c.count(None), delay_days=delay,
                                  already_active=(delay == 1 and s[FIRST - 2] is True),
                                  post_shift_flag_days=s[LAST:].count(True))
    return dict(seed=seed, days=records, observations=observations)


def run():
    streams = [evaluate(seed) for seed in SEEDS]
    summary = {}
    for rule in RULES:
        results = [s["observations"][rule] for s in streams]
        delays = [r["delay_days"] for r in results if r["delay_days"] is not None]
        summary[rule] = {k: sum(r[k] for r in results) for k in
                         ("control_flag_days", "control_episodes", "control_unavailable", "already_active",
                          "post_shift_flag_days")}
        summary[rule].update(control_exposure_days=len(results) * DAYS, detected=len(delays),
                             missed=len(results) - len(delays), median_delay=nearest_rank(delays, .5),
                             p95_delay=nearest_rank(delays, .95), max_delay=max(delays, default=None))
    return dict(protocol=PLAN, critical_alerts_at_3500=critical_alerts(3500), summary=summary,
                day_columns=["attempts", "eligible", "control_alerts", "injected_alerts",
                             "control_daily", "control_evidence", "injected_daily", "injected_evidence"],
                streams=streams, model_release="hold")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("build/sparse-monitor.json"))
    path = parser.parse_args().output
    result = run()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, separators=(",", ":")) + "\n")
    print(json.dumps(result["summary"], indent=2))
