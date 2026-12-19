"""Time out a loopback receiver on either side of its durable commit."""
import asyncio
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from time import monotonic

from deadline_delivery import poll_loopback
from manifest_worker import connect, deliver_correction, prepare_correction_sink

DESKS = ("risk-desk", "monitoring-desk")


async def trial(folder, phase, timeout=0.4, count=16):
    expected = {}
    with closing(connect(folder)) as db, closing(sqlite3.connect(folder / "sink.db")) as sink:
        sink.execute("CREATE TABLE receipts(stream,day,revision,body)")
        sink.execute("INSERT INTO receipts VALUES ('s',1,1,'original')")
        prepare_correction_sink(sink)
        sink.commit()
        for desk in DESKS:
            expected[desk] = [("s", n, 2, desk, 1, str(n)) for n in range(1, count + 1)]
            db.executemany("INSERT INTO corrections VALUES (?,?,?,?,?,?,0)", expected[desk])
        db.commit()

        requests = {desk: 0 for desk in DESKS}
        stalled = asyncio.Event()
        closed = asyncio.Event()
        peers_during_stall = 0
        elapsed = None
        errors = []

        async def handle(desk, reader, writer):
            nonlocal peers_during_stall, elapsed
            try:
                row = tuple(json.loads(await reader.readline()))
                if row[3] != desk:
                    raise ValueError("Wrong recipient")
                requests[desk] += 1
                if desk == DESKS[0] and requests[desk] == 1:
                    if phase == "after_commit":
                        deliver_correction(sink, row)
                    start = monotonic()
                    stalled.set()
                    await reader.read()  # Sender closes on timeout.
                    elapsed = 1000 * (monotonic() - start)
                    closed.set()
                    return
                await stalled.wait()
                deliver_correction(sink, row)
                if desk == DESKS[1] and not closed.is_set():
                    peers_during_stall += 1
                writer.write(b"OK\n")
                await writer.drain()
            except Exception as exc:
                errors.append(repr(exc))
            finally:
                writer.close()
                await writer.wait_closed()

        servers = {}
        try:
            for desk in DESKS:
                servers[desk] = await asyncio.start_server(
                    lambda r, w, d=desk: handle(d, r, w), "127.0.0.1", 0)
            ports = {d: s.sockets[0].getsockname()[1] for d, s in servers.items()}
            attempts = await asyncio.to_thread(poll_loopback, folder, ports, 0, timeout, count)
            await asyncio.wait_for(closed.wait(), 2)
            before = sink.execute("SELECT count(*) FROM correction_receipts WHERE recipient=?", (DESKS[0],)).fetchone()[0]
            if attempts != {DESKS[0]: 1, DESKS[1]: count} or before != int(phase == "after_commit"):
                raise AssertionError((attempts, before, errors))
            if peers_during_stall == 0 or db.execute("SELECT COUNT(*) FROM corrections WHERE ack=0").fetchone() != (count,):
                raise AssertionError("Peer failed to progress or stalled request was acknowledged")
            await asyncio.to_thread(poll_loopback, folder, ports, 1, timeout, count)
            for desk in DESKS:
                actual = list(sink.execute("SELECT * FROM correction_receipts WHERE recipient=? ORDER BY rowid", (desk,)))
                if actual != expected[desk]:
                    raise AssertionError("Recovered receipts differ from ordered input")
            if errors or db.execute("SELECT count(*) FROM corrections WHERE ack=0").fetchone() != (0,):
                raise AssertionError(errors)
            return dict(phase=phase, deadline_ms=1000*timeout, observed_stall_ms=round(elapsed, 3),
                        peer_commits_during_stall=peers_during_stall, stalled_commits_before_retry=before,
                        requests=requests, ordered_unique_receipts=2*count)
        finally:
            for server in servers.values():
                server.close()
                await server.wait_closed()


async def exercise():
    results = []
    for phase in ("before_commit", "after_commit"):
        with TemporaryDirectory() as tmp:
            results.append(await trial(Path(tmp), phase))
    return results


if __name__ == "__main__":
    print(json.dumps(asyncio.run(exercise()), indent=2))
