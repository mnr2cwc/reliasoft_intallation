"""Exercise the interactive menu on a file-backed SQLite stand-in for RSDB."""
from contextlib import contextmanager, redirect_stdout
from io import StringIO
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from test_rsdb_session import TestDatabase
from xfmea_project import open_project
from xfmea_tester import main


class TesterTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name).resolve() / "test file.rsr23"
        self.db = TestDatabase()
        with sqlite3.connect(self.path) as target:
            self.db.db.backup(target)
        target.close()
        self.db.db.close()
        self.opens = []

        @contextmanager
        def connect(path, project, writable):
            self.opens.append((path, project, writable))
            self.db.db = sqlite3.connect(path)
            try:
                yield self.db
            finally:
                self.db.db.close()

        mock = patch("xfmea_rsdb.connect", connect)
        mock.start()
        self.addCleanup(mock.stop)

    def menu(self, answers, *args, status=0):
        output = StringIO()
        with patch("builtins.input", side_effect=answers), redirect_stdout(output):
            self.assertEqual(main(list(args)), status)
        return output.getvalue()

    def test_create_hierarchy_edit_save_and_discard(self):
        answers = [f'"{self.path}"', "1", "2", "4", "1",
                   "3", "1", "Pump", "part_number", "P-20", "",
                   "3", "2", "3", "Deliver flow", "requirement", "R20", "",
                   "3", "3", "2", "Pump seized", "",
                   "3", "4", "2", "Loss of flow", "severity", "7", "",
                   "3", "5", "2", "Worn bearing", "occurrence", "3", "detection", "4", "",
                   "1", "5", "7",
                   "4", "4", "2", "description", "Coolant loss", "", "7",
                   "4", "4", "2", "description", "Discard this", "", "6", "y",
                   "4", "4", "2", "description", "Discard on exit", "", "0", "y"]
        log = self.menu(answers)
        self.assertIn("Effect #1  Effect 1", log)
        self.assertIn("        Cause #2  Worn bearing", log)
        self.assertEqual(log.count("Saved in place"), 2)
        self.assertEqual(self.opens, [(self.path, 1, True)])
        self.assertEqual(self.db.calls.count("rollback"), 2)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
        with open_project(self.path, 1, in_place=True) as project:
            self.assertEqual(project.get("item", 3)["part_number"], "P-20")
            self.assertEqual(project.get("function", 2)["requirement"], "R20")
            self.assertEqual(project.get("effect", 2)["description"], "Coolant loss")
            self.assertEqual(project.get("cause", 2)["parent_id"], 2)

    def test_cancel_invalid_input_and_clear(self):
        log = self.menu(["3", "1", ":back", "4", "4", "999",
                         "4", "4", "1", "severity", "bad", "severity", "11", "",
                         "4", "4", "1", "comments", "temp", "", "7",
                         "4", "4", "1", "comments", ":clear", "", "0", "n", "7", "0"],
                        str(self.path), "--project", "1")
        self.assertIn("Cancelled", log)
        self.assertIn("numeric rating", log)
        self.assertIn("rating scale", log)
        self.assertEqual(log.count("Saved in place"), 2)
        with open_project(self.path, 1, in_place=True) as project:
            self.assertIsNone(project.get("effect", 1)["comments"])

    def test_read_only_uses_disposable_snapshot(self):
        log = self.menu(["3", "4", "7", "1", "0"], str(self.path), "--read-only")
        self.assertIn("Effect #1", log)
        self.assertFalse(self.opens[0][2])
        self.assertNotEqual(self.path, self.opens[0][0])
        self.assertNotIn("begin", self.db.calls)

    def test_interrupted_batch_does_not_save(self):
        self.menu(["4", "4", "1", "description", "Unsaved", "", KeyboardInterrupt()],
                  str(self.path), status=130)
        with open_project(self.path, 1, in_place=True) as project:
            self.assertEqual(project.get("effect", 1)["description"], "Effect 1")

    def test_incompatible_modes(self):
        with self.assertRaises(ValueError), open_project(self.path, 1, output=self.path, in_place=True):
            pass
        self.assertFalse(self.opens)
