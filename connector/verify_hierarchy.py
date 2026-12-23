"""Exercise the Phase 1 hierarchy on a new copy of the closed Standard FMEA sample."""
import argparse
from pathlib import Path
import sys
from uuid import uuid4

from xfmea_project import ProjectView, edit_project_copy, open_project, read_project


def build(project):
    vehicle = project.add("item", name="Vehicle")
    system = project.add("item", vehicle, name="Cooling System")
    pump = project.add("item", system, name="Coolant Pump", part_number="P-100")
    sibling = project.add("item", system, name="Auxiliary Pump", part_number="P-200")
    function = project.add("function", pump, description="Circulate coolant")
    failure = project.add("failure", function, description="No flow")
    effect = project.add("effect", failure, description="Overheating", severity=7)
    cause = project.add("cause", effect, description="Seized shaft", occurrence=3, detection=4)
    return vehicle, system, pump, sibling, function, failure, effect, cause


def check(project, ids):
    vehicle, system, pump, sibling, function, failure, effect, cause = ids
    children = project.children("item", system)
    if [(r["id"], r["position"], r["level"]) for r in children] != [(pump, 1, 3), (sibling, 2, 3)]:
        raise RuntimeError("Unexpected sibling order or levels")
    chain = [(r["kind"], r["id"]) for r in project.ancestors("cause", cause)]
    if chain != [("effect", effect), ("failure", failure), ("function", function),
                 ("item", pump), ("item", system), ("item", vehicle)]:
        raise RuntimeError("Unexpected FMEA parent chain")
    if project.children("item", sibling) or project.get("effect", effect)["severity"] != 7:
        raise RuntimeError("Unexpected sibling analysis or effect rating")


def verify(source, output):
    if sys.platform == "win32":
        with open_project(source, 1, output=output) as project:
            before = project.records()
            check(project, build(project))
            project.rollback()
            if project.refresh() != before:
                raise RuntimeError("Rollback left changes")
            ids = build(project)
            check(project, ids)
            project.commit()
    else:
        with edit_project_copy(source, output, project_id=1, user_id=1) as project:
            ids = build(project)
            check(project, ids)
    check(ProjectView(read_project(output, 1)), ids)
    return ids


if __name__ == "__main__":
    folder = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, nargs="?", default=folder.parent / "RSDatabase1.rsr23")
    parser.add_argument("output", type=Path, nargs="?", default=folder / f"hierarchy-{uuid4().hex[:8]}.rsr23")
    args = parser.parse_args()
    print("Verified IDs", verify(args.source, args.output))
    print("Open in XFMEA 2023 to verify display:", args.output.resolve())
