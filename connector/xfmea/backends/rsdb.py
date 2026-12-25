"""Parameterized Windows RSDB queries and transaction-aware table cache."""
from datetime import datetime, timezone
from operator import itemgetter

from xfmea_standard import _COLUMNS
from xfmea_write import _HISTORY, _one
from ..exceptions import ConflictError
from ..services.hierarchy import _EXTERNAL_FIELDS
from ..services.schema import _TABLES, _assemble

_KEYS = {t: key for t, key, _, _ in _TABLES.values()}
_KEYS.update(fmAnalysis="AnalysisID", rsNextID="TableNm")
_COLS = dict(_COLUMNS, rsUser="UserID", fmScale="ProjectID TypeID Val", rsNextID="TableNm ID")
_COLS["rsProject"] += " Profile PropertiesLockedUserID ManualLockedUserID CheckOutUserID"
for _kind, _names in _EXTERNAL_FIELDS.items():
    _COLS[_TABLES[_kind][0]] += " " + " ".join(_names)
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
    elif type(value) is int or column in ("CauseID", "ParentID"):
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

    def references(self, table, column, ids):
        # Keep the binding count below Jet's parameter limit.
        values = list(ids)
        for start in range(0, len(values), 100):
            batch = values[start:start + 100]
            markers = ",".join("?" for _ in batch)
            sql = f"SELECT COUNT(*) FROM [{table}] WHERE [{column}] IN ({markers})"
            if self.query(sql, *batch)[0][0]:
                return True
        return False

    def begin(self):
        if self.pending:
            return False
        self.connection.request("begin")
        self.pending = True
        # Compare raw rows before the first write can overwrite a newer value or
        # delete a newly linked record. Public records omit some dependency fields.
        for table, key in _KEYS.items():
            if table == "rsNextID" or table not in self.tables:
                continue
            by_id = itemgetter(key)
            if sorted(self.tables[table], key=by_id) != sorted(self._load(table), key=by_id):
                raise ConflictError(f"{table} changed since loading. Roll back and review.")
        return True

    def delete(self, name, row):
        key = _KEYS[name]
        scope = "ProjectID" if name == "fmHierarchy" else "AnalysisID"
        sql = f"DELETE FROM [{name}] WHERE [{key}]=? AND [{scope}]=?"
        self._execute(name, sql, [_bind(row[key]), _bind(row[scope])])
        self.tables[name].remove(row)

    def write(self, name, values, row=None):
        self.begin()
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
        self._execute(name, sql, bindings)
        if row is not None:
            row.update(values)
        elif name in self.tables:
            self.tables[name].append(values)

    def _execute(self, name, sql, bindings):
        try:
            result = self.connection.request("write", sql=sql, bindings=bindings)
        except RuntimeError as exc:
            raise RuntimeError(f"{exc} writing {name}") from exc
        if result["written"] != 1:
            raise RuntimeError(f"Expected exactly one change in {name}")
