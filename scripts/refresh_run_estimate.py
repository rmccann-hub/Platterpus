#!/usr/bin/env python3
"""Learn the run estimate's per-section figures from filed test runs (TASKS R263).

**Why.** ``run_estimate.MEASURED_OTHER_S``, the time each section's steps other
than rips and waits took, was copied by hand from one filed Full acceptance run
of 2026-10-05. The owner asked on 2026-12-04 that every test run record its
timing, "to at least compare to the estimate"; this script turns those records
back into the table: for each section, the MEDIAN over the runs given of the
time its steps took, leaving out ``rip``, ``wait-for-rip``, ``wait`` (the rips
are estimated from the drive's speed, the waits read from the script) and the
disc changes (a person's time), in whole seconds, printed in the form the table
takes.

**Usage.** Point it at filed runs, each a ``report.json``, a folder holding one,
or a test bundle (``.tar.gz``) holding one (read in place, never extracted):

    python3 scripts/refresh_run_estimate.py RUN [RUN ...]
    python3 scripts/refresh_run_estimate.py --check RUN [RUN ...]

``--check`` exits 1 when the medians differ from the table in the code by more
than a second, or name a different set of sections, and says which. It changes
nothing: the owner's runs feed the table in a commit of its own. A filed run
on the ``evidence`` branch is read through its fixture
(``tests/evidence_paths.py``) by the tests; this script takes paths.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import tarfile
from collections.abc import Mapping, Sequence
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO_ROOT / "src"))

from platterpus.uiscript.run_estimate import MEASURED_OTHER_S  # noqa: E402
from platterpus.uiscript.run_timing import PERSON_VERBS, section_of  # noqa: E402

#: The verbs the table leaves out: estimated, or read from the script, instead.
LEFT_OUT: frozenset[str] = frozenset({"rip", "wait-for-rip", "wait"}) | PERSON_VERBS


def load_report(path: Path) -> dict[str, object]:
    """One run's ``report.json``, from the file, a folder, or a bundle."""
    if path.is_dir():
        path = path / "report.json"
    if path.name.endswith((".tar.gz", ".tgz")):
        with tarfile.open(path, "r:gz") as bundle:
            member = next(
                (
                    m
                    for m in bundle.getmembers()
                    if m.isfile() and m.name.endswith("report.json")
                ),
                None,
            )
            if member is None:
                raise ValueError(f"{path}: no report.json in the bundle")
            handle = bundle.extractfile(member)
            if handle is None:
                raise ValueError(f"{path}: {member.name} could not be read")
            loaded = json.loads(handle.read().decode("utf-8"))
    else:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(loaded, dict):
        raise ValueError(f"{path}: not a run report")
    return loaded


def section_seconds(report: Mapping[str, object]) -> dict[str, float]:
    """``{section: seconds}`` of one run's steps other than :data:`LEFT_OUT`.

    The derivation ``tests/test_uiscript_run_estimate.py`` holds the table to;
    a section the run reached, even at 0 s, is present. Never raises.
    """
    seconds: dict[str, float] = {}
    section = ""
    steps = report.get("steps")
    for step in steps if isinstance(steps, Sequence) else ():
        if not isinstance(step, Mapping):
            continue
        source = step.get("source")
        text = source.strip() if isinstance(source, str) else ""
        opened = section_of(text)
        if opened is not None:
            section = opened
        seconds.setdefault(section, 0.0)
        if not text or text.split(maxsplit=1)[0] in LEFT_OUT:
            continue
        elapsed = step.get("elapsed_s")
        if isinstance(elapsed, int | float) and not isinstance(elapsed, bool):
            seconds[section] += max(0.0, float(elapsed))
    return seconds


def medians(reports: Sequence[Mapping[str, object]]) -> dict[str, float]:
    """Each section's median over the runs that reached it, whole seconds."""
    per: dict[str, list[float]] = {}
    for report in reports:
        for name, value in section_seconds(report).items():
            per.setdefault(name, []).append(value)
    return {
        name: float(round(statistics.median(values))) for name, values in per.items()
    }


def differences(found: Mapping[str, float], table: Mapping[str, float]) -> list[str]:
    """What separates the medians from the code's table, one line each."""
    lines = [
        f"section {n!r}: only in the runs ({found[n]:.0f} s)"
        for n in found
        if n not in table
    ]
    lines += [
        f"section {n!r}: only in the table ({table[n]:.0f} s)"
        for n in table
        if n not in found
    ]
    lines += [
        f"section {n!r}: runs {found[n]:.0f} s, table {table[n]:.0f} s"
        for n in found
        if n in table and abs(found[n] - table[n]) > 1.0
    ]
    return lines


def render(found: Mapping[str, float]) -> str:
    """The medians in the form ``MEASURED_OTHER_S`` takes."""
    body = "\n".join(
        f"    {name!r}: {value},".replace("'", '"') for name, value in found.items()
    )
    return "MEASURED_OTHER_S: Final[dict[str, float]] = {\n" + body + "\n}"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "runs", nargs="+", type=Path, help="report.json, its folder, or a bundle"
    )
    parser.add_argument(
        "--check", action="store_true", help="exit 1 if the table differs"
    )
    args = parser.parse_args(argv)
    reports = []
    for path in args.runs:
        try:
            reports.append(load_report(path))
        except (OSError, ValueError, tarfile.TarError, json.JSONDecodeError) as exc:
            print(f"refresh_run_estimate: {exc}", file=sys.stderr)
            return 2
    found = medians(reports)
    print(f"# medians over {len(reports)} run(s)")
    print(render(found))
    if args.check:
        diff = differences(found, MEASURED_OTHER_S)
        for line in diff:
            print(f"DIFFERS: {line}")
        return 1 if diff else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
