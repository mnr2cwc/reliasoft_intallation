"""Save one visible effect edit in a new repo file, then reopen and check it."""
from pathlib import Path
import sys
from uuid import uuid4

from xfmea_project import edit_project_copy, read_project

DESCRIPTION = "Effect 1 - MBSE connector verification"


def save_copy(source, output):
    windows = sys.platform == "win32"
    # RSDB attributes the edit to the connected user. The offline sample uses ID 1.
    with edit_project_copy(source, output, project_id=1, user_id=None if windows else 1) as project:
        before = project.get("effect", 1)
        cause = project.get("cause", 1)
        if cause["parent_id"] != 1 or before["parent_id"] != 1:
            raise ValueError("Unexpected demo hierarchy")
        project.update("effect", 1, expected={"description": "Effect 1", "short_description": "Effect 1"},
                       description=DESCRIPTION)
        if windows:
            project.commit()
        expected = dict(before, description=DESCRIPTION, short_description=DESCRIPTION)
        if project.get("effect", 1) != expected:
            raise RuntimeError("Unexpected effect in the open project")
    # Deliberate independent reopen, after the first worker has released the file.
    saved = read_project(output, 1)
    if saved["effect"][1] != expected or saved["cause"][1] != cause:
        raise RuntimeError("Reopened file differs from the requested edit")
    return Path(output).resolve()


if __name__ == "__main__":
    root = Path(__file__).resolve().parent.parent
    suffix = "RSDB" if sys.platform == "win32" else "Verification"
    target = root / f"RSDatabase1-{suffix}.rsr23"
    if target.exists():
        target = root / f"RSDatabase1-{suffix}-{uuid4().hex[:8]}.rsr23"
    print("Saved and reopened", save_copy(root / "RSDatabase1.rsr23", target))
    print("Failure 1 ->", DESCRIPTION, "-> Cause 1")
