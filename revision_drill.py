"""Replay approved synthetic manifest corrections and recover the local notification dispatcher."""
import argparse
from collections import Counter
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time

from late_close import Counts
from manifest_drill import fixture
from manifest_worker import connect, consume, dispatch
from sparse_monitor import monitor

PLAN = "8b29ab0d22c3cae17f746e711fc03a858688b66d"


def reference(days):
    decisions = {}
    for day, flags in enumerate(monitor(days), 1):
        for rule, flag in zip(("daily", "evidence"), flags, strict=True):
            state = "warmup" if day < 7 else "low_exposure"
            if flag is not None:
                state = "flag" if flag else "clear"
            decisions[day, rule] = state
    return decisions


def corrections_fixture():
    log, _ = fixture()
    streams = {}
    for stream, day, _, n, e, a in log:
        streams.setdefault(stream, {}).setdefault(day, Counts(n, e, a))
    approvals, cases = {}, []
    for stream, counts in sorted(streams.items()):
        for day in (14, 28):
            original = counts[day]
            changed = Counts(original.attempts, max(original.eligible, 10), 10)
            other = Counts(changed.attempts + 1, changed.eligible, changed.alerts)
            for rev, c in ((2, changed), (3, original)):
                approvals[stream, day, rev] = c.attempts, c.eligible, c.alerts
            for rev, payload, result in ((3, original, "gap"), (2, other, "unauthorized"),
                                         (2, changed, "accepted"), (2, changed, "duplicate"),
                                         (1, original, "stale"), (2, other, "conflict"), (3, original, "accepted")):
                cases.append(((stream, day, rev), payload, result))
    return log, streams, approvals, cases


def dispatch_process(root, crash):
    with closing(connect(root)) as db, closing(sqlite3.connect(root / "sink.db")) as sink:
        dispatch(db, sink, crash)


def run(repeats=3):
    log, streams, approvals, cases = corrections_fixture()
    counts, kinds = Counter(), Counter()
    timings = []
    with tempfile.TemporaryDirectory() as name:
        root = Path(name)
        with closing(connect(root)) as db, closing(sqlite3.connect(root / "sink.db")) as sink:
            for offset, (stream, day, rev, n, e, a) in enumerate(log, 1):
                consume(db, offset, (stream, day, rev), Counts(n, e, a))
            dispatch(db, sink)
            originals = sorted(sink.execute("SELECT * FROM receipts").fetchall())
            origin = {(stream, target, rule): day for stream, day, _, body in originals
                      for target, rule, _ in json.loads(body)}
            expected = {}
            for offset, (key, c, outcome) in enumerate(cases, len(log) + 1):
                stream, day, rev = key
                days = streams[stream]
                prior = reference([days[d] for d in sorted(days)])
                consume(db, offset, key, c, approvals=approvals)
                result, = db.execute("SELECT result FROM deliveries WHERE offset=?", (offset,)).fetchone()
                if result != outcome:
                    raise AssertionError((key, result, outcome))
                counts[result] += 1
                if result == "accepted":
                    days[day] = c
                final = reference([days[d] for d in sorted(days)])
                actual = {(d, r): v for d, r, v in db.execute("SELECT day,rule,verdict FROM verdicts WHERE stream=?", (stream,))}
                if actual != final:
                    raise AssertionError("Incremental verdicts diverged from full recomputation")
                for (target, rule), value in final.items():
                    old = prior[target, rule]
                    if value != old:
                        recipient = "risk-desk" if rule == "daily" else "monitoring-desk"
                        ident = (*key, recipient, origin[stream, target, rule])
                        expected.setdefault(ident, []).append([target, rule, old, value])
                        kinds[rule] += 1
            expected_rows = sorted((*k, json.dumps(v, separators=(",", ":"))) for k,v in expected.items())
            pending = sorted(db.execute("SELECT stream,day,revision,recipient,original_day,body FROM corrections"))
            if pending != expected_rows:
                raise AssertionError("Correction routing or original link mismatch")
            for attempt in range(repeats + 1):
                dest = root / str(attempt)
                dest.mkdir()
                with closing(connect(dest)) as db_copy, closing(sqlite3.connect(dest / "sink.db")) as sink_copy:
                    db.backup(db_copy)
                    sink.backup(sink_copy)
                cmd = [sys.executable, __file__, "--dispatch", str(dest)]
                if attempt:
                    crash = subprocess.run([*cmd, "--crash"])
                    if crash.returncode != 73:
                        raise AssertionError("Expected abrupt process termination")
                    with closing(connect(dest)) as d, closing(sqlite3.connect(dest / "sink.db")) as s:
                        if s.execute("SELECT COUNT(*) FROM correction_receipts").fetchone() != (1,) or d.execute(
                                "SELECT SUM(ack) FROM corrections").fetchone() != (0,):
                            raise AssertionError("Ambiguous receipt was not exercised")
                start = time.perf_counter()
                subprocess.run(cmd, check=True)
                if attempt:
                    timings.append(round(1000*(time.perf_counter()-start), 3))
                with closing(connect(dest)) as d, closing(sqlite3.connect(dest / "sink.db")) as s:
                    if (sorted(s.execute("SELECT * FROM correction_receipts")) != expected_rows
                            or sorted(s.execute("SELECT * FROM receipts")) != originals
                            or d.execute("SELECT count(*) FROM corrections WHERE ack=0").fetchone() != (0,)):
                        raise AssertionError("Recovery receipt parity failed")
    return dict(protocol=PLAN, original_receipts=len(originals), original_verdicts=len(origin), inputs=dict(counts),
                changes=dict(kinds), unique_corrections=len(expected_rows),
                receipt_sha256=hashlib.sha256(json.dumps(expected_rows).encode()).hexdigest()), timings


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("build/manifest-revisions.json"))
    parser.add_argument("--dispatch", type=Path)
    parser.add_argument("--crash", action="store_true")
    args = parser.parse_args()
    if args.dispatch:
        dispatch_process(args.dispatch, "correction_before_ack" if args.crash else None)
    else:
        result, timing = run()
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2)+"\n")
        print(json.dumps(dict(result=result, restart_ms=timing), indent=2))
