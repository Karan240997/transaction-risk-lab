from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from manifest_drill import read_approvals, worker
from manifest_worker import connect
from revision_drill import run


class RevisionsTest(unittest.TestCase):
    def test_recorded_replay_after_abrupt_exit(self):
        result, times = run(1)
        artifact = Path(__file__).resolve().parents[1] / "artifacts/manifest-revisions.json"
        self.assertEqual(result, json.loads(artifact.read_text()))
        self.assertEqual(len(times), 1)

    def test_legacy_state_and_late_initials_after_revision(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            path = root / "input.jsonl"
            rows = [["s", day, 1, 500, 10, 0] for day in (1, 2, 3, 4, 5, 7)]
            def append(records):
                with path.open("ab") as f:
                    for record in records:
                        f.write(json.dumps(record).encode().ljust(95) + b"\n")
            append(rows)
            worker(root, path, None)
            # Drop only the new additive tables to model the previous release's schema.
            with closing(connect(root)) as db:
                db.execute("DROP TABLE corrections")
            with closing(sqlite3.connect(root / "sink.db")) as sink:
                sink.execute("DROP TABLE correction_receipts")
            approved = ["s", 7, 2, 500, 10, 6]
            permits = root / "approvals.json"
            permits.write_text(json.dumps([approved]))
            append([approved, ["s", 6, 1, 500, 10, 0]])
            worker(root, path, None, read_approvals(permits))
            with closing(connect(root)) as db:
                self.assertEqual(db.execute("SELECT verdict FROM verdicts WHERE day=7 AND rule='evidence'").fetchone(),
                                 ("flag",))
                self.assertEqual(db.execute("SELECT recipient, original_day FROM corrections").fetchall(), [("risk-desk",7)])
            permits.write_text(json.dumps([approved, approved]))
            with self.assertRaises(ValueError):
                read_approvals(permits)
