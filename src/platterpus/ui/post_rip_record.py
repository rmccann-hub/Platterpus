"""One finished album's post-rip phase, as an object that owns it.

**Why this module exists, in one sentence:** every per-album fact the rip report
needs used to live on the *window* as a `_last_*` attribute, and the window's
lifetime is "the current rip" — so each of those facts moved under its readers
the moment the next rip started.

That is not a theory. It is three measured defects in two days, all the same
shape and all found on hardware:

* **2026-09-14** — the report's ``settings`` block was rebuilt from the live
  config on every write, so the one rip whose post-rip chain finished got its
  settings read six seconds late and its report described a configuration that
  rip never ran under: ``output_format: "flac"`` for a WAV rip, with its own
  ``verification.derived`` saying ``wav`` two lines below.
* **2026-09-15 (morning)** — the post-rip chain's steps each returned out of the
  daemon when a newer rip started, so both derived-format transcodes were
  dropped and **no `.mp3` or `.wv` file was written at all**, under a report
  that said ``✓ Bit-perfect``.
* **2026-09-15 (afternoon)** — the MP3 rip's whole chain *succeeded*, and every
  result was discarded: they landed **655 ms** before the next Start, against a
  750 ms debounce on the report write, and the Start path cleared the very
  fields the pending write would have read.

Each was fixed where it was found. The shape underneath all three is the same
and was never fixed: **an album's facts were stored on an object that is about
to describe a different album.** `main_window_rip.py`'s own comments describe it
without naming it — *"a `_last_*` snapshot, like every other fact the report
needs after the worker is gone"* — snapshotting a disappearing owner's facts onto
an owner that is itself about to move.

So: the album owns its facts. A :class:`PostRipRecord` is opened when a rip
*starts*, filled in when it finishes, holds everything that rip's report is built
from, and stays addressable after the next rip begins — which is what lets a late result be
recorded against the album it actually belongs to instead of being dropped for
fear of contaminating the next one.

**What this module deliberately does NOT own.** Session-level facts —
``environment``, the dependency report, the log buffer — are not per-album and
stay on the window. Copying them here would be the same mistake mirrored: a
value duplicated into a shorter-lived container goes stale the other way.

No Qt imports. This is a plain data object so it can be built, inspected and
asserted against without a window, which is also why its rules are testable.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:  # pragma: no cover — annotations only
    from platterpus.adapters.rip_backend import RipMetadata
    from platterpus.parsers.rip_log import RipLog
    from platterpus.read_speed_ladder import SpeedAttempt
    from platterpus.record_embed import EmbeddedRecord
    from platterpus.replaced_read_errors import ErrorsInReplacedReads
    from platterpus.report_types import (
        EtaSampleBlock,
        RetriedTrackBlock,
        SecureReripBlock,
        TimingBlock,
    )
    from platterpus.submit_url_toc import DiscToc

#: Which ``verification.gates`` key each post-rip result feeds, and the record
#: attribute holding that result.
#:
#: **One table, because the two halves of the question — "was this check meant to
#: produce something?" and "did it?" — were previously answered in different
#: modules by different keys**, which is how a gate and its own result came to
#: disagree inside one document. A reader that wants either answer comes here.
GATE_RESULTS: Final[dict[str, str]] = {
    "ctdb": "ctdb",
    "flac_integrity": "flac_verify",
    "derived": "derived_verify",
}


@dataclass(frozen=True)
class EacLogRender:
    """What the EAC-layout log was rendered from, to render it when CTDB answers.

    TASKS R51: the log is written before CTDB answers, so its ``Proof:`` rows
    never named CTDB. Kept per album, so a late answer renders its own album.
    """

    rip_log: RipLog
    platterpus_version: str
    build_fingerprint: str
    encoder_versions: dict[str, str]
    outcome_status: str
    disc_track_total: int | None
    secure_rerip: SecureReripBlock | None
    replaced_reads: ErrorsInReplacedReads | None
    #: Who cancelled a cancelled rip, worded (TASKS R62); "" otherwise. Kept so a
    #: render when CTDB answers says it as the first write did.
    cancelled_by: str = ""
    #: The worker's ``retried_tracks`` at finish, for which chase attempt each
    #: verified-read chase kept, in the ``Record:`` rows (G3, 2026-11-11).
    retried_tracks: list[RetriedTrackBlock] | None = None
    #: The report's ``disc.error_positions`` block at finish, for each track's
    #: ``Suspicious position`` lines (TASKS R44).
    error_positions: object | None = None
    #: The disc's own TOC from the scan, so a partial rip's *TOC of the
    #: extracted CD* lists the whole disc (TASKS R369); ``None`` without one.
    disc_toc: DiscToc | None = None

    def render(
        self, ctdb_result: object | None = None, kernel_link: object | None = None
    ) -> tuple[str, list[str]]:
        """The log text and its defused lines, naming CTDB per track if it answered.

        ``ctdb_result`` carries the CTDB repair once it has landed, so a render
        after the repair names it in each repaired track's ``Record:`` row (G3).
        ``kernel_link`` is the SATA link check once it has landed (TASKS R254).
        """
        from platterpus.eac_log_export import render_eac_style_log_and_defused

        return render_eac_style_log_and_defused(
            self.rip_log,
            platterpus_version=self.platterpus_version,
            build_fingerprint=self.build_fingerprint,
            encoder_versions=self.encoder_versions,
            outcome_status=self.outcome_status,
            disc_track_total=self.disc_track_total,
            secure_rerip=self.secure_rerip,
            replaced_reads=self.replaced_reads,
            cancelled_by=self.cancelled_by,
            ctdb_result=ctdb_result,
            retried_tracks=self.retried_tracks,
            error_positions=self.error_positions,
            kernel_link=kernel_link,
            disc_toc=self.disc_toc,
        )


@dataclass
class PostRipRecord:
    """Everything one finished album's report is built from.

    Created at rip finish, mutated as post-rip checks land, and kept addressable
    after the next rip starts so a late result can still be written into the
    album it describes.

    ``generation`` is the rip-generation counter the album was ripped under. It
    is the record's identity: a result carries the generation it was launched
    with, so it can always find its own record even once the window has moved on.
    """

    # --- identity: what album is this, and which rip produced it ------------
    generation: int
    #: ``None`` until the rip finishes and its log is parsed. A record exists from
    #: the moment a rip starts — that is when its settings are frozen — so there is
    #: never a window in which a post-rip result has no record to land on, and
    #: "which album is this?" has one answer rather than a guard at each caller.
    #: Nothing is written to disk while this is ``None``.
    log_file: Path | None = None
    rip_log: object = None

    # --- frozen at Start: what the rip was ASKED to do ----------------------
    #
    # Frozen rather than read back, because reading them later is defect #1
    # above. `settings` already has the effective read offset folded in — that
    # is a fact about this rip rather than a setting that can drift.
    settings: dict[str, object] = field(default_factory=dict)
    gate_inputs: dict[str, bool] = field(default_factory=dict)
    #: The tags this rip was handed (the track table as typed, and the release's
    #: passthroughs), set when its worker starts. The acceptance graders compare
    #: the files with THIS, not with the window: run A on 0.7.112 cleared the
    #: table 41 s after its rip and graded correct files as wrong.
    metadata: RipMetadata | None = None
    #: The naming pattern this rip was started with, and the one Settings had for its
    #: disc then: one for a listed disc, one for a disc nobody has listed (R524).
    track_template: str = ""
    chosen_template: str = ""
    #: Whether this unknown rip's track list was filled from the disc's CD-TEXT
    #: at the user's choice (R206), read at Start; None when never set.
    tags_from_cd_text: bool | None = None
    #: How the release this rip is tagged from was found (R207), read at Start:
    #: `text_search`, `pasted_link`, `barcode`, `disc_id_lookup` or `no_release`.
    release_found_by: str | None = None

    # --- captured at finish: what the rip DID -------------------------------
    outcome: dict[str, object] | None = None
    disc: dict[str, object] | None = None
    timing: TimingBlock | None = None
    secure_rerip: SecureReripBlock | None = None
    eta_trace: list[EtaSampleBlock] | None = None
    ripper_stdout: str = ""
    ripper_log_verification: object | None = None
    #: cyanrip's own records of the rip, read whole by the worker (TASKS R160).
    ripper_diagnostics: tuple[EmbeddedRecord, ...] | None = None
    disc_track_total: int | None = None
    speed_attempts: list[SpeedAttempt] = field(default_factory=list)
    unstable_tracks: list[int] = field(default_factory=list)
    retried_tracks: list[RetriedTrackBlock] = field(default_factory=list)
    #: The person was told that a repair this rip counted on will not be made.
    repair_given_up: bool = False
    #: This rip's slice of the session log, as an ``(epoch_start, epoch_end)``
    #: pair. Held here because a later album's finish replaces the window's copy,
    #: and a rewrite of *this* report must still exclude other albums' lines and
    #: keep its own.
    rip_window: tuple[float, float] | None = None

    # --- accumulated as post-rip checks land --------------------------------
    ctdb: object | None = None
    flac_verify: object | None = None
    transcode: object | None = None
    #: HDCD, the de-emphasised copy and the disc image (``derived_extras``).
    derived_extras: object | None = None
    derived_verify: object | None = None
    cover_art: object | None = None
    tagging: object | None = None
    checksums: dict[str, str] | None = None
    audio_md5: dict[str, str] | None = None
    eac_log: EacLogRender | None = None  # set by the log's first write (R51)
    #: The kernel's SATA link errors during this rip (TASKS R254), a
    #: ``kernel_link.LinkCheck`` once its post-rip check lands; feeds no gate.
    kernel_link: object | None = None

    # --- the post-rip ledger ------------------------------------------------
    #: Checks launched for this album and not yet back, by gate key. Registered
    #: at the single launcher chokepoint so the ledger cannot drift from what
    #: actually ran.
    pending: set[str] = field(default_factory=set)
    #: Every check ever launched for this album, by gate key; unlike ``pending``,
    #: never emptied. It is what says the post-rip chain began, which a rip's
    #: outcome cannot: a cancel during the securing pass leaves the album pass
    #: finished, so the chain starts on a rip whose status is "cancelled"
    #: (2026-10-04, 19:07:11).
    launched: set[str] = field(default_factory=set)
    #: Checks a newer rip cut short. A gate is only moved here when the check was
    #: genuinely launched AND produced no result — both halves matter, in both
    #: directions (see :meth:`seal_superseded`).
    superseded: set[str] = field(default_factory=set)
    #: Checks still running when the unattended quit gave up waiting and ended
    #: the process, by gate key. Same both-halves rule as ``superseded`` (see
    #: :meth:`seal_cut_short`).
    cut_short: set[str] = field(default_factory=set)
    #: Every post-rip STEP still running at that moment, as the report names it —
    #: including the steps with no gate (tagging and cover art, the checksums).
    #: Empty on every rip the process waited for.
    cut_short_steps: tuple[str, ...] = ()

    def _launched_without_result(self) -> set[str]:
        """Gate keys launched for this album whose result never arrived.

        One rule for both ways a check can be dropped (a newer rip, or the app
        quitting), so the two cannot disagree about what "dropped" means.
        """
        return {
            gate
            for gate, attr in GATE_RESULTS.items()
            if gate in self.pending and getattr(self, attr, None) is None
        }

    def seal_superseded(self) -> set[str]:
        """Mark the checks that were begun for this album and never came back.

        Returns the newly-sealed gate keys, so the caller can log them.

        A check counts as superseded only when it was actually launched *and* no
        result arrived. Requiring both matters in each direction: the first stops
        a rip that never reached its post-rip phase from reporting checks as
        "interrupted", and the second stops a check that landed microseconds
        before the next Start from being labelled dropped when its result is
        sitting right here.
        """
        dropped = self._launched_without_result()
        self.superseded |= dropped
        return dropped

    def seal_cut_short(self, steps: tuple[str, ...]) -> set[str]:
        """Record that the app is quitting with ``steps`` still running.

        ``steps`` are the window's post-rip thread names (``"ctdb"``,
        ``"post_rip"``…). They are kept as the report's readable labels
        (:data:`STEP_LABELS`), and the gate keys are sealed by the rule
        :meth:`seal_superseded` uses — launched and no result — so a check that
        landed just before the give-up is not called cut short. Returns the
        newly-sealed gate keys.

        Only sets fields. The report write that carries them is the caller's.
        """
        self.cut_short_steps = tuple(
            STEP_LABELS[step] for step in steps if step in STEP_LABELS
        )
        dropped = self._launched_without_result()
        self.cut_short |= dropped
        return dropped

    def cut_short_without_result(self) -> set[str]:
        """The cut-short gate keys whose result has still not arrived.

        A check can land during the exit flush, after it was sealed. Its result
        is then in the record, and calling it cut short beside that result would
        be the gate and its block disagreeing again.
        """
        return {
            gate
            for gate in self.cut_short
            if getattr(self, GATE_RESULTS.get(gate, ""), None) is None
        }

    def missing_results(self) -> set[str]:
        """Gate keys whose check was meant to run and holds no result.

        The record's own answer to the question the report's backstop asks. Kept
        here so *"did this album get the checks it was promised?"* has one
        implementation rather than one per reader.
        """
        return {
            gate
            for gate, attr in GATE_RESULTS.items()
            if self.gate_inputs.get(_GATE_INPUT_FOR[gate], False)
            and getattr(self, attr, None) is None
        }


#: The window's post-rip thread names (``MainWindow._post_rip_steps_running``),
#: as the report names them. Only steps that VERIFY or complete the record are
#: here. The library move is left out: it moves finished files and checks
#: nothing, so a record called unverified because a move was pending would be
#: false.
STEP_LABELS: Final[dict[str, str]] = {
    "post_rip": "tagging, cover art and format conversion",
    "ctdb": "CTDB verify",
    # Its own label (TASKS R133): the repair holds the CTDB gate pending, so a
    # quit mid-repair cuts that gate short, and the step says why.
    "ctdb_repair": "CTDB repair",
    "flac_verify": "FLAC integrity",
    "derived_verify": "derived-format verification",
    "checksums": "SHA-256 checksums",
    "comparison": "re-rip comparison",
}


#: Which ``gate_inputs`` flag decides whether each gate's check was requested.
#: Separate from :data:`GATE_RESULTS` because the *request* and the *result* are
#: different facts — conflating them is the defect `verification.gates` exists to
#: prevent, and the one it re-created by deriving every state from config alone.
_GATE_INPUT_FOR: Final[dict[str, str]] = {
    "ctdb": "ctdb_enabled",
    "flac_integrity": "flac_verify_enabled",
    "derived": "transcode_requested",
}
