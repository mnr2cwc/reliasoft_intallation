"""Interactively read, create and edit records in a closed XFMEA 2023 file."""
import argparse
from collections import defaultdict
from pathlib import Path
import sys

from xfmea_project import _FIELDS, _SCALES, _TABLES, open_project

# Optional IDE defaults. Leave DATABASE empty to paste a file path when you run.
DATABASE = r""
PROJECT_ID = 1

KINDS = tuple(_TABLES)
LABELS = {k: "Failure mode" if k == "failure" else k.capitalize() for k in KINDS}


class Cancel(Exception):
    """Back out of the current form without submitting it."""


def _ask(prompt):
    text = input(prompt).strip()
    if text.lower() == ":back":
        raise Cancel
    return text


def _choose(prompt, choices):
    value = _ask(prompt).lower().replace(" ", "_")
    if value == "failure_mode":
        value = "failure"
    if not value:
        return None
    if value.isdecimal() and 1 <= int(value) <= len(choices):
        return choices[int(value) - 1]
    if value in choices:
        return value
    raise ValueError("Choose a listed number or name.")


def _kind():
    print("   ".join(f"{i} {LABELS[k]}" for i, k in enumerate(KINDS, 1)))
    kind = _choose("Type > ", KINDS)
    if not kind:
        raise Cancel
    return kind


def _summary(kind, row):
    label = row["name" if kind == "item" else "description"] or "(blank)"
    return f"{LABELS[kind]} #{row['id']}  {' '.join(label.split())}"


def show_tree(records):
    """Include existing nested items and avoid cycling through invalid parent links."""
    children = defaultdict(list)
    for kind in KINDS:
        parent = _TABLES[kind][2] or "item"
        for row in records[kind].values():
            parent_id = row["parent_id"]
            key = (parent, parent_id) if parent_id in records[parent] else None
            children[key].append((kind, row["id"]))
    if not children:
        print("No records yet. Start with a top-level item.")
    stack = [(node, 0) for node in reversed(children[None])]
    seen = set()
    while stack:
        node, depth = stack.pop()
        if node in seen:
            continue
        seen.add(node)
        kind, pk = node
        print("  " * depth + _summary(kind, records[kind][pk]))
        stack.extend((child, depth + 1) for child in reversed(children.get(node, ())))
    if len(seen) != sum(len(rows) for rows in records.values()):
        print("Some items have circular parent links. Inspect them by ID.")


def _select(project, kind):
    rows = project.records()[kind]
    if not rows:
        raise ValueError(f"No {LABELS[kind].lower()} records. Create one first.")
    for row in rows.values():
        print(_summary(kind, row))
    value = _ask(f"{LABELS[kind]} ID > ")
    if not value:
        raise Cancel
    if not value.isdecimal() or int(value) not in rows:
        raise ValueError("Choose an ID from the list.")
    return project.get(kind, int(value))


def _details(kind, row):
    print(_summary(kind, row))
    for field, value in row.items():
        print(f"  {field:22} {'(empty)' if value is None else value}")


def _form(kind, old=None):
    required = "name" if kind == "item" else "description"
    fields = (required, *(f for f in _FIELDS[kind] if f != required))
    changes = {}
    if old is None:
        value = _ask(f"New {LABELS[kind].lower()} {required} > ")
        if not value:
            raise Cancel
        changes[required] = value
    print("Enter a field number or name. Press Enter to finish, or type :back to cancel.")
    print("   ".join(f"{i} {field}" for i, field in enumerate(fields, 1)))
    while True:
        field = _choose("Field > ", fields)
        if not field:
            return changes
        value = _ask("New value (Enter skips, :clear clears an optional field) > ")
        if not value:
            continue
        if value == ":clear":
            if field == required:
                print(f"{required} is required.")
                continue
            value = None
        elif field.removeprefix("revised_") in _SCALES:
            try:
                value = float(value)
            except ValueError:
                print("Enter a numeric rating from the project's scale.")
                continue
        changes[field] = value


def _create(project):
    kind = _kind()
    parent = _TABLES[kind][2]
    if parent:
        print(f"Choose the parent {LABELS[parent].lower()}.")
        parent_id = _select(project, parent)["id"]
    else:
        print("New items are top-level items.")
        parent_id = None
    fields = _form(kind)
    pk = project.add(kind, parent_id, **fields)
    print("Created, pending save")
    _details(kind, project.get(kind, pk))


def _edit(project):
    kind = _kind()
    old = _select(project, kind)
    _details(kind, old)
    fields = _form(kind, old)
    if not fields:
        raise Cancel
    project.update(kind, old["id"], expected=old, **fields)
    print("Edited, pending save")
    _details(kind, project.get(kind, old["id"]))


def _menu(project, read_only):
    print("Use :back to cancel a form. IDs are specific to each record type.")
    while True:
        print("\n1 Hierarchy    2 Read details    5 Verify against database")
        if not read_only:
            print("3 Create       4 Edit            6 Discard unsaved edits    7 Save in place")
        print("0 Exit" + ("    [unsaved changes]" if project.pending else ""))
        choice = input("Action > ").strip()
        if choice == "0":
            if project.pending and input("Discard unsaved changes and exit? [y/N] ").lower() not in ("y", "yes"):
                continue
            return
        if choice == "5":
            data = project.refresh()
            print(f"Verified {sum(map(len, data.values()))} records, including any pending changes.")
        elif choice == "7" and not read_only:
            if project.pending:
                project.commit()
                print("Saved in place and verified. The connection is still open.")
            else:
                print("No unsaved changes.")
        elif choice == "6" and not read_only:
            if project.pending and input("Discard all changes since the last save? [y/N] ").lower() in ("y", "yes"):
                project.rollback()
                print("Unsaved changes discarded.")
        else:
            try:
                if choice == "1":
                    show_tree(project.records())
                elif choice == "2":
                    kind = _kind()
                    _details(kind, _select(project, kind))
                elif choice == "3" and not read_only:
                    _create(project)
                elif choice == "4" and not read_only:
                    _edit(project)
                else:
                    print("Choose an action from the menu.")
            except Cancel:
                print("Cancelled.")
            except ValueError as exc:
                # Input validation can be retried. A partially executed write
                # makes the session unusable until the transaction is discarded.
                print(f"Cannot apply that entry. {exc}")
                if project.needs_rollback:
                    print("The write was interrupted. Rolling back all unsaved edits.")
                    project.rollback()


def run(path, project_id=PROJECT_ID, *, read_only=False):
    """Launch the menu from an IDE or another Python script."""
    path = Path(path).expanduser().resolve(strict=True)
    print(f"File      {path}\nProject   {project_id}")
    print("Read-only" if read_only else "IN PLACE. Save writes to this file. Close it in XFMEA first.")
    with open_project(path, project_id, in_place=not read_only) as project:
        _menu(project, read_only)
    print("Connection closed.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", nargs="?", default=DATABASE, help="Path to a closed .rsr23 file")
    parser.add_argument("--project", type=int, default=PROJECT_ID, help="Project ID (default 1)")
    parser.add_argument("--read-only", action="store_true", help="Browse without opening the original for edits")
    args = parser.parse_args(argv)
    try:
        path = args.path or input("Paste the path to the closed .rsr23 file > ")
        path = path.strip().strip('"').strip("'")
        if not path:
            raise ValueError("A database path is required.")
        run(path, args.project, read_only=args.read_only)
    except (EOFError, KeyboardInterrupt):
        print("\nSession interrupted. Check the file if a save was in progress.")
        return 130
    except (OSError, ValueError, LookupError, RuntimeError) as exc:
        print(f"Tester stopped. {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
