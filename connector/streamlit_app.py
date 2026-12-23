"""Local Streamlit sample. Run with python -m streamlit run streamlit_app.py."""
from collections import defaultdict
from html import escape
import os
from pathlib import Path
import re
import sys

import streamlit as st
import xfmea
from connector_checks import Source, checklist, load_snapshot, run_checks
from ui_style import TYPES, icon, stats, status_table, stylesheet, tile

SAMPLE = Path(__file__).resolve().parents[1] / "RSDatabase1-Phase3.rsr23"
WINDOWS = sys.platform == "win32"
PARENT = {"item": "item", "function": "item", "failure": "function",
          "effect": "failure", "cause": "effect"}
state = st.session_state


def label(row):
    return row.get("name") or row.get("description") or "Untitled"


def set_source(source):
    snapshot = load_snapshot(source)
    rows = snapshot.project.records()
    children = defaultdict(list)
    for kind in TYPES:
        for pk, row in sorted(rows[kind].items(), key=lambda pair: (pair[1]["position"] or 0, pair[0])):
            parent = (PARENT[kind], row["parent_id"]) if row["parent_id"] is not None else None
            children[parent].append((kind, pk))
    roots = children[None]
    selected = roots[0] if roots else None
    collapsed = set()
    if (source.path == SAMPLE and source.project_id == 1 and ("item", 2) in roots
            and 4 in rows["item"]):
        selected = ("item", 4)
        collapsed = set(roots) - {("item", 2)}
    state.update(snapshot=snapshot, rows=rows, branches=dict(children), selected=selected,
                 collapsed=collapsed, report=None, load_error=None, limit=80, query="")


def reload_source(source):
    try:
        set_source(source)
    except Exception as exc:
        state.update(snapshot=None, report=None, load_error=str(exc), retry=source)


def connection_form():
    current = state.snapshot.source if state.snapshot else state.retry
    st.caption("Choose a closed Standard FMEA test file on this computer.")
    path = st.text_input("Database path", str(current.path), key="source_path")
    path = Path(path.strip().strip('"')).expanduser()
    if WINDOWS:
        st.caption("ReliaSoft 2023 installation")
        st.code(os.environ.get("XFMEA_API_DIR") or "Automatic · Windows Program Files", language=None)
        st.caption("For a custom folder, set XFMEA_API_DIR before starting Streamlit.")
        if st.button("List accessible projects", icon=":material/list:"):
            try:
                state.discovery = (str(path), xfmea.list_projects(path))
            except Exception as exc:
                state.discovery = None
                st.error(str(exc))
    results = state.get("discovery")
    if results and results[0] == str(path) and results[1]:
        options = {p["id"]: p for p in results[1]}
        project_id = st.selectbox("Project", list(options),
                                  format_func=lambda i: f"{i} · {options[i]['name']}")
        if not options[project_id]["editable"]:
            st.warning(options[project_id]["reason"] or "Project is read-only.")
    else:
        if results and results[0] == str(path):
            st.warning("No accessible projects found.")
        project_id = st.number_input("Project ID", min_value=1, value=current.project_id, step=1)
    user = 1
    if not WINDOWS:
        user = st.number_input("Offline test user ID", min_value=1, value=current.user_id, step=1,
                               help="Used only for edits on temporary copies. The sample uses ID 1.")
    if st.button("Load project", icon=":material/folder_open:", type="primary", width="stretch"):
        try:
            with st.spinner("Reading project…"):
                set_source(Source(path.resolve(strict=True), project_id, user))
        except Exception as exc:
            st.error(str(exc))
        else:
            st.rerun()


@st.dialog("Open database")
def connection_dialog():
    connection_form()


def toggle(key):
    state.collapsed = state.collapsed ^ {key}


def select_record(key):
    state.selected = key


def tree_rows(query):
    branches = state.branches
    stack = [(key, 0) for key in reversed(branches[None])]
    while stack:
        key, depth = stack.pop()
        kind, pk = key
        row = state.rows[kind][pk]
        if not query or query in " ".join(
                [kind, str(pk), label(row), row.get("part_number") or "", row.get("description") or ""]
        ).casefold():
            yield key, 0 if query else min(depth, 9)
        if query or key not in state.collapsed:
            stack.extend((child, depth + 1) for child in reversed(branches.get(key, [])))


def render_tree():
    with st.container(key="explorer"):
        with st.container(horizontal=True, vertical_alignment="center", gap="xxsmall"):
            st.html(f'<div class="section-name">{icon("tree")}Hierarchy</div>')
            if st.button("", icon=":material/unfold_more:", help="Expand all", type="tertiary"):
                state.collapsed = set()
            if st.button("", icon=":material/unfold_less:", help="Collapse all", type="tertiary"):
                state.collapsed = set(state.branches)
        query = st.text_input("Search records", placeholder="Search records", icon=":material/search:",
                              key="query", label_visibility="collapsed").strip().casefold()
        visible = list(tree_rows(query))
        if not visible:
            st.caption("No matches. Try a name, part number or record type." if query
                       else "This project has no items.")
        with st.container(key="tree", gap=None):
            for (kind, pk), depth in visible[:state.limit]:
                key = kind, pk
                row = state.rows[kind][pk]
                uid = f"{kind}_{pk}"
                selected = "selected" if key == state.selected else "normal"
                branch = bool(state.branches.get(key)) and not query
                with st.container(key=f"branch_{selected}_{depth}_{uid}", horizontal=True,
                                  vertical_alignment="center", gap=None):
                    if branch:
                        closed = key in state.collapsed
                        symbol = "keyboard_arrow_right" if closed else "keyboard_arrow_down"
                        st.button("", icon=f":material/{symbol}:", key="toggle_" + uid,
                                  type="tertiary", help="Expand" if closed else "Collapse",
                                  on_click=toggle, args=(key,))
                    title = " ".join(label(row).split())
                    text = title[:65] + ("…" if len(title) > 65 else "")
                    text = re.sub(r"([\\`*_{}\[\]()<>#|$!~:])", r"\\\1", text)
                    st.button(text, key="record_" + uid + ("" if branch else "_leaf"),
                              type="tertiary", help=f"{kind.title()} #{pk}", width="stretch",
                              on_click=select_record, args=(key,))
        if len(visible) > state.limit and st.button(f"Show more · {len(visible) - state.limit} remaining"):
            state.limit += 80
            st.rerun()


def render_details():
    with st.container(key="inspector"):
        if not state.selected:
            st.caption("Select a record to inspect its fields.")
            return
        kind, pk = state.selected
        row = state.rows[kind][pk]
        parent_id = row["parent_id"]
        parent = label(state.rows[PARENT[kind]][parent_id]) if parent_id is not None else "Root"
        with st.container(horizontal=True, vertical_alignment="center"):
            st.html(f'<div class="flex">{tile(kind)}<div><div class="name">{escape(label(row))}</div>'
                    f'<div class="crumb">{kind.title()} &nbsp; · &nbsp; ID {pk}</div></div></div>')
            with st.popover("All fields", icon=":material/data_object:"):
                st.json(row)
        if kind == "item":
            props = [("Part number", row["part_number"]), ("Parent", parent), ("Level", row["level"]),
                     ("Position", row["position"]), ("Version", row["version"]), ("Supplier", row["supplier"])]
        else:
            props = [("Parent", parent), ("Analysis ID", row["analysis_id"]), ("Position", row["position"])]
            extra = {"function": ["requirement", "short_description", "comments"],
                     "failure": ["mechanism", "short_description", "comments"],
                     "effect": ["severity", "revised_severity", "comments"],
                     "cause": ["occurrence", "detection", "failure_id"]}
            props.extend((k.replace("_", " ").capitalize().replace(" id", " ID"), row[k]) for k in extra[kind])
        values = "".join(f'<div><div class="field-label">{name}</div><div class="field-value">'
                         f'{escape(str(value)) if value not in ("", None) else "—"}</div></div>'
                         for name, value in props)
        st.html(f'<div class="properties">{values}</div>')


def render_checks():
    source = state.snapshot.source
    with st.container(key="validation"):
        with st.container(horizontal=True, vertical_alignment="center"):
            st.html(f'<div class="section-name">{icon("checklist", 20)}Connector checks</div>')
            run = st.button("Run checks", icon=":material/play_arrow:", type="primary")
        st.html('<div class="note">Edits run on temporary copies. The source stays read-only.</div>')
        area = st.empty()
        if run:
            state.report = None
            try:
                state.report = run_checks(state.snapshot, lambda checks: area.html(status_table(checks)))
            finally:
                # Streamlit creates a new script thread per interaction. Release the
                # offline writer's attachment before that thread exits.
                if not WINDOWS and "jpype" in sys.modules:
                    import jpype
                    if jpype.isJVMStarted():
                        jpype.java.lang.Thread.detach()
        area.html(status_table(state.report or checklist(source)))
        if state.report:
            errors = [r for r in state.report if r.state == "Failed"]
            for error in errors:
                st.error(error.title)
                st.text(error.detail)
            title = "Check details" if errors else "All 6 checks passed · View results"
            with st.expander(title, expanded=bool(errors)):
                for result in state.report:
                    st.write(f"**{result.title}** · {result.state}")
                    st.text(result.detail if result.state != "Skipped" else "Stopped after an earlier failure.")


def main():
    st.set_page_config(page_title="XFMEA Connector", page_icon=":material/layers:", layout="wide")
    st.html(stylesheet() + "<style>" + "".join(
        f'.st-key-tree [class*="st-key-branch_{flag}_{i}_"]{{--indent:{18*i}px}}'
        for flag in ("selected", "normal") for i in range(10)) + "</style>")
    with st.container(key="top", horizontal=True, vertical_alignment="center"):
        st.html(f'<div class="brand"><span class="mark">{icon("logo", 23)}</span>'
                'XFMEA Connector <span class="year">2023</span></div>')
        mode = "Windows RSDB" if WINDOWS else "Offline mode"
        st.html(f'<div class="mode"><span class="dot"></span>{mode}<span class="sep"></span>'
                f'<span class="mode source-lock">{icon("lock", 15)}Read-only source</span></div>',
                width="content")
    if "snapshot" not in state:
        with st.spinner("Reading sample project…"):
            reload_source(Source(SAMPLE, 1))
    if not state.snapshot:
        st.subheader("Connect to a test project")
        st.error(state.load_error)
        connection_form()
        return
    source = state.snapshot.source
    with st.container(horizontal=True, vertical_alignment="center", gap="small"):
        st.html('<div class="head">Project explorer</div>'
                f'<div class="meta">{icon("database", 16)}{escape(source.path.name)}'
                f'<i>·</i> Project {source.project_id}<i>·</i> {sum(map(len, state.rows.values()))} records</div>')
        st.button("", icon=":material/refresh:", help="Reload project", on_click=reload_source,
                  args=(source,))
        if st.button("Open database", icon=":material/folder_open:"):
            connection_dialog()
    st.html(stats({k: len(v) for k, v in state.rows.items()}))
    left, right = st.columns([0.42, 0.58], gap="medium")
    with left:
        render_tree()
    with right:
        render_details()
        render_checks()


if __name__ == "__main__":
    main()
