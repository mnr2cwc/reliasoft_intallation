# Use XFMEA 2023 files from Python

Import `read_project` and `edit_project_copy` in your existing MBSE code. They work directly with **closed, offline Standard FMEA test copies**. No 32-bit Python, VB.NET, Access installation or ReliaSoft DLL is needed. Writes use Jackcess through a Java runtime loaded inside Python. The connector does not control an open XFMEA window.

## Set up the other laptop once

1. Copy the repo or extract the connector ZIP to a local folder such as `C:\Work\XFMEA`. Keep `connector` and the two sample files side by side. Use a drive that supports hard links, such as NTFS.
2. Select your MBSE project's **64-bit Python 3.12** interpreter in your IDE. In that environment's terminal, from the folder containing `connector`, install the local package and fetch the three verified Java libraries.

```powershell
python -m pip install .\connector
python -m xfmea_jet
```

These commands need internet access for PyPI and Maven Central. Use the same Python environment for setup and your code. To check the interpreter, run `import sys; print(sys.executable)` in Python. If you prefer to set up Java libraries in your Python console, run `from xfmea_jet import classpath` and then `classpath(install=True)` in place of the second command. Repeat the installation after updating the package.

## Try it in your IDE

Open [example_fmea.py](example_fmea.py) and press **Run** with no arguments. It finds the original sample relative to the script, creates a new fan FMEA, reopens and edits it, then prints the five saved records and the output path. Each run writes a fresh `fan-*.rsr23` in `connector`. Both supplied samples stay unchanged.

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
with edit_project_copy(source, output, project_id=1, user_id=1) as project:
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
with edit_project_copy(output, folder / "pump.rsr23", project_id=1, user_id=1) as project:
    item = project.add("item", name="Coolant pump", part_number="P-100")
    function = project.add("function", item, description="Circulate coolant",
                           requirement="REQ-100")
    failure = project.add("failure", function, description="No flow")
    effect = project.add("effect", failure, description="Overheating", severity=7)
    cause = project.add("cause", effect, description="Seized shaft",
                        occurrence=3, detection=4)
```

`add` returns the new ID. Pass that value to the next call. The connector currently creates **top-level items only**. Project 1 and user 1 belong to these test files. The user ID records attribution and does not authenticate a session.

## Scope and verification

The writer supports the sample's ungrouped, effects-before-causes Standard FMEA layout. Keep it off production and shared databases. It does not implement enterprise writes, permission enforcement, revision history or automatic risk recalculation. See the [field table and technical notes](XFMEA_NOTES.md) for constraints and optional diagnostics.

The Python tests ran on 64-bit Linux with Python 3.12. The earlier effect edit and insert were visible in Windows XFMEA. The complete fan example still needs a Windows UI check. From the folder containing `connector`, run `python -m unittest discover -s connector -v` to check the laptop setup. With the original sample and all dependencies present, expect 18 tests and no skips.
