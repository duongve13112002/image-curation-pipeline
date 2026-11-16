# T-LABELP3: the four P3 findings of the T-LABELFIX review (decision 282; R-007, R-004, R-001, R-031)

## Step 0 (continued without stopping, as the brief fixes the plan)

1. **Unknowns and failure modes:** (a) whether the asked text of a verdict file is the concept's joined list or one keyword: checked in `vlm/stage_prompts.py` (`KEYWORD_JOIN = " | "`): a concept request shows the keywords joined by ` | `, a keyword request one keyword, so both are told apart by structure; (b) a `|` inside a Markdown cell shifts the columns (the parser refuses it), so a list needs the GFM escape `\|`; (c) changed digests of a table already committed (13 rows in `data/t022b-cal`); (d) a pin moving (default router pairs, report pins); (e) a cut moving through F4.
2. **Questions:** none blocking. Conservative choices: split with the profile separator only (no second separator); ambiguous text (empty or repeated piece) refuses the import; the confirmed-absent rows get their own `by_role` key and a second note, the existing note text is not changed (a changed note moves report pins).
3. **Plan:** F3 import split + `\|` escape + new unused reason; F4 `by_role`/`role_notes`; F1, F2 tests; docs; test sets; ruff, mypy; 5 mutants; live read-only check. Finish line: F1-F4 tests green, default pair pin and the 13-row table unchanged, lint clean.

## Steps

- 1 F3: `ground_truth/user_verdicts.py` (`separator_of`, `split_asked`, `\|` cells, `build_rows`/`import_user_verdicts` take `separator`), `user_verdicts_cli.py` passes it; `fit/user_verdicts.py` reason `asked_text_matches_no_concept_or_keyword`.
- 2 F4: `fit/router.py` `_role_key`, `_pessimistic`, `USER_VERDICT_NOTE`; counting and notes only.
- 3 Tests: `tests/fit/test_labelfix_verdicts.py` (F1 digest, F2 `is_own`, F3 reasons and multi-keyword match, F4 by_role and no-cut-moves pin), `tests/ground_truth/test_user_verdicts.py` (split, escape, ambiguity, separator, CLI refusal).
- 4 Docs: G-ground-truth, S6-router, contracts/README, implementation-notes (section T-LABELP3).

## Template (kept for the audit rows below)

## Brief header

- **Goal:** one result, finished in one run; a redo loop is the failure.
- **Done check:** a runnable command or checkable item (a passing test, a rendered file, a size, hash or command output), never vague; the worker stops when it passes.
- **Scope:** the files the task may change; one owner per file.
- **Out of scope:** what the worker must not do (side refactors, audits, other stages, optional checks); found issues go under `Noticed, not done`.
- **Output:** the report format and a size cap (for example "report under 15 lines; details in the task file").
- **Step budget:** about how many tool calls the task should take; past it, stop and report (split larger work into phases).
- **Run limit:** time, plus what is not allowed (GPU, network, paid calls).
- **Trivial:** `yes` only for a wording or configuration-value edit; it skips Step 0.

## Step 0 (before any edit)

Unless the header says `Trivial: yes`, write into the task file first:

1. **Unknowns and failure modes:** how this could fail (tools, data, formats, edge cases, rule conflicts, hooks or CI reading the files).
2. **Questions:** at most 5, ranked by impact, each with a proposed answer.
3. **Plan:** what exists, what is missing, the steps, and finish checks mapped to the done check.

A file-changing task then replies with Step 0 and stops until the plan is approved (who reads it: [PM_POLICY](../../.agents/policy/PM_POLICY.md) section 4). Reviewers, scouts, checkers and researchers put Step 0 at the top of their report and continue. Step 0 reuses `Research required before code` and the hazard map; it adds no separate research step.

After approval, build one step at a time inside scope, with a two-line summary per step under `## Steps` in the task file. Deliver the output, the plan, the check results and `not_run` (what was not done, with the reason).

> [!IMPORTANT]
> Runtime work cannot start until `Configuration impact` is complete and cannot be accepted until every changed operational value has a tested row in `Configuration audit`. Missing or ignored configuration is a failed task.

Use this compact template for every delegated task. Remove irrelevant rows only when the `Configuration impact` section explains why they are not applicable.

## Task brief

- **Task name:**
- **Responsible role:**
- **Task difficulty and assigned model:** (host, model and `.claude/agents/*.md` definition on Claude Code)
- **Reasoning effort and reason:**
- **Preloaded skills:**
- **Current status:**
- **What was already done:**
- **Expected output:** (goal, done check and scope: brief header)
- **Constraints and security cautions:**
- **What must not be repeated:**
- **Ignored evidence paths:** (required for review and audit briefs) local, Git-ignored files the verdict depends on, such as `configs/**/*.local.yaml`, `runs/` reports and `.tmp/` evidence; write `None` with a reason.

### Research required before code

List the questions that must be answered from primary sources before any implementation: official docs, model cards, papers, library source at the installed version, and existing notes under `docs/note/`. Write `None` only with a concrete reason, for example "pure refactor of project-owned code, no external API or algorithm". The implementer records answers in `Research evidence` before the first code change. A handoff without it fails.

### Configuration impact

Name every affected model/provider/path/device/resource/concurrency/inference/timeout/lifecycle setting and its schema plus profile source. Write `None` only with a concrete reason.

## Completion report

- **Work completed:**
- **Result and evidence:**
- **Important changes and reasons:**
- **Problems, risks and remaining work:**

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
|  |  |  |  |  |

Every external function, class, algorithm, formula, model convention or protocol the change relies on has a row. Re-use an existing note by citing it rather than re-researching. Reviewers check this table first; an unbacked external claim is a finding.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
|  |  |  |  |  | Configurable / protocol-bound / artifact-bound / safety-bound / test-only / defect |

An unclassified runtime literal, ignored configured field, hidden material default, or a setting without both an override test and a refusal test, is a release blocker.

## Completion report (T-LABELP3)

- **Work completed:** F1 test of the `run.py` digest skip (`test_the_label_source_and_the_table_report_enter_the_router_digest_only_when_set`, from the reviewer's probe A). F2 test `test_a_cross_keyword_row_a_verdict_relabels_is_not_an_own_row_under_agent_labels`. F3: the import splits the asked and named text with `input.folder_mode.keyword_separator` (`split_asked`, `separator_of`), reads `\|` in a cell as a literal bar, refuses an empty or repeated piece naming the row; unmatched verdicts get `asked_text_matches_no_concept_or_keyword` when the scenario never asks that text, `pair_not_built` only when the text exists where the image does. F4: `by_role` counts a verdict-confirmed wrong-folder row as `<role>:user_verdict`; the wrong-folder note only while a row without a verdict holds the role; `USER_VERDICT_NOTE` for the confirmed rows. Asked text checked: a concept request is the keywords joined by ` | ` (`vlm/stage_prompts.py` `KEYWORD_JOIN`), a keyword request is one keyword: both handled by structure, no ambiguity left to refuse beyond empty/repeated pieces.
- **Result and evidence:** `tests/fit tests/ground_truth tests/router`: `1819 passed, 1 skipped in 219.02s`. Configs sweep and importers (`tests/profile` including `test_config_key_effect` and `test_schema_export`, `tests/export/test_s9_settings.py`, `tests/cli`, `tests/vlm/test_vlm_secret.py`, `tests/vlm/test_s7s_calibration_and_prompts.py`, `tests/review` (3 files), `tests/gpu_pass/test_gpu_smoke.py`): `2344 passed, 4 skipped in 1203.72s`. After the last formatting and a mypy annotation fix: the three changed test files `68 passed in 14.12s`. The default router pair pin (`test_default_router_pairs_bytes_match_prechange_pin`) unchanged and green. Not existing: `test_evidence_hash_scopes`, `test_json_depth` (no file or test name matches in `tests/`). The digest-pin suites are inside `tests/fit` (`test_report_pin`, `test_noise_*`, `test_fit_round1`). All through `test_slot.py`, `-n 1`, basetemp `.tmp/p3/bt`. `ruff check`: `All checks passed!`. `ruff format --check`: `1 file would be reformatted, 1147 files already formatted`, the one file is `docs/dependencies-and-environments.md:72` (an embedded code block, untouched by this task; none of my files). `mypy` (bare): `Success: no issues found in 546 source files`.
- **Mutants (7, scratch copy of `src` about 3.5 MB, `.tmp/p3/mut.py`, baseline of the copy 59 passed):** M1 `_role_key` never separates: killed; M2 `_pessimistic` ignores `label_source`: killed; M3 import does not split: killed; M4 `\|` not honoured: killed; M5 no-text verdict not blocked: killed; M6 `run.py` always skips `label_source` (the reviewer's R1): killed; M7 `own_row = True` always (the reviewer's R3): killed. A first M7 pattern did not apply (text reflowed by the formatter) and was fixed and rerun.
- **Live read-only check (`.tmp/p3/live_ro.py`):** read two files of `data/t022b-cal` (the committed `user_verdicts.parquet` and its record) and `runs/vlmkinds-fit1/user-label-verdicts.md`; no `Storage.open`, nothing written there. 13 rows, recorded digest `sha256:4733642547ec0bd5e7e64ebea0cf413b189a707cb4c86b76aa72610cc150e3d8` equals the digest of the committed rows and of the rows re-split by the new code; every keyword list (all length 1) and every key identical; `source_sha256` matches the file. So the 13 verdicts resolve the same (same keys, same digest). `not_run`: the pair-level rebuild of the router pairs and VLM rows (it needs `Storage.open` on the main data root, which registers a probe record there).
- **Important changes and reasons:** `\|` escape: without it a multi-keyword text (with the default separator `|`) could not be written in a Markdown cell at all, so F3 needed it. Table layout and `FORMAT_VERSION` unchanged (a single keyword is still a one-entry list). `WRONG_FOLDER_NOTE` text unchanged (report pins), a second note is added only when a confirmed row exists. Docs: `docs/stages/G-ground-truth.md`, `docs/stages/S6-router.md`, `contracts/README.md`, `docs/implementation-notes.md` (T-LABELP3 section).
- **Problems, risks and remaining work:** a profile whose separator is not ` | ` does not split a pasted prompt text (stays one keyword, reported as unmatched); the router and VLM fits were not rerun on the labels. Noticed, not done: reviewer's note on a named verdict blocked in one scenario and used in another giving one `ask_key` two labels (not probed); `docs/dependencies-and-environments.md` formatting.

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| What text does the VLM show for a concept and a keyword? | `src/curation/vlm/stage_prompts.py:20,58` | Read raw | concept = keywords joined by ` \| `; keyword = one | source-verified |
| How is a keyword line split and which pieces are dropped? | `ground_truth/keywords.py` `split_keywords` | Read raw | trims, drops empty and repeated (after fold) pieces and reports them | source-verified |
| Which pairs ask which texts? | `fit/pairs.py` (`router_pairs`, `vlm_rows`) | Read raw | concept rows ask the concept's list, keyword rows one keyword | source-verified |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Separator that splits the asked text of a verdict | `input.folder_mode.keyword_separator` (existing, no new key) | `separator_of`: missing or empty refused; `split_keywords` for pieces | `configs/curation.example.yaml` (existing value) | override: `test_another_separator_splits_by_the_same_structure_and_the_default_does_not_apply`; refusal: `test_the_separator_is_the_profiles_and_a_missing_or_empty_one_is_refused`, `test_the_import_command_refuses_a_profile_without_a_keyword_separator`, `test_an_ambiguous_asked_text_is_refused_naming_the_row` | Configurable (reused) |
| Keyword comparison of the key | `input.folder_mode.keyword_compare` (existing) | `compare_of` | existing | unchanged tests (`test_the_comparison_is_the_profiles_and_a_bad_one_is_refused`) | Configurable (reused) |
| Markdown cell break and `\|` escape | none (file format) | `_CELL_BREAK`, cell-count check | none | `test_an_asked_or_named_text_with_the_separator_becomes_a_keyword_list`, `test_a_bar_without_the_escape_still_shifts_the_columns_and_is_refused` | protocol-bound |
| Reason code `asked_text_matches_no_concept_or_keyword`, role key suffix `:user_verdict`, `USER_VERDICT_NOTE` | none | n/a (report names) | none | `test_a_text_no_scenario_has_is_told_apart_from_a_pair_one_scenario_did_not_build`, `test_by_role_and_the_notes_count_a_confirmed_wrong_folder_row_apart` | protocol-bound |
| Any threshold, budget, model, device, worker | none added; no cut moves (`test_marking_wrong_folder_rows_as_verdict_confirmed_moves_no_cut`) | n/a | n/a | n/a | none |

## Handoff

- **Current status:** F1-F4 fixed with tests; checks above green; not committed; fits not rerun on new labels.
- **What was already done:** code, tests, docs, 7 mutants (all killed), live read-only check of the 13 committed verdicts (same keys and digest); scratch removed except `.tmp/p3/live_ro.py` and `.tmp/p3/mut.py`.
- **What the next agent must do:** review the diff (the PM commits); add `applied:` markers for decision 282 (PM-owned); when a verdict file holds a multi-keyword concept, write the cell as `A \| B` and reimport (the committed 13-row table needs no reimport).
- **What must not be repeated:** `Storage.open` on the main data root for a read-only check (it registers a probe record); mutant patterns copied from unformatted source (reformatted lines do not match); two concurrent `pytest -n 2` runs.

## Review (Claude)

**Step 0 (read-only):** unknowns: can `\|` shift a column or merge rows; can the new unused reason mislabel a real pair; does the F4 pin cover every fit result field. Plan: read the diff, probe `_cells`/`split_asked`, read `for_scenario`/`report`, run the two changed test files (`-n 1`, short basetemp, deleted), 2 own mutants. Finish line: findings index + Verdict.

**Evidence:** `tests/fit/test_labelfix_verdicts.py` + `tests/ground_truth/test_user_verdicts.py`: 59 passed (`-n 1`). Mutants (scratch copy of `src`, run with `-o pythonpath=<copy>`; without it pytest's `pythonpath = ["src"]` silently loads the worktree source): M1 `all(...)` to `any(...)` in `report`, killed by `test_a_text_no_scenario_has_is_told_apart_...`; M2 drop `parsed.problems` in `split_asked`, killed by 2 ambiguity cases. Written: about 8 MB (two `src` copies), deleted.

**Item 1 probes:** `\|` mid-cell and before a tight closing bar: literal bar, no shift. Doubled backslash `x \\| y`: one cell `x \| y`, no shift. Unescaped `|`: extra cell, refused by the count check. `parse_tables` is line-based, so no row merge is possible. `a | | b` and `a | A`: refused naming the line. Only the profile separator is used. A concept keyword cannot contain the profile separator (S3 splits it first), so that case does not arise.

**Item 2:** no wrong reason found. `REASON_NO_TEXT` is chosen only when every scenario holding the image blocks the row; a text askable in any scenario is `pair_not_built`. The askable set (concept sets plus single keywords) is exactly what concept and keyword rows ask.

**Findings (none blocking):**
- P3 `tests/fit/test_labelfix_verdicts.py:664` (F4 pin): compares name, status, reason, values, metrics, curve only; `target`, `data`, `tables`, `artifacts` (the fitted router doc) and `counts` are not compared. Probe: they are equal today (only `router.calibrator` notes differ), so no defect, but a mutant moving the artifact would survive. Fix: also assert equality of those fields.
- P3 `src/curation/ground_truth/user_verdicts.py:189` (`_cells`): a row with no closing bar whose last cell ends in `\|` loses the bar (`| a | x \|` gives `x \`); with a closing bar it works. `\|` is unescaped in every cell, so `user_words` is not byte-verbatim for such a cell. Fix: unescape only the `Asked` and `Named concept` cells, or document.
- P3 `src/curation/ground_truth/user_verdicts.py:123` (`split_asked`): with a profile separator other than `|` (e.g. `;`), a multi-keyword concept asked as `a | b` (protocol `KEYWORD_JOIN`) stays one keyword, is imported, and reports `asked_text_matches_no_concept_or_keyword` instead of being refused. Matches decision 282 (profile separator only); state it in the docs.

**Verdict: PASS.**
