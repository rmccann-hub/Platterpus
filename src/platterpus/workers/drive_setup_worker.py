"""DriveSetupWorker — runs drive calibration off the GUI thread.

Offset detection (cyanrip's `offset find`) spins the disc and can take a
minute or more, so it must not run on the GUI thread. This worker drives the
backend's calibration commands and reports a single result object; the GUI
then persists the detected offset as Platterpus's `--offset` override (the
backend does not write any config file itself).

Signals:
  status(str)        — human-readable phase ("Analyzing drive cache…")
  finished(object)   — a DriveSetupResult (always emitted, even on partial
                       failure, so the dialog can show what worked, and even when
                       a step raised something unexpected: ``failure`` says what)

Usage mirrors RipWorker: construct on the GUI thread, move to a QThread,
connect QThread.started → run.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Final

from PySide6.QtCore import QObject, Signal, Slot

from platterpus import diagnostics
from platterpus.adapters.rip_backend import ProbeCancelled, RipBackend, RipError
from platterpus.drive_declarations import DriveDeclarations
from platterpus.time_left import TimeLeft, line_now
from platterpus.workers.speed_check_step import SpeedStep, run_speed_step

log = logging.getLogger(__name__)

#: Each drive-setup step's honest range, said before it starts (TASKS R263):
#: ``(what it usually takes, the most it may take)``, in seconds. The low end
#: is what the rig measured; the high end is the step's own time limit, past
#: which it is stopped. Held to those limits by `tests/test_time_left_at_the_bars.py`.
STEP_RANGES_S: Final[dict[str, tuple[float, float]]] = {
    # `cyanrip -f`: 32 s on the reference drive (the owner's Full acceptance run
    # of 2026-11-25), 34 s on 2026-10-13; `cyanrip_backend._OFFSET_SEARCH_TIMEOUT_S`.
    "offset": (30.0, 600.0),
    # `cyanrip -I` with the vendor settings: 4 to 9 s on the filed runs;
    # `cyanrip_backend._INFO_TIMEOUT_S`.
    "declarations": (5.0, 300.0),
    # The cache probe: 71.5 s on 2026-10-13; `cache_probe._PROBE_TIMEOUT_S`.
    "cache": (60.0, 600.0),
    # The speed check (R457): two reads of 20 s with the drive's start before each, up
    # to four where the drive slows; `speed_check_probe.CHECK_TIMEOUT_S`.
    "speed": (60.0, 600.0),
}


def step_status(words: str, step: str, gone_s: float = 0.0) -> str:
    """A setup step's status with its range in the one form: "… · About 30 s–10 min left (…)".

    ``gone_s``: how long the step has run, for one that says its parts as it goes.
    """
    low, high = STEP_RANGES_S[step]
    return f"{words} · {line_now(TimeLeft.between(low, high).rebased(gone_s))}"


@dataclass(frozen=True)
class DriveSetupResult:
    """Outcome of a drive-calibration run.

    Each step is independent: a failed `offset find` (e.g. the disc isn't
    in AccurateRip) still leaves the cache verdict intact, so we report
    both halves rather than aborting on the first error. `offset` /
    `can_defeat_cache` are None when their step didn't yield a value;
    the matching `*_error` carries a user-facing reason instead.
    """

    offset: int | None = None
    can_defeat_cache: bool | None = None
    offset_error: str | None = None
    analyze_error: str | None = None
    #: False when this run did not measure the cache (an offset-only run, TASKS
    #: R150), so the window says nothing about it rather than "not determined".
    cache_attempted: bool = True
    #: How the found offset was agreed, e.g. "14 of this disc's tracks agreed".
    offset_detail: str = ""
    #: What the drive declared (TASKS R152), read by ``cyanrip -I`` at the start
    #: of the run; None when not asked for or not read, ``declarations_error``
    #: then saying why when it was asked for.
    declarations: DriveDeclarations | None = None
    declarations_error: str | None = None
    #: The inserted disc's AccurateRip ID, from the same probe: the offset record
    #: keeps it, so a second disc that agrees can confirm the offset (R250).
    disc_accuraterip_id: str = ""
    #: The probe that measured the cache verdict, e.g. "cd-paranoia -A" (R151).
    cache_probe: str = ""
    #: Set when a step raised something none of the handlers expected (a
    #: ``PermissionError`` on the binary): the run stopped there, and this is the
    #: exception's own sentence for the window to show (KDD-53, TASKS R404).
    failure: str | None = None
    #: The reading-speed check (R457); empty when this run did not make it.
    speed: SpeedStep = SpeedStep()

    @property
    def ok(self) -> bool:
        """True when every step that actually RAN produced a value (and one did).

        A step the run did not attempt is not a failure: a cache-only run (Analyze
        cache, and every cyanrip run before R150) leaves ``offset`` and ``offset_error``
        None ("not attempted") and should succeed on the cache verdict alone.

        REGRESSION (real hardware, 2026-07-26): this was ``offset is not None``,
        so **every** cyanrip run reported "Finished with issues." — including a
        perfect cache measurement — because a cyanrip offset is always None. The
        dialog (and the screen-reader announcement) called a success a failure.
        """
        offset_failed = self.offset is None and self.offset_error is not None
        cache_failed = (
            self.cache_attempted
            and self.can_defeat_cache is None
            and self.analyze_error is not None
        )
        declarations_failed = (
            self.declarations is None and self.declarations_error is not None
        )
        got_something = (
            self.offset is not None
            or self.can_defeat_cache is not None
            or self.declarations is not None
            or self.speed.reading is not None
        )
        return (
            got_something
            and self.failure is None
            and not offset_failed
            and not cache_failed
            and not declarations_failed
            and self.speed.error is None
        )


@dataclass(frozen=True)
class Declared:
    """The declarations step's part of a result (all empty when it did not run).

    ``error`` is set only when nothing was read, so a result never carries both
    a reading and a failure for the same step.
    """

    declarations: DriveDeclarations | None = None
    disc_accuraterip_id: str = ""
    error: str | None = None


class DriveSetupWorker(QObject):
    """QObject worker that calibrates one drive via the backend's commands."""

    status = Signal(str)
    finished = Signal(object)  # DriveSetupResult

    def __init__(
        self,
        backend: RipBackend,
        device: str,
        parent: QObject | None = None,
        *,
        cache: bool = True,
        offset: bool | None = None,
        declarations: bool = False,
        speed: bool = False,
    ) -> None:
        """``cache`` and ``offset`` say which measurements this run makes (TASKS
        R150): the window asks for the cache check, the offset search, or both.
        ``offset=None`` keeps the old rule, the search whenever the backend has
        one. ``declarations`` asks for the drive's declarations (R152); they are
        also read before every offset search, whose record needs the disc's
        AccurateRip ID from the same probe (R250). ``speed`` asks for the
        reading-speed check (R457), made last."""
        super().__init__(parent)
        self._backend: RipBackend = backend
        self._device: str = device
        self._want_cache: bool = cache
        self._want_offset: bool | None = offset
        self._want_declarations: bool = declarations
        self._want_speed: bool = speed
        # Set from the GUI thread when the user closes the dialog. Plain
        # bool assignment is atomic under the GIL.
        self._cancelled: bool = False
        # What the run has read so far, so a step that raises does not lose the
        # declarations read before it; and whether `finished` has gone out.
        self._read_so_far: Declared = Declared()
        self._finished_sent: bool = False

    @Slot()
    def cancel(self) -> None:
        """Request cancellation and kill the running detection subprocess.

        Thread-safe and non-blocking: called from the GUI thread. Killing the
        subprocess unblocks `run()` (which is waiting on it) so the QThread can
        finish and be torn down cleanly — without this the dialog's QThread is
        destroyed mid-run and Qt aborts the whole app, and the orphaned reader keeps
        the optical drive spinning.

        The flag alone is **not** cancellation: `run()` only reads it *between* its
        two steps, and a step is a `cd-paranoia -A` that can run for ten minutes. So
        the kill is the part that matters, and for a long time it did not happen —
        `RipBackend.cancel_setup` is a concrete no-op on the ABC and no backend
        overrode it, making this method a flag-setter wearing a killer's docstring
        (audit, 2026-07-29). `CyanripBackend.cancel_setup` now implements it.
        """
        self._cancelled = True
        try:
            self._backend.cancel_setup()
        except Exception:  # noqa: BLE001 — cancel must never raise
            log.exception("cancel_setup() raised; ignored")

    @Slot()
    def run(self) -> None:
        """Run the steps, and emit ``finished`` exactly once, whatever they raise.

        **Why the catch-all (KDD-53, the audit of 2026-12-21).** The steps catch
        what they expect: ``RipError``, ``NotImplementedError``, our own cancel.
        ``run_capture`` re-raises others, a ``PermissionError`` on the binary
        among them, and one of those used to escape this slot: ``finished``
        never fired, the window sat on "Analyzing drive cache…" for good, and
        the only trace was a log line. Now it is recorded as a diagnostic (Copy
        diagnostics carries it, with its traceback) and the window is told, in
        the exception's own words, with what was read before it.
        """
        try:
            self._run_steps()
        except Exception as exc:  # noqa: BLE001 — the window must always hear back
            diagnostics.exception(
                "internal.unexpected_exception",
                f"drive setup stopped on {self._device or 'the default drive'}: "
                f"a step raised {type(exc).__name__}",
                exc,
                where="workers.drive_setup_worker.DriveSetupWorker.run",
            )
            if self._finished_sent:
                return  # the window already has its one result
            read = self._read_so_far
            self._emit_finished(
                DriveSetupResult(
                    failure=_exception_sentence(exc),
                    cache_attempted=False,
                    declarations=read.declarations,
                    declarations_error=read.error,
                    disc_accuraterip_id=read.disc_accuraterip_id,
                )
            )

    def _emit_finished(self, result: DriveSetupResult) -> None:
        """Emit ``finished`` and remember it went, so it goes once."""
        self._finished_sent = True
        self.finished.emit(result)

    def _run_steps(self) -> None:
        """Run cache analysis + offset find in turn, then report the result."""
        if self._cancelled:
            self._emit_finished(DriveSetupResult())
            return

        # Only run the offset finder when the window asked for it and the backend
        # has one (cyanrip's `-f` from 2026-11-25, TASKS R150). When it does not
        # run we leave offset/offset_error both None
        # ("not attempted"), and the dialog omits the offset line entirely.
        want_offset = (
            self._backend.supports_offset_detection()
            if self._want_offset is None
            else self._want_offset and self._backend.supports_offset_detection()
        )
        # The declarations first (seconds, and they confirm a disc is in): asked
        # for, or needed for the offset search's disc ID (R152, R250).
        read = Declared()
        if self._want_declarations or want_offset:
            read = self._read_declarations()
            self._read_so_far = read
            if self._cancelled:
                self._emit_finished(DriveSetupResult())
                return

        # Cache analysis next — it confirms a disc is actually present before
        # the offset search. Skipped when the window asked for the search alone.
        can_defeat: bool | None = None
        analyze_error: str | None = None
        cache_probe = ""
        if self._want_cache:
            can_defeat, analyze_error = self._analyze_cache()
            cache_probe = self._backend.cache_analysis_probe()

        offset: int | None = None
        offset_error: str | None = None
        offset_detail = ""
        if want_offset:
            self.status.emit(
                step_status(
                    "Detecting read offset (needs a CD that's in the AccurateRip "
                    "database)",
                    "offset",
                )
            )
            if self._cancelled:
                # Don't kick off the long offset search if we're already closing.
                self._emit_finished(
                    DriveSetupResult(
                        can_defeat_cache=can_defeat,
                        analyze_error=analyze_error,
                        cache_attempted=self._want_cache,
                        cache_probe=cache_probe,
                        declarations=read.declarations,
                        declarations_error=read.error,
                        disc_accuraterip_id=read.disc_accuraterip_id,
                    )
                )
                return
            try:
                offset = self._backend.find_offset(self._device)
                offset_detail = self._backend.offset_search_detail()
            except RipError as exc:
                log.warning("offset find failed: %s", exc)
                offset_error = str(exc)
            except NotImplementedError:
                offset_error = "This backend can't auto-detect the read offset."

        speed = SpeedStep()
        if self._want_speed:
            speed = run_speed_step(
                self._backend,
                self._device,
                say=lambda words, gone: self.status.emit(
                    step_status(words, "speed", gone)
                ),
                cancelled=lambda: self._cancelled,
            )

        self._emit_finished(
            DriveSetupResult(
                offset=offset,
                can_defeat_cache=can_defeat,
                offset_error=offset_error,
                analyze_error=analyze_error,
                cache_attempted=self._want_cache,
                offset_detail=offset_detail,
                cache_probe=cache_probe,
                declarations=read.declarations,
                declarations_error=read.error,
                disc_accuraterip_id=read.disc_accuraterip_id,
                speed=speed,
            )
        )

    def _read_declarations(self) -> Declared:
        """Read the drive's declarations; what came back, or why nothing did."""
        self.status.emit(
            step_status("Reading what the drive declares about itself", "declarations")
        )
        try:
            got = self._backend.read_drive_declarations(self._device)
        except NotImplementedError:
            return Declared()  # this backend has no such probe: not attempted
        except ProbeCancelled:
            return Declared()  # our own cancel: the run is ending
        except RipError as exc:
            log.warning("drive declarations probe failed: %s", exc)
            return Declared(error=str(exc))
        error = None if got.declarations is not None else (got.error or None)
        return Declared(got.declarations, got.disc_accuraterip_id, error)

    def _analyze_cache(self) -> tuple[bool | None, str | None]:
        """The cache check: its verdict, and why there is none when there is not."""
        self.status.emit(step_status("Analyzing drive cache", "cache"))
        try:
            can_defeat = self._backend.analyze_drive(self._device)
        except RipError as exc:
            log.warning("drive analyze failed: %s", exc)
            return None, str(exc)
        except NotImplementedError:
            return None, "This backend can't analyze the drive cache."
        if can_defeat is not None:
            return can_defeat, None
        # It ran but couldn't decide. Ask the backend WHY, so the dialog can name
        # the actual problem (tool missing / timed out / unrecognised report)
        # rather than one blank "could not be determined" the user can't act on.
        why = self._backend.cache_analysis_detail() or None
        if why:
            log.info("cache analysis inconclusive: %s", why)
        return None, why


def _exception_sentence(exc: BaseException) -> str:
    """``PermissionError: [Errno 13] Permission denied: '…/cyanrip'``, bounded.

    The exception's own words, as the user sees them; never raises, since a
    broken ``__str__`` must not turn a reported failure into a second one.
    """
    try:
        words = f"{type(exc).__name__}: {exc}"
    except Exception:  # noqa: BLE001 — str() of a broken exception
        words = type(exc).__name__
    return diagnostics.bounded_chars(words, head=300, tail=200)
