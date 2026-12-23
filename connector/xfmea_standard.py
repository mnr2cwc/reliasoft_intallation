"""Read a failure and its related records from an authorized XFMEA 2023 file copy."""
import argparse
from contextlib import closing, contextmanager
import json
from pathlib import Path
import sqlite3

from xfmea_reader import read_effects, SchemaError


# Project only the columns needed by this reader into a private in-memory DB.
# Identifiers are constants, never derived from user input or file contents.
_COLUMNS = {
    "rsProject": "ProjectID Nm IsDeleted FMEAStructureTypeID",
    "fmHierarchy": "ProjectID HID ParentID Lvl Nm Dsc Nr Ver Supplier Indx Comments",
    "fmHierarchyAnalysis": "ProjectID HID AnalysisID IsLinked",
    "fmAnalysis": "ProjectID AnalysisID SourceHID AnalysisType Nm",
    "fmFunction": "AnalysisID FunctionID Dsc Req Indx ShortDsc Comments",
    "fmFailure": "AnalysisID FunctionID FailureID Dsc Mechanism Indx ShortDsc Comments",
    "fmEffect": ("AnalysisID FailureID EffectID CauseID Indx IsGrouped Dsc ShortDsc "
                 "LocalDsc NextDsc EffectsOfFailure SevInit SevRev SevMSRInit SevMSRRev Comments"),
    "fmEffectGrouped": "EffectID GroupedEffectID Indx Dsc SevInit SevRev SevMSRInit SevMSRRev",
    "fmCause": "AnalysisID FailureID CauseID EffectID Indx Dsc ShortDsc Comments OccInit DetInit OccRev DetRev",
}


_USER_TEXT = {f"ut{i}": f"UT{i}" for i in range(1, 6)}
for _table in ("fmHierarchy", "fmFunction", "fmFailure", "fmEffect", "fmCause"):
    _COLUMNS[_table] += " " + " ".join(_USER_TEXT.values())


def _jet4_overflow(table, pointer):
    # access-parser 0.0.6 sometimes leaves a forwarding flag on the end
    # offset. Both page offsets use 12 bits, including for relocated rows.
    from access_parser.access_parser import parse_data_page_header

    page = table._data_pages.get((pointer >> 8) * table.page_size)
    if page is None:
        raise SchemaError("Missing Jet overflow page")
    offsets = parse_data_page_header(page, version=4).record_offsets
    slot = pointer & 0xff
    if slot >= len(offsets):
        raise SchemaError("Invalid Jet overflow slot")
    start = offsets[slot] & 0xfff
    end = offsets[slot - 1] & 0xfff if slot else len(page)
    if not 0 < start < end <= len(page):
        raise SchemaError("Invalid Jet overflow row bounds")
    return page[start:end]


def _copy_table(db, source, table):
    names = _COLUMNS[table].split()
    if table not in source.catalog:
        raise SchemaError(f"Missing table {table}")
    jet_table = source.get_table(table)
    jet_table._get_overflow_record = _jet4_overflow.__get__(jet_table)
    data = jet_table.parse()
    missing = set(names).difference(data)
    if missing:
        raise SchemaError(f"{table} missing {sorted(missing)}")
    # access-parser 0.0.6 returns empty strings in place of arrays for empty tables.
    values: list[list] = [([] if data[name] == "" else data[name]) for name in names]
    if any(not isinstance(col, list) for col in values) or len(set(map(len, values))) != 1:
        raise SchemaError(f"Inconsistent columns in {table}")
    db.execute(f"CREATE TABLE {table} ({', '.join(names)})")
    markers = ", ".join("?" for _ in names)
    db.executemany(f"INSERT INTO {table} VALUES ({markers})", zip(*values))


@contextmanager
def snapshot(path):
    """Parse a Jet 4 copy once for multiple read_effects or read_failure calls."""
    from access_parser import AccessParser

    file = Path(path).resolve(strict=True)
    if not file.is_file() or file.suffix.lower() != ".rsr23":
        raise ValueError("Expected an existing .rsr23 file")
    source = AccessParser(str(file))
    if source.version != 4:
        raise SchemaError("This reader expects a Jet 4 repository")
    with closing(sqlite3.connect(":memory:")) as db:
        db.row_factory = sqlite3.Row
        for table in _COLUMNS:
            _copy_table(db, source, table)
        del source
        db.commit()
        db.execute("PRAGMA query_only = ON")
        yield db


def read_failure(db, project_id, failure_id):
    """Resolve the item, function, failure, effects and causes in a snapshot."""
    effects = read_effects(db, project_id, failure_id)
    rows = db.execute("""
        SELECT p.ProjectID, p.Nm AS ProjectName, p.FMEAStructureTypeID,
               a.AnalysisID, a.SourceHID, f.FunctionID, f.Dsc AS FunctionText,
               m.FailureID, m.Dsc AS FailureText
        FROM rsProject p
        JOIN fmAnalysis a ON a.ProjectID = p.ProjectID
        JOIN fmFunction f ON f.AnalysisID = a.AnalysisID
        JOIN fmFailure m ON m.AnalysisID = f.AnalysisID AND m.FunctionID = f.FunctionID
        WHERE p.ProjectID = ? AND p.IsDeleted = 0 AND m.FailureID = ?
    """, (project_id, failure_id)).fetchall()
    if len(rows) != 1:
        raise LookupError("Missing or ambiguous project, analysis or function")
    row = rows[0]
    items = db.execute("""
        SELECT h.HID AS item_id, h.Nm AS name, h.ParentID AS parent_id,
               l.IsLinked AS linked
        FROM fmHierarchy h JOIN fmHierarchyAnalysis l
          ON l.HID = h.HID AND l.ProjectID = h.ProjectID
        WHERE h.ProjectID = ? AND l.AnalysisID = ? ORDER BY h.HID
    """, (project_id, row["AnalysisID"])).fetchall()
    causes = db.execute("""
        SELECT CauseID AS cause_id, EffectID AS effect_id, Dsc AS description
        FROM fmCause WHERE AnalysisID = ? AND FailureID = ? ORDER BY Indx, CauseID
    """, (row["AnalysisID"], failure_id)).fetchall()
    # Preserve both directions. Grouped or unlinked causes stay at failure level.
    for effect in effects:
        effect["cause_ids"] = [c["cause_id"] for c in causes if
                               c["effect_id"] == effect["effect_id"] or
                               c["cause_id"] == effect["cause_id"]]
    return {
        "project": {"project_id": project_id, "name": row["ProjectName"],
                    "structure_id": row["FMEAStructureTypeID"]},
        "analysis_id": row["AnalysisID"], "source_item_id": row["SourceHID"],
        "items": [dict(item) for item in items],
        "function": {"function_id": row["FunctionID"], "description": row["FunctionText"]},
        "failure": {"failure_id": failure_id, "description": row["FailureText"]},
        "effects": effects, "causes": [dict(cause) for cause in causes],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--project", type=int, required=True)
    parser.add_argument("--failure", type=int, required=True)
    args = parser.parse_args()
    with snapshot(args.file) as connection:
        print(json.dumps(read_failure(connection, args.project, args.failure), indent=2))
