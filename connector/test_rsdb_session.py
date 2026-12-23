"""Run the real SQL/session logic against a disposable SQLite test double."""
from contextlib import contextmanager
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from xfmea_project import open_project, _DEFAULTS, _TABLES
from xfmea_rsdb import _COLS, _HISTORY, _NULLS


class TestDatabase:
    user_id = 7

    def __init__(self):
        db = self.db = sqlite3.connect(":memory:")
        self.calls = []
        cols = {name: set(names.split()) for name, names in _COLS.items()}
        for kind, (table, *_) in _TABLES.items():
            cols[table].update(_DEFAULTS[kind], _NULLS[table],
                               "StatusFlag CreatedByID CreatedDate LastUpdatedByID LastUpdated".split())
        cols["fmHierarchyAnalysis"].update(["AnalysisType", "Indx"])
        for table, names in cols.items():
            db.execute(f"CREATE TABLE [{table}] (" + ",".join(f"[{n}]" for n in names) + ")")
        for table in _HISTORY:
            db.execute(f"CREATE TABLE [{table}] (id)")
        db.executescript("""
            INSERT INTO rsProject (ProjectID,Profile,FMEAStructureTypeID,IsDeleted)
                VALUES(1,'Standard FMEA',1,0);
            INSERT INTO rsUser VALUES (7);
            INSERT INTO fmScale (ProjectID,TypeID,Val) VALUES(1,1,7),(1,2,3),(1,3,4);
            INSERT INTO fmHierarchy (ProjectID,HID,Nm,Indx) VALUES(1,1,'System 1',1),(2,2,'Other',1);
            INSERT INTO fmAnalysis (AnalysisID,ProjectID,SourceHID,AnalysisType,Nm)
                VALUES(1,1,1,2,'System 1');
            INSERT INTO fmHierarchyAnalysis (AnalysisID,ProjectID,HID,IsLinked) VALUES(1,1,1,0);
            INSERT INTO fmFunction (AnalysisID,FunctionID,Indx,Dsc) VALUES(1,1,1,'Function 1');
            INSERT INTO fmFailure (AnalysisID,FailureID,FunctionID,Indx,Dsc) VALUES(1,1,1,1,'Failure 1');
            INSERT INTO fmEffect (AnalysisID,EffectID,FailureID,Indx,Dsc,ShortDsc)
                VALUES(1,1,1,1,'Effect 1','Effect 1');
            INSERT INTO fmCause (AnalysisID,FailureID,CauseID,EffectID,Indx,Dsc)
                VALUES(1,1,1,1,1,'Cause 1');
            INSERT INTO rsNextID (TableNm,ID) VALUES ('fmHierarchy',2),('fmAnalysis',1),
                ('fmFunction',1),('fmFailure',1),('fmEffect',1),('fmCause',1);
        """)

    def request(self, op, **kw):
        self.calls.append(op)
        if op in ("begin", "commit", "rollback"):
            self.db.execute(op)
            return {"ok": True}
        cursor = self.db.execute(kw["sql"], [p["value"] for p in kw["bindings"]])
        return {"rows": cursor.fetchall()} if op == "query" else {"written": cursor.rowcount}


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.backend = TestDatabase()
        self.addCleanup(self.backend.db.close)
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.source = Path(self.folder.name) / "in.rsr23"
        self.source.write_bytes(b"original")
        self.output = self.source.with_name("out.rsr23")
        self.opens = 0

        @contextmanager
        def connect(path, project, writable):
            self.opens += 1
            self.assertNotEqual(path, self.source)
            self.assertNotEqual(path, self.output)
            try:
                yield self.backend
            finally:
                self.backend.db.rollback()

        mock = patch("xfmea_rsdb.connect", connect)
        mock.start()
        self.addCleanup(mock.stop)

    def edit(self):
        return open_project(self.source, 1, output=self.output)

    def test_reuse_commit_rollback_and_close(self):
        text = "O'Brien – λ\nline 2 🚀"
        with self.edit() as p:
            self.assertNotIn(2, p.records()["item"])
            count = len(self.backend.calls)
            for _ in range(100):
                self.assertEqual(p.get("effect", 1)["description"], "Effect 1")
            self.assertEqual(count, len(self.backend.calls))
            p.update("effect", 1, expected={"description": "Effect 1"}, description=text, severity=7)
            self.assertEqual(p.refresh()["effect"][1]["short_description"], text)
            p.commit()
            p.update("effect", 1, description="discard")
            p.rollback()
            self.assertEqual(p.get("effect", 1)["description"], text)
            p.update("effect", 1, severity=None)
            self.assertFalse(self.output.exists())
        self.assertEqual(self.opens, 1)
        self.assertEqual(self.backend.calls.count("commit"), 2)
        self.assertEqual(self.backend.calls.count("rollback"), 1)
        self.assertEqual(self.backend.db.execute("SELECT Dsc,LastUpdatedByID,SevInit FROM fmEffect").fetchone(),
                         (text, 7, None))
        self.assertTrue(self.output.exists())
        with self.assertRaises(RuntimeError):
            p.get("effect", 1)

    def test_all_adds_and_updates(self):
        with self.edit() as p:
            item = p.add("item", name="New item")
            func = p.add("function", item, description="Power")
            failure = p.add("failure", func, description="Loss")
            effect = p.add("effect", failure, description="No light")
            cause = p.add("cause", effect, description="Open wire")
            p.update("item", item, name="Lamp", part_number="A")
            p.update("function", func, requirement="R1")
            p.update("failure", failure, mechanism="Break")
            p.update("effect", effect, severity=7)
            p.update("cause", cause, occurrence=3, detection=4)
            p.commit()
            self.assertEqual(p.get("cause", cause)["parent_id"], effect)
            self.assertEqual(p.get("function", func)["parent_id"], item)
            self.assertEqual(p.get("effect", effect)["severity"], 7)
        self.assertEqual(self.backend.calls.count("begin"), 1)
        self.assertEqual(self.backend.calls.count("commit"), 1)

    def test_read_only(self):
        with open_project(self.source, 1) as p:
            self.assertEqual(p.refresh(), p.records())
            with self.assertRaises(PermissionError):
                p.update("effect", 1, description="Denied")
        self.assertNotIn("begin", self.backend.calls)

    def test_failed_batch_is_not_published(self):
        with self.assertRaisesRegex(ValueError, "rating scale"):
            with self.edit() as p:
                p.update("item", 1, part_number="A")
                p.commit()
                p.update("effect", 1, severity=11)
        self.assertFalse(self.output.exists())
        self.assertEqual(self.source.read_bytes(), b"original")

    def test_rollback_only_and_no_overwrite(self):
        with self.edit() as p:
            p.update("item", 1, name="discard")
            p.rollback()
        self.assertFalse(self.output.exists())
        self.output.write_bytes(b"keep")
        with self.assertRaises(FileExistsError), self.edit():
            pass
        self.assertEqual(self.output.read_bytes(), b"keep")

    def test_project_guards_and_mismatch(self):
        with self.assertRaisesRegex(RuntimeError, "read-back"):
            with self.edit() as p:
                p.update("effect", 1, description="New")
                self.backend.db.execute("UPDATE fmEffect SET Dsc='Unexpected'")
        self.assertFalse(self.output.exists())
        self.backend.db.execute("UPDATE fmEffect SET IsGrouped=1")
        with self.assertRaisesRegex(ValueError, "Grouped"), self.edit():
            pass
        self.assertFalse(self.output.exists())

    def test_failed_close_never_publishes_a_commit(self):
        @contextmanager
        def failed_close(*args):
            yield self.backend
            raise RuntimeError("lost close acknowledgement")

        with patch("xfmea_rsdb.connect", failed_close), self.assertRaisesRegex(RuntimeError, "lost close"):
            with self.edit() as p:
                p.update("effect", 1, description="change")
        self.assertIn("commit", self.backend.calls)
        self.assertFalse(self.output.exists())

    def test_reject_changed_source_and_stale_counter(self):
        self.backend.db.execute("UPDATE rsNextID SET ID=1 WHERE TableNm='fmHierarchy'")
        self.backend.db.commit()
        with self.assertRaisesRegex(ValueError, "counter"), self.edit() as p:
            p.add("item", name="Collision in another project")
        self.assertFalse(self.output.exists())
        with self.assertRaisesRegex(RuntimeError, "Source changed"), self.edit() as p:
            p.update("cause", 1, description="test")
            self.source.write_bytes(b"changed externally")
        self.assertFalse(self.output.exists())
        self.assertEqual(self.source.read_bytes(), b"changed externally")
