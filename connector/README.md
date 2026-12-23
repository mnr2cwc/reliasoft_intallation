# XFMEA 2023 from 64-bit Python on Windows

Open one project for a batch of reads, edits and inserts. The connector starts one 32-bit Windows PowerShell process and keeps one ReliaSoft `RSConnection` open until the Python `with` block ends. It uses the installed 2023 database component and your existing login. There is no need for a second Python installation, Java, VB.NET, an Access driver in 64-bit Python or additional Python packages.

Use **closed, offline Standard FMEA test files**. This is an experimental integration with the installed database component. Keep production and shared repositories out of this workflow. The separate copy workflow needs a local drive that supports hard links, such as NTFS.

See the [XFMEA development plan](XFMEA_ROADMAP.md) for hierarchy support and planned MBSE synchronization.

## Integrate with a Python application

For new applications, see the [typed API reference](API.md) and [runnable pump import](examples/pump_import.py). From the repository root, install with `python -m pip install .\connector` using Python 3.11 or later.

```python
import xfmea

with xfmea.open_project("Test.rsr23", 1, output="pump.rsr23") as project:
    pump = project.items.upsert(key="part_number", part_number="P-100", name="Coolant Pump")
    fn = pump.functions.upsert(key="requirement", requirement="REQ-100", description="Move coolant")
    print(pump.id, pump.name, pump.action, fn.id)
```

Choose an unused output file. A successful copy session publishes only when something changed. The examples below use the original dictionary-based `xfmea_project` interface, which remains available in the same package.

## Build and inspect a hierarchy

From the folder containing `RSDatabase1.rsr23`, use the Windows tester to list projects before choosing one.

```powershell
python .\connector\xfmea_tester.py .\RSDatabase1.rsr23 --list-projects
python .\connector\verify_hierarchy.py
```

The first command uses your Windows RSDB session to show readable, active projects and whether the connector can edit them. The second uses project 1 of the supplied sample. It creates the hierarchy in a private copy, rolls it back, checks the original records, then repeats the build, commits and reopens the new file. It prints the IDs and output path. Open that copy in XFMEA 2023 and check **Vehicle → Cooling System**. Coolant Pump should precede Auxiliary Pump. Only Coolant Pump should have **Circulate coolant → No flow → Overheating → Seized shaft**. Close and reopen to confirm. Stop if XFMEA requests conversion or repair.

For your own test file, choose a project ID from the listing and a fresh output name.

```python
from pathlib import Path
from xfmea_project import list_projects, open_project

source = Path(r"C:\Work\Test.rsr23")
for info in list_projects(source):
    print(info["id"], info["name"], info["editable"], info["reason"])

with open_project(source, 1, output=source.with_name("vehicle.rsr23")) as p:
    vehicle = p.add("item", name="Vehicle")
    system = p.add("item", vehicle, name="Cooling System")
    pump = p.add("item", system, name="Coolant Pump", part_number="P-100")
    p.add("item", system, name="Auxiliary Pump")
    p.add("function", pump, description="Circulate coolant")
    print(p.parent("item", pump))
    print(p.children("item", system))
    print(p.ancestors("item", pump))
    print(p.descendants("item", vehicle))
    print(p.search("item", name="pump"))
    print(p.find_one("item", part_number="P-100", exact=True))
    p.commit()
```

- Navigation and search return detached records with `kind` and `id`. A root has no parent (`None`). Ancestors start with the immediate parent. Descendants follow depth-first order, with child items before functions. Both methods exclude the starting record.
- `search()` combines filters. Text matches case-insensitive substrings unless you pass `exact=True`. Omit the type to search across all five types. Try `p.search(description="flow")`, `p.search(rating=7)` for any initial or revised rating, or `p.search("cause", occurrence=3, detection=4)` for specific fields. `find_one()` raises `LookupError` for zero or multiple matches.
- Queries include pending edits. To use the same queries on a detached snapshot, import `ProjectView` and `read_project` from `xfmea_project` and call `ProjectView(read_project(source, 1))`. Project discovery requires Windows because the offline reader cannot check RSDB permissions.

## Match records by configurable keys

Use any editable field, or a combination of fields, as an exact key. Choose fields that are stable and unique within the intended scope. A UUID in a spare text field is optional. The connector creates no indexes, tables or columns in XFMEA.

```python
from pathlib import Path
from xfmea_project import open_project

source = Path(r"C:\Work\Test.rsr23")
with open_project(source, 1, output=source.with_name("pump-import.rsr23")) as p:
    print(p.key_fields("item"))
    p.configure_keys({"item": ["part_number", "version"], "function": "requirement"})

    pump = p.upsert("item", parent_id=None, part_number="P-100", version="A",
                    name="Coolant Pump")
    print(pump["action"], pump["id"])
    p.upsert("function", pump["id"], requirement="REQ-100", description="Move coolant")

    # Override the configured item key for a single lookup.
    print(p.find_by_key("item", key="name", parent_id=None, name="Coolant Pump"))

    # Change identity explicitly. The attached function keeps its parent.
    p.change_key("item", parent_id=None,
                 old={"part_number": "P-100", "version": "A"},
                 new={"part_number": "P-200", "version": "A"})
    p.commit()
```

Use the new key in subsequent imports. An upsert with an unfamiliar key will try to create a record. To repeat the example without duplicating the pump, omit the key change or use P-200 on the next run.

| Operation | Behavior |
| --- | --- |
| `key_fields(kind)` | Lists editable API field names. IDs, positions, links and other structural fields are excluded. |
| `configure_keys(mapping)` | Replaces the defaults for this session. They survive commit and rollback. Supply the mapping again when reopening. |
| `find_by_key(kind, key="part_number", part_number="P-100")` | Returns one detached record or `None`. Supply exactly the key fields. |
| `upsert(kind, key=["part_number", "version"], **fields)` | Returns a dictionary with `id` and `action` (`created`, `updated` or `skipped`). An unchanged import writes nothing. A copy session with no changes produces no output. |
| `change_key(kind, old=..., new=...)` | Requires both complete key mappings. Rejects a missing source, an ambiguous match or a destination already in use. |

**Scope matters.** Omit `parent_id` to match the entire project within that record type. New items then default to the top level. Pass `parent_id=None` to restrict matching to root items, or an ID to restrict it to direct children. Supply an actual parent ID to create any non-item. Changing the scope can create a new record in another branch. No record is moved.

**Matching is case-sensitive and exact**, including spaces in Python strings. All key components must be present and nonblank. Ratings compare numerically. An ambiguous key raises `LookupError`. Let errors leave the context to discard a batch, or roll back explicitly if you catch them. Keys apply to these operations only. Direct `add` and `update` calls do not enforce uniqueness.

Only supply fields the import owns. Unspecified comments, ratings and other user data remain intact. Normal update rules for automatic short labels and analysis names still apply. Pass `None` to clear an optional non-key field. Use `ut1` through `ut5` only after checking their use in your project. These names refer to storage columns, independent of XFMEA display labels.

Run `python .\connector\verify_keys.py` from the folder containing the original closed sample. It creates a new copy, imports all five record types, repeats the import, changes the part number and renames the pump. It checks that the same item ID, analysis links, engineering comment and severity survive reopening. In XFMEA 2023 check **Primary Pump** (P-200, version A) → **Circulate coolant → No flow → Overheating → Worn bearing**. The effect should have severity 7 and the comment **Engineering review**.

## Move, reorder and remove records

Start with the closed copy created by [verify_hierarchy.py](verify_hierarchy.py). Here the part number locates the pump across the project, even if its parent changes.

```python
from xfmea_project import open_project

with open_project("hierarchy.rsr23", 1, output="reorganized.rsr23") as p:
    p.configure_keys({"item": "part_number"})
    vehicle = p.find_one("item", name="Vehicle", exact=True)
    pump = p.find_by_key("item", part_number="P-100")
    power = p.add("item", vehicle["id"], name="Powertrain")
    p.move("item", pump["id"], parent_id=power)
    p.reorder("item", power, position=1)
    print(p.preview_delete("item", pump["id"]))  # Blocked by its analysis

    # This example export only contains P-100. Review the missing P-200.
    print(p.missing_from_import("item", [{"part_number": "P-100"}]))
    p.commit()
```

- Pass the ID of the new immediate parent. An item goes under an item or at the root (`parent_id=None`). A function belongs to an item, a failure to a function, an effect to a failure and a cause to an effect. All IDs must belong to the selected project. Items cannot move under themselves or their descendants.
- `move` appends when changing parents. Pass `position=1` to place a record first. `reorder` changes only the position. Positions count siblings of the same type starting at 1. Both methods return a Boolean indicating whether anything changed. A move to the same parent without a position does nothing.
- Moving an item preserves its analysis and adjusts the levels of nested items. Moving a function to an item without a Standard FMEA creates an analysis there. An empty analysis on the old item remains attached. The connector blocks moves with unsupported links.
- `missing_from_import` expects the complete list of key dictionaries for the chosen scope. It accepts the same optional `key` and `parent_id` as `find_by_key`. It skips existing records without complete keys, rejects duplicate keys, and returns detached records for review. An empty list flags every keyed record in scope. This comparison cannot determine which system owns a record.
- `preview_delete(kind, record_id)` reports the target, descendants, blocking references and `can_delete`. The flag only describes known dependencies. `delete(kind, record_id)` explicitly requests removal of one unreferenced leaf. It rechecks dependencies and closes the gap in sibling positions. An attached analysis, even when empty, blocks item deletion. Windows deletion also requires the `DeleteProjectItems` permission. A missing import key never triggers deletion.

Run `python .\connector\verify_structure.py` from the folder containing the original closed sample. The script creates a new copy and tests a blocked pump deletion and an explicit deletion of a temporary spare. On Windows it also tests rollback. Open the result in XFMEA 2023. Under **Vehicle**, verify **Powertrain → Coolant Pump** appears before **Cooling System → Auxiliary Pump**. Check that the coolant pump still has **Circulate coolant → No flow → Overheating → Seized shaft**, with severity 7. Close and reopen the copy to check persistence.

## Interactive tester with in-place editing

Close the file in XFMEA first. From the repo root, run this command with your normal 64-bit Windows Python. You can also run [xfmea_tester.py](xfmea_tester.py) in your IDE and paste the database path when prompted. No pip install is needed.

```powershell
python .\connector\xfmea_tester.py "C:\Work\Test.rsr23" --project 1
```

The tester opens the selected file directly. **Save changes that file immediately.** Use a test database you can restore, especially for the first Windows test. To browse a temporary snapshot instead, add `--read-only`. The project ID defaults to 1. You can also set `DATABASE` and `PROJECT_ID` at the top of the script.

| Key | Action |
| --- | --- |
| 1 | Show the hierarchy and record IDs. |
| 2 | Choose a type and ID to read every supported field. |
| 3 | Create a record. For items, enter a parent item ID or press Enter for a top-level item. |
| 4 | Edit a record. Enter a field number or name, then a value. Repeat for additional fields. |
| 5 | Check the displayed data against the open database, including pending changes. |
| 6 | Roll back changes since the last save and continue. |
| 7 | Commit in place, check the saved data and stay connected. |
| 8 | Search by type, name, part number, description and rating. Leave unused filters blank. |
| 9 | Inspect ancestors, direct children and descendants of a record. |
| 10 | Find by key. Enter comma-separated field names and the scope. |
| 11 | Create or update by key. Enter additional fields after the lookup. |
| 12 | Change a key on an existing record. Review the match and enter the replacement values. |
| 13 | Move a record to a new parent and optionally choose a position. |
| 14 | Reorder a record among siblings of the same type. |
| 15 | Preview deletion. In edit mode, type `DELETE` followed by a space and the ID to confirm removal of an unreferenced leaf. Save separately with 7. |
| 0 | Exit. If there are unsaved changes, confirm discard or return to the menu. |

For example, press **4**, select **4** for Effect, enter its ID, enter `description` and the new text, then press Enter at the next field prompt. Use **7** to save, then **0** to close before opening the file in XFMEA. Use `:back` to cancel a form or `:clear` to clear an optional field.

In-place Python calls use the same workflow.

```python
from xfmea_project import open_project

with open_project(r"C:\Work\Test.rsr23", project_id=1, in_place=True) as project:
    print(project.get("effect", 1))
    project.update("effect", 1, description="Loss of cooling")
    project.commit()
```

In-place mode requires an explicit commit. Leaving the block discards pending edits. Earlier saves remain in the selected file. Opening a writable RSDB session may update login metadata or create a local Backup directory independently of your edits.

## Verify the effect in XFMEA

Open **RSDatabase1-Verification.rsr23** in the repo root. Under **Project 1 → System 1 → Function 1 → Failure 1**, check for **Effect 1 - MBSE connector verification** with **Cause 1** beneath it. The Linux offline writer created this copy. It tests how XFMEA displays the saved change.

To verify the persistent Windows connector itself, close the sample in XFMEA and run this from the repo root with 64-bit Python 3.12.

```powershell
python .\connector\verify_copy.py
```

This uses the installed ReliaSoft 2023 libraries to edit a fresh copy of `RSDatabase1.rsr23`. It commits, closes, then opens a second independent session to check the saved effect and cause. It prints the absolute path to **RSDatabase1-RSDB.rsr23**. Repeated runs add a unique suffix to avoid overwriting files. Open the printed file in XFMEA and check the same hierarchy. Stop if XFMEA requests repair or conversion.

If ReliaSoft is installed outside its default Program Files location, set `$env:XFMEA_API_DIR` to the trusted installed directory containing `RSDB.DLL` and `RSOfficeDataStructures.DLL`. Windows must allow the 32-bit Windows PowerShell script to run under your normal workplace policy.

## Keep one connection open and save to a new file

Run your script from inside `connector` or add that folder to your IDE's Python source path. Alternatively, install the package once with `python -m pip install .\connector` from the repo root. Its default installation has no runtime pip dependencies. Running the included scripts from the repo skips the package build entirely.

```python
from pathlib import Path
from xfmea_project import open_project

folder = Path(r"C:\Work\XFMEA")  # Change to your repo folder.
source = folder / "RSDatabase1.rsr23"
output = folder / "mbse-test.rsr23"  # Must be a new name.

with open_project(source, project_id=1, output=output) as project:
    print(project.get("effect", 1))
    project.update("effect", 1, expected={"description": "Effect 1"},
                   description="Loss of cooling", severity=7)
    project.commit()
    print(project.get("effect", 1)["description"])

    project.update("cause", 1, occurrence=3)
    project.rollback()  # Discard only the uncommitted cause change.
    print(project.get("cause", 1)["occurrence"])

print(output)
```

- Omit both `output` and `in_place` for a read-only session. RSDB opens a temporary snapshot, keeping connection metadata off the original.
- `get(kind, id)` and `records()` return copies of cached records including pending edits. `refresh()` rereads the project on the same connection and checks it against the cache.
- `update()` and `add()` execute immediately in a transaction. `commit()` verifies the changes and saves them to the private working file. `rollback()` discards only the current transaction. Neither operation reconnects.
- With `output` set, a normal exit commits any pending changes, closes the worker and publishes the file. A read-only session or a session with no committed changes produces no output. An exception leaving the block discards the whole working copy, including earlier commits. A failed connection is never retried automatically.
- Use one caller per session. Batch related changes before committing. Reopening a project in a new `with` block starts a new connection.

## Try it in your IDE

Open [example_fmea.py](example_fmea.py) and press **Run** with no arguments. It finds the original sample relative to the script, creates a new fan FMEA, reopens and edits it, then prints the five saved records and the output path. Each run writes a fresh `fan-*.rsr23` in `connector`. The supplied samples stay unchanged.

In XFMEA 2023, open only the new file and check **Project 1 → Enclosure cooling fan → Circulate cooling air → Fan fails to rotate → Enclosure temperature rises → Lubricant loss**. Check severity 7, occurrence 3 and detection 4. Close and reopen the copy. If you see a repair or conversion prompt, stop and keep the original. The ratings are fictional.

## Call it from your own Python script or console

Change `folder` to the folder containing the sample files. The installed modules can be imported from any working directory. Run the following blocks in the same session.

### Read the original sample

```python
from pathlib import Path
from xfmea_project import read_project, edit_project_copy

folder = Path(r"C:\Work\XFMEA")
source = folder / "RSDatabase1.rsr23"
records = read_project(source, project_id=1)

for effect_id, effect in records["effect"].items():
    print(effect_id, effect["description"], effect["severity"])

print(records["item"][1]["name"])  # System 1
```

Each record type has its own dictionary keyed by integer ID. The original sample has one effect with ID 1, description `Effect 1` and severity `None`. Use `parent_id` to follow an effect back to its failure. Use the IDs from your file when adapting this example. The second sample, `RSDatabase1-Python.rsr23`, already includes the edited effect, a second effect and a fan hierarchy.

### Edit an effect and add a cause

```python
output = folder / "my-edit.rsr23"
with edit_project_copy(source, output, project_id=1) as project:
    project.update("effect", 1, expected={"description": "Effect 1"},
                   description="Loss of airflow", severity=7)
    cause_id = project.add("cause", 1, description="Power loss",
                           occurrence=3, detection=4)
    print(project.get("cause", cause_id))

saved = read_project(output, project_id=1)
print(saved["effect"][1]["description"])  # Loss of airflow
print(saved["cause"][cause_id]["parent_id"])  # 1
```

The `with` block saves a new file after checking the changes. Choose a fresh output name every time. Existing files raise `FileExistsError`. The `expected` check rejects a stale value. Let errors leave the block so the incomplete copy is discarded. To continue editing, pass the last successful output as your next source.

### Add a full chain of records

```python
with edit_project_copy(output, folder / "pump.rsr23", project_id=1) as project:
    item = project.add("item", name="Coolant pump", part_number="P-100")
    function = project.add("function", item, description="Circulate coolant",
                           requirement="REQ-100")
    failure = project.add("failure", function, description="No flow")
    effect = project.add("effect", failure, description="Overheating", severity=7)
    cause = project.add("cause", effect, description="Seized shaft",
                        occurrence=3, detection=4)
```

`add` returns the new ID. Pass that value to the next call. Omit the parent for a top-level item or pass the parent item ID to append a child. The Windows connector uses the authenticated user ID. If passed, the optional legacy `user_id` must match the connected user.

## Scope and verification

The Windows worker checks project access, read and edit permissions, and the read-only flag. The editor supports ungrouped effects before causes, unlinked analyses and the sample's Standard FMEA profile. It rejects some locks and history records. Direct writes do not implement every XFMEA permission, lock, audit, history or risk recalculation rule. Enterprise repositories are outside this connector. See the [field table and technical notes](XFMEA_NOTES.md).

The earlier 32-bit Windows test confirmed a direct read, an in-transaction edit and rollback. The persistent process, committed output and new inserts still require Windows validation. Run `python -m unittest discover -s connector -v` from the repo root for local checks. Tests that require the optional offline libraries may skip.

## Optional offline tools

On Linux, `read_project` and `edit_project_copy` use the earlier offline reader and writer. They require the optional `offline` dependencies, Java libraries and an explicit `user_id` for edit attribution. The offline writer does not authenticate a ReliaSoft session. The persistent `open_project` interface requires Windows.
