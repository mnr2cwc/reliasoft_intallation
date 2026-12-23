"""Verify configurable keys on a closed copy of the original Standard FMEA sample."""
import argparse
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

from xfmea_project import ProjectView, edit_project_copy, read_project


KEYS = {
    "item": ("part_number", "version"),
    "function": "requirement",
    "failure": "mechanism",
    "effect": "ut4",
    "cause": "description",
}


def import_pump(p, number="P-100", name="Coolant Pump"):
    p.configure_keys(KEYS)
    item = p.upsert("item", parent_id=None, name=name, part_number=number, version="A")
    function = p.upsert("function", item["id"], requirement="REQ-100", description="Circulate coolant")
    failure = p.upsert("failure", function["id"], mechanism="Seizure", description="No flow")
    effect = p.upsert("effect", failure["id"], ut4="E-100", description="Overheating")
    cause = p.upsert("cause", effect["id"], description="Worn bearing")
    return [item, function, failure, effect, cause]


def verify(source, output):
    options = dict(project_id=1, user_id=None if sys.platform == "win32" else 1)
    with TemporaryDirectory() as folder:
        initial = Path(folder) / "initial.rsr23"
        with edit_project_copy(source, initial, **options) as p:
            created = import_pump(p)
            if any(r["action"] != "created" for r in created):
                raise RuntimeError("Expected the original sample without a matching pump")
            p.update("effect", created[3]["id"], severity=7, comments="Engineering review")
        with edit_project_copy(initial, output, **options) as p:
            expected = [dict(id=r["id"], action="skipped") for r in created]
            if import_pump(p) != expected:
                raise RuntimeError("Repeat import was not an exact no-op")
            p.change_key("item", parent_id=None, old=dict(part_number="P-100", version="A"),
                         new=dict(part_number="P-200", version="A"))
            expected[0]["action"] = "updated"
            if import_pump(p, "P-200", "Primary Pump") != expected:
                raise RuntimeError("Unexpected changes after replacing the key")
    view = ProjectView(read_project(output, 1))
    view.configure_keys(KEYS)
    pump = view.find_by_key("item", parent_id=None, part_number="P-200", version="A")
    effect = view.get("effect", created[3]["id"])
    if (not pump or pump["id"] != created[0]["id"] or pump["name"] != "Primary Pump"
            or effect["comments"] != "Engineering review" or effect["severity"] != 7
            or view.ancestors("effect", effect["id"])[-1]["id"] != pump["id"]):
        raise RuntimeError("Reopened data differs from expected records")
    return pump["id"]


if __name__ == "__main__":
    folder = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, nargs="?", default=folder.parent / "RSDatabase1.rsr23")
    parser.add_argument("output", type=Path, nargs="?", default=folder / f"keys-{uuid4().hex[:8]}.rsr23")
    args = parser.parse_args()
    print("Verified pump ID", verify(args.source, args.output))
    print("Saved", args.output.resolve())
