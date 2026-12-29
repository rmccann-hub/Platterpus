# SPDX-License-Identifier: GPL-3.0-only
"""Post-transcode verification of the DERIVED files (every format but FLAC).

The FLAC master is already proven bit-perfect off the disc (AccurateRip + CTDB)
and proven to decode cleanly (``flac --test`` via ``flac_verify``). This adapter
closes the last gap: proving the files we *derived* from that master are good
too — **honestly per format**, respecting Critical Rule #4's lossless/lossy line:

  * **WavPack** (``.wv``), **WAV**, **ALAC** (``.m4a``) and **AIFF** are
    LOSSLESS (``transcode.LOSSLESS_FORMATS``), so we prove *bit-identity*:
    decode both the derived file and its FLAC master to raw PCM and compare. If
    the PCM matches, the derived file carries exactly the disc's audio — the
    strongest guarantee there is. A mismatch is a real defect (flagged, never
    papered over).
  * **MP3**, **Opus** and **Vorbis** are LOSSY by design, so bit-identity is
    *impossible* and comparing it to the master would be dishonest. Instead we
    prove it **decodes cleanly end-to-end** (a full decode with no error) and is
    **complete** (one MP3 per master track). The report says exactly that: MP3
    verification proves decodability + completeness, NOT bit-identity.

**One tool, no new dependency (Critical Rule #6).** Everything routes through
``ffmpeg``, which is *already* the transcode encoder — so it is guaranteed
present whenever a derived file exists (if it were missing, the transcode would
have failed and there'd be nothing to verify). We decode each file to canonical
16-bit little-endian PCM (the CD format) and SHA-256 the stream; lossless
formats compare that digest against the master's, lossy formats only require it
to exist (a successful full decode). No ``wavpack``/``wvunpack`` decoder is
added — PCM byte-compare via the tool we already have is both the definitive
lossless proof and the fewest moving parts.

Best-effort and **never raises** — the rip already succeeded, so a missing tool
or an odd file is reported as a result, never an exception into the GUI.
"""

from __future__ import annotations

import enum
import hashlib
import logging
import subprocess
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from platterpus import after_rip_programs
from platterpus.adapters.at_once import run_at_once
from platterpus.adapters.transcode import LOSSLESS_FORMATS
from platterpus.tool_paths import resolve_tool

log = logging.getLogger(__name__)

_FFMPEG_BINARY: str = resolve_tool("ffmpeg")
# A full-album decode is slower than a single track; bound it so one wedged file
# can't hang the verify thread forever.
_DECODE_TIMEOUT_S: float = 600.0
# Read the decoded PCM off ffmpeg's stdout in chunks so a whole album's PCM
# (hundreds of MB) is hashed with bounded memory, never buffered whole.
_PCM_CHUNK: int = 1 << 20  # 1 MiB

# The lossless transcode targets — the ones we can (and must) prove bit-identical
# to the FLAC master. The lossy ones (MP3, Opus, Vorbis) are deliberately absent:
# they can't and shouldn't match. WAV isn't tagged/arted but its PCM payload is
# still lossless. One list, the transcode adapter's, so a format added there is
# proved the right way here the same day (TASKS R217).
_LOSSLESS_FORMATS: frozenset[str] = LOSSLESS_FORMATS


class _Digest(Protocol):
    """The part of a ``hashlib`` hash object the decoder feeds."""

    def update(self, data: bytes, /) -> None: ...

    def hexdigest(self) -> str: ...


# Decode a file to a PCM digest, or None if it couldn't be decoded. Injectable
# so tests never invoke a real ffmpeg.
PcmHasher = Callable[[Path], "str | None"]


class _Proof(enum.Enum):
    """What came of one derived file."""

    HELD = enum.auto()
    FAILED = enum.auto()  # it, or its master, could not be decoded
    DIFFERS = enum.auto()  # lossless, and not the master's audio


@dataclass(frozen=True)
class DerivedVerifyResult:
    """Outcome of verifying a set of derived files against the FLAC masters.

    ``fmt`` is the derived format; ``lossless`` says which proof was applied
    (bit-identity vs decode-clean). ``checked`` is how many derived files were
    verified and ``expected`` how many there should have been (one per master),
    so ``checked < expected`` means the transcode was incomplete. ``failures``
    are files that could not be decoded at all (or whose master wouldn't decode,
    so no comparison was possible); ``mismatches`` are LOSSLESS files whose PCM
    differs from the master — a genuine defect. ``error`` is set (and the rest
    empty) when the check couldn't run at all (e.g. ``ffmpeg`` missing, or no
    derived files found).
    """

    fmt: str = ""
    lossless: bool = False
    checked: int = 0
    expected: int = 0
    failures: tuple[Path, ...] = ()
    mismatches: tuple[Path, ...] = ()
    error: str = ""
    #: True when the verify gave up waiting for the transcode to finish
    #: (`workers.derived_verify_worker.TRANSCODE_WAIT_TIMED_OUT`), so ``error``
    #: says that and not "no files found". Report schema 40.
    timed_out_waiting_for_transcode: bool = False

    @property
    def ran(self) -> bool:
        return not self.error

    @property
    def complete(self) -> bool:
        """Every master got a derived file that we verified."""
        return self.checked == self.expected and self.expected > 0

    @property
    def ok(self) -> bool:
        """Ran, verified at least one file, and nothing failed/mismatched/missing.

        For a lossless format this means every derived file is bit-identical to
        its master; for MP3 it means every one decoded cleanly and the set is
        complete. It never means "MP3 is bit-identical" — that's not claimed."""
        return self.ran and not self.failures and not self.mismatches and self.complete


def _kill_and_reap(proc: subprocess.Popen[bytes]) -> None:
    """Kill a decode subprocess AND wait for it, so we never leave a zombie.

    ``kill()`` alone only sends the signal; without a ``wait()`` the child stays
    a zombie (defunct) until GC eventually reaps it — and across an album's worth
    of timeouts those would accumulate (review-confirmed leak). Bounded + guarded
    so reaping can't itself hang or raise.
    """
    try:
        proc.kill()
    except OSError:
        pass
    try:
        proc.wait(timeout=5.0)
    except Exception:  # noqa: BLE001, S110 — reaping is best-effort; never raise
        pass


def _default_hasher(
    path: Path, *, binary: str = _FFMPEG_BINARY, digest: _Digest | None = None
) -> str | None:
    """Decode ``path`` to canonical 16-bit LE PCM via ffmpeg and SHA-256 it.

    Returns the hex digest, or None if the file could not be decoded (missing
    binary, non-zero exit, timeout, or read error). Streams the PCM in chunks so
    a full album is hashed with bounded memory. Never raises.

    ``digest`` (a ``hashlib.sha256()`` object) is fed instead of a fresh one, so
    several files hash as ONE stream: :func:`pcm_digest_of_files`.
    """
    argv = [
        binary,
        "-nostdin",
        "-v",
        "error",
        "-i",
        str(path),
        "-map",
        "0:a",  # audio only — ignore any embedded cover
        "-f",
        "s16le",  # canonical CD PCM: 16-bit little-endian
        "-",  # write the raw PCM to stdout
    ]
    digest = digest if digest is not None else hashlib.sha256()
    job = after_rip_programs.job()
    if job.cancelled:
        return None  # the window is closing: no more is started (TASKS R522)
    try:
        proc = subprocess.Popen(  # noqa: S603 — a list argv built here: the decoder and our own file path, no shell
            argv,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            start_new_session=True,  # `job.watching` signals its whole group
        )
    except (FileNotFoundError, OSError) as exc:
        log.warning("derived-verify: could not launch %s: %s", binary, exc)
        return None
    assert proc.stdout is not None  # noqa: S101 — narrows for mypy; stdout=PIPE above guarantees it
    # Wall-clock deadline for the WHOLE decode. `proc.wait(timeout=…)` alone only
    # bounds the wait *after* stdout hits EOF — but a stalled ffmpeg can hold the
    # pipe open without producing EOF, so the read() loop below would block
    # forever and never reach that wait (#27). A watchdog timer kills the process
    # on the deadline; killing it closes its stdout, so the blocked read returns
    # EOF and the loop unwinds. `timed_out` records that this happened.
    timed_out = threading.Event()

    def _on_deadline() -> None:
        timed_out.set()
        try:
            proc.kill()
        except OSError:  # already gone — nothing to signal
            pass

    watchdog = threading.Timer(_DECODE_TIMEOUT_S, _on_deadline)
    watchdog.start()
    try:
        with job.watching(proc):
            while True:
                chunk = proc.stdout.read(_PCM_CHUNK)
                if not chunk:
                    break
                digest.update(chunk)
            # The read loop has ended (real EOF, or the watchdog closed the pipe), so
            # the process is exiting; this wait just reaps it and shouldn't linger.
            rc = proc.wait(timeout=_DECODE_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        log.warning("derived-verify: decode timed out on %s", path)
        _kill_and_reap(proc)
        return None
    except OSError as exc:
        log.warning("derived-verify: decode read failed on %s: %s", path, exc)
        _kill_and_reap(proc)
        return None
    finally:
        watchdog.cancel()
        proc.stdout.close()
    if timed_out.is_set():
        # The watchdog fired mid-decode — a stalled ffmpeg. Ensure it's reaped
        # (kill already sent) and report "couldn't verify" rather than trust a
        # partial digest.
        log.warning("derived-verify: decode exceeded deadline on %s", path)
        _kill_and_reap(proc)
        return None
    if rc != 0 and job.cancelled:
        log.info("derived-verify: %s was not read to the end: we are closing", path)
        return None
    if rc != 0:
        # Don't swallow the failure silently. (stderr is left at DEVNULL rather
        # than PIPE: this streams a whole album's PCM on stdout, and draining a
        # second full pipe here could deadlock — so we log the exit code + file,
        # which is enough to diagnose a bad decode from the log.)
        log.warning("derived-verify: ffmpeg decode failed (rc=%s) on %s", rc, path)
        return None
    return digest.hexdigest()


def pcm_digest_of_files(
    paths: Sequence[Path], *, binary: str = _FFMPEG_BINARY
) -> str | None:
    """SHA-256 of the decoded PCM of ``paths`` played end to end, or None.

    The audio a whole-disc image of these files must hold (TASKS R201,
    ``disc_image.py``): hashed as one stream, so it equals the image's own
    digest exactly when the image is the files joined sample for sample. None
    when any file does not decode, since part of a stream proves nothing.
    """
    if not paths:
        return None
    digest = hashlib.sha256()
    for path in paths:
        if _default_hasher(path, binary=binary, digest=digest) is None:
            return None
    return digest.hexdigest()


def verify_derived_files(
    pairs: Sequence[tuple[Path, Path]],
    *,
    fmt: str,
    expected: int | None = None,
    hasher: PcmHasher | None = None,
) -> DerivedVerifyResult:
    """Verify each ``(derived, master)`` pair per ``fmt``; return a result.

    ``pairs`` maps each derived file to the FLAC master it was made from.
    ``expected`` is how many masters there are (defaults to ``len(pairs)``); a
    smaller ``len(pairs)`` means some masters had no derived file (incomplete
    transcode). ``hasher`` is injected in tests; production decodes via ffmpeg.

    Lossless formats (WAV/WavPack) require the derived PCM to equal the master's
    (proof of bit-identity); MP3 only requires the derived file to decode
    cleanly (proof of decodability, since a lossy file can't match the master).
    A few pairs at a time, so ``hasher`` is called from several threads.
    Never raises — a decode that can't run marks the file, never throws.
    """
    lossless = fmt in _LOSSLESS_FORMATS
    total_expected = expected if expected is not None else len(pairs)
    hash_fn = hasher or _default_hasher
    if not pairs:
        return DerivedVerifyResult(
            fmt=fmt,
            lossless=lossless,
            expected=total_expected,
            error=f"no {fmt} files found to verify",
        )

    def hashed(path: Path) -> str | None:
        try:
            return hash_fn(path)
        except Exception:  # noqa: BLE001 — a verifier must never crash the GUI
            log.exception("derived-verify: hashing %s crashed", path)
            return None

    def check(pair: tuple[Path, Path]) -> _Proof:
        derived, master = pair
        made = hashed(derived)
        if made is None:
            return _Proof.FAILED  # the derived file does not decode at all
        if not lossless:
            # MP3 (lossy): a clean full decode is all we can honestly assert.
            return _Proof.HELD
        # Lossless: prove bit-identity against the master's PCM.
        original = hashed(master)
        if original is None:
            # Can't compare if the master won't decode: a failure to verify, not a
            # mismatch, because we don't know that the derived file is wrong.
            return _Proof.FAILED
        return _Proof.HELD if made == original else _Proof.DIFFERS

    # A few at a time (TASKS R512), the answers in the files' order.
    proofs = list(zip(pairs, run_at_once(check, pairs), strict=True))
    failures = [pair[0] for pair, proof in proofs if proof is _Proof.FAILED]
    mismatches = [pair[0] for pair, proof in proofs if proof is _Proof.DIFFERS]
    checked = len(pairs) - len(failures)
    return DerivedVerifyResult(
        fmt=fmt,
        lossless=lossless,
        checked=checked,
        expected=total_expected,
        failures=tuple(failures),
        mismatches=tuple(mismatches),
    )
