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
            for name in ("connector_checks.py", "streamlit_app.py", "ui_style.py", "requirements-ui.txt"):
                (connector / name).touch()
            wheel = "xfmea_connector-1.2.3-py3-none-any.whl"
            (connector / "dist" / wheel).write_bytes(b"fresh build")
            (root / wheel).write_bytes(b"stale build")
            (root / "xfmea_connector-1.0.0-py3-none-any.whl").touch()
            (root / "streamlit-1.69.0-py3-none-any.whl").touch()
            target = root / "app.zip"
            with patch.object(build_bundle, "CONNECTOR", connector):
                build_bundle.build(root, target)
            with ZipFile(target) as bundle:
                self.assertEqual([n for n in bundle.namelist() if n.startswith("wheels/xfmea_connector-")],
                                 ["wheels/" + wheel])
                self.assertEqual(bundle.read("wheels/" + wheel), b"fresh build")
