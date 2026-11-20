# T-P3BATCH9: review-sample and audit decisions 394 and 395, and the open P3s of T-024, T-R001, T-E2EREV2, T-AESSCORE

Kind: code. R-IDs: R-001, R-007, R-034, R-031, R-003. Decisions 394, 395, 389, 375, 291. Worktree `p3b9`, no Git write.

## Step 0 (user-approved scope: decisions 394, 395 and the recorded P3 findings; continued without stopping)

- Unknowns: none blocking. Settled by the decisions: the monitoring sample is fixed by seed and item; a row with no thumbnail is not audited.
- Failure modes: a rerun under a new run id re-asks the judges; an image judge answers `unsure` on a blank cell; an audit judge of the same family as the row's judge; one family spelled two ways passing the import; a one-cell sheet resolving a thumbnail it never draws.
- Finish line: one test per item that fails without its fix; targeted mutants killed; review tests green; lint/format/mypy clean.

## Configuration impact

No new user value. The profile keys read are unchanged (`review.monitor_sample_seed`, `review.monitor_sample_max`, `review.audit.*`, `review.contact_sheet.grid`, `review.batch_size`). New literals: `DECODED = "ok"` (protocol-bound, `files.status` of a decoded file), `UNAUDITABLE_FILE` and the report title (protocol-bound file/heading names), salt `review.monitor.v2` (artifact-bound). No example-profile change.

## Findings and fixes (S31: cause, class, fix)

1. **394 monitoring sample.** Cause: `monitor.item_key` hashed the review run id. Class: every sampler of `review/` checked: audit key (keeps the run id: decision 389, a decide rerun measures its own removals with a new run id), `cross_family_sampled` (seed, run, batch number; a batch exists inside one run, stays), second-judge export (no sampling). Fix: key = salt v2 + seed + item; a chosen item with a verdict from any run keeps its slot and is not re-sent (`monitor_reviewed`); quality counts those verdicts. Tests: `test_the_monitoring_sample_does_not_depend_on_the_review_run_id`, `test_a_new_run_id_never_asks_again_about_items_already_reviewed`.
2. **395 no-thumbnail audit rows.** Cause: sampling ran before the thumbnail lookup, so a row with `files.status != ok` was sampled and drew an empty cell. Fix by data: the candidate stream reads the decode shard's `files.status` and skips and counts rows whose status is not `ok` (no reason list, so `corrupt` and `too_large` are covered too); the export writes `audit-unauditable.parquet`; the report prints "Not auditable by image, decided by file checks" with counts. Test: `test_a_removed_row_without_a_thumbnail_is_not_sampled_and_the_report_lists_its_reason`; `tests/review/test_rvw_audit.py` expectations moved (notes.txt no longer sampled).
3. **R-007 audit judge.** Cause: `judged` (families that judged an item) was built only for second-judge rows. Fix: built for the audit rows too; audit rows are sorted and batched by their judged-family set (`_audit_plan`), because a batch bars the union. Test: `test_an_audit_batch_excludes_the_families_that_judged_its_rows_and_never_mixes_them_with_others`.
4. **T-R001 P3 families.** Cause: export/import/runner compared verbatim, `judge_of` folds case. Fix: `src/curation/agent_family.py` (`family_key`, `barred`) used by import, runner (`_eligible`, `_may_take`) and the export's judged set; `judge_of` (in `decision/`, not edited) is pinned equal by a property test. Not done, reported: `judge_of` should call `family_key`; `ground_truth/{silver_judge,keyword_judge,silver_agent_labels,keyword_agent_labels}.py` compare verbatim. Tests: `test_family_key_is_the_comparison_the_two_judge_rule_uses`, `test_barred_compares_families_not_verbatim_text`, `test_the_runner_never_gives_a_batch_to_a_provider_of_a_barred_family_in_any_spelling`, and the import refusal inside item 3's test.
5. **T-024 P3 grid < 2 cells.** `paired` already refused pairing, but `rep_rows` still resolved the representative thumbnail (a stale representative could refuse the export). Fix: `rep_rows` follows `paired`. Settings refuse a zero side. Tests: `test_plan_cells_with_fewer_than_two_cells_...`, `test_a_one_cell_sheet_judges_a_duplicate_alone_...`, `test_a_sheet_grid_with_no_cell_is_refused`.
6. **T-AESSCORE P3.** `load_assets` refusal names the label rule; `docs/implementation-notes.md` says so; the trailing comments of `n_unanswered` and `retryable` moved above the fields (`vlm_stage.py`).

## Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| monitor sample seed and cap | `review.monitor_sample_seed`, `review.monitor_sample_max` | `ReviewSettings.from_values` | `configs/curation.example.yaml` | seed 5 override in the new tests; refusals in `test_review_settings_read_the_monitor_keys_and_refuse_bad_values` | configurable |
| monitor salt | none | none | none | key-moves test | artifact-bound |
| audit quota, seed, enabled | `review.audit.per_reason_max`, `.seed`, `.enabled` | `ReviewSettings` | example profile | `per_reason_max=5` and `0` in audit tests; refusals in `test_audit_settings_read_each_key_and_refuse_bad_values` | configurable |
| sheet grid and batch size | `review.contact_sheet.grid`, `review.batch_size` | grid two integers >= 1, batch <= cells | example profile | `[2,2]` and `[1,1]` in the new tests; `[0,2]`, `[2,0]`, `[0,0]`, `[1]` refused | configurable |
| decode status `ok` | none (`files.status` vocabulary) | decode contract | none | the no-thumbnail test | protocol-bound |
| audit-unauditable file and heading | none | none | none | the report test | protocol-bound |
| agent family comparison | none (`strip().casefold()`) | none | none | property test pinned to `judge_of` | protocol-bound |
| audit-judge exclusion | derived from stored verdicts | none | none | exclusion test | safety-bound (R-007) |

## Checks

Commands run through `tools/agent-workflow/test_slot.py`, `-o pythonpath=src`, `--basetemp .tmp/b`, `-n 2`.

- `tests/review tests/aesthetic`: 622 passed, 3 skipped. `tests/export tests/cli`, the four digest-pin suites (`test_s8_settings`, `test_s8_s5_store`, `test_gpu_settings`, `test_s2_adopt_parts`), `test_examples_and_modes`, `test_config_key_effect`: 705 passed. No pin moved (no profile key, schema or stage hash changed; the review digests `review.export.v2` and `review.audit.v1` are unchanged). No schema drift (the batch schema is unchanged; `audit-unauditable.parquet` is a new file with its own schema).
- ruff check clean, `ruff format --check` "11 files already formatted", mypy win32 and linux "Success: no issues found in 11 source files", `eol_check` clean.
- Mutants (9, scratch copy of `src`, 7 MB): all KILLED, report `.tmp/mutant-report.txt`. The pre-fix failure of each new test is shown by its mutant (M1 resend, M2 no-thumbnail filter, M3 judged families, M4/M8 verbatim comparison, M5 representative, M6 batch mixing, M7 case, M9 report section). By construction the monitor key has no run id parameter left.
- `not_run`: the whole suite; `tests/decision` beyond the pin suites (not edited); no live, paid or GPU call.

## Noticed, not done

- `src/curation/decision/verdicts.py` `judge_of` should call `agent_family.family_key` (outside my scope: the other worker edits `decision/`).
- `ground_truth/silver_judge.py`, `keyword_judge.py`, `silver_agent_labels.py`, `keyword_agent_labels.py` compare `exclude_agents` verbatim (same class, outside the review scope).
- A monitoring item reviewed in an earlier run counts in `monitor_quality` of the new run (decision 394 reading); PM may confirm.
- Existing review batches written before this change keep their keys: monitoring keys changed (salt v2), so a run half-sent before the upgrade may choose a different sample for its remaining slots.
