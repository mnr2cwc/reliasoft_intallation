import hashlib
from importlib.util import find_spec
from pathlib import Path
import sqlite3
import unittest

from xfmea_standard import snapshot, read_failure


SAMPLE = Path(__file__).resolve().parents[1] / "RSDatabase1.rsr23"


@unittest.skipUnless(SAMPLE.is_file() and find_spec("access_parser"),
                     "Requires RSDatabase1.rsr23 and requirements-standard.txt")
class SampleTests(unittest.TestCase):
    def test_real_failure(self):
        before = hashlib.sha256(SAMPLE.read_bytes()).digest()
        with snapshot(SAMPLE) as db:
            result = read_failure(db, 1, 1)
            self.assertEqual(result["project"]["name"], "Project 1")
            self.assertEqual(result["items"][0]["name"], "System 1")
            self.assertEqual(result["function"]["description"], "Function 1")
            self.assertEqual(result["failure"]["description"], "Failure 1")
            effect, = result["effects"]
            cause, = result["causes"]
            self.assertEqual(effect["description"], "Effect 1")
            self.assertEqual(cause["description"], "Cause 1")
            self.assertIsNone(effect["cause_id"])
            self.assertEqual(effect["cause_ids"], [cause["cause_id"]])
            self.assertEqual(cause["effect_id"], effect["effect_id"])
            self.assertEqual(effect["entries"], [])
            with self.assertRaises(LookupError):
                read_failure(db, 2, 1)
            with self.assertRaises(sqlite3.OperationalError):
                db.execute("DELETE FROM fmEffect")
        self.assertEqual(hashlib.sha256(SAMPLE.read_bytes()).digest(), before)
