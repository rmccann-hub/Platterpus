"""Several output formats in one rip (TASKS R216): ``extra_formats.py`` and its wiring.

What is held here: which formats a setting asks for (the Output format's own
left out, never two copies); each one made through the one transcode adapter and
checked against its master the way the Output format's copy is; a failure in one
format named in its own line and in the report's ``issues``; the plan carrying
the formats to the post-rip step (so a CTDB repair re-makes them); the free-space
floor counting them; and the Settings row. Audio is generated here or stubbed,
never a recording (Critical rule #8).
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from platterpus import cue_emphasis, derived_extras, disk_space, extra_formats
from platterpus.adapters import transcode
from platterpus.adapters.tool_run import ToolRun
from platterpus.derived_extras_blocks import extra_format_findings

_HAVE_FFMPEG = shutil.which("ffmpeg") is not None


def _masters(folder: Path, count: int = 2) -> list[Path]:
    paths = []
    for number in range(1, count + 1):
        path = folder / f"{number:02d} - Track.flac"
        path.write_bytes(b"FLAC master")
        paths.append(path)
    return paths


def _writing_runner(seen: list[list[str]]) -> transcode.Runner:
    """A stand-in ffmpeg that writes the temp it is asked for."""

    def run(argv: list[str]) -> ToolRun:
        seen.append(argv)
        Path(argv[-1]).write_bytes(b"encoded")
        return ToolRun.of(0)

    return run


# --- Which formats ------------------------------------------------------------


def test_the_order_is_the_transcode_adapters_formats_all_of_them() -> None:
    assert set(extra_formats.FORMAT_ORDER) == transcode.SUPPORTED_FORMATS
    assert len(extra_formats.FORMAT_ORDER) == len(transcode.SUPPORTED_FORMATS)
    assert set(extra_formats.FORMAT_NAMES) == transcode.SUPPORTED_FORMATS


def test_the_output_format_is_never_made_twice_and_order_is_fixed() -> None:
    assert extra_formats.formats_to_make("flac", "") == ()
    assert extra_formats.formats_to_make("flac", "opus,alac") == ("alac", "opus")
    # The Output format's own copy is its step's; here it is left out.
    assert extra_formats.formats_to_make("mp3", "mp3, opus") == ("opus",)
    # A name the validator would refuse is never guessed at.
    assert extra_formats.formats_to_make("flac", "ape,flac,opus") == ("opus",)
    assert extra_formats.formats_to_make("flac", "aac,opus") == ("opus", "aac")
    assert extra_formats.join_format_list(["opus", "wavpack"]) == "wavpack,opus"
    assert extra_formats.split_format_list(" opus , alac ") == ["opus", "alac"]


# --- Made and checked -----------------------------------------------------------


def test_each_format_is_made_from_the_masters_and_checked(tmp_path: Path) -> None:
    masters = _masters(tmp_path)
    seen: list[list[str]] = []
    # Lossless copies must decode to their master's PCM; the stand-in decoder
    # says each copy decodes to the same digest as the file it was made from.
    digests = {p: "pcm" for p in masters}

    def hasher(path: Path) -> str | None:
        return digests.get(path, "pcm" if path.exists() else None)

    results = extra_formats.make_extra_formats(
        ("alac", "opus"), masters, runner=_writing_runner(seen), hasher=hasher
    )

    assert [r.fmt for r in results] == ["alac", "opus"]
    assert all(r.ok for r in results), [r.sentence() for r in results]
    for master in masters:  # every master got both copies; the FLAC is untouched
        assert master.with_suffix(".m4a").read_bytes() == b"encoded"
        assert master.with_suffix(".opus").read_bytes() == b"encoded"
        assert master.read_bytes() == b"FLAC master"
    alac, opus = results
    assert alac.verify is not None and alac.verify.lossless
    assert opus.verify is not None and not opus.verify.lossless
    assert alac.verify.expected == 2 and alac.verify.checked == 2
    assert alac.sentence().startswith("✓ Also made ALAC: 2 file(s)")
    assert "sample for sample" in alac.sentence()
    assert "decoded whole" in opus.sentence()
    encodes = [argv for argv in seen if "-c:a" in argv]
    assert len(encodes) == 4  # two formats, two masters, one encode each


def test_a_lossless_copy_that_differs_is_an_error_naming_its_format(
    tmp_path: Path,
) -> None:
    masters = _masters(tmp_path, 1)

    def hasher(path: Path) -> str | None:
        return "master" if path.suffix == ".flac" else "different"

    (result,) = extra_formats.make_extra_formats(
        ("aiff",), masters, runner=_writing_runner([]), hasher=hasher
    )
    assert not result.ok and result.sentence().startswith("⚠ Also made AIFF")
    block = derived_extras.ExtrasResult(formats=(result,)).to_json()
    findings = extra_format_findings(block)
    assert ("error", "derived_mismatch") in [(s, c) for s, c, _m in findings]
    assert any("aiff" in message for _s, _c, message in findings)


def test_a_failed_encode_is_reported_and_an_old_file_is_not_checked_as_new(
    tmp_path: Path,
) -> None:
    """The copy beside a master whose encode failed this time may be an earlier
    rip's: it must not be checked and counted as this rip's."""
    masters = _masters(tmp_path, 1)
    masters[0].with_suffix(".ogg").write_bytes(b"left by an earlier rip")
    checked: list[Path] = []

    def hasher(path: Path) -> str | None:
        checked.append(path)
        return "x"

    (result,) = extra_formats.make_extra_formats(
        ("vorbis",),
        masters,
        runner=lambda argv: ToolRun.of(1, argv=tuple(argv)),
        hasher=hasher,
    )
    assert result.verify is None and checked == []
    assert not result.ok and "no file was written" in result.sentence()
    findings = extra_format_findings(
        derived_extras.ExtrasResult(formats=(result,)).to_json()
    )
    assert [c for _s, c, _m in findings] == ["transcode_failed"]


def test_no_ffmpeg_says_so_and_checks_nothing(tmp_path: Path) -> None:
    (result,) = extra_formats.make_extra_formats(
        ("opus",),
        _masters(tmp_path, 1),
        runner=lambda argv: ToolRun.failed_to_run("ffmpeg not found", tuple(argv)),
    )
    assert not result.transcode.ran and result.verify is None
    assert "not made" in result.sentence()


# --- The plan, the step and the report -----------------------------------------


def test_the_plan_carries_the_formats_and_the_mp3_quality() -> None:
    config = SimpleNamespace(
        disc_image="off",
        deemphasised_copy=False,
        hdcd_check_after_rip=False,
        output_format="mp3",
        extra_output_formats="opus,mp3,alac",
        mp3_vbr_quality=3,
    )
    plan = derived_extras.plan_from_config(config, cue_emphasis.KEPT)
    assert plan.formats == ("alac", "opus") and plan.mp3_vbr_quality == 3
    assert plan.any  # formats alone are enough to run the step


def test_the_step_makes_them_and_the_report_carries_one_row_each(
    tmp_path: Path,
) -> None:
    from platterpus.parsers.rip_log import RipLog
    from platterpus.rip_report import build_report

    masters = _masters(tmp_path, 1)
    plan = derived_extras.ExtrasPlan(
        hdcd=False, deemphasised_copy=False, formats=("wavpack",)
    )
    result = derived_extras.run_extras(
        plan, masters, None, None, runner=_writing_runner([])
    )
    assert [f.fmt for f in result.formats] == ["wavpack"]
    assert any("WavPack" in line for line in result.lines())
    report = build_report(RipLog(), derived_extras_result=result)
    (row,) = report["derived_extras"]["formats"]
    assert row["format"] == "wavpack" and row["extension"] == "wv"
    assert row["transcoded"] == 1 and row["lossless"] is True
    assert row["encoder_argv"] and "wavpack" in row["encoder_argv"]
    assert build_report(RipLog())["derived_extras"] is None


def test_a_failed_extra_format_reaches_the_reports_issues() -> None:
    from platterpus.parsers.rip_log import RipLog
    from platterpus.rip_report import build_report

    failed = extra_formats.ExtraFormatResult(
        "opus", transcode.TranscodeResult(error="ffmpeg not found — cannot")
    )
    report = build_report(
        RipLog(), derived_extras_result=derived_extras.ExtrasResult(formats=(failed,))
    )
    codes = [(i["code"], i["message"]) for i in report["issues"]]
    assert any(code == "transcode_failed" and "opus" in msg for code, msg in codes)


# --- Disk space -----------------------------------------------------------------


def test_the_free_space_floor_counts_every_format_made() -> None:
    hour = 3600.0
    one = disk_space.bytes_needed(hour, "mp3")
    two = disk_space.bytes_needed(hour, "mp3", ("aiff",))
    assert one is not None and two is not None and two > one
    # The Output format named again is counted once.
    assert disk_space.bytes_needed(hour, "mp3", ("mp3",)) == one
    check = disk_space.check(10, 10**12, Path("/x"), "mp3", ("opus",))
    assert "FLAC + mp3 + opus" in check.message


# --- Settings --------------------------------------------------------------------


def test_the_settings_row_round_trips_and_greys_out_the_output_format(
    qapp: object,
) -> None:
    from platterpus.config import Config
    from platterpus.ui.settings_dialog import SettingsDialog

    dialog = SettingsDialog(Config(output_format="mp3", extra_output_formats="opus"))
    ticks = dialog._extra_formats_ticks
    assert ticks.checks["opus"].isChecked() and not ticks.checks["mp3"].isEnabled()
    assert dialog.to_config().extra_output_formats == "opus"
    ticks.checks["alac"].setChecked(True)
    assert dialog.to_config().extra_output_formats == "alac,opus"
    # What ALAC and Opus cannot keep is said under the boxes, in PlainText.
    warning = dialog._extra_formats_warning_label
    assert transcode.FORMAT_LOSSES["alac"] in warning.text()
    assert transcode.FORMAT_LOSSES["opus"] in warning.text()
    # MP3 quality is live while MP3 is made, as Output format or as an extra.
    dialog._format_combo.setCurrentIndex(dialog._format_combo.findData("flac"))
    assert ticks.checks["mp3"].isEnabled()
    assert not dialog._mp3_quality_spin.isEnabled()
    ticks.checks["mp3"].setChecked(True)
    assert dialog._mp3_quality_spin.isEnabled()
    dialog.restore_defaults()
    assert dialog.to_config().extra_output_formats == ""
    # No box carries a keyboard mnemonic (accessibility rule 2).
    assert all("&" not in box.text() for box in ticks.checks.values())


@pytest.mark.skipif(not _HAVE_FFMPEG, reason="needs ffmpeg")
def test_real_ffmpeg_makes_two_formats_and_proves_each(tmp_path: Path) -> None:
    """The shipped argv and the shipped decoder, end to end on generated audio."""
    master = tmp_path / "01 - Tone.flac"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
         "sine=frequency=330:duration=1", "-ac", "2", "-ar", "44100",
         "-sample_fmt", "s16", "-metadata", "TITLE=Tone", str(master)],
        check=True,
    )  # fmt: skip
    results = extra_formats.make_extra_formats(("aiff", "vorbis"), [master])
    assert all(r.ok for r in results), [r.sentence() for r in results]
    assert master.with_suffix(".aiff").is_file()
    assert master.with_suffix(".ogg").is_file()


# --- Opus bitrate and Vorbis quality (the owner's "Do all" of 2026-12-05) -------


def test_the_plan_carries_opus_and_vorbis_settings_to_the_encode(
    tmp_path: Path,
) -> None:
    config = SimpleNamespace(
        disc_image="off",
        deemphasised_copy=False,
        hdcd_check_after_rip=False,
        output_format="flac",
        extra_output_formats="opus,vorbis",
        mp3_vbr_quality=0,
        opus_bitrate_kbps=96,
        vorbis_quality=4,
    )
    plan = derived_extras.plan_from_config(config, cue_emphasis.KEPT)
    assert (plan.opus_bitrate_kbps, plan.vorbis_quality) == (96, 4)
    seen: list[list[str]] = []
    derived_extras.run_extras(
        plan, _masters(tmp_path, 1), None, None, runner=_writing_runner(seen)
    )
    opus = next(a for a in seen if "libopus" in a)
    vorbis = next(a for a in seen if "libvorbis" in a)
    assert opus[opus.index("-b:a") + 1] == "96k"
    assert vorbis[vorbis.index("-q:a") + 1] == "4"


def test_the_opus_and_vorbis_knobs_are_live_only_while_made(qapp: object) -> None:
    from platterpus.config import Config
    from platterpus.ui.settings_dialog import SettingsDialog

    dialog = SettingsDialog(Config(opus_bitrate_kbps=128, vorbis_quality=5))
    assert not dialog._opus_bitrate_spin.isEnabled()
    assert not dialog._vorbis_quality_spin.isEnabled()
    dialog._format_combo.setCurrentIndex(dialog._format_combo.findData("opus"))
    assert dialog._opus_bitrate_spin.isEnabled()
    dialog._extra_formats_ticks.checks["vorbis"].setChecked(True)
    assert dialog._vorbis_quality_spin.isEnabled()
    config = dialog.to_config()
    assert (config.opus_bitrate_kbps, config.vorbis_quality) == (128, 5)
    # The spin boxes hold the validator's (and the adapter's) range, no wider.
    assert dialog._opus_bitrate_spin.minimum() == transcode.OPUS_BITRATE_KBPS_MIN
    assert dialog._opus_bitrate_spin.maximum() == transcode.OPUS_BITRATE_KBPS_MAX
    assert dialog._vorbis_quality_spin.maximum() == transcode.VORBIS_QUALITY_MAX


def test_an_extra_opus_rows_replaygain_reaches_the_report(tmp_path: Path) -> None:
    (result,) = extra_formats.make_extra_formats(
        ("opus",), _masters(tmp_path, 1), runner=_writing_runner([])
    )
    row = result.to_json()
    assert row["replaygain"] is not None
    assert row["replaygain"]["container"] == "opus"
    assert row["replaygain"]["tag_set"] == "R128_*"


# --- AAC (TASKS R318) ----------------------------------------------------------


def test_the_plan_carries_the_aac_bitrate_and_refuses_a_second_m4a(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """AAC's bitrate reaches the encode through the plan; an Also make AAC
    beside an ALAC Output format is left out of the plan, logged, never made."""
    config = SimpleNamespace(
        disc_image="off",
        deemphasised_copy=False,
        hdcd_check_after_rip=False,
        output_format="flac",
        extra_output_formats="aac",
        mp3_vbr_quality=0,
        aac_bitrate_kbps=160,
    )
    plan = derived_extras.plan_from_config(config, cue_emphasis.KEPT)
    assert plan.formats == ("aac",) and plan.aac_bitrate_kbps == 160
    seen: list[list[str]] = []
    derived_extras.run_extras(
        plan, _masters(tmp_path, 1), None, None, runner=_writing_runner(seen)
    )
    aac = next(a for a in seen if "aac" in a)
    assert aac[aac.index("-b:a") + 1] == "160k"

    with caplog.at_level("WARNING", logger="platterpus.extra_formats"):
        assert extra_formats.formats_to_make("alac", "aac,opus") == ("opus",)
    assert any("aac" in r.getMessage() and ".m4a" in r.getMessage()
               for r in caplog.records)  # fmt: skip
    # Two ticks sharing one extension: the earlier in the list order is made.
    assert extra_formats.formats_to_make("flac", "aac,alac") == ("alac",)


def test_make_extra_formats_will_not_overwrite_the_output_formats_files(
    tmp_path: Path,
) -> None:
    """Even handed the pair directly, the AAC copy is refused, not encoded."""
    master = _masters(tmp_path, 1)[0]
    alac = master.with_suffix(".m4a")
    alac.write_bytes(b"alac")
    seen: list[list[str]] = []
    (result,) = extra_formats.make_extra_formats(
        ("aac",), [master], primary="alac", runner=_writing_runner(seen)
    )
    assert not result.ok and not result.transcode.ran and seen == []
    assert "alac" in result.sentence() and alac.read_bytes() == b"alac"


def test_the_aac_knob_and_the_m4a_clash_line_in_settings(qapp: object) -> None:
    """The AAC bitrate is live only while AAC is made, holds the adapter's range,
    and ticking AAC beside an ALAC Output format says why Save will refuse it."""
    from platterpus.config import Config
    from platterpus.ui.settings_dialog import SettingsDialog

    dialog = SettingsDialog(Config(aac_bitrate_kbps=192))
    spin = dialog._aac_bitrate_spin
    assert not spin.isEnabled()
    assert (spin.minimum(), spin.maximum()) == (
        transcode.AAC_BITRATE_KBPS_MIN,
        transcode.AAC_BITRATE_KBPS_MAX,
    )
    dialog._format_combo.setCurrentIndex(dialog._format_combo.findData("aac"))
    assert spin.isEnabled() and dialog.to_config().aac_bitrate_kbps == 192
    assert transcode.FORMAT_LOSSES["aac"] in dialog._wav_warning_label.text()
    dialog._format_combo.setCurrentIndex(dialog._format_combo.findData("alac"))
    assert not spin.isEnabled()
    dialog._extra_formats_ticks.checks["aac"].setChecked(True)
    assert spin.isEnabled()
    warning = dialog._extra_formats_warning_label.text()
    assert "AAC and ALAC both write .m4a" in warning, warning


def test_run_extras_hands_the_output_format_to_the_clash_check(tmp_path: Path) -> None:
    """A plan that names AAC beside an ALAC Output format (only possible from a
    plan built by hand, past `formats_to_make`) still makes no AAC copy."""
    plan = derived_extras.ExtrasPlan(
        hdcd=False, deemphasised_copy=False, formats=("aac",), primary_format="alac"
    )
    seen: list[list[str]] = []
    result = derived_extras.run_extras(
        plan, _masters(tmp_path, 1), None, None, runner=_writing_runner(seen)
    )
    (aac,) = result.formats
    assert not aac.transcode.ran and "alac" in aac.transcode.error and seen == []
