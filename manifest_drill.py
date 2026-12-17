"""Crash and resume a synthetic manifest worker against a separate durable local sink."""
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

from late_close import Counts, DAYS, LATE, generate
from manifest_worker import connect, consume, dispatch
from sparse_monitor import monitor

PLAN = "5b06271d73d025d07e2224d95a8f92472fe05117"
CRASHES = ("before_commit", "after_commit", "sink_before_ack")


def fixture():
    arrivals, oracle = [], []
    for seed in range(1165, 1173):
        for arm, days in zip(("control", "injected"), generate(seed), strict=True):
            stream = f"{seed}/{arm}"
            for day, (counts, flags) in enumerate(zip(days, monitor(days), strict=True), 1):
                arrivals.append((day + LATE.get(day, 0), stream, day, counts))
                for name, flag in zip(("daily", "evidence"), flags, strict=True):
                    state = "warmup" if day < 7 else "low_exposure"
                    if flag is not None:
                        state = "flag" if flag else "clear"
                    oracle.append((stream, day, name, state))
    log = []
    for _, stream, day, c in sorted(arrivals):
        row = [stream, day, 1, c.attempts, c.eligible, c.alerts]
        log.extend([row, row])
        if day % 7 == 0:
            conflict = [*row[:3], c.attempts+1, c.eligible, c.alerts]
            log.extend([conflict, conflict])
    return log, sorted(oracle)


def read_approvals(path):
    """Read the operator-owned local allowlist independently of the immutable delivery log."""
    approvals = {}
    for stream, day, revision, n, e, a in json.loads(path.read_text()):
        if (not isinstance(stream, str) or not stream.strip()
                or any(type(x) is not int for x in (day, revision, n, e, a)) or day < 1 or revision < 2):
            raise ValueError("Invalid trusted approval")
        Counts(n, e, a)
        key = stream, day, revision
        if key in approvals:
            raise ValueError("Repeated approval identity")
        approvals[key] = n, e, a
    return approvals


def worker(directory, source, crash, approvals=None):
    with closing(connect(directory)) as db, closing(sqlite3.connect(directory / "sink.db")) as sink:
        cursor = db.execute("SELECT last_offset FROM cursor_state").fetchone()[0]
        with source.open("rb") as f:
            # The fixture's fixed-width records permit direct seek from the committed offset.
            f.seek(cursor * 96)
            for offset, line in enumerate(f, cursor + 1):
                stream, day, rev, n, e, a = json.loads(line)
                consume(db, offset, (stream, day, rev), Counts(n, e, a), crash if offset == 257 else None,
                        approvals=approvals)
        dispatch(db, sink, crash)


def snapshot(directory, oracle):
    with closing(connect(directory)) as db, closing(sqlite3.connect(directory / "sink.db")) as sink:
        verdicts = db.execute("SELECT * FROM verdicts ORDER BY stream,day,rule").fetchall()
        if verdicts != oracle:
            raise AssertionError("Monitor parity failed")
        ledger = {}
        for table in ("manifests", "quarantine", "outbox", "deliveries", "verdicts", "cursor_state"):
            ledger[table] = sorted(db.execute("SELECT * FROM " + table).fetchall())
        receipts = sorted(sink.execute("SELECT * FROM receipts").fetchall())
        if receipts != [row[:-1] for row in ledger["outbox"]] or any(row[-1] != 1 for row in ledger["outbox"]):
            raise AssertionError("Receipt and acknowledgment mismatch")
        released = sorted((s, day, rule, state) for s, _, _, body in receipts for day, rule, state in json.loads(body))
        if released != oracle:
            raise AssertionError("Receipt payloads must include each final verdict once")
        ledger["receipts"] = receipts
        return dict(state_sha256=hashlib.sha256(json.dumps(ledger).encode()).hexdigest(),
                    deliveries=dict(Counter(r for _, r in ledger["deliveries"])), conflicts=len(ledger["quarantine"]),
                    notifications=len(receipts), matched_verdicts=len(verdicts))


def run(repeats):
    log, oracle = fixture()
    result = dict(protocol=PLAN, input_records=len(log), scenarios={})
    timings = {}
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        path = root / "input.jsonl"
        with path.open("wb") as f:
            for row in log:
                record = json.dumps(row).encode()
                if len(record) > 95:
                    raise ValueError("Record exceeds fixture stride")
                f.write(record.ljust(95) + b"\n")
        for scenario in ("uninterrupted", *CRASHES):
            times = []
            for i in range(repeats if scenario != "uninterrupted" else 1):
                dest = root / f"{scenario}-{i}"
                dest.mkdir()
                cmd = [sys.executable, __file__, "--worker", str(dest), "--source", str(path)]
                if scenario != "uninterrupted":
                    failed = subprocess.run([*cmd, "--crash", scenario])
                    if failed.returncode != 73:
                        raise RuntimeError("Requested abrupt exit was not observed")
                with closing(connect(dest)) as db:
                    offset = db.execute("SELECT last_offset FROM cursor_state").fetchone()[0]
                    acknowledged = db.execute("SELECT count(*) FROM outbox WHERE ack=1").fetchone()[0]
                expected = {"uninterrupted": 0, "before_commit": 256, "after_commit": 257, "sink_before_ack": len(log)}
                if offset != expected[scenario]:
                    raise AssertionError("Checkpoint mismatch")
                sink_receipts = 0
                if scenario == "sink_before_ack":
                    with closing(sqlite3.connect(dest / "sink.db")) as sink:
                        sink_receipts = sink.execute("SELECT count(*) FROM receipts").fetchone()[0]
                    if (sink_receipts, acknowledged) != (1, 0):
                        raise AssertionError("Ambiguous sink acknowledgment boundary was not exercised")
                start = time.perf_counter()
                subprocess.run(cmd, check=True)
                times.append(round((time.perf_counter()-start)*1000, 3))
                current = snapshot(dest, oracle)
                if scenario == "uninterrupted":
                    result["baseline"] = current
                if current != result["baseline"]:
                    raise AssertionError("Recovered durable state differs from baseline")
                result["scenarios"][scenario] = dict(checkpoint=offset, inputs_remaining=len(log)-offset,
                                                     acknowledged_before_resume=acknowledged,
                                                     sink_receipts_before_resume=sink_receipts)
            timings[scenario] = times
    return result, timings


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", type=Path)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--approvals", type=Path, help="Operator-provided trusted JSON counts allowlist")
    parser.add_argument("--crash", choices=CRASHES)
    parser.add_argument("--output", type=Path, default=Path("build/manifest-recovery.json"))
    args = parser.parse_args()
    if args.worker:
        worker(args.worker, args.source, args.crash, read_approvals(args.approvals) if args.approvals else None)
    else:
        result, timings = run(3)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2) + "\n")
        print(json.dumps(dict(result=result, process_ms=timings), indent=2))
