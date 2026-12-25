"""Every `parametrize` over a COMPUTED population must have a floor beside it.

**The defect this exists to prevent, measured rather than imagined.**
`@pytest.mark.parametrize("path", _ui_modules())` generates one case per module.
When the population is empty it generates *no cases* — and under this repo's
config (`addopts = "-q --strict-markers"`, no `empty_parameter_set_mark`) pytest
reports `1 skipped` and exits **0**. So a sweep can go completely blind while the
suite stays green.

That is `CLAUDE.md`'s *"can this check be satisfied by finding nothing?"* rule, and
on 2026-08-20 an audit found the one place in this 200-file suite where it was
unanswered: `test_gui_thread_discipline.py`'s sweep for blocking calls on the GUI
thread — guarding a rule the project says was **written in blood**, bitten three
times. Its two meta-tests proved the *detector* worked on a planted file; neither
said anything about the real population, so both would have stayed green while the
sweep examined nothing.

**Why a registry rather than a clever detector.** Recognising "this module also
contains a floor assertion" from the AST means pattern-matching a comparison,
which is the kind of check that passes for the wrong reason — this repo has a
recorded detector that looked for a *mention* of a thread rather than a *call*
that stops it and passed against its own bug. So each dynamic site names its floor
test explicitly, and this file verifies the named test **exists** and is **not
itself parametrized** — because a floor inside the parametrized function is
skipped along with it, which is the whole structural trap.

The registry is a **two-way ratchet**, the same shape as
`test_ripper_spawn_sites_are_enumerated.py`: a new dynamic parametrize fails until
it is registered, and a stale entry fails too, so the list cannot quietly describe
a suite that has moved on.
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Final

TESTS_DIR: Final[Path] = Path(__file__).resolve().parent

#: Floor on this file's own sweep. 200 test modules today; a bar well under that
#: catches a broken glob without tripping on ordinary consolidation. Without it,
#: this test would be the very thing it polices.
_MIN_TEST_MODULES: Final[int] = 150

#: Prefix marking a registry entry that argues no floor is needed, rather than
#: naming one. Kept as a constant so the two places that read it cannot drift.
_NO_FLOOR: Final[str] = "NO FLOOR NEEDED:"

#: Every `parametrize` whose values are COMPUTED, mapped to the unparametrized
#: test in the same module that floors its population.
#:
#: To add an entry you must add a floor test; that is the point. If a population
#: genuinely cannot be floored, say why here in place of a test name — but a
#: population that cannot state a minimum is usually one nobody has counted.
_FLOORED_DYNAMIC_SWEEPS: Final[dict[str, str]] = {
    # TASKS R432 (2026-12-25): one test per window a script can open and close.
    "test_uiscript_open_close_verbs.py::test_the_table_names_the_window_each_target_really_opens": (
        "test_every_openable_window_is_in_the_table_or_named_as_the_exception"
    ),
    # TASKS R406 (2026-12-24): one test per screen, theme and text size, so no
    # test carries the whole matrix; the floor counts the matrix.
    "test_ui_conformance.py::test_every_window_passes_every_rule_in_every_condition": (
        "test_the_matrix_has_every_condition"
    ),
    # The fork's round 47 lap 1 S5 (2026-12-23): every form of `.40`'s `Lock at
    # exit:`, a table whose floor counts its six rows.
    "test_round47_dot40_lines.py::test_each_form_is_read_in_the_closing_block": (
        "test_every_form_the_source_can_print_is_in_the_table"
    ),
    # TASKS R392 (2026-12-19): no word of a maximal rip argv names a home, over
    # every build we gate a flag on; one floor test counts them.
    "test_stop_this_track.py::test_no_word_of_a_maximal_rip_argv_names_a_home": (
        "test_the_maximal_argv_sweep_covers_every_gated_build"
    ),
    # TASKS R225 (2026-12-16): the WCAG pixel measurements, over the palettes
    # measured; one floor test counts them.
    "test_accessibility_standards.py::test_a_marked_fields_border_is_3_to_1_against_both_sides": (
        "test_the_measured_palettes_are_all_there"
    ),
    "test_accessibility_standards.py::test_under_forced_colours_a_marked_field_is_drawn_in_the_persons_colour": (
        "test_the_measured_palettes_are_all_there"
    ),
    # TASKS R213 (2026-12-16): each case is built with an expression; the table
    # has a floor test counting its cases.
    "test_classical_tags.py::test_only_what_musicbrainz_states_is_written": (
        "test_the_unstated_cases_table_is_complete"
    ),
    # TASKS R211 and R214 (2026-12-05): each list is literal, built with an
    # expression per case; each has a floor test counting its cases.
    "test_disc_id_submit.py::test_every_other_address_is_refused": (
        "test_the_refusal_table_is_complete"
    ),
    "test_disc_id_submit.py::test_no_offer_unless_musicbrainz_said_no_for_this_disc": (
        "test_the_spoil_table_is_complete"
    ),
    "test_rip_on_insert.py::test_a_change_during_the_countdown_cancels_it": (
        "test_the_countdown_spoil_table_is_complete"
    ),
    # Peer review 2.4 (2026-10-26): the six forged verdict rows, and the eleven
    # -a/-t values end to end.
    "test_echoed_field_forgery.py::test_a_CDTEXT_echo_cannot_forge_a_track_verdict_row": (
        "test_the_forged_row_table_names_every_verdict_row"
    ),
    "test_echoed_field_forgery.py::test_an_echoed_TITLE_cannot_forge_a_track_verdict_row": (
        "test_the_forged_row_table_names_every_verdict_row"
    ),
    "test_echoed_field_forgery.py::test_each_forged_row_IS_read_when_it_stands_where_cyanrip_prints_it": (
        "test_the_forged_row_table_names_every_verdict_row"
    ),
    "test_echoed_field_forgery.py::test_OUR_values_cannot_carry_a_line_into_the_log": (
        "test_the_field_table_names_all_eleven_values_we_send"
    ),
    # TASKS R86 (2026-11-03): the thirteen disc-header rows the parser guards,
    # equal to its own rule table and at least 13.
    "test_echoed_field_forgery.py::test_each_forged_header_row_IS_read_where_cyanrip_prints_it": (
        "test_the_header_row_table_is_every_row_the_parser_guards"
    ),
    "test_echoed_field_forgery.py::test_a_header_row_forged_on_the_Album_line_never_gives_its_value": (
        "test_the_header_row_table_is_every_row_the_parser_guards"
    ),
    "test_echoed_field_forgery.py::test_a_header_row_forged_in_the_disc_CDTEXT_block_never_gives_its_value": (
        "test_the_header_row_table_is_every_row_the_parser_guards"
    ),
    "test_echoed_field_forgery.py::test_a_header_row_forged_in_a_track_echo_is_not_read": (
        "test_the_header_row_table_is_every_row_the_parser_guards"
    ),
    # `.27`'s `Pregap search:` line (2026-10-26, round 36 lap 8 S21): the shapes
    # are filled from their P2 format string, and one variant from a filled line.
    "test_pregap_search.py::test_each_shape_of_the_line_is_read": (
        "test_the_case_tables_are_populated"
    ),
    "test_pregap_search.py::test_a_variant_wording_is_kept_verbatim_never_dropped": (
        "test_the_case_tables_are_populated"
    ),
    # `.38`'s `Pregap re-read:` line (2026-12-09, round 45 lap 9 S9): the shapes
    # are filled from the source's three format strings.
    "test_pregap_reread.py::test_each_shape_is_read_on_the_track_it_follows": (
        "test_the_case_table_is_populated"
    ),
    # `.38`'s `Accurate stream measured:` line (2026-12-09, round 45 lap 9 S10):
    # the forms are filled from the source's format strings.
    "test_accurate_stream_measured.py::test_each_measured_form_is_read_into_the_header": (
        "test_the_case_tables_are_populated"
    ),
    # Added 2026-10-06 with the greedy rewrites (TASKS *Found while integrating*
    # item 4), the CommonMark fence reader (C6), and ruling C1's securing gate.
    # The first four populations are built from tables (a filter over
    # `_REWRITES`, strings joined around one quoted close, tables holding
    # Hypothesis strategies), each floored by name. The fifth is three cases
    # written out.
    # The history rewrite (2026-10-12): the commit map's refusals, one case each.
    "test_commit_map.py::test_a_malformed_map_is_reported_and_never_raises": (
        "test_every_refusal_has_a_malformed_case"
    ),
    "test_cyanrip_log_reads_values_greedily.py::test_each_rewrite_is_fast_on_a_long_blank_run": (
        "test_every_rewrite_but_the_linear_one_is_timed"
    ),
    "test_handshake_fences.py::test_a_field_inside_any_fence_is_quoted_not_declared": (
        "test_every_fence_rule_has_a_fenced_case"
    ),
    # Protocol v8 E10 (2026-10-11): the digest and the lap checker swept over the same
    # `_FENCED` cases, so the same floor holds them.
    "test_handshake_fences.py::test_the_digest_counts_a_lap_that_quotes_another_in_any_fence": (
        "test_every_fence_rule_has_a_fenced_case"
    ),
    "test_handshake_fences.py::test_the_lap_checker_reads_no_header_inside_any_fence": (
        "test_every_fence_rule_has_a_fenced_case"
    ),
    "test_regex_rewrites_read_the_same.py::test_each_rewrite_agrees_on_the_inputs_written_out": (
        "test_the_population_is_the_eleven_patterns_rewritten"
    ),
    "test_regex_rewrites_read_the_same.py::test_each_rewrite_reads_what_its_old_form_read": (
        "test_the_population_is_the_eleven_patterns_rewritten"
    ),
    "test_rip_worker.py::test_an_album_pass_that_did_not_finish_is_not_secured": (
        "NO FLOOR NEEDED: the population is three tuples written out in the "
        "decorator (interrupted, killed, unfinished); the calls inside only build "
        "each case's log text, so they can fail a case but never remove one."
    ),
    # Added 2026-09-28 with `ui/message_boxes.py`. The first two parametrize over
    # the four kinds of stock box; their floor derives the kinds from the module's
    # own public functions, so a new kind without a case, or an emptied table,
    # fails by name. The third parametrizes over every (kind, buttons, action)
    # compared against Qt's real static helpers; its floor requires every kind,
    # every way of closing a box and at least 60 cases.
    "test_message_boxes_are_plaintext.py::test_the_builder_pins_plaintext_for_every_kind": (
        "test_every_kind_the_module_offers_is_in_the_population"
    ),
    "test_message_boxes_are_plaintext.py::test_each_function_shows_the_built_box": (
        "test_every_kind_the_module_offers_is_in_the_population"
    ),
    "test_ui_message_boxes.py::test_each_function_answers_as_qts_static_helper_does": (
        "test_the_comparison_covers_every_kind_and_every_way_to_close"
    ),
    # Added 2026-09-26 with the lap language. Parametrizes over `_BROKEN`, one
    # broken lap per rule; the floor requires every lap rule the checker can
    # emit to have its case, so an emptied or shortened table fails by name.
    "test_lap_language.py::test_each_lap_rule_fires_on_the_lap_that_breaks_it": (
        "test_every_lap_rule_the_checker_emits_has_a_broken_lap"
    ),
    # Added 2026-09-28 with LSL 3. The first parametrizes over the pinned reports
    # of the committed round-28 laps; its floor requires all five, each still on
    # disk and still declaring `LSL: 1`, so an emptied table cannot pass LSL 2's
    # "unchanged" by pinning nothing. The second parametrizes over one statement
    # per kind; its floor requires both sides of the A6/B3 relation to be there.
    "test_lap_language.py::test_lsl_1_and_2_reports_on_round_28_are_unchanged": (
        "test_the_round_28_pin_covers_every_lap_it_was_measured_on"
    ),
    "test_lap_language.py::test_b3_refuses_an_answers_exactly_where_a6_refuses_weight": (
        "test_the_weight_relation_is_not_trivial"
    ),
    # TASKS R381 (2026-12-16): one case per outbound lap of ours with an `LSL:`
    # line, read from the record; the floor counts the 81 there that day.
    "test_every_outbound_lap_passes_check.py::test_every_lsl_lap_of_ours_is_well_formed_or_a_named_record": (
        "test_the_lsl_sweep_has_its_population"
    ),
    # Added 2026-09-24 with the one-home-per-setting gate. Both parametrize over
    # `sorted(WINDOW_PATHS)`, the windows that edit settings, so an emptied table
    # would build no window and report the converse ("no second editor anywhere")
    # green having looked at nothing. The floor pins the four homes by name.
    "test_setting_homes.py::test_each_home_control_exists_in_its_window": (
        "test_the_window_sweep_has_the_four_homes_to_sweep"
    ),
    "test_setting_homes.py::"
    "test_no_window_carries_a_value_control_the_table_cannot_account_for": (
        "test_the_window_sweep_has_the_four_homes_to_sweep"
    ),
    # Added 2026-09-14 with round 18's token rename. Parametrizes over
    # `_AGREED.values()` — the seven agreed concepts — so an emptied or shrunken
    # table would generate fewer cases, or none, while still reporting green. The
    # floor pins it at seven concepts with seven DISTINCT tokens, because two
    # concepts sharing a token is the precise defect round 18 was called to fix.
    "test_outcome_vocabulary.py::test_only_pass_and_gathered_count_as_good": (
        "test_the_good_sweep_has_something_to_sweep"
    ),
    # Added 2026-08-21 with the artifact-naming check. Parametrizes over
    # `_artifacts()`, a glob over `docs/handshake/inbound/artifacts/` — so a
    # directory that moved, or a naming convention that changed, would generate
    # zero cases and the sweep would pass having examined nothing. That is the
    # exact failure mode the file it lives in was written about, which is why it
    # gets a floor rather than an exemption.
    "test_handshake_artifact_naming.py::"
    "test_the_filename_names_the_build_the_artifact_itself_asserts": (
        "test_there_are_artifacts_to_check"
    ),
    # Added 2026-08-21 with the round-12 exit-code work. Parametrizes over
    # `VERIFY_LOG_EXIT_NO_VERDICT`, so emptying that set would generate no cases
    # and the sweep would pass having examined nothing — which is exactly the
    # scenario the fork withdrawing CRIP_LOG_EXIT_IO_ERROR would create. The
    # floor is real and derives the same set from their published P4 table, so it
    # fails rather than going quiet.
    "test_provider_contract_agreement.py::"
    "test_a_no_verdict_exit_code_never_becomes_an_accusation": (
        "test_the_verify_log_exit_codes_are_the_ones_we_classify"
    ),
    # Added 2026-08-24 with the rig-script sweep. All four parametrize over
    # `_scripts()`, a glob over `src/platterpus/rig_scripts/*.txt` — and the population is
    # exactly the kind that vanishes quietly: those files are moved and renamed by
    # hand between rounds, and a directory rename would turn every one of these
    # into zero cases. The sweep exists because nothing parsed those scripts at
    # all and a step naming a config field that never existed errored on every run
    # for months, so a version of it that can examine nothing would repeat the
    # original defect one level up.
    "test_rig_scripts.py::test_every_step_names_a_verb_that_exists_and_is_built": (
        "test_there_are_scripts_to_check"
    ),
    "test_rig_scripts.py::test_every_setting_named_is_a_real_config_field": (
        "test_there_are_scripts_to_check"
    ),
    "test_rig_scripts.py::"
    "test_every_scripted_cyanrip_invocation_survives_the_sanitiser": (
        "test_there_are_scripts_to_check"
    ),
    "test_rig_scripts.py::test_no_step_failed_to_parse": (
        "test_there_are_scripts_to_check"
    ),
    # TASKS R312: every `rip` ended before what reads its result or the drive.
    "test_rig_scripts.py::"
    "test_no_step_reads_the_drive_or_the_result_while_a_rip_still_reads": (
        "test_there_are_scripts_to_check"
    ),
    "test_rig_scripts.py::"
    "test_a_probe_step_never_falls_through_into_a_whole_disc_rip": (
        "test_there_are_scripts_to_check"
    ),
    # TASKS R188: the two generated rig scripts, each pinned by hash. The floor is
    # the nineteen-block order test beside it, which fails before an emptied
    # `PINNED` could make this sweep examine nothing.
    "test_prebuilt_tests.py::test_the_blocks_join_to_the_file_as_it_was_byte_for_byte": (
        "test_the_full_run_has_its_blocks_in_order"
    ),
    # TASKS R260: Full's other reference-disc tests, the bundles, the cuts.
    "test_full_run_every_disc.py::test_each_single_test_is_still_its_own_file_and_still_offered": (
        "test_every_prebuilt_test_is_in_full_a_duplicate_or_not_fulls"
    ),
    "test_full_run_every_disc.py::test_every_extra_section_declares_full_size_first": (
        "test_your_turns_come_first_and_the_run_ends_by_itself_at_q"
    ),
    "test_full_run_every_disc.py::test_a_cut_that_cannot_be_made_says_why_and_writes_nothing": (
        "NO FLOOR NEEDED: its two cases are literal Derived values typed in the "
        "decorator, so the population is fixed in the source and cannot empty"
    ),
    # Each value is EITHER the name of the unparametrized test in the same module
    # that floors this population, OR "NO FLOOR NEEDED: <reason>".
    #
    # THE COUNTS, because they are the argument for this shape. Of the 15 sites,
    # 11 name a floor and 4 argue they need none — and only **two** required new
    # work: `test_gui_thread_discipline` had no floor at all, and
    # `test_eac_pregap_convention` had one bounding the WRONG DIRECTION (see its
    # own comment: `len(rows) >= 10` starves the very test it sits beside). The
    # other 13 were already correct. That ratio is the reason exemptions are
    # allowed rather than papered over with redundant floors: a registry padded to
    # look thorough hides the two entries that matter.
    #
    # Every entry was assessed by reading its population expression and counting
    # it (2026-08-20 audit).
    "test_argv_surface_agreement.py::test_each_rip_flag_individually": (
        "test_every_rip_flag_we_send_is_in_the_providers_published_contract"
    ),
    # 2026-12-03: one case per rule of the PROVIDER-CONTRACT.json validator.
    "test_argv_surface_agreement.py::test_each_way_a_contract_json_can_break_is_named": (
        "test_the_breakage_table_covers_every_rule"
    ),
    "test_ci_jobs_are_bounded.py::test_every_bound_is_actually_a_bound": (
        "test_the_sweep_has_something_to_sweep"
    ),
    "test_ci_jobs_are_bounded.py::test_every_job_declares_a_bound": (
        "test_the_sweep_has_something_to_sweep"
    ),
    "test_cyanrip_backend.py::test_path_reference_metadata_refuses_to_build_argv": (
        "NO FLOOR NEEDED: the population is a written-out list of metadata field "
        "names in this same file, so emptying it requires a visible test edit"
    ),
    "test_diagnostics.py::test_no_argument_shape_can_make_recording_raise": (
        "NO FLOOR NEEDED: a closed set of argument shapes constructed in the test "
        "module itself; no filesystem or parsed source can shrink it"
    ),
    "test_documented_ripper_flags_are_real.py::test_no_live_doc_calls_dash_x_overread": (
        "test_the_sweep_actually_finds_the_documents"
    ),
    "test_double_rip_discovery.py::test_unreadable_roots_degrade": (
        "NO FLOOR NEEDED: the cases are constructed failure modes enumerated in "
        "the module, not discovered from outside it"
    ),
    "test_eac_pregap_convention.py::test_tracks_without_a_row_have_no_gap_to_report": (
        "test_the_committed_baseline_is_the_whole_disc"
    ),
    "test_gui_thread_discipline.py::test_ui_module_makes_no_blocking_calls": (
        "test_the_blocking_call_sweep_examines_the_real_ui_package"
    ),
    "test_handshake_approval.py::test_the_offer_and_the_rip_never_disagree_about_approval": (
        "test_the_approval_relation_is_not_vacuously_true"
    ),
    # TASKS R176: cyanrip's `Disc MCN:` row in every form, in both parsers.
    "test_disc_mcn.py::test_each_form_reads_in_the_rip_log": (
        "test_the_form_table_holds_every_form_and_every_state"
    ),
    "test_disc_mcn.py::test_each_form_reads_in_the_info_parser_as_in_the_rip_log": (
        "test_the_form_table_holds_every_form_and_every_state"
    ),
    # The fork's round 42 lap 1 S3: `.35`'s four new `Disc MCN:` reasons.
    "test_disc_mcn.py::test_each_dot35_form_reads_alike_in_both_parsers_and_is_not_noted": (
        "test_the_dot35_reasons_are_the_laps_own_words"
    ),
    "test_handshake_tooling.py::test_dropping_any_single_section_is_caught": (
        "test_the_section_list_is_not_trivially_small"
    ),
    "test_read_stalls.py::test_each_published_shape_yields_its_count": (
        "test_all_four_shapes_are_covered_and_distinguish_three_states"
    ),
    "test_ripper_identity.py::test_every_accepted_fork_tag_identifies_as_the_fork": (
        "NO FLOOR NEEDED: the tags are a literal tuple in the product module under "
        "test, so an empty population would fail that module's own inventory test"
    ),
    "test_sent_laps_are_immutable.py::test_a_sent_lap_still_hashes_to_what_was_sent": (
        "test_there_are_sent_laps_to_check"
    ),
    "test_settings_validation.py::test_every_field_reacts_to_a_bad_value": (
        "test_bad_value_map_covers_every_config_field"
    ),
}


def _discovers_at_runtime(node: ast.expr) -> bool:
    """True if this expression DISCOVERS its population instead of listing it.

    The distinction is not literal-vs-nonliteral, and getting that wrong is the
    difference between a useful check and 60 false positives. What matters is
    whether the population can **shrink to nothing with no diff**:

    * a written-out list, or a Name bound to one, is safe — it cannot become
      empty unless somebody edits it, and that edit is visible in review;
    * a **call** or a **comprehension** is a population: `_ui_modules()` reads the
      filesystem, so a rename empties it with no change to any test file.

    A list of tuples built by hand is therefore fine even though it is not a
    `Constant`; `sorted(p for p in DIR.rglob(...))` is not.
    """
    return any(
        isinstance(inner, ast.Call | ast.ListComp | ast.GeneratorExp | ast.SetComp)
        for inner in ast.walk(node)
    )


def _resolve_population(tree: ast.Module, node: ast.expr) -> bool:
    """`_discovers_at_runtime`, following one level of module-level Name binding.

    `@parametrize("x", CASES)` looks safe until you find `CASES = _discover()` at
    module level. One hop covers the real idiom; deeper indirection is rare enough
    that a missed case is better than a checker nobody can reason about.
    """
    if _discovers_at_runtime(node):
        return True
    if not isinstance(node, ast.Name):
        return False
    for stmt in tree.body:
        if isinstance(stmt, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == node.id for t in stmt.targets
        ):
            return _discovers_at_runtime(stmt.value)
        if (
            isinstance(stmt, ast.AnnAssign)
            and isinstance(stmt.target, ast.Name)
            and stmt.target.id == node.id
            and stmt.value is not None
        ):
            return _discovers_at_runtime(stmt.value)
    return False


def _parametrize_values(call: ast.Call) -> ast.expr | None:
    """The `argvalues` expression of a `parametrize(...)` call, if present."""
    if len(call.args) >= 2:
        return call.args[1]
    for keyword in call.keywords:
        if keyword.arg == "argvalues":
            return keyword.value
    return None


def _is_parametrize(decorator: ast.expr) -> ast.Call | None:
    """The Call node if this decorator is `pytest.mark.parametrize(...)`."""
    if not isinstance(decorator, ast.Call):
        return None
    func = decorator.func
    if isinstance(func, ast.Attribute) and func.attr == "parametrize":
        return decorator
    return None


def _module_tests(tree: ast.Module) -> dict[str, ast.FunctionDef]:
    """Top-level and class-level test functions by name."""
    found: dict[str, ast.FunctionDef] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
            found[node.name] = node
    return found


def _survey() -> tuple[dict[str, tuple[Path, ast.Module]], int]:
    """Every dynamic parametrize in tests/, keyed `module::function`."""
    sites: dict[str, tuple[Path, ast.Module]] = {}
    examined = 0
    for path in sorted(TESTS_DIR.glob("test_*.py")):
        examined += 1
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError:  # a broken test file is another test's problem
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef):
                continue
            parametrized = [
                call
                for call in (_is_parametrize(d) for d in node.decorator_list)
                if call is not None
            ]
            if not parametrized:
                continue
            key = f"{path.name}::{node.name}"
            # SCREEN 1 — the population is discovered, so it can empty and pytest
            # then generates no cases at all.
            for call in parametrized:
                values = _parametrize_values(call)
                if values is not None and _resolve_population(tree, values):
                    sites[key] = (path, tree)
            # SCREEN 2 — the population is fine but the BODY can decline to assert.
            # This is the better generalisation, and the EAC pre-gap sweep is why:
            # its population is a closed arithmetic expression (a false positive for
            # screen 1) while its body opens with `pytest.skip` on a filesystem-
            # derived set, so a different committed artifact starves it to zero
            # asserting cases — reported as `13 skipped`, exit 0, green. The
            # question that catches both is not *"is argvalues a call"* but **"can
            # this body reach its final assert without executing it"**.
            if _can_skip_itself(node):
                sites[key] = (path, tree)
    return sites, examined


def _can_skip_itself(func: ast.FunctionDef) -> bool:
    """True if this test body can bail out before asserting anything.

    `pytest.skip(...)` only — not `return`, and not a `for` over a discovered list,
    both of which belong to the same family and are deliberately left out. The
    reason is the one this whole file is about: a detector that tries to recognise
    every shape of "did not really assert" would need to model control flow, and a
    checker nobody can reason about is worse than a narrow one that is obviously
    right. `pytest.skip` is the shape that has actually bitten here, and it is
    unambiguous in the AST.
    """
    return any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "skip"
        for node in ast.walk(func)
    )


#: The parametrized tests whose body can `pytest.skip`, i.e. screen 2's real
#: subjects. All three are already covered by screen 1 today, which is exactly why
#: they are named here: without this, screen 2 detects nothing NEW and deleting it
#: would break no test — a check that cannot fail.
_KNOWN_SKIPPING_SWEEPS: Final[frozenset[str]] = frozenset(
    {
        "test_ci_jobs_are_bounded.py::test_every_bound_is_actually_a_bound",
        "test_documented_ripper_flags_are_real.py::test_no_live_doc_calls_dash_x_overread",
        "test_eac_pregap_convention.py::test_tracks_without_a_row_have_no_gap_to_report",
    }
)


def test_the_skip_screen_finds_the_sweeps_that_can_decline_to_assert() -> None:
    """Screen 2 must be demonstrably alive, not merely present.

    Every site it finds today is also found by screen 1, so screen 2 contributes no
    new registry entry and its removal would fail nothing. That is the definition
    of decoration. Naming its known subjects makes it falsifiable: break
    `_can_skip_itself` and this test says so.

    Only the count and membership are asserted — not that these three are
    *defects*. Two of them are fine: `test_ci_jobs_are_bounded`'s skip is covered
    by a sibling asserting every job HAS a bound, and
    `test_documented_ripper_flags_are_real`'s `LIVE_DOCS` is derived from disk so
    its "not present" skip is unreachable defensive code. Only the EAC one was
    genuinely starvable, and it now carries a floor on the complement.
    """
    found: set[str] = set()
    for path in sorted(TESTS_DIR.glob("test_*.py")):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef):
                continue
            if any(_is_parametrize(d) is not None for d in node.decorator_list) and (
                _can_skip_itself(node)
            ):
                found.add(f"{path.name}::{node.name}")

    assert found >= _KNOWN_SKIPPING_SWEEPS, (
        "the skip screen no longer finds sweeps it is known to detect, so it is "
        f"not doing anything: missing {sorted(_KNOWN_SKIPPING_SWEEPS - found)}"
    )
    # Every one it finds must still be registered — the point of the screen.
    unregistered = sorted(found - set(_FLOORED_DYNAMIC_SWEEPS))
    assert not unregistered, (
        "these parametrized tests can `pytest.skip` their way to asserting "
        "nothing, and are not registered. A population that is never empty can "
        "still be starved case by case:\n  " + "\n  ".join(unregistered)
    )


def test_the_survey_actually_reads_the_suite() -> None:
    """Floor on this file. A test that polices empty populations needs its own."""
    _, examined = _survey()
    assert examined >= _MIN_TEST_MODULES, (
        f"only {examined} test modules were parsed (floor {_MIN_TEST_MODULES}) — "
        "this sweep is broken, so every finding below is meaningless"
    )


def test_every_computed_parametrize_is_registered() -> None:
    """A new dynamic sweep fails until it names the test that floors it."""
    sites, _ = _survey()
    unregistered = sorted(set(sites) - set(_FLOORED_DYNAMIC_SWEEPS))
    assert not unregistered, (
        "these parametrize over a COMPUTED population, so an empty population "
        "would generate no cases and the sweep would pass having examined "
        "nothing (measured: pytest reports `1 skipped`, exit 0). Add an "
        "unparametrized floor test asserting a minimum count, then register it "
        "in _FLOORED_DYNAMIC_SWEEPS:\n  " + "\n  ".join(unregistered)
    )


def test_no_registry_entry_is_stale() -> None:
    """The other direction of the ratchet: the list cannot outlive its subject.

    A stale entry is not harmless — it makes the registry describe a suite that
    has moved on, which is how a map decays invisibly.
    """
    sites, _ = _survey()
    stale = sorted(set(_FLOORED_DYNAMIC_SWEEPS) - set(sites))
    assert not stale, (
        "these registry entries no longer match any computed parametrize — the "
        "test was renamed, removed, or made literal. Remove the entry:\n  "
        + "\n  ".join(stale)
    )


def test_the_registry_is_not_empty() -> None:
    """Non-triviality: if the detector breaks, everything above passes vacuously.

    `test_every_computed_parametrize_is_registered` compares two sets. Were
    `_survey()` to start returning nothing — an AST shape it stopped recognising —
    that comparison would be empty-vs-empty and green. The staleness test would
    catch it only while the registry is non-empty, so that condition is asserted
    rather than assumed.
    """
    assert _FLOORED_DYNAMIC_SWEEPS, (
        "the registry is empty, so the set comparisons above cannot fail. If the "
        "last dynamic parametrize really was removed, delete this whole file and "
        "say so — do not leave a check that cannot bite."
    )
    sites, _ = _survey()
    assert sites, (
        "the survey found NO computed parametrize anywhere, while the registry "
        "lists some. Either the AST detection broke (most likely) or the suite "
        "changed shape. Do not 'fix' this by emptying the registry."
    )


def test_each_floor_test_exists_and_is_not_itself_parametrized() -> None:
    """The named floor must exist, and must not share the fate it guards against.

    This is the structural trap, and it is the reason the registry names a test
    rather than trusting the module: **a floor asserted inside the parametrized
    function is skipped exactly when the population is empty**, i.e. precisely
    when it was needed. So the floor has to be its own unparametrized test, and
    that is checked rather than assumed.
    """
    sites, _ = _survey()
    problems: list[str] = []
    for site, entry in _FLOORED_DYNAMIC_SWEEPS.items():
        if site not in sites:
            continue  # reported by the staleness test
        if entry.startswith(_NO_FLOOR):
            # An exemption is allowed, but it must ARGUE. A bare "not needed" is a
            # blank cheque, and this list would fill with them.
            reason = entry[len(_NO_FLOOR) :].strip()
            if len(reason) < 60:
                problems.append(
                    f"{site}: exempted with a reason too short to be a reason "
                    f"({len(reason)} chars). Say what makes the population unable "
                    f"to empty: {reason!r}"
                )
            continue
        path, tree = sites[site]
        tests = _module_tests(tree)
        floor = tests.get(entry)
        if floor is None:
            problems.append(
                f"{site}: names floor test '{entry}', which does not exist "
                f"in {path.name}"
            )
            continue
        if any(_is_parametrize(dec) is not None for dec in floor.decorator_list):
            problems.append(
                f"{site}: its floor test '{entry}' is ITSELF parametrized, so "
                "it is skipped whenever the population is empty — which is the "
                "only time it matters. Make it an unparametrized test."
            )
    assert not problems, "\n  ".join(problems)


def test_the_exemptions_do_not_swallow_the_list() -> None:
    """A floor on the exemptions themselves.

    "NO FLOOR NEEDED" is the easy answer for every entry, and a registry that is
    all exemptions enforces nothing while looking complete — the same shape as an
    allowlist that grows. Today 4 of 15 are exempt. The bar is set well above that
    so ordinary additions do not trip it, and well below "most of them".
    """
    total = len(_FLOORED_DYNAMIC_SWEEPS)
    exempt = sum(
        1 for entry in _FLOORED_DYNAMIC_SWEEPS.values() if entry.startswith(_NO_FLOOR)
    )
    assert exempt * 2 < total, (
        f"{exempt} of {total} registry entries claim no floor is needed. Past half, "
        "this registry is a list of excuses rather than a check — re-examine the "
        "exemptions before adding another."
    )
