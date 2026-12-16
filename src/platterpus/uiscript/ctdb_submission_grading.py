"""Grading for the CTDB submission dry run and its check (TASKS R43's acceptance).

The pure and thread-safe halves of :mod:`platterpus.uiscript.ctdb_submission_verbs`,
split from the handlers as ``artifact_grading`` is from ``artifact_verbs``:
what a dry run's record earns against what the script expected, where the record
is written, and the read-only comparison with CTDB's entry (run on the verb's
helper thread; it touches no Qt object).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Final

from platterpus.uiscript.report import Outcome

if TYPE_CHECKING:
    from platterpus.adapters.ctdb_client import CTDBClient

#: The file the dry run writes, by script line (``scripts/evidence_names.py``).
FILE_PREFIX: Final[str] = "ctdbsubmission"


def dry_run_path(directory: Path, line_no: int) -> Path:
    """Where a dry run at script line ``line_no`` is written in the run's folder."""
    return directory / f"{FILE_PREFIX}{line_no:04d}.json"


def grade_dry_run(record: dict[str, object], expect: str) -> tuple[Outcome, str]:
    """PASS or FAIL for a dry run's record against what the script expects. Pure."""
    eligibility = record.get("eligibility")
    eligible = isinstance(eligibility, dict) and eligibility.get("eligible") is True
    reason = str(eligibility.get("reason", "")) if isinstance(eligibility, dict) else ""
    raw = record.get("submissions")
    submissions: list[object] = raw if isinstance(raw, list) else []
    count = len(submissions)
    if expect == "refused":
        if eligible:
            return Outcome.FAIL, "the rule did NOT refuse this rip: " + reason
        return Outcome.PASS, "refused, as expected: " + reason
    if not eligible and expect != "compare":
        return Outcome.FAIL, "expected an eligible rip; " + reason
    if record.get("built") is not True or count < 1:
        why = str(record.get("not_built_because", ""))
        return Outcome.FAIL, f"eligible, but nothing was built: {why}"
    kinds = ", ".join(
        f"{s.get('kind')} {s.get('confirm_id') or ''}".strip()
        for s in submissions
        if isinstance(s, dict)
    )
    use = "" if eligible else f"; for comparison only, it would not be sent: {reason}"
    return Outcome.PASS, (
        f"built {count} submission(s), never sent ({kinds}); fingerprint "
        f"{str(record.get('fingerprint', ''))[:16]}{use}"
    )


def compare_dry_run(
    path: Path, entry_id: str, client: CTDBClient
) -> tuple[Outcome, str]:
    """Read the dry run, ask CTDB read-only, compare. On the helper thread."""
    from platterpus.adapters.ctdb_client import CtdbLookupError
    from platterpus.ctdb.submission_check import check_against_entry
    from platterpus.ctdb.toc import DiscToc

    record = json.loads(path.read_text(encoding="utf-8"))
    toc_text = str(record.get("toc", ""))
    numbers = [int(n) for n in toc_text.split(":") if n.isdigit()]
    if len(numbers) < 2 or len(numbers) != len(toc_text.split(":")):
        return Outcome.BLOCKED, f"the dry run holds no TOC to look up ({toc_text!r})"
    toc = DiscToc(
        track_offsets=tuple(n + 150 for n in numbers[:-1]), leadout=numbers[-1] + 150
    )
    try:
        lookup = client.lookup(toc)
    except CtdbLookupError as exc:
        return Outcome.BLOCKED, f"not determined: the CTDB lookup failed ({exc})"
    entries = [e for e in lookup.entries if e.entry_id == entry_id]
    if not entries:
        return Outcome.FAIL, f"CTDB holds no entry {entry_id} for this TOC"
    entry = entries[0]
    ours = [
        s
        for s in record.get("submissions") or []
        if isinstance(s, dict) and s.get("confirm_id") == entry_id
    ]
    if not ours:
        return Outcome.FAIL, f"the dry run does not confirm entry {entry_id}"
    fetched = client.fetch_parity(entry, max(entry.npar, 1))
    result = check_against_entry(ours[0], entry, toc_text, fetched.data or None)
    newer = int(record.get("lookup", {}).get("max_id", 0) or 0)
    latest = max(
        (int(e.entry_id) for e in lookup.entries if e.entry_id.isdigit()), default=0
    )
    note = (
        ""
        if latest <= newer
        else f"; CTDB has entries newer than the dry run's maxid {newer}"
    )
    detail = (
        "; ".join(result.lines)
        + (f"; record: {fetched.error}" if fetched.error else "")
        + note
    )
    if result.passed:
        return Outcome.PASS, f"equal to entry {entry_id}: {detail}"
    if result.failed:
        return Outcome.FAIL, f"differs from entry {entry_id}: {detail}"
    return Outcome.BLOCKED, f"not determined against entry {entry_id}: {detail}"
