# SPDX-License-Identifier: GPL-3.0-only
"""Several output formats in one rip (TASKS R216): what to make, and what became of it.

**What this is for.** Settings' *Output format* picks ONE format beside the FLAC
master. Other rippers (dBpoweramp, cyanrip's own ``-o``, Rubyripper, abcde,
Asunder) can make several at once, for example lossless ALAC for the computer
and a small Opus copy for the phone, from one read of the disc. Settings' *Also
make* tick-boxes add more formats to the same rip; this module turns that
setting into the list to make, makes each one, and checks each against the
master, exactly as the Output format's own copy is checked.

**How each is made and checked.** Every extra format goes through the one
transcode adapter (``adapters/transcode.transcode_formats``, Critical rule #4:
the FLAC is read, never written), and then through the same verifier as the
Output format (``adapters/derived_verify.verify_derived_files``): a lossless
format is decoded and compared with its master sample for sample, a lossy one
is decoded whole. One result per format, so one failing never hides another.

**When.** On the post-rip daemon thread, in the step after the Output format's
copy (``derived_extras.run_extras``), so it reads the final, tagged FLACs and
never blocks the window. Never raises.

Pure parsing (:func:`formats_to_make`) is separate from the work, so Settings,
the plan and the tests share one answer to "which formats will this rip make".
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from platterpus.adapters import derived_verify, transcode
from platterpus.derived_extras_blocks import ExtraFormatBlock

log = logging.getLogger(__name__)

#: The derived formats in the order Settings lists them and a rip makes them:
#: the Output format box's order. ``tests/test_extra_formats.py`` holds this to
#: the transcode adapter's own list, so a new format cannot be left out.
FORMAT_ORDER: Final[tuple[str, ...]] = (
    "wavpack",
    "mp3",
    "wav",
    "alac",
    "aiff",
    "opus",
    "vorbis",
    "aac",  # TASKS R318, last so the boxes already ticked keep their places
)

#: Each format's name as a person reads it (the tick-boxes, the log lines).
FORMAT_NAMES: Final[dict[str, str]] = {
    "wavpack": "WavPack",
    "mp3": "MP3",
    "wav": "WAV",
    "alac": "ALAC",
    "aiff": "AIFF",
    "opus": "Opus",
    "vorbis": "Vorbis",
    "aac": "AAC",
}

#: The separator the setting is stored with (``"opus,alac"``).
SEPARATOR: Final[str] = ","


def split_format_list(text: str) -> list[str]:
    """The names in a stored list, each trimmed, in the order written. Pure.

    ``""`` is no names. Nothing is checked here: whether each name is a format
    is the validator's question (``settings_validation``), asked at the boundary.
    """
    if not text.strip():
        return []
    return [part.strip() for part in text.split(SEPARATOR)]


def join_format_list(formats: Sequence[str]) -> str:
    """The stored form of ``formats``, in :data:`FORMAT_ORDER`. Pure."""
    chosen = set(formats)
    return SEPARATOR.join(fmt for fmt in FORMAT_ORDER if fmt in chosen)


def formats_to_make(primary: str, extras: str) -> tuple[str, ...]:
    """The extra formats one rip makes, in :data:`FORMAT_ORDER`. Pure.

    ``primary`` is the Output format, made by its own step, so it is left out
    here: one copy of a format, never two. An unknown name (only possible from
    a value the validator would refuse) is left out too, never guessed at. So
    is a format whose files would overwrite the Output format's or an earlier
    one's (ALAC and AAC share ``.m4a``, TASKS R318), with a log line: Settings
    refuses that pair, so only a hand-edited setting reaches here with one, and
    the files already made are the ones kept.
    """
    wanted = set(split_format_list(extras)) - {primary}
    chosen: list[str] = []
    for fmt in FORMAT_ORDER:
        if fmt not in wanted:
            continue
        clash = transcode.extension_clash(fmt, [primary, *chosen])
        if clash:
            log.warning(
                "Also make %s left out: its .%s files would overwrite %s's",
                fmt,
                transcode.extension_for(fmt),
                clash,
            )
            continue
        chosen.append(fmt)
    return tuple(chosen)


@dataclass(frozen=True)
class ExtraFormatResult:
    """One extra format: its copies, and the check of them against the masters."""

    fmt: str
    transcode: transcode.TranscodeResult
    #: None when no file was written, so there was nothing to check.
    verify: derived_verify.DerivedVerifyResult | None = None

    @property
    def ok(self) -> bool:
        """Every master got its copy, and every copy passed its check."""
        return self.transcode.ok and self.verify is not None and self.verify.ok

    def sentence(self) -> str:
        """The line for the rip's log view (status by symbol, never colour)."""
        name = FORMAT_NAMES.get(self.fmt, self.fmt)
        made = self.transcode.transcoded
        if self.ok and self.verify is not None:
            proof = (
                "each identical to its FLAC, sample for sample"
                if self.verify.lossless
                else "each decoded whole"
            )
            return f"✓ Also made {name}: {made} file(s), {proof}."
        if not self.transcode.ran:
            return f"⚠ Also make {name}: not made ({self.transcode.error})."
        if self.verify is None:
            return f"⚠ Also make {name}: no file was written; the FLACs are kept."
        failed = len(self.transcode.failures)
        checked = (
            f"{len(self.verify.mismatches)} differ from their FLAC"
            if self.verify.mismatches
            else f"{len(self.verify.failures)} could not be checked"
        )
        return (
            f"⚠ Also made {name}: {made} file(s), {failed} not made, {checked}; "
            "the FLACs are kept."
        )

    def to_json(self) -> ExtraFormatBlock:
        verify = self.verify
        return {
            "format": self.fmt,
            "extension": transcode.extension_for(self.fmt) or "",
            "transcoded": self.transcode.transcoded,
            "error": self.transcode.error or None,
            "failures": [d.to_json() for d in self.transcode.failure_details],
            "encoder_argv": list(self.transcode.encoder_argv),
            "lossless": self.fmt in transcode.LOSSLESS_FORMATS,
            "verify_checked": verify.checked if verify else 0,
            "verify_expected": verify.expected if verify else 0,
            "verify_failures": [str(p) for p in verify.failures] if verify else [],
            "verify_mismatches": (
                [str(p) for p in verify.mismatches] if verify else []
            ),
            "verify_error": (verify.error or None) if verify else None,
            "ok": self.ok,
            "replaygain": (
                self.transcode.replaygain.to_json()
                if self.transcode.replaygain is not None
                else None
            ),
        }


def make_extra_formats(
    formats: Sequence[str],
    masters: Sequence[Path],
    *,
    mp3_vbr_quality: int = 0,
    opus_bitrate_kbps: int = transcode.OPUS_BITRATE_KBPS_DEFAULT,
    vorbis_quality: int = transcode.VORBIS_QUALITY_DEFAULT,
    aac_bitrate_kbps: int = transcode.AAC_BITRATE_KBPS_DEFAULT,
    primary: str = "",
    runner: transcode.Runner | None = None,
    hasher: derived_verify.PcmHasher | None = None,
) -> tuple[ExtraFormatResult, ...]:
    """Make each of ``formats`` from ``masters`` and check each copy. Never raises.

    Runs on the post-rip daemon thread (never the GUI thread): each file is a
    full encode, then a full decode to check it. ``runner`` and ``hasher`` are
    injected in tests; production runs the host's ffmpeg. ``primary`` is the
    Output format, already made: a format that would overwrite its files is
    refused by the adapter, not encoded (``transcode.extension_clash``).
    """
    results: list[ExtraFormatResult] = []
    for fmt, made in transcode.transcode_formats(
        masters,
        fmts=formats,
        mp3_vbr_quality=mp3_vbr_quality,
        opus_bitrate_kbps=opus_bitrate_kbps,
        vorbis_quality=vorbis_quality,
        aac_bitrate_kbps=aac_bitrate_kbps,
        already_made=(primary,) if primary else (),
        runner=runner,
    ):
        # Only the copies THIS pass wrote: a file left by an earlier rip beside a
        # master whose encode failed now must not be checked as if it were new.
        # A pass that could not run at all (no ffmpeg) wrote nothing to check.
        ext = transcode.extension_for(fmt)
        failed = set(made.failures)
        pairs = [
            (master.with_suffix(f".{ext}"), master)
            for master in masters
            if made.ran
            and ext
            and master not in failed
            and master.with_suffix(f".{ext}").is_file()
        ]
        verify = (
            derived_verify.verify_derived_files(
                pairs, fmt=fmt, expected=len(masters), hasher=hasher
            )
            if pairs
            else None
        )
        result = ExtraFormatResult(fmt, made, verify)
        log.info("extra format %s: %s", fmt, result.sentence())
        results.append(result)
    return tuple(results)
