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

**The drive's reading speed** (TASKS R172). The estimate's other learned figure
is how fast the rig's drive reads (``read_rate.MODEL_SEEDS`` and its ranges).
It rests on every filed rip's first pass, some 250 reports of about 0.5 MB each,
far too many to keep as fixtures, so their numbers are kept as one table:

    git archive origin/evidence docs/handshake | tar x -C FOLDER --wildcards '*report.json'
    python3 scripts/refresh_run_estimate.py --first-reads FOLDER \\
        > tests/fixtures/rig_first_reads.tsv

A row is one rip that finished, read each track once on its first pass, and was
made by cyanrip ``platterpus.26`` or later (:data:`FIRST_FAST_BUILD`); only a
report ``docs/evidence-manifest.tsv`` names is taken, so every row can be traced
to a filed file. How many reports were left out, and why, goes to stderr.

**What each kind of step takes** (TASKS R473). ``step_costs.VERB_COST_S`` prices
the steps that wait on something slow, and a step it does not name counts as half a
second. Seven slow ones were missing until 2026-12-28, so every finished step of
the script reports filed since round 45 is kept as a table too, one row for each
report and verb:

    python3 scripts/refresh_run_estimate.py --step-times FOLDER \\
        > tests/fixtures/rig_step_times.tsv

``tests/test_uiscript_step_costs.py`` holds every price to it, and fails when a
filed script report is not in it, so filing a run means running this again.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import statistics
import sys
import tarfile
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from types import SimpleNamespace

_REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO_ROOT / "src"))

from platterpus.read_rate import first_pass_sample  # noqa: E402
from platterpus.uiscript.run_estimate import MEASURED_OTHER_S  # noqa: E402
from platterpus.uiscript.run_timing import (  # noqa: E402
    NOT_RUN,
    PERSON_VERBS,
    section_of,
)
from platterpus.uiscript.step_label import verb_of  # noqa: E402

#: The verbs the table leaves out: estimated, or read from the script, instead.
LEFT_OUT: frozenset[str] = frozenset({"rip", "wait-for-rip", "wait"}) | PERSON_VERBS

#: The first fork build that asks the drive about a changed disc at most once a
#: second and not before every sector, which made it read about three times
#: faster (its upstream ``7dbe56a``; our round 36 lap 9 S6 measured both).
FIRST_FAST_BUILD = 26

#: The table's columns. ``audio_s`` and ``read_s`` are what the drive profile
#: would learn from the rip; ``elapsed_s`` is the whole rip, ``rereads`` how many
#: tracks it read again afterwards.
FIRST_READ_COLUMNS = (
    "report",
    "build",
    "started_at",
    "tracks",
    "audio_s",
    "read_s",
    "elapsed_s",
    "rereads",
)


def first_read_row(report: Mapping[str, object]) -> list[str] | str:
    """One rip report's row (without its path), or why it has none."""

    def block(name: str) -> Mapping[str, object]:
        value = report.get(name)
        return value if isinstance(value, Mapping) else {}

    if block("outcome").get("status") != "success":
        return "the rip did not finish, or it is not a rip's report"
    build = re.search(r"platterpus\.(\d+)", str(report.get("log_creator") or ""))
    if build is None or int(build[1]) < FIRST_FAST_BUILD:
        return f"made by a build before platterpus.{FIRST_FAST_BUILD}"
    speed = block("read_speed")
    rerip = speed.get("secure_rerip")
    mode = rerip.get("mode") if isinstance(rerip, Mapping) else None
    if mode != "dynamic" or speed.get("final_secure_rerip_matches"):
        return "its first pass read tracks more than once, or did not say"
    raw = report.get("tracks")
    tracks = [t for t in raw if isinstance(t, dict)] if isinstance(raw, list) else []
    sample = first_pass_sample(SimpleNamespace(**track) for track in tracks)
    timing = block("timing")
    elapsed = timing.get("elapsed_seconds")
    if sample is None or not isinstance(elapsed, int | float):
        return "it carries no track times"
    retried = speed.get("retried_tracks")
    return [
        build[1],
        str(timing.get("started_at") or ""),
        str(len(tracks)),
        f"{sample[0]:.1f}",
        f"{sample[1]:.1f}",
        f"{elapsed:.0f}",
        str(len(retried) if isinstance(retried, list) else 0),
    ]


def first_reads(folder: Path) -> tuple[list[list[str]], Counter[str]]:
    """The table's rows from the reports under ``folder``, and what was left out.

    The manifest says which reports are filed; the folder only has to hold them.
    """
    with (_REPO_ROOT / "docs" / "evidence-manifest.tsv").open(encoding="utf-8") as f:
        filed = sorted({row["path"] for row in csv.DictReader(f, delimiter="\t")})
    rows: list[list[str]] = []
    left_out: Counter[str] = Counter()
    for name in filed:
        if not name.endswith("report.json"):
            continue
        path = folder / name
        if not path.is_file():
            left_out["filed, but not in the folder"] += 1
            continue
        found = first_read_row(load_report(path))
        if isinstance(found, str):
            left_out[found] += 1
        else:
            rows.append([name.removeprefix("docs/handshake/"), *found])
    return rows, left_out


#: The first round whose script reports the step table reads: the first run with
#: 0.7.135, whose steps do what today's do.
FIRST_STEP_ROUND = 45

STEP_TIME_COLUMNS = ("report", "verb", "steps", "seconds")


def filed_script_reports() -> list[str]:
    """Every filed test run's script report since :data:`FIRST_STEP_ROUND`."""
    with (_REPO_ROOT / "docs" / "evidence-manifest.tsv").open(encoding="utf-8") as f:
        filed = {row["path"] for row in csv.DictReader(f, delimiter="\t")}
    return sorted(
        name
        for name in filed
        if name.endswith("scriptreport.json")
        and (found := re.match(r"docs/handshake/artifactsround(\d{2})", name))
        and int(found[1]) >= FIRST_STEP_ROUND
    )


def step_time_rows(name: str, report: Mapping[str, object]) -> list[list[str]]:
    """One row for each verb of one run: how many finished, and what each took."""
    raw = report.get("steps")
    times: dict[str, list[float]] = {}
    for step in raw if isinstance(raw, list) else []:
        if not isinstance(step, Mapping) or step.get("structural"):
            continue
        source = str(step.get("source") or "")
        verb = verb_of(source)
        if verb == "cyanrip":  # four different things, each priced by itself
            flag = next((w for w in source.split() if w in ("-f", "-I", "-l")), "")
            verb = f"cyanrip {flag}".strip()
        took = step.get("elapsed_s")
        if (
            verb
            and step.get("outcome") not in NOT_RUN
            and isinstance(took, int | float)
        ):
            times.setdefault(verb, []).append(float(took))
    short = name.removeprefix("docs/handshake/")
    return [
        [short, verb, str(len(took)), " ".join(f"{t:.1f}" for t in took)]
        for verb, took in sorted(times.items())
    ]


def step_times(folder: Path) -> tuple[list[list[str]], Counter[str]]:
    """The step table's rows from the script reports under ``folder``."""
    rows: list[list[str]] = []
    left_out: Counter[str] = Counter()
    for name in filed_script_reports():
        if (folder / name).is_file():
            rows += step_time_rows(name, load_report(folder / name))
        else:
            left_out["filed, but not in the folder"] += 1
    return rows, left_out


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
        "runs", nargs="*", type=Path, help="report.json, its folder, or a bundle"
    )
    parser.add_argument(
        "--first-reads", type=Path, help="print the drive's reading-speed table"
    )
    parser.add_argument(
        "--step-times", type=Path, help="print what each kind of step took"
    )
    parser.add_argument(
        "--check", action="store_true", help="exit 1 if the table differs"
    )
    args = parser.parse_args(argv)
    if args.first_reads is not None or args.step_times is not None:
        if args.first_reads is not None:
            columns: Sequence[str] = FIRST_READ_COLUMNS
            rows, left_out = first_reads(args.first_reads)
        else:
            columns = STEP_TIME_COLUMNS
            rows, left_out = step_times(args.step_times)
        for why, count in left_out.most_common():
            print(f"left out {count}: {why}", file=sys.stderr)
        writer = csv.writer(sys.stdout, delimiter="\t", lineterminator="\n")
        writer.writerows([columns, *rows])
        return 0 if rows else 2
    if not args.runs:
        parser.error(
            "name at least one filed run, or --first-reads or --step-times FOLDER"
        )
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
