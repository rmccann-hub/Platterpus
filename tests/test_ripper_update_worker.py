"""The ripper update check off the GUI thread, and the window methods around it.

`test_ripper_manifest.py` covers the parsing and the decision. This covers the
parts that touch Qt: the worker, its cancel, and the four window methods that
read the setting, read the installed build, and render the verdict.

Those were the untested half, and the worker in particular is where "cancel is a
real interrupt" has to hold — a flag the blocked read never checks is a false
promise (`CLAUDE.md` rule 9), and the no-cancel ratchet in
`tests/test_qthread_ownership.py` only shrinks.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from platterpus.deps import fork_source
from platterpus.deps.ripper_manifest import CancellableFetcher
from platterpus.deps.ripper_offer import (
    OFFER_AVAILABLE,
    OFFER_NOT_DETERMINED,
    OFFER_UP_TO_DATE,
)

pytest.importorskip("PySide6.QtWidgets")

MANIFEST: dict[str, Any] = {
    "schema": 1,
    "project": "cyanrip-fork",
    "default_channel": "stable",
    "channels": {
        "stable": {
            "version": "0.9.4-rc1+platterpus.5",
            "commit": "ddf7ac3",
            "release_seq": 11,
            "handshake_round": 7,
            "round_closed": True,
            "install": "https://github.com/rmccann-hub/cyanrip/archive/ddf7ac3.tar.gz",
        }
    },
}


def _serve(
    monkeypatch, body: str | None = None, error: Exception | None = None
) -> None:
    """Make the REAL fetcher return `body` (or raise `error`).

    Patched at `urlopen` rather than at `_default_fetch`, because the worker does
    not use `_default_fetch`: it passes its own `CancellableFetcher.fetch` so the
    read stays interruptible. Patching the convenience function would have left
    the worker talking to the real network — a test that appears to control its
    input and does not.
    """
    import platterpus.deps.ripper_manifest as rm

    class _Response:
        def read(self, _size: int) -> bytes:
            if error is not None:
                raise error
            return (body or "").encode()

        def close(self) -> None:
            pass

    def _open(*_a: object, **_k: object) -> _Response:
        if error is not None:
            raise error
        return _Response()

    monkeypatch.setattr(rm.urllib.request, "urlopen", _open)


# --- The worker --------------------------------------------------------------


def test_the_worker_emits_an_offer_never_none(qapp, process_until, monkeypatch) -> None:
    """ "Couldn't determine" is a verdict this subsystem carries explicitly.

    Emitting `None` for it would push the distinction onto every caller, and the
    caller that forgets is the one that renders "unknown" as reassurance.
    """
    from platterpus.workers.ripper_update_worker import RipperUpdateWorker

    _serve(monkeypatch, json.dumps(MANIFEST))

    seen: list[object] = []
    worker = RipperUpdateWorker(channel="stable", installed_commit="ddf7ac3")
    worker.finished.connect(seen.append)
    worker.run()

    assert len(seen) == 1
    assert seen[0] is not None
    assert getattr(seen[0], "verdict", "") == OFFER_UP_TO_DATE


def test_the_worker_reports_not_determined_when_the_fetch_fails(qapp, monkeypatch):
    """An unreachable manifest is "not determined", never "you're up to date".

    ``installed_commit`` is pinned to a build we DO recognise so the manifest is the
    only variable. Without that this test was measuring two failures at once — no
    network *and* no cyanrip on the test machine — and after the 2026-08-18 redesign
    the second one answers first (see the offline-mismatch test below). Two causes,
    one assertion, is how a test starts passing for a reason nobody intended.
    """
    from platterpus.workers.ripper_update_worker import RipperUpdateWorker

    _serve(monkeypatch, error=OSError("network unreachable"))

    seen: list[object] = []
    worker = RipperUpdateWorker(installed_commit=fork_source.FORK_PIN)
    worker.finished.connect(seen.append)
    worker.run()

    assert len(seen) == 1
    assert getattr(seen[0], "verdict", "") == OFFER_NOT_DETERMINED


def test_a_wrong_installed_build_is_reported_even_with_no_network(qapp, monkeypatch):
    """The mismatch is a LOCAL fact, so it must survive an unreachable manifest.

    This is the case the redesign exists for, and answering it needs no network at
    all: two constants in this repository (the pin, and what the binary said it is).
    The old order asked the manifest first and therefore had nothing to say when it
    was unreachable — a dead end reached by the one user who had it.
    """
    from platterpus.deps.ripper_offer import OFFER_MISMATCHED
    from platterpus.workers.ripper_update_worker import RipperUpdateWorker

    _serve(monkeypatch, error=OSError("network unreachable"))

    # `deadbee` is unknown to `FORK_RELEASE_SEQ_BY_PIN`, deliberately. `c4d1a00`
    # would NOT do: it is the fork's published release 16 and we record its
    # sequence, so it is recognised and takes the up-to-date path instead.
    seen: list[Any] = []
    worker = RipperUpdateWorker(installed_commit="deadbee")
    worker.finished.connect(seen.append)
    worker.run()

    assert seen[0].verdict == OFFER_MISMATCHED
    assert seen[0].install_commit == fork_source.FORK_PIN
    assert seen[0].auto_installable is True


def test_a_cancelled_check_produces_no_offer_to_act_on(qapp, monkeypatch):
    """Cancel means the window is closing. It must not hand back an install prompt.

    Before the one-click install existed, a cancelled check's verdict was harmless
    text. Now an offer can drive a modal, so a late `finished` from an abandoned
    check is a dialog appearing out of a window the user just closed.
    """
    from platterpus.workers.ripper_update_worker import RipperUpdateWorker

    _serve(monkeypatch, error=OSError("cancelled mid-read"))

    seen: list[Any] = []
    # A commit that WOULD produce an actionable mismatch offer, so the assertion
    # below is about the cancel and not about there being nothing to offer.
    worker = RipperUpdateWorker(installed_commit="deadbee")
    worker.finished.connect(seen.append)
    worker.cancel()
    worker.run()

    assert len(seen) == 1, "a cancelled worker must still finish, or it is never joined"
    assert seen[0].verdict == OFFER_NOT_DETERMINED
    assert seen[0].install_commit == "", "a cancelled check must offer no action"
    assert seen[0].auto_installable is False


def test_the_worker_still_finishes_when_evaluation_itself_explodes(qapp, monkeypatch):
    """A worker must ALWAYS finish. A thread that never emits is a thread that
    never gets joined, and `stop_thread` then waits out the shutdown budget."""
    import platterpus.deps.ripper_offer as offer_mod
    from platterpus.workers import ripper_update_worker as mod

    def boom(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("evaluation exploded")

    # The handler re-imports evaluate_offer inside run(), so patch the module.
    monkeypatch.setattr(offer_mod, "evaluate_offer", boom)

    seen: list[object] = []
    worker = mod.RipperUpdateWorker()
    worker.finished.connect(seen.append)
    # The except branch calls evaluate_offer again to build the "not determined"
    # answer; if that also raises, run() must still not propagate.
    try:
        worker.run()
    except RuntimeError:
        pytest.fail("run() propagated an exception — a worker must always finish")
    assert len(seen) <= 1, "at most one finished emission"


def test_the_worker_offers_the_newer_build_with_its_consequence(qapp, monkeypatch):
    from platterpus.workers.ripper_update_worker import RipperUpdateWorker

    ahead = json.loads(json.dumps(MANIFEST))
    ahead["channels"]["stable"].update(
        {"release_seq": 20, "commit": "beefcaf", "handshake_round": 9}
    )
    _serve(monkeypatch, json.dumps(ahead))

    seen: list[Any] = []
    worker = RipperUpdateWorker(channel="stable", installed_commit="ddf7ac3")
    worker.finished.connect(seen.append)
    worker.run()

    assert seen[0].verdict == OFFER_AVAILABLE
    assert seen[0].would_be_unapproved is True
    assert "unapproved" in seen[0].detail


def test_the_worker_cancel_is_wired_to_the_fetcher(qapp) -> None:
    """`cancel()` must reach the thing that can actually break a blocked read.

    Structural, deliberately: the runtime behaviour (a closed socket makes the
    read raise) needs a real network to demonstrate, but *that the worker's cancel
    reaches the fetcher at all* is what makes it more than a flag — and it is what
    would silently regress if someone replaced the fetcher with a plain function.
    """
    from platterpus.workers.ripper_update_worker import RipperUpdateWorker

    worker = RipperUpdateWorker()
    assert isinstance(worker._fetcher, CancellableFetcher)
    worker.cancel()
    assert worker._fetcher._cancelled is True
    # Idempotent, because teardown can call it twice.
    worker.cancel()


def test_a_cancelled_worker_refuses_to_fetch(qapp, monkeypatch) -> None:
    """The cancel must take effect even if it lands before run() starts.

    The gap between constructing a worker and its thread actually running is real;
    a cancel landing there must not be ignored, or the window tears down while a
    network read it already abandoned is still starting.
    """
    from platterpus.workers.ripper_update_worker import RipperUpdateWorker

    worker = RipperUpdateWorker(installed_commit=fork_source.FORK_PIN)
    worker.cancel()

    seen: list[Any] = []
    worker.finished.connect(seen.append)
    worker.run()
    assert seen[0].verdict == OFFER_NOT_DETERMINED


# --- The fetcher's own bounds ------------------------------------------------


def test_the_fetcher_refuses_an_over_cap_body(monkeypatch) -> None:
    """An unbounded read has no upside; the cap is the half that matters."""
    import platterpus.deps.ripper_manifest as rm

    class _Response:
        def read(self, size: int) -> bytes:
            return b"x" * size  # always one byte past the cap

        def close(self) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_exc: object) -> None:
            pass

    monkeypatch.setattr(rm.urllib.request, "urlopen", lambda *_a, **_k: _Response())
    with pytest.raises(ValueError, match="exceeded"):
        CancellableFetcher().fetch("https://example.invalid/m.json")


def test_the_fetcher_returns_the_body_it_read(monkeypatch) -> None:
    """Non-triviality floor: the refusal tests above must be refusing something
    that otherwise works."""
    import platterpus.deps.ripper_manifest as rm

    payload = json.dumps(MANIFEST).encode()

    class _Response:
        def read(self, _size: int) -> bytes:
            return payload

        def close(self) -> None:
            pass

    monkeypatch.setattr(rm.urllib.request, "urlopen", lambda *_a, **_k: _Response())
    assert CancellableFetcher().fetch("https://example.invalid/m.json") == (
        payload.decode()
    )


def test_a_cancel_during_the_read_discards_the_result(monkeypatch) -> None:
    """A body that arrived after the user closed the window is not an answer."""
    import platterpus.deps.ripper_manifest as rm

    fetcher = CancellableFetcher()

    class _Response:
        def read(self, _size: int) -> bytes:
            fetcher.cancel()  # the GUI thread closes us mid-read
            return b"{}"

        def close(self) -> None:
            pass

    monkeypatch.setattr(rm.urllib.request, "urlopen", lambda *_a, **_k: _Response())
    with pytest.raises(ValueError, match="cancelled"):
        fetcher.fetch("https://example.invalid/m.json")


# --- The window methods ------------------------------------------------------


def _stub_window(config: object) -> Any:
    """Just enough window for the mixin methods, which take only `self`.

    A real `QWidget`, not a bare object: `_on_ripper_update_result` builds a
    `QMessageBox(self)`, and Qt refuses a non-widget parent. A plain stub passed
    that check only because the first version of these tests never reached the
    dialog — the stub was quietly narrower than the thing it stood in for.

    **Every attribute here is one `MainWindow.__init__` really sets**, and the mixin
    reads them as plain `self._x` rather than through `getattr(..., default)`. That
    is the point: a missing one raises here, loudly, in the test — which is exactly
    how the `_ripper_check_is_automatic` slot got added to this stub. A defaulted
    read would have passed silently in both the harness and the product, which is
    the `_observed_ripper_banner` defect this file's own subject matter is about.
    """
    from PySide6.QtWidgets import QWidget

    from platterpus.ui.main_window_update import UpdateMixin

    # **A QWidget that really carries the mixin**, not a bare one. Calling
    # `UpdateMixin._method(stub)` unbound reaches a sibling method the moment one
    # branch delegates to another (`_on_ripper_update_result` →
    # `_offer_ripper_install`), and a bare QWidget answers that with
    # AttributeError — a stand-in narrower than the product, which is the failure
    # this file's own docstring is about. `MainWindowShared` is `object` at
    # runtime, so this adds no Qt base beyond QWidget.
    class _StubWindow(QWidget, UpdateMixin):
        # ProvisioningMixin's answer to "is a ripper on this computer?", which
        # the automatic offer asks before it shows anything (UX review of
        # 0.7.127, F2). These tests are about a machine that has one.
        def _host_stack_ready(self) -> bool:
            return True

    win = _StubWindow()
    win._config = config
    win._ripper_update_worker = None
    win._ripper_update_thread = None
    win._ripper_check_is_automatic = False
    win._ripper_offer_box = None
    win._ripper_offer = None
    win._ripper_offer_commit = ""
    win._rip_thread = None
    return win


def test_the_channel_is_read_live_and_falls_back_to_stable(qapp) -> None:
    """A value the validator would reject must not widen what a user is offered."""
    import dataclasses

    from platterpus.config import Config
    from platterpus.ui.main_window_update import UpdateMixin

    good = _stub_window(dataclasses.replace(Config(), ripper_channel="beta"))
    assert UpdateMixin._ripper_channel(good) == "beta"

    bad = _stub_window(dataclasses.replace(Config(), ripper_channel="nightly"))
    assert UpdateMixin._ripper_channel(bad) == "stable"

    missing = _stub_window(object())
    assert UpdateMixin._ripper_channel(missing) == "stable"


@pytest.mark.parametrize(
    ("banner", "expected"),
    [
        ("cyanrip 0.9.4-rc1+platterpus.5 (platterpus-fork-gddf7ac3)", "ddf7ac3"),
        ("cyanrip 0.9.4 (platterpus-fork-gddf7ac3-dirty)", "ddf7ac3-dirty"),
        ("cyanrip 0.9.3", None),  # no parenthetical at all
        ("cyanrip 0.9.3 (some-other-tag)", None),  # not a fork tag
        ("cyanrip 0.9.3 (platterpus-fork-g)", None),  # tag present, sha empty
        ("", None),
    ],
)
def test_the_installed_commit_is_read_off_the_banner(banner, expected) -> None:
    """Best-effort and never raising: every failure mode is already "not determined".

    **Repointed 2026-08-17, and the move is the fix.** This used to call
    ``UpdateMixin._installed_ripper_commit(window)``, whose only input was a cached
    ``window._observed_ripper_banner`` — an attribute assigned **nowhere in src/**,
    and assigned *here*, by ``_stub_window``. That is precisely what made the dead
    code look wired: the test supplied the producer the product lacked, so the
    parsing was exercised while the path that fed it in production returned ``None``
    on every call. The window then reported the build-time constant ``FORK_PIN`` as
    "what you have", forever, including right after a successful install.

    The parsing now lives in :func:`platterpus.ripper_identity.fork_commit_from_banner`
    and the worker probes the binary for the banner itself, so there is no cache to
    populate and nothing for a stub to stand in for. The cases below are unchanged —
    they were always the right cases, asked of the wrong object.
    """
    from platterpus.ripper_identity import fork_commit_from_banner

    assert fork_commit_from_banner(banner) == expected


def test_the_verdict_dialog_renders_plain_text_never_html(qapp, monkeypatch) -> None:
    """**The inbound-seam rule, at the widget that shows dependency output.**

    Qt's default `AutoText` auto-detects HTML. This paragraph carries a version
    string and a commit read out of a *network document*, and album titles reaching
    other panes come from MusicBrainz — so a value containing `<` would be swallowed
    as an unknown tag and the user would never learn text went missing. Asserted on
    the constructed box rather than trusted to review.
    """
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QMessageBox

    from platterpus.deps.ripper_offer import RipperOffer
    from platterpus.ui.main_window_update import UpdateMixin

    built: list[QMessageBox] = []
    real_open = QMessageBox.open

    def _capture(self: QMessageBox) -> None:
        built.append(self)

    # Patches `open`, not `exec`: this dialog is raised from the worker's queued
    # `result` signal, so it must not spin a nested event loop, and it now uses
    # `open()` for the same reason `_offer_ripper_install` does.
    monkeypatch.setattr(QMessageBox, "open", _capture)
    try:
        window = _stub_window(object())
        # Shown, because `_interruption_blocker` refuses to raise a dialog over a
        # window nobody is looking at — so a hidden stub would make this test assert
        # about a box that was never built.
        window.show()
        offer = RipperOffer(
            verdict=OFFER_AVAILABLE,
            channel="stable",
            release=None,
            detail="a <newer> build exists",
        )
        UpdateMixin._on_ripper_update_result(window, offer)
    finally:
        monkeypatch.setattr(QMessageBox, "open", real_open)

    assert len(built) == 1, "the verdict must be shown, not swallowed"
    box = built[0]
    assert box.textFormat() == Qt.TextFormat.PlainText, (
        "dependency output must render as PlainText; AutoText would interpret "
        "'<newer>' as markup and silently drop it"
    )
    assert "<newer>" in box.text(), "the literal text must survive to the widget"
    # And the in-flight slots are cleared, so a second check is possible.
    assert window._ripper_update_worker is None
    assert window._ripper_update_thread is None


def test_a_verdict_with_no_detail_still_says_something(qapp, monkeypatch) -> None:
    """A dialog with an empty body is the 'accurate and useless' failure."""
    from PySide6.QtWidgets import QMessageBox

    from platterpus.ui.main_window_update import UpdateMixin

    # Capture the TEXT at open() time, not the widget. The box is parented to the
    # window, so holding the widget past the test means reading a C++ object Qt
    # has already deleted — `libshiboken: Internal C++ object already deleted`.
    shown: list[str] = []
    monkeypatch.setattr(
        QMessageBox, "open", lambda self: shown.append(self.text()) and None
    )

    window = _stub_window(object())
    window.show()  # see `test_the_verdict_dialog_renders_plain_text_never_html`
    UpdateMixin._on_ripper_update_result(window, object())
    assert shown and shown[0].strip(), "an empty verdict dialog tells nobody anything"
    window.close()


def test_a_second_check_is_refused_while_one_is_in_flight(qapp) -> None:
    """One at a time, so a slow check cannot spawn a thread per click."""
    from platterpus.ui.main_window_update import UpdateMixin

    window = _stub_window(object())
    window._ripper_update_thread = object()  # pretend one is running
    UpdateMixin._on_check_ripper_updates(window)
    # No worker was constructed, so nothing to join — the guard returned early.
    assert window._ripper_update_worker is None


# --- The automatic check must not interrupt anyone ----------------------------


def test_constructing_a_window_does_not_arm_the_automatic_check() -> None:
    """**A regression test for a hang this change itself caused**, found and fixed
    the same hour (2026-08-18).

    The automatic check was first armed by a `QTimer.singleShot` in
    `MainWindow.__init__`. The suite builds `MainWindow` directly in dozens of
    tests, and several then spin a nested event loop for longer than the delay — so
    the timer fired, the check found no fork ripper on the test machine, produced a
    one-click install offer, and `exec()`d a `QMessageBox` **with nobody to click
    it**. The run stopped at 56% and stayed there.

    **The fix is structural, not a harness flag**, and this asserts the structure:
    "a window exists" and "the application started" are different events, and only
    the second licenses interrupting somebody. Arming it from `app.py` is the same
    reason `refresh_drives()` is called from there. A test-mode branch in the
    product would have hidden a real hazard — a dialog that can appear at a moment
    nobody chose — behind a green suite.
    """
    import ast
    import inspect

    from platterpus.ui import main_window

    source = inspect.getsource(main_window)
    tree = ast.parse(source)
    window = next(
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.ClassDef) and node.name == "MainWindow"
    )
    init = next(
        node
        for node in window.body
        if isinstance(node, ast.FunctionDef) and node.name == "__init__"
    )
    # Both ways `__init__` schedules a method: `QTimer.singleShot(ms, self.<m>)`,
    # and a child timer's `<timer>.timeout.connect(self.<m>)`. The first-run offer
    # moved from the first to the second on 2026-11-03 (TASKS R107), and a
    # detector that read only `singleShot` would have stopped seeing the very
    # shape it polices: re-arming this check from a child timer passed it.
    scheduled = [
        node.args[-1].attr
        for node in ast.walk(init)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and len(node.args) >= 1
        and isinstance(node.args[-1], ast.Attribute)
        and (
            (node.func.attr == "singleShot" and len(node.args) >= 2)
            or (
                node.func.attr == "connect"
                and isinstance(node.func.value, ast.Attribute)
                and node.func.value.attr == "timeout"
            )
        )
    ]
    assert "_maybe_check_ripper_updates" not in scheduled, (
        "MainWindow.__init__ arms the automatic cyanrip check again. It must be "
        "armed from app.py's launch path — see "
        "MainWindow.schedule_ripper_update_check. Constructing a window must never "
        "schedule something that can open a modal."
    )
    # The floor: this must be looking at a real `__init__` that really does schedule
    # things, or it passes by finding nothing.
    assert scheduled, (
        "no `QTimer.singleShot(..., self.<method>)` or `<timer>.timeout.connect("
        "self.<method>)` found in MainWindow.__init__ at "
        "all — the detector is not seeing the population it polices, so the "
        "assertion above is vacuous"
    )
    # And the floor names its subject: the first-run offer is the one method
    # `__init__` is known to schedule, by a child timer, so a detector blind to
    # that shape fails here rather than passing on the other timers.
    assert "_maybe_offer_first_run_setup" in scheduled, scheduled


def test_the_launch_path_does_arm_it() -> None:
    """The converse. Without this, deleting the call entirely passes the test above.

    Asserted on `app.py`'s source rather than by launching the app: the call sits
    inside the `QApplication` branch, and reaching it for real means a window and an
    event loop, which is the very thing this pair is about not doing in a test.

    **On its AST, not its text (2026-09-25).** The first version was a substring
    search over the whole of `app.py`, so ``pass  #
    window.schedule_ripper_update_check()`` — the call commented out, the check
    armed by nothing — passed it (revert-probed). A comment is not in the AST,
    and neither is a string, so this looks for a real `Call` node whose callee is
    ``window.schedule_ripper_update_check``, inside `main` (the launch path), and
    requires exactly one: two would mean the check can be armed twice.
    """
    import ast
    from pathlib import Path

    app_source = (
        Path(__file__).resolve().parents[1] / "src" / "platterpus" / "app.py"
    ).read_text(encoding="utf-8")
    tree = ast.parse(app_source)
    mains = [
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "main"
    ]
    assert len(mains) == 1, "app.py has no single top-level `main` to inspect"
    calls = [
        node
        for node in ast.walk(mains[0])
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "schedule_ripper_update_check"
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "window"
    ]
    assert len(calls) == 1, (
        f"app.py's launch path has {len(calls)} real calls to "
        "`window.schedule_ripper_update_check()` (expected exactly 1). With none, "
        "nothing arms the automatic cyanrip check — and the 'do not arm it in "
        "__init__' test above would still pass."
    )


def test_a_scripted_run_never_arms_the_automatic_check() -> None:
    """**A modal must never appear in an unattended run.**

    A script drives the real GUI for 30-50 minutes on the rig with nobody watching.
    An offer raised eight seconds in would stand there blocking the batch until
    somebody happened to look — and answering it *yes* would swap the ripper
    **mid-session**, invalidating the very evidence the session exists to produce.

    Found by the suite on 2026-08-18, which drives this same path: two `cyanrip
    update` dialogs were left standing over the script console, and an unrelated
    `_active_dialog()` assertion three files later was what reported it. The
    harness found a product bug, which is the right way round.

    Asserted on the source because the alternative is launching a real app with a
    real event loop — the exact thing that made this expensive to find.
    """
    import re
    from pathlib import Path

    app_source = (
        Path(__file__).resolve().parents[1] / "src" / "platterpus" / "app.py"
    ).read_text(encoding="utf-8")
    guard = re.search(
        r"if not _autorun:\s*\n\s*try:\s*\n\s*window\.schedule_ripper_update_check\(\)",
        app_source,
    )
    assert guard is not None, (
        "app.py arms the automatic cyanrip check without checking `_autorun`. A "
        "scripted run is a harness run: interrupting it with a modal blocks the "
        "batch, and taking the offer swaps the ripper mid-session."
    )


def test_the_automatic_check_waits_for_a_rip_to_end(qapp, monkeypatch) -> None:
    """A rip can start inside the delay: the user came to rip a disc.

    The install the offer leads to replaces the binary doing the ripping, so
    nothing starts during the rip. **It starts once the rip has ended** (TASKS
    R336): before, it was skipped until the next launch, so somebody who always
    starts a rip at once was never told that the wrong build is installed.
    """
    import time

    from platterpus.ui import hold_for_user
    from platterpus.ui.main_window_update import UpdateMixin

    monkeypatch.setattr(hold_for_user, "RETRY_MS", 5)
    asked: list[bool] = []
    window = _stub_window(object())
    window._on_check_ripper_updates = lambda *, automatic: asked.append(automatic)
    # SHOWN, deliberately. The check also stands down for a window that is not on
    # screen, so an unshown stub would make this pass for the wrong reason: it
    # would still pass with the rip guard deleted.
    window.show()
    qapp.processEvents()
    assert window.isVisible(), "the fixture must clear the visibility guard first"

    def let_it_try(seconds: float) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end and not asked:
            qapp.processEvents()

    try:
        window._rip_thread = object()  # pretend a rip is running
        UpdateMixin._maybe_check_ripper_updates(window)
        let_it_try(0.2)
        assert not asked, "the automatic check started while a rip was running"
        window._rip_thread = None
        let_it_try(5.0)
        assert asked == [True], "the check never ran after the rip ended"
    finally:
        window.close()
        window.deleteLater()


def test_a_waiting_check_is_dropped_when_nobody_is_there(qapp, monkeypatch) -> None:
    """The window closed while the rip ran: the check must not start afterwards."""
    from platterpus.ui import hold_for_user
    from platterpus.ui.main_window_update import UpdateMixin

    monkeypatch.setattr(hold_for_user, "RETRY_MS", 0)
    asked: list[bool] = []
    window = _stub_window(object())
    window._on_check_ripper_updates = lambda *, automatic: asked.append(automatic)
    window.show()
    qapp.processEvents()
    window._rip_thread = object()
    UpdateMixin._maybe_check_ripper_updates(window)
    window.hide()
    window._rip_thread = None
    for _ in range(20):
        qapp.processEvents()
    assert not asked
    window.deleteLater()


def test_the_install_offer_is_never_shown_with_exec() -> None:
    """**A structural guard, because the failure mode is a hang and not a crash.**

    `_offer_ripper_install` is reached from a *queued signal* — the update worker
    finishing — and on the automatic path that worker was started by a timer.
    `exec()` spins a **nested event loop** inside whatever the GUI thread was doing.
    Measured 2026-08-18: the suite reached that line from an unrelated test's
    `qapp.processEvents()` and stopped there, forever, with nobody to click the
    button. A user meets the same shape as a frozen window.

    Asserted on the source rather than by observing behaviour, for the reason this
    project keeps rediscovering: the safe version and the broken version *look*
    identical at every surface except the one line, and a behavioural test for "did
    it not hang" is a test that hangs when it fails.

    `exec()` elsewhere in this mixin is fine and deliberately still allowed — a
    menu action is user-initiated and synchronous. Only the dialog that a timer can
    raise is held to `open()`.
    """
    import ast
    import inspect

    from platterpus.ui import main_window_update

    tree = ast.parse(inspect.getsource(main_window_update))

    # EVERY method reachable from the worker's queued `result` signal, not just the one
    # the hang was measured in. The first version of this guard checked
    # `_offer_ripper_install` alone and its docstring waved the rest of the mixin
    # through as "a menu action is user-initiated and synchronous" — true of
    # `_on_check_ripper_updates`, and NOT true of `_on_ripper_update_result`, which IS
    # the result slot and shipped a `box.exec()`. A guard that names the right rule and
    # picks the wrong subject is the `CLAUDE.md` shape "can it be satisfied by the wrong
    # thing?"; naming the set is what fixes it.
    QUEUED_SLOTS = ("_on_ripper_update_result", "_offer_ripper_install")
    bodies = {
        node.name: node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name in QUEUED_SLOTS
    }
    assert set(bodies) == set(QUEUED_SLOTS), (
        f"a method this guard covers was renamed or removed: missing "
        f"{sorted(set(QUEUED_SLOTS) - set(bodies))}. The guard must be updated with "
        "the code, or it silently stops covering it."
    )

    for name in QUEUED_SLOTS:
        found = [
            node.func.attr
            for node in ast.walk(bodies[name])
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        ]
        assert "exec" not in found, (
            f"{name} calls exec(). It is reached from a queued signal, so that nests "
            "an event loop inside whatever the GUI thread was doing — the hang "
            "measured on 2026-08-18. Use open()."
        )
        assert "open" in found, (
            f"{name} no longer shows a dialog at all — the assertion above would pass "
            "for a method that does nothing"
        )

    calls = [
        node.func.attr
        for node in ast.walk(bodies["_offer_ripper_install"])
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    ]
    # And the answer must actually be wired, or `open()` shows a dialog that
    # decides nothing.
    assert "connect" in calls, "buttonClicked is not connected; the answer is lost"


def test_the_exec_detector_would_catch_the_shipped_shape() -> None:
    """Non-triviality: the detector must match the code that actually hung."""
    import ast

    shipped = ast.parse("def _offer_ripper_install(self):\n    box.exec()\n")
    calls = [
        node.func.attr
        for node in ast.walk(shipped)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    ]
    assert "exec" in calls, "the detector misses a bare `box.exec()`"


def test_the_automatic_check_never_offers_a_step_backwards(qapp, monkeypatch) -> None:
    """Being AHEAD of the pin is a deliberate state; do not nag about it at launch.

    A user on a newer *published* release installed it on purpose — during a joint
    hardware session, say. Their rips do report `unapproved`, the menu says so, and
    a one-click way back is offered there. Raising it unprompted every launch would
    be the app asking someone to undo a decision they made, which is the opposite of
    *"it shouldnt need to be explicity callled out … unless very impartant."*

    Measured against the real situation: round 11's own record has `FORK_PIN`
    staying at `ddf7ac3` while the fork's published stable moved to `c4d1a00`
    (byte-identical in `src/` to the `c455683` that round reviewed and approved), so
    this is the state the maintainer's own rig is in — not a hypothetical.
    """
    from PySide6.QtWidgets import QMessageBox

    from platterpus.deps.ripper_offer import OFFER_UP_TO_DATE, RipperOffer
    from platterpus.ui.main_window_update import UpdateMixin

    shown: list[str] = []
    monkeypatch.setattr(QMessageBox, "exec", lambda self: shown.append("exec") or 0)
    monkeypatch.setattr(QMessageBox, "open", lambda self: shown.append("open"))

    ahead = RipperOffer(
        verdict=OFFER_UP_TO_DATE,
        channel="stable",
        release=None,
        detail="newest published, but not the approved pin",
        install_commit=fork_source.FORK_PIN,
        auto_installable=True,
    )

    # SHOWN, deliberately. A hidden window is refused by `_interruption_blocker`, so
    # asserting "the automatic check stayed quiet" against one would pass for a reason
    # that has nothing to do with the direction of travel — the vacuous-detector shape
    # this project keeps finding. The window must be in the state where the check WOULD
    # surface, and then not surface.
    window = _stub_window(object())
    window.show()
    assert window.isVisible(), "the floor for this test: the check could have surfaced"
    window._ripper_check_is_automatic = True
    UpdateMixin._on_ripper_update_result(window, ahead)
    assert not shown, (
        f"the automatic check interrupted with {shown} to offer a downgrade"
    )
    window.close()

    # The converse, so this cannot pass by the automatic path being dead: asked
    # directly (the menu), the very same offer DOES surface, with its button.
    window = _stub_window(object())
    window.show()
    window._ripper_check_is_automatic = False
    UpdateMixin._on_ripper_update_result(window, ahead)
    assert shown == ["open"], (
        f"the menu path must still offer the way back; got {shown}"
    )
    window.close()


def test_the_automatic_check_stands_down_when_the_window_is_not_shown(qapp) -> None:
    """The timer fires seconds after launch; by then the window may be gone.

    `test_app_smoke` starts the real app and closes the window — and the timer
    still fired on it, leaving an install dialog standing over the rest of the
    suite (2026-08-18). A user meets the same shape as a dialog appearing after
    they quit. `isVisible()` is the third of the three conditions an interruption
    is subject to: a person is here, they are not busy, and it is worth asking.
    """
    from platterpus.ui.main_window_update import UpdateMixin

    window = _stub_window(object())  # never shown
    assert not window.isVisible()
    UpdateMixin._maybe_check_ripper_updates(window)
    assert window._ripper_update_worker is None, (
        "the automatic check ran against a window nobody is looking at"
    )


def test_dismissing_the_offer_clears_its_slots_and_installs_nothing(qapp) -> None:
    """Both ways out, because the dialog is non-blocking and holds state on `self`.

    `open()` means the answer arrives later, so the offer and the commit live on the
    window until it does. A dialog closed with **Esc or the window's close box**
    clicks no button — without a `finished` handler those slots stayed set, pointing
    at a dialog nobody can answer, and PySide6 turns the next access into "Internal
    C++ object already deleted" once Qt reaps it.

    Also asserts the decline button installs nothing, which is the half a reader
    would assume and the half worth pinning: `_begin_ripper_install` shells out.
    """
    from PySide6.QtWidgets import QMessageBox

    from platterpus.ui.main_window_update import UpdateMixin

    installs: list[str] = []
    window = _stub_window(object())
    window._begin_ripper_install = lambda offer, commit: installs.append(commit)  # type: ignore[method-assign]

    # 1. Esc / reject — no button is clicked at all.
    UpdateMixin._offer_ripper_install(window, object(), "detail", "ddf7ac3")
    assert window._ripper_offer_box is not None, "the offer was never shown"
    assert window._ripper_offer_commit == "ddf7ac3"
    window._ripper_offer_box.reject()
    qapp.processEvents()
    assert window._ripper_offer_box is None, "dismissing left the offer slots set"
    assert window._ripper_offer_commit == ""
    assert not installs, "a dismissed offer installed something"

    # 2. The decline button — a real click, a real role.
    UpdateMixin._offer_ripper_install(window, object(), "detail", "ddf7ac3")
    box = window._ripper_offer_box
    assert box is not None
    decline = next(
        b
        for b in box.buttons()
        if box.buttonRole(b) == QMessageBox.ButtonRole.RejectRole
    )
    decline.click()
    qapp.processEvents()
    assert window._ripper_offer_box is None
    assert not installs, "declining installed the build anyway"


# --- Preconditions are re-checked when the result LANDS, not when it was armed ---
#
# Found by adversarial review, 2026-08-18. The three guards lived only in
# `_maybe_check_ripper_updates`, so they described the arming instant. The worker's own
# latency is the long gap — a manifest fetch plus a `distrobox enter` version probe at a
# 60 s timeout per flag — and anything can change inside it.


def test_a_rip_that_starts_MID_CHECK_still_stops_the_modal(qapp, monkeypatch) -> None:
    """The order that matters, and the order the old test did not use.

    `test_the_automatic_check_stands_down_during_a_rip` sets `_rip_thread` *before*
    arming, so it verifies the invariant under the condition that guarantees it —
    `CLAUDE.md`'s "did I verify this where it could have failed?". Here the check is
    armed with no rip running (the guard passes, as it did in the field), the rip starts
    while the worker is still probing, and only then does the result arrive.

    The harm is specific: a window-modal box over a live progress view with *"Install it
    now"* pre-selected, one keypress from replacing the binary that is mid-rip.
    """
    from PySide6.QtWidgets import QMessageBox

    from platterpus.deps.ripper_offer import OFFER_MISMATCHED, RipperOffer
    from platterpus.ui.main_window_update import UpdateMixin

    shown: list[str] = []
    monkeypatch.setattr(QMessageBox, "open", lambda self: shown.append("open"))
    monkeypatch.setattr(QMessageBox, "exec", lambda self: shown.append("exec") or 0)

    offer = RipperOffer(
        verdict=OFFER_MISMATCHED,
        channel="stable",
        release=None,
        detail="the installed build is not the approved one",
        install_commit=fork_source.FORK_PIN,
        auto_installable=True,
        may_surface_unprompted=True,
    )

    window = _stub_window(object())
    window.show()
    # FLOOR: with nothing running, this exact offer DOES surface. Without this the
    # assertion below could pass because the offer was unsurfaceable all along.
    window._ripper_check_is_automatic = True
    UpdateMixin._on_ripper_update_result(window, offer)
    assert shown == ["open"], f"floor failed: the offer never surfaces at all ({shown})"

    shown.clear()
    # Now the same offer, delivered while a rip is running — the state the guard was
    # meant to cover and did not, because it was only ever read at arming time.
    window._ripper_check_is_automatic = True
    window._rip_thread = object()
    UpdateMixin._on_ripper_update_result(window, offer)
    assert not shown, f"a modal was raised over a running rip ({shown})"
    window._rip_thread = None
    window.close()


def test_a_window_closed_MID_CHECK_gets_no_dialog(qapp, monkeypatch) -> None:
    """Same shape, the other condition: the window went away during the probe."""
    from PySide6.QtWidgets import QMessageBox

    from platterpus.deps.ripper_offer import OFFER_MISMATCHED, RipperOffer
    from platterpus.ui.main_window_update import UpdateMixin

    shown: list[str] = []
    monkeypatch.setattr(QMessageBox, "open", lambda self: shown.append("open"))

    offer = RipperOffer(
        verdict=OFFER_MISMATCHED,
        channel="stable",
        release=None,
        detail="not the approved build",
        install_commit=fork_source.FORK_PIN,
        auto_installable=True,
        may_surface_unprompted=True,
    )
    window = _stub_window(object())
    window.show()
    window.close()
    assert not window.isVisible()
    window._ripper_check_is_automatic = True
    UpdateMixin._on_ripper_update_result(window, offer)
    assert not shown, f"a dialog was raised on a window nobody is looking at ({shown})"


def test_a_modal_already_up_blocks_the_offer(qapp, monkeypatch) -> None:
    """Nothing stacks on somebody else's dialog.

    The first-run setup question is application-modal and blocking, and a launch-armed
    timer fires *inside* its nested `exec()` loop. Stacking a window-modal cyanrip box
    on top of it is input-blocked, and answering both runs the install pipeline twice.
    """
    from PySide6.QtWidgets import QDialog, QMessageBox

    from platterpus.deps.ripper_offer import OFFER_MISMATCHED, RipperOffer
    from platterpus.ui.main_window_update import UpdateMixin

    shown: list[str] = []
    monkeypatch.setattr(QMessageBox, "open", lambda self: shown.append("open"))

    offer = RipperOffer(
        verdict=OFFER_MISMATCHED,
        channel="stable",
        release=None,
        detail="not the approved build",
        install_commit=fork_source.FORK_PIN,
        auto_installable=True,
        may_surface_unprompted=True,
    )
    window = _stub_window(object())
    window.show()

    other = QDialog(window)
    other.setModal(True)
    other.open()
    try:
        # FLOOR: Qt agrees something has the floor. Without this the test would pass
        # on any platform where `activeModalWidget()` is always None.
        from PySide6.QtWidgets import QApplication

        qapp.processEvents()
        assert QApplication.activeModalWidget() is other, (
            "floor failed: Qt does not consider the other dialog modal here"
        )
        window._ripper_check_is_automatic = True
        UpdateMixin._on_ripper_update_result(window, offer)
        assert not shown, f"stacked a dialog on an open modal ({shown})"
        # And the arming guard refuses too, naming the reason.
        assert "already has the floor" in window._interruption_blocker()
    finally:
        other.close()
        other.deleteLater()
        window.close()


def test_the_install_never_borrows_a_manifest_row_for_a_DIFFERENT_commit() -> None:
    """The rollback install must not take the channel head's build fields.

    Measured against the fork's live manifest for the operator this feature was written
    for: row = `c4d1a00` with `-Ddeclare_released=true`, install = `ddf7ac3`. Passing
    the row through put that option on a `meson setup` of a commit with no
    `meson_options.txt` — meson fails the WHOLE configure on an unknown `-D`, so the
    advertised one-click repair could never succeed — and produced the expectation
    `cyanrip 0.9.4-rc1+platterpus.6 (platterpus-fork-gddf7ac3)`, a banner no build
    prints, in the log a bug report carries.
    """
    import json

    from platterpus.deps.fork_source import target_for_commit
    from platterpus.deps.ripper_manifest import parse_manifest
    from platterpus.deps.ripper_offer import evaluate_offer

    row = {
        "version": "0.9.4-rc1+platterpus.6",
        "commit": "c4d1a00",
        "release_seq": 16,
        "handshake_round": 10,
        "round_closed": True,
        "build": "meson setup build -Ddeclare_released=true && ninja -C build",
        "install": "https://github.com/rmccann-hub/cyanrip/archive/c4d1a00.tar.gz",
    }
    manifest = parse_manifest(
        json.dumps(
            {
                "schema": 2,
                "project": "cyanrip-fork",
                "default_channel": "stable",
                "channels": {"stable": dict(row), "beta": dict(row)},
            }
        )
    )
    assert manifest is not None

    rollback = evaluate_offer(manifest, "stable", installed_commit="c4d1a00")
    assert rollback.install_commit == fork_source.FORK_PIN
    assert rollback.release is not None and rollback.release.commit == "c4d1a00", (
        "floor: the two commits must actually differ, or this proves nothing"
    )
    hint_version, hint_options = rollback.build_hint()
    assert (hint_version, hint_options) == (None, ())
    target = target_for_commit(
        rollback.install_commit, version=hint_version, meson_options=hint_options
    )
    # Not the row's options: the pin's OWN, recorded for it (PLANNING KDD-49,
    # 2026-11-25), which is what any install of the approved pin builds with.
    assert target.meson_options == fork_source.PRODUCTION_TARGET.meson_options
    assert "platterpus.6" not in target.expectation, (
        "the expectation names a version the installed commit cannot print"
    )

    # THE CONVERSE, so this cannot pass by `build_hint` always returning nothing:
    # when the row really does describe the commit, schema 2's options must flow
    # through (round 11 §J1 asked for exactly that).
    # **An OLDER commit than the row, named rather than `FORK_PIN`.** This used
    # `FORK_PIN`, which worked only while the production pin sat below the row's
    # `release_seq`. Round 14's close rolled it to `d9c058c` (seq 20) — above the
    # row's 16 — so no upgrade is offered and `install_commit` is empty. The arm
    # was testing "options flow through on a real upgrade" and had quietly become
    # a test of whichever side of the row the pin happened to be on. `ddf7ac3` is
    # seq 11 and is below it by construction, with the floor below asserting so.
    older = "ddf7ac3"
    assert fork_source.release_seq_for_commit(older) < row["release_seq"], (
        "floor: the installed commit must really be older than the row, or the "
        "converse arm proves nothing about upgrades"
    )
    upgrade = evaluate_offer(manifest, "stable", installed_commit=older)
    assert upgrade.install_commit == "c4d1a00"
    assert upgrade.build_hint() == (
        "0.9.4-rc1+platterpus.6",
        ("-Ddeclare_released=true",),
    )


def test_cancel_interrupts_the_version_probe_only_while_it_is_probing(
    monkeypatch,
) -> None:
    """`cancel()` must reach BOTH blocking calls — and not a shared object it is not in.

    Two properties, and they pull in opposite directions, which is why they are asserted
    together:

    **It must reach the probe.** The fetch was the only blocking call when this worker
    was written; probing the installed binary added a second and the cancel was not
    extended, which made it a rule-9 false promise for the longer of the two —
    `VERSION_PROBE` at 60 s per flag inside a `distrobox enter`, which closing a socket
    does nothing about and `QThread.quit()` cannot reach.

    **And it must not cancel that probe when this worker is not using it.**
    `VERSION_PROBE` is a module-level singleton whose cancel flag is *sticky by design*
    — it closes the window between `Popen` returning and the child being registered, and
    clears only when a run completes. So the first version of this fix, which called
    `cancel_version_probes()` unconditionally, left every later probe in the process
    refused, for every caller. Measured, not theorised: `_cancel_requested` was `True`
    after a bare `worker.cancel()` with nothing running.

    Scoping is race-free here because the phases are ordered: `run()` re-checks the
    fetch's cancel immediately before the probe starts, so a cancel landing earlier stops
    the probe from happening at all.
    """
    from platterpus.deps import checks
    from platterpus.workers.ripper_update_worker import RipperUpdateWorker

    killed: list[str] = []
    monkeypatch.setattr(
        checks, "cancel_version_probes", lambda: killed.append("probes")
    )

    # NOT probing: the fetch is interrupted, the shared singleton is left alone.
    idle = RipperUpdateWorker(channel="stable")
    idle.cancel()
    assert idle._fetcher.cancelled, "the fetch interrupter was not called"
    assert killed == [], (
        "cancel() cancelled the shared VERSION_PROBE while this worker was not using "
        "it — its sticky flag then refuses every later probe in the process"
    )

    # Probing: the probe interrupter is called, because there is a block to break.
    busy = RipperUpdateWorker(channel="stable")
    busy._probing = True
    busy.cancel()
    assert busy._fetcher.cancelled
    assert killed == ["probes"], (
        "cancel() did not interrupt the version probe while it was running; that block "
        "lasts up to two minutes in a container exec quit() cannot reach (rule 9)"
    )
    busy.cancel()  # twice is safe
    assert killed == ["probes", "probes"]


def test_the_shared_version_probe_is_not_left_cancelled_by_a_teardown() -> None:
    """The property above, asserted on the REAL singleton rather than on a spy.

    The spy proves `cancel_version_probes` was not *called*; this proves the shared
    object was not *left cancelled*, which is the consequence a later caller actually
    meets. Two different claims — and the spy version would still pass if the worker
    reached into `VERSION_PROBE` by another route.
    """
    from platterpus.deps import checks
    from platterpus.workers.ripper_update_worker import RipperUpdateWorker

    probe = checks.VERSION_PROBE
    with probe._lock:
        was_issued, was_through = probe._issued, probe._cancel_through
    try:
        # Stand in for a run in flight, so "did the cancel reach it" is observable
        # at all. Without this the watermark cannot move and both halves below
        # would pass against a cancel() that does nothing.
        with probe._lock:
            probe._issued = 7
            probe._cancel_through = 0

        RipperUpdateWorker(channel="stable").cancel()
        with probe._lock:
            reached = probe._cancel_through
        assert reached == 0, (
            "a teardown cancel raised the shared VERSION_PROBE's cancel watermark, "
            "so the next dependency version probe in this process would be killed "
            "at birth"
        )

        # Floor: the interrupter really does reach VERSION_PROBE when it should.
        probing = RipperUpdateWorker(channel="stable")
        probing._probing = True
        probing.cancel()
        with probe._lock:
            reached = probe._cancel_through
        assert reached == 7, (
            "the interrupter never reaches VERSION_PROBE at all — the check above "
            "would pass for a cancel() that does nothing"
        )
    finally:
        with probe._lock:
            probe._issued, probe._cancel_through = was_issued, was_through


def test_the_installed_commit_is_read_from_the_banner_line_only(qapp, monkeypatch):
    """The version probe now keeps its tail too (2026-10-06), so a parenthesis in a
    later line must not be read as the installed fork commit."""
    from platterpus.deps import checks
    from platterpus.workers.ripper_update_worker import RipperUpdateWorker

    def stock_with_noise(_binary: object) -> checks.ProbeResult:
        return checks.ProbeResult(
            present=True,
            version=(0, 9, 3),
            location="/x/cyanrip",
            raw_output="cyanrip 0.9.3\nbuilt with (platterpus-fork-gdeadbee) headers",
        )

    monkeypatch.setattr(checks, "check_cyanrip", stock_with_noise)
    assert RipperUpdateWorker()._probe_installed_commit() is None

    def fork(_binary: object) -> checks.ProbeResult:
        return checks.ProbeResult(
            present=True,
            version=(0, 9, 4),
            location="/x/cyanrip",
            raw_output="cyanrip 0.9.4-rc2+platterpus.20 (platterpus-fork-g5704062)\nx (y)",
        )

    monkeypatch.setattr(checks, "check_cyanrip", fork)
    assert RipperUpdateWorker()._probe_installed_commit() == "5704062"
