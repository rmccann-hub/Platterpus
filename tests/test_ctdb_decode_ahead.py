"""The CTDB check with the next tracks decoded while one is read (TASKS R512).

The verdict, the measured CRCs, the samples it locates and the failure it names must
be those of a check that decodes one track at a time, whatever finishes first; and the
memory it may use has a bound. The audio here is made up, and only ever in memory.
"""

from __future__ import annotations

import itertools
import random
import threading
import time
from collections.abc import Iterable
from pathlib import Path

import pytest

from platterpus.adapters import at_once
from platterpus.adapters.ctdb_client import CtdbEntry, CtdbLookupResult
from platterpus.adapters.ctdb_parity import ParityFetch
from platterpus.ctdb import decode_ahead
from platterpus.ctdb.decode_ahead import MOST_PCM_BYTES, disc_pcm, track_bytes
from platterpus.ctdb.differences import LocalisationStatus
from platterpus.ctdb.sweep import disc_frames, sweep_disc
from platterpus.ctdb.syndromes import SyndromeAccumulator, layout
from platterpus.ctdb.toc import SAMPLES_PER_SECTOR, DiscToc, disc_toc_from_files
from platterpus.ctdb.verify import CtdbVerifyResult, Verdict, verify_rip

#: Track lengths in sectors: one track, the awkward small ones, and 99 tracks.
_DISCS: dict[str, list[int]] = {
    "one track": [60],
    "very short tracks": [40, 1, 4, 10, 1, 30, 2],
    "99 tracks": [(n * 7) % 5 + 1 for n in range(99)],
}


class _Client:
    """A database that answers with one list of entries, and one parity record."""

    def __init__(
        self, entries: tuple[CtdbEntry, ...] = (), record: bytes = b""
    ) -> None:
        self._entries: tuple[CtdbEntry, ...] = entries
        self._record: bytes = record

    def lookup(self, toc: DiscToc) -> CtdbLookupResult:
        return CtdbLookupResult(entries=self._entries)

    def fetch_parity(self, entry: CtdbEntry, rows: int) -> ParityFetch:
        return ParityFetch(data=self._record[: rows * 11760 * 2], rows=rows)


class _Disc:
    """Made-up PCM per track, and a decoder that finishes them out of order."""

    def __init__(self, sectors: list[int]) -> None:
        made = random.Random(len(sectors))
        self.paths: list[Path] = [Path(f"{n:02d}.flac") for n in range(len(sectors))]
        self.pcm: dict[Path, bytes] = {
            path: made.randbytes(count * SAMPLES_PER_SECTOR * 4)
            for path, count in zip(self.paths, sectors, strict=True)
        }
        self.bad: set[Path] = set()

    def samples(self, path: Path) -> int:
        return len(self.pcm[path]) // 4

    def decode(self, path: Path) -> bytes:
        time.sleep(0.002 * (3 - self.paths.index(path) % 4 % 3))
        if path in self.bad:
            raise RuntimeError(f"flac decode failed on {path.name}: got error")
        return self.pcm[path]

    def check(self, client: _Client) -> CtdbVerifyResult:
        return verify_rip(
            self.paths,
            client,  # type: ignore[arg-type]  # the two methods the check calls
            decoder=self.decode,
            samples_probe=self.samples,
        )


def _entries(disc: _Disc) -> dict[str, _Client]:
    """What the database may hold: this disc, another one, and one near enough to
    this one for the check to name the samples that differ."""
    toc = disc_toc_from_files(disc.paths, disc.samples)
    whole = b"".join(disc.pcm[path] for path in disc.paths)
    own = sweep_disc([whole], toc).disc[0]
    assert own is not None
    _, total = disc_frames(toc)
    columns = layout(total)
    assert columns is not None
    theirs = bytearray(whole)
    theirs[2 * (11760 + 77)] ^= 0x15
    reader = SyndromeAccumulator(columns, time.monotonic() + 600)
    reader.feed(bytes(theirs))
    parity = reader.finish()
    assert parity is not None
    near = CtdbEntry(
        crc=sweep_disc([bytes(theirs)], toc).disc[0] or 0,
        confidence=900,
        entry_id="7",
        npar=16,
        has_parity=True,
        parity_url="http://parity.example/7",
        syndrome=tuple(int(word) for word in parity.syn[:, 0]),
        stride=5880,
    )
    return {
        "in the database": _Client((CtdbEntry(crc=own, confidence=9),)),
        "another pressing": _Client((CtdbEntry(crc=1, confidence=9),)),
        "one word differs": _Client((near,), parity.syn.astype("<u2").tobytes()),
        "not in the database": _Client(),
    }


@pytest.mark.parametrize(
    "tracks", ["one track", "very short tracks", "99 tracks"], ids=str
)
def test_the_check_answers_as_with_one_track_at_a_time(
    monkeypatch: pytest.MonkeyPatch, tracks: str
) -> None:
    disc = _Disc(_DISCS[tracks])
    clients = _entries(disc)
    if tracks == "99 tracks":  # seconds a check, so the one that decodes twice
        clients = {"one word differs": clients["one word differs"]}
    answers: dict[int, dict[str, CtdbVerifyResult]] = {}
    for at_a_time in (1, 4):
        monkeypatch.setattr(at_once, "files_at_once", lambda n=at_a_time: n)
        answers[at_a_time] = {name: disc.check(c) for name, c in clients.items()}
    assert answers[1] == answers[4]
    if "in the database" in clients:
        assert answers[4]["in the database"].verdict is Verdict.MATCH
        assert answers[4]["not in the database"].verdict is Verdict.NOT_IN_DATABASE
    located = answers[4]["one word differs"].localisation
    assert located is not None and located.status is LocalisationStatus.LOCATED


@pytest.mark.parametrize("at_a_time", [1, 2, 4])
def test_the_first_track_that_does_not_decode_is_the_one_named(
    monkeypatch: pytest.MonkeyPatch, at_a_time: int
) -> None:
    """Track 6 fails sooner than track 3 does; a plain loop never got that far."""
    monkeypatch.setattr(at_once, "files_at_once", lambda: at_a_time)
    disc = _Disc([40, 10, 10, 10, 10, 10, 10])
    disc.bad = {disc.paths[3], disc.paths[4]}
    answer = disc.check(_Client((CtdbEntry(crc=1, confidence=9),)))
    assert answer.verdict is not Verdict.MATCH
    assert "03.flac" in answer.message and "04.flac" not in answer.message


def test_a_second_pass_that_is_not_needed_decodes_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A disc that matches is read once: the decoding ahead must not begin again."""
    monkeypatch.setattr(at_once, "files_at_once", lambda: 4)
    disc = _Disc([40, 10, 10, 10])
    counted = itertools.count()

    def decode(path: Path) -> bytes:
        next(counted)
        return disc.decode(path)

    client = _entries(disc)["in the database"]
    answer = verify_rip(
        disc.paths,
        client,  # type: ignore[arg-type]  # the two methods the check calls
        decoder=decode,
        samples_probe=disc.samples,
    )
    assert answer.verdict is Verdict.MATCH
    assert next(counted) == 4


def test_a_tracks_size_is_its_pcms_size() -> None:
    disc = _Disc(_DISCS["very short tracks"])
    toc = disc_toc_from_files(disc.paths, disc.samples)
    assert track_bytes(toc, 7) == [len(disc.pcm[path]) for path in disc.paths]
    # A TOC of other tracks says nothing about these, so each is decoded alone.
    assert track_bytes(toc, 3) == [MOST_PCM_BYTES] * 3


def test_no_more_audio_is_held_than_the_bound(monkeypatch: pytest.MonkeyPatch) -> None:
    """Counted from outside: what is decoded or being decoded, and not yet read."""
    monkeypatch.setattr(at_once, "files_at_once", lambda: 4)
    disc = _Disc([10] * 12)
    size = len(disc.pcm[disc.paths[0]])
    monkeypatch.setattr(decode_ahead, "MOST_PCM_BYTES", 3 * size)
    lock = threading.Lock()
    held, most = 0, 0

    def decode(path: Path) -> bytes:
        nonlocal held, most
        with lock:
            held += 1
            most = max(most, held)
        return disc.decode(path)

    toc = disc_toc_from_files(disc.paths, disc.samples)
    got: list[bytes] = []
    with disc_pcm(disc.paths, decode, toc) as pcm:
        for track in pcm:
            got.append(track)
            time.sleep(0.005)  # the reading is slower than the decoding
            with lock:
                held -= 1
    assert got == [disc.pcm[path] for path in disc.paths]
    assert 1 < most <= 3


def test_a_callers_own_pass_is_handed_back_as_it_is() -> None:
    """One whole-disc file, cut by the caller (TASKS R204): not ours to decode."""
    own: Iterable[bytes] = [b"one", b"two"]
    toc = disc_toc_from_files([Path("disc.flac")], lambda _p: 588 * 100)

    def never(_path: Path) -> bytes:
        raise AssertionError("a caller's own pass was decoded again")

    with disc_pcm([Path("disc.flac")], never, toc, lambda: own) as pcm:
        assert pcm is own
