# SPDX-License-Identifier: GPL-3.0-only
"""Help → Copy diagnostics: the copyable surface the UI did not have.

An audit (2026-08-04) found **no** export, bundle or copy-diagnostics action anywhere
in the UI — the only clipboard call in the whole tree copied a *package search
string* — and the one place a cyanrip fatal is ever displayed could not be selected
with a mouse.

Most of these test :func:`build_diagnostics_text`, which is pure: the rendering is
what a user pastes into a bug report, and it should be assertable without a widget.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from platterpus import __version__, diagnostics
from platterpus.deps import manager as dep_manager
from platterpus.paths import LOG_PATH
from platterpus.ui.dialogs.diagnostics_dialog import (
    DiagnosticsDialog,
    build_diagnostics_text,
)


@pytest.fixture(autouse=True)
def _clean_collector() -> None:
    diagnostics.clear()
    dep_manager.remember_report(None)
    yield
    diagnostics.clear()
    dep_manager.remember_report(None)


def _one_tool_probed() -> object:
    """A DependencyReport with a single present tool, built from the real spec.

    Deliberately not a stand-in shape: `dependency_summary` reads `dep_id` off
    the spec and the location off the probe, so a hand-rolled double could agree
    with a summariser that had stopped matching the registry.
    """
    from dataclasses import dataclass

    from platterpus.deps.manager import DependencyReport
    from platterpus.deps.registry import SPECS

    @dataclass
    class _Probe:
        location: str = "/somewhere/on/PATH"

    spec = SPECS[0]
    report = DependencyReport()
    report.ok.append(spec)
    report.ok_versions[spec.dep_id] = (9, 9, 9)
    report.ok_probes[spec.dep_id] = _Probe()
    return report


def test_the_report_names_both_versions_and_the_log_path() -> None:
    """A support question is about the *pair*, and the reader needs somewhere to go.

    CLAUDE.md rule 12: a round approves a pin for a named app version, so a report
    naming only one half is not answering the question that was asked.
    """
    text = build_diagnostics_text()
    assert __version__ in text
    assert "cyanrip" in text
    assert str(LOG_PATH) in text
    # The environment is the first question of every bug report.
    assert "--- Environment ---" in text
    assert "python" in text


def test_the_header_pair_is_the_records_and_the_running_app_is_named_apart() -> None:
    """The round-28 Full run's header named the running 0.6.61 as half of a pair
    "approved for Platterpus 0.6.60". This is the surface that shipped it, and the
    evidence bundle carries this same text, so the relation is pinned HERE rather
    than only on the helper: the header line IS `version_pair_line()`, its pair half
    is the record's app version, and the running version is stated separately."""
    from platterpus import handshake_approval as ha

    text = build_diagnostics_text()
    header = text.splitlines()[2]
    assert header == ha.version_pair_line(), (
        "the diagnostics header no longer renders the one pair line — a second "
        f"rendering is a second opinion:\n{header}"
    )
    assert header.startswith(
        f"Approved pair: Platterpus {ha.APPROVED_FOR_PLATTERPUS_VERSION} + "
    ), header
    assert f"This app is Platterpus {__version__}" in header, header


def test_recorded_diagnostics_appear_with_argv_exit_code_and_detail() -> None:
    """The four facts CLAUDE.md's completeness rule names must all be renderable."""
    diagnostics.record_command_failure(
        "flac.verify_failed",
        "flac --test",
        ["flac", "--test", "/x/01.flac"],
        1,
        "01.flac: ERROR while decoding data\n",
        where="test",
    )
    text = build_diagnostics_text()

    assert "flac.verify_failed" in text
    assert "exit code: 1" in text
    assert "flac --test /x/01.flac" in text
    assert "ERROR while decoding data" in text
    assert "errors: 1" in text


def test_an_unreaped_child_reads_as_no_exit_code_never_as_zero() -> None:
    """Tri-state, in the *rendered* text as well as in the JSON.

    This is the third surface that has to get it right (log line, report block, this)
    and the reason they all read from one collector: `exit code: 0` for a child that
    was never reaped is a confident wrong answer.
    """
    diagnostics.error(
        "ripper.unreapable_child",
        "the ripper could not be reaped",
        tool="cyanrip",
        argv=["cyanrip", "-d", "/dev/sr0"],
        exit_code=None,
    )
    text = build_diagnostics_text()
    assert "exit code: none (no child was reaped)" in text
    assert "exit code: 0" not in text


def test_an_empty_collector_does_not_read_as_a_clean_bill_of_health() -> None:
    """ "Nothing recorded" and "everything verified" are different claims.

    The same distinction the report's `issues: []` needed, on the surface a user
    actually pastes. An empty section with no sentence would be read as the second.
    """
    text = build_diagnostics_text()
    assert "nothing recorded this session" in text
    assert "not that everything was verified" in text


def test_the_report_says_when_dependencies_were_never_probed() -> None:
    """A missing dependency section is "the launch check has not run", which is a
    real answer and reads nothing like "no dependencies".

    The autouse fixture clears the subsystem's store, so this now asserts a state
    the program can actually be in. Until 2026-09-22 it was the ONLY state:
    `environment_report()` never carried a `dependencies` key, so this sentence
    printed on every machine in every session and this assertion could not fail.
    Its partner below is what makes the pair a check.
    """
    text = build_diagnostics_text()
    assert "--- Dependencies ---" in text
    assert "not probed yet this session" in text


def test_a_completed_probe_actually_reaches_the_diagnostics_a_user_pastes() -> None:
    """The half that could not pass before: rows, and no "never probed" excuse.

    The rip report and this dialog answer the same question — "what tools is this
    running on" — and they now read the same probe through the same summariser.
    A dialog that explains its own emptiness with a cause that cannot be true is
    worse than one that says nothing, because the reader stops looking.
    """
    dep_manager.remember_report(_one_tool_probed())
    text = build_diagnostics_text()
    assert "--- Dependencies ---" in text
    assert "not probed yet this session" not in text
    assert "installed: yes" in text
    assert "9.9.9" in text


def test_dependency_rows_read_as_words_not_field_names() -> None:
    """REGRESSION (UX review of 0.7.127, W2): the rows printed field names.

    `present=False version=(unknown) min_version_met=False` became
    `installed: no, version: unknown, minimum met: no` — the same three facts, in
    the same order, readable by the person pasting them into a bug report.
    """
    dep_manager.remember_report(_one_tool_probed())
    text = build_diagnostics_text()
    row = next(line for line in text.splitlines() if "9.9.9" in line)
    assert "installed: yes, version: 9.9.9" in row, row
    assert "minimum met: yes" in row, row
    for field_name in ("present=", "version=", "min_version_met"):
        assert field_name not in row, row


def test_yes_no_is_tri_state() -> None:
    """A flag that was never measured must not read as "no"."""
    from platterpus.ui.dialogs.diagnostics_dialog import _yes_no

    assert _yes_no(True) == "yes"
    assert _yes_no(False) == "no"
    assert _yes_no(None) == "unknown"
    assert _yes_no("True") == "unknown"


def test_rendering_never_raises_on_a_hostile_diagnostic() -> None:
    """A diagnostics view that cannot open is worse than none: it fails exactly when
    the user is already trying to report a failure."""

    class _Hostile:
        def __str__(self) -> str:
            raise RuntimeError("boom")

    diagnostics.error("internal.unexpected_exception", "odd", detail=_Hostile())
    text = build_diagnostics_text()  # must not raise
    assert "=== Platterpus diagnostics ===" in text


def test_the_dialog_is_readonly_selectable_and_copies(qapp: QApplication) -> None:
    diagnostics.warning("ctdb.query_failed", "CTDB was unreachable")
    dialog = DiagnosticsDialog()
    try:
        assert dialog._text.isReadOnly()
        assert "ctdb.query_failed" in dialog.text()

        dialog._on_copy()
        clipboard = QApplication.clipboard()
        if clipboard is not None:  # headless CI may have none
            assert "ctdb.query_failed" in clipboard.text()
            assert dialog._copied_label.text() == "Copied."
    finally:
        dialog.deleteLater()


def test_a_missing_clipboard_says_so_rather_than_appearing_to_work(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A copy button that silently does nothing makes the user click it again — the
    same ambiguity this whole subsystem exists to remove, in miniature."""
    dialog = DiagnosticsDialog()
    try:
        monkeypatch.setattr(QApplication, "clipboard", staticmethod(lambda: None))
        dialog._on_copy()
        assert "No clipboard" in dialog._copied_label.text()
    finally:
        dialog.deleteLater()


def test_an_incomplete_check_names_what_it_did_not_reach() -> None:
    """A check that stopped part-way is not a shorter complete list.

    The unchecked tools are in neither `ok` nor `missing`, so the rows simply
    omit them; the NOTE is what stops the pasted report reading as the whole
    machine. And a check that reached NOTHING is not "not probed yet": it ran.
    """
    from platterpus.deps.manager import DependencyReport
    from platterpus.deps.registry import SPECS

    partial = _one_tool_probed()
    assert isinstance(partial, DependencyReport)
    partial.unchecked = [SPECS[1]]
    partial.unchecked_reason = "the check stopped after 120 s"
    dep_manager.remember_report(partial)
    text = build_diagnostics_text()
    assert "installed: yes" in text
    assert f"NOTE: Check incomplete — 1 not checked: {SPECS[1].display_name}" in text
    assert "stopped after 120 s" in text

    nothing = DependencyReport(unchecked=list(SPECS[:2]), unchecked_reason="stopped")
    dep_manager.remember_report(nothing)
    text = build_diagnostics_text()
    assert "not probed yet this session" not in text, (
        "a check that ran and reached nothing was described as never having run"
    )
    assert "2 not checked" in text


# --- What is pasted in public names no one (TASKS R405, KDD-53) -----------------
#
# The audit of 2026-12-21: `REPORT_NEXT_STEP` tells a person to paste this text
# into a public issue, and it carried their home folder (and so their user name)
# in every argv, detail and path, where the report bundle had replaced it since
# 2026-10-14. One replacement now serves both (`paste_redaction`).


def _a_failure_naming_alice() -> None:
    """A recorded failure whose argv, output and where name a home, a host, a name."""
    diagnostics.record_command_failure(
        "ripper.nonzero_exit",
        "cyanrip",
        ["/home/alice/.local/bin/cyanrip", "-D", "/home/alice/Music/The Police"],
        1,
        "Linux rigbox 6.18.1 #1 SMP x86_64\n"
        "wrote /var/home/alice/Music/01.flac\n"
        "host: rigbox\n"
        "tagged for Alice Example\n"
        "copied to /srv/people/alice/backup\n",
        where="/home/alice/src/platterpus/rip_worker.py",
    )


def test_copied_diagnostics_replace_home_folders_hosts_and_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every home shape, the machine's own home exactly, the hostname, and a name
    from the list kept outside the repository; each counted, the count said."""
    from platterpus.ui.dialogs import diagnostics_dialog

    _a_failure_naming_alice()
    # The app log's own path, in the user's home as it is outside the tests.
    monkeypatch.setattr(
        diagnostics_dialog, "LOG_PATH", Path("/home/alice/.local/share/p/log.txt")
    )
    names = tmp_path / "redact-names"
    names.write_text("Alice Example\n", encoding="utf-8")
    text = build_diagnostics_text(
        homes=["/srv/people/alice"], hosts=["rigbox"], names_list=names
    )
    for private in ("/home/alice", "/srv/people/alice", "rigbox", "Alice Example"):
        assert private not in text, private
    assert "argv: ~/.local/bin/cyanrip -D ~/Music/The Police" in text
    assert "wrote ~/Music/01.flac" in text
    assert "app log: ~/.local/share/p/log.txt" in text
    tail = text.split("--- Before you paste this ---", 1)[1]
    # argv 2, the output 2, `where`, and the app log path: six homes.
    assert "6 home-folder path(s) with ~" in tail, tail
    assert "2 mention(s) of this computer's name with `host`" in tail, tail
    assert "1 name(s) replaced" in tail, tail


def test_the_dialog_shows_and_copies_the_replaced_text_and_says_so(
    qapp: QApplication,
) -> None:
    """The surface the person copies from, read off the widget and the clipboard."""
    from PySide6.QtWidgets import QLabel

    _a_failure_naming_alice()
    dialog = DiagnosticsDialog()
    try:
        shown = dialog.text()
        assert "/home/alice" not in shown
        assert "~/Music/The Police" in shown
        assert "--- Before you paste this ---" in shown
        intro = " ".join(label.text() for label in dialog.findChildren(QLabel))
        assert "Home folders are shown as ~" in intro, intro
        dialog._on_copy()
        clipboard = QApplication.clipboard()
        if clipboard is not None:  # headless CI may have none
            assert "/home/alice" not in clipboard.text()
            assert "~/Music/The Police" in clipboard.text()
    finally:
        dialog.deleteLater()


def test_a_replacement_that_fails_is_said_not_hidden(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The protected thing is privacy in a public paste. Unreachable by
    construction, so it is forced here: the text still opens, and it says at its
    end that nothing was replaced, so a reader can decide what to paste."""
    from platterpus import paste_redaction

    def _broken(*_args: object, **_kwargs: object) -> object:
        raise RuntimeError("forced")

    monkeypatch.setattr(paste_redaction, "redact_all", _broken)
    _a_failure_naming_alice()
    text = build_diagnostics_text(hosts=[], homes=[])
    assert "=== Platterpus diagnostics ===" in text
    tail = text.split("--- Before you paste this ---", 1)[1]
    assert "could NOT be replaced" in tail, tail
