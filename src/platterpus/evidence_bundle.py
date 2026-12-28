"""One file to send: the post-rip evidence bundle.

**Why this module exists.** Every rip already leaves a complete paper trail —
the app log, cyanrip's own log, the EAC-compatible export, the `.cue`, the
`.platterpus.json` report, the addendum — and until now the person reporting a
problem had to *find* those files, decide which mattered, select them, compress
them and upload the result. The maintainer's words (2026-08-19): *"why make me
bundle it into one compressed file? … this should be on a successful rip, a
partial, a canceled, a failed, etc. so i only need to upload 1 file here."*

That is the same rule `CLAUDE.md` already states about handing back instruction
files: **every manual step in a reporting procedure is a thing the software was
supposed to do.** `rig_session.sh` had already learned it and ends by building
one archive; an ordinary rip had not.

Four properties, each of which is a rule this project has paid for:

1. **It runs on EVERY outcome, not just the good one.** Success, partial,
   cancelled and failed all produce a bundle. The failed and cancelled rips are
   the ones somebody actually needs to send, and they are exactly the paths a
   "write the report when we finish nicely" design skips.

2. **No audio, ever, by allowlist.** Critical rule #8 forbids copyrighted media
   leaving the machine in something we generate. The filter here is an
   **allowlist of extensions**, not a denylist of audio ones, because a denylist
   is wrong the first time a format nobody listed appears — it fails *open*, and
   the failure is silent. Anything not on the list is excluded and **counted in
   the manifest**, so an exclusion is visible rather than invisible.

3. **Every omission is named.** A file that was missing, unreadable, too big or
   the wrong type gets a manifest row saying so. *A silent truncation reads as
   completeness* (`CLAUDE.md`) — a bundle that quietly contains eight of eleven
   artifacts looks exactly like a complete one, and the reader draws conclusions
   from the absence.

4. **It never raises.** A bundle is a convenience wrapped around a rip that has
   already finished; a bug in it must not surface as a crash after a successful
   rip. Failures come back in :attr:`BundleResult.error` for the caller to log
   and show.

This module is deliberately **Qt-free and side-effect-light** so it is testable
without a GUI: the caller passes in whatever text it wants embedded (the
diagnostics blob, for instance) rather than this module reaching into the UI for
it. Threading is the caller's job too — see
``main_window_rip._arm_evidence_bundle`` → ``_launch_evidence_bundle``, which runs it on a daemon
thread because gzipping a 4 MB log is not a GUI-thread operation.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import logging
import re
import tarfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from platterpus.build_info import build_fingerprint
from platterpus.bundle_integrity import (
    drive_serials_section,
    home_folders_section,
    sha256_section,
)
from platterpus.drive_serial import this_machines_drive_serials
from platterpus.export_identity import local_names, this_machines_hostnames
from platterpus.export_redaction import (
    Redaction,
    redact_all,
    redact_member,
    this_machines_homes,
)
from platterpus.paths import PROBLEM_LOG_NAME
from platterpus.send_folder import REPORT_BUNDLE_KIND

log = logging.getLogger(__name__)

#: Extensions that may enter a bundle. **Allowlist, not denylist** — see the
#: module docstring. Everything here is text or structured text; none of it can
#: carry audio. `.txt` covers the app log and its rotations, `.log` the ripper's
#: own and the EAC export, `.json` the report and the argv probe, `.cue` the cue
#: sheet, `.md5`/`.sha256` the checksum sidecars, `.toml` the config, `.jsonl`
#: the drive-speed history (one JSON object per line, beside the app log; every
#: bundle missed it until the owner had to upload it by hand, TASKS R270).
ALLOWED_SUFFIXES: Final[frozenset[str]] = frozenset(
    {".txt", ".log", ".json", ".jsonl", ".cue", ".md5", ".sha256", ".toml", ".md"}
)

#: Extra types admitted from **directories the caller names explicitly**, and
#: from nowhere else. Today that means the test-script run folder, whose PNGs are
#: screenshots *this program took of its own window*.
#:
#: **Why this is not simply added to the list above.** An album folder routinely
#: contains `cover.jpg` / `folder.png` — record-label artwork, which is exactly
#: the copyrighted media Critical rule #8 is about. Widening the global allowlist
#: to carry our own screenshots would sweep that in as a side effect, silently,
#: on every rip. So the widening is scoped to the directories a caller opts in,
#: and the album folder is never one of them.
EXTRA_DIR_SUFFIXES: Final[frozenset[str]] = ALLOWED_SUFFIXES | frozenset({".png"})

#: A rotated log is `log.txt.1`, `problems.txt.2`… — a numeric suffix, so the check
#: above sees `.1` and would refuse it. Names matching this are admitted on the
#: strength of their *stem* instead.
_ROTATION_STEMS: Final[tuple[str, ...]] = ("log.txt", PROBLEM_LOG_NAME)

#: Per-file cap before head/tail elision kicks in. Generous, because gzip does
#: most of the work; the cap exists to stop one pathological file (a runaway
#: debug log) making the bundle unsendable.
MAX_FILE_BYTES: Final[int] = 16 * 1024 * 1024

#: How much of an over-cap file to keep from each end. **Both ends**, because a
#: tool's fatal message is the last thing it prints and a head-only cap drops
#: precisely the line that explains the failure (`CLAUDE.md`).
_KEEP_HEAD_BYTES: Final[int] = 6 * 1024 * 1024
_KEEP_TAIL_BYTES: Final[int] = 6 * 1024 * 1024

#: Cap on the whole bundle's *uncompressed* payload, enforced as files are
#: admitted. The per-file cap alone does not bound the archive: the app log
#: rotates, so a busy machine can present `log.txt` plus five `log.txt.N` — six
#: files, each allowed 16 MiB, before the album folder is even reached. Files past
#: the budget are refused **with a counted reason in the manifest**, never dropped
#: silently, because a bundle that is quietly missing the rotation containing the
#: failure reads exactly like a complete one.
MAX_TOTAL_BYTES: Final[int] = 64 * 1024 * 1024

#: The same cap for a TEST RUN's bundle (``run_bundle=True``), larger on purpose
#: (TASKS R355, "every rip's log in the bundle", 2026-12-14). A Full acceptance
#: run makes well over a hundred rips, and their reports alone (0.8 to 5.4 MB
#: each on the 2026-12-13 rerun) outgrow 64 MiB, so a run's bundle refused the
#: last of them. Every rip's text logs and `-j` records still come first
#: (:func:`_collect`), so they are carried whatever this is; this lets the
#: reports and the session's own files follow them. Text compresses about ten to
#: one, so the archive stays a sendable size; the per-file cap still bounds any
#: one file.
MAX_RUN_TOTAL_BYTES: Final[int] = 256 * 1024 * 1024

#: The suffix of the album-folder files that go in AFTER every folder's logs,
#: the records and the session's own files: the rip reports, which are the
#: largest text an album holds (they embed the logs beside them). Everything
#: else an album folder may contribute (its logs, cue sheet, checksums, the
#: auto-fix addendum) is small and goes first (TASKS R355).
_LARGE_ALBUM_SUFFIX: Final[str] = ".json"

#: How many bundles to keep in the destination directory. One archive per rip
#: end-state, each carrying a copy of the app log, is real disk on a library-sized
#: session; nobody should have to sweep a cache directory by hand. Generous
#: because these are evidence — the point is bounding unlimited growth, not being
#: frugal — and pruning only ever removes files matching the exact name this
#: module generates (see :func:`prune_bundles`).
MAX_BUNDLES_KEPT: Final[int] = 20


@dataclass(frozen=True)
class BundleEntry:
    """One file the bundle considered, and what became of it."""

    name: str
    source: str
    included: bool
    reason: str
    bytes_written: int = 0
    #: SHA-256 (lowercase hex) of the bytes WRITTEN into the archive for this
    #: member — the bytes a receiver extracts, not the file on disk. Empty for a
    #: file that was not included. `bundle_integrity.sha256_section` says why the
    #: hash is of the written bytes and what that means for a bounded file.
    sha256: str = ""
    #: Home-folder paths replaced with ``~`` as this member was written (S10).
    home_paths_replaced: int = 0
    #: SHA-256 of the member BEFORE the replacement, so a receiver holding the
    #: original (the rig, or the report's own ``artifacts.<x>.sha256``) can still
    #: match it. Empty when nothing was replaced, because then it equals ``sha256``.
    sha256_before_replacement: str = ""
    #: Non-empty when the member was deliberately written byte for byte although
    #: it names a home folder; the sentence says why (its bytes are signed).
    kept_as_written: str = ""
    #: Home-folder paths left in a member kept as written.
    home_paths_left: int = 0
    #: ``HANDSHAKE-`` wire lines copied unchanged although they named a home.
    wire_lines_kept: int = 0
    #: Hostnames replaced with ``host``, and the owner's names with ``the owner``,
    #: as this member was written (R16). In a member kept as written: left in it.
    hostnames_replaced: int = 0
    names_replaced: int = 0
    #: Drive serial numbers masked with ``*`` (R407), and whether that left a
    #: signed log in this member no longer passing its own check.
    drive_serials_masked: int = 0
    serial_broke_signature: bool = False


@dataclass
class BundleResult:
    """What :func:`build_bundle` produced. Never an exception — always this."""

    path: Path | None = None
    entries: list[BundleEntry] = field(default_factory=list)
    error: str = ""

    @property
    def included(self) -> list[BundleEntry]:
        return [e for e in self.entries if e.included]

    @property
    def skipped(self) -> list[BundleEntry]:
        return [e for e in self.entries if not e.included]

    @property
    def ok(self) -> bool:
        return self.path is not None and not self.error


def stamp_slug(stamp: str) -> str:
    """A run's time in the cross-machine spelling: ``20261228t031320z``. Pure.

    The one place it is made, for a run's folder and for its file to send, which are
    matched by it. An ISO time's ``+00:00`` is the ``z`` it means: written out, it gave
    a script's file the name ``…20261123t2349480000.tar.gz``, which matched no folder
    (TASKS R510).
    """
    text = re.sub(r"\+00:?00$", "z", stamp.strip().lower())
    return "".join(ch for ch in text if ch.isascii() and ch.isalnum())


def bundle_filename(stamp: str, kind: str = "bundle") -> str:
    """The archive's name, in the cross-machine artifact spelling.

    ASCII letters and digits only — no hyphens, no underscores, no spaces
    (`CLAUDE.md` → *Artifact filenames that cross machines*). A rig run was
    lost to exactly this: the same artifact was `round08joint.txt` on one disk
    and `round-08-joint.txt` in the instructions written for it, and a path is an
    exact-match string. This file is going to be named in a chat message and
    typed into a file dialog, so it gets the same treatment.

    ``kind`` says WHAT the bundle is (TASKS R270): `send_folder.REPORT_BUNDLE_KIND`
    for a rip's report bundle, or the test's name through `send_folder.bundle_kind`
    for a test bundle, so ``platterpusDisccensus20261205t161014z.tar.gz`` says what it
    is and when. The capital that starts it is the one case the convention
    allows, the way the fork's lap names carry ``FROM`` and ``TO`` (§7.7l of
    `docs/cyanrip-handshake.md`). The default, ``bundle``, is the name every
    bundle carried before R270, kept so older bundles still read as ours.

    `stamp` is supplied by the caller rather than read from the clock here, so a
    test can pin the name.
    """
    word = "".join(ch for ch in kind if ch.isascii() and ch.isalpha()) or "bundle"
    return f"platterpus{word}{stamp_slug(stamp)}.tar.gz"


#: First bytes of the audio containers a rip folder can hold. **This is a
#: DENYLIST, and it is deliberately the second layer, never the first** — the
#: allowlist above is what admits a file; this only refuses one that got past it
#: by name. A denylist alone fails open on the format nobody listed, which is why
#: `ALLOWED_SUFFIXES` exists; a name test alone cannot see what is *inside* a
#: file, which is why this does. The two fail in opposite directions, so a file
#: has to satisfy both.
#:
#: Every signature is anchored at a fixed offset and is 3–4 bytes, which no log,
#: cue sheet, JSON report or checksum sidecar begins with. `RIFF`/`FORM` are the
#: containers WAV and AIFF live in; refusing anything RIFF-headed that arrived
#: named `.log` is right whatever else it might have been.
_AUDIO_MAGIC: Final[tuple[tuple[int, bytes, str], ...]] = (
    (0, b"fLaC", "FLAC"),
    (0, b"OggS", "Ogg (Vorbis/Opus/FLAC)"),
    (0, b"wvpk", "WavPack"),
    (0, b"MAC ", "Monkey's Audio"),
    (0, b"RIFF", "a RIFF container (WAV lives in one)"),
    (0, b"FORM", "an IFF container (AIFF lives in one)"),
    (0, b"ID3", "MP3 (ID3v2 tag)"),
    (0, b"DSD ", "DSF"),
    (0, b".snd", "Sun/NeXT audio"),
    (0, b"\xff\xfb", "MP3 (MPEG audio frame)"),
    (0, b"\xff\xf3", "MP3 (MPEG audio frame)"),
    (0, b"\xff\xf2", "MP3 (MPEG audio frame)"),
    (0, b"\xff\xf1", "AAC (ADTS frame)"),
    (4, b"ftyp", "an MP4/M4A container"),
)

#: Enough head bytes to test every signature above (the deepest starts at 4).
_MAGIC_SNIFF_BYTES: Final[int] = 12


def _audio_signature(head: bytes) -> str:
    """Name the audio format these first bytes are, or ``""``. Pure; never raises."""
    for offset, magic, label in _AUDIO_MAGIC:
        if head[offset : offset + len(magic)] == magic:
            return label
    return ""


def _name_is_allowed(path: Path, permitted: frozenset[str]) -> tuple[bool, str]:
    """The NAME half of the check, on its own so a symlink's target gets it too."""
    if path.suffix.lower() in permitted:
        return True, ""
    # `log.txt.3` — a rotation. Its suffix is `.3`; judge it by the stem.
    for stem in _ROTATION_STEMS:
        if path.name.startswith(stem + ".") and path.name[len(stem) + 1 :].isdigit():
            return True, ""
    return False, (
        f"excluded: {path.suffix or '(no extension)'!r} is not one of the types "
        "this part of the bundle may contain (audio and everything else is "
        "refused by allowlist — Critical rule #8)"
    )


def _is_allowed(
    path: Path, permitted: frozenset[str] = ALLOWED_SUFFIXES
) -> tuple[bool, str]:
    """May this file enter the bundle? Returns (verdict, reason-if-not).

    `permitted` defaults to the strict text-only set. The caller widens it ONLY
    for directories it named explicitly (see `EXTRA_DIR_SUFFIXES`); the album
    folder is always judged by the default, because that is where record-label
    artwork lives.

    **A NAME TEST CANNOT SEE THROUGH A LINK.** Everything below the name check
    reads the file by *content* (`_read_bounded` opens it), so a symlink called
    `notes.log` pointing at `track01.flac` used to be admitted on the strength of
    the link's own name and archived with the track's bytes in it. Critical rule
    #8 is absolute about what may leave the machine, so the link is judged by the
    name of the file it actually points at as well as by its own.

    The legitimate case is kept, and it is a real one: an operator may symlink
    the app log (`paths.LOG_PATH`) at storage elsewhere. That link resolves to a
    `.txt` and still passes. What is refused is a link whose *target* the
    allowlist would not have taken — which is exactly the smuggling shape and
    nothing else.

    (Named by constant rather than spelled out, because
    `tests/test_failure_surfaces.py::test_no_module_hardcodes_the_log_path_literal`
    sweeps for that literal and is right to: a path written into a module is a
    path that goes stale when the real one moves, and a docstring goes stale just
    as silently as code.)
    """
    allowed, why = _name_is_allowed(path, permitted)
    if not allowed:
        return False, why
    try:
        if not path.is_symlink():
            return True, ""
        target = path.resolve()
    except (OSError, RuntimeError) as exc:
        # A symlink loop raised `RuntimeError` before Python 3.13 and `OSError`
        # after, so both are caught. Unresolvable means we cannot say what would
        # be read, and "cannot say" is refused rather than guessed.
        return False, (
            f"excluded: {path.name!r} is a symbolic link that could not be "
            f"resolved ({exc}), so what its bytes would be is unknown — refused "
            "rather than guessed (Critical rule #8)"
        )
    target_allowed, _ = _name_is_allowed(target, permitted)
    if not target_allowed:
        return False, (
            f"excluded: {path.name!r} is a symbolic link to {target}. The link's "
            "own name passes the allowlist and the file whose bytes would be read "
            f"is {target.suffix or '(no extension)'!r}, which does not — a name "
            "test cannot see through a link (Critical rule #8)"
        )
    return True, ""


def _read_bounded(path: Path) -> tuple[bytes, str]:
    """Read a file, keeping head AND tail if it is over the cap.

    The elision is marked inline with the byte count it dropped, so a reader can
    tell a bounded file from a complete one. A cap that hides itself turns a
    partial artifact into a confident one.
    """
    size = path.stat().st_size
    if size <= MAX_FILE_BYTES:
        return path.read_bytes(), ""
    with path.open("rb") as handle:
        head = handle.read(_KEEP_HEAD_BYTES)
        handle.seek(size - _KEEP_TAIL_BYTES)
        tail = handle.read(_KEEP_TAIL_BYTES)
    dropped = size - len(head) - len(tail)
    marker = (
        f"\n\n===== platterpus: {dropped} byte(s) elided from the middle of a "
        f"{size}-byte file; the first {len(head)} and last {len(tail)} bytes are "
        "kept =====\n\n"
    ).encode()
    note = f"bounded: {dropped} byte(s) elided from the middle (file was {size})"
    return head + marker + tail, note


def album_prefixes(album_dirs: Sequence[Path]) -> list[tuple[str, Path]]:
    """Give each album folder a DISTINCT archive prefix. Pure; no disk access.

    **Why this is its own function rather than an f-string in the loop.** With
    one album folder the prefix could be the constant ``album``. With several —
    an acceptance run rips the same disc repeatedly under different settings —
    two folders routinely contain a file at the same relative path (``rip.log``,
    ``cover.jpg``). ``tarfile`` does not refuse a duplicate member name: it
    writes both, and extraction keeps whichever landed last. So the failure mode
    is not an error, it is **one album silently replacing another inside an
    archive that still opens and still lists** — the exact shape `CLAUDE.md`
    names when it says *a silent truncation reads as completeness*.

    So the prefix is the folder's own name, and a name that repeats is
    disambiguated with an index rather than allowed to collide. The index is
    positional and therefore stable for a given input order, which keeps the
    archive reproducible.

    **The single-folder case keeps the layout it has always had** — a bare
    ``album/<relative path>``, no folder name inserted. That is not tidiness: an
    ordinary rip's bundle is an artifact people already have, and quietly moving
    every member one directory deeper because a *different* caller now passes
    two folders would be a breaking change made as a side effect. The prefix
    appears only when there is genuinely something to disambiguate.
    """
    if len(album_dirs) <= 1:
        return [("", directory) for directory in album_dirs]
    prefixes: list[tuple[str, Path]] = []
    seen: dict[str, int] = {}
    for index, directory in enumerate(album_dirs):
        base = _member_component(directory.name) or f"album{index}"
        count = seen.get(base, 0)
        seen[base] = count + 1
        prefixes.append((base if count == 0 else f"{base}-{count + 1}", directory))
    return prefixes


#: Longest album-folder component we put in an archive member name, and the
#: marker that stands in for whatever a longer one elides.
#:
#: The marker is inside the safe character set on purpose — it survives the
#: substitution above rather than being rewritten by it.
MEMBER_COMPONENT_MAX: Final[int] = 64
MEMBER_ELISION: Final[str] = "__"


def _member_component(name: str) -> str:
    """One path component, reduced to what is safe inside an archive name.

    An album folder is named from MusicBrainz metadata, so it can contain
    anything a title can — including ``/`` lookalikes, control characters and a
    leading ``..``. None of that may reach a member name.

    **Over-long names are elided in the MIDDLE, keeping head and tail.** This was
    ``cleaned[:64]`` until the 2026-09-12 acceptance run, where it quietly did two
    things at once to a 71-character album folder:

    1. **It dropped the build tag.** The name ended
       ``…platterpus-fork-gfe4d2c4`` and the member ended ``…platterpus-fork-g``
       — the sha, the part that says *which binary made this*, is the last thing
       in the name and so the first thing a tail-cut loses. `CLAUDE.md` requires
       an artifact to say which build produced it, and the folder a person
       unpacks had stopped doing so.
    2. **It then CAUSED a collision.** Two genuinely different rips — one written
       to ``{album}`` and one to ``{album} (2)``, because the app had detected the
       first — differ only in a suffix, so both truncated to the same 64
       characters and the de-duplicator appended ``-2``. The distinction the
       directory name carried was destroyed and then papered over by a mechanism
       that looks like it is disambiguating duplicates.

    Head-and-tail is this project's own rule for bounded output, written for
    exactly this failure: *"a tool's fatal message is the last thing it prints,
    so a head-only cap drops precisely the line that explains the failure"*. An
    album folder puts its most identifying content — build tag, disambiguating
    suffix — at the end for the same structural reason.

    Neither the archival records nor the audio were ever affected: every file
    *inside* the folder kept its full name, and the rip's own log, cue and report
    carry the complete build tag. This is the bundle's index being less
    informative than the things it indexes.
    """
    cleaned = "".join(ch if ch.isalnum() or ch in "-_. " else "_" for ch in name)
    cleaned = cleaned.strip(". ")
    if len(cleaned) <= MEMBER_COMPONENT_MAX:
        return cleaned
    # Split the remaining budget head-heavy: the head carries the album title a
    # person scans for, the tail carries what distinguishes one rip from another.
    budget = MEMBER_COMPONENT_MAX - len(MEMBER_ELISION)
    tail = budget // 3
    head = budget - tail
    return f"{cleaned[:head]}{MEMBER_ELISION}{cleaned[-tail:]}".strip(". ")


@dataclass(frozen=True)
class _Plan:
    """What :func:`_collect` decided: the candidates AND the refusals it already
    knows about.

    The refusals travel back rather than being handled where they were noticed,
    because the manifest is written from ONE finished classification. A directory
    that was not there is the same kind of finding as a file that was the wrong
    type, and both have to reach the same list or the second one reads as the
    whole story.
    """

    candidates: list[tuple[str, Path, frozenset[str]]]
    refusals: list[BundleEntry]
    #: Album folders that could not be walked, so the manifest's album block can
    #: mark them instead of claiming they were archived.
    missing_album_dirs: list[Path]


def _missing_dir_reason(kind: str, directory: Path) -> str:
    """Why a named directory contributed nothing — as a sentence, not a silence.

    Distinguishes *not there* from *there but not a directory*, because those are
    different findings: the first is a folder that moved, was deleted or lives on
    something unmounted; the second is a caller pointing at a file.
    """
    exists = directory.exists()
    what = (
        "it exists but is not a directory"
        if exists
        else "it was not there when the bundle was written — moved, deleted or on "
        "something no longer mounted"
    )
    return (
        # THE PATH IS IN THE REASON, and it has to be. The manifest renders an
        # excluded row as `name  reason`, and a missing directory's `name` is its
        # archive prefix — `album`, or whatever the caller keyed `extra_dirs` by.
        # Those identify a SLOT, not a folder, so a reader of a bundle from an
        # eight-rip acceptance session would learn that "an album folder" was
        # absent without learning WHICH. Naming the omission is the requirement;
        # naming it unidentifiably is the same silence one step further on.
        f"excluded: nothing from this {kind} ({directory}) is in the archive "
        f"because {what}. It is named here rather than skipped silently, because "
        "a bundle quietly missing a whole folder reads exactly like a complete one."
    )


def _collect(
    album_dirs: Sequence[Path],
    log_dir: Path,
    extra_dirs: Mapping[str, Path] | None = None,
    files: Mapping[str, Path] | None = None,
) -> _Plan:
    """Decide what to look for. Returns candidates plus the refusals it found.

    **THE ORDER IS THE BUDGET.** :data:`MAX_TOTAL_BYTES` is spent walking this
    list, so whatever sorts last is what gets refused when the archive fills.
    That makes this function's ordering a decision about *which evidence
    survives*, not a detail.

    The order is: the **current** app log, then every album folder's small text
    files (its logs, cue sheet, checksums), then the files the caller named one
    by one (the rips' `-j` records), then the caller's extra directories, then
    every album folder's reports (``.json``), then the app log's **rotations**.

    **Logs before reports** (TASKS R355, 2026-12-14: *every rip's log in the
    bundle*). A Full acceptance run makes over a hundred rips; each report is up
    to a few megabytes and embeds the logs beside it, so walking each folder
    whole let the early folders' reports spend the budget the late folders' logs
    needed. Every rip's log and record now comes first, then the session's own
    files (the transcript says whether the run passed), then the reports.

    The current log stays first for the reason it always did — it is the one
    artifact that exists for *every* outcome, including the runs that produced no
    album folder at all, which are precisely the failures worth sending.

    The rotations moved to last on 2026-08-29, and the numbers are why. The
    handler is ``maxBytes=8 MiB, backupCount=10``, so ``applog/`` can present
    **88 MiB** against a **64 MiB** budget — and it was collected in one block,
    ahead of everything. A long acceptance run could therefore spend the entire
    archive on log rotations and refuse **every rip folder**: the bundle would
    contain no rip log, no cue sheet, no report and no checksum, which is the
    whole evidence the run exists to produce. Each refusal writes a manifest
    line, so it was never *silent* — but "not silent" is a poor second to "not
    lost", and a reader who receives that archive has a file that looks complete
    and answers nothing.

    A rotation is old context; the disc is the point. Ordering costs nothing and
    needs no new cap, which is why it is the fix rather than a reserved share
    per category — a share is another number to get wrong, and this needed none.

    The third element travels with each candidate rather than being decided at
    the point of the check, so a file's permission is fixed by *where it came
    from*. That is what stops the widened image rule leaking onto the album
    folder: there is no code path where an album file is judged by anything but
    the strict set — and that stays true for N folders exactly as it was for one,
    because the strict set is written at each append rather than chosen later.

    **A DIRECTORY THAT IS NOT THERE IS A REFUSAL, NOT A `continue`.** An album
    folder can vanish between the rip and the bundle — the library-filing step
    moves it, a user deletes it, a share unmounts — and the manifest lists every
    path in ``album_dirs`` under a heading saying they were archived. Skipping it
    silently made that heading a false claim, in the module whose own third
    property is that every omission is named. One exception, stated rather than
    left implicit: ``log_dir`` keeps its plain skip, because a caller may pass
    ``os.devnull`` to disable the sweep deliberately (``test_session._NO_LOG_SWEEP``
    does, so the session's log arrives once through ``sources`` instead of twice).
    Reporting that as a missing directory would put an invented omission in every
    acceptance-session bundle — every word accurate and the message wrong.
    """
    found: list[tuple[str, Path, frozenset[str]]] = []
    refusals: list[BundleEntry] = []
    missing_album_dirs: list[Path] = []
    rotations: list[tuple[str, Path, frozenset[str]]] = []
    # The album folders' reports, walked after the records and extra dirs (above).
    album_reports: list[tuple[str, Path, frozenset[str]]] = []
    if log_dir.is_dir():
        for entry in sorted(log_dir.iterdir()):
            if not entry.is_file():
                continue
            row = (f"applog/{entry.name}", entry, ALLOWED_SUFFIXES)
            # `log.txt` is current; `log.txt.1`, `log.txt.2`… are its rotations.
            # Keyed on the same stems `_is_allowed` uses, so "what counts as a
            # rotation" has one definition rather than two that can disagree.
            if any(entry.name.startswith(f"{stem}.") for stem in _ROTATION_STEMS):
                rotations.append(row)
            else:
                found.append(row)
    for prefix, album_dir in album_prefixes(album_dirs):
        head = f"album/{prefix}" if prefix else "album"
        if not album_dir.is_dir():
            missing_album_dirs.append(album_dir)
            refusals.append(
                BundleEntry(
                    head,
                    str(album_dir),
                    False,
                    _missing_dir_reason("album folder", album_dir),
                )
            )
            continue
        for entry in sorted(album_dir.rglob("*")):
            if entry.is_file():
                relative = entry.relative_to(album_dir)
                row = (f"{head}/{relative.as_posix()}", entry, ALLOWED_SUFFIXES)
                if entry.suffix.lower() == _LARGE_ALBUM_SUFFIX:
                    album_reports.append(row)
                else:
                    found.append(row)
    # Single files, under the STRICT set: today the rip's `-j` records, which
    # cyanrip writes in the rips root (`diagnostics_record`). One that is not
    # there is named, like a missing folder, never skipped.
    for name, path in sorted((files or {}).items()):
        try:
            present = path.is_file()
        except OSError:
            present = False
        if present:
            found.append((name, path, ALLOWED_SUFFIXES))
        else:
            refusals.append(
                BundleEntry(name, str(path), False, _missing_file_reason(path))
            )
    for prefix, directory in sorted((extra_dirs or {}).items()):
        if not directory.is_dir():
            # Same reasoning as the album folder above: the caller named this
            # directory, so its absence is a fact about the evidence and not a
            # detail of the walk. (§5.o — enforce a rule across the codebase, not
            # only at the place it was learned.)
            refusals.append(
                BundleEntry(
                    prefix,
                    str(directory),
                    False,
                    _missing_dir_reason("requested directory", directory),
                )
            )
            continue
        for entry in sorted(directory.rglob("*")):
            if entry.is_file():
                relative = entry.relative_to(directory)
                found.append(
                    (f"{prefix}/{relative.as_posix()}", entry, EXTRA_DIR_SUFFIXES)
                )
    # The reports after every log, record and session file; the rotations last,
    # deliberately — see the ordering note above.
    found.extend(album_reports)
    found.extend(rotations)
    return _Plan(found, refusals, missing_album_dirs)


def _missing_file_reason(path: Path) -> str:
    """Why a file the caller named one by one is not in the archive."""
    return (
        f"excluded: this file was named for the bundle and was not there when the "
        f"bundle was written ({path}). Named rather than skipped, because a bundle "
        "quietly missing a file reads exactly like a complete one."
    )


#: Appended to any album-folder line whose folder contributed nothing. Plain
#: ASCII words, not a colour or a symbol: this is read in a terminal, a text
#: editor and a chat client, and status is never carried by appearance alone
#: (`CLAUDE.md` → accessibility).
_NOT_ARCHIVED_MARK: Final[str] = "   -- NOT ARCHIVED (see NOT INCLUDED below)"


def _expected_ripper_build() -> str:
    """Which cyanrip build the current handshake round's session is FOR.

    Names the round's subject, which is not always the build that ran — and the
    gap between those two is the thing this line exists to make visible. Reads
    `fork_source` rather than restating any of it, so it cannot drift from the
    constant `expect-ripper-under-test` asserts against.

    **Tri-state in effect, and deliberately wordy on the dangerous branch.** When
    the test pin is a different program from the reviewed pin, a session on the
    wrong one answers nothing however green it is, so the line says so outright
    rather than leaving a reader to compare two hashes and infer it.

    Never raises: a bundle is written on the failure path too, and a manifest that
    cannot be produced because a constant moved is worse than one that says it
    could not determine this.
    """
    try:
        from platterpus.deps import fork_source

        # Asked of the one function section A asserts against, so the manifest
        # cannot describe a different build from the one the run accepted
        # (2026-09-24: both used to read the raw test-pin constants, and both
        # named round 21's pin while round 26 was reviewing another).
        accepted = fork_source.accepted_rig_builds()
        if len(accepted) == 1:
            ((tag, role),) = accepted.items()
            return f"{tag} ONLY — {role}"
        return (
            f"{fork_source.expected_rig_build_text()} — same program, so either is "
            f"interchangeable evidence"
        )
    except Exception:  # noqa: BLE001 - a manifest must still be written
        log.warning("could not determine the expected ripper build", exc_info=True)
        return "not determined"


def _album_folder_lines(
    album_dirs: Sequence[Path], *, missing: Sequence[Path] = ()
) -> list[str]:
    """The manifest's album-folder block: EVERY path, never a count.

    A manifest saying *"3 album folders"* is a claim the reader cannot check.
    The paths are what they can compare against the discs they expected to be
    ripped — and a missing one is the finding.

    ``missing`` names the folders that could not be walked, so this block marks
    them instead of listing them under a heading that says they were archived.
    That heading was a **false claim** for any folder which vanished between the
    rip and the bundle, and the reader had no way to tell: the paths were here,
    the files were not, and nothing connected the two.
    """
    absent = set(missing)
    if not album_dirs:
        return ["album folder       (none)"]
    if len(album_dirs) == 1:
        mark = _NOT_ARCHIVED_MARK if album_dirs[0] in absent else ""
        return [f"album folder       {album_dirs[0]}{mark}"]
    lines = [
        f"album folders      {len(album_dirs)}, each archived under album/ "
        "unless marked otherwise:"
    ]
    lines += [
        f"  {prefix or '(root)':<20} {directory}"
        f"{_NOT_ARCHIVED_MARK if directory in absent else ''}"
        for prefix, directory in album_prefixes(album_dirs)
    ]
    return lines


#: Image types admitted only from a caller's own run folder — binary, so never
#: examined for paths. Derived from the two allowlists rather than typed out, so
#: a type added to either cannot be missed here.
_BINARY_SUFFIXES: Final[frozenset[str]] = EXTRA_DIR_SUFFIXES - ALLOWED_SUFFIXES


def _is_text_member(name: str) -> bool:
    """Whether a member is text, and so is examined for home paths.

    Everything the strict allowlist admits is text (`ALLOWED_SUFFIXES`), and a
    rotated `log.txt.N` is text too; only the widened set's images are not.
    """
    return Path(name).suffix.lower() not in _BINARY_SUFFIXES


def _render_manifest(
    *,
    stamp: str,
    app_version: str,
    outcome: str,
    facts: Mapping[str, str],
    album_dirs: Sequence[Path],
    missing_album_dirs: Sequence[Path] = (),
    entries: Sequence[BundleEntry],
    manifest_replacements: int = 0,
    names_checked: bool = False,
    budget: int | None = None,
) -> str:
    """The human-readable index, and the honest one.

    It lists what went in **and what did not, with the reason**. The skipped
    section is the point: a bundle missing the EAC log because the export failed
    and a bundle missing it because the rip never got that far are different
    findings, and without this they look identical.

    `outcome` is a label. `facts` are the raw fields the label was derived from,
    written out beside it, because a label can be wrong and the fields it came
    from are what a reader can re-derive from.
    """
    lines: list[str] = [
        "PLATTERPUS BUNDLE",
        "=================",
        "",
        f"created            {stamp}",
        f"platterpus         {app_version}",
        # THE COMMIT, NOT ONLY THE VERSION, AND ON THE FIRST PAGE.
        #
        # A version names a release; a commit names the tree that ran. This
        # manifest is the first file a reader opens, and it carried only the
        # version — so the cyanrip fork's round-16 lap 9 recorded
        # `HANDSHAKE-PEER-PIN: unknown — your 0.6.45 bundle carries no commit for
        # itself`, and filed our pin as unknown rather than guess it from a
        # superseded lap. They were right about the manifest and the fact was in
        # the bundle all along, in the application log's banner (`Platterpus
        # 0.6.45 (build 62de7b6)`) — which is a capture-without-surfacing gap of
        # exactly the kind `CLAUDE.md` names: we had it, and the artifact a peer
        # reads did not say it. Read from `build_fingerprint()`, the same source
        # the banner uses, so the two cannot disagree; `source` on an unstamped
        # checkout is a real answer and is printed as one.
        f"build              {build_fingerprint()}",
        f"rip outcome        {outcome}",
        # **WHICH RIPPER BUILD THIS SESSION WAS FOR, stated whether or not it is
        # the one that ran.** Added 2026-09-17, because a bundle that records only
        # what DID run cannot be read against what was SUPPOSED to run, and on
        # that date one could not: an acceptance session went 247 of 247 green on
        # the reviewed pin while the round's close condition was about the test
        # pin, and every artifact in the bundle named `gfe4d2c4` without a word
        # about `3952c03` anywhere in 277 files. The approval field said
        # `approved` — true of our record, and exactly wrong as an answer to "is
        # this the build the session needed" — so the bundle read as MORE verified
        # than it was.
        #
        # Two facts, two lines, never folded into one: the build the round names,
        # and whether the two pins are the same program. The second is what
        # decides whether running the other one was harmless, and a reader who has
        # only the first cannot tell.
        f"ripper build wanted {_expected_ripper_build()}",
        *_album_folder_lines(album_dirs, missing=missing_album_dirs),
        "",
        "Raw facts this outcome was derived from (a label can be wrong; these",
        "are what it was computed from):",
    ]
    lines.extend(f"  {key:<22} {value}" for key, value in sorted(facts.items()))
    included = [e for e in entries if e.included]
    skipped = [e for e in entries if not e.included]
    lines += [
        "",
        f"INCLUDED ({len(included)} file(s))",
        "-" * 40,
    ]
    if included:
        for entry in included:
            note = f"   [{entry.reason}]" if entry.reason else ""
            lines.append(f"  {entry.name:<52} {entry.bytes_written:>10} B{note}")
    else:
        lines.append("  (nothing — this is itself a finding, not an empty result)")
    lines += [
        "",
        f"NOT INCLUDED ({len(skipped)} file(s))",
        "-" * 40,
        "  Listed so an absence is visible. A bundle quietly missing an artifact",
        "  looks exactly like a complete one.",
    ]
    if skipped:
        for entry in skipped:
            lines.append(f"  {entry.name:<52} {entry.reason}")
    else:
        lines.append("  (nothing was excluded)")
    lines += sha256_section(included)
    lines += home_folders_section(
        included,
        manifest_replacements=manifest_replacements,
        names_checked=names_checked,
    )
    lines += drive_serials_section(included)
    # **Derived, not typed out.** The first version listed the extensions as prose
    # and was wrong within the hour: it named the strict set while the archive also
    # carried this program's own screenshots under the widened one, so the manifest
    # denied the presence of files it had just listed above. A document that
    # describes a rule in its own words is a second copy of that rule, and the copy
    # is the one that goes stale (`CLAUDE.md`: a comment where a check belongs is
    # not a fix).
    strict = " ".join(sorted(ALLOWED_SUFFIXES))
    widened = " ".join(sorted(EXTRA_DIR_SUFFIXES - ALLOWED_SUFFIXES))
    lines += [
        "",
        "NO AUDIO IS PRESENT — no file of any audio type can enter this archive.",
        f"Everything here passed an allowlist: {strict}",
        f"Plus, from this program's own run folder ONLY: {widened}",
        "A name is not a guarantee, so two more checks run on every file: its",
        f"first bytes are compared against {len(_AUDIO_MAGIC)} audio-container",
        "signatures, and a symbolic link is judged by the name of the file it",
        "points at as well as by its own.",
        "(those are screenshots Platterpus took of its own window. An album folder",
        "is never judged by that wider rule, because its images are record-label",
        "artwork.) The per-track CRCs in the logs prove bit-perfection without the",
        "audio.",
        "",
        # Stated because a reader has to be able to tell a complete bundle from a
        # capped one, and the caps are the only reason a file above might be
        # missing for a reason that is not about the file itself. Derived from the
        # constants for the same reason the allowlist above is.
        f"Caps in force: {MAX_FILE_BYTES} B per file (head+tail kept, elision",
        f"marked inline), {MAX_TOTAL_BYTES if budget is None else budget} B across "
        "the whole payload, and the",
        f"newest {MAX_BUNDLES_KEPT} bundles of each kind are kept in the folder",
        "of files to send.",
        "",
    ]
    return "\n".join(lines)


def build_bundle(
    *,
    dest_dir: Path,
    stamp: str,
    app_version: str,
    outcome: str,
    facts: Mapping[str, str] | None = None,
    album_dir: Path | None = None,
    album_dirs: Sequence[Path] | None = None,
    log_dir: Path,
    extra_dirs: Mapping[str, Path] | None = None,
    extra_text: Mapping[str, str] | None = None,
    files: Mapping[str, Path] | None = None,
    homes: Sequence[str] | None = None,
    hosts: Sequence[str] | None = None,
    names_list: Path | None = None,
    late_text: Callable[[Sequence[BundleEntry]], Mapping[str, str]] | None = None,
    run_bundle: bool = False,
    drive_report: str | None = None,
    kind: str = REPORT_BUNDLE_KIND,
    serials: Sequence[str] | None = None,
) -> BundleResult:
    """Write one `.tar.gz` of every text artifact worth sending. Never raises.

    `extra_text` is written into the archive verbatim as `name -> contents`; the
    GUI uses it for the diagnostics blob, which lives in memory rather than in a
    file. Keeping it a parameter is what lets this module stay Qt-free.

    `extra_dirs` maps an archive prefix to a directory whose contents are
    admitted under the *widened* `EXTRA_DIR_SUFFIXES` — used for the test-script
    run folder, whose PNGs are screenshots this program took of its own window.
    An album folder is never passed here; see `EXTRA_DIR_SUFFIXES` for why that
    distinction is load-bearing rather than tidy.

    `album_dir` (one) and `album_dirs` (several) are the same channel — the
    STRICT allowlist, always. `album_dir` is kept because an ordinary rip has
    exactly one and every existing caller passes it that way; `album_dirs` exists
    because an **acceptance session rips several discs**, and routing those
    through `extra_dirs` to get more than one would have widened their allowlist
    to admit `.png` — i.e. cover art, which Critical rule #8 forbids leaving the
    machine. Two parameters rather than one so the safe route is the *only* route
    for an album folder, whatever the count.

    `files` maps an archive name to ONE file, judged by the strict set like an
    album folder. It is for evidence that is not in any folder the bundle walks:
    cyanrip's `-j` record, which stays in the rips root. A named file that is
    not there is a manifest row, never a silent gap.

    `kind` is the word the archive's name carries (:func:`bundle_filename`):
    the report bundle's unless the caller is packing a test run, which passes
    its test's name through `send_folder.bundle_kind`.

    `homes` are the home folders replaced EXACTLY, beside the shape-based
    replacement every text member gets (:mod:`platterpus.export_redaction`).
    ``None`` means this machine's (:func:`this_machines_homes`); a test passes its
    own so it never depends on where the machine running it keeps its home.
    `serials` likewise: drive serials masked beside the ones a member's records
    declare (R407), this machine's drive profiles' when ``None``.
    """
    result = BundleResult()
    facts = dict(facts or {})
    extra_text = dict(extra_text or {})
    # Every bundle carries the drive report (TASKS R137): `drive_report` given, or
    # built from the saved drive profiles. A caller's own member of that name wins.
    from platterpus import drive_report as report_module

    extra_text.setdefault(
        report_module.REPORT_FILE_NAME,
        drive_report
        if drive_report is not None
        else report_module.saved_report(app_version),
    )
    known_homes: list[str] = list(this_machines_homes() if homes is None else homes)
    # Hostnames and the owner's names (R16, `export_identity`): this machine's
    # hostname unless a test passes its own, and names only from the list kept
    # outside the repository; with no list the manifest says "not checked".
    known_hosts: list[str] = list(this_machines_hostnames() if hosts is None else hosts)
    known_names: list[str] | None = local_names(names_list)
    known_serials = this_machines_drive_serials() if serials is None else serials

    def _redacted(name: str, data: bytes) -> Redaction:
        # Text only: a screenshot's bytes are not text, and "replacing a path"
        # inside a PNG would corrupt an image, not hide a folder.
        if not _is_text_member(name):
            return Redaction(data=data)
        return redact_member(
            data,
            homes=known_homes,
            hosts=known_hosts,
            names=known_names,
            serials=known_serials,
        )

    def _entry(
        name: str, source: str, note: str, original: bytes, done: Redaction
    ) -> BundleEntry:
        # One constructor for both routes a member arrives by, so a field added
        # for one cannot be forgotten on the other — which is how a manifest ends
        # up hashing one channel and not the next.
        return BundleEntry(
            name,
            source,
            True,
            note,
            len(done.data),
            hashlib.sha256(done.data).hexdigest(),
            home_paths_replaced=done.replaced,
            sha256_before_replacement=(
                hashlib.sha256(original).hexdigest() if done.data != original else ""
            ),
            # Listed when it matters: a signed member that names no home folder
            # needed no exception, but one never examined is always named.
            kept_as_written=(
                done.kept_reason if done.left_in_place or not done.examined else ""
            ),
            home_paths_left=done.left_in_place,
            wire_lines_kept=done.wire_lines_kept,
            hostnames_replaced=done.hosts_replaced,
            names_replaced=done.names_replaced,
            drive_serials_masked=done.serials_replaced,
            serial_broke_signature=done.serial_broke_signature,
        )

    # One list from here down, so nothing below has to ask which spelling the
    # caller used. Order is preserved (it decides the disambiguating index) and
    # duplicates are dropped, because passing the same folder twice would
    # otherwise archive it twice under two names and inflate the byte budget.
    albums: list[Path] = []
    for candidate in [album_dir, *(album_dirs or [])]:
        if candidate is not None and candidate not in albums:
            albums.append(candidate)
    try:
        dest_dir.mkdir(parents=True, exist_ok=True)
        archive_path = dest_dir / bundle_filename(stamp, kind)

        # ONE FILE'S BYTES IN MEMORY AT A TIME, not all of them.
        #
        # The first version built a `list[(name, bytes)]` of everything and then
        # wrote the tar from it. The per-file cap does not bound that: the app log
        # rotates, so `log.txt` plus five `log.txt.N` is six files each permitted
        # 16 MiB — 96 MiB resident, on a machine that has just finished a rip and
        # may be transcoding. So each file is read, written and released in turn,
        # and the running total is charged against `MAX_TOTAL_BYTES`.
        #
        # The manifest is still written from the FINISHED classification, which is
        # the property that mattered: it is appended as the last member rather than
        # inserted as the first, because a description composed halfway through the
        # gather would be the thing that could be wrong. Member order does not
        # affect extraction.
        plan = _collect(albums, log_dir, extra_dirs, files)
        # The refusals `_collect` already made lead, because a whole directory
        # that contributed nothing is the biggest omission there is and it must
        # not sit below fifty file-level rows.
        entries: list[BundleEntry] = list(plan.refusals)
        spent = 0
        # A test run's bundle has the larger budget (R355); read at call time,
        # so a test that shrinks a budget shrinks the one this bundle spends.
        budget = MAX_RUN_TOTAL_BYTES if run_bundle else MAX_TOTAL_BYTES
        # **THE GZIP HEADER CARRIES A TIMESTAMP TOO, and zeroing the members is not
        # enough.** `tarfile.open(..., "w:gz")` builds a `GzipFile` with
        # `mtime=None`, which writes the CURRENT time into bytes 4-8 of the
        # container — so two bundles of identical inputs matched only when they were
        # written inside the same second. The determinism test passed alone (0.07 s)
        # and failed in the full suite, which is the tell: not a flaky test, a real
        # defect whose reproduction window is one second wide.
        #
        # It defeats exactly what the member-level fixing below is for. This archive
        # is evidence that gets posted in public, the docstring promises the build
        # hour is kept off it, and a byte-identical rebuild is how a reader confirms
        # a bundle was not edited between the rig and the report.
        #
        # `filename=""` because `GzipFile` otherwise stores the output file's NAME in
        # the header — the bundle's name carries a run stamp, so leaving it would put
        # the hour back by another route.
        with (
            archive_path.open("wb") as _raw,
            gzip.GzipFile(fileobj=_raw, mode="wb", mtime=0, filename="") as _gz,
            tarfile.open(fileobj=_gz, mode="w") as tar,
        ):

            def _write(name: str, data: bytes) -> None:
                info = tarfile.TarInfo(name)
                info.size = len(data)
                # A fixed mtime and uid/gid: the archive is evidence, and two
                # bundles of the same inputs should differ only where the inputs
                # differ. It also keeps a username off an artifact that gets
                # posted publicly.
                info.mtime = 0
                info.uid = 0
                info.gid = 0
                info.uname = ""
                info.gname = ""
                tar.addfile(info, io.BytesIO(data))

            for name, source, permitted in plan.candidates:
                allowed, why = _is_allowed(source, permitted)
                if not allowed:
                    entries.append(BundleEntry(name, str(source), False, why))
                    continue
                try:
                    data, note = _read_bounded(source)
                except OSError as exc:
                    entries.append(
                        BundleEntry(name, str(source), False, f"unreadable: {exc}")
                    )
                    continue
                # THE CONTENT CHECK, after the name check and before the write.
                # The allowlist admits by name; this is the only place the bytes
                # themselves are seen, and Critical rule #8 is a claim about
                # bytes. A file called `notes.log` that begins `fLaC` is audio
                # whatever it is called, and the manifest says so rather than
                # letting it through.
                signature = _audio_signature(data[:_MAGIC_SNIFF_BYTES])
                if signature:
                    entries.append(
                        BundleEntry(
                            name,
                            str(source),
                            False,
                            f"excluded: the name passed the allowlist but the "
                            f"file's first bytes are {signature}. No audio leaves "
                            "the machine in something we generate, whatever it is "
                            "named (Critical rule #8).",
                        )
                    )
                    del data
                    continue
                # HOME FOLDERS REPLACED BEFORE THE BUDGET, THE WRITE AND THE
                # HASH, in that order, so all three describe the same bytes: the
                # ones a receiver extracts. Hashing before the replacement would
                # make every S8 hash of a changed member wrong by construction.
                done = _redacted(name, data)
                if spent + len(done.data) > budget:
                    entries.append(
                        BundleEntry(
                            name,
                            str(source),
                            False,
                            f"excluded: the bundle's {budget}-byte total "
                            f"budget was already spent ({spent} bytes) and this "
                            f"file is {len(done.data)} bytes. Nothing is dropped "
                            "silently — this line IS the record that it was.",
                        )
                    )
                    continue
                _write(name, done.data)
                spent += len(done.data)
                # HASHED FROM THE SAME BYTES `_write` WAS HANDED, in the same
                # breath. Hashing the source file instead would describe a file
                # the archive does not contain whenever the per-file cap bounded
                # it — a digest of something no member ever held.
                entries.append(_entry(name, str(source), note, data, done))
                del data, done  # release before the next file is read

            # Text rendered from the verdicts above, so a record of what was
            # asked for says what became of it (`session_sources_record`).
            if late_text is not None:
                extra_text.update(late_text(tuple(entries)))
            for name, text in sorted(extra_text.items()):
                blob = text.encode("utf-8", errors="replace")
                done = _redacted(name, blob)
                _write(name, done.data)
                spent += len(done.data)
                entries.append(_entry(name, "(generated in-app)", "", blob, done))

            # THE MANIFEST IS REPLACED TOO, and counts itself. It names every
            # album folder and the session folder in full, so it carries more home
            # paths than most members. Rendered twice: once to count what its own
            # text holds, once with that count written in. The count line is
            # digits, so writing it in cannot change the count.
            def _manifest(own: int) -> str:
                return _render_manifest(
                    stamp=stamp,
                    app_version=app_version,
                    outcome=outcome,
                    facts=facts,
                    album_dirs=albums,
                    missing_album_dirs=plan.missing_album_dirs,
                    entries=entries,
                    manifest_replacements=own,
                    names_checked=known_names is not None,
                    budget=budget,
                )

            def _own(text: str) -> tuple[str, int]:
                done = redact_all(
                    text, homes=known_homes, hosts=known_hosts, names=known_names
                )
                return done.text, done.homes + done.hosts + done.names

            own = _own(_manifest(0))[1]
            manifest, own_again = _own(_manifest(own))
            if own_again != own:
                # Unreachable by the argument above; logged rather than asserted,
                # because a bundle must still be written.
                log.warning(
                    "the manifest counted %d home path(s) in itself and then %d",
                    own,
                    own_again,
                )
            _write("MANIFEST.txt", manifest.encode("utf-8"))

        result.path = archive_path
        result.entries = entries
        log.info(
            "bundle written: %s (%d file(s) in, %d excluded, %d bytes)",
            archive_path,
            len(result.included),
            len(result.skipped),
            archive_path.stat().st_size,
        )
        if run_bundle:
            # The bundle a run names in SEND THIS ONE FILE: kept past the count
            # until the next run's replaces it (TASKS R200).
            mark_run_bundle(dest_dir, archive_path)
        prune_bundles(dest_dir, keep=MAX_BUNDLES_KEPT, protect=archive_path)
    except Exception as exc:  # noqa: BLE001 — a convenience must never crash a rip
        log.exception("could not write the bundle")
        result.error = f"{type(exc).__name__}: {exc}"
    return result


#: The exact shape :func:`bundle_filename` produces. Pruning matches on THIS and
#: nothing looser, so a file a person put in the directory — a note, a rename, a
#: bundle they saved under a name that means something to them — is never a
#: candidate. A glob of `*.tar.gz` would have been shorter and would delete other
#: people's archives. ``kind`` is the word after ``platterpus``: a capital and
#: lower-case letters (``Reportbundle``, ``Disccensus``) or the old ``bundle``;
#: the stamp after it always starts with a digit, which is where the word ends.
_BUNDLE_NAME_RE: Final[re.Pattern[str]] = re.compile(
    r"^platterpus(?P<kind>[A-Z][a-z]*|bundle)[0-9][a-z0-9]*\.tar\.gz$"
)


#: Beside the bundles, the name of the newest run's bundle (TASKS R200, the fork's
#: round 42 lap 5 S6): every rip writes a bundle, so the 20 kept by count once
#: outlived a Full acceptance run's own bundle, and the first round 42 run's was gone before
#: the second ended. A hidden file, so the bundle folder still reads as bundles.
RUN_BUNDLE_MARKER: Final[str] = ".platterpus-run-bundle"


def mark_run_bundle(dest_dir: Path, bundle: Path) -> None:
    """Record ``bundle`` as the run's bundle, replacing the last run's. Never raises."""
    try:
        (dest_dir / RUN_BUNDLE_MARKER).write_text(bundle.name + "\n", encoding="utf-8")
    except OSError as exc:
        log.warning("could not record the run's bundle %s: %s", bundle, exc)


def run_bundle_named(dest_dir: Path) -> Path | None:
    """The bundle the newest run named, when the marker names one. Never raises."""
    try:
        name = (dest_dir / RUN_BUNDLE_MARKER).read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return dest_dir / name if _BUNDLE_NAME_RE.match(name) else None


def prune_bundles(
    dest_dir: Path, *, keep: int = MAX_BUNDLES_KEPT, protect: Path | None = None
) -> list[Path]:
    """Delete all but the newest ``keep`` bundles. Returns what it removed.

    Never raises: a housekeeping step that takes down a rip is worse than a full
    disk. Every removal is logged at INFO with its path, so a user who wonders
    where an old bundle went can find the answer in the log they already have.

    Three deliberate narrowings, because this function deletes files:

    * **Name, not glob.** Only ``platterpusbundle<alnum>.tar.gz`` — the exact
      spelling this module generates — is a candidate. Anything else in the
      directory is somebody's, and not ours to tidy.
    * **``protect`` is never removed**, whatever the sort says. The bundle just
      written is the one the user is about to be told to send; a clock skew or an
      equal mtime must not be able to delete it.
    * **The newest run's bundle is never removed** (TASKS R200): the one
      :data:`RUN_BUNDLE_MARKER` names, until the next run's replaces it.
    * **Newest by mtime, ties broken by name.** The names are timestamped and sort
      chronologically, so the tiebreak agrees with the mtime order rather than
      being arbitrary — two bundles written inside one filesystem timestamp tick
      still prune in a defined order.
    * **Counted per kind** (TASKS R270): ``keep`` of each word a bundle's name
      carries (:func:`bundle_filename`). Every bundle now lands in ONE folder,
      and a Full acceptance run's rips each write a report bundle; counted
      together, a day of rips would delete the test bundles the person came to
      the folder to send.
    """
    try:
        if keep < 1 or not dest_dir.is_dir():
            return []
        kept = {p.resolve() for p in (protect, run_bundle_named(dest_dir)) if p}
        by_kind: dict[str, list[Path]] = {}
        for path in dest_dir.iterdir():
            matched = _BUNDLE_NAME_RE.match(path.name)
            if matched and path.is_file():
                by_kind.setdefault(matched["kind"], []).append(path)
        stale_ones: list[Path] = []
        for candidates in by_kind.values():
            candidates.sort(key=lambda p: (p.stat().st_mtime, p.name), reverse=True)
            stale_ones.extend(candidates[keep:])
        removed: list[Path] = []
        for stale in sorted(stale_ones):
            if stale.resolve() in kept:
                continue
            try:
                stale.unlink()
            except OSError as exc:
                log.warning("could not prune old bundle %s: %s", stale, exc)
                continue
            removed.append(stale)
            log.info("pruned old report bundle (keeping %d): %s", keep, stale)
        return removed
    except OSError:
        log.exception("could not prune the bundle directory %s", dest_dir)
        return []


def sha256_of(path: Path) -> str:
    """Hex digest of a file, or "" if it cannot be read. Never raises."""
    try:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        log.warning("could not hash %s", path, exc_info=True)
        return ""
