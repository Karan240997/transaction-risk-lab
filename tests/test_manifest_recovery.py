from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from late_close import Counts
from manifest_drill import run
from manifest_worker import connect, consume, dispatch


class ManifestRecoveryTest(unittest.TestCase):
    def test_shared_day_isolated_sources_and_contradictory_delivery(self):
        with tempfile.TemporaryDirectory() as root, closing(connect(root)) as db:
            a = Counts(100, 2, 1)
            b = Counts(100, 2, 0)
            for index, (stream, counts) in enumerate((("A", a), ("B", b), ("A", b), ("A", b), ("A", a)), 1):
                consume(db, index, (stream, 1, 1), counts)
            self.assertEqual(db.execute("SELECT count(*) FROM quarantine").fetchone(), (1,))
            self.assertEqual(db.execute("SELECT stream,verdict FROM verdicts WHERE rule='daily' ORDER BY stream").fetchall(),
                             [("A", "flag"), ("B", "clear")])
            self.assertEqual(db.execute("SELECT count(*) FROM outbox").fetchone(), (2,))
            for offset, rev in ((7, 1), (5, 1), (6, 2)):
                with self.assertRaises(ValueError):
                    consume(db, offset, ("A", 1, rev), a)
            self.assertEqual(db.execute("SELECT last_offset FROM cursor_state").fetchone(), (5,))

    def test_malformed_record_preserves_checkpoint(self):
        with tempfile.TemporaryDirectory() as root, closing(connect(root)) as db:
            for offset, key, c in ((True, ("s",1,1), Counts(1,0,0)),
                                   (1, ("s",True,1), Counts(1,0,0)),
                                   (1, ("s",1,True), Counts(1,0,0)),
                                   (1, (" ",1,1), Counts(1,0,0)),
                                   (1, ("s",1,1), Counts(150.5,4.5,1.5))):
                with self.assertRaises(ValueError):
                    consume(db, offset, key, c)
            self.assertEqual(db.execute("SELECT last_offset FROM cursor_state").fetchone(), (0,))
            self.assertEqual(db.execute("SELECT count(*) FROM outbox").fetchone(), (0,))

    def test_late_manifest_completes_neighbors_once(self):
        with tempfile.TemporaryDirectory() as root, closing(connect(root)) as db:
            for offset, day in enumerate([1,2,3,4,5,7,8,6], 1):
                consume(db, offset, ("A", day, 1), Counts(500,10,1))
            body = db.execute("SELECT body FROM outbox WHERE day=6").fetchone()[0]
            self.assertEqual(json.loads(body), [[6,"daily","flag"], [6,"evidence","warmup"],
                                               [7,"evidence","flag"], [8,"evidence","flag"]])
            with closing(sqlite3.connect(":memory:")) as sink:
                dispatch(db, sink)
                dispatch(db, sink)
                self.assertEqual(sink.execute("SELECT count(*) FROM receipts").fetchone(), (8,))

    def test_real_crash_drill_matches_frozen_artifact(self):
        result, _ = run(1)
        path = Path(__file__).resolve().parents[1] / "artifacts/manifest-recovery.json"
        self.assertEqual(result, json.loads(path.read_text()))
