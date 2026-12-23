"""Read XFMEA 2023 effects through a separately authorized DB-API connection."""
import argparse
from contextlib import closing
import json
from pathlib import Path


class SchemaError(RuntimeError):
    """The database cannot be mapped unambiguously to the expected XFMEA fields."""


# Standard sample uses Dsc and ShortDsc. Other aliases are provisional.
_FIELDS = {
    "analysis_id": ("AnalysisID",),
    "project_id": ("ProjectID",),
    "failure_id": ("FailureID",),
    "effect_id": ("EffectID",),
    "cause_id": ("CauseID",),
    "grouped": ("IsGrouped",),
    "entry_id": ("GroupedEffectID",),
    "position": ("Indx",),
    "description": ("Dsc", "Description"),
    "short_description": ("ShortDsc", "Nm"),
    "local_description": ("LocalDsc",),
    "next_description": ("NextDsc",),
    "effects_of_failure": ("EffectsOfFailure",),
    "initial_severity": ("SevInit",),
    "revised_severity": ("SevRev",),
    "initial_msr_severity": ("SevMSRInit",),
    "revised_msr_severity": ("SevMSRRev",),
}
_RATINGS = ("initial_severity", "revised_severity", "initial_msr_severity",
            "revised_msr_severity")
_TABLES = {
    "fmAnalysis": (("analysis_id", "project_id"), ()),
    "fmFailure": (("failure_id", "analysis_id"), ()),
    "fmEffect": (("effect_id", "failure_id", "analysis_id", "cause_id", "grouped",
                  "description"), ("position", "short_description", "local_description",
                                   "next_description", "effects_of_failure", *_RATINGS)),
    "fmEffectGrouped": (("entry_id", "effect_id", "position", "description"), _RATINGS),
}


def inspect_odbc(connection):
    """Report candidate table and column names even when the mapping fails."""
    with closing(connection.cursor()) as cursor:
        names = {row.table_name for row in cursor.tables()
                 if row.table_name.casefold().startswith(("fmeffect", "fmfailure", "fmanalysis"))}
        return {name: [row.column_name for row in cursor.columns(table=name)
                       if row.table_name == name] for name in sorted(names)}


def _columns(cursor, table):
    required, optional = _TABLES[table]
    cursor.execute(f"SELECT * FROM {table} WHERE 1=0")
    available = {col[0].casefold() for col in cursor.description}
    columns = {}
    for key in required + optional:
        matches = [name for name in _FIELDS[key] if name.casefold() in available]
        if len(matches) > 1 or (not matches and key in required):
            raise SchemaError(f"{table}.{key} expected one of {_FIELDS[key]}, found {matches}")
        if matches:
            columns[key] = matches[0]
    return columns


def schema(connection):
    """Inspect column metadata without reading project records."""
    with closing(connection.cursor()) as cursor:
        return {table: _columns(cursor, table) for table in _TABLES}


def _rows(cursor, table, columns, filters, style):
    # Table and column names come only from the constants above. Bind all IDs.
    predicates = []
    for key in filters:
        bind = "?" if style == "qmark" else f":b_{key}"
        predicates.append(f"{columns[key]} = {bind}")
    sql = f"SELECT {', '.join(columns.values())} FROM {table} WHERE " + " AND ".join(predicates)
    if "position" in columns:
        sql += " ORDER BY " + columns["position"]
    params = tuple(filters.values()) if style == "qmark" else {f"b_{k}": v for k, v in filters.items()}
    cursor.execute(sql, params)
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def read_effects(connection, project_id, failure_id, *, paramstyle="qmark"):
    """Return parent effects and their ordered entries. The caller owns the connection."""
    if paramstyle not in ("qmark", "named"):
        raise ValueError("Use qmark for ODBC or named for python-oracledb")
    if any(type(n) is not int or n <= 0 for n in (project_id, failure_id)):
        raise ValueError("Supply positive integer project and failure IDs")
    mapping = schema(connection)
    with closing(connection.cursor()) as cursor:
        def select(table, **filters):
            return _rows(cursor, table, mapping[table], filters, paramstyle)

        failures = select("fmFailure", failure_id=failure_id)
        if len(failures) != 1:
            raise LookupError("Failure ID missing or ambiguous")
        analysis_id = failures[0]["analysis_id"]
        if len(select("fmAnalysis", analysis_id=analysis_id, project_id=project_id)) != 1:
            raise LookupError("Failure does not resolve to the requested project")
        effects = select("fmEffect", failure_id=failure_id, analysis_id=analysis_id)
        for effect in effects:
            entries = select("fmEffectGrouped", effect_id=effect["effect_id"])
            effect["entries"] = entries
            if bool(effect["grouped"]) != bool(entries):
                effect["warning"] = "Grouped flag and presence of child entries differ"
        return effects


def connect_standard(path):
    """Try an unmodified standard repository copy via the installed Access driver."""
    import pyodbc
    file = Path(path).resolve(strict=True)
    if not file.is_file() or file.suffix.lower() != ".rsr23":
        raise ValueError("Expected an existing .rsr23 file")
    dbq = str(file).replace("}", "}}")
    return pyodbc.connect("DRIVER={Microsoft Access Driver (*.mdb, *.accdb)};"
                          f"DBQ={{{dbq}}};READONLY=TRUE;", readonly=True)


def connect_dsn(dsn):
    """Use a preconfigured ODBC data source with permission to read these tables."""
    import pyodbc
    if not dsn or any(c in dsn for c in ";{}\r\n"):
        raise ValueError("Supply a DSN name only")
    return pyodbc.connect(f"DSN={dsn};", readonly=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--file", type=Path, help="Test copy of a standard .rsr23 repository")
    source.add_argument("--dsn", help="ODBC data source name")
    parser.add_argument("--columns", action="store_true", help="List ODBC candidate columns only")
    parser.add_argument("--project", type=int)
    parser.add_argument("--failure", type=int)
    parser.add_argument("--show-text", action="store_true")
    args = parser.parse_args()
    if args.columns and (args.project is not None or args.failure is not None):
        parser.error("--columns cannot be combined with project or failure IDs")
    if (args.project is None) != (args.failure is None):
        parser.error("Provide both --project and --failure, or omit both for schema only")
    with closing(connect_standard(args.file) if args.file else connect_dsn(args.dsn)) as db:
        if args.columns:
            result = inspect_odbc(db)
        elif args.project is None:
            result = schema(db)
        else:
            result = read_effects(db, args.project, args.failure)
            if not args.show_text:
                for effect in result:
                    for row in [effect, *effect["entries"]]:
                        for key in tuple(row):
                            if "description" in key or key == "effects_of_failure":
                                del row[key]
        print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
