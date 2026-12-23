"""Factories and transaction boundaries for application clients."""
from collections.abc import Iterator
from contextlib import contextmanager
from os import PathLike
from typing import TypedDict

from . import backends
from .models import _Context
from .project import Project
from .services.view import ProjectView

PathArg = str | PathLike[str]


class ProjectInfo(TypedDict):
    id: int
    name: str
    editable: bool
    reason: str | None


class Session(Project):
    """Single-caller Windows session with explicit transaction control."""

    @property
    def user_id(self) -> int:
        return self._ctx.check().user_id

    @property
    def pending(self) -> bool:
        return self._ctx.check().pending

    @property
    def needs_rollback(self) -> bool:
        return self._ctx.check().needs_rollback

    def refresh(self) -> None:
        """Read back and verify the current project, including pending edits."""
        self._ctx.check().refresh()

    def commit(self) -> None:
        """Commit to the open file and check the result."""
        self._ctx.check(write=True).commit()

    def rollback(self) -> None:
        """Discard pending changes. Reacquire handles before using them again."""
        previous = self._ctx
        view = previous.check(write=True)
        previous.expire()
        view.rollback()
        self._ctx = _Context(view, writable=True)


def list_projects(path: PathArg) -> list[ProjectInfo]:
    """List projects visible to the Windows login and report edit eligibility."""
    return backends.list_projects(path)


def read_project(path: PathArg, project_id: int) -> Project:
    """Return a detached read-only view with no open connection."""
    return Project(ProjectView(backends.read_project(path, project_id)))


@contextmanager
def open_project(path: PathArg, project_id: int, *, output: PathArg | None = None,
                 in_place: bool = False) -> Iterator[Session]:
    """Windows RSDB session. In-place writes require an explicit commit."""
    with backends.open_project(path, project_id, output=output, in_place=in_place) as raw:
        project = Session(raw, writable=output is not None or in_place)
        try:
            yield project
        finally:
            project._ctx.expire()


@contextmanager
def edit_project_copy(source: PathArg, output: PathArg, *, project_id: int,
                      user_id: int | None = None) -> Iterator[Project]:
    """Stage a private copy and publish verified changes on successful exit."""
    with backends.edit_project_copy(source, output, project_id=project_id, user_id=user_id) as raw:
        project = Project(raw, writable=True)
        try:
            yield project
        finally:
            project._ctx.expire()
