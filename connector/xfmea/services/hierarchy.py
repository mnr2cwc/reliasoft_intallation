"""Ordering and dependency checks for the closed XFMEA 2023 Standard sample."""

from ..exceptions import ValidationError

# All incoming Jet relationships on the five editable tables, including ones
# that Jet would silently cascade. Also cover the analysis source item.
_INCOMING = {
    "item": (
        ("fmHierarchy", "ParentID"), ("fmAnalysis", "SourceHID"),
        ("fmRBIPRDComponent", "PRDID"),
        *((table, "HID") for table in (
            "fmHierarchyAnalysis", "fmHierarchyImage", "fmHierarchyMetric",
            "fmHierarchyRBIDFResponse", "fmHierarchyRBIProp", "fmHierarchyUser",
            "fmHierarchyAttachment", "fmRBIModel", "fmItemDiagram")),
    ),
    "function": (("fmFailure", "FunctionID"), ("fmFunctionAttachment", "FunctionID")),
    "failure": tuple((table, "FailureID") for table in (
        "fmEffect", "fmCause", "fmFailureAttachment", "fmFailureDiagram")),
    "effect": tuple((table, "EffectID") for table in (
        "fmCause", "fmEffectAttachment", "fmEffectDiagram", "fmFec", "fmEffectGrouped")),
    "cause": tuple((table, "CauseID") for table in (
        "fmEffect", "fmActionRelation", "fmControlRelation", "fmCauseAttachment",
        "fmTaskQuestionAnswer", "fmCauseCTaskSimResult", "fmCauseTaskSimResult")),
}

# Some references also store the analysis or the top-level item. Reject
# ambiguous generic IDs even when they might belong to another record type.
_SHARED = (
    ("fmRecordSource", "SourceRecordID"), ("rsDependency", "AffectedID"),
    ("rsDependency", "ResourceID"), ("bsBlockStructure", "FMEASourceRecordID"),
    ("rsFolio", "FMEASourceRecordID"),
    *((table, "RecordID") for table in (
        "fmAnalyticalResults", "fmSimulationResults", "fmRecordSource", "fmDelete",
        "rsFMRASync", "rsOptRep", "rsPlotFolioDataSource", "rsProfileDataSource",
        "rsRecordAlert", "rsRecordValue", "rsSEPPublish")),
)
_LINKS = {
    "item": (
        ("fmRecordSource", "HID"), ("fmRecordSource", "SourceHID"),
        ("bsBlockStructure", "FMEASourceRecordHID"), ("rsFolio", "FMEASourceRecordHID"),
        ("fmHierarchy", "TLHID"),
        *((table, column) for table in ("fmAnalyticalResults", "fmSimulationResults")
          for column in ("HID", "TLHID")),
    ),
    "cause": tuple((table, "CauseID") for table in (
        "fmActionRelation", "fmControlRelation", "fmCauseCTaskSimResult", "fmCauseTaskSimResult")),
}
_EXTERNAL_FIELDS = {
    "item": ("TLHID", "FracasHID", "RBIEID", "RBICID"),
    "failure": ("FracasFailureID",),
    "cause": ("FracasCauseID", "MirrorGroupID"),
}


def blockers(store, tables, records, *, deleting):
    """Group IDs by reference column so moving a branch scans each link once."""
    groups: dict[str, set[int]] = {}
    for row in records:
        groups.setdefault(row["kind"], set()).add(row["id"])
    checks: dict[tuple[str, str], set[int]] = {}
    problems: list[str] = []
    for kind, ids in groups.items():
        fields = _EXTERNAL_FIELDS.get(kind, ())
        if fields:
            table, key, *_ = tables[kind]
            for raw in store.getTable(table):
                if raw.get(key) in ids:
                    problems.extend(name for name in fields if raw.get(name))
        links = _SHARED + _LINKS.get(kind, ())
        if deleting:
            links += _INCOMING[kind]
        for link in links:
            checks.setdefault(link, set()).update(ids)
    for (table, column), ids in checks.items():
        if store.references(table, column, ids):
            problems.append(f"{table}.{column}")
    return problems


def placement(rows, pk, parent_id, position, *, removing=False):
    """Plan contiguous one-based positions only in the affected sibling lists."""
    source = rows[pk]["parent_id"]

    def siblings(parent):
        return [r["id"] for r in sorted(
            (r for r in rows.values() if r["parent_id"] == parent and r["id"] != pk),
            key=lambda r: (r["position"] or 0, r["id"]))]

    changes = {}

    def number(ids):
        for index, other in enumerate(ids, 1):
            if rows[other]["position"] != index:
                changes[other] = {"position": index}

    if removing or source != parent_id:
        number(siblings(source))
    if not removing:
        dest = siblings(parent_id)
        if position is None:
            if source == parent_id:
                return {}
            position = len(dest) + 1
        if type(position) is not int or not 1 <= position <= len(dest) + 1:
            raise ValidationError(f"Choose a position from 1 through {len(dest) + 1}")
        dest.insert(position - 1, pk)
        number(dest)
        if source != parent_id:
            changes.setdefault(pk, {})["parent_id"] = parent_id
    return changes
