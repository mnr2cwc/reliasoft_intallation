"""Typed, immutable record snapshots and parent-scoped operations."""
from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field, fields
from typing import Any, ClassVar, Generic, Literal, Self, TypedDict, TypeVar, Unpack

from .exceptions import RecordNotFoundError, SessionError, ValidationError
from .services.schema import _ALL_PARENTS, _TABLES

Key = str | list[str] | tuple[str, ...]
Value = str | float | None
Action = Literal["created", "updated", "skipped"]


class Fields(TypedDict, total=False):
    """Editable properties across all types. The editor checks the type and scale."""
    name: str
    part_number: str | None
    version: str | None
    supplier: str | None
    description: str | None
    comments: str | None
    ut1: str | None
    ut2: str | None
    ut3: str | None
    ut4: str | None
    ut5: str | None
    short_description: str | None
    requirement: str | None
    mechanism: str | None
    severity: float | None
    revised_severity: float | None
    local_description: str | None
    next_description: str | None
    occurrence: float | None
    detection: float | None
    revised_occurrence: float | None
    revised_detection: float | None


class Filters(TypedDict, total=False):
    name: str
    part_number: str
    description: str
    rating: float
    exact: bool
    severity: float
    revised_severity: float
    occurrence: float
    detection: float
    revised_occurrence: float
    revised_detection: float


class _Context:
    """Shared by handles until close or rollback, which can recycle record IDs."""

    def __init__(self, view: Any, writable: bool):
        self.view = view
        self.writable = writable

    def expire(self) -> None:
        # Snapshots can outlive the session without retaining its project cache.
        self.view = None

    def check(self, *, write: bool = False) -> Any:
        if self.view is None:
            raise SessionError("Record or collection expired after rollback or close")
        if write and not self.writable:
            raise PermissionError("This project is read-only")
        return self.view

    def record(self, row: dict[str, Any]) -> Record:
        data = row.copy()
        model = _MODELS[data.pop("kind")]
        return model(_ctx=self, **data)


@dataclass(frozen=True, kw_only=True)
class Record:
    """A snapshot of fields. Operations always use the current session and ID."""
    _ctx: _Context = field(repr=False)
    kind: ClassVar[str]
    id: int
    parent_id: int | None
    position: int | None
    description: str | None
    comments: str | None
    ut1: str | None
    ut2: str | None
    ut3: str | None
    ut4: str | None
    ut5: str | None
    action: Action | None = field(default=None, compare=False)

    def to_dict(self) -> dict[str, Value]:
        """Export plain project fields, excluding the session and operation result."""
        return {f.name: getattr(self, f.name) for f in fields(self)
                if f.name not in {"_ctx", "action"}}

    def refresh(self) -> Self:
        """Get a fresh snapshot from the current project view."""
        row = self._ctx.check().get(self.kind, self.id)
        return type(self)(_ctx=self._ctx, **row)

    def parent(self) -> Record | None:
        row = self._ctx.check().parent(self.kind, self.id)
        return self._ctx.record(row) if row is not None else None

    def children(self) -> list[Record]:
        return [self._ctx.record(r) for r in self._ctx.check().children(self.kind, self.id)]

    def ancestors(self) -> list[Record]:
        return [self._ctx.record(r) for r in self._ctx.check().ancestors(self.kind, self.id)]

    def descendants(self) -> list[Record]:
        return [self._ctx.record(r) for r in self._ctx.check().descendants(self.kind, self.id)]

    def update(self, *, expected: Mapping[str, Value] | None = None,
               **changes: Unpack[Fields]) -> Self:
        self._ctx.check(write=True).update(self.kind, self.id, expected=expected, **changes)
        return self.refresh()

    def move(self, parent: Record | None, *, position: int | None = None) -> Self:
        view = self._ctx.check(write=True)
        if parent is not None:
            if parent._ctx is not self._ctx:
                raise SessionError("Destination must belong to the same active session")
            if parent.kind != (_TABLES[self.kind][2] or "item"):
                raise ValidationError(f"Cannot move a {self.kind} under a {parent.kind}")
        elif self.kind != "item":
            raise ValidationError("Only items can move to the root")
        view.move(self.kind, self.id, parent_id=parent.id if parent else None, position=position)
        return self.refresh()

    def reorder(self, position: int) -> Self:
        self._ctx.check(write=True).reorder(self.kind, self.id, position=position)
        return self.refresh()

    def preview_delete(self) -> dict[str, Any]:
        """Report dependencies. Requires a connected session or copy editor."""
        view = self._ctx.check()
        if not hasattr(view, "preview_delete"):
            raise SessionError("Deletion checks require a database connection")
        return view.preview_delete(self.kind, self.id)

    def delete(self) -> None:
        self._ctx.check(write=True).delete(self.kind, self.id)


@dataclass(frozen=True, kw_only=True)
class Item(Record):
    kind: ClassVar[str] = "item"
    level: int
    name: str | None
    part_number: str | None
    version: str | None
    supplier: str | None

    @property
    def items(self) -> Collection[Item]:
        return Collection(self._ctx, Item, self.id)

    @property
    def functions(self) -> Collection[Function]:
        return Collection(self._ctx, Function, self.id)


@dataclass(frozen=True, kw_only=True)
class _AnalysisRecord(Record):
    analysis_id: int
    short_description: str | None


@dataclass(frozen=True, kw_only=True)
class Function(_AnalysisRecord):
    kind: ClassVar[str] = "function"
    requirement: str | None

    @property
    def failures(self) -> Collection[Failure]:
        return Collection(self._ctx, Failure, self.id)


@dataclass(frozen=True, kw_only=True)
class Failure(_AnalysisRecord):
    kind: ClassVar[str] = "failure"
    mechanism: str | None

    @property
    def effects(self) -> Collection[Effect]:
        return Collection(self._ctx, Effect, self.id)


@dataclass(frozen=True, kw_only=True)
class Effect(_AnalysisRecord):
    kind: ClassVar[str] = "effect"
    severity: float | None
    revised_severity: float | None
    local_description: str | None
    next_description: str | None

    @property
    def causes(self) -> Collection[Cause]:
        return Collection(self._ctx, Cause, self.id)


@dataclass(frozen=True, kw_only=True)
class Cause(_AnalysisRecord):
    kind: ClassVar[str] = "cause"
    failure_id: int
    occurrence: float | None
    detection: float | None
    revised_occurrence: float | None
    revised_detection: float | None


_MODELS: dict[str, type[Record]] = {m.kind: m for m in (Item, Function, Failure, Effect, Cause)}
R = TypeVar("R", bound=Record)


@dataclass(frozen=True)
class Collection(Generic[R]):
    """A record type across the project or under one immediate parent."""
    _ctx: _Context
    _model: type[R]
    _parent: object = _ALL_PARENTS

    def _record(self, row: dict[str, Any], action: Action | None = None) -> R:
        data = row.copy()
        data.pop("kind", None)
        return self._model(_ctx=self._ctx, action=action, **data)

    def _result(self, result: dict[str, Any]) -> R:
        row = self._ctx.check().get(self._model.kind, result["id"])
        return self._record(row, result["action"])

    def __iter__(self) -> Iterator[R]:
        return iter(self.search())

    def get(self, record_id: int) -> R:
        row = self._ctx.check().get(self._model.kind, record_id)
        if self._parent is not _ALL_PARENTS and row["parent_id"] != self._parent:
            raise RecordNotFoundError(f"No {self._model.kind} {record_id} in this scope")
        return self._record(row)

    def search(self, **filters: Unpack[Filters]) -> list[R]:
        rows = self._ctx.check().search(self._model.kind, parent_id=self._parent, **filters)
        return [self._record(r) for r in rows]

    def find_one(self, **filters: Unpack[Filters]) -> R:
        row = self._ctx.check().find_one(self._model.kind, parent_id=self._parent, **filters)
        return self._record(row)

    def key_fields(self) -> tuple[str, ...]:
        return self._ctx.check().key_fields(self._model.kind)

    def find_by_key(self, *, key: Key | None = None, **values: Unpack[Fields]) -> R | None:
        row = self._ctx.check().find_by_key(self._model.kind, key=key,
                                            parent_id=self._parent, **values)
        return self._record(row) if row is not None else None

    def add(self, **values: Unpack[Fields]) -> R:
        view = self._ctx.check(write=True)
        if self._parent is _ALL_PARENTS and self._model is not Item:
            raise ValidationError("Create non-items through their parent's collection")
        parent = None if self._parent is _ALL_PARENTS else self._parent
        return self.get(view.add(self._model.kind, parent, **values))

    def upsert(self, *, key: Key | None = None, **values: Unpack[Fields]) -> R:
        result = self._ctx.check(write=True).upsert(
            self._model.kind, self._parent, key=key, **values)
        return self._result(result)

    def change_key(self, *, old: Mapping[str, Value], new: Mapping[str, Value],
                   key: Key | None = None) -> R:
        result = self._ctx.check(write=True).change_key(
            self._model.kind, parent_id=self._parent, key=key, old=dict(old), new=dict(new))
        return self._result(result)

    def missing_from_import(self, keys: Iterable[Mapping[str, Value]], *,
                            key: Key | None = None) -> list[R]:
        rows = self._ctx.check().missing_from_import(
            self._model.kind, (dict(k) for k in keys), parent_id=self._parent, key=key)
        return [self._record(r) for r in rows]
