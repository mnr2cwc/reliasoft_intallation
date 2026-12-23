"""Presentation helpers for the Streamlit sample. All SVG paths are local."""
from html import escape
from urllib.parse import quote

TYPES = {
    "item": ("Items", "#2863db", "#eaf1ff", "M12 2 3 7v10l9 5 9-5V7z M3 7l9 5 9-5 M12 12v10 M7.5 4.5l9 5"),
    "function": ("Functions", "#008779", "#def6f1", "M2 12h5l3-9 4 18 3-9h5"),
    "failure": ("Failures", "#cb660f", "#fff0db", "M10.3 4a2 2 0 0 1 3.4 0l8 14a2 2 0 0 1-1.7 3H4a2 2 0 0 1-1.7-3z M12 9v4 M12 17h.01"),
    "effect": ("Effects", "#7951cd", "#f0ebff", "M13 2 4 14h7l-1 8 10-13h-8z"),
    "cause": ("Causes", "#d24661", "#ffeaf0", "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0 M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0 M12 12h.01"),
}
ICONS = {
    "logo": "M12 2 2 7l10 5 10-5z M2 12l10 5 10-5 M2 17l10 5 10-5",
    "database": "M4 5a8 3 0 1 0 16 0 8 3 0 1 0-16 0v14a8 3 0 0 0 16 0V5 M4 12a8 3 0 0 0 16 0",
    "lock": "M5 10h14v11H5z M8 10V7a4 4 0 0 1 8 0v3 M12 15v1",
    "pass": "M4 12l5 5L20 6",
    "fail": "M6 6l12 12 M18 6 6 18",
    "tree": "M3 3h6v6H3z M15 15h6v6h-6z M6 9v7q0 2 2 2h7",
    "checklist": "M3 5l2 2 3-4 M11 6h10 M3 12l2 2 3-4 M11 13h10 M3 19l2 2 3-4 M11 20h10",
}


def svg(name: str, size: int = 18, color: str = "currentColor") -> str:
    path = TYPES[name][3] if name in TYPES else ICONS[name]
    return (f'<svg xmlns="http://www.w3.org/2000/svg" aria-hidden="true" width="{size}" height="{size}" viewBox="0 0 24 24" '
            f'fill="none" stroke="{color}" stroke-width="1.9" stroke-linecap="round" '
            f'stroke-linejoin="round"><path d="{path}"/></svg>')


def icon(name: str, size: int = 18, color: str = "currentColor") -> str:
    url = quote(svg(name, size))
    return (f'<span aria-hidden="true" style="display:inline-block;flex-shrink:0;width:{size}px;'
            f'height:{size}px;background:{color};mask:url(data:image/svg+xml,{url}) center/contain no-repeat"></span>')


def tile(kind: str) -> str:
    _, color, bg, _ = TYPES[kind]
    return f'<span class="tile" style="background:{bg}">{icon(kind, 22, color)}</span>'


def stats(counts: dict[str, int]) -> str:
    return '<div class="stats">' + "".join(
        f'<div class="metric">{tile(k)}<div><div class="caption">{v[0]}</div>'
        f'<strong>{counts[k]:,}</strong></div></div>' for k, v in TYPES.items()) + '</div>'


def status_table(checks) -> str:
    rows = []
    for check in checks:
        state = check.state
        mark = {"Passed": icon("pass", 14), "Failed": icon("fail", 14)}.get(state, "")
        rows.append(f'<div class="check {state}"><span class="indicator">{mark}</span>'
                    f'<span>{escape(check.title)}</span><b>{state}</b></div>')
    return '<div class="checks">' + "".join(rows) + '</div>'


def stylesheet() -> str:
    rules = []
    for kind, (_, color, _, _) in TYPES.items():
        url = quote(svg(kind, 18, color))
        rules.append(f'.st-key-tree [class*="st-key-record_{kind}_"] button::before'
                     f'{{background-image:url("data:image/svg+xml,{url}")}}')
    return "<style>" + CSS + "\n".join(rules) + "</style>"


CSS = """
:root {--ink:#17263e;--muted:#586a83;--line:#dfe5ee;--blue:#255bd5}
.stApp {background:#f5f7fb;color:var(--ink);font-family:"Source Sans 3",Inter,system-ui,sans-serif}
header[data-testid="stHeader"],[data-testid="stToolbar"],[data-testid="stDecoration"] {display:none}
.stMainBlockContainer {padding:0 3rem 2.6rem;max-width:1360px}
[data-testid="stVerticalBlock"] {gap:16px}
.st-key-top {background:white;border-bottom:1px solid var(--line);padding:14px 0;
box-shadow:0 0 0 100vmax white;clip-path:inset(0 -100vmax);margin-bottom:6px}
.brand,.mode,.flex,.meta,.metric,.tile,.indicator,.check,.head,.crumb,.section-name {display:flex;align-items:center}
.brand {gap:10px;font-size:20px;letter-spacing:-.65px;font-weight:700;white-space:nowrap}
.mark,.tile,.indicator {display:inline-flex;justify-content:center;align-items:center;flex-shrink:0}
.mark {background:var(--blue);color:#fff;border-radius:10px;width:36px;height:36px}
.year {font-size:12px;font-weight:600;color:#4f6384;letter-spacing:.2px;border-radius:5px;
padding:2px 7px;background:#eff3fa}
.mode {font-size:14px;color:var(--muted);gap:8px;white-space:nowrap}
.mode .dot {width:8px;height:8px;border-radius:50%;background:#159975}
.mode .sep {background:var(--line);height:18px;width:1px;margin:0 9px}
.head {font-size:30px;font-weight:700;letter-spacing:-1px;line-height:1.23}
.meta {font-size:14px;color:var(--muted);gap:7px;margin-top:5px;overflow-wrap:anywhere;flex-wrap:wrap}
.meta i {font-style:normal;color:#a4b0c2;margin:0 4px}
.stApp button[kind="secondary"],.stApp button[kind="primary"] {
border-radius:8px;font-weight:600;border:1px solid #d5deea;min-height:39px;color:#2f415b;background:white;
box-shadow:0 1px 2px #20355308;padding:7px 13px}
.stApp button[kind="primary"] {background:var(--blue);border-color:var(--blue);color:white}
.stApp button[kind="primary"]:hover {background:#1749b8}
.stApp button[kind="secondary"]:hover {border-color:#aabddd;background:#f3f6fa;color:var(--blue)}
.stApp button p {font-size:14px;font-weight:600}
.stats {display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:14px;margin:3px 0 2px}
.metric,.st-key-explorer,.st-key-inspector,.st-key-validation {background:white;border:1px solid var(--line);
box-shadow:0 2px 3px #112c4d04;border-radius:13px}
.metric {padding:15px 19px;gap:14px}
.metric .caption,.field-label {font-size:13px;line-height:1.45;color:var(--muted);font-weight:500}
.metric strong {display:block;font-size:25px;letter-spacing:-.6px;line-height:1.17}
.tile {width:42px;height:42px;border-radius:11px}
.st-key-explorer,.st-key-inspector,.st-key-validation {padding:19px 22px;gap:12px}
.section-name {font-size:18px;font-weight:650;letter-spacing:-.35px;gap:9px}
.section-name svg {color:#516580}
.st-key-explorer [data-baseweb="input"] {background:#f8fafc;border:1px solid #dfe5ee;border-radius:8px}
.st-key-explorer input {font-size:14px}
.st-key-explorer button[kind="tertiary"],.st-key-tree button[kind] {min-height:30px;padding:2px 5px;color:#536985}
.st-key-explorer button[kind="tertiary"]:hover {background:#eff4fb;color:var(--blue)}
.st-key-tree [data-testid="stVerticalBlock"],.st-key-tree {gap:2px}
.st-key-tree [class*="st-key-branch_"] {align-items:center;gap:0;flex-wrap:nowrap;border-radius:7px;min-height:38px}
.st-key-tree [class*="st-key-branch_"]:hover {background:#f6f8fc}
.st-key-tree [class*="st-key-branch_selected"] {background:#eaf1ff!important}
.st-key-tree [class*="st-key-record_"] button[kind] {
justify-content:flex-start;background:transparent;border:none;box-shadow:none;padding:5px 4px;gap:9px;
text-align:left;width:100%;color:#293b53;min-height:36px}
.st-key-tree [class*="st-key-record_"] button p {font-size:14px;font-weight:500;overflow-wrap:anywhere}
.st-key-tree [class*="st-key-branch_selected"] [class*="st-key-record_"] button p {color:#194fc6;font-weight:650}
.st-key-tree [class*="st-key-record_"] button::before {
content:"";width:18px;height:18px;flex:0 0 18px;background-repeat:no-repeat}
.st-key-tree [class*="st-key-toggle_"] button {padding:2px;width:25px;min-height:28px}
.st-key-tree button [data-testid="stIconMaterial"] {font-size:18px}
.st-key-tree button[kind]:focus-visible {outline:2px solid #4474c9}
.st-key-tree [class*="st-key-branch_"] {padding-left:var(--indent);
background-image:repeating-linear-gradient(to right,transparent 0px,transparent 12px,#e2e8f0 12px,#e2e8f0 13px,transparent 13px,transparent 18px);
background-size:var(--indent) 100%;background-repeat:no-repeat}
.st-key-tree [class*="st-key-record_"][class*="_leaf"] {margin-left:25px}
.st-key-tree [class*="st-key-record_"] button>div {justify-content:flex-start!important}
.st-key-tree [class*="st-key-record_"] button p {white-space:normal}
.st-key-tree [class*="st-key-record_"] {min-width:0}
.flex {gap:12px}.name {font-size:21px;line-height:1.35;letter-spacing:-.5px;font-weight:650;overflow-wrap:anywhere}
.crumb {font-size:13px;color:var(--muted);gap:6px;flex-wrap:wrap;overflow-wrap:anywhere;margin-top:2px}
.properties {display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:13px 18px;
padding:15px 0 1px;border-top:1px solid #e7ebf2;margin-top:4px}
.field-value {font-size:15px;font-weight:550;overflow-wrap:anywhere}
.check {gap:11px;border-bottom:1px solid #edf0f5;padding:8px 0;font-size:14px;color:#30435c}
.check:last-child {border-bottom:none;padding-bottom:0}
.indicator {height:17px;width:17px;border:1.5px solid #c5cfdd;border-radius:50%;color:#fff}
.check b {margin-left:auto;color:#6c7c93;font-size:12px;font-weight:500}
.Passed b {color:#06825e}.Passed .indicator {background:#0c9672;border-color:transparent}
.Failed b {color:#bd364c}.Failed .indicator {background:#c6374e;border-color:transparent}
.Running b {color:#2258cf}.Running .indicator {border:4px solid #3875e8}
.note {font-size:13px;color:var(--muted);line-height:1.45}
@media(max-width:900px){
.stMainBlockContainer {padding:0 1.1rem 2rem}.metric {gap:8px;padding:12px}.metric .tile{width:33px;height:33px}
.st-key-explorer,.st-key-inspector,.st-key-validation{padding:15px}.stats{gap:7px}
.properties{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:680px){
.stats {grid-template-columns:repeat(5,1fr)}.metric {display:block;text-align:center;padding:8px 0}
.metric .caption {font-size:11px}.metric strong {font-size:20px}.metric .tile{display:none}
.mode .sep,.mode .source-lock,.year {display:none}.head{font-size:25px}.brand{font-size:17px}
.st-key-top{padding:10px 0}.mode{font-size:12px}.meta{font-size:13px}.st-key-tree button p{font-size:13px!important}}
"""
