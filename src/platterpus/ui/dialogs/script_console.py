"""The test-script console (Run tests → Edit script…) — the batch runner's surface.

**The gap this closes.** :mod:`platterpus.uiscript` was built to the maintainer's
own specification — *"give me a debug testing option where i can copy and paste
command code into it so i dont need to be present but tests get executed anyway
in my absense"* — and shipped **entirely unwired**: a parser, a vocabulary, a
runner, a transcript renderer and a test file, with no menu item, no dialog and
no CLI flag anywhere in the application. `grep` for the package outside itself
returned nothing. A capability nobody can invoke is not a capability
(``docs/testing.md`` §5.p, the rule this is the second instance of), and the
version that made it *look* delivered is the changelog entry that announced it.

So this file is small on purpose. It adds no behaviour: it is the surface.

**Why it is modeless.** A script drives the main window and opens other dialogs.
An application-modal console would sit in front of the very thing it is meant to
operate, and the ``open`` verb's dialogs would stack behind it. ``show()`` keeps
the app usable and the runner's ``QTimer`` ticks the same either way.

**Why the transcript widget is PlainText.** It carries the ripper's own output
verbatim, and Qt's default ``AutoText`` *interprets* anything that looks like
markup. A cyanrip line containing ``<`` would be swallowed as an unknown tag and
the reader would never learn text went missing — ``CLAUDE.md``'s inbound-seam
rule, applied at the one widget that displays dependency output here.

**Its Run starts a test session, as Run tests does** (the owner, 2026-12-04,
TASKS R262). It used to run the editor's script directly, outside a session: no
session folder, no settings put back afterwards, no bundle. Run now hands the
script to the window's session path (``start_session``), which writes it into
the session folder and loads it back here to run. :meth:`run_now` still runs
directly: it is what the session path itself calls, and ``--run-script``.

**Tests are chosen on the Run tests screen, not here** (TASKS R188, the owner's
design of 2026-11-17). This console had a Load… file picker, and the two
start-up settings with Choose… and Use built-in; none of them could reach the
scripts packed inside the AppImage except the full acceptance test, so a script
we named to the owner was one they could not pick. Tools → Run tests…
now chooses every test, and its *Edit script…* opens the chosen script here; the
start-up settings moved there with the pickers (`ui/setting_homes.py`).

**Why nothing here blocks.** The one verb that runs a subprocess does it on a
helper thread (:class:`platterpus.uiscript.runner._CyanripJob`); this dialog only
ever appends text in response to a signal. Every button slot is a few
microseconds of work — no ``subprocess``, no network, no ``exec()`` of anything
that does either. That is the recurring trap CLAUDE.md names for dialogs.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QCloseEvent, QFont
from PySide6.QtWidgets import (
    QDialogButtonBox,
    QFileDialog,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from platterpus.ui import message_boxes
from platterpus.ui.dialogs import run_notice_window
from platterpus.ui.dialogs.centering import CenteredDialog
from platterpus.ui.dialogs.fit_scroll_area import FitScrollArea
from platterpus.ui.scroll_guards import append_keeping_position
from platterpus.ui.window_modality import run_window_modal
from platterpus.uiscript import run_sizes
from platterpus.uiscript.report import Outcome, RunReport, StepRecord, render
from platterpus.uiscript.runner import ScriptRunner
from platterpus.uiscript.script import parse
from platterpus.uiscript.verbs import verb_reference

if TYPE_CHECKING:
    from collections.abc import Callable

    from platterpus.user_settings import SettingWrite

log = logging.getLogger(__name__)

#: The console's title: the words of the button that opens it, Run tests' *Edit
#: script…* (TASKS R262). It was "Run test script", the menu item that is gone.
TITLE: str = "Edit script"

#: Shown in an empty console. A first-time reader should be able to press Run
#: without reading anything else and get a transcript that proves the feature
#: works — which is also the smallest possible smoke test of the wiring.
STARTER_SCRIPT: str = """\
# Lines starting with # are comments. Press Run.
log starting a self-check
snapshot before-anything
open settings
expect-dialog "Settings"
screenshot settings-open
cancel
expect-dialog none
log finished
"""


def _transcript_save_default() -> Path:
    """Where the "Save the transcript" dialog opens, and why not `$HOME`.

    It used to propose ``~/platterpus-transcript.txt`` — a file dropped straight
    into the home directory, which is the litter the maintainer asked us to stop
    making on 2026-09-11. A save dialog only *proposes*, so this was the mildest
    of the offenders; it is fixed anyway, because "we only suggested it" is how a
    default becomes the thing everybody has.

    ``~/Downloads`` first when it really exists — the same reasoning the evidence
    bundle uses, and the same function answers it, so the two cannot disagree
    about where a deliverable belongs. Otherwise the one deletable rig directory.
    Neither is created here: proposing a path in a save dialog does not need the
    folder to exist, and inventing a `Downloads` on a machine that has none puts
    files where the operator has no habit of looking.
    """
    from platterpus.test_session import downloads_dir, rig_parent

    home = Path.home()
    parent = downloads_dir(home) or rig_parent(home)
    return parent / "platterpus-transcript.txt"


class ScriptConsoleDialog(CenteredDialog):
    """Paste a batch, run it against the live window, read the transcript."""

    #: Emitted once per run, when the run is over, carrying the
    #: :class:`~platterpus.uiscript.report.RunReport` the runner produced.
    #:
    #: **Why this exists rather than reaching for ``dialog.runner``.** The runner
    #: is built lazily, inside :meth:`_on_run` — so a caller that wants to know
    #: when a run it started has finished cannot connect to ``runner().finished``
    #: *before* starting it, and the only alternative is to poke ``._runner``
    #: from outside and race the construction. That would make this dialog's
    #: internals part of another module's contract; this signal is the seam
    #: instead, and it re-emits what the runner already reports.
    #:
    #: Typed ``object`` because Qt's queued connections force it (`CLAUDE.md`'s
    #: typing rule: name the payload in a comment, since the type is gone). It is
    #: emitted **whatever** the runner sent — including a payload this dialog
    #: could not narrow to a ``RunReport`` — because a listener holding a
    #: resource for the duration of the run (the acceptance session holds a
    #: sleep-inhibitor child process) must be told the run is over on *every*
    #: path, not only the tidy one. A signal that fires on the happy path alone
    #: is a leak with a clean-looking transcript.
    run_finished = Signal(object)  # RunReport (or whatever the runner emitted)

    def __init__(
        self,
        window: QWidget,
        *,
        script_path: str = "",
        autorun: bool = False,
        save_setting: Callable[[str, object], SettingWrite] | None = None,
        start_session: Callable[[str, str], bool] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent or window)
        #: The window's session start: ``(script text, run size) -> started``.
        #: ``None`` (a test double with no window) runs the script directly.
        self._start_session: Callable[[str, str], bool] | None = start_session
        #: The size Run starts its session at: the size of the test Run tests
        #: opened here (`set_session_size`), or Full for a script typed in.
        self._session_size: str = run_sizes.FULL
        self.setWindowTitle(TITLE)
        self.setModal(False)
        self.resize(760, 640)

        #: The window the script drives. Held so `Run` can build a runner against
        #: the real main window rather than against this dialog.
        self._target: QWidget = window
        #: Where `Load` and `Save` start.
        self._script_path: str = script_path

        layout = QVBoxLayout(self)
        intro = QLabel(
            "Type or paste a batch of steps and press Run. Each step runs one "
            "at a time against the real window, so a script can open a dialog, "
            "check what is on screen, take a screenshot and dismiss it — the "
            "same actions a person would take, without a person.\n\n"
            "A failing step does NOT stop the batch: it is recorded and the run "
            "continues, because the point is to come back to a complete "
            "transcript.\n\n"
            "Run starts a test session, as Run tests does: the run keeps "
            "everything in its own session folder, and your settings are put "
            "back when it ends.\n\n"
            "To choose a test, built in or your own, use Tools → Run tests…; its "
            "Edit script… opens the test here.",
            self,
        )
        intro.setWordWrap(True)
        intro.setTextFormat(Qt.TextFormat.PlainText)
        # The intro and the script settings scroll; the editor, Run and the
        # transcript do not. Measured 2026-09-24 on a Steam Deck at 150% text
        # (853 × 533): with the settings group in the plain layout the console's
        # minimum was 473 px against 469 available, and Choose… / Use built-in /
        # Clear were squeezed to 12 px high. `FitScrollArea` is invisible whenever
        # the content fits, and it holds no scroll surface of its own — the
        # editor and transcript stay outside it, so nothing is nested.
        top = QWidget(self)
        top_layout = QVBoxLayout(top)
        top_layout.setContentsMargins(0, 0, 0, 0)
        top_layout.addWidget(intro)
        self._top_scroll: FitScrollArea = FitScrollArea(self)
        self._top_scroll.setAccessibleName(
            "About this console, and its script settings"
        )
        layout.addWidget(self._top_scroll)

        self._editor: QPlainTextEdit = QPlainTextEdit(self)
        self._editor.setPlainText(STARTER_SCRIPT)
        self._editor.setFont(_mono())
        self._editor.setAccessibleName("Test script")
        layout.addWidget(self._editor, stretch=3)

        # `autorun` and `save_setting` are accepted and unused since TASKS R188:
        # the start-up settings live on the Run tests screen now.
        del autorun, save_setting
        self._top_scroll.setWidget(top)

        # Qt's standard Close with the console's own buttons beside it, as every
        # other window of ours has (screen audit of 2026-12-04, TASKS R264): the
        # desktop's style places and labels Close, and Esc reaches it. Close
        # still goes through `reject()`, so it does not end a run in flight.
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        self._run_button: QPushButton = QPushButton("&Run", self)
        self._run_button.setDefault(True)
        self._run_button.clicked.connect(self._on_run_clicked)

        self._stop_button: QPushButton = QPushButton("&Stop", self)
        self._stop_button.setEnabled(False)
        self._stop_button.clicked.connect(self._on_stop)

        save_button = QPushButton("Sa&ve transcript…", self)
        save_button.clicked.connect(self._on_save_transcript)

        # Alt+M: the desktop's Close may take Alt+C (KDE labels it "&Close").
        help_button = QPushButton("Co&mmands", self)
        help_button.clicked.connect(self._on_show_reference)

        for button in (self._run_button, self._stop_button, save_button, help_button):
            buttons.addButton(button, QDialogButtonBox.ButtonRole.ActionRole)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        # THE RUN'S PROGRESS, kept on show (TASKS R263, the owner's design):
        # "Section 7 of 33 · About 2 h left (finishes about 3:10 AM)", and under
        # it a disc swap's countdown while one waits. The transcript scrolls; this
        # does not. Re-read every second (`_refresh_status`), from the runner's
        # own figures; PlainText, like every label here given text later.
        self._status_line: QLabel = QLabel("", self)
        self._status_line.setTextFormat(Qt.TextFormat.PlainText)
        self._status_line.setWordWrap(True)
        self._status_line.setAccessibleName("Run progress")
        self._status_line.setVisible(False)
        layout.addWidget(self._status_line)
        # R265's X7: the person's answer to `press-eject-button`, under the line
        # that asks for it and shown only while that step waits, so no dialog
        # ever waits for a person. Not in the button box, which shows every
        # button it lays out.
        self._pressed_button: QPushButton = QPushButton(
            "I &pressed the eject button", self
        )
        self._pressed_button.setVisible(False)
        self._pressed_button.clicked.connect(self._on_pressed)
        layout.addWidget(self._pressed_button)
        # TASKS R388: while the disc loop asks for another disc (`next-disc`),
        # the person may say the disc going in is scratched or damaged. The run
        # never waits for this: unclicked, the disc is simply not marked, and
        # the run records the mark as offered by the person, never as measured.
        self._damaged_button: QPushButton = QPushButton("This disc is &damaged", self)
        self._damaged_button.setToolTip(
            "Click before you close the tray on a scratched or damaged disc, so "
            "the run reads it as one. The run does not wait for this."
        )
        self._damaged_button.setVisible(False)
        self._damaged_button.clicked.connect(self._on_damaged)
        layout.addWidget(self._damaged_button)
        #: R353's notice window, built when a run first needs one.
        self._run_notice: run_notice_window.RunNoticeWindow | None = None
        self._status_timer: QTimer = QTimer(self)
        self._status_timer.setInterval(1000)
        self._status_timer.timeout.connect(self._refresh_status)

        transcript_label = QLabel("Transcript", self)
        transcript_label.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(transcript_label)

        self._transcript: QPlainTextEdit = QPlainTextEdit(self)
        self._transcript.setReadOnly(True)
        self._transcript.setFont(_mono())
        self._transcript.setAccessibleName("Transcript")
        # PLAIN TEXT, deliberately — see the module docstring. This widget shows
        # the ripper's own output and MusicBrainz-sourced titles.
        self._transcript.setPlaceholderText("The run's results appear here.")
        layout.addWidget(self._transcript, stretch=2)

        #: The runner for the current/last run. Recreated per run so a report
        #: from a previous run can never be appended to.
        self._runner: ScriptRunner | None = None
        #: Why a run in flight ends when this console closes; set by `close_for`.
        self._close_reason: str = ""
        #: One-shot: the folder the NEXT run writes into, set by an acceptance
        #: session so everything it makes stays in its one folder. Cleared when
        #: that run starts, so a later hand-started run is not redirected.
        self._contain_next_run_in: Path | None = None
        self._contain_next_rips: Path | None = None
        #: The run size for the next run only (`size_next_run`); ``None`` runs the
        #: whole script, which is every hand-driven run.
        self._size_next_run: str | None = None
        #: The test the next run is, and its blocks (`name_next_run`); one-shot.
        self._name_next_run: tuple[str, tuple[str, ...]] | None = None

        if script_path:
            # A saved path is a statement of intent: load it, but say so in the
            # transcript rather than silently replacing what the user sees.
            self._load_path(Path(script_path).expanduser(), announce=True)

    # --- Public surface, used by the autorun path ----------------------------

    def run_now(self) -> bool:
        """Start the batch in the editor. Returns whether one actually started.

        Public so `--run-script`, the autorun-on-launch path and the test
        session (which the Run button starts, TASKS R262) drive the *same* code.
        A second description of "how a script starts" would be the drift this
        project keeps naming.

        **Why it returns a bool rather than nothing.** :meth:`_on_run` refuses
        when a run is already in flight — correctly; two runners driving one
        window is a race with no useful outcome — and until now that refusal was
        invisible to the caller. A caller that *arms something for the duration
        of the run* (the acceptance session holds a `systemd-inhibit` child and
        waits for `run_finished`) would then record the batch as started, hold
        the machine awake, and wait for a signal belonging to a different script
        or to no script at all.

        That is `CLAUDE.md`'s *"Am I asserting that a thing HAPPENED, or that it
        was REQUESTED?"* at the seam this feature added: `run_now()` is a request
        to start, and only the runner knows whether one is now running. So the
        answer is read off the runner rather than assumed from having asked.
        """
        return self._on_run()

    def contain_next_run_in(self, folder: Path, *, rips: Path | None = None) -> None:
        """Make the next run write into ``folder`` and build no bundle of its own.

        See :meth:`ScriptRunner.contain_in`. One-shot on purpose: the session that
        asked owns the one bundle, and only for its own run.
        """
        self._contain_next_run_in = folder
        self._contain_next_rips = rips

    def size_next_run(self, size: str) -> None:
        """Run the next batch at ``size`` (Quick, Standard or Full). One-shot.

        See :meth:`ScriptRunner.set_run_size`. One-shot for the same reason as
        :meth:`contain_next_run_in`: a size left over from the acceptance session
        must not quietly shrink the next hand-driven run.
        """
        self._size_next_run = size

    def name_next_run(self, name: str, blocks: tuple[str, ...]) -> None:
        """Record the next run as the pre-built test ``name`` (TASKS R188). One-shot.

        See :meth:`ScriptRunner.name_test`; one-shot like :meth:`size_next_run`,
        so a later hand-started run is not reported as a test it is not.
        """
        self._name_next_run = (name, blocks)

    def load_file(self, path: Path) -> bool:
        """Load a script file into the editor. Returns whether it loaded.

        Public because `--run-script` needs it and reaching into `_load_path`
        from `app.py` would make the console's internals part of the CLI's
        contract.

        **The return value is the fix for a run that was lost on the rig**
        (2026-08-13). This used to return ``None``, so `app.py` called
        ``run_now()`` unconditionally — and a path that could not be read left
        the editor holding :data:`STARTER_SCRIPT`, which then ran. The operator
        got a clean-looking transcript, correctly stamped with the app version,
        of a nine-line sample they never asked for. `_load_path` *had* reported
        the failure into the transcript pane; ``_on_run`` clears that pane as its
        first act, so the one sentence explaining what happened was erased about
        120 ms after it was written, by the very call that followed it.
        """
        return self._load_path(path, announce=True)

    def report_autorun_refused(self, path: Path, detail: str = "") -> None:
        """Say, in the transcript and on screen, that no script was run.

        Called by ``--run-script`` when the named file would not load. It has to
        be *both*: the transcript is what the operator reads, and nothing else
        will overwrite it now that the run is refused — but an unattended launch
        may be watched from across the room, so the empty-looking window also
        gets a message box it cannot be mistaken for a finished run.

        ``detail`` is the resolver's own account of what it searched. It is
        passed through verbatim rather than summarised: "not found" is only
        useful next to *where it looked*, and the operator is the one who knows
        which of those directories the file is actually in.
        """
        self._append(
            f"REFUSED TO RUN.\n"
            f"  --run-script named: {path}\n"
            + (f"  {detail}\n" if detail else "")
            + "  Nothing was run. The editor still holds the previous script, and\n"
            "  running it would have produced a transcript of the wrong thing."
        )
        message_boxes.warning(
            self,
            "Platterpus — no script was run",
            f"--run-script could not open:\n\n{path}\n\n"
            + (f"{detail}\n\n" if detail else "")
            + "Nothing was run.",
        )

    def script_text(self) -> str:
        return self._editor.toPlainText()

    def set_script_text(self, text: str) -> None:
        self._editor.setPlainText(text)

    def transcript_text(self) -> str:
        return self._transcript.toPlainText()

    def status_text(self) -> str:
        """The run's progress line(s) as shown, "" when hidden."""
        return "" if self._status_line.isHidden() else self._status_line.text()

    def _refresh_status(self) -> None:
        """Re-read the runner's progress line and any swap's countdown (GUI thread)."""
        runner = self._runner
        if runner is None or not runner.running:
            self._status_timer.stop()
            self._status_line.setVisible(False)
            self._pressed_button.setVisible(False)
            self._damaged_button.setVisible(False)
            self._run_notice = run_notice_window.refresh(self, self._run_notice, None)
            return
        hand = runner.hand_prompt_line()
        lines = [
            text
            for text in (runner.progress_line(), runner.swap_countdown_line(), hand)
            if text
        ]
        self._status_line.setText("\n".join(lines))
        self._status_line.setVisible(bool(lines))
        self._pressed_button.setVisible(bool(hand))
        # R388: offered only while the disc loop waits for a disc; once clicked
        # it says so and cannot be clicked again for that disc.
        offering = runner.disc_offer_open()
        marked = runner.disc_offered_damaged()
        self._damaged_button.setVisible(offering)
        self._damaged_button.setEnabled(offering and not marked)
        self._damaged_button.setText(
            "Marked as damaged ✓" if marked else "This disc is &damaged"
        )
        # R353: the drive is moving, or it is your turn, in a window of its own.
        self._run_notice = run_notice_window.refresh(
            self, self._run_notice, runner.current_notice()
        )

    def _on_pressed(self) -> None:
        """The person pressed the drive's button (`press-eject-button`, R265)."""
        if self._runner is not None:
            self._runner.answer_hand_prompt()
        self._pressed_button.setVisible(False)

    def _on_damaged(self) -> None:
        """The person marks the disc going in as damaged (`next-disc`, R388)."""
        if self._runner is not None:
            self._runner.offer_damaged()
        self._refresh_status()

    @property
    def runner(self) -> ScriptRunner | None:
        return self._runner

    def set_session_size(self, size: str) -> None:
        """The size the Run button's session runs at (Run tests' chosen test)."""
        self._session_size = size

    # --- Slots ---------------------------------------------------------------

    def _on_run_clicked(self) -> bool:
        """The Run button: start a test session with the editor's script.

        Through the window's session path (``start_session``), the one Run tests
        uses, so a script run from here gets its session folder, its settings
        restore and its one bundle like every other test (TASKS R262). The
        session writes the script into its folder, loads it back here and calls
        :meth:`run_now`. Returns whether a session started; a refusal says why on
        screen (the session's own message), or in the transcript for an empty
        editor.
        """
        if self._start_session is None:
            return self._on_run()
        if self._runner is not None and self._runner.running:
            log.info("script console: Run pressed while a run was in progress")
            return False
        text = self._editor.toPlainText()
        if not text.strip():
            self._append("Nothing to run: the editor is empty.")
            return False
        log.info("script console: Run starts a test session (%s)", self._session_size)
        return self._start_session(text, self._session_size)

    def _on_run(self) -> bool:
        """Start a run. Returns whether one is now in flight.

        Connected to the Run button, whose `clicked` signal discards the return
        value — that is fine and deliberate: the button's user is looking at the
        console and can see nothing happened, while a *programmatic* caller
        cannot. See :meth:`run_now` for why the value exists at all.
        """
        if self._runner is not None and self._runner.running:
            log.info("script console: Run pressed while a run was in progress")
            return False
        source = self._editor.toPlainText()
        steps = parse(source)
        # A parse problem is NOT a refusal to run. Bad lines become steps that
        # carry their own error and are reported at their line number; the other
        # lines still run. That is the parser's contract and the console must not
        # second-guess it — a batch left overnight is worth more with 58 of 60
        # steps done than with none.
        bad = [s for s in steps if not s.ok]
        self._transcript.clear()
        self._append(f"{len(steps)} step(s) parsed; {len(bad)} will report an error.")
        runner = ScriptRunner(self._target, parent=self)
        if self._contain_next_run_in is not None:
            runner.contain_in(self._contain_next_run_in, rips=self._contain_next_rips)
            self._contain_next_run_in = None
        if self._size_next_run is not None:
            runner.set_run_size(self._size_next_run)
            self._size_next_run = None
        if self._name_next_run is not None:
            runner.name_test(*self._name_next_run)
            self._name_next_run = None
        # The loaded file's name, so a run's own bundle says which test it was
        # (`platterpusQuickcheck<stamp>.tar.gz`, TASKS R270).
        if self._script_path:
            runner.name_script_file(Path(self._script_path).name)
        runner.step_recorded.connect(self._on_step)
        # `swap-disc` says which disc to put in WHILE it waits (TASKS R260).
        runner.announced.connect(self._append)
        runner.finished.connect(self._on_finished)
        self._runner = runner
        self._run_button.setEnabled(False)
        self._stop_button.setEnabled(True)
        runner.start(steps, source=source)
        if runner.estimate:
            # Said before the first step's line, so whoever starts a run learns
            # how long to leave it (TASKS D6).
            self._append(runner.estimate)
        # …and kept on show while it runs, updated as sections finish (R263).
        self._refresh_status()
        self._status_timer.start()
        # ASK the runner, do not assume. `ScriptRunner.start` has its own refusal
        # ("already running"), and a `return True` here would be this method's
        # opinion of what it requested rather than a statement about what is
        # happening. The two agree today; only one of them keeps agreeing if
        # `start` grows a second reason to decline.
        return runner.running

    def _on_stop(self) -> None:
        if self._runner is not None:
            self._runner.stop("stopped from the console")

    def _on_step(self, record: object) -> None:
        # Typed `object` because Qt's queued connections force it; narrowed here
        # rather than trusted (CLAUDE.md typing rule).
        if not isinstance(record, StepRecord):
            log.warning("script console got a non-StepRecord payload: %r", type(record))
            return
        self._refresh_status()  # a finished step may start the next section
        marker = "ok  " if record.outcome is Outcome.PASS else record.outcome.value
        line = f"L{record.line_no:>3} {marker:<8} {record.source}"
        if record.detail:
            line += "\n" + "\n".join(
                f"          {part}" for part in record.detail.splitlines()
            )
        self._append(line)

    def _on_finished(self, report: object) -> None:
        self._status_timer.stop()
        self._status_line.setVisible(False)
        self._run_button.setEnabled(True)
        self._stop_button.setEnabled(False)
        if isinstance(report, RunReport):
            # The full render, not a summary line: this is the thing the
            # maintainer pastes back, and a verdict without the steps under it is
            # half a report.
            self._transcript.setPlainText(render(report))
        else:
            log.warning("script console got a non-RunReport payload: %r", type(report))
        # Re-emit LAST, and on every path. Last, because a listener's first act is
        # usually to read `transcript_text()` — emitting before the render above
        # would hand it the streaming lines rather than the finished report. Every
        # path, because the unnarrowable payload is still the end of the run, and
        # whoever is holding something open for its duration has to hear about it.
        self.run_finished.emit(report)

    def _load_path(self, path: Path, *, announce: bool) -> bool:
        """Read a script file into the editor, reporting failure visibly.

        A path that cannot be read is stated in the transcript AND logged AND
        reported to the caller. The alternative — leaving whatever was in the
        editor — is the silent-failure shape: the *next* run looks exactly like a
        successful one, because it is a successful run of the wrong script.
        """
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            log.warning("script console could not read %s: %s", path, exc)
            self._append(f"could not read {path}: {exc}")
            return False
        self._editor.setPlainText(text)
        self._script_path = str(path)
        if announce:
            self._append(f"loaded {path} ({len(text.splitlines())} lines)")
        return True

    def _on_save_transcript(self) -> None:
        text = self._transcript.toPlainText()
        if not text.strip():
            self._append("nothing to save yet — run a script first.")
            return
        chosen, _ = QFileDialog.getSaveFileName(
            self,
            "Save the transcript",
            str(_transcript_save_default()),
        )
        if not chosen:
            return
        try:
            Path(chosen).write_text(text, encoding="utf-8")
        except OSError as exc:
            log.warning("script console could not write %s: %s", chosen, exc)
            message_boxes.warning(self, "Could not save", f"{chosen}\n\n{exc}")
            return
        self._append(f"transcript saved to {chosen}")

    def _on_show_reference(self) -> None:
        box = QMessageBox(self)
        box.setWindowTitle("Script commands")
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(verb_reference())
        run_window_modal(box)

    def _append(self, text: str) -> None:
        # Sticky bottom: follow the tail only if we were already at it. Appending
        # unconditionally scrolls to the end, which is right while a run streams
        # past and wrong the moment you scroll up to read a failure — the next
        # step drags you away from the thing you stopped to look at (maintainer,
        # 2026-08-13).
        append_keeping_position(self._transcript, text)

    # --- Teardown ------------------------------------------------------------

    def close_for(self, reason: str) -> None:
        """Close the console, recording ``reason`` as why a run in flight ended.

        The main window closes the console as part of its own teardown, and the
        transcript used to say "the console was closed" either way. The fork read
        that in round 29's bundle as the operator closing the console, when it
        was the main window (their round 30 S25). One reason per cause.
        """
        self._close_reason = reason
        self.close()

    def reject(self) -> None:
        """Esc does not end a run in flight; the window's close button does.

        ``QDialog`` maps Esc to ``reject()``, which hides the dialog through
        ``done()`` without passing ``closeEvent``, so the run went on with no
        console on screen (round 29's Full acceptance run, 2026-09-30: a stray Esc hid it
        three seconds before the window closed). A run is stopped deliberately,
        with the Stop button or the close button, never by a key that may not
        have been meant.
        """
        if self._runner is not None and self._runner.running:
            log.warning(
                "script console: Esc ignored while a run is in flight; use Stop "
                "or the window's close button to end it"
            )
            return
        super().reject()

    def closeEvent(self, event: object) -> None:  # noqa: N802 — Qt override
        """Stop a run before the window that hosts its timer goes away.

        The runner is parented to this dialog, so closing without stopping would
        destroy a live ``QTimer`` mid-run — and, worse for the person reading the
        result, leave a transcript with no verdict. ``stop()`` also kills any
        ripper call still in flight.

        Logs whether the close came from outside the app (the window manager, a
        close button) or from our own code, which round 29's log could not say.
        """
        reason = self._close_reason or "the console was closed"
        spontaneous = isinstance(event, QCloseEvent) and event.spontaneous()
        if self._runner is not None and self._runner.running:
            log.info(
                "script console closing with a run in flight (%s; %s)",
                reason,
                "from outside the app" if spontaneous else "from the app itself",
            )
            self._runner.stop(reason)
        super().closeEvent(event)  # type: ignore[arg-type]  # Qt's QCloseEvent, typed loosely at this seam


def _mono() -> QFont:
    """A fixed-pitch font, so a transcript's columns line up when pasted."""
    font = QFont("monospace")
    font.setStyleHint(QFont.StyleHint.TypeWriter)
    return font
