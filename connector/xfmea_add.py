"""Append one effect to an effects-before-causes failure in an offline test copy."""
import argparse
from contextlib import closing
from pathlib import Path

from xfmea_jet import open_jet
from xfmea_standard import snapshot, read_failure
from xfmea_write import _check_context, _check_text, _one, _working_copy


def _insert(db, record, description, user_id):
    import jpype as j

    project = record["project"]
    failure_id = record["failure"]["failure_id"]
    # Match XFMEA nulls for CauseID and unrated severity instead of Jet default zeros.
    db.setEvaluateExpressions(False)
    _check_context(db, project["project_id"], record)
    _one(db, "rsUser", "UserID", user_id)
    failure = _one(db, "fmFailure", "FailureID", failure_id)
    if failure.get("AnalysisID") != record["analysis_id"]:
        raise ValueError("Analysis mismatch")
    counter = _one(db, "rsNextID", "TableNm", "fmEffect")
    table = db.getTable("fmEffect")
    last = int(counter.get("ID"))
    if not 0 <= last < 2147483647 or any(r.get("EffectID") > last for r in table):
        raise ValueError("Invalid effect ID counter")
    effect_id = last + 1
    position = max((e["position"] for e in record["effects"]), default=0) + 1
    for name in ("fmEffectGrouped", "fmCause"):
        if any(row.get("EffectID") == effect_id for row in db.getTable(name)):
            raise ValueError(f"New ID already referenced by {name}")
    now = j.java.time.LocalDateTime.now(j.java.time.ZoneOffset.UTC).withNano(0)
    row = j.java.util.HashMap()
    for key, value in {
        "EffectID": effect_id, "FailureID": failure_id, "AnalysisID": record["analysis_id"],
        "Indx": position, "CreatedByID": user_id, "LastUpdatedByID": user_id,
    }.items():
        row.put(key, j.JInt(value))
    row.put("StatusFlag", j.JByte(0))
    row.put("IsGrouped", j.JBoolean(False))
    row.put("Dsc", description)
    row.put("ShortDsc", description)
    row.put("CreatedDate", now)
    row.put("LastUpdated", now)
    table.addRowFromMap(row)
    counter.put("ID", j.JInt(effect_id))
    db.getTable("rsNextID").updateRow(counter)
    return effect_id, position


def add_effect_copy(source, output, *, project_id, failure_id, description, user_id):
    """Create a distinct file and return the newly allocated effect ID."""
    _check_text(description)
    if type(user_id) is not int or user_id <= 0:
        raise ValueError("An existing positive test user ID is required")
    with _working_copy(source, output, project_id, failure_id) as (staged, record):
        if record["project"]["structure_id"] != 1 or any(
                e["grouped"] or e["entries"] or e["cause_id"] for e in record["effects"]):
            raise ValueError("Only ungrouped effects-before-causes test projects are supported")
        if any(e["description"] == description for e in record["effects"]):
            raise ValueError("Effect description already present on this failure")
        with closing(open_jet(staged, readonly=False)) as db:
            effect_id, position = _insert(db, record, description, user_id)
        with closing(open_jet(staged, readonly=True)) as db:
            counter = _one(db, "rsNextID", "TableNm", "fmEffect")
            row = _one(db, "fmEffect", "EffectID", effect_id)
            if counter.get("ID") != effect_id or row.get("Dsc") != description:
                raise RuntimeError("Jet insert verification failed")
        with snapshot(staged) as conn:
            saved = read_failure(conn, project_id, failure_id)
        new = saved["effects"].pop()
        if (saved != record or new["effect_id"] != effect_id or new["position"] != position
                or new["description"] != description or new["short_description"] != description
                or new["grouped"] or new["entries"] or new["cause_ids"] or new["cause_id"]):
            raise RuntimeError("Independent insert verification failed")
    return effect_id


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    for key in ("project", "failure", "user"):
        parser.add_argument("--" + key, type=int, required=True, dest=key + "_id")
    parser.add_argument("--description", required=True)
    print("Added EffectID", add_effect_copy(**vars(parser.parse_args())))
