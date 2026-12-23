# XFMEA 2023 from 64-bit Python on Windows

Open one project for a batch of reads, edits and inserts. The connector starts one 32-bit Windows PowerShell process and keeps one ReliaSoft `RSConnection` open until the Python `with` block ends. It uses the installed 2023 database component and your existing login. There is no need for a second Python installation, Java, VB.NET, an Access driver in 64-bit Python or additional Python packages.

Use **closed, offline Standard FMEA test files**. This is an experimental integration with the installed database component. Keep production and shared repositories out of this workflow. The separate copy workflow needs a local drive that supports hard links, such as NTFS.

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
| 3 | Create a top-level item or choose a parent for a function, failure mode, effect or cause. |
| 4 | Edit a record. Enter a field number or name, then a value. Repeat for additional fields. |
| 5 | Check the displayed data against the open database, including pending changes. |
| 6 | Roll back changes since the last save and continue. |
| 7 | Commit in place, check the saved data and stay connected. |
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

`add` returns the new ID. Pass that value to the next call. The connector currently creates **top-level items only**. The Windows connector uses the authenticated user ID. If passed, the optional legacy `user_id` must match the connected user.

## Scope and verification

The Windows worker checks project access, read and edit permissions, and the read-only flag. The editor supports ungrouped effects before causes, unlinked analyses and the sample's Standard FMEA profile. It rejects some locks and history records. Direct writes do not implement every XFMEA permission, lock, audit, history or risk recalculation rule. Enterprise repositories are outside this connector. See the [field table and technical notes](XFMEA_NOTES.md).

The earlier 32-bit Windows test confirmed a direct read, an in-transaction edit and rollback. The persistent process, committed output and new inserts still require Windows validation. Run `python -m unittest discover -s connector -v` from the repo root for local checks. Tests that require the optional offline libraries may skip.

## Optional offline tools

On Linux, `read_project` and `edit_project_copy` use the earlier offline reader and writer. They require the optional `offline` dependencies, Java libraries and an explicit `user_id` for edit attribution. The offline writer does not authenticate a ReliaSoft session. The persistent `open_project` interface requires Windows.
