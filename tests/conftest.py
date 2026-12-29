"""Shared pytest fixtures for platterpus's test suite.

Only one QApplication instance can exist per process. The `qapp`
session-scoped fixture guarantees that — tests that need a Qt event
loop, widgets, or the clipboard depend on it; tests that don't, ignore
it.

We force the Qt platform plugin to `offscreen` BEFORE importing any
Qt module, so the suite runs on CI / headless containers without a
real display.
"""

from __future__ import annotations

import os
import tempfile
import threading
from collections.abc import Generator
from pathlib import Path

# Set before any Qt import. Subsequent imports of QtGui/QtWidgets
# inherit this platform choice; widgets are created in-memory and
# never draw to a real display.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

# **No test may touch the real config, log or data folders**, and before
# 2026-09-26 they did. `platterpus.paths` computes every path at import from
# `XDG_CONFIG_HOME`, `XDG_DATA_HOME` and `XDG_STATE_HOME`, and nothing set them, so a script-runner
# test wrote a 4 MB evidence bundle into the real `~/.local/share/platterpus/
# bundles/` and gzipped the real app log to do it: about a second per test, and
# a developer's own Platterpus log rotated full of test output. Set here, before
# anything imports `platterpus`, for the same reason the Qt platform is. One
# folder per process, removed at session finish. (Only `os.environ` statements
# sit above the imports, which is the one shape the import-order lint allows.)
os.environ["PLATTERPUS_TEST_HOME"] = tempfile.mkdtemp(prefix="platterpus-tests-")
os.environ["XDG_CONFIG_HOME"] = os.path.join(
    os.environ["PLATTERPUS_TEST_HOME"], "config"
)
os.environ["XDG_DATA_HOME"] = os.path.join(os.environ["PLATTERPUS_TEST_HOME"], "data")
os.environ["XDG_STATE_HOME"] = os.path.join(os.environ["PLATTERPUS_TEST_HOME"], "state")

import pytest
from PySide6.QtCore import QThread, QTimer
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget

# **The one folder of files Platterpus makes is in Downloads, not in an XDG folder**
# (TASKS R442), so the variables above do not move it. The desktop's own way of
# saying where Downloads is does: this file, in the config folder just set, which
# `paths` reads as it is imported, here and in any process a test starts. Without
# it the first run of R270's change wrote three test bundles into the real folder.
# `tests/test_send_folder.py::test_no_test_writes_to_the_real_send_folder` holds it.
os.makedirs(os.environ["XDG_CONFIG_HOME"], exist_ok=True)
with open(
    os.path.join(os.environ["XDG_CONFIG_HOME"], "user-dirs.dirs"), "w", encoding="utf-8"
) as _user_dirs:
    _user_dirs.write(
        f'XDG_DOWNLOAD_DIR="{os.environ["PLATTERPUS_TEST_HOME"]}/Downloads"\n'
    )

from platterpus import after_rip_programs, hard_exit  # noqa: E402 — after the file `paths` reads
from platterpus.ui import message_boxes  # noqa: E402 — the same

#: The per-process folder standing in for the user's config and data homes.
TEST_HOME: Path = Path(os.environ["PLATTERPUS_TEST_HOME"])

#: ``QTimer.singleShot`` as Qt supplies it, taken before any test can replace it.
#: Several tests monkeypatch ``QTimer.singleShot`` to capture what a window
#: schedules, and the teardown helper :func:`drain_mb_queue` must still reach
#: the real one while their patch is in place.
_REAL_SINGLE_SHOT = QTimer.singleShot

# --- No wall-clock deadline on Hypothesis examples ------------------------
#
# Hypothesis fails any example slower than 200 ms by default. That limit reads the
# wall clock, and since the suite runs in parallel (`pytest -n auto`, 2026-09-26),
# the wall clock is shared with every other worker on the machine. Measured the
# same day: `test_an_accusation_needs_positive_evidence_on_every_axis` runs the
# whole categorical product in each example, and on a loaded runner one example
# took 211.55 ms and failed with `DeadlineExceeded`. The code was correct; the
# machine was busy. 34 tests had already opted out one at a time with
# `deadline=None`, so the per-test fix was the pattern, and a pattern that each new
# test has to remember is the shape this repository keeps paying for.
#
# So it is the default for every test here. A test that genuinely bounds time
# measures it itself (`tests/test_regex_bounded_time.py`), with a budget chosen for
# the thing being bounded rather than a library default. Guarded because
# `hypothesis` is a dev extra, and a bare `pytest` without it should still run.
try:
    from hypothesis import settings as _hypothesis_settings
except ImportError:  # pragma: no cover - only without the dev extra
    pass
else:
    _hypothesis_settings.register_profile("platterpus", deadline=None)
    _hypothesis_settings.load_profile("platterpus")

# --- Defuse the PySide interpreter-shutdown abort -------------------------
#
# With many QThread-using tests, PySide6 intermittently SIGABRTs during
# interpreter shutdown of the (offscreen) QApplication — a Qt-internal teardown
# race that fires *after* every test has passed and after pytest-cov has written
# coverage. It only flips the exit code, turning a green run red (CI flake). The
# accepted fix: capture pytest's real exit status at session finish, then in
# `pytest_unconfigure` (which runs after results AND coverage are finalized)
# exit the process hard with that status — skipping the crash-prone Qt global
# teardown. This does NOT mask real failures (the captured status is whatever
# pytest computed, including the coverage gate) and does NOT mask a *mid-run*
# abort (that kills the process before sessionfinish, so this never fires —
# which is why the per-test QThread-join backstop below is still essential).


#: Tool caches no walk of ours reads, and that a parallel test run creates and
#: deletes while another worker walks the tree (TASKS R18: a walk met
#: `.hypothesis/tmp` as an xdist worker removed it, 2026-10-15).
TOOL_CACHE_DIRS: frozenset[str] = frozenset(
    {".hypothesis", ".pytest_cache", ".mypy_cache", ".ruff_cache", "__pycache__"}
)


def repo_markdown_files(root: Path) -> list[Path]:
    """Every Markdown file of THIS checkout, sorted: none from ``.git``, none
    from a tool cache, and none from a separate checkout nested inside it.

    A git worktree nested in the tree (an agent's ``.claude/worktrees/…``) holds a
    ``.git`` FILE, not a directory, so the ``".git" in path.parts`` test each walk
    used did not see it, and every repository-wide walk read the other tree's
    copies as ours. One walk failed on them (2026-09-25); the other three passed
    only because the copies happened to match. Callers keep their own further
    filters, so no walk's population changes except that the other trees leave it.

    **A directory that vanishes mid-walk is skipped, not fatal** (R18). This was
    ``Path.rglob``, which raises ``FileNotFoundError`` when a directory it has
    listed is gone by the time it descends; ``os.walk`` reports that to
    ``onerror``, and a directory that no longer exists holds no file of ours.
    Any other error still raises, so an unreadable directory is not passed over.
    """

    return [path for path in repo_files(root) if path.name.endswith(".md")]


def repo_files(root: Path) -> list[Path]:
    """Every file of THIS checkout, sorted, by the rules of
    :func:`repo_markdown_files`: no ``.git``, no tool cache, no nested checkout,
    and a directory that vanishes mid-walk skipped, not fatal.

    One walker for every whole-repository sweep, whatever it reads. R18 fixed the
    Markdown sweeps; on 2026-10-17 a sweep of every text file
    (`test_rig_scripts.py::_live_text_files`) met `.hypothesis/tmp` as an xdist
    worker removed it, through its own `rglob`, so the fix moved here.
    """

    def _gone_is_fine(error: OSError) -> None:
        if not isinstance(error, FileNotFoundError):
            raise error

    found: list[Path] = []
    for here, dirs, files in os.walk(root, onerror=_gone_is_fine):
        top = Path(here)
        if top != root and ".git" in dirs + files:
            dirs[:] = []  # a separate checkout nested in ours
            continue
        dirs[:] = [d for d in dirs if d != ".git" and d not in TOOL_CACHE_DIRS]
        found.extend(top / name for name in files)
    return sorted(found)


#: The maintained Python OUTSIDE the package and the tests, as (root, glob) pairs.
#: Every gate extended past `src/platterpus` reads this one definition, so no two
#: of them can disagree about what "the tooling" is (TASKS `scripts-outside-gates`,
#: 2026-10-05). Readers: the size ratchet
#: (`test_critical_rules_are_enforced.py` §6), the regex-time sweep
#: (`test_regex_bounded_time.py`), and the check that `[tool.mypy] files` covers
#: it (`test_audit_regressions.py`). `build/` is NOT recursive, and on
#: purpose: `python -m build` leaves a full copy of the package in `build/lib/`
#: (git-ignored), so a recursive walk would measure 195 package modules a second
#: time on any machine that has built a wheel, and every gate would fail there and
#: nowhere else.
TOOLING_GLOBS: tuple[tuple[str, str], ...] = (
    ("scripts", "**/*.py"),
    ("build", "*.py"),
    # The agent-side audio guard (2026-10-12): a hook script, held to the same
    # gates as any other tooling module.
    (".claude/hooks", "*.py"),
)


def maintained_tooling_modules(root: Path) -> list[Path]:
    """Every module under :data:`TOOLING_GLOBS`, sorted.

    Each root must exist: a renamed directory would otherwise leave every gate
    that reads this population passing over nothing, so it fails here instead.
    """
    modules: list[Path] = []
    for directory, pattern in TOOLING_GLOBS:
        base = root / directory
        assert base.is_dir(), (
            f"the tooling root {directory}/ is gone, so every gate reading "
            "`maintained_tooling_modules` would drop it silently; repoint "
            "TOOLING_GLOBS in tests/conftest.py"
        )
        modules.extend(path for path in base.glob(pattern) if path.is_file())
    return sorted(modules)


# The file the session-completion guard writes. Absent ⇒ this run never reached
# session finish, so its exit status means nothing. See `pytest_sessionstart`.
SESSION_COMPLETE_SENTINEL: Path = (
    Path(__file__).resolve().parents[1] / ".pytest-session-complete"
)


def print_coverage_report(session: pytest.Session, reporter: object) -> None:
    """Render pytest-cov's terminal report *before* the hard exit below.

    **Why this function exists, and what it is NOT fixing.** The coverage gate
    already works locally: pytest-cov applies `--cov-fail-under` to
    `session.exitstatus` in a wrapper that completes before our post-`yield`
    runs, so an unmet floor really does exit non-zero (proved by making it fail
    on purpose — `--cov-fail-under=100` exits 1). The `.coverage` data file is
    written too. **Only the printed table was lost**, because pytest-cov prints
    from `pytest_terminal_summary`, which runs after session-finish — i.e. after
    `os._exit` has already ended the process.

    So this is a *diagnosability* fix, exactly like the `summary_stats()` call
    below it, and it has the same justification: a run that does not show its own
    numbers gets guessed about. That is not hypothetical either. A passing run
    printed `4335 passed … exit 0` and no coverage table, and the missing table
    was read as *"the floor was never evaluated"* — a conclusion that fits the
    evidence perfectly and is false, because **a passing gate and an absent gate
    look identical from outside**. It reached `TASKS.md` and a commit message
    before two commands disproved it (`docs/testing.md` §5.au). Printing the
    number costs nothing and removes the room for the inference.

    Safe to call unconditionally: `get_plugin` returns None when nothing enabled
    coverage, and pytest-cov's own hook returns early when it is disabled or has
    no total. It only writes — it does not touch the exit status, which is
    already final by this point.
    """
    # `_cov` is the name pytest-cov registers itself under, and the name
    # pytest-cov's own internals use to find it (`getplugin('_cov')`), so it is
    # as stable as any part of that plugin's surface.
    cov_plugin = session.config.pluginmanager.get_plugin("_cov")
    if cov_plugin is None or reporter is None:
        return
    try:
        cov_plugin.pytest_terminal_summary(reporter)
    except Exception:  # noqa: BLE001 — reporting must never change the status
        # Same rule as the summary printing below: a reporting failure is worth a
        # log line and nothing more. Swallowing the exit status to complain about
        # a table would trade a real verdict for a cosmetic one.
        __import__("logging").getLogger(__name__).exception(
            "could not print the coverage report"
        )


#: The variable CI sets to the file the collected-test count is written to. The
#: same name `scripts/check_test_count.py` documents as `COUNT_FILE_ENV`.
TEST_COUNT_FILE_ENV: str = "PLATTERPUS_TEST_COUNT_FILE"


def write_collected_count(session: pytest.Session) -> Path | None:
    """Write the number of tests this session collected, if CI asked for it.

    Called by the CONTROLLER only. Under pytest-xdist the controller's
    `session.testscollected` is the whole run's collection (measured 2026-10-27,
    `-n 2` over two modules: 47, the same as a serial run), so the number speaks
    for every worker. Returns the path written, or None when the variable is
    unset or the write failed: a count we could not write must not change the
    run's status, and CI's check refuses a missing count on its own.
    """
    import os

    target = os.environ.get(TEST_COUNT_FILE_ENV, "").strip()
    if not target:
        return None
    path = Path(target)
    try:
        path.write_text(f"{int(session.testscollected)}\n", encoding="utf-8")
    except OSError:
        __import__("logging").getLogger(__name__).exception(
            "could not write the collected-test count to %s", path
        )
        return None
    return path


def is_xdist_worker(config: pytest.Config) -> bool:
    """True inside a pytest-xdist worker process, which carries ``workerinput``.

    The suite runs in parallel from 2026-09-26 (``-n auto``). A worker runs tests
    and reports them; the **controller** is the process that prints the summary,
    applies the coverage floor, writes the completion sentinel and exits. Every
    session hook below that speaks for the whole run asks this first, because four
    workers each vouching for "the run finished" would let one early finisher
    vouch for a sibling that died.
    """
    return hasattr(config, "workerinput")


def pytest_sessionstart(session: pytest.Session) -> None:
    """Clear the completion sentinel so a stale one can't vouch for this run.

    **Why a sentinel exists at all.** `pytest_sessionfinish` below deliberately
    ends the process with `os._exit(status)`, so the only thing distinguishing "the
    suite finished and passed" from "something called `os._exit(0)` halfway
    through" is *whether we got here at all* — the exit code is `0` either way.
    That is not a hypothetical: a product `os._exit(0)` reachable from one test
    truncated the run at 76% and **CI marked the job green**, with no summary line,
    no coverage report, and `--cov-fail-under` never evaluated (2026-07-29).

    A truncated run cannot be caught from inside itself — the process is simply
    gone — so the check has to be an artefact something *else* verifies. CI does
    (`.github/workflows/ci.yml`, the "confirm the suite actually finished" step);
    locally, `test -f .pytest-session-complete` after a run does the same job.

    Only the controller clears it (see :func:`is_xdist_worker`); a worker starting
    late must not touch the run's own record.
    """
    if is_xdist_worker(session.config):
        return
    SESSION_COMPLETE_SENTINEL.unlink(missing_ok=True)


def _print_durations(config: pytest.Config, reporter: object) -> None:
    """Print `--durations`, as pytest would after the session-finish hook.

    pytest prints it from its `runner` plugin's terminal-summary hook. The plugin
    manager hands that plugin over by name, so nothing imports pytest's private
    modules. A pytest that renames it costs only this section, never the status.
    """
    runner = config.pluginmanager.get_plugin("runner")
    summary = getattr(runner, "pytest_terminal_summary", None)
    if callable(summary):
        summary(reporter)


@pytest.hookimpl(hookwrapper=True)
def pytest_sessionfinish(session, exitstatus):
    # Defuse the intermittent PySide interpreter-shutdown SIGABRT (a Qt-internal
    # global-teardown race with offscreen + many QThread tests). We exit the
    # process HARD with the real status at the END of session finish — as a
    # hookwrapper post-`yield`, so this runs AFTER pytest-cov's wrapper has saved
    # the .coverage data file and applied `--cov-fail-under` to
    # `session.exitstatus`. Exiting *here* (the earliest point after results are
    # final) rather than in `pytest_unconfigure` matters: the crash otherwise
    # fires in the gap between session-finish and unconfigure, during pytest's
    # own end-of-session cleanup. Trade-off: pytest-cov's *printed* terminal
    # report is skipped (it prints after this) — but the gate is enforced by the
    # exit code and the .coverage file is written, so `coverage report` shows the
    # numbers anytime. Does NOT mask failures (status is whatever pytest
    # computed: an impossible gate / a failing test still exits non-zero) and
    # does NOT mask a *mid-run* abort (that kills the process before this fires,
    # which is why the per-test QThread-join backstop above stays essential).
    yield
    import os
    import sys

    status = int(session.exitstatus)
    # An exception that reached sys.excepthook after the LAST test's check (a
    # worker thread that outlived the final test of this process) has no test to
    # fail, so it fails the session (TASKS R107). KNOWN GAP: on an xdist worker
    # the status below only sets that worker's process exit code, which the
    # controller does not read once the worker has reported; the traceback is
    # printed to the worker's stderr either way.
    leftover = take_unhandled_exceptions()
    if leftover:
        sys.stderr.write(
            f"\n{len(leftover)} exception(s) reached sys.excepthook after the last "
            "test's check, so no test could be failed for them:\n\n"
            + "\n".join(leftover)
        )
        status = status or 1
    if is_xdist_worker(session.config):
        # **A worker does not speak for the run, and must not exit here.** xdist
        # sends the worker's results to the controller in its own session-finish,
        # and the channel is closed only after this hook returns. An `os._exit`
        # here killed workers mid-report: with coverage on, the controller saw
        # `worker_errordown` after `workerfinished` and raised INTERNALERROR
        # (2026-09-26). So the hard exit — still needed, for the Qt teardown race
        # described above — is handed to `atexit`, which runs once the worker has
        # finished talking to the controller and before the interpreter teardown
        # that race lives in. `atexit` runs handlers newest first, so this one runs
        # before any registered at import. No summary, no coverage table and no
        # sentinel from a worker: the controller prints and writes those.
        import atexit

        sys.stdout.flush()
        sys.stderr.flush()
        atexit.register(os._exit, status)
        return
    # Print the terminal summary OURSELVES before the hard exit. Without this the
    # `os._exit` below skipped it entirely — a red CI run produced only progress
    # dots, with no failing test names and no tracebacks, and `--durations` was
    # silently useless. Diagnosability is the whole point of a test run
    # (audit finding, 2026-07-28), and the summary is cheap to emit here.
    reporter = session.config.pluginmanager.get_plugin("terminalreporter")
    if reporter is not None:
        try:
            reporter.write_line("")
            reporter.summary_failures()
            reporter.summary_errors()
            # The warnings and `--durations` sections, which the hard exit also
            # skipped, so slow tests were invisible until timed through JUnit
            # output (2026-09-26). `--durations` is printed by pytest's own
            # `runner` plugin in its terminal-summary hook, reached here directly
            # because calling the whole hook would print coverage twice.
            reporter.summary_warnings()
            _print_durations(session.config, reporter)
            reporter.short_test_summary()
            reporter.summary_stats()
        except Exception:  # noqa: BLE001 — reporting must never change the status
            log_ = __import__("logging").getLogger(__name__)
            log_.exception("could not print the pytest summary")
    # And the coverage numbers, for the same reason and in the same place — see
    # `print_coverage_report` for why the absence of this call was read as a
    # broken gate rather than an unprinted table.
    print_coverage_report(session, reporter)
    sys.stdout.flush()
    sys.stderr.flush()
    # How MUCH ran, for CI's test-count baseline (the 2026-10-27 review, item
    # 2.12): the sentinel below says the run finished, not that it ran as many
    # tests as it should. Written only when CI names a file, so a local run leaves
    # nothing behind; `scripts/check_test_count.py` compares it with
    # `tests/collected-tests-baseline.txt`. Written BEFORE the sentinel, so a run
    # that has a sentinel always has its count too.
    write_collected_count(session)
    # Vouch for this run: we reached session finish, so `status` is a real verdict
    # (results final, coverage gate applied) rather than a process that vanished.
    # Written LAST, immediately before the exit, so it cannot be created by a run
    # that dies in between. See `pytest_sessionstart` for why this is needed.
    try:
        SESSION_COMPLETE_SENTINEL.write_text(f"{status}\n", encoding="utf-8")
    except OSError:  # read-only checkout: better to exit than to fail here
        pass
    import shutil

    shutil.rmtree(TEST_HOME, ignore_errors=True)
    os._exit(status)


class HardExitCalled(BaseException):
    """Raised in place of `os._exit` when product code asks to leave the process.

    Derived from `BaseException`, not `Exception`, deliberately: `os._exit` cannot
    be caught, so a stand-in that an `except Exception:` somewhere could swallow
    would be *more* forgiving than the real thing — the exact asymmetry
    `test_harness_fidelity.py` exists to police.
    """

    def __init__(self, code: int) -> None:
        super().__init__(f"hard exit requested with code {code}")
        self.code: int = code


@pytest.fixture(autouse=True)
def hard_exit_calls(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Replace the real `os._exit` for the duration of every test.

    **This is the fixture whose absence broke the suite silently.**
    `hard_exit._exit_fn` exists precisely so tests can observe the exit without
    dying — the module even documents it as "reached only when a test injects a
    recording stub" — and no test ever injected one. So the *real* `os._exit` was
    live in every test, and `test_update_install_success_offers_restart` (which
    drives the update-relaunch path) called it: pytest vanished at 76% with status
    0, and CI called that green. The gap between "there is a seam" and "the seam is
    used" was five releases wide and cost a false green build.

    Autouse rather than opt-in because the failure mode is *silent*: an opt-in
    fixture protects only the tests whose authors already knew about the hazard,
    and the test that needed it did not.

    **It raises rather than returning**, because `os._exit` never returns. A
    recording stub that falls through lets test code execute a path production can
    never reach — a stand-in kinder than reality. Tests that expect the exit assert
    with `pytest.raises(HardExitCalled)`; ones that don't get a loud failure
    instead of a dead process.

    Yields the list of exit codes requested, for tests that want to assert on it
    without catching.
    """
    codes: list[int] = []

    def _record_then_stop(code: int) -> None:
        codes.append(int(code))
        raise HardExitCalled(int(code))

    monkeypatch.setattr(hard_exit, "_exit_fn", _record_then_stop)
    return codes


@pytest.fixture(autouse=True)
def drive_frees(
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[list[tuple[str, str]], None, None]:
    """Record, never perform, every drive free `exit_work` would run.

    `exit_work.free_drive_after_cancel` and `free_probe_drive_now` run
    `fuser -k <device>` (and a rip's SIGTERM/grace/SIGKILL), which signals
    WHATEVER holds that drive on the machine the suite runs on: a developer's
    own rip, on the rig. Autouse for the reason `hard_exit_calls` is: an opt-in
    guard protects only the tests whose authors knew. The stand-in differs from
    the real step in one way, pinned here: it signals nothing. Every decision
    BEFORE the step (which device, which kind of stop, the dedup) is the
    product's own code. Yields ``(kind, device)`` per step, ``kind`` "probe" or
    "rip"; joins any free still running and forgets the dedup state after.
    """
    from platterpus import exit_work

    calls: list[tuple[str, str]] = []
    monkeypatch.setattr(
        exit_work,
        "probe_reader_stop",
        lambda device, _run: calls.append(("probe", device)),
    )
    monkeypatch.setattr(
        exit_work, "rip_reader_stop", lambda device, _run: calls.append(("rip", device))
    )
    yield calls
    exit_work.wait()
    exit_work._FREEING.clear()


class ReaderRelease:
    """What the stand-in for `reader_release.await_reader_released` answers.

    ``answer`` is returned for every ask (``True`` released, ``False`` still
    held, ``None`` not determined); ``asked`` lists the devices asked about.
    """

    def __init__(self) -> None:
        self.answer: bool | None = True
        self.asked: list[str] = []


@pytest.fixture(autouse=True)
def reader_release_answers(monkeypatch: pytest.MonkeyPatch) -> ReaderRelease:
    """Answer, never ask, whether a cancelled rip's reader let go of the drive.

    TASKS R251: after a cancel, the rip worker waits up to 20 s for nothing to
    hold the drive (`fuser -s <device>`) before clearing the securing pass's
    folder. Autouse for the reason `drive_frees` is: the real ask reads the
    drive of the machine the suite runs on, and a machine without `fuser` would
    make every cancelled-pass test wait the whole 20 s. The stand-in differs from
    the real wait in one way, pinned here: it answers at once, "released" unless
    a test sets ``answer``. `tests/test_reader_release.py` imports the real
    function directly, before this patch, and tests it with a fake clock.
    """
    from platterpus import reader_release

    state = ReaderRelease()

    def _answer(device: str, **_kwargs: object) -> bool | None:
        state.asked.append(device)
        return state.answer

    monkeypatch.setattr(reader_release, "await_reader_released", _answer)
    return state


@pytest.fixture(autouse=True)
def no_report_left_behind(monkeypatch: pytest.MonkeyPatch) -> None:
    """Start every test with no dependency check on record.

    `deps.manager` keeps the newest check for the whole process, and About, the
    Diagnostics window and a rip's report read it. Any test that builds a main
    window can leave one there, so what another test saw followed the order they
    ran in: About's size test went red that way on `main` (#604) and again on
    #716. Autouse for `hard_exit_calls`' reason: the test that needed it did not
    know. A test that wants a check on record calls `remember_report` itself.
    """
    from platterpus.deps import manager

    monkeypatch.setattr(manager, "_LATEST_REPORT", None)
    monkeypatch.setattr(manager, "_REPORT_READY", threading.Event())


@pytest.fixture(autouse=True)
def accuraterip_requests(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Record, never send, every AccurateRip request a client without a fetcher makes.

    TASKS R138: the CTDB repair worker asks AccurateRip about repaired audio, and
    the window builds the real `AccurateRipHttpImpl` for it, which looks its
    default fetcher up at call time for exactly this. Autouse for the reason
    `hard_exit_calls` is: tests must not reach the internet, and an opt-in guard
    protects only the tests whose authors knew. The stand-in differs from the real
    fetcher in one way, pinned here: it raises ``OSError`` at once, so a lookup it
    meets ends FAILED ("not determined"), the answer a machine with no network
    gets; and the retry backoffs are zero (as many attempts, no waiting), so a
    test that meets it does not sleep 4.5 s. Returns the URLs asked for.
    """
    from platterpus.adapters import accuraterip_db

    asked: list[str] = []

    def _offline(url: str) -> bytes:
        asked.append(url)
        raise OSError("tests must not reach the internet (tests/conftest.py)")

    monkeypatch.setattr(accuraterip_db, "_default_fetcher", _offline)
    zeros = tuple(0.0 for _ in accuraterip_db.RETRY_BACKOFFS_S)
    monkeypatch.setattr(accuraterip_db, "RETRY_BACKOFFS_S", zeros)
    return asked


@pytest.fixture(autouse=True)
def cover_art_requests(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Record, never send, every Cover Art Archive request made without a fetcher.

    TASKS R350: the disc panel fetches a release's front cover as soon as the
    release loads, so every window test that loads one would otherwise reach the
    internet, on a thread the per-test join then waits for. Autouse for
    `accuraterip_requests`' reason. The stand-in raises ``OSError`` at once, which
    is what a machine with no network meets: the cover reads "could not reach the
    Cover Art Archive". A test that wants a cover passes its own fetcher, or
    replaces `cover_preview.load_from_archive`. Returns the URLs asked for.
    """
    from platterpus.adapters import cover_art, cover_retry

    asked: list[str] = []

    def _offline(url: str, limit_s: float | None = None) -> bytes:
        asked.append(url)
        raise OSError("tests must not reach the internet (tests/conftest.py)")

    monkeypatch.setattr(cover_art, "_default_fetcher", _offline)
    # A rip asks again after a wait (TASKS R425). No test sits through it.
    zeros = tuple(0.0 for _ in cover_retry.WAITS_S)
    monkeypatch.setattr(cover_retry, "WAITS_S", zeros)
    return asked


@pytest.fixture(autouse=True)
def ctdb_metadata_requests(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Record, never send, every CTDB album-details request made without a fetcher.

    TASKS R209: a window whose MusicBrainz lookup finds no release, or whose
    release has no Cover Art Archive cover, asks CTDB for album details on a
    daemon thread, so every window test on those paths would otherwise reach the
    internet. Autouse for `accuraterip_requests`' reason. The stand-in raises
    ``OSError`` at once, as a machine with no network does, and the retry
    backoffs are zero. A test that wants an answer replaces
    `ctdb_metadata.lookup_metadata` or passes a fetcher. Returns the URLs asked for.
    """
    from platterpus.adapters import ctdb_metadata

    asked: list[str] = []

    def _offline(url: str) -> bytes:
        asked.append(url)
        raise OSError("tests must not reach the internet (tests/conftest.py)")

    monkeypatch.setattr(ctdb_metadata, "_default_fetcher", _offline)
    zeros = tuple(0.0 for _ in ctdb_metadata.RETRY_BACKOFFS_S)
    monkeypatch.setattr(ctdb_metadata, "RETRY_BACKOFFS_S", zeros)
    return asked


@pytest.fixture(autouse=True)
def ctdb_submissions(tmp_path, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Refuse, and record, every CTDB submission a test could make (TASKS R43).

    Belt and braces beside the code's own gate (`ctdb/submission_gate.py`, pinned
    closed by `tests/test_ctdb_submit.py`): a test that opens the gate in-process
    to exercise the sender, and passes no poster, still reaches nothing, because
    the default transport here raises ``OSError`` as a machine with no network
    does. And the install's random user ID is made in the test's own folder, never
    in `~/.config/platterpus`. Returns the URLs a submission was refused for.
    """
    from platterpus.adapters import ctdb_submit

    asked: list[str] = []

    def _refuse(url: str, body: bytes, headers: object) -> bytes:
        asked.append(url)
        raise OSError("tests must never send anything to CTDB (tests/conftest.py)")

    monkeypatch.setattr(ctdb_submit, "_default_poster", _refuse)
    monkeypatch.setattr("platterpus.paths.CTDB_USER_ID_PATH", tmp_path / "ctdb_user_id")
    return asked


@pytest.fixture(autouse=True)
def lrclib_requests(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Record, never send, every LRCLIB request made without a fetcher.

    TASKS R352: with Settings' Lyrics on, the post-rip daemon asks LRCLIB about
    every track a rip wrote, so a window test that rips with it on would
    otherwise reach the internet. Autouse for `accuraterip_requests`' reason. The
    stand-in raises ``OSError`` at once, as a machine with no network does, and
    the pause between requests is zero. A test that wants an answer passes a
    fetcher. Returns the URLs asked for.
    """
    from platterpus.adapters import lrclib

    asked: list[str] = []

    def _offline(url: str) -> bytes:
        asked.append(url)
        raise OSError("tests must not reach the internet (tests/conftest.py)")

    monkeypatch.setattr(lrclib, "_default_fetcher", _offline)
    monkeypatch.setattr(lrclib, "DELAY_BETWEEN_REQUESTS_S", 0.0)
    return asked


@pytest.fixture(autouse=True)
def app_release_checks(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Record, never send, every "is a newer Platterpus out?" a window asks.

    TASKS R165: the Run tests screen asks GitHub as it opens, so any test that
    opens it would otherwise reach the internet. Autouse for
    `accuraterip_requests`' reason. The answer is ``None``, what a machine with no
    network gets; a test that wants a release patches the same name after this.
    Returns the channels asked about.
    """
    asked: list[str] = []

    def _offline(channel: str) -> None:
        asked.append(channel)

    monkeypatch.setattr("platterpus.workers.update_worker.latest_release", _offline)
    return asked


@pytest.fixture(autouse=True)
def _no_test_leaves_the_crash_dialog_armed() -> Generator[None, None, None]:
    """No test may leave the PRODUCT's fatal-error excepthook installed.

    **This is the fixture whose absence hung CI for 45 minutes across two runs
    with no diagnosis at all.** `app._install_excepthook` points `sys.excepthook`
    at a handler that opens a **modal** `QMessageBox.exec()`. That is right in
    production and catastrophic in a test run: under the offscreen platform there
    is nobody to click OK, so the first exception that escapes a Qt callback after
    some earlier test leaked the hook parks the whole session inside a nested
    event loop, forever. The suite printed progress dots and then nothing.

    Two things make it worth policing here rather than trusting each test:

    * It is **action at a distance**. The test that leaks the hook passes; the
      test that dies is an unrelated one, minutes later, and which one depends on
      timing — the four CI legs blamed two different files on the same commit
      (`test_ui_drive_setup_dialog.py` on 3.12/3.13/3.14, `test_scroll_guards.py`
      on 3.11). No amount of reading the accused test could find it.
    * It is a **harness-fidelity** failure of the exact shape this project keeps
      re-learning: the harness had live product crash-handling installed, which
      looks safer than plain pytest and is strictly worse, because pytest's own
      hook reports the exception and moves on while this one blocks.

    **Why this RESTORES rather than failing the test that leaked**, which is the
    opposite of what this file does for `os._exit` and for window threads: there,
    the harness was covering for something *production* was supposed to do, and
    tidying up hid a real product bug. Here it is the reverse — leaving that hook
    installed is CORRECT in production, and it is only a hazard inside a test
    session. So restoring it is ordinary hygiene for global interpreter state a
    test dirtied, exactly like `monkeypatch`, and doing it in one place is what
    makes the hazard impossible for tests nobody has written yet. Seven existing
    tests leaked it (four of them the `--run-script` path through `main()`); a
    rule requiring each to remember would have been forgotten by the eighth.

    The PRODUCT half of this defect is fixed separately and does not rely on the
    harness at all: `app._show_fatal_dialog` now refuses to open a second dialog
    while one is up, so the recursion this hook fell into cannot happen to a real
    user either.

    Every hook, because `_install_excepthook` sets `sys.excepthook` AND
    `threading.excepthook` — three of the seven leaks were tests that restored
    only the first and looked correct doing it. A start of the app also sets
    `sys.unraisablehook`, which pytest uses itself, and Qt's message handler, whose
    counts would follow it into the next test (TASKS R462).
    """
    import sys as _sys

    from PySide6.QtCore import qInstallMessageHandler

    from platterpus import qt_messages

    sys_before, thread_before = _sys.excepthook, threading.excepthook
    unraisable_before = _sys.unraisablehook
    try:
        yield
    finally:
        _sys.excepthook, threading.excepthook = sys_before, thread_before
        _sys.unraisablehook = unraisable_before
        qt_messages._seen.clear()
        if qt_messages.installed():
            qInstallMessageHandler(None)
            qt_messages._installed = False


#: Every exception that reached ``sys.excepthook`` and has not yet been charged to
#: a test, formatted when it arrived (thread name first). Filled by
#: :func:`harness_excepthook`, drained by :func:`take_unhandled_exceptions`.
UNHANDLED_EXCEPTIONS: list[str] = []
_UNHANDLED_LOCK: threading.Lock = threading.Lock()


def harness_excepthook(
    exc_type: type[BaseException],
    exc_value: BaseException,
    exc_tb: object,
) -> None:
    """Record an exception nothing caught, then print it as the default hook does.

    **Where a Qt slot's exception goes** (TASKS R107, 2026-11-03). PySide6 does
    not let an exception raised inside a slot propagate: it hands it to
    ``sys.excepthook`` and returns to the event loop — on whatever thread the
    slot ran, a worker's ``QThread`` included (measured with PySide6 6.11.2: a
    queued slot raising on a worker thread called the hook from ``Dummy-1``).
    The default hook prints and nothing else happens, so a fake that asserted
    inside a MusicBrainz fetch printed a traceback into the middle of a passing
    run and the run stayed green. pytest's own ``threadexception`` plugin does
    not see these: it hooks ``threading.excepthook``, which a Qt slot never
    reaches.

    So the harness owns ``sys.excepthook`` for the session and charges what it
    records to a test (:func:`_excepthook_fails_the_test_it_reached`). It still
    prints, through ``sys.__excepthook__``: capture without surfacing is the
    same bug from the reader's side.
    """
    import traceback

    text = f"in thread {threading.current_thread().name!r}:\n" + "".join(
        traceback.format_exception(exc_type, exc_value, exc_tb)  # type: ignore[arg-type]  # a traceback or None, as sys.excepthook is called
    )
    with _UNHANDLED_LOCK:
        UNHANDLED_EXCEPTIONS.append(text)
    import sys as _sys

    _sys.__excepthook__(exc_type, exc_value, exc_tb)  # type: ignore[arg-type]  # same object sys.excepthook was handed


def take_unhandled_exceptions() -> list[str]:
    """Every recorded exception not yet charged to a test, removing them."""
    with _UNHANDLED_LOCK:
        taken = list(UNHANDLED_EXCEPTIONS)
        UNHANDLED_EXCEPTIONS.clear()
    return taken


def fail_on_unhandled_exceptions(taken: list[str]) -> None:
    """``pytest.fail`` naming every exception in ``taken``; nothing when empty."""
    if not taken:
        return
    pytest.fail(
        f"{len(taken)} exception(s) reached sys.excepthook during this test (or "
        "after the previous test's check: a worker that outlived an earlier test "
        "is charged to the next one). In a Qt slot that is an exception PySide "
        "printed and swallowed, so the work the slot was doing never finished. "
        "Usually a fake that was not configured for a call the test triggers "
        "(TASKS R107):\n\n" + "\n".join(taken),
        pytrace=False,
    )


@pytest.fixture(autouse=True)
def _excepthook_fails_the_test_it_reached() -> Generator[None, None, None]:
    """FAIL a test during which an exception reached ``sys.excepthook``.

    See :func:`harness_excepthook` for why. Named to sort before the
    ``_join_leaked_*`` fixtures: pytest orders autouse fixtures of one plugin by
    name (``dir()``), and teardown runs in reverse, so this check runs AFTER they
    have joined the test's leftover threads, and a worker the backstop had to
    join still has its exception charged to the test that started it.

    The hook is re-installed at setup because the crash-dialog fixture restores
    whatever ``sys.excepthook`` was when its test began, and a test that set
    its own and never restored it would otherwise switch this off for the rest
    of the session. Anything recorded before setup (between tests) is charged
    to this test rather than dropped, and the message says it may be earlier.
    """
    import sys as _sys

    _sys.excepthook = harness_excepthook
    yield
    fail_on_unhandled_exceptions(take_unhandled_exceptions())


#: The three round states the app can be in, named for `supply_round_state`.
ROUND_STATES: tuple[str, ...] = ("no-round", "round-open", "round-with-test-pin")


def supply_round_state(monkeypatch: pytest.MonkeyPatch, state: str) -> None:
    """Put `fork_source` into one handshake round state for the rest of a test.

    **Why this exists.** Tests of how the app behaves while a round is open used to
    read the LIVE constants, so they could only run in the state the tree happened
    to be in. A test of the second picker row skipped whenever no round was open,
    and the tests of the test-pin messages skipped in every round that named no
    separate test pin, which is most of them (2026-09-26). A property that holds
    in some rounds is only tested if the test supplies that round.

    * ``"no-round"``: the build under review is the approved pin.
    * ``"round-open"``: a round reviews a build other than the approved pin, with
      no separate test pin.
    * ``"round-with-test-pin"``: as above, plus a test pin nominated for this round
      that is a different program from the reviewed build.

    The two predicates every surface asks are checked afterwards, so a state
    this helper failed to build fails here rather than as a confusing assertion
    further down.
    """
    import dataclasses

    from platterpus.deps import fork_source

    assert state in ROUND_STATES, f"unknown round state {state!r}"
    approved = fork_source.FORK_PIN
    reviewed = approved if state == "no-round" else "abc1234"
    monkeypatch.setattr(fork_source, "PIN_UNDER_REVIEW", reviewed)
    if state == "round-with-test-pin":
        test_pin = "fee1234"
        monkeypatch.setattr(fork_source, "FORK_TEST_PIN", test_pin)
        monkeypatch.setattr(
            fork_source, "FORK_TEST_PIN_ROUND", fork_source.PIN_UNDER_REVIEW_ROUND
        )
        monkeypatch.setattr(
            fork_source, "FORK_TEST_BUILD_TAG", f"{fork_source.FORK_BRANCH}-g{test_pin}"
        )
        monkeypatch.setattr(fork_source, "TEST_PIN_IS_SAME_PROGRAM_AS_REVIEWED", False)
    else:
        # A test pin belongs to one round; one from another round is retired.
        monkeypatch.setattr(
            fork_source, "FORK_TEST_PIN_ROUND", fork_source.PIN_UNDER_REVIEW_ROUND - 1
        )
    # Both targets are rebuilt from the functions production calls once, at
    # import, so their menu lines describe this state rather than the tree's.
    monkeypatch.setattr(
        fork_source,
        "UNDER_REVIEW_TARGET",
        dataclasses.replace(
            fork_source.UNDER_REVIEW_TARGET,
            pin=reviewed,
            why=fork_source.under_review_target_why(),
        ),
    )
    monkeypatch.setattr(
        fork_source,
        "TEST_TARGET",
        dataclasses.replace(
            fork_source.TEST_TARGET,
            pin=fork_source.FORK_TEST_PIN,
            why=fork_source.test_target_why(),
        ),
    )
    assert fork_source.a_round_is_reviewing_a_build() is (state != "no-round"), state
    assert fork_source.rig_installs_the_test_pin() is (
        state == "round-with-test-pin"
    ), state


def drain_mb_queue(window: object, timeout_s: float = 2.0) -> bool:
    """Wait until ``window``'s MusicBrainz thread has run everything queued to it.

    Posts a marker to the worker's thread with ``QTimer.singleShot(0, worker,
    ...)``; posted events are delivered in order, so the marker runs after every
    fetch or lookup queued before it. Returns whether it ran within
    ``timeout_s`` (``True`` too when there is no running MusicBrainz thread, so
    nothing is queued). Read via ``getattr`` like the rest of the teardown, so a
    stand-in window degrades to "nothing to drain".
    """
    from PySide6.QtCore import QObject

    worker = getattr(window, "_mb_worker", None)
    thread = getattr(window, "_mb_thread", None)
    if not isinstance(worker, QObject) or not isinstance(thread, QThread):
        return True
    try:
        if not thread.isRunning():
            return True
        reached = threading.Event()
        # The real singleShot, not `QTimer.singleShot`: the test whose teardown
        # this is may have patched that, and its patch is still in place here.
        _REAL_SINGLE_SHOT(0, worker, reached.set)
    except RuntimeError:
        return True  # the C++ objects are already gone: nothing can be queued
    return reached.wait(timeout_s)


def poll_the_tray(window: object) -> None:
    """One media poll of ``window``, to its end: the question, its thread, and the
    answer's queued signal (TASKS R428)."""
    window._poll_disc_media()  # type: ignore[attr-defined]  # a MainWindow
    settle_the_tray(window)


def settle_the_tray(window: object) -> None:
    """Let every tray question that is out land, in the window, now."""
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QApplication

    reader = window._tray_reader  # type: ignore[attr-defined]  # a MainWindow
    for thread in reader.threads():
        thread.join(5.0)
        assert not thread.is_alive(), "a tray question never came back"
    # Only the window's own queued calls: a test that counts what a poll does
    # must not also run timers and repaints it did not ask for.
    QApplication.sendPostedEvents(window, QEvent.Type.MetaCall)  # type: ignore[arg-type]  # a MainWindow


def stop_window_threads(window: object) -> None:
    """Join every QThread a MainWindow owns, before it is destroyed.

    **Destroying a QWidget while a QThread it owns is still running aborts the
    process** — a mid-run SIGSEGV during a later test's garbage collection, with
    a traceback pointing at whatever innocent test happened to trigger the GC.
    That is exactly what happened on 2026-07-28: a new test file grew its own
    window fixture that called `deleteLater()` without joining anything, every
    window it made left `_mb_thread` running, and CI segfaulted inside
    `test_ui_auto_center.py` — a file that had nothing to do with it.

    So the joins live here, in one place, and every window fixture calls this.
    A second copy of this logic is a second chance to forget a thread.

    `quit()` is delivered to each thread's own event loop directly (not via a
    queued `finished` → `quit`), so it works even when the test never pumped the
    GUI event loop. Read via `getattr` so a window that never created a given
    thread — or a future one that renames it — degrades to "nothing to join"
    rather than raising during teardown.

    **The daemon threads are joined too, and that is the important half.** An
    earlier version of this helper said they could be left alone because they
    "die with the process and guard their emits". That was wrong in the way that
    mattered: a daemon `threading.Thread` still running when the cyclic garbage
    collector fires *on that thread* — mid-`rglob` in `checksums.py`, in the
    observed case — walks Qt wrappers whose C++ objects the GUI thread is busy
    destroying. The crash lands wherever the collection happened to start, which
    is why it looked like a bug in whichever innocent test triggered it. Guarding
    the *emit* is not enough; the thread must not still be alive.

    Both loops read via `getattr`, so a window that never created a given thread
    — or a future one that renames it — degrades to "nothing to join" rather than
    raising during teardown. Waits are bounded: a wedged worker should slow a
    test down, not hang the suite.
    """
    # THE MUSICBRAINZ QUEUE RUNS TO THE END FIRST (TASKS R107). A test that makes
    # the window pick a release queues `fetch_release` onto `_mb_thread`, and
    # whether that fetch ran before the `quit()` below was a race: usually it did,
    # sometimes `quit()` won and it never ran. So a fake that asserted inside the
    # fetch printed a traceback on some runs and nothing on others. Waiting here
    # for a marker queued BEHIND every fetch the test caused makes the fetch run,
    # every time, inside this test's teardown, where
    # `_excepthook_fails_the_test_it_reached` charges its exception to this test.
    # Bounded: a fake that blocks costs two seconds, not the suite.
    drain_mb_queue(window)

    # Qt worker threads. `quit()` is delivered to each thread's own event loop
    # directly (not via a queued `finished` → `quit`), so it works even when the
    # test never pumped the GUI event loop. EVERY QThread slot
    # `main_window_shared.MainWindowShared` declares, plus `_mb_thread` — the first
    # version of this helper listed four and its docstring already claimed to be
    # the one place a thread could not be forgotten. Three were forgotten on day
    # one, and `_ripper_update_thread` was forgotten later (added 2026-10-19);
    # `tests/test_harness_fidelity.py` now derives the list it checks this against.
    for name in (
        "_mb_thread",
        "_ripper_update_thread",
        "_dep_check_thread",
        "_disc_info_thread",
        "_drive_list_thread",
        "_rip_thread",
        "_update_thread",
        "_install_thread",
        "_ctdb_repair_thread",
    ):
        thread = getattr(window, name, None)
        # Duck-typed on purpose: many tests put a stand-in (a SimpleNamespace, a
        # `_FakeThread`, a bare object) in these slots, and teardown must not
        # care. Anything without the QThread interface has nothing to join.
        if thread is None or not callable(getattr(thread, "isRunning", None)):
            continue
        try:
            if thread.isRunning():
                thread.quit()
                thread.wait(2000)
        except RuntimeError:
            continue  # the C++ QThread is already gone — nothing to join

    # Plain daemon threads. These have no event loop to quit, so all we can do is
    # wait for them; every one of them is a bounded piece of post-rip work
    # (hashing, verifying, transcoding, moving) that finishes on its own.
    for name in (
        "_post_rip_thread",
        "_ctdb_thread",
        "_flac_verify_thread",
        "_derived_verify_thread",
        "_checksums_thread",
        "_comparison_thread",
        "_kernel_link_thread",
        "_library_move_thread",
        "_eject_thread",
        "_drive_look_thread",
        "_force_stop_thread",
        "_cover_thread",
        "_tag_view_thread",
        "_ctdb_meta_thread",
        "_ctdb_cover_thread",
        "_cover_again_look_thread",
    ):
        worker = getattr(window, name, None)
        if worker is None or not callable(getattr(worker, "is_alive", None)):
            continue  # a stand-in, or never started
        try:
            if worker.is_alive():
                worker.join(5.0)
        except RuntimeError:
            continue

    # The questions about the tray that are still out (TASKS R428), the same way.
    reader = getattr(window, "_tray_reader", None)
    if reader is not None:
        for asking in reader.threads():
            asking.join(5.0)

    # EXIT WORK a close handed over (`exit_work`, 2026-09-30): stopping the ripper
    # after a quit mid-rip runs on a helper thread that `app.main` joins before
    # the process exits. Joined here for the same reason, and for the daemon
    # threads' reason above: the helper holds the rip worker. This is the join
    # production does, not one the product lacks.
    from platterpus import exit_work

    exit_work.wait()

    # THE WINDOW MUST BE INERT once this returns, and joining its threads does not
    # make it so. It outlives this call: `deleteLater()` waits for an event loop,
    # so the object lingers into later tests, and every later test that pumps
    # events runs whatever the window still has scheduled. Measured 2026-09-27,
    # one full run: 132 report writes from a torn-down window inside a later test,
    # which restarted the report writer there and charged three tests that write
    # no report with a leaked `platterpus-report-writer`. Two routes, both closed:
    #
    #   * its TIMERS (57 of the 132) — `_evidence_bundle_timer` (40) and the
    #     750 ms `_rip_report_timer` (17), which `closeEvent` stops and this
    #     helper did not;
    #   * results ALREADY QUEUED to it (75 of the 132) — a daemon joined above had
    #     emitted, say, `checksums_done` (40) before it ended, and that queued
    #     call waited in the event queue for the next test to deliver it.
    #
    # And a third, which is why signals are blocked FIRST: a worker this helper
    # does not know about can emit AFTER the drain. The evidence-bundle daemon is
    # not stored on the window, so only the per-test backstop joins it, and that
    # autouse fixture tears down after this one. Its late `evidence_bundle_done`
    # reached a later test's `pump()` and hung CI once (`main` at `65b20f0`,
    # `test (py3.12)`: `_on_evidence_bundle_done` inside
    # `test_install_one_mode_records_failures`; see TASKS.md). With the window's
    # signals blocked, an emit from any thread is a no-op (Qt still sends
    # `destroyed`).
    #
    # Production cannot do any of these: after `closeEvent` the application
    # exits, so nothing the window scheduled or was sent ever runs. Refusing new
    # emits, stopping every child timer and dropping the events already posted
    # to it is that, and not a clean-up the product lacks. (Stand-ins that are
    # not QObjects are skipped.)
    from PySide6.QtCore import QCoreApplication, QObject, QTimer

    if isinstance(window, QObject):
        try:
            window.blockSignals(True)
            for timer in window.findChildren(QTimer):
                timer.stop()
            QCoreApplication.removePostedEvents(window)
        except RuntimeError:
            pass  # the C++ window is already gone, and everything it owned

    # The rip-report writer is one daemon thread for the whole process. The
    # window's `closeEvent` stops it (`_flush_rip_report(wait=True)` →
    # `report_writer.writer().stop()`); a fixture that tears down without closing
    # skipped that, so the writer outlived the test and the leak backstop below
    # waited its full 5 s on every such test and then warned (2026-09-26: seven
    # tests, 35 s, most of the suite's warnings). Stopping it here is the
    # teardown the window itself performs, not a tidy-up production lacks. It is
    # stopped LAST, after the window can no longer submit to it.
    from platterpus import report_writer

    if report_writer._WRITER is not None:
        report_writer._WRITER.stop()


def destroy_window(window: QWidget) -> None:
    """Stop a window's threads and destroy it NOW, not at some later test.

    ``deleteLater()`` alone does not: outside a running event loop Qt keeps the
    request until something runs one, and ``processEvents()`` does not count. So
    the window stays alive, hidden, through later tests, and one that asks Qt for
    "the main window" can be handed it. That was TASKS R187: the smoke test
    closed the window `test_accessibility_standards` had left, and the window it
    had really opened stayed on screen.
    """
    from PySide6.QtCore import QCoreApplication, QEvent

    stop_window_threads(window)
    window.hide()
    window.deleteLater()
    QCoreApplication.sendPostedEvents(window, QEvent.Type.DeferredDelete)


def window_menus(window: object) -> list[tuple[str, object]]:
    """Every menu a person can open in ``window``, as ``(where, QMenu)`` pairs.

    Each menu-bar menu, every submenu beneath it at any depth, and — for a
    window holding a disc panel — the album's right-click menu, once for each
    value label and once for the panel around them. Each pair is the group its
    Alt-letters must be unique in: a letter only has to be unique among the
    items of the menu that is open, so a submenu is its own group and so is a
    context menu.

    **ONE walker, shared by both rules that need it** — the mnemonic rule
    (`tests/test_ui_conformance.py`) and the character-key shortcut rule
    (`tests/test_accessibility_standards.py`) — so the two cannot disagree about
    which menus exist. Before 2026-09-27 the mnemonic rule read one level of the
    menu bar only, which was complete until Tools gained an Advanced submenu.

    The album menus are BUILT here, because they are made on right-click and
    there is nothing to find before then. The caller must ``deleteLater()`` the
    menus whose ``where`` starts with ``"album menu"``; the others belong to the
    window.
    """
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QLabel, QMainWindow

    from platterpus.ui.disc_info_panel import DiscInfoPanel

    found: list[tuple[str, object]] = []

    def walk(where: str, menu: object) -> None:
        found.append((where, menu))
        for action in menu.actions():  # type: ignore[attr-defined]  # a QMenu
            if action.menu() is not None:
                walk(f"{where} → {action.text()!r}", action.menu())

    if isinstance(window, QMainWindow):
        for action in window.menuBar().actions():
            if action.menu() is not None:
                walk(f"menu {action.text()!r}", action.menu())
    for panel in window.findChildren(DiscInfoPanel):  # type: ignore[attr-defined]  # a QWidget
        found.append(("album menu (panel)", panel.album_menu()))
        for label in panel.findChildren(QLabel):
            if label.contextMenuPolicy() == Qt.ContextMenuPolicy.CustomContextMenu:
                where = f"album menu ({label.accessibleName() or label.text()!r})"
                found.append((where, panel.album_menu(label)))
    return found


# Hold the QApplication in a module global so it is NEVER garbage-collected —
# if Python GCs it at session end, its Qt teardown can SIGABRT (see the
# session-finish hard-exit above). Pinned here, it survives until os._exit.
_HELD_APP: object | None = None


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    """Return the single QApplication instance for the test session.

    (The interpreter-shutdown SIGABRT this app can trigger during global Qt
    teardown is defused by pinning it in `_HELD_APP` + the `pytest_unconfigure`
    hard-exit above, not by tearing it down here.)
    """
    global _HELD_APP
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    _HELD_APP = app  # pin: never let it be collected
    return app  # type: ignore[return-value]


@pytest.fixture
def process_until(qapp: QApplication):
    """Canonical bounded event-loop pump for worker-thread / queued-signal flows.

    We don't use pytest-qt, so this is how a test drives a flow that does work on
    a worker thread (a dialog's install loop, a window's rip/probe) and reports
    back via queued signals: pump the GUI event loop until a predicate holds (or
    a timeout), delivering those queued slots on the GUI thread. It is always
    BOUNDED — never a bare ``while True``.

    Returns ``pump(predicate, timeout=5.0, step=0.005) -> bool`` (the predicate's
    final value). Use it instead of ``QThread.wait()`` on the GUI thread: a bare
    ``wait()`` blocks the loop, so a queued ``finished``/``quit`` can never be
    delivered — a deadlock (see docs/testing.md and architecture.md §3.2).

    While pumping, the cyclic garbage collector is paused (see below). This is
    the window where a worker thread is churning Qt objects concurrently with the
    GUI thread; a cyclic-GC pass that fires on *any* thread here can finalize a
    QObject off the Qt thread and SIGSEGV the interpreter mid-run under the
    headless ``offscreen`` platform (a real, intermittent CI abort, exit 139 —
    seen in both the e2e rip test and the pending-installs dialog test, hopping
    between Python cells run to run). The ``os._exit`` shutdown hook can't help (a
    mid-run crash never reaches session finish). Pausing only for the pump keeps
    it surgical: refcount freeing still runs throughout, and cyclic collection
    resumes the moment the pump returns, so memory stays bounded. Reentrant/
    nesting-safe: it only re-enables GC if it was enabled on entry.
    """
    import gc
    import time

    def pump(predicate, timeout: float = 5.0, step: float = 0.005) -> bool:
        gc_was_enabled = gc.isenabled()
        gc.disable()
        try:
            deadline = time.monotonic() + timeout
            while not predicate() and time.monotonic() < deadline:
                qapp.processEvents()
                qapp.sendPostedEvents()  # flush queued cross-thread signals too
                time.sleep(step)
            return predicate()
        finally:
            if gc_was_enabled:
                gc.enable()

    return pump


def _qthread_has_stopped(thread: QThread) -> bool:
    """Has this thread stopped? A thread Qt has already destroyed has, certainly.

    Every worker thread here is wired `finished → deleteLater`
    (`start_worker_thread`, and the dialogs that wire it by hand), so the moment a
    thread stops, Qt may destroy its C++ object inside the very pump that is
    waiting for it to stop. Asking a destroyed thread `isRunning()` raises
    `RuntimeError: Internal C++ object … already deleted` — which turned a thread
    that had stopped exactly as intended into a test failure. Seen 2026-09-26 on
    the pending-installs teardown test under `-n auto`, where load widens the gap
    between `finished` and the predicate's next read; it passed alone nine times
    out of nine. The product's own reader treats the error the same way
    (`workers._prune_finished_abandoned_threads`).
    """
    try:
        return not thread.isRunning()
    except RuntimeError:
        # Destroyed by the queued `deleteLater`: nothing is left running.
        return True


@pytest.fixture
def thread_has_stopped():
    """The `_qthread_has_stopped` predicate, for `process_until(lambda: …)`.

    Use it instead of `not thread.isRunning()` whenever the thread is wired to
    delete itself on finish, which is every worker thread in this codebase.
    """
    return _qthread_has_stopped


@pytest.fixture(autouse=True)
def _no_test_leaves_the_dialog_filter_installed() -> Generator[None, None, None]:
    """No test may leave `app.main`'s app-wide dialog filter on the shared app.

    `app.main` installs a `DialogCenterFilter` on the `QApplication` for the life
    of the process, which is right in production: one process, one `main`. A test
    that runs `main` in-process (`test_app_smoke`) left it installed on the one
    `QApplication` the whole worker shares, and since 2026-10-05 the filter also
    FITS every message box when it is shown. So the next test in that worker that
    showed a box and then fitted it itself found the box already fitted for the
    real screen: `test_ui_message_box_fit` failed on whichever CI leg put it after
    the smoke test (Python 3.13 on PR #286), and passed everywhere else.

    Restored, not failed, for the reason the crash-dialog fixture above gives:
    installing the filter is correct in production and a hazard only inside a
    shared test session, so removing it here is hygiene for state a test dirtied,
    in one place, for tests nobody has written yet.
    """
    yield
    app = QApplication.instance()
    if app is None:
        return
    from platterpus.ui.dialogs.auto_center import DialogCenterFilter

    for leaked in app.findChildren(DialogCenterFilter):
        app.removeEventFilter(leaked)
        leaked.setParent(None)
        leaked.deleteLater()


def forget_config_resets() -> list[str]:
    """Clear the "some settings were reset" list; return the fields it named.

    The list itself, not ``take_load_resets()``: several tests replace that
    function, and their replacement may still be in place when this runs.
    """
    from platterpus import config as config_module

    fields = [reset.field for reset in config_module._LOAD_RESETS]
    config_module._LOAD_RESETS.clear()
    return fields


@pytest.fixture(autouse=True)
def _no_test_leaves_config_resets_pending() -> Generator[None, None, None]:
    """No test may leave a notice about ITS settings for the next test's window.

    ``config.load`` records each setting it had to reset in a list the whole
    process shares, and the main window shows that list once, when it starts. In
    the app that is right: one process loads one config and opens one window. In
    a shared test process, a test that loads a deliberately bad config and reads
    nothing leaves its list for whichever later test first opens a window and
    lets its start-up timer run. That window then shows *"Some settings were
    reset"*, about a config it never loaded.

    That was TASKS R406 (2026-12-21): `test_first_run_setup_answer`'s Yes test
    asserts that no box followed the answer, and failed only when the test before
    it on the same worker was one like
    `test_load_resets_a_traversal_template_from_a_hand_edited_config`.

    Cleared, not failed, for the dialog filter's reason above: recording the
    reset is correct in production and a hazard only inside a shared process.
    """
    yield
    forget_config_resets()


def put_away_leftover_dialogs() -> list[str]:
    """Hide every dialog a test left on screen, or armed to put itself there.

    Returns one description per dialog it had to put away (empty when the test
    was clean). Split out of the fixture below so a test can call it.

    Two shapes, both of which `uiscript.runner._active_dialog()` reads as "a
    dialog is waiting for an answer" in whichever LATER test happens to ask:

    * **On screen.** A top-level `QDialog` still visible after the test. Two
      causes seen: `deleteLater()` without `close()` (a deferred delete posted
      outside an event loop is not run by `processEvents()`, so the window stays
      up until some later test happens to run a nested `exec()` loop), and
      `close()` on a `QMessageBox` with no escape button, which Qt refuses.
    * **A main window on screen.** A top-level `QMainWindow` still visible. It is
      not a dialog, so `_active_dialog()` does not see it, but every check that
      reads the visible labels does: on 2026-11-02 `tests/test_hold_for_user.py`
      showed the real window and released it with `deleteLater()` alone, and a
      later `callout` test on the same worker read its "2 matches found — pick
      one" and failed `main`'s CI after #420 and PR #421's.
    * **Armed.** A `QProgressDialog` that is hidden but whose force-show timer is
      running. Qt starts that timer in the CONSTRUCTOR, for `minimumDuration`
      (4 s by default), so a progress dialog that is built and never shown or
      closed shows ITSELF the first time any later test pumps events past that
      mark, untitled and active. That is the 2026-10-20 CI failure on PR #369:
      `test_a_plain_dialog_is_only_ever_made_smaller` built one and only
      `deleteLater()`'d it, and `rip` in
      `test_expect_rip_complete_refuses_to_grade_a_rip_that_never_started`
      refused to start behind *"a dialog is waiting for an answer: ''"*. Only
      `QProgressDialog` is checked for this: it is the one stock dialog that
      shows itself, and "any hidden dialog with a timer" would also catch
      ordinary timers (a copy button's label reset) that show nothing.

    Hidden with `hide()`, not `close()`, because `close()` runs `reject()` and
    its `finished` signal into product slots on a window that may be half torn
    down. A progress dialog is `reset()` first, which is what stops its timer.
    """
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QDialog, QMainWindow, QProgressDialog

    if QApplication.instance() is None:
        return []
    found: list[str] = []
    for widget in QApplication.topLevelWidgets():
        try:
            if not isinstance(widget, (QDialog, QMainWindow)):
                continue
            visible = widget.isVisible()
            armed = isinstance(widget, QProgressDialog) and any(
                timer.isActive() for timer in widget.findChildren(QTimer)
            )
            if not (visible or armed):
                continue
            found.append(
                f"{type(widget).__name__} {widget.windowTitle()!r} "
                f"({'on screen' if visible else 'armed to show itself'})"
            )
            if isinstance(widget, QProgressDialog):
                widget.reset()
            widget.hide()
            widget.deleteLater()
        except RuntimeError:
            continue  # its C++ side is already gone: nothing left to show
    return found


@pytest.fixture(autouse=True)
def _windows_present_normally_after_each_test() -> Generator[None, None, None]:
    """Put the quiet-presentation switch back after every test (TASKS R195).

    ``ScriptRunner.start`` turns it on for the run's length and every way a run
    ends turns it back off, but a test that starts a run and never ends it (a
    stand-in window, a run left mid-wait) leaves it on, and every later test on
    that xdist worker then sees ``bring_to_front`` do nothing. Found on
    2026-11-25: `test_the_setup_wizard_cannot_be_opened_on_top_of_itself` passed
    alone and failed in the full suite because its wizard was never raised.
    """
    yield
    from platterpus.ui.dialogs import quiet_presentation

    quiet_presentation.present_quietly(False)


@pytest.fixture(autouse=True)
def _no_test_leaves_a_dialog_behind() -> Generator[None, None, None]:
    """FAIL the test that leaves a dialog up, not the later test it ambushes.

    A dialog left behind is action at a distance, like the crash-dialog hook
    above: the test that leaked it passes, and a test minutes later on the same
    xdist worker fails, with no way to tell which earlier test was responsible.
    Every `rip` step refuses to press Start behind an open dialog, so the victims
    are the script-runner tests, and the culprit can be in any file. Found from
    the victim's side twice before this fixture existed: the screenshot test's
    "another window", still visible at the start of 112 later tests (2026-09-26,
    `tests/test_uiscript_rip_verbs.py`), and the progress dialog above
    (2026-10-20).

    **Why this FAILS rather than only tidying up.** Tidying silently would be a
    harness kinder than the product: a dialog that stays up is a real defect in
    whatever left it, and a fixture that quietly put it away would hide that,
    which is the class `tests/test_harness_fidelity.py` exists for. So it puts
    the dialog away (so the leak cannot spread to the next test) AND fails the
    test that left it, naming the dialog.
    """
    yield
    leftovers = put_away_leftover_dialogs()
    if leftovers:
        pytest.fail(
            "this test left a dialog or main window on screen, which every "
            "later `rip` step on this worker would refuse to start behind ('a "
            "dialog is waiting for an answer'), and every visible-label check "
            "would read:\n  "
            + "\n  ".join(leftovers)
            + "\nClose it before the test ends: `close()` then `deleteLater()`. "
            "`deleteLater()` alone leaves it on screen; a QMessageBox with no "
            "escape button (no Cancel/RejectRole) REFUSES `close()`, so use "
            "`done(0)`; and a QProgressDialog that is never shown or closed "
            "shows itself after minimumDuration. A shown QMainWindow needs "
            "`hide()` before `deleteLater()`.",
            pytrace=False,
        )


@pytest.fixture(autouse=True)
def _cyclic_gc_paused_during_each_test():
    """Run each test with the cyclic collector off; collect between tests.

    **This is the fix for the suite's long-standing intermittent SIGSEGV**, and
    it generalises a guard the codebase had already reached for twice locally —
    `process_until` pauses the collector around its pump, and the end-to-end rip
    fixture pauses it for a whole test. Both did so for the same reason, written
    in `process_until`'s own docstring: a cyclic-GC pass that fires *on a worker
    thread* while that worker is churning Qt objects, under the headless
    `offscreen` platform, is an observed hard crash.

    The trouble with doing it locally is that the hazard is not local. Platterpus
    runs its post-rip work — hashing, verification, transcoding, the library move
    — on daemon threads, and a collection can begin on *any* thread that trips
    the allocation threshold, at *any* moment. Whichever thread happens to be
    inside the collector when the GUI thread destroys a widget is the one that
    dies, which is why the crash always surfaced in an unrelated file (a
    `gc.collect()` in a dialog test; a `pathlib.rglob` in a checksums worker).

    So: reference counting still runs normally and still frees the overwhelming
    majority of objects the instant they go out of scope. Only *cycle* detection
    is deferred, to a single deterministic point per test — on the main thread,
    **after** the two join fixtures below have stopped every worker, which is the
    one moment when no other thread can be inside the collector.

    Declared FIRST on purpose. Autouse fixtures tear down in reverse setup order,
    so being first here makes this teardown run LAST — after
    `_join_leaked_qthreads` and `_join_leaked_worker_threads` have done their
    work. Move it and the collect happens while workers are still alive, which is
    the bug.

    `tests/test_qt_teardown_fitness.py` is the detector that proves this holds:
    it forces a full collection and asserts no worker survived. Baseline before
    this fixture: 3 crashes in 3 runs. After: 10 clean randomized runs.
    """
    import gc

    was_enabled = gc.isenabled()
    gc.disable()
    try:
        yield
    finally:
        if was_enabled:
            gc.enable()
        # A full `gc.collect()` here would be correct but costs more than it is
        # worth: at ~2,000 tests it more than doubled the suite's runtime.
        # Generation 0 is the cheap one — it reclaims the short-lived cycles a
        # single test creates, which is nearly all of them — and it runs HERE, on
        # the main thread, after the join fixtures below have stopped every
        # worker. The full, all-generations sweep happens once, in
        # `tests/test_qt_teardown_fitness.py`, which is also the detector.
        gc.collect(0)


@pytest.fixture(autouse=True)
def _programs_may_start_again() -> None:
    """A test closes its window, and that ends every later after-rip program.

    In the app nothing comes after a close; here the next test does."""
    after_rip_programs.begin_again()


@pytest.fixture(autouse=True)
def _isolate_drive_profiles(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the drive-profile ledger out of the real user config dir.

    `DriveProfileStore` resolves its path live from `platterpus.paths`, so
    redirecting that constant to a per-test temp file means any window code that
    records a drive fact (the recorder calls `save()`) writes to the sandbox,
    never `~/.config/platterpus/drive_profiles.json`. Mirrors how the suite
    injects `save_config` to avoid touching the real config.toml.
    """
    monkeypatch.setattr(
        "platterpus.paths.DRIVE_PROFILES_PATH", tmp_path / "drive_profiles.json"
    )


@pytest.fixture(autouse=True)
def _join_leaked_qthreads(monkeypatch: pytest.MonkeyPatch):
    """Join any `QThread` a test started but didn't drive to completion.

    Destroying a running `QThread` aborts the whole process (Qt). A test that
    triggers a worker (a dialog's install loop, a window's rip/probe) but returns
    before the thread finishes leaves it running; when the test's widgets are
    GC'd, the child thread is destroyed mid-run → a hard `SIGABRT` that takes
    down the *whole suite*, not just that test. This bit the dependency-install
    work: a stub that returned before the worker finished crashed the run.

    We track every `QThread.start()` during the test, then at teardown — which
    runs BEFORE the test's locals (and their threads) are GC'd — quit + bounded-
    wait any that are still running. A thread that stops when asked is warned
    (a slip: the test returned before driving its worker home); a thread STILL
    running 3 s after `quit()` fails the test (TASKS R107, 2026-11-03), because
    it has outlived the test and the abort it risks lands in a later one. The real fix in the test is to
    drive the worker to completion (see `docs/testing.md` — bounded
    `processEvents` pump); this is the backstop that keeps a slip from aborting
    everyone else's tests.
    """
    import warnings

    from PySide6.QtCore import QThread

    started: list[QThread] = []
    original_start = QThread.start

    def tracking_start(self: QThread, *args: object, **kwargs: object) -> None:
        started.append(self)
        return original_start(self, *args, **kwargs)

    monkeypatch.setattr(QThread, "start", tracking_start)
    yield

    leaked = 0
    names: list[str] = []
    unstoppable: list[str] = []
    for thread in started:
        try:
            if not thread.isRunning():
                continue
            # Named, because "1 QThread was still running" does not say which
            # worker a test forgot to drive (2026-09-27: fourteen tests warned
            # and the message could not tell them apart).
            names.append(thread.objectName() or type(thread).__name__)
        except RuntimeError:
            continue  # underlying C++ QThread already deleted — nothing to do
        leaked += 1
        try:
            # quit() acts on the WORKER thread's own event loop, so it doesn't
            # need the GUI thread to pump — and we deliberately do NOT pump
            # processEvents() here: doing so can fire a stale QTimer.singleShot
            # left by a half-destroyed window and segfault (the very hazard the
            # message-box fixture guards). requestInterruption() nudges any
            # cooperative loop; wait() is bounded.
            thread.requestInterruption()
            thread.quit()
            if not thread.wait(3000):
                unstoppable.append(names[-1])
        except RuntimeError:
            pass
    if unstoppable:
        # A thread still running 3 s after `quit()` OUTLIVES its test, and the
        # next test's garbage collection is where the abort lands (TASKS R107).
        # Failed, not warned: the warning below covers a thread that stopped the
        # moment it was asked, which is a slip; this is a worker nothing could
        # stop. No run of the whole suite produced one (2026-11-03, -n 4).
        pytest.fail(
            f"{len(unstoppable)} QThread(s) were still running 3 s after the test "
            f"ended and quit() was called: {', '.join(unstoppable)}. Give the "
            "worker a cancel() and stop it in the test, or drive it to completion.",
            pytrace=False,
        )
    if leaked:
        warnings.warn(
            f"{leaked} QThread(s) were still running at test teardown and were "
            f"joined to avoid a destroyed-while-running abort: {', '.join(names)}. "
            "Drive workers to completion in the test (bounded processEvents "
            "pump) — see docs/testing.md.",
            stacklevel=2,
        )


@pytest.fixture(autouse=True)
def _join_leaked_worker_threads():
    """Join any plain `threading.Thread` a test started but didn't wait for.

    The sibling fixture above does this for `QThread`. This one covers the other
    half, and it is the half that was actually crashing the suite.

    Platterpus runs its post-rip work — hashing, FLAC verification, transcoding,
    CTDB lookup, the library move — on **daemon** `threading.Thread`s. Daemon
    means "don't hold up interpreter exit", not "safe to abandon": a daemon
    thread that is still running when the cyclic garbage collector fires *on it*
    will walk the object graph from inside itself, and the objects it walks
    include Qt wrappers the GUI thread may be tearing down. The observed crash
    was exactly that shape — a segfault inside `pathlib._scandir`, on a
    `checksums.py` worker, during a collection.

    Only threads started **during the test** are tracked, and only ones that are
    still alive at teardown are waited on, so the normal case costs nothing. The
    wait is bounded, and a thread still alive after it FAILS the test (warned
    until 2026-11-03, TASKS R107): five seconds past the end of its test, a
    worker has outlived it, and the abort it risks lands in someone else's test.

    Note the deliberate absence of `processEvents()` here — same reason the
    QThread backstop avoids it. Pumping can fire a stale `QTimer.singleShot` left
    by a half-destroyed window, which is its own crash.
    """
    import threading

    started: list[threading.Thread] = []
    original_start = threading.Thread.start

    def tracking_start(self: threading.Thread) -> None:
        started.append(self)
        return original_start(self)

    threading.Thread.start = tracking_start  # type: ignore[method-assign]
    try:
        yield
    finally:
        threading.Thread.start = original_start  # type: ignore[method-assign]

    fail_on_stubborn_threads(join_or_name_stubborn(started, timeout_s=5.0))


def join_or_name_stubborn(
    started: list[threading.Thread], timeout_s: float
) -> list[str]:
    """Join each live thread in ``started`` for up to ``timeout_s``; name the rest.

    The calling thread is skipped. Split out of `_join_leaked_worker_threads` so
    the harness test can run it with a short bound.
    """
    current = threading.current_thread()
    stubborn: list[str] = []
    for worker in started:
        if worker is current or not worker.is_alive():
            continue
        worker.join(timeout_s)
        if worker.is_alive():
            stubborn.append(worker.name)
    return stubborn


def fail_on_stubborn_threads(stubborn: list[str]) -> None:
    """``pytest.fail`` naming threads that outlived their test; nothing if none.

    FAILED since 2026-11-03 (TASKS R107), where it used to warn: a thread still
    alive 5 s after its test ended outlives it, and a live thread during a later
    garbage collection is the suite's recorded abort. No run of the whole suite
    produced one that day (`-n 4`), so this fails only a test that genuinely
    leaves a worker behind.
    """
    if not stubborn:
        return
    pytest.fail(
        f"{len(stubborn)} worker thread(s) were still running 5s after the "
        f"test ended and could not be joined: {', '.join(stubborn)}. A live "
        "thread during a later garbage collection can abort the process — "
        "drive the worker to completion in the test (see docs/testing.md).",
        pytrace=False,
    )


@pytest.fixture(autouse=True)
def _root_logging_handlers_restored() -> Generator[None, None, None]:
    """Remove the root-logger handlers a test added, so none outlives its stream.

    `logging_setup.configure_logging` attaches a `StreamHandler` to whatever
    `sys.stderr` is at that moment. Called from a test (anything that runs
    `app.main()`), that is pytest's capture file for the test, which is closed
    when the test ends. The handler stayed on the root logger, and the next test
    whose thread logged got *"--- Logging error --- I/O operation on closed
    file"*: order-dependent, so seen first when the suite ran in parallel
    (2026-09-26). Production configures logging once, for a stream that lives as
    long as the process, so this removes nothing it keeps.

    pytest's own capture handlers are left alone: it adds and removes them around
    each test phase itself.
    """
    import logging

    root = logging.getLogger()
    before = list(root.handlers)
    level = root.level
    yield
    drop_root_handlers_added_since(before)
    root.setLevel(level)


def drop_root_handlers_added_since(before: list[object]) -> list[object]:
    """Remove and close every root handler not in ``before``, except pytest's own.

    Returns what it removed. Split out of the fixture above so a test can call it.
    """
    import logging

    root = logging.getLogger()
    dropped: list[object] = []
    for handler in list(root.handlers):
        if handler in before or type(handler).__module__.startswith("_pytest"):
            continue
        root.removeHandler(handler)
        handler.close()
        dropped.append(handler)
    return dropped


@pytest.fixture(autouse=True)
def _non_blocking_message_boxes(monkeypatch: pytest.MonkeyPatch) -> None:
    """Give `QMessageBox`'s static helpers safe, non-blocking defaults.

    A modal `QMessageBox.question/.information/...` calls `.exec()`, which
    **blocks forever** under the headless `offscreen` platform (no user to
    click). That's a real hazard whenever a test pumps the event loop
    (`processEvents()`): a *stale* `QTimer.singleShot` left by an earlier
    test's window — e.g. the first-run `_maybe_offer_host_setup` offer — can
    fire and hang the whole suite (a hard abort).

    So we default them to a harmless answer for every test: `question` →
    `No` (decline), the notice boxes → `Ok`. Tests that assert specific
    dialog behaviour monkeypatch the relevant method themselves; that
    per-test patch is applied after this autouse one and wins.

    **The product no longer calls the static helpers.** Every stock box goes
    through `platterpus.ui.message_boxes` (so its text can be pinned to
    PlainText, which a static helper cannot do), and that module builds a real
    `QMessageBox` and `exec()`s it — the same forever-block. Its four functions
    get the same answers here, patched on the module because call sites look
    them up there at call time (`message_boxes.warning(...)`). A test that
    asserts on a box patches `platterpus.ui.message_boxes.<fn>`; patching the
    static would now capture nothing and let the default below answer instead.
    The static patches stay as a backstop for anything that still reaches them.
    """
    monkeypatch.setattr(
        QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.No
    )
    monkeypatch.setattr(
        message_boxes, "question", lambda *a, **k: QMessageBox.StandardButton.No
    )
    for method in ("information", "warning", "critical"):
        monkeypatch.setattr(
            QMessageBox, method, lambda *a, **k: QMessageBox.StandardButton.Ok
        )
        monkeypatch.setattr(
            message_boxes, method, lambda *a, **k: QMessageBox.StandardButton.Ok
        )


#: How long a test may sit in a dialog's modal ``exec()`` before the harness
#: closes the dialog and fails the test. A dialog a test drives on purpose closes
#: itself in well under a second (the longest, the unattended fatal dialog, is
#: patched to 0.4 s); nothing a test legitimately waits for is anywhere near this.
MODAL_WATCHDOG_S: float = 20.0


class ModalWatchdog:
    """Closes a modal dialog nobody answers, and remembers that it had to.

    ``QDialog.exec()`` runs a nested event loop until someone answers, and under
    the offscreen platform nobody can. `_non_blocking_message_boxes` covers the
    stock boxes; this covers every other dialog, which until now could hang a
    run for its whole timeout: `test_a_new_scan_closes_a_release_picker_an_older_
    scan_left_open` sat 300 s in `open_unknown_album_dialog` once (TASKS R107's
    note), because the rescan it started was a real probe whose answer offered
    the unknown-album rip. With this, the same mistake costs ``limit_s`` and names
    the dialog.
    """

    def __init__(self, limit_s: float = MODAL_WATCHDOG_S) -> None:
        self.limit_ms: int = max(1, int(limit_s * 1000))
        #: One entry per dialog the watchdog had to close, ``Class ('title')``.
        self.closed: list[str] = []

    def wrap(self, original: object) -> object:
        """``original`` (an unbound ``exec``) with the watchdog around it."""
        watchdog = self

        def exec_with_watchdog(
            dialog: object, *args: object, **kwargs: object
        ) -> object:
            timer = QTimer()
            timer.setSingleShot(True)

            def give_up() -> None:
                title = dialog.windowTitle()  # type: ignore[attr-defined]  # a QDialog
                watchdog.closed.append(f"{type(dialog).__name__} ({title!r})")
                dialog.reject()  # type: ignore[attr-defined]  # a QDialog

            timer.timeout.connect(give_up)
            timer.start(watchdog.limit_ms)
            try:
                return original(dialog, *args, **kwargs)  # type: ignore[operator]  # QDialog.exec
            finally:
                timer.stop()

        return exec_with_watchdog


@pytest.fixture(autouse=True)
def _no_test_waits_on_a_modal(
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[ModalWatchdog, None, None]:
    """Fail a test that left a modal dialog for the harness to close.

    Patched on ``QDialog`` itself, which every dialog class inherits ``exec``
    from (``QMessageBox``, ``QProgressDialog``, ``QInputDialog`` and
    ``QFileDialog`` define none of their own, measured on PySide6 6.11.2). A
    test that patches a dialog's own ``exec`` is applied after this and wins.
    """
    from PySide6.QtWidgets import QDialog

    watchdog = ModalWatchdog()
    monkeypatch.setattr(QDialog, "exec", watchdog.wrap(QDialog.exec))
    yield watchdog
    fail_if_a_modal_was_closed(watchdog)


def fail_if_a_modal_was_closed(watchdog: ModalWatchdog) -> None:
    """Fail the current test when ``watchdog`` had to close a dialog."""
    if watchdog.closed:
        pytest.fail(
            "this test waited on a modal dialog nobody could answer, and the harness "
            f"closed it after {watchdog.limit_ms / 1000:.0f} s: "
            + ", ".join(watchdog.closed)
            + ". Answer it in the test (patch its `exec`), or stop the code path "
            "that opens it from running here.",
            pytrace=False,
        )


#: The marker a whole-tree walk carries (HR-2 §2): it reads whatever files are
#: there and depends on none of them, so it reads less after the move, by design.
TREE_WALK_MARKER = "tree_walk"


def pytest_configure(config: pytest.Config) -> None:
    # The harness owns sys.excepthook for the whole session (TASKS R107): see
    # `harness_excepthook`. Installed here as well as per test so an exception
    # that arrives before the first test still has somewhere to be recorded.
    import sys as _sys

    _sys.excepthook = harness_excepthook
    config.addinivalue_line(
        "markers",
        f"{TREE_WALK_MARKER}: a sweep over the whole tree, which may open run "
        "evidence in passing and depends on none of it (HR-2 §2)",
    )


@pytest.fixture(autouse=True)
def _no_test_opens_run_evidence(
    request: pytest.FixtureRequest,
) -> Generator[None, None, None]:
    """HR-2 §2: a test reads run evidence through its fixture, never the original.

    `tests/evidence_guard.py` records every open or listing of a path in a folder
    HR-2 moves to the `evidence` branch. A test that did one fails here, naming
    the path, while the original still exists, rather than on the day it leaves.
    A whole-tree sweep that only reads what is there is marked `tree_walk`.
    """
    import evidence_guard

    evidence_guard.install()
    evidence_guard.seen.clear()
    yield
    opened = sorted(set(evidence_guard.seen))
    evidence_guard.seen.clear()
    if opened and request.node.get_closest_marker(TREE_WALK_MARKER) is None:
        shown = "\n  ".join(opened[:10]) + (
            f"\n  ... and {len(opened) - 10} more" if len(opened) > 10 else ""
        )
        pytest.fail(
            f"this test opened {len(opened)} run-evidence path(s) at the original "
            "location, which HR-2 moves off the default branch. Read the fixture "
            "through tests/evidence_paths.py instead (or, for a sweep over the "
            f"whole tree that depends on none of them, mark it "
            f"@pytest.mark.{TREE_WALK_MARKER}):\n  {shown}",
            pytrace=False,
        )


@pytest.fixture
def tree_lock_turn() -> Generator[None, None, None]:
    """Wait for this test's turn at the working-tree lock, across xdist workers.

    ``scripts/mutation_sweep.py`` and ``scripts/revert_probe.py`` refuse to run
    while another holds ``.mutation-sweep.lock`` (``scripts/tree_lock.py``), which
    is right for the tools: two runs mutating ``src/`` at once corrupt each other.
    But the tests that drive those tools, in-process and as subprocesses, run on
    different xdist workers, and two of them reaching the lock at once made the
    second REFUSE, failing a CI leg for nothing (PR #375, 2026-10-21, five tests
    on ``test (py3.12)``: "already held by mutation_sweep pid=11541").

    So the tests that take the lock wait their turn here first, on an OS file lock
    (``fcntl.flock``) every worker of this checkout shares: they queue instead of
    colliding, whatever xdist's distribution mode. The tool's own lock is
    untouched, so its refusal is still what the tests exercise. Use it with
    ``pytestmark = pytest.mark.usefixtures("tree_lock_turn")``.
    """
    import fcntl
    import hashlib

    key = hashlib.sha256(str(Path(__file__).resolve().parent).encode()).hexdigest()
    turn = Path(tempfile.gettempdir()) / f"platterpus-tree-lock-turn-{key[:16]}"
    with open(turn, "a+", encoding="utf-8") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)
