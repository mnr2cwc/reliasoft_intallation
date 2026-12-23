"""Copy-only acceptance checks used by the local Streamlit sample."""
from collections.abc import Callable
from dataclasses import dataclass
import hashlib
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import uuid4

import xfmea


@dataclass(frozen=True)
class Source:
    path: Path
    project_id: int
    user_id: int = 1

    @property
    def windows(self) -> bool:
        return sys.platform == "win32"


@dataclass(frozen=True)
class Snapshot:
    source: Source
    project: xfmea.Project
    digest: bytes


@dataclass
class Check:
    title: str
    detail: str
    state: str = "Pending"


def _digest(path: Path) -> bytes:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").digest()


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def load_snapshot(source: Source) -> Snapshot:
    path = source.path
    if path.suffix.lower() != ".rsr23" or not path.is_file():
        raise ValueError("Choose an existing .rsr23 test file on the host computer.")
    before = _digest(path)
    project = xfmea.read_project(path, source.project_id)
    require(_digest(path) == before, "The file changed during loading. Close it and reload.")
    return Snapshot(source, project, before)


def checklist(source: Source) -> list[Check]:
    return [
        Check("Read project", "Compare a new read with the displayed snapshot."),
        Check("Transaction rollback" if source.windows else "Discard interrupted copy",
              "Undo a trial insert and verify the original records." if source.windows else
              "Interrupt an offline edit and check that no file was published."),
        Check("Create and edit records", "Build a five-record FMEA and verify an update."),
        Check("Repeat import", "Check key matching, stable IDs and skipped writes."),
        Check("Save and reopen", "Compare all saved records and their parent links."),
        Check("Source integrity", "Compare the original file’s SHA-256 checksums."),
    ]


class _Discard(Exception):
    pass


def _discard_trial(source: Source, work: Path, records: dict) -> None:
    if source.windows:
        with xfmea.open_project(source.path, source.project_id, output=work) as session:
            session.items.add(name="Rollback trial")
            require(session.pending, "The trial insert did not start a transaction.")
            session.rollback()
            session.refresh()
            require(not session.pending and session.records() == records, "Rollback left changes.")
    else:
        try:
            with xfmea.edit_project_copy(source.path, work, project_id=source.project_id,
                                         user_id=source.user_id) as project:
                project.items.add(name="Discard trial")
                raise _Discard
        except _Discard:
            pass
    require(not work.exists(), "An aborted trial published an output file.")


def _import(project: xfmea.Project, key: str) -> list[xfmea.Record]:
    pump = project.roots.upsert(key="part_number", part_number=key, name="Connector test pump")
    fn = pump.functions.upsert(key="requirement", requirement="TEST-1", description="Move coolant")
    failure = fn.failures.upsert(key="description", description="No flow")
    effect = failure.effects.upsert(key="description", description="Overheating")
    cause = effect.causes.upsert(key="description", description="Seized shaft")
    return [pump, fn, failure, effect, cause]


def run_checks(snapshot: Snapshot, progress: Callable[[list[Check]], None] | None = None
               ) -> list[Check]:
    """Always check source integrity, including on an exception in the writer."""
    source = snapshot.source
    checks = checklist(source)
    current = 0

    def report() -> None:
        if progress:
            progress(checks)

    def passed(detail: str) -> None:
        nonlocal current
        checks[current].state = "Passed"
        checks[current].detail = detail
        current += 1
        checks[current].state = "Running"
        report()

    started = perf_counter()
    try:
        checks[0].state = "Running"
        report()
        expected = snapshot.project.records()
        fresh = load_snapshot(source)
        require(fresh.digest == snapshot.digest and fresh.project.records() == expected,
                "The source has changed. Reload the project before testing.")
        passed(f"Matched {sum(map(len, expected.values()))} records on a fresh read.")
        with TemporaryDirectory(prefix="xfmea-check-") as directory:
            folder = Path(directory)
            _discard_trial(source, folder / "trial.rsr23", expected)
            passed("Rolled back the insert and verified the session." if source.windows else
                   "Discarded the trial edit. Windows rollback was not tested.")
            output = folder / "verified.rsr23"
            key = "CHECK-" + uuid4().hex
            editor = (xfmea.open_project(source.path, source.project_id, output=output)
                      if source.windows else xfmea.edit_project_copy(
                          source.path, output, project_id=source.project_id, user_id=source.user_id))
            with editor as project:
                require(project.records() == expected, "Working copy differs from the snapshot.")
                chain = _import(project, key)
                require(all(r.action == "created" for r in chain), "Expected five new records.")
                chain[-1] = chain[-1].update(comments="Connector check")
                require(chain[-1].refresh().comments == "Connector check", "Edit was not applied.")
                passed("Created five linked records and updated the cause.")
                before_repeat = project.records()
                repeated = _import(project, key)
                require(all(a.id == b.id and b.action == "skipped"
                            for a, b in zip(chain, repeated, strict=True))
                        and project.records() == before_repeat, "Repeat import changed records.")
                passed("All five IDs matched and all five writes were skipped.")
                if isinstance(project, xfmea.Session):
                    project.commit()
            saved = xfmea.read_project(output, source.project_id)
            require(saved.records() == before_repeat, "Saved fields differ after reopening.")
            leaf = saved.causes.get(chain[-1].id)
            actual = [(r.kind, r.id) for r in [leaf, *leaf.ancestors()]]
            require(actual == [(r.kind, r.id) for r in reversed(chain)], "Parent links changed.")
        passed("Reopened the copy and verified the full chain. Temporary files removed.")
    except Exception as exc:
        checks[current].state = "Failed"
        checks[current].detail = f"{type(exc).__name__} · {exc}"
        for check in checks[current + 1:-1]:
            check.state = "Skipped"
    finally:
        integrity = checks[-1]
        try:
            require(_digest(source.path) == snapshot.digest,
                    "Source checksum changed. Reload the file and review it before retrying.")
            integrity.state = "Passed"
            integrity.detail = f"SHA-256 unchanged. Total time {perf_counter() - started:.1f} s."
        except Exception as exc:
            integrity.state = "Failed"
            integrity.detail = str(exc)
    return checks
