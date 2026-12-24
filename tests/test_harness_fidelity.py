"""Fitness tests for the TEST HARNESS itself, not for the product.

Every bug in this file's history escaped for the same reason: **something that
stood in for the real thing behaved better than the real thing, so the suite was
green while the product was broken.** These tests police that gap.

The one that motivated the file: `closeEvent` never stopped the rip QThread, so
closing the window mid-rip aborted the process. No test could have caught it,
because `conftest.stop_window_threads` — which every window fixture calls —
stopped `_rip_thread` itself. The harness quietly did the product's job, so the
missing production code looked present. Found by an audit, 2026-07-29, five
releases after the gap opened.

That is a *class*, not an incident, and the whole class is invisible to ordinary
tests by construction: a test cannot notice that its own scaffolding is holding
the product up. So it needs checks written from the outside, which is what this
file is.

The rules these encode live in `docs/testing.md` §5.t. If you add a stand-in —
a fixture that tidies up, a stub that answers, a helper that drives — ask what it
does that production does not, and either delete the difference or pin it here.
"""

from __future__ import annotations

import ast
import inspect
import textwrap
import threading
from pathlib import Path

import pytest

REPO_ROOT: Path = Path(__file__).resolve().parents[1]


def _names_passed_to(source: str, callee: str, suffix: str) -> set[str]:
    """Attribute names ending with `suffix` that are passed to `callee(...)`.

    **Deliberately not "names mentioned in the source".** The first version of
    this helper collected every `self.<x>_thread` it could see, and it passed
    against the very bug it was written to catch — because
    `_stop_rip_on_shutdown` *mentions* `self._rip_thread` in a guard clause
    (`if self._rip_thread is None`) without stopping it. Mentioning a thread is
    not stopping it, and a detector that conflates the two cannot fail. Caught
    only by reverting the fix and watching the test still pass.

    So this looks for the actual call: `stop_thread(self._rip_thread, ...)`.
    """
    found: set[str] = set()
    for node in ast.walk(ast.parse(textwrap.dedent(source))):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
        if name != callee:
            continue
        for arg in node.args:
            if isinstance(arg, ast.Attribute) and arg.attr.endswith(suffix):
                found.add(arg.attr)
    return found


def _string_literals_ending_with(source: str, suffix: str) -> set[str]:
    """String constants ending with `suffix` — conftest's loops iterate names."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(textwrap.dedent(source))):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if node.value.endswith(suffix) and node.value.startswith("_"):
                found.add(node.value)
    return found


def _declared_qthread_slots() -> set[str]:
    """Every `_x_thread: QThread | None` the shared mixin seam declares."""
    shared = (
        REPO_ROOT / "src" / "platterpus" / "ui" / "main_window_shared.py"
    ).read_text(encoding="utf-8")
    declared: set[str] = set()
    for node in ast.walk(ast.parse(shared)):
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            name = node.target.id
            if name.endswith("_thread") and "QThread" in ast.unparse(node.annotation):
                declared.add(name)
    return declared


def _harness_stops() -> set[str]:
    """The `_thread` slot names `conftest.stop_window_threads` stops."""
    conftest_source = (REPO_ROOT / "tests" / "conftest.py").read_text(encoding="utf-8")
    helper = next(
        node
        for node in ast.walk(ast.parse(conftest_source))
        if isinstance(node, ast.FunctionDef) and node.name == "stop_window_threads"
    )
    return _string_literals_ending_with(ast.unparse(helper), "_thread")


def test_the_harness_does_not_stop_a_qthread_that_production_leaves_running() -> None:
    """The check that would have caught the mid-rip abort five releases earlier.

    `stop_window_threads` exists so no window fixture forgets a thread, and that
    is right. But it made the suite *safer than the product*: it stopped
    `_rip_thread`, which `closeEvent` did not, so the abort was unreachable from
    any test while being reliably reachable by a user.

    So the rule is: **the harness may not clean up a QThread that production
    leaves running.** Anything the harness stops, `closeEvent` must stop too. The
    harness is allowed to stop *fewer* things (it often constructs a partial
    window) — the asymmetry that matters is the harness covering for the product.
    """
    from platterpus.ui.main_window import MainWindow

    conftest_source = (REPO_ROOT / "tests" / "conftest.py").read_text(encoding="utf-8")
    tree = ast.parse(conftest_source)
    helper = next(
        (
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef) and node.name == "stop_window_threads"
        ),
        None,
    )
    assert helper is not None, (
        "tests/conftest.py no longer defines stop_window_threads — this guard "
        "was written around it. Point it at whatever replaced it rather than "
        "deleting the check."
    )
    harness_stops = _string_literals_ending_with(ast.unparse(helper), "_thread")

    # closeEvent delegates part of the work, so include what it calls into.
    from platterpus.ui.main_window_rip import RipMixin

    # Dedent each separately: a method's source is indented, and concatenating
    # two indented blocks is not parseable.
    close_source = textwrap.dedent(
        inspect.getsource(MainWindow.closeEvent)
    ) + textwrap.dedent(inspect.getsource(RipMixin._stop_rip_on_shutdown))
    production_stops = _names_passed_to(close_source, "stop_thread", "_thread")

    # Daemon `threading.Thread`s are a deliberate, documented exception: they die
    # with the process and production must NOT join them (that would freeze close
    # on a long post-rip step). The harness joins them because a daemon still
    # running during a later test's garbage collection is what segfaulted CI.
    # That asymmetry is intended and reasoned; only QThreads are policed here.
    # Derived from the declarations, plus `_mb_thread`, which `MainWindow`
    # creates in `__init__` without a declaration on the shared seam. A literal
    # set here went stale once already: it never gained `_ripper_update_thread`.
    qthread_slots = _declared_qthread_slots() | {"_mb_thread"}

    covered_only_by_harness = sorted((harness_stops & qthread_slots) - production_stops)
    assert not covered_only_by_harness, (
        "the test harness stops QThread(s) that closeEvent does not: "
        f"{covered_only_by_harness}. That makes the suite safer than the product "
        "— destroying a window while one of these runs aborts the process for a "
        "real user, and no test can see it because the fixture cleans up first. "
        "Either stop them in closeEvent, or (if a slot is genuinely dialog-local) "
        "remove it from stop_window_threads."
    )


def test_every_qthread_slot_is_stopped_on_close() -> None:
    """The product-side half: no declared QThread slot may be forgotten.

    Stated against the declared surface rather than against the harness, so this
    still holds if `conftest` is rewritten. `main_window_shared` declares the
    slots; `closeEvent` (plus what it delegates to) must account for every one.
    """
    from platterpus.ui.main_window import MainWindow
    from platterpus.ui.main_window_rip import RipMixin

    declared = _declared_qthread_slots()
    assert declared, (
        "no QThread slots found in main_window_shared — the declaration style "
        "changed and this guard has gone vacuous. Fix the walk."
    )

    close_source = textwrap.dedent(
        inspect.getsource(MainWindow.closeEvent)
    ) + textwrap.dedent(inspect.getsource(RipMixin._stop_rip_on_shutdown))
    stopped = _names_passed_to(close_source, "stop_thread", "_thread")
    forgotten = sorted(declared - stopped)
    assert not forgotten, (
        f"closeEvent does not account for these QThread slots: {forgotten}. "
        "Destroying the window while one of them runs aborts the process."
    )


def test_the_harness_stops_every_qthread_slot_the_window_declares() -> None:
    """The harness half the two tests above leave open: a declared slot the
    harness forgets is a thread a window fixture can leave running into the next
    test (found 2026-10-19: `_ripper_update_thread` had been declared, and
    stopped by `closeEvent`, but `stop_window_threads` never listed it)."""
    declared = _declared_qthread_slots()
    assert len(declared) >= 7, f"only {len(declared)} slots read; the walk is broken"
    forgotten = sorted(declared - _harness_stops())
    assert not forgotten, (
        f"tests/conftest.py::stop_window_threads does not stop {forgotten}; "
        "add them to its slot list."
    )


# --- The runner is a stand-in too ----------------------------------------
#
# Everything above polices fixtures that do the product's job. This one
# polices the *invocation*: a local `python -m pytest` is a stand-in for
# CI's bare `pytest`, and it is the more permissive of the two. `python -m`
# prepends the cwd to `sys.path`, so at the repo root every non-package
# directory here — `scripts/`, `build/`, `uiscript/`'s parent — becomes an
# importable implicit namespace package. The `pytest` console script that
# CI runs prepends nothing.
#
# So `from scripts import round_digest` collects locally and raises
# `ModuleNotFoundError` on all four CI Pythons. That shipped: it was the
# only import of its kind in the suite, every other test reaching into
# `scripts/` loads by file location, and it turned the v0.6.12 release CI
# red at the collection stage (2026-08-17). Reproduce CI's import path
# locally with `PYTHONSAFEPATH=1 python -m pytest`.


def _repo_root_dirs_that_are_not_packages() -> set[str]:
    """Top-level directories importable ONLY because the cwd is on `sys.path`.

    A directory with no `__init__.py` is not a package; it resolves as an
    implicit namespace package, and only while its *parent* is on the path.
    Under CI's runner the repo root is not, so importing one of these by
    name is a collection error.
    """
    return {
        entry.name
        for entry in REPO_ROOT.iterdir()
        if entry.is_dir()
        and not entry.name.startswith(".")
        and not (entry / "__init__.py").exists()
    }


def test_no_test_imports_a_repo_root_directory_by_name() -> None:
    """No test may depend on the repo root being `sys.path[0]`.

    The failure mode is asymmetric and that is what makes it dangerous:
    the permissive runner is the one a human types, so the bug is
    invisible until CI — or a contributor with a different habit — runs it.
    """
    suspect = _repo_root_dirs_that_are_not_packages()
    assert "scripts" in suspect, (
        "`scripts/` is expected to be a non-package directory; if it gained "
        "an `__init__.py` this guard needs rethinking (it would still not be "
        "on `sys.path` under the bare `pytest` runner, so the rule stands)."
    )

    modules = sorted(REPO_ROOT.glob("tests/*.py"))
    assert len(modules) >= 40, (
        f"only {len(modules)} test modules found — the glob is wrong and this "
        "check has gone vacuous."
    )

    offenders: list[str] = []
    for path in modules:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                roots = [alias.name.split(".")[0] for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                roots = [(node.module or "").split(".")[0]]
            else:
                continue
            for root in roots:
                if root in suspect:
                    offenders.append(f"{path.name}:{node.lineno} imports `{root}`")

    assert not offenders, (
        "these tests import a repo-root directory by name, which only resolves "
        "under `python -m pytest` and fails under the bare `pytest` CI runs:\n  "
        + "\n  ".join(offenders)
        + "\nLoad the module by file location instead (see `_load()` in "
        "tests/test_handshake_conformance.py for the idiom)."
    )


def test_the_by_file_location_idiom_is_actually_used() -> None:
    """The converse floor: prove tests DO reach into `scripts/` some other way.

    Without this, the check above passes trivially the day nobody needs
    `scripts/` at all — and would keep passing while the idiom it points
    people at quietly disappeared.
    """
    users = [
        path.name
        for path in sorted(REPO_ROOT.glob("tests/*.py"))
        if "spec_from_file_location" in path.read_text(encoding="utf-8")
    ]
    assert len(users) >= 5, (
        f"only {len(users)} test modules load a script by file location "
        f"({users}) — the established idiom has eroded; the guard above now "
        "polices a population that barely exists."
    )


def test_a_hang_dumps_its_stack_instead_of_eating_the_ci_step(pytestconfig) -> None:
    """A test that never returns must say WHERE it stopped.

    On 2026-08-19 all four CI legs stopped after 3312 tests and used up the whole
    15-minute step, and the log said one thing: *"the action has timed out"*. The
    diagnosis — which thread, which frame — was alive in the stuck process the
    entire time and was discarded, which is the same failure as capturing a
    dependency's stderr and never surfacing it: the facts were in hand and the
    report looked complete without them.

    Read off the EFFECTIVE pytest config rather than by grepping `pyproject.toml`,
    because what protects a run is the value pytest resolved, not the text of a
    file that a `-o` override or a stray `pytest.ini` could shadow.
    """
    timeout = float(pytestconfig.getini("faulthandler_timeout") or 0.0)
    assert timeout > 0.0, (
        "faulthandler_timeout is unset, so a hung test prints nothing and costs "
        "the entire CI step. Set it in [tool.pytest.ini_options]."
    )
    # A bound tight enough to fire on a healthy run is worse than none, because
    # `exit_on_timeout` makes a false positive kill the run. The suite measured
    # 275 s end to end, so the floor is stated against that, not against a guess.
    assert timeout >= 290.0, (
        f"faulthandler_timeout is {timeout:g}s, which is inside the range a "
        "healthy full run occupies (275 s measured 2026-08-20) — it would kill "
        "working runs. Re-measure before lowering it."
    )
    assert pytestconfig.getini("faulthandler_exit_on_timeout") is True, (
        "faulthandler_exit_on_timeout is off, so the stack dump is followed by "
        "the rest of the step timing out anyway and the trace is buried."
    )


# --------------------------------------------------------------------------
# The harness must report its own coverage number, not leave it to inference.
#
# `docs/testing.md` §5.au: a passing gate and an absent gate have the same
# signature — exit 0 and nothing printed. When the coverage table went missing
# (pytest-cov prints it *after* session-finish, and conftest `os._exit`s there),
# the absence was read as "the floor is never evaluated locally". That is false —
# the floor is applied to `session.exitstatus` before our post-`yield`, and
# `--cov-fail-under=100` really does exit 1 — but the false version reached
# TASKS.md and a commit message first. These tests pin the fix that removes the
# room for that inference.
# --------------------------------------------------------------------------


class _FakeCovPlugin:
    """Stands in for pytest-cov's plugin, recording what it was asked to do."""

    def __init__(self, *, explode: bool = False) -> None:
        self.calls: list[object] = []
        self._explode = explode

    def pytest_terminal_summary(self, terminalreporter: object) -> None:
        self.calls.append(terminalreporter)
        if self._explode:
            raise RuntimeError("the coverage plugin blew up while rendering")


class _FakePluginManager:
    def __init__(self, plugins: dict[str, object]) -> None:
        self._plugins = plugins

    def get_plugin(self, name: str) -> object | None:
        return self._plugins.get(name)


class _FakeSession:
    def __init__(self, plugins: dict[str, object]) -> None:
        class _Config:
            pluginmanager = _FakePluginManager(plugins)

        self.config = _Config()


def test_the_coverage_report_is_rendered_before_the_hard_exit() -> None:
    """The helper must actually call through to pytest-cov, with the reporter.

    Asserting on the RECORDED CALL rather than on "it did not raise": a function
    that silently returns also does not raise, and that is precisely the failure
    mode here — an unprinted table is invisible, so a no-op passes any test that
    only checks for absence of an exception.
    """
    import conftest

    plugin = _FakeCovPlugin()
    reporter = object()
    conftest.print_coverage_report(_FakeSession({"_cov": plugin}), reporter)

    assert plugin.calls == [reporter], (
        "print_coverage_report did not hand the terminal reporter to pytest-cov's "
        f"summary hook, so no coverage table is rendered. Recorded: {plugin.calls!r}"
    )


def test_no_coverage_plugin_is_not_an_error() -> None:
    """A bare `pytest` run enables no coverage, and must not break on that.

    `addopts` is `-q --strict-markers` — no `--cov` — so this is the ORDINARY
    local invocation, not an edge case.
    """
    import conftest

    conftest.print_coverage_report(_FakeSession({}), object())  # must not raise


def test_a_reporting_failure_never_changes_the_verdict() -> None:
    """A broken table must not turn a green run red.

    Same rule as the test-summary printing beside it: by this point
    `session.exitstatus` is final and carries the real verdict, including the
    coverage gate. Trading that for a cosmetic failure would be the reverse of
    every other rule in this file.
    """
    import conftest

    plugin = _FakeCovPlugin(explode=True)
    conftest.print_coverage_report(_FakeSession({"_cov": plugin}), object())
    assert plugin.calls, "the exploding plugin was never even called"


def test_session_finish_actually_calls_the_coverage_printer() -> None:
    """The anti-vacuity guard: the three tests above pass if nothing calls it.

    They exercise `print_coverage_report` directly, so they stay green whether or
    not `pytest_sessionfinish` ever reaches it — the exact gap
    `_names_passed_to`'s docstring describes at the top of this file. So this
    asserts a **Call node**, not a mention: a name appearing in a comment, a
    docstring, or an `if` guard is not an invocation.
    """
    source = (REPO_ROOT / "tests" / "conftest.py").read_text(encoding="utf-8")
    tree = ast.parse(source)

    finish = next(
        (
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef) and node.name == "pytest_sessionfinish"
        ),
        None,
    )
    assert finish is not None, "conftest has no pytest_sessionfinish to check"

    called = {
        node.func.id
        for node in ast.walk(finish)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }
    assert "print_coverage_report" in called, (
        "pytest_sessionfinish does not CALL print_coverage_report, so the "
        "coverage table is still lost to the os._exit below it — and the three "
        "tests above would not notice. Calls found: " + repr(sorted(called))
    )


def test_session_finish_prints_warnings_and_durations_before_the_hard_exit() -> None:
    """The `os._exit` in session finish also skipped the warnings summary and
    `--durations`, so slow tests were invisible until timed through JUnit output
    (2026-09-26). Asserts CALLS, as the test above does, because a name in a
    comment is not an invocation. Measured by hand the same day: `--durations=3`
    printed nothing before the fix and three rows after, serial and under `-n 2`.
    """
    source = (REPO_ROOT / "tests" / "conftest.py").read_text(encoding="utf-8")
    finish = next(
        node
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.FunctionDef) and node.name == "pytest_sessionfinish"
    )
    names = {
        node.func.id
        for node in ast.walk(finish)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }
    methods = {
        node.func.attr
        for node in ast.walk(finish)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    assert "_print_durations" in names, (
        f"--durations is not printed; calls: {sorted(names)}"
    )
    assert "summary_warnings" in methods, (
        f"warnings are not printed; calls: {sorted(methods)}"
    )


def test_the_window_teardown_stops_the_report_writer_as_close_does() -> None:
    """`stop_window_threads` does what the window's own `closeEvent` does for the
    rip-report writer (2026-09-26).

    Without it, a test that tore its window down without closing it left the
    process-wide writer running, and the leak backstop waited its full 5 s on it:
    seven tests, 35 s a run, and most of the suite's warnings. This is not a
    tidy-up production lacks: `closeEvent` stops the writer the same way.
    """
    from conftest import stop_window_threads

    from platterpus import report_writer
    from platterpus.ui import main_window_rip

    assert "report_writer.writer().stop(" in inspect.getsource(main_window_rip), (
        "the window no longer stops the writer on close; then the harness must not"
    )
    report_writer.writer().submit(lambda: None)
    thread = report_writer.writer()._thread
    assert thread is not None and thread.is_alive(), "fixture: the writer is running"
    stop_window_threads(object())
    thread.join(2.0)
    assert not thread.is_alive(), "the teardown left the report writer running"


def test_the_window_teardown_leaves_nothing_scheduled_to_run_later(qapp) -> None:
    """After `stop_window_threads` the window runs nothing, ever (2026-09-27).

    A window outlives its teardown: `deleteLater()` needs an event loop, so the
    object lingers into later tests. One full run measured 132 report writes by a
    torn-down window inside a later test, from two routes: its timers (the
    evidence-bundle poll, the 750 ms report debounce) and results already queued
    to it by a daemon the teardown had joined (`tagging_done`). They restarted
    the report writer in three tests that write no report. Production cannot do
    either, because after `closeEvent` the application exits; this pins the
    harness to that.
    """
    from conftest import stop_window_threads
    from PySide6.QtCore import QCoreApplication, QEvent, QObject
    from test_ui_main_window import _make_window

    from platterpus.ui import main_window

    # The timer half has a production anchor: close stops the report debounce.
    assert "self._flush_rip_report(wait=True" in inspect.getsource(
        main_window.MainWindow.closeEvent
    ), "closeEvent no longer flushes the report; revisit what the harness stops"

    delivered: list[int] = []

    class _Watch(QObject):
        def eventFilter(self, obj: QObject, event: QEvent) -> bool:
            if event.type() == QEvent.Type.User:
                delivered.append(1)
            return False

    watch = _Watch()
    window = _make_window(qapp)
    # A late emit, as the evidence-bundle daemon's was: the signal is the
    # window's own, and a worker the teardown never joined emits it afterwards.
    late: list[object] = []
    window.evidence_bundle_done.connect(late.append)
    try:
        window.installEventFilter(watch)
        window._rip_report_timer.start()
        window._evidence_bundle_timer.start()
        QCoreApplication.postEvent(window, QEvent(QEvent.Type.User))
        assert window._rip_report_timer.isActive(), "fixture: the timer is armed"
    finally:
        stop_window_threads(window)
    try:
        assert not window._rip_report_timer.isActive(), "the report debounce survived"
        assert not window._evidence_bundle_timer.isActive(), "the bundle poll survived"
        qapp.processEvents()
        assert delivered == [], "an event queued before teardown was delivered after it"
        emitter = threading.Thread(target=window.evidence_bundle_done.emit, args=("x",))
        emitter.start()
        emitter.join(5.0)
        qapp.processEvents()
        assert late == [], "a signal emitted after teardown reached its slot"
        # Non-triviality: the filter does see a User event posted AFTER teardown,
        # so an empty list above is the teardown's doing, not a deaf filter.
        QCoreApplication.postEvent(window, QEvent(QEvent.Type.User))
        qapp.processEvents()
        assert delivered == [1], "the watch cannot see User events; the test is blind"
    finally:
        window.removeEventFilter(watch)
        window.deleteLater()


def test_no_test_resolves_a_path_in_the_real_homes() -> None:
    """Every config, log and data path the suite resolves is inside `TEST_HOME`.

    Before 2026-09-26 nothing redirected them, so script-runner tests wrote
    evidence bundles into the real `~/.local/share/platterpus/bundles/` and
    gzipped the real app log to build them, and a developer's own log rotated
    full of test output.
    """
    from conftest import TEST_HOME

    from platterpus import paths

    for name in ("CONFIG_DIR", "CONFIG_PATH", "LOG_DIR", "LOG_PATH"):
        value = getattr(paths, name)
        assert value.is_relative_to(TEST_HOME), f"paths.{name} is {value}"
    assert not TEST_HOME.is_relative_to(Path.home() / ".local"), TEST_HOME


def test_a_handler_a_test_added_does_not_outlive_it() -> None:
    """A root handler bound to one test's captured stderr is removed after it.

    `logging_setup.configure_logging` binds a `StreamHandler` to the `sys.stderr`
    of the moment, which inside a test is pytest's capture file, closed when the
    test ends. Left on the root logger, the next thread to log wrote into a closed
    file (seen first under the parallel suite, 2026-09-26). pytest's own capture
    handlers are left for pytest to manage.
    """
    import io
    import logging

    from conftest import drop_root_handlers_added_since

    root = logging.getLogger()
    before = list(root.handlers)
    stray = logging.StreamHandler(io.StringIO())
    root.addHandler(stray)
    try:
        dropped = drop_root_handlers_added_since(before)
    finally:
        root.removeHandler(stray)
    assert dropped == [stray]
    assert stray not in root.handlers
    assert all(h in root.handlers for h in before), "a pre-existing handler was lost"


def test_hypothesis_examples_have_no_wall_clock_deadline() -> None:
    """Hypothesis's 200 ms default deadline reads a clock the parallel suite shares.

    `tests/conftest.py` loads a profile with `deadline=None`, because on a loaded
    runner a correct property test failed with `DeadlineExceeded` (211.55 ms, one
    example of `test_an_accusation_needs_positive_evidence_on_every_axis`,
    2026-09-26). The check is on the loaded default and on a decorator that sets
    only `max_examples`, which is how most of the suite's property tests are
    written, so it fails if the profile stops being loaded or stops being
    inherited.
    """
    hypothesis = pytest.importorskip("hypothesis")
    assert hypothesis.settings.default.deadline is None
    assert hypothesis.settings(max_examples=20).deadline is None


# --- Every window a test builds is joined ------------------------------------

# `MainWindow` itself, plus every test helper that returns one (found below).
_WINDOW_CONSTRUCTOR: str = "MainWindow"

#: The conftest helpers that stop a window's threads. `destroy_window` does it by
#: calling the first; `test_destroy_window_joins_through_the_shared_helper` holds
#: it to that, or this list would excuse a window nobody joined.
_JOINING_HELPERS: frozenset[str] = frozenset({"stop_window_threads", "destroy_window"})


def _called_name(node: ast.Call) -> str | None:
    """The bare name a call is made through: `f(...)` or `mod.f(...)` gives `f`."""
    if isinstance(node.func, ast.Name):
        return node.func.id
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    return None


def _window_builders(trees: dict[Path, ast.Module]) -> set[str]:
    """Names of test helpers whose `return` is a call to a window constructor.

    `_make_window` returns `MainWindow(...)` and is imported by other files, so a
    call to it is as much a window as a call to the class. Iterated to a fixed
    point so a helper that returns another helper's window counts too.
    """
    builders = {_WINDOW_CONSTRUCTOR}
    while True:
        found = set(builders)
        for tree in trees.values():
            for fn in ast.walk(tree):
                if not isinstance(fn, ast.FunctionDef):
                    continue
                for ret in ast.walk(fn):
                    if (
                        isinstance(ret, ast.Return)
                        and isinstance(ret.value, ast.Call)
                        and _called_name(ret.value) in builders
                    ):
                        found.add(fn.name)
        if found == builders:
            return builders
        builders = found


def _unjoined_window_builds(
    tree: ast.Module, builders: set[str]
) -> tuple[int, list[str]]:
    """(window builds examined, the ones no enclosing function joins).

    A build is a call to a window constructor. It is JOINED when some function
    enclosing it, at any depth, also calls a `_JOINING_HELPERS` one — which is the
    shape of every window fixture: the factory builds, the fixture around it
    joins on teardown. A builder's own `return <build>` is not a build site; its
    callers are.
    """
    examined: list[int] = []  # line numbers, so the nested visitor can append
    unjoined: list[str] = []

    def calls_join(fn: ast.AST) -> bool:
        return any(
            isinstance(n, ast.Call) and _called_name(n) in _JOINING_HELPERS
            for n in ast.walk(fn)
        )

    def visit(node: ast.AST, enclosing: list[ast.FunctionDef]) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FunctionDef):
                visit(child, [*enclosing, child])
                continue
            if isinstance(child, ast.Return) and isinstance(child.value, ast.Call):
                if _called_name(child.value) in builders and enclosing:
                    # A builder handing its window to its caller.
                    for arg in ast.iter_child_nodes(child.value):
                        visit(arg, enclosing)
                    continue
            if isinstance(child, ast.Call) and _called_name(child) in builders:
                examined.append(child.lineno)
                if not any(calls_join(fn) for fn in enclosing):
                    where = enclosing[-1].name if enclosing else "<module>"
                    unjoined.append(f"{where}:{child.lineno}")
            visit(child, enclosing)

    visit(tree, [])
    return len(examined), unjoined


def test_every_window_a_test_builds_is_joined_by_the_shared_helper() -> None:
    """A test that builds a `MainWindow` must stop its threads (2026-09-27).

    Thirteen tests in `test_ui_main_window.py` called `_make_window(qapp)`
    directly instead of the `teardown_threads` fixture. Their windows' startup
    threads outlived them and were joined, with a warning, at the teardown of
    whichever test ran next, which is how two unrelated files were charged with
    leaks they did not make. The sweep this replaces only asked whether a file
    *mentions* `stop_window_threads`, and that file does: its fixture does. A
    mention is a label; the pair it needs is the build and the join, lexically
    together.
    """
    files = sorted((REPO_ROOT / "tests").glob("test_*.py")) + [
        REPO_ROOT / "tests" / "conftest.py"
    ]
    trees = {path: ast.parse(path.read_text(encoding="utf-8")) for path in files}
    builders = _window_builders(trees)
    # Non-triviality: the builders this suite actually has were recognised.
    assert {"MainWindow", "_make_window"} <= builders, builders

    examined = 0
    unjoined: list[str] = []
    for path, tree in trees.items():
        count, bad = _unjoined_window_builds(tree, builders)
        examined += count
        unjoined += [f"{path.name}:{site}" for site in bad]
    # Floor: a sweep that found no window builds would pass by finding nothing.
    assert examined >= 5, f"only {examined} window builds found; the sweep is blind"
    assert not unjoined, (
        "these build a MainWindow with no stop_window_threads around them; use "
        "the `teardown_threads` fixture (or one like it) so the window's threads "
        f"are joined before the next test: {unjoined}"
    )


def test_the_window_sweep_catches_a_bare_build() -> None:
    """The sweep above, fed the exact shape it exists to refuse."""
    bare = ast.parse(
        "def test_x(qapp):\n    window = _make_window(qapp)\n    assert window\n"
    )
    fixture = ast.parse(
        "def fx(qapp):\n"
        "    made = []\n"
        "    def factory():\n"
        "        w = _make_window(qapp)\n"
        "        made.append(w)\n"
        "        return w\n"
        "    yield factory\n"
        "    for w in made:\n"
        "        stop_window_threads(w)\n"
    )
    builders = {"MainWindow", "_make_window"}
    assert _unjoined_window_builds(bare, builders) == (1, ["test_x:2"])
    assert _unjoined_window_builds(fixture, builders) == (1, [])


def test_a_fake_application_exec_closes_the_window_as_the_real_one_does() -> None:
    """A stand-in `QApplication.exec` must end with a window closing (2026-09-27).

    The real `exec()` returns only after the last window has closed, so by then
    `closeEvent` has stopped the window's workers. `test_script_console`'s stand-in
    returned with the window open, which the product never does, and four tests
    left their window's startup threads running. Every function monkeypatched
    over `QApplication.exec` must call `.close()` on a WINDOW: the first version
    of this sweep accepted any `.close()`, and the stand-in it was written for
    passed it by closing the script console. The receiver's name is still only a
    label, so `test_script_console._run_main_with` also asserts the subject: the
    window `main()` showed is no longer visible when the fake returns.
    """
    found = 0
    offenders: list[str] = []
    for path in sorted((REPO_ROOT / "tests").glob("test_*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        patched: set[str] = set()
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and _called_name(node) == "setattr"
                and len(node.args) == 3
                and isinstance(node.args[0], ast.Name)
                and node.args[0].id == "QApplication"
                and isinstance(node.args[1], ast.Constant)
                and node.args[1].value == "exec"
                and isinstance(node.args[2], ast.Name)
            ):
                patched.add(node.args[2].id)
        for fn in ast.walk(tree):
            if isinstance(fn, ast.FunctionDef) and fn.name in patched:
                found += 1
                closes = any(
                    isinstance(n, ast.Call)
                    and isinstance(n.func, ast.Attribute)
                    and n.func.attr == "close"
                    and isinstance(n.func.value, ast.Name)
                    and "win" in n.func.value.id.lower()
                    for n in ast.walk(fn)
                )
                if not closes:
                    offenders.append(f"{path.name}:{fn.lineno} {fn.name}")
    # Floor: `test_app_smoke` and `test_script_console` both fake it today.
    assert found >= 2, f"found {found} fake exec(s); the sweep is blind"
    assert not offenders, f"a fake exec() returns without closing a window: {offenders}"


def test_a_progress_dialog_left_armed_is_named_and_disarmed(
    qapp, process_until
) -> None:
    """The 2026-10-20 CI failure on PR #369, reproduced in under a second.

    A `QProgressDialog` that is built, never shown and only `deleteLater()`'d
    shows ITSELF once a later pump runs past its `minimumDuration`: Qt starts
    that timer in the constructor, and a deferred delete posted outside an event
    loop is not run by `processEvents()`. It comes up untitled and active, and
    every `rip` step on the worker then refused *"a dialog is waiting for an
    answer: ''"*. The shared fixture must name it at the test that left it and
    stop the timer, so it never reaches the test it would have ambushed.
    """
    from conftest import put_away_leftover_dialogs
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QProgressDialog

    def _short_fuse(label: str) -> QProgressDialog:
        """Armed like the leaked one, on a 50 ms fuse instead of Qt's 4 s.

        Measured on PySide6 6.11.2: `setMinimumDuration` alone does not restart
        a fresh dialog's timer (its value is -1, not the minimum); after
        `setValue(0)` it does.
        """
        dialog = QProgressDialog(label, "Cancel", 0, 100)
        dialog.setValue(0)
        dialog.setMinimumDuration(50)
        return dialog

    # FLOOR: Qt really does show an unshown progress dialog on its own. Without
    # this, "it stayed hidden" below would pass on a Qt that no longer does.
    premise = _short_fuse("premise")
    try:
        assert process_until(premise.isVisible, timeout=3.0), (
            "premise failed: this Qt no longer shows an unshown progress dialog "
            "by itself, so the armed check below is guarding nothing"
        )
    finally:
        premise.close()
        premise.deleteLater()

    # The exact shape that leaked: constructed, nothing else, Qt's own 4 s fuse.
    as_leaked = QProgressDialog("Downloading Platterpus 0.7.100b12…", "Cancel", 0, 100)
    try:
        found = put_away_leftover_dialogs()
        assert found == ["QProgressDialog '' (armed to show itself)"], found
        assert not any(t.isActive() for t in as_leaked.findChildren(QTimer)), (
            "named, but its force-show timer is still running"
        )
    finally:
        as_leaked.close()
        as_leaked.deleteLater()

    # And put away means it STAYS away once a pump runs past its fuse.
    armed = _short_fuse("left behind")
    try:
        assert put_away_leftover_dialogs() == [
            "QProgressDialog '' (armed to show itself)"
        ]
        process_until(armed.isVisible, timeout=0.5)
        assert not armed.isVisible(), "the put-away left its force-show timer running"
    finally:
        armed.close()
        armed.deleteLater()


def test_a_dialog_left_on_screen_is_named_and_hidden(qapp) -> None:
    """The other shape: `deleteLater()` without `close()` leaves it up."""
    from conftest import put_away_leftover_dialogs
    from PySide6.QtWidgets import QDialog

    dialog = QDialog()
    dialog.setWindowTitle("left on screen")
    dialog.show()
    try:
        assert dialog.isVisible(), "premise: the dialog is on screen"
        assert put_away_leftover_dialogs() == ["QDialog 'left on screen' (on screen)"]
        assert not dialog.isVisible()
        assert put_away_leftover_dialogs() == [], "a clean state reported a leftover"
    finally:
        dialog.close()
        dialog.deleteLater()


def test_a_main_window_left_on_screen_is_named_and_hidden(qapp) -> None:
    """A shown main window released with `deleteLater()` alone stays visible, and
    a later test's visible-label check reads it (2026-11-02, after #420)."""
    from conftest import put_away_leftover_dialogs
    from PySide6.QtWidgets import QMainWindow

    window = QMainWindow()
    window.setWindowTitle("left on screen")
    window.show()
    try:
        assert window.isVisible(), "premise: the window is on screen"
        assert put_away_leftover_dialogs() == [
            "QMainWindow 'left on screen' (on screen)"
        ]
        assert not window.isVisible()
        assert put_away_leftover_dialogs() == [], "a clean state reported a leftover"
    finally:
        window.close()
        window.deleteLater()


def test_settings_one_test_reset_are_not_shown_to_the_next(
    qapp,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    """TASKS R406: a bad config loaded by one test put a box in another's window.

    Two halves, because the clearing happens between two tests and no single test
    can stand there: the fixture is on for every test, and what it runs empties
    the list a real load of a bad config fills.
    """
    from conftest import forget_config_resets

    from platterpus import config as config_module

    assert "_no_test_leaves_config_resets_pending" in request.fixturenames, (
        "the fixture that clears the list is no longer on for every test"
    )
    assert config_module._LOAD_RESETS == [], "an earlier test's resets are still here"

    path = tmp_path / "config.toml"
    path.write_text("read_offset = 999999\n", encoding="utf-8")
    monkeypatch.setattr(config_module, "CONFIG_PATH", path)
    config_module.load()
    assert forget_config_resets() == ["read_offset"], "premise: the load reset nothing"
    assert config_module.take_load_resets() == []


def test_a_destroyed_window_is_gone_before_the_next_test(qapp) -> None:
    """TASKS R187: ``deleteLater()`` alone leaves a hidden window for later tests."""
    from conftest import destroy_window
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QApplication, QMainWindow

    def alive(title: str) -> bool:
        return any(w.windowTitle() == title for w in QApplication.topLevelWidgets())

    # The premise, so "it is gone" below cannot pass on a Qt that behaves otherwise.
    left = QMainWindow()
    left.setWindowTitle("only deleteLater")
    left.deleteLater()
    QApplication.processEvents()
    assert alive("only deleteLater"), (
        "premise: processEvents now runs a deferred delete"
    )

    window = QMainWindow()
    window.setWindowTitle("destroyed")
    window.show()
    destroy_window(window)
    assert not alive("destroyed"), "the window outlived the test that made it"
    # Not `destroy_window(left)`: its delete was already asked for, and joining a
    # window drops what is queued to it, that request included.
    QApplication.sendPostedEvents(left, QEvent.Type.DeferredDelete)
    assert not alive("only deleteLater")


def test_destroy_window_joins_through_the_shared_helper(
    qapp, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The sweep above counts `destroy_window` as a join, so it has to be one."""
    import conftest
    from PySide6.QtWidgets import QMainWindow

    joined: list[object] = []
    monkeypatch.setattr(conftest, "stop_window_threads", joined.append)
    window = QMainWindow()
    conftest.destroy_window(window)
    assert joined == [window]


# --- An exception nothing caught fails the test it happened in (R107) --------


def test_the_harness_owns_sys_excepthook_during_a_test() -> None:
    """Without this the recording hook below can be switched off unnoticed: a
    test that installs its own hook and never restores it would leave every later
    slot exception printed and swallowed again, the R107 state."""
    import sys

    from conftest import harness_excepthook

    assert sys.excepthook is harness_excepthook


def test_an_exception_in_a_worker_slot_is_recorded_and_fails_the_test(qapp) -> None:
    """The R107 shape, end to end: a queued slot on a worker `QThread` raises.

    PySide hands it to `sys.excepthook` from the worker thread and carries on, so
    the run used to stay green with a traceback printed in the middle of it. The
    harness must record it and turn it into a failure. Taken back out here, so
    this test is not itself failed by the fixture that enforces it.
    """
    from conftest import fail_on_unhandled_exceptions, take_unhandled_exceptions
    from PySide6.QtCore import QObject, QThread, QTimer, Signal, Slot

    class _Raising(QObject):
        @Slot(str)
        def go(self, text: str) -> None:
            raise AssertionError(f"unconfigured fake: {text}")

    class _Caller(QObject):
        request = Signal(str)

    assert take_unhandled_exceptions() == [], "premise: nothing recorded yet"
    worker, caller, thread = _Raising(), _Caller(), QThread()
    worker.moveToThread(thread)
    caller.request.connect(worker.go)
    thread.start()
    reached = threading.Event()
    try:
        caller.request.emit("fetch")
        QTimer.singleShot(0, worker, reached.set)  # runs after the raising slot
        assert reached.wait(5), "the worker never ran the queued slot"
    finally:
        thread.quit()
        thread.wait(5000)
    taken = take_unhandled_exceptions()
    assert len(taken) == 1, taken
    assert "AssertionError: unconfigured fake: fetch" in taken[0]
    assert "MainThread" not in taken[0].splitlines()[0], (
        "the record must name the worker thread the slot ran on"
    )
    with pytest.raises(pytest.fail.Exception, match="reached sys.excepthook"):
        fail_on_unhandled_exceptions(taken)
    fail_on_unhandled_exceptions([])  # nothing recorded is not a failure


def test_the_window_teardown_runs_a_fetch_the_test_queued(qapp) -> None:
    """`stop_window_threads` must run every queued MusicBrainz call before `quit()`.

    Without the drain, a fetch queued behind a slow call never ran: `quit()` won
    the race, and whether a misconfigured fake raised depended on timing (R107:
    two tracebacks in one run of the file, none in the next). Made deterministic
    here: the first call is held for 200 ms, so a fetch queued behind it is
    still waiting when the teardown starts.
    """
    import time
    from types import SimpleNamespace

    from conftest import stop_window_threads
    from PySide6.QtCore import QObject, QThread, Signal

    from platterpus.workers.mb_worker import MusicBrainzWorker

    calls: list[str] = []

    class _SlowClient:
        def releases_by_disc_id(self, disc_id: str) -> list[object]:
            time.sleep(0.2)
            calls.append(f"lookup {disc_id}")
            return []

        def release_by_mbid(self, mbid: str, **_kw: object) -> object:
            calls.append(f"fetch {mbid}")
            return object()

    class _Caller(QObject):
        lookup = Signal(str)
        fetch = Signal(str, str, int)

    worker = MusicBrainzWorker(_SlowClient())  # type: ignore[arg-type]  # duck-typed stand-in client
    thread = QThread()
    worker.moveToThread(thread)
    caller = _Caller()
    caller.lookup.connect(worker.lookup_disc_id)
    caller.fetch.connect(worker.fetch_release)
    thread.start()
    window = SimpleNamespace(_mb_worker=worker, _mb_thread=thread)
    caller.lookup.emit("disc-A")
    caller.fetch.emit("mbid-1", "disc-A", 0)
    stop_window_threads(window)
    assert not thread.isRunning(), "the teardown left the MusicBrainz thread running"
    assert calls == ["lookup disc-A", "fetch mbid-1"], (
        "the fetch queued behind the lookup never ran before the thread was quit"
    )


def test_an_exception_that_kills_a_thread_is_an_error_not_a_warning() -> None:
    """The `threading.Thread` half of R107. pytest reports an exception that ends
    a thread as `PytestUnhandledThreadExceptionWarning`, a warning by default, so
    a worker that died mid-job left the run green. `pyproject.toml` makes it an
    error; asserted through the filters pytest has in force for this test, which
    are the ones it applies to that warning."""
    import warnings

    with pytest.raises(pytest.PytestUnhandledThreadExceptionWarning):
        warnings.warn(
            pytest.PytestUnhandledThreadExceptionWarning("probe"), stacklevel=1
        )


def test_a_thread_that_outlives_its_test_is_named_and_fails_it() -> None:
    """The join backstop FAILS a test whose `threading.Thread` it cannot join
    (R107; it only warned before). Run here with a 50 ms bound instead of 5 s."""
    from conftest import fail_on_stubborn_threads, join_or_name_stubborn

    release = threading.Event()
    finished = threading.Thread(target=lambda: None, name="finished-worker")
    finished.start()
    finished.join()
    stuck = threading.Thread(target=release.wait, name="stuck-worker", daemon=True)
    stuck.start()
    try:
        named = join_or_name_stubborn([finished, stuck], timeout_s=0.05)
    finally:
        release.set()
        stuck.join(5)
    assert named == ["stuck-worker"], named
    with pytest.raises(pytest.fail.Exception, match="stuck-worker"):
        fail_on_stubborn_threads(named)
    fail_on_stubborn_threads([])  # nothing outlived it: not a failure


def test_the_modal_watchdog_closes_a_dialog_nobody_answers(qapp) -> None:
    """A modal `exec()` nobody answers returns, rejected, and is recorded.

    The watchdog exists because a test once sat 300 s in
    `open_unknown_album_dialog` (TASKS R107's note); a detector that never fires
    would be decoration, so it is fired here, with a short limit.
    """
    import time

    from conftest import ModalWatchdog
    from PySide6.QtWidgets import QDialog

    watchdog = ModalWatchdog(limit_s=0.2)
    exec_ = watchdog.wrap(QDialog.exec)
    dialog = QDialog()
    dialog.setWindowTitle("nobody answers")
    started = time.monotonic()
    result = exec_(dialog)  # type: ignore[operator]  # the wrapped QDialog.exec
    elapsed = time.monotonic() - started
    assert result == int(QDialog.DialogCode.Rejected)
    assert watchdog.closed == ["QDialog ('nobody answers')"], watchdog.closed
    assert elapsed < 10.0, f"the watchdog took {elapsed:.1f} s to close the dialog"
    dialog.deleteLater()


def test_every_test_runs_under_the_modal_watchdog(
    _no_test_waits_on_a_modal: object,
) -> None:
    """The autouse fixture really patches `QDialog.exec`, with the stated limit."""
    from conftest import MODAL_WATCHDOG_S
    from PySide6.QtWidgets import QDialog

    assert QDialog.exec.__name__ == "exec_with_watchdog", QDialog.exec
    # And the fixture's teardown asks the watchdog (read from the source: the
    # teardown runs after this test's body, where no assertion can see it).
    source = (Path(__file__).parent / "conftest.py").read_text(encoding="utf-8")
    teardown = source.split("    yield watchdog\n", 1)[1].split("\n\n", 1)[0]
    assert teardown.strip() == "fail_if_a_modal_was_closed(watchdog)", teardown
    assert _no_test_waits_on_a_modal.limit_ms == int(MODAL_WATCHDOG_S * 1000)  # type: ignore[attr-defined]  # a ModalWatchdog


def test_a_dialog_the_watchdog_closed_fails_the_test() -> None:
    """Closing the dialog is half of it: the test that left it must FAIL, naming
    the dialog, or the next 300 s hang becomes a 20 s pass nobody reads."""
    from conftest import ModalWatchdog, fail_if_a_modal_was_closed

    watchdog = ModalWatchdog()
    fail_if_a_modal_was_closed(watchdog)  # nothing closed: not a failure
    watchdog.closed.append("UnknownAlbumDialog ('Unknown album')")
    with pytest.raises(pytest.fail.Exception, match="UnknownAlbumDialog"):
        fail_if_a_modal_was_closed(watchdog)


def _property_and_method_names(trees: list[ast.Module]) -> tuple[set[str], set[str]]:
    """Every property name and every method name the classes in ``trees`` define."""
    properties: set[str] = set()
    methods: set[str] = set()
    for tree in trees:
        for cls in ast.walk(tree):
            if not isinstance(cls, ast.ClassDef):
                continue
            for item in cls.body:
                if not isinstance(item, ast.FunctionDef):
                    continue
                marks = {d.id for d in item.decorator_list if isinstance(d, ast.Name)}
                is_property = bool(marks & {"property", "cached_property"})
                (properties if is_property else methods).add(item.name)
    return properties, methods


def _called_after_getattr(tree: ast.Module) -> list[tuple[int, str]]:
    """``(line, name)`` of each ``x = getattr(o, "name", …)`` whose ``x`` is then
    called or asked ``callable(x)`` in the same function."""
    found: list[tuple[int, str]] = []
    for func in ast.walk(tree):
        if not isinstance(func, ast.FunctionDef):
            continue
        bound: dict[str, str] = {}
        for node in ast.walk(func):
            if not (isinstance(node, ast.Assign) and isinstance(node.value, ast.Call)):
                continue
            call = node.value
            if (
                isinstance(call.func, ast.Name)
                and call.func.id == "getattr"
                and len(call.args) >= 2
                and isinstance(call.args[1], ast.Constant)
                and isinstance(call.args[1].value, str)
            ):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        bound[target.id] = call.args[1].value
        for node in ast.walk(func):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)):
                continue
            asked = node.args[0] if node.func.id == "callable" and node.args else None
            name = asked.id if isinstance(asked, ast.Name) else node.func.id
            if name in bound:
                found.append((node.lineno, bound[name]))
    return found


def test_no_property_is_called_as_if_it_were_a_method() -> None:
    """A property fetched by name and then called answers nothing, quietly.

    ``getattr(worker, "diagnostics_records", None)`` followed by ``callable(…)``
    took the "not there" arm on every real rip, because the real attribute is a
    property holding a tuple; the test's stand-in was a function (TASKS R424). mypy
    cannot see through ``getattr``. A name that is also a method somewhere is left
    out: this reads names, not types.
    """
    trees = {
        path: ast.parse(path.read_text(encoding="utf-8"))
        for path in sorted((REPO_ROOT / "src" / "platterpus").rglob("*.py"))
    }
    properties, methods = _property_and_method_names(list(trees.values()))
    only_properties = properties - methods
    assert "diagnostics_records" in only_properties  # the sweep sees the real one
    sites = [
        (path.name, line, name)
        for path, tree in trees.items()
        for line, name in _called_after_getattr(tree)
    ]
    assert len(sites) >= 40, f"the sweep read only {len(sites)} call site(s)"
    wrong = [site for site in sites if site[2] in only_properties]
    assert not wrong, f"a property is called as a method: {wrong}"


def test_the_property_sweep_catches_the_shape_that_shipped() -> None:
    """The sweep's own floor: the two lines as they were, and as they are."""
    shipped = """
def record_paths(worker):
    listed = getattr(worker, "diagnostics_records", None)
    return listed() if callable(listed) else ()
"""
    fixed = """
def record_paths(worker):
    listed = getattr(worker, "diagnostics_records", ())
    return tuple(p for p in listed)
"""
    names = [name for _, name in _called_after_getattr(ast.parse(shipped))]
    assert names == ["diagnostics_records", "diagnostics_records"]
    assert _called_after_getattr(ast.parse(fixed)) == []
