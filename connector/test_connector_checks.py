from importlib.util import find_spec
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import xfmea
from connector_checks import Source, load_snapshot, run_checks
from test_xfmea_tester import FileSessionCase


class WindowsChecks(FileSessionCase):
    def setUp(self):
        super().setUp()
        platform = patch("sys.platform", "win32")
        platform.start()
        self.addCleanup(platform.stop)
        self.snapshot = load_snapshot(Source(self.path, 1))

    def test_edit_only_temporary_copies(self):
        before = self.path.read_bytes()
        updates = []
        checks = run_checks(self.snapshot, lambda results: updates.append([r.state for r in results]))
        self.assertEqual([r.state for r in checks], ["Passed"] * 6, checks)
        self.assertEqual(checks[1].title, "Transaction rollback")
        self.assertEqual(len(updates), 6)
        self.assertEqual(self.db.calls.count("rollback"), 1)
        self.assertEqual(self.db.calls.count("commit"), 1)
        self.assertEqual(self.path.read_bytes(), before)
        for name, project, writable in self.opens:
            self.assertNotEqual(name, self.path)
            self.assertFalse(name.exists())
            self.assertEqual(project, 1)

    def test_changed_source_stops_before_writing(self):
        self.path.write_bytes(self.path.read_bytes() + b"changed")
        checks = run_checks(self.snapshot)
        self.assertEqual([r.state for r in checks], ["Failed"] + ["Skipped"] * 4 + ["Failed"])
        self.assertNotIn("begin", self.db.calls)

    def test_failure_explains_blocked_checks(self):
        with patch.object(xfmea, "open_project", side_effect=PermissionError("No edit access")):
            checks = run_checks(self.snapshot)
        self.assertEqual([r.state for r in checks],
                         ["Passed", "Failed", "Skipped", "Skipped", "Skipped", "Passed"])
        self.assertIn("No edit access", checks[1].detail)


@unittest.skipUnless(find_spec("streamlit") and find_spec("access_parser"),
                     "Requires optional Streamlit and offline sample reader")
class StreamlitTests(unittest.TestCase):
    def test_select_search_and_switch(self):
        self.enterContext(patch("xfmea.backends.sys", SimpleNamespace(platform="offline")))
        from streamlit.testing.v1 import AppTest
        root = Path(__file__).resolve().parent
        app = AppTest.from_file(str(root / "streamlit_app.py"), default_timeout=30).run()
        self.assertFalse(app.exception)
        app.button(key="record_cause_2_leaf").click().run()
        self.assertEqual(app.session_state["selected"], ("cause", 2))
        app.text_input(key="query").input("P-100").run()
        self.assertEqual([b.label for b in app.button if (b.key or "").startswith("record_")],
                         ["Coolant Pump"])
        next(b for b in app.button if b.label == "Open database").click().run()
        app.text_input(key="source_path").input(str(root.parent / "RSDatabase1.rsr23")).run()
        next(b for b in app.button if b.label == "Load project").click().run()
        self.assertFalse(app.exception)
        self.assertEqual(app.session_state["snapshot"].source.path.name, "RSDatabase1.rsr23")
        self.assertEqual(app.session_state["query"], "")
        self.assertIsNone(app.session_state["report"])
