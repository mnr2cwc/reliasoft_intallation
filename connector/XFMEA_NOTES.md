# XFMEA 2023 Python connector reference and investigation notes

Start with the [Python guide](README.md) to install the connector in your MBSE environment. This reference also includes the earlier standalone experiments. Run the relative-path examples on this page from the `connector` directory. The sample databases are one level up in the repo root.

## Read, create and edit a Standard FMEA hierarchy

For typed records see the [application API](API.md). The examples here use [xfmea_project.py](xfmea_project.py) with the Windows environment described in the Python guide. [example_fmea.py](example_fmea.py) demonstrates a complete create, close, reopen and edit cycle. It accepts a source path and a new output path. The original sample and the working test file are distinct.

```powershell
.\.venv\Scripts\python.exe example_fmea.py ../RSDatabase1.rsr23 new-example.rsr23
```

The tracked `../RSDatabase1-Python.rsr23` already contains the fictional fan example alongside System 1. The offline example used test user ID 1, project 1 and illustrative ratings. Windows uses the connected user. It has been checked by database readers. The earlier separate experiments confirmed XFMEA could display one edited and one newly created effect. The full new hierarchy still needs a Windows UI check.

```python
from xfmea_project import read_project, edit_project_copy

source = "../RSDatabase1-Python.rsr23"
records = read_project(source, project_id=1)
for item_id, item in records["item"].items():
    print(item_id, item["name"], item["part_number"])

with edit_project_copy(source, "changes.rsr23", project_id=1) as project:
    project.update("item", 2, expected={"part_number": "FAN-002"}, version="C")
    project.update("cause", 2, detection=3)
    print(project.get("cause", 2))
    function_id = project.add("function", 2, description="Report fan speed",
                              requirement="REQ-022")
    failure_id = project.add("failure", function_id, description="No speed signal")
    effect_id = project.add("effect", failure_id, description="Loss of feedback", severity=5)
    project.add("cause", effect_id, description="Open signal wire", occurrence=2, detection=3)
```

### Phase 1 verification

The supplied sample uses `fmHierarchy.HID` for item IDs, `ParentID = NULL` for roots, `Lvl = 1` at the root and one-based `Indx` for position. The editor appends at the maximum sibling index plus one and sets the child level to the parent's level plus one. The project reader rejects missing parents and inconsistent levels. A function resolves through `fmAnalysis.SourceHID` and retains its own position.

On a Linux copy, Jackcess wrote Vehicle (ID 2), Cooling System (3), Coolant Pump (4) and Auxiliary Pump (5). An independent Jet reader confirmed levels 1, 2, 3, 3 and positions 2, 1, 1, 2. The cause traced back through the effect, failure and function to item 4. The session tests use SQLite for commit and rollback. Live Windows access checks, native RSDB writes and the XFMEA tree display still require Windows validation with [the hierarchy verification script](verify_hierarchy.py).

`list_projects` checks RSDB access and read rights before selecting each project on a temporary snapshot. Edit eligibility combines file writability, RSDB edit rights and the editor's current structure, lock and history checks. This is a point-in-time estimate. Opening for editing checks permissions again.

### Phase 2 verification

All five record tables in the supplied Jet sample have MEMO columns `UT1` through `UT5`. The connector exposes these as `ut1` through `ut5` for reading, editing and matching. They follow the existing text validation limit of 4,000 UTF-16 units. The project may hide, repurpose or relabel them. Verify assignments in XFMEA before using them for identifiers.

[verify_keys.py](verify_keys.py) tested a composite item key, function requirement, failure mechanism, effect `ut4` and cause description. The offline round trip retained the ID and engineering fields across a key change. Session tests also checked zero writes on repeat, collision handling and rollback. Windows RSDB and UI checks are pending. Key configuration lives in Python and never changes project settings.

### Phase 3 verification

The sample uses one-based `Indx` within each sibling group. The connector updates `ParentID` and subtree `Lvl` for items. Functions resolve their parent through `AnalysisID`. A move between analyses updates that ID throughout the moved FMEA branch. A cause also stores `FailureID` alongside `EffectID`. Moving an effect or cause updates both links where needed.

[The structural checks](xfmea/services/hierarchy.py) cover the incoming Jet relationships on all five supported tables in the supplied sample, including cascading deletes. The offline integration test compares these relationships with the reference list. Additional checks cover analysis ownership, links, generic record IDs and selected external fields. A generic numeric ID match can conservatively block an unrelated record. The checks do not interpret embedded content, custom schema extensions, external databases or every XFMEA business rule. Populated `TLHID` and mirror links are outside the tested sample. Do not enable cascading deletion or infer deletions from partial imports.

On a Linux copy, [verify_structure.py](verify_structure.py) checked both branches after moving the pump and reopening. The offline tests also moved records between analyses and removed a leaf. SQLite tests exercise rollback, permission-independent session logic and the tester. The native RSDB permission check, transaction and XFMEA display still need Windows verification.

### Record fields

Use integer IDs returned by the actual project. The same number can refer to records of different types. The second argument of `add` is the parent ID. Supply `name` for an item. Omit the parent for a root or pass an existing item ID from this project. Other records require `description`. Adding the first function creates the item's FMEA analysis and hierarchy link. Every record supports `description` and `comments`. Non-items also support `short_description`. An automatically derived short label follows description edits up to 50 UTF-16 units. Custom labels are preserved.

| Type | Parent | Additional fields |
|---|---|---|
| item | item or none | name, part_number, version, supplier |
| function | item | requirement |
| failure | function | mechanism |
| effect | failure | severity, revised_severity, local_description, next_description |
| cause | effect | occurrence, detection, revised_occurrence, revised_detection |

Use `None` to clear an optional field. Ratings must appear in this project's fmScale rows for severity, occurrence or detection. The sample uses 1–10. There is no automatic risk recomputation. Use `expected` to reject stale updates. An exception escaping the context discards the staged output. Windows batches are read back before and after commit on the same connection. The verification example also reopens the saved output.

Scope is offline Jet 4 test copies matching the sample's Standard FMEA configuration, effects before causes, one unlinked FMEA per item. New records use sample defaults and UTC timestamps. The writer checks recorded locks, history and references, but does not implement application permissions, revision tracking, live concurrency, audit workflows or enterprise writes. Do not use it on production data. Field visibility in XFMEA depends on project settings.

## Earlier offline reader for a standard repository in 64-bit Python

The supplied `../RSDatabase1.rsr23` is a Jet 4 database. The standard reader parsed it on 64-bit Linux with Python 3.12. It needs no ReliaSoft process, .NET, ODBC driver, or Access installation. Windows execution has yet to be tested. Use a closed, authorized test copy. This reader loads the file into memory and does not enforce the XFMEA application's project permissions.

```powershell
python -m pip install -r requirements-standard.txt
python xfmea_standard.py ../RSDatabase1.rsr23 --project 1 --failure 1
```

The command prints project text. To integrate with the MBSE connector, open a snapshot once and reuse it for the failures being synchronized.

```python
from xfmea_standard import snapshot, read_failure

with snapshot("../RSDatabase1.rsr23") as db:
    record = read_failure(db, project_id=1, failure_id=1)
    for effect in record["effects"]:
        print(effect["description"], effect["cause_ids"])
```

The reader copies selected fields from nine tables to a private, in-memory SQLite database and enables query-only mode before returning it. Reopen the snapshot to pick up changes. The source file is never opened for writing.

### Verified against the sample

Project 1 contains System 1, Function 1, Failure 1, Effect 1 and Cause 1. Project, item, analysis, function, failure, effect and cause IDs all equal 1. The item links to the analysis through `fmHierarchyAnalysis`. Both function and failure use `FunctionID`. The cause links to the effect via `fmCause.EffectID`, while `fmEffect.CauseID` is null. Read the derived `cause_ids` list for explicit links in either direction. The sample has no grouped entries and no severity values. These results do not establish why the original API failed.

## Earlier offline writer for a disposable test copy

The first edit produced **Effect 1 - Python edit**. The tracked `../RSDatabase1-Python.rsr23` also contains later additions. For that first edit alone, MDB Tools exports of all 412 user tables (2,735 rows) differed only in `fmEffect.Dsc` and `fmEffect.ShortDsc` for effect 1. The short label originally matched the description, so the writer kept it synchronized. It preserves a distinct short label.

Use an isolated 64-bit Python 3.12 environment. The tested platform is Linux. The following PowerShell commands are for Windows testing. JPype loads the JVM in the Python process and Jackcess edits the Jet file. The setup script fetches three pinned jars from Maven Central and checks their hashes. The reader alone does not require Java.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-write.txt
.\.venv\Scripts\python.exe xfmea_jet.py
.\.venv\Scripts\python.exe xfmea_write.py ../RSDatabase1.rsr23 edit-test.rsr23 --project 1 --failure 1 --effect 1 --expected "Effect 1" --description "Effect 1 - Python edit"
.\.venv\Scripts\python.exe -B -m unittest -v
```

The jar directory defaults to `xfmea-jars` under the Python environment. Override it with `XFMEA_JARS` for a pre-provisioned directory. The destination directory must support hard links, for example local NTFS. Choose a new output filename for every run.

```python
from xfmea_write import edit_effect_copy

edited = edit_effect_copy(
    "../RSDatabase1.rsr23", "another-test.rsr23",
    project_id=1, failure_id=1, effect_id=1,
    expected="Effect 1", description="Effect 1 - Python edit",
)
```

Only use an offline, authorized test snapshot. The writer checks for stale text, grouped records, linked analyses, some locks, and nonempty change and history tables. It limits descriptions to 50 UTF-16 code units and verifies the copy with both Jackcess and the Python reader before publishing. The Python reader accounts for Jet forwarding flags on relocated rows.

This experiment does not implement XFMEA permissions, concurrent usage checks, revision workflows, audit entries, last-modified metadata, recalculation or enterprise writes. Do not replace a live database with its output. For Windows validation open only the edited copy in XFMEA 2023, inspect the effect under System 1 → Function 1 → Failure 1, check that Cause 1 remains attached, then close and reopen the copy. Stop if XFMEA reports any repair or conversion requirement.

## What the installed binaries show

The baseline is the Windows folder `../ReliaSoft 2023` in the full repo, API 23.0.1.1383 and RSDB 23.0.1.0. Keep the standalone API 23.0.5.1064 separate. Both API versions call the same RSDB helper names for effects. Only the older installation's RSDB was available.

- The failure-level read calls `APIHelper.GetXfmeaFailureEffectsDictionary`. The ID-level read calls `APIHelper.GetXfmeaEffectInfo`. Both RSDB constructors call the same row mapper (MethodDef 10877 in the installed RSDB). The single-effect helper catches exceptions, sets an error message and can return null. A null alone cannot establish that an effect is missing.
- `ParamQueries.Insert_fmAnalysis_Parameters_Values`, `Insert_fmFailure_Parameters_Values`, `Insert_fmEffect_Parameters_Values` and `Insert_fmEffectGrouped_Parameters_Values` suggest the relationships below. These are method and parameter names. The standard reader uses the column names observed in the sample. Other schemas and ID uniqueness across large repositories remain unverified.
- `XfmeaEffects.GetAnalysisEffectsWithGroupedData` calls `fmEffect_JOIN_fmEffectGrouped`. In `APIHelper.UpdateXfmeaEffectInDB`, the grouped branch calls `GetGroupedEffectEntriesInfo` with description and severity fields. A description change can call `SaveGroupedEffectEntries`. Updates also check the project, read-only state, revision and property visibility, and use transactions and history logging. A direct update of one description could leave inconsistent entries or history. The single-effect edit experiment only changes description fields. The project editor also supports ratings but does not reproduce these application side effects.

```text
fmAnalysis  (ProjectID, AnalysisID)
  fmFailure (AnalysisID, FailureID)
    fmEffect (AnalysisID, FailureID, EffectID, CauseID, IsGrouped)
      fmEffectGrouped (EffectID, GroupedEffectID, Indx, Dsc, severity fields)
```

## Windows RSDB experiment for the supplied demo

The public members of `ReliaSoftAPI23.Repository` in 23.0.1.1383 do not expose the live connection or a SQL command factory. The separate `RSDB.DLL` 23.0.1.0 exposes a public `RSConnection` constructor taking a filename, and `CreateCommand` returns a .NET database command. This is an experimental use of an installed component. The supplied Windows log confirmed that the API opened project 1, then a separate RSDB session read, edited, read back and rolled back Effect 1. This does not establish vendor support or persistent write behavior.

From the repo root, run the following with the usual 64-bit Windows Python and a licensed 32-bit ReliaSoft 2023 installation. This test needs no pip install or Java. For a custom installation, set `XFMEA_API_DIR` to the trusted installed folder containing `RSDB.DLL` and `RSOfficeDataStructures.DLL`.

```powershell
python .\connector\check_access.py --test-rsdb
```

The Python launcher starts two separate 32-bit Windows PowerShell processes, each with its own disposable copy of the original demo. The first calls `Repository.ConnectToAccessRepository` and selects project 1. Only after this succeeds does the second process use the public `RSConnection` configuration overload with default login and an explicit settings object. No connection is shared across processes.

Each process has 90 seconds. `INCOMPLETE` means the process exited without confirming all steps. `TIMEOUT` means the launcher stopped waiting and terminated the process. The version line by itself only confirms assembly loading.

The direct test uses the second copy. It checks access to project 1, reads effect 1, checks edit rights, changes only the description inside a transaction, reads it back, rolls back and checks the original value. It never commits. A pass demonstrates temporary SQL access only. It does not test persistence, history, locks, linked effects, recalculation or production use. A failed permission check stops the test. Avoid sharing credentials or personal paths in logs.

## Alternative Windows ODBC path (untested)

From the `connector` directory, use a 64-bit Python environment with pyodbc and a matching ODBC driver. The commands below use example paths and IDs. No ReliaSoft DLLs are loaded by this reader.

```powershell
python -m pip install pyodbc
python -c "import struct, pyodbc; print(struct.calcsize('P') * 8, pyodbc.drivers())"
python xfmea_reader.py --file "C:\Test\Example.rsr23" --columns
python xfmea_reader.py --file "C:\Test\Example.rsr23"
python xfmea_reader.py --file "C:\Test\Example.rsr23" --project 1 --failure 7
```

The file option tries the Access ODBC driver on an existing copy. The driver may reject the format, extension or access requirements. This remains untested. If the driver cannot open it, preserve the error and use an authorized database export or test data source. No password recovery, file conversion or installation change is performed.

For enterprise testing use an existing read-only SQL Server or Oracle ODBC DSN with the repository tables in the default schema. Supply the DSN name, not a ReliaSoft connection file.

```powershell
python xfmea_reader.py --dsn XFMEA_Test --columns
python xfmea_reader.py --dsn XFMEA_Test
python xfmea_reader.py --dsn XFMEA_Test --project 1 --failure 7 --show-text
```

The first command lists candidate columns without reading rows. The second checks the mapping, including optional fields the reader recognized. The last reads one failure. Omit `--show-text` to suppress description text in CLI output. Python callers receive full values.

```python
from contextlib import closing
from xfmea_reader import connect_dsn, read_effects

with closing(connect_dsn("XFMEA_Test")) as db:
    for effect in read_effects(db, project_id=1, failure_id=7):
        print(effect["effect_id"], len(effect["entries"]))
```

For an existing python-oracledb connection pass `paramstyle="named"` to `read_effects`. No live ODBC or Oracle connections have been tested. Compare IDs, text, group order, and initial and revised severities against XFMEA before relying on results. A missing failure or project mismatch raises an error. An empty list means the mapped query matched no effects. Verify against the UI before interpreting that as absence.

Run `python -B -W error -m unittest -v` for simulated checks and the sample integration test. The latter skips if the file or access-parser is missing. The separate `xfmea_effects.py` is a diagnostic that uses the installed .NET API through pythonnet for comparison.

## Append a second effect to the sample

Windows XFMEA displayed both **Effect 1 - Python edit** and **Effect 2 - Python insert** during earlier checks. The command below starts from the original sample. In `new-test.rsr23`, look under Failure 1 for **Effect 2 - Python insert** alongside the original **Effect 1**. Cause 1 should remain under Effect 1. The new effect has no causes or severity ratings.

Use the same test environment as the edit example. Choose a new destination.

```powershell
.\.venv\Scripts\python.exe xfmea_add.py ../RSDatabase1.rsr23 new-test.rsr23 --project 1 --failure 1 --user 1 --description "Effect 2 - Python insert"
```

The function `xfmea_add.add_effect_copy` returns the new ID. It supports the sample's ungrouped effects-before-causes structure (1). It increments the fmEffect counter in rsNextID and assigns the next position on this failure. Jackcess default expressions would substitute zero for the empty cause link and ratings, so the insert leaves those values null and keeps foreign key enforcement enabled. The sample uses its existing test user 1 for both creator and updater and UTC for timestamps. This is test metadata, not an authenticated XFMEA session. All offline test restrictions above still apply.
