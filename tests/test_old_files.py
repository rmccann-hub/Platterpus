"""Clean up old files: what it lists, what it never touches, what it says (R446).

The owner, 2026-12-26: *"platterpus should also have a "cleanup" option to remove all
old and unused files"*, for *"generated files and logs, not the app, dependencies, or
music files"*.
"""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest

from platterpus import log_copies, old_files, paths, session_marker, test_session
from platterpus.adapters import cyanrip_backend
from platterpus.old_files import ClearResult, FoundFiles, Group, OldFile, Places

NOW = 1_800_000_000.0
DAY = old_files.DAY_S
STAMP = "20261126t010203z"


def _file(path: Path, days: float = 40, size: int = 1000) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    _age(path, days)
    return path


def _age(path: Path, days: float) -> None:
    """Make ``path`` and every folder above it, inside the test, that old."""
    os.utime(path, (NOW - days * DAY, NOW - days * DAY))


def _age_folders(root: Path, days: float = 40) -> None:
    for folder, names, _files in os.walk(root, topdown=False):
        for name in names:
            _age(Path(folder) / name, days)
    _age(root, days)


@pytest.fixture()
def places(tmp_path: Path) -> Places:
    home = tmp_path / "home"
    downloads = home / "Downloads"
    return Places(
        output=downloads / paths.OUTPUT_DIR_NAME,
        home=home,
        downloads=downloads,
        data_home=home / ".local/share",
        state=home / ".local/state/platterpus",
        temporary=tmp_path / "tmp",
        music=home / "Music/rips",
    )


def _everything(p: Places) -> dict[str, Path]:
    """One of everything the clean-up knows, and one of everything it must not."""
    # A drive's newest setup record is what makes the one before it an old one.
    _file(p.state / "drivesetuppioneer20261101t000000z.json")
    made = {
        "packed run": p.tests / f"platterpustestsession{STAMP}",
        "unsent run": p.tests / "rigsession20261101t000000z",
        "script run": p.logs / "uiscript/20261127T000000Z",
        # The fork's two-state test names both by one stamp, as ours do.
        "fork run": p.tests / "speed-states-20261103t000000z",
        "fork bundle": p.to_send / "speed-states-20261103t000000z.tar.gz",
        "saved script": p.tests / "drivetest.sh",
        "bundle": p.to_send / f"platterpusFull{STAMP}.tar.gz",
        "rotated log": p.state / "log.txt.3",
        "older problems": p.state / "problems.txt.1",
        "filed record": p.state
        / "riprecords/cyanrip-diagnostics-20261101T000000Z.json",
        "older setup": p.state / "drivesetuppioneer20261001t000000z.json",
        # What only 0.7.143 kept in Downloads.
        "143 record": p.logs / "riprecords/cyanrip-diagnostics-20261102T000000Z.json",
        "log copy": p.logs / "log.txt",
        "rotated copy": p.logs / "log.txt.1",
        "history copy": p.logs / "drive-speed-history.jsonl",
        "cache check": p.logs / "cacheprobeab12",
        "loose record": p.music / "cyanrip-diagnostics-20261101T000000Z-chase-t03.json",  # type: ignore[operator]  # set above
        "old bundle": p.home / "platterpus-rig/bundles/platterpusReportbundle1.tar.gz",
        "old run": p.home / "platterpus-rig/platterpustestsession20260901t000000z",
        "older run": p.home / "platterpustestsession20260801t000000z",
        "old script run": p.data_home / "platterpus/uiscript",
        "gather": p.downloads / "output-gather",
        "send": p.home / "platterpus-send",
        # Its rig check's older folder, which it asked us to add (round 47 lap 5 S15).
        "rig check": p.home / "cyanrip-rig-checks",
        "theirs": p.output / "something",
        "securing pass": p.temporary / "platterpus-refix-ab12",
        "stop file": p.temporary / "platterpus-stop-track-20261101T000000Z-ab.txt",
    }
    folders = {
        "packed run", "unsent run", "script run", "fork run", "cache check", "old run",
        "older run", "old script run", "gather", "send", "rig check", "theirs",
        "securing pass",
    }  # fmt: skip
    for name, path in made.items():
        _file(path / "a/file.txt" if name in folders else path)
    return made


def _never(p: Places) -> list[Path]:
    assert p.music is not None
    return [
        _file(p.state / "log.txt"),
        _file(p.state / "problems.txt"),
        _file(p.state / "drive-speed-history.jsonl"),
        _file(p.state / "setup-runs.jsonl"),
        _file(p.state / "run-section-times.jsonl"),
        _file(p.state / "drivesetuppioneer20261101t000000z.json"),
        _file(p.state / "drivesetupasus20260101t000000z.json"),
        _file(p.logs / "my notes.txt"),
        _file(p.home / ".config/platterpus/config.toml"),
        _file(p.home / ".cache/platterpus/cyanrip-fork/meson.build"),
        _file(p.home / "Applications/platterpus-x86_64.AppImage"),
        _file(p.home / ".local/bin/cyanrip"),
        _file(p.music / "Artist/Album/01.txt"),
        _file(p.music / "Artist/Album/cyanrip-diagnostics-20261101T000000Z.json"),
        _file(p.music / "cyanrip-diagnostics-notes.txt"),
        _file(p.downloads / "output-report"),
        _file(p.to_send / ".last-gather"),
        _file(p.tests / ".last-gather"),
        _file(p.downloads / "holiday.txt"),
        _file(p.home / "platterpus.txt"),
        _file(p.temporary / "platterpus-tests-ab12/x"),
        _file(p.temporary / "other-program"),
    ]


def _scan(p: Places) -> tuple[OldFile, ...]:
    for folder in (p.home, p.temporary):
        if folder.exists():
            _age_folders(folder)
    return old_files.scan(p, now=NOW).files


def test_it_lists_everything_we_make_and_nothing_else(places: Places) -> None:
    made = _everything(places)
    never = _never(places)
    listed = {f.path for f in _scan(places)}
    assert listed == set(made.values())
    assert not listed & set(never)


def test_each_file_is_under_its_own_heading(places: Places) -> None:
    made = _everything(places)
    groups = {f.path: f for f in _scan(places)}
    expected = {
        "packed run": Group.TEST_RUNS,
        "unsent run": Group.UNSENT_RUNS,
        "script run": Group.UNSENT_RUNS,
        "fork run": Group.TEST_RUNS,
        "fork bundle": Group.TO_SEND,
        "saved script": Group.CYANRIP_TESTS,
        "bundle": Group.TO_SEND,
        "rotated log": Group.LOGS,
        "older setup": Group.LOGS,
        "143 record": Group.LOGS,
        "log copy": Group.COPIES,
        "history copy": Group.COPIES,
        "loose record": Group.LOGS,
        "old bundle": Group.OLDER_VERSIONS,
        "old run": Group.UNSENT_RUNS,
        "gather": Group.CYANRIP_TESTS,
        "rig check": Group.CYANRIP_TESTS,
        "securing pass": Group.TEMPORARY,
    }
    for name, group in expected.items():
        assert groups[made[name]].group is group, name
    # Unticked exactly where only the person can know.
    unticked = {name for name, path in made.items() if not groups[path].suggested}
    assert unticked == {
        "unsent run", "script run", "old run", "older run", "gather", "rig check",
        "theirs", "saved script",
    }  # fmt: skip
    assert all(groups[made[name]].note for name in unticked)


def test_the_record_name_it_knows_is_the_one_we_give_cyanrip() -> None:
    name = cyanrip_backend.diagnostics_record_name()
    assert old_files._RIP_RECORD.fullmatch(name), name


def test_a_folder_that_holds_the_music_is_never_listed(places: Places) -> None:
    """Whatever folder the settings name, music in it cannot be offered."""
    made = _everything(places)
    inside = replace(places, music=made["packed run"] / "rips")
    _file(made["packed run"] / "rips/Album/01.txt")
    listed = {f.path for f in _scan(inside)}
    assert made["packed run"] not in listed
    assert made["bundle"] in listed, "only the folder with the music is held back"
    # ...nor anything inside it, when the music folder is one of ours.
    ours = replace(places, music=places.tests)
    assert not any(f.path.is_relative_to(places.tests) for f in _scan(ours))
    left_out = {o.path: o.why for o in old_files.scan(inside, now=NOW).left_out}
    assert left_out == {made["packed run"]: "your music is in it"}


def test_anything_changed_in_the_last_hour_is_in_use(places: Places) -> None:
    run = places.tests / f"platterpustestsession{STAMP}"
    _file(run / "old.txt")
    fresh = _file(run / "deep/er/fresh.txt")
    _age_folders(places.home)
    _age(fresh, 0.5 / 24)
    found = old_files.scan(places, now=NOW)
    assert found.files == ()
    # Said, and not only missing from the list (TASKS R509).
    ((path, why),) = [(o.path, o.why) for o in found.left_out]
    assert path == run and "it changed 30 minutes ago" in why
    _age(fresh, 2 / 24)
    assert [f.path for f in old_files.scan(places, now=NOW).files] == [run]


def test_a_folder_is_as_old_as_the_newest_thing_in_it(places: Places) -> None:
    run = places.tests / f"platterpustestsession{STAMP}"
    _file(run / "a", days=90, size=3000)
    newer = _file(run / "b", days=90, size=2000)
    _age_folders(places.home, 90)
    _age(newer, 10)
    (found,) = old_files.scan(places, now=NOW).files
    assert found.size == 5000
    assert old_files.older_than([found], 7, NOW) == [found]
    assert old_files.older_than([found], 30, NOW) == []


def test_a_link_is_measured_and_cleared_as_a_link(places: Places) -> None:
    """What it leads to is somebody's own: not counted, not followed, not removed."""
    target = _file(places.home / "Documents/big.txt", size=50_000)
    places.tests.mkdir(parents=True)
    link = places.tests / "shortcut"
    link.symlink_to(target.parent)
    os.utime(link, (NOW - 40 * DAY, NOW - 40 * DAY), follow_symlinks=False)
    _age_folders(places.output)
    (found,) = old_files.scan(places, now=NOW).files
    assert found.path == link and found.size < 5000
    done = old_files.clear([found], places, _delete, now=lambda: NOW)
    assert done.gone and target.exists()


def test_another_accounts_temporary_file_is_not_ours(
    places: Places, monkeypatch: pytest.MonkeyPatch
) -> None:
    _file(places.temporary / "platterpus-refix-ab12/x")
    monkeypatch.setattr(os, "getuid", lambda: 4_000_000)
    assert _scan(places) == ()


def test_stopping_the_look_gives_nothing(places: Places) -> None:
    _everything(places)
    assert old_files.scan(places, now=NOW, stopped=lambda: True) == FoundFiles()


# --- What kept a finished test out of the list, for good (TASKS R509) -------


def test_a_finished_test_is_offered_while_the_app_goes_on_logging(
    places: Places, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The owner cleared everything on 2026-12-28 and 97 MB stayed, unmentioned.

    A test's folder held the app's own log under a second name (a hard link), so each
    line the app wrote made the folder look busy. This is the real session, packed by
    the real code, with the log written to afterwards.
    """
    log_path = _file(places.state / "log.txt")
    monkeypatch.setattr(paths, "LOG_PATH", log_path)
    layout = test_session.plan_session(
        output=places.output, stamp=STAMP, test_name="Disc census"
    )
    test_session.prepare_session(layout)
    (layout.run_dir / "transcript.txt").write_text("done", encoding="utf-8")
    made = test_session.finish_session(
        layout, sources=test_session.session_sources(layout, log_path=log_path)
    )
    assert made.ok, made.error
    inside = [
        Path(folder) / name
        for folder, names, files in os.walk(layout.root)
        for name in (*names, *files)
    ]
    staged = [p for p in inside if p.name == "log.txt" and p.is_file()]
    assert staged and not any(p.samefile(log_path) for p in staged)
    for path in (*inside, layout.root, layout.bundle):
        _age(path, 1)
    with open(log_path, "a", encoding="utf-8") as log:
        log.write("the app goes on")
    _age(log_path, 0)
    listed = {f.path: f for f in old_files.scan(places, now=NOW).files}
    assert layout.root in listed, "the next line of the log hid it again"


def test_a_test_folder_of_0_7_143_is_offered_too(places: Places) -> None:
    """It still holds the log in use under its second name."""
    in_use = _file(places.state / "log.txt", days=0)
    run = places.tests / f"platterpustestsession{STAMP}"
    _file(run / "evidence/transcript.txt")
    _file(run / "evidence/artifacts/x.txt")
    os.link(in_use, run / "evidence/artifacts/log.txt")
    (found,) = [f for f in old_files.scan(places, now=NOW).files if f.path == run]
    assert found.changed == NOW - 40 * DAY


def test_looking_at_a_folder_does_not_make_it_busy(places: Places) -> None:
    """Dolphin writes its view of a folder into it, and a removal moves its time."""
    run = places.tests / f"platterpustestsession{STAMP}"
    _file(run / "a/file.txt")
    _file(run / ".directory", days=0)
    _age(run, 0)
    _age(run / "a", 0)
    assert [f.path for f in old_files.scan(places, now=NOW).files] == [run]


def test_an_empty_folder_is_as_old_as_itself(places: Places) -> None:
    run = places.tests / f"platterpustestsession{STAMP}"
    run.mkdir(parents=True)
    _age(run, 0)
    assert old_files.scan(places, now=NOW).files == ()


# --- What a run says of itself (TASKS R510) ---------------------------------


def _run_that_says(places: Places, days: float = 40, **note: object) -> Path:
    run = places.tests / f"platterpustestsession{STAMP}"
    _file(run / "transcript.txt", days)
    values = {"stamp": STAMP, "kind": "Full", **note}
    (run / session_marker.NAME).write_text(json.dumps(values), encoding="utf-8")
    _age(run / session_marker.NAME, days)
    return run


def test_a_packed_run_is_known_when_its_file_has_been_sent_and_cleared(
    places: Places,
) -> None:
    run = _run_that_says(places, packed=f"platterpusFull{STAMP}.tar.gz")
    (found,) = old_files.scan(places, now=NOW).files
    assert found.path == run and found.group is Group.TEST_RUNS and found.suggested


def test_a_packed_run_is_over_however_new_it_is(places: Places) -> None:
    run = _run_that_says(places, days=0, packed=f"platterpusFull{STAMP}.tar.gz")
    assert [f.path for f in old_files.scan(places, now=NOW).files] == [run]


@pytest.mark.parametrize(
    ("note", "words"), [({}, "the only copy"), ({"over": True}, "before it read")]
)
def test_a_run_with_no_file_starts_unticked_and_says_why(
    places: Places, note: dict[str, object], words: str
) -> None:
    _run_that_says(places, **note)
    (found,) = old_files.scan(places, now=NOW).files
    assert found.group is Group.UNSENT_RUNS and not found.suggested
    assert words in found.note


def test_a_run_that_is_going_is_left_alone_and_said(places: Places) -> None:
    """Also one of another Platterpus: `session_marker` tests that with a second one."""
    run = _run_that_says(places)
    session_marker.begin(run, session_marker.Note(STAMP, "Full"))
    try:
        found = old_files.scan(places, now=NOW)
        assert found.files == ()
        assert [o.why for o in found.left_out] == [
            "the test it belongs to is still running"
        ]
        listed = OldFile(run, Group.TEST_RUNS, 1, 0.0)
        done = old_files.clear([listed], places, _delete, now=lambda: NOW)
        assert run.exists() and "still running" in done.left[0][1]
    finally:
        session_marker.ended(run, None)


@pytest.mark.parametrize(
    ("folder", "bundle"),
    [
        ("tests/scriptrun20261228t031320z", "platterpusQuick20261228t031320z"),
        # 0.7.143 and before: a script's run, with the time zone in both names.
        ("logs/uiscript/20261228T031320+0000", "platterpusQuick20261228t0313200000"),
        ("tests/speed-states-20261228t031320z", "speed-states-20261228t031320z"),
    ],
)
def test_a_run_is_matched_to_its_file_by_the_time_in_both_names(
    places: Places, folder: str, bundle: str
) -> None:
    run = _file(places.output / folder / "x.txt").parent
    _file(places.to_send / f"{bundle}.tar.gz")
    groups = {f.path: f.group for f in _scan(places)}
    assert groups[run] is Group.TEST_RUNS


# --- The app's own logs, and their copies (TASKS R508, R509) ----------------


def test_everything_cleared_leaves_an_app_that_still_knows_what_it_needs(
    places: Places,
) -> None:
    """The owner: *"give an option to cleanup all ... intelligently so we dont lose
    anything we need"*. Afterwards the app starts, as the real one does."""
    _everything(places)
    never = _never(places)
    _clear(_scan(places), places)
    log_copies.take_back(places.state, places.logs)
    kept = {p.name for p in never if p.parent == places.state}
    assert {p.name for p in places.state.iterdir() if p.is_file()} == kept
    log_copies.refresh(places.state, places.logs)
    assert (places.logs / "log.txt").exists()


def test_copies_cleared_do_not_come_back_as_the_app_closes(
    places: Places, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The app's last act makes the copies; the person has just thrown them away."""
    monkeypatch.setattr(paths, "LOG_DIR", places.state)
    monkeypatch.setattr(paths, "LOG_COPIES_DIR", places.logs)
    _file(places.state / "log.txt", days=0)
    copy = _file(places.logs / "log.txt", days=0)
    old_files.clear(_scan(places), places, _delete, now=lambda: NOW)
    assert not copy.exists()
    assert log_copies.refresh_within(5)
    assert not copy.exists(), "back again, seconds after it was cleared"
    log_copies.refresh()  # the next file to send, or the next start
    assert copy.exists()


def test_an_older_log_does_not_come_back_from_its_copy(places: Places) -> None:
    """The app takes what it has lost back from the copies: a cleared log is not lost."""
    _file(places.state / "problems.txt")
    older = _file(places.state / "log.txt.1")
    _file(places.logs / "log.txt.1")
    files = [f for f in _scan(places) if f.path == older]
    old_files.clear(files, places, _delete, now=lambda: NOW)
    log_copies.take_back(places.state, places.logs)
    assert not older.exists()


def test_a_copy_is_offered_however_new_it_is(places: Places) -> None:
    """It is made anew at every start, so by its age it would never be offered."""
    copy = _file(places.logs / "log.txt", days=0)
    assert [f.path for f in old_files.scan(places, now=NOW).files] == [copy]


def test_the_folder_goes_when_nothing_is_left_in_it(places: Places) -> None:
    _file(places.logs / "log.txt")
    _file(places.to_send / f"platterpusFull{STAMP}.tar.gz")
    _file(places.tests / f"platterpustestsession{STAMP}/a")

    def trash(path: Path) -> bool:
        shutil.rmtree(path) if path.is_dir() else path.unlink()
        return True

    assert not _clear(_scan(places), places, trash).left
    assert not places.output.exists() and places.downloads.exists()


# --- Clearing ---------------------------------------------------------------


def _delete(path: Path) -> bool:
    """A stand-in Trash: the path leaves, as the real one makes it."""
    trash = path.parents[0] / ".trashed"
    trash.mkdir(exist_ok=True)
    path.rename(trash / path.name)
    return True


def _clear(
    files: tuple[OldFile, ...], p: Places, trash: Callable[[Path], bool] = _delete
) -> ClearResult:
    return old_files.clear(files, p, trash, now=lambda: NOW)


def test_clearing_takes_what_was_picked_and_nothing_else(places: Places) -> None:
    made = _everything(places)
    never = _never(places)
    files = _scan(places)
    done = _clear(files, places)
    assert {f.path for f in done.gone} == set(made.values())
    assert done.left == () and not done.stopped
    assert not any(os.path.lexists(p) for p in made.values())
    assert all(p.exists() for p in never)


def test_temporary_files_are_deleted_and_the_rest_go_to_the_trash(
    places: Places,
) -> None:
    made = _everything(places)
    trashed: list[Path] = []

    def trash(path: Path) -> bool:
        trashed.append(path)
        return _delete(path)

    _clear(_scan(places), places, trash)
    temporary = {made["securing pass"], made["stop file"]}
    assert set(trashed) == set(made.values()) - temporary
    assert not any(p.exists() for p in temporary)


def test_what_the_trash_refuses_stays_and_is_said(places: Places) -> None:
    """Deleting instead would turn a thing that can be undone into one that cannot."""
    bundle = _file(places.to_send / f"platterpusFull{STAMP}.tar.gz")
    files = _scan(places)
    done = _clear(files, places, lambda _path: False)
    assert bundle.exists() and done.gone == ()
    assert "could not be put in the Trash" in done.left[0][1]


def test_a_trash_that_only_says_it_worked_is_not_believed(places: Places) -> None:
    _file(places.to_send / f"platterpusFull{STAMP}.tar.gz")
    done = _clear(_scan(places), places, lambda _path: True)
    assert done.gone == () and "still there" in done.left[0][1]


def test_each_file_is_checked_again_just_before_it_goes(places: Places) -> None:
    """The list can be on screen for an hour while a test run starts."""
    bundle = _file(places.to_send / f"platterpusFull{STAMP}.tar.gz")
    files = _scan(places)
    _age(bundle, 0)
    done = _clear(files, places)
    assert bundle.exists() and "may be in use" in done.left[0][1]
    # The music may have moved since, too.
    _age(bundle, 40)
    moved = replace(places, music=places.to_send)
    done = _clear(files, moved)
    assert bundle.exists() and "music" in done.left[0][1]


def test_one_already_gone_counts_as_gone(places: Places) -> None:
    bundle = _file(places.to_send / f"platterpusFull{STAMP}.tar.gz")
    files = _scan(places)
    bundle.unlink()
    assert len(_clear(files, places).gone) == 1


def test_an_error_on_one_does_not_stop_the_rest(places: Places) -> None:
    first = _file(places.to_send / "a.tar.gz", size=9000)
    second = _file(places.to_send / "b.tar.gz")

    def trash(path: Path) -> bool:
        if path == first:
            raise PermissionError(13, "Permission denied")
        return _delete(path)

    done = _clear(_scan(places), places, trash)
    assert [f.path for f in done.gone] == [second]
    assert done.left[0][1] == "Permission denied"


def test_older_versions_folders_go_once_they_are_empty(places: Places) -> None:
    _file(places.home / "platterpus-rig/bundles/one.tar.gz")
    kept = _file(places.data_home / "platterpus/bundles/two.tar.gz")
    files = [f for f in _scan(places) if f.path != kept]

    def trash(path: Path) -> bool:
        path.unlink()
        return True

    old_files.clear(files, places, trash, now=lambda: NOW)
    assert not (places.home / "platterpus-rig").exists()
    assert kept.exists()


def test_stopping_the_clearing_says_so(places: Places) -> None:
    _everything(places)
    files = _scan(places)
    asked: list[int] = []

    def stopped() -> bool:
        asked.append(1)
        return len(asked) > 6

    done = old_files.clear(files, places, _delete, stopped=stopped, now=lambda: NOW)
    assert done.stopped and len(done.gone) < len(files)
    assert old_files.summary(done).startswith("⚠ Stopped.")


# --- The words --------------------------------------------------------------


def _one(group: Group = Group.TO_SEND, size: int = 2_000_000) -> OldFile:
    return OldFile(Path("/x"), group, size, 0.0)


def test_the_last_line_says_what_happened() -> None:
    assert old_files.summary(ClearResult()) == "ⓘ Nothing was cleared."
    assert old_files.summary(ClearResult((_one(), _one()))) == (
        "✓ Cleared 2 items, 4 MB. They are in the Trash: empty it to free the space."
    )
    temporary = old_files.summary(ClearResult((_one(Group.TEMPORARY),)))
    assert temporary == "✓ Cleared 1 item, 2 MB."
    some = old_files.summary(ClearResult((_one(),), ((_one(), "why"),)))
    assert some.startswith("⚠ Cleared 1 item") and "1 item is still there" in some


@pytest.mark.parametrize(
    ("count", "text"),
    [(0, "0 KB"), (1, "1 KB"), (12_400, "12 KB"), (3_400_000_000, "3.4 GB")],
)
def test_sizes_read_as_people_write_them(count: int, text: str) -> None:
    assert old_files.size_text(count) == text


def test_the_real_places_are_the_ones_the_app_writes_to() -> None:
    real = Places.current(None)
    assert real.logs == paths.LOG_COPIES_DIR
    assert real.state == paths.LOG_DIR
    assert real.to_send == paths.SEND_DIR
    assert real.tests == paths.TESTS_DIR
    assert paths.OLD_LOG_DIR in real.old_folders()
