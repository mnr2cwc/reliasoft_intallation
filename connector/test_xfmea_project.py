from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from example_fmea import create_example, edit_example
from test_xfmea_standard import SAMPLE
from xfmea_jet import classpath
from xfmea_project import edit_project_copy, read_project
from xfmea_standard import snapshot, read_failure
from xfmea_write import _digest


@unittest.skipUnless(SAMPLE.is_file() and find_spec("access_parser"), "Requires standard sample")
class ProjectTests(unittest.TestCase):
    def setUp(self):
        # These tests exercise Jackcess even on Windows. Keep the real platform
        # for JPype and all other libraries, including Windows JVM discovery.
        for module in ("xfmea.backends", "example_fmea", "verify_hierarchy", "verify_keys", "verify_structure"):
            self.enterContext(patch(module + ".sys", SimpleNamespace(platform="offline")))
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

    def test_nested_copy_and_discard(self):
        from verify_hierarchy import build, verify
        self.require_writer()
        with self.assertRaisesRegex(RuntimeError, "discard"):
            with edit_project_copy(SAMPLE, self.target, project_id=1, user_id=1) as project:
                build(project)
                raise RuntimeError("discard")
        self.assertFalse(self.target.exists())
        ids = verify(SAMPLE, self.target)
        with snapshot(self.target) as db:
            rows = db.execute("SELECT HID, ParentID, Lvl, Indx FROM fmHierarchy ORDER BY HID")
            vehicle, system, pump, sibling = ids[:4]
            self.assertEqual([tuple(row) for row in rows][1:], [
                (vehicle, None, 1, 2), (system, vehicle, 2, 1),
                (pump, system, 3, 1), (sibling, system, 3, 2)])

    def test_keys_round_trip_and_no_output_on_skip(self):
        from verify_keys import verify, import_pump
        self.require_writer()
        verify(SAMPLE, self.target)
        unused = self.target.with_name("unchanged.rsr23")
        with edit_project_copy(self.target, unused, project_id=1, user_id=1) as p:
            result = import_pump(p, "P-200", "Primary Pump")
            self.assertEqual([r["action"] for r in result], ["skipped"] * 5)
        self.assertFalse(unused.exists())

    def test_typed_import_and_noop(self):
        import xfmea
        from examples.pump_import import import_pump

        self.require_writer()
        with xfmea.edit_project_copy(SAMPLE, self.target, project_id=1, user_id=1) as p:
            pump = import_pump(p)
            self.assertEqual(pump.action, "created")
            self.assertEqual(import_pump(p).action, "skipped")
        with self.assertRaises(xfmea.SessionError):
            pump.functions.add(description="No longer open")
        saved = xfmea.read_project(self.target, 1)
        self.assertEqual(saved.items.get(pump.id).descendants()[-1].description, "Seized shaft")
        unchanged = self.target.with_name("unchanged.rsr23")
        with xfmea.edit_project_copy(self.target, unchanged, project_id=1, user_id=1) as p:
            self.assertEqual(import_pump(p).action, "skipped")
        self.assertFalse(unchanged.exists())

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

    def test_structure_and_incoming_jet_references(self):
        from contextlib import closing
        from verify_structure import verify
        from xfmea_jet import open_jet
        from xfmea_project import _TABLES
        from xfmea_structure import _INCOMING
        self.require_writer()
        verify(SAMPLE, self.target)
        with closing(open_jet(self.target, readonly=True)) as db:
            for kind, (name, *_) in _TABLES.items():
                for relation in db.getRelationships(db.getTable(name)):
                    if str(relation.getFromTable().getName()) == name:
                        for column in relation.getToColumns():
                            self.assertIn((str(relation.getToTable().getName()), str(column.getName())),
                                          _INCOMING[kind])

    def test_move_across_analyses_and_delete_existing_leaf(self):
        from verify_hierarchy import build
        self.require_writer()
        with edit_project_copy(SAMPLE, self.target, project_id=1, user_id=1) as p:
            _, _, pump, sibling, function, failure, effect, cause = build(p)
            p.move("function", function, parent_id=sibling)
            self.assertFalse(p.preview_delete("item", pump)["can_delete"])
            p.move("failure", failure, parent_id=1)
            p.move("effect", effect, parent_id=1)
            p.move("cause", cause, parent_id=1)
            p.delete("cause", 1)
        with snapshot(self.target) as db:
            result = read_failure(db, 1, 1)
            self.assertEqual(result["effects"][0]["cause_ids"], [cause])
