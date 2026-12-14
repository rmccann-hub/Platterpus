"""The acceptance run's installation checks (`install_health`, `expect-installed`).

The owner, 2026-11-25: the Full run *"should include everything, not just how the
rip runs"*. That day's reinstall left the menu entry and the Desktop icon
pointing at a file that had moved, and logged a traceback on close; these tests
hold the checks that now catch both, and the verb that reports them.
"""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from platterpus import install_health
from platterpus.deps.checks import ProbeResult
from platterpus.deps.manager import DependencyReport
from platterpus.deps.registry import SPECS
from platterpus.deps.resolvers import MissingItem
from platterpus.drive_profiles import (
    Confidence,
    DriveProfile,
    OffsetRecord,
    OffsetSource,
)
from platterpus.install_health import Finding
from platterpus.uiscript import health_verbs
from platterpus.uiscript.report import Outcome

_ID = "io.example.App"
_UNINSTALL = "app-uninstall"


def _app(folder: Path, executable: bool = True) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    app = folder / "platterpus-x86_64.AppImage"
    app.write_bytes(b"ELF")
    app.chmod(0o700 if executable else 0o600)
    return app


def _entry(folder: Path, name: str, target: Path, extra: str = "") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.desktop"
    path.write_text(
        f'[Desktop Entry]\nType=Application\nExec="{target}"{extra} %U\n',
        encoding="utf-8",
    )
    return path


def _shortcuts(
    tmp_path: Path, installed: Path | None, *, desktop: bool = True
) -> list[Finding]:
    folder = tmp_path / "Desktop"
    if desktop:
        folder.mkdir(parents=True, exist_ok=True)
    return install_health.check_shortcuts(
        installed,
        desktop_dir=tmp_path / "applications",
        desktop_folder=folder,
        desktop_id=_ID,
        uninstall_name=_UNINSTALL,
    )


def test_exec_target_reads_the_quoted_first_word() -> None:
    text = '[Desktop Entry]\nExec="/home/u/My \\"Apps\\"/x.AppImage" --uninstall\n'
    assert install_health.exec_target(text) == Path('/home/u/My "Apps"/x.AppImage')
    assert install_health.exec_target("[Desktop Entry]\nName=x\n") is None
    assert install_health.exec_target('Exec="unterminated\n') is None


def test_shortcuts_that_launch_the_installed_app_pass(tmp_path: Path) -> None:
    app = _app(tmp_path / "Applications")
    _entry(tmp_path / "applications", _ID, app)
    _entry(tmp_path / "applications", _UNINSTALL, app, " --uninstall")
    _entry(tmp_path / "Desktop", _ID, app)

    found = _shortcuts(tmp_path, app)

    assert [f.ok for f in found] == [True, True, True]


def test_a_shortcut_to_a_file_that_has_moved_fails(tmp_path: Path) -> None:
    """REGRESSION (the owner's log, 2026-11-25): both shortcuts were rewritten to
    the Downloads copy after the app had moved to ~/Applications."""
    app = _app(tmp_path / "Applications")
    gone = tmp_path / "Downloads" / "platterpus-x86_64.AppImage"
    _entry(tmp_path / "applications", _ID, gone)
    _entry(tmp_path / "applications", _UNINSTALL, app, " --uninstall")
    _entry(tmp_path / "Desktop", _ID, gone)

    found = _shortcuts(tmp_path, app)

    failed = [f.text for f in found if f.ok is False]
    assert len(failed) == 2
    assert all("not there" in text for text in failed)


def test_a_missing_entry_another_app_or_a_non_executable_file_fails(
    tmp_path: Path,
) -> None:
    app = _app(tmp_path / "Applications", executable=False)
    other = _app(tmp_path / "Elsewhere")
    _entry(tmp_path / "applications", _ID, app)
    _entry(tmp_path / "applications", _UNINSTALL, other, " --uninstall")
    # No Desktop icon written at all.

    found = _shortcuts(tmp_path, app)

    texts = [f.text for f in found if f.ok is False]
    assert any("not executable" in t for t in texts)
    assert any("not the installed app" in t for t in texts)
    assert any("missing" in t for t in texts)


def test_no_appimage_or_no_desktop_folder_is_reported_not_failed(
    tmp_path: Path,
) -> None:
    assert [f.ok for f in _shortcuts(tmp_path / "a", None)] == [None]
    home = tmp_path / "b"
    app = _app(home / "Applications")
    _entry(home / "applications", _ID, app)
    _entry(home / "applications", _UNINSTALL, app)
    found = _shortcuts(home, app, desktop=False)
    assert [f.ok for f in found] == [True, True, None]


def test_tools_required_fail_and_optional_are_reported(tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name in ("cyanrip", "flac"):
        (bin_dir / name).write_text("#!/bin/sh\n")
        os.chmod(bin_dir / name, 0o700)

    found = install_health.check_tools(bin_dir)

    by_text = {f.text.split()[0]: f.ok for f in found}
    assert by_text == {
        "cyanrip": True,
        "flac": True,
        "metaflac": False,
        "cd-paranoia": None,
    }


def _facts(
    *,
    offset: bool = True,
    cache: str = "measured",
    then: str = "1.51",
    now: str = "1.51",
    saved_at: str = "2026-11-20T15:04:05+00:00",
) -> install_health.DriveSetupFacts:
    return install_health.DriveSetupFacts(
        label="PIONEER BDR",
        firmware_now=now,
        cache_state=cache,
        cache_measured_under=then,
        offset_saved=offset,
        offset_saved_at=saved_at if offset else "",
    )


def test_drive_facts() -> None:
    held = install_health.check_drive_facts(_facts())
    assert [f.ok for f in held] == [True, True]
    missing = install_health.check_drive_facts(
        _facts(offset=False, cache="not_measured")
    )
    assert [f.ok for f in missing] == [False, False]
    changed = install_health.check_drive_facts(
        _facts(cache="firmware_changed", then="1.50")
    )
    assert changed[1].ok is False and "then 1.50, now 1.51" in changed[1].text
    assert [f.ok for f in install_health.check_drive_facts(None)] == [False]


def test_drive_setup_facts_read_the_profile_by_its_own_fields() -> None:
    """The firmware the cache verdict was measured under is its own field, not the
    profile's ``release``, which every sighting rewrites (`cache_check_plan`)."""
    drive = SimpleNamespace(vendor="PIONEER", model="BDR", release="1.51")
    record = OffsetRecord(
        667, OffsetSource.OFFSET_FIND, Confidence.HIGH, "2026-11-20T15:04:05+00:00"
    )
    profile = DriveProfile(
        fingerprint="fp",
        vendor="PIONEER",
        model="BDR",
        release="1.51",
        offset=record,
        cache_defeat=True,
        cache_defeat_release="1.50",
    )

    facts = install_health.drive_setup_facts(drive, profile)

    assert facts.label == "PIONEER BDR"
    assert facts.offset_saved and facts.offset_saved_at.startswith("2026-11-20")
    assert facts.cache_state == "firmware_changed"
    assert facts.cache_measured_under == "1.50"
    unknown = install_health.drive_setup_facts(drive, None)
    assert not unknown.offset_saved and unknown.cache_state == "not_measured"


def test_drive_setup_line_says_nothing_to_redo_only_when_everything_holds() -> None:
    """REGRESSION for the owner's question of 2026-11-25 (TASKS R248): after a
    reinstall, should drive setup be run again? On the same drive and firmware,
    the window now says no; on any other answer it says what to do."""
    done = install_health.drive_setup_line(_facts())
    assert done.startswith("✓") and "nothing to redo" in done
    assert "firmware 1.51" in done and "2026-11-20" in done

    changed = install_health.drive_setup_line(
        _facts(cache="firmware_changed", then="1.50")
    )
    assert changed.startswith("⚠") and "run drive setup again" in changed
    assert "then 1.50, now 1.51" in changed

    never = install_health.drive_setup_line(_facts(offset=False, cache="not_measured"))
    assert never.startswith("⚠") and "has not been run" in never

    half = install_health.drive_setup_line(_facts(cache="not_measured"))
    assert half.startswith("⚠") and "no saved cache verdict" in half
    no_offset = install_health.drive_setup_line(_facts(offset=False))
    assert "no saved read offset" in no_offset

    assert install_health.drive_setup_line(None).startswith("ⓘ")
    for line in (done, changed, never, half, no_offset):
        assert "nothing to redo" not in line or line is done


def _report(*, missing: list[object] | None = None, unchecked: bool = False) -> Any:
    return SimpleNamespace(
        missing=missing or [], unchecked=[object()] if unchecked else []
    )


def test_host_setup_line_is_done_only_after_a_complete_clean_check(
    tmp_path: Path,
) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name in install_health.REQUIRED_TOOLS:
        (bin_dir / name).write_text("#!/bin/sh\n")
        os.chmod(bin_dir / name, 0o700)
    tools = install_health.check_tools(bin_dir)

    assert install_health.host_setup_line(_report(), tools).startswith("✓")
    # Not checked this session: never "done".
    assert install_health.host_setup_line(None, tools).startswith("ⓘ")
    required = SimpleNamespace(spec=SimpleNamespace(optional=False))
    optional = SimpleNamespace(spec=SimpleNamespace(optional=True))
    assert install_health.host_setup_line(
        _report(missing=[required]), tools
    ).startswith("⚠")
    assert install_health.host_setup_line(
        _report(missing=[optional]), tools
    ).startswith("✓")
    assert install_health.host_setup_line(_report(unchecked=True), tools).startswith(
        "⚠"
    )

    os.remove(bin_dir / "metaflac")
    gone = install_health.host_setup_line(
        _report(), install_health.check_tools(bin_dir)
    )
    assert gone.startswith("⚠") and "metaflac" in gone


def test_tracebacks_are_found_and_counted() -> None:
    lines = [
        "INFO all fine",
        "ERROR platterpus.workers: stop_thread failed; ignored\nTraceback (most recent call last):\n  ...",
        "ERROR deliberate refusal, no traceback",
        "ERROR other\nTraceback (most recent call last):\n  x",
    ]
    assert install_health.count_tracebacks(lines) == 2
    shown = install_health.find_tracebacks(lines, limit=1)
    assert len(shown) == 1 and "stop_thread failed" in shown[0]
    assert install_health.find_tracebacks(["INFO ok"]) == []


# --- The verb ------------------------------------------------------------------


class _Runner(health_verbs.HealthVerbsMixin):
    """The mixin with the two runner methods it calls, recording what it records."""

    def __init__(self, lines: list[str] | None) -> None:
        self._window: Any = object()
        self.records: list[tuple[Outcome, str]] = []
        self._lines = lines

    def _record(self, step: Any, outcome: Outcome, detail: str = "", **_: Any) -> None:
        self.records.append((outcome, detail))

    def _session_log(self) -> tuple[list[str] | None, str]:
        return self._lines, "3 line(s) logged since launch"


class _Step:
    def __init__(self, *args: str) -> None:
        self.args = list(args)


def test_the_log_aspect_fails_on_a_traceback_and_passes_without() -> None:
    bad = _Runner(["INFO x", "ERROR y\nTraceback (most recent call last):\n z"])
    bad._do_expect_installed(_Step("log"))  # type: ignore[arg-type]  # a minimal step
    assert bad.records[0][0] is Outcome.FAIL
    assert "1 traceback" in bad.records[0][1]

    good = _Runner(["INFO x"])
    good._do_expect_installed(_Step("log"))  # type: ignore[arg-type]  # a minimal step
    assert good.records[0][0] is Outcome.PASS

    unread = _Runner(None)
    unread._do_expect_installed(_Step("log"))  # type: ignore[arg-type]  # a minimal step
    assert unread.records[0][0] is Outcome.INFO


def test_an_unknown_aspect_is_an_error_and_diagnostics_is_info() -> None:
    runner = _Runner([])
    runner._do_expect_installed(_Step("everything"))  # type: ignore[arg-type]  # a minimal step
    runner._do_expect_installed(_Step("diagnostics"))  # type: ignore[arg-type]  # a minimal step
    assert [r[0] for r in runner.records] == [Outcome.ERROR, Outcome.INFO]


def test_the_drive_setup_aspect_records_stale_or_current_as_info() -> None:
    """TASKS R310: the run records the drive's setup at its start, never a verdict."""
    from dataclasses import replace

    from platterpus.drive_profiles import DriveProfile
    from platterpus.drive_setup_stamp import SetupStamp

    class _Drive:
        vendor = "PIONEER"
        model = "BDR-209D"
        release = "1.31"

    then = SetupStamp(app_version="0.7.132", firmware="1.31", taken_at="2026-12-01")
    profile = DriveProfile(
        fingerprint="vm:x",
        vendor="PIONEER",
        model="BDR-209D",
        cache_defeat=True,
        measured_with=then,
    )

    class _Window:
        def __init__(self, now: SetupStamp) -> None:
            self.now = now

        def _selected_drive_setup_facts(self) -> install_health.DriveSetupFacts:
            return install_health.drive_setup_facts(_Drive(), profile, self.now)

    runner = _Runner([])
    runner._window = _Window(replace(then, app_version="0.7.133"))
    runner._do_expect_installed(_Step("drive-setup"))  # type: ignore[arg-type]  # a minimal step
    runner._window = _Window(then)
    runner._do_expect_installed(_Step("drive-setup"))  # type: ignore[arg-type]  # a minimal step
    runner._window = object()  # no drive profiles at all
    runner._do_expect_installed(_Step("drive-setup"))  # type: ignore[arg-type]  # a minimal step
    assert [r[0] for r in runner.records] == [Outcome.INFO] * 3
    assert runner.records[0][1].startswith("drive-setup: stale:")
    assert "Platterpus 0.7.132 → 0.7.133" in runner.records[0][1]
    assert runner.records[1][1].startswith("drive-setup: current:")
    assert "no drive review has run" in runner.records[1][1]
    assert "no drive is selected" in runner.records[2][1]


def test_the_shortcuts_aspect_follows_a_moved_appimage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`$APPIMAGE` still names Downloads after the first-run move; the check reads
    the shortcuts against where the file went."""
    from platterpus import appimage_integration as ai

    app = _app(tmp_path / "Applications")
    monkeypatch.setenv("APPIMAGE", str(tmp_path / "Downloads" / app.name))
    monkeypatch.setattr(ai, "APPLICATIONS_DIR", tmp_path / "Applications")
    assert health_verbs.installed_appimage() == app

    monkeypatch.delenv("APPIMAGE")
    assert health_verbs.installed_appimage() is None


# --- The dependency dialog, asserted (TASKS R337) --------------------------------


def _dep_report(
    *,
    missing: dict[str, ProbeResult] | None = None,
    unchecked: tuple[str, ...] = (),
    leave_out: tuple[str, ...] = (),
) -> DependencyReport:
    """A report over the real registry: every spec present at its minimum, except
    the ones named missing (with their probe), unchecked, or left out entirely."""
    missing = missing or {}
    report = DependencyReport(measured_at="2026-12-14T10:00:00Z")
    for spec in SPECS:
        if spec.dep_id in leave_out:
            continue
        if spec.dep_id in missing:
            report.missing.append(MissingItem(spec, missing[spec.dep_id]))
        elif spec.dep_id in unchecked:
            report.unchecked.append(spec)
        else:
            report.ok.append(spec)
            report.ok_versions[spec.dep_id] = spec.min_version
    if unchecked:
        report.unchecked_reason = "the check stopped after 120 s"
    return report


def _graded(report: DependencyReport | None) -> tuple[Outcome, str]:
    runner = _Runner([])
    runner._window = SimpleNamespace(_last_dependency_report=report)
    runner._do_expect_installed(_Step("dependencies"))  # type: ignore[arg-type]  # a minimal step
    assert len(runner.records) == 1
    return runner.records[0]


def _name(dep_id: str) -> str:
    return next(spec.display_name for spec in SPECS if spec.dep_id == dep_id)


def test_the_dependencies_aspect_passes_only_on_a_whole_check_with_every_tool() -> None:
    """The fork's round 23 lap 1 §H3: the run photographed the dependency dialog and
    asserted nothing, so a container without `flac` cost a night. The step now FAILs
    on that container, before the first rip, and passes on a whole one."""
    outcome, detail = _graded(_dep_report())
    assert outcome is Outcome.PASS, detail
    # Floor: every dependency the app checks was judged, not some of them.
    assert detail.count("✓ ") == len(SPECS) >= 8, detail

    absent = ProbeResult(present=False, version=None, location=None)
    outcome, detail = _graded(_dep_report(missing={"flac": absent}))
    assert outcome is Outcome.FAIL
    assert f"✖ {_name('flac')}: not found" in detail

    old = ProbeResult(present=True, version=(0, 8), location="/usr/bin/cyanrip")
    outcome, detail = _graded(_dep_report(missing={"cyanrip": old}))
    assert outcome is Outcome.FAIL
    assert "found (0.8), but not at its minimum 0.9.0" in detail


def test_the_dependencies_aspect_reports_picard_and_fails_what_it_could_not_see() -> (
    None
):
    """Picard is the one dependency no run starts, so its absence is reported, never
    failed; a check that stopped, a report that names fewer tools than the app
    checks, and no report at all each FAIL: none of them is evidence of a whole
    installation."""
    absent = ProbeResult(present=False, version=None, location=None)
    outcome, detail = _graded(_dep_report(missing={"picard": absent}))
    assert outcome is Outcome.PASS, detail
    assert f"ⓘ {_name('picard')}: not found; no step of a run uses it" in detail

    outcome, detail = _graded(_dep_report(unchecked=("ffmpeg",)))
    assert outcome is Outcome.FAIL
    assert f"{_name('ffmpeg')}: not checked, because the check stopped" in detail

    outcome, detail = _graded(_dep_report(leave_out=("numpy",)))
    assert outcome is Outcome.FAIL
    assert f"{_name('numpy')}: the check's report does not name it" in detail

    outcome, detail = _graded(None)
    assert outcome is Outcome.FAIL
    assert "no dependency check has finished" in detail


def test_only_real_dependencies_are_spared_and_the_full_run_asserts_the_dialog() -> (
    None
):
    """The one exemption names a dependency the registry has, and the Full run's
    `open dependencies` is followed by its assertion, not only by a screenshot."""
    from platterpus.uiscript import dependency_verbs

    ids = {spec.dep_id for spec in SPECS}
    assert dependency_verbs.NOT_USED_BY_A_RUN <= ids
    assert "flac" not in dependency_verbs.NOT_USED_BY_A_RUN

    scripts = Path(__file__).resolve().parents[1] / "src" / "platterpus" / "rig_scripts"
    checked = 0
    for name in ("fullacceptance.txt", "fullacceptanceonedisc.txt"):
        steps = [
            line.strip()
            for line in (scripts / name).read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        ]
        opens = [i for i, line in enumerate(steps) if line == "open dependencies"]
        assert opens, f"{name} no longer opens the dependency dialog"
        for i in opens:
            assert steps[i + 1] == "expect-installed dependencies", (name, steps[i + 1])
            checked += 1
    assert checked >= 2
