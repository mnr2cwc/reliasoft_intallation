"""Edit one ungrouped effect in a new offline test copy. Never edit in place."""
import argparse
from contextlib import closing, contextmanager
import hashlib
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from xfmea_jet import open_jet
from xfmea_standard import snapshot, read_failure


def _one(db, table, key, value):
    matches = [r for r in db.getTable(table) if r.get(key) == value]
    if len(matches) != 1:
        raise LookupError(f"Expected one {table} row with {key}={value}")
    return matches[0]


_HISTORY = ("fmChangeLog", "fmChangeLogChange", "fmChangeLogRevision",
            "fmChangeLogRevisionReview", "rsProjectHistory", "rsProjectHistoryLog",
            "rsValueHistory")


def _check_project(db, project_id):
    for name in _HISTORY:
        if db.getTable(name).getRowCount():
            raise ValueError(f"Test copies with {name} records are unsupported")
    project = _one(db, "rsProject", "ProjectID", project_id)
    if any(project.get(k) for k in ("PropertiesLockedUserID", "ManualLockedUserID",
                                    "CheckOutUserID", "IsDeleted")):
        raise ValueError("Project locked, checked out or deleted")
    return project


def _check_context(db, project_id, record):
    _check_project(db, project_id)
    analysis = _one(db, "fmAnalysis", "AnalysisID", record["analysis_id"])
    item = _one(db, "fmHierarchy", "HID", record["source_item_id"])
    for row in (analysis, item):
        if row.get("ProjectID") != project_id or row.get("AutoLockedUserID"):
            raise ValueError("Unexpected project or locked item/analysis")
    if len(record["items"]) != 1 or record["items"][0]["linked"]:
        raise ValueError("Linked or shared analyses are unsupported")


def _digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").digest()


def _check_text(description, expected=None):
    if (not isinstance(description, str) or not description.strip() or "\0" in description
            or len(description.encode("utf-16-le")) > 100 or description == expected):
        raise ValueError("Supply changed, nonblank text up to 50 UTF-16 units")


@contextmanager
def _stage_copy(source, output):
    source = Path(source).resolve(strict=True)
    output = Path(output).absolute()
    if any(p.suffix.lower() != ".rsr23" for p in (source, output)):
        raise ValueError("Source and output must be .rsr23 files")
    if os.path.lexists(output):
        raise FileExistsError(output)
    original = _digest(source)
    with TemporaryDirectory(dir=output.parent) as work:
        staged = Path(work) / "edit.rsr23"
        shutil.copyfile(source, staged)
        if _digest(staged) != original:
            raise RuntimeError("Source changed during copy")
        yield staged
        if _digest(source) != original:
            raise RuntimeError("Source changed during edit")
        # Atomic, no-clobber publication. The staging name is removed on exit.
        os.link(staged, output)


@contextmanager
def _working_copy(source, output, project_id, failure_id):
    with _stage_copy(source, output) as staged:
        with snapshot(staged) as conn:
            record = read_failure(conn, project_id, failure_id)
        yield staged, record


def edit_effect_copy(source, output, *, project_id, failure_id, effect_id,
                     expected, description):
    """Return the new file path. Update a matching short label, preserving custom ones."""
    if type(effect_id) is not int or effect_id <= 0:
        raise ValueError("Expected a positive integer effect ID")
    _check_text(description, expected)
    with _working_copy(source, output, project_id, failure_id) as (staged, record):
        matches = [e for e in record["effects"] if e["effect_id"] == effect_id]
        if len(matches) != 1:
            raise LookupError("Effect missing or ambiguous within this failure")
        effect = matches[0]
        if effect["grouped"] or effect["entries"]:
            raise ValueError("Grouped edits require entry and severity handling")
        if effect["description"] != expected:
            raise ValueError("Current description differs from expected text")

        with closing(open_jet(staged, readonly=False)) as db:
            _check_context(db, project_id, record)
            row = _one(db, "fmEffect", "EffectID", effect_id)
            if (row.get("FailureID") != failure_id or row.get("AnalysisID") != record["analysis_id"]
                    or row.get("IsGrouped") or row.get("Dsc") != expected
                    or row.get("ShortDsc") != effect["short_description"]):
                raise ValueError("Jet and Python disagree about the target record")
            row.put("Dsc", description)
            effect["description"] = description
            if effect["short_description"] == expected:
                row.put("ShortDsc", description)
                effect["short_description"] = description
            db.getTable("fmEffect").updateRow(row)

        with closing(open_jet(staged, readonly=True)) as db:
            row = _one(db, "fmEffect", "EffectID", effect_id)
            if row.get("Dsc") != description or row.get("ShortDsc") != effect["short_description"]:
                raise RuntimeError("Jet read-back failed")
        with snapshot(staged) as conn:
            if read_failure(conn, project_id, failure_id) != record:
                raise RuntimeError("Independent failure read-back failed")
    return Path(output).absolute()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    for key in ("project", "failure", "effect"):
        parser.add_argument("--" + key, type=int, required=True, dest=key + "_id")
    parser.add_argument("--expected", required=True)
    parser.add_argument("--description", required=True)
    print(edit_effect_copy(**vars(parser.parse_args())))
