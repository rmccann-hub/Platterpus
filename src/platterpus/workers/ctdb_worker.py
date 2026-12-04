# SPDX-License-Identifier: GPL-3.0-only
"""Off-thread CTDB verify for a finished rip (KDD-14 Phase 1).

A CTDB verify does two slow things that must never run on the Qt GUI thread:
an HTTP lookup against ``db.cuetools.net`` and a decode of every ripped FLAC to
PCM (a ``flac`` subprocess per file). MainWindow runs ``verify_rip_dir`` on a
**daemon thread** and reports the verdict back via a queued signal — the same
pattern as the post-rip tagging / cover-art work, and deliberately NOT a joined
``QThread``: the decode can take far longer than any sane ``closeEvent`` wait,
and destroying a still-running ``QThread`` aborts the whole app
(``docs/architecture.md`` §3.2). A daemon thread dies with the process and
guards its own emit, so closing the window mid-verify is always safe.

The verdict is always trustworthy-by-construction-or-labelled: the audio CRC is
now hardware-validated (``ctdb.crc.CRC_VALIDATED`` is True, KDD-16), so a
``MATCH`` reads as "verified"; were the gate ever re-opened, a ``MATCH`` is
flagged experimental inside the result instead. This never *fabricates* a
verdict — every failure mode is already a verdict from ``verify_rip``.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from pathlib import Path

from platterpus import rip_files
from platterpus.adapters.ctdb_client import CTDBClient
from platterpus.ctdb.coverage import disc_track_count
from platterpus.ctdb.toc import SamplesProbe
from platterpus.ctdb.verify import (
    CtdbVerifyResult,
    PcmDecoder,
    Verdict,
    verify_rip,
)
from platterpus.data_tracks import data_track_numbers

log = logging.getLogger(__name__)

# How long to let any in-flight post-rip work (metaflac tagging / cover-art
# embed, on a separate daemon thread) finish before we start decoding. Those
# steps rewrite the SAME FLAC files; decoding one mid-rewrite would read a torn
# file and report a spurious decode error. Bounded so a wedged post-rip thread
# can't hang the verify forever.
_SETTLE_TIMEOUT_S: float = 60.0


def verify_rip_dir(
    client: CTDBClient,
    rip_dir: Path,
    *,
    rip_log: object | None = None,
    disc_tracks_hint: int | None = None,
    decoder: PcmDecoder | None = None,
    samples_probe: SamplesProbe | None = None,
    wait_for: threading.Thread | None = None,
    still_current: Callable[[], bool] | None = None,
) -> CtdbVerifyResult | None:
    """Verify the FLACs in ``rip_dir`` against CTDB. Never raises.

    Intended to run OFF the GUI thread (MainWindow calls it on a daemon
    thread). ``decoder``/``samples_probe`` are injected in tests; production
    defaults shell out to host ``flac``/``metaflac`` via ``ctdb.verify``.
    ``wait_for`` is the post-rip metaflac thread, if running — joined first so
    we never decode a FLAC mid-rewrite.

    ``rip_log`` is the rip's already-parsed log when the caller holds one (the
    finish handler does); otherwise it is read back out of ``rip_dir``.
    ``disc_tracks_hint`` is the caller's own count of the disc's tracks, used
    only when the log's footer states none (see :mod:`platterpus.ctdb.coverage`).
    Together they decide whether the files are the whole disc — a partial rip is
    answered :attr:`Verdict.NOT_WHOLE_DISC` without any lookup.
    """
    # Let post-rip tagging / cover-art embedding settle first (see above).
    if wait_for is not None and wait_for.is_alive():
        wait_for.join(_SETTLE_TIMEOUT_S)

    # ABANDON rather than measure a folder that is no longer ours. See the
    # `still_current` note in the docstring: the launcher discards a stale
    # result, but the reading is what produced a false ERROR in the user's own
    # diagnostics. `None` means 'no verdict', which is the truth here.
    if still_current is not None and not still_current():
        log.info("CTDB verify of %s abandoned: a newer rip started", rip_dir)
        return None

    # The TOC must be exactly THIS disc's tracks, so the file list comes from the
    # rip's own record (its `.log`), not from whatever the folder holds — see
    # `platterpus.rip_files`. A re-rip after a cancel leaves the earlier attempt's
    # files beside the new ones, and a TOC built from both can never match the
    # disc: CTDB then reports "not in database" for a flawless rip. rip_files
    # falls back to the old non-recursive glob (and says so in the log) when no
    # log names the files, which also keeps the nested-folder exclusion (#40).
    file_set = rip_files.rip_master_files(rip_dir, rip_log=rip_log)
    flac_paths = list(file_set.files)
    if not flac_paths:
        return CtdbVerifyResult(
            Verdict.LOOKUP_ERROR, message="no FLAC files found to verify"
        )
    # How many tracks the DISC has, from the same record that named the files
    # (`file_set.rip_log`), so the count and the list cannot come from two logs.
    # A 2-of-14 rip then stops here instead of asking CTDB about a two-track disc
    # that does not exist (the 2026-09-28 Full acceptance run: five "not in CTDB" reports).
    disc_tracks = disc_track_count(file_set.rip_log, fallback=disc_tracks_hint)
    # The disc's data tracks, read off the same log, so the refusal below can say
    # the TOC cannot hold them rather than call an Enhanced CD a partial rip.
    data_tracks = data_track_numbers(file_set.rip_log)
    if disc_tracks is not None and len(flac_paths) < disc_tracks:
        log.info(
            "CTDB verify of %s not run: the rip has audio files for %d of the "
            "disc's %d tracks (data tracks in its log: %s), and CTDB verifies "
            "whole discs",
            rip_dir,
            len(flac_paths),
            disc_tracks,
            ", ".join(str(n) for n in data_tracks) or "none",
        )
    try:
        return verify_rip(
            flac_paths,
            client,
            disc_tracks=disc_tracks,
            data_tracks=data_tracks,
            decoder=decoder,
            samples_probe=samples_probe,
        )
    except Exception as exc:  # noqa: BLE001 — verify must always return a verdict
        # verify_rip is built to never raise for expected failures; this
        # belt-and-braces guard keeps the "always a verdict" contract.
        log.exception("CTDB verify crashed")
        return CtdbVerifyResult(
            Verdict.LOOKUP_ERROR, message=f"unexpected error: {exc}"
        )
