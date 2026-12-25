# Python application guide

Use Python 3.11 or newer. The Windows path needs ReliaSoft 2023 and permission to run the included 32-bit PowerShell worker. Use **closed, standalone Standard FMEA test copies** with ungrouped effects before causes. Live Windows acceptance for these operations is still pending. See the [setup and verification guide](README.md) for Windows checks.

## Install and run an example

From the directory containing `connector` and the closed sample, install into your application's Python environment. The default Windows installation needs no additional runtime packages.

```powershell
python -m pip install .\connector
xfmea-tester .\RSDatabase1.rsr23 --list-projects
python .\connector\examples\pump_import.py .\RSDatabase1.rsr23 .\pump.rsr23
```

The [example](examples/pump_import.py) imports a pump, function, failure, effect and cause into project 1, reopens the saved file and prints the analysis. For a repeat import, use the previous output as the source and a **new** output path. Unchanged imports produce no file.

To distribute locally, build once from the same directory, then install the wheel on the target machine.

```powershell
python -m pip wheel --no-deps --wheel-dir .\connector\dist .\connector
python -m pip install .\connector\dist\xfmea_connector-0.3.1-py3-none-any.whl
```

On Linux, sample reads and staged copy tests require `python -m pip install "./connector[offline]"` and the verified Jackcess libraries. Run `python -m xfmea_jet` once to fetch the pinned JARs. The supplied sample uses test user 1 for offline edits. Windows uses the authenticated account.

## Use typed records

```python
from pathlib import Path
import xfmea

source = Path(r"C:\Work\Test.rsr23")
for info in xfmea.list_projects(source):
    print(info["id"], info["name"], info["editable"], info["reason"])

with xfmea.open_project(source, 1, output=source.with_name("pump.rsr23")) as project:
    project.configure_keys({"item": "part_number", "function": "requirement"})
    pump = project.roots.upsert(name="Coolant Pump", part_number="P-100")
    fn = pump.functions.upsert(requirement="REQ-100", description="Circulate coolant")
    failure = fn.failures.upsert(key="description", description="No flow")
    print(pump.id, pump.name, pump.action, failure.id)
```

Use a stable key for each record type. In this example renaming a failure changes its description key. To keep its ID during a rename, use `fn.failures.change_key(old={"description": "No flow"}, new={"description": "No coolant flow"}, key="description")`.

## Entry points and saving

Paths accept strings and `Path` objects. Project and record IDs are positive integers. Each Windows session has one caller and one connection. Keep a batch of related operations in one context.

| Call | Result and lifetime |
| --- | --- |
| `list_projects(path)` | Windows list of `ProjectInfo` dictionaries with `id`, `name`, `editable`, `reason`. |
| `read_project(path, project_id)` | Detached read-only `Project`. No open connection. |
| `open_project(path, project_id)` | Windows context yielding a read-only `Session` over a temporary snapshot. |
| `open_project(path, project_id, output=new_path)` | Windows writable `Session`. Clean exit commits pending changes and publishes the private copy if saved. An exception escaping the block discards the entire copy, including earlier commits. |
| `open_project(path, project_id, in_place=True)` | Windows writable `Session`. Each explicit `commit()` saves to the selected file. Exit discards pending changes. Earlier commits persist. |
| `edit_project_copy(source, output, project_id=…, user_id=None)` | Context yielding a writable `Project` with automatic verification and publication on success. On Linux supply an explicit sample user ID. |

Use only one of `output` or `in_place=True`. Copy mode requires an unused filename on a filesystem supporting hard links. No committed changes means no output. A writable Windows connection may separately update login metadata.

**Session only** — `user_id` identifies the connected user. `pending` indicates an open transaction. `needs_rollback` flags an interrupted write. `refresh()` compares database contents against the current project cache. `commit()` verifies the batch before and after saving. `rollback()` discards the current transaction and reloads the project. All three methods return `None`.

## Project and collection methods

`project.items`, `functions`, `failures`, `effects` and `causes` cover the whole project for their type. `project.roots` covers top-level items only. Use `item.items`, `item.functions`, `function.failures`, `failure.effects` and `effect.causes` for immediate children in sibling order. Each collection is iterable.

| Operation | Behavior |
| --- | --- |
| `project.configure_keys(mapping)` | Replaces session defaults by singular type name. A key is a field name or list or tuple of names. Defaults survive commit and rollback. |
| `project.records()` | Detached dictionaries indexed by type and ID. |
| `project.search(**filters)` or `collection.search(**filters)` | List of typed matches. Text filters are case-insensitive substrings on `name`, `part_number`, `description`. Use `exact=True` for whole values. `rating` matches any rating. Named ratings match the corresponding fields. All filters must match. |
| `project.find_one(**filters)` or `collection.find_one(**filters)` | One typed match. Missing and ambiguous results raise distinct exceptions. |
| `collection.get(record_id)` | One record in this scope or `RecordNotFoundError`. |
| `collection.key_fields()` | Tuple of supported editable field names. |
| `collection.find_by_key(key=None, **values)` | One record or `None`. Supply exactly the key fields. Multiple matches raise. |
| `collection.add(**fields)` | Append a new record. Create non-items through a parent's collection. |
| `collection.upsert(key=None, **fields)` | Match, update supplied values or create. Returns a record with `action` set to `created`, `updated` or `skipped`. |
| `collection.change_key(old=…, new=…, key=None)` | Two complete key dictionaries. Returns a record with its original ID and action. Collisions raise. |
| `collection.missing_from_import(keys, key=None)` | List of keyed records absent from a complete iterable of key dictionaries. Never deletes. |

`key=None` uses the configured default. Key strings are case-sensitive and preserve whitespace. Blank and missing key values are rejected. A project-wide item upsert can match a nested item and creates at the root on a miss. Use a parent's collection when the key is unique only under that parent. Omitted fields preserve existing values under the [automatic label rules](README.md#match-records-by-configurable-keys). Direct adds and updates do not enforce key uniqueness.

## Record fields and methods

Records are immutable snapshots. Keep the returned record after an update or move. Field values and `to_dict()` stay readable after close. Reacquire records and collections after rollback because IDs may be reused.

All records expose `kind`, `id`, `parent_id`, `position` and `action`. The action is `None` except on upsert and key-change results. All support `description`, `comments` and `ut1` through `ut5`. Non-items also expose `analysis_id` and editable `short_description`. Use `None` to clear optional values.

| Type | Additional editable fields | Additional structural fields |
| --- | --- | --- |
| `Item` | `name` (required), `part_number`, `version`, `supplier` | `level` |
| `Function` | `requirement` | |
| `Failure` | `mechanism` | |
| `Effect` | `severity`, `revised_severity`, `local_description`, `next_description` | |
| `Cause` | `occurrence`, `detection`, `revised_occurrence`, `revised_detection` | `failure_id` |

New non-items require a description. Ratings must exist on the project's scale. Automatic risk recomputation remains unverified.

| Record operation | Result |
| --- | --- |
| `to_dict()` | Plain field dictionary without the context, kind or action. |
| `refresh()` | New snapshot from the current project view. |
| `parent()`, `children()` | Immediate parent or `None`, or a list of direct children. |
| `ancestors()`, `descendants()` | Lists in parent-first or depth-first order respectively. |
| `update(expected=None, **changes)` | Updated snapshot. Optional expected values are checked against the session cache. |
| `move(parent, position=None)` | Updated snapshot. Supply a valid parent record in this session, or `None` for a root item. |
| `reorder(position)` | Updated snapshot. One-based position among siblings of the same kind. |
| `preview_delete()` | Dictionary with `target`, `descendants`, `blockers`, `can_delete`. Requires a connected session or copy editor. |
| `delete()` | Removes one unreferenced leaf after checking dependencies. Returns `None`. |

## Error handling

Catch exceptions outside the context to discard uncommitted work. If handling an input error within a Windows session, check `needs_rollback` before continuing. For example, a stale expected value raises `ConflictError` before the edit starts.

At the start of each Windows write transaction, the connector compares the cached analysis and record rows with the database. If they changed, roll back and review the refreshed project before editing again. A failed pre-commit check also requires rollback. If rollback or the subsequent reload fails, the session closes. Let the error leave the context and inspect the file before reopening it.

- `RecordNotFoundError` and `AmbiguousMatchError` distinguish missing records from duplicate matches.
- `ValidationError` covers invalid fields and relationships. Its subclasses include `ConflictError` and `DependencyError`.
- `SessionError` covers expired handles and session state. `CommitUnknownError` means the database did not confirm a commit. `CommitVerificationError` means commit succeeded but verification failed. Check the target before retrying an in-place save.
- `XfmeaError` is the common base for connector-specific exceptions. Native filesystem, permissions, database and transport errors can also propagate.

## Compatibility and implementation

Existing imports from `xfmea_project` continue to return dictionaries and IDs. Keep using that module for existing scripts. In the typed API, `project.items.get(4).name` corresponds to `project.get("item", 4)["name"]` in the original interface.

The [session factories](xfmea/session.py), [project](xfmea/project.py) and [models](xfmea/models.py) share [query](xfmea/services/view.py), [editing](xfmea/services/editor.py) and [hierarchy](xfmea/services/hierarchy.py) code with the original interface. The [store contract](xfmea/backends/base.py) connects these services to [Windows SQL](xfmea/backends/rsdb.py) or [offline Jet](xfmea/backends/offline.py). The Windows process bridge and worker remain together in [xfmea_rsdb](xfmea_rsdb). Application-specific MBSE mapping and synchronization belong in the calling application.
