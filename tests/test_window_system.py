"""Which window system the app runs on, and that a restart does not change it.

TASKS R346: in the owner's long runs a small notice window took the keyboard from
the program in use. The window was right. The app was running as a native Wayland
program, where no window can decline the keyboard, because restarting itself after
an update turned ``DISPLAY=":0"`` into ``"0"`` and Qt then could not reach
XWayland. These tests hold the three links of that chain.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from platterpus import diagnostics, window_system
from platterpus.ui.dialogs import front_events
from platterpus.ui.main_window_update import _relaunch_env

_SRC = Path(__file__).resolve().parents[1] / "src"


@pytest.fixture
def _no_diagnostics() -> Iterator[None]:
    """A clean process-wide diagnostics record, before and after."""
    diagnostics.clear()
    yield
    diagnostics.clear()


# --- the restart after an update ----------------------------------------------


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("DISPLAY", ":0"),
        ("DISPLAY", ":1.0"),
        ("DISPLAY", "localhost:10.0"),
        ("DBUS_SESSION_BUS_ADDRESS", "unix:path=/run/user/1000/bus"),
        ("MANPATH", ":/usr/share/man"),  # an empty first piece means "and yours"
        ("INFOPATH", "/usr/share/info:"),
        ("QT_QPA_PLATFORM", "xcb;wayland"),
    ],
)
def test_a_restart_hands_over_a_session_value_exactly(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    """R346: a colon does not make a value a path list. The restart split every
    value that had one and dropped the empty pieces, so ``:0`` became ``0``."""
    monkeypatch.setenv("APPDIR", "/tmp/.mount_old")
    monkeypatch.setenv(name, value)
    assert _relaunch_env()[name] == value


# --- the repair at startup ----------------------------------------------------


@pytest.mark.parametrize(
    ("damaged", "repaired"), [("0", ":0"), ("1", ":1"), ("0.0", ":0.0"), ("12", ":12")]
)
def test_a_display_that_lost_its_colon_gets_it_back(
    damaged: str, repaired: str
) -> None:
    """The copy that restarts us is the OLD version, so a fixed version still
    starts once with the damaged name: it has to repair what it is given."""
    environ = {"DISPLAY": damaged, "HOME": "/home/u"}
    assert window_system.repair_display_name(environ) is True
    assert environ == {"DISPLAY": repaired, "HOME": "/home/u"}


@pytest.mark.parametrize("name", [":0", ":0.0", "host:10.0", "", "wayland-0", "0a"])
def test_any_other_display_name_is_left_alone(name: str) -> None:
    environ = {"DISPLAY": name}
    assert window_system.repair_display_name(environ) is False
    assert environ == {"DISPLAY": name}


def test_no_display_at_all_is_left_alone() -> None:
    environ: dict[str, str] = {}
    assert window_system.repair_display_name(environ) is False
    assert environ == {}


# --- saying which one is in use -----------------------------------------------


def _codes() -> list[str]:
    return [item.code for item in diagnostics.default_log().items()]


def test_falling_back_to_native_wayland_is_a_warning(_no_diagnostics: None) -> None:
    """We used to log only the request, so the fallback left no trace."""
    window_system.report_in_use("wayland", window_system.XWAYLAND_FIRST)
    assert _codes() == ["app.xwayland_unavailable"]
    assert set(_codes()) <= diagnostics.KNOWN_CODES


@pytest.mark.parametrize(
    ("platform", "asked_for"),
    [
        ("xcb", "xcb;wayland"),  # we got what we asked for
        ("wayland", "wayland"),  # the person asked for native Wayland
        ("wayland", ""),
        ("offscreen", "offscreen"),
    ],
)
def test_getting_what_was_asked_for_is_not_a_warning(
    _no_diagnostics: None, platform: str, asked_for: str
) -> None:
    window_system.report_in_use(platform, asked_for)
    assert _codes() == []


def test_a_runs_record_says_which_window_system_it_was_made_on(qapp: object) -> None:
    """Without it, every 'activated' line reads as a fault in the window it names."""
    platform = os.environ["QT_QPA_PLATFORM"]
    assert window_system.in_use_sentence(platform) in (front_events.front_events_text())


def test_native_wayland_is_named_as_the_one_that_cannot_decline() -> None:
    assert "cannot decline" in window_system.in_use_sentence("wayland")
    assert "cannot decline" not in window_system.in_use_sentence("xcb")


class _Stop(Exception):
    """Ends ``app.main`` at the point a test has seen what it came for."""


def test_startup_repairs_the_name_before_qt_reads_it_and_reports_after(
    monkeypatch: pytest.MonkeyPatch, qapp: object
) -> None:
    """The repair is worth nothing after ``QApplication`` exists, and the report is
    worth nothing before: Qt has not chosen yet."""
    from PySide6 import QtWidgets

    from platterpus import app as app_module

    seen: list[str] = []

    class _QApplication:
        """What ``main`` uses of the class: ``instance()``, then the constructor."""

        @staticmethod
        def instance() -> None:
            return None

        def __new__(cls, _argv: list[str]) -> object:
            # The test's one real application: Qt allows only one in a process.
            seen.append(f"application, DISPLAY={os.environ['DISPLAY']}")
            return qapp

    def report(platform: str, asked_for: str) -> None:
        seen.append(f"report {platform}, asked for {asked_for}")
        raise _Stop

    monkeypatch.setenv("DISPLAY", "0")
    monkeypatch.setattr(QtWidgets, "QApplication", _QApplication)
    monkeypatch.setattr(window_system, "report_in_use", report)
    with pytest.raises(_Stop):
        app_module.main([])
    asked = os.environ["QT_QPA_PLATFORM"]
    assert seen == [
        "application, DISPLAY=:0",
        f"report {asked}, asked for {asked}",
    ]


# --- the whole chain, with a real X server --------------------------------------

#: Prints the platform Qt chose. ``offscreen`` stands where ``wayland`` stands on a
#: desktop: the fallback Qt takes when the X server cannot be reached.
_ASK_QT = (
    "from PySide6.QtGui import QGuiApplication; app = QGuiApplication([]); "
    "print('PLATFORM', QGuiApplication.platformName())"
)
_STARTUP_REPAIR = (
    "import os; from platterpus import window_system; "
    "window_system.repair_display_name(os.environ); "
)


def _platform_qt_chose(code: str, env: dict[str, str]) -> str:
    done = subprocess.run(
        [sys.executable, "-c", code],
        env={**env, "PYTHONPATH": str(_SRC)},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    lines = [x for x in done.stdout.splitlines() if x.startswith("PLATFORM ")]
    assert lines, f"Qt did not start (exit {done.returncode}): {done.stderr[-2000:]}"
    return lines[0].removeprefix("PLATFORM ")


@pytest.fixture
def x_display() -> Iterator[str]:
    """A real X server's display name, or a visible skip."""
    xvfb = shutil.which("Xvfb")
    if xvfb is None:
        pytest.skip("no Xvfb here, so there is no X server to start against")
    read_end, write_end = os.pipe()
    server = subprocess.Popen(
        [xvfb, "-displayfd", str(write_end), "-screen", "0", "640x480x24"],
        pass_fds=(write_end,),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    os.close(write_end)
    try:
        with os.fdopen(read_end) as pipe:
            number = pipe.readline().strip()  # empty if the server gave up
        if not number:
            pytest.skip("Xvfb is here but would not start")
        name = f":{number}"
        env = {**os.environ, "DISPLAY": name, "QT_QPA_PLATFORM": "xcb;offscreen"}
        if _platform_qt_chose(_ASK_QT, env) != "xcb":
            pytest.skip("Qt's xcb plugin cannot load here (is libxcb-cursor0 missing?)")
        yield name
    finally:
        server.terminate()
        server.wait(timeout=10)


def test_the_restarted_app_reaches_the_x_server(
    monkeypatch: pytest.MonkeyPatch, x_display: str
) -> None:
    """Start a copy exactly as the updater does and ask Qt what it runs on."""
    monkeypatch.setenv("DISPLAY", x_display)
    monkeypatch.setenv("QT_QPA_PLATFORM", "xcb;offscreen")
    assert _platform_qt_chose(_ASK_QT, _relaunch_env()) == "xcb"


def test_a_start_with_the_damaged_name_reaches_it_too(x_display: str) -> None:
    """And a copy started by an older version, once it has repaired the name."""
    damaged = {
        **os.environ,
        "DISPLAY": x_display.removeprefix(":"),
        "QT_QPA_PLATFORM": "xcb;offscreen",
    }
    assert _platform_qt_chose(_ASK_QT, damaged) == "offscreen"  # the defect itself
    assert _platform_qt_chose(_STARTUP_REPAIR + _ASK_QT, damaged) == "xcb"
