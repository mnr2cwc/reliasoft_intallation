"""Backward-compatible dictionary API. Use xfmea for typed records."""
from xfmea.backends import edit_project_copy, list_projects, open_project, read_project
from xfmea.services.editor import Editor, KeyedEditor
from xfmea.services.schema import _DEFAULTS, _FIELDS, _SCALES, _TABLES
from xfmea.services.view import ProjectView, _children_index

__all__ = [
    "edit_project_copy", "list_projects", "open_project", "read_project",
    "ProjectView", "Editor", "KeyedEditor",
]
