"""Backend selection and copy lifecycle for the dictionary and typed interfaces."""
from contextlib import closing, contextmanager, suppress
from copy import deepcopy
import sys

from xfmea_jet import open_jet
from xfmea_standard import snapshot
from xfmea_write import _one, _stage_copy
from ..services.editor import Editor
from ..services.schema import _positive
from .offline import _JetStore, _project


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
