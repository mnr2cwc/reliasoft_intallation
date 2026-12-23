"""Assemble a Windows x64 offline transfer ZIP from predownloaded wheels."""
import argparse
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

HERE = Path(__file__).resolve().parent
CONNECTOR = HERE.parent


def build(wheels: Path, destination: Path) -> None:
    sources = {
        "Start XFMEA.cmd": HERE / "start.cmd",
        "launcher.py": HERE / "launcher.py",
        "README.txt": HERE / "README.txt",
        "RSDatabase1-Phase3.rsr23": CONNECTOR.parent / "RSDatabase1-Phase3.rsr23",
        "wheels/xfmea_connector-0.3.0-py3-none-any.whl":
            CONNECTOR / "dist" / "xfmea_connector-0.3.0-py3-none-any.whl",
    }
    for name in ("connector_checks.py", "streamlit_app.py", "ui_style.py", "requirements-ui.txt"):
        sources["app/" + name] = CONNECTOR / name
    if not list(wheels.glob("streamlit-1.69.0-*.whl")):
        raise ValueError("Supply the Windows wheels directory")
    for wheel in sorted(wheels.glob("*.whl")):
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
