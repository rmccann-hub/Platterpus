"""No captured tool output, and no value quoted into a log record, is cut at the head alone.

**The defect, measured.** Round 30's closing run (2026-10-06) saved
``cd-paranoia -A``'s output to the run folder so the 137-sector figure in the
transcript could be checked. The file was exactly 2,000 bytes. The adapter kept
``text.strip()[:2000]``, cd-paranoia prints its seek timings first and its cache
verdict last, so the saved text stopped inside the timings and never reached
the figure it was the evidence for. Nothing said so: the file looked complete.

The rule it broke is CLAUDE.md's *diagnostic completeness* convention: where
output must be bounded, keep the head AND the tail and mark any elision with a
count, because *a silent truncation reads as completeness*. The fix was one
line. The rule is enforced here across the codebase rather than at the place it
was learned (``docs/testing.md`` §5.o), and fourteen more head-only cuts were
fixed with it, every one of them now bounded by
:func:`platterpus.diagnostics.bounded_chars` or ``bounded_output``.

**The population, and what it is NOT.** A head-only slice ``x[:N]`` is refused
in two places, where it is a cut of something a dependency said:

* the value of a ``raw_output=`` keyword (the field every probe result uses for
  what the tool printed), and
* anywhere inside the arguments of a ``log.<level>(...)`` call.

A slice elsewhere was not judged until 2026-12-28, and that let eleven through
(TASKS R473): a failed ``cyanrip`` call logged its first 600 characters because the
cut stood on the line ABOVE the log call; the text a report embeds kept its first
512 KB, so three filed reports lost the end of the ripper's output. So the second
half of this file judges EVERY sizeable head-only cut in the program:
:data:`_JUDGED` names each with what it cuts, a function that keeps the end too
passes by itself, and a new one fails until somebody has said which it is.
"""

from __future__ import annotations

import ast
from collections import Counter
from pathlib import Path
from typing import Final

SRC: Final[Path] = Path(__file__).resolve().parents[1] / "src" / "platterpus"

_LOG_METHODS: Final[frozenset[str]] = frozenset(
    {"debug", "info", "warning", "error", "exception", "critical"}
)
_LOGGER_NAMES: Final[frozenset[str]] = frozenset(
    {"log", "logger", "logging", "_log", "_logger", "LOG"}
)

#: Floors on the population, measured 2026-10-06: 10 ``raw_output=`` keywords and
#: 725 logging calls. Well under both, so ordinary refactoring does not trip
#: them, and far above zero, so a broken walk cannot pass by finding nothing.
_MIN_RAW_OUTPUT_SITES: Final[int] = 8
_MIN_LOG_CALLS: Final[int] = 500

#: Head-only slices that are allowed to stay, each with the reason. Keyed by
#: (module, the slice's source text) with a count, not a line number, so an
#: unrelated edit does not churn it. A TWO-WAY ratchet: a new site fails, and an
#: entry that no longer matches fails too, so the list can only shrink.
_ALLOWED: Final[dict[tuple[str, str], tuple[int, str]]] = {
    ("drive_control.py", "argv[:1]"): (
        2,
        "a LIST head: the program name of the command being skipped, not a "
        "cut of anything the program printed.",
    ),
    ("rip_files.py", "excluded[:10]"): (
        1,
        "a list of file NAMES, already marked ', …' and counted by the "
        "`len(excluded)` argument beside it.",
    ),
    ("rip_files.py", "missing[:10]"): (
        1,
        "a list of file NAMES, already marked ', …' and counted by the "
        "`len(missing)` argument beside it.",
    ),
}


def _is_head_only_slice(node: ast.AST) -> bool:
    """``x[:N]``: an upper bound and nothing else."""
    return (
        isinstance(node, ast.Subscript)
        and isinstance(node.slice, ast.Slice)
        and node.slice.lower is None
        and node.slice.upper is not None
        and node.slice.step is None
    )


def _is_log_call(node: ast.Call) -> bool:
    func = node.func
    return (
        isinstance(func, ast.Attribute)
        and func.attr in _LOG_METHODS
        and isinstance(func.value, ast.Name)
        and func.value.id in _LOGGER_NAMES
    )


def _scan(tree: ast.AST) -> tuple[int, int, list[tuple[int, str]]]:
    """(raw_output sites, log calls, head-only cuts found) for one module."""
    raw_sites = 0
    log_calls = 0
    cuts: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        for keyword in node.keywords:
            if keyword.arg == "raw_output":
                raw_sites += 1
                if _is_head_only_slice(keyword.value):
                    cuts.append((node.lineno, ast.unparse(keyword.value)))
        if _is_log_call(node):
            log_calls += 1
            for argument in node.args:
                for inner in ast.walk(argument):
                    if _is_head_only_slice(inner):
                        cuts.append((node.lineno, ast.unparse(inner)))
    return raw_sites, log_calls, cuts


def _sweep() -> tuple[int, int, dict[tuple[str, str], list[int]]]:
    raw_total = 0
    log_total = 0
    found: dict[tuple[str, str], list[int]] = {}
    for path in sorted(SRC.rglob("*.py")):
        rel = path.relative_to(SRC).as_posix()
        raw_sites, log_calls, cuts = _scan(ast.parse(path.read_text("utf-8")))
        raw_total += raw_sites
        log_total += log_calls
        for line, text in cuts:
            found.setdefault((rel, text), []).append(line)
    return raw_total, log_total, found


def test_the_sweep_examines_a_real_population() -> None:
    """Can this check be satisfied by finding nothing? Not with a floor."""
    raw_total, log_total, _found = _sweep()
    assert raw_total >= _MIN_RAW_OUTPUT_SITES, raw_total
    assert log_total >= _MIN_LOG_CALLS, log_total


def test_no_captured_output_is_cut_at_the_head_alone() -> None:
    _raw, _log, found = _sweep()
    refused = [
        f"{rel}:{lines[0]}: `{text}` x{len(lines)}"
        for (rel, text), lines in sorted(found.items())
        if len(lines) > _ALLOWED.get((rel, text), (0, ""))[0]
    ]
    assert not refused, (
        "a head-only cut of dependency output drops the END, which is where a "
        "tool says what went wrong (and where cd-paranoia prints its verdict). "
        "Use `diagnostics.bounded_chars(text, head=, tail=)` for one line or "
        "`diagnostics.bounded_output(text)` for many:\n  " + "\n  ".join(refused)
    )


def test_every_allowance_still_matches_what_it_excuses() -> None:
    """The other half of the ratchet: a fixed site must leave the list."""
    _raw, _log, found = _sweep()
    counts = Counter({key: len(lines) for key, lines in found.items()})
    stale = [
        f"{rel}: `{text}` allows {allowed}, found {counts.get((rel, text), 0)}"
        for (rel, text), (allowed, _why) in _ALLOWED.items()
        if counts.get((rel, text), 0) != allowed
    ]
    assert not stale, "shrink the allowance to what is there:\n  " + "\n  ".join(stale)


def test_the_detector_sees_both_shapes_it_refuses() -> None:
    """The detector itself, on planted code: a pass must mean it looked."""
    planted = ast.parse(
        "def f(output, text):\n"
        "    log.warning('x %r', text[:80])\n"
        "    log.info('y %r', bounded(text))\n"
        "    return Result(raw_output=output[:2000])\n"
    )
    raw_sites, log_calls, cuts = _scan(planted)
    assert (raw_sites, log_calls) == (1, 2)
    assert [text for _line, text in cuts] == ["text[:80]", "output[:2000]"]


# --- Every other head-only cut in the program, judged one by one --------------------
#
# The owner, 2026-12-28: "do you include these tests to look for similar errors, or
# errors in the same family?" The first half above is one shape in two places. This
# half is the family: any slice that keeps the start of something and is long enough
# to be a cut of words rather than a prefix.

#: The shortest constant bound that is judged. Below it a slice is a prefix (a hash's
#: first characters, a date), not a cut of something a tool said.
_SIZEABLE: Final[int] = 60

_LIST: Final[str] = (
    "the first few of a list, with the rest counted or bounded on purpose"
)
_FIELD: Final[str] = "one short field of a record we or cyanrip wrote, bounded as input"
_WIDTH: Final[str] = "a format's own fixed width or limit, not a cut of what was said"
_SNIFF: Final[str] = "the first bytes, read to learn what kind of file it is"
_COUNTED: Final[str] = "one line, the cut counted or marked beside it"
_WHOLE_ELSEWHERE: Final[str] = "marked, and the whole text is named or logged beside it"
_ONE_LINE: Final[str] = "one line its own pattern matched, under a third of the bound"

#: ``(module, function, the slice's source)`` -> why keeping only the start is right.
#: A two-way list, like :data:`_ALLOWED`: a new cut fails until it is judged here (or
#: keeps the end as well), and an entry whose cut has gone fails too.
_JUDGED: Final[dict[tuple[str, str, str], str]] = {
    ("rebuilt_track.py", "seconds_text", "seconds[:_NAMED]"): _LIST,
    ("uiscript/two_rips.py", "_places", "spans[:_RUNS_NAMED]"): _LIST,
    ("adapters/accuraterip_offsets.py", "_load_user_csv", "line[:120]"): _COUNTED,
    ("adapters/ctdb_submit.py", "parse_submit_answer", "raw[:_MAX_ANSWER_BYTES]"): (
        "the bound on how much of an answer is read at all; what is shown of it keeps "
        "both ends"
    ),
    ("adapters/hdcd_detect.py", "parse_hdcd_output", "raw[:1000]"): _ONE_LINE,
    ("adapters/musicbrainz_client.py", "_text", "value[:MAX_TEXT_CHARS]"): _FIELD,
    (
        "adapters/musicbrainz_client.py",
        "_with_movement_totals",
        "parents[:MAX_PARENT_LOOKUPS]",
    ): _LIST,
    (
        "adapters/musicbrainz_client.py",
        "releases_by_barcode",
        "repr(forms)[:200]",
    ): _FIELD,
    (
        "adapters/rip_backend.py",
        "ripper_failure_words",
        "new[:_MAX_NEXT_STEPS]",
    ): _LIST,
    ("cancel_cause.py", "_clean", "detail[:_MAX_DETAIL]"): _COUNTED,
    ("cancel_rescue.py", "_listed", "names[:_HOLDERS_NAMED]"): _LIST,
    ("chase_log_tally.py", "_one", "said[:_REASON_CHARS]"): _WHOLE_ELSEWHERE,
    ("ctdb/differences.py", "track_differences", "places[:MAX_PLACES_SHOWN]"): _LIST,
    ("ctdb/localise.py", "candidates", "chosen[:MAX_ENTRIES]"): _LIST,
    ("ctdb/submission.py", "form_fields", "sub.syndromes[:PARITY_SAMPLE_NPAR]"): _WIDTH,
    ("ctdb/submission_names.py", "ctdb_drive_name", "text[:VENDOR_WIDTH]"): _WIDTH,
    ("deps/step_engine.py", "console_argv", "arg[:_CONSOLE_ARG_HEAD]"): (
        _WHOLE_ELSEWHERE
    ),
    ("disc_identity.py", "_judge", "text[:_QUOTE_LIMIT]"): _FIELD,
    ("disc_image.py", "_short", "stem.encode('utf-8')[:_NAME_BYTES]"): _WIDTH,
    (
        "drive_control.py",
        "describe_process",
        "''.join((ch for ch in name.strip() if ch.isprintable()))[:64]",
    ): _FIELD,
    ("drive_declarations.py", "_text", "value[:200]"): _FIELD,
    (
        "drive_declared_compare.py",
        "_positions",
        "differ[:MAX_POSITIONS_NAMED]",
    ): _LIST,
    (
        "drive_profile_store.py",
        "_profile_from_dict",
        "str(raw.get('cache_defeat_probe', '') or '')[:80]",
    ): _FIELD,
    ("drive_review.py", "validate_review", "because_raw[:_MAX_REASONS]"): _LIST,
    ("drive_review.py", "validate_review", "items_raw[:_MAX_ITEMS]"): _LIST,
    ("drive_setup_record.py", "drive_key", "key[:_MAX_KEY_CHARS]"): _FIELD,
    (
        "error_positions.py",
        "_position",
        "inbound_text.screen_line(kind).text[:MAX_KIND_CHARS]",
    ): _FIELD,
    ("error_positions.py", "_reported_sentence", "lsns[:_SENTENCE_LSNS]"): _LIST,
    ("evidence_bundle.py", "build_bundle", "data[:_MAGIC_SNIFF_BYTES]"): _SNIFF,
    ("failed_reads_report.py", "findings", "lsns[:_SENTENCE_LSNS]"): _LIST,
    ("isrc_provenance.py", "_value", "text[:MAX_VALUE_CHARS]"): _COUNTED,
    ("old_rip/cue.py", "parse_cue", "text[:MAX_CUE_CHARS]"): (
        "the bound on how much of somebody's cue file is parsed at all"
    ),
    ("parity.py", "decode_log_bytes", "raw[:256]"): _SNIFF,
    ("parity.py", "shown_line", "shown[:_SHOWN_LINE_CHARS]"): _COUNTED,
    (
        "parsers/lrclib_reply.py",
        "screen_name",
        "_WHITESPACE_RUN.sub(' ', cleaned).strip()[:MAX_NAME_CHARS]",
    ): _FIELD,
    (
        "read_offset_check.py",
        "check_read_offset",
        "drive[:_MAX_BANNER_CHARS]",
    ): _FIELD,
    ("record_block_crcs.py", "parse_block_crcs", "value[:MAX_BLOCKS]"): _LIST,
    ("record_drive_declared.py", "_mode_sense", "label[:_MAX_LABEL_CHARS]"): _FIELD,
    ("record_drive_declared.py", "_mode_sense", "value[:MAX_PAGE_CONTROLS]"): _LIST,
    ("record_failed_reads.py", "_c2_read", "raw[:C2_FLAGGED_MAX]"): _LIST,
    ("record_failed_reads.py", "_failed_read", "raw_reason[:_REASON_CHARS]"): _FIELD,
    ("record_track_v11.py", "_bounded", "text[:MAX_VALUE_CHARS]"): _COUNTED,
    ("record_track_v17.py", "_stopped_on_request", "text[:MAX_VALUE_CHARS]"): _COUNTED,
    ("record_vendor_settings.py", "_text", "value[:_MAX_TEXT]"): _FIELD,
    ("record_vendor_settings.py", "decode_pioneer_f4", "raw[:F4_BLOCK_BYTES]"): _WIDTH,
    ("release_query.py", "_refuse", "shown[:_LOGGED_CHARS]"): (
        "what the user typed themselves, marked as cut"
    ),
    ("rip_health.py", "health_findings", "lines[:_QUOTED_LINES]"): _LIST,
    ("rip_log_tally.py", "_without_log_reason", "said[:_REASON_CHARS]"): (
        _WHOLE_ELSEWHERE
    ),
    ("rip_report.py", "_ctdb_repair", "words[:_MAX_REPAIR_WORDS]"): _LIST,
    ("ripper_ending.py", "_label", "text[:MAX_LABEL_CHARS]"): _COUNTED,
    ("submit_url_toc.py", "toc_from_submit_url", "values[0][:80]"): _FIELD,
    (
        "ui/dialogs/file_viewer.py",
        "read_text_bounded",
        "data[:_MAX_VIEW_BYTES]",
    ): _WHOLE_ELSEWHERE,
    ("ui/find_release_dialog.py", "_on_candidates", "_COLUMNS[:FIT_COLUMN]"): _LIST,
    (
        "uiscript/applog_verbs.py",
        "_sigterm_world_detail",
        "evidence[:APP_LOG_LINES_SHOWN]",
    ): _LIST,
    (
        "uiscript/condition_grading.py",
        "cache_probe_value",
        "value[:_CACHE_KEEP]",
    ): _COUNTED,
    ("uiscript/folder_files_verbs.py", "_names", "names[:_NAMES_SHOWN]"): _LIST,
    (
        "uiscript/locked_eject.py",
        "disc_stop_line",
        "line.strip()[:_MAX_LINE_CHARS]",
    ): _ONE_LINE,
    ("uiscript/locked_eject.py", "lock_line", "text[:_MAX_LINE_CHARS]"): _ONE_LINE,
    (
        "uiscript/locked_eject_record.py",
        "_medium_reads",
        "rows[:MAX_TRACK_ROWS]",
    ): _LIST,
    ("uiscript/locked_eject_record.py", "load_records", "paths[:MAX_RECORDS]"): _LIST,
    (
        "uiscript/locked_eject_record.py",
        "record_paths",
        "tuple((p for p in listed if isinstance(p, Path)))[:MAX_RECORDS]",
    ): _LIST,
    (
        "uiscript/pregap_grading.py",
        "_read_gap_lines",
        "fragment.strip()[:80]",
    ): _FIELD,
    ("uiscript/pregap_grading.py", "_short", "disc_id[:_DISC_ID_SHOWN]"): _FIELD,
    ("uiscript/read_paths.py", "find_file", "matches[:_NAMES_SHOWN]"): _LIST,
    ("uiscript/script.py", "parse", "lines[:MAX_LINES]"): _LIST,
    ("uiscript/script.py", "parse", "raw[:120]"): (
        "a line of the person's own script, whose line number is beside it"
    ),
    ("uiscript/section_results.py", "_lines_text", "numbers[:_MOST_LINES]"): _LIST,
    (
        "uiscript/unanswered_dialog_guard.py",
        "_in_answer_to",
        "asked.strip()[:200]",
    ): _FIELD,
    (
        "uiscript/walkthrough_verbs.py",
        "_do_callout",
        "sorted(set(seen))[:_LABELS_NAMED_ON_A_MISS]",
    ): _LIST,
    ("unreadable_words.py", "_values", "seen[:_MAX_NAMED]"): _LIST,
    ("update_attestation.py", "_candidates", "lines[:_MAX_CANDIDATES]"): _LIST,
    (
        "verification_gates.py",
        "bounded_reason",
        "line[:_MAX_REASON_CHARS]",
    ): _COUNTED,
    (
        "workers/mb_search_worker.py",
        "_queue_fits",
        "[s.mbid for s in found if s.total_discs > 1 or s.track_count is None or "
        "self._disc_track_count <= 0 or (s.track_count == self._disc_track_count)]"
        "[:FIT_FETCHES]",
    ): _LIST,
    ("written_whole.py", "status_clause", "paths[:_STATUS_PATHS]"): _LIST,
}

#: The least of them there must be, judged or not: 71 on 2026-12-28.
_MIN_SIZEABLE_CUTS: Final[int] = 50


def _is_sizeable(node: ast.Subscript) -> bool:
    """Whether a head-only slice is bounded by a named limit or a large number."""
    assert isinstance(node.slice, ast.Slice)
    upper = node.slice.upper
    if isinstance(upper, ast.Constant):
        return isinstance(upper.value, int) and upper.value >= _SIZEABLE
    name = (
        upper.id
        if isinstance(upper, ast.Name)
        else upper.attr
        if isinstance(upper, ast.Attribute)
        else ""
    )
    return name.strip("_").isupper()


def _keeps_an_end(node: ast.AST) -> bool:
    """``x[-N:]``: the end of something, which a head beside it is the other half of."""
    return (
        isinstance(node, ast.Subscript)
        and isinstance(node.slice, ast.Slice)
        and isinstance(node.slice.lower, ast.UnaryOp)
        and node.slice.upper is None
    )


def _sizeable_cuts(tree: ast.AST) -> list[tuple[str, str]]:
    """``(function, slice)`` for each sizeable cut whose function keeps no end."""
    out: list[tuple[str, str]] = []
    for function in ast.walk(tree):
        if not isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
            continue
        nodes = list(ast.walk(function))
        if any(_keeps_an_end(node) for node in nodes):
            continue
        out += [
            (function.name, ast.unparse(node))
            for node in nodes
            if isinstance(node, ast.Subscript)
            and _is_head_only_slice(node)
            and _is_sizeable(node)
        ]
    return out


def _every_sizeable_cut() -> set[tuple[str, str, str]]:
    return {
        (path.relative_to(SRC).as_posix(), function, text)
        for path in sorted(SRC.rglob("*.py"))
        for function, text in _sizeable_cuts(ast.parse(path.read_text("utf-8")))
    }


def test_every_sizeable_cut_keeps_the_end_too_or_has_been_judged() -> None:
    found = _every_sizeable_cut()
    assert len(found) >= _MIN_SIZEABLE_CUTS, "floor: the sweep found too few cuts"
    unjudged = sorted(found - _JUDGED.keys())
    assert not unjudged, (
        "these keep only the START of something. If it is what a tool, a server or a "
        "file said, the part that explains a failure is at the END: use "
        "`diagnostics.bounded_chars` or `bounded_output`. If the start alone is "
        "right, say why in _JUDGED:\n  " + "\n  ".join(map(str, unjudged))
    )
    gone = sorted(_JUDGED.keys() - found)
    assert not gone, "judged, and no longer there:\n  " + "\n  ".join(map(str, gone))


def test_the_sweep_sees_the_cut_that_the_log_check_missed() -> None:
    """The shape that got through: the cut on the line above the log call."""
    planted = ast.parse(
        "def missed(output):\n"
        "    detail = output.strip()[:600] or '(no output)'\n"
        "    log.warning('it said %s', detail)\n"
        "def both(output):\n"
        "    return output[:300] + output[-300:]\n"
        "def prefix(digest):\n"
        "    return digest[:12]\n"
        "def named(data):\n"
        "    return data[:MAX_BYTES]\n"
    )
    assert _sizeable_cuts(planted) == [
        ("missed", "output.strip()[:600]"),
        ("named", "data[:MAX_BYTES]"),
    ]
