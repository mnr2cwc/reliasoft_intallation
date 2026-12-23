"""Check Phase 3 on a fresh copy of the closed RSDatabase1 sample."""
import argparse
from pathlib import Path
import sys
from uuid import uuid4

from verify_hierarchy import build
from xfmea_project import ProjectView, edit_project_copy, read_project


def exercise(p):
    vehicle, system, pump, sibling, function, failure, effect, cause = build(p)
    power = p.add("item", vehicle, name="Powertrain")
    p.reorder("item", power, position=1)
    p.configure_keys({"item": "part_number"})
    target = p.find_by_key("item", part_number="P-100")
    p.move("item", target["id"], parent_id=power)
    before = p.records()
    if p.preview_delete("item", pump)["can_delete"]:
        raise RuntimeError("Failed to detect an attached analysis")
    try:
        p.delete("item", pump)
    except ValueError:
        if p.records() != before:
            raise RuntimeError("Blocked deletion changed the project")
    else:
        raise RuntimeError("Unexpected cascade")
    temporary = p.add("item", system, name="Temporary spare")
    p.delete("item", temporary)
    return vehicle, system, pump, sibling, function, failure, effect, cause, power, temporary


def check(p, ids):
    vehicle, system, pump, sibling, function, failure, effect, cause, power, temporary = ids
    for parent, expected in ((vehicle, [power, system]), (system, [sibling]), (power, [pump])):
        actual = [(r["position"], r["id"]) for r in p.children("item", parent)]
        if actual != list(enumerate(expected, 1)):
            raise RuntimeError("Unexpected item order or parent")
    chain = [(r["kind"], r["id"]) for r in p.ancestors("cause", cause)]
    if chain != [("effect", effect), ("failure", failure), ("function", function),
                 ("item", pump), ("item", power), ("item", vehicle)]:
        raise RuntimeError("Analysis did not follow the pump")
    if temporary in p.records()["item"] or p.get("effect", effect)["severity"] != 7:
        raise RuntimeError("Unexpected deleted item or changed severity")


def verify(source, output):
    windows = sys.platform == "win32"
    with edit_project_copy(source, output, project_id=1, user_id=None if windows else 1) as p:
        if windows:
            before = p.records()
            check(p, exercise(p))
            p.rollback()
            if p.refresh() != before:
                raise RuntimeError("Rollback left changes")
        ids = exercise(p)
        check(p, ids)
        if windows:
            p.commit()
    check(ProjectView(read_project(output, 1)), ids)
    return ids


if __name__ == "__main__":
    folder = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, nargs="?", default=folder.parent / "RSDatabase1.rsr23")
    parser.add_argument("output", type=Path, nargs="?", default=folder / f"structure-{uuid4().hex[:8]}.rsr23")
    args = parser.parse_args()
    print("Verified IDs", verify(args.source, args.output))
    print("Review the saved tree in XFMEA 2023", args.output.resolve())
