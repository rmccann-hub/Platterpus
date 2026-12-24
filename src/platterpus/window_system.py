"""Which window system the app draws through, and keeping it the one we ask for.

On a Wayland desktop the app asks Qt to run through XWayland (the ``xcb``
platform) and to fall back to native Wayland only if that cannot start
(:func:`prefer_xwayland_on_wayland`, which gives the reason).
Everything ``ui/dialogs/quiet_presentation.py`` does to keep a window from taking
the keyboard is an X11 request. Native Wayland has no such request: the desktop
gives a new window the keyboard whatever we set (measured on KWin 6.8.4,
2026-12-24).

**Why this module exists (TASKS R346).** After an update the app restarts itself,
and until 0.7.141 it handed the new copy a damaged ``DISPLAY``: ``:0`` became
``0`` (``ui/main_window_update.py:_relaunch_env``). An X display name always has a
colon, so XWayland could not be reached, and Qt fell back to native Wayland
without a word in our log. Four of the owner's runs were compared: the three
started from a copy that had just updated itself lost the keyboard to our windows,
and the one started from the menu did not. From 2026-12-15 it read as a fault in
the *Drive test in progress* window.

So these live here too:

* :func:`repair_display_name` puts the colon back at startup. Correcting the
  restart alone is not enough: the copy that builds the environment is the OLD
  version, so the first start after the next update would still be damaged.
* :func:`report_in_use` writes down which window system Qt really chose, and warns
  when it is not the one we asked for. We had been logging the request only.

No Qt import here, so the rules can be tested without a window.
"""

from __future__ import annotations

import logging
import re
from collections.abc import MutableMapping
from typing import Final

from platterpus import diagnostics

log = logging.getLogger(__name__)

#: What ``QT_QPA_PLATFORM`` is set to on a Wayland desktop: XWayland first, and
#: native Wayland if XWayland cannot start, so the app always starts.
XWAYLAND_FIRST: Final[str] = "xcb;wayland"

#: Qt's name for its X11 platform, which is also what XWayland is to a program.
X11_PLATFORM: Final[str] = "xcb"

#: Qt's name for its native Wayland platform.
WAYLAND_PLATFORM: Final[str] = "wayland"

#: An X display name that has lost its colon: digits, and perhaps ``.screen``. A
#: real one is ``[host]:display[.screen]`` (X(7), "Display Names"), so a bare
#: number is never a display anybody chose.
_DISPLAY_WITHOUT_COLON: Final[re.Pattern[str]] = re.compile(r"[0-9]+(\.[0-9]+)?")


def repair_display_name(environ: MutableMapping[str, str]) -> bool:
    """Give ``DISPLAY`` its colon back if it lost it. True if it was repaired.

    Changes nothing else: an absent, empty or well-formed name is left alone, and
    so is anything we do not recognise, which is the person's to have set.
    """
    name = environ.get("DISPLAY", "")
    if _DISPLAY_WITHOUT_COLON.fullmatch(name) is None:
        return False
    environ["DISPLAY"] = f":{name}"
    log.info(
        "DISPLAY was %r, which names no X display; using %r. An earlier version "
        "of Platterpus dropped the colon when it restarted itself after an "
        "update (R346).",
        name,
        environ["DISPLAY"],
    )
    return True


def prefer_xwayland_on_wayland(environ: MutableMapping[str, str]) -> None:
    """On a Wayland session, ask Qt to run via XWayland (the ``xcb`` platform)
    unless the user already chose a platform.

    Why: on KDE Plasma 6 Wayland, this app's Qt build doesn't repaint a window
    region that was covered and then re-exposed while a rip is running — the
    window goes black until you interact with it (real-user report, 2026-06-27).
    Running through XWayland fixes it (X11's expose/repaint works correctly), and
    only there can a window of ours decline the keyboard.

    The value is a FALLBACK LIST, so if the xcb plugin can't load (e.g. missing
    libs) Qt falls straight back to native Wayland. That means this can never stop
    the app from starting. Set ``QT_QPA_PLATFORM`` yourself (e.g. ``wayland``) to
    override and keep native Wayland.
    """
    chosen = environ.get("QT_QPA_PLATFORM")
    if chosen:
        # Respect an explicit choice. Said in the log, because it may not be the
        # person's: a copy we restarted after an update inherits our own value, and
        # its silence here is part of what hid R346.
        log.info("QT_QPA_PLATFORM is already set to %r; leaving it", chosen)
        return
    if environ.get("XDG_SESSION_TYPE") == "wayland" or environ.get("WAYLAND_DISPLAY"):
        environ["QT_QPA_PLATFORM"] = XWAYLAND_FIRST
        log.info(
            "Wayland session detected — preferring XWayland "
            "(QT_QPA_PLATFORM=%s) to avoid the Plasma 6 black-window "
            "repaint bug; set QT_QPA_PLATFORM=wayland to force native Wayland.",
            XWAYLAND_FIRST,
        )


def prepare(environ: MutableMapping[str, str]) -> None:
    """Settle the environment Qt picks its platform from.

    Call it BEFORE ``QApplication`` is constructed: Qt reads these once, then.
    """
    repair_display_name(environ)
    prefer_xwayland_on_wayland(environ)


def is_wayland(platform: str) -> bool:
    """Whether Qt's platform name is native Wayland (``wayland``, ``wayland-egl``)."""
    return platform.startswith(WAYLAND_PLATFORM)


def in_use_sentence(platform: str) -> str:
    """One plain sentence naming the window system, for a run's record."""
    if platform == X11_PLATFORM:
        return "Window system in use: X11 or XWayland (Qt platform xcb)."
    if is_wayland(platform):
        return (
            "Window system in use: native Wayland (Qt platform "
            f"{platform}). Here the desktop decides whether a new window gets the "
            "keyboard, and Platterpus cannot decline it."
        )
    return f"Window system in use: Qt platform {platform or 'not determined'}."


def report_in_use(platform: str, asked_for: str) -> None:
    """Log the window system Qt chose; warn if it is not the first one asked for.

    ``platform`` is ``QGuiApplication.platformName()`` once the application
    exists, and ``asked_for`` is ``QT_QPA_PLATFORM`` as Qt read it. A person who
    asked for native Wayland themselves gets no warning: that is their choice.
    """
    log.info("%s Asked for: %s", in_use_sentence(platform), asked_for or "nothing")
    first_choice = asked_for.split(";")[0]
    if first_choice == X11_PLATFORM and is_wayland(platform):
        diagnostics.warning(
            "app.xwayland_unavailable",
            "Platterpus could not start through XWayland and is running as a "
            "native Wayland program. Its windows can take the keyboard when they "
            "open, and may turn black during a rip on KDE Plasma 6. Closing it and "
            "starting it again from the menu may put this right.",
            subsystem="app",
            detail=f"QT_QPA_PLATFORM={asked_for}; Qt chose {platform}",
            where="window_system.report_in_use",
        )
