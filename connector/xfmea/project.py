"""Project queries shared by detached snapshots and live sessions."""
from collections.abc import Mapping
from typing import Any, Unpack

from .models import (Cause, Collection, Effect, Failure, Filters, Function, Item,
                     Key, Record, Value, _Context)


class Project:
    """A project view. Use read_project, edit_project_copy or open_project."""

    def __init__(self, view: Any, *, writable: bool = False):
        self._ctx = _Context(view, writable)

    @property
    def items(self) -> Collection[Item]:
        """All items. Use roots to limit matching to top-level items."""
        return Collection(self._ctx, Item)

    @property
    def roots(self) -> Collection[Item]:
        return Collection(self._ctx, Item, None)

    @property
    def functions(self) -> Collection[Function]:
        return Collection(self._ctx, Function)

    @property
    def failures(self) -> Collection[Failure]:
        return Collection(self._ctx, Failure)

    @property
    def effects(self) -> Collection[Effect]:
        return Collection(self._ctx, Effect)

    @property
    def causes(self) -> Collection[Cause]:
        return Collection(self._ctx, Cause)

    def configure_keys(self, keys: Mapping[str, Key]) -> None:
        """Replace per-type defaults. Use singular names such as item and function."""
        self._ctx.check().configure_keys(dict(keys))

    def search(self, **filters: Unpack[Filters]) -> list[Record]:
        return [self._ctx.record(row) for row in self._ctx.check().search(**filters)]

    def find_one(self, **filters: Unpack[Filters]) -> Record:
        return self._ctx.record(self._ctx.check().find_one(**filters))

    def records(self) -> dict[str, dict[int, dict[str, Value]]]:
        """Export a detached dictionary compatible with xfmea_project.read_project."""
        return self._ctx.check().records()
