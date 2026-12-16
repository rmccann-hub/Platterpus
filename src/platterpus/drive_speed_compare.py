# SPDX-License-Identifier: GPL-3.0-only
"""Where the drive's read-speed cap changed, and the history between runs (R255).

The second half of :mod:`platterpus.drive_speed_state`, split off at the ~300-line
cohesion heuristic: that module READS what the drive declares (a ``-j`` record,
sysfs, ``/proc``); this one COMPARES. :func:`classify` turns a run's probes and
every rip's record, and the previous run's last probe, into sentences that say
WHERE the cap changed: within the run after a named step, or between runs,
across a restart, with a different disc, a SATA link that stepped down, or with
nothing in between that we can see. The history (:func:`load_history`,
:func:`append_history`) is what lets a run compare its start with the run
before's end.

Pure, apart from the history file's read and write. Never raises.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

from platterpus.drive_speed_state import LinkState, RecordCap, SpeedCap, _int

log = logging.getLogger(__name__)

#: How many probes the history keeps, newest last. A probe is a few hundred
#: bytes; this is a year of runs at several a week.
HISTORY_LIMIT: Final[int] = 200

#: The history's file name, in the app's data folder (``paths.LOG_DIR``), which
#: the uninstaller already removes (``deps/install_footprint.py``, ``logs``).
HISTORY_FILE_NAME: Final[str] = "drive-speed-history.jsonl"

#: Two caps closer than this are the same cap: the drive rounds to its own steps.
SAME_CAP_TOLERANCE_X: Final[float] = 0.5


@dataclass(frozen=True)
class Probe:
    """One look at the drive: when, which boot, which disc, its cap, its link.

    ``run`` is the ``started_at`` of the script run that took it, so the history
    can be read run by run (TASKS R315's chart); ``""`` for a probe saved before
    it was recorded.
    """

    label: str
    at: str
    line: int
    boot_id: str | None
    disc_id: str
    cap: SpeedCap = field(default_factory=SpeedCap)
    link: LinkState = field(default_factory=LinkState)
    source: str = ""
    run: str = ""


def utc(stamp: str) -> datetime:
    """An ISO time with any offset, as UTC, for ordering; the epoch if unreadable."""
    try:
        moment = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return datetime.fromtimestamp(0, tz=UTC)
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _same(a: float | None, b: float | None) -> bool:
    return a is not None and b is not None and abs(a - b) < SAME_CAP_TOLERANCE_X


def classify(
    probes: Sequence[Probe],
    records: Sequence[RecordCap],
    previous: Probe | None,
) -> list[str]:
    """Where the cap changed, and what lay between, one sentence each. Pure.

    ``probes`` are this run's, in order; ``records`` every rip's ``-j`` record
    in the run, in start order; ``previous`` the last probe of the run before.
    The first sentence is always the run's caps, so a run with no change still
    says what it measured; a run that read no cap at all says so.
    """
    seen = [(p.at, f"probe {p.label} (L{p.line})", p.cap.cap_x()) for p in probes]
    seen += [(r.started_at, f"rip record {r.name}", r.cap.cap_x()) for r in records]
    seen.sort(key=lambda item: utc(item[0]))
    caps = [cap for _at, _what, cap in seen if cap is not None]
    if not caps:
        return ["no probe or rip record in this run carried the drive's read-speed cap"]
    distinct = sorted({round(c, 1) for c in caps})
    found = [
        f"this run read the drive's cap {len(caps)} time(s): "
        + ", ".join(f"{c:.1f}x" for c in distinct)
    ]
    last: tuple[str, str, float] | None = None
    for at, what, cap in seen:
        if cap is None:
            continue
        if last is not None and not _same(last[2], cap):
            found.append(
                f"CHANGED WITHIN THE RUN: {last[2]:.1f}x at {last[1]} ({last[0]}) to "
                f"{cap:.1f}x at {what} ({at}); what ran between them is the "
                "first suspect, ours or the drive reacting to it"
            )
        last = (at, what, cap)
    if len(distinct) == 1:
        found.append("the cap did not change within the run")
    first = probes[0] if probes else None
    if previous is None or first is None:
        found.append("no earlier run's probe to compare the start with")
        return found
    before, now = previous.cap.cap_x(), first.cap.cap_x()
    if before is None or now is None:
        found.append("the previous run's last probe or this run's first read no cap")
    elif _same(before, now):
        found.append(
            f"the cap at the start ({now:.1f}x) is the cap the drive had when last "
            f"probed ({previous.at}, {previous.label}): no change between runs"
        )
    else:
        restarted = (
            previous.boot_id is not None
            and first.boot_id is not None
            and previous.boot_id != first.boot_id
        )
        disc = bool(
            previous.disc_id and first.disc_id and previous.disc_id != first.disc_id
        )
        between = []
        if restarted:
            between.append("the machine restarted (a different boot ID)")
        if disc:
            between.append("the disc changed")
        if previous.link.spdn_cnt != first.link.spdn_cnt and first.link.port:
            between.append(
                f"the SATA link's speed-down count went {previous.link.spdn_cnt} to "
                f"{first.link.spdn_cnt}"
            )
        cause = (
            "; ".join(between)
            if between
            else "the same boot and the same disc: nothing we ran or can see "
            "changed in between, so the drive itself (its speed policy) or "
            "another program set it"
        )
        found.append(
            f"CHANGED BETWEEN RUNS: {before:.1f}x when last probed "
            f"({previous.at}, {previous.label}) to {now:.1f}x at this run's start ({first.at}); "
            f"between them: {cause}"
        )
    return found


def probe_to_json(probe: Probe) -> str:
    """One history line."""
    return json.dumps(asdict(probe), sort_keys=True)


def probe_from_json(line: str) -> Probe | None:
    """One history line back into a :class:`Probe`, or ``None``. Never raises."""
    try:
        data = json.loads(line)
        if not isinstance(data, Mapping):
            return None
        raw_cap, raw_link = data.get("cap"), data.get("link")
        cap: Mapping[str, object] = raw_cap if isinstance(raw_cap, Mapping) else {}
        link: Mapping[str, object] = raw_link if isinstance(raw_link, Mapping) else {}
        return Probe(
            label=str(data.get("label", "")),
            at=str(data.get("at", "")),
            line=_int(data.get("line")) or 0,
            boot_id=data.get("boot_id")
            if isinstance(data.get("boot_id"), str)
            else None,
            disc_id=str(data.get("disc_id") or ""),
            cap=SpeedCap(
                **{k: cap[k] for k in SpeedCap.__dataclass_fields__ if k in cap}  # type: ignore[arg-type]  # each field's own type, written by probe_to_json
            ),
            link=LinkState(
                **{k: link[k] for k in LinkState.__dataclass_fields__ if k in link}  # type: ignore[arg-type]  # as above
            ),
            source=str(data.get("source", "")),
            run=str(data.get("run") or ""),
        )
    except (ValueError, TypeError):
        return None


def load_history(path: Path) -> list[Probe]:
    """Every probe the history holds, oldest first; ``[]`` if none. Never raises."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return []
    return [p for p in (probe_from_json(line) for line in lines) if p is not None]


def append_history(path: Path, probes: Sequence[Probe]) -> str:
    """Add ``probes`` to the history, keeping the newest :data:`HISTORY_LIMIT`.

    Returns ``""`` on success, else why not. Never raises.
    """
    try:
        kept = load_history(path) + list(probes)
        path.parent.mkdir(parents=True, exist_ok=True)
        text = "".join(probe_to_json(p) + "\n" for p in kept[-HISTORY_LIMIT:])
        path.write_text(text, encoding="utf-8")
        return ""
    except OSError as exc:
        return f"the drive-speed history could not be written to {path}: {exc}"
