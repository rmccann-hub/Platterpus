"""Auditing a whole library of finished rips from its artifacts.

The v0.6.1 hardware plan asked a human to open files and read fields. The
maintainer's answer — *"either have them done by the application or give me a
command to do all of it at once"* — is right, and every question on that list is
answerable from what is already on disk.

The two assertions that matter most here are both about **not lying**:

* an empty FLAC in a rip that reports SUCCESS must read differently from one
  after a cancel (the first is a bug worth reporting, the second is documented
  upstream behaviour), and
* a library the audit cannot read must say so rather than come back clean.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from evidence_paths import evidence, evidence_dir

from platterpus import rip_audit
from platterpus.rip_audit import (
    LEVEL_NOTE,
    LEVEL_OK,
    LEVEL_WARN,
    audit_album,
    render,
    run_audit,
)


def _write(folder: Path, report: dict, *, flac_sizes: list[int] | None = None) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "Album.platterpus.json"
    path.write_text(json.dumps(report), encoding="utf-8")
    for i, size in enumerate(flac_sizes or [], start=1):
        (folder / f"{i:02d}.flac").write_bytes(b"x" * size)
    return path


_BIG = rip_audit.MIN_PLAUSIBLE_TRACK_BYTES * 10


def _healthy(**over: object) -> dict:
    """A report that a **fully clean fork rip** would actually produce.

    Deliberately complete rather than minimal. Every check in the registry must
    be able to reach a positive verdict from this fixture, because
    ``test_a_complete_rip_with_real_files_is_clean`` asserts the audit comes back
    with nothing to say — and a fixture missing the fields a check reads would
    make that test pass for the wrong reason (the check would go quiet, not
    clean). It was exactly that: the first real-hardware run of the embedded
    self-check found two checks running silently, and the reason this fixture had
    never noticed is that it never gave them anything to read.

    So: medium selection recorded, both halves of the command line present, and
    a pre-gap provenance row. Take any of them away and the audit says "not
    determined" — which is the behaviour the sibling tests below pin.
    """
    base: dict = {
        "album": "Healthy",
        # The ripper's error tally, as a clean fork rip records it. Without it the
        # completion check cannot reach OK (2026-09-25): an absent tally is "not
        # determined", never clean.
        "health_status": "No errors occurred",
        "rip": {
            "ripper_identity": "fork",
            "ripper_build": "platterpus-fork-ga04a94b",
            "rip_completed": True,
            "rip_completed_tracks": 2,
            "rip_completed_total": 2,
            # The fork echoes the command line it received; the argv check
            # compares it against what we recorded sending.
            #
            # It must echo `-t` and `-a` too, now that `ripper_argv` below sends
            # them for `cue_integrity`: `_audit_argv_agreement` diffs the two as
            # **sets of option tokens**, so a flag present in one and absent from
            # the other reads as "something between us altered the command line"
            # — a WARN, and a fixture-only one. One occurrence of each is enough
            # precisely because the comparison is set-based.
            "invoked_as": (
                "/usr/local/bin/cyanrip -d /dev/sr0 -N -W "
                "-t 1=title=One:isrc=GBAAM0000001 "
                "-t 2=title=Two:isrc=GBAAM0000002 -a album=Healthy"
            ),
            # The binary's OWN compiled-in statement of the round it came from,
            # plus our verdict on the same build. `handshake_note` cross-checks the
            # two, so a fixture carrying only one of them would leave that check
            # unable to reach the agreement it exists to confirm. The *closed*
            # shape is used deliberately: it is the one the round-7 release is the
            # first build ever to emit.
            "ripper_handshake_note": "round 7 lap 38 closed, verdict GO",
            "ripper_handshake_approval": "approved",
        },
        "outcome": {
            "status": "success",
            # Carries the `-t` tag blobs too, because `cue_integrity` checks the
            # cue's ISRCs against THE ONES WE SENT. An argv without them would
            # make that check report "not determined" — and this fixture's
            # contract (above) is that every registered check can reach a
            # POSITIVE verdict from it.
            "ripper_argv": [
                "/home/u/.local/bin/cyanrip",
                "-d",
                "/dev/sr0",
                "-N",
                "-W",
                "-t",
                "1=title=One:isrc=GBAAM0000001",
                "-t",
                "2=title=Two:isrc=GBAAM0000002",
                "-a",
                "album=Healthy",
            ],
        },
        # `lookup_disc_id` (v34) equal to the log's disc ID below, so the
        # disc-identity check confirms the disc looked up is the disc ripped.
        "disc": {
            "medium_basis": "disc-id",
            "lookup_disc_id": "pNtImOkdBm9RMBIalzx0w9cfsYY-",
        },
        # The TOC-derived pressing identity, so the disc-identity check has
        # something to confirm rather than something to miss.
        # `pregap_state: "known"` is not decoration — it is the tri-state the
        # cue check filters on. A length without a state could be a *guess*
        # ("unknown", where the fork tried and failed), and turning a guess into
        # an INDEX 00 accusation is the exact "not determined reported as
        # negative" failure this codebase keeps finding. So `cue_integrity`
        # accepts only measured pre-gaps, and a fixture that omits the state
        # leaves that check saying "not determined" — which drops `worst` to
        # `note` and fails every all-OK test below.
        # `copy_crc` and the `accuraterip` block are here for the same reason
        # everything else in this fixture is: `checksum_inventory` counts them and
        # states a denominator, so a fixture without them would leave that check
        # WARNING on a rip this file calls healthy — and a grade that can never be
        # clean tells the user nothing.
        # `filename` and `log_parse` are here because every real report carries
        # them (27 committed reports, all of them, on 2026-09-28) and the audio-file
        # check reads them to tell a track's file from one no track record names.
        # Without them this fixture would take the "not determined" path, and the
        # clean-rip test below would pass without the accounting ever running.
        # The names match what `_write` puts on disk.
        # `pre_emphasis: False` on each track and `-W` in the argv, as every rip
        # from 0.7.102 records them: the cue check judges FLAGS PRE from the two
        # (`cue_emphasis`), and without them it says "not determined".
        "log_parse": {"ok": True, "note": None},
        "tracks": [
            {
                "filename": "Artist/Healthy/01.flac",
                "pre_emphasis": False,
                "pregap_source": "TOC",
                "number": 1,
                "pregap_state": "known",
                "pregap_length_frames": 150,
                "copy_crc": "A1B2C3D4",
                "accuraterip": {
                    "v1": {"crc_validated": True},
                    "v2": {"crc_validated": True},
                    "offset_450": {"crc_validated": True},
                },
            },
            {
                "filename": "Artist/Healthy/02.flac",
                "pre_emphasis": False,
                "pregap_source": "TOC",
                "number": 2,
                "pregap_state": "known",
                "pregap_length_frames": 0,
                "copy_crc": "E5F60718",
                "accuraterip": {
                    "v1": {"crc_validated": True},
                    "v2": {"crc_validated": True},
                    "offset_450": {"crc_validated": True},
                },
            },
        ],
        "artifacts": {
            # The ripper's log and the EAC-style log, with the SAME per-track
            # CRCs as `tracks` above, because `eac_log_agreement` compares the
            # two texts (2026-09-30) and this fixture's contract is that every
            # check reaches ok. The EAC body carries our banner, which is how the
            # parity tooling tells our export from a log EAC wrote.
            "rip_log": {"text": _healthy_ripper_log()},
            "eac_log": {"text": _stamped_eac_log(_HEALTHY_EAC_BODY)},
            # A cue that is actually CORRECT — both ISRCs present, no INDEX 00
            # (track 2 has a measured zero pre-gap; track 1's lead-in gap is
            # never appended to a previous track), a real colon in the title.
            "cue": {"text": _healthy_cue(), "exists": True, "truncated": False},
        },
        # The RIPPER's verdict on its OWN log (schema v18). Present because the
        # `ripper_log_integrity` check reads it, and this fixture's whole contract
        # is that every registered check can reach a POSITIVE verdict from it —
        # a check that goes quiet for lack of input makes the "clean rip" test pass
        # for the wrong reason, which is exactly what happened to two checks on the
        # first real-hardware run.
        "ripper_log_verification": {
            "verdict": "verified",
            "detail": (
                "the ripper verified rip.log against its own FUN512 checksum — "
                "the log is a faithful, unmodified record of this rip"
            ),
            "log": "/music/Artist/Album/rip.log",
            "exit_code": 0,
            "argv": ["/home/u/.local/bin/cyanrip", "--verify-log", "rip.log"],
            "output": "",
        },
    }
    base.setdefault("rip", {})
    base["rip"].setdefault("musicbrainz_disc_id", "pNtImOkdBm9RMBIalzx0w9cfsYY-")
    base["rip"].setdefault("cddb_id", "E20DFE0E")
    base.update(over)  # type: ignore[arg-type]
    return base


def _healthy_cue() -> str:
    """A two-track cue with nothing wrong with it.

    Deliberately matches `_report`'s argv track-for-track: same ISRCs, same
    title, same track count. If this drifts from the argv the `cue_integrity`
    check will report a real disagreement, which is the point — the fixture is
    not allowed to be vaguer than the product.
    """
    return (
        'REM DISCID "E20DFE0E"\n'
        'TITLE "Healthy"\n'
        'FILE "01 - One.flac" WAVE\n'
        "  TRACK 01 AUDIO\n"
        '    TITLE "One"\n'
        "    ISRC GBAAM0000001\n"
        "    INDEX 01 00:00:00\n"
        'FILE "02 - Two.flac" WAVE\n'
        "  TRACK 02 AUDIO\n"
        '    TITLE "Two"\n'
        "    ISRC GBAAM0000002\n"
        "    INDEX 01 00:00:00\n"
    )


def _healthy_ripper_log() -> str:
    """The smallest cyanrip log whose two tracks carry `_healthy`'s copy CRCs."""
    return (
        "cyanrip 0.9.4-rc2+platterpus.19 (platterpus-fork-ga04a94b)\n"
        "Tracks:\n"
        "Track 1 read successfully!\n"
        "  EAC CRC32:     A1B2C3D4\n"
        "Track 2 read successfully!\n"
        "  EAC CRC32:     E5F60718\n"
    )


#: An EAC-layout body with our banner and `_healthy`'s two copy CRCs.
_HEALTHY_EAC_BODY: str = (
    "Platterpus rip log in EAC's layout, not produced by Exact Audio Copy\n\n"
    "Track  1\n"
    "     Copy CRC A1B2C3D4\n"
    "     Copy OK\n\n"
    "Track  2\n"
    "     Copy CRC E5F60718\n"
    "     Copy OK\n"
)


def _stamped_eac_log(body: str = "Track  1\n     Copy OK\n") -> str:
    """An EAC-style log carrying a VALID checksum footer.

    Built with the renderer's own footer function rather than a hand-typed hash,
    so the fixture cannot drift from the verifier: if the checksum format ever
    changes, this fixture changes with it instead of quietly starting to fail
    verification and turning the positive control into a false alarm.
    """
    from platterpus.eac_log_export import _checksum_footer

    return body + _checksum_footer(body)


# --- the empty-file check, and why it must read two different ways -----------


def test_empty_audio_after_a_cancel_is_reported_as_expected(tmp_path: Path) -> None:
    """The fork measured this (round 4, Q9, and its US-102): cyanrip logs a track, CRC
    and all, when it is read, and writes every file after the album's last track. Kill
    it and you get a 0-byte FLAC for a "successful" track. That is
    upstream behaviour, not corruption, and telling the user it is corruption
    would send them hunting a disc problem that does not exist.
    """
    report = _healthy()
    report["rip"]["rip_completed"] = False
    report["outcome"] = {"status": "cancelled"}
    album = audit_album(_write(tmp_path / "a", report, flac_sizes=[_BIG, 0]))

    empty = [f for f in album.findings if "empty/truncated" in f.text]
    assert len(empty) == 1
    assert "EXPECTED, not corruption" in empty[0].text
    assert "Re-rip" in empty[0].text


def test_empty_audio_in_a_SUCCESSFUL_rip_is_reported_as_a_bug(tmp_path: Path) -> None:
    """The other half, and the one that would otherwise hide. A rip claiming
    success with a 0-byte track means we verified audio that is not there —
    which is the app making a claim it cannot support."""
    album = audit_album(_write(tmp_path / "a", _healthy(), flac_sizes=[_BIG, 0]))

    empty = [f for f in album.findings if "empty/truncated" in f.text]
    assert len(empty) == 1
    assert "should not happen" in empty[0].text
    assert "EXPECTED" not in empty[0].text


def test_a_complete_rip_with_real_files_is_clean(tmp_path: Path) -> None:
    """Positive control. Without it every check above could be an auditor that
    warns about everything."""
    album = audit_album(_write(tmp_path / "a", _healthy(), flac_sizes=[_BIG, _BIG]))
    assert album.worst == LEVEL_OK, [f.text for f in album.findings]
    assert album.empty_files == 0


# --- completion is tri-state -------------------------------------------------


def test_an_absent_completion_footer_is_not_a_failure_verdict(tmp_path: Path) -> None:
    """`None` means the ripper never got to tell us — a killed rip, or a log
    from before the fork emitted the footer. `False` means it finished and
    reported failure. Rendering the first as the second would accuse a rip that
    may have been fine."""
    report = _healthy()
    del report["rip"]["rip_completed"]
    album = audit_album(_write(tmp_path / "a", report, flac_sizes=[_BIG]))

    assert album.completed is None
    assert any("footer is absent" in f.text for f in album.findings)
    assert not any("did NOT complete" in f.text for f in album.findings)


def test_an_incomplete_rip_carries_the_rippers_own_counts_and_reason(
    tmp_path: Path,
) -> None:
    report = _healthy()
    report["rip"].update(
        rip_completed=False,
        rip_completed_tracks=2,
        rip_completed_total=14,
        rip_completed_reason="interrupted by user",
    )
    album = audit_album(_write(tmp_path / "a", report, flac_sizes=[_BIG]))
    text = " ".join(f.text for f in album.findings)
    assert "2 of 14" in text
    assert "interrupted by user" in text


# --- a reported completion is graded on the ripper's own numbers -----------
#
# Round 21 §C, built 2026-09-25: the OK used to come from the boolean alone, with
# `done` and `total` printed and compared with nothing and the error count read
# nowhere. Every real disc since has been clean, so these are constructed cases.


def _completion_findings(**rip: object) -> list[tuple[str, str]]:
    report = _healthy()
    report["rip"].update(rip)
    album = rip_audit.AlbumAudit(folder=Path("x"))
    rip_audit._audit_completion(report, album)
    return [(f.level, f.text) for f in album.findings]


def test_a_clean_complete_rip_is_ok_and_says_what_it_checked() -> None:
    findings = _completion_findings()
    assert findings == [(LEVEL_OK, "rip completed (2 of 2 tracks, no errors)")]


def test_completed_over_fewer_tracks_than_the_disc_is_a_warning_not_ok() -> None:
    findings = _completion_findings(rip_completed_tracks=12, rip_completed_total=14)
    levels = [level for level, _ in findings]
    assert LEVEL_OK not in levels and LEVEL_WARN in levels
    assert any(
        "12 of 14" in text and "contradicts itself" in text for _, text in findings
    )


def test_completed_over_zero_tracks_is_a_warning() -> None:
    findings = _completion_findings(rip_completed_tracks=0, rip_completed_total=0)
    assert LEVEL_OK not in [level for level, _ in findings]


def test_completed_with_ripping_errors_is_a_warning_naming_them() -> None:
    report = _healthy()
    report["health_status"] = "3 ripping errors"
    album = rip_audit.AlbumAudit(folder=Path("x"))
    rip_audit._audit_completion(report, album)
    assert album.worst == LEVEL_WARN
    assert any("3 ripping errors" in f.text for f in album.findings)
    assert not any(f.level == LEVEL_OK for f in album.findings)


def _errors_in_track_2(
    *,
    kept_read: str,
    verified: bool,
    skips: int = 2,
    track1_skips: int = 0,
    kept_counts: dict[str, int] | None = None,
) -> dict[str, object]:
    """Run C section N's shape on the 2-track fixture: the album pass counted
    2 ripping errors, both paranoia skips in track 2 (per its `-j` record), and
    the verified-read chase replaced track 2 with a read AccurateRip verified.

    ``kept_counts`` is the replacing read's own paranoia counters; run C's chase
    read 5 printed READ, VERIFY and OVERLAP and no SKIP
    (`round36full1022asecurerereadverifiedread.txt`, its last block)."""
    report = _healthy()
    report["health_status"] = "2 ripping errors"
    report["disc"] = {
        "error_positions": {
            "state": "read",
            "tracks": [
                {
                    "number": n,
                    "state": "read",
                    "read_errors": 0,
                    "skips": skips if n == 2 else track1_skips,
                    "complete": True,
                    "count_agrees_with_counters": True,
                }
                for n in (1, 2)
            ],
        }
    }
    for track in report["tracks"]:
        if track["number"] == 2:
            track["accuraterip_verified"] = verified
            track["paranoia_counts"] = (
                {"READ": 1205, "VERIFY": 85, "OVERLAP": 17}
                if kept_counts is None
                else kept_counts
            )
    report["read_speed"] = {
        "retried_tracks": [
            {
                "track": 2,
                "replaced": kept_read != "first_read",
                "replaced_because": "accuraterip"
                if kept_read != "first_read"
                else None,
                "kept_read": kept_read,
            }
        ]
    }
    return report


def test_errors_only_in_a_replaced_verified_read_do_not_warn() -> None:
    """Run C, section N, 2026-10-22: the chase's attempt 5 was AccurateRip
    verified and kept (16/16 AR), and the audit still warned "completed with 2
    ripping errors", about the first read the album no longer holds."""
    report = _errors_in_track_2(kept_read="verified_reread", verified=True)
    album = rip_audit.AlbumAudit(folder=Path("x"))
    rip_audit._audit_completion(report, album)
    assert album.worst == LEVEL_OK, [f.text for f in album.findings]
    (ok,) = [f.text for f in album.findings if f.level == LEVEL_OK]
    assert "no errors in the reads it keeps" in ok and "track(s) 2" in ok, ok


def test_errors_in_a_kept_or_unverified_read_still_warn() -> None:
    """The narrowing, from both sides: the first read kept (run C's own full
    rip, track 16 `first_read`), a replacement AccurateRip did not verify, and
    a count the per-track record does not account for all keep the warning."""
    for report in (
        _errors_in_track_2(kept_read="first_read", verified=False),
        _errors_in_track_2(kept_read="securing_pass", verified=False),
        _errors_in_track_2(kept_read="verified_reread", verified=True, skips=1),
        # Per-track counts summing past the tally: the population is not closed.
        _errors_in_track_2(kept_read="verified_reread", verified=True, track1_skips=1),
        # The replacement skipped too, or printed no counters at all (TASKS R59):
        # "no errors in the reads it keeps" would then be a claim nobody checked.
        _errors_in_track_2(
            kept_read="verified_reread", verified=True, kept_counts={"SKIP": 1}
        ),
        _errors_in_track_2(kept_read="verified_reread", verified=True, kept_counts={}),
    ):
        album = rip_audit.AlbumAudit(folder=Path("x"))
        rip_audit._audit_completion(report, album)
        assert album.worst == LEVEL_WARN, [f.text for f in album.findings]
        assert any("2 ripping errors" in f.text for f in album.findings)


def test_an_encoder_failure_in_the_tally_also_withholds_ok() -> None:
    report = _healthy()
    report["health_status"] = "1 encoder error"
    album = rip_audit.AlbumAudit(folder=Path("x"))
    rip_audit._audit_completion(report, album)
    assert album.worst == LEVEL_WARN


def test_missing_counts_or_tally_are_not_determined_rather_than_ok() -> None:
    for over in ({"rip_completed_tracks": None}, {"rip_completed_total": "14"}):
        findings = _completion_findings(**over)
        levels = [level for level, _ in findings]
        assert LEVEL_OK not in levels and LEVEL_NOTE in levels, (over, findings)
    report = _healthy()
    del report["health_status"]
    album = rip_audit.AlbumAudit(folder=Path("x"))
    rip_audit._audit_completion(report, album)
    assert not any(f.level == LEVEL_OK for f in album.findings)
    assert any("not determined" in f.text for f in album.findings)


def test_a_bool_is_not_a_track_count() -> None:
    """`True == 1` in Python, so `True of True` would otherwise compare equal."""
    findings = _completion_findings(rip_completed_tracks=True, rip_completed_total=True)
    assert LEVEL_OK not in [level for level, _ in findings]


# --- failures carry what is needed to reproduce them -------------------------


def test_a_failed_rip_reports_exit_code_and_command(tmp_path: Path) -> None:
    report = _healthy()
    report["outcome"] = {
        "status": "failed",
        "failure_hint": "Invalid track number 17, list has 16 tracks!",
        "ripper_exit_code": 1,
        "ripper_command_display": "cyanrip -d /dev/sr0 -N -t 17=",
    }
    album = audit_album(_write(tmp_path / "a", report, flac_sizes=[_BIG]))
    text = " ".join(f.text for f in album.findings)
    assert "16 tracks" in text
    assert "exit code: 1" in text
    assert "-t 17=" in text


def test_a_never_reaped_child_reads_as_null_not_zero(tmp_path: Path) -> None:
    """A child wedged in a drive ioctl is never reaped, and `0` there would read
    as a clean exit."""
    report = _healthy()
    report["outcome"] = {"status": "failed", "ripper_exit_code": None}
    album = audit_album(_write(tmp_path / "a", report, flac_sizes=[_BIG]))
    assert any("not reaped (null)" in f.text for f in album.findings)


def test_a_failed_rip_says_which_pass_each_exit_code_describes(tmp_path: Path) -> None:
    """Schema v31: the album pass's code leads, the securing pass's is beside it,
    and the command (the LAST run) is labelled as the securing pass's."""
    report = _healthy()
    report["outcome"] = {
        "status": "failed",
        "ripper_exit_code": 1,
        "securing_pass_started": True,
        "securing_pass_exit_code": 0,
        "ripper_command_display": "cyanrip -d /dev/sr0 -Z 2 -l 18",
    }
    album = audit_album(_write(tmp_path / "a", report, flac_sizes=[_BIG]))
    texts = [f.text for f in album.findings]
    assert "album pass ripper exit code: 1" in texts
    assert "securing pass ripper exit code: 0" in texts
    assert any(
        t.startswith("command (the securing pass's, the last run): ") for t in texts
    )


def test_a_failed_rip_without_a_securing_pass_names_only_the_album_pass(
    tmp_path: Path,
) -> None:
    report = _healthy()
    report["outcome"] = {
        "status": "failed",
        "ripper_exit_code": 1,
        "securing_pass_started": False,
        "securing_pass_exit_code": None,
        "ripper_command_display": "cyanrip -d /dev/sr0",
    }
    album = audit_album(_write(tmp_path / "a", report, flac_sizes=[_BIG]))
    texts = [f.text for f in album.findings]
    assert "album pass ripper exit code: 1" in texts
    assert not any("securing pass" in t for t in texts)
    assert "command: cyanrip -d /dev/sr0" in texts


# --- multi-disc ---------------------------------------------------------------


def test_an_undetermined_medium_warns_that_titles_may_be_wrong(tmp_path: Path) -> None:
    report = _healthy()
    report["disc"] = {
        "medium_basis": "undetermined-first",
        "medium_undetermined": True,
        "medium_detail": "Could not determine which of this release's 4 discs...",
    }
    album = audit_album(_write(tmp_path / "a", report, flac_sizes=[_BIG]))
    assert album.worst == LEVEL_WARN
    assert any("may belong to a different disc" in f.text for f in album.findings)


def test_a_resolved_medium_does_not_warn(tmp_path: Path) -> None:
    report = _healthy()
    report["disc"] = {
        "medium_basis": "disc-id",
        "medium_undetermined": False,
        "lookup_disc_id": report["rip"]["musicbrainz_disc_id"],
    }
    album = audit_album(_write(tmp_path / "a", report, flac_sizes=[_BIG]))
    assert album.worst == LEVEL_OK


def test_an_unknown_disc_rip_has_no_disc_of_a_set_to_identify(tmp_path: Path) -> None:
    """The Full acceptance run of 2026-12-14, Z10 (TASKS R359): the first run to
    rip an unknown disc failed `expect-album-audit` because this check reached
    only a note for it. The report records the unknown mode and no release, so
    the check reaches ok, by that fact."""
    report = _healthy()
    report["disc"] = {
        "unknown": True,
        "release_found_by": "no_release",
        "musicbrainz_release_id": None,
        "medium_basis": None,
        "medium_undetermined": False,
    }
    album = audit_album(_write(tmp_path / "a", report, flac_sizes=[_BIG]))
    medium = album.by_check["medium"]
    assert [f.level for f in medium] == [LEVEL_OK]
    assert "unknown-disc rip" in medium[0].text


def test_an_unknown_disc_rip_that_names_a_release_warns(tmp_path: Path) -> None:
    """Unknown mode with a release id contradicts itself: the tags may be that
    release's, and which disc of it is not recorded, so it is not ok."""
    report = _healthy()
    report["disc"] = {
        "unknown": True,
        "musicbrainz_release_id": "53d0f596-95a3-4e60-b4aa-09f5f7532b1e",
        "medium_basis": None,
    }
    album = audit_album(_write(tmp_path / "a", report, flac_sizes=[_BIG]))
    assert [f.level for f in album.by_check["medium"]] == [LEVEL_WARN]


def test_a_report_that_records_no_medium_and_no_mode_still_only_notes(
    tmp_path: Path,
) -> None:
    """The old report shape says nothing either way: the note stays, so a run
    that needs the disc identified still sees that it was not."""
    report = _healthy()
    report["disc"] = {"medium_basis": None}
    album = audit_album(_write(tmp_path / "a", report, flac_sizes=[_BIG]))
    assert [f.level for f in album.by_check["medium"]] == [LEVEL_NOTE]


# --- the headline nobody has had yet -----------------------------------------


def test_a_successful_subchannel_read_is_called_out_loudly(tmp_path: Path) -> None:
    """As of v0.6.1 the fork's Q-subchannel path has never executed
    successfully anywhere — disc images always fail into `unknown`. The first
    real one is a result, and it must not be buried in a per-album line."""
    report = _healthy(tracks=[{"pregap_source": "sub-channel (not signalled by TOC)"}])
    audits = [audit_album(_write(tmp_path / "a", report, flac_sizes=[_BIG]))]
    text = render(audits, tmp_path)
    assert "SUB-CHANNEL pre-gap read SUCCEEDED" in text


def test_the_headline_is_absent_when_no_subchannel_read_happened(
    tmp_path: Path,
) -> None:
    """Guards the guard: if the banner fired unconditionally it would be
    meaningless, and the test above would pass forever."""
    audits = [audit_album(_write(tmp_path / "a", _healthy(), flac_sizes=[_BIG]))]
    assert "SUCCEEDED" not in render(audits, tmp_path)


def test_the_unknown_pregap_reasons_stay_distinguishable(tmp_path: Path) -> None:
    """ "Sub-channel unreadable" and "CRC mismatches" are two different failure
    modes the fork's contract lists separately, and both are results."""
    report = _healthy(
        tracks=[
            {
                "pregap_state": "unknown",
                "pregap_unknown_reason": "sub-channel unreadable",
            },
            {
                "pregap_state": "unknown",
                "pregap_unknown_reason": "sub-channel CRC mismatches",
            },
        ]
    )
    album = audit_album(_write(tmp_path / "a", report, flac_sizes=[_BIG]))
    assert len(album.pregap_sources) == 2


# --- it never raises, and never comes back falsely clean ---------------------


@pytest.mark.parametrize(
    "content", ["", "not json", "[]", '{"tracks": "not a list"}', "\x00\x01", "null"]
)
def test_a_broken_report_is_reported_not_crashed_on(
    tmp_path: Path, content: str
) -> None:
    """A live library contains half-written JSON from interrupted rips. An
    auditor that dies on the first one is useless exactly when it is needed —
    and one that silently skips it is worse, because the album vanishes from
    the report."""
    folder = tmp_path / "a"
    folder.mkdir()
    path = folder / "Album.platterpus.json"
    path.write_text(content, encoding="utf-8")
    album = audit_album(path)
    assert album.findings, "a broken report produced no findings at all"


def test_an_empty_library_says_so_rather_than_looking_clean(tmp_path: Path) -> None:
    """Exit 0 with no output would read as "everything is fine"."""
    text = render([], tmp_path)
    assert "No .platterpus.json reports found" in text
    assert run_audit(tmp_path) == 0


def test_the_exit_code_distinguishes_a_clean_library_from_one_needing_work(
    tmp_path: Path,
) -> None:
    """Proves the exit code can be both. A checker that always returns 0 is
    decoration."""
    clean = tmp_path / "clean"
    _write(clean / "a", _healthy(), flac_sizes=[_BIG])
    assert run_audit(clean) == 0

    dirty = tmp_path / "dirty"
    bad = _healthy()
    bad["outcome"] = {"status": "failed"}
    _write(dirty / "a", bad, flac_sizes=[_BIG])
    assert run_audit(dirty) == 1


def test_it_walks_subfolders(tmp_path: Path) -> None:
    """A rips folder is a tree of album folders, not a flat directory."""
    _write(tmp_path / "Artist" / "Album One", _healthy(), flac_sizes=[_BIG])
    _write(tmp_path / "Artist" / "Album Two", _healthy(), flac_sizes=[_BIG])
    assert len(rip_audit.find_reports(tmp_path)) == 2


def test_the_audit_is_read_only(tmp_path: Path) -> None:
    """It runs against a live library, so it must not touch it. Compares the
    full tree before and after, including file sizes and mtimes."""
    _write(tmp_path / "a", _healthy(), flac_sizes=[_BIG, 0])

    def snapshot() -> set[tuple[str, int]]:
        return {
            (str(p.relative_to(tmp_path)), p.stat().st_size)
            for p in sorted(tmp_path.rglob("*"))
            if p.is_file()
        }

    before = snapshot()
    run_audit(tmp_path)
    assert snapshot() == before


def test_the_cli_flag_is_wired(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A fully-implemented feature reachable from nothing is a failure this
    project has shipped — so drive the real entry point and watch it arrive.

    **Behavioural, not a grep (2026-09-25).** The first version asserted that
    ``"--audit-rips"`` and ``"rip_audit.run_audit("`` both appeared in `app.py`'s
    source. A commented-out call satisfies that: ``return 0  #
    rip_audit.run_audit(folder)`` keeps both substrings and audits nothing, and
    the old test passed against it (revert-probed). So this calls ``app.main``
    with the flag, with `run_audit` replaced by a spy, and asserts what a comment
    cannot fake: the spy ran once, on the folder the user named (resolved, which
    is the boundary validation `main` owes it), and its return value became the
    process's exit code. Startup that touches the real user config and log is
    neutralised the same way `tests/test_app.py::_stub_startup` does it, and a
    `MainWindow` being built would mean the flag fell through to the GUI.
    """
    from platterpus import app

    monkeypatch.setattr("platterpus.logging_setup.configure_logging", lambda: None)
    monkeypatch.setattr("platterpus.logging_setup.set_debug_logging", lambda v: None)

    class _Cfg:
        debug_logging = False

    monkeypatch.setattr("platterpus.config.load", lambda: _Cfg())
    import platterpus.ui.main_window as mw

    monkeypatch.setattr(
        mw,
        "MainWindow",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("main window built")),
    )

    seen: list[Path] = []

    def _spy(folder: Path) -> int:
        seen.append(folder)
        return 7  # distinctive, so "returned 0 by default" cannot pass

    monkeypatch.setattr(rip_audit, "run_audit", _spy)
    rc = app.main(["--audit-rips", str(tmp_path)])
    assert seen == [tmp_path.resolve()], (
        f"--audit-rips did not reach rip_audit.run_audit with the named folder; "
        f"calls were {seen}"
    )
    assert rc == 7, f"run_audit's result was not the exit code (got {rc})"


# --- the registry, and the automatic per-rip block ---------------------------
#
# "Does the check happen automatically and get added to the json file? include
# all checks you need and any future or past checks too, should be easy."
# Yes, and the registry is what makes "easy" true: a future check is one
# function plus one row in CHECKS, and it then runs in both surfaces at once.


def test_every_registered_check_is_accounted_for(tmp_path: Path) -> None:
    """The core registry invariant, and the reason it is a registry.

    Every check must appear in `checks_run` or `checks_skipped` — never simply
    vanish. A findings list that is short because a check did not execute reads
    identically to one that is short because nothing was wrong, and this
    codebase has shipped that confusion three times.
    """
    block = rip_audit.self_check_block(_healthy(), tmp_path)
    accounted = set(block["checks_run"]) | set(block["checks_skipped"])
    registered = {c.name for c in rip_audit.CHECKS}
    assert accounted == registered, f"unaccounted: {registered ^ accounted}"


def test_a_file_check_is_SKIPPED_not_passed_when_there_is_no_folder() -> None:
    """The distinction the whole tri-state discipline exists for. Reading a
    report without its album folder cannot prove the audio is fine, and must
    not imply it did."""
    block = rip_audit.self_check_block(_healthy(), None)
    file_checks = [c.name for c in rip_audit.CHECKS if c.needs_files]
    assert file_checks, "no check touches the filesystem; this test is vacuous"
    for name in file_checks:
        assert name in block["checks_skipped"]
        assert name not in block["checks_run"]


def test_a_check_that_raises_is_reported_and_the_rest_still_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An auditor that dies halfway through a library is worse than one that
    reports a broken check. Proves the guard fires AND that it is not a
    swallow — the failure is named in the findings."""

    def boom(report: dict, album: rip_audit.AlbumAudit) -> None:
        raise RuntimeError("deliberate")

    broken = rip_audit.Check("exploding", "?", False, boom)
    monkeypatch.setattr(rip_audit, "CHECKS", (broken, *rip_audit.CHECKS))

    block = rip_audit.self_check_block(_healthy(), tmp_path)
    assert "exploding" in block["checks_skipped"]
    assert any("could not run" in f["text"] for f in block["findings"])
    # ...and the real checks still ran.
    assert "ripper_build" in block["checks_run"]


def test_the_registry_is_not_trivially_small() -> None:
    """Floor. Every sweep above is "for each check", satisfied by an empty
    registry."""
    assert len(rip_audit.CHECKS) >= 5
    assert len({c.name for c in rip_audit.CHECKS}) == len(rip_audit.CHECKS)
    assert all(c.question.endswith("?") for c in rip_audit.CHECKS)


def test_the_block_is_embedded_in_a_written_report(tmp_path: Path) -> None:
    """End-to-end, through the real writer: the user gets this without asking.

    Also the regression for a real defect — the first run of this reported
    "completion footer absent" for a log that had one, because the parser knew
    `rip_completed` and the report never serialized it.
    """
    from platterpus.parsers.rip_log import RipLog, TrackResult
    from platterpus.rip_report import write_report

    (tmp_path / "01.flac").write_bytes(b"x" * _BIG)
    log_file = tmp_path / "Album.log"
    log_file.write_text("x", encoding="utf-8")

    out = write_report(
        RipLog(
            log_creator="cyanrip 0.9.4-rc1",
            ripper_build="platterpus-fork-ga04a94b",
            rip_completed=True,
            rip_completed_tracks=1,
            rip_completed_total=1,
            # What the parser writes for `Ripping errors: 0`; without it the
            # completion check reports the tally as not determined (2026-09-25).
            health_status="No errors occurred",
            tracks=(TrackResult(1),),
        ),
        log_file=log_file,
        generated_at="2026-08-02T00:00:00Z",
    )
    assert out is not None
    block = json.loads(Path(out).read_text(encoding="utf-8"))["self_check"]
    assert block["schema"] == rip_audit.SELF_CHECK_SCHEMA
    assert set(block["checks_run"]) == {c.name for c in rip_audit.CHECKS}
    assert any("rip completed (1 of 1" in f["text"] for f in block["findings"]), block[
        "findings"
    ]


def test_the_bulk_audit_and_the_embedded_block_agree(tmp_path: Path) -> None:
    """Two surfaces, one registry — so they cannot word the same finding
    differently. If these diverge, one of them has grown its own check.

    Asserted as exact equality on the check-produced findings. The bulk audit
    additionally appends the rip's verdict line, which the embedded block has
    no reason to duplicate (it is already elsewhere in the same JSON), so that
    one trailing entry is excluded by *position* rather than by matching on its
    text — matching on text would let a real divergence hide behind a filter.
    """
    report = _healthy()
    path = _write(tmp_path / "a", report, flac_sizes=[_BIG])

    embedded = [
        f["text"] for f in rip_audit.self_check_block(report, path.parent)["findings"]
    ]
    bulk = [f.text for f in audit_album(path).findings]

    assert embedded, "the embedded block produced no findings at all"
    assert bulk[: len(embedded)] == embedded, (
        f"the two surfaces disagree:\n  embedded: {embedded}\n  bulk    : {bulk}"
    )
    # And the only extra is the verdict line the bulk report adds.
    assert len(bulk) - len(embedded) <= 1


# --- the three checks added after "the logs must include everything" ---------


def test_a_command_line_that_changed_in_transit_is_caught(tmp_path: Path) -> None:
    """Both halves of this comparison existed and nothing compared them.

    We record the argv we spawned; the fork prints the argv it received (our
    handshake ask A3). The pair exists *specifically* so a wrapper, a shell or
    the Distrobox host-export altering an argument becomes visible — and a
    difference nothing looks at is not visible. This is the look.
    """
    report = _healthy()
    report["outcome"]["ripper_argv"] = ["cyanrip", "-d", "/dev/sr0", "-N", "-o", "flac"]
    report["rip"]["invoked_as"] = "/usr/bin/cyanrip -d /dev/sr0 -o flac"  # -N vanished

    album = audit_album(_write(tmp_path / "a", report, flac_sizes=[_BIG]))
    hit = [f for f in album.findings if "changed in transit" in f.text]
    assert len(hit) == 1, [f.text for f in album.findings]
    assert "-N" in hit[0].text
    assert album.worst == LEVEL_WARN


def test_matching_command_lines_do_not_warn(tmp_path: Path) -> None:
    """The positive control, and it must tolerate legitimate differences: the
    ripper's argv[0] is the resolved absolute path behind the host export while
    ours is the wrapper we invoked, and its line is shell-formatted. Comparing
    strings would cry wolf on every single rip."""
    report = _healthy()
    report["outcome"]["ripper_argv"] = ["cyanrip", "-d", "/dev/sr0", "-N", "-o", "flac"]
    report["rip"]["invoked_as"] = (
        "/home/u/src/cyanrip/build/src/cyanrip -d /dev/sr0 -N -o flac"
    )
    album = audit_album(_write(tmp_path / "a", report, flac_sizes=[_BIG]))
    assert not any("changed in transit" in f.text for f in album.findings)
    assert any("received the" in f.text for f in album.findings)


def test_a_missing_argv_half_reports_not_determined_rather_than_nothing(
    tmp_path: Path,
) -> None:
    """A half-missing comparison must say so — it must NOT go quiet.

    This test previously asserted the opposite (silence when a half is absent),
    on the reasoning that an older rip or a stock cyanrip that does not print
    ``Invoked as:`` should not be reported as a mismatch. That reasoning is
    sound and the conclusion was wrong: a check that says nothing is
    indistinguishable in the report from a check that found everything in
    order, and the first real-hardware run of the embedded ``self_check``
    demonstrated it — ``argv_agreement`` appeared in ``checks_run`` while no
    finding mentioned it.

    "Not a mismatch" and "nothing to say" are different claims. The fix is to
    report the *reason* rather than to fall silent.
    """
    report = _healthy()
    report["rip"].pop("invoked_as")  # stock cyanrip does not print it
    album = audit_album(_write(tmp_path / "a", report, flac_sizes=[_BIG]))

    # Still not accused of a mismatch...
    assert not any("transit" in f.text for f in album.findings)
    assert not any("received the" in f.text for f in album.findings)
    # ...but it is on the record as undetermined, with the reason.
    undetermined = [
        f for f in album.findings if "command-line agreement not determined" in f.text
    ]
    assert len(undetermined) == 1
    assert "Invoked as" in undetermined[0].text
    assert undetermined[0].level != LEVEL_OK


# --- the RIPPER's verdict on its own log (round 7 lap 10, J3) ----------------
#
# A second check, not an extension of the one below, and the split is the finding:
# `our_log_integrity` verifies the file WE wrote against the checksum WE computed,
# which agrees with itself no matter what we did to somebody else's file. On the rig
# it reported "the EAC-style log matches its own SHA-256 footer" on a rip that
# shipped a cyanrip log cyanrip itself would reject.


def test_a_rejected_ripper_log_warns_and_names_the_evidence(tmp_path: Path) -> None:
    """The case that shipped. WARN, with the argv and exit code the user can re-run.

    An accusation against an archival artifact has to be checkable — a bare "the log
    is bad" leaves the user with nothing to do but believe us.
    """
    report = _healthy()
    report["ripper_log_verification"] = {
        "verdict": "failed",
        "detail": (
            "the ripper REJECTED rip.log: it does not match its own FUN512 checksum"
        ),
        "log": "/music/Artist/Album/rip.log",
        "exit_code": 1,
        "argv": ["/home/u/.local/bin/cyanrip", "--verify-log", "rip.log"],
        "output": "Log checksum mismatch!",
    }
    album = audit_album(_write(tmp_path / "bad", report, flac_sizes=[_BIG]))

    assert album.worst == LEVEL_WARN, [(f.level, f.text) for f in album.findings]
    text = " ".join(f.text for f in album.findings)
    assert "REJECTED" in text
    assert "--verify-log" in text, "the finding does not say how to reproduce it"
    assert "exited 1" in text


def test_a_verified_ripper_log_is_an_ok_finding(tmp_path: Path) -> None:
    """The positive control. Without it the check could pass by never firing."""
    album = audit_album(_write(tmp_path / "good", _healthy(), flac_sizes=[_BIG]))
    assert album.worst == LEVEL_OK, [(f.level, f.text) for f in album.findings]
    assert any("FUN512" in f.text for f in album.findings), (
        "no finding mentions the ripper's own checksum, so the check said nothing"
    )


def test_a_not_determined_ripper_log_is_a_note_never_a_warning(
    tmp_path: Path,
) -> None:
    """An absent verifier is not a failed verification.

    This is the state a user on stock cyanrip, or with no ripper on the machine,
    actually hits — so getting it wrong would make the audit cry wolf on every
    ordinary rip, which trains people to ignore it as surely as a false pass lets a
    bug through.
    """
    report = _healthy()
    report["ripper_log_verification"] = {
        "verdict": "not_determined",
        "detail": "this ripper build does not accept --verify-log",
        "log": "rip.log",
        "exit_code": 1,
        "argv": ["cyanrip", "--verify-log", "rip.log"],
        "output": "Unable to parse command line argument: --verify-log",
    }
    album = audit_album(_write(tmp_path / "nd", report, flac_sizes=[_BIG]))
    assert album.worst == LEVEL_NOTE, [(f.level, f.text) for f in album.findings]
    assert any("--verify-log" in f.text for f in album.findings)


def test_an_absent_block_says_so_rather_than_going_quiet(tmp_path: Path) -> None:
    """A fourth state: the verification never ran (an older report, an early exit).

    Reported as a NOTE rather than omitted, because a findings list that is short
    because a check did not execute reads identically to one that is short because
    nothing was wrong — the confusion `run_checks`'s floor exists to prevent.
    """
    report = _healthy()
    report.pop("ripper_log_verification", None)
    album = audit_album(_write(tmp_path / "absent", report, flac_sizes=[_BIG]))
    assert album.worst == LEVEL_NOTE
    assert any("did not record" in f.text for f in album.findings)
    assert any("not a failed verification" in f.text for f in album.findings)


def test_both_log_integrity_checks_are_registered_and_distinct() -> None:
    """Neither may substitute for the other.

    Merging them would let a pass on ours (easy, and ours to control) imply a pass
    on the ripper's (the one that caught a real defect). The names must also say
    WHOSE log each is about — the old name `log_integrity` read as "is the log
    intact", which is precisely the claim it was not making.
    """
    from platterpus.rip_audit import CHECKS

    names = [c.name for c in CHECKS]
    assert "our_log_integrity" in names
    assert "ripper_log_integrity" in names
    ours = next(c for c in CHECKS if c.name == "our_log_integrity")
    theirs = next(c for c in CHECKS if c.name == "ripper_log_integrity")
    assert ours.run is not theirs.run
    assert "WE" in ours.question
    assert "RIPPER" in theirs.question
    # Neither needs the filesystem: the ripper's probe runs in the worker (it spawns
    # a container exec) and this registry runs inside `write_report`, in a GUI slot.
    assert not theirs.needs_files, (
        "a filesystem-touching check here would put a subprocess in a GUI slot"
    )


def test_an_altered_eac_log_is_detected(tmp_path: Path) -> None:
    """We publish the log's SHA-256 as an openly-verifiable integrity claim.
    Publishing a claim and never checking it ourselves is the weaker half of a
    promise."""
    from platterpus.eac_log_export import render_eac_style_log
    from platterpus.parsers.cyanrip_log import parse_cyanrip_log

    good = render_eac_style_log(
        parse_cyanrip_log(
            "cyanrip 0.9.4-rc1 (platterpus-fork-g1)\n"
            "Track 1 ripped and encoded successfully!\n"
        ),
        platterpus_version="0.6.1",
        build_fingerprint="test",
        encoder_versions={},
    )
    tampered = good.replace("Track  1", "Track  9", 1)
    assert tampered != good, "the tamper did not change anything; test is vacuous"

    cases = (
        ("intact", good, "matches its own"),
        ("tampered", tampered, "does NOT match"),
    )
    for folder_name, text, expect in cases:
        report = _healthy()
        report["artifacts"] = {"eac_log": {"text": text, "exists": True}}
        album = audit_album(_write(tmp_path / folder_name, report, flac_sizes=[_BIG]))
        assert any(expect in f.text for f in album.findings), (
            f"{folder_name}: expected {expect!r} in {[f.text for f in album.findings]}"
        )


def test_a_truncated_embedded_log_is_not_accused_of_tampering(tmp_path: Path) -> None:
    """A truncated *copy* cannot verify, and calling that a mismatch would be a
    false accusation against an intact file on disk."""
    report = _healthy()
    report["artifacts"] = {
        "eac_log": {"text": "partial...", "exists": True, "truncated": True}
    }
    album = audit_album(_write(tmp_path / "a", report, flac_sizes=[_BIG]))
    assert any("cannot be re-checked" in f.text for f in album.findings)
    assert not any("does NOT match" in f.text for f in album.findings)


def test_the_disc_identity_is_reported_for_cross_rip_comparison(tmp_path: Path) -> None:
    """TOC-derived, so it identifies the same pressing across re-rips no matter
    what the metadata says. Without it in the audit, "is this the same disc as
    last time?" needs the JSON opened by hand."""
    report = _healthy()
    report["rip"]["musicbrainz_disc_id"] = "oMp2k.ixH0QqrdaZzsARoRS.p6c-"
    report["rip"]["cddb_id"] = "14000603"
    album = audit_album(_write(tmp_path / "a", report, flac_sizes=[_BIG]))
    text = " ".join(f.text for f in album.findings)
    assert "oMp2k" in text and "14000603" in text


# --- THE FLOOR: a check that runs must say something -------------------------
#
# The third state `run_checks` originally missed. It distinguished "ran" from
# "skipped" carefully — and a check that ran and emitted nothing landed in
# `checks_run` with no finding anywhere, which in the report is indistinguishable
# from a check that found everything in order.
#
# It was not hypothetical. The first real-hardware run of the embedded
# `self_check` (The Police, 2026-08-02, stock cyanrip 0.9.3) listed eight checks
# run, zero skipped, and carried six findings. `pregap` and `argv_agreement` were
# the silent two, because stock cyanrip emits neither the rows nor the
# `Invoked as:` line they read. Auditing for that found two more — `medium` and
# `log_integrity` — plus `disc_identity`, which spoke but graded a SUCCESS as a
# note and so made `worst` read "note" for a flawless rip.
#
# CLAUDE.md: "Can this check be satisfied by finding nothing? Then give it a
# floor." This is that floor, applied to every registered check at once so the
# next one added cannot be silent either.


@pytest.mark.parametrize("check", rip_audit.CHECKS, ids=lambda c: c.name)
def test_every_check_speaks_for_a_healthy_rip(check, tmp_path: Path) -> None:
    """Each check, run alone against a complete report, must produce a finding."""
    album = rip_audit.AlbumAudit(folder=tmp_path)
    (tmp_path / "01.flac").write_bytes(b"x" * _BIG)
    check.run(_healthy(), album)
    assert album.findings, (
        f"check {check.name!r} ran and said nothing for a healthy rip — "
        f"silence is indistinguishable from 'all in order'"
    )


@pytest.mark.parametrize("check", rip_audit.CHECKS, ids=lambda c: c.name)
def test_every_check_speaks_for_an_empty_report(check, tmp_path: Path) -> None:
    """And for a report with none of the fields it reads — the case that actually
    produced the silence, since a stock-cyanrip rip is a report missing exactly
    the fork-only fields."""
    album = rip_audit.AlbumAudit(folder=tmp_path)
    check.run({}, album)
    assert album.findings, (
        f"check {check.name!r} went silent on a report with nothing in it; it must "
        f"report 'not determined' and why"
    )
    assert all(f.level != LEVEL_OK for f in album.findings), (
        f"check {check.name!r} reported OK for a report containing none of the "
        f"fields it reads"
    )


def test_a_silent_check_is_caught_by_run_checks_itself(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The structural backstop, proven with a deliberately silent check.

    The per-check fixes above are the *good* behaviour; this is what happens when
    a future check forgets. Without it, the guarantee would rest entirely on
    every author remembering — which is the thing that already failed twice.
    """
    silent = rip_audit.Check(
        "deliberately_silent", "Does nothing?", False, lambda report, album: None
    )
    monkeypatch.setattr(rip_audit, "CHECKS", (silent,))
    album = rip_audit.AlbumAudit(folder=tmp_path)
    ran, skipped = rip_audit.run_checks(_healthy(), tmp_path, album)

    assert ran == ["deliberately_silent"]
    assert skipped == []
    assert len(album.findings) == 1
    text = album.findings[0].text
    assert "deliberately_silent" in text
    assert "nothing to report" in text
    assert "not determined" in text  # and it says which way to read that
    assert album.findings[0].level != LEVEL_OK


def test_a_clean_fork_rip_reaches_an_all_ok_verdict(tmp_path: Path) -> None:
    """`worst` has to be able to reach `ok`, or it is not a verdict.

    The first real self_check block read `"worst": "note"` for a rip with nothing
    wrong with it, because one informational check was hard-coded to note level.
    A grade that can never be clean tells the user nothing.
    """
    album = audit_album(_write(tmp_path / "a", _healthy(), flac_sizes=[_BIG, _BIG]))
    assert album.worst == LEVEL_OK, [(f.level, f.text) for f in album.findings]
    # Floor: it reached OK by every check speaking positively, not by an empty
    # findings list.
    assert len(album.findings) >= len(rip_audit.CHECKS)


# --- the multi-pass false alarm (real hardware, 2026-08-03) -------------------


def _report_two_passes(*, first: list[str], last: list[str], invoked: str) -> dict:
    """A report from a rip that spawned the ripper twice.

    The shape a dynamic secure-rerip produces: a whole-disc pass, then a
    targeted `-Z N -l <tracks>` pass over the tracks AccurateRip did not verify.
    """
    return {
        "outcome": {
            "status": "success",
            "ripper_argv": last,
            "ripper_argv_first_pass": first,
        },
        "rip": {"invoked_as": invoked},
    }


def test_argv_agreement_compares_the_first_pass_not_the_last() -> None:
    """THE REGRESSION. A clean 14-track rip whose self-heal re-ripped 2 tracks was
    told *"the command line changed in transit … Something between us altered it"*,
    naming `-Z` and `-l` as injected. Nothing had altered anything: `invoked_as`
    comes from the whole-disc log (the FIRST pass) and `ripper_argv` held the
    auto-fix pass. Comparing them is comparing two different commands.

    A cross-check that accuses the user's system of tampering whenever the
    product's own auto-fix fires is worse than no cross-check — the false alarm
    lands on exactly the rips someone looks at closely.
    """
    first = ["/bin/cyanrip", "-d", "/dev/sr0", "-s", "667", "-o", "flac", "-N"]
    last = [*first, "-Z", "2", "-l", "3,5"]
    report = _report_two_passes(
        first=first,
        last=last,
        invoked="/usr/local/bin/cyanrip -d /dev/sr0 -s 667 -o flac -N",
    )
    album = rip_audit.AlbumAudit(folder=Path("/tmp/x"))
    rip_audit._audit_argv_agreement(report, album)

    texts = [f.text for f in album.findings]
    assert not any(f.level == rip_audit.LEVEL_WARN for f in album.findings), texts
    # And it says which pass it checked, so "the N flags we sent" is not read as
    # covering the auto-fix invocation too.
    assert any("whole-disc pass" in t for t in texts), texts


def test_argv_agreement_still_catches_a_real_mismatch_on_a_multi_pass_rip() -> None:
    """The floor. Fixing the false alarm must not disarm the check: a first pass
    whose flags genuinely differ from what the ripper reports receiving is still a
    warning, even when a second pass exists."""
    first = ["/bin/cyanrip", "-d", "/dev/sr0", "-s", "667", "-N"]
    report = _report_two_passes(
        first=first,
        last=[*first, "-Z", "2"],
        # `-N` vanished in transit — the case the check exists for.
        invoked="/usr/local/bin/cyanrip -d /dev/sr0 -s 667",
    )
    album = rip_audit.AlbumAudit(folder=Path("/tmp/x"))
    rip_audit._audit_argv_agreement(report, album)
    warns = [f.text for f in album.findings if f.level == rip_audit.LEVEL_WARN]
    assert warns, [f.text for f in album.findings]
    assert "-N" in warns[0]


def test_argv_agreement_on_a_single_pass_rip_does_not_mention_a_pass() -> None:
    """No `ripper_argv_first_pass` means one invocation; the message must not
    imply there were several."""
    argv = ["/bin/cyanrip", "-d", "/dev/sr0", "-N"]
    report = {
        "outcome": {"status": "success", "ripper_argv": argv},
        "rip": {"invoked_as": "/usr/local/bin/cyanrip -d /dev/sr0 -N"},
    }
    album = rip_audit.AlbumAudit(folder=Path("/tmp/x"))
    rip_audit._audit_argv_agreement(report, album)
    texts = [f.text for f in album.findings]
    assert not any(f.level == rip_audit.LEVEL_WARN for f in album.findings), texts
    assert not any("pass" in t for t in texts), texts


# --- Attested truncation: a signed but incomplete log -------------------------
#
# Round 14 lap 7 §B2. The cyanrip fork root-caused a defect in which
# `cyanrip_log_finish_report()` sat ABOVE the `end:` label while 24 `goto end`
# sites jumped past it — so an aborted run wrote a log with no completion footer,
# and `cyanrip_log_end()` (inside `end:`) then signed that truncated body with a
# FUN512 as if it were whole. Their fix is not in the reviewed pin and cannot be
# retroactive: every log already written by an affected build keeps this shape.


def _truncated(*, verified: bool) -> dict:
    """A report whose log has NO completion footer, with the checksum verdict set.

    Built from `_healthy()` so it differs from a good report in exactly the two
    fields under test — anything else would make a pass here evidence about the
    fixture rather than about the check.
    """
    report = _healthy()
    rip = dict(report.get("rip") or {})
    rip["rip_completed"] = None
    rip.pop("rip_completed_reason", None)
    report["rip"] = rip
    report["ripper_log_verification"] = {
        "verdict": "verified" if verified else "failed",
        "detail": "stand-in",
    }
    return report


def test_a_signed_log_with_no_footer_is_a_WARNING_not_a_note(tmp_path: Path) -> None:
    """**The conjunction is the finding, and neither half says it alone.**

    "The ripper verified this log" reads as reassuring. "The footer is absent —
    cut off, or an old build" reads as ambiguous. Both were true at once and both
    were friendly, so a signed fragment could be cited as an archival record.
    """
    album = rip_audit.AlbumAudit(folder=tmp_path)
    rip_audit._audit_completion(_truncated(verified=True), album)
    rows = [f for f in album.findings if "completion footer is absent" in f.text]
    assert len(rows) == 1, [f.text for f in album.findings]
    assert rows[0].level == LEVEL_WARN, rows[0].level
    assert "ATTESTED" in rows[0].text, rows[0].text


def test_an_unsigned_log_with_no_footer_stays_a_note(tmp_path: Path) -> None:
    """**The floor.** Without it the fix could have been "warn on any missing
    footer", which would flag every rip made by a build predating the footer and
    every genuinely killed one — the ambiguity the original NOTE exists for."""
    album = rip_audit.AlbumAudit(folder=tmp_path)
    rip_audit._audit_completion(_truncated(verified=False), album)
    rows = [f for f in album.findings if "completion footer is absent" in f.text]
    assert len(rows) == 1, [f.text for f in album.findings]
    assert rows[0].level == LEVEL_NOTE, rows[0].level
    assert "ATTESTED" not in rows[0].text, rows[0].text


def test_a_completed_rip_is_unaffected_by_either_verdict(tmp_path: Path) -> None:
    """A rip that finished must read OK whatever the checksum verdict says — the
    new branch is reached only when the footer is ABSENT, and a fix that leaked
    into the healthy path would be the worse defect."""
    for verified in (True, False):
        report = _healthy()
        report["ripper_log_verification"] = {
            "verdict": "verified" if verified else "failed"
        }
        album = rip_audit.AlbumAudit(folder=tmp_path)
        rip_audit._audit_completion(report, album)
        assert any(f.level == LEVEL_OK for f in album.findings), (
            f"a completed rip reported no OK row (verified={verified})"
        )
        assert not any("ATTESTED" in f.text for f in album.findings)


def _asked_for(n: int | None, **rip: object) -> list[tuple[str, str]]:
    report = _healthy()
    report["rip"].update(rip)
    report["completeness"] = {"tracks_expected": n} if n is not None else {}
    album = rip_audit.AlbumAudit(folder=Path("x"))
    rip_audit._audit_completion(report, album)
    return [(f.level, f.text) for f in album.findings]


def test_a_DELIBERATE_partial_rip_is_ok_not_a_contradiction() -> None:
    """The maintainer's quick run of 2026-09-26, in numbers: `-l 1,2` on a
    14-track disc, the footer reading "2 of 14", `completeness.tracks_expected`
    2. The first version of the stricter check compared with the disc total only
    and would have called every partial rip self-contradicting."""
    findings = _asked_for(2, rip_completed_tracks=2, rip_completed_total=14)
    assert findings == [
        (LEVEL_OK, "rip completed (2 of 14 tracks, the 2 asked for, no errors)")
    ]


def test_a_partial_rip_SHORT_of_what_was_asked_for_is_still_a_warning() -> None:
    """The other half: asking for fewer tracks must not excuse finishing fewer."""
    findings = _asked_for(3, rip_completed_tracks=2, rip_completed_total=14)
    assert LEVEL_OK not in [level for level, _ in findings]
    assert any("3 were asked for" in text for _, text in findings), findings


def test_with_NO_record_of_what_was_asked_the_disc_total_is_the_bar() -> None:
    """Absent `tracks_expected` (an offline parse), the whole-disc rule stands."""
    findings = _asked_for(None, rip_completed_tracks=2, rip_completed_total=14)
    assert LEVEL_WARN in [level for level, _ in findings]


# --- The AccurateRip match rule reads the confidence, not the words ------------
#
# Found 2026-09-26 while verifying the fork's round 27 lap 4: `.17` rewords its
# one-frame match to end "whole-track checksums not found", and `_ar_matched`
# rejected any result containing "not found". The rule now delegates to
# `accuraterip_is_match`, the one every other reader of AccurateRip results uses.

_ONE_FRAME_FROM_17 = "matches Accurip DB, confidence 200, one frame only; whole-track checksums not found"


@pytest.mark.parametrize(
    ("block", "matched"),
    [
        (
            {
                "result": "accurately ripped, confidence 129",
                "confidence": 129,
                "local_crc": "5D3C90CB",
            },
            True,
        ),
        (
            {
                "result": "not found, either a new pressing, or bad rip",
                "confidence": None,
                "local_crc": "0E91CD1A",
            },
            False,
        ),
        # `.17`'s one-frame match: a match whose words contain "not found".
        (
            {"result": _ONE_FRAME_FROM_17, "confidence": 200, "local_crc": "BF62B1DA"},
            True,
        ),
        # The legacy log format's wording holds neither phrase the text rule knew.
        (
            {"result": "Found, exact match", "confidence": 5, "local_crc": "95E6A189"},
            True,
        ),
        # A zero checksum compares equal to every zero in the database.
        (
            {
                "result": "matches Accurip DB, confidence 200",
                "confidence": 200,
                "local_crc": "00000000",
            },
            False,
        ),
        # Read from disk, so anything can be there; none of it may raise.
        ({"result": "accurately ripped", "confidence": "200"}, False),
        ({"result": "accurately ripped", "confidence": True}, False),
        ({"result": "accurately ripped", "confidence": 3, "local_crc": 7}, True),
        ({}, False),
        (None, False),
        ("accurately ripped", False),
    ],
)
def test_the_match_rule_reads_the_confidence_not_the_words(
    block: object, matched: bool
) -> None:
    assert rip_audit._ar_matched(block) is matched


@pytest.mark.parametrize(
    ("report", "expected"),
    [
        # The maintainer's 2026-09-26 quick run: two exact v1 and v2 matches.
        ("artifactsround27/round27derivedmp3report.json", "4/4"),
        # Round 26's section J: track 1 matched on frame 450 alone, so it is the
        # one track whose 450 line counts toward the ceiling.
        ("artifactsround26/round26aftercancelreport.json", "5/5"),
    ],
)
def test_the_inventory_on_real_reports_is_unchanged_by_the_rule(
    report: str, expected: str
) -> None:
    """The move to the confidence rule changes nothing on cyanrip's own output.

    Both real reports grade the same as they did under the text rule: every
    v1 and v2 line there is either "accurately ripped, confidence N" or "not
    found" with no confidence, and the two rules agree on both.
    """
    # Through the report's fixture (HR-2): a slim extract without `debug.lines`,
    # which the inventory does not read.
    data = json.loads(evidence(f"docs/handshake/{report}").read_text("utf-8"))
    album = rip_audit.AlbumAudit(folder=Path("x"))
    rip_audit._audit_checksum_inventory(data, album)
    texts = [f.text for f in album.findings if "AccurateRip inventory" in f.text]
    assert texts, [f.text for f in album.findings]
    assert f"AccurateRip inventory complete: {expected}" in texts[0], texts


# --- A file the ripper's log does not account for (the 2026-09-28 Full run, F6) --
#
# The cancelled rip of that run was stopped 39.63% into track 1. Its log lists no
# track, its report's track list is empty, and the folder held one file, the partial
# read of track 1. The self-check said "1 audio files, all with content" at OK.

#: Through its fixtures (HR-2 moved the folder off `main`): the README and the
#: MANIFEST byte for byte, the reports as slim extracts without `debug.lines`.
_ROUND28 = evidence_dir("docs/handshake/artifactsround28")


def _round28_albums() -> dict[str, tuple[dict, list[str]]]:
    """Each Full-run album's committed report and the FLAC names its folder held.

    Both halves come from the committed artifacts, not from this test: which report
    belongs to which folder is the README's own table (member path -> our file), and
    which FLACs a folder held is the bundle MANIFEST, which names every audio file it
    refused to carry (rule #8 keeps the audio itself out of the repository).
    """
    readme = (_ROUND28 / "README.md").read_text(encoding="utf-8")
    reports: dict[str, str] = {}
    for match in re.finditer(
        r"^\| `(?P<ours>round28full\w+report\.json)` \| "
        r"`album/(?P<folder>[^/`]+)/[^`]+\.platterpus\.json` \|",
        readme,
        re.MULTILINE,
    ):
        reports[match["folder"]] = match["ours"]
    manifest = (_ROUND28 / "round28fullmanifest.txt").read_text(encoding="utf-8")
    flacs: dict[str, list[str]] = {}
    for match in re.finditer(
        r"^  album/(?P<folder>[^/\n]+)/(?P<name>[^/\n]+\.flac) excluded",
        manifest,
        re.MULTILINE,
    ):
        flacs.setdefault(match["folder"], []).append(match["name"])
    assert set(flacs) <= set(reports), sorted(set(flacs) - set(reports))
    return {
        folder: (
            json.loads((_ROUND28 / reports[folder]).read_text(encoding="utf-8")),
            names,
        )
        for folder, names in flacs.items()
    }


def _audio_findings(findings: list[dict]) -> list[tuple[str, str]]:
    """The audio-file check's findings: every one of its sentences says "audio file"."""
    return [(f["level"], f["text"]) for f in findings if "audio file" in f["text"]]


def _stand_in_folder(folder: Path, names: list[str]) -> Path:
    """A folder holding a plausible-sized stand-in for each named FLAC.

    What the stand-in does that the real file does not: it holds no audio. The
    check reads only a file's name and size, and each stand-in is ten times the
    size below which a file is judged empty, as a real track or a 40% partial read
    is. Nothing here is audio, so rule #8 is not in play.
    """
    folder.mkdir(parents=True)
    for name in names:
        (folder / name).write_bytes(b"x" * _BIG)
    return folder


def test_the_full_runs_cancelled_rip_names_its_partial_file(tmp_path: Path) -> None:
    albums = _round28_albums()
    cancelled = [
        (report, names)
        for report, names in albums.values()
        if (report.get("outcome") or {}).get("status") == "cancelled"
    ]
    assert len(cancelled) == 1, "the Full run had exactly one cancelled rip"
    report, names = cancelled[0]
    assert names == ["01 - Roxanne.flac"]
    # The symptom as the run recorded it, so this test is about something.
    assert _audio_findings(report["self_check"]["findings"]) == [
        (LEVEL_OK, "1 audio files, all with content")
    ]

    block = rip_audit.self_check_block(report, _stand_in_folder(tmp_path / "a", names))
    found = _audio_findings(block["findings"])
    assert len(found) == 1, found
    level, text = found[0]
    assert level == LEVEL_NOTE, found
    assert "01 - Roxanne.flac" in text
    assert "does not account for" in text
    assert "while reading track 1" in text
    assert '"Interrupted at: track 1, mid-read"' in text
    assert "treat it as incomplete" in text
    assert "all with content" not in text


def test_every_complete_rip_of_the_full_run_keeps_its_audio_file_finding(
    tmp_path: Path,
) -> None:
    """The fix must not touch a normal rip: on every other album of the run, the
    audio-file finding is exactly the one its committed report carries.

    Floored, because a sweep over no albums would pass. The run had seven finished
    rips holding 38 FLACs between them: two whole discs, and five rips of two tracks.
    """
    albums = _round28_albums()
    compared = 0
    files = 0
    for index, (report, names) in enumerate(albums.values()):
        if (report.get("outcome") or {}).get("status") != "success":
            continue
        committed = _audio_findings(report["self_check"]["findings"])
        # Non-triviality: each committed finding is the clean one, with a count.
        assert committed == [(LEVEL_OK, f"{len(names)} audio files, all with content")]
        folder = _stand_in_folder(tmp_path / f"album{index:02d}", names)
        block = rip_audit.self_check_block(report, folder)
        assert _audio_findings(block["findings"]) == committed, names
        compared += 1
        files += len(names)
    assert compared >= 7, compared
    assert files >= 38, files


def _cancelled_mid_read(where: str | None) -> dict:
    """A report of a rip cancelled after track 1 finished: one track record."""
    report = _healthy()
    report["tracks"] = report["tracks"][:1]
    report["rip"]["rip_completed"] = False
    report["rip"]["interrupted_at"] = where
    report["outcome"] = {"status": "cancelled"}
    return report


def test_a_partial_read_after_a_finished_track_is_named_and_not_ok(
    tmp_path: Path,
) -> None:
    """The log names 01.flac; 02.flac is the read that was in progress."""
    album = audit_album(
        _write(
            tmp_path / "a",
            _cancelled_mid_read("track 2, mid-read"),
            flac_sizes=[_BIG, _BIG],
        )
    )
    audio = [(f.level, f.text) for f in album.findings if "audio file" in f.text]
    assert (
        LEVEL_OK,
        "1 audio file(s) the ripper's log accounts for, all with content",
    ) in audio
    notes = [t for level, t in audio if level == LEVEL_NOTE]
    assert len(notes) == 1, audio
    assert "02.flac" in notes[0] and "01.flac" not in notes[0]
    assert "while reading track 2" in notes[0]
    assert not [t for _, t in audio if "2 audio files, all with content" in t]


def test_an_unnamed_file_after_a_stop_between_tracks_is_not_called_partial(
    tmp_path: Path,
) -> None:
    """No read was in progress, so the finding must not say one was."""
    album = audit_album(
        _write(
            tmp_path / "a",
            _cancelled_mid_read("between tracks, no read in progress"),
            flac_sizes=[_BIG, _BIG],
        )
    )
    notes = [
        f.text for f in album.findings if f.level == LEVEL_NOTE and "02.flac" in f.text
    ]
    assert len(notes) == 1, [f.text for f in album.findings]
    assert "partial file" not in notes[0]
    assert "did not finish" in notes[0]


def test_an_unnamed_file_in_a_SUCCESSFUL_rip_is_a_warning(tmp_path: Path) -> None:
    """A rip that reports success should hold only the files its log names."""
    path = _write(tmp_path / "a", _healthy(), flac_sizes=[_BIG, _BIG])
    (path.parent / "03 - Stray.flac").write_bytes(b"x" * _BIG)
    album = audit_album(path)
    warns = [
        f.text for f in album.findings if f.level == LEVEL_WARN and "Stray" in f.text
    ]
    assert len(warns) == 1, [f.text for f in album.findings]
    assert "reports SUCCESS" in warns[0]
    assert not [
        f for f in album.findings if "3 audio files, all with content" in f.text
    ]


def test_a_truncated_log_makes_the_accounting_a_floor(tmp_path: Path) -> None:
    """A cut-off log may have finished a track it never recorded, so an unnamed
    file is not called incomplete, and not a warning either: not determined."""
    report = _cancelled_mid_read("track 2, mid-read")
    report["log_parse"] = {"ok": True, "note": "the ripper's log was cut off"}
    album = audit_album(_write(tmp_path / "a", report, flac_sizes=[_BIG, _BIG]))
    named = [f for f in album.findings if "02.flac" in f.text]
    assert len(named) == 1, [f.text for f in album.findings]
    assert named[0].level == LEVEL_NOTE
    assert "not determined" in named[0].text
    assert "treat" not in named[0].text


def test_a_track_record_with_no_file_name_makes_the_accounting_a_floor(
    tmp_path: Path,
) -> None:
    """A track the log recorded without its `File(s):` line (a block cut short)
    may own the file nothing names, so that file is not accused of anything."""
    report = _healthy()
    del report["tracks"][1]["filename"]
    album = audit_album(_write(tmp_path / "a", report, flac_sizes=[_BIG, _BIG]))
    named = [f for f in album.findings if "02.flac" in f.text]
    assert len(named) == 1, [f.text for f in album.findings]
    assert named[0].level == LEVEL_NOTE
    assert "1 of its track record(s) name no file" in named[0].text
    assert "not determined" in named[0].text


@pytest.mark.parametrize("missing", ["log_parse", "tracks"])
def test_a_report_that_cannot_say_which_files_its_log_names_is_unchanged(
    tmp_path: Path, missing: str
) -> None:
    """No parsed log, or no track list: no accounting, so the old finding, and no
    file is accused."""
    report = _healthy()
    del report[missing]
    album = audit_album(_write(tmp_path / "a", report, flac_sizes=[_BIG, _BIG, _BIG]))
    audio = [(f.level, f.text) for f in album.findings if "audio file" in f.text]
    assert audio == [(LEVEL_OK, "3 audio files, all with content")], audio


def test_a_complete_rip_keeps_its_exact_audio_file_finding(tmp_path: Path) -> None:
    """The accounting runs on the healthy fixture, and changes nothing there."""
    album = audit_album(_write(tmp_path / "a", _healthy(), flac_sizes=[_BIG, _BIG]))
    audio = [(f.level, f.text) for f in album.findings if "audio file" in f.text]
    assert audio == [(LEVEL_OK, "2 audio files, all with content")], audio


# --- `eac_log_agreement` when the "ripper's log" is one of our own exports --------
#
# The second caller of `parity.compare_logs`. Its reference side is meant to be
# cyanrip's own log; if a report embeds one of OUR EAC-layout exports there, the
# check compares our export with itself and every track matches. Before the fix
# that read "the EAC-style log's copy CRCs match the ripper's log on all 14
# track(s)" at OK (`parity-baseline-is-ours`, 2026-10-05). Real round-29 files.

#: Both logs byte for byte, through their fixtures (HR-2).
_R29_EXPORT = evidence("docs/handshake/artifactsround29/round29fullwholedisceac.log")
_R29_RIPPER_LOG = evidence("docs/handshake/artifactsround29/round29fullwholedisc.log")
_R29_BANNER = "Platterpus rip log in EAC's layout, not produced by Exact Audio Copy"


def _agreement_findings(rip_log_text: str, eac_log_text: str) -> list[tuple[str, str]]:
    """What `eac_log_agreement` says about a report embedding these two texts."""
    report = {
        "artifacts": {
            "rip_log": {"text": rip_log_text},
            "eac_log": {"text": eac_log_text},
        }
    }
    album = rip_audit.AlbumAudit(folder=Path("x"))
    rip_audit._audit_eac_log_agreement(report, album)
    return [(f.level, f.text) for f in album.findings]


def test_agreement_against_our_own_export_is_not_determined_and_names_the_line() -> (
    None
):
    export = _R29_EXPORT.read_text(encoding="utf-8")
    assert export.splitlines()[0] == _R29_BANNER, "the fixture must be our export"
    findings = _agreement_findings(export, export)
    assert len(findings) == 1, findings
    level, text = findings[0]
    assert level == LEVEL_WARN, findings
    assert f"`{_R29_BANNER}`" in text, text
    assert "not determined" in text and "DISAGREE" not in text, text


def test_agreement_against_the_real_ripper_log_is_still_ok() -> None:
    """The converse, so the new branch is not a refusal of everything: the same
    export against the ripper's own log of that rip agrees on every track."""
    findings = _agreement_findings(
        _R29_RIPPER_LOG.read_text(encoding="utf-8"),
        _R29_EXPORT.read_text(encoding="utf-8"),
    )
    assert findings == [
        (
            LEVEL_OK,
            "the EAC-style log's copy CRCs match the ripper's log on all 14 track(s)",
        )
    ], findings


def test_errors_in_replaced_reads_never_raises_and_declines_garbage() -> None:
    """The attribution reads a report written by another process: anything it
    cannot read is not determined (None), never an exception or a guess."""
    from platterpus.replaced_read_errors import errors_in_replaced_reads

    for garbage in (
        {},
        {"health_status": "2 ripping errors"},
        {"health_status": "2 ripping errors", "disc": {"error_positions": "x"}},
        {
            "health_status": "2 ripping errors",
            "disc": {"error_positions": {"state": "read", "tracks": [{"state": 1}]}},
        },
        {"health_status": 7, "disc": None, "tracks": "x", "read_speed": []},
    ):
        assert errors_in_replaced_reads(garbage) is None, garbage


def _disc_isrc_report(*, prefer_sent: bool) -> dict:
    """Run D's shape on the 2-track fixture: MusicBrainz gave track 2 the code
    `USZ010001709` (a zero where the disc has a letter O), the disc's own
    `Disc ISRC:` row reads `USZO10001709`, and the cue carries the disc's."""
    report = _healthy()
    argv = report["outcome"]["ripper_argv"]
    argv[argv.index("2=title=Two:isrc=GBAAM0000002")] = "2=title=Two:isrc=USZ010001709"
    if prefer_sent:
        argv.append("--prefer-disc-isrc")
    report["tracks"][0].update(disc_isrc="GBAAM0000001", disc_isrc_state="code")
    report["tracks"][1].update(disc_isrc="USZO10001709", disc_isrc_state="code")
    cue = _healthy_cue().replace("ISRC GBAAM0000002", "ISRC USZO10001709")
    report["artifacts"]["cue"]["text"] = cue
    return report


def test_a_cue_carrying_the_discs_isrc_under_prefer_disc_isrc_is_not_a_warning() -> (
    None
):
    """Runs A and D, 2026-10-21/22: we sent `--prefer-disc-isrc`, the cue
    carried the disc's codes (A's all fourteen equal to EAC's cue), and
    `cue_integrity` warned "ISRC(s) differ from what we sent". The cue is right;
    the difference from MusicBrainz is a note naming both codes."""
    album = rip_audit.AlbumAudit(folder=Path("x"))
    rip_audit._audit_cue_integrity(_disc_isrc_report(prefer_sent=True), album)
    texts = [(f.level, f.text) for f in album.findings if "ISRC" in f.text]
    assert not any(level == LEVEL_WARN for level, _ in texts), texts
    (note,) = [text for level, text in texts if level == LEVEL_NOTE]
    assert "USZO10001709" in note and "USZ010001709" in note, note
    assert any(level == LEVEL_OK for level, _ in texts), texts


def test_without_prefer_disc_isrc_a_cue_that_differs_from_what_we_sent_warns() -> None:
    """The other side of the narrowing: without the flag the ripper writes what
    we sent, so a cue carrying anything else is still the warning it was."""
    album = rip_audit.AlbumAudit(folder=Path("x"))
    rip_audit._audit_cue_integrity(_disc_isrc_report(prefer_sent=False), album)
    assert any(
        f.level == LEVEL_WARN and "differ from what we sent" in f.text
        for f in album.findings
    ), [f.text for f in album.findings]
