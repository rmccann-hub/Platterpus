"""The CTDB submission dry run and its check (TASKS R43's acceptance, steps 1 to 3).

Synthetic audio, never a real track (Critical rule 8): three tracks of seeded
random samples. The loop is closed without a network: a first dry run against a
CTDB that has never heard of the disc builds a NEW entry; its CRC, track CRCs and
syndrome become the entry a second lookup returns; the second dry run must then
CONFIRM that entry, with values the checker finds equal to it. The checker's
other half, CTDB's served record, is the first run's own record, which is what
CTDB would serve for an entry our own submission created.
"""

from __future__ import annotations

import hashlib
import random
from pathlib import Path
from typing import Any, Final

import pytest

from platterpus.adapters.ctdb_client import (
    CTDBClient,
    CtdbEntry,
    CtdbLookupError,
    CtdbLookupResult,
)
from platterpus.adapters.ctdb_parity import ParityFetch
from platterpus.ctdb import submission_dry_run
from platterpus.ctdb.submission_check import CHECKS, check_against_entry
from platterpus.ctdb.submission_dry_run import build_dry_run
from platterpus.ctdb.toc import DiscToc
from platterpus.ctdb_user_id import UserId
from platterpus.uiscript.ctdb_submission_grading import grade_dry_run
from platterpus.uiscript.report import Outcome

_SECTORS: Final[tuple[int, ...]] = (60, 45, 75)
_USER: Final[UserId] = UserId("C" * 43)


def _pcm(seed: int, sectors: int) -> bytes:
    return random.Random(seed).randbytes(sectors * 588 * 4)


_AUDIO: Final[dict[str, bytes]] = {
    f"{n:02d}.flac": _pcm(n, s) for n, s in enumerate(_SECTORS, start=1)
}
_PATHS: Final[list[Path]] = [Path(name) for name in _AUDIO]


def _decoder(path: Path) -> bytes:
    return _AUDIO[path.name]


def _samples(path: Path) -> int:
    return len(_AUDIO[path.name]) // 4


class _Client(CTDBClient):
    """A CTDB that answers from memory, and records what it was asked."""

    def __init__(
        self, entries: tuple[CtdbEntry, ...] = (), record: bytes = b""
    ) -> None:
        self.entries = entries
        self.record = record
        self.asked: list[str] = []

    def lookup(self, toc: DiscToc) -> CtdbLookupResult:
        self.asked.append(toc.toc_string())
        return CtdbLookupResult(self.entries)

    def fetch_parity(self, entry: CtdbEntry, rows: int) -> ParityFetch:
        return (
            ParityFetch(self.record, rows) if self.record else ParityFetch(error="none")
        )


def _report(**changes: Any) -> dict[str, Any]:
    report: dict[str, Any] = {
        "outcome": {"status": "success"},
        "rip": {
            "rip_completed": True,
            "rip_completed_tracks": 3,
            "rip_completed_total": 3,
            "drive": "PIONEER  BD-RW   BDR-209D 1.51 SCSI CD-ROM",
        },
        "ctdb": {"verdict": "not_in_db"},
        "tracks": [
            {
                "number": n,
                "accuraterip_verified": True,
                "record": {"kind": "first_read", "repaired": False},
            }
            for n in (1, 2, 3)
        ],
    }
    report.update(changes)
    return report


def _run(
    client: _Client, report: dict[str, Any] | None = None, **kw: Any
) -> dict[str, Any]:
    return build_dry_run(
        _PATHS, report or _report(), client, _USER, artist="Synthetic",
        title="Noise", decoder=_decoder, samples_probe=_samples, **kw,
    )  # fmt: skip


def _fields(submission: dict[str, Any]) -> dict[str, str]:
    return {name: value for name, value in submission["fields"]}


def _entry_from(
    record: dict[str, Any], entry_id: str = "777"
) -> tuple[CtdbEntry, bytes]:
    """The entry CTDB would hold after accepting ``record``'s new-entry submission."""
    import base64

    from platterpus.adapters.ctdb_client import parse_track_crcs

    fields = _fields(record["submissions"][0])
    raw = base64.b64decode(fields["syndrome"])
    syndrome = tuple(
        int.from_bytes(raw[i : i + 2], "little") for i in range(0, len(raw), 2)
    )
    entry = CtdbEntry(
        crc=int(fields["crc32"]) & 0xFFFFFFFF, confidence=1,
        track_crcs=parse_track_crcs(fields["trackcrcs"]), npar=16, has_parity=True,
        entry_id=entry_id, parity_url="http://p.cuetools.net/777", syndrome=syndrome,
        stride=5880,
    )  # fmt: skip
    return entry, b""


@pytest.fixture(scope="module")
def first() -> dict[str, Any]:
    """A disc CTDB has never heard of: one new entry, built and never sent."""
    return _run(_Client())


def test_a_disc_ctdb_does_not_know_builds_one_new_entry(first: dict[str, Any]) -> None:
    assert first["built"] is True and first["sent"] is False
    (sub,) = first["submissions"]
    assert (
        sub["kind"] == "new_entry" and sub["confirm_id"] is None and sub["offset"] == 0
    )
    fields = _fields(sub)
    assert "confirmid" not in fields
    assert fields["userid"].startswith("(redacted"), "the ID never goes into the bundle"
    assert fields["drivename"] == "PIONEER  - BD-RW   BDR-209D"
    assert fields["quality"] == "100" and fields["maxid"] == "0"
    assert fields["toc"] == "0:60:105:180"
    assert sub["parity_file"]["bytes"] == 16 * 11760 * 2
    assert first["tocid"] and first["lookup"] == {"entries": 0, "max_id": 0}


def test_the_same_rip_twice_is_the_same_submission(first: dict[str, Any]) -> None:
    """Step 3: two runs, one fingerprint; and the title a script stamps on each run
    is not part of it, while the audio is."""
    again = build_dry_run(
        _PATHS, _report(), _Client(), _USER, artist="Synthetic", title="Another run",
        decoder=_decoder, samples_probe=_samples,
    )  # fmt: skip
    assert again["fingerprint"] == first["fingerprint"]
    changed = dict(_AUDIO)
    changed["02.flac"] = _pcm(99, _SECTORS[1])
    other = build_dry_run(
        _PATHS, _report(), _Client(), _USER, decoder=lambda p: changed[p.name],
        samples_probe=_samples,
    )  # fmt: skip
    assert other["fingerprint"] != first["fingerprint"]


def test_a_rip_matching_an_entry_confirms_it_and_the_check_finds_it_equal(
    first: dict[str, Any],
) -> None:
    """The loop closed: the entry is the first run's values, CTDB serves the first
    run's record, and the second run must confirm that entry, equal on all six."""
    entry, _ = _entry_from(first)
    newer = CtdbEntry(crc=1, confidence=3, entry_id="900")
    record_hash = first["submissions"][0]["parity_file"]["sha256"]
    client = _Client((entry, newer))
    second = _run(client)
    (sub,) = second["submissions"]
    assert (sub["kind"], sub["confirm_id"], sub["offset"]) == ("confirmation", "777", 0)
    assert _fields(sub)["maxid"] == "900", (
        "maxid is the newest entry the lookup returned"
    )
    assert sub["parity_file"]["sha256"] == record_hash
    served = _served_record(first)
    assert hashlib.sha256(served).hexdigest() == record_hash, (
        "floor: the stand-in record"
    )
    result = check_against_entry(sub, entry, second["toc"], served)
    assert result.passed, result.lines
    assert set(result.compared) == set(CHECKS)


def _served_record(record: dict[str, Any]) -> bytes:
    """The bytes behind the first run's record hash, rebuilt from the same audio."""
    from platterpus.ctdb import syndromes

    total = sum(_samples(p) for p in _PATHS)
    columns = syndromes.layout(total)
    assert columns is not None
    acc = syndromes.SyndromeAccumulator(columns, float("inf"))
    for path in _PATHS:
        acc.feed(_decoder(path))
    ours = acc.finish()
    assert ours is not None
    shifted = syndromes.syndromes_at(ours, 0, 16)
    assert shifted is not None
    return bytes(shifted.astype("<u2").tobytes())


@pytest.mark.parametrize("name", ["crc32", "trackcrcs", "syndrome", "parity"])
def test_the_check_fails_on_each_value_ctdb_holds_differently(
    first: dict[str, Any], name: str
) -> None:
    entry, _ = _entry_from(first)
    sub = first["submissions"][0]
    tampered = dict(sub)
    tampered["fields"] = [
        [
            n,
            ("AAAAAAAAAAAAAAAAAAAAAA==" if n in ("syndrome", "parity") else "1")
            if n == name
            else v,
        ]
        for n, v in sub["fields"]
    ]
    if name == "trackcrcs":
        tampered["fields"] = [
            [n, "00000001 00000002 00000003" if n == name else v]
            for n, v in sub["fields"]
        ]
    result = check_against_entry(tampered, entry, first["toc"], _served_record(first))
    assert not result.passed and name in result.failed, result.lines


def test_a_record_ctdb_did_not_serve_is_not_determined_never_a_pass(
    first: dict[str, Any],
) -> None:
    entry, _ = _entry_from(first)
    result = check_against_entry(first["submissions"][0], entry, first["toc"], None)
    assert not result.passed and result.not_determined == ("record",)
    empty = check_against_entry({}, entry, first["toc"], b"x")
    assert not empty.passed, "floor: a submission with no fields cannot pass"


def test_a_refused_rip_builds_nothing_and_asks_ctdb_nothing() -> None:
    client = _Client()
    report = _report()
    report["tracks"][1]["accuraterip_verified"] = False
    record = _run(client, report)
    assert record["built"] is False and record["submissions"] == []
    assert "AccurateRip has not verified track 2" in record["not_built_because"]
    assert client.asked == [], "a refused rip makes no lookup"
    assert grade_dry_run(record, "refused")[0] is Outcome.PASS
    assert grade_dry_run(record, "eligible")[0] is Outcome.FAIL


def test_compare_builds_a_repaired_rip_and_says_it_would_not_be_sent() -> None:
    """The reference disc on this rig: track 5 repaired from CTDB, refused by the
    rule, still built for step 1's comparison, and saying so."""
    report = _report(ctdb={"verdict": "match", "repair": {"status": "repaired"}})
    record = _run(_Client(), report, build_when_refused=True)
    assert record["built"] is True and record["built_for_comparison_only"] is True
    outcome, detail = grade_dry_run(record, "compare")
    assert outcome is Outcome.PASS and "would not be sent" in detail
    assert grade_dry_run(record, "eligible")[0] is Outcome.FAIL


def test_compare_never_builds_a_partial_or_unanswered_rip() -> None:
    report = _report(ctdb={"verdict": "not_whole_disc"})
    record = _run(_Client(), report, build_when_refused=True)
    assert record["built"] is False
    assert grade_dry_run(record, "compare")[0] is Outcome.FAIL


def test_every_failure_is_a_reason_never_an_exception() -> None:
    class Broken(_Client):
        def lookup(self, toc: DiscToc) -> CtdbLookupResult:
            raise CtdbLookupError("couldn't reach the CTDB server")

    assert "lookup failed" in _run(Broken())["not_built_because"]
    no_id = build_dry_run(
        _PATHS, _report(), _Client(), UserId(None, problem="disk full")
    )
    assert no_id["not_built_because"] == "no user ID: disk full"


def test_without_numpy_nothing_is_built(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(submission_dry_run, "probe_dependency", lambda _name: None)
    assert "numpy" in _run(_Client())["not_built_because"]


@pytest.mark.parametrize("expect", ["eligible", "compare"])
def test_an_eligible_built_record_passes_eligible_andcompare_dry_run(
    first: dict[str, Any], expect: str
) -> None:
    outcome, detail = grade_dry_run(first, expect)
    assert outcome is Outcome.PASS and "never sent" in detail
    assert grade_dry_run(first, "refused")[0] is Outcome.FAIL


# --- the check verb's helper, end to end against a stand-in CTDB ---------------------


def _written(tmp_path: Path, record: dict[str, Any]) -> Path:
    import json

    path = tmp_path / "ctdbsubmission0912.json"
    path.write_text(json.dumps(record), encoding="utf-8")
    return path


def test_the_check_verb_passes_a_dry_run_equal_to_ctdbs_entry(
    tmp_path: Path, first: dict[str, Any]
) -> None:
    from platterpus.uiscript.ctdb_submission_grading import compare_dry_run

    entry, _ = _entry_from(first)
    client = _Client((entry,), record=_served_record(first))
    path = _written(tmp_path, _run(client))
    outcome, detail = compare_dry_run(path, "777", client)
    assert outcome is Outcome.PASS, detail
    assert client.asked[-1] == "0:60:105:180", "looked up by the dry run's own TOC"


def test_the_check_verb_fails_without_a_confirmation_and_blocks_without_ctdb(
    tmp_path: Path, first: dict[str, Any]
) -> None:
    from platterpus.uiscript.ctdb_submission_grading import compare_dry_run

    entry, _ = _entry_from(first)
    path = _written(tmp_path, first)  # a new entry: it confirms nothing
    assert compare_dry_run(path, "777", _Client((entry,)))[0] is Outcome.FAIL
    assert compare_dry_run(path, "778", _Client((entry,)))[0] is Outcome.FAIL

    class Offline(_Client):
        def lookup(self, toc: DiscToc) -> CtdbLookupResult:
            raise CtdbLookupError("couldn't resolve db.cuetools.net")

    outcome, detail = compare_dry_run(path, "777", Offline())
    assert outcome is Outcome.BLOCKED and "not determined" in detail
    confirmed = _written(tmp_path, _run(_Client((entry,))))
    outcome, detail = compare_dry_run(confirmed, "777", _Client((entry,)))
    assert outcome is Outcome.BLOCKED and "record" in detail, "no record served"
