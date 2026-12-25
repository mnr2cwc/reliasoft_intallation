"""Persistent connection to a closed XFMEA 2023 file on Windows."""
from contextlib import contextmanager
from pathlib import Path
import os
import shutil
from tempfile import TemporaryDirectory

from xfmea.backends import _NoChanges
from xfmea.backends.rsdb import _COLS, _NULLS, _Store
from xfmea.exceptions import CommitUnknownError, CommitVerificationError, SessionError
from xfmea.services.editor import Editor, KeyedEditor
from xfmea.services.schema import _positive
from xfmea_write import _HISTORY, _one, _stage_copy
from .bridge import connect


class ProjectSession(KeyedEditor):
    """Single-caller context. One connection and at most one pending transaction."""
    _store: _Store

    def __init__(self, connection, project_id, writable):
        super().__init__({})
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
        self._store, self._records, self._editor = store, data, editor

    def _check(self, edit=False):
        if self._closed:
            raise SessionError("Project session is closed")
        if edit and not self._writable:
            raise PermissionError("Supply an output filename or choose in_place=True to enable changes")
        if self._editor and self._editor._failed:
            raise SessionError("Failed write. Roll back or discard this session.")

    def _read(self):
        self._check()
        return self._records

    def _writer(self):
        self._check(edit=True)
        return self._editor

    def refresh(self):
        """Read the project again through the same connection, checking pending edits."""
        self._check()
        actual = _Store(self._conn, self._project_id).records()
        if actual != self._records:
            raise SessionError("Database read-back differs from the project session")
        return actual

    def update(self, kind, record_id, *, expected=None, **fields):
        self._writer().update(kind, record_id, expected=expected, **fields)

    def add(self, kind, parent_id=None, **fields):
        return self._writer().add(kind, parent_id, **fields)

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
                raise SessionError(f"Counter verification failed for {name}")

    def commit(self):
        """Commit to the open file and check the saved data on the same connection."""
        self._check(edit=True)
        if not self._store.pending:
            return
        # Check links and counters before the irreversible commit as well as after.
        assert self._editor is not None
        expected = self._records
        counters = self._editor._counters.copy()
        check = _Store(self._conn, self._project_id)
        try:
            if check.records() != expected:
                raise SessionError("Database read-back differs from the project session")
            Editor(check, self._project_id, self.user_id, expected)
            self._verify_counters(check, counters)
        except Exception:
            # A caught verification failure must not be retried on context exit.
            self._editor._failed = True
            raise
        try:
            self._conn.request("commit")
        except Exception as exc:
            self._closed = True
            raise CommitUnknownError(f"Commit outcome unknown. Check the file before retrying. {exc}") from exc
        self._store.pending = False
        try:
            self._reload()
            if self._records != expected:
                raise SessionError("Committed project differs from requested changes")
            self._verify_counters(self._store, counters)
        except Exception as exc:
            self._closed = True
            raise CommitVerificationError(f"Commit completed but verification failed. {exc}") from exc
        self._saved = True

    def rollback(self):
        """Discard pending changes and keep earlier commits."""
        if self._closed or not self._writable:
            raise SessionError("No writable session")
        # The old cache is unsafe if either the acknowledgement or reload fails.
        self._closed = True
        if self._store.pending:
            self._conn.request("rollback")
            self._store.pending = False
        self._reload()
        self._closed = False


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


def discover(source):
    """Preflight the same project guards used by a writable session, without writes."""
    result = []
    with _working_file(source, None, False) as path, connect(path, 0, False) as connection:
        for access in connection.request("projects")["projects"]:
            project_id = _positive(access["id"])
            connection.request("selectProject", id=project_id)
            store = _Store(connection, project_id)
            row = _one(store, "rsProject", "ProjectID", project_id)
            if row["IsDeleted"]:
                continue
            reason = None
            if not access["editable"] or not os.access(source, os.W_OK):
                reason = "No edit permission or read-only file"
            else:
                try:
                    Editor(store, project_id, connection.user_id, store.records())
                except (ValueError, LookupError) as exc:
                    reason = str(exc)
            result.append(dict(id=project_id, name=row["Nm"], editable=reason is None,
                               reason=reason))
    return result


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
                    if project._closed:
                        raise SessionError("Project session closed after a transaction failure")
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
