# SPDX-License-Identifier: GPL-3.0-only
"""Put Qt's own warnings in our logs.

Qt prints its warnings and its last words to the terminal, and an app started from the
menu has none, so they were lost (TASKS R462). The one before a crash matters most: a
trace says which threads were running, and only Qt's sentence says why it stopped.
"""

from __future__ import annotations

import atexit
import logging
from typing import Final

from PySide6.QtCore import QMessageLogContext, QtMsgType, qInstallMessageHandler

from platterpus import crash_trace

log = logging.getLogger(__name__)

_LEVELS: Final[dict[QtMsgType, int]] = {
    QtMsgType.QtDebugMsg: logging.DEBUG,
    QtMsgType.QtInfoMsg: logging.INFO,
    QtMsgType.QtWarningMsg: logging.WARNING,
    QtMsgType.QtCriticalMsg: logging.ERROR,
    QtMsgType.QtFatalMsg: logging.CRITICAL,
}

#: How often one sentence is logged in a run. Qt can repeat a warning at every repaint,
#: which would push the real problems out of the problem log.
MOST_REPEATS: Final[int] = 3
#: How many different sentences are counted before the count starts again.
_MOST_COUNTED: Final[int] = 500

_seen: dict[str, int] = {}
_installed: bool = False


def handle(kind: QtMsgType, context: QMessageLogContext, message: str) -> None:
    """Log one message of Qt's. It can come on any thread, and must never raise."""
    try:
        if kind == QtMsgType.QtFatalMsg:
            # Qt ends the program when this returns. Straight into the crash file
            # first: that needs none of the logging machinery to be in order.
            crash_trace.note(f"Qt stopped the program: {message}")
        if len(_seen) >= _MOST_COUNTED:
            _seen.clear()
        times = _seen[message] = _seen.get(message, 0) + 1
        if times > MOST_REPEATS:
            return
        last = " (not logged again in this run)" if times == MOST_REPEATS else ""
        category = getattr(context, "category", None) or "default"
        log.log(
            _LEVELS.get(kind, logging.WARNING), "Qt (%s): %s%s", category, message, last
        )
    except Exception:  # noqa: BLE001, S110 — called from inside Qt, where nothing can catch it and the log itself may be what failed
        pass


def install() -> None:
    """Send Qt's messages to :func:`handle` until the program closes.

    Taken out again as Python shuts down: Qt can still speak after it, and must not
    call into an interpreter that is gone. A crash later than that still leaves its
    trace (`crash_trace`); only Qt's sentence is missing from it.
    """
    global _installed
    if _installed:
        return
    qInstallMessageHandler(handle)
    _installed = True
    atexit.register(qInstallMessageHandler, None)


def installed() -> bool:
    """Whether Qt's messages come here now."""
    return _installed
