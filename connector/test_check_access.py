"""Windows process orchestration tests without Windows or ReliaSoft."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import check_access


class HelperTests(unittest.TestCase):
    def simulate(self, outcomes, *, rsdb=True):
        calls = []
        folders = []

        def run(command, timeout, check):
            self.assertEqual(timeout, 90)
            self.assertFalse(check)
            folder, mode = (Path(command[-2]), command[-1]) if rsdb else (Path(command[-1]), "OLEDB")
            sample = check_access.SAMPLE if rsdb else "sample0.mdb"
            self.assertEqual((folder / sample).read_bytes(), b"demo")
            folders.append(folder)
            calls.append(mode)
            code, passed = outcomes[mode]
            if code is None:
                raise subprocess.TimeoutExpired(command, timeout)
            if passed:
                (folder / f"{mode}.passed").write_text("PASS")
            return subprocess.CompletedProcess(command, code)

        with TemporaryDirectory() as root:
            shell = Path(root, "SysWOW64", "WindowsPowerShell", "v1.0", "powershell.exe")
            shell.parent.mkdir(parents=True)
            shell.touch()
            log = StringIO()
            with patch.dict("os.environ", {"SystemRoot": root}), \
                    patch.object(subprocess, "run", side_effect=run), redirect_stdout(log):
                status = check_access.test_windows_helper(b"demo", rsdb=rsdb)
        self.assertTrue(all(not folder.exists() for folder in folders))
        return status, calls, log.getvalue()

    def test_two_independent_successes(self):
        status, calls, _ = self.simulate({"Repository": (0, True), "RSDB": (0, True)})
        self.assertEqual((status, calls), (0, ["Repository", "RSDB"]))

    def test_oledb_requires_explicit_success(self):
        for passed, expected in ((False, 2), (True, 0)):
            status, calls, _ = self.simulate({"OLEDB": (0, passed)}, rsdb=False)
            self.assertEqual((status, calls), (expected, ["OLEDB"]))

    def test_early_exit_is_incomplete(self):
        status, calls, log = self.simulate({"Repository": (0, False)})
        self.assertEqual((status, calls), (2, ["Repository"]))
        self.assertIn("INCOMPLETE Repository", log)

    def test_first_pass_does_not_mask_second_early_exit(self):
        status, _, log = self.simulate({"Repository": (0, True), "RSDB": (0, False)})
        self.assertEqual(status, 2)
        self.assertIn("INCOMPLETE RSDB", log)

    def test_timeout(self):
        status, calls, log = self.simulate({"Repository": (None, False)})
        self.assertEqual((status, calls), (2, ["Repository"]))
        self.assertIn("TIMEOUT", log)

    def test_crash_code(self):
        status, _, log = self.simulate({"Repository": (0, True), "RSDB": (0xC0000005, False)})
        self.assertEqual(status, 1)
        self.assertIn("0xC0000005", log)
