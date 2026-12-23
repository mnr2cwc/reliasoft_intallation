"""Import a fictional pump into a new copy of the supplied closed sample."""
from argparse import ArgumentParser
from pathlib import Path
import sys

import xfmea


def import_pump(project: xfmea.Project) -> xfmea.Item:
    project.configure_keys({"item": "part_number", "function": "requirement"})
    pump = project.roots.upsert(name="Coolant Pump", part_number="P-100")
    fn = pump.functions.upsert(requirement="REQ-100", description="Circulate coolant")
    failure = fn.failures.upsert(key="description", description="No flow")
    effect = failure.effects.upsert(key="description", description="Overheating")
    effect.causes.upsert(key="description", description="Seized shaft")
    return pump


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    # Offline edits of the supplied sample are attributed to its test user.
    user_id = None if sys.platform == "win32" else 1
    with xfmea.edit_project_copy(args.source, args.output, project_id=1, user_id=user_id) as project:
        pump = import_pump(project)
        print(pump.name, pump.id, pump.action)

    saved = args.output if args.output.exists() else args.source
    reopened = xfmea.read_project(saved, 1)
    for record in reopened.items.get(pump.id).descendants():
        print(record.kind, record.id, record.description)
    print("Verified copy" if saved == args.output else "Unchanged source", saved)


if __name__ == "__main__":
    main()
