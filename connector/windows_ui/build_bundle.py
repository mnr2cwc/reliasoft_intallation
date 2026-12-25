"""Assemble a Windows x64 offline transfer ZIP from predownloaded wheels."""
import argparse
from pathlib import Path
import tomllib
from zipfile import ZIP_DEFLATED, ZipFile

HERE = Path(__file__).resolve().parent
CONNECTOR = HERE.parent


def build(wheels: Path, destination: Path) -> None:
    with (CONNECTOR / "pyproject.toml").open("rb") as metadata:
        version = tomllib.load(metadata)["project"]["version"]
    connector_wheel = f"xfmea_connector-{version}-py3-none-any.whl"
    sources = {
        "Run Unit Tests.cmd": HERE / "tests.cmd",
        "run_tests.py": HERE / "run_tests.py",
        "RSDatabase1.rsr23": CONNECTOR.parent / "RSDatabase1.rsr23",
        "Start XFMEA.cmd": HERE / "start.cmd",
        "launcher.py": HERE / "launcher.py",
        "README.txt": HERE / "README.txt",
        "RSDatabase1-Phase3.rsr23": CONNECTOR.parent / "RSDatabase1-Phase3.rsr23",
        "wheels/" + connector_wheel: CONNECTOR / "dist" / connector_wheel,
    }
    for name in ("connector_checks.py", "streamlit_app.py", "ui_style.py", "requirements-ui.txt",
                 "requirements-write.txt", "requirements-jet.txt", "requirements-standard.txt",
                 "check_access.py", "check_access32.ps1", "check_rsdb32.ps1", "example_fmea.py",
                 "verify_hierarchy.py", "verify_keys.py", "verify_structure.py", "examples/pump_import.py",
                 "windows_ui/build_bundle.py"):
        sources["app/" + name] = CONNECTOR / name
    for test in CONNECTOR.glob("test_*.py"):
        sources["app/" + test.name] = test
    for jar in (wheels.parent / "jars").glob("*.jar"):
        sources["jars/" + jar.name] = jar
    for package in ("streamlit-1.69.0", "access_parser", "jpype1", "jdk4py"):
        if not list(wheels.glob(package + "-*.whl")):
            raise ValueError(f"Missing Windows wheel for {package}")
    if not any(name.startswith("jars/") for name in sources):
        raise ValueError("Supply the Jackcess jars in a jars folder beside wheels")
    for wheel in sorted(wheels.glob("*.whl")):
        # A reused dependency folder may include the connector from an older ZIP.
        if wheel.name.lower().startswith("xfmea_connector-"):
            continue
        if not wheel.name.endswith(("-any.whl", "-win_amd64.whl")):
            raise ValueError(f"Unexpected platform in {wheel.name}")
        sources["wheels/" + wheel.name] = wheel
    with ZipFile(destination, "w") as archive:
        for name, path in sources.items():
            if name.endswith((".cmd", ".txt")):
                data = path.read_text(encoding="utf-8").replace("\n", "\r\n").encode()
                archive.writestr(name, data, ZIP_DEFLATED)
            else:
                archive.write(path, name, compress_type=0 if name.endswith(".whl") else ZIP_DEFLATED)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheels", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    build(args.wheels, args.destination)
