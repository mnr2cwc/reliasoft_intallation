"""Run the real SQL/session logic against a disposable SQLite test double."""
from contextlib import contextmanager
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from verify_hierarchy import build, check
from xfmea import ConflictError, DependencyError, SessionError
from xfmea_project import list_projects, open_project, _DEFAULTS, _TABLES
from xfmea_structure import _INCOMING, _LINKS, _SHARED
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
        for group in (*_INCOMING.values(), *_LINKS.values(), _SHARED):
            for table, column in group:
                cols.setdefault(table, set()).add(column)
        for table, names in cols.items():
            db.execute(f"CREATE TABLE [{table}] (" + ",".join(f"[{n}]" for n in names) + ")")
        for table in _HISTORY:
            db.execute(f"CREATE TABLE [{table}] (id)")
        db.executescript("""
            INSERT INTO rsProject (ProjectID,Profile,FMEAStructureTypeID,IsDeleted)
                VALUES(1,'Standard FMEA',1,0);
            INSERT INTO rsUser VALUES (7);
            INSERT INTO fmScale (ProjectID,TypeID,Val) VALUES(1,1,7),(1,2,3),(1,3,4);
            INSERT INTO fmHierarchy (ProjectID,HID,Nm,Indx,Lvl) VALUES(1,1,'System 1',1,1),(2,2,'Other',1,1);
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

    def test_discovery_permissions_and_edit_guards(self):
        self.backend.db.executescript("""
            UPDATE rsProject SET Nm='Accessible';
            INSERT INTO rsProject (ProjectID,Nm,Profile,FMEAStructureTypeID,IsDeleted,ManualLockedUserID)
                VALUES(2,'Private','Standard FMEA',1,0,0),
                      (3,'Read only','Standard FMEA',1,0,0),
                      (4,'Locked','Standard FMEA',1,0,7),
                      (5,'Unsupported','Other',1,0,0),
                      (6,'Deleted','Standard FMEA',1,1,0);
        """)
        request = self.backend.request
        selected = []

        def permissions(op, **kw):
            if op == "projects":
                return {"projects": [dict(id=i, editable=i != 3) for i in (1, 3, 4, 5, 6)]}
            if op == "selectProject":
                selected.append(kw["id"])
                return {"ok": True}
            return request(op, **kw)

        with patch.object(self.backend, "request", permissions):
            projects = list_projects(self.source)
        self.assertEqual([(p["id"], p["name"], p["editable"]) for p in projects],
                         [(1, "Accessible", True), (3, "Read only", False),
                          (4, "Locked", False), (5, "Unsupported", False)])
        self.assertNotIn(2, selected)
        self.assertIn("locked", projects[2]["reason"])
        self.assertNotIn("begin", self.backend.calls)

    def test_hierarchy_commit_reopen_and_rollback(self):
        with self.edit() as p:
            before = p.records()
            check(p, build(p))
            p.rollback()
            self.assertEqual(p.refresh(), before)
            ids = build(p)
            check(p, ids)
            p.commit()
        with open_project(self.output, 1) as p:
            check(p, ids)
            vehicle, system, pump, sibling, *_ = ids
            self.assertIsNone(p.parent("item", vehicle))
            self.assertEqual(p.parent("item", pump)["id"], system)
            self.assertEqual(p.descendants("item", vehicle)[-1]["id"], sibling)
            self.assertEqual(p.find_one("item", name="coolant pump", exact=True)["id"], pump)
        with self.assertRaises(RuntimeError):
            p.search("item")

    def test_mixed_children_and_search(self):
        with self.edit() as p:
            a = p.add("item", 1, name="Pump", part_number="AB-10", description="Water")
            b = p.add("item", 1, name="Pump 2", part_number="AB-11")
            self.assertEqual([(r["kind"], r["id"]) for r in p.children("item", 1)],
                             [("item", a), ("item", b), ("function", 1)])
            self.assertEqual([r["kind"] for r in p.descendants("item", 1)],
                             ["item", "item", "function", "failure", "effect", "cause"])
            p.update("effect", 1, severity=7)
            p.update("cause", 1, revised_occurrence=3, detection=4)
            self.assertEqual(p.find_one(rating=3)["kind"], "cause")
            self.assertEqual(p.find_one(description="EFF", severity=7)["kind"], "effect")
            self.assertEqual(p.search("cause", detection=3), [])
            row = p.find_one(name="PUMP", part_number="-10", description="wat")
            row["name"] = "Detached"
            self.assertEqual(p.get("item", a)["name"], "Pump")
            with self.assertRaisesRegex(LookupError, "Ambiguous"):
                p.find_one("item", name="pump")
            with self.assertRaisesRegex(LookupError, "No matching"):
                p.find_one("item", name="Other")
            for filters in (dict(rating=True), dict(name=" "), dict(unknown=5), dict(kind="test")):
                with self.assertRaises(ValueError):
                    p.search(**filters)
            p.rollback()
            self.assertFalse(p.search(name="pump"))

    def test_invalid_parent_before_allocation(self):
        with self.edit() as p:
            for pk in (2, 999, 0, -1, True):
                with self.assertRaises((KeyError, ValueError)):
                    p.add("item", pk, name="Invalid")
            self.assertFalse(p.pending)
        self.assertNotIn("begin", self.backend.calls)

    def test_corrupt_hierarchy_rejected(self):
        for parent in (1, 2, 999, None):
            self.backend.db.execute("UPDATE fmHierarchy SET ParentID=?, Lvl=2 WHERE HID=1", (parent,))
            self.backend.db.commit()
            with self.assertRaises(ValueError), self.edit():
                pass

    def test_upsert_all_types_repeated_import_and_rollback(self):
        from verify_keys import import_pump
        with self.edit() as p:
            first = import_pump(p)
            self.assertEqual([r["action"] for r in first], ["created"] * 5)
            p.update("effect", first[3]["id"], severity=7, comments="Keep")
            p.commit()
            writes = self.backend.calls.count("write")
            self.assertEqual(import_pump(p), [dict(id=r["id"], action="skipped") for r in first])
            self.assertFalse(p.pending)
            self.assertEqual(self.backend.calls.count("write"), writes)
            old = dict(part_number="P-100", version="A")
            new = dict(part_number="P-200", version="A")
            result = p.change_key("item", old=old, new=new)
            self.assertEqual(result, dict(id=first[0]["id"], action="updated"))
            self.assertIsNone(p.find_by_key("item", **old))
            p.rollback()
            self.assertEqual(p.find_by_key("item", **old)["id"], first[0]["id"])
            self.assertIsNone(p.find_by_key("item", **new))
            self.assertEqual(import_pump(p, name="Renamed")[0]["action"], "updated")
            self.assertEqual(p.get("effect", first[3]["id"])["comments"], "Keep")
            self.assertEqual(p.get("effect", first[3]["id"])["severity"], 7)

    def test_composite_and_parent_scope(self):
        with self.edit() as p:
            p.configure_keys({"item": ["part_number", "version"]})
            a = p.upsert("item", 1, name="Pump", part_number="P-1", version="A")["id"]
            b = p.upsert("item", 1, name="Pump", part_number="P-1", version="B")["id"]
            root = p.upsert("item", None, name="Pump", part_number="P-1", version="A")["id"]
            self.assertEqual(len({a, b, root}), 3)
            with self.assertRaisesRegex(LookupError, "Ambiguous"):
                p.upsert("item", part_number="P-1", version="A", name="Wrong")
            with self.assertRaisesRegex(LookupError, "already belongs"):
                p.change_key("item", parent_id=1, old=dict(part_number="P-1", version="A"),
                             new=dict(part_number="P-1", version="B"))
            self.assertEqual(p.upsert("item", 1, part_number="P-1", version="A", supplier="S"),
                             dict(id=a, action="updated"))
            self.assertEqual(p.get("item", root)["name"], "Pump")
            self.assertIsNone(p.get("item", root)["supplier"])
            self.assertEqual(p.find_by_key("item", parent_id=None, key="name", name="Pump")["id"], root)
            for value in ("pump", "Pum", "Pump "):
                self.assertIsNone(p.find_by_key("item", key="name", name=value))
            self.assertEqual(p.find_by_key("item", part_number="P-1", version="B")["id"], b)

    def test_bad_keys_never_begin_writes(self):
        with self.edit() as p:
            for key in (None, [], ["name", "name"], "id", "parent_id", "missing",
                        ["part_number", "version"]):
                with self.assertRaises(ValueError):
                    p.upsert("item", name="Example", key=key)
            for value in ("", None, "  ", 0, True):
                with self.assertRaises(ValueError):
                    p.upsert("item", key="comments", comments=value, name="X")
            with self.assertRaises(ValueError):
                p.upsert("effect", key="severity", severity=True)
            with self.assertRaises(KeyError):
                p.upsert("item", 2, key="name", name="Cross-project")
            with self.assertRaises(ValueError):
                p.upsert("function", key="description", description="New")
            with self.assertRaises(ValueError):
                p.change_key("item", key="name", old={"name": "System 1"}, new={})
            with self.assertRaises(LookupError):
                p.change_key("item", key="name", old={"name": "Missing"}, new={"name": "Y"})
            self.assertFalse(p.pending)
        self.assertNotIn("begin", self.backend.calls)

    def test_duplicate_aborts_copy_and_read_only_lookup(self):
        with self.assertRaisesRegex(LookupError, "Ambiguous"), self.edit() as p:
            p.add("item", name="System 1")
            p.upsert("item", key="name", name="System 1", comments="Wrong")
        self.assertFalse(self.output.exists())
        with open_project(self.source, 1) as p:
            self.assertIn("ut5", p.key_fields("item"))
            self.assertEqual(p.find_by_key("item", key="name", name="System 1")["id"], 1)
            with self.assertRaises(PermissionError):
                p.upsert("item", key="name", name="System 1")
            with self.assertRaises(PermissionError):
                p.change_key("item", key="name", old={"name": "System 1"}, new={"name": "S"})

    def test_numeric_key_and_short_label(self):
        with self.edit() as p:
            p.update("effect", 1, severity=7)
            self.assertEqual(p.upsert("effect", key="severity", severity=7.0)["action"], "skipped")
            p.upsert("effect", key="short_description", short_description="Effect 1",
                     description="Changed long description")
            self.assertEqual(p.get("effect", 1)["short_description"], "Effect 1")
            p.commit()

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

    def test_failed_rollback_cannot_auto_commit_on_exit(self):
        with self.assertRaisesRegex(SessionError, "closed"), self.edit() as p:
            p.update("item", 1, name="Discard")
            with patch.object(self.backend, "request", side_effect=TimeoutError("lost")):
                with self.assertRaises(TimeoutError):
                    p.rollback()
        self.assertNotIn("commit", self.backend.calls)
        self.assertFalse(self.output.exists())

    def test_failed_reload_after_rollback_invalidates_cached_records(self):
        with self.assertRaisesRegex(SessionError, "closed"), self.edit() as p:
            p.update("item", 1, name="Discard")
            with patch.object(p, "_reload", side_effect=RuntimeError("reload failed")):
                with self.assertRaisesRegex(RuntimeError, "reload failed"):
                    p.rollback()
            self.assertFalse(p.pending)
            with self.assertRaisesRegex(SessionError, "closed"):
                p.get("item", 1)
        self.assertFalse(self.output.exists())

    def test_update_only_commit_checks_analysis_links_before_saving(self):
        with self.edit() as p:
            p.update("effect", 1, description="Discard")
            self.backend.db.execute("UPDATE fmHierarchyAnalysis SET IsLinked=1")
            with self.assertRaisesRegex(ValueError, "Linked"):
                p.commit()
            self.assertTrue(p.needs_rollback)
            p.rollback()
            self.assertEqual(p.get("effect", 1)["description"], "Effect 1")
        self.assertNotIn("commit", self.backend.calls)
        self.assertFalse(self.output.exists())

    def test_stale_session_cannot_overwrite_newer_value(self):
        with self.edit() as p:
            self.backend.db.execute("UPDATE fmHierarchy SET Nm='Newer' WHERE HID=1")
            self.backend.db.commit()
            with self.assertRaises(ConflictError):
                p.update("item", 1, name="Stale edit", expected={"name": "System 1"})
            self.assertTrue(p.needs_rollback)
            p.rollback()
            self.assertEqual(p.get("item", 1)["name"], "Newer")
        self.assertNotIn("write", self.backend.calls)
        self.assertFalse(self.output.exists())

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

    def test_move_nested_item_and_reorder_with_rollback(self):
        with self.edit() as p:
            vehicle, system, pump, sibling, function, failure, effect, cause = build(p)
            p.commit()
            before = p.records()
            self.assertTrue(p.move("item", system, parent_id=None, position=1))
            self.assertEqual(p.get("item", pump)["level"], 2)
            self.assertEqual(p.get("item", system)["level"], 1)
            self.assertEqual(p.get("item", 1)["position"], 2)
            self.assertTrue(p.reorder("item", sibling, position=1))
            self.assertEqual([r["id"] for r in p.children("item", system)], [sibling, pump])
            self.assertEqual(p.get("cause", cause), before["cause"][cause])
            self.assertEqual(p.refresh(), p.records())
            p.rollback()
            self.assertEqual(p.refresh(), before)
            self.assertFalse(p.reorder("item", pump, position=1))
            self.assertFalse(p.move("item", pump, parent_id=system))
            self.assertFalse(p.pending)
            with self.assertRaisesRegex(ValueError, "cycle"):
                p.move("item", vehicle, parent_id=pump)
            self.assertFalse(p.pending)

    def test_move_each_analysis_record_and_its_children(self):
        with self.edit() as p:
            destination = p.add("item", name="New")
            p.move("function", 1, parent_id=destination)
            for kind in ("function", "failure", "effect", "cause"):
                self.assertEqual(p.get(kind, 1)["analysis_id"], 2)
            p.refresh()
            other = p.add("function", 1, description="Second")
            p.move("failure", 1, parent_id=other)
            self.assertEqual(p.get("cause", 1)["analysis_id"], 1)
            failure = p.add("failure", 1, description="Second")
            p.move("effect", 1, parent_id=failure)
            self.assertEqual(p.get("cause", 1)["failure_id"], failure)
            self.assertEqual(p.get("cause", 1)["analysis_id"], 2)
            effect = p.add("effect", 1, description="Second")
            second = p.add("cause", effect, description="Second")
            p.move("cause", 1, parent_id=effect, position=1)
            self.assertEqual(p.get("cause", 1)["failure_id"], 1)
            self.assertEqual(p.get("cause", second)["position"], 2)
            p.reorder("cause", 1, position=2)
            self.assertEqual(p.get("cause", second)["position"], 1)
            p.commit()
            self.assertEqual(p.parent("cause", 1)["id"], effect)
            self.assertEqual(p.get("cause", 1)["analysis_id"], 1)
            self.assertEqual(p.get("cause", 1)["description"], "Cause 1")

    def test_invalid_moves_do_not_begin(self):
        with self.edit() as p:
            for kind, parent in (("item", 1), ("item", 2), ("function", 2),
                                 ("failure", None), ("effect", 999), ("cause", True)):
                with self.assertRaises((ValueError, KeyError)):
                    p.move(kind, 1, parent_id=parent)
            for pos in (0, -1, True, None, 1.5, 2):
                with self.assertRaises(ValueError):
                    p.reorder("cause", 1, position=pos)
            self.assertFalse(p.pending)

    def test_block_cascade_and_unsupported_links(self):
        self.backend.db.executescript("""
            INSERT INTO fmControlRelation(CauseID) VALUES(1);
            INSERT INTO fmCauseAttachment(CauseID) VALUES(1);
            INSERT INTO fmHierarchy(ProjectID,HID,Nm,Lvl,Indx) VALUES(1,3,'Target',1,2);
        """)
        with self.edit() as p:
            before = p.records()
            for kind in _TABLES:
                self.assertFalse(p.preview_delete(kind, 1)["can_delete"])
                with self.assertRaisesRegex(ValueError, "blocked"):
                    p.delete(kind, 1)
            self.assertEqual(len(p.preview_delete("item", 1)["descendants"]), 4)
            self.assertIn("fmCauseAttachment.CauseID", p.preview_delete("cause", 1)["blockers"])
            with self.assertRaisesRegex(ValueError, "fmControlRelation"):
                p.move("function", 1, parent_id=3)
            self.assertEqual(p.refresh(), before)
            self.assertFalse(p.pending)

    def test_leaf_delete_compacts_one_group_and_preserves_ids(self):
        with self.edit() as p:
            a = p.add("cause", 1, description="second")
            b = p.add("cause", 1, description="third")
            p.commit()
            p.delete("cause", a)
            self.assertEqual(p.get("cause", b)["position"], 2)
            p.refresh()
            p.rollback()
            self.assertEqual(p.get("cause", b)["position"], 3)
            for pk in (1, a, b):
                p.delete("cause", pk)
            for kind in ("effect", "failure", "function"):
                p.delete(kind, 1)
            self.assertIn("fmHierarchyAnalysis.HID", p.preview_delete("item", 1)["blockers"])
            p.commit()
            self.assertFalse(p.search("cause"))
            self.assertEqual(p.add("function", 1, description="New"), 2)

    def test_read_only_missing_and_delete_preview(self):
        with open_project(self.source, 1) as p:
            p.configure_keys({"item": "name"})
            self.assertEqual([r["id"] for r in p.missing_from_import("item", [])], [1])
            self.assertTrue(p.preview_delete("cause", 1)["can_delete"])
            with self.assertRaises(PermissionError):
                p.delete("cause", 1)
            with self.assertRaises(PermissionError):
                p.move("item", 1, parent_id=None)
            with self.assertRaises(PermissionError):
                p.reorder("item", 1, position=1)
            self.assertFalse(p.pending)

    def test_missing_keys_review_only(self):
        with self.edit() as p:
            p.configure_keys({"item": ["part_number", "version"]})
            a = p.add("item", 1, name="A", part_number="P", version="1")
            b = p.add("item", 1, name="B", part_number="P", version="2")
            p.add("item", name="C", part_number="P", version="2")
            p.add("item", 1, name="No key")
            p.commit()
            keys = [dict(part_number="P", version="1")]
            missing = p.missing_from_import("item", keys, parent_id=1)
            self.assertEqual([row["id"] for row in missing], [b])
            missing[0]["name"] = "Change detached row"
            self.assertEqual(p.get("item", b)["name"], "B")
            with self.assertRaises(LookupError):
                p.missing_from_import("item", keys)
            with self.assertRaises(LookupError):
                p.missing_from_import("item", keys * 2, parent_id=1)
            with self.assertRaises(ValueError):
                p.missing_from_import("item", [dict(part_number="P")])
            self.assertEqual(p.get("item", a)["name"], "A")
            self.assertFalse(p.pending)

    def test_recheck_delete_after_transaction_begins(self):
        original = self.backend.request

        def change(op, **kwargs):
            result = original(op, **kwargs)
            if op == "begin":
                self.backend.db.execute("INSERT INTO fmActionRelation(CauseID) VALUES(1)")
            return result

        with self.edit() as p, patch.object(self.backend, "request", change):
            self.assertTrue(p.preview_delete("cause", 1)["can_delete"])
            with self.assertRaisesRegex(ValueError, "dependencies changed"):
                p.delete("cause", 1)
            self.assertTrue(p.needs_rollback)
            p.rollback()
            self.assertEqual(p.get("cause", 1)["description"], "Cause 1")
            self.assertNotIn("write", self.backend.calls)

    def test_recheck_cached_link_before_delete(self):
        with self.edit() as p:
            self.assertTrue(p.preview_delete("cause", 1)["can_delete"])
            self.backend.db.execute("UPDATE fmCause SET MirrorGroupID=2")
            self.backend.db.commit()
            with self.assertRaises(ConflictError):
                p.delete("cause", 1)
            p.rollback()
            self.assertFalse(p.preview_delete("cause", 1)["can_delete"])
        self.assertNotIn("write", self.backend.calls)

    def test_recheck_branch_move_after_transaction_begins(self):
        original = self.backend.request

        def change(op, **kwargs):
            result = original(op, **kwargs)
            if op == "begin":
                self.backend.db.execute("INSERT INTO fmActionRelation(CauseID) VALUES(1)")
            return result

        with self.edit() as p:
            destination = p.add("item", name="Destination")
            p.commit()
            writes = self.backend.calls.count("write")
            with patch.object(self.backend, "request", change):
                with self.assertRaisesRegex(DependencyError, "fmActionRelation"):
                    p.move("function", 1, parent_id=destination)
            self.assertTrue(p.needs_rollback)
            self.assertEqual(self.backend.calls.count("write"), writes)
            p.rollback()
            self.assertEqual(p.get("function", 1)["parent_id"], 1)

    def test_interrupted_branch_move_requires_rollback(self):
        with self.edit() as p:
            destination = p.add("item", name="New")
            p.commit()
            before = p.records()
            request = self.backend.request

            def interrupt(op, **kw):
                if op == "write" and kw["sql"].startswith("UPDATE [fmEffect]"):
                    raise RuntimeError("interrupted")
                return request(op, **kw)

            with patch.object(self.backend, "request", interrupt):
                with self.assertRaisesRegex(RuntimeError, "interrupted"):
                    p.move("function", 1, parent_id=destination)
                with self.assertRaisesRegex(RuntimeError, "Roll back"):
                    p.commit()
            p.rollback()
            self.assertEqual(p.refresh(), before)
