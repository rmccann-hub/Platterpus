# SPDX-License-Identifier: GPL-3.0-only
"""Which rips send `--overwrite-existing`, and that every app rip asks for `--lock-tray`.

Our round 44 lap 4 S10: from `.37`, a rip that would overwrite a file refuses at
exit 64 unless told `--overwrite-existing` (the fork's lap 3 S33, lap 5 S6). We
send it ONLY where we know the files are ours to replace:

* the person's (or a script's) Replace in the overwrite guard
  (`test_ui_main_window.py` holds the guard's answers);
* our own re-read of a rip we started: a ladder retry into the folder its first
  pass wrote, the securing pass and the verified-read chase.

Every other route sends nothing, so `.37`'s refusal stays the backstop. Each
through the real argv builder's build gate: `.35`, FORK_PIN, never gets it.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication
from test_rip_worker import (
    _FakeBackend,
    _FakeHandle,
    _params,
    _per_pass_backend,
    _stock_log,
)
from test_rip_worker_verified_read import _run, _securing_pass

from platterpus.adapters.cyanrip_backend import CyanripImpl
from platterpus.adapters.drive_flags_args import (
    LOCK_TRAY_FLAG,
    OVERWRITE_EXISTING_FLAG,
    overwrite_on_album_pass,
)
from platterpus.workers.rip_worker import RipWorker

_TAG_35 = "platterpus-fork-g1280aa4"
_TAG_36 = "platterpus-fork-ged95bf2"
_TAG_37 = "platterpus-fork-ga815ed3"


def _argv(tag: str, **options: object) -> list[str]:
    return CyanripImpl(binary_path="cyanrip")._build_rip_argv(
        "/dev/sr0",
        unknown=False,
        cover_art="",
        max_retries=5,
        read_offset_override=667,
        ripper_build_tag=tag,
        **options,  # type: ignore[arg-type]  # keyword options of the builder, typed there
    )


# --- the decision for the album pass -------------------------------------------


def test_the_first_album_pass_replaces_only_with_consent() -> None:
    assert overwrite_on_album_pass(consented=True, attempt=1) is True
    assert overwrite_on_album_pass(consented=False, attempt=1) is False


@pytest.mark.parametrize("attempt", [2, 3])
def test_a_ladder_retry_is_our_own_re_read(attempt: int) -> None:
    assert overwrite_on_album_pass(consented=False, attempt=attempt) is True


@pytest.mark.parametrize("attempt", [0, -1, True, "2"])
def test_a_nonsense_attempt_gives_no_consent(attempt: object) -> None:
    assert overwrite_on_album_pass(consented=False, attempt=attempt) is False  # type: ignore[arg-type]  # the refusal under test


# --- the worker -----------------------------------------------------------------


@pytest.mark.parametrize("consented", [True, False])
def test_the_album_pass_carries_the_persons_answer(
    qapp: QApplication, tmp_path: Path, consented: bool
) -> None:
    backend = _FakeBackend(handle=_FakeHandle(lines=[], exit_code=0))
    worker = RipWorker(backend, _params(tmp_path, overwrite_existing=consented))
    worker.start_rip()
    assert len(backend.rip_calls) == 1, "floor: one album pass"
    assert backend.rip_calls[0]["overwrite_existing"] is consented
    assert backend.rip_calls[0]["lock_tray"] is True


def test_a_ladder_retry_into_the_same_folder_replaces_its_own_first_pass(
    qapp: QApplication, tmp_path: Path
) -> None:
    """No Replace was given (a first rip), but the retry reads into the folder
    the first pass filled; without the flag `.37` would refuse the retry."""
    backend = _per_pass_backend(
        tmp_path, [(_stock_log(errors=3), 1), (_stock_log(errors=0), 0)]
    )
    worker = RipWorker(
        backend, _params(tmp_path, read_speed_mode="auto_ladder", disc_track_total=1)
    )
    worker.start_rip()
    assert len(backend.rip_calls) == 2, "floor: the ladder retried once"
    assert [c["overwrite_existing"] for c in backend.rip_calls] == [False, True]
    assert {c["output_dir"] for c in backend.rip_calls} == {tmp_path}
    assert all(c["lock_tray"] is True for c in backend.rip_calls)


def test_the_securing_pass_and_the_chase_are_our_own_re_reads(
    qapp: QApplication, tmp_path: Path
) -> None:
    """Dynamic mode: album pass (no consent asked), securing pass, one chase read.
    Each re-read writes into a fresh folder of ours, so the flag replaces only
    what we wrote; every call asks for the tray lock."""
    _worker, backend = _run(
        tmp_path,
        _securing_pass(("C96464AB", "4065BECC"), "4065BECC"),
        [("C96464AB", 200, 0)],
    )
    assert len(backend.rip_calls) == 3, "floor: album, securing, one chase read"
    assert [c["overwrite_existing"] for c in backend.rip_calls] == [False, True, True]
    assert all(c["lock_tray"] is True for c in backend.rip_calls)
    for call in backend.rip_calls[1:]:
        assert call["output_dir"] != tmp_path, "a re-read writes into our own folder"


# --- the argv: through the chokepoint, gated by the build ------------------------


@pytest.mark.parametrize("tag", [_TAG_36, _TAG_37, _TAG_37 + "-dirty"])
def test_consent_reaches_a_build_that_lists_it(tag: str) -> None:
    argv = _argv(tag, overwrite_existing=True)
    assert argv.count(OVERWRITE_EXISTING_FLAG) == 1
    assert "-N" in argv  # the metadata guard holds beside it


@pytest.mark.parametrize("tag", [_TAG_35, "release", "", "platterpus-fork-g0000000"])
def test_a_build_that_does_not_list_it_never_gets_it(tag: str) -> None:
    assert OVERWRITE_EXISTING_FLAG not in _argv(tag, overwrite_existing=True)


def test_no_consent_sends_nothing_even_to_37() -> None:
    assert OVERWRITE_EXISTING_FLAG not in _argv(_TAG_37)
    assert OVERWRITE_EXISTING_FLAG not in _argv(_TAG_37, overwrite_existing=False)


def test_the_real_rip_spawns_both_words_for_37(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Read off the spawned child's own argv (`Popen.args`), not off the builder."""
    binary = tmp_path / "cyanrip"
    binary.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    binary.chmod(0o755)
    impl = CyanripImpl(binary_path=str(binary))
    monkeypatch.setattr(
        impl,
        "version",
        lambda: "cyanrip 0.9.4-rc3+platterpus.37 (platterpus-fork-ga815ed3)",
    )
    handle = impl.rip(
        drive="/dev/sr0",
        release_id="",
        output_dir=tmp_path / "out",
        track_template="%t - %n",
        disc_template="",
        overwrite_existing=True,
        lock_tray=True,
    )
    list(handle.log_lines())
    handle.wait(timeout=10)
    argv = list(handle.argv)
    assert OVERWRITE_EXISTING_FLAG in argv and LOCK_TRAY_FLAG in argv


@pytest.mark.parametrize(
    ("tag", "sent"),
    [(_TAG_37, True), (_TAG_36, False), (_TAG_35, False), ("", False)],
)
def test_the_tray_lock_reaches_only_37(tag: str, sent: bool) -> None:
    """R223 on every app rip, but only to a build whose contract lists it."""
    assert (LOCK_TRAY_FLAG in _argv(tag, lock_tray=True)) is sent
    assert LOCK_TRAY_FLAG not in _argv(tag)


@pytest.mark.parametrize("tag", [_TAG_37, _TAG_36, _TAG_35, ""])
def test_no_app_rip_argv_carries_read_c2(tag: str) -> None:
    """`--read-c2` is the drive scripts' alone (our lap 2 S19): every option on,
    to every build, and the app rip's argv still has none."""
    argv = _argv(
        tag,
        overwrite_existing=True,
        lock_tray=True,
        secure_rerip_matches=2,
        reread_until_accuraterip=2,
    )
    assert "--read-c2" not in argv
    assert "-Z" in argv, "floor: the options were applied"
