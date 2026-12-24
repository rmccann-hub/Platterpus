"""Whether the drive is still there (TASKS R418, R419): the Qt-free half.

`drive_presence` asks the kernel; `drive_watch` decides what the answers mean.
The stand-in for the kernel is a directory tree shaped like `/sys/block` and
`/dev`, read by the product's own code: nothing here fakes an answer.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from platterpus import drive_presence, drive_watch
from platterpus.drive_presence import (
    GONE,
    NOT_DETERMINED,
    PRESENT,
    DriveLook,
    DrivePresence,
    KnownDrive,
    read_presence,
    take_look,
)
from platterpus.drive_profiles import compute_fingerprint
from platterpus.drive_watch import (
    ABSENCE_CONFIRM_S,
    BACK,
    LOST,
    MOVED,
    NO_NEWS,
    REPLACED,
    DriveWatch,
)
from platterpus.parsers.drive_list import DriveDescriptor

# --- Asking the kernel --------------------------------------------------------


@pytest.fixture
def kernel(tmp_path: Path) -> tuple[Path, Path]:
    """A `/dev` and a `/sys/block` with one drive, `sr0`, running."""
    dev, block = tmp_path / "dev", tmp_path / "block"
    dev.mkdir()
    (block / "sr0" / "device").mkdir(parents=True)
    (dev / "sr0").touch()
    (block / "sr0" / "device" / "state").write_text("running\n")
    return dev, block


def test_a_running_drive_is_present(kernel: tuple[Path, Path]) -> None:
    dev, block = kernel
    assert read_presence(str(dev / "sr0"), block).state == PRESENT


def test_a_missing_node_is_gone(kernel: tuple[Path, Path]) -> None:
    dev, block = kernel
    (dev / "sr0").unlink()
    answer = read_presence(str(dev / "sr0"), block)
    assert answer.state == GONE
    assert "does not exist" in answer.reason


def test_a_drive_linux_no_longer_lists_is_gone(kernel: tuple[Path, Path]) -> None:
    """The node can outlive the drive (a program still holds it open)."""
    dev, block = kernel
    (block / "sr0" / "device" / "state").unlink()
    (block / "sr0" / "device").rmdir()
    (block / "sr0").rmdir()
    assert read_presence(str(dev / "sr0"), block).state == GONE


@pytest.mark.parametrize("state", ["offline", "transport-offline", "cancel", "deleted"])
def test_the_states_linux_uses_for_a_drive_it_gave_up_on(
    kernel: tuple[Path, Path], state: str
) -> None:
    dev, block = kernel
    (block / "sr0" / "device" / "state").write_text(state + "\n")
    answer = read_presence(str(dev / "sr0"), block)
    assert answer.state == GONE
    assert state in answer.reason


@pytest.mark.parametrize(
    "state", ["created", "running", "quiesce", "blocked", "created-blocked", "", "new"]
)
def test_every_other_state_is_a_drive_that_is_there(
    kernel: tuple[Path, Path], state: str
) -> None:
    """`blocked` above all: it is what a drive reads WHILE its link recovers. A
    word this module does not know is not the kernel saying the drive has gone."""
    dev, block = kernel
    (block / "sr0" / "device" / "state").write_text(state + "\n")
    assert read_presence(str(dev / "sr0"), block).state == PRESENT


def test_a_busy_drive_is_present_and_is_never_opened(
    kernel: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """**Busy is not gone.** Every open of the node fails here as it does while a
    rip holds the drive, and the answer is PRESENT without having tried one."""
    dev, block = kernel
    real_open = os.open

    def refusing(path: object, *args: int, **kwargs: int) -> int:
        assert str(path) != str(dev / "sr0"), "the drive was opened to ask about it"
        return real_open(path, *args, **kwargs)  # type: ignore[arg-type]  # as os.open

    monkeypatch.setattr(os, "open", refusing)
    (dev / "sr0").chmod(0)  # nor may a permission failure read as gone
    assert read_presence(str(dev / "sr0"), block).state == PRESENT


def test_a_link_to_the_drive_is_asked_about_the_drive(
    kernel: tuple[Path, Path],
) -> None:
    dev, block = kernel
    (dev / "cdrom").symlink_to(dev / "sr0")
    assert read_presence(str(dev / "cdrom"), block).state == PRESENT


def test_no_sysfs_is_not_determined_never_gone(kernel: tuple[Path, Path]) -> None:
    dev, block = kernel
    assert read_presence(str(dev / "sr0"), block / "nowhere").state == NOT_DETERMINED
    assert read_presence("", block).state == NOT_DETERMINED


@given(device=st.text(max_size=60), state=st.binary(max_size=60))
def test_asking_never_raises(
    tmp_path_factory: pytest.TempPathFactory, device: str, state: bytes
) -> None:
    root = tmp_path_factory.mktemp("k")
    (root / "sr0" / "device").mkdir(parents=True)
    (root / "sr0" / "device" / "state").write_bytes(state)
    answer = read_presence(device, root)
    assert answer.state in {PRESENT, GONE, NOT_DETERMINED}
    assert answer.reason


# --- Who a drive is -----------------------------------------------------------

_PIONEER = DriveDescriptor("/dev/sr0", "PIONEER", "BD-RW   BDR-209D", "1.51")
_LG = DriveDescriptor("/dev/sr1", "HL-DT-ST", "BD-RE BU40N", "1.00")


def test_a_drive_is_known_by_its_profile_key() -> None:
    """The same key the drive profiles use, never the device name."""
    known = drive_presence.identify(_PIONEER)
    assert known.fingerprint == compute_fingerprint("PIONEER", "BD-RW   BDR-209D")
    assert known.label == "PIONEER BD-RW BDR-209D (/dev/sr0)"


def test_a_nameless_drive_has_no_key() -> None:
    assert (
        drive_presence.identify(DriveDescriptor("/dev/sr0", "", "", "")).fingerprint
        == ""
    )


def test_a_look_survives_a_listing_and_a_probe_that_fail() -> None:
    def broken(*_: object) -> list[DriveDescriptor]:
        raise OSError("no such thing")

    look = take_look("/dev/sr0", broken, broken)  # type: ignore[arg-type]  # both raise
    assert look.presence.state == NOT_DETERMINED
    assert look.drives == ()


# --- What the looks mean ------------------------------------------------------


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def _drive(device: str, key: str = "vm:pioneer") -> KnownDrive:
    return KnownDrive(device, "PIONEER BD-RW BDR-209D", key)


def _look(state: str, *drives: KnownDrive, device: str = "/dev/sr0") -> DriveLook:
    return DriveLook(device, DrivePresence(state, "as the test says"), (), drives)


def _watch(*others: KnownDrive, state: str = PRESENT) -> tuple[DriveWatch, _Clock]:
    clock = _Clock()
    watch = DriveWatch(clock)
    watch.select(_drive("/dev/sr0"), state, [_drive("/dev/sr0"), *others])
    return watch, clock


def _lose(watch: DriveWatch, clock: _Clock, *still_listed: KnownDrive) -> list[str]:
    """Look every 2.5 s, as the window does, until past the threshold."""
    kinds = []
    for _ in range(6):
        kinds.append(watch.observe(_look(GONE, *still_listed)).kind)
        clock.now += 2.5
    return kinds


def test_one_missed_look_says_nothing() -> None:
    watch, clock = _watch()
    assert watch.observe(_look(GONE)).kind == NO_NEWS
    assert watch.absent and not watch.lost
    clock.now += 2.5
    news = watch.observe(_look(PRESENT, _drive("/dev/sr0")))
    assert (news.kind, news.was_said) == (BACK, False)
    assert not watch.absent
    # And a drive that was never away is no news at all.
    assert watch.observe(_look(PRESENT, _drive("/dev/sr0"))).kind == NO_NEWS


def test_a_drive_that_stays_gone_is_said_once_at_the_threshold() -> None:
    watch, clock = _watch()
    # Looks at 0, 2.5, 5, 7.5, 10, 12.5 s: the fifth is the first at 10 s.
    assert ABSENCE_CONFIRM_S == 10.0
    assert _lose(watch, clock) == [NO_NEWS] * 4 + [LOST, NO_NEWS]


def test_two_looks_across_a_long_pause_are_not_an_absence() -> None:
    """The poll does not run during a rip: a blip before it and one after."""
    watch, clock = _watch()
    watch.observe(_look(GONE))
    clock.now += 3000.0
    assert watch.observe(_look(GONE)).kind == NO_NEWS


def test_not_determined_neither_starts_nor_ends_an_absence() -> None:
    watch, clock = _watch()
    for _ in range(10):
        assert watch.observe(_look(NOT_DETERMINED)).kind == NO_NEWS
        clock.now += 2.5
    assert not watch.absent
    _lose(watch, clock)
    assert watch.observe(_look(NOT_DETERMINED)).kind == NO_NEWS
    assert watch.lost


@pytest.mark.parametrize("state", [GONE, NOT_DETERMINED])
def test_a_drive_never_seen_can_never_be_gone(state: str) -> None:
    watch, clock = _watch(state=state)
    assert _lose(watch, clock) == [NO_NEWS] * 6
    assert not watch.has_seen("/dev/sr0")


def test_a_lost_drive_that_answers_again_is_back() -> None:
    watch, clock = _watch()
    _lose(watch, clock)
    news = watch.observe(_look(PRESENT, _drive("/dev/sr0")))
    assert (news.kind, news.was_said) == (BACK, True)
    assert news.gone_s == 15.0
    assert not watch.absent


def test_the_same_drive_under_a_new_name_is_followed_at_once() -> None:
    watch, clock = _watch()
    watch.observe(_look(GONE))
    clock.now += 2.5
    news = watch.observe(_look(GONE, _drive("/dev/sr1")))
    assert news.kind == MOVED
    assert news.drive is not None and news.drive.device == "/dev/sr1"
    assert watch.known == news.drive and watch.has_seen("/dev/sr1")


def test_a_lookalike_that_was_already_there_is_never_followed() -> None:
    """Two drives of one model, no serials: the one that stayed did not leave."""
    twin = _drive("/dev/sr1")
    watch, clock = _watch(twin)
    assert _lose(watch, clock, twin)[4] == LOST
    # The lost one comes back under a third name, and that one IS followed.
    news = watch.observe(_look(GONE, twin, _drive("/dev/sr2")))
    assert news.kind == MOVED
    assert news.drive is not None and news.drive.device == "/dev/sr2"


def test_two_newcomers_with_its_key_are_not_guessed_between() -> None:
    watch, clock = _watch()
    both = (_drive("/dev/sr1"), _drive("/dev/sr2"))
    assert MOVED not in _lose(watch, clock, *both)


def test_a_different_model_is_not_followed() -> None:
    other = _drive("/dev/sr1", key="vm:hl-dt-st")
    watch, clock = _watch(other)
    assert MOVED not in _lose(watch, clock, other)
    # And its old place is no bar to the lost drive coming back there.
    assert watch.observe(_look(GONE, _drive("/dev/sr1"))).kind == MOVED


def test_a_drive_without_a_key_is_not_followed() -> None:
    clock = _Clock()
    watch = DriveWatch(clock)
    watch.select(_drive("/dev/sr0", key=""), PRESENT, [])
    assert MOVED not in _lose(watch, clock, _drive("/dev/sr1", key=""))


def test_another_drive_at_the_old_name_is_not_the_lost_one_back() -> None:
    watch, clock = _watch()
    _lose(watch, clock)
    stranger = _drive("/dev/sr0", key="vm:hl-dt-st")
    news = watch.observe(_look(PRESENT, stranger))
    assert news.kind == REPLACED and news.drive == stranger


def test_two_drives_that_swapped_names_are_told_apart() -> None:
    watch, clock = _watch(_drive("/dev/sr1", key="vm:hl-dt-st"))
    _lose(watch, clock)
    news = watch.observe(
        _look(PRESENT, _drive("/dev/sr0", key="vm:hl-dt-st"), _drive("/dev/sr1"))
    )
    assert news.kind == MOVED
    assert news.drive is not None and news.drive.device == "/dev/sr1"


def test_a_rescan_of_a_lost_drive_changes_nothing() -> None:
    """Its key was read while it was there; sysfs has no serial for it now."""
    clock = _Clock()
    watch = DriveWatch(clock)
    watch.select(_drive("/dev/sr0", key="sn:ABC123"), PRESENT, [])
    # Asked for again before any look noticed, and once more when lost.
    watch.select(_drive("/dev/sr0", key="vm:pioneer"), GONE, [])
    assert _lose(watch, clock)[4] == LOST
    watch.select(_drive("/dev/sr0", key="vm:pioneer"), GONE, [])
    assert watch.lost
    news = watch.observe(_look(GONE, _drive("/dev/sr1", key="sn:ABC123")))
    assert news.kind == MOVED


def test_choosing_another_drive_forgets_the_lost_one() -> None:
    watch, clock = _watch()
    _lose(watch, clock)
    watch.select(_drive("/dev/sr1", key="vm:hl-dt-st"), PRESENT, [])
    assert not watch.absent
    # A look at the old drive that was still on its way is no news.
    assert watch.observe(_look(GONE)).kind == NO_NEWS
    assert not watch.absent


def test_the_threshold_is_the_kernels_own_spin_up_allowance() -> None:
    """Changing it is a decision: the reason is beside the constant."""
    assert drive_watch.ABSENCE_MIN_LOOKS * 2.5 < ABSENCE_CONFIRM_S
