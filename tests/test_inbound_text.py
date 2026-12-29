"""Tests for :mod:`platterpus.inbound_text`, and the decoding policy it relies on.

**Why this exists.** Critical rule #12's inbound half said control characters and
NULs in the ripper's output are flagged and over-long lines bounded. The
2026-09-25 TASKS audit found no code doing it. Checking it found a second, worse
hole: every text-mode pipe that set no ``errors`` policy raised
``UnicodeDecodeError`` on the first byte that was not UTF-8, and a rip's read loop
then stopped reading the ripper altogether, with the line before the byte lost
as well. Eight of the fourteen text-mode reads had no policy, the rip itself among them. The sweep at the bottom keeps a
new one from arriving.

**And which encoding** (external review of 2026-10-27, item 3.3). The same pipes
named no ``encoding=``, so they decoded with the locale's: correct under UTF-8
and C/POSIX locales, silently garbled under a named non-UTF-8 one. Every
text-mode subprocess call now says ``encoding="utf-8"``, and a second sweep
keeps it so.
"""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

from hypothesis import example, given
from hypothesis import strategies as st

from platterpus import inbound_text
from platterpus.inbound_text import MAX_LINE_CHARS, Tally, screen_line, screen_text

_SRC = Path(inbound_text.__file__).resolve().parent


# --- the screen -------------------------------------------------------------


def test_clean_text_is_kept_verbatim() -> None:
    line = "Track 1 title: Café — «naïve» 日本語\tand a tab"
    screened = screen_line(line)
    assert screened.text == line
    assert not screened.flagged


def test_control_characters_become_visible_escapes_and_are_counted() -> None:
    screened = screen_line("before\x00after\x1b[2J\x7f\x85end\u2028")
    assert screened.text == "before\\x00after\\x1b[2J\\x7f\\x85end\\u2028"
    assert screened.control_chars == 5
    assert screened.flagged


def test_a_byte_that_was_not_utf8_is_counted_not_hidden() -> None:
    screened = screen_line("bad \ufffd byte")
    assert screened.text == "bad \ufffd byte"
    assert screened.undecodable == 1 and screened.flagged


def test_an_over_long_line_keeps_its_head_and_tail_and_says_what_went() -> None:
    """The tail matters: a tool's last words are where its error is."""
    line = "HEAD" + "x" * (MAX_LINE_CHARS * 3) + "the fatal message"
    screened = screen_line(line)
    assert screened.text.startswith("HEAD")
    assert screened.text.endswith("the fatal message")
    assert screened.elided_chars == len(line) - MAX_LINE_CHARS
    assert f"{screened.elided_chars} characters of this line elided" in screened.text
    assert len(screened.text) < MAX_LINE_CHARS + 100


def test_a_line_at_the_bound_is_not_touched() -> None:
    line = "y" * MAX_LINE_CHARS
    assert screen_line(line).text == line


def test_screen_text_keeps_line_structure_and_sums_counts() -> None:
    screened = screen_text("one\x00\ntwo\nthree\x1b")
    assert screened.text == "one\\x00\ntwo\nthree\\x1b"
    assert screened.control_chars == 2


def test_the_tally_says_nothing_about_clean_output_and_everything_about_the_rest() -> (
    None
):
    tally = Tally()
    tally.add(screen_line("clean"))
    assert tally.note() == ""
    tally.add(screen_line("a\x00b"))
    tally.add(screen_line("\ufffd"))
    tally.add(screen_line("z" * (MAX_LINE_CHARS + 10)))
    note = tally.note()
    assert note.startswith("[platterpus] 3 line(s) of this output were screened")
    assert "1 control character(s)" in note
    assert "1 byte(s) that were not UTF-8" in note
    assert "10 character(s) elided" in note


@given(st.text())
def test_screen_line_never_raises_and_leaves_nothing_invisible(line: str) -> None:
    screened = screen_line(line)
    assert not inbound_text._FLAGGED.search(screened.text)
    assert len(screened.text) <= 4 * MAX_LINE_CHARS + 200


@given(st.text(alphabet=st.characters(blacklist_categories=("Cc", "Zl", "Zp", "Cs"))))
def test_screen_line_changes_nothing_that_needs_no_change(line: str) -> None:
    """Everything else verbatim: the rule's other half, and the easier one to break."""
    screened = screen_line(line)
    assert screened.text == line
    assert screened.control_chars == 0


# --- progress redraws, folded before a capture is stored --------------------
#
# The 2026-11-03 Full run's section P3: each one-track rip printed about 898 KB
# of `progress - xx.xx%` redraws, and the transcript's head-and-tail bound cut
# the track block (CRC, loudness) out of the middle. The fold keeps the last
# state of each run and says how many it folded.


def _progress(track: int, count: int) -> list[str]:
    return [
        f"Ripping track {track}, progress - {i * 100 / count:.2f}%, ETA - 1s"
        for i in range(count)
    ]


def test_a_run_of_redraws_keeps_its_last_state_and_counts_the_rest() -> None:
    text = "\n".join(["banner", *_progress(1, 500), "Track 1 done"])
    folded = inbound_text.fold_progress(text)
    lines = folded.text.split("\n")
    assert folded.folded == 499
    assert lines[0] == "banner"
    assert lines[1] == inbound_text.FOLD_MARK.format(count=499)
    assert lines[2] == _progress(1, 500)[-1]
    assert lines[3] == "Track 1 done"


def test_two_tracks_runs_are_folded_apart() -> None:
    """Track 2's first update must not be folded into track 1's last one."""
    text = "\n".join([*_progress(1, 10), *_progress(2, 10)])
    folded = inbound_text.fold_progress(text)
    assert folded.folded == 18
    assert _progress(1, 10)[-1] in folded.text.split("\n")
    assert _progress(2, 10)[-1] in folded.text.split("\n")


def test_a_raw_carriage_return_inside_one_line_is_a_redraw_too() -> None:
    """A binary-mode capture keeps the `\\r`; a terminal shows the last segment."""
    text = "\r".join(_progress(3, 4)) + "\nend"
    folded = inbound_text.fold_progress(text)
    assert folded.folded == 3
    assert folded.text == (
        inbound_text.FOLD_MARK.format(count=3) + "\n" + _progress(3, 4)[-1] + "\nend"
    )
    assert "\r" not in folded.text


def test_text_with_no_redraws_comes_back_unchanged() -> None:
    text = "cyanrip 0.9.4\n\n  EAC CRC32:     B0D122E7\nprogress is not a number\n"
    assert inbound_text.fold_progress(text) == inbound_text.Folded(text=text)


def test_a_lone_progress_line_gets_no_marker() -> None:
    """A run of one folded nothing, so it must not claim it did."""
    line = _progress(1, 1)[0]
    assert inbound_text.fold_progress(line).text == line


@given(st.text())
def test_fold_progress_never_raises_and_never_grows_the_line_count(text: str) -> None:
    folded = inbound_text.fold_progress(text)
    # Each marker stands in for at least one folded line, so the fold can only
    # shorten the output or keep it, counted in lines (a raw `\r` splits a line).
    assert folded.folded >= 0
    assert len(folded.text.split("\n")) <= len(text.split("\n")) + folded.folded


# --- the decoding policy ----------------------------------------------------


def test_a_text_pipe_with_replace_survives_a_byte_that_is_not_utf8() -> None:
    """The mechanism the sweep below protects, run for real."""
    child = [
        sys.executable,
        "-c",
        "import sys; sys.stdout.buffer.write(b'before\\nbad \\xe9 byte\\nafter\\n')",
    ]
    proc = subprocess.Popen(
        child,
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )
    assert proc.stdout is not None
    lines = [line.rstrip("\n") for line in proc.stdout]
    proc.wait()
    assert lines == ["before", "bad \ufffd byte", "after"]
    assert screen_line(lines[1]).undecodable == 1


#: The subprocess functions that take ``encoding=``; passing it opens text mode too.
_SUBPROCESS_CALLS: frozenset[str] = frozenset(
    {"Popen", "run", "check_output", "check_call", "call"}
)


def _text_mode_calls(source: str) -> tuple[int, list[int]]:
    """``(text-mode calls found, lines of those with no errors policy)``.

    Text mode is ``text=True``, ``universal_newlines=True``, or ``encoding=`` on a
    subprocess call: each decodes the child's bytes, and each raises on a byte
    that does not decode unless ``errors=`` says otherwise.
    """
    found = 0
    missing: list[int] = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        keywords = {k.arg: k for k in node.keywords if k.arg}
        flag = keywords.get("text") or keywords.get("universal_newlines")
        func = node.func
        name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
        text_mode = (
            flag is not None
            and isinstance(flag.value, ast.Constant)
            and flag.value.value is True
        ) or (name in _SUBPROCESS_CALLS and "encoding" in keywords)
        if not text_mode:
            continue
        found += 1
        if "errors" not in keywords:
            missing.append(node.lineno)
    return found, missing


def test_every_text_mode_subprocess_read_says_what_to_do_with_a_bad_byte() -> None:
    """Without ``errors=``, one byte that is not UTF-8 raises and ends the read."""
    missing: list[str] = []
    found = 0
    for path in sorted(_SRC.rglob("*.py")):
        count, lines = _text_mode_calls(path.read_text(encoding="utf-8"))
        found += count
        missing += [f"{path.relative_to(_SRC)}:{line}" for line in lines]
    # Floor: 14 text-mode calls on 2026-09-25, eight of them with no policy.
    assert found >= 12, f"only {found} text-mode call(s) found; the sweep is blind"
    assert not missing, (
        'these text-mode reads set no errors policy; add errors="replace" so a '
        "byte that is not UTF-8 becomes U+FFFD instead of ending the read:\n  "
        + "\n  ".join(missing)
    )


def test_the_policy_sweep_fires_on_the_shape_it_refuses() -> None:
    bad = "import subprocess\nsubprocess.run(['x'], capture_output=True, text=True)\n"
    good = bad.replace("text=True", 'text=True, errors="replace"')
    assert _text_mode_calls(bad) == (1, [2])
    assert _text_mode_calls(good) == (1, [])
    by_encoding = "import subprocess\nsubprocess.run(['x'], encoding='utf-8')\n"
    assert _text_mode_calls(by_encoding) == (1, [2])


def _text_mode_subprocess_calls_without_encoding(source: str) -> tuple[int, list[int]]:
    """``(text-mode subprocess calls found, lines of those naming no encoding)``.

    A text-mode pipe with no ``encoding=`` decodes the child's bytes with the
    locale's encoding (``locale.getpreferredencoding``). Python 3.7+ switches to
    UTF-8 under the C/POSIX locale, so the exposure is a *named* non-UTF-8
    locale (``de_DE.ISO-8859-1``, say): there, every UTF-8 tag cyanrip prints
    would be decoded as Latin-1 and arrive as mojibake, and because Latin-1
    decodes every byte, ``errors="replace"`` would never fire and
    ``inbound_text`` would count nothing. The garbling would be silent.
    """
    found = 0
    missing: list[int] = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
        if name not in _SUBPROCESS_CALLS:
            continue
        keywords = {k.arg: k for k in node.keywords if k.arg}
        flag = keywords.get("text") or keywords.get("universal_newlines")
        if not (
            flag is not None
            and isinstance(flag.value, ast.Constant)
            and flag.value.value is True
        ):
            continue
        found += 1
        if "encoding" not in keywords:
            missing.append(node.lineno)
    return found, missing


def test_every_text_mode_subprocess_pipe_names_its_encoding() -> None:
    """External review of 2026-10-27, item 3.3: decode as UTF-8, never the locale."""
    missing: list[str] = []
    found = 0
    for path in sorted(_SRC.rglob("*.py")):
        count, lines = _text_mode_subprocess_calls_without_encoding(
            path.read_text(encoding="utf-8")
        )
        found += count
        missing += [f"{path.relative_to(_SRC)}:{line}" for line in lines]
    # Floor: 12 text-mode subprocess calls on 2026-10-27, none naming an encoding.
    assert found >= 10, f"only {found} text-mode subprocess call(s) found; blind"
    assert not missing, (
        'these text-mode subprocess calls decode with the locale; add encoding="utf-8" '
        "beside text=True so a non-UTF-8 locale cannot garble the output silently:\n  "
        + "\n  ".join(missing)
    )


#: The Python outside the package that CI or a release runs: the scripts, the
#: build helpers and the Claude-session hooks.
_REPO = _SRC.parent.parent
_OUTSIDE_SRC: tuple[str, ...] = ("scripts", "build", ".claude/hooks")


def test_every_text_mode_pipe_outside_src_names_its_encoding_too() -> None:
    """Follow-up review of 2026-10-27, item 5: 3.3 covered src only, and nine
    calls in scripts/ (two more in .claude/hooks) still decoded with the locale.
    The same rule, over the code CI and the release run."""
    missing: list[str] = []
    found = 0
    for root in _OUTSIDE_SRC:
        for path in sorted((_REPO / root).rglob("*.py")):
            count, lines = _text_mode_subprocess_calls_without_encoding(
                path.read_text(encoding="utf-8")
            )
            found += count
            missing += [f"{path.relative_to(_REPO)}:{line}" for line in lines]
    # Floor: 11 text-mode subprocess calls outside src on 2026-10-27.
    assert found >= 9, f"only {found} text-mode subprocess call(s) found; blind"
    assert not missing, (
        'these text-mode subprocess calls decode with the locale; add encoding="utf-8" '
        "beside text=True:\n  " + "\n  ".join(missing)
    )


def test_the_encoding_sweep_fires_on_the_shape_it_refuses() -> None:
    bad = (
        "import subprocess\n"
        "subprocess.run(['x'], capture_output=True, text=True, errors='replace')\n"
    )
    good = bad.replace("text=True", "text=True, encoding='utf-8'")
    assert _text_mode_subprocess_calls_without_encoding(bad) == (1, [2])
    assert _text_mode_subprocess_calls_without_encoding(good) == (1, [])
    # A call that is not a subprocess call is not this sweep's business.
    other = "screen(text=True)\n"
    assert _text_mode_subprocess_calls_without_encoding(other) == (0, [])


def test_a_utf8_pipe_reads_what_a_latin1_default_would_garble() -> None:
    """The mechanism, run for real: UTF-8 bytes from a child come back intact
    through `encoding="utf-8"`, and the same bytes decoded as Latin-1 (what the
    locale default does under a named ISO-8859-1 locale) are garbled with no
    U+FFFD for `inbound_text` to count."""
    child = [
        sys.executable,
        "-c",
        "import sys; sys.stdout.buffer.write('Café — 日本語\\n'.encode('utf-8'))",
    ]
    proc = subprocess.run(
        child,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    assert proc.stdout == "Café — 日本語\n"
    # And the same bytes read as Latin-1 (what a locale default would do under
    # a named ISO-8859-1 locale) are garbled without a single U+FFFD to flag it.
    raw = "Café — 日本語\n".encode()
    as_latin1 = raw.decode("latin-1", errors="replace")
    assert as_latin1 != proc.stdout and "\ufffd" not in as_latin1


def test_the_inbound_screen_and_the_outbound_rule_differ_only_in_tab() -> None:
    """Two definitions of "control character", one per direction of the seam.

    The inbound screen keeps tab (ordinary layout in a tool's output); the
    outbound rule refuses or replaces it in a tag or an argument. Apart from
    that they must agree, or a character one side flags would pass the other.
    Found unequal on 2026-09-25: the outbound rule missed C1 and U+2028/2029.
    """
    from platterpus.settings_validation import is_control_char

    for code in range(0x110000):
        ch = chr(code)
        flagged_in = bool(inbound_text._FLAGGED.match(ch))
        assert flagged_in == (is_control_char(ch) and ch != "\t"), hex(code)


@given(value=st.text(max_size=80), limit=st.integers(1, 40))
@example(value="0" * 21 + "\x1f" * 5, limit=40)
def test_a_stored_text_reads_back_as_itself(value: str, limit: int) -> None:
    """Saved and read again it is the same text, however often. The example is the one
    that failed: 26 characters, 41 once its five control characters are escapes."""
    once = inbound_text.stored_text(value, limit)
    assert len(once) <= limit
    assert inbound_text.stored_text(once, limit) == once
    assert inbound_text._FLAGGED.search(once) is None


def test_a_stored_value_that_is_no_text_is_empty() -> None:
    values: tuple[object, ...] = (None, 7, True, ["a"], {"a": 1})
    assert [inbound_text.stored_text(v, 9) for v in values] == [""] * 5
