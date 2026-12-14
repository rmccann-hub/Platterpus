"""Tests for :mod:`platterpus.test_session` — the in-app acceptance session.

**What these are really checking.** The module replaces three bash scripts whose
one job was to put a single, audio-free archive somewhere the operator can find
it. Each test below pins a decision that was made in that bash and would be
silently easy to lose in a rewrite:

* the path decisions are **pure**, so they can be asserted at all;
* **everything a session makes is inside ONE folder**, the bundle included
  (maintainer, 2026-09-24: *"keep this all contained to 1 folder"*) — and the
  rips sit beside the evidence, never inside the part bundled under the
  image-admitting allowlist;
* a source that was **not there** is still named, because an absence nobody can
  see reads as a complete bundle;
* **no audio can get in**, and the archive says so itself.

Every archive assertion carries a floor. A check that can be satisfied by finding
nothing is decoration: "no `.flac` in the archive" passes perfectly against an
archive with nothing in it at all.
"""

from __future__ import annotations

import os
import tarfile
from datetime import UTC, datetime
from pathlib import Path

import pytest

from platterpus import test_session
from platterpus.evidence_bundle import bundle_filename
from platterpus.paths import send_dir
from platterpus.test_session import (
    RIG_PARENT_NAME,
    SESSION_DIR_PREFIX,
    SOURCES_RECORD_NAME,
    STAMP_FORMAT,
    SessionLayout,
    _stage,
    builtin_acceptance_script,
    builtin_acceptance_script_path,
    downloads_dir,
    finish_session,
    plan_session,
    prepare_session,
    rig_parent,
    session_album_dirs,
    session_sources,
    session_stamp,
)

#: One fixed stamp for every test. Fixed, because a stamp read from the clock
#: makes every path below unassertable — which is the reason the module takes it
#: as a parameter rather than generating it.
STAMP = "20260828T010203Z"


def _members(archive: Path) -> list[str]:
    with tarfile.open(archive, "r:gz") as tar:
        return tar.getnames()


def _member_text(archive: Path, name: str) -> str:
    with tarfile.open(archive, "r:gz") as tar:
        handle = tar.extractfile(name)
        assert handle is not None, f"{name} is in the archive but not readable"
        return handle.read().decode("utf-8")


# ---------------------------------------------------------------------------
# The packaged acceptance script
# ---------------------------------------------------------------------------


def test_builtin_script_path_is_absolute_and_inside_the_package() -> None:
    """The path is decided without touching the disk, so it always answers.

    An error message that cannot name the file it looked for is not a diagnosis.
    """
    path = builtin_acceptance_script_path()
    assert path.is_absolute()
    assert path.name == "fullacceptance.txt"
    assert path.parent.name == "rig_scripts"
    # Inside the installed package, not beside the checkout: that is what makes
    # it reachable identically from a source tree, a pipx install and the
    # AppImage.
    import platterpus

    assert Path(platterpus.__file__).resolve().parent in path.parents


def test_the_menu_and_run_script_name_one_directory_of_shipped_scripts() -> None:
    """Two routes to the shipped scripts, one directory — asserted as a relation.

    Tools → Run acceptance test… opens this module's path; `--run-script` falls
    back to `uiscript.find_script.packaged_scripts_dir()`. If the two ever named
    different directories, the menu and the command line would run different
    copies of "the acceptance test" and both would report success.
    """
    from platterpus.uiscript.find_script import (
        PACKAGED_SCRIPT_DIR_NAME,
        packaged_scripts_dir,
    )

    assert test_session.BUILTIN_SCRIPT_DIR_NAME == PACKAGED_SCRIPT_DIR_NAME
    assert builtin_acceptance_script_path().parent == packaged_scripts_dir()


def test_builtin_script_reports_presence_rather_than_raising() -> None:
    """Present or absent, it answers with a sentence — it never raises.

    Written as the *relation* between the two functions rather than as an
    assertion about today's tree, so it keeps testing something once the script
    file is added: the pure path function says where it would be, and this one
    says whether it is really there, and the two must agree.
    """
    expected = builtin_acceptance_script_path()
    found, explanation = builtin_acceptance_script()
    assert explanation, "an explanation is always written, in both directions"
    assert str(expected) in explanation, "the message must name the path it used"
    if expected.is_file():
        assert found == expected
    else:
        assert found is None


def test_a_missing_packaged_script_is_reported_not_raised(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The error branch, exercised on purpose.

    The relation test above only runs whichever branch today's tree happens to
    take, and the packaged script is present — so the branch that *matters* (a
    build that shipped without it) would otherwise never execute and could not be
    said to work. A build with the `package-data` entry missing is exactly the
    failure this reporting exists for.
    """
    monkeypatch.setattr(test_session, "BUILTIN_SCRIPT_DIR_NAME", "no_such_directory")

    found, explanation = builtin_acceptance_script()

    assert found is None
    assert "no_such_directory" in explanation, "the message must name where it looked"
    assert "fullacceptance.txt" in explanation


# ---------------------------------------------------------------------------
# plan_session is pure
# ---------------------------------------------------------------------------


def test_plan_session_is_pure(tmp_path: Path) -> None:
    """Same arguments, equal result — and nothing appears on disk.

    Purity is not a style preference here: it is what lets the one-folder rule
    below be asserted without a filesystem, and what stops a "decide where it
    goes" function from quietly creating the place it decided on.
    """
    first = plan_session(home=tmp_path, stamp=STAMP)
    second = plan_session(home=tmp_path, stamp=STAMP)
    assert first == second

    # Floor: the call really did produce paths under `tmp_path`, so "nothing was
    # created" is a statement about a call that did something.
    assert first.root.parent == rig_parent(tmp_path)
    assert first.transcript.parent == first.evidence
    assert first.artifacts.parent == first.evidence

    # And the disk is untouched.
    assert list(tmp_path.iterdir()) == []


def test_plan_session_names_the_folder_in_the_cross_machine_alphabet(
    tmp_path: Path,
) -> None:
    """Lowercase ASCII alphanumerics only — a rig run was lost to this once.

    Asserted as a relation against `evidence_bundle.bundle_filename` rather than
    against a hand-written expected string, because those two spellings must not
    be able to drift apart: the archive's name and the folder's name descend from
    one stamp and a "send me this file" instruction has to name a file that
    exists.
    """
    layout = plan_session(home=tmp_path, stamp=STAMP)
    slug = layout.root.name[len(SESSION_DIR_PREFIX) :]
    assert slug == STAMP.lower().replace(":", "")
    assert slug.isalnum() and slug.islower()
    assert layout.bundle.name == bundle_filename(STAMP, layout.kind)
    assert slug in layout.bundle.name


def test_session_stamp_formats_the_moment_it_is_given() -> None:
    """The clock is the caller's business; this only formats."""
    moment = datetime(2026, 8, 28, 1, 2, 3, tzinfo=UTC)
    assert session_stamp(moment) == STAMP
    assert moment.strftime(STAMP_FORMAT) == STAMP


# ---------------------------------------------------------------------------
# ONE folder — every path, the bundle included
# ---------------------------------------------------------------------------


def test_every_path_is_inside_the_one_session_folder(tmp_path: Path) -> None:
    """*"stop polluting my home folder, keep this all contained to 1 folder"*.

    The bundle used to go to `~/Downloads`, the run's transcript and screenshots
    to the app's data directory, and the rips to the music library. Every
    working path a session plans is now under `root`, and `root` is under the
    one rig parent. The bundle alone is not: it goes to the one folder of files
    to send beside the sessions (the owner, 2026-12-05, TASKS R270).
    """
    (tmp_path / "Downloads").mkdir()  # present, and still not used
    layout = plan_session(home=tmp_path, stamp=STAMP)
    assert layout.root.parent == rig_parent(tmp_path)
    # SWEPT, not listed: this named six fields, so the seventh — the per-rip
    # bundle folder, added 2026-09-24 — would have been outside its population.
    import dataclasses

    paths = {
        f.name: getattr(layout, f.name)
        for f in dataclasses.fields(layout)
        if isinstance(getattr(layout, f.name), Path)
        and f.name not in ("root", "bundle")
    }
    assert len(paths) >= 6, f"the sweep found too few paths to mean anything: {paths}"
    for name, path in paths.items():
        assert path.is_relative_to(layout.root), f"{name} is outside: {path}"
    assert layout.bundle == send_dir(tmp_path) / bundle_filename(STAMP, layout.kind)
    assert layout.bundle.parent.parent == rig_parent(tmp_path)
    assert not layout.rip_bundles.is_relative_to(layout.evidence)


def test_the_rips_are_never_inside_the_image_admitting_evidence_folder(
    tmp_path: Path,
) -> None:
    """`evidence` is bundled under the allowlist that admits `.png`; an album
    folder's `.png` is record-label artwork (Critical rule #8). So the rips are a
    SIBLING of `evidence`, and a source inside them is refused by the stager."""
    home, layout = _prepared(tmp_path)
    assert not layout.rips.is_relative_to(layout.evidence)
    assert not layout.bundle.is_relative_to(layout.evidence), "it would archive itself"
    album = layout.rips / "Artist" / "Album"
    album.mkdir(parents=True)
    (album / "cover.png").write_bytes(b"\x89PNG artwork")
    staged = _stage(layout, [album])
    assert album not in staged.extra_dirs.values()
    assert any("REFUSED" in line for line in staged.lines), staged.lines
    assert staged.extra_dirs == {"session": layout.evidence}


def test_a_downloads_file_rather_than_a_directory_is_not_downloads(
    tmp_path: Path,
) -> None:
    """A *file* called `Downloads` is not a folder to put anything in."""
    (tmp_path / "Downloads").write_text("not a directory", encoding="utf-8")
    assert downloads_dir(tmp_path) is None


# ---------------------------------------------------------------------------
# prepare_session
# ---------------------------------------------------------------------------


def test_prepare_session_is_idempotent(tmp_path: Path) -> None:
    layout = plan_session(home=tmp_path, stamp=STAMP)
    prepare_session(layout)
    prepare_session(layout)  # again: must not raise
    assert layout.root.is_dir()
    assert layout.artifacts.is_dir()
    assert layout.run_dir.is_dir() and layout.rips.is_dir()
    assert not (tmp_path / "Downloads").exists()


# ---------------------------------------------------------------------------
# session_sources
# ---------------------------------------------------------------------------


def test_session_sources_keeps_a_path_that_does_not_exist(tmp_path: Path) -> None:
    """An absent artifact must still be NAMED, so the record can report it.

    Filtering by existence here is what makes "the EAC log was never written" and
    "we failed to collect the EAC log" look identical in the finished bundle.
    """
    layout = plan_session(home=tmp_path, stamp=STAMP)
    missing = tmp_path / "nowhere" / "eaclog.log"
    assert not missing.exists()

    sources = session_sources(
        layout, log_path=tmp_path / "logs" / "log.txt", extra=[missing]
    )

    assert missing in sources
    # The app log is named too, though nothing has created it.
    assert tmp_path / "logs" / "log.txt" in sources
    # Floor: the list is not simply "everything we were handed and nothing else".
    assert layout.transcript in sources
    assert layout.artifacts in sources
    assert len(sources) >= 4


def test_session_sources_deduplicates_and_keeps_order(tmp_path: Path) -> None:
    """A path named twice is collected once — and the first position wins."""
    layout = plan_session(home=tmp_path, stamp=STAMP)
    log_path = tmp_path / "logs" / "log.txt"
    duplicate = tmp_path / "extra.txt"

    sources = session_sources(
        layout,
        log_path=log_path,
        # `layout.artifacts` and `log_path` are already in the list; `duplicate`
        # is named twice by the caller.
        extra=[duplicate, layout.artifacts, duplicate, log_path],
    )

    assert len(sources) == len(set(sources)), "the list contains a duplicate"
    assert sources.count(duplicate) == 1
    assert sources.count(layout.artifacts) == 1
    assert sources.count(log_path) == 1
    # Order: the layout's own paths come first, then the log, then extras.
    assert sources.index(layout.transcript) < sources.index(log_path)
    assert sources.index(log_path) < sources.index(duplicate)


def test_session_sources_finds_log_rotations(tmp_path: Path) -> None:
    """`log.txt.1` and friends are collected; `log.txt.old` is not a rotation."""
    layout = plan_session(home=tmp_path, stamp=STAMP)
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    log_path = log_dir / "log.txt"
    log_path.write_text("current", encoding="utf-8")
    (log_dir / "log.txt.1").write_text("older", encoding="utf-8")
    (log_dir / "log.txt.2").write_text("oldest", encoding="utf-8")
    (log_dir / "log.txt.old").write_text("not a rotation", encoding="utf-8")

    sources = session_sources(layout, log_path=log_path)

    assert log_dir / "log.txt.1" in sources
    assert log_dir / "log.txt.2" in sources
    assert log_dir / "log.txt.old" not in sources


# ---------------------------------------------------------------------------
# finish_session — the archive
# ---------------------------------------------------------------------------


def _prepared(tmp_path: Path) -> tuple[Path, SessionLayout]:
    """A home with a prepared session in it. Returns (home, layout)."""
    home = tmp_path / "home"
    home.mkdir()
    layout = plan_session(home=home, stamp=STAMP)
    prepare_session(layout)
    return home, layout


def test_round_trip_produces_one_archive_with_the_text_artifacts(
    tmp_path: Path,
) -> None:
    """prepare → write → finish: one non-empty file holding what was named."""
    home, layout = _prepared(tmp_path)
    layout.transcript.write_text("step 1: pass\nstep 2: pass\n", encoding="utf-8")
    (layout.artifacts / "report.json").write_text('{"steps": 2}', encoding="utf-8")

    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    log_path = log_dir / "log.txt"
    log_path.write_text("the app log\n", encoding="utf-8")
    (log_dir / "log.txt.1").write_text("the rotated app log\n", encoding="utf-8")

    sources = session_sources(layout, log_path=log_path)
    result = finish_session(
        layout,
        sources=sources,
        embedded_text={"diagnostics.txt": "captured in memory, not from a file"},
    )

    assert result.ok, result.error
    assert result.path is not None
    # The bundler and the planner must agree about the deliverable's name; a
    # "send me this file" instruction that names a path nobody wrote is the
    # failure this relation prevents.
    assert result.path == layout.bundle
    assert layout.bundle.parent == send_dir(home), (
        "the bundle is not in the one folder of files to send"
    )
    assert layout.bundle.stat().st_size > 0

    members = _members(layout.bundle)
    # THE FLOOR. "no audio present" and "the archive is empty" are the same
    # assertion without one.
    assert len(members) >= 3, members
    assert "MANIFEST.txt" in members
    assert SOURCES_RECORD_NAME in members
    assert "diagnostics.txt" in members
    assert "session/transcript.txt" in members
    assert "session/artifacts/report.json" in members

    # Staged from outside the session folder, including the rotation. Each lands
    # in its own subfolder and KEEPS ITS FILENAME — the bundler judges what may
    # enter by that name, so a rotation renamed on the way in would be refused.
    #
    # TWO ROOTS, not one, since 2026-09-01: the current log stays under
    # `artifacts/` and a ROTATION is staged under `zz-applog-rotations/` so it
    # sorts after `transcript.txt` and cannot spend the byte budget the run's
    # pass/fail record needs. This assertion is about COLLECTION, so it spans
    # both roots; the ordering itself is pinned by
    # `test_the_transcript_is_charged_before_any_log_rotation`.
    staged = [
        n
        for n in members
        if n.startswith("session/artifacts/0")
        or n.startswith(f"session/{test_session._ROTATION_STAGE_DIR}/")
    ]
    assert sorted(n.rsplit("/", 1)[1] for n in staged) == ["log.txt", "log.txt.1"], (
        staged
    )
    log_member = next(n for n in staged if n.endswith("/log.txt"))
    assert "the app log" in _member_text(layout.bundle, log_member)
    assert "step 1: pass" in _member_text(layout.bundle, "session/transcript.txt")


def test_no_audio_can_enter_the_archive_and_the_manifest_says_so(
    tmp_path: Path,
) -> None:
    """Critical rule #8, proved rather than asserted.

    The audio here is a handful of zero bytes generated inside `tmp_path` — never
    a real track, and never anywhere inside the repository.
    """
    _, layout = _prepared(tmp_path)

    album = tmp_path / "Some Album"
    album.mkdir()
    (album / "riplog.log").write_text("track 1 CRC ABCD1234\n", encoding="utf-8")
    (album / "album.cue").write_text('FILE "x" WAVE\n', encoding="utf-8")
    (album / "track01.flac").write_bytes(b"\0" * 8)
    (album / "track02.wav").write_bytes(b"\0" * 8)
    (album / "cover.jpg").write_bytes(b"\0" * 8)

    result = finish_session(layout, sources=[album], embedded_text={})
    assert result.ok, result.error
    assert result.path is not None

    members = _members(result.path)
    # FLOOR FIRST: the text from that same directory really did get in, so the
    # absence of the audio below is about the filter and not about an empty walk.
    assert any(name.endswith("riplog.log") for name in members), members
    assert any(name.endswith("album.cue") for name in members), members

    assert not any(name.endswith(".flac") for name in members), members
    assert not any(name.endswith(".wav") for name in members), members
    # Record-label artwork is refused too: the widened image rule exists only for
    # screenshots this program takes of its own window.
    assert not any(name.endswith(".jpg") for name in members), members

    # AND THE EXCLUSION IS NAMED. A file quietly dropped leaves an archive that
    # reads as complete; the manifest is what makes the omission visible.
    manifest = _member_text(result.path, "MANIFEST.txt")
    assert "track01.flac" in manifest
    assert "track02.wav" in manifest
    assert "cover.jpg" in manifest
    assert "NOT INCLUDED" in manifest
    assert "excluded" in manifest
    assert "NO AUDIO IS PRESENT" in manifest


def test_a_directory_source_is_admitted_under_the_widened_image_rule(
    tmp_path: Path,
) -> None:
    """Pins the one hazard in this module, so it is known rather than latent.

    A directory source travels through ``evidence_bundle``'s ``extra_dirs``
    route, which widens the allowlist to admit `.png` — it exists for folders of
    screenshots this program took of its own window. That is correct for a
    session folder and **wrong for an album folder**, whose `cover.png` is
    record-label artwork.

    Audio is refused on both routes, so Critical rule #8's core is safe either
    way. This test exists so the *difference* is visible in the suite: if the
    routing ever changes, the change shows up here rather than in a bundle.
    """
    _, layout = _prepared(tmp_path)
    screenshots = tmp_path / "scriptrun"
    screenshots.mkdir()
    (screenshots / "step01.png").write_bytes(b"\0" * 8)
    (screenshots / "run.log").write_text("ran\n", encoding="utf-8")
    (screenshots / "track.flac").write_bytes(b"\0" * 8)

    result = finish_session(layout, sources=[screenshots], embedded_text={})
    assert result.ok, result.error
    assert result.path is not None

    members = _members(result.path)
    assert any(name.endswith("run.log") for name in members), members
    assert any(name.endswith("step01.png") for name in members), members
    # Audio never, on any route.
    assert not any(name.endswith(".flac") for name in members), members


def test_an_absent_source_is_named_in_the_record(tmp_path: Path) -> None:
    """The bundler cannot report a file it was never handed. This half can."""
    _, layout = _prepared(tmp_path)
    layout.transcript.write_text("ran\n", encoding="utf-8")
    missing = tmp_path / "nowhere" / "eaclog.log"

    result = finish_session(
        layout,
        sources=[layout.transcript, missing],
        embedded_text={},
    )
    assert result.ok, result.error
    assert result.path is not None

    record = _member_text(result.path, SOURCES_RECORD_NAME)
    assert "eaclog.log" in record
    assert "ABSENT" in record
    # Floor + the counts, so "1 absent" cannot be read off an empty record.
    assert "1 collected" in record
    assert "1 absent" in record


def test_two_sources_with_the_same_filename_both_survive(tmp_path: Path) -> None:
    """Staging must not let one `log.txt` overwrite another — or refuse it.

    This test found a real defect on its first run: the collision was originally
    broken by renaming the second file to `log.txt-1`, which is neither an
    allowed extension nor a recognised rotation, so the bundler dropped it. The
    archive still looked fine. Both halves are asserted below — two members, and
    both *bodies* — because "two files went in" and "two distinct files went in"
    are different claims.
    """
    _, layout = _prepared(tmp_path)
    first = tmp_path / "a"
    second = tmp_path / "b"
    first.mkdir()
    second.mkdir()
    (first / "log.txt").write_text("FIRST\n", encoding="utf-8")
    (second / "log.txt").write_text("SECOND\n", encoding="utf-8")

    result = finish_session(
        layout,
        sources=[first / "log.txt", second / "log.txt"],
        embedded_text={},
    )
    assert result.ok, result.error
    assert result.path is not None

    staged = [n for n in _members(result.path) if n.startswith("session/artifacts/")]
    assert len(staged) == 2, staged
    bodies = sorted(_member_text(result.path, name).strip() for name in staged)
    assert bodies == ["FIRST", "SECOND"]


def test_finish_session_returns_an_error_instead_of_raising(tmp_path: Path) -> None:
    """An unwritable destination is a value, never an exception.

    A session that has just spent the night ripping must not lose its evidence to
    a crash in the step that packages it — and a traceback at that moment is
    indistinguishable, to the operator, from the run itself having failed.
    """
    home = tmp_path / "home"
    home.mkdir()
    # A *file* where the archive's directory should be: `mkdir` cannot succeed,
    # and this works the same as root, which a chmod-based test would not.
    blocked = tmp_path / "blocked"
    blocked.write_text("i am a file, not a folder", encoding="utf-8")

    import dataclasses

    # The bundle's folder is always the session root now, so the failure is
    # forced by pointing the plan's bundle into the blocked path.
    layout = dataclasses.replace(
        plan_session(home=home, stamp=STAMP), bundle=blocked / bundle_filename(STAMP)
    )
    prepare_session(layout)
    layout.transcript.write_text("ran\n", encoding="utf-8")

    result = finish_session(
        layout, sources=[layout.transcript], embedded_text={}
    )  # must not raise

    assert not result.ok
    assert result.error, "a failure must say what went wrong"
    assert result.path is None
    # The session folder is still there, which is what the failure message tells
    # the operator to fall back to.
    assert layout.root.is_dir()
    assert layout.transcript.is_file()


# ==========================================================================
# session_album_dirs — which rips belong to THIS session
# ==========================================================================
#
# Discovered from disk rather than remembered as rips finish, because a run that
# crashes or is cancelled still leaves finished rips and those are exactly the
# ones somebody needs to send. `CLAUDE.md`: why am I predicting this at all when
# I could read it?


def _rip(root: Path, name: str, *, mtime: float) -> Path:
    folder = root / name
    folder.mkdir(parents=True, exist_ok=True)
    report = folder / "disc.platterpus.json"
    report.write_text("{}", encoding="utf-8")
    os.utime(report, (mtime, mtime))
    return folder


def test_only_rips_from_this_session_are_collected(tmp_path: Path) -> None:
    """The library the session wrote into is full of previous rips. Sending them
    all would bloat the archive and imply the session produced them."""
    old = _rip(tmp_path / "out", "Old Album", mtime=1_000.0)
    new = _rip(tmp_path / "out", "New Album", mtime=3_000.0)

    found = session_album_dirs([tmp_path / "out"], since=2_000.0)

    assert found == [new], f"expected only the session's own rip, got {found}"
    assert old not in found


def test_both_the_output_and_library_folders_are_searched(tmp_path: Path) -> None:
    """A finished rip is MOVED to the library folder, so a bundle that searched
    only the output directory would miss exactly the rips that succeeded."""
    staged = _rip(tmp_path / "out", "Still Working", mtime=3_000.0)
    filed = _rip(tmp_path / "library", "Finished", mtime=3_100.0)

    found = session_album_dirs([tmp_path / "out", tmp_path / "library"], since=2_000.0)

    assert set(found) == {staged, filed}, f"a search root was ignored: {found}"


def test_a_missing_search_root_does_not_lose_the_others(tmp_path: Path) -> None:
    """A root we cannot read is a fact about this machine, not a reason to drop
    the roots we can."""
    real = _rip(tmp_path / "out", "Album", mtime=3_000.0)
    found = session_album_dirs(
        [tmp_path / "does-not-exist", tmp_path / "out"], since=2_000.0
    )
    assert found == [real]


def test_the_cap_keeps_the_NEWEST_rips(tmp_path: Path) -> None:
    """A misconfigured output directory pointing at a whole library would
    otherwise put hundreds of folders through the bundler. What survives the cap
    must be the most recent work, not an arbitrary slice."""
    for index in range(6):
        _rip(tmp_path / "out", f"Album {index}", mtime=3_000.0 + index)

    found = session_album_dirs([tmp_path / "out"], since=2_000.0, limit=2)

    assert len(found) == 2, f"the cap was not applied: {found}"
    assert [p.name for p in found] == ["Album 5", "Album 4"], (
        f"the cap kept an arbitrary slice rather than the newest: {found}"
    )


def test_a_folder_with_no_rip_report_is_not_an_album_folder(tmp_path: Path) -> None:
    """The report file is the app's own evidence that a rip landed there. A
    folder name is MusicBrainz metadata and is not ours to predict — that
    prediction is what cost a 14-track master on 2026-08-23."""
    plain = tmp_path / "out" / "Just A Folder"
    plain.mkdir(parents=True)
    (plain / "notes.txt").write_text("x", encoding="utf-8")

    assert session_album_dirs([tmp_path / "out"], since=0.0) == []


# --- The second marker: a log CYANRIP wrote (a script's `cyanrip` verb folder) --
#
# The 2026-09-28 Full run's P3 folders (`cyanrip ... -D r16deemphon`) hold
# cyanrip's own log and cue and no `*.platterpus.json`, because no app rip ran.

#: cyanrip's banner as its logfile's first line reads, from the 2026-09-28 run
#: (`docs/handshake/artifactsround28/round28fullwholedisc.log`, line 1).
_CYANRIP_BANNER = "cyanrip 0.9.4-rc2+platterpus.17 (platterpus-fork-ge0471f4)"


def _verb_folder(root: Path, name: str, *, mtime: float, text: str) -> Path:
    folder = root / name
    folder.mkdir(parents=True, exist_ok=True)
    ripper_log = folder / "Unknown disc.log"
    ripper_log.write_text(text, encoding="utf-8")
    os.utime(ripper_log, (mtime, mtime))
    return folder


def test_a_folder_cyanrip_wrote_with_no_app_rip_is_an_album_folder(
    tmp_path: Path,
) -> None:
    folder = _verb_folder(
        tmp_path / "rips",
        "r16deemphon",
        mtime=3_000.0,
        text=f"{_CYANRIP_BANNER}\nInvoked as:     cyanrip -N -D r16deemphon\n",
    )
    assert session_album_dirs([tmp_path / "rips"], since=2_000.0) == [folder]


def test_a_log_cyanrip_did_not_write_does_not_make_an_album_folder(
    tmp_path: Path,
) -> None:
    """The suffix alone is not evidence: a `.log` is judged by what is in it."""
    _verb_folder(tmp_path / "rips", "notes", mtime=3_000.0, text="RIPPER LOG\n")
    assert session_album_dirs([tmp_path / "rips"], since=2_000.0) == []


def test_a_cyanrip_log_from_before_the_session_is_not_this_sessions(
    tmp_path: Path,
) -> None:
    _verb_folder(tmp_path / "rips", "old", mtime=1_000.0, text=_CYANRIP_BANNER)
    assert session_album_dirs([tmp_path / "rips"], since=2_000.0) == []


def test_a_cyanrip_log_in_the_rips_folder_itself_is_named_not_collected(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """`-D .` would make the ROOT an album folder and archive every album twice."""
    root = tmp_path / "rips"
    root.mkdir()
    stray = root / "Unknown disc.log"
    stray.write_text(_CYANRIP_BANNER, encoding="utf-8")
    os.utime(stray, (3_000.0, 3_000.0))
    album = _rip(root, "An Album", mtime=3_000.0)
    with caplog.at_level("WARNING", logger="platterpus.test_session"):
        found = session_album_dirs([root], since=2_000.0)
    assert found == [album], found
    assert "NOT collected" in caplog.text and "Unknown disc.log" in caplog.text


def test_an_app_rip_folder_is_counted_once_under_both_markers(tmp_path: Path) -> None:
    """An app rip holds a report AND cyanrip's log: one folder, one entry."""
    album = _rip(tmp_path / "rips", "Album", mtime=3_000.0)
    ripper_log = album / "Album.log"
    ripper_log.write_text(_CYANRIP_BANNER, encoding="utf-8")
    os.utime(ripper_log, (3_000.0, 3_000.0))
    scan = session_album_dirs([tmp_path / "rips"], since=2_000.0)
    assert scan == [album]
    assert scan.examined == 1 and scan.dropped == 0


def test_album_dirs_reach_the_bundle_under_the_strict_allowlist(
    tmp_path: Path,
) -> None:
    """End to end, and the half that matters: artwork from a discovered rip
    folder must NOT enter the archive (Critical rule #8)."""
    rip = _rip(tmp_path / "out", "Album", mtime=3_000.0)
    (rip / "disc.log").write_text("RIPPER LOG", encoding="utf-8")
    (rip / "cover.png").write_bytes(b"")

    layout = plan_session(home=tmp_path / "home", stamp="20260828T000000Z")
    prepare_session(layout)

    result = finish_session(
        layout,
        sources=[],
        album_dirs=session_album_dirs([tmp_path / "out"], since=2_000.0),
    )
    assert result.ok, result.error

    with tarfile.open(result.path) as tar:
        names = tar.getnames()
    assert any(n.endswith("disc.log") for n in names), (
        f"the rip's own log did not reach the bundle: {names}"
    )
    assert not [n for n in names if n.endswith(".png")], (
        f"cover art entered the archive from a rip folder: {names}"
    )


# ==========================================================================
# THE CAP'S LOSS MUST REACH THE MANIFEST
# ==========================================================================
#
# `session_album_dirs` caps its result at 40 folders. `build_bundle`'s manifest
# names every folder it RECEIVED — a complete account of its own input, and no
# account at all of what was cut before it. So the bundle could honestly name 40
# folders while a 41st finished rip sat on disk, mentioned nowhere.
#
# The mechanism for this shipped without a test, and the revert probe said so:
# zeroing the dropped count left every test passing. Written now because a count
# nobody asserts is a count that can quietly become 0 — which is the exact
# "invented fact" this project refuses to write for an unreaped exit code.


def test_the_number_of_folders_the_cap_dropped_reaches_the_facts() -> None:
    """The count is carried, not recomputed — assert it survives the handoff."""
    from platterpus.test_session import AlbumScan, _album_scan_facts

    got = _album_scan_facts(AlbumScan([Path("/a"), Path("/b")], examined=7, dropped=5))
    assert got["album folders"] == "2"
    assert got["album folders examined"] == "7"
    assert got["album folders dropped"] == "5", (
        f"the cap's loss did not reach the facts block: {got}"
    )


def test_a_plain_list_reports_the_dropped_count_as_NOT_DETERMINED() -> None:
    """Tri-state, never a comforting zero.

    A caller passing a plain sequence has not told us whether anything was cut.
    Writing `0` there would be an invented fact — the same one this project
    refuses to write for a child process it never reaped.
    """
    got = _album_scan_facts_plain([Path("/a")])
    assert got["album folders"] == "1"
    assert "not determined" in got["album folders dropped"].lower(), (
        f"a plain list was reported as though nothing was dropped: {got}"
    )
    assert got["album folders dropped"] != "0"


def _album_scan_facts_plain(dirs: list[Path]) -> dict[str, str]:
    from platterpus.test_session import _album_scan_facts

    return _album_scan_facts(dirs)


def test_the_scan_reports_what_it_dropped(tmp_path: Path) -> None:
    """End to end through the real scan, so the counts are not just a dataclass.

    `examined == len(result) + dropped` is the invariant that makes the pair
    checkable rather than two numbers that happen to be printed together.
    """
    for index in range(6):
        _rip(tmp_path / "out", f"Album {index}", mtime=3_000.0 + index)

    scan = session_album_dirs([tmp_path / "out"], since=2_000.0, limit=2)

    assert len(scan) == 2, f"the cap was not applied: {list(scan)}"
    assert scan.examined == 6, (
        f"examined should count every folder found: {scan.examined}"
    )
    assert scan.dropped == 4, f"the dropped count is wrong: {scan.dropped}"
    assert scan.examined == len(scan) + scan.dropped, (
        f"the invariant broke: {scan.examined} != {len(scan)} + {scan.dropped}"
    )


# ==========================================================================
# THE TRANSCRIPT MUST OUTRANK THE APP-LOG ROTATIONS
# ==========================================================================
#
# `_collect` was fixed on 2026-08-29 so log rotations could not crowd the rip
# evidence out of a full archive. This is the SAME defect at a second site, and
# it was found by an audit agent REFUTING the scope of that first fix.
#
# The session bundle passes `log_dir=_NO_LOG_SWEEP`, so its rotations do not go
# through `_collect`'s ordering at all — they are staged as files inside the
# session folder and reach `build_bundle` as an `extra_dirs` tree, which is
# walked with `sorted(rglob("*"))`. Under a single `artifacts/` root that gave
# `artifacts/03share/log.txt.1` … before `transcript.txt`: every rotation charged
# ahead of the one file that records whether a six-hour run passed.
#
# `docs/testing.md` §5.o — enforce a rule across the codebase, not at the place it
# was learned — landing on the very change that cited it.


def test_the_transcript_is_charged_before_any_log_rotation(tmp_path: Path) -> None:
    """Ordering, asserted on the real staged tree rather than on the constant.

    Reading `_ROTATION_STAGE_DIR` and checking it sorts late would pass on a
    build that never routed anything into it — the shape this suite refuses.
    """
    share = tmp_path / "share"
    share.mkdir()
    log = share / "log.txt"
    log.write_text("current", encoding="utf-8")
    for n in range(1, 4):
        (share / f"log.txt.{n}").write_text("R" * 10, encoding="utf-8")

    layout = plan_session(home=tmp_path, stamp=STAMP)
    prepare_session(layout)
    layout.transcript.write_text("THE TRANSCRIPT", encoding="utf-8")

    staged = _stage(layout, session_sources(layout, log_path=log))
    base = staged.extra_dirs["session"]
    order = [
        f.relative_to(base).as_posix() for f in sorted(base.rglob("*")) if f.is_file()
    ]

    assert "transcript.txt" in order, f"the transcript was not staged at all: {order}"
    rotations = [i for i, name in enumerate(order) if ".txt." in name]
    # A floor: with no rotations staged this test would pass having compared
    # nothing, which is exactly the failure mode it exists to guard against.
    assert len(rotations) >= 3, (
        f"no rotations were staged, so nothing was ordered: {order}"
    )
    transcript_at = order.index("transcript.txt")
    assert all(i > transcript_at for i in rotations), (
        "an app-log rotation is charged against the byte budget before the "
        f"transcript, so a full archive loses the run's pass/fail record: {order}"
    )


def test_the_current_log_is_still_staged_ahead_of_the_transcript(
    tmp_path: Path,
) -> None:
    """The other direction. Only the ROTATIONS moved.

    The current log explains a failure and keeps its place; a fix that swept the
    whole app log behind the transcript would pass the test above and lose the
    artifact that exists for every outcome.
    """
    share = tmp_path / "share"
    share.mkdir()
    log = share / "log.txt"
    log.write_text("current", encoding="utf-8")
    (share / "log.txt.1").write_text("R", encoding="utf-8")

    layout = plan_session(home=tmp_path, stamp=STAMP)
    prepare_session(layout)
    layout.transcript.write_text("T", encoding="utf-8")

    staged = _stage(layout, session_sources(layout, log_path=log))
    base = staged.extra_dirs["session"]
    order = [
        f.relative_to(base).as_posix() for f in sorted(base.rglob("*")) if f.is_file()
    ]
    current = [i for i, n in enumerate(order) if n.endswith("log.txt")]
    assert current, f"the current app log was not staged: {order}"
    assert current[0] < order.index("transcript.txt"), (
        f"the current app log lost its priority to the transcript: {order}"
    )


def test_many_sessions_add_exactly_ONE_entry_to_home(tmp_path: Path) -> None:
    """**The maintainer's requirement, stated as an assertion: stop littering $HOME.**

    Instruction, 2026-09-11: *"stop polluting my home directory. /Music/ ,
    /Downloads/ , these exist. if you need to make temprip or someother folder to
    user i can then delete"*.

    Every acceptance run used to create its own ``~/platterpustestsession<stamp>/``
    directly in ``$HOME``, and ``--rig-session`` added a ``~/platterpus-rig-<stamp>/``
    beside it, so the litter grew once per run and the operator had to garden it.

    **The timestamping was never the problem and is not being removed** — two runs
    must not overwrite each other's evidence. What changed is that the stamped
    folder goes inside one stable parent, so cleanup is a single
    ``rm -rf ~/platterpus-rig``.

    Counting entries is the assertion rather than checking a path, because a path
    check passes while a *second* writer quietly adds a different one — which is
    exactly how there came to be two kinds of litter rather than one.
    """
    stamps = ("20260101T000000Z", "20260102T000000Z", "20260103T000000Z")
    for stamp in stamps:
        prepare_session(plan_session(home=tmp_path, stamp=stamp))

    entries = sorted(p.name for p in tmp_path.iterdir())
    assert entries == [RIG_PARENT_NAME], (
        f"three sessions put {len(entries)} entries in $HOME: {entries}. Every "
        f"directory this project creates on the rig belongs under "
        f"{RIG_PARENT_NAME!r} so the operator can delete one thing."
    )

    # ...and the per-run isolation the stamping exists for is still intact.
    runs = sorted(p.name for p in (tmp_path / RIG_PARENT_NAME).iterdir())
    assert len(runs) == len(stamps), (
        f"containing the sessions collapsed them into each other: {runs}. Two "
        "runs overwriting one another is the failure the stamp prevents, and it "
        "would be a worse defect than the litter."
    )


# ---------------------------------------------------------------------------
# The rips' `-j` records (the fork's reading of our 2026-10-04 runs)
# ---------------------------------------------------------------------------


def _record(root: Path, stamp: str, *, mtime: float) -> Path:
    """A `-j` record where cyanrip writes one: the rips root it ran in."""
    root.mkdir(parents=True, exist_ok=True)
    record = root / f"cyanrip-diagnostics-{stamp}.json"
    record.write_text('{"schema": "cyanrip-diagnostics/6"}', encoding="utf-8")
    os.utime(record, (mtime, mtime))
    return record


def test_the_record_glob_matches_the_name_every_rip_is_given() -> None:
    """The scan and the argv builder name the record in two places; this is the
    relation, so a renamed record cannot drop out of every bundle unnoticed."""
    from fnmatch import fnmatch

    from platterpus.adapters.cyanrip_backend import diagnostics_record_name

    name = diagnostics_record_name()
    assert fnmatch(name, test_session.DIAGNOSTICS_RECORD_GLOB), name


def test_the_sessions_minus_j_records_reach_the_bundle_and_older_ones_do_not(
    tmp_path: Path,
) -> None:
    """Every acceptance bundle up to 0.6.65 carried none: the records sit in the
    rips root, which the album scan never takes as an album folder."""
    _, layout = _prepared(tmp_path)
    out = tmp_path / "out"
    album = _rip(out, "New Album", mtime=3_000.0)
    new = _record(out, "20261004T150000Z", mtime=3_000.0)
    old = _record(out, "20260901T000000Z", mtime=1_000.0)

    records, dropped = test_session.session_diagnostics_records([out], since=2_000.0)
    assert records == [new] and dropped == 0, records
    assert old not in records

    result = finish_session(
        layout,
        sources=[],
        album_dirs=[album],
        record_files=records,
        records_dropped=dropped,
    )
    assert result.ok and result.path is not None, result.error
    members = _members(result.path)
    assert f"ripperdiagnostics/{new.name}" in members, members
    assert not any(old.name in m for m in members), members
    manifest = _member_text(result.path, "MANIFEST.txt")
    assert "1 found in the rips folders" in manifest, manifest


def test_a_session_whose_rips_left_no_record_says_so(tmp_path: Path) -> None:
    """An absence named, not skipped: rips landed and no record did."""
    _, layout = _prepared(tmp_path)
    album = _rip(tmp_path / "out", "Album", mtime=3_000.0)

    result = finish_session(layout, sources=[], album_dirs=[album], record_files=[])
    assert result.ok and result.path is not None, result.error
    manifest = _member_text(result.path, "MANIFEST.txt")
    assert "0 found in the rips folders although 1 album folder(s) did" in manifest

    unasked = finish_session(layout, sources=[], album_dirs=[album])
    assert unasked.ok and unasked.path is not None, unasked.error
    assert "not determined: the caller did not look" in _member_text(
        unasked.path, "MANIFEST.txt"
    )


def test_the_manifest_names_a_securing_pass_whose_record_is_missing(
    tmp_path: Path,
) -> None:
    """TASKS R9: two of the 2026-10-13 run's eleven invocations left no record and
    the MANIFEST said nothing. The rip's report says what became of the securing
    pass's record, and the MANIFEST now names a missing one with that reason; the
    kept one of another rip, found by the scan, is not named."""
    import json

    _, layout = _prepared(tmp_path)
    out = tmp_path / "out"
    kept = _record(out, "20261013T150000Z-securingpass", mtime=3_000.0)
    lost = _rip(out, "secure reread", mtime=3_000.0)
    (lost / "disc.platterpus.json").write_text(
        json.dumps(
            {
                "outcome": {
                    "securing_pass_started": True,
                    "securing_pass_record": {
                        "state": "missing",
                        "path": "/tmp/platterpus-refix-x/cyanrip-diagnostics-1.json",
                        "detail": "the rip was cancelled, and cyanrip writes it late",
                    },
                }
            }
        ),
        encoding="utf-8",
    )
    fine = _rip(out, "whole disc", mtime=3_000.0)
    (fine / "disc.platterpus.json").write_text(
        json.dumps(
            {
                "outcome": {
                    "securing_pass_started": True,
                    "securing_pass_record": {
                        "state": "kept",
                        "path": str(kept),
                        "detail": None,
                    },
                }
            }
        ),
        encoding="utf-8",
    )

    result = finish_session(
        layout, sources=[], album_dirs=[lost, fine], record_files=[kept]
    )
    assert result.ok and result.path is not None, result.error
    manifest = _member_text(result.path, "MANIFEST.txt")
    assert "ripper -j records missing" in manifest, manifest
    assert "1 named by 2 rip report(s)" in manifest, manifest
    assert "secure reread: securing pass: the rip was cancelled" in manifest
    assert "whole disc: securing pass" not in manifest
    assert f"ripperdiagnostics/{kept.name}" in _members(result.path)


def test_the_record_cap_keeps_the_newest_and_counts_the_rest(tmp_path: Path) -> None:
    out = tmp_path / "out"
    stamps = [f"2026100{n}T000000Z" for n in range(1, 5)]
    made = [_record(out, s, mtime=3_000.0 + n) for n, s in enumerate(stamps)]
    records, dropped = test_session.session_diagnostics_records(
        [tmp_path / "missing", out], since=2_000.0, limit=2
    )
    assert records == [made[3], made[2]] and dropped == 2, (records, dropped)


# ---------------------------------------------------------------------------
# SOURCES.txt and MANIFEST.txt are one account (review B8, 2026-11-03 Full run)
# ---------------------------------------------------------------------------


def _archived_claims(record: str) -> tuple[list[str], list[str]]:
    """``(members SOURCES says are archived, members it says are not)``."""
    archived: list[str] = []
    refused: list[str] = []
    for line in record.splitlines():
        line = line.strip()
        if line.startswith("archived as "):
            archived.append(line.removeprefix("archived as "))
        elif line.startswith("NOT ARCHIVED — staged as "):
            refused.append(line.removeprefix("NOT ARCHIVED — staged as ").split(",")[0])
    return archived, refused


def test_sources_never_calls_a_file_archived_that_the_budget_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On the 2026-11-03 Full run SOURCES.txt said app-log rotations .6 to .10
    were "archived as" members that MANIFEST.txt said the 64 MiB budget refused:
    SOURCES was written when the files were staged, before the bundle decided.
    The relation, both ways: every member SOURCES calls archived is in the
    archive, every one it calls refused is not, and at least one of each."""
    from platterpus import evidence_bundle

    monkeypatch.setattr(evidence_bundle, "MAX_TOTAL_BYTES", 4000)
    # A session's bundle is a test run's, which spends the run budget (R355).
    monkeypatch.setattr(evidence_bundle, "MAX_RUN_TOTAL_BYTES", 4000)
    _, layout = _prepared(tmp_path)
    layout.transcript.write_text("ran\n", encoding="utf-8")
    share = tmp_path / "share"
    share.mkdir()
    log_path = share / "log.txt"
    log_path.write_text("current\n", encoding="utf-8")
    for n in range(1, 4):
        (share / f"log.txt.{n}").write_text("R" * 1500, encoding="utf-8")

    result = finish_session(layout, sources=session_sources(layout, log_path=log_path))
    assert result.ok and result.path is not None, result.error
    members = set(_members(result.path))
    record = _member_text(result.path, SOURCES_RECORD_NAME)
    archived, refused = _archived_claims(record)
    assert archived and refused, record
    assert all(m in members for m in archived), (archived, members)
    assert not any(m in members for m in refused), (refused, members)
    manifest = _member_text(result.path, "MANIFEST.txt")
    for member in refused:
        assert member in manifest and "budget was already spent" in manifest
    assert f"{len(refused)} not archived" in record, record


def test_a_rotation_older_than_the_session_is_named_and_left_on_disk(
    tmp_path: Path,
) -> None:
    """The same run spent 42 MB of the budget on app-log rotations last written
    days before it began, which hold none of its lines. Such a rotation is now
    named in SOURCES and not archived; one written during the session is, and the
    current log is collected whatever its age (it is not a rotation)."""
    from platterpus import session_sources_record

    # The record reads the stamp with its own copy of the format; tie the two.
    assert session_sources_record._STAMP_FORMAT == test_session.STAMP_FORMAT
    _, layout = _prepared(tmp_path)
    layout.transcript.write_text("ran\n", encoding="utf-8")
    share = tmp_path / "share"
    share.mkdir()
    log_path = share / "log.txt"
    log_path.write_text("current\n", encoding="utf-8")
    during = share / "log.txt.1"
    during.write_text("this run\n", encoding="utf-8")
    before = share / "log.txt.2"
    before.write_text("an earlier day\n", encoding="utf-8")
    start = datetime.strptime(STAMP, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC).timestamp()
    os.utime(before, (start - 86400, start - 86400))
    os.utime(log_path, (start - 86400, start - 86400))
    os.utime(during, (start + 60, start + 60))

    result = finish_session(layout, sources=session_sources(layout, log_path=log_path))
    assert result.ok and result.path is not None, result.error
    names = _members(result.path)
    assert any(n.endswith("/log.txt.1") for n in names), names
    assert any(n.endswith("/log.txt") for n in names), names
    assert not any(n.endswith("/log.txt.2") for n in names), names
    record = _member_text(result.path, SOURCES_RECORD_NAME)
    assert str(before) in record and "older than this session" in record, record
    assert "1 older than this session" in record, record
