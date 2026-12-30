# Testing strategy & standards

The single, authoritative description of **how we test Platterpus** and the
rules every change is held to. It exists because this project's hardest bugs
have all been the same shape: code that passes unit tests with fakes, then
fails on real hardware / in the packaged build / on an unexpected input
(silent startup crash, AppImage CA-cert bug, `offset find`, output drift in
the ripper Platterpus used before cyanrip). The strategy below is built to catch *that* class.

> **Portability note.** This file is written to be lifted into a sibling
> project (e.g. `scheduling-engineV2`) with only the project-specific
> examples swapped. The layers, the five-tier case taxonomy, and the
> institutional rules are general; the parser/adapter/Qt specifics are the
> illustrations.

---

## 1. Philosophy — the trophy, plus a hardware gate on top

We follow the **testing trophy** (Kent C. Dodds) rather than a unit-heavy
pyramid, because the value in this codebase lives at the *seams* — adapters
wrapping an external CLI, Qt widgets reacting to signals, parsers digesting
third-party output. Pure unit tests of trivial functions buy little; tests of
how the pieces integrate buy a lot.

```
        ▲  manual / real-hardware  ← the test-plan; CI literally cannot do this
       ╱ ╲ packaging smoke (AppImage actually launches)
      ╱   ╲ property-based (parsers never crash on any input)
     ╱     ╲ integration / contract (adapter ⇄ faked subprocess; widget ⇄ signal)
    ╱       ╲ unit (parsers, value logic, config)
   ╱_________╲ static (ruff, type hints) — free, always-on
```

The trophy's base is **static analysis** — `ruff` + mandatory type hints catch
a whole tier of bugs before a test runs. The layer CI *cannot* reach — a real
CD in a real drive — sits at the very top and is covered by a written
[test-plan.md](test-plan.md), not by automation. Naming that gap explicitly is
the point: **we do not pretend CI proves the app rips a disc.**

## 2. The layers, and what lives in each

| Layer | Tooling | What we put here |
|---|---|---|
| **Static** | `ruff check` + `ruff format --check`, `mypy` (strict def-typing, `pyproject.toml [tool.mypy]`) | style, import order, likely-bug patterns (bugbear), modern-syntax, wrong attributes / bad return types / None-misuse. CI `lint` + `typecheck` jobs (both gating). |
| **Unit** | `pytest` | parsers (`test_parsers_*`), config schema/migration, value helpers, dependency-version logic. |
| **Integration / contract** | `pytest` + fakes | adapters against a faked `subprocess` (argv built right, non-zero/timeout handled); Qt widgets driven through their signals with a fake backend (`test_ui_*`). |
| **End-to-end** | `pytest` + fakes at the boundary only | the *whole* pipeline through the real assembled `MainWindow` (all mixins, real signals, a real `RipWorker` on a real `QThread`), faking only the external edge (ripper subprocess, MusicBrainz, cover-art HTTP, `metaflac`). `test_e2e_rip_pipeline.py` drives one full rip and asserts the cross-cutting outcome: tagged FLACs + embedded/saved cover art + a fidelity verdict. This is the only tier that proves the *threaded* finish path is wired across module boundaries. |
| **Startup smoke** | `pytest` + offscreen Qt | the real `app.main()` entry point comes up headless (composition root, real adapters, a turn of the real event loop), with probes stubbed for hermeticity. `test_app_smoke.py` asserts the window composes (menus + widgets) and the launch dependency check applies **on the GUI thread** with no cross-thread Qt warnings — it caught a real off-thread-apply bug unit tests couldn't. |
| **Property-based** | `hypothesis` | invariants over huge input spaces — see §4. |
| **Packaging smoke** | `appimage.yml` | the built AppImage starts and answers `--version` (which exits before any Qt window), and its bundled `sigstore` verifier runs on a genuine attestation (`scripts/check_bundled_verifier.py`), and nothing in it needs a newer glibc than its lock promises (`scripts/check_bundle_glibc.py`, read from the built files, so it holds whichever machine builds it); `test_build_harness.py` guards the recipe. |
| **Supply-chain / audit** | `ci.yml` + `mutation.yml` | gating `pip-audit` (dependency CVEs), the server-side media-guard (rule 9's CI backstop), the `tests-touched` gate (rule 1's backstop: it fails when `src/platterpus` changes with no change under `tests/` and no `[no-test-needed] <reason>`; advisory when the 2026-07-08 audit added it, gating since 2026-08-20), the gating `gitleaks` job (secret scanning over the full history), the gating `sbom` job (a CycloneDX inventory of what ships, with a component floor), the gating `lock-check` and `lock-install` jobs (every hashed lock regenerates byte for byte and installs with `--require-hashes`, required since 2026-10-28), and the weekly non-gating mutation run — from the 2026-07-08 trust audit ([trust-audit-2026-07-08.md](archive/trust-audit-2026-07-08.md)). |
| **Manual / hardware** | [test-plan.md](test-plan.md) | a real rip, CTDB verify CRC, the drive-setup wizard screens (Test 3), the read-effort/CD-Extra/companion-log cases (Tests 12–14), the GUI screenshot. Gated work that the cloud env can't validate. |

## 3. The five-tier case taxonomy (apply to every feature)

For any non-trivial unit of behaviour, deliberately write cases across these
tiers. "I added a happy-path test" is not done.

1. **Easy** — the documented happy path (the shape from the real fixture).
2. **Medium** — realistic variations: optional fields absent, reordered output,
   extra whitespace, a second drive, a year-less album.
3. **Hard** — combinations and stateful sequences: a track with v1 *and* v2
   AccurateRip blocks; cancel *during* the pre-track scan; a config migration
   from an older schema.
4. **Edge** — boundaries: empty input, zero tracks, a negative read offset,
   the max retries, a 99-track disc, a path with spaces/unicode.
5. **Unexpected** — adversarial / malformed: garbage bytes where a number is
   expected, a truncated log, an output format cyanrip has never actually
   emitted. **This tier is where the silent-crash bugs hide** — and where
   property-based testing (§4) earns its keep.

## 4. Techniques — when to reach for each

- **Example tests** (default). One behaviour per test, Arrange-Act-Assert,
  named for the behaviour (`test_refresh_handles_unexpected_exception...`).
- **Golden / characterization tests.** For parsing real tool output, commit a
  captured sample under `tests/fixtures/` and assert against it. This is how we
  pin cyanrip's actual log/`-I` shapes (the live backend whose output can
  drift — when it does, update the fixture in the same PR as the parser
  change) and how the frozen legacy formats stay pinned for old logs
  (`rip_log_legacy_format.log`, `drive_list_pioneer.txt`, …).
- **Property-based tests** (`hypothesis`). Use for **invariants that must hold
  over all inputs**. Our keystone invariant: *a parser must never raise on
  arbitrary text* (`test_parsers_property.py`). Hypothesis generates hundreds of
  adversarial inputs and **shrinks** any failure to a minimal reproducer.
  Also good for round-trips (build valid input → parse → recover it) and
  metamorphic relations (N concatenated blocks → N records).
  - **Where they earn their keep over examples: *position-dependent* invariants.**
    A security/format check written against a few hand-picked example positions
    ("`..` in the middle", "control char in the middle") can silently *not* hold
    at the edges. Fuzz the position (`test_settings_validation.py`'s traversal /
    control-char property tests) — that's exactly how the 2026-07-03 bug was
    found: `_validate_dir` checked the **stripped** value, and `str.strip()`
    removes more than the obvious whitespace — the C0 "information separators"
    `\x1c`–`\x1f` (plus `\t\n\r\v\f`) are stripped too, so a leading/trailing one
    slipped past a check that caught it mid-string. **Lesson:** validate the
    **raw** input for a forbidden character class; strip only for the empty /
    format checks, never before a character-set check.
- **Fakes over mocks.** Construct a real fake implementing the adapter ABC
  (`_FakeBackend`) rather than patching internals — it survives refactors and
  documents the contract.
- **Fault injection.** Make the fake *raise* (timeout, non-zero exit, malformed
  output) and assert the app degrades loudly, not silently. Every external call
  has a failure path; test it.
- **Qt signals & threads.** Drive widgets through their public signals; test
  worker *logic* directly (call `run()`/`start_rip()` and assert emitted
  signals) and keep Qt glue thin. For a genuine **end-to-end** test that runs a
  worker on a *real* `QThread` and waits for completion, `pytest-qt`'s
  `qtbot.waitSignal` is the standard tool — we deliberately **don't** depend on
  it (minimal-deps ethos) and instead wait the dependency-free way. Two
  hard-won rules for that (see `test_e2e_rip_pipeline.py`):
  - **Don't block the GUI thread waiting for the worker.** `QThread.wait()` on
    the GUI thread *deadlocks*: the worker's `finished → thread.quit()` is a
    queued connection *to the GUI thread* (the `QThread` object lives there), so
    a blocked GUI thread never delivers `quit()` and the thread never ends.
    Instead, **poll** with a wall-clock deadline until the terminal signal fires
    — use the shared **`process_until(predicate, timeout=…)`** fixture
    (`conftest.py`), the one canonical bounded pump (it also flushes posted
    events so queued cross-thread signals deliver). Never a bare
    `while True`; never `QThread.wait()` on the GUI thread.
    (`QEventLoop.exec()`/`QSignalSpy.wait()` are also unreliable to *terminate*
    under the headless `offscreen` platform.) This deadlock is real and was hit
    in-suite: `test_rip_not_blocked_when_drive_offset_is_known` used `wait()` and
    left a thread running into teardown.
  - **A leaked worker thread aborts the whole suite.** Destroying a running
    `QThread` is a hard `SIGABRT`, so a test that starts a worker but returns
    before it finishes can take down *every* test, not just itself. An autouse
    `conftest` fixture (`_join_leaked_qthreads`) tracks `QThread.start()` and
    joins any still-running at teardown as a backstop (warning, not failing) —
    but the *fix* is to drive the worker to completion with `process_until`. Run
    `pytest -W error::UserWarning` locally to surface any leaker as a failure.
  - **The PySide interpreter-shutdown abort (and our mitigation).** Separately
    from a *mid-run* leak, PySide6 + `offscreen` + many QThread tests can SIGABRT
    during the QApplication's Qt-internal global teardown — *after* every test
    passed and coverage was written. It only flips the exit code (a CI flake).
    `conftest` mitigates it: the session QApplication is pinned in a module
    global (never GC'd), and a `pytest_sessionfinish` hookwrapper `os._exit`s the
    process with the real status once results + the `.coverage` data file are
    finalized — skipping the crash-prone teardown. It does **not** mask failures
    (an impossible gate / a failing test still exit non-zero — there are checks
    for both) and does **not** mask a mid-run abort. Trade-off: pytest-cov's
    *printed* report is skipped (it prints later); the gate is still enforced by
    exit code and `coverage report` reads the saved `.coverage` anytime. This is
    best-effort — it greatly reduces but doesn't 100% eliminate the local race
    (it's environment-specific; real CI has been green).
  - **A *mid-run* GC pass can finalize a QObject off the Qt thread → SIGSEGV.**
    Distinct from the shutdown abort above (which the `os._exit` hook covers):
    the `test_e2e_rip_pipeline` test runs real worker/daemon threads doing file
    I/O + Qt work *concurrently* with the GUI thread, and Python's cyclic GC can
    fire on **any** thread when its allocation threshold trips. Under `offscreen`,
    a collection that finalizes a QObject on a non-Qt thread segfaults the
    interpreter *during the run* (exit 139) — a real, intermittent CI abort
    (traced from a faulthandler dump to a GC pass on the cover-art worker thread
    inside `apply_cover_art`, 2026-07-03; it hit py3.12 three runs straight while
    3.11/3.13/3.14 stayed green — then hopped to the pending-installs-dialog test
    on 3.13 the next run). The `os._exit` hook can't help (the crash is mid-run,
    not at shutdown). **Mitigation (central):** the shared `process_until` **pump**
    pauses the cyclic collector (`gc.disable()`) for the duration of each pump and
    restores it after — the pump *is* the window where a worker thread churns Qt
    objects concurrently with the GUI thread, so every worker-thread test that
    waits via `process_until` is covered at once. The `e2e_window` fixture does the
    same for the one test with its own inline poll loop. Refcount freeing still
    runs throughout and cyclic collection resumes the instant the pump returns, so
    memory stays bounded and nothing any test asserts changes. Reach for a manual
    `gc.disable()` only for a test that runs Qt work on non-Qt threads *without*
    going through the pump; the real answer everywhere else is to drive workers to
    completion and not create QObjects off the Qt thread.
  - **The mid-run abort was a wrong-thread QObject destruction — ROOT-CAUSED and
    FIXED (2026-07).** Hammering the two worst files (`test_e2e_rip_pipeline` +
    `test_ui_pending_installs_dialog`) reproduced a ~40–55% process abort
    (SIGABRT/SIGSEGV/SIGBUS, exit 134/135/139) on py3.11 — and it **persisted with
    cyclic GC fully disabled**, which ruled out the GC-finalize theory. The
    faulthandler dump showed a *worker* thread aborting in pure C++. The real
    cause: `PendingInstallsDialog._on_install_finished` (a queued slot on the GUI
    thread) cleared the last Python reference to the install **worker** while the
    worker's own `QThread` was still alive — destroying the worker's C++ QObject
    on the wrong thread (undefined behaviour). `gc.disable()` couldn't help because
    the destruction was refcount-driven (`= None`), not a cyclic collection. **Fix:**
    let the queued `deleteLater` destroy the worker on its own thread, and clear
    the Python refs only after the *thread's* `finished` signal (event loop fully
    stopped). Local abort rate dropped from ~40–55% to **0/25**. The CI test step
    is back to a single clean pass (no retry wrapper) with a `timeout-minutes`
    backstop. Lesson graduated: a worker moved to a `QThread` must be destroyed on
    that thread (queued `deleteLater`), never by dropping its last Python ref from
    the GUI thread.
  - **`QThread.finished` is not the end of the thread either (2026-12-26, TASKS
    R443).** The fix above cleared the references on that signal, and the same test
    crashed again on `main`. Qt emits `finished` from the
    ending thread and only then runs the deletions left on it, so where the thread
    was told to quit before its loop began (a quick job on a busy machine) the GUI
    thread and the ending one destroyed one worker at once. **Clear the references
    after `thread.wait()` returns**, which is after the deletions; or give the worker
    one owner, as `workers.start_worker_thread` does, with no `deleteLater` on it.
  - **And a worker whose owner has let go is destroyed by whoever still holds it
    (2026-12-27, TASKS R444).** That was its own thread, coming back from the
    worker's method: it held Qt's lock and wanted Python's, while the GUI thread,
    starting the next job, held Python's and wanted Qt's. A frozen window, about once
    in many thousands. `start_worker_thread` now keeps the worker until the thread is
    over. About 120,000 endings had passed without it: the test's worker returned the
    instant it signalled, and only a pause there (or `gdb`'s native stacks, which
    Python's own cannot replace) showed it.
    0/25 clean runs had said the first fix was whole. Asking *which thread destroyed
    the object*, with two short holds that force the order, says it every time.
  - **Suppress first-run offers before pumping events.** `processEvents()` will
    fire any pending `QTimer.singleShot` — including `_maybe_offer_first_run_setup`,
    whose `QMessageBox.exec()` **blocks forever headless**. Construct the window
    with the "already prompted" config flags (`host_setup_prompted=True`, …) so
    those offers are no-ops. (This is the same `processEvents` hazard called out
    for widget tests in `conftest`.)
- **Architectural fitness tests.** A small, fast test that protects a *design
  property* rather than a single behaviour. We enforce the "never block the GUI
  thread" rule this way: `test_gui_thread_discipline.py` AST-parses every
  `ui/` module and fails if any makes a synchronous blocking call
  (`subprocess.run`/`check_output`/…, `os.system`, `urlopen`, a call on
  `requests`, `time.sleep`) — so the freeze bug class can't silently return. It
  **resolves import aliases first** (`import subprocess as sp; sp.run(...)` and
  `from subprocess import run` both count) and ships with meta-tests proving the
  guard detects a planted offender *and* its aliased spellings (a fitness test
  that can't fail is worthless). **Known limit — and why it's not enough alone:**
  the AST guard only sees `ui/`; it cannot follow a `ui/` slot that synchronously
  calls a blocking function defined in `deps/`/`adapters/` (a callable passed in).
  That exact gap shipped the 0.4.2 install freeze. The complement is a **runtime
  guard** (next bullet). Reach for fitness tests whenever a rule is easy to
  violate and expensive to catch by eye; portable to any sibling project.
- **Runtime "didn't block the GUI thread" guards.** Because the AST guard can't
  follow cross-module calls, any path that does blocking work behind a callable
  also gets a *runtime* check. Two complementary forms (both in
  `test_ui_pending_installs_dialog.py`): (1) **thread-identity** — record
  `threading.get_ident()` on the GUI thread, have the injected work record it
  too, and assert they differ (`test_install_runs_off_the_gui_thread`); (2)
  **heartbeat** — a main-thread `QTimer` must keep ticking while the work runs
  (`test_event_loop_stays_alive_during_a_slow_install`); if the work ran on the
  GUI thread, `processEvents()` would block inside it and the timer would stall.
  Identity is the zero-flake primary; heartbeat catches blockers identity can't
  see (a slow pure-Python loop, a C-extension call).
- **Mutation testing** (weekly in CI, never a gate). `scripts/mutation_sweep.py`
  — ours, since 2026-09-05, replacing `mutmut` under Critical rule #11 — measures
  whether tests actually *catch* bugs rather than just execute lines: coverage
  says a line ran, mutation says a test fails when that line is wrong. It runs as
  a weekly, non-blocking workflow (`.github/workflows/mutation.yml`), one matrix
  leg per trust-bearing module — the AccurateRip verdict (`verdict.py`), the CTDB
  CRC, decode, TOC and diagnosis, the cyanrip, rip and EAC log parsers, the
  EAC-compatible log export, and (added 2026-09-25) the cyanrip argv chokepoint,
  the per-rip handshake approval, the ripper identity classifier, `naming.py`,
  `rig_check.py` and `settings_validation.py` — each with its own measured
  `--min-checked` floor, so a sweep that checked nothing reports `NO RESULT`
  rather than a pass. The required modules are a ratchet in
  `tests/test_mutation_audit_can_report_its_own_absence.py`, which also pins the
  §7 command to a real leg. Read the run summary for survivors; it never gates a
  PR. The §7 command runs one leg locally.

## 5. Institutional rules (the non-negotiables)

1. **Every shipped bug gets a regression test in the same PR as the fix.** The
   test must fail before the fix and pass after. (E.g. the startup-resilience
   fix shipped with `test_refresh_handles_unexpected_exception_without_crashing`
   and the excepthook tests.) This is how a real-hardware finding becomes
   permanent CI coverage.
2. **Parsers never raise.** Any new parser of external output gets a
   property-based "never raises on arbitrary input" test alongside its example
   tests. Degrade to empty/default; never throw into the GUI. **No per-example
   deadline**: `tests/conftest.py` loads a Hypothesis profile with
   `deadline=None`, because the default 200 ms reads a wall clock the parallel
   suite shares, and a correct test failed at 211 ms on a busy runner
   (2026-09-26). A test that really bounds time measures it itself
   (`tests/test_regex_bounded_time.py`).
3. **Fail loud, never silent.** Error paths surface to the log *and* the user
   (dialog / placeholder). Tests assert the surfacing, not just the absence of a
   crash.
4. **Coverage gate.** CI runs branch coverage with `--cov-fail-under` (currently
   **93%**, raised from 91 on 2026-10-27 against a measured TOTAL of 93.28%). The gate **ratchets up, never down** — raise it when
   TOTAL comfortably clears it; never lower it to make a build green.
   **And a test-count floor beside it** (2026-10-27, the external review's item
   2.12): every leg refuses a run that collected fewer tests than
   `tests/collected-tests-baseline.txt`. The session sentinel proves a run
   *finished*; only a count proves it ran as much as it should, since a module
   that stops being collected leaves a finished, green run. `tests/conftest.py`
   writes the controller's `session.testscollected` (the whole run under xdist)
   to `$PLATTERPUS_TEST_COUNT_FILE` when CI sets it, and
   `scripts/check_test_count.py` compares. It ratchets the same way: a run above
   the floor prints a notice with the number to raise it to, so raise it in the
   change that adds tests; `tests/test_check_test_count.py` refuses a baseline
   below the newest release tag's. **Set it to CI's count, not a working tree's**
   (2026-11-16): local-only files can add tests CI never collects, and a merge
   that took a local count of 10873 failed every leg at CI's 10871. Take `main`'s
   CI-verified floor and add the tests the change adds, counted per file; or, in a
   clean tree, count as the legs do, without the UI conformance matrix:
   `PLATTERPUS_TEST_COUNT_FILE=<file> pytest --collect-only -q
   --ignore=tests/test_ui_conformance.py` (2026-12-28: a count that left the
   `--ignore` out was 40 too high, and failed #713).
5. **Version matrix.** CI runs the suite on every supported Python (3.12–3.15;
   3.11 until 2026-11-02, `PLANNING.md` KDD-46),
   each leg in parallel (`pytest -n auto`). The coverage floor runs on the 3.14
   leg only (2026-09-26), because its `sys.monitoring` tracer is the fast one;
   every leg runs every test but the UI conformance matrix, which since
   2026-11-02 runs once, in the `ui-conformance` job: it measures Qt's layout,
   which the Python version does not change, and it was each leg's long pole. Add a version when users move to it; we've
   been bitten by version-specific breakage before.
6. **The hardware gate is explicit.** Anything that can only be proven on real
   hardware goes in [test-plan.md](test-plan.md) with a checkbox, and the code is
   structured to **fail safe** until that box is ticked (e.g. CTDB CRC returns
   NO_MATCH, never a false "verified").
7. **Stub anything that touches the network, a real subprocess, or a real
   thread.** An unstubbed update download, cover-art fetch, `gio`/`kbuildsycoca`
   launch, or rip worker can hang the suite or spawn detached background
   processes. Inject a fake (the adapters take injectable fetchers/runners) or
   monkeypatch the call.
8. **When you move code between modules, move its monkeypatch targets too.**
   `monkeypatch.setattr(some_module, "free_function", fake)` only affects callers
   that resolve the name *through that module*. After a method moves to a new
   module (e.g. a `MainWindow` mixin extraction), patch it where it now lives —
   or patch the function's **source module** and have callers use it
   module-qualified (`offset_config.is_offset_configured(...)`), so one patch
   point covers every caller. A patch that silently stops intercepting is how
   the 2026-06-13 `RipMixin` extraction briefly let a test start a *real* rip
   thread in headless mode (hard abort). Patching an attribute on a **shared
   module object** (`drive_control.eject_drive`) is unaffected by caller
   location.
9. **No copyrighted media in the repo — not even a temporary test fixture**
   (`CLAUDE.md` Critical rule #8). The repo is public, so a committed music file
   redistributes copyrighted material. Test real audio **outside** the repo (the
   scratchpad or `/tmp`), delete it after, and commit only the **text** proof —
   rip logs + per-track CRCs (the CRCs prove bit-perfection without the audio).
   If a test truly needs real PCM, generate a synthetic tone or use a CC0/
   public-domain clip — never a commercial track. `.gitignore` denies audio
   extensions as a backstop, and CI's server-side `media-guard` job rejects any
   pushed audio file even if the local hook was bypassed.
10. **Off-thread work gets a runtime guard that it ran off the GUI thread.** The
    freeze bug class (now seen three times — see CLAUDE.md) is only caught if a
    test *proves* the blocking work (install, rip, probe, decode) ran on a
    worker, not the GUI thread — the AST guard structurally can't follow a
    callable into `deps/`/`adapters/`. For any path that does blocking work
    behind a callable, add a thread-identity assertion (and, for slow work, a
    heartbeat) — see §4 "Runtime guards" and
    `test_install_runs_off_the_gui_thread`. This is the regression guard that
    keeps the 0.4.2 install freeze from silently returning.
11. **Validate every input and every dependency output — and enforce it in CI.**
    (CLAUDE.md Code conventions; added 2026-07-01 after a session found it was
    *nowhere* a written requirement.) The rules aren't left to discipline — they
    are self-enforcing:
    - **Inputs:** all validation lives in the pure `settings_validation` module
      (never inline in widget slots). A **completeness meta-test**
      (`test_validated_field_names_matches_config_exactly`) asserts *every*
      `Config` field has a rule, and a **reacts-to-a-bad-value** meta-test
      corrupts each field in turn and asserts an issue is raised — so a new
      setting **cannot ship unvalidated** (the test goes red). The dialog shows a
      visible error and blocks OK on any error, and `log_issues` records it.
      **Every refusal is logged once, on every surface, by one function**:
      `settings_validation.log_refusal` writes `settings input refused: <field> =
      <value> — <reason>` at WARNING, with the value `repr`-escaped and bounded
      head-and-tail. `field_error` calls it for its own answers, so no
      single-setting writer (`set`, `expect-refused`, the save-as-you-change
      controls) logs a refusal itself; `log_issues(issues, config)` does it for the
      dialog and a hand-edited config. Added 2026-09-28, when the round-28 Full
      run's five scripted refusals — a read offset of 99999 among them — were found
      to have written nothing to the log (`tests/test_uiscript_settings_verbs.py`).
    - **Security:** exploit-shaped inputs are rejected — path traversal (`..`),
      control chars/NUL, absolute templates. And there is **no shell**:
      `test_security_no_shell` statically forbids `shell=True` / `os.system` /
      `os.popen` across the whole tree, so a crafted album title or path can never
      reach a shell (every subprocess is an argv list).
    - **Outputs:** a failing dependency's stderr is captured to the log (never
      swallowed); parsers of that output still never raise (rule 2). The exact
      args/syntax we pass each tool are recorded in
      [dependency-contracts.md](dependency-contracts.md) — keep it in step with
      the adapter in the same change.
    - **Reports:** the `.platterpus.json` rip report is the machine-readable
      record of *everything that happened* — every gate, error, and check (the
      maintainer's standing ask). Its completeness is enforced the same way
      inputs are: a **completeness meta-test** (`test_rip_report_completeness.py`)
      asserts every top-level section the schema promises is actually populated by
      `build_report`, so a new report field **cannot ship un-serialized** (the
      test goes red). Same shape as the settings completeness meta-test above —
      the discipline is *don't trust a human to remember; make the omission fail a
      test*.

### Moved from `CLAUDE.md` (2026-09-26): Validate every input and every dependency output — the full convention

*Verbatim from `CLAUDE.md` at `f5305a7` (Code conventions, the validation bullet), moved here when that file was trimmed to its rules and pointers. Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section.*

**Validate every input and every dependency output — visibly, and to the log.** (Added 2026-07-01 after a real-hardware session found this was *nowhere* a written requirement — which is exactly why Settings inputs had only ad-hoc, per-widget range limits and no systematic checking. Institutional now.) Two obligations:
- **Inputs:** every value that enters the program from outside the code — user-entered Settings (paths, templates, tool paths, numbers), config-file values, CLI args — is validated for *type, range, character set, and format* at its boundary before it's used or persisted. Invalid input gets a **visible, specific error at the point of entry** (the user must see *what* is wrong *as they change it* — not a silent reset, not a crash later), and the failure is **logged to the log file** (`logging.warning`/`error`) so a bug report carries it. Validation logic lives in a **pure, testable function** (e.g. `settings_validation.py`), never scattered inline in widget slots — same shape as the dependency subsystem (Critical rule #6). A GUI widget's own constraint (a `QSpinBox` range) is a *convenience*, not the validation — the pure validator is the source of truth and is what tests assert against.
- **Outputs to dependencies:** before invoking an external tool, validate that the arguments we hand it satisfy that tool's documented contract (see `docs/dependency-contracts.md` — the single reference for allowable args/syntax/output per dependency). **This includes *range*, not just syntax, and it must be enforced by code at the argv chokepoint — not merely stated here.** Both halves of this rule existed and neither ran when it mattered: a `-t 17=` for a 16-track disc made cyanrip refuse an entire rip in two seconds (2026-08-02, `docs/testing.md` §5.m). Any value derived from something *other than the disc being ripped* — a metadata service, a config file, a previous disc — gets a range check before it becomes an argument. When a dependency fails or emits an error, **capture its stderr/stdout and log it** (never swallow it) so the failure is diagnosable. Parsers of that output still **never raise** (below) — validation and best-effort parsing are complementary, not alternatives.
- **Diagnostic completeness — capture *everything* the dependency told us, and never drop it silently.** (Added 2026-08-02 after the maintainer asked "*is there any output or error the log file does not capture? it needs them all, and all context to fix anything*" — the audit found three holes, and all three were facts we **had and discarded**, which is worse than facts never obtained because the report looked complete either way.) For every external tool we run, the report must carry: its **exit code** (tri-state — `null` for a child never reaped is a real answer, and must never be written as `0`), the **exact argv** as spawned (read off `Popen.args`, so it cannot drift from what the OS received), and its **complete output**, stderr merged. Where output must be bounded, keep **head *and* tail** — a tool's fatal message is the *last* thing it prints, so a head-only cap drops precisely the line that explains the failure — and mark any elision with a count. **A silent truncation reads as completeness.** And surfacing is part of capture: a diagnosis we captured but never showed the user is the same bug from their side (21 of cyanrip's 45 fatal strings were captured and never surfaced; see `tests/test_ripper_error_surfacing.py` for the miss-vs-false-positive reasoning).

*Pointer, 2026-12-16 (TASKS R363), outside the verbatim text above: the same rule
reaches what WE hand on. A bundle lists every record it was meant to carry and
what became of each, names every member of a shortfall, and records what went
wrong during a run that no step graded; two paths that build one artifact build
from one list. Full statement and the run that taught it: §5.bx.*

### 5.x — Test the wiring, at the call site (added 2026-07-28)

The 2026-07-28 whole-application audit found the **same test-shaped hole** behind
four of the five recent escapes, and behind one feature that shipped broken for
four consecutive releases:

> A test that hands a fact to a renderer proves the renderer honours it. It proves
> **nothing** about whether anything ever *tells* it.

The pure case: `render_eac_style_log(rip_log, outcome_status="cancelled")` was
called directly by two tests, both green, both correct. The production call site
read `_last_outcome` — a **dict** — with `getattr(outcome, "status", "")`, which
always returned `""`, so the `*** INCOMPLETE RIP ***` banner could not render on
any real rip. `mypy` could not catch it either: `getattr(x, "literal", default)`
is typed `Any`. Four releases claimed a fix that had never once executed.

So, as a rule:

- **A regression test for a wiring bug goes through the production entry point**
  (`window._write_eac_log`, not `render_eac_style_log`). If the entry point is
  awkward to drive, that awkwardness is the finding — fix the seam.
- **Where a value's type is known, read the attribute.** A `getattr` with a
  default is an assertion-free cast: it silently absorbs a shape change and
  defeats every type check downstream. Where the shape genuinely is external
  (a `Signal(object)` payload), `isinstance`-narrow at entry — that narrows for
  mypy *and* is a real runtime guard (`_on_derived_verified` is the pattern).
- **A guard added in one place is a bug report about every other place.** The
  clean-sweep denominator and the offset-variant predicate were each fixed once,
  in the EAC exporter, and left wrong in the verdict banner, the status line, the
  disc panel and the JSON report. When you add a guard, grep for the predicate and
  fix every site — or better, move it into one shared function and delete the
  copies. `tests/test_surface_consistency.py` exists to make that failure loud.
- **Prefer a positive anchor to a bare negative.** `assert "Test CRC" not in text`
  passes just as happily against a renderer that produced nothing at all — and
  `render_eac_style_log`'s blanket `except` means a broken render degrades to a
  (validly-checksummed) stub. Pair each `not in` with something that must be there.

### 5.y — Fail open is worse than fail loud (added 2026-07-28)

A broad `try` around a whole function turns "this crashed" into "this found
nothing", and the two are indistinguishable to the caller. `validate_config()` was
one `try` around every rule: a single non-string field made the first rule raise,
the catch-all returned the issues collected so far — an empty list — and the
config layer read that as "valid" and persisted a `..`-traversal template.

- **Isolate each unit of work** so a crash costs only that unit's findings, and
  **log which one failed** by name.
- **Type-check before you parse.** A validator that skips the one field that is
  actually broken has failed at its only job.
- Never-raises and fail-open are *not* the same contract. Never-raises means the
  caller keeps running; it does not license reporting success.

### 5.z — Diagnosability is part of the suite (added 2026-07-28)

`conftest.py` hard-exits at session finish to dodge a PySide teardown race. That
workaround was discarding pytest's **entire terminal summary**: a red CI run
produced progress dots and nothing else — no failing test names, no tracebacks, no
`--durations`. It was invisible because the suite was green. The hook now prints
the summary itself before exiting; if you touch that hook, keep it that way.


### 5.w — Cyclic GC is paused during a test, and why that is load-bearing

**Fixed 2026-07-28, after being latent for most of the project's life. Read this
before touching `tests/conftest.py`'s fixture order, and before adding a
`gc.collect()` anywhere.**

**The symptom.** The suite died with SIGSEGV, intermittently on CI and *5 runs
out of 5* locally on a 4-core Python 3.11 box. The traceback always pointed at
an innocent bystander — a dialog test that happened to call `gc.collect()`, a
`pathlib.rglob` inside a checksums worker — never at anything related to the
actual defect.

**The mechanism.** Three things compounded:

1. **`deleteLater()` does nothing here.** It posts a `DeferredDelete` event and
   hands ownership to Qt, and Qt delivers that event only when the event loop
   that posted it exits, or when it is requested *by type*. This suite runs no
   event loop; `processEvents()` does not qualify and neither does a bare
   `sendPostedEvents()`. So windows accumulated, pinned, for the whole process.
2. **Post-rip work runs on daemon `threading.Thread`s** — hashing, verification,
   transcoding, the library move. Daemon means "don't hold up interpreter exit",
   not "safe to abandon".
3. **A cyclic collection can begin on any thread** that trips the allocation
   threshold. Whichever thread is inside the collector when the GUI thread
   destroys a widget is the one that dies. On CPython ≤ 3.11 a collection can
   even start part-way through a C-extension allocation, which is why the 3.11
   CI leg failed while 3.12+ passed.

**The fix, in `tests/conftest.py`** — and note it generalises a guard the
codebase had already reached for twice locally (`process_until` pauses the
collector around its pump; the e2e rip fixture pauses it for a whole test):

* `_cyclic_gc_paused_during_each_test` disables the **cyclic** collector for the
  duration of every test and does a cheap generation-0 collect at teardown.
  Reference counting is untouched, so nearly everything is still freed the
  instant it goes out of scope; only cycle *detection* is deferred to a
  deterministic point on the main thread.
* `stop_window_threads` joins **all seven** QThread slots and **all nine** daemon
  thread slots a window owned on 2026-07-28. It previously joined four and no
  daemons. (The window has since gained an eighth QThread slot,
  `_ripper_update_thread`, which `closeEvent` stops and the helper's list does
  not name.)
* `_join_leaked_worker_threads` is the backstop for plain `threading.Thread`,
  mirroring the existing one for `QThread`.

**Fixture order is part of the fix.** Autouse fixtures tear down in reverse
setup order, so the GC fixture is declared **first** in order to tear down
**last** — after the join fixtures have stopped every worker. That is the one
moment when no other thread can be inside the collector. Move it and the bug
comes back.

**The detector: `tests/test_qt_teardown_fitness.py`.** It forces a full
all-generations collection every run and asserts no worker thread survived. It
exists so this can never silently regress, and **it must not be deleted or
skipped to make CI green** — a suite that stays up only because nothing looks at
its garbage is not passing, it is not looking.

| Measurement | Result |
|---|---|
| Before the fix, detector present | **3 crashes / 3 runs** |
| Before the fix, `origin/main` unmodified | **5 crashes / 5 runs** |
| After, randomized order, no coverage | **0 / 10** |
| After, randomized order, under `--cov` | **0 / 8** |

**Two "obvious" fixes that made it worse, recorded so nobody re-tries them in
isolation.** Draining `DeferredDelete` after each test, and switching
`MainWindow`'s first-run `QTimer.singleShot` to the context-object form, are both
*correct in themselves* — and each, applied alone, moved the crash rather than
removing it. Both unpin objects that were merely leaking, making them genuinely
collectable before the teardown story was ready for them to die. Unpinning is
safe only once the workers are reliably joined and the collector is controlled,
which is now true; they remain unapplied because they are no longer needed to fix
anything, not because they are wrong.

**What this means for you:**

* Don't add a `gc.collect()` to a test. The one full collection lives in the
  detector, at a point where workers are provably stopped. If you need to prove
  an object was released, prove it by refcount-deterministic destruction (see
  `tests/test_ui_auto_center.py`).
* If you add a worker thread to `MainWindow`, add its attribute name to
  `stop_window_threads` in the same change.
* If a test monkeypatches something a worker reads, **join the worker before
  undoing the patch.** A test doing this backwards is what leaked a 120-second
  `compute_digests` into dozens of later tests and produced the crash that
  finally made this visible.

### 5.v — A layout is only tested if something is *constrained* (added 2026-07-28)

The results pane drew its text on top of itself in any non-maximised window, and
it shipped through five hardware runs, an eight-reviewer whole-application audit,
and every UI test we had. Two mechanisms, one lesson — both explained in full in
[architecture.md §3.9](architecture.md):

1. **Vertical (the one the user actually saw).** A `QVBoxLayout` with less height
   than its children's minimums does not clip and does not scroll — it
   **overflows, and sibling rectangles collide**. Compounded by a pane that
   under-reports: a wrapped `QLabel`'s `minimumSizeHint` height is one line while
   its `heightForWidth` is two or three, so the pane claimed 326 px and allocated
   ~405 px. Fixed with a `QScrollArea` (v0.5.15).
2. **Horizontal.** An un-wrapped `QLabel` makes its whole single line the pane's
   minimum width, so the window refuses to narrow. Fixed with `setWordWrap`
   (v0.5.14) — and note this was *reported as the fix for the overlap and was
   not*. A stuck minimum width cannot by itself paint text over text.

**Why the suite could not see either.** Every existing test asserted on
*content* — this label says that string, this row appears — and content is
correct at every size. Nothing asserted on a *constraint*. A widget under no size
pressure cannot exhibit a size-pressure bug, and the offscreen platform hands
every widget all the room it asks for.

So, for any pane whose text is generated at runtime:

* **Constrain it, then assert.** `resize()` to a deliberately absurd size and
  assert on geometry — no shown window and no screenshot needed, just
  `layout().activate()`.
* **The vertical invariant is "no two siblings intersect".** That *is* the
  definition of text-over-text and it is exactly checkable: walk every visible
  leaf widget, group by parent, compare geometries pairwise.
* **The horizontal invariant must be font-metric independent.** Assert *the same
  vocabulary repeated N times does not change `minimumSizeHint().width()`*. Never
  an absolute pixel value, and never equality against the short-text minimum: a
  wrapped label's minimum is its longest single **word**, which is irreducible
  and font-dependent. (The first draft failed at 219 vs 188 px for this reason.)
* **Make the detector prove it can still see the bug — this one nearly shipped
  blind.** The first overlap detector walked `pane.layout()`. After the fix that
  layout holds a *single* item (the scroll area), so it compared one widget
  against nothing and reported "no overlaps" for a pane that was still broken.
  The kept version returns how many widgets it examined and **asserts that count
  is >= 8**, so a structural refactor fails the test loudly instead of quietly
  emptying it. *Any* detector that a "found nothing" result would satisfy needs a
  floor like this.
* **Verify non-vacuity by reverting the fix.** Every test here was confirmed to
  fail against the broken code first — the overlap tests naming the same two
  widget pairs the user's screenshot showed.

Generalised: *"it looks right on my screen"* is not coverage, and neither is
*"the strings are correct"*. Anywhere the program's output size is data-dependent
— a label, a column, a dialog, a tooltip — the test worth writing squeezes it and
asserts it copes.

3. **Nested scroll surfaces (v0.5.16).** The v0.5.15 scroll area made the table
   and the console *nested* scroll areas — two scrollbars 15 px apart, the wheel
   landing on whichever was under the pointer. And the obvious repair is a trap:
   **a nested scroll area with nothing left to scroll does not pass the wheel to
   its parent**, so turning the inner bar off buys a dead wheel zone. Fixed
   structurally, with tabs, so only one scroll surface is ever visible.

   The tests for it are *structural*, not cosmetic, and that is the transferable
   part: `len(live_scrollbars) <= 1` on every tab at every size, and
   `nested_scroll_areas() == []`. Both carry a **vacuity floor** — the first
   asserts it saw at least one scrollbar somewhere (otherwise "at most one" is
   trivially true), the second asserts it found at least two scroll areas to
   compare (otherwise there is nothing it could detect). Confirmed non-vacuous by
   re-introducing the nesting: the detector named all three offenders.

**A related trap from the same session: a feature with no trace cannot be
tested, or even confirmed.** Whether the desktop completion notification fired
was unanswerable from `log.txt` — the success path logged nothing and the failure
path logged at `debug`. So a shipped fix had no way to be verified on hardware:
the maintainer stepped away, and the eight-second toast was simply gone. Anything
whose only evidence is transient (a toast, a flash, a colour) must **record its
outcome, including why it was skipped**, or neither a test nor a bug report can
reach it.


### 5.t — Harness fidelity: a stand-in must not be better than the real thing (added 2026-07-29)

**The single most expensive failure class in this project's history**, and the one
ordinary tests cannot see by construction: *something that stood in for the real
thing behaved better than the real thing, so the suite was green while the product
was broken.* A test cannot notice that its own scaffolding is holding the product
up.

The case that named the rule: `MainWindow.closeEvent` never stopped the rip
`QThread`, so closing the window mid-rip destroyed a running thread and aborted
the process. It shipped for **five releases**. No test could have caught it,
because `tests/conftest.py`'s `stop_window_threads` — which every window fixture
calls — stopped `_rip_thread` itself. The harness quietly did the product's job.

Four shapes of the same mistake, all of which have actually bitten here:

| The stand-in | What it hid | Found by |
|---|---|---|
| A fixture that **cleans up** more than production does | the mid-rip abort (5 releases) | an audit, not a test |
| A test that **stubs the method under test** (`_ensure_tray_icon`) | the notification never fired (1 release) | a real-hardware log |
| A detector that can be **satisfied by finding nothing** | a broken pane reported as fixed | reverting the fix |
| An assertion on **content, never on constraint** | text painted over text | a user's screenshot |

So, the obligations:

* **Anything the harness tidies up, production must tidy up too.** Enforced
  executably by `tests/test_harness_fidelity.py`, which compares
  `stop_window_threads`'s thread list against what `closeEvent` actually passes to
  `stop_thread` and fails when the harness covers more. The harness may cover
  *fewer* things (it often builds a partial object); the asymmetry that kills is
  the harness covering for the product. **A deliberate asymmetry must be
  commented with its reason** — the daemon post-rip threads are joined by the
  harness and deliberately not by production, and that exemption is written down
  in both places.
* **Never stub the thing you are testing.** If a test replaces
  `_ensure_tray_icon`, it proves the caller calls *something*, not that the
  feature works. Drive the real path and assert no exception was logged (§5.x).
* **Every detector needs a vacuity floor.** Assert on the size of the search
  space, not only on the result: "examined ≥ N widgets", "found ≥ 2 scroll areas
  to compare", "saw ≥ 1 scrollbar somewhere". A check that a "found nothing"
  result would satisfy is not a check.
* **Prove non-vacuity by reverting the fix.** Not optional, and not a formality —
  it has caught a vacuous detector on this file *twice*, including the harness
  guard above, whose first version collected every mention of `self._rip_thread`
  and so passed against the exact bug it was written for (`_stop_rip_on_shutdown`
  *mentions* the thread in a guard clause without stopping it). Mentioning is not
  stopping. If reverting the fix leaves the suite green, the test is decoration.
* **Ask what the stand-in does that the real thing does not** — for every fixture,
  fake, stub and helper you add. Then either delete the difference or pin it.
* **Check that the stand-in is the thing the code calls** (added 2026-12-26). A
  dataclass field's default (`refresh_menu = _default_refresh_menu`) is bound when the
  class is made, so patching that name in the module reaches nothing: the uninstall
  test had been refreshing the real menu, seen only as a lock file left in the fake
  home. Patch what the default calls, or pass the stand-in in.
* **Where the screen is the answer, read the screen's own pixels** (added 2026-12-28,
  TASKS R514). A test of an Arabic time in a sentence laid the text out with a plain
  `QLabel` and passed. The real label lets its text be selected, and Qt lays such a
  label out with other code, which ignored the marks that keep the sentence in order.
  Draw the widget the app makes, with the properties the app gives it, and compare
  what it painted.
* **A thing the harness has finished with must be as finished as production makes
  it** (added 2026-09-27). In production, closing the window ends the process, so
  nothing the window scheduled ever runs. In the suite the window lingers
  (`deleteLater()` waits for an event loop), and one whole-suite run measured 132 report
  writes by torn-down windows inside later tests: 57 from timers `closeEvent`
  stops and the teardown did not (the evidence-bundle poll and the report
  debounce), 75 from results a joined daemon had already queued to the window. They restarted the report writer in three tests that write
  no report, and the leak warning named those three. `stop_window_threads` now
  stops the window's timers and drops the events posted to it. The same day, a
  fake `QApplication.exec` returned with the window open, which the real one never
  does, and 13 tests built windows outside the fixture that joins them. The sweep
  that should have caught the second asked whether a file *mentioned*
  `stop_window_threads`, and the file did, in its fixture: a label, not the pair.
  `tests/test_harness_fidelity.py` now checks the build and the join together, and
  that a fake `exec()` closes a window. **A warning that names a test says where a
  leak was noticed, not where it was made.**

#### Moved from `CLAUDE.md` (2026-09-26): Would this test fail if I reverted the fix?

*Verbatim from `CLAUDE.md` at `f5305a7` (section How to stop shipping the next one), moved here when that file was trimmed to its rules and pointers. Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section.*

**Would this test fail if I reverted the fix?** Check by actually reverting it. This has caught a vacuous detector here **twice** — including one whose first version passed against the very bug it was written for, because it looked for a *mention* of a thread rather than a *call* that stops it. **And prove the revert landed before believing the run.** A passing test after a revert that never applied is indistinguishable from a vacuous test, and there are now four measured ways to get one: a `str.replace` whose anchor the formatter has reflowed; a patch script that asserts *after* it edits, so the write never happens; `ruff --fix` deleting an import between two halves of a change; and — from the cyanrip fork, same week — a `sed` that produced non-compiling C while build output was suppressed, so the **stale binary** ran the test and passed. Assert the file changed (hash or re-read), assert the build/collection succeeded, and assert the reverted thing actually behaves differently, *then* believe the run.
**And the RESTORE step is the dangerous half, which none of those four cover.** `git checkout -- <file>` restores to **HEAD**, not to the state before the probe — so on a file whose changes are not yet committed it does not undo the revert, it deletes the whole feature. Measured 2026-09-14: a probe written to prove the new release-state guard was not vacuous wiped every edit to `scripts/handshake.py` — the emitter field, both predicates, `announce_lap`, the gate wiring and the CLI — and the next run failed with `module has no attribute`, which reads like a typo rather than an amputation. The tests and docs survived because they were different files, which is exactly what made it look survivable. **Copy the file aside and restore from the copy**, verify the restore by hash, and never point `git checkout` at uncommitted work. `scripts/revert_probe.py` exists so this is not hand-rolled each time; the incident is what happens when it is.

**And a failure is evidence only if the same test passed a moment earlier.** Measured 2026-09-30: a new check of the runner's docstring failed on comment markers in `verbs.py`, a file the revert never touched, so the reverted run failed for its own reason and the probe reported `detected`. It was caught only because the test was also run unreverted by hand. `revert_probe.py` now runs each revert's tests **before** applying it, through the same runner, and refuses the probe when that baseline does not pass (`tests/test_revert_probe.py::test_a_test_that_already_fails_is_refused_not_reported_detected`, itself probed).

*The 2026-11-16 wording, verbatim from `CLAUDE.md` at `3e2f194a` (How to stop shipping the next one), moved here from §5.bw's former list so the question has one home (R236, 2026-11-25):*

- **Would this test fail if I reverted the fix?** Check by actually reverting it. **And prove the revert landed before believing the run**: assert the file changed (hash or re-read), assert the build/collection succeeded, and assert the reverted thing actually behaves differently. **The RESTORE step is the dangerous half:** `git checkout -- <file>` restores to **HEAD**, so on uncommitted work it deletes the feature — copy the file aside, restore from the copy, verify the restore by hash. Use `scripts/revert_probe.py` rather than hand-rolling it. (`docs/testing.md` §5.t.)

#### Moved from `CLAUDE.md` (2026-09-26): Can this check be satisfied by finding nothing?

*Verbatim from `CLAUDE.md` at `f5305a7` (section How to stop shipping the next one), moved here when that file was trimmed to its rules and pointers. Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section.*

**Can this check be satisfied by finding nothing?** Then give it a floor: "examined ≥ N", "found ≥ 2 to compare". A detector that cannot fail is decoration. **And ask it of the check you are writing to fix a check** — that is where it hides, because the new one arrives wearing the authority of having been added on purpose. v0.6.12 shipped six entries under `[Unreleased]`; the gate added the next day asserted `[Unreleased]` was empty and then printed *"entries were moved"*, so **deleting** them passed identically. The success message named the one thing it had not checked. A *move* is a claim about two places; check both, or you have replaced a silent failure with a confident one.

*The 2026-11-16 wording, verbatim from `CLAUDE.md` at `3e2f194a` (How to stop shipping the next one), moved here from §5.bw's former list so the question has one home (R236, 2026-11-25):*

- **Can this check be satisfied by finding nothing?** Then give it a floor: "examined ≥ N", "found ≥ 2 to compare". A detector that cannot fail is decoration. **And ask it of the check you are writing to fix a check** — that is where it hides; a *move* is a claim about two places, so check both. (`docs/testing.md` §5.t.)

### 5.s — A fix is a change, and changes have their own failure modes (added 2026-07-29)

Three consecutive releases each fixed a real bug and each introduced the next one:

* **v0.5.14** fixed a genuine minimum-*width* problem and was shipped as the fix
  for overlapping text, which was a *height* problem — and wrapping a label adds
  height, so it marginally worsened the symptom it was credited with fixing.
* **v0.5.15** fixed the overlap with a scroll area, which made the table and the
  console *nested* scroll surfaces — two scrollbars 15 px apart.
* **v0.5.16**'s hard-exit guard was correct, and its precondition drifted within
  the same session: one call site abandons a thread unconditionally and the
  retention list was append-only, so the guard began firing on *every* quit and
  `atexit` stopped running.

So, before calling a fix done, answer three questions in the commit message:

1. **Did I reproduce the symptom, or only explain it?** A mechanism that
   plausibly accounts for a report is not the mechanism. v0.5.14 cost a release
   to this. Ten minutes with a probe beats a confident diagnosis.
2. **What new state does this fix create, and what tests that?** A scroll area
   creates nesting. A guard creates a precondition. An `os._exit` creates a
   skipped-teardown path. Each is new behaviour and needs its own test — the
   *fix's* failure modes, not just the bug's.
3. **Is the reported symptom actually gone, or just the mechanism I named?**
   "The tests are green" and "the user's problem is solved" are different claims.
   Where only hardware can settle it, say so explicitly rather than implying the
   suite proved it.

### 5.r — A gating tool must not float (added 2026-07-29)

`ruff format` and `mypy --strict` change what they accept between minor releases.
A wide version range on a **gating** job means a routine upstream release turns CI
red with *zero* change to our code — and the failure reads as a code problem, so
the first hour goes into the wrong place. It also lets local and CI resolve
different versions and disagree about a green build, which is how a whole session
can be spent trusting the wrong numbers.

So: the two tools that gate (`ruff`, `mypy`) are pinned to the minor they were
measured against, and bumping one is a deliberate commit that re-runs the gate.
Non-gating tools (`pytest`, `hypothesis`, `pytest-cov`) stay loose — they cannot
silently redefine "correct".

Corollary for anyone reading numbers out of a tool: **record the version beside
the number.** A typing census that says "132 errors" without saying "mypy 2.3.0"
is not reproducible, because `--strict`'s flag set is version-dependent.

A related trap that cost a real false-green build: **check *which* binary the gate
ran.** `mypy` on `PATH` here was a stale global 1.19.1 while the pin is `>=2.3,<2.4`,
so a bare `mypy` invocation silently measured against the wrong tool and produced
118 phantom import errors. Invoke gating tools as `python -m <tool>` from the
activated venv, and if a number surprises you, print `--version` before believing it.

#### Moved from `CLAUDE.md` (2026-09-26): A tool that gates CI must not float

*Verbatim from `CLAUDE.md` at `f5305a7` (Critical rules, rule #11), moved here when that file was trimmed to its rules and pointers. Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section.*

**A tool that gates CI must not float.** `ruff format` and `mypy --strict` change what they accept between minor releases, so a wide version range means a routine upstream release turns CI red with zero change to our code — and it reads as a code problem. `ruff` and `mypy` are pinned to the minor they were measured against; bumping one is a deliberate commit that re-runs the gate. Non-gating tools stay loose. **And the same reasoning reaches a floating *runtime* dependency, where the consequence is worse than a red build.** PySide6 was specified `>=6.7,<7` when this was written and is now pinned to the minor — `>=6.12.1,<6.13` in `pyproject.toml`, `PySide6_Essentials~=6.12.1` in the AppImage recipe (6.11.1 and 6.12 until 2026-12-29, TASKS R101 and R516), which must use `~=` because the recipe forbids `<`/`>` in a requirements line; 6.11.2 stopped resolving `QKeySequence.StandardKey.Quit` and `.Preferences`, so the Quit and Settings menu items shipped with **no keyboard shortcut at all** — a WCAG 2.1.1 regression from somebody else's release, with no change to our code (measured 2026-08-18: same machine, same platform plugin, 6.11.1 resolved both, 6.11.2 neither). Pinning would stop that instance; the general fix is that **anything we ask a dependency for, we check the answer to** — `main_window.standard_shortcut` is that shape, and `tests/test_accessibility_standards.py` sweeps for the unchecked form. A version range is a statement that every version in it behaves the same, and nothing verifies that statement. **And the pin has to bind where the gate runs, which it did not**: this rule was written in `pyproject.toml` (`>=0.15.22,<0.16`) while CI's `lint` job — the thing that actually decides whether a PR merges — installed `ruff>=0.15,<1`, the whole 0.x line. A rule about a gate stated in a file the gate does not read is a rule with no subject; the workflow now derives the spec from `pyproject.toml`, and `tests/test_gating_tools_are_pinned.py` refuses a literal version in a workflow. And when you quote a number out of a tool, **record the tool version beside it** — `--strict`'s flag set is version-dependent, so "132 errors" without "mypy 2.3.0" is not reproducible.

### 5.q — An exit code is only a verdict if the run reached the end (added 2026-07-29)

**The worst build outcome is not red. It is green-and-wrong**, and this project
shipped one: CI's `test` job on PR #105 exited **0** having run **76%** of the
suite. No summary line, no coverage report, `--cov-fail-under` never evaluated,
~500 tests never executed, and a genuinely failing test swallowed — all behind a
green tick that a merge was performed on.

The mechanism is worth understanding because it generalises past this repo.
`tests/conftest.py` deliberately ends the session with `os._exit(status)` (to dodge
a PySide global-teardown abort). Its comment claimed it could not mask a mid-run
abort, and that was true for a *signal* — but not for a mid-run **`os._exit(0)`**,
which is byte-identical to success from the outside. Product code supplies exactly
such a call: `platterpus.hard_exit` exists to leave the process without teardown,
and a test drove the update-relaunch path straight into it.

Three durable rules come out of it:

1. **A run must prove it finished, and the proof cannot come from inside the run.**
   A truncated process cannot report on itself — it is gone. So
   `pytest_sessionfinish` writes `.pytest-session-complete` as its very last act,
   `pytest_sessionstart` deletes any stale copy (a leftover from yesterday would
   vouch for today), and **CI fails the job when the file is missing**. Any harness
   that hard-exits, forks, or `execv`s needs an equivalent liveness artefact.
2. **A seam nobody uses is not a safety feature.** `hard_exit._exit_fn` was built
   as the injection point for exactly this and documented as "reached only when a
   test injects a recording stub" — and no test ever injected one, so the real
   `os._exit` was live in every test for five releases. Injection seams belong in
   an **autouse** fixture: the failure mode is silent, so an opt-in seam protects
   only the tests whose authors already knew about the hazard, and the test that
   needed it did not.
3. **Match the stand-in's control flow, not just its signature.** `os._exit` never
   returns, so the stand-in raises (from `BaseException`, so no stray
   `except Exception:` can swallow what the real thing cannot be caught at all).
   A recorder that *returns* lets tests execute code production can never reach —
   §5.t's rule applied to control flow rather than to cleanup.

And a diagnosability note that is really part of the same bug: CI passed `-q` on
top of the `-q` already in `addopts`, taking verbosity to `-2`, which **suppresses
pytest's `N passed` summary**. That summary is the only human-visible proof in a log
that the run reached the end, so its absence looked normal and nobody read the
truncation. Never double `-q`; if a log has no summary line, treat that as a
finding, not as formatting.

Proven by reverting, per §5.s: with the fixture removed, the guard test fails **and**
the process dies at status 0 with the sentinel absent — so both halves fire.


### 5.p — A documented capability is not a capability (added 2026-07-29)

One audit turned up four instances of the same shape in one pass, which is what makes
it a rule rather than four bugs:

| what the docs said | what the code did |
|---|---|
| `RipWorker.cancel` — "the force-stop timer escalates to a SIGKILL" | `RipHandle.cancel()` was called from **nowhere**; the escalation did not exist |
| `drive_setup_dialog` — "cancel_setup SIGTERM/SIGKILLs the subprocess" | resolved to the ABC's concrete **no-op**; the backend never overrode it |
| `cache_probe` — "the probe is off the GUI thread, **cancellable**" | `subprocess.run` hides the child; there was nothing to signal |
| `hard_exit._exit_fn` — "reached only when a test injects a recording stub" | no test ever injected one, so the real `os._exit` was live in the suite |

Every one of them read as *covered* in review, because a reviewer checking "is
cancellation handled?" finds a `cancel()` method, a docstring describing signals, and
a plausible mechanism. The prose was doing the reassuring; nothing was doing the work.

Three checks, cheap enough to be habitual:

1. **Grep for a call site before believing a method works.** A fully-implemented,
   well-documented, never-called method is dead code that reads as a feature. Where a
   method is load-bearing for safety, pin the wiring with a test (§5.x) —
   `test_rip_handle_cancel_is_actually_called_from_the_product` is the model.
2. **Check reachability, not presence.** That wiring test's first version only asserted
   a call site *existed somewhere in `src/`*, and it passed against a reverted tree —
   the call still sat inside a helper nothing called any more. A call site in dead code
   is dead code. This is the same "mentioning is not stopping" trap as §5.t, hit a
   second time in the same session, which is why it now gets its own line.
3. **Treat a concrete no-op default on an ABC as a hazard.** It is right for a
   subclass with nothing to do and a trap for one that does: the subclass inherits
   "handled" for free and no abstract-method error ever fires. If a hook can be
   load-bearing for *some* backends, test that the shipped one overrides it — asserting
   `hasattr` is worthless, since the method is present either way. Compare the
   functions: `Sub.hook is not Base.hook`.

Corollary on wording: when a docstring describes a mechanism, it is a claim about code
that exists **now**. If you are writing the intention ahead of the implementation, say
so in the docstring, or don't write it yet.


### 5.o — Enforce a rule across the codebase, not at the place it was learned (added 2026-07-29)

Every rule this project broke in one cycle was **already written down, and already
enforced — in exactly one place.** `CLAUDE.md` rule 9 is most of a page on not
destroying a live `QThread`, and `test_harness_fidelity.py` checks it thoroughly for
`MainWindow`. Nine classes create threads. One was checked. The dialog with no teardown
at all was found by a person reading code, months later.

That is the predictable shape: a bug is fixed where it was found, a test is added for
*that* instance, and the rule is written in prose for everywhere else. Prose does not
run in CI. The next instance is then a fresh discovery rather than a caught regression.

So when a bug turns out to be an instance of a rule, ask: **what is the whole set this
rule applies to, and can the test enumerate it from the source rather than from my
memory?** A sweep that derives its own targets covers code that does not exist yet,
which is the only kind of coverage that survives contact with a future contributor.

Three shapes that work here, all in `tests/test_qthread_ownership.py`:

- **Derive the population, don't list it.** Walk the AST for `self.x = QThread(...)`
  rather than hand-maintaining a list of classes. Then give it a floor
  (`>= _MIN_EXPECTED_OWNERS`) so a broken walk fails loudly instead of finding nothing
  (§5.t). Resolve through the real MRO when responsibility is split across mixins —
  a file-scoped check produces false failures, and "fixing" those by giving a mixin its
  own `closeEvent` would break the concrete class's teardown.
- **Make the exception explicit and reasoned.** A flag-only `cancel()` is sometimes
  genuinely right (a chunked download that polls per chunk; a step loop where killing
  a half-done `dnf install` is worse than waiting). Encode that as an allowlist keyed
  by class with the reason as its value, plus a staleness check that fails when an
  entry stops being needed. The forced justification is the feature — it is exactly
  what did not happen for the cancel that wore a killer's docstring for five releases.
- **Ratchet a gap you are not closing today.** Five workers exposed no `cancel()` at
  all when this was written (three now; read the live set from
  `tests/test_qthread_ownership.py::_WORKERS_WITHOUT_CANCEL`). Pinning that as a frozen set with an upper bound means the known gap is written
  down, counted, and can only shrink — the same discipline as the mypy per-module
  opt-outs (`CLAUDE.md` rule 10). A tracked gap is honest; an untracked one spreads.

The test that only covers the instance you just fixed is the cheapest test to write and
the one most likely to let the same bug back in somewhere else.

**A behaviour travels only if it is a callable** (added 2026-08-01). `openUrl` returns
False when no application claims a URL; the window's Help → Open logs folder checked
that bool and showed the path instead, correctly, **inline**. The rip pane's two open
buttons and the file viewer's "Open externally" were written later, without it, and
were silently inert on any desktop with no handler for a bare `.log` — which is the
same desktop the in-app viewer exists to serve. Nobody violated a rule: the rule was a
seven-line block inside one method, and there was nothing to reuse. When the thing you
learned is a *behaviour* rather than a value, extracting it to a shared function
(`ui/external_open.py`) is part of the fix, not a later cleanup — a pattern that lives
only as a shape in one method will not be copied into the next one.


### 5.n — Record the denominator; don't recompute it (added 2026-08-01)

One mistake has now been fixed **four times** in four files: *the log's own track
list used as the population for a completeness claim.* The trust banner, the JSON
verdict, the in-progress report write, and finally the EAC-layout status report —
each compared "how many tracks verified" against `len(rip_log.tracks)`. A cancel
removes tracks from that list, so both sides of the comparison shrink together and
a 2-of-14 rip reports a clean sweep. The last instance printed **`All tracks
accurately ripped`** sixty lines below its own `INCOMPLETE RIP … 2 of 14 disc
tracks` banner, inside one SHA-256-attested document.

Four fixes, four guards, same shape. The pattern is not "add a fifth guard" — it is
that **a derived population is not a fact, and every consumer that re-derives it is
a fresh chance to derive it wrong.** The real fix is to *record* the number once,
where it is known, as data:

- `verdict.expected_track_total()` — the number the rip was **asked** for, which is
  the disc's count or fewer when the user ticked a subset. One function, so a
  deliberate 2-of-14 selection is complete and a cancelled one is not.
- `report["completeness"]` (schema v12) — that number, written into the artifact.
  It had reached the report builder for three releases *as an argument* and was
  never serialized, so the JSON's only track count remained `len(tracks)` and a
  reader had to parse English out of `verdict.message` to learn better.

When reviewing: **any expression of the form `len(<the thing we parsed>)` used as a
denominator for a claim about completeness is a defect until proven otherwise.** Ask
where the authoritative count lives, and whether the artifact states it. If the
artifact cannot answer "how many were there supposed to be?" without arithmetic on
its own contents, the next surface will get it wrong too.

Same family as §5.t's "a floor equal to the population it measures is not a floor":
both are a measurement taken against something that moves with the thing measured.


### 5.m — Two rules already existed. Neither ran. (added 2026-08-02)

A hardware batch of eight discs produced one total rip failure, and both halves
of it were already covered by written rules:

* *"Before invoking an external tool, validate that the arguments we hand it
  satisfy that tool's documented contract."* We passed cyanrip `-t 17=` for a
  16-track disc. It refused the entire rip — exit 1, two seconds, no audio.
* *"When a dependency fails or emits an error, capture its stderr/stdout and
  log it (never swallow it) so the failure is diagnosable."* cyanrip printed
  `Invalid track number 17, list has 16 tracks!`. The report's `failure_hint`
  was `null` and the user was shown **"Rip failed."**

Neither rule had a test, a sweep, or a single call site enforcing it. This is
§5.o for the third time in one week — *a rule enforced nowhere is not a rule* —
so the durable part is not "add these two checks", it is:

**A prose rule in CLAUDE.md is a statement of intent. It becomes real when
something executes it.** When you write or read a rule of the form "always X
before Y", ask immediately: *what would fail if I stopped doing X?* If the
answer is "nothing until a user hits it", the rule is decoration. Give it a
test, a sweep, or a chokepoint function — in the same change that states it.

Two concrete shapes that came out of this one:

- **Validate at the chokepoint, not at every caller.** The `-t` guard lives in
  `_metadata_args`, the single place argv is built, so it holds no matter which
  path assembled the metadata — including the medium-selection bug that
  produced the bad list in the first place, which was still unfixed when this was
  written (fixed since by `medium_select.py`). A boundary
  guard is worth having *even when you know the upstream cause*, because it
  bounds the blast radius of causes you have not found yet.
- **Range-check anything not derived from the thing you are about to act on.**
  The bad track numbers came from MusicBrainz; the constraint belongs to the
  disc. Values that cross that kind of boundary are where "usually right" hides
  until it isn't. Recorded per-flag in `docs/dependency-contracts.md`.


### 5.ab — A fixture inherits the blind spot of whatever produced it (added 2026-08-03)

The strongest-looking test in the ripper-error suite was
*"every string the ripper can print is surfaced"*, asserted against a committed
fixture of the cyanrip fork's **own machine-generated** fatal inventory. Not a
list we imagined — theirs, 88 strings, derived from their source. It was green.

It was measuring their **filter**.

Their generator passed every candidate through a hand-maintained 21-word
`FATAL_PREFIXES` allowlist (`Invalid`, `Unable`, `Failed`, …). Round 5 replaced
that with a control-flow derivation — a message is listed because its call is
followed by `return 1` / a non-zero `exit()` / `return AVERROR(...)` /
`total_error_count++` / `goto fail` / `goto end` — and the inventory went
**88 → 104**. We re-derived it independently at both pins and got 104 each time,
a strict superset with nothing lost. The allowlist had been hiding **16**.

Our pattern missed **all 13** of the matchable ones. Two are ordinary
real-hardware failures:

```
Offset is unset! To continue with an offset of 0, run with -s 0!
Device does not support changing speeds!
```

Each rendered to the user as a bare *"Rip failed."* — the exact
capture-without-surfacing failure the fixture existed to prevent, live for the
entire time the test was green.

**Why the test could not see it.** The fixture and the thing under test shared an
ancestor. Their allowlist decided which strings entered the fixture; our prefix
list decided which strings our matcher recognised; both lists were guesses at
*"what does a diagnostic look like"*, and they guessed alike. A fixture cannot
detect a blind spot it inherited.

**The rules that follow.**

1. **Ask what produced the fixture, not just who.** "Machine-generated by the
   other side" felt like strong provenance and was not the relevant question. The
   relevant question is *what filter ran between their behaviour and this file*.
   §5.u says answer from the artifact; this is its complement — **know what the
   artifact is a projection of.**
2. **Prefer a mechanism derived from the dependency's emitted text over any
   hand-maintained list of shapes, on either side.** `ripper_messages.py` now
   compiles each published `printf` format into a pattern. Nothing is a
   diagnostic because it starts with a word someone thought sounded bad.
3. **Two guesses at one classification is one too many.** Their allowlist plus our
   prefixes did not add redundancy; they added a shared failure mode that looked
   like agreement.
4. **Keep the fallback and say why.** The prefixes survive as union members, for
   builds newer than the contract — but as the *forward-tolerance* half, never as
   the completeness half. Completeness comes from the inventory.
5. **A format that cannot become a pattern is named and counted, not skipped.**
   A bare `%s` would match every line and turn progress output into fatal-error
   reports, so it is refused — and the refusal is asserted (`== ["%s"]`) so a
   second unpatternable format is a decision rather than a silent gap.

**The generalisation worth carrying:** raising a floor is not the same as fixing a
vacuous test. This test's floor was `>= 80` and 88 cleared it comfortably. The
number was never the problem — the *population* was.

#### Moved from `CLAUDE.md` (2026-09-26): Am I verifying the behaviour, or the other side's description of the behaviour?

*Verbatim from `CLAUDE.md` at `f5305a7` (section How to stop shipping the next one), moved here when that file was trimmed to its rules and pointers. Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section.*

**Am I verifying the behaviour, or the other side's *description* of the behaviour?** Different claims, and the second is easy to mistake for the first. Round 4 of the cyanrip handshake reported their 88-string fatal inventory as "VERIFIED INDEPENDENTLY" — what was verified was *the 88 strings they sent*, run through our real pattern. Re-deriving the inventory from their source in round 5 found **16** more, hidden by a hand-maintained prefix allowlist in their generator — and our own surfacing pattern missed 13 of them, two being ordinary hardware failures that rendered to the user as a bare "Rip failed." **The test asserting we surfaced everything was green the whole time, because the fixture it asserted against had inherited their filter's blind spot: it was measuring their allowlist, not the ripper.** A list checked against itself is consistent, not verified. **Where the underlying source is reachable, derive from it** — and prefer a mechanism derived from the dependency's own emitted text over any list of shapes either side maintains by hand (`ripper_messages.py` builds the matcher from the published format strings for exactly this reason).

*The 2026-11-16 wording, verbatim from `CLAUDE.md` at `3e2f194a` (How to stop shipping the next one), moved here from §5.bw's former list so the question has one home (R236, 2026-11-25):*

- **Am I verifying the behaviour, or the other side's *description* of the behaviour?** A list checked against itself is consistent, not verified. **Where the underlying source is reachable, derive from it** — and prefer a mechanism derived from the dependency's own emitted text over any list of shapes either side maintains by hand. (`docs/testing.md` §5.ab.)

### 5.aa — A gate in the wrong place is not a gate (added 2026-08-03)

The rule *"neither project releases while a handshake round is open"* was written
in `CLAUDE.md` (critical rule #12), in `docs/cyanrip-handshake.md` §7, and in the
deviation policy. What enforced it was a **unit test asserting every round in the
record was CLOSED**, and `release.yml` never called anything.

Both halves of that were wrong, and they were wrong in opposite directions:

- **It blocked the wrong thing.** A round is open *by definition* between sending
  our file and sending our verification. So the moment round 5 was opened, the
  test reddened CI for every ordinary commit on the branch — punishing the work
  the protocol exists to support.
- **It did not block the thing it was for.** Nothing on the release path ran it.
  A release dispatched with a round open would have proceeded, which is the
  single outcome the rule was written to prevent.

The fix separates the two questions:

| Question | Where it belongs | How |
|---|---|---|
| May we release right now? | the **release workflow**, before the build | `scripts/handshake.py --release-gate`, non-zero on any open round until protocol v8; from 2026-10-11 it prints every open round and permits (v8 §6b, E1), and the workflow's CI gate is what holds a release |
| Is the record well-formed? | the **test suite**, every commit | an open round may only be the **newest** one |

That second assertion is the one with lasting value, because it is the actual bug
this file was written for: round 3 was never verified back while round 4 closed,
and nothing noticed. "Open" is a legitimate state; "open behind a closed one" is
a hole in the record.

**The recurring shape.** This test's predecessor asserted *"round 4 is OPEN"* and
failed when round 4 closed — a test pinning today's state, i.e. testing the
calendar. Its replacement asserted *"nothing is OPEN"* and failed when a round
was opened. Third variant of one mistake: **assert the invariant, not the
snapshot.** Ask what must be true in *every* valid state, including states that
do not exist yet.

**Corollary, and it is the cheap check:** for any rule you believe is enforced,
**grep for the call site on the path that matters.** Rule 9 already says this
about a `cancel()` — check the call site is reachable, not merely present. It
applies identically to a workflow step, a CI job, and a pre-commit hook. A
`--release-gate` subcommand that no workflow invokes is a documented capability,
not a capability (§5.p).

### 5.u — Answer it from the artifact, not from your memory of the artifact (added 2026-08-02)

The pre-gap convention flipped **twice in one day**, and the deciding evidence
was in the repo the whole time.

1. The cyanrip fork's handshake §H2 argued that EAC's `Pre-gap length` row is
   the TOC component alone, so the fork's track-1 `Pregap length: 300`
   (lead-in 150 + declared TOC gap 150) was not EAC-comparable.
2. I accepted it, citing my own re-measurement: *"EAC reports no pre-gap for
   track 1 of the reference disc — 9 of 14 tracks, track 1 not among them."*
   Committed the change.
3. Then I opened `output_reference/EAC_flac/eac_baseline_police_classics.log`.
   It reads `Track  1 … Pre-gap length  0:00:02.00`. **10 of 14 tracks, track 1
   included.** Reverted.

The "9 of 14" was not invented — it was a correct count of **`INDEX 00` lines in
the cue**, where track 1 *cannot* appear because no addressable sector exists
before LSN 0. A true measurement of one artifact, quoted as evidence about a
different one, and it survived a round-trip through two projects because both
sides were reasoning about what EAC does rather than reading what EAC wrote.

Three things generalise:

- **A remembered measurement is not a measurement.** It has no provenance you
  can re-check and it silently drops the qualifier — here, *which file*. If you
  are about to cite a number you measured earlier, re-run the measurement or
  cite the command. The re-run cost ten seconds.
- **Name the artifact in the claim.** "EAC reports N" is unfalsifiable; "EAC's
  *log* reports N, its *cue* reports M, and they differ on track 1 by
  construction" is checkable and turned out to be the whole answer.
- **A correction from the other side deserves the same scrutiny as a claim.**
  §H2 was well-argued and wrong, and I applied it faster than I had applied any
  finding of my own, precisely because it was a correction. The handshake's
  value is the *check*, not the direction of travel.

The durable artifact is `tests/test_eac_pregap_convention.py`, which does not
state the convention at all — it **derives** it from the committed log and cue
every run: that EAC's fraction is truncated hundredths (decided by the single
row where truncation and rounding disagree), that the row for track *n* > 1 is
`start − INDEX 00`, that track 1's is the lead-in plus any declared gap, and
that our renderer reproduces all ten real rows byte-for-byte. It carries floors
(`len(toc) == 14`, `≥ 10 rows`, `≥ 5 distinct values`, `≥ 1 row that
distinguishes truncation from rounding`) so a swapped or truncated baseline
fails loudly instead of passing vacuously.

**When a committed artifact can settle a question, the test should read the
artifact.** Anything else pins your belief about the artifact.

### §5.ac — Two witnesses that share an ancestor are one witness

*Handshake round 6b, 2026-08-03. The cyanrip fork's finding, generalised, because
we have now hit this shape from three directions and only had a rule for one.*

For a whole session the fork's audio-safety harness compared its build against
upstream `958e1ad`: 55 per-track checksum lines and 11 decoded-PCM hashes,
**identical**, re-run after every commit. Every word of that was true. Both
builds were also returning **99.7% silence** for any disc-image rip above `-P 0`,
because the defect was inherited from upstream — and reporting
`Ripping errors: 0` while doing it. One `cmp` against the fixture `.bin` found in
a second what a session of cross-build diffing could not.

Three checks reported success, each for a different reason, and each is a shape
already written down in this file:

1. **Equality between two implementations that share a parent.** They share its
   bugs, so agreement is expected regardless of correctness. *"Identical to the
   other implementation"* is not *"correct"*.
2. **The suite never ran the broken path.** Their `rip()` helper passed `-P 0` on
   every scenario; the comparison harness omitted it. Suite and harness exercised
   *different* code, and nobody ran the one that was broken. This is §5.o's
   "enforce a rule across the codebase, not at the place it was learned" wearing
   different clothes.
3. **Silence compares equal to silence.** Every check was an equality test
   between two things that were both wrong, and none asserted the content was
   non-trivial.

**The rules, all three of which are cheap:**

- **Assert against the source artifact, not against another run.** The input
  file, the pressed disc, the upstream document — something that did not come out
  of the code under test. A comparison against a second run of anything sharing
  code with the first is a consistency check, not a correctness check.
- **Add a non-triviality floor to every equality assertion.** "Equal *and* not
  mostly zeros", "equal *and* at least N distinct values", "equal *and* the file
  is not empty". Same family as §5's standing "can this check be satisfied by
  finding nothing?" — here the answer was yes, twice, and the emptiness was in
  the *data* rather than in the result set.
- **Make the harness run the product's default.** Where a helper pins a setting
  the product does not pin, that setting is now untested by construction, and the
  helper is *safer than the product* — which §5's stand-in question is about. Pin
  it in the test with a comment, or run both.

Our exposure was luck, and it is worth recording as luck rather than as
diligence: round 5's affected reference never entered our fixtures because
`docs/handshake/verified/round-5.md` §4b had asked them to *keep the previous
reference rather than replace it*, on coverage grounds. The right call for the
wrong reason. What is now deliberate: `tests/test_fork_golden_reference_r6b.py`
asserts `-P 0` appears in the committed reference's own `Invoked as:` line, so a
future fixture generated without it fails at the point of entry instead of
parsing perfectly and meaning nothing.

#### Moved from `CLAUDE.md` (2026-09-26): Two implementations agreeing is not either one being correct

*Verbatim from `CLAUDE.md` at `f5305a7` (section How to stop shipping the next one), moved here when that file was trimmed to its rules and pointers. Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section.*

**Two implementations agreeing is not either one being correct** — if they share an ancestor, they share its bugs, and equality tests between them pass with flying colours. The cyanrip fork's audio-safety harness compared the fork against upstream across 55 checksum lines and 11 decoded-PCM hashes and found them identical, all session, **truthfully**: both carried an inherited defect that zeroed 99.7% of the samples of any disc-image rip above `-P 0`, and reported `Ripping errors: 0` doing it. One `cmp` against the source `.bin` found in a second what a session of cross-build diffing could not. So: **assert against the source artifact, not against another run** — the input file, the pressed disc, the upstream document — and add a *non-triviality* assertion, because silence compares equal to silence and an empty result compares equal to an empty result. This is the same defect as the fixture-and-matcher shared ancestor above, arriving from a third direction; the shape is "my two witnesses are related".

*The 2026-11-16 wording, verbatim from `CLAUDE.md` at `3e2f194a` (How to stop shipping the next one), moved here from §5.bw's former list so the question has one home (R236, 2026-11-25):*

- **Two implementations agreeing is not either one being correct** — if they share an ancestor, they share its bugs. **Assert against the source artifact, not against another run**, and add a *non-triviality* assertion, because silence compares equal to silence. (`docs/testing.md` §5.ac.)

### §5.ad — A check that passes for the wrong reason

*Handshake round 6, 2026-08-03. Found in `scripts/handshake.py`, the gate that
enforces the handshake protocol — the one detector in the project that had never
been asked §5's own question.*

`--check` validates a received handshake file against ten required sections,
keyed on the section letter. On the fork's round-6 file it reported **one**
problem. There were **three**, and a fourth section passed on a coincidence:

| Section | Reported | Truth |
|---|---|---|
| §J (Questions back) | MISSING | correct |
| §G (Revert-proof) | present | **absent** — "revert" appears zero times; a section was lettered `## G. Asks back` |
| §B (Answers) | present | **absent** — none of `measured` / `read from source` / `unverified` appears |
| §I (Provider contract) | present | present, but credited to the prose *"I wrote, of your continuation-line sweep:"* |

Two distinct defects, and the second is the more interesting:

- **A bare letter at the start of a line is not a heading.** Every required
  section is single-lettered, and English sentences begin with "A ", "I ", "We ".
  The matcher accepted an unmarked letter, so ordinary prose satisfied structure.
- **A letter validates the label, not the subject.** A section the other side
  letters `G` for their own reasons satisfies "§G" while covering something else
  entirely.

**§I is the one to remember, because its verdict was right.** The provider
contract genuinely was in the file. A check that returns the correct answer for
an unrelated reason is worse than one that fails: a failure gets investigated, a
pass gets *cited* — and this one had been cited, in a verification file, as
evidence the round was complete.

**The rule: where a check matches on a label, make it also require the subject.**
The label answers "did they name it", the content answers "did they write it",
and only the pair is a check. Both halves are now in `check_inbound`, and the
regression test reads the committed round-6 file rather than a synthetic one
(§5.u) — the artifact that produced the finding is the artifact that proves the
fix.

A second-order lesson from fixing the tests: `_complete_inbound` built its
"positive control" from `"x" * 300`, which under the new rule is no longer a
complete file — correctly, because 300 characters of filler under a §G heading is
not a revert-proof section. **A fixture that pads with filler teaches the product
that filler counts.** It now pads with each section's own subject.

**The same shape in a step that acts (2026-12-25, TASKS R432).** A test script's `cancel`
closed *the dialog on top* and passed, naming what it had closed: *"cancelled 'Pick a
MusicBrainz release'"*, straight after `open drive`. Three steps closed the wrong window,
each one green, and the run failed a section later at a step that had done nothing wrong.
A step that says "the current one" passes on whatever is there. It now names its subject:
the window the step before it opened, or a failure that leaves the others alone. And its
first reproduction **passed on the broken code**, because the offscreen test display makes
every new window the active one, which a desktop does not (§5.t): the test takes that away.

#### Moved from `CLAUDE.md` (2026-09-26): Can it be satisfied by the wrong thing?

*Verbatim from `CLAUDE.md` at `f5305a7` (section How to stop shipping the next one), moved here when that file was trimmed to its rules and pointers. Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section.*

**Can it be satisfied by the *wrong* thing?** The companion question, and the one never asked of the gate that guards the cyanrip handshake until round 6 found it twice in one file. `handshake.py --check` keyed required sections on a single letter at the start of a line, so §I ("Provider contract") was satisfied by the sentence *"I wrote, of your continuation-line sweep:"* — the contract really was in the file, so the verdict was right and the reason was not; it would have passed with the contract deleted. And §G ("Revert-proof") was satisfied by a section they had lettered `## G. Asks back`, while the word "revert" appeared **zero** times in the document. It reported one problem; there were three. **A check that passes for the wrong reason is worse than one that fails**, because a failure gets investigated and a pass gets cited. Where a check matches on a *label*, make it also require the *subject* — the label answers "did they name it", the content answers "did they write it", and only the pair is a check.

*The 2026-11-16 wording, verbatim from `CLAUDE.md` at `3e2f194a` (How to stop shipping the next one), moved here from §5.bw's former list so the question has one home (R236, 2026-11-25):*

- **Can it be satisfied by the *wrong* thing?** **A check that passes for the wrong reason is worse than one that fails**, because a failure gets investigated and a pass gets cited. Where a check matches on a *label*, make it also require the *subject* — only the pair is a check. (`docs/testing.md` §5.ad.)

#### A value a citation states that the checker never reads (2026-10-15)

*Round 33 lap 6, checking the fork's lap 5 S5, HR-2's first evidence citation.*
HR-2 §6a cites evidence as `<repo>@<commit>:<path>` **with its SHA-256**. Our lap
checker compared the cited file with its manifest ROW, and checked the commit was on
the `evidence` branch, but never read the hash the lap itself wrote. Its green on
the fork's citation took two seconds and said nothing about that hash: a copy with
the last hex digit changed passed too. **The rule: a checker checks every value a
citation states, not only the ones it can look up elsewhere** — an unread quoted
value is decoration, and a lap that writes one is trusted for a check nobody made.
**And the way it was found is the habit: before believing a new check, make it fail
once** on an input changed by one byte. Fixed in `7ac8b5fc`
(`scripts/laplang/check.py`, `_quoted_hash`), held by three tests in
`tests/test_lap_evidence_citations.py`, revert-probed. The fork's checker already
read it (`cyanrip@9e11478:tools/lap-statements.py:608`).

### §5.ae — A gate that reads presence instead of decision

*Handshake round 7, 2026-08-03. The same file as §5.ad, one round later, and the
reason this gets its own section rather than a line in that one: the fix to §5.ad
was applied to `--check`, and this defect was in `--status`. **The lesson had been
learned in the function next door.***

`round_status` reported a round CLOSED when three files existed —
`outbound/round-N.md`, `inbound/round-N.md`, `verified/round-N.md` — and
`--release-gate` is a thin wrapper over it. Round 7's verification file exists and
declares **`**HOLD on d5d12ec`**: a deliberate mid-round lap, at the fork's own
request. `--status` reported:

```
round-7: sent=yes returned=yes verified=yes  -> CLOSED
handshake: every round is closed — release allowed
```

Every word of that is derived correctly from what it measured. It measured the
wrong thing. **A release would have been permitted with the round open**, which is
the one thing the deviation policy names explicitly.

Three properties the fix needed, each of which is its own way to get this wrong
again:

1. **Read the decision, not the artifact.** `state = CLOSED` now requires
   `verdict == "GO"`.
2. **Fail closed on silence.** A verification with no verdict is not a close. The
   tempting shortcut — *treat a missing verdict as GO so the old rounds still
   pass* — reintroduces the whole defect through the fallback. Rounds 1–3 are
   grandfathered **by number**, in a `RETROSPECTIVE_ROUNDS` frozenset a test holds
   to exactly `{1, 2, 3}`, because otherwise "add the round to the exemption list"
   is a one-line close.
3. **Prose about a verdict is not a verdict.** Round 7's opening paragraph says
   *"not a closing GO"*. A matcher scanning anywhere in the text for `GO` reads
   that file as GO — closing the round off a sentence that says the opposite,
   which is §5.ad's §I failure arriving through a different door. The marker is
   anchored to a line start, and `**GONE**` / `**HOLDINGS**` are asserted not to
   match.

**The rule: when a gate's input is a document that states a decision, the gate
must read the decision.** File presence answers *"did someone do the step"*;
only the content answers *"and what did they conclude"*. The two diverge exactly
when the answer is "not yet" — the case the gate exists for.

And the meta-lesson, which is why §5.ad and §5.ae are adjacent: **fixing a
detector's flaw at the call site where you found it leaves the flaw everywhere
else in the same file.** This is CLAUDE.md rule 9's *"enforce a rule across the
codebase, not at the place it was learned"* at the smallest possible scale — two
functions, one module, one round apart.

### §5.af — A promise of completeness that nothing sweeps

*Documentation-currency audit, 2026-08-03. Three maps, all three declared
canonical in prose, all three expired.*

A map is only ever wrong **by omission**, and an omission is invisible in a diff.
Nobody reviews a file for what is not in it. So a document that promises
completeness — *"the canonical annotated index"*, *"one paragraph per module"* —
is a test waiting to be written, and until it is written the promise decays at
exactly the rate the codebase grows.

| Promise | Where | What had gone missing |
|---|---|---|
| *"the canonical annotated index"* | `CLAUDE.md` → `docs/README.md` | `cyanrip-consumer-contract.md`; and `docs/handshake/` — 24 files of binding correspondence — linked from nowhere |
| *"one paragraph per module, no more"* | `PLANNING.md` §2 | **19 of 122** modules, including two `CLAUDE.md`'s own rules name by name |
| the round-by-round record | `docs/handshake/README.md` | every round after the 4th, plus it taught a closing rule that had been superseded |

**The first one is the instructive one, because the fix had already been
attempted — in prose.** `CLAUDE.md` carries a parenthetical saying the list
*"can't drift from it again; it did once."* That is a comment where a check
belongs, and it failed within the cycle.

Three properties a completeness gate needs, each learned from getting one wrong
while writing these:

1. **Require the unit the promise makes, not a weaker one.** `docs/README.md` is
   an *annotated* index, so the gate requires a **table row with a description**,
   not a mention. A document named once in another entry's prose has a resolving
   link — `test_doc_links.py` is perfectly happy — and is still lost to a reader.
   Matching on mentions would have passed with the gap present.
2. **Derive the expected set from the filesystem**, never from a list in the test.
   A hand-kept list is a second map, and it drifts in the same way for the same
   reason.
3. **Scope the converse check narrowly, or it fails on correct prose.** *"No entry
   for a file that is gone"* is right; *"every filename mentioned resolves"* is
   not — `docs/README.md` rightly says *"(Absorbed the former `best-practices.md`)"*
   and `PLANNING.md` rightly discusses `setup.py` as something we do **not** use.
   My first version failed on both, and a gate that fires on correct writing gets
   switched off.

**And the reverse-direction rule for the tests themselves:** a skip-list built for
one question is the wrong input to a different one. `_source_modules()` excludes
`__init__.py` because a coverage sweep should not demand a paragraph for it —
reusing that filter in the *phantom* check made the test report `PLANNING.md`'s
(correct) `__init__.py` entry as describing a deleted module.

#### Moved from `CLAUDE.md` (2026-09-26): Does this document promise completeness? Then it needs a sweep, not a comment

*Verbatim from `CLAUDE.md` at `f5305a7` (section How to stop shipping the next one), moved here when that file was trimmed to its rules and pointers. Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section.*

**Does this document promise completeness? Then it needs a sweep, not a comment.** *"The canonical annotated index"*, *"one paragraph per module"* — a promise like that decays at exactly the rate the codebase grows, and it decays **invisibly**, because a map is only ever wrong by omission and nobody reviews a file for what is not in it. Three such maps were found expired in one sweep (2026-08-03): `docs/README.md` was missing the generated consumer contract *and* the entire 24-file handshake correspondence directory; `PLANNING.md` §2 was missing **19 of 122** modules including two this file's own rules name by name; `docs/handshake/README.md` named one round out of seven and taught a closing rule that had been superseded. The instructive part: `CLAUDE.md` had *already* tried to fix the first one — with a parenthetical saying the list *"can't drift from it again."* **A comment where a check belongs is not a fix.** Derive the expected set from the filesystem, require the unit the promise makes (an *annotated row*, not a mention — a document named once in passing prose has a resolving link and is still lost), and scope the converse narrowly so it does not fire on correct prose. `docs/testing.md` §5.af.

*The 2026-11-16 wording, verbatim from `CLAUDE.md` at `3e2f194a` (How to stop shipping the next one), moved here from §5.bw's former list so the question has one home (R236, 2026-11-25):*

- **Does this document promise completeness? Then it needs a sweep, not a comment.** A map is only ever wrong by omission, so it decays invisibly. Derive the expected set from the filesystem, require the unit the promise makes (an *annotated row*, not a mention), and scope the converse narrowly so it does not fire on correct prose. **A comment where a check belongs is not a fix.** (`docs/testing.md` §5.af.)

### §5.am — A conformance table is run, not read

*Handshake round 7 lap 5, 2026-08-04.*

The cyanrip fork's shared protocol carries a **14-row table** of cases a conforming
gate must refuse, plus one it must allow. We had already written our gate to the
four *principles* those rows express, revert-proven it, and reported it as done.
Turning the table into fourteen tests found a defect immediately:

> **Row 12 — "no round files at all → refuse; an empty record is not agreement."**
> Ours printed *"every round is closed — release allowed"*.

The mechanism is worth stating because it is so cheap: `round_status()` returned a
bare `"no handshake rounds recorded"` line, the gate decided by looking for lines
ending in `OPEN`, that line does not end in `OPEN`, therefore nothing was open. **A
gate satisfied by finding nothing, in the gate whose entire job is not being
satisfied by nothing.**

**Reading the table would not have found it.** Every row read as something we
already did, because at the level of principle we did. The gap was in a *case*.

Two rules follow:

1. **Where a spec offers concrete cases, write one test per case** — in the spec's
   order, named for its row, so a divergence between two implementations can be
   cited rather than argued. A floor test asserting every row has a test keeps that
   true as the spec grows; a skipped row is a divergence nobody can see.
2. **Assert the ALLOW row first.** A gate that can never say yes is a wall, and it
   passes every refusal row in the table. Putting the positive case at the top of
   the file is how that stays honest instead of remembered. (Their observation, and
   it is the reason the table has that row at all.)

**The companion finding, same lap: a format's own documentation is the likeliest
place to trip its parser.** Round files illustrate the header format in fenced
blocks; both projects' gates read those illustrations as declarations. Theirs
compiled an illustrated field into a binary as a fact; ours resolved correctly only
because the illustrated value happened to match the real one — and our suite
asserted the wrong behaviour outright, with a confident comment. **A declaration is
what a file states, never what it quotes.** Three bait shapes exist (indented,
prose, fenced) and each project had independently found two of the three.

### §5.ah — A detector's input can be pinned by design, and then it detects the design

*Real hardware, 2026-08-05, b8 + cyanrip `f5e11ba`, the Police baseline disc.*

Two user-visible bugs, one cause, and the cause is not in either detector — it is in
the **signal both were reading**.

The stall detector watched the album progress fraction: no meaningful step for 180 s
means the drive is wedged on a scratch. The ETA divided the remaining fraction by
that same fraction's recent rate. Both are sound. But `_overall_from_track` maps a
track's progress into a span of the album, and `_bump_overall` refuses to let the bar
regress — so **a secure re-read, which reads the same track again, pins the album
fraction for its entire duration by construction.** Ten minutes of it, twice, in one
rip. The artifacts say it plainly, in the same seconds:

```
01:38:57 WARNING rip stalled: no forward progress for 3m 2s at 21.7% (track 3)
                 — the drive is stuck on a hard-to-read spot
01:38:50 DEBUG   cyanrip │ Ripping track 3, progress - 52.29%
01:38:55 DEBUG   cyanrip │ Ripping track 3, progress - 54.50%
```

and the ETA, off the same pinned fraction: 54m → 1h5m → 1h50m → 3h15m → **5h40m in
70 seconds**, on a disc with 22 minutes to go. So: a healthy disc reported as
scratched, and a countdown that quintupled while nothing was wrong.

Four lessons, each of which cost something:

1. **Ask what pins your input, not just what your logic does with it.** Both
   detectors were reviewed, tested and correct. Neither review asked *"is there a
   normal, designed condition under which this input stops changing while the world
   does not?"* — and the answer was a headline feature of the product.
2. **A monotonic display value is not a measurement.** `_bump_overall` exists for a
   real UX reason (a bar must not go backwards). The moment a *display* value became
   the input to two *inferences*, the clamp stopped being cosmetic. Derive
   measurements from the raw signal; clamp only on the way to the screen.
3. **The fix for "my signal went quiet" is a second signal, not an exemption.** The
   tempting fix — suppress the stall detector during a re-read — passes the test that
   the false alarm is gone and silently reintroduces the hours-long undetected hang
   the detector was written for. Taking cyanrip's own per-operation percentage as a
   second witness and firing only when *neither* has moved makes the detector
   strictly **more** sensitive. `test_a_genuinely_wedged_drive_is_still_reported_stalled`
   is the converse guard, and it exists because the exemption would have passed
   without it.
4. **A trace that goes quiet during the interesting part is not a trace.** Only the
   branch that made a fresh rate measurement recorded an `eta_trace` sample — the
   hold and stall paths returned early, with a comment reasoning that "holding is the
   absence of a computation." That reasoning cost the analysis of this bug: the
   shipped trace has a **541-second and a 400-second hole**, both landing exactly on
   the minutes the estimator was misbehaving, so its peak reading could not be
   explained from the artifact meant to explain it. Every branch records now, each
   labelled with a `state` — the labelling is what keeps a re-shown estimate from
   reading as a measurement, which is the honest version of what the early return was
   trying to protect.

**And a floor caught a floor.** The regression test for the rate window asserts that
the discarded points would still have been *inside* the 90-second window — otherwise
ordinary pruning, not the fix, explains their absence. Written first as
`clock.now - 600.0`, which is not the elapsed time at all (the fake clock starts at
10 000), it compared ~8800 against a 90-second bound and could never fail. It fired
only because the sibling assertion made the arithmetic visible. Compute a derived
quantity **once, in a named helper**, especially inside a check whose whole purpose is
to not be vacuous.

#### Moved from `CLAUDE.md` (2026-09-26): What pins my input?

*Verbatim from `CLAUDE.md` at `f5305a7` (section How to stop shipping the next one), moved here when that file was trimmed to its rules and pointers. Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section.*

**What pins my input?** Different question from "is my logic right", and the one nobody asked of two correct detectors. The stall detector and the ETA both read the album progress fraction; a secure re-read replays a track the bar has already counted and `_bump_overall` refuses to regress, so that fraction is **frozen for the whole re-read by design**. Both then described the design: a healthy disc reported as *"stuck on a hard-to-read spot (a scratch or smudge)"*, twice in one rip, in the same seconds its own log shows a steady 1× read — and an ETA that went 54m → 5h40m in 70 seconds with 22 minutes left (2026-08-05, b8; `docs/testing.md` §5.ah). Two corollaries: **a monotonic display value is not a measurement** (the clamp is there so a bar never goes backwards — the moment it became the input to an inference it stopped being cosmetic), and **the fix for a signal going quiet is a second signal, not an exemption** — suppressing the detector during re-reads passes the false-alarm test and silently restores the hours-long undetected hang it was written for.

*The 2026-11-16 wording, verbatim from `CLAUDE.md` at `3e2f194a` (How to stop shipping the next one), moved here from §5.bw's former list so the question has one home (R236, 2026-11-25):*

- **What pins my input?** Different question from "is my logic right": a correct detector fed an input that is frozen *by design* reports the design. **A monotonic display value is not a measurement**, and **the fix for a signal going quiet is a second signal, not an exemption.** (`docs/testing.md` §5.ah.)

### §5.ai — A convention is a checker, and the checker sweeps the surface

*The Settings dialog, 2026-08-06. Raised by a person reading a screen, not by any test.*

Five dropdowns in one dialog offered their options five different ways: an em dash in
one, a lowercase parenthetical in another, a bare `Embed in FLAC` with no descriptor at
all, `WavPack (.wv)` and `Fixed speed (advanced)` using the same round bracket for two
unrelated jobs, and two naming presets separated by **two spaces**. No individual label
was wrong. The *set* was, and only a human comparing them noticed — which is exactly the
class of defect no assertion in the suite was positioned to see.

**Two things generalise past dropdown text.**

**1. The unit of enforcement is the constructed surface, not a table of known items.**
The obvious test is a list: *these are the option labels, and each conforms.* That test
is correct on the day it is written and wrong the first time somebody adds a sixth combo
— **wrong by omission, which nobody reviews for** (the same shape as §5.af, arriving
through the UI instead of through a document). So `tests/test_option_labels.py` walks
`vars(dialog)` for every `QComboBox` the real dialog owns and checks every item of each,
with floors (`>= 5` combos, `>= 18` labels) so *finding nothing* cannot read as *all
conformed*.

**2. A checker for human-readable text is unusually easy to satisfy with the wrong
thing**, and three attempts proved it in one sitting:

- **A blanket skip.** "Ignore any word containing a bracket" makes
  `(accuraterip + ctdb)` pass. Fix: strip the brackets and check the words inside — the
  bracket is punctuation, not an exemption.
- **A first-letter check.** `word[0].isupper()` passes `Best-quality`. Fix: split
  hyphenated compounds and check each half.
- **A free-text field.** An unconstrained trailing `[Qualifier]` is just a second
  descriptor, so the inconsistency comes back through the annotation. Fix: close the set.

**Non-vacuity is asserted, not assumed.** A separate test requires all **19** verbatim
pre-rename labels to *fail* the checker. Without it, a future change that loosened the
checker until it accepted anything would leave the sweep green — the sweep proves the
labels match the checker, and only this pins that the checker means something. The
strings are pasted rather than derived from git history for the same reason a fixture
should not be generated by the thing it tests (§5.ab).

**And an exemption written down is not the same as a rule not applied.** The drive
picker's `(no drives found)` is a placeholder, not an option; `is_placeholder()` names
that in code and a test asserts the placeholder is *recognised* while still *failing* the
label check — because implementing the exemption as "the checker accepts parenthesised
strings" would have quietly exempted every badly-named label too.

### §5.aj — The runner is a stand-in too, and the permissive one is the one you type

*The v0.6.12 release CI, 2026-08-17. Found by CI, which is the only thing that was
running the real invocation.*

`tests/test_round_digest.py` opened with `from scripts import round_digest as rd`. It
collected cleanly every time it was run locally and raised `ModuleNotFoundError: No
module named 'scripts'` on all four CI Pythons, at the **collection** stage — so the
release branch's `test` job was red in 16 seconds with the other five jobs green.

The mechanism is one line of CPython behaviour: `python -m pytest` prepends the cwd to
`sys.path`, the `pytest` console script prepends nothing. At the repo root that makes
every non-package directory here — `scripts/`, `build/` — an importable implicit
namespace package under the first runner and invisible under the second. Reproduce CI's
import path locally with **`PYTHONSAFEPATH=1 python -m pytest`**.

**Why this belongs in §5.t's family rather than beside it.** §5.t is about a *fixture*
that does the product's job, so the suite is green while the product is broken. This is
the same shape one level out: the **invocation** is a stand-in for CI's, and it is the
more permissive of the two. That asymmetry is what makes it dangerous — the permissive
runner is the one a human types, so the defect is invisible until CI or a contributor
with a different habit runs it. Ask of a local green run the same question §5.t asks of
a fixture: *what does my stand-in do that the real thing does not?*

**The guard is a sweep, not a fix to one file** (§5.o). `test_harness_fidelity.py`
derives the suspect set from the filesystem — every repo-root directory with no
`__init__.py` — and AST-walks every `tests/*.py` for a top-level import of one, rather
than hard-coding `scripts`. Floors on both sides, because either half can go vacuous
independently: `>= 40` test modules examined so a broken glob cannot read as *nothing
imports badly*, and a converse test requiring `>= 5` modules to still load a script by
file location, so the check cannot pass trivially on the day the established idiom
erodes. Verified by reverting the import and watching the guard name
`test_round_digest.py:23`, with the revert asserted to have landed before the run was
believed (§5.s).

**The near-miss worth recording.** The suite had already been run green under the fixed
import — under `python -m pytest`. Had the guard not been written as a sweep, the same
command would have gone on vouching for the same blind spot.

### §5.al — Two surfaces answering one question by different keys will disagree

*The one-click ripper install, 2026-08-18. Found by adversarial review of a diff that
had already been through a full suite, a typecheck and ten green CI checks.*

Whether a cyanrip build is *"one our record approves"* was computed twice:

| surface | key | when it runs |
|---|---|---|
| `ripper_offer.evaluate_offer` | the manifest's **round label** — `round_closed and handshake_round <= APPROVED_BY_ROUND` | when we offer the install |
| `handshake_approval.approve_ripper` | the **build tag** — `platterpus-fork-g<FORK_PIN>` | on every rip, into the report, the log and the EAC export |

Both readings are defensible in isolation. They are not the same question **in this
project**, and the record says so out loud: `APPROVED_BY_ROUND` names the newest closed
round that approved *the pin we install*, and rounds 9, 10 and 11 each closed against a
commit that is not `FORK_PIN`, because reviewing a pin and installing it are separate
acts. So every head the fork labelled with a round we had closed was presented as
approved, offered on one click with *"nothing to weigh"*, and then reported `unapproved`
by the very next rip. Four real cases reproduced it — including `422d12a`, which the
fork had **withdrawn** for failing its own tests.

**What makes this class dangerous is that neither surface is wrong on its own.** There
is no assertion to add to either one; a test of the offer passes, a test of the approval
passes, and the defect lives strictly in the *relation*. The suite was green.

Three things follow, in order of how much they buy:

1. **One predicate, N callers — and the caller delegates rather than restating.** The
   fix is `handshake_approval.approves_commit`, which `_tag_is_approved` backs and
   `approve_ripper` also calls. Not "both compute the same thing"; literally the same
   function. `ripper_offer._approves_commit` is a one-line pass-through that exists so a
   future edit has to *replace a call* rather than tweak an expression.
2. **Where the two could differ, the one that reaches an archival record wins.** The
   shared predicate uses exact tag equality, not the prefix-tolerant `same_commit`,
   because a prefix match would let the offer promise an approval the rip-time check
   must refuse. Pick the stricter key deliberately and say why.
3. **Test the relation, not the two sides.** The regression test asserts
   `offer.auto_installable is (approve_ripper(banner).verdict == "approved")` for the
   same build — a property no test of either module alone can express.

**The smell to grep for:** a comparison against a *label* the other side supplies (a
round number, a channel name, a version string, a `round_closed` flag) standing in for
a comparison against the *identity* our own record keyed on. Ask: *if the other project
relabelled this without changing the artifact, would my answer change?* If yes, the
label is not the key.

### §5.ak — A bug can be masked by a smaller bug, so a fix makes new states reachable

*The ripper offer, 2026-08-18. Found by answering "what new state does this fix
create?" in a commit message, which is the only reason it was found at all.*

`_up_to_date_offer` rendered the **channel head's** version string against the
**installed** commit and described it as *"the newest published on the stable
channel"*. Every field in that sentence was read from a real object; the sentence was
false. It reports one build's version number as another build's identity.

**It was unreachable, and it was unreachable for the wrong reason.** Getting there
requires a build that is ahead of the channel being asked about — a beta build while
Settings say stable. Placing such a build requires knowing its release sequence, and
the sequence came only from a hand-maintained map in this repo, which by construction
cannot list a release newer than itself. So the code could never *get* to the state
where it would have lied. The larger defect (refusing to place a newer release at all
— the thing a user actually reported) was **hiding** the smaller one.

That is the generalisable part, and it inverts the usual intuition about risk:

> **A correctness fix expands the state space.** States the old bug made unreachable
> become reachable, and nothing has ever executed them. They are not regressions
> introduced by the fix — they are pre-existing defects the fix *exposes*, which is
> worse in one specific way: they arrive already believed-in, in code that has been
> in the tree for weeks and has a passing test suite behind it.

So the question `CLAUDE.md` asks — *what new state does this fix create, and what
tests that?* — is not only about state the fix **adds** (a cache, a guard, a
precondition). It is also about state the fix **unblocks**. Ask, of any fix that makes
a function answer where it used to decline: *what does the code downstream do with the
answers it never used to receive?* Then go and read those branches, because no test
covers them — a branch nothing could reach is a branch nobody wrote a case for.

**The check.** `test_a_build_ahead_of_the_channel_does_not_borrow_the_heads_version`
asserts the negative directly — `f"{stable_row.version} (abc1234)" not in detail` —
rather than asserting the new wording, because the wording is ours to change and the
mis-pairing is the defect. It sits beside a control test
(`test_without_the_manifest_source_that_build_is_a_mismatch`) that passes with the fix
reverted, so the pair distinguishes "the new source works" from "the suite is green".

### 5.ag — An implemented capability is not a capability either (added 2026-08-06)

§5.p is about a capability the docs claimed and the code lacked. This is the step
before it: the code had the capability and **nothing could reach it**.

`src/platterpus/uiscript/` — the unattended-batch scripting subsystem the
maintainer asked for by name — shipped complete: a parser that never raises, a
closed vocabulary table, a `QTimer` runner, a transcript renderer, and 59 passing
tests. It shipped with **no menu item, no dialog and no CLI flag**. The whole
detection is one command:

```sh
grep -rn 'uiscript' src/ --exclude-dir=uiscript      # -> nothing
```

Two things make this worse than an ordinary gap. First, the **tests were green**,
because a subsystem's own tests import it directly — they measure the subsystem,
never its reachability. Second, the **changelog announced it**, so every later
reader (including the next session) had a written statement that the feature
existed, and no reason to check.

The same sweep found the second instance immediately: `rig_session.sh`, the
unattended hardware harness, lived in `scripts/` — present in the git repository
and in nothing that ships. The person who runs it has an AppImage, and the rig
sheet's instruction was, verbatim, `bash ~/path/to/Platterpus/scripts/rig_session.sh`.
It had a smoke test asserting the script's *content* and nothing asserting a
built Platterpus could find it.

**What to do about it, concretely:**

- **For a new package**, assert an import from outside it. If nothing outside
  imports it, it is not wired.
- **For a shipped data file**, assert against the *packaging metadata*, not the
  filesystem — `tests/test_rig_session_reachable.py` reads
  `pyproject.toml`'s `[tool.setuptools.package-data]`, because a file that exists
  in a checkout and is absent from the wheel is exactly the failure, and a
  filesystem check cannot tell those apart.
- **For a user-facing route**, assert it appears where the user would look —
  `--help` text, a menu action, a Settings row.
- **Give the assertion a floor.** `assert "--rig-session" in help_text` passes
  against an empty string under a broken capture, so assert the capture is
  non-trivial first.

**The generalisation, and it is the useful part:** this project's checks are good
at asking *"is this correct?"* and had nothing asking *"can anyone get to it?"*
Both a documented capability and an implemented one can be unreachable, and
unreachable is indistinguishable from absent to the only person who matters.

### 5.an — A gate that picks its subject by chance is not a gate (added 2026-08-06)

§5.aa is *a gate in the wrong place*. This is a gate in the right place, asking
the right question, **of a document chosen by directory iteration order**.

`tests/test_fork_source.py::test_the_pin_is_the_one_the_newest_closed_handshake_round_verified`
stops the setup wizard building a cyanrip commit no closed handshake round
approved — one of the load-bearing checks in the whole seam. It read:

```python
verified = sorted(dir.glob("round-*.md"),
                  key=lambda p: int(re.search(r"round-(\d+)", p.name).group(1)))
newest = verified[-1]
```

Every `round-07-lap-NN.md` file yields the same key, `7`. Python's sort is
stable, so the tie is broken by `Path.glob`'s order, which is `os.scandir`'s,
which is the filesystem's. **"The newest verification" was whichever lap the
directory happened to list last.** It named the right commit for eight
consecutive laps and then a ninth was added and it did not — and the only reason
anyone looked is that CI went red.

Three things to take from it:

- **A non-total sort key makes "the newest" a coin flip.** The shared
  `sort_key` in `scripts/handshake.py` already existed, is `(round, lap, stem)`,
  and says in its own docstring that a non-total key *"makes 'the newest file'
  depend on directory iteration order, which is the class of thing that decides a
  release gate differently on two machines."* The test imported that module for
  something else and then hand-rolled its own ordering anyway. **Sharing a
  definition only helps if the caller uses it.**
- **Read the test's name as a specification.** It said *newest CLOSED round*; the
  code said *newest file*. Those differ exactly when a round is open — which is
  the only time the check matters, because an open round's laps are not
  approvals. The name was right and had been right the whole time.
- **A check that has been green for months is not thereby correct.** This one had
  never once evaluated the document it claimed to. Give a gate a companion test
  that asserts *which subject it examined*, not only what it concluded — the
  conclusion can be right for a reason that will not survive the next file.

### §5.ao — A number read from a run still in flight is the fast tail, not the range

*The CI apt timeout, 2026-08-18. Caught by the run finishing before the commit was
pushed, which is luck, not method.*

Four matrix legs of one commit ran the same `apt-get` step. Two finished quickly and
two were still going, so the timeout for a new bound was calibrated against the two
observations available: **13s and 32s**. 75s per call looked generous — nearly 2.5×
the slower of them.

When the run completed, the four durations were **13s, 32s, 73s and 103s, every one a
success.** A 75s per-call bound sits *inside* the healthy range. The fix written to
stop a 20-minute stall would have begun killing a slow-but-working install, and in the
bad case failed a step that had been passing.

**The sampling error is structural, not careless.** Jobs that finish first finish first
*because* they are fast. Reading an in-flight population therefore reads its fast tail
with certainty — the slow observations are precisely the ones still missing, and their
absence is what makes the sample look tight. The error is systematically in one
direction, and a bound derived that way is always too tight, never too loose.

This is `CLAUDE.md`'s *"did I verify this where it could have failed?"* arriving from a
new direction. There the conditions guaranteed the invariant; here the conditions
guaranteed the *sample*.

What to do instead:

- **Close the population before quoting it.** Wait for the run, the matrix, the batch.
  If you cannot, state the qualifier in the number itself — *"≥73s across the 2 of 4
  legs that had finished"* is honest and unusable as a bound, which is the point.
- **Ask which observations are still missing, and whether they are missing at
  random.** In any race-to-finish population they are not: the missing ones are the
  extreme ones.
- **Separate the two distributions you are choosing between.** Healthy ran 13–103s;
  stalled ran 1200s+. A bound belongs in the gap, and the gap is only visible once both
  ends are measured. Write the arithmetic into the comment so the next reader can
  re-check it against a later sample rather than re-deriving it.
- **Record the count, not just the value.** "240s, from 4 of 4 legs (13/32/73/103s)"
  carries its own provenance; "240s" does not, and silently drops the qualifier the
  first time it is quoted onward — the same decay as §5.u.

#### Moved from `CLAUDE.md` (2026-09-26): Is the population I measured closed?

*Verbatim from `CLAUDE.md` at `f5305a7` (section How to stop shipping the next one), moved here when that file was trimmed to its rules and pointers. Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section.*

**Is the population I measured closed?** A number read from a run still in flight is its **fast tail**, not its range — jobs that finish first finish first *because* they are fast, so the observations still missing are systematically the extreme ones, and the sample looks tighter than the truth in one predictable direction. A CI timeout was set to 75s against the two matrix legs that had finished (13s, 32s); the completed run measured 13/32/**73/103**s, all successes, so the bound written to stop a stall sat inside the healthy range and would have killed a slow-but-working step (2026-08-18, `docs/testing.md` §5.ao). Close the population before quoting it, or put the qualifier *in* the number — *"≥73s across 2 of 4 legs"* is honest and unusable as a bound, which is the point. And record the count beside the value, or the qualifier is dropped the first time it is quoted onward. **And it applies to DELEGATION, which is the form that looks immune to it.** *"Ask the surface that knows"* is the standard fix here for a value that goes stale — but a delegate can only answer over its own population, so if the answer is outside that population the delegation is confidently wrong instead of merely old. The acceptance script's header sent an operator to the in-app ripper check with *"take whatever offer it makes"*, having argued in its own comment that this *"cannot go stale, because it delegates to the surface that knows"*; that surface computes its offer from the **fork's release manifest**, so it can only propose builds the fork has *published*, and round 16 opened on a commit they nominated and never released. Its most honest answer became *"your build is current"* — true of the manifest, and not the build the run demands — which ends an overnight run four seconds in. Third time that same abort was reached, and the first two were values going out of date while this one never held the value (2026-09-07, `docs/archive/session-log-to-2026-10-15.md`). So of any delegation ask: *what is this surface's population, and is the answer I need inside it?*

*The 2026-11-16 wording, verbatim from `CLAUDE.md` at `3e2f194a` (How to stop shipping the next one), moved here from §5.bw's former list so the question has one home (R236, 2026-11-25):*

- **Is the population I measured closed?** A number read from a run still in flight is its **fast tail**, not its range. Close the population before quoting it, or put the qualifier *in* the number and record the count beside it. **It applies to DELEGATION too:** *what is this surface's population, and is the answer I need inside it?* (`docs/testing.md` §5.ao.)

### §5.ap — Asking for a thing is not having it: the asynchronous seam a step can outrun

*The rig run of 2026-08-18, app 0.6.16. `pass=50 fail=8`, and all eight are one line.*

`pick-release` chose a MusicBrainz release, called `dialog.accept()`, and recorded
**PASS**. The next step, `expect-tracks 3`, reported *"found 0"* — **124 ms later**.
Then `select-tracks` found nothing to select, `rip` found the Start button disabled,
and `cancel-rip` found no rip running. Four failures, twice, in two sections.

Nothing was broken about the release picking. `MainWindow._fetch_release_detail`
*emits* to the MusicBrainz worker thread rather than calling it, so accepting the
dialog is the moment the work is **requested**, not the moment it is **done**. The
tracks arrived a network round-trip later and were on screen the whole time the
transcript said they were absent — confirmed from the operator's own screenshots,
which show a full track table and an enabled "Start rip".

**Three things to take from it, in order of how much they generalise.**

**1. A verb that ends at a request has invented its own definition of done.** The
predicate `_try_pick_release` was written as *"did the dialog close?"*, which is a fact
about the dialog. The step's actual claim is *"the release is applied"*, which is a
fact about the window. Whenever those two differ by a thread hop, the step passes
early and every step after it inherits a state that has not arrived. Ask of any step
that drives an async subsystem: **what would still be false one millisecond after I
return True?**

**2. The asymmetry is the tell, and it was in the docstring.** That same method's
*other* branch — the one for a disc with only one candidate, where no picker appears —
already refused to pass on an empty track table, and its docstring explained why at
length: *"a picker that never appears is a PASS, and that needs justifying… it is only
accepted alongside positive evidence."* The rule was written down, argued for, and
applied to one of the two branches. This is §5.o (*enforce a rule across the codebase,
not at the place it was learned*) at its smallest possible scale: **the two halves of
one function.** When a method takes a principled stance in one branch, read the other
branch and ask whether the stance holds there too — it usually should, and the branch
that skipped it is where the bug is.

**3. The fixture was already in the post-fetch state, so no test could see it.** Every
existing `pick-release` test used `_TrackTable()`, which constructs itself with **14
rows**. The stand-in was permanently in the condition the product reaches only after a
successful network fetch, so the empty→full transition — the entire subject — did not
exist in the harness. This is §5.aj and `CLAUDE.md`'s *what does my stand-in do that
the real thing does not?*, and the answer here is unusually blunt: **it started at the
end.** The regression test uses a table that starts empty and is filled by the test on
cue, which is the only shape that can express the race.

**Method note.** The wrong diagnosis was reached first and it looked solid: the disc
panel read *"4 matches found — pick one"* in every snapshot through the end of the run,
which reads exactly like a release choice that never applied. It was a second, separate
defect — the panel's label was never updated after a pick — and believing it would have
sent the fix into the MusicBrainz layer. The screenshots settled it. *Two symptoms with
one plausible common cause are still two symptoms* (`CLAUDE.md`: *did I reproduce the
symptom, or only explain it?*).

**4. The same gap in a log line cost three runs (2026-12-24, TASKS R346).** The app
logged *"preferring XWayland"* when it **asked** for it, and nothing when Qt chose
something else. A restart after an update handed the new copy `DISPLAY=0` for `:0`,
Qt fell back to native Wayland, and there every window we open takes the keyboard.
The run's record named the window that took it, so from 2026-12-15 the window was the
suspect, and it was right all along. What settled it was not more reading of the
window manager: it was laying the good run beside the bad ones and asking what
differed **before** the symptom (a start from the menu, against a restart after an
update). So: where a dependency chooses, log its **choice** beside our request
(`window_system.report_in_use`), and when a fault comes and goes between runs,
compare how the runs *began* before explaining the moment it shows. The fix has two
halves for the same reason: the old version builds the environment the new one
starts in, so the new one also has to repair what it is given.

### §5.aq — One field, two opposite requirements: the value another feature is *supposed* to destroy

*Rig run of 2026-08-19, app 0.6.17. Two failed steps, and the damage was in the
file system rather than the transcript.*

`(ripper)` expands a script's album title to the installed ripper's build tag, so a
two-pass session writes two folders instead of pass 2 landing on pass 1. It read
`ScriptRunner._last_cyanrip_output`. That field has a **second, deliberate
requirement**, added two weeks earlier for a good reason: it is **invalidated on
every new `cyanrip` step** — a refusal, a timeout, a different command — so
`expect-cyanrip` / `expect-exit` can never grade a subject two commands old (§5.an).

Both requirements are correct. They are incompatible on one field, and the
assertion half won by being written second. Section C's cache probe timed out, the
timeout path wrote its own error text into the slot, and both `album … (ripper)`
steps in section D and E failed with *"no build tag has been captured yet"* — twenty
minutes after section A had captured it.

**The consequence was not the two failed steps.** With the placeholder refused, the
rip used the **default album title**, so section D's cancelled rip and section E's
recovery rip both targeted the disc's real album folder. That is what produced the
overwrite prompt the maintainer reported as *"that doesn't seem right"*: the dialog
was correct, the folder collision was real, and the cause was three sections
upstream in a field nobody had connected to it.

**The question this adds** — a sibling to `CLAUDE.md`'s *what pins my input?*, which
is about an input frozen by design:

> **What else WRITES to the field I am reading, and does it write for a reason I
> would not want to override?**

If the answer is "another feature clears it on purpose", you have two facts sharing
one slot and you need two slots. The tell is a lifetime mismatch stated in the
field's own docstring: `_last_cyanrip_output` documents itself as *the last*
invocation's output, and ripper *identity* is a property of the installed binary,
which does not change per command. A value whose natural lifetime is the run cannot
live in a field whose contract is per-step.

**Testing note — the fixture was writing the field the reader read.** The existing
`(ripper)` tests set `runner._last_cyanrip_output = banner` directly. That is
`CLAUDE.md`'s *what does my stand-in do that the real thing does not?* in its most
literal form: the helper bypassed the absorber, so it would have kept passing
against a build where nothing populated the latch at all. The regression test plays
a real `_CyanripJob` through `_service_cyanrip`, and asserts **survival** rather than
expansion — a fresh banner expanding proves nothing about a banner surviving the
traffic that follows it.

**And a recurrence worth naming.** The section-C note this run invalidated was
itself a *correction*, written 2026-08-18, which fixed a genuine hardware hazard
(`-O` overread vs the fork's `-x` cache probe) and closed by asserting the probe
"costs SECONDS". That half was a guess, and it is the half that cost the session:
`-x` measures the cache and then rips the whole disc. `CLAUDE.md` already carries
*did a correction get less scrutiny than a claim?* — this is its second instance in
two weeks, which makes it a pattern. A correction arrives with the authority of
having been researched; the parts of it that were not researched arrive wearing the
same authority.

### §5.as — A report that is accurate word-by-word and wrong in kind

Two findings from one rig run (2026-08-20), same shape, different subsystems, and
both were sentences where **every clause was true and the message was false**.

**One.** A cancelled rip's cyanrip log has no `Log FUN512:` footer, because the
signature is written last and the ripper was killed before it got there. The
verifier saw a non-zero `--verify-log` exit and reported *"it does not match its
own FUN512 checksum, so it is not a faithful record of this rip and must not be
treated as archival evidence"* — at ERROR, and into the report's `issues[]`. The
log genuinely is not a complete record, and `--verify-log` genuinely refused it.
But *"does not match"* asserts a **comparison that never happened**, and the
difference is the whole finding: a mismatch says somebody altered an archival
record, an absence says the ripper died mid-write. One is an incident; the other
is Tuesday.

**Two.** `rig-check` reported *"parsed <log> to ZERO tracks — a parse that finds
nothing is not a parse that found nothing wrong"*. The floor is correct and was
added for a good reason (§5's recurring *can this check be satisfied by finding
nothing?*). It had simply never checked its **subject**: the cancel landed 91 s
into track 1 of a paranoia-max rip, so the log legitimately ended at its `Tracks:`
header and zero was the honest count.

**The generalisation, which is the part worth keeping.** We have a well-worn rule
about a check that can pass for the wrong reason. Its mirror image costs just as
much: **a check that can FAIL for the wrong reason.** A false FAIL does not merely
waste an investigation — it *devalues every other FAIL in the same manifest*,
because the reader learns that a red line here might be nothing. On this run the
two false reports were **both** of the run's two failures, so the entire failure
set was noise and the real result (the drive was released after the cancel — the
question four rig sessions had failed to answer) was the thing nobody was looking
at.

So, of any negative verdict, ask the question we already ask of positive ones:
*what are the distinct conditions that produce this message, and do they mean the
same thing?* If two of them do not, they need two messages. And where the
distinguishing evidence sits **in the artifact itself** — a `Log FUN512:` line
that is present or absent; an `outcome.status` field one directory away — read it
rather than collapsing the cases.

Two corollaries carried over from rules that already existed and applied here:

* **Derive the discriminator from the artifact, not from the dependency's prose.**
  The easy fix for the first finding is to match cyanrip's *"No FUN512 checksum
  found"*. That is precisely what the fork's lap-12 J4 asked us not to do — the
  string is genopt's and one upstream sync from changing. Our own parser already
  knows what the footer looks like; use that.
* **An excuse must require positive evidence.** Skipping the zero-track check
  when a rip *might* have been cancelled would have converted a noisy check into
  one satisfiable by finding nothing. The skip is gated on the report actually
  saying cancelled, with two independent witnesses, and absent that evidence the
  FAIL stands.

### §5.at — The advice a failure prints is code, and it can carry the bug

`wait-for-rip`'s message was excellent: it noticed the app was blocked on a modal,
named the dialog, explained that the rip had been requested but no worker existed
yet, and then said what to do — *"Answer it in the script (`ok` / `cancel`)
between `rip` and this step."*

That last clause was wrong, and wrong in the same way as the defect it was
diagnosing. `rip` only *requests* the start, so the confirmation appears a beat
after it returns; `ok` acts on whatever is on top at the instant it runs and fails
when nothing is. Following the advice literally produces an intermittent *"no
dialog is open"* — which is the §5.ap asynchronous-seam defect, re-emitted by the
very message written to help. (Measured: reverting the new verb to a bare
`_dismiss` reproduces exactly that line.)

The lesson is not "write better prose". It is that **a remediation string is a
recommendation the reader will execute**, so it is subject to the same review as
the code path it describes — including *would this work if the thing it mentions
is asynchronous?* A diagnosis that ships a broken fix is worse than one that
stops at the diagnosis, because the reader trusts it and spends the next run
finding out. Where the app can name the exact line to add, it should quote the
real values it already has (the blocking dialog's actual title) **and** say why
the tempting shorter form is wrong, so the next reader does not simplify it back
into the bug.

### §5.au — A passing check and an absent check have the same signature, so "it is inert" needs a deliberate failure

**2026-08-20.** A local suite run with `--cov=platterpus --cov-report=term
--cov-fail-under=91` printed `4335 passed, 16 skipped … in 320.06s`, exited `0`,
and showed **no coverage table at all** — no `TOTAL` row, no *"Required test
coverage of 91%…"* line, zero matches for `cov|TOTAL|Required` across the log.

There was a mechanism ready to explain it, and it was a good one: `conftest.py`
ends the session with `os._exit(status)` to dodge a PySide teardown abort, so
pytest's epilogue is cut short — therefore the floor is never evaluated and
`--cov-fail-under` is silently inert locally. That accounts for every symptom.
It was written into `TASKS.md`, cited in a commit message, and used to retract
two earlier commit messages as overstatements.

It was wrong. Two commands:

```
$ ls -la .coverage && python3 -m coverage report | tail -1
TOTAL   18808   1416   5060   423   91.51%
$ pytest tests/test_app.py --cov=platterpus --cov-fail-under=100; echo $?
ERROR: Coverage failure: total of 20 is less than fail-under=100
1
```

The data file is written, the number is 91.51% against a floor of 91, the gate
is enforced through the exit code, and it announces its own failure. The
`conftest.py` comment said all of this in those words the whole time: only
pytest-cov's *printed* table is skipped, and only on a passing run, because
`os._exit` fires before the plugin prints.

**The transferable part.** The observation was *exit 0, nothing to look at*. That
is what a **passing** gate produces. It is also what an **absent** gate produces.
The signatures are identical, so the observation carried no information about
which one it was, and every inference drawn from it was unfounded — however good
the mechanism sounded. This is the *"can this check be satisfied by finding
nothing?"* rule turned around and pointed at the reader: **I** was the check, and
I read a pass as an absence.

So: **to claim a check is inert, make it fail on purpose.** An impossible
threshold, a deliberately broken input, a reverted fix — the same move this
project already requires of a new test (*would this fail if I reverted the fix?*),
owed equally to a claim *about* a check. A gate only demonstrates it is alive by
refusing something.

Two corollaries, both paid for here:

- **Read the comment before theorising about the code.** The correct answer was
  in a comment one screen above the `os._exit` call, written by whoever made the
  trade-off deliberately. A mechanism invented from the outside will sometimes
  beat the author's own note, and this was not one of those times.
- **A retraction is a claim and gets the same scrutiny.** Retracting a true
  statement for a false reason is not the safer error: it puts a wrong correction
  into the permanent record, where it reads as the *more* careful of the two
  statements and is that much harder to dislodge. Same shape as §5.ad's *"did a
  correction get less scrutiny than a claim?"*, arriving from the inside.

The one thing genuinely worth fixing is small and is diagnosability, not
correctness: `pytest_sessionfinish` already reaches into the terminal reporter to
print the test summary itself, precisely because losing it made a red run
undiagnosable. The coverage table deserves the same treatment — a run that shows
its own number is a run nobody has to infer one from, and inferring one cost two
successive wrong records. Done: `conftest.print_coverage_report`, pinned by four
tests in `tests/test_harness_fidelity.py` — three on the helper and one AST check
that `pytest_sessionfinish` actually *calls* it, because the first three pass
whether or not anything does.

### §5.ax — The apology nobody audited: a generous cause produces the wrong fix

*2026-08-21, cyanrip round 12. A retraction of a retraction, and the second one
was mine.*

The fork opened round 12 with a `HANDSHAKE-BREAKING` notice stating that our
`SUPPORTED_SCHEMAS` allowlist would reject their new diagnostics-record schema.
It does not — that constant is a `frozenset[int]` over their *release manifest*,
nothing here reads a diagnostics schema string, and a rip never sends `-j` at all.
They promoted a question to `BLOCKING` on it.

In reporting the correction I offered to **share the blame**: our own round-11 lap
had written *"when we next widen `SUPPORTED_SCHEMAS`"* without naming the
document, so — I wrote — a name collision plus one unqualified sentence was
"sufficient explanation", and "half of it is ours."

**They refused the excuse, and they were right.** They opened all three sentences
and reported that every one sits in unambiguous release-manifest context. Checked
here afterwards: mine (`verified/round-11-lap-04.md:95`) sits four lines below a
paragraph about `meson_options`, per-row `build`, and *"a live refusal window on
yours"*; theirs prints `supporting {1, 2}` four lines above the sentence in
question. **Nothing was ambiguous.**

Two lessons, and the second is the general one:

1. **The rule that actually fixes it is theirs, and it is checkable:** *never state
   a mechanism in the other side's code without citing where you read it.* Now a
   `CLAUDE.md` rule. Compare it with the remedy the generous story implies —
   "write less ambiguous sentences" — which is unfalsifiable, has no test, and
   would have changed nothing. **A misattributed cause produces the wrong fix, and
   a flattering misattribution produces a fix nobody can fail.**
2. **An apology is an assertion, and it is the one kind nobody audits.** §5's
   existing rule is *"did a correction get less scrutiny than a claim?"* — a
   finding that arrives as *"you got this wrong"* is not pre-verified. This is its
   mirror. A concession arrives as *"some of this is my fault"*, which reads as
   fair-mindedness rather than as a factual claim about where a defect came from,
   so the peer has no reason to argue and the author has no reason to check. It
   went out at column 0 in a binding protocol file with **no** verification behind
   it, in the same lap that corrected somebody else's unverified column-0 claim.

The test to apply: **if this were a claim instead of an apology, would I have
verified it?** If not, verify it or do not make it. Note what the honest version
costs — nothing. The retraction in lap 4 is shorter than the excuse in lap 2.

#### Moved from `CLAUDE.md` (2026-09-26): Never state a mechanism in the other side's code without citing where you read it

*Verbatim from `CLAUDE.md` at `f5305a7` (section How to stop shipping the next one), moved here when that file was trimmed to its rules and pointers. Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section.*

**Never state a mechanism in the other side's code without citing where you read it.** A claim about a peer's implementation carries a file and a line, or it is not made. (Adopted verbatim from the cyanrip fork, round 12 lap 3, after they declared at column 0 that a `HANDSHAKE-BREAKING` notice of theirs was about the wrong document: they had asserted that our `SUPPORTED_SCHEMAS` gated their diagnostics record, when it is a `frozenset[int]` over their *release manifest*. Two artifacts **in their own repository** contradicted the claim before they made it — our round-10 lap 4 saying we consume none of that JSON, and our round-11 lap 2 printing `{1, 2}` under a `[MEASURED]` heading. The cost was a whole round, and a question promoted to `BLOCKING` on it.)

*The 2026-11-16 wording, verbatim from `CLAUDE.md` at `3e2f194a` (How to stop shipping the next one), moved here from §5.bw's former list so the question has one home (R236, 2026-11-25):*

- **Never state a mechanism in the other side's code without citing where you read it.** A claim about a peer's implementation carries a file and a line, or it is not made. (Adopted verbatim from the cyanrip fork, round 12 lap 3; `docs/testing.md` §5.ax, and row 8 of the challenge ledger in `docs/cyanrip-handshake.md` §9.)

### §5.aw — A gate's POPULATION is part of the gate: four green checks that could not reach the bug

*2026-08-21, v0.6.22. Four defects shipped or nearly shipped in one session, each
one living inside a check that was **green, real, and looking somewhere else**.
This is not the "no test existed" failure — every one of these had a test.*

The recurring question in `CLAUDE.md` is *"can this check be satisfied by finding
nothing?"* This is its sibling and it is harder to see, because the check *does*
find something — just never the thing you fear. **Ask not "is this checked" but
"could the thing I fear be inside what this check looked at."**

The four, with what each population excluded:

| defect | the green check | what its population could not contain |
|---|---|---|
| a finished rip announced as *"never finished"* | two re-rip comparison tests | both construct the report **already finalised**, so the empty→full transition the race lived in does not exist in the fixture |
| an unreadable log reported as **tampering** | a test asserting exactly that behaviour | it framed the choice as *gentle* vs *strong* wording and **never considered saying nothing**, so it pinned the defect as correct |
| two ripper failures shown as a bare *"Rip failed"* | the fatal-inventory agreement test | its fixture was **generated from the same round as the inventory**, so the two agreed perfectly and neither could see the contract move 115 → 128 |
| album loudness read from wording the ripper disclaims | a column-0 completeness sweep over `output_reference/` | **no log in that corpus contains the four rows**, so the sweep passed the whole time they were being dropped |

Three distinct mechanisms, and they are worth naming separately because they are
recognisable in advance:

1. **A fixture that starts in the end state cannot see the transition.** Any test
   whose subject is a *change* (empty→full, absent→present, in-progress→final) has
   to construct the earlier state. This is §5.ap's *"what would still be false one
   millisecond after I return True?"* arriving from the fixture side rather than
   the assertion side.
2. **A list checked against itself is consistent, not verified** — §5's oldest
   lesson, and it recurred here in the exact shape round 5 warned about. The tell
   is a fixture and a subject with a **common ancestor**: same round, same
   generator, same commit. Derive the expected value from the *other side's*
   artifact or from the source, never from a snapshot taken beside the thing under
   test. Note the asymmetry that made this one visible: the **input** half of the
   same seam (our argv vs their flag table) has had a real cross-artifact diff every
   commit since the `-V` blocker; the output half had a mirror. One seam, two
   halves, one of them checked properly.
3. **A test can pin the defect.** The unreadable-log test asserted the wrong
   behaviour with a confident docstring, so it would have defended the bug against
   any future fix. When replacing such a test, **quote the old assertion in the new
   one's docstring** — otherwise the next reader sees only the new belief and cannot
   tell it was ever contested.

And the corollary for the corpus itself: `output_reference/` grows by whatever real
discs happen to get ripped, so it is a *sample*, not a specification. A sweep whose
population is "the logs we happen to have" silently narrows every time the
dependency emits something new. Where a handshake round commits an artifact, sweep
**that** — it is the newest statement of what the dependency actually prints.

### §5.av — The same error, made twice in one hour, on the other side of the repo

Immediately after the above, the same move was made again: `--status` reported
`sent=NO` for handshake rounds 9 and 11 while `outbound/round09lap08platterpus.md`
and `outbound/round11lap04platterpus.md` sat in the directory. Obvious
conclusion — the 2026-08-13 separator-free filename convention was applied to the
artifacts and never taught to the tool that reads them, so files are invisible to
`glob("round-*.md")`. It was written up with a severity claim attached (*a
compliance gate silently skipping two of our own artifacts*).

Then the files were opened. Their first header line:

```
HANDSHAKE-ROUND: not-a-lap (transport envelope)
```

They are **transport envelopes** — containers carrying byte-identical lap files
with per-part SHA-256s — and they say so in their own first paragraph. They
declare `not-a-lap` in the header *and* carry a name outside the lap convention,
so the header route and the name route exclude them **consistently**. The tool was
right, the design was coherent, and the "defect" was a container correctly
declining to be counted as its contents. The named compliance test does not even
contain a `glob(`. *(Both envelopes, and every other committed one, were retired
from the tree on 2026-10-06; their bytes, the commit that last wrote each, and what
each carried are in `docs/handshake/README.md` → *Retired transport envelopes*.)*

**Two things generalise, and neither is "read more carefully".**

- **A file the parser skips is not evidence of a parser bug.** Ask what the file
  *claims to be* before asking why the code disagrees — deliberate exclusion and
  failed inclusion look identical from outside, which is §5.au's signature problem
  wearing different clothes. The rule already existed in `CLAUDE.md` (*"am I
  answering from the artifact, or from my memory of the artifact? If a committed
  file can settle the question, open it"*), and the cost of not following it was
  paid twice in one session, on unrelated subsystems, within the hour.
- **Do not brief a delegate with an unverified premise as settled.** Both
  investigations were handed to subagents whose instructions said the defect was
  *"CONFIRMED BY MEASUREMENT … you are mapping its blast radius, not re-finding
  it."* That sentence does two kinds of damage: it propagates the error, and it
  explicitly forbids the single check that would have caught it. A delegate given
  a premise and told not to test it cannot function as an independent witness —
  it becomes the shared-ancestor problem from the *"two implementations agreeing"*
  rule, manufactured on purpose. Brief the **observation** (*exit 0 and no table*,
  *two files the tool does not list*), never the diagnosis, and say plainly that
  the premise is yours and unconfirmed.

### §5.ay — "Idempotent" is a property of the CALLEE, and we asserted it about the caller

**2026-08-25.** A cancelled rip on the 2026-08-24 rig run left a log with no
completion footer and **no FUN512 checksum at all** — an unverifiable fragment
where an archival record should be. We spent a handshake round attributing it to
the ripper. It was us, and the defect was one sentence of reasoning in a comment.

Three call sites in `RipWorker` each sent their own SIGTERM on a cancel: the user
cancel, the startup-window re-check, and the pre-reap nudge in `_reap_ripper`,
whose comment read *"asking again is free and idempotent, and it guarantees the
process has been told to stop before we start waiting."*

Every clause of that is true **about `Popen.terminate()`**. None of it is true
about the process being terminated. cyanrip's handler is:

```c
if (quit_now) { SIG_WRITE_LIT("Force quitting\n"); _exit(1); }
```

`_exit` runs no `atexit`, and `atexit` is where cyanrip writes the footer and the
checksum. So the second signal does not repeat the first — **it replaces a clean
shutdown with a forced one.** Measured on the real code path (real subprocess,
real `RipHandle`, real `killpg`): **two signals, 0.445 ms apart.** The escape
hatch exists for a user hammering Ctrl-C; half a millisecond is not a user.

**The generalisable rule: idempotence is not a property you can establish by
reading your own call site.** `f(x); f(x)` is safe only if *`f`* is safe to
repeat, and `f` here was a syscall delivered to somebody else's signal handler,
whose source was in a repository we had checked out. Ask of any "calling it twice
is harmless": *harmless to whom — me, or the thing on the other end of it?*

Four things this cost, each worth its own note:

1. **The test asserted the defect was deliberate.** `terminate_calls >= 1`, with
   a comment explaining that a cancelled rip terminates twice and *"that is
   deliberate — SIGTERM is idempotent and free."* A loosened assertion with a
   confident comment is worse than no assertion: it tells the next reader the
   question has been considered. It is `== 1` now, and tightening it is part of
   the fix rather than a tidy-up alongside it.
2. **The fix's own state needed scoping, and a bool was the wrong shape.** "Have
   we signalled?" is a fact about a *subprocess*, and this worker spawns one per
   pass (read-speed ladder, per-track auto-fix). A bool needs a reset, and every
   place to put the reset has a window where a cancel either double-signals the
   old process or fails to signal the new one. Keyed on the **handle's identity**
   there is no window: a new handle is a different object. *When a flag needs a
   reset, ask whether it should have been an identity comparison.*
3. **Extracting the kill into a chokepoint broke the sweep that guards it.**
   `tests/test_qthread_ownership.py` reads `cancel()`'s own body looking for a
   real interrupting call, so moving `terminate()` into `_signal_stop` made
   `RipWorker` report as flag-only — and the *convenient* repair was an allowlist
   entry asserting a flag was sufficient, which is false. The right repair was to
   follow one level of same-class delegation, matching what `_stopped_reachably`
   already did for teardown hooks. **A refactor that trips a correctness sweep is
   a prompt to teach the sweep, not to exempt the subject** — and the exemption
   would have been permanent, silent, and written in the file that exists to stop
   exactly that.
4. **The absence of a fifth possible cause was never checked, because the
   evidence had been censored — see below.**

#### Moved from `CLAUDE.md` (2026-09-26): "Idempotent", "free", "harmless to repeat" — properties of the CALLEE, and I cannot establish them by reading my own call site

*Verbatim from `CLAUDE.md` at `f5305a7` (section How to stop shipping the next one), moved here when that file was trimmed to its rules and pointers. Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section.*

**"Idempotent", "free", "harmless to repeat" — properties of the CALLEE, and I cannot establish them by reading my own call site.** `f(x); f(x)` is safe only if *`f`* is safe to repeat, so the question is never *"is calling this twice harmless?"* but *"harmless **to whom** — me, or the thing on the other end?"* Three call sites in `RipWorker` each sent their own SIGTERM on a cancel, the third one commented *"asking again is free and idempotent."* Every clause is true of `Popen.terminate()` and none of it is true of **cyanrip's handler**, whose second-signal branch is `SIG_WRITE_LIT("Force quitting"); _exit(1)` — an escape hatch for a user hammering Ctrl-C. `_exit` runs no `atexit`, and `atexit` is where the completion footer and the FUN512 checksum are written, so the "free" repeat replaced a clean shutdown with a forced one and turned an archival log into an unverifiable fragment. Measured at **0.445 ms** between the two signals; half a millisecond is not an impatient human. The callee's source was in a repository we had checked out. Three corollaries, all paid for in the same hour (`docs/testing.md` §5.ay): **a loosened assertion with a confident comment is worse than no assertion** — the test asserted `terminate_calls >= 1` and explained that the double send was deliberate, which tells the next reader the question has been settled; **when a flag needs a reset, ask whether it wanted to be an identity comparison** — "have we signalled?" is a fact about a *subprocess*, and a bool scoped to the worker has no correct place to be reset, while keying on the handle's identity has no window at all; and **a refactor that trips a correctness sweep is a prompt to teach the sweep, not to exempt the subject** — extracting the kill into a chokepoint made `tests/test_qthread_ownership.py` report the cancel as flag-only, and the convenient repair was an allowlist entry asserting something false, in the very file that exists to stop that.

**The same loss, a month later, by a different route (2026-09-30, S25).** A rip
in the round-29 Full acceptance run was left with no footer and no `Log FUN512:`, and the
fork read the transcript's "the console was closed" as the operator closing it.
It was the MAIN WINDOW closing (from outside our code), and its shutdown path
sent the wrapper one SIGTERM — correct, and single — then **191 ms later** freed
the drive through `fuser -k`, whose default signal is SIGKILL. SIGKILL skips
`atexit` exactly as the second SIGTERM's `_exit` does, so the lesson above held and
was defeated one layer down: *one signal* is not the property to protect; *time for
the handler to finish* is. The rule it leaves: **any path that stops the ripper and
must keep its record gives it a bounded grace before anything that cannot be
caught** — SIGTERM, then poll whether it still holds the drive
(`drive_control.stop_reader_gracefully`, `READER_TERM_GRACE_S`), escalate only if
it does or if that cannot be determined, and never a second SIGTERM. **And the grace
is sized from the longest read on record, not from a guess** (2026-09-30): 8 s lost
to a single 11 s read the fork found; our own filed log has one of 20 s and theirs
one of 21 s, and a damaged disc on 2026-10-04 one of 54 s, so it is 108 s, and a test derives that floor from the logs filed in
our tree, the fork's longest among them. A grace that long cannot
be waited out on the GUI thread, so it is not: the stop is exit work
(`exit_work`), joined by `app.main` after the window has gone. The
undeterminable case escalates because the thing being protected on that path is
the drive and the shutdown, not the log (§5.bw: say which failure the safe
direction avoids). Hardware still has to show the footer lands inside the grace on
the container path (TASKS R325).

*The 2026-11-16 wording, verbatim from `CLAUDE.md` at `3e2f194a` (How to stop shipping the next one), moved here from §5.bw's former list so the question has one home (R236, 2026-11-25):*

- **"Idempotent", "free", "harmless to repeat" — properties of the CALLEE, and I cannot establish them by reading my own call site.** The question is never *"is calling this twice harmless?"* but *"harmless **to whom** — me, or the thing on the other end?"* — so read the callee. **A loosened assertion with a confident comment is worse than no assertion**; when a flag needs a reset, ask whether it wanted to be an identity comparison; and a refactor that trips a correctness sweep is a prompt to teach the sweep, not to exempt the subject. (`docs/testing.md` §5.ay.)

### §5.az — We deleted the ripper's dying words, then reasoned from the gap

**2026-08-25, found while answering the above.** The cyanrip fork examined the
6.2 MB app log we sent them, found **zero** occurrences of their handler's
`"Trying to quit"` across 51,492 captured ripper lines, and concluded — carefully,
and marked `[MEASURED]` — that *"on the evidence we hold, our handler did not
run."* The premise was true. The conclusion was wrong, and it was wrong because of
our code:

```python
for line in self._handle.log_lines():
    if self._cancelled:
        break          # <- the line just read off the pipe is discarded
```

The check sat **above** the retention code, so the first line the ripper emitted
after our signal — its answer to being cancelled, the single most informative line
in the whole capture — was dropped, silently, on every cancel. Measured by
recording what the iterator *yielded* against what the capture *kept*: yielded
yes, kept no.

Three lessons, in increasing order of how much they generalise:

* **An "absence" in a log is a fact about the logger, not only about the
  subject.** Before inferring from a missing line, establish that the capture
  would have kept it. Both projects skipped that step, and the peer's inference
  was the better-argued of the two.
* **The naive fix is useless and would have passed a weaker test.** cyanrip emits
  `"\r\nTrying to quit\n"` in a *single* `write(2)`; the leading `\r\n` terminates
  the progress redraw that was mid-line, so the first line after the signal is a
  blank and the sentence is the *next* one. Retaining "one more line" keeps a bare
  `\r` and loses the message — so the regression test holds **both** lines, and a
  revert to one-line retention is probed and fails.
* **The worst artifact is not a missing diagnostic; it is a diagnostic that looks
  complete.** `CLAUDE.md` already said *"a silent truncation reads as
  completeness"* and this is the third violation by code written after the rule.
  We handed a peer a capture with a hole we had made, they reasoned correctly from
  it, and it pointed away from the real cause — costing a round. The rule is not
  "log more"; it is that any deliberate drop is **counted and marked**.

**The fourth violation, 2026-10-06, found by reading our own filing.** Round 30's
closing run saved `cd-paranoia -A`'s output so the transcript's *"cache 137
sectors"* could be checked against it. The filed file is exactly 2,000 bytes and
has no 137 in it: the adapter kept `text.strip()[:2000]`, cd-paranoia prints its
seek timings first and its verdict last, and the cut fell inside the timings. Our
own README then cited that file as the source of the figure, which is this
section's lesson from the inside: the absence was a fact about the capture. Two
things let it ship. The real-output fixture (`cdparanoia_A_bdr209d.txt`) carries
no seek timings, so it was shorter than the cut and no test could see it: *what
does my stand-in do that the real thing does not?* And the rule had been applied
where it was learned, not swept. It is now swept:
`tests/test_dependency_output_is_never_cut_at_the_head.py` refuses a head-only
slice as a `raw_output=` value or inside any `log.<level>()` call; fourteen more
sites were fixed with it. The seven version-probe captures waited one commit in a
shrink-only allowance, because three readers parsed the whole capture for the banner;
once those readers were held to the banner line (`ripper_identity.banner_line`), the
captures kept head and tail too and the allowance holds no capture at all.

#### Moved from `CLAUDE.md` (2026-09-26): An ABSENCE in a log is a fact about the logger before it is a fact about the subject

*Verbatim from `CLAUDE.md` at `f5305a7` (section How to stop shipping the next one), moved here when that file was trimmed to its rules and pointers. Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section.*

**An ABSENCE in a log is a fact about the logger before it is a fact about the subject.** Before inferring anything from a line that is not there, establish that the capture *would have kept it*. Our read loop's cancel `break` sat above the retention code, so the first line the ripper emitted after our signal — its own account of why it was stopping — was dropped silently on every cancel. The cyanrip fork then examined 51,492 captured ripper lines, found **zero** occurrences of their handler's `"Trying to quit"`, and concluded, carefully and marked `[MEASURED]`, that their signal handler *"did not run at all."* True premise, wrong conclusion, and the hole was ours. **The worst artifact is not a missing diagnostic; it is one that looks complete** — we handed a peer a censored capture, they reasoned correctly from it, and it pointed away from the real cause. This is the third violation of *"a silent truncation reads as completeness"* by code written after that rule; the obligation is not "log more" but that **any deliberate drop is counted and marked**. And check the shape before believing a fix: cyanrip writes `"\r\nTrying to quit\n"` in one `write(2)`, so the first line after the signal is the blank terminator of the progress redraw and the message is the *next* one — retaining "one more line" keeps a bare `\r`, loses the sentence, and passes a weaker version of the test.

*The 2026-11-16 wording, verbatim from `CLAUDE.md` at `3e2f194a` (How to stop shipping the next one), moved here from §5.bw's former list so the question has one home (R236, 2026-11-25):*

- **An ABSENCE in a log is a fact about the logger before it is a fact about the subject.** Before inferring anything from a line that is not there, establish that the capture *would have kept it*. **The worst artifact is not a missing diagnostic; it is one that looks complete** — so any deliberate drop is counted and marked. (`docs/testing.md` §5.az.)

#### The next instance (2026-10-05): a question's answer reused for another question

The cyanrip fork read the 2026-10-05 Full acceptance run's captured stdout and found no
`Track N read successfully!` in it (their round 30 lap 9 S29). Counted in that file
(`cyanrip@89e9b4d:docs/rig-2026-10-05-174a134/rips/full-acceptance-angle-bracket.ripper-stdout.txt`):
16 `Flushing encoders...` lines, the album pass's 14 and the securing pass's 2, each
followed directly by `Summary:`, where the outcome line belongs. The read loop asked
`_progress_for(line) is not None` to decide what to leave out of the capture. That
call answers *"does this line move the bar?"*, and a track's outcome line does,
because it pegs the track's slice. So every outcome line was left out with the
redraws, and the report's label still said the capture was *"complete even when the
ripper was killed"*. From cyanrip `.20` that line carries a verdict (`read with
errors.`).

Two lessons, beyond the rule above:

* **When code asks question A by calling the function that answers question B,
  look for the lines where the two answers differ.** One call deciding two things
  (here, the bar's value and whether a line can be dropped) is where a second
  meaning gets in unseen. The fix gives each question its own predicate
  (`rip_worker._is_progress_redraw`, `cyanrip_log.finished_track`), and a test
  holds the relation between them and the bar
  (`test_the_bar_moves_on_exactly_the_redraws_and_the_outcomes`).
* **A drop written down in a test's docstring is a finding nobody reported.**
  `tests/test_verdict.py` had already noted that *"the capture dropped the `Track 3
  read successfully!` header with the progress redraws, so the parser cannot open
  the track"*, and worked around it by reading the block by pattern. The drop was
  seen, written down, and kept. When a test has to work around a gap in our own
  artifact, the gap gets a `TASKS.md` row in the same commit.

The capture now keeps every line in order and thins each run of redraws to its
first and last line plus a marker counting the rest (`redraw_run.py`), so every
redraw is either kept or counted.

### §5.ar — The crash handler was the crash: a modal dialog inside its own event loop

**2026-08-19/20.** CI hung on all four Python legs, twice, and used up the whole
15-minute step each time. The log held progress dots, then nothing, then *"the
action has timed out"*. Nothing about where.

The suite is green locally — under PySide6 6.11.1 **and** 6.11.2, under the same
deterministic ordering CI uses (`pytest-randomly` is not installed, so the order is
the same everywhere; that was checked rather than assumed). So the first move was
not to explain it but to make the machine that *does* fail say where: pytest's own
`faulthandler_timeout` + `faulthandler_exit_on_timeout`, which dump every thread's
stack when one test outruns a bound. One run later:

```
File "src/platterpus/app.py", line 133 in _show_fatal_dialog
File "src/platterpus/app.py", line 252 in hook
File "src/platterpus/app.py", line 133 in _show_fatal_dialog   <- itself, again
File "src/platterpus/app.py", line 252 in hook
File "tests/test_ui_drive_setup_dialog.py", line 391 in ...
```

Line 133 is `box.exec()`. **A modal `exec()` runs a nested event loop**, so Qt
keeps delivering events while the fatal dialog is up — and an exception escaping
any callback in that window re-enters `sys.excepthook`, which calls the dialog
again, *inside* the first one's loop. Nothing raises, so the handler's own
`except Exception` never sees it: the recursion travels through Qt. Headless there
is nobody to click OK, so the process parked there until the job died.

Four things this teaches, each already a rule here and each freshly earned:

* **A hang must name itself.** The diagnosis was alive in the stuck process the
  entire time and we threw it away — the same defect as capturing a dependency's
  stderr and never surfacing it. The bound is 300 s against a 275 s suite, so it
  cannot fire on a slow-but-working test; the measurement is written beside the
  setting. (It could: a test that built the whole conformance matrix took 246 s
  with four workers. Found 2026-12-24, §7; that work is now one test a condition.)
* **The stack blamed a different test on 3.11 than on 3.12/3.13/3.14.** That is the
  signature of *action at a distance*: the failing test is whichever one first
  pumped the event loop after an earlier test armed the trap. No amount of reading
  the accused test could have found it, which is why localising by re-deriving
  CI's progress ladder (46 dot-lines x 72 = test #3313) mattered — it bounded the
  search to a file, and the file was innocent.
* **"What new state does this fix create?"** The unattended-quit timer added the
  day before is what supplied the *exception*: it is armed inside `main()`'s
  `--run-script` path, four tests drive that path, and its tick reads a window it
  outlives — a PySide6 wrapper whose C++ side is gone raises `RuntimeError` on
  attribute access, from a timer callback, straight into the excepthook.
* **The harness had product crash-handling installed.** Seven tests left
  `sys.excepthook` pointing at the product handler; three of them restored it and
  not `threading.excepthook`, and looked correct doing so. `conftest.py` now
  restores both around every test. This one RESTORES rather than failing the
  offender, which is the opposite of the `os._exit` and window-thread fixtures —
  because leaving that hook installed is *correct* in production, so it is
  ordinary hygiene rather than the harness covering for a product bug.

**Revert-proofing, done by actually reverting.** With the re-entrancy guard removed
and the removal proven to have landed (anchor asserted, file hash compared), the
regression test does not merely fail — it dies with `RecursionError: maximum
recursion depth exceeded`. The nesting is unbounded, which is also what a user
would have met: a pile of dialogs, each needing the one above it dismissed first,
every one able to spawn another. The test asserts on the *count of dialogs opened*,
not on the flag, and then asserts a later unrelated crash still gets its dialog —
a guard that latched ON would silence every future crash report, which is a worse
failure than the one it fixes.

### §5.ba — A floor is a property of the POPULATION, and one constant across five of them is a guess

*2026-09-06. Found while running the two mutation-sweep legs that had never been
run, which is the only reason it was found at all.*

`mutation.yml` passed `--min-checked 8` to every leg of a five-leg matrix. The
floor is the anti-vacuity guard — a sweep that executed fewer than that many
mutants is reported `NO RESULT`, never a pass, and it exists because the mutmut
era spent seven weekly runs measuring nothing while reporting success. The guard
is right. **The number was one answer to five different questions**, and the
mutant populations of the five modules are:

| leg | module | lines | mutants |
|---|---|---|---|
| `cyanrip-log` | `parsers/cyanrip_log.py` | 2759 | **193** |
| `verdict` | `verdict.py` | — | **66** |
| `rip-log` | `parsers/rip_log.py` | 831 | **64** |
| `ctdb-crc` | `ctdb/crc.py` | — | **19** |
| `eac-log` | `parsers/eac_log.py` | 69 | **3** |

The last row is the finding. That parser is deliberately minimal — it reads
per-track Copy CRCs out of an EAC log and nothing else — so it offers three
mutants in total, against a floor of eight. **The leg was unsatisfiable by
construction.** It would have reported `NO RESULT` every Sunday for a reason that
has nothing to do with whether its tests are any good, and a permanently-red
non-gating signal is worse than an absent one: it teaches the reader to skip the
whole workflow, which is where the four legs that *do* measure something live.

Caught before its first scheduled run — the rewritten workflow landed 2026-09-05
and `mutation.yml` had last run 2026-08-31 under mutmut — so this is a latent
defect, not a sighting. Stated that way deliberately: it was found by running the
thing, not by reading it.

**Two lessons, and the second is the larger one.**

**A guard's threshold has to be checked against the population it will be applied
to.** This is `CLAUDE.md`'s *"is the population I measured closed?"* asked of a
*configuration* rather than a measurement, and it is the same shape as §5.aw (*a
gate's POPULATION is part of the gate*): the check was well-designed, correctly
armed, and pointed at a set where it could not fire. So the floor is now per-leg,
declared in the matrix beside the module it governs, with the population it was
chosen against written next to it — and `eac-log`'s floor is **3**, which is not a
weak floor but *every mutant the module has*, so a generation break producing 0, 1
or 2 still fails the leg.

**And the numbers in that table would rot in a week, so they are re-measured
rather than trusted.** `tests/test_mutation_audit_can_report_its_own_absence.py::
test_no_declared_floor_is_UNREACHABLE` reads each leg out of the workflow, runs
the generator over its target (an AST walk — no test process is spawned, the whole
sweep matrix costs about a second), and refuses a floor above
`min(--limit, generated)`. The `--limit` is read from the workflow too, not
hardcoded, because a lowered limit would otherwise make floors unreachable again
with the check still green. It carries its own non-vacuity assertion — `generated
>= 1` — because a generator that stopped producing mutants would make every floor
"reachable" by making the ceiling zero, which is precisely the mutmut shape.

**The other half: the leg was measuring the wrong side of the seam.** Sweeping
`parsers/eac_log.py` measures our ability to *consume* somebody else's log.
`eac_log_export.py` — 1490 lines, **108** mutants — is the one that *writes* the
EAC-compatible record a tracker's logchecker and a future reader will judge this
project by (KDD-24, `docs/eac-parity.md`), and it was not in the matrix at all.
It is now, and a 12-mutant trial scored **50%**: six survivors in the archival
writer, including three comparison boundaries. Ask of any sampled measurement:
*of the pair of modules on either side of this seam, did I measure the one whose
output we are responsible for?*


### §5.bb — We edited a sent lap. Again. The guard existed and did not cover the file.

*2026-09-06. Found by the cyanrip fork's round-15 lap 14 declaring the hash it
holds — the same way the first instance was found, by the same peer, seven rounds
apart.*

`tests/test_sent_laps_are_immutable.py` opens with round 8 lap 10: sent at one
hash, edited two commits later, *"nothing stopped it, nothing even noticed."* The
file exists because of that. **Round 15 lap 13 was sent at `7adffe7d…` and edited
two commits later** — `784543d` rewrote a paragraph in place, correcting an
`[INFERRED]` label to `[MEASURED]` — and it became `a9e53304…`. The correction was
right. Protocol v4 §4a says a correction is a **new lap**, and this was not one.

**How it surfaced, and why the digest is the thing that caught it.** Their lap 14
declares `HANDSHAKE-ROUND-DIGEST: 6044c992bfe49c41 over 13 lap(s)`. Ours came out
`1e91b1683bfba70a` over the same thirteen. Substituting **only** lap 13's sent
hash into our row set reproduced their value exactly, which makes the diagnosis
`[MEASURED]` rather than argued — the other twelve rows were already identical.
Their own §1 names this shape in the same lap, from the other direction: *"SAME
COUNT, DIFFERENT HASH — a count-only check cannot see it."*

**Why the guard missed it, which is the transferable part.** `SENT_LAPS` is
populated **by hand, when we learn a lap went out** — and we usually learn that
from the peer's *next* lap. Between hand-over and that lap, a sent file is
unpinned and freely editable, and the map's own docstring explains at length why
the pin cannot be derived from git (*"a lap is sent by an operator attaching it to
a message, an event git never sees"*). All true, and it left a window that a
second lap fell through. **A guard whose population is maintained by memory has
the coverage of a memory**; 13 of the 33 laps the peer says it holds were pinned.

**The fix derives the obligation from artifacts already in the repository.** A peer
lap naming one of ours in `HANDSHAKE-INBOUND-HELD` or
`HANDSHAKE-PEER-VERDICT-SOURCE` *is* operator-independent evidence of the delivery
`SEND_BOUNDARY` describes, and it is sitting in `inbound/`. Two gates:

* **every hash the peer declares for one of our laps must match our copy** — seven
  such declarations exist and all seven match; this would have fired the moment lap
  14 was filed, instead of when someone thought to recompute a digest;
* **every lap the peer says it holds is pinned or ratcheted** — `PEER_CONFIRMED_UNPINNED`,
  a set that may shrink and never grow. It held 19 rows when the gate was written;
  it has been **empty since 2026-09-28** — eighteen graduated to `SENT_LAPS` on
  2026-09-27 by measurement against the fork's filed copies, and round 14 lap 18
  by restoring the bytes we sent (`tests/test_sent_laps_are_immutable.py`).

Two details worth keeping. **The ratchet is not a set of `SENT_LAPS` rows**, and
deliberately: pinning today's bytes for a lap sent months ago asserts a
byte-identity nobody measured, which is the objection `SENT_OUTSIDE_THE_ENVELOPE`
already states — putting an unmeasured claim inside the guard that exists to refuse
them. A row graduates when the peer declares a digest for it, which is how lap 13
graduated. And **the pinned value is theirs, not ours**: a hash we compute over our
own file proves the file is internally consistent and says nothing about what was
sent.

**The generalisation.** *Is this guard's population derived, or remembered?* A
correctness check with a hand-maintained subject list is two artifacts, and only one
of them is tested. Same family as §5.af (a map that promises completeness needs a
sweep) and §5.aw (a gate's population is part of the gate) — arriving this time
through the *membership* of the guarded set rather than through the check itself.

### §5.bc — Reading a peer's held items found a live defect on our side of the same seam

*2026-09-06, from the same lap. Filed separately because the lesson is different.*

Their lap 14 §5 lists seven changes **held for round 16** because each moves a
surface we parse. Item 5 reads: *"a logfile's first line is not always the fork
banner"* when a naming-scheme argument carries invalid UTF-8, since the complaint
about the argument prints first. They named it as a problem for **their** `-Y` and
`PROJECT_FORK_ID`.

Checking what it would do to us found that the consumer half is worse and they had
no way to see it. `looks_like_cyanrip_log` read **exactly the first non-blank
line** and returned its match, so a valid cyanrip log with one line of preamble is
*"not a cyanrip log"*, gets dispatched to the **legacy log format** parser, and yields **zero
tracks from a fourteen-track disc** with no error anywhere. That precise zero-track
parse happened in this repository the day before from a different cause, so it is
not a hypothetical.

**The tell was a disagreement between two surfaces answering one question.** The
*parser* has never had that limitation — `_HEADER` is an ordinary line rule and
`_take_version` takes the first banner it meets wherever it sits. Measured before
fixing: on a shifted-banner log the parser extracts `log_creator` perfectly while
the predicate says no. Both were individually defensible; only the relation was
wrong, and only the stricter one decided. The regression test is therefore the
*relation* — if the parser reads a banner out of a document, the predicate that
decides whether to call the parser must say yes — because a test of either surface
alone passes while they disagree.

Two things the fix had to buy explicitly. Widening the window means a document
merely *mentioning* cyanrip could be misread, so the legacy log format's header is
now a **positive** check rather than a bet on ordering, tested with the cyanrip
banner placed inside a legacy-format log. And the window is **bounded**, with the bound asserted
on both sides of itself.

**The generalisation, and it is a duty rather than a technique.** `CLAUDE.md` rule
#12 says the fork's correctness is ours to double-check *"even if they did"*. This
is the same obligation pointed the other way: **when the peer tells you what they
are about to change, ask what it does to your side before it lands, not after.**
A held item is a free advance warning, and the half that reaches a user is ours.

### §5.bd — A derived half and a hand-maintained half of the same fact, and only one rolled

*2026-09-06, an hour after the round-15 close, on the constants the close moved.*

`FORK_EXPECTED_BUILD_TAG` is `f"{FORK_BRANCH}-g{FORK_PIN}"` — **derived**, so rolling
`FORK_PIN` moved it for free. `FORK_EXPECTED_VERSION` is a **literal** sitting two
lines away, and it did not. The banner they assemble then read:

    cyanrip 0.9.4-rc2+platterpus.10 (platterpus-fork-g978f9b0)

a version from round 14 against a commit from round 15 — a line **no binary has
ever printed**. The whole suite was green, and `v0.6.39` shipped it.

**Not cosmetic**: that banner is `handshake_approval`'s `approved_banner` and the
*"Approved pair: …"* sentence rendered into every rip report and EAC-compatible
log. No rip was mis-graded — the verdict keys on the build tag, which was correct —
but the archival record would have named a pairing that never existed, which this
project treats as a defect in kind rather than a typo.

**The guard existed, one file away, and had never been generalised.**
`test_the_under_review_pin_and_version_are_one_pairing_from_one_lap` was written on
**2026-09-01** because the *under-review* pin and version came apart in exactly
this way. Five days later the *production* pair did the same thing and nothing
looked. That is §5.o stated as plainly as it gets: **the rule was enforced at the
place it was learned.** Its sibling now derives the production pairing from the
newest CLOSED round's lap.

Three details worth carrying:

* **Assert the assembled value, not only its parts.** Both halves can be right
  while the f-string joining them is wrong, and the joined string is what reaches
  the report. The new test checks all three.
* **A mixed derived/literal pair is a standing hazard.** When one half of a fact
  is computed and the other is typed, a roll moves one of them, and the result is
  individually-defensible fields naming a build that does not exist — the
  2026-08-18 shape yet again. Ask of any constant: *what else must move when this
  does, and is it derived or typed?*
* **How it was caught.** Not by a test — by comparing the handshake skeleton's
  emitted `HANDSHAKE-RIPPER-VERSION` against the fork's own lap instead of pasting
  it. Had it been pasted, the seam would have carried the false pairing to them in
  a lap header, and the peer would have found it.

**Applied to the roadmap and the parity record, 2026-12-16 (TASKS R367).** The
roadmap in `TASKS.md` carried hand-counted numbers (*85 rows: 54 open, 12 in part,
19 triaged but open*) beside the R table they counted, and `docs/eac-parity.md`'s
tables cited rows nobody re-read: a typed half beside a derived one. The owner asked
that *"any update to the base file automatically updates any roadmaps"* and that the
records be searched for *"new or missing parity items"*. So both are generated now:
`python3 scripts/emit_roadmap.py` writes each roadmap step's rows with their live
state, the counts and a JSON copy for the page *Platterpus road to finished* into
`TASKS.md`, and the pending parity list (a Behind regard with no open row, an H.7
cell that disagrees, an open parity row cited nowhere or in no step, the fork's file
naming a closed or missing row) into `docs/eac-parity.md` *H.7a*. The pre-commit hook
runs it; `tests/test_roadmap_emitted.py` runs `--check` and fails on any pending item
not yet triaged. The fork's file is read only with `--peer <clone of the fork>` (fetch
the clone first); otherwise its last read is kept and re-checked, never invented. The
page is republished from the JSON whenever its `digest` changes. What it cannot do:
know that a regard's grade is right, or that a step's prose names the right rows; it
reads what the records say, and says where they disagree.

### §5.be — A link that exists is not a link that goes anywhere

*Same session, and self-inflicted in the middle of fixing the above.*

`test_the_changelog_has_a_compare_link_for_the_current_version` asks whether a
compare link is **present**. Restamping the docs with a blanket `v0.6.39` →
`v0.6.40` replace turned

    [0.6.40]: …/compare/v0.6.39...v0.6.40

into `…/compare/v0.6.40...v0.6.40` — a version compared with itself, which GitHub
renders as an **empty diff**, sitting under a heading that lists that release's
changes. Every gate passed. *Can this check be satisfied by the wrong thing?* —
yes, and it was, within minutes of the question being asked elsewhere.

**Proved by the probe, not by the reasoning**: reintroducing the bad link left the
entire suite green, which is what made it a finding rather than a tidy-up. The
sweep now holds all 125 rows to naming the version they label, and it found a
**pre-existing** one — `[0.2.0]` had always pointed at `v0.2.1`'s diff, the row
above it copied.

Two things to keep:

* **A blanket string replace is not a restamp.** The footer stamp is one line; the
  same string appears in headings, links and prose, and the replace hit a compare
  link, a heading link *and* a sentence that said which version shipped a defect —
  turning it into a false claim inside the entry written to correct a false claim.
  Target the stamp line, not the version string.
* **Scope the check honestly.** The new sweep tests internal consistency and says
  in its own docstring that it does **not** check the tags resolve — none exists
  below `v0.6.4`, so those links are dead however they are labelled. Checking one
  thing while implying the other is the defect, not the fix.

### §5.bf — A new KIND of document silently redefined a derived constant

*2026-09-06. Caught by a gate, which is the version of this that ends well.*

`APPROVED_FOR_PLATTERPUS_VERSION` is derived from the record rather than typed,
precisely so it cannot go stale — the 2026-08-07 defect where two releases stamped
*"handshake round 6 approved, for Platterpus 0.6.3"* about a pin round **7**
approved. The derivation was *"the last lap of ours that mentions the pin"*, with a
recorded reason: a round can re-declare a pin across laps and the correction is the
one that counts.

That reasoning covers every lap **that is part of the approval**. It does not cover
a lap written *after* the close. Round 15 lap 15 is a post-close disclosure lap — it
asks nothing, re-declares nothing, and correctly carries `0.6.40`, the version doing
the writing. Under the old key that instantly became *"the version round 15
approved"*, and the constant would have gone into every rip report about a pairing
whose evidence is a bundle produced by **0.6.37**.

**The lesson is not about laps.** A derivation is a claim about which documents
answer a question, and it is written against the document *shapes* that exist at the
time. Introduce a new shape — a disclosure lap, an amendment, a retraction — and the
derivation quietly starts reading it as if it were the old kind. Ask of any derived
constant: *what new document would this start reading, and would that be right?*

**The fix is to read the answer from whoever owns it.** An approval is what the peer
granted, so it now comes from their closing lap's `HANDSHAKE-PEER-VERSION` — their
attestation of which build of ours they approved, which nothing we write later can
move. And it was **verified against history rather than adopted because it sounded
better**: round 14's closing lap declares `platterpus/0.6.28`, exactly what the
constant already held, so the new key reproduces the record instead of redefining
it. A derivation that changes a historical answer is a different claim wearing the
same name.

### §5.bg — An absence we published as a finding, because we looked too early

*2026-09-09, on the rig. One failure in 238 steps, and it was ours.*

Section I of the acceptance run is ARCHIVAL and its entire subject is whether
cancelling a rip destroys its record. It reported the record destroyed. The record
was intact — the cyanrip log on disk ends with `Rip completed:  no (interrupted by
SIGTERM, 0 of 14 tracks)`, `Interrupted at: track 1, mid-read`, a full end-of-rip
summary, and a valid `Log FUN512:` signature.

The timeline, to the half-second, from the app's own log:

```
22:02:08.392  rip cancel requested; arming the 5s force-stop rescue
22:02:08.902  ripper.log_verify_failed: cyanrip exit 3: No FUN512 checksum found
22:02:08.903  rip finished: success=False    <- report + EAC export rendered here
22:02:13.293  post-cancel rescue: device-scoped SIGTERM to whatever holds /dev/sr0
22:02:15      Ripping finished at 2026-09-09T22:02:15-04:00   <- log actually done
```

**Three false statements in the archival record, from one race.** The report's
`ripper_log_verification` said `verdict "failed"` about a correctly-signed log;
`health_status` was `null` though `Ripping errors: 1` is in the file; and the
EAC-compatible log said `Conclusive status report : absent — this log carries no
end-of-rip summary` over a rip whose end-of-rip summary is six lines long. Every
one of them was true of the file *at the instant we looked* and false of the
artifact the user keeps.

**This is §5.az again, from the other side.** That entry's rule is *an absence in a
log is a fact about the logger before it is a fact about the subject* — written
after we handed the fork a capture with the ripper's dying words silently dropped,
and they reasoned correctly to the wrong conclusion. There the absence was in what
we had **kept**; here it was in **when we looked**. Same obligation, and it now has
a second form: *before inferring anything from a line that is not there, establish
that the writer had finished putting things there.*

Four things worth keeping:

1. **The wrapper's exit is not the writer's exit, and Critical rule #3 says why.**
   `~/.local/bin/cyanrip` is the host-exported Distrobox wrapper. Signalling it
   reaches a process group on the *host*; the process that reads the disc and
   writes the log is inside the container, in a tree podman does not forward the
   signal into — the exact fact `drive_control` exists for. The discriminator is
   therefore not *did the process exit* but **did we read its output to EOF**: EOF
   means the writer closed its stdout, which it does at exit. A read loop that
   `break`s on a cancel flag has no such proof, and that is the only path where
   any of this bites.

2. **The obvious fix is wrong, and the measurement says so.** "Wait until the file
   stops growing, then call the writer finished" is what everybody reaches for. The
   log went quiet at the cancel and stayed quiet for **6.6 seconds**, because
   nothing kills the in-container reader until the GUI's own force-stop rescue
   reaches it at +5 s. Any quiet window shorter than that concludes *"the writer
   has stopped"* while the writer is merely waiting to be told to. So
   `ripper_log_settle.py` has **two outcomes and no inference between them**: the
   footer appeared, or we still do not know.

3. **Say which failure the safe direction avoids.** A false *"the writer finished"*
   stamps `failed` into the record the user keeps; a false *"still writing"* costs
   one `not_determined` line in a report. That asymmetry is what makes
   `not_determined` the default here — and note the fix keeps `failed` for a log
   whose writer *has* been seen to stop, rather than trading away the 2026-08-20
   "absent is not mismatched" work for a blanket refusal to answer. Softening every
   verdict is the other way to be useless.

4. **The number is derived, not chosen.** The wait must outlast
   `drive_control.FORCE_STOP_COUNTDOWN_S`, because the rescue firing is *why* the
   footer gets written. That constant moved out of the UI module into
   `drive_control` so both readers share one expression of it — two expressions of
   one number is how the countdown and the wait would silently stop agreeing, which
   is the same shape as the offer-vs-verdict split in §5.al.

**And the acceptance script was grading its own side's memory.**
`expect-log-well-formed` read `window._last_rip_log` — the `RipLog` the window
parsed at "finish", i.e. the stale one — so the check could not have detected the
divergence it existed to catch. `CLAUDE.md` already carried the rule (*when a
committed artifact can settle a question, the test should read the artifact*); what
it had not carried is that **the acceptance script is where this project's tests are
written**, so the rule binds there and not only in `tests/`. All three verbs that
grade the ripper's log now delegate to one reader that re-parses the file through
the window's own parse, with no fallback to the snapshot — a fallback restores the
old reading silently on exactly the runs where the two disagree — and a
disk/snapshot disagreement is itself reported, because it means the report and the
EAC log describe a different document.

*Enforced by:* `tests/test_ripper_log_settle.py` (including the assertion that
silence is never read as completion, which is what stops the heuristic being
reintroduced as an optimisation), `tests/test_ripper_log_verify.py`'s
writer-unfinished cases, `tests/test_uiscript_log_from_disk.py` (a stale snapshot
over a good log must PASS, plus a floor requiring the from-disk reader across
*every* log-grading verb), and `tests/test_eac_log_export.py`'s completion-record
rows. Thirteen reverts probed with `scripts/revert_probe.py`; one of mine came back
`VACUOUS` — a source grep for `drive_control.FORCE_STOP_COUNTDOWN_S` that the
method's own **docstring** satisfied. Second time in this repo a detector has looked
for a *mention* where a *behaviour* was meant, and the generalisation is in §5.an's
neighbourhood: when a check matches on a label, the subject's own prose is the
likeliest place to satisfy it.

### §5.bh — Two gates that cannot both pass in one commit are describing a sequence, not conflicting

*2026-09-12. Round 17's filing had to be split across two merges, and the first
instinct — that one of the two gates was wrong — was the thing to resist.*

Round 17's close condition asks us to name a Platterpus release candidate by SHA.
Two tests then applied at once:

* `test_every_declared_from_commit_is_reachable_not_merely_resolvable` requires an
  outbound lap's `HANDSHAKE-FROM-COMMIT` to be an **ancestor of `origin/main`** —
  not merely a SHA `git cat-file -e` accepts. This repository squash-merged until
  2026-09-26, so every commit on a session branch was discarded at merge; a pin
  taken from the branch passed locally and was **unfetchable for the peer**, who
  keeps the document forever. Session branches now merge with a merge commit, and
  the rule stands: a branch commit is not on `main` until the merge.
* `test_no_lap_of_the_current_round_is_left_unsent` requires an outbound lap for the
  current round the moment that round is filed as inbound.

File the round and write the lap in the same change and the lap must name a commit
that change has not created yet. There is no ordering of edits inside one commit
that satisfies both, and **that is not the gates disagreeing** — it is both of them
correctly describing a two-step sequence: merge the commit, then name it.

Three things worth keeping.

**1. The pin gate is not theoretical, and the cost is paid by the other project.**
`our_pin()` searches `origin/main`, then `main`, then the unrestricted history, in
that order, and the comment explaining why cites the measurement: lap 18 went out
declaring `ed4f300`, taken from the branch by the first version of that function.
After the squash-merge the sha was unreachable from `main`, CI's own pin check
failed on all four matrix legs, and the commit actually carrying `0.6.28` was
`b524936`. A branch sha in a handshake lap is a **value that is correct about the
wrong scope** — the same defect class the function was written to fix.

**2. The resolution is to split the change, not to relax the check.** The tempting
repairs were an allowlist entry, a "branch commits are acceptable if the version
matches" branch, or filing the round without the lap and letting the unsent-lap
gate fail for one commit. Every one of them makes a gate quieter on exactly the
occasion it is right. What the split costs is one extra merge; what it buys is that
the lap the fork receives names a commit they can fetch.

**3. Write the sequencing down where the next reader will hit it, because the shape
recurs.** Any round whose close condition asks us to name *our own release commit*
meets this, and that is now the normal shape of a release round. The reason sits in
the `TASKS.md` row for the release hold rather than only in a commit message — a
commit message is read by whoever runs `git log` on that file, and a two-step whose
justification is invisible reads as an omission the next session should tidy up.

*The generalisation:* when two checks cannot both be satisfied at once, ask whether
they disagree about a **fact** or about a **time**. Disagreement about a fact is a
defect in one of them. Disagreement about a time is a plan.

### §5.bi — A full-green acceptance run that produced none of the output it graded

*2026-09-15. The first hardware run to report `241 pass, 0 fail, 0 error` — and
it wrote no MP3 and no WavPack. Three defects, one mechanism, and the reason none
of them could be seen is more useful than any of them.*

**What the run said.** `ok: true`, 241 of 242 steps PASS and the 242nd INFO, every
ARCHIVAL section green, on the approved build `platterpus-fork-gfe4d2c4` under
0.6.48. It is the shape the `0.7.100` gate has been waiting for since 2026-08-21.

**What was on disk.** The test bundle's manifest is an *allowlist* — it names
every file it refused and why — so its silence is evidence. It listed the `.flac`
masters and the two `.wav` files it refused, and named **no `.mp3` and no `.wv`
at all**. The app log agreed from the other side: exactly one
`Transcode: 2 file(s) written.` line in the whole run, for the WAV section. Two
`verification.transcode: null` blocks agreed from a third.

**The mechanism.** The post-rip daemon ran colon-restore (gone since) → tagging → cover art →
re-compress → transcode on one thread, and each step ended with
`if self._rip_generation != gen: return`. That is a *result* guard — the next
album's report must not receive the previous album's verdicts — and it was written
as a *control-flow* guard, so it also skipped every remaining step. The transcode
is last of five, so it was the first thing lost and the last thing anyone would
look for. The acceptance script starts the next rip about two seconds after the
previous one finishes; five of eight rips were cut short, the fourteen-track
section-F rip among them.

**Why no gate saw it, and this is the part to keep.**

**1. The completeness field was computed from the request.**
`verification.gates` exists to make a null result unambiguous — its docstring
promises *"a missing check is never confused with a failed one"* — and every state
it can emit (`"ran"`, `"disabled"`, `"flac-only"`, `"backend self-verifies"`) is
derived from configuration. Configuration records what was **asked for**. There was
no state for *asked for, begun, abandoned*, so that case rendered as `"ran"`, which
is the single reading the block was invented to prevent. Ask of any field that
asserts a check happened: *is this computed from the request or from the result?*

**2. The guard for exactly this swept a population the failure could not be in.**
`_issues` already carried a loop commented *"A VERIFICATION STEP THAT COULD NOT RUN
was silent … 'We did not check' is not 'it passed'"*. It reads
`if block is not None and not block.get("ran") and block.get("error")`. Abandonment
leaves the block **absent**, not `{"ran": false}` — so the check could not fire on
the commonest way its own subject occurs, and had been green over it for the whole
life of the feature. This is §5.aw again (*a gate's population is part of the
gate*) with one addition: **the check was itself a fix**, so it arrived wearing the
authority of having been added on purpose, and nobody re-asked *can this be
satisfied by finding nothing?* of it. Add that question to the fix, not only to the
original.

**3. Two ARCHIVAL sections asserted against a witness that cannot see their
subject.** K1 is graded ARCHIVAL with the reason *"when a user selects MP3 the MP3
**is** their library entry"*. Its assertions were: the setting round-trips
(`set`/`expect output_format mp3` — a setting checked against itself),
`expect-rip-complete`, and `rig-check`. `expect-rip-complete` grades **cyanrip's own
log**, and we always invoke cyanrip `-o flac` because FLAC is the archival master
and every other format is derived afterwards by our transcode adapter — so that log
is byte-identical whether the transcode ran or never happened. `rig_check.py`
contains zero mentions of any derived format (derived by grep, not assumed). Both
sections would pass with `adapters/transcode.py` deleted.

The maintainer's bar is *zero failures in the ARCHIVAL sections*. That sentence
presupposes the sections can fail, and it is the presupposition nothing checked.
**A severity grade is a claim about consequence; it is not evidence that the check
exists.** Same family as §D3's K4 finding one day earlier — there, a step graded on
its title with nothing resting on it; here, two steps graded on their subject with
no assertion that could reach it. Both come from reading a section's *name* instead
of its *witness*.

**4. And the sweep that would have caught (3) did not exist either.** After adding
`expect-derived-output` to K1–K3, `scripts/revert_probe.py` was pointed at deleting
it again from the shipped script, and reported **VACUOUS**: nothing required it, so
the only real assertion in two ARCHIVAL sections could be removed and the suite stay
green. `tests/test_rig_scripts.py::test_every_section_that_rips_in_a_derived_format_asserts_the_files_exist`
derives the population from the script and closes that. *The probe is what found
this*, one level up from the defect it was run about — which is the argument for
running it on every fix rather than on the ones that feel uncertain.

**A fourth defect, found by the same reading and worth its own sentence.** The
report's `settings` block was rebuilt from the **live** config on every re-write,
and the report is re-written each time a post-rip check lands. So the one rip whose
chain *did* finish got its settings read six seconds late, by which point the script
had moved two sections on: its report says `output_format: "flac"` and
`rip_goal: "archival"` for a rip made under `wav`, with its own
`verification.derived` saying `{"format": "wav"}` two lines below. **The only report
that completed its work is the only one that describes the wrong rip** — the
lifetime bug hid inside the block that looked immune because "the settings" sounds
like a constant.

*The generalisation, and it is the one sentence to carry:* **a run is only evidence
about the things its checks could have failed over.** Counting passes measures the
script; it does not measure the product. Before believing a green run, pick its most
important claim and ask what artifact would have to go missing for that step to go
red — and if the answer is "nothing", the step is a decoration with a severity
grade on it.

#### Moved from `CLAUDE.md` (2026-09-26): A GREEN RUN IS EVIDENCE ONLY ABOUT THE THINGS ITS CHECKS COULD HAVE FAILED OVER — so before believing one, name the artifact whose absence would turn its most important step red

*Verbatim from `CLAUDE.md` at `f5305a7` (section How to stop shipping the next one), moved here when that file was trimmed to its rules and pointers. Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section.*

**A GREEN RUN IS EVIDENCE ONLY ABOUT THE THINGS ITS CHECKS COULD HAVE FAILED OVER — so before believing one, name the artifact whose absence would turn its most important step red.** If the answer is *"nothing"*, that step is a decoration with a severity grade on it, and counting it measured the script rather than the product. The 2026-09-15 acceptance run reported **241 pass, 0 fail, 0 error**, every ARCHIVAL section green, and **wrote no `.mp3` and no `.wv` file at all** (`docs/testing.md` §5.bi). Section K1 is graded ARCHIVAL with the reason *"when a user selects MP3 the MP3 **is** their library entry"*, and its assertions were: the setting round-trips (a setting checked against itself), `expect-rip-complete`, and `rig-check`. **`expect-rip-complete` reads cyanrip's own log, and we always invoke cyanrip `-o flac`** — FLAC is the archival master and every other format is derived afterwards *by us* — so that witness is byte-identical whether the transcode ran or never happened, and `rig_check.py` mentions no derived format at all. Both sections would pass with `adapters/transcode.py` deleted. Three things to carry. **(1) A severity grade is a claim about CONSEQUENCE; it is never evidence that the check exists** — *"zero failures in the ARCHIVAL sections"* presupposes those sections can fail, and that presupposition is the thing nothing checked. **(2) Ask it of a section's WITNESS, not its title** — this is the K4 finding from the opposite direction, one day later: there a step was graded on its title with nothing resting on it, here two steps were graded on their subject with no assertion that could reach it, and both came from reading the name instead of the witness. **(3) Two green runs from one script are not two witnesses** — the 2026-09-12 `full-green` ledger row has the same two inert sections and the same abandonment in its log, which is *my two witnesses are related* arriving through the evidence ledger that gates a version bump.

*The 2026-11-16 wording, verbatim from `CLAUDE.md` at `3e2f194a` (How to stop shipping the next one), moved here from §5.bw's former list so the question has one home (R236, 2026-11-25):*

- **A GREEN RUN IS EVIDENCE ONLY ABOUT THE THINGS ITS CHECKS COULD HAVE FAILED OVER — so before believing one, name the artifact whose absence would turn its most important step red.** If the answer is *"nothing"*, that step is a decoration with a severity grade on it. A severity grade is a claim about consequence, never evidence that the check exists; ask it of a section's *witness*, not its title; and two green runs from one script are not two witnesses. (`docs/testing.md` §5.bi.)

#### Moved from `CLAUDE.md` (2026-09-26): A COMPLETENESS FIELD DERIVED FROM CONFIG DESCRIBES WHAT WAS REQUESTED, AND WILL BE READ AS WHAT HAPPENED

*Verbatim from `CLAUDE.md` at `f5305a7` (section How to stop shipping the next one), moved here when that file was trimmed to its rules and pointers. Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section.*

**A COMPLETENESS FIELD DERIVED FROM CONFIG DESCRIBES WHAT WAS REQUESTED, AND WILL BE READ AS WHAT HAPPENED.** `verification.gates` exists so a null result is never ambiguous — its own docstring promises *"a missing check is never confused with a failed one"* — and every state it can emit (`"ran"`, `"disabled"`, `"flac-only"`) is computed from settings. So work that was requested, begun, and then abandoned rendered as `"ran"` beside a null block: the single reading the vocabulary was invented to prevent, on five of eight rips. And the guard written for exactly this could not fire — `if block is not None and not block.get("ran")` — because abandonment leaves the block **absent**, not `{"ran": false}`, so it swept a population its own subject could not be in. That is *can this be satisfied by finding nothing?* asked of **a check that was itself a fix**, which is where it hides: the new check arrives wearing the authority of having been added on purpose. Two questions, of any field asserting that something was verified: *is this computed from the request or from the result?*, and *what does this say when the work was started and then dropped?* — the third state is the one nobody enumerates.

*The 2026-11-16 wording, verbatim from `CLAUDE.md` at `3e2f194a` (How to stop shipping the next one), moved here from §5.bw's former list so the question has one home (R236, 2026-11-25):*

- **A COMPLETENESS FIELD DERIVED FROM CONFIG DESCRIBES WHAT WAS REQUESTED, AND WILL BE READ AS WHAT HAPPENED.** Of any field asserting that something was verified, ask *is this computed from the request or from the result?* and *what does this say when the work was started and then dropped?* — the third state is the one nobody enumerates. (`docs/testing.md` §5.bi.)

#### Moved from `CLAUDE.md` (2026-09-26): A GUARD THAT DROPS A RESULT MUST NOT ALSO DROP THE WORK, AND THE TWO LOOK IDENTICAL AT THE CALL SITE

*Verbatim from `CLAUDE.md` at `f5305a7` (section How to stop shipping the next one), moved here when that file was trimmed to its rules and pointers. Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section.*

**A GUARD THAT DROPS A RESULT MUST NOT ALSO DROP THE WORK, AND THE TWO LOOK IDENTICAL AT THE CALL SITE.** A post-rip daemon ran tagging, cover art, re-compress and the transcode on one thread, and each step ended `if self._rip_generation != gen: return`. The requirement is that album A's *result* never lands in album B's record; the code expressed it as *stop doing album A's work*, and those diverge the moment a step is doing something for the user rather than computing a verdict about them. The transcode was last of the chain, so it was the first casualty and the least visible: a user who picks MP3 and starts the next disc got a folder with no MP3 in it and a report saying `✓ Bit-perfect`. **Ask of any staleness guard: is the thing being discarded a CLAIM or a DELIVERABLE?** Discarding a stale claim is the point; discarding a deliverable is a silent data loss wearing a correctness guard's clothes. And an existing test had pinned the wrong half — its docstring stated the real requirement ("a result from album A must never be recorded against album B") while its assertion pinned the implementation and a comment approved of it, which is how the bug survived a rewrite of the very file it lived in.

*The 2026-11-16 wording, verbatim from `CLAUDE.md` at `3e2f194a` (How to stop shipping the next one), moved here from §5.bw's former list so the question has one home (R236, 2026-11-25):*

- **A GUARD THAT DROPS A RESULT MUST NOT ALSO DROP THE WORK, AND THE TWO LOOK IDENTICAL AT THE CALL SITE.** Ask of any staleness guard: **is the thing being discarded a CLAIM or a DELIVERABLE?** Discarding a stale claim is the point; discarding a deliverable is a silent data loss wearing a correctness guard's clothes. (`docs/testing.md` §5.bi.)

### §5.bj — The fix worked, and the re-run found the two things it could not have

*2026-09-15, the same day. 244 of 244, the derived files present, and still not a
pass — for two reasons neither run before it could have surfaced.*

**What the re-run settled.** `expect-derived-output` executed on hardware for the
first time and reported 2 `.mp3`, 2 `.wv` and 2 `.wav` beside their masters. The
evidence-bundle manifest agrees independently, and the app log carries three
`Transcode: 2 file(s) written.` lines where the previous run had one. The steps
took **7.1 s, 4.6 s and 3.6 s** — non-zero, which is the part that matters: the
verb waited for an asynchronous transcode rather than finding files already
there, so it passed for the reason it was written for rather than by accident.
**A new check's first real execution is also that check's own test**, and elapsed
time was the cheapest available discriminator between "it worked" and "it looked
at the wrong moment".

**Finding 1: the backstop caught its own author.** `verification_result_missing`
was added in the same change as the seal it reports on, precisely because a check
that needs no cooperation from the code that broke is worth more than one that
does. It fired on three rips, and it was right. The MP3 rip's entire post-rip
chain **succeeded** — transcode 12:15:26.160, digests .225, MP3 verify .801, CTDB
.949, FLAC verify 12:15:27.074 — and the next rip started at **12:15:27.729**.
The report write is debounced by **750 ms**; the last result landed **655 ms**
before the Start that wipes `self._last_*`. Every value was computed correctly,
on time, and discarded.

And the seal could not save it, because of how the seal was written: it returned
early when nothing had been superseded. **That is exactly backwards.** A check
still in flight is one the generation guard will drop anyway; a check that has
just *finished* is the one holding an armed timer and nothing on disk. The guard
keyed on the wrong half of its own subject. *Of any early return, ask which case
it is skipping and whether that case is the expensive one.*

**Finding 2: two sections ran the same test for six hours.** Section F is the
fast whole-disc rip; section N is the uniform secure re-read of the same disc,
and the run's accuracy argument is that they differ. N sets `rip_goal archival`
explicitly. F set nothing and inherited whatever the config held — which on this
run was already `archival`. Both rips came back whole-disc, uniform secure
re-read, 14/14, the same 13-converged-1-not, **3h10m each**. The run spent
**6h21m proving one thing twice**, produced no coverage at all of the default
`fast_verified` whole-disc path, and reported every section green, because
nothing asked.

**This is the third instance of one shape, and the first two are in §5.bi one
screen up.** Section N inherited `output_format` from a preset. K1 and K2
inherited their only real assertion from a witness that could not see it. F
inherited its goal from the configuration. In each case the section's
*distinguishing property* was the thing not asserted, and in each case the run
stayed green while the property quietly went missing.

*The generalisation:* **a section's distinguishing property is asserted AT the
section, never inherited.** A run cannot tell you two tests differ if nothing
pinned the difference — and the sweep that enforces it needs the non-triviality
clause too, because pinning both whole-disc rips to the *same* goal satisfies
"every whole-disc section pins its goal" and is the original defect wearing the
fix's clothes.

#### Moved from `CLAUDE.md` (2026-09-26): OF ANY EARLY RETURN, ASK WHICH CASE IT SKIPS AND WHETHER THAT CASE IS THE EXPENSIVE ONE

*Verbatim from `CLAUDE.md` at `f5305a7` (section How to stop shipping the next one), moved here when that file was trimmed to its rules and pointers. Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section.*

**OF ANY EARLY RETURN, ASK WHICH CASE IT SKIPS AND WHETHER THAT CASE IS THE EXPENSIVE ONE.** `_seal_superseded_post_rip_work` returned before flushing the outgoing rip's report whenever nothing had been superseded — which is exactly backwards. A check still *in flight* is one the generation guard drops anyway; a check that has just *finished* is the one holding a 750 ms debounced write and nothing on disk, and the Start path wipes the fields it would have written. Measured: the MP3 rip's whole chain succeeded and the next rip began **655 ms** after its last result landed, so every value was computed correctly, on time, and discarded. The guard keyed on the wrong half of its own subject. **And the thing that caught it was the backstop added in the same change as the bug** — `verification_result_missing` fires on any gate claiming `"ran"` over a missing result, needing no cooperation from whatever dropped the work, which is the whole argument for writing the check that cannot be talked out of firing.

*The 2026-11-16 wording, verbatim from `CLAUDE.md` at `3e2f194a` (How to stop shipping the next one), moved here from §5.bw's former list so the question has one home (R236, 2026-11-25):*

- **OF ANY EARLY RETURN, ASK WHICH CASE IT SKIPS AND WHETHER THAT CASE IS THE EXPENSIVE ONE.** And write the backstop that needs no cooperation from whatever dropped the work — the check that cannot be talked out of firing. (`docs/testing.md` §5.bj.)

### §5.bk — Three defects, one shape: an album's facts stored on an object that is about to describe a different album

*2026-09-15, after the re-run. The shape underneath §5.bi and two of its
neighbours, fixed at the shape rather than at each instance.*

**Three defects in two days, all fixed where they were found, none of them fixed
at the root:**

| Found | Symptom | Fixed by |
|---|---|---|
| 09-14 | The report's `settings` block described a configuration the rip never ran under — `output_format: "flac"` for a WAV rip, with its own `verification.derived` saying `wav` two lines below | freezing the settings at Start |
| 09-15 am | Both derived-format transcodes dropped; **no `.mp3` and no `.wv` written at all**, under `✓ Bit-perfect` | moving the generation check from the work to the emit |
| 09-15 pm | The MP3 rip's whole chain *succeeded* and every result was discarded — they landed **655 ms** before the next Start, against a 750 ms debounce, and the Start path cleared the fields the pending write would have read | flushing unconditionally before the reset |

Each fix is correct and each was verified. **The root was none of them.** Every
per-album fact the report needs lived on the *window* as a `_last_*` attribute,
and the window's lifetime is "the current rip" — so each of those facts moved out
from under its readers the moment the next rip started. The file's own comments
described the mechanism without naming it as a defect: *"a `_last_*` snapshot,
like every other fact the report needs after the worker is gone"* — snapshotting
a disappearing owner's facts onto an owner that is itself about to move.

**What to carry.** *When the same fix keeps arriving in different clothes, the
thing being fixed is not the bug.* Three symptoms with nothing in common at the
call site — a settings block, a transcode, a debounce race — and one sentence
covers all three. The tell is that each fix had to **add a guard**: freeze this,
check that generation, flush before that reset. A guard is what you write when a
value's owner and its reader disagree about lifetime; three of them in two days
is the codebase asking for the lifetime to be fixed instead.

**The fix, and the one thing it does not do.** `ui/post_rip_record.py` gives the
album its own record, keyed by the rip generation that produced it and still
addressable after the next rip begins. A late CTDB, FLAC-integrity,
derived-verify, transcode or checksum result is now *written into the report of
the album it describes* rather than dropped. What a stale result still cannot do
is touch the status line or the buttons — those describe whatever disc is on
screen, and that distinction is the one the old code collapsed.

**A fix that expands the reachable state space arrives with states nobody has
run.** `CLAUDE.md` asks this of any change that makes a function answer where it
used to decline, and here the answer was concrete: late writes now *happen*, and
a write goes to a path. A path belongs to an album only while it still holds that
album — and choosing **Overwrite** on the already-ripped prompt sends the next
rip into the same folder. So a recovered result could have replaced a live
album's report with a finished one's: the contamination the generation guard
exists to prevent, re-entering through the door the fix opened.
`_folder_reclaimed_by_a_newer_rip` closes it by asking the only question that
settles ownership — *does a record with a newer generation name this folder?* —
and the guard is revert-proved **in both directions**, because a check that
refuses *every* late write also passes "nothing was clobbered" while silently
restoring the 655 ms data loss.

**And a dead field is a finding about the fix, not only about the field.** Nine
`_last_*` result attributes were left writing to nobody and reading from nobody.
Struck — but one test still asserted `_last_flac_verify_result is None`, which
after the refactor could only ever pass. *A check that cannot fail is
decoration*, and the refactor manufactured one silently, which is why the sweep
for them belongs in the same change rather than a later one.

**Honest accounting of what it cost.** `ui/main_window_rip.py` **grew** by 198
lines. The state moved out (24 attributes into a 184-line module, nine
declarations struck from the shared surface — the only ratchet entry this session
to go *down*); the plumbing to route it did not. Recording that here because a
ratchet raise filed as a win is how the next reader concludes an extraction is
finished when it is half done.

### §5.bl — A gate that could only be satisfied by the other side going last

*2026-09-21, closing round 22. Found by running our own `--status` on a round
that had just gone `GO`/`GO` and reading the line it printed.*

**The line was its own bug report:**

```
round-22: sent=yes returned=yes we-verified=yes (GO) they-verified=yes (GO)  -> OPEN
```

Both verdicts `GO`, and the round refused to close. `--release-gate` refused
every future release on the strength of it.

**The mechanism.** `HANDSHAKE-PEER-VERDICT` is a *transcription*: the author
writing down what the **other** side had declared at the moment they wrote.
`close_blockers` required the peer's newest file to transcribe our verdict as
`GO`. But on a round's final lap somebody speaks last, and **the side that
speaks first can only ever transcribe `OPEN`** — the closing verdict does not
exist yet. So the check was satisfiable only by a round the *peer* closes.

**Why three rounds of evidence said nothing.** Rounds 19, 20 and 21 all carry
`HANDSHAKE-PEER-VERDICT: GO` in our newest inbound file, because the fork wrote
the final lap in every one of them. Round 22 is the first round we closed. Their
lap 3 declared `GO` with a **pre-commit** — *"if your lap declares GO this round
closes at four"* — so no lap 5 of theirs exists, and their honest `OPEN` would
have held the round open **permanently**.

**The sharp part, and the reason this is a §5 entry rather than a one-line fix:
the pre-commit is the mechanism this project adopted to make rounds terminate.**
`CLAUDE.md` Critical rule #12 calls it *"the one that actually ends rounds"*,
adopted after round 7 took 37 laps. A close gate that no pre-commit close can
satisfy **defeats the only mechanism that ends rounds** — silently, and in the
fail-closed direction, which is the direction that looks responsible.

**What the check was actually protecting, and how the fix keeps it.** A
transcribed `HOLD` must block: *"they did not object" is never "they agreed"*,
and a peer objection written down honestly is real evidence. The defect was
conflating that with `OPEN`, which is not an objection but an absence. The fix
separates them and discharges the stale transcription **at the round level**,
which is the only place holding the two facts that discharge it:

* **our own verdict is `GO`**, read first-hand from our own newest file — a
  stale mirror must never outrank the original it mirrors; and
* **our closing lap came after theirs**, which is what makes their `OPEN`
  *stale* rather than *wrong*. If our `GO` predated their file and they still
  wrote `OPEN`, the two sides disagree about what we said — a real discrepancy,
  and it still blocks.

Dropping either condition re-opens a hole, so both are pinned by
`scripts/revert_probe.py`, including an `expect: "unaffected"` revert asserting
that the `HOLD` limit does **not** move with the discharge. A limit that moves
with the thing it limits is not a limit.

**The transferable question.** This is *can this check be satisfied by the wrong
thing?* asked in the mirror — ours could be satisfied by the *right* thing only
under a condition nothing guaranteed. So, of any cross-party gate:

> **Does satisfying this require the other side's artifact to record a state
> that only comes into existence after that artifact was written?**

If yes, the gate is not checking agreement; it is checking turn order. And the
population that would reveal it is *the rounds we close*, which was empty for
21 rounds — the same closed-population trap as §5.ao, arriving as "every
observation so far had the peer going last".

**Reported to the fork as a NEXT-ROUND item** under the standing *a fix we find
in ourselves that could help them* rule, whose bar is *could in any possible
way*. Their gate reads our transcription of their verdict by construction, so
the mirror is theirs to check — we report the **shape** with our citation and do
not assert a mechanism in their code.


### §5.bm — I piped the command whose output was the work list

*2026-09-21, found while cutting v0.6.52 — in the file the release was editing.*

**Two `<<<<<<< HEAD` blocks were committed into `CHANGELOG.md` and shipped to
`main`**, through nine green CI jobs and a squash merge (#235). They were found
only because the next release touched the same file.

**Why no gate caught it.** `lint` is `ruff`, which does not read Markdown. The
`changelog` job checks that `[Unreleased]` is empty and the tag's section exists
and is non-empty — both **true** of a file with conflict markers in it. Nine
jobs, and the failure sat in the gap between what two of them looked at.

**Why I did not catch it, which is the part worth keeping.** The merge ran as:

```
git merge origin/main 2>&1 | tail -6
```

**The output of that command IS the list of files needing resolution.** Two
conflicts appeared in the visible tail and I resolved them; `CHANGELOG.md` was
above the cut. The verification I then ran was:

```
grep -n "^<<<<<<<" docs/session-log.md tests/test_critical_rules_are_enforced.py
```

— the two files I already knew about. So the check's population was the answer it
was checking, and it confirmed exactly the subset it started from. `git status`
would have said `UU CHANGELOG.md`; I never asked it.

**This is the repo's own rule arriving through the tooling rather than the
product.** *"A silent truncation reads as completeness"* is written down three
times here, each about a capture path in the application — the ripper's output,
the cancel-path read loop, the diagnostic bundle. It had never been written down
about **the commands I drive the repo with**, and that is where it bit.

Three things to carry:

* **Never pipe a command whose output is a work list.** `tail`, `head` and
  `| head -N` on `git merge`, `git status`, a test summary or a linter are the
  shape: the elided part is not noise, it is the rest of the job. The same
  reasoning `scripts/check.py` exists for — *"a command that never needs a pipe,
  rather than a rule to remember while typing one"* — applies to git.
* **Verify over the population, not over the findings.** Grepping the files you
  already know about cannot discover one you missed. Ask the tool that knows the
  whole set (`git status`, or a sweep over the tree).
* **A marker is unambiguous, costs nothing to detect, and needs no judgement** —
  which makes a person the worst available check for it.

**The gate** is `tests/test_critical_rules_are_enforced.py::
test_no_file_carries_an_unresolved_conflict_marker`: every text file in the tree,
anchored at column 0 and requiring the label git writes, so prose *about* markers
(including that test) does not trip it, with a `>= 300` examined floor so it
cannot pass by finding nothing. Proved by reintroducing the exact bytes that
shipped — it reports `CHANGELOG.md:18`, the line the real one was on.

**And the restore was the dangerous half, as §5's own entry on `revert_probe`
says.** `CHANGELOG.md` held an uncommitted version bump at that moment, so
`git checkout --` would have restored it to HEAD and destroyed the release. Copied
aside, restored from the copy, verified by hash.


### §5.bn — A gate that is right about one sentence and blind to the next one

**2026-09-22.** The README announced, in bold, *"the first `full-green` row this
project's field-evidence ledger has ever carried"* and *"`0.7.100` is gated on a
full hardware pass, **which this is**"* — a week after that row had been
re-graded `partial` on the maintainer's ruling, in the same commit that wrote
*"Six rows, six `partial`, zero `full-green`. No full-green pass has been
achieved."* Two documents in one repository, one asserting what the other denies,
and the false one is the page a stranger opens first.

**Three gates existed and none could see it.** The doc-stamp gate records *when*
a page was edited and the README had been edited for 0.6.52. §1 of
`test_no_stale_version_claims.py` compares **version strings**. The pin gates
match `_INSTALL_CLAIM` — a present-tense *install* sentence — and separately ask
only that the current pin appear **somewhere** in the corpus. So a wrong pin in
any other present-tense sentence satisfies both halves, which is what happened:
*"Platterpus pins a fork — currently `fe4d2c4` … approved by handshake round
18"* sat inside a **⚠ READ THIS BEFORE YOU RUN** box, five rounds stale, forty
lines from a correct mention of `2cce60d` that kept the positive half green.

**The most instructive part is the `--version` example.** It printed the stale
banner under a comment saying the line *"must match the banner named earlier on
this page"* and recording that it had been **four pins** stale until 2026-09-13.
By 2026-09-22 it was two pins stale again — the same line, the same failure,
under a note describing the failure. *A comment where a check belongs is not a
fix* (`CLAUDE.md`), arriving inside the sentence that had already learned it.

Three things to carry:

1. **A claim and a number are different subjects.** Every gate here compared a
   version string or a stamp; the expired claims were about the **ledger**, the
   **severity table** and the **pin**, and no gate read those tables. Ask of a
   promise in a document: *which committed artifact settles this, and does
   anything compare them?*
2. **A positive check answered by "somewhere in the corpus" is not a sweep.** It
   licenses any number of wrong mentions provided one right one exists. Sweep the
   **statements of identity** — `platterpus-fork-g<sha>`, `+platterpus.<n>` —
   and require each.
3. **A count that does not add up is a free signal and nobody was reading it.**
   The page said *"17 sections are archival, 3 are UX"* in a paragraph implying
   21 sections. 17 + 3 = 20. The arithmetic was visible on the page for eight
   days.

Gates: `test_every_ripper_build_tag_in_a_user_facing_doc_is_the_CURRENT_one`,
`test_the_readme_may_not_CLAIM_a_full_green_the_ledger_does_not_carry`,
`test_the_readme_section_counts_match_the_severity_table` — each derived from the
committed table it is about, so each lifts by itself when the fact changes.

**Fourth instance, the same day, and it is the one that matters most.** Round 23
closed hours after §5.bn was written. Closing it moved `APPROVED_BY_ROUND` 22 →
23 and `APPROVED_FOR_PLATTERPUS_VERSION` "0.6.51" → "0.6.52" — a gate in
`test_fork_source.py` forced both, correctly, off the closed-round record. The
README then went on saying *"rounds 1 through 22 are all closed"*, *"Platterpus
`0.6.51`"* and *"approved by handshake round 22"*: three live claims about which
round approved the build a user is about to install, and **every sweep added with
§5.bn passed**, because they cover the ledger, the severity counts and the build
tag and none of them reads the round or the app version.

So the lesson sharpens: **a gate whose subject is "a claim that decays" has to
enumerate the claims, and each one it misses is invisible in exactly the way the
others were.** Adding three sweeps does not make the class handled; it makes
three members of it handled. The new sweep derives from `handshake_approval`,
which is itself derived from the record, so it is two links of one chain rather
than a second opinion.

And its own floor earned its keep immediately: the first version of the
approved-pair pattern used `[^.]*?`, which cannot cross the dots in
`0.9.4-rc2`, so it matched nothing — and the `checked >= 3` clause failed rather
than letting a sweep that had stopped matching report success.

**Fifth, found by the pre-round-24 document audit the same evening — six more
members, and the scope keeps shrinking without the flaw going away.** With every
gate green: the README counted the ledger at *six* rows in the release that added
the seventh; `PLANNING.md`'s KDD-35 status still reported the re-graded 2026-09-12
row as the first full-green one; `DEPENDENCIES.md`'s cyanrip row named
`fe4d2c4`/round 18 for the second review running; `docs/rig-session.md`'s header
named `v0.6.30`/`d9c058c`, twenty-three patch versions stale under a v0.6.52
footer; and the standing status the fork reads between rounds said *"approved by
round 21, for 0.6.50"* in its table while its heading said *"round 23 CLOSED"* —
and passed, because its gate asks whether *"round 23"* appears **anywhere** in the
file, and the heading supplied it.

**Then my own replacement gate did it one level down.** Scoped to the `approved
by` row, it passed with the row's head reverted to round 21 / 0.6.50, because the
row's own explanatory prose says *"round 23 reviewed `2cce60d`"* and *"not a
repeat of 0.6.52's"*. The revert probe caught it before commit. So point 2 above
generalises past the corpus: **the file lent its number to the section, the
heading to the table, the row's prose to the row's claim.** Narrowing the region
does not fix a check that asks *does this text appear in here?* — only reading the
claim's **declared position** does (the cell head, the fenced header, the one table
row that makes the assertion). Ask of any scoped check: *what else in this region
says a number, and would it satisfy me?*

Gates: `test_a_doc_that_COUNTS_the_ledger_rows_counts_them_correctly`,
`test_the_dependency_table_names_the_CURRENT_ripper_pin`,
`test_the_rig_sheet_header_names_the_CURRENT_pair`, and
`test_the_APPROVED_BY_row_itself_names_the_approval_record` (which reads the cell
head, and is revert-proven against the prose that fooled its first version); the
full-green gate now reads `PLANNING.md` too and tolerates the backticked spelling
that kept that status line out of its pattern.

**Sixth, and the end of it, 2026-10-07: the copies went instead of the gates
growing.** The maintainer called both repos *"much too formal"* and chose to stop
hand-copying the ripper pin, its build tag, the approving round and the approved app
version into prose. README, `DEPENDENCIES.md`'s cyanrip row, the hardware checklist,
`docs/test-plan.md`, the former `cyanrip-known-issues.md` (now `docs/cyanrip-fork.md` Part E), `docs/rig-session.md`'s header
and the standing status's *As of* table now point at Help → About,
`deps/fork_source.py`, `handshake_approval.py` and the generated map in
`DEPENDENCIES.md`. With nothing left to check, the gates that only kept those copies
in step were deleted: `test_no_user_facing_doc_claims_a_RETIRED_ripper_pin_is_installed`,
`test_the_install_claim_names_the_CURRENT_pin`,
`test_every_ripper_build_tag_in_a_user_facing_doc_is_the_CURRENT_one`,
`test_the_readme_names_the_ROUND_and_APP_VERSION_the_approval_record_holds`,
`test_the_dependency_table_names_the_CURRENT_ripper_pin`,
`test_the_rig_sheet_header_names_the_CURRENT_pair`, and in
`test_standing_status_is_current.py` the pin, approving-round and `approved by` row
tests. This section's lesson, taken to its end: **a claim that decays on every pin
move is cheapest to check by not making it**, when the code that holds the fact is
already one click away for the reader. The ledger, severity-count, version-banner
and open-round gates stay, because what they read is not in code or forbids a stale
claim without requiring anyone to write one.

### §5.bo — The conformance row passed and the gate did not conform; the coverage check exempted what it existed to require

**2026-09-22, found by rehearsing round 24 in a scratch worktree.** Shared-spec row
C15 is *"`HANDSHAKE-PROTOCOL` higher than implemented → refuse rather than guess"*.
Its test asserted that `protocol_refusal()` **returns a reason** — and that helper had
one caller, `--check`. `round_status` and `--release-gate` read the verdict of a lap
one version ahead and closed the round on it: our v4 `GO` plus a peer v5 `GO` read
CLOSED and the release gate exited 0 while `--check` refused the same lap. The row was
green for the whole life of the protocol. *Requested, not happened* (`CLAUDE.md`),
inside the one table this project says is **run, not read**.

**The first fix's test was vacuous too, and in an instructive way.** Its fixture
declared protocol 6 and omitted `HANDSHAKE-PEER-VERDICT-SOURCE`, so v5's own C41 rule
(6 counts as "5 or more") refused it — and the test passed with the version refusal
deleted. The revert probe said VACUOUS. A fixture meant to isolate one fault must be
**complete under every other rule the gate enforces**, including rules added in the
same change.

**Then the coverage check, the same day.** `test_every_conformance_row_has_a_test_here`
treated every row after the v3 heading as pending, unconditionally — while §8 says the
split exists *"so bumping `PROTOCOL_VERSION` turns them on with no second edit"*. Both
gates reached 4 in round 9; the sixteen v3/v4 rows stayed exempt for thirteen rounds
and not one has a row-named test. Bumping to 5 would have exempted C37–C42 the same way.
A deferral keyed on a heading and not on the version it names is a permanent exemption
with a temporary-looking reason.

Three things to carry:

1. **Test a conformance row at the surface the row describes.** A row says what the
   *gate* does; a helper returning the right value is evidence about the helper.
2. **One predicate, every caller** — and when a predicate has one caller, ask which
   other path answers the same question without it.
3. **A deferral must name the condition that ends it, in code.** "Pending" with no
   version attached ended nothing.

Gates: `test_C15_the_GATE_refuses_a_higher_protocol_not_only_the_helper`,
`test_C15_the_gate_and_the_checker_give_ONE_answer`, the version-keyed split in
`test_every_conformance_row_has_a_test_here` (its ratchet of rows without one emptied on
2026-12-24 and went), and `tests/test_every_inbound_lap_passes_check.py`.

**And a test named for a row is a claim, not the row** (2026-12-27, TASKS R453). On
2026-12-24 the last row without a named test got one, and we told the fork that all
fourteen now had one. It asked a harder question of its own gate, *does the row's case, fed to the gate,
change its answer*, and six of its rows failed it. Asked of ours, nine rows had tests
that never called the gate and about twenty had tests that saw only one of its two
answers, and behind them the gate closed a round it should have refused (C29). So for
any table of rules: **feed the case to the thing that decides, twice, once with the one
difference and once without, and assert that the answer moved.** A test that sees a
refusal alone passes on a gate that refuses everything.
Gate: `tests/test_every_row_changes_the_gates_answer.py`.

### §5.bp — A sent lap is an implementation too: it promised a trigger the code does not use

**2026-09-23, round 24.** Our lap 2's `HANDSHAKE-PIN-POLICY` said, in prose written by
hand: *"Our `FORK_PIN` rolls `2cce60d` → `3e01bb3` when round 24 closes on BOTH gates —
on your pre-committed next lap … Not before."* The maintainer released the lap; our gate
read round 24 CLOSED; `python3 scripts/check.py` went red on
`test_the_pin_is_the_one_the_newest_closed_handshake_round_verified`, whose failure text
reads *"A CLOSED round approves the pin it DECLARES. Rolling it forward is the post-close
step; do not relax this check."* Both were right about their own subject. They disagreed
because under protocol v5 **the two gates close on different laps**: ours resolves the
fork's `PEER-VERDICT-SOURCE: none` to our newer, released lap (§5b step 3), theirs reads
"enumerated" literally until v6 and needs their own lap 3. So "the round closes" named
lap 2 on one side and lap 3 on the other, and a promise written against one was checked
against the other.

**The lap was the wrong half, and it could not be fixed**: it was sent, and its bytes
are pinned in `SENT_LAPS`. The code rolled the constant, the release that ships it to
users was held for their lap 3 (which is what the promise actually protected), and the
discrepancy was told to the fork in the standing status rather than left for them to
find.

Three things to carry:

1. **A statement to a peer about what our code will do is a second implementation of
   that behaviour**, and it drifts like one. Generate it from the code's own constant
   (`handshake.PIN_ROLL_TRIGGER`, written into every emitted lap, citing the check that
   enforces it) and refuse a lap that restates it by hand (`pin_policy_problems`, from
   round 25). This is *two surfaces, same key?* with one surface being prose.
2. **When two gates can answer "closed" differently, the output must say which one it
   is.** A bare CLOSED from our gate while theirs said OPEN is how I nearly read our close
   as the bilateral one my own lap described. `CLOSED_ONE_LAP_EARLY_NOTE` says so on
   `--status` and on an allowed release, and retires with v6.
3. **Conflicts between a promise and a gate get resolved by what the gate protects, not
   by relaxing it.** The check forbids waiting because a closed round whose pin has not
   rolled stamps the approved build `unapproved`. The promise forbade *shipping* before
   the peer's gate closed. Both are kept: constant on `main`, release after lap 3.

Gates: `test_the_emitted_skeleton_states_the_pin_roll_trigger_our_code_enforces`,
`test_a_round_25_lap_promising_another_pin_roll_trigger_is_refused`,
`test_the_sent_round_24_lap_is_grandfathered_not_rewritten`,
`test_a_close_one_lap_before_a_literal_peer_gate_SAYS_so` and its contrast
`test_a_close_both_gates_agree_on_prints_no_early_note` — six reverts probed, six
detected.

### §5.bq — A test that reads the live constants can only check the round that is open

**2026-09-24, round 26.** The maintainer started the acceptance run on 0.6.54 with the
build round 26 reviews installed, `df91ae7`. Section A stopped it at the first
assertion: *"the installed cyanrip is NOT platterpus-fork-g3952c03 (and NOT
platterpus-fork-gdf91ae7…)"*, followed by the banner, which read
`platterpus-fork-gdf91ae7`. The check accepted only `3952c03`, round 21's trial build.
`FORK_TEST_PIN` is a standing constant that keeps the last trial build any round
nominated. Round 26 names none, and `rig_installs_the_test_pin()` already knew that
a trial build belongs to one round. It had learned that at round 24, and the build
picker had been moved onto it the day before. Four surfaces had not: section A, the
evidence manifest's "expected build" line, the dependency report's explanation of an
installed build, and the ripper update check. Each read the raw constant.

**The test for section A was green throughout, and it was pinning the defect.** It
read the live constants and asserted round 21's shape: when the trial build and the
reviewed pin are different programs, the reviewed pin must be *refused*. When round
26 opened, that assertion went on passing, because the defect it now asserted was
exactly "refuse the build under test". A test that reads the current constants can
only ever check the current round's shape. It cannot tell a rule from the state the
rule was written in.

Three things to carry:

1. **Fix a stale-key defect at every consumer of the key, not at the one that was
   reported.** The picker fix of 2026-09-23 was right, and it was one of five. A grep
   for the constant would have found the other four in a minute. This is §5.o again,
   and this time the cost was the maintainer's run.
2. **Pin round SHAPES, not the current round.** The replacement tests fix the
   constants to named shapes that have really happened: round 16 (trial build, same
   program), round 21 (trial build, different program), round 26 (no trial build, stale
   constant). Each shape stays checked whatever round is open.
3. **Assert the relation between surfaces, on the live constants, as well.** "The
   build the app tells the operator to install is one section A accepts" fails on the
   day the two disagree, which no test of either side alone can do.

Gates: `test_section_a_accepts_exactly_the_builds_the_round_allows` (three shapes),
`test_the_build_the_app_installs_is_the_build_section_a_accepts_TODAY`,
`test_a_test_pin_from_an_earlier_round_is_retired_not_current`,
`test_a_rig_still_on_an_earlier_rounds_test_pin_is_told_it_is_retired`. Two reverts
probed, both detected, and the round-26 row fails on the old code with the
maintainer's exact symptom.

**The second half, 2026-09-26: a SKIP is the same defect, and quieter.** Round 27
closed, and the next suite run skipped one more test than the last. The picker's
second-row test skips when the menu has one row, which it does whenever no round is
open. Looking for the rest found tests that had not checked anything since round
21: the two tests of the test-pin failure message skip unless a round names a
separate trial build, and two menu tests returned early in the same case. Every round
since has named none. A rule that reads live constants is only exercised in the
round the tree is in, and a skip reports that as "not applicable" rather than
"not tested". The fix is the carry-over above, made one call:
`conftest.supply_round_state(monkeypatch, state)` puts `fork_source` into
`"no-round"`, `"round-open"` or `"round-with-test-pin"`, and checks the two
predicates afterwards so a state it failed to build fails there. The two menu lines
that were computed once at import (`test_target_why`, `under_review_target_why`)
became functions so a supplied state reaches them too; production text is
byte-identical. **Keep the live-state branch where the SUBJECT is live**: the doc
sweeps in `test_no_stale_version_claims.py` check committed prose against the tree's
real state, so they branch on it by design, and each has a separate test of its
detector on synthetic text. Four reverts probed, each detected.

### §5.br — A killed process prints no diagnosis, so the exit status has to be read as one

**2026-09-24, 0.6.55 on round 26's build under test.** The acceptance run reached its last
step at **258 of 261**. All three failures were one event: 95 s into section F's
whole-disc rip, with nobody at the keyboard, the ripper printed `Trying to quit` and
exited **137** 87 ms later. 130 ms after that, the next call through the Distrobox
wrapper failed with podman's own *"unable to start container … /etc/passwd: no such
file or directory"*. The container had been stopped underneath the rip, and
Platterpus had sent no signal. F's `expect-rip-complete` failed, then its
`expect-verification`, then section G's `rig-check`, which grades F's log. Every
other section passed, including N's three-hour whole-disc secure re-read (14 of 14
converged, 13 of 14 AccurateRip-verified).

What sent the signal is not in anything we capture: our logs see only the result.
The four defects below are ours. Each is a fact we held and did not use.

1. **The user read "Rip failed — no diagnosis was captured".** The worker's only
   feed into `failure_hint` was a matched line of the ripper's *output*, and a
   process that is killed does not get to print why. The exit status was the
   diagnosis. cyanrip's own codes are 0–5, so 137 is SIGKILL, and a signal comes
   from software, never from a disc or a drive. `ripper_exit.py` now says so, and
   the worker passes in whether *it* sent the signal, since a stop we caused must
   never be described as coming from outside.
2. **The report said `gates.ctdb: "ran"` over a rip that never reached the checks.**
   Every post-rip check starts only after a successful rip. On a failed one, "ran"
   was the settings describing the work, which is the §5.bi field-from-the-request
   defect a third time. The backstop then filed `verification_result_missing` about
   work that was never dropped, because it was never begun. A gate on an unfinished
   rip now reads `RIP_DID_NOT_FINISH_GATE`.
3. **`expect-verification` waited its full 600 s for results that could not arrive,**
   then blamed "still running, or superseded". Neither was true. Ask of any wait
   *can the thing I am waiting for still happen?* When the answer is written in the
   same file the wait is polling, the wait must read it. It now FAILs on the first
   poll, saying the section's checks are **untested** by this run, never passed.
4. **The evidence could not be tracked down, which is what the maintainer asked
   for that same day.** Each screenshot step wrote 21–23 PNGs. About a dozen were
   100-byte renders of 2×2 frames Qt never showed. The step's headline
   `<name>.png` was a render of a **hidden** release picker, the same 47,191 bytes
   at every step, because the list was in Qt's order and nothing was active. Four
   hidden pickers and two hidden Settings dialogs were still alive because the
   window parented them and nothing freed them. And each rip's own bundle still
   went to the app's data directory, outside the one session folder. Now only
   on-screen windows are photographed, the main window first, and every other
   window is named with *"no picture: not on screen"*. The dialogs are freed after
   use, and per-rip bundles go to the session's `ripbundles/`.

**The second reading, with the fork's lap 4, found two more, and neither was in
any failure.** Both came from reading the artifacts rather than the verdicts:

5. **Every track row said "⟳ Ripping" after "Done — all 14 tracks ripped
   cleanly".** The rip worker matched a finished track with its own copy of the
   pattern, and that copy knew only the `<= .13` wording. The parser had learned
   `Track N read successfully!` in the same change that introduced it (`.14`); the
   second copy had not. So on our approved build the "Done" mark never arrived, the
   overall bar lagged, and **the per-track partial report, the one record that
   survives a SIGKILL, was never written.** Nothing failed, because no assertion
   read the row status and no test fed the worker the new line. The worker now
   reads the parser's pattern. The lesson is §5.o at the scale of one regex:
   **a second copy of a pattern does not learn a new wording.**
6. **One track held wrong audio and passed as "partially accurate".** Section J's
   track 1, ripped straight after the cancel, is `0E91CD1A`. The five other rips of
   that track all read `B0D122E7`, an exact AccurateRip match. Only `Accurip 450`
   matched, and that checksum covers **one frame**
   (`cyanrip@df91ae7:src/checksums.h:74-78`). We accepted it because the run had
   turned offset-variant re-reads off, which is also our default, and our report
   called it *"an offset-variant pressing"*, a cause nothing measured. It is a check
   whose name claims more than it covers. Queued for the next round, on both sides.
   **The default half is done**: offset-variant re-reads are on by default in the release
   after 0.6.56 (KDD-27 amended, gate
   `test_a_one_frame_offset_variant_match_is_re_read_by_default`, fed this log). The
   wording half was agreed in round 27 and is done (§5.bs).

The general rule, and the reason it is here rather than only in the log: **when a
failure's cause is outside us, what we owe the user is an accurate account of what
we saw, and we had all of it.** "No diagnosis was captured" was not modest; it was
false. Gates: `tests/test_ripper_exit.py`,
`test_a_ripper_killed_from_outside_is_explained_not_called_undiagnosed`,
`test_a_rip_we_stopped_is_never_described_as_stopped_from_outside`,
`test_a_rip_that_did_not_finish_claims_no_check_ran`,
`test_expect_verification_fails_at_once_over_a_rip_that_did_not_finish`,
`test_zero_track_parse_of_a_failed_rip_fails_and_says_why`,
`test_screenshot_photographs_only_windows_on_screen_main_window_first`,
`test_the_settings_dialog_and_release_picker_are_freed_after_use`,
`test_a_rips_own_bundle_lands_in_the_acceptance_session_folder`.

### §5.bs — A number in a name is not a unit: `Accurip 450` was read as an offset for two months

**What happened.** cyanrip prints `Accurip 450: <crc> (… track is partially accurately
ripped)`. This project read the `450` as an **offset** and built a whole vocabulary on
it: *"the +450-frame offset-variant pressing"*, a field called `accuraterip_offset`, a
setting called "re-read offset-variant tracks", a tooltip saying such a track is
*"usually just a different pressing and perfectly fine"*, and a status note saying the
audio is *"almost certainly correct"*. The fork's source says otherwise in five lines:
`acu_sum_1_450` adds the samples of **frame 450 and no other**
(`cyanrip@df91ae7:src/checksums.h:74-78`), and the line is only printed after both
whole-track checksums missed (`src/cyanrip_log.c:594`). The `450` is a **frame index**.
And the "pressing" story cannot be true of that check at all: a pressing shifted by an
offset moves frame 450 too, and a submitted pressing would have matched its own
whole-track entry (`src/accurip.c:304-317`). Section J's track 1 on 2026-09-24 held
wrong audio and passed it.

**The same misreading produced a false proof, and we sent it to the fork.** Round 24
lap 4 cited track 5's identical `4CCBCF89` on two runs as evidence of *"an offset-variant
pressing, not a bad read"*. That is the frame-450 checksum, so two runs agreeing on it
say only that frame 450 read the same. Across six filed rips track 5's whole-track CRC
is `E0036697` four times and `6902BCF0` twice. The check looked like corroboration
because the number sat in a field whose name had already decided what it meant.

**Three things to carry.** **(1) Read a number in a name as a label until the source
says what it counts** — `450` could have been an offset, a version, a sector or a frame,
and only one line of C decides. **(2) Every sentence built on a wrong name inherits it**,
including the ones written to be careful: the "never call it verified" rule was right
and still said *pressing* in every surface it protected. **(3) When a name turns out
wrong, the evidence you gathered under it needs re-reading, not only the wording** —
the wording fix alone would have left the round-24 claim standing. The words now live
in one module, `one_frame_match.py`, and `tests/test_one_frame_match.py` sweeps every
surface against the real section J log with a floor and a ban. The EAC-compatible log
was left alone at first: in round 7 (lap 11, H4) both sides agreed not to reword it
one-sidedly. Its new wording was agreed in round 27 and comes from the same module.

### §5.bt — A child inherits its starter's unit: a closed window still owned the container

**What happened.** On 2026-09-23 section F's whole-disc rip was killed 95 seconds in,
because the `ripping` container died underneath it. Round 26 lap 5 told the fork it was
killed *"from outside both programs"*. The host journal, read on the rig on 2026-09-24,
says the container belonged to **an earlier Platterpus window**. That window started the
container, updated and relaunched itself inside the same systemd unit, and was closed
three minutes before the rip. Its unit stayed alive, because the container's monitor
(`conmon`) was still inside it. When that unit ended, the container went with it.

**Why the monitor was there.** podman leaves `conmon` in the caller's cgroup whenever
`INVOCATION_ID` is set (`containers/podman@5866b09:libpod/oci_conmon_linux.go:183-186`).
systemd sets it for every service, and KDE runs every app as one, so every child we
spawned inherited it: the ripper wrapper and every other Distrobox export, each of which
can start the container. A stand-in app on the rig reproduced it: with the variable, the
container died when the app's unit ended; without it, `conmon` got its own
`libpod-conmon-…scope` and the container survived. **What ended the unit at 21:16:15 is
still not identified** (no podman stop or kill, no systemd stop job, no OOM, no logout).
The fix removes the vulnerability, which was ours, and names no trigger.

**Three things to carry.** **(1) A child inherits more than its arguments.** It inherits
the environment and the cgroup, and so the lifetime, of whatever started it, and a
service's children stay in that service. `container_scope.release_launcher_unit_hold`
now removes the variable at the top of `app.main`, before anything spawns. **(2) "From
outside" is a claim of absence, and it needs the same check as any other.** Nothing
Platterpus logged could see who owned the container, so "not us" was never measured;
the journal answered it in one command. **(3) Test the child, not yourself.** The
regression test spawns a real child and reads *its* environment, and a second test runs
`app.main(["--doctor"])` and records the variable at the first step that can spawn.
`--doctor` now names the container's owner, because a container started from a terminal
still belongs to that terminal. `tests/test_container_scope.py`.

### §5.bu — A sweep's population is what it collects, not what its name says: inline regexes went untimed

**2026-09-26, found by turning the suite parallel.** The first parallel CI run failed
`test_a_pathological_csv_row_does_not_stall_the_loader` on two legs, at 1.15 s and
1.06 s against a 1-second bound. It read like CPU contention between workers, and
contention was only the trigger. Serially the loader already took **0.54 s**, and
all of it was one inline `re.sub(r"\s+-\s+", …)` in the drive-name normaliser.
That pattern is quadratic on a run of spaces with no hyphen: 0.010 s, 0.033 s,
0.135 s, 0.54 s as the run doubles from 2,500 to 20,000. It runs on every row of the
user's drive-offset CSV, on the GUI thread, before the window is shown.

`tests/test_regex_bounded_time.py` exists to catch exactly this, and reported the
codebase clean. **Its collector read only `re.compile(...)` calls**, 154 of the 163
literal patterns in `src/`. The 9 inline `re.sub`/`re.search`/`re.fullmatch`
patterns were outside its population, and nothing in its output said so. Widening
it found two super-linear patterns, and one of them was a false alarm the
measurement made: `.+\.txt\.\d+` is quadratic under `.search`, but its only call is
`re.fullmatch` on a filename, which is anchored and linear. So an inline pattern is
now timed the way its call site runs it, and `compile` keeps the worst case because
a compiled pattern does not say how it will be used.

Three things to carry:

- **A sweep's population is a claim, and needs a test of its own.** "Every
  compiled regex" was true of the collector's name and false of the codebase.
  `test_the_sweep_reads_inline_calls_and_times_each_as_it_runs` pins the pattern
  that was missing, so the population cannot quietly narrow again. The calls whose
  pattern is not a literal stay outside it. The docstring named the two in `src/`
  in prose until 2026-10-05, when the sweep was extended to `scripts/` and `build/`
  (TASKS `scripts-outside-gates`) and the tooling brought thirteen more. Prose
  cannot fail, so they are now counted per file in `_UNTIMED_CALLS`, with the reason
  each cannot stall, and `test_every_pattern_the_sweep_cannot_read_is_ledgered` holds
  that ledger to the tree in both directions.
- **The INPUTS are a population too** (added 2026-10-05). The sweep feeds each
  pattern runs of one character, so a pattern that only backtracks after a literal
  prefix has matched (`Read stalls: x`, `KEY: x`) never reaches its slow region, and
  the sweep reports it linear. Extended to `scripts/`, it passed all 88 tooling
  patterns while two of them took a third of a second on one 8,000-character line;
  both were found by building the line by hand. Same shape both times, a lazy
  capture before trailing whitespace (`\S.*?\s*$`), which retries the whitespace at
  every step; the greedy `\S(?:.*\S)?` reads the same text in linear time. The
  same shape in `src/` and the change to the sweep are TASKS "Found while
  integrating" (4). A clean sweep says nothing about inputs it cannot construct.
- **A second measurement under the same conditions is not a second witness**
  (added 2026-09-27). The sweep called a pattern super-linear only if it was slow
  twice, and it took the second timing immediately, at the same two sizes. On a
  loaded CI leg that flagged `cyanrip_log._TRACK_ELAPSED_SECONDS` at 8.4x and then
  8.5x; measured here it grows 3.8-4.3x per 4x of input on Python 3.11, 3.12 and
  3.13, to 32,000 characters. The same noise produced both numbers, so they agreed
  without being independent. The confirmation now times a 4x larger input pair,
  where fixed per-call costs stop swamping a 50 microsecond search and a real
  offender still fails. That is *my two witnesses are related*, arriving through a
  retry.
  - *Corrected the same day: that named the wrong mechanism, and the larger pair
    did not fix it.* Under a loaded full-suite run the larger pair failed too:
    `uiscript.script._TOKEN` at 9.6x and 9.6x. Reproduced with eight busy-loop
    processes on four cores: single sizes read 4x their idle cost as a block (178 us
    against 47), because the whole measurement landed in someone else's timeslice.
    The three rounds whose minimum was meant to drop a hiccup run back to back, in
    the same slice, so they share it. The sweep now times on the thread's CPU clock
    (`time.thread_time`), which does not count descheduled time; the same
    experiment then read 3.6-4.9x at double and quadruple oversubscription. **Ask of
    any timing check what its clock counts besides the thing being timed.**
  - *2026-09-28: a test of the detector must be held to the detector's standard.*
    `test_the_confirmation_clears_the_pattern_ci_flagged_on_noise` read 8.9x on
    #269's 3.12 leg, a docs-only change, for a pattern that measures 3.9x here
    (median of 300; max 4.8x with the whole suite on every core beside it). The
    runner's noise was not reproduced. The sweep calls a pattern super-linear only
    when two measurements agree, and this test failed on one, so it was failing at
    the rate of a single noisy sample. It and its quadratic twin now settle as the
    detector proof does (`_settled`): one wrong answer is forgiven, a wrong answer
    on every attempt fails. They settle on the confirmation's **verdict**, not the
    ratio printed beside it, because a confirmation that answered `True` with an
    honest ratio would pass a test that read the ratio; the revert probe of that
    case is what caught the first draft doing exactly that.
- **A test near its bound is a measurement, not a pass.** The loader test sat at 54%
  of its budget for weeks. A generous bound is right for "not stalled", and it also
  hides a regression until something else moves the timing. The fix added a test
  that names the function and asks for milliseconds.
- **Parallelism is a new state, and this is what it exposed.** Phase 2 asked
  whether each test was safe to run concurrently and did not ask which timing
  bounds would move. Every wall-clock assertion now shares a CPU with three others.
  This one was worth failing over, because it was hiding a real defect; the next
  one may be a real flake, and it gets diagnosed the same way before its bound is
  touched: time it serially, and look at where the time goes.

### §5.bv — A test that reads git history can pass on the pull request and fail on `main`

**2026-09-26, found by `main`'s own CI on #258's squash merge.** The PR's run was green
on all four legs. `main`'s run, on a tree identical byte for byte, failed three tests
of the lap checker, all saying *"commit a7b51a8 is not reachable from HEAD"*.

The two runs differ in exactly one input, and it is not the tree:
- **On a pull request, `HEAD` is the merge of the branch into `main`**, so every commit
  the branch ever made is an ancestor.
- **On `main`, `HEAD` is the squash commit**, which has none of them as ancestors.

Our worked example cited six of those branch-only commits, because the real round 27
lap 5 did. So a check reading *"reachable from `HEAD`"* passed where the branch's
history happened to be present and failed where it was not.

Two things to carry:
- **Ask of any test that reads git history: is its answer a property of the content,
  or of which ref happens to be checked out?** CI fetches the whole history
  (`fetch-depth: 0`) and still differs between runs, because `HEAD` differs. The
  earlier depth-1 lesson (the comment above `fetch-depth: 0` in `ci.yml`) was about
  history missing. This one is about history present in one run and absent in the
  other.
- **In a repository that squash-merges, a commit on a session branch never reaches
  `main`.** A lap written on the branch cites commits that last only as long as the
  branch does. The lap checker now says so (`LSL.offrecord`) instead of refusing or
  passing. The same shape is in the fork's checker, sent as F4
  (`docs/handshake/outbound/artifacts/lsl-amendments-1.md`).
- **Then stop squash-merging the branches that are cited.** Keeping the branch was
  the first answer, and it held only while nobody deleted anything. A full-tree scan
  the same day found **47** cited commits already on no branch, held only by
  GitHub's `refs/pull/N/head`, which a plain clone never fetches. One of them is
  cited in the fork's round 19 lap 1. All 47 came back through `git merge -s ours`,
  which keeps the history and leaves the tree alone. Session-branch pull requests now
  merge with a merge commit, and `tests/test_cited_commits_are_reachable.py` turns
  `main` red if a squash strands a citation again. It fails on `main`, never on the
  pull request: the asymmetry this section records, used on purpose. It also
  carries a floor of cited commits found, because the gitleaks scan of the
  recovered history first ran on a range it could not parse, read **0 commits**,
  and still printed *"no leaks found"*.

### §5.bw — Pre-ship questions whose full statement lived only in `CLAUDE.md` (moved 2026-09-26)

`CLAUDE.md`'s *How to stop shipping the next one* is a list of questions to answer in a commit message. Most of them are the one-line form of a §5 entry above, and point there. These six had no §5 entry of their own, so when `CLAUDE.md` was trimmed to its rules and pointers their full text moved here rather than being summarised away (Critical rule #7). `CLAUDE.md` keeps each question and points at this section.

#### "Fail-safe" is defined against the thing being protected, not against the user's convenience — say WHICH failure the safe direction avoids

*Verbatim from `CLAUDE.md` at `f5305a7` (section How to stop shipping the next one), moved here when that file was trimmed to its rules and pointers. Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section.*

**"Fail-safe" is defined against the thing being protected, not against the user's convenience — say WHICH failure the safe direction avoids.** A guard's docstring can argue itself into exactly the wrong default while sounding careful. `known_album_folder` predicted where a rip would land so the overwrite prompt could fire, and documented its own imprecision as *"it can only ever **miss** a collision, never invent one (fail-safe toward not blocking the user)"*. Both halves are true and the conclusion is inverted: **missing the collision destroys the user's music; inventing one costs a dialog.** "Fail-safe" had been silently redefined as "never interrupt", for a guard whose entire job is to interrupt before an archival master is overwritten. It cost a finished 14-track rip on 2026-08-23 — one character, `<` → `‹` (U+2039), absent from a two-entry substitution table whose comment said *"we reproduce the two the user will actually hit"*. Two questions to ask of any guard: *what does a false negative cost, what does a false positive cost* — and, when they are that asymmetric, *why am I predicting this at all when I could read it?* The real fix was not a better table: it was resolving the prediction against what is on disk, so completeness of the table stopped being load-bearing (same move as `uiscript/find_script.py` — legislate the name **and** stop depending on it). And the root cause was upstream of both: cyanrip takes `-T`/`--sanitize` and **we had never passed it**, so we were predicting a *default* — while their flag table had listed the flag and its four modes since **round 4**, in a file committed to this repository. A default is not a contract, and *"nobody told us"* is not available when the artifact is in `git log`.

*The 2026-11-16 wording, verbatim from `CLAUDE.md` at `3e2f194a` (How to stop shipping the next one), moved here from §5.bw's former list so the question has one home (R236, 2026-11-25):*

- **"Fail-safe" is defined against the thing being protected, not against the user's convenience — say WHICH failure the safe direction avoids.** Ask of any guard *what does a false negative cost, what does a false positive cost* — and, when they are that asymmetric, *why am I predicting this at all when I could read it?* A default is not a contract. (`docs/testing.md` §5.bw.)

#### When a change moves who plays which ROLE, every validator built around the old roles is wrong — in BOTH directions — and fixing the half you noticed leaves the other half wrong and harder to see

*Verbatim from `CLAUDE.md` at `f5305a7` (section How to stop shipping the next one), moved here when that file was trimmed to its rules and pointers. Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section.*

**When a change moves who plays which ROLE, every validator built around the old roles is wrong — in BOTH directions — and fixing the half you noticed leaves the other half wrong and harder to see.** A checker's section table encodes a *role*, not a *direction*, and a direction is what an inbox is. `handshake.py --check` swept every inbound file for the §A–§J **return-file** table; since `docs/handshake-protocol.md` §1a went normative *the provider opens*, so the fork's lap 1 is an **opener** and owes none of it — **nine of the thirteen inbound lap-1 files failed our own checker**, every opener from round 15 on except the one that happened to letter its sections `## A`…`## J` (2026-09-14). Running that fix on our own next lap found the mirror in the same file: `check_outbound` demanded a *return-file spec*, *Requirements* and a *shared rigour bar* — an opener's work, which since §1a we never do — and **9 of our 32 committed outbound laps failed**. Two of those three sections were not merely misplaced but **false** (*"they do not have this repo"* had been wrong for the protocol's whole life). Three consequences: **(1)** when a rule changes who does what, grep for every checker that encodes the old arrangement *before* the next artifact arrives; **(2)** run the fixed tool on your OWN output — the mirror is invisible from the side you fixed; and **(3)** a narrowing is written down, never quietly scoped: re-adding the §D floor by keyword was tried and refused, because round 17 lap 1 carries the log-format delta in full as a cited three-row table and the phrase *"log format"* appears nowhere in it, so the floor would have reported ABSENT on a **model** section — the expensive direction, since its output is an instruction to rewrite a file that was already right.

*The 2026-11-16 wording, verbatim from `CLAUDE.md` at `3e2f194a` (How to stop shipping the next one), moved here from §5.bw's former list so the question has one home (R236, 2026-11-25):*

- **When a change moves who plays which ROLE, every validator built around the old roles is wrong — in BOTH directions — and fixing the half you noticed leaves the other half wrong and harder to see.** Grep for every checker that encodes the old arrangement *before* the next artifact arrives, run the fixed tool on your OWN output, and write a narrowing down rather than quietly scoping it. (`docs/testing.md` §5.bw.)

#### Did I verify this where it could have failed?

*Verbatim from `CLAUDE.md` at `f5305a7` (section How to stop shipping the next one), moved here when that file was trimmed to its rules and pointers. Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section.*

**Did I verify this where it could have failed?** An invariant confirmed under conditions that guarantee it has not been tested. Round 5 of the handshake told us cyanrip's per-track paranoia counters "sum exactly to the disc totals" and we verified it — on an artifact ripped without `-Z`, where the sum is arithmetically forced. Under `-Z` the per-track figure is the *last pass* and the disc total is *every* pass, so the real ratio is the re-read count, and any consumer rendering the disc-level tally as a count of distinct events over-reports by that factor. Name the condition that would break the claim, then check *there*.

*The 2026-11-16 wording, verbatim from `CLAUDE.md` at `3e2f194a` (How to stop shipping the next one), moved here from §5.bw's former list so the question has one home (R236, 2026-11-25):*

- **Did I verify this where it could have failed?** An invariant confirmed under conditions that guarantee it has not been tested. Name the condition that would break the claim, then check *there*. (`docs/testing.md` §5.bw.)

#### If the contract has two halves, did I check both?

*Verbatim from `CLAUDE.md` at `f5305a7` (section How to stop shipping the next one), moved here when that file was trimmed to its rules and pointers. Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section.*

**If the contract has two halves, did I check both?** A dependency seam has an *input* half (the arguments we send) and an *output* half (the text we parse). Round 4 of the cyanrip handshake was verified by diffing their published log lines against our parser — and their published **flag table** against our argv was never done. That table already said `-v`/`--version` with no `-V` row, so the evidence that every version probe we shipped was about to report the ripper *missing* sat in a committed file in this repo for a full round. Checking one half of a two-half contract is not checking the contract. `tests/test_argv_surface_agreement.py` now does the input half mechanically, and it fails against round 4's own table if the old flag set is restored.

*The 2026-11-16 wording, verbatim from `CLAUDE.md` at `3e2f194a` (How to stop shipping the next one), moved here from §5.bw's former list so the question has one home (R236, 2026-11-25):*

- **If the contract has two halves, did I check both?** A dependency seam has an *input* half (the arguments we send) and an *output* half (the text we parse); checking one half of a two-half contract is not checking the contract. `tests/test_argv_surface_agreement.py` does the input half mechanically. (`docs/testing.md` §5.bw.)

#### A NUMBER THAT DOES NOT REPRODUCE IS A STATEMENT ABOUT MY METHOD BEFORE IT IS A STATEMENT ABOUT THEIR FILE

*Verbatim from `CLAUDE.md` at `f5305a7` (section How to stop shipping the next one), moved here when that file was trimmed to its rules and pointers. Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section.*

**A NUMBER THAT DOES NOT REPRODUCE IS A STATEMENT ABOUT MY METHOD BEFORE IT IS A STATEMENT ABOUT THEIR FILE.** Verifying the cyanrip fork's round-19 provider contract, its declared source anchor `2a3d4f2934b39d6a` failed to reproduce **twice**: concatenating `src/*.c` + `src/*.h` bytes gave `8ce6741473a79714`, and prefixing each file with its full path gave `30e9d859310e1e79`. Both constructions are reasonable; **either one reported as a mismatch is a confident false finding sent to a peer**, and it would have arrived wearing the authority of an independent check. Reading their generator settled it in one minute — `tools/gen-provider-contract.py:1432-1445` hashes **basename** + content over `sorted(os.listdir(SRC))`, so the name bytes are `cache_probe.c` and not `src/cache_probe.c`; replicating that reproduces their figure exactly. So the order is: **reproduce by THEIR published method, and only report a mismatch once the method is the one they used.** This is *derive from their source where it is reachable* applied to the verification step rather than to the claim — and the failure it prevents is the expensive direction, since a peer asked to re-examine a correct artifact spends a lap on it. The general form: *when a derived value disagrees, the two candidate causes are their artifact and my derivation, and mine is the one I can check first.*

*The 2026-11-16 wording, verbatim from `CLAUDE.md` at `3e2f194a` (How to stop shipping the next one), moved here from §5.bw's former list so the question has one home (R236, 2026-11-25):*

- **A NUMBER THAT DOES NOT REPRODUCE IS A STATEMENT ABOUT MY METHOD BEFORE IT IS A STATEMENT ABOUT THEIR FILE.** **Reproduce by THEIR published method, and only report a mismatch once the method is the one they used** — when a derived value disagrees, the two candidate causes are their artifact and my derivation, and mine is the one I can check first. (`docs/testing.md` §5.bw.)

#### A DEAD FIELD IS WORTH CHECKING FOR WHAT IT GATES BEFORE PROPOSING TO STRIKE IT

*Verbatim from `CLAUDE.md` at `f5305a7` (section How to stop shipping the next one), moved here when that file was trimmed to its rules and pointers. Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section.*

**A DEAD FIELD IS WORTH CHECKING FOR WHAT IT GATES BEFORE PROPOSING TO STRIKE IT.** We found `HANDSHAKE-CLOSE-BY` emitted by neither side for five rounds and referenced by neither gate, reported it, and offered *enforce it or strike it in a v5 bump* as equally acceptable. The fork confirmed the measurement in their own tree and then found what we had not looked for: it is the **sole trigger** for `EXPIRED`, a terminal verdict state, and `OPEN → EXPIRED` is a legal transition (`docs/handshake-protocol.md` lines 281 and 292 — verified against our own copy, which is byte-identical by construction). **The field was not unused, it was load-bearing for a state that had silently become unreachable** — and that state exists because of round 7's 37 laps, i.e. it is the spec's own answer to the failure mode this seam has actually suffered. Striking the field would have removed the mechanism along with the plumbing, and nothing in our finding would have said so. Two things to carry: **(1)** *unused* and *unreachable* are different findings and only the second is urgent; **(2)** offering two options as equally acceptable is a judgement, not neutrality — it asserts that nothing downstream distinguishes them, which is a claim that needs the same check as any other. Ask of any dead thing: *what reads this, and what stops working if it is gone?*

*The 2026-11-16 wording, verbatim from `CLAUDE.md` at `3e2f194a` (How to stop shipping the next one), moved here from §5.bw's former list so the question has one home (R236, 2026-11-25):*

- **A DEAD FIELD IS WORTH CHECKING FOR WHAT IT GATES BEFORE PROPOSING TO STRIKE IT.** *Unused* and *unreachable* are different findings and only the second is urgent; offering two options as equally acceptable is a judgement, not neutrality. Ask of any dead thing: *what reads this, and what stops working if it is gone?* (`docs/testing.md` §5.bw.)

#### The questions whose long form is only this list (the 2026-11-16 list, after R236)

**One home (R236, 2026-11-25, on the owner's word).** This list used to hold all 34 questions as `CLAUDE.md` stated them on 2026-11-16. The 23 that have a full statement elsewhere now close that statement, verbatim and labelled, so each question is read in one place; the 11 below have no other long form, so they stay here. The whole list is in git at `3e2f194a:CLAUDE.md`.

`CLAUDE.md` now keeps each question and the section it points at; the longer form of each, as that file stated it, is here.

*Verbatim from `CLAUDE.md` at `3e2f194a` (How to stop shipping the next one), moved here on 2026-11-16 when that file was trimmed to what a session needs on every task (`TASKS.md` R32). Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section; relative link targets are rebased to this file's folder.*

Three consecutive releases each fixed a real bug and introduced the next. These questions are cheap and would have caught all three; answer them **in the commit message**, not in your head. Full reasoning in `docs/testing.md` §5.t and §5.s. Each question is kept here in its one-line form; its full statement and the incident behind it are in the section it names.

- **Did I reproduce the symptom, or only explain it?** A mechanism that plausibly accounts for a report is not the mechanism. v0.5.14 shipped a confident diagnosis of the wrong axis and cost a release. Ten minutes with a probe beats an hour of reasoning.
- **What new state does this fix create, and what tests *that*?** A scroll area creates nesting, a guard a precondition, an `os._exit` a skipped-teardown path — the fix's own failure modes need their own tests. **And ask it about state the fix *unblocks*, not only state it adds:** of any fix that makes a function answer where it used to decline, *what does the code downstream do with answers it never used to receive?* (`docs/testing.md` §5.s, §5.ak.)
- **Am I asserting that a thing HAPPENED, or that it was REQUESTED?** Across a thread hop those are different claims, and the second is the one a step can outrun. Ask of any step that drives an async subsystem: *what would still be false one millisecond after I return True?* When a method takes a principled stance in one branch, read the other; and a fixture that starts in the end state cannot see the transition. (`docs/testing.md` §5.ap.)
- **What else WRITES to the field I'm reading — and does it write for a reason I would not want to override?** The tell is a **lifetime mismatch stated in the field's own docstring**; two facts sharing one slot need two slots. And check the fixture: a test that sets the field directly bypasses whatever is meant to populate it. (`docs/testing.md` §5.aq.)
- **A SECTION'S DISTINGUISHING PROPERTY IS ASSERTED AT THE SECTION, NEVER INHERITED.** A run cannot tell you two tests differ if nothing asserted the difference, and the sweep that fixes it needs its own non-triviality clause. (`docs/testing.md` §5.bj.)
- **Do two surfaces answer this question, and do they use the same key?** One predicate, N callers — the caller *delegates* rather than restating — then **test the relation**, a property no test of either side alone can express. Ask *if they relabelled this without changing the artifact, would my answer change?* (`docs/testing.md` §5.al.)
- **What does my stand-in do that the real thing does not?** For every fixture, fake, stub and helper. Either delete the difference or pin it — a harness that is safer than the product makes the product's gap invisible.
- **Is the user's symptom gone, or just the mechanism I named?** Those are different claims. Where only hardware can settle it, say so plainly instead of implying the suite proved it.
- **Am I answering from the artifact, or from my memory of the artifact?** If a committed file can settle the question, *open it* — and name **which** file in the claim. A remembered measurement has no provenance you can re-check and it silently drops its qualifier. **When a committed artifact can settle a question, the test should read the artifact** — anything else pins your belief about it (`docs/testing.md` §5.u).
- **Did a *correction* get less scrutiny than a claim?** A finding that arrives as "you got this wrong" is not pre-verified. §H2 of a cross-project handshake was well-argued, wrong, and applied faster than any finding made in-house, precisely because it was a correction.
- **And an APOLOGY can get less scrutiny than a claim, for the same reason nobody argues with it.** The mirror of the rule above: a misattributed cause produces the wrong fix. Ask of any concession: *if this were a claim instead of an apology, would I have verified it?* (`docs/testing.md` §5.ax.)

### §5.bx — A bundle says what it was meant to carry, names what it lacks, and records what went wrong that no step graded

**2026-12-16, the owner:** *"it seems like some effort goes into finding logs or
files you expect but cannot find, and errors that may be there but you dont expext
to see, lets make sure these are recorded and fixed on both ends."* Reading the
bundle of the Full acceptance run of 2026-12-14 (0.7.137; evidence `f83d4637`)
took searching by hand for four things the bundle should have said itself:

* **A record it did not carry.** `WINDOWS-TO-FRONT.txt` (R346) was packed by the
  script console's own bundle and not by the acceptance session's, the path the
  owner runs (R361). Each path kept its own hand-written list of the records it
  embeds, and the lists drifted. The test that guarded the record read the
  runner's *source text*, which sees one path and is blind to the other (§5.ap:
  asking for a thing is not having it, and a source check is not even asking).
* **A shortfall it counted and did not name.** `RIPLOGS.txt` said *"SHORT BY 2"*.
  Finding which two rips took the report and the folder list: L1020 and L1024,
  the overwrite prompt's Cancel and Replace, sharing L1015's folder. A count
  nobody can act on is a finding withheld.
* **Errors no step graded.** Two SATA link resets (`ata2: hard resetting link`,
  08:07:36Z and 08:26:03Z) were only in the session's `kernel*.txt` captures:
  they fell during `cyanrip` script steps (Y1's `-D dsnospeed2`, Y3's
  `-D dsspeedtwentyfour2`), and `kernel_link` reads only an APP rip's window. The
  notice window taking the keyboard twelve times was only INFO lines in the app
  log (R346, R353). And the app log's warnings and errors are graded by nothing.

**The rule.** A bundle is a deliverable, and its reader should never have to
search it for what it lacks:

1. **It lists every record it was meant to carry and what became of each**:
   present (with its size), present but empty, refused by the bundle (with the
   bundle's reason), or absent (with why). `SOURCES.txt` ends with that
   accounting (`run_bundle_records.records_section`). An absence somebody can
   read is a finding; an absence nobody can see reads as a complete bundle (§5.az).
2. **A shortfall names its members.** Every count of what is missing is followed
   by the list of what is missing, each with what is known about it
   (`rip_log_tally.rips_without_log`). **And a count says what it counts**
   (R375, the fork's round 46 lap 1 S16): `RIPLOGS.txt` was titled *every rip's
   log, counted* and counted the 84 rips the script's steps name, of 227; the
   105 chase re-reads, each in a temporary folder of its own, were invisible to
   it, and their logs, which the bundle carried inside the albums'
   `.platterpus-verified-read.txt` files, were found by nobody. A count titled
   as a whole is a claim of completeness: name each population it covers, count
   the others apart, and say which it leaves out and why. **And a count owes
   only what the run's steps meant to make, read from the run's own record**
   (R401, the fork's reading of the Full acceptance run of 2026-12-19): section
   H2 rips one title three times on purpose (a rip, the overwrite prompt's
   Cancel, its Replace into the first rip's folder), and `RIPLOGS.txt` said
   *"SHORT BY 2"* over a bundle that held every log there was, so a careful
   reader asked which two and why. A designed outcome counted as a shortfall
   costs the reader the same hour as a real one. The answer comes from the
   recorded `answer-dialog` step and the button it says it pressed, never from
   the title; an answer the record does not name still owes its folder, so the
   error left is a SHORT line a reader can clear, never a missing log nobody
   counts.
3. **It records what went wrong that no step graded** (`UNGRADED.txt`,
   `ungraded_record.py`): the app log's warnings and errors grouped, the
   kernel's link errors placed against the step running then, the windows that
   came forward, the rips without a log, and how the run ended, each part saying
   *not determined* when its source could not be read, never *none*. The
   script's own step lines are left out: they ARE the grades.
   **Every finding is placed against the step running then, and names only what
   it is** (R365, the first record's two findings): an ERROR the record grouped
   without a step, *cyanrip timed out after 30s and was killed*, was the test's
   own kill (L2783 had said so), found only by reading the app log by hand; and
   a *shown QLabel ''* was Qt's tooltip, which reached the record under its
   Python wrapper's name and sent the reader looking for a window of ours that
   does not exist. Each group now names its first line's step, and a tooltip is
   not counted as a window coming forward. **And its section, by the one rule
   both parts use** (R363, read on the Full acceptance run of 2026-12-18): that
   run's same kill was placed at L2595, `cyanrip … -D dckilled`, and the step
   did not say the kill was meant; its section's title did (*X4. Read-speed cap
   F: a rip of track 5 killed 30 s in*), and only the kernel's part named
   sections. A placement rule given to one part of a record is owed to the
   others.
4. **Two paths that build one kind of artifact build from one list.** Both bundle
   paths call `run_bundle_records.gather` (one required keyword per in-memory
   record, so a record added for one path fails the other at the call) and
   `run_bundle_records.late_records`. The test asserts on what reaches
   `build_bundle` from each path, with a window recorded during the run, so an
   empty record cannot satisfy it
   (`tests/test_ui_acceptance_session.py::test_both_bundle_paths_carry_the_same_records`).

Ask of any bundle, report or record you add: *if a reader could not find a thing
in it, would the artifact itself say so, and say why?* And of any second route
that produces the same artifact: *what list do both read from?* (§5.al: do two
surfaces answer this question, and do they use the same key?)

### §5.by — A fix is tested against its family, not only against itself

**2026-12-28, the owner:** *"i feel that you fix and then test for, and revert test
for, things you already done specifically. do you include these tests to look for
similar errors, or errors in the same family?"* The honest answer was: sometimes, and
not for that day's two fixes. A regression test and a revert show that the ONE fault
found cannot come back. They say nothing about its neighbors.

So the three families were swept the same day (TASKS R473), and every one held more:

| The fault found | Its family | What the sweep found | What now covers the family |
|---|---|---|---|
| The press-the-button request did not say to keep the disc in (R470) | Every request to a person that leaves out what must stay as it is | Four more: the drive that stopped answering, the disc asked for, closing the console, the hour of disc changes | `tests/test_run_notices.py::test_every_request_to_a_person_says_what_to_leave_as_it_is` |
| A look at a disc was charged as an instant step (R471) | Every step whose time is a guess | Nine more, `rescan` at 28 s the worst; the offset search at 34 s for 60; and the ordinary step at 25 times what it takes | `tests/test_uiscript_step_costs.py::test_every_kind_of_step_is_charged_what_it_takes`, over the 11,700 filed steps |
| The transcript cut out the line the test was made for (R471) | Every text cut short that loses the part that matters | Eleven more that kept only the start, three filed reports among their victims | `tests/test_dependency_output_is_never_cut_at_the_head.py::test_every_sizeable_cut_keeps_the_end_too_or_has_been_judged` |

The third is the one to remember. A sweep for that very family had been there since
2026-10-06 and was green throughout: it looked inside the log call, and the cut stood
on the line above it. **A sweep covers the shape it was written for**, so a new
instance of its family is a fault of the sweep too, and the sweep is widened with it.

**For every fix, before it is called done:**

1. **Name the family by the mistake, not by the place.** Not *"the eject prompt"* but
   *"a request that does not say what to leave alone"*.
2. **Look for the rest of it where it can be seen**: in the syntax tree when the
   mistake is a shape of code, in the filed runs when it is a number, by reading all of
   them when it is words. The number found goes in the commit message, zero included.
3. **Write one test over the whole family**, beside the test of the one fault. It has a
   floor (§5.t: a check satisfied by finding nothing), and its exceptions are a list
   that works both ways: a new member fails until somebody has judged it, and an
   exception whose member has gone fails too.
4. **Keep it fed.** A test that reads measured data goes stale without failing. The step
   table's test fails when a filed run is not in it.
5. **Where no test can hold the family, say so**, and say what was read by hand.

### §5.bz — Work skipped on a promise needs every way the promise can fail

**2026-12-28, TASKS R476 and R477.** A new rule left a damaged track unread, because a
repair after the rip would put it right. Its tests held the promise to what the repair
then did, over five kinds of damage, and all of them were green. Two reviewers who had
not written it asked the other question: *what if the repair is never started?*
`cyanrip` ends the rip of a damaged disc with exit 1, and nothing runs after such a rip.
So on just the discs the rule was for, the track was not read again and not repaired,
and nothing said so. The next disc going in did the same.

**When code leaves something out because a later step will do it:**

1. **Check, where it is left out, that the later step can still start.** Not that it
   would succeed: that it is reached at all, from this exit code and in this state.
2. **List every way the chance can go** between the promise and the step: the step is
   not started, crashes, is overtaken, is cut off by closing, finds no network. One
   test, one case for each (`tests/test_promised_repair.py`, seven of them; the seventh was found by a revert
   that no test caught).
3. **Each way out says it once, and names what was left undone.** A record that says
   *waiting for a repair* is a false statement from the moment nothing is waiting.

**And have a change read by somebody who did not write it before asking for a release.**
Ten faults were found that way in one evening, behind green checks (R476 to R485).
**Then have the fixes read too.** Three more readers, each given only the fixes for what
the last one found, came back with seven faults each (R487 to R504). About half were made
by a fix and half were older and beside one. Four of the tests written with those fixes
could not see the next fault, always for the same reason: the test met one state of
several (one answer of two, one setting, two questions of three, the newest rip only).

### §5.ca — Work added behind an answer has its own ways to end, and each needs its test

**2026-12-29, TASKS R532.** To spare a slow drive, a disc scan was made to read less, and a
second look was added for the case that needs the rest: MusicBrainz does not know the disc,
and the disc has titles of its own. The commit said *"when it fails the offer is made with
what the header gave"*, and one test showed that, for one failure. An independent reader
tried the others, and in four of them the person ended worse off than before the change:
the look stopped with Force stop, the look out of time, MusicBrainz not answering when it
was asked again, and somebody typing while it ran. Each lost the offer, the disc ID or the
typing, all of which were already in hand.

The cause was one line: the second look was started as a new scan, because a scan was at
hand, and a new scan begins by forgetting the last. **Extra work belongs to the job it
helps.** Before it is called done:

1. **List what is already in hand when the extra work starts.** None of it may depend on
   how the extra work ends.
2. **List its endings**: it succeeds, fails, runs out of time, is stopped by the person,
   is overtaken by something newer, is refused at the start, is asked for twice. One test
   each, and every one asserts what is on the screen afterwards, not what was called.
3. **Ask what the person can do meanwhile.** What takes a second on the desk can take ten
   minutes on their drive, and they will not sit still for it.
4. **A sentence in a commit message about what happens on failure is a claim**, and each
   word that covers more than one case (*"when it fails"*) needs a test for each case.

**2026-12-30: point 3 was the one that was not done.** The endings had their tests, and a
second independent reader found ten faults in the same change, nearly all of them in what
goes on beside the look. The way it was read is worth keeping:

5. **Ask of every neighbour what it does with "the drive is busy".** Somebody was told
   *"it starts by itself as soon as the drive has finished reading"*, and only the scan
   told them; the new read did not. `git grep` for who is told when the old work ends, and
   tell them when the new work ends too.
6. **Every way in, not only the one that was changed.** The offer that opens by itself
   waited for the look; the same offer from the menu did not know there was one.
7. **What the app wrote and what the person typed look the same in a cell.** Say for each
   writer which of the two it is: the album artist copied into every row, an emptied
   cell and a year put back unchanged were each taken for the other.
8. **A guard that asks "is anyone reading the drive" must also ask "is anyone still
   stopping a reader".** A stop takes seconds, and some of its steps find their target by
   name.

`tests/test_second_look_neighbours.py` holds them, on the real window with the look held
open. The reviewer's random-order script (rescan, drive change, Force stop, a swapped
disc, late answers, typing, 160 orders) found nothing that these had not.

## 5B. What a version number is allowed to claim (the road to 0.9.0; to 1.0 until 2026-12-09)

**Maintainer ruling, 2026-08-19.** *"I think your current gate to v1.0.0 is
passing the tests. The actual goal should be passing EVERY test all at once,
probably at least twice… we have only tested on my rig, my hardware. We need more
people, more hardware, more Linux distros, to get up to v1.0.0 proper. This should
not be only test or gate, though it should be that too, it should be encoded in
the documentation and testing."*

That correction is worth stating plainly because the implicit gate really was
wrong. "The suite is green" is a statement about **this repository on a CI
runner**. A version number is a statement about **the software in somebody's
hands**, and the two are not the same claim — every defect that mattered this
month was found on hardware by a person, with a green suite the whole time.

#### Moved from `CLAUDE.md` (2026-09-26): A version number is a claim about the field, not about CI

*Verbatim from `CLAUDE.md` at `f5305a7` (Working with the maintainer, the version-number bullet), moved here when that file was trimmed to its rules and pointers. Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section.*

**A version number is a claim about the field, not about CI** (maintainer ruling, 2026-08-19; KDD-35, full statement + evidence ledger in `docs/testing.md` §5B). "The suite is green" describes this repository on a CI runner; a version describes software in somebody's hands, and this project has the measurement that they differ — every defect that mattered in August was found on hardware by a person with the suite green throughout. *[The ladder this copy stated, 0.8.1's bar with its 2026-09-13 diversity clause, 0.9.0's field-evidence bar and 1.0.0 without one, was replaced by a pointer on 2026-12-09 (the owner's Q9): the bar each version needs is the table under *The thresholds* below, the ladder's one home; each amendment's record is beside that table. The text it replaced is in this file's git history before 2026-12-09.]* `tests/test_no_stale_version_claims.py` §3 refuses a bump the ledger does not support. **Amended 2026-08-21 (maintainer): the next minor is `0.7.100`, and it is gated on a FULL hardware pass — *"fresh start, rip, every test there is, all of them"* — so the project stays on `0.6.x` until that run exists.** The gate moved earlier than KDD-35 put it (0.9.1) and the bar is the same in kind: a complete pass in ONE run, not a set of individually-explained failures. The jump to `.100` is the maintainer's numbering, not a typo — do not "correct" it to 0.7.0. **Sharpened 2026-08-26 (maintainer): "error free" is about what a failure MEANS, not how many there are.** *"If there is something minor like a window size was wrong, then ignore. But critical passing tests for cd accuracy and provenance, etc, for archive level records, if all those pass fine. Difference between not working as intended and not actually doing the job you were built for."* So the bar is **zero failures in the ARCHIVAL sections** — accuracy, provenance, and the records that make a rip trustworthy — with UX failures recorded, triaged, and non-blocking. Same ruling: *"it might take 1 more test, it might take 10, i dont care."* **The classification is a property of the TEST, declared in advance, never a judgement made about a FAILURE after seeing it** — that distinction is the whole safety of this amendment, because "the five failures were each understood" is the exact sentence 2026-08-19 disproved, and a severity decided at results time is that sentence with a nicer name. The per-section table is `docs/testing.md` → *Acceptance severity*, swept by `tests/test_rig_scripts.py` so a NEW section must be classified rather than defaulting to ignorable. And a UX failure is only non-blocking while it is **its own** defect: if it shares a root cause with an archival one it is archival, which is the 2026-08-19 lesson kept rather than traded away. **That prohibition is DIRECTIONAL, and reading it as symmetric once cost a correct decision** (2026-09-15): it exists to stop evidence being **inflated** after the fact — a failure appears and is reclassified as ignorable so the run counts. Withdrawing credit from a pass that turns out to rest on a check which *could not have failed* is the opposite move, and it is the rule working rather than breaking. The 2026-09-12 run's `full-green` ledger row was kept-and-annotated on exactly this misreading; the maintainer's ruling was *"it does not count now"*, and re-grading it to `partial` was right. **The test is the direction: if a re-grade makes a version EASIER to reach, be suspicious of it; if harder, this rule is not the objection.** And re-grade the **field the gate reads**, not only the prose beside it — `test_no_stale_version_claims.py` counts the `result` column, so a cell saying `full-green` next to a paragraph explaining that it does not count is the §5.bi defect reproduced inside the file that records §5.bi.

### The thresholds

**This table is the version ladder's one home** (the owner, 2026-12-09, Q9: *"Do recommended"*). `PLANNING.md` KDD-35 and §9.2, and the copy moved from `CLAUDE.md` above, point here and keep only their dated history; a bar is changed here, in the same commit as `tests/test_no_stale_version_claims.py`.

| Version | What it claims | What that requires |
|---|---|---|
| **0.x** | *"Under development; expect defects."* | The suite is green. Nothing else is asserted, so nothing else is owed. |
| **0.8.1** | *"Feature-complete and internally proven."* | **A complete hardware pass — EVERY test green in ONE run — achieved at least TWICE, on at least TWO machines and TWO distros.** Not "the failures were understood"; not "green except the known ones". One run with a full green sheet is a data point; two is the first evidence it was not luck — **but two on the same rig are the same configuration measured twice** (maintainer ruling, 2026-09-13), so they answer *was it luck?* and say nothing at all about *is it green only because of something true of this machine?* The diversity floors here are deliberately **lower** than 0.9.0's, so the two bars stay distinct. |
| **0.9.0** | *"Ready for people who are not us."* (1.0.0's bar until 2026-12-09) | Everything above, **plus independent field evidence: more than one person, more than one machine, more than one Linux distribution.** The maintainer's rig is one configuration out of every configuration a user might have, and a single-rig claim of readiness is one the evidence cannot carry. |
| **1.0.0** | Not yet defined. | **Nothing can earn it yet.** The owner names its bar; until then `tests/test_no_stale_version_claims.py` refuses any version from 1.0.0 up. |

**The field-evidence bar moved from 1.0.0 to 0.9.0 on 2026-12-09, and 1.0.0 was
left without one.** The owner: *"we sould probably move the 1.0.0 goal to make it
0.9.0 since its still pretty unfinished"*; chosen: *"0.9.0 takes 1.0's bar
(Recommended)"*. The people, machines and distros it counts are unchanged. 1.0.0
now claims something not yet written down, so no version can claim it: the gate
refuses every version from 1.0.0 up until the owner names its bar and this table
says it. No version became easier to reach: 0.9.0 used to need 0.8.1's bar and
now needs more, and 1.0.0 cannot be reached at all.

**The 0.8.1 bar moved down from 0.9.1 on 2026-10-12, and only the number moved.**
The maintainer: *"if we get a second green run on a different drive/rig, it should
bump to 0.8.1, not 0.9.1"*. The passes, machines and distros it counts are unchanged,
and so is everything below. Every version from 0.8.1 up now needs this bar, so no
version became easier to reach: 0.8.1 to 0.9.0 used to need only `0.7.100`'s single
pass. `tests/test_no_stale_version_claims.py` gates at 0.8.1.

**The 0.8.1 bar is "all at once", and that word is the whole rule.** A run of
`pass=55 fail=5` where each of the five is separately explained is *not* a pass.
Explaining a failure is how you fix it; it is not how you count it. The reason to
insist is measured in this project's own history: the 2026-08-19 run's five
failures all descended from one defect nobody knew existed, and every one of them
would have been waved through as "understood" by a looser rule.

**The bar (then at 0.9.1) gained a diversity clause on 2026-09-13, and the change was
real rather than a clarification.** Until that day every diversity requirement
sat on 1.0.0 and 0.9.1 was a pure count, so two green sheets from the
maintainer's one rig satisfied *"feature-complete and internally proven"*. The
maintainer's words: *"me passing full tests, even if different, on the same
version of linux and hardware should not allow a 0.9.1"*. Recorded as an
amendment and not as a restatement, because the file said otherwise and a rule
that quietly acquires a clause is one nobody can cite.

**The floors are counted over the FULL-GREEN rows, not over the whole ledger** —
which is where this gate deliberately differs from 0.9.0's. For 0.9.0, a
`partial` run on somebody else's machine is still evidence that another machine
was tried, and it counts. Here it must not: this bar is about the *passes*, so a
second machine that only ever produced a partial would let a green sheet from one
rig borrow coverage from a failure on another.

**The 0.9.0 bar (1.0.0's until 2026-12-09) cannot be met by working harder here.** It is not a quality bar
that more diligence clears — it is a *coverage* bar, and the only way to move it
is other people's hardware. That is why it is written down rather than left to
judgement at release time: the temptation at 0.8.9 will be to reason that things
seem fine.

### The evidence ledger

Rows are added when a run happens, by whoever ran it. `test_no_stale_version_claims.py`
parses this table and refuses a version bump that the rows do not support — an
empty ledger fails the 0.8.1 and 0.9.0 gates rather than passing them by finding
nothing.

`result` must be exactly `full-green` or `partial`; anything else is read as
`partial`, because an unrecognised verdict is not a pass. `person` and `machine`
are free text, and only their *distinctness* is counted.

### Acceptance severity — which failures block a version, and which do not

**Maintainer ruling, 2026-08-26.** The `0.7.100` gate is *"error free"*, and that
was sharpened to mean something precise:

> *"If there is something minor like a window size was wrong, then ignore. But
> critical passing tests for cd accuracy and provenance, etc, for archive level
> records, if all those pass fine. Difference between not working as intended and
> not actually doing the job you were built for."*

So the bar is **zero failures in `ARCHIVAL` sections.** `UX` failures are
recorded, triaged and non-blocking.

**And only a FULL acceptance run is evidence** (2026-09-24). The acceptance run comes in three
sizes cut from the one script (`uiscript/run_sizes.py`): **Quick** (under 10
minutes), **Standard** (half an hour to two hours) and **Full** (about 5 to 17 hours at the
test rig's recorded speed, 5 to 18 while a round tests a build other than the approved build,
with every kind of disc it asks for, less with fewer, and 11½ to 12½ measured for one disc alone, 18 h 40 min with every kind, the damaged disc's reads included, on 2026-12-25 to 26, as Run
tests works it out (TASKS R263); plus disc
swaps and the damaged disc's re-read and hard tracks: since 2026-12-04, TASKS
R260, it also runs every other pre-built test that uses the disc it starts
with, W1 to X6, and asks in its console for other discs (TASKS R277, 2026-12-05;
R360, 2026-12-16). **Since TASKS R362 (2026-12-16) those come first**, straight
after U3, with the disc it started with asked for back (Z17) and the two
eject-button presses (X8, X7) after them, in the run's first one to two hours; that disc
then runs F to Q alone and the run ends by itself. **Since TASKS R388
(2026-12-19)** the other discs come through one disc loop (Z7, Z8 and each
disc's parts, Z21), asked for by what the run needs and in any order, and the
sections written for the test rig's own discs run only on them.
Read-speed cap's console-close step, Z9, left it for a test of its own. Each of
those sections is Full-size, so Standard and Quick decline them and never ask
for a disc). A smaller run
declines whole sections on purpose, so its green result cannot stand in for a Full
one in the evidence ledger, whatever its sections scored. It says so in its own
record: the transcript opens with *"A QUICK RUN … NOT evidence"*, and its report
carries `run_size` and `counts_as_evidence: false`. Each section declares the
smallest size that runs it, as its first line, so the sizes nest by construction
and no section inherits its size (§5.bj); `tests/test_uiscript_run_sizes.py` holds
the script to that.

**The one property that makes this safe: severity is a property of the SECTION,
fixed here in advance — never a judgement made about a failure after seeing it.**
*"The five failures were each understood"* is the exact sentence 2026-08-19
disproved, when all five descended from one unknown defect; a severity assigned at
results time is that sentence wearing a better hat. Classify before the disc goes
in, or the classification is worthless.

**And a `UX` failure is non-blocking only while it is its own defect.** If it
shares a root cause with an `ARCHIVAL` one, it is archival. That keeps the
2026-08-19 lesson instead of trading it away — the 2026-08-26 run is the worked
example, where seven failures across four sections were **one** duplicate-picker
defect, and two of those sections are archival.

**A run says it of itself** (2026-12-28, TASKS R165): the end of its transcript, its
report (`section_results`), the bundle's manifest and the closing box give the failed
sections in the two groups, by this table. The program's copy of it is
`uiscript/section_results.py`, held to the rows below in both directions by
`tests/test_section_results.py`, so a new section is graded in both or the test fails.

<!-- ACCEPTANCE-SEVERITY-TABLE: swept by tests/test_rig_scripts.py -->

| section | severity | why |
|---|---|---|
| A | ARCHIVAL | which binary produced the artifact — provenance, by definition |
| B | ARCHIVAL | settings reach cyanrip's argv; a nudged read offset rips the next disc wrong with a clean-looking log |
| C | ARCHIVAL | a guard that fails to refuse writes bad data |
| D | UX | dialogs open and close; annoying when wrong, not a claim about a disc. **Since 2026-12-14 the dependency check its dialog shows is asserted too** (`expect-installed dependencies`, TASKS R337): a missing tool fails D as UX on its own, and as ARCHIVAL when a later archival section fails for the same missing tool (the shared-root-cause rule above); declared before it first runs |
| D2 | UX | Settings OK saves the running settings and changes none; a setting OK lost is wrong on the next launch, not in a rip already made |
| E | ARCHIVAL | wrong release → wrong tags → a wrong archival record |
| E2 | ARCHIVAL | the offset override off (C4, added 2026-10-06): a drive the AccurateRip list does not carry must be refused at Start, not ripped at an offset nobody chose. Archival on B's reasoning: the read offset is the calibration every rip's accuracy rests on, and a rip at no offset has a clean-looking log. On a listed drive the step is `unreachable` (N/A): not a pass and not a failure, counted as such in the RESULT line and the closing dialog |
| F | ARCHIVAL | the rip itself |
| G | ARCHIVAL | the seam check and the rip's own log — the log *is* the provenance record |
| H | ARCHIVAL | the overwrite prompt; missing the collision destroys a finished master |
| H2 | ARCHIVAL | the overwrite prompt's Cancel and Replace: a Cancel that ripped anyway overwrites a finished master, and a Replace that left a mixed folder is a corrupt album. **Since 2026-12-29 its rips use a naming pattern with every code there is, and `expect-file-names` compares each file with the preview in Settings** (TASKS R524): the only rips of a run not named by the shipped pattern, so the prompt is shown to find such an album too |
| H3 | ARCHIVAL | The fork's O (round 45 lap 1 S28, our lap 2 S24), declared 2026-12-14 before any run carried it: cyanrip's own refusal under our prompt, one track ripped three times into one folder by `cyanrip` steps, judged by the files' own SHA-256 and modification time (`compare-folder-files`), not by the log. ARCHIVAL on H's reasoning: the refusal is the backstop under the prompt, a refused rip that wrote anyway overwrites a finished master, and an `--overwrite-existing` that left a file of the old rip beside the new is a mixed folder |
| I | ARCHIVAL | cancel; the defect this exists for destroyed the log's completion footer |
| J | ARCHIVAL | identify and rip again after a cancel — a rip, and a drive-state proof |
| J2 | ARCHIVAL | the permutations no other rip uses (2026-10-05): no `-r`, no `-Z` in uniform mode, a fixed read speed, and a finished rip filed into a library folder. Archival on B's reasoning: each setting reaches cyanrip's argv, and the argv is read as sent and as received. And a library move that leaves a copy, or files a folder without its log and report, damages a finished master's record |
| I1 | UX | The fork's I1 (round 45 lap 1 S28, our lap 2 S22), declared 2026-12-14 before any run carried it: the app's Cancel two seconds into a one-track rip, while cyanrip opens the drive, then `expect-drive-free 600` and `sigterm-world` (whether the log it left is signed, and the rescue). A measurement: info, except a drive the cancel did not free in ten minutes |
| I2 | UX | The fork's I2, declared 2026-12-14 before any run carried it: the app's Cancel the moment the status line says track 1 is done in a two-track rip, so cyanrip is past the read and finishing that track; then as I1. A measurement |
| I3 | UX | The fork's I3, declared 2026-12-14 before any run carried it: the app's Cancel sixty seconds into track 3 read with `-Z 2` (`secure_rerip_dynamic off`, set back after), most likely during its second read, the log's `Interrupted at:` saying where; then as I1. A measurement |
| J3 | UX | The fork's Q (round 45 lap 1 S28, our lap 2 S23), declared 2026-12-14 before any run carried it: ten seconds into a one-track app rip of track 3, one probe-only `cyanrip -I` on the same drive (`cyanrip-alongside`), its exit and output recorded, then the rip's AccurateRip result (`record-accuracy`). Graded as information, never as a failure of either build: two readers of one drive is the case being measured |
| K1 | ARCHIVAL | when a user selects MP3 the MP3 *is* their library entry — the thing they play, with its tags and art. "Lossy by design" describes the codec, not the importance of deriving it correctly. **Asserts `expect-derived-output mp3` since 2026-09-15**: until then this section asserted only that the setting round-tripped and that *cyanrip's* log showed a completed rip, and cyanrip is always invoked `-o flac` — so it passed on 2026-09-15 with no `.mp3` file written at all (§5.bi) |
| K2 | ARCHIVAL | WavPack is lossless — a second archival-grade output. **Asserts `expect-derived-output wavpack` since 2026-09-15**, for the reason in K1's row — it too passed over a folder holding no `.wv` |
| K3 | ARCHIVAL | **WAV is raw PCM, i.e. lossless** — those bytes *are* the audio. Classified UX in the first draft, which contradicted K2: "lossless → archival" was applied to WavPack and not to WAV. The maintainer caught it. **Asserts `expect-derived-output wav` since 2026-09-15**; this is the one derived section whose files the 2026-09-15 run did produce, and only because nothing started after it for six minutes |
| K5 | ARCHIVAL | ALAC is lossless: K2's reasoning, a second archival-grade output, proved sample for sample against its FLAC (added 2026-12-05 with the format, TASKS R217; classified before it first runs) |
| K6 | ARCHIVAL | AIFF is lossless PCM: K3's reasoning, those bytes are the audio (added 2026-12-05, TASKS R217; classified before it first runs) |
| K7 | ARCHIVAL | when a user selects Opus the Opus is their library entry: K1's reasoning for MP3 (added 2026-12-05, TASKS R217; classified before it first runs) |
| K8 | ARCHIVAL | Vorbis likewise: K1's reasoning (added 2026-12-05, TASKS R217; classified before it first runs) |
| K9 | ARCHIVAL | AAC likewise: K1's reasoning (added 2026-12-16, TASKS R318; classified before it first runs) |
| K4 | UX | **regraded 2026-09-14.** A restore step: it sets `output_format` back to flac and reads it back, which B does verbatim at the top of the file and Q does verbatim at the bottom. It was graded ARCHIVAL on its title — *"back to FLAC, the archival master"* — which read as a check on the archival format and is not one. Its effect does not survive either: L reassigns the format twice within twenty lines. FLAC output stays covered by F and N, both whole-disc rips |
| L | ARCHIVAL | a preset applies a *bundle* of settings, several reaching cyanrip's argv. B checks each setting round-trips; that a preset applies **all** of it is a different claim, and a preset that silently under-applies hands the user a fast rip they believe is a paranoid one |
| M | UX | naming templates — where a file lands, not whether its bytes are right. **Since 2026-12-29 it sets a pattern that differs from the one in force and is refused one that climbs out of the rips folder** (TASKS R524): it set the shipped pattern over itself, which a `set` that does nothing passes |
| N | ARCHIVAL | T1, the whole-disc uniform secure re-read: the accuracy claim itself |
| O | ARCHIVAL | cyanrip's own offset finder (`-f`) against this drive's known +667 (the fork's round 30 lap 3 S24). Since 2026-11-25 *Set up drive* saves its answer for a drive with no offset (KDD-50); it was graded archival before any rip of ours used it, on P's reasoning: the read offset is the calibration every rip's accuracy rests on, and a finder in the core that disagrees with ground truth is an accuracy defect whoever calls it. Grading it UX would make a version easier to reach, which is the direction to be suspicious of |
| P | ARCHIVAL | the cache probe feeds the accuracy model |
| P2 | ARCHIVAL | C1 — a refusal that hangs the drive costs the disc |
| P3 | ARCHIVAL | round 16's close condition, clause 2 — whether `-H` composes with de-emphasis or silently selects past it. The defect it probes made `-H`, `-H -W` and `-H -E` produce **byte-identical audio** while the log said `(deemphasis applied)` and the cue omitted `FLAGS PRE`, both reading the setting rather than the audio. Wrong samples written to an archival master, with every text artifact agreeing they are right — there is no more archival failure than that. **Asserts `expect-deemphasis-pair` since 2026-11-03**: until then the two arms were captured and graded by nobody, because the section's comment said no verb could decide it; from the fork's `.20` the loudness is measured on the delivered audio and the checksums on the read, so equal CRCs with loudness moved by at least 0.3 LU decides it, and a missing value is blocked, not passed |
| P4 | ARCHIVAL | TASKS R10 (2026-10-14): every rip of one disc in the run compares its pregap list (cyanrip's `Gaps:` block) with the others', naming each track that differs. **The disagreement is gathered (`info`), declared here before any run, and the reasons are three:** it moves no sample, because cyanrip merges a pregap into the end of the previous track, so the track files are cut at the same boundaries either way (on the 2026-10-13 run the tracks either side of both differences carry the same CRC and AccurateRip match in both rips); no log can say which of two readings of one sub-channel is right, so a failure would grade a coin toss; and it is the fork's known detector variance (`subchannel-pregap-varies`), so a failure would fail every Full acceptance run by construction, which is where a real failure hides (the 2026-10-06 open-round warning). **What the section CAN fail on is archival:** fewer than two comparable logs of one disc, the floor, is `blocked`, and a run whose rips left no two readable logs of one disc has lost the logs that are its provenance record (G's reasoning). Adding a gatherer makes no version easier to reach than before it existed, and the floor makes one harder. **It runs after P6, not before P5** (TASKS R60, from 2026-11-03): before P5 it never saw the logs of P5's and P6's approved-build rips, and on the plan of record's disc 4 both `.25` logs left out track 5's 175-frame pregap that every `.26` log listed. P5's and P6's logs count toward the floor. F and N meet it alone on any run that kept their logs; the one run the move makes easier to pass here is one that lost both F's and N's logs and kept two of P5's or P6's, said here rather than left to be found |
| P5 | UX | the fork's round 36 lap 1 S15, added 2026-10-21 on the owner's request: a timed rip of tracks 1-3 on the approved build and on the build under test, alternated twice (`install-ripper` between rips), each track's `Elapsed:` summed per rip and the two pairs' ratios compared. **A measurement, declared here before any run**: every timing and ratio is `info`, because a slower build is a finding for the fork and moves no sample. What can go red is a comparison that cannot be made (an untimed track, differing tracks or read counts, both logs naming one build) or an install that failed, and none of those touches an archival record: its rips enter one other section's population, P4's, which runs after P6 from 2026-11-03 (TASKS R60) and gathers its comparison as `info`; their logs can only add readings to P4's floor, which F and N meet on their own, and its last step reinstalls the build section A accepted. Between rounds the two builds are one, and the section records `nothing to compare` and marks its steps N/A. Adding a gatherer makes no version easier to reach than before it existed |
| P6 | UX | the owner's word of 2026-10-26, after the 2026-10-21 Full acceptance run, where track 3 verified with AccurateRip in both of P5's `.25` rips and in neither `.26` rip, and the fork's round 36 lap 8 S8, *"two rips a side cannot separate the build from the disc"*: track 3 alone, ripped eight times in ABBA order (approved, review, review, approved, and again) with P5's fixed settings, each rip's per-track AccurateRip state, CRC32 and speed recorded, and the tally per build, right in N of M rips with the distinct CRC32s read. **A measurement, declared here before any run**: every record and tally is `info`, because a build that misreads a track is a finding for the fork and moves no sample of an archival rip. What can go red is a comparison that cannot be made (a log naming no build, differing tracks, one build only, a rip AccurateRip gave no answer about) or an install that failed, and none of those touches an archival record: its rips enter one other section's population, P4's, which runs after P6 from 2026-11-03 (TASKS R60) and gathers its comparison as `info`; their logs can only add readings to P4's floor, which F and N meet on their own, and its last step reinstalls the build section A accepted. Between rounds the two builds are one, and the section records `nothing to compare` and marks its steps N/A, as P5 does. Adding a gatherer makes no version easier to reach than before it existed |
| R | ARCHIVAL | round 39's gates G1 to G3 (agreed in round 38, our lap 17 S7, the fork's lap 16 S12), added 2026-11-11: five default whole-disc rips in a row, each graded on all 14 tracks and on its per-track record (`expect-track-records`, which fails a repaired track that says Accurately ripped or any OK over disagreeing reads). Archival because every rip is a whole-disc archival rip with the shipped settings, what a user gets. `expect-ctdb whole` is not repeated: F and N grade the read of track 5 |
| S | UX | the owner's word of 2026-11-25, *"it should include everything, not just how the rip runs. now the priority might not be same, but it should be reported"*: the menu entry, the uninstaller's entry and the Desktop icon launch the installed app; the exported tools are there; the drive has a saved read offset and a cache verdict for its firmware; this launch logged no traceback; what the app recorded as errors and warnings, as `info` (the run provokes some on purpose); and, since 2026-12-16 (TASKS R292, R293), how long setup took when it last ran and whether it installed anything, as `info` (`expect-installed setup`: after the uninstall-and-reinstall procedure, Part A of `docs/test-plan.md`, it is the first-run time nobody had measured). **UX, declared here before any run**: each is a defect to fix and is reported as a failure, but none is a claim about a disc, so none blocks a version. Which build made the rips is A's question and is not asked again. A failure here that shares a root cause with an archival one is archival, as for every UX row |
| U | UX | TASKS R255, the owner's word of 2026-12-01, *"if read speed is changing, it is either hardware or your software related. can you make a test to determine how this happens?"*: before the first rip, a `cyanrip -I` probe that rips nothing records what the drive declares about its read speed (page 2Ah, GET PERFORMANCE, Pioneer's settings reply), with the boot, the disc and the SATA link; and since 2026-12-04 (TASKS R265) `record-drive-declared start` decodes what the same record says about the drive's firmware (its revision, features and mode pages: its own read retry count, read cache switch, idle and standby timers, tray lock). A measurement, not a claim about a disc: info |
| U2 | UX | the same probe after the last rip, then `compare-drive-speed` over every rip's diagnostics record and the previous run's end: where the cap changed. Info, with one floor declared here before any run: a run that read the cap fewer than twice compared nothing, and fails. Since 2026-12-04 (TASKS R265) also `compare-drive-declared first end`: which of the drive's declared settings moved between U and here, by feature and mode page byte. Info, with a second floor declared here before any run: a reading that was asked for and not read fails (an earlier reading absent altogether, as when U2 is ticked alone on the Combination tab, is said, not failed). Since 2026-12-28 (TASKS R457), declared here before any run carries it, also `speed-check`, last: whether the drive reads slower when asked, by the check *Set up drive* makes. Info whatever it says |
| U3 | UX | TASKS R342, the fork's HW-30 and our P3, declared here before any run carries it: one `cyanrip -N -I` probe that sends `--measure-accurate-stream` (through the `(measure-accurate-stream)` placeholder, to a build whose provider contract lists it; `.38`), so the drive's accurate stream is measured by reading one span five times, not only declared by its capabilities page, then `record-accurate-stream`. A measurement for the fork: info, with one floor declared here, that a build sent the flag must print the `Accurate stream measured:` line its contract promises (a FAIL when it does not); a build that does not list the flag is said, as info |
| V | UX | the owner's word of 2026-12-01 that round 44 tests everything open a run can settle (test-plan F3, the forced-error corpus): cyanrip's own refusal for a device that does not exist and for a track the disc lacks, each recorded with its invocation, exit code and words. Nothing is graded: info |
| Q | UX | restoring settings the run changed; hygiene for the *next* run |
| W1 | UX | TASKS R260, the owner's *"Everything, one run"* of 2026-12-04: Drive mode's C, cut from `drivemode.txt` (`uiscript/derived_blocks.py`), declared here before any Full acceptance run carries it: tracks 5 and 3, three times each, early in the session. A measurement for the fork, like P6: each rip's AccurateRip result is recorded (info); what can go red is a rip that did not finish |
| W2 | UX | Drive mode's D: the same six rips, late in the session. A measurement, as W1 |
| W3 | UX | Drive mode's E: early against late, per track (`compare-conditions`). A comparison of measurements; it fails only when it cannot be made |
| T1 | ARCHIVAL | TASKS R260, the owner's *"Everything, one run"* of 2026-12-04: Disc ISRC's section 3, tracks 1 and 2 ripped with `--prefer-disc-isrc`: an app rip whose files carry the disc's own ISRC where it has one, and whose argv is checked as spawned. Archival on B's reasoning (a setting reaching cyanrip's argv) and on E's (a tag in the files is the archival record); it asserts its post-rip checks (`expect-verification`, added to the cut) as every ripping section does |
| T2 | ARCHIVAL | Disc ISRC's section 4: the same rip without the option, so the files carry MusicBrainz's code. Archival as T1 |
| T3 | UX | Disc ISRC's section 5: `prefer_disc_isrc` back to the shipped default; hygiene, as Q |
| T4 | UX | TASKS R260, the owner's *"Everything, one run"* of 2026-12-04: the over-read probe's section 3, one bounded `-O` read of the last track (TASKS R24). A measurement for a feature not offered: whether Platterpus ever offers `-O` on this drive. Asks first that the build bounds `-O`, and holds back only this section when it does not (`skip-rest-if-failed`), where the single test stops its run. The single test's `expect-drive-offset 667` is left out, so on another drive the read is at that drive's own offset |
| T5 | UX | the over-read probe's section 4: track 1 at -667, the lead-in side of the same bound. A measurement, as T4 |
| T6 | UX | the over-read probe's section 5: the person's Overread setting is what it was before the reads (`expect-kept`); hygiene, as Q |
| Y1 | UX | TASKS R260, the owner's *"Everything, one run"* of 2026-12-04: Drive speed's C, cut from `drivespeed.txt`: tracks 3 and 5 at the drive's own speed, and the drive's settings reply. A measurement for R255, like U |
| Y2 | UX | Drive speed's D: the same at `-S 4`. A measurement |
| Y3 | UX | Drive speed's E: at `-S 24`. A measurement |
| Y4 | UX | Drive speed's E2: `-S 48`, above the drive's declared 40x (the fork's HW-9); refuse, clamp or ignore, each said in the script, no `expect-exit`. A measurement |
| Y5 | UX | Drive speed's F: no speed set again, after: did a set speed stay set? A measurement |
| Y6 | UX | Drive speed's F2: track 5 at `-Z 4 -r 12`, every read logged. A measurement |
| Y7 | UX | Drive speed's G: the kernel's lines, `compare-drive-speed` and the per-speed comparisons. Info, with U2's floor (a run that read the cap under twice fails) |
| X1 | UX | TASKS R260, the owner's *"Everything, one run"* of 2026-12-04: Read-speed cap's C, cut from `drivecap.txt`: the cap as found, then twice with nothing running. A measurement for R255; Read-speed cap's first probe is `capstart` here, since U's is `start` |
| X2 | UX | Read-speed cap's D: `cd-paranoia -A`, then the cap. Not a duplicate of P: P grades the cache probe, X2 asks whether it moves the cap. A measurement |
| X3 | UX | Read-speed cap's E: tracks 3 and 5 alone, each followed by the cap. A measurement |
| X4 | UX | Read-speed cap's F: a rip of track 5 SIGKILLed 30 s in, holding the tray, then the drive must be free and the cap probed. A measurement |
| X5 | UX | Read-speed cap's G: the tray cycled three times with the disc in. A tray that opens and will not close fails: the disc is out, and nothing after it measures the drive the script set up |
| X6 | UX | Read-speed cap's H: the kernel's lines and `compare-drive-speed`. Info, with U2's floor |
| X7 | UX | TASKS R265's decision 2, the owner's *"Allow, as a measurement (Recommended)"* of 2026-12-04, declared here before any run carries it: Read-speed cap's G2, **and it needs a person for its second step**, so since 2026-12-16 (TASKS R362) the Full acceptance run cuts it alone (`lockedeject`) and runs it last of the person's turns, a few minutes after Z17 puts the reference disc back, asking the reference release again first (`pick-release`, `expect-tracks 5+`, `skip-rest-if-failed`); its lock held on 2026-12-14 and the press was asked at about 4 AM, with nobody there. The other runs keep it inside Read-speed cap. An app rip of tracks 1 to 3 reads with `--lock-tray`; 60 s in, `eject-while-ripping` sends one software eject request (`eject`'s CD-ROM method alone). As we read the Linux cdrom driver (`drivers/cdrom/cdrom.c`, `cdrom_ioctl_eject`; not re-read here) the kernel refuses that while another program has the drive open, before the drive is asked, and the line then says the drive's lock was not reached. What PREVENT MEDIUM REMOVAL guards is the drive's own button, so `press-eject-button 120` then asks the person, in the console, to press it once under the same rip (the tray should not open; pressing is safe) and to say so with *I pressed the eject button*. Each step waits for the rip if needed, says whether the tray moved and how the rip ended, and closes a tray that opened once the rip has ended; then `record-accuracy` records the rip's CRCs and AccurateRip results. A measurement, never a FAIL: every outcome is info; nobody pressing within two minutes is "not measured"; and without a locked rip from this script on a build that lists `--lock-tray`, both are "not measured". **Both steps wait for a lock that holds** (TASKS R267, 2026-12-04): each first waits, up to 300 s, for the live rip's own `Tray lock:` row (read by the rip log's reader) and goes on only if it says `held by cyanrip (--lock-tray)`; `not held`, an unknown wording or no row is "not measured" in the row's own words, nothing is sent and nobody is asked. In the owner's Full acceptance run of 2026-12-04 every row read (132 at the start of a line in 34 filed files, 711 with the copies reports embed; re-counted 2026-12-05 for our round 44 lap 8 S5, where this row had said 445, which no count reproduces) `not held: libcdio returned "driver operation not permitted", with no sense data` (the fork's round 44 lap 7 S7), so that day X7 recorded "not measured"; every log that asked has printed `held` since 2026-12-10 (our round 46 lap 8 S40). **A press is read from the drive and the rip too** (TASKS R397, the owner's Full acceptance run of 2026-12-19): a press came under a held lock for the first time on the rig, the owner clicked nothing, cyanrip stopped the rip with its own `Drive media changed, stopping!` (16:25:43Z, exit 74), the app read the tray open 2 s after the rip ended, and the step said "not measured: nobody pressed the button (the tray stayed shut)". Now `press-eject-button` reads that line from the rip's output (the worker kept once the window lets it go) and watches the app's media poll for `AFTER_RIP_WATCH_S` (10 s) after the rip before it asks the drive, and says: a press reached the drive under the lock (the line), whether the tray was read open after the rip and when, and that whether the lock kept it shut until the rip let go is not determined, since the poll sleeps while a rip holds the drive; a tray found open after the rip is no longer called the lock failing. Still info, never a FAIL; and `record-accuracy` on a rip that ripped no track is prevented (BLOCKED), not an error. **And the rip's own record says what the drive reported** (TASKS R402, the same run): once the rip ends, `press-eject-button` reads that rip's `--diagnostics` record off the GUI thread (`uiscript/locked_eject_record.py`). A failed read whose sense is key 2, ASC 3Ah, ASCQ 02h (*medium not present, tray open*; 01h is *tray closed*) is said as the drive reporting its tray open at that read's time while the rip held the drive, so the lock did not keep it shut (2026-12-19: 16:25:43.029Z); page 2Ah's *Lock State* 1 at the open and 0 at exit, which cyanrip asks before it lets its lock go (`drive_declarations.lock_bits_at_exit` cites where), as the lock off by the rip's end; with neither, R397's *not determined* stands, and nothing in the record, read or missing, is worded as the lock holding. Still info |
| Y8 | UX | TASKS R265, the owner's word of 2026-12-04 (*"get every test, edge case, cool down, heat up, speed low hi, locking, unlocking, everything"*), declared here before any run carries it: track 3 at `-S 1` and at `-S 40` (the slowest a drive can be asked for, and the BDR-209D's declared fastest), then unset, each followed by the cap. AccurateRip agreeing at each speed shows the offset did not move with speed. A measurement, like Y1 to Y7: info, and a comparison that cannot be made is refused, as W3's is |
| R1 | UX | TASKS R265, the owner's *"cool down"*: thirty minutes with nothing touching the drive (its own standby timer, 8 minutes on the BDR-209D, stops it; nothing is sent to spin it down), then tracks 3 and 5 read from cold, the first read after the wait, with the drive's declared settings read from that rip's record. A measurement: info; what can go red is a rip that did not finish |
| R2 | UX | TASKS R265, the owner's *"heat up"*: the same two tracks read straight after R's five whole-disc rips (the heat soak), each compared with its cold read (`compare-conditions`), the declared settings cold against hot (`compare-drive-declared`, with U2's second floor), and the kernel's lines. A measurement: info |
| R3 | UX | The fork's T4 (round 45 lap 1 S28, our lap 2 S25), declared 2026-12-14 before any run carried it: P's probe-only cache probe (`--cache-probe -I`, with `cd-paranoia -A` beside it) run again straight after R2, so a cache figure that moves with heat shows. A measurement: info, with P's floors (the probe exits 0 and prints its `Cache probe` line) |
| R4 | UX | The fork's T3 (round 45 lap 1 S16 and S28, our lap 2 S25), declared 2026-12-14 before any run carried it: an hour awake with nothing reading, opened by a `cyanrip -I` that sends `(stop-disc-at-exit)` where a build lists it (`.38`), then a cap probe and tracks 3 and 5 read as R1 and R2 read them, compared across cold, hot and cooled (`compare-conditions`) and hot against cooled (`compare-drive-declared`), so heat is measured apart from a change of disc. A measurement: info; what can go red is a rip that did not finish |
| Z2 | UX | Read-speed cap, damaged disc's C, cut from `drivecapdamaged.txt`: the cap as found with that disc in. A measurement |
| Z3 | UX | its D: track 17 at `-P 0`, cyanrip's sector-by-sector salvage (the fork's HW-8), with `(read-c2)` since 2026-12-14 (the fork's K1, round 45) and `compare-c2-positions` after it. A measurement |
| Z15 | UX | its D2 (the fork's K2, round 45, declared 2026-12-14 before any run carried it): track 17 again at the default paranoia level with `-Z 2 -r 3` and `(read-c2) (diagnostics)`, then `compare-c2-positions`, which lays the drive's C2-flagged reads against paranoia's error positions per track. A measurement for the fork (no line says a byte was wrong), with one floor declared here: a build that was sent `--read-c2` and wrote a record with no track carrying C2 pointers is a FAIL; a record not written (a rip killed at the two-hour limit) is said, as info |
| Z16 | UX | its D3 (the fork's W, round 45, declared 2026-12-14 before any run carried it): track 18 at `-P 0` with `--stall-secs 2`, then `record-read-stalls`, the record's count of reads held up two seconds or more and the longest by seconds, track and sector, with the step's own time beside it. A measurement |
| Z22 | UX | its D4 (the fork's round 49 lap 1 S60, TASKS R530, declared 2026-12-29 before any run carried it): track 17 twice more, each time as an ordinary first pass reads it (the default paranoia level, no `-Z`), then `compare-rips`, which decodes both files and says how many CD frames differ, which, and how many are silence in one rip only, beside each log's `Filled in:` numbers. A measurement: two rips that agree are two reads that agree, never proof that they are right. BLOCKED, not red, where a rip was killed at its limit and left no file to compare |
| Z4 | UX | its E: the app's rip of track 18 cancelled 60 s in, one SIGTERM, timed by `expect-drive-free 600` (HW-22). A measurement of the stop; a reader still holding the drive after ten minutes ends the run, as in the single test, because every later step would share the drive with it. Since 2026-12-16 (TASKS R362) that stop comes before the reference disc's part, so it ends eleven hours of the run rather than its last one, while the person is at the drive |
| Z5 | ARCHIVAL | its E2: the log that stop left must carry cyanrip's footer and signature (`expect-log-well-formed`, `ripper_log_integrity`). Archival on I's reasoning: the log is the provenance record, and a stop that loses its footer is the defect I exists for |
| Z6 | UX | its F: the cap after the stop, the kernel's lines and the comparison. Info, with U2's floor |
| N2 | UX | TASKS R277, the owner's word of 2026-12-05, *"make the full acceptance run test for everything it can"*, declared here before any run carries it: Secure re-read's B, cut from `securereread.txt` (the *Damaged disc* bundle's block, now also Full's), run straight after Z6 while the damaged disc is still in, so it costs no swap. The settings for a uniform secure re-read. UX: hygiene and setup, as L; its offset check holds back only this section (`skip-rest-if-failed`), never the run |
| N3 | UX | its D: tracks 1 to 17 of the damaged disc, each read at least twice (`set rip_goal archival` asserted at the section, its format pinned, `expect-rip-complete` and `expect-verification`). **UX, not N's ARCHIVAL, declared before any run, and the reason is the disc:** a disc chosen for being damaged may not finish inside the ceiling (TASKS R253; its secure re-read takes about 7 to 16 hours, on 2026-11-30 its main pass alone took 2 h 1 min, and on 2026-12-13 the 10-hour ceiling, `MAX_RIP_WAIT_S`, cancelled it at 96 % of track 18's fourth pass), and the ceiling is then what stops it, by design, so an unfinished rip here is a property of the disc and the ceiling. Since 2026-12-14 (TASKS R356) its wait asked for the overnight ceiling, sixteen hours, for this step alone, and on 2026-12-15 that ran out too: tracks 1 to 17 took 42 minutes, track 18 alone 11 h 39 min a re-read round (evidence `f83d4637`, L3428). **Since 2026-12-16 (TASKS R360, the owner's *"Tracks 1-17 only (Recommended)"*) it rips tracks 1 to 17** (`select-tracks 1-17`, with a `log` line saying why), about an hour, and expects three hours under the ordinary ceiling (`wait-for-rip 10800`); tracks 12 to 17 still need several reads, which is the case it exists for, and track 18's stall is Z16's. **Still UX, declared again before any run carries the change:** the disc is still chosen for being damaged, and whether tracks 12 to 17 converge is a property of the disc. The archival claims about a rip's records are graded on the reference disc (F, N, R) and on the damaged disc's stopped log (Z5). Nothing inside the rip's own limits cancels it; only the ceiling does |
| N6 | UX | TASKS R388, declared here before any run carries it: N3's re-read on a damaged disc that is NOT this rig's own (`if-disc not`): every track, each read at least twice, the wait bounded by the runner's ten-hour ceiling; its checks and CTDB's refusal as N3's. UX on N3's reasoning |
| N4 | UX | its E: `rig-check` on the rip's own log, the paranoia relationship on a disc that needs re-reads. A measurement for the fork, as P5: info, and it rests on N3 |
| Z18 | UX | its E2 (TASKS R49, declared 2026-12-16 before any run carries it): *Stop this track* on the damaged disc's track 18, a `-Z` rip of it alone, the button pressed about a minute in (`stop-track 600`), then `expect-stopped-on-request 18`, which reads the finished rip's log from disk and asks both that the rip completed and that a stop on request ended the track's reads (here: not read whole, its first read unfinished). It proves what the fork's image tests cannot (their US-76, *"needs a drive"*): the person's stop reaches cyanrip in the container through the rip's stop file and ends a long read on a real damaged disc. **UX, not ARCHIVAL:** whether the read in progress returns inside the step's ten minutes is a property of the disc and the drive (a frame read is not cut short; the check comes when it returns, the fork's S4), so a slow return is the disc's; the step then cancels the rip and says so, keeping the run bounded. On a build without `--stop-track-file` the step is BLOCKED and the rip cancelled |
| N5 | UX | its F: the goal back to `fast_verified`; hygiene for what follows, as Q. Since 2026-12-16 (TASKS R362) the reference disc's part follows it, so it no longer turns debug logging off (a `log` line says who does: Q, and the session's restore), and Z17 asserts it is still on |
| Z7 | UX | TASKS R388, the owner's words of 2026-12-19 (*"make it so you can use the order in any way ... do not ask for specific disk"*; *"try to amalgomize what you can into one and keep the test as easy and simple as possible"*), declared here before any run carries it: the disc loop, one `run-block discloop ×6 as disc`, straight after U3. Each run asks for ANY disc this run has not read (`next-disc`), saying in plain words what the run still wants, and runs every part that disc fills while it is in (Z8 always; Z20, Z11 to Z13, Z19, Z2 to Z6 with N2 to N6 when the disc fills their need). The person ends it (the tray closed empty, a disc already read put back, or nothing in twelve hours): the runs left over and every need still open are declined, not failed. Until R388 it was the census of every other disc (Z7, Z8), Z14's alternation, Z10's unknown disc and Z1's damaged disc by title |
| Z8 | UX | TASKS R388: the disc loop's first section, once per disc: `next-disc` (any disc this run has not read; it readies it to rip, a release picker answered with the release of the disc before it or else its first row, the unknown-album offer accepted), Disc census's B (one `cyanrip -I` probe with the drive's cap, the kernel's lines, the comparison) and `classify-disc`, which gives the disc every open need it meets, each fact said with how it is known. A measurement for R255 and the census's other questions (graded as Z7 until R388) |
| Z20 | ARCHIVAL | TASKS R388, the owner's decision 4 of 2026-12-19 (*"2 disks in a set, in a row"*), declared here before any run carries it: on each disc of a MusicBrainz release with two or more discs, while the need is open, one track ripped (`Disc %N` in its folder) and `expect-disc-set`: its FLAC's DISCNUMBER is its position in the release, its total the release's disc count, an ALBUM tag; on the very next disc of the same release, also that the two numbers differ and the album names agree. **ARCHIVAL** on F's reasoning for tags: a wrong disc number or total is written into every file of a set's archive. Declined, never failed, on a disc of no set |
| Z11 | ARCHIVAL | TASKS R277 (Z10's part until R388, graded as Z10), Unknown-disc acceptance's E on the disc the loop gave "a disc MusicBrainz does not know": `rescan`, the *Rip as unknown album* confirmation, `expect-unidentified`. **ARCHIVAL** on E's reasoning: the unknown-album record is a provenance record. Declined, never failed, on any other disc |
| Z12 | ARCHIVAL | its F: two tracks ripped as an unknown album and graded (the album audit, AccurateRip's answer, CTDB declined, the placeholder tags, no cover, `expect-unknown-record`). ARCHIVAL as Z11 |
| Z13 | ARCHIVAL | its G: a cancel in the securing pass, whose log must be well formed. ARCHIVAL on I's reasoning: a cancel that loses the log's footer is the defect I exists for. It needs a disc AccurateRip does not know either; on one it knows, its `wait-for-status` fails, as in the single test |
| Z19 | UX | TASKS R388 (*"1 disk that was burned if you have it"*), declared here before any run carries it: on the disc the loop gave "a CD-R you burned" (the drive's own profile, measured by the probe's `Recordable:` line), one track ripped and `expect-recordable-disc`: the report says `recordable` CD-R or CD-RW and carries its `recordable_disc` note. UX: the note is information for a reader weighing a database result; the audio is graded as any rip's |
| Z14 | UX | The fork's A (round 45 lap 1 S16 and S28, our lap 2 S26), declared 2026-12-14 before any run carried it: a change of disc measured apart from heat. Since TASKS R388 (the owner's *"keep it to one return at most"*, 2026-12-19) with no disc change of its own: one `cyanrip -I` probe of the disc the run started with straight after Z17 puts it back, minutes after the loop's last disc was probed (and U and U3 probed it minutes before the loop's first), then `compare-drive-speed`. A measurement: info. Until R388 it swapped the reference disc and the census's last disc in turn (two more disc changes) |
| Z17 | UX | TASKS R362, the owner's *"Your turns first (Recommended)"* of 2026-12-16, declared here before any run carries it, and since TASKS R388 the run's ONE return: after the disc loop, `swap-disc back` asks for the disc the run started with (it passes at once if that disc is in), then E's question again (`pick-release started`, the release E chose, and `expect-tracks 5+`) and `abort-if-failed`, because every section after it rips that disc; then `expect rip_goal fast_verified` and `expect debug_logging on`, `cyanrip-timeout 300` and a snapshot. It says the after-run by-hand steps, the person's last moment at the drive. UX: a swap not answered is a person not there |
| Z21 | UX | TASKS R388, declared here before any run carries it: `disc-needs` after the loop: every need, filled by which disc (by its MusicBrainz title, or as a disc MusicBrainz does not know, with its disc ID) or declined and why, and which parts ran on each disc; then the kernel's lines since the run began (`record-kernel-log emptytray`, TASKS R265). Only the disc the run started with is required, and E stops the run first if it does not fill it, so in a run that gets here this fails only if that changed |
| Z9 | UX | Read-speed cap's J, LAST of whatever runs it, since closing the console ends a run. **Not in the Full acceptance run since 2026-12-16** (TASKS R362, the owner's *"Your turns first"*: that run now ends by itself, with nobody there), so its row is swept from the one-disc run (`fullacceptanceonedisc.txt`, the reference disc's part of the same blocks), which still ends with it, as do the Drive tests bundle and its own test, *Close the console mid-rip* (`closeconsole.txt`). Since TASKS R277 it first asks for the disc the run began with (`swap-disc back`), which passes at once in all three, as none swaps a disc before it. Then a whole-disc app rip the person stops by closing the console (the fork's PP-13; the footer's time is read from the bundle). If the console stays open the rip finishes and is graded like any rip (`expect-rip-complete`, `expect-verification`); the section's purpose is the measurement |

| X8 | UX | TASKS R507, the fork's HW-36 (its round 48 lap 7 S23), declared here before any run carries it: Read-speed cap's G3, the drive's own eject button pressed while `cyanrip -f` searches for the drive's offset, with nothing locking the tray. **It needs a person**, so the Full acceptance run cuts it alone, just before X7, asking first for the disc the run started with. Until `.42` such a search read on from an empty drive until it was killed; `.42` says that the disc has gone and exits 74. Three steps. `ready-to-press 180` asks the person to come to the drive, in the console and in the *Your turn* window, and to click *I am at the drive*; it asks nobody where the installed build is not the fork's `.42` or later. `press-eject-in-search` starts the search (`-N -d (device) -f`, 31 to 66 s in the 20 filed runs of 14 tracks) and shows the words to press once cyanrip prints `Loading data for track`: a press before that would meet the drive being opened. Nothing is clicked after the press, since the search's own end says that it came. `record-search-stopped` looks at the tray for 10 s, closes it, waits for the disc, and says which: the search ended with cyanrip's own line for a disc that went and exit 74, as it should; or it found its offset, or ended some other way, and so the press was "not measured". **Two results are a FAIL**, because the output settles them without the person: cyanrip said the disc had gone and did not exit 74; or the search was still running at its limit with the tray open, which is the fault `.42` ends. Nobody there, an older build and a drive nobody touched are "not measured". No run has carried it yet |
<!-- END-ACCEPTANCE-SEVERITY-TABLE -->

**36 ARCHIVAL, 63 UX.** (Z22 was added 2026-12-29 for TASKS R530, the damaged disc's track 17 ripped twice and compared, declared before any run carried it.) (X8 was added 2026-12-28 for TASKS R507, the button pressed while cyanrip searches, declared before any run carried it.) (TASKS R388, 2026-12-19, the Full acceptance run's disc loop, each row declared before any run carried it: Z1 and Z10 retired with the swaps they named; Z8 and Z11 to Z13, swept since the sweep reads the sections a `run-block` runs, classified as they were graded, Z8 as Z7 and Z11 to Z13 as Z10; Z19, Z20, N6 and Z21 new.) (Z18 was added 2026-12-16 for TASKS R49, *Stop this track* on the damaged disc's track 18, a UX row because whether the read in progress returns in time is the disc's and the drive's, declared before any run carried it.) (K9 was added 2026-12-16 for TASKS R318, AAC, ARCHIVAL as K5 to K8 are, declared before any run carried it.) (Z17 was added 2026-12-16 for TASKS R362, the owner's *"Your turns first"*: the reference disc asked for back after the damaged disc's part, a UX swap declared before any run carried it; Z9 left the Full acceptance run the same day and keeps its row, swept from the one-disc run.) (I1 to I3 and J3 were added 2026-12-14 for the fork's I1 to I3 and Q (round 45 lap 1 S28, our lap 2 S22 and S23): one SIGTERM at three moments, and a second reader beside a rip; four UX measurements declared before any run carried them.) (Z14 was added 2026-12-14 for the fork's A (round 45 lap 1 S28, our lap 2 S26): the census alternates the reference disc with its last disc, a cap probe each, so a change of disc is measured apart from heat; a UX measurement declared before any run carried it.) (H3 was added 2026-12-14 for the fork's O (round 45 lap 1 S28, our lap 2 S24): cyanrip's own overwrite refusal and `--overwrite-existing`, judged by the files' hashes; ARCHIVAL on H's reasoning, declared before any run carried it.) (R3 and R4 were added 2026-12-14 for the fork's T4 and T3 (round 45 lap 1 S28, our lap 2 S25): a cache probe while the drive is hot, then an hour's cooling and the same two tracks; two UX measurements declared before any run carried them.) (Z15 and Z16 were added 2026-12-14 for the fork's K2 and W (round 45 lap 1 S28, our lap 2 S20 and S21): the damaged disc's C2 pointers laid against paranoia's errors, and its read stalls timed; two UX measurements declared before any run carried them.) (U3 was added 2026-12-14 for TASKS R342, the fork's HW-30: the drive's accurate stream measured by `.38`'s `--measure-accurate-stream`, a UX measurement declared before any run carried it.) (K5 to K8 were added 2026-12-05 for TASKS R217, a one-track rip in each of the four formats added that day, so the run rips in every format the program offers; archival on K1 to K3's reasoning, declared before any run carried them.) (N2 to N5 and Z10 were added 2026-12-05 for TASKS R277, the owner's word to make the Full acceptance run test everything it can: the damaged disc's secure re-read, four UX rows because a damaged disc may meet the 10-hour ceiling, and the unknown-disc path, one ARCHIVAL row that is declined, never failed, when no such disc is put in.) (Y8, R1 and R2 were added 2026-12-04 for TASKS R265, the owner's word to make the Full acceptance run count for every hardware edge case a script can reach safely, and X7 the same day on the owner's *"Allow, as a measurement"*: four UX measurements, declared before any run carried them.) (W1 to Z9 were added 2026-12-04 for TASKS R260, the Full acceptance run's other reference-disc tests and its disc swaps, declared before any run carried them: 3 archival, T1, T2 and Z5, and 27 UX, most of them measurements for the fork and R255.) (S was added 2026-11-25; U and U2, the drive's read-speed cap, and V, cyanrip's own refusals, 2026-12-01: measurements, like P5 and P6.) Before those measurements joined, few UX rows was the honest answer for a CD archival tool: most of what it does *is* the job. The seven there were then are genuinely about the program rather than the disc — dialog plumbing (`D`, and `D2`, Settings' OK), where a file lands rather than whether its bytes are right (`M`, whose dangerous failure mode is a collision, which `H` catches and grades archival), hygiene for the *next* run (`Q`, and `K4` which is the same job done mid-run), and two measurements for the fork (`P5`, the timed rip, and `P6`, the paired rips of track 3). **`K4` moved from ARCHIVAL on 2026-09-14** and the way it was found is worth keeping: it was graded on its TITLE — *"back to FLAC, the archival master"* — rather than on what the section can detect or on what depends on it. A grade is a claim about a check's failure, so read the check, not the heading. The table is swept: every `log --- ` section in
`fullacceptance.txt` must appear, so a **new** section has to be classified
rather than defaulting to ignorable — the direction that fails safe is the one
that makes you decide.

**What a ripping section grades, beyond "it finished" (added 2026-09-30).** Until
then every ripping section asserted `expect-rip-complete` and
`expect-verification` (the checks left *a* result), and no step read what the
rip left. Each of F, H, J, K1–K3 and N now also grades the artifacts:
`expect-album-audit` re-runs the report's own self-audit against the files
(cyanrip's `-Y` on its log, the cue, the EAC log's checksum and its CRCs against
the ripper's, the argv, the audio files), `expect-accuraterip` requires an
AccurateRip answer for every track (any answer; the plumbing is what is graded),
`expect-ctdb whole|partial` requires the lookup on a whole disc and its refusal
on a subset (a match CTDB's own database outvotes fails, from 2026-11-03; graded
on the files the rip kept, from 2026-12-02: after a CTDB repair, the repaired files'
own check, with the raw read named beside it as info, the owner's word that day), and
`expect-tags` / `expect-cover-art` read the FLACs. After the whole-disc rips of
F and N, `expect-read-offset` grades the report's `rip.read_offset_check`
(2026-11-03, review C3): the drive list agrees or AccurateRip confirmed the
offset, and the `-s` sent is the offset the log applied. H adds the
per-track escaping permutation (`track-title` with `\ = ' :`); K2 and K3 run the
`file` and `complete` cover-art modes. K1 to K3 also open the derived files
(`expect-derived-files`, 2026-11-03, review C4): each one's length against its
master's, its tags and cover, and the codec and MP3 `-q:a` that ran, read from the
report's `verification.transcode.encoder_argv`; before that they graded only the
FLAC masters. **`expect-track-records`** (2026-11-11, round 39's G3, the
record) reads every track's line in the report's `tracks[].record` and the
EAC-layout log, and fails on `Accurately ripped` for a track a CTDB repair
rewrote, on any `OK` over reads that disagree, or on a track with no record;
the subject comes from `ctdb.repair` and each track's own read fields, never
from the record it grades (`uiscript/track_record_grading.py`). **Its
severity is ARCHIVAL, declared here before any run**: a track called accurate
or OK that is neither is Part F1's *wrong and reported as fine*, the worst
outcome on the yardstick, in the record of the rip. It is a step of
`fullacceptance.txt`'s F, N and R, after the checks, so the repair has
landed; a section that runs it inherits nothing from this paragraph but must
already be ARCHIVAL in the table above. §I asks only the two audit questions a
cancel leaves standing. The graders delegate to the product's own predicates
(`uiscript/artifact_grading.py`, `uiscript/record_grading.py`,
`uiscript/tag_grading.py`); the reasons are in their docstrings. **J2 (2026-10-05)** rips one track with the settings no
other rip uses: no `-r`, no `-Z` (in uniform mode, where a setting of 2 would
send one), a fixed read speed of 0, and a scratch library folder inside the rips
folder; `expect-library-move` grades the move and `expect-rip-argv` the argv as
sent (`uiscript/permutation_grading.py`). **E2 (2026-10-06, ruled in KDD-41 C4)** takes the
offset-override-off path, which no one line could take on every drive: a drive
in AccurateRip's list auto-applies the list offset and rips, an unknown one is
refused with a dialog. `expect-offset-refusal` asks the drive list first; on a
listed drive it records **`unreachable`** and changes nothing (the refusal cannot
happen there, and the auto-apply would move the offset mid-run), and on any
other it grades the real refusal and puts the override back. **`unreachable` is
neither a pass nor a failure**: `RunReport.ok` forgives it, as it forgives a run
size's declines, it stays out of `GOOD`, and the RESULT line, the report's
`unreachable_lines` and the session's closing dialog each name it, so a rig
whose drive is listed is told what its run did not cover. Only
`uiscript/offset_verbs.py` may emit it, and `uiscript/timing_verbs.py` for the
steps of a timed rip (P5) or the paired rips (P6) with only one build
(`tests/test_uiscript_offset_refusal.py` ratchets the producers). **Not added, and why:** a non-zero fixed read speed
in an app rip — until round 37 a drive that reports its speed unchangeable aborted
the rip on `-S`. Y2 to Y4 and Y8 send one through `cyanrip` steps instead.

**A re-grade that makes a pass easier: `expect-album-audit` expects a placed
ripping-error tally (2026-11-16, TASKS R59 (a)).** The owner's word, answering
"4. a" to that day's decision list: the completion check's ripping-error warning
(*"the ripper reports the rip completed with 2 ripping errors"*) is expected,
not failed, when it is that check's **only** finding and the record places
**every** counted error in the first read of a track the album replaced with a
read AccurateRip verified. The case is run C of 2026-10-22: disc 3's track 16
had two paranoia skips in its first read, chase read 5 replaced it at v1
confidence 11 and v2 24, the files hold none of the reads that erred, and the
section failed on the tally alone. The placement is the one every surface uses
(`replaced_read_errors.errors_in_replaced_reads`); the rule is
`uiscript/expected_warnings.expected_ripping_error_warning`. **Still a failure:**
any other finding in any check; a count that disagrees or is missing; a ripping
error on a read the album **keeps** (run C's whole-disc rip, whose one skip is in
a first read nothing replaced); a replacing read whose own counters show a
`READERR` or `SKIP`, or none at all, on a report of schema 40 or later; a track
AccurateRip contradicts. A schema-39 report (0.7.111 and 0.7.112) is the one
exception to the counters clause, because its replaced track carries the
superseded read's counters (TASKS R61), and the passing sentence says the read
kept is vouched for by AccurateRip alone rather than calling it clean. **This
changes no section's severity**: F, H, J, K1 to K3 and N stay ARCHIVAL, and the
product's own audit still warns the user. **The direction is the one to be
suspicious of** (it makes a version easier to reach), which is why it waited for
the owner's word rather than being decided here; it applies to runs graded after
it, and no ledger row is re-graded. Held by
`tests/test_uiscript_artifact_grading.py` on slim extracts of run C's two filed
reports.

**The unknown-disc run (2026-10-06, ruled in KDD-41 C4 (b)) is a second script,**
`rig_scripts/unknowndiscacceptance.txt`, because the Full acceptance run stops at E on a disc
MusicBrainz does not know, on purpose. It needs such a disc (a CD-R of your own
recordings is the reliable one), starts from the Full acceptance run's baseline line for line,
accepts *Rip as unknown album*, asserts the disc was **not** identified
(`expect-unidentified`, the mirror of `expect-identified`), rips two tracks and grades
them with the Full acceptance run's verbs plus `expect-unknown-record` (the report says
`unknown: true`, no release id, no `tagging_failed`). Its sections are classified
here, in advance, like the Full acceptance run's:

<!-- UNKNOWN-DISC-SEVERITY-TABLE: swept by tests/test_unknown_disc_acceptance.py -->

| section | severity | why |
|---|---|---|
| A | ARCHIVAL | which binary produced the artifact, as in the Full acceptance run |
| B | ARCHIVAL | the read offset this rip reads at, as in the Full acceptance run |
| E | ARCHIVAL | an unknown disc must rip as unknown: a disc wrongly identified gets a release's tags it does not carry |
| F | ARCHIVAL | the rip itself, its placeholder tags, and the record of which path it took |
| G | ARCHIVAL | a cancel during the securing pass: the album pass's log must survive as an intact, signed record, as section I of the Full acceptance run asks of a cancel in the album pass |
| Q | UX | hygiene for the next run |

<!-- END-UNKNOWN-DISC-SEVERITY-TABLE -->

### Acceptance tiers — what each section costs, and what it rests on

**Round 18 fixed the tiers and round 19 lap 1 §5.4 fixed whose job this is:**
*"Which of YOUR acceptance sections sits at which tier is yours… you can measure
where your checks naturally sit and we can only infer it."* Their guess — that
`verify_log_surface.py` is tier-2-and-up because it reads logs after a rip — was
offered explicitly as a guess. This table is the measurement.

**Derived from the script, not decided about it.** Every row's tier follows from
verbs the section actually contains: whether it reaches the drive at all
(`rescan` / `pick-release` / a raw `cyanrip`), whether it rips, and — the number
that separates tier 2 from tier 3 — whether its `rip` is scoped by a
`select-tracks`. Re-derive with the same reading rather than trusting this
paragraph; the script is the artifact and this is a view of it.

**The tier is the cost class. The label is the prunable unit. They are not the
same thing**, and our `needs` verb names the *label*. §5.2's five-node graph is
the coarse view: it says a short rip rests on a disc being readable. It cannot
say that **J rests on I specifically** — both are tier 2, and a tier cannot
depend on itself — so a section-grained label is what makes the real dependency
expressible. Reported rather than asked: the refinement is inside the half §5.4
assigns to us, and it changes nothing on their side.

<!-- ACCEPTANCE-TIER-TABLE: swept by tests/test_rig_scripts.py -->

| section | tier | label | needs | derived from |
|---|---|---|---|---|
| A | 0 | a-identity | — | `cyanrip --version`; no disc verb |
| B | 0 | b-settings | — | no disc verb, no rip |
| C | 0 | c-validation | — | no disc verb, no rip |
| D | 0 | d-dialogs | — | no disc verb, no rip |
| D2 | 0 | d2-settingsok | — | `open settings` + `ok` and settings round-trips; no disc verb, no rip |
| K4 | 0 | k4-flac-restore | — | `set output_format flac` + `expect`; **no rip at all**. Regraded UX 2026-09-14 — a restore step, not a format check |
| L | 0 | l-presets | — | settings round-trips only |
| M | 0 | m-templates | — | validator only |
| Q | 0 | q-restore | — | settings only |
| S | 0 | s-installation | — | file reads, the drive profile and this launch's log; no disc verb, no rip |
| E | 1 | e-identify | a-identity | `rescan` + `pick-release`, no `rip` |
| E2 | 1 | e2-offsetrefusal | e-identify | `expect-offset-refusal` — presses Start, which needs E's identified disc; on an unlisted drive the graded path is a refusal, so nothing is read, and on a listed one the step changes nothing |
| O | 1 | o-findoffset | e-identify | `cyanrip -N -f` — a few frames around sector 450 of each track AccurateRip knows, no rip |
| P | 1 | p-cacheprobe | e-identify | `cyanrip -N -x -I` — probe and TOC, no track read |
| U | 1 | u-drivespeed | e-identify | `cyanrip -N -I` — the disc's table and the drive's declarations, no track read |
| U2 | 1 | u2-drivespeed | e-identify | the same probe, then reads the run's diagnostics records; then `speed-check`, a few reads of 20 s; no track kept |
| U3 | 1 | u3-accuratestream | e-identify | `cyanrip -N -I --measure-accurate-stream` — five reads of one span of the longest track, no track ripped |
| V | 1 | v-forcederrors | e-identify | `cyanrip -N -I` twice: a device that does not exist, and the disc's table only; no track read |
| P2 | 1 | p2-c1-refusal | e-identify | `cyanrip -N -l 1` expecting **exit 1** `Offset is unset` — the graded path reads nothing; a regression that *does* read is the failure |
| H | 2 | h-overwrite | e-identify | `rip` scoped by `select-tracks 1-2` |
| H2 | 2 | h2-overwriteanswers | e-identify | `rip` scoped by `select-tracks 1`, twice, and a third `rip` answered Cancel |
| H3 | 2 | h3-cyanriprefusal | e-identify | three one-track `cyanrip` rips into one folder |
| I | 2 | i-cancel | e-identify | `rip` scoped by `1-3`, then `cancel-rip` |
| J | 2 | j-reopen | i-cancel | `rescan` + `pick-release` + `rip` over `1-2` — **it proves the drive reopened after I's cancel, so it rests on I and not merely on its tier** |
| J2 | 2 | j2-permutations | e-identify | `rip` scoped by `select-tracks 1`, with no `-r`, no `-Z`, a fixed speed and the library move; it rests on the disc being identified, not on I's cancel |
| I1 | 2 | i1-sigterm-opening | e-identify | `rip` scoped by `select-tracks 1`, then `cancel-rip` |
| I2 | 2 | i2-sigterm-afterread | e-identify | `rip` scoped by `select-tracks 1-2`, then `cancel-rip` |
| I3 | 2 | i3-sigterm-reread | e-identify | `rip` scoped by `select-tracks 3` with `-Z 2`, then `cancel-rip` |
| J3 | 2 | j3-secondreader | e-identify | `rip` scoped by `select-tracks 3`, and a `cyanrip -N -I` beside it |
| K1 | 2 | k1-mp3 | e-identify | `rip` scoped by `select-tracks 1-2` |
| K2 | 2 | k2-wavpack | e-identify | `rip` scoped by `select-tracks 1-2` |
| K3 | 2 | k3-wav | e-identify | `rip` scoped by `select-tracks 1-2` |
| K5 | 2 | k5-alac | e-identify | `rip` scoped by `select-tracks 1` |
| K6 | 2 | k6-aiff | e-identify | `rip` scoped by `select-tracks 1` |
| K7 | 2 | k7-opus | e-identify | `rip` scoped by `select-tracks 1` |
| K8 | 2 | k8-vorbis | e-identify | `rip` scoped by `select-tracks 1` |
| K9 | 2 | k9-aac | e-identify | `rip` scoped by `select-tracks 1` |
| P3 | 2 | p3-deemphasis | e-identify | `cyanrip … -l 1 …` twice — one track each, `-H -E` against `-H -W` |
| F | 3 | f-fulldisc | e-identify | `rip` after `select-tracks all` — every track |
| N | 3 | n-securereread | e-identify | `rip` after `select-tracks all`, uniform secure re-read |
| G | 3 | g-postrip | f-fulldisc | no disc verb of its own: `rig-check` grades **F's** log, so it rests on F rather than on a rip in general |
| P5 | 2 | p5-timing | e-identify | `rip` scoped by `select-tracks 1-3`, four times, with `install-ripper` switching the build before each; no disc verb beyond the rips |
| P6 | 2 | p6-accuracy | e-identify | `rip` scoped by `select-tracks 3`, eight times in ABBA order, with `install-ripper` switching the build five times; no disc verb beyond the rips |
| R | 3 | r-repeat | e-identify | `rip` after `select-tracks all`, five times in a row with the shipped settings re-asserted |
| P4 | 3 | p4-pregaps | f-fulldisc | no disc verb of its own: `expect-pregaps-agree` reads every cyanrip log the run wrote and needs two of one disc, and F is the run's first whole-disc rip, so it rests on F like G does |
| W1 | 2 | w1-drivemode-early | e-identify | `cyanrip … -l 5` and `-l 3`, six one-track rips |
| W2 | 2 | w2-drivemode-late | e-identify | the same six one-track rips |
| W3 | 2 | w3-drivemode-compare | w1-drivemode-early | no disc verb: `compare-conditions` reads W1's and W2's records, so it rests on them, and at their tier |
| T1 | 2 | t1-isrc-with | e-identify | `rip` scoped by `select-tracks 1-2` |
| T2 | 2 | t2-isrc-without | e-identify | `rip` scoped by `select-tracks 1-2` |
| T3 | 0 | t3-isrc-default | — | settings only |
| T4 | 2 | t4-overread-leadout | e-identify | `cyanrip -l (lasttrack) -O`, one track read past the lead-out |
| T5 | 2 | t5-overread-leadin | e-identify | `cyanrip -l 1 -O`, one track read before the lead-in |
| T6 | 0 | t6-overread-kept | — | a setting read back, and the banner the run already read; no disc verb |
| Y1 | 2 | y1-drivespeed-nospeed | e-identify | one-track `cyanrip` rips |
| Y2 | 2 | y2-drivespeed-four | e-identify | one-track `cyanrip` rips at `-S 4` |
| Y3 | 2 | y3-drivespeed-twentyfour | e-identify | one-track `cyanrip` rips at `-S 24` |
| Y4 | 2 | y4-drivespeed-fortyeight | e-identify | one `-S 48` rip of track 3 and a `cyanrip -I` probe |
| Y5 | 2 | y5-drivespeed-after | e-identify | one-track `cyanrip` rip |
| Y6 | 2 | y6-drivespeed-manyreads | e-identify | one-track `cyanrip` rip, `-Z 4 -r 12` |
| Y7 | 2 | y7-drivespeed-compare | y1-drivespeed-nospeed | no disc verb: reads Y1 to Y6's records and the kernel log |
| X1 | 1 | x1-drivecap-found | e-identify | `cyanrip -N -I` three times, five minutes apart; no track read |
| X2 | 1 | x2-drivecap-cacheprobe | e-identify | `cache-probe` (`cd-paranoia -A`) and a `cyanrip -I`; no rip |
| X3 | 2 | x3-drivecap-hardtracks | e-identify | two one-track `cyanrip` rips, each with a probe |
| X4 | 2 | x4-drivecap-killed | e-identify | a one-track `cyanrip` rip killed 30 s in, `expect-drive-free`, a probe |
| X5 | 1 | x5-drivecap-tray | e-identify | `cycle-tray`, `pick-release` and a probe, three times; no rip |
| X6 | 1 | x6-drivecap-compare | x1-drivecap-found | no disc verb: the kernel log and the run's records |
| X7 | 2 | x7-drivecap-lockedeject | e-identify | `rip` scoped by `select-tracks 1-3`, each X7 step waiting for that rip's `Tray lock:` row, then (only if it says held) one software eject request and one by-hand press of the drive's button under it, `record-accuracy`, `pick-release` and a probe |
| X8 | 2 | x8-drivecap-searchpress | e-identify | a click that says the person is there, one `cyanrip -f` with one by-hand press of the drive's button under it, then the tray looked at and closed, and `pick-release`; no rip |
| Y8 | 2 | y8-speedends | e-identify | three one-track `cyanrip` rips of track 3, at `-S 1`, `-S 40` and unset |
| R1 | 2 | r1-thermal-cold | e-identify | three `wait 600` steps, then two one-track `cyanrip` rips |
| R2 | 2 | r2-thermal-hot | r1-thermal-cold | two one-track `cyanrip` rips, then comparisons that read R1's records, so it rests on R1 |
| R3 | 1 | r3-thermal-cacheprobe | e-identify | a probe-only `cyanrip --cache-probe -I`; no rip |
| R4 | 2 | r4-thermal-cooled | r2-thermal-hot | a `cyanrip -I` probe, six `wait 600` steps, then two one-track `cyanrip` rips and comparisons that read R1's and R2's records |
| Z2 | 1 | z2-damaged-found | z8-next-disc | `cyanrip -N -I` on the damaged disc |
| Z3 | 2 | z3-damaged-pzero | z8-next-disc | one-track `cyanrip` rip at `-P 0` |
| Z15 | 2 | z15-damaged-ctwo | z8-next-disc | one-track `cyanrip` rip at the default paranoia level with `-Z 2` |
| Z16 | 2 | z16-damaged-stalls | z8-next-disc | one-track `cyanrip` rip at `-P 0` with `--stall-secs 2` |
| Z22 | 2 | z22-damaged-twice | z8-next-disc | two one-track `cyanrip` rips at the default paranoia level, then `compare-rips` on the two files |
| Z4 | 2 | z4-damaged-sigterm | z8-next-disc | `rip` scoped by `select-tracks 18`, then `cancel-rip` |
| Z5 | 2 | z5-damaged-log | z4-damaged-sigterm | no disc verb: grades the log Z4's cancel left, so it rests on Z4 |
| Z6 | 1 | z6-damaged-after | z8-next-disc | `cyanrip -N -I`, the kernel log and the comparison |
| N2 | 0 | n2-damaged-settings | — | settings round-trips and the drive's offset; no disc verb, no rip |
| N3 | 3 | n3-damaged-reread | z8-next-disc | `rip` after `select-tracks 1-17` (TASKS R360), uniform secure re-read, on the damaged disc |
| N6 | 3 | n6-damaged-reread-any | z8-next-disc | `rip` after `select-tracks all`, uniform secure re-read, on a damaged disc that is not this rig's own |
| N4 | 3 | n4-damaged-rigcheck | n3-damaged-reread | no disc verb: `rig-check` reads the log N3 left, so it rests on N3 |
| Z18 | 2 | z18-damaged-stoptrack | z8-next-disc | `rip` scoped by `select-tracks 18`, then `stop-track` about a minute in; bounded at ten minutes, cancelling the rip past it |
| N5 | 0 | n5-damaged-restore | — | settings only |
| Z7 | 1 | z7-disc-loop | a-identity | the disc loop's `run-block`: per disc a `next-disc` and one `cyanrip -N -I`, then the parts the disc fills (each its own row) |
| Z8 | 1 | z8-next-disc | z7-disc-loop | `next-disc`, one `cyanrip -N -I` and `classify-disc`: a disc read and identified, no rip |
| Z20 | 2 | z20-disc-set | z8-next-disc | `rip` after `select-tracks 1`, then the FLAC's own tags read |
| Z11 | 1 | z11-unknown-identify | z8-next-disc | `rescan` and the unknown-album confirmation; no rip |
| Z12 | 2 | z12-unknown-rip | z11-unknown-identify | `rip` scoped by `select-tracks 1-2` |
| Z13 | 2 | z13-unknown-securing | z11-unknown-identify | `rip` scoped by `select-tracks 1`, cancelled in its securing pass |
| Z19 | 2 | z19-cdr | z8-next-disc | `rip` after `select-tracks 1`, then the report read |
| Z14 | 1 | z14-start-again | z17-start-back | one `cyanrip -N -I` of the disc the run started with, after Z17 put it back; no track read |
| Z17 | 1 | z17-start-back | a-identity | `swap-disc back`, `pick-release started` and `expect-tracks`: the disc the run started with read and identified again, no rip |
| Z21 | 0 | z21-disc-needs | — | no disc verb: the ledger of needs and discs, and the kernel's log |
| Z9 | 3 | z9-consoleclose | e-identify | `rip` after `select-tracks all` — every track, until the person closes the console (swept from the one-disc run since TASKS R362) |

<!-- END-ACCEPTANCE-TIER-TABLE -->

**Tier 4 has no row and that is not an omission.** The sweep is not a section of
`fullacceptance.txt`; it is a different kind of run whose steps assert nothing
(round 19 lap 1 §5.1) and whose output is input to the next round. It needs
`a-identity` and nothing else — §5.2's one non-obvious edge, *"pruned only by a
broken harness, never by a broken program"* — because hanging it off a rip tier
would let a rip failure prune the sweep whose purpose is to characterise that
failure. The engine holds up its half: `tier` clears any inherited `needs`, so a
sweep that declares none cannot silently acquire the previous block's.

**One thing this derivation found, and it is ours.** **K4 was classified
`ARCHIVAL` and contains no rip and no assertion about any output.** Its title —
*"back to FLAC, the archival master"* — promises a check on the archival format;
what it does is `set output_format flac` and read the setting back, which is a
settings round-trip section B already covers. Nothing about FLAC output is
verified there. The severity is not wrong about FLAC's importance and the
section is not wrong to restore the setting; what was wrong is that a row graded
`ARCHIVAL` — a grade that can block a version — was satisfied by a check that
cannot fail for any archival reason. **Resolved 2026-09-14: K4 was regraded
`UX`** (its row in the severity table above). The tier table says `0` because
that is what the section costs, not what its title implies.

<!-- FIELD-EVIDENCE-TABLE: parsed by tests/test_no_stale_version_claims.py -->

| date | version | person | machine | distro | result |
|---|---|---|---|---|---|
| 2026-08-18 | 0.6.16 | maintainer | bdr209d | bazzite | partial |
| 2026-08-19 | 0.6.17 | maintainer | bdr209d | bazzite | partial |
| 2026-08-19 | 0.6.18 | maintainer | bdr209d | bazzite | partial |
| 2026-09-12 | 0.6.47 | maintainer | bdr209d | bazzite | partial |
| 2026-09-15 | 0.6.48 | maintainer | bdr209d | bazzite | partial |
| 2026-09-15 | 0.6.49 | maintainer | bdr209d | bazzite | partial |
| 2026-09-22 | 0.6.52 | maintainer | bdr209d | bazzite | partial |
| 2026-09-24 | 0.6.55 | maintainer | bdr209d | bazzite | partial |
| 2026-09-26 | 0.6.60 | maintainer | bdr209d | bazzite | partial |
| 2026-09-28 | 0.6.61 | maintainer | bdr209d | bazzite | partial |
| 2026-09-28 | 0.6.62 | maintainer | bdr209d | bazzite | partial |
| 2026-09-28 | 0.6.63 | maintainer | bdr209d | bazzite | partial |
| 2026-09-30 | 0.6.65 | maintainer | bdr209d | bazzite | partial |
| 2026-10-04 | 0.6.65 | maintainer | bdr209d | bazzite | partial |
| 2026-10-05 | 0.6.65 | maintainer | bdr209d | bazzite | partial |
| 2026-10-06 | 0.6.66b1 | maintainer | bdr209d | bazzite | partial |
| 2026-10-07 | 0.6.66 | maintainer | bdr209d | bazzite | full-green |
| 2026-10-12 | 0.7.103 | maintainer | bdr209d | bazzite | full-green |
| 2026-10-13 | 0.7.104 | maintainer | bdr209d | bazzite | full-green |
| 2026-10-14 | 0.7.105 | maintainer | bdr209d | bazzite | partial |
| 2026-10-16 | 0.7.106 | maintainer | bdr209d | bazzite | full-green |
| 2026-10-20 | 0.7.110 | maintainer | bdr209d | bazzite | partial |
| 2026-10-21 | 0.7.112 | maintainer | bdr209d | bazzite | partial |
| 2026-10-21 | 0.7.112 | maintainer | bdr209d | bazzite | partial |
| 2026-10-22 | 0.7.112 | maintainer | bdr209d | bazzite | partial |
| 2026-10-22 | 0.7.112 | maintainer | bdr209d | bazzite | partial |
| 2026-10-26 | 0.7.113 | maintainer | bdr209d | bazzite | full-green |
| 2026-10-28 | 0.7.114 | maintainer | bdr209d | bazzite | full-green |
| 2026-10-29 | 0.7.115 | maintainer | bdr209d | bazzite | full-green |
| 2026-11-03 | 0.7.117 | maintainer | bdr209d | bazzite | full-green |
| 2026-11-04 | 0.7.120 | maintainer | bdr209d | bazzite | partial |
| 2026-11-11 | 0.7.122 | maintainer | bdr209d | bazzite | partial |
| 2026-11-14 | 0.7.125 | maintainer | bdr209d | bazzite | partial |
| 2026-11-17 | 0.7.127 | maintainer | bdr209d | bazzite | partial |
| 2026-11-30 | 0.7.132 | maintainer | bdr209d | bazzite | partial |
| 2026-12-01 | 0.7.132 | maintainer | bdr209d | bazzite | partial |
| 2026-12-04 | 0.7.133 | maintainer | bdr209d | bazzite | partial |
| 2026-12-08 | 0.7.134 | maintainer | bdr209d | bazzite | partial |
| 2026-12-12 | 0.7.135 | maintainer | bdr209d | bazzite | partial |
| 2026-12-13 | 0.7.136 | maintainer | bdr209d | bazzite | partial |
| 2026-12-14 | 0.7.137 | maintainer | bdr209d | bazzite | partial |
| 2026-12-19 | 0.7.138 | maintainer | bdr209d | bazzite | partial |
| 2026-12-22 | 0.7.139 | maintainer | bdr209d | bazzite | partial |
| 2026-12-25 | 0.7.141 | maintainer | bdr209d | bazzite | partial |
| 2026-12-25 | 0.7.141 | maintainer | bdr209d | bazzite | partial |

<!-- END-FIELD-EVIDENCE-TABLE -->

**The seven rows of 2026-12-04 to 2026-12-22 were added on 2026-12-24** (TASKS R399), and
the two of 2026-12-25 on 2026-12-27 (R454), read from each run's own report on the evidence
branch. All nine are `partial`:

| Run | Build | Pass | Fail | Error | Blocked | Why it is `partial` |
|---|---|---|---|---|---|---|
| 2026-12-04, 0.7.133 | `.37` | 672 | 0 | 0 | 0 | X7's tray steps passed while the drive never took the lock they are about (TASKS R267), so those passes could not have failed; kept `partial` for that, though nothing failed |
| 2026-12-08, 0.7.134 | `.37` | 858 | 17 | 6 | 334 | our script did not wait for X7's rip, so every later step found the drive busy (R312) |
| 2026-12-12, 0.7.135 | `.38` | 984 | 2 | 0 | 335 | ended at Z4, on our script (R354) |
| 2026-12-13, 0.7.136 | `.38` | 1,020 | 3 | 0 | 295 | N3 met its 10-hour ceiling (R356) |
| 2026-12-14, 0.7.137 | `.38` | 1,075 | 2 | 0 | 37 | N3 could not finish on that disc (R360) |
| 2026-12-19, 0.7.138 | `.39` | 1,219 | 3 | 1 | 1 | the first to reach its end; R396 to R398 fixed what failed |
| 2026-12-22, 0.7.139 | `.39` | 148 | 0 | 0 | 2,587 | stopped in section E, 27 s into the disc scan; nothing after it ran |
| 2026-12-25, 0.7.141, from 04:53Z | `.40` | 152 | 5 | 0 | 2,579 | stopped in section E after 11 minutes, by our own fault (R432); evidence `4382a861` |
| 2026-12-25, 0.7.141, from 15:36Z | `.40` | 1,449 | 5 | 5 | 0 | 18 h 40 min to its last step, every kind of disc given; all ten faults from its folder being moved to the Trash during the night (R436); evidence `aef5d48c` |

The one-disc runs of 2026-12-10, -18, -22, -23 and -27 have no row: they carry
`counts_as_evidence: false` (above, *And only a FULL acceptance run is evidence*).

**The four 0.7.112 rows of 2026-10-21 and 22 are `partial`,** with 60, 1 (and 348 blocked behind a six-hour wait on a damaged disc), 4 and 2 failed steps, all ours and none the ripper's (`docs/eac-parity.md` Part F; evidence `ab3b1395`, `08de9851`, `fc48882f`, `6b31795c`). **The 2026-10-26 row is `full-green`:** the Full acceptance run on 0.7.113 with `.26` under review reported 553 pass, 0 fail, 0 error, 0 blocked, and one step unreachable on this equipment (E2's offset refusal; the drive is in AccurateRip's list), recorded as not covered, as on the earlier `full-green` rows (evidence `a3503739`). Its witnesses could fail, which is what §5.bi asks: the derived-format sections verified real MP3, WAV and WavPack files (`derived: ran — passed` in each report), where on 2026-10-22 the same gate read "not run". **The 2026-10-28 row is `full-green`** on the same terms: the Full acceptance run on 0.7.114 with `.27` (`5aeefc4`) under review, started 03:07:46 UTC, reported 553 pass, 0 fail, 0 error, 0 blocked, and E2's offset refusal unreachable on this drive, recorded as not covered (evidence `4e3830ca`). The derived-format witnesses could fail and passed: MP3, WavPack and WAV each `derived: ran — passed`, WavPack and WAV bit-identical to their FLAC masters. **The 2026-11-03 row is `full-green`**: round 37's closing run, `.28` (`3f288fb`) under review through 0.7.117 (the first AppImage on Python 3.14), started 02:38:30 UTC: 553 pass, 0 fail, 0 error, 0 skipped, 0 blocked, 22 info (evidence `1bb98a2c`, 155 files, manifest rows beside). One step is `unreachable`: E2 on this listed drive, as on every row; no ARCHIVAL step went unrun. P5 and P6 ran, `.27` against `.28`. **The 2026-10-29 row is `full-green`**: the first Full acceptance run with `.27` (`5aeefc4`) installed as the approved default, through 0.7.115, started 04:17:08 UTC: 440 pass, 0 fail, 0 error, 0 blocked (evidence `7a5cff47`). 128 steps are `unreachable` by design and recorded as not covered: E2 on this listed drive, as on every row, and sections P5 and P6, both graded UX, which `skip-if-same-build` declines when the approved build and the build under test are one build (`5aeefc4` both); no ARCHIVAL step went unrun. The derived-format witnesses ran and passed. The whole-disc rip verified 13 of 14, track 5 at EAC's own unverified `E0036697`; the `-Z 2` secure re-read settled track 3 on `3D8FCF0C`, a frame-450-only match, which its AccurateRip step does not grade (it requires an answer per track, not a verified one). **The 2026-11-04 row is `partial`**: round 38's closing run, `.29` (`8d2ca72`) under review through 0.7.120, started 12:53:46 UTC: 591 pass, 2 fail, 0 error, 0 skipped, 0 blocked, 22 info (evidence `78cff7e8`, 155 files, manifest rows beside). Both failures are `expect-ctdb whole`, in ARCHIVAL sections F and N: track 5 read `E0036697`, the value AccurateRip answers only at frame 450 and CTDB's 1,423-submission entry outvotes (3 samples at 02:24.59), so the match does not corroborate the rip. It is the same read, outvoted the same way, on the 2026-10-28 (`.27`) and 2026-11-03 (`.28`) rows, which passed because the check then took any match; `eb550dd6` (2026-11-03, in 0.7.118) made an outvoted match fail. So the check grew teeth and found a fault of this disc on this drive, not of `.29`, and the row is `partial` all the same, because the grade belongs to the test and was set before the run. One step `unreachable`: E2 on this listed drive. **The 2026-11-11 row is `partial`**: round 39's five-rip run, `.31` (`e531a33`) under review and `.30` (`5cc1c6b`) the approved build, through 0.7.122, started 12:34:47 UTC: 651 pass, 1 fail, 0 error, 0 skipped, 0 blocked, 1 unreachable, 22 info (evidence `ac0a5133`, 246 files, manifest rows beside). The failure is `expect-ctdb whole` in ARCHIVAL section N: track 5 read `E0036697`, outvoted by CTDB's 1,425-submission entry (3 samples at 02:24:59), the read that failed F and N on the 2026-11-04 row; the app's CTDB repair then repaired the files, and the step grades the read, not the repair. Section F's same step passed this time. Section R, round 39's five default whole-disc rips in a row (G1 to G3, ARCHIVAL), passed in all five: track 3 was `59D352DD` from a drive read, AccurateRip v1 at confidence 128 and v2 at 200 (rip 3 by `.31`'s AccurateRip-guided rule, overruling an agreement on `3D8FCF0C`); track 5 read `E0036697` and was repaired from CTDB entry 32115 to `C96464AB`, whose AccurateRip v1 `134C0B9D` (129) and v2 `BCF4E815` (200) the database matches. The rips took 49, 29, 30, 52 and 28 minutes; rips 1 and 4 ran the verified-read chase on track 5. One step `unreachable`: E2 on this listed drive. **The 2026-11-14 row is `partial`**: round 40's run, `.32` (`edb73dd`) under review and `.31` (`e531a33`) the approved build, through 0.7.125, started 02:12:01 UTC: 650 pass, 2 fail, 0 error, 0 skipped, 0 blocked, 1 unreachable, 22 info (evidence `7faf1b9f`, 239 files, manifest rows beside). Both failures are `expect-ctdb whole`, in ARCHIVAL sections F and N: track 5 read `E0036697`, outvoted by CTDB's 1,427-submission entry (3 samples at 02:24:59), the read that failed N on the 2026-11-11 row and F and N on the 2026-11-04 row; the app's CTDB repair then repaired the files each time, and the step grades the read, not the repair. Section R, the five default whole-disc rips in a row (ARCHIVAL), passed all 56 of its steps: track 3 was `59D352DD`, AccurateRip-verified, in all five (rip 2 by a verified-read chase attempt); track 5 was repaired from CTDB entry 32115 to `C96464AB` in all five, whose AccurateRip v1 `134C0B9D` (129) and v2 `BCF4E815` (200) the database matches. The rips took 49, 48, 52, 30 and 32 minutes; rips 1 and 3 ran the verified-read chase on track 5, rip 2 on track 3. Every `.32` rip log, 23 of them, prints `C2 errors:      not declared by drive (capabilities page, not measured)`, and every one of their 21 reports records `not_declared` (round 40's G1; the two de-emphasis rips of section P3 write no report). P6's paired rips of track 3 gave `59D352DD` in four of four for each build; P5's timings put `.32` within 0.3% of `.31`. One step `unreachable`: E2 on this listed drive. **The 2026-11-17 row is `partial`**: round 41's run, `.34` (`fb28088`) under review and `.32` (`edb73dd`) the approved build, through 0.7.127, started 01:14:14 UTC: 649 pass, 3 fail, 0 error, 0 skipped, 0 blocked, 1 unreachable, 22 info (evidence `193801b1`, 201 files, manifest rows beside). Two failures are `expect-ctdb whole` in ARCHIVAL sections F and N, as on the 2026-11-14 row: track 5 read `E0036697`, outvoted by CTDB's 1,431-submission entry (3 samples at 02:24:59), and the app's CTDB repair repaired the files. The third is `expect-deemphasis-pair` in ARCHIVAL section P3: the forced arm read track 1 as `64CA69D1`, which AccurateRip does not hold (its frame-450 check matched, and its paranoia counts show 12 `FIXUP_ATOM`), where the control read `B0D122E7`, AccurateRip-verified at 129 and 200; the step graded it as written, two arms that read different audio, and no source line between `.32` and `.34` touches de-emphasis or the CRC (`cyanrip@edb73dd..fb28088`, 11 commits). Section R, the five default whole-disc rips, passed all 56 of its steps. In the whole-disc rip, the secure re-read and the five of R, 14 of 14 tracks each: track 3 `59D352DD`, AccurateRip-verified, in all seven; track 5 repaired from CTDB entry 32115 to `C96464AB`, AccurateRip v1 `134C0B9D` and v2 `BCF4E815`, in all seven, and `expect-track-records` passed on all seven (round 41's G2). Each of the run's 37 `.34` diagnostics records is `cyanrip-diagnostics/14` with `drive_declared.read_performance` answered, the same one descriptor in all: LBA 0 at 1012 kB/s to LBA 268706 at 2469 kB/s (round 41's G1); the 6 records of `.32`'s rips in P5 and P6 are `/13`, which has no such key. One step `unreachable`: E2 on this listed drive.

**The 2026-09-15 row reported `241 pass, 0 fail, 0 error` and is recorded
`partial`.** The run wrote no `.mp3` and no `.wv` file at all — both
derived-format transcodes were dropped seconds after their rips — and the two
sections that exist to prove those outputs, K1 and K2, are graded `ARCHIVAL` and
passed anyway, because neither could see a derived file (§5.bi). A count of
passing steps measures the script. **"Zero failures in the ARCHIVAL sections"
presupposes those sections can fail**, and on that night two of them could not.

**The 2026-09-12 row was `full-green` and is now `partial` — maintainer's ruling,
2026-09-15: *"it does not count now."*** That run used the same script with the
same two inert sections, and its app log shows the same abandonment: one
`Transcode:` line for three derived-format rips. It reported 238 of 238, and that
remains true of what it reported; what it could not do was fail over the derived
output. The two runs were therefore **not two independent pieces of evidence** —
the same blind spot is in both, which is this file's own *two witnesses that are
related* rule arriving through the very table that gates a version bump.

**Why this is not the thing the severity rules forbid, because it looks like
it.** That prohibition — *never decide a severity after seeing a failure* —
exists to stop evidence being **inflated** after the fact: a failure appears, and
someone reclassifies it as ignorable so the run counts. This is the opposite
direction. Nothing was reclassified to rescue a pass; a pass was found to rest on
checks that could not fail, and the unearned credit was removed. Deflating a
claim on discovering it was never measured is the rule working. The direction is
the test: **if the re-grade makes a version easier to reach, be suspicious of
it.** This one makes `0.7.100` harder.

**The change is in the `result` column, not only in this prose**, and that is
deliberate. `test_no_stale_version_claims.py` counts the column; a cell reading
`full-green` beside a paragraph explaining that it does not count would be a
field saying one thing while the truth sits somewhere the gate cannot read — the
exact defect §5.bi is about, reproduced in the file that records it.

**The 2026-09-15 0.6.49 row is the re-run, and it is `partial` for a reason that
is not the previous one.** 244 of 244 passed and the derived-output fix held:
`expect-derived-output` ran on hardware for the first time and found 2 `.mp3`,
2 `.wv` and 2 `.wav` beside their masters, each after a real wait (7.1 s, 4.6 s,
3.6 s) rather than instantly, so the sections that could not fail now can and
did not. What the run also showed is that **sections F and N ran the identical
test** — both whole-disc under uniform secure re-read, 14/14 each, 3h10m each —
because F inherited its rip goal from the configuration while N sets its own. So
the run did not exercise the fast whole-disc path at all, and a pass over a
suite that silently ran one of its two accuracy tests twice is not the full pass
this bar means. Fixed by pinning F's goal; the row stays `partial`.

**The 2026-09-22 0.6.52 row is the most complete run this project has produced
and is `partial` for a reason that is neither of the previous two.** It reached
the last step at **247 of 247**, in 4h14m over eight rips, with **zero ERROR and
zero CRITICAL lines and zero tracebacks across 132,204 app-log lines**. Both
objections that held the two September rows down were gone: `expect-derived-
output` fired on hardware and each derived rip's report independently carried
`derived: {ran, ok, complete, checked: 2, expected: 2}` with a per-format proof;
and F and N ran genuinely different tests, F's per-track paranoia counters
summing to 23841 against a disc total of 23841 (no re-read) while N's ran 26656
against 76378 with a scope line on 14 of 14 tracks.

What it showed instead is the same shape one layer down. **Three of the eight
rips had their post-rip CTDB and FLAC-integrity checks dropped unfinished**, and
one of them is section F — the whole-disc archival rip, graded `ARCHIVAL`, whose
title is *"every post-rip check on"* and which switches both checks on itself.
Section G is a 0.7s `rig-check` and a snapshot, then H starts ripping, so CTDB
over 14 tracks had about one second. F's own record says so exactly:
`gates.ctdb: "superseded — a newer rip started before this finished"` beside
`ctdb: null`, with the issue text *"an absent result is not a passed one"*. **No
step read it**, because F asserts that the two SETTINGS round-tripped — a setting
checked against itself, which is the vacuity `K4` was demoted to `UX` for.

And the sections that survived did so **by accident**: `expect-derived-output`
waits, so K1–K3 got 8.0s, 4.4s and 3.6s of grace that nothing had promised them.
That is K3's own severity row — *"only because nothing started after it for six
minutes"* — which spotted the mechanism in September and never generalised it
from the derived files to the gates.

Fixed by `expect-verification`, which delegates to the report's own
`verification_superseded` / `verification_result_missing` backstop rather than
recomputing it, and by
`tests/test_rig_scripts.py::test_every_section_that_rips_asserts_its_post_rip_checks_left_a_result`
— because the probe that proved the verb worked reported `unaffected` for
deleting it from the shipped script, which is the *"a verb can be written,
tested and wired and still be absent from the run it was written for"* gap. The
row stays `partial`.

**The 2026-09-24 0.6.55 row reached the last step at 258 of 261 and is `partial`,
because two of the three failures are in `ARCHIVAL` sections.** Section F's
whole-disc rip was killed 95 s in when its container was stopped from outside
Platterpus. F and G's grades are fixed in advance, so this is not reclassified as
"external", which is exactly the after-the-fact reading the severity rules forbid.
It does count for something real: the run was the first on round 26's build under test
`df91ae7`, and N's three-hour secure re-read, the accuracy claim itself, passed
(14 of 14 converged, 13 of 14 AccurateRip-verified, CTDB match). What it could not
test is F's fast whole-disc path, which is precisely what F exists to test (§5.br).

**The 2026-09-26 0.6.60 row reached 320 of 320 on a Full acceptance run and is `partial`,
by the maintainer's ruling the same day: *"There were errors so this is not full
green."*** It is the first run in which every archival witness could fail and none
did: all three derived formats checked 2 of 2, CTDB matched on both whole-disc rips,
all eight ripper logs self-verified, the secure re-read covered 14 of 14 tracks, and
71,328 app-log lines held no `ERROR`, `CRITICAL` or traceback. The errors were in the
records the steps passed over, and no step could fail over them:
- **Our rip report said something false**, and the report is part of the archival
  record. After our re-read replaced a one-frame-only track, its note said the
  ripper's tally *"does not agree"* with its own log. The log and the tally agreed
  (2 of 14); our re-read changed the count. Fixed the same day (CHANGELOG, *Fixed*).
- **The ripper logged two wrong reads as `Ripping errors: 0`**: track 1 `0E91CD1A`
  and track 3 `3D8FCF0C`. Our re-reads replaced both. The fork counts track 3's as
  its tenth filed appearance (`cyanrip@2e9884d`).
- **The interrupted rip's log says `Encoder errors: none; 1 track encoded` over 0 of
  14 tracks**, counting the partial file. Found by the fork and theirs to fix.

This is the direction the severity rules allow: the re-grade makes `0.7.100`
harder to reach, not easier (see the 2026-09-12 row). It still counts as the
strongest run on file, and the first whose sections could all fail. What it cannot
be is the error-free pass the `0.7.100` gate asks for.

**The 2026-09-28 0.6.61 row reached 320 of 320 on a Full acceptance run with `.17` and is
`partial`, by the 2026-09-26 ruling's standard: there were errors in the records.**
Again every archival witness could fail and none did: the derived formats checked 2 of
2, every ripper log verified against its own FUN512 footer, and 137,189 app-log lines
held no `ERROR`, `CRITICAL` or traceback. It closes round 28 (the fork's round 28 lap 1
S6, on the operator's decision). The errors, both ours and both archival
(`docs/handshake/artifactsround28/README.md`):
- **The first whole-disc rip shipped an unverified track 3 after our re-read had a
  verified one.** The re-read's kept read matched AccurateRip v1 and v2 and was the
  read the secure re-read rip converged on; our swap rule accepted converged re-reads
  only, so it was deleted and the status line said we had *"kept the best read"*. Every
  step passed over it: `expect-rip-complete` reports read instability without grading
  it, and nothing compared the shipped read with the one discarded. Fixed the same day
  (`verdict.reread_supersedes`, PLANNING KDD-27 amended).
- **Five partial-rip reports said the disc is not in CTDB**, from a lookup whose table
  of contents was built from the two files ripped. `expect-verification` passed on all
  five, because it grades that a check left a result, not what the result says.
Section B's retry limit of 3 also governed every secure re-read of the run, one
agreeing read more than `-Z 2` needs, so the run measured convergence under a stricter
ceiling than users get. That makes its instability findings harder to pass, not easier.

**The 2026-09-28 0.6.62 row is a second Full acceptance run on `.17`, 320 of 320, and is `partial`
for the same reason as the row before it: the errors are in our records, not in any
step.** It is the cleanest rip on file. The whole-disc rip matches the EAC baseline on
all 14 tracks, including track 5, which CTDB verifies; the secure re-read converged on
every track at the first attempt; every ripper log verified; and 125,777 app-log lines
held no `ERROR`, `CRITICAL` or traceback. But 0.6.62 still carries the record defects
0.6.63 fixed, and this run shows them again: five partial-rip reports say the disc is
not in CTDB, the cancelled rip's EAC-layout log says tracks were *"never extracted"*,
and `DIAGNOSTICS` names 0.6.62 beside an approval for 0.6.60
(`docs/handshake/artifactsround28/README.md`, second run). **It is not a second witness
for the run before it** in the sense `0.7.100` needs: the same machine, drive, disc
and ripper build, one day, the same person, and the same blind spots, so it adds
nothing towards the "two machines, two distros" bar. What it does add is a second
reading of track 5: `E0036697` four times in one rip, EAC's value, against `6902BCF0`
three times in the next.

**The 2026-09-28 0.6.63 row is round 29's Full acceptance run, on `.18` (`51cc789`): 320 of 323,
and `partial` because three steps in ARCHIVAL sections failed.** All three are
screenshot steps, in H (L676), J (L724) and K3 (L850), and each found every window
unexposed. The severity table grades those sections ARCHIVAL, and it did so before the
run, so these count as archival failures; nothing here re-grades them, and a re-grade
that made the run count would be the move this section forbids. The rips beside them
completed and their records read true. The cause is not established: our hypothesis is
that the display blanked, which the run's sleep lock does not prevent, and it is a
`TASKS.md` row for a hardware run to settle. The records also carried one error of ours
that no step could fail over: every report's diagnostics hold a `-9` warning that was
our own Rescan stopping a probe, fixed after the run. On the audio, the whole-disc rip
matches EAC on 13 of 14 tracks, with track 3 at `3D8FCF0C`, a second reading that is
stable within a pass and that the 2026-09-26 run also read. The secure re-read
converged on every track; three of them needed a fourth read, which 0.6.62's retry
limit of 3 did not allow and 0.6.63's 5 does. **It is not a second witness** either,
for the reasons given for the row above
(`docs/handshake/artifactsround29/README.md`).

**The 2026-10-04 0.6.65 row is a Full-size run on `.19` over a damaged disc, stopped
by the operator at 252 of 323, and is `partial`.** Three attempts before it that
afternoon stopped in section E, correctly, on two discs MusicBrainz does not know.
The third disc (*Roots Music: An American Journey*, disc 1 of 4) read track 18 with
279 reads over 10 s, the longest 54 s, and 2,586 paranoia skips. The album pass took
three hours; the securing pass then re-read the six tracks AccurateRip matched on
one frame only, and on tracks 12 to 17 no two of five reads agreed. Section F's
six-hour wait ran out with the securing pass still on track 18, so sections H and I
failed against a rip that was still running, and I's `cancel-rip` stopped F's rip.
**Ten failures, all in ARCHIVAL sections and all downstream of the disc**; nothing
here re-grades them. Sections J to M passed, and section N was stopped from the
console 87 minutes into its whole-disc secure re-read. What it showed of ours, each
fixed after the run with a regression test: the stopped securing pass discarded the
verdicts it had reached, so the EAC-layout log printed "Copy OK" over tracks 12 to
17; the status line said "Done — all 18 tracks ripped cleanly, no read errors" after
a cancel and over track 18's skips; `cancel-rip` stopped an earlier step's rip;
`pick-release` called an unidentified disc identified; and the 42 s quit grace was
shorter than the 54 s read. Nothing it showed of the ripper breaks the pin
(`docs/handshake/artifactsround30/README.md` → *The 2026-10-04 runs*).

**The 2026-10-20 0.7.110 row is `partial`, and the one failure is ours: round 35's test,
the Full acceptance run on `.25` (`5f1d036`) through 0.7.110** (graded 2026-10-20). 434 passed, one
failed, E2 was `unreachable` on this listed drive, and six were `info`
(`platterpus@374826695ec2233ae685be7f797d75e6aa326db5:docs/handshake/artifactsround35/round35fullscriptreport.json
sha256 340336d4783deeee6fabe8a2c1e081c84d08ede2688ee92cc527af739bfbfb12`, its `counts`).
**The failure is P2's `expect-exit 1`, which met exit 64**: `.25` is the first build with
the exit classes both sides agreed (64 for a refused argument), so the ripper did what was
agreed and our script still expected the old code. P2 is `ARCHIVAL`, graded in advance, so
the run is `partial` whatever the cause; regrading it now would make a version easier to
reach on a step that failed, the direction this section distrusts. Fixed with a regression
test: `expect-exit refused` resolves the code from the build (`ripper_exit.refusal_exit_code`).
The run also showed two tracks whose agreeing re-reads AccurateRip rejected, a CTDB no-match
reported without its entries' weights (fixed), and the owner's username surviving the
export's redaction inside a JSON escape (fixed; replaced before filing). **It moves no
version gate**: same machine, distro and person.

**The 2026-10-16 0.7.106 row is the fourth `full-green` row: round 34's test, the Full acceptance run
on `.23` (`891c79e`) through 0.7.106** (graded 2026-10-16, TASKS R17). 426 of 427 steps
passed, none failed, errored or was blocked, and E2 was `unreachable` on this listed drive
(`platterpus@fe13de0c8b6dccf5279c98abbe4fb081cc91768a:docs/handshake/artifactsround34/round34fullscriptreport.json
sha256 423ad7ed6e29a39aa0401f0962cdde55489fb15a3b9d4588871be30221734617`, its `counts`).
**The grade applies the maintainer's standing reading** of the three rows before it (E2's
N/A on a listed drive is not a failure, and is recorded as not covered); it is not a new
ruling. The witnesses were checked as on 2026-10-13: K1 to K3 found their derived output,
all 20 signed logs verified, and 13 diagnostics records were filed, both securing passes'
included (the folder's README, lines 49 and 98). **It moves no version gate**: same machine,
distro and person (`docs/handshake/artifactsround34/README.md`).

**The 2026-10-14 0.7.105 row is `partial`, and the reason is one step that could not run**
(graded 2026-10-16, TASKS R17). 425 passed, none failed or errored, E2 was `unreachable`
as on every Full acceptance run, and **one step was `blocked`: K2's `expect-cover-art` at script line
1071**, because the Cover Art Archive answered HTTP 500
(`platterpus@f57cdc2b1391eeb95ad38ba84bd05f4a4fe218b4:docs/handshake/artifactsround33/round33fullscriptreport.json
sha256 7985b809caf4b480cd3dc4f90918bd34c2f3b839f3bc73f9a3d3e1133fb16389`, the step with
`outcome: blocked`). K2 is `ARCHIVAL`. A blocked step is neither a pass nor a failure: the
check never reached its subject, so the run cannot say the `file` cover-art mode worked
that day, and `full-green` means every test green in one run. **Why not the E2 reading**,
which accepts an `unreachable` ARCHIVAL step: E2 cannot be reached on this rig on any day,
and a run that waits for it would never come; this step was reachable, and passed on the
runs either side of it (2026-10-13 and 2026-10-16). Counting it would make a version
easier to reach on a check that was not made, which is the direction this section says to
distrust. The rip itself was unaffected, and nothing in the run is ours to fix: the 500 was
the server's own (`docs/handshake/artifactsround33/README.md`). **It moves no version gate
either way**: same machine, distro and person. The maintainer may rule otherwise, and the
`result` cell is where that ruling would go.

**The 2026-10-13 0.7.104 row is the third `full-green` row: round 32's test, the Full acceptance run
on `.22` (`200530e`) through 0.7.104.** 424 of 425 steps passed, none failed or errored,
and E2 was `unreachable` on this listed drive. **The grade is the maintainer's ruling**
(2026-10-13), the same as the two before it, with E2 recorded as not covered. Every one of
the 430 step results equals the 2026-10-12 run's. The witnesses were checked as before (K1
to K3, the nine audits, no error in the app log, every screenshot on screen), and every
rip sent `--diagnostics`, which `.22` honoured. The one finding is ours: the bundle does
not say that a securing pass's own record is not kept (TASKS R9). **It moves no version
gate**: same machine, distro and person (`docs/handshake/artifactsround32/README.md`).

**The 2026-10-12 0.7.103 row is the second `full-green` row: the Full acceptance run of the same
`.21` through 0.7.103, the release that first installs it by default.** 424 of 425 steps
passed, none failed or errored, and E2 was `unreachable` again on this listed drive. **The
grade is the maintainer's ruling** (2026-10-12), the same as 2026-10-07's, with E2
recorded as not covered. The witnesses were checked as before: K1 to K3 each found their
derived output, all nine album audits reached ok on the ripper log's integrity, the app
log holds no error, and every screenshot caught the window on screen. The disc behaved as
before: tracks 3 and 5 match AccurateRip only at one frame's offset, and track 3 gave a
fourth unverified value. **It moves no version gate**: it is the same machine, distro and
person as the first row, so 0.8.1 still needs another machine and distro, plus E2 on a
drive the AccurateRip list does not carry (`docs/handshake/artifactsround31/README.md`).

**The 2026-10-07 0.6.66 row is the first `full-green` row: the Full acceptance run on `ca3f3ea`
(`.21`), round 31's build under test, through 0.6.66.** 425 of 426 steps passed, none
failed or errored, and one was `unreachable`. That step is E2: it checks that the app
refuses a drive missing from the AccurateRip list, and the BDR-209D is on that list.
**The grade is the maintainer's ruling** (2026-10-07), because counting an N/A makes a
version easier to reach. Zero failures in the ARCHIVAL sections is the written bar, and
E2's own row says N/A on a listed drive is not a failure. **E2 is recorded as not
covered**: a run on a drive the list does not carry is still owed before 0.8.1.

The witnesses were checked, not assumed. K1, K2 and K3 each found two derived files
(`.mp3`, `.wv`, `.wav`) beside two FLAC masters, the check whose absence kept the
2026-09-15 row from counting. Every rip's cyanrip log verified, the cancelled rip's
included. The app log holds no error. Every screenshot caught its window on screen.
The disc behaved as before: track 3 is not reproducible, two tracks match AccurateRip
on one frame only in the whole-disc rip, and CTDB finds no match at the standard
alignment. One wording defect of ours, in a UX string, was fixed after the run
(`d14c315e`). **It is not a second witness for 0.8.1** (then 0.9.1): one machine, one distro, one
person (`docs/handshake/artifactsround31/README.md`).

**The 2026-10-06 0.6.66b1 row is round 30's closing run, on `.20` and 0.6.66b1: 418 of
426 graded steps passed (7 fail, 1 unreachable by design, plus 5 info), and `partial`.**
The seven failures are one check on seven rips: `expect-album-audit`'s `handshake_note`
WARN in sections F, H, J, K1, K2, K3 and N, graded ARCHIVAL before the run, on the
sentence `.20` writes in every log because it was cut inside an open round (*NOT a
released build*). The sentence is true and the fork's plan requires it; the check was
written before a build under test could be an unreleased beta. Nothing here re-grades
them. Every screenshot step passed, every rip's log verified, the app log holds no error
for the whole run, and cyanrip's `-f` found `+667` on its first run on a drive.
Track 3 converged on a value that is not EAC's, the disc as before
(`docs/handshake/artifactsround30/README.md` → *The 2026-10-06 run*). **It is not a
second witness** either: one machine, one distro, one person.
**The grader changed after this run, and the row did not.** On 2026-10-06, after
reading it, the maintainer chose to narrow `expect-album-audit`: the open-round warning
is expected, not failed, when the report shows the binary IS the build under test
(clean fork tag naming `PIN_UNDER_REVIEW`, our verdict `unapproved`, the note naming
the reviewing round). Any other build, round or verdict still fails, and the product's
own audit still warns the user (`uiscript/artifact_grading.expected_open_round_warning`).
It makes a pass easier, which is why it was the maintainer's call. It applies to runs
graded after it; this row stays `partial`, and no earlier row is re-graded.

**The 2026-10-05 0.6.65 row is the operator's final Full acceptance run on `.19`: 316 of 323,
and `partial`, the same count as 2026-09-30.** The seven failures are the same seven
screenshot steps, every window unexposed with the screen lock held, in sections graded
ARCHIVAL before the run; the fix that renders the windows (`5fe413a5`) postdates 0.6.65,
and nothing here re-grades them. Every rip's log verified, the cancelled one with its
footer, and the app log holds no error from the run's start to its end. On the audio,
track 3 no longer reads the same way twice: neither the whole-disc rip's securing pass
nor the whole-disc secure re-read converged on it (five reads, five checksums), and
track 5's re-reads in the whole-disc rip did not agree either; every other track
matches EAC in both rips. That is the disc, not a defect in either build. **It is not a
second witness** either: one machine, one distro, one person, and failures in ARCHIVAL
sections (`docs/handshake/artifactsround30/README.md` → *The 2026-10-05 run*).

**Eight rows are `full-green` (2026-10-07, 10-12, 10-13, 10-16, 10-26, 10-28, 10-29 and
11-03), and every other row is `partial`.** The first met `0.7.100`'s gate. 0.8.1 needs
two `full-green` rows on at least two machines and two distros, and all eight are on one
machine and one distro, so the count toward it is one machine of two.
Recording the partials anyway matters: a ledger that held only successes would make
the denominator invisible. Each `full-green` row is one where K1 and K2 *could* have
failed and did not.

**How a row gets produced** is `docs/test-plan.md` **Part E** — the
failure-derived gate: the twelve defect classes that have actually bitten here,
how to tell a normal failure from a run that is not trustworthy at all, and what a
*pass* has to prove before it may be counted. It exists because of two counted
facts: every failure on both of the last two rig runs descended from a **single**
defect, and every defect that mattered this month was found on hardware with the
suite green throughout.

#### Moved from `CLAUDE.md` (2026-09-26): Read a step by what DEPENDS on it, not only by what it asserts — and a grade is a claim about what a check can CATCH, never about what the row is named

*Verbatim from `CLAUDE.md` at `f5305a7` (section How to stop shipping the next one), moved here when that file was trimmed to its rules and pointers. Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section.*

**Read a step by what DEPENDS on it, not only by what it asserts — and a grade is a claim about what a check can CATCH, never about what the row is named.** Two failures of the same reading, found in one pass and in opposite directions (2026-09-14). Acceptance section K4 was titled *"back to FLAC, the archival master"* and graded `ARCHIVAL` — the grade that can block a version — while containing a settings round-trip that section B does verbatim at the top of the file and section Q does verbatim at the bottom; it was graded on its **subject** rather than on what it can detect. That much was findable by reading the section. **The finding as first written was still wrong**, because it judged K4 by what it asserts and never asked what rested on it — the mirror of section G, which has no disc verb of its own and is tier 3 because `rig-check` grades **F's** log. Asking properly found the real hole: **section N — the whole-disc secure re-read, the accuracy claim itself — never asserted the format it rips in.** It inherits it from `rip_goal archival`; section L, whose entire job is proving a preset applies all of itself, checked that preset's effect on two other settings and **skipped `output_format`** while checking exactly that for the other two presets; and section M's comment asserted the protection in prose — *"the rip in section N runs on the restored default"*. K4 looked like the guard and was inert, because L reassigns the format twice within twenty lines of it. Nothing was broken (`GOAL_ARCHIVAL` carries `output_format="flac"`), and one preset-field change would have ripped the archival accuracy test to another format with every section green. Three things to carry: **(1)** of any step, ask *what rests on this having run* as well as *what does this catch* — a step can be load-bearing with no assertion and inert with a confident one; **(2)** **a prose claim that a protection exists is where to look hardest**, because it is exactly what stops anyone checking — this is *a comment where a check belongs* arriving as reassurance rather than as a `TODO`; and **(3)** when a table checks N properties of a thing and one row is missing, the missing row is not random — L covered the two presets nothing depended on and skipped the one that mattered.

*The 2026-11-16 wording, verbatim from `CLAUDE.md` at `3e2f194a` (How to stop shipping the next one), moved here from §5.bw's former list so the question has one home (R236, 2026-11-25):*

- **Read a step by what DEPENDS on it, not only by what it asserts — and a grade is a claim about what a check can CATCH, never about what the row is named.** Of any step ask *what rests on this having run* as well as *what does this catch*; **a prose claim that a protection exists is where to look hardest**; and when a table checks N properties of a thing and one row is missing, the missing row is not random. (`docs/testing.md` → *Acceptance tiers*.)

## 5C. The lesson→gate audit — how much of this file is actually enforced

**Run 2026-08-28, after the maintainer asked how to "gate or test for these
things moving forward, especially problems we've already solved".** Every §5
case above, every *"How to stop shipping the next one"* bullet, every Critical
rule and Code convention in `CLAUDE.md`, plus the existing suite's own vacuity
risk — **187 items**, each held to one question:

> Invent a concrete breaking change that violates this rule. Read the gate that
> supposedly covers it. **Would a named assertion fail?**

Not *"is there a test about this topic"*. This project has been caught out by that
distinction specifically — a detector that looked for a *mention* of a thread
rather than a *call* that stops one passed against the very bug it was written
for (§5.au). So a verdict of GATED required naming the assertion.

### The numbers

| | count | share |
|---|---:|---:|
| **GATED** — a named assertion fails on the breaking change | 54 | 29% |
| **PARTIAL** — a gate exists and the breaking change survives it | 69 | 37% |
| **UNGATED** — nothing would fail | 61 | 33% |
| genuinely needs a person or hardware | 3 | 2% |

And the figure that reframes the rest: **52 existing gates can be satisfied by
finding nothing** — present, green, passing on an empty population. That is
*more than the 54 that work*.

| area | gated | partial | ungated |
|---|---:|---:|---:|
| Critical rules | 17 | 6 | **10** |
| §5 case log | 17 | 11 | 3 |
| "stop shipping the next one" | 10 | 10 | 5 |
| Code conventions | 9 | 4 | 4 |
| mutation scope | 0 | 4 | **18** |
| property/fuzz targets | 0 | 11 | **12** |
| existing tests: vacuity risk | 0 | **19** | 1 |
| stateful / event-ordering | 0 | 4 | 8 |

### Two findings proved by construction, not argued

The value of the audit is that it did not stop at reading:

1. **`test_never_raises_contract.py` sweeps a hand-written 16-entry roster.** A
   new parser was added with a live `ValueError` on an unbounded `int()` — the
   exact defect that file exists for — and it **passed**. Its floor asserts
   `len(_PARSER_MODULES) >= 15`, which bounds the roster's *length*, not its
   *coverage*. The file's own comments admit this twice.
2. **A discarded `QDesktopServices.openUrl` passed all 4,679 tests** — and a
   live instance was already shipping (below).

### What it found in shipped code

- **A dead button.** The update dialog's *"Open the download page?"* → **Yes**
  discarded `openUrl`'s bool — the only signal that nothing on the system claims
  the URL — so on a desktop with no browser handler it silently did nothing.
  `ui/external_open.py` exists to prevent this and cites §5.o in its own
  docstring; it was applied at three call sites and a **fourth** was written
  without it. **§5.o landing on the module written to answer §5.o.**
- **A cubic hang on external input.** `ripper_identity._tag_matches` generated
  every contiguous run of hyphen-separated parts: O(n³) in the separator count,
  on a value read from the ripper's version banner and reached by every rip
  through `rip_report` and the EAC log emitter. Measured: 400 parts 0.11 s,
  800 parts 0.87 s, 1600 parts 7.1 s, **3000 parts 45 s**. Rewritten to iterate
  the small `wanted` set instead — 0.00007 s, with 90,000 generated tags
  agreeing with the original on every answer.
- **Sixteen `noqa: N802` markers suppressing a rule that was never enabled**, so
  five genuine framework overrides had never acquired one: nothing ever asked.
- **Nine modules without `from __future__ import annotations`**, which Critical
  rule #10 requires of all of them.

### The lesson the audit taught about itself

An interim tally at 8 of 12 agents read *54 gated / 31 partial / 22 ungated*,
and was quoted as "roughly a fifth is unenforced". The complete run is **61
ungated — a third**. GATED stayed frozen at 54 while the other columns nearly
tripled: the agents that finished first finished first *because* their subjects
were already covered.

That is **§5.ao** — *a number read from a run still in flight is the fast tail,
not the range* — reproduced by the audit written to check whether §5.ao was
enforced, and quoted anyway by someone who had just written the warning down.
Knowing the trap does not help if you cite the figure regardless. **Close the
population before quoting it, or put the qualifier inside the number.**

### Where the rest lives

Every UNGATED and PARTIAL item carries a concrete breaking change, a proposed
gate and an effort estimate (**72 small, 51 medium, 7 large**). They are filed
in `TASKS.md` rather than left here, because a list of known gaps inside a
testing document is exactly the *"comment where a check belongs"* this section
is about. The gates written on the day are
`tests/test_critical_rules_are_enforced.py` and
`tests/test_mutation_audit_can_report_its_own_absence.py`.

## 6. Definition of Done (testing) — paste into every PR

- [ ] New/changed behaviour has tests across the relevant **tiers** (§3) — at
      least happy-path + one edge + one unexpected.
- [ ] Any **bug fixed** has a regression test that fails without the fix.
- [ ] New **parser of external output** has a property-based never-raises test.
- [ ] New **external call** has a fault-injection test (timeout / non-zero /
      malformed) asserting a loud, graceful failure.
- [ ] New **user/config input** is validated in `settings_validation` (type +
      range + chars + format), the **completeness meta-test** still passes, and a
      new `Config` field has both a `validated_field_names()` entry and a
      `_BAD_VALUES` entry. New **dependency call** or flag is recorded in
      [dependency-contracts.md](dependency-contracts.md) and captures the tool's
      stderr to the log on failure. — *CLAUDE.md: validate every input & output*
- [ ] New **rip-report section/field** is populated by `build_report` and the
      report **completeness meta-test** (`test_rip_report_completeness.py`) still
      passes — a new field cannot ship un-serialized. — *CLAUDE.md: validate every
      input & output*
- [ ] **Before a RELEASE tag (not merely a merge): an adversarial review of the
      release diff.** Not a general nicety — the measured reason. On 2026-08-18 a
      25-agent review of a diff with a **green suite, a green typecheck and ten green
      CI checks** raised 20 findings and confirmed 14, three of them blocking, and two
      of the three would have reached an **archival record**: a build stamped
      `unapproved` after the app said it was approved, and a repair path that could
      never succeed for the population it was written for. None was visible to the
      suite, because each lived in a *relation between* two individually-correct places
      (§5.al) — and the suite tests modules. So the gates in `release.yml` are
      necessary and not sufficient: they check that everything ran and passed, which is
      a different claim from *the change is right*.
      Prompt it to **refute**, require every finding to name what it ran, and verify
      each one yourself before acting — *"a correction that arrives as 'you got this
      wrong' is not pre-verified"*. And read an empty result carefully: a pass and *"the
      review could not run"* look identical from the outside, which is exactly what
      happened to the follow-up pass the same day (§5.aj's family, arriving through the
      tooling). Apply **S-14** to what it finds — a real defect is an argument for
      fixing it, not automatically for holding the release.
- [ ] `ruff check` + `ruff format --check` clean.
- [ ] `mypy` clean (the gating CI `typecheck` job; strict def-typing over the package, `scripts/` and `build/*.py`).
- [ ] Coverage gate passes; gate not lowered.
- [ ] If the change touches hardware-only behaviour, [test-plan.md](test-plan.md)
      has a new/updated checklist item.
- [ ] **No copyrighted media staged** — no audio file (`.flac`/`.wav`/`.mp3`/…)
      in the commit, even a temporary test fixture. — *CLAUDE.md Critical Rule #8*
- [ ] `CHANGELOG.md` `[Unreleased]` has a bullet for the change, **in the same
      commit** (CI enforces this; a pure historical-record commit opts out with a
      `[skip changelog]` line of its own in the commit message — and *only* a
      historical-record commit: contributor/CI-facing changes are **not** exempt,
      maintainer ruling 2026-07-21). — *CLAUDE.md Critical Rule #7*
- [ ] **At session end:** `docs/session-log.md` has a newest-first entry, and any
      durable lesson has been **graduated** to its home (CLAUDE.md / `PLANNING.md`
      KDD / [architecture.md](architecture.md) / this file) — not left only in the
      log. — *CLAUDE.md Critical Rule #7*
- [ ] A change that **closes or creates a user-facing gap** (UI, UX, User Guide,
      README, docs, a procedure, accessibility, packaging) updates its row in the gap
      list, [ux-design-principles.md → *Gap backlog*](ux-design-principles.md), and
      its TASKS row, **in the same commit**; `tests/test_gap_list_is_current.py` holds
      the two to each other. — *the owner, 2026-12-05: "on a list to keep updated"*

## 7. Commands

![Where the tests run, in three columns. On your machine, python3 scripts/check.py runs lint (ruff check), format (ruff format --check), types (mypy) and tests (pytest) with the coverage floor. CI, on every push and pull request, runs the test job on each supported Python, with the coverage floor on the newest and a floor on the number of tests collected; ui-conformance once; and lint, typecheck and the rest of the ruleset's required checks, read live. Beyond the gate: the weekly mutation sweep, scripts/mutation_sweep.py, which never gates a merge; scripts/revert_probe.py, which reverts a fix and runs its tests and answers detected, VACUOUS, REFUSED or NO EVIDENCE; and real hardware, the Full acceptance run, the only run that counts as evidence.](diagrams/test-gates.svg)

*Generated, never drawn by hand: `python3 scripts/emit_diagrams.py` (`scripts/diagramgen/workflow.py`); `check.py`'s gate names and coverage floor and CI's Python versions are read from `scripts/check.py` and `ci.yml` (the collected-tests floor is named by its file, not its number, which rises with nearly every change), and `tests/test_diagrams.py` fails while the committed file is stale.* In words: run `scripts/check.py` before a push; CI runs the same gates on every supported Python with the two floors; mutation testing, revert probes and the hardware run answer what a green suite cannot.

```bash
# Fast local loop (no coverage overhead):
pytest

# Exactly what CI's coverage leg enforces (parallel, branch coverage + gate):
pytest -n auto --cov=platterpus --cov-report=term-missing --cov-fail-under=93

# Property tests only (more examples for a deeper sweep):
pytest tests/test_parsers_property.py --hypothesis-seed=random

# Test-quality audit (slow; runs weekly in CI via mutation.yml, never a gate).
# One leg, exactly as CI runs it — the workflow's matrix lists every target,
# its tests and its floor:
python3 scripts/mutation_sweep.py --target src/platterpus/verdict.py \
    --tests tests/test_verdict.py --limit 40 --min-checked 30
```

Install the test tooling with the dev extra: `pip install -e ".[dev]"`
(brings in `pytest`, `pytest-cov`, `pytest-xdist`, `hypothesis`,
`cyclonedx-python-lib`, `ruff`, `mypy` and `pip-audit`; the list is `pyproject.toml`'s
`dev` extra).

**After filing a lap or editing a handshake record, run every test that reads
one, not a hand-picked few** (2026-12-17 and 2026-12-19): about sixty-six test
files read the laps, and a hand-picked set missed the one that pins each lap's
build under test, which turned CI red after a merge.

```bash
pytest -n auto $(grep -l 'inbound' tests/*.py) tests/test_standing_status_is_current.py
```

**A property test that fails once and then passes is a finding, not a flake**
(TASKS R393): `hypothesis` reaches a value like infinity only sometimes, so a
never-raises test that failed in one run has found an input; pin that input as
a plain test before calling the failure noise.

**A test that fails only beside other tests, or only on a busy machine, has a cause
to find** (TASKS R406 and R187, 2026-12-24). Four such failures passed when run again
and had been put down to load. Each had its own cause, and each could be reproduced on
demand once the right question was asked:

- **What does the process still hold from the test before?** `config.load` keeps the
  settings it reset in a list the whole process shares, and the next test's window
  showed them as a box. Run the suspect straight after a test that touches the same
  module, with `-n0`. `tests/conftest.py` now empties that list after every test.
- **Does the test find its subject by looking around?** The smoke test took the first
  main window Qt listed, which one run in three or so was a hidden one an earlier test
  had left. It now takes the window that was not there before. `deleteLater()` alone
  leaves a window alive until some event loop runs: use `conftest.destroy_window`.
- **Does it wait for a length of time, or for the thing?** A fixed 0.3 s is one pass of
  the event loop when the first pass takes 0.35 s. Wait for the condition, with a bound.
- **Does one test carry the whole file's work?** The conformance matrix was built inside
  the first test that asked for it, 246 s with four workers on an idle machine, against
  `faulthandler_timeout`'s 300 s, which ends the worker and reads as a crash. A test
  is now one condition with every rule applied to it, and none needs a second one.

And a timing check judges a RATIO far enough apart that a slowed core cannot cross it:
`tests/test_regex_bounded_time.py` confirms a suspect at 16 times the length, where a
linear pattern reads 16x, a quadratic one 256x, and the line is at 64x.

**Before reading a local failure as the code's, ask whether the machine's own tools
played their part** (2026-12-21). In a cloud session whose `rm` is a guard that
refuses `rm -rf`, the 11 tests of `tests/test_install_script.py` fail with *install.sh
left its temp dir behind*: they link the session's `rm` into the script's `PATH`, and
`install.sh`'s cleanup trap runs `rm -rf`. They failed the same way on an unchanged
`main` and passed in CI, which has no such guard. Check a failure like this on the
unchanged default branch first, never work around the guard, and let CI judge.

### Moved from `CLAUDE.md` (2026-09-26): the test-command notes in full

*Verbatim from `CLAUDE.md` at `f5305a7` (Project operations → Test commands), moved here when that file was trimmed to its rules and pointers. Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section.*

`CLAUDE.md` keeps each command and a one-line purpose; the reasons below are why each command exists and what it refuses.

- **`python3 scripts/check.py` — run this, not an ad-hoc pipeline.** One command for every gate CI runs (`lint`, `format`, `types`, `tests` + the coverage floor), reporting each one's **real** exit code in a final table, with complete output in `.check-logs/`. `--only lint types` for a subset, `--no-coverage` for a faster suite run. It exists because `pytest … | tail` reports *tail's* status — a run with real failures prints `0` — which has been got wrong four times across two sessions **with the warning already written in this file**. So the fix is a command that never needs a pipe, rather than a rule to remember while typing one. A failed `tests` gate ends with every failing test by name, read from the full output, because the printed excerpt keeps only its head and tail: on 2026-12-16 four real failures sat in its cut middle, and a grep of the printed output reported the run clean apart from the expected ones. It also refuses to call a `tests` run green if `.pytest-session-complete` is missing (the truncated-run shape that once marked CI green at 76%), and treats a timed-out gate as *no verdict*, never a pass. Before the suite runs it says when the clone is shallow or its `origin/main` is behind the remote's, and names the fetch that fixes it. A fresh cloud session starts that way, and there ten reachability tests fail for laps that are fine (2026-09-29). It only warns and changes no verdict. A cloud session can also replace `rm` with a guard that refuses `rm -rf`; there `tests/test_install_script.py` fails its *left its temp dir behind* assertion for an `install.sh` that is fine, because the script's cleanup was refused (2026-11-25, `command -v rm` names the guard). Judge those tests from CI. If you do pipe something, read the status with `${PIPESTATUS[0]}` or `set -o pipefail`.
- **Compute a handshake round digest:** `python3 scripts/round_digest.py <round> [--exclude <lap.md>] [--show-rows]` — the `HANDSHAKE-ROUND-DIGEST` field, using **the cyanrip fork's method**, adopted in round 15 lap 4 after theirs was shown better on the axis that matters. Ours hashed our *inbox* only, so it could never disagree about anything we sent — the one case the field exists to catch. Covers **both directions**. Built from their written spec rather than their code and verified against both values they published, which is why `tests/test_round_digest.py` pins those numbers: two implementations agreeing is weak evidence when they share an ancestor, and strong evidence when they do not. Refuses an `--exclude` that matches **nothing** *or* **more than one** file — the second produces a digest over the wrong population **at the same lap count**, which is the version that gets believed.
  **`--check`** reads every lap's declared `HANDSHAKE-ROUND-DIGEST` in a round, head-first (the value is the leading token sequence and prose after it is ignored, the fork's rule from their round 22 lap 5 §H2), recomputes it over the laps that lap's writer held, and exits 1 on a mismatch or on a declaration that names `sha256/16`, shows a digest, and cannot be read. It exits 0 only when at least one declaration was compared and every one reproduced: 2 when the round has no laps, and 3 when no lap declares a digest (the summary says "NOTHING CHECKED"), because a gate that finding nothing satisfies is decoration (2026-09-28). Before it existed, every digest agreement we reported was compared by eye. **Announcing a lap changes its bytes** (the `READY-TO-READ` line), so a lap whose digest covers an earlier lap of ours must be computed after that lap is announced: round 28 lap 7's was first computed over lap 6 held, and `--check` caught it before either was committed (2026-09-28). `tests/test_round_digest.py` reads the whole record since round 15 and lists the two declarations that do not reproduce, each with its verified reason.
- Mutation testing (test-quality audit) runs **weekly in CI** (`.github/workflows/mutation.yml` — non-blocking, never gates a merge) with **`scripts/mutation_sweep.py`, ours**, one matrix leg per trust-bearing module, each with its own measured `--min-checked` floor. The workflow's matrix is the authority for the list and the floors; `tests/test_mutation_audit_can_report_its_own_absence.py` holds the required modules as a ratchet (fifteen on 2026-09-25: the verdict, the CTDB CRC/decode/TOC/diagnosis, the three log parsers, the EAC log export, the cyanrip argv chokepoint, the handshake approval, the ripper identity, naming, the rig check and settings validation) and pins the command below to a real leg. Run one leg locally the way CI does, e.g. `python3 scripts/mutation_sweep.py --target src/platterpus/verdict.py --tests tests/test_verdict.py --limit 40 --min-checked 30`. *(This bullet named `mutmut` and a three-path scope until the 2026-09-22 document audit — seventeen days after `mutmut` was retired, and contradicting the CI/release bullet above it in the same file.)*

*The 2026-11-16 wording, verbatim from `CLAUDE.md` at `3e2f194a` (Project operations → Test commands), moved here from `docs/architecture.md` §6.5 so the subject has one home (R236, 2026-11-25):*

- **`python3 scripts/check.py` — run this, not an ad-hoc pipeline.** One command for every gate CI
  runs (`lint`, `format`, `types`, `tests` + the coverage floor), reporting each one's **real** exit
  code in a final table, with complete output in `.check-logs/`. `--only lint types` for a subset,
  `--no-coverage` for a faster suite run. A `pytest … | tail` reports *tail's* status, so never read
  a verdict through a pipe; if you do pipe something, read the status with `${PIPESTATUS[0]}` or
  `set -o pipefail`. (What it refuses, and why it exists: `docs/testing.md` §7.)
- `pytest` from repo root (no env vars needed — `pyproject.toml` sets `pythonpath = ["src"]`)
- **What CI enforces:** every test on a **Python 3.12–3.15 matrix**, each leg in parallel
  (`pytest -n auto`, pytest-xdist), and branch coverage with a hard floor —
  `--cov=platterpus --cov-report=term-missing --cov-fail-under=93` — **on the 3.14 leg**
  (maintainer, 2026-09-26: 3.14's `sys.monitoring` tracer is the fast one, and 3.11–3.13 paid most
  of their time for coverage; 3.11 left the matrix on 2026-11-02, KDD-46). The gate **ratchets up, never down** (91 until 2026-10-27, raised to
  the measured 93.28%). Each leg also fails if it collected fewer tests than
  `tests/collected-tests-baseline.txt`, which is raised in the change that adds tests. A bare local
  `pytest` stays serial; `scripts/check.py` passes `-n auto` like CI.
  **Because the workers share one folder, a test never writes into the package or the repository**: it
  copies what it needs to `tmp_path` and points every reader at the copy. A test that ran the rig-script
  generator for real rewrote blocks other workers were reading, and they saw half-written files (TASKS R370).
- Property-based tests (parsers never crash on any input): `pytest tests/test_parsers_property.py`
  (needs `hypothesis`, in the `dev` extra).
- **Prove a test isn't vacuous:** `python3 scripts/revert_probe.py <spec.json>` — applies a revert,
  runs the named tests, restores, and reports `detected` / `VACUOUS` / `REFUSED` / `NO EVIDENCE`.
  Use it instead of hand-reverting: it proves the edit *landed* (anchor unique + file hash changed)
  and distinguishes a collection error from a real failure, which hand-checks have got wrong four
  recorded times. `expect: "unaffected"` asserts the opposite — that a test does *not* depend on the
  reverted line. Spec format is in the script's docstring; exits non-zero unless every revert
  behaved as expected.
- **Judge a commit's checks (the `steward` skill, DRAFT, `.claude/skills/steward/SKILL.md`):**
  `python3 scripts/pr_steward.py --pr <N>` or `--sha <merge sha> [--logs]` — `GREEN` / `FAILED` /
  `PENDING` / `BLOCKED` / `CANCELLED` (exit 0 / 1 / 2 / 3 / 4; 5 when the API cannot be read),
  from the ruleset's required checks and the commit's runs, never a count copied into a loop.
  After every merge, judge `main`'s merge commit, `appimage.yml` included.
- **Compute a handshake round digest:**
  `python3 scripts/round_digest.py <round> [--exclude <lap.md>] [--show-rows]` — the
  `HANDSHAKE-ROUND-DIGEST` field, by **the cyanrip fork's method** (adopted round 15 lap 4), over
  **both directions**; `tests/test_round_digest.py` pins their published values. It refuses an
  `--exclude` that matches **nothing** *or* **more than one** file. (`docs/testing.md` §7.)
- Mutation testing (test-quality audit) runs **weekly in CI** (`.github/workflows/mutation.yml` —
  non-blocking, never gates a merge) with **`scripts/mutation_sweep.py`, ours**, one matrix leg per
  trust-bearing module, each with its own measured `--min-checked` floor. The workflow's matrix is
  the authority for the list and the floors;
  `tests/test_mutation_audit_can_report_its_own_absence.py` holds the required modules as a ratchet
  and pins the command below to a real leg. Run one leg locally the way CI does, e.g.
  `python3 scripts/mutation_sweep.py --target src/platterpus/verdict.py --tests tests/test_verdict.py --limit 40 --min-checked 30`.
  (`docs/testing.md` §7.)
- **Testing strategy + the rules every change is held to live in
  [`docs/testing.md`](testing.md)** (the trophy + hardware gate, the five-tier case taxonomy,
  and the Definition of Done). **Institutional rule: every shipped bug gets a regression test in the
  same PR as the fix; every new parser of external output gets a property-based "never raises"
  test.**

## 8. Sources

- [Testing Trophy & integration-first strategy](https://dev.to/craftedwithintent/understanding-the-testing-pyramid-and-testing-trophy-tools-strategies-and-challenges-k1j)
- [Hypothesis — property-based testing](https://hypothesis.readthedocs.io/)
- [pytest-qt — Qt GUI testing](https://pytest-qt.readthedocs.io/)
- [Golden/snapshot testing options](https://pypi.org/project/pytest-golden/)
- [Mutation testing with mutmut](https://johal.in/mutation-testing-with-mutmut-python-for-code-reliability-2026/) — background on the technique; `mutmut` itself was retired 2026-09-05 (see §4)

---

*Last updated for Platterpus v0.7.144.*
