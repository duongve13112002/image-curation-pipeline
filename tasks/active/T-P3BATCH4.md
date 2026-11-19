# T-P3BATCH4: residual P3s from the T-AESCAND4, T-QJRAW and T-AESFLAG reviews

Lite lane (decision 329) with the decision 347 rule for stop and resume code: invariants below, Opus gates the merge. Brief: `.tmp/pm-briefs/p3b4.md` in the main checkout. The worker fills Step 0, steps, tests, Configuration audit and the handoff labels from `.agents/policy/AGENT_TASK_TEMPLATE.md`.

## Findings (review files under `.tmp/pm-state/reviews/` in the main checkout, read-only)

| ID | File | Finding | Minimal fix | Result |
|---|---|---|---|---|
| C4-g | `experiments/aesthetic/vlm_scorer.py:98`, `:126-186` | Five items the provider always refuses stop every rerun at five paid calls each; the stop message does not say how to get past it | name `vlm.rejection_stop_after` and the rejected item keys in the stop message | fixed |
| C4-h | `experiments/aesthetic/score_cli.py` (rejection limit pass-through) | no test checks that the score stage uses the profile's `rejection_stop_after` (a mutant passing `10**9` survived) | test through `score_profile` | fixed (test) |
| C4-i | `experiments/aesthetic/vlm_scorer.py:223` | no test covers a backend stop and a rejection run in the same call (a mutant saving the rejected run survived) | test | fixed (test) |
| QJ-1 | `experiments/aesthetic/judge_pilot.py:118-119` | resume loader accepts `parse_failed: false` with `checklist_json: null` or `image_size: null` | refuse `image_size is None` and `(checklist_json is None) != parse_failed` | fixed |
| AF-1 | `experiments/aesthetic/score_cli.py:238` | shard state check ignores a `split` key absent from the current identity, so a tune state copied into the test directory passes as test | require `state.get("split") == identity.get("split")`; old test shards stay valid | fixed |
| AF-2 | `experiments/aesthetic/score_table.py:39`, `evaluate_cli.py` | a tune table copied over `paths.score_table` passes `evaluate`, so in-sample tune figures are reported as held-out test | `evaluate` checks the scored identities belong to the test split | fixed |
| AF-3 | `experiments/aesthetic/test_score_split.py:224-288` | VLM tune tests use only `generate` mode; the tune partial-file path (`score_cli.py:322`, `:407`) is untested | test in `score_first_token` mode | fixed (test) |
| AF-4 | `experiments/aesthetic/evaluate_cli.py:44` | no test has an unscored row on the `fit_from_tune` path | test | fixed (test) |

## Invariants (decision 347; every fix must keep them, each with a test)

- No answered paid call is lost; an unsent item is always asked again on rerun; a stop is never committed as a score or as unscored.
- `--split test` behaviour and existing test shards, tables and provenance stay byte-identical.
- Tune and test state never mix: a state, table or report of one split is refused where the other is expected.
- A resumed judge journal neither loses nor duplicates a unit; a malformed entry is refused, never repaired.

## Step 0

(Lite lane, user-approved scope, decision 329: written, then continued without stopping.)

- **Unknowns:** none that block. Two choices made on the conservative reversible side (logged as PM decisions pending user review in the notes entry): (a) `evaluate` checks that the scored identities are a *subset* of the test split with the dataset's human scores, not equality, because candidate 4 scores the seeded `vlm.sample` of the test split; (b) the stop message lists the first `vlm.rejection_stop_after` keys of the rejected run (the calls just paid for), so no new display constant is added.
- **Plan:** (1) read each cited region on the current bytes and audit every state, journal, table and report reader of the six modules; (2) one regression test per finding, shown failing on a scratch mutant of the pre-fix line; (3) fix; (4) mutants, lint, mypy, one run of `experiments/aesthetic`; (5) notes and this file.
- **Finish line:** eight rows above fixed; reader audit listed; every touched invariant has a test; `experiments/aesthetic` green through `test_slot.py`; ruff, `ruff format --check`, mypy clean on changed files.

## Steps

1. Read the review probes and the cited code (`vlm_scorer.py`, `score_cli.py`, `judge_pilot.py`, `score_table.py`, `evaluate_cli.py`, `flag_fit_cli.py`, `vlm_pipeline.py`); reader audit below. Result: 19 readers, 2 more instances of the class than the listed four (`evaluate` did not bind the fit report to the current dataset; the pilot loader accepted a parsed unit without its text).
2. Fixes: `vlm_scorer.py` (message and `run` keys), `judge_pilot.py` (three cross-field refusals), `score_cli.py` (`split` equality), `evaluate_cli.py` (`assert_scores_in_test_split`, dataset digest binding).
3. Tests: `test_vlm_scorer.py` (C4-g, C4-i), `test_vlm_score_stage.py` (C4-h, AF-3), `test_score_split.py` (AF-1), `test_flag_fit_cli.py` (AF-2, AF-4, isolated check), `test_evaluate_cli.py` (dataset now needed; tune-labelled dataset refused), `test_judge_pilot.py` (QJ-1).
4. Mutants, lint, mypy, final run (below); `docs/implementation-notes.md` marks the P3s fixed.

## Reader audit (state, journal, table and report readers; class: validates the keys or types present, not the full invariant)

| # | Reader | Verdict |
|---|---|---|
| 1 | `score_cli.py` pending marker (`json.loads(pending) != identity`) | OK: full equality |
| 2 | `score_cli.py` shard state check | **defect AF-1, fixed**: loop over identity keys never saw a key absent from the test identity |
| 3 | `score_cli.py` end-of-run `states` (counters, `elapsed_seconds`, `warnings`) | OK, not fixed: the state is bound to its table by `output_sha256`; counters are type-checked again by `read_score_table` and cross-checked against the rows by `evaluate`; a wrong type raises, nothing is repaired (Noticed) |
| 4 | `score_cli.py` existing target table (`equals(..., check_metadata=True)`) | OK: full equality |
| 5 | `score_cli.py` dataset table (columns, unique ids, split values) | OK |
| 6 | `score_cli.py` reused embedding table and head record (digest, columns, identity set, `embedding_sha256`, `profile_sha256`) | OK |
| 7 | `score_table.read_score_table` (columns, exact run keys, lineage, digest, counters) | OK for what it owns; split membership is a cross-field rule that needs the dataset, so it lives in the callers (8, 10) |
| 8 | `evaluate_cli.evaluate_profile` scored rows vs split | **defect AF-2, fixed** (`assert_scores_in_test_split`) |
| 9 | `evaluate_cli` flag-fit report vs current dataset | **defect found by the audit, fixed**: `dataset_sha256` was never compared, so a cut fitted on another dataset table was applied; now refused |
| 10 | `flag_fit_cli.fit_flag_profile` tune table (`assert_scores_cover_tune_split`: exact set, human equality) | OK |
| 11 | `flag_fit_cli.read_flag_fit_report` (exact keys, profile, pins, candidate, cut, target, ceiling, split) | OK; `tune`, `leak`, `leak_source` are display passthrough (Noticed) |
| 12 | `judge_pilot._load_units` | **defect QJ-1, fixed**, plus the parsed-unit-without-text rule found by the audit |
| 13 | `judge_pilot` `identity.json` (full dict equality) | OK |
| 14 | `judge_pilot` dataset table (columns, test split, unique ids, `_checked_row`) | OK |
| 15 | `vlm_pipeline._load_partial` (identity equality, digest, data file, links) | OK: extra identities in a partial are ignored and rewritten from the group |
| 16 | `vlm_pipeline.collect` shard state (identity equality incl. `stem`, `output_sha256`) | OK: the stem binds the split |
| 17 | `vlm_pipeline.read_vectors` (column names) | OK: the digest in the state binds the content |
| 18 | `vlm_pipeline.read_dataset` | OK |
| 19 | `vlm_pipeline.swap_vlm_profile` score-table read (plain `pq.read_table`, no provenance) | OK, not fixed: a tune table there has disjoint identities, so every item is counted unscored and visible in the report; no wrong figure can result (Noticed) |

19 readers audited; 4 defects (AF-1, AF-2, QJ-1, plus the report-to-dataset binding); 15 OK.

## Completion report

Behaviour: C4-g, QJ-1, AF-1, AF-2 are code fixes; C4-h, C4-i, AF-3, AF-4 are test gaps. Everything is a refusal of invalid state or a message; no score, shard, table or provenance byte changes for valid inputs. One user-visible change beyond refusing: `evaluate` now reads `paths.dataset_table` (a path every other stage already requires; the unit test profile needed it added).

### Changed files

`experiments/aesthetic/`: `vlm_scorer.py`, `judge_pilot.py`, `score_cli.py`, `evaluate_cli.py`; tests `test_vlm_scorer.py`, `test_vlm_score_stage.py`, `test_score_split.py`, `test_flag_fit_cli.py`, `test_evaluate_cli.py`, `test_judge_pilot.py`; `docs/implementation-notes.md`; this file.

### New tests (finding, test name)

| Finding | Test |
|---|---|
| C4-g | `test_vlm_scorer.py::test_the_stop_message_names_the_rejected_keys_and_the_way_past_them_c4_g` (also: the remedy works, a long run lists `limit` keys and reports its length) |
| C4-i | `test_vlm_scorer.py::test_a_stop_and_a_rejection_run_in_one_call_commit_the_stop_but_not_the_run_c4_i` |
| C4-h | `test_vlm_score_stage.py::test_score_stage_stops_at_the_profile_rejection_limit_c4_h[3,5]` (also: nothing committed, rerun asks all 6) |
| AF-3 | `test_vlm_score_stage.py::test_tune_split_in_a_letter_mode_keeps_a_tune_partial_and_drops_it_on_commit_af_3` (real fit, `score_first_token`) |
| AF-1 | `test_score_split.py::test_a_state_of_the_other_split_copied_into_a_shard_directory_is_refused_af_1` (both directions; genuine key-less test shards reused byte-identical) |
| AF-2 | `test_flag_fit_cli.py::test_evaluate_refuses_a_table_that_is_not_the_test_split_af_2` (tune table, mixed, train row, changed human, duplicates, empty, stale dataset; a sampled subset passes); `test_scored_test_split_check_is_one_isolated_function`; `test_evaluate_cli.py` (dataset calls the rows tune: refused) |
| AF-4 | `test_flag_fit_cli.py::test_evaluate_counts_an_unscored_test_row_out_of_the_fit_from_tune_figures_af_4` |
| QJ-1 | `test_judge_pilot.py::test_journal_entry_with_inconsistent_evidence_is_refused_not_repaired_qj_1` (six bad units refused and left unrepaired; three legal units, a malformed one with and without text, resume) |

Invariant coverage: no answered call lost / unsent asked again / stop not committed (C4-h rerun, C4-i, AF-3 resume); test behaviour byte-identical (AF-1 asserts the key-less state is unchanged and reused); tune/test never mix (AF-1 both ways, AF-2); judge journal (QJ-1 refusals leave the file unrepaired, legal units resume without a second call).

### Commands and results

- Final run on final bytes, one command through the slot (free RAM 16.5 GB, free commit 26.5 GB before): `<venv python> -B tools/agent-workflow/test_slot.py -- <venv python> -m pytest -q -n 2 -p no:cacheprovider -rs --basetemp=.tmp/p3b4/bt-final experiments/aesthetic` -> **667 passed, 5 skipped, 1 warning in 95.10s**. Skips, all pre-existing and environmental: PM label files absent (1), symbolic links unavailable (2), PM upstream source absent (1), PM checkpoint absent (1).
- The six test files of the brief's list that import a changed module ran together first: 83 passed, 2 skipped (links); `test_score_cli.py` is in the final run.
- `ruff check experiments/aesthetic`: `All checks passed!`. `ruff format --check experiments/aesthetic`: `80 files already formatted` (seven changed files were reformatted by `ruff format` first). `mypy` on the ten changed files: `Success: no issues found in 10 source files`.
- Not needed, confirmed: no profile key was added, removed or renamed (the configs sweep, `tests/profile/test_config_key_effect.py` and the digest-pin suites are not affected); `evaluate` reads `paths.dataset_table`, an existing required key.

### Mutants (scratch copies of `experiments/aesthetic`, about 0.8 MB each, built by `.tmp/p3b4/make_mutants.py`, conftest sweep removed; 13 mutants, all killed by the intended test)

| Mutant | Killed by |
|---|---|
| m1 score stage passes `10**9` (review mutant C4-h) | `..._c4_h[3]` |
| m2 `StageStopped(stop.cause, vectors)` (review mutant C4-i) | `..._c4_i` |
| m3 tune partial named `test-*` | `..._af_3` |
| m3b `drop_partial` of the `test-*` name | `..._af_3` |
| m4 `predicted is not None` filter removed (review mutant AF-4) | `..._af_4` |
| m5 `split` equality removed (the pre-fix AF-1 line) | `..._af_1` |
| m6 membership check disabled (pre-fix AF-2) | `test_evaluate_profile_binds_scores_and_refuses_missing_provenance` |
| m6b human-score equality disabled | `..._af_2` |
| m7 checklist/`parse_failed` rule removed (pre-fix QJ-1) | `..._qj_1` |
| m8 `image_size is None` rule removed | `..._qj_1` |
| m9 message lists every key of the run | `..._c4_g` |
| m10 report-to-dataset binding disabled | `..._af_2` |
| m11 parsed-unit-without-text rule removed | `..._qj_1` |

That is above the 3-10 asked: m3/m3b and m6/m6b are the two halves of one change each. The C4-g message has no pre-fix mutant because the constructor signature changed: m9 stands for it, and the pre-fix code cannot pass the message assertions (it names no key and no remedy).

### Research evidence

| Question | Source | Finding | Class |
|---|---|---|---|
| What does the pilot writer record? | `qjudger_client.py:219-235` | `image_size` is always `(prepared.width, prepared.height)`; `checklist_json` is None iff the answer did not parse; `parse_failed` is `parsed is None`; `text` is None only when `parsed` is None | source-verified |
| Can a legal unit have `score` None with `parse_failed` false? | `qjudger.py:90-92` (`reduce_checklist` returns None for an empty checklist), `qjudger_client.py:228` | yes (an empty checklist `{}` still has `checklist_json` `"{}"`), so a null score alone is not refused | source-verified |
| Where does the score stage choose the shard state and partial names? | `score_cli.py:217-241`, `:318-328`, `:406-407` (current bytes) | `split` is added to the identity only for tune; the partial is `work_dir/{split}-{shard}.parquet`; `drop_partial` after the state commit | source-verified |
| Who calls `evaluate_profile`, so who needs a dataset table? | grep: `__main__.py:94-97`, `test_evaluate_cli.py`, `test_config_stage_effect_io.py:41` | the CLI profile always has `paths.dataset_table`; the unit test needed it added; the stage-effect test builds a real world | source-verified |
| What do rejection runs look like to the caller? | `vlm_scorer.py:126-186` (current bytes) | `_rejected_runs` returned the class and length only; now it returns the first run's keys | source-verified |
| Does `build_evidence` check row values (so reader 7 needs no more)? | `evidence.py:36-45` | identities unique and present, human and group required | source-verified |
| Test harness behaviour for the letter-mode tune test | `test_vlm_score_stage.py:25-51`, `test_vlm_resume.py:58-97` | `FlakyClient(stop_after, bad)` gives budget stops and sent 400s; `score_world` runs the real fit | source-verified |

### Configuration audit

No operational value was added or changed. Rows for the values this change touches:

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Rejection-run limit (stop message, score-stage pass-through) | `vlm.rejection_stop_after` | positive integer, required (`profile.py` `_VLM_KEYS`; `ask_vectors` and `score_vlm` refuse below 1) | `profile.example.json`, 5 | override: `test_score_stage_stops_at_the_profile_rejection_limit_c4_h[3,5]` (limits 3 and 5 through `score_profile`) and the message test (limits 3, 5, 6); refusal: existing `test_one_rejection_run_limit_of_one_stops_at_the_first_rejection` and the `_BAD` profile case | configurable |
| Split of a score run | `score --split {test,tune}` (CLI), `SPLITS` | `score_profile` refuses anything else | n/a (CLI argument, default `test`) | AF-1 test runs both; existing `test_score_refuses_train_and_unknown_splits` | `SPLITS` is protocol-bound (decision 342) |
| Dataset table read by `evaluate` | `paths.dataset_table` | existing path validation; link and missing refused in `evaluate_profile`; columns checked | `profile.example.json` | override: the AF-2 tests use another dataset content and path; refusal: tune-labelled dataset, changed dataset digest | configurable |
| Judge journal evidence fields | none (decision 345 record layout) | `_UNIT_KEYS`/`_EVIDENCE_KEYS`, cross-field rules in `_load_units` | n/a | QJ-1 test (refusals and legal units) | protocol-bound (journal layout) |
| Message key preview length | reuses `vlm.rejection_stop_after` | n/a | n/a | message test with limits 3 and 5 | configurable (no new literal) |

Retained literals in the changed lines: the `"split"` key name and `"test"`/`"tune"` values (`protocol-bound`), the dataset column set (`protocol-bound`, same set as every other reader), the message wording (`test-only` free text, not a decision input). No hidden default, no unclassified literal, no `defect`.

### Pre-mortem of the new code

- `assert_scores_in_test_split` compares `human` with `!=`: a NaN human would refuse (it is refused by `build_evidence` anyway). A table missing some test rows still passes (subset): a gap that existed before and that the VLM sample needs; candidates 1-3 and 5 could be tightened to equality later.
- `evaluate` reads the dataset twice (digest and table) and again at the end; one cheap hash per run, and it closes the read-while-written window like the table and profile already do.
- The stale-report refusal is new for users who changed the dataset table after `fit-flag`: the message says to run `fit-flag` again. Valid flows are unchanged.
- QJ-1 also refuses at resume only: a client double that returns `image_size=None` writes a unit that a later resume refuses. The real client always sets the size; a double that omits it needs the same fields as the repository's own double.
- `RejectionRunStopped` signature changed `(error_class, count, limit, answered)` to `(error_class, limit, run, answered)`; the only constructors are the two in `vlm_scorer.py` (grep) and no test built one directly.
- The rejected keys are dataset identities and appear in an exception message and in a run log: they are the user's own identity strings, no secret.
- A resume loop is not affected: no write path changed, only refusals on read.

### Noticed, not done

- Reader 3: `score_cli` end-of-run state counters (`elapsed_seconds`, `peak_vram_bytes`) are not range-checked at read (reporting only; `build_evidence` checks them when evaluated).
- Reader 11: `read_flag_fit_report` does not type-check the display passthrough fields `tune`, `leak`, `leak_source`.
- Reader 19: `swap_vlm_profile` reads the score table without provenance (harmless, see the table).
- `evaluate` accepts a test table that covers fewer rows than the split for candidates 1-3 and 5 (pre-existing).

## Handoff

- **Current status:** all eight findings fixed with regression tests and killed mutants; `experiments/aesthetic` green (667 passed, 5 environmental skips); ruff, format and mypy clean. Nothing committed. Not run: no real-table, model, GPU, network or paid run (by scope); the configs sweep and digest-pin suites (no profile key changed). Scratch under `.tmp/p3b4/` is removed except this file.
- **What was already done:** reader audit of 19 readers with a verdict each; the two extra instances (report-to-dataset binding, parsed unit without text) fixed with tests and mutants; notes entry in `docs/implementation-notes.md`.
- **What the next agent must do:** the Opus review of decision 347 (probe: a tune table over `paths.score_table`, a tune state in the test directory, a hand-edited journal unit, a dead backend with a 5-item run); the PM decides whether the `evaluate` subset rule should become equality for candidates other than 4, and records the PM decisions pending user review (subset rule, stale-report refusal).
- **What must not be repeated:** do not add a display cap constant to the stop message (it reuses the profile limit); do not make `evaluate` demand equality with the whole test split (candidate 4 scores a seeded sample); do not repair a malformed journal unit or shard state, refuse it.
