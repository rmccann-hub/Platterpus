"""Tests for platterpus.ui.settings_dialog."""

from __future__ import annotations

import dataclasses
import shutil
import subprocess
from pathlib import Path

import pytest
from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QWidget,
)

from platterpus import goal_presets, naming, settings_validation
from platterpus.config import SCHEMA_VERSION, Config
from platterpus.goal_presets import (
    GOAL_ARCHIVAL,
    GOAL_CUSTOM,
    GOAL_FAST,
    GOAL_PORTABLE,
)
from platterpus.ui.setting_homes import SETTING_HOMES, SETTINGS, fields_homed_in
from platterpus.ui.settings_dialog import SettingsDialog
from platterpus.ui.settings_groups import (
    ACCURACY,
    ADVANCED,
    AFTER_RIP,
    GOAL_KEY_TEXT,
    GOAL_MARK,
    GROUPS,
    OUTPUT,
    form_row,
)

# --- Construction --------------------------------------------------------


def test_ctdb_checkbox_copy_is_not_stale_experimental(qapp: QApplication) -> None:
    """Trust-copy audit (2026-07-08): after the CTDB CRC gate was
    hardware-validated (KDD-16), a CTDB match reads as *verified*. The Settings
    checkbox label + tooltip must not still call it "experimental" or claim it
    "never [says] verified" — that would contradict the live green "verified"
    banner."""
    dialog = SettingsDialog(Config())
    label = dialog._ctdb_verify_check.text()
    tip = dialog._ctdb_verify_check.toolTip()
    assert "experimental" not in label.lower()
    assert "experimental" not in tip.lower()
    # The tooltip should reflect the current, honest standing.
    assert "verified" in tip.lower()


# --- Naming presets ------------------------------------------------------


def test_naming_combo_reflects_default_template(qapp: QApplication) -> None:
    # A fresh config uses the recommended preset, so the combo shows it (not
    # "Custom") and the preview is populated.
    dialog = SettingsDialog(Config())
    assert dialog._naming_combo.currentData() == naming.DEFAULT_PRESET.key
    assert dialog._naming_preview.text().endswith(".flac")


def test_choosing_naming_preset_fills_template_fields(qapp: QApplication) -> None:
    dialog = SettingsDialog(Config())
    year_preset = next(p for p in naming.PRESETS if "(%Y)" in p.track_template)
    index = dialog._naming_combo.findData(year_preset.key)
    dialog._naming_combo.setCurrentIndex(index)
    assert dialog._track_template_edit.text() == year_preset.track_template
    assert dialog._disc_template_edit.text() == year_preset.disc_template
    assert dialog.to_config().track_template == year_preset.track_template


def test_hand_editing_template_flips_combo_to_custom(qapp: QApplication) -> None:
    dialog = SettingsDialog(Config())
    dialog._track_template_edit.setText("my/own/%t %n")
    # Custom is the entry whose data is None — it must not overwrite the text.
    assert dialog._naming_combo.currentData() is None
    assert dialog.to_config().track_template == "my/own/%t %n"


# --- Read-speed ladder ---------------------------------------------------


def test_read_speed_default_is_adaptive_ladder_with_spinner_disabled(
    qapp: QApplication,
) -> None:
    dialog = SettingsDialog(Config())
    assert dialog._read_speed_mode_combo.currentData() == "auto_ladder"
    # In adaptive mode the fixed-speed spinner is greyed out.
    assert dialog._read_speed_spin.isEnabled() is False


def test_choosing_fixed_speed_enables_spinner_and_round_trips(
    qapp: QApplication,
) -> None:
    dialog = SettingsDialog(Config())
    fixed_index = dialog._read_speed_mode_combo.findData("fixed")
    dialog._read_speed_mode_combo.setCurrentIndex(fixed_index)
    assert dialog._read_speed_spin.isEnabled() is True
    dialog._read_speed_spin.setValue(4)
    out = dialog.to_config()
    assert out.read_speed_mode == "fixed" and out.read_speed == 4


def test_fixed_speed_flips_goal_to_custom(qapp: QApplication) -> None:
    # Switching off the ladder is a hand-tune → the goal combo shows Custom.
    dialog = SettingsDialog(Config())
    fixed_index = dialog._read_speed_mode_combo.findData("fixed")
    dialog._read_speed_mode_combo.setCurrentIndex(fixed_index)
    assert dialog._goal_combo.currentData() == GOAL_CUSTOM


def test_read_speed_widgets_have_accessible_names(qapp: QApplication) -> None:
    # Screen readers need a name on every control (a11y, principle #10).
    dialog = SettingsDialog(Config())
    assert dialog._read_speed_mode_combo.accessibleName()
    assert dialog._read_speed_spin.accessibleName()


def test_window_title_and_modality(qapp: QApplication) -> None:
    dialog = SettingsDialog(Config())
    assert dialog.windowTitle() == "Settings"
    assert dialog.isModal() is True


def test_initial_widget_state_matches_input_config(
    qapp: QApplication,
) -> None:
    config = Config(
        output_dir="/music",
        track_template="t/%n",
        disc_template="d/%d",
        track_template_unknown="unk-t",
        disc_template_unknown="unk-d",
        metaflac_path="/x/metaflac",
        read_offset=42,
        auto_launch_picard=True,
    )

    dialog = SettingsDialog(config)

    assert dialog._output_dir_edit.text() == "/music"
    assert dialog._track_template_edit.text() == "t/%n"
    assert dialog._disc_template_edit.text() == "d/%d"
    assert dialog._track_template_unknown_edit.text() == "unk-t"
    assert dialog._disc_template_unknown_edit.text() == "unk-d"
    assert dialog._metaflac_path_edit.text() == "/x/metaflac"
    assert dialog._auto_picard_check.isChecked() is True


def test_the_read_offset_is_shown_read_only_beside_a_set_up_drive_button(
    qapp: QApplication,
) -> None:
    """Settings says what offset the next rip uses, and where it is changed.

    It used to be a spin box here as well as in the drive wizard, and OK once
    wrote the stale copy over the one the wizard had saved. Now it is text: a
    label, so no click or scroll in this window can change it. Its Set up
    drive… button (TASKS R180) went with TASKS R348, the owner's layout of
    2026-12-12: the wizard's one menu home is Settings → Set up drive…, and the
    row names it, or says to pick a drive first when none is selected.
    """
    from platterpus.drive_profiles import Confidence, OffsetRecord, OffsetSource
    from platterpus.offset_config import offset_for_drive

    # The SELECTED drive's offset (one per drive since 2026-11-12), which the
    # window passes in; the config's own value (999 here) is not a drive's.
    record = OffsetRecord(667, OffsetSource.ACCURATERIP_LIST, Confidence.MEDIUM)
    applied = SettingsDialog(
        Config(read_offset=999, override_read_offset=True),
        drive_offset=offset_for_drive(record, apply_offsets=True),
    )
    text = applied._offset_status_label.text()
    assert "+667 samples, applied to every rip on this drive" in text
    assert "+999" not in text
    assert "Change it with Settings → Set up drive… in the menu bar." in text
    assert isinstance(applied._offset_status_label, QLabel)
    assert applied._offset_status_label.textFormat() == Qt.TextFormat.PlainText

    off = SettingsDialog(
        Config(read_offset=667, override_read_offset=False),
        drive_offset=offset_for_drive(record, apply_offsets=False),
    )
    assert "not applied" in off._offset_status_label.text()
    assert "+667" not in off._offset_status_label.text()

    # No drive selected: the dialog says so, and never shows the config's value.
    none = SettingsDialog(Config(read_offset=667, override_read_offset=True))
    assert "no drive selected" in none._offset_status_label.text()
    assert "+667" not in none._offset_status_label.text()
    assert "Pick a drive in the main window, then use Settings → Set up drive…" in (
        none._offset_status_label.text()
    )


# --- to_config -----------------------------------------------------------


def test_to_config_returns_unchanged_when_no_edits(
    qapp: QApplication,
) -> None:
    config = Config(read_offset=667, auto_launch_picard=True)
    dialog = SettingsDialog(config)

    out = dialog.to_config()

    assert out == config
    assert out.read_offset == 667
    assert out.auto_launch_picard is True


def test_to_config_reflects_user_edits(qapp: QApplication) -> None:
    dialog = SettingsDialog(Config())

    dialog._output_dir_edit.setText("/changed/output")
    dialog._track_template_edit.setText("changed-track")
    dialog._disc_template_edit.setText("changed-disc")
    dialog._track_template_unknown_edit.setText("changed-unk-track")
    dialog._disc_template_unknown_edit.setText("changed-unk-disc")
    dialog._metaflac_path_edit.setText("/changed/metaflac")
    dialog._auto_picard_check.setChecked(True)

    out = dialog.to_config()

    assert out.output_dir == "/changed/output"
    assert out.track_template == "changed-track"
    assert out.disc_template == "changed-disc"
    assert out.track_template_unknown == "changed-unk-track"
    assert out.disc_template_unknown == "changed-unk-disc"
    assert out.metaflac_path == "/changed/metaflac"
    assert out.auto_launch_picard is True


def test_auto_eject_reflects_config_and_round_trips(qapp: QApplication) -> None:
    # Reflects the incoming config…
    dialog = SettingsDialog(Config(auto_eject_after_rip=True))
    assert dialog._auto_eject_check.isChecked() is True

    # …and a user toggle survives to_config().
    dialog2 = SettingsDialog(Config())
    assert dialog2._auto_eject_check.isChecked() is False
    dialog2._auto_eject_check.setChecked(True)
    assert dialog2.to_config().auto_eject_after_rip is True


def test_ctdb_verify_reflects_config_and_round_trips(qapp: QApplication) -> None:
    # Reflects the incoming config…
    dialog = SettingsDialog(Config(ctdb_verify_after_rip=False))
    assert dialog._ctdb_verify_check.isChecked() is False

    # …and defaults ON (0.4.5: full verification), with a user toggle-off
    # surviving to_config().
    dialog2 = SettingsDialog(Config())
    assert dialog2._ctdb_verify_check.isChecked() is True
    dialog2._ctdb_verify_check.setChecked(False)
    assert dialog2.to_config().ctdb_verify_after_rip is False


def test_verify_flac_reflects_config_and_round_trips(qapp: QApplication) -> None:
    # Defaults ON and reflects the incoming config…
    dialog = SettingsDialog(Config())
    assert dialog._verify_flac_check.isChecked() is True

    # …and a user toggle-off survives to_config().
    dialog2 = SettingsDialog(Config(verify_flac_after_rip=False))
    assert dialog2._verify_flac_check.isChecked() is False
    dialog2._verify_flac_check.setChecked(True)
    assert dialog2.to_config().verify_flac_after_rip is True


def test_verify_flac_editable(qapp: QApplication) -> None:
    # cyanrip (the sole backend) doesn't self-verify, so the toggle is editable.
    dialog = SettingsDialog(Config())
    assert dialog._verify_flac_check.isEnabled() is True


def test_settings_has_no_re_compress_row(qapp: QApplication) -> None:
    """The inert "Re-compress FLACs" box was removed with its setting (2026-10-07).

    cyanrip already writes FLAC at maximum compression, so the box could never
    change anything. Checked on the BUILT dialog, by every label and checkbox
    caption it shows, so a row that came back under any spelling of the name is
    caught — not only one using the old attribute.
    """
    from PySide6.QtWidgets import QCheckBox, QLabel

    dialog = SettingsDialog(Config())
    assert not hasattr(dialog, "_recompress_flac_check")
    shown = [w.text() for w in dialog.findChildren(QLabel)] + [
        w.text() for w in dialog.findChildren(QCheckBox)
    ]
    # Floor: the sweep must have found the dialog's real rows, or "no row says
    # re-compress" would pass on a dialog that showed nothing at all.
    assert any("Verify FLAC" in text for text in shown), shown
    assert len(shown) >= 20, f"only {len(shown)} labels/checkboxes found"
    offenders = [t for t in shown if "compress" in t.lower()]
    assert not offenders, f"a re-compress control is back: {offenders}"


def test_secure_rerip_reflects_config_and_round_trips(qapp: QApplication) -> None:
    # Defaults to 2 (the shipped default — dynamic secure re-rip is active out of
    # the box) and reflects the incoming config…
    dialog = SettingsDialog(Config())
    assert dialog._secure_rerip_spin.value() == 2

    # …and a user value survives to_config().
    dialog2 = SettingsDialog(Config(secure_rerip_matches=5))
    assert dialog2._secure_rerip_spin.value() == 5
    dialog2._secure_rerip_spin.setValue(3)
    assert dialog2.to_config().secure_rerip_matches == 3


def test_secure_rerip_editable(qapp: QApplication) -> None:
    # -Z is cyanrip's (the sole backend) feature → editable.
    dialog = SettingsDialog(Config())
    assert dialog._secure_rerip_spin.isEnabled() is True


def test_verify_every_track_checkbox_drives_secure_rerip_dynamic(
    qapp: QApplication,
) -> None:
    # The "Verify every track (Test & Copy)" checkbox is the inverse of the
    # dynamic fast-path flag (KDD-30): checked = verify all = dynamic OFF.
    # Default config is dynamic (fast) → checkbox unchecked.
    default_dialog = SettingsDialog(Config())
    assert default_dialog._verify_every_track_check.isChecked() is False
    assert default_dialog.to_config().secure_rerip_dynamic is True

    # A config with dynamic OFF (verify every track) shows the box checked…
    dialog = SettingsDialog(Config(secure_rerip_dynamic=False))
    assert dialog._verify_every_track_check.isChecked() is True
    assert dialog.to_config().secure_rerip_dynamic is False

    # …and toggling the box flips the stored flag back.
    dialog._verify_every_track_check.setChecked(False)
    assert dialog.to_config().secure_rerip_dynamic is True


def test_goal_combo_reflects_the_incoming_config(qapp: QApplication) -> None:
    # Default config == Fast-verified preset.
    assert SettingsDialog(Config())._goal_combo.currentData() == GOAL_FAST
    # An archival-shaped config shows Archival. Built from the preset itself
    # rather than hand-listed fields: this fixture used to spell out
    # `recompress_flac_after_rip=True` and nothing else, which was an accurate
    # description of the archival goal right up until the goal gained a real
    # difference from Fast Verified (2026-08-24) — at which point a hand-listed
    # fixture is a second definition that drifts silently. `apply_preset` is the
    # definition; ask it.
    archival = goal_presets.apply_preset(Config(), GOAL_ARCHIVAL)
    assert SettingsDialog(archival)._goal_combo.currentData() == GOAL_ARCHIVAL
    # Non-triviality: the round trip would also hold if the two goals were still
    # identical, so assert they actually differ in the field that makes archival
    # a different RIP — every track read twice, not just the unverified ones.
    fast = goal_presets.apply_preset(Config(), GOAL_FAST)
    assert archival.secure_rerip_dynamic is False
    assert fast.secure_rerip_dynamic is True
    # Offset-variant re-reads USED to be the second difference; since 2026-09-24
    # every goal has them, because the match they distrust rests on a one-frame
    # checksum and a Fast Verified FLAC is an archival master too.
    assert archival.rerip_offset_variant is True
    assert fast.rerip_offset_variant is True


def test_selecting_goal_applies_the_preset_to_controls(qapp: QApplication) -> None:
    dialog = SettingsDialog(Config())  # starts Fast-verified (ctdb off)
    idx = dialog._goal_combo.findData(GOAL_ARCHIVAL)
    dialog._goal_combo.setCurrentIndex(idx)
    # The dependent controls snapped to the archival bundle…
    assert dialog._ctdb_verify_check.isChecked() is True
    # The field that makes Archival a different rip: every track read twice.
    assert dialog._verify_every_track_check.isChecked() is True
    assert dialog._format_combo.currentData() == "flac"
    # …and to_config carries the goal + the applied fields.
    out = dialog.to_config()
    assert out.rip_goal == GOAL_ARCHIVAL
    assert out.ctdb_verify_after_rip is True


def test_choosing_archival_ticks_the_eac_log_and_unticking_keeps_the_goal(
    qapp: QApplication,
) -> None:
    """Archival turns the EAC-layout log on (2026-11-12); the log is not a field
    the goal is matched on, so unticking it afterwards leaves the goal alone.

    Starts with the box OFF, which is what every config saved before the default
    moved carries, so the tick is the goal's doing and not the default's. And the
    dialog must agree with `apply_preset`, the definition a script's
    `set rip_goal` uses: two surfaces, one answer.
    """
    dialog = SettingsDialog(Config(write_eac_log_after_rip=False))
    assert dialog._eac_log_check.isChecked() is False
    dialog._goal_combo.setCurrentIndex(dialog._goal_combo.findData(GOAL_ARCHIVAL))
    assert dialog._eac_log_check.isChecked() is True
    out = dialog.to_config()
    assert out.write_eac_log_after_rip is True
    assert (
        out.write_eac_log_after_rip
        == goal_presets.apply_preset(
            Config(write_eac_log_after_rip=False), GOAL_ARCHIVAL
        ).write_eac_log_after_rip
    )

    dialog._eac_log_check.setChecked(False)
    assert dialog._goal_combo.currentData() == GOAL_ARCHIVAL
    assert dialog.to_config().write_eac_log_after_rip is False
    # And reopening on that config still shows Archival, not Custom.
    reopened = SettingsDialog(dialog.to_config())
    assert reopened._goal_combo.currentData() == GOAL_ARCHIVAL


def test_choosing_fast_verified_leaves_the_eac_log_as_it_was(
    qapp: QApplication,
) -> None:
    """No goal unticks the log: a user who switched it off keeps it off."""
    dialog = SettingsDialog(
        goal_presets.apply_preset(Config(write_eac_log_after_rip=False), GOAL_PORTABLE)
    )
    dialog._goal_combo.setCurrentIndex(dialog._goal_combo.findData(GOAL_FAST))
    assert dialog._goal_combo.currentData() == GOAL_FAST
    assert dialog._eac_log_check.isChecked() is False


def test_editing_a_control_flips_goal_to_custom(qapp: QApplication) -> None:
    dialog = SettingsDialog(Config())
    assert dialog._goal_combo.currentData() == GOAL_FAST
    # Every preset verifies, so hand-toggling CTDB OFF matches none → Custom.
    dialog._ctdb_verify_check.setChecked(False)
    assert dialog._goal_combo.currentData() == GOAL_CUSTOM
    assert dialog.to_config().rip_goal == GOAL_CUSTOM


def test_to_config_preserves_schema_version(qapp: QApplication) -> None:
    config = Config(schema_version=99)
    dialog = SettingsDialog(config)
    assert dialog.to_config().schema_version == 99


# --- Output format -------------------------------------------------------


def test_output_format_defaults_to_flac(qapp: QApplication) -> None:
    dialog = SettingsDialog(Config())
    assert dialog._format_combo.currentData() == "flac"
    assert dialog.to_config().output_format == "flac"


def test_output_format_reflects_config_and_round_trips(qapp: QApplication) -> None:
    for fmt in ("wavpack", "mp3", "wav"):
        dialog = SettingsDialog(Config(output_format=fmt))
        assert dialog._format_combo.currentData() == fmt
        assert dialog.to_config().output_format == fmt


def test_output_format_user_change_survives_to_config(qapp: QApplication) -> None:
    dialog = SettingsDialog(Config())  # starts on flac
    dialog._format_combo.setCurrentIndex(dialog._format_combo.findData("wavpack"))
    assert dialog.to_config().output_format == "wavpack"


def test_mp3_quality_reflects_config_and_round_trips(qapp: QApplication) -> None:
    """The MP3 VBR quality spinbox models mp3_vbr_quality: it shows the stored
    value (so saving never resets it — the old pass-through guarantee, now via
    the widget) and carries user edits into to_config."""
    dialog = SettingsDialog(Config(mp3_vbr_quality=2))
    assert dialog._mp3_quality_spin.value() == 2
    assert dialog.to_config().mp3_vbr_quality == 2

    dialog._mp3_quality_spin.setValue(4)
    assert dialog.to_config().mp3_vbr_quality == 4


def test_mp3_quality_range_matches_the_pure_validator(qapp: QApplication) -> None:
    # The spinbox range is a convenience mirror of the validator's bounds —
    # the pure validator stays the source of truth (Code conventions).
    dialog = SettingsDialog(Config())
    assert dialog._mp3_quality_spin.minimum() == settings_validation.MP3_QUALITY_MIN
    assert dialog._mp3_quality_spin.maximum() == settings_validation.MP3_QUALITY_MAX


def test_mp3_quality_enabled_only_for_mp3_output(qapp: QApplication) -> None:
    """The knob only affects MP3 output, so it enables/disables with the
    format combo (disabled ≠ reset: its value still round-trips)."""
    dialog = SettingsDialog(Config())  # starts on flac
    assert dialog._mp3_quality_spin.isEnabled() is False
    dialog._format_combo.setCurrentIndex(dialog._format_combo.findData("mp3"))
    assert dialog._mp3_quality_spin.isEnabled() is True
    dialog._format_combo.setCurrentIndex(dialog._format_combo.findData("flac"))
    assert dialog._mp3_quality_spin.isEnabled() is False


def test_mp3_quality_is_not_goal_driven(qapp: QApplication) -> None:
    # No preset sets mp3_vbr_quality (Portable picks MP3 but keeps the
    # best-practice quality), so editing it must NOT flip the goal to Custom.
    dialog = SettingsDialog(Config())
    goal_before = dialog._goal_combo.currentData()
    dialog._mp3_quality_spin.setValue(3)
    assert dialog._goal_combo.currentData() == goal_before


def test_wav_warning_only_visible_for_wav(qapp: QApplication) -> None:
    # Hidden for the formats that DO carry tags/art…
    for fmt in ("flac", "wavpack", "mp3"):
        dialog = SettingsDialog(Config(output_format=fmt))
        assert dialog._wav_warning_label.isVisibleTo(dialog) is False
    # …and shown the moment WAV is selected (live, before OK).
    dialog = SettingsDialog(Config())
    dialog._format_combo.setCurrentIndex(dialog._format_combo.findData("wav"))
    assert dialog._wav_warning_label.isVisibleTo(dialog) is True


def test_the_format_warning_says_what_each_new_format_cannot_keep(
    qapp: QApplication,
) -> None:
    """TASKS R217: the line that warned about WAV warns about every format that
    cannot carry everything, in the transcode adapter's words, and hides for
    one that keeps it all."""
    from platterpus.adapters.transcode import FORMAT_LOSSES

    dialog = SettingsDialog(Config())
    for fmt in ("alac", "opus", "vorbis"):
        dialog._format_combo.setCurrentIndex(dialog._format_combo.findData(fmt))
        assert dialog._wav_warning_label.isVisibleTo(dialog) is True, fmt
        assert FORMAT_LOSSES[fmt] in dialog._wav_warning_label.text(), fmt
        assert dialog._wav_warning_label.textFormat() == Qt.TextFormat.PlainText
    dialog._format_combo.setCurrentIndex(dialog._format_combo.findData("aiff"))
    assert dialog._wav_warning_label.isVisibleTo(dialog) is False
    # Back to WAV: its own sentence returns, not the last format's.
    dialog._format_combo.setCurrentIndex(dialog._format_combo.findData("wav"))
    assert "choose WavPack instead" in dialog._wav_warning_label.text()


def test_the_wav_warning_says_what_a_wav_keeps_and_what_it_loses(
    qapp: QApplication,
) -> None:
    """THE REGRESSION (TASKS R122, C4's note): it said WAV "can't store tags".

    Measured with ffmpeg 6.1: our WAV holds title, artist, album and track
    number (and year and genre) in its RIFF INFO chunk. A warning that says
    "no tags" is wrong in the direction that makes the user throw away a
    format that works for them; this one names what is kept and what is lost.
    """
    from platterpus.ui.settings_dialog import WAV_KEPT_TAGS

    dialog = SettingsDialog(Config(output_format="wav"))
    warning = dialog._wav_warning_label.text()
    assert WAV_KEPT_TAGS in warning, warning
    for lost in ("Album artist", "cover art", "lost"):
        assert lost in warning, f"the warning does not say {lost!r} is lost"
    assert "can't store tags" not in warning
    wav_label = dialog._format_combo.itemText(dialog._format_combo.findData("wav"))
    assert "no tags" not in wav_label.lower() and "basic tags" in wav_label, wav_label
    assert "can't store tags" not in dialog._format_combo.toolTip()


#: RIFF INFO field -> the word `WAV_KEPT_TAGS` uses for it. ISFT is ffmpeg's own
#: "encoded by" field, not a tag of ours, so it is set aside, not counted.
_INFO_WORDS: dict[bytes, str] = {
    b"INAM": "title",
    b"IART": "artist",
    b"IPRD": "album",
    b"IPRT": "track number",
    b"ITRK": "track number",
    b"ICRD": "year",
    b"IGNR": "genre",
}


def _riff_info(path: Path) -> dict[bytes, bytes]:
    """Every field of a WAV's LIST/INFO chunk, read straight off the bytes."""
    import struct

    data = path.read_bytes()
    assert data[:4] == b"RIFF" and data[8:12] == b"WAVE", "not a WAV"
    fields: dict[bytes, bytes] = {}
    at = 12
    while at + 8 <= len(data):
        cid, size = data[at : at + 4], struct.unpack("<I", data[at + 4 : at + 8])[0]
        body = data[at + 8 : at + 8 + size]
        if cid == b"LIST" and body[:4] == b"INFO":
            sub = 4
            while sub + 8 <= len(body):
                key = body[sub : sub + 4]
                length = struct.unpack("<I", body[sub + 4 : sub + 8])[0]
                fields[key] = body[sub + 8 : sub + 8 + length].rstrip(b"\0")
                sub += 8 + length + (length & 1)
        at += 8 + size + (size & 1)
    return fields


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
def test_the_wav_kept_tags_are_what_our_own_transcode_writes(tmp_path: Path) -> None:
    """The wording, checked against the artifact, not against a belief about it.

    A generated tone (Critical rule #8) tagged the way our masters are, with a
    cover, through `transcode_files` itself, so the argv is the one a rip uses.
    """
    from platterpus.adapters.transcode import transcode_files
    from platterpus.derived_metadata import read_derived_metadata
    from platterpus.ui.settings_dialog import WAV_KEPT_TAGS

    cover = tmp_path / "cover.png"
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
         "color=c=red:s=32x32:d=1", "-frames:v", "1", str(cover)],
        check=True, timeout=60,
    )  # fmt: skip
    tags = {
        "TITLE": "Ti", "ARTIST": "Ar", "ALBUM": "Al", "ALBUMARTIST": "AlbumArtist",
        "TRACKNUMBER": "3", "DATE": "1995", "GENRE": "Rock", "DISCNUMBER": "2",
        "TOTALDISCS": "3", "MUSICBRAINZ_ALBUMID": "mbid-album-x",
    }  # fmt: skip
    master = tmp_path / "01.flac"
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
         "sine=frequency=440:duration=1", "-i", str(cover), "-map", "0:a",
         "-map", "1:v", "-ac", "2", "-ar", "44100", "-c:a", "flac", "-c:v", "png",
         "-disposition:v", "attached_pic",
         *[arg for k, v in tags.items() for arg in ("-metadata", f"{k}={v}")],
         str(master)],
        check=True, timeout=60,
    )  # fmt: skip
    result = transcode_files([master], fmt="wav")
    assert result.transcoded == 1 and not result.error, result
    info = _riff_info(master.with_suffix(".wav"))
    # FLOOR: the WAV really has an INFO chunk, so an empty one cannot pass.
    assert len(info) >= 4, f"no INFO chunk to check: {info}"
    unknown = set(info) - set(_INFO_WORDS) - {b"ISFT"}
    assert not unknown, f"the WAV holds fields the warning does not name: {unknown}"
    kept = {_INFO_WORDS[key] for key in info if key in _INFO_WORDS}
    claimed = set(WAV_KEPT_TAGS.replace(" and ", ", ").split(", "))
    assert kept == claimed, (
        f"the WAV keeps {sorted(kept)}; the warning names {sorted(claimed)}"
    )
    # And what the warning says is lost really is lost.
    held = b"\n".join(info.values())
    for lost in (b"AlbumArtist", b"mbid-album-x"):
        assert lost not in held, f"{lost!r} survived into the WAV"
    assert info.get(b"IPRT") == b"3", "the track number did not survive"
    # The master carries a cover (the floor: ffmpeg's own stream count says so);
    # the WAV holds none.
    streams = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", str(master)],
        capture_output=True, text=True, timeout=60, check=False,
    ).stderr  # fmt: skip
    assert "attached pic" in streams, "the master under test carries no cover"
    assert read_derived_metadata(master.with_suffix(".wav")).pictures == 0


def test_to_config_preserves_one_time_prompt_flags(qapp: QApplication) -> None:
    """Saving Settings must NOT reset the 'already offered' flags (doing so
    re-triggered the first-run prompts)."""
    config = Config(
        drive_setup_prompted=True,
        host_setup_prompted=True,
        appimage_integration_prompted=True,
    )
    out = SettingsDialog(config).to_config()
    assert out.drive_setup_prompted is True
    assert out.host_setup_prompted is True
    assert out.appimage_integration_prompted is True


def test_to_config_uses_current_default_for_fresh_config(
    qapp: QApplication,
) -> None:
    dialog = SettingsDialog(Config())
    assert dialog.to_config().schema_version == SCHEMA_VERSION


# --- One door per action (2026-09-23) ------------------------------------


def test_settings_opens_no_other_window(qapp: QApplication) -> None:
    """Settings edits settings; it is not a second door to other windows.

    It used to carry "Check dependencies" and "Re-detect…", each a duplicate of
    a button in the former Setup & Updates. The maintainer: *"this probably doesnt
    need multiple access points"*. The Re-detect door was also the route by which
    a freshly detected read offset got overwritten on OK — see
    `test_ok_keeps_an_offset_saved_while_settings_was_open`. Asserted on the
    buttons themselves, because the signals going away proves nothing about a
    button still on screen.
    """
    from PySide6.QtWidgets import QPushButton

    dialog = SettingsDialog(Config())
    texts = {b.text().replace("&", "") for b in dialog.findChildren(QPushButton)}
    assert texts, "no buttons found — this would pass by finding nothing"
    # Set up drive… too, since TASKS R348: it was the last door here (R180),
    # and the drive wizard's one home is the Settings menu.
    for gone in ("Check dependencies", "Re-detect…", "Set up drive…"):
        assert gone not in texts, f"Settings still carries a {gone!r} door: {texts}"


def test_apply_user_edits_writes_only_what_the_user_changed() -> None:
    """The pure rule, in both directions."""
    from platterpus.user_settings import apply_user_edits

    opened = Config(read_offset=667, max_retries=5)
    # Something else changed the offset while the dialog was open...
    current = Config(read_offset=6, max_retries=5)
    # ...and the user changed only the retry count; the form still shows 667.
    edited = Config(read_offset=667, max_retries=3)
    result = apply_user_edits(current, opened, edited)
    assert result.read_offset == 6, "a value the user never touched was reverted"
    assert result.max_retries == 3, "the user's own edit was lost"


def test_ok_keeps_an_offset_saved_while_settings_was_open(
    qapp: QApplication,
) -> None:
    """The reproduction, through the real dialog: save sequence was [6, 667].

    With Settings open on 667, the drive wizard saved a detected 6 into the live
    config; pressing OK then read 667 back off the untouched spin box and saved
    it over the new value. The next disc would have ripped at the old offset with
    a clean-looking log.
    """
    live = Config(read_offset=667, override_read_offset=True)
    dialog = SettingsDialog(live)
    live.read_offset = 6  # what `_set_read_offset_override` does to the live object
    assert dialog.user_edits_applied_to(live).read_offset == 6
    # Since 2026-09-24 Settings cannot edit the offset at all, so this holds by
    # construction; a real edit to a setting it DOES own still wins.
    dialog._max_retries_spin.setValue(3)
    saved = dialog.user_edits_applied_to(live)
    assert (saved.read_offset, saved.max_retries) == (6, 3)


# --- Accept / Cancel -----------------------------------------------------


def _button_box(dialog: SettingsDialog) -> QDialogButtonBox:
    """Find the OK/Cancel QDialogButtonBox in the dialog."""
    for child in dialog.findChildren(QDialogButtonBox):
        if child is not None:
            return child
    raise AssertionError("no QDialogButtonBox found")


def test_ok_accepts_dialog(qapp: QApplication) -> None:
    dialog = SettingsDialog(Config())
    box = _button_box(dialog)
    box.button(QDialogButtonBox.StandardButton.Ok).click()
    assert dialog.result() == int(dialog.DialogCode.Accepted)


def test_cancel_rejects_dialog(qapp: QApplication) -> None:
    dialog = SettingsDialog(Config())
    box = _button_box(dialog)
    box.button(QDialogButtonBox.StandardButton.Cancel).click()
    assert dialog.result() == int(dialog.DialogCode.Rejected)


def test_ok_apply_cancel_and_restore_defaults_are_all_offered(
    qapp: QApplication,
) -> None:
    """KDE's convention, which the maintainer asked about on 2026-09-23."""
    box = _button_box(SettingsDialog(Config()))
    for which in (
        QDialogButtonBox.StandardButton.Ok,
        QDialogButtonBox.StandardButton.Apply,
        QDialogButtonBox.StandardButton.Cancel,
        QDialogButtonBox.StandardButton.RestoreDefaults,
    ):
        assert box.button(which) is not None, which


def test_apply_is_enabled_only_while_there_is_something_to_apply(
    qapp: QApplication,
) -> None:
    """How a user can tell an Apply has taken: the button goes grey again."""
    dialog = SettingsDialog(Config())
    apply = _button_box(dialog).button(QDialogButtonBox.StandardButton.Apply)
    assert apply.isEnabled() is False, "Apply is lit with nothing changed"
    dialog._max_retries_spin.setValue(3)
    assert apply.isEnabled() is True
    dialog._max_retries_spin.setValue(Config().max_retries)
    assert apply.isEnabled() is False, "an edit undone by hand still reads as one"


def test_apply_asks_the_window_to_save_and_keeps_the_dialog_open(
    qapp: QApplication,
) -> None:
    dialog = SettingsDialog(Config())
    asked: list[bool] = []
    dialog.apply_requested.connect(lambda: asked.append(True))
    dialog._max_retries_spin.setValue(3)
    _button_box(dialog).button(QDialogButtonBox.StandardButton.Apply).click()
    assert asked == [True]
    assert dialog.result() == 0, "Apply closed the dialog"


def test_apply_refuses_like_ok_does(qapp: QApplication) -> None:
    """A hard error blocks Apply exactly as it blocks OK: shown, not saved."""
    dialog = SettingsDialog(Config())
    asked: list[bool] = []
    dialog.apply_requested.connect(lambda: asked.append(True))
    dialog._track_template_edit.setText("")
    _button_box(dialog).button(QDialogButtonBox.StandardButton.Apply).click()
    assert asked == [], "Apply saved over a hard validation error"
    assert dialog._validation_label.isHidden() is False


def test_after_apply_the_baseline_moves_so_ok_writes_only_later_edits(
    qapp: QApplication,
) -> None:
    """`mark_applied` is what makes Cancel-after-Apply keep what was applied."""
    dialog = SettingsDialog(Config())
    dialog._max_retries_spin.setValue(3)
    dialog.mark_applied()
    assert dialog.has_unapplied_edits() is False
    # Something else writes max_retries now; OK must not revert it, because the
    # user has not touched it since the Apply.
    live = Config(max_retries=7)
    assert dialog.user_edits_applied_to(live).max_retries == 7


def test_restore_defaults_resets_every_control_this_dialog_owns(
    qapp: QApplication,
) -> None:
    """Every Settings-homed field, found through the home table.

    Starts from a config where EVERY such field differs from its default, so a
    field the reset missed cannot pass by already being at its default.
    """
    from platterpus.ui.setting_homes import SETTINGS, fields_homed_in

    shipped = Config()
    changed = Config(
        output_dir="/elsewhere",
        library_dir="/lib",
        track_template="x/%n",
        disc_template="x/%d",
        track_template_unknown="u/%n",
        disc_template_unknown="u/%d",
        metaflac_path="/opt/metaflac",
        output_format="mp3",
        mp3_vbr_quality=4,
        extra_output_formats="opus,alac",
        opus_bitrate_kbps=96,
        vorbis_quality=3,
        aac_bitrate_kbps=128,
        m3u_playlist=not shipped.m3u_playlist,
        auto_launch_picard=not shipped.auto_launch_picard,
        auto_eject_after_rip=not shipped.auto_eject_after_rip,
        notify_on_completion=not shipped.notify_on_completion,
        debug_logging=not shipped.debug_logging,
        cover_art="file",
        cover_art_max_px=1000,
        rip_on_insert=not shipped.rip_on_insert,
        fetch_lyrics=not shipped.fetch_lyrics,
        save_additional_art=not shipped.save_additional_art,
        disc_image="both",
        deemphasised_copy=not shipped.deemphasised_copy,
        hdcd_check_after_rip=not shipped.hdcd_check_after_rip,
        max_retries=9,
        force_overread=not shipped.force_overread,
        prefer_disc_isrc=not shipped.prefer_disc_isrc,
        secure_rerip_matches=4,
        rerip_offset_variant=not shipped.rerip_offset_variant,
        second_read_without_accuraterip=not shipped.second_read_without_accuraterip,
        secure_rerip_dynamic=not shipped.secure_rerip_dynamic,
        read_speed_mode="fixed",
        read_speed=8,
        ctdb_verify_after_rip=not shipped.ctdb_verify_after_rip,
        ctdb_repair_after_rip=not shipped.ctdb_repair_after_rip,
        ctdb_submit_after_rip=not shipped.ctdb_submit_after_rip,
        verify_flac_after_rip=not shipped.verify_flac_after_rip,
        write_eac_log_after_rip=not shipped.write_eac_log_after_rip,
        rip_goal=GOAL_CUSTOM,
        # A Settings row since TASKS R348 (Advanced), so it is reset too.
        update_channel="beta",
        # Homed elsewhere: must survive the reset untouched.
        read_offset=667,
        override_read_offset=True,
        ripper_channel="beta",
        test_script_autorun=True,
    )
    owned = fields_homed_in(SETTINGS)
    not_differing = sorted(
        f for f in owned if getattr(changed, f) == getattr(shipped, f)
    )
    assert not_differing == [], f"fixture leaves {not_differing} at their default"

    dialog = SettingsDialog(changed)
    dialog.restore_defaults()
    out = dialog.to_config()
    wrong = sorted(f for f in owned if getattr(out, f) != getattr(shipped, f))
    assert wrong == [], f"Restore Defaults left {wrong} unchanged"
    for kept in ("read_offset", "override_read_offset", "ripper_channel"):
        assert getattr(out, kept) == getattr(changed, kept), kept
    assert out.test_script_autorun is True
    # Nothing is saved by the reset itself: it is an edit, waiting for OK.
    assert dialog.has_unapplied_edits() is True


# --- EAC parity-gap widgets ----------------------------------------------


def test_parity_gap_widgets_reflect_config(qapp: QApplication) -> None:
    config = Config(
        cover_art="complete",
        max_retries=9,
    )
    dialog = SettingsDialog(config)
    assert dialog._cover_art_combo.currentData() == "complete"
    assert dialog._max_retries_spin.value() == 9


def test_parity_gap_widgets_round_trip_through_to_config(
    qapp: QApplication,
) -> None:
    dialog = SettingsDialog(Config())
    dialog._cover_art_combo.setCurrentIndex(dialog._cover_art_combo.findData("file"))
    dialog._max_retries_spin.setValue(3)

    out = dialog.to_config()

    assert out.cover_art == "file"
    assert out.max_retries == 3


def test_cover_art_blank_option_maps_to_empty_string(
    qapp: QApplication,
) -> None:
    dialog = SettingsDialog(Config(cover_art="embed"))
    dialog._cover_art_combo.setCurrentIndex(dialog._cover_art_combo.findData(""))
    assert dialog.to_config().cover_art == ""


def test_cover_art_editable(qapp: QApplication) -> None:
    """Cover art is backend-independent (the GUI fetches it from the Cover Art
    Archive after the rip) — always editable."""
    dialog = SettingsDialog(Config())
    assert dialog._cover_art_combo.isEnabled() is True
    assert "Read-only:" not in dialog._cover_art_combo.toolTip()


def test_debug_logging_reflects_config_and_round_trips(qapp: QApplication) -> None:
    dialog = SettingsDialog(Config(debug_logging=True))
    assert dialog._debug_logging_check.isChecked() is True
    assert dialog.to_config().debug_logging is True
    # Off by default.
    default_dialog = SettingsDialog(Config())
    assert default_dialog._debug_logging_check.isChecked() is False
    assert default_dialog.to_config().debug_logging is False


# --- Input validation (visible errors + block-on-save) -------------------


# NOTE: a QWidget's isVisible() is False until its top-level window is shown, so
# these tests assert on isHidden() (which reflects our explicit setVisible calls
# regardless of whether the dialog was exec()'d) and on the banner text.


def test_valid_settings_show_no_validation_banner(qapp: QApplication) -> None:
    """A clean default config leaves the validation banner hidden and accepts."""
    from PySide6.QtWidgets import QDialog

    dialog = SettingsDialog(Config())
    assert dialog._validation_label.isHidden() is True
    assert dialog._validation_label.text() == ""
    dialog.accept()
    assert dialog.result() == QDialog.DialogCode.Accepted


def test_invalid_output_dir_shows_visible_error_during_edit(
    qapp: QApplication,
) -> None:
    """Typing a bad path surfaces the error banner as it changes (the
    'visible error during the settings change' requirement)."""
    dialog = SettingsDialog(Config())
    dialog._output_dir_edit.setText("relative/not/absolute")
    assert dialog._validation_label.isHidden() is False
    assert "absolute" in dialog._validation_label.text().lower()
    # The offending field is marked (non-empty stylesheet).
    assert dialog._output_dir_edit.styleSheet() != ""


def test_accept_blocked_while_an_input_is_invalid(qapp: QApplication) -> None:
    """OK must not save while a hard error stands — the dialog stays open."""
    from PySide6.QtWidgets import QDialog

    dialog = SettingsDialog(Config())
    dialog._track_template_edit.setText("")  # empty template is an error
    dialog.accept()
    assert dialog.result() != QDialog.DialogCode.Accepted
    assert dialog._validation_label.isHidden() is False


def test_fixing_the_error_clears_the_banner(qapp: QApplication) -> None:
    dialog = SettingsDialog(Config())
    dialog._output_dir_edit.setText("nope")  # error
    assert dialog._validation_label.isHidden() is False
    from pathlib import Path

    dialog._output_dir_edit.setText(str(Path.home()))  # valid absolute path
    assert dialog._validation_label.isHidden() is True
    assert dialog._output_dir_edit.styleSheet() == ""


def test_accept_logs_validation_errors(qapp: QApplication, caplog) -> None:
    """A blocked save logs the errors to the log file (for bug reports)."""
    import logging

    dialog = SettingsDialog(Config())
    dialog._track_template_edit.setText("")
    with caplog.at_level(logging.WARNING):
        dialog.accept()
    assert "track_template" in caplog.text


def test_a_blocked_save_logs_the_refused_value_not_only_its_name(
    qapp: QApplication, caplog
) -> None:
    """The log line a bug report greps for carries WHAT was refused, the same line
    the script verbs and the save-as-you-change controls write."""
    import logging

    dialog = SettingsDialog(Config())
    dialog._output_dir_edit.setText("nope")  # relative: an error
    with caplog.at_level(logging.WARNING):
        dialog.accept()
    lines = [
        r.getMessage()
        for r in caplog.records
        if r.getMessage().startswith("settings input refused: output_dir = ")
    ]
    assert len(lines) == 1, [r.getMessage() for r in caplog.records]
    assert lines[0].startswith("settings input refused: output_dir = 'nope' — ")


# --- Accessible names + validation announcements (a11y gap #4) ---------------


def test_composite_row_fields_have_accessible_names(qapp: QApplication) -> None:
    """Fields inside composite rows (edit + a picker button) get no
    QFormLayout auto-buddy, so they'd read as anonymous text boxes — and the
    three picker buttons (two alike) as indistinguishable — without explicit
    accessible names. Regression for the gap-#4 sweep fix."""
    from PySide6.QtWidgets import QPushButton

    dialog = SettingsDialog(Config())
    assert dialog._output_dir_edit.accessibleName() == "Output directory"
    assert dialog._metaflac_path_edit.accessibleName() == "metaflac path"
    assert dialog._offset_status_label.accessibleName() == "Read offset"
    browse_names = [
        b.accessibleName()
        for b in dialog.findChildren(QPushButton)
        if b.text() in {"Choose a folder…", "Choose a file…"}
    ]
    # Three Browse rows: output dir, library folder, metaflac path. The count is
    # asserted rather than a lower bound so a new composite row cannot be added
    # without someone reading this test and confirming its field got a name too.
    # (Four until 2026-09-24, when the test script moved to the script console,
    # its one home; five until `working_dir`, a directory left over from the
    # previous backend that nothing read, was removed on 2026-08-24.)
    assert len(browse_names) == 3
    # All named, all distinct — a screen reader can tell them apart.
    assert all(browse_names)
    assert len(set(browse_names)) == len(browse_names)


def test_validation_banner_announces_once_per_distinct_text(
    qapp: QApplication, monkeypatch
) -> None:
    """The live validation banner re-renders on every keystroke; the same
    issue text must be announced exactly once — and again only after the
    issues clear and come back (gap #4)."""
    heard: list[str] = []
    monkeypatch.setattr(
        "platterpus.ui.settings_dialog.announce",
        lambda _source, message: heard.append(message) or True,
    )
    dialog = SettingsDialog(Config())
    baseline = len(heard)  # construction validates once (a clean config: 0)

    dialog._track_template_edit.setText("%q bad token")  # invalid: unknown code
    first = list(heard[baseline:])
    dialog._track_template_edit.setText("%q bad token!")  # same issue text
    second = list(heard[baseline:])

    assert len(first) >= 1  # the error was announced…
    assert second == first  # …and not repeated while unchanged


def test_overread_toggle_round_trips(qapp: QApplication) -> None:
    """Settings → to_config carries the Overread (cyanrip -O) toggle, and the
    dialog reflects the incoming value. Off by default (EAC-baseline)."""
    dialog = SettingsDialog(Config())
    assert dialog._force_overread_check.isChecked() is False
    dialog._force_overread_check.setChecked(True)
    assert dialog.to_config().force_overread is True

    dialog2 = SettingsDialog(Config(force_overread=True))
    assert dialog2._force_overread_check.isChecked() is True
    # Honest UI: the tooltip must carry upstream's freeze caveat.
    assert "freeze" in dialog2._force_overread_check.toolTip()


def test_library_dir_round_trips(qapp: QApplication) -> None:
    """Settings → to_config carries the library folder; empty stays empty
    (feature off) and the field is validation-marked like the other dirs."""
    dialog = SettingsDialog(Config())
    assert dialog._library_dir_edit.text() == ""
    assert dialog.to_config().library_dir == ""

    dialog._library_dir_edit.setText("/music/library")
    assert dialog.to_config().library_dir == "/music/library"
    assert "library_dir" in dialog._validated_widgets


def test_rerip_offset_variant_round_trips(qapp: QApplication) -> None:
    """The 'also re-read offset-variant tracks' setting is ON by default (since
    2026-09-24), and both states survive Settings → to_config."""
    dialog = SettingsDialog(Config())
    assert dialog._rerip_offset_variant_check.isChecked() is True
    assert dialog.to_config().rerip_offset_variant is True

    dialog._rerip_offset_variant_check.setChecked(False)
    assert dialog.to_config().rerip_offset_variant is False

    dialog2 = SettingsDialog(Config(rerip_offset_variant=False))
    assert dialog2._rerip_offset_variant_check.isChecked() is False


def test_unticking_offset_variant_re_reads_leaves_every_preset(
    qapp: QApplication,
) -> None:
    """Every goal re-reads offset-variant tracks, so unticking it is a Custom rip.

    The Settings combo must say so rather than keep claiming Fast Verified — the
    goal label is the summary a user trusts instead of reading every control.
    """
    dialog = SettingsDialog(Config())
    assert dialog._goal_combo.currentData() == GOAL_FAST
    dialog._rerip_offset_variant_check.setChecked(False)
    assert dialog._goal_combo.currentData() == GOAL_CUSTOM
    assert goal_presets.detect_goal(dialog.to_config()) == GOAL_CUSTOM


# --- The form scrolls; the actions never do ------------------------------
#
# Real hardware, 2026-08-06: "i cant see more options now, go wider or scroll."
# The b11 labels widened the form, and the dialog's `minimumSizeHint` was
# **739 x 971** -- a QFormLayout's minimum is the sum of its 35 rows, so the
# dialog could not be made shorter by ANY means. On a 1080p desktop with a panel
# that does not fit, and Qt placed OK/Cancel below the bottom of the screen.
# `CenteredDialog` could not rescue it: it clamps a dialog's POSITION and
# deliberately never resizes ("slide `frame` (never resize it)").


def test_the_dialog_can_be_made_far_shorter_than_its_content(
    qapp: QApplication,
) -> None:
    """The measurement that IS the fix, and the one that fails on a revert.

    Before the scroll area this was 971 px — taller than the usable height of a
    1080p screen with a panel. The number matters more than the mechanism: any
    change that reintroduces a hard floor here puts the buttons off-screen again.
    """
    dialog = SettingsDialog(Config())
    floor = dialog.minimumSizeHint().height()
    assert floor <= 400, (
        f"the dialog cannot be shrunk below {floor} px tall; it must fit a "
        "laptop screen with the OK button reachable"
    )
    # Non-triviality: the CONTENT is still large. A collapsed floor achieved by
    # losing the form would pass the assertion above and be a much worse bug.
    # 775, not 800, since 2026-10-07: removing the inert "Re-compress FLACs" row
    # took the measured content from 818 px to 793 px (offscreen, PySide6
    # 6.11.2). The floor keeps the same 18 px of headroom it had, so losing any
    # further row still fails here.
    # Since TASKS R282 the groups are tabs, so the content is the four pages
    # together, each measured on its own (the page in view is only one of them).
    content = sum(
        dialog._groups.page(key).sizeHint().height() for key, _h, _s in GROUPS
    )
    assert content >= 775, f"the form is only {content} px tall — did rows vanish?"


def test_ok_and_cancel_stay_on_screen_when_the_dialog_is_constrained(
    qapp: QApplication,
) -> None:
    """Constrained, because an unconstrained layout tests nothing (§5.v).

    700x400 is smaller than any real screen would force, deliberately: if the
    actions survive that, they survive a netbook.
    """
    dialog = SettingsDialog(Config())
    # Constrained by the SCREEN since TASKS R282: the form is a `FitScrollArea`,
    # so the first show fits the window to its content and that height becomes
    # its floor (R259); a size set by hand before or after is grown back. A
    # screen too short for the content is what still makes it scroll: 464 px
    # less the 64 px margin leaves 400.
    dialog.available_screen_size = lambda: QSize(1024, 464)  # type: ignore[method-assign]  # test seam
    dialog.show()
    qapp.processEvents()
    assert dialog.height() <= 400
    try:
        box = dialog.findChild(QDialogButtonBox)
        assert box is not None
        assert box.geometry().bottom() <= dialog.height(), (
            f"the OK/Cancel row ends at y={box.geometry().bottom()} in a "
            f"{dialog.height()} px dialog — it is off the bottom"
        )
        # And the form really did scroll rather than being clipped away.
        assert dialog._form_scroll.verticalScrollBar().maximum() > 0, (
            "nothing scrolls, so the rows below the fold are simply unreachable"
        )
    finally:
        dialog.close()


def test_the_actions_are_outside_the_scroll_area(qapp: QApplication) -> None:
    """Placement, not just current geometry — geometry is a consequence.

    A validation error that scrolled out of view would defeat the rule it exists
    to serve, and an OK button that scrolls away is this bug one level down.
    """
    dialog = SettingsDialog(Config())
    scroll = dialog._form_scroll
    box = dialog.findChild(QDialogButtonBox)
    assert box is not None
    assert not scroll.isAncestorOf(box)
    assert not scroll.isAncestorOf(dialog._validation_label)
    # ...while the form itself IS inside it (otherwise nothing was achieved).
    assert scroll.isAncestorOf(dialog._goal_combo)


def test_nesting_the_form_did_not_break_the_attribute_api(
    qapp: QApplication,
) -> None:
    """The new state this fix creates: every widget gained a parent.

    Tests and Qt signal wiring both reach these as `window._x` / `dialog._x`
    (CLAUDE.md's mixin rule exists for the same reason), so a reparent that broke
    the names would break far more than the layout.
    """
    dialog = SettingsDialog(Config())
    for name in (
        "_goal_combo",
        "_naming_combo",
        "_format_combo",
        "_cover_art_combo",
        "_read_speed_mode_combo",
        "_output_dir_edit",
        "_ctdb_verify_check",
        "_secure_rerip_spin",
        "_naming_preview",
    ):
        widget = getattr(dialog, name, None)
        assert widget is not None, f"{name} is gone"
        assert dialog._form_scroll.isAncestorOf(widget), f"{name} left the form"
    # The round-trip still works, which is what the dialog is actually for.
    assert dialog.to_config().output_format == "flac"


def test_the_opening_size_never_exceeds_the_screen(qapp: QApplication) -> None:
    """Pure arithmetic, so CI's virtual screen cannot make it vacuous.

    The window-default fix was measured on an 800x800 virtual screen where two
    different defaults clamped identically and a revert therefore PASSED
    (docs/testing.md §5.v). Overriding the screen size is how this one avoids
    that: the assertion is about the clamp, not about whatever CI happens to have.
    """
    dialog = SettingsDialog(Config())
    for width, height in ((1920, 1035), (1366, 768), (1280, 720), (1024, 600)):
        dialog.available_screen_size = lambda w=width, h=height: QSize(w, h)  # type: ignore[method-assign]  # test seam
        size = dialog._opening_size()
        assert size.width() <= width, f"{size.width()} > screen width {width}"
        assert size.height() <= height, f"{size.height()} > screen height {height}"
        # Floor: a clamp that returned 1x1 would satisfy the two lines above.
        assert size.width() >= 320 and size.height() >= 240


def test_the_opening_size_is_the_form_not_the_scroll_areas_own_hint(
    qapp: QApplication,
) -> None:
    """The trap a scroll area sets, pinned.

    `QScrollArea.sizeHint()` is small and arbitrary *by design* — it is meant to
    be smaller than its content. Sizing the dialog from `self.sizeHint()` opened
    it at 526x414 showing about a third of the form: the original complaint
    inverted, not fixed. On a screen with room, the dialog must open at the
    form's size.
    """
    dialog = SettingsDialog(Config())
    dialog.available_screen_size = lambda: QSize(3840, 2160)  # type: ignore[method-assign]  # test seam
    opened = dialog._opening_size()
    content = dialog._form_scroll.widget().sizeHint()
    assert opened.height() >= content.height(), (
        f"opens {opened.height()} px tall for {content.height()} px of form — "
        "it would scroll on a screen with plenty of room"
    )
    assert opened.width() >= content.width()


def test_settings_carries_over_everything_it_does_not_edit(
    qapp: QApplication,
) -> None:
    """The relation behind `APP_STATE_FIELDS` and the home table, by behaviour.

    `to_config` reads a widget for exactly the settings homed in Settings and
    carries every other field through from the config it opened with: the app's
    own bookkeeping, and each setting another window edits. If those two sets
    drift, OK starts writing a value this window never showed.
    """
    import dataclasses

    from platterpus.config import APP_STATE_FIELDS
    from platterpus.ui.setting_homes import SETTINGS, fields_homed_in
    from platterpus.user_settings import user_setting_names

    dialog = SettingsDialog(Config())
    edited = set(dialog.widget_values())
    assert edited == fields_homed_in(SETTINGS)
    homed_elsewhere = set(user_setting_names()) - edited
    carried = {f.name for f in dataclasses.fields(Config)} - edited
    assert carried == set(APP_STATE_FIELDS) | homed_elsewhere
    # And carried really means carried: a distinctive value survives untouched.
    opened = Config(read_offset=321, update_channel="beta", host_setup_prompted=True)
    out = SettingsDialog(opened).to_config()
    assert (out.read_offset, out.update_channel, out.host_setup_prompted) == (
        321,
        "beta",
        True,
    )


def test_a_problem_with_a_setting_homed_elsewhere_does_not_block_ok(
    qapp: QApplication, tmp_path: Path
) -> None:
    """A startup script that has since been deleted is the console's to report.

    Settings cannot show it or fix it, so refusing OK over it would be a trap:
    the user would face an error about a control that is not in this window.
    """
    from PySide6.QtWidgets import QDialog

    gone = tmp_path / "deleted-script.txt"
    dialog = SettingsDialog(Config(test_script_path=str(gone)))
    assert dialog._validation_label.isHidden() is True
    dialog.accept()
    assert dialog.result() == QDialog.DialogCode.Accepted


def test_an_impossible_retry_pair_is_shown_while_it_is_set_and_blocks_ok(
    qapp: QApplication, caplog
) -> None:
    """Two spin boxes can make a pair no rip can satisfy; the dialog must say so.

    Max retries at 2 with the default 2 extra matching reads: the re-read needs
    three identical reads and cyanrip may read a track only twice.
    """
    import logging

    from PySide6.QtWidgets import QDialog

    dialog = SettingsDialog(Config())
    assert dialog._validation_label.isHidden() is True
    dialog._max_retries_spin.setValue(2)
    # Visible during the change, not only on OK.
    assert dialog._validation_label.isHidden() is False
    banner = dialog._validation_label.text()
    assert "must be more than" in banner
    # Reported on both fields, listed once.
    assert banner.count("must be more than") == 1, banner
    assert dialog._max_retries_spin.styleSheet() != ""
    assert dialog._secure_rerip_spin.styleSheet() != ""
    with caplog.at_level(logging.WARNING):
        dialog.accept()
    assert dialog.result() != QDialog.DialogCode.Accepted
    assert "max_retries" in caplog.text
    # Fixing EITHER half clears it: here, the re-read side.
    dialog._secure_rerip_spin.setValue(1)
    assert "must be more than" not in dialog._validation_label.text()
    dialog._secure_rerip_spin.setValue(2)
    dialog._max_retries_spin.setValue(5)
    assert dialog._validation_label.isHidden() is True
    assert dialog._max_retries_spin.styleSheet() == ""


# --- Groups, the Goal's marks and the narrow window (TASKS R180) -------------
#
# The end-user UX review of 0.7.127: S1 (one 33-row form, presets that do not
# show what they set), S2 (the read offset a sentence pointing three menus
# deep) and L3 (Settings scrolled sideways).


def _row_label(dialog: SettingsDialog, widget: QWidget) -> str:
    """The text in the label column of ``widget``'s row, or "" for none."""
    for key, _heading, _sentence in GROUPS:
        form = dialog._groups.form(key)
        current: QWidget | None = widget
        while current is not None:
            row = form_row(form, current)
            if row is not None:
                item = form.itemAt(row, QFormLayout.ItemRole.LabelRole)
                label = item.widget() if item is not None else None
                return label.text() if isinstance(label, QLabel) else ""
            current = current.parentWidget()
    raise AssertionError(f"{widget!r} is in no group")


def test_every_setting_settings_edits_sits_in_one_of_the_four_groups(
    qapp: QApplication,
) -> None:
    """No setting was lost in the regrouping: each control homed in Settings
    is on the page, under a heading, except the Goal, which heads the page."""
    dialog = SettingsDialog(Config())
    owned = fields_homed_in(SETTINGS)
    assert len(owned) >= 25, f"only {len(owned)} settings found to check"
    placed = {
        field: dialog._groups.section_of(getattr(dialog, SETTING_HOMES[field].control))
        for field in owned
    }
    assert placed.pop("rip_goal") is None  # above the groups, on purpose
    assert all(placed.values()), [f for f, g in placed.items() if g is None]
    assert set(placed.values()) == {key for key, _h, _s in GROUPS}
    # Where the review asked for things: the raw templates and the metaflac
    # path behind Advanced; the format in Output; the re-reads in Accuracy.
    for field in (
        "track_template",
        "disc_template",
        "track_template_unknown",
        "disc_template_unknown",
        "metaflac_path",
    ):
        assert placed[field] == ADVANCED, field
    assert placed["output_format"] == OUTPUT
    assert placed["secure_rerip_matches"] == ACCURACY
    assert placed["auto_eject_after_rip"] == AFTER_RIP


def test_a_tab_holding_a_row_a_goal_sets_carries_the_mark(qapp: QApplication) -> None:
    """The Goal sits above the tabs and changes rows on two of them (TASKS R282):
    the tab titles say where. Derived from the rows, so a goal field moved to
    another tab moves the mark with it."""
    dialog = SettingsDialog(Config())
    holding = {
        dialog._groups.section_of(widget) for widget in dialog._goal_set_controls()
    }
    holding.discard(None)
    assert len(holding) >= 2, f"floor: a goal sets rows on two tabs, got {holding}"
    for key, _heading, _sentence in GROUPS:
        marked = dialog._groups.title(key).endswith(GOAL_MARK)
        assert marked == (key in holding), (key, dialog._groups.title(key))


def test_every_setting_key_is_still_saved_after_the_regrouping(
    qapp: QApplication,
) -> None:
    """The keys OK saves are the ones the home table gives Settings, and an
    edit to a control in each group still reaches the saved config."""
    dialog = SettingsDialog(Config())
    assert set(dialog.widget_values()) == fields_homed_in(SETTINGS)
    dialog._output_dir_edit.setText("/music/out")  # Output
    dialog._ctdb_repair_check.setChecked(False)  # Accuracy
    dialog._notify_check.setChecked(False)  # After a rip
    dialog._metaflac_path_edit.setText("/usr/bin/metaflac")  # Advanced
    saved = dialog.user_edits_applied_to(Config())
    assert saved.output_dir == "/music/out"
    assert saved.ctdb_repair_after_rip is False
    assert saved.notify_on_completion is False
    assert saved.metaflac_path == "/usr/bin/metaflac"


def test_each_group_is_a_tab_with_one_sentence(qapp: QApplication) -> None:
    """TASKS R282 (gap G9, the owner's word of 2026-12-09): the four groups are
    tabs, the Goal above them; each tab still opens with its one sentence."""
    dialog = SettingsDialog(Config())
    titles = [
        dialog._groups.title(key).removesuffix(f" {GOAL_MARK}")
        for key, _h, _s in GROUPS
    ]
    assert titles == ["Output", "Accuracy", "After a rip", "Advanced"]
    assert dialog._tabs.count() == len(GROUPS)
    # The Goal is above the tabs, not on one of them.
    assert not dialog._tabs.isAncestorOf(dialog._goal_combo)
    for key, _heading, _sentence in GROUPS:
        assert dialog._tabs.isAncestorOf(dialog._groups.page(key))
    texts = {label.text() for label in dialog.findChildren(QLabel)}
    for _key, _heading, sentence in GROUPS:
        assert sentence in texts
    assert (
        "Where finished rips go, what they are called, and what each one holds."
        in texts
    )
    assert (
        "How the disc is read and checked. These decide whether a rip is "
        "bit-perfect, and whether you can prove it." in texts
    )


def test_exactly_the_rows_a_goal_sets_carry_the_mark(qapp: QApplication) -> None:
    """◆ before each row a preset sets: in the label column for a row with a
    label, and at the start of the box's own text for a checkbox row with
    none (a lone ◆ in the label column wrapped onto a line of its own at
    560 px, the owner's screenshots of 2026-11-23); and before no other row."""
    dialog = SettingsDialog(Config())
    goal_controls = dialog._goal_set_controls()
    assert len(goal_controls) == len(dataclasses.fields(goal_presets.GoalPreset))
    for widget in goal_controls:
        assert _mark_text(dialog, widget).startswith("◆"), widget.objectName()
        assert "goal sets" in widget.accessibleDescription()
    # A checkbox row has no label: the mark leads the box's text, and no label
    # column entry holds a mark alone.
    box = dialog._verify_every_track_check
    assert box.text().startswith("◆ Verify every track"), box.text()
    assert _row_label(dialog, box) == ""
    assert _row_label(dialog, dialog._format_combo) == "◆ Output format:"
    others = [
        getattr(dialog, SETTING_HOMES[field].control)
        for field in fields_homed_in(SETTINGS) - {"rip_goal"}
    ]
    unmarked = [w for w in others if w not in goal_controls]
    assert len(unmarked) >= 15, "too few unmarked rows to check"
    for widget in unmarked:
        assert not _mark_text(dialog, widget).startswith("◆"), widget.objectName()
    # Restore Defaults rebuilds no row, so it cannot mark one twice.
    dialog.restore_defaults()
    assert _row_label(dialog, dialog._format_combo) == "◆ Output format:"
    assert not box.text().startswith("◆ ◆")


def _mark_text(dialog: SettingsDialog, widget: QWidget) -> str:
    """Where a row's ◆ would be: its label, or a label-less checkbox's text."""
    label = _row_label(dialog, widget)
    if not label and isinstance(widget, QCheckBox):
        return widget.text()
    return label


def test_the_goal_line_says_custom_and_why_when_a_marked_row_changes(
    qapp: QApplication,
) -> None:
    dialog = SettingsDialog(Config())
    line = dialog._goal_status_label
    assert line.text() == GOAL_KEY_TEXT
    assert line.textFormat() == Qt.TextFormat.PlainText
    dialog._format_combo.setCurrentIndex(dialog._format_combo.findData("wavpack"))
    assert dialog._goal_combo.currentData() == GOAL_CUSTOM
    assert line.text() == (
        "ⓘ Custom: Output format differs from Fast verified. ◆ marks the "
        "options a goal sets, and the tabs they are on. Change one and the goal "
        "becomes Custom."
    )
    # A second change while already Custom joins the sentence.
    dialog._ctdb_verify_check.setChecked(False)
    assert "Output format and CTDB differ from Fast verified." in line.text()
    # Picking a goal again puts the key back.
    dialog._goal_combo.setCurrentIndex(dialog._goal_combo.findData(GOAL_ARCHIVAL))
    assert line.text() == GOAL_KEY_TEXT
    # Restore Defaults sets the goal quietly; the line follows it anyway.
    dialog._format_combo.setCurrentIndex(dialog._format_combo.findData("wav"))
    dialog.restore_defaults()
    assert line.text() == GOAL_KEY_TEXT


def test_the_offset_row_names_the_one_home_and_sits_on_accuracy(
    qapp: QApplication,
) -> None:
    """The row opens nothing (TASKS R348): it names where the offset is changed."""
    from platterpus.drive_profiles import Confidence, OffsetRecord, OffsetSource
    from platterpus.offset_config import offset_for_drive
    from platterpus.ui.setting_homes import home_path

    record = OffsetRecord(48, OffsetSource.ACCURATERIP_LIST, Confidence.MEDIUM)
    dialog = SettingsDialog(
        Config(), drive_offset=offset_for_drive(record, apply_offsets=True)
    )
    assert "+48 samples" in dialog._offset_status_label.text()
    assert home_path("read_offset") in dialog._offset_status_label.text()
    assert dialog._groups.section_of(dialog._offset_status_label) == ACCURACY
    assert not hasattr(dialog, "_drive_setup_button")


def _shown_at(dialog: SettingsDialog, width: int, height: int) -> None:
    dialog.show()
    dialog.resize(width, height)
    for _ in range(3):
        QApplication.processEvents()


def test_a_560_px_window_wraps_rows_instead_of_scrolling_sideways(
    qapp: QApplication,
) -> None:
    """L3: at 560 px the page scrolled 201 px sideways (measured on the code
    before R180, offscreen, PySide6 6.11.1). Now nothing is wider than the
    viewport, so there is no horizontal range at all. Measured in DejaVu Sans,
    CI's only font: in this session's Inter the Goal dropdown fitted, and in
    DejaVu Sans it needed 13 px more than the window had, so a test run in the
    wider font is the one that can fail."""
    from PySide6.QtGui import QFont

    before = qapp.font()
    qapp.setFont(QFont("DejaVu Sans", 10))
    dialog = SettingsDialog(Config())
    try:
        _shown_at(dialog, 560, 700)
        assert dialog.width() == 560
        scroll = dialog._form_scroll
        assert scroll.horizontalScrollBar().maximum() == 0
        page = scroll.widget()
        assert page is not None
        assert page.minimumSizeHint().width() <= scroll.viewport().width()
        # Non-vacuous: the page still scrolls the other way, so it was laid out.
        assert scroll.verticalScrollBar().maximum() > 0
    finally:
        dialog.close()
        qapp.setFont(before)


def test_a_save_refused_for_a_bad_value_shows_that_fields_tab_and_field(
    qapp: QApplication,
) -> None:
    """The banner is always on screen; the field it names may be on another tab,
    Advanced (TASKS R282). A refused OK brings that tab to the front, the field
    into view, and the cursor into it."""
    from PySide6.QtWidgets import QDialog

    dialog = SettingsDialog(Config())
    try:
        _shown_at(dialog, 560, 420)
        field = dialog._disc_template_unknown_edit
        # The premise: the field is on Advanced, a tab not in view (TASKS R282).
        assert dialog._groups.section_of(field) == ADVANCED
        assert dialog._tabs.currentWidget() is not dialog._groups.page(ADVANCED)
        assert not field.isVisible(), "the field already showed; nothing to prove"
        field.blockSignals(True)  # so only the refusal shows it, not an edit
        field.setText("")
        field.blockSignals(False)
        dialog.accept()
        QApplication.processEvents()
        assert dialog.result() != QDialog.DialogCode.Accepted
        assert dialog._tabs.currentWidget() is dialog._groups.page(ADVANCED)
        assert field.isVisible()
        viewport = dialog._form_scroll.viewport()
        top = field.mapTo(viewport, field.rect().topLeft()).y()
        assert 0 <= top and top + field.height() <= viewport.height()
        assert field.hasFocus() or QApplication.focusWidget() is field
    finally:
        dialog.close()


# --- CTDB submission (TASKS R43, the owner's answers of 2026-12-16) ----------------


def test_the_send_to_ctdb_row_is_there_off_greyed_and_says_what_ctdb_keeps(
    qapp: QApplication,
) -> None:
    """Off by default ("Off until the proof passes"), greyed while the code's gate
    is shut, and the visible note names the three things CTDB keeps (the owner's
    "Random, made once per install") and that sending is not available yet."""
    dialog = SettingsDialog(Config())
    box = dialog._ctdb_submit_check
    assert box.isChecked() is False
    assert box.isEnabled() is False
    note = dialog._ctdb_submit_note.text()
    for words in (
        "IP address",
        "random ID made once for this install",
        "never taken from your computer",
        "drive's name",
        "Not available in this version",
    ):
        assert words in note, words
    assert dialog._ctdb_submit_note.textFormat() == Qt.TextFormat.PlainText
    assert dialog.to_config().ctdb_submit_after_rip is False


def test_the_row_keeps_a_saved_value_and_opens_with_the_gate(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    from platterpus.ctdb import submission_gate

    assert (
        SettingsDialog(Config(ctdb_submit_after_rip=True))
        .to_config()
        .ctdb_submit_after_rip
    )
    monkeypatch.setattr(submission_gate, "SUBMISSION_ALLOWED", True)
    assert SettingsDialog(Config())._ctdb_submit_check.isEnabled() is True
