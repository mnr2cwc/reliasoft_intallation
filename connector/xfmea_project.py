"""Project-level reads and edits for offline Standard FMEA test files."""
from contextlib import closing, contextmanager, suppress
from copy import deepcopy
import math
import sys

from xfmea_jet import open_jet
from xfmea_standard import _USER_TEXT, snapshot
from xfmea_structure import blockers, placement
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
    _fields.update(_USER_TEXT)

_ALL_PARENTS = object()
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
            if kind == "item":
                entry["level"] = r["Lvl"]
            else:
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
    # Strictly increasing levels also rule out cycles, regardless of row order.
    for item in result["item"].values():
        parent_id = item["parent_id"]
        parent = result["item"].get(parent_id)
        if parent_id is not None and not parent:
            raise ValueError(f"Missing parent in this project for item {item['id']}")
        if (type(item["level"]) is not int or item["level"] < 1
                or item["level"] - 1 != (parent["level"] if parent else 0)):
            raise ValueError(f"Inconsistent hierarchy level for item {item['id']}")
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


def list_projects(path):
    """List readable projects and their edit eligibility under the Windows login."""
    from xfmea_rsdb import discover
    return discover(path)


def _parent_key(kind, row):
    if row["parent_id"] is None:
        return None
    return (_TABLES[kind][2] or "item", row["parent_id"])


def _children_index(records):
    children = {}
    for kind in _TABLES:
        for row in sorted(records[kind].values(), key=lambda r: (r["position"] or 0, r["id"])):
            children.setdefault(_parent_key(kind, row), []).append((kind, row["id"]))
    return children


class ProjectView:
    """Read a project snapshot. Traversal and search return copies tagged with kind."""

    def __init__(self, records):
        self._records = records
        self._keys = {}

    def _read(self):
        return self._records

    def get(self, kind, record_id):
        return self._read()[kind][_positive(record_id)].copy()

    def records(self):
        return deepcopy(self._read())

    @staticmethod
    def key_fields(kind):
        """Return all editable fields that can participate in a key."""
        if kind not in _FIELDS:
            raise ValueError("Unknown record type")
        return tuple(_FIELDS[kind])

    def _key_names(self, kind, key):
        allowed = self.key_fields(kind)
        if key is None:
            key = self._keys.get(kind)
        if isinstance(key, str):
            key = (key,)
        if not isinstance(key, (list, tuple)) or not key:
            raise ValueError(f"Specify a nonempty key for {kind}")
        for field in key:
            if field not in allowed:
                raise ValueError(f"Unsupported {kind} key field {field}")
        if len(set(key)) != len(key):
            raise ValueError("Duplicate key field")
        return tuple(key)

    def configure_keys(self, keys):
        """Replace the session's defaults. Per-call keys override them."""
        self._read()
        if not isinstance(keys, dict) or any(key is None for key in keys.values()):
            raise ValueError("Supply a mapping of record types to key fields")
        self._keys = {kind: self._key_names(kind, key) for kind, key in keys.items()}

    @staticmethod
    def _key_tuple(names, values):
        if not isinstance(values, dict) or set(values) != set(names):
            raise ValueError(f"Supply exactly these key fields: {', '.join(names)}")
        for field, value in values.items():
            if field.removeprefix("revised_") in _SCALES:
                valid = type(value) in (int, float) and math.isfinite(value)
            else:
                valid = isinstance(value, str) and value.strip() and "\0" not in value
            if not valid:
                raise ValueError(f"Missing or invalid key value for {field}")
        return tuple(values[name] for name in names)

    def _scope(self, kind, parent_id):
        if parent_id is not _ALL_PARENTS:
            if parent_id is None:
                if kind != "item":
                    raise ValueError("Only items can have a root scope")
            else:
                self.get(_TABLES[kind][2] or "item", parent_id)
        return (row for row in self._read()[kind].values()
                if parent_id is _ALL_PARENTS or row["parent_id"] == parent_id)

    def missing_from_import(self, kind, keys, *, key=None, parent_id=_ALL_PARENTS):
        """Report keyed records absent from a complete import scope. Never write."""
        names = self._key_names(kind, key)
        incoming = set()
        for values in keys:
            value = self._key_tuple(names, values)
            if value in incoming:
                raise LookupError(f"Duplicate incoming {kind} key")
            incoming.add(value)
        seen = set()
        missing = []
        for row in self._scope(kind, parent_id):
            value = tuple(row[name] for name in names)
            if any(v is None or isinstance(v, str) and not v.strip() for v in value):
                continue
            if value in seen:
                raise LookupError(f"Ambiguous existing {kind} key")
            seen.add(value)
            if value not in incoming:
                missing.append(dict(row, kind=kind))
        return missing

    def find_by_key(self, kind, *, key=None, parent_id=_ALL_PARENTS, **values):
        """Exact, case-sensitive lookup. None means no match. Multiple matches raise."""
        names = self._key_names(kind, key)
        self._key_tuple(names, values)
        found = None
        for row in self._scope(kind, parent_id):
            if all(row[field] == value for field, value in values.items()):
                if found is not None:
                    raise LookupError(f"Ambiguous {kind} key matches IDs {found['id']} and {row['id']}")
                found = row
        return found.copy() if found is not None else None

    def _tagged(self, kind, record_id):
        return dict(self.get(kind, record_id), kind=kind)

    def parent(self, kind, record_id):
        key = _parent_key(kind, self.get(kind, record_id))
        return self._tagged(*key) if key else None

    def ancestors(self, kind, record_id):
        """Immediate parent first, ending at the root."""
        result = []
        seen = {(kind, record_id)}
        row = self.parent(kind, record_id)
        while row:
            key = row["kind"], row["id"]
            if key in seen:
                raise ValueError("Circular parent link")
            seen.add(key)
            result.append(row)
            row = self.parent(*key)
        return result

    def children(self, kind, record_id):
        self.get(kind, record_id)
        index = _children_index(self._read())
        return [self._tagged(*key) for key in index.get((kind, record_id), ())]

    def descendants(self, kind, record_id):
        """Depth-first, with ordered subitems before functions on each item."""
        self.get(kind, record_id)
        index = _children_index(self._read())
        seen = {(kind, record_id)}
        stack = list(reversed(index.get((kind, record_id), ())))
        result = []
        while stack:
            key = stack.pop()
            if key in seen:
                raise ValueError("Circular parent link")
            seen.add(key)
            result.append(self._tagged(*key))
            stack.extend(reversed(index.get(key, ())))
        return result

    def search(self, kind=None, *, name=None, part_number=None, description=None,
               rating=None, exact=False, **ratings):
        """AND filters. Text ignores case. rating matches any initial or revised scale."""
        if type(exact) is not bool:
            raise ValueError("exact must be a boolean")
        if kind is not None and kind not in _TABLES:
            raise ValueError("Unknown record type")
        texts = {}
        for field, text in dict(name=name, part_number=part_number, description=description).items():
            if text is not None:
                if not isinstance(text, str) or not text.strip():
                    raise ValueError(f"Expected nonempty text for {field}")
                texts[field] = text.casefold()
        scales = set(_SCALES) | {"revised_" + key for key in _SCALES}
        if ratings.keys() - scales:
            raise ValueError("Unknown rating field")
        values = list(ratings.values())
        if rating is not None:
            values.append(rating)
        for value in values:
            if type(value) not in (int, float) or not math.isfinite(value):
                raise ValueError("Expected a numeric rating")

        def matches(row):
            for field, text in texts.items():
                value = (row.get(field) or "").casefold()
                if text not in value or (exact and value != text):
                    return False
            if rating is not None and not any(row.get(key) == rating for key in scales):
                return False
            return all(row.get(key) == value for key, value in ratings.items())

        data = self._read()
        return [dict(row, kind=k) for k in ([kind] if kind else _TABLES)
                for row in data[k].values() if matches(row)]

    def find_one(self, kind=None, **filters):
        results = self.search(kind, **filters)
        if not results:
            raise LookupError("No matching record")
        if len(results) > 1:
            raise LookupError(f"Ambiguous search ({len(results)} matches)")
        return results[0]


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
    "item": dict(_RELIABILITY, FracasHID=0, TypeID=0, RBIEID=0, RBICID=0,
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

    def references(self, table, column, ids):
        return any(row.get(column) in ids for row in self.getTable(table))

    def begin(self):
        # The offline editor already owns an isolated staging file.
        pass

    def delete(self, name, row):
        self.getTable(name).deleteRow(row)


class KeyedEditor(ProjectView):
    """Key operations shared by the offline editor and the Windows session."""

    def _writer(self):
        raise NotImplementedError

    def move(self, kind, record_id, *, parent_id, position=None):
        """Move to a valid parent, appending on a parent change unless positioned."""
        return self._writer()._move(kind, record_id, parent_id, position)

    def reorder(self, kind, record_id, *, position):
        """Set the one-based position among siblings of the same type."""
        if position is None:
            raise ValueError("Supply a one-based position")
        parent_id = self.get(kind, record_id)["parent_id"]
        return self.move(kind, record_id, parent_id=parent_id, position=position)

    def preview_delete(self, kind, record_id):
        """Return the target, descendants and blocking references without writing."""
        target = self._tagged(kind, record_id)
        references = blockers(self._store, _TABLES, [target], deleting=True)
        children = self.descendants(kind, record_id)
        return dict(target=target, descendants=children, blockers=references,
                    can_delete=not (children or references))

    def delete(self, kind, record_id):
        """Explicitly remove one unreferenced leaf. Never cascade."""
        self._writer()._delete(kind, record_id)

    def upsert(self, kind, parent_id=_ALL_PARENTS, *, key=None, **fields):
        """Match by key, then create, update supplied fields, or skip an unchanged row."""
        writer = self._writer()
        names = self._key_names(kind, key)
        values = {name: fields.get(name) for name in names}
        old = self.find_by_key(kind, key=names, parent_id=parent_id, **values)
        if old is None:
            if parent_id is _ALL_PARENTS and kind != "item":
                raise ValueError(f"Supply a parent_id to create a {kind}")
            parent = None if parent_id is _ALL_PARENTS else parent_id
            pk = writer.add(kind, parent, **fields)
            return {"id": pk, "action": "created"}
        return self._apply_changes(writer, kind, old, fields)

    def change_key(self, kind, *, old, new, key=None, parent_id=_ALL_PARENTS):
        """Replace a complete key on one existing record without changing its ID."""
        writer = self._writer()
        names = self._key_names(kind, key)
        if any(not isinstance(v, dict) or set(v) != set(names) for v in (old, new)):
            raise ValueError("Supply complete old and new key mappings")
        row = self.find_by_key(kind, key=names, parent_id=parent_id, **old)
        if row is None:
            raise LookupError(f"No {kind} matches the old key")
        other = self.find_by_key(kind, key=names, parent_id=parent_id, **new)
        if other is not None and other["id"] != row["id"]:
            raise LookupError(f"New key already belongs to {kind} {other['id']}")
        return self._apply_changes(writer, kind, row, new.copy())

    @staticmethod
    def _apply_changes(writer, kind, row, fields):
        # Validate even values that compare equal (e.g. True == 1). Preserve a
        # supplied short label when updating its associated long description.
        writer._fields(kind, fields, row)
        changes = {k: v for k, v in fields.items() if row[k] != v}
        if not changes:
            return {"id": row["id"], "action": "skipped"}
        if "description" in changes and "short_description" in fields:
            changes["short_description"] = fields["short_description"]
        writer.update(kind, row["id"], expected=row, **changes)
        return {"id": row["id"], "action": "updated"}


class Editor(KeyedEditor):
    """Use through edit_project_copy. IDs are scoped to a record type."""

    def __init__(self, db, project_id, user_id, records):
        self._store = db
        self.project_id = project_id
        self.user_id = _positive(user_id)
        super().__init__(records)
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

    def _writer(self):
        if self._failed:
            raise RuntimeError("A prior write failed. Discard this batch.")
        return self

    def _check_links(self):
        for hid, aid in self._analyses.items():
            link = _one(self._store, "fmHierarchyAnalysis", "AnalysisID", aid)
            if (link.get("HID") != hid or link.get("ProjectID") != self.project_id
                    or link.get("IsLinked") or hid not in self._records["item"]):
                raise ValueError("Linked or inconsistent hierarchy analysis")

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
        counter = _one(self._store, "rsNextID", "TableNm", table)
        last = int(counter.get("ID"))
        if last < 0 or last >= 2147483647 or any(r.get(key) > last for r in self._store.getTable(table)):
            raise ValueError(f"Invalid {table} ID counter")
        self._counters[table] = last + 1
        self._store.write("rsNextID", {"ID": last + 1}, counter)
        return last + 1

    def _create_analysis(self, hid, name):
        aid = self._allocate("fmAnalysis", "AnalysisID")
        base = dict(AnalysisID=aid, ProjectID=self.project_id, AnalysisType=2)
        self._store.write("fmAnalysis", dict(base, SourceHID=hid, Nm=name, AutoLockedUserID=0))
        self._store.write("fmHierarchyAnalysis", dict(base, HID=hid, Indx=1, IsLinked=False))
        self._analyses[hid] = aid
        return aid

    def add(self, kind, parent_id=None, **fields):
        """Append a sibling. Only root items may omit the parent ID."""
        table, key, parent, foreign = _TABLES[kind]
        values = self._fields(kind, fields)
        if kind == "item":
            try:
                ancestor = self.get("item", parent_id) if parent_id is not None else None
            except KeyError:
                raise KeyError(f"No parent item {parent_id} in project {self.project_id}") from None
            level = ancestor["level"] + 1 if ancestor else 1
            if level > 32767:
                raise ValueError("Hierarchy level exceeds Jet INT range")
        else:
            ancestor = self.get(parent, parent_id)
        rows = self._records[kind]
        index = 1 + max((r["position"] or 0 for r in rows.values()
                         if r["parent_id"] == parent_id), default=0)
        self._begin()
        new_id = self._allocate(table, key)
        if kind == "effect" and any(r.get("EffectID") == new_id for t in ("fmCause", "fmEffectGrouped")
                                    for r in self._store.getTable(t)):
            raise ValueError("Effect ID already referenced")
        entry = dict.fromkeys(_FIELDS[kind])
        entry.update(fields, id=new_id, parent_id=parent_id, position=index)
        now = self._store.timestamp
        values.update(_DEFAULTS[kind], Indx=index, StatusFlag=0, CreatedByID=self.user_id,
                      LastUpdatedByID=self.user_id, CreatedDate=now, LastUpdated=now)
        values[key] = new_id
        if kind == "item":
            entry["level"] = level
            values.update(ProjectID=self.project_id, ParentID=parent_id, Lvl=level)
        else:
            aid = (self._analyses.get(parent_id) or self._create_analysis(parent_id, ancestor["name"])
                   if kind == "function" else ancestor["analysis_id"])
            entry["analysis_id"] = values["AnalysisID"] = aid
            if kind != "function":
                values[foreign] = parent_id
            if kind == "cause":
                entry["failure_id"] = values["FailureID"] = ancestor["parent_id"]
        self._store.write(table, values)
        rows[new_id] = entry
        self._failed = False
        return new_id

    def update(self, kind, record_id, *, expected=None, **fields):
        old = self.get(kind, record_id)
        if expected is not None and any(old[k] != v for k, v in expected.items()):
            raise ValueError("Current fields differ from expected values")
        values = self._fields(kind, fields, old)
        table, key, _, _ = _TABLES[kind]
        row = _one(self._store, table, key, record_id)
        self._begin()
        values.update(LastUpdatedByID=self.user_id, LastUpdated=self._store.timestamp)
        self._store.write(table, values, row)
        if kind == "item" and "name" in fields and record_id in self._analyses:
            analysis = _one(self._store, "fmAnalysis", "AnalysisID", self._analyses[record_id])
            if analysis.get("Nm") == old["name"]:
                self._store.write("fmAnalysis", {"Nm": fields["name"]}, analysis)
        self._records[kind][record_id].update(fields)
        self._failed = False

    def _apply_structure(self, changes):
        for (kind, pk), fields in changes.items():
            table, key, _, foreign = _TABLES[kind]
            columns = dict(position="Indx", level="Lvl", parent_id=foreign,
                           analysis_id="AnalysisID", failure_id="FailureID")
            # A function's item is resolved through its analysis.
            values = {columns[k]: v for k, v in fields.items()
                      if not (kind == "function" and k == "parent_id")}
            row = _one(self._store, table, key, pk)
            values.update(LastUpdatedByID=self.user_id, LastUpdated=self._store.timestamp)
            self._store.write(table, values, row)
            self._records[kind][pk].update(fields)

    def _move(self, kind, pk, parent_id, position):
        row = self._tagged(kind, pk)
        parent_kind = _TABLES[kind][2] or "item"
        parent = None if kind == "item" and parent_id is None else self.get(parent_kind, parent_id)
        plan = placement(self._records[kind], pk, parent_id, position)
        if not plan:
            return False
        changes = {(kind, i): fields for i, fields in plan.items()}
        branch = []
        if parent_id != row["parent_id"]:
            branch = [row, *self.descendants(kind, pk)]
            if kind == "item":
                if any(r["kind"] == "item" and r["id"] == parent_id for r in branch):
                    raise ValueError("Cannot create a cycle")
                delta = (parent["level"] if parent else 0) + 1 - row["level"]
                for r in branch:
                    if r["kind"] == "item" and delta:
                        level = r["level"] + delta
                        if level > 32767:
                            raise ValueError("Hierarchy level exceeds Jet INT range")
                        changes.setdefault(("item", r["id"]), {})["level"] = level
            refs = blockers(self._store, _TABLES, branch, deleting=False)
            if refs:
                raise ValueError("Unsupported move with links to " + ", ".join(refs))
        self._begin()
        if branch and kind != "item":
            if kind == "function":
                aid = self._analyses.get(parent_id) or self._create_analysis(parent_id, parent["name"])
            else:
                aid = parent["analysis_id"]
            for r in branch:
                fields = {}
                if r["analysis_id"] != aid:
                    fields["analysis_id"] = aid
                if r["kind"] == "cause" and kind in ("effect", "cause"):
                    failure_id = parent_id if kind == "effect" else parent["parent_id"]
                    if r["failure_id"] != failure_id:
                        fields["failure_id"] = failure_id
                if fields:
                    changes.setdefault((r["kind"], r["id"]), {}).update(fields)
        self._apply_structure(changes)
        self._failed = False
        return True

    def _delete(self, kind, pk):
        preview = self.preview_delete(kind, pk)
        if not preview["can_delete"]:
            raise ValueError("Deletion blocked by dependencies " + ", ".join(preview["blockers"]))
        table, key, *_ = _TABLES[kind]
        row = _one(self._store, table, key, pk)
        plan = placement(self._records[kind], pk, None, None, removing=True)
        self._begin()
        self._store.begin()
        if not self.preview_delete(kind, pk)["can_delete"]:
            raise ValueError("Deletion dependencies changed. Roll back and review.")
        self._store.delete(table, row)
        del self._records[kind][pk]
        self._apply_structure({(kind, i): fields for i, fields in plan.items()})
        self._failed = False

    def _begin(self):
        self._writer()
        self._failed = True


class _NoChanges(Exception):
    pass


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
    with suppress(_NoChanges), _stage_copy(source, output) as staged:
        before = read_project(staged, project_id)
        with closing(open_jet(staged, readonly=False)) as db:
            editor = Editor(_JetStore(db), project_id, user_id, deepcopy(before))
            yield editor
            if editor._failed:
                raise ValueError("Incomplete batch")
            if before == editor._records:
                raise _NoChanges
        with closing(open_jet(staged, readonly=True)) as db:
            editor._store = db
            editor._check_links()
            for table, value in editor._counters.items():
                if _one(db, "rsNextID", "TableNm", table).get("ID") != value:
                    raise RuntimeError(f"Counter verification failed for {table}")
        if read_project(staged, project_id) != editor._records:
            raise RuntimeError("Independent project read-back differs from requested changes")
