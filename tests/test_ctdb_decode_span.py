"""The two seams Check an old rip added to the CTDB code (TASKS R204).

* ``ctdb.decode.decode_flac_span_to_pcm`` decodes one track's span of a
  whole-disc image; its two bounds are checked at the argv chokepoint, before
  anything is spawned, and they reach ``flac`` as ``--skip``/``--until``.
* ``ctdb.verify.verify_rip`` takes the disc's TOC and a PCM factory from a caller
  that already knows the disc, and then never builds a TOC from the files.
"""

from __future__ import annotations

import random
import subprocess
from pathlib import Path

import pytest

from platterpus.adapters.ctdb_client import CTDBClient, CtdbEntry, CtdbLookupResult
from platterpus.ctdb import decode
from platterpus.ctdb.crc import ctdb_crc
from platterpus.ctdb.toc import DiscToc
from platterpus.ctdb.verify import Verdict, verify_rip


def test_a_span_reaches_flac_as_skip_and_until(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(decode, "_which", lambda name: f"/usr/bin/{name}")
    seen: list[list[str]] = []

    def runner(argv: list[str]) -> subprocess.CompletedProcess[bytes]:
        seen.append(argv)
        return subprocess.CompletedProcess(argv, 0, stdout=b"\0" * 8, stderr=b"")

    assert (
        decode.decode_flac_span_to_pcm(Path("a.flac"), 588, 1176, runner) == b"\0" * 8
    )
    assert "--skip=588" in seen[0] and "--until=1176" in seen[0]
    assert seen[0][-1] == "a.flac"


@pytest.mark.parametrize(("skip", "until"), [(-1, 10), (10, 10), (10, 5), (True, 5)])
def test_a_bad_span_is_refused_before_anything_runs(skip: int, until: int) -> None:
    def runner(argv: list[str]) -> subprocess.CompletedProcess[bytes]:
        raise AssertionError("nothing may be spawned for a bad span")

    with pytest.raises(ValueError, match="decode span"):
        decode.decode_flac_span_to_pcm(Path("a.flac"), skip, until, runner)


def test_a_failed_span_decode_carries_flacs_words(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(decode, "_which", lambda name: f"/usr/bin/{name}")

    def runner(argv: list[str]) -> subprocess.CompletedProcess[bytes]:
        return subprocess.CompletedProcess(
            argv, 1, stdout=b"", stderr=b"ERROR: bad stream"
        )

    with pytest.raises(RuntimeError, match="bad stream"):
        decode.decode_flac_span_to_pcm(Path("a.flac"), 0, 588, runner)


class OneEntry(CTDBClient):
    def __init__(self, crc: int) -> None:
        self.crc = crc
        self.tocs: list[DiscToc] = []

    def lookup(self, toc: DiscToc) -> CtdbLookupResult:
        self.tocs.append(toc)
        return CtdbLookupResult((CtdbEntry(crc=self.crc, confidence=4),))


def test_verify_takes_a_given_toc_and_pcm_and_reads_no_files() -> None:
    frames = 40 * 588
    pcm = random.Random(4).randbytes(4 * frames)
    toc = DiscToc((150, 170), 190)
    client = OneEntry(ctdb_crc(pcm, 0) or 0)

    def no_files(_path: Path) -> int:
        raise AssertionError("the TOC was given; no file may be probed")

    result = verify_rip(
        [Path("Album.flac")],
        client,
        samples_probe=no_files,
        decoder=lambda _p: (_ for _ in ()).throw(AssertionError("no file decode")),
        toc=toc,
        pcm_chunks=lambda: iter([pcm[: 4 * 20 * 588], pcm[4 * 20 * 588 :]]),
    )
    assert client.tocs == [toc]
    assert result.verdict is Verdict.MATCH
    assert result.confidence == 4
