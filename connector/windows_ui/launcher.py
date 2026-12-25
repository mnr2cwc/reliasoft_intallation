"""Local Windows launcher distributed alongside the wheels, sample and app."""
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent


def find_installation():
    configured = os.environ.get("XFMEA_API_DIR")
    machine_default = Path(r"C:\Program Files (x86)\ReliaSoft\ReliaSoft 2023")
    if configured:
        folders = [Path(configured.strip('"')), machine_default]
    else:
        folders = [machine_default,
                   *[Path(os.environ[var]) / "ReliaSoft" / "ReliaSoft 2023"
                     for var in ("ProgramFiles(x86)", "ProgramFiles", "ProgramW6432")
                     if os.environ.get(var)]]
    while True:
        for folder in folders:
            if folder.is_absolute() and all((folder / dll).is_file() for dll in
                                            ("RSDB.DLL", "RSOfficeDataStructures.DLL")):
                return folder
        print("Could not locate RSDB.DLL and RSOfficeDataStructures.DLL.")
        path = input("Paste your trusted ReliaSoft 2023 installation folder or press Enter to exit\n> ")
        if not path.strip():
            raise SystemExit("No installation folder selected.")
        folders = [Path(path.strip().strip('"'))]


def main():
    if sys.platform != "win32" or sys.version_info[:2] != (3, 12) or sys.maxsize <= 2**32:
        raise SystemExit("Install 64-bit Python 3.12 on Windows to use the included wheels.")
    os.chdir(ROOT)
    if not (ROOT / "app" / "streamlit_app.py").is_file():
        raise SystemExit("Extract the complete ZIP into a local folder before starting.")
    tests = sys.argv[1:] == ["--tests"]
    if not tests:
        folder = find_installation()
        print("ReliaSoft folder", folder)
        os.environ["XFMEA_API_DIR"] = str(folder)
    python = ROOT / ".venv" / "Scripts" / "python.exe"
    if not python.is_file():
        print("Creating a private Python environment in the extracted folder...")
        subprocess.run([sys.executable, "-I", "-m", "venv", ".venv"], check=True)
    print("Checking local packages...")
    connectors = list((ROOT / "wheels").glob("xfmea_connector-*-py3-none-any.whl"))
    if len(connectors) != 1:
        raise SystemExit("Expected one connector wheel. Extract the complete ZIP into a new folder.")
    pip = [str(python), "-I", "-m", "pip", "--isolated", "--disable-pip-version-check"]
    subprocess.run([*pip, "install", "--no-index", "--no-cache-dir", "--only-binary=:all:",
                    "--find-links=wheels", "-r", "app/requirements-ui.txt",
                    *(["-r", "app/requirements-write.txt"] if tests else []),
                    str(connectors[0]), "--quiet"], check=True)
    subprocess.run([*pip, "check"], check=True)
    if tests:
        os.environ["XFMEA_JARS"] = str(ROOT / "jars")
        print("Running automated tests on temporary copies and simulated Windows sessions...", flush=True)
        return subprocess.call([str(python), "-I", "run_tests.py"])
    print("Keep this window open. Press Ctrl+C to stop the app.")
    return subprocess.call([str(python), "-I", "-m", "streamlit", "run", "app/streamlit_app.py",
                            "--server.address=127.0.0.1", "--browser.serverAddress=127.0.0.1",
                            "--server.headless=false", "--server.showEmailPrompt=false",
                            "--browser.gatherUsageStats=false", "--theme.base=light",
                            "--server.fileWatcherType=none"])


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit("Stopped.")
    except (OSError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
