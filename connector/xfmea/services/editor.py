"""Shared write and validation rules for the Windows and offline stores."""
from xfmea_write import _check_project, _one
from ..backends.base import Store
from ..exceptions import (AmbiguousMatchError, ConflictError, DependencyError,
                          RecordNotFoundError, SessionError, ValidationError)
from .hierarchy import blockers, placement
from .schema import (_ALL_PARENTS, _DEFAULTS, _FIELDS, _LIMITS, _SCALES, _TABLES,
                     _positive)
from .view import ProjectView


def _short(text):
    return text.encode("utf-16-le")[:100].decode("utf-16-le", errors="ignore")


class KeyedEditor(ProjectView):
    """Key operations shared by the offline editor and the Windows session."""

    _store: Store

    def _writer(self):
        raise NotImplementedError

    def move(self, kind, record_id, *, parent_id, position=None):
        """Move to a valid parent, appending on a parent change unless positioned."""
        return self._writer()._move(kind, record_id, parent_id, position)

    def reorder(self, kind, record_id, *, position):
        """Set the one-based position among siblings of the same type."""
        if position is None:
            raise ValidationError("Supply a one-based position")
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
                raise ValidationError(f"Supply a parent_id to create a {kind}")
            parent = None if parent_id is _ALL_PARENTS else parent_id
            pk = writer.add(kind, parent, **fields)
            return {"id": pk, "action": "created"}
        return self._apply_changes(writer, kind, old, fields)

    def change_key(self, kind, *, old, new, key=None, parent_id=_ALL_PARENTS):
        """Replace a complete key on one existing record without changing its ID."""
        writer = self._writer()
        names = self._key_names(kind, key)
        if any(not isinstance(v, dict) or set(v) != set(names) for v in (old, new)):
            raise ValidationError("Supply complete old and new key mappings")
        row = self.find_by_key(kind, key=names, parent_id=parent_id, **old)
        if row is None:
            raise RecordNotFoundError(f"No {kind} matches the old key")
        other = self.find_by_key(kind, key=names, parent_id=parent_id, **new)
        if other is not None and other["id"] != row["id"]:
            raise AmbiguousMatchError(f"New key already belongs to {kind} {other['id']}")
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

    def __init__(self, db: Store, project_id, user_id, records):
        self._store = db
        self.project_id = project_id
        self.user_id = _positive(user_id)
        super().__init__(records)
        self._counters: dict[str, int] = {}
        self._failed = False
        project = _check_project(db, project_id)
        if project.get("FMEAStructureTypeID") != 1 or project.get("Profile") != "Standard FMEA":
            raise ValidationError("Only the sample's Standard FMEA structure is supported")
        _one(db, "rsUser", "UserID", user_id)
        self.scales: dict[int, set[float]] = {i: set() for i in _SCALES.values()}
        for row in db.getTable("fmScale"):
            if row.get("ProjectID") == project_id and row.get("TypeID") in self.scales:
                self.scales[row.get("TypeID")].add(row.get("Val"))
        self._analyses: dict[int, int] = {}
        for row in db.getTable("fmAnalysis"):
            if row.get("ProjectID") == project_id and row.get("AnalysisType") == 2:
                hid = row.get("SourceHID")
                if hid in self._analyses or row.get("AutoLockedUserID"):
                    raise ValidationError("Multiple or locked analyses")
                self._analyses[hid] = int(row.get("AnalysisID"))
        self._check_links()
        if any(r.get("ProjectID") == project_id and r.get("AutoLockedUserID")
               for r in db.getTable("fmHierarchy")):
            raise ValidationError("Locked item")
        effects = records["effect"]
        if (any(r.get("EffectID") in effects and (r.get("IsGrouped") or r.get("CauseID"))
                for r in db.getTable("fmEffect"))
                or any(r.get("EffectID") in effects for r in db.getTable("fmEffectGrouped"))):
            raise ValidationError("Grouped or cause-first effects are unsupported")

    def _writer(self):
        if self._failed:
            raise SessionError("A prior write failed. Discard this batch.")
        return self

    def _check_links(self):
        for hid, aid in self._analyses.items():
            link = _one(self._store, "fmHierarchyAnalysis", "AnalysisID", aid)
            if (link.get("HID") != hid or link.get("ProjectID") != self.project_id
                    or link.get("IsLinked") or hid not in self._records["item"]):
                raise ValidationError("Linked or inconsistent hierarchy analysis")

    def _fields(self, kind, fields, old=None):
        allowed = _FIELDS[kind]
        required = "name" if kind == "item" else "description"
        if not fields or (old is None and required not in fields):
            raise ValidationError(f"Supply fields including {required} for new records")
        for name, value in fields.items():
            if name not in allowed:
                raise ValidationError(f"Unsupported {kind} field {name}")
            if value is None and name != required:
                continue
            scale = _SCALES.get(name.removeprefix("revised_"))
            if scale:
                if type(value) not in (float, int) or value not in self.scales[scale]:
                    raise ValidationError(f"{name} must be on this project's rating scale")
            elif (not isinstance(value, str) or not value.strip() or "\0" in value
                  or len(value.encode("utf-16-le")) > 2 * _LIMITS.get(name, 4000)):
                raise ValidationError(f"Invalid text or length for {name}")
        if kind != "item" and "description" in fields and "short_description" not in fields:
            if old is None or old["short_description"] == _short(old["description"] or ""):
                fields["short_description"] = _short(fields["description"])
        return {allowed[k]: v for k, v in fields.items()}

    def _allocate(self, table, key):
        counter = _one(self._store, "rsNextID", "TableNm", table)
        last = int(counter.get("ID"))
        if last < 0 or last >= 2147483647 or any(r.get(key) > last for r in self._store.getTable(table)):
            raise ValidationError(f"Invalid {table} ID counter")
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
                raise RecordNotFoundError(f"No parent item {parent_id} in project {self.project_id}") from None
            level = ancestor["level"] + 1 if ancestor else 1
            if level > 32767:
                raise ValidationError("Hierarchy level exceeds Jet INT range")
        else:
            ancestor = self.get(parent, parent_id)
        rows = self._records[kind]
        index = 1 + max((r["position"] or 0 for r in rows.values()
                         if r["parent_id"] == parent_id), default=0)
        self._begin()
        new_id = self._allocate(table, key)
        if kind == "effect" and any(r.get("EffectID") == new_id for t in ("fmCause", "fmEffectGrouped")
                                    for r in self._store.getTable(t)):
            raise ValidationError("Effect ID already referenced")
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
            assert ancestor is not None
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
            raise ConflictError("Current fields differ from expected values")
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
                    raise ValidationError("Cannot create a cycle")
                delta = (parent["level"] if parent else 0) + 1 - row["level"]
                for r in branch:
                    if r["kind"] == "item" and delta:
                        level = r["level"] + delta
                        if level > 32767:
                            raise ValidationError("Hierarchy level exceeds Jet INT range")
                        changes.setdefault(("item", r["id"]), {})["level"] = level
            refs = blockers(self._store, _TABLES, branch, deleting=False)
            if refs:
                raise DependencyError("Unsupported move with links to " + ", ".join(refs))
        self._begin()
        if branch and self._store.begin():
            # External references can change between the preview and transaction.
            refs = blockers(self._store, _TABLES, branch, deleting=False)
            if refs:
                raise DependencyError("Move dependencies changed. Roll back and review " + ", ".join(refs))
        if branch and kind != "item":
            assert parent is not None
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
            raise DependencyError("Deletion blocked by dependencies " + ", ".join(preview["blockers"]))
        table, key, *_ = _TABLES[kind]
        row = _one(self._store, table, key, pk)
        plan = placement(self._records[kind], pk, None, None, removing=True)
        self._begin()
        self._store.begin()
        if not self.preview_delete(kind, pk)["can_delete"]:
            raise DependencyError("Deletion dependencies changed. Roll back and review.")
        self._store.delete(table, row)
        del self._records[kind][pk]
        self._apply_structure({(kind, i): fields for i, fields in plan.items()})
        self._failed = False

    def _begin(self):
        self._writer()
        self._failed = True
