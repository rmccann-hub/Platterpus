"""The record of windows that came forward while they must not (TASKS R346).

``quiet_presentation.py`` decides what counts; this module writes it down: a line
in the app log at once, and a list the run's bundle carries as
``WINDOWS-TO-FRONT.txt`` (:func:`front_events_text`), headed by the window system
the app ran on, because what a window can decline depends on it.

Split out of ``quiet_presentation.py`` on 2026-12-24: keeping a record and keeping
windows quiet are two jobs.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final

from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QWidget

from platterpus import window_system

log = logging.getLogger(__name__)

#: The most front events kept for a bundle; the first ones are what matter, and a
#: run that shows a window every minute for twelve hours must not grow without end.
_MAX_FRONT_EVENTS: Final[int] = 500


@dataclass(frozen=True)
class FrontEvent:
    """One window of ours that came forward, or could have, while it must not."""

    #: UTC, ISO-8601, to the second (records are in UTC: CLAUDE.md).
    at: str
    #: ``activated`` (it took the keyboard from another program, no click or key in
    #: it first), ``refocused`` (Platterpus already had the keyboard), ``shown`` (it
    #: appeared) or ``lowered`` (put under the program in front).
    what: str
    title: str
    class_name: str

    def line(self) -> str:
        return f"{self.at}  {self.what:<9}  {self.class_name}: {self.title!r}"


#: What ``quiet_presentation`` recorded, oldest first. GUI thread only.
_front_events: list[FrontEvent] = []


def record_front_event(widget: QWidget, what: str, at: datetime | None = None) -> None:
    """Log and keep one front event for ``widget``. Never raises.

    ``at`` is when it happened, for an event judged later than that: the record
    must give the moment the window took the keyboard, not the moment we decided
    nobody had clicked it.
    """
    try:
        title, class_name = widget.windowTitle(), type(widget).__name__
    except RuntimeError:
        return
    happened = at or datetime.now(UTC)
    event = FrontEvent(happened.strftime("%Y-%m-%dT%H:%M:%SZ"), what, title, class_name)
    log.info(
        "window to the front while it must not be (R346): %s %s %r",
        what,
        class_name,
        title,
    )
    if len(_front_events) < _MAX_FRONT_EVENTS:
        _front_events.append(event)


def front_events() -> list[FrontEvent]:
    """What came forward since the start (or :func:`clear_front_events`)."""
    return list(_front_events)


def clear_front_events() -> None:
    """Start a fresh record (a run's start)."""
    _front_events.clear()


def front_events_text() -> str:
    """The record as the run's bundle carries it: a heading and a line each."""
    lines = [
        "Windows of Platterpus that came forward while windows must not take "
        "focus (TASKS R346, R414). 'activated': it took the keyboard from another "
        "program, with no click or key in it first. 'refocused': Platterpus already "
        "had the keyboard, which moved between its own windows. 'shown': it "
        "appeared. 'lowered': it was put under the program in front. Times are UTC.",
        # Which window system, because on native Wayland none of this module's
        # requests exist, and a reader who does not know that reads every
        # 'activated' line as a fault in the window it names (R346).
        window_system.in_use_sentence(QGuiApplication.platformName()),
        "",
    ]
    lines += [event.line() for event in _front_events] or ["none"]
    return "\n".join(lines) + "\n"
