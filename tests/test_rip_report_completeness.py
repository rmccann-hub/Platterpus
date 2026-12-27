"""Report-completeness enforcement (0.4.10).

The rip report is the single "one file explains a rip" artifact, and its whole
value is that a consumer can rely on a section being THERE — present-or-explicitly
-null, never silently missing. This meta-test pins the exact top-level key set and
the `verification` sub-block set, so:

  * removing/renaming a section fails CI (a consumer would break), and
  * adding a new error/gate/section without also listing it here fails CI — which
    is the point: you can't add a check to the rip and forget to surface it in the
    JSON (the maintainer's "make sure there is a test or audit so we don't miss
    that"). Same shape as settings_validation's
    ``test_validated_field_names_matches_config_exactly``.

When you INTENTIONALLY add a section, update the expected set below (and bump
REPORT_SCHEMA_VERSION) in the same change.
"""

from __future__ import annotations

from platterpus.parsers.rip_log import RipLog
from platterpus.rip_report import build_report

# Every top-level key the report is contracted to carry (value may be null).
_EXPECTED_TOP_LEVEL_KEYS: frozenset[str] = frozenset(
    {
        "schema_version",
        "generator",
        "generated_at",
        "outcome",
        "timing",
        "environment",
        "settings",
        "disc",
        "log_creator",
        "verdict",
        "rip",
        "accuraterip_summary",
        "partially_accurate_summary",
        # v20: the ripper's own offset-variant fraction, verbatim. Its denominator
        # changed meaning between fork builds, so our sentence is derived from the
        # per-track results and this preserves what the binary actually printed.
        "partially_accurate_reported",
        "disc_duration",
        "paranoia_counts",
        "read_speed",
        "eta_trace",
        "album_loudness",
        "album_loudness_covers",
        "health_status",
        "ripper_health_status",
        "sha256_hash",
        "log_checksum",
        "log_parse",
        "tracks",
        "ctdb",
        "accuraterip_submission",
        "verification",
        "cover_art",
        "derived_extras",
        "issues",
        "checksums",
        "audio_md5",  # v24 — decoded-audio MD5; survives a retag, unlike checksums
        "debug",
        # v12: the verdict's denominator as a number, and the verbatim text of
        # the three companion files — so the one file the maintainer uploads is
        # enough to diagnose a rip. See rip_report's schema history.
        "completeness",
        "artifacts",
        "ripper_log_verification",
        # v16: every problem this rip noticed, enumerated in one place, read from
        # the process-wide collector that also wrote each one to the text log. The
        # section a triager opens first — see rip_report's schema history.
        "diagnostics",
        # v49: cyanrip's own --diagnostics records of the rip, each whole, with
        # the sentence saying what a reader may rely on (TASKS R160).
        "ripper_diagnostics",
        # v52: the kernel's SATA link errors about the drive during the rip
        # (TASKS R254), null until its post-rip check lands.
        "kernel_link",
        # v56: a cancelled rip's kept tracks and their checksums (TASKS R334,
        # D13 A); null for a rip that was not cancelled.
        "kept_tracks",
    }
)

# Every verification sub-block (each present-or-null; `gates` explains the nulls).
# `recompress` left in schema v33 (2026-10-07) with the setting it reported on.
_EXPECTED_VERIFICATION_KEYS: frozenset[str] = frozenset(
    {
        "gates",
        "flac_integrity",
        "transcode",
        "derived",
    }
)

# Every field the generator envelope must always carry.
_EXPECTED_GENERATOR_KEYS: frozenset[str] = frozenset(
    {"name", "version", "build_fingerprint"}
)


def test_top_level_keys_match_the_contract_exactly() -> None:
    # A minimal rip (empty log, nothing supplied) must STILL carry every section
    # key — present-or-null is the contract a consumer relies on.
    report = build_report(RipLog())
    got = set(report.keys())
    missing = _EXPECTED_TOP_LEVEL_KEYS - got
    extra = got - _EXPECTED_TOP_LEVEL_KEYS
    assert not missing, f"report is missing contracted section(s): {sorted(missing)}"
    assert not extra, (
        f"report grew undeclared section(s): {sorted(extra)} — add them to "
        "_EXPECTED_TOP_LEVEL_KEYS and bump REPORT_SCHEMA_VERSION"
    )


def test_verification_subblocks_match_the_contract_exactly() -> None:
    verification = build_report(RipLog())["verification"]
    got = set(verification.keys())
    assert got == _EXPECTED_VERIFICATION_KEYS, (
        f"verification sub-blocks changed: {sorted(got)} — update "
        "_EXPECTED_VERIFICATION_KEYS if intentional"
    )


def test_generator_envelope_keys_are_stable() -> None:
    got = set(build_report(RipLog())["generator"].keys())
    assert got == _EXPECTED_GENERATOR_KEYS


def test_every_top_level_section_is_present_even_on_the_minimal_envelope() -> None:
    # The "internals raised → minimal envelope" path is exempt (it's the failure
    # fallback), but the NORMAL empty-log path must be complete.
    report = build_report(RipLog())
    for key in _EXPECTED_TOP_LEVEL_KEYS:
        assert key in report, f"section {key!r} missing from a normal report"
