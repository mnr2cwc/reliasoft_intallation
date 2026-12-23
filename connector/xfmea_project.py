"""Project-level reads and edits for offline Standard FMEA test files."""
from contextlib import closing, contextmanager
from copy import deepcopy
import sys

from xfmea_jet import open_jet
from xfmea_standard import snapshot
from xfmea_write import _check_project, _one, _stage_copy

# Public record type -> Jet table, primary key, parent type, parent column.
_TABLES = {
    "item": ("fmHierarchy", "HID", None, "ParentID"),
    "function": ("fmFunction", "FunctionID", "item", "AnalysisID"),
    "failure": ("fmFailure", "FailureID", "function", "FunctionID"),
    "effect": ("fmEffect", "EffectID", "failure", "FailureID"),
    "cause": ("fmCause", "CauseID", "effect", "EffectID"),
}
_FIELDS = {
    "item": dict(name="Nm", part_number="Nr", version="Ver", supplier="Supplier"),
    "function": dict(requirement="Req"),
    "failure": dict(mechanism="Mechanism"),
    "effect": dict(severity="SevInit", revised_severity="SevRev",
                   local_description="LocalDsc", next_description="NextDsc"),
    "cause": dict(occurrence="OccInit", detection="DetInit",
                  revised_occurrence="OccRev", revised_detection="DetRev"),
}
for _kind, _fields in _FIELDS.items():
    _fields.update(description="Dsc", comments="Comments")
    if _kind != "item":
        _fields["short_description"] = "ShortDsc"

_LIMITS = dict(name=100, part_number=75, version=50, supplier=100,
               mechanism=255, short_description=50)
_SCALES = dict(severity=1, occurrence=2, detection=3)


def _positive(value):
    if type(value) is not int or value < 1:
        raise ValueError("Expected a positive integer ID")
    return value


def _project(conn, project_id):
    project = conn.execute("SELECT * FROM rsProject WHERE ProjectID=? AND IsDeleted=0",
                           (_positive(project_id),)).fetchone()
    if project is None:
        raise LookupError("Project missing or deleted")
    if project["FMEAStructureTypeID"] != 1:
        raise ValueError("This project reader requires effects before causes")
    return _assemble(project_id, conn.execute("SELECT * FROM fmAnalysis"),
                     lambda table, key: conn.execute(f"SELECT * FROM {table} ORDER BY Indx, {key}"))


def _assemble(project_id, analysis_rows, ordered_rows):
    analyses = {r["AnalysisID"]: r["SourceHID"] for r in analysis_rows
                if r["ProjectID"] == project_id and r["AnalysisType"] == 2}
    result = {}
    for kind, (table, key, parent, foreign) in _TABLES.items():
        records = result[kind] = {}
        for r in ordered_rows(table, key):
            if kind == "item":
                if r["ProjectID"] != project_id:
                    continue
            elif r["AnalysisID"] not in analyses:
                continue
            entry = {name: r[col] for name, col in _FIELDS[kind].items()}
            entry.update(id=r[key], position=r["Indx"], parent_id=r[foreign])
            if kind != "item":
                entry["analysis_id"] = r["AnalysisID"]
                if kind == "function":
                    entry["parent_id"] = analyses[r["AnalysisID"]]
                if kind == "cause":
                    entry["failure_id"] = r["FailureID"]
                ancestor = result[parent].get(entry["parent_id"])
                if (not ancestor or ancestor.get("analysis_id", r["AnalysisID"]) != r["AnalysisID"]
                        or (kind == "cause" and ancestor["parent_id"] != r["FailureID"])):
                    raise ValueError(f"Inconsistent parent for {kind} {r[key]}")
            if r[key] in records:
                raise ValueError(f"Duplicate {kind} ID")
            records[r[key]] = entry
    return result


def open_project(path, project_id, *, output=None, in_place=False):
    """Windows session. In-place edits require explicit commit. Copies save on clean exit."""
    from xfmea_rsdb import session
    return session(path, project_id, output=output, in_place=in_place)


def read_project(path, project_id):
    """Return records indexed by type and ID, with explicit parent_id links."""
    if sys.platform == "win32":
        with open_project(path, project_id) as project:
            return project.records()
    with snapshot(path) as conn:
        return _project(conn, project_id)


def _short(text):
    return text.encode("utf-16-le")[:100].decode("utf-16-le", errors="ignore")


def _write(db, name, values, row=None):
    """Bind each number with the Jet column's actual width."""
    import jpype as j
    table = db.getTable(name)
    types = dict(BYTE=j.JByte, INT=j.JShort, LONG=j.JInt, DOUBLE=j.JDouble, BOOLEAN=j.JBoolean)
    target = j.java.util.HashMap() if row is None else row
    for column, value in values.items():
        cast = types.get(str(table.getColumn(column).getType()))
        target.put(column, cast(value) if cast and value is not None else value)
    if row is None:
        table.addRowFromMap(target)
    else:
        table.updateRow(target)


# Explicit defaults observed on the blank records in RSDatabase1.
_RELIABILITY = dict(ReliabilityTypeID=2, RamoID=0, TargetReliability=.99, TargetAvailability=.99)
_DEFAULTS = {
    "item": dict(_RELIABILITY, Lvl=1, FracasHID=0, TypeID=0, RBIEID=0, RBICID=0,
                 QPS=1, QPNHLA=1, CurrentAge=0, CurrentAgeUnitID=2, DutyCycle=1,
                 MaintenanceGroupID=0, AutoLockedUserID=0, OperTime=100, OperTimeUnitID=2,
                 SimNr=1000, SimUseSeed=True, SimSeedNr=1, SimThreadsNr=2, SecurityModeID=1,
                 CategoryID=0, Qty=1, SimExcludeCM=False, SimExcludeInsp=False,
                 SimExcludePM=False, SimExcludeOC=False),
    "function": _RELIABILITY,
    "failure": dict(_RELIABILITY, FracasFailureID=0, PLModelID=0, Undetectable=False,
                    LastDefinedRamoID=0),
    "effect": dict(IsGrouped=False),
    "cause": dict(_RELIABILITY, FracasCauseID=0, ReliabilityTypeID=1, LastDefinedRamoID=0,
                  MirrorGroupID=0),
}


class _JetStore:
    """Adapt the optional offline writer to the shared editor."""
    def __init__(self, db):
        import jpype as j
        self.db = db
        db.setEvaluateExpressions(False)
        self.timestamp = j.java.time.LocalDateTime.now(j.java.time.ZoneOffset.UTC).withNano(0)

    def getTable(self, name):
        return self.db.getTable(name)

    def write(self, name, values, row=None):
        _write(self.db, name, values, row)


class Editor:
    """Use through edit_project_copy. IDs are scoped to a record type."""

    def __init__(self, db, project_id, user_id, records):
        self.db = db
        self.project_id = project_id
        self.user_id = _positive(user_id)
        self._records = records
        self._counters = {}
        self._failed = False
        project = _check_project(db, project_id)
        if project.get("FMEAStructureTypeID") != 1 or project.get("Profile") != "Standard FMEA":
            raise ValueError("Only the sample's Standard FMEA structure is supported")
        _one(db, "rsUser", "UserID", user_id)
        self.scales = {i: set() for i in _SCALES.values()}
        for row in db.getTable("fmScale"):
            if row.get("ProjectID") == project_id and row.get("TypeID") in self.scales:
                self.scales[row.get("TypeID")].add(row.get("Val"))
        self._analyses = {}
        for row in db.getTable("fmAnalysis"):
            if row.get("ProjectID") == project_id and row.get("AnalysisType") == 2:
                hid = row.get("SourceHID")
                if hid in self._analyses or row.get("AutoLockedUserID"):
                    raise ValueError("Multiple or locked analyses")
                self._analyses[hid] = int(row.get("AnalysisID"))
        self._check_links()
        if any(r.get("ProjectID") == project_id and r.get("AutoLockedUserID")
               for r in db.getTable("fmHierarchy")):
            raise ValueError("Locked item")
        effects = records["effect"]
        if (any(r.get("EffectID") in effects and (r.get("IsGrouped") or r.get("CauseID"))
                for r in db.getTable("fmEffect"))
                or any(r.get("EffectID") in effects for r in db.getTable("fmEffectGrouped"))):
            raise ValueError("Grouped or cause-first effects are unsupported")

    def _check_links(self):
        for hid, aid in self._analyses.items():
            link = _one(self.db, "fmHierarchyAnalysis", "AnalysisID", aid)
            if (link.get("HID") != hid or link.get("ProjectID") != self.project_id
                    or link.get("IsLinked") or hid not in self._records["item"]):
                raise ValueError("Linked or inconsistent hierarchy analysis")

    def get(self, kind, record_id):
        return self._records[kind][_positive(record_id)].copy()

    def _fields(self, kind, fields, old=None):
        allowed = _FIELDS[kind]
        required = "name" if kind == "item" else "description"
        if not fields or (old is None and required not in fields):
            raise ValueError(f"Supply fields including {required} for new records")
        for name, value in fields.items():
            if name not in allowed:
                raise ValueError(f"Unsupported {kind} field {name}")
            if value is None and name != required:
                continue
            scale = _SCALES.get(name.removeprefix("revised_"))
            if scale:
                if type(value) not in (float, int) or value not in self.scales[scale]:
                    raise ValueError(f"{name} must be on this project's rating scale")
            elif (not isinstance(value, str) or not value.strip() or "\0" in value
                  or len(value.encode("utf-16-le")) > 2 * _LIMITS.get(name, 4000)):
                raise ValueError(f"Invalid text or length for {name}")
        if kind != "item" and "description" in fields and "short_description" not in fields:
            if old is None or old["short_description"] == _short(old["description"] or ""):
                fields["short_description"] = _short(fields["description"])
        return {allowed[k]: v for k, v in fields.items()}

    def _allocate(self, table, key):
        counter = _one(self.db, "rsNextID", "TableNm", table)
        last = int(counter.get("ID"))
        if last < 0 or last >= 2147483647 or any(r.get(key) > last for r in self.db.getTable(table)):
            raise ValueError(f"Invalid {table} ID counter")
        self._counters[table] = last + 1
        self.db.write("rsNextID", {"ID": last + 1}, counter)
        return last + 1

    def _create_analysis(self, hid, name):
        aid = self._allocate("fmAnalysis", "AnalysisID")
        base = dict(AnalysisID=aid, ProjectID=self.project_id, AnalysisType=2)
        self.db.write("fmAnalysis", dict(base, SourceHID=hid, Nm=name, AutoLockedUserID=0))
        self.db.write("fmHierarchyAnalysis", dict(base, HID=hid, Indx=1, IsLinked=False))
        self._analyses[hid] = aid
        return aid

    def add(self, kind, parent_id=None, **fields):
        """Return a new ID. Parent order is item, function, failure, effect, cause."""
        table, key, parent, foreign = _TABLES[kind]
        values = self._fields(kind, fields)
        ancestor = self.get(parent, parent_id) if parent else None
        if not parent and parent_id is not None:
            raise ValueError("Only top-level item creation is supported")
        rows = self._records[kind]
        index = 1 + max((r["position"] or 0 for r in rows.values()
                         if r["parent_id"] == parent_id), default=0)
        self._begin()
        new_id = self._allocate(table, key)
        if kind == "effect" and any(r.get("EffectID") == new_id for t in ("fmCause", "fmEffectGrouped")
                                    for r in self.db.getTable(t)):
            raise ValueError("Effect ID already referenced")
        entry = dict.fromkeys(_FIELDS[kind])
        entry.update(fields, id=new_id, parent_id=parent_id, position=index)
        now = self.db.timestamp
        values.update(_DEFAULTS[kind], Indx=index, StatusFlag=0, CreatedByID=self.user_id,
                      LastUpdatedByID=self.user_id, CreatedDate=now, LastUpdated=now)
        values[key] = new_id
        if kind == "item":
            values["ProjectID"] = self.project_id
        else:
            aid = (self._analyses.get(parent_id) or self._create_analysis(parent_id, ancestor["name"])
                   if kind == "function" else ancestor["analysis_id"])
            entry["analysis_id"] = values["AnalysisID"] = aid
            if kind != "function":
                values[foreign] = parent_id
            if kind == "cause":
                entry["failure_id"] = values["FailureID"] = ancestor["parent_id"]
        self.db.write(table, values)
        rows[new_id] = entry
        self._failed = False
        return new_id

    def update(self, kind, record_id, *, expected=None, **fields):
        old = self.get(kind, record_id)
        if expected is not None and any(old[k] != v for k, v in expected.items()):
            raise ValueError("Current fields differ from expected values")
        values = self._fields(kind, fields, old)
        table, key, _, _ = _TABLES[kind]
        row = _one(self.db, table, key, record_id)
        self._begin()
        values.update(LastUpdatedByID=self.user_id, LastUpdated=self.db.timestamp)
        self.db.write(table, values, row)
        if kind == "item" and "name" in fields and record_id in self._analyses:
            analysis = _one(self.db, "fmAnalysis", "AnalysisID", self._analyses[record_id])
            if analysis.get("Nm") == old["name"]:
                self.db.write("fmAnalysis", {"Nm": fields["name"]}, analysis)
        self._records[kind][record_id].update(fields)
        self._failed = False

    def _begin(self):
        if self._failed:
            raise RuntimeError("A prior write failed. Discard this batch.")
        self._failed = True


@contextmanager
def edit_project_copy(source, output, *, project_id, user_id=None):
    """Publish a new file only when all requested changes pass independent read-back."""
    if output is None:
        raise ValueError("Supply a new output path")
    if sys.platform == "win32":
        with open_project(source, project_id, output=output) as project:
            if user_id is not None and _positive(user_id) != project.user_id:
                raise ValueError("user_id does not match the authenticated user")
            yield project
        return
    if user_id is None:
        raise ValueError("The offline writer requires user_id")
    with _stage_copy(source, output) as staged:
        before = read_project(staged, project_id)
        with closing(open_jet(staged, readonly=False)) as db:
            editor = Editor(_JetStore(db), project_id, user_id, deepcopy(before))
            yield editor
            if editor._failed or before == editor._records:
                raise ValueError("Incomplete or unchanged batch")
        with closing(open_jet(staged, readonly=True)) as db:
            editor.db = db
            editor._check_links()
            for table, value in editor._counters.items():
                if _one(db, "rsNextID", "TableNm", table).get("ID") != value:
                    raise RuntimeError(f"Counter verification failed for {table}")
        if read_project(staged, project_id) != editor._records:
            raise RuntimeError("Independent project read-back differs from requested changes")
