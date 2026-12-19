"""Consume one immutable ordered log of final synthetic monitoring manifests."""
import json
import os
from pathlib import Path
import sqlite3

from late_close import Counts, status

SCHEMA = """
CREATE TABLE IF NOT EXISTS cursor_state(last_offset INTEGER NOT NULL);
INSERT INTO cursor_state SELECT 0 WHERE NOT EXISTS (SELECT 1 FROM cursor_state);
CREATE TABLE IF NOT EXISTS manifests(stream TEXT, day INTEGER, revision INTEGER, n INTEGER, e INTEGER, a INTEGER,
 PRIMARY KEY(stream,day,revision));
CREATE TABLE IF NOT EXISTS quarantine(stream TEXT, day INTEGER, revision INTEGER, n INTEGER, e INTEGER, a INTEGER,
 PRIMARY KEY(stream,day,revision,n,e,a));
CREATE TABLE IF NOT EXISTS verdicts(stream TEXT, day INTEGER, rule TEXT, verdict TEXT, PRIMARY KEY(stream,day,rule));
CREATE TABLE IF NOT EXISTS outbox(stream TEXT, day INTEGER, revision INTEGER, body TEXT, ack INTEGER DEFAULT 0,
 PRIMARY KEY(stream,day,revision));
CREATE TABLE IF NOT EXISTS corrections(stream TEXT, day INTEGER, revision INTEGER, recipient TEXT,
 original_day INTEGER, body TEXT, ack INTEGER DEFAULT 0, PRIMARY KEY(stream,day,revision,recipient,original_day));
CREATE TABLE IF NOT EXISTS deliveries(offset INTEGER PRIMARY KEY, result TEXT);
"""


def connect(directory):
    db = sqlite3.connect(Path(directory) / "worker.db")
    db.executescript(SCHEMA)
    return db


def terminate(actual, requested):
    if actual == requested:
        os._exit(73)


def release(db, key, payload):
    stream, day, revision = key
    db.execute("INSERT INTO manifests VALUES (?,?,?,?,?,?)", (*key, *payload))
    history = {}
    for target, n, e, a in db.execute(
            "SELECT day,n,e,a FROM manifests WHERE stream=? AND day BETWEEN ? AND ? ORDER BY day,revision",
            (stream, day-6, day+6)):
        history[target] = Counts(n, e, a)
    released, grouped = [], {}
    for target in sorted(d for d in history if d >= day):
        for rule in (("daily", "evidence") if target == day else ("evidence",)):
            decision = status(rule, target, history)
            if decision == "incomplete":
                continue
            identity = (stream, target, rule)
            prior = db.execute("SELECT verdict FROM verdicts WHERE stream=? AND day=? AND rule=?", identity).fetchone()
            if prior is None:
                released.append([target, rule, decision])
                db.execute("INSERT INTO verdicts VALUES (?,?,?,?)", (*identity, decision))
            elif prior[0] != decision:
                # Original first-release receipts are immutable, including those from older worker databases.
                origin, = db.execute(
                    "SELECT o.day FROM outbox o, json_each(o.body) j WHERE o.stream=? AND o.revision=1 "
                    "AND o.day BETWEEN ? AND ? AND json_extract(j.value,'$[0]')=? AND json_extract(j.value,'$[1]')=?",
                    (stream, max(1,target-6), target, target, rule)).fetchone()
                recipient = "risk-desk" if rule == "daily" else "monitoring-desk"
                grouped.setdefault((recipient, origin), []).append([target, rule, prior[0], decision])
                db.execute("UPDATE verdicts SET verdict=? WHERE stream=? AND day=? AND rule=?", (decision, *identity))
    if revision == 1:
        db.execute("INSERT INTO outbox(stream,day,revision,body) VALUES (?,?,?,?)",
                   (*key, json.dumps(released, separators=(",", ":"))))
    for (recipient, origin), changes in grouped.items():
        db.execute("INSERT INTO corrections(stream,day,revision,recipient,original_day,body) VALUES (?,?,?,?,?,?)",
                   (*key, recipient, origin, json.dumps(changes, separators=(",", ":"))))


def consume(db, offset, key, counts, crash=None, *, approvals=None):
    stream, day, revision = key
    payload = counts.attempts, counts.eligible, counts.alerts
    if any(type(x) is not int for x in (offset, day, revision, *payload)):
        raise ValueError("Expected integer offset, source day, revision and counts")
    if revision < 1 or (approvals is None and revision != 1) or not isinstance(stream, str) or not stream.strip() or day < 1:
        raise ValueError("Invalid stream, day or revision for configured worker")
    with db:
        db.execute("BEGIN IMMEDIATE")
        if offset != db.execute("SELECT last_offset+1 FROM cursor_state").fetchone()[0]:
            raise ValueError("Noncontiguous immutable input")
        latest = db.execute("SELECT revision,n,e,a FROM manifests WHERE stream=? AND day=? "
                            "ORDER BY revision DESC LIMIT 1", (stream, day)).fetchone()
        current = latest[0] if latest else 0
        if revision < current:
            result = "stale"
        elif revision > current + 1:
            result = "gap"
        elif revision == current + 1:
            if revision > 1 and approvals.get(key) != payload:
                result = "unauthorized"
            else:
                release(db, key, payload)
                result = "accepted"
        elif latest[1:] == payload:
            result = "duplicate"
        else:
            db.execute("INSERT OR IGNORE INTO quarantine VALUES (?,?,?,?,?,?)", (*key, *payload))
            result = "conflict"
        db.execute("INSERT INTO deliveries VALUES (?,?)", (offset, result))
        db.execute("UPDATE cursor_state SET last_offset=?", (offset,))
        terminate("before_commit", crash)
    terminate("after_commit", crash)


def dispatch(db, sink, crash=None):
    sink.execute("CREATE TABLE IF NOT EXISTS receipts(stream TEXT, day INTEGER, revision INTEGER, body TEXT, "
                 "PRIMARY KEY(stream,day,revision))")
    for stream, day, revision, body in db.execute(
            "SELECT stream,day,revision,body FROM outbox WHERE ack=0 ORDER BY rowid").fetchall():
        key = (stream, day, revision)
        with sink:
            sink.execute("INSERT OR IGNORE INTO receipts VALUES (?,?,?,?)", (*key, body))
            if sink.execute("SELECT body FROM receipts WHERE stream=? AND day=? AND revision=?", key).fetchone() != (body,):
                raise ValueError("Sink identity collision with different payload")
        terminate("sink_before_ack", crash)
        with db:
            db.execute("UPDATE outbox SET ack=1 WHERE stream=? AND day=? AND revision=?", key)

    prepare_correction_sink(sink)
    for row in db.execute("SELECT " + CORRECTION_COLUMNS + " FROM corrections "
                          "WHERE ack=0 ORDER BY rowid").fetchall():
        deliver_correction(sink, row)
        terminate("correction_before_ack", crash)
        with db:
            db.execute("UPDATE corrections SET ack=1" + CORRECTION_KEY, row[:-1])


CORRECTION_COLUMNS = "stream,day,revision,recipient,original_day,body"
CORRECTION_KEY = " WHERE stream=? AND day=? AND revision=? AND recipient=? AND original_day=?"


def prepare_correction_sink(sink):
    sink.execute("CREATE TABLE IF NOT EXISTS correction_receipts(stream TEXT, day INTEGER, revision INTEGER, "
                 "recipient TEXT, original_day INTEGER, body TEXT, PRIMARY KEY(stream,day,revision,recipient,original_day))")


def deliver_correction(sink, row):
    with sink:
        if not sink.execute("SELECT 1 FROM receipts WHERE stream=? AND day=? AND revision=1",
                            (row[0], row[4])).fetchone():
            raise ValueError("Original receipt unavailable")
        sink.execute("INSERT OR IGNORE INTO correction_receipts VALUES (?,?,?,?,?,?)", row)
        if sink.execute("SELECT body FROM correction_receipts" + CORRECTION_KEY, row[:-1]).fetchone() != (row[-1],):
            raise ValueError("Conflicting correction receipt")


def poll_corrections(db, deliver, tick, batch=16, *, desks=("risk-desk", "monitoring-desk")):
    """Dispatch pending corrections after original receipts have been delivered.

    One owner supplies nondecreasing integer ticks across restarts. A receiver
    reports transient unavailability with ConnectionError. Other errors surface.
    """
    if type(tick) is not int or tick < 0 or type(batch) is not int or batch < 1:
        raise ValueError("Expected nonnegative tick and positive batch")
    db.execute("CREATE TABLE IF NOT EXISTS desk_retry(recipient TEXT PRIMARY KEY, delay INTEGER, due INTEGER)")
    db.execute("CREATE INDEX IF NOT EXISTS pending_by_desk ON corrections(recipient) WHERE ack=0")
    attempts = {}
    for desk in desks:
        attempts[desk] = 0
        retry = db.execute("SELECT delay,due FROM desk_retry WHERE recipient=?", (desk,)).fetchone()
        if retry and tick < retry[1]:
            continue
        pending = db.execute("SELECT " + CORRECTION_COLUMNS + " FROM corrections "
                             "WHERE ack=0 AND recipient=? ORDER BY rowid LIMIT ?", (desk, batch)).fetchall()
        for row in pending:
            attempts[desk] += 1
            try:
                deliver(row)
            except ConnectionError:
                delay = min(8, 2 * retry[0]) if retry else 1
                with db:
                    db.execute("INSERT OR REPLACE INTO desk_retry VALUES (?,?,?)", (desk, delay, tick + delay))
                break
            with db:
                db.execute("UPDATE corrections SET ack=1" + CORRECTION_KEY, row[:-1])
                if retry:
                    db.execute("DELETE FROM desk_retry WHERE recipient=?", (desk,))
                    retry = None
    return attempts
