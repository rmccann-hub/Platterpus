"""Tests for the pure Settings/Config input validator (settings_validation).

The validator is the single source of truth for "is this config value usable",
so these tests assert the rules directly — no GUI needed. Covers the happy path,
each error/warning rule, hand-edited out-of-range/bad-enum values, and the
never-raises guarantee (a validator that crashed would take Settings down)."""

from __future__ import annotations

import dataclasses
import logging
import re
import typing
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from platterpus import settings_validation as sv
from platterpus.adapters.cyanrip_backend import scheme_from_template
from platterpus.config import Config


def _fields(issues) -> set[str]:
    return {i.field for i in issues}


def _errors(issues) -> list:
    return sv.errors_only(issues)


# --- Messages name controls the user can find -------------------------------


def _names_the_settings_dialog_shows() -> set[str]:
    """Every row label and accessible name in the Settings dialog, normalised.

    Accessible names count too: a screen-reader user finds a control by its
    accessible name, and `read_speed`'s rule names "Fixed read speed", which is
    that spin box's accessible name, beside a visible row reading "Fixed speed (×)".
    """
    import ast
    import re

    source = (
        Path(__file__).resolve().parent.parent
        / "src"
        / "platterpus"
        / "ui"
        / "settings_dialog.py"
    ).read_text(encoding="utf-8")
    names: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in ("addRow", "setAccessibleName")
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        ):
            names.add(re.sub(r"[^a-z0-9]+", " ", node.args[0].value.lower()).strip())
    return names


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("read_offset", 99999),
        ("max_retries", 101),
        ("secure_rerip_matches", 11),
        ("read_speed", 999),
        ("mp3_vbr_quality", 10),
    ],
)
def test_every_numeric_rule_names_a_control_the_user_can_find(
    field: str, bad: int
) -> None:
    """A refusal that names a control nobody can find is half a message.

    The secure re-read rule said "Max reads to confirm a shaky track" for a week
    after that row was renamed (found 2026-09-28). Swept over every range rule
    rather than fixed at the one where it was found.
    """
    import re

    issues = [
        i
        for i in sv.validate_config(dataclasses.replace(Config(), **{field: bad}))
        if i.field == field and i.is_error()
    ]
    assert issues, f"{field}={bad} was not refused, so there is no message to check"
    label = issues[0].message.split(" must be ", 1)[0]
    wanted = re.sub(r"[^a-z0-9]+", " ", label.lower()).strip()
    shown = _names_the_settings_dialog_shows()
    assert len(shown) >= 20, "floor: the extractor found almost nothing"
    assert any(wanted == name or name.startswith(wanted) for name in shown), (
        f"{field}'s refusal names {label!r}, which is not a row label or accessible "
        "name in the Settings dialog"
    )


# --- Happy path -------------------------------------------------------------


def test_default_config_has_no_errors() -> None:
    """A fresh default Config must validate clean (no errors) — otherwise a
    first-run user couldn't save Settings. (metaflac may warn if not on PATH.)"""
    issues = sv.validate_config(Config())
    assert _errors(issues) == []


def test_valid_config_with_real_dirs_and_metaflac(tmp_path: Path) -> None:
    metaflac = tmp_path / "metaflac"
    metaflac.write_text("#!/bin/sh\n")
    metaflac.chmod(0o755)
    cfg = Config(
        output_dir=str(tmp_path / "out"),
        metaflac_path=str(metaflac),
    )
    assert sv.validate_config(cfg) == []


# --- Directory rules --------------------------------------------------------


def test_empty_output_dir_is_error() -> None:
    issues = sv.validate_config(Config(output_dir="  "))
    assert any(i.field == "output_dir" and i.is_error() for i in issues)


def test_relative_output_dir_is_error() -> None:
    issues = sv.validate_config(Config(output_dir="rips/here"))
    assert any(
        i.field == "output_dir" and "absolute" in i.message and i.is_error()
        for i in issues
    )


def test_output_dir_with_nul_is_error() -> None:
    issues = sv.validate_config(Config(output_dir="/tmp/a\x00b"))
    assert any(i.field == "output_dir" and i.is_error() for i in issues)


def test_output_dir_that_is_a_file_is_error(tmp_path: Path) -> None:
    a_file = tmp_path / "afile"
    a_file.write_text("x")
    issues = sv.validate_config(Config(output_dir=str(a_file)))
    assert any(i.field == "output_dir" and "not a folder" in i.message for i in issues)


def test_output_dir_under_unwritable_ancestor_is_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If the nearest existing ancestor isn't writable, the folder can't be
    created — that's an error (caught before the rip fails on it)."""
    import os

    real_access = os.access

    def fake_access(path, mode):
        if str(path) == str(tmp_path) and mode == os.W_OK:
            return False
        return real_access(path, mode)

    monkeypatch.setattr(os, "access", fake_access)
    issues = sv.validate_config(Config(output_dir=str(tmp_path / "cannot" / "make")))
    assert any(
        i.field == "output_dir" and "isn’t writable" in i.message for i in issues
    )


# --- Template rules ---------------------------------------------------------


def test_empty_template_is_error() -> None:
    issues = sv.validate_config(Config(track_template=""))
    assert any(i.field == "track_template" and i.is_error() for i in issues)


def test_absolute_template_is_error() -> None:
    issues = sv.validate_config(Config(track_template="/%A/%d/%t - %n"))
    assert any(
        i.field == "track_template" and "relative" in i.message and i.is_error()
        for i in issues
    )


def test_unknown_token_is_warning_not_error() -> None:
    issues = sv.validate_config(Config(track_template="%A/%d/%q - %n"))
    token_issues = [i for i in issues if i.field == "track_template"]
    assert token_issues, "expected a warning about %q"
    assert all(not i.is_error() for i in token_issues)
    assert any("%q" in i.message for i in token_issues)


def test_template_rendering_to_empty_is_error() -> None:
    # A template of only separators renders to an empty name.
    issues = sv.validate_config(Config(track_template="/"))
    assert any(i.field == "track_template" and i.is_error() for i in issues)


def test_template_double_slash_is_warning() -> None:
    issues = sv.validate_config(Config(track_template="%A//%d/%t - %n"))
    assert any(
        i.field == "track_template"
        and "empty path segment" in i.message
        and not i.is_error()
        for i in issues
    )


# --- Tool-path rules --------------------------------------------------------


def test_metaflac_absolute_missing_is_error() -> None:
    issues = sv.validate_config(Config(metaflac_path="/nowhere/metaflac"))
    assert any(i.field == "metaflac_path" and i.is_error() for i in issues)


def test_metaflac_absolute_nonexecutable_is_error(tmp_path: Path) -> None:
    plain = tmp_path / "metaflac"
    plain.write_text("not exec")
    plain.chmod(0o644)
    issues = sv.validate_config(Config(metaflac_path=str(plain)))
    assert any(
        i.field == "metaflac_path" and "not an executable" in i.message for i in issues
    )


def test_metaflac_empty_is_error() -> None:
    issues = sv.validate_config(Config(metaflac_path=""))
    assert any(i.field == "metaflac_path" and i.is_error() for i in issues)


def test_metaflac_bare_name_defers_to_dependency_subsystem() -> None:
    """A bare command name is accepted as-is — availability is the dependency
    subsystem's job (Critical rule #6), not a scattered PATH check here."""
    issues = sv.validate_config(Config(metaflac_path="metaflac"))
    assert not any(i.field == "metaflac_path" for i in issues)


def test_metaflac_path_with_control_char_is_error() -> None:
    """BUG-6: a tool path is a charset-validated boundary too, but this validator
    used to skip the control-char check the directory validators apply. A NUL —
    and a whitespace-classed C0 separator that str.strip() would eat — must be
    rejected wherever it appears (checked on the RAW value)."""
    issues = sv.validate_config(Config(metaflac_path="meta\x00flac"))
    assert any(
        i.field == "metaflac_path" and "control character" in i.message for i in issues
    )


def test_metaflac_path_with_trailing_c0_separator_is_error() -> None:
    # \x1f is whitespace to str.strip(), so a check on the stripped text would
    # miss a trailing one — the raw-value check catches it.
    issues = sv.validate_config(Config(metaflac_path="metaflac\x1f"))
    assert any(i.field == "metaflac_path" and i.is_error() for i in issues)


# --- Numeric range rules (a hand-edited config can exceed the spinner) ------


@pytest.mark.parametrize(
    "field,value",
    [
        ("read_offset", 99999),
        ("read_offset", -99999),
        ("max_retries", 500),
        ("secure_rerip_matches", 50),
        ("read_speed", 999),
        ("mp3_vbr_quality", 42),
    ],
)
def test_out_of_range_int_is_error(field: str, value: int) -> None:
    issues = sv.validate_config(Config(**{field: value}))
    assert any(i.field == field and i.is_error() for i in issues)


def test_non_int_value_is_error() -> None:
    """A hand-edited TOML could put a string where an int belongs."""
    cfg = Config()
    cfg.max_retries = "five"  # type: ignore[assignment]
    issues = sv.validate_config(cfg)
    assert any(i.field == "max_retries" and i.is_error() for i in issues)


def test_bool_is_not_a_valid_int_field() -> None:
    cfg = Config()
    cfg.read_speed = True  # type: ignore[assignment]
    issues = sv.validate_config(cfg)
    assert any(i.field == "read_speed" and i.is_error() for i in issues)


# --- Enum rules -------------------------------------------------------------


@pytest.mark.parametrize(
    "field,value",
    [
        ("output_format", "ogg"),
        ("cover_art", "sometimes"),
        ("read_speed_mode", "turbo"),
        ("rip_goal", "nonsense"),
    ],
)
def test_bad_enum_is_error(field: str, value: str) -> None:
    issues = sv.validate_config(Config(**{field: value}))
    assert any(i.field == field and i.is_error() for i in issues)


def test_custom_goal_is_valid() -> None:
    from platterpus import goal_presets

    issues = sv.validate_config(Config(rip_goal=goal_presets.GOAL_CUSTOM))
    assert not any(i.field == "rip_goal" for i in issues)


# --- Robustness + logging ---------------------------------------------------


def test_validate_never_raises_on_garbage() -> None:
    """The validator must not crash even on a wildly malformed config."""
    cfg = Config()
    cfg.output_dir = None  # type: ignore[assignment]
    cfg.track_template = 12345  # type: ignore[assignment]
    cfg.metaflac_path = None  # type: ignore[assignment]
    # Should return issues, not raise.
    result = sv.validate_config(cfg)
    assert isinstance(result, list)


# --- validate_config over the whole field space -------------------------------
#
# The example above hand-sets three fields. `validate_config` cannot raise by
# construction — every rule runs inside `run()`, which catches and logs — so
# "never raises" is the WEAK claim here. The strong one is what `run()` hides:
# a rule that crashes is logged and reports NO issue, which is a pass. A crash is
# therefore a validator failing OPEN, and the dialog, `field_error` and the
# config loader all read it as "this value is fine". So, for every Config field
# (derived from the dataclass, not listed by hand) and values of every type:
#
#  * no rule's safety net fires (checked on the logger, where `run()` reports it);
#  * a value of the wrong TYPE is always an error for that field — and
#    `field_error`, the predicate every single-setting writer asks, agrees;
#  * every issue names a real field, with a real severity and a message.

_CONFIG_TYPES: dict[str, type] = typing.get_type_hints(Config)
_CONFIG_FIELDS: tuple[str, ...] = tuple(f.name for f in dataclasses.fields(Config))

#: Strings shaped like the paths these fields hold, including the two shapes a
#: path probe cannot answer: "~someone/" for a user who does not exist, and a
#: component longer than any filesystem allows.
_PATH_SHAPED = st.builds(
    str.__add__,
    st.sampled_from(
        ["", "~", "~/", "~nosuchuser_platterpus/", "/", "/tmp/", "./", "/" + "a" * 300]
    ),
    st.text(max_size=12),
)
_ANY_VALUE = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(),
    st.floats(),
    st.text(max_size=20),
    _PATH_SHAPED,
    st.binary(max_size=8),
    st.lists(st.integers(), max_size=3),
    st.dictionaries(st.text(max_size=3), st.integers(), max_size=2),
)


def _is_declared_type(value: object, declared: type) -> bool:
    """``value`` has the field's declared type — and a bool is NOT an int."""
    if declared is int:
        return isinstance(value, int) and not isinstance(value, bool)
    return isinstance(value, declared)


class _RuleCrashes(logging.Handler):
    """Collects the records `validate_config`'s `run()` writes when a rule raises."""

    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.crashes: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        if record.getMessage().startswith("settings validation rule"):
            self.crashes.append(record.getMessage())


def test_the_field_space_is_derived_and_fully_typed() -> None:
    """Floor for the property below: it must be sweeping every field, and every
    declared type must be one `_is_declared_type` can judge."""
    assert len(_CONFIG_FIELDS) >= 35
    assert set(_CONFIG_FIELDS) == sv.validated_field_names()
    assert {_CONFIG_TYPES[name] for name in _CONFIG_FIELDS} <= {str, int, bool}


@given(
    values=st.dictionaries(
        st.sampled_from(_CONFIG_FIELDS), _ANY_VALUE, min_size=1, max_size=8
    )
)
@settings(max_examples=300, deadline=None)
def test_validate_config_never_fails_open_on_any_field(
    values: dict[str, object],
) -> None:
    cfg = Config()
    for name, value in values.items():
        setattr(cfg, name, value)

    watcher = _RuleCrashes()
    logger = logging.getLogger(sv.__name__)
    logger.addHandler(watcher)
    try:
        issues = sv.validate_config(cfg)
    finally:
        logger.removeHandler(watcher)

    assert watcher.crashes == [], (
        f"a rule raised on {values!r}, so run() reported NO issue for it — the "
        f"validator failed open: {watcher.crashes}"
    )
    for issue in issues:
        assert issue.field in _CONFIG_FIELDS, issue
        assert issue.severity in {sv.SEVERITY_ERROR, sv.SEVERITY_WARNING}, issue
        assert isinstance(issue.message, str) and issue.message, issue
    for name, value in values.items():
        if _is_declared_type(value, _CONFIG_TYPES[name]):
            continue
        assert any(i.field == name and i.is_error() for i in issues), (
            f"{name}={value!r} is not a {_CONFIG_TYPES[name].__name__}, and "
            "nothing refused it"
        )
        assert sv.field_error(cfg, name), f"field_error passed {name}={value!r}"


_STR_FIELDS: tuple[str, ...] = tuple(
    name for name in _CONFIG_FIELDS if _CONFIG_TYPES[name] is str
)


@given(
    values=st.dictionaries(
        st.sampled_from(_STR_FIELDS), _PATH_SHAPED, min_size=1, max_size=8
    )
)
@settings(max_examples=200, deadline=None)
def test_no_path_shaped_text_crashes_a_rule(values: dict[str, str]) -> None:
    """The same "no rule fails open" check, aimed where the probes live.

    The broad property above spreads its draws over every type, so a text field
    meets a path shape a probe cannot answer only now and then. Here every draw
    is one — a "~user" who does not exist, an over-long component — into the
    fields whose rules look at the filesystem.
    """
    cfg = Config()
    for name, value in values.items():
        setattr(cfg, name, value)
    watcher = _RuleCrashes()
    logger = logging.getLogger(sv.__name__)
    logger.addHandler(watcher)
    try:
        sv.validate_config(cfg)
    finally:
        logger.removeHandler(watcher)
    assert watcher.crashes == [], (values, watcher.crashes)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        # An unhashable value in a choice field: `value not in frozenset` raised
        # TypeError, and a list is what a hand-edited `output_format = ["flac"]`
        # in config.toml loads as.
        ("output_format", ["flac"]),
        ("update_channel", {"stable": 1}),
        # A "~user" nobody has: Path.expanduser raises RuntimeError.
        ("metaflac_path", "~nosuchuser_platterpus/bin/metaflac"),
        ("test_script_path", "~nosuchuser_platterpus/batch.pscript"),
        # A component longer than NAME_MAX: Path.exists raises ENAMETOOLONG.
        ("metaflac_path", "/" + "a" * 300 + "/metaflac"),
        ("test_script_path", "/" + "a" * 300),
    ],
    ids=[
        "choice-list",
        "choice-dict",
        "tool-unknown-user",
        "script-unknown-user",
        "tool-name-too-long",
        "script-name-too-long",
    ],
)
def test_a_value_that_crashed_its_rule_is_now_refused(
    field: str, value: object
) -> None:
    """Regression (found by the property above, 2026-09-25).

    Each of these made its rule raise. `run()` caught it, logged it, and reported
    no issue — so `field_error` returned "" and the value was accepted by the
    Settings dialog, the script `set` verb and the config loader alike.
    """
    cfg = Config()
    setattr(cfg, field, value)
    assert sv.field_error(cfg, field), f"{field}={value!r} was accepted"


# --- Enforcement: every field is covered, and reacts to a bad value ---------

# A deliberately-bad value for EVERY Config field, so the meta-tests can prove
# each one is actually validated (not just listed). Keep in step with Config —
# the completeness test below fails loudly if a field is missing here.
_BAD_VALUES: dict[str, object] = {
    "output_dir": "",  # empty
    "library_dir": "relative/not/absolute",  # optional, but non-empty must be absolute
    "track_template": "",  # empty
    "disc_template": "/leading/slash",  # absolute
    "track_template_unknown": "a/../b",  # path traversal
    "disc_template_unknown": "",  # empty
    "metaflac_path": "/nowhere/metaflac",  # missing executable
    "read_offset": 99999,  # out of range
    "max_retries": 9999,  # out of range
    "secure_rerip_matches": 9999,  # out of range
    "read_speed": 9999,  # out of range
    "mp3_vbr_quality": 42,  # out of range
    "extra_output_formats": "mp3,flac",  # the master is not an extra format
    "opus_bitrate_kbps": 512,  # past the 256 cap
    "vorbis_quality": -1,  # libvorbis's speech grade, below the 0 floor
    "aac_bitrate_kbps": 64,  # below the 96 floor (TASKS R318)
    "m3u_playlist": "yes",  # a string where a bool belongs
    "output_format": "ogg",  # bad enum
    "cover_art": "sometimes",  # bad enum
    "cover_art_max_px": 50,  # below the 100 px floor, and not 0 (TASKS R210)
    "rip_on_insert": "yes",  # a string where a bool belongs (TASKS R214)
    "fetch_lyrics": "on",  # a string where a bool belongs (TASKS R352)
    "disc_image": "cuesheet",  # bad enum
    "read_speed_mode": "turbo",  # bad enum
    "rip_goal": "nonsense",  # bad enum
    "update_channel": "nightly",  # bad enum — only stable/beta exist
    "ripper_channel": "nightly",  # bad enum — only stable/beta exist
    "integration_declined_path": "bad\x00path",  # control char
    "integration_declined_version": "bad\x00version",  # control char
    "schema_version": "six",  # not an int
    "override_read_offset": "yes",  # not a bool
    "force_overread": "yes",
    "prefer_disc_isrc": "yes",
    "auto_launch_picard": "yes",
    "auto_eject_after_rip": "yes",
    "notify_on_completion": "yes",
    "drive_setup_prompted": "yes",
    "host_setup_prompted": "yes",
    "host_setup_declined": "yes",
    "appimage_integration_prompted": "yes",
    "debug_logging": "yes",
    "secure_rerip_dynamic": "yes",
    "rerip_offset_variant": "yes",
    "second_read_without_accuraterip": "yes",
    "ctdb_verify_after_rip": "yes",
    "ctdb_repair_after_rip": "yes",
    "ctdb_submit_after_rip": "yes",
    "verify_flac_after_rip": "yes",
    "write_eac_log_after_rip": "yes",
    "save_additional_art": "yes",
    "deemphasised_copy": "yes",
    "hdcd_check_after_rip": "yes",
    # A path that does not exist. The field is OPTIONAL (empty = the feature is
    # off), so the bad value has to be a *set* path — an empty one is valid and
    # would make this row test nothing.
    "test_script_path": "/nowhere/at/all/batch.pscript",
    "test_script_autorun": "yes",
}


def test_validated_field_names_matches_config_exactly() -> None:
    """Every Config field must be declared validated — so a new setting can't be
    added without a validation rule (CLAUDE.md: validate EVERY input)."""
    from dataclasses import fields

    config_fields = {f.name for f in fields(Config)}
    assert sv.validated_field_names() == config_fields


def test_bad_value_map_covers_every_config_field() -> None:
    """The enforcement map below must name every field — otherwise the
    'reacts to a bad value' test silently skips one."""
    from dataclasses import fields

    config_fields = {f.name for f in fields(Config)}
    assert set(_BAD_VALUES) == config_fields


@pytest.mark.parametrize("field", sorted(_BAD_VALUES))
def test_every_field_reacts_to_a_bad_value(field: str) -> None:
    """Corrupting each field in turn must produce an issue for THAT field — proof
    that the validator genuinely checks it, not just lists it."""
    cfg = Config()
    setattr(cfg, field, _BAD_VALUES[field])
    issues = sv.validate_config(cfg)
    assert any(i.field == field for i in issues), f"{field} was not validated"


# --- Security: exploit-shaped inputs are rejected ---------------------------


@pytest.mark.parametrize(
    "template",
    ["../%A/%d/%t - %n", "%A/../../etc/%n", "%A/%d/../../../%n"],
)
def test_path_traversal_in_template_is_error(template: str) -> None:
    """A '..' segment would write outside the output dir — always an error."""
    issues = sv.validate_config(Config(track_template=template))
    assert any(
        i.field == "track_template" and ".." in i.message and i.is_error()
        for i in issues
    )


@pytest.mark.parametrize("bad", ["/tmp/a\x00b", "/tmp/a\tb", "/tmp/a\x1bb"])
def test_control_chars_in_path_are_error(bad: str) -> None:
    issues = sv.validate_config(Config(output_dir=bad))
    assert any(i.field == "output_dir" and i.is_error() for i in issues)


# --- Property-based: the security invariants hold at EVERY position ---------
#
# The examples above pin a few `..`/control-char placements; these prove the
# invariant across the whole input space. A path-traversal or control-char check
# that a refactor accidentally scoped to "only the first segment" or "not at the
# end" would pass the examples yet reopen the hole — hypothesis finds exactly
# that by fuzzing the position. deadline=None: `_validate_dir`/`_validate_template`
# short-circuit before any filesystem probe on these inputs, but CI runners are
# noisy and this is a correctness assertion, not a timing one.

# Path segments that carry no "/" and no control char, so the ONLY thing that
# can trip validation is the ".." we inject — isolating the traversal rule.
_SAFE_SEG = st.text(
    alphabet=st.characters(
        min_codepoint=0x20, max_codepoint=0x7E, blacklist_characters="/"
    ),
    max_size=6,
)


@st.composite
def _template_with_a_dotdot_segment(draw: st.DrawFn) -> str:
    """A relative template whose "/"-split contains a literal ".." segment,
    placed at a hypothesis-chosen position among otherwise-innocuous segments."""
    parts = draw(st.lists(_SAFE_SEG, max_size=5))
    idx = draw(st.integers(min_value=0, max_value=len(parts)))
    parts.insert(idx, "..")
    return "/".join(parts)


@given(template=_template_with_a_dotdot_segment())
@settings(max_examples=200, deadline=None)
def test_dotdot_template_is_always_an_error_property(template: str) -> None:
    # Wherever the ".." sits, the traversal guard must flag track_template as an
    # error — else a crafted/typo'd template writes outside the output directory.
    assert ".." in template.split("/")  # sanity: the injection survived
    issues = sv.validate_config(Config(track_template=template))
    assert any(
        i.field == "track_template" and ".." in i.message and i.is_error()
        for i in issues
    ), f"'..' traversal not rejected for template {template!r}"


# Non-whitespace C0/DEL controls only, so `.strip()` can never quietly remove the
# character before the check runs (\t \n \v \f \r ARE whitespace and would be
# stripped from the ends — those are covered by the middle-of-string examples).
_NON_WS_CONTROLS = [chr(c) for c in [*range(0x00, 0x09), *range(0x0E, 0x20), 0x7F]]
_PRINTABLE = st.text(
    alphabet=st.characters(min_codepoint=0x21, max_codepoint=0x7E), max_size=6
)


@given(ctrl=st.sampled_from(_NON_WS_CONTROLS), prefix=_PRINTABLE, suffix=_PRINTABLE)
@settings(max_examples=200, deadline=None)
def test_control_char_in_output_dir_is_always_an_error_property(
    ctrl: str, prefix: str, suffix: str
) -> None:
    # A control character anywhere in a path (NUL truncates a C string; ESC & co.
    # have no business in a path) must be rejected wherever it lands.
    value = "/tmp/" + prefix + ctrl + suffix
    issues = sv.validate_config(Config(output_dir=value))
    assert any(i.field == "output_dir" and i.is_error() for i in issues), (
        f"control char {ctrl!r} not rejected in {value!r}"
    )


def test_log_issues_writes_errors_and_warnings(caplog) -> None:
    issues = [
        sv.ValidationIssue("output_dir", "bad dir", sv.SEVERITY_ERROR),
        sv.ValidationIssue("metaflac_path", "not on path", sv.SEVERITY_WARNING),
    ]
    with caplog.at_level(logging.INFO):
        sv.log_issues(issues)
    text = caplog.text
    assert "output_dir" in text and "bad dir" in text
    assert "metaflac_path" in text and "not on path" in text


def test_field_error_logs_each_refusal_once_with_the_value(caplog) -> None:
    """The one predicate every single-setting writer asks logs what it refuses.

    The round-28 Full run's five scripted refusals (a read offset of 99999 among
    them) wrote nothing to the log, because no caller of `field_error` logged and
    `field_error` did not either. It does now — once, with the value — and a
    value it ACCEPTS writes nothing, which is the control that stops "log on
    every call" from passing.
    """
    with caplog.at_level(logging.WARNING, logger="platterpus.settings_validation"):
        refused = sv.field_error(Config(read_offset=99999), "read_offset")
        accepted = sv.field_error(Config(read_offset=667), "read_offset")
    assert refused and accepted == ""
    lines = [r.getMessage() for r in caplog.records if "refused" in r.getMessage()]
    assert lines == [f"settings input refused: read_offset = 99999 — {refused}"], lines
    assert all(r.levelno == logging.WARNING for r in caplog.records)


def test_log_issues_names_the_refused_value_when_given_the_config(caplog) -> None:
    """The Settings dialog and a hand-edited config pass the config, so the log line
    carries the value that was refused — the one thing a reset destroys."""
    cfg = Config(read_offset=-99999)
    issues = [i for i in sv.validate_config(cfg) if i.field == "read_offset"]
    assert issues and issues[0].is_error()
    with caplog.at_level(logging.WARNING, logger="platterpus.settings_validation"):
        sv.log_issues(issues, cfg)
    assert caplog.records[-1].getMessage() == (
        f"settings input refused: read_offset = -99999 — {issues[0].message}"
    )


def test_a_refused_value_is_logged_escaped_and_bounded_with_a_count() -> None:
    """`repr`, so a newline in a refused value cannot forge a second log line; and
    head and tail with the gap counted, so the counts add up to the original."""
    from platterpus.settings_validation import (
        _REFUSED_VALUE_HEAD,
        _REFUSED_VALUE_TAIL,
        _loggable_value,
    )

    forged = _loggable_value("/tmp/x\n2026-09-28 WARNING forged line")
    assert "\n" not in forged and "\\n" in forged, forged

    value = "H" * 500 + "T" * 500
    text = _loggable_value(value)
    match = re.search(r"… \[(\d+) character\(s\) elided\] …", text)
    assert match is not None, text
    head, tail = text[: match.start()], text[match.end() :]
    assert head == repr(value)[:_REFUSED_VALUE_HEAD]
    assert tail == repr(value)[-_REFUSED_VALUE_TAIL:]
    assert len(head) + int(match.group(1)) + len(tail) == len(repr(value))
    # A short value is untouched.
    assert _loggable_value(99999) == "99999"


# --- Cross-filesystem portability warning (maintainer-approved 2026-07-21) --


def test_cross_fs_hazards_clean_on_defaults() -> None:
    """The shipped default templates must never trip the portability warning."""
    from platterpus.settings_validation import cross_fs_hazards

    cfg = Config()
    for template in (
        cfg.track_template,
        cfg.disc_template,
        cfg.track_template_unknown,
        cfg.disc_template_unknown,
    ):
        assert cross_fs_hazards(template) == []


def test_cross_fs_reserved_characters_warn_never_block() -> None:
    """A literal Windows-reserved char is a WARNING (legal on Linux) — the
    template still saves; the message names the effect (won't copy cleanly)."""
    issues = sv.validate_config(Config(track_template="%A/%d|mirror/%t - %n"))
    hits = [i for i in issues if i.field == "track_template" and "Windows" in i.message]
    assert len(hits) == 1
    assert hits[0].severity == sv.SEVERITY_WARNING


def test_cross_fs_token_is_not_a_literal_character() -> None:
    """%-tokens and %%-escapes are unfolded before the char scan — a template
    of only tokens/separators is clean even though '%' isn't a Windows char."""
    from platterpus.settings_validation import cross_fs_hazards

    assert cross_fs_hazards("%A/%d/%t - %n 100%%") == []


def test_cross_fs_reserved_device_name_flagged_only_in_literal_segments() -> None:
    from platterpus.settings_validation import cross_fs_hazards

    # A fully-literal segment that IS a reserved name — with or without an
    # extension — is flagged…
    assert any("reserved device name" in h for h in cross_fs_hazards("aux/%t"))
    assert any("reserved device name" in h for h in cross_fs_hazards("CON.flac"))
    # …but a token-bearing segment can't be judged until rip time.
    assert cross_fs_hazards("aux %A/%t") == []


def test_cross_fs_trailing_dot_or_space_flagged() -> None:
    from platterpus.settings_validation import cross_fs_hazards

    assert any("dot/space" in h for h in cross_fs_hazards("Best Of./%t"))
    assert any("dot/space" in h for h in cross_fs_hazards("Best Of /%t"))
    assert cross_fs_hazards("Best Of/%t") == []


# --- cross_fs_hazards: the properties ----------------------------------------
#
# The portability warning makes two claims, and each is checked against
# something other than its own implementation:
#
#  1. **Characters.** It names exactly the Windows-reserved characters that the
#     template writes into EVERY rip's path — so the reference is what the argv
#     builder actually hands cyanrip (`scheme_from_template`), not a second
#     scanner. (This is also where the "%%-unfold runs before token blanking"
#     question is settled: blanking only ever removes a "%" and a letter, and no
#     letter is reserved, so the order cannot change which characters are named.)
#  2. **Segments.** A segment holding a TAG token is value-dependent and is not
#     judged; every other segment is judged on the text it puts in the path. The
#     oracle is built with the template: each segment is drawn with the verdict it
#     must get.

_RESERVED_CHARS = frozenset('<>:"\\|?*')


def _named_characters(hazards: list[str]) -> set[str]:
    """The reserved characters a hazard list names (the one char-scan message)."""
    prefix, suffix = "the character(s) ", " are reserved on Windows"
    named: set[str] = set()
    for hazard in hazards:
        if hazard.startswith(prefix) and hazard.endswith(suffix):
            named |= set(hazard[len(prefix) : -len(suffix)].split(" "))
    return named


@given(
    template=st.one_of(
        st.text(max_size=40),
        st.text(alphabet='<>:"\\|?*%AadntyYNz{}/ .', max_size=30),
    )
)
@settings(max_examples=300, deadline=None)
def test_cross_fs_names_exactly_the_reserved_chars_that_reach_the_path(
    template: str,
) -> None:
    from platterpus.settings_validation import cross_fs_hazards

    written = set(scheme_from_template(template, year="1995")) & _RESERVED_CHARS
    assert _named_characters(cross_fs_hazards(template)) == written


def _quoted_segments(hazards: list[str], marker: str) -> set[str]:
    """The segments named by every hazard containing ``marker``."""
    return {h.split("“", 1)[1].split("”", 1)[0] for h in hazards if marker in h}


#: A plain word that is neither a reserved name nor ends in a dot or space.
_CLEAN_WORD = st.text(alphabet="abcxyz019-_()", min_size=1, max_size=6).filter(
    lambda w: w.lower() not in {"con", "prn", "aux", "nul"}
)
#: Letters that are not tokens anywhere: an unknown "%q" is kept in the path as
#: typed. ("N" and "M" became known tokens on 2026-09-25, so they are not here.)
_UNKNOWN_TOKEN = st.sampled_from("bcefgqzBCDEFG").map(lambda c: "%" + c)
#: A piece of text containing a "%" that is NOT a tag token.
_PERCENT_LITERAL = st.one_of(st.just("%%"), _UNKNOWN_TOKEN)


@st.composite
def _segment_with_verdict(draw: st.DrawFn) -> tuple[str, bool, bool]:
    """``(segment, is_reserved_name, ends_in_dot_or_space)`` as the path sees it."""
    kind = draw(st.sampled_from(["reserved", "trailing", "clean", "token"]))
    percent = draw(st.one_of(st.just(""), _PERCENT_LITERAL))
    if kind == "reserved":
        name = draw(st.sampled_from(sorted(sv._WINDOWS_RESERVED_NAMES)))
        name = "".join(c.upper() if draw(st.booleans()) else c for c in name)
        # Windows reserves "CON.anything" too; a "%" after the dot is still text.
        ext = draw(st.sampled_from(["", ".flac", ".txt"]))
        return (name + (ext + percent if ext else ""), True, False)
    if kind == "trailing":
        word = draw(_CLEAN_WORD)
        tail = draw(st.sampled_from([".", " ", "..", ". "]))
        return (word + percent + tail, False, True)
    if kind == "clean":
        word = draw(_CLEAN_WORD)
        return (word + percent + draw(_CLEAN_WORD), False, False)
    # A tag token makes the segment value-dependent, however hazardous the rest
    # of it looks: "aux %A" is a name the ALBUM ARTIST decides.
    token = "%" + draw(st.sampled_from(sorted(sv._KNOWN_TEMPLATE_TOKENS)))
    decoy = draw(st.sampled_from(["aux ", "CON.", "Best Of.", ""]))
    return (
        decoy + token + percent + draw(st.sampled_from(["", ".", " "])),
        False,
        False,
    )


@given(segments=st.lists(_segment_with_verdict(), min_size=1, max_size=6))
@settings(max_examples=300, deadline=None)
def test_cross_fs_judges_every_segment_that_holds_no_tag_token(
    segments: list[tuple[str, bool, bool]],
) -> None:
    from platterpus.settings_validation import cross_fs_hazards

    hazards = cross_fs_hazards("/".join(seg for seg, _, _ in segments))
    assert _quoted_segments(hazards, "reserved device name") == {
        seg for seg, reserved, _ in segments if reserved
    }
    assert _quoted_segments(hazards, "dot/space") == {
        seg for seg, _, trailing in segments if trailing
    }


def test_a_percent_that_is_not_a_tag_token_does_not_hide_a_segment() -> None:
    """Regression (found by the property above, 2026-09-25).

    The segment checks skipped any segment containing a "%", on the reasoning
    that a TOKEN makes it value-dependent. But "%%" is a literal percent and an
    unknown "%q" is kept as typed, so those segments reach the path verbatim —
    and "CON.%%" is the reserved device name CON with an extension.
    """
    from platterpus.settings_validation import cross_fs_hazards

    assert any("reserved device name" in h for h in cross_fs_hazards("CON.%%/%t"))
    assert any("dot/space" in h for h in cross_fs_hazards("Bonus%%./%t"))
    assert any("dot/space" in h for h in cross_fs_hazards("Take %q./%t"))
    # A real tag token still defers the verdict to rip time.
    assert cross_fs_hazards("CON.%A/%t") == []


# --- Library folder (optional dir — auto-move feature) ------------------------


def test_library_dir_empty_is_valid_feature_off() -> None:
    """Empty = the auto-move feature is off — a fresh default config must not
    warn or error on it."""
    issues = sv.validate_config(Config(library_dir=""))
    assert not any(i.field == "library_dir" for i in issues)


def test_library_dir_relative_is_error() -> None:
    issues = sv.validate_config(Config(library_dir="music/library"))
    assert any(i.field == "library_dir" and i.is_error() for i in issues)


def test_library_dir_control_char_only_is_error() -> None:
    """A control char that str.strip() classifies as whitespace must not slip
    through the 'empty means off' branch into the persisted config."""
    issues = sv.validate_config(Config(library_dir="\x1f"))
    assert any(i.field == "library_dir" and i.is_error() for i in issues)


# --- Values that become a path SEGMENT inside a dependency --------------------
#
# Regression suite for the audit of 2026-07-31. `safe_path_segment` (the
# unknown-album path) already refused "." / ".." and `_year_token` already refused
# them for %Y — but the ordinary known-disc path fed the album artist / album
# title / track title straight into `cyanrip -a`, which cyanrip substitutes into
# the `-D`/`-F` naming schemes. cyanrip maps the path-ILLEGAL characters ("/",
# ":") and nothing maps the two path-REFERENCE segments, so an album titled ".."
# made -D resolve above the output directory.


@pytest.mark.parametrize("value", ["..", ".", " .. ", "..  ", "  ."])
def test_path_reference_values_are_rejected(value: str) -> None:
    """A tag value that IS a directory reference can't be a folder name."""
    problem = sv.path_segment_issue("Album title", value)
    assert problem, f"{value!r} must be rejected"
    assert "Album title" in problem  # specific: names the field
    assert "outside" in problem  # and says WHY


@pytest.mark.parametrize("value", ["\t.\n", "\x0b..", "..\x0c"])
def test_path_reference_padded_with_c0_whitespace_is_rejected(value: str) -> None:
    """The C0 characters str.strip() treats as whitespace (\\t \\n \\v \\f) are
    rejected outright by the control-char rule — a different message, but the
    value is still refused, which is the property that matters."""
    assert sv.path_segment_issue("Album title", value) != ""


@pytest.mark.parametrize(
    "value",
    [
        "...",  # three dots is an ordinary directory name
        "Vol. 2.",  # a trailing dot is legal on the Linux target
        "..and Justice for All",
        ".hidden",
        "AC/DC",  # cyanrip maps "/" inside a value — not our job
        "Every Breath You Take: The Classics",
        "東京事変",
        "",  # blank: the required-field check owns that message
        " ",
    ],
)
def test_ordinary_values_are_not_rejected(value: str) -> None:
    """The guard must stay narrow: it is not a general-purpose sanitiser
    (Critical rule #3 — cyanrip owns naming)."""
    assert sv.path_segment_issue("Album title", value) == ""


@pytest.mark.parametrize("bad", ["a\x00b", "\x00", "Album\nTwo", "x\x1fy", "a\x7fb"])
def test_control_chars_in_a_tag_value_are_rejected(bad: str) -> None:
    """A NUL truncates the argv string handed to the ripper (and `subprocess`
    raises on it mid-rip); the other C0 characters have no business in a name."""
    problem = sv.path_segment_issue("Track 1’s title", bad)
    assert problem
    assert "illegal character" in problem


@given(
    prefix=st.text(alphabet=" \t\n\r\x0b\x0c", max_size=3),
    suffix=st.text(alphabet=" \t\n\r\x0b\x0c", max_size=3),
    dots=st.sampled_from([".", ".."]),
)
@settings(max_examples=200, deadline=None)
def test_padded_path_reference_is_always_rejected_property(
    prefix: str, suffix: str, dots: str
) -> None:
    """Whitespace padding must never smuggle a "."/".." past the guard, at any
    position — we can't see whether cyanrip trims a tag value before using it as
    a folder name, so the guard must not depend on the answer."""
    assert sv.path_segment_issue("Album title", prefix + dots + suffix) != ""


# --- Config-file values that had to be reset on load --------------------------


def test_describe_resets_is_empty_when_nothing_was_reset() -> None:
    assert sv.describe_resets([]) == ""


def test_describe_resets_names_the_field_the_old_and_the_new_value() -> None:
    """The notice exists so the user can put their real value back — so it must
    carry the message, what was on disk, and what is being used instead."""
    text = sv.describe_resets(
        [
            sv.ResetRecord(
                field="read_offset",
                message="Read offset must be between -5000 and 5000.",
                old_value="99999",
                new_value="0",
            )
        ]
    )
    assert "Read offset must be between -5000 and 5000." in text
    assert "99999" in text  # what was on disk
    assert "0" in text  # what is being used now
    assert "Settings" in text  # where to fix it


# --- CLI folder arguments -----------------------------------------------------


def test_resolve_input_directory_accepts_a_real_folder(tmp_path: Path) -> None:
    resolved, error = sv.resolve_input_directory("--ctdb-calibrate folder", tmp_path)
    assert error == ""
    assert resolved == tmp_path.resolve()


def test_resolve_input_directory_rejects_a_missing_folder(tmp_path: Path) -> None:
    """The old behaviour reported this as "No .flac files found", i.e. the wrong
    subsystem, plus an unrelated warning about a missing rip log."""
    resolved, error = sv.resolve_input_directory(
        "--ctdb-calibrate folder", tmp_path / "nope"
    )
    assert resolved is None
    assert "does not exist" in error


def test_resolve_input_directory_rejects_a_file(tmp_path: Path) -> None:
    target = tmp_path / "report.json"
    target.write_text("{}", encoding="utf-8")
    resolved, error = sv.resolve_input_directory("--ctdb-calibrate folder", target)
    assert resolved is None
    assert "not a folder" in error


def test_resolve_input_directory_returns_an_absolute_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A relative folder whose name starts with "-" ("./-x" normalises to "-x")
    made the FLACs under it come out as "-x/track.flac" argv entries, which
    `flac`/`metaflac` parse as OPTIONS. An absolute path can't: it starts "/"."""
    dashed = tmp_path / "-x"
    dashed.mkdir()
    monkeypatch.chdir(tmp_path)
    resolved, error = sv.resolve_input_directory(
        "--ctdb-calibrate folder", Path("./-x")
    )
    assert error == ""
    assert resolved is not None
    assert resolved.is_absolute()
    assert str(resolved).startswith("/")


def test_resolve_input_directory_logs_the_failure(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """CLAUDE.md: an input failure must reach the log file, so a bug report
    carries it."""
    with caplog.at_level(logging.ERROR, logger="platterpus.settings_validation"):
        sv.resolve_input_directory("--ctdb-calibrate folder", tmp_path / "nope")
    assert any("does not exist" in r.message for r in caplog.records)


def test_the_DISC_codes_are_known_so_settings_does_not_warn_about_them() -> None:
    """Maintainer decision 3A, 2026-09-25: `%N` and `%M` work in every surface.

    Settings used to warn that `%N` was an unknown code while the rip mapped it,
    so the preview and the real name disagreed.
    """
    issues = sv.validate_config(Config(track_template="%A/%d/CD %N of %M/%t - %n"))
    assert not [i for i in issues if i.field == "track_template"], issues


# --- D17: a crashing check is a WARNING, not a pass and not an error ----------


def _crash(*_args: object) -> list[sv.ValidationIssue]:
    raise RuntimeError("a validator bug")


def test_a_CRASHING_check_is_a_visible_warning_and_is_logged(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Maintainer ruling D17 (KDD-38, 2026-09-25). A crashing rule used to count as
    "no issue", so a value its check could not evaluate passed silently."""
    monkeypatch.setattr(sv, "_validate_dir", _crash)
    with caplog.at_level(logging.ERROR):
        issues = sv.validate_config(Config())
    crashed = [i for i in issues if i.field == "output_dir"]
    assert len(crashed) == 1, issues
    assert not crashed[0].is_error(), "a crash must not be an error: that resets"
    assert "couldn't check" in crashed[0].message
    assert any(r.exc_info for r in caplog.records), "the traceback must reach the log"


def test_a_CRASHING_check_neither_resets_the_value_nor_blocks_saving(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The reason D17 is a warning and not an error: at startup an error resets
    the field to its default, so a validator bug would reset a correct setting.
    Checked through the real load path and the real save check."""
    from platterpus import config as config_module

    monkeypatch.setattr(sv, "_validate_dir", _crash)
    mine = Config(output_dir="/srv/music/rips")
    config_module.take_load_resets()  # start from an empty record
    assert config_module._sanitized(mine).output_dir == "/srv/music/rips"
    assert config_module.take_load_resets() == []
    assert sv.field_error(mine, "output_dir") == ""


# --- Max retries vs the secure re-read: the PAIR ------------------------------
#
# `-Z N` needs N+1 identical reads and cyanrip stops after `-r` whole-track reads
# (cyanrip@faec4a8:src/cyanrip_main.c:997-1012), so Max retries <= N can never
# converge. Each value is in range alone; the pair is the defect.


def _pair_issues(max_retries: int, matches: int) -> list[sv.ValidationIssue]:
    config = dataclasses.replace(
        Config(), max_retries=max_retries, secure_rerip_matches=matches
    )
    return [
        i
        for i in sv.validate_config(config)
        if i.field in ("max_retries", "secure_rerip_matches")
    ]


@pytest.mark.parametrize(
    ("max_retries", "matches", "reads"),
    [(2, 2, 2), (1, 1, 1), (3, 3, 3), (4, 10, 4), (0, 10, 10)],
)
def test_a_max_retries_the_secure_re_read_cannot_fit_is_refused_on_both_fields(
    max_retries: int, matches: int, reads: int
) -> None:
    issues = _pair_issues(max_retries, matches)
    errors = [i for i in issues if i.is_error()]
    assert {i.field for i in errors} == {"max_retries", "secure_rerip_matches"}
    message = errors[0].message
    # Specific: both labels, the number of identical reads needed, and how many
    # reads -r allows — including cyanrip's own 10 when the setting is 0.
    assert sv.MAX_RETRIES_LABEL in message and sv.SECURE_REREP_LABEL in message
    assert f"{matches + 1} of its reads are identical" in message
    assert f"only {reads} time" in message
    if max_retries == 0:
        assert "default of 10" in message


@pytest.mark.parametrize(("max_retries", "matches"), [(3, 2), (2, 1), (0, 9)])
def test_a_pair_with_no_room_for_one_bad_read_is_a_warning_not_an_error(
    max_retries: int, matches: int
) -> None:
    """The Full run's `-r 3 -Z 2`: possible, but one bad read fails the track."""
    issues = _pair_issues(max_retries, matches)
    assert issues, "the zero-tolerance pair went unmentioned"
    assert not [i for i in issues if i.is_error()], issues
    assert {i.field for i in issues} == {"max_retries", "secure_rerip_matches"}
    assert "no room for a read that disagrees" in issues[0].message


@pytest.mark.parametrize(
    ("max_retries", "matches"),
    [
        (5, 2),
        (4, 2),
        (3, 1),
        (100, 10),
        (0, 8),
        # Off is never judged: with no -Z of the user's own, the only -Z a rip
        # sends is the worker's recovery bound, which caps itself below -r.
        (0, 0),
        (1, 0),
        (2, 0),
        (3, 0),
    ],
)
def test_pairs_that_leave_room_and_off_are_not_mentioned(
    max_retries: int, matches: int
) -> None:
    assert _pair_issues(max_retries, matches) == []


@pytest.mark.parametrize(("max_retries", "matches"), [(101, 2), (2, 11), (-1, 3)])
def test_an_out_of_range_half_is_the_range_rules_finding_alone(
    max_retries: int, matches: int
) -> None:
    """One cause per message (S-12): no pair verdict about a value already refused."""
    messages = [i.message for i in _pair_issues(max_retries, matches)]
    assert messages, "floor: the range rule itself must still refuse"
    assert all(" must be between " in m for m in messages), messages


def test_either_half_of_the_pair_is_refused_to_a_single_setting_writer() -> None:
    """`set max_retries 2` and `set secure_rerip_matches 5` must both be refused.

    `field_error` is what the script verb and every save-as-you-change control
    ask, about the ONE field they are writing. A pair rule reported on one field
    would let the other half be written.
    """
    too_low = dataclasses.replace(Config(), max_retries=2)  # with the default -Z 2
    assert "must be more than" in sv.field_error(too_low, "max_retries")
    too_many = dataclasses.replace(Config(), secure_rerip_matches=5)  # with -r 5
    assert "must be more than" in sv.field_error(too_many, "secure_rerip_matches")
    # The floor: the shipped defaults are writable, or both refusals above could
    # be a validator that refuses everything.
    assert sv.field_error(Config(), "max_retries") == ""
    assert sv.field_error(Config(), "secure_rerip_matches") == ""


def test_a_hand_edited_impossible_pair_is_reset_whole_and_said_so(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """At startup both halves go back to their defaults, which converge.

    Resetting only one would not do: `-r 5` with a saved `-Z 7` is still
    impossible. And the reset is logged at WARNING and recorded for display.
    """
    from platterpus import config as config_module
    from platterpus.cyanrip_cli import retries_flag_value, secure_reread_problem

    config_module.take_load_resets()
    hand_edited = dataclasses.replace(Config(), max_retries=5, secure_rerip_matches=7)
    with caplog.at_level(logging.WARNING, logger="platterpus.settings_validation"):
        sanitized = config_module._sanitized(hand_edited)
    assert (sanitized.max_retries, sanitized.secure_rerip_matches) == (
        Config().max_retries,
        Config().secure_rerip_matches,
    )
    assert (
        secure_reread_problem(
            repeat_rips=sanitized.secure_rerip_matches,
            retries=retries_flag_value(sanitized.max_retries),
        )
        == ""
    )
    resets = {r.field for r in config_module.take_load_resets()}
    assert {"max_retries", "secure_rerip_matches"} <= resets
    assert "max_retries" in caplog.text and "must be more than" in caplog.text


# --- Several formats in one rip (TASKS R216) --------------------------------


@pytest.mark.parametrize(
    ("value", "says"),
    [
        (["opus"], "must be text"),
        ("x" * 121, "at most 120"),
        ("Opus", "lowercase"),
        ("opus;alac", "lowercase"),
        ("opus,,alac", "empty entry"),
        ("flac", "always made"),
        ("ape", "is not a format"),
        ("opus,opus", "twice"),
    ],
)
def test_the_extra_formats_list_is_refused_with_its_own_reason(
    value: object, says: str
) -> None:
    """Type, length, character set and format, each with a message naming it."""
    issues = sv.validate_extra_output_formats(value, "flac")
    assert issues and all(i.field == "extra_output_formats" for i in issues)
    assert any(says in i.message and i.is_error() for i in issues), issues


def test_a_good_extra_formats_list_passes_and_the_output_format_is_a_warning() -> None:
    assert sv.validate_extra_output_formats("", "flac") == []
    assert sv.validate_extra_output_formats("opus,alac", "flac") == []
    assert sv.validate_extra_output_formats("opus, alac", "flac") == []
    # Already the Output format: made once, so saving it loses nothing.
    issues = sv.validate_extra_output_formats("mp3,opus", "mp3")
    assert [i.severity for i in issues] == [sv.SEVERITY_WARNING]
    # Through the whole validator, the pair is read from the config itself.
    whole = sv.validate_config(Config(output_format="mp3", extra_output_formats="mp3"))
    assert [i.field for i in whole if i.field == "extra_output_formats"] == [
        "extra_output_formats"
    ]
    assert not sv.errors_only(whole)


@pytest.mark.parametrize(
    ("output_format", "extras"),
    [("flac", "alac,aac"), ("alac", "aac"), ("aac", "alac"), ("mp3", "aac, alac")],
)
def test_two_formats_that_write_one_extension_are_refused(
    output_format: str, extras: str
) -> None:
    """TASKS R318: ALAC and AAC both write `.m4a` beside the FLAC, so one would
    overwrite the other's files. An error naming both and the extension, whether
    the pair is two ticks or the Output format and a tick."""
    issues = sv.validate_extra_output_formats(extras, output_format)
    errors = [i for i in issues if i.is_error()]
    assert len(errors) == 1, issues
    assert "alac" in errors[0].message and "aac" in errors[0].message
    assert ".m4a" in errors[0].message
    whole = sv.validate_config(
        Config(output_format=output_format, extra_output_formats=extras)
    )
    assert any(i.field == "extra_output_formats" for i in sv.errors_only(whole))
    # AAC on its own, beside any other format, is fine.
    assert sv.validate_extra_output_formats("aac,opus,wavpack", "flac") == []
