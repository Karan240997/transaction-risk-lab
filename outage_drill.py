"""Measure isolated correction delivery using the approved-revision fixture."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from time import perf_counter

from late_close import Counts
from manifest_worker import connect, consume, deliver_correction, dispatch, poll_corrections
from revision_drill import corrections_fixture

DESKS = ("risk-desk", "monitoring-desk")


def received(sink):
    return {desk: list(sink.execute("SELECT * FROM correction_receipts WHERE recipient=? ORDER BY rowid", (desk,)))
            for desk in DESKS}


def exercise():
    log, _, approvals, revisions = corrections_fixture()
    results = {}
    with TemporaryDirectory() as temp:
        root = Path(temp)
        with closing(connect(root)) as base, closing(sqlite3.connect(":memory:")) as original:
            for offset, (stream, day, rev, n, e, a) in enumerate(log, 1):
                consume(base, offset, (stream, day, rev), Counts(n, e, a))
            dispatch(base, original)
            for offset, (key, counts, _) in enumerate(revisions, len(log) + 1):
                consume(base, offset, key, counts, approvals=approvals)
            with closing(sqlite3.connect(":memory:")) as ref, closing(sqlite3.connect(":memory:")) as receiver:
                base.backup(ref)
                original.backup(receiver)
                dispatch(ref, receiver)
                expected = received(receiver)
            for down in DESKS:
                path = root / down
                path.mkdir()
                peer = next(d for d in DESKS if d != down)
                failures = []
                with closing(connect(path)) as db, closing(sqlite3.connect(path / "receiver.db")) as sink:
                    base.backup(db)
                    original.backup(sink)
                    def deliver(row):
                        if row[3] == down and tick < 15:
                            failures.append(tick)
                            raise ConnectionError("simulated desk unavailable")
                        deliver_correction(sink, row)

                    for tick in range(14):
                        attempts = poll_corrections(db, deliver, tick)
                        if max(attempts.values()) > 16:
                            raise AssertionError("Batch limit exceeded")
                with closing(connect(path)) as db, closing(sqlite3.connect(path / "receiver.db")) as sink:
                    tick = 14
                    if poll_corrections(db, deliver, tick)[down]:
                        raise AssertionError("Restart ignored durable retry deadline")
                    before = received(sink)
                    if failures != [0, 1, 3, 7] or before[down] or before[peer] != expected[peer][:240]:
                        raise AssertionError("Peer progress or retry schedule mismatch")
                    start = perf_counter()
                    tick = 15
                    while db.execute("SELECT 1 FROM corrections WHERE ack=0 LIMIT 1").fetchone():
                        attempted = poll_corrections(db, lambda row: deliver_correction(sink, row), tick)
                        if not 0 < sum(attempted.values()) or max(attempted.values()) > 16:
                            raise AssertionError("Recovery made no progress or exceeded budget")
                        tick += 1
                    elapsed = round((perf_counter() - start) * 1000, 3)
                    if received(sink) != expected:
                        raise AssertionError("Recovery diverged from uninterrupted receipt order or content")
                results[down] = dict(failed_ticks=failures, healthy_delivered_before_restore=len(before[peer]),
                                     recovered=len(expected[down]), recovery_polls=tick-15, recovery_ms=elapsed)
    return results


if __name__ == "__main__":
    print(json.dumps(exercise(), indent=2))
