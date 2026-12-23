"""Exercise the public API through the same SQL sessions as the tester."""
from dataclasses import FrozenInstanceError
from unittest.mock import patch

import xfmea
import xfmea_project
from test_xfmea_tester import FileSessionCase


class ApplicationTests(FileSessionCase):
    def test_nested_example_and_legacy_readback(self):
        output = self.path.with_name("import.rsr23")
        before = self.path.read_bytes()
        with xfmea.open_project(self.path, 1, output=output) as project:
            self.assertEqual(project.user_id, 7)
            project.configure_keys({"item": ["part_number", "version"], "function": "requirement"})
            pump = project.items.upsert(name="Coolant Pump", part_number="P-100", version="A")
            self.assertIsInstance(pump, xfmea.Item)
            self.assertEqual(pump.action, "created")
            fn = pump.functions.upsert(description="Move coolant", requirement="REQ-1")
            failure = fn.failures.add(description="No flow")
            effect = failure.effects.add(description="Overheat", severity=7)
            cause = effect.causes.add(description="Seized shaft", occurrence=3, detection=4)
            self.assertEqual(cause.failure_id, failure.id)
            self.assertEqual(cause.ancestors(), [effect, failure, fn, pump])
            self.assertEqual(pump.descendants(), [fn, failure, effect, cause])
            self.assertEqual([type(row) for row in pump.descendants()],
                             [xfmea.Function, xfmea.Failure, xfmea.Effect, xfmea.Cause])
            self.assertEqual(project.find_one(rating=7), effect)
            self.assertTrue(project.pending)
            project.refresh()
            project.commit()
            self.assertFalse(project.pending)
            self.assertEqual(pump.functions.upsert(description="Move coolant",
                                                    requirement="REQ-1").action, "skipped")
            self.assertFalse(project.pending)
            self.assertFalse(output.exists())
        self.assertEqual(before, self.path.read_bytes())
        self.assertEqual(pump.name, "Coolant Pump")
        with self.assertRaises(xfmea.SessionError):
            pump.functions.add(description="Closed")
        with xfmea_project.open_project(output, 1) as legacy:
            self.assertEqual(legacy.get("item", pump.id), pump.to_dict())
            self.assertEqual(legacy.get("cause", cause.id), cause.to_dict())

    def test_matching_scope_and_collisions(self):
        with xfmea.open_project(self.path, 1, in_place=True) as project:
            project.configure_keys({"item": "part_number"})
            a = project.roots.upsert(name="A", part_number="123")
            b = a.items.upsert(name="B", part_number="123")
            self.assertIn("part_number", a.items.key_fields())
            self.assertEqual(project.roots.find_by_key(part_number="123"), a)
            self.assertEqual(a.items.find_by_key(part_number="123"), b)
            with self.assertRaises(xfmea.AmbiguousMatchError):
                project.items.find_by_key(part_number="123")
            with self.assertRaises(xfmea.RecordNotFoundError):
                project.roots.get(b.id)
            with self.assertRaises(xfmea.ValidationError):
                a.items.upsert(name="Incomplete")
            b2 = a.items.change_key(old={"part_number": "123"}, new={"part_number": "456"})
            self.assertEqual((b2.id, b2.action), (b.id, "updated"))
            self.assertIsNone(a.items.find_by_key(part_number="123"))
            self.assertEqual(project.items.missing_from_import([{"part_number": "123"}]), [b2])
            self.assertEqual(b.refresh(), b2)
            self.assertEqual(a.items.find_one(name="B"), b2)
            self.assertEqual(a.items.search(name="A"), [])
            with self.assertRaises(xfmea.ConflictError):
                b.update(expected={"part_number": "123"}, name="Stale")
            with self.assertRaises(FrozenInstanceError):
                b.name = "Other"
            self.assertFalse(project.needs_rollback)
            project.commit()
            b2.update(name="Unsaved")
        with xfmea.open_project(self.path, 1) as reopened:
            self.assertEqual(reopened.items.get(b.id).name, "B")

    def test_rollback_reuses_ids_and_expires_handles(self):
        with xfmea.open_project(self.path, 1, in_place=True) as project:
            project.configure_keys({"item": "name"})
            old = project.items.upsert(name="Old")
            children = old.functions
            project.rollback()
            new = project.items.upsert(name="New")
            self.assertEqual(old.id, new.id)
            with self.assertRaises(xfmea.SessionError):
                old.update(name="Wrong")
            with self.assertRaises(xfmea.SessionError):
                children.add(description="Wrong")
            with self.assertRaises(xfmea.SessionError):
                new.move(old)
            self.assertEqual(new.refresh().name, "New")
            self.assertEqual(new.children(), [])

    def test_move_delete_and_reorder(self):
        with xfmea.open_project(self.path, 1, in_place=True) as project:
            root = project.items.get(1)
            other = project.items.add(name="New")
            first = root.items.add(name="First")
            last = root.items.add(name="Last")
            self.assertEqual(last.reorder(1).position, 1)
            self.assertEqual([i.name for i in root.items], ["Last", "First"])
            self.assertEqual(first.move(other).parent(), other)
            self.assertEqual(first.move(None).level, 1)
            with self.assertRaises(xfmea.ValidationError):
                root.move(project.functions.get(1))
            self.assertFalse(root.preview_delete()["can_delete"])
            with self.assertRaises(xfmea.DependencyError):
                root.delete()
            self.assertTrue(first.preview_delete()["can_delete"])
            first.delete()
            with self.assertRaises(xfmea.RecordNotFoundError):
                first.refresh()
            project.commit()

    def test_readonly_and_detached(self):
        with patch("sys.platform", "win32"):
            data = xfmea.read_project(self.path, 1)
        self.assertEqual(len(self.opens), 1)
        detached = data.records()
        detached["item"][1]["name"] = "Other"
        root = data.roots.get(1)
        self.assertEqual(root.name, "System 1")
        self.assertEqual(root.functions.get(1).parent(), root)
        with self.assertRaises(PermissionError):
            root.update(name="Wrong")
        with self.assertRaises(xfmea.SessionError):
            root.preview_delete()
        with xfmea.open_project(self.path, 1) as project:
            self.assertTrue(project.causes.get(1).preview_delete()["can_delete"])
            with self.assertRaises(PermissionError):
                project.items.add(name="No")
            self.assertFalse(project.pending)
        self.assertNotIn("begin", self.db.calls)

    def test_copy_user_guard_noop_and_abort(self):
        target = self.path.with_name("other.rsr23")
        with patch("sys.platform", "win32"):
            with self.assertRaises(ValueError), xfmea.edit_project_copy(
                    self.path, target, project_id=1, user_id=99):
                self.fail("Unexpected access")
            with xfmea.edit_project_copy(self.path, target, project_id=1, user_id=7) as p:
                self.assertEqual(p.items.upsert(key="name", name="System 1").action, "skipped")
            self.assertFalse(target.exists())
            with self.assertRaisesRegex(RuntimeError, "client aborted"):
                with xfmea.edit_project_copy(self.path, target, project_id=1) as p:
                    p.items.add(name="Discard")
                    raise RuntimeError("client aborted")
            self.assertFalse(target.exists())

    def test_commit_failure_distinguishes_unconfirmed_and_committed(self):
        request = self.db.request
        for lost, error in [(True, xfmea.CommitUnknownError), (False, xfmea.CommitVerificationError)]:
            after_commit = False

            def fail(op, **kw):
                nonlocal after_commit
                if op == "commit":
                    after_commit = True
                    if lost:
                        raise TimeoutError("lost")
                elif after_commit:
                    raise RuntimeError("read-back failed")
                return request(op, **kw)

            with patch.object(self.db, "request", fail), self.assertRaises(error):
                with xfmea.open_project(self.path, 1, in_place=True) as project:
                    project.items.add(name="Attempt")
                    project.commit()
            with xfmea.open_project(self.path, 1) as project:
                self.assertEqual(len(project.items.search(name="Attempt")), int(not lost))
