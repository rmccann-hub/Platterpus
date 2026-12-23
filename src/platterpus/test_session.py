"""The overnight acceptance run, as a thing the *program* does.

**Why this module exists.** Running an acceptance session today means the
maintainer downloads three bash files and types three commands. Their words:
*"this was supposed to be a no cli program, not give me commands to use"* and
*"i should just be able to run this with an specific script file i can use with
the settings window, and run it, not a ton of scripts and shit in bash, make it
all verify and do it itself"*.

That is the rule `CLAUDE.md` already states about handing back instruction
files: **every manual step in a procedure is a thing the software was supposed
to do.** Three shell scripts — the former `platterpusovernight.sh` and
`platterpusmorning.sh` (both retired once this route replaced them) and the
harness in `rig_session.sh` — between them made a session folder, ran the
acceptance script, collected the artifacts, and packed **one** `.tar.gz`. This
module is the Qt-free core of the same job, so the app can do it from a button.

**Everything a session makes lives in ONE folder** (maintainer, 2026-09-24:
*"stop polluting my home folder, keep this all contained to 1 folder, build a
bundle and screenshots from there. i want to track down this stuff"*). Until then
one run wrote to five places — its session folder, the script runner's own run
folder under the app's data directory, a SECOND bundle beside that, the real
bundle in `~/Downloads`, and the rips in the music library — and two of them each
logged *"SEND THIS ONE FILE"*. Now: :attr:`SessionLayout.root` holds the evidence
(transcript, report, screenshots) and the rips, its working files.

**The one file to send is in the ONE folder of files to send** (the owner,
2026-12-05: *"make it so everything, all logs and files are all in the same
locatoin to get here, i dont want to need to look around"*; TASKS R270). The
bundle used to sit inside each session folder, while a ``--run-script`` run's and
every rip's went under the app's hidden data folder, so the person had to know
which test made which file. Every bundle now goes to `paths.send_dir`
(``~/platterpus-rig/bundles/``), named for what it is and when.

**What this module is NOT.** It is not a second bundler. Deciding what may enter
an archive, refusing audio by allowlist, naming every omission and never raising
are all already solved in :mod:`platterpus.evidence_bundle`, and `CLAUDE.md` is
explicit that a second implementation is a second thing to drift. Everything
here delegates: this module decides *which paths* a session involves and *where
the one file lands*, and hands the rest over.

**The shape of the module, and why it is split this way.**

* :func:`plan_session` is **pure**. It decides every path and touches no disk,
  which is what makes the interesting decisions — that everything lands inside
  one folder above all — assertable in a unit test with no filesystem at all. This project's
  rule is that decision logic lives in a pure, testable function rather than
  scattered through the code that acts on it.
* The clock is **never read inside** the pure function. A function that reads the
  clock cannot be asserted against, so the timestamp arrives as a parameter and
  :func:`session_stamp` (which formats a moment the *caller* supplies) is the
  only thing that knows the format.
* :func:`finish_session` **never raises**. Packaging is a convenience wrapped
  around a test run that has already finished; a bug here must not surface as a
  crash on top of a completed overnight session. Failures come back in
  :attr:`~platterpus.evidence_bundle.BundleResult.error`.

No Qt import anywhere, deliberately: this has to be unit-testable headless, and
the GUI's job is only to call it from a worker thread (`CLAUDE.md`'s
never-block-the-GUI-thread rule — staging files and gzipping a multi-megabyte log
is not a main-thread operation).
"""

from __future__ import annotations

import logging
import os
import re
import shutil
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

from platterpus import (
    __version__,
    diagnostics_record,
    drive_setup_record,
    paths,
    record_fate,
    rip_log_tally,
    run_bundle_records,
)
from platterpus.drive_speed_compare import HISTORY_FILE_NAME as DRIVE_SPEED_HISTORY_NAME
from platterpus.evidence_bundle import (
    BundleEntry,
    BundleResult,
    build_bundle,
    bundle_filename,
)
from platterpus.rip_log_tally import RipCount
from platterpus.run_bundle_records import RunRecords
from platterpus.send_folder import TEST_BUNDLE_KIND, bundle_kind
from platterpus.session_sources_record import (
    older_than_session_line,
    render_sources_record,
    written_before_session,
)
from platterpus.uiscript.find_script import PACKAGED_SCRIPT_DIR_NAME
from platterpus.uiscript.section_history import HISTORY_FILE_NAME as SECTION_TIMES_NAME

log = logging.getLogger(__name__)

# --------------------------------------------------------------------------
# The acceptance script that ships inside the package
# --------------------------------------------------------------------------

#: Directory *inside the package* holding scripts we ship. It lives here rather
#: than in `docs/` or `scripts/` for the same reason `rig_session.sh` does: a
#: hardware session must not need a source clone at the right commit. One file,
#: reachable identically from a checkout, a `pipx` install and the AppImage. Its
#: one home is `uiscript.find_script`, so `--run-script` looks in the same place.
BUILTIN_SCRIPT_DIR_NAME: Final[str] = PACKAGED_SCRIPT_DIR_NAME

#: The full overnight acceptance run. Named as a constant rather than typed at
#: each call site so the name has exactly one home.
ACCEPTANCE_SCRIPT_NAME: Final[str] = "fullacceptance.txt"

#: The second acceptance run, for a disc MusicBrainz does not know (TASKS
#: "Permutations the acceptance test still does not run", (b); KDD-41 C4). The
#: full run stops at its section E on such a disc, so the unknown-album path has
#: a script of its own, reached by Tools → Run tests…, as the pre-built
#: test *Unknown-disc acceptance*. ASCII letters only, like every name an operator may type
#: (`CLAUDE.md`, artifact filenames).
UNKNOWN_DISC_SCRIPT_NAME: Final[str] = "unknowndiscacceptance.txt"

#: Every acceptance script the session can run, the full one first.
ACCEPTANCE_SCRIPT_NAMES: Final[tuple[str, ...]] = (
    ACCEPTANCE_SCRIPT_NAME,
    UNKNOWN_DISC_SCRIPT_NAME,
)


def builtin_acceptance_script_path(name: str = ACCEPTANCE_SCRIPT_NAME) -> Path:
    """Where a packaged acceptance script *would* live. PURE — no disk access.

    Answers even when the file is missing, which is the point: an error message
    that cannot name the path it looked for is not a diagnosis. Use
    :func:`builtin_acceptance_script` when you need to know whether it is really
    there. ``name`` is one of :data:`ACCEPTANCE_SCRIPT_NAMES`.
    """
    package_root = Path(__file__).resolve().parent
    return package_root / BUILTIN_SCRIPT_DIR_NAME / name


def builtin_acceptance_script(
    name: str = ACCEPTANCE_SCRIPT_NAME,
) -> tuple[Path | None, str]:
    """The packaged acceptance script, or ``None`` plus why not. Never raises.

    Returns ``(path, explanation)``. ``explanation`` is always populated and
    always written for a person — this is the same shape
    :func:`platterpus.uiscript.find_script.resolve_script_path` already returns,
    kept identical on purpose so the two ways of naming a script report their
    failures the same way rather than in two dialects.

    A missing file is reported, not raised: the packaging step that ships this
    file can fail (it needs a `[tool.setuptools.package-data]` entry), and the
    right response is a sentence on screen naming the path, not a traceback on
    top of whatever the user was doing.
    """
    path = builtin_acceptance_script_path(name)
    try:
        if path.is_file():
            return path, f"using the acceptance script shipped in the app: {path}"
    except OSError as exc:  # pragma: no cover — an unreadable package dir
        log.warning("could not check for the packaged acceptance script: %r", exc)
        return None, f"could not check {path}: {exc}"
    log.error("the packaged acceptance script is missing: %s", path)
    return None, (
        f"the acceptance script that ships inside Platterpus is not there: {path}. "
        "This build did not include it — the app cannot run the overnight session "
        "until it does. You can still point the app at a script file yourself."
    )


# --------------------------------------------------------------------------
# Timestamps
# --------------------------------------------------------------------------

#: UTC, sortable, no punctuation a shell or a file manager will argue with. The
#: same shape the bash used (`date -u +%Y%m%dT%H%M%SZ`), kept so a session folder
#: made by the old script and one made by the app sort together in a listing.
STAMP_FORMAT: Final[str] = "%Y%m%dT%H%M%SZ"


def session_stamp(moment: datetime) -> str:
    """Format a moment the CALLER supplies. Pure — it never reads the clock.

    Every path in this module descends from this string, so if it were read from
    the clock in here, not one of those paths could be asserted against. The
    caller writes ``session_stamp(datetime.now(timezone.utc))``; a test writes
    ``session_stamp(datetime(2026, 8, 28, tzinfo=timezone.utc))``.
    """
    return moment.strftime(STAMP_FORMAT)


def _stamp_slug(stamp: str) -> str:
    """A stamp reduced to the cross-machine filename alphabet.

    `CLAUDE.md` → *Artifact filenames that cross machines*: lowercase ASCII
    letters and digits only, because a rig run was once lost to the same artifact
    being `round08joint.txt` on one disk and `round-08-joint.txt` in the
    instructions written for it. A path is an exact-match string.

    This is the same reduction :func:`~platterpus.evidence_bundle.bundle_filename`
    applies. It is repeated here rather than imported because that function
    returns a whole *filename*, not a slug — and the two are pinned to each other
    by a test (the bundle's name must contain this slug), so they cannot drift
    apart quietly.
    """
    return "".join(ch for ch in stamp.lower() if ch.isascii() and ch.isalnum())


# --------------------------------------------------------------------------
# Deciding the paths
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class SessionLayout:
    """Every path one acceptance session uses. Decided once, passed around.

    Frozen because these are a *decision*, not a working area: a function that
    could quietly repoint `bundle` halfway through a session is a function that
    can put the deliverable somewhere nobody looks.
    """

    #: The stamp every path below descends from. Carried so callers (and the
    #: bundler) never have to re-derive it and get a different answer.
    stamp: str
    #: The session folder — **everything this session makes is inside it**, and
    #: nothing is written outside it. Under `RIG_PARENT_NAME`.
    root: Path
    #: What goes into the bundle through the route that admits screenshots. The
    #: rips are deliberately NOT in here — see :attr:`rips`.
    evidence: Path
    #: Where the script run's transcript is written.
    transcript: Path
    #: Collected copies of individual files live here.
    artifacts: Path
    #: The script runner's own folder: its transcript, `report.json` and every
    #: screenshot. It used to be under the app's data directory, separate from
    #: the session, with a second bundle of its own beside it.
    run_dir: Path
    #: Where this session's rips go (`output_dir` for the run; restored after).
    #: **A sibling of `evidence`, never inside it**: `evidence` is bundled under
    #: the widened allowlist that admits `.png`, and an album folder's `.png` is
    #: record-label artwork (Critical rule #8). Album TEXT reaches the bundle
    #: through `build_bundle`'s strict album channel instead.
    rips: Path
    #: **The one file the user sends.** Full path, name included — in the ONE
    #: folder of files to send (`paths.send_dir`), never inside :attr:`root`, so
    #: every test's file is found in the same place (TASKS R270).
    bundle: Path
    #: Where each rip's OWN evidence bundle goes while this session runs. Every
    #: finished rip builds one (the rip log view's "send this" button), and they
    #: went to the app's data directory — outside the session: eight of them on
    #: the 2026-09-24 run, one day after the one-folder rule was written. A
    #: sibling of `evidence` rather than inside it: the session bundle already
    #: carries each rip's folder, log and report, so archiving a bundle inside
    #: the bundle would be the same facts twice. These stay here, as the
    #: session's working files, and NOT in the folder of files to send: the test
    #: bundle carries the same, and a Full acceptance run's sixty-odd report
    #: bundles would bury the one file to send (TASKS R270).
    rip_bundles: Path
    #: The word the bundle's name carries: the test's name
    #: (`evidence_bundle.bundle_kind`), so `finish_session` writes the file
    #: :attr:`bundle` names.
    kind: str = TEST_BUNDLE_KIND


#: Session-folder prefix. Lowercase and separator-free for the same reason the
#: archive's name is (see :func:`_stamp_slug`) — the "send this" message names
#: this directory when the archive itself could not be written, so an operator
#: may well type it.
SESSION_DIR_PREFIX: Final[str] = "platterpustestsession"

#: :attr:`SessionLayout.rip_bundles`, named in the closing message too.
RIP_BUNDLES_DIR: Final[str] = "ripbundles"

#: The ONE directory everything this project creates on the rig lives under.
#:
#: **Maintainer instruction, 2026-09-11: "stop polluting my home directory".**
#: Each acceptance run dropped its own `~/platterpustestsession<stamp>/` straight
#: into `$HOME` and `--rig-session` dropped a second kind beside it, so the litter
#: grew once per run and the operator had to garden it. The timestamping was never
#: the problem — two runs must not overwrite each other's evidence — only where the
#: stamped folder was put. `$HOME` now gains exactly one entry however many runs
#: happen, and cleanup is `rm -rf ~/platterpus-rig`.
#:
#: **The name mirrors the cyanrip fork's `~/cyanrip-rig`**, adopted the same day on
#: the same instruction. The operator holds both rigs on one machine; two projects
#: each inventing a shape would be this defect at a larger scale.
#:
#: Deliberately NOT under `~/Music` — that is the operator's library. Since the
#: 2026-09-24 one-folder change a session's rips are inside the session folder
#: too (see :func:`plan_session`), and since R270 its one file to send is in the
#: folder of files to send beside the sessions (`paths.send_dir`). The constant's
#: home is `paths`, because that folder is defined against it.
RIG_PARENT_NAME: Final[str] = paths.RIG_PARENT_NAME


def rig_parent(home: Path) -> Path:
    """The single deletable directory every rig artifact of ours lives under.

    One function rather than two call sites building the same path, because the
    acceptance session and ``--rig-session`` both create workspaces and two
    spellings of "where our stuff goes" is how ``$HOME`` grew two kinds of litter
    in the first place.
    """
    return home / RIG_PARENT_NAME


def downloads_dir(home: Path) -> Path | None:
    """``home/Downloads`` **if it really exists**, otherwise ``None``.

    No longer where a session's bundle goes — that is inside the session folder
    (see :func:`plan_session`). Kept for the one caller that still proposes a
    location to the operator: the script console's *Save transcript* dialog,
    where a proposal is all it is.

    **It never creates the directory**: inventing `~/Downloads` on a machine that
    has none would put a file somewhere the operator has no habit of looking.
    """
    try:
        candidate = home / "Downloads"
        return candidate if candidate.is_dir() else None
    except OSError as exc:  # pragma: no cover — an unreadable $HOME
        log.warning("could not check for %s/Downloads: %r", home, exc)
        return None


def plan_session(*, home: Path, stamp: str, test_name: str = "") -> SessionLayout:
    """Decide every path for one session. **PURE** — touches no disk at all.

    No ``mkdir``, no ``exists()``, nothing whose answer depends on the machine.
    Call it twice with the same arguments and you get equal results, which is
    what lets the one-folder rule be tested without a filesystem.

    **Every working path is inside** ``root``. **The bundle is not**: it goes to
    the one folder of files to send (`paths.send_dir`), named for the test
    (``test_name``, through `evidence_bundle.bundle_kind`) and the stamp, so
    ``~/platterpus-rig/bundles/platterpusDisccensus20261205t161014z.tar.gz``
    (the owner, 2026-12-05; TASKS R270). It went to `~/Downloads` until
    2026-09-24 and then inside the session folder, which made the person open
    one folder per test to find each file. The session's closing dialog names
    the bundle's absolute path and opens its folder.
    """
    slug = _stamp_slug(stamp)
    # Inside the one parent, never straight into $HOME — see `RIG_PARENT_NAME`.
    root = rig_parent(home) / f"{SESSION_DIR_PREFIX}{slug}"
    evidence = root / "evidence"
    kind = bundle_kind(test_name)
    # The archive's *name* comes from the bundler, so this module and the module
    # that writes the file cannot disagree about what the deliverable is called.
    return SessionLayout(
        stamp=stamp,
        root=root,
        evidence=evidence,
        transcript=evidence / "transcript.txt",
        artifacts=evidence / "artifacts",
        run_dir=evidence / "run",
        rips=root / "rips",
        bundle=paths.send_dir(home) / bundle_filename(stamp, kind),
        rip_bundles=root / RIP_BUNDLES_DIR,
        kind=kind,
    )


def prepare_session(layout: SessionLayout) -> None:
    """Create the session directories. Idempotent — safe to call twice.

    **Raises** ``OSError`` if the folders cannot be made, and that is the right
    behaviour here rather than the never-raises rule that governs
    :func:`finish_session`: nothing has run yet, so a session that cannot create
    its own workspace must stop before the disc spins rather than discover it
    six hours later.

    Everything it creates is inside ``layout.root``.
    """
    for folder in (layout.root, layout.artifacts, layout.run_dir, layout.rips):
        folder.mkdir(parents=True, exist_ok=True)
    log.info("acceptance session workspace ready: %s", layout.root)


# --------------------------------------------------------------------------
# Deciding what to collect
# --------------------------------------------------------------------------


#: Where a staged app-log ROTATION goes inside the session folder. Chosen so it
#: sorts AFTER `transcript.txt` — see the note in `_stage`. A `z` prefix is blunt
#: and that is the point: the ordering is load-bearing, so it should be obvious
#: to anyone renaming it.
_ROTATION_STAGE_DIR: Final[str] = "zz-applog-rotations"


def _is_log_rotation(path: Path) -> bool:
    """Is this a rotated app log (`log.txt.3`) rather than the current one?

    Keyed on the same shape `_log_rotations` produces, so "what is a rotation"
    has one definition here rather than two that can disagree.
    """
    return bool(re.fullmatch(r".+\.txt\.\d+", path.name))


def _log_rotations(log_path: Path) -> list[Path]:
    """`log.txt.1`, `log.txt.2`… beside ``log_path``, oldest-numbered first.

    Globbing reads the disk, which is fine here — :func:`session_sources` is not
    the pure one. What it must never do is *filter by existence*, and it does
    not: a rotation that is not on disk has no name to report, whereas the files
    we can name are reported whether they exist or not.

    The rotation shape mirrors ``evidence_bundle``'s (a numeric suffix on the
    log's own name). That module stays the authority on what may enter an
    archive; this only decides what is worth *looking* at.
    """
    try:
        found = [
            p
            for p in log_path.parent.glob(f"{log_path.name}.*")
            if p.is_file() and p.name[len(log_path.name) + 1 :].isdigit()
        ]
    except OSError as exc:
        log.warning("could not list log rotations beside %s: %r", log_path, exc)
        return []
    return sorted(found, key=lambda p: (len(p.name), p.name))


def session_sources(
    layout: SessionLayout,
    *,
    log_path: Path,
    extra: Sequence[Path] = (),
) -> list[Path]:
    """Everything worth collecting, in order, deduplicated, absences included.

    **A path that does not exist is still returned.** That is the whole point of
    the list: :func:`finish_session` writes a record naming every entry and what
    became of it, so *"the app log was not there"* is a line somebody can read
    rather than a gap they cannot see. `CLAUDE.md`: a silent truncation reads as
    completeness, and a bundle quietly missing an artifact looks exactly like a
    complete one.

    ``extra`` is where the caller adds anything else — the config file, a rip
    folder, a `--rig-session` output directory. Those are not hardcoded here so
    this module never reaches into the real machine's `~/.config` behind a
    caller's back; the app wires in :data:`platterpus.paths.CONFIG_PATH` at the
    call site, and a test wires in a temporary directory.

    Deduplication is by the expanded path as written, **not** by
    ``Path.resolve()``. Resolving touches the disk, and — the reason that matters
    — an absent path resolves differently from a present one, so a resolving
    dedupe would behave differently for exactly the entries this function exists
    to keep.
    """
    candidates: list[Path] = [
        layout.transcript,
        layout.artifacts,
        log_path,
        *_log_rotations(log_path),
        # The drive-speed history (`record-drive-speed`, `compare-drive-speed`)
        # lives beside the app log and outlives every run, so a run's bundle is
        # where its comparison's other half travels. Every bundle missed it until
        # the owner had to upload it by hand (2026-12-05, TASKS R270). Named here
        # rather than by the caller, so no session can forget it.
        log_path.parent / DRIVE_SPEED_HISTORY_NAME,
        # The real section times the estimate learns from (R355), likewise.
        log_path.parent / SECTION_TIMES_NAME,
        # Drive setup's kept raw records, the drives' own answers (KDD-53, R404).
        *drive_setup_record.kept_records(log_path.parent),
        *extra,
    ]
    seen: set[Path] = set()
    ordered: list[Path] = []
    for raw in candidates:
        path = raw.expanduser()
        if path in seen:
            continue
        seen.add(path)
        ordered.append(path)
    return ordered


# --------------------------------------------------------------------------
# Packing the one file
# --------------------------------------------------------------------------

#: Handed to ``build_bundle(log_dir=...)``, which requires the argument.
#:
#: This module deliberately collects **only what `sources` names** — one list in,
#: one archive out — so the bundler's own "sweep the app log directory" route
#: must contribute nothing, or the log would arrive twice under two names and
#: every byte count in the manifest would be wrong. `os.devnull` is never a
#: directory, so this reads as a stated no-op rather than as an argument somebody
#: forgot to fill in.
_NO_LOG_SWEEP: Final[Path] = Path(os.devnull)

#: Archive member holding the record below. Written by us and allowed to
#: overwrite a caller's key of the same name: it is the omission record, and a
#: caller must not be able to blank it by accident. Its one home is the list of
#: a run bundle's records (`run_bundle_records`, TASKS R363).
SOURCES_RECORD_NAME: Final[str] = run_bundle_records.SOURCES_NAME


def _member_slug(name: str) -> str:
    """A directory name made safe to use as an archive path component.

    Album titles reach this — they are user data and routinely contain spaces,
    colons and angle brackets. Those are legal inside a tar, but they are also
    what makes a member name unquotable in the shell command somebody will
    eventually run over it, so they are flattened.
    """
    cleaned = "".join(ch if (ch.isalnum() or ch in "._-") else "_" for ch in name)
    return cleaned.strip("._-") or "unnamed"


def _link_or_copy(source: Path, destination: Path) -> None:
    """Put ``source``'s content at ``destination``, cheaply where possible.

    A hard link first: staging a session's files should not double a
    multi-megabyte log on a machine that has just finished ripping. Falls back to
    a copy when a link is impossible (a different filesystem, a directory that
    already holds the name, a filesystem with no link support).

    Nothing here ever *writes* to a staged file, so sharing an inode with the
    user's real log is safe — it is read, archived, and left alone.
    """
    try:
        os.link(source, destination)
    except OSError:
        shutil.copy2(source, destination)


def _is_within(path: Path, root: Path) -> bool:
    """Is ``path`` inside ``root``? Pure string comparison, no disk access."""
    return path == root or root in path.parents


@dataclass
class _Staged:
    """What :func:`_stage` worked out: the archive routes plus the honest record."""

    extra_dirs: dict[str, Path]
    lines: list[str]
    present: int
    absent: int
    failed: int
    #: Rotations left out as older than the session (`session_sources_record`).
    older: int = 0
    #: Archive member name -> index of its line, so `SOURCES.txt` can be read
    #: from what the bundle did with that member rather than from the plan.
    members: dict[str, int] = field(default_factory=dict)


def _stage(layout: SessionLayout, sources: Sequence[Path]) -> _Staged:
    """Route every named source, and write down what became of each one.

    Three routes, chosen by what the path *is*:

    * **A directory** goes into the archive as its own ``extra_dirs`` entry — no
      copying at all. The bundler walks it, applies its allowlist and reports
      what it refused, which is strictly better than us copying a tree first and
      hoping.

      **DO NOT NAME AN ALBUM FOLDER AS A SOURCE.** ``extra_dirs`` is the route
      that widens the allowlist to admit `.png`, because it exists for folders
      holding screenshots *this program took of its own window*. An album folder
      routinely contains `cover.png` / `folder.png`, which is record-label
      artwork — the copyrighted media Critical rule #8 is about — and it would be
      admitted here. ``evidence_bundle`` keeps that distinction load-bearing by
      never judging an album folder under the widened set, and this module can
      only preserve it by never handing one over. Audio is refused either way;
      artwork is not, and this is the one place that difference bites. A rip
      folder's *text* belongs in a session bundle as individual named files, or
      through ``build_bundle(album_dir=…)``, which uses the strict set.
    * **A file** is linked (or copied) into its own subfolder of
      ``layout.artifacts``, because ``build_bundle`` has no route for a lone
      file. The subfolder — not a renamed file — is what keeps two sources both
      called `log.txt` from becoming one, and it is deliberate rather than tidy:
      **renaming would change the suffix the bundler judges the file by.** The
      first version appended a counter, produced `log.txt-1`, and that name is
      neither an allowed extension nor a recognised rotation, so the second file
      was silently refused from the archive. A collision fix that drops the file
      is worse than the collision. The folder is named for the source's own
      parent directory so a member can be traced back to where it came from.
    * **Anything inside the evidence folder** is skipped, because that folder
      is already an ``extra_dirs`` entry — staging it into itself would both
      duplicate it and, for `artifacts`, recurse.
    * **Anything else inside the session folder** — its `rips` — is REFUSED and
      named, for the album-folder reason above: those are rips, and their text
      reaches the archive through the strict album channel.

    Absences and staging failures are counted and named. Never raises: a source
    that cannot be staged is a line in the record, not the end of the session.
    """
    extra_dirs: dict[str, Path] = {"session": layout.evidence}
    lines: list[str] = []
    members: dict[str, int] = {}
    present = absent = failed = older = 0

    for index, source in enumerate(sources):
        try:
            is_dir = source.is_dir()
            is_file = source.is_file()
        except OSError as exc:
            failed += 1
            lines.append(f"  {source}\n      UNREADABLE: {exc}")
            continue

        if not is_dir and not is_file:
            # NAMED, not dropped. "the EAC log was never written" and "the EAC log
            # was written and we failed to collect it" are different findings, and
            # without this line they look identical.
            absent += 1
            lines.append(f"  {source}\n      ABSENT — it was not there to collect")
            continue

        if _is_within(source, layout.evidence):
            present += 1
            relative = source.relative_to(layout.evidence)
            if is_file:
                members[f"session/{relative.as_posix()}"] = len(lines)
            lines.append(
                f"  {source}\n      in the session folder — archived as "
                f"session/{relative.as_posix()}"
            )
            continue

        if _is_within(source, layout.root):
            # The session's RIPS (or anything else outside `evidence`). Never
            # through this route: it admits `.png`, and a rip folder's `.png` is
            # record-label artwork. Named, so the omission is visible.
            lines.append(
                f"  {source}\n      REFUSED — inside the session's rips; album "
                "text is archived through the strict album channel instead"
            )
            continue

        if is_dir:
            present += 1
            prefix = f"extra{index:02d}{_member_slug(source.name)}"
            extra_dirs[prefix] = source
            lines.append(f"  {source}\n      directory — archived under {prefix}/")
            continue

        # A rotation last written before the session holds none of its lines;
        # it is named and left on disk, so the budget goes to this run's logs.
        written = (
            written_before_session(source, layout.stamp)
            if _is_log_rotation(source)
            else None
        )
        if written is not None:
            older += 1
            lines.append(older_than_session_line(source, written, layout.stamp))
            continue

        # A file. Its own subfolder, so two `log.txt`s from two directories do
        # not become one — and so the FILENAME is never altered, because the
        # bundler decides what may enter by reading that name (see the docstring).
        #
        # **A ROTATION IS STAGED SOMEWHERE THAT SORTS LAST, and that is the
        # budget again.** `build_bundle` walks an `extra_dirs` tree with
        # `sorted(rglob("*"))` and charges `MAX_TOTAL_BYTES` in that order, so a
        # relative path decides what survives a full archive. Under the old
        # single `artifacts/` root the order was `artifacts/02share/log.txt.1` …
        # then `transcript.txt` — every rotation ahead of the one file that
        # records whether the run passed.
        #
        # This is the SAME defect `_collect` was fixed for on 2026-08-29, at a
        # second site, found by an audit refuting the first fix's scope. Fixing
        # it where it was learned and not across the codebase is `docs/testing.md`
        # §5.o, and this is that lesson landing on the very change that cited it.
        #
        # `_ROTATION_STAGE_DIR` sorts after `transcript.txt` lexicographically,
        # which is the whole mechanism — no new cap, no reserved share.
        parent = (
            layout.evidence / _ROTATION_STAGE_DIR
            if _is_log_rotation(source)
            else layout.artifacts
        )
        folder = parent / f"{index:02d}{_member_slug(source.parent.name)}"
        destination = folder / source.name
        try:
            folder.mkdir(parents=True, exist_ok=True)
            _link_or_copy(source, destination)
        except OSError as exc:
            failed += 1
            lines.append(f"  {source}\n      COULD NOT COLLECT: {exc}")
            continue
        present += 1
        member = f"session/{destination.relative_to(layout.evidence).as_posix()}"
        members[member] = len(lines)
        lines.append(f"  {source}\n      archived as {member}")

    return _Staged(extra_dirs, lines, present, absent, failed, older, members)


def _render_sources_record(
    layout: SessionLayout, staged: _Staged, entries: Sequence[BundleEntry] = ()
) -> str:
    """The per-source record, written into the archive as `SOURCES.txt`.

    ``evidence_bundle``'s own manifest reports what it saw; it cannot report a
    file it was never handed. This is the other half: every path this session
    *asked for*, and what became of it, read from the bundle's ``entries`` so a
    file the budget refused is never called archived
    (:mod:`platterpus.session_sources_record`).
    """
    return render_sources_record(
        stamp=layout.stamp,
        root=layout.root,
        bundle=layout.bundle,
        lines=staged.lines,
        members=staged.members,
        counts={
            "present": staged.present,
            "absent": staged.absent,
            "failed": staged.failed,
            "older": staged.older,
        },
        entries=entries,
    )


def _album_scan_facts(album_dirs: Sequence[Path]) -> dict[str, str]:
    """How many album folders went in — and how many were dropped getting here.

    ``build_bundle``'s manifest names every folder it *received*, which is a
    complete account of its own input and no account at all of what was cut
    before it. :func:`session_album_dirs` caps its result, so the bundle could
    honestly name 40 folders while a 41st finished rip existed on disk and was
    never mentioned anywhere. This is the line that closes that.

    **Tri-state, never a comforting zero.** A caller who passes a plain list has
    not told us whether anything was dropped, and writing ``0`` there would be an
    invented fact of exactly the kind this project refuses to write for an
    unreaped exit code. It says *not determined* instead.
    """
    facts = {"album folders": str(len(album_dirs))}
    if isinstance(album_dirs, AlbumScan):
        facts["album folders examined"] = str(album_dirs.examined)
        facts["album folders dropped"] = str(album_dirs.dropped)
    else:
        facts["album folders dropped"] = (
            "not determined — the caller passed a plain sequence, which carries "
            "no record of the scan that produced it"
        )
    return facts


def finish_session(
    layout: SessionLayout,
    *,
    sources: Sequence[Path],
    embedded_text: Mapping[str, str] | None = None,
    app_version: str = __version__,
    outcome: str = "acceptance test session",
    facts: Mapping[str, str] | None = None,
    album_dirs: Sequence[Path] = (),
    record_files: Sequence[Path] | None = None,
    records_dropped: int = 0,
    rips_made: RipCount | None = None,
    records: RunRecords | None = None,
) -> BundleResult:
    """Pack the session into **one file**. Never raises.

    Delegates the archive itself to
    :func:`~platterpus.evidence_bundle.build_bundle` — the allowlist that refuses
    audio, the head-and-tail bounding, the manifest that names every exclusion
    and the "never raises" guarantee all live there and are not repeated here.
    What this adds is the session's own record of *what it asked for*, including
    the paths that were not there (see :func:`_render_sources_record`).

    ``embedded_text`` is written into the archive verbatim as ``name ->
    contents`` — for text that lives in memory rather than in a file, such as the
    run's diagnostics blob. Keeping it a parameter is what lets this module stay
    Qt-free.

    **One thing a caller must not do:** name an album folder in ``sources``. See
    :func:`_stage` — a directory source is admitted under the *widened* allowlist
    that exists for this program's own screenshots, and an album folder's `.png`
    is record-label artwork. Audio cannot get in either way; artwork can.

    ``album_dirs`` is the safe route for exactly that, and it is why the parameter
    exists separately: it goes to ``build_bundle``'s own album channel, which is
    held to the STRICT allowlist however many folders are passed. An acceptance
    session rips several discs, and without this its bundle carried the app log
    and the transcript but **none of the per-album text artifacts** the shell
    collector it replaces had always gathered — the rip logs, cue sheets, reports
    and checksums that are the actual evidence a session exists to produce.

    ``record_files`` are the rips' `-j` records (:func:`session_diagnostics_records`),
    sent through the bundle's strict single-file route; each one named and missing
    gets a manifest row. ``None`` means the caller did not look, which the facts
    say, and is different from an empty list, which says none was found.

    ``rips_made`` is how many rips the run made by its own record
    (``rip_log_tally.rips_made``); the bundle's ``RIPLOGS.txt`` sets it against
    the rip folders found and the logs carried (TASKS R355). ``None``, when the
    caller has no run record, is said as not determined, never as zero.

    ``records`` is the run's records, gathered by the caller from the ONE list
    both bundle paths build from (`run_bundle_records.gather`, TASKS R363): its
    in-memory texts go in beside ``embedded_text``, and the late records,
    ``RIPLOGS.txt``, ``UNGRADED.txt`` and the accounting at the foot of
    ``SOURCES.txt``, are written by `run_bundle_records.late_records`, the
    function the script console's bundle calls too. ``None`` (a caller with no
    run) still gets every late record, saying what it could not know.

    A failure comes back as :attr:`BundleResult.error`. An overnight session that
    has just finished six hours of ripping must not lose its evidence to a bug in
    the packaging step, and a crash at that moment would be indistinguishable
    from the run itself failing.
    """
    result = BundleResult()
    try:
        staged = _stage(layout, sources)
        run = (
            records
            if records is not None
            else run_bundle_records.without_run(dict(embedded_text or {}), rips_made)
        )
        rips = run.rips
        text: dict[str, str] = {**dict(embedded_text or {}), **run.texts}
        # Written by us after the bundle has judged every file, and they replace
        # a caller's key of the same name: they are the omission records.
        for late in run_bundle_records.LATE_RECORDS:
            text.pop(late.name, None)
        result = build_bundle(
            dest_dir=layout.bundle.parent,
            kind=layout.kind,
            run_bundle=True,
            stamp=layout.stamp,
            app_version=app_version,
            outcome=outcome,
            facts={
                **dict(facts or {}),
                "session folder": str(layout.root),
                "sources collected": str(staged.present),
                "sources older than the session": str(staged.older),
                "sources absent": str(staged.absent),
                "sources failed": str(staged.failed),
                **_album_scan_facts(album_dirs),
                rip_log_tally.FACT_KEY: (
                    rips.sentence()
                    if rips is not None
                    else "not determined: the caller has no run record"
                ),
                **(
                    _record_facts(record_files, records_dropped, album_dirs)
                    if record_files is not None
                    else {
                        "ripper -j records": "not determined: the caller did not look"
                    }
                ),
            },
            album_dirs=list(album_dirs),
            files=diagnostics_record.bundle_members(record_files or ()),
            log_dir=_NO_LOG_SWEEP,
            extra_dirs=staged.extra_dirs,
            extra_text=text,
            # SOURCES.txt (every path asked for, then every record of the one
            # list), RIPLOGS.txt (rips made against logs carried, R355, each
            # rip without one named, R363) and UNGRADED.txt (what went wrong
            # that no step graded, R363): all from the bundle's own verdicts,
            # by the one function the script console's bundle calls too.
            late_text=lambda entries: run_bundle_records.late_records(
                entries,
                run,
                sources_head=_render_sources_record(layout, staged, entries),
                album_dirs=list(album_dirs),
                dropped_by_scan=getattr(album_dirs, "dropped", None),
                until=datetime.now(UTC),
            ),
        )
    except Exception as exc:  # noqa: BLE001 — must never crash a finished session
        log.exception("could not pack the acceptance session")
        result.error = f"{type(exc).__name__}: {exc}"
    if result.ok and result.path is not None:
        log.info("SEND THIS ONE FILE: %s", result.path)
    else:
        log.error(
            "could not pack the session (the folder is still complete at %s): %s",
            layout.root,
            result.error,
        )
    return result


#: What marks a directory as a rip's album folder. Every finished rip writes
#: one beside its log, so its presence is the app's own evidence that a rip
#: landed there — rather than a guess from the folder's name, which comes from
#: MusicBrainz metadata and is not ours to predict (the 2026-08-23 defect where
#: a predicted folder name missed by one glyph and a finished rip was
#: overwritten).
RIP_REPORT_GLOB: Final[str] = "*.platterpus.json"

#: The SECOND thing that marks a rip folder: a log **cyanrip itself** wrote.
#:
#: A script's `cyanrip` verb runs the ripper directly, with no app rip around it,
#: so its folder (`cyanrip ... -D r16deemphon`, the acceptance script's P3) has
#: cyanrip's log and cue and audio but **no `*.platterpus.json`** — and the scan
#: above never saw it. On the 2026-09-28 Full acceptance run those folders were also written
#: outside the session (the verb had no working folder; fixed in the same change),
#: so their logs were missing from the bundle twice over.
#:
#: Judged by CONTENT, not by the `.log` suffix alone: an album folder routinely
#: holds our own EAC-compatible export and could hold anybody's log, and only a
#: file cyanrip wrote is evidence that the ripper wrote into this folder. The
#: predicate is the parsers' own (`looks_like_cyanrip_log`), so the scan and the
#: log reader cannot disagree about what a cyanrip log is.
RIPPER_LOG_GLOB: Final[str] = "*.log"

#: How much of a candidate log the scan reads to find cyanrip's banner. The banner
#: is the first line today and within the first five non-blank lines by contract
#: (`parsers.cyanrip_log._BANNER_SEARCH_LINES`); 16 KiB covers those lines even
#: behind cyanrip's `Invoked as:` line, which carries the whole argv (2 KB for a
#: fourteen-track rip). Bounded so a huge unrelated `.log` costs a read, not a load.
_RIPPER_LOG_SNIFF_BYTES: Final[int] = 16 * 1024


def _is_ripper_log(path: Path) -> bool:
    """Did cyanrip write this file? Reads a bounded head. Never raises."""
    from platterpus.parsers.cyanrip_log import looks_like_cyanrip_log

    try:
        with path.open("rb") as handle:
            head = handle.read(_RIPPER_LOG_SNIFF_BYTES)
    except OSError as exc:
        log.warning("could not read %s to see whether cyanrip wrote it: %r", path, exc)
        return False
    return looks_like_cyanrip_log(head.decode("utf-8", errors="replace"))


class AlbumScan(list[Path]):
    """The album folders a scan kept, carrying what it had to leave behind.

    **Why a `list` subclass and not a dataclass.** The count has to arrive at the
    bundle, and the route it must travel is an existing one:
    ``session_album_dirs(...)`` → ``finish_session(album_dirs=...)`` →
    ``build_bundle``. A dataclass would make every caller unpack it, and a
    caller that forgets is a caller that silently reports nothing — which is the
    defect being fixed, moved one function along. Being a `list[Path]` means the
    value flows exactly as it did, compares equal to the plain list a test
    writes, and the counts ride along for whoever asks.

    It is deliberately not clever: no ``__getattr__``, no properties, no
    behaviour changed. Two integers on a list.

    :attr:`examined` is how many distinct album folders the scan actually found;
    :attr:`dropped` is how many of them the cap discarded. ``examined ==
    len(self) + dropped`` always, which is what makes the pair checkable rather
    than merely reported.
    """

    #: Distinct album folders found before the cap was applied.
    examined: int
    #: How many of those the cap discarded — the number that used to vanish.
    dropped: int

    def __init__(self, folders: Iterable[Path], *, examined: int, dropped: int) -> None:
        super().__init__(folders)
        self.examined = examined
        self.dropped = dropped


#: How many rip folders one session's scan keeps (TASKS R355, 2026-12-14). It
#: was 40, and the Full acceptance run of 2026-12-13 made about eighty: the scan
#: kept the newest forty and the bundle carried half the run's rip logs. A Full
#: run now makes well over a hundred (its reference-disc tests, the census, the
#: damaged disc), so the cap is the records' (``session_diagnostics_records``):
#: it still bounds a rips folder pointed at a whole music library, and every
#: folder's logs go in before any report (``evidence_bundle._collect``).
ALBUM_FOLDER_LIMIT: Final[int] = 400


def session_album_dirs(
    search_roots: Sequence[Path], *, since: float, limit: int = ALBUM_FOLDER_LIMIT
) -> AlbumScan:
    """Album folders that received a rip DURING this session. Never raises.

    **Why discovered and not remembered.** The obvious alternative is for the
    session to record each folder as its rips finish. That fails exactly when it
    matters: a run that crashes, is cancelled, or ends in a way the bookkeeping
    did not anticipate still leaves finished rips on disk, and those are the ones
    somebody needs to send. Reading the disk answers "what is actually there",
    which is a different and more reliable question than "what do we think we
    did" (`CLAUDE.md`: *why am I predicting this at all when I could read it?*).

    ``since`` is a POSIX timestamp taken when the session started, passed in
    rather than read from a clock here so a test can pin it. A folder is included
    when its report file was modified at or after that moment — so a library full
    of previous rips does not end up in the archive, and a rip from this session
    does even if its folder existed before.

    **Two markers, one folder each.** A folder is a rip folder when it holds this
    app's rip report (:data:`RIP_REPORT_GLOB`) *or* a log cyanrip wrote
    (:data:`RIPPER_LOG_GLOB`) — the second is how the folders a script's
    ``cyanrip`` verb makes are found, since no app rip ran to write a report. Both
    go through ``build_bundle``'s strict album channel: their log and cue go in,
    their audio is refused and named.

    ``limit`` bounds a pathological case rather than a normal one: a
    misconfigured output directory pointing at a whole music library would
    otherwise put hundreds of folders through the bundler. Ordering newest-first
    decides **which** folders survive that cap, so what is kept is the most
    recent work rather than an arbitrary slice.

    **Ordering is not visibility, and this docstring used to claim it was.** It
    argued that newest-first plus a manifest naming every folder received meant
    the archive "never implies it covers more than it does" — true of the folders
    that arrived, and silent about the ones that never did. A folder past the cap
    left no count, no manifest line and no log entry: a 41st finished rip could
    sit on disk while a complete-looking bundle carried 40 and said nothing at
    all about the one it dropped. So the loss is returned (:class:`AlbumScan`),
    written into
    the bundle's facts (:func:`_album_scan_facts`) and logged here. A cap that
    cannot be seen is a silent truncation, and this module's whole subject is
    that a silent truncation reads as completeness.
    """
    found: dict[Path, float] = {}
    for root in search_roots:
        try:
            if not root.is_dir():
                continue
            for report in root.rglob(RIP_REPORT_GLOB):
                try:
                    modified = report.stat().st_mtime
                except OSError:
                    continue
                if modified < since:
                    continue
                folder = report.parent
                found[folder] = max(found.get(folder, 0.0), modified)
            # The folders a script's `cyanrip` verb wrote (see `RIPPER_LOG_GLOB`).
            # An app rip's folder qualifies both ways and is counted once: `found`
            # is keyed by folder.
            for ripper_log in root.rglob(RIPPER_LOG_GLOB):
                try:
                    modified = ripper_log.stat().st_mtime
                except OSError:
                    continue
                # Cheap test first: only a log from THIS session is read at all.
                if modified < since or not _is_ripper_log(ripper_log):
                    continue
                folder = ripper_log.parent
                if folder == root:
                    # `-D .` put the log in the search root itself. Taking the
                    # ROOT as an album folder would archive every album in it a
                    # second time under another name, pushing later files out of
                    # the size budget, so it is left out — and said so, because
                    # the app log is in the bundle and a reader can find this.
                    log.warning(
                        "a cyanrip log sits directly in the rips folder %s (a -D "
                        "that named the folder itself); it is NOT collected: %s",
                        root,
                        ripper_log.name,
                    )
                    continue
                found[folder] = max(found.get(folder, 0.0), modified)
        except OSError as exc:
            # A search root we cannot read is a fact about this machine, not a
            # reason to lose the roots we can.
            log.warning("could not scan %s for rip folders: %r", root, exc)
    newest_first = sorted(found.items(), key=lambda item: item[1], reverse=True)
    kept = [folder for folder, _ in newest_first[:limit]]
    dropped = len(found) - len(kept)
    if dropped:
        # To the log as well as to the return value, because the app log is
        # itself inside the bundle: a reader who wonders why a rip they remember
        # is not in the archive can find the sentence that says so.
        log.warning(
            "the album-folder scan found %d rip folder(s) and the cap of %d kept "
            "the newest %d — %d were dropped and are NOT in the bundle",
            len(found),
            limit,
            len(kept),
            dropped,
        )
    return AlbumScan(kept, examined=len(found), dropped=dropped)


#: What marks a rip's `-j` record: the name this app gives every one
#: (`cyanrip_backend.diagnostics_record_name`). cyanrip writes it in the folder it
#: ran in, the rips ROOT, which the album scan above never takes as an album
#: folder, so up to 0.6.65 no acceptance bundle carried one and none said so (the
#: fork's reading of our 2026-10-04 runs,
#: `cyanrip@6c19f8f:docs/rig-2026-10-04-174a134/README.md:274`). The record is
#: written at the ripper's exit with its exit code and how the rip ended, so it is
#: the evidence of whether each ripper exited.
DIAGNOSTICS_RECORD_GLOB: Final[str] = "cyanrip-diagnostics-*.json"


def session_diagnostics_records(
    search_roots: Sequence[Path], *, since: float, limit: int = 400
) -> tuple[list[Path], int]:
    """The `-j` records written DURING this session, newest first, and how many
    the cap dropped. Never raises.

    **The cap is 400 from 2026-11-11** (it was 80): from 0.7.122 every
    verified-read chase read keeps its record too (`chase_record_keep.py`, the
    fork's round 39 lap 1 S10), up to 16 reads a track, and section R's five
    whole-disc rips each chase, so 80 could drop the earliest rips' records,
    the ones G4 compares. A record is 20 to 160 kB, so 400 stay well inside the
    bundle's 64 MB, which is spent after the app log and the album folders.

    Discovered on disk like the album folders, for the same reason: a run that
    ended badly still leaves the records of the rips it made.
    """
    found: dict[Path, float] = {}
    for root in search_roots:
        try:
            if not root.is_dir():
                continue
            for record in root.rglob(DIAGNOSTICS_RECORD_GLOB):
                try:
                    modified = record.stat().st_mtime
                except OSError:
                    continue
                if modified >= since and record.is_file():
                    found[record] = modified
        except OSError as exc:
            log.warning("could not scan %s for ripper -j records: %r", root, exc)
    newest_first = sorted(found.items(), key=lambda item: item[1], reverse=True)
    kept = [record for record, _ in newest_first[:limit]]
    dropped = len(found) - len(kept)
    if dropped:
        log.warning(
            "the -j record scan found %d and the cap of %d kept the newest; %d "
            "are NOT in the bundle",
            len(found),
            limit,
            dropped,
        )
    return kept, dropped


def _record_facts(
    records: Sequence[Path], dropped: int, album_dirs: Sequence[Path]
) -> dict[str, str]:
    """The record count, and a reading of it when rips landed and none came."""
    said = f"{len(records)} found in the rips folders"
    if dropped:
        said += f", {dropped} more dropped by the cap"
    if not records and album_dirs:
        said += (
            f" although {len(album_dirs)} album folder(s) did: every app rip asks "
            "for one (-j), and cyanrip writes it as it exits, so each ripper "
            "either exited before writing it or wrote it outside these folders"
        )
    return {
        "ripper -j records": said,
        # Every invocation whose record is missing, named with the reason its
        # rip's report gives (TASKS R9): the scan above cannot name an absence.
        "ripper -j records missing": record_fate.record_absences(
            album_dirs, records, report_glob=RIP_REPORT_GLOB
        ),
    }


# --- A run's rip does not outlive the session (2026-10-04) -----------------------

#: How often a session whose run has ended looks again for its rip to stop.
RIP_POLL_MS: Final[int] = 1000


def rip_wait_s() -> float:
    """How long a finished session waits for a rip still reading to stop.

    The app's own wait for a cancelled rip's log, then its wait for the reader
    to let go of the drive before the securing pass's folder is cleared (TASKS
    R251), plus half a minute for the finish handler and the post-rip work it
    starts; asked of the rip worker so the three cannot drift apart.
    """
    from platterpus.reader_release import READER_RELEASE_WAIT_S
    from platterpus.workers.rip_worker import cancelled_log_wait_s

    return cancelled_log_wait_s() + READER_RELEASE_WAIT_S + 30.0


def post_rip_wait_s() -> float:
    """How long a finished session waits for the last rip's post-rip checks.

    Run B (2026-10-21): the session packed its bundle one second after the rip
    stopped, and the CTDB and FLAC results landed 68 and 73 s later, so the
    bundled report carried `verification_result_missing`. Ten minutes is the
    wait `expect-verification` gives the same checks by default; past it the
    bundle is packed and names the checks still running.
    """
    return 600.0


def rescue_wait_s() -> float:
    """How long a finished session waits for a cancelled rip's rescue to answer.

    The countdown before the rescue looks, the longest it waits for the drive to
    be let go of, and a margin for the signal it may then send; asked of the
    modules that own them, so the three cannot drift apart (TASKS R409).
    """
    from platterpus.cancel_rescue import RESCUE_READ_WAIT_S
    from platterpus.drive_control import FORCE_STOP_COUNTDOWN_S

    return FORCE_STOP_COUNTDOWN_S + RESCUE_READ_WAIT_S + 15.0


def ripper_processes_fact() -> dict[str, str]:
    """The ripper processes the host sees as the bundle is packed. Never raises.

    The session's facts say whether a rip was still reading when the run ended;
    this is the host's own answer at the moment of packing, so a bundle packed
    around a live reader says so even when the app did not know of one. Asked
    off the GUI thread (``pgrep`` is a subprocess), with the exit check's probe.
    """
    from platterpus import drive_control

    try:
        readers = drive_control.running_readers()
    except Exception:  # noqa: BLE001 — a fact must never stop the packing
        log.exception("could not ask which ripper processes are running")
        readers = None
    if readers is None:
        value = "not determined (pgrep gave no answer)"
    elif not readers:
        value = "none"
    else:
        value = "STILL RUNNING: " + ", ".join(readers)
    return {"ripper processes when packed": value}
