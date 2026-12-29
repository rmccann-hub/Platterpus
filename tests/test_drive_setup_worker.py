"""Tests for platterpus.workers.drive_setup_worker."""

from __future__ import annotations

from PySide6.QtWidgets import QApplication

from platterpus.adapters.rip_backend import RipBackend, RipError
from platterpus.workers.drive_setup_worker import (
    DriveSetupResult,
    DriveSetupWorker,
)


class _FakeBackend(RipBackend):
    """Implements just the calibration methods the worker calls."""

    def __init__(
        self,
        offset: int | None = 667,
        cache: bool | None = True,
        offset_exc: Exception | None = None,
        analyze_exc: Exception | None = None,
        supports_offset: bool = True,
    ) -> None:
        self._offset = offset
        self._cache = cache
        self._offset_exc = offset_exc
        self._analyze_exc = analyze_exc
        # A backend that actually returns an offset from find_offset must declare
        # it can (the worker only calls find_offset when this is True — cyanrip,
        # by contrast, can analyze the cache but not detect the offset).
        self._supports_offset = supports_offset
        self.devices: list[str] = []

    def supports_offset_detection(self) -> bool:  # type: ignore[override]
        return self._supports_offset

    # Abstract members we don't exercise here:
    def list_drives(self):  # type: ignore[override]
        return []

    def disc_info(self, drive, **_asked: object):  # type: ignore[override]
        raise NotImplementedError

    def rip(self, *a, **kw):  # type: ignore[override]
        raise NotImplementedError

    def version(self) -> str:  # type: ignore[override]
        return "fake"

    def analyze_drive(self, device: str):  # type: ignore[override]
        self.devices.append(device)
        if self._analyze_exc:
            raise self._analyze_exc
        return self._cache

    def find_offset(self, device: str) -> int:  # type: ignore[override]
        if self._offset_exc:
            raise self._offset_exc
        assert self._offset is not None
        return self._offset


def _run(worker: DriveSetupWorker) -> DriveSetupResult:
    captured: list[DriveSetupResult] = []
    worker.finished.connect(captured.append)
    worker.run()
    assert len(captured) == 1
    return captured[0]


def test_worker_reports_offset_and_cache(qapp: QApplication) -> None:
    backend = _FakeBackend(offset=667, cache=True)
    result = _run(DriveSetupWorker(backend, "/dev/sr0"))

    assert result.offset == 667
    assert result.can_defeat_cache is True
    assert result.offset_error is None
    assert result.ok is True
    assert backend.devices == ["/dev/sr0"]  # device forwarded


def test_worker_records_offset_failure_but_keeps_cache(
    qapp: QApplication,
) -> None:
    backend = _FakeBackend(cache=True, offset_exc=RipError("not in AccurateRip"))
    result = _run(DriveSetupWorker(backend, "/dev/sr0"))

    assert result.offset is None
    assert result.ok is False
    assert "AccurateRip" in (result.offset_error or "")
    assert result.can_defeat_cache is True  # analyze still succeeded


def test_worker_records_analyze_failure_but_keeps_offset(
    qapp: QApplication,
) -> None:
    # analyze fails with a RipError, offset find still succeeds — the two
    # steps are independent, so we keep the good half.
    backend = _FakeBackend(
        offset=667, analyze_exc=RipError("no disc for cache analysis")
    )
    result = _run(DriveSetupWorker(backend, "/dev/sr0"))

    assert result.offset == 667
    assert result.can_defeat_cache is None
    assert "cache" in (result.analyze_error or "")
    # `ok` now means "every step that RAN produced a value". A step that was
    # ATTEMPTED and failed is an issue worth surfacing, so this is False even
    # though the offset half worked — the dialog still shows both lines, so the
    # user sees exactly which half succeeded. (Was True when `ok` meant only
    # "got an offset"; that definition also mislabelled every successful
    # cyanrip cache-only run as "Finished with issues." — see the ok docstring.)
    assert result.ok is False


def test_worker_handles_unsupported_backend(qapp: QApplication) -> None:
    # A backend that supports neither: offset detection is off (so the finder is
    # never attempted — offset_error stays None, "not attempted"), and cache
    # analysis raises NotImplementedError (caught → analyze_error set).
    backend = _FakeBackend(supports_offset=False, analyze_exc=NotImplementedError())
    result = _run(DriveSetupWorker(backend, ""))

    assert result.offset is None
    assert result.offset_error is None  # not attempted (no finder)
    assert result.can_defeat_cache is None
    assert result.analyze_error  # cache analysis reported unsupported


def test_worker_skips_offset_when_backend_cant_detect(qapp: QApplication) -> None:
    # The cyanrip path: it can MEASURE the cache but has no offset finder. The
    # worker must record the cache verdict and NOT attempt (or fabricate) an
    # offset — offset stays None with no error (not attempted), so the dialog
    # omits the offset line and only the cache verdict shows.
    backend = _FakeBackend(supports_offset=False, cache=True)
    result = _run(DriveSetupWorker(backend, "/dev/sr0"))

    assert result.can_defeat_cache is True
    assert result.offset is None
    assert result.offset_error is None  # finder never ran
    assert backend.devices == ["/dev/sr0"]  # only analyze touched the drive


def test_cancel_sets_flag_and_calls_backend(qapp: QApplication) -> None:
    cancels: list[bool] = []
    backend = _FakeBackend()
    backend.cancel_setup = lambda: cancels.append(True)  # type: ignore[method-assign]
    worker = DriveSetupWorker(backend, "/dev/sr0")

    worker.cancel()

    assert worker._cancelled is True
    assert cancels == [True]


def test_cancel_swallows_backend_error(qapp: QApplication) -> None:
    # cancel() must never raise, even if the backend's cancel_setup() does —
    # it's called from the GUI thread while closing the dialog.
    backend = _FakeBackend()

    def boom() -> None:
        raise RuntimeError("cancel blew up")

    backend.cancel_setup = boom  # type: ignore[method-assign]
    worker = DriveSetupWorker(backend, "/dev/sr0")

    worker.cancel()  # no exception escapes

    assert worker._cancelled is True


def test_run_short_circuits_when_cancelled_before_start(
    qapp: QApplication,
) -> None:
    backend = _FakeBackend()
    worker = DriveSetupWorker(backend, "/dev/sr0")
    worker._cancelled = True

    result = _run(worker)

    # No probing happened; an empty result is emitted so the thread ends.
    assert result.offset is None
    assert backend.devices == []


def test_run_short_circuits_after_analyze_when_cancelled_mid_run(
    qapp: QApplication,
) -> None:
    # If the user cancels while the cache analysis is running, the worker must
    # NOT kick off the long offset search — it emits the partial result (cache
    # verdict kept) and ends so the QThread can be torn down.
    backend = _FakeBackend(offset=667, cache=True)
    worker = DriveSetupWorker(backend, "/dev/sr0")

    original_analyze = backend.analyze_drive

    def analyze_then_cancel(device: str):  # type: ignore[no-untyped-def]
        result = original_analyze(device)
        worker._cancelled = True  # user closed the dialog during analysis
        return result

    backend.analyze_drive = analyze_then_cancel  # type: ignore[method-assign]

    captured: list[DriveSetupResult] = []
    worker.finished.connect(captured.append)
    worker.run()

    assert len(captured) == 1
    result = captured[0]
    assert result.can_defeat_cache is True  # analyze ran before the cancel
    assert result.offset is None  # offset search was skipped
    assert result.offset_error is None  # skipped, not failed
    assert backend.devices == ["/dev/sr0"]  # only analyze touched the drive


def test_every_step_says_its_range_in_the_one_form(qapp: QApplication) -> None:
    """TASKS R263: the offset search, the declarations and the cache check each
    say how long they may take, in the one time-left form, as they start."""
    worker = DriveSetupWorker(_FakeBackend(offset=667, cache=True), "/dev/sr0")
    said: list[str] = []
    worker.status.connect(said.append)
    _run(worker)
    for words in ("Detecting read offset", "Analyzing drive cache"):
        [line] = [s for s in said if s.startswith(words)]
        assert " · About " in line and "left (finishes about " in line, line
    assert not [s for s in said if "take a minute" in s], said


# --- KDD-53 (TASKS R404): an unexpected exception still reaches the window ---


def test_an_unexpected_exception_still_finishes_in_its_own_words(
    qapp: QApplication,
) -> None:
    """Regression (the audit of 2026-12-21): `run_capture` re-raises a
    `PermissionError` on the binary, none of the steps caught it, and the slot
    ended without `finished`: the window sat on "Analyzing drive cache…" for
    good, with one log line. Now `finished` fires once, the result says what was
    raised in its own words, and the diagnostic carries its traceback.
    """
    from platterpus import diagnostics

    denied = PermissionError(13, "Permission denied", "/home/u/.local/bin/cyanrip")
    backend = _FakeBackend(cache=True, analyze_exc=denied, supports_offset=False)
    diagnostics.clear()

    result = _run(DriveSetupWorker(backend, "/dev/sr0"))

    assert result.failure is not None
    assert result.failure.startswith("PermissionError: "), result.failure
    assert "Permission denied" in result.failure, result.failure
    assert result.ok is False
    items = [
        i
        for i in diagnostics.default_log().items()
        if i.code == "internal.unexpected_exception"
    ]
    diagnostics.clear()
    assert len(items) == 1, items
    assert "drive setup stopped on /dev/sr0" in items[0].message
    assert "Traceback" in items[0].detail and "analyze_drive" in items[0].detail


def test_a_failure_keeps_the_declarations_read_before_it(qapp: QApplication) -> None:
    """What was read before the exception is not thrown away: the declarations
    reach the window, which saves them, and the failure is still said."""
    from platterpus.drive_declarations import DeclarationsReading, DriveDeclarations

    declared = DriveDeclarations(probe="cyanrip -I", c2="not_declared")

    class _Declares(_FakeBackend):
        def read_drive_declarations(self, device: str) -> DeclarationsReading:  # type: ignore[override]
            return DeclarationsReading(declared, "0012abcd-00aa00aa-aabbccdd")

    backend = _Declares(cache=True, analyze_exc=OSError(5, "Input/output error"))
    result = _run(
        DriveSetupWorker(backend, "/dev/sr0", offset=False, declarations=True)
    )

    assert result.failure is not None and "Input/output error" in result.failure
    assert result.declarations == declared
    assert result.disc_accuraterip_id == "0012abcd-00aa00aa-aabbccdd"
