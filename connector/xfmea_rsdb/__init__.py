"""Persistent connection to a closed XFMEA 2023 file on Windows."""
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from xfmea_project import Editor, _assemble, _positive, _TABLES
from xfmea_standard import _COLUMNS
from xfmea_write import _HISTORY, _one, _stage_copy
from .bridge import connect

_KEYS = {t: key for t, key, _, _ in _TABLES.values()}
_KEYS.update(fmAnalysis="AnalysisID", rsNextID="TableNm")
_COLS = dict(_COLUMNS, rsUser="UserID", fmScale="ProjectID TypeID Val", rsNextID="TableNm ID")
_COLS["rsProject"] += " Profile PropertiesLockedUserID ManualLockedUserID CheckOutUserID"
_COLS["fmHierarchy"] += " AutoLockedUserID"
_COLS["fmAnalysis"] += " AutoLockedUserID"
_COLS["fmEffectGrouped"] = "EffectID"
_ANALYSIS = "SELECT [AnalysisID] FROM [fmAnalysis] WHERE [ProjectID]=? AND [AnalysisType]=2"
_EFFECT = f"SELECT [EffectID] FROM [fmEffect] WHERE [AnalysisID] IN ({_ANALYSIS})"
# Jet would otherwise populate unassigned numeric fields with zero.
_NULLS = {table: ["UN1", "UN2"] for table, *_ in _TABLES.values()}
_NULLS["fmEffect"] += ["CauseID", "SevInit", "SevRev", "SevMSRInit", "SevMSRRev"] + [
    f"SubSev{i}{suffix}" for i in range(1, 9) for suffix in ("Init", "Rev")]
_NULLS["fmCause"] += "OccInit DetInit OccRev DetRev FRQInit FRQRev MONInit MONRev".split()
_RATINGS = set(_NULLS["fmCause"] + _NULLS["fmEffect"]) - {"CauseID"}


def _bind(value, column=""):
    if isinstance(value, datetime):
        return dict(type="DateTime", value=value.strftime("%Y%m%d%H%M%S"))
    if column in _RATINGS or isinstance(value, float):
        kind = "Double"
    elif type(value) is bool:
        kind = "Boolean"
    elif type(value) is int or column == "CauseID":
        kind = "Int32"
    else:
        kind = "String"
    return dict(type=kind, value=value)


class _Count:
    def __init__(self, count):
        self.count = count

    def getRowCount(self):
        return self.count


class _Store:
    """Share the editor's table view. Only fixed schema names enter SQL."""
    def __init__(self, connection, project_id):
        self.connection = connection
        self.project_id = project_id
        self.tables = {}
        self.pending = False

    @property
    def timestamp(self):
        return datetime.now(timezone.utc).replace(microsecond=0)

    def query(self, sql, *values):
        try:
            return self.connection.request("query", sql=sql,
                                           bindings=[_bind(v) for v in values])["rows"]
        except RuntimeError as exc:
            raise RuntimeError(f"{exc} in {sql}") from exc

    def getTable(self, table):
        if table not in self.tables:
            self.tables[table] = self._load(table)
        return self.tables[table]

    def _load(self, table):
        if table in _HISTORY:
            return _Count(self.query(f"SELECT COUNT(*) FROM [{table}]")[0][0])
        columns = _COLS[table].split()
        args = [self.project_id]
        where = "[ProjectID]=?"
        if table == "rsUser":
            where, args = "[UserID]=?", [self.connection.user_id]
        elif table == "rsNextID":
            args = [t for t in _KEYS if t != "rsNextID"]
            where = "[TableNm] IN (" + ",".join("?" for _ in args) + ")"
        elif table == "fmEffectGrouped":
            where = f"[EffectID] IN ({_EFFECT})"
        elif table in ("fmHierarchyAnalysis", "fmFunction", "fmFailure", "fmEffect", "fmCause"):
            where = f"[AnalysisID] IN ({_ANALYSIS})"
        select = ",".join(f"[{column}]" for column in columns)
        rows = self.query(f"SELECT {select} FROM [{table}] WHERE {where}", *args)
        return [dict(zip(columns, row, strict=True)) for row in rows]

    def records(self):
        project = _one(self, "rsProject", "ProjectID", self.project_id)
        if project["IsDeleted"] or project["FMEAStructureTypeID"] != 1:
            raise ValueError("Requires an active effects-before-causes project")

        def ordered(table, key):
            return sorted(self.getTable(table), key=lambda r: (r["Indx"] or 0, r[key]))

        return _assemble(self.project_id, self.getTable("fmAnalysis"), ordered)

    def write(self, name, values, row=None):
        if not self.pending:
            self.connection.request("begin")
            self.pending = True
        if row is None:
            values = {**dict.fromkeys(_NULLS.get(name, [])), **values}
        bindings = [_bind(value, col) for col, value in values.items()]
        if row is None:
            cols = ",".join(f"[{col}]" for col in values)
            markers = ",".join("?" for _ in values)
            sql = f"INSERT INTO [{name}] ({cols}) VALUES ({markers})"
        else:
            keys = [_KEYS[name]]
            if name == "rsNextID":
                keys.append("ID")
                table = row["TableNm"]
                # Allocation must also be safe across projects outside the cache.
                key = _KEYS[table]
                highest = self.query(f"SELECT MAX([{key}]) FROM [{table}]")[0][0]
                if highest is not None and highest > row["ID"]:
                    raise ValueError(f"Invalid {table} ID counter")
            else:
                keys.append("ProjectID" if name in ("fmHierarchy", "fmAnalysis") else "AnalysisID")
            assignments = ",".join(f"[{col}]=?" for col in values)
            where = " AND ".join(f"[{key}]=?" for key in keys)
            sql = f"UPDATE [{name}] SET {assignments} WHERE {where}"
            bindings.extend(_bind(row[key], key) for key in keys)
        try:
            result = self.connection.request("write", sql=sql, bindings=bindings)
        except RuntimeError as exc:
            raise RuntimeError(f"{exc} writing {name}") from exc
        if result["written"] != 1:
            raise RuntimeError(f"Expected exactly one change in {name}")
        if row is not None:
            row.update(values)
        elif name in self.tables:
            self.tables[name].append(values)


class ProjectSession:
    """Single-caller context. One connection and at most one pending transaction."""
    def __init__(self, connection, project_id, writable):
        self._conn = connection
        self._project_id = project_id
        self.user_id = connection.user_id
        self._writable = writable
        self._closed = False
        self._saved = False
        self._reload()

    def _reload(self):
        store = _Store(self._conn, self._project_id)
        data = store.records()
        editor = Editor(store, self._project_id, self.user_id, data) if self._writable else None
        self._store, self._data, self._editor = store, data, editor

    def _check(self, edit=False):
        if self._closed:
            raise RuntimeError("Project session is closed")
        if edit and not self._writable:
            raise PermissionError("Supply an output filename or choose in_place=True to enable changes")
        if self._editor and self._editor._failed:
            raise RuntimeError("Failed write. Roll back or discard this session.")

    def get(self, kind, record_id):
        """Return a detached record including uncommitted changes."""
        self._check()
        return self._data[kind][_positive(record_id)].copy()

    def records(self):
        self._check()
        return deepcopy(self._data)

    def refresh(self):
        """Read the project again through the same connection, checking pending edits."""
        self._check()
        actual = _Store(self._conn, self._project_id).records()
        if actual != self._data:
            raise RuntimeError("Database read-back differs from the project session")
        return actual

    def update(self, kind, record_id, *, expected=None, **fields):
        self._check(edit=True)
        self._editor.update(kind, record_id, expected=expected, **fields)

    def add(self, kind, parent_id=None, **fields):
        self._check(edit=True)
        return self._editor.add(kind, parent_id, **fields)

    @property
    def pending(self):
        """Whether a transaction is open, including one that needs rollback."""
        return self._store.pending

    @property
    def needs_rollback(self):
        """A write failed after validation and may have made partial changes."""
        return self._editor is not None and self._editor._failed

    @staticmethod
    def _verify_counters(store, counters):
        for name, counter in counters.items():
            if _one(store, "rsNextID", "TableNm", name)["ID"] != counter:
                raise RuntimeError(f"Counter verification failed for {name}")

    def commit(self):
        """Commit to the open file and check the saved data on the same connection."""
        self._check(edit=True)
        if not self._store.pending:
            return
        # Check links and counters before the irreversible commit as well as after.
        expected = self._data
        check = _Store(self._conn, self._project_id)
        if check.records() != expected:
            raise RuntimeError("Database read-back differs from the project session")
        counters = self._editor._counters.copy()
        if counters:
            Editor(check, self._project_id, self.user_id, expected)
            self._verify_counters(check, counters)
        try:
            self._conn.request("commit")
        except Exception as exc:
            self._closed = True
            raise RuntimeError(f"Commit outcome unknown. Check the file before retrying. {exc}") from exc
        self._store.pending = False
        try:
            self._reload()
            if self._data != expected:
                raise RuntimeError("Committed project differs from requested changes")
            self._verify_counters(self._store, counters)
        except Exception as exc:
            self._closed = True
            raise RuntimeError(f"Commit completed but verification failed. {exc}") from exc
        self._saved = True

    def rollback(self):
        """Discard pending changes and keep earlier commits."""
        if self._closed or not self._writable:
            raise RuntimeError("No writable session")
        if self._store.pending:
            self._conn.request("rollback")
            self._store.pending = False
        self._reload()


class _NoChanges(Exception):
    pass


@contextmanager
def _working_file(source, output, in_place):
    if output is not None:
        with _stage_copy(source, output) as path:
            yield path
    else:
        source = Path(source).resolve(strict=True)
        if source.suffix.lower() != ".rsr23" or not source.is_file():
            raise ValueError("Expected an .rsr23 file")
        if in_place:
            yield source
            return
        # RSDB can maintain login/connection records even for read operations.
        with TemporaryDirectory() as folder:
            path = Path(folder) / "read.rsr23"
            shutil.copyfile(source, path)
            yield path


@contextmanager
def session(source, project_id, *, output=None, in_place=False):
    _positive(project_id)
    if type(in_place) is not bool or (in_place and output is not None):
        raise ValueError("Use in_place=True only without an output path")
    writable = in_place or output is not None
    try:
        with _working_file(source, output, in_place) as path:
            with connect(path, project_id, writable) as connection:
                project = ProjectSession(connection, project_id, writable)
                try:
                    yield project
                    if in_place:
                        if project.pending:
                            connection.request("rollback")
                    elif writable:
                        project.commit()
                        if not project._saved:
                            raise _NoChanges
                finally:
                    project._closed = True
    except _NoChanges:
        # Exit the staging context without publishing an unchanged copy.
        return
