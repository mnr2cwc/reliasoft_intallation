from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from windows_ui import build_bundle


class BundleTests(unittest.TestCase):
    def test_bundle_uses_only_the_local_connector_build(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            connector = root / "connector"
            (connector / "dist").mkdir(parents=True)
            (connector / "pyproject.toml").write_text('[project]\nversion = "1.2.3"\n')
            (root / "RSDatabase1-Phase3.rsr23").touch()
            (root / "RSDatabase1.rsr23").touch()
            (root / "jars").mkdir()
            (root / "jars/example.jar").touch()
            for name in ("start.cmd", "tests.cmd", "run_tests.py", "launcher.py", "README.txt"):
                (root / name).touch()
            (connector / "examples").mkdir()
            (connector / "windows_ui").mkdir()
            for name in ("test_example.py", "requirements-write.txt", "requirements-jet.txt",
                         "requirements-standard.txt", "check_access.py", "check_access32.ps1",
                         "check_rsdb32.ps1", "example_fmea.py", "verify_hierarchy.py", "verify_keys.py",
                         "verify_structure.py", "examples/pump_import.py", "windows_ui/build_bundle.py"):
                (connector / name).touch()
            wheels = root / "wheels"
            wheels.mkdir()
            for package in ("access_parser", "jpype1", "jdk4py"):
                (wheels / f"{package}-1-py3-none-any.whl").touch()
            for name in ("connector_checks.py", "streamlit_app.py", "ui_style.py", "requirements-ui.txt"):
                (connector / name).touch()
            wheel = "xfmea_connector-1.2.3-py3-none-any.whl"
            (connector / "dist" / wheel).write_bytes(b"fresh build")
            (wheels / wheel).write_bytes(b"stale build")
            (wheels / "xfmea_connector-1.0.0-py3-none-any.whl").touch()
            (wheels / "streamlit-1.69.0-py3-none-any.whl").touch()
            target = root / "app.zip"
            with patch.multiple(build_bundle, HERE=root, CONNECTOR=connector):
                build_bundle.build(wheels, target)
            with ZipFile(target) as bundle:
                for name in ("Run Unit Tests.cmd", "run_tests.py", "app/test_example.py",
                             "Start XFMEA.cmd", "app/connector_checks.py", "jars/example.jar"):
                    self.assertIn(name, bundle.namelist())
                self.assertEqual([n for n in bundle.namelist() if n.startswith("wheels/xfmea_connector-")],
                                 ["wheels/" + wheel])
                self.assertEqual(bundle.read("wheels/" + wheel), b"fresh build")
