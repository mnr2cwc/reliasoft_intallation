"""Interactively read, create and edit records in a closed XFMEA 2023 file."""
import argparse
from pathlib import Path
import sys

from xfmea_project import _FIELDS, _SCALES, _TABLES, _children_index, list_projects, open_project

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
    children = _children_index(records)
    if not children:
        print("No records yet. Start with a top-level item.")
    stack = [(node, 0) for node in reversed(children.get(None, ()))]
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


def _select(project, kind, *, optional=False):
    rows = project.records()[kind]
    if not rows and optional:
        return None
    if not rows:
        raise ValueError(f"No {LABELS[kind].lower()} records. Create one first.")
    for row in rows.values():
        print(_summary(kind, row))
    prompt = "Parent item ID (Enter for top level)" if optional else f"{LABELS[kind]} ID"
    value = _ask(f"{prompt} > ")
    if not value:
        if optional:
            return None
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
        item = _select(project, "item", optional=True)
        parent_id = item["id"] if item else None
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


def _search(project):
    print("   ".join(f"{i} {LABELS[k]}" for i, k in enumerate(KINDS, 1)))
    kind = _choose("Type (Enter for all) > ", KINDS)
    filters = {}
    for field in ("name", "part_number", "description", "rating"):
        value = _ask(f"{field} (Enter to skip) > ")
        if value:
            filters[field] = float(value) if field == "rating" else value
    matches = project.search(kind, **filters)
    print(f"{len(matches)} matches")
    for row in matches:
        print(_summary(row["kind"], row))


def _navigate(project):
    kind = _kind()
    pk = _select(project, kind)["id"]
    for label, query in (("Ancestors (parent first)", project.ancestors),
                         ("Children", project.children), ("Descendants", project.descendants)):
        rows = query(kind, pk)
        print(f"{label} ({len(rows)})")
        for row in rows:
            print("  " + _summary(row["kind"], row))


def _key_values(names, label):
    values = {}
    for field in names:
        value = _ask(f"{label} {field} > ")
        if not value:
            raise ValueError(f"A key value is required for {field}")
        if field.removeprefix("revised_") in _SCALES:
            value = float(value)
        values[field] = value
    return values


def _key_action(project, choice):
    kind = _kind()
    available = project.key_fields(kind)
    print("Available key fields:", ", ".join(available))
    names = tuple(part.strip().lower() for part in _ask("Key fields (comma separated) > ").split(","))
    if any(name not in available for name in names) or len(set(names)) != len(names):
        raise ValueError("Choose one or more distinct fields from the list.")
    scope = {}
    parent = _TABLES[kind][2] or "item"
    prompt = f"Parent {parent} ID (Enter for entire project"
    scope_id = _ask(prompt + (", root for top-level items" if kind == "item" else "") + ") > ")
    if scope_id:
        scope["parent_id"] = None if scope_id.lower() == "root" else int(scope_id)
    values = _key_values(names, "Current" if choice == "12" else "Key")
    row = project.find_by_key(kind, key=names, **scope, **values)
    if row:
        _details(kind, row)
    else:
        print("No matching record.")
    if choice == "10":
        return
    if choice == "12":
        if row is None:
            return
        new = _key_values(names, "New")
        result = project.change_key(kind, key=names, old=values, new=new, **scope)
    else:
        if row is None and kind != "item" and not scope:
            raise ValueError("Supply a parent ID to create this record.")
        print("Enter additional fields to create or update. Omitted fields stay unchanged.")
        required = "name" if kind == "item" else "description"
        fields = _form(kind, old=values if required in values else row)
        if values.keys() & fields.keys():
            raise ValueError("Use Change key to edit a key field.")
        result = project.upsert(kind, key=names, **scope, **values, **fields)
    print(result["action"].capitalize() + (" (pending save)" if result["action"] != "skipped" else ""))
    _details(kind, project.get(kind, result["id"]))


def _structure(project, choice, read_only):
    kind = _kind()
    row = _select(project, kind)
    pk = row["id"]
    if choice == "15":
        preview = project.preview_delete(kind, pk)
        print("Selected", _summary(kind, row))
        for child in preview["descendants"]:
            print("  ", _summary(child["kind"], child))
        if not preview["can_delete"]:
            print("Deletion blocked by", ", ".join(preview["blockers"]))
            return
        print("No known dependencies.")
        if not read_only and _ask(f"Type DELETE {pk} to remove this record > ") == f"DELETE {pk}":
            project.delete(kind, pk)
            print("Deleted, pending save")
        return
    print("Current position", row["position"], "under parent", row["parent_id"])
    if choice == "13":
        parent_kind = _TABLES[kind][2] or "item"
        print("Choose the new parent", parent_kind)
        parent = _select(project, parent_kind, optional=kind == "item")
        pos = _ask("Position from 1 (Enter for default) > ")
        changed = project.move(kind, pk, parent_id=parent["id"] if parent else None,
                               position=int(pos) if pos else None)
    else:
        changed = project.reorder(kind, pk, position=int(_ask("New position from 1 > ")))
    print("Moved, pending save" if changed else "Unchanged")


def _menu(project, read_only):
    print("Use :back to cancel a form. IDs are specific to each record type.")
    while True:
        print("\n1 Hierarchy    2 Read details    5 Verify against database")
        if not read_only:
            print("3 Create       4 Edit            6 Discard unsaved edits    7 Save in place")
        print("8 Search       9 Navigate        10 Find by key")
        if not read_only:
            print("11 Upsert by key    12 Change key    13 Move    14 Reorder")
        print("15 Preview deletion" + ("" if read_only else " and optionally delete"))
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
                elif choice == "8":
                    _search(project)
                elif choice == "9":
                    _navigate(project)
                elif choice == "10" or (choice in ("11", "12") and not read_only):
                    _key_action(project, choice)
                elif choice == "15" or (choice in ("13", "14") and not read_only):
                    _structure(project, choice, read_only)
                elif choice == "3" and not read_only:
                    _create(project)
                elif choice == "4" and not read_only:
                    _edit(project)
                else:
                    print("Choose an action from the menu.")
            except Cancel:
                print("Cancelled.")
            except (ValueError, LookupError) as exc:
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
    parser.add_argument("--list-projects", action="store_true", help="List accessible projects and exit")
    parser.add_argument("--project", type=int, default=PROJECT_ID, help="Project ID (default 1)")
    parser.add_argument("--read-only", action="store_true", help="Browse without opening the original for edits")
    args = parser.parse_args(argv)
    try:
        path = args.path or input("Paste the path to the closed .rsr23 file > ")
        path = path.strip().strip('"').strip("'")
        if not path:
            raise ValueError("A database path is required.")
        if args.list_projects:
            projects = list_projects(Path(path).expanduser())
            if not projects:
                print("No accessible projects.")
            for project in projects:
                status = "editable" if project["editable"] else "cannot edit - " + project["reason"]
                print(f"#{project['id']}  {project['name']}  [{status}]")
        else:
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
