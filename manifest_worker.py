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
CREATE TABLE IF NOT EXISTS deliveries(offset INTEGER PRIMARY KEY, result TEXT);
"""


def connect(directory):
    db = sqlite3.connect(Path(directory) / "worker.db")
    db.executescript(SCHEMA)
    return db


def terminate(actual, requested):
    if actual == requested:
        os._exit(73)


def consume(db, offset, key, counts, crash=None):
    stream, day, revision = key
    payload = counts.attempts, counts.eligible, counts.alerts
    if any(type(x) is not int for x in (offset, day, revision, *payload)):
        raise ValueError("Expected integer offset, source day, revision and counts")
    if revision != 1 or not isinstance(stream, str) or not stream.strip() or day < 1:
        raise ValueError("Expected a named stream, positive day and first final revision")
    with db:
        db.execute("BEGIN IMMEDIATE")
        if offset != db.execute("SELECT last_offset+1 FROM cursor_state").fetchone()[0]:
            raise ValueError("Noncontiguous immutable input")
        prior = db.execute("SELECT n,e,a FROM manifests WHERE stream=? AND day=? AND revision=?", key).fetchone()
        if prior is None:
            db.execute("INSERT INTO manifests VALUES (?,?,?,?,?,?)", (*key, *payload))
            history = {d: Counts(n, e, a) for d, n, e, a in db.execute(
                "SELECT day,n,e,a FROM manifests WHERE stream=? AND day BETWEEN ? AND ?", (stream, day-6, day+6))}
            released = []
            for target in sorted(d for d in history if d >= day):
                for rule in (("daily", "evidence") if target == day else ("evidence",)):
                    decision = status(rule, target, history)
                    if decision == "incomplete":
                        continue
                    wrote = db.execute("INSERT OR IGNORE INTO verdicts VALUES (?,?,?,?)",
                                       (stream, target, rule, decision)).rowcount
                    if wrote:
                        released.append([target, rule, decision])
            db.execute("INSERT INTO outbox(stream,day,revision,body) VALUES (?,?,?,?)",
                       (*key, json.dumps(released, separators=(",", ":"))))
            result = "accepted"
        elif prior == payload:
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
