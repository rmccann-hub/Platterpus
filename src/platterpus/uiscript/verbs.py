"""The closed vocabulary: one entry per verb, and nothing outside it runs.

**This table is the security boundary**, not a convenience index. The parser
rejects anything not listed here, so adding a capability to the scripting surface
is a deliberate edit to this file rather than a side effect of implementing
something else. That is the whole reason the vocabulary is data rather than a
scatter of ``if verb == ...`` branches in the runner.

**What is deliberately absent, and why.** No verb deletes a file, runs the
uninstaller or launches an external application, and, but for the argued
exceptions below, none opens the tray or installs a dependency. Those are all reachable from the GUI a human is driving; none of
them belongs in a batch that runs while nobody is watching, because the failure
mode of an unattended destructive action is unbounded. A script that needs one of
those is a script that needs a person.

**One argued exception: ``install-ripper``** (2026-10-21). The owner's timed
rip compares two cyanrip fork builds in the Full acceptance run (the fork's round 36 lap 1
S15), which cannot be done without installing each in turn. It installs only a
build our record knows (a numbered fork release, the approved build, the build
under review), through the same function as ``--install-ripper <commit>`` and
the setup wizard's step engine; ``uiscript/install_verbs.py`` carries the full
argument. Nothing else on this list moved.

**cyanrip is passed through for real, not simulated.** The maintainer's
instruction: *"it needs to be an independent test, but have full access to every
surface exposed by the application and also cyanrip. the passthrough should be
real, or at least have logic."* So ``cyanrip <args…>`` invokes the
**host-exported binary** through :func:`platterpus.adapters.rip_backend.
run_capture` — the same seam the application's own probes use, so the test
exercises the real path rather than a parallel one that could drift from it. It
inherits that seam's killable child, its bounded timeout and its
diagnostics-on-failure for free, which is also why it is not reimplemented here.

**And a second: ``swap-disc``** (2026-12-04, TASKS R260). It opens the tray, as
``cycle-tray`` does on the owner's word for the drive-cap test (R255), because the
owner chose a step that asks for the next disc so one unattended run can cover
every disc (*"Yes, add a swap step (Recommended)"*). It opens the tray and
nothing else; the person closes it.

**And a third: ``eject-while-ripping`` and ``press-eject-button``** (2026-12-04,
TASKS R265, the owner's *"Allow, as a measurement (Recommended)"*). While a rip
this script started reads with ``--lock-tray``, the first asks the tray to open
once by ``eject``'s CD-ROM request alone (the kernel is expected to refuse it
while the drive is open), and the second asks a person to press the drive's own
button, which is what the lock guards; ``cycle-tray`` still refuses under a rip.
Neither fails, and a tray that opens is closed again once the rip ends
(``uiscript/locked_eject_verbs.py``). ``press-eject-in-search`` asks for the same
press while ``cyanrip -f`` reads and nothing locks the tray (TASKS R507,
``uiscript/search_eject.py``); what opens it is the person's hand, not a step.
``force-stop-rip`` opens it too, as the window's own *Force stop* does, and
``record-kept-tracks`` closes it again (TASKS R523, ``uiscript/force_stop_verbs.py``).

**There is no escape hatch, on purpose.** ``eval`` and ``call`` (arbitrary Python
against the window) were reserved here from the start, with a separate "allow the
unsafe verbs" opt-in, and neither was ever built. They were removed on
2026-09-30, the verbs, the opt-in setting and its box together, on the
maintainer's ruling that they were future-proofing rather than something needed.
Every capability this language has is a named verb in the table below, so the
table is the whole of what a script can do. A future need is a new verb, argued
for like any other (``CLAUDE.md``: *a new testing capability is a SCRIPT VERB*).
"""

from __future__ import annotations

from dataclasses import dataclass

from platterpus.cyanrip_cli import VERIFY_LOG_FLAG, VERSION_FLAGS


@dataclass(frozen=True)
class Verb:
    """One command in the vocabulary.

    - ``name``: the word as typed, always lower-case.
    - ``min_args`` / ``max_args``: arity, checked by the parser so an arity
      mistake is reported against its own line rather than blowing up mid-run.
      ``max_args`` of ``None`` means "the rest of the line", used by the verbs
      whose tail is free text (``log``, ``album``).
    - ``help``: one line, shown in the console's built-in reference. Kept here so
      the reference cannot drift from the implementation — the console renders
      this table rather than a second hand-written list.
    """

    name: str
    min_args: int
    max_args: int | None
    help: str
    #: True when this verb's arguments can be filesystem paths, so a leading
    #: ``~/`` is expanded at parse time. Declared per verb rather than applied to
    #: every token because the free-text verbs (``log``, ``expect-cyanrip``) carry
    #: *messages and match patterns*, and silently rewriting one of those would
    #: turn an assertion into a different assertion. See
    #: :func:`platterpus.uiscript.script.expand_home` for why the expansion has to
    #: happen at all.
    takes_paths: bool = False
    #: False while the runner has no handler for this verb yet. The table is what
    #: the console's reference renders, so an advertised verb with no
    #: implementation would offer a user a command that fails at RUN time —
    #: `docs/testing.md` §5.p, *a documented capability is not a capability*, and
    #: for an unattended batch it means dying mid-run. `tests/test_uiscript.py`
    #: sweeps this against the runner's real handlers, so it cannot go stale in
    #: either direction.
    implemented: bool = True

    def arity_problem(self, count: int) -> str | None:
        """Human-readable arity complaint, or ``None`` when the count is fine."""
        if count < self.min_args:
            return (
                f"'{self.name}' needs at least {self.min_args} argument(s), got {count}"
            )
        if self.max_args is not None and count > self.max_args:
            return (
                f"'{self.name}' takes at most {self.max_args} argument(s), got {count}"
            )
        return None


#: The vocabulary, grouped by what it is for. Order is the order the console's
#: reference lists them, so it reads as a tutorial rather than an alphabet.
_VERB_LIST: tuple[Verb, ...] = (
    # --- Narration and pacing ------------------------------------------------
    Verb("log", 1, None, "log <text> — write a line into the transcript"),
    Verb("wait", 1, 1, "wait <seconds> — pause (fractions allowed, max 600)"),
    Verb(
        "abort",
        0,
        None,
        "abort [reason] — stop the batch here. Two other verbs can end a run: "
        "`abort-if-failed`, on a failure in its own section, and a `wait-for-rip` "
        "that runs out with the rip still reading. So can the drive: a run whose "
        "drive has gone waits ten minutes for it, then stops",
    ),
    Verb(
        "abort-if-failed",
        0,
        None,
        "abort-if-failed [reason] — stop ONLY if a step has already failed. For a "
        "PRECONDITION (am I on the right build?), where continuing gathers hours "
        "of evidence about the wrong subject. A finding must never use this.",
    ),
    # --- Evidence ------------------------------------------------------------
    Verb(
        "screenshot",
        1,
        1,
        "screenshot <name> — save a PNG of the whole app, dialogs included",
    ),
    Verb(
        "snapshot",
        1,
        1,
        "snapshot <name> — record the visible state as text in the transcript",
    ),
    # --- The walkthrough (PLANNING.md KDD-42) -------------------------------------
    Verb(
        "callout",
        2,
        None,
        "callout <n> <label…> — mark the one visible button or label reading "
        "<label> with the number <n> on the next screenshot (a trailing * matches "
        "a prefix); fails unless exactly one widget reads it",
    ),
    Verb(
        "record",
        3,
        3,
        "record <name> <seconds> <fps> — a burst of main-window frames, "
        "<name>-0001.png onward, with a manifest; 0.5 to 20 s at 1 to 15 fps, "
        "and a lost frame fails the step",
    ),
    # --- Dialogs -------------------------------------------------------------
    Verb(
        "open",
        1,
        1,
        "open <settings|dependencies|about|diagnostics|guide|getting-started|"
        "setup|drive> — open a dialog",
    ),
    Verb("ok", 0, 0, "ok — accept the dialog on top"),
    Verb("cancel", 0, 0, "cancel — dismiss the dialog on top"),
    # `ok` and `cancel` answer whatever is on top RIGHT NOW, and fail if nothing
    # is. That is the wrong shape for a dialog raised by an action the script just
    # took: a rip start is *requested* on the GUI thread and the confirmation
    # appears a beat later, so `rip` followed by `ok` is a race — the same
    # "asserting it was REQUESTED, not that it HAPPENED" defect that cost eight
    # steps in v0.6.17, arriving through a different door.
    #
    # It bit for real on 2026-08-20: section E of the cancel-path rig script ripped
    # the same disc twice, the second `rip` raised "Album already ripped", and
    # `wait-for-rip` failed with *"no rip is running"* — then advised adding `ok`,
    # which would have raced. Two of that run's two failures came from it (the
    # second was `rig-check` examining the cancelled rip because no second rip ever
    # produced one).
    #
    # So this verb WAITS, and it NAMES WHAT IT IS ANSWERING. A bare accept in an
    # unattended run will happily click OK on a dialog nobody predicted — a crash
    # report, a "disc has changed", an overwrite prompt — and an unattended script
    # has no operator to notice. Requiring the title makes the step a check as well
    # as an action: it asserts *which* question it answered, so a different dialog
    # is a loud failure instead of a silent yes.
    #
    # Title last so it can be a bare multi-word substring with no quoting, the same
    # shape `album` already uses. Case-insensitive substring, like `expect-dialog`.
    #
    # `click=` exists because `ok` cannot answer a THREE-button dialog at all, and
    # fails at it *silently*. `accept()` on a QMessageBox built with `addButton`
    # leaves `clickedButton()` as None, so a caller shaped like
    # `_confirm_known_overwrite` — `if clicked is replace: … if clicked is new: …
    # return None  # Cancel` — falls straight through to the CANCEL branch. So
    # `answer-dialog ok … Album already ripped` would have CANCELLED the rip while
    # the transcript recorded "accepted". Found 2026-08-21 while writing the rig
    # script that would have depended on it, by reading that fall-through instead of
    # assuming it. A substring rather than the whole label because `script.parse`
    # splits args on whitespace with no quoting, so "Rip to a new folder" cannot be
    # one argument — `click=new` can.
    Verb(
        "answer-dialog",
        3,
        None,
        "answer-dialog <ok|cancel|click=<label-substring>> <seconds> "
        "<title-substring> — wait up to <seconds> for a dialog whose title "
        "contains <title-substring>, then accept it, dismiss it, or click the "
        "one button whose label contains <label-substring>; fails if a different "
        "dialog is up at the deadline, or if the named button is absent, "
        "ambiguous or disabled",
    ),
    Verb(
        "expect-dialog",
        1,
        1,
        "expect-dialog <title-or-none> — assert which dialog is on screen",
    ),
    # --- Settings ------------------------------------------------------------
    # Keyed on the **config.toml field name**, not the dialog's row label. A row
    # label is display text — translated, re-worded, re-ordered — so a script keyed
    # on it breaks for reasons unrelated to the setting. The field name is the same
    # identifier the TOML file, the validator's error messages and a bug report all
    # use. Every `set` is checked by the real validator before it is applied, so a
    # script can never persist a value the Settings dialog would have refused.
    Verb(
        "set",
        2,
        None,
        "set <config-field> <value> — change a setting (validated, then saved); "
        "booleans take on/off",
        takes_paths=True,
    ),
    Verb(
        "expect",
        2,
        None,
        "expect <config-field> <value> — assert a setting equals a value",
    ),
    Verb(
        "expect-contains",
        2,
        None,
        "expect-contains <config-field> <text> — assert a setting contains text",
    ),
    # The review of 2026-11-03, C9: Settings OK is a step, and it must be able to
    # fail. `control_verbs.py`.
    Verb(
        "expect-config-saved",
        0,
        1,
        "expect-config-saved [seconds] — the settings file on disk holds every "
        "running setting, read back without repairing it; with <seconds>, it was "
        "also written within that many seconds (up to 600)",
    ),
    # --- Disc and rip --------------------------------------------------------
    Verb(
        "rescan",
        0,
        0,
        "rescan — re-read the disc in the drive, and wait (up to 660 s) until the "
        "read has identified it or its own release picker is open",
    ),
    Verb(
        "settle-scan",
        0,
        0,
        "settle-scan — wait (up to 660 s) for the disc scan the app started by "
        "itself, and close what it asked with Cancel (a later `rescan` asks again)",
    ),
    Verb(
        # An MBID rather than a row number is the documented form because
        # MusicBrainz ordering is not stable: `pick-release 2` would silently
        # mean a different release next month, and a rip tagged from the wrong
        # release is an error that survives into the archive.
        "pick-release",
        1,
        None,
        "pick-release <mbid|prefix|N|started> [or <mbid|prefix|N>]… [seconds] — "
        "answer the MusicBrainz release "
        "picker when a disc has more than one candidate, so an unattended run "
        "does not stop at a modal. Each `or` alternative is tried in turn; "
        "`started` is the release start-disc read (the disc the run started "
        "with), or else the first release this run picked. Passes without "
        "choosing only if no picker "
        "appears AND tracks are loaded (the disc was unambiguous). Never answers "
        "a picker an older, superseded scan left open",
    ),
    Verb(
        "album",
        1,
        None,
        "album <title> — set the album title, so repeat rips land in separate folders",
    ),
    Verb(
        "album-artist",
        1,
        None,
        "album-artist <name> — set the album artist for this rip",
    ),
    Verb(
        "select-tracks",
        1,
        1,
        "select-tracks <all|none|1,3,5-7> — choose which tracks the rip covers "
        "(this is cyanrip's -l)",
    ),
    Verb(
        "rip",
        0,
        0,
        "rip — start the rip (needs an identified disc); a disc scan, or an earlier "
        "stop, that is still running is waited for first",
    ),
    Verb(
        "wait-for-rip",
        1,
        2,
        "wait-for-rip <seconds> [overnight] — wait for the rip to finish; "
        "<seconds> is what the script expects, and past it the wait goes on (the "
        "step says so) up to a 10-hour ceiling, which ends the run and cancels "
        "that rip. `overnight` raises that ceiling to 16 hours for this step "
        "alone (TASKS R356); no pre-built test asks for it since the damaged "
        "disc's re-read rips tracks 1 to 17 (TASKS R360)",
    ),
    Verb(
        "cancel-rip",
        0,
        0,
        "cancel-rip — cancel the rip this script's last `rip` step started. A run "
        "that ends early (`abort`, Stop, a `wait-for-rip` that runs out) cancels "
        "that rip too",
    ),
    Verb(
        "force-stop-rip",
        0,
        0,
        "force-stop-rip — on the rip this script's last `rip` step started: press "
        "Cancel, then the Force stop button that a cancel brings up. It kills the "
        "reader and opens the drive's tray; the step ends when the rip has, and "
        "fails if it has not within five minutes",
    ),
    Verb(
        "record-kept-tracks",
        0,
        0,
        "record-kept-tracks — after force-stop-rip: close the tray, wait for the "
        "disc, and say which of the tracks the log finished still hold the sound "
        "their log says, each file decoded and its checksum compared. Fails only "
        "where the installed build is the fork's `.42` or later, which promises to "
        "keep them, and one was lost; on an older build it is a measurement (info)",
    ),
    # TASKS R49 (2026-12-16): the window's Stop this track, pressed as a person
    # presses it; cyanrip `.39`'s `--stop-track-file` (the fork's round 46 lap 3
    # S4, their US-76). Bounded: it cancels the rip if the stop cannot be asked
    # for or cyanrip does not say it stopped in time (`stop_track_verbs.py`).
    Verb(
        "stop-track",
        0,
        1,
        "stop-track [seconds] — press Stop this track for the rip this script's "
        "last `rip` step started, then wait up to <seconds> (600 by default, at "
        "most 1800) for cyanrip to say what the stop did: the read it kept, or the "
        "track not read whole. BLOCKED, with the rip cancelled, on a ripper build "
        "without --stop-track-file; FAIL, with the rip cancelled, if cyanrip does "
        "not say it stopped in time",
    ),
    Verb(
        "expect-stopped-on-request",
        1,
        1,
        "expect-stopped-on-request <track> — the finished rip's own log, read from "
        "disk, says a stop on request ended that track's reads: not read whole, or "
        "its -Z re-reads stopped with a read kept (cyanrip .39; TASKS R49)",
    ),
    Verb(
        # IMPLEMENTED 2026-08-24. It sat here with `implemented=False` and a
        # written reason — "there is no single 'status line' widget to assert
        # against ... so it would have to pick one surface and silently mean only
        # that" — and the reason was answerable rather than fatal: pick the
        # surface and SAY WHICH, in the help text and in every failure message.
        # That is what the rest of this codebase does with a measurement.
        #
        # What forced it: the full-acceptance rig script used the verb, because it
        # is published in `docs/script-language.md` as part of the language, and
        # got an ERROR back (2026-08-23, transcript L179). A row kept as "a marker
        # that the gap is known" is indistinguishable, from a script author's
        # side, from a capability — `CLAUDE.md`'s "capabilities we advertise but
        # do not deliver". Implement or remove; there is no third state.
        #
        # The surface is `RipProgress.current_status()` — the label under the
        # Overall bar, the one that reads "Idle.", "… · Rip cancelled by user.
        # Partial files may remain." or "… · Done — all 2 tracks ripped cleanly".
        # It is already the public accessor the desktop notification reads, so the
        # verb and the notification cannot disagree about what the status IS.
        "expect-status",
        1,
        None,
        "expect-status <text> — assert the rip status line (the one under the "
        "Overall progress bar) contains text, case-insensitively",
    ),
    Verb(
        "wait-for-status",
        2,
        None,
        "wait-for-status <seconds> <text> — wait (up to 3 hours) until the rip "
        "status line contains text, case-insensitively, to act at a phase of a rip; "
        "fails if the rip it watched ends first",
    ),
    Verb(
        "expect-no-rip",
        0,
        0,
        "expect-no-rip — assert no rip is running: the answer before this step "
        "(an overwrite prompt's Cancel) started nothing",
    ),
    Verb(
        # `expect-rip-complete` — assert the rip FINISHED, from the ripper's own
        # log rather than from a label on screen.
        #
        # **This verb exists because `expect-status Done` was the wrong
        # assertion, and it cost an ARCHIVAL section on 2026-09-03.** §N's rip
        # ran to the end, wrote all 14 tracks, reported `Ripping errors: 0` and
        # an intact completion footer -- and the step failed, because the status
        # line read *"Read stability: tracks 3, 4, 5 still didn't read
        # identically even after an automatic re-rip"* and does not contain the
        # word "Done".
        #
        # The product is RIGHT. `ui/rip_progress.py` deliberately overwrites the
        # completion line with the stability summary, because a 2026-07-28 audit
        # found the unattended user -- the notification's entire audience --
        # being told "all tracks ripped cleanly" while the window said a track
        # never read reproducibly. Two facts, one slot, and the more alarming
        # one wins on purpose.
        #
        # So `expect-status Done` conflates *finished* with *finished clean*,
        # and on any disc with a track that will not converge it can only ever
        # report the second. The fix is not to loosen it -- a loosened assertion
        # with a confident comment is worse than no assertion -- it is to assert
        # the right proposition against the right witness: the parsed rip log,
        # which is the provenance record, not a widget.
        #
        # Tri-state, like every provenance answer here: a log with no completion
        # footer reports NOT DETERMINED and FAILS. Read instability is reported
        # in the detail and is deliberately NOT a failure of this verb -- it is
        # a fact about the disc, which `rig-check`'s paranoia row and the
        # EAC-compatible log both already carry.
        "expect-rip-complete",
        0,
        0,
        "expect-rip-complete — assert the last rip FINISHED, read from the "
        "ripper's own log (completion footer, track tally, no truncation) rather "
        "than from the status line; read instability is reported, not graded",
    ),
    Verb(
        # `expect-log-well-formed` — assert the RECORD is intact, whatever the
        # rip's verdict was.
        #
        # **A third proposition, and section I had neither of the other two.**
        # §I is ARCHIVAL for *"the log's completion footer"* -- it exists because
        # a cancel once destroyed it (round 14 lap 10) -- and its only graded step
        # was `expect-status cancelled`, a substring match on a widget label. That
        # is the same class of defect as the `expect-status Done` above, in the
        # one section whose entire subject is whether the record survived.
        #
        # **And the obvious fix is wrong.** Measured from the 2026-09-03 bundle,
        # the cancelled rip's log reads `completed=True, 3 of 14,
        # interrupted_at=None`: cyanrip signs off a cancelled rip with a
        # *completed* footer. So `expect-rip-complete` would PASS on it and say
        # nothing about §I's claim, and an inverse "expect-interrupted" would FAIL
        # on real data. Neither states the proposition.
        #
        # The proposition is: **the record is well-formed, with EITHER verdict.**
        # Footer present (tri-state -- absent is NOT DETERMINED and never a pass),
        # not truncated, and the FUN512 signature present and the right shape. The
        # signature is the load-bearing one: cyanrip writes it at the end of its
        # normal path, which a first SIGTERM still reaches once the read in hand
        # returns (its `atexit` only unlocks the tray: cyanrip@6366c078:
        # src/cyanrip_main.c:291 and :6083), so a rip killed hard, or sent a
        # second signal inside a read (TASKS R357), leaves an unattested log,
        # which is exactly the failure §I is named for.
        #
        # Self-consistency rather than a fixed expectation: an incomplete last
        # track block is graded ONLY when the footer claims the rip completed, in
        # which case the record contradicts itself. After a cancel it is expected
        # and is reported, not graded.
        "expect-log-well-formed",
        0,
        0,
        "expect-log-well-formed — assert the ripper's log is an intact, attested "
        "record (completion footer present with EITHER verdict, not truncated, "
        "FUN512 signature well-formed); use where a rip was cancelled and "
        "`expect-rip-complete` cannot state the claim",
    ),
    Verb(
        # `expect-derived-output` — assert the file the user actually asked for
        # EXISTS.
        #
        # **Written 2026-09-15, because sections K1 and K2 could not fail.** Both
        # are graded ARCHIVAL — K1's stated reason is *"when a user selects MP3 the
        # MP3 IS their library entry"* — and between them they asserted: the
        # setting round-trips (`set`/`expect`), the rip finished
        # (`expect-rip-complete`), and `rig-check`. Not one of those can see a
        # derived file.
        #
        # `expect-rip-complete` reads **cyanrip's own log**, and cyanrip is always
        # invoked `-o flac`: FLAC is the archival master and every other format is
        # derived from it afterwards by our transcode adapter (Critical rule #4),
        # which that log knows nothing about. So the witness is byte-for-byte the
        # same whether the transcode ran or never happened. `rig_check.py` contains
        # zero mentions of mp3, wavpack, or any derived format.
        #
        # On the 2026-09-15 acceptance run both sections passed and **no `.mp3`
        # and no `.wv` file was written** — the transcodes were dropped ~3 seconds
        # after each rip by the next Start. Two ARCHIVAL sections, green, over
        # their own subject missing. The bar the maintainer set is *zero failures
        # in the ARCHIVAL sections*, and that presupposes the sections can fail.
        #
        # **The format is an ARGUMENT, not read back from the setting.** Reading
        # `config.output_format` would check the setting against itself — which is
        # what K1 was already doing one line up, and is the vacuity this verb
        # exists to end. The script states the claim; the folder answers it.
        #
        # Floors, so it cannot pass by finding nothing: the album folder must be
        # readable, it must hold at least one FLAC master, and the derived count
        # must EQUAL the master count. "Some" is not a floor — a transcode that
        # writes one file of fourteen is the partial failure the count is for.
        "expect-derived-output",
        1,
        2,
        "expect-derived-output <mp3|wavpack|wav> [seconds] — assert the derived "
        "files the chosen output format calls for exist beside the FLAC masters, "
        "one per master, and that the report's derived-file verification ran. "
        "Waits (default 600s) because the transcode runs after "
        "`wait-for-rip` returns; the format is named here rather than read from "
        "Settings, so the step cannot check a setting against itself",
    ),
    Verb(
        # `expect-verification` — assert the post-rip checks the section switched
        # on actually PRODUCED A RESULT.
        #
        # **Written 2026-09-22, because section F could not fail over its own
        # subject.** F is graded ARCHIVAL, is titled *"the main event: full-disc
        # rip, all tracks, every post-rip check on"*, and switches on
        # `ctdb_verify_after_rip` and `verify_flac_after_rip`. It then asserts
        # that those settings round-tripped — a setting checked against itself,
        # which is the vacuity K4 was demoted for — and never asks whether the
        # checks ran. On the 2026-09-22 run they did not: section G takes 0.7s
        # and section H starts a rip, so CTDB over 14 tracks had about one
        # second, and F's record reads `ctdb: null` with
        # `gates.ctdb: "superseded"`. Three of the eight rips were like that and
        # the run still reported 247 of 247.
        #
        # The sections that survived did so BY ACCIDENT: `expect-derived-output`
        # waits, so K1-K3 got 8.0s, 4.4s and 3.6s of grace that nothing promised
        # them. `docs/testing.md` half-spotted this in K3's own severity row —
        # *"only because nothing started after it for six minutes"* — and never
        # generalised it to the gates.
        #
        # **It delegates rather than restating.** The product already computes
        # the two ways a gate can fail to produce a result and files them as
        # `verification_superseded` / `verification_result_missing` in the
        # report's `issues`; this reads those codes. A second copy of that
        # predicate here is a second thing to drift, and the backstop's whole
        # design point is that it needs no cooperation from whatever dropped the
        # work.
        #
        # **It WAITS**, for the same reason `expect-derived-output` does: the
        # post-rip chain runs after `wait-for-rip` returns, so looking once would
        # assert the work was *requested*.
        #
        # Floor, so it cannot pass by finding nothing: at least one gate must
        # say its check ran (`verification_gates.gate_claims_ran`). A rip with every check disabled would otherwise satisfy
        # "no gate failed to produce a result" by having no gates.
        "expect-verification",
        0,
        1,
        "expect-verification [seconds] — assert this rip's post-rip checks (CTDB, "
        "FLAC integrity, derived-format) finished and left a result, "
        "rather than being dropped when the next rip started. Waits (default 600s) "
        "because the checks run after `wait-for-rip` returns; at least one gate "
        "must have run, so the step cannot pass over a rip that checked nothing, "
        "and a check that ran and failed, or a derived one that did not run, FAILs",
    ),
    # --- Grading what the rip LEFT (2026-09-30) -------------------------------
    # Every rip leaves a report, a ripper's log, an EAC-style log, a cue sheet and
    # FLAC files, and until these verbs no step read any of them past "the rip
    # finished and its checks left a result". The graders are pure and delegate
    # to the product's own predicates (`uiscript/artifact_grading.py`); the
    # handlers wait for the record to settle (`uiscript/artifact_verbs.py`).
    Verb(
        "expect-album-audit",
        0,
        None,
        "expect-album-audit [check…] — re-run the rip's own self-audit against the "
        "files on disk: every check (or only those named) must run, raise no "
        "warning and reach ok — among them cyanrip's -Y verdict on its own log, "
        "the cue sheet, the EAC log's checksum and CRCs, and the audio files. Two "
        "warnings are expected rather than failed: the build under test saying it "
        "is an unreleased build, when the report shows it is that build; and a "
        "ripping-error tally that is the completion check's only finding and that "
        "the record places entirely on first reads replaced by a read AccurateRip "
        "verified",
    ),
    Verb(
        "expect-accuraterip",
        0,
        0,
        "expect-accuraterip — every ripped track has an AccurateRip answer "
        "(accurate, one frame, mismatch or not in the database all count; no "
        "lookup does not), and the report agrees with the log on disk",
    ),
    Verb(
        "expect-ctdb",
        1,
        1,
        "expect-ctdb <whole|partial> — CTDB reached the verdict this rip calls for: "
        "compared for a whole disc (a match CTDB outvotes fails), declined if partial",
    ),
    # --- CTDB submission, built and never sent (TASKS R43's acceptance) -------
    # The dry run builds the exact POST a sender would make and writes it into
    # the run's folder; the check compares it with CTDB's stored entry, read-only.
    # Neither can send: the dry run never calls the sender, whose gate is shut.
    Verb(
        "ctdb-submission-dry-run",
        1,
        1,
        "ctdb-submission-dry-run <eligible|refused|compare> — build the CTDB "
        "submission this rip would send, write it to the run's folder, and never "
        "send it; eligible: the rip qualifies and it was built; refused: the rule "
        "refuses the rip, and the reason is given; compare: built whether or not "
        "the rule would send it, for expect-ctdb-submission, saying which",
    ),
    Verb(
        "expect-ctdb-submission",
        1,
        1,
        "expect-ctdb-submission <entry> — the last dry run equals what CTDB holds "
        "for that entry, read-only: TOC, CRCs, syndrome, parity, and the whole "
        "recovery record byte for byte",
    ),
    Verb(
        "expect-read-offset",
        0,
        0,
        "expect-read-offset — the read offset the rip applied is right: the "
        "AccurateRip drive list agrees, or AccurateRip confirmed it on this disc, "
        "and the -s we sent is what the log applied (not determined never passes)",
    ),
    Verb(
        "expect-track-records",
        0,
        0,
        "expect-track-records — every track of the last rip says how it was "
        "verified, in the report and the EAC-layout log; fails on Accurately ripped "
        "for a track repaired from CTDB, or any OK over reads that disagree; and "
        "each repaired track must be verified by AccurateRip v2 (not determined "
        "is blocked)",
    ),
    Verb(
        "expect-derived-files",
        1,
        2,
        "expect-derived-files <mp3|wavpack|wav> [quality] — open each derived file: "
        "its master's length, its tags and cover (MP3, WavPack), and the encoder "
        "and MP3 -q:a that ran, from the report; MP3 names the quality the script set",
    ),
    Verb(
        "expect-tags",
        0,
        0,
        "expect-tags — every ripped FLAC's album, album artist, title, artist and "
        "track number are exactly what the track table held when the rip started, "
        "read from the file",
    ),
    # TASKS R524: no rip of a run used any but the shipped naming pattern.
    Verb(
        "expect-file-names",
        0,
        0,
        "expect-file-names — every ripped FLAC is in the folders, and has the name, "
        "that the preview in Settings promises for this rip's tags and the naming "
        "pattern in force. Not for a rip to a new numbered folder, whose pattern "
        "differs; blocked where a tag the pattern uses is empty",
    ),
    Verb(
        "expect-cover-art",
        0,
        0,
        "expect-cover-art — the FLACs hold the cover art the cover_art setting "
        "asks for (embedded in every one, or none), matching the report's count",
    ),
    Verb(
        "track-title",
        2,
        None,
        "track-title <n> <title…> — set track n's title as a typed edit would "
        "(refused while a rip runs)",
    ),
    # --- Permutations: settings no other rip uses (section J2, 2026-10-05) ----
    # A library move, no `-r`, no `-Z`. `set-library-scratch` exists because the
    # library folder must be absolute and the run's rips folder is known only at
    # run time; the two graders read what the rip DID (`permutation_verbs.py`).
    Verb(
        "set-library-scratch",
        0,
        0,
        "set-library-scratch — point library_dir at a scratch folder inside the "
        "rips folder (the output directory), so a finished rip is filed there and "
        'never in your library; `set library_dir ""` turns the move off again',
    ),
    Verb(
        "expect-library-move",
        0,
        0,
        "expect-library-move — the last rip's album folder was filed in the "
        "library folder, with its log and report, and nothing left behind; waits "
        "(600s), because a rip is filed only after its post-rip checks finish",
    ),
    Verb(
        "expect-rip-argv",
        2,
        2,
        "expect-rip-argv <with|without> <flag> — the last rip's whole-disc pass "
        "sent this cyanrip flag, or left it out, read from the argv as spawned",
    ),
    # The one grader that reads a whole RUN rather than one rip (TASKS R10,
    # `pregap_verbs.py`): the fork found a pregap one rip of a disc omitted and
    # another listed, and nothing of ours compared two rips of one disc.
    Verb(
        "expect-pregaps-agree",
        0,
        0,
        "expect-pregaps-agree — every rip of one disc in this run lists the same "
        "pregaps (cyanrip's Gaps: block), naming each track that differs; info "
        "either way, blocked when fewer than two logs of one disc could be compared",
    ),
    # The rig verbs (`probe_verbs.py`), from round 30. `expect-newest-pair` is
    # D3, agreed with the fork and ruled by our operator (option A): a run tests
    # only the newest pair. The other two are the fork's round 30 lap 3 S24:
    # cyanrip's own offset finder against this drive's known offset, and
    # `cd-paranoia -A` beside cyanrip's cache probe so each run measures the
    # cache both ways.
    Verb(
        "expect-newest-pair",
        0,
        0,
        "expect-newest-pair — the build this app reviews is the fork's newest "
        "release and this app is our newest release; a pair that cannot be shown "
        "newest fails too (D3; `expect-ripper-under-test` checks the installed "
        "ripper is that build)",
    ),
    Verb(
        "expect-found-offset",
        0,
        0,
        "expect-found-offset — the previous `cyanrip -f` found the offset "
        "set-drive-offset set for this drive",
    ),
    Verb(
        "cache-probe",
        0,
        0,
        "cache-probe — run cd-paranoia -A on the selected drive and record what "
        "it measures (info; its output is saved beside the transcript)",
    ),
    Verb(
        "speed-check",
        0,
        0,
        "speed-check — run Set up drive's reading-speed check on the selected drive: "
        "a few short timed reads at its own speed and at 4x, and whether it read "
        "slower when asked (info, up to about two minutes; writes no music and saves "
        "nothing with the drive)",
    ),
    Verb(
        # `expect-secure-rerip` — grade what section N only ever REPORTED.
        #
        # §N is ARCHIVAL and its stated pass criterion is `rig-check`'s paranoia
        # row reading *"secure re-read genuinely exercised: YES"*. That row is
        # `INFO`. **Nothing graded it**, so a rip in which `-Z` did precisely
        # nothing passed the section whose entire subject is that `-Z` worked
        # (found 2026-09-05).
        #
        # It delegates to `parsers.rip_log.secure_rerip_tracks_scoped`, the same
        # predicate the `rig-check` row renders from. Re-deriving the answer here
        # from `rip_count` or `secure_rerip_converged` would be a second key for
        # one question, which is how two surfaces disagree with both tests green.
        "expect-secure-rerip",
        0,
        0,
        "expect-secure-rerip — assert the secure re-read actually RAN on this "
        "rip (at least one track block carries cyanrip's Scope: line), the "
        "graded form of rig-check's 'genuinely exercised' row",
    ),
    Verb(
        # `expect-identified` — assert the disc was IDENTIFIED, not merely
        # counted.
        #
        # §E's gate was `expect-tracks 2+`, and a disc MusicBrainz cannot identify
        # still fills the table: `track_table.set_placeholder_tracks` writes
        # "Track 01".."Track NN" with "Unknown Artist", mirroring the tags an
        # unknown-album rip writes. So the count passed, `abort-if-failed` did not
        # fire, and every rip after §E would have been evidence about a release
        # nobody chose. The section's own comment says "if this fails, nothing
        # after it can mean anything" -- which was true and unenforced.
        #
        # Keyed on `_current_release_id`, the MusicBrainz MBID, because that is
        # the AUTHORITATIVE signal: it is set from `detail.summary.mbid` when a
        # release is chosen and cleared to "" on every placeholder path. Sniffing
        # titles for "Track 01" would be a heuristic over a fact, and would also
        # libel a real album genuinely titled "Unknown Album".
        "expect-identified",
        0,
        0,
        "expect-identified — assert the disc was identified against MusicBrainz "
        "(a well-formed release MBID is held), not merely that the track table "
        "has rows, which placeholder rows also satisfy",
    ),
    # The UNKNOWN-DISC path (C4 (b), KDD-41): the mirror of `expect-identified`,
    # and the rip's own record of the path, for `unknowndiscacceptance.txt`
    # (`unknown_disc_verbs.py`). The full script stops before this path on purpose.
    Verb(
        "expect-unidentified",
        0,
        0,
        "expect-unidentified — assert the disc was NOT identified and will rip as "
        "an unknown album: no release id, placeholder rows loaded, the 'Rip as "
        "unknown album' confirmation accepted, Picard not set to launch",
    ),
    Verb(
        "expect-unknown-record",
        0,
        0,
        "expect-unknown-record — the last rip's report records an unknown-album "
        "rip with no release id and no failed tagging pass (waits for it to settle)",
    ),
    Verb(
        # `expect-refused` — the ONLY way a script can assert that validation
        # WORKED. `set` reports FAIL when the pure validator refuses a value, and
        # a refusal is the correct outcome for a bad input — so a script exercising
        # the validation subsystem could not tell "the guard fired" from "the run
        # broke", and the acceptance suite therefore tested none of it.
        #
        # `CLAUDE.md` makes input validation institutional and says the pure
        # validator is the source of truth that tests assert against. This is that
        # assertion, reachable from the surface this project writes its tests in
        # rather than from a bespoke flag — the maintainer's 2026-08-11 directive.
        #
        # It asserts BOTH halves, because only the pair is a check: the validator
        # refused, AND the stored value is unchanged. A guard that reports a
        # refusal and writes the value anyway is the worse defect of the two and a
        # refusal-only assertion cannot see it.
        "expect-refused",
        2,
        None,
        "expect-refused <setting> <value> — assert the validator REFUSES this "
        "value and leaves the setting unchanged (the pass condition is a refusal)",
    ),
    # The DRIVE's read offset, not a number typed into the script. The acceptance
    # script said `set read_offset 667` — right for one drive on one rig, and wrong
    # on every other machine, where it would have ripped the whole run at the
    # wrong offset with every AccurateRip check failing for our reason, not the
    # disc's. `(offset)` in a `cyanrip` line expands to the same value.
    # A setting the run deliberately does NOT set, recorded as a decision. The
    # acceptance baseline names every user setting as either `set` or `keep`, so a
    # setting added tomorrow cannot quietly ride along with whatever value the
    # operator happened to have; `tests/test_rig_scripts.py` enforces it.
    Verb(
        "keep",
        1,
        1,
        "keep <config-field> — leave this setting as it is for the run, on purpose, "
        "and record its value (the baseline sets or keeps every setting)",
    ),
    # TASKS R189: a probe that may change a setting checks it put it back, against
    # the value it found, never against a value typed into the script. The
    # over-read probe's last step read `expect force_overread off` and failed the
    # probe on the owner's own setting, which was on before the run started.
    Verb(
        "expect-kept",
        1,
        1,
        "expect-kept <config-field> — assert the setting still has the value the "
        "last `keep` of it recorded (fails when it changed; an error with no keep)",
    ),
    Verb(
        "set-drive-offset",
        0,
        0,
        "set-drive-offset — set the read offset for the drive in THIS machine: the "
        "one it is already set to, or else the AccurateRip drive list's (fails if "
        "neither is known)",
    ),
    Verb(
        "expect-drive-offset",
        0,
        1,
        "expect-drive-offset [<offset>] — assert the selected drive's read offset "
        "is still the one set-drive-offset set, with the override on; with "
        "<offset>, also that it is that number (a script written for one drive)",
    ),
    # The offset-override-OFF path (C4, KDD-41): a drive the AccurateRip list
    # does not carry must be refused at Start. On a listed drive the app would
    # apply the list's offset and rip instead, so the step records `unreachable`
    # there and changes nothing (`offset_verbs.py`).
    Verb(
        "expect-offset-refusal",
        0,
        0,
        "expect-offset-refusal — turn the read-offset override off and press "
        "Start: a drive the AccurateRip list does not carry must be refused "
        "('Set up your drive first') with no rip; the wizard is declined and the "
        "override put back. On a listed drive the app would apply the list's "
        "offset and rip, so the step records unreachable and changes nothing",
    ),
    Verb(
        # `expect-ripper-under-test` — the acceptance run's own subject, named
        # ONCE, in code, rather than copied into a committed text file.
        #
        # **Built because the copy went stale three times in two days.** The
        # acceptance script asserted `expect-cyanrip platterpus-fork-g796df32`;
        # the cyanrip fork then published `f2c0506` and `d9c058c` on the beta
        # channel our own in-app installer resolves. Each time, an operator who
        # followed our instructions installed the build we sent them to and was
        # told by our script it was the wrong one — in section A, four seconds in,
        # before any evidence existed.
        #
        # The fork proposed the fix in their round-14 lap 4 §C and it is right:
        # *"a hardcoded build tag in a committed script is a second copy of a fact
        # that lives in release-manifest.json. Two places holding one fact, and
        # only one of them has a checker."* This verb reads
        # `fork_source.PIN_UNDER_REVIEW`, which `tests/test_handshake_pin_under_
        # review.py` derives from the newest inbound lap or a newer filed release
        # manifest — *newest published record -> constant -> assertion*, one key,
        # and a pin move fails in CI in milliseconds, not on a rig two hours in.
        #
        # No arguments on purpose: a parameter would reintroduce the second copy.
        "expect-ripper-under-test",
        0,
        0,
        # The help text says "the handshake record names", NOT "the open round is
        # reviewing". Between rounds there is no open round — the pin the record
        # names is then the approved build — and the old wording made
        # this page state something false for exactly the period in which an
        # operator is most likely to be reading it. The failing step itself prints
        # the derived sentence (`fork_source.pin_under_review_role`).
        "expect-ripper-under-test — assert the installed cyanrip is the build "
        "the handshake record names: the build under test while a round is "
        "open, and the approved build between rounds (run a "
        "`cyanrip --version` first)",
    ),
    Verb(
        # `expect-ripper-bounds-overread` — the one precondition of
        # `overreadprobe.txt`, which sends `-O`. Builds before the fork's `.24`
        # read outside the disc through paranoia and hung the rig's drive for
        # about 23 minutes, so the script must stop before the read unless the
        # installed build is one whose source bounds it. Which builds those are
        # is `fork_source.BUILD_TAGS_BOUNDING_OVERREAD`, each read from its own
        # source; the script used to name `.24`'s tag, a second copy of that fact
        # that stopped the probe on every later build (TASKS R24, 2026-11-16).
        # No arguments, for `expect-ripper-under-test`'s reason.
        "expect-ripper-bounds-overread",
        0,
        0,
        "expect-ripper-bounds-overread — assert the installed cyanrip bounds -O "
        "(reads each frame outside the disc once and says so in a `Beyond disc:` "
        "line): fails on a build known not to, and is not determined (an error) "
        "on one Platterpus cannot place (run a `cyanrip --version` first)",
    ),
    Verb(
        # `probe-ripper-wrapper` — the fork's round-15 §2 three commands, as a
        # verb rather than as three lines an operator pastes into a terminal.
        #
        # A VERB, not a flag, and `CLAUDE.md` is explicit about which is the
        # default: *"the entire point of adding the ability to run scripts is for
        # this. you dont need to build special arguements unless absolutely
        # needed."* The one thing that had to be true for a flag — that no GUI
        # exists at that point — is false here; the acceptance session is exactly
        # where this answer is wanted, because it lands in the single file the
        # operator uploads. The `--doctor` row is the *second* thin caller of the
        # same `ripper_wrapper_probe.probe()`, never a second implementation.
        #
        # NEVER FAILS THE RUN. A hanging wrapper does not stop the app ripping
        # (the app pipes its I/O), so a FAIL here would abort a six-hour pass over
        # something that does not affect a single rip. It records what it found and
        # moves on; the verdict is read out of the transcript.
        "probe-ripper-wrapper",
        0,
        0,
        "probe-ripper-wrapper — time the host-exported ripper wrapper, the "
        "container entry and the in-container binary to find which one fails to "
        "exit. Records the verdict; never fails the run",
    ),
    Verb(
        "expect-tracks",
        1,
        1,
        "expect-tracks <count|count+> — assert how many track rows are loaded; "
        "a trailing '+' means 'at least this many', which is what a script that "
        "must work on any disc actually wants",
    ),
    # --- What this launch logged (`applog_verbs.py`, 2026-10-06) --------------
    # For TASKS rows only a drive run settles (TASKS "Fold the hardware-only
    # checks into the closing run"): both gather, as INFO, and never fail a run.
    # The owner, 2026-11-25: the Full acceptance run reports on the installation too
    # (shortcuts, exported tools, the drive's saved facts, tracebacks, the
    # diagnostics). `uiscript/health_verbs.py`.
    # The drive's own read-speed cap, and where it changes (TASKS R255, the owner's
    # word of 2026-12-01). `uiscript/drive_speed_verbs.py`.
    Verb(
        "expect-drive-free",
        0,
        1,
        "expect-drive-free [seconds] — nothing holds the drive (fuser), waiting "
        "up to seconds (default 20) for a reader finishing its read; info if "
        "not determined",
    ),
    Verb(
        "record-kernel-log",
        1,
        1,
        "record-kernel-log <label> — this boot's kernel messages about the "
        "drive since the run began (journalctl), into the run folder (info)",
    ),
    # TASKS R342, the fork's HW-30: what `--measure-accurate-stream` found.
    Verb(
        "record-accurate-stream",
        1,
        1,
        "record-accurate-stream <label> — the `Accurate stream measured:` line the "
        "`cyanrip` step before printed (`.38`'s --measure-accurate-stream: one span "
        "read five times from different starts), read and recorded (info); fails "
        "only when that step was sent the flag and printed no such line",
    ),
    # The fork's K2 (our round 45 lap 2 S20): the damaged disc's C2 pointers.
    Verb(
        "compare-c2-positions",
        0,
        0,
        "compare-c2-positions — the diagnostics record the `cyanrip` step before wrote, "
        "read off the GUI thread: per track, the reads whose C2 pointers flagged a "
        "byte, how many of paranoia's error positions fall inside them, the reads "
        "refused C2, and the failed reads (info, a measurement); fails only when "
        "that step was sent --read-c2 and its record, read, has no track with C2 "
        "pointers",
    ),
    # The fork's round 49 lap 1 S60 (TASKS R530): one damaged track ripped twice.
    Verb(
        "compare-rips",
        2,
        2,
        "compare-rips <folder> <folder> — the tracks that two `cyanrip … -D <folder>` "
        "steps of this run both wrote, each file decoded and the two compared one CD "
        "frame at a time: how many frames differ, which, and how many are silence in "
        "one rip only, beside each log's `Filled in:` numbers (info, a measurement: "
        "two rips that agree are two reads that agree, never proof that they are "
        "right). BLOCKED where a rip left no log, or no file that decodes",
    ),
    # The fork's Q (our round 45 lap 2 S23): a second reader beside a rip.
    Verb(
        "cyanrip-alongside",
        1,
        None,
        "cyanrip-alongside <args…> — while a rip this script started reads, run one "
        "probe-only `cyanrip … -I` line on the drive anyway, through the `cyanrip` "
        "verb's own checks, recording how the second reader fares (the `cyanrip` "
        "verb refuses this; here it is the measurement). Errors with no rip "
        "reading or without `-I`; a kill at its limit never frees the rip's drive",
    ),
    # The fork's O (our round 45 lap 2 S24): a folder judged by its files' hashes.
    Verb(
        "record-folder-files",
        2,
        2,
        "record-folder-files <label> <folder> — keep every file under <folder> "
        "(inside the rips folder, where the `cyanrip` verb runs): its SHA-256, size "
        "and modification time, read off the GUI thread (info)",
    ),
    Verb(
        "compare-folder-files",
        3,
        3,
        "compare-folder-files <before> <after> <same|replaced> — two "
        "record-folder-files labels: `same` passes when no file was added, removed "
        "or written; `replaced` when every file was written again (new content, or "
        "the same content with a new time); errors when <before> holds no file",
    ),
    # The fork's W (our round 45 lap 2 S21): the time on one bad spot.
    Verb(
        "record-read-stalls",
        1,
        1,
        "record-read-stalls <label> — the `read_stalls` block of the diagnostics record "
        "the `cyanrip` step before wrote (how many reads stalled past "
        "--stall-secs, and the longest by seconds, track and sector), read off "
        "the GUI thread and recorded (info)",
    ),
    Verb(
        "cycle-tray",
        0,
        2,
        "cycle-tray [times] [held-is-measured] — open and close the tray with the "
        "disc in and wait for the disc, 1 to 5 times (default 1); fails if the "
        "tray will not move, except that with held-is-measured a tray that will "
        "not open is recorded as a measurement (after a SIGKILLed --lock-tray rip)",
    ),
    # --- One run over more than one disc (TASKS R260) --------------------------
    # `uiscript/disc_swap.py` and `disc_swap_verbs.py`; the Full acceptance run's last
    # parts, the All discs census and the Damaged disc bundle.
    Verb(
        "eject-while-ripping",
        0,
        0,
        "eject-while-ripping — once, while a rip this script started reads with "
        "--lock-tray on a build that lists it, and only once that rip's own Tray "
        "lock: row says held (waited for up to 300 s): ask the tray to open "
        "(eject's CD-ROM request only), and say whether the tray moved and how the "
        "rip ended; a tray that opened is closed after it (info, never fails; "
        "a lock not held, or anything else, is 'not measured')",
    ),
    Verb(
        "press-eject-button",
        0,
        1,
        "press-eject-button [seconds] — under the same locked rip, once its Tray "
        "lock: row says held: ask the person, in the console, to press the drive's "
        "own eject button once within the time box (default 120, 10 to 600), then "
        "wait for the rip and say whether the tray moved, and what the rip's own "
        "record shows of the tray and the lock; a lock not held asks nobody, and "
        "nobody pressing is 'not measured' (info, never fails)",
    ),
    Verb(
        "ready-to-press",
        0,
        1,
        "ready-to-press [seconds] — before press-eject-in-search: ask the person, in "
        "the console, to come to the drive and say so within the time box (default "
        "180, 10 to 600); a build that would search an empty drive asks nobody "
        "(info, never fails)",
    ),
    Verb(
        "press-eject-in-search",
        0,
        0,
        "press-eject-in-search — where ready-to-press found somebody at the drive: "
        "run `cyanrip -N -d (device) -f` and, once it reads a track, show the words "
        "to press the drive's own eject button; it is recorded as any cyanrip step "
        "is. With nobody there no search runs, and it is 'not measured' (info)",
    ),
    Verb(
        "record-search-stopped",
        0,
        0,
        "record-search-stopped — how that search ended: on the disc going and exit "
        "74, as `.42` should; to its end, where nobody pressed ('not measured'); a "
        "tray found open is closed and its disc waited for. Fails only where cyanrip "
        "said the disc had gone and exited with anything else, or the search read on "
        "from an open drive until it was killed",
    ),
    Verb(
        "swap-disc",
        1,
        None,
        "swap-disc [minutes] [until-none | optional | back | again] <which disc, in "
        "words> "
        "— open the tray, "
        "say in the console which disc to put in, and wait (default 240 minutes, "
        "at most 1440) for the drive to read a disc other than the one taken out; "
        "fails when none comes, and every step to the next swap-disc is then "
        "prevented. With until-none (a census) it may instead end the census: the "
        "tray closed empty, a disc this run already read put back, or no new disc "
        "in time; the rest of its run-block is then not run. With optional it ends "
        "the same ways and the rest of its run-block (outside one, its section) is "
        "declined, not failed. A disc already read that ends either has its release "
        "picker or unknown-album offer closed with Cancel, said in the row. With "
        "back it asks for the disc the run began with, "
        "passes at once if that disc is in, and only that disc ends the wait. "
        "With again it asks, the same way, for the last disc a census counted in "
        "this run (the fork's A); with none counted, the rest of its section is "
        "declined",
    ),
    # TASKS R388 (the owner, 2026-12-19): the Full run asks for discs by what
    # they are, in any order; one disc fills every need it meets.
    Verb(
        "start-disc",
        0,
        0,
        "start-disc — after the disc is read and identified: record it as the "
        "disc the run started with, and pass when the run can start on it "
        "(MusicBrainz knows it, at least 5 tracks), saying whether it is one of "
        "this rig's own discs; fails otherwise. Its release is what "
        "`pick-release started` picks again",
    ),
    Verb(
        "next-disc",
        0,
        1,
        "next-disc [minutes] — the disc loop's ask: say in plain words what the "
        "run still wants, open the tray and take any disc this run has not read "
        "(default 240 minutes, at most 1440), then ready it to rip (a release "
        "picker answered with the release of the disc before it if offered, "
        "else its first row; the unknown-album offer accepted). The tray closed "
        "empty, a disc already read put back, or no new disc in time ends the "
        "loop: the rest of its run-block is not run and every optional need "
        "still open is declined, not failed; a disc put back has its picker "
        "answered with the release this run read for it (else Cancel) and its "
        "unknown-album offer closed with Cancel, said in the row. While it waits the console offers "
        "'This disc is damaged'",
    ),
    Verb(
        "classify-disc",
        1,
        1,
        "classify-disc <label> — after the loop's cyanrip -I probe: say which "
        "open needs the disc in the drive fills (one disc fills every need it "
        "meets), each fact with how it is known: measured, offered by you, "
        "recognised as this rig's own disc, or not determined (info)",
    ),
    Verb(
        "if-disc",
        2,
        None,
        "if-disc fills <need> | is <disc id>[,<disc id>] | not <disc id>[,<disc "
        "id>] [reason] — decline the rest of this section, not failed, unless the "
        "disc in the drive is the one it is for: the disc classify-disc gave "
        "<need> (unknown, cdr, damaged or set), one of these MusicBrainz disc "
        "IDs (a section written for this rig's own disc), or none of them",
    ),
    Verb(
        "disc-needs",
        0,
        0,
        "disc-needs — after the disc loop: every need, filled by which disc or "
        "declined and why, and which parts ran on each disc; a required need "
        "still open fails (info otherwise)",
    ),
    Verb(
        "expect-recordable-disc",
        0,
        0,
        "expect-recordable-disc — the last rip's report says the drive read a "
        "CD-R or CD-RW and carries its recordable_disc note (waits for it to "
        "settle)",
    ),
    Verb(
        "expect-disc-set",
        0,
        0,
        "expect-disc-set — after a set disc's rip: its FLAC's DISCNUMBER is its "
        "position in the release, its total the release's disc count, and it "
        "has an ALBUM tag; on the second disc of a pair, also that the two "
        "numbers differ and the album names agree (waits for the report)",
    ),
    Verb(
        "skip-rest-if-failed",
        0,
        None,
        "skip-rest-if-failed [reason] — if a step in this section has failed, the "
        "rest of the SECTION is prevented and the run carries on at the next one "
        "(abort-if-failed's smaller sibling, for a block inside a long run)",
    ),
    Verb(
        "record-drive-speed",
        1,
        1,
        "record-drive-speed <label> — the drive's read-speed cap from the -j record "
        "the cyanrip step before wrote, with this boot, the disc and the SATA "
        "link (info)",
    ),
    Verb(
        "record-speed-at-exit",
        0,
        0,
        "record-speed-at-exit — what the cyanrip step before, a rip with -S, said "
        "came of asking for the drive's best speed again when it finished (`.42`'s "
        "`Speed at exit:` line); a build without the line is 'not measured' (info)",
    ),
    Verb(
        "compare-drive-speed",
        0,
        0,
        "compare-drive-speed — where the drive's read-speed cap changed: in this run "
        "after a named step, or since the last run (fails if read under twice)",
    ),
    # TASKS R265 (the owner, 2026-12-04: "firmware, programming, or odd
    # hardware edge cases"): the drive's own settings, read out of the answers
    # cyanrip already kept; nothing is sent to the drive.
    Verb(
        "record-drive-declared",
        1,
        1,
        "record-drive-declared <label> — what the drive declares in the -j record "
        "the cyanrip step before wrote: its firmware revision, features and mode "
        "pages, with its read retry count, read cache switch, spin-down and "
        "standby timers, tray lock and read speed (info)",
    ),
    Verb(
        "compare-drive-declared",
        2,
        2,
        "compare-drive-declared <before> <after> — what the drive declares that "
        "changed between two record-drive-declared labels, by feature and by mode "
        "page byte; `first` is this run's earliest other reading (info; fails if "
        "either was not read)",
    ),
    Verb(
        "expect-installed",
        1,
        1,
        "expect-installed <shortcuts|tools|drive|drive-setup|log|diagnostics|setup|"
        "dependencies> — one fact about the installation: the menu, uninstaller and "
        "Desktop entries launch the installed app; the exported tools are there; the "
        "drive has a saved offset and cache verdict; (info) its measurements are "
        "current, and its last review; no traceback was logged; (info) the errors and "
        "warnings recorded; (info) when setup last ended, how long it took and "
        "whether it installed anything; or the last dependency check (what `open "
        "dependencies` shows) finished with each one at its minimum, Picard only "
        "reported",
    ),
    Verb(
        "app-log",
        1,
        None,
        "app-log <text> — record every line this launch's log holds containing "
        "<text> (case-insensitive), as info; never fails, and says how much of the "
        "launch the log kept",
    ),
    Verb(
        "sigterm-world",
        0,
        0,
        "sigterm-world — after a cancel-rip: wait for the post-cancel rescue's last "
        "line (up to 170 s), then record whether the cancel's own SIGTERM reached the "
        "ripper in the container, from the rescue's outcome in this launch's log and "
        "the cancelled rip's log footer (info; never fails)",
    ),
    # The run's own estimate (D6, `estimate_verbs.py`): said when a run starts
    # and logged; this verb says it again once the disc's track lengths are known.
    Verb(
        "run-estimate",
        0,
        0,
        "run-estimate — record how long the rest of this run should take: each rip "
        "from this drive's measured speed and the disc's track lengths, the other "
        "steps as measured on a filed Full acceptance run; anything unknown is named, never "
        "counted as zero (info)",
    ),
    # --- Tiers and dependency pruning (round 18's procedure, scaffolding only) --
    #
    # A SCRIPT VERB rather than a CLI flag, per `CLAUDE.md`: the script language is
    # where this project's tests are written, so a capability the language cannot
    # reach is one the tests cannot reach.
    Verb(
        "tier",
        2,
        None,
        "tier <0-4> <label> — the steps after this belong to tier N, in a block "
        "named <label> that later steps can declare a dependency on",
    ),
    Verb(
        "needs",
        1,
        None,
        "needs <label…> — the steps after this are PREVENTED (not skipped) if any "
        "named block already failed; the record names the prerequisite",
    ),
    # A run SIZE, not a tier (`tier` is round 18's pruning word, shared with the
    # fork). Declared per section, and the size a section names is the SMALLEST it
    # runs in, so Quick is inside Standard is inside Full by construction; see
    # `uiscript/run_sizes.py`.
    Verb(
        "run-size",
        1,
        1,
        "run-size <quick|standard|full> — the steps after this run in that size and "
        "every larger one; a smaller run DECLINES them (recorded, never dropped)",
    ),
    # --- Timed rips: two fork builds compared (round 36 lap 1 S15) ------------
    # `install_verbs.py` and `timing_verbs.py`; section P5 of the full script.
    Verb(
        "install-ripper",
        1,
        1,
        "install-ripper <commit|(pin)|(under-test)|(fork-pin)> — build and "
        "install that cyanrip fork build with the step engine --install-ripper "
        "uses, then read the host export's banner back; only a build our record "
        "knows (a numbered fork release, the approved build, the build under "
        "test). (pin) is the build section A accepts",
    ),
    Verb(
        "skip-if-same-build",
        2,
        2,
        "skip-if-same-build <A> <B> — when A and B (as install-ripper reads "
        "them) name one build, say 'nothing to compare' (info) and mark the "
        "rest of this section N/A instead of running it",
    ),
    Verb(
        "record-timing",
        1,
        1,
        "record-timing <label> — record the last rip's per-track Elapsed: "
        "seconds, AccurateRip results and log-named build, under <label> (info; "
        "an untimed track or an unnamed build is an error, not determined)",
    ),
    Verb(
        "compare-timings",
        2,
        4,
        "compare-timings <base> <candidate> [<base2> <candidate2>] — the "
        "ratio of candidate's summed Elapsed: to base's over the same tracks; "
        "with four labels, both ratios and whether they agree within 0.05; "
        "names each timed read AccurateRip did not verify (info, a measurement; "
        "not determined when the tracks, read counts or builds do not allow it)",
    ),
    # --- Paired rips: does the build decide a track's accuracy? (P6) ----------
    # The owner's word of 2026-10-26; `accuracy_verbs.py`, section P6.
    Verb(
        "record-accuracy",
        1,
        2,
        "record-accuracy <label> [<folder>] — record the last rip's per-track "
        "AccurateRip result (verified at confidence N, frame 450 only, mismatch, "
        "not in database, no lookup), CRC32, extraction speed and FIXUP_ATOM, "
        "the log's Cache probe: line, and the build its log names, under <label>; "
        "with <folder>, the rip is the one cyanrip log a `cyanrip ... -D <folder>` "
        "step wrote this run in the rips folder (info; a log naming no build or "
        "holding no audio track is prevented, not determined; not exactly one "
        "log is an error)",
    ),
    Verb(
        "compare-accuracy",
        2,
        16,
        "compare-accuracy <label> <label>… — per build and per track, right in N "
        "of M rips, with the distinct CRC32s each build read (info, a "
        "measurement; refused as not determined when a log names no build, the "
        "tracks differ, only one build is named, or AccurateRip gave no answer)",
    ),
    # --- One track under several conditions, one build (TASKS R123) ----------
    # `accuracy_verbs.py` and `condition_grading.py`; `rig_scripts/track3abba.txt`.
    Verb(
        "compare-conditions",
        3,
        17,
        "compare-conditions <track> <label> <label>… — per condition (the label "
        "without its trailing digits: pair1 and pair2 are `pair`), right in N of "
        "M rips of that track, its CRC32s, FIXUP_ATOM and cache probe per rip "
        "(info, a measurement; refused as not determined when a log names no "
        "build, the rips came from more than one build, a rip lacks the track, "
        "only one condition is named, or AccurateRip gave no answer)",
    ),
    # --- A block as a subroutine, and what must hold across its runs ----------
    # TASKS R188, the owner's design: no general loops or variables, so a script
    # stays a list read top to bottom. `run-block` is EXPANDED when a run starts
    # (`uiscript/run_block.py`), so the preflight and the estimate see its steps.
    Verb(
        "run-block",
        4,
        4,
        "run-block <name> ×<N> as <label> — run the built-in block <name> N times "
        "(1 to 20), the runs labelled <label>1 to <label>N; expanded when the run "
        "starts, so the estimate counts every step (xN is accepted for ×N)",
    ),
    Verb(
        "expect-repeats",
        2,
        5,
        "expect-repeats <label> same-crc|verified|at-least K of N — across the "
        "runs of <label>: every track's CRC32 the same, every track verified in "
        "every run, or verified in at least K of the N; a fail names the run and "
        "the track, and a run with no record is not determined",
    ),
    # --- cyanrip, passed through for real ------------------------------------
    Verb(
        "cyanrip",
        1,
        None,
        "cyanrip <args…> — run the host-exported ripper for real, IN THE RIPS "
        "FOLDER (the output directory; an acceptance session's own rips folder), "
        "so a relative -D lands beside the app's rips; capture its exit code, "
        "exact argv, that folder and complete output. A file it is to read "
        "(--verify-log, --cover) that is not there as typed is looked for by the same "
        "name with other spaces, punctuation or case; with none, or more than one, "
        "the ripper is not run. (offset) expands to the "
        "drive's read offset, (device) to the selected drive (as -d, refused when "
        "none is selected), (lasttrack) to the loaded disc's last track number; "
        "(consumer) and (diagnostics) to the --consumer and "
        "--diagnostics words an app rip sends; (lock-tray), (read-c2) and "
        "(measure-accurate-stream) to --lock-tray, --read-c2 and "
        "--measure-accurate-stream for a build whose contract lists each "
        "(read-c2 only beside a --diagnostics record), else to nothing",
        takes_paths=True,
    ),
    # TASKS R123: a scripted rip of two tracks can outlast the 300 s bound a
    # probe needs, and the kill would turn a measurement into a lost rip.
    Verb(
        "cyanrip-timeout",
        1,
        2,
        "cyanrip-timeout <seconds> [planned] — how long each later `cyanrip` step in "
        "this run may take before it is killed (default 300; over the rip cap of "
        "36000 is clamped to it and said); for a scripted rip, not a probe. "
        "`planned` says the next `cyanrip` step's kill IS the test (X4): it is "
        "recorded as info, naming the ripper's own record, where an unplanned "
        "timeout is an error",
    ),
    Verb(
        "expect-cyanrip",
        1,
        None,
        "expect-cyanrip <text> — assert the last cyanrip output contains text",
    ),
    Verb(
        "expect-exit",
        1,
        1,
        "expect-exit <code|refused> — assert the last cyanrip exit code; "
        "`refused` is the build's own code for refusing to start (1, or 64 from .25)",
    ),
    # Section P3, round 16's clause 2: `deemphasis_verbs.py`. Checksums are taken
    # on the read and, from the fork's .20, loudness on the delivered audio, so
    # equal CRCs with moved loudness is the one reading that can settle it.
    Verb(
        "expect-deemphasis-pair",
        2,
        2,
        "expect-deemphasis-pair <forced-folder> <disabled-folder> — read this "
        "run's cyanrip log in each -D folder (de-emphasis forced first): pass when "
        "every EAC CRC32 agrees and the integrated loudness differs by at least "
        "0.3 LU; fail when either does not hold; blocked (not determined) when a "
        "log or value is missing or the build measures loudness before the filter "
        "or cannot be placed; a build our record lacks is placed by the fork's "
        "manifest an earlier expect-newest-pair read",
    ),
    Verb(
        "rig-check",
        0,
        # Rest of the line, NOT one token — the argument is an album FOLDER, and
        # every real one has spaces in it ("The Police/Every Breath You Take").
        # Declared as 1 argument it rejected every genuine path with an arity
        # complaint while the handler was already calling `step.joined()`, so the
        # verb's advertised arity contradicted its own implementation. Same
        # reasoning as `album`: a verb whose tail is human text takes the tail.
        None,
        "rig-check [album-folder] — run the seam check the cyanrip fork asked "
        "for: compose a real rip's argv, read it back out of the ripper's own -j "
        "record, classify the build, and parse the album's log. Read-only. With no "
        "folder it grades the rip this script made, and FAILs when that rip left no "
        "log; in a script that made none, the newest rip on the computer",
        takes_paths=True,
    ),
)

#: Name → Verb. Built once; the parser and the console both read this.
VERBS: dict[str, Verb] = {v.name: v for v in _VERB_LIST}

#: The dialogs `open` knows about, mapped to the window method that opens each.
#: Data rather than branches for the same reason as the verb table: a reader can
#: see the entire reachable set without following call chains. Resolved lazily by
#: the runner so this module stays free of Qt.
#:
#: Every name here is asserted to EXIST on the window by
#: ``tests/test_uiscript.py::test_every_openable_dialog_names_a_real_method``.
#: Five of these seven were guessed wrong on the first attempt
#: (``open_settings_dialog``, ``open_about_dialog``, ``open_diagnostics_dialog``,
#: ``open_user_guide``, ``open_drive_setup_dialog`` — not one of which exists),
#: and a wrong name here fails at *run* time, in front of an unattended batch,
#: which is the worst possible moment to discover a typo.
OPENABLE: dict[str, str] = {
    "settings": "_on_open_settings",
    "dependencies": "_on_check_dependencies",
    "about": "_on_show_about",
    "diagnostics": "_on_show_diagnostics",
    "guide": "_on_show_help",
    "getting-started": "_on_show_getting_started",
    "setup": "open_host_setup_dialog",
    "drive": "_on_drive_setup",
}


def verb_reference() -> str:
    """The vocabulary as help text, rendered from the table itself.

    The console shows this instead of a hand-maintained list — the project has
    been bitten enough times by a second description that drifts from the first
    (`docs/testing.md` §5.af).
    """
    lines = ["Commands (one per line; # starts a comment):", ""]
    for verb in _VERB_LIST:
        marks = []
        if not verb.implemented:
            # First, and in capitals. A user scanning this reference is choosing
            # what to put in a batch that will run while they are not watching.
            marks.append("NOT YET IMPLEMENTED")
        mark = f"  [{'; '.join(marks)}]" if marks else ""
        lines.append(f"  {verb.help}{mark}")
    lines.append("")
    lines.append(f"Dialogs `open` accepts: {', '.join(sorted(OPENABLE))}")
    return "\n".join(lines)


#: Flags that make a cyanrip invocation a *probe* rather than a rip — it prints
#: something and exits without touching metadata, the drive, or any audio.
#:
#: This distinction is the whole reason scripted invocations need their own
#: sanitiser rather than the rip path's. `assert_metadata_lookup_disabled`
#: requires `-N` on every argv, and it is right to: without it cyanrip runs its
#: own MusicBrainz lookup, which **can block on an interactive prompt with no
#: terminal attached** — an unattended batch would hang forever, which is the
#: exact failure this whole feature exists to prevent.
#:
#: **`-x` and `-j` were in this set and had to come out (2026-08-11).** Both are
#: **rip modifiers**, and the fork's own published provider contract says so: in
#: `docs/handshake/inbound/artifacts/round-07-lap-39-provider-contract-g422d12a.md`
#: they are rows 40 and 42, inside `### Ripping options` — not `### Metadata
#: options`, where the genuinely non-ripping `-I`/`-J` live. `-x` measures the
#: drive's cache *before ripping*; `-j` writes a diagnostics record *of a rip*.
#: Exempting them inverted the contract: a scripted `cyanrip -x` was a full rip
#: with MusicBrainz lookup ENABLED, which is precisely the unattended hang the
#: sanitiser exists to prevent. Every other `-x` call site in this repo already
#: passed `-N` (`rig_session.sh`, `police-rerip.txt`, the archived rig sheets) —
#: the convention was right everywhere and only the exemption was wrong.
#:
#: What remains is only what the contract's line 92 says prints and exits:
#: *"-v, -V and --version all print the version banner and exit 0"*, plus help.
#: `-I` and `-J` are deliberately NOT here: they do not rip, but they DO reach
#: the drive and DO run the metadata lookup unless `-N` is passed — the fork's
#: own probe invocation is `cyanrip -d <dev> -I -N -A -U -P 0 -x`, carrying it.
#: The version flags come from `cyanrip_cli.VERSION_FLAGS` rather than being
#: spelled again here. That module is the single home for them precisely because
#: this seam has already broken once: upstream removed `-V` after 0.9.3 and every
#: probe that hardcoded it started reporting the ripper as *missing*.
#: `tests/test_cyanrip_version_flag.py` refuses a second copy, and it caught this
#: line the moment it was written — the gate working exactly as intended.
PROBE_FLAGS: frozenset[str] = frozenset({*VERSION_FLAGS, "-v", "--help", "-h"})

#: Flags that read a **file we name** and report on it, then exit — no disc, no
#: metadata, no audio. Unlike :data:`PROBE_FLAGS` these take exactly one operand,
#: so they cannot be recognised by "every argument is a probe flag".
#:
#: **Why this set exists at all.** The application's own adapter has invoked
#: ``[cyanrip, --verify-log, <path>]`` — with no ``-N`` — once per rip since
#: v0.6.x (:mod:`platterpus.adapters.ripper_log_verify`), and correctly: there is
#: no lookup to disable on a path that only checksums a text file. The script
#: surface refused the identical argv, so the same invocation was legitimate from
#: our code and forbidden from a test of our code. That asymmetry is what the
#: cyanrip fork's round-8 C6 test walked into.
#:
#: **The evidence, not the reasoning.** Their published provider contract lists
#: ``-Y`` / ``--verify-log`` under ``### Misc. options`` — the same structural
#: test that took ``-x`` and ``-j`` *out* of :data:`PROBE_FLAGS`, where the
#: contract had them under ``### Ripping options``. The contract is the authority
#: on which side of that line a flag sits; a plausible argument about what a flag
#: "obviously" does is how the last exemption got it backwards.
#:
#: Narrow on purpose: the exemption applies only to an argv that is *exactly*
#: one of these plus one non-flag operand. ``--verify-log x.log -d /dev/sr0`` is
#: not covered and never will be.
FILE_ONLY_FLAGS: frozenset[str] = frozenset({VERIFY_LOG_FLAG, "-Y"})
