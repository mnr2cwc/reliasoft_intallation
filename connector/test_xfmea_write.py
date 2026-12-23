import hashlib
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from test_xfmea_standard import SAMPLE
from xfmea_jet import classpath
from xfmea_standard import snapshot, read_failure
from xfmea_write import edit_effect_copy


class WriteTests(unittest.TestCase):
    def setUp(self):
        if not SAMPLE.is_file() or not find_spec("access_parser"):
            self.skipTest("Needs sample and standard reader")
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.output = Path(work.name) / "test.rsr23"

    def edit(self, source=SAMPLE, expected="Effect 1", description="Edited by Python", **ids):
        args = dict(project_id=1, failure_id=1, effect_id=1)
        args.update(ids)
        return edit_effect_copy(source, self.output, expected=expected,
                                description=description, **args)

    def test_reject_stale_wrong_and_overwrite(self):
        with self.assertRaisesRegex(ValueError, "expected text"):
            self.edit(expected="different")
        with self.assertRaises(LookupError):
            self.edit(effect_id=2)
        with self.assertRaises(ValueError):
            self.edit(description="x" * 51)
        self.assertFalse(self.output.exists())
        self.output.write_bytes(b"keep")
        with self.assertRaises(FileExistsError):
            self.edit()
        self.assertEqual(self.output.read_bytes(), b"keep")

    def test_two_edits(self):
        if not find_spec("jpype") or not find_spec("jdk4py"):
            self.skipTest("Needs requirements-write.txt")
        try:
            classpath()
        except FileNotFoundError:
            self.skipTest("Run python xfmea_jet.py first")
        original = hashlib.sha256(SAMPLE.read_bytes()).digest()
        first = self.edit()
        self.output = first.with_name("second.rsr23")
        second = self.edit(first, "Edited by Python", "Effect 1")
        for path, text in [(first, "Edited by Python"), (second, "Effect 1")]:
            with snapshot(path) as db:
                record = read_failure(db, 1, 1)
            effect, = record["effects"]
            self.assertEqual(effect["description"], text)
            self.assertEqual(effect["short_description"], text)
            self.assertEqual(effect["cause_ids"], [1])
        self.assertEqual(hashlib.sha256(SAMPLE.read_bytes()).digest(), original)

    def test_append_twice(self):
        from xfmea_add import add_effect_copy
        if not find_spec("jpype") or not find_spec("jdk4py"):
            self.skipTest("Needs requirements-write.txt")
        try:
            classpath()
        except FileNotFoundError:
            self.skipTest("Run python xfmea_jet.py first")
        source = SAMPLE
        for i in (2, 3):
            target = self.output.with_name(f"insert-{i}.rsr23")
            result = add_effect_copy(source, target, project_id=1, failure_id=1,
                                     description=f"New effect {i}", user_id=1)
            self.assertEqual(result, i)
            source = target
        with snapshot(source) as db:
            record = read_failure(db, 1, 1)
        self.assertEqual([e["effect_id"] for e in record["effects"]], [1, 2, 3])
        self.assertEqual([e["cause_ids"] for e in record["effects"]], [[1], [], []])
        self.assertIsNone(record["effects"][1]["initial_severity"])
        with self.assertRaisesRegex(ValueError, "already present"):
            add_effect_copy(source, self.output, project_id=1, failure_id=1,
                            description="New effect 2", user_id=1)
        self.assertFalse(self.output.exists())
