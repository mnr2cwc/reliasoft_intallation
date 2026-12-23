"""Database columns, defaults and record assembly shared by both stores."""
from xfmea_standard import _USER_TEXT
from ..exceptions import ValidationError

# Public record type -> Jet table, primary key, parent type, parent column.
_TABLES = {
    "item": ("fmHierarchy", "HID", None, "ParentID"),
    "function": ("fmFunction", "FunctionID", "item", "AnalysisID"),
    "failure": ("fmFailure", "FailureID", "function", "FunctionID"),
    "effect": ("fmEffect", "EffectID", "failure", "FailureID"),
    "cause": ("fmCause", "CauseID", "effect", "EffectID"),
}
_FIELDS = {
    "item": dict(name="Nm", part_number="Nr", version="Ver", supplier="Supplier"),
    "function": dict(requirement="Req"),
    "failure": dict(mechanism="Mechanism"),
    "effect": dict(severity="SevInit", revised_severity="SevRev",
                   local_description="LocalDsc", next_description="NextDsc"),
    "cause": dict(occurrence="OccInit", detection="DetInit",
                  revised_occurrence="OccRev", revised_detection="DetRev"),
}
for _kind, _fields in _FIELDS.items():
    _fields.update(description="Dsc", comments="Comments")
    if _kind != "item":
        _fields["short_description"] = "ShortDsc"
    _fields.update(_USER_TEXT)

_ALL_PARENTS = object()
_LIMITS = dict(name=100, part_number=75, version=50, supplier=100,
               mechanism=255, short_description=50)
_SCALES = dict(severity=1, occurrence=2, detection=3)


def _positive(value):
    if type(value) is not int or value < 1:
        raise ValidationError("Expected a positive integer ID")
    return value


def _assemble(project_id, analysis_rows, ordered_rows):
    analyses = {r["AnalysisID"]: r["SourceHID"] for r in analysis_rows
                if r["ProjectID"] == project_id and r["AnalysisType"] == 2}
    result: dict[str, dict[int, dict]] = {}
    for kind, (table, key, parent_kind, foreign) in _TABLES.items():
        records = result[kind] = {}
        for r in ordered_rows(table, key):
            if kind == "item":
                if r["ProjectID"] != project_id:
                    continue
            elif r["AnalysisID"] not in analyses:
                continue
            entry = {name: r[col] for name, col in _FIELDS[kind].items()}
            entry.update(id=r[key], position=r["Indx"], parent_id=r[foreign])
            if kind == "item":
                entry["level"] = r["Lvl"]
            else:
                entry["analysis_id"] = r["AnalysisID"]
                if kind == "function":
                    entry["parent_id"] = analyses[r["AnalysisID"]]
                if kind == "cause":
                    entry["failure_id"] = r["FailureID"]
                assert parent_kind is not None
                ancestor = result[parent_kind].get(entry["parent_id"])
                if (not ancestor or ancestor.get("analysis_id", r["AnalysisID"]) != r["AnalysisID"]
                        or (kind == "cause" and ancestor["parent_id"] != r["FailureID"])):
                    raise ValidationError(f"Inconsistent parent for {kind} {r[key]}")
            if r[key] in records:
                raise ValidationError(f"Duplicate {kind} ID")
            records[r[key]] = entry
    # Strictly increasing levels also rule out cycles, regardless of row order.
    for item in result["item"].values():
        parent_id = item["parent_id"]
        parent = result["item"].get(parent_id)
        if parent_id is not None and not parent:
            raise ValidationError(f"Missing parent in this project for item {item['id']}")
        if (type(item["level"]) is not int or item["level"] < 1
                or item["level"] - 1 != (parent["level"] if parent else 0)):
            raise ValidationError(f"Inconsistent hierarchy level for item {item['id']}")
    return result


# Explicit defaults observed on the blank records in RSDatabase1.
_RELIABILITY = dict(ReliabilityTypeID=2, RamoID=0, TargetReliability=.99, TargetAvailability=.99)
_DEFAULTS = {
    "item": dict(_RELIABILITY, FracasHID=0, TypeID=0, RBIEID=0, RBICID=0,
                 QPS=1, QPNHLA=1, CurrentAge=0, CurrentAgeUnitID=2, DutyCycle=1,
                 MaintenanceGroupID=0, AutoLockedUserID=0, OperTime=100, OperTimeUnitID=2,
                 SimNr=1000, SimUseSeed=True, SimSeedNr=1, SimThreadsNr=2, SecurityModeID=1,
                 CategoryID=0, Qty=1, SimExcludeCM=False, SimExcludeInsp=False,
                 SimExcludePM=False, SimExcludeOC=False),
    "function": _RELIABILITY,
    "failure": dict(_RELIABILITY, FracasFailureID=0, PLModelID=0, Undetectable=False,
                    LastDefinedRamoID=0),
    "effect": dict(IsGrouped=False),
    "cause": dict(_RELIABILITY, FracasCauseID=0, ReliabilityTypeID=1, LastDefinedRamoID=0,
                  MirrorGroupID=0),
}
