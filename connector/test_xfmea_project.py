from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from example_fmea import create_example, edit_example
from test_xfmea_standard import SAMPLE
from xfmea_jet import classpath
from xfmea_project import edit_project_copy, read_project
from xfmea_standard import snapshot, read_failure
from xfmea_write import _digest


@unittest.skipUnless(SAMPLE.is_file() and find_spec("access_parser"), "Requires standard sample")
class ProjectTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.target = Path(directory.name) / "output.rsr23"
        self.before = _digest(SAMPLE)
        self.addCleanup(lambda: self.assertEqual(self.before, _digest(SAMPLE)))

    def require_writer(self):
        if not find_spec("jpype") or not find_spec("jdk4py"):
            self.skipTest("Requires write dependencies")
        try:
            classpath()
        except FileNotFoundError:
            self.skipTest("Run python xfmea_jet.py first")

    def test_read_parent_links(self):
        records = read_project(SAMPLE, 1)
        self.assertEqual(records["item"][1]["name"], "System 1")
        for kind in ("function", "failure", "effect", "cause"):
            self.assertEqual(records[kind][1]["parent_id"], 1)
        self.assertIsNone(records["cause"][1]["occurrence"])
        with self.assertRaises(LookupError):
            read_project(SAMPLE, 42)

    def test_round_trip(self):
        self.require_writer()
        interim = self.target.with_name("interim.rsr23")
        ids = create_example(SAMPLE, interim)
        before = read_project(interim, 1)
        edit_example(interim, self.target, ids)
        after = read_project(self.target, 1)
        for kind, pk in ids.items():
            self.assertEqual(after[kind][1], before[kind][1])
            self.assertNotEqual(after[kind][pk], before[kind][pk])
        self.assertEqual(after["item"][ids["item"]]["part_number"], "FAN-002")
        self.assertIn("20 L/s", after["function"][ids["function"]]["requirement"])
        self.assertEqual(after["failure"][ids["failure"]]["short_description"], "Fan fails to rotate")
        self.assertEqual(after["effect"][ids["effect"]]["severity"], 7)
        cause = after["cause"][ids["cause"]]
        self.assertEqual((cause["occurrence"], cause["detection"]), (3, 4))
        with snapshot(self.target) as db:
            chain = read_failure(db, 1, ids["failure"])
        self.assertEqual(chain["source_item_id"], ids["item"])
        self.assertEqual(chain["effects"][0]["cause_ids"], [ids["cause"]])

    def test_rollback_and_validation(self):
        self.require_writer()
        with self.assertRaisesRegex(ValueError, "rating scale"):
            with edit_project_copy(SAMPLE, self.target, project_id=1, user_id=1) as p:
                with self.assertRaisesRegex(ValueError, "expected"):
                    p.update("item", 1, name="X", expected={"name": "stale"})
                with self.assertRaisesRegex(ValueError, "Unsupported"):
                    p.update("item", 1, HID=2)
                with self.assertRaisesRegex(ValueError, "length"):
                    p.update("item", 1, part_number="x"*76)
                with self.assertRaises(KeyError):
                    p.add("cause", 999, description="Bad link")
                p.update("function", 1, requirement="Discard this")
                p.update("effect", 1, severity=11)
        self.assertFalse(self.target.exists())

    def test_custom_short_label_and_revised_ratings(self):
        self.require_writer()
        with edit_project_copy(SAMPLE, self.target, project_id=1, user_id=1) as p:
            p.update("failure", 1, short_description="Short")
            p.update("failure", 1, description="Detailed failure description")
            p.update("effect", 1, revised_severity=3)
            p.update("cause", 1, revised_occurrence=2, revised_detection=1)
            self.assertEqual(p.get("failure", 1)["short_description"], "Short")
        records = read_project(self.target, 1)
        self.assertEqual(records["failure"][1]["short_description"], "Short")
        self.assertEqual(records["effect"][1]["revised_severity"], 3)
        self.assertEqual(records["cause"][1]["revised_detection"], 1)
