"""TASKS R151 with R163: setup keeps ``cd-paranoia -A``'s verdict, and the drive
profile and the EAC-layout log name the probe and when it ran.

R151's decision (the fork answered that both probes agreed in 17 runs, and which
one setup keeps is ours): setup keeps ``cd-paranoia -A``, the probe the cyanrip
backend has always run for the cache verdict. R163: a provenance field beside
``defeat_audio_cache``, which probe and when, per drive.
"""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest
from conftest import stop_window_threads
from PySide6.QtWidgets import QApplication
from test_cache_check_auto import _CacheBackend
from test_ui_main_window import _PIONEER, _PIONEER_FP, _make_window, _pin_pioneer

from platterpus.adapters.cyanrip_backend import CyanripImpl
from platterpus.drive_profile_store import DriveProfileStore
from platterpus.drive_profiles import DriveProfile, OffsetSource
from platterpus.drive_report import cache_defeat_provenance
from platterpus.eac_log_export import render_eac_style_log
from platterpus.parsers.rip_log import RipLog, RippingInfo
from platterpus.workers.drive_setup_worker import DriveSetupResult, DriveSetupWorker


def test_cyanrip_names_cd_paranoia_as_its_cache_probe() -> None:
    assert CyanripImpl(binary_path="cyanrip").cache_analysis_probe() == "cd-paranoia -A"


class _NamedProbeBackend(_CacheBackend):
    def cache_analysis_probe(self) -> str:
        return "cd-paranoia -A"


def test_the_setup_result_names_the_probe_behind_the_verdict(
    qapp: QApplication,
) -> None:
    got: list[DriveSetupResult] = []
    worker = DriveSetupWorker(_NamedProbeBackend(), "/dev/sr0", cache=True)
    worker.finished.connect(got.append)
    worker.run()
    assert got[0].can_defeat_cache is True and got[0].cache_probe == "cd-paranoia -A"


def test_the_provenance_line_says_which_probe_and_when() -> None:
    profile = DriveProfile(
        fingerprint="vm:x",
        vendor="V",
        model="M",
        cache_defeat=True,
        cache_defeat_probe="cd-paranoia -A",
        cache_defeat_at="2026-12-03T02:24:14+00:00",
    )
    assert cache_defeat_provenance(profile) == "cd-paranoia -A on 2026-12-03 02:24 UTC"
    # A verdict saved before the probe was recorded: nothing claimed.
    old = DriveProfile(fingerprint="vm:x", vendor="V", model="M", cache_defeat=True)
    assert cache_defeat_provenance(old) == ""
    assert cache_defeat_provenance(None) == ""


def test_the_provenance_survives_the_store(tmp_path: Path) -> None:
    path = tmp_path / "drive_profiles.json"
    store = DriveProfileStore(path=path)
    store.upsert(
        DriveProfile(
            fingerprint="vm:x",
            vendor="V",
            model="M",
            cache_defeat=False,
            cache_defeat_probe="cd-paranoia -A",
            cache_defeat_at="2026-12-03T02:24:14+00:00",
        )
    )
    store.save()
    loaded = DriveProfileStore.load(path).get("vm:x")
    assert loaded is not None
    assert loaded.cache_defeat_probe == "cd-paranoia -A"
    assert loaded.cache_defeat_at == "2026-12-03T02:24:14+00:00"


def _cache_row(info: RippingInfo) -> str:
    text = render_eac_style_log(RipLog(ripping_info=info))
    return next(
        line for line in text.splitlines() if line.startswith("Defeat audio cache")
    )


def test_the_eac_layout_row_names_the_probe_and_when() -> None:
    row = _cache_row(
        RippingInfo(
            defeat_audio_cache=True,
            defeat_audio_cache_source="cd-paranoia -A on 2026-12-03 02:24 UTC",
        )
    )
    assert row == (
        "Defeat audio cache      : Yes  (measured for this drive with cd-paranoia -A "
        "on 2026-12-03 02:24 UTC, not asserted from the ripper's log)"
    )


def test_the_eac_layout_row_keeps_its_old_words_without_a_recorded_time() -> None:
    row = _cache_row(RippingInfo(defeat_audio_cache=True))
    assert row == (
        "Defeat audio cache      : Yes  (measured for this drive with cd-paranoia -A, "
        "not asserted from the ripper's log)"
    )


@pytest.fixture()
def window(qapp: QApplication, monkeypatch: pytest.MonkeyPatch) -> Generator[Any]:
    made = _make_window(qapp)
    _pin_pioneer(made, monkeypatch)
    yield made
    stop_window_threads(made)
    made.deleteLater()


def test_the_window_saves_the_probe_and_time_and_the_log_carries_them(
    window: Any,
) -> None:
    window._on_detection_recorded(
        DriveSetupResult(can_defeat_cache=True, cache_probe="cd-paranoia -A")
    )
    profile = window._drive_profiles.get(_PIONEER_FP)
    assert profile is not None and profile.cache_defeat is True
    assert profile.cache_defeat_probe == "cd-paranoia -A"
    assert profile.cache_defeat_at.startswith("20"), "no time was saved"
    # A later sighting of the drive keeps both.
    window._record_drive_fact(_PIONEER)
    kept = window._drive_profiles.get(_PIONEER_FP)
    assert kept is not None and kept.cache_defeat_at == profile.cache_defeat_at

    rip_log = window._inject_measured_cache_defeat(RipLog(ripping_info=RippingInfo()))
    source = rip_log.ripping_info.defeat_audio_cache_source
    assert source.startswith("cd-paranoia -A on ") and source.endswith(" UTC")


def test_a_new_verdict_replaces_the_probe_and_time(window: Any) -> None:
    window._record_drive_fact(
        _PIONEER,
        source=OffsetSource.OFFSET_FIND,
        cache_defeat=True,
        cache_probe="old probe",
    )
    window._record_drive_fact(
        _PIONEER,
        source=OffsetSource.OFFSET_FIND,
        cache_defeat=False,
        cache_probe="cd-paranoia -A",
    )
    profile = window._drive_profiles.get(_PIONEER_FP)
    assert profile is not None and profile.cache_defeat is False
    assert profile.cache_defeat_probe == "cd-paranoia -A"
