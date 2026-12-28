"""What was found out about one drive is saved for that drive, and for no other (R499).

Every writer of a drive's facts saves for the drive that is selected at that moment.
While a box or a window about one drive is open, another can be selected without a
click: the app does it by itself when the drive goes away and another answers under its
path. Start's boxes are tested in ``test_one_start.py``. This is the other place, the
Set up drive window: the offset typed there, what its check found, and the drive review.

The family is **a write to "the selected drive" of something asked or measured
earlier**. The sweep at the end names every caller of the writers.
"""

from __future__ import annotations

import ast
import dataclasses
from collections.abc import Callable, Generator
from pathlib import Path
from typing import Any

import pytest
from test_per_drive_read_offset import _PIONEER, _UNLISTED, _Rig, make_window  # noqa: F401

from platterpus.adapters.speed_check_probe import SpeedCheckReading
from platterpus.config import Config
from platterpus.offset_config import OffsetSource
from platterpus.parsers.drive_list import DriveDescriptor
from platterpus.speed_answer import IGNORES, SpeedAnswer
from platterpus.ui.main_window_selected_drive import NOT_THE_DRIVE_SET_UP
from platterpus.workers.drive_setup_worker import DriveSetupResult
from platterpus.workers.speed_check_step import SpeedStep

_PACKAGE = Path(__file__).resolve().parents[1] / "src" / "platterpus"
#: Another drive that has the first one's path now (`drive_watch.REPLACED`).
_TOOK_ITS_PLACE = dataclasses.replace(_UNLISTED, device=_PIONEER.device)
#: The other drive's own offset.
_THE_OTHERS: int = 102


class _SetUp:
    """The Set up drive window, open for one drive while another gets selected."""

    def __init__(self, window: Any, rig: _Rig) -> None:
        self.window = window
        self.rig = rig
        window._open_drive_setup(automatic=True)
        self.dialog = window._drive_setup_dialog
        assert self.dialog is not None, "floor: the window opened"

    def facts(self, drive: DriveDescriptor) -> tuple[object, ...]:
        """All that is kept about the drive but when it was last seen."""
        held, self.rig.selected = self.rig.selected, drive
        profile = self.window._drive_profiles.get(
            self.window._fingerprint_for(drive)[0]
        )
        self.rig.selected = held
        if profile is None:
            return ()
        return dataclasses.astuple(dataclasses.replace(profile, last_seen_at=""))


@pytest.fixture
def set_up(
    make_window: Any,  # noqa: F811  # the fixture imported above
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[_SetUp]:
    window = make_window(config=Config(drive_setup_prompted=True))
    rig = _Rig(window, monkeypatch)
    monkeypatch.setattr(
        "platterpus.ui.main_window_drive.read_drive_identity",
        lambda path: (f"SN {path} {rig.selected is _TOOK_ITS_PLACE}", ""),
    )
    for other in (_UNLISTED, _TOOK_ITS_PLACE):
        rig.select(other)
        window._set_read_offset_override(_THE_OTHERS, OffsetSource.MANUAL)
    rig.select(_PIONEER)
    window._set_read_offset_override(667, OffsetSource.ACCURATERIP_LIST)
    monkeypatch.setattr(window._drive_picker, "current_device", lambda: _PIONEER.device)
    made = _SetUp(window, rig)
    yield made
    made.dialog.reject()


def _an_offset_is_typed(of: _SetUp) -> None:
    of.dialog._offset_spin.setValue(48)
    of.dialog._save_offset_button.click()


def _the_check_ended(of: _SetUp) -> None:
    of.window._on_detection_recorded(
        DriveSetupResult(offset=48, can_defeat_cache=True, disc_accuraterip_id="a disc")
    )


def _the_speed_check_ended(of: _SetUp) -> None:
    """A run of that check alone (R457): it found nothing else to save."""
    answer = SpeedAnswer(IGNORES, 17.0, 17.0)
    of.window._on_detection_recorded(
        DriveSetupResult(speed=SpeedStep(SpeedCheckReading(answer)))
    )


def _the_review_ended(of: _SetUp) -> None:
    of.window._on_drive_review_completed(DriveSetupResult(offset=48))


_WRITES = pytest.mark.parametrize(
    "write",
    [_an_offset_is_typed, _the_check_ended, _the_speed_check_ended, _the_review_ended],
)


@_WRITES
def test_with_the_drive_still_selected_it_is_saved(
    set_up: _SetUp, write: Callable[[_SetUp], None]
) -> None:
    before = set_up.facts(_PIONEER)
    write(set_up)
    assert set_up.facts(_PIONEER) != before
    assert NOT_THE_DRIVE_SET_UP not in set_up.dialog._status_label.text()


@_WRITES
@pytest.mark.parametrize("now", [_UNLISTED, _TOOK_ITS_PLACE, None])
def test_with_another_drive_selected_nothing_is_saved_and_the_window_says_so(
    set_up: _SetUp, write: Callable[[_SetUp], None], now: DriveDescriptor | None
) -> None:
    drives = (_PIONEER, _UNLISTED, _TOOK_ITS_PLACE)
    before = [set_up.facts(drive) for drive in drives]
    set_up.rig.selected = now
    write(set_up)
    assert [set_up.facts(drive) for drive in drives] == before
    if now is None and write is not _an_offset_is_typed:
        return  # no drive at all: these two have never had anything to say then
    assert set_up.dialog._status_label.text() == NOT_THE_DRIVE_SET_UP
    assert set_up.dialog._saved_label.text() == "", "it must not say it was applied"


def test_a_refused_offset_is_not_said_to_be_saved(
    set_up: _SetUp, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The window said "Saved read offset" whatever the answer was."""
    with monkeypatch.context() as refusing:
        refusing.setattr(
            set_up.window, "_set_read_offset_override", lambda *_a, **_k: False
        )
        _an_offset_is_typed(set_up)
    assert set_up.dialog._status_label.text() == "⚠ The read offset was not saved."
    _an_offset_is_typed(set_up)
    assert set_up.dialog._status_label.text().startswith("Saved read offset +48")


def test_a_review_still_owed_is_put_off_for_the_drive_it_was_about(
    set_up: _SetUp,
) -> None:
    window = set_up.window
    [its_own] = [window._fingerprint_for(_PIONEER)[0]]
    window._begin_drive_review(("the firmware changed",))
    set_up.rig.select(_UNLISTED)
    window._end_drive_review_window()
    assert window._drive_review_postponed == {its_own}


#: Every caller of a writer, and why its drive is the one the fact is about.
_WRITERS: dict[str, str] = {
    "_ask_and_start_rip": "looked at again after the box, test_one_start.py",
    "_auto_apply_known_offset": "looked up and saved in one go, before its box",
    "_on_manual_offset_saved": "Set up drive: _drive_set_up_is_selected",
    "_on_detection_recorded": "Set up drive: _drive_set_up_is_selected",
    "_keep_speed_answer": "called by _on_detection_recorded, behind the same look (R457)",
    "_set_read_offset_override": "the writer itself",
    "_save_user_setting": "typed and saved in one go, by its own control",
    "_confirm_offset_from_accuraterip": "a rip ended: its drive cannot change under it",
    "_refresh_drive_profile_display": "the drive on screen was seen; no measurement",
}


def test_every_writer_of_a_drives_facts_is_accounted_for() -> None:
    """A new caller has to say how it knows that the drive is still the one."""
    writers = {"_set_read_offset_override", "_record_drive_fact"}
    callers = set()
    for path in sorted((_PACKAGE / "ui").glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.FunctionDef) and any(
                isinstance(inner, ast.Call)
                and isinstance(inner.func, ast.Attribute)
                and inner.func.attr in writers
                for inner in ast.walk(node)
            ):
                callers.add(node.name)
    assert callers == set(_WRITERS)
