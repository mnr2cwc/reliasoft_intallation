"""Check Windows OLE DB access to the original XFMEA demo. No installs or downloads."""
import argparse
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory

SAMPLE = "RSDatabase1.rsr23"
SHA256 = "82c017208017944f9d5f322f7fee35174f0938459fc4f29284b962e9bd24b071"
ACE = ("Microsoft.ACE.OLEDB.16.0", "Microsoft.ACE.OLEDB.12.0")
JET = "Microsoft.Jet.OLEDB.4.0"


def registration(provider, bits):
    import winreg

    view = winreg.KEY_WOW64_64KEY if bits == 64 else winreg.KEY_WOW64_32KEY
    def default(key):
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, key, 0, winreg.KEY_READ | view) as k:
            return winreg.QueryValueEx(k, "")[0]
    try:
        clsid = default(provider + r"\CLSID")
        return "registered" if default(rf"CLSID\{clsid}\InprocServer32") else "incomplete"
    except FileNotFoundError:
        return "not found"
    except OSError:
        return "unknown"


@contextmanager
def disposable(obj):
    try:
        yield obj
    finally:
        obj.Dispose()


def read_effect(ole, provider, path):
    options = ole.OleDbConnectionStringBuilder()
    options.Provider = provider
    options.DataSource = str(path)
    options["Mode"] = "Read"
    options["OLE DB Services"] = -2  # Disable resource pooling for this temporary file.
    with disposable(ole.OleDbConnection(options.ConnectionString)) as connection:
        connection.Open()
        with disposable(connection.CreateCommand()) as command:
            command.CommandText = "SELECT [Dsc] FROM [fmEffect] WHERE [EffectID] = 1"
            return command.ExecuteScalar() == "Effect 1"


def test_windows_helper(data, *, rsdb=False):
    """Only pass temporary copies of the known demo to the 32-bit process."""
    root = os.environ.get("SystemRoot")
    if not root:
        print("Cannot find the Windows installation.")
        return 2
    shell = Path(root) / "SysWOW64" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    script = Path(__file__).resolve().with_name(
        "check_rsdb32.ps1" if rsdb else "check_access32.ps1")
    if not shell.is_file() or not script.is_file():
        print(f"Need 32-bit Windows PowerShell and connector/{script.name}.")
        return 2
    with TemporaryDirectory() as folder:
        if rsdb:
            (Path(folder) / SAMPLE).write_bytes(data)
        else:
            for i in range(len(ACE) + 1):
                (Path(folder) / f"sample{i}.mdb").write_bytes(data)
        print("Testing 32-bit providers on temporary copies only.", flush=True)
        # Run the vendor API and direct test in separate processes so a loaded
        # library or an existing connection can't influence the second result.
        for mode in (("Repository", "RSDB") if rsdb else ("OLEDB",)):
            command = [str(shell), "-NoProfile", "-NonInteractive", "-File", str(script), folder]
            if rsdb:
                command.append(mode)
            print(f"Starting {mode} check (90 second timeout).", flush=True)
            try:
                result = subprocess.run(command, timeout=90, check=False)
            except subprocess.TimeoutExpired:
                print(f"TIMEOUT {mode} did not finish in 90 seconds.")
                return 2
            except OSError as exc:
                print(f"Could not start {mode}.", type(exc).__name__)
                return 2
            code = result.returncode
            print(f"{mode} process exit {code} (0x{code & 0xffffffff:08X}).", flush=True)
            if code:
                return 1
            # Some .NET applications terminate their host with status zero.
            # Accept success only after the last verification and cleanup ran.
            if rsdb and not (Path(folder) / f"{mode}.passed").exists():
                print(f"INCOMPLETE {mode} exited without confirming success.")
                return 2
        return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    tests = parser.add_mutually_exclusive_group()
    tests.add_argument("--test-32", action="store_true",
                       help="Use 32-bit Windows PowerShell to read, edit and reopen temporary demo copies.")
    tests.add_argument("--test-rsdb", action="store_true",
                       help="Try the installed ReliaSoft 2023 database component on a temporary demo copy.")
    args = parser.parse_args()
    if sys.platform != "win32":
        print("Run this check on the Windows laptop.")
        return 2
    bits = struct.calcsize("P") * 8
    print(f"Python {bits}-bit")
    for width in (64, 32):
        for provider in ACE + ((JET,) if width == 32 else ()):
            print(f"{width}-bit {provider} {registration(provider, width)}")

    here = Path(__file__).resolve().parent
    sample = next((folder / SAMPLE for folder in (here, here.parent)
                   if (folder / SAMPLE).is_file()), None)
    if sample is None:
        print(f"Read test skipped. Put the original {SAMPLE} beside this script.")
        return 2
    data = sample.read_bytes()
    if hashlib.sha256(data).hexdigest() != SHA256:
        print("Read test skipped. The file does not match the original demo.")
        return 2
    if args.test_32 or args.test_rsdb:
        return test_windows_helper(data, rsdb=args.test_rsdb)
    try:
        from pythonnet import load
        load("netfx")
        import clr
        clr.AddReference("System.Data")
        from System.Data import OleDb
    except Exception as exc:
        print("Could not load pythonnet and .NET Framework:", type(exc).__name__)
        return 2

    # Try the actual runtime even if the registry check was inconclusive.
    with TemporaryDirectory() as folder:
        for index, provider in enumerate(ACE + ((JET,) if bits == 32 else ())):
            path = Path(folder) / f"sample{index}.mdb"
            path.write_bytes(data)
            try:
                if read_effect(OleDb, provider, path):
                    print(f"PASS {bits}-bit {provider} read the expected effect from a copy.")
                    return 0
                print(provider, "unexpected sample value")
            except Exception as exc:
                code = getattr(exc, "HResult", None)
                print(provider, type(exc).__name__, "" if code is None else f"0x{code & 0xffffffff:08X}")
    print(f"No successful sample read in {bits}-bit Python.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
