# Architecture & Contributor Guide

> **Who this is for.** Anyone — not just the original author — who wants to
> understand, extend, or safely change Platterpus. It explains *how the
> pieces fit*, *the patterns to follow* (with the **why** and the hard-won
> lessons behind them), and *where to plug new things in*.
>
> Read it alongside its companions, each of which owns a different slice so
> nothing is stated twice:
> - **[`../CLAUDE.md`](../CLAUDE.md)** — the *locked* contract: code
>   conventions, critical rules, deviation policy. If anything here ever
>   conflicts with CLAUDE.md, **CLAUDE.md wins**; this guide explains and
>   expands those rules, it does not override them.
> - **[`../PLANNING.md`](../PLANNING.md)** — the module map and the keyed
>   design-decision log (KDD-01 onward — see `docs/README.md` for the current range): the "why is it like this?" record.
> - **[`testing.md`](testing.md)** — the testing strategy, taxonomy, and
>   Definition of Done.
> - **[`session-log.md`](session-log.md)** — the dated chronology of how each
>   lesson here arose.

## 1. What this program is

A Linux desktop GUI (PySide6 / Qt6) that drives the `cyanrip` audio-CD ripping
CLI to produce EAC-equivalent, archival-quality FLAC rips. The GUI itself never
rips: it shells out to a host-exported `~/.local/bin/cyanrip`, which
transparently enters a Distrobox container named `ripping` to do the work.
**This routing is non-negotiable** (see
`CLAUDE.md` Critical Rule #3) — the GUI is an orchestrator and a user
interface, not a ripper.

![The route from Platterpus to cyanrip. On the host, Platterpus builds the rip's command, which assert_metadata_lookup_disabled refuses unless the ripper's own lookup is off (-N), and starts ~/.local/bin/cyanrip, the host export of the container's ripper. That enters the Distrobox container named ripping, where the fork's cyanrip reads the CD drive and writes the rip folder on the host's disk. MusicBrainz, the Cover Art Archive and CTDB are asked by Platterpus on the host, never by the ripper. The one exception to the route: cancelling a rip may stop the reader inside the container, and only when the host saw none.](diagrams/seam-route.svg)

AccurateRip is not in the services box on purpose: its verification happens in the
rip, inside cyanrip, as the sketch this picture replaced said; the app's own reads
of the AccurateRip database (`adapters/accuraterip_db.py`, for a repaired track)
come after the rip.

*The picture is generated, never drawn by hand: `python3 scripts/emit_diagrams.py`
(`scripts/diagramgen/contributor.py`), and `tests/test_diagrams.py` fails while the
committed file is stale. Its words for the container, the host export and the
chokepoint are read from the code that defines them. It replaced an ASCII sketch
of the same route on 2026-12-16 (TASKS R316). How to add a picture: §4, "Add a
picture".*

## 2. The layers (and the dependency direction)

Dependencies point **downward** only — UI depends on workers/adapters,
adapters depend on nothing in the UI. Keep it that way; it's what makes the
pieces independently testable and replaceable. One pair meets both ways: the adapters
ask `deps/fork_source.py` which ripper build is installed and which flags it takes, and
one probe in `deps/` (`ripper_wrapper_probe.py`) uses the cyanrip adapter, importing it
inside the function, which keeps the two from importing each other at start-up.

| Layer | Package | Responsibility | May import |
|-------|---------|----------------|------------|
| **UI** | `ui/` | Qt widgets, dialogs, the main window. *No business logic, no blocking I/O.* | workers, adapters, parsers, deps, `ctdb/`, `old_rip/`, the Qt-free modules, config; the script windows also import `uiscript/` |
| **Workers** | `workers/` | `QObject`s that run slow work (network, subprocess) off the GUI thread and emit results as signals. | adapters, parsers, deps, `ctdb/`, `old_rip/`, the Qt-free modules |
| **Adapters** | `adapters/` | The *only* code that talks to an external tool/service (cyanrip, metaflac, MusicBrainz, Cover Art Archive, CTDB, AccurateRip). Thin, swappable. | parsers, the Qt-free modules, `ctdb/`'s value types, deps (which build is installed, which flags it takes), stdlib; nothing with Qt |
| **Parsers** | `parsers/` | Turn external tool output (rip logs, disc info) into typed dataclasses. Pure, never raise. | stdlib, and the Qt-free line readers and value types at the top level (`safe_int`, `disc_mcn`, `pregap_search`, …); never Qt. *2026-11-25 audit: those line readers belong in `parsers/`, TASKS R232* |
| **Deps** | `deps/` | The single dependency self-management subsystem (detect → install → guide) and the host bootstrap/teardown engines. | adapters, the Qt-free modules, stdlib |
| **Domain** | `ctdb/` | Backend-independent CTDB verify and repair (TOC math, PCM decode, CRC, the repair arithmetic). No Qt. | adapters, parsers, deps, the Qt-free modules, stdlib |
| **Domain** | `old_rip/` | *File → Check an old rip…* (R204): checks FLAC files already on disk against AccurateRip and CTDB. No Qt; its worker and window are in `workers/` and `ui/`. | adapters, `ctdb/`, parsers, the Qt-free modules, stdlib |
| **Scripting** | `uiscript/` | The test-script language: its verbs, its test blocks, and the runner that presses the real window's buttons one step per event-loop turn (§3.10). It uses Qt, because it drives the GUI. | everything but `app.py` |
| **Qt-free domain modules** | The flat top level, 222 modules on 2026-12-24 (148 on 2026-11-25), all but seven of them without Qt (`verdict.py`, `rip_report.py`, `parity.py`, `rip_compare.py`, `naming.py`, `settings_validation.py`, …) | One pure, Qt-free concern each (verdicts, reports, parity, naming, validation, timing, …). **The canonical per-module map is PLANNING.md §2** — look there, not here, for what each does. | parsers, adapters, stdlib |
| **Core** | `config.py`, `paths.py`, `logging_setup.py`, `app.py`, `composition.py` | Config schema, well-known paths, app entry, and the composition root. | everything (composition) |

![The layers of Platterpus's code, top to bottom: ui/ (the windows, the dialogs and MainWindow's mixins, where only the GUI thread touches a widget and nothing blocks) calls workers/ (one QObject per slow job, on its own QThread, its results coming back as queued signals), which calls adapters/ (the only code that runs an external tool: RipBackend, which cyanrip's adapter fills, MusicBrainzClient, transcode.py for every derived format, and the rest), which runs the external programs and services (~/.local/bin/cyanrip, ffmpeg, flac and metaflac; MusicBrainz, the Cover Art Archive, CTDB and AccurateRip). Beside them: app.py and composition.py build every adapter once and hand it in, so a test can hand in a fake; deps/ with DependencyManager is the one place that checks a tool is there and new enough; parsers/ turn a tool's text into dataclasses with named-group patterns and never raise.](diagrams/code-layers.svg)

*Generated, never drawn by hand: `python3 scripts/emit_diagrams.py` (`scripts/diagramgen/code_map.py`); the package names are checked against the folders, and the adapter, client, manager and builder names are read from the code, and `tests/test_diagrams.py` fails while the committed file is stale.* In words: a slow job goes down from the window to a worker to an adapter to the program; the composition root builds the adapters, `deps/` checks the tools, and `parsers/` reads their output. The table above lists every import each layer may make; the picture shows the usual path.

`app.py` is the **composition root**, with the reusable construction logic in
`composition.py`: `build_backend(cfg)` (constructs the sole cyanrip backend — KDD-18 — + the
host-exported-path fallback) and `build_musicbrainz_client()`. `app.py` injects
everything into `MainWindow`; `preflight.default_context()` (the `--doctor`
diagnostic) builds the *same* adapters through the *same* helpers, so the GUI and
the doctor can never diverge. Nothing else should construct adapters — inject
them, so tests can pass fakes.

> **Code style** (type hints, naming, ~300-line module heuristic, heavy
> intent-comments, no clever metaprogramming) is owned by `CLAUDE.md`
> *Code conventions* — follow it there; it isn't restated here.

## 3. Patterns you must follow

Each pattern below is the **single canonical home** for that topic. Other
docs (and KDDs) link here rather than restating.

### 3.1 Adapter layer for every external tool (Critical Rule #1)
Every call into an unmaintained or external dependency goes through a thin
adapter behind an interface, so a future replacement is a one-file swap, not
a codebase-wide rewrite. Currently flagged unmaintained:
`python-musicbrainzngs`, and `appimage-builder` (if ever reached for) — see
Critical rule #1 and the `DEPENDENCIES.md` table.

The pattern (designs in [`../PLANNING.md`](../PLANNING.md) §5–§6):

- Define an **abstract base class** describing *what the GUI needs*, in our
  own vocabulary (`RipBackend`, `MusicBrainzClient`, `CTDBClient`). The
  GUI depends only on the ABC.
- Provide a **concrete implementation** that wraps the real tool/library
  (`adapters/cyanrip_backend.py` — the sole backend today, KDD-18; a second
  could slot in behind the same ABC, which is exactly how the previous backend
  was replaced).
- **Inject the adapter** at construction so tests pass a fake — no real
  binary, network, or drive in the suite.
- Keep the ABC surface *minimal and capability-shaped*. Optional capabilities
  (e.g. `analyze_drive()` / `find_offset()`) default to `NotImplementedError`
  so fakes and alternative backends still construct.

Design the interface around the *consumer's* needs, not the wrapped library's
shape — that's what makes the dependency swappable. **Never** call an external
tool from a widget; **never fork an unmaintained tool to carry it yourself**
(KDD-18) — write an adapter.

### 3.2 Never block the GUI thread (this caused real bugs — internalize it)
Anything that can take more than a few milliseconds — `subprocess.run`,
network I/O, large-file hashing/copying, `thread.join()`, `QThread.wait()`,
`kbuildsycoca6`, even a "best-effort" shell-out — freezes the event loop. A
frozen loop means the window shows "Not Responding" and ignores *every* click
(including Cancel and the X) until it returns.

Two sanctioned tools:
- **Need the result?** A `QObject` worker moved to a `QThread` (or a daemon
  `threading.Thread` that reports back via a queued signal). The result
  arrives as a signal — cross-thread connections are delivered on the GUI
  thread. See `workers/` and the `_start_*` methods.
- **Don't need the result?** Fire-and-forget:
  `subprocess.Popen(argv, stdout=DEVNULL, stderr=DEVNULL, start_new_session=True)`
  and return immediately. This is how the menu-cache refresh
  (`appimage_integration._default_refresh`) and the GNOME `gio` trust-marking
  (`_mark_trusted`) run.

When reviewing a diff, ask: *if this line ran on a stalled network or a cold
container, would the window freeze?* If yes, it belongs in a worker or a
fire-and-forget `Popen`.

**Opening a device is on that list, `O_NONBLOCK` or not** (2026-12-27, TASKS R428).
The media poll opened the drive on the GUI thread every 2.5 s, on the reasoning
that a non-blocking open returns promptly. It usually does. Linux's `sr_open` and
`sr_block_ioctl` (`drivers/scsi/sr.c`) wait with no time limit while the kernel
recovers a failed link, and for a lock that another program's drive command holds,
so a drive on a failing cable could freeze the window exactly when it had
something to say. Read in the kernel's source, not reproduced on a drive. The
question is asked on a thread now (`tray_reading.py`). **Moving a check off the
GUI thread splits one moment into two**, and everything that one moment used to
guarantee has to be said again: here, that the conditions still hold when the
answer lands (`TrayPollMixin._tray_answer_may_be_used`), that nothing better was
learned meanwhile (`MediaWatcher.generation`), and that the app is not holding the
drive when it is freed (`tray_reading.once_closed`).

> **Post-mortem (2026-06-13), worth re-reading before any UI change.** The
> in-app updater went "Not Responding" frozen at 100% for minutes; Cancel did
> nothing and the X took ages. Root cause: the post-download menu
> re-integration called `kbuildsycoca6` via `subprocess.run(timeout=30)` **on
> the GUI thread**. The same anti-pattern lurked in `_mark_trusted` (a 15 s
> `gio` call) and the launch dependency probe (the ripper's `--version`, which
> enters the container). All three were the *same class* of bug.

![A slow job, off the GUI thread, in two lanes. 1, on the GUI thread: build the worker, a QObject, never a QThread subclass, move it to a QThread and start it (start_worker_thread). 2, on the worker's thread: the job runs, its program started with subprocess.Popen(argv, start_new_session=True), never shell=True. 3, back on the GUI thread: its signals arrive queued, connected to bound methods, never a lambda, and only this thread touches a widget. A warning: to cancel, the GUI thread calls worker.cancel(), which kills the program's whole process group, and a cancel that only sets a flag the blocked call never reads is a false promise. Below it, on close, each worker thread in turn through stop_thread: cancel() first; then quit(), which reaches only a thread in its event loop; then a wait out of one ShutdownDeadline, one budget for every worker together; and a thread still running is abandoned with its reference kept. Then, once, after app.exec(), the exit work runs, and hard_exit leaves without teardown if any thread was abandoned.](diagrams/worker-threads.svg)

*Generated, never drawn by hand: `python3 scripts/emit_diagrams.py` (`scripts/diagramgen/code_map.py`); `start_worker_thread`, `stop_thread`, `ShutdownDeadline`, the shutdown budget and the `hard_exit` call are read from `workers/__init__.py` and `hard_exit.py`, and `tests/test_diagrams.py` fails while the committed file is stale.* In words: the job runs on its own thread and talks back only by signals; a cancel kills its program's whole process group; and a close stops each worker in turn, cancel then quit then a wait from one shared budget, abandoning (never dropping) a thread that will not stop.

Worker mechanics, all demonstrated in `workers/`:

- **Worker-object + `moveToThread`, not `QThread` subclassing.** A `QThread`
  instance lives in the thread that *created* it, so slots on a `QThread`
  subclass run in the wrong thread. Put the work in a `QObject` worker and
  `moveToThread()` it. See `RipWorker`, `MusicBrainzWorker`, `DriveSetupWorker`.
- **Never touch widgets from a worker thread.** Communicate results back via
  **signals** (delivered as queued connections on the GUI thread). The worker
  emits `progress`/`status`/`finished`; the GUI updates widgets in the slots.
- **Connect a cross-thread signal to a *bound QObject method*, never a lambda
  or free function.** Qt picks the connection type from the *receiver*: a slot
  with no QObject context (a `lambda`, a module function) defaults to
  **DirectConnection**, so it runs on the **emitting** (worker) thread — even
  though you wired it from the GUI thread. A bound method of a GUI-thread
  `QObject` gets AutoConnection → QueuedConnection → runs on the GUI thread.
  This bit us: the launch dependency check connected `worker.finished` to a
  lambda, so `_apply_dependency_report` (which builds resolver dialogs) ran on
  the worker thread, creating widgets off the GUI thread ("QObject::setParent:
  ... in a different thread"). Fix was `worker.finished.connect(self._on_…)`
  with a bound method; stash any per-call state on `self`. The app-startup
  smoke test (`tests/test_app_smoke.py`) now fails on any cross-thread Qt
  warning so this class of bug can't come back silently. **It bit us a SECOND
  time (2026-06-27): the in-app *update installer* wired `progress`/`status`/
  `finished` to closures + a lambda, so the progress-dialog updates and the
  restart `QMessageBox` ran on the worker thread and *deadlocked* the window
  ("Not Responding").** Same fix (bound methods; dialog stashed on
  `self._install_dialog`). When adding ANY worker, grep
  `worker.*\.connect\((lambda|<a local def>)` before you ship — the rule is easy
  to forget at a new call site.
- **Long, non-cancellable post-rip work → daemon thread + queued signal, NOT a
  `closeEvent`-joined `QThread`.** The deterministic-cleanup rule below assumes
  you can bound-wait the thread at close. When you *can't* — CTDB verify and
  PCM decode can run far longer than any sane `wait()` timeout — don't put it on
  a `QThread` you join in `closeEvent`: if the window closes mid-run, you either
  block the close or **destroy a running `QThread`, which aborts the app**. Use
  a daemon `threading.Thread` that reports back via a queued signal (e.g.
  `ctdb_verify_done`); daemon threads die with the process and are never joined
  on close. The post-rip tagging/cover-art/CTDB chain runs this way. (When
  several steps touch the *same* files — tagging and cover-art both rewrite the
  rip's FLACs — run them **sequentially on one thread**, in a fixed order, not in
  parallel, to avoid a same-file race. The transcode runs after both, so it reads
  the final tagged-and-arted files; only the extras made from the kept FLACs, such
  as the whole-disc image, run after it.)
- **Work that must finish after the window has gone → exit work** (`exit_work`,
  2026-09-30). The one case where a daemon thread dying with the process is
  wrong: stopping the ripper after a quit mid-rip. cyanrip needs up to a read's
  length to act on SIGTERM and write the end of its log, and a daemon thread the
  interpreter kills part-way through leaves it holding the drive after the app
  has gone. Waiting on the GUI thread froze the window instead. So `closeEvent`
  hands the stop to `exit_work.start`, the window closes at once, and `app.main`
  calls `exit_work.wait()` after `app.exec()` returns and before `hard_exit`
  decides how to leave. The wait is bounded by each job's own budget. The work
  must be thread-safe, and no slot can fire into the window during it, because
  the event loop has already ended. Use it only for work whose absence would
  leave something outside the process wrong. Anything that only reports back
  belongs on a daemon thread and a queued signal, as above.
- **Post-rip work that WRITES the master → a `QThread` worker whose `cancel()`
  kills every child, one `KillableJob` per job** (the automatic CTDB repair,
  2026-11-05, TASKS R133; `workers/ctdb_repair_worker.py`,
  `ui/main_window_ctdb_repair.py`). The daemon pattern above is for work that
  only *reads*: dying with the process loses nothing. A step that rewrites the
  archival master must be stoppable on demand instead, so it runs on a `QThread`
  stopped in `closeEvent` (`stop_thread(thread, worker, deadline=…)`), and every
  child it runs goes through ONE `killable.KillableJob`: a `KillableCommand`
  whose cancel also refuses every *later* run, because a job of a dozen
  `flac`/`metaflac` runs would otherwise carry on with the next one after a
  cancel that landed between two of them. A SIGKILL is safe only because every
  child that writes, writes a hidden candidate the step deletes on failure; the
  original is replaced by a link and a rename in Python, with no child to kill.
  Three more things the repair needed, each general: **(1)** the decision that
  a step will follow is made on the *previous step's daemon, before it emits*
  (`_arm_ctdb_repair` sets `_ctdb_repair_busy`), so the settlement poll cannot
  see "everything finished" in the gap before the slot that starts it runs;
  **(2)** while it runs, the gate it will change stays *pending* on the record
  (the CTDB result is held, not recorded), so no grader or library move settles
  on files about to change; **(3)** the outcome is kept on the worker
  (`CtdbRepairWorker.outcome`) as well as emitted, so `closeEvent` can record it
  after `stop_thread`, when the queued signal can no longer be delivered. What a
  repair changes is then checked again: the derived copies are made again from
  the repaired FLAC and the derived verify, checksums and FLAC integrity re-run,
  with their earlier results cleared, since they describe files that no longer
  exist (`ui/main_window_remake.py`, one place for both writers).
  **A cover asked for again after the rip** (2026-12-27, TASKS R427;
  `cover_again_job.py`, `ui/main_window_cover_again.py`) writes the master too, and
  stays on the after-rip daemon, because everything that waits for the rip's work
  already waits for that thread. It keeps the same promises another way: one
  `KillableJob`, hidden candidates, renames with no child to kill, the outcome kept
  on the job. `closeEvent` cancels it and waits, bounded, only if it is already
  writing (`CoverAgainJob.writing`); a request still in flight has touched nothing
  and may die with the process. And **a thread that is over is not an answer that
  has landed**: its queued signal comes a moment later. So every after-rip step
  sends one more signal as the last thing it does, `post_rip_step_landed`, queued
  behind its answer, and "the rip's work is over" means that this one has arrived
  (`_post_rip_step_busy`, TASKS R455). Asked of the thread alone, the file to send
  could be packed from the folder the album had just left. A new after-rip step goes
  through `_launch_post_rip_daemon` and into `_POST_RIP_STEPS`, and has both.
- **Clean up deterministically:** `workers.start_worker_thread` wires it:
  `worker.finished → thread.quit`, `thread.finished → thread.deleteLater`, and a hold
  on the worker until its thread is over, so you may drop your own reference as soon
  as you hear `finished`. Without that hold the ending thread destroys the worker
  itself, which can freeze the window for good (TASKS R444, `workers._let_go`). Do
  not add `worker.finished → worker.deleteLater` to that: it is a second owner, and
  dropping your reference while the thread ends then destroys the worker twice at
  once, a crash (TASKS R443; the install window has both and waits for the thread
  first).
  **Join/stop threads before the window closes**
  (`closeEvent`) — destroying a running `QThread` aborts the whole app.
  (This bit us: closing the drive-setup dialog mid-detection killed the
  process — fixed by cancelling + joining on `reject()`/`closeEvent`.)
- **Don't call `QApplication.processEvents()` from inside a slot that runs
  during a modal `exec()`.** It re-enters the event loop and pumps unrelated
  timers/threads — an order-dependent crash. To force an immediate repaint of a
  status label, use `widget.repaint()`.
- **Dialogs that do blocking work** *(the name CLAUDE.md's never-block rule
  cites — this bullet is that section)*: **a modal dialog must NOT do blocking
  work in a button slot — this is the freeze trap that has bitten three times.** A
  `QDialog.exec()` runs a *nested* event loop, which tempts you to "just install
  here and `repaint()` between steps." But the slot itself still runs on the GUI
  thread, so a `subprocess`/network call in it freezes the whole window until it
  returns. The 0.4.2 bug: `PendingInstallsDialog` ran a Picard Flatpak install in
  its Install-Selected slot → the window went black, unclickable, "installing…"
  stuck, until the download finished. **The pattern:** the dialog runs the
  blocking loop on a worker `QThread` (`_InstallWorker`) and updates each row via
  **queued signals**, which the modal `exec()` loop delivers on the GUI thread —
  so the dialog stays live. The injected work callable (`install_one`) must be
  **thread-safe**: no Qt, and no opening sub-dialogs (that crashes off the GUI
  thread). GUI-only sub-steps (e.g. opening the host-setup wizard, which is
  itself internally async) are done on the GUI thread *outside* the worker loop —
  see `main_window_deps._resolve_missing_unified`, which splits wizard installs
  (GUI thread) from subprocess installs (off-thread). Also gate the dialog's
  close (`reject()`, which the title-bar ✕ also calls) while the worker runs, so
  it can't be dismissed out from under a running thread (a destroyed dialog +
  live `QThread` = hard abort). **Test it:** assert the work ran on a different
  `threading.get_ident()` than the GUI thread (`tests/test_ui_pending_installs_
  dialog.py::test_install_runs_off_the_gui_thread`), and drive the loop with a
  bounded `processEvents()` pump (see `docs/testing.md`), never `QThread.wait()`
  on the GUI thread (it deadlocks the queued `finished` signal).
- **A dialog that edits a live object writes back only what the user changed.**
  A modal dialog does not stop the application underneath it: other code keeps
  writing the window's config while Settings is open, and the widgets are not
  refreshed when it does. Reading the whole form back on OK therefore reverts
  every change made in the meantime. It happened (2026-09-23, reproduced as the
  save sequence `[6, 667]`): the drive wizard, opened from inside Settings, saved
  a new read offset and OK wrote the old one back. The rule is
  `user_settings.apply_user_edits` (called by `SettingsDialog`): snapshot what
  the widgets were loaded from, and on OK apply only the fields whose widgets now
  differ. The same shape
  applies to any restore: `_restore_settings_after_acceptance` puts back the
  user's settings but not `config.APP_STATE_FIELDS`, because the first version
  restored everything and would have re-asked the first-run setup question after
  every acceptance run.
- **Dialogs size to their text through the base class, never one at a time.**
  `CenteredDialog._fit_content_to_screen` gives every dialog the height its
  wrapped text needs at its real width, capped at the screen. A body whose length
  is not ours to fix goes in a `FitScrollArea` (`ui/dialogs/fit_scroll_area.py`),
  with the buttons outside it. Two dialogs had solved this separately (Settings
  clamps to the screen; Drive Setup refuses to be shorter than its prose) and
  thirteen had not, until a 540 px logical screen cut the build picker off
  mid-sentence. The base class also refuses to be narrower than its content (a
  checkbox or button cannot wrap), and grows once more by whatever a
  `FitScrollArea` still cannot show at the real width. Sideways every fit, and
  the placement after it, keeps `fit_scroll_area.SIDE_MARGIN_PX` clear on each
  side, so the window manager's frame stays on the screen (KDD-41, 2026-10-05).
  **At the height cap it widens** (the owner, 2026-11-30: Setup & Updates and Run
  tests "start short and I need to resize again"): if a body still scrolls, the
  fit tries wider widths, up to twice the chosen width and never past the screen,
  stops at the first that shows everything, and goes back to the chosen width if
  none does. **The fitted height is the window's minimum height, and the window system cannot take it away** (the owner, 2026-12-04, on 0.7.133 under KDE: Setup & Updates opened at its minimum height, its body scrolled away; and the rule: *"correct screens for any repo, any windows manager, and without changes due to what opened when … for every window"*). A fit runs before the window manager answers, and KDE answered with the window's minimum, so a fit that sizes only the window is not enough: the minimum has to be the fitted height too, because the minimum is what every window manager honours, whenever the window opens (`ui/dialogs/fit_reassert.py`; the width keeps the content's own minimum, so narrowing stays the person's). And for one that ignores the minimum, any window-system resize below it is asked back, for every top-level window of the app, ours from `CenteredDialog.resizeEvent` and the rest from `auto_center.DialogCenterFilter`. Never key a sizing rule on time since opening: the first version did, and it was the wrong rule (TASKS R259). **Content that appears after the fit grows the window, by itself** (TASKS R383, the owner's Set up drive on 0.7.138: its check started on show, after the fit, and its progress row cut the intro mid-sentence). After every layout pass of a `CenteredDialog` on screen, a word-wrapped label short of its text in a window shorter than its content refits the window, capped at the screen (`fit_reassert.grow_if_prose_clipped`). So a new row needs no refit call of its own; a hand-written refit at each change is the pattern that missed one. Both conditions are needed: a scroll view's wish alone must not pull a window taller, and a window at the screen's height must not be refitted on every status line. **The main window's status bar has one widget, `StatusNoteArea`** (`ui/status_notes.py`, TASKS R386): every note and the dependency sentence goes in through `add_to_status_area`, a row each at the bar's full width, and the area's minimum height is its rows' height at its width. Two widgets added to the bar directly share its one row and split its width, which is how a note became a 150 px column with its first and last lines cut off; `tests/test_ui_status_notes.py` sweeps the source for a direct `addWidget` on a status bar. **Tabs are built with `CurrentPageTabWidget`**
  (`ui/dialogs/current_page_tabs.py`), never a plain `QTabWidget`: Qt's asks for
  its tallest page, shown or not, so Run tests opened at the cap on 0.7.132 with
  its first page squeezed for its Combination page's sake. The conformance matrix
  measures every tab, not only the first (`tabs_sized_to_page`), and lets a body
  scroll only at both the height cap and the widen limit; a test sweeps the
  source for a plain `QTabWidget(` (`tests/test_ui_opens_full_size.py`). **A long list of
  short tick-boxes grows sideways, never into a scroll area of its own**:
  `ColumnFlowLayout` (`ui/dialogs/tick_box_columns.py`, TASKS R256) lays them in
  as many columns as the width holds, down each column first so reading order is
  Tab order, and answers height-for-width so the fit's widening shortens the page.
- **A dialog Qt sizes for us is still ours to fit** (audit, 2026-10-05). Qt
  sizes a `QMessageBox` itself: no wider than half the screen, as tall as its
  text, no ceiling, then fixed. Nothing checked it, and the long ones (the
  cyanrip offers, the dependency summary, the script reference) ran their
  buttons off small screens. `ui/dialogs/message_box_fit.py` widens a box that
  is too tall and, when no width is enough, scrolls its text with the buttons
  kept on screen. Its WIDTH is only ever changed through an input Qt's own
  sizing reads (the label's minimum width, the scroll area, the title), because
  Qt sizes the box again on its own Show, after the fit, and undoes any size set
  directly; that is why a title too wide for the side margin is shortened rather
  than the box narrowed. A box is fitted again on every Show (it may be on
  another screen), and each fit first undoes the one before it — title, label
  width, and the label released from the scroll area with `takeWidget`, because
  a `QScrollArea` keeps resizing a widget it still points at to its own viewport.
  It runs from the app-wide `DialogCenterFilter`, so every box
  gets it without its call site doing anything — and it runs BEFORE the box is
  centred, because Qt delivers the Show event before it has sized the box, and
  centring the 640-px placeholder put a box that fitted half below the screen.
- **Measure the real content, not a stand-in.** The matrix built the install
  dialog from a test spec with a one-line description and passed it while the
  real ffmpeg description ran 2,656 px off its edge; the release picker's
  stand-ins ("Album" by "Artist") hid Title and Artist squeezed to three
  characters by a real label and note. A window whose text comes from data is
  measured with the real data (every registry spec, every ripper-offer verdict,
  the real pins and versions, MusicBrainz-length releases), and the populations
  are derived from the source so a new window or box cannot be skipped.
- **A UI rule is written ONCE and applied to every window, in every condition.**
  Every defect in the 2026-09-23 report had the same root: a rule solved in one
  window and never applied to the rest. `tests/test_ui_conformance.py` is the
  matrix — every `CenteredDialog` (derived from the source), the main window, the
  states that show coloured status lines, and since 2026-10-05 every message box
  and inline Qt dialog with its real worst-case text
  (`tests/test_ui_message_box_conformance.py`), under 22 conditions (14 standard
  screen shapes, Breeze Dark, 150% text), against every rule: no clipped wrapped
  text, fits the screen, placed on the screen, scrolls only when capped, text
  contrast ≥ 4.5:1 measured from the colours actually applied, no button smaller
  than we set or the style asked for, no cut-off one-line text or text running
  past a scroll area that cannot scroll sideways, no cut-off table cell, no two
  controls sharing an Alt-key (per
  window and per menu), and no nameless input. A new window is measured the day
  it lands; a new rule reaches every window the day it is added; each rule has a
  floor on what it examined and was revert-probed. Its first run found four real
  defects the per-dialog gates had missed — and found that the contrast rule
  examined no status line at all until windows were measured in a state that
  shows one, which is why `STATES` exists. **Every condition measures in one
  named font, DejaVu Sans at 9 pt** (`MEASURE_FONT_FAMILY`, since 2026-10-27):
  a text-fit verdict is a statement about the font as well as the layout, and
  the machine's default made it two verdicts on two machines (Inter failed
  three tests that DejaVu passed). The subprocess checks with `QFontInfo` that
  Qt really matched that family and refuses to measure in a substitute.
  Each condition is one test with every rule applied to it (since 2026-12-24), so no
  test carries more than one condition's work, about 11 s of CPU.
- **One door per action.** An action reachable from two places has two places
  to go stale, and the second door is rarely maintained. Settings' "Check
  dependencies" and "Re-detect…" duplicated Setup & Updates buttons and were
  removed. The inverse check keeps it honest:
  `tests/test_help_documents_the_menu.py` resolves every menu path the product
  names against the real menus, and five named paths led nowhere when it was
  written.
- **One home per setting** (2026-09-24). The same rule for values: a setting
  edited in two windows lets one of them write back what it merely displayed,
  which is how Settings once wrote a stale read offset over the one the drive
  wizard had just saved. `ui/setting_homes.py` names each setting's one window
  and control, and a setting lives **beside what it steers**: the read offset
  and its Apply tick-box in *Set up drive…*, the cyanrip channel in *Change
  cyanrip build…*, the start-up script on *Run tests…*, everything else (the
  Platterpus update channel among it since TASKS R348 retired Setup & Updates)
  in Settings. A window that only needs
  to SHOW a setting homed elsewhere shows it read-only and names the home.
  **The read offset's value belongs to a DRIVE, not to the program**
  (2026-11-13, the owner's rule of 2026-11-12: *test the drive once, up front,
  save it per drive*): it is saved in the selected drive's profile
  (`drive_profile_store.py`), and one pure function,
  `offset_config.offset_for_drive`, decides what a rip on that drive applies.
  The window asks it through `DriveMixin._selected_drive_offset`, and the Start
  gate, cyanrip's `-s`, Settings, About, `--doctor`, the report and
  the script verbs all delegate there. `Config.override_read_offset` stays the
  master switch; `Config.read_offset` is no longer read to decide a rip, except
  once, by `offset_config.plan_global_offset_move`, to hand an existing user's
  value to the drive it was set up on.
  Two write paths, both in `ui/main_window_settings.py`: Settings' OK/Apply
  (only what the user changed, `apply_user_edits`), and
  `_save_user_setting(field, value)` for a control that saves as it changes,
  validated by the same `settings_validation.field_error` as the `set` script
  verb and returning a `SettingWrite` so a refusal puts the control back and
  shows the validator's sentence. `tests/test_setting_homes.py` builds every
  such window and holds it both ways: every setting has a home whose control
  exists, and every value control in every window is either a home control or
  on an allowlist with a reason — so a second editor fails by name.
  **A modeless window needs its own rip lock.** Greying the menu item stops a
  window being *opened*; one already open when a rip starts kept every button
  live until `SetupCenterDialog.set_locked` (found while moving *Diagnose drive
  access…* into it). *(2026-12-21: that window, Setup & Updates, was retired by
  TASKS R348 on 2026-12-14; its buttons are menu items now, and
  `MainWindow._set_rip_lock` greys each one by name from `_rip_locked_actions`. The
  rule stands for any modeless window that can start work on the drive.)*
- Use thread-safe primitives for cancellation flags — a plain `bool` set from
  the GUI thread and read by the worker is fine under the GIL; anything richer
  needs care.
- **Cancellation: re-check the flag right after you acquire the resource it
  acts on.** A `cancel()` that "stop the subprocess if `self._handle` is set"
  silently does nothing if Cancel lands *during* the spawn (flag set, handle
  not yet assigned) — the child then runs to completion and `wait()` blocks.
  The spawn window is a real race. After assigning `self._handle` in
  `RipWorker.start_rip`, re-read `self._cancelled` and `cancel()` the handle if
  it's set. Same shape for any "set flag now, act on it later" cancellation.

#### Moved from `CLAUDE.md` (2026-09-26): the Qt / PySide6 threading rules in full

*Verbatim from `CLAUDE.md` at `f5305a7` (Critical rules, rule #9), moved here when that file was trimmed to its rules and pointers. Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section.*

**Qt / PySide6 threading rules.** Every one of these was paid for with a crash or a freeze; none is theoretical.
- **NEVER drop the last Python reference to a running `QThread`.** In PySide6 that invokes `~QThread()`, which Qt treats as fatal (`qFatal` → `SIGABRT`). If a thread cannot be stopped, **abandon** it: keep the reference in a module-level list and leak it deliberately.
- **Retaining a reference does NOT make process exit safe.** The retention list is a *module global*, and CPython clears module globals during interpreter shutdown — so the last reference drops there and the abort happens anyway. Any exit path that can run with a live abandoned thread must bypass teardown (`platterpus.hard_exit`), and must flush the log first because `os._exit` does not. This is the v0.5.8 crash, and the retention was already in place when it happened.
- **NEVER say "detach".** Qt has no detach operation — there is no API that severs Python ownership from C++ lifetime — and the word is what made a fatal pattern look supported. Say "abandon", and retain the reference.
- **`quit()` only reaches a thread sitting in its event loop.** A thread blocked in `subprocess.communicate()`, a socket read, or a long C call will never see it. Every worker that blocks MUST expose a `cancel()` that interrupts the block by killing the child process. **A `cancel()` that only sets a flag the blocked call never checks is a false promise — do not ship one, and do not document one as working.** Three ways this shipped anyway, all found in one audit (2026-07-29): a `cancel()` that called an **ABC's concrete no-op** the backend never overrode; a fully-implemented escalation (`RipHandle.cancel`) **called from nowhere**; and `subprocess.run`, which hides the child so there is nothing to signal — use `Popen` (with `start_new_session=True`, or a `killpg` hits *your own* process group) when the caller must be able to kill it. Grep for a call site before believing a `cancel()` works, and check the call site is *reachable*, not merely present.
- **Never `wait()` on a child whose output pipe you have stopped draining.** A pipe holds ~64 KiB; past that the child blocks in `write()`, so it never exits and an unbounded `wait()` never returns — on the worker's own thread, which then never finishes and gets abandoned. Any early exit from a read loop (a cancel `break`, an exception) must bound the wait and escalate to a **group** SIGKILL, which ends the writer and so actually breaks the deadlock. Bound the post-SIGKILL wait too: a reader wedged in a drive ioctl is in uninterruptible sleep where even SIGKILL does not land, so report an unreapable child rather than blocking forever.
- **`worker.finished → thread.quit` is a QUEUED connection to the GUI thread.** Once `app.exec()` has returned it is never delivered, so a worker that finished *cleanly* still leaves its thread spinning. Never rely on it as the only stop mechanism.
- **Shutdown order is: `cancel()` every worker, THEN `quit()`, THEN wait.**
- **Bound the whole shutdown, not each worker.** A per-worker timeout long enough to cover a cold container exec (measured at 3.45 s) multiplies by the number of workers — six of them at 10 s each is a 60-second frozen window. Share one `ShutdownDeadline`; workers that run out of budget are abandoned, which is safe once exit bypasses teardown. Never hand `QThread.wait()` a negative number: Qt reads it as *wait forever*.
- **Work that runs on a plain thread after a rip needs its programs ended too** (TASKS R522). The process takes its daemon threads with it, and not the `ffmpeg` one of them started: it worked on for a minute and left a half-made file beside the music. Every such program runs under the one job in `after_rip_programs.py`; the close ends that job (`MainWindow._end_after_rip_programs`) and gives the thread a moment to remove what was half written. `tests/test_ripper_spawn_sites_are_enumerated.py` lists every module that may start a program, by either of the two ways of starting one.
- **Only the GUI thread touches widgets.** Workers communicate via signals.
- **Every `QThread` slot the window declares must be stopped in `closeEvent`.** `tests/test_harness_fidelity.py` enforces this, and enforces that the *test harness* never cleans up a thread production leaves running — a fixture that tidies up for the product hides the bug (it hid one for five releases).
- **That applies to EVERY class that creates a thread, not just the window** — and it is swept, not trusted: `tests/test_qthread_ownership.py` derives every `self.x = QThread(...)` owner from the source, resolves responsibility through the MRO (a mixin's thread is the concrete class's job), and requires the stop to be *reachable* from a teardown hook. It also forces a flag-only `cancel()` to be justified in an allowlist, and ratchets the workers that have no `cancel()` at all — **five when the rule was written (2026-07-29), three today** — and that list may shrink, never grow. Read the live count from `tests/test_qthread_ownership.py::_WORKERS_WITHOUT_CANCEL` rather than this sentence; a number written here decays one fix later. The rule existed and was enforced for one class out of nine; the dialog with no teardown at all was found by a person reading code (see `docs/testing.md` §5.o — enforce a rule across the codebase, not at the place it was learned).

#### Moved from `CLAUDE.md` (2026-09-26): Never block the GUI thread — the convention as stated there

*Verbatim from `CLAUDE.md` at `f5305a7` (Code conventions, the GUI-thread bullet), moved here when that file was trimmed to its rules and pointers. Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section.*

**Never block the GUI thread.** Any operation that can take more than a few milliseconds — `subprocess.run`, network I/O, large-file hashing/copying, `thread.join()`, `kbuildsycoca6` — must NOT run on the Qt main thread; a blocked event loop shows "Not Responding" and ignores every click until it returns. Need the result → a `QObject` worker on a `QThread` (or a daemon thread that reports back via a queued signal). Don't need it → fire-and-forget `subprocess.Popen(..., start_new_session=True)`. This rule was written in blood — it has now bitten **three** times: the in-app-update freeze and several latent freezes (2026-06-13), and the dependency **install** freeze (2026-06-30, shipped in 0.4.2) where a Picard Flatpak install ran on the GUI thread *inside a modal dialog's `exec()`* and locked the whole window. **The recurring trap is a modal dialog that does the blocking work itself in a button slot** — `exec()` runs a nested event loop, but the slot still blocks the GUI thread. Any dialog that installs/downloads/probes MUST run that work on a worker thread and report back via queued signals (see `docs/architecture.md` "Dialogs that do blocking work"); the injected install/work callable must be **thread-safe** (no Qt, no opening sub-dialogs). When reviewing a change, ask: *if this ran on a stalled network or a cold container, would the window freeze?* — and specifically: *does any dialog slot call subprocess/network/`exec` synchronously?*

### 3.3 Invoking external programs (subprocess)
The GUI shells out constantly (cyanrip, flatpak, eject, pkill):

- **Never `shell=True`.** Pass an **argument list**, not a string — the module
  handles quoting/escaping and there is no shell to inject into. The GUI puts
  user-entered metadata (album/track names) into argv and path templates, so
  this is the single most important subprocess-security practice.
- **Resolve executables to absolute paths when the environment is hostile.** A
  GUI launched from a desktop icon (not a shell) inherits a *minimal* `PATH`
  that can miss `~/.local/bin` and even `/usr/bin`. `tool_paths.find_tool` is
  the one search (PATH, then common absolute locations); use it for any tool a
  desktop-launched process must reach. A tool that must be the HOST's, as the
  force-stop's `pkill`/`fuser`/`eject` must (Critical rule #3's exception), passes
  `exclude_dirs=(tool_paths.exported_tools_dir(),)`: leaving `~/.local/bin` out of
  the fallback list is not enough, because PATH is searched first and a login
  session puts it there (`drive_control._host_tool`, review R6, 2026-09-28).
- **Always set a `timeout`** (install commands cap at 300 s; force-stop probes
  at 20 s) — a wedged child must not hang forever. **But budget container-
  entering commands for the cold-start.** The *first* `cyanrip` call of
  a session starts the Distrobox `ripping` container (podman cold-start), which
  routinely takes tens of seconds on first use after a boot. A timeout calibrated
  for a *warm* system turns that legitimately-slow first call into a false
  failure — it shipped as a ripper "timed out after 30s" error on the first
  disc scan and as a *missing*-ripper verdict at launch (real-user report,
  2026-06-27, against the ripper Platterpus used before cyanrip).
  The info/probe timeouts are deliberately long for this reason: 300 s for the disc
  read's first line (`still_moving.DISC_SCAN`; 120 s until 2026-11-06) and 60 s for the
  version probe (`_PROBE_TIMEOUT_S`); they're a wedged-process backstop, **not** a latency
  target (the warm case returns in a second or two regardless), and they run off
  the GUI thread so the window stays responsive while they wait. A useful side
  effect: a launch probe that waits for the container *warms* it, so the disc
  scan that follows is fast. Pin the values with a regression test so a future
  contributor doesn't "optimize" them back down.
  **And where the child's length depends on somebody's hardware, do not stop it at one
  length at all: stop it when it no longer moves.** A disc scan had 300 s in all; a slow,
  healthy USB drive needed longer, so every try was cut off and that disc could not be
  ripped (issue #738, TASKS R532). `run_capture(moving=StillMoving(…))` hears the child's
  own lines, tells the person how it is going, and names the limit it met. **Know what
  each line it prints is about before a limit rests on it:** the ripper names a search of
  hundreds of answered requests in the words it uses for one unanswered request, so the
  two have limits of their own.
- **Capture output, then `log` it** — don't stream to a console the user can't
  see. Surface the *last* error line; keep the full output in the log file.
- **Catch specific exceptions:** `FileNotFoundError`,
  `subprocess.TimeoutExpired`, `subprocess.SubprocessError`, `OSError` — never
  a bare `except`.
- **Cancel the whole process group, not just the parent.** A ripped-from-under
  reader (`cdparanoia`) outlives a killed parent. Launch cancellable
  subprocesses with `start_new_session=True` and signal the group
  (`os.killpg`). See `drive_control.force_stop_drive()` and the drive/reader-control
  section of `docs/dependency-contracts.md` for the scoped, user-approved
  force-stop exception (to Critical Rule #3) and its `pkill` anchoring rules.
- **An exit status our own kill produced is not the tool's answer.** When a
  `KillableCommand` slot's `cancel()` ends a run, the run comes back as a
  `killable.CancelledRun`, and every caller asks `killable.was_cancelled` before it
  reads the exit code: `run_capture` raises `ProbeCancelled` and records an `info`
  (`deps.command_cancelled`), the version probe logs it as stopped, and the cache
  probe returns no measurement. The run is ours only when **both** hold: a cancel
  covered it, and the child died of SIGKILL. A child that had already exited keeps
  its own status, and so does a `-9` nobody here sent. Why: on the round-29 Full acceptance run
  (2026-09-28) a Rescan superseded the disc probe, and `cyanrip exited -9` was
  recorded as a dependency failure that every rip report of the session carried.
  **A timeout kill the caller planned is not a failure either**, and only the
  caller can say so: `run_capture(..., kill_is_planned=True)` records it as an
  `info` (`deps.command_killed_as_planned`), never read off the argv, since the
  same command line can be killed on purpose or by accident. Why: the acceptance
  run's X4 kills a rip 30 s in to test what a kill leaves behind, and on the
  owner's run of 2026-12-18 that planned kill set the bundle's worst level to
  error (TASKS R390).
- **One `KillableCommand` slot per logical operation, and a slot tracks EVERY
  live child it spawned.** Runs through one slot can overlap (a superseded disc
  probe is still dying while its replacement starts), so the slot keys each live
  child by its run's sequence number, a run removes only its own entry, and
  `cancel()` kills every child its watermark covers. Two operations never share a
  slot: the disc probe is `rip_backend.INFO_PROBE`, the version probe
  `rip_backend.RIPPER_VERSION_PROBE` (`run_capture(..., slot="version")`), the
  test script's `cyanrip` verb `rip_backend.SCRIPT_RIPPER_STEP` (`slot="script"`,
  stopped by every path that stops a script step: `ScriptRunner.stop`, which the
  console's Stop and close and the window's close reach, and the overdue kill),
  so one operation's cancel never reaches the other, and a log names the
  operation it is about. Why the verb's slot (TASKS R371, 2026-12-19): sharing
  the disc probe's, a script rip killed at its limit was logged `ripper info
  probe: timed out`, and a Rescan's cancel could kill a script's step. Why one
  slot per operation at all: the slot held one child and the two probes shared
  it, so an overlapping run that finished first left the older child where no
  cancel could find it, and on the owner's rig (2026-11-05) two `cyanrip -I` read
  one drive until both timed out. A loop that retries on failure
  (`CyanripImpl.version` trying each version flag) must stop on its own cancel
  (`ProbeCancelled`) rather than retry in a child the cancel did not cover.
- **Every path that kills a ripper child also frees its drive.** A
  `KillableCommand` cancel or timeout SIGKILLs OUR process group: the host
  wrapper and the `podman exec` client. The `cyanrip` inside the `ripping`
  container is not in it, and reads on. So the disc probe, the ui-script
  `cyanrip` verb (stop, timeout, unreapable) and the window's close each free the
  drive through `exit_work.free_drive_after_cancel` (a rip's reader gets
  `drive_control.stop_reader_gracefully`, a probe's a device-scoped `fuser -k`),
  started as exit work so the GUI thread never waits and the process never exits
  first, with one stop per drive at a time. A superseded probe's drive is freed
  by the NEW `DiscInfoWorker` on its own thread before it reads
  (`free_first`). The free is refused while a rip, a pending rescue or a script
  ripper call may hold the drive (`DriveMixin._drive_free_refusal`), because a
  device-scoped kill cannot tell their reader from a probe's. Why: on the
  owner's rig (2026-11-05) a script rip stopped from the console left two
  `cyanrip` reading `/dev/sr0` after the app had closed, until the disc was
  ejected by hand. The exit check (`exit_audit.audit`) runs after every free, and
  looks again for up to five seconds while something is still there, because a
  killed reader ends only when its read returns (TASKS R466); so it reports only
  what is left, and how long it has run. **Leaving by `os._exit` joins the exit
  work too** (`hard_exit.exit_without_teardown`): the restart after an update left
  2 ms after a free began, which killed the thread doing it (TASKS R465).

### 3.4 Parsers never raise (institutional rule)
Anything that parses external output uses **named-group regexes** (not column
indices — tool output shifts between minor versions), tolerates garbage, and
returns a best-effort dataclass instead of raising:

- Match on *labels*, not positions. See `deps/version.py`
  (`DEFAULT_VERSION_PATTERN`) and the live cyanrip rip-progress patterns in
  `workers/rip_worker.py` (`_CYANRIP_TRACK_PROGRESS`,
  `Ripping(?P<encoding> and encoding)? track (?P<track>\d{1,4}), progress - …`).
- Treat "couldn't parse" as a first-class outcome (return `None`/empty), not a
  crash — upstream output drifts.
- Add a fixture + test for every real-world output sample you encounter, and a
  `hypothesis` "never raises on arbitrary input" property test for every new
  parser (`tests/test_parsers_property.py`).

### 3.5 One dependency subsystem (Critical Rule #6)
All "is this tool present and the right version?" logic lives in `deps/`
(`DependencyManager.check_all` probes; `deps/resolvers.py` holds the three tier
building blocks: auto-install → queued install → copyable search string). Do
**not** add ad-hoc `shutil.which` checks elsewhere. New deps are registered in
`deps/registry.py` (mark `optional=True` if absence shouldn't nag).

**Resolution routing (installing what's missing) lives in the GUI**, not the
manager: `main_window_deps._resolve_missing_unified` splits missing deps by
*where the install runs* (setup wizard for container tools, an off-thread
live-progress `PendingInstallsDialog` for packaged installs, a manual-search
dialog otherwise). It's UI-coupled by nature — each tier opens a different
dialog and the install must stay off the GUI thread — so it can't live in the
Qt-free `deps/`. The manager once carried a parallel `resolve_missing` tier
cascade; it was unused (the GUI always routed itself) and was removed so there
is a **single** resolution path (audit #33). The presence/version half — the
part Critical Rule #6 requires be centralized — stays in `deps/`.

### 3.6 MainWindow is composed from mixins
`MainWindow` was a 1707-line god-object; it's decomposed (2026-06-13) into
cohesive `*Mixin` classes it inherits, so each concern lives in its own
focused file while methods stay reachable as `window._x` (which the test
suite and Qt signal wiring depend on). Each mixin documents the `self.`
attributes it assumes `MainWindow.__init__` has set. **This table is the
canonical ownership map** — KDD-19 records the *decision* and links here.

| Concern | Home |
|---------|------|
| Pure helpers (string-safety, fidelity verdict) | `main_window_helpers.py` |
| Self-update (check / download / install / restart) | `main_window_update.py` (`UpdateMixin`) |
| Rip lifecycle, force-stop, eject, cover art | `main_window_rip.py` (`RipMixin`) |
| Asking for a rip's pictures while its disc is read, and letting go of them when the rip is cancelled or fails (TASKS R512; the asking is `adapters/cover_ahead.py`). `CoverAgainMixin` builds on it, so the class list has no line for it | `main_window_cover_ahead.py` (`CoverAheadMixin`) |
| Host setup / AppImage integration / uninstall | `main_window_provision.py` (`ProvisioningMixin`) |
| Drive setup / offset / access diagnosis; the bounded retry of a failed disc read (policy in `disc_probe_retry.py`) | `main_window_drive.py` (`DriveMixin`) |
| Reading the disc without a click: the media poll. The question to the drive is asked on a daemon thread, because its open and its ioctl can wait inside Linux with no time limit (`tray_reading.py`, TASKS R428), and every condition is read again where the answer lands | `main_window_tray_poll.py` (`TrayPollMixin`) |
| The automatic cache check's window half: wake an open Set up drive when a disc is read, and the dismissible rip-start note on a drive with no verdict (decisions in `cache_check_plan.py`; TASKS R53) | `main_window_cache_check.py` (`CacheCheckMixin`) |
| The drive review: when the selected drive's saved setup stamp no longer matches what is installed, a note says so, *Set up drive* opens by itself as a review once a disc has been read and nothing else reads the drive, and the review is saved with the profile (TASKS R310) | `main_window_drive_review.py` (`DriveReviewMixin`) |
| Help → Report a problem → *Report this drive*: the drive report (`drive_report.py`, also in `--doctor` and every bundle) copied for the user to send (TASKS R137). It says what the drive declares and, for C2, what it did when a drive test asked (`c2_result.py`, R322) | `main_window_drive_report.py` (`DriveReportMixin`) |
| A disc that leaves the drive and comes back: park its chosen release and edits, re-read a flicker to check the disc ID, restore the same disc without a lookup, and for a disc with no release keep the rows as typed (the removal bound is `drive_media.REMOVAL_CONFIRM_S`) | `main_window_disc_return.py` (`DiscReturnMixin`) |
| A drive that goes away and comes back: a tray poll that cannot read the drive asks the kernel, on a daemon thread, whether it is still listed (never by opening it, so a busy drive is not a gone one); after ten seconds the Drive row and the list say it is not answering, and it is taken back under its old name or a new one, matched on its drive-profile key (the question is `drive_presence.py`, the decision `drive_watch.py`; TASKS R418) | `main_window_drive_gone.py` (`DriveGoneMixin`) |
| The release picker: hold it until the main window is in use (`hold_for_user.py`), open it, act on the answer, close one a newer scan supersedes; the no-match offer and its dialog, which a newer scan closes the same way (R400) | `main_window_picker.py` (`ReleasePickerMixin`) |
| The last disc probe's facts, kept per scan: when the disc's CD-TEXT may be offered as tags (MusicBrainz asked first, Critical rule 5; TASKS R206), and the MCN the release picker ranks by (R208). `ReleasePickerMixin` builds on it, so the class list has no line for it | `main_window_disc_facts.py` (`DiscFactsMixin`) |
| One read of the disc on its thread, and the second read for every track's own text before a no-match offer. It belongs to the scan it follows: however it ends, the scan's facts stay and the offer is made (TASKS R532) | `main_window_disc_text.py` (`DiscTextMixin`) |
| Rip → *Find the release by hand…*: the hand-picked release, loaded as a disc-ID match would be (TASKS R207) | `main_window_find_release.py` (`FindReleaseMixin`) |
| CTDB's album and cover when MusicBrainz or the Cover Art Archive has none, offered, never applied unasked (TASKS R209). Both sit under `ReleasePickerMixin` (`CtdbCoverMixin` on `CtdbMetadataMixin` on `DiscFactsMixin`), so the class list has no line for them | `main_window_ctdb_metadata.py` (`CtdbMetadataMixin`), `main_window_ctdb_cover.py` (`CtdbCoverMixin`) |
| *Stop this track* beside Cancel: the stop file a pass was handed, the request written off the GUI thread, cyanrip's own sentence about what it did (TASKS R49) | `main_window_stop_track.py` (`StopTrackMixin`) |
| Rip on insert: a ten-second countdown to Start once an inserted disc's release is applied, cancellable, off by default (TASKS R214) | `main_window_rip_on_insert.py` (`RipOnInsertMixin`) |
| Tools → *Run tests…*: opens the window, starts the chosen test as a session, opens a script in the console (TASKS R188) | `main_window_run_tests.py` (`RunTestsMixin`) |
| A test that a crash or a closed window cut short, packed at the next start and said in the status area (TASKS R510) | `main_window_unfinished_tests.py` (`UnfinishedTestsMixin`) |
| Dependency check / resolve routing / summary | `main_window_deps.py` (`DependencyMixin`) |
| Settings' OK/Apply, and saving one setting from its home control | `main_window_settings.py` (`SettingsMixin`) |
| The automatic CTDB repair after a rip: when it starts, the worker it owns, what the user is told (TASKS R133) | `main_window_ctdb_repair.py` (`CtdbRepairMixin`) |
| A repair the rip counted on (TASKS R468: the check during the rip is `workers/repair_first_check.py`, asked by `workers/chase_passes.py`): asking before a new rip costs it, and saying once that it was not made (R476, R477). `CtdbRepairMixin` builds on it | `main_window_promised_repair.py` (`PromisedRepairMixin`) |
| Whether the selected drive reads slower when asked: measured once by *Set up drive*, saved in its profile with its firmware, shown in *Disc details* and in the drive report, and given to each rip and its report (TASKS R457). `DriveMixin` builds on it | `main_window_drive_speed.py` (`DriveSpeedMixin`) |
| Which drive is selected, by who it is and not only its path, and whether it is still the one a window is about (TASKS R499). `DriveMixin` builds on it | `main_window_selected_drive.py` (`SelectedDriveMixin`) |
| What closing the window would stop (TASKS R489, R495 to R497, R500 to R502, R505), and the one way the three questions that end in a close ask it. Under `CtdbRepairMixin`, over `PromisedRepairMixin` | `main_window_closing.py` (`ClosingMixin`) |
| Start's door (TASKS R487): one Start at a time, the *Rip on insert* countdown ended by it, and a last look at the rip, the drive and the disc after Start's last question. `RipMixin` builds on it | `main_window_one_start.py` (`OneStartMixin`) |
| A finished rip whose cover never came: when it is offered again, the job behind *Get the cover*, what is recorded of it (TASKS R427) | `main_window_cover_again.py` (`CoverAgainMixin`) |
| When a finished rip's FLACs were replaced: the copies, the checksums and the checks made again. Both mixins above build on it, so the class list has no line for it (TASKS R133, R427) | `main_window_remake.py` (`RemakeMixin`) |
| The post-rip jobs' time-left lines on the Details tab: each job's `WorkCounter`, read by a one-second GUI timer (TASKS R263) | `main_window_work_time.py` (`WorkTimeMixin`) |
| A finished rip's SATA link check: the kernel's link errors about the drive during the rip's own window, read on a post-rip daemon and written into that album's report (`kernel_link`) and EAC-layout log (a `SATA link` line); the reading and the words are `kernel_link.py` (TASKS R254) | `main_window_kernel_link.py` (`KernelLinkMixin`) |
| The disc panel's front cover before the rip: what to show for the release and file on screen, loaded off the GUI thread, a late one dropped (TASKS R350) | `main_window_cover.py` (`CoverPreviewMixin`) |
| The tag view: the right-click doors, the tags a rip would be handed now, and which files of the last rip of this disc to read back (TASKS R351) | `main_window_tags.py` (`TagViewMixin`) |
| Construction, menus, signal wiring, MusicBrainz slots | `main_window.py` (the assembler) |

`MainWindow(QMainWindow, RipMixin, CtdbRepairMixin, CoverAgainMixin, WorkTimeMixin, UpdateMixin, ProvisioningMixin, RunTestsMixin, UnfinishedTestsMixin, DriveMixin, CacheCheckMixin, DriveReviewMixin, DriveReportMixin, DiscReturnMixin, DriveGoneMixin, TrayPollMixin, KernelLinkMixin, StopTrackMixin, CoverPreviewMixin, TagViewMixin, ReleasePickerMixin, FindReleaseMixin, RipOnInsertMixin, DependencyMixin, SettingsMixin)`
(copied from `ui/main_window.py` on 2026-12-27; the class line there is the authority)
— a 1707-line god-object reduced to an assembler plus focused modules: the
mixins in the table above and the pure helpers (`SettingsMixin` was the sixth
mixin, 2026-09-24; `CtdbRepairMixin` joined on 2026-11-05, `CacheCheckMixin` on 2026-11-12, `RunTestsMixin` on 2026-11-23, `DiscFactsMixin` and `DriveReportMixin` on 2026-12-03, `WorkTimeMixin` on 2026-12-04, `DriveReviewMixin`, `FindReleaseMixin` and `RipOnInsertMixin` on 2026-12-05, `CoverPreviewMixin`, `TagViewMixin` and `KernelLinkMixin` on 2026-12-14, `StopTrackMixin`, `CtdbMetadataMixin` and `CtdbCoverMixin` on 2026-12-16, `DriveGoneMixin` on 2026-12-24, `TrayPollMixin`, `CoverAgainMixin` and `RemakeMixin` on 2026-12-27, and `UnfinishedTestsMixin` on 2026-12-28; dates are when each module was added). (The split first landed it at ~460 lines; it has since grown as
new-feature wiring accreted — split again if a *concern*, not just a line
count, starts sharing the file.)

**Typing seam (`main_window_shared.py`).** A mixin's `self` is the concrete
`MainWindow` at runtime, but mypy types it as the bare mixin — so cross-mixin
`self._x` access it can't see would raise `attr-defined`. The **shared typing
seam** `MainWindowShared` (in `main_window_shared.py`) is the fix: a single,
type-only declaration of the surface the window exposes to its mixins (injected
deps, child widgets, per-session state, Qt signals, and the cross-mixin methods
each mixin calls on `self`). Every mixin *and* the concrete window inherit it,
so mypy resolves cross-mixin access from any mixin, and every mixin module is in
the strict gate (all six of them on 2026-07-20, and each one added since) with no
`ignore_errors` left anywhere.

It is **runtime-neutral**: the attribute lines are bare annotations (no runtime
state), the cross-mixin method stubs live under `if TYPE_CHECKING:` (they don't
exist at runtime — the real impls are the only ones called), and the base it
inherits is chosen by `TYPE_CHECKING` — `QWidget` for the type checker (so mypy
knows `self` is a Qt widget), plain `object` at runtime (so the mixins gain no
Qt base and the MRO/metaclass are exactly as before). It is deliberately
`QWidget`, not `QMainWindow`: `MainWindow` lists `QMainWindow` first in its own
bases, so a seam deriving `QMainWindow` would demand it come both before *and*
after the mixins in the MRO — unsatisfiable; `QWidget` (never a *direct* base of
`MainWindow`) has no such conflict. When you add a shared attribute or a
cross-mixin call, declare it on the seam (keep the per-mixin `self.` dependency
comments accurate too — they document *which* mixin owns each concern).

### 3.7 Error handling & logging
- **Catch specific exceptions**, never bare `except:`. A last-resort
  `except Exception` is acceptable *only* at a thread/GUI boundary where a
  crash would take down the app, and it must `log.exception(...)` and degrade
  gracefully (tagging must never crash the GUI).
- **An `assert` narrows a type; it never guards behaviour.** `python -O` deletes
  every `assert`, so a check of a caller's precondition (which thread we are on,
  whether a value is in range) written as one disappears under an interpreter
  flag. Raise a specific exception, or log and refuse. The one that did this,
  `run_unknown_post_processing` asserting the GUI thread, raises
  `OffGuiThreadWidgetRead` since 2026-10-27; what remains in `src` is
  `x is not None` / `isinstance(...)` for mypy, and
  `tests/test_critical_rules_are_enforced.py::test_asserts_in_src_only_narrow_types`
  refuses anything else.
- **Use the `logging` module, never `print`.** The app's log is
  `~/.local/state/platterpus/log.txt`; a person finds a copy of it in
  `~/Downloads/output-platterpus/logs/`, the first thing to ask for in a bug
  report (the Settings *debug logging* toggle raises it to verbose DEBUG). Log
  at the right level: `debug` for probe detail, `info` for lifecycle,
  `warning` for recoverable failures, `exception` for unexpected ones.
- **Surface the actionable line to the user; keep the full detail in the log**
  (e.g. the dependency-summary "Install failures" block shows the last error
  line and points at the log).
- **A text-mode pipe says what to do with a byte it cannot decode.** Every
  subprocess read with `text=True` (or `encoding=`) passes `errors="replace"`.
  Without it, the first byte that is not UTF-8 raises `UnicodeDecodeError`, and
  the read ends, taking the line before the byte with it. Eight reads had no
  policy until 2026-09-25, the rip's own pipe among them, and a disc's CD-TEXT
  is a realistic source of such a byte. `tests/test_inbound_text.py` sweeps for
  it. What such a read then shows a person goes through `inbound_text` (escapes
  for control characters, a bound on line length, the count of what changed).
  Parsers read the raw text. **And it names the encoding:** every text-mode
  subprocess call passes `encoding="utf-8"` beside `text=True` (2026-10-27,
  external review item 3.3). Without it the pipe decodes with the locale's
  encoding, and under a named non-UTF-8 locale such as ISO-8859-1 every byte
  decodes, so cyanrip's UTF-8 tags arrive as mojibake with no U+FFFD for
  `inbound_text` to count. The same file sweeps for that too.
- **Two audiences, two artifacts (maintainer's call, 2026-07-01).** Platterpus's
  app log lands in exactly two places — *not* redundant — and there is **no**
  standalone `.platterpus.log` sidecar:
  1. **Global** `~/.local/state/platterpus/log.txt` — a `LogFile` (`log_files.py`)
     installed once at startup by `logging_setup.configure_logging`, capturing
     every line since launch across *all* rips and *before any rip starts*. It's
     the cross-session catch-all for **program-level failures** — the only record
     when a rip never begins (a drive/permission/dependency problem, a crash
     during disc scan).
  2. **Per-album, embedded in the JSON** — this rip's session log lives *inside*
     `<Album>.platterpus.json` under `debug.lines` (scoped to this one album —
     other rips filtered out via the rip-epoch windows in `main_window_rip`, fed
     by the in-memory `SessionLogBuffer`). The JSON is the single, complete,
     self-contained **debug/LLM artifact** for that album's rip: verdict + every
     verification result + checksums + timing + loudness + read-speed history +
     the embedded log. **Humans read cyanrip's own `.log`/`.cue`** that sit beside
     it; the JSON is for machine/LLM consumption and deep debugging.
     The `SessionLogBuffer` is held at **DEBUG always**, independent of the
     Settings *debug logging* toggle (v0.4.13) — it's in-memory and bounded, so
     capturing DEBUG is free, and it means every report is verbose enough to
     debug from *out of the box* rather than only after a user enables the toggle.
     The toggle governs only the on-disk `log.txt`'s verbosity (item 1).
     **Bounded as head and tail, the gap counted** (2026-09-28): the first
     `_HEAD_RECORDS` lines of the session are kept for its whole life, the most
     recent slide, and what falls between is counted, so `debug.lines` carries
     one marker naming how many lines were dropped and when, and `debug.scope`
     says `INCOMPLETE` with the same count. The cap used to evict oldest-first,
     silently: a long session's report lost its launch context and still called
     itself "since launch".
  We deliberately do NOT also write a plain-text `.platterpus.log` sidecar — it
  duplicated cyanrip's human `.log` (for people) and the JSON's `debug` block (for
  machines), so it earned its place in neither. The global log is the program-
  failure catch-all; the JSON is the per-album debug record. Removing either loses
  a case the other can't cover.
- **A folder made once is not there for good** (TASKS R436, 2026-12-26). A path is
  a claim about the moment it was made; a rip takes an hour and a test run
  eighteen, and a person can move or delete a folder in either. Whatever writes
  into a folder for that long holds it open (`folder_watch.FolderWatch`) and asks
  for it again when it has something to write, never once at the start. When it has
  left, the work goes on in a folder made again under the same name, and the record
  says where the first one is. A text in hand that no file will take goes into a
  record that will (`_do_record_kernel_log`), because a capture is the evidence and
  its file is only where it is kept.

### 3.7a Error reporting — the design of record

> *"Do a full check for error reporting to both Cyanrip and Platterpus, as many and
> as full surface coverage as possible, even if you think it's not needed. I want
> full error and reporting to the output log file (JSON) as possible for future
> debugging. Be thorough and verbose; make finding errors easy."*
> — maintainer, 2026-08-04

§3.7 above is the *rule*, as a list of bullets; this is the **design that satisfies
it**, and what each surface is for. `CLAUDE.md`'s *diagnostic completeness*
convention is the law; everything here is how the codebase meets it, written so a
reader can check rather than trust. **Read this before adding a failure path**;
the step-by-step recipe is in §4 (*Add a failure path*).

*(Absorbed the former `error-reporting.md` on 2026-08-06. It restated §3.7's
rules at length one screen away from them, which is the two-maps-one-territory
problem: a reader who found one had no way to know the other existed. Companions
are unchanged — [`testing.md`](testing.md) for the rules a change is held to,
[`dependency-contracts.md`](dependency-contracts.md) for what each external tool
may be asked and is expected to say.)*

#### The finding that produced all of this

Four parallel read-only audits ran on 2026-08-04: subprocess capture, swallowed
exceptions, the JSON report surface, and user-facing surfacing. They produced a
ranked list of about forty findings, and the striking thing is the shape they
share.

**Almost none of them were "we never obtained the fact."** They were *"we had the
fact and discarded it"* — which `CLAUDE.md` already calls the worse of the two,
because the artifact still **looks** complete. Three examples, in order of how
badly they read:

- `flac_verify`, `transcode` and `flac_recompress` (removed 2026-10-07) each
  declared their injected command seam as `Callable[[list[str]], int]`. Each
  one's default runner captured the tool's stderr, logged a line or two, and
  dropped the rest. So a report could say *"FLAC verify FAILED for 3 file(s): a,
  b, c"* and could not say **what `flac` said about them**. Not an oversight at a
  call site — a **missing channel**, which no amount of care at the call sites
  could have closed.
- `metaflac` runs on **every** rip — it is how the user's edited tags reach the FLAC
  and how the cover art is embedded — and logged nothing at all on failure. The
  argv, the exit code and the output were discarded at the point of failure; three
  of six call sites then reduced the exception to a one-line warning, and one
  dropped its text entirely.
- The rip-failure report exists for rips that produced **no log at all** — the
  most-broken ones — and passed neither `artifacts=` nor `debug_log=`. The worker's
  `captured_stdout`, built with a head, a counted elision and a tail *specifically
  to survive a kill*, was discarded; the always-DEBUG session buffer was not
  embedded; and `log.txt` is INFO by default while every ripper line is written
  with `log.debug`, so it was not on disk either. The ripper's entire output existed
  in memory, in a variable the code already knew how to serialise, and reached
  nothing.

**A fourth shape, and the one worth naming loudest:** the two dialogs that tried
hardest to be helpful — by actually naming the log file — were the two that named
it *wrong*, hardcoding the log's path of the time against an XDG-aware
`paths.py`. Twenty others said *"see the log"* and named nothing. The failure was
not twenty forgetful authors; **it was that there was nothing to call.**

#### The four obligations, and where each is met

`CLAUDE.md` requires four things of every external tool we run. Here is the code
that provides each.

| Obligation | Where |
|---|---|
| **Exit code, tri-state** — `null` for a child never reaped is a real answer and is never written as `0` | `adapters/tool_run.ToolRun.exit_code`; `diagnostics.Diagnostic.exit_code`; `outcome.ripper_exit_code` |
| **Exact argv as spawned** | `ToolRun.argv` (read off `proc.args`); `RipWorker._ripper_argv`, snapshotted *before* the read loop so a rip that dies in its first second still carries it |
| **Complete output, stderr merged** | `run_tool` uses `stderr=STDOUT`; bounded by `diagnostics.bounded_output` — head **and** tail, elision counted |
| **A sentence a person can read** | `ToolRun.summary`, `Diagnostic.message`, and the `*Failure.reason` on each adapter result |

**The bounding rule has one home:** `diagnostics.bounded_output()`. It had been
written **three** times with three different limits, one of them head-only — and a
head-only cap drops exactly the last line, which is where a tool puts its fatal
message. Head *and* tail, tail larger, elision counted and marked. **A silent
truncation reads as completeness.**

**Three states, not two.** `ToolRun.started` is the state the old `int` seam could
not express:

- **not started** — a missing binary. A problem with the *pass*: nothing was
  checked, so nothing should be blamed. Abort.
- **started, no verdict** — a timeout we killed. A problem with *this input*: the
  tool demonstrably works. Blame the file, continue, and **name the duration that
  was exceeded**.
- **started, exited non-zero** — the tool refused, and said why.

Collapsing the first two is how a missing `flac` came to be reported as a corrupt
FLAC.

#### The four surfaces, and what each is for

One collector feeds all three. That is the whole design: **two artifacts that
describe the same event differently is the drift this project keeps paying for.**

**`diagnostics.py` — the collector.** Every subsystem records a `Diagnostic`
(severity, namespaced `subsystem.what` code, message, detail, tool, argv,
tri-state exit code, where, track). **One `record()` call writes to two sinks** —
the text log and the report — so they cannot disagree. Four rules are encoded
rather than remembered: (1) recording also logs, not "and remember to log too";
(2) it **never raises**, because a recorder that throws while recording an error
destroys the evidence for the failure it was called about; (3) bounded, with the
truncation stated; (4) tri-state everywhere it matters. The log prefix is a fixed,
greppable token, and *"make finding errors easy"* is a literal instruction:
`grep 'platterpus-diagnostic' <log>` shows every problem the program noticed, in
order, without knowing a single subsystem name. The report's `log_grep_hint` field
prints that exact command with the **real** path.

**`log.txt` — the always-on, cross-session record.** INFO by default. **This is
why the level of a failure record matters:** a diagnostic emitted at DEBUG is
captured, enumerated in the JSON, and *invisible* in the one file most bug reports
contain. Failure records land at ERROR or WARNING; `tests/test_diagnostics.py`
asserts the level, not merely that something was logged.

**`problems.txt` — the problems alone** (`problem_log.py`; the owner, 2026-12-27, TASKS
R462): every record at WARNING and above, beside `log.txt`.

**The app works from its own folder; Downloads holds copies** (`log_copies.py`; the
owner, 2026-12-28, TASKS R508). Both logs and every history are written and read in
`paths.LOG_DIR` alone, `~/.local/state/platterpus/`, where the XDG specification puts
logs. `log_copies.refresh` puts duplicates in `paths.LOG_COPIES_DIR` when the app
starts, after each file to send, and as it closes; nothing reads them back except
`take_back`, at the start, for a file the app's own folder has lost. So either folder
can be deleted, open or closed: what is left makes the other again, and with both gone
the app starts from nothing. **A new history file goes in `LOG_DIR`** and is copied by
its name (`log_copies.is_ours`); read it as if it may not be there.

**A log file is opened again when it is deleted under us** (`log_files.LogFile`), from
its copy when there is one: until R462 the records went on into a file with no name and
vanished. **So what removes a folder of ours for good first calls
`log_files.let_go`**, or the log puts the folder back after the uninstaller said that
everything was gone.

What reaches it is only what something logs, and four things used to log nothing
(`crash_trace.py`): a crash inside a library, a window that stops answering, a stop
from outside, and an error in an object's clean-up. Each run now holds one small file
open in the same folder, which `faulthandler` writes into at the moment of a crash, or
when the window's timer has given no sign of life for 20 seconds; the next start puts
it in the logs and in Copy diagnostics (the `internal.earlier_run_…` codes). Four rules
that keep it honest: the file stays open for the whole run; `hard_exit` says *closed* too, since
`os._exit` skips `atexit`; a file whose lock is held is a run still going; and Qt's
own sentence is written first, because a trace says which threads ran and only Qt says
why it stopped (`qt_messages.py`). **What it cannot see:** Qt's sentence when the crash
comes after Python has begun to shut down; the trace is still there.

**`.platterpus.json` — the per-rip bundle.** Its schema number is
`rip_report.REPORT_SCHEMA_VERSION` (v16 when this was written; read the constant,
not this sentence). `diagnostics` sits right after the generator header, ahead of
`outcome` and the verdict, because it is the first thing anyone
debugging a rip should read. `issues[]` is the severity-tagged derived list — the
thing a triager opens first — and it is derived from the *serialised* blocks, never
the raw results, so it can never disagree with what the report shows. `issues[]`
being empty means **"nothing reported a problem"**, which is *not* "everything was
verified". Every surface that renders it says so.

**`Help → Report a problem → Copy diagnostics` — the surface for failures outside a rip.** The
per-rip JSON is the richer bundle, but it exists only for a rip and is reachable
only from the rip pane. A setup failure, a dependency-check crash, a failed update
or a drive probe had no copyable surface at all. This one renders the version
**pair**, the environment and every diagnostic recorded this session, from the same
collector. What it shows and copies has been through the report bundle's own
replacement since 2026-12-21 (TASKS R405, `paste_redaction.py`): every error box
sends the person to paste it into a public issue, so home folders become `~` and the
computer's name `host`, and the text ends by saying how many were replaced.

#### The severity contract

Three levels, and the distinction is load-bearing: if everything were escalated,
the level would carry no information and a reader scanning for problems would be
back to reading everything.

| | Means | Example |
|---|---|---|
| `error` | The user experienced a failure, or a claim we make is invalidated | the ripper exited non-zero; a FLAC master failed its decode test |
| `warning` | Something degraded, was skipped, or could not be measured. The rip may be fine | CTDB unreachable; a dependency below its minimum; a non-zero *probe* exit; the library move failed (the audio is still where the rip put it) |
| `info` | Notable, not a problem — because *"why did it choose that?"* is a real debugging question | the release genuinely has no cover art; the ripper build could not be identified (`not_determined`) |

**An unrecognised severity becomes `error`, never `info`.** Guessing downward would
hide a problem, and that is the wrong place to be optimistic.

#### Codes

`Diagnostic.code` is a stable, machine-greppable key: namespaced `subsystem.what`,
listed in `diagnostics.KNOWN_CODES`. The **message** is for a person and may be
reworded freely; the **code** is a contract, so a bug report can say *"seven
`ripper.stall_detected` in one rip"* without anyone parsing prose. An unlisted code
is **recorded anyway** — losing a real diagnostic to a taxonomy quibble would be
absurd — and logs a warning so the list stays honest. Because the runtime behaviour
is deliberately forgiving, the gate lives in the tests:
`test_every_wired_code_is_a_known_code`.

#### What is enforced, and by what

Every rule above has a test, because **a comment where a check belongs is not a
fix** — and this project has now watched that lesson arrive from five directions.

| Rule | Enforced by |
|---|---|
| Every failure-prone subsystem records | `tests/test_diagnostics.py::test_every_failure_prone_subsystem_records_a_diagnostic` — requires the module to **both** import the collector *and* name its code, because a label match alone answers "did they name it" and not "did they write it" |
| Failure records land at a level `log.txt` keeps | `…::test_a_failure_record_lands_at_a_level_the_default_log_file_keeps` |
| A crash, a freeze, a kill or an error in a clean-up is in both problem logs at the next start | `tests/test_crash_trace.py`, which crashes, freezes or kills a real process each time |
| Emptying Downloads loses no problem, and an uninstall leaves no log behind | `tests/test_problem_log.py` |
| Wired codes are known codes | `…::test_every_wired_code_is_a_known_code` |
| No message says "see the log" without naming it | `tests/test_failure_surfaces.py` |
| No module hardcodes the log path | same file — with an allowlist that must still *contain* what it excuses |
| `report_types.py` describes the whole report | `tests/test_report_types_completeness.py` — a runtime sweep over a real report |
| `issues[]` flags each thing it now flags | `tests/test_rip_report.py`, one test per code |
| The rip-failure report embeds the ripper's output and the debug log | `tests/test_ui_main_window.py` — revert-proven |

**Every sweep carries a floor.** *"Can this check be satisfied by finding
nothing?"* — an examined-count assertion is the answer, and two of these sweeps
have floors on *both* the population and the per-item count.

Two of the checks written that session were themselves wrong on the first attempt,
in the two ways `CLAUDE.md` predicts: the "see the log" sweep fired on a **comment
documenting a fix** — a check satisfied by the wrong thing; and the wiring sweep
reported `ctdb_client.py` as unwired because its import shares a line with another
name. It reads the AST now: **a matcher narrower than the language it inspects
produces confident wrong answers**, and a false failure trains people to ignore a
check as surely as a false pass lets a bug through.

#### What we ask of the ripper, and what it asks of us

The seam is bidirectional (`CLAUDE.md` rule 12), so error reporting is a
**bilateral** obligation, carried in the handshake rounds rather than assumed.

**What we already rely on, and now consume in full:** cyanrip's exit code, its
fatal-message inventory (the matcher is built from their published format strings
rather than any list either side maintains by hand — `ripper_messages.py`), the
`Invoked as:` line so a mangled argument is visible from both ends, and the build
tag in its version banner.

**What we commit to, in both directions:** print a diagnosable line on **every**
fatal path; capture the other side's exit code, exact argv and complete output;
flush before exiting; and **show the user the dependency's own sentence** rather
than a generic failure. *Capture without surfacing is the same bug from their
side* — 21 of cyanrip's fatal strings were captured and never surfaced once, which
is what `tests/test_ripper_error_surfacing.py` exists to prevent recurring.

**What the ripper says before its log exists, asked in round 7 and answered since.**
Seven of the ripper's refusal paths fired *before* its logfile existed, so nothing in
the archived log could show them. The question was whether to open the logfile earlier
or to write down that those lines go to stdout only. The fork did both halves. What is
said before the logfile opens is now kept and written into it, between `--- output
before this log was opened ---` and `--- end of pre-log output ---`. A run refused
while its arguments are checked opens no logfile at all, and the provider contract
says so (`cyanrip@773afa27:PROVIDER-CONTRACT.md`, P2 to P4). For that last case the
evidence is stdout, which we capture for exactly this reason, and the `--diagnostics`
record, which every rip of ours asks for.

### 3.8 Live status surfaces announce, focus-safely (accessibility)

A passive `QLabel`/banner that changes text is **invisible to a screen reader**
unless the widget takes keyboard focus — and stealing focus mid-rip is exactly
what an accessible app must never do. So every *live* status/verdict surface
(rip status line, verdict banners, CTDB line, wizard steps, install rows,
Settings validation, MB identification outcomes) also calls
`ui.accessibility.announce(widget, message)` — Qt's announcement event, the
desktop `aria-live`: spoken by assistive technology while focus stays put.
Rules when adding one:

- **Announce state changes, never repaints.** A percent/ETA tick is not news;
  throttle like `RipProgress.set_status` (dedup on `status_phase_key`, the
  clause before the "…") or on the full text for low-frequency lines.
- **Outcomes, not transients** ("querying…" is silent; "1 match: …" speaks).
- The helper **never raises**, feature-detects the Qt API, and is a cheap no-op
  offscreen — safe to call unconditionally; tests monkeypatch the *importing
  module's* `announce` name (§5.1) and assert on the messages.
- Also keep every affordance **keyboard-reachable**: Qt gives
  keyboard-selectable labels only `ClickFocus` (set `StrongFocus` explicitly —
  the disc-ID labels bug), QLabel links need `LinksAccessibleByKeyboard`, and
  prominent buttons carry unique `&`-mnemonics per window
  (`tests/test_ui_accessibility.py` pins the uniqueness).

### 3.8a Progress: the bar is a display, the estimator needs the raw signal

`RipWorker._progress_for` turns each ripper progress line into **two** numbers: the
album bar (0-100 across the whole rip) and the current operation's own percentage.
The album bar is deliberately **monotonic** — `_bump_overall` clamps it so it can
never go backwards, because a bar that retreats reads as a fault.

That clamp is fine for a bar and a trap for anything that *infers* from it. A secure
re-read (`-Z`) reads a track the bar has already counted, so `_overall_from_track`
returns a lower value and the clamp pins the album fraction for the entire re-read —
minutes at a time, by design, on a perfectly healthy drive. Two inferences read that
fraction and both described the clamp instead of the disc: the stall detector
announced *"stuck on a hard-to-read spot (a scratch or smudge)"* and the ETA divided
the remaining fraction by the leftover noise and reached 5h40m (measured twice in one
rip, 2026-08-05; `docs/testing.md` §5.ah).

So, when you add anything that reasons about rip progress:

- **Derive it from the raw per-operation percentage, or from a second signal** —
  never from the clamped album bar alone. `_note_task_progress` maintains both:
  `_task_forward_at` (the last time the operation's own percentage really advanced,
  which is *liveness*) and `_reread_pass` (how many times the current track's read
  has restarted, which is *why the album bar is pinned*).
- **A liveness check needs every signal to be quiet, not one.** Firing on a single
  quiet signal cries wolf; exempting a phase restores the hang the check exists for.
  `tests/test_rip_worker.py::test_a_genuinely_wedged_drive_is_still_reported_stalled`
  is the converse guard — keep one whenever you add a suppression.
- **When you cannot measure, hold the last value and say why.** `· verifying track 3
  (re-read 2) · about 54m left` is the shape: a number that stops moving with a
  reason beside it. Blanking the estimate reads as a hang; recomputing it from a
  pinned input is how both of the above happened.
- **Every branch of the estimator records an `eta_trace` sample, tagged with the
  branch that produced it** (`computed` / `held_*` / `rereading` / `stalled`). The
  first version recorded only fresh measurements, and the resulting holes in the
  shipped trace landed exactly on the minutes worth analysing.

### 3.8b Tables: size a column to what it *can* hold, not to what it holds now

`ResizeToContents` looks like the right answer for any column whose width should
follow its text, and it is — right up to the point where that text changes while the
user is watching. The Status column in the track grid changes on every track
transition, so the grid re-laid-out roughly **twice per track**, sliding the Title
text sideways 28 times over a disc (measured 2026-08-05; `Status` swung 48 → 67 → 53
px and the stretch columns absorbed it).

The pattern that replaced it, and the one to follow for any new grid:

- **One column stretches. Every other column is `Interactive` at a computed width.**
  `Interactive`, not `Fixed`, so the user can still drag; what they cannot get is the
  table rearranging itself under them.
- **Compute the width from the widest string the column can EVER hold**, and derive
  that from the same table the cells render from — `track_table.status_column_width`
  reads `_STATUS_DISPLAY.values()`, so adding a status widens the column with no
  second list to update. A hand-written list of specimen strings is a copy, and it
  goes stale silently because a narrow column elides rather than errors.
- **Size for the domain, not for this disc.** The `#` column is sized for `"99"`, not
  for the disc's own highest track, so a 9-track and a 14-track disc render
  identically — otherwise the column changes width *between* rips instead of during
  one.
- **Recompute on a DATA change, never on a status change.** `_apply_column_widths` is
  called once at construction and then from `set_release` /
  `set_placeholder_tracks` / the album-artist propagation, and from nowhere else.
- **Two `Stretch` columns split the remainder evenly**, which is almost never what you
  want: it gave a column repeating `"The Police"` the same width as the column of long
  varied titles. Stretch the one that needs the room; size the other to its content
  with a **cap** (a share of the table) so an outlier row cannot crowd the first out.
- **The pure width functions take a `measure` callable** so they are testable without
  a laid-out widget, and the widget wrapper is a thin `resizeSection` loop that never
  raises — geometry polish must not be able to take a rip down.
- **A design that cuts text says which text, and the gate holds it to exactly that**
  (2026-10-05, C6). This grid's rows are one line and its widths do not move, so a
  title longer than the window, or a credit longer than Artist's share, is elided by
  design. The conformance matrix measures the grid with a disc of real-length titles
  and credits and allows exactly those two cuts, judged against
  `track_table.designed_column_widths` (the composition the table itself applies),
  and refuses every other: a fixed column too narrow for its own text, or a Title
  squeezed because another column took more than its design gives it
  (`tests/test_ui_conformance.py::track_table_cut_by_design`).

And one Qt fact worth knowing before you tune anything: **`QSplitter.setStretchFactor`
distributes only the space left after each pane's `sizeHint`.** When the hints already
fill the window the factors are inert — measured across four factor sets and four
window sizes with byte-identical results. If a pane opens too small, `setSizes()` on
first show is the lever, not the factors (`main_window._apply_pane_shares`); apply it
**once**, or it silently undoes the user's dragging.

### 3.9 Variable-length panes: wrap the labels, give it one scroll surface, and never nest two

Two distinct failure modes, one root cause: **a widget whose content length is
data-dependent will demand more room than the window has, and Qt's response to
"not enough room" is not what you would hope.** Both shipped (fixed in v0.5.14
and v0.5.15) and both were invisible on a maximised window.

#### The vertical half: a layout that runs out of room *overlaps*

**A `QVBoxLayout` given less height than its children's minimums does not clip
and does not scroll — it overflows, and overflowing means sibling rectangles
collide and paint over each other.** That is what "the text is on top of other
text" actually is.

Worse, the pane can under-report what it needs, so this can happen even at the
pane's own stated minimum: **a word-wrapped `QLabel`'s `minimumSizeHint()` height
is one line, while its `heightForWidth()` is two or three.** The layout computes
the pane minimum from the one-line figures, then allocates using
height-for-width, and the difference is the overlap. Measured on `RipProgress`
with a real rip log at 940 px wide: minimum height reported **326 px**, height
actually allocated **~405 px** — and below 326 px the verdict banner was drawn
across the live-log box and the CTDB line across the AccurateRip table.

**So: any pane whose text length depends on the data needs a scroll surface**
(`QScrollArea`, `setWidgetResizable(True)`, `QFrame.Shape.NoFrame`). That converts
"not enough room" from a paint collision into a scrollbar, and keeps the pane's
own minimum small so a long report never dictates a tall window.

> **Rejected alternative, so nobody re-derives it:** teaching every wrapped label
> to report its true height-for-width *does* remove the overlap — and drives
> `RipProgress`'s minimum height to **1418 px**, demanding a window taller than
> most screens. Measured before choosing.

A pane whose minimum is already honest needs no scroll area — `DiscInfoPanel` is
a grid of short values and was measured clean at every size down to 300×80. Don't
add one reflexively; measure.

**Amended 2026-11-23 (TASKS R179): the fixed HEADER band reports its true
height, and only it.** The rejection above was of making the *whole* pane honest,
the tabs' paragraphs included. The header (the progress bar, the status line, the
verdict banner, the reconciled verdict line and the warnings) is never scrolled by
design, and with the rip pane's results table gone the splitter gave the pane
less room: measured at 1000×860 after a rip, the reconciled line's last line was
drawn under the tab strip. So `RipProgress._fit_minimum_height` sets the pane's
minimum to the header items' height-for-width plus the tabs' and the footer's own
minimums, recomputed on every `LayoutRequest` and `Resize`; the tabs keep their
scroll surface and their small minimum. The splitter honours the minimum, so a
long verdict takes its room from the track list (which has its own floor), and a
window too short for both scrolls its page. `DiscInfoPanel` does the same since
its share of the split became 0 (it takes exactly its rows' height): its fold
changes that height, and a one-line minimum let a Steam Deck window squeeze its
Disc details toggle (`tests/test_ui_conformance.py`, button_floor).

#### The corollary: **never nest one scroll surface inside another**

Wrapping the whole of `RipProgress` in one scroll area fixed the overlap and
immediately caused the next complaint, because a `QTableWidget` and a
`QPlainTextEdit` *are* scroll areas: inside the outer one they became nested, and
the pane showed **two vertical scrollbars 15 px apart** (measured at x=911 and
x=926 on a 940×400 pane) with the wheel acting on whichever the pointer was over.

The repair that looks obvious does not work. Sizing the table to its content and
setting `ScrollBarAlwaysOff` removes the second bar — and **a nested scroll area
with nothing left to scroll does not pass the wheel on to its parent** (measured:
an exhausted inner area left the outer one at 0; overriding `wheelEvent` to
`ignore()` did not help, because `QAbstractScrollArea` handles the wheel in
`viewportEvent` on the *viewport*). So you trade a visible scrollbar for a **dead
wheel zone** over the biggest widget in the pane, which reads as more broken, not
less.

The structural answer, and the shape `RipProgress` now has. *(Until 2026-11-23 the body
had a third tab, "Tracks", holding a results table. Those results now show in the track
list itself, in its Verified column (`ui/track_results.py`, TASKS R179), so the table
measured above is gone; the lesson is not.)*

| band | contains | scrolls? |
| --- | --- | --- |
| **header** | the progress bar, status line, the trust verdict, warnings | no — fixed, always on screen |
| **body** | a `QTabWidget`: *Details* (a scroll area of prose), *Live log* (console) | one tab visible ⇒ at most one scroll surface, never nested |
| **footer** | the output buttons | no |

Rules when you extend it:

- **Put a new scrollable widget in its own tab, or in the fixed header if it
  cannot scroll.** Never inside another scroll area.
- **A tab must not become where warnings hide.** Anything behind an unopened tab
  is invisible, so mark the *tab label* — `_refresh_details_tab_marker` puts a ⚠
  on "Details" whenever a caveat lands there. Mark warnings only; marking neutral
  information trains the user to ignore the marker.
- **The tabs follow the task.** `begin_rip` shows the console, `set_rip_log`
  brings *Details* forward when the rip is over. A tab the user has to go and find is
  worse than a cramped column.
- **`isHidden()`, not `isVisible()`, when you ask "is this widget switched off?"**
  A widget in a background tab is not *visible* even while it holds text, so
  `isVisible()` answers a different question than you meant. (The same
  distinction silently cost 18 px in the table's content-height formula, where
  `horizontalHeader().isVisible()` is False before the widget is shown.)

#### The horizontal half: an un-wrapped label dictates the minimum width

**Every `QLabel` that displays a value or a message the program generates at
runtime gets `setWordWrap(True)`.** This is not cosmetic. An un-wrapped label
reports its *entire single line* as its `minimumSizeHint`, a minimum that
propagates up through every containing layout to the window — so the longest
string that label is ever handed becomes **a width the user cannot resize below**.

This shipped (fixed in v0.5.14). Measured on the real widgets: the results pane's
status label took `RipProgress`'s minimum width from **366 px to 906 px** the
moment it held a genuine end-of-rip status, and `DiscInfoPanel`'s value labels
took its minimum from **208 px to 575 px** with real post-rip values.

> **A correction worth keeping, because the mistake is instructive.** v0.5.14
> fixed this and was reported as the fix for the overlapping text — it was not.
> A stuck minimum *width* makes the window refuse to narrow; it does not by
> itself put text on top of text. That was the vertical mechanism above, and
> wrapping a label slightly *increases* vertical demand (a second line), so the
> width fix marginally worsened the symptom it was credited with fixing. The two
> are complementary — wrapping is what lets the scrolled content re-flow narrow
> instead of growing a horizontal scrollbar — but they are different bugs on
> different axes. **Reproduce the symptom before believing a diagnosis**; the
> tell here was that the report said *smaller*, not *narrower*.

- **Wrap dynamic text; leave fixed captions alone.** A field *name*
  ("MusicBrainz ID") is short, never changes, and its width *is* the column, so
  it stays un-wrapped on purpose. The rule is about text whose length the code
  does not control.
- **Wrapping does not break identifiers.** A disc ID or a CRC is a single token
  with no spaces; Qt still reserves its full width and never splits it. Only
  genuine sentences re-flow.
- **Test the invariant, not the pixels.** Assert that *the same vocabulary
  repeated N times does not change* `minimumSizeHint().width()` — a wrapped
  label's minimum is its longest single **word**, which is irreducible and
  font-dependent, so an exact-pixel expectation is not portable across CI fonts.
  Each pane also carries a fitness test walking `findChildren(QLabel)` and
  failing on any un-wrapped label holding a long dynamic string, so a new label
  cannot reintroduce this silently. No window needs to be shown for either.

#### And every label built from a value states its text format

**A `QLabel` built from anything but a string literal calls `setTextFormat` right
after it is built: `Qt.TextFormat.PlainText` for text, `RichText` only where the
label renders markup of ours.** Qt's default, `AutoText`, guesses per text: it
treats the label as HTML when its *first line* happens to hold a known tag, then
drops what it cannot render. So the value decides, and an external value decides
badly. Measured on the drive wizard (PySide6 6.11.2, 2026-09-28): a drive named
`<i>odd</i>` lost its name to italics, and one named `TSST <corp> & Co` flipped
the whole label to plain text, which showed the literal `<b>` tags around its
offset. Critical rule #12 is the reason; this is how to follow it in a widget.

- **RichText means every value inside the markup goes through `html.escape`**,
  and the comment at the site says which parts are ours and which are escaped.
  Where the markup arrives from a caller (`SetupCopy.intro`), the caller escapes.
  The check follows each value, not the function: every `{…}` in the markup, and
  every name or call joined into it, must be an `html.escape(...)` call, a number
  with a numeric format (`{offset:+d}`), a literal of ours, or a name bound only
  to those. It traces a name through each assignment and a call into the method
  or function of ours that builds the markup, and reads each caller of a carrier
  such as `SetupCopy` the same way. What it cannot trace fails. (Until 2026-09-28
  it asked only whether the building function called `html.escape` once, on
  anything, so one escaped value vouched for every value beside it.)
- **Plain text keeps line breaks; markup does not.** In RichText a `\n` is a
  space, so a multi-line RichText label needs `<br>`.
- **A literal label holding markup states its format too, when Qt would not see
  the markup.** Qt decides AutoText from the *first line*, so a literal whose
  `<b>` sits below a first line with no tag is shown with its tags as typed
  characters. The uninstall dialog's intro did that until 2026-09-28. For a
  literal the guess is fixed, so the sweep asks Qt itself (`Qt.mightBeRichText`)
  and needs no allowlist.
- **Enforced by `tests/test_labels_state_their_text_format.py`, with no
  allowlist**: an exemption list is how a sweep stops enforcing anything.
  `QMessageBox` has its own sweep (`tests/test_message_boxes_are_plaintext.py`).
- **A label given its text LATER states its format where it is BUILT.** Most
  labels that show a value are built empty and filled by `setText`, so the
  decision belongs right after `QLabel("", self)`, not beside the `setText`.
  Enforced by `tests/test_labels_given_text_later_state_their_format.py`
  (2026-10-05), which traces every `setText` / `setInformativeText` (and a
  `setText` passed as a slot) back to where its widget is built: through
  `self.<attr>` across a mixin family, a helper that returns the label, a dict of
  labels, and `isinstance`; a call into Qt by its return type in PySide6's own
  stubs. What it cannot trace is listed in a ratchet that may only shrink, and a
  PlainText label handed markup of ours fails too, since it would show the tags.

### 3.10 Unattended testing: the script console, and why a subsystem needs a surface

**The rule this section exists to state:** *a subsystem is not shipped until
something in the application can reach it.* `docs/testing.md` §5.p says a
documented capability is not a capability; this is the same rule one step
earlier — an **implemented** capability is not a capability either.

`src/platterpus/uiscript/` was built to a maintainer request, with a parser that
never raises, a closed verb vocabulary, a `QTimer`-driven runner, a transcript
renderer and its own test file. It shipped with **no menu item, no dialog and no
CLI flag**: `grep -rn 'uiscript' src/ --exclude-dir=uiscript` returned nothing.
The changelog announced it, so from the outside it looked delivered. The check
that would have caught it is one line — *does anything import this?* — and it is
worth running on any package added as "the subsystem for X".

**The shape now, and the seam to extend.**

```
uiscript/script.py    parse(text) -> [Step]        pure, never raises
uiscript/verbs.py     VERBS, OPENABLE,             the single vocabulary table
                      verb_reference()
uiscript/runner.py    ScriptRunner(window)          one step per event-loop tick
uiscript/report.py    RunReport -> text / dict      the transcript
uiscript/blocks.py    BLOCKS, combination()        the catalogue of test blocks
uiscript/prebuilt.py  PREBUILT                     each pre-built test, once
uiscript/run_block.py expand_run_blocks()          run-block, expect-repeats
ui/dialogs/script_console.py                        the SURFACE (menu, buttons)
ui/dialogs/run_tests_dialog.py                      Run tests…: choose, then run
```

**Tests are built from blocks** (TASKS R188, the owner's design of 2026-11-17).
`rig_scripts/blocks/` holds the Full acceptance run cut at its section headers
and the Quick check cut the same way; `fullacceptance.txt` and `quickcheck.txt`
are generated from them by `scripts/emit_rig_scripts.py`, so **edit a block, never
the file**. A new pre-built test is a row in `uiscript/prebuilt.py` (blocks in
order, a size, and any `Repeat` with its comparisons declared in advance); a new
block is a file under `blocks/` plus a row in `uiscript/blocks.py` naming its
title (a person reads the title, never the name) and the setup blocks it needs.
`run-block` is expanded in `ScriptRunner.start`, before the preflight and the
estimate, so nothing downstream ever sees an unexpanded block.

**A single test's file is the source of the blocks cut from it** (TASKS R260,
2026-12-04). Full acceptance runs every pre-built test that uses the reference
disc, and the bundles join others, while each single test's own file stays as it
is (the owner: *"leave the single run options as they are"*). So the parts Full
and the bundles need are cut from those files by section, in
`uiscript/derived_blocks.py` (`DERIVED`: the source file, the sections, each
section's new letter, and the lines a cut adds, each with its reason), and written
under `blocks/` by `scripts/emit_rig_scripts.py`. **To put another single test
into Full**, add a `Derived` row, a `KIND_EXTRA` row in `uiscript/blocks.py` at
its place in the run, and a severity and a tier row per new section in
`docs/testing.md` before any run carries it; then regenerate. Edit the single
test's file, never the derived block. A part that needs another disc is asked for
with `swap-disc` (`uiscript/disc_swap.py`): every step after it, to the next
swap, belongs to the disc it asked for.

**The Full acceptance run asks for discs by what they are, never by title** (TASKS R388,
the owner's words of 2026-12-19: *"other users will not have the exact same
disks as me ... do not ask for specific disk"*). The disc it starts on is
recorded by `start-disc` (MusicBrainz must know it and it must have at least 5
tracks), and its other discs come through
one **disc loop**, `run-block discloop ×6 as disc`: each run asks for ANY disc
(`next-disc`), says what it is (`classify-disc`, against the catalogue of needs
in `uiscript/disc_roles.py`), and then runs every part that disc fills, each of
whose sections opens with a **gate**, `if-disc fills <need>`, which declines
the rest of the section (recorded, never failed) unless the disc in the drive
is the one the run gave that need. One disc fills every need it meets and no
need is filled twice (`uiscript/disc_ledger.py`), and every fact says how it is
known: measured, offered by the person, recognised, or not determined. After the
loop, `disc-needs` says which disc filled each need and why the rest were
declined; a required need still open fails. **To add
a need**: a `Need` row in `disc_roles.NEEDS` (its generic name, the request a
person reads, why, the property, and its `meets` arm), its part as a block whose
every section opens with `if-disc fills <key>`, the part added to
`derived_blocks.COMPOSED["discloop"]` in the order it must run on a disc, and a
severity and tier row per section. **Steps written for one rig's own disc** (a
drive investigation on that disc's tracks) stay, behind `if-disc is <disc ID>`,
so they run on that disc and are declined on anyone else's; the IDs live in
`disc_roles.RIG_DISCS`. A block `run-block` runs may not run another, so the
loop's one run is **joined** from its parts by the generator
(`derived_blocks.COMPOSED`); edit the parts, never `discloop.txt`. Sweeps that
read a run's sections read each `run-block`'s block once, in its place, so the
loop's sections are classified like any other (`tests/test_rig_scripts.py`).

Three entry points, **one method**: Tools → Run tests… → Edit script…, `--run-script FILE`, and
the config's `test_script_autorun` all call
`MainWindow.open_script_console(autorun=...)`. Adding a fourth (a D-Bus hook, a
hotkey) means calling that method, never re-describing how a batch starts.

**Adding a verb** is a table row in `verbs.py` plus a `_do_<name>` handler on
`ScriptRunner` — and the two are swept against each other, in *both* directions,
by `tests/test_uiscript.py`: a verb flagged `implemented` must have a handler, and
a handler must not exist for a verb flagged otherwise. That sweep exists because
13 of 25 verbs once parsed, arity-checked, passed the unsafe gate and then failed
at **run** time, which for an unattended batch means dying mid-run against a
reference that promised the command would work.

**Three hard constraints on any new verb:**

1. **Nothing blocks the tick.** The runner lives on the GUI thread and its whole
   design (§3.2) is that a modal dialog's nested event loop still delivers timer
   events. A verb that needs a subprocess starts it on a daemon thread and lets
   the tick poll — see `_CyanripJob`, and note that the first version of the
   `cyanrip` verb did *not* do this and argued for the exemption in a docstring.
2. **Any route to the ripper re-establishes the argv chokepoint by delegating to
   it.** `sanitise_cyanrip_args` calls into the same refusal
   `assert_metadata_lookup_disabled` raises, byte-for-byte, and a test asserts the
   text is identical. A second copy of a safety check is a second thing to drift
   (Critical rule #12, the outbound half).
3. **A route to the ripper that can write gives it a working folder: the rips
   folder.** cyanrip resolves `-D`, `-F` and `--diagnostics` against the folder it
   runs in. The `cyanrip` verb ran with none until 2026-09-28, and that night's Full
   acceptance run wrote section P3's `-D r16deemphon` (a commercial track, its log and its cue)
   into whichever folder the app had been launched from. The verb now reads
   `output_dir` when the step runs (`runner._ripper_workdir`), the same field the
   app's own rip passes as `cwd`, and refuses when it has none.

**Everything Platterpus makes is in ONE folder, `~/Downloads/output-platterpus/`**
(`paths.OUTPUT_DIR`; the owner, 2026-12-26: *"bundles, logs, etc, should all be in 1
location"*; TASKS R442, `PLANNING.md` KDD-54):

| Folder | What is in it | Constant |
|---|---|---|
| `bundles/` | the files to send, each one named for what it is and when | `paths.SEND_DIR` |
| `logs/` | copies of the app's logs and histories; the app's own are in the state folder (§3.7a) | `paths.LOG_COPIES_DIR` |
| `tests/` | one folder per test run | `paths.TESTS_DIR` |

**It is output only** (the owner, 2026-12-28, R508): nothing the app needs is kept here,
and any part of it may be deleted at any time.

Downloads is where the desktop says it is (`user_dirs.py`), not a name we assume.
`old_places.py` and `log_copies.take_back` move an older version's logs to the state
folder at the first start.
**Extending it:** a new kind of generated file goes in one of the three, and gets a
line in `old_files.py` so *Tools → Clean up old files…* can clear it; a file the app
reads back goes in the state folder, and one it must never lose goes with the settings.
**A copy in there is a copy, never a link to a file in use** (TASKS R509): a hard link to
the log made a finished test's folder change with every line the app wrote, and the
clean-up took it for one in use for as long as the app was open.
**Not in it,
on the owner's word the same day:** the app, its dependencies, the settings and the
music, each in its usual place or the one the person chose. Nothing may remove the
music: the uninstaller and the clean-up both ask `user_locations.would_take_music`
of every path before it goes (TASKS R445).

**Everything a test run makes lives in ONE folder inside it, and nothing is written
outside that.** Maintainer, 2026-09-11: *"stop polluting my home directory"*. That
gave the rig one parent, `~/platterpus-rig/`, until R442. Then, 2026-09-24: *"keep this all contained to 1
folder, build a bundle and screenshots from there. i want to track down this
stuff"*. At that point one acceptance run still wrote to five places: its
session folder, the runner's own folder in the app's data directory, a second
bundle beside that, the real bundle in `~/Downloads`, and the rips in the user's
library. Two of those files were each logged as "SEND THIS ONE FILE".

`test_session.SessionLayout` now puts everything under `root`:

- `evidence/` — the transcript, the runner's `run/` folder (report and
  screenshots) and the staged logs;
- `rips/` — the run's `output_dir`, with `library_dir` emptied for the run and
  both restored afterwards. It is also the `cyanrip` verb's working folder, so a
  script's relative `-D` lands here, and the album scan finds such a folder by
  the log cyanrip wrote in it (`test_session.RIPPER_LOG_GLOB`), since no app rip
  wrote a report there;
- the working files the one bundle is built from.

The runner is contained with `ScriptRunner.contain_in`, which makes it write
into that folder and build no bundle of its own.

**The one file to send is in the ONE folder of files to send** (the owner,
2026-12-05: *"make it so everything, all logs and files are all in the same
locatoin to get here, i dont want to need to look around"*; TASKS R270). The
session's bundle had sat inside its session folder while a `--run-script` run's
and every report bundle went to the hidden `~/.local/share/platterpus/bundles/`,
and the Disc census script's closing lines named that one. Every bundle of every
kind now goes to `paths.SEND_DIR` (`bundles/`, beside the session folders'
`tests/`), named for what it is and when by `send_folder.bundle_kind`
(`platterpusDisccensus20261205t161014z.tar.gz`, `platterpusReportbundle…`); the
closing dialog opens that folder, Help → *Report a problem* → *Open the folder of
files to send* opens it at any time, and every rig script's DONE lines name it in the same
words (`tests/test_send_folder.py`). During a test run a rip's report bundle
stays in the session's `ripbundles/`: the test bundle carries the same, and a
Full acceptance run's sixty would bury the one file. Pruning counts each kind on
its own, so a day's report bundles never prune a test bundle. **Extending it:** a
new route that writes a bundle passes `dest_dir=paths.SEND_DIR` (read when it
writes, so the suite's `conftest.py` can move it) and a `kind` from
`send_folder.bundle_kind`; a new kind of file the bundle must carry goes on
`evidence_bundle.ALLOWED_SUFFIXES` only if it is text, and gets a filed name in
`scripts/evidence_names.py`.

**The rips are a sibling of `evidence`, never inside it**, and the stager
refuses them by name. `evidence` is archived under the allowlist that admits
`.png` for our own screenshots, and an album folder's `.png` is record-label
artwork (Critical rule #8). Album text reaches the bundle only through
`build_bundle`'s strict album channel.

A new artifact a session produces goes into this layout. It never gets a
location of its own.

#### Moved from `CLAUDE.md` (2026-09-26): A new testing capability is a SCRIPT VERB — the convention in full

*Verbatim from `CLAUDE.md` at `f5305a7` (Code conventions, the script-verb bullet), moved here when that file was trimmed to its rules and pointers. Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section.*

**A new testing capability is a SCRIPT VERB. A CLI flag is the exception, and it has to be argued for.** (Maintainer directive, 2026-08-11: *"the entire point of adding the ability to run scripts is for this. you dont need to build special arguements unless absolutely needed."*) The script language (`docs/script-language.md`, generated) is where this project's tests are written, so a capability the language cannot reach is a capability the tests cannot reach — and the person who wanted it ends up composing a command line instead of writing a test. **Default: add a verb to `uiscript/verbs.py` + a `_do_<verb>` handler, and regenerate the page.** A `--flag` is justified only when a verb genuinely cannot serve: no GUI exists at that point (`--doctor`, `--version` run before `QApplication`), or an **external caller in another repository** must invoke it (`--rig-check`, which the cyanrip fork's own script calls so both projects append to one manifest). *"A flag was easier to write"* is not a reason; neither is *"it felt like a terminal thing"*. When both are warranted, they are **two thin callers of one function** — never two implementations, because two surfaces that can disagree about what a check found will eventually do so. Enforced by `tests/test_script_surface_is_the_default.py`: the flag allowlist there is a ratchet with a written reason per entry, and it may shrink, never grow.

### 3.11 Say what you are about to do, not only what you did

`rip_plan.describe_rip_plan` emits a `[plan]` block before a rip spawns anything.
It is worth understanding as a *pattern*, because the failure it addresses recurs
wherever this app decides something on the user's behalf:

- The app builds the ripper's argv, so the flags are **our** decision.
- The only record of that decision was the finished artifact — post-mortem.
- One setting had two modes hiding inside one on/off (`-Z` on at 2, but *dynamic*:
  pass 1 carries no `-Z`), so "on" was true and uninformative.

The plan is a **pure function of the parameters** and deliberately *not* a second
argv builder. It describes the builder's inputs and the one decision the worker
makes above it, naming the flag each becomes. That gives two independent records
of the same choice — the plan and the log's `Invoked as:` — and a disagreement
between them is a finding you can only notice because both exist. It also states
**positively** what never varies: that `--diagnostics` (`-j` until the fork's `.23`) is
always sent, and that the cache probe (`--cache-probe`) never is, because "absent from
the plan" and "we never send it" look identical to a reader. *(Until 2026-09-05 no rip
sent `-j`, and the plan went on saying so after the first one did, until the fork's
round 16 lap 4 pointed it out: a true sentence that a later change made false.)*

Reach for this whenever a surface would otherwise only be able to report a choice
after the cost of acting on it has been paid.

### 3.12 Constructing a window is not the same event as starting the application

Anything that can **interrupt a person** — a modal, a notification, a check that
ends in a prompt — is armed from `app.py`'s launch path, never from
`MainWindow.__init__`. `refresh_drives()` and
`schedule_ripper_update_check()` are both called from there, and both say so in
their own docstrings.

**Why it is a rule and not a preference.** The suite builds `MainWindow` directly
in dozens of tests, and several then spin a nested event loop. The automatic
cyanrip check was first armed by a `QTimer.singleShot` in `__init__`; the timer
fired inside one of those loops, the check found no fork ripper, produced a
one-click install offer, and `exec()`d a `QMessageBox` **with nobody to click it**.
The suite stopped dead and stayed there (measured 2026-08-18).

The tempting fix is a test-mode flag the harness sets. **Do not** — it would hide a
real hazard behind a green suite: a dialog that can appear at a moment nobody
chose is a product defect wherever it happens. "A window object exists" is a fact
about memory; "the application started" is a fact about a user sitting down. Only
the second one licenses interrupting them.

**And moving it was only half the fix — the more important half is below.** With
the timer armed from `app.py` the suite hung *in exactly the same place*: some test
drives the real launch path, so the timer was still pending when an unrelated test
called `processEvents()`. Chasing the *scheduler* was chasing the trigger; the
defect was in what the callback did.

### 3.12a A dialog raised from a queued signal uses `open()`, never `exec()`

`exec()` runs a **nested event loop**. That is fine for a dialog a user opened from
a menu — the click is the outermost thing happening, and blocking until they answer
is what a modal means. It is wrong for a dialog raised from a *timer* or a
*worker's `finished`*, because the nested loop is then spun inside whatever the GUI
thread was already doing — a repaint, another dialog's loop, a test's
`processEvents()` — and it does not return until somebody answers. Nothing
guarantees anybody will.

This is the GUI-thread rule arriving from a direction §3.2 does not cover: not *a
slot doing blocking work*, but **a slot becoming blocking work for its caller**.
The `_install_dialog` pattern in `main_window_update.py` already avoids it for the
app's own updater; `_offer_ripper_install` now does too:

```python
self._ripper_offer_box = box          # held on self — the handler outlives this call
box.buttonClicked.connect(self._on_ripper_offer_answered)   # bound method, GUI thread
box.open()                            # shows and RETURNS
```

The state the handler needs (which build, which offer) lives on `self` for the same
reason: a callback that must survive the call that created it cannot close over
locals. `tests/test_ripper_update_worker.py` asserts this on the source, because a
behavioural test for "did it not hang" is a test that hangs when it fails.

**The general question to ask of any new dialog:** *who is on the stack when this
opens?* If the honest answer is "whatever happened to be running", it is `open()`.

**And the companion question: is anybody there to answer it?** An unattended
`--run-script` session drives this same GUI, from under ten minutes (*Quick
acceptance*) to about 5 to 18 hours (*Full acceptance* by estimate; 11½ to 12½ measured on one disc alone, 18 h 40 min with every kind of disc on 2026-12-25 to 26), much of it with nobody watching,
so anything that can raise a dialog must stand down for it — `app.py` does not arm
the automatic ripper check when a script is in play. A modal in an unattended run
does not merely annoy: it blocks the batch, and if answered it can change the
system under test *while the test is running*. Whenever you add something that can
interrupt, check it against all three: **a person is here** (`self.isVisible()` — a
timer armed at launch fires seconds later, and the window may have been closed by
then), **they are not busy** (no rip running, no script driving), and **they asked
for this or it is important enough to ask anyway**.

**And the backstop, for the dialog nobody predicted** (TASKS R195, 2026-11-24).
Standing down is per-caller, so it cannot be complete; the owner's round 42 Full
run sat 3m29s on a *Dependency check complete* box raised by the script's own
`open dependencies`, whose `cancel` had closed a release picker instead. So every
scripted run carries two guarantees that do not depend on the caller: a dialog of
the app's left unanswered for 90 s is closed with **Cancel** and recorded as a
**FAIL** naming it (`uiscript/unanswered_dialog_guard.py`, which looks from the
run's tick and from a timer of its own: a box that a step opens with `exec()` holds
the tick, and Qt does not fire a timer again while its slot runs, TASKS R338; Cancel because it is
the answer that changes nothing, FAIL because a silent click would hide the
defect; a question the app asked in answer to a request from outside the run,
such as a person closing the window, carries `message_boxes.IN_ANSWER_TO_PROPERTY`
and is recorded INFO, a request the run declined, TASKS R398), and windows are shown **without taking focus or coming to the front**
(`ui/dialogs/quiet_presentation.py`: `present_quietly`; ask for the front only through
`bring_to_front`, which `tests/test_scripted_runs_never_wait_or_steal_focus.py`
holds every `activateWindow()` to). Those requests exist only on X11, so they hold
only while the app runs through XWayland: `window_system.py` keeps it there across a
restart, logs the platform Qt really chose, and heads the run's
`WINDOWS-TO-FRONT.txt` with it (TASKS R346). A step that waits for a result must wait for
the result to be *on screen*, not for it to be *produced*: a result held behind
another dialog has not landed.

All three were learned the same afternoon, each from a different surface, each
after the previous one looked like the whole fix. `_maybe_check_ripper_updates`
carries them in that order with the incident behind each.

**A box is a deferral too: the app goes on behind it** (TASKS R487, R490, 2026-12-28).
Modal means that the person cannot click past it. Timers, workers and the tray poll
run on in its nested loop. *Rip on insert* counted down behind a question of Start's
and began the rip; *Yes* then began a second one on the same drive. And a repair began
behind a question that said it had not begun, so the *Yes* was to something else. So:

- **After the last question, look again at what the answer rests on**, and put no
  question below that look (`main_window_one_start.py`'s `_start_still_stands`;
  `tests/test_one_start.py` reads the order from the source).
- **A handler that asks may be entered again by a timer that presses the same
  button.** One flag, set before the first question, cleared in a ``finally``.
- **What it is compared with is noted before the FIRST question**, not on the way. The
  disc was noted after the first of three, so a disc changed during that one equalled
  itself (TASKS R493).
- **Look before the answer is USED, not only before the rip.** A *Yes* that saves
  something saves it for what is selected at that moment. The first drive's read offset
  was saved for the second (TASKS R499). A test that always answers *No* cannot see it:
  cross each question with **each of its answers**.
- **Compare who a thing is, not where it is.** Another drive can take the path of one
  that went away, and the app selects it by itself (`SelectedDriveMixin._drive_now`).
- **An answer is to the question as it was put.** When the facts in it have changed by
  the time it comes, ask about the new ones (`_a_new_rip_may_start`,
  `_ask_before_closing`).

Two corollaries, both cheap:

- **Deferred work must re-check its preconditions when it fires, not when it is
  scheduled.** A delay long enough to be useful is long enough for the world to
  change — the automatic check stands down if a rip started in the meantime,
  because the user came to rip a disc and the install it offers would replace the
  binary doing the ripping. **Stand down is not the same as skip** (TASKS R336,
  2026-12-28): the check now waits (`hold_until_free`) and runs once the rip has
  ended. Skipped, it was not asked again before the next launch, so a person who
  always starts a rip at once was never told that the wrong build is installed.

  **This paragraph was written before the code did it, which is the whole lesson.**
  The three conditions were checked in `_maybe_check_ripper_updates` — the *arming*
  slot — and never in `_on_ripper_update_result`, the slot that actually raises the
  dialog. So the rule was stated one screen from the code that violated it, and the
  method's own docstring asserted *"It does not run during a rip"* as a property of
  the flow when it was a property of one instant. A comment where a check belongs is
  not a fix; found by review the same day it was written.

  **Count the deferrals, and guard the longest one.** There are two here and only
  the short one was obvious: the 8-second timer, and then the *worker's own latency*
  — a manifest fetch plus a `distrobox enter` version probe at 60 s per flag. The
  second is the one where a user inserts a disc and starts ripping. Whenever work is
  handed to a thread, its completion is a second deferral, and the precondition has
  to be re-read there.

  The conditions are a **named method returning a reason** (`_interruption_blocker`),
  not three copies of an `if`, so both call sites ask the same question and every
  refusal can say which condition refused. And there are **three**, not two: *a
  person is here*, *they are not busy*, *nothing else has the floor* — the third
  because a launch-armed timer fires inside the first-run setup question's nested
  `exec()` loop, and a window-modal box stacked on an application-modal one is
  input-blocked with both answers still pending.
- **A worker that was cancelled must produce nothing actionable.** `cancel()` comes
  from `closeEvent`, so its late `finished` lands in a window that is going away.
  It still has to *emit* — a worker that never finishes is a thread `stop_thread`
  cannot join (rule 9) — but it emits a verdict with no action attached.

#### Moved from `CLAUDE.md` (2026-09-26): Did I check the preconditions where the thing HAPPENS, or where it was scheduled?

*Verbatim from `CLAUDE.md` at `f5305a7` (section How to stop shipping the next one), moved here when that file was trimmed to its rules and pointers. Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section.*

**Did I check the preconditions where the thing HAPPENS, or where it was scheduled?** Count the deferrals — a timer is the obvious one, and a worker's own completion is a second, longer one. The automatic ripper check's three guards were read at arming and never at surfacing, so a rip that started during the check got a modal over the live progress view with *"Install it now"* pre-selected (2026-08-18). The rule had been written into `docs/architecture.md` §3.12a *in the same session*, one screen from the code that violated it — a comment where a check belongs is not a fix. Make the conditions a named function that returns *which one refused*, and call it at every point that can interrupt.

*The 2026-11-16 wording, verbatim from `CLAUDE.md` at `3e2f194a` (How to stop shipping the next one), moved here from §5.bw's former list so the question has one home (R236, 2026-11-25):*

- **Did I check the preconditions where the thing HAPPENS, or where it was scheduled?** Count the deferrals — a timer is the obvious one, and a worker's own completion is a second, longer one. Make the conditions a named function that returns *which one refused*, and call it at every point that can interrupt; a comment where a check belongs is not a fix. (`docs/architecture.md` §3.12a.)

### 3.13 Reporting is a feature: the one file a user sends

**The rule.** *Every manual step in a reporting procedure is a thing the software was
supposed to do.* `CLAUDE.md` states it for instruction files — *"never hand back an
instruction file… hand back three steps and a file to run"* — and the same reasoning
applies to what comes back the other way. "Send me the log, the report, the cue and a
screenshot" is four manual steps and a compression, and a folder upload that silently
drops one file is indistinguishable from a step that never ran.

So: **every rip writes one `.tar.gz`, on every outcome**, and the UI hands the user its
location. `evidence_bundle.py` builds it; `main_window_rip._arm_evidence_bundle` (which
snapshots the rip and hands the build to `_launch_evidence_bundle`'s daemon thread)
is the only caller for a rip. A test script run on its own gets one from
`uiscript.runner._write_run_bundle`; a test session, which runs several scripts and
rips, gets one for the whole session from `test_session.finish_session`, and then the
runner builds none of its own (`_builds_own_bundle`).

**If you add an artifact, four things are already decided for you.**

1. **Hook at the single point every outcome passes through, not at the happy one.**
   The rip's call sits inside `_on_rip_finished`'s `finally`, so it also runs for a
   cancel, a failure, and the path where the finish handler itself raised. The rips
   worth sending are exactly the ones a *"write it when we finish nicely"* hook skips.
   Two call sites — one for success, one for failure — would be two things that can
   disagree about what a bundle contains.

2. **Filter by allowlist, never denylist.** Critical rule #8 forbids copyrighted media
   leaving in anything we generate, and the bundle walks a folder that is by definition
   full of FLACs. A denylist of audio extensions is wrong the first time a format nobody
   listed appears, it fails **open**, and it fails **silently**. `ALLOWED_SUFFIXES` is
   text-only; anything else is excluded *and counted*.
   The widened set that admits our own screenshots (`EXTRA_DIR_SUFFIXES`) applies only
   to directories a caller names explicitly, and the album folder is never one — an
   album folder's `cover.jpg` is record-label artwork, so widening globally would sweep
   it in as an invisible side effect of a screenshot feature.
   A single file that sits in no folder the bundle walks goes through `files`, one
   archive name per path, under the same strict set. Today that is cyanrip's
   `--diagnostics` record (`-j` until `.23`), which cyanrip writes in the rips root
   (`diagnostics_record.py`) and which, beside the captured stdout, is the only
   evidence for a rip refused before it opened a logfile. Do not move
   such a file into the album folder to make it collectable: a rip leaves only its
   `.log`, `.cue` and `.platterpus.json` there (the maintainer, 2026-09-27), with the
   music and what Settings asks for: the EAC-compatible log, on by default
   (`write_eac_log_after_rip`), and cover art saved as a file.

3. **Name every omission.** A file that was missing, unreadable, over the cap or the
   wrong type gets a `MANIFEST.txt` row with its reason. A bundle quietly holding eight
   of eleven artifacts looks exactly like a complete one, and the reader draws
   conclusions from the gap. Same rule as `diagnostics.py`: *a silent truncation reads
   as completeness*, and where a file must be bounded it keeps **head and tail** with a
   counted elision, because a tool's fatal message is the last thing it prints.
   **Every included member also carries its SHA-256** (from 2026-10-14, the fork's round
   32 lap 9 S8), in a block of `MANIFEST.txt` lines in `sha256sum`'s own format
   (`bundle_integrity.py`), so a
   receiver checks a filing against the sender's hashes with
   `grep … MANIFEST.txt | sha256sum -c` and needs no parser of ours. The hash is of the
   bytes **written into the archive**, never of the file on disk: a bounded file is
   hashed with its elision marker, because that is what a receiver extracts. The block
   was added after every older block and changed none of them, so an older reader of
   the manifest is unaffected (`tests/test_evidence_bundle_hashes.py`).
   **Home-folder paths become `~` as each text member is written** (from 2026-10-14,
   their S10, `export_redaction.py`), and the replacement comes before the budget, the
   write and the hash, so all three describe the bytes a receiver extracts. A change
   made to evidence is never silent: the manifest names each changed member with its
   count and its hash *before* the change, so the rig's copy still matches. **A member
   whose bytes are signed is the exception, judged by content:** a cyanrip log (its
   `Log FUN512:` line) and our EAC-compatible log (its checksum footer) are written
   byte for byte and named with the paths they still carry, because replacing a path
   would make a genuine log fail its own check. The receiver can verify first and
   replace after, which is what the fork's ingester does
   (`tests/test_export_redaction.py`, run over our own filing of the round 32 run).
   **Our own filing tool does the same since 2026-12-19** (TASKS R392):
   `scripts/evidence_file.py` checks a signed log's signature on the bytes as
   written, and when the log names a home folder, a hostname or a person it files a
   copy with those replaced, its row giving the original's sha256 and saying the
   check passed on the original and that the filed copy no longer passes it. The
   `evidence` branch is public, and 0.7.138's *Stop this track* put the home folder
   into every signed log through cyanrip's `Invoked as:` line.

4. **Off the GUI thread, and it never raises.** Gzipping a 4 MB log plus its rotations
   is not a few-milliseconds operation (§3.2), so it runs on a plain daemon thread —
   not a `QThread`, which would add a `closeEvent` teardown obligation (rule #9) for
   work that owns no Qt object. And a convenience wrapped around a rip that has already
   finished must never surface as a crash after a successful one: `build_bundle` returns
   a `BundleResult` carrying `error`, and the caller reports it.

**Why `evidence_bundle.py` is Qt-free.** The caller passes in whatever in-memory text it
wants embedded (`extra_text` — the diagnostics blob) rather than the module reaching into
the UI for it, and owns the thread. That is what makes the whole thing unit-testable
without a `QApplication`, which is where its audio-exclusion guarantee is actually
asserted (`tests/test_evidence_bundle.py`).

**The archive's name follows the cross-machine artifact rule** — lowercase ASCII letters
and digits only (`CLAUDE.md` → *Artifact filenames that cross machines*). It is going to
be named in a chat message and typed into a file dialog, which is exactly the crossing
that cost a rig run once.

### 3.14 The code conventions and four Critical rules in full — moved from `CLAUDE.md` (2026-11-16)

`CLAUDE.md` keeps only what a session needs on every task: each rule's operative sentence and a pointer here (`TASKS.md` R32, on the owner's word of 2026-11-16). The text below is what it said before that trim, so nothing it carried is lost. **One copy of each (R236, 2026-11-25, on the owner's word):** where an item below condensed a fuller statement already kept elsewhere (the 2026-09-26 move), the item is replaced by a pointer to that statement, after checking it held no clause the fuller one lacks; git keeps the full 2026-11-16 text at `3e2f194a:CLAUDE.md`. Critical rules #1, #2, #3, #5, #6, #8 and #11 stayed in `CLAUDE.md` word for word and are not repeated here; #12 moved to `docs/cyanrip-handshake.md` §7.7o, and the rest of that file to the homes its pointers name.

#### The file's preamble

*Verbatim from `CLAUDE.md` at `3e2f194a` (its opening paragraph), moved here on 2026-11-16 when that file was trimmed to what a session needs on every task (`TASKS.md` R32). Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section.*

This file is loaded by Claude Code on every session in this project. It captures the persistent rules and constraints for the codebase. The **rules** section below the line is locked — do not edit it without explicit user confirmation. The **project operations** section at the bottom grows as the project develops.

#### Code conventions

*Verbatim from `CLAUDE.md` at `3e2f194a` (Code conventions), moved here on 2026-11-16 when that file was trimmed to what a session needs on every task (`TASKS.md` R32). Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section; relative link targets are rebased to this file's folder.*

- **Comments:** heavy. The maintainer has limited programming experience — comment intent, not mechanics. A reader who can read Python but doesn't deeply know Qt or cyanrip should understand the file.
- **Type hints:** mandatory on all function signatures, class attributes, and module-level constants.
- **Modules:** small and focused. Split when a file exceeds ~300 lines. One responsibility per module. The line count is a *heuristic for cohesion*, not a hard cap — don't split a cohesive 350-line file to hit a number, and *do* split a 200-line file that's secretly doing three jobs. A heavily-tested Qt "god-object" (e.g. `MainWindow`) is split via **mixins** the concrete class inherits, so methods stay reachable as `window._x` (which tests and Qt signal wiring depend on) while each concern lives in its own focused file — see `docs/architecture.md`.
- **No clever metaprogramming.** Avoid decorators that mutate behavior unobviously, dynamic class creation, monkey-patching, or "magic" imports.
- **Never block the GUI thread.** *(one copy, R236 2026-11-25: this bullet condensed the full statement at §3.2, *Never block the GUI thread — the convention as stated there*, which holds every clause it had; the full statement is not repeated here.)*
- **Error handling:** catch specific exceptions, never bare `except:`. Log with the `logging` module, not `print`.
- **Validate every input and every dependency output — visibly, and to the log.** *(one copy, R236 2026-11-25: this bullet condensed the full statement at `docs/testing.md` §5, *Validate every input and every dependency output — the full convention* (beside institutional rule 11), which holds every clause it had; the full statement is not repeated here.)*
- **Subprocess output parsing:** robust to cyanrip minor-version output changes. Use named-group regexes, not column-index splits. Parsers of external output **never raise** — they return a best-effort dataclass and get a `hypothesis` "never raises" property test.
- **Say which build produced an artifact.** Where more than one binary can produce output we archive — today the Platterpus fork of cyanrip vs upstream — the artifact must name which, in the rendered log *and* the JSON, and the verdict is **tri-state**: an unrecognised or absent build tag reports "not determined", never the negative. Classification lives in one shared pure module (`ripper_identity.py`) so the log, the report and the UI cannot describe the same binary three different ways. Two logs of one disc from two binaries are not interchangeable evidence, and a version number cannot separate them when the fork tracks upstream versions.
- **A new testing capability is a SCRIPT VERB.** *(one copy, R236 2026-11-25: this bullet condensed the full statement at §3.10, *A new testing capability is a SCRIPT VERB — the convention in full*, which holds every clause it had; the full statement is not repeated here.)*
- **Accessibility is a code convention — target WCAG 2.2 AA.** *(one copy, R236 2026-11-25: this bullet condensed the full statement at `docs/ux-design-principles.md` → *Accessibility is a code convention — the convention in full*, which holds every clause it had; the full statement is not repeated here.)*
- **Naming:** snake_case for functions, variables, modules; PascalCase for classes; SCREAMING_SNAKE_CASE for module-level constants.

#### Critical rule #4 — FLAC is the default and the archival master

*Verbatim from `CLAUDE.md` at `3e2f194a` (Critical rules, rule #4), moved here on 2026-11-16 when that file was trimmed to what a session needs on every task (`TASKS.md` R32). Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section; relative link targets are rebased to this file's folder.*

4. **FLAC is the default and the archival master; MP3, WavPack, and WAV are derived outputs.** (Superseded the original "FLAC only for v1" — multi-format shipped 2026-06-26 with the maintainer's explicit sign-off; FLAC stays the lossless master.) Every rip produces FLAC first (lossless, provably bit-perfect); when the user selects another format in Settings the GUI **keeps that FLAC** and derives the chosen format from it via the *single* post-rip transcode adapter (`adapters/transcode.py`). FLAC and WavPack are lossless; MP3 is best-practice VBR (lossy by design — "not for that use"); WAV is raw PCM with only basic tags (title, artist, album, track number, year, genre) and no cover art — the UI warns (amended on the owner's word of 2026-11-03, after a test through our own transcode measured what a WAV keeps). Every encoder routes through the same dependency self-management subsystem — **no bespoke per-encoder install code**. A new format extends the one transcode adapter + the one dep subsystem; it never gets its own install path.

**Amended 2026-12-05 (TASKS R217, as `PLANNING.md` KDD-48 directed: the rule's list of formats is amended in the change that ships the first new one).** The derived formats are now MP3, WavPack, WAV, ALAC, AIFF, Opus and Vorbis, all from ffmpeg's own encoders through `adapters/transcode.py`, with no new tool. ALAC and AIFF are lossless and proved bit-identical to the master like WavPack and WAV; Opus and Vorbis are lossy and proved to decode whole like MP3. What each cannot carry (ALAC: ISRC, the MusicBrainz IDs and ReplayGain; Opus and Vorbis: ReplayGain and an embedded cover) is `transcode.FORMAT_LOSSES`, and the Settings window says it for the chosen format, the way it always warned about WAV.

**AAC joined on 2026-12-16 (TASKS R318, under the same KDD-48 approval, whose survey listed AAC with the four).** ffmpeg's own `aac` encoder at the *AAC bitrate* setting (96 to 320 kbit/s, 256 by default), in ALAC's `ipod` muxer, so it keeps and loses what ALAC does; lossy, so proved to decode whole like MP3. ALAC and AAC both write `.m4a`, so a rip makes at most one of them (`transcode.extension_clash`, refused at Settings and again where the files are written). `CLAUDE.md`'s rule #4 sentence sits in its locked section, so adding AAC there waited on the owner's word. **The rule's text in `CLAUDE.md` names AAC from 2026-12-16, on the owner's word that day (*"Add AAC to rule #4 (Recommended)"*), since that section is locked.**

#### Critical rule #7 — Documentation currency is part of “Done”

*Verbatim from `CLAUDE.md` at `3e2f194a` (Critical rules, rule #7), moved here on 2026-11-16 when that file was trimmed to what a session needs on every task (`TASKS.md` R32). Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section; relative link targets are rebased to this file's folder.*

7. **Documentation currency is part of "Done."** A change isn't finished when the tests are green — it's finished when the *record* matches the code. This rule is the always-loaded anchor; it **daisy-chains** to the rest, so the one file guaranteed to be read every session pulls the others in. Four obligations, in order:
   - **In the same commit as the change:** add the `CHANGELOG.md` `[Unreleased]` bullet (mechanics under *Project operations → Single record of changes*; CI backstops this). Pure historical-record commits (e.g. a session-log catch-up) are exempt and mark themselves with a `[skip changelog]` line of its own in the commit message.
   - **Before ending a session:** append a `docs/session-log.md` entry (newest-first) — what was built, decided, learned.
   - **Graduate every durable lesson to its real home** — a Critical rule or Code convention *here*, a KDD in `PLANNING.md`, or `docs/architecture.md` / `docs/testing.md` — so the rule lives where it's read and the log keeps only the dated entry. A lesson left *only* in the log is not graduated.
   - **A NEW file is the last resort, and the commit must name the homes it rejected.** *(One copy, R236 2026-11-25: this obligation and its three sub-bullets condensed the full statement at `PLANNING.md` → *Moved from `CLAUDE.md` (2026-09-26): A NEW file is the last resort*, which holds every clause they had, with the measured case in KDD-20.)*

   The full code-and-docs checklist is the **Definition of Done in `docs/testing.md §6`**, and the
   **self-audit before claiming completion is `docs/TEST-VERIFICATION-CHECKLIST.md`** (maintainer-supplied,
   2026-09-05). Run it at **Tier 2** and output its Final Report, whose `DID NOT RUN`, `KNOWN GAPS` and
   `RISKS` sections may not be empty (why it earned its place: its row in `docs/README.md`). Same bite as
   the regression-test rule: institutional, non-negotiable.

#### Critical rule #9 — Qt / PySide6 threading rules

*One copy, R236 2026-11-25:* the rule as `CLAUDE.md` stated it on 2026-11-16 condensed §3.2's *the Qt / PySide6 threading rules in full* bullet for bullet and had no clause the fuller text lacks (compared 2026-11-25), so it is not repeated. The 2026-11-16 wording is in git at `3e2f194a:CLAUDE.md`.

#### Critical rule #10 — Typing is strict

*Verbatim from `CLAUDE.md` at `3e2f194a` (Critical rules, rule #10), moved here on 2026-11-16 when that file was trimmed to what a session needs on every task (`TASKS.md` R32). Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section; relative link targets are rebased to this file's folder.*

10. **Typing is strict, and the standard is stricter than the checker.** `mypy` is configured `--strict`-equivalent with a shrinking per-module opt-out list in `pyproject.toml`; retire one opt-out per commit, never add one. Beyond what mypy can see: `from __future__ import annotations` in every module; every parameter and return annotated including `-> None`; every class attribute annotated including instance attrs set in `__init__`; `X | None` never `Optional[X]`; no untyped dict as a pseudo-struct (use a `TypedDict` or a dataclass); PySide6 `Signal` payload types named in the class body — `Signal(object)  # list[DriveDescriptor]` — because Qt's queued connections force `object` and the comment is the only remaining type information. **No bare `Any`**, and no bare `# type: ignore`: always `# type: ignore[code]  # reason`. **Do not weaken a type to make a checker pass.**

## 4. Extension points — how to add things

> The goal: a contributor who has never spoken to the author can add a
> capability by following one of these recipes, without touching unrelated
> code.

### Add a ripping backend (e.g. a future `XyzripImpl`)
cyanrip is currently the **sole** backend (KDD-18 — the previous backend was
removed 2026-06-30), but the `RipBackend` ABC seam is kept exactly so another engine
can be slotted in without rewriting the GUI:
1. Implement the `RipBackend` ABC in `adapters/xyzrip_backend.py`
   (`list_drives`, `disc_info`, `rip`, `version`, optional
   `find_offset`/`analyze_drive`).
2. Add a parser in `parsers/` for its log + disc-info output (named-group
   regex, never-raise, + a property test). Map it onto the shared `RipLog` /
   `DiscInfo` dataclasses so the GUI verdict code is unchanged.
3. Reintroduce a selection mechanism in the **composition root**
   (`composition.build_backend`, the one place that constructs the backend —
   it currently hard-returns cyanrip). A `Config` field + a Settings control
   would feed it; both `app.py` and `preflight.py` get the new backend for free
   because they share that root.
4. If it needs a package, add a wizard step in `deps/host_setup.py` and CLI
   parity in `setup-host.sh` (keep the two install stanzas in sync).
5. Gate any backend-specific Settings widgets in `settings_dialog.py` — grey
   out, explain, never lose values. (The two-backend era's `_apply_backend_capabilities`
   gating was removed when cyanrip became sole; reintroduce that shape if a
   second backend returns.)

A **backend-specific rip parameter** (one backend has a flag another lacks)
threads through one fixed path: `Config` field → `RipParameters` (frozen) →
the `RipBackend.rip()` ABC signature → each adapter's argv builder. A
backend with no equivalent **accepts and ignores** it (`del param`), and its
Settings widget is greyed out for that backend. `secure_rerip_matches` (cyanrip
`-Z N` "re-read until one read matches N earlier ones" — N+1 identical
reads — for marginal discs) is the worked
example — copy its shape for the next one.

> **Comment hygiene after a backend swap (hard-won, 2026-06-30).** When the
> previous backend was removed, dozens of docstrings/comments still said "the old
> tool does X" as if describing *current* behavior — false for the next reader.
> The convention: comments describe what the **current** backend does; the old
> tool appears only as accurate *history* explaining why code is shaped a certain
> way, and by its role rather than its name — "the previous backend", "the
> legacy log format" (e.g. "this parser reads the legacy log format, kept for old
> logs/fixtures"; name-to-role sweep 2026-09-24). Exact paths a user may still
> have on disk are the exception, since those are names they must type. When you swap
> or remove a backend, grep the whole tree for its name and re-audit every hit —
> a stale "current-behavior" claim is a bug in the docs.

### Add an output format
WavPack, MP3 and WAV (KDD-22), ALAC, AIFF, Opus and Vorbis (TASKS R217,
2026-12-05) and AAC (R318, 2026-12-16) already ship; FLAC is the always-produced
lossless **master** and every other format is *derived* from it by a post-rip
transcode (`adapters/transcode.py`, Critical rule #4). To add another: add it to
`transcode.py`'s `_FORMAT_EXT`/`_build_argv` (one ffmpeg branch) and to the tables
beside them that say what it is (`LOSSLESS_FORMATS`, proved bit-identical to its
FLAC, or lossy, proved to decode whole; `EMBEDS_COVER_ART`; `FORMAT_LOSSES`, the
line Settings shows for what it cannot carry, measured on a real encode;
`REMEASURED_FORMATS` if its ReplayGain is measured on the copy), to
`extra_formats.FORMAT_ORDER` and `FORMAT_NAMES` (the *Also make* boxes), to
`disk_space.DERIVED_FLOOR`, and to the Output format combo in
`ui/settings_dialog.py`; a format that shares another's extension (ALAC and AAC
are both `.m4a`) is refused beside it by `transcode.extension_clash`. Round-trip
any setting of its own in `SettingsDialog.to_config()` with its bounds in
`settings_validation` (exposing a config field is incomplete until `to_config`
carries it — KDD-22), and give the Full acceptance run a section for it, classified
in `docs/testing.md` before it first runs (K1 to K9). `tests/test_extra_formats.py`
holds the order list to the adapter's own. The rule's list of formats in
`CLAUDE.md` is locked, so naming a new one there waits on the owner's word. The transcode runs
**after tag → cover** in the post-rip daemon thread, writing sibling files so it can't
race the metaflac steps; only the extras of the next recipe run after it. Route any new
encoder binary through the dependency subsystem (no bespoke install code, Critical Rule
#6 + #4).

### Add something made from, or asked of, the kept FLACs after the rip
The whole-disc image (R201), the de-emphasised playback copy (R203) and the HDCD
check (R202) are one post-rip step, `derived_extras.py`, which runs as step 4 of
the post-rip daemon, after the format copy, so it reads the final FLACs. To add
another: put its ffmpeg encode in `adapters/transcode.py` (every derived file goes
through that one adapter, Critical rule #4) or, for a question rather than a file,
in an adapter of its own (`adapters/hdcd_detect.py` is the pattern); add its flag
to `ExtrasPlan` and `plan_from_config` (with a `Config` field, its validation in
`settings_validation.py` and its row in `ui/settings_dialog.py`); give its
result a `sentence()` and a `to_json()` typed by a block in
`derived_extras_blocks.py`, and add it to `ExtrasResult`. The report carries it
under `derived_extras` with no further wiring, and the log view shows its line. Two
rules: write into a **subfolder** of the album (`Disc image/`, `De-emphasised/`),
never beside the tracks, because the steps that fall back to a folder scan read the
album folder's own `*.flac` and would take a copy for a track; and if it is made
from the FLACs, add it to `main_window_remake._start_reextras` too, since a
CTDB repair or a cover added later replaces the FLACs it was made from.

### Add a dependency
Register it in `deps/registry.py` with its probe and install tiers. Mark it
`optional=True` if its absence shouldn't nag. Nothing else changes.

### Add a parser of external output
New module in `parsers/`, named-group regex, return a dataclass, never raise,
add a property test. If it feeds a verdict, extend `fidelity_summary` in
`main_window_helpers.py`.

### Add a failure path
The design and the *why* are §3.7a; this is the five-step recipe. It lives here
rather than trailing the design prose because a contributor adding a failure path
is doing an *extension*, and extensions are looked up in this section.

1. Pick or add a code in `diagnostics.KNOWN_CODES` (`subsystem.what`).
2. Record it — `diagnostics.error/warning/info`, or `record_command_failure` for
   an external tool, which takes all four obligations in one call. **Do not**
   hand-roll the four; a per-call-site version is how four facts drift to three.
3. If it should appear in `issues[]`, add a check to `rip_report._issues` reading
   the **serialised** block, and a regression test for that code.
4. If a user sees it, append `ui/failure_text.LOG_POINTER` — do not write your own
   sentence, and do not type out the path.
5. Ask the pre-flight question that applies here: *"is the user's symptom gone, or
   just the mechanism I named?"* A capture with no surfacing is not a fix.

### Verification & parity (the "prove it" surfaces)
"Is this track AccurateRip-verified?" has **one** definition for the whole app:
`parsers/rip_log.accuraterip_is_match` / `track_accuraterip_verified`
(**confidence ≥ 1** — a real match always has it; "not present" has `None`/`0`).
It can only ever under-claim, never fabricate a match. The whole-disc verdict
(`platterpus.verdict.accuraterip_verdict` → `(message, level)`) builds on it and
lives in its own Qt-free module so every surface shares it: the colour-coded
**verdict banner** above the reconciled verdict line (`ui/rip_progress` re-exports it), the track list's Verified column (`ui/track_results`), the
disc-info panel, the status-line `fidelity_summary`, the EAC-style log renderer,
and the **JSON rip report** — so they can never disagree (a past bug had the disc
panel string-match "exact match", which silently under-counted cyanrip rips).
Don't re-derive "verified" anywhere else; call the shared helpers.

**Two outputs every time** (and by default a third, the EAC-compatible log,
`_write_eac_log`)**:** beside the backend's human `.log`, Platterpus writes
a machine-readable **`<name>.platterpus.json`** rip report
(`platterpus.rip_report`, pure + never-raises; `scripts/rip_report.py` is the
CLI) carrying the drive/rip settings, per-track CRCs + AccurateRip results, the
shared verdict, and the CTDB result. `_on_rip_finished` writes it first
(AccurateRip); then each async post-rip check (CTDB, FLAC-verify, transcode,
derived-verify, checksums) re-writes it with its result as it
finishes — the re-writes coalesce onto a debounce timer
(`_schedule_rip_report_write`), written at once when the last of them has landed
(`_on_post_rip_step_landed`), and each write passes *all* accumulated results
so a coalesced write is never lossy. QA / re-verification / repair tooling
consume the JSON; humans read the log.

**The JSON has to be diagnosable ALONE (schema v12).** It is the file a user is
asked to attach to a bug report, and until v0.6.0 every real diagnosis still
began with "can you also send me the `.log`?" — the report was 164 KB of good
structured data and still lost to a 4 KB text file it did not contain. So it now
embeds the verbatim text of the three companions written beside it, via
`platterpus.report_artifacts`: cyanrip's own `.log`, our EAC-layout render, and
the `.cue`, each with a byte count and a SHA-256 **of the bytes on disk** (not of
the possibly-truncated text — a digest of something no file ever contained looks
checkable and isn't).

Two invariants that module exists to hold, both worth preserving if you extend it:

- **Text only, by allowlist.** `EMBEDDABLE_SUFFIXES` is a closed set, not a
  "anything but audio" denylist, because a denylist fails *open* on the format
  nobody thought of. Critical rule #8 says no copyrighted media ever leaves in an
  artifact we hand around, and "the caller passes the right path" is not a
  guarantee — a rejected path is recorded with its reason rather than raising
  inside a rip's finish path, so the refusal is visible in the output it protects.
- **Absence is data.** A file that isn't there gets `exists: false` and keeps its
  `path`, because "cyanrip wrote no cue" and "we didn't look for one" are
  different findings and an omitted key cannot tell them apart. A zero-byte file
  is present-and-empty, never folded in with missing — the 0-byte `.cue` a
  cancelled rip leaves behind is invisible in a summary and obvious in a byte
  count.

Ordering matters when you add an artifact: the EAC-layout log is written *after*
the report's first write, so `_write_eac_log` re-arms the debounced report write.
Without that the single uploaded file would say `eac_log.exists: false` about a
log sitting directly beside it — the report would be wrong about its own folder.

The same release added `report["completeness"]`, which records `tracks_expected`
(what the rip was *asked* for) rather than leaving `len(tracks)` as the report's
only track count. See `docs/testing.md` §5.n for why that is a category of bug
and not a one-off.

**Facts the app learns *after* the ripper's log is written must be folded in
before rendering.** The backend's `.log` is a snapshot of one rip pass, but
Platterpus keeps learning after it: a measured cache-defeat verdict lives in the
drive profile, a cancelled rip's real status lives in the worker outcome, and the
per-track auto-fix re-reads tracks *after* the whole-disc log exists. Each of
those was, at some point, a shipped honesty bug — a log that said "(unknown)"
about something we knew, one that read as complete when it wasn't, one that
dropped a Test & Copy proof we had earned. So `_on_rip_finished` runs the parsed
`RipLog` through small **enrichers** (`_inject_measured_cache_defeat`,
`_apply_auto_fix_results`) *before* the report and the EAC-layout log are
written, and passes late-known context (`outcome_status`, `disc_track_total`,
`secure_rerip`) into the renderer. The contract for any new one: `dataclasses.replace` onto a frozen
copy, never raise (a provenance touch-up must not abort the post-rip chain), and
only assert what the *shipped bytes* earned — e.g. a converged re-read that never
replaced the album's file proves nothing about the file that's still there. When
you add a post-rip fact, ask *which renderings need telling?* — the answer is
usually all of them, and the bug is always the one you forgot.

> **This is not hypothetical, and the trap has a specific shape.** The 2026-07-28
> audit found the `outcome_status` wiring had *never* worked: `_last_outcome` is a
> dict, the call site read it with `getattr`, and the INCOMPLETE RIP banner
> therefore could not render on any real rip — through four releases, with a green
> test suite, because the regression test called `render_eac_style_log` directly
> with `outcome_status="cancelled"` instead of going through `_write_eac_log`. A
> test that passes the fact in by hand proves the renderer honours it; it proves
> nothing about whether anything ever *tells* it. **Test the wiring, at the call
> site.** The same audit found `interrupted` reaching the JSON report and not the
> log — the "which renderings need telling?" question, answered incompletely.

Of the two, one *fills* a missing value and must never overwrite what the log
itself said (`_inject_measured_cache_defeat`). The other deliberately
**replaces**:
when the per-track auto-fix swaps a re-read into the album, the first-pass record
describes bytes that no longer exist, so `_apply_auto_fix_results` folds the
*re-rip's own* parsed record over it (`_merge_shipped_track` — a pure module
function naming every field explicitly, so the rule reads line by line and the
type checker verifies each one). The distinction is the question *whose read is
this record about?* — fill when the log simply didn't know a fact, replace when
the log is describing the wrong bytes. Even then: identity fields never move, and
a field the re-rip's log didn't report can't erase a real one, because deleting a
known fact is worse than the stale value you're fixing.

**Parity vs EAC** is measured, not claimed: `platterpus.parity` /
`scripts/eac_parity.py` compare a rip log's per-track Copy CRC against the
committed EAC baseline in `output_reference/` (format auto-detected, EAC's UTF-16
handled). `tests/test_parity.py` pins the committed cyanrip-vs-EAC result (12/14;
T3+T5 differ) as a no-hardware regression guard. `scripts/render_eac_log.py`
renders our rip into an EAC *layout* (clearly attributed, **never signed** — an
EAC-signed log would be provenance forgery) so the two can be eyeballed
side-by-side.

**Re-rip comparison ("you've ripped this disc before").** Platterpus is
stateless per rip, so it can't natively tell you a re-rip came out *different*
from last time — but the `.platterpus.json` reports remember, and
`platterpus.rip_compare` (pure, never-raises) diffs two of them: per-track
byte-identity, and a **better-master** call (exact AccurateRip match >
offset-variant > not-in-DB, confidence tiebreak, genuine ties left `unknown`).
It reads trust straight from each report's `accuraterip_verified` flag — the
*same* shared definition above — so it can never contradict the rip it compares.
Discovery (`find_prior_report`) keys on the **TOC-derived disc IDs** now in the
report's `rip` block (`musicbrainz_disc_id`, then `cddb_id`, then the MB
release id) — a physical-disc key that's stable across re-rips, unlike the
release id. Same disc is necessary but *not sufficient*: a candidate is also
classified by its own `outcome.status` (`report_completeness` → complete /
partial / abandoned), and discovery ranks **completeness before recency**. An
`in_progress` report is the rip worker's durability snapshot of a rip that never
ended (window closed mid-rip, power loss), so it is never auto-selected — it
carries the newest timestamp in the library and would otherwise hide the user's
real prior rip and warn about the tracks it never reached. A `cancelled`/`failed`
prior *is* used — those CRCs are real reads — but only when no complete prior
exists, and `compare_reports` then labels the result and stops counting the
tracks the short side never got as changes. A report with **no `outcome` block**
(pre-v7) counts as complete: in those versions only the rip-finished handler ever
wrote one. Three surfaces consume it: the `--compare` CLI, the results-pane
banner after a rip (discovery scans the library, so it runs **off the GUI
thread** via `_launch_post_rip_daemon` and reports back through the queued
`rip_comparison_done` signal — same pattern as CTDB verify), and the
`--assemble-best-of` CLI (a **non-destructive** per-track copy of the better
rip into a new folder; it never touches the sources). To extend it, add fields
to the report and read them in `compare_reports`; keep the module Qt-free and
never-raising.

### Add a metadata or art source
New adapter behind a small interface (mirror `MusicBrainzClient` /
`cover_art`). Query it on the host (Critical Rule #5: the GUI resolves the
release, never the ripper's interactive prompt).

If its result is written into a finished rip, one dropped connection must not cost
the album that result (TASKS R425: three rips of one run kept no cover). Ask again
as `adapters/cover_retry.py` does: only for a failed connection or a "not now"
status, never for an answer; the waits on an event `closeEvent` sets, so closing
the app never waits; and one time allowance for the whole job. Keep that allowance
under the time the checks after it wait for the post-rip thread
(`_SETTLE_TIMEOUT_S`): once that is up they read the FLACs whatever is being
written to them. Record how often you asked.

If the answer is known to be wanted when the rip begins, ask then, not after it
(TASKS R512, `adapters/cover_ahead.py`): the reading takes minutes in which nothing
else needs the connection, and everything after a rip waits for this step. Move only
the asking. The step after the rip stays the one that decides, writes and reports, and
asks for whatever has no answer; what was asked for is dropped, not awaited, when the
rip is cancelled or fails or the window closes.

### Add a menu action
- **One home, in KDE's menu order** (TASKS R348, the owner's layout of
  2026-12-12): *File* (the files Platterpus made, Quit), *Rip* (the disc in
  the drive), *Tools* (checks and tests), *Settings* (*Configure Platterpus…*,
  the drive, the ripper, setup), *Help* (the Guide, updates, *Report a problem
  ▸*, About). Add it to `MainWindow._build_menus` and to the expected layout
  in `tests/test_window_map.py`, which refuses one action in two homes and a
  window the map does not classify.
- **An action on the album on screen** has its home in the Rip menu and a
  shortcut on the disc panel's right-click menu (2026-09-27, when *Set cover art
  from file…* moved there). Create the `QAction` in `MainWindow._build_menus`,
  connect it, and add it to the list passed to `DiscInfoPanel.set_album_actions`.
  The panel shows that **same object** (`ui/album_menu.py`), so its slot, its
  words and its enabled state are one thing wherever it appears; do not build a
  second `QAction` for the same slot. `tests/test_help_documents_the_menu.py`
  requires the Guide to name it.
- **A window it opens follows the window rule** (R348): a question runs
  through `window_modality.run_window_modal` (it holds only the window that
  asked); a window to read or work in opens with
  `MainWindow._show_single_window` (modeless, one of each, parented to the main
  window); nothing opens unasked.
- **Either way:** an Alt-letter unique within the menu it opens in (the album
  menu opens with *&Copy* and *Select &All*), no single-character shortcut, and
  a mention in `help_content.py`. `tests/test_ui_conformance.py` checks the
  letters of every menu, submenu and album menu, and
  `tests/test_accessibility_standards.py` the shortcuts of the same set — one
  walk, `tests/conftest.py::window_menus`, so the two agree on what exists.

### Show a date or a time
(TASKS R514.) First ask who reads it.

- **A person, in a window:** `ui/local_time.py` (`day`, `clock`, `day_and_clock`), which
  writes it the way their own system does, *Fri Jan 8, 2027* and *2:05 PM* on a US one.
  It gives `""` for a moment it cannot read, so say in your own words what is not known.
  A Qt-free module that words the sentence takes the writer as an argument
  (`install_health.drive_setup_line(facts, day)`), and its default is the record's form.
- **A machine, or a person comparing two records:** UTC, year first, written where the
  record is written. That is every log, report, JSON file, file name and handshake lap,
  and a window that shows a record word for word (the diagnostics, the drive report, an
  old rip's findings), because what is read there is compared with the file.

`tests/test_local_time.py` lists the windows that use the helper and the places in `ui/`
that write a record's time, so a new one of either is a decision somebody makes.

### Add a picture
(TASKS R314 to R316, the owner's word of 2026-12-09: *"use them if needed. not
just for reporting, but for help, FAQ, general help and other files"*.) A
diagram in the guide or a document, or a chart the app draws, is **SVG written
by our own code**, never drawn by hand and never with a new dependency
(`platterpus.svg_picture`; no graphviz, no matplotlib).

- **A diagram shown in a document:** write its builder in `scripts/diagramgen/`
  (one module per audience, split by subject when one would pass ~300 lines:
  the contributors' are `contributor.py`, `code_map.py` and `workflow.py`;
  `shapes.py` has the box, the numbered mark, and `column`, a top-to-bottom flow
  of `Step`s), add it to `catalogue.DIAGRAMS` with its file and the document that
  shows it,
  show it in that document as a Markdown image whose alt text says what it
  shows, and run
  `python3 scripts/emit_diagrams.py`. **The document owns the alt text**: the
  generator copies it into the picture's `<desc>` and refuses a diagram that no
  document shows. `tests/test_diagrams.py` fails while a file is stale, and
  draws each one in both themes.
- **A name in the code or the repository** (a class, a function, a workflow step,
  a script's path) is read from the code that defines it, or checked to exist
  when the picture is drawn, so a rename fails `emit_diagrams.py` rather than
  leaving a stale picture: `code_map.py` and `workflow.py` do both (2026-12-21).
  A number that moves with nearly every change (the collected-tests floor) is
  named by its file, not drawn.
- **A word the app shows** (a button, a path, the container's name) is read from
  the code that defines it, or listed where a test holds it to the app: the
  guide's in `guide.APP_LABELS`, the main window map's in
  `window_parts.PARTS`, which the test checks against the real window, words and
  order both.
- **Colours are roles, never hex** (`colour_tokens.PICTURE_ROLES`, a light and a
  dark value each, measured by `tests/test_svg_pictures.py`), and status is never
  colour alone: a ✓ / ⚠ / ✖ / ⓘ or the word beside it. The values are the owner's
  one look for all their public projects (TASKS R514; its name and release are
  beside them), and `test_the_pictures_use_the_owners_one_look` holds the two
  together. The fonts are ours, chosen for what Qt draws and a Linux desktop has.
- **Both themes in one file, and why the app swaps them.** A picture carries
  `STYLE_AUTO`: the light values, and the dark ones under
  `prefers-color-scheme`, which a browser (GitHub) reads. Qt's SVG renderer
  applies class rules and **ignores the media query** (measured, PySide6 6.11.3),
  so a window draws `for_theme(svg, theme)` through `ui/svg_render.svg_image`
  and draws again on a palette change. Every picture paints its own surface, so
  it reads on a page of the other theme too.
- **Where it lives:** the guide's in `src/platterpus/guide/diagrams/` (package
  data, `pyproject.toml`), the contributors' in `docs/diagrams/`. A chart of
  data the app holds is drawn at run time instead, from the same toolkit
  (`drive_speed_chart.py`, R315), with the same rules: its title says what it
  shows, its description carries every number, and no mark is colour alone.

## 5. Testing contract (the safety net that lets us refactor fearlessly)

> **The full strategy, taxonomy, and Definition of Done live in
> [`testing.md`](testing.md)** — authoritative. This is the quick reference.

- `pytest` from the repo root (no env vars — `pyproject.toml` sets
  `pythonpath = ["src"]`); the suite touches no real hardware, network, or
  container. CI enforces **branch coverage with a hard floor**
  (`--cov-fail-under`, 93, ratchets up) on the 3.14 leg of a 3.12–3.15 matrix that
  runs every test in parallel, plus `ruff`
  lint + format, the gating `mypy` typecheck (strict def-typing,
  `pyproject.toml [tool.mypy]`), and the changelog / media-guard /
  `pip-audit` / `gitleaks` / `sbom` / `tests-touched` backstop jobs. The gating
  jobs are the default-branch ruleset's required checks: read them live with
  `gh api repos/rmccann-hub/Platterpus/rules/branches/main`. On 2026-12-24 they
  were `lint`, `typecheck`, `changelog`, `media-guard`, `pip-audit`, `gitleaks`,
  `sbom`, `tests-touched`, `test (py3.12)` to `test (py3.14)`, `lock-check`,
  `lock-install` and `ui-conformance`, 14 checks from 12 jobs of
  `.github/workflows/ci.yml` (this line said *nine gating jobs* until 2026-12-21).
- **Institutional rules:** every shipped bug gets a regression test in the
  same change; every new external-output parser gets a never-raises property
  test.
- **Inject fakes through the adapters** (backend/MB/metaflac) so worker and
  window tests run deterministically and offline. GUI tests use the shared
  `qapp` fixture (`tests/conftest.py`) under `QT_QPA_PLATFORM=offscreen`.
- **Drive signals synchronously in tests.** Qt signals are callable without an
  event loop; with direct connections, slots fire immediately — assert on
  collected emissions. For threaded code, stash the thread on the object and
  `join()` it rather than sleeping. **Stub anything that would touch the
  network or a real subprocess** (the update downloader, the cover-art
  fetcher, `gio`/`kbuildsycoca`) — an unstubbed one can hang the suite.
- Keep tests fast and order-independent — a test that only fails after another
  ran is a real defect (it caught a Qt re-entrancy crash here).

### 5.1 When you move code between modules, move its monkeypatch targets too
`monkeypatch.setattr(some_module, "free_function", fake)` only affects callers
that resolve the name *through that module*. If a method moves to a new
module, patch it there — or patch the function's *source* module and call it
module-qualified (e.g. `offset_config.is_offset_configured(...)`) so one patch
point covers every caller. A patch that silently stops intercepting is how the
2026-06-13 `RipMixin` extraction briefly let a test start a real rip thread.
Patching an attribute *on a shared module object* (`drive_control.eject_drive`)
is unaffected by where the caller lives.

This isn't only about *methods* moving — a **shared helper** relocates name
resolution too. When `cyanrip._run` was routed through a `run_capture` helper in the previous
backend's adapter module (2026-06-22), `subprocess.run` began resolving in that
module, so the
cyanrip tests' `subprocess.run` patch had to move there with it (the helper
now lives in `adapters/rip_backend.py` — today's patch point). The mirror-image
trick is to design the helper so it *doesn't* relocate the patchable seam: the
`workers.start_worker_thread` helper takes the `QThread` the caller already
created (rather than constructing one), so every test that patches a module's
`QThread` keeps intercepting. **When extracting a helper, ask which names it now
resolves and whether any test patches them** — then either move the patch or keep
the construction at the call site.

## 6. Packaging, building & releasing

We build a single-file AppImage with
[`python-appimage`](https://github.com/niess/python-appimage) (Critical Rule
#2 — do **not** reach for `appimage-builder` without asking). Build/CI test
procedure: **§6.1 below**; recipe details:
[`../build/python-appimage/README.md`](../build/python-appimage/README.md).

The recipe (`build/build_appimage.sh`, `build/python-appimage/`) encodes
several gotchas found the hard way:

- `python-appimage` installs `requirements.txt` **one line at a time from a
  temp dir**, so a `--find-links .` line fails → use the `PIP_FIND_LINKS` env
  var.
- Each `pip install` runs through a shell, so `<`/`>` version pins read as
  redirections → use `~=` pins.
- The entrypoint is globbed as `entrypoint.*`, so it **must** have an
  extension (`entrypoint.sh`).
- A space in the `.desktop` `Name=` breaks the unquoted `appimagetool` call →
  `Name=Platterpus`.
- The bundled manylinux CPython has **no CA certificates**, so HTTPS
  (MusicBrainz) fails until `entrypoint.sh` points `SSL_CERT_FILE` /
  `SSL_CERT_DIR` at the host bundle.
- FUSE-less hosts (CI) need `APPIMAGE_EXTRACT_AND_RUN=1`.
- `python-appimage` finds its CPython base image by asking GitHub **without signing
  in**, never reads `GITHUB_TOKEN`, and runs what it downloads unchecked. So
  `build/base_image.py` fetches it instead: signed in when `GITHUB_TOKEN` is set, and
  checked against the sha256 GitHub publishes (TASKS R91; the limit for callers who are
  not signed in failed `main`'s build on 2026-12-28). It takes the newest patch of our
  pinned minor and is not held to one file, because upstream replaces the file with
  each patch. `PLATTERPUS_BASE_IMAGE` names one you downloaded yourself.
- **Every install the build and the publishing jobs do is a hashed lock**
  (2026-10-27, the review's follow-up to items 2.1 and 2.3).
  `build/lock-requirements.sh` resolves pyproject's (and `requirements.txt`'s)
  ranges with `uv pip compile --generate-hashes` into
  `build/python-appimage/requirements.lock` and `build/locks/*.lock`, and the
  jobs install them with `pip install --require-hashes`. Three things about
  them bite:
  - **The AppImage's lock is for the BUNDLED interpreter, not the host's.**
    numpy, cffi and pydantic-core ship one wheel per CPython minor, and the
    release job runs 3.12 while the AppImage bundles 3.14 (3.11 and 3.12 until
    2026-11-02). The lock's header
    names its target (`target-python`, `target-platform`), the build downloads
    for that target and refuses a build for another one, and the test holds the
    generator's `APPIMAGE_PYTHON` equal to the build's default.
  - **pip does not expand `--platform manylinux_2_NN`** to the older tags it
    implies (it does for `manylinux2014`): given `manylinux_2_34_x86_64` alone,
    pip 24.0 found no cffi wheel, whose tag is `manylinux_2_17`. The build passes
    every tag from the lock's glibc down.
  - **A build with isolation fetches the backend by range.** `python -m build`
    makes a fresh environment and installs `setuptools>=77` and `wheel` from PyPI,
    unhashed, so both builds run `--no-isolation` with the backend the lock
    installed.

  CI's `test` and `typecheck` jobs install `build/locks/ci.lock`, one
  universal resolution for every Python of the matrix, then the project with
  `--no-index --no-deps --no-build-isolation`, so nothing but a lock reaches PyPI.
  `mutation.yml` installs the same lock; the `lint` job installs
  `build/locks/lint.lock`, ruff alone at the version ci.lock pins (2026-10-29,
  after a stalled 175 MB PySide6 download ran it out of time); the required `sbom` job installs
  `build/locks/sbom.lock` (the runtime dependencies, the `sbom` extra and the
  backend) the same way; and the linter jobs install zizmor and ShellCheck from
  `build/locks/ci-lint.lock`. actionlint-py publishes no wheel, so since 2026-11-03
  `workflow-lint` fetches the actionlint binary itself, pinned by sha256 (TASKS R91).
  `tests/test_dependency_locks.py` fails when a lock falls outside the ranges it
  was resolved from, when a line is not an exact hashed pin, when the CI lock and
  the AppImage lock pin a shared package differently, or when a job that
  publishes, attests or gates installs anything else.

  **Reading a lock cannot tell a hand edit from a generated file; regenerating
  it can.** A package deleted from `release.lock` still parses and still sits
  inside pyproject's ranges, so every check above passed it (the follow-up
  review of 2026-10-27). So each lock's header records the uv version and the
  `--exclude-newer` date it was resolved with (uv considers only files PyPI
  received before that date), and `bash build/lock-requirements.sh --check`
  regenerates every lock from those two fields and diffs it against the
  committed file. CI's `lock-check` job runs it on every pull request; every
  `setup-uv` step pins the uv the headers record, and the test holds them equal.
  Offline, the test checks what reading can: no `# via` line names a package
  the lock does not pin.

**Releasing is tag-driven and automated** — don't hand-build or hand-upload.
The operational steps (bump `__version__`, roll the CHANGELOG, dispatch the
workflow) are owned by `CLAUDE.md` *CI / release*; the contract that shapes
the design:

- **Single-source the version** from `src/platterpus/__init__.py:__version__`
  (`pyproject.toml` reads it dynamically) — never hard-code it twice.
- `release.yml` builds the AppImage + `.sha256` (+ `.zsync`) and attaches them
  to a GitHub Release; `v0.*` tags publish as pre-releases.
- The wheel/sdist publish to PyPI via `publish-pypi.yml` using **Trusted
  Publishing (OIDC)** — no API token in the repo. Keep publish in a *separate*
  workflow so a PyPI misconfiguration can't block the AppImage release.
- Follow [SemVer](https://semver.org/) and
  [Keep a Changelog](https://keepachangelog.com/) (newest first, an
  `Unreleased` section on top).
- **Keeping the record current is enforced, not optional.** The CHANGELOG
  bullet (same commit), the `session-log.md` entry (session end), and
  lesson-graduation are mandated by `CLAUDE.md` Critical Rule #7, with the
  checklist in [testing.md §6](testing.md) and a CI `changelog` job as the
  mechanical backstop. The design + rationale is **KDD-20** in
  [PLANNING.md](../PLANNING.md).

![Before a release is dispatched, top to bottom: the owner's word, for this one release, since releases are held from 2026-10-12 and each word covers only the release it names; bump __version__ in src/platterpus/__init__.py, the single source; move CHANGELOG.md's Unreleased section under a heading for the new version, with its compare link, and add the release to the AppStream file; run pytest tests/test_no_stale_version_claims.py, the version-bump gate, and restamp what tests/test_doc_version_stamps.py lists; re-run the three generators after the bump; merge the pull request with a merge commit; wait for main's own CI on the merge commit, not the pull request's run; and dispatch release.yml with the tag, which makes the tag itself.](diagrams/release-prep.svg)

![What release.yml runs, in order, by its step names: Handshake record, which prints every open round and refuses nothing; the CI gate, which refuses a commit whose own CI is not green; the branch gate, which refuses a commit not on main; the changelog gate, which refuses a non-empty Unreleased section; Build the AppImage; Sanity-check the built AppImage, whose version must name the tag; Check the bundled attestation verifier works; Attest AppImage build provenance; Check the attestation as the updater will, and stage it; Tag the release commit, annotated and made last; Publish to GitHub Release, a draft with every file and then published; and Trigger the PyPI publish.](diagrams/release-workflow.svg)

*Generated, never drawn by hand: `python3 scripts/emit_diagrams.py` (`scripts/diagramgen/workflow.py`); the files each step names are checked to exist, and the second picture's step names are read from `release.yml` itself, in its order, and `tests/test_diagrams.py` fails while the committed file is stale.* In words: the owner's word comes first, then the version, the CHANGELOG and the generators, a merge, `main`'s own green CI and the dispatch; `release.yml` then prints the open rounds, passes three gates, builds and proves the AppImage, attests it, tags the commit and publishes. `CLAUDE.md` → *CI / release* holds the steps, and §6.3 the reason for each.

### 6.1 AppImage build & testing procedure

*(Absorbed the former `appimage-testing.md` on 2026-08-06 — it was the
procedure half of this section, one link away from the design half.)*

The AppImage is built by exactly one recipe — `build/build_appimage.sh` — used
locally, in CI, and at release time. This is the procedure for testing it in each
situation, including branches that don't have a published release yet.

**When the AppImage is built:**

| Trigger | Workflow | Result |
|---|---|---|
| Every push to `main` | `.github/workflows/appimage.yml` | Builds + smoke-tests (`--version`); uploads the AppImage as a **run artifact**. Catches a broken build recipe immediately. |
| Manual run on **any branch** | `appimage.yml` (`workflow_dispatch`) | Same — a downloadable AppImage artifact for a branch with no release. (Run artifacts expire — 90 days by default; re-run the workflow to regenerate one.) |
| Push a `vX.Y.Z` tag **or dispatch the Release workflow with the tag as input** (Actions → Release → *Run workflow* — it creates the tag itself; the only route that works from cloud sessions) | `.github/workflows/release.yml` | Builds, checksums, and **publishes** the AppImage + its `.sha256` + `.zsync` (self-update) + `.sigstore.json` (the build attestation the updater checks, §6.2) + `install.sh`/`install-appimage.sh` to a GitHub Release (`v0.*` → pre-release), then dispatches the PyPI publish. |

**Before 2026-09-25, a `main` or branch AppImage was the LAST RELEASE, not the
tree.** The build pinned `platterpus==<tree version>`, and between releases the tree
carries the version just published, so PyPI's copy satisfied the pin and pip took
it. `--version` read the same number, so the smoke test passed; its
`(source)` suffix, where a locally built wheel prints its build stamp, was the
only sign. The build now installs the built wheel by its **file path**, which only
that file can satisfy (`tests/test_build_harness.py` runs the script's own
substitution snippet). It was found by the bundled-verifier step, which asked a
branch build for a module the branch had added. **Any hardware test run on a
non-release AppImage artifact before this date tested the previous release.**

**What the AppImage carries for desktops and software centres** (TASKS R395, the
owner's *"Standard places, drop duplicates"* of 2026-12-19). python-appimage builds
these from the recipe folder, `build/python-appimage/`, by its own rules (read in
python-appimage 1.4.7, the release lock's version, `python_appimage/commands/build/app.py`):

| In the AppImage | From the recipe | python-appimage's rule |
|---|---|---|
| `usr/share/applications/io.github.rmccann_hub.Platterpus.desktop` | the `.desktop` file | the first `*.desktop`, through its template step (`:169-190`) |
| `usr/share/metainfo/io.github.rmccann_hub.Platterpus.appdata.xml` | the AppStream file | the first `*.appdata.xml`, and no other ending; it removes the base Python's own entry (`:228-240`) |
| `usr/share/icons/hicolor/512x512/apps/io.github.rmccann_hub.Platterpus.png` | `io.github.rmccann_hub.Platterpus.png` | the first `<Icon=>.png` or `.svg`, at the size its PNG header gives; **one icon only** (`:193-225`) |
| `usr/share/icons/hicolor/<N>x<N>/apps/io.github.rmccann_hub.Platterpus.png`, N = 16 to 256 | the recipe's `usr/` tree | `build app --extra-data`, which copies a folder under `$APPDIR/` by its name, merging into what is there (`:293-301`); `build_appimage.sh` passes `--extra-data "$RECIPE_DIR/usr"` |

Its template step replaces any word written between two pairs of curly braces in
the `.desktop` and AppStream files, so neither uses them. After python-appimage
packs the AppImage, `build_appimage.sh` unpacks it for the zsync step and, before
repacking, checks every file above is there and the base Python's AppStream entry
is not (`check_desktop_files`; `tests/test_build_harness.py` runs that function's
text against a tree missing one icon). `build/make_icon.py` draws all seven icons
from `assets/platterpus-logo.svg`, one file per size. At a release the AppStream file gains the new
version as its first `<release>` line (*Testing the release flow*, step 1, below).

**Testing `main`.** Every push to `main` runs the **AppImage** workflow. Confirm
it's green in the **Actions** tab. To test the actual binary, open the latest
`AppImage` run and download the `platterpus-x86_64.AppImage` artifact, then:

```bash
chmod +x platterpus-x86_64.AppImage
./platterpus-x86_64.AppImage --version       # quick smoke test
bash install-appimage.sh ./platterpus-x86_64.AppImage   # desktop-integrate it
```

**Testing a feature branch (no release yet).** A branch won't have a published
AppImage. Two ways to get one:

1. **CI artifact (recommended).** Actions tab → **AppImage** workflow → **Run
   workflow** → pick your branch. When it finishes, download the
   `platterpus-x86_64.AppImage` artifact from the run and test as above.
2. **Build locally** from the checkout:
   ```bash
   git checkout my-branch
   bash build/build_appimage.sh          # → platterpus-x86_64.AppImage
   bash install.sh --build               # build + host stack + integrate
   # or, if the host stack is already set up:
   bash install.sh --no-host --appimage ./platterpus-x86_64.AppImage
   ```

**Testing the release flow.**

1. Bump `__version__` in `src/platterpus/__init__.py`, add a `CHANGELOG.md`
   entry, and add the version, dated as that entry's heading, as the first
   `<release>` line of `build/python-appimage/io.github.rmccann_hub.Platterpus.appdata.xml`
   (software centres show it; `tests/test_no_stale_version_claims.py` fails until
   it is there).
2. `git tag vX.Y.Z && git push origin vX.Y.Z` — or, from a cloud session
   (tag pushes are proxy-blocked), dispatch the **Release** workflow with the
   tag as input (it creates the tag itself).
3. Watch the **Release** workflow; confirm the GitHub Release has the AppImage,
   its `.sha256`, its **`.zsync`** (the self-update file — the build fails
   without it), and the installer scripts attached; then confirm the
   dispatched `publish-pypi.yml` run published the wheel/sdist.
4. Test the published artifact as an end user would:
   ```bash
   curl -fsSL https://raw.githubusercontent.com/rmccann-hub/Platterpus/main/install.sh | bash
   ```

**Testing the installer / uninstaller without a real machine.** `install.sh`,
`install-appimage.sh`, and `uninstall.sh` are guarded by smoke tests
(`tests/test_install_script.py`, `tests/test_install_appimage_script.py`,
`tests/test_uninstall_script.py`; `setup-host.sh` has its own,
`tests/test_setup_host_script.py`) that check syntax, `--help`, and `--dry-run`
behaviour, and exercise an install→uninstall round-trip against a sandboxed
`HOME`. Run them with `pytest`. The full host-stack bootstrap (Distrobox +
cyanrip) still needs a real-hardware confirmation — CI only dry-run-tests it.

### 6.2 Release signing — retired

**Retired 2026-11-25** (TASKS R239). Update signing was never armed (PLANNING.md KDD-37, D9), so the offline-key minisign ritual and the dormant code it would have armed were removed; the ritual is kept in [`archive/release-signing-ritual-2026-11-25.md`](archive/release-signing-ritual-2026-11-25.md). What protects an update is the release's **build attestation**, which `release.yml` makes before it publishes and the updater checks fail-closed (`update_attestation.py`; §6.3).

### 6.3 Why each CI and release step exists (moved from `CLAUDE.md` *CI / release*, 2026-09-26)

`CLAUDE.md` owns the operational steps of a release and keeps them. The reasons behind each step, and the incidents that produced them, used to sit inline beside the steps; they moved here verbatim when that file was trimmed to its rules and pointers, so a release run from `CLAUDE.md` can still find why a step is there.

#### CI

*Verbatim from `CLAUDE.md` at `f5305a7` (Project operations → CI / release), moved here when that file was trimmed to its rules and pointers. Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section.*

**CI:** `.github/workflows/ci.yml` runs on every push to `main` and every PR. **Gating jobs:** `test` (pytest on the 3.12–3.15 matrix, 3.11 until 2026-11-02 (`PLANNING.md` KDD-46), in parallel with `-n auto`; the coverage floor on the 3.14 leg), **`ui-conformance`** (the UI conformance matrix, run once on 3.14 since 2026-11-02 rather than in every `test` leg: its module fixture took 246 s of one worker's time against 24 s for the next slowest test, measured locally with four workers, so it set the length of every leg, 4 to 10 minutes for the same work; it measures Qt's layout with one named font, which the Python version does not change; `tests/test_ci_workflow_shape.py` holds the relation, the legs `--ignore` the file and this job runs it, so it cannot drop out of both; a required check from 2026-11-02), `lint` (`ruff check` + `ruff format --check`), `typecheck` (`mypy`, config in `pyproject.toml` `[tool.mypy]` — strict def-typing across the whole package), `changelog` (the rule-#7 backstop), `media-guard` (the rule-#8 backstop), `pip-audit` (dependency vulnerabilities), **`gitleaks`** (secret scanning over the **full history**, because this repo is public and `git log` is a distribution channel — the same reasoning rule #8 gives for audio, so a credential removed in a later commit is still published and a diff-only scan would pass on it), and **`sbom`** (a CycloneDX inventory of what actually ships, generated every push rather than only at release, with a floor that refuses an SBOM listing fewer than ten components — a generated artifact describing an empty room is the shape this repo refuses). **`tests-touched` is GATING as of 2026-08-20** — it fails when `src/platterpus` changes with no change under `tests/`, unless a commit in the range carries `[no-test-needed] <reason>` (a bare marker is refused; the reason must be real) or the only src change is the `__version__` bump of a release commit. It used to only warn, and an enforcement audit measured the result: *"every shipped bug gets a regression test in the same change"* is the most-cited rule in this repo and had the weakest enforcement of any examined — a GitHub annotation with no `exit 1` on any path. Escapable by SAYING WHY rather than by silence, which is what stops it being a false-failure machine. Two more workflows: `mutation.yml` runs mutation testing **weekly, non-gating** — and as of 2026-09-05 it runs **`scripts/mutation_sweep.py`, ours, not `mutmut`**, because rule #11's *a tool that gates CI must not float* applies to a signal as much as a gate and swapping one external mutator for another keeps the failure mode; the sweep has no dependency beyond pytest and carries a floor on mutants actually **checked**, so a sweep that measured nothing cannot read as a clean one, and `appimage.yml` builds + smoke-tests the AppImage on every push to `main` and on demand for any branch (procedure: `docs/architecture.md` **§6.1 AppImage build & testing** — absorbed the former `appimage-testing.md` 2026-08-06).

*Correction, 2026-09-28 (configuration audit, amendment A13): the `gitleaks` job does **not** scan the full history, whatever the paragraph above says. `gitleaks/gitleaks-action` builds its own range, `--no-merges --first-parent <first>^..<head>`. A pull request's run covers that PR's own non-merge commits, and a push to `main` that arrives as a merge commit scans nothing: the push run for `a930411b` (CI run 36477804072) logged "0 commits scanned". No run examines a merge commit's own changes, or history that reaches `main` as a merge's second parent. The quote above is left as it was because it is verbatim, and `CLAUDE.md`, which it quotes, still says the same thing. Making CI scan the full history on every run is amendment A12, approved and held with the `CLAUDE.md` change under the seam-automation proposal's C3. `SECURITY.md` says what the job covers today.*

*Amendment, 2026-10-05 (amendment A12, released from C3 by `PLANNING.md` KDD-41): the `gitleaks` job now DOES scan the full history. It installs the gitleaks CLI itself, version and tarball sha256 pinned in the job, and scans every commit reachable from the checked-out head with merge commits diffed against each parent. Because a scan that read nothing also prints "no leaks found", it refuses a shallow clone, fewer than `MIN_COMMITS_SCANNED` commits, and fewer than 90 % of the commits reachable; the shallow refusal and the absolute minimum exist because a depth-5 clone passed the relative floor alone when it was first tried. `tests/test_workflow_permissions.py` holds the job to that shape. The same day, `lint` started reading `scripts/` and `build/`, and `tests/test_check_script.py::test_the_local_lint_paths_match_ci` holds `scripts/check.py` to the same paths.*

*Amendment, 2026-10-05 (TASKS `scripts-outside-gates`): the `typecheck` job's "strict def-typing across the whole package" now reaches past the package. `[tool.mypy] files` is `src/platterpus`, `scripts` and `build/*.py`, under the same flags and with no per-module opt-out; the first strict run over `scripts/` found 9 errors, one a crash in `scripts/check.py`. The module-size ratchet and the regex-time sweep read the same tooling population (`tests/conftest.py` → `maintained_tooling_modules`), and `tests/test_audit_regressions.py::test_mypy_checks_every_module_the_other_gates_read` holds `files` to it. `lint` (`ruff check` / `ruff format --check`) still reads `src tests` only; `scripts/` and `build/` measured clean under both on the same day.* *(Superseded the same day, as the amendment above records: `lint` in `.github/workflows/ci.yml` reads `src tests scripts build`.)*

*The 2026-11-16 wording, verbatim from `CLAUDE.md` at `3e2f194a` (Project operations → CI / release), moved here from §6.5 so the step's rule and its reason are read together (R236, 2026-11-25):*

- **CI:** `.github/workflows/ci.yml` runs on every push to `main` and every PR. **Gating jobs:**
  `test` (pytest on the 3.12–3.15 matrix, in parallel with `-n auto`; the coverage floor on the 3.14
  leg; every test but the UI conformance matrix), **`ui-conformance`** (that matrix,
  `tests/test_ui_conformance.py`, once, on 3.14, since 2026-11-02: it was the long pole of every
  leg, and what it measures does not change with the Python version; a required check from
  2026-11-02, on the owner's change to the ruleset), `lint` (`ruff check` + `ruff format --check`), `typecheck` (`mypy`, config in
  `pyproject.toml` `[tool.mypy]` — strict def-typing across the whole package, plus `scripts/`,
  `build/*.py` and `.claude/hooks`), `changelog` (the rule-#7 backstop), `media-guard` (the rule-#8
  backstop), `pip-audit` (dependency vulnerabilities), **`gitleaks`** (secret scanning over the full
  history, merge commits included, with the pinned and checksum-verified CLI; it refuses a shallow
  clone and a scan below its floors, since 2026-10-05 — `SECURITY.md`; it is also the one job that
  fetches the `evidence` branch, scanning every commit of it and checking the evidence manifest,
  HR-2 §8a), **`sbom`** (a CycloneDX inventory of what ships, with a floor that refuses fewer than
  ten components), and **`tests-touched`** (GATING since 2026-08-20: it fails when `src/platterpus`
  changes with no change under `tests/`, unless a commit in the range carries
  `[no-test-needed] <reason>` — a bare marker is refused — or the only src change is the
  `__version__` bump of a release commit), **`lock-check`** (`bash build/lock-requirements.sh
  --check`: every hashed lock must regenerate byte for byte from the uv version and
  `--exclude-newer` date in its header) and **`lock-install`** (every lock into a clean venv with
  `--require-hashes` and `pip check`, then the publish and AppImage wheel builds, without
  publishing); both required since 2026-10-28, on the owner's change to the ruleset. **Non-gating
  jobs** in the same file (added 2026-10-27, after that day's review; the owner adds one to the
  ruleset to make it required): `commit-subjects` (`scripts/check_commit_subjects.py` against the
  subject grammar below), `workflow-lint` (actionlint and zizmor `--offline`) and `shellcheck`
  (every tracked shell script outside `docs/handshake/`), with their pins in pyproject's `ci-lint`
  extra. Two more workflows:
  `mutation.yml` runs mutation testing **weekly, non-gating**, with **`scripts/mutation_sweep.py`,
  ours, not `mutmut`**; and `appimage.yml` builds + smoke-tests the AppImage on every push to `main`
  and on demand for any branch (procedure: `docs/architecture.md` **§6.1 AppImage build &
  testing**). Why each gate exists: `docs/architecture.md` §6.3.

#### Releasing is automated

*Verbatim from `CLAUDE.md` at `f5305a7` (Project operations → CI / release), moved here when that file was trimmed to its rules and pointers. Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section.*

**Releasing is automated** — do *not* hand-build/upload. Cut a release by pushing a version tag (`git tag vX.Y.Z && git push origin vX.Y.Z`) **or by dispatching the Release workflow with the tag as input — it creates the tag itself (works from the cloud session via the Actions API; tag pushes don't)**. `.github/workflows/release.yml` then builds the AppImage (reusing `build/build_appimage.sh`) and attaches it + a `.sha256` + the `.zsync` self-update file to a GitHub Release, with a signed build-provenance attestation; it then dispatches `publish-pypi.yml`, which publishes the wheel+sdist. `v0.*` tags publish as pre-releases. **Handshake gate:** if a cyanrip handshake round is open, the release waits — see `docs/cyanrip-handshake.md`. Both directions must be complete: their return file received *and* our verification sent. A partly-verified pin is an unverified pin. Before tagging: **(1)** bump the version in **`src/platterpus/__init__.py` (`__version__`)** — this is the *single source*; `pyproject.toml` reads it dynamically, so do **not** add a version there — **(2)** move the `CHANGELOG.md` `[Unreleased]` entries under a new `## [X.Y.Z] — <date>` heading with a matching compare link — and **(3)** run **`pytest tests/test_no_stale_version_claims.py`** — the version-bump gate: it fails until the CHANGELOG has a section *and* a compare link for the new version, the `[Unreleased]` link points at it, and README/SECURITY name the new minor and carry its stamp. (Added 2026-08-02 after the maintainer found the README still announcing **v0.5.x** deep into the v0.6 line and noted it *"has happened many times"*. The doc-stamp gate could not see it: a stamp records *when a doc was edited*, and a doc nobody edits keeps an accurate stamp while its prose quietly expires. Two different things, two different checks.) — **(4)** restamp the docs the cycle touched: run `pytest tests/test_doc_version_stamps.py`; it fails listing every Markdown doc changed since the last release tag whose `*Last updated for Platterpus vX.Y.Z.*` footer must move to the new version (the doc-stamp convention — `docs/README.md` → *Doc version stamps*) — and **(5)** **re-run the generators, AFTER the bump, not before**: `python3 scripts/emit_script_language.py`, `python3 scripts/emit_dependency_contract.py` and `python3 scripts/emit_bom.py`. All three embed `__version__` (the BOM names the app version it describes, in `metadata.component`) — the consumer contract carries a `"platterpus_version"` field, not just a footer — so a generator run from *before* step (1) produces a page the emitted-doc tests reject, and **hand-editing the footer does not fix it** because the version appears in generated body content too. Ordering, not effort: it cost a red run on 2026-08-19 with the page otherwise correct. The two tests that catch it (`tests/test_dependency_contract_emitted.py`, `tests/test_script_language_emitted.py`) are the authority; `--check` modes exist on both scripts. **A third generator exists and is NOT version-stamped, so it is not part of the bump ordering: `python3 scripts/emit_ripper_inventory.py` rebuilds the fatal-message inventory and its test fixture from the newest provider contract filed under `docs/handshake/inbound/artifacts/`. Run it when a handshake round ships a new contract, not when the version moves** — it is keyed to the *fork's* releases rather than ours. It has a `--check` mode too, and it is the tool the inventory's own *"do not hand-edit, regenerate"* instruction lacked for eleven rounds. — and **(6)** **re-run `pip install -e .` before you believe a local suite run.** `tests/test_app.py::test_installed_metadata_matches_canonical_version` compares `importlib.metadata.version('platterpus')` against `__version__`, and an editable install records the version *at install time* — so step (1) makes that test fail locally until the metadata is refreshed. It is not a code problem and it is not CI's problem (CI installs fresh every run, so it never sees it); it is purely a dev-container artifact, and it has now cost two confused suite runs in one session. **While you are there: read pytest's own exit code, not a pipeline's.** A `pytest ... | tail` reports `tail`'s status, so a run with a real failure prints `0` — which is the silent-partial-green shape this project already has a guard for, arriving through the tooling rather than the product.

*Correction, 2026-10-19 (documentation audit): two statements in the quote above no longer hold, and it is left as it was because it is verbatim. The **handshake gate** no longer holds a release: since protocol v8 §6b (E1, E9, 2026-10-11) the release prints every open round and goes ahead, and `FORK_PIN` moving only on a close is what keeps a user on a jointly verified ripper (the release-time gates below; `CLAUDE.md` → *CI / release*). And step (5) has **three** emitted-doc tests, not two: `tests/test_bom_emitted.py` holds `scripts/emit_bom.py` beside the two named, and all three scripts have a `--check` mode.*

*The 2026-11-16 wording, verbatim from `CLAUDE.md` at `3e2f194a` (Project operations → CI / release), moved here from §6.5 so the step's rule and its reason are read together (R236, 2026-11-25):*

- **Releasing is automated** — do *not* hand-build/upload. Cut a release by pushing a version tag
  (`git tag vX.Y.Z && git push origin vX.Y.Z`) **or by dispatching the Release workflow with the tag
  as input — it creates the tag itself (works from the cloud session via the Actions API; tag pushes
  don't)**. `.github/workflows/release.yml` then builds the AppImage (reusing
  `build/build_appimage.sh`) and attaches it + a `.sha256` + the `.zsync` self-update file to a
  GitHub Release, with a signed build-provenance attestation; it then dispatches `publish-pypi.yml`,
  which publishes the wheel+sdist. `v0.*` tags publish as pre-releases. **Handshake record:** the
  release prints every open handshake round and goes ahead (protocol v8 §6b, from 2026-10-11) — see
  `docs/cyanrip-handshake.md`. A partly-verified pin is still an unverified pin: `FORK_PIN` moves
  only when a round closes. Before tagging (the reason for each step: `docs/architecture.md` §6.3):
  - **(1)** bump the version in **`src/platterpus/__init__.py` (`__version__`)** — the *single
    source*; `pyproject.toml` reads it dynamically, so do **not** add a version there;
  - **(2)** move the `CHANGELOG.md` `[Unreleased]` entries under a new `## [X.Y.Z] — <date>` heading
    with a matching compare link, both in `CHANGELOG.md`, which holds `[Unreleased]` and the 0.7
    releases (0.6.66 and older moved word for word, with their compare links, to
    `docs/archive/changelog-to-0.6.66.md` on 2026-12-20, TASKS R237; that file is a record and a
    release never edits it), and add `<release version="X.Y.Z" date="<date>"/>` as the first
    line of `<releases>` in the AppImage's AppStream file,
    `build/python-appimage/io.github.rmccann_hub.Platterpus.appdata.xml` (what software centres
    show as the version; TASKS R395);
  - **(3)** run **`pytest tests/test_no_stale_version_claims.py`** — the version-bump gate: it fails
    until the CHANGELOG has a section *and* a compare link for the new version, the `[Unreleased]`
    link points at it, the AppStream file's first `<release>` names it with the CHANGELOG's date,
    and README/SECURITY name the new minor and carry its stamp, **and until
    `docs/eac-parity.md`'s *Checked for release* line and `TASKS.md`'s *Roadmap checked for
    release* line both name the new version**: re-check the parity data for the release first
    (Part H.7's table against `TASKS.md`, every F3 grade the release changes, the README's
    *Capability & EAC-parity matrix*, and the roadmap section), move both lines, and republish
    the page *Platterpus road to finished* from the roadmap section. Every release, on both sides (the owner, 2026-12-16:
    *"make sure parity data on both sides is updated as a rule on new releases"*; TASKS R364);
    `tests/test_eac_parity_is_current.py` holds H.7 to `TASKS.md` on every commit, and the fork
    keeps its rows in its own `docs/eac-parity.md` under the same rule. **The roadmap's numbers
    and the pending parity list are generated, not hand-counted** (TASKS R367; the owner,
    2026-12-16): `python3 scripts/emit_roadmap.py` writes the block under the roadmap's route in
    `TASKS.md` (each step's rows with their live state, the counts, and the same data as JSON)
    and the *H.7a* block in `docs/eac-parity.md` (every gap one record names and another does
    not); the pre-commit hook runs it on every commit, and `tests/test_roadmap_emitted.py` runs
    its `--check` in CI and fails on a pending item nobody has triaged. Before a release, read
    the fork's file too: `git -C <clone of the fork> fetch origin platterpus-fork`, then
    `python3 scripts/emit_roadmap.py --peer <clone of the fork>`, and commit what it changes
    (without `--peer` the last read is kept, never invented). The page *Platterpus road to
    finished* is republished from the block's JSON whenever its `digest` changes, and at every
    release. **Every time it is, the line under its heading says when**, to the minute, in New
    York time with UTC beside it (the owner, 2026-12-27: *"make sure to timestamp the road to
    finish artifact on the next update, and all from then forward, so i know when it was last
    released"*; TASKS R461): run `python3 scripts/emit_roadmap.py --stamp` just before publishing
    and put what it prints over the old `id="updated"` line. Never type the time;
  - **(4)** restamp the docs the cycle touched: run `pytest tests/test_doc_version_stamps.py`; it
    lists every Markdown doc changed since the last release tag whose
    `*Last updated for Platterpus vX.Y.Z.*` footer must move to the new version (`docs/README.md` →
    *Doc version stamps*);
  - **(5)** **re-run the generators, AFTER the bump, not before**:
    `python3 scripts/emit_script_language.py`, `python3 scripts/emit_dependency_contract.py` and
    `python3 scripts/emit_bom.py` — all three embed `__version__`, so **hand-editing the footer does
    not fix it**; `--check` modes exist on all three, and
    `tests/test_dependency_contract_emitted.py` / `tests/test_script_language_emitted.py` /
    `tests/test_bom_emitted.py` are the authority. `python3 scripts/emit_ripper_inventory.py` is
    **not** version-stamped: run it when a handshake round ships a new provider contract, not when
    the version moves;
  - **(6)** **re-run `pip install -e .` before you believe a local suite run** —
    `tests/test_app.py::test_installed_metadata_matches_canonical_version` reads the version
    recorded at install time — and **read pytest's own exit code, not a pipeline's**.

#### WAIT FOR `main`'s OWN CI BEFORE DISPATCHING THE RELEASE, and it is not the PR's run

*Verbatim from `CLAUDE.md` at `f5305a7` (Project operations → CI / release), moved here when that file was trimmed to its rules and pointers. Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section.*

**WAIT FOR `main`'s OWN CI BEFORE DISPATCHING THE RELEASE, and it is not the PR's run.** A merge creates a **new commit** (a merge commit since 2026-10-12; a squash before), so CI starts again *on `main`* — and `release.yml`'s CI gate reads **that** run, by head SHA. Dispatching straight after a green PR therefore fires against a run that is still in progress, and the gate refuses with *"refuse to release a commit whose CI is not green"* — which reads like a red suite and is not one. Measured 2026-09-14: merged at 23:43:24, dispatched at 23:43:32, gate refused at 23:43:45, and `main`'s CI went **green at 23:50:07** on the same SHA. The seven-minute matrix is the whole wait. **The gate is right and must not be loosened** — it exists because a release could otherwise ship a commit whose suite was red *or had never run*, and "never run" is exactly the case it caught. Check the CI run for the merge SHA is `completed`/`success`, then dispatch. Same shape as the editable-install note above: a step that is correct and simply has to happen in the right order.

*Correction, 2026-10-19 (documentation audit): every pull request now merges with a **merge commit**; squash and rebase merging have been off since 2026-10-12 (`CLAUDE.md` → *Commit & PR hygiene*). A merge commit is also a new commit on `main`, so the wait described above is unchanged.*

*The 2026-11-16 wording, verbatim from `CLAUDE.md` at `3e2f194a` (Project operations → CI / release), moved here from §6.5 so the step's rule and its reason are read together (R236, 2026-11-25):*

- **WAIT FOR `main`'s OWN CI BEFORE DISPATCHING THE RELEASE, and it is not the PR's run.** A merge
  creates a **new commit** (a merge commit, or formerly a squash), so CI starts again *on `main`* —
  and `release.yml`'s CI gate reads **that** run, by head SHA. Check the CI run for the merge SHA is
  `completed`/`success`, then dispatch. **The gate is right and must not be loosened.** (The
  measured case: `docs/architecture.md` §6.3.)

#### The gates that actually run at release time live in `release.yml`, not in the checklist above

*Verbatim from `CLAUDE.md` at `f5305a7` (Project operations → CI / release), moved here when that file was trimmed to its rules and pointers. Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section.*

**The gates that actually run at release time live in `release.yml`, not in the checklist above** — and the checklist not naming them is how one of them was written to be satisfied by finding nothing. **Six**, and three of them run before the build — the last three cannot, because they need the binary. In order, apart from the CI gate the bullet above describes: **(a)** the **handshake record** (`scripts/handshake.py --release-gate --tag`), which prints every open round, the peer file each close rests on, and any override a lap records for the tag, and **refuses nothing**: handshake protocol v8 §6b (E1, E9), landed 2026-10-11 on the maintainer's word of 2026-10-07, lets either side release on any channel once its whole suite passes on the release commit from a clean checkout, which is the CI gate. What keeps a user on a jointly verified ripper is `FORK_PIN`, which moves only when a round closes. **Until v8 this was the handshake gate**: it refused a stable release while a round was open, held every tag our updater offers on the stable channel to that rule (N4, 2026-09-23; every final `v0.*`), and let one through only under a `§6b` `HANDSHAKE-OVERRIDE` in a released lap, which every release from 0.6.54 to 0.7.102 needed. It also routed on the same tag-shape list that decides whether GitHub publishes a pre-release, so the two had to stay identical (they diverged once, invisibly for the whole v0.x line); the publish list is the only one left; **(b)** the **changelog gate**, which requires `[Unreleased]` to be empty **and** the tag's own `## [X.Y.Z]` section to exist and be non-empty — both halves, because the first version checked only emptiness and then printed *"entries were moved"*, so **deleting** them passed identically; **(c)** the built-binary version check; **(d)** the **bundled-verifier check** (2026-09-25), which runs the AppImage's *own* Python on a genuine attestation — the updater imports `sigstore` lazily, so a bundle without a working copy passes `--version` and then refuses every update it is offered; **(e)** the **attestation check** (2026-09-25), which runs the updater's own `select_verified` over the new build's attestation and stages it as a release asset, so a release no installed app could update to fails here instead of on a user's machine. **When you change a gate, ask what it can be satisfied by** — an empty `[Unreleased]` is not evidence of a move, and a substring is not a branch.

*Amendment, 2026-10-27 (the claude-code-skills review of that day, item 1.5): a seventh gate, the **branch gate**, runs right after the CI gate. The CI gate asks whether the commit's checks are green, and a commit on any branch has green checks once its pull request ran, so a dispatch on a feature branch, or a tag pushed onto one, could release code `main` never received. The branch gate fetches `main` alone (never a plain `git fetch`, which would pull the `evidence` branch) and refuses unless `git merge-base --is-ancestor "$SHA" origin/main` says yes; a fetch or comparison that fails is a refusal too. `tests/test_release_git_steps.py` runs the step against real throwaway repositories. `CLAUDE.md`'s list of release-time gates does not name it yet.* *(Since 2026-11-16 `CLAUDE.md` keeps no list of its own; the wording below, which it pointed to, names the branch gate.)*

*Amendment, 2026-10-27 (the same review, item 2.8): **`release.yml` makes the tag itself, annotated, before it creates the release.** Until then `gh release create --target` made it, and GitHub makes that tag lightweight: no tagger, no date, no message. The new step, last before publishing so a refused release leaves no tag, tags the release commit as `github-actions[bot]` and pushes it, and the publish step uses `--verify-tag`, which refuses rather than make a tag of its own. It only ever creates, so it fits the `v*` ruleset (creation allowed, moves and deletes blocked; `PLANNING.md` KDD-43): a re-run on the same commit reuses the tag, a lightweight one with a warning, and a tag already on another commit is refused, because the fix is a new version. The push hands the token to that one `git` command as an HTTP header, since the checkout keeps none (item 1.4). Tags already published stay as they are (KDD-37, D7). KDD-43 and `CLAUDE.md` still say the tag is created when the draft is published *(corrected in both since; checked 2026-12-24)*. `tests/test_release_git_steps.py` runs the step against real throwaway repositories.*

*Amendment, 2026-10-27 (the same review, items 2.5, 2.9, 2.11, 2.12 and 3.6): four checks join `ci.yml`.* The **test job** fails a leg that collected fewer tests than `tests/collected-tests-baseline.txt`, because a suite that silently loses a module still passes everything it ran; and its coverage floor moved from 91 to the measured 93. Three **non-required** jobs run beside it: `commit-subjects`, which holds new subjects to the grammar in `CLAUDE.md` (a tool can enforce a convention a reviewer only notices); `workflow-lint`, actionlint and zizmor offline, because the workflows are code that runs with a token and nothing linted them; and `shellcheck`, over every tracked shell script outside the handshake records, whose list a test holds to every file with a shell shebang, so a script without `.sh` can't fall outside it. They become required when the owner adds them to the ruleset.

*Amendment, 2026-10-27 (the follow-up review of that day, on the hashed locks): a **non-required** `lock-check` job joins `ci.yml`.* *(Required since 2026-10-28, with `lock-install`: the owner added both to the default-branch ruleset.)* It runs `bash build/lock-requirements.sh --check`, which regenerates every lock with the uv version and `--exclude-newer` date its header records and diffs it against the committed file. It exists because nothing else could see a hand edit: a package deleted from `release.lock` passed `tests/test_dependency_locks.py`, which reads the file, and the first job to notice would have been the release. It needs PyPI and the exact uv, so it is a job, not a test. It also goes red when PyPI yanks a release a lock pins, which is worth a regenerated lock anyway. The same review's item 5 moved the required `sbom` job (and `workflow-lint`, `shellcheck` and `mutation.yml`) onto hashed locks: a required gate that installed `pip` and `cyclonedx-bom` by range was the one gate whose own tools could change under it between two runs of the same commit, and the `pip-audit` job's floor of locks it must find rose from five to seven with them. Item 4 added a second **non-required** job, `lock-install`: each lock but `ci.lock` (which the test jobs install anyway) goes into a clean venv of its own with `--require-hashes`, `pip check` runs on each, and then the builds the releases run, short of publishing: `python -m build --no-isolation` and `twine check` from `publish.lock`, and `build_appimage.sh`'s `python -m build --wheel --no-isolation` from `release.lock`. Until then `publish.lock` was first installed by the publish itself and `release.lock` and the AppImage lock first on `main`, so a lock that could not install would have been found by a release. The AppImage lock goes into a CPython 3.12 venv, the interpreter it was resolved for *(CPython 3.14 since 2026-11-02, for the same reason; and `lint.lock`, added on 2026-10-29, is left out like `ci.lock`, because the `lint` job installs it)*. The job holds no token and no secret.

*Amendment, 2026-10-27 (the same follow-up review, item 1): `dependencies.yml` gains a `relock` job.* Dependabot reads `pyproject.toml`, never the locks, so a range it widens changes nothing CI installs, and nothing took newer releases into a lock. Every Monday (and on dispatch) the job regenerates every lock with `--exclude-newer` at 00:00 UTC seven days back, Dependabot's cooldown, skips when the committed locks are already that new or when only the date line changed, and otherwise pushes a `relock/<date>` branch and opens a pull request, closing any older relock pull request it supersedes. It holds `contents: write` and `pull-requests: write` on the job alone, restores no cache (setup-uv's included), and passes its token to the one push as an environment-only HTTP header. Two limits are by design and visible: a pull request opened with `GITHUB_TOKEN` starts no workflow, so its body says no CI has run and a session carries it through on a branch of its own (KDD-43, as for Dependabot's); and when the repository does not let Actions open pull requests, the job fails red with the compare link to open one by hand.

**When a merge conflict is in a generated block, regenerate the block, and then re-check every hand-kept line in the same file** (added 2026-10-27). Combining the review's branches, `DEPENDENCIES.md` conflicted only inside the block `scripts/emit_bom.py` writes, so the fix looked mechanical: take one side, regenerate. But one side's commit had also changed a hand-kept row above the block (pip-audit's pin), and taking the other side dropped it silently. `emit_bom.py --check` passed, because the check covers only the block it writes. The repair was `23771c10`. Before taking a side, list each conflicted commit's hunks outside the generated region (`git show <c> -- <file>`) and carry them over.

**After integrating a branch cut before the last release, check the released `CHANGELOG.md` section against its tag** (added 2026-10-21). A cherry-pick places a hunk beside the neighbours it had when its branch was cut, so a branch that predates a release puts its `[Unreleased]` bullet inside the *released* section, and git reports no conflict. Four did on 2026-10-21 (R44, the timed rip, item 11, R13), all inside the published `[0.7.111]`, caught by comparing that section with `git show v0.7.111:CHANGELOG.md` and repaired in `18471330`. The check: everything from the newest released heading down must equal the tag's text byte for byte; anything else belongs under `[Unreleased]`.

**Give each parallel branch its own `TASKS.md` row numbers before it starts** (added 2026-10-26). Six agents built the EAC parity plan's fixes at once, each told to number its rows "after the last one". Each took the same next numbers, so R48 was claimed three times and R73 twice, and every merge had to renumber one side's rows in the lines that branch added (a script diffing the branch against the merge base) while leaving every other `R48` alone. Git reports these only when two branches touch the same row; a new row with a taken number merges silently. Hand each branch a range in its brief (`R67 to R72`), and after merging run `grep -c '^| R<n> '` for the numbers it used.

**And three more collide every time, measured again on 2026-11-03** (six branches, merged by cherry-pick into PR #430): the brief above was not followed that day, and R106, R107 and R108 were each claimed twice. (1) **Module size caps** in `tests/test_critical_rules_are_enforced.py`: two branches raise one cap from the same base, and git keeps one number, so resolve each to the module's real length now and keep both reason lines. A cap a branch grew without raising merges silently and fails only on the combined tree. (2) **Cited commits**: a cherry-pick gives each commit a new SHA, so every TASKS citation a branch wrote names a commit `main` will never hold; `git cherry-pick -x` records the old SHA in a `cherry picked from` trailer, and the citations are rewritten from those trailers before merging (`tests/test_cited_commits_are_reachable.py` fails until they are). (3) **One record's fields**: two branches add a field each to one call, and a union of both sides compiles until a third branch moved that call into a new record type (R51's `EacLogRender` and R62's `cancelled_by`, twelve tests red). Each branch's own tests passed every time. **Run the full gate on the combined tree before the pull request**, not only each branch's. **Measured a third time, on 2026-11-03 (seven branches):** (4) pick a branch's commits in `git rev-list --reverse <base>..<branch>` order; `git log`'s listing, read bottom up by eye, put a refinement before the commit it refined and raised a conflict the branch never had; and (5) **run the combined gate in its own worktree** (`git worktree add <scratch> <branch>`), because switching branches in the tree a background gate is reading changes the files under it and its verdict means nothing. Two sweeps failed only on the combined tree that day as well: a parametrize the dynamic-sweep guard reads as computed, and a CHANGELOG phrase the menu-path guard reads as a path.

**A parallel branch's work is not safe until it is pushed** (added 2026-11-23). On 2026-11-18 four helpers built wave 2 and the full uninstaller in their own worktrees, committed locally, and stopped together at the account's five-hour limit; the session then sat idle for five days, its container was replaced, and every worktree branch, commit and screenshot went with it. A container *restart* keeps worktrees; a *replacement* keeps only what reached the remote. So: when a helper stops for any reason, bring its commits onto the session branch and push them before ending the turn, even unfinished and even before the owner has approved the screenshots (nothing merges to `main` without that approval); keep screenshots meant for the owner in a pushed commit or a sent file, not only in the scratchpad; and run two helpers at a time, not four, so one allowance does not stop them all at once.

*The 2026-11-16 wording, verbatim from `CLAUDE.md` at `3e2f194a` (Project operations → CI / release), moved here from §6.5 so the step's rule and its reason are read together (R236, 2026-11-25):*

- **The gates that actually run at release time live in `release.yml`, not in the checklist above.**
  Seven, in order: **(a)** the **handshake record**, which runs first so it heads the log, prints
  every open round and refuses nothing (protocol v8 §6b, E1, E9, from 2026-10-11; until then it held
  a stable-offered release while a round was open unless a released lap recorded a `§6b`
  `HANDSHAKE-OVERRIDE`); then the CI gate above, which is what holds a release for its suite; then
  the **branch gate**, which refuses a commit that is not on `main` (2026-10-27); **(b)** the
  **changelog gate**: `[Unreleased]` empty **and** the tag's own `## [X.Y.Z]` section present and
  non-empty; **(c)** the built-binary version check; **(d)** the **bundled-verifier check**; **(e)**
  the **attestation check**. After the gates, `release.yml` makes an **annotated** tag on the
  release commit and publishes with `gh release create --verify-tag` (2026-10-27; tags before
  0.7.114 stay lightweight, KDD-37 D7). **When you change a gate, ask what it can be satisfied by.**
  (`docs/architecture.md` §6.3.)

#### Signing the release (maintainer-only, and read it before you arm it)

*Verbatim from `CLAUDE.md` at `f5305a7` (Project operations → CI / release), moved here when that file was trimmed to its rules and pointers. Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section.*

**Signing the release (maintainer-only, and read it *before* you arm it):** the offline-key `minisign` ritual is **`docs/architecture.md` §6.2 *Release signing*** (absorbed the former `release-signing.md` 2026-08-06). Pointed at from here because it is executed under release-time pressure and this section is the front door a maintainer actually opens — and because **its arming transition is dangerous to half-read**: the moment `update_signing.PUBLIC_KEY_B64` is non-empty the updater is fail-closed, so the *first* release after arming and every one after it **must** carry a `.minisig` or users cannot auto-update to it. Today the gate ships dormant (empty key, SHA-256 only), so nothing about releases changes until someone deliberately arms it. **The maintainer decided on 2026-09-25 that it is never armed** (KDD-37, D9), so do not propose arming it. What protects an update instead is the **build attestation, checked fail-closed in the app** (`update_attestation.py`, added 2026-09-25 on the maintainer's yes): `release.yml` must attest and stage `platterpus-x86_64.AppImage.sigstore.json` **before** the release is published, or no installed app can update to it (§6.2).

*Editorial note, 2026-11-25, not part of the moved text:* the ritual this names is retired and the dormant signing code removed (TASKS R239); §6.2 says where the ritual is kept.

*The 2026-11-16 wording, verbatim from `CLAUDE.md` at `3e2f194a` (Project operations → CI / release), moved here from §6.5 so the step's rule and its reason are read together (R236, 2026-11-25):*

- **Signing the release (maintainer-only, and read it *before* you arm it):** the offline-key
  `minisign` ritual is **`docs/architecture.md` §6.2 *Release signing***. The moment
  `update_signing.PUBLIC_KEY_B64` is non-empty the updater is fail-closed, so every release after
  arming **must** carry a `.minisig`. **The maintainer decided on 2026-09-25 that it is never
  armed** (KDD-37, D9), so do not propose arming it. What protects an update instead is the **build
  attestation, checked fail-closed in the app** (`update_attestation.py`): `release.yml` must attest
  and stage `platterpus-x86_64.AppImage.sigstore.json` **before** the release is published, or no
  installed app can update to it (§6.2).
  *(Editorial note, 2026-11-25, not part of the moved text: the ritual is retired and the dormant
  signing code removed, TASKS R239; §6.2 says where the ritual is kept.)*

#### The release hold, and each word that released through it

*Verbatim from `CLAUDE.md` at `3e2f194a` (Working with the maintainer, the release-hold bullet), moved here on 2026-11-16 when that file was trimmed to what a session needs on every task (`TASKS.md` R32). Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section.*

`CLAUDE.md` keeps the hold and the rule that only the owner's word releases; the record of each word and the release it covered is kept here. Add the next word to the end of this bullet's list, in the same form, when the owner gives it.

- **Autonomous releases are expected — but HELD from 2026-10-12 until the owner says otherwise.** The hold's stated reason was that the owner might rewrite history first (it was rewritten on 2026-10-12), and with release immutability on, a published release locks its tag to the commit it was cut from. **The owner's word of 2026-10-19 (*"When complete make the new release new lap etc. I want to do a new test run"*) released 0.7.109 and covered that release only; *"When you are both ready do a new release. Then let me know so I can do a full acceptance test."* (2026-10-20) released 0.7.110 only; and *"i can't do number 3 of waiting for me for a little bit, but do 1, and 2 do it as part of a full acceptance test, at least as long as we need to. proceed"* (2026-10-20, relayed by the claude-code-skills session at 22:31 UTC) covers the next release, carrying the second read and the fixes since 0.7.110, once its whole suite passes, plus any release needed only to carry the timed `.25`-vs-`.26` comparison into a Full run (0.7.111 shipped on it on 2026-10-21, and 0.7.112, which names `.26` and carries that comparison, is the second). *"4 yes, once the suite passes, default ripper stays .25 until a round approves another; include the Copy OK wording fix if ready."* (2026-10-26, answering the EAC parity plan of record) released 0.7.113 only. *"Release 0.7.114 now, naming .27 (5aeefc4) as the build under review, as STATUS-RELEASE-NEXT and TASKS R80 describe."* (2026-10-28) released 0.7.114 only. *"then release it and let me know when done"* (2026-10-29, answering whether to release 0.7.115, the first release installing `.27` by default) released 0.7.115 only. *"any downside to releasing both? if not, do it"* (2026-10-29, for our round 37 lap 2 and 0.7.116, the release that reads `.28`'s four wordings) released 0.7.116 only. *"Then release 0.7.117 naming .28 as the build under review, as your STATUS-RELEASE-NEXT says. That's my word."* (2026-11-03) released 0.7.117 only. *"Release all when ready and let me know to tell the fork"* and *"don't wait for the fork, release when ready"* (2026-11-03) released 0.7.118 only, the release carrying the fixes of that day's Full run and its review. *"release 0.7.119"* (2026-11-03) released 0.7.119 only, the first release installing `.28` by default after round 37 closed. *"Do the next release so we can do a test run"* (2026-11-04) released 0.7.120 only, the release naming `.29` as the build under review for round 38's Full run. *"when done, audit all docs to be up to date, then release everything you need to for me and fork"* (2026-11-04), with *"fork is going to release the next lap and .30 so we can do the testing on the new version with its improvements"* and *"get ready but wait for lap 12 to confirm"* (2026-11-05), released 0.7.121 only, the release naming `.30` as the build under review for round 38's drive test. *"Check hourly after. If ready close round a release new version. Use lastest fork release so we can full acceptance test. Update test if needed."* (2026-11-11) released 0.7.122 only, the first release installing `.30` by default after round 38 closed, naming `.31` as the build under review for round 39's five-rip run. *"check for lap 3, then do all you can, stop if you need answers, but then release all and do lap 4"* (2026-11-11) released 0.7.123 only, the release answering the fork's round 39 lap 3 (S14's C2 wording read, S15's option on every `-Z` pass) with the exact agreeing count, the whole-second C2 probe, and the word for writing a disc kept for that alone. *"if nothing else to do for this round, release the next version"* (2026-11-13, after round 39 closed) released 0.7.124 only, the first release installing `.31` by default, carrying each drive's own read offset, the cache check once per drive and the EAC-compatible log on by default. *"you have to release the new platterpus version for me to test i think, so do that"* (2026-11-14) released 0.7.125 only, the release naming `.32` as the build under review for round 40's rip. *"2. b"* (2026-11-16, choosing to release 0.7.126 after R155 and R156 are fixed) released 0.7.126 only, the first release installing `.32` by default after round 40 closed. *"yes do it all and release the new lap … if you can release the new version, if not, just do the lap back"* (2026-11-16) released 0.7.127 only, the release naming `.34` as the build under review for round 41's rip, after the pin moved from `.33` at the fork's round 41 lap 3 S9. *"yes, do the next release that covers everything it can"* and *"release the version, then release the lap"* (2026-11-18) released 0.7.128 only, the first release installing `.34` by default after round 41 closed, carrying the UX review's first wave; the second wave and the full uninstaller, still in review, wait for the release after. *"release lap 2 when ready, or release the 129 version, or both, whatever makes the most sense to do"* (2026-11-23) released 0.7.129 only, the release carrying wave 2 (one track table and verdict, grouped Settings, the Run tests screen) and the full uninstaller, and naming `.35` as the build under review for round 42's rip; `.34` stays the default; the owner's *"do the 0.7.130 release"* (2026-11-25) released 0.7.130 only, the first release to install `.35` by default after round 42 closed, carrying the unattended-run fixes (R195) and the uninstaller's scan-thread fix (R196); the owner's *"Yes, publish 0.7.131"* (2026-11-30), answering whether to publish it as part of finishing round 43 after the fork's round 43 lap 3 confirmed `.36`'s wordings (their *"Do all and release"* of 2026-11-27 meant the round), released 0.7.131 only, round 43's G3: it builds the approved cyanrip as the fork publishes it (R249) and offers to rebuild one built without that, measures the read offset from a disc (R150), and reads every `.36` part-2 wording; the owner's *"release 0.7.132"* (2026-11-30), answering *"release 0.7.132?"* once it was prepared, released 0.7.132 only, round 44's release: it names `.36` at `ed95bf2` as the build under review and collects a stopped securing pass's files only once the drive is released (R251); the owner's *"After S17's steps are built (Recommended)"* (2026-12-02), choosing when to release 0.7.133, was withdrawn before that release was published by *"I'd prefer if you wait for a new release until we did a new fork release and at least tested it this round. Or finish the round and we do a new release with a new beta fork release"* (2026-12-02), so it released nothing: 0.7.133's pull request (#564) was closed unmerged, and the next release follows `.37`'s rehearsal in round 44 (our round 44 lap 2 S2); that order was then replaced by the owner's "No releases happen for either repo until the lap is easy to close, and does close, on all open times. Fork then Releases. then sends a lap to platterlus with info, platterpus then releases new version And round closes" (2026-12-02), with *"After our release (Recommended)"* for where the Full run goes: no release from either repository until every open row of round 44 is settled, then the fork publishes `.37` and sends a lap describing it, then our release, then the owner's Full run of `.37` with it, on which the round closes. That word names the order and the one release of ours it allows; it is not yet a word to release it. The owner's *"Release 0.7.133, then lap 6 (Recommended)"* (2026-12-03), answering what to do once #568 (round 44's build for `.37`) was green, released 0.7.133 only: it reads `.37`'s reworded lines in both forms, sends its new flags where they belong, carries every row our round 44 lap 2 S24 promised, and names `.37` at `a815ed3` as the build under review. The owner's *"Release 0.7.134 (Recommended)"* (2026-12-07), asked once everything for it was on `main` (#587) and round 44 had closed approving `.37`, released 0.7.134 only: it installs `.37` as the approved build and carries the week's work (one folder for every file to send, the Full acceptance run testing everything a script can, drive setup after any change, the new output formats, finding a release by hand, checking an old rip, rip on insert). **The owner's answer of 2026-12-09, *"Cut tonight, run tonight (Recommended)"*, given once the fork's round 45 lap 9 had rebuilt `.38` at `6366c078`, released 0.7.135 only: it names that rebuild the build under test, reads its new lines, and carries round 45's fixes, so round 45's Full acceptance run can run that night; the run's added steps and the complete bundle moved to 0.7.136.** **The owner's answer of 2026-12-13, *"Quick 0.7.136, then rerun (Recommended)"*, given after that night's Full acceptance run ended early in Z4 on our own script defect, released 0.7.136 only: it carries the two harness fixes (R354, R347) and what was already merged (the drive review a pressed run can end, checkpoints), so the Full acceptance run can be run again to its end; the run's added steps, the complete bundle and the larger 0.7.136 rows moved to 0.7.137.** **The owner's answer of 2026-12-14, *"Release 0.7.137 now (Recommended)"*, asked once #622 was on `main` with every required check green and round 45 had closed approving `.38`, released 0.7.137 only: the first release installing `.38` (`6366c07`) by default, carrying the rerun's fixes (the Full acceptance run reordered, with sixteen hours for the damaged disc's secure re-read, R356; the rescue after a cancel that waits out a read before any signal, R357), the Full acceptance run's added steps and complete bundle, the menus and windows rework (R348), the cover and every tag before the rip (R350, R351) and R355's quick fixes.** **The owner's word of 2026-12-16 (*"Release when ready (Recommended)"*), given once the fork's round 46 lap 3 had arrived, covered 0.7.138 only, to be released once its work was merged and `main`'s own CI green: one release with everything (the owner's *"One release, everything"*), reading `.39` rebuilt at `b01dfff` in both forms (R372) with *Stop this track* on its `--stop-track-file` (R49), the rescue that signals only the cancelled rip's reader (R377), lyrics (R352), CTDB submission built and switched off (R43), and the rest of the round 46 step.** **The owner's word of 2026-12-21 (*"Release 0.7.139 now and send lap 10"*), given once the fork's round 46 lap 9 was filed and our lap 10 written, covered 0.7.139 only, to be released once its work was merged and `main`'s own CI green: the fixes the Full acceptance run of 2026-12-19 asked for (R396 to R398, R400 to R402), the reports a stranger's drive can teach us from (KDD-53; R403 to R405), and the drive's serial masked in what a person sends or files (R407), with R383 to R395 built before the run.** **The owner's word of 2026-12-23 (*"check new lap. then release the next version as needed"*, and to the fork, relayed in its round 46 lap 13 S14, *"Release 0.7.140 right away (Recommended)"*), given once that lap had closed round 46 `GO`/`GO`, covered 0.7.140 only, to be released once its work was merged and `main`'s own CI green: the fork's `.39` as the default build, and what the owner's console test and the fork's last two laps found (R408 to R413).** **The owner's word of 2026-12-23 (*"Release and send (Recommended)"*, chosen over releasing and holding the lap), given while its pull request waited on CI, covered 0.7.141 only, and our round 47 lap 2 with it: the fork's `.40` read in both forms and named the build under test, as round 47's run needs (R414 to R416).** **The owner's word of 2026-12-24 (*"Do all as recommended"*, whose first choice was to release 0.7.142 after the Full acceptance run had been read, so that it could include anything the run found) covered 0.7.142 only, to be released once that run was read and filed, its work merged and `main`'s own CI green: the run ended on 2026-12-26 and is at `aef5d48c` (R417 to R438).** **The owner's word of 2026-12-27 (*"release 0.7.143 first, then .41, with no lap needed in between"*), given once round 48 lap 2 was sent and `main` was green, covered 0.7.143 only: the fork's `.40` as the default build and `.41` read and named the build under test (R440, R452), everything the app generates in one folder with a window that clears old files (R442, R446), and R427, R428, R439, R443 to R445, R454 and R455.** **The owner's word of 2026-12-29 (*"yes, release 0.7.144 once .42 is out"*), given once round 48 had closed approving `.41`, covered 0.7.144 only, to be released once the fork had published `.42` and every check was green: `.41` as the default build and `.42` named the build under test (R458, R526), the checks after a rip in about half the time (R512), a drive's speed measured once and slower reads for a drive that obeys (R457, R456), a track made of several reads (R448), Qt 6.12 (R101, R516), and the short test for a new release (R523).** **The owner's word of the same day (*"yes to both, release 0.7.145 once .43 is out"*) covers 0.7.145 only, to be released once the fork has published `.43` and every check is green; the other of the two is our answer to round 49's first lap, to be sent if it finds nothing to dispute.** The hold otherwise stands until the owner lifts or restates it.** Until the owner lifts the hold, prepare a release (version bump, CHANGELOG, generators) only when asked, and never dispatch `release.yml`. Otherwise: cut releases via the `workflow_dispatch` path from the cloud session (see CI/release below); don't wait for a manual tag push.

### 6.3a Checkpoints: frozen, known-good releases (added 2026-12-12, KDD-52)

A **checkpoint** is a release we have proven good, frozen so that nobody can delete or edit it,
and kept as a place to rebuild from. The owner, 2026-12-12: *"no deleted, no changed, its just
there ... the rules may change, but no bugs ... on major releases with no bugs known."*

**What already survives every release.** The tag `vX.Y.Z` (ruleset *Release tags*: no update,
no deletion, no bypass) and the release's AppImage, which a published release cannot change.
A checkpoint adds the three things a release lacks: the claim that it is good, the fork's half,
and a branch.

**A release qualifies only when all four hold:**

1. the **primary** Full acceptance run of that exact release with that exact ripper build passed
   with no `fail`, `error` or `blocked` step, and is filed on `evidence` (a one-disc run does not
   count: its report says `counts_as_evidence: false`);
2. its handshake round is **closed**, both sides `GO`, on that build;
3. **no open bug** in `TASKS.md` is against it;
4. **the owner's word**, one word per checkpoint, as for a release.

**How a checkpoint is made.** On the owner's word, push the branch `checkpoint/vX.Y.Z` at the
release's commit (the commit `vX.Y.Z` names), ask the fork to push its `checkpoint/vX.Y.Z` at the
ripper commit the release was proven with, and add a row below in the same pull request. The
ruleset *Checkpoint branches* (`refs/heads/checkpoint/*`: rules `deletion`, `update`,
`non_fast_forward`, no bypass actors) then refuses every later push or delete. A fix from a
checkpoint starts on a **new** branch made from it; the checkpoint itself never moves.

**The ruleset, as created in Settings → Rules → Rulesets** (an agent session cannot create one:
the session's GitHub proxy refuses ruleset writes, 2026-12-12): name *Checkpoint branches*,
enforcement *Active*, no bypass list, target branches by pattern `checkpoint/*`, rules *Restrict
updates*, *Restrict deletions*, *Block force pushes*, and nothing else (*Restrict creations*
stays off, or no checkpoint could be made). Read its live state with
`gh api repos/rmccann-hub/Platterpus/rulesets`.

**The record.** One row per checkpoint; `tests/test_checkpoints.py` holds each row's shape.

| Version | Release commit | Fork commit | AppImage sha256 | Evidence run | Made | Owner's word |
|---|---|---|---|---|---|---|

None yet: the first candidate is 0.8.1.

### 6.4 When a release is bad (added 2026-09-28)

A version number is a claim about the field (KDD-35), and this is how that claim is
withdrawn. Every step below works from a browser. Two facts decide the order:

- **Withdrawing a release stops new offers; it does not undo installs.** The in-app
  updater reads the five newest *published* releases, unauthenticated
  (`update_check.RELEASES_API_URL`), offers the newest by version, and never offers
  anything older than the version running (`update_check.is_newer`). It cannot see
  drafts. So a user still on an older version stops being offered the bad one as soon
  as it is withdrawn, and a user who already installed it is rescued **only by a
  higher version** (step 5).
- **PyPI and GitHub are separate channels.** pipx users get the wheel from PyPI, and
  AppImage users get the release asset. Withdraw from both.

1. **Take the GitHub release down.** Delete it from its release page (the trash-can
   button beside Edit). Deleting also removes its assets: the AppImage, `.sha256`,
   `.sigstore.json`, `.zsync` and the release's copy of `install.sh`, and the updater
   and `install.sh` stop seeing it. **Releases on this repository are immutable since
   2026-10-12**, and that removes two options this step used to offer. A published
   release cannot be turned back into a draft, and once it is deleted its tag name can
   never be used for a release again, so `release.yml` cannot rebuild that version
   ([GitHub's immutable-releases docs](https://docs.github.com/en/code-security/concepts/supply-chain-security/immutable-releases)).
   The tag ruleset keeps the tag itself. The fix is always a new version (step 5).
2. **Yank it on PyPI.** On pypi.org: *Your projects* → `platterpus` → *Manage* →
   *Releases* → the version's *Options* → *Yank*, with a reason. pip and pipx then
   skip it unless someone pins that exact version (`==X.Y.Z`), PEP 592's rule. A yank
   can be undone from the same menu. Deleting a PyPI release cannot, and its version
   number can never be uploaded again, so yank rather than delete.
3. **If `install.sh` itself is what is bad, revert it on `main`.** The one-line
   installer runs `install.sh` from `main` (`README.md` → *Quickstart*), not from a
   release, so a bad commit there reaches every new install with no release involved.
   Open the merged pull request that changed it and press **Revert**. GitHub opens a
   revert pull request, and merging it (CI green, as always) fixes the one-liner at
   once.
4. **If the ripper pin is what is bad, withdraw it through the fork.** Switching the
   pin is a handshake round (`docs/cyanrip-handshake.md` §6), and before planning a
   rollback, check whose failure it is (§7.7e). That file is the home for how; this
   section does not restate it.
5. **Publish a higher version.** Only a higher version reaches users who already have
   the bad one: the updater offers nothing older than what is running, and `pipx
   upgrade` does not downgrade. A higher version that carries the last good code is a
   fix too. Cut it the usual way (`CLAUDE.md` → *CI / release*, with the reasons in
   §6.3). An open handshake round does not hold it (protocol v8 §6b, from
   2026-10-11); the release prints the round and goes ahead.
6. **Confirm the offer is gone.** Open
   <https://api.github.com/repos/rmccann-hub/Platterpus/releases?per_page=5> in a
   private browser window. That is the exact list the updater reads, and the bad tag
   must not be in it. On <https://pypi.org/project/platterpus/#history> the version
   carries a *yanked* label. Then, on a machine running an older version, **Help → Check for updates…** must not offer the bad one.

### 6.5 `CLAUDE.md` *Project operations* in full — moved 2026-11-16

`CLAUDE.md` keeps the commands a session runs and the rules that bite; the text below is every *Project operations* subsection as it stood before the R32 trim, except three: *Commit & PR hygiene* moved to `docs/github-workflow-sop.md` §0, and *Uninstall* and *Important paths* stayed in `CLAUDE.md` word for word.

*Verbatim from `CLAUDE.md` at `3e2f194a` (Project operations), moved here on 2026-11-16 when that file was trimmed to what a session needs on every task (`TASKS.md` R32). Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section; relative link targets are rebased to this file's folder; subsection headings are one level deeper.*

*This section grows as the project develops. Add concrete commands, paths, and operational notes as
they're established. Keep entries terse.*

#### Build commands

- AppImage: `bash build/build_appimage.sh` (produces `platterpus-x86_64.AppImage` at repo root via
  `python-appimage`)
- App icon: `python3 build/make_icon.py` (regenerates the committed
  `build/python-appimage/io.github.rmccann_hub.Platterpus.png` from `assets/platterpus-logo.svg`;
  needs an SVG rasterizer on PATH — `rsvg-convert`, Inkscape, ImageMagick, or the `cairosvg` module
  — **not** Pillow)

*Editorial note, 2026-12-21, not part of the moved text:* since TASKS R395 (2026-12-19)
`make_icon.py` writes seven icons: the 512 px one named above, and the 16 to 256 px ones
under `build/python-appimage/usr/share/icons/hicolor/<N>x<N>/apps/` (§6.1).

#### CI / release

- **CI:** *(one copy, R236 2026-11-25: its 2026-11-16 wording now closes §6.3's *CI*, beside the reason for the step.)*
- **Releases are IMMUTABLE once published** (the owner's setting, 2026-10-12): the tag cannot move,
  and no file can be added to or replaced on a published release. `release.yml` creates each release
  as a **draft** carrying every file, then publishes it; its re-run branch finishes a leftover draft
  and **refuses** a release that is already published, because re-running cannot re-upload its files
  (`tests/test_release_uploads_while_draft.py`). A broken published release is fixed by a new
  version, never by editing it. **CodeQL default setup** runs for Actions and Python (C/C++ was
  dropped on 2026-12-14, when TASKS R241 retired the repository's last C file and the scan
  failed with *No source files found*; add it back with the first C file), and
  **every action must be pinned to a full commit SHA** (the repository's Actions policy;
  `tests/test_workflow_permissions.py::test_every_action_is_pinned_to_a_full_commit_sha`).
- **Releasing is automated** *(one copy, R236 2026-11-25: its 2026-11-16 wording now closes §6.3's *Releasing is automated*, beside the reason for the step.)*
- **WAIT FOR `main`'s OWN CI BEFORE DISPATCHING THE RELEASE, and it is not the PR's run.** *(one copy, R236 2026-11-25: its 2026-11-16 wording now closes §6.3's *WAIT FOR `main`'s OWN CI*, beside the reason for the step.)*
- **The gates that actually run at release time live in `release.yml`, not in the checklist above.** *(one copy, R236 2026-11-25: its 2026-11-16 wording now closes §6.3's *The gates that actually run at release time*, beside the reason for the step.)*
- **Signing the release (maintainer-only, and read it *before* you arm it):** *(one copy, R236 2026-11-25: its 2026-11-16 wording now closes §6.3's *Signing the release*, beside the reason for the step.)*
- **Single record of changes:** every notable change is recorded in **`CHANGELOG.md`** (the one
  authoritative update log; Keep-a-Changelog style). Add a bullet to its `[Unreleased]` section **in
  the same commit** as the change. `PLANNING.md` (KDDs) and `docs/session-log.md` are for *design
  decisions and session history*, not the user-facing change record.

  *Amendment, 2026-12-20 (TASKS R237): `CHANGELOG.md` had reached 20,643 lines and 1.9 MB, so it
  now holds `[Unreleased]` and the 0.7 releases, from 0.7.100. Every release from 0.6.66 back to
  0.0.1 moved word for word, with its compare link, to `docs/archive/changelog-to-0.6.66.md`, as the
  fork moved its releases before `+platterpus.23` to an archive file in October; that file is a
  record and is not edited. A bullet, a release section and its compare link always go in
  `CHANGELOG.md`. `tests/test_no_stale_version_claims.py` checks the compare links of both files,
  each against itself, and that the oldest one left in `CHANGELOG.md` starts from the archive's
  newest release; `release.yml`'s changelog gate reads `CHANGELOG.md` only.*

#### Run commands

- **Quickstart from a fresh clone:** `bash dev-setup.sh` then
  `source .venv/bin/activate && platterpus`
- **Manual:**
  `python3 -m venv .venv && source .venv/bin/activate && pip install --upgrade pip && pip install -e . && platterpus`
- **From the AppImage (once published):** `./platterpus-x86_64.AppImage`
- **From a `pipx` install (once published):** `platterpus`
- **CLI flags on the AppImage:** there is **no `platterpus` on `PATH`** for AppImage users (only
  `pipx`/dev installs put one there). The AppImage entrypoint
  (`build/python-appimage/entrypoint.sh`) ends with `exec "$PYTHON_BIN" -m platterpus "$@"` (the
  bundled interpreter), so every flag below works by passing it to the AppImage directly, e.g.
  `./platterpus-x86_64.AppImage --doctor` or
  `./platterpus-x86_64.AppImage --ctdb-calibrate "<album folder>"`. (User-facing version in README →
  *Command-line usage*.)
- **Version check without launching the GUI:** `platterpus --version` (or
  `./platterpus-x86_64.AppImage --version`)
- **Preflight / "doctor" (first-pass environment test, no CD needed):** `platterpus --doctor` (no
  extra flags: it runs the full check and exits). For the tunable form use
  `python scripts/preflight.py`, which adds `--no-network` (skip the MB/CAA/CTDB reachability
  checks). It exits non-zero on a hard blocker. Logic lives in `src/platterpus/preflight.py` (reuses
  the real adapters + the dependency subsystem); `--doctor` and the script are thin CLIs over it.
  (cyanrip is the sole backend — KDD-18 — so there is no backend-override flag.)

#### Test commands

*One copy (R236, 2026-11-25):* the 2026-11-16 text of this subsection now closes `docs/testing.md` → *Moved from `CLAUDE.md` (2026-09-26): the test-command notes in full*, beside the older, fuller notes it condensed.

#### Lint / format commands

- **Lint:** `ruff check src tests scripts build` (config in `pyproject.toml` `[tool.ruff]`; rules
  `E,F,W,I,B,UP`, a few `N` rules, `S`, `DTZ`, `BLE001` and `RUF100` (the list is `select` there),
  `E501` off). Auto-fix: `ruff check src tests scripts build --fix`.
- **Format:** `ruff format src tests scripts build` (88-col, double quotes — matches the existing
  code). CI checks with `ruff format --check`.
- **Type-check:** `mypy` (bare invocation; config in `pyproject.toml` `[tool.mypy]`, strict
  def-typing across the whole package, plus `scripts/`, `build/*.py` and `.claude/hooks`). CI runs
  it as the gating `typecheck` job.
- **CI:** the `lint` job in `.github/workflows/ci.yml` runs both ruff commands in check mode on
  every push/PR, in parallel with `test` and `typecheck`.
- `ruff` and `mypy` are in the `dev` extra (`pip install -e ".[dev]"`).

#### Enforced safety (.claude/ + git hook)

Beyond the *guidance* in the Critical rules above, a few things are **enforced** (not only trusted):

- **`.githooks/pre-commit`** — blocks any commit that stages an audio/copyrighted-media file
  (Critical rule #8), even via `git add -f`. The hard guarantee behind the rule + the `.gitignore`
  backstop. Activate per clone with `git config core.hooksPath .githooks` (**`dev-setup.sh` does
  this**, and in a Claude Code session on the web the SessionStart hook
  `.claude/hooks/session-start.sh` does, because a fresh cloud clone never runs `dev-setup.sh`;
  tested by `tests/test_session_start_hook.py`). There is no bypass for audio: a test that needs
  real PCM generates it at test time (or reads it from outside the repo), and
  `git commit --no-verify` does not get past CI, whose required `media-guard` refuses the same file
  on push. Since 2026-12-16 (TASKS R367) the same hook also runs `scripts/emit_roadmap.py` and
  stages the two blocks it writes, the roadmap's live status in `TASKS.md` and the pending
  parity list in `docs/eac-parity.md`, so a change to a row carries its roadmap numbers in the
  same commit. It skips that step, saying so, while either file has unstaged edits; it refuses
  the commit only when the generator cannot read a record (exit 2); CI's `--check`
  (`tests/test_roadmap_emitted.py`) catches a commit made without it.
- **`.claude/settings.json`** (committed, shared) — permission `deny` for destructive commands
  (`rm -rf`, `git push --force`/`-f`/`--force-with-lease`) and secret reads (`.env*`, `secrets/**`),
  plus a `PreToolUse` hook, **`.claude/hooks/audio_guard.py`**, the Claude-session belt for the same
  rule (the git hook is the canonical guard). It reads the command it is judging: it blocks a commit
  or push while audio is staged and a command that itself stages audio, always allows
  `git restore --staged`/`reset`/`rm`, and **fails closed** (a commit or push is refused when it
  cannot read the staged list; everything else is allowed). Tested by
  `tests/test_audio_guard_hook.py`, every case also under a failing `git diff`. Deliberately does
  **not** prompt on normal `git push`, to preserve the merge-and-keep-going workflow. Personal
  overrides go in `.claude/settings.local.json` (git-ignored). Run `/memory` or `/hooks` to confirm
  what loaded.

- **The `evidence` branch stays out of every fetch (HR-2 §7, `docs/cyanrip-handshake.md` §7.4b).**
  Run evidence lives on an orphan `evidence` branch, hundreds of MB that no build reads. The
  SessionStart hook adds a negative refspec to each remote; where hooks do not run, run it yourself
  once per remote (git 2.29 or later):
  `git config --add remote.origin.fetch '^refs/heads/evidence'`. A tool that needs an evidence file
  fetches its commit by hash into a temporary bare repository (`scripts/laplang/evidence.py`), never
  into the working clone, because a `--depth` fetch makes a full clone shallow. A test reads
  evidence only through a fixture (`tests/evidence_paths.py`);
  `tests/test_no_new_evidence_readers.py` refuses a new reader. **The branch is append-only and
  never rewritten (HR-2 §3).** A rewrite of it, made on the owner's word of 2026-12-19 and pushed
  as `evidence-purged` (TASKS R394), was withdrawn on their word of 2026-12-21, *"Stay
  append-only"*, and never swapped in (`docs/cyanrip-handshake.md` §7.4c): `evidence` is the
  branch of record, a citation rests on it alone (HR-2 §6a, `laplang.evidence.WITHDRAWN_BRANCH`),
  its map resolves nothing, and `scripts/evidence_file.py commit` refuses to file onto the
  withdrawn branch.

#### Artifact filenames that cross machines

*One copy (R236, 2026-11-25):* the 2026-11-16 text of this subsection now closes `docs/cyanrip-handshake.md` §7.7l, beside the full convention it condensed.

#### Getting help (Claude Code / Anthropic)

For problems with the **AI tooling itself** — Claude Code, the Claude model, or the Anthropic API.
(This is *not* Platterpus end-user support; app questions route to the project maintainer, not
Anthropic.)

- **Fastest:** the support messenger at [support.anthropic.com](https://support.anthropic.com/en/) —
  message icon, bottom-right. Or, when signed in, **[Claude.ai](https://claude.ai)** /
  **[Console](https://console.anthropic.com)** → your initials → **"Get help."** (Signed-in routes
  faster — they see the account.)
- **API / developer issues:** [support.claude.com](https://support.claude.com).
- **Topic-specific email:** safety / harmful content → `usersafety@anthropic.com`; security
  vulnerability → `security@anthropic.com`; privacy / data request → `privacy@anthropic.com`.
- **Claude via Amazon Bedrock or Google Vertex:** contact AWS / Google support, not Anthropic
  directly.
- Reference: [How can I contact
  Support?](https://support.anthropic.com/en/articles/9015913-how-can-i-contact-support)

#### Session history

Chronological session notes — what was built, decided, and learned each session — live in
**[`docs/session-log.md`](session-log.md)** (newest first). They're kept out of this file so
the always-loaded project context stays lean and scannable.

**Graduation rule:** a durable lesson from the log belongs in its real home — *Code conventions* /
*Critical rules* above, a KDD in `PLANNING.md`, or `docs/architecture.md` / `docs/testing.md` — not
left only in the dated log. The log is append-only chronology; the rules are the distillation.

## 7. Security & licensing hygiene

- **No `shell=True`; argument lists only** (§3.3) — the GUI passes
  user-entered metadata into subprocess argv and path templates.
- **Never write secrets to the log** or to committed files. The release
  pipeline uses OIDC Trusted Publishing so there's no token to leak.
- **Respect the Distrobox routing boundary** (Critical Rule #3): the GUI calls
  the host-exported `~/.local/bin/cyanrip`; it does not enter the container,
  except the one scoped, user-approved force-stop exception.
- **Licensing:** we are GPL-3.0-only. Before reusing third-party code, check
  compatibility — e.g. CTDB verify is built **clean-room** from the GPL-2.0-or-later
  reference, *not* ported from the GPL-2.0-only `python-cuetoolsdb` (KDD-16).
  Protocols/algorithms are facts (not copyrightable expression); specific code
  is. When in doubt, reimplement from a spec and add an SPDX header.

## 8. Future improvements & directions

Concrete backlog lives in `TASKS.md`; this section is the *architectural*
horizon — the seams that exist so future contributors can take the program
places we haven't planned.

- **Backends as plugins.** The `RipBackend` ABC already makes backends
  swappable — it's how the previous backend was replaced by cyanrip (KDD-18). A small
  entry-point/registry could let third parties drop in a backend without
  editing `composition.py` (a `Config`-level backend selector was removed when cyanrip
  became the sole backend; reintroduce one here if a second returns).
- **A real preferences framework.** `config.py` is a flat dataclass with
  manual schema migration; as options grow, a typed settings registry with
  per-key metadata (label, help, backend-applicability) would let the Settings
  dialog build itself instead of hand-wiring each widget. A first step exists:
  `ui/setting_homes.py` names, for each setting, the one window that edits it.
- **CTDB repair** (KDD-14/16) ships, so it is no longer a direction: it was built
  natively in Python (KDD-47) and runs by itself after a rip
  (`main_window_ctdb_repair.py`).
- **Library management:** a multi-disc queue, udev-driven disc-insert events
  (insert detection today is a media poll, `main_window_tray_poll.py`) — all sit
  above the rip pipeline and need no changes to the adapter layer. Three items
  that belong here already ship: starting the rip when a known disc goes in
  (`main_window_rip_on_insert.py`, Settings → *When a disc goes in*, off by default),
  auto-move to a library folder (`library_move.py`,
  Settings → *Move finished rips to*), and ReplayGain, which cyanrip writes into
  each FLAC and the report records per track.
- **Internationalization:** user-facing strings are currently inline; a future
  `tr()` pass would route them through Qt's translation system.
- **Packaging reach:** AppImage + pipx today; the adapter/host-wizard split
  keeps a Flatpak-with-host-access or other channel conceivable without
  touching the GUI (subject to Critical Rule #3).

When you add a capability the author never imagined: keep the layer direction
(§2), put external calls behind an adapter (§3.1), never block the GUI thread
(§3.2), and leave a test. That's the whole contract.

## References

External sources for the practices above:

- **Python & typing:** [PEP 8](https://peps.python.org/pep-0008/) ·
  [PEP 484 type hints](https://peps.python.org/pep-0484/) ·
  [PEP 257 docstrings](https://peps.python.org/pep-0257/)
- **Adapters:** [`abc`](https://docs.python.org/3/library/abc.html) ·
  dependency-inversion principle
- **Subprocess:** [`subprocess`](https://docs.python.org/3/library/subprocess.html) ·
  [Bandit B602 `shell=True`](https://bandit.readthedocs.io/en/latest/plugins/b602_subprocess_popen_with_shell_equals_true.html) ·
  [`shlex.quote`](https://docs.python.org/3/library/shlex.html#shlex.quote)
- **Parsing:** [`re`](https://docs.python.org/3/library/re.html)
- **Qt threading:**
  [QThread](https://doc.qt.io/qtforpython-6/PySide6/QtCore/QThread.html) ·
  [Threads & QObjects](https://doc.qt.io/qt-6/threads-qobject.html) ·
  [Signals & Slots](https://doc.qt.io/qtforpython-6/tutorials/basictutorial/signals_and_slots.html) ·
  [Real Python — QThread](https://realpython.com/python-pyqt-qthread/)
- **Logging:** [Logging HOWTO](https://docs.python.org/3/howto/logging.html) ·
  [`logging`](https://docs.python.org/3/library/logging.html)
- **Testing:** [pytest](https://docs.pytest.org/)
- **Packaging & release:**
  [Python Packaging User Guide](https://packaging.python.org/) ·
  [`python-appimage`](https://github.com/niess/python-appimage) ·
  [PEP 621](https://peps.python.org/pep-0621/) ·
  [PyPI Trusted Publishers](https://docs.pypi.org/trusted-publishers/) ·
  [`pypa/gh-action-pypi-publish`](https://github.com/pypa/gh-action-pypi-publish) ·
  [SemVer](https://semver.org/) · [Keep a Changelog](https://keepachangelog.com/)
- **Security & licensing:**
  [OWASP — OS command injection](https://owasp.org/www-community/attacks/Command_Injection) ·
  [SPDX licenses](https://spdx.org/licenses/) ·
  [GNU license compatibility](https://www.gnu.org/licenses/gpl-faq.html)

---

*Last updated for Platterpus v0.7.144.*
