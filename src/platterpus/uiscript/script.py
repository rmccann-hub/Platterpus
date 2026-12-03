"""The parser: script text in, a list of steps out, and it never raises.

A script is **external input** — pasted by a human, or copied out of a chat
window with whatever quoting survived the trip. ``CLAUDE.md``'s rule applies
literally: *validate every input, visibly, and to the log*. So a malformed line
does not raise and does not get silently skipped; it becomes a :class:`Step` that
carries its own error, keeps its line number, and renders in the transcript as a
reported failure at the line the user can see. A parser that throws on line 12 of
a 60-line batch destroys the other 59 results, which for an unattended run is the
whole session.

**Quoting.** Values routinely contain spaces and em dashes
(``FLAC — lossless archival master (recommended)``), so double quotes group a
value. Everything else is whitespace-split. An unterminated quote is reported
against its line rather than swallowing the rest of the file.

**``~`` is expanded, quoted or not** — see :func:`expand_home`. This is the one
place the language deliberately differs from a shell, and the difference exists
because the case that actually occurs is a path that needs *both*.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

from platterpus.uiscript.verbs import VERBS, Verb

#: Longest script we will parse, in lines. A pasted script is human-written; a
#: hundred thousand lines is a paste accident or a stress attempt, and either way
#: the honest response is to say so rather than to spend a minute parsing it.
#: 4000 since 2026-11-11, was 2000: the committed Full run passed 2000 when
#: round 39's five-rip section R was added (about 2,070 lines), and a limit the
#: project's own acceptance test cannot fit under guards nothing.
MAX_LINES: int = 4000

#: Longest single line. Same reasoning; also bounds the tokeniser's work.
MAX_LINE_CHARS: int = 4000

#: Matches a double-quoted run (allowing an escaped quote) or a bare word.
#: Bounded quantifiers per the project's regex rule — an unbounded `[^"]*` inside
#: an alternation is the classic backtracking shape, and this file parses
#: attacker-shaped input by construction.
_TOKEN = re.compile(r'"((?:[^"\\]|\\.){0,4000})"|(\S{1,4000})')


@dataclass(frozen=True)
class Step:
    """One parsed line, valid or not.

    An invalid step is still a step: it holds its ``line_no`` and its ``error``
    so the transcript can point at the line the user typed. ``verb`` is empty
    when the line could not be resolved to one.
    """

    line_no: int
    source: str
    verb: str = ""
    args: tuple[str, ...] = field(default_factory=tuple)
    error: str = ""
    #: The rest of the line after the verb, EXACTLY as typed — comment stripped,
    #: ends trimmed, and nothing else touched. Quotes survive here because they
    #: were never grouping characters in this half.
    #:
    #: Tokenising is lossy on purpose (it is what makes `"a b"` one value), and
    #: for a verb whose argument is *text to match against a tool's output* that
    #: loss is a hole in the language. The cyanrip fork hit it: their C3 needed
    #: to assert cyanrip's own message, `Missing "=" in track metadata`, and
    #: every spelling they could write was unmatchable — the quotes were consumed
    #: before the comparison. They reported it as *"a gap in the language, not in
    #: the test"*, and that is exactly right.
    raw_tail: str = ""

    @property
    def ok(self) -> bool:
        """True when this step can be executed."""
        return not self.error and bool(self.verb)

    @property
    def spec(self) -> Verb | None:
        """The vocabulary entry, or ``None`` for an unparsed line."""
        return VERBS.get(self.verb)

    def joined(self, start: int = 0) -> str:
        """Arguments from ``start`` re-joined with single spaces.

        For the free-text tails (``log``, ``album``) where the split
        into tokens was only ever a parsing detail.
        """
        return " ".join(self.args[start:])


def _tokenise(text: str) -> tuple[list[str], str]:
    """Split one line into tokens. Returns ``(tokens, error)``.

    Never raises. An unterminated quote is an error string, not an exception,
    because it must be attributed to its own line.
    """
    if text.count('"') % 2:
        return [], "unterminated quote"
    tokens: list[str] = []
    for match in _TOKEN.finditer(text):
        quoted, bare = match.group(1), match.group(2)
        if quoted is not None:
            tokens.append(quoted.replace('\\"', '"').replace("\\\\", "\\"))
        elif bare is not None:
            tokens.append(bare)
    return tokens, ""


def expand_home(token: str) -> str:
    """Expand a leading ``~/`` (or a lone ``~``) to the running user's home.

    **Why the language does this at all.** A script is written by a person who
    just came from a terminal, and every path they know is spelled ``~/Music/…``.
    Nothing else in this pipeline expands it: the token is handed to the ripper
    as-is, and a tool asked to open a file literally named ``~/Music/…`` fails —
    with a *plausible* error. That is the dangerous part. The cyanrip fork's
    round-8 ``--verify-log`` test asserts only ``expect-exit 1``, so "refused a
    foreign log" (what it means to prove) and "could not open that path" (what it
    would actually have proved) are the same green tick. A check satisfied by the
    wrong thing.

    **Why quoted tokens expand too, unlike a shell.** In bash ``"~/x"`` stays
    literal. Following that here would break the exact case that produced this
    function — a path containing *both* a home reference and spaces, which is
    every real album folder under ``~/Music``. The operator would quote it to
    survive the tokeniser and lose the expansion in the same move, with no error
    either time. Quoting in this language means "this is one value", nothing more.

    ``~user/`` is deliberately **not** supported: an unattended rig script runs as
    one person, and a silent fallback for an unknown user is a worse answer than
    a path that visibly fails. Never raises — ``os.path.expanduser`` returns its
    input unchanged when ``$HOME`` cannot be resolved, and so do we.
    """
    if token != "~" and not token.startswith("~/"):
        return token
    try:
        return os.path.expanduser(token)
    except (OSError, RuntimeError, KeyError):  # pragma: no cover — defensive
        return token


def _strip_comment(line: str) -> str:
    """Remove a trailing ``#`` comment, respecting quotes.

    A naive ``line.split("#")`` would cut a value containing a hash — and album
    titles do (``"Greatest Hits #2"``), which is exactly the sort of value this
    language is used to set.
    """
    in_quote = False
    for index, char in enumerate(line):
        if char == '"':
            in_quote = not in_quote
        elif char == "#" and not in_quote:
            return line[:index]
    return line


def parse(text: str) -> list[Step]:
    """Parse a whole script. Never raises.

    Blank lines and comment-only lines produce no step — they are formatting, and
    a transcript full of "line 4: blank, OK" helps nobody. Everything else
    produces exactly one step, valid or not, so the transcript's step count
    matches the user's mental model of "commands I wrote".
    """
    steps: list[Step] = []
    lines = text.splitlines()
    truncated = len(lines) > MAX_LINES
    for number, raw in enumerate(lines[:MAX_LINES], start=1):
        if len(raw) > MAX_LINE_CHARS:
            steps.append(
                Step(
                    number,
                    raw[:120] + "…",
                    error=f"line is {len(raw)} characters; the limit is "
                    f"{MAX_LINE_CHARS}",
                )
            )
            continue
        body = _strip_comment(raw).strip()
        if not body:
            continue
        tokens, error = _tokenise(body)
        if error:
            steps.append(Step(number, body, error=error))
            continue
        if not tokens:
            continue
        name = tokens[0].lower()
        spec = VERBS.get(name)
        if spec is None:
            steps.append(
                Step(
                    number,
                    body,
                    error=f"unknown command '{tokens[0]}' — see the reference below",
                )
            )
            continue
        args = tuple(tokens[1:])
        # The verbatim tail, for the match verbs. Split on the FIRST run of
        # whitespace after the verb as it appears in the stripped body, so the
        # verb's own spelling (any case) is removed and nothing else is. Cut at
        # the end of the verb AS TYPED: a quoted `"log"` is longer than its
        # token, and cutting by the token's length left `g" ` in the tail.
        typed_verb = _TOKEN.match(body)
        raw_tail = body[typed_verb.end() if typed_verb else len(tokens[0]) :].strip()
        if spec.takes_paths:
            # Per verb, not per token: the free-text verbs carry messages and
            # match patterns, and rewriting one of those would quietly turn an
            # assertion into a different assertion. `Verb.takes_paths` is where a
            # reader can see the whole set at once.
            args = tuple(expand_home(arg) for arg in args)
        arity = spec.arity_problem(len(args))
        if arity:
            steps.append(
                Step(number, body, verb=name, args=args, error=arity, raw_tail=raw_tail)
            )
            continue
        steps.append(Step(number, body, verb=name, args=args, raw_tail=raw_tail))
    if truncated:
        steps.append(
            Step(
                MAX_LINES + 1,
                "(rest of script)",
                error=f"script is longer than {MAX_LINES} lines; the rest was "
                "not parsed",
            )
        )
    return steps


#: In a ``cyanrip`` step, the drive's read offset — the one ``set-drive-offset``
#: set — expanded when the step runs. A typed number is right for one drive only.
OFFSET_PLACEHOLDER: str = "(offset)"


def expand_offset(args: list[str], offset: int) -> list[str]:
    """``args`` with :data:`OFFSET_PLACEHOLDER` replaced by ``offset``."""
    return [arg.replace(OFFSET_PLACEHOLDER, str(offset)) for arg in args]


#: In a ``cyanrip`` step, the number of the disc's last track, read from the
#: track table when the step runs (round 35: the fork's lap 1 S17 item 3 asks for
#: one ``-O`` read of the last track, and a typed number is right for one disc).
LAST_TRACK_PLACEHOLDER: str = "(lasttrack)"


def expand_last_track(args: list[str], last_track: int) -> list[str]:
    """``args`` with :data:`LAST_TRACK_PLACEHOLDER` replaced by ``last_track``."""
    return [arg.replace(LAST_TRACK_PLACEHOLDER, str(last_track)) for arg in args]


#: In a ``cyanrip`` step, the selected drive's device path, read from the drive
#: picker when the step runs: the drive the app's own rips pass as ``-d``. Without
#: it a scripted rip reads cyanrip's default drive, which on a machine with two
#: drives is not necessarily the one the run set the offset for (the 2026-11-03
#: review, C7).
DEVICE_PLACEHOLDER: str = "(device)"


def device_problem(device: str) -> str:
    """Why ``device`` cannot be sent as ``-d``, or ``""`` when it can.

    Absolute, because cyanrip would read a value starting with ``-`` as a flag;
    no whitespace, because no device node has any and one would be a mis-read
    picker. Control characters are the passthrough sanitiser's to refuse.
    """
    if not device.startswith("/"):
        return f"the selected drive's device {device!r} is not an absolute path"
    if any(ch.isspace() for ch in device) or len(device) > 4096:
        return f"the selected drive's device {device!r} is not a device path"
    return ""


def expand_device(args: list[str], device: str) -> list[str]:
    """``args`` with :data:`DEVICE_PLACEHOLDER` replaced by ``device``."""
    return [arg.replace(DEVICE_PLACEHOLDER, device) for arg in args]


#: In a ``cyanrip`` step, a WHOLE argument that expands to the two words every app
#: rip sends to name its caller: ``--consumer platterpus/<version>``. Whole-word,
#: because it can expand to nothing (a build that does not accept the flag).
CONSUMER_PLACEHOLDER: str = "(consumer)"
#: In a ``cyanrip`` step, a whole argument that expands to the two words every app
#: rip sends for cyanrip's machine-readable record: ``--diagnostics <unique>.json``.
DIAGNOSTICS_PLACEHOLDER: str = "(diagnostics)"


def expand_identity(args: list[str], *, build_tag: str) -> tuple[list[str], list[str]]:
    """``args`` with the two identity placeholders expanded, and a note per gap.

    **Why placeholders and not typed flags** (the fork's round 32 lap 9 S9: the
    acceptance script's pre-emphasis rips called cyanrip directly, so their logs
    read ``Consumer: not identified`` and they wrote no record). A script cannot
    type ``platterpus/0.7.104``: the version moves every release, and a stale one
    would be recorded in an archival log as the program that made it. So the words
    come from the SAME functions the app's rip argv builder calls
    (``consumer_args_for_build``, ``diagnostics_args_for_build``), under the same gates, and
    a script line cannot send what an app rip would not.

    ``build_tag`` is the ripper build the run has seen. An unknown or older build
    gets no ``--consumer`` — the app's fail-safe direction, since cyanrip exits
    non-zero on an option it does not know — and the returned note says so, so
    the omission is recorded beside the step rather than silent.
    """
    from platterpus.adapters.cyanrip_backend import (
        consumer_args_for_build,
        diagnostics_args_for_build,
    )

    out: list[str] = []
    notes: list[str] = []
    for arg in args:
        if arg == CONSUMER_PLACEHOLDER:
            words = consumer_args_for_build(build_tag)
            if not words:
                notes.append(
                    f"{CONSUMER_PLACEHOLDER} sent nothing: the ripper build "
                    f"{build_tag or '(not determined)'} is not one known to accept "
                    "--consumer, so this log will not name its caller"
                )
            out += words
        elif arg == DIAGNOSTICS_PLACEHOLDER:
            words = diagnostics_args_for_build(build_tag)
            if not words:
                notes.append(
                    f"{DIAGNOSTICS_PLACEHOLDER} sent nothing: the ripper build "
                    f"{build_tag} is not the Platterpus fork, and a build that is "
                    "not refuses --diagnostics, so this step writes no -j record"
                )
            out += words
        else:
            out.append(arg)
    # `(lock-tray)` / `(read-c2)`: `.37`'s flags, for a build that lists them.
    from platterpus.uiscript.gated_flags import expand_gated_flags

    out, gated_notes = expand_gated_flags(out, build_tag=build_tag)
    return out, notes + gated_notes


def args_as_preflight_sees_them(args: list[str]) -> list[str]:
    """The argv the sanitiser judges BEFORE the run, when no offset is known yet.

    The offset placeholder stands in as ``0``, a valid offset, the device one as
    ``/dev/sr0``, and the last-track one as ``1``, a valid track, so the rest of the line is
    still checked; the real value is range-checked when the step runs, by the same
    sanitiser, on the expanded argv. One function, so the runner's preflight and
    the committed-script sweep cannot judge a line two different ways.

    The identity placeholders expand as they would for the production build, so
    the consumer tag itself is judged by the chokepoint before the run too.
    """
    from platterpus.deps.fork_source import FORK_EXPECTED_BUILD_TAG

    expanded = expand_device(expand_last_track(expand_offset(args, 0), 1), "/dev/sr0")
    return expand_identity(expanded, build_tag=FORK_EXPECTED_BUILD_TAG)[0]


def sanitise_cyanrip_args(args: list[str]) -> str | None:
    """Refuse a scripted cyanrip argv that would be unsafe or unattended-hostile.

    Returns a human-readable reason, or ``None`` when the argv may run.

    **Why this exists at all.** The application's own rip argv passes through
    :func:`platterpus.adapters.cyanrip_backend.assert_metadata_lookup_disabled` —
    one chokepoint, which refuses any argv lacking ``-N``. A scripted
    ``cyanrip …`` verb is a **straight passthrough that bypasses it**, so the
    protection has to be re-established here or the script surface is a hole in a
    rule the rest of the codebase enforces. (Found by the maintainer asking the
    right architectural question: *"does all pass through platterpus to cyanrip
    (filtered), or do any do a straight pass to cyanrip bypassing platterpus?"*
    The answer was the second one, and the verb as first written was a bug.)

    Three checks, each for a named failure:

    1. **A rip invocation must carry ``-N``**, delegating the judgement to the
       real chokepoint rather than restating its rule — a second copy of a
       safety check is a second thing to drift. Probe invocations
       (:data:`~platterpus.uiscript.verbs.PROBE_FLAGS`) are exempt because they
       never reach the metadata path.
    2. **No argument may contain a newline or a NUL.** We never use a shell, so
       this is not injection — it is *log forgery*: cyanrip writes its argv into
       an archival log, and a newline could fabricate a second line in a document
       whose whole purpose is being trustworthy evidence.
    3. **Bounded count and length**, so a paste accident cannot build a
       multi-megabyte command line.
    """
    # `RipError` comes from `rip_backend` (the ABC that defines it), not from
    # `cyanrip_backend` which merely re-exports it. Importing it from the
    # re-exporter is what mypy's no-implicit-reexport flags, and it is right to:
    # the chokepoint is a cyanrip concern, the exception type is the backend
    # contract, and taking each from its own home keeps that distinction visible.
    from platterpus.adapters.cyanrip_backend import assert_metadata_lookup_disabled
    from platterpus.adapters.rip_backend import RipError
    from platterpus.settings_validation import is_control_char
    from platterpus.uiscript.verbs import FILE_ONLY_FLAGS, PROBE_FLAGS

    if len(args) > 64:
        return f"{len(args)} arguments is not a command line; the limit is 64"
    for arg in args:
        if len(arg) > 4000:
            return f"an argument is {len(arg)} characters; the limit is 4000"
        # Any control character or line separator, not just `\n`, `\r` and NUL:
        # a vertical tab, form feed, record separator, NEL or U+2028 also starts a
        # new line in a viewer (`str.splitlines` breaks at all of them), so the old
        # three-character test let a forged log line through (TASKS E12,
        # 2026-09-25). One definition, shared with the app's own argv chokepoint.
        if any(is_control_char(ch) for ch in arg):
            return (
                "refusing an argument containing a control character or line "
                f"break: {arg!r} — cyanrip writes its argv into an archival log, "
                "and a line break could forge a second line in it"
            )

    # ALL, not ANY. `any` made one probe flag anywhere exempt the WHOLE command
    # line, so `cyanrip -v -d /dev/sr0 -o flac` was waved through as "a probe" —
    # a full rip of the inserted disc with MusicBrainz lookup enabled, which is
    # the unattended interactive-prompt hang this function exists to prevent.
    # A probe is a property of the entire argv: every argument must be one.
    if args and all(arg in PROBE_FLAGS for arg in args):
        return None  # a probe: prints and exits, never looks up metadata

    # A read-a-file-and-report invocation: exactly the flag and its one operand,
    # nothing else. The shape is checked, not just the flag — `--verify-log x -d
    # /dev/sr0` must stay refused, and an exemption keyed on "contains the flag"
    # is the same `any`-instead-of-`all` mistake one level up. The application's
    # own `ripper_log_verify` adapter builds precisely this argv, without `-N`,
    # once per rip; refusing it from a script meant the script surface could not
    # test what the product does.
    if len(args) == 2 and args[0] in FILE_ONLY_FLAGS and not args[1].startswith("-"):
        return None

    try:
        assert_metadata_lookup_disabled(["cyanrip", *args])
    except RipError as exc:
        return str(exc)
    from platterpus.adapters.drive_flags_args import read_c2_problem

    return read_c2_problem(args) or None  # cyanrip refuses it alone (exit 64)
