"""Run the bundled suite against the installed wheel from an isolated interpreter."""
from pathlib import Path
import sys
import unittest

from xfmea_jet import classpath


def main():
    classpath()  # Check all pinned JARs before running the offline tests.
    app = Path(__file__).resolve().parent / "app"
    suite = unittest.defaultTestLoader.discover(str(app))
    if not suite.countTestCases():
        sys.exit("No tests found. Extract the complete ZIP.")
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if result.skipped:
        print(f"Incomplete run. Skipped {len(result.skipped)} tests.", file=sys.stderr)
    return int(not result.wasSuccessful() or bool(result.skipped))


if __name__ == "__main__":
    sys.exit(main())
