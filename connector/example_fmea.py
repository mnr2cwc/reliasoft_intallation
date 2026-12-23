"""Create a fictional cooling-fan FMEA, then edit it in a separate batch."""
import argparse
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from xfmea_project import edit_project_copy, read_project


def create_example(source, output):
    with edit_project_copy(source, output, project_id=1, user_id=None if sys.platform == "win32" else 1) as project:
        item = project.add("item", name="Cooling fan", part_number="FAN-001",
                           description="Fan for the electronics enclosure")
        function = project.add("function", item, description="Circulate cooling air",
                               requirement="REQ-021: Maintain enclosure airflow.")
        failure = project.add("failure", function, description="Fan stops",
                              mechanism="Bearing seizure")
        effect = project.add("effect", failure, description="Enclosure temperature rises",
                             severity=6, local_description="Airflow stops")
        cause = project.add("cause", effect, description="Lubricant loss",
                            occurrence=4, detection=5)
    return dict(item=item, function=function, failure=failure, effect=effect, cause=cause)


def edit_example(source, output, ids):
    with edit_project_copy(source, output, project_id=1, user_id=None if sys.platform == "win32" else 1) as project:
        project.update("item", ids["item"], expected={"part_number": "FAN-001"},
                       name="Enclosure cooling fan", part_number="FAN-002", version="B")
        project.update("function", ids["function"],
                       requirement="REQ-021: Deliver at least 20 L/s of airflow.")
        project.update("failure", ids["failure"], description="Fan fails to rotate",
                       mechanism="Bearing seizure from inadequate lubrication")
        project.update("effect", ids["effect"], severity=7,
                       next_description="Controller shuts down on overtemperature")
        project.update("cause", ids["cause"], occurrence=3, detection=4,
                       comments="Illustrative ratings for connector testing only.")


def run_example(source, output):
    """Create and edit a copy, then return the five records read from disk."""
    with TemporaryDirectory() as folder:
        interim = Path(folder) / "initial.rsr23"
        ids = create_example(source, interim)
        edit_example(interim, output, ids)
    records = read_project(output, 1)
    return {kind: records[kind][key] for kind, key in ids.items()}


if __name__ == "__main__":
    # Press Run in an IDE to use the original sample from the repo.
    here = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, nargs="?", default=here.parent / "RSDatabase1.rsr23")
    parser.add_argument("output", type=Path, nargs="?", default=here / f"fan-{uuid4().hex[:8]}.rsr23")
    args = parser.parse_args()
    for kind, record in run_example(args.source, args.output).items():
        print(kind, record)
    print("Saved", args.output.resolve())
