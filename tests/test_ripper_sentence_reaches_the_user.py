"""What reaches the user is what cyanrip said: a sentence carried end to end (TASKS R332).

**Why** (round 25's E11, moved to R332 on 2026-12-09). Critical rule #12's
inbound half has three pieces: a return-path sanitiser (``inbound_text``), every
widget carrying ripper text set to PlainText (the two sweeps,
``tests/test_labels_state_their_text_format.py`` and
``tests/test_labels_given_text_later_state_their_format.py``), and *show the user
the dependency's own sentence*. Each was held on its own. Nothing held them
together: a sweep proves a widget is declared PlainText, not that the ripper's
sentence is the text it is given, and the sanitiser's tests prove it screens a
line, not that the line it screened is the one a person reads. A hop in between
that trims the sentence, words it again, escapes it for HTML, or hands it to a
rich-text widget would pass every one of those tests.

**So this test carries one sentence the whole way**, through the real window:
a stand-in ripper prints it on its stdout (the only thing faked is the ripper
process, as ``tests/test_e2e_rip_pipeline.py`` does), the real ``RipWorker``
reads it on its real ``QThread``, and the real finish handler shows it. Then it
compares what each surface SHOWS with what the ripper SAID, both ways:

* **ripper → user:** every line the ripper printed is a line of the log pane,
  whole; its fatal sentence is in the status line and on the failure banner,
  whole.
* **user → ripper:** read back from the log pane, the ripper's span (its
  first line to its last, the worker's own bracketed lines left out) is exactly
  what it printed, in order; and no surface shows the sentence as its HTML
  escape.

**"What the user sees" is computed the way Qt renders it**, not read off
``QLabel.text()``: a label whose format is rich text (or AutoText on text Qt
takes for rich text) shows the document its markup builds, so the sentence
carries characters that are markup in rich text (``<b>``, ``&``, ``"``), the way
a folder named from a disc's title can. A rich-text hop drops the ``<b>`` and
the comparison fails.

**And a control character is shown as the sanitiser writes it** (``\\x1b``, a
visible escape), on every surface, not as the invisible byte; the second case
holds that, the found defect of this row: the failure hint was taken from the
raw line, so the status line and the banner carried the ESC itself while the
log pane showed its escape.
"""

from __future__ import annotations

import html
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from conftest import stop_window_threads
from PySide6.QtCore import Qt
from PySide6.QtGui import Qt as GuiQt
from PySide6.QtGui import QTextDocument
from PySide6.QtWidgets import QApplication, QLabel, QPlainTextEdit, QWidget

from platterpus import inbound_text
from platterpus.adapters.metaflac import MetaflacAdapter
from platterpus.adapters.musicbrainz_client import (
    MusicBrainzClient,
    ReleaseDetail,
    ReleaseSummary,
    TocSignature,
)
from platterpus.adapters.rip_backend import DiscInfo, RipBackend
from platterpus.config import Config
from platterpus.deps.manager import DependencyManager
from platterpus.parsers.cyanrip_log import is_ripper_error_line
from platterpus.parsers.drive_list import DriveDescriptor
from platterpus.ui.main_window import MainWindow
from platterpus.workers.rip_worker import RipParameters

#: cyanrip's own form, ``Couldn't open %s for writing: %s!``
#: (``ripper_message_inventory``), with a folder named from a disc's title that
#: holds what rich text reads as markup: a tag, an ampersand, quotes.
_MARKUP_SENTENCE = (
    'Couldn\'t open /music/Rock & Roll <b>Live</b> "1979"/01 - Roxanne.flac '
    "for writing: Permission denied!"
)

#: The same form, with an ESC byte from a disc's CD-TEXT in the folder's name.
_CONTROL_SENTENCE = (
    "Couldn't open /music/Bad\x1b[31mTitle/01 - Roxanne.flac for writing: "
    "Permission denied!"
)

#: Lines a ripper prints before the failure: its banner and a phase line.
_BEFORE = (
    "cyanrip 0.9.4-rc3+platterpus.39 (platterpus-fork-gb01dfff)",
    "Opening drive...",
)


class _SaysAndFails:
    """A stand-in ripper run: prints ``lines`` and exits 1, as cyanrip does on a
    fatal open. Only the process is faked; the worker reads it as a real one."""

    def __init__(self, lines: tuple[str, ...]) -> None:
        self._lines = lines

    def log_lines(self) -> Iterator[str]:
        yield from self._lines

    def wait(self, timeout: Any = None) -> int:
        return 1

    def cancel(self, term_timeout: float = 5.0) -> int:
        return 1


class _Backend(RipBackend):
    """The minimum to build a window; ``rip`` hands back the stand-in run."""

    def __init__(self, lines: tuple[str, ...]) -> None:
        self.lines = lines

    def list_drives(self) -> list[DriveDescriptor]:
        return [
            DriveDescriptor(device="/dev/sr0", vendor="ACME", model="CD", release="1")
        ]

    def disc_info(self, drive: str) -> DiscInfo:
        return DiscInfo(num_tracks=2)

    def version(self) -> str:
        return "fake-ripper 0.0.0"

    def self_verifies_encode(self) -> bool:
        return True

    def rip(self, **kwargs: Any) -> _SaysAndFails:  # type: ignore[override]  # a stand-in: takes every keyword, reads none
        return _SaysAndFails(self.lines)


class _NoMb(MusicBrainzClient):
    def releases_by_disc_id(self, disc_id: str) -> list[ReleaseSummary]:
        return []

    def releases_by_toc(self, toc: TocSignature) -> list[ReleaseSummary]:
        return []

    def release_by_mbid(
        self, mbid: str, *, disc_id: str = "", disc_track_count: int | None = None
    ) -> ReleaseDetail:  # pragma: no cover — no release is fetched here
        raise AssertionError("no release is fetched in this test")

    def set_user_agent(self, app: str, version: str, contact: str) -> None:
        pass


def _seen(widget: QWidget) -> str:
    """The text a person sees in ``widget``, worked out as Qt renders it.

    Not ``QLabel.text()``, which returns the string a widget was given whatever
    it does with it: a rich-text label shows the document its markup builds.
    """
    if isinstance(widget, QPlainTextEdit):
        return widget.toPlainText()
    assert isinstance(widget, QLabel), type(widget)
    text = widget.text()
    fmt = widget.textFormat()
    rich = fmt == Qt.TextFormat.RichText or (
        fmt == Qt.TextFormat.AutoText and GuiQt.mightBeRichText(text)
    )
    document = QTextDocument()
    if rich:
        document.setHtml(text)
        return document.toPlainText()
    if fmt == Qt.TextFormat.MarkdownText:
        document.setMarkdown(text)
        return document.toPlainText()
    return text


def _sentence_window(tmp: Path, lines: tuple[str, ...]) -> MainWindow:
    """The real window, over a backend whose rip prints ``lines`` and fails."""
    config = Config(
        output_dir=str(tmp / "rips"),
        override_read_offset=True,
        read_offset=667,
        # No first-run offer may pop a modal box during the poll below.
        host_setup_prompted=True,
        drive_setup_prompted=True,
        appimage_integration_prompted=True,
    )
    return MainWindow(
        config=config,
        backend=_Backend(lines),
        mb_client=_NoMb(),
        metaflac=MetaflacAdapter(),
        dependency_manager=DependencyManager(specs=[]),
        save_config=lambda _cfg: None,
    )


def _rip_until_finished(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch, tmp: Path, window: MainWindow
) -> None:
    """Rip through the real window, worker and thread; return once it has finished."""
    monkeypatch.setattr(
        "platterpus.ui.main_window_rip.is_offset_configured", lambda _override: True
    )
    finished: list[bool] = []
    window.rip_post_processing_done.connect(lambda: finished.append(True))
    window._on_rip_requested(
        RipParameters(
            drive="/dev/sr0",
            release_id="",
            output_dir=tmp / "rips",
            track_template="t",
            disc_template="d",
            unknown=True,
        )
    )
    # A bounded poll, never QThread.wait() here: the worker's finish reaches the
    # window by a queued connection to this thread (tests/test_e2e_rip_pipeline.py).
    deadline = time.monotonic() + 15.0
    while not finished and time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.005)
    assert finished, "the finish handler did not run within the timeout"


@pytest.fixture()
def rip_that_fails(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> Iterator[Any]:
    """Runs a failing rip; every window it builds is joined at teardown, even
    one whose rip did not finish (it is kept before the rip starts)."""
    made: list[MainWindow] = []

    def run(lines: tuple[str, ...]) -> MainWindow:
        window = _sentence_window(tmp_path, lines)
        made.append(window)
        _rip_until_finished(qapp, monkeypatch, tmp_path, window)
        return window

    yield run
    for window in made:
        stop_window_threads(window)
        window.deleteLater()


def _surfaces(window: MainWindow) -> dict[str, QWidget]:
    """Every widget the finished rip's failure reaches, by what a person calls it."""
    progress = window._rip_progress
    return {
        "the log pane": progress._log_view,
        "the status line": progress._status_label,
        "the failure banner": progress._verdict_banner,
    }


def _ours(line: str) -> bool:
    """A line the worker writes among the ripper's own (``[plan] …``,
    ``[platterpus] … screened``): bracketed, so a reader tells them apart."""
    return line.startswith("[")


def _ripper_span(pane: list[str], said: tuple[str, ...]) -> list[str]:
    """The pane's lines from the ripper's first to its last, ours left out.

    The window writes its own sentences after the rip (*A failure report was
    written to …*), outside this span; inside it, the worker's own lines are
    bracketed. So inside it every line is the ripper's, and the span read back
    must be exactly what the ripper said, in order.
    """
    if not said or said[0] not in pane or said[-1] not in pane:
        return []
    first = pane.index(said[0])
    last = len(pane) - 1 - pane[::-1].index(said[-1])
    return [line for line in pane[first : last + 1] if not _ours(line)]


def _assert_two_way(window: MainWindow, said: tuple[str, ...], fatal: str) -> None:
    """Compare every surface with what the ripper said, in both directions.

    ``said`` is every line the ripper printed and ``fatal`` its fatal sentence,
    each as a person must see it (``inbound_text.screen_line``: verbatim, with a
    control character shown as its escape).
    """
    seen = {name: _seen(widget) for name, widget in _surfaces(window).items()}
    pane = seen["the log pane"].splitlines()

    # Ripper → user: each line it printed is a whole line of the pane, and its
    # fatal sentence is whole on the status line and the banner.
    for line in said:
        assert line in pane, (
            f"the ripper said {line!r} and the log pane does not show it as a "
            f"line; the pane shows {pane!r}"
        )
    for name in ("the status line", "the failure banner"):
        assert f"✖ {fatal}" in seen[name], (
            f"the ripper said {fatal!r}; {name} shows {seen[name]!r}"
        )

    # User → ripper: read back from the pane, the ripper's span is exactly what
    # it said, in order, nothing added, dropped or reworded inside it; and no
    # surface shows the sentence as its HTML escape (a hop that escaped it for a
    # rich-text widget, then handed it to a plain one).
    span = _ripper_span(pane, said)
    assert span == list(said), (
        f"read back from the log pane, the ripper said {span!r}; it said {said!r}"
    )
    escaped = html.escape(fatal)
    for name, text in seen.items():
        assert escaped == fatal or escaped not in text, (
            f"{name} shows the sentence escaped for HTML: {text!r}"
        )


def test_a_sentence_with_markup_characters_reaches_every_surface_as_cyanrip_said_it(
    rip_that_fails: Any,
) -> None:
    """The regression guard: one rich-text hop, or one trimmed hint, fails here."""
    lines = (*_BEFORE, _MARKUP_SENTENCE)
    # The premises: the sentence is one the worker takes as the ripper's fatal
    # (so it is the hint, not only a pane line), and it holds rich text's markup.
    assert is_ripper_error_line(_MARKUP_SENTENCE)
    assert GuiQt.mightBeRichText(_MARKUP_SENTENCE)
    window = rip_that_fails(lines)
    _assert_two_way(window, lines, _MARKUP_SENTENCE)
    # The report carries the same sentence, so the record and the screen agree.
    outcome = window._last_outcome
    assert isinstance(outcome, dict)
    assert _MARKUP_SENTENCE in str(outcome.get("failure_hint") or ""), outcome


def test_a_control_character_is_shown_as_its_escape_on_every_surface(
    rip_that_fails: Any,
) -> None:
    """The defect this row found: the hint was taken from the raw line, so the
    status line and the banner showed an invisible ESC where the pane showed
    ``\\x1b``. Every surface shows the sanitiser's form, the one a person can
    see is there."""
    lines = (*_BEFORE, _CONTROL_SENTENCE)
    shown = tuple(inbound_text.screen_line(line).text for line in lines)
    fatal = inbound_text.screen_line(_CONTROL_SENTENCE).text
    assert "\\x1b" in fatal and "\x1b" not in fatal, "the premise: it is escaped"
    window = rip_that_fails(lines)
    _assert_two_way(window, shown, fatal)
    for name, text in {n: _seen(w) for n, w in _surfaces(window).items()}.items():
        assert "\x1b" not in text, f"{name} carries the raw ESC byte: {text!r}"
