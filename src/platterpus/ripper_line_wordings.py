# SPDX-License-Identifier: GPL-3.0-only
"""The lines cyanrip's ``.37`` rewords, each read in its new form AND its old one.

**Why both forms.** ``.37`` (``cyanrip@a815ed3``) rewords about a dozen lines a
person reads (the fork's round 44 lap 3, S20 to S35; lap 5, S5 to S9). Our pinned
ripper stays at ``.35`` until round 44 closes, and the app and the ripper update
apart, so every reader takes both forms with one meaning (our lap 4 S9).

**What this module answers: what KIND of line is this?** Asked of each line by
the rip worker and the log parser, both through
:func:`platterpus.parsers.cyanrip_log.is_ripper_error_line`, BEFORE the
published-inventory matcher (:mod:`platterpus.ripper_error_lines`), which knows
what cyanrip CAN print but not what means failure. ``.37`` says some old
"errors" plainly as expected conditions, and opens its stop notice with
``Stopping``, a forward-tolerance fatal prefix. The kinds:

* :data:`KIND_EXPECTED`, never a failure: AccurateRip has no entry, cover art not
  looked up under ``-N``, no audio tracks to look up (S24, S25);
* :data:`KIND_DIAGNOSTIC`, part of a failure's diagnosis: a failed lookup, the
  offset search giving up, the open failure's cause (S20), the overwrite refusal
  (S33), the second Ctrl-C's immediate quit (S30);
* :data:`KIND_WARNING`, the rip went on: a naming-scheme tag with no value (S29),
  a tray lock not released (lap 5 S5);
* :data:`KIND_STOP_NOTICE`: the first stop signal's notice (S30), and ``.39``'s
  notice of a repeated one (round 46 lap 1 S6), never a failure.

**One deliberate change to the old form's reading.** ``.35``'s ``Unable to get
AccuRIP DB data: missing entry!`` matched the ``Unable to`` prefix, so a clean rip
of a disc AccurateRip lacks read "the ripper printed 1 error line although its
summary reads Ripping errors: 0" (``rip_health``). Read alike with ``.37``'s
``AccurateRip has no entry for this disc.``, it is an expected condition; the
disc-level ``AccurateRip:`` row, which the verdict reads, already says so.

Patterns are anchored at column 0 and bounded; sources are cited where each line
is defined. Pure, Qt-free, never raises.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final

#: An expected condition: not a failure, and not shown as one.
KIND_EXPECTED: Final[str] = "expected"
#: Part of a failure's diagnosis: shown as the ripper's own sentence.
KIND_DIAGNOSTIC: Final[str] = "diagnostic"
#: The rip went on; shown with the rip's messages as a warning.
KIND_WARNING: Final[str] = "warning"
#: The first stop signal's notice: the ripper was asked to stop.
KIND_STOP_NOTICE: Final[str] = "stop_notice"

#: What one ``%s`` may stand for (a path, a libcurl or ffmpeg error, a group).
_VALUE: Final[str] = r"[^\n]{1,400}"

#: The first stop signal's notice in each form, exactly as the reader is given it
#: (the leading ``\r\n`` of the single ``write(2)`` ends the redraw line before it).
#: ``.35``/``.36``: ``cyanrip@52bde2d:src/cyanrip_main.c:2712``.
QUIT_NOTICE_OLD: Final[str] = "Trying to quit"
#: ``.37`` (S30): ``cyanrip@a815ed3:src/cyanrip_main.c:3410-3411``.
QUIT_NOTICE_NEW: Final[str] = (
    "Stopping after this read; press Ctrl-C again to quit at once, which leaves "
    "the log unfinished."
)
#: Both, old first. A reader of the stop notice compares a stripped line with these.
QUIT_NOTICES: Final[tuple[str, ...]] = (QUIT_NOTICE_OLD, QUIT_NOTICE_NEW)
#: ``.39`` (the fork's round 46 lap 1 S6): a repeated SIGTERM or SIGHUP while the
#: first stop runs is the same request again, said on standard output, and the
#: stop goes on to its footer, record and exit 143, where ``.38`` died of the
#: signal; only a second Ctrl-C still quits at once.
#: ``cyanrip@598772e6:src/cyanrip_main.c:3705-3708``.
REPEATED_STOP_NOTICE: Final[str] = (
    "Still stopping after this read: a repeated stop signal asks the same; only a "
    "second Ctrl-C quits at once."
)

#: ``.40``'s last line where a run ended before the disc was set up and no ``-j``
#: record was asked for (the fork's round 47 lap 1 S8, their US-81).
#: ``cyanrip@9559c6fd:src/cyanrip_main.c:976-978``.
REPORT_WITH_RECORD: Final[str] = (
    "To report this, run the same command again with --diagnostics FILE added: the "
    "file records what the drive answered."
)
#: What does that inside Platterpus, said beside cyanrip's own sentence, because
#: the person never typed the command it speaks of (KDD-17, no terminal needed).
REPORT_WITH_RECORD_HERE: Final[str] = (
    "in Platterpus, Settings → Set up drive… asks the drive the same and keeps the "
    "file, which every report bundle carries"
)

#: The second signal's notice, before ``_exit(1)``: ``.35``'s
#: ``cyanrip@52bde2d:src/cyanrip_main.c:2709`` and ``.37``'s
#: ``cyanrip@a815ed3:src/cyanrip_main.c:3406``.
FORCE_QUIT_NOTICES: Final[tuple[str, ...]] = (
    "Force quitting",
    "Quitting at once; the log is not finished.",
)


#: `.42`'s two lines of a failed last step, by file (the fork's round 48 lap 9 S7):
#: `cyanrip@132256ae:src/cyanrip_encode.c:1830-1834`, `Unable to write F again with its final
#: tags: E; it is whole without them`, or `; it may not be whole`, which only a name
#: that is a link or a device can give, since that one is written over in place.
FINAL_TAGS_NOT_WRITTEN: Final[re.Pattern[str]] = re.compile(
    r"^Unable to write (?P<path>[^\n]{1,4096}) again with its final tags: "
    r"(?P<reason>[^\n;]{1,300}); "
    r"(?P<whole>it is whole without them|it may not be whole)\s*$"
)

#: `.42` names a file whose own write failed as it happens, at column 0, above the block
#: of the next track to end (`cyanrip@132256ae:src/cyanrip_encode.c:1562`), so a log that
#: stops there names it too. The closing block's `    not written whole:` is as it was.
#: What an emptied file's path is followed by is `written_whole.EMPTIED_MARK`.
NOT_WRITTEN_WHOLE_AT_ONCE: Final[re.Pattern[str]] = re.compile(
    r"^Not written whole: (?P<path>\S[^\n]{0,8190})$"
)


@dataclass(frozen=True)
class Wording:
    """One reworded line in one form: its name, its kind and its pattern."""

    #: What the line is, the same for both forms of it (``accuraterip_no_entry``).
    name: str
    kind: str
    #: ``old`` (``.35``/``.36``) or ``new`` (``.37``).
    form: str
    pattern: re.Pattern[str]


def _line(text: str) -> re.Pattern[str]:
    """A whole line, exactly ``text``, trailing blanks allowed."""
    return re.compile(rf"^{re.escape(text)}\s*$")


def _prefixed(text: str) -> re.Pattern[str]:
    """A line that opens with ``text`` and carries a bounded value after it."""
    return re.compile(rf"^{re.escape(text)}{_VALUE}$")


#: The overwrite refusal (S33, lap 5 S6), in each of its four stages: the path,
#: then what was read when the run stopped, then the shared advice. Exit 64.
#: ``cyanrip@a815ed3:src/cyanrip_main.c:387`` (``nothing was read``, the log and
#: cue sheet; ``no track was read``, every track and cover art), ``:2268`` and
#: ``src/cyanrip_encode.c:1618`` (``the rip stops at this track``) and
#: ``src/coverart.c:88`` (``the rip stops here``).
_OVERWRITE_REFUSAL: Final[re.Pattern[str]] = re.compile(
    r"^(?P<path>[^\n]{1,4096}?) already exists and this rip would overwrite it; "
    r"(?P<stage>nothing was read|no track was read|the rip stops at this track"
    r"|the rip stops here)\. Pass --overwrite-existing to replace it, or choose "
    r"another folder with -D\.\s*$"
)
#: Two tracks whose files have one name (`.43`, the fork's US-114, our round 48 lap 10
#: S18): refused before anything is read (``cyanrip@af55cdef:src/cyanrip_main.c:709``),
#: or at the second file where only the track's own read gives the name its ISRC
#: (``src/cyanrip_encode.c:2027``). Exit 64. Up to `.42` it was a warning, and the
#: second track was written over the first.
_SHARED_NAME_REFUSAL: Final[re.Pattern[str]] = re.compile(
    r"^(?:Tracks (?P<first>\d{1,3}) and (?P<second>\d{1,3}) would both be written to "
    r"(?P<path>[^\n]{1,4096}?); no track was read"
    r"|(?P<later>\S[^\n]{0,4095}?) is the file of a track ripped before this one; the "
    r"rip stops at this track)\. Put \{track\} in the naming scheme with -F, so that "
    r"each has a name of its own\.\s{0,8}$"
)
#: The same, where the name has the track's number and a link in the folder still makes
#: the two one file (``cyanrip@0f99de9d:src/cyanrip_encode.c:2031``, round 49 lap 1 S19).
_LINKED_NAME_REFUSAL: Final[re.Pattern[str]] = re.compile(
    r"^\S[^\n]{0,4095}? is the file of a track ripped before this one, by a link; the "
    r"rip stops at this track\. Remove the link, or choose another folder with "
    r"-D\.\s{0,8}$"
)
#: The naming-scheme warning (S29): ``cyanrip@a815ed3:src/naming.c:347-348``.
_NAMING_SCHEME: Final[re.Pattern[str]] = re.compile(
    r"^Naming scheme: \{(?P<tag>[^{}\n]{1,200})\} has no value in this rip\'s "
    r'tags, so it is written as "(?P=tag)"\.\s*$'
)

#: Every line this module knows, old and new forms side by side.
_WORDINGS: Final[tuple[Wording, ...]] = (
    # --- S24: AccurateRip holds no entry for the disc (an expected condition)
    # `cyanrip@52bde2d:src/accurip.c:362,396,410` / `cyanrip@a815ed3:src/accurip.c:377,421,435`
    Wording(
        "accuraterip_no_entry",
        KIND_EXPECTED,
        "old",
        _line("Unable to get AccuRIP DB data: missing entry!"),
    ),
    Wording(
        "accuraterip_no_entry",
        KIND_EXPECTED,
        "new",
        _line("AccurateRip has no entry for this disc."),
    ),
    # --- S24: cover art not looked up (every rip under -N; we fetch our own)
    # `cyanrip@52bde2d:src/coverart.c:484` / `cyanrip@a815ed3:src/coverart.c:540`
    Wording(
        "cover_art_not_looked_up",
        KIND_EXPECTED,
        "old",
        re.compile(r"^[^\n]{0,200}cannot search Cover Art DB!\s*$"),
    ),
    Wording(
        "cover_art_not_looked_up",
        KIND_EXPECTED,
        "new",
        _line("Cover art not looked up: no MusicBrainz release ID."),
    ),
    # --- S25: a disc with no audio tracks is not looked up
    # `cyanrip@52bde2d:src/accurip.c:299` / `cyanrip@a815ed3:src/accurip.c:303`
    Wording(
        "accuraterip_no_audio_tracks",
        KIND_EXPECTED,
        "old",
        _line("Disc has no audio tracks, skipping AccuRIP DB!"),
    ),
    Wording(
        "accuraterip_no_audio_tracks",
        KIND_EXPECTED,
        "new",
        _line("AccurateRip not looked up: the disc has no audio tracks."),
    ),
    # --- S25: the lookup failed (a diagnosis; the old forms matched `Unable to`)
    # `cyanrip@52bde2d:src/accurip.c:354-424` / `cyanrip@a815ed3:src/accurip.c:312-449`
    Wording(
        "accuraterip_lookup_failed",
        KIND_DIAGNOSTIC,
        "old",
        re.compile(
            rf"^(?:Unable to (?:get|read) AccuRIP DB data: {_VALUE}"
            r"|AccuRIP DB data error, got unexpected number of bytes!\s*)$"
        ),
    ),
    Wording(
        "accuraterip_lookup_failed",
        KIND_DIAGNOSTIC,
        "new",
        _prefixed("AccurateRip lookup failed: "),
    ),
    # --- S25: the offset search found no track AccurateRip holds
    # `cyanrip@52bde2d:src/cyanrip_main.c:1215` / `cyanrip@a815ed3:src/cyanrip_main.c:1686`
    Wording(
        "offset_search_no_entry",
        KIND_DIAGNOSTIC,
        "old",
        _line("No track had AccuRip entry, cannot find offset!"),
    ),
    Wording(
        "offset_search_no_entry",
        KIND_DIAGNOSTIC,
        "new",
        _line("No track has an AccurateRip entry, so the offset cannot be found."),
    ),
    # --- S20: the cause and next step after a failed open (new lines; the line
    # before each, `No device specified ...` / `Unable to open device: <path>`,
    # is unchanged and already a diagnostic). `cyanrip@a815ed3:src/cyanrip_main.c:
    # 723` (no drive), `:328-332` (open(2)'s answer), `:352-355` (the group).
    Wording(
        "open_failure_cause",
        KIND_DIAGNOSTIC,
        "new",
        _line(
            "libcdio found no CD drive; connect one, or name it with -d, for "
            "example -d /dev/sr0."
        ),
    ),
    Wording("open_failure_cause", KIND_DIAGNOSTIC, "new", _prefixed("open(2) of ")),
    Wording(
        "open_failure_cause",
        KIND_DIAGNOSTIC,
        "new",
        re.compile(
            r"^[^\n]{1,1024}? belongs to group [^\n]{1,200}, and this user is not "
            r"in it\.\s*$"
        ),
    ),
    # --- `.38` (round 45 lap 9 S11, their US-62): after a `.toc`'s refusal and
    # `open(2) of <path>: succeeded, so the refusal is libcdio's ...`, the next
    # step, for a `.toc` outside the current folder with libcdio 2.4.0 or older
    # (`cyanrip@6366c078:src/cyanrip_main.c:704-706`). A diagnostic like the
    # lines above it, so the rip worker appends it to the failure hint whole,
    # in cyanrip's own words; before this row it matched no fatal pattern and
    # the person never saw the step that fixes the refusal.
    Wording(
        "open_failure_cause",
        KIND_DIAGNOSTIC,
        "new",
        # A literal, not built from `_VALUE`, so `tests/test_regex_bounded_time.py`
        # times it: two bounded values between fixed text, anchored at both ends.
        re.compile(
            r"^libcdio opens the files a \.toc names relative to the current folder, "
            r"not the \.toc's own: change to [^\n]{1,400}, then run cyanrip again with "
            r"-d [^\n]{1,400}\.\s*$"
        ),
    ),
    # --- The next step after a set-up that failed past the open. The first two are
    # `.38`'s (their US-62), published in P5 and so already diagnostics; named here
    # so the person is shown them beside the line they explain, not only the
    # report. The third is `.40`'s (round 47 lap 1 S8, their US-81), under `Unable
    # to init cddap context!`, the one of these failures that had no next step.
    # `cyanrip@9559c6fd:src/cyanrip_main.c:1129-1131,1189-1191,1091-1093`
    Wording(
        "open_failure_cause",
        KIND_DIAGNOSTIC,
        "new",
        _line(
            "libcdio-paranoia could not open the disc for reading: check that a disc "
            "is in the drive and has finished loading, then run cyanrip again."
        ),
    ),
    Wording(
        "open_failure_cause",
        KIND_DIAGNOSTIC,
        "new",
        _line(
            "libcdio-paranoia could not be set up to read this disc: run cyanrip "
            "again, and if this repeats, try the disc in another drive."
        ),
    ),
    Wording(
        "open_failure_cause",
        KIND_DIAGNOSTIC,
        "new",
        _line(
            "libcdio-paranoia does not take this for a CD drive it can read audio "
            "from: check that -d names the CD drive, for example -d /dev/sr0, then "
            "run cyanrip again."
        ),
    ),
    # --- `.40` (round 47 lap 1 S8): the last line of a run that ended between the
    # drive's open and the disc's set-up with no record asked for. Every rip of ours
    # asks for one, so the app meets it on a disc read (`-I`), where
    # `failure_words` says what does the same here.
    # `cyanrip@9559c6fd:src/cyanrip_main.c:976-978`
    Wording("report_with_record", KIND_DIAGNOSTIC, "new", _line(REPORT_WITH_RECORD)),
    # --- S33 / lap 5 S6: the overwrite refusal, a refusal at exit 64
    Wording("overwrite_refusal", KIND_DIAGNOSTIC, "new", _OVERWRITE_REFUSAL),
    # `.43`: two tracks whose files have one name; the rip has ended.
    Wording("shared_name_refusal", KIND_DIAGNOSTIC, "new", _SHARED_NAME_REFUSAL),
    Wording("linked_name_refusal", KIND_DIAGNOSTIC, "new", _LINKED_NAME_REFUSAL),
    # --- S30: the second Ctrl-C quits at once (parity with `Force quitting`,
    # which the published inventory carries and so has always read as a fatal)
    Wording("force_quit", KIND_DIAGNOSTIC, "old", _line(FORCE_QUIT_NOTICES[0])),
    Wording("force_quit", KIND_DIAGNOSTIC, "new", _line(FORCE_QUIT_NOTICES[1])),
    # --- S30: the first stop signal's notice, never a failure
    Wording("quit_notice", KIND_STOP_NOTICE, "old", _line(QUIT_NOTICE_OLD)),
    Wording("quit_notice", KIND_STOP_NOTICE, "new", _line(QUIT_NOTICE_NEW)),
    # --- `.39` (round 46 lap 1 S6): a repeated stop signal, the same request
    # again, never a failure; no old form, since `.38` died of it unannounced
    Wording(
        "repeated_stop_notice", KIND_STOP_NOTICE, "new", _line(REPEATED_STOP_NOTICE)
    ),
    # --- S29: a naming-scheme tag with no value; the rip goes on
    Wording("naming_scheme_tag_missing", KIND_WARNING, "new", _NAMING_SCHEME),
    # --- lap 5 S5: the tray lock not released at exit; the rip has ended
    # `cyanrip@a815ed3:src/cyanrip_main.c:260-262`
    Wording(
        "tray_lock_not_released",
        KIND_WARNING,
        "new",
        re.compile(
            rf'^Unable to release the tray lock: libcdio returned "{_VALUE}"; the '
            r"tray may stay shut until the drive is closed or reset\s*$"
        ),
    ),
    # --- `.42` (round 48 lap 9 S7): the file's second writing, with the tags only the
    # end knows, failed. The rip exits 1 for it, so it is that exit's diagnosis; its
    # own ending says whether the audio is whole.
    Wording("final_tags_not_written", KIND_DIAGNOSTIC, "new", FINAL_TAGS_NOT_WRITTEN),
    # `.42` as built again: a file damaged by its own write, named when it happens.
    Wording(
        "not_written_whole_at_once",
        KIND_DIAGNOSTIC,
        "new",
        NOT_WRITTEN_WHOLE_AT_ONCE,
    ),
)


def classify(line: object) -> Wording | None:
    """The reworded line ``line`` is, in either form, or ``None``. Never raises.

    Matched as the reader holds it, trailing newline allowed, leading blanks
    kept: every line here prints at column 0, so an indented (echoed) copy is not.
    """
    if not isinstance(line, str) or not line or len(line) > 8192:
        return None
    text = line.rstrip("\r\n")
    for wording in _WORDINGS:
        if wording.pattern.match(text):
            return wording
    return None


def kind_of(line: object) -> str:
    """The kind of ``line`` (a ``KIND_*`` value), or ``""``. Never raises."""
    wording = classify(line)
    return wording.kind if wording is not None else ""


def is_quit_notice(line: object) -> bool:
    """True for the first stop signal's notice in either form. Never raises."""
    return isinstance(line, str) and line.strip() in QUIT_NOTICES


def is_open_failure_cause(line: object) -> bool:
    """True for one of S20's lines after a failed open. Never raises."""
    wording = classify(line)
    return wording is not None and wording.name == "open_failure_cause"


def is_report_with_record(line: object) -> bool:
    """True for ``.40``'s *To report this* line. Never raises."""
    wording = classify(line)
    return wording is not None and wording.name == "report_with_record"


@dataclass(frozen=True)
class OverwriteRefusal:
    """cyanrip's refusal to overwrite a file already there (S33, lap 5 S6)."""

    #: The file it would have overwritten, as cyanrip printed it (escaped).
    path: str
    #: What was read when it stopped: ``nothing was read``, ``no track was read``,
    #: ``the rip stops at this track`` or ``the rip stops here``.
    stage: str
    #: The ripper's whole sentence, for the person to read.
    sentence: str


def overwrite_refusal(line: object) -> OverwriteRefusal | None:
    """The overwrite refusal ``line`` states, or ``None``. Never raises."""
    if not isinstance(line, str) or len(line) > 8192:
        return None
    text = line.rstrip("\r\n")
    match = _OVERWRITE_REFUSAL.match(text)
    if match is None:
        return None
    return OverwriteRefusal(match.group("path"), match.group("stage"), text.strip())


def is_shared_name_refusal(line: object) -> bool:
    """True for ``.43``'s refusal of two tracks with one file name. Never raises."""
    wording = classify(line)
    return wording is not None and wording.name == "shared_name_refusal"


def is_linked_name_refusal(line: object) -> bool:
    """True for ``.43``'s refusal of a file that is another's by a link. Never raises."""
    wording = classify(line)
    return wording is not None and wording.name == "linked_name_refusal"


def naming_scheme_tag(line: object) -> str | None:
    """The tag S29's warning names, or ``None`` for any other line. Never raises."""
    if not isinstance(line, str) or len(line) > 8192:
        return None
    match = _NAMING_SCHEME.match(line.rstrip("\r\n"))
    return match.group("tag") if match is not None else None
