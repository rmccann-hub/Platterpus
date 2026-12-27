"""Qt's own warnings reach our logs, and cannot flood them (R462)."""

from __future__ import annotations

import logging

import pytest
from PySide6.QtCore import QMessageLogContext, QtMsgType, qWarning

from platterpus import crash_trace, qt_messages


@pytest.fixture(autouse=True)
def _count_from_nothing() -> None:
    qt_messages._seen.clear()


@pytest.mark.parametrize(
    ("kind", "level"),
    [
        (QtMsgType.QtDebugMsg, logging.DEBUG),
        (QtMsgType.QtInfoMsg, logging.INFO),
        (QtMsgType.QtWarningMsg, logging.WARNING),
        (QtMsgType.QtCriticalMsg, logging.ERROR),
        (QtMsgType.QtFatalMsg, logging.CRITICAL),
    ],
)
def test_each_kind_has_its_level(
    kind: QtMsgType, level: int, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG):
        qt_messages.handle(kind, QMessageLogContext(), "a sentence")
    assert [(r.levelno, r.getMessage()) for r in caplog.records] == [
        (level, "Qt (default): a sentence")
    ]


def test_a_sentence_that_repeats_is_logged_three_times(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING):
        for _ in range(50):
            qt_messages.handle(QtMsgType.QtWarningMsg, QMessageLogContext(), "again")
        qt_messages.handle(QtMsgType.QtWarningMsg, QMessageLogContext(), "another")
    said = [r.getMessage() for r in caplog.records]
    assert len(said) == qt_messages.MOST_REPEATS + 1
    assert said[-2].endswith("(not logged again in this run)")
    assert said[-1].endswith("another")


def test_a_fatal_sentence_goes_to_the_crash_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    noted: list[str] = []
    monkeypatch.setattr(crash_trace, "note", noted.append)
    qt_messages.handle(QtMsgType.QtFatalMsg, QMessageLogContext(), "the reason")
    qt_messages.handle(QtMsgType.QtWarningMsg, QMessageLogContext(), "no reason")
    assert noted == ["Qt stopped the program: the reason"]


def test_an_error_in_the_logging_does_not_reach_qt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(*_args: object) -> None:
        raise RuntimeError("the log is broken")

    monkeypatch.setattr(qt_messages.log, "log", broken)
    qt_messages.handle(QtMsgType.QtWarningMsg, QMessageLogContext(), "a sentence")


def test_a_real_warning_of_qts_arrives(caplog: pytest.LogCaptureFixture) -> None:
    qt_messages.install()
    qt_messages.install()  # a second start in one process changes nothing
    assert qt_messages.installed()
    with caplog.at_level(logging.WARNING):
        qWarning("said through Qt")
    assert [r.getMessage() for r in caplog.records] == ["Qt (default): said through Qt"]
