"""Compare XFMEA 2023 effect reads from Python. No calls to modify records."""
import argparse
import json
import os
from pathlib import Path
import struct
import sys


def describe(effect, show_text):
    row = {"effect_id": int(effect.EffectID), "failure_id": int(effect.FailureID)}
    row.update(analysis_id=int(effect.AnalysisID), cause_id=int(effect.CauseID),
               is_grouped=bool(effect.IsGrouped))
    fields = ("Nm", "Dsc", "LocalDsc", "NextDsc", "EffectsOfFailure")
    values = {name: getattr(effect, name) for name in fields}
    row["populated_fields"] = [key for key, value in values.items() if value]
    if show_text:
        row["text"] = values
    return row


def compare_effects(xfmea, failure_id, effect_ids=(), show_text=False):
    """Use an open project. Preserve nulls, empty collections and exceptions separately."""
    report = {"failure_id": failure_id}
    candidates = set(effect_ids)
    listed = set()

    def read(name, fn):
        try:
            value = fn()
            report[name] = value
            return value
        except Exception as exc:
            report[name] = {"error": f"{type(exc).__name__}: {exc}"}
            return None

    def failure():
        item = xfmea.GetXfmeaFailure(failure_id)
        return None if item is None else int(item.FailureID)

    def bulk():
        items = xfmea.GetAllXfmeaEffects(failure_id)
        return None if items is None else [describe(e, show_text) for e in items]

    def causes():
        items = xfmea.GetAllXfmeaCauses(failure_id)
        if items is None:
            return None
        # Causes Before Effects can legitimately have EffectID zero.
        return [{"cause_id": int(c.CauseID), "effect_id": int(c.EffectID),
                 "failure_id": int(c.FailureID)} for c in items]

    read("returned_failure_id", failure)
    rows = read("listed_effects", bulk)
    if rows is not None:
        listed.update(row["effect_id"] for row in rows)
        candidates.update(listed)
    links = read("cause_links", causes)
    candidates.update(link["effect_id"] for link in links or []
                      if link["failure_id"] == failure_id and link["effect_id"] > 0)

    missing = []
    for eid in sorted(candidates):
        def single():
            effect = xfmea.GetXfmeaEffect(eid)
            return None if effect is None else describe(effect, show_text)

        row = read(f"effect_by_id_{eid}", single)
        if (row and row["effect_id"] == eid and row["failure_id"] == failure_id
                and eid not in listed):
            missing.append(eid)
    report["verified_by_id_but_not_listed"] = missing
    return report


def probe(api_dir, repository, project_id, failure_id, effect_ids=(), show_text=False):
    if sys.platform != "win32":
        raise RuntimeError("Run on Windows with the installed ReliaSoft 2023 dependencies.")
    dll = (Path(api_dir) / "ReliaSoftAPI23.dll").resolve(strict=True)
    path = Path(repository).resolve(strict=True)
    from pythonnet import load
    load("netfx")
    import clr

    sys.path.insert(0, str(dll.parent))
    with os.add_dll_directory(str(dll.parent)):
        assembly = clr.AddReference(str(dll))
        print(assembly.FullName, file=sys.stderr)
        from ReliaSoftAPI import Repository
        repo = Repository()
        if not repo.ConnectToRepository(str(path)):
            raise RuntimeError("ConnectToRepository returned False")
        try:
            if not repo.Project.SetCurrentProject(project_id):
                raise RuntimeError("SetCurrentProject returned False")
            return compare_effects(repo.Xfmea, failure_id, effect_ids, show_text)
        finally:
            repo.DisconnectFromRepository()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("api_dir", help="Trusted ReliaSoft installation or working VB build folder")
    parser.add_argument("repository", help="Standard repository or enterprise connection file")
    parser.add_argument("project_id", type=int)
    parser.add_argument("failure_id", type=int)
    parser.add_argument("--effect-id", type=int, action="append", default=[], dest="effect_ids",
                        help="Known XFMEA effect object ID. Repeat for additional records.")
    parser.add_argument("--show-text", action="store_true", help="Include project text in output")
    print(f"Python {struct.calcsize('P') * 8}-bit", file=sys.stderr)
    print(json.dumps(probe(**vars(parser.parse_args())), indent=2))
