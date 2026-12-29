"""TASKS R292 and R293: how long setup took, kept and read back by a test run.

First-run setup's length was stated as "up to twenty minutes" and "~20–40 min"
and never measured. The owner's uninstall-and-reinstall procedure times a real
first run, so the setup window keeps each run's time (`platterpus.setup_runs`)
and the Full acceptance run's section S reads the newest back
(`expect-installed setup`). These tests hold each link: what a run is recorded
as, that the file survives bad lines and a write it cannot make, that the window
records when a run ends, and that the verb says it as INFO.
"""

from __future__ import annotations

import ast
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from hypothesis import given
from hypothesis import strategies as st

from platterpus import setup_runs
from platterpus.deps.step_engine import StepResult, StepStatus

_RAN = StepResult("export", "Export", StepStatus.RAN)
_DONE = StepResult("container", "Create container", StepStatus.DONE)
_FAILED = StepResult("distrobox", "Distrobox", StepStatus.FAILED, "no pkexec")


def test_a_run_says_whether_it_installed_anything() -> None:
    """Only a run that installed is a first-run time (R293's figure)."""
    assert setup_runs.outcome_of([_DONE, _RAN]) == setup_runs.INSTALLED
    assert setup_runs.outcome_of([_DONE, _DONE]) == setup_runs.ALREADY
    assert setup_runs.outcome_of([_RAN, _FAILED]) == "stopped at Distrobox"


def test_runs_are_kept_newest_last_and_read_back(tmp_path: Path) -> None:
    path = tmp_path / "data" / setup_runs.HISTORY_FILE_NAME
    when = datetime(2026, 12, 17, 15, 4, 5, tzinfo=UTC)
    first = setup_runs.record(path, 872.44, [_RAN], now=when)
    assert first == setup_runs.SetupRun("2026-12-17T15:04:05Z", 872.4, "installed")
    setup_runs.record(path, 12.0, [_DONE], now=when)
    runs = setup_runs.load(path)
    assert [r.outcome for r in runs] == ["installed", "already set up"]
    # Bounded: only the newest HISTORY_LIMIT stay.
    for _ in range(setup_runs.HISTORY_LIMIT + 3):
        setup_runs.record(path, 1.0, [_RAN], now=when)
    assert len(setup_runs.load(path)) == setup_runs.HISTORY_LIMIT


def test_a_bad_line_is_skipped_and_an_unwritable_file_is_not_an_error(
    tmp_path: Path,
) -> None:
    path = tmp_path / setup_runs.HISTORY_FILE_NAME
    good = setup_runs.to_json(
        setup_runs.SetupRun("2026-12-17T00:00:00Z", 60.0, "installed")
    )
    path.write_text(f"not json\n{good}\n[1, 2]\n", encoding="utf-8")
    assert len(setup_runs.load(path)) == 1
    blocked = tmp_path / "a file" / setup_runs.HISTORY_FILE_NAME
    (tmp_path / "a file").write_text("", encoding="utf-8")  # a file where a folder goes
    assert setup_runs.record(blocked, 5.0, [_RAN]) is None


@given(st.text())
def test_reading_a_line_never_raises(line: str) -> None:
    setup_runs.from_json(line)


def test_the_description_says_what_the_time_is_and_is_not() -> None:
    assert setup_runs.describe([]).startswith("not determined")
    installed = setup_runs.SetupRun("2026-12-17T15:04:05Z", 872.0, "installed")
    already = setup_runs.SetupRun("2026-12-17T16:00:00Z", 12.0, "already set up")
    stopped = setup_runs.SetupRun("2026-12-17T17:00:00Z", 30.0, "stopped at Distrobox")
    text = setup_runs.describe([installed])
    assert "14 min 32 s" in text and "a first-run time" in text
    assert "not a first-run time" in setup_runs.describe([installed, already])
    assert "stopped at Distrobox" in setup_runs.describe([stopped])
    assert setup_runs.format_took(3725) == "1 h 2 min"


def test_the_setup_window_records_a_run_when_it_ends(
    qapp: object, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The window's own clock, kept: what it logged is now what a run can read."""

    import platterpus.ui.host_setup_dialog as hsd
    from platterpus.ui.host_setup_dialog import HostSetupDialog

    class _Host:
        def is_ready(self) -> bool:
            return True

    path = tmp_path / setup_runs.HISTORY_FILE_NAME
    monkeypatch.setattr(setup_runs, "history_path", lambda: path)
    monkeypatch.setattr(hsd, "start_worker_thread", lambda *_a, **_k: None)
    now = [1000.0]
    monkeypatch.setattr(hsd, "time", SimpleNamespace(monotonic=lambda: now[0]))
    dialog = HostSetupDialog(host_setup=_Host())  # type: ignore[arg-type]  # a fake host
    dialog._on_setup_clicked()
    dialog._thread = None
    dialog._worker = None
    now[0] += 872.0
    dialog._on_finished([_DONE, _RAN])
    runs = setup_runs.load(path)
    assert [(r.took_s, r.outcome) for r in runs] == [(872.0, "installed")]
    # A window that never started a run records nothing.
    HostSetupDialog(host_setup=_Host())._on_finished([_RAN])  # type: ignore[arg-type]  # a fake host
    assert len(setup_runs.load(path)) == 1
    # A cyanrip build installed through the same window is recorded as what it
    # is, and the description of setup's time leaves it out.
    update = HostSetupDialog(host_setup=_Host(), copy=hsd.ripper_update_copy("abc"))  # type: ignore[arg-type]  # a fake host
    update._on_setup_clicked()
    update._thread = None
    update._worker = None
    now[0] += 60.0
    update._on_finished([_RAN])
    runs = setup_runs.load(path)
    assert [r.kind for r in runs] == [setup_runs.SETUP_KIND, setup_runs.UPDATE_KIND]
    text = setup_runs.describe(runs)
    assert "14 min 32 s" in text and "1 cyanrip build install(s) not counted" in text


def test_a_cyanrip_build_install_alone_is_not_setups_time() -> None:
    update = setup_runs.SetupRun(
        "2026-12-17T15:04:05Z", 600.0, "installed", setup_runs.UPDATE_KIND
    )
    assert setup_runs.describe([update]).startswith("not determined")
    assert setup_runs.from_json(setup_runs.to_json(update)) == update
    # A line written before the kind existed reads as a setup run.
    old = '{"ended_utc": "2026-12-17T00:00:00Z", "outcome": "installed", "took_s": 5}'
    assert setup_runs.from_json(old) == setup_runs.SetupRun(
        "2026-12-17T00:00:00Z", 5.0, "installed", setup_runs.SETUP_KIND
    )


def test_expect_installed_setup_reports_the_last_run_as_info(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from platterpus.uiscript.health_verbs import ASPECTS, HealthVerbsMixin
    from platterpus.uiscript.report import Outcome

    class _Step:
        def __init__(self, arg: str) -> None:
            self.args = (arg,)

    class _Runner(HealthVerbsMixin):
        def __init__(self) -> None:
            self.records: list[tuple[Outcome, str]] = []

        def _record(
            self, _step: object, outcome: Outcome, detail: str = "", **_k: object
        ) -> None:
            self.records.append((outcome, detail))

    assert "setup" in ASPECTS
    path = tmp_path / setup_runs.HISTORY_FILE_NAME
    monkeypatch.setattr(setup_runs, "history_path", lambda: path)
    runner = _Runner()
    runner._do_expect_installed(_Step("setup"))  # type: ignore[arg-type]  # a minimal step
    setup_runs.record(path, 872.0, [_RAN])
    runner._do_expect_installed(_Step("setup"))  # type: ignore[arg-type]  # a minimal step
    assert [r[0] for r in runner.records] == [Outcome.INFO, Outcome.INFO]
    assert runner.records[0][1].startswith("setup: not determined")
    assert "14 min 32 s" in runner.records[1][1]


def test_every_acceptance_size_reads_setups_time_in_section_s() -> None:
    """The figure reaches a transcript only if the run asks for it: the Full
    acceptance run (and its smaller sizes, which run S too) and the one-disc run."""
    from platterpus.uiscript import blocks

    for name in ("fullacceptance.txt", "fullacceptanceonedisc.txt"):
        text, problem = blocks.joined_text(blocks.GENERATED_FILES[name])
        assert not problem, problem
        section = text[text.index("log --- S. the installation") :]
        section = section[: section.index("\nlog --- ", 1)]
        assert "\nexpect-installed setup\n" in section, name


# --- one wording for how long it takes (TASKS R518) -------------------------------


def test_every_place_that_says_how_long_setup_takes_says_the_same() -> None:
    """Four sentences said "a few minutes" for the wait two others called twenty."""
    from platterpus import handshake_approval, setup_runs
    from platterpus.deps import ripper_offer
    from platterpus.ui import host_setup_dialog, setup_needed_notice

    for module in (
        handshake_approval,
        ripper_offer,
        host_setup_dialog,
        setup_needed_notice,
    ):
        source = Path(str(module.__file__)).read_text(encoding="utf-8")
        said = [
            str(node.value)
            for node in ast.walk(ast.parse(source))
            if isinstance(node, ast.Constant) and "minutes" in str(node.value)
        ]
        spoken = [text for text in said if "\n\n    " not in text]  # not a docstring
        assert not [text for text in spoken if "few minutes" in text], module.__name__
        assert "HOW_LONG" in source, f"{module.__name__} says it in words of its own"
    guide = Path(str(setup_runs.__file__)).parent / "guide" / "getting-started.md"
    assert setup_runs.HOW_LONG in " ".join(guide.read_text("utf-8").split())
    assert setup_runs.HOW_LONG in setup_needed_notice.NOTICE_TEXT
    # Written out there: that field is markup, which stays a plain literal of ours.
    assert setup_runs.HOW_LONG in host_setup_dialog.SetupCopy().intro


def test_the_update_line_ends_before_how_long_it_takes() -> None:
    """``update_reply`` cuts the question there; a reworded paragraph would stay."""
    from platterpus import update_reply
    from platterpus.deps.ripper_offer import install_question

    for consent in (True, False):
        offer = SimpleNamespace(
            install_commit="abc1234",
            installable_with_consent=consent,
            auto_installable=not consent,
        )
        assert "minutes" in install_question(offer, needs_consent=consent)
        said = update_reply._ripper_part(offer)[0]
        assert "cyanrip" in said or "ripper" in said, said
        assert "minutes" not in said and "Show Details" not in said, said
