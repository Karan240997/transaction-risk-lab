"""Attribute a frozen merchant alert-rate difference using exact count arithmetic."""
import argparse
from dataclasses import asdict, dataclass
from fractions import Fraction
from hashlib import sha256
from itertools import permutations
import json
from math import prod
from pathlib import Path

ROOT = Path(__file__).resolve().parent / "artifacts"
PLAN = "ada607aafba14ac902ae525f71e8cf4f32532a4d"
SOURCES = {"merchant-volume": "a6459200990ea3976dfe522618df9f9fa4cc1c65af34329f1669559ddbf1b7f7",
           "merchant-holdout": "df510c6a5d5567a4eb9635fc1f377de01efefe4bcd067831744c5ed18b504f99"}
FACTORS = ("target_prevalence", "history_coverage", "crossing_rate")


@dataclass(frozen=True)
class Funnel:
    attempts: int
    target: int
    supported: int
    alerts: int

    def __post_init__(self):
        if not 0 <= self.alerts <= self.supported <= self.target <= self.attempts or self.attempts == 0:
            raise ValueError("Expected positive attempts and nested merchant counts")

    def factors(self):
        return (Fraction(self.target, self.attempts),
                Fraction(self.supported, self.target) if self.target else None,
                Fraction(self.alerts, self.supported) if self.supported else None)

    def demand(self):
        return Fraction(10_000 * self.alerts, self.attempts)

    def report(self):
        return dict(counts=asdict(self), factors=dict(zip(FACTORS, self.factors(), strict=True)),
                    alerts_per_10000=self.demand())


def attribution(before, after):
    old, new = before.factors(), after.factors()
    change = after.demand() - before.demand()
    if None in old or None in new:
        return dict(change_per_10000=change, contributions_per_10000=None)
    effects = [Fraction(0)] * 3
    for order in permutations(range(3)):
        rates = list(old)
        previous = before.demand()
        for index in order:
            rates[index] = new[index]
            current = 10_000 * prod(rates)
            effects[index] += (current - previous) / 6
            previous = current
    if sum(effects) != change:
        raise ArithmeticError("Contributions do not reconcile to observed change")
    return dict(change_per_10000=change, contributions_per_10000=dict(zip(FACTORS, effects, strict=True)))


def development_counts(window):
    f = Funnel(window["attempts"], window["target"], window["supported"], window["alert_counts"]["merchant_extra"])
    if f.alerts != len(set(window["merchant_ids"])):
        raise ValueError("Development alert ledger disagrees with counts")
    return f


def holdout_counts(cohort):
    groups = list(cohort["targets"].values())
    m = cohort["policies"]["merchant"]["overall"]
    g = cohort["policies"]["graph"]["overall"]
    f = Funnel(m["attempts"], *(sum(group[k] for group in groups) for k in ("target", "supported", "flagged")))
    ledger = cohort["extra_decisions"]["merchant"]
    if (f.alerts != len(ledger) or f.alerts != len({e["id"] for e in ledger})
            or f.alerts != m["tp"] + m["fp"] - g["tp"] - g["fp"]):
        raise ValueError("Device strata, decisions and incremental alerts disagree")
    return f


def pool(windows):
    return Funnel(*(sum(getattr(w, key) for w in windows) for key in Funnel.__annotations__))


def source(name):
    data = (ROOT / (name + ".json")).read_bytes()
    if sha256(data).hexdigest() != SOURCES[name]:
        raise ValueError("Frozen source digest mismatch: " + name)
    return json.loads(data)


def run():
    development, holdout = source("merchant-volume"), source("merchant-holdout")
    if development["cutoff"] != holdout["merchant_ratio_cutoff"] or development["cutoff"] != "6731/1406":
        raise ValueError("Expected the same locked cutoff in both sources")
    anchor = development_counts(development["verification"])
    cohorts = holdout["cohorts"]
    if ([c["seed"] for c in cohorts] != list(range(1033, 1057)) or
            len({c["fixture_sha256"] for c in cohorts}) != len(cohorts)):
        raise ValueError("Missing, repeated or unexpected holdout cohort")
    windows = [holdout_counts(c) for c in cohorts]
    pooled = pool(windows)
    rows = []
    for i, (c, w) in enumerate(zip(cohorts, windows, strict=True)):
        omitted = pool(windows[:i] + windows[i + 1:])
        rows.append(dict(seed=c["seed"], fixture_sha256=c["fixture_sha256"], **w.report(),
                         **attribution(anchor, w), pooled_change_without_seed=omitted.demand() - anchor.demand()))

    sensitivity = []
    for alerts in (anchor.alerts - 1, anchor.alerts, anchor.alerts + 1):
        alternate = Funnel(anchor.attempts, anchor.target, anchor.supported, alerts)
        sensitivity.append(dict(development_alerts=alerts, development_per_10000=alternate.demand(),
                                change_per_10000=pooled.demand() - alternate.demand()))
    return dict(protocol=PLAN, source_sha256=SOURCES, cutoff=development["cutoff"],
                calibration=development_counts(development["calibration"]).report(), development=anchor.report(),
                holdout=pooled.report(), comparison=attribution(anchor, pooled), cohorts=rows,
                development_count_sensitivity=sensitivity, model_release="hold")


def encode_fraction(value):
    if not isinstance(value, Fraction):
        raise TypeError(type(value).__name__)
    return str(value)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("build/merchant-volume-shift.json"))
    path = parser.parse_args().output
    report = run()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2, default=encode_fraction) + "\n")
    print("Change per 10,000", float(report["comparison"]["change_per_10000"]))
    for name, effect in report["comparison"]["contributions_per_10000"].items():
        print(name, f"{float(effect):+.6f}")
