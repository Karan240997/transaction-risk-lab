import tempfile
import unittest
from contextlib import closing

from manifest_worker import connect, poll_corrections
from outage_drill import exercise


class RecipientOutageTests(unittest.TestCase):
    def test_ordered_recovery_from_both_outages(self):
        result = exercise()
        self.assertEqual(result["monitoring-desk"]["recovered"], 336)
        self.assertEqual(result["risk-desk"]["recovered"], 44)

    def test_capped_backoff_resets_after_success(self):
        with tempfile.TemporaryDirectory() as root, closing(connect(root)) as db:
            for day in (1, 2):
                db.execute("INSERT INTO corrections VALUES ('s',?,2,'risk-desk',1,'[]',0)", (day,))
            db.commit()
            def fail(row):
                raise ConnectionError()
            for tick in (0, 1, 3, 7, 15, 23):
                self.assertEqual(poll_corrections(db, fail, tick)["risk-desk"], 1)
            self.assertEqual(poll_corrections(db, fail, 30)["risk-desk"], 0)
            def partial(row):
                if row[1] == 2:
                    raise ConnectionError()
            self.assertEqual(poll_corrections(db, partial, 31)["risk-desk"], 2)
            self.assertEqual(db.execute("SELECT delay,due FROM desk_retry").fetchone(), (1, 32))
            def permanent(row):
                raise ValueError("invalid receipt")
            with self.assertRaisesRegex(ValueError, "invalid receipt"):
                poll_corrections(db, permanent, 32)
            self.assertEqual(poll_corrections(db, lambda row: None, 32)["risk-desk"], 1)
            self.assertFalse(db.execute("SELECT 1 FROM desk_retry").fetchone())
