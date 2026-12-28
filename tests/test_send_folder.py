"""The ONE folder of files to send (the owner, 2026-12-05, TASKS R270).

*"make it so everything, all logs and files are all in the same locatoin to get
here, i dont want to need to look around."* To send one day's test results the
owner compressed session folders by hand and uploaded the app log and the
drive-speed history separately: a test run's bundle sat inside its own session
folder, a ``--run-script`` run's and every rip's report bundle under the app's
hidden data folder, and the Disc census script named a third place.

These tests hold the one rule: every bundle, of every kind, is written to
``paths.SEND_DIR`` (``output-platterpus/bundles/`` in Downloads), named for what it is and
when; a Help menu item opens that folder; and the closing dialog opens it.
"""

from __future__ import annotations

import os
import re
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest
from conftest import TEST_HOME, stop_window_threads
from PySide6.QtWidgets import QApplication
from test_ui_main_window import _make_window

from platterpus import evidence_bundle, paths
from platterpus.evidence_bundle import build_bundle, bundle_filename, prune_bundles
from platterpus.send_folder import (
    OPEN_SEND_FOLDER_LABEL,
    OPEN_SEND_FOLDER_PATH,
    REPORT_BUNDLE_KIND,
    bundle_kind,
    send_folder_lines,
)
from platterpus.test_session import (
    finish_session,
    plan_session,
    prepare_session,
    session_sources,
)

STAMP = "20261205T161014Z"


# --- The folder itself ------------------------------------------------------


def test_the_folder_is_one_constant_outside_every_hidden_folder() -> None:
    """One constant, in the one folder of ours, and no part of it hidden.

    A file manager hides a name that starts with a dot; the report bundles'
    old home, ``~/.local/share/platterpus/bundles/``, was two hidden levels
    deep, which is why nobody found them without being told.
    """
    downloads = Path("/home/someone/Downloads")
    folder = paths.send_dir(downloads / paths.OUTPUT_DIR_NAME)
    assert folder == downloads / "output-platterpus/bundles"
    relative = folder.relative_to(downloads)
    assert not any(part.startswith(".") for part in relative.parts), relative
    # ASCII letters, digits and the one folder's hyphen: a path
    # the person may type or paste (CLAUDE.md, artifact filenames).
    assert all(re.fullmatch(r"[a-z0-9-]+", part) for part in relative.parts)


def test_no_test_writes_to_the_real_send_folder() -> None:
    """`conftest.py` puts Downloads in the per-process test home.

    The first run of R270's change wrote three test bundles into the real folder,
    because it is not an XDG folder and the suite only moved those. Everything we
    make is in one folder now (R442), so one leak would be the log too.
    """
    for folder in (paths.OUTPUT_DIR, paths.SEND_DIR, paths.LOG_DIR, paths.TESTS_DIR):
        assert folder.is_relative_to(TEST_HOME), folder
    assert not paths.OUTPUT_DIR.is_relative_to(Path.home())


# --- Names that say what each file is and when ------------------------------


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("Disc census", "Disccensus"),
        ("fullacceptance.txt", "Fullacceptance"),
        ("Repeat rips ×5", "Repeatrips"),
        ("Read-speed cap, damaged disc", "Readspeedcapdamageddisc"),
        ("", "Testrun"),
        ("×5", "Testrun"),
    ],
)
def test_a_test_bundle_is_named_for_its_test(name: str, kind: str) -> None:
    assert bundle_kind(name) == kind
    filename = bundle_filename(STAMP, bundle_kind(name))
    assert filename == f"platterpus{kind}20261205t161014z.tar.gz"
    stem = filename.removesuffix(".tar.gz")
    # The cross-machine alphabet: ASCII letters and digits only.
    assert stem.isascii() and stem.isalnum(), filename


def test_the_owners_example_name_is_what_a_disc_census_writes() -> None:
    """The name the owner's ask gave, character for character."""
    layout = plan_session(output=Path("/h"), stamp=STAMP, test_name="Disc census")
    assert layout.bundle.name == "platterpusDisccensus20261205t161014z.tar.gz"


def test_a_report_bundle_says_it_is_one() -> None:
    assert bundle_filename(STAMP, REPORT_BUNDLE_KIND) == (
        "platterpusReportbundle20261205t161014z.tar.gz"
    )


# --- Every route writes there -----------------------------------------------


def test_a_test_bundle_lands_in_the_send_folder_not_the_session(
    tmp_path: Path,
) -> None:
    """REGRESSION (R270): the test bundle was inside its session folder."""
    home = tmp_path / "home"
    layout = plan_session(output=home, stamp=STAMP, test_name="Disc census")
    prepare_session(layout)
    layout.transcript.write_text("step 1: pass\n", encoding="utf-8")
    log_path = tmp_path / "data" / "log.txt"
    log_path.parent.mkdir()
    log_path.write_text("the app log\n", encoding="utf-8")

    result = finish_session(layout, sources=session_sources(layout, log_path=log_path))

    assert result.ok, result.error
    assert result.path == paths.send_dir(home) / (
        "platterpusDisccensus20261205t161014z.tar.gz"
    )
    assert result.path is not None and result.path.is_file()
    assert not list(layout.root.glob("*.tar.gz")), "a bundle is still in the session"


def test_a_report_bundle_outside_a_session_lands_in_the_send_folder(
    tmp_path: Path,
) -> None:
    """``build_bundle``'s own default kind is the report bundle's."""
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    (log_dir / "log.txt").write_text("x\n", encoding="utf-8")
    send = paths.send_dir(tmp_path)
    result = build_bundle(
        dest_dir=send, stamp=STAMP, app_version="0", outcome="ok", log_dir=log_dir
    )
    assert result.path == send / "platterpusReportbundle20261205t161014z.tar.gz"


def test_a_script_runs_own_bundle_lands_in_the_send_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REGRESSION (R270): a ``--run-script`` run packed under the app's data
    folder (``~/.local/share/platterpus/bundles/``)."""
    from platterpus.uiscript import runner as runner_module

    seen: dict[str, object] = {}

    def record(**kwargs: object) -> evidence_bundle.BundleResult:
        seen.update(kwargs)
        return evidence_bundle.BundleResult()

    monkeypatch.setattr(evidence_bundle, "build_bundle", record)
    monkeypatch.setattr(paths, "SEND_DIR", tmp_path / "send")

    class _Report:
        started_at = STAMP
        test_name = ""
        steps: list[object] = []

    class _Runner(runner_module.ScriptRunner):
        def __init__(self) -> None:  # no window: only the bundle method runs
            self._report = _Report()  # type: ignore[assignment]
            self._scripted_rip_dirs = []
            self._window = None
            self._script_file_name = "quickcheck.txt"
            self._bundle_thread = None

        def readers_to_release(self) -> tuple[str, ...]:
            return ()

    stub = _Runner.__new__(_Runner)
    _Runner.__init__(stub)
    stub._write_run_bundle(tmp_path / "run")
    assert stub._bundle_thread is not None
    stub._bundle_thread.join(30)
    assert seen.get("dest_dir") == tmp_path / "send"
    assert seen.get("kind") == "Quickcheck"


# --- Pruning counts each kind on its own ------------------------------------


def test_a_day_of_report_bundles_never_prunes_a_test_bundle(tmp_path: Path) -> None:
    """With every bundle in one folder, counting them together would let the
    report bundles of a day's rips delete the test bundle the person came for."""
    test_bundle = tmp_path / bundle_filename("20261201T000000Z", "Disccensus")
    test_bundle.write_bytes(b"t")
    os.utime(test_bundle, (1_000, 1_000))
    for i in range(30):
        path = tmp_path / bundle_filename(f"20261202T{i:06d}Z", REPORT_BUNDLE_KIND)
        path.write_bytes(b"r")
        os.utime(path, (2_000 + i, 2_000 + i))
        prune_bundles(tmp_path, keep=20, protect=path)
    assert test_bundle.exists(), "a report bundle pruned the test bundle"
    reports = list(tmp_path.glob("platterpusReportbundle*.tar.gz"))
    assert len(reports) == 20, "the report bundles were not pruned at all"


def test_pruning_reads_every_kind_it_writes(tmp_path: Path) -> None:
    """A kind the name pattern cannot read is never pruned: unbounded growth."""
    for kind in ("Reportbundle", "Disccensus", "Fullacceptance", "bundle"):
        for i in range(3):
            (tmp_path / bundle_filename(f"2026120{i}T000000Z", kind)).write_bytes(b"")
    removed = prune_bundles(tmp_path, keep=1)
    assert len(removed) == 8, removed


# --- Saying it: the dialog and the menu -------------------------------------


@pytest.fixture()
def window(qapp: QApplication) -> Generator[Any]:
    made = _make_window(qapp)
    yield made
    stop_window_threads(made)
    made.deleteLater()


def test_every_route_names_the_file_and_its_folder_the_same_way() -> None:
    bundle = Path("/h/output-platterpus/bundles/platterpusDisccensus1.tar.gz")
    lines = send_folder_lines(bundle)
    assert str(bundle) in lines
    assert str(bundle.parent) in lines
    # Spelled out for the menu test to read; held equal to the constant here.
    assert OPEN_SEND_FOLDER_PATH in " ".join(lines.split())
    assert OPEN_SEND_FOLDER_PATH.endswith(f"→ {OPEN_SEND_FOLDER_LABEL}")


# --- Where the one file goes (TASKS R294, gap G21) ----------------------------


def _flat(text: str) -> str:
    """``text`` with every run of whitespace as one space: the Guide wraps lines."""
    return " ".join(text.split())


def test_the_finish_box_says_where_the_file_goes() -> None:
    """REGRESSION (R294): "send this one file" named no place to send it.

    The owner's decision of 2026-12-09: a new GitHub issue with the bundle
    attached, and a file-share link in the issue when it is too large.
    """
    from platterpus.help_content import NEW_ISSUE_URL, REPO_URL, WHERE_TO_SEND

    lines = send_folder_lines(Path("/h/output-platterpus/bundles/x.tar.gz"))
    assert WHERE_TO_SEND in lines
    assert NEW_ISSUE_URL == f"{REPO_URL}/issues/new"
    assert NEW_ISSUE_URL in WHERE_TO_SEND
    assert "attach the file" in WHERE_TO_SEND
    assert "too large" in WHERE_TO_SEND and "link in the issue" in WHERE_TO_SEND


def test_the_guide_names_the_same_route_where_it_says_to_send() -> None:
    """Both Guide sections that tell a person to send a bundle say where.

    Read per section, so one section saying it cannot cover for the other.
    """
    from platterpus.help_content import NEW_ISSUE_URL, USER_GUIDE

    sections = {
        heading: _flat(USER_GUIDE.split(heading, 1)[1].split("\n## ", 1)[0])
        for heading in (
            "## Reporting a problem",
            "## Running the full acceptance test",
        )
    }
    for heading, body in sections.items():
        assert NEW_ISSUE_URL in body, heading
        assert "too large to attach" in body, heading
        assert "file-sharing service" in body, heading


def test_run_tests_says_where_the_file_goes() -> None:
    """Run tests' opening line names the route; its finish box gives the address."""
    from platterpus.ui.dialogs.run_tests_dialog import INTRO

    assert "new GitHub issue" in INTRO


def test_the_rip_panes_report_bundle_line_says_where_it_goes(
    window: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The line a finished rip writes about its report bundle (R294), read off
    the pane after the real handler ran, not off its source."""
    from platterpus.help_content import WHERE_TO_SEND

    written: list[str] = []
    monkeypatch.setattr(window._rip_progress, "append_log_line", written.append)
    bundle = paths.SEND_DIR / "platterpusReportbundle1.tar.gz"
    window._on_evidence_bundle_done(evidence_bundle.BundleResult(path=bundle))
    assert len(written) == 1, written
    assert str(bundle) in written[0]
    assert WHERE_TO_SEND in written[0]


def test_the_rip_panes_bundle_line_counts_signed_logs_that_keep_a_home_folder(
    window: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """TASKS R405 (KDD-53, the audit of 2026-12-21): the line said only "no
    audio" while the bundle kept the person's home folder, and so their user
    name, in every signed log (byte for byte, by design: ``export_redaction``).
    A real bundle, built by the real builder, read off the pane after the real
    handler: one signed log keeps its home, the unsigned file beside it does not."""
    album = tmp_path / "album"
    album.mkdir()
    (album / "rip.log").write_text(
        "cyanrip 0.9.4-rc3+platterpus.39 (platterpus-fork-gb01dfff)\n"
        "Invoked as:     /usr/local/bin/cyanrip -N -D /home/alice/Music/x\n"
        "Log FUN512: abcDEF012._\n",
        encoding="utf-8",
    )
    (album / "rip.cue").write_text('FILE "/home/alice/Music/x/01.flac" WAVE\n')
    logs = tmp_path / "logs"
    logs.mkdir()
    result = build_bundle(
        dest_dir=tmp_path / "out",
        stamp="20261221T000000Z",
        app_version="0.7.139",
        outcome="success",
        album_dir=album,
        log_dir=logs,
        homes=[],
        hosts=[],
        names_list=tmp_path / "no-names-list",
    )
    assert result.path is not None, result.error
    written: list[str] = []
    monkeypatch.setattr(window._rip_progress, "append_log_line", written.append)
    window._on_evidence_bundle_done(result)
    assert len(written) == 1, written
    assert (
        "no audio; 1 signed log(s) in it still show your home folder" in (written[0])
    ), written[0]
    # A bundle whose signed logs name no home says nothing more than before.
    clean = evidence_bundle.BundleResult(path=result.path, entries=[])
    from platterpus.bundle_integrity import bundle_summary

    assert bundle_summary(clean) == "0 file(s) included, 0 excluded; no audio"


def test_the_help_menu_opens_the_send_folder(
    window: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Help → Report a problem → Open the folder of files to send: there, made,
    and opened."""
    from PySide6.QtWidgets import QMenu

    opened: list[Path] = []
    monkeypatch.setattr(paths, "SEND_DIR", tmp_path / "send")
    monkeypatch.setattr(
        "platterpus.ui.external_open.open_path_externally",
        lambda path, **_kw: opened.append(path),
    )
    # Help → Report a problem, the submenu it moved into (TASKS R348).
    problem_menu = next(
        m
        for m in window.menuBar().findChildren(QMenu)
        if m.title() == "Report a &problem"
    )
    actions = {a.text().replace("&", ""): a for a in problem_menu.actions()}
    assert OPEN_SEND_FOLDER_LABEL in actions, sorted(actions)
    actions[OPEN_SEND_FOLDER_LABEL].trigger()
    assert opened == [tmp_path / "send"]
    assert (tmp_path / "send").is_dir(), "the folder was not made before opening"


def test_the_closing_dialog_opens_the_send_folder(
    window: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """REGRESSION (R270): the run's dialog opens the folder of files to send,
    under that name, and says the file is there."""
    shown: list[dict[str, object]] = []
    monkeypatch.setattr(
        window,
        "_acceptance_message",
        lambda icon, title, text, **kw: shown.append({"text": text, **kw}),
    )
    bundle = paths.send_dir(tmp_path) / "platterpusDisccensus1.tar.gz"
    window._acceptance_root = tmp_path / "output-platterpus" / "tests" / "session"
    window._acceptance_run_verdict = "✓ The run PASSED"
    window._on_acceptance_bundle_done(evidence_bundle.BundleResult(path=bundle))
    assert len(shown) == 1
    assert shown[0]["open_path"] == bundle.parent
    assert shown[0]["open_label"] == OPEN_SEND_FOLDER_LABEL
    assert send_folder_lines(bundle) in str(shown[0]["text"])


# --- Everything in the bundle (R270 item 2) ---------------------------------


def _members(archive: Path) -> list[str]:
    import tarfile

    with tarfile.open(archive) as tar:
        return tar.getnames()


def test_a_test_bundle_carries_the_app_log_and_the_drive_speed_history(
    tmp_path: Path,
) -> None:
    """REGRESSION (R270): the owner uploaded ``drive-speed-history.jsonl`` by
    hand beside the test bundle; it is beside the app log, and every bundle now
    carries both, with a filed name for each (`scripts/evidence_names.py`)."""
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    from evidence_names import staged_name

    from platterpus.drive_speed_compare import HISTORY_FILE_NAME

    home = tmp_path / "home"
    layout = plan_session(output=home, stamp=STAMP, test_name="Disc census")
    prepare_session(layout)
    layout.transcript.write_text("step 1: pass\n", encoding="utf-8")
    data = tmp_path / "platterpus"  # the app's data folder is named so on disk
    data.mkdir()
    log_path = data / "log.txt"
    log_path.write_text("the app log\n", encoding="utf-8")
    (data / HISTORY_FILE_NAME).write_text('{"probe": "census"}\n', encoding="utf-8")

    result = finish_session(layout, sources=session_sources(layout, log_path=log_path))

    assert result.ok and result.path is not None, result.error
    members = _members(result.path)
    history = [m for m in members if m.endswith(HISTORY_FILE_NAME)]
    applog = [m for m in members if m.endswith("/log.txt")]
    assert history and applog, members
    assert staged_name(history[0]) == "drivespeedhistory.jsonl"
    assert staged_name(applog[0]) == "platterpusapplog.txt"


def test_a_script_runs_own_bundle_carries_what_a_session_bundle_does(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """REGRESSION (R270): a ``--run-script`` run's bundle had no settings, no
    component versions, no diagnostics, and refused the drive-speed history
    (``.jsonl`` was not on the allowlist)."""
    from platterpus.drive_speed_compare import HISTORY_FILE_NAME
    from platterpus.uiscript import runner as runner_module

    data = tmp_path / "data"
    data.mkdir()
    (data / "log.txt").write_text("the app log\n", encoding="utf-8")
    (data / HISTORY_FILE_NAME).write_text('{"probe": "x"}\n', encoding="utf-8")
    config = tmp_path / "config.toml"
    config.write_text('output_format = "flac"\n', encoding="utf-8")
    monkeypatch.setattr(paths, "LOG_PATH", data / "log.txt")
    monkeypatch.setattr(paths, "TESTS_DIR", tmp_path / "tests")
    monkeypatch.setattr(paths, "CONFIG_PATH", config)
    monkeypatch.setattr(paths, "SEND_DIR", tmp_path / "send")

    class _Report:
        started_at = STAMP
        test_name = "Disc census"
        steps: list[object] = []

    class _Runner(runner_module.ScriptRunner):
        def __init__(self) -> None:  # no window: only the bundle method runs
            self._report = _Report()  # type: ignore[assignment]
            self._scripted_rip_dirs = []
            self._window = None
            self._script_file_name = ""
            self._bundle_thread = None

        def readers_to_release(self) -> tuple[str, ...]:
            return ()

    stub = _Runner.__new__(_Runner)
    _Runner.__init__(stub)
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    stub._write_run_bundle(run_dir)
    assert stub._bundle_thread is not None
    stub._bundle_thread.join(60)
    archive = tmp_path / "send" / "platterpusDisccensus20261205t161014z.tar.gz"
    assert archive.is_file(), list((tmp_path / "send").iterdir())
    members = _members(archive)
    for wanted in (
        f"applog/{HISTORY_FILE_NAME}",
        "applog/log.txt",
        "config.toml",
        "DIAGNOSTICS.txt",
        "COMPONENTS.json",
    ):
        assert wanted in members, (wanted, members)


# --- Saying it the same way everywhere (R270 item 3) ------------------------

_RIG = Path(__file__).resolve().parents[1] / "src" / "platterpus" / "rig_scripts"


def _done_banners(text: str) -> list[str]:
    """Each ``log =====`` block whose lines say DONE or name the one file."""
    blocks: list[str] = []
    current: list[str] | None = None
    for line in text.splitlines():
        if line.startswith("log ====="):
            if current is not None:
                blocks.append("\n".join(current))
                current = None
            else:
                current = []
            continue
        if current is not None:
            current.append(line)
    return [
        b for b in blocks if "DONE" in b or "Send the ONE" in b or "send the ONE" in b
    ]


def test_every_rig_script_names_the_one_folder_in_the_same_words() -> None:
    """REGRESSION (R270): the Disc census script said its file was under
    ``~/.local/share/platterpus/bundles/`` while Run tests put it in the
    session folder. Every script's closing lines now name the one folder and
    the Help item, and none names the old place."""
    folder = f"{paths.OUTPUT_DIR_DISPLAY}/{paths.SEND_DIR_NAME}/"
    scripts = sorted(_RIG.glob("*.txt")) + sorted((_RIG / "blocks").glob("*.txt"))
    checked: list[str] = []
    for script in scripts:
        text = script.read_text(encoding="utf-8")
        assert "local/share/platterpus/bundles" not in "\n".join(
            ln for ln in text.splitlines() if ln.startswith("log ")
        ), f"{script.name} still sends people to the old folder"
        for banner in _done_banners(text):
            checked.append(script.name)
            flat = " ".join(ln.removeprefix("log ") for ln in banner.splitlines())
            assert folder in flat, (script.name, banner)
            assert OPEN_SEND_FOLDER_PATH in flat, (script.name, banner)
    # Floor: the scripts that end by naming their file were all reached.
    for name in (
        "disccensus.txt",
        "quickcheck.txt",
        "drivespeed.txt",
        "drivemode.txt",
        "drivecap.txt",
        "drivecapdamaged.txt",
        "securereread.txt",
        "track3abba.txt",
        "unknowndiscacceptance.txt",
        "rigcancelandoverread.txt",
        "fullacceptance.txt",
        "defaults.txt",
        "quickdefaults.txt",
    ):
        assert name in checked, f"{name}'s closing lines were not found"


def test_the_nothing_to_send_dialog_points_nowhere_else(
    window: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """REGRESSION (R270): a precondition abort's dialog named the session
    folder its transcript was kept in, a second place to look. It now says that
    nothing was added to the folder of files to send."""
    shown: list[str] = []
    monkeypatch.setattr(
        window,
        "_acceptance_message",
        lambda icon, title, text, **kw: shown.append(text),
    )

    class _Report:
        ended_reason = "aborted at line 3"
        steps: list[object] = []

    attempt = tmp_path / "output-platterpus/tests/platterpustestsession1/evidence"
    window._announce_run_with_nothing_to_send(_Report(), attempt)
    assert len(shown) == 1
    assert str(paths.SEND_DIR) in shown[0], shown[0]
    assert str(attempt) not in shown[0], shown[0]
    assert "nothing to send" in shown[0].casefold()


def test_the_user_guide_names_the_folder_and_the_menu_item() -> None:
    from platterpus.help_content import user_guide

    guide = user_guide()
    assert f"{paths.OUTPUT_DIR_DISPLAY}/{paths.SEND_DIR_NAME}/" in guide
    assert OPEN_SEND_FOLDER_PATH in " ".join(guide.split())
    assert "drive-speed history" in guide


# --- No audio, ever, in the folder or a bundle (R270 item 5, Critical rule 8) --

#: The first bytes of a FLAC and of a RIFF/WAVE file. Made up here, a few bytes
#: of header and zeros: no recording, nothing anyone owns (Critical rule #8).
_FAKE_FLAC: bytes = b"fLaC" + bytes(60)
_FAKE_WAV: bytes = b"RIFF" + bytes(4) + b"WAVE" + bytes(52)


def test_a_test_bundle_and_the_send_folder_refuse_audio(tmp_path: Path) -> None:
    """Audio by its name, audio hiding behind a text name, and artwork: none of
    it reaches the archive, and the folder of files to send holds only the
    archive. Through the route a real test run takes (``finish_session`` with
    the run's album folders), into the one folder."""
    import tarfile

    home = tmp_path / "home"
    layout = plan_session(output=home, stamp=STAMP, test_name="Disc census")
    prepare_session(layout)
    layout.transcript.write_text("step 1: pass\n", encoding="utf-8")
    album = layout.rips / "an album"
    album.mkdir()
    (album / "01 - a track.flac").write_bytes(_FAKE_FLAC)
    (album / "02 - a track.wav").write_bytes(_FAKE_WAV)
    # A name only the allowlist can refuse: zeros carry no signature to find.
    (album / "03 - a track.wv").write_bytes(bytes(64))
    (album / "cover.png").write_bytes(b"\x89PNG\r\n\x1a\n" + bytes(16))
    (album / "disguised.log").write_bytes(_FAKE_FLAC)  # audio under a text name
    (album / "an album.log").write_text("cyanrip's log\n", encoding="utf-8")
    # Audio dropped into the evidence folder too, which admits screenshots.
    (layout.artifacts / "stray.txt").write_bytes(_FAKE_WAV)
    log_path = tmp_path / "data" / "log.txt"
    log_path.parent.mkdir()
    log_path.write_text("the app log\n", encoding="utf-8")

    result = finish_session(
        layout,
        sources=session_sources(layout, log_path=log_path),
        album_dirs=[album],
    )

    assert result.ok and result.path is not None, result.error
    heads: dict[str, bytes] = {}
    with tarfile.open(result.path) as tar:
        names = tar.getnames()
        for member in tar.getmembers():
            handle = tar.extractfile(member) if member.isfile() else None
            if handle is not None:
                heads[member.name] = handle.read(12)
    # Floor: the album's text DID go in, so "no audio" is about a bundle that
    # took something from that folder.
    assert any(n.endswith("an album.log") for n in names), names
    audio_names = [
        n for n in names if n.rsplit(".", 1)[-1] in ("flac", "wav", "wv", "png")
    ]
    assert not audio_names, audio_names
    for name, head in heads.items():
        assert not head.startswith((b"fLaC", b"RIFF")), f"{name} is audio"
    refused = {e.name for e in result.skipped}
    assert any(n.endswith("disguised.log") for n in refused), refused
    assert any(n.endswith("stray.txt") for n in refused), refused
    # The folder of files to send holds the one archive and nothing else.
    sent = [
        p.name for p in paths.send_dir(home).iterdir() if not p.name.startswith(".")
    ]
    assert sent == [result.path.name], sent
