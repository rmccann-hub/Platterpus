# PLANNING.md — Platterpus Architecture and Design

This is the architecture document. It captures *how* the GUI is built. For *what* to build, see the brief at `docs/platterpus-research-brief-v2.1.md`. For *which sessions are working on which slice*, see `TASKS.md`. For *which deps are pinned and why*, see `DEPENDENCIES.md`. For *how to rebuild from scratch*, see `docs/README.md`.

This file is **living**. When an architectural decision is made or revisited, update the relevant section here. The Key Design Decisions section at the bottom is the changelog of architectural intent — future-you reads it to understand "why is it like this?"

---

## 1. Directory tree

The project's folders and what each holds, then every file in them by name: one list per folder, and one per package of `src/platterpus/`. What each module does is §2, one paragraph per module; what each file that is not a package module is for is §2's last part, *Files that are not package modules*. A new file goes into its folder's list here, and gets its line in §2, in the change that adds it. (Until 2026-12-20 this section was a tree of every file with a comment on each, about 740 lines. TASKS R234 cut it to folders: each file's comment that §2 did not already carry moved to §2 word for word, and the one-line summaries of the modules §2 describes were dropped.)

```
Platterpus/
├── .claude/                      # settings.json (deny list + hooks), hooks/ (audio guard,
│                                 #   session start), and skills/steward/ (DRAFT, 2026-11-03: PR and
│                                 #   main's CI to green)
├── .githooks/
├── .github/workflows/            # CI + release automation
├── assets/                       # the SVG logo, the one source of every icon size (make_icon.py
│                                 #   renders them into build/python-appimage/)
├── build/                        # everything related to producing the AppImage
│   ├── locks/                    # hashed locks the CI and release jobs install with pip
│   │                             #   --require-hashes
│   └── python-appimage/          # the recipe python-appimage builds the AppImage from
│       └── usr/share/icons/hicolor/<N>x<N>/apps/
│                                 # the 16 to 256 px icons, passed as --extra-data (assets/icons/
│                                 #   until 2026-12-19, R395)
├── docs/                         # source docs + reference material; `docs/README.md` is their
│                                 #   annotated index
│   ├── diagrams/                 # the contributor docs' SVG diagrams, drawn by
│   │                             #   scripts/emit_diagrams.py
│   ├── handshake/                # the handshake correspondence record (see handshake/README.md)
│   │   ├── outbound/  inbound/  verified/
│   │   │                         # what we sent, what came back, what we verified
│   │   └── artifacts-round-07*/  artifactsroundNN/
│   │                             # one README each, describing the evidence a round was argued
│   │                             #   from (hyphenated names for round 7; artifactsround08 and 26-34
│   │                             #   since). The files themselves are on the `evidence` branch
│   │                             #   (HR-2)
│   ├── rig-scripts/              # how to run a hardware session unattended (README) +
│   │                             #   platterpuscollect.sh
│   └── archive/                  # retired investigations + external reference (see
│                                 #   archive/README.md)
├── output_reference/             # backend×format rip proofs: committed EAC baseline +
│                                 #   placeholders (per-track CRCs prove bit-perfection; never
│                                 #   commit audio — see its README)
├── scripts/                      # standalone (non-packaged) helper scripts
│   ├── bommap/                   # emit_bom.py's readers, one per kind of dependency, and its
│   │                             #   renderer
│   ├── diagramgen/               # emit_diagrams.py's diagrams, by audience, and the catalogue of
│   │                             #   where each lives
│   ├── laplang/                  # our second, independent LSL 1-3 checker + our amendments A1-A8
│   └── roadmapgen/               # what emit_roadmap.py runs: the records read one way, and the
│                                 #   roadmap block and the pending parity list it writes
├── tests/                        # pytest test tree (runs offscreen, no real hardware/network)
│   └── fixtures/                 # legacy-format cd-info / drive-list / rip-log samples, cyanrip
│                                 #   + EAC logs, and small JSON a test reads (+ README)
└── src/platterpus/               # the package: every module is named in the lists below, and §2
    │                             #   says what each does
    ├── adapters/                 # ALL calls into external tools/services go through here
    ├── ctdb/                     # CTDB verify library (clean-room; KDD-16; GUI-wired; CRC
    │                             #   hardware-validated 2026-07-07)
    ├── deps/                     # dependency self-management subsystem (brief P0 #11)
    ├── guide/                    # the getting-started guide's text, its drawn diagrams and, once
    │                             #   shot, its pictures (package data)
    ├── old_rip/                  # File → Check an old rip… (R204): AccurateRip + CTDB on files
    │                             #   on disk, offset fix
    ├── parsers/                  # cyanrip/EAC/legacy-format stdout+log parsing (named-group
    │                             #   regexes)
    ├── resources/                # packaged SVG logo (package-data)
    ├── rig_scripts/              # the acceptance + situational test scripts, shipped INSIDE the
    │                             #   package
    ├── ui/                       # the windows, dialogs and main-window mixins
    │   └── dialogs/
    ├── uiscript/                 # in-app batch test language (paste a script, run it unattended)
    └── workers/                  # long-running operations off the GUI thread
```

### Files outside the package

**The repository root** (18):
`.editorconfig`, `.gitattributes`, `.gitignore`, `bom.cdx.json`, `CHANGELOG.md`, `CLAUDE.md`,
`DEPENDENCIES.md`, `dev-setup.sh`, `install-appimage.sh`, `install.sh`, `LICENSE`, `PLANNING.md`,
`pyproject.toml`, `README.md`, `SECURITY.md`, `setup-host.sh`, `TASKS.md`, `uninstall.sh`.

**`.claude/`** (4):
`hooks/audio_guard.py`, `hooks/session-start.sh`, `settings.json`, `skills/steward/SKILL.md`.

**`.githooks/`** (2):
`audio-extensions.txt`, `pre-commit`.

**`.github/`** (7):
`dependabot.yml`, `workflows/appimage.yml`, `workflows/ci.yml`, `workflows/dependencies.yml`,
`workflows/mutation.yml`, `workflows/publish-pypi.yml`, `workflows/release.yml`.

**`docs/`, the documents at its top level** (24):
`architecture.md`, `ctdb-crc-algorithm.md`, `cyanrip-consumer-contract.md`, `cyanrip-fork.md`,
`cyanrip-handshake.md`, `dependency-contracts.md`, `eac-parity.md`, `evidence-manifest.tsv`,
`github-workflow-sop.md`, `handshake-protocol.md`, `lap-format.md`, `OWNERSHIP.md`,
`platterpus-research-brief-v2.1.md`, `platterpus-session-start.md`, `README.md`, `rig-session.md`,
`script-language.md`, `seam-commands.md`, `seam-rules.md`, `session-log.md`, `test-plan.md`,
`TEST-VERIFICATION-CHECKLIST.md`, `testing.md`, `ux-design-principles.md`.

**`scripts/`** (48):
`build_walkthrough_media.py`, `check.py`, `check_bundled_verifier.py`, `check_commit_subjects.py`,
`check_test_count.py`, `ctdb_verify.py`, `eac_parity.py`, `emit_bom.py`,
`emit_dependency_contract.py`, `emit_diagrams.py`, `emit_envelope.py`, `emit_getting_started.py`,
`emit_rig_scripts.py`, `emit_ripper_inventory.py`, `emit_roadmap.py`, `emit_script_language.py`,
`evidence_file.py`, `evidence_fixtures.py`, `evidence_manifest.py`, `evidence_move.py`,
`evidence_names.py`, `evidence_trees.py`, `file_versions.py`, `handshake.py`, `lap_language.py`,
`lap_form.py`, `lap_lists.py`, `lap_records.py`, `lap_sections.py`, `lap_standing.py`, `lap_turn.py`,
`mutation_sweep.py`, `next_round_opener.py`, `peer_reader.py`,
`pr_steward.py`, `pr_steward_github.py`,
`preflight.py`, `probe_argv_surface.py`, `refresh_run_estimate.py`, `release_attestation.py`,
`render_eac_log.py`, `revert_probe.py`, `rip_report.py`, `round_digest.py`, `take_in_lap.py`,
`tree_lock.py`,
`update_drive_offsets.py`, `verify_log_surface.py`.

**`build/`** (4):
`build_appimage.sh`, `base_image.py`, `lock-requirements.sh`, `make_icon.py`.

**`build/python-appimage/`** (7):
`entrypoint.sh`, `io.github.rmccann_hub.Platterpus.appdata.xml`,
`io.github.rmccann_hub.Platterpus.desktop`, `io.github.rmccann_hub.Platterpus.png`, `README.md`,
`requirements.lock`, `requirements.txt`.

**`tests/`**: `.gitkeep`, `collected-tests-baseline.txt`, `conftest.py`, `evidence_guard.py`, `evidence_paths.py`, `evidence_population.py`, `pretend_speed_drive.py` (a pretend drive and cyanrip for the speed check), and `test_*.py`, one suite per module (570 on 2026-12-20; run `ls tests/`).

### Modules of each package

`__init__.py` is left out of each list; §2 describes the package's own. `tests/test_planning_module_map.py` fails when a module is missing here.

**`src/platterpus/`, the top level** (264):
`__main__.py`, `accurate_stream_measured.py`, `accuraterip_crc.py`, `accuraterip_db_answer.py`,
`accuraterip_line.py`, `accuraterip_standing.py`, `accuraterip_submission.py`, `after_rip_programs.py`, `album_loudness.py`, `app.py`, `app_icon.py`,
`appimage_integration.py`, `atomic_write.py`, `build_info.py`, `bundle_integrity.py`,
`c2_declaration.py`, `c2_positions.py`, `c2_result.py`, `cache_check_plan.py`, `cancel_cause.py`,
`cancel_rescue.py`, `cd_text_offer.py`, `chase_budget.py`, `chase_log_tally.py`, `chase_record.py`,
`chase_record_keep.py`, `chase_words.py`, `checksums.py`, `classical_tags.py`, `cli_compare.py`, `colour_tokens.py`,
`composition.py`, `config.py`, `container_gate.py`, `container_scope.py`, `copies_made.py`, `cover_again.py`,
`cover_again_job.py`, `cover_preview.py`, `cover_resize.py`, `cover_swap.py`, `crash_trace.py`, `ctdb_disagreement.py`, `ctdb_metadata_offer.py`, `ctdb_user_id.py`,
`cue_emphasis.py`, `cue_validate.py`, `cyanrip_cli.py`, `data_tracks.py`, `derived_extras.py`,
`derived_extras_blocks.py`, `derived_metadata.py`, `diagnostics.py`, `diagnostics_record.py`,
`diagnostics_scope.py`, `disc_identity.py`, `disc_image.py`, `disc_image_cue.py`, `disc_mcn.py`,
`disc_probe_retry.py`, `disk_space.py`, `drive_access.py`, `drive_control.py`,
`drive_declarations.py`, `drive_declared_compare.py`, `drive_declared_pages.py`, `drive_media.py`,
`drive_presence.py`, `drive_profile_store.py`, `drive_profiles.py`, `drive_report.py`,
`drive_review.py`, `drive_review_speed.py`, `drive_serial.py`, `drive_setup_record.py`, `drive_setup_stamp.py`,
`drive_speed_chart.py`, `drive_speed_compare.py`, `drive_speed_runs.py`, `drive_speed_state.py`,
`drive_tray.py`, `drive_watch.py`, `eac_error_positions.py`, `eac_header_rows.py`,
`eac_log_export.py`, `eac_toc_table.py`, `eac_track_verdict.py`, `error_positions.py`,
`evidence_bundle.py`, `exit_audit.py`, `exit_work.py`, `export_identity.py`, `export_redaction.py`,
`extra_formats.py`, `failed_reads_report.py`, `filled_in.py`, `finish_wording.py`, `first_pass_reread.py`,
`flac_metadata.py`, `folder_watch.py`, `fun512.py`, `getting_started.py`, `goal_presets.py`,
`handshake_approval.py`, `handshake_note.py`, `hard_exit.py`, `help_content.py`, `inbound_text.py`,
`install_health.py`, `isrc_provenance.py`, `kept_read.py`, `kept_tracks.py`, `kernel_link.py`,
`kernel_log.py`, `killable.py`, `ladder_trigger.py`, `leftover_temporaries.py`, `library_move.py`, `live_read.py`, `log_buffer.py`, `log_copies.py`, `log_files.py`,
`logging_setup.py`, `lyrics.py`, `media_change.py`, `medium_select.py`, `moved_track.py`, `naming.py`, `notify.py`,
`offset_config.py`,
`offset_search_outcome.py`, `old_files.py`, `old_places.py`, `one_frame_match.py`,
`option_labels.py`, `other_reads.py`, `output_writable.py`, `overwrite_answers.py`,
`paranoia_scope.py`, `parity.py`, `paste_redaction.py`, `paths.py`, `playlist.py`, `preflight.py`,
`pregap_reread.py`, `pregap_search.py`, `problem_log.py`, `qt_messages.py`, `read_choice.py`,
`read_offset_check.py`, `read_rate.py`,
`read_speed_ladder.py`, `read_speed_lock.py`, `reader_release.py`, `rebuild_from_reads.py`, `rebuilt_record.py`, `rebuilt_track.py`, `reconciled_verdict.py`, `record_block_crcs.py`,
`record_drive_declared.py`, `record_embed.py`, `record_encode_failures.py`,
`record_failed_reads.py`, `record_fate.py`, `record_reads.py`, `record_system.py`,
`record_track_v11.py`, `record_track_v17.py`, `record_vendor_settings.py`, `redraw_run.py`,
`release_fit.py`, `release_query.py`, `release_ranking.py`, `replaced_read_errors.py`,
`report_artifacts.py`, `report_types.py`, `report_writer.py`, `reread_ar_overrule.py`,
`reread_limit.py`, `rig_check.py`, `rip_addendum.py`, `rip_audit.py`, `rip_compare.py`,
`rip_estimate.py`, `rip_failure_evidence.py`, `rip_files.py`, `rip_health.py`, `rip_log_tally.py`,
`rip_pass_exit.py`, `rip_plan.py`, `rip_records_folder.py`, `rip_report.py`, `rip_timing.py`,
`ripper_ending.py`, `ripper_error_lines.py`, `ripper_exit.py`, `ripper_exit_class.py`,
`ripper_identity.py`, `ripper_line_wordings.py`, `ripper_log_settle.py`,
`ripper_message_inventory.py`, `ripper_messages.py`, `ripper_path_names.py`, `ripper_standing.py`, `ripper_track_notes.py`,
`ripping_error_parts.py`, `run_bundle_records.py`, `safe_int.py`, `safe_move.py`, `screen_inhibit.py`,
`secure_rereads_footer.py`, `securing_exit.py`, `securing_pass.py`, `securing_time_limit.py`,
`send_folder.py`, `session_gap.py`, `session_marker.py`, `session_sources_record.py`, `settings_validation.py`,
`setup_runs.py`, `sibling_names.py`, `sleep_inhibit.py`, `speed_answer.py`, `speed_check_place.py`, `speed_check_rule.py`, `still_moving.py`, `stop_track.py`, `submit_url_toc.py`,
`svg_picture.py`, `tag_hygiene.py`, `tag_preview.py`, `test_session.py`, `tested_drives.py`,
`time_left.py`, `tool_paths.py`, `track_place.py`, `track_proof.py`, `track_record.py`, `track_record_reads.py`,
`track_record_repair.py`, `track_record_sources.py`, `tray_lock_report.py`, `tray_reading.py`,
`unfinished_refix.py`, `unfinished_tests.py`,
`ungraded_record.py`, `unreadable_passes.py`, `unreadable_track.py`, `unreadable_words.py`,
`unrecognised_output.py`, `unsure_positions.py`, `update_attestation.py`, `update_check.py`,
`update_install.py`, `update_reply.py`, `update_version_guard.py`, `user_dirs.py`,
`user_settings.py`, `verdict.py`, `verification_gates.py`, `verified_read_chase.py`,
`window_system.py`, `work_progress.py`, `written_whole.py`.

**`src/platterpus/uiscript/`** (103):
`accuracy_grading.py`, `accuracy_verbs.py`, `accurate_stream_verbs.py`, `alongside_verbs.py`,
`applog_verbs.py`, `artifact_grading.py`, `artifact_verbs.py`, `block_verbs.py`, `blocks.py`,
`burst_verbs.py`, `callout.py`, `chosen_test.py`, `condition_grading.py`, `control_verbs.py`,
`ctdb_submission_grading.py`, `ctdb_submission_verbs.py`, `damaged_read_verbs.py`,
`deemphasis_grading.py`, `deemphasis_verbs.py`, `dependency_verbs.py`, `derived_blocks.py`,
`derived_grading.py`, `disc_gates.py`, `disc_ledger.py`, `disc_loop_verbs.py`, `disc_need_verbs.py`,
`disc_part_verbs.py`, `disc_put_back.py`, `disc_roles.py`, `disc_swap.py`, `disc_swap_verbs.py`,
`drive_declared_verbs.py`, `drive_free_verbs.py`, `drive_gone_stop.py`, `drive_speed_verbs.py`, `drive_state_verbs.py`,
`estimate_verbs.py`, `expected_warnings.py`, `file_name_verbs.py`, `find_script.py`, `folder_files_verbs.py`,
`folder_logs.py`, `folder_moves.py`, `force_stop_verbs.py`, `gated_flags.py`, `health_verbs.py`, `install_verbs.py`,
`kept_tracks.py`, `locked_eject.py`,
`locked_eject_record.py`, `locked_eject_verbs.py`, `offset_grading.py`, `offset_verbs.py`,
`open_close_verbs.py`,
`permutation_grading.py`, `permutation_verbs.py`, `prebuilt.py`, `pregap_grading.py`, `pregap_verbs.py`, `probe_grading.py`,
`probe_verbs.py`, `read_paths.py`, `record_grading.py`, `record_verbs.py`, `repair_accuraterip_grading.py`,
`report.py`, `ripper_build_verbs.py`, `run_block.py`, `run_estimate.py`, `run_lengths.py`,
`run_folder_watch.py`, `run_notice.py`, `run_progress.py`, `run_sizes.py`, `run_timing.py`, `runner.py`, `scan_verbs.py`,
`script.py`, `script_files.py`, `script_values.py`, `scripted_rip_dirs.py`, `search_eject.py`,
`search_eject_verbs.py`, `section_history.py`, `section_results.py`,
`sigterm_world.py`, `speed_check_verbs.py`, `step_costs.py`, `step_holds.py`, `step_label.py`, `stop_track_verbs.py`, `tag_grading.py`,
`tiers.py`, `timing_grading.py`, `timing_verbs.py`, `track_record_grading.py`,
`two_rips.py`, `two_rips_verbs.py`,
`transcript_so_far.py`, `unanswered_dialog_guard.py`, `unknown_disc_verbs.py`, `verbs.py`, `walkthrough_verbs.py`.

**`src/platterpus/adapters/`** (40):
`accuraterip_db.py`, `accuraterip_offsets.py`, `accuraterip_offsets_data.py`, `at_once.py`, `cache_probe.py`,
`cache_probe_folder.py`, `cover_ahead.py`, `cover_art.py`, `cover_list.py`, `cover_retry.py`,
`ctdb_client.py`, `ctdb_metadata.py`,
`ctdb_parity.py`, `ctdb_submit.py`, `cyanrip_backend.py`, `cyanrip_name_lengths.py`,
`cyanrip_shared_names.py`, `derived_verify.py`, `disc_look.py`,
`drive_declarations_probe.py`, `drive_flags_args.py`, `flac_rewrite.py`, `flac_verify.py`,
`hdcd_detect.py`, `id3_lyrics.py`, `lrclib.py`, `lrclib_query.py`, `made_ahead.py`, `metaflac.py`,
`mp3_replaygain.py`, `musicbrainz_client.py`, `reread_time_limit_args.py`,
`reread_until_accuraterip_args.py`, `rip_backend.py`, `ripper_log_verify.py`,
`speed_check_probe.py`, `speed_check_read.py`, `stop_track_file_args.py`, `tool_run.py`, `transcode.py`.

**`src/platterpus/ctdb/`** (38):
`calibrate.py`, `coverage.py`, `crc.py`, `decode.py`, `decode_ahead.py`, `diagnose.py`, `differences.py`, `gf16.py`,
`localise.py`, `matching.py`, `metadata.py`, `metadata_checks.py`, `repair.py`,
`repair_accuraterip.py`, `repair_apply.py`, `repair_commit.py`, `repair_disc.py`,
`repair_first.py`, `repair_plan.py`, `repair_promise.py`, `repair_run.py`, `repair_types.py`,
`repair_wording.py`, `rs_decode.py`, `submission.py`, `submission_check.py`,
`submission_dry_run.py`, `submission_eligibility.py`, `submission_gate.py`, `submission_names.py`,
`submission_record.py`, `sweep.py`, `syndrome_parity.py`, `syndromes.py`, `toc.py`,
`track_wording.py`, `verify.py`, `verify_parity.py`.

**`src/platterpus/old_rip/`** (14):
`ar_exact.py`, `ar_sweep.py`, `check.py`, `cue.py`, `disc_id.py`, `fix_offset.py`, `folder.py`,
`geometry.py`, `judge.py`, `outcome.py`, `repair_copy.py`, `report_file.py`, `shift.py`,
`wording.py`.

**`src/platterpus/deps/`** (25):
`build_notes.py`, `checks.py`, `container_identity.py`, `flatpak_footprint.py`, `fork_source.py`,
`host_setup.py`, `host_teardown.py`, `install_footprint.py`, `manager.py`, `published_builds.py`,
`registry.py`, `resolvers.py`, `ripper_install.py`, `ripper_latest.py`, `ripper_manifest.py`,
`ripper_offer.py`, `ripper_wrapper_probe.py`, `setup_failure_text.py`, `step_engine.py`,
`system_packages_marker.py`, `uninstall_cli.py`, `uninstall_plan.py`, `uninstall_runner.py`,
`user_locations.py`, `version.py`.

**`src/platterpus/parsers/`** (18):
`accuraterip_dbar.py`, `cd_info.py`, `cyanrip_cd_text.py`, `cyanrip_disc_blocks.py`,
`cyanrip_echo_guard.py`, `cyanrip_final_tags.py`, `cyanrip_info.py`, `cyanrip_log.py`, `cyanrip_offset_search.py`,
`cyanrip_preemphasis.py`, `cyanrip_run_notes.py`, `cyanrip_unclaimed.py`, `drive_list.py`,
`eac_log.py`, `lrclib_reply.py`,
`metaflac_tags.py`, `pregap_peak.py`, `rip_log.py`.

**`src/platterpus/ui/`** (85):
`accessibility.py`, `album_menu.py`, `clean_up_dialog.py`, `cover_again_row.py`, `cover_thumbnail.py`,
`ctdb_album_offer.py`, `dependency_check_status.py`, `disc_info_panel.py`, `drive_picker.py`,
`drive_report_dialog.py`, `drive_setup_auto_check.py`, `drive_setup_dialog.py`, `drive_setup_speed.py`, `external_open.py`,
`failure_text.py`, `field_marks.py`, `find_release_dialog.py`, `format_ticks.py`,
`getting_started_dialog.py`, `guide_navigation.py`, `help_dialogs.py`, `hold_for_user.py`,
`host_setup_dialog.py`, `local_time.py`, `main_window.py`, `main_window_cache_check.py`, `main_window_closing.py`, `main_window_cover.py`,
`main_window_cover_again.py`, `main_window_cover_ahead.py`, `main_window_ctdb_cover.py`, `main_window_ctdb_metadata.py`, `main_window_ctdb_repair.py`,
`main_window_deps.py`, `main_window_disc_facts.py`, `main_window_disc_return.py`, `main_window_disc_text.py`,
`main_window_drive.py`, `main_window_drive_gone.py`, `main_window_drive_report.py`,
`main_window_drive_review.py`, `main_window_drive_speed.py`, `main_window_find_release.py`, `main_window_helpers.py`,
`main_window_kernel_link.py`, `main_window_one_start.py`, `main_window_picker.py`,
`main_window_promised_repair.py`, `main_window_provision.py`,
`main_window_remake.py`, `main_window_rip.py`, `main_window_rip_on_insert.py`, `main_window_run_tests.py`,
`main_window_selected_drive.py`, `main_window_settings.py`, `main_window_shared.py`, `main_window_stop_track.py`,
`main_window_tags.py`, `main_window_tray_poll.py`, `main_window_unfinished_tests.py`,
`main_window_update.py`, `main_window_work_time.py`, `message_boxes.py`,
`no_drive_notice.py`, `old_rip_dialog.py`, `plain_text.py`, `post_rip_record.py`,
`release_picker.py`, `rip_controls.py`, `rip_progress.py`, `ripper_picker.py`, `scroll_guards.py`,
`setting_homes.py`, `settings_dialog.py`, `settings_groups.py`, `setup_needed_notice.py`,
`status_colours.py`, `status_notes.py`, `svg_render.py`, `track_results.py`, `track_table.py`,
`uninstall_dialog.py`, `unknown_album.py`, `unsure_positions_dialog.py`, `window_modality.py`.

**`src/platterpus/ui/dialogs/`** (20):
`auto_center.py`, `centering.py`, `current_page_tabs.py`, `diagnostics_dialog.py`, `file_viewer.py`,
`fit_reassert.py`, `fit_scroll_area.py`, `front_events.py`, `manual_install.py`, `message_box_fit.py`,
`open_windows.py`, `pending_installs.py`, `quiet_presentation.py`, `run_notice_window.py`, `run_tests_dialog.py`,
`script_console.py`, `script_settings_box.py`, `stacking.py`, `tag_view_dialog.py`,
`tick_box_columns.py`.

**`src/platterpus/workers/`** (23):
`chase_passes.py`, `ctdb_repair_worker.py`, `ctdb_worker.py`, `dependency_worker.py`,
`derived_verify_worker.py`, `disc_info_worker.py`, `drive_list_worker.py`, `drive_setup_worker.py`,
`flac_verify_worker.py`, `host_setup_worker.py`, `mb_search_worker.py`, `mb_worker.py`,
`old_files_worker.py`, `old_rip_worker.py`, `rebuild_tools.py`, `repair_first_check.py`, `rip_worker.py`,
`ripper_update_worker.py`, `speed_check_step.py`, `track_rebuild.py`, `uninstall_worker.py`,
`update_worker.py`, `verified_read_run.py`.

Beside the top-level modules, `src/platterpus/` holds `rig_session.sh`, whose line is in §2's *Files that are not package modules*.

---

## 2. Per-module responsibility

One paragraph per module, no more. If a module's paragraph creeps beyond a few sentences, the module is probably doing too much.

### Top-level

- **`__init__.py`** — exposes package version (read by `pyproject.toml` and `--version` CLI). No runtime logic.
- **`__main__.py`** — invoked by `python -m platterpus`. Imports and calls `app.main()`. Stays tiny so packaging tools and AppImage entry points have a stable target.
- **`app.py`** — builds the `QApplication`, constructs the adapters via `composition` (the shared composition root) and the `DependencyManager`, constructs and shows the `MainWindow`, then starts the launch dependency check off the GUI thread (`run_dependency_check_async(launch=True)`, silent unless something is missing), reads the drives, and arms the automatic ripper check only when no script is in play (`docs/architecture.md` §3.12, §3.12a). Wires logging early so any failure during startup is captured. (Until 2026-12-21 this line said the check ran before the window appeared, which it has not done since it moved off the GUI thread.)
- **`composition.py`** — the composition root: `build_backend(cfg)` (constructs the cyanrip backend + the host-exported-path fallback) and `build_musicbrainz_client()` plus the shared `CONTACT_URL`. Both `app.py` (the GUI) and `preflight.default_context()` (the `--doctor` diagnostic) build their adapters here, so the two can never wire them differently. Construction does no I/O. (KDD-21.)
- **`config.py`** — pure-Python TOML config loader/saver. Reads `~/.config/platterpus/config.toml` via `tomllib` (stdlib in 3.11+), writes via `tomli-w`. Defines the `Config` dataclass, whose field defaults are the defaults, and a schema version (`SCHEMA_VERSION`). Atomic writes (temp file + rename) so a crash mid-save doesn't corrupt the file.
- **`user_settings.py`** — which `Config` fields are the USER'S (everything but `APP_STATE_FIELDS`), a snapshot of them, and `apply_user_edits` (Settings' OK writes back only what the user changed, so a value saved while the dialog was open is not reverted). Pure; shared by the Settings dialog, the acceptance run's restore, and the rip report's settings record.
- **`logging_setup.py`** — configures Python's `logging` module once at startup. Rotating file handler at `~/.local/state/platterpus/log.txt` (`paths.LOG_PATH`); a file that cannot be opened is reported and the app starts all the same, plus a console handler at INFO. A record may carry a shorter terminal line (`console_summary(...)` passed as `extra=`); the console formatter prints that while the file and the in-memory session buffer keep the full message — how `--install-ripper` shows one short line per container command while the log keeps every script whole. It also opens the problem log (`problem_log.py`). Project modules use `logging.getLogger(__name__)` everywhere; no module configures handlers itself.
- **`log_files.py`** — `LogFile`, the rotating file both logs are: stamped with the build, and opened again when its file or folder is deleted while the app runs, which used to end the log without a word (TASKS R462). `let_go(folder)` stops that for good; the uninstaller calls it just before it removes a folder.
- **`problem_log.py`** — `problems.txt`: every record at WARNING and up, beside `log.txt` in the app's own state folder (KDD-54's amendments, TASKS R462, R508).
- **`log_copies.py`** — the copies of the app's logs and histories in `Downloads/output-platterpus/logs`: made at the start, after each file to send and as the app closes, and taken back when the app's own folder has lost one, which is also how 0.7.143's logs move over (TASKS R508).
- **`crash_trace.py`** — the ends of a run that no Python code sees: a crash inside a library, a window that stops answering, a stop from outside, and an error in a place Python cannot raise from. Each run keeps one small file open in the state folder, where `faulthandler` writes every thread's position; the next start logs what is left there and removes it (TASKS R462).
- **`qt_messages.py`** — Qt's own warnings and last words, sent to our logs, each sentence at most three times a run (TASKS R462).
- **`diagnostics.py`** — the single process-wide collector that answers *"did anything go wrong on this rip, and what?"*. Every subsystem records a `Diagnostic` (severity, namespaced `subsystem.what` code, message, detail, tool, argv, tri-state exit code, where) and **one call writes to two sinks**: the text log *and* the report's `diagnostics` block (schema v16) — so the two artifacts can never describe the same event differently, which is how a fact captured in one and absent from the other used to read as "nothing happened". Four rules are encoded rather than remembered: *recording also logs* (a diagnostic only in the JSON is invisible to a user reading `log.txt`); *never raises* (a collector that can throw turns a diagnosable failure into a crash); *truncation is stated* (bounded head **and** tail with a counted elision, because a silent truncation reads as completeness); and *tri-state* (`None` for an exit code we never collected is a real answer and is never written as `0`). Thread-safe, because workers record from their own threads.
- **`paths.py`** — module-level constants for the user config dir, log dir, and any other path computed from `XDG_*` env vars or hard-coded fallbacks. Single source of truth so paths aren't recomputed at call sites. `OUTPUT_DIR` and its three folders are where everything the app generates for a person goes, and `STATE_DIR` (`LOG_DIR`) holds the logs and histories it works from (KDD-54).
- **`user_dirs.py`** — the desktop's own answer for a named folder (Downloads, Desktop), read from `user-dirs.dirs`, so a localised or moved one is found without running `xdg-user-dir`. Pure apart from that read; never raises.
- **`old_places.py`** — moves an older version's log and histories from `~/.local/share/platterpus` into the state folder, before the log opens (TASKS R442, R508). Never overwrites, never raises, and leaves subfolders for the clean-up; the install note goes with the settings, because losing it would lose what the uninstaller may offer.
- **`rip_records_folder.py`** — files cyanrip's diagnostics record of a finished rip under `riprecords/` in the state folder, once the rip's report bundle has its copy. cyanrip writes it in its working folder, the top of the music folder, where it was left loose until R442.
- **`old_files.py`** — the engine of *Tools → Clean up old files…* (TASKS R446): finds what Platterpus or cyanrip generated and no longer needs, by the names we write and nothing else, and clears what the person picked, each item checked again just before and just after. Never the app, its dependencies, the settings or the music, nor what the app still works from: the log in use, its histories and each drive's newest setup record. What it passes over it says, with the reason (`FoundFiles.left_out`, TASKS R509). Qt-free: the desktop's Trash is handed in as a function.
- **`offset_config.py`** — tells whether a read offset is configured (`is_offset_configured` — the GUI's `--offset` override **only**, because that is the one value that reaches cyanrip's `-s`) and how to describe the offset that will be applied (`describe_applied_offset`); backs the drive-setup wizard's first-run auto-offer. Pure, no I/O. **No other file is consulted:** until 2026-09-24 it also read a leftover per-drive offset from the config file of the ripper older versions used (`~/.config/whipper/whipper.conf`), as a reference line in the drive wizard and `--doctor` and as a drive-ledger seed. That read was removed; only the uninstaller still touches the file, to delete it (listed in `deps/install_footprint.py`).
- **`preflight.py`** — the `--doctor`/`scripts/preflight.py` checks: a no-disc, never-raise first-pass test of the rip environment (backend routing, drives, dependencies, network reachability). `default_context()` mirrors `app.py`'s composition via the shared `composition` root.
- **`parity.py`** — compares a rip's per-track Copy CRCs against an EAC baseline log (`output_reference/`, `docs/test-plan.md`); the bit-perfect-equivalence check. `decode_log_bytes()` sniffs the log encoding (EAC writes **UTF-16**; cyanrip and legacy-format logs UTF-8) so real EAC logs read correctly; format-agnostic across FLAC/WAV/MP3 (the Copy CRC is on the extracted PCM). `identify_baseline()` says who wrote a baseline (tri-state, by `eac_log_producer`), and `ParityReport.ok` refuses a baseline that is one of our own EAC-layout exports, which every rip matches by construction (2026-10-05).
- **`safe_int.py`** — `int()` that cannot raise, and the one guard behind every "never raises" parser. CPython 3.11+ refuses to convert a decimal string longer than 4300 digits, so a `int(match.group(...))` on ripper output is a `ValueError` waiting for a malformed line; this returns `None` instead. Deliberately its own module rather than a helper inside one parser — all of them need it and a second copy would drift.
- **`ripper_identity.py`** — which cyanrip binary produced a rip: the Platterpus fork, stock upstream, or **not determined**. Tri-state on purpose (Code conventions: *"say which build produced an artifact"*) — an unrecognised or absent build tag never reports "unmodified upstream". Classification lives here alone so the rendered log, the JSON report and the UI cannot describe the same binary three different ways. Keys on the fork *id*, never on the pinned sha: a build tag we did not produce cannot be required to match one we chose.
- **`ripper_standing.py`** — what the installed ripper build *means*, for a person: its version, commit and fork release, and whether it is approved, being tested in a handshake round, or not approved, with what that means for the rips. It decides nothing. The verdict is `handshake_approval.approve_ripper` (the check every rip records), the classification is `ripper_identity`, and the pins come from `deps/fork_source.py`, so Help → About and the ripper update offer cannot describe a build differently from the rip it makes. `name_build` is the one spelling of a build, and never pairs a version with a commit it does not belong to.
- **`handshake_note.py`** — the one reading of the fork's compiled-in `Handshake:` note, which carries two facts: whether the build says it was **released** (its `-- released build` / `-- NOT a released build` arm, decided at build time) and which **round** its tree was in (`OPEN` / `closed`). Added 2026-10-07 for round 31's E7, under which a release can be cut while a round is open: the audit and the approval cross-check each read the word *open* as *unreleased*, and both now delegate here, where the arm decides and the round word decides only for a note older than round 10. Tri-state: an empty or unfamiliar note is `not_determined`, never a negative. Pure.
- **`handshake_approval.py`** — whether the ripper that produced a rip is the build **both** projects affirmatively verified. A different question from `ripper_identity`, which answers *"fork, stock, or undetermined"*; this answers *"the build a closed handshake round approved"*, and it is checked **at rip time** because a release gate runs once on a machine that never rips a disc. Names both versions — ours and the ripper's — because a round approves a pin *for a named app version*, and two artifacts from the same ripper under different app versions are not interchangeable evidence. Tri-state: `not_determined` for an absent or unreadable build tag is a real answer and never a pass. Pure — no subprocess, no Qt — so the rip path, the report, the EAC-style log and `--doctor` all reach one answer.
- **`ripper_log_settle.py`** — waits, bounded, until the ripper's log carries the ripper's own completion footer, so nothing reads a file that is still being written. **Free on the normal path** (a rip read to EOF already has its footer) and only does work after a cancel, where the process we signal is the host-exported Distrobox *wrapper* and the process that writes the log lives inside the container and outlives it — so the wrapper's exit is no evidence at all. The discriminator is therefore *did we read the ripper's output to EOF*, which is the one fact the rip worker holds and nothing downstream can recover. **Two outcomes, and no inference between them:** the footer appeared, or we still do not know. The tempting quiet-window heuristic — *it stopped growing, so the writer is done* — is measurably wrong here (the log went quiet at the cancel and stayed quiet 6.6 s, because nothing kills the reader until the GUI's force-stop rescue reaches it), and concluding "settled" from silence is exactly the defect this module exists to remove: on 2026-09-09 one early read published `verdict "failed"`, `health_status: null` and *"Conclusive status report : absent"* about a complete, correctly-signed archival log. Pure and interruptible — no Qt, an injected clock, and an abandon predicate the shutdown path sets so window close is never held by a footer that is not coming. `docs/testing.md` §5.bg.
- **`redraw_run.py`** — how the rip worker's capture of the ripper's stdout keeps a **run of progress redraws**: its first line (where a read started), its last (how far it got, with the error count the log does not carry), and a `[platterpus] … N progress redraws elided here …` marker counting the rest, never a marker that counts zero. Head and tail with a counted elision, the *Diagnostic completeness* rule, applied per run. **Which** lines are redraws is decided once, in `rip_worker._is_progress_redraw`, and a track's outcome line never is: until 2026-10-05 the capture asked "does this line move the bar?" instead, and every `Track N read successfully!` went with the redraws (the cyanrip fork's round 30 lap 9 S29). Pure, no Qt; `report_artifacts` quotes its marker in the capture's label.
- **`ripper_exit.py`** — what the ripper's exit status says about **who ended the rip**, as the sentence a user reads when the ripper died without printing why. cyanrip's own codes are 0–5 (the fork's provider contract derives its whole exit inventory from source), so 128+N through the Distrobox wrapper — or −N from `Popen` — is a death by signal N, and podman's own 125 is the container tool failing. **A signal comes from software**, so the one thing it can say with certainty is that the disc and the drive are not the cause; which software sent it is not knowable from a number, so the sentence names candidates and never asserts one. The worker passes in whether *it* stopped the ripper, because a stop we caused described as coming "from outside" would send the user looking for a culprit that is us. Written after the 2026-09-24 acceptance run, whose whole-disc rip was killed when the container was stopped underneath it and whose status line read *"Rip failed — no diagnosis was captured"* over an exit 137 that was the diagnosis (`docs/testing.md` §5.br).
- **`ripper_exit_class.py`** — which **kind** of failure the ripper's exit status names, read by the build that ran. From `.25` (fork release 36) cyanrip exits 64 for an argument or flag it refuses and 74 when the disc or drive failed (provider contract P4); earlier builds and stock cyanrip exit 1 for both, so on them a 64 or 74 is `unclassified`, never a class the build cannot emit, and a build we cannot place is `not_determined`. Which builds speak the classes is asked of `ripper_exit.refusal_exit_code`, so the release threshold lives in one function. The rip worker reads the build tag off the `RipHandle` (the banner the backend reads at spawn), appends the class's sentence after cyanrip's own words, and the report records `outcome.ripper_exit_class` beside the code. `ripper_exit.py` keeps the signal and podman wording and is asked first.
- **`ripper_messages.py`** — recognising a cyanrip diagnostic in a stream of live output. Replaced a hand-maintained prefix tuple (`Invalid`, `Unable`, `Failed`, …) that missed 13 of the strings a re-derivation from source found, two of them ordinary hardware failures that reached the user as a bare "Rip failed." The matcher is **built from the ripper's own published format strings** rather than from anyone's guess at what a diagnostic looks like — the fixture and the code under test used to share that guess (`docs/testing.md` §5.ab).
- **`ripper_error_lines.py`** — the compiled diagnostic-line matcher (the published inventory through `ripper_messages.build_matcher`, plus the forward-tolerance prefixes), moved out of the rip worker on 2026-10-21 so the log parser asks a finished log the same question the worker asks each streamed line. `cyanrip_log.is_ripper_error_line` is the one predicate both call (it also excludes the secure re-read verdicts the matcher matches). Pure; importing it compiles one regex.
- **`ripper_line_wordings.py`** — the lines the fork's `.37` rewords (their round 44 lap 3 S20 to S35, lap 5 S5 to S9), each in its `.37` form AND its `.35`/`.36` form, with one meaning: what **kind** of line it is. `cyanrip_log.is_ripper_error_line` asks it first, so the worker and the parser agree: an expected condition (AccurateRip has no entry, cover art not looked up) is never a failure in either form, a diagnostic (a failed lookup, S20's open-failure cause, S33's overwrite refusal) always is, a warning (S29's naming tag, a tray lock not released) is recorded as `ripper.warning`, and the first stop notice (`Trying to quit` / `Stopping after this read; ...`) is never a failure, though `.37`'s opens with a fatal prefix. Also reads the overwrite refusal's path and stage, which `ripper_exit_class.explain_failed_exit` turns into its own sentence at exit 64. Pure, never raises.
- **`ripper_message_inventory.py`** — **generated data**, and the provenance matters more than the content: the fork's **P5** diagnostic inventory as published in a handshake round, which is what `ripper_messages` is measured against. Regenerating it is a handshake step, not an edit.
- **`cyanrip_cli.py`** — the parts of cyanrip's command-line contract that more than one layer needs (notably the version-probe flag set, which spans 0.9.3, stock 0.9.4 and the fork). Small on purpose: the *rip* argv lives in `adapters/cyanrip_backend.py` (the adapter seam, Critical rule #1) and dependency probing lives in `deps/`. It exists because the wizard's in-container shell snippet and the Python probe must not disagree about how to ask cyanrip its version — they did, and a rejected flag exits non-zero, which every probe here reads as *"the tool is not installed."*
- **`live_read.py`** (2026-12-28, TASKS R507) — a child's lines heard while it still runs (`LiveRead`): its two pipes read by a thread each, with `Popen.communicate`'s own contract, for `killable.py`'s `run(on_line=…)`, which starts, bounds, kills and reaps the child as ever. Asked for by one script step, which must know when cyanrip has begun to read.
- **`after_rip_programs.py`** (2026-12-28, TASKS R522) — the one `KillableJob` under which `flac` and `ffmpeg` check and copy a finished album (`adapters/tool_run.py`, `derived_verify.py`, `ctdb/decode.py`), so the close can end them (`end_all`) and nothing more is started. A run it ended says so (`ToolRun.ended_by_close`) and is no failure in any record. Only programs that read, or that write to a temporary name of ours, may be in it; `tests/test_after_rip_programs.py` lists the four modules that start one outside it, each with its reason. No Qt.
- **`leftover_temporaries.py`** (2026-12-28, TASKS R522) — removes our own half-made files (`sibling_names`' transcode, ReplayGain, lyrics and re-read endings) from an album's folder before its cover and copies are made: only regular files, and only those unchanged on the disk for ten minutes, by `st_ctime`, since another rip into the folder may still be writing. No Qt.
- **`killable.py`** — run a one-shot child process that another thread can actually kill. `subprocess.run` hides the `Popen`, so there is nothing to signal and a `cancel()` over it is a false promise (Critical rule #9). Uses `start_new_session=True` so a group kill cannot hit our own process group.
- **`hard_exit.py`** — exit the process without running interpreter teardown. Exists because of the v0.5.8 `SIGABRT`: CPython clears module globals during shutdown, so the retention list that keeps an abandoned `QThread` alive drops its last reference *there* and `~QThread()` aborts. Flushes the log first, because `os._exit` does not. Critical rule #9.
- **`medium_select.py`** — pick the medium of a MusicBrainz release that matches the disc in the drive. A release can hold several media (disc 1, disc 2, a bonus DVD) and only one is loaded; this is the single shared answer so no code path re-guesses it.
- **`rip_files.py`** — which audio files did **this** rip write. Every post-rip check needs the same list (the CTDB verify builds the disc TOC from it, the FLAC integrity verify decodes each one, the derived-format verify compares against it), so the answer is computed once here rather than three times with three subtly different globs.
- **`rip_addendum.py`** — the record that says *"the log beside me is superseded for these tracks"*, written when the per-track auto-fix swaps a converged re-read in for the first pass's bytes. It is a **sidecar** (`<log stem>.platterpus-addendum.txt`), and that is the whole design: it used to be appended to cyanrip's own `.log`, which ends with a `Log FUN512:` self-checksum that `cyanrip --verify-log` **rejects trailing content** for — so every auto-fixed disc shipped a log the ripper called modified, and our own integrity check could not see it because it verified a file we wrote against a checksum we computed (round 7 lap 10, H1). Two consequences worth knowing before editing it: the ripper's artifact is left **byte-exact**, and `read_log_with_addendum`/`with_addendum` are the *only* sanctioned way to read a rip log back — a re-parse that reads the log alone gets checksums for bytes that are not on disk, which is the bug the addendum existed to fix in the first place. It also supersedes the **whole** per-track record (AccurateRip v1/v2/+450 and the secure-re-read verdict), not just the CRC, because the CRC-only version left the archived AccurateRip values describing the read we deleted (H5).

- **`rip_audit.py`** — the engine behind `platterpus --audit-rips`: audit a whole library of finished rips with no disc and no re-rip. Written after the v0.6.1 hardware test plan turned out to be a checklist of things to open and read by hand. Each check states why it has nothing to say when it has nothing to say, and `run_checks` carries a floor so a silently-mute check is impossible rather than discouraged.
- **`report_writer.py`** — performs the rip report's write on a background thread instead of the GUI thread. `rip_report.write_report` was called inline on the strength of its own docstring — *"writing a small JSON file is cheap, so this is safe to call on the GUI thread"* — and that sentence is why nobody measured it for six releases. Real reports are **5.2 MB / 46,594 lines** (the `debug` block alone is budgeted 8 MiB): ~46 ms to serialise, 15-40 ms for the atomic write and its two `fsync`s on local SSD, **206 ms** into a directory holding fresh FLAC writeback — six to eight times per rip. One worker (two writers on one file is a torn artifact), a single newest-wins pending slot (lossless, because every write carries all accumulated results — the same property the 750 ms debounce relies on), and ordering guaranteed by construction so a stale write can never regress the file to an earlier revision and still parse. `stop()` ends the thread, not the writer: a submit afterwards restarts it, because dropping a report is worse than writing one late.
- **`rig_check.py`** — Platterpus's half of the **cyanrip seam check**, the interface the fork's seam packet (2026-08-10 §4b) asked for so both projects append to one `MANIFEST.txt` instead of producing two piles to reconcile. Its headline check needs no disc: compose exactly the argv a real rip would send — through the *real* argv builder, so a flag that stops being emitted disappears from the check on the next run — run the ripper against a device that cannot open, and read `invocation` back out of cyanrip's own diagnostics record, which compares what the binary **received** against what we **composed**. Four statuses and the distinction is load-bearing: **`SKIP` means did not run**, so a session that never found the rip cannot render as one where everything passed, and an unrecognised build tag is `INFO`, never a negative verdict. Reached two ways on purpose — the `rig-check` script verb (where this project's tests are written) and `--rig-check` (which their script calls) — as two thin callers of one function, never two implementations.
- **`report_types.py`** — the `.platterpus.json` shape, as `TypedDict`s: the single source of truth for what `rip_report` writes and `rip_compare` reads (first written at schema v9; the live number is `rip_report.REPORT_SCHEMA_VERSION`). Derived from what the code actually emits, which is why it is types rather than prose (Critical rule #10 — no untyped dict as a pseudo-struct).
- **`report_artifacts.py`** — embeds a rip's companion **text** files (the ripper log, the EAC-style log, the cue) inside the JSON report, so the one file a user uploads when something looks wrong actually carries the evidence. Text only — Critical rule #8 forbids audio anywhere near the repo, and a report is not an exception.
- **`ripper_manifest.py`** — parses the cyanrip fork's published `release-manifest.json` ("is a newer *ripper* build out?"), and places a build our own record (`fork_source.FORK_RELEASE_SEQ_BY_PIN`) does not hold yet by the fork's own row for its commit (`RipperManifest.row_for_commit`, TASKS R389): the update offer and the Full acceptance run's de-emphasis grade both ask it. Three rules the fork asked for, each a real defect avoided: order by the monotonic `release_seq` and **never** by the version string (the fork's version is upstream's plus SemVer *build metadata*, which the spec says must be ignored for precedence — a version comparison would see equality forever and never offer an upgrade); read the channel from the manifest and **never** sniff the string for "beta" (we spell a pre-release `b1`, they spell it `-beta.1`); and refuse a `schema` we do not implement rather than guessing at its fields. Also an **argv chokepoint**, not merely a parser: the `commit` field becomes a `git checkout` argument inside the container, so it is refused unless it is a bare lowercase hex sha. Never raises; `None` means *not determined*, never "up to date". Carries `CancellableFetcher`, whose `cancel()` closes the socket so a blocked read is genuinely interruptible.
- **`ripper_offer.py`** — composes the manifest with *our* record to decide what to tell the user. **Notice and offer; nothing here installs anything**, because taking a build no closed round has approved makes every subsequent rip report `ripper_handshake_approval: unapproved` — correct, and not something an updater may do silently to a library of archival records. Distinguishes "not determined" (unreachable manifest, or an installed build outside the numbered release sequence, e.g. a mid-round trial build) from "up to date", and states the consequence in the offer itself.
- **`ripper_latest.py`** — the resolver behind `--install-ripper latest` / `latest-beta`, for a *script* that wants "whatever the channel says" without pinning a sha. Reads the channel's head from the manifest — the channel by its key, as `ripper_offer` does, so the two cannot disagree about what "the beta build" is — and hands that row's commit, with the version and `meson setup` options the manifest states for it, to `fork_source.target_for_commit`; from there it is an ordinary `--install-ripper <commit>` through the same step engine. **Not a new install path and not the default**: a bare `--install-ripper` still builds what a closed round approved, and an unreadable manifest is a refusal naming why — never the approved build instead, because a script that asked for the channel head and silently got something else would record the wrong build as the one it tested. Never raises.
- **`ripper_install.py`** — installs one cyanrip fork build, and is the ONE function behind both callers that do it: `--install-ripper` (which prints what it returns) and the acceptance script's `install-ripper` verb (which runs it on a helper thread). Moved out of `app.main` on 2026-10-21 for the timed rip, because a verb and a flag doing one job are two thin callers of one function. `resolve_cli_target` (commit, `latest`, or the approved build), `install_preamble` (the banner and, for an unapproved build, the derived note), `run_install` (the setup wizard's `HostSetup`, verdict = `is_ready`, cancel honoured between steps), `outcome_text`, and `RecordingRunner`, which wraps the engine's runner to keep each command's argv, exit code and bounded output for a transcript. `resolve_script_commit` decides what a script may install: a numbered fork release our record holds, the approved build, or the build under test, by keyword or by a hex commit naming exactly one; anything else is refused. Never raises; nothing here prints.
- **`update_check.py`** — "is a newer release published?" against the GitHub releases API (self-update, KDD-17b). Delivery is handled by `update_install.py`.
- **`drive_speed_state.py`** — pure, Qt-free reading of what the drive declares about its read speed (TASKS R255, the owner's word of 2026-12-01): page 2Ah's maximum and current read speed and GET PERFORMANCE's range from a cyanrip diagnostics record, the Pioneer settings reply when asked, the drive's SATA link from sysfs (port, link speed, transfer mode, speed-down count) and this boot's ID. Never raises.
- **`kernel_log.py`** — this boot's kernel messages about the drive for a run's window (TASKS R254, R255; journalctl approved as an optional, read-only host tool on the owner's word of 2026-12-02): `journal_argv`, `drive_lines` (only lines naming the drive's ATA port or its device; the journal's hostname field is never read; never raises) and `read_journal`, bounded, for a worker thread.
- **`c2_positions.py`** — the fork's K2 (round 45): from a `--read-c2 --diagnostics` record, per track, the reads the drive's C2 pointers flagged, how many of paranoia's error positions fall inside them, the C2-flagged reads that hold none, the reads refused C2 and the failed reads, read through `record_failed_reads` and `error_positions` so each key has one reader. A measurement, never a verdict. Pure, never raises.
- **`kernel_link.py`** — a rip's own SATA link check (TASKS R254): `check_rip_window` reads this boot's kernel log for the rip's window (through `kernel_log.read_journal`, bounded, for a daemon thread) and counts the link errors about the drive's ATA port and device (`LINK_ERROR`: exception Emask, SError, a failed command, interface fatal error, hard resetting link, a limited link speed, disabled, offline); `link_report_block` and `kernel_link_lines` give the rip report's `kernel_link` (schema v52) and the EAC-layout log's `SATA link` line. Read or not read is always said, never a silent none. Pure but for the read; never raises.
- **`rip_log_tally.py`** — every rip's log in a test run's bundle, counted (TASKS R355): `rips_made` counts the rips a run's steps made (app rips and `cyanrip` steps that rip), `tally_text` writes `RIPLOGS.txt`, the rips made against the rip logs the bundle carries, by album folder, and what the scan dropped, so a bundle short of a log says so instead of looking complete. And names them (R363): `rips_without_log` names each rip that left no log of its own by script line, with the album title (read back from the `album` step) or `-D` folder it used and what is known (no folder, a folder with no log, a log the bundle refused). Pure and Qt-free; `run_bundle_records.late_records` hands it the run's steps. And says what each count counts (R375): the folder count is headed as the rips with a folder of their own, the chase re-reads are counted apart (`chase_log_tally.py`), and a line names what it leaves out (a securing pass, whose log is carried beside its album's; a `cyanrip -I` probe, which writes none); `every_rip_without_log` adds the chase re-reads that fell short, for RIPLOGS.txt and UNGRADED.txt alike. And counts what the overwrite prompt's answers did (R401): `rips_made` binds each answer `overwrite_answers.py` reads to the rip it answered, so a Cancel owes no folder and a Replace into an earlier rip's folder in this run owes none of its own, and `by_design_lines` names each such step in RIPLOGS.txt as by design.
- **`overwrite_answers.py`** — what the overwrite prompt's answers did to a test run's app rips (TASKS R401; the owner's Full acceptance run of 2026-12-19 said *SHORT BY 2* over section H2's three designed rips of one title, one folder): `prompt_answer` reads the button an `answer-dialog` step's recorded detail says it pressed on *Album already ripped* (what HAPPENED, not the script's `click=`), `effect` says what that left the rip owing (Cancel: no rip; Replace: no folder of its own when an earlier rip of the title in this run made the folder; anything else, `ok` included, a folder as before), and the by-design wording RIPLOGS.txt uses. Pure and Qt-free; `rip_log_tally` is its one caller.
- **`chase_log_tally.py`** — the verified-read chase's re-reads in a test run's bundle (TASKS R375, the fork's round 46 lap 1 S16 and S17): each read runs in a temporary folder of its own, deleted after it, so no rip folder holds its log, and RIPLOGS.txt counted none of the 2026-12-14 run's 105. Their logs were carried, one section each of the album's `<album>.platterpus-verified-read.txt`; `count` sets the reads each rip's report records (`read_speed.retried_tracks[].verified_read_chase.attempts`) against the sections the bundle carries (`verified_read_chase.CHASE_SECTION_MARK`), names each file, says why any falls short (fewer sections, a file refused or bounded by the bundle, a report with no chase log), and gives the chase diagnostics records as a floor. Reads the rip folders on the bundle's thread; never raises.
- **`run_bundle_records.py`** — every record a test run's bundle must carry, ONE list for both bundle paths (TASKS R363; R361 was the two hand-written lists drifting): `RECORDS` (texts from memory, records written from the bundle's verdicts, files on disk); `gather`, one required keyword per in-memory record, called on the GUI thread by the session (`main_window_provision`) and the script console (`uiscript.runner._write_run_bundle`) alike; `late_records`, which writes `RIPLOGS.txt`, `UNGRADED.txt` and the accounting at the foot of `SOURCES.txt` (each record present with its size, empty, refused or absent with why) for both; and the readers behind `UNGRADED.txt` (the app log and its rotations from the run, the run's `kernel*.txt` captures, the journal at packing when a drive is named). Qt-free; never raises.
- **`ungraded_record.py`** — `UNGRADED.txt`, what went wrong in a run that no step graded (TASKS R363): how it ended; the kernel's link errors about the drive (`kernel_link.LINK_ERROR`) grouped into incidents, each placed against the step running then and its section; the app log's warnings and errors grouped by logger and message shape, the script's own step lines left out; the windows that came forward (R346); the rips without a log. Every list bounded head and tail with a counted elision; "not determined", never "none", for a source that could not be read. Pure; the parsers and the builder never raise.
- **`drive_tray.py`** — `cycle`: open the tray, wait, close it (`eject`, `eject -t`) and wait, without spinning the disc, until the drive reports it again (TASKS R255, the fork's round 44 lap 1 S17, on the owner's word of 2026-12-02). Bounded, never raises; for a worker thread.
- **`drive_declared_pages.py`** — pure, Qt-free, never raises (TASKS R265, the owner's word of 2026-12-04 on firmware and odd hardware edge cases): decodes the replies cyanrip already keeps in a diagnostics record's `drive_declared` (INQUIRY's vendor, product and firmware revision; GET CONFIGURATION's features and current bits; MODE SENSE (10)'s pages, with 01h's read retry count, 08h's read-cache switch, 0Dh's inactivity multiplier, 1Ah's idle and standby timers and 2Ah's tray lock and read speeds). Tri-state: a value not read is `None`. It asks the drive nothing.
- **`drive_declared_compare.py`** — pure, Qt-free, never raises (TASKS R265): one record's declarations as a `DeclaredSnapshot`, and `differences` between two by identity, feature and mode page byte, comparing only what both readings read.
- **`drive_speed_runs.py`** (2026-12-16, TASKS R315) — the drive-speed history read run by run, the one reading the chart and its text share: `group_runs` (by `Probe.run`, the script run's `started_at`; older probes, saved before it was recorded, by a gap of more than six hours or a new boot ID, which the table says), `newest` (at most 8 runs and 80 probes), `changes` (each move of the cap, within a run or between runs, across a restart, with another disc, a boot nobody read *not determined*), the title in words (`takeaway`) and the numbers a probe a line (`table_lines`). Pure; never raises.
- **`drive_speed_chart.py`** (2026-12-16, TASKS R315) — the drive's read-speed cap as an SVG chart in both themes: a dot a probe, each run in a band of its own, the cap from zero; a change a diamond with its two values written, a probe that read none an `×`, a restart a dashed line named `↻ restart`, the disc a letter, so nothing is colour alone; the title says what it shows and the description carries every number. Every test bundle carries it (`run_bundle_records` late record `drive-speed-history.svg`) and Help → Report this drive shows it. Deterministic and pure; `saved_probes` is the one small read. Never raises (a `hypothesis` property).
- **`drive_speed_compare.py`** — the comparison half (split at the size heuristic): `classify` says where the cap changed (within a run after a named step, or between runs across a restart, another disc, a SATA step-down, or nothing visible), and the probe history kept in the app's data folder between runs.
- **`install_health.py`** — pure, Qt-free checks of the installation the Full acceptance run's section S reports (the owner's word of 2026-11-25): each `.desktop` entry launches the installed AppImage, the exported tools are there, the drive has a saved offset and a cache verdict, and this launch's log holds no traceback. Also two of the lines About's Setup section shows (TASKS R248; Setup & Updates' until R348): `drive_setup_line` and `host_setup_line`, from the same `DriveSetupFacts` the run checks. Reads files only; never raises.
- **`update_install.py`** — download → checksum-verify → attestation-verify (`update_attestation.py`) → atomic self-install of an AppImage update (KDD-17b amendment), off-thread via `workers/update_worker.py`.
- **`drive_access.py`** — pure-stdlib `diagnose_drive_access()` classifying the no-drive case as `no_device` / `permission` (gives the `usermod -aG` fix) / `ok`. Probes are injectable for testing.
- **`drive_control.py`** — host-first best-effort `eject_drive()` and `force_stop_drive()` for a runaway drive on cancel. This is the one approved exception to Critical Rule #3 (force-stop only; see CLAUDE.md). `free_drive` (a stuck scan) lists the drive's holders and SIGKILLs each by name, never this app or a reader Platterpus started (`kill_holders_by_name`, TASKS R245, 2026-12-05).
- **`cancel_rescue.py`** — the post-cancel rescue's wait (TASKS R357, the fork's round 45 lap 11 S10 and S12): `rescue_after_cancel` asks `drive_control.device_is_held` once a second for up to `RESCUE_READ_WAIT_S` (120 s, the damaged disc's longest read, 81 s, plus half again) and sends nothing to a reader that lets go in that time, since the cancel's own SIGTERM reached it and a second inside its read would end it before its footer; a reader still holding the drive after the wait gets `drive_control.term_unsignalled_holders`' device-scoped SIGTERM, by PID, and the log says which case it was. The host cannot tell a reader the cancel reached from one it did not while either is inside a read, so it waits first. Every path ends with `ENDED_LINE`, the line `sigterm-world` waits for (R374). And it names what holds the drive by its command line, never as "the reader" (R376, the fork's round 46 lap 1 S20: on 2026-12-14 the holder was the script's own probe): `fuser` without `-k` and `command_line_of` (`/proc/<pid>/cmdline`, quoted, bounded), during the wait and at the bound, read-only. **It signals only the cancelled rip's own reader** (R377, the owner's decision of 2026-12-16): the holder whose command line names the rip's own `--diagnostics` record (`record_name_in`, `cancelled_reader_only`, the step's `spare`); every other holder is named and left alone, a rip with no record has nothing signalled, and a new rip's Start stops the rescue (`stop`). Run on the rescue's daemon thread; never raises.
- **`exit_audit.py`** — the exit check: once the exit work is joined, whether anything still holds the drive and which ripper still runs, asked of the host (`fuser`, `pgrep`) and written to the log, tri-state. It looks again for up to five seconds while something is still there, because a killed reader ends only when its read returns, and says how long a leftover one has run (TASKS R466). `finish` joins and checks, for the restart after an update (TASKS R465). It reports; it does not kill.
- **`exit_work.py`** — work the process must finish after the window has gone. Today that is one job: stopping the ripper after a quit mid-rip, so cyanrip gets its SIGTERM grace (108 s, twice the longest single read filed from the rig's drive) to write the end of its log. `closeEvent` hands the stop to `start`, the window closes at once, and `app.main` calls `wait` after `app.exec()` returns and before `hard_exit`. `hard_exit.exit_without_teardown` joins it too, for the ways out that skip `app.main`, the restart after an update among them (TASKS R465). The join is bounded by each job's budget. It exists because a daemon thread the interpreter kills part-way leaves the reader holding the drive, and waiting on the GUI thread froze the window (the fork's round 30 lap 5 S17, 2026-09-30).
- **`help_content.py`** — the User Guide Markdown kept *in code* (not packaged data, to dodge AppImage package-data pitfalls); rendered by the Help dialogs.
- **`colour_tokens.py`** (2026-12-16, TASKS R315) — every colour Platterpus draws with, in one Qt-free place: the status variants and the backgrounds they are measured on (moved here from `ui/status_colours.py`, which re-exports them), and the pictures' colours by role (`surface`, `panel`, `ink`, `muted`, `accent`, …), each a light and a dark value. The pictures' values are the owner's one look for all their public projects (TASKS R514, 2026-12-28). Text roles are held to 4.5:1 and graphic roles to 3:1, on the page, the band and the panel, by `tests/test_svg_pictures.py`. Pure.
- **`svg_picture.py`** (2026-12-16, TASKS R314 to R316) — pictures drawn as SVG from Python with no drawing library: `Picture` (rectangles, lines, arrows, dots, text), an estimate of text width wide enough for DejaVu Sans, and ONE style block that colours every element by role, light by default and dark under `prefers-color-scheme`. Qt's renderer ignores that media query, so `for_theme` swaps the block for one theme's values. Deterministic. Used by `scripts/emit_diagrams.py` and the drive-speed chart. Pure.
- **`getting_started.py`** — the contract the getting-started walkthrough's parts share (KDD-42): the **shot list** (each picture's stem, kind — `still`, `loop` or `desktop` — step and alt text), the guide's text loader with a fallback for a broken package, the reader of its image references, and the README rendering `scripts/emit_getting_started.py` writes. The walkthrough script shoots under the stems, `scripts/build_walkthrough_media.py` builds the final files, the viewer and the README show them, and `tests/test_getting_started.py` holds each pair together. `SHOOT_STATUS` is `pending` until the shoot lands the pictures. Pure.
- **`appimage_integration.py`** — first-AppImage-run self-integration (KDD-17a): one-time, dismissible offer to write the app's own `.desktop` + icon into the user's menu and set the AppImage executable. No-op for source/pipx installs (detected via `$APPIMAGE`).
- **`app_icon.py`** — locates the packaged SVG logo for the in-app window icon; best-effort, returns `None` (caller skips the icon) if the resource or the Qt SVG plugin is missing.
- **`option_labels.py`** — the single naming convention every *option* in Settings follows (`Name — descriptor in sentence case (qualifier)`; Title Case with a `[Qualifier]` until the owner's word of 2026-11-17, UX review W1) plus the pure `check_option_label()` that enforces it, and the shared `CUSTOM_LABEL` the Goal and naming-scheme combos both use. Written after the maintainer read the dialog on real hardware and found five dropdowns phrased five different ways; the checker exists rather than a style note because *a comment where a check belongs is not a fix* — `tests/test_option_labels.py` sweeps every item of every combo in the constructed dialog, so a dropdown added later is covered without anyone remembering the rule.
- **`uiscript/verbs.py`** — the **closed vocabulary** of the in-app test language, held as *data* rather than as branches in the runner, because it is the security boundary: widening the scripting surface has to be a deliberate edit to one table. Carries each verb's arity, whether it is `implemented` yet, and one line of help. It has **no escape hatch**: `eval` and `call` were reserved behind an "allow unsafe verbs" opt-in, never built, and removed with it on 2026-09-30, and `test_uiscript.py` refuses their return — and the console's reference is *rendered from this table*, so it cannot advertise a command that does not run.
- **`uiscript/script.py`** — the parser: script text in, `Step`s out, and it **never raises**, because a script is external input and a traceback on line 12 of a 60-line batch destroys the other 59 results. Also home to `sanitise_cyanrip_args`, which re-establishes the argv chokepoint for the one path that bypasses it — by **delegating** to `assert_metadata_lookup_disabled` rather than restating its rule.
- **`uiscript/runner.py`** — the executor: **one step per `QTimer` tick**, never a loop. A loop would freeze the GUI thread for the whole batch and deadlock the first time a step opened a modal; timers keep firing inside a nested event loop, which is what lets a script drive a modal dialog at all. Its `screenshot` verb records a **window manifest** beside the PNG, because `QWidget.grab()` returns a valid pixmap for a dialog that was never shown.
- **`uiscript/find_script.py`** — resolves the path an operator typed for `--run-script`, comparing filenames with ASCII separators and case removed so `round08joint.txt` and `round-08-joint.txt` are one name. Exists because a rig run was lost to exactly that mismatch (2026-08-13): the same artifact is spelled one way by the cyanrip fork and the other way here, and a path is an exact-match string. **Normalisation rather than a naming rule**, because a rule binds only whoever last read it and this artifact crosses two repositories, a chat client and a file manager — none of which read anything; the comparison is also symmetric, so neither project has to be the one that changes. Deliberately not fuzzy: two names match only when identical after normalisation, and two candidates are a **refusal** listing both, never a guess — silently picking one is how you get a confident transcript of the wrong file, which is the defect this module ends rather than relocates.
- **`uiscript/read_paths.py`** — finds the file a script's `cyanrip` step tells the ripper to read (`--verify-log`, `--cover`), by `find_script.normalise`'s rule, folder by folder. As typed when it is there; else the one near name, said in the step's record; with none, or more than one, the ripper is not run and the step after it has nothing to grade, so `expect-exit 1` cannot pass on a file that could not be opened (TASKS R338). Runs off the GUI thread; never raises.
- **`uiscript/tiers.py`** — the **pure half** of round 18's tiered acceptance procedure: tier-number parsing and the `PruneLedger` that answers *"is this step resting on something already known broken?"*. Separated from the runner because those are **decisions**, testable without a GUI, and because the rule they encode is the one a later reader must not get wrong — a pruned step is `BLOCKED` (*prevented*: it wanted to run and could not, and the record names the prerequisite), never `SKIPPED` (*declined*), which would claim someone chose to leave it out. Only FAIL and ERROR prune: a block that was itself blocked established nothing, and propagating from it turns one real failure into a cascade whose reported cause is two removes from the defect. **Scaffolding only** — it fixes no meaning for tiers 0–4 and assigns no tier to any script; those are round 19's to settle with the fork, and a procedure only one side has decided is not a procedure.
- **`uiscript/run_sizes.py`** — the acceptance run's three **sizes**, Quick (about 15 minutes), Standard (about an hour) and Full (4–6 hours), cut from ONE script. Named *sizes*, not tiers, because `tier` is round 18's pruning word, shared with the fork. A section's `run-size` line names the SMALLEST size that runs it, so Quick ⊂ Standard ⊂ Full holds by construction: there is nothing a script could write to put a section in Quick but not Standard. Free per-section checkboxes were refused because each combination would be a test nobody had run, and its pass evidence of nothing. A step the size leaves out is `SKIPPED` (declined, in round 18's vocabulary: the operator chose the smaller run), recorded rather than dropped, and it is the only skip `RunReport.ok` forgives. **Only Full counts as evidence**; the transcript and report of any other size say so.
- **`uiscript/artifact_verbs.py`** — the verbs that grade what a rip left on disk (`expect-album-audit`, `expect-accuraterip`, `expect-ctdb`, `expect-tags`, `expect-cover-art`) and `track-title`, as a **mixin** `ScriptRunner` inherits, so the handlers stay reachable by name while the runner (4,600 lines when this was added) does not grow. Each waits for the rip's report to settle (`artifact_grading.settle_state`, the predicate `expect-verification` also uses) and then records one grade. Added 2026-09-30, when it was found that no acceptance step had ever read a report's verdicts, its self-audit, the cue or a FLAC.
- **`uiscript/artifact_grading.py`** — the pure graders of a rip's **record** (its report and the ripper's log), each **delegating** to the product's own predicate rather than restating it: the self-audit is `rip_audit.CHECKS` re-run and attributed per check, AccurateRip is `verdict.accuraterip_state`, which rips owe a result is `rip_report.UNFINISHED_RIP_STATUSES`. Tested against the committed round-29 reports.
- **`uiscript/expected_warnings.py`** — the warnings an acceptance run expects rather than fails, each tied to the one binary it is expected on. Today one: the handshake check's open-round warning, expected only when the report shows a clean fork tag naming the build under test (asked of `fork_source.is_the_build_under_review`), our verdict `unapproved`, and the note naming the reviewing round. The product's own audit keeps warning users; only the acceptance grader consults this (maintainer, 2026-10-06).
- **`uiscript/walkthrough_verbs.py`** — a **mixin** on `ScriptRunner` for the getting-started guide (KDD-42, W3): `callout <n> <label…>` marks the one visible button, group box or label that reads `<label>` (exact, mnemonics and whitespace normalised, or a prefix with a trailing `*`), and the next `screenshot` draws the mark through `_render_with_callouts`, failing the picture if a mark could not be placed. Keyed on the words the user reads, so a renamed button fails the walkthrough instead of shipping a picture that points at nothing.
- **`uiscript/burst_verbs.py`** — a **mixin** on `ScriptRunner`: `record <name> <seconds> <fps>`, a bounded burst of main-window frames on a `QTimer` (never blocking the GUI thread), with a manifest that counts every lost frame and fails the step on one. The frames become the guide's GIFs (ffmpeg, KDD-42 W4).
- **`uiscript/callout.py`** — the drawing behind `callout`: an amber outline over a white halo and a numbered badge kept on the picture, scaled by the capture's device pixel ratio, painted onto the captured image and never onto the window. White on the amber measures 5.0:1. No window, no event loop.
- **`uiscript/tag_grading.py`** — the pure graders of the **FLAC files**: tags compared against the track table (the user's intent, not our escaped argv), and cover art against `cover_art.plan_actions`'s answer for the mode. Split from `artifact_grading` by what it reads. Also `render_tags`, one FLAC's tags as screened text for the run folder, because the bundle carries no audio (the fork's round 30 lap 3 S24).
- **`uiscript/probe_verbs.py`** — the verbs that ask about the rig rather than a rip, as a second **mixin** on `ScriptRunner`: `expect-newest-pair` (round 30's D3: the fork's newest release across both channels is the build this app reviews, and this app is our newest), `expect-found-offset` (the previous `cyanrip -f`'s summary against the drive's set offset) and `cache-probe` (`cd-paranoia -A` through the drive setup's adapter, INFO whatever it says, its output saved to the run folder). Every read that can take seconds runs on a daemon thread that touches no Qt; the runner's deadline polls it, and a wait that ends without its answer calls `_deadline_cancel` to kill the child. Added 2026-09-30 for round 30.
- **`uiscript/probe_grading.py`** — the pure graders behind them. `grade_newest_pair` fails a half it cannot read, because a run on a pair not shown newest is not evidence. `parse_found_offset` reads cyanrip's own `Drive offset of … found` summary (`cyanrip@174a134:src/cyanrip_main.c:594-692`) and passes only a FINISHED search; it never raises, and has a property test saying so.
- **`uiscript/permutation_verbs.py`** — section J2's verbs, a third **mixin** on `ScriptRunner`: `set-library-scratch` (points `library_dir` at `<rips folder>/libraryscratch` by delegating to `set`, because the library folder must be absolute and the rips folder is known only at run time), `expect-library-move` (waits until the window's own `_last_rip_log_file` has moved into the library, then reads the folder) and `expect-rip-argv with|without <flag>` (the argv as spawned, from the settled report). Added 2026-10-05 for the TASKS row *"Permutations the acceptance test still does not run"*: no `-r`, no `-Z` in uniform mode, a fixed read speed and a library move had never run on hardware.
- **`uiscript/permutation_grading.py`** — the pure graders behind them. `grade_library_move` answers *not yet* until the album is inside the library, then needs the log, a report that travelled with it, and nothing left behind (a copy is not a move). `grade_rip_argv` grades the WHOLE-DISC pass, the one the settings alone produce, says what a later pass carried without grading it, and cannot pass on an absent argv or one without `-N`.
- **`uiscript/pregap_verbs.py`** — section P4's verb, a **mixin** on `ScriptRunner`: `expect-pregaps-agree` reads every cyanrip log under the rips folder modified since the run started (album logs, a script `cyanrip` verb's, each securing pass's `.platterpus-securing-pass.txt`) on a daemon thread that touches no Qt, and records `info` whether the lists agree (`✓`) or differ (`⚠`, every track named, also logged as a warning), `blocked` below the floor and `error` when the scan cannot run. The one grader that reads a whole run rather than one rip. Added 2026-10-14 (TASKS R10).
- **`uiscript/pregap_grading.py`** — its pure half: `read_gap_list` reads a log's Disc ID and `Gaps:` block through the product's own log parser, `compare` groups the readings by Disc ID and answers `agree`, `differ` (each `TrackDifference` says which logs read which frame count) or `not determined` when no disc had two readable lists. Never raises; rostered in the never-raises sweep.
- **`uiscript/offset_verbs.py`** — section E2's verb, a fourth **mixin** on `ScriptRunner`: `expect-offset-refusal` turns the read-offset override off, presses Start and grades the real *"Set up your drive first"* refusal, declining the wizard and putting the override back on every path (answered, a rip that started, a timeout, a stopped run). On a drive the AccurateRip list carries it records `UNREACHABLE` and touches nothing, because there the app applies the list's offset and rips. Added 2026-10-06 for KDD-41 C4. Its first emission of `UNREACHABLE` is why `RunReport.ok` forgives that outcome while every verdict sentence names it; `tests/test_uiscript_offset_refusal.py` ratchets which modules may emit it.
- **`uiscript/offset_grading.py`** — its pure half: `drive_in_offset_list` (shared with `set-drive-offset`, so the two verbs read the list one way), `start_blocker` (the refusals `rip` makes before pressing Start) and the N/A record's sentence.
- **`uiscript/unknown_disc_verbs.py`** — a fifth **mixin** on `ScriptRunner`, with its two pure graders beside it (one small file, not two): `expect-unidentified`, the mirror of `expect-identified` (no release id, placeholder rows, unknown-album mode on, Picard not set to launch, and the release picker not open), and `expect-unknown-record` (the settled report's `disc` block says `unknown: true` with no release id, no `tagging_failed` issue, and its files named after the titles in the track table (R430)). Added 2026-10-06 for the second acceptance script, `rig_scripts/unknowndiscacceptance.txt` (KDD-41 C4 (b)).
- **`uiscript/drive_state_verbs.py`** — a **mixin** on `ScriptRunner`: `record-kernel-log <label>` (info; the lines in the step and the run folder) and `cycle-tray [times] [held-is-measured]` (info per cycle, FAIL when the tray will not move; with `held-is-measured`, a tray that will not open after a SIGKILLed `--lock-tray` rip is info, `tray_held_outcome`), each on a daemon thread, the step waiting on the runner's deadline. `drivecap.txt`, `drivespeed.txt`, the Disc census and the Full acceptance run's U2.
- **`uiscript/file_name_verbs.py`** — `expect-file-names` (TASKS R524): each ripped file's folders and name against the preview in Settings, `naming.render_preview` over the tags the rip was handed and the pattern it was started with, which `PostRipRecord` keeps beside the one Settings had. `grade_file_names` is the rule, apart from asking whether a file is there; blocked where the preview promises nothing (an empty tag, a name over 255 bytes).
- **`uiscript/force_stop_verbs.py`** — a **mixin** on `ScriptRunner` (TASKS R523): `force-stop-rip` (the window's own Cancel, then the *Force stop* button a cancel brings up; ends when the rip has) and `record-kept-tracks` (the tray closed and the files decoded on a daemon thread).
- **`uiscript/gated_flags.py`** — a `cyanrip` step's `(lock-tray)` and `(read-c2)` placeholders (our round 44 lap 4 S10): each expands to `.37`'s flag only for a build whose contract lists it, through `adapters/drive_flags_args.py`'s gates, else to nothing with a note beside the step; `(read-c2)` only beside a `--diagnostics` record (exit 64 without one). Called by `uiscript/script.py`'s `expand_identity` after `(diagnostics)` expands; `drivecap.txt` and `drivespeed.txt` use them.
- **`uiscript/disc_swap.py`** — `swap-disc`'s grammar and `SwapWatch`, pure (TASKS R260, the owner's choices of 2026-12-04): when a disc the window read counts as new (other than the one taken out, read after it left, and for a census not read before), and when a census ends (the tray closed empty, a disc already read put back).
- **`uiscript/disc_swap_verbs.py`** — a **mixin** on `ScriptRunner` (its one wait, `_wait_for_disc`, is `next-disc`'s too since TASKS R388): `swap-disc [minutes] [until-none | optional | back | again] <which disc>` opens the tray on a daemon thread (`drive_tray.open_tray`), says in the console which disc to put in (the runner's `announced` signal), and waits through the runner's deadline on what the window's own media poll and disc read concluded: a new disc is a PASS, a required swap that runs out a FAIL, a census that ends INFO; a census closes the release picker or unknown-album offer its new disc opens. Since TASKS R277, `optional` ends as a census does and DECLINES the rest of its part (the unknown disc), and `back` asks for the disc the run began with, passing at once if it is in (Z9). `again` asks the same way for the last disc a census counted. Since TASKS R388 the Full acceptance run's other discs come through `next-disc` instead, and `swap-disc` is left to the census (`until-none`, the All discs census and the Disc census) and to asking for the disc the run started with back (`back`, in the Full acceptance run and the console-close test); `decline-if-known`, which declined the old unknown-disc part on a disc MusicBrainz knows, was retired with that part.
- **`uiscript/transcript_so_far.py`** — `TranscriptSoFarMixin` on `ScriptRunner`: adds each step's lines to the run folder's `transcript.txt` as the step is recorded, so a crash leaves every step before it; the whole transcript takes the file's place when the run ends (TASKS R510).
- **`uiscript/disc_roles.py`** — what the Full acceptance run asks for, by what each disc IS, pure (TASKS R388, the owner's words of 2026-12-19: *"do not ask for specific disk, as not all people have that"*): the catalogue of needs (the disc you start with, required; a disc MusicBrainz does not know; a CD-R you burned; a scratched or damaged disc; two discs of one set one after the other), each with its generic name, the plain request, why, and the property a disc must have; `DiscFacts`, what the window concluded about a disc, and each fact with HOW it is known (measured, offered by the person, recognised as this rig's own disc by its MusicBrainz disc ID, not determined); and `RIG_DISCS`, the owner's two discs, which decide only whether a rig section runs, never what a person is asked for.
- **`uiscript/disc_ledger.py`** — one run's `NeedLedger`, pure (TASKS R388): a need is assigned to the FIRST disc that meets it while it is open (one disc fills every need it meets; none twice), a set is two discs of one release in a row, ending the loop declines what is still optional (a required need stays open, to fail), and `render_summary` gives the transcript's *Discs, and what each was used for* from the dict the report carries.
- **`uiscript/disc_gates.py`** — `if-disc`'s grammar and decision, pure (TASKS R388): `fills <need>`, `is <disc id>[,…]` (a section written for this rig's own disc) and `not <disc id>[,…]`, each disc ID validated against `disc_identity.MB_DISC_ID` at the boundary, so a mistyped ID is refused at its own line instead of declining every section it guards.
- **`uiscript/disc_need_verbs.py`** — a **mixin** on `ScriptRunner` (TASKS R388), holding the run's ledger of needs and discs and writing it into the run report each time it changes: `start-disc` (the disc the run starts with: MusicBrainz knows it, at least five tracks; its release is what `pick-release started` picks again), `classify-disc <label>` (which open needs the disc fills, from the window's disc ID, track count, MusicBrainz answer and release, and the probe's `Recordable:` line), `if-disc` (a section's gate) and `disc-needs` (the summary; a required need open fails).
- **`uiscript/disc_loop_verbs.py`** — a **mixin** on `ScriptRunner` (TASKS R388): `next-disc [minutes]`, the disc loop's ask: the needs still open in plain words, any disc this run has not read, through `swap-disc`'s own wait, then the disc readied to rip (a picker answered with the release of the disc before it, else its first row; the unknown-album offer accepted); the tray closed empty or a disc already read ends the loop and declines what is still optional. While it waits the console offers *This disc is damaged* (`offer_damaged`), recorded as offered, never measured, and never waited for.
- **`uiscript/disc_put_back.py`** — a **mixin** of the two swaps (TASKS R396): a disc put back to end a swap (a census's or the disc loop's end, an optional part skipped) has the question MusicBrainz opens for it answered by the step that ended on it, in its row, after waiting up to `SETTLE_S` for it (`answer_put_back`). `swap-disc` closes the picker or the unknown-album offer with Cancel; `next-disc` answers a picker with the release the run read for that disc (the disc you started with keeps its release for Z17's `pick-release started`), else Cancel, and closes the offer with Cancel. Until R396 the step ended on the disc ID, and the dialog sat for the run's 90 s guard.
- **`uiscript/disc_part_verbs.py`** — a **mixin** on `ScriptRunner`, with its pure graders (TASKS R388): `expect-recordable-disc` (the last rip's report says CD-R or CD-RW and carries its `recordable_disc` note) and `expect-disc-set` (a set disc's FLAC: DISCNUMBER its position, its total the release's, an ALBUM tag; on the second disc of a pair, the two numbers differ and the album names agree).
- **`uiscript/step_holds.py`** — a **mixin** on `ScriptRunner`: the steps a swap holds back (to the next swap after a required swap ran out, prevented; the rest of a census's `run-block`, declined, `StepRecord.declined_by_census`), and `skip-rest-if-failed`, which holds back the rest of a section, not the run.
- **`uiscript/drive_free_verbs.py`** — a **mixin** on `ScriptRunner`: `expect-drive-free [seconds]` asks `fuser -s` through `reader_release.await_reader_released` on a daemon thread, the step waiting through the runner's deadline: PASS free, FAIL still held at the bound, INFO when not determined (not a pass). Section J, after the cancel, before the drive is asked to read again.
- **`uiscript/alongside_verbs.py`** — a **mixin** on `ScriptRunner` for J3 (the fork's Q): `cyanrip-alongside <args>` runs one probe-only `cyanrip -I` line while a rip this script started reads, through `_do_cyanrip` itself (the sanitiser, the chokepoint, the rips folder), the one exception to that verb's live-rip refusal; only a `-I` line, only while a rip reads, and a probe killed at its limit never frees the rip's drive (`_CyanripJob.alongside`). Graded as information.
- **`uiscript/folder_files_verbs.py`** — a **mixin** on `ScriptRunner` for H3, cyanrip's own overwrite refusal (the fork's O): `record-folder-files <label> <folder>` keeps every file under a folder in the rips folder, its SHA-256, size and modification time, hashed on a daemon thread; `compare-folder-files <before> <after> <same|replaced>` judges a refusal (nothing written) or a replacement (every file written again) by the files themselves, never the log, and errors on an empty first snapshot.
- **`uiscript/stop_track_verbs.py`** (2026-12-16, TASKS R49) — a **mixin** on `ScriptRunner`: `stop-track [seconds]` presses *Stop this track* through the window's own handler for the rip the script started, then waits, bounded (600 s by default, at most 1800), for cyanrip to say what the stop did, passing with cyanrip's own line; when the control is greyed out (BLOCKED on a build without `--stop-track-file`) or cyanrip does not say it stopped in time (FAIL), it cancels the rip through the window's Cancel, so a damaged track's hours-long read never holds the run. `expect-stopped-on-request <track>` reads the finished rip's log from disk and passes when it says a stop on request ended that track's reads, in either `.39` form.
- **`uiscript/ctdb_submission_verbs.py`** (2026-12-16, TASKS R43) — a **mixin** on `ScriptRunner`: `ctdb-submission-dry-run <eligible|refused|compare>` waits for the rip's report to settle, then on a daemon thread builds exactly the submission a sender would POST (`ctdb/submission_dry_run.py`), never sending it, and writes it as `ctdbsubmission<line>.json`; `expect-ctdb-submission <entry>` compares the last one with CTDB's stored entry, read-only.
- **`uiscript/ctdb_submission_grading.py`** (2026-12-16, TASKS R43) — the handlers' pure and thread-safe half: `grade_dry_run` (what a record earns against `eligible`, `refused` or `compare`), `dry_run_path`, and `compare_dry_run` (the read-only lookup and parity fetch, then `ctdb/submission_check.py`); a lookup that fails is BLOCKED, never a pass.
- **`uiscript/damaged_read_verbs.py`** — a **mixin** on `ScriptRunner` for the damaged disc's Z3, Z15 and Z16 (the fork's K1, K2 and W): `compare-c2-positions` and `record-read-stalls <label>` read the diagnostics record the `cyanrip` step before wrote, on a daemon thread through `_off_thread`. INFO measurements; `compare-c2-positions` FAILs only when `--read-c2` was sent and the record, read, has no track carrying C2 pointers.
- **`uiscript/drive_gone_stop.py`** — a **mixin** on `ScriptRunner` (TASKS R419): after a step that failed, or one that used the drive, asks on a daemon thread whether the drive is still listed (`drive_presence.read_presence`), before the next step starts. Gone: the run holds, says *Your turn: check the drive's power and cable*, and goes on once the drive is back and the window has read its disc; after ten minutes it stops through `ScriptRunner.stop` in one sentence naming the drive, and its bundle is packed. The safe direction avoids the false stop: slow, busy, tray open, never seen, or no answer never stops a run.
- **`uiscript/run_folder_watch.py`** (2026-12-26, TASKS R436) — a **mixin** on `ScriptRunner`: the run's evidence folder and its session's rips folder are held open (`folder_watch.py`) and looked at every five seconds, before each write and at the end. One that left is made again at once, said once (`announced`, a transcript row: INFO when it was moved, ERROR when its files are gone), and the run goes on. A script's own rips folder is the user's and may be on a network share, so it is not asked about on this thread.
- **`uiscript/folder_moves.py`** (2026-12-26, TASKS R436) — `FolderMove`, one folder that left: which, where to, and its sentence, in the report (`folder_moves`) and the transcript's tail; `moved_places` gives the bundle the folders to pack from as well.
- **`uiscript/step_label.py`** (2026-12-26, TASKS R438) — a recorded step's own words and verb without its run's label (`[disc3] …`, `run_block.py`). Every reader of a step's source goes through it. Standard library only.
- **`uiscript/run_notice.py`** — the two notices a test run shows (TASKS R353): `RunNoticeMixin.current_notice` says, from the step in hand, whether the drive is moving by itself (`cycle-tray`, `eject-while-ripping`: don't touch the tray) or it is the person's turn (a disc to put in, a button to press, with the time left), or neither. Pure; the console shows it through `dialogs/run_notice_window.py`.
- **`uiscript/section_history.py`** — the Run tests estimate learns from real section times (TASKS R355): after every run, `record_run` appends each counted section's actual time against the model's figure to `run-section-times.jsonl` (sections a person waits on, and the last section of a run that ended early, left out); `factors_for` reads the last five runs and gives each section a factor, clamped to 0.5 to 5, that `run_estimate` applies (`learned_s`), sections that share a letter added up as one (TASKS R467), with stand-ins (`SEEDS`, the medians of the rig's five runs of 2026-12-16 to 23) for the four long sections that re-read hard tracks, F, N, R and Z9, until this machine has its own, and for a single test's section that does the same work (`SAME_WORK`). Pure but for the one append and read, both bounded; never raises.
- **`uiscript/accurate_stream_verbs.py`** — a **mixin** on `ScriptRunner` (TASKS R342, the fork's HW-30): `record-accurate-stream <label>` reads the `Accurate stream measured:` line the `cyanrip` step before printed, the U3 drive step that sends `.38`'s `--measure-accurate-stream` through the `(measure-accurate-stream)` placeholder (`gated_flags.py`, a build in `fork_source.BUILD_TAGS_ACCEPTING_MEASURE_ACCURATE_STREAM`). INFO for every answer, the wording kept when unknown; FAIL only when the flag was sent and no line came back. Pure reads on the GUI thread.
- **`uiscript/drive_speed_verbs.py`** — a **mixin** on `ScriptRunner`: `record-drive-speed <label>` (the cap from the record the preceding `cyanrip -I` probe wrote, with boot, disc and link; info) and `compare-drive-speed` (every rip record this run wrote plus the previous run's end; info, failing only when the cap was read under twice). The Full acceptance run's sections U and U2. And `record-speed-at-exit` (TASKS R507, the fork's HW-35): what the `cyanrip` step before it, sent with `-S`, printed as `Speed at exit:` (`.42` on), info for every answer.
- **`uiscript/drive_declared_verbs.py`** — a **mixin** on `ScriptRunner` (TASKS R265): `record-drive-declared <label>` decodes the record the preceding `cyanrip` step wrote (info); `compare-drive-declared <before|first> <after>` names what changed, info with a floor (a reading asked for and not read fails). The Full acceptance run's U, U2, R1 and R2.
- **`uiscript/kept_tracks.py`** — Qt-free (TASKS R523): which finished tracks of a rip ended by *Force stop* still hold the sound their log says (each file decoded, its CRC32 against the log's), and the verdict: a fault only on a build that promises to keep them (`track_record_sources.KEEPS_FINISHED_TRACKS_FROM`), a measurement on any other.
- **`uiscript/locked_eject.py`** — pure (TASKS R265's X7): the preconditions both X7 steps share, the time box, and the words; a refusal in `eject`'s "busy" or "in use" words is the kernel's (the device is open), said so, never the drive's lock. Since R267 also `lock_line` and `lock_gate`: the live rip's own `Tray lock:` row (read by `parsers.cyanrip_run_notes.read_tray_lock`) must say held before either step asks; `not held`, an unknown wording or no row within 300 s is "not measured" in the row's words.
- **`uiscript/locked_eject_record.py`** — X7's reading of its rip's own `--diagnostics` record (TASKS R402): a failed read's sense key 2, ASC 3Ah, ASCQ 02h (*tray open*; 01h *tray closed*) and its UTC, read through `record_failed_reads`, and page 2Ah's *Lock State* at the open and at exit through `drive_declarations.lock_bits` and `lock_bits_at_exit`; tri-state, never raises, and never words an absence as the lock holding. Its one disk read runs on the press step's helper thread; the rest, and the words `press_words` joins, are pure
- **`uiscript/locked_eject_verbs.py`** — a **mixin** on `ScriptRunner` (TASKS R265, the owner's *"Allow, as a measurement"*): `eject-while-ripping` (one CD-ROM eject request; refused, it settles at once with the rip reading on) and `press-eject-button [seconds]` (the person presses the drive's own button, answering with the console's *I pressed the eject button*, `answer_hand_prompt`), the one argued exception to `cycle-tray`'s refusal under a rip. Only under a rip this script started with `--lock-tray` on a build that lists it; the eject, the tray-status read and the close on daemon threads, the waits in the step's predicate on the GUI thread; a tray that opened is closed once the rip ends. Always info. Read-speed cap's G2, the Full acceptance run's X7.
- **`uiscript/search_eject.py`** — pure (TASKS R507's X8): the drive's button pressed while `cyanrip -f` searches (the fork's HW-36). Which build is worth calling a person over for (`build_problem`: the fork's `.42` on), when the search is reading a track (`reading`), the words shown, and what the search's ending means (`search_verdict`: a FAIL only where cyanrip said the disc had gone and did not exit 74, or read on until killed with the tray open).
- **`uiscript/speed_check_verbs.py`** — a **mixin** on `ScriptRunner` (TASKS R457): `speed-check`, the reading-speed check *Set up drive* makes, run from a script by the same step (`workers/speed_check_step.py`). Gathered, never judged, and nothing is saved with the drive: a test measures, and must not change what the person's rips do next.
- **`uiscript/search_eject_verbs.py`** — a **mixin** on `ScriptRunner` (TASKS R507): `ready-to-press [seconds]` (the person says they are at the drive; nobody is asked for an older build), `press-eject-in-search` (the search through the `cyanrip` verb, its lines heard as they come, so the words to press appear once it reads) and `record-search-stopped` (the ending read, the tray closed and waited for on a daemon thread). Read-speed cap's G3, the Full acceptance run's X8.
- **`uiscript/health_verbs.py`** — a **mixin** on `ScriptRunner`: `expect-installed <shortcuts|tools|drive|drive-setup|log|diagnostics|dependencies>`, recording `install_health`'s findings (PASS, FAIL naming each problem, or INFO when there is nothing to judge); `drive-setup` and `diagnostics` are info only, and `dependencies` grades the last dependency report through `dependency_verbs.dependency_findings` (TASKS R337). Follows an AppImage the first-run offer moved (`installed_appimage`).
- **`uiscript/applog_verbs.py`** — a sixth **mixin** on `ScriptRunner`, for TASKS rows only a drive run settles (A4, 2026-10-06; that list is now in `docs/archive/tasks-closed-to-2026-11-16.md`): `app-log <text>` copies matching lines from this launch's in-memory log (`log_buffer`) into the transcript, saying how much of the launch the log kept, and `sigterm-world` names which SIGTERM world a cancel showed, from the post-cancel rescue's logged outcome and the cancelled rip's footer (one signal, forwarded, second-signal hazard, or not determined). Both gather (INFO) and never fail a run; the pure answers (`rescue_outcome`, `sigterm_world`) are tested on the filed 2026-10-05 run. `sigterm-world` answers only once the rescue has logged its last line (R374), waiting on the runner's deadline.
- **`uiscript/sigterm_world.py`** — `sigterm-world`'s pure half, split from `applog_verbs.py` when the verb learned to wait (TASKS R374, the fork's round 46 lap 1 S21: on the run of 2026-12-14 it read the log before the rescue began, three times): `rescue_outcome` (what the rescue did, from its lines), `rescue_wait_over` (whether its last line, `cancel_rescue.ENDED_LINE`, is in, and otherwise when to stop waiting: no countdown armed, the countdown and a margin when the window cannot say, 170 s at most), `rescue_armed` (the window's countdown) and `sigterm_world` (the world that and the log's footer show). No Qt, never raises.
- **`uiscript/run_estimate.py`** — the acceptance run's overall estimate (TASKS D6, 2026-10-06, now in `docs/archive/tasks-closed-to-2026-11-16.md`), pure: each `rip` the chosen size runs, from `rip_estimate.estimate_rip` at the settings the script has set by then and the tracks it selected; each `wait` from the script; every other step from what its section took on the filed 2026-10-05 Full acceptance run (`MEASURED_OTHER_S`, re-derived from the committed report by a test); and the runner's pause between steps. Unknown parts (no track length yet, no measured speed, a disc change) are counted and named, never a zero; a section no filed run had is priced step by step (`step_costs.py`), and a section whose priced reads exceed its filed figure is priced too (the single tests reuse the Full acceptance run's section codes for other work). Since TASKS R263 it says two sentences: `describe`, a range in plain words for a person, and `detail`, every part and section for the log; each section's own figure feeds the console's running line (`run_progress.py`). Its range is wider when the speed is the test rig's and not the drive's own (`spread`). Held against the filed Full acceptance runs of round 30 and the rig's four one-disc runs of 2026-12-10 to 2026-12-23, which took 0.91 to 1.05 times the main figure at the drive's own speed.
- **`uiscript/run_timing.py`** (2026-12-04, TASKS R263; the owner: *"we need to record timing for all our tests when we run them"*) — every run's time, recorded and compared: the estimate as numbers per section (`estimate_block`, the start's and one per `run-estimate` step, stamped with its line, in `RunReport.estimates`), each section's wall-clock start and end and the sum of its steps' time with a person's time (`swap-disc`) apart (`section_actuals`, from each step's `ended_at`), and the comparison (`compare`: estimated, actual, actual ÷ estimate, inside the range, and one whole-run line over the sections that ran), in the report's `timing` and a table at the foot of the transcript. A section that never ran says so. Reads the report's own JSON, as a filed bundle is read back, so it never raises (a hypothesis property). `scripts/refresh_run_estimate.py` turns filed runs back into `MEASURED_OTHER_S`'s form (medians, `--check`).
- **`uiscript/section_results.py`** (2026-12-28, TASKS R165) — a run's results by section, in the two groups a version is judged by: the sections a release must pass and those only recorded. The severities are a copy of `docs/testing.md`'s two tables, held to them by a test; a section is matched by its code and its title in the packaged scripts, and one no table names is "not graded". Written into the report, the transcript, the bundle's manifest and the closing box.
- **`uiscript/run_progress.py`** (2026-12-04, TASKS R263) — the Run tests console's running line, "Section 7 of 33 · About 2 h left (finishes about 3:10 AM)": the sections still to come and half the current one, at the run estimate's own figure for each, re-based on the time the run has taken once five minutes of figured work is done (the ratio bounded to a quarter and four times), and the forecast's range before that. Pure; never raises.
- **`uiscript/run_lengths.py`** (2026-12-04, TASKS R263) — each pre-built test's length in the Run tests list: the run estimate of the test's own script on the reference disc's track lengths, at the drive's own speed or the test rig's (`speed_for`, which the run's own estimate uses too, so the list and the run start from one number; the words say whose it is), with the section factors, as the estimate's range; a hand note only for what it cannot count (`PrebuiltTest.uncounted`), disc changes said in words. One source, so the list and the console's estimate give one figure. Pure; never raises.
- **`uiscript/step_costs.py`** (2026-12-04, TASKS R263) — the prices for a section no filed run measured, each re-derived from the filed Full acceptance runs by `tests/test_uiscript_step_costs.py`: a `cyanrip` read from its tracks at the drive's multiple (`-Z N`: N+1 reads up to `-r`), the slow verbs at their filed mean (`VERB_COST_S`), any other step at the filed per-step mean (`PER_STEP_S`); and the reference disc's track lengths (`REFERENCE_DISC_S`). Pure; never raises.
- **`uiscript/estimate_verbs.py`** — a seventh **mixin**: `run-estimate` (INFO, the rest of the run from where it stands; the full script runs it after section E, once the disc's tracks have lengths) and `estimate_for_window`, which reads the window's settings, track lengths and drive speed for it and for the estimate the runner logs and shows at `start`. Never raises.
- **`uiscript/install_verbs.py`** — a **mixin**: `install-ripper <commit|(pin)|(under-test)|(fork-pin)>`, the one argued exception to "no verb installs a dependency" (the owner's timed rip, 2026-10-21). It runs `ripper_install.run_install` on a daemon thread under the runner's deadline, cancels between steps when the run stops, writes each command's argv, exit and output to the run folder, reads the host export's banner back through the cyanrip adapter, latches it as the run's build tag, and FAILs when that banner names another build.
- **`uiscript/timing_verbs.py`** — a **mixin** for section P5 (the fork's round 36 lap 1 S15): `skip-if-same-build` (one build: INFO "nothing to compare", and the section's later steps are recorded N/A by the runner's dispatch), `record-timing <label>` (the last rip's log, read from disk), `compare-timings` (one ratio, or two and their agreement). INFO or a not-determined ERROR, never a pass or a fail.
- **`uiscript/two_rips.py`** — do two rips of one track hold the same sound, and where not (TASKS R530, the fork's round 49 lap 1 S60): each file decoded and the two compared one CD frame at a time: how many differ, which, and how many are silence in one rip only, beside each log's `Filled in:` numbers. Qt-free, and it never calls two rips that agree right.
- **`uiscript/two_rips_verbs.py`** — `compare-rips <folder> <folder>`, the step that asks it of two scripted rips' folders, on a daemon thread. A measurement (info); BLOCKED where a rip left nothing to compare.
- **`uiscript/dependency_verbs.py`** — a **mixin** on `ScriptRunner` for `open dependencies`: it starts the app's own check off the GUI thread and waits until the check's result is on screen; a result held behind another dialog has not landed (TASKS R195). Split out of `runner.py` with that change. Also the pure judgment of what that check showed, `dependency_findings`, which `expect-installed dependencies` records: every dependency the registry has, named and present at its minimum, Picard (`NOT_USED_BY_A_RUN`) only reported (TASKS R337).
- **`uiscript/unanswered_dialog_guard.py`** — a **mixin** on `ScriptRunner` that holds two run-wide guarantees (TASKS R195, the owner's word of 2026-11-24): a dialog of the app's left unanswered for 90 s during a scripted run is closed with Cancel and recorded as a FAIL naming it, and windows are shown without taking focus while the run runs (`ui/dialogs/quiet_presentation.py`, restored when the run ends). Called at the top of every runner tick, so no waiting step can hold it off.
- **`uiscript/open_close_verbs.py`** (2026-12-25, TASKS R432) — a **mixin**, moved out of `runner.py`: `open`, `ok` and `cancel`. `OPENED_WINDOW` names the window each `open` shows, and the `ok` or `cancel` after it closes that window, or fails and leaves the others alone.
- **`uiscript/scan_verbs.py`** — a **mixin** for the verbs that start or follow a disc scan (run A on 0.7.112, where all three raced it): `rescan` waits, bounded, until its own scan has identified the disc or opened its own picker; `rip` waits, bounded, for a scan in flight and then decides exactly as before; `pick-release` refuses a picker an older scan left open (`superseded_picker`, keyed on the picker's `scan_request` against the window's read-request count); `settle-scan` waits for the scan the app started by itself and cancels what it asked, before a section that opens and closes windows (TASKS R432). A window that does not count its scans reads as unknown, and the verbs behave as before.
- **`uiscript/timing_grading.py`** — their pure half: `timing_from_log` reads `TrackResult.extraction_elapsed_seconds` (no second parser of cyanrip's text), `ratio` refuses differing tracks, read counts, unnamed builds and a build against itself, `agreement` is inclusive at 0.05 without float error deciding the boundary. Never raises.
- **`uiscript/derived_blocks.py`** — blocks cut from a pre-built test's own file (TASKS R260, the owner's *"Everything, one run"* of 2026-12-04): each `Derived` names the source file, the sections, each section's letter in the Full acceptance run, and the lines a cut adds (a `cyanrip-timeout` the cut leaves behind, a precondition asked again), each with its reason. `scripts/emit_rig_scripts.py` writes them before it joins the Full acceptance run, so each single test stays byte for byte its own file and is the one place its steps are written. Full acceptance runs Drive mode, Disc ISRC, the over-read probe, Drive speed and Read-speed cap (W1 to X6), the damaged disc (Z2 to Z6) and the census (Z8); the bundles use the rest. Since TASKS R388 a cut may carry its own whole-line replacements (`Cut.replace`, the one way two cuts of one source section differ: the rig's own N3 and any other damaged disc's N6), and `COMPOSED` names blocks joined from other blocks by the generator (`discloop`, the disc loop's one run: a block `run-block` runs may not run another).
- **`uiscript/blocks.py`** — the catalogue of test blocks (TASKS R188, the owner's design of 2026-11-17): every file under `rig_scripts/blocks/` with its title (what a person reads; never the internal name) and the setup blocks it needs (`needripper`, `needoffset`, `needdisc`). `fullacceptance.txt` and `quickcheck.txt` are those blocks joined, generated by `scripts/emit_rig_scripts.py`, and `combination()` adds each setup a ticked set needs once, in the catalogue's fixed order.
- **`uiscript/prebuilt.py`** — each pre-built test defined once: Full, Standard and Quick acceptance (the Full acceptance run's blocks, `blocks.FULL_ORDER`, at three sizes, Full alone also running its extras and, since TASKS R388, its disc loop), Full acceptance, one disc, the four bundles (Drive tests, All discs census, Damaged disc, Short checks), the Quick check, Repeat rips ×5 (a `Repeat` with its comparisons declared in advance), the drive setup check, and each packaged script still run whole; three scripts left off the list with why (`LEFT_OFF_THE_LIST`).
- **`uiscript/run_block.py`** — `run-block <name> ×<N> as <label>`, expanded by the runner when a run starts so the preflight and the estimate see every step, and `expect-repeats`' grading (`same-crc`, `verified`, `at-least K of N`) over the runs' accuracy records, naming the run and the track that broke the rule.
- **`uiscript/block_verbs.py`** — a **mixin**: the handlers of `run-block` (an error if it was not expanded), `expect-repeats`, and `expect-kept <setting>` (TASKS R189: a setting still has the value `keep` recorded), plus `name_test`, the test name and blocks a run reports.
- **`uiscript/script_files.py`** — the owner's scripts folder (`~/.config/platterpus/scripts/`, listed when the Run tests screen opens) and `check_script_file`, the one check a chosen file passes before Run is enabled: plain UTF-8, at most 512 KB, every line a valid step.
- **`uiscript/chosen_test.py`** — `ChosenTest`, the one value the Run tests screen starts a session from, built from a pre-built test, a combination or a checked file, and `summary`, the box under the choice: what runs by title, how long, and whether it is evidence. Also the two warnings about age (TASKS R165): a newer Platterpus is out, and a chosen file has a packaged script's name and is not that script.
- **`uiscript/accuracy_verbs.py`** — a **mixin** for section P6 (the owner's paired `.25`/`.26` rips of track 3, 2026-10-26): `record-accuracy <label> [<folder>]` (the last rip's log, read from disk, or with a folder the log a scripted `cyanrip … -D <folder>` rip wrote, `folder_logs`: each track's AccurateRip state, CRC32, speed and FIXUP_ATOM, the `Cache probe:` line and the build the log names), `compare-conditions <track> <label>…` (the track-3 script, `condition_grading`) and `compare-accuracy <label>…` (per build and per track, right in N of M rips with the distinct CRC32s). INFO or a not-determined ERROR, never a pass or a fail.
- **`uiscript/condition_grading.py`** — `compare-conditions`' pure half (TASKS R123, the track-3 script `rig_scripts/track3abba.txt`): one track ripped under several conditions on ONE build, grouped by the label without its trailing digits (`pair1`…`pair4` are `pair`), right in N of M per condition with the CRC32s, FIXUP_ATOM and `Cache probe:` value per rip. Refuses as not determined rips from two builds, a rip without the track, one condition only, or a rip AccurateRip said nothing about. `compare-accuracy` compares builds over the same tracks and cannot.
- **`uiscript/scripted_rip_dirs.py`** — which folders a script run's own `cyanrip -D` steps wrote, resolved as cyanrip resolves them, and the bundle's `extra_dirs` built from them (`scriptrips/<folder>`, at most 64 a run), so a run's upload carries each rip's full log, cue and record, never its audio (2026-11-04, preparing round 38's drive-mode test).
- **`uiscript/folder_logs.py`** — the one reader of a scripted rip's log: the one cyanrip log in `<rips folder>/<folder>` written since the run started, read with its addendum, a plain folder name only. Shared by `expect-deemphasis-pair` and `record-accuracy <label> <folder>` so the two cannot read different logs by different rules. Thread-safe and Qt-free; never raises.
- **`uiscript/deemphasis_verbs.py`** — a **mixin** for section P3 (the review of the 2026-11-03 Full acceptance run, C5): `expect-deemphasis-pair <forced> <disabled>` reads the one cyanrip log this run wrote in each `-D` folder under the rips folder (on a helper thread, through `rip_addendum.with_addendum`) and grades the pair. PASS, FAIL, or BLOCKED when not determined.
- **`uiscript/deemphasis_grading.py`** — its pure half: `grade_pair` passes when every EAC CRC32 agrees (taken on the read) and the integrated loudness differs by at least `LOUDNESS_DIFFERENCE_FLOOR_LU` (measured on the delivered audio from the fork's `.20`); `measures_delivered_audio` places a build tag in the release list, or, for a build the list lacks, in the fork's release manifest the run read at D3 (TASKS R389: the fork publishes a reviewed build only after our release has read it), and a build before `.20`, an unplaceable one, or a missing value is not determined. Never raises.
- **`uiscript/control_verbs.py`** — a **mixin** for the controls a person presses (review C9): `expect-config-saved [seconds]` (the settings file, read with tomllib and never repaired, holds every running setting, written that recently), `expect-no-rip`, and `wait-for-status <seconds> <text>` (the status line under the Overall bar, failing if the rip it watched ends first).
- **`uiscript/accuracy_grading.py`** — their pure half: `accuracy_from_log` takes each track's state from `verdict.track_accuraterip_state` (no second rule for "verified"), `compare_accuracy` refuses a log naming no build, differing tracks, one build only, and a rip AccurateRip gave no answer about, keeping every tally in the refusal's detail. Never raises.
- **`uiscript/record_verbs.py`** — a **mixin** for verbs that grade a verdict the report already computed, or the derived files (review of the owner's 2026-11-03 Full acceptance run): `expect-read-offset` (C3) and `expect-derived-files <mp3|wavpack|wav> [quality]` (C4), through `ArtifactVerbsMixin._grade_when_settled`, the wait every artifact verb shares.
- **`uiscript/ripper_build_verbs.py`** — a **mixin** for verbs that ask what the INSTALLED ripper build can do: `expect-ripper-bounds-overread`, which passes only a build in `fork_source.BUILD_TAGS_BOUNDING_OVERREAD` (each read from the fork's source), fails a numbered release before `.24`, and is not determined (an error) for a build it cannot place, so `overreadprobe.txt` stops before sending `-O` to anything unbounded. Added 2026-11-16 (TASKS R24), replacing the script's typed `.24` tag.
- **`uiscript/track_record_grading.py`** (2026-11-11, round 39's G3) — `expect-track-records`' pure half: the subject (which tracks a CTDB repair rewrote, from `ctdb.repair`; which tracks' reads disagreed, from each track's own fields and the chase) is read from the facts, the record's own flags only added to it; then every EAC-layout track block and every report `record` is graded: FAIL on `Accurately ripped` for a repaired track, on any `OK` over reads that disagree, or on a missing record; BLOCKED for a report before schema 45. Severity ARCHIVAL.
- **`uiscript/repair_accuraterip_grading.py`** (2026-11-11, round 39's G2, TASKS R138) — `expect-track-records`' G2 half: for each track a `repaired` `ctdb.repair` names (the subject, never the record's line), its `accuraterip_v2_database`: matched at a confidence passes; absent from a database AccurateRip read whole for the disc FAILS; anything not determined (no lookup recorded, a failed or cut-short lookup, a disc AccurateRip does not have) BLOCKS, never passes. No repaired track: nothing for G2, said so. Severity ARCHIVAL.
- **`uiscript/record_grading.py`** — their pure half, and `expect-ctdb`'s and `expect-verification`'s: `grade_ctdb` fails a match the report marks outvoted or untrustworthy (A3), `verification_refusal` fails any gate reading "ran — failed" (C1), `grade_read_offset` reads `rip.read_offset_check` and the `-s` sent (C3). Not determined is BLOCKED, never a pass.
- **`uiscript/derived_grading.py`** — `expect-derived-files`' pure half (C4): each derived file's length against its master's `STREAMINFO` (exact for WavPack and WAV, a tenth of a second for MP3), its tags through `tag_grading.tag_problems` (the rule `expect-tags` applies to the FLACs), the MP3's cover against `cover_art.plan_actions`, and the codec and MP3 `-q:a` from the report's `verification.transcode.encoder_argv`. Files are read by **`derived_metadata.py`**, `flac_metadata.py`'s counterpart for the three derived containers, which reads bytes rather than run `ffprobe` on the GUI thread, and counts what a file HOLDS, so one cut short reads short.
- **`uiscript/script_values.py`** — `coerce_setting` and `parse_track_spec`, moved out of `runner.py` on 2026-10-06 so the estimate reads a script's `set` and `select-tracks` values with the runner's own readers.
- **`uiscript/report.py`** — the transcript, rendered for a human to paste back and serialised for the rip JSON, so one file can carry the whole session. Carries the script *source* verbatim beside the outcomes: recording which step failed without recording what was asked of it is half a bug report.
- **`naming.py`** — file-naming presets (the `%`-token path templates for the rip's folder+file layout) plus a pure `render_preview()` so the Settings dialog shows the exact filename before the user commits.
- **`goal_presets.py`** — the three rip "goal" presets (Fast Verified / Archival Exact / Portable); each just bundles existing `Config` fields (progressive disclosure — the rip still reads the individual fields, presets are never a new code path).
- **`setup_runs.py`** — how long each run of setup took (TASKS R292, R293): the setup window adds one JSON line to `setup-runs.jsonl` in the app's data folder when a run ends (when, how long, how it ended, and whether it was setup or a cyanrip build installed through the same window), and `expect-installed setup`, an INFO step of the Full acceptance run's section S, says the newest setup run, so the first-run time nobody had measured reaches a transcript whichever launch ran setup. Pure but for that one small file; never raises.
- **`settings_validation.py`** — the pure validator for Settings/Config inputs (type, range, character set, format) — the "validate every input" boundary; returns a list of `ValidationIssue`, no Qt and no persistence, so tests assert against it directly (Code conventions).
- **`tag_hygiene.py`** — the pure half of maintainer decision D14: in the seven tag fields that only ever become tags (genre, label, catalog number, barcode, year, ISRC, release id — MusicBrainz data the user cannot edit), each control character becomes a space, and `clean_tag_only_fields` returns what it changed. The argv chokepoint (`_metadata_args`) applies it so nothing reaches cyanrip unreplaced; the rip-finish path applies it to the same metadata to fill `disc.tag_control_characters_replaced` (report v28). The four path-bearing fields are left alone, because they still refuse a control character; both rules use `settings_validation.is_control_char`.
- **`classical_tags.py`** — classical work and movement tags from MusicBrainz's work relationships (TASKS R213, 2026-12-16): `from_recording` reads one recording of a release fetched with `recording-level-rels`, `work-level-rels`, `work-rels` and `artist-rels` into a `ClassicalTags` (WORK and COMPOSER when the recording performs a work; MOVEMENTNAME, MOVEMENT and MOVEMENTTOTAL only when that work is a numbered part of exactly one parent), named as Picard names them; `movement_total_from_work` counts a parent's numbered parts from a work lookup, which `MusicBrainzClient.release_by_mbid` makes once per parent, capped and stopped at the first failure. `TrackTag.classical` carries them to the `-t` blob, cleaned by `tag_hygiene`. Pure; the parsers never raise (a hypothesis property test). *New file because* `adapters/musicbrainz_client.py` is the I/O and already long, and this is pure parsing with its own tests.
- **`sleep_inhibit.py`** — holds sleep, idle and lid-suspend off for the duration of an unattended run, and reports **tri-state** whether it managed to (`held` / `unavailable` / `not_installed`) because a missing tool and a refused lock need different advice. It **probes then adopts**: `systemd-inhibit` is frequently present and non-functional (no session bus over ssh or cron; no polkit privilege on a CI runner), so the capability is measured by running the real thing over `true` rather than inferred from the binary existing — and the probe asks for *byte-identical* `--what` to the real lock, which the shell version got wrong once. Moved here out of the former `platterpusovernight.sh` (2026-08-28) so the program holds its own lock; that wrapper and its morning collector have since been retired.
- **`screen_inhibit.py`** — holds the screen awake, with no blanking and no lock, beside the sleep lock for an acceptance session, through the desktop's `org.freedesktop.ScreenSaver.Inhibit` on the session bus (QtDBus, part of the Qt we ship, so no new dependency). Added 2026-09-30 after round 29's Full acceptance run failed three screenshot steps with every window unexposed: the sleep lock stops the machine sleeping and says nothing to the screen saver. **Never blocks the GUI thread**: the call is asynchronous and bounded, and `UnInhibit` is sent, not awaited. Tri-state like the sleep lock, reusing its `InhibitOutcome`, and the hold also ends if Platterpus exits.
- **`session_marker.py`** — the small `session.json` in each test run's folder (TASKS R510): that a run began, with its time, kind and version; that it was packed, into which file; or that it ended with nothing to send. The process that runs the test holds a system lock on it, so the lock ends with the process however that ends, and another Platterpus can tell a run that is going from one that was cut short. Never raises.
- **`unfinished_tests.py`** — packs the tests that were cut short: `find` lists the folders whose note says that a run began and has no file, `pack` makes that file with the same bundler a finished test uses, from the transcript so far, the logs, the settings and the rips' text. A run that cannot be packed is tried at three starts and then left. Never raises.
- **`test_session.py`** — the Qt-free core of an in-app acceptance session: decide the folder layout (`plan_session` is **pure**, so it is assertable without a filesystem), create it, gather the sources, and pack **one** file for the operator to send. The archive itself is delegated to `evidence_bundle.build_bundle` rather than reimplemented, so the text-extension allowlist, the manifest that names every omission and the never-raises contract are inherited, not restated. This is what lets the GUI absorb what three shell scripts used to hand back.
- **`update_attestation.py`** — the adapter over `sigstore` (the only module that imports it, lazily): verifies a release's build-provenance attestation, **fail-closed**, before `update_install.py` swaps an update in. It passes only if the certificate was issued by GitHub Actions to `.github/workflows/release.yml` in this repository, run from `main` or from the release's own tag, and the signed statement names the downloaded file's SHA-256. Every answer is an `AttestationResult` (`verified` / `refused` / `not_checked`), never an exception. `TrustRefresh` starts Sigstore's trust-root refresh on a daemon thread before the download and waits for it a bounded time, falling back to the cached root. `release.yml` stages the asset with the same `select_verified`, so what a release publishes is what the updater accepts (KDD-37, D9; added 2026-09-25). It is the only authenticity check: the dormant minisign module that preceded it (`update_signing.py`, KDD-26) was never armed and was removed on 2026-11-25 (TASKS R239).
- **`update_version_guard.py`** — pure rules, no I/O: an update is refused if the version asked for, or the version the file was **built as** (`__version__` at the commit the verified attestation names, fetched by `update_install.py`), is lower than the running app, and the built version must equal the asked one. Unparseable either side is a refusal. Added 2026-10-26 (the claude-code-skills review, item 2.3), because the attestation proves who built a file, not which version it is.
- **`tool_paths.py`** — one search order for every external binary: `PATH`, then `~/.local/bin` (where `distrobox-export` puts the container's tools), then the usual system directories, then the bare name. A GUI launched from a desktop icon does not inherit a login shell's `PATH`, so without this the wizard could report a tool installed while the dependency probe reported it missing.
- **`track_record.py`** (2026-11-11, round 39's G3, "the record") — how each track's copy was verified, one of seven kinds: first read; re-read, n agreeing of m; kept at the -Z limit for AccurateRip's match (the fork's `--prefer-accuraterip-match`); the fork's `.31` AccurateRip-guided rule (written only for a build whose lines have been read); chase attempt k (TASKS R7); repaired from CTDB, with the entry, the Copy CRC before and after, a fresh CTDB check and AccurateRip v1 and v2 each stated; or not verified, with the path and the reason. Reads `track_proof` for the database's part. The EAC-layout log's `Record:` row and the report's `tracks[].record` (schema 45) print its line.
- **`track_record_reads.py`** — the two answers about a track's reads the record and the log's status line share: `read_path` (first read, or a re-read with n of m agreeing, exact where `.30`'s `Other read:` lines account for every read, or where a build that prints a line for every read not kept printed none (TASKS R140), else the bound the log proves) and `reads_disagree` (tri-state: a Test CRC unlike the Copy CRC, a re-read that did not converge or was kept at the limit, `Other read:` lines, a first pass that did not converge, a chase).
- **`track_record_repair.py`** — a CTDB repair's record line (`repaired_line`) and the read its parenthetical names (`repair_source`): the read the file held when the repair started, from the merge's `TrackResult.kept_read_pass`, so the album pass's read is named by its own facts (`track_record_reads.album_pass_read_path`) when a securing pass's read was not kept, a chase read by its attempt, and "not determined" when the record's Copy CRC is not the repair's starting CRC (TASKS R156, the fork's round 40 lap 3 S14).
- **`track_record_sources.py`** — the facts the record reads from other records, each defensively: `repaired_tracks_by_number` (a `repaired` `ctdb.repair` only), `chase_attempts_by_track` (the retried tracks' `kept_attempt`), and the `.31` rule's builds (`AR_GUIDED_CONVERGENCE_BUILDS`, `.31` to `.39`, each read in its source; a later build's re-read is "not determined" until it is), and `OTHER_READS_COMPLETE_BUILDS` (`.30` to `.39`: builds whose log prints an `Other read:` line for every `-Z` read not kept, read in their source, so a converged track with none had every read agree; enumerated, a later build keeps the floor until read).
- **`track_proof.py`** — which proof a track's copy has (the owner's EAC-parity plan of record, 2026-10-26, rows 8 and 9): AccurateRip v1/v2 at a confidence, a single re-read AccurateRip verifies (the verified-read chase), CTDB per track, reads that agreed with no database behind them, or `none` with the reason, including the words for a track `verdict.track_accuraterip_contradiction` names. It reads the verdict's predicates and computes nothing of its own about AccurateRip; the EAC-layout log's `Proof:` row, the report's `tracks[].proof` and the results table's Status tooltip all print its lines.
- **`verdict.py`** — the single, pure, Qt-free AccurateRip "is this rip trustworthy?" whole-disc verdict, so every surface (results-pane banner, JSON report) shares one definition; builds on `parsers/rip_log.track_accuraterip_verified` (confidence ≥ 1).
- **`finish_wording.py`** — the window's words around a verdict, never the verdict itself (UX review V1 and E1, 2026-11-17): `finished_line` leads the status line with the banner's own mark (`✓ Finished` only when the verdict is `ok` and the tally is clean, `⚠ Finished — N tracks need attention (…)` over tracks AccurateRip contradicts, no mark when no verdict is known), `next_step_sentence` gives the banner one plain next action naming the real controls (`RIP_ONLY_THESE`, which the track list's menu is built from, and `START_RIP`), and `failure_banner_text` words a failed rip with the dependency's own sentence first. Pure; the verdict and the contradicted tracks are passed in from `verdict.py`.
- **`inbound_text.py`** — the inbound half of Critical rule #12, which the rule described and no code did until 2026-09-25. `screen_line` turns control characters and NULs into visible `\xNN` escapes, bounds a line at `MAX_LINE_CHARS` (head and tail kept, the elision marked with its count), and counts U+FFFD, which is what a byte that was not UTF-8 becomes now every text-mode pipe sets `errors="replace"`. For display and storage only: parsers read the raw line. `Tally` totals a stream, so the rip worker's captured output ends with a line saying what screening changed. Pure, never raises. `tests/test_inbound_text.py`, which also sweeps every text-mode subprocess read for an `errors=` policy.
- **`container_gate.py`** — the first command of a session that enters the `ripping` container runs alone; the others wait for it, bounded (`FIRST_ENTRY_WAIT_S`) and interruptible by their own cancel, and once one has finished they run side by side as before. On 2026-10-04 the dependency probe and the startup disc scan entered the stopped container in the same second and both hung (60 s and 84 s), while the same scan on the running container returned in 13.5 s. A mitigation for a race that is inferred, not reproduced. Claimed in `KillableCommand.run`, the probes' chokepoint; a rip does not claim it (it would hold the gate for hours). Orders our own spawns of `~/.local/bin` exports only (Critical rule #3). `tests/test_container_gate.py`.
- **`container_scope.py`** — where the `ripping` container's monitor process (`conmon`) lives, and keeping it out of our own systemd unit. podman leaves `conmon` in the caller's cgroup while `INVOCATION_ID` is set (`containers/podman@5866b09:libpod/oci_conmon_linux.go:183-186`), and KDE runs every app as a service that has it, so a container any of our Distrobox exports started belonged to that window and died when its unit ended. That is what killed section F's rip on 2026-09-23. `release_launcher_unit_hold` removes the variable at the top of `app.main`, before anything spawns; `container_owner` reads `/proc` (read-only, never raises) so `--doctor` can name the app or terminal that owns a running container. It never starts, stops or enters the container (Critical rule #3). `tests/test_container_scope.py`, with the rig reproduction in `docs/testing.md` §5.bt.
- **`window_system.py`** (2026-12-24, TASKS R346) — which window system Qt runs the app on, and keeping it the one we ask for. `prepare` settles the environment before `QApplication` reads it: `prefer_xwayland_on_wayland` sets `QT_QPA_PLATFORM` to `XWAYLAND_FIRST` unless the person chose one, and `repair_display_name` puts back the colon a version up to 0.7.141 dropped from `DISPLAY` when it restarted itself after an update (`:0` became `0`, XWayland could not be reached, and Qt fell back to native Wayland, where every window we open takes the keyboard); `report_in_use` logs the platform Qt chose, not only the one asked for, and records `app.xwayland_unavailable` when they differ; `in_use_sentence` heads the run's `WINDOWS-TO-FRONT.txt`. No Qt import. `tests/test_window_system.py`, which starts a child on a real X server with the restart's own environment.
- **`data_tracks.py`** — the one predicate for "is this a data track" (`is_data_track`) and the one key that turns the disc total into an audio total (`audio_track_totals`). cyanrip's `Disc tracks:` counts an Enhanced CD's data track and a data track has no AccurateRip result, so every audio tally measured against the disc total used to count it as an audio track that "produced no result" (TASKS R13). The verdict, the EAC-layout log, the status line, the disc-info panel, the read-speed ladder, the artifact grading and the CTDB refusal all ask here. The parser builds its data statuses from `DATA_TRACK_MARKER`, so the writer and the reader of a data status cannot drift. `tests/test_cyanrip_rc3_readiness.py` section 2b.
- **`one_frame_match.py`** — what cyanrip's `Accurip 450` match establishes, and the one wording every surface uses for it. Derived from the fork's source: the checksum covers **one frame** (frame 450, six seconds in) and is printed only after both whole-track checksums missed, so a match means one frame agrees with a well-confirmed submission and the track as a whole matches none. For two months this project called it "an offset-variant pressing" and "usually fine", which was wrong on the mechanism (a shifted pressing would move frame 450 too; a submitted pressing would match on its own whole-track entry) and wrong in practice (section J's track 1 on 2026-09-24 held wrong audio and passed it). The words say what matched and name no cause. `tests/test_one_frame_match.py` sweeps every surface against the real section J log. The EAC-compatible log is deliberately left out: both projects agreed in round 7 that neither rewords it unilaterally, so its new wording goes through round 27.
- **`album_loudness.py`** — what cyanrip's four album loudness rows (`Album integrated loudness (R128):` and siblings, or FFmpeg's summary block as a fallback) were measured over, and the label they get. The rows cover whatever audio was read, so on a `-l` rip or an interrupted one they are not the album's: the fork found an "Album integrated loudness" for 40% of one track (round 26 lap 4, `cancel-me.log:75`). Coverage is derived from the same log's `Rip completed:` footer and `Interrupted at:` line, tri-state (`whole_disc` / `part_of_disc` / `not_determined`), and reaches the report as `album_loudness_covers` (schema v26) and the results pane as the line's label. Needs nothing from the fork. `tests/test_album_loudness.py` reads the three real 2026-09-24 logs that show the three states.
- **`rip_health.py`** — whether a rip's health may read clean (the owner's known-fixes list, 2026-10-21, item 3). Compares the ripper's own error lines (`RipLog.ripper_error_lines`) with its `Ripping errors: 0` summary, gives the report's `health_status` and the window's status line one health sentence (`effective_health_status`), and words the two `issues` entries: `ripper_error_lines_under_zero_summary` and `unverified_paranoia_skips`. The EAC-layout log's disc-level sentence deliberately does not ask it: the fork diffs that line. Pure, never raises.
- **`replaced_read_errors.py`** — where the album pass's counted ripping errors were, and whether the reads the album keeps had any (TASKS R59 and R70, run C of 2026-10-22: 2 skips in track 16's first read, replaced by a chase read AccurateRip verified that printed none). One placement, `place_counted_errors`, with two adapters that gather the same three inputs: the diagnostics record's per-track counts (`disc.error_positions`), the retried tracks kept on AccurateRip's word whose row says AccurateRip verified them, and each replacing read's own paranoia counters. `errors_in_replaced_reads` reads a written report (the completion audit; the tally from `ripper_health_status`, schema 42, else `health_status`); `errors_in_replaced_reads_of` reads the merged log and the worker's record (the report's `health_status`, the window's status line, the EAC-layout log's health line). Clean only when every input closes; otherwise every surface keeps the ripper's own sentence. Pure, never raises.
- **`accuraterip_crc.py`** (2026-11-04, TASKS R43) — our own AccurateRip v1 and v2 of one track's PCM (numpy, in bounded blocks), so a CTDB repair can set the repaired file's numbers beside AccurateRip's: the ripper's describe the bytes it replaced. Checked against Leo Bogert's C `compute_checksums` (`accuraterip-checksum.c`), compiled outside the repository. Pure, never raises.
- **`accuraterip_db_answer.py`** (2026-11-11, TASKS R138) — whether AccurateRip's dBAR answer holds one checksum for one track, tri-state: `matched` (the strongest response's confidence), `not_in_database` (a 404, or the disc read whole without it), `not_determined` with the reason (no checksum, no lookup, a failed lookup, a reply cut short). `ArDbAnswer` and `ArLookupSummary` live here, not in the adapter, so the repair's pure data modules import no network module. Pure, never raises.
- **`accuraterip_line.py`** (2026-12-23, TASKS R417) — one AccurateRip result as one line of the re-read record, its confidence given once. The rip's sidecar and the block rebuilt from a report both use it. Pure.
- **`accuraterip_standing.py`** — what AccurateRip can say about a disc, read off the lookup's own disc-level answer: in its database (even with every track failing), not in it, the lookup failed, or not determined. The securing pass reads it to decide the second read of a disc nothing outside the drive vouched for (the owner's word of 2026-10-20), and it holds the one wording for each answer. Pure, never raises.
- **`accuraterip_submission.py`** (2026-12-27, TASKS R459) — the report's `accuraterip_submission` (schema v61): what a submission to AccurateRip would hold (the disc's AccurateRip ID, each audio track's v1, v2 and, where printed, frame 450 checksum, what confirms the read, the drive and its offset) and whether the rip would be fit to send, by CTDB's rule for the read plus a second witness per track and a proven offset. **No sender, no gate and no setting** (KDD-12). Pure, imports no adapter, never raises (hypothesis).
- **`read_speed_ladder.py`** — the pure decision logic for the adaptive read-speed ladder: start fast, slow down / re-read harder (down to cyanrip `-Z`) only when a disc needs it — quality only goes up. No Qt, no subprocess, never raises.
- **`read_speed_lock.py`** — after each of those passes, whether a slower speed may be asked for at all and whether the last one did anything, read off the tracks' own `Extraction speed:` and never off the `Speed:` line, which says what was asked (TASKS R456). What drive setup found comes first (`lock_at_start`, `plan_words`, TASKS R457): a drive that ignores a speed is asked for none, and one that obeys is asked on down also on a disc it already reads slowly. Pure, never raises.
- **`ladder_trigger.py`** — the one predicate for whether a pass steps the ladder down (`judge_step_down`), and the sentence saying which condition refused. cyanrip exits 1 whenever the drive failed a read, so the old gate on exit 0 ended the ladder on the one pass it exists for (the fork's round 30 lap 9 S27). A pass now steps when Platterpus did not stop it, cyanrip exited 0 or 1, the log is the pass's own, no encode failed, it finished every requested track (`why_pass_incomplete`: the `Rip completed:` footer, then our own track blocks, with stock cyanrip's finish report as the fallback), and the drive failed a read, with `.20`'s paranoia skips taken out (`RipLog.drive_read_errors`). Pure, never raises; `tests/test_ladder_trigger.py` and the ladder tests in `tests/test_rip_worker.py`, which start from the filed 2026-10-04 log.
- **`securing_pass.py`** — whether the securing pass (the targeted `-Z` re-read of the tracks AccurateRip did not confirm, or of a ladder's unstable tracks) runs after the album pass, over which tracks, and why not. `why_no_securing_pass` is the gate: a clean exit 0 that Platterpus did not stop passes on cyanrip's word, as it always did; every other case, exit 1 included, is `ladder_trigger.why_pass_unfinished`'s to answer, so an exit-1 pass is secured only when its log shows it finished (ruling C1, KDD-41). `plan_securing_pass` turns that answer into the tracks, the trigger and the `-Z`, and records a refusal as `skipped_reason: album_pass_unfinished`. Pure, never raises; the worker runs the plan.
- **`rip_pass_exit.py`** — which pass of a rip an exit status describes, said the same way by every reader. Since schema v31 the report's `ripper_exit_code` is the album pass's and `securing_pass_started` / `securing_pass_exit_code` carry the securing pass's; `PassExits.phrase()` is the one sentence (`album pass exit 1; securing pass exit 0`) the status line, the audit, the rig check and the script runner quote, and an older report with no per-pass record keeps its plain `ripper exit N`. Pure, never raises.
- **`export_identity.py`** — hostnames and the owner's real name in exported or filed evidence, by the cyanrip fork's rules so both projects replace the same strings (`cyanrip@957184d:tools/redact.py`): a hostname read from the material (a `uname` line, a `host:` field) or this machine becomes `host`; the owner's names, only from a list kept outside the repository (`$PLATTERPUS_REDACT_NAMES`, else `~/.config/platterpus/redact-names`), become `the owner`, and with no list the record says *not checked*. `export_redaction.redact_all` applies it beside the home-folder replacement, each counted. HR-2 point 9; TASKS R16.
- **`fun512.py`** — a port of cyanrip's log signature check (`cyanrip@5c564042:src/fun512.c`), so a signed log is verified before filing in a session without cyanrip; pinned to the signed logs in `tests/fixtures`. Pure, never raises. TASKS R16.
- **`isrc_provenance.py`** — each track's ISRC as the files carry it beside the disc's own sub-channel reading, from cyanrip's diagnostics record (`rip.track_state[].isrc_written` / `isrc_disc` / `isrc_disc_reason` / `audio_ripped`, the fork's `.23`). States both, whether the disc's is a well-formed ISO 3901 code, and how they compare (`agree` / `differ` / `disc_only` / `written_only` / `neither` / `not_ripped` / `not_determined`); the report carries it as `disc.isrc_provenance` (schema v35) with the `isrc_disc_differs` and `isrc_disc_malformed` info issues. Tri-state like `ripper_ending.py`, whose record constants it shares: a record without the fields reads `not_determined`, never `neither`. `read_isrcs` is the only I/O, on the rip worker's thread; it never raises. TASKS R20, the half that needs nothing from the fork.
- **`kept_read.py`** — when the read a track's files carry began, from the fork's `.27` line `Kept read began:    2026-10-21T09:23:27Z` below `Elapsed:` (`cyanrip@709337a:src/cyanrip_log.c:670-679`) and, from `cyanrip-diagnostics/11`, the record's `kept_read_began`. One reader of the instant for both callers (the log parser and `record_track_v11.py`): the log's exact `YYYY-MM-DDTHH:MM:SSZ`, or for the record the same with a `±HH:MM` offset, checked as a real calendar date and clock time and normalised to UTC. States `read` / `unrecognised` / `not_present`, never "no read" for an absent line. The report carries it per track (schema v40). Pure, never raises. TASKS R48.
- **`record_track_v11.py`** — the two per-track keys cyanrip's diagnostics record gains at `cyanrip-diagnostics/11` (the fork's round 36 lap 7 S15, proposed in their lap 4 S12; not built when this was written): `kept_read_began`, read by `kept_read.py` in the record's form, and `isrc_disc_read`, which of `read sub-channel` / `q frames` / `read sub-channel, again` found the disc's ISRC, or `disc image` (their round 36 lap 10 S12: the image's own file, through libcdio, no command to a drive), each with its meaning (`ISRC_DISC_READ_MEANINGS`, the report's `disc_read_meaning`, schema v41; TASKS R82). States `read` / `not_stated` (null) / `unrecognised` (an unknown word kept, screened and bounded) / `not_present` (a `/10` record, which reads exactly as before). Opens nothing: `isrc_provenance.parse_isrcs`, the one reader of `track_state`, hands it each row; the report carries `disc_read` in `disc.isrc_provenance` and `kept_read_began` in `disc.error_positions` (schema v40). Pure, never raises. TASKS R48.
- **`kept_tracks.py`** — a cancelled rip's kept tracks and their checksums, in the JSON report only (TASKS R334; D13 A, the maintainer, 2026-09-25: cyanrip's signed log stays exact, no sidecar). `block` gives the report's `kept_tracks` (schema v56) for a rip whose outcome is `cancelled` and null for every other: one row per track the ripper's log gives a block (its file as the log names it, cyanrip's CRC32 of the kept read, and the file's SHA-256 and FLAC audio MD5 from the album's digests, matched by the longest path under the album folder that ends the file's name, null until the checksum step answers), the log's `Interrupted at:` and the track it names, whose partial file is not kept, `checksums` (`recorded` / `not_recorded`) and a sentence. `state: not_determined` when the log could not be read for it, so an empty list never reads as none kept. The window runs the checksum step after a cancelled rip whose log was found (`main_window_rip._on_rip_finished`). Pure, Qt-free, never raises.
- **`unrecognised_output.py`** — the ripper's lines no rule read, said where a stranger's rip reaches us (TASKS R405, KDD-53): `report_fields` gives the report's `log_parse.unrecognised_lines` (null when the log's parser does not count) and `unrecognised_sample` (head and tail, a counted elision mark between) for schema v57, and `record` records `ripper.parse_degraded` at info, a measurement and never a failure, once per rip from the finish handler (`main_window_rip._on_rip_finished`), not from a test script's re-parses. The count is `parsers/cyanrip_unclaimed.py`'s. Never raises.
- **`written_whole.py`** — the files the fork's `.27` footer names as not written whole, one `    not written whole: <path>` line per file a failed encoder left, directly below `Encoder errors:` (`cyanrip@709337a:src/cyanrip_log.c:327-345`; the fork's KNOWN-ISSUES item 22, since `File(s):` names the request, not the outcome). `.42` names the same file at once too, at column 0, and says where it emptied one for want of room (TASKS R525). `PathSample` is the parser's bounded collector, a file named twice counted once (first and last 100 paths, each at most 4,096 characters, every cut counted); the module turns the paths into the report's `rip.not_written_whole` (screened, null when none named, never "all whole"), one `file_not_written_whole` warning per file naming its track where one `File(s):` path matches, and a clause for the window's status line. Pure, imports nothing from the parser, never raises. TASKS R48.
- **`secure_rereads_footer.py`** — the footer line the fork proposed for `.29` (their round 38 lap 1 S5, `cyanrip@f1bcb683:docs/handshake/round-38-lap-01.md`; `.39`'s provider contract P2 has it): `Secure re-reads: every track converged` or `N track(s) did not converge (track(s) T)`, directly above `Ripping errors:` under `-Z`. Read tolerantly where the lap leaves the notation open (`track`, `tracks`, `track(s)`; commas, spaces or `and`; `, list truncated`), anything else kept as `unrecognised`. The report's `rip.secure_rereads` (schema 43) says whether it names the same tracks as the track blocks' `Secure re-read:` rows, and a disagreement is an info issue. **Never a read error**: the speed ladder keys on the drive's count in `Ripping errors:`. Pure, never raises.
- **`ripping_error_parts.py`** — the parts of cyanrip's `Ripping errors:` count. Reads both wordings: `.20`'s `(including N paranoia skips)` and the one the fork proposed for a build after `.33`, built in `.36` (their round 41 lap 1 S16, `cyanrip@c9154758:docs/handshake/round-41-lap-01.md`), `57 (28 frame reads failed, 28 paranoia skips, 1 track not finished)`, each non-zero part of five named, singular or plural, keyed on its label rather than its position. A part it does not know is kept (screened, bounded) and counted, and while one is on the line every known part not printed is not determined rather than 0, since the unknown one may be a known part renamed. Feeds `RipLog.ripping_errors_paranoia_skips`, which the speed ladder subtracts. Pure, Qt-free, never raises; imports nothing from the parser. TASKS R174.
- **`ripper_track_notes.py`** — three track-block lines the fork proposed for `.29` (their round 38 lap 1 S7 to S9; `.39`'s provider contract P2 has them): `Filtered:` (HDCD or de-emphasis changed the audio after its checksums; refused inside the echo; shown in the report, the issues list and the EAC-layout log; never printed for our rips, which send no `-H` and always `-W`), `Pregap length: A or B frames (undecided)` (a range: the pre-gap stays `unknown`, both bounds kept, no length derived), and `Embedded cover art: none (...)` (never read as a picture embedded; our rips send `-G`, and our own embedding is the report's `cover_art`). Pure, never raises; imports nothing from the parser.
- **`filled_in.py`** — `.43`'s `Filled in:` line under a track (the fork's US-97, TASKS R527): the frames cyanrip read once more by themselves because the reading library gave no audio for them, how many of those are in the file unchecked, and how many are not. Its three numbers are read whole or not at all; the report's sentence about them says whether AccurateRip, CTDB or a CTDB repair settles it.
- **`session_gap.py`** — `.35`'s `Session gap: not determined (the last-session query failed; N frames cut by assumption)` line under a track's `End LSN:` (the fork's round 42 lap 1 S7, as our round 41 lap 4 S17 answered): the CD-Extra cut was made because the drive's last-session query failed, so the track's end is an assumption, not a measured session layout. Read into `TrackResult.session_gap` (the state, the ripper's reason, the frames cut); any other wording is `unrecognised`, kept bounded and screened, and logged. Pure, never raises; imports nothing from the parser. Rendered since report schema 49 (TASKS R192): `end_sentence` is the one wording, said in the report's `tracks[].session_gap` (`report_block`) with the `track_end_assumed` info issue, at the end of the track's record (so the EAC-layout log's `Record:` row) and in a note under the EAC-layout log's TOC.
- **`record_block_crcs.py`** — the `block_crcs` key the fork proposed for the diagnostics record at `cyanrip-diagnostics/12` (their round 38 lap 1 S10; in `.39`'s record): a CRC32 per 75 frames of each track's kept read, so two rips can be compared second by second without the audio. Each entry read as eight hex digits or a number; an unreadable one stays in place as `None` and is counted, a list past 6,000 is cut at the end and counted, so positions never shift. States `read` / `not_stated` / `unrecognised` / `not_present` (`/11`). Opens nothing: `isrc_provenance.parse_isrcs` hands it each row, and the report carries it per `disc.error_positions` row (schema 43). Pure, never raises.
- **`other_reads.py`** — `.30`'s `Other read:` line (the fork's round 38 lap 8 S16), one per `-Z` read not kept, read in the source's own wording (`cyanrip@40dc64d7:src/cyanrip_log.c:856-896`): the CRC, the count, where it differs from the kept read (named seconds checked against their `mm:ss`, `not_known`, `not_stated`) and any saved file; anything else `unrecognised`. Refused after `Metadata:`; head and tail kept per track. Report schema 44, per track `other_reads`. Pure, never raises; imports nothing from the parser.
- **`record_failed_reads.py`** — the diagnostics record's `/15` per-track `failed_reads` (each read the drive failed: `lsn`, `sectors`, `sense` in hex with key/ASC/ASCQ where SPC's form gives them, or `sense_reason`; no `cdb`, the fork's round 44 lap 5 S9) and the `--read-c2` keys (`c2_reads`, `c2_reads_dropped`, `c2_refused_reads`, null for a track not read with C2), read into typed dataclasses within the fork's own bounds. `/14` and older read as `not_present`. Opens nothing: `isrc_provenance.parse_isrcs` hands it each row. Pure, never raises.
- **`failed_reads_report.py`** — turns one track's `/15` reading into its `disc.error_positions` row's v49 fields and words the `drive_failed_reads_reported` info issue.
- **`tray_lock_report.py`** — the report's `rip.tray_lock` (v49, R223): `.37`'s `Tray lock:` row, which every app rip now asks for with `--lock-tray`, as a state with cyanrip's reason and sense, and the `tray_lock_not_held` info issue; a drive that refuses the lock is a measurement, never a failure. It also builds `rip.lock_at_exit` (v58): `.40`'s `Lock at exit:`, what the drive's own lock bit read at the end of the rip, the drive's state and not whose lock it is, with the `lock_not_held_at_exit` info issue.
- **`media_change.py`** — what cyanrip's log says when the disc leaves the drive under a rip (TASKS R439): `Drive media changed, stopping!`, the fork's *query failed* line, `Error ripping:`, and libcdio-paranoia's `007:` and `010:` messages, counted as messages and never as reads, since a damaged disc prints them too. The parser's five rules come from its `LINES`; `report_block` gives the report's `rip.media_change` (schema v60: `changed`, `query_failed` or `not_printed`, which is never *the disc stayed*), and `findings` the warning `disc_changed_during_rip`. Pure; never raises.
- **`moved_track.py`** — which tracks a cyanrip before the fork's `.43` may have put out of place by a few milliseconds after a spot it could not read in an earlier one (the fork's US-113, TASKS R528): an earlier track of the same run has a `SKIP`, or was stopped by the person where the disc's total has a skip no track accounts for, and the track itself a `DRIFT`. `in_doubt` is asked once, by the parser, over a whole run's tracks; the sentences of the report, the track table, the finished line and the EAC-style log's status report are here. A doubt, never a finding of a fault: its docstring has the measurement. Pure; never raises.
- **`track_place.py`** — what settles such a doubt (TASKS R528): AccurateRip's match, a CTDB repair, or CTDB's own per-track match where the same entry has the disc's other tracks at the same offset (`ctdb.matching.samples_from_the_others`). `placed_rows` writes that answer on CTDB's rows, and `ctdb_confirms` is the one question every surface asks of a row. Pure; never raises.
- **`record_reads.py`** — the diagnostics record's `/13` per-track `reads`: every distinct `-Z` read, the kept one too, with its own `block_crcs` (via `record_block_crcs`), and, for a read not kept, the seconds it differs from the kept read in, derived from the two lists. States as `record_block_crcs`'s. Opens nothing: `isrc_provenance.parse_isrcs` hands it each row; the report carries it per `disc.error_positions` row (schema 44). Pure, never raises.
- **`record_drive_declared.py`** — the diagnostics record's `/13` top-level `drive_declared` (the fork's round 38 lap 8 S17): each SCSI reply whole in hex, its `truncated` checked against its length and bytes, and the CD Read feature's bits checked against its own bytes. Declarations, not measurements. Read by `isrc_provenance.parse_isrcs`; the report's `disc.drive_declared` (schema 44). `--doctor` reading it is TASKS R137. Pure, never raises.
- **`record_system.py`** — the diagnostics record's `/18` top-level `system` (the fork's round 47 lap 1 S8): the kernel's name, release and machine and the libcdio and libcdio-paranoia versions the ripper read with (the libraries are the container's, not ours). An older record reads as `not_present`, never as a system that did not answer. Read by `isrc_provenance.parse_isrcs`; the report's `disc.ripper_system` (schema 58). Pure, never raises.
- **`record_vendor_settings.py`** — `drive_declared.vendor_settings` from the fork's `5cc1c6b3` (TASKS R137, the owner's word of 2026-11-05): the reply to the vendor's read-only settings query `--read-vendor-settings` sends, only to a drive whose INQUIRY a row of their table names. Checks the row against the INQUIRY's own vendor bytes (`query_agrees_with_inquiry`) and PureRead against the 256-byte block, by ports of `crip_vendor_query_for` and `crip_pioneer_f4_decode`; tri-state. Called by `record_drive_declared.parse_drive_declared`; the report's `disc.drive_declared.vendor_settings` (schema 44). Pure, never raises.
- **`parsers/cyanrip_offset_search.py`** — reads `cyanrip -f`, cyanrip's own offset finder: its summary line (`Drive offset of N found (confidence: C)!`), its working, and the three ways it ends without an answer; moved from `uiscript/probe_grading.py` so section O and Set up drive read one output one way. `accept` decides what Set up drive saves (KDD-50): a finished search with two or more tracks agreeing, inside Settings' range. Never raises.
- **`parsers/pregap_peak.py`** — the fork's `Pregap sample peak:` row in track 1's block (its round 36 lap 1 S17, offered again in round 43 lap 1 S43; `.39`'s provider contract P2 has it): how loud the span before track 1 is, so silence can be told from a hidden track nobody ripped (TASKS R227). States `read` (percent, dBFS, the clause such as `not ripped`), `unknown` (the ripper's reason), `unrecognised` (kept, bounded, screened) and `not_present`, a build without the row. The rip report carries it per track from schema 48. In `parsers/`, not beside `pregap_search.py`, per the audit's R232. Never raises.
- **`pregap_search.py`** — what the fork's sub-channel pre-gap search saw, from `.27`'s track-block line `Pregap search: N sectors asked; N reads failed the CRC; N sectors gave no frame passing it; N frames were another sector's; N had no address; frames answer ±N sectors off[; 200-retry pass ran][; LSN A to B undecided]` (`cyanrip@b2ffd42:src/cyanrip_log.c:476-489`; their round 36 lap 8 S21). Exists because `unknown (sub-channel CRC mismatches)` was printed whatever stopped the search, misplaced frames included (their S5). One reader (`read_search`, a bounded named-group pattern into a frozen `PregapSearch`; a variant wording kept, bounded and screened, as `unrecognised`, never a count), one sentence (`describe`, which the rip audit and the `expect-pregaps-agree` grader print beside an `unknown`), and the report's per-track block (schema 40). Pure, Qt-free, never raises; imports nothing from the parser.
- **`pregap_reread.py`** — the rebuilt `.38`'s track-block line `Pregap re-read: raw P-W of LSN N: R reads; C failed the CRC; E frames were another sector's; ` and one of `decided it`, `left it undecided`, `ended by a read the drive refused` (`cyanrip@6366c078:src/cyanrip_log.c:769-781`; the fork's round 45 lap 9 S9): the second method the fork reads an undecided sector by. A bounded named-group reader into a frozen dataclass (LSN, reads, CRC failures, other-sector frames, outcome); a wording it does not know is kept, bounded and screened. Carried into the report per track (schema 51), the EAC-layout unknown-pregap row, the library audit's note and the pregap grader. Pure, never raises.
- **`accurate_stream_measured.py`** — the rebuilt `.38`'s header row `Accurate stream measured:`, printed only under `--measure-accurate-stream` (`cyanrip@6366c078:src/cyanrip_log.c:1549`, values `src/drive_caps.c:420-475`; the fork's round 45 lap 9 S10): how many re-reads lined up byte for byte, the clauses cyanrip gave in its own words, or why nothing was measured, and the span's LSNs. Into the report's `rip.accurate_stream_measured` (schema 51); the anchored `Accurate stream:` pattern never takes it. The app's rips never send the flag (refused at the argv chokepoint). Pure, never raises.
- **`reread_ar_overrule.py`** — `.31`'s `--reread-until-accuraterip` lines (the fork's round 39 lap 1 S4, `cyanrip@e531a33`): the early end `Done; (read N matches AccurateRip at confidence C; agreement on X overruled by AccurateRip; kept Y, read K time(s))`, the same clause inside the eight limit lines, and the track block's `Secure re-read:  matched AccurateRip after N reads (agreement on X overruled)`. The parser files such a track as NOT converged (the fork's own statement, S6) and this module carries the other half, that AccurateRip ended or overruled the reads, for the per-track record (`track_record_sources.ar_guided_convergence`) and the footer check (`secure_rereads_footer`), which must not count an AccurateRip-ended track among the ones its `did not converge` list names. Pure, Qt-free, never raises; imports nothing from the parser. TASKS R145.
- **`record_track_v17.py`** — the two per-track keys cyanrip's diagnostics record gains at `cyanrip-diagnostics/17` (`.39` rebuilt, the fork's round 46 lap 3 S8): `stopped_on_request`, where the person's stop file ended the track's reads (`between_reads`, `during_read`, `before_a_whole_read`, the record's words, shared with `reread_limit`'s), and `stopped_read`, the read it stopped midway (`read`, `began`, `us`). States `read` / `not_stated` / `unrecognised` / `not_present`. Handed each row by `isrc_provenance.parse_isrcs`; the report carries both in `disc.error_positions` (schema v55). Its own module because `record_track_v11.py` is `/11`'s one job. Pure, never raises. TASKS R49.
- **`still_moving.py`** (2026-12-29, TASKS R532) — when a run that reads the disc is stopped: `StillMoving` hears the ripper's own lines (`run_capture(moving=…)`) and says to stop at the first of five limits (`Limits`; `DISC_SCAN`, `SETUP_LOOK`, `OFFSET_SEARCH`): nothing printed at all, one request to the drive unanswered, one search of many requests unfinished (`is_a_search`), nothing more printed, the whole run. Its clock starts with the ripper, not with the wait for the container. Also the sentence the window shows while a scan takes long (`progress_words`), and what to tell the person after one was stopped (`advice`). Qt-free; `hear` never raises.
- **`stop_track.py`** — *Stop this track* (TASKS R49): the rip's own stop file for cyanrip `.39`'s `--stop-track-file`, made empty with `mkstemp` in the system's temporary folder, where the securing pass and the chase run, never in a home folder, since cyanrip copies the path into the log it signs (`create_stop_file`, `stop_file_folder`; TASKS R392), a track's number added to it by the button (`request_stop`, which never creates the file, so a request landing after the rip leaves nothing behind), removed when the rip ends; which tracks a parsed log says were stopped (`stopped_tracks_in`, both forms), which stop file a spawned argv carries, and what a line of the rip's output says the stop did (`stop_said`, cyanrip's own sentence for the window). The file I/O never runs on the GUI thread. TASKS R49.
- **`reread_limit.py`** — which limit stopped a `-Z` secure re-read that did not converge: the repeat limit (`-r`, every build), or the fork's `--reread-time-limit SECONDS` (their round 36 lap 10 S11, built in `.28`; sent from round 39, `docs/dependency-contracts.md`), from the limit-hit `Done;` line and the track block's `Secure re-read:` row, plus the `Re-read limit:` header's seconds. Exists because the two limits mean different things: the repeat limit is reached by reads that did not agree enough, the time limit by reads that took as long as we allowed, possibly after one read, so the report and the EAC-layout log name the limit and never blame the disc for ours. The parser claims the lines (`_SECURE_DONE_FAIL` reads the time-limit line as not converged) and hands them here; report `tracks[].secure_rerip_limit_stop` and `rip.reread_time_limit_*` (schema 41). Pure, Qt-free, never raises; imports nothing from the parser. TASKS R81.
- **`release_ranking.py`** — ranks the release picker's candidates by the disc's MCN (`disc_mcn.py`, state `read` only) against each MusicBrainz barcode compared as an EAN-13 (UPC-A widened, GTIN-14 with indicator 0 narrowed, ASCII digits only): matches first, MusicBrainz's order within each group, and the sentence the picker shows. Never selects a release: a barcode is shared by reissues. Pure, never raises (TASKS R208, 2026-12-03).
- **`release_query.py`** — what is typed to *find the release by hand* (TASKS R207, the owner's word of 2026-12-05), checked at the boundary: artist and album words (either, at most 200 characters, no control characters), a MusicBrainz release link or bare ID (other MusicBrainz pages, other sites and Discogs refused by name), a barcode (UPC-A, EAN-13 or EAN-8, its GS1 check digit checked, with the UPC and EAN-13 forms to search by). Each refusal is a sentence to show, logged. Pure, never raises.
- **`submit_url_toc.py`** — the disc's own TOC (audio track starts and lead-out) read from the `toc=` of the MusicBrainz URL `cyanrip -I` prints, so the fit needs no new cyanrip line; `None`, logged, for anything not whole and consistent. Never raises (TASKS R207).
- **`release_fit.py`** — how a candidate's track count and lengths fit the disc's TOC: within 2 s fits (✓), within 10 s close (⚠), past that or another count does not fit (⚠), and *not checked* (ⓘ) where nothing could be compared; `needs_warning` for the question before use. Pure, never raises (TASKS R207).
- **`cd_text_offer.py`** — what the disc's CD-TEXT would put in the track list for a disc MusicBrainz has no release for: the disc's title and performer, each track's title and performer, the unknown rip's own placeholders where the disc gives none, an album artist from the tracks only when they all name the same one, and `None` when the disc gives nothing a placeholder lacks; plus the dialog's plain sentence. Pure, never raises (TASKS R206, 2026-12-03).
- **`ctdb_metadata_offer.py`** (2026-12-16, TASKS R209) — what CTDB's album details would put in the track list for a disc MusicBrainz has no release for: `choice_for` maps an album's tracks onto the disc's by position the way CUETools' `CUEMetadata.FillFromCtdb` does (titles only when it lists at least the disc's tracks), a track's artist its own else the album's, the unknown rip's placeholders where it gives none; `offer_from_ctdb` and the dialog's sentence; `cover_offer` picks the applied album's cover, else the first fitting album's, a primary cover first. Pure, never raises.
- **`disc_mcn.py`** — cyanrip's `Disc MCN:` start-report row, the disc's catalogue number, read for a rip log and for `-I` by one function so the two cannot differ (TASKS R176). Through `.34` printed only when set (`cyanrip@13bec0a:src/cyanrip_log.c:1367`); from `.35` always, with `Disc ISRC:`'s reason shape, as the fork's round 38 lap 3 S17 proposed. States: `read` (13 ASCII digits, never `int()` or `isdigit()`, which take full-width and superscript digits), `all_zero` (upstream's print of no MCN, never a catalogue number), `none` / `unknown` with the ripper's reason, `unrecognised` (kept, bounded, screened, logged), `not_present`. Held by the parser's ONCE echo guard, since the row sits between `CDDB ID:` and `Album:`. Report schema 47 `rip.disc_mcn`.
- **`c2_declaration.py`** — cyanrip's `C2 errors:` header line read as two facts in two slots (the fork's round 39 lap 3 S14): `c2_declared`, what the drive's capabilities page (MODE SENSE 2Ah) DECLARES (`declared_supported`, `not_declared`, `unknown` when the query failed, `unrecognised`, `not_present`), never what the drive can do, since the BDR-209D returns C2 pointers its page does not declare (their S11); and `c2_pointers`, EAC's "Make use of C2 pointers", `False` or `None`, never `True`. Reads upstream's wordings, the fork's to `.31` and the two it prints since `.32` (`not declared by drive (capabilities page, not measured)`, `declared supported by drive (capabilities page), not used`), each branch's two spellings to one state. Pure, never raises.
- **`c2_result.py`** — what a drive DID when a drive test asked it for C2 pointers (TASKS R322): *flagged*, *refused* or *nothing flagged*, with the counts, the ripper build and the time, read off the GUI thread from the record the `--read-c2` command wrote and kept in the drive's profile. `None` is *not asked*. A clean disc never undoes *flagged* (`keep`). Shown by `drive_report.py`; no rip decision rests on it.
- **`error_positions.py`** — where cdparanoia reported a hard read error or a skip, per track, from cyanrip's diagnostics record (`rip.track_state[].error_positions` as `{lsn, kind}` disc sectors, `error_positions_dropped`, `paranoia_all_reads`, the fork's `.25`, `cyanrip-diagnostics/10`). Reads the three fields tri-state (`read` / `track_not_read` / `not_present` / `not_determined`), bounds the list at the fork's own first-500-and-last-500 and counts every entry not kept, and checks the list against READERR + SKIP; the report carries it as `disc.error_positions` (schema v39) with the `error_positions_reported` warning and the `error_positions_count_disagrees` info issue. Each row also says whether a later pass re-read the track and which read its files hold (`reread_by_later_pass`, `kept_read`, schema v49, TASKS R131), because the row is the album pass's. From schema v53 (2026-12-16, R44) a row's `read_errors` and `skips` are paranoia's counters over every read when read (`counts_from`), since the list is capped at its first and last 500, `sectors_listed` counts distinct sectors, and the securing pass's own record gives the block a `securing_pass` of the same shape, its rows only for the tracks it read. It opens no file: `isrc_provenance.parse_isrcs`, the one reader of `track_state`, hands it each row. Pure, never raises. TASKS R44, the parse-and-report half; the EAC-layout wording goes through the handshake.
- **`unsure_positions.py`** — the report's `disc.error_positions` as a list a person can read and play (TASKS R205): each LSN placed in its track (`tracks[].start_sector`/`end_sector`/`filename`) as `m:ss.ff`, the excerpt window around it (two seconds before, five long), a position outside its track listed and not playable, a track whose kept read is a re-read (`read_speed.retried_tracks[].replaced`) saying so, and tracks with no record as *not recorded*, never *none*. `load_report` reads the file (off the GUI thread, by the dialog). Pure, never raises (property-tested).
- **`derived_extras.py`** — the post-rip step after the format copy (TASKS R201-R203), run last on the post-rip daemon so it reads the final FLACs: `ExtrasPlan` (frozen at the finish from `Config.hdcd_check_after_rip`, `deemphasised_copy`, `disc_image` and the rip's `-W`/`-E` handling, `cue_emphasis`), `run_extras` and its guarded form, the de-emphasised copy (`De-emphasised/`: flagged tracks through `transcode.derive_deemphasised`, the rest copied as they are; only when the rip kept the emphasis, so nothing is de-emphasised twice), and `ExtrasResult`, the report's `derived_extras` (schema 49) and the log view's lines. Re-run after a CTDB repair or a cover added later (`main_window_remake._start_reextras`). Since R216 the plan also carries the formats ticked under *Also make* and the MP3 quality, and `run_extras` makes them through `extra_formats.py` (report `derived_extras.formats`, schema 50). Qt-free; never raises.
- **`adapters/mp3_replaygain.py`** (extended 2026-12-07, the owner's "Do all"): measures the loudness of every lossy copy on the copy itself, MP3, Opus and Vorbis, and writes it in each container's own tags (`REPLAYGAIN_*` for MP3 and Vorbis, `R128_*` for Opus, RFC 7845); the module keeps its first name.
- **`extra_formats.py`** — several output formats in one rip (TASKS R216). `formats_to_make` turns `Config.extra_output_formats` (a comma-separated list, validated in `settings_validation.validate_extra_output_formats`) and the Output format into the formats to make, in `FORMAT_ORDER`, never the Output format twice; `make_extra_formats` makes each through `transcode.transcode_formats` (the one adapter, Critical rule #4) and checks each copy THIS pass wrote with `derived_verify.verify_derived_files`, as the Output format's copy is checked; `ExtraFormatResult` is one row of the report's `derived_extras.formats` and one log line. Its failures raise the same `issues` codes (`derived_extras_blocks.extra_format_findings`). On the post-rip daemon thread; never raises. *New file because* `derived_extras.py` would have passed the ~300-line heuristic and `adapters/transcode.py` is the encode only, not the checking.
- **`derived_extras_blocks.py`** — the `derived_extras` report block's TypedDicts, each `to_json` that fills one annotated with it.
- **`disc_image.py`** — the whole-disc image (TASKS R201): refuses a rip that did not finish or read only some tracks; moves cyanrip's cue to one file (`disc_image_cue`) with each file's length from its own `STREAMINFO`; checks each track start against the log's `Start LSN`; encodes through `transcode.derive_disc_image` into `Disc image/` (a subfolder, so no folder scan reads the image as a track); proves the image's PCM equals the tracks' PCM end to end (`derived_verify.pcm_digest_of_files`), deleting an image that does not; writes the separate cue when the style asks. Never raises.
- **`disc_image_cue.py`** — the image's single-file cue from cyanrip's gaps-appended per-track cue: every `FILE` replaced by one, every `INDEX` moved by the frames of the files before it, every other line kept byte for byte; refused (with the reason) for a file not whole CD frames, an index outside its file, a file the image does not hold or holds in another order, and a data track. `CUE_STYLES`, the Settings choice. Pure, never raises (property-tested; witnessed against EAC's TOC of the reference disc).
- **`ripper_ending.py`** — how cyanrip's own diagnostics record says the album pass ended: `exit_code`, `rip.interrupted` and `rip.interrupted_by`, as the fork's provider contract publishes them (§P8b). Recognised by the `cyanrip-diagnostics/` schema prefix, never its number (§P8a). Tri-state throughout: an absent, unreadable or unrecognised record, a missing field and a field of the wrong type are all "not determined", never false or 0. `disagreements` compares the record with our own reading (the rip's status and the exit code we reaped) and returns a sentence naming both answers wherever they differ, so neither is quietly preferred; the report carries them as `outcome.ripper_record` (schema v32) and the `ripper_record_disagrees` issue, and the status line says them. `read_ending` is the only I/O, on the rip worker's thread; it never raises. The handshake register's W6.
- **`rip_plan.py`** — renders, in plain words, what a rip is **about to** do, emitted to the log and the on-screen live log before anything spawns. The app builds the ripper's argv, so which flags a rip carries is our decision — and until this existed the only way to learn it was the finished artifact (`Invoked as:` in cyanrip's log, `ripper_argv` in the JSON), which is the wrong end of a 70-minute rip. The case that prompted it: `-Z` is on by default at 2 *and* runs in **dynamic** mode by default, so pass 1 carries no `-Z` at all and only AccurateRip misses are re-read — correct for a healthy disc, wrong for a session whose purpose is to exercise the secure-re-read path, and nowhere stated beforehand. Deliberately **not** a second argv builder: it describes the *inputs* to the one builder and the one decision the worker makes above it, naming the flag each becomes so the plan can be diffed against the artifact afterwards.
- **`flac_metadata.py`** — reads a FLAC's Vorbis comments and embedded pictures from its own metadata blocks, in pure Python, and **never raises** (a killed rip leaves 0-byte files). Not `metaflac`: that is the program our tagging pass WRITES with, and reading back through the writer is not a check; it would also be a subprocess on the GUI thread. Keys compare case- and underscore-insensitively, because writers disagree (`ALBUM_ARTIST` / `ALBUMARTIST`; the fork capitalises from `.19`).
- **`derived_metadata.py`** — its counterpart for the derived MP3, WavPack and WAV files (review C4, 2026-11-03): each one's tags (ID3v2, APEv2, RIFF INFO, as Vorbis names), picture count and sample count from its own bytes, counting what the file HOLDS so one cut short reads short. No `ffprobe` (a subprocess on the GUI thread the acceptance verbs run on); never raises, with a property test.
- **`rip_report.py`** — builds the machine-readable `<name>.platterpus.json` rip report (drive/rip settings, per-track CRCs + AccurateRip, the shared verdict, CTDB, checksums, embedded log). Pure and never-raises; reuses `verdict`.
- **`read_rate.py`** (2026-12-24, split from `rip_estimate.py`; TASKS R109, R172, R194) — how fast a drive reads, the one figure every length said before the fact rests on: seconds of reading per second of audio. A finished rip's first reads are folded into the drive's profile (`DriveProfile.read_rate`), which keeps the last `RECENT_RIPS` rips' own figures; the speed is their middle value, so one odd rip cannot move it. Before a drive has a rip of its own, only the rig's model has a figure (`MODEL_SEEDS`, measured on the fork's `.26` and later, which read about three times as fast as the builds before it). `ReadRate.source` says in words whose speed it is, and every estimate prints it. `tests/test_rip_estimate.py` works the figures out again from `tests/fixtures/rig_first_reads.tsv`. Pure; never raises.
- **`rip_estimate.py`** — the up-front rip time estimate (operator, 2026-10-05): audio × the drive's speed (`read_rate.py`) + `OVERHEAD_S`, ×(N+1) for uniform `-Z N`, stated as a range whose width is how far the filed rips fell from it (`OWN_SPREAD`; `SEED_SPREAD` for a speed that is not the drive's own); in dynamic mode a re-read track is stated as up to what its reads and the verified-read chase can take, never guessed. A drive with no speed gets no estimate. The constants are re-derived from the filed rig reports by `tests/test_rip_estimate.py`, which also holds every filed rip inside the model's range. Pure; never raises.
- **`rip_failure_evidence.py`** — what a rip that ended badly leaves for the person to send (TASKS R403, KDD-53). A drive that hangs before cyanrip opens its log, then Cancel, used to leave a bundle with no ripper line, no diagnostic and no report. `record_cancelled_rip` (the worker, after reaping a cancelled pass) records `ripper.cancelled` with the argv, the tri-state exit code and the ripper's output, head and tail, so an INFO log carries cyanrip's words; `record_stall` (the window's watchdog, once per stall) records `ripper.stall_detected` with the silence and the track; `write_failure_report` runs a no-log rip's report on the report writer's thread and logs what became of it; `failure_report_member` names that report in the rip's bundle (`ripfailure/`); `note_dropped_bundle` logs a bundle the close did not build. Qt-free; never raises.
- **`rip_timing.py`** — wall-clock rip timing: actual elapsed + a realtime multiplier (elapsed ÷ audio length). cyanrip's own ETA is deliberately not recorded — it's computed per read-pass and badly misleads on marginal `-Z` discs.
- **`work_progress.py`** (2026-12-04, TASKS R263) — `WorkCounter`: how far a post-rip job has got. It wraps the job's own per-file callable (the CTDB check's decoder, the FLAC check's and the format copy's runner), so it counts files the job really finished, and starts its clock at the first; time left is files done over time gone (`time_left.from_progress`). A job with no per-file step (the CTDB repair, the disc image) carries the reason it has no figure. Thread-safe; no Qt.
- **`update_reply.py`** (2026-12-04, TASKS R262) — the one answer *Check for updates* gives, for Platterpus and cyanrip together: both checks run on their own worker threads and, when both have answered, this words one reply saying what is current, what has an update, and offering an install for each, from the sentences the two checks already used. Pure and Qt-free. (Entered here by the R263 merge, which found it missing from this map.)
- **`deps/published_builds.py`** (2026-12-04, TASKS R262) — the builds the cyanrip fork has published, as rows for *Change cyanrip build…*: which rows, the line naming each, the sentence saying what it is, and the offer handed to the install so it builds the row with the options the fork published. Pure and Qt-free. (Entered here by the R263 merge.)
- **`time_left.py`** — the one way Platterpus says how long is left (the owner, 2026-12-04, TASKS R263): "About 25 min left (finishes about 9:40 PM)" while work runs, a range before it starts ("About 2–3 h"), and "Time left: not known yet (reason)" when there is no basis. The finish clock is local time in the person's 12- or 24-hour form (`QLocale`); `Pacer` limits a running figure's line to about one change every ten seconds; a disc swap's exact `countdown_line` drops "About". Every progress bar's line comes from `line`, so no screen words it its own way. Pure; never raises (`tests/test_time_left.py`, a hypothesis property).
- **`checksums.py`** — per-file SHA256 digests, the "has anything changed since the rip?" integrity record; embedded in the JSON report (not a separate `.sha256` sidecar, per the one-debug-file rule).
- **`cue_validate.py`** — parses the `.cue` cyanrip writes and judges it against what we know *independently* of it: the ISRCs and titles from the argv we sent, the pre-gap frame counts from the ripper's own log. Pure and never-raises, so it is testable against real committed cues and can never stall a GUI slot. Exists because the cue was **external input nobody read** — the 2026-08-05 rig rip shipped a cue missing 9 of 14 ISRCs and carrying a U+2236 escaping artefact in its album title, and both were derivable from facts already in the report.
- **`copies_made.py`** (2026-12-28, TASKS R492) — which copies a finished rip has beside its FLACs, by name (`copies_of`, pure): what each step says it made, and before a step has run what was asked for, with the de-emphasised copy counted only when the rip log flags a track. Asked when the FLACs change under the copies, before a new rip would leave them behind, and before the window closes. `with_cover` asks for the ones that can hold a cover (R503).
- **`cue_emphasis.py`** — the cue's `FLAGS PRE`, judged from two facts that are not the cue (TASKS R122, 2026-11-04): what the argv told cyanrip (`-W` keeps a pre-emphasised track's own samples; `-E`, which wins over `-W`, or no `-W` de-emphasises, cyanrip's `crip_deemphasis_active`) and which tracks cyanrip's `Preemphasis:` row flagged. The cue must carry `FLAGS PRE` exactly on a pre-emphasised track whose emphasis was kept. Tri-state: an argv not recorded, passes that disagree, or a track with no reading is not determined. Pure; `rip_audit`'s `cue_integrity` calls it after `cue_validate`.
- **`evidence_bundle.py`** — builds the **single file a user sends**: one `.tar.gz` in the folder of files to send, `~/Downloads/output-platterpus/bundles/` (`paths.SEND_DIR`; R442), holding the app log and its rotations, the rip's `.log` / `.cue` / `.platterpus.json` / EAC export, the session diagnostics, and (for a `--run-script` run) the transcript and screenshots. Written automatically on **every** rip outcome — success, partial, cancelled, failed — because the outcomes worth sending are exactly the ones a "write it when we finish nicely" hook skips. Three properties are load-bearing rather than tidy: **no audio can enter**, enforced by an *allowlist* of text extensions (a denylist fails open, and silently, the first time an unlisted format appears — Critical rule #8), with the widened image rule scoped to directories the caller names explicitly so an album folder's record-label artwork is never swept in; **every omission is named** in the archive's `MANIFEST.txt` with its reason, because a bundle quietly missing three artifacts looks exactly like a complete one; and it **never raises**, since a convenience wrapped around a finished rip must not surface as a crash after a successful one. Qt-free and pure enough to unit-test — the caller supplies the in-memory text and owns the daemon thread it runs on (gzipping a 4 MB log is not GUI-thread work). **Bounded in three directions** (0.6.18), because the per-file cap alone bounded nothing useful — the app log rotates, so six files were each permitted 16 MiB and the first version held them all in memory at once: files are streamed one at a time, the whole payload is capped at 64 MiB with every over-budget file named in the manifest, and `prune_bundles` keeps the newest 20 of each kind (R270: every bundle shares one folder, so a day's report bundles must not prune a test bundle). Pruning matches only the exact filename `bundle_filename` generates rather than a `*.tar.gz` glob, so a user's own archives — or their renamed keepsake copy of a bundle — in that folder are never candidates.
- **`disc_identity.py`** — answers whether the disc that was ripped is the disc whose tags were looked up (TASKS P1 #1, the top archival risk; that list is now in `docs/archive/tasks-closed-to-2026-11-16.md`): the MusicBrainz disc ID the pre-rip scan read and the MusicBrainz lookup used, snapshotted at Start (`RipParameters.lookup_disc_id`), against the disc ID the rip's own log reports. Both are cyanrip's `DiscID:` line from one binary, so like is compared with like. **Tri-state**: `match`, `mismatch`, or `not_determined` when either side is absent or not shaped like a disc ID — never a pass and never a mismatch. A mismatch is archival (one album's audio filed under another's tags, which AccurateRip cannot catch because it checks the disc actually read), so the report's verdict and the window's banner are downgraded through `verdict.apply_downgrades`, the report raises `disc_identity_mismatch` (error) and the audit a `warn`. Nothing is deleted or moved. Pure, Qt-free, never raises.
- **`verification_gates.py`** — reads `verification.gates` from what happened, not from the settings (the owner's known-fixes list of 2026-10-21, item 5; TASKS P2 #4/#5, now in `docs/archive/tasks-closed-to-2026-11-16.md`). `rip_report.build_gates` builds each gate from the request; `gates_from_results` corrects a `"ran"` from the result block beside it, to `"ran — passed"`, `"ran — failed"` or `"not run — <the checker's reason>"` (a missing `flac`, a CTDB lookup that failed). `verification_completeness` writes `completeness.verification` (tri-state `complete`, which checks did not run, which left no result, which steps the unattended quit cut short), and `CUT_SHORT_GATE` / `verification_cut_short` mark a check still running when that quit gave up. `gate_claims_ran` is the one predicate for "did this check run". Pure, Qt-free, never raises.
- **`send_folder.py`** — the words for the ONE folder of files to send (the owner, 2026-12-05: *"i dont want to need to look around"*; TASKS R270): the word each bundle's file name carries (`bundle_kind`: the test's name, letters only, so `platterpusDisccensus20261205t161014z.tar.gz`; `Reportbundle` for a rip's report bundle), the label of Help → *Open the folder of files to send* and of every closing dialog's button, and the lines that name the one file and its folder (`send_folder_lines`). The folder's path is `paths.send_dir`, with the program's other paths. Split from `evidence_bundle.py`, which a ratchet holds at its size and which needs none of this to walk, filter or budget an archive. Pure and Qt-free.
- **`bundle_integrity.py`** — renders the part of a bundle's `MANIFEST.txt` that lets a receiver check the bytes they extracted against the bytes we wrote: one SHA-256 per included member, in `sha256sum`'s own line format, so `grep … MANIFEST.txt | sha256sum -c` needs no parser of ours (the cyanrip fork's round 32 lap 9 S8). The hash is of the bytes written into the archive, never the file on disk, so a bounded file is hashed with its elision marker. It also renders the record of what the export changed (S10): each member whose home-folder paths were replaced, with its count and its hash before the change, and each member kept byte for byte although it names one, with the reason. Split from `evidence_bundle.py` because that module is held at its size by a ratchet and this concern needs nothing of its walking, filtering or budget. Pure and Qt-free.
- **`export_redaction.py`** — replaces home-folder paths with `~` in every text member of a bundle as it is written (the cyanrip fork's round 32 lap 9 S10), with the fork's own shape-based pattern (`/home/<name>`, `/var/home/<name>`, `/Users/<name>`, `C:\Users\<name>`) plus this machine's own home exactly. **A member whose bytes are signed is written byte for byte** and named in the manifest with the paths it still carries: a cyanrip log (its `Log FUN512:` line, which `--verify-log` checks) and our EAC-compatible log (its checksum footer), because a genuine log that fails its own check is worse evidence than one naming a folder. `HANDSHAKE-` wire lines are left as they are. Decodes with `surrogateescape`, so bytes that are not UTF-8 survive exactly. `names_a_home` asks the same redaction whether a text holds a home folder, for a path that must never reach a signed log with one (the stop file's check at the argv chokepoint, TASKS R392). Since TASKS R407 `redact_all` also masks a drive's serial number (`drive_serial.py`), counted, in a signed member too, whose record then says the copy no longer passes its own check. Pure, Qt-free, never raises.
- **`paste_redaction.py`** — text a person copies to paste in public, redacted the way the report bundle is (TASKS R405, KDD-53, the audit of 2026-12-21: Help → Report a problem → Copy diagnostics put the person's home folder, and so their user name, in every argv, detail and path, while `REPORT_NEXT_STEP` sends them to a public issue). `redact_for_paste` calls `export_redaction.redact_all` with this machine's homes, its hostname and the names list kept outside the repository, the three the bundle reads, so the two cannot disagree about what is private; `privacy_lines` says how many home paths, hostnames and names were replaced, or that names were not checked. A failure is said at the end of the text rather than the text withheld. Never raises; Qt-free.
- **`diagnostics_record.py`** — says where cyanrip's diagnostics record is, so each rip's report bundle can send it. The record is the only evidence for a rip cyanrip refuses before it opens a logfile, and it never reached the bundle: cyanrip runs with its cwd at the rips ROOT and is handed a bare file name, while the bundle walks only the album folder below. The record's path is read off the argv as spawned (the last `-j` wins, as in cyanrip) and the directory the pass ran in, never predicted, and `bundle_members` names each record for `evidence_bundle.build_bundle(files=...)`, which holds it to the strict allowlist and writes a manifest row when it is missing. **The record is deliberately not moved into the album folder**: a rip leaves only its `.log`, `.cue` and `.platterpus.json` there (the maintainer, 2026-09-27), and embedding the record in `.platterpus.json` is deferred to the next round because it moves the report schema. Pure and Qt-free; it touches no file.
- **`read_choice.py`** — which tracks' kept reads a database chose (TASKS R472, KDD-55): kept at the read limit for AccurateRip's match, one of our single re-reads, or a later pass's read put in for that reason alone. A re-read whose reads agreed was chosen by them. Both submission records refuse such a rip through this one rule; a track whose record is missing is unknown, and refused. Pure, never raises (hypothesis); a new kind of record fails `tests/test_read_choice.py` until it is judged.
- **`read_offset_check.py`** — answers whether the read offset a rip applied is the one AccurateRip's drive-offset list gives for its drive (TASKS P2 #6, now in `docs/archive/tasks-closed-to-2026-11-16.md`; the owner's known-fixes item 11, 2026-10-21). The drive is the one the rip's own log names (cyanrip's `Drive used:` or `Device model:` banner, with the firmware revision and interface words dropped), looked up by `OffsetDatabase.lookup_entry`, the one rule the app also applies offsets with (`lookup` delegates to it). Four states: `matches` (naming the list's row), `differs` (naming both values; the report's `read_offset_differs_from_accuraterip` warning), `drive_not_listed` (an info issue) and `not_determined` (no drive named, no list given to the writer, no offset stated; never a pass, no issue). Beside it, KDD-31's evidence: whether this rip's AccurateRip matches re-confirm the offset (`confirmed` / `not_confirmed` / `not_determined`). Written as `rip.read_offset_check` (schema v39) and shown in the results pane by the same wording. The list arrives as a Protocol, so the module never imports the adapter. Pure, Qt-free, never raises.
- **`verified_read_chase.py`** — whether a track gets the verified-read chase (TASKS R7): the disc is in AccurateRip, the read the album keeps is not verified (confidence >= 1, the one definition), and the drive returned more than one value for the track (its `-Z` loop's printed values compared only with each other, or two block CRCs). The bound is `chase_budget.py`'s (the user's `-r`, at most 5, or 16 with a time budget for a track AccurateRip knows at high confidence; round 39). Also the report blocks (`kept_read`, `verified_read_chase`, schema 39) and the kept chase log's sections. Pure, never raises.
- **`unfinished_refix.py`** — what a securing pass that was stopped may still give the album, per track (TASKS R67, run B of the 0.7.112 Full acceptance runs): the track's block reached `File(s):`, `verdict.reread_supersedes` keeps it on AccurateRip's word, and its FLAC was closed by its encoder with the read's sample count (`checksums.flac_total_samples`, because `File(s):` prints before the encoder is joined). The refusal reasons are the report's `not_replaced_because` (schema 40). Pure, never raises.
- **`reader_release.py`** — after a cancel, whether the ripper's reader let go of the drive within `READER_RELEASE_WAIT_S` (20 s), asked through `drive_control.device_is_held` (TASKS R251, the fork's round 43 lap 5 S13). cyanrip finishes its log and writes its record as it exits, and behind the Distrobox wrapper it can outlive the process our cancel reaped; so the securing pass's files are collected, and its temporary folder cleared, only once the drive is released, and the folder is kept when it is not. Tri-state, injected clock, never raises; runs on the rip worker's thread. **R258:** `await_readers_before_packing` waits, under one bound (`PACK_WAIT_S`, 118 s), for the background stop of each `cyanrip` script step the run stopped (`exit_work.join_free`) and then for its drive, on the bundle's thread, before the script run's or the acceptance session's bundle is packed; `pack_fact` puts what it found in the bundle's facts.
- **`record_fate.py`** — what became of each ripper invocation's `--diagnostics` record (TASKS R9). The securing pass runs in a temporary folder deleted when it ends, and its record went with it, unsaid: two of the 2026-10-13 Full acceptance run's eleven invocations left none and the MANIFEST was silent. `keep_securing_record` runs on the rip worker's thread before the folder goes and copies the record into the rips root as `<name>-securingpass.json` (never overwriting; never the album folder), or returns a `RecordFate` saying why it is missing (no record named, not written, the rip cancelled, the copy failed). The report writes it as `outcome.securing_pass_record` (schema v34) with a `securing_pass_record_missing` info issue. `record_absences` runs when a session is packed: it reads each rip's report and names, in the MANIFEST's `ripper -j records missing` line, every pass whose record is missing and why, cross-checked against the records the scan found, and counts what it cannot see (no report, a pre-v34 report, an unreadable one) rather than reading it as nothing missing. Qt-free; never raises.
- **`record_embed.py`** — cyanrip's whole `--diagnostics` record in the report (TASKS R160; our status line `j-record-embedded`). `read_embedded` runs on the rip worker's thread, beside `read_ending`, for the album pass's record and the securing pass's kept copy, and parses each one whole: every key, value and order kept, only the whitespace the report's, with the file's `bytes` and `sha256` beside it. A record that would have to be rewritten to be written (`NaN`, `Infinity`), is not a `cyanrip-diagnostics/` record, or is over 4 MiB is not embedded, and says why; bytes that are not UTF-8 are said (`utf8_valid`), and so is a repeated key. The report carries it as `ripper_diagnostics` (schema 49) among the bulk blocks, with `RELY_ON`, the sentence saying what a reader may rely on. The records stay in the rips root for the bundle; the chase reads' records are not embedded. Never raises.
- **`record_encode_failures.py`** — each track's `encode_failures` (`cyanrip@ce0be45:src/diagnostics.c:842`, since `/8`), read from the embedded album record into the report's `rip.encode_failures` and per track `encode_failures`, beside the log's `Encoder errors:` count: `read`, `not_present` (before `/8`) or `not_determined` (no record), never 0 for unknown; a row without a count makes the totals a floor and nothing is compared. The report raises `encode_failures_disagree` when the two disagree and `encode_failures_in_record` when only the record names failed encoders. Pure, never raises.
- **`session_sources_record.py`** — the acceptance session's `SOURCES.txt`, every path the session asked for and what became of it, rendered AFTER the bundle has judged every file (`evidence_bundle.build_bundle(late_text=...)`) and read from the bundle's own entries, so a file the size budget or the allowlist refused is never called archived: on the 2026-11-03 Full acceptance run `SOURCES.txt` said app-log rotations `.6` to `.10` were archived while `MANIFEST.txt` said the budget refused them. It also decides that an app-log rotation last written before the session began holds none of its lines, so `test_session._stage` names it and leaves it on disk instead of spending the budget on it (that run spent 42 MB on earlier days' rotations); a rotation whose time cannot be read is collected. Pure except one `stat`; never raises.
- **`disk_space.py`** — the free-space check a rip passes before the ripper is spawned (review C10, 2026-11-03: none existed). It estimates a FLOOR of what the rip writes, from the selected tracks' MusicBrainz lengths: the FLAC master at 0.3 of the 176,400 bytes a second of CD PCM, plus the derived format's own floor (WAV 1.0, WavPack 0.3, MP3 0.04), and refuses only when the output folder's filesystem (the nearest existing parent, `shutil.disk_usage`) has less than that, with a sentence naming the folder and both sizes. Tri-state: no lengths, or a filesystem that gives no answer, is "not checked" and never refuses. `RipWorker._space_refusal` calls it on the worker's thread, so a stalled network mount cannot freeze the window. Pure except one `statvfs`; never raises.
- **`output_writable.py`** — the writability check a rip passes before the ripper is spawned (the owner's word for 0.7.119, item 3: a rip to an unwritable folder used to start and fail inside the backend's `mkdir` with "unexpected error: [Errno 13]"). The output folder may not exist yet, so it asks the NEAREST EXISTING part of the path (`os.path.lexists`, so a link to nothing counts as in the way): it must be a folder, and `os.access(W_OK | X_OK)` must allow this user to create entries in it (which also says no on a read-only filesystem). A refusal names the folder and what is wrong, and is logged as a warning. Tri-state: a filesystem that gives no answer is "not checked" and never refuses. `decide` is pure over the gathered facts (a test can deny a write even as root); `check_output_writable` gathers them once, with `os.access` injectable. `RipWorker._write_refusal` asks it on the worker's thread before `_space_refusal`, and the refusal reaches the status line as "Error: …" through the failed-rip path, as the free-space refusal does. Never raises.
- **`reconciled_verdict.py`** — the one line under the verdict banner that reconciles AccurateRip and CTDB (UX review of 0.7.127, V2 and A3; TASKS R181), always naming the source that decides: AccurateRip for every track it compared and rejected (a CTDB match does not clear it), CTDB for a track a CTDB repair replaced and a fresh CTDB check confirmed (AccurateRip's answer describes the read the repair replaced), CTDB for a disc AccurateRip has no answer for. Carries `ctdb_disagreement`'s note and `verdict.reconcile_ar_ctdb`'s reconciliation word for word; no CTDB answer means no line. `repaired_tracks` is the one reading of a repair record the line and the track list share. Pure; never raises.
- **`ctdb_disagreement.py`** — where CTDB's per-track answer disagrees with a track AccurateRip does not contradict (the owner's word for 0.7.119, "do 1 - 4 as recommended", item 1). AccurateRip stays the one source of WRONG (`verdict.track_accuraterip_contradiction`); this module decides only the NOTE: a track CTDB `differs` on, or agrees with only a minority on (`outvoted`), on a track AccurateRip does not contradict (neither `wrong` nor `differs`), gets `ⓘ CTDB disagrees on track N (differs|outvoted); AccurateRip is the verdict`. `ctdb_disagreements` is the one predicate (it reads an in-memory `CtdbTrackResult` or a report's `ctdb.tracks[]` row alike) and `ctdb_note_sentence` the one wording; the track list's Status cell and tooltip (`ui/track_results.py`) and the reconciled verdict line under the banner (`reconciled_verdict.py`, which since R181 carries the note word for word) delegate to them. Tri-state: `not_determined` is no disagreement. Pure; never raises.
- **`paranoia_scope.py`** — answers *was the secure re-read genuinely exercised?* for `rig-check`'s `parser/paranoia` row, counting the securing pass. In dynamic mode the album pass reads each track once and the re-read runs in a second ripper invocation whose log is kept beside the album's as `<album>.platterpus-securing-pass.txt`; the row read only the album's log and said "exercised: no" about the 2026-11-03 Full acceptance run's whole-disc rip, whose securing pass re-read track 5 three times. Each pass is read with `parsers.rip_log.secure_rerip_tracks_scoped`, the predicate `expect-secure-rerip` grades, and each is bounded against its own disc block (`sum(per-track) <= disc`, per counter), never against the other run's. Pure; never raises.
- **`securing_exit.py`** — the securing pass's exit status twice, each named for the process it describes (TASKS R64, the plan of record, Appendix H §3): `wrapper`, what Platterpus reaped from the host-exported `~/.local/bin/cyanrip` (the number `outcome.securing_pass_exit_code` has always held), and `reader`, cyanrip's own inside the container, read back from the kept `--diagnostics` record (`record_fate.RecordFate.ending`). Disc 1 of the 2026-10-21 Full acceptance run recorded 1 and 143 (SIGTERM) in two places and neither said which process each came from. The report writes it as `outcome.securing_pass_exit_codes` (schema v42) with `agree` null unless both are known, and a sentence naming both; a difference is recorded, never resolved by preferring one. Pure; never raises.
- **`first_pass_reread.py`** — a track's first-pass `-Z` verdict, kept when a securing read replaces it (TASKS R114, finding 2 of the 2026-11-03 Full acceptance run: track 3's first pass did not converge after 5 reads, the securing pass converged after 3, and the merge kept only the second, so `heavy_reread` missed it and the EAC-layout log said *confirmed across 3 secure re-reads*). `snapshot` is what the merge (`ui/main_window_rip._merge_shipped_track`) stores on `TrackResult.first_pass_reread` before it replaces the read's own fields, never overwriting an earlier snapshot; `did_not_converge` is what `track_read_effort_flag` asks; `clause` and `sentences` are the words the EAC-layout note and the `heavy_reread` issue print. Two facts, two slots: the track's own fields stay the shipped read's. Pure, never raises.
- **`cancel_cause.py`** — who cancelled a rip (TASKS R62, the plan of record, Appendix H §3). Every route that stops a rip goes through the window's one Cancel (`RipMixin._on_rip_cancel`), which assumed the user: on 2026-10-21 the acceptance runner cancelled disc 1 when its six-hour `wait-for-rip` ran out, and the app log said "rip cancel requested by the user" and the EAC-layout log "you cancelled the rip". Each caller now names itself with a `CancelCause`: `user` (the button, a hand-pressed Force stop), `time_limit` and `run_ended` (the script runner ending its run), `script_step` (`cancel-rip`, `expect-offset-refusal`); one nobody named is `not_recorded`, never the user. `who` words the app log's cancel line, `sentence` the report's `outcome.cancelled_by` (schema v42, with the `rip_cancelled` issue) and the EAC-layout log's interrupted-pass line. Pure; never raises.
- **`eac_track_verdict.py`** (split from `eac_log_export.py` on 2026-11-11, G3) — the line at the foot of each EAC-layout track block and the precedence between its cases: `Copy NOT confirmed — not verified: unreadable on this drive` first (R49, 2026-12-16), then `Copy NOT confirmed` (skips, a time limit, re-reads that did not converge), `Copy finished — this read was then repaired from CTDB`, EAC's bare `Copy finished` for a contradicted track, `Copy finished — the reads disagreed` (with or without AccurateRip verifying the read kept), and `Copy OK` only when none applies; and `accuraterip_row`, which keeps `Accurately ripped` off a repaired track's AccurateRip row.
- **`eac_error_positions.py`** (2026-12-03, TASKS R44) — each EAC-layout track block's `Suspicious position` lines from the report's `disc.error_positions` row, in the wording our round 43 lap 2 S29 proposed: one line per run of adjacent unsure sectors, timed `h:mm:ss` from the read's own start (`TrackResult.read_start_sector`, the `(with offset: N)` beside `Start LSN:`), sectors listed twice counted once, runs in one second merged, and `Suspicious positions not all listed: N more` for the track's positions not listed (dropped entries, ours), with sectors outside the track's read counted apart on `Suspicious positions outside this track's read: N` (R380, the fork's round 46 lap 3 S22). EAC's lines come from the record of the pass whose read the file holds: the album pass's, or the securing pass's when its read replaced it (`securing_pass`, 2026-12-16); every other pass's positions go under a heading of ours that names whose read they were (R131), never EAC's line. Pure, never raises.
- **`unreadable_track.py`** (2026-12-16, TASKS R49) — *Not verified: unreadable on this drive*, EAC parity Part F row 5: a track nothing verifies (`track_proof` finds no proof and no CTDB repair rewrote it) whose re-reads ended at a bound (the `-Z` loop's repeat limit or our time limit, the securing pass's re-read left unverified and unkept, the chase's attempt limit or time budget) after paranoia counted a skip or a hard read error in some pass. Reads that differ with nothing counted are not called unreadable (they keep *did not converge*), and a stop at our time limit with nothing counted is our limit, not the disc. `unreadable_tracks` is the one call the report, the EAC-layout log, the track table and the status line make. Pure, never raises (property-tested).
- **`unreadable_passes.py`** (2026-12-16, TASKS R49) — the verdict's evidence, one entry per pass that read the track: reads, the values read (the file's marked kept), the time (cyanrip's `Elapsed:` for a `-Z` pass's reads together, the chase's own time per read), and paranoia's skips and hard read errors from the record's counters over every read, or the log's count for one read. Pure, never raises.
- **`unreadable_words.py`** (2026-12-16, TASKS R49) — the verdict's words and shapes: the sentence, the report's `tracks[].unreadable_on_this_drive` block (schema v53) and `track_unreadable_on_this_drive` warning, the EAC-layout log's `Unreadable:` row and `Copy NOT confirmed — not verified: unreadable on this drive` status line, the track table's `⚠ Unreadable on this drive` and the status line's clause. Pure, never raises.
- **`eac_header_rows.py`** (split from `eac_log_export.py` on 2026-12-03, TASKS R219) — the EAC-layout header rows that state a policy or a provenance rather than a value the ripper prints: `Gap handling`, decided from the pregaps cyanrip measured, with any track it could not decide named in parentheses (`Appended to previous track (track 9's pregap undecided: 94 or 95 frames)`), never `Not detected` beside one; the encoder line (TASKS R220), cyanrip with the libavcodec its own `Encoder:` row states, and host `flac` only for a track a CTDB repair re-encoded; and the one wording for an unreported row, `UNREPORTED`. Pure, never raises.
- **`eac_toc_table.py`** (split from `eac_log_export.py` on 2026-12-16, TASKS R369) — the EAC-layout log's *TOC of the extracted CD* table, byte for byte EAC's columns, from each track's own sectors for a whole-disc rip; for a partial rip, every track of the disc, from the scan's TOC (`cyanrip -I`'s MusicBrainz address, `submit_url_toc.py`), used only when its MusicBrainz disc ID (`musicbrainz_disc_id`) is the rip's own `DiscID:`, else no rows and a sentence saying why, so Picard, which reads the disc ID from that table, refuses the log rather than look up a shorter disc. Pure, never raises.
- **`eac_log_export.py`** — renders a parsed `RipLog` into an EAC-*layout* text log, conspicuously attributed and **never signed** (signing would forge EAC provenance — see `docs/eac-parity.md`); the human-diffable companion to the JSON report.
- **`diagnostics_scope.py`** — the report's `diagnostics` block scoped to the rip it describes (TASKS R117, finding 9 of the 2026-11-03 Full acceptance run: the collector is process-wide, so every report repeated every diagnostic of the session, and the secure re-read's report opened with the previous rip's track 5). `scoped_to_rip` keeps the items recorded from `timing.started_at` on and counts the earlier ones once in `earlier_in_session` with their codes; `scope` says which. No upper bound, because a post-rip check records after the rip ends. A start that does not parse leaves the block session-wide. Pure, never raises.
- **`log_buffer.py`** — in-memory capture of this session's log lines (minus lines belonging to a different album's rip) for embedding in the per-album JSON report; the on-disk rolling `log.txt` still records everything.
- **`drive_profiles.py`** — per-drive profiles keyed by a stable hardware fingerprint (WWN → serial → vendor/model), with provenance + confidence per learned fact; since 2026-11-13 the selected drive's record IS the offset a rip applies, decided by `offset_config.offset_for_drive` (KDD-23, amended).
- **`cache_check_plan.py`** — pure: whether a drive's saved cache verdict still applies (`verdict_state`; a firmware change since the measurement, kept in `cache_defeat_release`, re-opens it), whether Set up drive starts the check by itself, waits for a disc, or waits for the drive (`decide_auto_check`), and the note a rip shows on a drive with no verdict (`rip_start_note`). TASKS R53, the owner's rule of 2026-11-12 that drive properties are tested once, up front.
- **`drive_declarations.py`** — pure, Qt-free: what a drive declares about itself, read once at drive setup and saved in its profile (TASKS R152, the owner's rule of 2026-11-12). The `Accurate stream:` and `C2 errors:` lines through the rip log's own parsers, the read-speed cap through `drive_speed_state.cap_from_record`, and page 2Ah byte 6's *Lock* and *Lock State* bits from the diagnostics record; tri-state, declarations not measurements. Also reads the disc's `AccurateRip ID:` for the offset record (R250). Never raises.
- **`drive_report.py`** — pure: the drive report (TASKS R137 parts 2 and 3) from the saved profiles: each drive's offset and the discs behind it, its cache verdict with the probe and when, and its declarations. No serials, WWNs, host names or home folders, and no clock read. `--doctor` prints it (`check_drive_report`), every report bundle carries it (`drive-report.txt`), and Help → *Report this drive…* copies it. Also `cache_defeat_provenance`, the EAC-layout row's "which probe and when" (R163). Since 2026-12-21 (TASKS R404, KDD-53) each drive's block also names drive setup's kept raw record and the menu that opens its folder, never a path (`kept`, read by the caller).
- **`drive_setup_record.py`** — drive setup's raw `--diagnostics` record, kept (TASKS R404, PLANNING KDD-53): the declarations probe's record (the drive's INQUIRY, MODE SENSE page 2Ah and GET CONFIGURATION replies) copied byte for byte into the logs folder before its temporary folder goes, as `drivesetup<drive><stamp>.json` (letters and digits, the drive named from its own INQUIRY), the newest three per drive (`keep`, `kept_by_drive`); the report bundle's sweep of that folder and the acceptance session's `session_sources` carry them, through the bundle's redaction, which masks the drive's serial number in the copy it sends (`drive_serial.py`, R407); the kept record keeps it. Never raises.
- **`drive_serial.py`** — a drive's serial number hidden in what is sent or filed (TASKS R407, KDD-53, the owner's word of 2026-12-21: *"Hide it from now on"*). Reads GET CONFIGURATION feature 0108h, *Logical Unit Serial Number*, out of a reply (`serial_from_configuration`) and masks only its data bytes with `*` (`2A`), so the reply keeps its length and every feature still parses (`mask_configuration`); `mask_serials` finds every reply in a text (a `"configuration"` object's `"bytes"` value, or a hex run with MMC's shape: Profile List first, codes ascending, an ASCII serial) and masks the serial there and wherever else the text carries it, as hex in either case on a byte boundary or as text outside a longer word, each occurrence counted; a serial under six characters or one character repeated is masked in its reply only. `this_machines_drive_serials` adds the serials this machine's drive profiles hold. Called through `export_redaction.redact_all` by the report bundle, Copy diagnostics and `scripts/evidence_file.py`; the user's own files are never changed. Pure apart from the profile read; never raises.
- **`tested_drives.py`** — pure: the drives the project has run its Full acceptance run on (`TESTED_DRIVES`, today the one rig drive) and the line Set up drive shows on any other named drive, that the project has not tested it and how to tell us how it behaves (TASKS R404, PLANNING KDD-53). Tri-state: a drive with no name is not determined, never called untested.
- **`offset_search_outcome.py`** — pure: the sentence Set up drive adds after an offset search goes through the ledger (TASKS R250): a found value that lost to a saved one, with both values; a second disc confirming; the same disc again, which does not confirm.
- **`adapters/disc_look.py`** (2026-12-29, TASKS R532) — the argv of a look at the disc, `cyanrip -I -N -l 1 -d <dev>` (`look_args`), which the disc scan, the declarations probe and the speed check share: why one track's block is asked for and when every one is, cyanrip's refusal on a disc with no track 1 (`first_track_is_not_one`), and whether the disc's text was left out (`text_was_left_out`). Pure.
- **`adapters/drive_declarations_probe.py`** — Set up drive's declarations probe (TASKS R152): builds `cyanrip -I -N -l 1 -d <dev>` (`disc_look.py`) plus, on a fork build, `--read-vendor-settings --consumer --diagnostics <record>`, checks `-N` at the chokepoint, runs the host-exported ripper in its own killable slot in a temporary folder, reads the record and hands both to `drive_declarations`.
- **`drive_review_speed.py`** — pure: the drive review's line for the reading-speed check (`speed_item`, TASKS R457), compared by the answer and never by the speeds beside it.
- **`speed_answer.py`** — pure: whether a drive reads slower when it is asked to (TASKS R457), as its profile keeps it: *obeys*, *ignores* or *not determined* with a reason from a fixed list, the two speeds, the firmware, the day and the ripper. Says whether the answer still holds (`state_now`: a new firmware re-opens it), whether setup should check (`check_due`), what a rip's slower passes may take as known (`drive_obeys`), the words every place shows, the rip report's block, and the stored form.
- **`speed_check_place.py`** — pure: where on the disc the speed check reads (`choose_place`): the last tracks with fifteen minutes of audio, where a drive is fastest and a fall shows most.
- **`speed_check_rule.py`** — pure: what the speed check's timed reads mean (`judge`, `ask_again`), with every length and margin and the filed measurement it comes from. Anything in doubt is *not determined*. Never raises.
- **`adapters/speed_check_probe.py`** — runs the speed check: `cyanrip -N -I` for the track list, then timed reads of the same place at the drive's own speed, with `-S 4`, and with `-S 72`, each ended after 20 s by `--stop-track-file` and each in a temporary folder of its own that is removed with its audio. Its own killable slot (`SPEED_PROBE`), one time limit for the whole check, and full speed asked for again however it ends, except when it is stopped.
- **`adapters/speed_check_read.py`** — one of those reads: its argv (`read_args`, listed in the generated consumer contract), `Meter`, which times its progress lines and ends it, and `outcome`, which reads its log.
- **`drive_profile_store.py`** — the only writer of `~/.config/platterpus/drive_profiles.json`: a never-raising, atomic JSON store for the drive-profile ledger, mirroring `config.py`'s load/save discipline.
- **`drive_setup_stamp.py`** — pure: what a drive's measurements were taken with (`SetupStamp`: the Platterpus version, the ripper's `-V` banner, the ripping container's ID, the drive's firmware, the kernel release from `os.uname`), validated at the boundary (`validate_stamp`), and whether a profile is current or stale against what is installed now (`compare_stamps`: a field is compared only when both sides know it; a profile with measurements and no stamp is stale). TASKS R310, the owner's word of 2026-12-05 that every change makes a new drive setup and review.
- **`drive_review.py`** — pure: the drive review a re-check after a change saves with the profile (`build_review`: each part re-measured, its outcome same, changed, new or not measured; a different offset is shown beside the saved one, never replacing it; whether the tray is locked is not compared, being only how it was at that moment, while whether the drive *can* lock it is, TASKS R391), its validated stored form, and the rip report's `settings.drive_setup` block (`report_block`). TASKS R310.
- **`sibling_names.py`** — every file name Platterpus builds by adding an ending to a name cyanrip chose (the refix and transcode temporaries, the EAC-compatible log, the JSON report, the addendum, the securing-pass and verified-read logs), as constants and helpers every writer calls, and the margins derived from them that `adapters/cyanrip_name_lengths.py` subtracts from 255 so no sibling can fail with `ENAMETOOLONG` (TASKS R88). Pure.
- **`ripper_path_names.py`** — every folder and file name cyanrip makes from a `-D`/`-F` scheme and our tags, by its own rules (`cyanrip@9559c6fd:src/naming.c`): spaces at the ends of a tag and of a name go, look-alikes stand in for what a name cannot hold, and from `.28` a name that is only dots, a Windows device name and a name over 255 bytes are changed (the cut takes the end of the longest tag, at a character boundary, never the track number or the scheme's own text). The one renderer behind the overwrite guard's folder, the before-Start length check and `naming.render_scheme`; `cuts_long_names` says from the version banner whether a ripper cuts. Held to the fork's C code by `tests/fixtures/ripper_path_names.json` (TASKS R88). Pure.
- **`atomic_write.py`** — durable atomic file writes (temp → fsync → replace → fsync-dir), the one shared implementation behind every small state file (`config.py`, `drive_profile_store.py`, `rip_report.py`) so "crash-safe" also means "power-loss-safe".
- **`build_info.py`** — build + runtime environment facts (build fingerprint, platform) for the JSON report's `environment` block; tiny and Qt-free so `rip_report` can import it without PySide6.
- **`rip_compare.py`** — compares two `.platterpus.json` reports of the same disc ("you've ripped this before"): which tracks are byte-identical, which differ, and which rip is the better master. Pure; powers the post-rip banner and the CLI. The prior-report scan covers the output root plus any extra roots (the auto-move library folder).
- **`adapters/cache_probe_folder.py`** — a fresh folder under the app's data folder for the cache probe to run in, because `cd-paranoia -A` writes `cdparanoia.log` wherever it starts (TASKS R97: a Full acceptance run left 325 KB of it in the owner's home folder). Reads the log back bounded head and tail, then removes the folder; a folder that cannot be made means the probe does not run.
- **`adapters/cache_probe.py`** — the `cd-paranoia -A` cache-defeat probe (KDD-29): builds the argv, runs it off the GUI thread with a generous timeout (the analysis takes minutes, not seconds), and parses the verdict into a measured `Yes`/`No` — or leaves it honestly `(unknown)` when inconclusive.
- **`library_move.py`** — moves a finished rip's album folder into the user's library folder (Settings "Move finished rips to"; the caller gates it on post-rip settlement). Pure, never raises, returns a `MoveResult`; never overwrites (collisions get a "(N)" sibling) and refuses self-nesting/workspace-root moves.
- **`safe_move.py`** (2026-12-28, TASKS R517) — moves a file or a folder so that one whole copy exists at every moment: a rename on one disk; between two, a copy in a hidden folder beside the place, read back from the disk and compared, named in one step, and only then the original deleted, file by file, sparing any that is new or changed since. A failure is a `MoveFailed`, whose text is a sentence for a person. Every move that can cross disks goes through it (`tests/test_safe_move.py` refuses `shutil.move`). No Qt.
- **`cli_compare.py`** — terminal glue for `--compare` / `--assemble-best-of`; printing + exit codes only, all logic (and tests) in `rip_compare`.
- **`drive_media.py`** — optical-media presence polling (disc inserted/removed) so a freshly-inserted disc is picked up automatically after an eject/cancel; decision logic split from the probe so it's testable without a drive. An "unavailable" reading is bridged, never remembered as a state (2026-09-28: it had swallowed an insertion on the rig).
- **`tray_reading.py`** (2026-12-27, TASKS R428) — asks the drive about its tray on a daemon thread, one question per drive at a time (`TrayReader`): the open and the ioctl of `drive_media.probe_disc_status` wait inside Linux, with no time limit, while it recovers a failed link or another program's drive command runs, so the window never makes them itself. A second asker joins the question that is out; an answer slower than a second is logged with its time. `once_closed` makes a drive-freeing thread wait, bounded, until our own question has let go. Pure; the window's half is `ui/main_window_tray_poll.py`.
- **`drive_presence.py`** — is the drive still there? One question to the kernel (`read_presence`: the device node, `/sys/block/<name>`, and its `device/state`), answered present, gone or not determined, never by opening the drive, so a busy drive is never read as a gone one; `identify` gives a listed drive its drive-profile key, and `take_look` does both for one moment, on the caller's thread. Used by the window (TASKS R418) and a script run (R419). Qt-free, never raises.
- **`folder_watch.py`** (2026-12-26, TASKS R436) — what became of a folder while something was written into it. `FolderWatch` holds it open and asks the kernel: PRESENT, MOVED (and to where: the name is believed only if it leads back to the same folder), DELETED, GONE, or NOT_DETERMINED, which is never read as a departure. A rip holds its output folder for as long as cyanrip runs in it (`workers/rip_worker.py`), a test run its own folders. `left_sentence` is what a person is told.
- **`drive_watch.py`** — the state machine over those looks: a drive seen here and then gone for ten seconds is LOST (the kernel's own spin-up allowance), and it comes BACK, MOVED to another device name (same drive-profile key, never a lookalike that was there all along) or REPLACED by another drive. Pure; the clock is injected. The visible half is `ui/main_window_drive_gone.py`.
- **`disc_probe_retry.py`** — when a disc read (`cyanrip -I`) fails: the bounded automatic retry (`DiscReadRetries`, two retries per request, four seconds apart, waiting for a drive-freeing kill to finish), the named precondition check asked both when a retry is scheduled and when it fires (`retry_blocker` says *which* condition refused), and the panel's texts, so a failure always ends with a retry under way or an action to take. Pure and Qt-free; the window side is `DriveMixin`.
- **`notify.py`** — builds the (title, body) text for the rip-completion desktop notification as a pure function; the sending is one `QSystemTrayIcon.showMessage` call on the GUI side.

### Adapters (`adapters/`)

Every call into an external tool goes through this layer. CLAUDE.md Critical Rule #1 makes adapter layers mandatory for unmaintained deps; we apply the same pattern to `metaflac` for consistency.

- **`rip_backend.py`** — defines `RipBackend`, an abstract base class with the methods the GUI needs (`list_drives()`, `disc_info(drive)`, `rip(...)`, `version()`, plus the optional `analyze_drive()`/`find_offset()` used by the drive-setup wizard — these default to `NotImplementedError` so other backends and test fakes still construct). `rip()` also takes an optional `RipMetadata` (the GUI's track-table snapshot) that metadata-fed backends consume. The returned `RipHandle` carries `log_lines()`, `wait()`, `cancel()`, `returncode`. (The original concrete implementation, for the previous backend, was **removed 2026-06-30** when that backend was dropped — KDD-18, record in §5; the ABC moved to this neutral module so another engine can still be slotted in.)
- **`cyanrip_backend.py`** — `CyanripImpl` (KDD-18), the **sole** ripping backend (the previous backend removed 2026-06-30). Always runs cyanrip offline (`-N`) and feeds it the GUI's `RipMetadata` via `-a`/`-t` (values escaped for FFmpeg's `av_dict_parse_string`); translates the Settings path `%`-templates (`%A`/`%d`/`%t`…) to cyanrip `-D`/`-F` `{…}` schemes (`scheme_from_template`); `disc_info` parses `cyanrip -I -N` via `parsers/cyanrip_info.py`. Drive listing is a backend-independent `/dev/sr*` + sysfs scan.
- **`stop_track_file_args.py`** — cyanrip `.39` rebuilt's `--stop-track-file` (the fork's round 46 lap 3 S4): the flag's words, the path's checks at the argv chokepoint (absolute, since the securing pass and the chase run in temporary folders; in no home folder, by `export_redaction.names_a_home` with this machine's home, since cyanrip copies its argv into the log it signs (TASKS R392); no control characters; at most 4,096 bytes; a bad path raises `RipError`, never dropped), and the build gate (`fork_source.accepts_stop_track_file`). Kept out of `cyanrip_backend.py`, which calls it once.
- **`reread_time_limit_args.py`** — cyanrip's `--reread-time-limit` (the fork's `.28`), sent on the securing pass from round 39 (TASKS R49): the flag's words, its range from the option's own table (1 to INT32_MAX, checked at the argv chokepoint; a bad value raises `RipError`, never dropped), the refusal without `-Z` that cyanrip also makes, and the build gate (`fork_source.accepts_reread_time_limit`). Kept out of `cyanrip_backend.py`, which calls it once.
- **`reread_until_accuraterip_args.py`** — cyanrip's `--reread-until-accuraterip CONF` (the fork's `.31`, their round 39 lap 1 S4), sent as `2` on every pass that reads with `-Z`, the securing pass and an album pass with `-Z` (Archival Exact, the rig sheet's section N; the fork's round 39 lap 3 S15), and on no pass without it (`confidence_for_pass`; round 39, gate G1; our round 38 lap 17 S8 named the value). `--reread-time-limit` does not follow it onto the album pass, whose read time it needs and has not measured: the flag's words, its range from the option's own table (1 to INT32_MAX, `cyanrip@e531a33:src/cyanrip_main.c:3345`, checked at the argv chokepoint; a bad value raises `RipError`, never dropped), the refusal without `-Z` that cyanrip also makes (exit 64), and the build gate (`fork_source.accepts_reread_until_accuraterip`: `.31` only). Its log lines are read by `reread_ar_overrule.py`. TASKS R146.
- **`drive_flags_args.py`** — cyanrip `.37`'s three new long-only options, each sent only to a build whose contract lists it in P1 (`fork_source.accepts_overwrite_existing`: `.36` and `.37`; `accepts_lock_tray` and `accepts_read_c2`: `.37`), our round 44 lap 4 S10. `--overwrite-existing` only on a rip the overwrite guard cleared (the person's or a script's Replace, `RipParameters.overwrite_existing`) and on our own re-read (a ladder retry into the folder its first pass wrote, `overwrite_on_album_pass`; the securing pass; the verified-read chase), so `.37`'s refusal (exit 64) stays the backstop everywhere else; `--lock-tray` on every app rip pass (R223, EAC parity); `--read-c2` never from an app rip (`assert_no_read_c2` at the argv chokepoint), only from the drive scripts' `(read-c2)` placeholder, and never without `--diagnostics` (`read_c2_problem`).
- **`cyanrip_shared_names.py`** — the refusal of a rip that would put two tracks in one file (TASKS R524), as a pattern with no track number does with two tracks of one title. cyanrip warns, writes the second over the first and says the rip is complete. The names come from the same schemes, tags and renderer as `cyanrip_name_lengths.py`'s, and the two callers are the same.
- **`cyanrip_name_lengths.py`** — which names stop a rip before Start (TASKS R88): every folder level, the `<album>.log`/`.cue` and each ticked track's file a rip needs, rendered from the `-D`/`-F` schemes and tags the argv sends and counted in bytes by `ripper_path_names.path_names`. A folder over `NAME_MAX` (255 bytes) is refused only for a ripper that does not cut it (before `.28`, stock, or not known), or when the scheme's own text is too long for any cut; a track or the log is held to 255 less the longest ending we add (`sibling_names`), whatever the ripper. One function, two callers: `TrackTable.validate` before Start and `_build_rip_argv` as the backstop.
- **`accuraterip_offsets.py`** (+ **`accuraterip_offsets_data.py`**) — read-offset lookup by drive vendor/model the way EAC/dBpoweramp do it, against the full bundled AccurateRip `DriveOffsets.bin` list (~4,800 drives, stored in-code as gzip+base64; regenerated by `scripts/update_drive_offsets.py`, which refuses to write unless the BDR-209D=+667 sentinel passes). Layered: user CSV > curated overrides > bundled list. Only ever *suggests* — a human confirms before anything is saved.
- **`accuraterip_offsets_data.py`** — **generated data, never hand-edited**: the bundled AccurateRip `DriveOffsets.bin` table (~4,800 drives) stored in-code as gzip+base64 so it survives AppImage packaging without package-data. Regenerated by `scripts/update_drive_offsets.py`, which refuses to write unless the BDR-209D=+667 sentinel still passes — a data refresh that silently changed our own rig's offset is the one failure a bundled table can hide.
- **`musicbrainz_client.py`** — defines `MusicBrainzClient` ABC with `releases_by_disc_id(disc_id)`, `releases_by_toc(toc)`, `release_by_mbid(mbid)`, `set_user_agent(...)`. v1 implementation `MusicBrainzNgsImpl` wraps `musicbrainzngs`. A `RequestsJsonImpl` is reserved for the day `musicbrainzngs` finally bitrots — it would hit `https://musicbrainz.org/ws/2/...?fmt=json` directly with `requests`.
- **`metaflac.py`** — `MetaflacAdapter` wrapping the `metaflac` CLI. Used by the Unknown Album helper to apply `Track NN` placeholder tags after a `--unknown` rip; `embed_picture()` (replace-then-import, so re-rips don't stack covers) backs the cover-art feature.
- **`cover_art.py`** — backend-independent cover art (2026-06-13). `fetch_front_cover(release_id)` GETs the Cover Art Archive `/front` image (stdlib urllib, injectable fetcher, magic-byte sniff, every failure → `None`); `plan_actions(mode, ripper_fetches_art, release_id)` is the pure gate (no-op when the ripper fetches its own art or the disc was never identified); `apply_cover_art(...)` writes `cover.<ext>` and/or embeds via `MetaflacAdapter.embed_picture`. Closes the gap where cyanrip rips (and, before KDD-18, the previous backend's `--unknown` heals) had no art (they bypass the ripper's own MB/CAA lookup). Honors Critical Rule #5 — the GUI queries, never the ripper. With Settings' *Embedded cover art size* (`Config.cover_art_max_px`, TASKS R210, 2026-12-05) the embedded copy is scaled down by `cover_resize.embed_source`; the saved `cover.<ext>` stays full size and `CoverArtResult.embed_resized` records the resize. `fetch_for_rip` is the request on its own, with its reasons and its record and no file written, for the rip and for a second try after it (`cover_again_job.py`, R427).
- **`cover_retry.py`** — a cover request that failed on the network, asked again (TASKS R425, 2026-12-24): `CoverRetry.fetch` makes the request up to three times, 2 and 8 seconds apart, only for a failure `worth_another_try` says may pass, never for a 404 or another refusal; it obeys `Retry-After` (`retry_after_s`, never raises) within one allowance of 20 seconds for all of a rip's pictures, waits on an event `closeEvent` sets, and keeps what each picture took (`FetchRecord`) for the report's `cover_art.tries`, `failed_tries` and `additional_failed`. An answer to a request made while the disc was read stands in for its first request, or its failures are counted before it (`Early`, from `cover_ahead.py`, R512). Pure of Qt; it runs on the post-rip daemon thread. *New file because* when to ask again is a decision with its own tests, and `cover_art.py` is long already.
- **`cover_ahead.py`** (2026-12-28, TASKS R512) — `CoverAhead`: a rip's front cover, and with *Also save back cover and booklet images* the rest of its pictures, asked for on a daemon thread while the disc is read, one request at a time and with `CoverRetry`'s own rules. Nothing is written: the after-rip step asks as it always did, and `early(url)` answers with what is known. An answer is handed over once; a request under way is waited for, inside the same 30 seconds; what failed on the network is asked for afresh; the first question ends the asking ahead. At most 128 MB is kept. *New file because* what becomes of a request when its rip ends, is cancelled or is closed is one small set of rules with its own tests.
- **`cover_list.py`** (2026-12-28, TASKS R512) — the archive's list of a release's pictures, read (`_manifest_images`, never raises), checked (`image_url_is_ours`) and walked (`each_additional_cover`: which are asked for, in which order, `MAX_EXTRA_IMAGES` at most). Split out of `cover_art.py` when a second caller came, `cover_ahead.py`, so both ask for the same pictures.
- **`cover_again.py`** — asking for a finished rip's cover again (TASKS R427, 2026-12-27): when it may be asked for (`blocker`: only when the archive never answered, for the newest rip, once its own work is over), whether the album's folder still allows it (`look_at_album`: its log and every track the log names are there, and none has a picture), and every sentence said about it. Pure apart from that one read; no Qt.
- **`cover_again_job.py`** — `CoverAgainJob`, the work itself, on the after-rip thread: look at the folder again, ask the archive with `CoverRetry`, put the picture in the tracks (`cover_swap.py`), save `cover.<ext>` where the rip wanted it and none is there, and fetch the back cover and booklet pages that got no answer. `cancel()` ends its waits and kills the command it is in; `outcome` is kept on the job for `closeEvent`; `run` never raises.
- **`cover_swap.py`** — a picture put into every track of an album or into none (TASKS R427): each copy is made in the hidden folder `.platterpus-cover-work` inside the album, compared with its original (the audio's MD5 in the header, the encoded audio byte for byte, the tags, one picture), and only when all are good are they renamed into place by `ctdb/repair_commit.commit`, which puts them back if a rename fails. A track another program changed meanwhile stops it.
- **`cover_preview.py`** — the front cover before the rip (TASKS R350, 2026-12-14): `planned_actions` is the rip's own decision on the cover (`cover_art.plan_actions`, and a file the user chose is always embedded), `plan_sentence` and `caption` the panel's words (where the cover came from, or why there is none, each problem with its `⚠` or `ⓘ`, then what the rip does with it), and `load_from_archive` / `load_from_file` load and decode one on a WORKER thread through the Cover Art Archive adapter at preview size, never raising. Decodes with `QImage`, safe off the GUI thread.
- **`tag_preview.py`** — every tag a rip will write, before it runs (TASKS R351, 2026-12-14): `planned_tags` calls the rip's own `_metadata_args` and `_disc_position` and parses the `-a`/`-t`/`-c` back with `cyanrip_cli`'s unescaping, so it lists nothing the rip would not send and states the rip's refusal when it would refuse; `flac_name` gives cyanrip's upper-cased key FFmpeg's FLAC name (measured with FFmpeg 6.1.1); `RIPPER_ADDS` names the tags cyanrip sets with values only it knows, each read in the fork's source; `unknown_album_tags` is the one function both the unknown-album tagging pass and the preview use; `unknown_album_metadata` fills an unlisted disc's blanks with it before the rip, because the names come from the same values (R430, 2026-12-24); `ripped_files_by_track` maps a rip log's tracks to their FLACs inside the album folder, and `track_of_each_file` turns that round for the tagging pass, saying when a name may stand in for the log. Pure, never raises.
- **`lyrics.py`** (2026-12-16, TASKS R352) — lyrics after a rip, only with Settings' *Lyrics* on (the owner's "off by default, opt in") and a disc MusicBrainz identified: reads each FLAC's own `TITLE`, `ARTIST`, `ALBUM` and length with the metaflac adapter, asks LRCLIB about them in turn (`adapters/lrclib.py`), and writes `LYRICS` and `SYNCEDLYRICS` through `MetaflacAdapter.write_tags` only on an exact match, each value refused at the argv if it holds a NUL or passes 64 KiB. Runs on the post-rip daemon after the cover and before the copies, so every copy takes the words from its FLAC; `LyricsResult.lines()` is the log view's summary and each track not written. `run_guarded` never raises.
- **`cover_resize.py`** — the embedded cover art's size limit (TASKS R210, 2026-12-05): `fit_for_embed` decodes with Qt's `QImage` (already a dependency), scales the longer side down to the limit with smooth filtering, re-encodes JPEG (quality 90) or PNG (keeping transparency), never enlarges and never raises; `embed_source` writes the hidden resized copy the adapter embeds and `discard_embed_source` removes it; `SIZE_CHOICES` is what Settings offers. Runs on the post-rip daemon thread (`QImage` is safe off the GUI thread).
- **`ctdb_client.py`** — `CTDBClient` ABC + `CtdbHttpImpl` for CUETools-DB lookups (`db.cuetools.net/lookup2.php`). Clean-room per Critical Rule #1 and KDD-16; the injectable fetcher keeps the transport swappable and unit-testable. Backs the `ctdb/` verify library. Since 2026-10-26 each `CtdbEntry` keeps its parity URL, `syndrome` words and stride, and the client has `fetch_parity` (a concrete ABC default that says it cannot, so no test fake reaches the network).
- **`flac_rewrite.py`** (2026-11-04, TASKS R43) — the CTDB repair's writer: corrected PCM to FLAC with the host `flac -8` from stdin, then every non-structural metadata block of the original (tags, pictures, cuesheet, application blocks) copied whole with `metaflac --list --data-format=binary` and `--append` (FLAC 1.4.0 or later), and the copy refused unless the new file's blocks equal the original's. `run_bytes` is `tool_run.run_tool`'s binary twin (stdin and stdout as bytes, the same `ToolRun` record). Never raises.
- **`ctdb_parity.py`** (2026-10-26, TASKS R43) — fetches an entry's parity record from its `hasparity` URL: validated to `cuetools.net` over http(s), a `Range` request bounded to the rows asked for (at most 16, CUETools' `maxNpar`), every failure a reason and never a raise. Its layout (rows of 11,760 little-endian syndrome words) was checked against the real record for the reference disc's dominant entry.
- **`ctdb_submit.py`** (2026-12-16, TASKS R43) — the one place a CTDB submission could leave the machine: `CtdbHttpSubmitter.submit` returns before building a byte while `ctdb/submission_gate.SUBMISSION_ALLOWED` is False (pinned by `tests/test_ctdb_submit.py`), then the person's setting; once open it POSTs to `submit2.php` and answers `parity needed` with a second POST, as CUETools does. `parse_submit_answer` reads the server's answer and never raises; the transport is injected, and `tests/conftest.py` replaces the default with one that refuses.
- **`ctdb_metadata.py`** (2026-12-16, TASKS R209) — asks CTDB for a disc's album details only: `lookup2.php` with `version=3`, `ctdb=0`, `fuzzy=0`, `metadata=default` (CUETools' and the EAC plugin's default) and the checksum lookup's `toc=`; a level CTDB does not know is refused before any request. A 404 is CTDB's answer "no album", another 4xx a refusal, a 5xx or no network "not asked", retried once. Never raises; `_default_fetcher` is looked up at call time so `tests/conftest.py` keeps every test off the network.
- **`lrclib.py`** (2026-12-16, TASKS R352) — the adapter for LRCLIB (lrclib.net), the lyrics service the owner approved on 2026-12-12 under the deviation policy: `urllib` only, no account or key, a `User-Agent` naming Platterpus, its version and home page. `ask` sends one track's question and decides the answer (found, not found, not an exact match, instrumental, busy, rejected, unreachable, unreadable) with LRCLIB's own words; `ask_in_turn` asks one track at a time 0.3 s apart, waits out a short `Retry-After` once with jitter and otherwise stops, and stops at the first network failure; `probe` is `--doctor`'s reachability question. Never raises; `_default_fetcher` is looked up at call time so `tests/conftest.py` keeps every test off the network.
- **`lrclib_query.py`** (2026-12-16, TASKS R352) — the pure half of the LRCLIB adapter: `LyricsQuery`, `query_problem` and `build_get_url` (title, artist, album and whole seconds, all four every time, a length outside LRCLIB's 1 to 3600 s refused before any request) and `match_problem`, the owner's exact match: the same three names without regard to letter case, Unicode form or runs of spaces, and a length within LRCLIB's own two seconds. Each fact quotes LRCLIB's documentation, read 2026-12-16.
- **`accuraterip_db.py`** (2026-11-11, TASKS R138, round 39's G2) — `AccurateRipDbClient` ABC + `AccurateRipHttpImpl`: one disc's dBAR file from `http://www.accuraterip.com/accuraterip/a/b/c/dBAR-NNN-id1-id2-cddb.bin` (a, b, c = id1's lowest three hex digits, checked by hand against the live server), with our User-Agent, a timeout, a 1 MiB cap and retries for transient failures. A 404 is `not_in_database`; a page, a reply naming another disc or track count, or a network failure is `failed` with the reason and a `accuraterip.query_failed` diagnostic. The disc ID is validated (`parse_disc_id`) and the track count range-checked (1..99) before any request. The fetcher is injected; the default is looked up at call time so `tests/conftest.py` keeps every test off the network. Never raises.
- **`ripper_log_verify.py`** — runs `cyanrip --verify-log` over a log cyanrip wrote, and classifies the answer tri-state (`verified` / `failed` / `not_determined`). **The point is independence.** Everything else in a Platterpus report is our measurement of our own work; this is the dependency checking its own artifact with its own checksum and its own code — neither the file, nor the checksum, nor the checking code is ours, which is the only configuration in which a pass means anything. The fork established why by finding the case (round 7 lap 10, J3): our `self_check`'s `log_integrity` reported *"the EAC-style log matches its own SHA-256 footer"* on a rip that shipped a cyanrip log cyanrip itself would reject. A closed loop agrees with itself. It reaches the report through the **worker**, not the audit registry, because it spawns a container exec and the registry runs inside `write_report`, which runs in a GUI slot. A rejected *flag* is classified `not_determined`, never `failed` — the `-V` lesson in the other direction: a build that does not know the flag cannot be reporting a bad log.

- **`tool_run.py`** — the shape of *"we ran an external tool; here is everything it told us"*: `ToolRun` carries the **exit code (tri-state)**, the **exact argv as spawned**, and the tool's **complete output with stderr merged**, bounded head-and-tail via `diagnostics.bounded_output`. It exists because the three post-rip adapters each declared their injected command seam as `Callable[[list[str]], int]`, which made it *structurally impossible* for the dependency's own words to reach the result, the report or the user — a report could say "FLAC verify FAILED for 3 file(s)" and could not say what `flac` said about them. Not an oversight at a call site; a missing channel. `started` is a **third** state beside "exit 0" and "non-zero": a missing binary is a problem with the *pass* (blame nothing), a timeout is a problem with *this input* (blame the file), and collapsing them is how a missing `flac` came to be reported as a corrupt FLAC. `run_tool`/`make_runner` are the real runners, and they route every failure through the diagnostics collector so it lands in the log **and** the report JSON in one call; a step that runs several files at once records them itself, in the files' order (`record_failed_run`). Never raises.
- **`flac_verify.py`** — post-rip FLAC integrity check: `verify_flac_files()` runs `flac --test` (decode + stored-MD5 verify) on each output FLAC, returning a `FlacVerifyResult` (never raises; distinguishes "couldn't run" from "a file failed"). Gives the cyanrip path the decode==PCM guarantee the previous backend got for free from `flac --verify`; only runs when `RipBackend.self_verifies_encode()` is False (the GUI gates it). A few files at a time (`at_once.py`), the result and the diagnostics in the files' order.
- **`adapters/at_once.py`** (2026-12-28, TASKS R469) — one step per file, a few files at a time, with the results in the files' order: `run_at_once(work, items, *, limit, stop_after)` on the calling thread and helpers of its own, `files_at_once()` one fewer than the processors this program may use, at most `MOST_AT_ONCE` (4). `transcode.py`, `mp3_replaygain.py`, `flac_verify.py`, `hdcd_detect.py` and `derived_verify.py` use it. The helpers of every step at work share one allowance (`TURNS`, a `HelperTurns`, TASKS R512): a step alone has them all, and two at once do not fill the processors twice over. Daemon threads and not a `concurrent.futures` pool, whose threads Python waits for at exit: closing the window never waits for a copy.
- **`made_ahead.py`** (2026-12-28, TASKS R512) — one big result per file, handed over in the files' order while the next few are made: `with made_ahead(work, items, size=, most=) as results`. For a reader that takes the files one at a time and in order, where `run_at_once` would hold every result at once. `most` bounds the size of all that is begun and not let go (one file is always allowed), a failure is raised at its own file's turn, nothing is made before the first is asked for, and leaving the `with` ends the work and waits for the file in hand. The helpers are `at_once.py`'s, out of the same allowance.
- **`transcode.py`** (shipped 2026-06-26 — the multi-format output feature; KDD-22) — post-rip transcode of the rip's FLAC to the user's chosen format: `transcode_files(paths, *, fmt, mp3_vbr_quality)` re-encodes each FLAC to a sibling **WavPack** (`-c:a wavpack`, lossless, APEv2 text tags → `.wv`), **MP3** (libmp3lame VBR `-q:a N`, N from `mp3_vbr_quality`, default 0 + ID3/APIC cover), or **WAV** (`pcm_s16le -map 0:a`) via ffmpeg; atomic swap-in, **FLAC kept as the master**, returns a `TranscodeResult` (never raises; same split as the FLAC adapters). `SUPPORTED_FORMATS`/`_FORMAT_EXT` are public so the GUI knows which `output_format` needs a transcode (anything but `flac`). **Transcode-always model** (KDD-22): cyanrip — the sole backend since KDD-18's 2026-06-30 amendment; this was "both backends" when it shipped — rips FLAC, then we derive — so MP3 is best-practice VBR (cyanrip's native MP3 is only CBR) and the FLAC master always exists; `RipBackend.native_output_formats()` is kept as a reserved seam, not consumed. Wired into the post-rip daemon thread (`main_window_rip._start_post_rip_processing`, last step) via the `transcode_done` signal. Design + the encoder-arg rationale: `docs/archive/mp3-wav-support-2026-06.md` (archived 2026-08-06 once shipped; the still-open `.wv` embedded-art item is a `TASKS.md` P2 row). Since TASKS R217 and R318 it also makes ALAC, AIFF, Opus, Vorbis and AAC (ffmpeg's own `aac` at a bitrate), each setting refused out of range at the argv (`quality_problem`), and `extension_clash` keeps two formats with one extension (ALAC and AAC, `.m4a`) from overwriting each other's files.
- **`mp3_replaygain.py`** (2026-10-21, TASKS P2 #8, now in `docs/archive/tasks-closed-to-2026-11-16.md`) — ReplayGain for a derived MP3. `transcode_files` drops cyanrip's nine loudness tags at the MP3 encode (`drop_args`) and hands every written MP3 to `apply(mp3s, *, whole_album, binary)`, which measures each with ffmpeg's `ebur128` (true peak), measures the album over all of them joined by the `concat` filter when `whole_album`, and writes `REPLAYGAIN_*` in cyanrip's format by a stream-copy re-mux. No `R128_*` (Opus tags). A failed measurement leaves that MP3 untagged; the outcome (`Mp3ReplayGain`) becomes the report's `transcode.replaygain`. `parse_summary` never raises (property-tested).
- **`id3_lyrics.py`** (2026-12-16, TASKS R352) — gives an MP3 copy its lyrics in ID3's `USLT` frame, the one players read. Measured with ffmpeg 6.1.1: the master's `LYRICS` reaches the MP3 as a `TXXX` frame described "USLT" (ffmpeg's table names the frame; its writer has none and falls back to `TXXX`). `converted_tag` turns that frame into a `USLT` frame (language `XXX`, empty descriptor, ISO-8859-1 or UTF-16 with a byte-order mark) in its place, every other frame byte for byte and the tag's size kept when the frames fit; `give_lyrics_frame` rewrites the file through a `.lyrics.tmp` sibling and `os.replace`, the audio copied unchanged. Only an ID3v2.3 tag with no unsynchronisation or extended header is touched; anything else is left with the reason. Called by `transcode_files` after the ReplayGain retag, whose stream copy would turn a `USLT` frame back. Never raises (property-tested).
- **`hdcd_detect.py`** (TASKS R202) — asks each finished FLAC whether it carries HDCD with ffmpeg's `hdcd` filter in analyse-only mode, the output discarded (`-f null`), and reads the filter's summary line (`HDCD detected: yes, peak_extend: …`); per track and per disc `detected` / `not_detected` / `not_determined`, never decoded into the master (`-H` is never sent). A few files at a time (`at_once.py`); each line keeps the memory address ffmpeg prints in it, which is new at every run and the only thing that differs between two looks at one file. Report `derived_extras.hdcd`. Parser never raises (property-tested).
- **`derived_verify.py`** — post-transcode verification of the *derived* files (KDD-22): WavPack/WAV are proven **bit-identical** to the FLAC master (decode both to PCM and compare); MP3 is lossy so it's only checked as cleanly decodable. A few files at a time (`at_once.py`). Honest per format (Critical Rule #4); never raises.

### CTDB verify library (`ctdb/`)

Clean-room CTDB verify support (KDD-16), kept as a standalone library so the deterministic parts are unit-tested while the two hardware-validation-gated pieces (the `toc=` wire format and the audio CRC) stay isolated behind a single seam. **Wired into the GUI 2026-06-17** (`Config.ctdb_verify_after_rip`, on by default since 0.4.5 → `workers/ctdb_worker.py` off-thread → verdict in `ui/rip_progress.py`). The last gate — `CRC_VALIDATED` — was **flipped to `True` on 2026-07-07** after a `--ctdb-calibrate` run reproduced a stored CTDB CRC at aligned offset 0 on real hardware, so a match now reads **verified** (see `docs/ctdb-crc-algorithm.md` and `crc.CONFIRMED_VECTOR`).

> **CTDB `toc=` wire format — RESOLVED (0.4.5, verified against the live server).** The `toc=` string must list track offsets **relative to the first track (lead-in removed), starting at 0** — NOT the absolute, lead-in-included offsets we'd been sending. The old `150:…` form returned HTTP 404 for every disc (so CTDB *never* returned a match; on some networks it surfaced as "timed out"). `toc.py::toc_string()` now subtracts `LEAD_IN_SECTORS`; the live server returns a real match for the `0:…` form. The response parser was also corrected — the server returns a namespaced document with `crc32`/`hasparity` attributes (we'd read `crc`/`hasParity` on a non-namespaced tag). The audio-CRC (`crc.py`) is now hardware-validated too (`CRC_VALIDATED=True`, 2026-07-07).

- **`toc.py`** — `DiscToc` value object, the `toc=` query string, and the disc-TOC math (MSF/sector helpers, build-from-files via `metaflac` sample counts).
- **`decode.py`** — host `flac`→raw-PCM decode + `metaflac` sample-count probe (best-effort, optional `flac` dependency; degrades to `DecoderUnavailable`). Injectable runners.
- **`crc.py`** — the CTDB audio CRC: bit-exact `zlib.crc32` over the whole-disc PCM with a fixed 5880-frame front / length-dependent back trim, ±5879 offset sweep. ✅ Hardware-validated (`CRC_VALIDATED=True`, KDD-16, 2026-07-07; see `CONFIRMED_VECTOR`). Fails safe (a wrong CRC yields `NO_MATCH`, never a false "verified").
- **`decode_ahead.py`** (2026-12-28, TASKS R512) — one pass over a disc's PCM for `verify.py`, with the next tracks decoded while one is read (`adapters/made_ahead.py`): at most `MOST_PCM_BYTES` (256 MiB) of audio at once, each track's size from the TOC. The bytes, their order and the track a failure names are those of decoding one at a time.
- **`verify.py`** — `verify_rip()` orchestration tying lookup + decode + CRC into a single `CtdbVerifyResult`/`Verdict`; every expected failure is a verdict, not a raise. A rip whose files cover fewer tracks than the disc has is answered `not_whole_disc` before any TOC is built (2026-09-28): the TOC comes from the files, so a partial rip's TOC is a disc that does not exist, and its 404 used to be filed as "not in CTDB".
- **`coverage.py`** — `disc_track_count()`: how many tracks the disc has, from the ripper's own `Rip completed: … N of M tracks` footer first and the disc probe's `Disc tracks:` second, range-checked, `None` when neither says. Also holds the `not_whole_disc` verdict's wire value, spelled once, so the adapter-free `rip_report` can compare against it.
- **`calibrate.py`** — the CRC offset-sweep calibration that pinned the algorithm against a real in-CTDB disc (KDD-16); kept so the vector can be re-derived on new hardware.
- **`diagnose.py`** — the shared engine behind `scripts/ctdb_verify.py` and `platterpus --ctdb-calibrate`: run a CTDB verify (+ optional calibration) over an existing rip folder, no re-rip needed.
- **`sweep.py`** — every CRC a verify compares, from one streamed pass over the disc's PCM (a track at a time, never the whole disc): the whole-disc CTDB CRC and each track's CTDB CRC (CUETools' `TrackCRC`: track 1 loses the front guard band, the last track the back one), each over the offsets asked for. Prefix CRCs plus one GF(2) "append zeros" operator per window, so ~165,000 offset CRCs cost one pass and table lookups (TASKS R43, 2026-10-21).
- **`matching.py`** — compares the sweep with the lookup the way CUETools' `GenerateLog` does: entries the whole disc matches (any offset) vouch for every track; otherwise a track agrees with an entry at that entry's offset (placed by the consensus of its tracks, standing in for the parity-based `FindOffset`) or within ±2939. Tri-state per track: `match` / `differs` / `not_determined`, with the summed confidence and a per-track `outvoted` (TASKS R43).
- **`metadata.py`** (2026-12-16, TASKS R209) — reads CTDB's album-details answer (`<metadata>` elements: source, id, artist, album, year, barcode, relevance, tracks, cover links) into `CtdbMetadata`, each fact cited to CUETools and the server source; a refused value is a note, a refused track title is blanked so later tracks keep their places, an unreadable answer is "not read", never "no album". Never raises (hypothesis).
- **`metadata_checks.py`** (2026-12-16, TASKS R209) — the pure checks each field passes: `clean_text` (no control character, at most 300 characters) and `archive_image_url` (only the Cover Art Archive's own image-link shape, made https), because a link in a plain-HTTP answer is an instruction to fetch.
- **`track_wording.py`** — `per_track_sentence` and `per_track_lines`, the one wording the verdict message, the results pane and `--ctdb-calibrate` share; worded as ours, not as EAC's plugin, except that a located difference uses EAC's own phrase.
- **`gf16.py`** (2026-10-26, TASKS R43; numpy on the owner's word, for the localisation as a whole) — arithmetic in GF(2^16), the field CTDB's parity lives in: the polynomial `0x1100B` with alpha = 2, a published fact read for format only (KDD-16 clean-room). Pure Python; the reference the numpy pass and the decoder are tested against.
- **`syndromes.py`** (2026-10-26, TASKS R43) — OUR 16 Reed-Solomon syndromes per column of the disc's audio, in one streamed numpy pass, shifted to any alignment without another. The only module that imports numpy; `localise.py` imports it only after `deps/registry.py` says numpy is installed.
- **`rs_decode.py`** (2026-10-26, TASKS R43) — Berlekamp-Massey, Chien search and Forney for one column, written from the textbook (CUETools' GPL-2.0-or-later decoder was not copied or paraphrased): where the column differs and by how much, or a reason it cannot say.
- **`verify_parity.py`** (2026-10-26, TASKS R43) — one CTDB entry: fetch its parity, check it against the lookup's `syndrome`, align it with our audio, decode every column, and require the entry's CRC back after correcting the located samples, so a wrong location is "not determined", never a claim.
- **`syndrome_parity.py`** (2026-12-16, TASKS R43) — CUETools' `Syndrome2Parity`, ported step for step with its helpers named (`Parity2Syndrome.cs:22-40,119-189`, `Galois.cs`): one column's parity words from its syndromes, the `parity` sample a submission carries; `parity_to_syndromes` is the definition it inverts. Checked against CUETools' own test vectors; pure Python, never raises but `ValueError` on a bad column.
- **`submission.py`** (2026-12-16, TASKS R43) — a CTDB submission: the fields in CUETools' order and encodings (signed `crc32`, lower-case `trackcrcs`, base64 little-endian `syndrome`) and the multipart body as its upload helper writes it, with a content-derived boundary so one rip builds one body; `check` names every value that breaks the server's contract, range and character set included, and nothing is built with one.
- **`submission_names.py`** (2026-12-16, TASKS R43) — the server's TOCID (equal to the one EAC's plugin printed for the reference disc), the drive's name in the EAC plugin's form from cyanrip's banner, and CUERipper's quality figure. Pure, never raises.
- **`submission_eligibility.py`** (2026-12-16, TASKS R43) — the one rule for what may be sent, read from the rip report: a finished whole disc, every audio track AccurateRip-verified and none rejected, no cdparanoia skip or read error, never after a CTDB repair, no read a database chose (`read_choice.py`), CTDB answered. Each refusal in words; a missing fact refuses. Never raises (hypothesis).
- **`submission_gate.py`** (2026-12-16, TASKS R43) — `SUBMISSION_ALLOWED = False`, the code-level gate, and the sentences every surface gives for it; outside the adapters so the adapter-free report builder reads it. Opens only on the owner's word after R43's acceptance.
- **`submission_record.py`** (2026-12-16, TASKS R43) — the report's `ctdb.submission` (schema v54) from the report's own blocks: eligible and why, built, sent, and the first reason it was not sent (the gate, the setting, the rule). Never raises.
- **`submission_dry_run.py`** (2026-12-16, TASKS R43's acceptance) — builds, for a rip, exactly what a sender would POST, in one decode pass feeding the CRC sweep and the syndromes, confirming each entry the disc matches at its offset, and never sends; the record redacts the user ID and carries the body's and the recovery record's SHA-256 and a fingerprint over what the audio and the drive decide. Never raises.
- **`submission_check.py`** (2026-12-16, TASKS R43) — a dry run against CTDB's stored entry: TOC, CRC, track CRCs, syndrome, the parity sample from CTDB's own syndrome, and the served record byte for byte; all six must be compared to pass, a missing side is not determined.
- **`localise.py`** (2026-10-26, TASKS R43) — the numpy-free orchestration: which entries to decode against (the strongest with parity, at most three), the lazy second pass, the 300 s bound, and numpy asked of `deps/registry.py` first, so a dev install without it reads "not determined: numpy is not installed".
- **`differences.py`** (2026-10-26, TASKS R43) — what the localisation found, as data and as the one per-track wording every surface shows, in EAC's plugin layout: `differs in 16 samples @04:04:68,04:05:17,04:11:32`. Pure and numpy-free. Since 2026-11-04 a located row keeps each correction's XOR `values` beside its `words`, and the localisation keeps each track's whole-PCM CRC-32 (`track_crc32s`), both for the repair.
- **`repair_types.py`** (2026-11-04, TASKS R43, KDD-14 as amended) — the repair's shapes: `SampleFix`, `RepairPlan` / `PlanRefusal`, `RepairedTrack`, and `RepairRecord` (`repaired` / `refused` / `failed`), which the report carries as `ctdb.repair` (schema 44). Pure.
- **`repair_plan.py`** (2026-11-04, TASKS R43) — a localisation into each corrected word's (track, frame, channel) toward the single strongest entry, or a refusal with its sentence: a minority or tied entry, a rip already matching the strongest, an AccurateRip-verified track, a guard band, outside the audio, a pregap or a track not whole sectors, more corrections in a column than npar 8 or 16 carries. Pure, numpy-free, never raises.
- **`repair_apply.py`** (2026-11-04, TASKS R43) — checks a file is still the audio the localisation measured (length and CRC-32), XORs the words, and proves the whole repaired disc against the entry's whole-disc and per-track CRCs at its offset. Pure.
- **`repair_commit.py`** (2026-11-04, TASKS R43) — keeps the original as `<name>.flac.before-ctdb-repair` (hard link, or a compared copy on FAT/exFAT), never over an earlier one, renames the proved file in, and undoes everything on a failure part-way.
- **`repair.py`** (2026-11-04, TASKS R43) — the repair core, in order: plan, unchanged check, apply, encode through `adapters/flac_rewrite.py`, re-decode, prove, commit, with AccurateRip recomputed by `accuraterip_crc.py`. Never raises; blocking, so off the GUI thread. No GUI action or worker yet.
- **`repair_run.py`** (2026-11-04, TASKS R43) — the thin caller: reads the inputs off a `CtdbVerifyResult` and the files' lengths, and returns the result with `repair` set. From 2026-11-05 (TASKS R133) also the two predicates the worker and the window share: `differs_from_strongest` (when to repair at all) and `accuraterip_answers` (AccurateRip's per-track answer from the rip log, `None` when the log and the files cannot be lined up, which refuses the repair).
- **`repair_disc.py`** (2026-12-28, TASKS R468) — the measuring steps the repair and its forecast share, so a forecast cannot promise what the repair refuses: decode one track, put the disc together as it would be, and compute a track's AccurateRip checksums; and `RepairStopped`, a guard's "no".
- **`repair_first.py`** (2026-12-28, TASKS R468, KDD-55) — would a CTDB repair put these tracks right? Asked before they are read again and again. Works the repair out in memory, writes nothing, and says yes only when CTDB's strongest entry comes out exactly and AccurateRip holds each corrected track; `why_not_repair_first` says which rips ask (not Archival Exact). Never raises: no answer means the track is read again.
- **`repair_promise.py`** (2026-12-28, TASKS R468) — the tracks a rip left to that repair which it then did not get (the network dropped, a tool went missing), and what the person is told. Pure and Qt-free.
- **`repair_wording.py`** (2026-11-05, TASKS R133) — what the user is told: a repair (track, samples, entry and submissions, the proof, the fresh CTDB check, AccurateRip v1 and v2 of the repaired audio against the database, matched / not in it / not determined with why, from 2026-11-11 (R138), where the original is kept) or why there was none and what to do, each with its ✓/⚠/ⓘ marker and level. Pure and Qt-free.
- **`repair_accuraterip.py`** (2026-11-11, TASKS R138) — after a REPAIRED commit, the worker's two calls: `lookup_for_repair` reads the disc's AccurateRip ID from the rip's log and asks once (no ID, no client, a cancel or a raising client is a stated reason, never a request), and `with_accuraterip` writes each rewritten track's v1/v2 answer (`accuraterip_db_answer.py`) and the lookup's summary onto the record, which the report carries as `ctdb.repair` (schema 45). Never raises.

### Check an old rip (`old_rip/`)

File → Check an old rip… (TASKS R204, the owner's word of 2026-12-05): AccurateRip and CTDB on FLAC files already on disk, and correcting a wrong read offset into a new folder. Reuses the CTDB verify (`ctdb/verify.verify_rip`, given the TOC and the PCM), the CTDB repair (`ctdb/repair_run`), the AccurateRip adapter and checksums (`adapters/accuraterip_db.py`, `accuraterip_crc.py`) and the FLAC rewrite adapter. numpy is asked of the dependency subsystem before the numpy modules load.

- **`cue.py`** — reads a cue sheet's `FILE`, `TRACK`, `INDEX 01` and `PREGAP` lines into files and tracks; external text, so it never raises (hypothesis property in `tests/test_old_rip_folder.py`).
- **`folder.py`** — the picked folder's input check: `read_folder` is the only I/O (lists the folder, reads cue sheets capped), `plan_folder` is pure and returns the FLACs in disc order with each track's place, or a `FolderProblem` sentence (no FLAC, an unclear order, one FLAC with no cue, a data track, a pregap before track 1).
- **`geometry.py`** — the files' lengths and the plan make the disc: each track's start, the total, the TOC as CTDB and AccurateRip key it, and the segments to decode (an image is split at each track); a file that is not whole CD sectors is refused by name. Pure.
- **`disc_id.py`** — the AccurateRip disc ID (id1, id2, the freedb ID) from a TOC, the ID cyanrip prints; `tests/test_old_rip_folder.py` rebuilds the reference disc's TOC from a committed cyanrip log and requires the ID that log printed.
- **`ar_sweep.py`** — AccurateRip v1 of every track at every offset in ±2939 from one pass, by two running sums (v1 is linear modulo 2³²), plus a third sum that narrows v2 to a band (`v2_may_be`) so a v2-only database answer still finds the offset; anything the band passes is confirmed exactly.
- **`ar_exact.py`** — AccurateRip v1 and v2 of every track at a few chosen offsets, over windows of the whole disc's PCM; equal to `accuraterip_crcs` of the shifted audio (`tests/test_old_rip_ar.py`).
- **`judge.py`** — each track's verdict (verified, shifted, wrong, not in the database, not determined), the disc's, the offset candidates and the offset finding. Pure.
- **`check.py`** — `run_check`: shape and length of every file, one decode feeding the exact checksums and the sweep, the AccurateRip lookup by the computed ID, the CTDB verify, the shifted pass only when nothing matches as the rip stands, then the judgement. Every tool injected (`CheckTools`); never raises; blocking.
- **`wording.py`** — the findings in plain words, one line per track with ✓/⚠/ⓘ and what to do; the window and the saved report share it.
- **`outcome.py`** — a job's outcome (a check, corrected copies, a repair, or why a job could not start) as the report's text; a fix or repair is appended to the check's report.
- **`report_file.py`** — saves the report as `oldripcheck<UTC>.txt` (ASCII letters and digits), atomically, in the folder of files to send, `paths.SEND_DIR` (R270).
- **`shift.py`** — pure: `destination_problem` (copies only into a new folder outside the rip's) and `shifted_file_pcm` (one file of the shifted disc, its edge from the neighbouring file, silence at the disc's ends).
- **`fix_offset.py`** — writes offset-corrected FLAC copies through `adapters/flac_rewrite.FlacRewriter` (every metadata block copied), decodes each back and requires the intended PCM, then requires every track's AccurateRip checksums in the copy to be the ones measured at the offset; removes the new folder on any failure or cancel.
- **`repair_copy.py`** — copies the rip into a new folder and runs `repair_run.repair_verified_rip` on the copies, fed the check's own AccurateRip answers; removes the repair's kept originals from the copy folder, re-asks CTDB, and removes the folder when the repair refuses or fails.

### Dependency self-management subsystem (`deps/`)

Implements brief P0 #11. **All** dependency checks live here. CLAUDE.md Critical Rule #6 forbids ad-hoc `shutil.which()` calls anywhere else.

- **`manager.py`** — `DependencyManager`. Single entry point `check_all()` invoked at app launch and from Tools → Check dependencies. Walks the registry, runs each probe, classifies missing items into tiers (a)/(b)/(c), and drives the appropriate resolver. Returns a `DependencyReport` for UI display.
- **`registry.py`** — declarative list of `DependencySpec` dataclasses. Each spec names: dependency id, human-readable name, probe function (from `checks.py`), minimum version, eligible install tier(s), install command template (e.g. `flatpak install --user -y https://dl.flathub.org/repo/appstream/org.musicbrainz.Picard.flatpakref`; the `flathub` name fails on Bazzite, where that remote is the system's), and a copyable search string for tier (c) fallback. New dependencies are added here, nowhere else.
- **`checks.py`** — probe functions. One per dependency: `check_cyanrip()`, `check_cdparanoia()`, `check_metaflac()`, `check_flac()`, `check_ffmpeg()`, `check_libdiscid()`, `check_picard_flatpak()`, `check_python_pkg(name)`. Each returns a `ProbeResult` (present: bool, version: tuple[int, ...] | None, location: str | None). `check_picard_flatpak` asks the user's Flatpak installation, then the system's (`FLATPAK_INSTALLATIONS`), and names the one it found in `location` (`flatpak (system): org.musicbrainz.Picard`), so a Picard an app store installed for the whole system counts (TASKS R385; it asked `--user` only until 0.7.138).
- **`resolvers.py`** — the three tier building blocks. `AutoInstaller` runs silent installs after one confirmation dialog (pipx, `flatpak install --user`) — reused by the GUI's resolution path. `QueuedInstaller`/`ManualPrompt` are the headless queued/manual resolvers (kept as the tier vocabulary + unit-tested). NB: resolution *routing* now lives in the GUI (`main_window_deps._resolve_missing_unified`), which reuses `AutoInstaller` + the install dialogs directly; the manager's old `resolve_missing` cascade was removed as the unused second implementation (audit #33).
- **`version.py`** — small helper: parse a version string out of CLI output using a named-group regex, compare semver-ish strings against a minimum. Tiny, well-tested.
- **`step_engine.py`** — the shared vocabulary both host step-engines speak: `StepStatus`/`StepResult` (per-step outcome), the injectable `CommandRunner` Protocol + its real `SubprocessRunner`, and the `StepEngine` Protocol one worker drives both arms through. Lives here (not in `host_setup`) so the teardown engine doesn't depend on the setup engine for its core types (KDD-21).
- **`setup_failure_text.py`** — `explain_setup_failure`: maps a failed host-setup step (its id and its raw detail — the last line a command printed, or the step engine's own `command not found` / `timed out` / `exit N`) to a known cause (`pkexec` missing, the password prompt refused, Distrobox or Podman missing, no network, a timeout, a failed build, or unknown) with a plain headline and an action naming the window's retry button. The raw detail is carried unchanged for the setup window's details line. Pure and never raises, because it reads external output (a hypothesis property in `tests/test_setup_failure_text.py`). Added for the UX review of 0.7.127, finding F3: the window led with `command not found: pkexec ([Errno 2] …)`.
- **`host_teardown.py`** — the **teardown arm**, shared by the in-app Uninstaller and `uninstall.sh` (TASKS R190, "include everything in the uninstaller"): **scan** each item of `install_footprint.footprint` (a probe that cannot answer is `unchecked`, never "absent") → **plan** (`uninstall_plan`) → **remove** each item independently (one failure never stops the rest; the logs are kept when anything failed; the image's users are re-checked where the removal happens) → rebuild the menu cache on every path → **re-scan**, so the report names what is still present. Removes everything Platterpus created by default: the `ripping` container (exact NAME match), its image when no other container uses it, only the `~/.local/bin` files Distrobox wrote, shortcuts, AppImages, partial downloads, `~/.cache/platterpus` (the fork's source), Picard with its data, runtime and the flathub user remote when unused, rig folders, older versions' folders, settings, logs and a checkout's `.venv`. The music is never removed: an item that is the music folder, is in it, or holds it stays, and the report says so (`user_locations.would_take_music`, TASKS R445); Distrobox/podman only when the install note (`system_packages_marker`) says we installed them and the user ticks the box. Commands run through `uninstall_runner.UninstallRunner` (a `KillableJob`), so cancel kills the one in flight.
- **`install_footprint.py`** — the ONE list of everything Platterpus creates, in removal order, grouped by the choice that governs it (always / settings / logs / Picard / system packages; never the music, TASKS R445). `tests/test_install_footprint.py` holds it to the writers: it runs AppImage integration and `install-appimage.sh` into a fake home and requires the scan to find every file, compares the other writers' constants, and sweeps every module that names `$HOME`.
- **`container_identity.py`** — the ripping container's identity (its ID, creation time and image) read from rootless podman's own `containers.json`, with no process and no new dependency; the parser never raises (a hypothesis property), and a container it cannot see is *not determined*, never *changed*. The dependency check reads it on its worker thread and carries it on `DependencyReport.ripping_container`, where a drive's setup stamp reads it (TASKS R310).
- **`user_locations.py`** — `Locations` (home, `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, and the Desktop folder read from `user-dirs.dirs`, so a localized one is found without running `xdg-user-dir`), `rips_setting` (the settings' `output_dir`, read with `tomllib` alone), and `would_take_music`, which the uninstaller and the clean-up ask of every path: true for the music folder, anything in it and anything that holds it (TASKS R445). Pure apart from those two small reads.
- **`uninstall_plan.py`** — pure: `Observation` (what one scan found, `unchecked` and `held` kept apart from "absent"), `Choices`, `build_plan`, `preview_lines`, `leftovers` (what the re-scan still finds) and `summary`, the one sentence both routes end on; also `UninstallReport`.
- **`flatpak_footprint.py`** — Picard's part of the uninstall: the app with `--delete-data`, its runtime only when no other user app runs on it, the flathub user remote only when nothing installed still comes from it; each re-checked just before removal. Only the user installation's Picard is removed, and Picard's settings folder is kept when a Picard installed for the whole system uses it too (`held_by_system_picard`, TASKS R385), or when flatpak cannot list the system's apps. Reads `--columns=` listings, never raises.
- **`uninstall_runner.py`** — `UninstallRunner`: every uninstall command through one `killable.KillableJob`, with a bounded wait per command and the argv, exit code and output (head and tail) logged; `cancel()` SIGKILLs the command in flight and refuses later ones.
- **`uninstall_cli.py`** — the command-line uninstaller `uninstall.sh` launches: the same scan, plan and engine as the dialog, `--dry-run`, `--yes`, `--keep-*`, `--remove-system-packages`; prints the plan, the steps, the leftovers and "Not touched: the clone". Standard library plus Platterpus only.
- **`system_packages_marker.py`** — the install note: `host_setup` and `setup-host.sh` record Distrobox/podman when THEY installed it, and the uninstaller offers to remove only what the note names. Reading never raises and errs towards "we installed nothing".
- **`host_setup.py`** — the **bootstrap arm** of this subsystem (KDD-17c): an idempotent step engine (Distrobox → container backend → `ripping` container → flac/metaflac → cyanrip-from-COPR install → host export → the pinned fork built over it and re-exported (`cyanrip_fork`, via `fork_source`) → the optional cd-paranoia cache probe, last) behind an injectable `CommandRunner` (from `step_engine`), so the orchestration is fully unit-testable and supports dry-run. Host-root installs use `pkexec` (graphical polkit — a GUI has no TTY for sudo); in-container installs stay `sudo`. Also home to `cyanrip_on_host()` so presence checks don't scatter (Critical Rule #6).
- **`fork_source.py`** — where the Platterpus fork of cyanrip comes from and how to build it: the pinned commit (`FORK_PIN`), the version and build-tag banner the finished binary must report, and the build recipe the wizard and `--install-ripper` both drive. Also carries `PIN_UNDER_REVIEW` — the pin an *open* handshake round proposes, recorded without being installed, because the deviation policy forbids switching pins while a round is open and the live pin is not a scratchpad — with `PIN_UNDER_REVIEW_IS_PUBLISHED`, whether the fork has published that build yet, flipped with its row in `FORK_RELEASE_SEQ_BY_PIN` (`True` for `.39` since TASKS R389, 2026-12-19). A test asserts `FORK_PIN` is the commit the newest **closed** round verified.
- **`build_notes.py`** — per-dependency *build* qualifiers: which build of a tool is installed, not how new it is. A version number cannot separate our fork from upstream, because the fork tracks upstream's version string byte-for-byte on purpose — so the dependency dialog that reported `cyanrip 0.9.3` / `0 missing` was accurate in every word and wrong in its message.
- **`ripper_wrapper_probe.py`** — answers one question: *which link in the host→container→cyanrip chain fails to exit?* It times four invocations — the host export with stdin attached (the shape observed to hang), the same with stdin closed (the candidate one-character fix), `distrobox-enter -- true` (the wrapper carrying no cyanrip at all), and the in-container binary — then reports the **narrowest** conclusion they support, tri-state. It exists because two consecutive rig mornings produced zero rips without either program's rip path being involved: `cyanrip --version` printed its banner in full and then never returned. The cyanrip fork asked for three shell commands; `CLAUDE.md` forbids handing a procedure back, so the app runs them, reached by the `probe-ripper-wrapper` script verb and a `--doctor` row as a second thin caller of the same function. It is enumerated as a **ripper-capable spawn site** and delegates to `assert_metadata_lookup_disabled` rather than reasoning about `-N` itself.

### Ripper/EAC output parsers (`parsers/`)

Subprocess output parsing per CLAUDE.md (named-group regexes, robust to minor-version drift).

- **`rip_log.py`** — defines the shared `RipLog`/`TrackResult` dataclasses every rip log becomes, whichever ripper wrote it (the cyanrip parser fills them too), and parses the **legacy log format** — the per-rip `.log` of the ripper Platterpus used before cyanrip, still read so a library's older rips stay readable by the report, parity and audit tools: per-track CRCs, AccurateRip match status, AccurateRip confidence, read offset confirmation, total error count.
- **`drive_list.py`** — defines the shared `DriveDescriptor` (vendor, model, firmware, device path) and parses the legacy drive-list output format into a list of them — kept for old paths and test fixtures; cyanrip's drive listing is a backend-independent `/dev/sr*` + sysfs scan.
- **`cd_info.py`** — defines the shared `DiscInfo` (TOC, MusicBrainz disc ID, MB match status, AccurateRip availability) and parses the legacy cd-info output format into one — kept for old paths and test fixtures; cyanrip's disc info is parsed by `cyanrip_info.py`. `DiscInfo` is deliberately backend-neutral — it survived the swap to cyanrip unchanged (KDD-18).
- **`cyanrip_info.py`** — parses the `cyanrip -I` start report into the same `DiscInfo` (Disc tracks / DiscID / CDDB ID / the MusicBrainz URL printed on the line after its label). Labels verified against cyanrip master's `cyanrip_log_start_report`.
- **`cyanrip_cd_text.py`** — the disc's CD-TEXT as cyanrip prints it (the fork's provider contract P2b; `cyanrip@ce0be45:src/cyanrip_log.c:53-88`, `:1241-1244`): the column-0 `CD-TEXT:` header (`present (…)`, `none reported by libcdio (…)`, else `unrecognised`, or no line: `not_present`), the disc's `    key: value` fields under it, and each track block's `  CD-TEXT:`. A second header or a doubled track block is not determined; a value still carrying a control or undecodable character is not kept. Into `DiscInfo.cd_text`. Never raises (TASKS R206, 2026-12-03).
- **`cyanrip_log.py`** — parses cyanrip's per-album `.log` into the shared `RipLog` (KDD-18), so the GUI's fidelity verdict is backend-neutral; `looks_like_cyanrip_log` lets the finish handler sniff which ripper wrote a log. Never raises.
- **`cyanrip_final_tags.py`** — reads what `.42` says of its last step, which adds the tags only the end of a rip knows (TASKS R515): `Final tags:     given to N of M files`, the lines of a file that could not be written again or was left as it was (TASKS R525), and, for a rip that was killed and so has neither, the report's note on what its files lack. Feeds `RipLog.final_tags`, the report's `rip.final_tags` and the issue `album_replaygain_missing`. Never raises.
- **`cyanrip_run_notes.py`** — reads `.37`'s three new column-0 rows: `Output folder:` (each format's folder after `Rip completed:`, S23, into `RipLog.output_folders`; the app still finds its files as before), `Tray lock:` (under `--lock-tray`, held or not held with cyanrip's reason and any sense, lap 5 S5, into `RipLog.tray_lock`) and the naming-scheme warning (S29, its tags into `RipLog.naming_scheme_warnings`). Older builds print none: `not_present` and empty, never a negative. Never raises.
- **`cyanrip_disc_blocks.py`** — reads the two disc-level blocks the fork's `.28` adds, proposed in their round 37 lap 1 before it is built: `Pregap searches:` (each searched track's `Pregap search:` record, ripped or not) and `Names shortened:` (each path component shortened to 255 bytes, with the length it would have had). Recognition patterns for the contract tables; values read with string operations, split from the right on the fixed suffix. Never raises.
- **`cyanrip_echo_guard.py`** — the disc header's guard against rows forged by a value cyanrip echoes with a line break in it (TASKS R86, 2026-11-03). A row printed above the disc `CD-TEXT:` row is not read once that row or a track block is reached; a row printed between that block and `Album:` is read once, and a second copy makes it not determined. `cyanrip_log`'s rule tables name which rows each guard holds; the state, the print-order argument and the counted warning live here. Never raises.
- **`cyanrip_unclaimed.py`** — the parse loop's tally of column-0 lines no line rule, section header or written-down ignore claimed (TASKS R405, KDD-53): a full count and a bounded head-and-tail sample, each line bounded and screened, carried on `RipLog.unrecognised_lines` / `unrecognised_lines_total`. Platterpus's own auto-fix addendum is not counted: its `[Platterpus auto-fix addendum]` line ends the tally, and a rule line directly before it is held back until the next line shows it is ours. Indented lines are not counted: 24,332 of them in 185 shapes went unread across the 163 cyanrip logs in the repository on 2026-12-21, nearly all the tag echo, so counting them would flag every rip. Pure; never raises.
- **`metaflac_tags.py`** (2026-12-14, TASKS R351) — reads `metaflac --export-tags-to=-`: every comment in file order with duplicates kept (`MetaflacAdapter.read_tags` folds them into a dict), a line with no `NAME=` joined to the value above it, at most `MAX_TAGS`. Used by `MetaflacAdapter.export_tags` for the tag view. Also `parse_stream_seconds`, a FLAC's length from `--show-sample-rate --show-total-samples` (`MetaflacAdapter.stream_seconds`), which the lyrics lookup asks by (TASKS R352). Never raises (property-tested).
- **`lrclib_reply.py`** (2026-12-16, TASKS R352) — reads LRCLIB's `/api/get` answer as its documentation shapes it: `parse_record` gives the record's id, names, length (a finite number or none), `instrumental` and both lyrics values, each screened (line endings to `\n`, control characters removed, a value over 64 KiB dropped whole, not cut); `parse_error` gives LRCLIB's own `name` and `message`, or a plain-text rejection's first line. Never raises (property-tested on bytes and on JSON of any shape).
- **`cyanrip_preemphasis.py`** — reads the per-track `Preemphasis:` row of a cyanrip log with string operations, not a regex (2026-10-28, on the owner's instruction, after the regex timing test failed a CI leg on noise), giving exactly what the regex it replaced gave; `cyanrip_log` recognises the row with the label pattern here and reads it with the function. Never raises.
- **`accuraterip_dbar.py`** (2026-11-11, TASKS R138) — reads an AccurateRip dBAR file: a sequence of responses, each a 13-byte header (track count, id1, id2, CDDB id, little-endian) and 9 bytes per track (confidence, CRC, frame-450 CRC). Stops at the first response it cannot read whole and says why, counting the bytes it did not read; an HTML page, empty bytes or a zero track count read as nothing, with the reason. Never raises (property-tested).
- **`eac_log.py`** — parses an Exact Audio Copy rip log's per-track Copy CRCs (`looks_like_eac_log` / `parse_eac_copy_crcs`), the bit-perfect baseline `parity.py` measures rips against. `eac_log_producer` says which program's EAC-layout log a text is (EAC's or our own export), and `eac_log_producer_line` returns the line it read that from, so a caller quotes the deciding line. BOM-tolerant; never raises.

### UI (`ui/`)

PySide6 widgets and dialogs. Each module is one screen or one widget; nothing here knows about subprocess details — that's the workers and adapters.

- **`main_window.py`** — `MainWindow(QMainWindow, …)` with the twenty mixins `docs/architecture.md` §3.6 lists (its class line here named six until 2026-12-21; the class statement in this file is the authority), the **assembler** (the original split landed it at ~460 lines and it has grown back as wiring for new features accreted — still well under the 1707-line god-object it replaced). Central widget is a vertical stack of: `DrivePicker`, `DiscInfoPanel`, `TrackTable`, `RipControls`, `RipProgress`. Owns construction, menus, signal wiring, the MusicBrainz slots, and Settings. Cohesive concern-groups are factored into the mixins it inherits (KDD-19) so this file stays focused on wiring; the mixins' methods run with `self` being the window.
- **`failure_text.py`** — the single place that writes *"and here is where to look next."* An audit (2026-08-04) found ~20 modal failure reports saying *"see the log"* and **naming no path**, plus two that named a typed-out `~/.local/share/…/log.txt` literal — wrong under any relocated `XDG_DATA_HOME`, and a path the user does not have is *worse* than no path, because they conclude the log is missing. **The two that tried hardest were the two that got it wrong.** The failure was not twenty forgetful authors; it was that there was nothing to call. `LOG_POINTER` / `BUG_REPORT_POINTER` / `RIP_REPORT_POINTER` are built from `paths.LOG_PATH`, and `tests/test_failure_surfaces.py` sweeps the tree for anyone who writes their own — with a floor on the examined count, because a sweep that finds nothing because it looked nowhere is decoration.
- **`external_open.py`** — hands a path to the desktop and says so when the desktop refuses. `QDesktopServices.openUrl` **returns a bool** and that bool is the only warning you get; it is False when nothing on the system claims the URL. Centralised so no call site silently ignores it.
- **`message_boxes.py`** — `information` / `warning` / `critical` / `question`, the only way the product shows a stock message box (2026-09-28). Qt's static helpers (`QMessageBox.warning(...)` and friends) build their box with the default `AutoText` and give the caller no way to change it, so Qt guesses whether the text is HTML and, when a first line looks like a tag, renders it as markup and silently drops what it cannot render. Harmless for our own sentences; not for the boxes that carry what a dependency said (the dependency summary's versions, build tags and install errors, the update box's version, the drive's own vendor and model). Each function takes the static helper's arguments in its order and returns the same `StandardButton` (measured against the real statics: every button, Esc and window close), and pins `PlainText` in `build`, the construction on its own so a test can read the format without opening a modal. `tests/test_message_boxes_are_plaintext.py` refuses a static helper anywhere else in the package.
- **`window_modality.py`** — `run_window_modal(dialog)`, the one way a question is shown until it is answered (TASKS R348, the owner's window rule of 2026-12-12): window-modal, so it holds the window that asked and nothing else, where a bare `exec()` made it application-modal and froze every window of ours. A dialog with no parent stays application-modal, as Qt makes it. The four stock boxes reach it through `message_boxes._run_modal`; `tests/test_window_map.py` refuses a bare `exec()` anywhere else in `ui/`.
- **`main_window_shared.py`** — the typing seam `MainWindow` and its mixins share (`MainWindowShared`), so mypy's strict gate can type mixin `self` attributes without runtime cost (see `docs/architecture.md` §3.6).
- **`main_window_helpers.py`** — pure free functions with no Qt/widget dependence: `known_album_folders` and `free_album_folder_templates` (the folder a rip would land in, and the next free one beside it), `friendly_disc_scan_error` (map known scan failures to plain language), `fidelity_summary` (one-line rip-quality verdict). Trivially unit-testable; `main_window` re-exports them under their old `_`-prefixed names for the test-facing API.
- **`main_window_update.py`** — `UpdateMixin`: Help → Check for updates… and the download/verify/install/restart UI (KDD-17b), plus the cyanrip update check and build install. GUI orchestration only; the work is in `update_install.py` + `workers/update_worker.py`.
- **`main_window_rip.py`** — `RipMixin`: the rip lifecycle (validate → start worker, cancel → force-stop escalation, eject, the finish handler with fidelity verdict + auto-heal + auto-eject), the unknown-album flow, post-rip tagging, and the backend-independent cover-art fetch. The largest concern; mixin docstring states the `self.` attributes it expects `MainWindow.__init__` to have set.
- **`main_window_provision.py`** — `ProvisioningMixin`: first-run offers, AppImage menu self-integration (`_maybe_offer_appimage_integration` / `_on_add_app_shortcut`), the host-setup wizard entry points, and the in-app uninstaller. GUI-facing complement to `deps/host_setup.py` + `deps/host_teardown.py` + `appimage_integration.py`; heavy deps lazy-imported inside methods.
- **`main_window_picker.py`** — `ReleasePickerMixin`: the MusicBrainz release picker `_on_mb_releases` asks for when a lookup returns more than one release. It waits, through `hold_for_user.hold_until_free`, until the main window is the one in use (TASKS R96: on 0.7.114 it opened over Setup & Updates), then opens if the disc is the same, no release has been chosen, no picker is open and no rip is running; `_mb_picker_held_for` keeps it to one held picker per disc. Also closes a picker a newer scan supersedes, and since 2026-12-21 (R400) an open unknown-album offer the same way. Added 2026-10-29. Since 2026-12-03 it also owns `open_unknown_album_dialog`, which carries the disc's CD-TEXT offer (R206).
- **`main_window_find_release.py`** — `FindReleaseMixin`: Rip → *Find the release by hand…* (also in the album menu). Opens `FindReleaseDialog` only once the disc has been read (its disc ID and TOC), loads the chosen release through `MainWindow._on_mb_release_detail` exactly as a disc-ID match (unknown mode cleared, the disc marked answered), only if the same disc is on screen; a late lookup detail does not replace the hand pick (`_release_pick_overrules`). `_release_found_by_now` gives the report's `disc.release_found_by` (v50), read at Start. Added 2026-12-05 (TASKS R207).
- **`main_window_disc_text.py`** (2026-12-29, TASKS R532) — `DiscTextMixin`, which `ReleasePickerMixin` builds on: `_start_disc_worker` runs one read of the disc on its thread, for a scan and for the one other read there is; `_read_all_disc_text_first` makes that read, of every track's text, when MusicBrainz has no release and the scan left text out; `_text_look_ended` takes its end, whichever it was, and makes the no-match offer with what is known. The look belongs to the scan before it: it keeps that scan's facts, asks MusicBrainz nothing and writes no row. `_check_it_is_the_same_disc` reads the disc the short way after a look that failed; `_hand_the_drive_back` tells Set up drive that the drive is free; `_add_titles_to_an_accepted_offer` fills in what was read after the offer had been accepted from the menu; and `_stop_text_look` ends the look when a release found by hand has answered the disc.
- **`main_window_disc_facts.py`** — `DiscFactsMixin`, which `ReleasePickerMixin` builds on: `_on_disc_info_ready` hands it each probe's `DiscInfo` keyed on the scan; `_cd_text_offer` answers the disc's CD-TEXT (`cd_text_offer.py`) only when MusicBrainz was asked and found no release for this scan, none is loaded, and the facts are this scan's (Critical rule 5; a failed lookup offers none); `_apply_cd_text_offer` fills the track list for an accepted dialog with its box ticked, and keeps what was typed (`TrackTable.fill_keeping_typed`); `_disc_mcn_for` answers the disc's MCN for the release picker only when the facts' MusicBrainz disc ID is the picker's (R208); `_mb_submit_url` answers the disc's MusicBrainz submit address under the CD-TEXT offer's conditions, once it passes `parsers.cd_info.submittable_url` (R211, 2026-12-05). Added 2026-12-03 (TASKS R206).
- **`main_window_ctdb_metadata.py`** (2026-12-16, TASKS R209) — `CtdbMetadataMixin`, under `ReleasePickerMixin` and on `DiscFactsMixin`: `_ask_ctdb_for_album` asks CTDB once per scan, with the TOC read from the MusicBrainz address the probe printed, on a daemon thread, called only where MusicBrainz said "no release" or the Cover Art Archive said "no cover" (Critical rule 5); `_ctdb_album_state` gives the unknown-album offer its CTDB line and albums under the CD-TEXT offer's conditions, and a late answer reaches the open offer; `_apply_ctdb_album` fills the track list for an accepted offer with CTDB's box ticked.
- **`main_window_ctdb_cover.py`** (2026-12-16, TASKS R209) — `CtdbCoverMixin`: when cover art is on, no file is chosen, and no release is chosen or the archive has no cover for the one chosen, the panel's cover line names CTDB's cover and *Use CTDB's cover* appears; pressing it fetches the image through `cover_art.fetch_archive_image` on a daemon thread, saves it to a private temporary folder and makes it the disc's chosen cover file, which the rip embeds as it would the person's own.
- **`hold_for_user.py`** — `busy_reason` and `hold_until_free`: a dialog that *can hold* (nothing waits on its answer) opens only when no modal dialog is open and no other window of ours is active, the script console excepted; it asks again every `RETRY_MS` and asks the caller whether it is still wanted before each try. A dialog that *must show now* does not use it. Added 2026-10-29 for TASKS R96.
- **`main_window_drive.py`** — `DriveMixin`: the drive-setup wizard entry, read-offset auto-apply-by-drive-model / hand-entered override (`_set_read_offset_override`, the single write path, which saves the offset into the SELECTED drive's profile since 2026-11-12; `_selected_drive_offset` answers which offset the next rip uses, through `offset_config.offset_for_drive`), the drive-access (permission/no-device) diagnostics, and reading the disc without a click (the media poll, and the bounded retry of a failed read, policy in `disc_probe_retry.py`).
- **`main_window_rip_on_insert.py`** — `RipOnInsertMixin` (TASKS R214, 2026-12-05): the media watcher's insertion arms it (`_arm_rip_on_insert`, keyed on the disc read), the applied MusicBrainz release starts a 10 s countdown (`_maybe_start_rip_on_insert`) shown as a PlainText `ⓘ` status-bar line with a 44 px **Cancel automatic rip**, each tick re-checks the pure `auto_start_refusal` (setting on, this inserted disc still on screen, a release and not unknown, no rip, no test run, Start available), and at zero it presses Start (`RipControls.press_start`). No thread and no poll of its own; `closeEvent` cancels a pending countdown. Off by default (`Config.rip_on_insert`).
- **`main_window_unfinished_tests.py`** — `UnfinishedTestsMixin`: at a start that a person made, a daemon thread waits for the check of the tools, packs what `unfinished_tests` finds, and a note in the status area then says that the file is there, with a button that opens the folder.
- **`main_window_run_tests.py`** — `RunTestsMixin`: opens Tools → Run tests… (one at a time, deleted when it closes), starts the chosen test through `run_acceptance_session` (the same session folder, sleep lock, settings restore and bundle), opens a chosen script in the console, and estimates a choice against this window's disc and drive. Asks GitHub as the screen opens whether a newer Platterpus is out, with Check for updates' own worker, and the screen says so above Run (TASKS R165).
- **`main_window_drive_report.py`** — `DriveReportMixin`: Help → Report a problem → *Report this drive* copies the drive report (`drive_report.py`) to the clipboard and says where it can be pasted; nothing is sent (TASKS R137 part 3).
- **`main_window_cache_check.py`** — `CacheCheckMixin`: the window's half of the automatic cache check (TASKS R53). It tells an open *Set up drive* that a disc has been read (so a check waiting for a CD starts), says whether something already reads the drive, and at rip start on a drive with no verdict shows a dismissible status-bar note; it never blocks a rip and never starts the probe itself. It also holds a disc read back while that window's check reads the same drive, and reads the disc when the check lets go or the window closes (TASKS R245).
- **`main_window_drive_review.py`** — `DriveReviewMixin`: the window's half of the drive review (TASKS R310). It compares the selected drive's stamp with what is installed now (`current_setup_stamp`, from values already in memory), says once in a status-area note and the log when it is stale, opens *Set up drive* by itself as a drive review when an audio CD has been read and nothing else reads the drive (never during a rip or a test run; once per start; *Later* or closing it postpones to the next start), keeps the saved offset over a different one found, saves the review and the new stamp, and gives the rip report its `settings.drive_setup` at Start.
- **`main_window_stop_track.py`** — `StopTrackMixin`: *Stop this track* beside Cancel (TASKS R49). Follows each rip's worker (`stop_track_ready`, `current_track`, `track_stopped_on_request`), enables the button only on a pass handed the stop file, writes the request on a daemon thread through `StopTrackWriter` (a queued signal back), and says what cyanrip did in its own words with ⓘ in the live log, the status bar and to a screen reader, and on the track's row (`ⓘ Stopped on request`).
- **`main_window_kernel_link.py`** — `KernelLinkMixin`: after every rip, starts `kernel_link.check_rip_window` for that rip's window on a post-rip daemon (`_launch_post_rip_daemon`, so the answer carries the rip's generation and lands in its own album), then writes the answer into that album's report and EAC-layout log through the same path CTDB's answer takes, and logs a link error at WARNING. A measurement that feeds no verification gate (TASKS R254).
- **`main_window_disc_return.py`** — `DiscReturnMixin`: a disc that leaves the drive and comes back keeps the release the user chose. Before a believed removal clears the view, or before a `drive_media.RETURNED` disc (an empty tray shorter than `REMOVAL_CONFIRM_S`: the drive flickering) is re-read, the disc's state is parked (`ParkedDisc`: release, chosen marker, cover, the track table as typed); when the next read finds the same MusicBrainz disc ID it is restored and no lookup runs, and a different disc is cleared. A Rescan or a drive change drops it. For a disc with no release the rows themselves are kept, since they are what the person typed or accepted (2026-12-30): `_show_numbered_rows` writes the numbered blank rows once for each scan, and `_no_release_is_known` passes over a second answer from MusicBrainz. Added 2026-10-26 for run A on 0.7.112.
- **`main_window_tray_poll.py`** (2026-12-27, TASKS R428) — `TrayPollMixin`: the media poll in its two halves, the question every 2.5 s and, when the answer lands, every condition read again (a rip, a disc read, another drive, a freeing, or a read that taught the watcher better meanwhile), then the insertion, the return or the removal it means. It was part of `main_window_drive.py`.
- **`main_window_drive_gone.py`** — `DriveGoneMixin` (TASKS R418): a tray poll that cannot read the drive starts a look for it on a daemon thread; the queued answer puts "⚠ … is not answering" on the Drive row and the list entry, or selects the drive again where it came back and re-reads its disc, keeping the chosen release and the edits when the disc ID is the same (`main_window_disc_return`). Nothing is done while a rip, a scan or a scripted ripper command uses the drive. The decisions are in `drive_watch.py`.
- **`main_window_deps.py`** — `DependencyMixin`: the GUI side of the dependency subsystem — probes via the injected `DependencyManager`'s `check_all` (off-thread), routes any missing deps through `_resolve_missing_unified` (setup wizard / live-progress `PendingInstallsDialog` / manual dialog), shows the summary, and offers to install any optional dependency that is missing, through the same unified dialog (`_offer_optional_install`). All detection logic stays in `deps/` (Critical Rule #6); resolution routing is UI-coupled and lives here (the manager's unused `resolve_missing` cascade was removed — audit #33).
- **`dependency_check_status.py`** — every sentence the dependency check shows a person, as pure functions: the running message (with the overall deadline), "already running" for a second click, the outcome that replaces it, the wait-for-another-dialog and gave-up lines, the overdue backstop, and `dependency_summary_line` — the one verdict both the status bar and About's Setup section show, so the two cannot describe one report two ways. Written for the 2026-09-28 report that *Check dependencies* "seems to freeze, not respond, or give no error": the check never blocked the window, but every one of those states was a sentence nobody showed. It never says "all present" about a check that stopped part-way; `deps.manager.describe_unchecked` is its one wording of that.
- **`accessibility.py`** — the one shared `announce()` helper behind every focus-safe screen-reader announcement (UX gap #4): feature-detects Qt's `QAccessibleAnnouncementEvent` (the desktop `aria-live`), never raises, never moves focus. Callers throttle themselves (announce state *changes*, not repaints) — see `docs/architecture.md` §3.8.
- **`drive_picker.py`** — `DrivePicker(QWidget)`. Combo box over drives discovered via `RipBackend.list_drives()`. Emits `drive_changed(device_path)`.
- **`disc_info_panel.py`** — read-only panel. Updates when a drive is selected or a disc is detected. Shows TOC, MB match status, AccurateRip availability. A right-click on it (or the Menu key on a value) opens the album's menu, built by `album_menu.py` from the per-album `QAction`s the window hands over with `set_album_actions`.
- **`album_menu.py`** — builds and shows the disc panel's right-click menu (2026-09-27): *Copy* / *Select All* for the value under the pointer — replacing a selectable `QLabel`'s own menu, which Qt gives no way to extend — then the album's actions, which are the window's own `QAction` objects, so each has one slot and one enabled state wherever it appears. Shown with `popup()`, never `exec()`, so no nested event loop runs inside a slot. First action: *Set cover art from file…*, moved there from Tools.
- **`release_picker.py`** — `ReleasePickerDialog(QDialog)`. Shown only when `MusicBrainzClient` returns >1 candidate for the inserted disc. List of releases with year, label, country, track count. Returns the chosen MBID. **This is the v1 substitute for the ripper's own TTY prompt** — Critical Rule #5.
- **`track_table.py`** — `TrackTable(QTableView)` with a custom `QAbstractTableModel`. Editable per-track tags + album-level fields above the table. Validates before allowing the rip to start. **The window's only track list** since R179 (UX review of 0.7.127, M2): after a rip it gains a **Verified** column and three detail columns hidden by default (AccurateRip v1, v2, EAC CRC; a right-click on the headings shows them), and its Status column takes the rip's per-track verdict, all rendered by `track_results.py` and handed over by `RipProgress.track_results_changed`.
- **`track_results.py`** — every cell the track list shows about a ripped track: the Status cell (never a clean word over a track AccurateRip contradicts; a clean copy reads `✓ Done`, the ripper's word in the tooltip), the Verified cell (AccurateRip's answer, CTDB's where AccurateRip has none, a confirmed CTDB repair named), and the detail columns' AccurateRip and EAC CRC cells (moved unchanged from `rip_progress.py`, whose results table they rendered). Qt-free; never raises.
- **`rip_controls.py`** — the Start, Cancel, Force stop and *Stop this track* buttons, and the Rip menu's *Start rip*, bound to the Start button rather than built twice (`bind_start_action`). On Start, assembles rip parameters (drive, MBID, output dir from config, template, edited tags) and emits `rip_requested(params)`; Cancel emits `cancel_requested`, and *Stop this track* `stop_track_requested`, enabled only while a rip reads a track on a build that takes the option (TASKS R49).
- **`rip_progress.py`** — a fixed header (the ONE progress bar, labelled "Track 5 of 14 — 31% of the rip"; the status line; the verdict banner; the reconciled verdict line from `reconciled_verdict.py`), two tabs (Details, the default even during a rip, and the live cyanrip stdout), and the **View log** / **View report** / **View cue** / **Open rip folder** buttons; the log and report open in the in-app read-only viewer (`dialogs/file_viewer.py`), never the desktop's Open-With chooser. Its per-track results table was retired in R179: it renders the track list's cells (`track_results.py`) and emits them. Its minimum height is the header's height-for-width, so a long verdict takes room from the track list instead of drawing over the tabs.
- **`plain_text.py`** — `plain_tooltip(text)` and `plain_progress_dialog(...)`: the two Qt surfaces with no text format to state (a tooltip, a `QProgressDialog`'s own label) made to show outside text as written, never as markup (peer review 2.6, 2026-10-26). Swept by `tests/test_tooltips_and_progress_labels_are_plaintext.py`.
- **`post_rip_record.py`** — `PostRipRecord`, a plain dataclass (no Qt) holding everything one finished album's rip report is built from, keyed by the rip generation that produced it. Every one of those facts used to be a `_last_*` attribute on `MainWindow`, whose lifetime is *the current rip* — so each moved out from under its readers the moment the next rip started. That one shape produced three measured defects in two days: a report describing a configuration its rip never ran under, a post-rip chain abandoned so that no derived file was written at all, and a chain that succeeded and had every result discarded 655 ms later. A record is opened at Start (freezing what the rip was *asked* to do), filled in at finish (what it *did*), and stays addressable after the next rip begins — which is what lets a late CTDB, FLAC-integrity, derived-verify, transcode or checksum result be written into the report of the album it actually describes. Session-level facts (`environment`, the dependency report, the log buffer) deliberately stay on the window: copying them here would be the same lifetime mistake mirrored.
- **`settings_dialog.py`** — `SettingsDialog(QDialog)`. **The rip's settings, and only those** (2026-09-24, `setting_homes.py`): the read offset is shown read-only and edited in the drive wizard, the cyanrip channel lives in Change cyanrip build… (the Platterpus channel is a Settings row since R348), the test-script options on Run tests, and any field it does not edit is carried through from the config it opened with. **OK / Apply / Cancel / Restore Defaults**; Apply saves through the window and re-baselines, Restore Defaults resets only the controls homed here. One scrolling page under four headed groups since 2026-11-23 (`settings_groups.py`, TASKS R180): *Output* (output dir, naming scheme, format, cover art, disc ISRC, EAC-style log), *Accuracy* (the read offset, read-only, with a line naming Settings → *Set up drive…*, where it is changed; a **Set up drive…** button stood there from R180 to 0.7.136, retired by TASKS R348; retries, secure re-read, read speed, CTDB/FLAC verify), *After a rip* (library move, eject, notification, Picard) and *Advanced* (the raw templates, the metaflac path, overread, debug logging); a refused save scrolls to the field it names. (The previous backend's force-overread / keep-going / CD-R widgets were removed with it — KDD-18.) Options the sole backend doesn't need are greyed out with a why+how-to tooltip, and `to_config()` still reads disabled widgets so a value is never lost. (The greyed-out "Re-compress FLACs" box was removed with its setting on 2026-10-07: cyanrip already maxes FLAC compression, so it could never do anything.) Persists through `config.py`. (The old two-backend toggle and `_apply_backend_capabilities` were removed when cyanrip became the sole backend — KDD-18/21.)
- **`settings_groups.py`** — `SettingsGroups`: lays the Settings page out under four headings, *Output*, *Accuracy*, *After a rip* and *Advanced*, each in bold with one italic sentence, and answers `section_of(widget)` (which group a control is in). `mark_goal_rows` puts a ◆ before the label of every row a Goal preset sets (in the label column for a checkbox row that has none), and `goal_status_text` writes the line under the Goal: the key to the mark, and once it is Custom, which options differ from the nearest preset (`goal_presets.fields_differing` / `nearest_preset`). Headed sections rather than tabs, because a Goal changes rows in two groups and a tab would hide one of them. Its forms wrap a long row under its label (`WrapLongRows`), so a narrow window never scrolls sideways; `form_row` checks PySide6's loosely typed `getWidgetPosition` answer at run time rather than casting it. TASKS R180; the end-user UX review of 0.7.127, S1, S2 and L3 (`docs/archive/ux-review-2026-11-17.md`).
- **`old_rip_dialog.py`** — File → Check an old rip… (TASKS R204): **Choose a folder…**, **Check**, the findings in a read-only plain-text box, **Write corrected copies…** when an offset was found and **Repair into a new folder…** when CTDB can repair; every job on `workers/old_rip_worker.py`'s `QThread`, the time-left line from its progress, the report saved after each job, and `done` (every way of closing) stopping the thread. Non-modal; the main window keeps one.
- **`unsure_positions_dialog.py`** — File → Check unsure positions… (TASKS R205): a non-modal table of the last rip's unsure positions (or a chosen report's), **Play** cutting a five-second excerpt through `transcode.derive_excerpt` and opening it in the desktop's player (`external_open`); reading and cutting each on a daemon thread with a guarded queued signal. No Qt Multimedia.
- **`find_release_dialog.py`** — Find the release by hand (TASKS R207): three ways to ask (words, link, barcode), the candidates with a *Fit with this disc* column and a full-sentence fit line (marks and words), a question with No as default before a release that does not fit, and its own `QThread` with `ReleaseSearchWorker`, started at the first search and stopped in `done` and `closeEvent`.
- **`unknown_album.py`** — `UnknownAlbumDialog(QDialog)` + helper functions. Triggers an unknown-album rip (cyanrip, no MBID), applies placeholder tags via `MetaflacAdapter`, optionally invokes `flatpak run org.musicbrainz.Picard <output_folder>`. Given the disc's checked submit address, it offers **Submit this disc ID to MusicBrainz**, opened in the browser through `external_open.open_web_url` only on the click (TASKS R211, 2026-12-05).
- **`ctdb_album_offer.py`** (2026-12-16, TASKS R209) — `CtdbAlbumOffer`, the unknown-album offer's CTDB section: a PlainText state line (asking, could not ask, none, or the summary), a list of CTDB's albums (a list, so the wheel never changes the choice) and a box, unticked by default, kept from being ticked with the CD-TEXT box.
- **`drive_setup_auto_check.py`** — `AutoCacheCheckMixin` of `DriveSetupDialog`: applies `cache_check_plan.decide_auto_check` on first show and when the window reads a disc, starts the dialog's own worker (the one *Analyze cache* starts), and stops it on *Skip check* through the worker's `cancel()`, which kills `cd-paranoia` (TASKS R53).
- **`drive_setup_speed.py`** — `SpeedCheckMixin` of `DriveSetupDialog` (TASKS R457): when the reading-speed check starts by itself, its button (**Check speed**), the lines that say what came back (`speed_lines`), and what the window says of a run stopped with nothing to show.
- **`drive_setup_dialog.py`** — `DriveSetupDialog`, the drive-setup wizard (KDD-15). The read offset comes from the bundled AccurateRip drive-model list (pre-filled when the drive is recognised), from a disc, or by hand, and is saved for that drive in `drive_profiles.json` (applied to cyanrip as `-s`). The disc search is cyanrip's own finder (`-f`; overread is `-O`), used since 2026-11-25 (TASKS R150, KDD-50) through `CyanripImpl.find_offset` and `DriveSetupWorker`: by itself for a drive with no offset from anywhere, else on **Check the offset with this disc**, and saved only when two or more tracks agree. (The first integration was removed for overriding the list value with a default 0.) The window also runs the cache check, **Analyze cache** (`analyze_drive`, `cd-paranoia -A`, KDD-29), by itself once per drive when an audio CD is in (TASKS R53).
- **`ripper_picker.py`** — `RipperPickerDialog`, the GUI half of `--install-ripper` (Settings → Change cyanrip build…). Lists `fork_source.ripper_choices()` — the same function the CLI prints, asserted as a relation — and pre-selects `fork_source.pin_the_rig_should_install()`, so an acceptance run needs no build chosen by hand. **Installs nothing itself:** it returns a commit to `main_window_update._begin_ripper_install`, which runs the build on `HostSetupWorker`'s thread, keeping one install subsystem (Critical rule #6). Exists because the in-app update check reads the fork's *release manifest* and so cannot offer a build the fork never released — the case a handshake round routinely creates, and the abort that ended an overnight run three times.
- **`host_setup_dialog.py`** — `HostSetupDialog`, the no-terminal host-setup wizard (KDD-17c). Drives `deps/host_setup.py` off-thread via `HostSetupWorker` with live per-step progress; offered on first launch when the ripper is absent and from Settings → Run setup again… (Setup & Updates' *Run setup…* button until R348; the old Tools → *Set up Platterpus…* item was folded into that window 2026-09-21). Installs the cyanrip backend into the container.
- **`uninstall_dialog.py`** — `UninstallDialog`, the in-app Uninstaller (Tools → Uninstall Platterpus…, also launched directly by `platterpus --uninstall` from the menu entry). A worker scan on open fills a preview of what will go and what stays; boxes keep settings and drive data, logs and test runs, or Picard; one more is off unless ticked (remove Distrobox/podman, shown only when the install note names them). It says at the top that the music is never removed, and has no box for it (TASKS R445). One confirmation, live progress through `workers/uninstall_worker.py`, then the re-scan's result; on success the main window offers to close itself.
- **`clean_up_dialog.py`** — `CleanUpDialog` (Tools → Clean up old files…, TASKS R446): the list `old_files` finds, by kind, with sizes and dates, narrowed by age down to everything Platterpus does not need, a tick box on each row and heading, what is not offered now and why at the end, and one button that moves the ticked ones to the Trash. No *are you sure* box, because the Trash is the undo. Looking and clearing run on `workers/old_files_worker.py`.
- **`help_dialogs.py`** — `AboutDialog` (version + Python/Qt/PySide6 versions + config/log/cyanrip-binary paths) and `HelpDialog` (renders `help_content.user_guide()`, with the contents list and find box of `guide_navigation.py`).
- **`guide_navigation.py`** (2026-12-14, TASKS R291) — the User Guide's contents list and find box: `with_contents` puts an in-page link to each `##` heading in front of the first one, `add_heading_anchors` names each level-2 heading block after loading (Qt's Markdown reader gives headings no anchors), paired by position because the shown heading loses its Markdown; `GuideFindBar` finds next (Enter) and previous (Shift+Enter), goes round the end once and says so, and says a miss with its `⚠`; `find_key` is Ctrl+F, checked like every standard key.
- **`cover_thumbnail.py`** (2026-12-14, TASKS R350) — `CoverThumbnail`, the disc panel's 96 px cover button (disabled with *No cover* in words when there is none; pressing it shows the cover larger), and `CoverViewer`, the non-modal, delete-on-close window with the cover fitted to the screen and its caption as selectable plain text. Shows only: the image arrives decoded and scaled from a worker. While any script runs, both paint a placeholder in the cover's place (KDD-42 W5).
- **`getting_started_dialog.py`** — `GettingStartedDialog`, Help → Getting started (KDD-42 W6): the guide in a `QTextBrowser`, **non-modal** because it is read while working (the window keeps one and raises it), each `.gif` animated by a `QMovie` that puts its frames back into the page, and a **Pause animations** button for WCAG 2.2.2 that exists only when there is something to pause. The loops pause while the window is closed and resume on reopening unless the reader paused them. Reads only the packaged guide.
- **`dialogs/tag_view_dialog.py`** (2026-12-14, TASKS R351) — `TagViewDialog`: a non-modal, read-only plain-text view of the tags that will be written, then each file's tags read back with `MetaflacAdapter.export_tags` on a daemon thread (a guarded queued signal), every value screened (`inbound_text.screen_line`), the dependency's own sentence for a file it could not read, and *Copy all*.
- **`dialogs/centering.py`** — `CenteredDialog`, a `QDialog` base that centres itself over the parent window on first show (fixes a multi-monitor "modal on another screen looks frozen" report; best-effort, a no-op under native Wayland), and fits itself to its content and the screen: height grows to what its wrapped text needs at its real width, capped at the screen (2026-09-23 — a picker opened 360 px tall with every paragraph clipped on a 540 px logical screen).
- **`dialogs/quiet_presentation.py`** — one process-wide switch, `present_quietly`, on for a `--run-script` launch and for any scripted run while it runs: every window is then shown without activating (the app-wide filter in `auto_center.py` marks it) and `bring_to_front`, the one place the app asks for the front, does nothing (TASKS R195, the owner's word of 2026-11-24).
- **`dialogs/front_events.py`** (2026-12-24, TASKS R346, out of `quiet_presentation.py`) — the record of windows that came forward while they must not: `record_front_event` logs each one and keeps it, with the moment it happened, and `front_events_text` is the run's `WINDOWS-TO-FRONT.txt`, headed by the window system the app ran on (`window_system.in_use_sentence`). `quiet_presentation.py` decides what counts; `ungraded_record.py` reads the log line back.
- **`drive_report_dialog.py`** (2026-12-16, TASKS R315) — `DriveReportDialog`, the reading window Help → Report a problem → *Report this drive* opens after it copies the report (one, non-modal, over the main window, R348): the drive-speed chart above the copied text, which carries the chart's numbers, *Copy again*, and the chart drawn again on a theme change. Asked again, the open window shows the report as it is then.
- **`svg_render.py`** (2026-12-16, TASKS R314, R315) — `svg_image`: one of our SVG pictures drawn as a `QImage` for the theme of a palette (`palette_is_dark`), sharp at the screen's pixel ratio, through `svg_picture.for_theme`. The guide viewer and the drive report window use it; each draws again on a theme change.
- **`local_time.py`** (2026-12-28, TASKS R514) — `day`, `clock` and `day_and_clock`: a date or a time a person reads in a window, in their own system's form (`QLocale.system()`), with the look's *Fri Jan 8, 2027* for a US system and for one that names no country. `""` for a moment it cannot read; never raises; never used for a record.
- **`field_marks.py`** — how Settings marks a field it refuses (TASKS R225, WCAG items 1 to 3, measured from pixels): the desktop's own error or warning icon at the field's end (two shapes, which greyscale, colour blindness and forced colours leave), the banner's sentence as the icon's tooltip and first in the field's accessible description (a goal's own description kept), and a 2 px border in the colour for the WINDOW's palette (the window hears of a theme change before its widgets), or the palette's text colour under forced colours. Qt only; the dialog marks again on every palette change.
- **`status_colours.py`** — the one place a status colour is chosen: a light-theme and a dark-theme variant per level (ok / warn / neutral / error), picked from the widget's own window colour and each checked at ≥4.5:1 against its side's backgrounds (WCAG 2.2 AA). `SECONDARY_STYLE` de-emphasises with italics rather than dimming. Gated by `tests/test_readable_colours.py`, which also refuses a raw hex colour or `palette(mid)` in any other UI string.
- **`dialogs/current_page_tabs.py`** — `CurrentPageTabWidget`, the tab widget every window builds (TASKS R252): its size hints answer for the page in view, not the tallest page as Qt's `QTabWidget` does, and choosing a taller page grows a `CenteredDialog` to fit it. Used by Run tests and the rip pane; a plain `QTabWidget(` is refused by `tests/test_ui_opens_full_size.py`.
- **`dialogs/tick_box_columns.py`** — `ColumnFlowLayout`, a layout for a long list of short tick-boxes (TASKS R256): as many columns as the width holds, filled down each column then across so reading order is Tab order, one column on a narrow screen; it answers height-for-width, so a window `fit_dialog_to_screen` widens at the height cap gets a shorter page. Used by Run tests' Combination tab, which one tick-box a row had put at the cap of a 1,100 px screen; held by `tests/test_tick_box_columns.py` and `tests/test_ui_opens_full_size.py`.
- **`dialogs/fit_reassert.py`** — every window at least as big as its content needs, on any window manager, with no timing (TASKS R259, KDE gave Setup & Updates its minimum height on 2026-12-04): `floor_for` (the fit's height becomes the minimum height, the width keeping the content's own minimum, raised by `CenteredDialog._fit_content_to_screen` on first show and when a refit grows the window), `wanted_after` and `ask_back_if_shrunk` (a spontaneous resize below the minimum is asked back, at most `MAX_REASSERTS` in a row, logged), called by `CenteredDialog.resizeEvent` and, for every other top-level window, by `auto_center.DialogCenterFilter`.
- **`dialogs/fit_scroll_area.py`** — sizing a dialog: `fit_dialog_to_screen` (what `CenteredDialog` calls on first show — the width its content needs, the height its text needs at that width, capped at the screen less `SIDE_MARGIN_PX` on each side, KDD-41; at the height cap it widens to the narrowest width that stops a body scrolling, up to `WIDEN_FACTOR` times its width, R252) and `FitScrollArea`, the scroll area for a dialog BODY whose length is not ours to fix: its size hint carries the whole content, so the dialog sizes to the text and the body scrolls only once the screen runs out, with the buttons kept outside it. Used by the cyanrip build picker and Setup & Updates; gated by `tests/test_ui_conformance.py`.
- **`dialogs/auto_center.py`** — an application-wide event filter that centres *every* first-shown dialog — including the plain `QMessageBox`/`QFileDialog` static calls that can't subclass `CenteredDialog` — over the main window. It FITS each one to its screen first (`fit_before_centring`), because Qt delivers the Show event before a message box has sized itself.
- **`dialogs/stacking.py`** — `stack_above_window_it_blocks`: on every show of an application-modal dialog, its transient parent becomes the window it blocks (the newest modal dialog, else the active window of ours), so the desktop keeps it on top of the window the user was in rather than only above its parent, which could leave a question hidden behind a window it had locked (TASKS R96, the owner's report of 2026-10-28). The parent, which owns and centres it, is unchanged; window-modal and modeless dialogs are left alone. Called by `CenteredDialog.showEvent` and `DialogCenterFilter`.
- **`dialogs/open_windows.py`** (2026-12-25, TASKS R432) — which window of ours is on top, by the order they were shown in: the app-wide filter in `auto_center.py` numbers each window as it is shown, and `newest_modal()` is what `stacking.py`, `hold_for_user.py`, the update prompt and the test runner ask instead of `QApplication.activeModalWidget()`, which does not count a window whose modality is held while another program is in front or a test runs. A test refuses that Qt call anywhere else in the package.
- **`dialogs/message_box_fit.py`** — fitting a `QMessageBox`, which Qt sizes itself with no height limit: asks Qt to size it now, shortens a title so long that Qt would make the box wider than the side margin allows, widens a box that is too tall to the narrowest width that fits (never past Qt's own width ceiling), and when no width is enough moves the text into one scroll area with the buttons kept on screen, re-fitting when Qt rebuilds the box's layout and each time the box is shown again, undoing the earlier fit first (the label released from the area with `takeWidget`). Run by `auto_center`, so every box gets it; gated by `tests/test_ui_conformance.py` over every message box in `tests/test_ui_message_box_conformance.py`.
- **`dialogs/pending_installs.py`** — `PendingInstallsDialog(CenteredDialog)`. Tier (b) UI: per-item checkboxes, "Install selected" button, per-item progress feedback. Given an `install_one` callable (the window passes one backed by `AutoInstaller`), it runs the install loop itself on `_InstallWorker`'s `QThread` and updates each row by queued signals (`docs/architecture.md` §3.2, *Dialogs that do blocking work*); without one it only emits `install_requested`. A failed row says *FAILED*, and the installer's whole message follows on a line of its own, plain text a person can select and copy, the window growing to fit it (TASKS R384; it was cut to 57 characters until then).
- **`dialogs/manual_install.py`** — `ManualInstallDialog(QDialog)`. Tier (c) UI: shows missing item, minimum version, why it can't auto-install, copyable search string in a read-only `QLineEdit`. Primary action: Copy. Secondary: Close.
- **`ui/scroll_guards.py`** — two scrolling rules the whole UI obeys, both reported from real use (2026-08-13). **(1) A scroll gesture must never change a value:** Qt's default is that a `QSpinBox`/`QComboBox`/`QSlider` under the pointer swallows the wheel and increments *itself*, so scrolling the Settings page past a control silently edits it. For most apps that is an annoyance; here it is **data integrity** — a nudged `read_offset` or `-Z` count rips the *next disc wrong* with no error and a clean-looking log, because those settings are calibration that reaches cyanrip's argv. The guard ignores the wheel unless the widget already holds keyboard focus, so deliberate adjustment still works and scrolling past does not. **(2) A log pane must not yank you back:** appending scrolls to the end, which is right while a run streams past and wrong the moment you scroll up to read a failure. Sticky-bottom — follow only if already at the bottom — and the at-the-bottom check must happen *before* the append, or the question is unanswerable. One module rather than N patched widgets, because the rule is about widget *types*, not about the ten controls that happened to be reported.
- **The former `setup_center.py`** (Setup & Updates) was retired by TASKS R348 (2026-12-14, the owner's menu layout): each of its buttons is a menu item in its one home (Help → Check for updates…; Settings → Set up drive…, Change cyanrip build…, Run setup again…, Add app shortcut…; Tools → Check dependencies, Diagnose drive access…), its status lines are Help → About Platterpus's *Setup* section (`ProvisioningMixin._setup_standing_rows`), and the Platterpus update channel is a Settings row. The whole map of menus and windows, and the window rule, is held by `tests/test_window_map.py`.
- **`ui/status_notes.py`** (2026-12-17, TASKS R386) — `StatusNoteArea`, the one widget in the main window's status bar, and `add_to_status_area`, the one way in. Every status-bar note (drive review, audio-cache check, rip on insert, rebuild cyanrip) and the dependency sentence goes on a row of its own at the bar's full width; the area's minimum height is its rows' height at its width, and a resize that changes that height makes the bar measure again. Before it, each item was added to the bar itself, so they shared one row and split its width, and the owner's drive review note became a 150 px column with its first and last lines cut off. `tests/test_ui_status_notes.py` holds every note together at three widths and sweeps the source for a direct `addWidget` on a status bar.
- **`ui/setup_needed_notice.py`** — `SetupNeededNotice`, the strip at the top of the main window that says the ripping tools are not installed yet, with a **Set up…** button that opens the same wizard as Settings → Run setup again…. It replaces a modal the user declined: after **No** to the first-run question ("Install the ripping tools?") the launch dependency check no longer opens the wizard, a summary or the cyanrip offer, and this strip is how the missing tools are still shown (UX review of 0.7.127, F1, 2026-11-17). `place_notice` builds it inside the page it belongs to, so nothing in the window is reparented; `DependencyMixin` shows and hides it.
- **`ui/no_drive_notice.py`** — `NoDriveNotice`, the main window's empty state when a drive listing comes back empty: the disc panel's rows of "—", which read as data about a disc that is not there, are hidden, and one line under the drive picker says "ⓘ No CD drive found. Connect a drive, then press Refresh.", naming the picker's real button through `drive_picker.REFRESH_LABEL` (UX review of 0.7.127, E3, 2026-11-17). It follows `DrivePicker.listing_changed` by itself once built, stays hidden while the setup strip above explains a missing ripper, and is built by `DriveMixin` where an empty listing first lands, inside the page it belongs to.
- **`playlist.py`** — an M3U playlist beside the rip (TASKS R218), run last in `derived_extras.run_extras` when `Config.m3u_playlist` is on (off by default: a file in every album folder, and a library imports each as a playlist). One extended M3U for the FLACs (`<album folder>.m3u`) and one per derived format made (`<album folder> (MP3).m3u`), each listing only that format's files that exist, relative to the playlist, with seconds from `STREAMINFO` and `artist - title` from the FLAC's tags; a tag's control characters become spaces so no tag can start an entry. Atomic write; masters only read; report `derived_extras.playlists` (schema 50). Never raises. *New file because* `derived_extras.py` is at the ~300-line heuristic and the playlist is its own job.
- **`ui/format_ticks.py`** — `FormatTicks(QWidget)`, Settings' *Also make* row (TASKS R216): one `QCheckBox` per derived format, read and written as ONE setting (`value()` / `set_value()` / `changed`), so the home table's one-control-per-setting rule holds (`tests/test_setting_homes.py` counts it as one value control and its boxes as its parts). The Output format's own box is greyed out (`set_primary`); `ticked()` is what will be made. No mnemonics, no sizes of its own.
- **`setting_homes.py`** — pure data: `SETTING_HOMES` maps every user setting to its ONE window and control (`SETTINGS`, `DRIVE_SETUP`, `RIPPER_PICKER`, `RUN_TESTS`; `SETUP_CENTER` and `SCRIPT_CONSOLE` until TASKS R348 and R188 moved their settings), with `WINDOW_PATHS` for the menu path a read-only view names. The rule it records: a setting lives beside what it steers. `tests/test_setting_homes.py` builds every such window and fails on a setting with no home or a value control no setting is homed on (the second-editor defect that once let Settings write a stale offset over the wizard's).
- **`main_window_cover.py`** (2026-12-14, TASKS R350) — `CoverPreviewMixin`: `_refresh_cover_preview` reads the release on screen, the file chosen and the Settings mode and puts the right cover and line in the disc panel; a load runs on a daemon thread through `CoverPreviewLoader` (a queued `ready` signal, guarded against a deleted window), keyed by release and file so a late answer for a disc already gone is dropped; four loaded covers are kept. Called wherever the release or the chosen file changes, and when Settings change.
- **`main_window_cover_again.py`** (2026-12-27, TASKS R427) — `CoverAgainMixin`: when a rip's cover step landed with no answer from the archive, waits for its other work and any move to the library, looks at the folder off the GUI thread, and shows the row. The press checks again and starts `CoverAgainJob` in the after-rip thread's slot; the outcome is recorded against its own album, and with a cover added the rest is made again (`main_window_remake.py`). `_stop_cover_again` ends it for a closing window and records what it had done.
- **`main_window_cover_ahead.py`** (2026-12-28, TASKS R512) — `CoverAheadMixin`: begins `cover_ahead.CoverAhead` when a rip begins, if Settings and the disc mean its cover will be wanted (`cover_art.plan_actions`, and no file of the person's own); hands it to that rip's after-rip step; drops it when the rip is cancelled or fails, or another cover is used. `CoverAgainMixin` builds on it, so the window's class list has no line for it.
- **`cover_again_row.py`** (2026-12-27, TASKS R427) — `CoverAgainRow`, the line under the finished rip with its *Get the cover* button; it shows the words it is handed, hidden on every other rip.
- **`main_window_remake.py`** (2026-12-27, TASKS R427, moved out of `main_window_ctdb_repair.py`) — `RemakeMixin`: when a finished rip's FLACs were replaced, by the CTDB repair or by a cover added later, makes the format copies, the disc image and the other copies again and runs their check, the checksums and the FLAC check again (`_rerun_after_masters_changed`). `FinishedRip` is what that needs to know of a rip, frozen at its finish; the folder is the record's, which follows a move to the library.
- **`main_window_tags.py`** (2026-12-14, TASKS R351) — `TagViewMixin`: the track list's *Show the tags…* and the disc panel's *Show every tag…* open `dialogs/tag_view_dialog.py` with the tags a rip would be handed now (`_rip_metadata_for`, through `tag_preview`), an unknown album's own after-rip tags, and, only when the last rip's disc ID is the disc's on screen, that rip's FLACs to read back.
- **`main_window_work_time.py`** (2026-12-04, TASKS R263) — `WorkTimeMixin`: the time-left lines of the jobs that run after a rip (the CTDB check, the CTDB repair, the FLAC check, the format copy, the disc image), on the rip pane's Details tab. Each job registers a `WorkCounter` when it starts and drops it when its result lands; a one-second `QTimer` on the GUI thread reads the counters (thread-safe, no Qt object crosses a thread) and writes one line per job through `time_left.line_now`, each figure paced to about one change every ten seconds. A new rip clears them (`_work_end_all`).
- **`main_window_ctdb_repair.py`** (2026-11-05, TASKS R133, KDD-47 amended) — `CtdbRepairMixin`: the automatic CTDB repair after a rip, no button. Holds the library move from the CTDB check's own daemon before it emits (`_arm_ctdb_repair`), decides on the GUI thread (`_route_ctdb_result`: the Settings switch frozen at Start, a newer rip, another repair running), starts and owns `CtdbRepairWorker` on a `QThread` stopped in `closeEvent`, keeps the CTDB gate pending while it runs, then records the read's verdict with `repair` and `after_repair` beside it, tells the user, and has the derived copies made again from the repaired FLAC with the derived verify, checksums and FLAC integrity re-run (`main_window_remake.py`). `_land_ctdb_repair_on_close` records the outcome when the window closes mid-repair.
- **`main_window_closing.py`** (2026-12-28, TASKS R489, R495 to R497, R500 to R502, R505) — `ClosingMixin`, under `CtdbRepairMixin` and over `PromisedRepairMixin`: what closing the window would stop (a rip, the acceptance test, the last disc's repair, its cover and copies still being made, its move to the library), said by each of the three questions that end in a close, through one `_ask_before_closing` that asks again when that has changed by the time of the answer. `_tell_files_cut_short` says it afterwards when the window closed without a question.
- **`main_window_one_start.py`** (2026-12-28, TASKS R487) — `OneStartMixin`, under `RipMixin`: `_on_rip_requested`, the slot behind Start. It ends a *Rip on insert* countdown, refuses a second Start while the first waits for an answer, and hands on to `RipMixin._ask_and_start_rip`. `_start_still_stands` looks again after the last question (`why_not_start_now`, pure): a rip running, another drive, another disc or one being read again stops the rip and is said. The disc and the drive compared are the ones there when Start was pressed (R493, R499).
- **`main_window_drive_speed.py`** (2026-12-28, TASKS R457) — `DriveSpeedMixin`, between `SelectedDriveMixin` and `DriveMixin`: the main window's half of the reading-speed check. It says whether *Set up drive* should run it, saves the answer with the firmware (`speed_answer.keep`), shows it in **Disc details**, gives it to a rip and to the rip's report, all by one rule for the firmware the drive has now.
- **`main_window_selected_drive.py`** (2026-12-28, TASKS R499) — `SelectedDriveMixin`, under `DriveMixin`: `_drive_now`, the selected drive by its path and its profile key, noted before a question or a measurement and compared before anything is saved for "the selected drive". `_drive_set_up_is_selected` is that look for the *Set up drive* window, which says it when the drive is another one by now.
- **`main_window_promised_repair.py`** (2026-12-28, TASKS R476, R477) — `PromisedRepairMixin`, under `CtdbRepairMixin`: a track the rip left to CTDB's repair instead of reading it again (R468). `_a_new_rip_may_start` asks before the next rip costs the last album that repair, or the copies made from it; `_give_up_on_repair` says once, in the log view and the diagnostics, that a promised repair will not be made, from each place the chance goes: a finish with no CTDB check, a check that crashed, a newer rip's Start, a closing window.
- **`main_window_settings.py`** — `SettingsMixin`: the two write paths. `_on_open_settings` / `_apply_settings_from` (Settings' OK and Apply, only what the user changed) and `_save_user_setting(field, value) -> SettingWrite` for a control that saves as it changes — validated by the same `settings_validation.field_error` as the `set` script verb, refusing app state and unknown names. `_refresh_setting_views` keeps an open Run tests showing the start-up settings and an open About its *Setup* lines (TASKS R348; Setup & Updates, which it kept current before, is retired).
- **`dialogs/script_settings_box.py`** — `ScriptSettingsBox`, the script console's startup script (Choose / Use built-in / Clear) and autorun box, saved as they change through `_save_user_setting`. Split from the console so the console stays about running a batch; the console never replaces a typed batch when the startup script changes.
- **`dialogs/run_tests_dialog.py`** — **Tools → Run tests…** (TASKS R188): three tabs (Pre-built and yours, Combination, Script file), a box saying what will run, how long and whether it is evidence, **Run**, **Edit script…**, and *Run this at start-up* (the two start-up settings' home). It replaced *Run acceptance test…*, *Run acceptance test with an unknown disc…* and the console's Load…, Choose… and Use built-in.
- **`dialogs/script_console.py`** — **Tools → Run tests… → *Edit script…*** (the console's title since TASKS R262, 2026-12-04, which removed *Tools → Advanced → Run test script…*, its menu item until then; R348 then retired the Advanced submenu): edit a batch or the chosen test's script, run it against the live window as a test session, read the transcript. It adds no behaviour — `uiscript/` already had the parser, vocabulary, runner and renderer, with tests — it adds the **surface**, which that subsystem shipped without: `grep` for the package outside itself returned nothing, so the maintainer's own ask (*"a debug testing option where i can copy and paste command code into it so i dont need to be present"*) existed as a library nobody could invoke. Modeless on purpose (a modal console would sit in front of the window it drives), and its transcript widget is `PlainText` because it carries the ripper's own output. The same method backs the menu item, `--run-script` and the config's autorun, so there is one description of how a batch starts.
- **`dialogs/run_notice_window.py`** — the small tool window a test run shows its notices in (TASKS R353): ⚙ *Drive test in progress: don't touch the tray* and ✋ *Your turn*, the glyph beside the words so the kind is never colour alone, over Platterpus only, never taking the keyboard (`WindowDoesNotAcceptFocus`, shown without activating), with one desktop notification per turn through the tray icon. A notice the person closes stays closed until the next one (TASKS R433). `refresh` shows, updates or closes it from the console's status tick.
- **`dialogs/diagnostics_dialog.py`** — **Help → Report a problem → Copy diagnostics**: the version *pair*, the live environment, and **every diagnostic the collector recorded this session**, in one read-only selectable box with a Copy button. Added because an audit found the UI had **no** export, bundle or copy-diagnostics action at all — the only clipboard call in the whole tree copied a package search string — and the per-rip `.platterpus.json`, which *is* the richer bundle, exists only for a rip and is reachable only from the rip pane. So a setup failure, a dependency-check crash, a failed update or a drive probe had no copyable surface. `build_diagnostics_text()` is **pure and never raises** (a diagnostics view that cannot open fails exactly when the user is already reporting a failure) and is deliberately separate from the widget, so a future `--diagnostics` CLI flag renders the same text rather than a second version of it. Reads the same collector the report reads, so the pasted text and the JSON cannot disagree; states its own truncation; and renders the tri-state exit code as *"none (no child was reaped)"* rather than `0`.
- **`dialogs/file_viewer.py`** — in-app read-only viewer for a rip's `.log` / `.platterpus.json`, so viewing a log never falls into KDE's "Open With" chooser (zero-terminal bar); "Open externally" still defers to the OS.

### Workers (`workers/`)

Long-running operations on background `QThread`s so the GUI stays responsive. The
package `__init__` provides `start_worker_thread(worker, thread, on_started, *, also_quit_on=())`,
the one-shot lifecycle wiring (moveToThread → `finished`→`quit` → `thread.finished`→`deleteLater`
→ start) every call site shares; the caller still creates the thread (so test patches of a
module's `QThread` keep working) and connects its own result slots first.

- **`rip_worker.py`** — `RipWorker(QObject)` moved to a `QThread`. Owns the rip subprocess. Emits `log_line(str)` for each line of cyanrip output, `progress(...)` for parseable progress events, `finished(success, rip_log_path)` on exit, `error(message)` on failure. Supports cancel via subprocess terminate + child-process cleanup.
- **`chase_budget.py`** — how far a re-read may go (round 39, gate G1; TASKS R49). Rule 1: the chase's attempt limit, 16 for a track whose AccurateRip top entry has confidence >= 10 and whose length is stated, the user's `-r` (at most 5) otherwise. Rule 2: the time budget, max(5 x the track's length, 2 x its album-pass read time), which the chase checks between its single reads and the securing pass sends as the fork's `--reread-time-limit` (`securing_time_limit.py`). Rule 3: whether a chase read flushes the drive's 255-sector cache itself (a whole-track read of 567 sectors or more). The arithmetic behind each number is in its docstring. Pure, never raises.
- **`chase_record.py`** — the verified-read chase's report record (round 39, schema 45): `attempt_block` (each attempt's CRC, AccurateRip result, exit, kept, and its `seconds`, `chase_elapsed_seconds`, `read_seconds`), `chase_block` / `skipped_block` (the budget's inputs and result, `stopped_reason`, `after`, `cache_defeat`), and the `STOPPED_*` and `CHASE_AFTER_*` words. Split from `verified_read_chase.py` so the decision and the record each stay focused. Pure, never raises.
- **`chase_words.py`** — the log pane's one line about a track's chase, split from `workers/verified_read_run.py` on 2026-12-28. Pure.
- **`rebuild_from_reads.py`** (2026-12-28, TASKS R448) — one right track from several wrong reads: `ReadPool` keeps what each read gave for every second they dispute, and `find` answers the one mix whose AccurateRip v1 and v2 are both in the database, or why there is none. Each second's part in the two sums is worked out once, so a million mixes take a moment; past that it stops and says so. Two mixes that both match give nothing: the sums are linear, so equal and opposite faults can cancel. Pure; needs numpy.
- **`rebuilt_track.py`** (2026-12-28, TASKS R448) — what a rebuilt track is, and how the log, the report and the window say it: how many reads and mixes, and which seconds they disputed. No numpy, so `parsers/rip_log.py` can hold it. Pure.
- **`rebuilt_record.py`** (2026-12-28, TASKS R448) — the rebuilt track's own record: it keeps what is said of the track and drops all that is said of a read, since no log of the ripper's describes the new file. Pure; needs numpy.
- **`chase_record_keep.py`** — keeps each verified-read chase read's `--diagnostics` record (the fork's round 39 lap 1 S10, BLOCKING): a chase read runs in a temporary folder the chase deletes, so its record, the one with the wrong or right read's `block_crcs` that round 39's G4 compares, was lost unsaid. `keep_chase_record` copies it into the rips root as `cyanrip-diagnostics-<stamp>-chase-tNN.json`, where the test bundle's scan and `drivetest.sh`'s upload find it; never overwrites, never raises, logs a missing record. Called from `RipWorker._read_once_for_chase`. TASKS R147.
- **`securing_time_limit.py`** — `securing_pass_time_limit`: the securing pass's one `--reread-time-limit` value, the largest of its tracks' rule-2 budgets, so no track is cut below its own; none when a track's length is not stated (round 39, TASKS R49). From 2026-12-16 (the owner's "Same limit on the album pass") `album_pass_time_limit` gives the archival album pass's `-Z` the same rule's first term, 5 x the longest track it reads, from the scanned TOC (`toc_track_seconds`). Pure, never raises.
- **`ctdb_user_id.py`** (2026-12-16, TASKS R43, the owner's "Random, made once per install") — the user ID a CTDB submission carries: 32 random bytes from `secrets`, stored once at `paths.CTDB_USER_ID_PATH` (read at call time), never anything of the machine; `valid_user_id` is the one check, a damaged file is kept aside, an unreadable one never replaced. Never raises.
- **`verified_read_run.py`** — the verified-read chase's loop (TASKS R7): for each track `verified_read_chase.plan_chase` lets through, single reads (`-l N`, no `-Z`) through `RipWorker._read_once_for_chase`, so the argv chokepoint and `cancel()` cover them, until one AccurateRip verifies (kept through `verdict.reread_supersedes`) or the limit; plain functions with their collaborators handed in, so the loop is tested without Qt. Bounded by `chase_budget.py`'s count and time budget (round 39). Never raises.
- **`chase_passes.py`** — the verified-read chase over a pass's tracks (`chase_tracks`): after the securing pass, or, from round 39, after Archival Exact's `-Z` album pass (`album_pass_entries`, `after: album_pass`, TASKS R7's open item); and `keep_chase_logs`, which appends when one rip chases twice. From 2026-12-28 (TASKS R468) it asks `repair_check` first, when the rip has one: tracks a CTDB repair would put right are not read again, the others are read first, and the question is asked anew once a read is kept. Never raises.
- **`repair_first_check.py`** (2026-12-28, TASKS R468) — `RepairFirstCheck`: one rip's question to CTDB and AccurateRip while the disc is still in the drive, from the files as they are now and the reads kept so far. On the rip worker's thread; `cancel()` kills the `flac` it waits for. Never raises.
- **`track_rebuild.py`** (2026-12-28, TASKS R448) — `TrackRebuild`: one track's reads so far, asked after each one whether some mix of their seconds is the track AccurateRip confirms (`rebuild_from_reads`), and its new file when one is: encoded, given the album file's tags and cover, decoded again and compared. A read whose file does not have the AccurateRip checksums its log gives is left out. `rebuilds_for` gives a chase its rebuilds, the album's own read and the securing pass's taken in. On the rip worker's thread. Never raises.
- **`rebuild_tools.py`** (2026-12-28, TASKS R448) — `TrackRebuilder`: one rip's AccurateRip lookup, decoder and `flac` writer for those rebuilds, on one `KillableJob` that `RipWorker.cancel()` ends; and `place_on_the_disc`, a track's place among the disc's audio tracks.
- **`disc_info_worker.py`** — `DiscInfoWorker`: reads the inserted disc's TOC and MusicBrainz disc id off the GUI thread. `RipBackend.disc_info()` shells out (cyanrip `-I`), which on a cold Distrobox container takes seconds — the never-block-the-GUI-thread rule (Critical rule #9) makes a worker mandatory, not a nicety.
- **`drive_list_worker.py`** — `DriveListWorker`: runs `list_drives()` off the GUI thread for the same reason — the probe can enter the container, and a cold exec was measured at 3.45 s.
- **`mb_worker.py`** — `MusicBrainzWorker(QObject)` moved to a `QThread`. Drives `MusicBrainzClient` calls (which can take a few seconds and shouldn't block input). Emits `releases_returned(list)` or `error(message)`. The one *persistent* worker (window lifetime), so it's wired by hand rather than via `start_worker_thread`.
- **`mb_search_worker.py`** — `ReleaseSearchWorker(QObject)` on the find window's thread: a search, then each plausible candidate's track list (ten at most, a selected one first via `prioritise`), one request per event-loop turn so `quit()` reaches it between requests; a generation number on every result. Its `cancel()` is flag-only, justified in `tests/test_qthread_ownership.py` (no request starts after it; the one in flight cannot be interrupted). Every call goes through `MusicBrainzClient`, whose `_MB_CALL_LOCK` serialises it with the disc lookups (TASKS R207).
- **`speed_check_step.py`** — the reading-speed check as the setup worker's last step (TASKS R457): runs it through the backend, says each part with the time the whole may still take, and turns what came back, an error or a stop into one `SpeedStep`.
- **`drive_setup_worker.py`** — `DriveSetupWorker(QObject)` moved to a `QThread`. Runs any backend drive-calibration commands via cancellable `Popen` so closing the dialog mid-run can't orphan a running process or strand the drive. For cyanrip `analyze_drive` is the `cd-paranoia -A` cache probe (KDD-29) and `find_offset` is unimplemented (see `drive_setup_dialog.py`), so the worker reports "can't auto-detect" for the offset and it comes from the AccurateRip list / manual entry; the seam stays for a vetted finder.
- **`host_setup_worker.py`** — `HostSetupWorker(QObject)` moved to a `QThread`. Runs a `StepEngine` (a Protocol in `deps/step_engine.py`; `HostSetup` satisfies it) off the GUI thread, relaying per-step `StepResult`s as signals; supports cancel at step boundaries.
- **`uninstall_worker.py`** — `UninstallWorker(QObject)`: the uninstall scan (`scan`) and removal (`remove`) off the GUI thread; its `cancel()` calls the engine runner's `cancel()`, which SIGKILLs the command in flight (rule #9).
- **`old_files_worker.py`** — `OldFilesWorker(QObject)`: the clean-up's scan and clear off the GUI thread; `cancel()` is checked between files, so closing the window stops it. `to_trash` is the one call to the desktop's Trash.
- **`drive_list_worker.py` / `disc_info_worker.py`** — run `list_drives()` / `disc_info()` off-thread (both shell out to the backend, slow on a cold container); emit `finished`/`failed`.
- **`dependency_worker.py`** — runs `DependencyManager.check_all()` (the launch-time probe) off-thread; emits `finished(report)`.
- **`ripper_update_worker.py`** — `RipperUpdateWorker`: fetches the cyanrip fork's release manifest off-thread and emits a `RipperOffer`. Always emits an offer, never `None` — "couldn't determine" is a verdict this subsystem carries explicitly rather than something every caller has to re-derive from a null. Its `cancel()` is real, not a flag: it closes the socket via `ripper_manifest.CancellableFetcher`, which is the only thing that can break a thread blocked in `read()`.
- **`update_worker.py`** — `UpdateCheckWorker` (release lookup) + `UpdateInstallWorker` (download/verify/install with progress) off-thread.
- **`ctdb_worker.py`** — runs CTDB verify for a finished rip off-thread on a daemon thread (KDD-14 Phase 1; it can outlive any sane `wait()`, see architecture.md §3.2).
- **`old_rip_worker.py`** (2026-12-05, TASKS R204) — `OldRipWorker`: Check an old rip's three jobs (check, fix, repair) on a `QThread`. The folder's input check and the new folder's run here, never on the GUI thread (a folder may sit on a stalled share); every `flac`/`metaflac` child goes through one `killable.KillableJob`, so `cancel()` kills the one in flight; numpy is probed before the numpy modules are imported. Emits `progress(done, total, what)` for the time-left line, then `done(outcome)`.
- **`ctdb_repair_worker.py`** (2026-11-05, TASKS R133) — `CtdbRepairWorker`: the automatic CTDB repair. A `QThread` worker, not a daemon, because it rewrites the master: every child process it runs goes through one `killable.KillableJob`, so `cancel()` SIGKILLs the one in flight and refuses every later one. Waits for the album's other readers, repairs through `repair_run.repair_verified_rip`, verifies the repaired files again, and keeps its outcome on itself as well as emitting it.
- **`flac_verify_worker.py`** — runs the post-rip `flac --test` integrity check off-thread (same daemon-thread + `wait_for` pattern as `ctdb_worker`, so it never tests a FLAC mid-metaflac-rewrite); reports a `FlacVerifyResult` via a queued signal.
- **`derived_verify_worker.py`** — runs `derived_verify` over a finished rip's derived files off the GUI thread on a daemon thread (a full-album decode per file; queued-signal result), the same pattern as `ctdb_worker`/`flac_verify_worker`.

### Files that are not package modules (moved from §1, 2026-12-20)

What each file that is not a package module is for, as §1's tree said beside it until TASKS R234 cut that section to folders: word for word, each comment's wrapped lines joined into one. A file the tree named without a comment is listed in §1 only. The two notes are the tree's own; in them "here" and "this block" mean §1's tree as it was, and "this file" means `PLANNING.md`.

**The repository root**

- `CLAUDE.md` — persistent project context (locked rules)
- `PLANNING.md` — this file — architecture and design
- `TASKS.md` — active task checklist (P0/P1.1/P1/P2)
- `DEPENDENCIES.md` — dep table with release dates + replacement plans
- `README.md` — outward-facing description + install instructions
- `SECURITY.md` — security policy (supported versions, reporting)
- `CHANGELOG.md` — Keep-a-Changelog release notes
- `LICENSE` — GPL-3.0-only
- `pyproject.toml` — package metadata + pinned deps + entry points + pytest/ruff config
- `dev-setup.sh` — one-command post-clone bootstrap (venv + pip + editable install)
- `setup-host.sh` — host bootstrap (Distrobox + ripping container + cyanrip + exports)
- `install.sh` — end-user installer (host stack + download AppImage + desktop integration)
- `install-appimage.sh` — desktop integration for a downloaded AppImage (+ uninstall launcher)
- `uninstall.sh` — comprehensive tear-down for both install paths
- `bom.cdx.json` — GENERATED by scripts/emit_bom.py: the CycloneDX 1.7 map of everything we rely on
- `.editorconfig` — editor conventions matching ruff and .gitattributes
- `.githooks/pre-commit` — refuses a commit that stages audio (Critical rule #8)

**`.github/workflows/`**

- `.github/workflows/ci.yml` — NINE gating jobs: test (3.12-3.15 + coverage floor), lint, typecheck, changelog, media-guard, pip-audit, gitleaks, sbom, tests-touched. tests-touched is GATING since 2026-08-20 (this line called it advisory until 2026-09-13, and omitted gitleaks and sbom entirely) *(2026-12-21: twelve gating jobs since 2026-11-02, with lock-check and lock-install (2026-10-28) and ui-conformance (2026-11-02); the required checks are read live from the default-branch ruleset, `docs/architecture.md` §5)*
- `.github/workflows/appimage.yml` — build + smoke-test the AppImage (push to main; on-demand per branch)
- `.github/workflows/mutation.yml` — weekly non-gating mutation sweep via scripts/mutation_sweep.py (OURS, not mutmut, since 2026-09-05 — rule #11 applied to a signal: swapping one external mutator for another keeps the failure mode). One matrix leg per trust-bearing module — 15 targets (verdict, ctdb/, parsers/, eac_log_export, cyanrip_backend, handshake_approval, naming, rig_check, ripper_identity, settings_validation); the matrix is the authority
- `.github/workflows/release.yml` — tag- or dispatch-driven: build AppImage + attach to a GitHub Release
- `.github/workflows/publish-pypi.yml` — publish wheel+sdist to PyPI via Trusted Publishing on release
- `.github/workflows/dependencies.yml` — weekly: names each dependency behind its newest release (one issue kept open), and its `relock` job proposes regenerated hashed locks as a pull request *(row added 2026-12-21: the tree this block was moved from never named the file)*

**`docs/`**

- `docs/README.md` — the canonical annotated index of docs/ + rebuild-from-scratch checklist
- `docs/platterpus-research-brief-v2.1.md` — canonical project brief (authority on scope)
- `docs/platterpus-session-start.md` — bootstrap instructions (incl. optional research-rerun prompt)
- `docs/architecture.md` — architecture & contributor guide: patterns, extension recipes, error reporting (§3.7a), packaging + AppImage testing (§6.1), release signing (§6.2, retired 2026-11-25) — absorbed 3 former standalone docs 2026-08-06
- `docs/testing.md` — testing strategy & standards (trophy + hardware gate, Definition of Done)
- `docs/test-plan.md` — manual & release testing (acceptance run + gated cases + the hardware test checklist, folded in 2026-11-16)
- `docs/rig-session.md` — THE current rig session sheet — rewritten when the pair moves
- `docs/eac-parity.md` — the single home for EAC parity (4 investigations, KDD-11/KDD-24)
- `docs/dependency-contracts.md` — exact args/flags we pass each external tool + output shapes parsed
- `docs/ctdb-crc-algorithm.md` — the bit-exact CTDB CRC spec (KDD-16) + the manual CUETools/ctdb-cli repair path (KDD-14 "D"), Part 2
- `docs/ux-design-principles.md` — trust-first UX principles + gap backlog
- `docs/github-workflow-sop.md` — generic GitHub SOP (CLAUDE.md wins where they differ)
- `docs/session-log.md` — chronological session history (newest first)
- `docs/cyanrip-fork.md` — why we fork + the soft-fork runbook (the upstream issue's paste text in Part B §3), the ranked upstream ask list + the PR roadmap (Parts C, D); Part E, the known issues of 2026-08-14, is archived
- `docs/cyanrip-handshake.md` — the binding bidirectional release handshake with the fork
- `docs/cyanrip-consumer-contract.md` — GENERATED by scripts/emit_dependency_contract.py — our half of the seam
- `docs/seam-rules.md` — SHARED, byte-identical in both repos: the rules governing the seam
- `docs/lap-format.md` — SHARED: how a lap is written, checked and tested, and how a run is read
- `docs/seam-commands.md` — SHARED: THE table — every flag/type/range crossing the seam
- `docs/handshake-protocol.md` — SHARED: the wire format both release gates read
- `docs/handshake/README.md` — round-by-round map
- `docs/evidence-manifest.tsv` — one row per evidence file: its path, bytes, sha256 and evidence commit (HR-2)
- `docs/archive/README.md` — index + graduation notes for the archived material
- `docs/archive/ecosystem-audit-2026-06.md` — previous-backend-stalled / cyanrip-successor audit (KDD-18)
- `docs/archive/offset-investigation-2026-06.md` — read-offset → offset-by-drive-model lookup
- `docs/archive/upstream-modification-investigation.md` — EAC-parity investigation (CTDB, the previous backend)
- `docs/archive/mp3-wav-support-2026-06.md` — multi-format design-of-record (SHIPPED 2026-06-26, KDD-22; archived 2026-08-06)
- `docs/archive/audit-2026-07-02.md` — dated full-repo audit record (archived 2026-07-21)
- `docs/archive/audit-2026-07-21.md` — dated documentation-audit record
- `docs/archive/trust-audit-2026-07-08.md` — dated trust & supply-chain audit record (archived 2026-07-21)
- `docs/archive/config-audit-2026-09-28.md` — the configuration-audit run report (archived 2026-09-28; KDD-39)
- `docs/archive/rig-session-{c5fb909,f5e11ba,b9,b10,d9c058c}.md` — the 5 superseded per-pairing rig sheets
- `docs/archive/archival-extraction-guide-2026-06.md` — external EAC archival master guide (reference)
- `docs/` (compass_artifact_*.md if/when produced — see docs/README.md)

Also tracked and previously unlisted here (added 2026-09-13): OWNERSHIP.md (the shared ownership split, jointly owned), TEST-VERIFICATION-CHECKLIST.md (the Tier-2 self-audit Critical rule #7 names), the former cyanrip-known-issues.md (the evidence-backed hand-off record, cyanrip-fork.md Part E since 2026-11-16), and script-language.md (GENERATED by scripts/emit_script_language.py — do not hand-edit). Two of those four are named by this project's own Critical rules and by nothing in this file.

**`scripts/`**

- `scripts/ctdb_verify.py` — CTDB verify hardware-validation runner (KDD-16)
- `scripts/eac_parity.py` — compare a rip's Copy CRCs vs an EAC baseline (uses parity.py)
- `scripts/preflight.py` — thin CLI over src/platterpus/preflight.py (== `platterpus --doctor`)
- `scripts/rip_report.py` — render a rip log as the machine-readable JSON report
- `scripts/render_eac_log.py` — render a rip log in EAC layout (attributed, never signed)
- `scripts/file_versions.py` — per-file last-touched version manifest (doc-currency helper)
- `scripts/update_drive_offsets.py` — re-import AccurateRip DriveOffsets.bin (sentinel-guarded)
- `scripts/check.py` — ONE command for every CI gate, with each real exit code in a final table — exists because `pytest | tail` reports tail's status (got wrong 4x across 2 sessions). Never pipe pytest.
- `scripts/handshake.py` — the bidirectional handshake gate: --emit / --check / --status / --release-gate. What decides whether a release may proceed. *(2026-12-21: also `--announce`, which releases a held lap on the owner's word and refuses one of ours that fails its checks, among them a GO without the agreed-changes ledger, TASKS R327; and since protocol v8 §6b the release gate prints every open round and refuses nothing, `docs/architecture.md` §6.3.)*
- `scripts/round_digest.py` — HANDSHAKE-ROUND-DIGEST, using the fork's method (round 15 lap 4)
- `scripts/emit_envelope.py` — transport envelope — HISTORY since 2026-09-13, laps travel by git; writes only with --out outside the repo (2026-10-06)
- `scripts/emit_dependency_contract.py` — generates docs/cyanrip-consumer-contract.md (has --check)
- `scripts/emit_script_language.py` — generates docs/script-language.md (has --check)
- `scripts/emit_ripper_inventory.py` — regenerates the fatal-message inventory + fixture from the newest inbound provider contract. Keyed to THEIR releases, not ours, so it is not part of the version-bump ordering.
- `scripts/mutation_sweep.py` — the weekly mutation sweep (replaced mutmut, 2026-09-05)
- `scripts/pr_steward.py` — a commit's checks: GREEN / FAILED / PENDING / BLOCKED / CANCELLED, read from the ruleset and the API; the steward skill's half
- `scripts/revert_probe.py` — proves a test is not vacuous: applies a revert, runs the named tests, restores, reports detected/VACUOUS/REFUSED/NO EVIDENCE
- `scripts/probe_argv_surface.py` — measures the argv we actually hand the ripper
- `scripts/verify_log_surface.py` — accounts for every line of a ripper log against our parser
- `scripts/tree_lock.py` — guards a tree against concurrent mutating runs
- `scripts/check_bundled_verifier.py` — proves a built AppImage's OWN Python can verify a release attestation (sigstore imports lazily, so nothing else notices)
- `scripts/release_attestation.py` — run by release.yml: picks + checks the attestation bundle the updater will accept, before the release becomes visible
- `scripts/lap_language.py` — CLI: check a handshake lap written in LSL (the fork's lap language)
- `scripts/lap_standing.py` — holds a lap of ours to saying where everything stands and asking the other side to agree, to update its documents and to enforce the same (R449, R460); every check by name
- `scripts/lap_lists.py` — compares a lap of ours with both sides' lists as it is sent: what is open, new, finished, or left out by the fork's last lap (R460)
- `scripts/lap_records.py` — what a lap of ours says of our records: unsettled parity regards, logged closes, their ASKs answered, changed documents, lists read again (R463)
- `scripts/lap_form.py` — holds a lap of either side to the form both share, read from the tables of `lap-format.md` itself: header, sections, keys, words (R463)
- `scripts/lap_sections.py` — what a lap of ours says of itself beside its form: who sent it, whose checker read it, who owns what it raises (R463)
- `scripts/peer_reader.py` — runs the fork's own lap reader and personal-details check on a lap of ours before it is sent (R463)
- `scripts/take_in_lap.py` — takes in a lap of the fork's: refuses a held one, files it byte for byte, checks it, says what it asks (R463)
- `scripts/lap_turn.py` — who released the last lap, and who holds the next, from both sides' published laps
- `scripts/next_round_opener.py` — holds a closing lap of ours to saying that the next round is the provider's to open
- `scripts/emit_roadmap.py` — writes TASKS.md's roadmap block and the pending parity list from the R table (R367)
- `scripts/check_commit_subjects.py` — checks each new commit subject's grammar
- `scripts/check_test_count.py` — refuses a CI run that collected fewer tests than `tests/collected-tests-baseline.txt`
- `scripts/pr_steward_github.py` — reads from the GitHub API what `pr_steward.py` judges
- `scripts/emit_bom.py` — generates bom.cdx.json + DEPENDENCIES.md's full-map block (has --check)
- `scripts/emit_getting_started.py` — writes the README's Getting started section from the packaged guide (KDD-42)
- `scripts/emit_diagrams.py` — draws the guide's and the contributor docs' SVG diagrams (has --check; R314, R316)
- `scripts/build_walkthrough_media.py` — turns a walkthrough run folder into the guide's pictures (KDD-42 W4)
- `scripts/evidence_manifest.py` — checks the evidence manifest, the `evidence` branch and a move (HR-2 §3-§5, §8a)
- `scripts/evidence_move.py` — builds the evidence commit for HR-2's move and its manifest rows
- `scripts/evidence_trees.py` — compares a moved folder's tree with its evidence commit
- `scripts/evidence_file.py` — files an acceptance run's bundle as evidence: stage, verify, redact, count (R16); since 2026-12-19 a signed log that names a home folder, hostname or person is checked first, then filed redacted, its row saying so (R392)
- `scripts/evidence_names.py` — which name each bundle member is filed under (R16)
- `scripts/evidence_fixtures.py` — copies run-evidence files into the test fixtures, and checks them all

The seven rows above `check.py` were the whole of this block until 2026-09-13: 12 of 19 tracked scripts had no row and TEN were not named anywhere in this file — including handshake.py, which runs the protocol Critical rule #12 is built on, and check.py, which CLAUDE.md tells every session to run. §2 (the module map) had a gate and was complete at 150/150; §1, in the same file, had none. A map is only ever wrong by omission: by 2026-10-19 nine more scripts and bommap/ had arrived without a row here, and were added then. The former `cyanrip/` kit (paste text for the encoder-options ask) was retired on 2026-12-19 (TASKS R395); its text is docs/cyanrip-fork.md Part B §3.

**`build/`**

- `build/lock-requirements.sh` — writes every hash-pinned lock with uv: the AppImage's and build/locks/*.lock
- `build/build_appimage.sh` — one-shot build script (calls python-appimage)
- `build/base_image.py` — fetch the Python the AppImage is packed around, signed in to GitHub and checked against its sha256 (TASKS R91)
- `build/make_icon.py` — regenerate the committed app icon (needs an SVG rasterizer — rsvg-convert/Inkscape/ImageMagick/cairosvg; NOT Pillow)
- `build/python-appimage/requirements.txt` — pip deps bundled into the AppImage
- `build/python-appimage/entrypoint.sh` — executable AppRun script (needs .sh extension — T31)
- `build/python-appimage/io.github.rmccann_hub.Platterpus.desktop` — desktop integration
- `build/python-appimage/io.github.rmccann_hub.Platterpus.appdata.xml` — AppStream metainfo → usr/share/metainfo/ (data/ until 2026-12-19, R395)
- `build/python-appimage/io.github.rmccann_hub.Platterpus.png` — committed app icon, 512 px (python-appimage installs it itself)
- `build/python-appimage/README.md` — build-time prerequisites and gotchas

**`tests/`**

- `tests/conftest.py` — session-scoped QApplication fixture; QT_QPA_PLATFORM=offscreen
- `tests/evidence_paths.py` — the one way a test reads run evidence (a fixture), held by test_no_new_evidence_readers.py
- `tests/evidence_guard.py / evidence_population.py` — fail a test that opens an evidence original; keep a sweep's population when evidence moves
- `tests/test_*.py` — one suite per module (run `ls tests/`), incl. test_ctdb_{toc,decode,client,verify,calibrate,diagnose}.py, the deps/parsers/ui/workers suites, and *_script.py smoke tests for the installers

**`src/platterpus/`**

- `src/platterpus/rig_session.sh` — the unattended half of a rig session: every step writes an artifact

---

## 3. Pinned dependency list

**Canonical home: [`DEPENDENCIES.md`](DEPENDENCIES.md)** — the full table (pins,
last-upstream-release dates, licenses, status, replacement plans, the
retirement-review log, and the system tools surfaced via the dependency
subsystem). It is the single source; this section does not reproduce it.

The one architectural point that belongs here, not there: the unmaintained pin
(`musicbrainzngs==0.7.1`) is isolated behind an adapter ABC (§6), so an exact
pin is safe — the adapter, not the GUI, owns the assumption about that
dependency's output shape, and a future swap is a one-file change. (This is
exactly what let the unmaintained previous backend be removed cleanly on 2026-06-30 —
KDD-18: the `RipBackend` ABC (§5) absorbed the whole swap.)

---

## 4. Dependency self-management subsystem (brief P0 #11)

Single subsystem, three resolution tiers. CLAUDE.md Critical Rule #6.

### Decision tree

```
DependencyManager.check_all()
│
├── for each spec in registry.SPECS:
│       probe = spec.check()              # ProbeResult(present, version, location)
│       if probe.present and probe.version >= spec.min_version:
│           report.ok.append(spec)
│       else:
│           report.missing.append((spec, probe))
│
├── classify report.missing by spec.tier_preference:
│       tier_a = [...]   # auto-install eligible
│       tier_b = [...]   # queued-install eligible
│       tier_c = [...]   # manual-prompt only
│
├── if tier_a:
│       show consent dialog listing the auto-installable items
│       on OK: AutoInstaller.install_all(tier_a)
│       failed items spill down into tier_b for retry
│
├── if tier_b:
│       PendingInstallsDialog(items=tier_b) → user clicks Install Selected
│       QueuedInstaller drives the loop
│       failed items spill down into tier_c
│
├── if tier_c:
│       for item in tier_c:
│           ManualInstallDialog(spec=item.spec, probe=item.probe)
│       user copies the search string; closes the dialog
│
└── return final DependencyReport (renders in Tools → Check dependencies)
```

*(Annotation, 2026-07: `check_all()` itself ends at the `DependencyReport`. The
tier-cascade steps sketched below it are executed by the GUI —
`ui/main_window_deps._resolve_missing_unified` — which reuses `AutoInstaller`
and the install dialogs directly; the manager's old `resolve_missing` cascade
was removed as an unused second implementation (audit #33). The tier semantics
are unchanged.)*

### Key properties

- **One registry, no scattered checks.** Adding a new external tool (e.g. a standalone `wavpack` for in-`.wv` art embedding) means appending a `DependencySpec` to `registry.py` — no other code change in `deps/`. (Multi-format shipped 2026-06-26 exactly this way: `ffmpeg` is the single encoder dependency, one registry entry — KDD-22; the `cd-paranoia` cache probe followed as one more, KDD-29.)
- **Tier eligibility is declared, not computed at call time.** Each spec names its preferred tier. The resolver itself doesn't decide tiers — it just executes.
- **Failures cascade downward.** If tier (a) fails (network blip, pipx missing), the item moves to tier (b). If tier (b) also fails, it falls to tier (c). The user always ends up at a working install path or a copyable search string.
- **No surfaced terminal commands** at tier (a) or (b). The subsystem runs them internally and shows progress. Tier (c) is the only place the user sees a literal command — and only inside the copyable text field, never as instructions to paste.
- **Idempotent.** Running `check_all()` twice in a row with no system changes produces an identical report; running it after the user has installed a missing dep reflects that immediately.

---

## 5. `RipBackend` adapter design

ABC (`adapters/rip_backend.py`) plus one concrete implementation — **cyanrip** (`adapters/cyanrip_backend.py`), the sole backend since the previous backend was removed 2026-06-30 (KDD-18). The whole point of the seam is that the GUI never has to know which ripper backs it — which is exactly what let the previous backend be swapped out for cyanrip without touching the GUI layer.

### Interface

*(Original v1 sketch, kept as the record of the seam's first shape. The live
interface in `adapters/rip_backend.py` has grown: `rip()` now takes the full
parameter set — cover art, max retries, `secure_rerip_matches`, `force_overread`,
read-offset override, `RipMetadata`, `disc_track_total`, read speed, `only_tracks`,
`prefer_disc_isrc` — and the ABC adds
capability flags (`self_verifies_encode`, `native_output_formats`,
`supports_offset_detection`) the GUI uses to gate per-backend behavior. A fourth,
`produces_max_compression_flac`, was removed on 2026-10-07 with the FLAC re-compress
it gated.)*

```python
class RipBackend(ABC):
    @abstractmethod
    def list_drives(self) -> list[DriveDescriptor]: ...

    @abstractmethod
    def disc_info(self, drive: str) -> DiscInfo: ...

    @abstractmethod
    def rip(
        self,
        drive: str,
        release_id: str,           # MBID — never an interactive prompt
        output_dir: Path,
        track_template: str,
        unknown: bool = False,
    ) -> RipHandle: ...            # handle exposes cancel() and yields log lines

    @abstractmethod
    def version(self) -> str: ...
```

### Removed: `WhipperHostExportedImpl` (the v1 whipper backend, deleted 2026-06-30)

The original v1 concrete implementation, **deleted 2026-06-30 when whipper was dropped (KDD-18)** — kept here only as the record of how the seam was first filled. It:

- Held a configurable path to the `whipper` binary (default `~/.local/bin/whipper`, overridable in settings).
- Shelled out via `subprocess.run` (for one-shot info commands) or `subprocess.Popen` (for the streaming rip).
- Fed output through the `parsers/` module — never parsed inline in the adapter.
- Returned a `RipHandle` with `.log_lines()` (iterator), `.cancel()`, `.wait() -> int` — the same handle shape `CyanripImpl` uses today.

### `CyanripImpl` — implemented (KDD-18, 2026-06-08/09)

*(Superseded: this section originally reserved the slot without building it — KDD-08.
Built once the previous backend's cd-paranoia >587-offset bug failed real tracks on the BDR-209D.)*

- Implements the `RipBackend` ABC; it is now the **sole** backend (the previous backend removed 2026-06-30), hard-returned by `composition.py`'s `build_backend(cfg)` at startup (KDD-21 moved backend construction out of `app.py`; the `Config.ripper_backend` selector was removed with the previous backend).
- `list_drives()` scans `/dev/sr*` + sysfs (cyanrip has no list command; the scan is backend-independent).
- `disc_info()` runs `cyanrip -I -N` (offline — DiscID/CDDB are computed locally from the TOC) parsed by `parsers/cyanrip_info.py`.
- `rip()` does **not** use `cyanrip -R` (the originally sketched shape): cyanrip always gets `-N` and is fed the GUI's `RipMetadata` via `-a`/`-t` instead — deterministic release, no in-container network, Critical Rule #5 intact. Naming templates translate to `-D`/`-F` schemes.
- Stdout progress parsing and cyanrip-log fidelity parsing both shipped 2026-06-09 (`workers/rip_worker.py`, `parsers/cyanrip_log.py`); hardware parity confirmed — see the KDD-18 amendment.

---

## 6. `MusicBrainzClient` adapter design

ABC plus one concrete implementation. Same pattern: isolate the GUI from `musicbrainzngs`'s eventual retirement.

### Interface

```python
class MusicBrainzClient(ABC):
    @abstractmethod
    def releases_by_disc_id(self, disc_id: str) -> list[ReleaseSummary]: ...

    @abstractmethod
    def releases_by_toc(self, toc: TocSignature) -> list[ReleaseSummary]: ...

    @abstractmethod
    def release_by_mbid(self, mbid: str) -> ReleaseDetail: ...

    @abstractmethod
    def set_user_agent(self, app: str, version: str, contact: str) -> None: ...
```

`set_user_agent` is mandatory — MusicBrainz rate-limits unidentified clients.

### v1 implementation: `MusicBrainzNgsImpl`

- Wraps `musicbrainzngs`. Calls `musicbrainzngs.set_useragent(...)` at construction.
- Each query catches `musicbrainzngs.WebServiceError` and reraises as a project exception (`MusicBrainzQueryError`) so callers don't import the third-party exception type.
- Honors MB's 1 req/sec rate limit by relying on `musicbrainzngs`'s built-in throttling.

### Future: `RequestsJsonImpl`

For when `musicbrainzngs` finally bitrots. Same ABC, backed by `requests` against `https://musicbrainz.org/ws/2/...?fmt=json`. The risk is rate-limit handling — `musicbrainzngs` does it for us; with raw `requests` we'd add our own token-bucket. This is well-known territory.

---

## 7. Distribution strategy

### Primary: AppImage via `python-appimage`

CLAUDE.md Critical Rule #2: `python-appimage` is the builder. `appimage-builder` requires an explicit user OK to even consider.

#### What the AppImage contains

- A CPython 3.14 interpreter (provided by `python-appimage`'s manylinux base; `PLATTERPUS_PYTHON_VERSION` in `build/build_appimage.sh` defaults to it; 3.12 until 2026-11-02, KDD-46).
- All Python runtime deps from `build/python-appimage/requirements.txt` (PySide6, musicbrainzngs, tomli-w, cryptography, sigstore, numpy), installed from the hash-pinned `requirements.lock` beside it.
- The `platterpus` package source.
- Desktop integration metadata: the `.desktop` file, the AppStream file (`usr/share/metainfo/`) and the icon at seven sizes, 16 to 512 px (TASKS R395; `docs/architecture.md` §6.1 has the table of what python-appimage puts where).

#### What the AppImage does NOT contain

- The ripper (`cyanrip`), `flac`, `metaflac`, `cd-paranoia` — these are user-system deps (host-exported from the Distrobox container), surfaced through the dependency subsystem; so is the host's `ffmpeg`, which the wizard does not provide. (`libdiscid` was confirmed unnecessary — KDD-06.)
- The Distrobox container — that's the user's responsibility, documented in `README.md`.

#### Build script shape

`build/build_appimage.sh` (the sole recipe — used identically by local builds,
`appimage.yml`, and `release.yml`) runs these stages; see the script itself for
the authoritative detail:

1. **Preflight** — requires `python3` + the `build` and `python_appimage` modules; pins `SOURCE_DATE_EPOCH` to the HEAD commit time for reproducible builds; stamps a temporary `_build.py` with the git build fingerprint.
2. **Wheel build** — `python3 -m build --wheel`, then exports `PIP_FIND_LINKS` so python-appimage installs the local wheel, and downloads every third-party dependency `requirements.lock` names with `pip --require-hashes` into a wheelhouse for the bundled interpreter (the build refuses a lock resolved for another Python).
3. **AppImage build** — `python3 -m python_appimage build app build/python-appimage` (recipe dir carries the requirements, entrypoint, desktop file, AppStream file and icon; its `usr/` tree of smaller icons goes in as `--extra-data`), with `appimagetool` pinned by sha256, renamed to `platterpus-<arch>.AppImage` at repo root.
4. **Check, then zsync re-pack** — unpacks it, checks it carries the desktop file, the AppStream file and every icon and not the base Python's AppStream entry (`check_desktop_files`), then re-packs with `appimagetool` to embed the AppImage update-information (KDD-17b) and emits the `.zsync` when `zsyncmake` is present.

`build/python-appimage/requirements.txt` lists the bundle's dependencies as python-appimage installs them, one line at a time through a shell (so `~=` and `==` pins, never `<` or `>`); `build/python-appimage/requirements.lock`, written by `build/lock-requirements.sh`, pins each one by hash, and is what the build installs (`docs/architecture.md` §6).

`build/python-appimage/entrypoint.sh` is the AppImage's `AppRun` script, kept as close to the python-appimage default as possible.

### Secondary: `pipx`-installable wheel

`pyproject.toml` declares the package with a `platterpus = "platterpus.__main__:main"` console-script entry point. Users on distros where AppImage is awkward can do:

```
pipx install platterpus
```

(The wheel is published to PyPI automatically on each tagged release via Trusted Publishing — `pipx install platterpus` is live; the entry point also makes `pipx install ./` from a checkout work for dev.)

### Not in scope (yet)

- Flatpak: disqualified by the brief — the sandbox cannot reliably reach the host-exported ripper in `~/.local/bin/` (cyanrip today; the previous backend when this was written).
- Snap: same sandbox concerns; not worth the cost.
- Native RPM/DEB: out of scope per brief; revisit only if users demand it.

---

## 8. Key design decisions and rationale

The "why is it like this?" changelog. Read this before changing architecture.

### KDD status

Each decision below, by number and heading, and where it stands, read from the decisions themselves on 2026-12-20 (TASKS R234). **In force**: it stands as written, apart from a correction of fact its body records. **Amended**: it stands, changed in part by a dated amendment in its own body or by the later KDD the last column names. **Superseded**: it no longer holds, and the last column names what replaced it; its body stays as the record of what was decided. A change that adds or amends a KDD updates its row here, and `tests/test_planning_kdd_table.py` fails when the table and the headings disagree.

| KDD | Decision | Status | Superseded or amended by |
|---|---|---|---|
| KDD-01 | PySide6, not PyQt6 | in force | — |
| KDD-02 | Bypass whipper's TTY prompt, never drive it with pexpect | amended | KDD-18: cyanrip, run with `-N` and fed our tags, replaces the old ripper's `--release-id`; the principle stands |
| KDD-03 | One DependencyManager, not scattered `shutil.which()` calls | in force | — |
| KDD-04 | `QThread`s, not asyncio | in force | — |
| KDD-05 | `tomllib` for reads, `tomli-w` for writes | in force | — |
| KDD-06 | `libdiscid` may not be needed on the host | in force | — (resolved 2026-05-29: not needed on the host) |
| KDD-07 | AppImage carries the GUI only, not whipper | amended | KDD-18: it applies unchanged to cyanrip |
| KDD-08 | Reserve, don't pre-build, the alternate adapter implementations | in force | — |
| KDD-09 | Tests live alongside the package, not inside it | in force | — |
| KDD-10 | License: GPL-3.0-only (decided 2026-05-30) | amended | its own amendment of 2026-07-02: the SPDX `license` field replaced the classifier |
| KDD-11 | Rip log: EAC-equivalent archival content, weaker integrity | amended | KDD-18 (cyanrip's log, signed `Log FUN512:`); KDD-28 refines its "weaker integrity" |
| KDD-12 | AccurateRip + CTDB scope, corrected from the brief | amended | KDD-51: CTDB submission is in scope; its own correction of 2026-10-26, answered 2026-12-27 |
| KDD-13 | EAC bit-perfect settings audit | amended | KDD-18 (its rows corrected for cyanrip), KDD-28, KDD-29; its own flag correction of 2026-08-19 |
| KDD-14 | CTDB integration: verify (Python), then repair (wrap `ctdb-cli`; shipping TBD) | amended | KDD-47: repair is built natively, superseding Phase 2's `ctdb-cli`; KDD-51: submission is in scope |
| KDD-15 | Drive setup wizard writes `whipper.conf` (via whipper's own commands) | superseded | KDD-18: the offset is the GUI's own, sent as `-s`, and the old ripper's config file is never written |
| KDD-16 | CTDB verify is built **clean-room** from the LGPL reference (no GPLv2 port) | in force | — (its correction of 2026-11-11: CUETools is GPL-2.0-or-later; the decision stands) |
| KDD-17 | Zero-CLI distribution: self-integrating + self-updating AppImage + GUI first-run host wizard | amended | its own amendment of 2026-06-10: the update is downloaded and installed in-app |
| KDD-18 | cyanrip is the ripping backend (whipper fully removed); never fork | amended | its own amendment of 2026-06-30 (the old backend removed); KDD-32 and KDD-33 supersede its "never fork" |
| KDD-19 | Decompose `MainWindow` via mixins, not collaborator objects (decided 2026-06-13) | in force | — |
| KDD-20 | Documentation currency is enforced via an autoloaded anchor + checklist + CI backstop (decided 2026-06-20) | in force | — |
| KDD-21 | Behaviour-preserving refactor: shared composition root, step-engine module, and one worker-thread helper (decided 2026-06-22) | in force | — |
| KDD-22 | Multi-format output via a transcode-always model; FLAC is the master, not the only format (decided 2026-06-26) | in force | — |
| KDD-23 | Drive-profile ledger is a record/display/guard layer, NOT a second offset authority (decided 2026-06-29) | amended | its own amendment of 2026-11-13: the ledger is now the offset authority, per drive, which reverses its title |
| KDD-24 | Tracker-log acceptance is out of scope (cyanrip), by design, not by gap (decided 2026-07, research session) | in force | — (KDD-36 says it does not reverse it) |
| KDD-25 | Cache-defeat is reported as attempted, not measured (decided 2026-07, research session) | superseded | KDD-29: the cache-defeat verdict is measured |
| KDD-26 | Update authenticity: offline-key minisign signing, verified fail-closed (decided 2026-07-21) | superseded | KDD-37 D9: signing is never armed; the code was removed on 2026-11-25 |
| KDD-27 | An offset-variant AccurateRip match is NOT proof of a reproducible read; re-read by default (decided 2026-07-23 as opt-in, default flipped 2026-09-24) | amended | its own amendments of 2026-09-24 (the re-read is on by default) and 2026-09-28 (which read the auto-fix keeps) |
| KDD-28 | Log integrity checksum: equal-or-stronger than EAC's, honestly labelled ours (decided 2026-07-24) | in force | — |
| KDD-29 | Measured cache-defeat verdict via `cd-paranoia -A` (decided 2026-07-24) | in force | — |
| KDD-30 | EAC-style Test & Copy = surface cyanrip's `-Z` convergence (decided 2026-07-24) | amended | its own two amendments of 2026-07-26 |
| KDD-31 | Read offset: confirm on the user's unit via AccurateRip, not a from-scratch Key-Disc finder (decided 2026-07-24) | amended | KDD-37 D8 and KDD-50: cyanrip's `-f` finds the offset of a drive the list lacks, the finder this deferred |
| KDD-32 | INDEX 00 pre-gap + the cyanrip soft-fork as the committed upstream-fix mechanism (decided 2026-07-24) | in force | — |
| KDD-33 | The setup wizard installs the pinned fork; "which build" is a first-class, tri-state, user-visible fact (decided 2026-08-03) | in force | — |
| KDD-34 | A moving dependency pin gets a terminal install path, and provenance is derived from content rather than from a build tag (decided 2026-08-03) | in force | — |
| KDD-35 | A version number is a claim about the field, not about CI (decided 2026-08-19) | amended | its own amendments, 2026-08-21 to 2026-12-09 (the bars, and the versions they unlock); the ladder is `docs/testing.md` §5B |
| KDD-36 | Our log is the long-term goal; the EAC log is a faithful, unforged compatibility artifact (decided 2026-09-21) | in force | — |
| KDD-37 | Fifteen maintainer rulings on product, release and seam questions (decided 2026-09-25) | amended | its own amendment of 2026-11-25 to D9: the dormant verify side was removed |
| KDD-38 | Four rulings from the property-test sweep (decided 2026-09-25) | in force | — |
| KDD-39 | Configuration audit: tier T3, and what was applied, held and left (decided 2026-09-28) | amended | KDD-40 (a correction), KDD-41 (A12 applied), KDD-43 (rulesets on `main`), KDD-45 (A2, A4 and half of A5 applied) |
| KDD-40 | Configuration re-check: T3 reconfirmed, four applied, two more held (decided 2026-09-29) | amended | KDD-43: rulesets on `main`, which it said not to re-propose |
| KDD-41 | Eight rulings on the ranked open list, and C3 lifted for three CI changes (decided 2026-10-05) | in force | — |
| KDD-42 | The 0.7.100 getting-started walkthrough: stills and short loops, shot by a script (decided 2026-10-06) | in force | — |
| KDD-43 | Repository rulesets on `main` and on `v*` tags (decided 2026-10-12) | amended | its own amendment of 2026-10-12 (five more settings); KDD-45 (the annotated tag, the Dependabot ignores) |
| KDD-44 | Remove an email address from the commit metadata, and resolve old IDs through a map (decided and done 2026-10-12) | amended | its own amendments of 2026-12-19 (the home paths come out of `main`'s files) and 2026-12-21 (the `evidence` half withdrawn) |
| KDD-45 | The review of 2026-10-27 answered, and C3's held amendments brought up to date (decided 2026-10-27) | in force | — |
| KDD-46 | Python 3.12 is the floor, and numpy moves to 2.5 (decided 2026-11-02) | in force | — |
| KDD-47 | CTDB repair is built natively, and round 38 stays open until tracks 3 and 5 are resolved (decided 2026-11-04) | amended | its own amendments of 2026-11-05 (no button) and 2026-11-16 (the EAC-compatible log) |
| KDD-48 | Derived formats may grow beyond MP3, WavPack and WAV; one drive at a time; AccurateRip submission stays deferred (decided 2026-11-25) | amended | its own amendment of 2026-12-27: what a submission would hold is built, and nothing sends it |
| KDD-49 | The setup wizard builds the approved build as the fork's manifest says, `-Ddeclare_released=true` included (decided 2026-11-25) | in force | — |
| KDD-50 | Set up drive measures the offset with cyanrip's `-f`: by itself only for a drive with no offset, saved only when two tracks agree (decided 2026-11-25) | in force | — |
| KDD-51 | CTDB submission is in scope, gated on the CTDB server accepting our client; amends KDD-12 and KDD-14 (decided 2026-12-09) | amended | its own amendment of 2026-12-16 |
| KDD-52 | Checkpoints: a release proven good is frozen on a locked branch, ours and the fork's (decided 2026-12-12) | in force | — |
| KDD-53 | We cannot test the drives we do not have, so every rip reports enough for a stranger's drive to teach us; we fix what we know (decided 2026-12-21) | in force | — |
| KDD-54 | Everything Platterpus generates goes in one folder, `Downloads/output-platterpus`, shared with the cyanrip fork's tools; the music is never removed (decided 2026-12-26) | amended | its own amendments: of 2026-12-27, the log of problems is kept in the standard place as well; of 2026-12-28, the folder is output only, and the app's logs and histories are in the state folder |
| KDD-55 | The read, the music file and the submission each have their own proof (decided 2026-12-28) | in force | — |

### KDD-01 — PySide6, not PyQt6

PySide6 is LGPL-3.0; PyQt6 is GPL-3.0 (or paid commercial). PySide6 lets the project stay license-flexible — it can be redistributed inside an AppImage without forcing the whole codebase to GPL. PySide6 is the official Qt-for-Python binding (maintained by The Qt Company), which means release cadence tracks Qt itself. Brief Appendix A also names PySide6.

**Addendum (2026-07, landscape-doc cross-check):** a 2026 Linux GUI-framework landscape review frames GTK4/Libadwaita as "the modern paradigm" for Linux desktop apps. That doesn't move this decision — it's a recorded, still-valid choice, not an oversight. The project's primary target is **Bazzite + KDE Plasma 6** (CLAUDE.md "Project"), where **Qt is the native toolkit**; GTK4/Libadwaita is GNOME's native choice, not KDE's, so it would be the *off-paradigm* pick for this project's actual desktop. PySide6's LGPL-3.0 licensing (vs. PyQt6's GPL-3.0/commercial split) is what keeps the AppImage freely redistributable without forcing a GPL binding choice on the project — a separate axis from the project's own GPL-3.0-only *license* (KDD-10, a values call, not a toolkit constraint). Qt/PySide6 stands.

### KDD-02 — Bypass whipper's TTY prompt, never drive it with pexpect

Critical Rule #5. We obtain the MBID via `MusicBrainzClient` (a real adapter, with the option to swap the implementation), then invoke `whipper cd rip --release-id <MBID>`. Whipper sees a single deterministic answer and never opens a prompt. pexpect would couple us to whipper's prompt text, which is exactly the kind of "subprocess output detail" CLAUDE.md tells us not to depend on.

*(cyanrip-era note, 2026-07: the principle is unchanged, the mechanism evolved — cyanrip runs with `-N` (its MB lookup disabled entirely) and is fed the GUI's already-fetched, user-edited tags via `-a`/`-t`, so no prompt can ever surface — see §5 and KDD-18.)*

### KDD-03 — One DependencyManager, not scattered `shutil.which()` calls

Critical Rule #6. Every dependency check, install path, and minimum-version constraint lives in `deps/registry.py` as a declarative `DependencySpec`. Adding a new dep (MP3 encoder later, or anything else) is one entry in the registry — no other code changes. This survives drive-by edits and prevents the "the second place I needed it I just added a `which` call" drift.

### KDD-04 — `QThread`s, not asyncio

PySide6 has Qt's QThread/signal/slot model built in. Mixing asyncio with Qt's event loop requires `qasync` and adds another non-stdlib runtime concern. For an app with two background operations (rip, MB query), explicit `QThread`s are simpler and more readable for the project's stated maintainer profile.

### KDD-05 — `tomllib` for reads, `tomli-w` for writes

Python 3.11+ has `tomllib` in stdlib but it's read-only. `tomli-w` is the minimal, MIT-licensed companion writer. Avoids `tomlkit` (heavier, designed to preserve comments — overkill for a small config we own).

### KDD-06 — `libdiscid` may not be needed on the host

`musicbrainzngs` *can* compute a disc ID from `/dev/sr0` directly via `libdiscid`, but our flow doesn't need that: whipper (inside the Distrobox container) already computes the disc ID and exposes it via `whipper cd info`. We pass that disc ID into `MusicBrainzClient.releases_by_disc_id(...)`, which is a pure HTTP call — no `libdiscid` required on the host.

If this assumption holds, the dependency subsystem can downgrade `libdiscid` from tier (c) to "not actually required." Confirm during the first end-to-end smoke test (T21). If it turns out we do need it, it stays in tier (c) — `rpm-ostree install + reboot` is genuinely user-judgment territory and that's exactly what tier (c) exists for.

**RESOLVED (T32, 2026-05-29):** the assumption holds. A full real-hardware rip on Bazzite ran start-to-finish with **no libdiscid on the host** — whipper (inside the `ripping` container) computed the disc ID, the GUI read it from `whipper cd info` (and salvaged it from the partial output on unknown discs), and passed it to MusicBrainz over plain HTTP. `libdiscid` is **not** a host requirement and was never added to the registry.

### KDD-07 — AppImage carries the GUI only, not whipper

AppImages are unsandboxed, so calling `~/.local/bin/whipper` from inside one works. But bundling whipper into the AppImage would (a) duplicate what's already installed via Distrobox, (b) silently sidestep the host-exported binary the user has configured, and (c) violate Critical Rule #3 ("does not try to install or update whipper itself"). The AppImage ships the GUI; the user's existing Distrobox `ripping` container ships whipper. The README spells this out as a prerequisite.

*(cyanrip-era note, 2026-07: applies unchanged with `whipper` → `cyanrip` — the AppImage still carries the GUI only; the ripper lives in the `ripping` container behind `~/.local/bin/cyanrip` — KDD-18.)*

### KDD-08 — Reserve, don't pre-build, the alternate adapter implementations

`RipBackend` and `MusicBrainzClient` are ABCs, and the brief calls out future alternatives (`cyanrip`, raw `requests`). v1 did not create empty `CyanripImpl` or `RequestsJsonImpl` skeletons — they would have been dead code. The ABC shapes are documented above so when retirement happens, the new impl can be added in focused PRs. CLAUDE.md's "no half-finished implementations" rule. *(This played out as designed: `CyanripImpl` was added post-v0.1.0 once a real whipper bug created the need — KDD-18 — without touching the GUI layer. `RequestsJsonImpl` remains reserved.)*

### KDD-09 — Tests live alongside the package, not inside it

`tests/` at repo root, not `src/platterpus/tests/`. The package shipped to end-users contains no test code or fixtures. pytest discovers via `tests/` directly.

### KDD-10 — License: GPL-3.0-only (decided 2026-05-30)

**Resolved.** The project is licensed **GPL-3.0-only** (canonical text in `LICENSE`).

Rationale: it's the natural fit for a Linux EAC successor — it aligns with the GPL CD-ripping ecosystem we build on (whipper GPL-3, cdparanoia, CUETools) and keeps the tool and any forks free software. No dependency forced the choice (it was a values call): PySide6 is imported under its LGPL-3 option, `musicbrainzngs` is BSD-2-Clause, `tomli-w` is MIT, and whipper / the future `ctdb-cli` are invoked as **subprocesses** (no linking), so their GPL never reaches into our code. `python-appimage` is GPL-3 but is a build tool, not part of the shipped runtime.

Metadata: declared as a **PEP 639 SPDX expression** — `license = "GPL-3.0-only"` + `license-files = ["LICENSE"]` in `pyproject.toml`, with `setuptools>=77` in the build requires (Metadata-Version 2.4). *(Amended 2026-07-02: this replaced the old `License :: OSI Approved …` **classifier**. The classifier approach was chosen in 2026-05 for build-robustness while PEP 639 was new, but setuptools now warns on the classifier and the SPDX form is the standard — so the migration was made and the classifier dropped.)* setuptools bundles the root `LICENSE` into the wheel via `license-files`.

### KDD-11 — Rip log: EAC-equivalent archival content, weaker integrity

Whipper's YAML-structured rip log captures every field EAC captures that bears on archival quality (drive, read offset, cache defeat, per-track CRCs, AccurateRip v1+v2 confidence). The `RippingInfo` sub-record on `RipLog` is shaped specifically to mirror EAC's archival header so the GUI can render the same "Rip details" panel a user gets from EAC.

The one real gap is **log integrity**: EAC signs its log with a checksum that CTDB and forum communities recognize as a tamper-evidence signal. Whipper writes a plain SHA-256 of the file contents, which is weaker forensically. This is not actionable from the GUI side — closing it would require whipper itself to implement an EAC-equivalent scheme. Documented for users in `docs/eac-parity.md`.

See `docs/eac-parity.md` for the full side-by-side. The comparison is anchored on a real upstream whipper test fixture (`tests/fixtures/rip_log_real_whipper_0_7.log`, renamed `rip_log_legacy_format.log` on 2026-09-24) and a representative EAC v1.6 log (`tests/fixtures/rip_log_eac_reference.log`, hand-authored to match Hydrogenaudio/CueTools documentation).

*(cyanrip-era note, 2026-07: the description above is the whipper-era record. Since whipper's removal (KDD-18) the comparison doc compares **cyanrip** vs EAC — cyanrip signs its log with `Log FUN512:` rather than whipper's plain SHA-256, and the doc anchors on the EAC fixture + the cyanrip parser. The decision itself — EAC-equivalent archival content, weaker integrity, never forge an EAC signature — stands.)*

### KDD-12 — AccurateRip + CTDB scope, corrected from the brief

The brief lists "AccurateRip submission" and "CTDB verification" as confirmed Linux ecosystem gaps and pushes both out of scope. After researching the current state (chat log 2026-05-28), the framing was sharpened — the original wording was both too pessimistic about what's actually possible and conflated technical and policy constraints.

- **AccurateRip verification (reading):** supported on Linux today and **already a delivered feature of this project**. Whipper queries AccurateRip during every rip; the rip log carries per-track v1/v2 confidence; our `parsers/rip_log.py` extracts them; `ui/rip_progress.py` renders them. Cyanrip, fre:ac, and Python Audio Tools also support reading. Not a gap.

- **AccurateRip submission (writing):** technically possible, but the AccurateRip operators accept submissions only from EAC and dBpoweramp (community-trust gate to prevent database pollution). A Linux tool implementing the upload protocol would have its entries rejected. Stays out of scope — but for *policy* reasons, not technical ones.

- **CTDB verification (reading):** technically possible on Linux but unimplemented anywhere. The CueTools Database server is LGPL'd; the reference client is on GitHub (`gchudov/cuetools.net`). The protocol is derivable from that code. CueTools.net itself is Windows-only (.NET Framework 4.7, no Mono support documented), but the protocol it speaks isn't. **Moved from "out of scope" to P1 backlog** as a real but bounded engineering opportunity (~200-400 lines for a Python client + UI hookup).

- **CTDB submission:** likely subject to the same trust-gate as AccurateRip submission. Stays out of scope. **Amended 2026-12-09 by KDD-51:** in scope, gated on the CTDB server accepting our client (*"If we can do we should"*).

- **CTDB repair (parity):** confirmed **in scope** (user request, 2026-05-30). The unique capability beyond verification — reconstructing corrupted samples in a damaged rip from a downloaded recovery record. See **KDD-14** for the phased plan and the decision to *wrap* `ctdb-cli` rather than reimplement the erasure coding.

The practical takeaway: archival verification on Linux is already solid — AccurateRip is wired through and visible in the GUI. Adding CTDB as a second verification path is post-v1 work whose cost is manageable.

**Correction 2026-10-26 (the EAC parity plan of record, row 14): the AccurateRip-submission bullet is unverified.** It cites no source. It rests on the 2026-05-28 chat log (`ad43679d`), and `git log -S` finds no committed document that gives one; `docs/archive/upstream-modification-investigation.md` (`3710cb0d`) repeats it. AccurateRip's own pages, read 2026-10-26, say less and partly otherwise: its list of compatible programs (`http://www.accuraterip.com/software.htm`) names five, dBpoweramp, Exact Audio Copy, Rip, XLD and Songbook, the last three for the Mac, so "only EAC and dBpoweramp" is wrong as stated; none of the five runs on Linux; and neither page says whether a submission from a program not on the list is refused. Its home page says access is "free for non-commercial usage, commercial usage is restricted to prior agreement". Whether AccurateRip accepts submissions from a program it has not listed is open (TASKS R52); if it does not, that is not ours to change. The CTDB-submission bullet ("likely subject to the same trust-gate") was never checked either, and EAC's CTDB plugin does submit (`output_reference/EAC_flac/eac_baseline_police_classics.log:258`, "has been submitted"). The bullets above stay as written.

**Answered 2026-12-27, from a primary source the cyanrip fork found and we read ourselves.** Asked on 2025-04-13 for a Linux program that can submit, AccurateRip's maintainer (Spoon, the dBpoweramp forum's administrator) replied: *"Only EAC and dbpoweramp can submit to accuraterip."* (`https://forum.dbpoweramp.com/forum/dbpoweramp/cd-ripper/331574-native-linux-program-that-supports-submitting-to-accuraterip-ctdb-or-similar`). AccurateRip's own *3rd Party Access* page (`http://www.accuraterip.com/3rdparty-access.htm`) says access by a third-party program "requires prior agreement" and is "restricted to approved programs". So the bullet was right about who may submit, though it named no source, and the list of five programs is of those that read the database. A submission of ours would need AccurateRip's agreement; it is not something we can build our way to.

### KDD-13 — EAC bit-perfect settings audit

We benchmark our defaults and exposed settings against the widely-cited "Perfect CD ripping to FLAC with Exact Audio Copy" guide (flemmingss.com), which represents the community gold standard for bit-perfect archival rips on Windows.

**Matches (already in scope or delivered):**

*(Table originally written when whipper was the reference backend; whipper was fully removed 2026-06-30 and cyanrip is now the sole backend — KDD-18. Rows below are corrected where cyanrip's behavior actually differs from whipper's; unmarked rows describe a property whipper had that cyanrip also has.)*

| EAC setting | Our path |
|---|---|
| Secure mode + Accurate Stream | cyanrip's extraction engine is libcdio-paranoia (cd-paranoia), always run at its most secure/paranoid setting |
| Drive caches audio data → defeat | **Corrected, then measurable (KDD-29):** cyanrip has no cache-defeat flag and emits no cache line; libcdio-paranoia *attempts* cache defeat every rip (readahead exhaustion + FUA where supported), best-effort. We now **measure** the verdict with `cd-paranoia -A` (libcdio's copy of cyanrip's own engine) via Set up drive → Analyze cache, recorded per drive and folded into the EAC-compatible log — a *measured* Yes/No instead of "(unknown)". Still never forged: an inconclusive probe stays "(unknown)" (**KDD-25** honesty rule holds). The independent anti-cache guarantee (AccurateRip/CTDB consensus + `-Z` re-reads) remains. |
| Read offset calibration | The offset comes from the bundled AccurateRip drive list (auto-filled by drive model), from cyanrip's own finder (`cyanrip -f` on a disc AccurateRip knows, read by `parsers/cyanrip_offset_search.py`; TASKS R150), or by hand in the drive-setup wizard, and is fed to cyanrip as `-s` (KDD-15/KDD-18/KDD-23). `whipper drive analyze`/`offset find` are gone. |
| Use AccurateRip | cyanrip queries AR every rip; we render results in rip-progress (KDD-12) |
| Error recovery quality: High | cdparanoia is always at maximum |
| No normalize | whipper does not normalize; bit-perfect intact |
| FLAC `--verify` | **Corrected:** cyanrip has no `--verify` flag itself. Bit-perfect reversibility instead comes from libcdio-paranoia's own read-verify plus an optional post-rip `flac --test` decode-check (`adapters/flac_verify.py`, `flac_verify.py`'s `verify_flac_files()`), gated on `RipBackend.self_verifies_encode()`. |
| Status report (.log) after rip | whipper writes; our parser captures |
| Checksum on status report | SHA-256 — equal integrity strength to EAC's and openly verifiable; we don't reproduce EAC's *provenance* signature (KDD-11 as refined by **KDD-28**) |
| Gap detection (Secure) | **Corrected:** cyanrip does not use cdrdao. It performs no subchannel INDEX-00 pre-gap *detection*, so it emits no EAC-style `INDEX 00` cue metadata — but the *audio* itself is still handled the EAC-matching way (append/merge-to-previous), confirmed byte-for-byte on 12/14 real tracks; see `docs/eac-parity.md`. This is a cue-metadata gap, not an audio gap. |
| Track/Disc filename template | configurable in Settings dialog |
| Detect drive features auto-test | **Corrected:** no equivalent under cyanrip — there is no drive-feature auto-test; drive facts come from the AccurateRip list + the drive-profile ledger (KDD-23). |
| CUETools DB metadata plugin | We use MusicBrainz; CTDB verify (P1) + parity repair (in scope) — KDD-12, KDD-14 |

**Out of scope by design (not a gap):** tracker (RED/OPS/Orpheus) log acceptance. See **KDD-24**.

**Upstream-locked (whipper hardcodes, can't expose from our GUI):**

- **FLAC compression level.** EAC guide specifies `-8 --best`; whipper hardcodes `flac --silent --verify -o … -f …` with no compression flag, so flac defaults to `-5`. Compression level is purely a file-size tradeoff — archival quality is identical at any level because of `--verify`. **Backend-specific (verified 2026-06-23):** this is a **whipper-only** gap — **cyanrip already encodes FLAC at *maximum* compression** (its README states "always uses maximum compression", and it sets libavcodec's `compression_level` explicitly per output format rather than leaving FFmpeg's default of 5), and it exposes no level flag. So nothing is exposable/needed for cyanrip. **Closed for whipper (2026-06-23)** with an *optional post-rip re-encode* (`flac -8 -e -p --verify`, off by default): the `flac_recompress.py` adapter, gated on `RipBackend.produces_max_compression_flac()` (False for whipper → runs; True for cyanrip → skipped). Lossless and verified, atomic per-file swap-in, tags + art preserved; surfaced as the "Re-compress FLACs" Settings toggle. (`-e`/`-p` were added to the flag set the same day — they add exhaustive encode-time search at *zero decode-time cost*, the only cost the maintainer cared about for mobile playback.) **Removed 2026-10-07** (maintainer ruling): with cyanrip the sole backend (KDD-18) the re-encode could never run, so the toggle, `recompress_flac_after_rip`, the `flac_recompress.py` adapter, the `produces_max_compression_flac()` capability and the report's re-compress keys (schema v33) went together.

**Linux ecosystem gaps (not actionable):**

- **C2 error pointers.** Whipper does not use them; cdparanoia is the Linux secure-read primitive instead. *Reframed 2026-06-23:* the brief called this a Linux "gap," but the archived EAC archival guide ([docs/archive/archival-extraction-guide-2026-06.md](docs/archive/archival-extraction-guide-2026-06.md)) recommends **disabling C2 even on drives that support it** (many falsely report success while dropping C2 errors) and relying on software re-read. So our cdparanoia-only path is *aligned with archival best practice*, not behind it — this is a non-issue, not a gap.
- **EAC-style *signed* log checksum.** We never reproduce EAC's Rijndael-obfuscated *provenance* signature (forgery). Our own log now carries an openly-verifiable SHA-256 that is *equal-or-stronger for integrity* — see **KDD-28** (refines KDD-11).
- **CUETools DB metadata plugin** (write side of CTDB). KDD-12 puts CTDB *verification* in P1; submission stays out of scope.
- **Sending to AccurateRip.** Policy-blocked by AR's operators; KDD-12. What would be sent is written in each rip's report (TASKS R459).

**Surfacing gaps (added to P1 backlog):**

EAC exposes a handful of toggles that whipper *also* supports via CLI flags but that we hadn't surfaced. The audit identified five — each is a small Config field + Settings widget + `RipParameters` plumb-through:

1. Cover art mode (`-C`)
2. Force overread (`-x`) — **whipper's spelling; see the correction below**
3. Max retries (`-r`)
4. Keep going on track failure (`-k`)
5. Continue on CD-R (`--cdr`)

These are listed under "P1 — EAC bit-perfect parity gaps" (once in TASKS.md, now in `docs/archive/tasks-closed-to-2026-11-16.md`) and should land before the AppImage's first public release so users coming from EAC find the controls they expect.

*(Resolution, 2026-07: all five shipped 2026-05-29/30. Force-overread, keep-going, and CD-R were whipper-only flags and were retired with whipper on 2026-06-30 (KDD-18); re-opening any of them is a fresh cyanrip task per TASKS.)*

> **Flag correction, 2026-08-19 — read this before acting on the list above.**
> The `-x` in item 2 is **whipper's** `--force-overread`, and whipper has been
> gone since KDD-18. It is not cyanrip's. Three different things have worn that
> spelling, and mistaking them costs a hardware session:
>
> | flag | tool | what it does |
> |---|---|---|
> | `-x` / `--force-overread` | **whipper** (retired) | overread — the item above |
> | `-O` | **cyanrip** (upstream + fork) | overread — **⚠ hangs the Pioneer BDR-209D**, measured 2026-07-22 |
> | `-x` / `--cache-probe` | **the cyanrip fork only** | measures the drive's readback cache **and then rips the whole disc** — measured 2026-08-19; it is not a cheap probe. Single home: `docs/dependency-contracts.md` |
>
> An earlier version of this line said re-opening overread meant *"`-x` overread"* —
> when cyanrip's overread flag is `-O`,
> as a cyanrip task, which reads as an instruction to send cyanrip a flag that
> would abort every rip — and the sentence sat one screen from a table that says
> so. The single home for this is `docs/dependency-contracts.md`; it is repeated
> here only because this paragraph is where somebody re-opening the task would
> start, and a pointer at the bottom of a page nobody reaches is not a fix.

**Addendum (2026-06-28, EAC-parity follow-up) — marginal-disc convergence + verification-trust UX:**

- **`secure_rerip_matches` (cyanrip `-Z N`).** A sixth, **cyanrip-only** rip setting in the same plumb-through shape (Config field → `RipParameters` → backend ABC `rip()` → cyanrip `_build_rip_argv`; whipper accepts and ignores it). It re-rips a track until N reads' checksums agree, so a marginal disc's near-miss (the Track-3-class gap vs the AccurateRip consensus) converges to the bit-perfect result. Off by default; greyed out under whipper, which has no equivalent flag. This is the lighter, no-new-dependency answer to a Track-3-class near-miss; the heavier CUETools/CTDB *repair* path stays deferred (see [docs/eac-parity.md](docs/eac-parity.md)). *Hardware-gated:* the argv/plumbing is unit-tested, but the convergence effect needs a real marginal-disc run on the BDR-209D.
- **One verification-trust definition across every surface.** "Is this track AccurateRip-verified?" is now decided in exactly one place — `parsers/rip_log.accuraterip_is_match` / `track_accuraterip_verified` (**confidence ≥ 1**, format-agnostic, can only under-claim) — used by the results-pane verdict banner, the disc-info panel, the status-line fidelity summary, and the EAC-style log renderer. This fixed a real bug where the disc panel string-matched "exact match" and so under-counted cyanrip rips (cyanrip writes "accurately ripped, confidence N", no "exact match" substring). The trust signals (AccurateRip + CTDB) are surfaced prominently via the colour-coded verdict banner; an EAC-signed log is deliberately **not** pursued (provenance forgery — see the feasibility doc).

**Verification needed — ANSWERED by T32 (2026-05-29):**

- **Does whipper emit a `.cue` sheet alongside the FLACs?** Yes. A real rip wrote `<disc>.cue`, `<disc>.m3u`, and `<disc>.toc` next to the FLACs (plus the `.log`). The `.cue` carries `REM DISCID`, per-track `INDEX`/`ISRC`, and the gap (`INDEX 00`) data. Surfacing the `.cue` in the rip-progress widget the way we surface the `.log` shipped in v0.5.x — a **View cue** button beside View log / View report, enabled when a cue is present (cyanrip writes `<disc>.cue` beside `<disc>.log`; the whipper-era `.m3u`/`.toc` no longer apply).
- **Does whipper capture per-track ISRC and disc UPC?** The slots exist — the `.cue` has `CATALOG` (UPC) and per-track `ISRC` lines, and the `.toc` has `ISRC` per track — but on the CD-R tested they were all zeros (`CATALOG 0000000000000`, `ISRC 000000000000`) because the disc carries no subchannel ISRC/UPC. A pressed commercial disc would populate them; capturing them into our `RipLog`/UI is a P1 evaluation once a disc with real ISRCs is on hand.

### KDD-14 — CTDB integration: verify (Python), then repair (wrap `ctdb-cli`; shipping TBD)

> **Amended:** repair is built natively, not by wrapping `ctdb-cli`, and nothing is left to decide about shipping it (KDD-47, 2026-11-04); submission is in scope, gated on the CTDB server (KDD-51, 2026-12-09). The title and the Phase 2 text below are the record of the first decision.

The CUETools Database adds two capabilities beyond AccurateRip: a second cryptographic *verification* path, and — uniquely — *active parity repair* that reconstructs corrupted samples in a damaged rip from a downloaded whole-CD recovery record. Both are confirmed in scope (user request, 2026-05-30). Sequenced as two phases sharing one `CTDBClient` adapter:

- **Phase 1 — verify (read-only).** *Library landed 2026-06-03* (`adapters/ctdb_client.py` + `platterpus/ctdb/`, with `scripts/ctdb_verify.py` and 35 unit tests). Pure-Python client (same shape as `MusicBrainzClient`): compute the disc CRC over the decoded audio, query CTDB by TOC, render confidence next to the AccurateRip result. No new system dependency; bundles in the AppImage trivially. Built **clean-room from the LGPL reference** (`gchudov/cuetools.net`) per KDD-16 — we deliberately did **not** read or port the GPL-2.0-only `python-cuetoolsdb`. This is the existing P1 "CTDB verification" item (KDD-12). **Concrete spec + open issues: [docs/archive/upstream-modification-investigation.md](docs/archive/upstream-modification-investigation.md).** *GUI wiring landed 2026-06-17* (opt-in Settings toggle → off-thread `workers/ctdb_worker.py` → verdict under the AccurateRip table), initially behind the safety seam. Both pieces that were gated on a real in-CTDB disc — the `toc=` wire format and the bit-exact CRC — are now **hardware-confirmed**; `crc.CRC_VALIDATED` was flipped to `True` on 2026-07-07 (a match now reads **verified**), with the confirmed vector pinned as a regression fixture (`crc.CONFIRMED_VECTOR`).

- **Phase 2 — repair (parity).** Download the recovery record (~180 KB, parity is whole-CD, not per-track), reconstruct corrupted samples via erasure coding, then re-verify. **Decision: Option A — wrap the existing `ctdb-cli` tool** (`github.com/Masterisk-F/ctdb-cli`; builds with `./configure && make`), NOT a pure-Python port of `CUETools.Parity`. Rationale: this is the same "orchestrate a trusted tool, don't reimplement forensic math" thesis that made us delegate extraction to whipper rather than to libcdio directly. A Python Galois-field Reed-Solomon port would have to bit-match CUETools' format exactly — high risk for no architectural gain. **CORRECTION (2026-06-02): `ctdb-cli` is C#/.NET 10, NOT a C tool** (an earlier research note had this backwards). It is therefore **not cheap to vendor** — bundling it pulls in the .NET runtime. Re-decide bundling vs. optional-install when Phase 2 starts; see the investigation doc.

Implementation decisions (all 2026-05-30; vendoring revisited 2026-06-02):
- **Repair needs no optical device** — it operates on the already-ripped files plus the downloaded parity, so it does not require the Distrobox container and is not gated by drive permissions. It is reached through a thin `CTDBRepair` adapter (mandatory per the unmaintained-dependency rule) so a future replacement is a one-file swap. **How to ship `ctdb-cli` — DECIDED (maintainer, 2026-07-21): neither now.** The path is **"D → B"**: (D) ship *nothing* in the near term — the documented manual power-user workflow (the former `manual-ctdb-repair.md`, since 2026-11-16 `docs/ctdb-crc-algorithm.md` → Part 2) covers the rare recovery case; (B) when a real user actually hits an uncorrectable-error rip that CTDB could repair, wire `ctdb-cli` as an **optional user-installed tool** through the dependency subsystem (the Picard model), *not* by bundling a self-contained .NET publish into the AppImage. Rationale: repair only fires when a rip finishes with uncorrectable errors *and* CTDB has parity — a rare tail after cyanrip secure re-rip + AccurateRip/CTDB verify — so bundling ~70–100 MB of .NET runtime into every download (the AppImage is already ~237 MB) is the wrong trade against the lean-download / zero-terminal goals. Option A (bundle) is explicitly off the table; Option C (pure-Python parity port) stays rejected (must bit-match CUETools' Galois-field RS; high risk, no gain).
- **Explicit trigger first.** v1 surfaces an "Attempt CTDB repair" action only when a rip finishes with uncorrectable errors — transparent and testable. The fully-automatic "silently repair on error" model is a later refinement, not v1.
- **Submission shelved.** Contributing parity back to CTDB is opt-in power-user territory and likely subject to the same trust-gate as AccurateRip submission (KDD-12). Out of scope for now. **Amended 2026-12-09 by KDD-51:** submission is in scope, gated on the CTDB server accepting our client (TASKS R43).

Net effect: the project becomes a superset of EAC's workflow — EAC needs CUETools as a *separate* application for parity repair; we integrate it.

- **Amended 2026-11-04 — native repair, on the owner's word** (*"Start building CTDB repair now? yes"*). Option C, the pure-Python parity port this KDD rejected as "high risk, no gain", had in effect already been built and proved by the time repair was asked for: the 2026-10-26 localisation (TASKS R43) is CUETools' `VerifyParity` clean-room, and on hardware it located track 5 of the reference disc as EAC does (3 samples @02:24:59, entry 32115 at offset -7). Repair is the step after it (CUETools' `CDRepairFix.Write`: XOR each located word), so it is built natively in `ctdb/repair*.py` with no new dependency (`flac`/`metaflac` re-encode through `adapters/flac_rewrite.py`; numpy is already the localiser's), and the `ctdb-cli` route (D → B) is retired before it was ever wired. What carries the risk the original decision feared is the proof, not the port: nothing replaces a file until the new file decodes to exactly the original XOR the plan, the whole repaired disc reproduces the entry's CRC and the repaired track's CRC at its offset, and AccurateRip (our own `accuraterip_crc.py`, checked against Leo Bogert's C `accuraterip-checksum`) is recomputed beside it; the original is kept as `<name>.flac.before-ctdb-repair`. Repair goes toward the single strongest entry only, never toward a track AccurateRip verified, and never inside a guard band. CUETools is GPL-2.0-or-later (its `License.txt`), not LGPL as this file and the CTDB modules said; porting into GPL-3.0-only is allowed, and the clean-room discipline of KDD-16 stays because nothing needs to change it. Still open: the GUI action and its worker, and the hardware proof on the owner's disc (TASKS R43).

### KDD-15 — Drive setup wizard writes `whipper.conf` (via whipper's own commands)

*(cyanrip-era note, 2026-07: the title and body below are the whipper-era record. Since KDD-18 the wizard persists the offset to the GUI's own config (fed to cyanrip as `-s`); `whipper.conf` is never written and is read only as a legacy reference. The wizard's shape — auto-lookup + manual entry + first-run offer — is unchanged.)*

The biggest first-run friction is calibrating the drive: today the user hand-edits `whipper.conf` with an offset they looked up manually. A guided wizard fixes this, and (user decision, 2026-05-30) it is allowed to **write** `whipper.conf`.

To avoid *owning* whipper's config format (which would undercut the "`whipper.conf` is authoritative" principle and the adapter rule), the wizard drives whipper's OWN commands through the sacred `~/.local/bin/whipper` routing — `whipper drive analyze` (cache profile) and `whipper offset find` (offset; needs a CD that is in AccurateRip) — and lets whipper persist what it can. For anything whipper does not auto-persist, a thin adapter writes it after **backing up `whipper.conf` → `whipper.conf.bak`** and showing the user the before/after values to confirm. Re-runnable and reversible.

Fallback when `offset find` fails (no AccurateRip CD inserted, or whipper's admittedly "primitive" detection misfires): a manual-entry box. **Shipped 2026-05-31** — the wizard has a read-offset spinbox + "Save offset" (with a link to the AccurateRip drive-offset list for lookup). To avoid authoring `whipper.conf` (this KDD's whole point), the manual value is persisted as the GUI's `--offset` override (`Config.read_offset` + `override_read_offset`), not written into whipper's per-drive section. Paired with a **first-run offer**: if no offset is configured (`offset_config.is_offset_configured()` checks the GUI's `--offset` override — as of the cyanrip era it no longer treats a leftover `whipper.conf` value as "configured", since that value never reaches cyanrip's `-s`; see the 2026-07 releases in `docs/archive/changelog-to-0.6.66.md`), the GUI offers the wizard once on launch (`Config.drive_setup_prompted` guards re-nagging) — the ripper can't be bit-perfect without an offset, so a CD-R-only user would otherwise be stuck. Automated drive-model→offset *lookup* against the AccurateRip database (auto-filling the field) remains deferred; the user looks it up via the link for now.

Side effect: this resolves the "misleading read-offset field" UX bug (`docs/archive/tasks-closed-to-2026-11-16.md`, P1 UX gaps) — Settings becomes read-only/informational with a "Re-detect…" button that launches the wizard, which becomes the single place the offset is set.

### KDD-16 — CTDB verify is built **clean-room** from the LGPL reference (no GPLv2 port)

> **Correction, 2026-11-11 (TASKS R136):** CUETools is **GPL-2.0-or-later**, not LGPL: its root `License.txt` says so, and only `CUETools.Codecs` is LGPL-2.1-or-later (`docs/eac-parity.md`, where this was found). The decision below stands, for the reason it gives: no code was copied, so the reference's licence never reached ours, and GPL-2.0-or-later is compatible with our GPL-3.0-only besides. The word "LGPL" below is kept as the record of what was believed on the day.

Decided 2026-06-02, ahead of implementing KDD-14 Phase 1. **The question:** can we reuse the existing Python CTDB client, `bmwalters/python-cuetoolsdb`, to build verify? **The answer: no — implement clean-room instead.**

- **License facts (verified, not assumed).** We are **GPL-3.0-only** (KDD-10: `pyproject.toml` SPDX `license` expression, PEP 639 + GPLv3 `LICENSE`). `python-cuetoolsdb` ships a bare **GPLv2** `LICENSE` file but declares **no version intent** anywhere the author controls — `setup.py` has no `license=` field and no Trove classifiers, and the source files carry no header/SPDX line. (A web check that reported "or later" was reading the boilerplate *"How to Apply These Terms"* appendix inside the GPLv2 text, not an author election.) With no "or later" grant we must treat it as **GPL-2.0-only**, which is **one-way incompatible** with GPL-3.0-only — we cannot copy or line-by-line port its code into our work.

- **Why clean-room is clean.** Copyright protects *code expression*, not the **protocol, wire format, or CRC algorithm** — those are facts/methods. Reimplementing them independently is not a derivative work. So we build our own `CTDBClient` from (a) the **LGPL** `gchudov/cuetools.net` source (LGPL is GPLv3-compatible) and (b) the public DB behaviour, ship it under our GPL-3.0-only, and **never read or paraphrase `python-cuetoolsdb`**. The implementer learns the algorithm from the LGPL C# + the spec, then writes original Python. SPDX `GPL-3.0-only` header on every new file.

- **Rejected alternative:** ask the upstream author to relicense as GPLv2-or-later. Slower, depends on a third party, and only buys the right to copy code we don't need — clean-room is faster and removes the dependency entirely.

- **Net effect:** the license gate that blocked KDD-14 Phase 1 is **closed**. The concrete protocol/CRC spec (grounded in the LGPL `CUEToolsDB.cs` + `CUETools.AccurateRip`/`CUETools.Parity`) lives in [docs/archive/upstream-modification-investigation.md](docs/archive/upstream-modification-investigation.md). *(Since done: the CRC was confirmed on hardware on 2026-07-07, below, and repair followed natively, KDD-47.)* The only remaining blocker was **hardware validation** — the locally-computed CRC must be confirmed against a real CD that is in CTDB (a T32-style test the cloud env can't run).

- **Hardware update (2026-07-05).** A real v0.4.10 rip of The Police — "Every Breath You Take: The Classics" — supplied the missing data point. The lookup **succeeded** (disc found in CTDB, confidence 1347), so the **`toc=` wire format is now hardware-CONFIRMED**; the result was `no_match` against an AccurateRip-confidence-200 rip, i.e. the documented placeholder-CRC signature. So **only the bit-exact CRC trim remains** (`crc.CRC_VALIDATED=False` still, fails safe). Two 0.4.11 follow-ups landed off this: the verify wording no longer misreports a placeholder `no_match` as "your rip differs", and `platterpus --ctdb-calibrate <folder>` runs the trim-sweep from the shipped AppImage (no dev checkout / re-rip). Pinning the trim on that disc, flipping `CRC_VALIDATED`, and adding the golden-vector regression test is the last step — see [docs/test-plan.md](docs/test-plan.md) Test 1. **Update (2026-07-07): done.** A `--ctdb-calibrate` run on the v0.4.19 re-rip of this disc reproduced a stored CTDB CRC at aligned offset 0 (frames 157,999,716; trim front 5880 / back 9996; CRC `0x5DA89FCD`); `CRC_VALIDATED` was flipped to `True` with that vector baked as the regression fixture (`crc.CONFIRMED_VECTOR` + `test_kdd16_confirmed_vector_trim`).

### KDD-17 — Zero-CLI distribution: self-integrating + self-updating AppImage + GUI first-run host wizard

Decided 2026-06-04 (user-approved; this is a sanctioned evolution of the distribution model per Critical Rule #2 / the deviation policy). **The goal:** a non-technical user touches no terminal — download one file, double-click, done. **The constraint that shapes everything:** the app is *not* self-contained — it routes through a host Distrobox container with whipper inside (Critical Rule #3), so the genuinely hard part is host setup, not GUI delivery.

**Decisions:**

- **The AppImage stays the single downloadable file.** It is the only Linux "one file you download and run" that works without a package manager. The remaining friction — the executable bit / file-manager "Allow executing" tick — is irreducible for a downloaded binary and is accepted.
- **Self-integrate on first run.** The app offers "Add me to the application menu?" and installs its own `.desktop` + icon, superseding the *user-facing* need for `install-appimage.sh`. (The script stays for scripted/CI installs.)
- **Self-update via the standard AppImage mechanism.** Embed AppImage update-information (zsync) and verify against the `.sha256` we already publish — this *is* the "check a manifest, skip if current, else download only the delta" pattern the user described, so we do **not** hand-roll a bespoke download stub (more code + supply-chain surface, reinvents a solved thing).
- **Move host setup into a GUI first-run wizard**, owned by the dependency self-management subsystem (Critical Rule #6 — one subsystem, no scattered checks). It does what `setup-host.sh` does (create the `ripping` container, install whipper + flac + metaflac in it, `distrobox-export`) but as buttons + progress, driving **rootless** podman/distrobox directly. On the primary target (Bazzite/Silverblue) the runtime is preinstalled, so this is fully click-driven with no elevation. On distros lacking the runtime, a **single polkit-elevated step** installs it (the one unavoidable privilege prompt; atomic distros may also need a reboot). `setup-host.sh` remains the CLI equivalent.

**Rejected alternatives:**

- **Flatpak / Flathub** — the only *true* one-click, auto-updating, store-installed Linux path, **but the sandbox cannot reach host `~/.local/bin/whipper` / Distrobox** without `flatpak-spawn --host` holes that gut the sandbox and contradict Critical Rule #3. Not adopted; revisit only as a deliberate architecture change.
- **A bespoke "stub that reads a remote config and downloads from source"** — superseded by AppImage update-information, which already does skip-if-current + delta fetch + verification.
- **A downloaded `.desktop` or shell-script "installer"** — blocked by the Linux desktop trust model (untrusted `.desktop` won't run; double-clicked scripts open in an editor).

**Sequencing note:** the self-integrate + self-update pieces are independent of the host wizard and can ship first; the host wizard is the larger lift and the bigger UX win.

**Amendment (2026-06-10, user-requested):** the original "never hand-roll the download — delegate to AppImageUpdate" call was reversed after real-world testing: `appimageupdatetool` isn't installed on the target systems (and is awkward to install on atomic distros), so the delegate path dead-ended in a browser download, a manual file swap, and a stale menu entry. The app now updates **in-app**: `update_install.py` downloads the release asset off-thread with progress, **verifies it against the published `.sha256`**, atomically installs it over `~/Applications/platterpus-x86_64.AppImage`, re-integrates the menu entries, and offers to restart into the new version (launch new + close old). The zsync update-information stays embedded, so AppImageUpdate delta updates remain possible for users who have the tool. Integration also re-offers per-file now (a declined offer silences only that exact file, so updates get their shortcuts remade).

**Status: all three slices SHIPPED** — (a) self-integration 2026-06-05, (c) host wizard 2026-06-05 (+ cyanrip step 2026-06-09), (b) self-update 2026-06-09, reworked in-app per the 2026-06-10 amendment (zsync update-information embedded by an appimagetool re-pack in `build_appimage.sh`; `.zsync` uploaded by release.yml; Help → Check for updates… downloads, sha256-verifies, atomically installs, and offers restart — AppImageUpdate remains possible externally for users who have it). Remaining proof is hardware/release-gated: a real delta update needs two consecutive releases with the embed (v0.2.0 → v0.3.0).

### KDD-18 — cyanrip is the ripping backend (whipper fully removed); never fork

Decided 2026-06-04 after a researched ecosystem audit ([docs/archive/ecosystem-audit-2026-06.md](docs/archive/ecosystem-audit-2026-06.md)), prompted by whipper's `offset find` failing on real hardware (Pioneer BDR-209D) and the question of long-term foundation.

> **AMENDED 2026-06-30 — whipper removed entirely; cyanrip is now the *sole* backend.** Research (the comparison in [docs/cyanrip-fork.md](docs/cyanrip-fork.md) + the two backend impls) confirmed cyanrip needs **nothing structural** for EAC parity — it already reaches AccurateRip confidence 200 / bit-perfect on the BDR-209D rig — and that whipper had **no functional advantage**: its only drive-dependent factor (the cd-paranoia >587 read-offset bug) *always* favours cyanrip, and its other edges (cdrdao gap detection, `--keep-going`, CD-R safety) are niche and feature-not-drive-dependent. With the maintainer's explicit sign-off, the whipper backend, its Settings option, its whipper-only rip flags, and its container install/export were all deleted; the `RipBackend` ABC moved to a neutral `adapters/rip_backend.py` (so a future engine can still slot in). The read offset now lives in the GUI's own config (cyanrip is fed it as `-s`; `whipper.conf` is kept read-only for reference). The "never fork" stance below stood unchanged *at this amendment*; it is **superseded by KDD-32 (2026-07-24) and KDD-33 (2026-08-03)** — the Platterpus soft-fork of cyanrip is now the ripper the setup wizard installs. The original decision text is preserved as the record of how we got here.

> **Under long-term research (2026-06-23, maintainer-requested).** The "never
> fork" stance is the *current* operating decision, but the maintainer has asked
> to keep forking/combining whipper + cyanrip open as a long-horizon option
> (after the v1 feature set works and hardware parity is proven). The licensing
> is favourable (both forkable under our GPL-3.0 — see
> [docs/cyanrip-fork.md](docs/cyanrip-fork.md)); the live
> question is maintenance cost. Any move to actually fork/combine **amends this
> KDD with a new one** — it is not a silent override.

- **whipper is effectively stalled.** Last release **v0.10.0, 2021-05-17 (~5 years)**; it imports `pkg_resources`, which is gone from setuptools ≥81 and Python 3.14 — a known compatibility cliff we currently paper over by installing `python3-setuptools` in the container. It still rips correctly today (Fedora packages 0.10.0), so this is a monitored risk, not an emergency.
- **cyanrip is the successor** (active: v0.9.3.1, 2024-06-05; C + FFmpeg; LGPL-2.1; AccurateRip v1/v2 + EAC CRC32 + MusicBrainz + ReplayGain; no Python cliff). We invoke rippers as subprocesses, so LGPL-2.1 is fine against GPL-3.0-only.
- **Decision:** keep whipper now; build **`CyanripImpl`** behind the existing `RipBackend` ABC as a config-selectable second backend (the ABC was designed for exactly this). **Never fork whipper** — forking inherits its maintenance burden + the `pkg_resources` cliff; if ripper-level changes are ever needed, contribute to *cyanrip* (active) instead. Writing our own ripper and upstreaming our GUI into whipper are both rejected (see the audit's options table).
- **CTDB is backend-independent** — neither ripper does it; our clean-room `ctdb/` library (KDD-16) rides above whichever backend is selected, so this decision doesn't touch it.
- **Backend-independent near-term win:** auto-look-up the drive's read offset from the AccurateRip offset list by drive model, so users never type an offset — this is what would have prevented the BDR-209D friction, and it's independent of the whipper-vs-cyanrip choice.
- ~~**Open feasibility unknown:** cyanrip's packaging for the Fedora-toolbox `ripping` container.~~ **RESOLVED 2026-06-09:** Fedora and RPM Fusion do not package cyanrip; the COPR `barsnick/non-fed` does (0.9.3.1, GPG-checked, F42–44). The host-setup wizard installs + exports it when the cyanrip backend is selected; fallback is a meson source build from Fedora-proper deps. See the audit doc's "Packaging research" section.
- **Status (2026-06-09):** phases 1–5 shipped (impl, Settings toggle, container packaging, `disc_info`, metadata model + template mapping + unified backend-aware Settings). Remaining: stdout progress parsing, cyanrip-log fidelity parsing, hardware parity run — tracked in TASKS item 9 (the 2026-06-09 plan, now in `docs/archive/tasks-closed-to-2026-11-16.md`).

### KDD-19 — Decompose `MainWindow` via mixins, not collaborator objects (decided 2026-06-13)

`MainWindow` had grown to ~1700 lines — a god-object spanning rip control, self-update, host setup, drive calibration, dependency UI, cover art, and MusicBrainz handling. The "split when a file exceeds ~300 lines / one responsibility per module" convention demanded a split, but the obvious OOP move (extract collaborator objects) was rejected:

- **Why not collaborator objects:** the test suite reaches into ~50 distinct `window._method`/`window._attr` internals (driving slots synchronously, asserting state, connecting to signals). Extracting methods onto separate objects would have forced rewriting that entire test surface — high risk against the "no new bugs / lose no function" bar — and changed the public-ish shape every Qt signal connection relies on.
- **Decision: mixins.** Cohesive concern-groups move verbatim into `main_window_*.py` modules as plain (non-Qt) mixin classes that the concrete `MainWindow(QMainWindow, RipMixin, UpdateMixin, …)` inherits. Methods stay reachable as `window._x`; signals defined on the concrete class still resolve from mixin methods (verified by a PySide6 spike before committing). Each mixin documents the `self.` attributes it expects `__init__` to have set — that contract *is* the coupling, made explicit. Pure free functions go to `main_window_helpers.py` instead of a mixin.
- **Trade-off accepted:** mixins are a mild "where does this method live?" indirection, mitigated by the ownership table in `docs/architecture.md` and per-mixin docstrings. This is *not* the "clever metaprogramming" the conventions forbid — no metaclasses, no dynamic class creation; just multiple inheritance of focused method groups.
- **Hard-won testing lesson (also in `docs/architecture.md` §5 and `docs/testing.md`):** when a method moves to a new module, any test that monkeypatched a *module-level name* it uses (`mw.is_offset_configured`, `mw.RipWorker`) silently stops intercepting — the moved method resolves the name through its *new* module. During this refactor that briefly let a test start a real rip thread in headless mode (a hard abort). Fix: patch where the code now lives, or patch the function's **source module** and call it module-qualified so one patch point covers every caller. Patching an attribute on a *shared module object* (`drive_control.eject_drive`) is unaffected by caller location.
- **Status:** COMPLETE (2026-06-13). All six concern-groups extracted — `main_window_helpers.py` (pure fns) + `UpdateMixin` / `RipMixin` / `ProvisioningMixin` / `DriveMixin` / `DependencyMixin`. `main_window.py` 1707 → ~460 lines (a pure assembler: construction, menus, signal wiring, MusicBrainz slots, Settings). Every extraction was test-guarded (777 tests green throughout); the monkeypatch-target lesson is documented in `docs/architecture.md` §5 and `docs/testing.md`.

### KDD-20 — Documentation currency is enforced via an autoloaded anchor + checklist + CI backstop (decided 2026-06-20)

Decided after a session where the code and `CHANGELOG.md` stayed current but `docs/session-log.md` and lesson-graduation drifted until the maintainer called it out ("if you aren't updating, are you even reading these files? … how do we make it part of the procedure every time?").

- **Diagnosis.** The CHANGELOG never drifted because `CLAUDE.md` gives it a *per-commit rule with teeth* ("add a bullet in the same commit"), and `CLAUDE.md` is the one file injected into **every** session. The session-log + graduation had only soft "do it at milestones" framing, so they were deferred. The fix is to give them the same teeth, in the same always-read place.
- **Decision — three layers, daisy-chained off the autoloaded file:**
  1. **Anchor** — `CLAUDE.md` **Critical Rule #7** ("Documentation currency is part of Done"): CHANGELOG bullet in the same commit · session-log entry before session end · graduate every durable lesson to its home. It's the always-loaded entry point and *points outward* to the rest.
  2. **Detail** — `docs/testing.md §6` Definition of Done carries the concrete checklist items, each tagged back to Rule #7 (a bidirectional link).
  3. **Backstop** — a CI `changelog` job (`.github/workflows/ci.yml`) that fails any push/PR with no `CHANGELOG.md` change; a pure historical-record commit opts out with a `[skip changelog]` line of its own.
- **Why this shape.** For an LLM agent the highest-leverage lever is the file guaranteed to be loaded every session — a rule placed anywhere else gets deferred. CI catches the one piece a machine *can* check ("was the file touched"); it cannot judge whether a lesson was actually graduated, so the **rule, not CI, is the primary mechanism**. This deliberately mirrors the existing institutional "every shipped bug gets a regression test in the same change" rule.
- **Implementation lesson (the gate's own first bug).** The opt-out matcher first used a substring grep for `[skip changelog]`, which matched the commit message that *documented* the marker — a self-skip. Fixed to require the marker as its own line (`^\s*\[skip changelog\]\s*$`): prose mentions never match, deliberate opt-outs do. Caught by a local simulation before push and confirmed green in real CI.
- **Status:** SHIPPED (2026-06-20). Rule #7 + `testing.md §6` items + the CI `changelog` job are all live; the `changelog` job was confirmed `success` on the introducing commit (and the `[skip changelog]` opt-out on the follow-up record commit).

#### Moved from `CLAUDE.md` (2026-09-26): A NEW file is the last resort, and the commit must name the homes it rejected

*Verbatim from `CLAUDE.md` at `f5305a7` (Critical rules, rule #7, fourth obligation), moved here when that file was trimmed to its rules and pointers. Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section.*

**A NEW file is the last resort, and the commit must name the homes it rejected.** (Added 2026-08-06 on the maintainer's instruction: *"make sure you are not making and adding md files just for the sake of it… if you have, amalgomate as much as you can into the fewest files possible without losing info and context, this includes logs too."*) The obligation above says *graduate*, and graduating means **into a home that already exists** — a rule here, a KDD in `PLANNING.md`, a section of `docs/architecture.md` / `docs/testing.md`, a row in `TASKS.md`, a round file under `docs/handshake/`. Creating a **new** document is permitted only when **no existing home fits**, and the burden of proof sits on the new file: **the commit message must name the homes that were considered and say why each one failed.** *"It felt like its own topic"* is not a reason — every one of these felt like its own topic. The evidence is measured, not asserted: **four** new top-level docs appeared inside **71 minutes** on 2026-08-06 (`rig-session.md` 00:36, `release-plan-next.md` 01:35, `seam-rules.md` 01:38, `seam-commands.md` 01:46 UTC), and two of the four restated at length rules that already had a home one screen away — `error-reporting.md` sat beside `architecture.md` §3.7, which said the same things more briefly, and a release *plan* is a task queue with an ordering constraint, which is what `TASKS.md` is. **A second doc that duplicates a home is worse than one long home**, because the reader now holds two maps with no way to tell which is current, and a map is only ever wrong *by omission* — the invisible decay described under *"Does this document promise completeness?"* below. Nothing here licenses **losing** context: amalgamating means moving the content under a named heading in the target and deleting the source, never summarising it away. Retiring a file means retiring **every inbound link** to it in the same commit, and naming the dead file in the merge note as a **label, not a path** — write ``the former `appimage-testing.md` ``, never that basename with a `docs/` prefix in front of it, because the prefixed form reads as a live pointer and `tests/test_doc_index_completeness.py::test_every_docs_path_named_in_claude_md_resolves` holds **every** `docs/…​.md` path written anywhere in this file to actually resolving. That gate exists because the older companion-list check filtered its candidates to files that still exist, so a doc deleted out from under a `CLAUDE.md` mention silently left the check's population instead of failing it — the one file every session is guaranteed to read was the one file nothing verified.
- **A recurring activity's sheet is REWRITTEN when it goes stale, never joined by a sibling.** Same rule, applied to the case that produced the most files: **five** rig sheets accumulated in three days (2026-08-04 … 2026-08-06), one per app-build/ripper-pin pairing, and one of them — `rig-session-e61e75a.md`, since deleted — existed for **43 minutes** before its pairing moved. A file whose entire useful life is shorter than the session that wrote it was never a document; it was a variable. One `docs/rig-session.md`, rewritten in place and naming its pairing in its header, is the shape; superseded originals go to `docs/archive/` **with a row in its graduation map**, so history survives without the live map growing a near-duplicate per iteration. Ask of any new file: *is this a new topic, or the same topic at a new value?*
- **This applies to logs and artifacts too, with one carve-out the maintainer stated in the same breath:** an **EAC-compatible log must stay as close to the EAC original as possible without forging it**. Its format is not ours to consolidate or tidy — the parity record is `docs/eac-parity.md` and the honesty line (equal-or-stronger rigour, labelled as *ours*, never a forged EAC provenance) is KDD-24. Consolidate *our* documents; leave a compatibility artifact alone.
- **This rule travels to the cyanrip fork.** Same mechanism as rule #12's last bullet: it is a repo rule for **both** projects, so when it changes here it goes to the fork in the same round — and it belongs in the handshake file as well, since the correspondence directory is exactly the place a per-lap file proliferates. Two projects with different copies of a rule about not sprawling files is the joke this rule exists to avoid.

The full code-and-docs checklist is the **Definition of Done in `docs/testing.md §6`**, and the
**self-audit before claiming completion is `docs/TEST-VERIFICATION-CHECKLIST.md`** (maintainer-supplied,
2026-09-05). Run it at **Tier 2** and output its Final Report. What it adds that the other two do not:
a **required report format whose `DID NOT RUN`, `KNOWN GAPS` and `RISKS` sections may not be empty**.
It earned its place on the first run — it caught a suite failure I had just called green (a backgrounded
mutation sweep corrupting `verdict.py` under a concurrent test run) and an environment that does not
satisfy our own declared dependency range. Same bite as the regression-test rule: institutional, non-negotiable.

### KDD-21 — Behaviour-preserving refactor: shared composition root, step-engine module, and one worker-thread helper (decided 2026-06-22)

A whole-codebase, behaviour-preserving refactor (user-requested "complete refactor") to cut redundancy, improve readability, and split/merge by cohesion. No feature or contract change; the 943-test suite stayed green at every commit (950 when the refactor closed, 2026-06-22) and branch coverage rose 92.04 % → 92.43 %. The structural decisions worth recording:

- **One composition root (`composition.py`).** `app.py` and `preflight.default_context()` each built the same adapters (backend selection + host-exported-path fallback, MusicBrainz client, contact URL). They now both call `composition.build_backend()` / `build_musicbrainz_client()`, so the GUI and `--doctor` can't wire the adapters differently. The trivial zero-arg adapters (`CtdbHttpImpl`, `DependencyManager`) stay inline at each site — wrapping them would add indirection without removing duplication. `app.py` imports it *inside* the startup-guard `try:` so an import failure still surfaces the fatal dialog.
- **Step-engine vocabulary split out (`deps/step_engine.py`).** `StepStatus`/`StepResult`/`CommandRunner`/`SubprocessRunner`/`StepEngine` were defined in `host_setup.py`, so the *teardown* engine imported its core types from the *setup* engine — a backwards sibling dependency. They moved to their own module both engines (and the worker + dialogs) depend on. This is the canonical "split a file that's secretly doing two jobs" — driven by the import graph, not a line count.
- **One worker-thread lifecycle helper (`workers.start_worker_thread`).** Eight one-shot call sites repeated the same moveToThread → `finished`→`quit` → `thread.finished`→`deleteLater` → start wiring. The helper centralises it but **takes the thread the caller created** (rather than constructing it), so a test patching a module's `QThread` still intercepts — the design choice that made this low-risk. A base class was rejected (the prompt's own steer and ours): the signal shapes differ per worker (single `finished` vs `finished`+`failed` vs `step`+`finished`), and the persistent MusicBrainz worker doesn't fit the one-shot teardown at all, so it's left wired by hand.
- **DRY within modules.** `offset_config` collapsed two parse paths + two identical file-read blocks into one section scanner + one reader (two filters preserve the deliberate difference that "any offset set?" spans all sections while "per-drive offsets" do not — pinned by a new characterization test). The two backends' `_run_capture`/`_run` became one `run_capture()` (per-backend timeout kept on purpose). `find_offset`'s function-local `import re` hoisted to module top.
- **Lessons (graduated so we don't repeat them):**
  - **A shared helper relocates where a name resolves — move the monkeypatch target with it.** Routing cyanrip's `_run` through `whipper_backend.run_capture` meant `subprocess.run` now resolves in `whipper_backend`, so the cyanrip tests' patch moved there too (the same rule as KDD-19 / architecture.md §5, now with a *non-mixin* example).
  - **For Qt-thread wiring, keep object *construction* at the call site and centralise only the wiring.** Passing the thread in (not creating it in the helper) is what preserved every `module.QThread` test patch — construct-in-helper would have silently bypassed them.
  - **Running the real entry points during QA finds what the suite can't.** `platterpus --doctor`, run for real in the QA sweep, exposed a *pre-existing* crash (`HostSetup()` built without its required `runner` on the never-tested `host=None` path). Flagged and fixed separately (its own commit + regression test + CHANGELOG), never folded into a refactor commit — the "find a bug → stop and flag, don't silently fix inside a refactor" discipline.

### KDD-22 — Multi-format output via a transcode-always model; FLAC is the master, not the only format (decided 2026-06-26)

The maintainer authorized shipping MP3/WavPack/WAV output, which **flipped the original Critical Rule #4** ("FLAC-only for v1") to "FLAC is the default and the archival *master*; the others are derived." The quality bar was explicit: FLAC and WavPack must be **provably lossless**, MP3 uses **best practices** (lossy accepted), and tags + cover art are wanted for every format the container allows — "best effort for the highest quality result which can then be verified by other users."

- **Transcode-always, not per-backend native encode.** The cleaner design (and the one the `native_output_formats()` capability originally sketched) was: cyanrip encodes the format natively via `-o`, whipper transcodes. We chose **one uniform path instead**: every rip produces FLAC (whipper natively; cyanrip is already invoked with `-o flac`), and a non-FLAC choice is a post-rip ffmpeg transcode of that FLAC. Three reasons: (1) **best-practice MP3 on both backends** — cyanrip's native MP3 is CBR/ABR (`-b`), so VBR `-V0` is only reachable through the transcode path; (2) the **FLAC master always exists** with no special-casing; (3) **one code path to test**, identical for both backends. `native_output_formats()` stays as a reserved seam for a future "let cyanrip encode natively" optimization, unconsumed for now.
- **Lossless is *provable*, per the "verified by other users" bar.** FLAC `-8 -e -p --verify` and WavPack `-c:a wavpack` (lossless by default; bit-identical PCM round-trip confirmed empirically) — a third party can re-decode and compare. MP3 is lossy by design ("not for that use"); its "correctness" is the clean extraction CRC + a transparent encode (`-V0`, the HydrogenAudio recommendation), not an audio bit-compare.
- **Cover art: embed where the toolchain allows, force a folder image where it doesn't.** FLAC (metaflac PICTURE) and MP3 (ffmpeg → ID3 APIC) embed the front cover. WavPack and WAV can't embed via ffmpeg (**the WavPack muxer rejects a second stream**; RIFF holds no art), so for those the GUI **forces** the front cover to be saved to the album folder as `cover.<ext>` — even in the default "embed" cover-art mode (which otherwise deletes the folder copy after embedding in the FLAC) and even on the whipper-known path (where whipper embedded art only *inside* the FLAC). A `transcode.EMBEDS_COVER_ART` set (just `{"mp3"}` among the transcode targets) drives the decision. Without this, a default-config WavPack rip would have had **no visible cover anywhere** — caught by reasoning through the cover-art delete path, regression-tested. Embedding *inside* `.wv` needs the standalone `wavpack` tool (deferred). This is why **WavPack, not WAV, is the recommended lossless-with-metadata format** — WAV gets a UI warning.
- **Sequencing matters: transcode runs LAST in the post-rip thread.** It reads the *final* FLACs (tagged → arted) and writes *sibling* files, so it can't race the metaflac steps that mutate the FLAC. It's folded into the existing daemon thread (never a new one), reported via a queued `transcode_done` signal.
- **Lesson:** a "design says X, reality is cleaner as Y" divergence is fine *as long as the doc is updated to match* — `docs/archive/mp3-wav-support-2026-06.md` §4(b) records transcode-always as the implemented decision, with native-encode demoted to a reserved seam. And a latent bug surfaced the moment the feature became user-reachable: `SettingsDialog.to_config()` didn't round-trip `output_format`/`mp3_vbr_quality`, so saving Settings would have silently reset them — exposing a config field is incomplete until `to_config` carries it (regression test added).

### KDD-23 — Drive-profile ledger is a record/display/guard layer, NOT a second offset authority (decided 2026-06-29)

UX gap #6 (ux-design-principles principle 7) asked for per-drive profiles keyed by a stable hardware identity, with provenance + confidence on each learned fact, to kill the EAC-2007 "silent wrong-offset rip" / identical-drive-collision bug class. The load-bearing decision was **what the profile store is allowed to do**.

- **Decision: the ledger records and displays; it never decides which offset a rip uses.** `whipper.conf` stays whipper's sole authority (written only by whipper's own `offset find`, KDD-15), and the GUI's single global `--offset` override (`Config.read_offset`/`override_read_offset`) stays the only other authority. *(cyanrip-era note: with whipper removed the next day — KDD-18 — the GUI override is the only live authority; `whipper.conf` is a read-only legacy reference. The ledger's never-an-authority rule is unchanged.)* The new `drive_profiles.py` + `drive_profile_store.py` are a parallel **trust ledger**: per stable fingerprint, what offset was learned, from where (`OffsetSource`), with what confidence, and when. A test asserts the recorder never mutates `Config`.
- **Why not make it authoritative (the rejected "fix the real bug" design).** Making the store feed the rip offset would mean either hand-authoring whipper.conf (forbidden) or forcing `--offset` from a possibly-stale cache — *re-creating* the silent-wrong-offset bug the feature exists to prevent. And whipper's primary backend exposes no serial/WWN, so the fingerprint collapses to the `vm:` (vendor+model) tier for the very identical-drive case per-unit application claims to fix. **Per-drive offset *application* is therefore deferred as hardware-gated** (it needs a real two-drive / BDR-209D run to prove the right offset reaches the right drive). The global override stays global (still functionally wrong with two drives) — but the guard now makes that situation *visible* where today it is silent.
- **Fingerprint scheme:** `wwn:` → `sn:<vendor+model>:<serial>` → `vm:<vendor+model>`, first non-empty tier wins, tier prefix in the key so tiers can't cross-collide and *gaining* a serial later yields a new key (fail-safe re-confirm, never silent stale reuse). Firmware (`release`) is deliberately **excluded from the key** (a firmware flash must not orphan a profile) and surfaced by the swap guard instead. The vendor/model canonicalization is the **same** `canonical_token`/`normalize_combined` core as the AccurateRip lookup and whipper.conf section name, refactored into one place so the three keys can't drift apart (changing it is fail-safe: unknown fingerprint → re-confirm, never a wrong offset).
- **One writer, upgrade rule.** A single `DriveMixin._record_drive_fact` funnels every learned fact into the store (no scattered writes — the Critical-Rule-#6 "one subsystem" principle applied to provenance). `should_replace_offset`: a MANUAL entry always wins (explicit user act); the same source refreshes itself; otherwise an automatic source replaces only a *strictly* lower-confidence record (so a model-list lookup never clobbers a measurement). whipper.conf is only *seeded* into the ledger when nothing is recorded yet — never used to overwrite known provenance; a live disagreement is surfaced by the guard instead.
- **Storage:** a separate `~/.config/platterpus/drive_profiles.json` (not `config.toml`) — a machine-managed, never-hand-edited keyed collection with a different lifecycle than user prefs; stdlib `json` reads and writes it. Never-raises load + atomic save + `schema_version`/`_migrate` stub, mirroring `config.py`. The store resolves its path live from `paths` so an autouse test fixture can sandbox it.
- **Amended 2026-11-13: the ledger IS now the offset authority, per drive** (the owner's rule of 2026-11-12: *"test the drive once, up front, save it per drive"*). The global value had the very defect this KDD foresaw: a second drive the AccurateRip list does not carry ripped silently at the first drive's offset. The two objections above no longer hold: the old ripper's config file is gone (KDD-18), and cyanrip-era drives expose a serial, so the fingerprint separates two units of one model. What keeps a stale record from being forced onto `-s` is the guard this KDD built: Start compares the drive's record with the AccurateRip list and offers the list value unless the record is deliberate (MANUAL or CONFIRMED). One pure function decides (`offset_config.offset_for_drive`), a drive with no record gets None and never another drive's value, and a one-time move (`plan_global_offset_move`, a `global_offset_moved` flag in schema 2 of the store) hands an existing user's global value to the drive whose record already holds it, else to the drive selected when the new version first starts. `Config.override_read_offset` stays the master switch. Still hardware-gated: a real two-drive rig has not yet shown each drive's `-s` in its own log.
- **Lesson:** when a gap names a *correctness* bug ("silent wrong-offset rips") but the correctness fix is hardware-gated, ship the **trust-visibility** layer (provenance + confidence + a loud guard) first — it delivers the gap's intent (the user can *see* and be *warned*) at zero blast radius on the value that makes a rip bit-perfect, and lays the substrate the per-drive override needs later.

### KDD-24 — Tracker-log acceptance is out of scope (cyanrip), by design, not by gap (decided 2026-07, research session)

A research pass asked whether Platterpus rips could ever become *tracker-accepted* (RED/OPS/Orpheus, the gazelle-based private trackers) the way EAC/XLD/whipper rips are. **Finding: no, and the block sits above the audio layer, so there is no honest partial score to chase.**

- **The ripper-identity wall.** The gazelle logcheckers score by **which program produced the log**, not by whether the audio is bit-perfect. OPSnet's/orpheusnet's logchecker (PHP) and RED's EAC/XLD + Python `eac_logchecker` checksum path recognize only **EAC, XLD, and whipper ≥ 0.7.3**. An unrecognized ripper — cyanrip — is hard-set to score **0 / rejected**, regardless of how clean the rip is. This is a *ripper-identity* gate, not an audio-quality gate.
- **The EAC-checksum wall (RED specifically).** RED additionally requires a valid EAC Rijndael-256 log checksum. We already refuse to forge that signature (KDD-11, KDD-13; `docs/eac-parity.md`) — signing a log as if EAC produced it misrepresents *provenance*, not just audio, and is a bannable "faked log" on these trackers.
- **Structural gaps underneath, even if the identity wall didn't exist.** cyanrip also lacks a literal two-pass Test & Copy (it does one CRC'd read, strengthened by `-Z`, not two full disc passes), cdrdao-style gap/INDEX-00 subchannel detection (`docs/eac-parity.md`), and any asserted (as opposed to attempted) cache-defeat signal (KDD-25). None of these are the *actual* blocker — the ripper-identity wall alone already sets the score to zero before any of them are evaluated — but they mean even a hypothetical "cyanrip added to the logchecker" future would still need real engineering, not just a name added to an allow-list.
- **Two corrections to the maintainer's 2026 ripper-landscape research doc**, made while researching this KDD:
  1. **whipper + `whipper-plugin-eaclogger` does NOT genuinely satisfy RED at 100%.** The plugin's EAC-*style* log cannot emit the real EAC checksum (upstream tracks this at [whipper-plugin-eaclogger#7](https://github.com/whipper-team/whipper-plugin-eaclogger/issues/7), open) — so it hits the *same* RED checksum wall as we would. Only whipper's **native** log format is OPS/Orpheus-accepted (via SHA-256, per the ripper-identity allow-list above), and that's a different, weaker claim than "satisfies RED."
  2. **"logchecker-go (pure Go)" is unverified** as a claim about the tracker tooling's implementation language. What's actually verifiable and load-bearing is the **scoring mechanics** — ripper-identity allow-list + (for RED) the EAC checksum requirement — not which language a logchecker happens to be written in. Cite the mechanics, not the claimed rewrite.
- **The deliberate alternative we invest in instead: the open-trust path.** AccurateRip v1/v2 (done, every rip) + CTDB whole-disc verify (KDD-16, hardware-validated 2026-07-07) + an honest, **unsigned**, attributed EAC-*layout* log (`eac_log_export.py`, done — human/diff-comparison only, and its header/footer say plainly it is not a genuine EAC log). This is checkable by anyone against public databases, unlike tracker acceptance, which is a private allow-list decision.
- **The only legitimate future routes back to tracker acceptance** — neither is being built now, both require a fresh sign-off:
  1. **Re-add whipper as an optional secondary backend**, specifically to produce its native, tracker-recognized log format for users who want it. This directly **reverses KDD-18** ("cyanrip is the sole backend") and needs explicit maintainer sign-off, not a quiet re-introduction.
  2. **Upstream advocacy** — ask the tracker communities (who already maintain their own logchecker tooling) to add cyanrip to the ripper-identity allow-list. Outside our control; document the ask, don't build around its absence.
- **Status:** documented, not pursued. No code changes from this KDD. Revisit only via an explicit new KDD if the maintainer decides tracker acceptance is worth one of the two routes above.

### KDD-25 — Cache-defeat is reported as attempted, not measured (decided 2026-07, research session)

EAC's archival header carries a `Defeat audio cache: Yes/No` fact, and whipper could set it from `defeats_cache` in `whipper.conf`. cyanrip has **no equivalent flag and prints no cache line at all** — confirmed against both `adapters/cyanrip_backend.py` (no cache flag is ever built into the argv) and `parsers/cyanrip_log.py` (only `read_offset` and `speed_changeable` are parsed off the finish-log banner; there is no cache field to parse).

- **What cyanrip's engine actually does.** libcdio-paranoia (cd-paranoia) *attempts* cache defeat on every rip — via readahead cache-exhaustion reads and, where the drive supports it, FUA (Force Unit Access). This is a real mitigation, not nothing. But it is **best-effort and drive-dependent**: there is no runtime signal that confirms the defeat actually happened on a given drive, the way EAC's own cache-defeat test can report a measured Yes/No.
- **Decision: keep the measured EAC-export field `"(unknown)"`; never forge `"Yes"`.** `eac_log_export.py`'s `RippingInfo.defeat_audio_cache` already renders `(unknown)` when unreported (comment in the source: "never a fabricated value") — this KDD is the record of *why* that's correct behavior and not a gap to "fix" by hardcoding a value we can't actually observe.
- **The real anti-cache guarantee lives elsewhere.** We don't need a measured cache-defeat bit to prove bit-perfection: AccurateRip/CTDB consensus matching plus `-Z N` secure re-reads (re-ripping until N reads' checksums agree) catch a cache-served stale read the same way they catch any other read error — by disagreeing with the trusted external checksum, not by asserting a drive-behavior fact we can't verify.
- **A measured verdict is deferred, not rejected.** `cd-paranoia -A` (the standalone cdparanoia tool's own cache-defeat self-test) could in principle produce a real measured Yes/No. This is deliberately **not** pursued now: it would mean adding a new host-tool dependency (cd-paranoia is not currently a dependency at all — DEPENDENCIES.md), which requires Critical Rule #3 consideration, a new `DEPENDENCIES.md` entry, explicit deviation-policy sign-off ("adding a dependency not listed in DEPENDENCIES.md" is must-ask territory), and real-hardware validation before the field could be trusted. Revisit only if the maintainer decides a measured cache-defeat verdict is worth a new dependency. *(Superseded 2026-07-24: the maintainer decided exactly that — see **KDD-29**, which implements the measured verdict. This KDD stands as the record of why "(unknown)" was correct until then, and the honesty rule — never forge a "Yes" — still governs: KDD-29 keeps "(unknown)" whenever the probe is inconclusive.)*

### KDD-26 — Update authenticity: offline-key minisign signing, verified fail-closed (decided 2026-07-21)

The in-app updater verifies a download's **SHA-256** against the release's published `.sha256` — *integrity*, but not *authenticity*: a compromised release channel able to swap **both** the AppImage and its `.sha256` would be trusted (2026-07-08 trust audit, item #1). Build-provenance attestation (SLSA via GitHub OIDC + Sigstore, no key) was added as an interim, but the updater doesn't check it and it only proves "built by our CI."

**Decision (maintainer, 2026-07-21): add real Ed25519 release signing with a key the maintainer holds OFFLINE, and make the updater verify it fail-closed.** The offline-key choice is the crux: a signing key living in a CI secret would collapse back to "trust GitHub Actions" — exactly what the SLSA attestation already covers — so it would add almost nothing. A key held offline, with signing done *outside* CI, is the only variant that defends even against a CI compromise. That is the genuine security gain, and it fits the project's trust-first north star.

- **Mechanism (maintainer's pick): the `cryptography` library** for the Ed25519 primitive (the approved new dependency — DEPENDENCIES.md), over the alternatives (PyNaCl, a vendored pure-Python verify, or bundling the `minisign` binary). Rationale: for a security-critical verify path, a vetted, pip-audit-tracked library is the most defensible; the BLAKE2b prehash uses stdlib `hashlib`, so only the Ed25519 verify comes from `cryptography`.
- **Format: minisign.** The maintainer signs with the friendly, ubiquitous `minisign` tool; `update_signing.py` parses the `.minisig` and verifies the **file signature** (both the legacy `Ed` and the prehashed `ED` mode — the latter recommended for the ~240 MB AppImage). The trailing "global signature" over the trusted comment is deliberately **not** checked: it only binds a comment we never read, and skipping it avoids depending on byte-exact concatenation we can't cross-check without the minisign binary. Verify-only — no secret key ever touches the app.
- **Dormant until armed.** `update_signing.PUBLIC_KEY_B64` ships **empty**, so `signing_configured()` is False and the updater keeps its SHA-256-only behaviour — shipping the code changes nothing. Baking in the maintainer's public key is the single deliberate act that **arms** the gate.
- **Fail-closed, and the transition it implies.** Once armed, the updater refuses to install a release whose `.minisig` is missing/unfetchable *or* fails verification (never a fall-through to unverified bytes). Consequence: **the release that first sets the key MUST also be the first to carry a `.minisig`**, and every release after it must be signed — documented in `docs/architecture.md` §6.2 along with the out-of-CI signing ritual.
- **Release-flow change.** Because the key is offline, `release.yml` cannot sign. The maintainer signs the built AppImage locally and uploads the `.minisig` to the release (the ritual is the doc's subject). CI is unchanged; no key lives in CI.
- **Status:** the *verify* side (module + updater wiring + tests, all fail-closed) shipped 2026-07-21, dormant. **It will stay dormant: KDD-37 D9 (2026-09-25) rules that signing is never armed.** **Removed 2026-11-25** on the owner's word (TASKS R239): the module, its updater gate and its tests are gone, the ritual is archived (`docs/archive/release-signing-ritual-2026-11-25.md`), and `cryptography` stays only as a pinned constraint for `sigstore`. The authenticity check an update gets instead is the release's build attestation, verified fail-closed in the updater (`src/platterpus/update_attestation.py`). The 2026-07-08 trust audit is archived (`docs/archive/trust-audit-2026-07-08.md`). *(Until 2026-09-30 this line listed generating the keypair and signing the first release as remaining work.)*

### KDD-27 — An offset-variant AccurateRip match is NOT proof of a reproducible read; re-read by default (decided 2026-07-23 as opt-in, default flipped 2026-09-24)

Real-hardware finding (Bazzite + Pioneer BDR-209D, v0.5.6). Two rips of *The Police — Every Breath You Take: The Classics* were byte-identical on 11 of 13 comparable tracks, but **tracks 3 & 5 produced different full-track audio each rip** (`A26837BC`→`DB4BB8DE`, `6902BCF0`→`E0036697`) — yet both rips reported those tracks as an **offset-variant ("partially accurate") AccurateRip match at confidence 200**. So an offset-variant match confirms the audio matches *a* (shifted) pressing in the DB, but it does **not** prove the read is *reproducible* — the drive can return a different unstable read that still offset-variant-matches. This surfaced only via the cross-rip comparison; a single rip called both "partially accurate" and moved on.

Root cause of the non-reproducibility (not a bug — a deliberate design premise now refined): dynamic secure re-rip (`read_speed_ladder.tracks_failing_accuraterip`) treated an offset-variant match as **proven** and skipped the `-Z` re-read (the premise was "an offset-variant match is a stable read of a differently-offset pressing"). The hardware disproves "stable" for such tracks.

**Decision: keep the fast default, add an opt-in.** Do **not** flip the default to re-read every offset-variant track — that would slow a rip of *every* compilation/remaster (offset-variant is common and usually a genuine pressing difference, not instability), regressing the responsiveness the project treats as a feature. Instead, a new `Config.rerip_offset_variant` (default **False**) + Settings toggle ("Also re-read offset-variant (partially accurate) tracks"): when on, `tracks_failing_accuraterip(..., include_offset_variant=True)` returns offset-variant tracks too, so they get the same secure `-Z` re-read as an AccurateRip miss and converge on a stable, repeatable read. Off = today's behaviour, unchanged. Mirrors the project's "safe default + power-user opt-in" style (goal presets, overread). The cross-rip **comparison** (`--compare`) remains the tool that *detects* the instability after the fact; this setting is how a user *prevents* it up front. (Considered but deferred: an automatic per-rip "not confirmed reproducible" flag on offset-variant tracks — the amber "partially accurate" verdict + the comparison already surface it; a dedicated single-rip warning is a possible follow-up.)

**Amended 2026-09-24 (maintainer decision): the default is now ON, and the "keep the fast default" decision above is superseded.** It was reasoned from one premise: an offset-variant match is *usually a genuine pressing difference*, so re-reading it costs time and buys nothing. Two things measured since then undo it. **(1) What the match checks.** cyanrip's `Accurip 450` is a checksum over **one frame** of the track (`cyanrip@df91ae7:src/checksums.h:74-78`), so "matches Accurip DB … partially accurately ripped" says nothing about the rest of the track. **(2) It passed wrong audio twice.** On the 2026-09-24 acceptance run, section J's track 1 read `0E91CD1A`, while the five other reads of that track in the same bundle gave `B0D122E7`, an exact AccurateRip match (`docs/handshake/artifactsround26/round26aftercancel.log`); the fork found the same wrong read on 2026-09-11 on another build (their round 26 lap 6 §B). Both were kept as "partially accurate" because this setting was off, and our report called the cause "an offset-variant pressing", which nothing measured. So the old default traded the archive for speed, and *fail-safe is defined against the thing being protected*. What changed: `config.DEFAULT_RERIP_OFFSET_VARIANT = True` is the one default that `Config`, `RipParameters` and `describe_rip_plan` all read; Fast Verified and Portable carry it, so `secure_rerip_dynamic` is now the only field that makes Archival Exact a different rip; and config schema v8→v9 turns a saved `false` on **once**, like v6→v7, because every v8 file carries the field explicitly and a saved `false` cannot say whether it was chosen or inherited. Without that step, an untouched Fast Verified config would also stop matching its own preset and show as "Custom". The cost is the one this KDD named: re-read time on offset-variant tracks (in dynamic mode only, bounded by `secure_rerip_matches`), and none on a disc that has none. **Amended again, same day: the premise was wrong on the mechanism too, not only on the numbers.** "Usually a genuine pressing difference" cannot be true of this check: a pressing shifted by an offset moves frame 450 as well, and a pressing someone submitted matches its own whole-track entry exactly (`cyanrip@df91ae7:src/accurip.c:304-317`). So our screens, report sentence, help and the Settings option (now *"Also re-read tracks where only one frame matched AccurateRip"*) say what matched and name no cause (`one_frame_match.py`). The config key keeps its historical name. The EAC-compatible log keeps its wording until round 27, under round 7 lap 11's H4 agreement. Regression tests: `tests/test_rip_worker.py::test_a_one_frame_offset_variant_match_is_re_read_by_default` (fed the real section J log) and the v8→v9 tests in `tests/test_config.py`.

**Amended 2026-09-28 (the Full acceptance run on 0.6.61 with `.17`): which read the auto-fix keeps is decided by AccurateRip first, then by convergence.** The re-read this KDD turned on had a rule of its own for what to do with the result: keep it only if it converged. On the Full acceptance run that rule deleted the better read. The first whole-disc rip read track 3 as `15D16895`, with no whole-track AccurateRip match. The auto-fix re-read it at `-Z 2`, and the reads were `59D352DD`, `E5BEB068`, `59D352DD`. Two agreed, one short of what `-Z 2` asks, so it "did not converge", and the kept read, which AccurateRip v1 (confidence 128) and v2 (200) both matched, was deleted with its temp folder. The album shipped `15D16895`, and the status line said we had *"kept the best read"*. The secure re-read rip of the same disc converged on `59D352DD` three times (`docs/handshake/artifactsround28/README.md`).

**Decision:** `verdict.reread_supersedes` keeps the re-read when it matches AccurateRip and the first read does not, keeps the first read when the reverse holds (even over a converged re-read), and leaves the old rule to decide the rest. The two are different evidence: convergence is our drive agreeing with itself, and an AccurateRip match is other people's rips of the same pressing agreeing with ours, so where they disagree the independent witness wins. The report records why a re-read was kept (`read_speed.retried_tracks[].replaced_because`, schema v30), because `converged: false, replaced: true` is now a real record. **Lesson:** a keep-or-discard rule written on one kind of evidence discards the other kind without saying so; ask of any such rule what it does with a result that is better by a measure it does not read.

### KDD-28 — Log integrity checksum: equal-or-stronger than EAC's, honestly labelled ours (decided 2026-07-24)

Maintainer directive: *"I am not asking you to forge anything to look like EAC, we want to be up front we are NOT EAC. What I want is a checksum that is at least as strong as EAC's."* This refines KDD-11's "weaker integrity" note, which conflated two different guarantees a log checksum provides:

- **Integrity / tamper-evidence** — "has this log been altered since it was written?" EAC answers this with a **SHA-256** of the normalised log text, then obfuscates it with a fixed (long-since reverse-engineered) key so only EAC's own *Logchecker* recomputes it. Cryptographically the strength is SHA-256; the key adds no integrity strength, only a verification gate.
- **Provenance** — "did *Exact Audio Copy* produce this?" The secret key is what makes EAC's footer double as a provenance attestation that trackers trust. Reproducing that exact footer over our cyanrip output would be **forging provenance** — the bannable "faked log". We do not, and KDD-24/KDD-13 keep tracker-log acceptance out of scope.

**Decision.** Give the EAC-*layout* companion log (`eac_log_export.py`, opt-in `write_eac_log_after_rip`) its own integrity checksum that is **at least as strong as EAC's for integrity, without touching provenance**: a **plain, un-obfuscated SHA-256** of every byte above the footer, on a self-describing line — `==== Platterpus log checksum (SHA-256 of the text above; NOT an EAC checksum): <hex> ====`. Same hash primitive as EAC (equal integrity strength), but **openly verifiable** with a standard tool and no secret key (`head -n -1 "<name> (EAC-compatible).log" | sha256sum` reproduces the hex) — arguably *stronger* as an integrity signal precisely because anyone can check it, where EAC's requires their Logchecker. It is worded so it can never be read as EAC's `==== Log checksum <hex> ====` marker (tests assert this), and the existing "NOT signed by Exact Audio Copy" disclaimer stays. `verify_eac_style_log_checksum()` re-checks a rendered log in-process and returns `None` for any log without our footer (e.g. a real EAC log). This is the "same with everything else" principle applied to the checksum gap: match-or-beat EAC's rigor, stay honest about not being EAC. (The per-file audio SHA-256s in the `.platterpus.json` report — `checksums.py` — are unchanged; they answer "did the *audio* change since the rip", a complementary long-term guarantee.)

### KDD-29 — Measured cache-defeat verdict via `cd-paranoia -A` (decided 2026-07-24)

Maintainer directive (part of the "all four EAC gaps, honestly not-EAC" push, and the sign-off KDD-25 was waiting on): give the EAC-compatible log's `Defeat audio cache` a *measured* Yes/No that is **at least as strong as EAC's, without forging**. EAC's field is itself an empirical drive probe (it times a read/re-read during drive setup); the equal-or-stronger honest analogue is to run our own probe and label it as ours.

**Mechanism: `cd-paranoia -A`.** `cd-paranoia` is **libcdio's** copy of the cdparanoia tool — the *same read engine cyanrip uses* (libcdio-paranoia). Its `-A` (analyze-drive) mode runs the drive's cache/timing self-test, so what it finds about this drive's cache is a valid statement about the reads the actual rip performs (the honest bridge — not an unrelated tool). We add it as a **new optional dependency** (the maintainer's explicit deviation-policy sign-off — "adding a dependency not listed in DEPENDENCIES.md" is must-ask; granted here), routed like cyanrip: host-exported from the `ripping` container (`~/.local/bin/cd-paranoia`), so it runs inside the container against the mapped device (Critical Rule #3). It never opens the raw device from the GUI process.

**Design decisions:**
- **New adapter (`adapters/cache_probe.py`)** — Critical Rule #1: the sole place that knows cd-paranoia's argv + output shape. Pure argv builder + a **never-raises** parser (`parse_cache_analysis`, with a hypothesis property test) + a `probe_cache_defeat` that runs it off the GUI thread via an injectable runner. The verdict **defaults to `None` (unknown)** and becomes `True`/`False` only on a clear signal — the honesty gate: *never fabricate a "Yes"* (KDD-25 still governs). The cache-verdict signal phrases are centralized constants, explicitly **hardware-tuned** against the first real `-A` capture on the BDR-209D (until then the parser stays conservative — an unrecognized report is honestly "unknown").
- **Reuses the dormant `DriveProfile.cache_defeat` seam** (built whipper-era, KDD-23): the probe is triggered from the Set up drive wizard (a new "Analyse cache" action, gated on a new `RipBackend.supports_cache_analysis()` — True for cyanrip, distinct from `supports_offset_detection()` which stays False). The verdict is recorded per drive through the single `_record_drive_fact` funnel, shown in the disc panel's new "Cache defeat" row, and folded into the parsed `RipLog.ripping_info.defeat_audio_cache` (via `dataclasses.replace`, **fill-only** — never overwrites a value a log actually carried) so the EAC-compatible log and JSON report show the measured Yes/No.
- **Optional + non-blocking.** cd-paranoia is `optional=True` / `from_setup_wizard=True`; the wizard installs+exports it as a **final, deliberately-last step** that is *not* part of `is_ready()` (cyanrip + flac). If its package can't be resolved on some system, the ripper is still fully set up — only that one row shows a ✗, and the verdict stays unmeasured. Absent cd-paranoia changes nothing about ripping.
- **Hardware-gated finalization — ✅ CLOSED 2026-07-26 (first real run).** All three gates cleared, and the run found five defects the code-side work could not have: (1) the wizard's `dnf install /usr/bin/cd-paranoia` provides-install **and** the `distrobox-export` both succeeded on a real Fedora container (previously flagged unverified); (2) the `-A` output was captured and is now the committed fixture `tests/fixtures/cdparanoia_A_bdr209d.txt`; (3) the conservative signal table turned out to be **correct** for this drive — it already returned `defeat=True, cache_sectors=140` on the real text, and the `Backseek flushes the cache as expected` line was promoted to the primary signal because it is cd-paranoia's *specific* cache-defeat statement. **The real defect was the timeout:** `_PROBE_TIMEOUT_S` was 90 s and `-A` exceeded it (app log: probe started 14:05:31, timed out 14:07:01 = 90.009 s), because `-A` runs a seven-point seek/read timing sweep plus a full cache analysis. Raised to 600 s. Also fixed: an unknown verdict now names its cause and logs the captured output (it previously collapsed "not installed" / "timed out" / "unrecognised" into one undiagnosable string, which is *why* the timeout went unnoticed), and the wizard no longer reports "Finished with issues." for a successful cache-only run.
  - **Durable lesson:** a probe whose failure modes are indistinguishable is a probe you cannot debug. The verdict logic was right all along; the 90-second ceiling was wrong, and the UI's single "could not be determined" hid which of five causes had fired. Any new external probe should name its failure cause and log the tool's own output on an inconclusive result *from the start* — the cost is a few lines and it turns a hardware round-trip into a log read.

### KDD-30 — EAC-style Test & Copy = surface cyanrip's `-Z` convergence (decided 2026-07-24)

Second of the "all four EAC gaps, honestly not-EAC" push. EAC's secure mode does a **Test** pass and a **Copy** pass and prints both CRCs; their match is the proof the extraction is *reproducible* (two independent reads produced identical audio). cyanrip has no literal two-labeled-pass mode — but its **`-Z N`** ("re-rip a track until N reads' checksums agree") delivers the *same guarantee* by a cheaper mechanism: a converged track was read ≥2 times and produced the identical CRC each time. So we already *had* Test & Copy's assurance; the gap was purely that we didn't **present** it in EAC's shape.

**Decision: render, don't re-rip.** Do **not** add a separate second full read-pass to imitate EAC's two-pass structure — that would double rip time to re-derive a guarantee `-Z` already gives (and the dynamic path, KDD-27's cousin, already re-reads marginal tracks). Instead:
- **`eac_log_export._crc_lines`**: when a track was confirmed by ≥2 agreeing reads (`rip_count >= 2` or `secure_rerip_converged is True`), render the converged CRC as an EAC-style **Test CRC == Copy CRC** pair (they are *provably equal* — that is what convergence means) plus an honest note ("Test and Copy CRC identical — confirmed across N secure re-reads"). A single-read track (— `-Z` off, or a clean track on the dynamic fast path) still shows only a **Copy CRC**: we never fabricate a second "test" read that didn't happen. A backend that natively reports a distinct `test_crc` (whipper's real dual read) is rendered verbatim. The honesty rule mirrors the checksum/cache decisions (KDD-28/KDD-29): match EAC's rigor, never fake its output.
- **Whole-disc mode surfaced.** The default dynamic path only double-reads *marginal* tracks, so most tracks show a lone Copy CRC — not the every-track Test & Copy an audiophile expects. The existing `Config.secure_rerip_dynamic` (previously hand-edit-only) is now a Settings checkbox **"Verify every track with a second read (EAC-style Test & Copy)"** (checked = dynamic **False** = `-Z` on the whole disc; default unchecked = today's fast path). Needs `secure_rerip_matches >= 2` to have a second read to compare (stated in the tooltip/guide). Independent of the goal preset, same pattern as `rerip_offset_variant`.

No new parser work — `rip_count` and `secure_rerip_converged` were already parsed (KDD-27 era). Purely a rendering + one-checkbox change, so it's the cheapest of the four gaps.

**Amended again 2026-07-26 (third run, v0.5.10) — the deeper half.** The first amendment folded in the *convergence* fact but not the *CRC*, and the third run exposed why that was half a fix: when a re-rip produces **different** audio and is swapped in, the first-pass record describes bytes that no longer exist. Both the EAC-layout log and the JSON report printed the discarded read's CRC beside the shipped file's name (track 3: log `52DFDF7D`, file `3D8FCF0C`), and the new Test-and-Copy note then attached a convergence *proof* to the wrong value — a regression the amendment itself introduced. The same reasoning applies to the per-track AccurateRip verdict: it is a claim about specific bytes, so after a swap it must be the swapped-in read's. The worker therefore keeps each swapped track's **parsed re-rip record** (`swapped_track_records`) and `_merge_shipped_track` folds its measured fields over the first pass — identity fields (`number`, `filename`) deliberately excluded, and an unreported field never allowed to erase a real one (deleting a known fact is worse than the stale value being fixed). Note the shape of the near-miss: cyanrip's `.log` had carried a correct written **swap addendum** since the auto-fix shipped; our own renderings simply didn't implement the same supersession. *When one output already documents a correction, the others owe the same correction — a prose addendum in one file is a design note, not a fix.*

**Amended 2026-07-26 (second v0.5.9 hardware run).** "Rendering only" was true of the *log*, but not of the *data reaching* it: the album's whole-disc `.log` records the **first** read pass, so a track the per-track auto-fix later re-read and swapped in parsed as `secure_rerip_converged=None` and rendered a lone `Copy CRC` — the Test & Copy proof we had actually earned was dropped on exactly the tracks that needed it. `main_window_rip._apply_auto_fix_results` now folds the auto-fix's per-track result into the parsed `RipLog` before the report and the EAC-layout log are written (fill-only, same shape as `_inject_measured_cache_defeat`). The honesty gate is that **only a track that both converged *and* was swapped in** may be marked: a converged re-read that never replaced the album's file leaves the shipped bytes single-read, and must be described as such. Generalized lesson — same as the incomplete-rip banner in v0.5.9 — *when the app learns a fact after the ripper's log is written, the renderer must be told; a log is only as honest as the data it is handed.*

**Correction 2026-10-26 (the EAC parity plan of record, §7; checked against EAC's own page).** This KDD's first sentence is wrong about EAC, and the decision does not depend on it. EAC's *secure mode* does not do a Test pass and a Copy pass. It reads every audio sector at least twice, or relies on the C2 error information some drives return, and re-reads a sector with a read or sync error until 8 of 16 reads agree, at most 82 reads, then tells the user where a possible error is ([EAC: Extraction Technology](https://exactaudiocopy.de/extraction-technology/), read 2026-10-26). *Test & Copy* is a separate choice: two whole reads of each track, their CRCs compared. Our three EAC baselines used both, `Read mode : Secure` and a `Test CRC` on every track (`output_reference/EAC_*/…log`, lines 9 and 59 onward). Trackers score the two apart: `OPSnet/Logchecker@ca56547:src/Logchecker.php:1350-1352` deducts 10 for no Test & Copy and then asks separately whether secure mode was used. So `-Z` gives Test & Copy's guarantee (whole reads that agree), not secure mode's per-sector checks; in our pipeline those are libcdio-paranoia's (`docs/eac-parity.md` Part E §E4). The text above stays as written.

### KDD-31 — Read offset: confirm on the user's unit via AccurateRip, not a from-scratch Key-Disc finder (decided 2026-07-24)

Third of the four EAC gaps. EAC's **Key Disc** offset finder rips a disc whose offset is known to AccurateRip and derives the drive's read offset from the match. Two honest observations shaped the decision:

1. **The offset is already correct for listed drives.** Platterpus fills the offset from the bundled AccurateRip drive-model list (auto-applied, healed on disagreement — see `main_window_rip`), verified +667 on the BDR-209D. A from-scratch finder mainly helps drives *not* in that list.
2. **A from-scratch finder is a heavy, hardware-gated lift with no in-tree primitive.** It needs an AccurateRip **CRC calculator** (we have none — cyanrip computes AR matches itself; our `ctdb/crc.py` is a different algorithm), raw-PCM extraction, and per-offset CRC search against the AR DB. Big, and it partly duplicates what cyanrip already does.

**Decision: ship the equal-or-stronger *confirmation*, defer the from-scratch finder.** The point of an offset finder is a *trustworthy* offset; a rip that matches the AccurateRip **global consensus** is exactly that proof, on the user's own unit — and *stronger* than a one-shot Key-Disc check because it re-earns itself on every matching rip. So:
- New provenance source **`OffsetSource.ACCURATERIP_CONFIRMED`** (MEDIUM alone — HIGH is still earned only by agreement). After a successful rip with ≥1 AccurateRip-verified track (the shared `track_accuraterip_verified` rule) and an offset override applied, `_confirm_offset_from_accuraterip` records the applied offset under this source. When it agrees with the stored `ACCURATERIP_LIST` value, `reconcile_offset` promotes to **CONFIRMED/HIGH** — the disc panel's trust line then reads "confirmed — two independent sources agree". Best-effort, never raises; records only a real match, never for a CD-R/unlisted disc, never without an applied offset.
- This reuses the whole drive-profile agreement model (KDD-23) — no new storage, no new UI surface, just a new source + one post-rip hook.

**Deferred (honest scope line):** a from-scratch empirical finder for a drive *absent* from the AccurateRip list. That belongs with the heavier ripper-engine work — see `docs/cyanrip-fork.md` (Parts A, C and D); if we build an AR-CRC primitive for a fork, the finder rides on it. Recorded as future work, not a silent omission.

### KDD-32 — INDEX 00 pre-gap + the cyanrip soft-fork as the committed upstream-fix mechanism (decided 2026-07-24)

Fourth EAC gap, and the maintainer's explicit direction: *"for the gap we need to start thinking about forking cyanrip for this and other issues that are upstream and we need to fix."* This elevates the soft-fork from *prepared-but-unexecuted research* (`docs/cyanrip-fork.md` Parts A to D, and the former `scripts/cyanrip/` kit, retired 2026-12-19) to the **decided delivery mechanism** for the fixes Platterpus needs that live in cyanrip.

**Why INDEX 00 is a fork problem, not a Platterpus one.** Platterpus only *consumes* cyanrip's `.cue`; it never post-processes it. So INDEX 00 pre-gap markers appear the moment the `~/.local/bin/cyanrip` we run emits them — there is essentially no Platterpus code to write. The blocker is purely *which cyanrip we build*:
- The deployed COPR package is the **2-year-old v0.9.3.1 tag**, which emits only `INDEX 01`. **Hardware-confirmed 2026-07-26:** `grep -nE "INDEX|PREGAP"` on a 14-track rip's `.cue` returned 14 lines, every one `INDEX 01 00:00:00` — no `PREGAP`, no `INDEX 00`. The gap is real on the deployed binary, so the build-from-source step below is required, not speculative.
- cyanrip **`master` already** synthesises a track-1 pregap from the TOC and its `cue_writer.c` emits `INDEX 00`/`PREGAP`/`INDEX 01` (source-confirmed 2026-07-07; it also merged PR #127, cdrdao TOC support).
- The exact-pregap + true-HTOA accuracy layer is **PR #115** (UltraFuzzy, open, subchannel-Q via MMC), still mid-revision.

**Decision.** Adopt the soft-fork's **`platterpus` integration branch** (`master` + our rebased topic branches) as the cyanrip the `ripping` container builds and exports — replacing the stale tagged package. That single change (build cyanrip from source at a pinned commit, `host_setup.py` §4 of the soft-fork doc) delivers INDEX 00 from `master` for free, and carries **PR #115** as a topic branch until it lands upstream, delivering exact pregaps + HTOA. The **real, accepted cost** is a new maintenance commitment: building cyanrip from source in the container and rebuilding on rebase, with the built commit recorded in the rip report's build-info. This is the trade the maintainer signed off on.

**The fork's target set (this KDD makes it the standing plan, PR-first — the fork is the staging area/fallback, never the goal):**
1. **`fix/meta-colon`** ⭐ — the `-a`/`-t` colon-parsing bug (removes our U+2236 workaround). Verified patch + ASan/UBSan proof ready.
2. **`feat/encoder-opts`** — libavcodec encoder-options dictionary (`--enc-opt key=value`; `-O` is cyanrip's over-read flag) so FLAC compression et al. are reachable.
3. **`feat/pregap` (carry PR #115)** — subchannel pre-gap / INDEX 00 / HTOA. We do **not** open a rival PR; we help land #115 (hardware-test on the BDR-209D, review) and carry it on the integration branch meanwhile — the INDEX-00 driver for this KDD.
4. **Future rider — AccurateRip-CRC primitive** for the from-scratch offset finder deferred in **KDD-31**: if/when we build an AR-CRC calculator, it can live as a cyanrip patch (or a Platterpus module) and the finder rides on it. Recorded so the deferral has a home.

**Execution is out-of-session by necessity** (already documented in the soft-fork doc §0): this cloud session is scoped to `rmccann-hub/platterpus` (cross-owner `add_repo`/GitHub token can't reach `cyanreg/cyanrip`), has no C toolchain, and no disc — so forking, building, PR #115 testing, and the container build-from-source all happen in a repo-seeded Claude session or on the Bazzite rig. The Platterpus side stays unchanged until the container runs a cyanrip that emits INDEX 00 (then it "just works", and each landed patch retires its Platterpus-side workaround behind a version guard — soft-fork doc §5).

---
### KDD-33 — The setup wizard installs the pinned fork; "which build" is a first-class, tri-state, user-visible fact (decided 2026-08-03)

KDD-32 decided the soft-fork *is* the cyanrip Platterpus runs. It did not say who installs it, and the answer in practice was "the maintainer, from a terminal, following a step in a test plan". That step never ran: every rip through v0.6.2 — including the AccurateRip-verified hardware runs — was made with the stock COPR `cyanrip 0.9.3`. The maintainer found out by reading the dependency dialog and asking why their branch wasn't distinguished.

**Two decisions, and the second is the one that generalises.**

**1. The wizard builds it.** `deps/host_setup.py` gains a `cyanrip_fork` step, after the stock install and export: install build deps (read off the fork's own `src/meson.build` at the pin, requested as `pkgconfig()` virtual provides so Fedora's `ffmpeg-free-devel` and RPM Fusion's `ffmpeg-devel` both satisfy them), clone-or-fetch, **detach onto the handshake-verified pin**, compile, install to `/usr/local/bin/cyanrip`, re-export, and **verify the installed binary prints `platterpus-fork-g<pin>`** before the step reports done.

- *Why after the stock install rather than instead of it.* The COPR package is fast, GPG-signed, and pulls in every runtime library the fork also needs. Keeping it means a failed source build leaves a **working ripper** rather than none — the step is additive, and its failure is reported honestly as "you are on stock cyanrip", which is both true and recoverable. Zero-terminal (KDD-17) was never worth buying at the price of a possibly-unrippable machine.
- *Why build rather than package.* The fork is a moving pin governed by a bidirectional handshake, not a release. Packaging it would add a second release process and a second thing to keep in step; building the pinned commit means the binary cannot be newer or older than what both sides verified. The pin lives in exactly one module (`deps/fork_source.py`) and a test asserts it matches the newest **closed** round under `docs/handshake/`.
- *Why the probe asks the exported binary.* Not "does a source tree exist", not "is there a file in the container" — those can all be true while `~/.local/bin/cyanrip` still wraps the COPR build, which is precisely the state that went unnoticed for a release. It runs `-V` and classifies, and a fork build from an **older pin** counts as not-done so a re-run rebuilds it.

**2. "Which build" is a reportable fact wherever a version is shown.** The fork keeps upstream's version string byte-for-byte on purpose (its `meson.build` sets a separate `PROJECT_FORK_ID`), which is the right call and makes the version number **the one fact that cannot answer "is this my fork?"**. So a bare version is not an acceptable answer anywhere a user is deciding whether to trust a rip. `ripper_identity` was already the single shared classifier for the EAC-style log, the JSON report and `--doctor`; the dependency dialog was the surface that had been missed, and the generalised rule is that a *new* surface showing a tool version must route through the same classifier rather than inventing a phrase. Mechanically, a dependency that cannot be identified by version alone declares a `build_note` on its registry spec (`deps/build_notes.py`) — so a second such tool is a registry entry, not a special case in the UI (Critical rule #6).

**Tri-state, non-negotiable.** `fork` / `stock` / **`unknown`**. An unrecognised build tag is never reported as "unmodified upstream": that is a claim, and we do not have it. Same discipline as `Pregap LSN: unknown`, `Accurip: disabled`, and the `rip_completed` footer.

**Cost accepted.** A source build in the container on first setup (minutes, network-dependent) and a rebuild whenever the pin moves. The alternative — a manual step in a document — was measured at 0% compliance over three releases.

### KDD-34 — A moving dependency pin gets a terminal install path, and provenance is derived from content rather than from a build tag (decided 2026-08-03)

KDD-33 put the fork install inside the setup wizard. Within one day, handshake round 6 exposed two gaps in that — both structural, neither about the wizard being wrong.

**1. The pin moves faster than releases do, so it needs a route that is not a release.** Round 6 asked us to pin `ad65a24`; round 6b withdrew it hours later (it returned silence on disc-image rips); the r2 pin file then moved it again to `2f950c8`. Three pins in one day. The wizard that installs a pin **ships inside a Platterpus release**, so a user on the previous build has no in-app route to a newer ripper at all, and the release cycle is the wrong granularity for something that changes hourly.

`platterpus --install-ripper` is that route: the wizard's steps from the terminal, before `QApplication`, printing each step as it lands. It drives the **same step engine** (`deps/host_setup.HostSetup`) rather than a documented shell snippet — a copied snippet would be a second description of the install and would drift the first time a build dependency changed (Critical rule #6). Its verdict keys on `is_ready()`, not on "no step failed", because `cd-paranoia` is optional and deliberately last: an unmeasured cache verdict must not read as "the ripper is not installed".

- *Why not just release faster.* A release is a CI cycle, an AppImage build, a changelog and a version bump, and it is the right ceremony for Platterpus changes. It is the wrong ceremony for "the ripper's pin moved and the code is identical".
- *Why the flag prints the pin and the expected build tag.* It is the one fact the user cannot check any other way before a rip. Two builds of this fork differ only by their banner, and one of the three pins offered this week silently returned silence.

**2. A build tag names a commit, not the content that was built — so provenance must be derivable from the artifact.** `meson`'s `vcs_tag` bakes in `git rev-parse --short HEAD`, which reports the commit; build from a dirty tree (or a stale configure) and the banner names a *different* tree, silently. Round 6 delivered two consecutive golden references whose banners were three commits behind the pin, and both were provable from content: one carried a log line absent from its named commit's source; the other logged a paranoia read-chunk count introduced two commits later. That second one is the useful half — **the read-chunk count is a behavioural fingerprint of the fix**, so the artifact settled its own provenance when its banner could not.

Three consequences, now standing:

- **Our classifier keys on the fork *id*, never on the pinned sha.** A banner we did not produce cannot be required to match a specific commit; requiring it would report a genuine fork build as unrecognised. "Which fork" and "which commit of it" are separate questions and only the first is answerable from a banner.
- **Our *verify* step does require the pinned sha** — and that is not a contradiction. It checks a binary *we just built* in a tree we clean and detach ourselves, where HEAD is the pin by construction. Requiring an exact match is correct where we control the build and wrong where we do not.
- **`--dirty` in the build tag is reinstated as a handshake ask.** Previously listed as "agreed, not asking". It is the fix for the mechanism, and this round is the evidence that the mechanism fires in practice.

**Also decided here:** where the pin is a *docs-only* commit above the last source change (as `2f950c8` is — its `src` tree is byte-identical to `25a2265`'s), we pin it anyway, because the pin decides the banner and the banner is what identifies the release. The pin is an *identification* choice, not a compilation one, and `deps/fork_source.py` says so where the constant lives.

---

### KDD-35 — A version number is a claim about the field, not about CI (decided 2026-08-19)

**Decision.** Version thresholds are gated on *evidence from hardware in people's
hands*, not on a green suite. **What each version needs is the table in
`docs/testing.md` §5B → *The thresholds*, the ladder's one home** (the owner,
2026-12-09, Q9: *"Do recommended"*); this entry keeps the decision's record and
its dated amendments, and states no bar of its own. The reasoning and the evidence
ledger are in §5B too; `tests/test_no_stale_version_claims.py` §3 refuses a bump
the ledger does not support.

**Amended three times, and this KDD carried none of them until 2026-09-13** — which
is the decision log failing at the one thing it is for. All three were live in
`CLAUDE.md` and `docs/testing.md` while this entry described the original ruling:

* **2026-08-21 — the next minor is `0.7.100`, gated on a FULL hardware pass**
  (*"fresh start, rip, every test there is, all of them"*). The gate moved far
  earlier than 0.9.1 and this file did not mention `0.7.100` at all. The jump to
  `.100` is the maintainer's numbering, not a typo — do not "correct" it to 0.7.0.
* **2026-08-26 — "error free" is about what a failure MEANS, not how many there
  are.** Zero failures in the **archival** sections (accuracy, provenance, the
  records that make a rip trustworthy); UX failures recorded, triaged,
  non-blocking. **The classification is a property of the TEST, declared in
  advance** — never a judgement made about a failure after seeing it, because
  *"the five failures were each understood"* is the exact sentence 2026-08-19
  disproved. A UX failure stays non-blocking only while it is its **own** defect;
  sharing a root cause with an archival one makes it archival.
* **2026-09-13 — the diversity clause moved onto 0.9.1.** Previously every such
  clause sat on 1.0.0 and 0.9.1 was a pure count. The maintainer's words: *"me
  passing full tests, even if different, on the same version of linux and hardware
  should not allow a 0.9.1."* Two passes on one rig answer *was it luck* and say
  nothing about *is it green only because of this machine*.
* **2026-10-12 — the two-pass bar moved from 0.9.1 to 0.8.1.** The maintainer: *"if
  we get a second green run on a different drive/rig, it should bump to 0.8.1, not
  0.9.1."* The bar itself is unchanged (two `full-green` rows, two machines, two
  distros); the version it unlocks moved down, so it now gates every version from
  0.8.1 up and nothing is easier to reach. `tests/test_no_stale_version_claims.py`
  gates at 0.8.1.

**Status, 2026-12-27:** the ledger carries forty-five rows, and eight are `full-green`:
the 2026-10-07 Full acceptance run on app 0.6.66 and the 2026-10-12 Full acceptance run on app 0.7.103, both
against `ca3f3ea` (`.21`), the 2026-10-13 Full acceptance run on app 0.7.104 against `200530e`
(`.22`), round 32's test, and the 2026-10-16 Full acceptance run on app 0.7.106 against `891c79e`
(`.23`), round 34's test, the 2026-10-26 Full acceptance run on app 0.7.113 against `ca0f097` (`.26`), the 2026-10-28 Full acceptance run on app 0.7.114 against `5aeefc4` (`.27`), both round 36's, the 2026-10-29 Full acceptance run on app 0.7.115 with `.27` the approved default, and the 2026-11-03 Full acceptance run on app 0.7.117 against `3f288fb` (`.28`), round 37's, each with no failure and with E2 N/A on this drive (the
maintainer's rulings, with E2 recorded as not covered). The first met `0.7.100`'s gate.
The 2026-10-14 run on 0.7.105 is `partial` for one ARCHIVAL step that could not run (K2's
cover-art check, blocked by the Cover Art Archive's HTTP 500). Every other row is
`partial`, the four 0.7.112 runs of 2026-10-21 and 22 among them, and each one's reason is in `docs/testing.md` §5B. All forty-five rows are
**one** machine and **one** distro, the BDR-209D on Bazzite, so 0.8.1's floor of two
`full-green` rows on two machines and two distros is still one machine and one distro
short.

**Why.** The implicit gate was "the tests pass", and the maintainer corrected it:
*"we have only tested on my rig, my hardware. we need more people, more hardware,
more linux distros, to get up to v1.0.0 proper."* A green suite is a statement
about this repository on a CI runner; a version number is a statement about the
software in somebody's hands. This project has the measurement to prove they
differ — every defect that mattered in August was found on hardware by a person,
with the suite green throughout, and three of them were in the very feature built
the day before to make reporting easier.

**Why "all at once" is the operative words in the 0.8.1 bar.** A run of
`pass=55 fail=5` whose five failures are each separately explained is not a pass.
On 2026-08-19 those five all descended from **one** defect nobody knew existed
(the rescan cancel-scoping bug, KDD-none, fixed same day) — so a rule that
accepted "understood failures" would have accepted five symptoms of a live bug.

**Why the field-evidence bar cannot be earned by working harder.** It is a
*coverage* bar, not a quality bar. No amount of diligence on one rig turns one
configuration into many, so the requirement is written down rather than left to
release-time judgement — the temptation at 0.8.9 will be to reason that things
seem fine.

**Consequence accepted.** 0.9.0 (1.0.0 until 2026-12-09) is blocked on something
outside the maintainer's sole control: other people running it. That is the
point. A release called ready that only its author has ever run is a claim the
evidence cannot carry, and shipping it would make the number meaningless for the
users it is aimed at.

**Amended 2026-12-09 (the owner): the field-evidence bar moves to 0.9.0, and
1.0.0 is left without one.** *"we sould probably move the 1.0.0 goal to make it
0.9.0 since its still pretty unfinished"*; chosen: *"0.9.0 takes 1.0's bar
(Recommended)"*. The bar itself is unchanged. 1.0.0 now claims something not yet
written down, so `tests/test_no_stale_version_claims.py` refuses every version
from 1.0.0 up (`ONE_POINT_OH_HAS_A_BAR`) until the owner names its bar and
`docs/testing.md` §5B states it. Nothing became easier to reach.


### KDD-36 — Our log is the long-term goal; the EAC log is a faithful, unforged compatibility artifact (decided 2026-09-21)

**Maintainer directive**, in full because the framing is the decision: *"keep the
eac log as true as you can to eac format without forging anything. keep our log as
true, full, and up to date as you can. your goal is to make our log format the
accepted and true log, with better diagnostics, reporting, etc. but we are not
there yet, we are only just started."*

**Decision.** Two logs, two different jobs, and now an explicit ordering between
them.

- **The EAC-layout export is a COMPATIBILITY ARTIFACT.** Track EAC's format as
  closely as honesty allows, and never one step further. It exists so a human can
  diff our output against an EAC rip and so people who expect that layout can read
  ours — not because it is the better record. `CLAUDE.md`'s consolidation rule
  already carves it out (*"an EAC-compatible log must stay as close to the EAC
  original as possible without forging it"*); this KDD is the reason why.
- **Our own log is the ASPIRATION.** Keep it true, full and current — and weigh
  work on it as work on a candidate reference format, not on a debug file.

**What "without forging anything" forecloses, permanently.** The Rijndael-256
checksum that proves EAC produced a log; a `Defeat audio cache: Yes` we cannot
measure (KDD-25); any field asserted rather than observed. Signing a log as if EAC
made it misrepresents **provenance**, not audio, and is a bannable faked log on the
trackers that check it (KDD-11, KDD-13, KDD-24). None of that changes here. The
export's header and footer say plainly it is not a genuine EAC log, and they stay.

**How this relates to KDD-24, which it does not reverse.** KDD-24 found tracker
acceptance unreachable and chose not to pursue it: the gazelle logcheckers score by
*which program produced the log*, so cyanrip scores zero before the audio is
evaluated. That remains true and we still do not chase their allow-list. What
changes is the *direction of the ambition*: KDD-24 framed the open-trust path
(AccurateRip + CTDB + an honest unsigned export) as the **alternative** to
acceptance. This reframes it as the **route to it** — the aim is for our format to
become a record others accept on its merits, rather than for us to be admitted to
a list built around somebody else's tool.

**And the last clause is load-bearing: *"we are not there yet, we are only just
started."*** A format with that ambition invites two failures this project already
knows by name:

1. **Claiming the standard before earning it.** The honest position today is that
   our log carries *more diagnostics* than EAC's — exit codes, exact argv, the
   ripper build tag, per-track paranoia counters, CTDB whole-disc verification —
   and carries *less proof of provenance*, because we refuse the one mechanism that
   would supply it. "Better diagnostics" is not "accepted", and saying so early
   would be the version-number error (KDD-35) applied to a file format.
2. **Churn.** A candidate reference format cannot be reshaped every release.
   Additive change with a recorded reason; a breaking change to our log is a
   handshake-grade event, because the fork's log is its input.

**Consequence accepted.** Work on our log's completeness now counts as work toward
a goal, not polish — which raises, not lowers, the bar for what may go in it. Every
field must be something we *observed*, the tri-state rule applies to all of it, and
a gap is recorded as a gap rather than filled with a plausible value. That is the
only way a format earns the standing this KDD aims at.

### KDD-37 — Fifteen maintainer rulings on product, release and seam questions (decided 2026-09-25)

**Context.** The 2026-09-25 TASKS triage found fifteen rows that only the maintainer
could settle. They were put as questions with options, their ups and downs, and a
recommendation (`docs/archive/tasks-closed-to-2026-11-16.md` → *Maintainer decisions D1–D15*, where each one's full
options are kept). The maintainer answered all fifteen the same day. Recorded here
because several of them change what the code will do, and three differ from the
recommendation, which is exactly when the reason has to survive.

| # | Question | Ruling |
|---|---|---|
| D1 | May a new cyanrip build reach stable before a round reviews it? | **No.** Beta first; stable only after a round reviews it. Proposed to the fork as v7 release-ordering text. **One exception, 2026-12-27:** `.41` went straight to stable while round 48 was open, on the owner's word that day as the fork records it (`cyanrip@0747e89a`); protocol v8 §6b allows either side to release on any channel. The app says of it that no round has approved it yet, and installs it only when asked. |
| D2 | Tag-key casing | **Uniform capitals, written by cyanrip**, with both `DISCTOTAL` and `TOTALDISCS`. A tag-format change, so it costs a round; that cost is accepted and the ruling is firm. |
| D3 | Where "Copy diagnostics…" lives | **Help**, where people look when something is wrong. |
| D4 | The testing items in Tools | **A Tools → Advanced ▸ submenu.** Uninstall stays visible. |
| D5 | How the app learns a build accepts `--consumer` | **Ask the binary**: read `cyanrip -h`, cached per build; send no flag when it cannot be read. Replaces the shipped accept-set. |
| D6 | May the Goal label describe settings no preset controls? | **No.** Rename the presets to descriptive names, and show state outside every preset on its own line. Stored goal IDs do not change. |
| D7 | CHANGELOG entries for versions with no GitHub tag | **Mark them as history and remove the dead links.** Done the same day. |
| D8 | Measure the read offset with `-f`? | **Yes, as a cross-check**, and as the answer for a drive missing from the AccurateRip list. Both values shown, never a silent overwrite; hardware-validated before it ships. |
| D9 | When to arm update signing | **Never.** Asked the follow-up, the maintainer said yes to checking the build attestation in the updater instead, fail-closed (built the same day). |
| D10 | README screenshots | **From the next Full acceptance run's bundle**, two picked and approved. |
| D11 | Where the automatic re-rip's own log goes | **Inside the rip's `.platterpus.json`.** No second `.log` in the album folder. |
| D12 | Hide the test-script console behind a setting? | **No.** Keep today's arrangement; it moves under Advanced with D4. |
| D13 | What a cancelled rip says about itself | **The JSON report only.** cyanrip's log stays exact; no sidecar. Built 2026-12-19 (TASKS R334): the report's `kept_tracks`, schema v56. |
| D14 | A control character in a MusicBrainz-only tag | **Replace it with a space and record the change in the report.** The four path fields still refuse. |
| D15 | Should a beta stop being offered? | **Yes, when its round closes or a newer beta appears.** |

**The three that differ from the recommendation, and what was accepted with them.**

- **D2 (recommended A, keep the casing and document it).** **Firm, and not up for
  negotiation with the fork**: told they might push back because it costs them a
  round, the maintainer said *"dont let them, this is important."* So it is sent as
  a ruling with its cost accepted; the fork shapes how and when, not whether, and a
  refusal goes back to the maintainer rather than being traded away in a lap.
  Accepted: one handshake round for a change nothing needed functionally, and a
  library whose earlier rips differ from later ones. Bought: tags that match EAC and Picard key for key, which
  is what makes a diff against an EAC rip of the same disc readable. Our side's
  obligation before it lands: check that nothing of ours reads a tag key
  case-sensitively (the folder prediction in `known_album_folder` included).
- **D8 (recommended leaving it until after 1.0).** Accepted: a new parser and a
  hardware test on the setup path now. Bought: a drive missing from the AccurateRip
  list gets a measured offset rather than a typed one, and a wrong list entry gets
  caught. The 2026-06 removal was for silently overwriting the offset, and that is
  forbidden by the ruling itself.
- **D9 (recommended arming just before 1.0.0).** Accepted: an update is only as
  trustworthy as whoever can publish a release. The app checks a SHA-256 fetched from
  the same release, which proves the download is intact and not who published it; the
  build-provenance attestation is published for a person to check, and the updater does
  not check it. (The question put to the maintainer said the attestation protected
  updates. It did not, and the correction is recorded under D9 in `docs/archive/tasks-closed-to-2026-11-16.md`.)
  **Follow-up, same day: the maintainer said yes** to verifying the attestation in
  the app, which needed a new dependency (`sigstore`, `DEPENDENCIES.md`). The
  updater now refuses an update unless Sigstore confirms it was built by this
  repository's `release.yml`, from `main` or the release's tag, and the signed
  statement names the downloaded file (`update_attestation.py`). What that still
  leaves: anyone able to push to `main` can run the release workflow, and `main` is
  unprotected by a separate ruling, so the check proves a build is traceable to a
  public commit, not that the commit was reviewed. Bought: releases stay
  unattended from a session, and no key exists that can be lost, which would end
  updates for good. The verify side stays in the code, dormant, so the decision can
  be reversed by the ritual in `docs/architecture.md` §6.2 without rediscovering it.
  *Amended 2026-11-25 (TASKS R239, the owner's word): the dormant verify side was
  removed; reversing D9 now starts from the archived ritual,
  `docs/archive/release-signing-ritual-2026-11-25.md`, and the code in git.*

**Consequence.** D3, D9 and D12 need nothing built, D7 is done, and the rest are
ready-to-build rows in `TASKS.md`, each naming its decision. One new question came out
of recording D9, whether to verify the attestation inside the updater, and the
maintainer said yes; it is built.

### KDD-38 — Four rulings from the property-test sweep (decided 2026-09-25)

**Context.** The property tests and the small-rows sweep of 2026-09-25 left four questions
only the maintainer could settle (`docs/archive/tasks-closed-to-2026-11-16.md` → *Maintainer decisions D16–D19*, where each
one's options are kept). The maintainer took the recommendation on all four.

| # | Question | Ruling |
|---|---|---|
| D16 | A line shaped like EAC's signature, from album metadata, in our EAC-style log | **Neutralise it when the log is written** and record the change in the rip report; the rip continues. The honesty line of KDD-24 is "never forge EAC provenance", and a metadata value is not allowed to forge it on our behalf. *Widened 2026-10-07:* EAC's and XLD's first-line phrase (`EAC extraction logfile from`) is the same kind of line. OPS's checker accepts a log as EAC's own on that phrase, found anywhere, so metadata carrying it gets one visible space (`log file`). Found by auditing `docs/eac-parity.md` Part D against OPS's source. |
| D17 | A Settings check that crashes | **A warning, not a pass and not an error**: keep the value, show that it could not be checked, log the full error. Failing closed would reset a correct setting, the read offset included, whenever a validator has a bug. |
| D18 | `%N` / `%M` in a template | **They work everywhere**: Settings accepts them, the preview shows the number, and the backend fills them in from the disc position it sends as `-c`. Not left to cyanrip's `{disc}`, which renders its own name when no disc number was sent. |
| D19 | The session branch | **Merge once CI is green; release when round 27 closes.** The held round-27 EAC wording is reverted on the branch so the merge cannot carry it. |

**Consequence.** D16, D17 and D18 were built the same day; D19 is PR #253.

### KDD-39 — Configuration audit: tier T3, and what was applied, held and left (decided 2026-09-28)

**Context.** One run of the PROJECT-BOOTSTRAP-AND-AUDIT standard, **v0.38.0** (the run file's
SHA-256 is `fc2a96f68a32963785435274adf5058ff5e2054b18f53e6a03e334a112f05aa4`, 242,239
bytes), job *audit*, against `main` at `a930411b`. It is recorded here because that file is
uploaded per session, so this entry is the only trace in the repository of which rules
produced the audit. The run report stays outside the repository, with the maintainer. The
result over ten dimensions was 1 BLOCKER, 6 DRIFT and 3 GAP: CI's secret scan reads nothing
on a push to `main` that arrives as a merge commit.

*Correction, 2026-09-29 (KDD-40):* the report did not stay outside the repository.
`1ecc1b63` archived it that evening as `docs/archive/config-audit-2026-09-28.md`.

**Tier: T3**, confirmed by the maintainer on 2026-09-28. Blast radius B3: a public release
channel (PyPI since 0.4.0 on 2026-06-29, GitHub Releases, and the one-line installer that
runs `install.sh` from `main`). Audience A3: public. Basis: current. A later run starts in
re-check mode from this tier instead of asking again.

| # | Question | Ruling |
|---|---|---|
| H1 | Should the installer check what it downloads? | **(a)** Against the release's `.sha256`, and against the build attestation when `gh` is present. **Not (b)** (fetch `install.sh` from the newest release instead of `main`): every v0.x release is a pre-release, so GitHub's "latest" link reaches none of them. |
| H2 | "Out of beta" in the README, "4 - Beta" on PyPI | **(b)** Keep the classifier, and qualify the README. |
| H3 | Open a pull request after applying? | **Yes**, and do not merge it. |
| N5 | A `gh` too old for `attestation verify --signer-workflow` fails the check, so the installer refused a download that was fine. Found while applying A16 | **Verify only when `gh attestation verify --help` lists `--signer-workflow`** (gh 2.51.0 or later). Otherwise take the checksum-only path, and say this `gh` is too old to check the attestation. Decided 2026-09-29, applied before the merge. |

**Outcome, by amendment.**

- **Applied**, on the session branch `claude/serene-bell-gzywdr`, one commit each. They
  reached `main` when the maintainer merged its pull request, #276 (`32f34467`).
  - A3: `DEPENDENCIES.md` rows for twine, pip-audit, cyclonedx-bom and gitleaks. The
    recipe's comment no longer says a lock exists.
  - A8: the dead `[tool.mutmut]` block is deleted.
  - A9: the `-x` doc check sweeps the tracked files, with the disk walk kept as the
    fallback for a tree with no `.git`, as the maintainer asked.
  - A11: `docs/testing.md` describes `tests-touched` as gating.
  - A13: `SECURITY.md` and §6.3 of `docs/architecture.md` say what the secret scan covers.
  - A15: rmccann-hub is named as the copyright holder.
  - A16, as H1 (a): `install.sh` checks the download before installing it.
  - A17: `docs/architecture.md` §6.4, *When a release is bad*.
  - A18, as H2 (b): the README qualifies "out of beta", and its figures carry a date.
  - A19: an `.editorconfig`.
  - A1: this entry.
- **Approved and held** under C3 of the seam-automation proposal, because each touches a
  workflow, `CLAUDE.md`, `.claude/settings.json`, or something the open round 29 depends on.
  *Apply when:* both sides have answered the proposal and the maintainer approves, which lifts
  C3.
  - A2: pin `build` and `twine` in `publish-pypi.yml`.
  - A4: commit `build/python-appimage/requirements.lock`.
  - A5: make Critical rule #11 and CI agree on pip-audit and cyclonedx-bom. The maintainer
    chooses which way when the hold lifts.
  - A6: make the Claude-side audio guard fail closed. *Applied 2026-10-12* on the maintainer's instruction, which lifts C3 for it: `.claude/hooks/audio_guard.py` reads the command, fails closed for commits and pushes, and is tested under a failing `git diff` (`tests/test_audio_guard_hook.py`). It judges the folder the command runs in (the hook input's `cwd`, following `cd` and `git -C`), not `$CLAUDE_PROJECT_DIR`.
  - A7: split `CLAUDE.md`.
  - A10: allow the changelog opt-out only when every commit in the range is marked.
  - A12: scan the full history on every CI run.
  - A14: build the SBOM from only what ships.
- **Declined:** none.
- **The maintainer's actions, in the browser.** X1 (private vulnerability reporting) and
  X2 (push protection, Dependabot alerts and Dependabot security updates) were reported
  done on 2026-09-28. At 22:30 UTC the API still answered `{"enabled": false}` for private
  vulnerability reporting. Read again on 2026-09-29 at 03:01:58 UTC, at the maintainer's
  request, the same way (authenticated; the endpoint accepts `metadata=read`; the URL
  cache-busted): HTTP 200, `{"enabled": false}`. X2's settings cannot be read from a
  session. X3 (release immutability) was skipped for now. *Reopen when:* `release.yml` no
  longer re-uploads assets to a published release, the one path immutability would break,
  or a published asset is found changed.

**Do not re-propose**, carried forward with their sources:

- Branch protection or rulesets on `main`: the maintainer's ruling of 2026-09-11 (`CLAUDE.md`,
  *Deliberate divergences* (5)). *Superseded 2026-10-12: the owner is turning rulesets on
  (KDD-43).*
- Arming update signing: KDD-37 D9.
- Squash merges for session branches: `CLAUDE.md`, *Deliberate divergences* (6).
- Tags for 0.4.0 to 0.6.3: KDD-37 D7.

**Observed while applying, not acted on.** None of these was approved, so a later run
raises each as an amendment:

- N1: `README.md`'s install section links `/releases/latest`, which reaches no v0.x release
  (the maintainer's words, 2026-09-28). Releases do carry `install.sh`.
- N2: `SECURITY.md`'s `gh attestation verify … --repo …` needs `gh auth login`. Measured with
  gh 2.101.0: exit 4 without a login. With `--bundle` and the release's `.sigstore.json` it
  needs none (exit 0), which is what `install.sh` now uses.
- N3: `build/build_appimage.sh` embeds `gh-releases-zsync|…|latest|…`, and on GitHub
  "latest" excludes pre-releases. Whether AppImageUpdate-compatible tools therefore find no
  v0.x update at all was not verified here.

**Re-checked against the applied tree before this was written**, not the tree the audit
read:

- No `requirements.lock` exists yet (A4 is held).
- `CLAUDE.md` is still 359 lines and 77,104 bytes (A7 is held).
- `ci.yml` still has no `--log-opts` for gitleaks (A12 is held), still lets one marked commit
  opt a whole range out of the changelog gate (A10), and still builds the SBOM with
  `cyclonedx-py environment` (A14).
- `git diff origin/main` is empty for `CLAUDE.md`, `.github/`, `.claude/`, `docs/handshake/`
  and the four shared seam files.

### KDD-40 — Configuration re-check: T3 reconfirmed, four applied, two more held (decided 2026-09-29)

**Context.** One run of the PROJECT-BOOTSTRAP-AND-AUDIT standard, **v0.39.0** (the run file's
SHA-256 is `3ff2928bea0aa2a0ff5a380ff2bc3f4e72f90c97b0108720b0de1f66cae52803`, 261,063
bytes), in re-check mode against KDD-39, on `main` at `32f34467`. The run report stays with
the maintainer. Over ten dimensions: 1 BLOCKER, 7 DRIFT, 1 GAP and 1 OK. Seven of those rest
on KDD-39's held amendments. The eleven KDD-39 applied were each checked against the tree
and are in place.

**Tier: T3**, reconfirmed by the maintainer on 2026-09-29: all nine recorded answers are
unchanged. There is still no local working copy. There is still no standards repository:
claude-code-skills holds the standard, but shares nothing into this repository.

| # | Question | Ruling |
|---|---|---|
| H4 | Commits carry an organisation's address domain, in a repository answered as personal. Is any of that work the employer's? | **No.** Platterpus is the maintainer's personal project, and none of it was done for an employer, on its time or equipment, or under an agreement that covers it. The address is the GitHub account's email, which GitHub puts on commits merged in the browser. |

**Outcome, by amendment.** Ids continue KDD-39's.

- **Applied**, one commit each, on `claude/new-session-o0rfd0`. They reached `main` when the
  maintainer merged its pull request, #277 (`d3fe8944`).
  - A23 (`d13edb93`): the README stops saying AppImageUpdate can update the AppImage.
  - A24 (`acb28fe6`): `SECURITY.md` gives the attestation check that needs no login.
  - A21 (`95e9ef4b`): `scripts/check.py` says when the clone is shallow or its
    `origin/main` is behind the remote's, and the ten tests that fail there name the clone
    before the lap.
  - A20: this entry, the correction under KDD-39, and the session log.
- **Approved and held** under C3 of the seam-automation proposal, with the same release as
  KDD-39's eight:
  - A22: change the AppImage's update information from `latest` to `latest-all`
    (`build/build_appimage.sh:318`). Round 29 has since closed, and 0.6.64 and 0.6.65
    shipped with `latest` unchanged; A22 is still held.
    Revisit the choice at 1.0.0, because `latest-all` also offers pre-releases.
  - A25: deny `Skill(anthropic-skills:*)` in `.claude/settings.json`, then prove it fires.
- **KDD-39's eight** (A2, A4, A5, A6, A7, A10, A12, A14) are still held. Each one's condition
  was re-read in the tree and is still live. The secret scan on the push that merged #276
  scanned 0 commits, so A12's BLOCKER stands.
- **Declined:** none.

**The maintainer's actions, in the browser.**

- X1, private vulnerability reporting: **done and observed.** The API answered
  `{"enabled": true}` at 2026-09-29T18:12:29Z and again at 18:24:37Z.
- X2 was reported done on 2026-09-28. **The maintainer's screenshot of Settings → Advanced
  Security on 2026-09-29 shows it not done:**
  - Dependency graph is off, and Dependabot alerts are off.
  - Secret Protection is not enabled, so push protection is off.
  - Dependabot version updates are on.

  Two consequences. `.github/dependabot.yml` ignores ruff and mypy updates on the grounds
  that "a security advisory still reaches us", which needs alerts on. And a public
  repository's free push protection is off. Both are the maintainer's to turn on. The
  session API cannot read either (403).

  *Later on 2026-09-29, after the gate:* the maintainer turned them on and sent a second
  screenshot of the same page.
  - **On:** Dependency graph, Dependabot alerts (one Dependabot rule enabled), Secret
    Protection, push protection, and private vulnerability reporting.
  - **Off:** Dependabot security updates, grouped security updates, Dependabot malware
    alerts, and automatic dependency submission.
  - **Not set up:** CodeQL.

  So an advisory now reaches the maintainer as an alert, but no security-update pull
  request opens. That pull request is what `dependabot.yml`'s comment expects "a human
  should see". Turning security updates on, or relying on Dependabot rules instead, is the
  maintainer's choice.

  From this session only the dependency graph can be read back:
  `GET /repos/rmccann-hub/Platterpus/dependency-graph/sbom` answered HTTP 200 with an SPDX
  document at 19:16:54Z. `/dependabot/alerts` answers 403 "Resource not accessible by
  integration", and `/vulnerability-alerts`, `/automated-security-fixes` and
  `/secret-scanning/alerts` answer 403 at the proxy. The rest rests on the screenshot.
- X3 (release immutability) stays skipped. Its trigger has not fired:
  `release.yml:425-429` still re-uploads with `--clobber`.

**Corrections.**

- KDD-39's N1 does not reproduce. The README's `/releases/latest` links redirect (302) to
  `/releases`, the Releases list. Only the API endpoint answers 404.
- KDD-39's context said the report stays outside the repository. A dated pointer under that
  sentence corrects it.

**Found, not acted on:**

- N3, verified. AppImageUpdate's source (`GithubReleasesZsyncUpdateInformation.cpp`) sends
  the tag `latest` to `/releases/latest`, which answers 404 here because all 62 releases are
  pre-releases. A23 corrects the README, and A22 is held.
- N6, new. In a clone whose `origin/main` is held back, the lap-language checker **refuses**
  (LSL.4) a lap citing a commit that is on the remote's main. So a stale clone can refuse a
  good outbound lap. The checker is round tooling, so this is raised for the next round
  rather than changed here. A21's preflight does **not** cover it: the preflight runs only
  inside `scripts/check.py` before the suite, while a lap is checked with
  `scripts/lap_language.py check` or through `scripts/handshake.py`, and neither prints
  that warning. *(Corrected before the merge, review finding B3: this said the preflight
  names the stale clone before anyone reads the refusal.)*

**Do not re-propose**, carried forward whole: branch protection or rulesets on `main` (*superseded 2026-10-12, KDD-43*);
arming update signing (KDD-37 D9); squash merges for session branches; tags for 0.4.0 to
0.6.3 (KDD-37 D7); capitalised or unprefixed commit subjects, and a hard 50-character subject
cap (`CLAUDE.md`, *Deliberate divergences* (1) and (2)).

**Re-checked against the applied tree before this was written:**

- `build/build_appimage.sh:318` still names `latest` (A22 is held).
- `.claude/settings.json` still ends its audio guard `|| exit 0` (A6 is held), and carries
  no skill deny (A25 is held).
- `publish-pypi.yml:66` still runs `pip install build twine` (A2 is held).
- No `requirements.lock` exists (A4 is held).
- `git diff origin/main` is empty for `CLAUDE.md`, `.github/`, `.claude/`, `build/`,
  `docs/handshake/` and the four shared seam files.

**Next run:** when C3 lifts, which releases ten held amendments, or before the next
release, whichever comes first.


### KDD-41 — Eight rulings on the ranked open list, and C3 lifted for three CI changes (decided 2026-10-05)

**Context.** `TASKS.md` gained a ranked list of the open work on 2026-10-05 (*what next,
ranked*, now in `docs/archive/tasks-closed-to-2026-11-16.md`), with eight questions for the maintainer, C1 to C8, each carrying a
recommendation. The maintainer's answer, verbatim: *"Do all recommendations."*

**Rulings.**
- **C1, yes:** the securing pass runs after a finished pass the drive could not read
  cleanly, not only after exit 0. A finished pass is the one `ladder_trigger.
  why_pass_incomplete` passes; the report keeps the album pass's exit code apart from the
  securing pass's.
- **C2, no:** paranoia skips do not step the read speed down. Instability is flagged per
  track; the ladder stays keyed on drive-failed reads (`4790a16a`).
- **C3, keep the grading:** a screenshot step may still fail an ARCHIVAL section when no
  window is open at all; open-but-unexposed windows already record INFO.
- **C4, the recommended design:** a script verb that turns the offset override off and
  skips, saying why, on a drive AccurateRip lists; and a second acceptance script for a
  disc MusicBrainz does not know.
- **C5, yes:** a window fitted to the screen keeps a small side margin.
- **C6, yes:** the conformance matrix measures the track table with a long-title disc
  loaded.
- **C7, yes:** a CycloneDX schema validator, in the dev extra only (a new dependency,
  approved here; `DEPENDENCIES.md` lists it in the commit that adds it).
- **C8, yes, and only for these three:** C3 of the operator's seam-automation proposal
  (*"No routine, CI, settings, or CLAUDE.md change until both sides answer and I
  approve"*) is lifted for (1) amendment A12, CI scanning the full history for secrets on
  every run; (2) `ruff` over `scripts/` and `build/`; (3) grouping the conformance matrix
  under xdist (`--dist loadgroup`). The other held amendments stay held: KDD-39's A2, A4,
  A5, A6, A7, A10 and A14, and KDD-40's A22 and A25.

**Not decided here.** Nothing about the cyanrip seam: the fork-bound items of the same list
travel in our next lap, and round 31's wording items wait for that round.

### KDD-42 — The 0.7.100 getting-started walkthrough: stills and short loops, shot by a script (decided 2026-10-06)

**Context.** The maintainer wants a *get started* guide for 0.7.100: an archival
(EAC-parity) rip of an average disc, step by step, showing the buttons to press. A video
was one idea, and screenshots or a few GIFs another. Asked to plan it, Claude recommended
the shape below; the maintainer's answer, verbatim: *"i agree with all, plan for it"*.
The plan is the `TASKS.md` section *The 0.7.100 getting-started walkthrough*.

**Rulings.**
- **W1, format:** a written step list that stands on its own (each step says what to do,
  what to press and what you should see, with alt text on every image), illustrated by
  still screenshots with a numbered callout on the button to press, plus three or four
  short looping GIFs only where motion helps: disc to identified, rip progress, the
  verdict. **No video:** it cannot be skimmed, and it goes stale the first time a button
  moves.
- **W2, where:** on the rig (Bazzite, Plasma 6, the BDR-209D), in a brand-new Linux user
  account (`demo`), so the first run is genuine (no config, no container) and no real
  name, path or library appears in a picture. One look throughout: one window size, 100 %
  scaling, Breeze light.
- **W3, how:** a **walkthrough script** drives the app through the steps and shoots it,
  with the app's own `screenshot` verb (it renders each window itself, the only capture
  that works on Wayland and headless) plus two new script verbs: `callout` (a numbered
  highlight on the widget the next step presses) and `record` (a short burst of frames).
  A renamed or moved button fails the script instead of shipping a stale picture.
  Verbs, not flags (CLAUDE.md, *a new testing capability is a script verb*).
- **W4, tools:** ffmpeg assembles the frame bursts into GIFs (already a listed
  dependency, present on the rig; no new dependency). Spectacle, KDE's own tool, by hand
  for the two or three steps outside the app: downloading the AppImage, allowing it to
  run, the first double-click, the password prompt.
- **W5, the disc:** an ordinary commercial CD that AccurateRip and CTDB know, so the guide
  ends on *verified*. Its cover art is the label's copyright, so the capture shows a
  placeholder in its place; the track names are MusicBrainz data, which is CC0.
- **W6, where it lives: in the app by default, and on GitHub too** (the maintainer,
  asked where it would be viewable: *"id prefer it be the default in the app, and an
  option, or default in github too"*). **One source, two renderings:**
  - the source is the guide's Markdown and its images, shipped **inside the package** as
    help content (beside `help_content.py`, so it reaches the AppImage and the wheel);
    it is app content, not a `docs/` document;
  - **in the app**, Help → *Getting started* opens it in a viewer pane, offline, with the
    stills shown and the GIFs animated, and the first run offers to open it;
  - **on GitHub**, the *Getting started* section at the top of `README.md` is
    **generated** from that source by a script with a `--check` mode, the way the
    script-language page and the dependency contract already are, and a test fails if the
    README and the source disagree. Help → User guide points to the in-app guide first and
    names the README copy second.
  The images are versioned in the repository under a size budget, and the budget counts
  what the AppImage carries.
- **W7, when:** build the two verbs and the script now; do the final shoot on the rig just
  before 0.7.100, once the interface has settled. A re-shoot is one script run.

**Not decided here.** Which disc exactly, the window size in pixels, and the size budget:
each is settled when the script first runs on the rig. Whether the first run opens the
guide by itself or only offers it: offered, unless the maintainer says otherwise.

**The framework landed (2026-10-07, for 0.7.101).** 0.7.100 shipped without the guide,
and the maintainer asked for *"as much framework as you can, then a plan for when we
actually do that"*. Everything that does not need the rig is built:
- `getting_started.py` is the contract every part reads: the **shot list** (eleven
  pictures: six stills, three loops, two desktop shots) and the guide loader;
- the guide's text in `guide/getting-started.md`, shipped as package data;
- the viewer, Help → Getting started;
- the README section, from `scripts/emit_getting_started.py`;
- the walkthrough script, `rig_scripts/walkthrough.txt`;
- `scripts/build_walkthrough_media.py`, which turns its run folder into the guide's
  files;
- the tests that hold each pair of parts together.

The guide is text until the shoot (`SHOOT_STATUS = "pending"`).

Three choices made while building, each recorded so it can be reversed:
- **W5 became a guard, not a placeholder.** No window of the app renders a picture
  except the logo in About, so no capture can contain a disc's cover art.
  `tests/test_getting_started.py::test_no_window_renders_cover_art_into_a_capture`
  fails the day that changes, so the placeholder is built when it is needed rather
  than guessed at now.
  **It was needed on 2026-12-14 (TASKS R350):** the disc panel's cover thumbnail is the first window that shows a disc's cover, so it and its larger view paint a placeholder in the cover's place while any script runs (`quiet_presentation.presenting_quietly`), at paint time, so no walkthrough picture or acceptance screenshot holds a label's artwork (`tests/test_cover_preview.py::test_no_cover_is_drawn_while_a_script_runs`).
- **The first-run offer is a sentence, not a dialog.** The first-run *Set up
  Platterpus* question now names Help → Getting started. The launch already makes up to
  three offers, and a fourth modal would be the clutter W1's "stands on its own" warns
  against.
- **Step 4 does not say "nothing to change".** Writing the text against the code found
  that the EAC-compatible log is off by default, so the guide says to tick it, and the
  walkthrough script turns it on so step 8 can show one. The same reading found that
  with cyanrip there is no Detect button for a drive missing from AccurateRip's list.
  The guide, the User Guide and the *Set up your drive first* warning all said to click
  it, and all three now say to type the offset in.

The shoot itself is the `TASKS.md` section's plan.


### KDD-43 — Repository rulesets on `main` and on `v*` tags (decided 2026-10-12)

**Context.** `CLAUDE.md` recorded a decline of branch protection (2026-09-11, *"i am not
paying for this"*, and "do not flag it as a gap"). An outside read of 2026-10-12 found its
premise gone: the repository is public, and on GitHub Free a public repository can have
rulesets at no cost. The owner is turning them on, and asked for the note to record the new
decision and for a check that nothing the sessions do breaks under it.

**Decision (the owner's).**
- A **default-branch ruleset** on `main`: deletion and force pushes blocked; a pull request
  required, with **no approvals** (there is one maintainer); required status checks `lint`,
  `typecheck`, `changelog`, `media-guard`, `pip-audit`, `gitleaks`, `sbom`, `tests-touched`,
  and `test (py3.11)` to `test (py3.14)`.
  *Changed 2026-10-28:* the owner added `lock-check` and `lock-install` (the third
  follow-up review of 2026-10-27, item 2), so a deleted or edited lock entry stops a merge;
  14 required checks, read from the branch's rules that day.
- A **release-tag ruleset** on `v*`.
- `CLAUDE.md` divergence (5) now records this in place of the decline, and
  `docs/github-workflow-sop.md` §7.2's banner says which of its settings do not apply here.

**What was checked, in the tree and in the API, on 2026-10-12** (state at the time: the
rulesets endpoint answered `[]` and `main` read `protected: false`, so none was live yet):
- **Nothing pushes to `main`.** No workflow or script runs `git push` to it, writes
  `refs/heads/main`, or commits back. Only `release.yml`'s one job holds
  `contents: write`; `publish-pypi.yml` holds `id-token: write`, which cannot write to the
  repository. The only `git push` in the tree was the colon kit's fork-setup script (the
  former `setup-fork.sh`, retired 2026-12-14, TASKS R241), which pushed a topic branch of
  the fork's clone. Sessions
  push only their `claude/…` branch, through a proxy that is fast-forward-only, and merge
  through the pull-request API.
- **Nothing force-pushes.** `.claude/settings.json` denies every force-push spelling and the
  proxy refuses one. The `--force` strings in the tree are `git worktree remove` and
  `distrobox rm`.
- **Nothing moves or deletes a `v*` tag.** No `git tag -f`, `-d`, `push --delete`, or
  `gh release delete` exists. **But `release.yml` CREATES the tag**: it makes a draft
  release with `--target "$GITHUB_SHA"`, and GitHub creates the tag when the draft is
  published, as `github-actions[bot]`. So the tag ruleset may block **updates and deletions**
  but must **not restrict creation**, or every release fails at its last step. A re-run of
  a failed release reuses the draft and moves nothing; the re-upload path
  (`gh release upload --clobber`) replaces assets, not refs.
  *Changed 2026-10-27 (KDD-45, review item 2.8):* `release.yml` now pushes an
  **annotated** tag on the release commit itself, just before it publishes the draft, and
  publishes with `--verify-tag`. Creation is still the only tag operation, still as
  `github-actions[bot]`, so the ruleset point above stands. The first release cut this way
  confirms it on GitHub.
- **Every required check reports on every pull request.** `ci.yml` runs on every
  `pull_request` to `main` with no path filter, and each check name above is the job's
  name exactly (the matrix is named `test (py<version>)`). A pull request opened with a
  GitHub App token would not trigger `pull_request` (GitHub's recursion guard). Its escape
  hatch is the workflow's `workflow_dispatch` on the branch, which attaches the same
  checks to the head commit.
- ~~**Both merge methods must stay allowed.**~~ Superseded the same day by the owner's
  merge-method setting (below): merge commits only.

**Dependabot, by design.** `changelog` exempts a Dependabot pull request, and
`tests-touched` passes one that touches no `src/`. But **`test` fails on a Dependabot pull
request that changes a dependency, and that is the gate working**: `bom.cdx.json` and its
block in `DEPENDENCIES.md` are generated from `pyproject.toml`, and
`tests/test_bom_emitted.py` refuses a stale copy, which Dependabot cannot regenerate. For
`ruff` and `mypy`, `tests/test_gating_tools_are_pinned.py` also refuses any widened range
(Critical rule #11). The measured case is #303 (mypy `<2.4` to `<2.5`): all four `test` legs
red, 5 failures. Its `dependabot.yml` ignore rule names semver update types, and it did not
stop that range-widening pull request.

**How to handle it.** Treat a Dependabot pull request as a notice, not as a merge candidate:
a session carries the bump on its own branch with the generated files regenerated and a
CHANGELOG bullet, and that pull request merges normally, then Dependabot's is closed. Do
not exempt Dependabot from `test`, and do not add it as a bypass actor: either would let an
unregenerated BOM, or an unmeasured `ruff`/`mypy`, onto `main`. Separately, ignoring
`ruff`/`mypy` in `dependabot.yml` by name, without `update-types`, would stop the pull
requests rule #11 always refuses. That is offered, not done.

**Amended the same day (2026-10-12): five more settings, and what each one changed here.**
- **Merge commits only; squash and rebase merging are off.** Every pull request now merges
  with a merge commit, Dependabot's included. The `changelog` job had exempted a Dependabot
  push to `main` by the head commit's author, which only a squash kept as Dependabot; under
  a merge commit that author is whoever merged, so `main`'s CI would have gone red on every
  Dependabot merge, and `release.yml` refuses a `main` whose CI is red. The exemption now
  reads the pull request's author or its `dependabot/*` branch, and on a push the commits
  the push brings in: exempt when every non-merge commit is Dependabot's, the same answer
  under either merge method (`tests/test_changelog_dependabot_exemption.py`, revert-probed).
  The ruleset still must not require linear history, which would forbid the one method left.
- **The release-tag ruleset allows creation and blocks moves and deletes.** That is the
  shape the check above asked for; nothing in the tree moves or deletes a `v*` tag.
- **Release immutability.** A published release is locked: its tag cannot move and no file
  can be added or replaced. `release.yml` already created each release as a draft carrying
  every file and published it last, which holds. Its re-run branch did not: on an existing
  release it ran `gh release upload --clobber` and then published, so a re-run against a
  published release would fail inside the upload with no reason given. It now finishes a
  leftover draft and refuses a published one with a sentence naming immutability
  (`tests/test_release_uploads_while_draft.py`, which runs the step's script against a fake
  `gh`, revert-probed). **A re-run can no longer re-upload a published release's files**; a
  broken release is fixed by a new version.
- **CodeQL default setup** for Actions, C/C++ and Python, and **actions pinned to a full
  commit SHA** by policy. All 28 `uses:` lines in the five workflows were already pinned;
  of the five actions, `attest-build-provenance` and `gh-action-pypi-publish` are
  composite and pin their own nested actions by SHA (read at the pinned commits), and the
  other three are Node actions with none. The existing BOM test matched only SHA-pinned
  refs, so a tag-pinned action passed it silently; `tests/test_workflow_permissions.py` now
  refuses any `uses:` that is not a full SHA or a local `./` path, with a floor.
- **No release until the owner says so.** A history rewrite may come first, and with
  immutability on, a published release locks its tag to the commit it was cut from. The
  0.7.104 the round 32 lap 2 promised (its S5) is held on that word; the fork holds `.23`
  until our run on `.22`, so round 32's test waits on the owner.
  **A rewrite has a cost to weigh first:** our laps, `TASKS.md` and the session log cite
  `platterpus@<sha>` commits, and so do the fork's laps; `tests/test_cited_commits_are_reachable.py`
  turns `main` red when a cited commit stops resolving, and the fork's copies of those
  citations cannot be edited (sent laps are immutable). A rewrite strands every citation it
  touches unless the old history stays reachable.
- **Every required check, re-read for a way to go unreported.** None of the twelve has a
  job-level `if:`, a `needs:`, a path filter or a skipped matrix leg; the `test` matrix is
  four explicit versions with `fail-fast: false`, so a failing leg does not cancel the others
  into a state the ruleset reads as missing. Two cases remain where a check never reports:
  a pull request whose head conflicts with `main` (GitHub cannot build its merge ref, so no
  `pull_request` run starts until the conflict is resolved), and a pull request opened with
  a GitHub App token (no `pull_request` event; `workflow_dispatch` on the branch is the
  escape hatch). Both are GitHub's behaviour, not a defect here.

### KDD-44 — Remove an email address from the commit metadata, and resolve old IDs through a map (decided and done 2026-10-12)

**Context.** The owner asked for their personal information to be removed from this
repository's Git history, accepting that commit IDs change, on the condition that the
handshake with the cyanrip fork keeps working. A read-only inventory found the owner's
email address in 285 author and committer fields and nowhere else: no message, no file, no
release body, no PyPI metadata. It also found the owner's local username in home-folder
paths across many committed files and in 82 PyPI versions and 70 release AppImages.

**Decision (the owner's).** Rewrite the address only, with `git filter-repo --mailmap`
(2.47.0, `--sensitive-data-removal`, `--preserve-commit-hashes`), replacing it with the
owner's GitHub no-reply address and keeping the name. No file content, no message and no
date changes. The home paths stay: the username is already in shipped packages that cannot
be changed, and it begins the public handle, so rewriting files for it would cost far more
than it removed. The cyanrip fork is not rewritten, so `FORK_PIN`, `PIN_UNDER_REVIEW`, the
fork's release manifest and every build tag are untouched, and so is every shipped app's
route to its ripper.

**Consequences.**
- Every commit reachable from a branch or tag got a new ID (1,821), and all 70 tags moved.
  Releases stay attached to the same tag names. The signatures on 1,818 commits were
  stripped, because nobody can re-sign them as the original signer. Nothing here depends
  on them.
- Citations keep their old IDs, because a sent lap is never edited. Old IDs resolve through
  `docs/handshake/commit-map-2026-10-12.txt`, read by `scripts/laplang/commit_map.py`.
  The reachability test, the `HANDSHAKE-OUR-PIN` and `FROM-COMMIT` checks, the lap checker
  and its re-run checkouts look an old ID up there first. The fork resolves our IDs by the
  same rule: `docs/cyanrip-handshake.md` §7.4a, HR-1.
- No content hash moved, so no lap was re-pinned and every mirror stays byte-identical. Only
  live records name the new IDs: the status block's `STATUS-RELEASED` is one.
- The old commits stay reachable through GitHub's pull-request refs until GitHub Support
  purges them. The owner sent that request after the push.

**How it was run.** It was rehearsed in a scratch mirror first:
- With the unchanged suite on the rewritten history, 32 tests failed, every one at a place
  that resolves our IDs. With the map lookup in place the full suite passed.
- `scripts/revert_probe.py` detected all five map lookups when each was reverted.

The owner then ran one script on their own machine. It worked in a temporary folder,
checked the result before pushing, and pushed all-or-nothing with a lease on every ref.
Its map matched the rehearsal's, sha256 `d576bdc6…`.

**Amendment, 2026-12-19 (the owner's word, TASKS R394): the home paths come out after all,
wherever a rewrite can reach.** Asked again, the owner chose *"Full purge, GitHub's way"*, then,
told that `main`'s history cannot be rewritten (35 immutable releases lock their tags, and 644
pull requests hold refs), *"Purge evidence, clean main"*. So the decision above that "the home
paths stay" holds only for `main`'s history:
- `/var/home/<the owner's user name>` and `/home/<the owner's user name>` became `~` in every
  tracked file on `main`'s tip (158 files), the same placeholder the export writes.
- The `evidence` branch was rewritten whole with `git filter-repo --replace-text`: 38 commits,
  302 files, every commit a new ID, mapped in `docs/handshake/commit-map-2026-12-19.txt` by the
  rule above. It is pushed as `evidence-purged` and the owner swaps it in for `evidence`.
- Content hashes moved this time. Sent laps keep their sent hash in the ledger of
  `docs/handshake/README.md` → *The one edit*, which the round digest and the sent-lap checks read,
  so no digest or declaration on record stops reproducing.
- `tests/test_export_redaction.py` refuses any tracked file naming a home folder but a generic one.
- The fork applies the same rule to its own evidence branch and to its copies of our laps:
  `docs/cyanrip-handshake.md` §7.4c, HR-2.3.

**Amendment, 2026-12-21 (the owner's word, *"Stay append-only"*): the `evidence` half is
withdrawn.** The fork's round 46 lap 9 pointed out that the shared protocol's HR-2 §3 never
rewrites the evidence branch and §6a rests a citation on `refs/heads/evidence`, so the swap would
have broken both, and our lap 8's 26 citations of `evidence-purged` already rested on a branch
§6a refuses. `evidence` (tip `b2b68bd2`) stays the branch of record and keeps the folder in what
was filed before; `evidence-purged` stays on the remote, unused; the manifest's rows name
`evidence`'s commits again; the map resolves nothing; HR-2.3 is not asked of the fork. A change
to either side's evidence history is a change to the shared protocol, which both owners decide.
The cleaning of `main`'s tip stands.


### KDD-45 — The review of 2026-10-27 answered, and C3's held amendments brought up to date (decided 2026-10-27)

**Context.** A new session audited `main` at `27755380` against the claude-code-skills
standard, and a second session checked every finding: 41 held, 3 were overstated, none
was wrong. The owner attached the review (`docs/archive/review-2026-10-27.md`, with its
three checks of our answers beside it) with these words: *"Check each item against
your code, fix by pull request as usual, and answer each item in your next lap or
handoff. Release nothing until I say so, and keep lap 13 held."* Asked whether to add the
three CI tools the review names and `DEPENDENCIES.md` did not list, the owner chose
actionlint with zizmor, and ShellCheck, and not Vale.

**Rulings.**
- **The review's fix items lift C3 for themselves.** C3 of the seam-automation proposal
  (*"No routine, CI, settings, or CLAUDE.md change until both sides answer and I
  approve"*) held KDD-39's and KDD-40's amendments. The owner's instruction to fix the
  review's items by pull request is that approval for the items the review lists as
  fixes. It is not approval for the items the review leaves to the owner (2.14's choice,
  4.2, 4.4, 4.5), and those stay as they were.
- **Where each held amendment stands after this change:**
  - **A2, applied:** `build` and `twine` are pinned in pyproject's `publish` extra, which
    `publish-pypi.yml` reads (review 2.1).
  - **A5, applied for pip-audit:** pinned to its minor in the dev extra, read by `ci.yml`
    (review 2.2). Its other half, `cyclonedx-bom` (`>=7,<8` in `ci.yml`), is still open.
  - **A4, applied** (2026-10-27, the review's follow-up to 2.1 and 2.3). The reason it was held did not
    survive the follow-up: installing from a lock needs only pip (uv only *generates*
    it, and uv already runs in CI and is listed in `DEPENDENCIES.md`), and `appimage.yml`
    builds on dispatch without releasing anything, so it can prove the AppImage half.
    `build/lock-requirements.sh` resolves `build/python-appimage/requirements.lock`
    (CPython 3.12 on manylinux_2_34, the interpreter python-appimage bundles) and
    `build/locks/{release,publish,audit}.lock` from pyproject's ranges;
    `release.yml`, `appimage.yml`, `publish-pypi.yml` and the `pip-audit` job install
    only with `--require-hashes`, the builds run `--no-isolation`, the AppImage build
    refuses to run without its lock, and `tests/test_dependency_locks.py` holds every
    lock inside its ranges. The `test`, `lint` and `typecheck` jobs followed the same
    day: `build/locks/ci.lock` is one universal resolution for the 3.11 to 3.14 matrix,
    installed with `--require-hashes` and then the project with `--no-index --no-deps
    --no-build-isolation`; it installed and passed the suite on 3.11 and 3.14 before it
    was adopted, and it pins every package it shares with the AppImage lock alike.
    **A4 is applied in full.** What is left unhashed in CI: the `sbom` job
    (`cyclonedx-bom>=7,<8`, A5's other half), the non-required `workflow-lint`,
    `shellcheck` and `commit-subjects` jobs, and `mutation.yml`.
  - **A6, applied 2026-10-12** (KDD-39's record).
  - **A7 (split `CLAUDE.md`) and A22 (the update channel's `latest`), the owner's call:**
    the review leaves both to the owner (4.2, 4.4).
  - **A10, A14 and A25, still held:** the review does not name them.
  - **A12, applied 2026-10-05** (KDD-41).
- **New CI tools:** actionlint-py, zizmor and shellcheck-py, pinned to the minor in a new
  `ci-lint` extra and run by two jobs that are not required checks yet. Vale is not
  added.

**Added the same day, after the second follow-up review (item 2): KDD-43's
Dependabot fix, applied.** The `update-types` ignores on ruff and mypy never
worked, which is how #303 and #399 got through: Dependabot works out the versions
an `update-types` ignore skips from the dependency's current version, and a
pyproject range has none, so it skipped nothing
(dependabot-core@8ef6f0723368:common/lib/dependabot/config/ignore_condition.rb:56-58).
Every minor-pinned CI tool is now ignored by name, which skips all version
updates and still admits security updates (:42-43); the runtime pins (PySide6,
sigstore, numpy) are kept out of the weekly group, so each arrives in a pull
request of its own. `tests/test_dependabot_holds_the_pins.py` holds both.

**What changed, by area.** Both audio guards match NUL-separated names from one shared
list (`.githooks/audio-extensions.txt`), so a name git quotes can no longer pass (1.1),
and the rig collector checks the same 18 types (1.6). Setup no longer pipes distrobox's
installer into a root shell; it tells the user how to install it (1.2). The publishing
jobs keep no pip cache (1.3), no checkout keeps its token (1.4), a release must be on
`main` (1.5), and the tag is annotated (2.8). CI gained a commit-subject check (2.9), a
coverage floor of 93 (2.11), a test-count floor (2.12) and concurrency rules (2.7).
Python 3.15 was not in the matrix, because PySide6 6.11 declares `<3.15` (2.10); it is since 2026-12-28, with 6.12 (TASKS R101). The
accessibility gate measures in one named font (3.1). The rest is in `CHANGELOG.md`.

**Next run.** The standard's trigger was *before the next release*, and 18 tags passed
without a run (review D1). This review is that run. The next is due before the release
after 0.7.113, or when C3 lifts for the amendments still held, whichever comes first.

### KDD-46 — Python 3.12 is the floor, and numpy moves to 2.5 (decided 2026-11-02)

**Context.** The owner asked that every dependency be at its newest release, or a big move
be planned, and then whether the old versions still need supporting, weighing the end
user's experience, security and the work. numpy 2.5 requires Python 3.12 (PyPI
`requires_python`, read 2026-11-02), so `requires-python = ">=3.11"` held the project on
numpy 2.4, whose last release was 2.4.6 on 2026-05-18: no fix had reached that line since
2.5.0 on 2026-06-21, and the AppImage bundles the same range, so every user carried it.
Python 3.11 itself has had security fixes only since 2024 and ends in October 2027. It
served pip and pipx installs on a system Python of 3.11, chiefly Debian 12; the AppImage,
the main channel, brings its own Python, and the primary targets (Bazzite and Fedora,
Arch) ship 3.13 or newer. Ubuntu 24.04 LTS ships 3.12.

**Decision (the owner's, answering "Drop 3.11 (Recommended)").** `requires-python` is
`>=3.12`; ruff's `target-version`, mypy's `python_version` and the lock generator's tool
floor follow it; CI's matrix is 3.12 to 3.15 (3.15 since 2026-12-28), and every tool job runs 3.12; numpy is
`>=2.5.4,<2.6` in pyproject and `~=2.5.4` in the AppImage recipe. `CLAUDE.md`'s locked
Stack line changes on that answer. The CTDB localisation tests, the reason numpy is
minor-pinned, ran against 2.5.4 on 3.12 before the change merged: 292 passed. Python 3.14 in
the AppImage (TASKS R100) was approved in the same answer and is its own change.

**Consequences.** A Debian 12 user installs the AppImage, or runs pipx with a newer Python.
Three packages needed only on 3.11 leave the locks (`backports-tarfile`,
`importlib-metadata`, `zipp`). 3.12 syntax is open to the code, and ruff's `UP` rules ask
for it: the three `TypeAlias` aliases became `type` statements and the two generic helpers
in `main_window_rip.py` use type parameters. `test (py3.11)` leaves the default-branch
ruleset's required checks with the leg, an owner's change, made before the change merged.

### KDD-47 — CTDB repair is built natively, and round 38 stays open until tracks 3 and 5 are resolved (decided 2026-11-04)

**Context.** Tracks 3 and 5 of the reference disc have failed to verify on the owner's
BDR-209D across many rounds (`docs/eac-parity.md` Part G). On 2026-11-04 the run on
`.29` failed its two CTDB steps on track 5 alone, and the owner asked for a solution:
*"Is EAC able to do it? Then so should we."* EAC cannot verify track 5 on this drive
either; the EAC workflow fixes it with CUETools repair. KDD-14 chose to wrap `ctdb-cli`
for repair, and KDD-14's July revision ("D -> B") deferred it because every repair tool
on Linux needs .NET. Since then our clean-room localiser (TASKS R43, 2026-10-26) has
implemented CUETools' `VerifyParity` in Python and numpy, and located both tracks'
errors on hardware.

**Decision (the owner's: "Start building CTDB repair now? yes").** Repair is built
natively on that localiser, with no .NET: patch only the damaged track, prove the
result against the CTDB entry and AccurateRip before replacing the master, keep the
original, record the repair, and never edit the EAC-compatible log. This supersedes
KDD-14's Phase 2 choice to wrap `ctdb-cli`; the manual repair how-to (`docs/ctdb-crc-algorithm.md` → Part 2 since 2026-11-16) stays as the
power-user path. A second track, rebuilding a disputed second from several reads and
accepting it only on AccurateRip v1 and v2, is built beside it, with the fork asked to
keep every read. **And round 38 stays open** until this is resolved, on the owner's
word (*"lets keep this round going until we can resolve this and do as much as
possible"*), which overrides our lap 6's pre-commit to `GO` on the run alone.

**Amended 2026-11-05 — no button: repair runs on its own when it is proved, and
says so when it is not** (the owner: *"Should ripping to a good file need a button?
Either we are confident it will happen or not, if not we need to fix that or then
leave for the user but let them know"*). After every rip whose CTDB check finds it
differs from the strongest entry, the app repairs it **automatically, on a worker,
if and only if every proof passes** (the new file decodes to the original with the
planned corrections and nothing else; the whole-disc CRC and each repaired track's
CRC match the entry), then verifies again and says what it did: which track, how
many samples, the entry and its confidence, and AccurateRip's answer after, the one
witness that is not CTDB. The original stays beside it. When the repair refuses or
fails, the rip's result **tells the user in plain words** what is wrong, why it was
not repaired, and what they can do (re-rip, clean the disc, another drive). A
Settings switch, on by default, lets a user turn it off; the derived copies (MP3,
WavPack, WAV) are made from the repaired FLAC. **Why this is safe enough to run
unasked:** the fail-safe direction is the archival master's, not the user's
convenience. A false repair would corrupt audio, so nothing is replaced until the
result reproduces the entry's CRC32s, a false match being about 2^-32 per CRC, and
the original is kept; a false refusal costs only a rip left as it was, with a
sentence saying so. The same rule binds the rebuild from several reads (R134):
automatic, accepted only on AccurateRip v1 and v2, and told when it is not.

**Amended 2026-11-16 — "never edit the EAC-compatible log" protects the record of
the read, not the file's bytes** (the owner's answer "3. a" to that day's decision
list, choosing option A: keep the rewrite; TASKS R142). Since `c1d2dcb1` (round 39's
G3) a repair that lands renders the EAC-layout log once more
(`ui/main_window_ctdb_repair._land_ctdb_repair`): every row of the read is kept as
it was, from the same parsed log (the read's `Copy CRC`, its AccurateRip row), and
each repaired track gains a `Record:` row naming the repair (`Copy CRC E0036697
before, C96464AB after`) and a status line that says the read was then repaired.
The decision above said *never edit the EAC-compatible log*; read literally, that
forbids the rewrite, and the alternative it leaves is a log that goes on describing
a read that is no longer the file on disk, the *looks complete* artifact. The owner
chose the reading that the sentence protects the record of the read: no row of the
read is changed, removed or re-derived from the repaired audio, and what the repair
did is added beside it. Still binding: the ripper's own log is never touched
(KDD-24), and `ctdb.repair.untouched` says so (`ctdb/repair.py`, `UNTOUCHED`).
Option B, reverting the rewrite and writing the repair to a separate trailer, was
not taken. The full treatment: `docs/eac-parity.md` Part B, *The repair rewrites
our log, never the ripper's*.

**Licence, corrected.** CUETools is GPL-2.0-or-later (its root `License.txt`), not
LGPL as KDD-16 said; either permits a GPL-3.0-only reimplementation, and the clean-room
rule KDD-16 set remains the practice.


### KDD-48 — Derived formats may grow beyond MP3, WavPack and WAV; one drive at a time; AccurateRip submission stays deferred (decided 2026-11-25)

**Context.** The audit of 2026-11-25 surveyed seventeen other rippers (`docs/eac-parity.md`
Part H). Three of its findings needed the owner's word: more derived formats (dBpoweramp,
XLD, EZ CD, fre:ac and cyanrip offer ALAC, Opus, Vorbis, AIFF and AAC), ripping on two
drives at once (fre:ac, dBpoweramp), and AccurateRip submission (EAC, dBpoweramp).

**Decision (the owner's words, 2026-11-25).**
- *"whether to add more output formats, such as ALAC or Opus (R217) we can do this."*
  Derived formats may grow. Critical rule #4 is unchanged in substance: FLAC is ripped
  first and kept, and every other format is derived from it through the single transcode
  adapter, with tags, cover art and a decode-and-compare check against the master. The
  rule's list of formats ("MP3, WavPack, and WAV") is amended in the same change that
  ships the first new one (TASKS R217).
- *"whether to rip from two drives at once (R215) no."* One drive at a time. R215 is
  closed as declined.
- *"AccurateRip submission ... keep it deferred."* R52 stays deferred.
  **Amended 2026-12-27 (the owner):** *"build acuraterip what we would send but leave it off for
  now"*. The content is built into the rip report (`accuraterip_submission.py`, TASKS R459), and
  nothing sends it: there is no sender to switch on, because AccurateRip takes submissions from EAC
  and dBpoweramp alone (KDD-12). Sending needs AccurateRip's agreement and the owner's word.

**Consequence.** R217 moves from waiting on the owner to planned work; Part H.6 items 26
and 28 record the decisions.


### KDD-49 — The setup wizard builds the approved build as the fork's manifest says, `-Ddeclare_released=true` included (decided 2026-11-25)

**Context.** The owner's Full acceptance run of 2026-11-25 on 0.7.130 (`.35` approved) failed eight
`expect-album-audit` steps with one finding: the binary's own note said `round 41 lap 5
OPEN, verdict GO -- NOT a released build` while we scored it approved. The same commit
had said `-- released build` the day before (the owner's log of 2026-11-24). The note's
arm is decided at build time by `-Ddeclare_released=true`
(`cyanrip@52bde2d:src/cyanrip_log.c:1224-1228`). The in-app update offer and
`--install-ripper latest` pass the manifest's options (`deps/ripper_offer.py`,
`deps/ripper_latest.py`); the setup wizard built `PRODUCTION_TARGET`, which carried none,
by a decision recorded since round 11 and re-affirmed at every pin roll in
`tests/test_fork_source.py`: that a binary we compile is not the fork's published artifact,
so declaring it released is a claim we are not entitled to make. The owner reinstalled
through the wizard, so the second path built the commit the second way.

**Decision.** One commit is built one way, and the way is the manifest's.
`fork_source.FORK_PIN_MESON_OPTIONS` and `PIN_UNDER_REVIEW_MESON_OPTIONS` carry the options
the manifest's `build` line names for each pin, `PRODUCTION_TARGET` and
`UNDER_REVIEW_TARGET` pass them, and `target_for_commit` gives them to `--install-ripper`
on either pin. `tests/test_fork_source.py` holds each target to the filed manifest.

**Why this direction.** The fork's CI calls the option "the build our release manifest
tells the consumer to make" (`cyanrip@52bde2d:.github/workflows/ci.yml:68-69`), and the
binary prints "(declared at build time, not verified by cyanrip)" under the line, so the
claim is labelled as declared. We build exactly the commit the manifest names, refuse a
build whose tag or full commit differ, and the update path already did this. The other
direction (no option on any path) would print `NOT a released build` into every rip of an
approved build and make the audit's cross-check fire on every rip.

**How to undo it, if the fork or the owner decides the round-11 reading was right.** Empty
the two `*_MESON_OPTIONS` constants AND drop the manifest's options from
`ripper_offer.py` and `ripper_latest.py` in the same change, so the paths still agree;
then `rip_audit._audit_handshake_note` must stop treating `approved` with `NOT a released
build` as a disagreement for a build we compiled, or every rip fails it. Asked of the fork
in our round 43 lap 2.

**Consequence.** A ripper installed by 0.7.130's setup wizard, or by *Choose a build…*
(which passed no options either), keeps saying `NOT a released build` until it is
reinstalled. In 0.7.130 only `--install-ripper latest` reads the manifest's options; the
release after 0.7.130 fixes the wizard and the picker (through `target_for_commit`). The
audio is unaffected: the line is the build's statement about itself. TASKS R249.


### KDD-50 — Set up drive measures the offset with cyanrip's `-f`: by itself only for a drive with no offset, saved only when two tracks agree (decided 2026-11-25)

**Context.** TASKS R150 (EAC parity: key-disc offset calibration). cyanrip's `-f` finds a
drive's offset against AccurateRip, and an earlier integration was removed in 2026-07 for
scraping the wrong line (it returned 0 and overrode the drive list's +667). Section O of
the acceptance run has graded `-f`'s own summary line against +667 since 2026-10-07, and
the fork fixed `-f`'s offset-0 and track-numbering defects in `.34` and `.35` (its round 43
lap 1). The drive-setup dialog saves a found offset by itself (`_on_detection_recorded`),
so turning the finder on changes first-run setup; the owner was asked two questions.

**Decision (the owner, 2026-11-25: *"yes do what you think, make sure to record so if we
need to do different later we know how and why"*, on these recommendations).**
1. **When it runs.** By itself, inside the automatic drive check and after the cache check,
   only for a drive with no offset from anywhere: none saved and none in AccurateRip's
   drive list (`offset_saved=False`, computed in `main_window_drive._on_drive_setup`).
   Otherwise on its own button, *Find offset from this disc* or *Check the offset with
   this disc*, which runs the search alone. A disc not in AccurateRip says so in plain
   words.
2. **What is saved.** Only a finished search (cyanrip's `Drive offset of N found
   (confidence: C)!`), not one cut short by a stop, with C ≥ 2, inside Settings' range
   (`parsers/cyanrip_offset_search.accept`, `MIN_AGREEING_TRACKS`). C is the count of the
   disc's tracks that agreed (`cyanrip@52bde2d:src/cyanrip_main.c:1169-1186`). A value
   found on one track is shown and not saved. The drive ledger's rule is unchanged: a found
   offset never replaces one the user typed or one already confirmed
   (`drive_profiles.reconcile_offset`); it is saved as one measurement (MEDIUM) and is
   CONFIRMED when the drive list or a typed value agrees.

**Why.** Zero-terminal for a drive the list does not know, and the owner's rule *test the
drive once, up front*, without minutes of extra reading on drives that already have an
answer. Two tracks agreeing on an exact sample offset by chance is very unlikely; the risk
more tracks would not remove is a disc whose AccurateRip entries come from a different
pressing, which only a second disc addresses.

**How to change it later.** Run the search on every automatic check: make
`DriveSetupDialog._offset_due` ignore `_offset_saved` (and the window's `offset_saved`
becomes informational). Never run it by itself: pass `offset_saved=None`. Ask more of the
disc: raise `MIN_AGREEING_TRACKS` and the sentence in `accept`. Turn it off: make
`CyanripImpl.supports_offset_detection` return False, which hides the button and the
automatic search. Each change has a test that names it (`tests/test_cache_check_auto.py`,
`tests/test_cyanrip_backend.py`).

**Done 2026-12-03 (TASKS R250).** A second, different disc in AccurateRip that agrees
confirms the offset (the profile keeps the disc, so two searches of one disc do not look
like two), and a found offset that loses to a saved one is said on screen
(`offset_search_outcome.py`).
Hardware: `-f` has been graded on one drive (the reference BDR-209D, +667, 14 of 14 tracks
agreeing in 32 s on 2026-11-25).


### KDD-51 — CTDB submission is in scope, gated on the CTDB server accepting our client; amends KDD-12 and KDD-14 (decided 2026-12-09)

**Context.** KDD-12 kept CTDB submission out of scope as "likely subject to the same trust-gate
as AccurateRip submission", and KDD-14 shelved it as "opt-in power-user territory". Neither
cited a source for the trust gate. The parity audit of 2026-11-25 (`docs/eac-parity.md`
Part H.6 item 3) relabelled it **parity**, since EAC's CTDB plugin submits, and recorded the
one unknown: whether the CTDB server accepts a submission from a client it does not list.
The owner was asked on 2026-12-09 (the roadmap's question Q2).

**Decision (the owner, 2026-12-09: *"If we can do we should"*).** CTDB submission is **in
scope** (TASKS R43, which stays open). The gate is the server, not a policy we assume: the
work is built only once the CTDB server is shown to accept our client's submission, and if it
does not, the row says so with the server's own answer and the feature is not built.
CUETools' rule binds whatever is built: submit only with AccurateRip confidence above 1, and
never a track AccurateRip rejects (EAC's plugin submitted one, Part H.3).

**What it amends.** KDD-12's *CTDB submission* bullet ("Stays out of scope") and KDD-14's
*Submission shelved* bullet: both are superseded by this decision and stay as the record of
what was believed. AccurateRip submission is unchanged: it stays deferred (R52; KDD-48).
`TASKS.md`'s out-of-scope list no longer names CTDB submission.

**How to change it later.** If the server refuses, record its answer on R43 and move CTDB
submission back to the out-of-scope list in `TASKS.md` with a pointer here.

**Amended 2026-12-16 (R43, the owner's answers that day).** Built before the server was asked,
and gated shut in the code: `ctdb/submission_gate.SUBMISSION_ALLOWED = False`, so nothing is
sent until the owner says so. The Full acceptance run checks what would be sent, read-only.

### KDD-52 — Checkpoints: a release proven good is frozen on a locked branch, ours and the fork's (decided 2026-12-12)

**Context.** The owner, 2026-12-12: *"at every major checkpoint we need to make a fork that will
just live there as a baseline of a previous version, no deleted, no changed, its just there, and
if needed we can rebuild from there ... a fully working checkpoint, the rules may change, but no
bugs ... on major releases with no bugs known."* Release tags (`v*`) were already locked by a
ruleset with no bypass (KDD-43), and a published release's AppImage cannot be edited, so every
release's code and build already survive. What was missing: which releases are *proven good*,
the fork's half of the pair, and a branch to start a fix from.

**Decision (the owner, 2026-12-12: *"Lock rule + record now (Recommended)"*).** A **checkpoint**
is a release that meets the four criteria in `docs/architecture.md` §6.3a, frozen as the branch
`checkpoint/vX.Y.Z` at its release commit, under the ruleset *Checkpoint branches* (no update, no
deletion, no force-push, no bypass), with the fork's pinned commit frozen the same way in its
repository and one row in §6.3a's record. A separate repository was rejected: it can be deleted
and its settings drift, where a locked branch in this repository cannot be changed by anyone. A
checkpoint records version X as it was: a rule written later does not reopen it. The first
candidate is 0.8.1 (KDD-35's ladder); no release before it qualifies, each having known bugs.

**How to change it later.** The criteria are the owner's to change, here and in §6.3a; a
checkpoint already made stays, since removing the ruleset is the only way to touch one.

### KDD-53 — We cannot test the drives we do not have, so every rip reports enough for a stranger's drive to teach us; we fix what we know (decided 2026-12-21)

**Context.** Asked how Platterpus reaches EAC parity, or better, and at least never worse, the
owner answered on 2026-12-21: *"we cant know what we don't know, like other drives, what we can
do is make the code and error reporting robust so we can learn. and we can try and fix what we
know."* EAC's breadth is twenty years on thousands of drives; ours is one drive on one machine
(`docs/eac-parity.md` Part F row 29), and no amount of testing here closes that.

**Decision.** Two halves, and neither waits on the other:
1. **Learn from the field.** Every rip, on any drive, records what it met fully enough that a
   person who sends it to us, with a drive we have never seen, teaches us something: the drive's
   own answers kept raw, every error with its code and the dependency's own sentence, output we
   did not recognise kept and shown rather than dropped, and nothing private in what they send.
   A gap in that path is a defect, found by reading it as a stranger would, not by our rig.
2. **Fix what we know.** Each parity gap the record names (`docs/eac-parity.md` Part F3 and
   Part H.7) is worked on as it is known, ahead of guessing at drives we cannot test.

**What counts as private.** A home folder (and so a user name), a hostname, the owner's names
(TASKS R405), and, on the owner's word of 2026-12-21 (*"Hide it from now on"*, TASKS R407), a
drive's serial number: we never need it to diagnose a drive. Only its bytes are masked, in what
is sent or filed, so the drive's raw answers stay raw otherwise (`drive_serial.py`); the files
on the person's own machine keep it.

**What it rules out.** Claiming a drive, disc or behaviour works because ours does; and calling
an area finished because nothing has reported a problem, since an absence of reports is a fact
about who has tried it (`docs/testing.md` §5.az).

**How to change it later.** The owner's to change. It does not amend the 0.8.1 gate (KDD-35),
which still asks for two machines and two distros.

### KDD-54 — Everything Platterpus generates goes in one folder, `Downloads/output-platterpus`, shared with the cyanrip fork's tools; the music is never removed (decided 2026-12-26)

**Context.** The owner, looking at a home folder with both projects' test files loose in it,
on 2026-12-26: *"we need to make sure we are not saving in 10 different directories. pick a
spot, common for cyanrip fork to also save to if needed"*, then *"bundles, logs, etc, should
all be in 1 location"*. Counted that day, the app wrote to about ten places, three of them in
plain sight in the home folder, and the fork's tools to six more over their history.

**Decision.** One folder for everything generated, in the desktop's Downloads folder:
`output-platterpus/`, holding `bundles/` (files to send), `logs/` (the app's log and its
histories) and `tests/` (one folder per test run). Downloads, because it is where a person
looks for a file they were told to upload and it is not hidden; asked of the desktop
(`user_dirs.py`), because its name depends on the language.

**What stays where it is,** on the owner's word the same day: *"application, dependencies, and
music files should be either in default, or user chosen locations and those are fine. and music
files should not be removed by an uninstall or cleanup"*. So the settings, each drive's profile
and the note of what an install added stay in `~/.config/platterpus`: people empty Downloads,
and losing those would cost a drive setup. The histories in `logs/` are the price of one place:
emptying the folder loses the time estimates' history, which builds again.

**Homes considered and not taken.** `~/.local/share/platterpus` is the standard's place for a
log, and nobody finds it without help. `~/platterpus-rig` is loose in the home folder, which is
the complaint. A folder per test (`output-<test>`, the owner's rule to the fork that morning)
is one more folder for every test.

**Amended 2026-12-27: the log of problems is in the standard place as well.** The owner:
*"you moved all logs and such into the download folder. also keep a log of application crashes
and isues in the correct standard location, and copy it to the other output folder, so we have
both and the downloads folder, if it gets deleted, doesnt lose it all"* (TASKS R462). So
`problems.txt`, the warnings, errors and crashes alone, is in `~/.local/state/platterpus`, the
folder the XDG Base Directory Specification names for logs (`$XDG_STATE_HOME`; version 0.8), and
in `logs/`, and each is made again from the other. Everything else stays in the one folder. The
state folder, not the `~/.local/share` of older versions: the specification moved logs out of
that one in 2021.

**Amended 2026-12-28: the one folder is output only.** The owner: *"this folder should only be
an output folder, copies of needed files. if logs are important for the function of the app,
keep the master copy somewhere that makes sense near the app. only send duplicates here"*, and
*"make sure if the needed folders are removed, that they can be rebuilt from scratch"* (TASKS
R508). They were right about the price named above: the histories, the drive setup records and
the log in use were in the folder people empty. So all of them are in the state folder,
`~/.local/state/platterpus`, and `logs/` holds duplicates (`log_copies.py`). Either folder can
be deleted, with the app open or closed: what is left makes the other again, and with both gone
the app starts from nothing. *Clean up old files* asks both folders, and leaves in the app's own
what it still works from (TASKS R509). The settings stay in `~/.config/platterpus`. *Not taken:*
`~/.local/share/platterpus` beside the app's data, for the reason above; and one folder with a
backup, because a backup nobody made is what the owner asked not to depend on.

**The music.** No code of ours removes it. The uninstaller's *Delete my rips* and
`--remove-rips` are gone, and the uninstaller and the clean-up both refuse any path that is the
music folder, is in it, or holds it (`user_locations.would_take_music`; TASKS R445). A rip a
TEST made is in that test's own folder and goes with the test.

**With the fork.** The folder is proposed to it as one shared place, with what each side may
clear, in a lap (the owner, 2026-12-26: *"make sure to discuss this with fork in the laps to
make sure both are on the same page with where files go and cleanup"*). It agreed the
same day (its round 47 lap 5 S15 and S26, its US-86): its three tools move after the release
of ours that makes the folder, 0.7.143.

**How to change it later.** The owner's to change. The folder is one constant
(`paths.OUTPUT_DIR`); a move also needs `old_places.py` to bring the log along and a line in
`old_files.py` for what is left behind.

### KDD-55 — The read, the music file and the submission each have their own proof (decided 2026-12-28)

**Context.** The one-disc run of 2026-12-27 read track 5 of the reference disc 101 more times,
over about two hours and twenty minutes, and one read was right. CTDB's repair put all seven
wrong copies right in seconds. We asked the owner whether the repair may come first, and said it
changes how a track is proven. Their answer was a better question: *"what happenes if we are the
master application submitting to these sourced? how do we get to be archival quality? this is
the answer we want, and we might as well keep to it now"*.

**Decision.** Three things, each with its own proof, and none standing in for another:

1. **The read** is what this drive returned. It is kept unchanged, with its checksum and every
   pass that made it, whatever is done to the file afterwards.
2. **The music file** is the best audio we can prove. It may be repaired from CTDB, when CTDB's
   own checksum and AccurateRip both confirm the result; then it is called repaired, the samples
   changed are listed, and the original read can be put back.
3. **A submission** is a reading of the disc made without looking at the answer. A repaired track
   is never one, and neither is a read kept because a database matched it: a match is why it was
   kept, so it is no new evidence for that match. Two reads that agreed are, and so is a first
   read. A disc in no database is reported as *read the same way several times on one drive*, not
   as proven.

**Why it follows from the question.** A database is worth what its submissions are worth. If the
largest client sent back what the database had given it, every confidence figure would grow and
none would mean anything, and a wrong entry would confirm itself for ever. EAC's plugin sent this
very disc with track 5 read wrong (`output_reference/EAC_flac/eac_baseline_police_classics.log`,
line 258), which is the harm in one line.

**What it changes.** `read_choice.py` says which reads a database chose, and both submission
records refuse a rip that has one (TASKS R472): the 2026-12-27 rip was marked fit to submit with
two. When both databases confirm that a repair would be right, the long single re-reads are
skipped (TASKS R468). *Archival Exact* still tries for a genuine read first, since the read is
what that goal is for. Nothing is submitted anywhere: both gates stay shut (KDD-48, KDD-51).

**What it rules out.** Counting a repaired or a database-chosen copy as a reading, in any record;
and calling a disc proven because one drive repeats itself.

**How to change it later.** The owner's to change.

## 9. Working with the maintainer, and the deviation policy — moved from `CLAUDE.md` (2026-11-16)

`CLAUDE.md` keeps one line per item of both lists (`TASKS.md` R32); their full text, with the owner's words each one quotes, is kept here.

### 9.1 Deviation policy

*Verbatim from `CLAUDE.md` at `3e2f194a` (Deviation policy), moved here on 2026-11-16 when that file was trimmed to what a session needs on every task (`TASKS.md` R32). Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section.*

When in doubt during any session, stop and ask the user before doing the following:

**Must ask before doing:**
- Adding a dependency not listed in `DEPENDENCIES.md`
- Changing the distribution model
- Switching the GUI framework
- Skipping, reordering, or redefining a P0 feature
- Reaching for `appimage-builder`
- Bypassing the host-exported `~/.local/bin/<ripper>` routing (currently cyanrip)
- Adding scattered dependency checks outside the self-management subsystem
- **Switching the container to a new cyanrip pin while a handshake round is open** — the pin moves only when a round closes, and both verifications must be in (`docs/cyanrip-handshake.md`). *Releasing* while a round is open no longer needs the ask: protocol v8 §6b (E1, E9) retired it on 2026-10-11, on the maintainer's word of 2026-10-07.
- ~~**Writing a new handshake lap**~~ — **RETIRED 2026-09-13**, and moved to *just do it*: laps now travel by git, so writing one and sending it are the same act and the failure the ask guarded against (a lap written and never carried) is gone. Write it, commit it, push it, and tell the maintainer which commit it is on. See Critical rule #12's *Laps travel by git*. **Still ask before**: switching the pin while a round is open — listed above. (Releasing while one is open stopped needing the ask with protocol v8, 2026-10-11.)

**Just do it (no ask needed):**
- Renaming a function, variable, or local module
- Splitting an oversized file into focused submodules
- Small refactors for readability or to match project style
- Adjusting type hints, docstrings, or comments
- Reordering imports or reformatting per the linter

The line between these is judgment. When in doubt, the safer call is to stop and ask.

### 9.2 Working with the maintainer (learned)

*Verbatim from `CLAUDE.md` at `3e2f194a` (Working with the maintainer (learned)), moved here on 2026-11-16 when that file was trimmed to what a session needs on every task (`TASKS.md` R32). Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section.*

This project is as much about building durable standards as shipping the app — so this section captures what past sessions learned about *how this maintainer works and what they value*. Treat it as guidance, not law.

- **North star: "good music, good cover image, good everything."** The goal isn't "a rip" — it's a complete, trustworthy library entry: bit-perfect audio (provable via CRCs), correct tags, embedded cover art. When weighing work, favor what moves the whole experience toward that.
- **UX responsiveness is a feature, not a polish item.** The maintainer notices and reports freezes, dead buttons, and "Not Responding" windows immediately, and values them fixed ("users value those to be as responsive as possible"). This is why the GUI-thread rule above exists. A working feature that *feels* broken (frozen, silent, ambiguous) is a bug.
- **Zero-terminal for end users.** The target user downloads one file, double-clicks, and answers prompts — no command line. Distribution and setup decisions are judged against that bar (KDD-17).
- **The user's desktop settings are the defaults, and the app works with them** (the owner, 2026-12-10, of windows still taking the keyboard during a run: *"my default settings should be assumed default for everyone. we should not expect people to change setting to suite a ripping app"*). A fix never asks the person to change a desktop, window-manager or system setting, and never depends on one being changed: if the app misbehaves on a stock desktop, that is our bug, fixed in the app (TASKS R346). A workaround offered for one evening's run is not a fix, and is not suggested in place of one.
- **Limited programming experience → optimize for the next reader.** Comment intent, not mechanics. Explain *why*. Spell out reasoning rather than asserting; the maintainer asks "is this arbitrary or is there a reason?" and deserves the reason. Prefer clarity over cleverness everywhere.
- **Build for contributors who aren't them, in ways not yet conceived.** Leave extension seams and document them (`docs/architecture.md`). Modular, adapter-bounded, test-covered code is the deliverable — not just working code.
- **EAC is the gold standard: match it 100% and we succeed; beat it and we win** (the owner, 2026-11-04: *"eac parity is good and is acceptable. doing better is fantastic, and we want to do that if technically possible. but they are the "gold" standard, if we match them 100% we succeed. if we are better we win. keep those priorities in mind when make tasks and such."*). Order work by that: a gap where EAC succeeds and we do not is **parity** and comes first; doing what EAC cannot is a **win**, pursued when technically possible. Label tasks as one or the other (`docs/eac-parity.md` → *Standing direction*).
- **Real hardware is the ground truth.** Many of the best fixes came from real-disc testing on the Bazzite + Pioneer BDR-209D rig (the >587 offset bug → cyanrip; the cdrdao TOC flake → Rescan; the EAC baseline). Code-side prep is welcome, but the final proof is a hardware run; flag hardware-gated work honestly.
- **"Burn" means writing a disc, and only that, on both sides** (the owner, 2026-11-11: *"a rip is a read from the drive, a burn is write to a cd to the drive. i do not plan to do burns right now."* and *"both sides shouldnt use burn unless they mean it as i said"*). Round 39's five back-to-back rips were called a "test burn", borrowed from *burn-in*, and that is a wrong statement about what the drive did. Say *the five-rip run*, *repeat rips*, *used up* (time), *caught out*; keep the word for a CD-R someone burned or a burner program. Records keep what they said (sent laps, released CHANGELOG sections, the session log, filed evidence names); everything current is held by `tests/test_burn_means_writing_a_disc.py`. It travels to the fork in our round 39 lap 4.
- **Test the drive once, up front; test the disc per disc** (the owner, 2026-11-12: *"we should probably do as much up front testing as we can, and leave anything as a per drive by per cd as to them."*). Anything that is a property of the DRIVE (its read offset confirmed, cache defeat, its declared capabilities such as accurate stream and C2, whether its commands work) runs at drive setup, once, is saved to that drive's profile, and runs again only when the drive changes. Only what depends on the DISC (metadata, gaps and the cue, verification, repair) runs per disc. EAC makes the user remember its setup steps (the owner's guide: *Detect Read Features*, offset calibration); we do them for the user, in that order.
- **Every shipped bug gets a regression test in the same change.** Institutional, non-negotiable (see `docs/testing.md`).
- **A version number is a claim about the field, not about CI** (maintainer ruling, 2026-08-19; KDD-35; the full statement, every amendment and the evidence ledger are `docs/testing.md` §5B). *[The ladder this copy stated (0.8.1's two passes on two machines and two distros, and "1.0.0 additionally needs more than one person, machine and distro", which moved to 0.9.0 on 2026-12-09) was replaced by a pointer on 2026-12-09, the owner's Q9: the bar each version needs is the table in `docs/testing.md` §5B → *The thresholds*, the ladder's one home.]* "The five failures were each understood" is not a pass. `tests/test_no_stale_version_claims.py` §3 refuses a bump the ledger does not support. **`0.7.100` was gated on a FULL hardware pass and shipped once that run existed (2026-10-07); the jump to `.100` is the maintainer's numbering, not a typo — do not "correct" it to 0.7.0. The next gate is 0.8.1, above.** "Error free" means **zero failures in the ARCHIVAL sections**, with UX failures recorded, triaged, and non-blocking — and **the classification is a property of the TEST, declared in advance, never a judgement made about a FAILURE after seeing it** (`docs/testing.md` → *Acceptance severity*). A UX failure that shares a root cause with an archival one is archival. That prohibition is **directional**: if a re-grade makes a version EASIER to reach, be suspicious of it; if harder, this rule is not the objection — and re-grade the **field the gate reads**, not only the prose beside it.
- **Never hand back an instruction file. Hand back three steps and a file to run.** (Directive, 2026-08-11: *"i should never get an instruction file again for 99.9% of times. it should be some text telling me step 1 is to do a normal rip, step 2 is to download and run this X file and give me 2 or 3 steps on that and what to upload and to which repo."*) A document of manual steps is **work handed back**, and it is a symptom, not a deliverable: every hand-edit and every "now run this, then run that" in a written procedure is a thing the software was supposed to do. The shape of a correct answer is short prose in the reply — *do the ordinary thing; download and run this; upload the result here* — and the automation absorbs everything mechanical. Twice now a checklist was written where a command belonged (2026-08-09, a 3-command list with 2 hand-edits, which became `--rig-session`; 2026-08-11, the same reflex again). If a procedure cannot be reduced to that, say *which* step resisted automation and why, rather than writing the long version and calling it done.
- **Times: every record in UTC; a time written to the maintainer in New York time on a 12-hour clock, labelled, with UTC beside it** (maintainer, 2026-10-19; matched to the fork's wording in round 35 lap 16, on the owner's rule that UTC is the stamp and local time is derived from it). Laps, statuses, commits and logs carry UTC. In a reply, write e.g. *6:33 PM EDT (22:33 UTC)*, naming EDT or EST as is in effect, and the HANDOFF line the same way, since the fork writes it so. **Read the time from `date -u` before writing it; never estimate it** (2026-10-26: a HANDOFF stamped 06:57 UTC at 02:19 UTC, written from no clock; the container's clock was right).
- **Momentum with safety.** The maintainer pushes for autonomous forward progress ("proceed", "get it done") — so act on reversible, in-scope work without asking, commit in small test-green units, and report at milestones. Still stop for destructive or scope-changing decisions.
- *(The release-hold bullet moved to `docs/architecture.md` §6.3 → *The release hold, and each word that released through it*.)*

- **Anything needed from the owner comes as options, with a recommendation.** (The owner, 2026-12-02: *"for things you need me on, give me options and a recommendation, and this should be standard moving forward for all repos."*) Every decision, approval or answer asked of the owner, in chat, in a handoff's `ASK:` line or in a lap's handoff, is put as two to four options, the recommended one first and marked *(Recommended)*, each with what it means and what it costs, and one line on why the recommendation. Where the question tool is available it is used, recommendation first, and a free-text answer stays open. A question with a conventional default is not asked: the default is taken and said. It travels: the fork's next lap carries it, and each of the owner's other repositories takes it into its own instructions file.

- **Use pictures wherever they help, not only in reports** (the owner, 2026-12-09: *"use them if needed. not just for reporting, but for help, FAQ, general help and other files, and anything else that seems useful"*). A diagram, chart or annotated screenshot belongs in the User Guide, help pages, FAQ, README, contributor docs and reports to the owner wherever it says something faster than prose. Each one shipped in the program or the repository is generated by a committed script (never hand-drawn), carries alt text, reads in light and dark themes, and never shows status by colour alone (the accessibility convention). The first rows are G42 to G44 (TASKS R314 to R316).
---

*Last updated for Platterpus v0.7.144.*
