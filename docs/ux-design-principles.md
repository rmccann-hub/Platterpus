# UX design principles — trust-first CD ripping

**Status:** living guidance (2026-06-28). Distilled from three independent
deep-research reports on *why Exact Audio Copy made bit-perfect ripping usable*
and how to design a modern ripper (provided as research input this session).
This is the **why** behind Platterpus's UX decisions and the bar new features
are held to. Companion to [`architecture.md`](architecture.md) (the *how*).

## The core thesis

EAC's breakthrough was **not** minimalism — consumer rippers (iTunes, Windows
Media Player) were always fewer clicks. EAC won a *different* job: letting an
ordinary person on ordinary hardware produce a rip they could **defend as
correct**, without auditioning every track. It did that by turning hidden
hardware problems (jitter, caching, C2 reliability, read offset, pregaps) into a
**guided workflow, visible status, and auditable logs**.

So the north star for Platterpus is the same as the maintainer's
("good music, good cover image, good everything" + *prove it*):

> The user's real goal is not to *finish* the rip — it's to **know whether the
> result can be trusted**. Treat trust as a first-class UI object, not a backend
> detail.

EAC's own weaknesses are equally instructive — and are things to *avoid*:
its defaults could still be unsafe (burst mode), its learnability lived
*outside* the app (no official docs; a community wiki was effectively required),
and important settings were scattered across many dialogs.

## The principles (and how Platterpus measures up)

1. **Make verification first-class and legible.** Show trust states — *Verified
   / Secure-but-unverified / Suspicious / Inaccurate / Aborted* — in the main
   workflow, with the "why" one click away. *Platterpus:* ✅ the colour-coded
   verdict banner + AccurateRip/CTDB, one honest `confidence ≥ 1` rule shared by
   every surface.
2. **Default to the safest true path.** If the promise is bit-perfect, the first
   rip after install must already be on a defensible path; never let the fast
   mode masquerade as the trustworthy one. *Platterpus:* ✅ secure by default;
   tracks that don't match AccurateRip are automatically secure-re-ripped
   (`-Z 2` by default — an *agreement* count, so three identical reads) since
   0.4.9 — no opt-in needed; the count is a Settings spinner (0 disables), and the
   ceiling on reads is `-r` (`max_retries`, default 5), which must exceed it.
3. **Progressive disclosure, two axes.** Defer advanced controls by *task phase*
   (setup → rip → verify) and by *expertise* (basic → advanced → forensic) — but
   the beginner path must still produce a trustworthy result. *Platterpus:*
   ✅ first-run wizard + **goal presets** ("Fast Verified" / "Archival Exact" /
   "Portable" — gap #1, shipped 2026-06-28, 0.4.0).
4. **Outcome-oriented terminology.** Lead with the *effect*, then the term:
   "Drive caches audio — needs slower secure reads," not "Cache defeat."
   *Platterpus:* ✅ goal presets + the format/verdict labels already lead with
   the effect; the two remaining jargon-first surfaces (overread, the
   drive-setup cache verdict) were reworded effect-first (gap #5, 2026-06-29).
5. **Localize failure.** Report the exact time positions of anomalies and let the
   user play them back; for every error say *what happened / what it means for
   the output / what the software already tried / what to do next*. *Platterpus:*
   ✅ per-track status, and each track's unsure positions listed by time and
   playable (gap G3, closed 2026-12-16).
6. **Two logs, always — and tamper-evident.** A human-readable narrative *and* a
   machine-readable structure. *Platterpus:* ✅ human log + the EAC-layout
   renderer, **plus** the per-rip `.platterpus.json` (the machine-readable log,
   gap #2 — shipped 2026-06-28; it embeds this session's log so one file is a
   self-contained debug record, 0.4.2). **The machine-readable log also makes a
   rip *comparable across time*:** because it records every track's checksum,
   `rip_compare` can diff a re-rip against a prior rip of the same disc and catch
   a track that silently changed — the thing a stateless per-rip tool otherwise
   can't see (2026-07-09). A `.platterpus.json` isn't just a record; it's the
   memory the app itself lacks.
7. **Per-drive profiles, keyed by stable hardware identity.** Separate
   learned-once drive facts (offset, cache, C2) from per-disc session state, with
   *provenance + confidence* on each detection. *Platterpus:* ✅ a drive-profile
   ledger (`drive_profiles.py`, 2026-06-29) keyed by a stable fingerprint
   (WWN → serial → vendor/model) records each offset's source + confidence and
   shows it as a trust line, and guards the identical-drive / offset-disagreement
   cases. Since 2026-11-13 it is also the **offset authority**: each drive's own
   record decides its `-s N` (KDD-23 as amended; until then it was a
   record/display/guard layer and one global offset served every drive). A
   `~/.config/whipper/whipper.conf` left over from older versions is not read
   at all (until 2026-09-24 it was shown as a reference only, never applied).
   What is hardware-gated is two real drives, each showing its own `-s` in its
   own log.
8. **Metadata = reviewable suggestions, not truth.** Auto-fetch and prefill;
   surface confidence/disagreement; never force manual tagging nor silently
   accept a low-confidence match. *Platterpus:* ✅ MusicBrainz pick + editable
   track table.
9. **Documentation lives in the product.** Tooltips, in-context term
   explanations, log explanations — community guides are *supplemental*, not the
   happy path. *Platterpus:* ✅ in-app User Guide + tooltips.
10. **Accessibility from the start.** Accessible names on every control, keyboard
    access to every action, status conveyed by **text/symbol, never colour
    alone**, focus-safe live updates. *Platterpus:* ✅ (names pass 0.4.4; the
    remaining half — the full keyboard-reachability sweep + focus-safe live
    announcements — shipped 2026-07-21): every status/verdict surface, field,
    and button carries an accessible name; trust is text + symbol, never colour
    alone; menus **and every prominent button** have mnemonics, unique within
    each menu, submenu and right-click menu (`tests/test_ui_conformance.py`); every
    affordance is keyboard-reachable (tab-focusable copyable disc IDs,
    keyboard-followable links, keyboard-selectable fix commands); and the live
    surfaces (rip status by phase, verdict banners, CTDB, re-rip comparison,
    disc identification, wizard steps, install rows, Settings validation)
    announce via `ui/accessibility.py` — Qt's announcement events, spoken
    without ever moving focus (`docs/architecture.md` §3.8 is the pattern's
    home). *Honestly held caveat:* proven headless (offscreen) + by regression
    tests; a **live screen-reader session (e.g. Orca) on real hardware hasn't
    run yet** — that confirmation is hardware-gated.

## Gap backlog — the living list of every user-facing gap, tracked in [`TASKS.md`](../TASKS.md)

**One list, kept current by the change that moves it** (the owner, 2026-12-05: *"if you have gaps, ui, ux, help files, documentation, procedures, readme, anything, get this done and on a list to keep updated."*). Every gap a user or the owner can meet is a row here: in the interface, in how it behaves, in the User Guide and Help, in the README, in our other documents, in a procedure the owner follows by hand, in accessibility, or in packaging. A change that closes or creates one updates its row in the same commit (`docs/testing.md` §6, Definition of Done), and `tests/test_gap_list_is_current.py` holds the table to `TASKS.md`: every row has a status and a TASKS row that exists; a row marked *fixed* has its TASKS row `[x]`, and an unfixed row does not; and every open TASKS row whose area cell starts UI, UX, Doc, User Guide, README, procedure, accessibility or packaging is on this list.

**How to read a row.** *Area* is one of UI, UX, User Guide, README, docs, procedure, accessibility, packaging. *Size*: S is under an hour, M a few hours, L a day or more. *Status* starts with one of: `open`; `in progress` (on the branch named); `fixed` (in the commit named); `needs the owner` (a decision only the owner makes; the options are in the row's TASKS entry); `hardware-gated` (only the rig or a real desktop settles it). The order is by number; the order of work is in the row's TASKS entry and in the session's report.

**The numbering's history.** This section was a six-row ranked table from 2026-06-28, numbered #1 to #6, which kept its numbers as G1 to G6. Five are closed: **G1** goal presets (`goal_presets.py`, 2026-06-28); **G2** the machine-readable report beside the log (`rip_report`, 2026-06-28); **G4** the accessibility pass (names in 0.4.4; keyboard reachability and focus-safe announcements, 2026-07-21; its hardware remainder is G40); **G5** outcome-oriented wording (2026-06-29); **G6** drive profiles keyed by a stable fingerprint (2026-06-29; the per-drive offset applied and checked every rip, 2026-11-25, `read_offset_check.py`). **G3**, still open then, was fixed on 2026-12-16 (its row below). Other rippers' interface features found by the 2026-11-25 survey (rip on insert, a manual release search, a disc-ID submit link, two drives) are features, not gaps: they are decided in `docs/eac-parity.md` Part H.6 and ordered in `TASKS.md`. The 2026-12-05 audit (a re-shoot of every window on `main` at 0.7.133, the User Guide, README and walkthrough read against the menus and settings, the owner's procedures, the docs index, links and stamps, and the error messages) added G7 onward, including what TASKS R264 left open. The docs index, relative links, anchors and version stamps were checked and are clean (`tests/test_doc_index_completeness.py`, `test_doc_links.py`, `test_doc_version_stamps.py`; anchors by a one-off script), so none is a row.

| ID | Area | Gap | Why it matters to the user | Where | Size | Status | TASKS |
|---|---|---|---|---|---|---|---|
| G3 | UX | Unsure positions are listed and playable, but the EAC-layout log's suspicious-position lines are only half built | A demanding user reviews only where confidence broke; the log is where an EAC user looks first | `eac_log_export.py`; `error_positions.py` | M | fixed 2026-12-16 for 0.7.138 (the log half built 2026-12-03, round 44 lap 2 S24; the securing pass's own positions, counts from paranoia's counters and distinct sectors 2026-12-16; `tests/test_error_positions.py`, `tests/test_eac_error_positions.py`; a damaged-disc rip on the rig shows it on real output) | R44 |
| G7 | UI | Four items carry "…" and open no question: Help → User Guide…, Help → About Platterpus…, Help → Copy diagnostics…, and the file viewer's Open externally… | "…" promises a question before anything happens; a reader who learns the rule from one item is misled by these | `ui/main_window.py:1340`, `:1352`, `:1381`; `ui/dialogs/file_viewer.py:101` | S | fixed 2026-12-09 (the four items carry no "…", and every document naming them follows; `tests/test_screen_consistency.py::test_items_that_ask_nothing_have_no_ellipsis`) | R280 |
| G8 | UX | Six messages quote the report's own value 'unapproved' where the glossary says *not yet approved*, and the User Guide says *unapproved* twice | One state, two words; the quoted word reads as a fault to someone who has not read the handshake | `deps/ripper_offer.py:475`, `:498`, `:541`, `:798`, `:963`, `:978`; `ripper_standing.py:239`; `help_content.py:441-443` | S | fixed 2026-12-14 for 0.7.137 (decided 2026-12-09, the owner's *"Do recommended"*: *not yet approved*, the report's value once in brackets; `ripper_standing.NOT_YET_APPROVED_IN_REPORT`) | R281 |
| G9 | UI | Settings is one long page that opens at the screen's height cap (707 x 1036 on a 1,100 px screen) and scrolls through four headings | The OK button sits under a scroll; *After a rip* and *Advanced* are out of sight on open | `ui/settings_dialog.py:942` | M | fixed 2026-12-14 for 0.7.137 (decided 2026-12-09, the owner's *"Do recommended"*: a page per heading, as tabs, the Goal above them) | R282 |
| G10 | UI | About opens at 560 x 460 and squeezes its content into a 300 px scroll box; the Ripper section needs scrolling | The version facts a person is asked for in a report are hidden below the fold | `ui/help_dialogs.py:91` | S | fixed 2026-12-09 (About keeps its width and takes its height from its content through the shared fit, its text view answering height-for-width (`ui/dialogs/fit_scroll_area.DocumentSizedBrowser`; `tests/test_ui_opens_full_size.py::test_about_opens_sized_to_its_content_with_nothing_scrolled`)); fixed again 2026-12-28: the page had grown and the test measured one without a ripper, so the logo now stands beside the text and the test measures a real install's page | R283 |
| G11 | UI | Run tests opens at 1,034 px for every tab: Script file and Combination leave large empty space, and Full acceptance's and Damaged disc's rows in the Pre-built list are cut off behind a sideways scroll | The window looks broken on the tabs that need little room, and a test's length is unreadable without scrolling | `ui/dialogs/run_tests_dialog.py:206` | M | fixed 2026-12-14 for 0.7.137: the list's rows wrap at its width and it is as tall as its rows (`fit_scroll_area.RowsWrappedList`); a shorter tab's spare height goes to *What will run* | R284 |
| G12 | User Guide | Ripping step 5 quotes the bar as "… · About 25 min left"; the bar says "About 25 min left (finishes about 9:40 PM)", and a range before the rip starts | The Guide should show the words on screen, exactly (TASKS R263) | `help_content.py:57-58` | S | fixed 2026-12-09 (the Guide now says what the screen says; `help_content.py`) | R285 |
| G13 | User Guide | The Guide and the walkthrough say a shaky track is read "until two reads agree"; at the default it is three identical reads | Wrong about the one setting that decides whether a track is trusted | `help_content.py:143`; `guide/getting-started.md:57` | S | fixed 2026-12-09 (the Guide now says what the screen says; `help_content.py`) | R286 |
| G14 | User Guide | The Settings section never names *Naming scheme* or *Picard integration*, two rows on screen | A setting the Guide does not name cannot be looked up | `help_content.py:199`; `ui/settings_dialog.py:255`, `:810` | S | fixed 2026-12-09 (the Guide now says what the screen says; `help_content.py`) | R287 |
| G15 | User Guide | *Uninstalling* does not match the window: it names "the leftovers of older versions and the AppImage file" as options, and not the three *Keep* boxes (settings and measured drive data; logs, test runs and report bundles; Picard) | A person deciding what to keep reads choices the window does not offer | `help_content.py:466-472`; `ui/uninstall_dialog.py` | S | fixed 2026-12-09 (the Guide now says what the screen says; `help_content.py`) | R288 |
| G16 | User Guide | The main window's *Open rip folder* and *Report bundle* buttons and Help → *Report this drive* appear nowhere in the Guide | Three buttons on screen with no explanation of what they make or where it goes | `ui/rip_progress.py:694`; `ui/main_window.py:1356` | S | fixed 2026-12-09 (the Guide now says what the screen says; `help_content.py`) | R289 |
| G17 | User Guide | The test section describes Full, Standard, Quick, the bundles and three single tests, and never says what Drive mode, Drive speed, Read-speed cap (and its damaged-disc test), Disc census, Secure re-read, Cancel and over-read, Disc ISRC, the Over-read probe or Walkthrough pictures are for, or when to run each | "Run test X" is an instruction the owner cannot check against anything in the app | `help_content.py:556-600` | M | fixed 2026-12-14 (one line per pre-built test, its purpose and when to run it, built at render time from `uiscript/prebuilt.py` (`tests/test_prebuilt_tests.py::test_the_guide_lists_every_prebuilt_test_with_its_purpose_and_when`)) | R290 |
| G18 | User Guide | The Guide is one page of about 730 lines with no contents and no search | Finding one answer means scrolling the whole Guide | `ui/help_dialogs.py:262`; `help_content.py` | M | fixed 2026-12-14 (a contents list of the `##` headings with in-page links, and a find box on Ctrl+F (`ui/guide_navigation.py`; `tests/test_ui_help_dialogs.py::test_a_contents_link_scrolls_to_its_section`)) | R291 |
| G19 | procedure | No written uninstall-and-reinstall test procedure, findable from Help, with its checks: the Uninstall window's choices (keep settings and drive data, keep logs, test runs and report bundles, keep Picard; and, until R445, never *Delete my rips*), the leftover checks (`~/.local/bin/cyanrip` gone, `distrobox list` without `ripping`, `~/.config/platterpus` gone, the menu entry gone, rips intact), the fresh AppImage download, first-run setup timed, the approved cyanrip build installed, Set up drive finding +667, then the Full acceptance run | The owner offered this run on 2026-12-05 and asked for all the steps and checks; today they are two terminal-based copies in the test plan (Part A and Test 9), with `wget` and "~20–40 min" | `docs/test-plan.md:95-160`, `:614-640` | M | fixed 2026-12-16 (one procedure, Part A, linked from the Guide's Uninstalling; setup's time kept and read back by the Full acceptance run's section S) | R292 |
| G20 | procedure | First-run setup's length is stated as "up to twenty minutes" in the app, README and walkthrough and as "~20–40 min" in the test plan, and has never been measured | A person told twenty minutes thinks a forty-minute setup has hung | `ui/host_setup_dialog.py:101`; `README.md:50`, `:77`; `guide/getting-started.md:4`, `:31`; `docs/test-plan.md:152` | S | hardware-gated (G19's timed setup settles it) | R293 |
| G21 | procedure | The Guide and Run tests say "send that one file" and never say where, how, or what to do with a file too large to attach | The last step of every test is one nobody has written down | `help_content.py:551`; `ui/dialogs/run_tests_dialog.py` | S | fixed 2026-12-14 (decided 2026-12-09, the owner's Q4: a new GitHub issue with the bundle attached, or a share link in it when too large; the finish box, the rip pane's report-bundle line, Run tests and the Guide say it, from `help_content.WHERE_TO_SEND` (`tests/test_send_folder.py::test_the_finish_box_says_where_the_file_goes`)) | R294 |
| G22 | procedure | "Nothing to send" has no procedure: the Guide is silent, and the box says to fix the step and start again, not what to do when the run did read the drive (the R266 case) | The owner was told to throw away a passed census on 0.7.133 | `ui/main_window_provision.py:1436-1455` | S | fixed 2026-12-09 (the box names the kept session folder and the by-hand step, compress it and attach it to an issue (`tests/test_ui_acceptance_session.py::test_nothing_to_send_names_the_kept_session_folder_and_the_by_hand_step`)) | R295 |
| G23 | procedure | The by-hand moments of a Full acceptance run (R1's thirty idle minutes, X7's press-the-eject-button prompt, and the after-run suspend, restart and power-off, each followed by a Disc census) are written only in a script's log line and a test-plan table row | The owner meets them mid-run with nothing in Help to read first | `rig_scripts/fullacceptance.txt:2799`; `rig_scripts/drivecap.txt:39`, `:231`; `docs/test-plan.md:1017` | M | fixed (branch `r45-fulleverything`, TASKS R277: the Guide's *By hand, during and after a Full acceptance run*, which Full's R1 and Z1 lines now name; `drivecap.txt`, a single test, is left as it is, the owner's *"leave the single run options as they are"*) | R296 |
| G24 | procedure | No one section on reporting a problem: Troubleshooting has Copy diagnostics and the logs folder; the issue address is only in About and the drive report's box; *Report bundle* is nowhere | A person with a problem has to assemble the route from three places | `help_content.py:512-541` | S | fixed 2026-12-09 (one Reporting a problem section: Help → Copy diagnostics and its Copy to clipboard, the Report bundle button, and the issue page (`tests/test_help_documents_the_menu.py::test_the_guide_has_one_section_on_reporting_a_problem`)) | R297 |
| G25 | docs | The Full acceptance script's header, shown when Edit script… opens it, says "Tools -> Advanced -> Run acceptance test...", an item removed in R188; held stale by a pin | A person reading the script is sent to a menu item that does not exist | `rig_scripts/fullacceptance.txt:5`; `rig_scripts/blocks/fullstart.txt:5`; `tests/test_help_documents_the_menu.py:321` | S | fixed 2026-12-09 (`fullstart`'s header names Tools -> Advanced -> Run tests..., fullacceptance.txt regenerated and re-pinned (still 1204 steps), and the `_PINNED_STALE_PATHS` exemption removed, so the menu-path sweep now holds the file) | R298 |
| G26 | docs | The hardware checklist is not rewritten against today's Full script | The checklist the owner ticks no longer matches the run | `docs/test-plan.md` | M | fixed 2026-12-24 (four by-hand checks, and a table saying where each old item went) | R170 |
| G27 | README | The release-history paragraph stops at 0.7.125 and round 40; the release is 0.7.133 and round 44 is open | The README's own status reads months old | `README.md:1150` | S | fixed 2026-12-09 (the release history keeps no running tally; it points at Help → About Platterpus and the releases page (`tests/test_getting_started.py::test_the_release_history_points_at_about_and_keeps_no_running_tally`)) | R299 |
| G28 | README | Three overlapping first-run walk-throughs (Installation, Getting started, First run); the third says "a live progress bar on the track currently ripping" and "the Unknown Album flow" | Three versions of one procedure drift, and the third already has | `README.md` *Installation*, *Getting started*; `guide/getting-started.md` | M | fixed 2026-12-14 (one walk-through: the generated *Getting started*; *Installation* says how to get the app and hands over to it; *First run* is gone, what only it said moved into the guide: the background dependency check, AccurateRip's offset list, choosing a drive, **Rip → Rip as unknown album…**, **View log** and **Move finished rips to:**) | R300 |
| G29 | README | *Rip settings at a glance* lists about half the Settings rows: no Disc image, Pre-emphasis, HDCD, Disc ISRC, *Read every track twice*, CTDB repair, EAC-style log, Naming scheme, Read speed, notification or Picard | A reader deciding whether Platterpus does what they need sees half of it | `README.md:319-337` | S | fixed 2026-12-09 (the list names every labelled Settings row in the dialog's own words, Example excepted as a preview (`tests/test_getting_started.py::test_rip_settings_at_a_glance_names_every_settings_row`)) | R301 |
| G30 | README | No screenshot of the program: the README of a GUI shows only its icon | A visitor cannot see what they would be installing | `README.md:2` | S | open | R302 |
| G31 | UX | The Combination tab tells an AppImage user to run `docs/rig-scripts/drivetest.sh`, a path in a source checkout they do not have | A dead end, and a terminal step in a no-terminal app (KDD-17) | `ui/dialogs/run_tests_dialog.py:82` | S | fixed 2026-12-09 (the C2 line calls the probe a developer's tool and gives its GitHub address, selectable (`tests/test_ui_run_tests_dialog.py::test_no_text_on_the_screen_gives_a_source_checkout_path`)) | R303 |
| G32 | UX | Two error boxes end without a next step: "Platterpus hit an unexpected error" names the log and stops; "The dependency check stopped with an unexpected error" says "traceback" and stops | An error that does not say what to do next leaves the person stuck | `app.py:330`; `ui/main_window_deps.py:525` | S | fixed 2026-12-09 (both boxes end with Help → Copy diagnostics and the issue page (`help_content.REPORT_NEXT_STEP`; `tests/test_app.py::test_the_fatal_dialog_ends_with_the_next_step`, `tests/test_ui_main_window.py::test_a_crashed_dependency_check_box_ends_with_the_next_step`)) | R304 |
| G33 | UX | Run tests' messages call every test an "acceptance test" or "acceptance run", a Disc census or a Drive tests run included | The window is Run tests and what it leaves is the *test bundle* (glossary); a census is not an acceptance run | `ui/main_window_provision.py:826`, `:861`, `:878`, `:1084`, `:1159`, `:1453`, `:1793`, `:1828` | S | fixed 2026-12-09 (every message about a run names the chosen test's title, the old wording kept only where no title is known (`uiscript/chosen_test.run_words`; `tests/test_ui_acceptance_session.py::test_run_messages_name_the_test_that_ran_not_acceptance`)) | R305 |
| G34 | UX | Change cyanrip build… and About describe builds in the handshake's words ("handshake round 43", "+platterpus.34", "the fork's release 47", "pregap") | A user choosing a build needs one plain sentence first; the record can follow | `deps/fork_source.py:3065`; `ui/ripper_picker.py`; `ui/help_dialogs.py` | M | fixed 2026-12-14 for 0.7.137 (decided 2026-12-09, the owner's *"Do recommended"*: a plain first sentence for each build, the record under *Details*; `fork_source.plain_build_sentence`, `published_builds.row_plain`, About's *Details* lines) | R306 |
| G35 | UX | Whether Setup & Updates replaces the first-run chain of modal questions | A new user meets several questions in a row before the main window | `ui/main_window_provision.py` | M | fixed (decided 2026-12-09, the owner's Q5: keep the first-run chain, which since R311 asks one question; nothing to build) | R167 |
| G36 | UX | Dialogs that hide behind other windows, or stay in front of the wrong ones, on KDE | A question behind a window that waits on it locks the app | `ui/hold_for_user.py` | S | hardware-gated (built; the owner's KWin desktop confirms) | R96 |
| G37 | accessibility | Start rip, Cancel and Force stop are left to the style's height, not 44 px | WCAG 2.5.8 and our convention: anything that commits is 44 px | `ui/rip_controls.py:84-92` | S | fixed 2026-12-05 (branch `r45-quickwins`: one shared `COMMIT_HEIGHT_PX`, the three measured on the built widget) | R224 |
| G38 | accessibility | WCAG items 1 to 3 below: contrast measured from pixels, a greyscale and colour-blindness pass on the track table, forced colours for the validation border | Status that disappears for a colour-blind user or under High Contrast is lost | `ui/status_colours.py`; `ui/track_table.py` | M | fixed 2026-12-16 (measured from pixels; the field mark that failed is an icon, a shape and a colour, `ui/field_marks.py`) | R225 |
| G39 | accessibility | Other committing buttons are 24 px: Uninstall… (destructive), Save offset and Settings' OK | The 44 px rule is applied to the buttons it names, not to every button that commits | `ui/uninstall_dialog.py:168`; `ui/drive_setup_dialog.py:429` | S | fixed 2026-12-05 (branch `r45-quickwins`, the owner's "Every committing button": each measured on the built window) | R307 |
| G40 | accessibility | No live screen-reader (Orca) session has run on the real desktop | Names and announcements are proven headless only (G4's remainder) | `ui/accessibility.py` | S | hardware-gated | R308 |
| G41 | packaging | The AppStream metainfo in `data/` is used by no build, so software centres show nothing for the AppImage | Discovery and the app's description outside the README | `data/` | S | fixed 2026-12-19 for 0.7.139 (moved beside the `.desktop` file as `build/python-appimage/io.github.rmccann_hub.Platterpus.appdata.xml`, the one name python-appimage bundles into `usr/share/metainfo/`, with a `<releases>` line the version-bump gate holds to the release; `appstreamcli validate` passes; `tests/test_build_harness.py`) | R240 |
| G42 | User Guide | The User Guide and the help pages are text only: no picture of the main window, of the setup steps in order, or of how Platterpus reaches cyanrip in its container | A first-time user reads a page of steps they could take in at a glance; the owner, 2026-12-09: *"use them if needed … for help, FAQ, general help and other files"* | `src/platterpus/guide/`; `src/platterpus/help_content.py` | M | fixed 2026-12-16 for 0.7.138 (three generated pictures in the getting-started guide, so in Help → Getting started and the README: the setup steps, a numbered map of the main window, how the app reaches cyanrip; each drawn for the window's theme (`scripts/emit_diagrams.py`; `tests/test_diagrams.py`)) | R314 |
| G43 | UX | Help → Report this drive and the test bundles give the read-speed cap and the read speeds as numbers only, never as a chart of the history across runs | The cap's moves (14x and 40x across reloads and discs, round 44 and 45) are a pattern a chart shows and a list hides | `drive_speed_compare.py`; `ui/help_dialogs.py` | M | fixed 2026-12-16 for 0.7.138 (the cap charted per probe and per run, each change, restart and disc marked in a shape and words, in Report this drive's window and in every test bundle as `drive-speed-history.svg` (`drive_speed_chart.py`; `tests/test_drive_speed_chart.py`)) | R315 |
| G44 | docs | The contributor guide explains the seam (host → `~/.local/bin/cyanrip` → the `ripping` container) and a handshake round in prose only | A new contributor needs the route and a round's laps as one picture before the rules | `docs/architecture.md`; `docs/cyanrip-handshake.md` | S | fixed 2026-12-16 for 0.7.138 (the seam's route in `docs/architecture.md` §1 and a round's laps in `docs/cyanrip-handshake.md` §2, generated, with a currency check (`tests/test_diagrams.py`)) | R316 |

## Conformance target: WCAG 2.2 AA — audited 2026-08-14

**Why this doc and not a new one.** The maintainer commissioned a UI/UX &
accessibility standards review and asked for an audit "so we do not regress".
This is the home the rule already had — principles, gaps, the bar for new
features — and `CLAUDE.md`'s last-resort rule says a new file must name the
homes it rejected. Considered and rejected: a new `accessibility.md`
(duplicates principle 10 and this backlog one screen away, and *"a second doc
that duplicates a home is worse than one long home"*); `docs/testing.md` (the
enforcement lives there by reference, but the *principle* is UX); `CLAUDE.md`
(one convention graduated there — the rest is too long for the always-loaded
file).

**The target is WCAG 2.2 AA**, now also ISO/IEC 40500:2025. It back-ports to
every law referencing 2.1, and its six new A/AA criteria are exactly the ones a
dense editable grid fails. Not WCAG 3.0 — still a Working Draft, years from
Recommendation; track it, do not build to it.

### What transfers, and what does not

The review targets **web** line-of-business apps. Platterpus is **desktop Qt**,
so roughly half of it does not apply and is deliberately *not* claimed:
`scroll-padding-top`, `appearance: base-select`, `<input type="date">`
divergence, reflow to 320 px, TV overscan safe areas, `role="grid"` vs
`<table>`. Ticking those boxes would make the conformance claim worthless.
**Say which half you are claiming.**

### Audited, and the result

Measured 2026-08-14 by reading the source and *calling* the real functions —
not by inspection. Enforcement is `tests/test_accessibility_standards.py`,
one test per row, because a passing state with nothing holding it decays
silently and *a comment where a check belongs is not a fix*.

| Criterion | Level | Result | Held by |
|---|---|---|---|
| **1.4.1 Use of Color** | A | **pass** — every verdict level carries `✓` / `⚠` / `ⓘ`; colour is reinforcement | test calls the real `accuraterip_verdict` across five branches and requires distinct markers per level |
| **2.1.4 Character Key Shortcuts** | A | **pass** — zero single-key shortcuts; all three go through `main_window.standard_shortcut()`, which asks Qt for a `QKeySequence.StandardKey` and falls back to a modifier-bearing literal when Qt supplies none | source sweep, with a floor asserting the sweep reaches the package *and* finds shortcuts at all; plus `test_every_fallback_carries_a_modifier`, so the fallback cannot reintroduce a bare letter; plus (2026-09-27) a **rendered** walk of every action in every menu, submenu and the disc panel's right-click menu, which reads the shortcuts Qt actually bound — a bare key set through `QKeySequence(Qt.Key…)` passes the source sweep and fails this one (revert-probed) |
| **3.2.6 Consistent Help** | A | **pass** — one Help menu, platform Help key | a test holds both |
| **4.1.3 Status Messages** | AA | **pass** — `ui/accessibility.announce()`, used, and it does not `setFocus()` | a test holds the no-focus half, which is the part that gets lost |
| **2.5.8 Target Size** | AA | **pass** for our explicit sizing (24 px floor) | sweep over `setFixed/MinimumHeight/Width` |
| **2.4.7 Focus Visible** | AA | inherited from the Qt style | not ours to break; not claimed as verified |
| **3.3.8 Accessible Authentication** | AA | **n/a** — no authentication anywhere | — |
| **1.4.3 / 1.4.11 Contrast** | AA | **pass** for our colours, measured from rendered pixels on 2026-12-16 (item 1 below); the selected row's colours are the desktop's, not claimed | `TestContrastFromPixels`, from the window's grabbed pixels, never from the declared colour |

**2.1.4 is worth naming.** The review calls it *"the criterion most often missed
on Excel-like grids"* — a bare letter shortcut fires while a speech-input user
is dictating. We pass by construction today; the test is what keeps it true the
first time someone reaches for `setShortcut("R")`.

### The numbers, so sizing stops being taste

- **24×24 px** absolute floor (WCAG 2.5.8 AA).
- **44×44 px** for anything that **commits** — Start rip, Cancel, Force stop.
  Matches Apple HIG 44 pt and WCAG 2.5.5 AAA; MIT Touch Lab puts a fingertip at
  16–20 mm, far above 24 px.
- Qt sizing from the platform style is the *user-agent control* exception — but
  **the moment we set an explicit height we own it**, which is why the sweep
  checks our own calls and nothing else.

### Still open

1. ~~**Contrast measured, not assumed**~~ — **measured 2026-12-16** (TASKS R225),
   from the pixels Qt painted, grabbed from the window on the offscreen platform
   (Fusion, DejaVu Sans 9 pt, PySide6 6.11.3), never from the declared colours.
   **Passes:** every status level (`ok`, `warn`, `neutral`, `error`) on every
   background its side is held to, 4.62:1 at the least (the dark side's error red
   on #3b4045), and the colour painted was the colour declared, pixel for pixel;
   the Settings field border against the window and the field, 5.05:1 at the
   least (Breeze dark), 7.87:1 (white high contrast) and 9.27:1 (black). **Failed,
   and fixed:** a field marked before a theme change kept the old side's border
   (#a40e26 on a dark window, 1.45:1; #ff8b83 on white, 2.26:1) and its own
   palette, a white box in a dark window, until the next keystroke; Settings now
   marks its fields again on every palette change. **Not ours, not claimed:**
   the selected row's text on its highlight is the desktop's pair (Breeze's
   #fcfcfc on #3daee9, 2.43:1, drawn by Fusion here; Breeze's own style draws a
   selection its own way, which only the owner's desktop shows).
   Held by `tests/test_accessibility_standards.py::TestContrastFromPixels`, which
   also proves its method can fail (grey on grey).
2. ~~**Greyscale + CVD pass**~~ — **passed 2026-12-16** (TASKS R225). The track
   table's Status and Verified cells, rendered at every level, then seen as
   painted, in greyscale, and as protanopia, deuteranopia and tritanopia
   (Machado, Oliveira and Fernandes 2009, severity 1.0, on linear RGB): every
   cell is the palette's text on the palette's base, with no colour of ours;
   every cell reads at 13:1 or more in every view; and ✓, ⚠ and ⓘ are three
   different shapes in every view. Held by `TestGreyscaleAndColourBlindness`,
   whose shape check is shown to call two ⚠ alike.
3. ~~**Forced-colors / High Contrast**~~ — **failed and fixed 2026-12-16** (TASKS
   R225). Qt has no web `forced-colors` mode; its nearest is the platform's
   contrast preference (`QStyleHints.accessibility().contrastPreference()`, Qt
   6.10+). The status lines passed already (each carries its marker). The
   validation mark did not: it was a 1 px frame recoloured, so in greyscale, to a
   colour-blind reader or under the person's own colours the refused field looked
   like every other. Now (`ui/field_marks.py`) the field shows the desktop's own
   error or warning icon at its end (two shapes, which greyscale leaves:
   measured), its accessible description and the icon's tooltip start with the
   banner's sentence, its border is 2 px, and under a high-contrast preference
   every status colour, the border's included, is the palette's own text colour
   (`status_colours.forced_colours`). Held by `TestForcedColours`. **Only a desktop
   can show the last step:** the offscreen platform never reports a high-contrast
   preference, so the switch is tested by standing in for it; whether KDE's
   portal reports one on the owner's Bazzite is hardware-gated (G40's live
   session is the place to look).
4. ~~**Committing actions measured against 44 px**~~ — **closed 2026-12-05**
   (TASKS R224). One shared constant, `ui.accessibility.COMMIT_HEIGHT_PX`, sizes
   every button that commits: **Start rip**, **Cancel** and **Force stop**
   (`ui/rip_controls.py`), the ripper picker's install buttons and Run tests'
   **Run**. `tests/test_accessibility_standards.py` sweeps every use of it
   (`test_a_COMMIT_size_is_at_least_44px`), refuses a window that keeps its own
   copy (`test_no_window_keeps_its_own_commit_height`) and measures the three
   rip buttons on the built widget (`test_the_rip_buttons_are_44px_tall`). Gap G37. On the owner's "Every committing button (Recommended)" of 2026-12-05 (R307, gap G39) Uninstall…, Save offset and Settings' OK and Apply joined them (`test_every_committing_button_is_44px_tall`).

Items 1 to 3 were tracked together as TASKS R225 (2026-11-25), gap G38, and closed on 2026-12-16.
5. ~~**The remaining scroll areas**~~ — **closed 2026-08-14.** Both rules are now
   applied by *sweep* rather than per widget, and the sweep is a test
   (`tests/test_scroll_guards.py::TestTheRuleIsAppliedEverywhere`) with two
   ratcheted allowlists. Newly guarded: the **read offset** in drive setup (the
   control the rule was written for — it becomes cyanrip's `-s`), the drive
   combo on the main window, and the host-setup and uninstall result panes.
   `rip_progress` keeps its own append path deliberately: its pane sits in a
   non-current tab where Qt leaves `maximum()` stale, so it tracks follow-state
   across appends instead — a superset of the shared helper, and a test holds
   that claim true so the exemption cannot outlive its reason. Diagnostics and
   the file viewer `setPlainText` once and never append, so neither rule applies.

### Moved from `CLAUDE.md` (2026-09-26): Accessibility is a code convention — the convention in full

*Verbatim from `CLAUDE.md` at `f5305a7` (Code conventions, the accessibility bullet), moved here when that file was trimmed to its rules and pointers. Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section.*

**Accessibility is a code convention, not a polish pass — target WCAG 2.2 AA.** Full audit, the numbers, and what does *not* transfer from web guidance live in `docs/ux-design-principles.md` → *Conformance target*; enforcement is `tests/test_accessibility_standards.py`. The three that bite in code review: **(1) status is never colour alone** — every level carries a marker (`✓`/`⚠`/`ⓘ`) because ~8% of men have red/green CVD and a greyscale screenshot or a forced-colors theme drops hue entirely; **(2) no single-character keyboard shortcuts** — use `QKeySequence.StandardKey` or add a modifier, because a bare letter fires while a speech-input user is dictating (WCAG 2.1.4, the one the standards review names as most-often-missed); **(3) an explicit size is a size you own** — Qt's platform-style default is the user-agent exception, but `setFixedHeight(20)` forfeits it, so ours are held to a 24 px floor and 44 px for anything that commits. And the rule that generalises them: **a gesture must never change a value** — a scroll over a spin box that edits it is a data-integrity defect here, not an annoyance, because those controls are calibration that reaches cyanrip's argv and a nudged read offset rips the next disc wrong with a clean-looking log (`ui/scroll_guards.py`, 2026-08-13).

## Terms both projects use

**One name per thing, in the app, in our documents and in the fork's** (the
owner, 2026-12-04: *"be consistent on your wording vs what is in the app vs what
is in cyanrip fork, it should all align for everything"*). Where users see a
thing, the app's clearest on-screen word is its name; where an on-screen word
read wrong ("Tested build" for the approved build, beside "Build under test"),
the clearer one replaced it. Everything else says the same word: labels, the
User Guide, the rip report, log lines, our documents and our laps. The fork is
asked to hold the same list in its tree (our round 45 lap 1).

**The Avoid column is enforced.** `tests/test_terms_both_projects_use.py` parses
this table and refuses each avoided word in every string the app shows and every
live document; records keep what they said (sent laps, `docs/archive/`, the
session log, the CHANGELOG's released sections), and quotes and inline code are
quotes. A new row here is a new rule there. Program names (`PIN_UNDER_REVIEW`,
`drivecap.txt`, `HANDSHAKE-TEST-PIN`) are not words a reader is told, and keep
their spelling.

| Term | What it means | Where users see it | Avoid | The fork's word today |
|---|---|---|---|---|
| **approved build** | The cyanrip fork build this version of Platterpus installs and accepts by default: the one a closed handshake round approved (`fork_source.FORK_PIN`; `.41`, commit `178ed48`, approved by round 48 on 2026-12-29). | Help → About Platterpus (the *Approved build* row), the ripper offers, each rip report's ripper line | `tested build`, `default build`, `pinned build`, `approved pin`, `production pin` | "the pin", "approved pin" |
| **build under test** | The build an open handshake round is testing, before it is approved (`fork_source.PIN_UNDER_REVIEW`; `.41`, commit `178ed48`, in round 48, which approved it, so until round 49 names the next build it is the approved build too). This Platterpus accepts it, and a rip made with it records its ripper as not yet approved. | Help → About Platterpus (the *Build under test* row; status *Being tested, not approved yet*), the ripper offer (*still being tested*); test scripts name it with `expect-ripper-under-test` and `install-ripper (under-test)` (renamed outright on the owner's word of 2026-12-04, no old spelling kept) | `build under review`, `pin under review` | "build under review", "candidate" |
| **trial build** | A build both projects chose to gather the evidence a round's close needs, named in the protocol's `HANDSHAKE-TEST-PIN`: not a release, and never treated as one, though a close may make it the approved build (the protocol's §6a). None in use: from round 45 our laps put `none — no trial build` in that field and name the build under test in `HANDSHAKE-PIN-POLICY` (the fork's round 45 lap 5 S12, our lap 6). | Help → About Platterpus (status *Trial build, not a release*), the ripper offer, the rip report's approval line | `test pin`, `test build` | "test pin" until round 46, when protocol v13 renames it *trial build* in the shared files and splits it from the build under test (S-15) |
| **Full acceptance run** | The *Full acceptance* test at its Full size: the person's other discs, asked for by what the run needs and in any order (since 2026-12-19, TASKS R388), and the eject-button press first, while the person is there (since 2026-12-16, TASKS R362), then every section on the disc the run started with, alone, ending by itself; about 5 to 17 hours at the project test rig's recorded speed with every kind of disc it asks for (5 to 18 while a round tests a build other than the approved build, whose comparison sections then run; less with fewer) plus the time taken to change discs (the Run tests list works it out from the script, at the drive's own speed once it has one), and the one run that counts as evidence toward a version or a handshake close. *Standard acceptance* and *Quick acceptance* are its shorter cuts; *Full* alone is a run size. | Tools → Run tests… (the test list; *Not evidence: only the whole Full acceptance run is*) | `Full run`, `round's run` | "full run", "the round's run" |
| **Repeat rips** | The *Repeat rips ×5* test: five whole-disc rips on the defaults, every track verified in each, each track's CRC the same in all five. *The five-rip run* says the same. | Run tests (the test list) | — | "repeat rips" |
| **Disc census** | The *Disc census* test: what one disc declares, and the drive's read-speed cap with it, with no audio read. | Run tests (the test list) | — | "census" |
| **read-speed cap** | The fastest the drive says it will read, on its capabilities page (MODE SENSE 2Ah) and in GET PERFORMANCE. The drive moves it by itself; Platterpus never sets it. The tests that measure what moves it are *Read-speed cap* and *Read-speed cap, damaged disc* (called "Drive cap" until the owner's "Rename to 'Read-speed cap'" of 2026-12-04; their files keep the program names `drivecap.txt` and `drivecapdamaged.txt`). | Help → Report this drive (*Read-speed cap:*); Run tests (the *Read-speed cap* tests, the Drive tests and Damaged disc bundles, and the Full acceptance run's X and Z sections) | `read cap`, `speed cap`, `drive cap` | "read cap", "drive cap", "read-speed cap" |
| **tray lock** | cyanrip's `--lock-tray`: asking the drive to refuse to give up the disc while it reads; cyanrip says whether it holds in its *Tray lock:* line. | Help → Report this drive (*Tray lock:*), the rip log | — | "tray lock" |
| **secure re-read** | cyanrip's `-Z`: reading a track again until enough reads agree, reported in its *Secure re-read:* row. Settings → *Extra matching reads* sets how many must agree. | Settings, the rip plan, the rip log, the EAC-layout log | — | "secure re-read" |
| **securing pass** | Platterpus's second cyanrip run after the album pass: only the tracks that need it, each alone, with secure re-read on. A re-read is kept only when it is the better read. | The rip report, the EAC-layout log | — | "securing pass" |
| **AccurateRip** | The database of other people's rips that a rip is checked against, and its checksums. Spelt in full; the short spelling older builds printed is quoted in code only. | The disc and track panels, the rip report, the rip log | `Accurip` | "AccurateRip" in `.37`'s output; its README's `-f` row still says "AccuRip DB entry" |
| **rip report** | Platterpus's own report of one rip, rendered and as JSON, written into the album folder. | The rip pane, Report bundle | — | "the rip report" |
| **diagnostics record** | cyanrip's JSON file about one run of it, which `--diagnostics` asks for (`-j` until the fork's `.23`, which a build of today refuses). | The rip report (what became of each record) | — | "diagnostics record" |
| **report bundle** | The single file of one rip's logs, report and checks, never audio, that the rip pane's *Report bundle* button shows in its folder, ready to attach to a message. | The rip pane (*Report bundle*), Tools → Uninstall Platterpus… | `support bundle` | "bundle" |
| **test bundle** | The single file a test run leaves (*Send this one file*), carrying every rip's report bundle, the transcript and the run's report. | The message when Run tests or a test script finishes | `session bundle`, `acceptance bundle`, `evidence bundle`, `run bundle` | "the bundle" |
| **Setup & Updates** | Retired on 2026-12-14 (TASKS R348): each of its buttons is a menu item (Help → Check for updates…; Settings → Set up drive…, Change cyanrip build…, Run setup again…, Add app shortcut…; Tools → Check dependencies, Diagnose drive access…) and its status lines are Help → About Platterpus's *Setup* section. Menu paths are spelt as `ui/main_window.py` builds the menus, held by `tests/test_help_documents_the_menu.py` and `tests/test_window_map.py`. | Nowhere now | `Setup center` | "Setup & Updates" (in records before 0.7.137) |
| **Run tests** | The window at Tools → Run tests… (under Tools → Advanced ▸ until R348): the pre-built tests, combinations and test scripts. It replaced *Run acceptance test…* (TASKS R188); a path to that item is refused by the menu test above. | The Tools menu | — | "Run tests" |
| **burn** | Burn means writing a disc, and nothing else (the owner, 2026-11-11); held by `tests/test_burn_means_writing_a_disc.py`. | Nowhere: Platterpus writes no discs | — | the same rule |

## The bar for new features

Before a rip-related feature is "done," ask: does it make trust **more visible**,
keep the **safe path the default**, and explain failure in the **four layers**
(what / meaning / tried / next)? If a feature needs a wiki tour to use, it isn't
finished — put the explanation *in the product*.

---

*Last updated for Platterpus v0.7.144.*
