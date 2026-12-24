"""Tests for platterpus.config.

Monkeypatches the CONFIG_PATH and CONFIG_DIR module attributes so each
test gets an isolated tmp directory and the user's real ~/.config is
never touched.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from platterpus import config as config_module
from platterpus.config import SCHEMA_VERSION


def _redirect_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point the config module at tmp_path. Returns the redirected file path."""
    config_file = tmp_path / "config.toml"
    monkeypatch.setattr(config_module, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(config_module, "CONFIG_PATH", config_file)
    return config_file


def test_config_has_no_retired_backend_fields() -> None:
    """Regression guard for the previous backend's removal (KDD-18): the config
    dataclass must not carry the retired fields that only it used. If one creeps
    back, some dead code is reading it — fail here, loudly."""
    import dataclasses

    field_names = {f.name for f in dataclasses.fields(config_module.Config)}
    # NOTE: "force_overread" left this retired set on 2026-07-21 — the name is
    # legitimately back as a LIVE, cyanrip-native field (the Settings
    # "Overread" toggle → cyanrip -O), not the dead previous-backend plumbing
    # this guard exists to catch.
    # These are the real retired key names, so they stay spelled as they were.
    retired = {
        "ripper_backend",
        "whipper_path",
        "continue_on_cdr",
        "keep_going",
    }
    leaked = field_names & retired
    assert not leaked, f"retired backend config field(s) reappeared: {leaked}"


def test_load_ignores_unknown_legacy_keys(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An upgrading user's config.toml still has the previous backend's keys; load()
    must drop them silently rather than choke (mirrors the real 0.4.0→0.4.1
    upgrade, where the log showed 'unknown config keys ignored: …')."""
    config_file = _redirect_config(tmp_path, monkeypatch)
    # A real pre-0.4.1 config: the key names and the backend value are the ones
    # older versions actually wrote.
    config_file.write_text(
        'schema_version = 1\nread_offset = 667\nripper_backend = "whipper"\n'
        'whipper_path = "/x"\nkeep_going = true\n',
        encoding="utf-8",
    )

    cfg = config_module.load()  # must not raise

    assert cfg.read_offset == 667  # the still-valid key survived
    assert not hasattr(cfg, "ripper_backend")


def test_an_old_config_carrying_the_removed_unsafe_opt_in_loads_quietly(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """`test_script_allow_unsafe` was removed with the unbuilt `eval`/`call`
    verbs (maintainer, 2026-09-30), and every config saved while it existed
    carries it, usually as `false`.

    It is a RETIRED key, so it is dropped the way an unknown one is, but logged
    at DEBUG rather than WARNING: the warning would be about our decision, aimed
    at a user who can do nothing with it, in the log we ask them to send us.
    """
    import logging

    config_file = _redirect_config(tmp_path, monkeypatch)
    config_file.write_text(
        "test_script_allow_unsafe = true\ntest_script_autorun = true\n",
        encoding="utf-8",
    )
    assert "test_script_allow_unsafe" in config_module.RETIRED_CONFIG_KEYS
    assert not hasattr(config_module.Config(), "test_script_allow_unsafe")
    with caplog.at_level(logging.DEBUG, logger=config_module.log.name):
        cfg = config_module.load()
    assert cfg.test_script_autorun is True, "the rest of the file was not read"
    warned = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert not warned, [r.getMessage() for r in warned]
    assert any(
        "retired" in r.getMessage() and "test_script_allow_unsafe" in r.getMessage()
        for r in caplog.records
    ), "the retired key was not named at DEBUG either"


def test_save_preserves_newer_binary_keys(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Forward-compatibility: an OLDER binary loading a config written by a NEWER
    one drops the unknown keys in memory, but a subsequent save() must NOT drop
    them from disk (that would silently reset the newer version's settings on a
    downgrade round-trip). It must also keep the newer schema_version."""
    import tomllib

    config_file = _redirect_config(tmp_path, monkeypatch)
    config_file.write_text(
        'schema_version = 99\nread_offset = 667\nfuture_only_key = "keepme"\n',
        encoding="utf-8",
    )

    cfg = config_module.load()  # older binary: future key not in the dataclass
    assert not hasattr(cfg, "future_only_key")

    config_module.save(cfg)  # ...but the round-trip must preserve it on disk

    raw = tomllib.loads(config_file.read_text(encoding="utf-8"))
    assert raw["future_only_key"] == "keepme"  # newer key survived the save
    assert raw["schema_version"] == 99  # newer schema not downgraded
    assert raw["read_offset"] == 667


def test_save_leaves_no_temp_and_round_trips(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """save() writes durably+atomically via atomic_write: the real file exists,
    no stray .tmp is left behind, and the value round-trips."""
    config_file = _redirect_config(tmp_path, monkeypatch)
    config_module.save(config_module.Config(read_offset=667, override_read_offset=True))
    assert config_file.exists()
    assert not (tmp_path / "config.toml.tmp").exists()
    assert config_module.load().read_offset == 667


def test_first_load_creates_defaults(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When the file is missing, load() writes defaults and returns them."""
    config_file = _redirect_config(tmp_path, monkeypatch)
    assert not config_file.exists()

    cfg = config_module.load()

    assert config_file.exists()
    assert cfg.schema_version == SCHEMA_VERSION
    assert cfg.auto_launch_picard is False
    assert cfg.read_offset == 0


def test_save_then_load_roundtrip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Modifying and saving persists; the next load sees the change."""
    _redirect_config(tmp_path, monkeypatch)

    cfg = config_module.load()
    cfg.read_offset = 667
    cfg.auto_launch_picard = True
    config_module.save(cfg)

    reloaded = config_module.load()
    assert reloaded.read_offset == 667
    assert reloaded.auto_launch_picard is True


def test_auto_eject_defaults_off_and_round_trips(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _redirect_config(tmp_path, monkeypatch)

    cfg = config_module.load()
    assert cfg.auto_eject_after_rip is False  # default

    cfg.auto_eject_after_rip = True
    config_module.save(cfg)
    assert config_module.load().auto_eject_after_rip is True


def test_debug_logging_defaults_off_and_round_trips(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _redirect_config(tmp_path, monkeypatch)

    cfg = config_module.load()
    assert cfg.debug_logging is False  # default off

    cfg.debug_logging = True
    config_module.save(cfg)
    assert config_module.load().debug_logging is True


def test_ctdb_verify_defaults_on_and_round_trips(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _redirect_config(tmp_path, monkeypatch)

    cfg = config_module.load()
    # On by default (0.4.5): full verification of the master for every format.
    assert cfg.ctdb_verify_after_rip is True

    cfg.ctdb_verify_after_rip = False
    config_module.save(cfg)
    assert config_module.load().ctdb_verify_after_rip is False


def test_verify_flac_defaults_on_and_round_trips(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _redirect_config(tmp_path, monkeypatch)

    cfg = config_module.load()
    assert cfg.verify_flac_after_rip is True  # default ON (archival integrity)

    cfg.verify_flac_after_rip = False
    config_module.save(cfg)
    assert config_module.load().verify_flac_after_rip is False


@pytest.mark.parametrize("stored", ["false", "true"])
def test_an_old_config_carrying_the_removed_recompress_setting_loads_quietly(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    stored: str,
) -> None:
    """`recompress_flac_after_rip` was removed on 2026-10-07 (the maintainer:
    the "Re-compress FLACs" box was inert with cyanrip and did nothing).

    Every config.toml saved since 2026-06-23 carries the key — `false` by default,
    `true` for anyone who once picked the Archival goal, whose preset set it. Both
    must load with the rest of the file read, NO warning (the key is retired, not
    unknown) and NO reset notice: nothing about the user's real settings changed,
    so a dialog saying "your settings were reset" would be a false alarm.

    The file is written the way an older Platterpus wrote it — the retired key
    among real ones — rather than as a one-line fixture, so "the rest of the file
    was read" is a claim about neighbours of the key, not about an empty file.
    """
    import logging

    config_file = _redirect_config(tmp_path, monkeypatch)
    config_file.write_text(
        f"schema_version = {SCHEMA_VERSION}\n"
        "verify_flac_after_rip = false\n"
        f"recompress_flac_after_rip = {stored}\n"
        # `false`, the NON-default since 2026-11-12: a neighbour written at its
        # default could not tell "read" from "fell back to the default".
        "write_eac_log_after_rip = false\n"
        "read_offset = 667\n",
        encoding="utf-8",
    )
    assert "recompress_flac_after_rip" in config_module.RETIRED_CONFIG_KEYS
    assert not hasattr(config_module.Config(), "recompress_flac_after_rip")

    with caplog.at_level(logging.DEBUG, logger=config_module.log.name):
        cfg = config_module.load()

    # The neighbours of the retired key were read — a load that discarded the
    # whole file (the corrupt-config path) would leave all three at default.
    assert cfg.verify_flac_after_rip is False
    assert cfg.write_eac_log_after_rip is False
    assert cfg.read_offset == 667
    assert not hasattr(cfg, "recompress_flac_after_rip")
    # No reset notice, and nothing backed up as unreadable.
    assert config_module.take_load_resets() == []
    assert not config_file.with_suffix(".bad").exists()
    warned = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert not warned, [r.getMessage() for r in warned]
    # Named at DEBUG as a retired key, so the drop is not silent either.
    assert any(
        "retired" in r.getMessage() and "recompress_flac_after_rip" in r.getMessage()
        for r in caplog.records
    ), "the retired key was not named at DEBUG"


def test_output_format_defaults_flac_and_round_trips(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _redirect_config(tmp_path, monkeypatch)

    cfg = config_module.load()
    # Default stays FLAC — the lossless archival master (Critical Rule #4);
    # WavPack/MP3/WAV are derived from it when selected (KDD-22).
    assert cfg.output_format == "flac"
    assert cfg.mp3_vbr_quality == 0

    cfg.output_format = "mp3"
    cfg.mp3_vbr_quality = 2
    config_module.save(cfg)
    reloaded = config_module.load()
    assert reloaded.output_format == "mp3"
    assert reloaded.mp3_vbr_quality == 2


def test_save_is_atomic_no_tmp_left_behind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The temp file used during atomic write must not survive a successful save."""
    config_file = _redirect_config(tmp_path, monkeypatch)

    cfg = config_module.load()
    config_module.save(cfg)

    tmp_file = config_file.with_suffix(".tmp")
    assert not tmp_file.exists(), "temp file leaked after successful save"


def test_unknown_keys_are_dropped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A newer file with extra keys loads without crashing in an older binary."""
    config_file = _redirect_config(tmp_path, monkeypatch)
    # Hand-write a config with one known key and one future key.
    config_file.write_text(
        'schema_version = 1\nread_offset = 100\nfuture_key_not_in_v1 = "value"\n'
    )

    cfg = config_module.load()

    assert cfg.read_offset == 100
    # The unknown key didn't sneak onto the dataclass.
    assert not hasattr(cfg, "future_key_not_in_v1")


def test_v1_untouched_templates_ride_chain_to_current_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A v1 config still holding the v1 default templates rides the whole
    migration chain (v1→v2→v3) to the current clean Artist/Album/## - Title
    default on load."""
    config_file = _redirect_config(tmp_path, monkeypatch)
    config_file.write_text(
        'schema_version = 1\ntrack_template = "%A - %d/%t. %a - %n"\n'
    )

    cfg = config_module.load()

    assert cfg.schema_version == SCHEMA_VERSION
    assert cfg.track_template == "%A/%d/%t - %n"
    # The unknown-disc template fills in from its default (absent in v1).
    assert cfg.track_template_unknown == "%A/%d/%t - %n"


@pytest.mark.parametrize(
    ("saved", "loaded"),
    [
        # The old default, which `save()` wrote into every config on disk.
        ("Unknown Artist/Unknown Album/%t - Track %t", "%A/%d/%t - %n"),
        # One somebody typed: kept, and from here on it is used.
        ("Unsorted/%d/%n", "Unsorted/%d/%n"),
    ],
)
def test_a_v9_unknown_disc_pattern_is_carried_to_one_that_works(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    saved: str,
    loaded: str,
) -> None:
    """TASKS R430: no rip read this setting before v10, so its old default, whose
    folder is the literal words "Unknown Album", must not start taking effect."""
    config_file = _redirect_config(tmp_path, monkeypatch)
    config_file.write_text(
        "schema_version = 9\n"
        f'track_template_unknown = "{saved}"\n'
        'disc_template_unknown = "Unknown Artist/Unknown Album/Unknown Album"\n'
    )
    with caplog.at_level("WARNING"):
        cfg = config_module.load()
    assert cfg.track_template_unknown == loaded
    assert not hasattr(cfg, "disc_template_unknown")
    assert "disc_template_unknown" not in caplog.text, "a setting we removed, warned of"


@pytest.mark.parametrize(
    ("version", "saved"),
    [
        (1, "%A - %d/%A - %d"),
        (3, "%A/%d (%y)/%d"),
        (9, "%A/%d/%d"),
        (9, "/my own/%d"),
    ],
)
def test_a_saved_disc_template_loads_without_a_warning(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    version: int,
    saved: str,
) -> None:
    """TASKS R431: every settings file written before v10 carries this line, a
    default, a scheme's or one somebody typed. No rip read it, so it is dropped
    without a word, and nothing beside it is reset."""
    config_file = _redirect_config(tmp_path, monkeypatch)
    config_file.write_text(
        f"schema_version = {version}\n"
        'track_template = "mine/%t %n"\n'
        f'disc_template = "{saved}"\n'
    )
    with caplog.at_level("WARNING"):
        cfg = config_module.load()
    assert not hasattr(cfg, "disc_template")
    assert cfg.track_template == "mine/%t %n"
    assert cfg.schema_version == SCHEMA_VERSION
    assert "disc_template" not in caplog.text, "a setting we removed, warned of"


def test_v2_cluttered_default_upgrades_to_clean_v3(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A v2 config still on the cluttered default template (repeated
    album/artist + trailing date) auto-upgrades to the clean v3 default."""
    config_file = _redirect_config(tmp_path, monkeypatch)
    config_file.write_text(
        'schema_version = 2\ntrack_template = "%A/%d/%t - %n - %d - %A - %y"\n'
    )

    cfg = config_module.load()

    assert cfg.schema_version == SCHEMA_VERSION
    assert cfg.track_template == "%A/%d/%t - %n"


def test_migration_preserves_custom_templates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A user who hand-edited their template keeps it through every upgrade."""
    config_file = _redirect_config(tmp_path, monkeypatch)
    config_file.write_text('schema_version = 1\ntrack_template = "my/custom/%t %n"\n')

    cfg = config_module.load()

    assert cfg.schema_version == SCHEMA_VERSION
    assert cfg.track_template == "my/custom/%t %n"


def test_v3_year_preset_upgrades_to_year_only_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A v3 config on a year-in-folder preset (which used %y = the full date)
    auto-upgrades to the year-only %Y form introduced in v4."""
    config_file = _redirect_config(tmp_path, monkeypatch)
    config_file.write_text(
        'schema_version = 3\ntrack_template = "%A/%d (%y)/%t - %n"\n'
    )

    cfg = config_module.load()

    assert cfg.schema_version == SCHEMA_VERSION
    assert cfg.track_template == "%A/%d (%Y)/%t - %n"


def test_v3_year_preset_migration_leaves_custom_templates_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The v3→v4 year-token upgrade only touches an exact old preset template —
    a hand-edited one that happens to contain %y is left untouched."""
    config_file = _redirect_config(tmp_path, monkeypatch)
    config_file.write_text('schema_version = 3\ntrack_template = "%A - %d - %y/%t"\n')

    cfg = config_module.load()

    assert cfg.schema_version == SCHEMA_VERSION
    assert cfg.track_template == "%A - %d - %y/%t"


def test_read_speed_defaults_and_round_trip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _redirect_config(tmp_path, monkeypatch)

    cfg = config_module.load()
    # Default = the adaptive ladder, starting at the drive's max (0).
    assert cfg.read_speed_mode == "auto_ladder"
    assert cfg.read_speed == 0

    cfg.read_speed_mode = "fixed"
    cfg.read_speed = 8
    config_module.save(cfg)
    reloaded = config_module.load()
    assert reloaded.read_speed_mode == "fixed"
    assert reloaded.read_speed == 8


def test_v4_config_upgrades_to_v5_with_read_speed_defaults(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A v4 config (no read-speed fields) loads at the current schema with the
    adaptive-ladder defaults filled in — no value transform needed."""
    config_file = _redirect_config(tmp_path, monkeypatch)
    config_file.write_text("schema_version = 4\n")

    cfg = config_module.load()

    assert cfg.schema_version == SCHEMA_VERSION
    assert cfg.read_speed_mode == "auto_ladder"
    assert cfg.read_speed == 0


def test_secure_rerip_dynamic_defaults_on_and_round_trips(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _redirect_config(tmp_path, monkeypatch)

    cfg = config_module.load()
    # Dynamic is the behaviour now, not an opt-in → default True.
    assert cfg.secure_rerip_dynamic is True

    # A power user can force always-secure by flipping it in TOML; it round-trips.
    cfg.secure_rerip_dynamic = False
    config_module.save(cfg)
    assert config_module.load().secure_rerip_dynamic is False


def test_v5_config_upgrades_with_dynamic_default_and_bumps_inherited_zero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A v5 config (no secure_rerip_dynamic) loads at the current schema with the
    dynamic default (True) filled in. An inherited secure_rerip_matches of 0 — the
    0.4.8 default that left the 0.4.9 dynamic re-rip silently OFF for upgraders —
    is bumped ONCE to 2 by the v6→v7 step so the feature actually engages."""
    config_file = _redirect_config(tmp_path, monkeypatch)
    config_file.write_text("schema_version = 5\nsecure_rerip_matches = 0\n")

    cfg = config_module.load()

    assert cfg.schema_version == SCHEMA_VERSION
    assert cfg.secure_rerip_dynamic is True
    assert cfg.secure_rerip_matches == 2  # inherited 0 → bumped to the new default


def test_v6_zero_bumps_to_two_but_nonzero_is_preserved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The v6→v7 bump only rescues an inherited 0. A user who deliberately set a
    non-zero value keeps exactly that — the migration never lowers or clobbers a
    real choice.

    The saved value was 5 until 2026-09-28. Beside the default Max retries of 5
    that pair can never converge (`-Z 5` needs six identical reads and `-r 5`
    stops at five), so the startup check now resets it — correctly, and not the
    migration's doing; that reset is tested in `test_settings_validation.py`.
    3 is a deliberate non-default choice the default `-r` can satisfy, which is
    what this test is about.
    """
    config_file = _redirect_config(tmp_path, monkeypatch)
    config_file.write_text("schema_version = 6\nsecure_rerip_matches = 3\n")

    cfg = config_module.load()

    assert cfg.schema_version == SCHEMA_VERSION
    assert cfg.secure_rerip_matches == 3  # deliberate value untouched


def test_v7_zero_is_left_alone_the_bump_is_one_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The bump is a one-time correction, not a permanent floor: once a config is
    at v7, a saved 0 means the user chose it after the migration ran, so it stays
    0 (dynamic re-rip off). Otherwise the setting could never be turned off."""
    config_file = _redirect_config(tmp_path, monkeypatch)
    config_file.write_text("schema_version = 7\nsecure_rerip_matches = 0\n")

    cfg = config_module.load()

    assert cfg.schema_version == SCHEMA_VERSION
    assert cfg.secure_rerip_matches == 0  # already-v7 → deliberate 0 respected


def test_a_fresh_config_re_reads_offset_variant_tracks() -> None:
    """Offset-variant re-reads are ON by default (maintainer decision, 2026-09-24).

    An offset-variant match rests on a one-frame checksum and passed wrong audio
    twice (2026-09-11, and section J's track 1 on 2026-09-24) while this was off.
    """
    assert config_module.Config().rerip_offset_variant is True
    assert config_module.DEFAULT_RERIP_OFFSET_VARIANT is True


def test_the_offset_variant_default_is_one_value_in_every_place_that_has_one() -> None:
    """The worker's and the rip plan's defaults are the product's default.

    A `RipParameters` built without the field is how most worker tests build one,
    so if its default disagreed with `Config` those tests would exercise a rip no
    user makes — the stand-in differing from the real thing.
    """
    import inspect

    from platterpus.rip_plan import describe_rip_plan
    from platterpus.workers.rip_worker import RipParameters

    expected = config_module.Config().rerip_offset_variant
    worker_default = RipParameters.__dataclass_fields__["rerip_offset_variant"].default
    plan_default = (
        inspect.signature(describe_rip_plan).parameters["rerip_offset_variant"].default
    )
    assert worker_default is expected
    assert plan_default is expected


def _v8_config_on_disk(config_file: Path, **overrides: object) -> None:
    """Write the config a 0.6.56 user actually has: every field, at schema 8.

    `save()` writes every field, so a real v8 file carries an explicit
    `rerip_offset_variant` — which is the case the migration exists for, and the
    one a two-line hand-written fixture would not exercise.
    """
    import dataclasses

    import tomli_w

    values = dataclasses.asdict(config_module.Config())
    values.update(
        schema_version=8, rerip_offset_variant=False, rip_goal="fast_verified"
    )
    values.update(overrides)
    config_file.write_bytes(tomli_w.dumps(values).encode("utf-8"))


def test_a_v8_config_is_moved_onto_offset_variant_re_reads_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """v8→v9 turns a saved False on, and says so in the log.

    A saved False cannot say whether the user chose it or inherited 0.6.56's
    default, and the setting protects the archive, so it is flipped — the same
    one-time correction v6→v7 made for an inherited `-Z 0`.
    """
    config_file = _redirect_config(tmp_path, monkeypatch)
    _v8_config_on_disk(config_file)

    with caplog.at_level("INFO", logger="platterpus.config"):
        cfg = config_module.load()

    assert cfg.schema_version == SCHEMA_VERSION
    assert cfg.rerip_offset_variant is True
    assert any("v8→v9" in r.getMessage() for r in caplog.records)


def test_a_v8_fast_verified_config_is_still_fast_verified_after_the_upgrade(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The state this change would otherwise create: an untouched preset read as Custom.

    Fast Verified now carries `rerip_offset_variant=True`, and `detect_goal`
    compares every preset field. Without the migration, a 0.6.56 user who never
    touched Settings would open it and find their goal shown as "Custom".
    """
    from platterpus import goal_presets

    config_file = _redirect_config(tmp_path, monkeypatch)
    _v8_config_on_disk(config_file)
    # Floor: the file on disk really is the old preset, which no longer matches.
    import tomllib

    old = config_module.Config(
        **{
            k: v
            for k, v in tomllib.loads(config_file.read_text()).items()
            if k in config_module.Config.__dataclass_fields__
        }
    )
    assert goal_presets.detect_goal(old) == goal_presets.GOAL_CUSTOM

    assert goal_presets.detect_goal(config_module.load()) == goal_presets.GOAL_FAST


def test_a_v8_config_that_already_re_reads_is_left_as_it_is(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A user who had ticked it (the maintainer's own rig did) sees no change and no log."""
    config_file = _redirect_config(tmp_path, monkeypatch)
    _v8_config_on_disk(config_file, rerip_offset_variant=True, rip_goal="custom")

    with caplog.at_level("INFO", logger="platterpus.config"):
        cfg = config_module.load()

    assert cfg.rerip_offset_variant is True
    assert not any("v8→v9" in r.getMessage() for r in caplog.records)


def test_a_v9_false_is_left_alone_the_flip_is_one_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Once a config is at v9, a saved False is a choice made after the flip ran.

    Otherwise the setting could never be turned off — the same property the v7
    test above pins for `secure_rerip_matches`.
    """
    config_file = _redirect_config(tmp_path, monkeypatch)
    _v8_config_on_disk(config_file, schema_version=9)

    assert config_module.load().rerip_offset_variant is False


def test_unticking_it_after_the_upgrade_sticks_across_a_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The whole round trip a user makes: upgrade, untick, save, relaunch.

    This is what makes the flip one-time in practice rather than in a test: the
    save must write schema 9, or the next launch would flip it back on.
    """
    import dataclasses

    config_file = _redirect_config(tmp_path, monkeypatch)
    _v8_config_on_disk(config_file)

    upgraded = config_module.load()
    config_module.save(dataclasses.replace(upgraded, rerip_offset_variant=False))

    relaunched = config_module.load()
    assert relaunched.schema_version == SCHEMA_VERSION
    assert relaunched.rerip_offset_variant is False


def test_load_never_raises_on_corrupt_toml(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A corrupt config.toml must not crash startup — load() runs before the
    QApplication/excepthook exist. It backs the bad file up and returns defaults."""
    config_file = _redirect_config(tmp_path, monkeypatch)
    config_file.write_text("this is not = valid toml [[[\n")

    cfg = config_module.load()  # must not raise

    assert cfg == config_module.Config()  # defaults
    assert config_file.with_suffix(".bad").exists()  # bad file preserved for the user


def test_load_never_raises_on_non_numeric_schema_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A hand-broken schema_version (non-numeric) is tolerated, not a crash."""
    config_file = _redirect_config(tmp_path, monkeypatch)
    config_file.write_text('schema_version = "garbage"\n')

    cfg = config_module.load()  # must not raise (int("garbage") would)

    assert cfg == config_module.Config()
    assert config_file.with_suffix(".bad").exists()


def test_load_resets_a_traversal_template_from_a_hand_edited_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression: a hand-edited config bypasses the Settings dialog's validators,
    so load() must itself reject an exploit-shaped value. A `..` traversal track
    template must be reset to the default before it can reach the ripper."""
    config_file = _redirect_config(tmp_path, monkeypatch)
    config_file.write_text(
        f'schema_version = {SCHEMA_VERSION}\ntrack_template = "../../../etc/%t"\n'
    )

    cfg = config_module.load()

    # The traversal template was reset to the safe default; other fields intact.
    assert cfg.track_template == config_module.Config().track_template
    assert ".." not in cfg.track_template


def test_fresh_config_defaults_enable_dynamic_secure_rerip() -> None:
    """The shipped default must make the dynamic secure re-rip actually run —
    the worker gates it on secure_rerip_matches > 0 AND secure_rerip_dynamic, so
    a fresh install with -Z at 0 would leave the headline feature inert."""
    cfg = config_module.Config()
    assert cfg.secure_rerip_dynamic is True
    assert cfg.secure_rerip_matches == 2  # > 0 → dynamic path is active


# --- Silent resets on load (audit, 2026-07-31) --------------------------------
#
# `_sanitized()` resets every ERROR-level field to its default so an invalid value
# can never reach the ripper. That is right. Doing it with ONLY a log line was the
# "silent reset" the *validate every input* convention explicitly forbids, and the
# dangerous instance is concrete: `main_window_drive._set_read_offset_override`'s
# docstring already named "silently reset to 0 by the next startup's `_sanitized()`
# … ripping at the wrong offset with only a log line" — but the fix was applied on
# the WRITE path only, so a hand-edited config.toml still walked straight into it.


def test_an_out_of_range_read_offset_is_recorded_for_display(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The dangerous case, end to end: a hand-edited offset outside its bounds is
    reset to 0 while `override_read_offset` stays ON, so the next disc would be
    ripped at the WRONG offset. The reset must be reported, not just logged."""
    config_file = _redirect_config(tmp_path, monkeypatch)
    config_file.write_text(
        "schema_version = 8\nread_offset = 99999\noverride_read_offset = true\n",
        encoding="utf-8",
    )

    cfg = config_module.load()
    assert cfg.read_offset == 0  # still reset — safety is unchanged
    assert cfg.override_read_offset is True  # …which is exactly why it must be shown

    resets = config_module.take_load_resets()
    assert [r.field for r in resets] == ["read_offset"]
    assert resets[0].old_value == "99999"  # so the user can put it back
    assert resets[0].new_value == "0"
    assert "-5000" in resets[0].message  # specific, not "invalid value"


def test_a_hand_edited_value_about_to_be_reset_is_logged_with_its_value(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The reset destroys the value, so the log line is where it survives: the same
    `settings input refused` line every other input surface writes, with 99999."""
    config_file = _redirect_config(tmp_path, monkeypatch)
    config_file.write_text(
        "schema_version = 8\nread_offset = 99999\noverride_read_offset = true\n",
        encoding="utf-8",
    )
    with caplog.at_level("WARNING"):
        config_module.load()
    config_module.take_load_resets()
    lines = [
        r.getMessage()
        for r in caplog.records
        if r.getMessage().startswith("settings input refused: read_offset = ")
    ]
    assert len(lines) == 1, [r.getMessage() for r in caplog.records]
    assert lines[0].startswith("settings input refused: read_offset = 99999 — ")


def test_take_load_resets_is_empty_for_a_clean_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No notice for a valid file — otherwise the notice becomes noise and the
    real one gets dismissed unread."""
    _redirect_config(tmp_path, monkeypatch)
    config_module.save(config_module.Config())
    config_module.load()
    assert config_module.take_load_resets() == []


def test_take_load_resets_consumes_so_the_notice_shows_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_file = _redirect_config(tmp_path, monkeypatch)
    config_file.write_text("schema_version = 8\nmax_retries = 9999\n", encoding="utf-8")
    config_module.load()
    assert config_module.take_load_resets()
    assert config_module.take_load_resets() == []


def test_load_clears_stale_resets_from_a_previous_load(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The stash describes THIS load. A second, clean load must not still be
    carrying the first load's resets (that would show a notice about a value the
    user already fixed)."""
    config_file = _redirect_config(tmp_path, monkeypatch)
    config_file.write_text("schema_version = 8\nmax_retries = 9999\n", encoding="utf-8")
    config_module.load()  # deliberately NOT consumed
    config_file.write_text("schema_version = 8\nmax_retries = 5\n", encoding="utf-8")
    config_module.load()
    assert config_module.take_load_resets() == []


def test_an_unreadable_config_is_recorded_for_display(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The loudest case — EVERY setting just reverted — went out with only a log
    line too. It goes through the same channel so there is one display path."""
    config_file = _redirect_config(tmp_path, monkeypatch)
    config_file.write_text("this is not = = valid TOML\n", encoding="utf-8")

    config_module.load()

    resets = config_module.take_load_resets()
    assert len(resets) == 1
    assert resets[0].field == "(whole file)"
    assert "couldn’t be read" in resets[0].message
    assert ".bad" in resets[0].message  # tells them where their file went


def test_a_traversal_template_reset_is_recorded_with_the_old_value(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A `..` template is reset (it would write outside the output directory) —
    and the notice must carry the rejected text so the user sees what was wrong."""
    config_file = _redirect_config(tmp_path, monkeypatch)
    config_file.write_text(
        'schema_version = 8\ntrack_template = "../../pwned/%t - %n"\n',
        encoding="utf-8",
    )

    cfg = config_module.load()
    assert ".." not in cfg.track_template

    resets = config_module.take_load_resets()
    assert [r.field for r in resets] == ["track_template"]
    assert "../../pwned" in resets[0].old_value


# --- The EAC-layout log is on by default (2026-11-12) ------------------------
#
# EAC writes its log on every rip, and the guide the owner works from treats that
# log as the proof a reader checks, so a fresh install writes ours too. Only the
# DEFAULT moved: a config that carries the key keeps what it says. Three cases,
# because the loader has three paths a value can take: no file at all (written
# from the defaults), a file without the key (filled from the default), and a
# file with the key (read as written).


def test_a_fresh_install_writes_the_eac_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import tomllib

    config_file = _redirect_config(tmp_path, monkeypatch)
    assert not config_file.exists()

    cfg = config_module.load()

    assert cfg.write_eac_log_after_rip is True
    # And the file load() created says so, so the next launch reads `true` from
    # disk rather than depending on the default again.
    with config_file.open("rb") as f:
        assert tomllib.load(f)["write_eac_log_after_rip"] is True


def test_a_config_without_the_key_writes_the_eac_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_file = _redirect_config(tmp_path, monkeypatch)
    # A real neighbour, read at a non-default value, so a load that discarded the
    # file and fell back to Config() could not pass this.
    config_file.write_text(
        f"schema_version = {SCHEMA_VERSION}\nread_offset = 667\n", encoding="utf-8"
    )

    cfg = config_module.load()

    assert cfg.read_offset == 667
    assert cfg.write_eac_log_after_rip is True


@pytest.mark.parametrize("schema", [8, SCHEMA_VERSION])
def test_a_saved_false_eac_log_is_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, schema: int
) -> None:
    """An explicit `false` stays `false`, whichever schema wrote it.

    Schema 8 is in the list because every config saved before 2026-11-12 carries
    the key (`save()` writes every field), and a migration step is the one place a
    saved value gets rewritten (v8→v9 flipped `rerip_offset_variant` that way).
    This change deliberately did not add one; this fails if one is added without
    deciding to.
    """
    config_file = _redirect_config(tmp_path, monkeypatch)
    config_file.write_text(
        f"schema_version = {schema}\nwrite_eac_log_after_rip = false\n",
        encoding="utf-8",
    )

    cfg = config_module.load()

    assert cfg.write_eac_log_after_rip is False
    assert config_module.take_load_resets() == []
