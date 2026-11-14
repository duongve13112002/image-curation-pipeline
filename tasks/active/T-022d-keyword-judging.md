# T-022d: agent keyword-visibility labels for the router keyword head

- User decision 182 (2026-11-14): keyword-visibility negatives for the router keyword head come from agent judging (Claude/Codex agents), stored as agent labels apart from gold (like T-022c), joined explicitly by the router fit; decision 81 stays for gold.
- Background: `tasks/active/T-022-fit-mode.md` ("T-022b phase 2, composites S3 and router refit"; the section "T-022b keyword-head label, scout" is **not in this worktree's copy**, so this Step 0 rests on the brief's summary and the source) and `tasks/active/T-022a-teacher-run.md` (T-022c Step 0 and build).
- Brief header: Kind code; R-IDs R-006, R-007, R-004, R-034, R-001, R-013; role dev; difficulty and model: not assigned (PM). Status: **Step 0 written, nothing edited, waiting for PM approval.** Every answer below is "PM decision pending user review" until the PM replies.

## Step 0 (2026-11-14, read only; no GPU, network, provider call, Git write, nothing under `.secrets/`)

### 0. Findings from the source that change the brief

- **F1: there are 114 images, not about 300.** Scratch count (`.tmp/t022d/count.py`, read only, `dataset/real_dataset`): 9 multi-keyword folders hold 114 images (2 to 4 keywords each); 114 × keywords = **318 image-keyword pairs**. So "about 300" fits the pairs, not the images. Judging every image is the whole population, so no sampling is needed; the caps below stay as profile values (null = all). Ranked question Q1.
- **F2: the S3 scores already exist.** `keyword_scores` holds every keyword of an image's own concepts plus the multi-keyword top-K concepts (`concepts/compute.py:360-369`). Own-folder keyword rows therefore exist for all 318 pairs; **no S3 recompute, no GPU**. Judging needs only the stored images (as the silver sheets do).
- **F3: the mismatch is as the scout said.** Training rows: own-folder keywords (labelled present by gold, `pairs.py:56-59`) and other concepts' keywords (negatives by `label_keyword`, same function); every row gets `own=True` (`pairs.py:236`). S6 scores only the verified concept's keywords, `own=True` (`router/run.py:594-614`, `611`). `is_own` is a profile-listed name (`router/settings.py:21`, `fit/cal_settings.py:100`, `profile/model.py:42`): the feature set is a profile value, no code constant.
- **F4: T-022c's runner is already generic enough.** `review/run.py` `_Runner` has the kind hooks (`_tag`, `_answered_tags`, `_complete`, `_prompt`, `_judge`, `batch_file`, `dispatch_dir`; `silver_judge.py:193-262`), so a keyword sheet is a third subclass, not a change to S8 or to the silver path. The silver batch row (`silver_review.py:44-57`, `disagreements` = field plus two teacher answers) does **not** fit a keyword question, so the sheet, answer and tables are new.
- **F5: the example profile has no Codex provider** (`configs/curation.example.yaml:569-590` has `claude_example`, `agy_example`). The runner is command generic, but a Codex command that reads an image file and returns the answer is **unverified** (assumption; needs a one-sheet smoke).
- **F6: the join must not leak into S7.** `pairs.py:328` (`vlm_rows` uses `label_keyword`) feeds the VLM calibration; the agent labels are joined only inside `router_pairs`.

### 1. Design end to end

**Selection.** New function in `ground_truth/` (`keyword_review.py`): candidates = gold images (`gold_exact`, user annotator, decoded) whose folder has more than one keyword, from the answer-key rows and S3 `concepts` of the scenarios named (the folder to keywords map is the `concepts` table). Seeded hash order exactly as `silver.py:302-326` (`sha256(seed|source|path)`, the seed is `ground_truth.seed`, `silver.py:151-153`, no new seed key). Caps applied **per split** (dev and test sampled apart, so a cap never starves one) and per folder: `ground_truth.keyword_judging.max_images_per_split` and `.max_images_per_folder`, both null = all. A sampled image is asked for **all** its folder's keywords, so every keyword position is covered by construction and no per-position quota exists. The expected run takes all 114 images.

**Sheet.** `review/<run>/keyword-<n>.parquet` + `keyword-<n>.<png|jpg>` (reuses `contact_sheet`, `numbered`, `review_prefix`, `review.batch_size`, `review.contact_sheet.*`). Row: `batch_id, sheet_index, source_id, relative_path, split, folder, keywords[] (verbatim, in index order), exclude_agents[], keyword_run_id, sheet_file`. `exclude_agents` is empty (the keyword labels are agent-only, no teacher), kept for the shared runner check.

**Answer contract** `keyword_visibility_answer.v0`: `{"batch_id", "judgments": [{"sheet_index", "answers": [{"keyword_index", "value": "visible"|"not_visible"|"unsure", "evidence"}]}]}`. The validator (as `judgment_rows`, `silver_judge.py:117`) requires exactly the sheet numbers and, per number, exactly each `keyword_index` once; keywords go to the agent verbatim, any language, as data and never as instructions. Prompt `prompts/keyword_visibility_v0.md`: "visible" = the thumbnail shows the object or attribute the keyword names; "not_visible" = it does not; "unsure" = too small, unclear or an abstract keyword the thumbnail cannot show; a wrong value is worse than "unsure". No keyword lists or per-language rules (rule 16).

**Judges.** Through the existing runner. **Recommend two judges, Claude Sonnet 5.5 `medium` (live-proven in T-022c) and Codex (provider command verified by a one-sheet smoke first), a label only when both answer the same, `unsure` or a disagreement excluded and counted.** Cost is tiny (sec. 4), so the T-022c "one now, one later" saving does not apply; a second family also guards the subjectivity of "visible" on 256 px thumbnails. New value `review.keyword_judge.min_judges` (default recommended 2) makes a run with fewer answering judges `not_judged` instead of quietly using one. If the Codex smoke fails, the PM chooses `min_judges: 1` with Claude only, recorded.

**Label table** (mirrors T-022c; own contracts): `keyword_judgment.v0` (verdict file `keyword-verdicts-<n>-<agent key>.parquet`), `keyword_agent_label.v0` (`source_id, relative_path, split, keyword_index, keyword, value visible|not_visible, run_id, batch_id, sheet_index, sheet_file, judges[{agent, model, effort, prompt_id, prompt_hash}], schema_id`), `keyword_agent_excluded.v0` (`reason` unsure | judges_disagree | not_judged, `answers[]`). Committed shard stage `keyword_judge`, resume by the digest of the verdict files; `read_keyword_labels` refuses a run never imported; gold untouched. New CLI verbs beside `silver-judge`: `keyword-export`, `keyword-judge [--plan-only]`, `keyword-import`.

**Router fit join.** `python -m curation.fit ... --keyword-labels <run>` (default: never, as `--silver-agent-labels`); the judges and import digest enter the experiment digest and the evidence page. In `router_pairs` (`pairs.py:214-251`), with the join on:
- **own-concept rows of a judged image:** label = the agent's (`visible` True, `not_visible` False); an excluded keyword is dropped and counted; the agent label wins over gold's `label_keyword`.
- **own-concept rows of a multi-keyword folder image that was not judged:** dropped and counted (their gold label is the decision-81 "all visible", the very assumption the judging replaces; keeping them would re-inject the bias).
- **own-concept rows of a single-keyword folder:** keep gold (folder = keyword, no ambiguity).
- **cross-concept rows (a keyword of another concept):** **recommend keep as construction negatives** (profile `fit.keyword_labels.cross_concept_rows: keep|drop`), with `is_own` set honestly (below). Reason: production does meet an image in the wrong folder (a partial-band image whose folder concept is wrong), and cross rows are the only negatives for single-keyword folders; dropping them leaves only the few agent "not visible" rows, likely under `ground_truth.min_items_per_class` 30 per class and split, so the head would be refused for lack of data. The evidence reports ECE and counts **separately for own-agent rows and cross rows**, so a pass carried by cross rows is visible. The bound `fit.calibration.ece_max` 0.05 stays.
- A cross row whose keyword text equals a judged own keyword of the same content is dropped (counted), never given two labels.

**`is_own`: recommend set honestly in training** (`own = ordinal == the image's own folder ordinal`, `pairs.py:236`), S6 stays `own=True`: it then asks the model P(visible | own-folder keyword), which is exactly S6's population, and the cross rows teach rank and z effects without shifting the own-row base rate. Cost: with `drop` or no cross rows the feature is constant, so the profile removes it (`router.calibrator.keyword_features: [rank_fraction, z]`, a profile edit, no code). Both settings go through the same profile key; no constant.

**R-007.** The head's scorer is the SigLIP embedding model (S3); the judges are Claude and Codex, so no family rule bars them. The existing guard is still applied (`agent_for_scorer`, `silver_agent_labels.py:332`, with the scorer = the S3 embedding model id and `ground_truth.silver.families`), so a profile that maps a judge to the scorer's family is refused. The keyword labels are never read by the S7 fits (F6; a test asserts it), because the S7 verifier may be a cloud Claude. Gold stays gold; AI labels are silver-class and the evidence says the **test ECE then measures agreement with the agents, not with ground truth** on own-agent rows.

### 2. What changes in code and contracts

- **New:** `ground_truth/keyword_review.py` (select, export), `keyword_judge.py` (`_KeywordRunner(_Runner)`, `keyword_judgment_rows`, plan, run), `keyword_agent_labels.py` (import, read, family guard), `keyword_judge_cli.py` + `__main__.py` verbs; `prompts/keyword_visibility_v0.md`; schemas `keyword_visibility_answer.v0`, `keyword_judgment.v0`, `keyword_agent_label.v0`, `keyword_agent_excluded.v0`; docs `G-ground-truth.md`, `execution.md`, `contracts/README.md`, `prompts/README.md`, `implementation-notes.md`; profile model, rules, reads, examples, regenerated `profile.v0.schema.json`.
- **Changed:** `fit/pairs.py` (`router_pairs` takes the labels, own/cross split, honest `own`, counts), `fit/cal_inputs.py` + `fit/run.py` + `fit/__main__.py` (read and join, digest), `fit/router.py` (`CONSTRUCTION_NOTE`, line 49, and the own/cross breakdown in the report), `fit/evidence.py` (judges, import digest, counts).
- **Reused unchanged:** the runner process, budget, ownership, retry and recovery code, `contact_sheet`, providers, `work_dir`, `max_capture_bytes`, `kill_wait_s`.
- **Not changed:** `router/run.py` (S6 keeps `own=True`), S7 fits, gold and `labels_gt`, `label_keyword`.

### 3. Configuration impact (every new value: validated, example, override test, refusal test; none a constant)

| Value | Path | Validation | Example |
|---|---|---|---|
| images per split | `ground_truth.keyword_judging.max_images_per_split` | null or integer ≥ 1 | null |
| images per folder | `ground_truth.keyword_judging.max_images_per_folder` | null or integer ≥ 1 | null |
| prompt id | `review.keyword_judge.prompt_id` | file-name stem, file must exist | `keyword_visibility_v0` |
| judges required | `review.keyword_judge.min_judges` | integer ≥ 1, not above the providers' count | 2 (main example: `design_required`; dev: 2) |
| cross-concept rows | `fit.keyword_labels.cross_concept_rows` | `keep` or `drop` | `keep` |
| seed | reuse `ground_truth.seed` | existing | existing |
| judge, model, effort, command, timeout, concurrency, retries, call budget | reuse `review.agents.providers.*` (scratch profile; `call_budget` from `usage_snapshot.py`, never in `configs/`) | existing | existing |
| keyword feature set | reuse `router.calibrator.keyword_features` | existing | `[rank_fraction, z, is_own]` or without `is_own` |
| the fit's use of the labels | CLI flag `--keyword-labels <run>` | run must be imported | default off |

Literals, classified: `unsure`, `visible`, `not_visible`, reason codes, file-name patterns, stage name, agent-key length (protocol-bound); the answer schema file (artifact-bound); the "unjudged own multi-keyword rows are dropped" rule (protocol-bound, justified above, counted in the report). Tests: key-effect (`test_config_key_effect.py`), configs sweep, digest pins (schema regenerated, `python -m curation.profile.export --dir contracts/schemas --check`). Hypothesis (derandomized `ci`) for the answer validator and the resolution function. Mutants: about 8 on changed lines.

### 4. The run after the build (estimates, not measurements)

- **Calls:** images 114, sheets = ceil(114 / `review.batch_size`) (dev value to be read from the dev profile; at 16 images per sheet: 8). Per judge 8 calls, at most 16 with `retries: 1`; two judges at most 32 calls; 318 keyword answers per judge.
- **Quota:** Claude Sonnet 5.5 `medium` and Codex: a few dozen subscription calls against the whole remaining quota (decision 181); `usage_snapshot.py` is read before the run.
- **Wall time:** a few minutes per call with concurrency from the profile, so roughly 10 to 30 minutes in all; unmeasured.
- **Then:** import, then the router refit on the committed S3 and gold tables (CPU, no GPU, no S3 recompute); the evidence report lists own-agent and cross ECE separately. Steps: `run_approval_gate.py check`, one-sheet smoke per judge, remaining sheets, import, refit, stop every CLI child by recorded PID, remove `work_dir`.

### 5. Questions (ranked; each with my recommendation)

1. **Population.** Only 114 images (318 pairs) exist in multi-keyword folders. Judge all of them, no sampling (caps stay null)? *Recommend yes;* nothing more to draw.
2. **Judges.** Two judges (Claude Sonnet 5.5 `medium` plus Codex), agreement required (`min_judges 2`), Codex only after a one-sheet provider smoke; if it fails, Claude alone with `min_judges: 1`, recorded? *Recommend yes;* 32 calls at most.
3. **Cross-concept rows and `is_own`.** Keep cross rows as construction negatives with `is_own` set honestly in training, ECE reported separately for own-agent and cross rows (fallback: `drop` and remove `is_own` from the profile if the own-row evidence suffices)? *Recommend keep plus honest `is_own`.*
4. **What the test ECE means.** The own-agent test rows are silver-class (agreement with agents): accept `ece_max` 0.05 on the whole test split with the breakdown shown, no separate bound? *Recommend yes;* the bound stays as decided.
5. **New code route.** Own keyword sheet, answer, tables and verbs (a third runner subclass) rather than forcing keywords into the silver `disagreements` shape? *Recommend yes;* the silver path stays untouched.

### 6. Unknowns and pre-mortem

- **Too few negatives.** If gold is honest most keywords are "visible"; own `not_visible` rows may be few (even 0). Mitigation: cross rows stay (Q3); the report names the own-negative count; a head still refused is reported `not_run` with the count, never loosened.
- **Test split is small.** The test split is by keyword-sharing groups; its multi-keyword folders may be 2 to 3, so own-agent test rows are about tens, wide intervals. Mitigation: the separate breakdown; no claim beyond it.
- **Thumbnail limits.** 256 px sheets and abstract keywords give many `unsure` (excluded, counted); two judges plus agreement shrink noise but also yield, so the result can be small. A wrong "not_visible" from both judges is possible (agent error, not gold truth): the evidence states the labels are agent opinion.
- **Mixed populations return** if `is_own` and cross rows are mishandled: a test checks the own flag of every row and that S6's feature order is unchanged.
- **Contamination:** the join is on only with the flag; a test shows S7 fits and `label_keyword` unchanged; the family guard refuses a judge mapped to the scorer's family.
- **Idempotence and resume:** the import digest binds files; a changed prompt or provider changes the experiment digest (no stale fit); the keyword text is data in the prompt (injection treated as data, answers checked by index).
- **Codex route unverified** (F5); a smoke gate before any real run.
- **Env hazard:** another agent may write into the checkout's `data/` during tests (`tests/checkout_guard.py` noise recorded in T-022c); not caused by this change.

## BUILD PROGRESS (read this first after a compaction; written at the context nudge)

PM answers to Step 0: all five approved as recommended (decisions 135, 182; "PM decision pending user review"). Scout section read from `<project root>/.tmp/worktrees/trun/tasks/active/T-022-fit-mode.md`. Worktree `.tmp/worktrees/t022d`; ALWAYS use the full worktree path in Edit/Write (one slip edited the canonical checkout's `configs/curation.example.yaml`; it was reverted and `git status` there was clean). Shell writes outside `.tmp/` are blocked: use Edit/Write; run tests via `test_slot.py` in PowerShell with literal paths (`$env:TEMP`, `PYTHONPATH=<worktree>/src`).

**Written (src):** `review/agent_settings.py` (`keyword=True`, `KEYWORD_ANSWER_SCHEMA`); `ground_truth/keyword_review.py` (settings, selection, export), `keyword_judge.py` (`_KeywordRunner`, rows, plan, run, `min_judges_of`), `keyword_agent_labels.py` (import, `resolve`, read, family guard), `keyword_judge_cli.py` + 3 verbs in `__main__.py`; `profile/model.py` (`review.keyword_judge.{prompt_id,min_judges}`, `ground_truth.keyword_judging.{max_images_per_split,max_images_per_folder}`, `fit.keyword_labels.cross_concept_rows`), `profile/reads.py` (stage `KJ`, mode `keyword-judge`); `fit/pairs.py` (`KeywordVerdicts`, `keyword_verdicts`, roles `keyword_own_agent|keyword_own_gold|keyword_cross`, honest `own` only with verdicts), `fit/cal_settings.py` (`keyword_cross_rows`), `fit/cal_inputs.py` (join, family guard, stray-source refusal, info), `fit/run.py` + `__main__.py` (`--keyword-labels RUN`, needs `--router`), `fit/router.py` (`by_role` breakdown + `KEYWORD_AGENT_NOTE`), `fit/evidence.py` (line). **Contracts/prompt/config:** `contracts/schemas/keyword_{visibility_answer,judgment,agent_label,agent_excluded}.v0.schema.json`, `profile.v0.schema.json` regenerated (`--check` exit 0), `prompts/keyword_visibility_v0.md`, `configs/curation.example.yaml` (keys + `codex_example` provider; flags verified with `codex exec --help` of codex-cli 0.169.0, no live call). Deviation from Step 0 section 3: `min_judges` example is 2 in the main example (not `design_required`): simpler, still a user value.
**Tests written and green:** `tests/review/keyword_double.py`, `tests/review/test_rvw_keyword_judge.py` (50), `tests/ground_truth/test_keyword_review.py` (17); `tests/profile` full run earlier: 1833 passed, 2 failed (provider order; fixed in `test_t013c_profile.py`, `test_t022c_profile.py`, not rerun yet).
**Next:** (1) `tests/fit/test_fit_keyword_labels.py` (keyword_verdicts, router_pairs with verdicts incl. honest `own`, `fit_router` by_role, CalSettings override/refusal, run_fit refusal, evidence line) and `cal_helpers.cal_values` gets `fit.keyword_labels`; (2) `tests/profile/test_t022d_profile.py` (keys, refusals, stage reads); (3) docs: `docs/execution.md`, `docs/stages/G-ground-truth.md`, `contracts/README.md`, `prompts/README.md`, `docs/implementation-notes.md`; (4) wide suites (`tests/fit tests/review tests/ground_truth tests/router tests/profile` + importers of changed modules), ruff check, ruff format --check, mypy, schema check; (5) about 8 mutants on a scratch copy; (6) Configuration audit rows, pre-mortem table with tests, four handoff labels, remove `.tmp/t022d` scratch except small reports.

**Progress at 360K nudge:** all code, contracts, prompt, docs (execution, contracts README, prompts README, G doc, S6 doc, implementation-notes) written; tests written and green: `tests/review/test_rvw_keyword_judge.py`, `tests/ground_truth/test_keyword_review.py` (+ `tests/ground_truth/conftest.py` adds the review helper paths), `tests/fit/test_fit_keyword_labels.py` (28, incl. the load path with doubles and the digest binding), `tests/profile/test_t022d_profile.py`; ruff check, ruff format --check, mypy src: clean (re-run at the end). Wide suite (`tests/fit review ground_truth router profile cli decision apply export`, -n 2) running in the background, output `C:\Users\ADMIN\AppData\Local\Temp\claude\9919bb1a05c78be6\0c1a0d14-2250-4b5c-93a4-fec2f0188bc9\tasks\bjxsp2qqb.output`. Mutants: `.tmp/t022d/mutants.py` first run on a src-only copy reported "0 of 12 killed" because pytest's `pythonpath` puts the worktree `src` first: INVALID. Redo on a copy of the whole tree (`.tmp/t022d/mutroot`: src, tests, prompts, contracts, configs, pyproject). **Next:** rerun mutants validly, read the wide suite, Configuration audit + pre-mortem table + handoff labels in this file, clean `.tmp/t022d` (keep `mutants.py` result text only), reply under 12 lines.

### Finish line

Step 0 approved by the PM, then: the built path runs on doubles with `tests/fit tests/review tests/ground_truth tests/router tests/profile` and the config suites green through `test_slot.py`, `ruff`, `ruff format --check`, `mypy` clean, schema check exit 0; a live run only after the PM's go and the `gpu-live-run`-free procedure above (no GPU).

## RESUME PROGRESS (turn 3, 2026-11-14)

Exists: all code, contracts, prompt, docs and tests above; checks and mutants below. Left at the start of this turn: read the wide suite, fix what it shows, final checks, audit, handoff. The wide suite found 3 defects of mine, fixed: `ground_truth/config.py` refused the new `ground_truth.keyword_judging` block (2 example-profile tests), and `test_fit_round1` generated an invalid enum value for `fit.keyword_labels.cross_concept_rows` (test now flips keep/drop).

## Configuration audit (row by row)

| Value | Validated by | Example profile | Override test | Refusal test | Class |
|---|---|---|---|---|---|
| `review.keyword_judge.prompt_id` | `profile/model.py` (str), prompt file must exist (`keyword_judge.py`) | `keyword_visibility_v0` | `test_rvw_keyword_judge.py` (prompt id changes the sheet/prompt digest) | missing prompt file refused (same file) | configurable |
| `review.keyword_judge.min_judges` | `min_judges_of` (1..number of providers) | `2` | `test_rvw_keyword_judge.py` (min 1 vs 2 resolve and stage hash) | 0, 3 of 2 providers, non-int refused | configurable |
| `ground_truth.keyword_judging.max_images_per_split` | `KeywordJudgingSettings` (null or int >= 1) | `null` (all) | `test_keyword_review.py` (cap 2 selects 2) | 0, -1, true, "x" refused | configurable |
| `ground_truth.keyword_judging.max_images_per_folder` | same | `null` | `test_keyword_review.py` (cap applied before split cap) | same | configurable |
| `fit.keyword_labels.cross_concept_rows` | `CalSettings` enum keep\|drop, read only for `router` | `keep` | `test_fit_keyword_labels.py` (drop removes cross rows), `test_fit_round1` (view hash changes) | other text / null refused | configurable |
| `ground_truth.seed` (reused) | existing validation | existing | `test_keyword_review.py` (another seed, another order) | existing | configurable |
| `--keyword-labels RUN` | `fit/run.py` (needs `--router`, run must exist, labels of an unfitted source refused) | n/a (CLI) | `test_fit_keyword_labels.py` (load path with doubles, digest binding) | no `--router`, stray source, missing run refused | configurable |
| `providers.codex_example` (command, model, effort, stdin) | existing provider validation (T-013c) | example entry, flags from `codex exec --help` 0.169.0 | `test_t022d_profile.py` | existing refusals | configurable; live route `not_run` |
| Retained literals: answer values `visible`/`not_visible`/`unsure`, file names, schema ids | n/a | n/a | schema tests | schema tests | protocol-bound |
| `is_own` 1.0/0.0 only with verdicts | n/a | n/a | `test_fit_keyword_labels.py` | n/a | protocol-bound (a fact of the join, not a choice) |

No hidden default, no unclassified literal, no `defect` row.

## Pre-mortem (new code), one test per risk

| Risk | Test |
|---|---|
| Too few own negatives: head still trained on cross negatives | role counts `by_role` in `fit_router`; `test_fit_keyword_labels.py` |
| Small test split makes ECE noisy | the breakdown and counts are reported per role; judged against 0.05 on the whole test split (PM answer 4) |
| Thumbnail limits: judges say `unsure` | `resolve` gives `unsure` and the pair is dropped and counted (`test_rvw_keyword_judge.py`) |
| Mixed populations, `is_own` wrong | M3 killed; honest-own tests |
| S7 contamination | labels read only by the router fit; S7 fits unaffected (test) |
| Family clash (judge model = scorer family) | M12 killed; family guard test |
| Idempotence and resume | rerun export/import tests; M9 (digest binds labels) killed |
| Wrong or stale source | M8, M11 killed |
| Barred agent counted | M7 killed |
| Incomplete answer accepted | M10 killed |
| Codex route unverified | `not_run`: smoke belongs to the live run; fallback `min_judges: 1` is the PM's call |
| Windows path length | two-judges test uses short roots |

## Checks (exact)

- `ruff check src tests`: `All checks passed!`; `ruff format --check src tests`: `523 files already formatted`; `mypy src`: `Success: no issues found in 269 source files`; `python -m curation.profile.export --dir contracts/schemas --check`: exit 0.
- New tests: 50 (review) + 17 (ground_truth) + 28 (fit) + 36 (profile) = 131, all green.
- Wide run 1 (`tests/fit review ground_truth router profile cli decision apply export`, -n 2): 3710 passed, 7 skipped, 15 failed. 3 were mine (fixed, rerun green with `test_fit_round1` and `test_gt_profile`: 91 passed in that run). 12 remain and are NOT caused by this task: `test_t020b_fitted_binding` (4), `test_fit_merge` (1), `test_fit_profile` (7) use the `configs` fixture, and the committed `configs/curation.dev.fitted.yaml` now carries `fitted.records` (commit 440f64a, T-022b real run), which these older tests do not expect (the errors name `filters.min_side.flag_below` 200 vs 256 and `concepts.health.min_coherence` 0.3 vs 1.0). Not run on the base commit (`git archive` is blocked for workers), so "pre-existing" is an inference from the error text. Noticed, not done.
- Wide run 2 (`tests/concepts dedup embedding_eval flags gpu_pass stages storage vlm`, -n 2): 2930 passed, 20 skipped, 1 error (`test_vlm_transport_error_statuses_are_returned_not_raised`, a transport fixture error under `-n 2`); alone: 24 passed.
- Mutants (full-tree scratch copy): 12 of 12 killed (M1 `<`→`<=`, M2 unsure off, M3 own always true, M4 judged-cross kept, M5 cross rule inverted, M6 folder cap off by one, M7 barred agent accepted, M8 stray source accepted, M9 digest ignores labels, M10 coverage unchecked, M11 split mismatch accepted, M12 family guard off). The first run (0 of 12) was invalid (pytest `pythonpath` used the worktree src) and was redone.

## not_run

Live Claude or Codex judge call and the Codex one-sheet smoke; any real fit, GPU or run on real data; the 12 failures above on the base commit; the effect of the labels on the keyword-head ECE (0.0736 vs 0.05) needs the live run.

## Noticed, not done

- 12 tests above broken by the dev fitted file's records (T-022b); needs a fix by their owner (use the `unfitted` fixture).
- `tests/vlm/test_vlm_transport.py` error appears once under `-n 2`.

## Handoff

- **Current status:** build done on doubles; checks clean; awaiting review and the PM's go for the live run.
- **What was already done:** step 0, code, contracts, prompt, example config, docs, 131 new tests, 12 mutants killed, wide suites run.
- **What the next agent must do:** review once; with the PM's go, run the Codex one-sheet smoke, then `keyword-export`, `keyword-judge`, `keyword-import`, then `fit --router --keyword-labels <run>`; report own-agent and cross ECE separately and the whole-split ECE against 0.05; if Codex fails the PM decides `min_judges: 1`.
- **What must not be repeated:** mutants on a src-only copy (pytest `pythonpath` hides it); editing the canonical checkout's config; treating own-agent ECE as accuracy (it measures agreement with the agents).

## Review round 1 fixes (2026-11-14; Codex high FAIL, four P2; Gemini PASS)

**Root cause (S31):** the first provenance design tied a judgment to its batch by structure (indexes, text, sheet, split, run) and treated the file bytes as the evidence, hashing them at import; nothing recorded what the judge actually said, which image bytes it saw, which family it belonged to, or whether two judges were independent. Each finding is one of those missing bindings.

**Pre-mortem of the fix, with the test per risk:** edited valid-looking files (`test_edited_verdict_files_that_still_look_valid_are_refused_at_the_second_import`); deleted seal (`..._without_its_seal_is_refused`); edited seal or another sheet's seal (`..._seal_that_was_edited_or_belongs_to_another_sheet...`); rows and seal consistent but the stored answer differs (`test_the_stored_answer_must_be_the_one_the_rows_came_from`); foreign answer with right batch id (`foreign_binding` case of the unusable-answer test); replaced image (`test_a_label_of_a_replaced_image_is_refused_not_joined_to_the_new_content`, export hash test); family recorded, mismatching profile family refused, selection by family (`test_every_judgment_and_label_records_the_family...`, `..._differs_from_the_profiles_is_refused_at_import`, `test_labels_can_be_selected_by_the_family_of_their_judges`); two agent names on one model, family-mapped models, family-contradicting judges (`test_two_agent_names_on_one_model...`, `test_the_import_counts_judges_by_family...`, `test_the_resolution_counts_one_value_per_family`, profile `test_two_judges_of_one_family_do_not_satisfy_min_judges_two_in_the_profile`). Risk left: the seal holds no secret (see implementation-notes).

**Changes:** new `ground_truth/judgment_seal.py`; `keyword_review.py` (`content_id` on the batch row); `keyword_judge.py` (`family`, `content_id` columns, `binding` in prompt and answer, seal written before the parquet, `keyword_families`, `min_judges_of` counts families, `questions_of`, `judge_identity`, `run_keyword_judge(..., families=)`); `keyword_agent_labels.py` (v2: `content_id`, judge `family` and `value`, answers with model and family, seal verification, family check, per-family resolution, `keyword_labels_of_families`, `import_keyword_judgments(..., families)`); `keyword_judge_cli.py`; `fit/pairs.py` (stale-content refusal); `profile/rules.py` (`keyword_judges_independent`, no new key); contracts (answer, judgment, label, excluded, profile schema regenerated, `--check` exit 0); `prompts/keyword_visibility_v0.md` (echo the binding); docs (G-ground-truth, contracts README, implementation-notes). Tests: `test_rvw_keyword_judge.py` (+12 tests), `test_fit_keyword_labels.py` (+1), `test_keyword_review.py` (+1 assertion), `test_t022d_profile.py` (+1 test, one rewritten), `keyword_double.py` (binding echo, `foreign_binding`). New keys: none (the family mapping is the existing `ground_truth.silver.families`), so no new override or refusal row beyond the rule's tests.

**Configuration audit delta:** `ground_truth.silver.families` is now read by the keyword judge (read rule unchanged: the whole profile is loaded; the key is validated by `keyword_families`); override test: families map changes the recorded family and the import count; refusal test: a family differing from the profile's, a non-mapping value. `review.keyword_judge.min_judges`: now bounded by the number of distinct families (profile rule and `min_judges_of`); tests above. Literals added: `SEAL_FORMAT`, `SEAL_SUFFIX` (protocol-bound), binding length 16 (protocol-bound, the schema pattern). No hidden default.

**Silver, same class:** `silver_agent_labels.import_silver_judgments` has the same structure-only check (read by inspection; no silver probe was run). Not fixed: sealing it would make the import refuse the silver judgments already produced for run `t022a-silver-dev-20261113-1` (no seals). Needs a PM decision: re-judge, or a one-time sealing step.

**Checks (exact):** `ruff check src tests`: `All checks passed!`; `ruff format --check src tests`: `526 files already formatted`; `mypy src` plus the five changed test files: `Success: no issues found in 275 source files`; `python -m curation.profile.export --dir contracts/schemas --check`: exit 0. `tests/review tests/ground_truth tests/fit tests/profile` (-n 2): 3134 passed, 6 skipped, 1 failed (`test_rvw_silver_judge::test_two_judges_that_agree_make_a_label_and_two_that_differ_exclude_the_field`: Windows 260-character path caused by my longer basetemp name; rerun alone with a short basetemp: 36 passed). The 12 `tests/fit` failures recorded in the build section (dev fitted file records, T-022b) did not appear in this run (`tests/fit` was included and passed); why they passed now is not investigated (a changed `configs/curation.dev.fitted.yaml` in HEAD 48aa250 is a guess, not verified). Importers outside these four dirs (`tests/cli decision apply export router concepts dedup flags gpu_pass stages storage vlm embedding_eval`) were NOT re-run this round: `not_run`; the changed modules are the keyword ones, `fit/pairs.py`, `profile/rules.py`, `ground_truth/config.py` (previous round).
**Mutants (full-tree scratch copy, 9 of 9 killed; pytest exit 2 is xdist's interrupted-by-`-x` code, confirmed by one manual run that failed the named test):** seal rows digest unchecked; missing seal accepted; answer binding unchecked; stored answer not compared with rows; stale content accepted at the fit join; recorded family unchecked; judges counted per agent not per family; `min_judges_of` ignores families; profile rule off.
**not_run:** live Claude or Codex judge call, Codex smoke, any real fit, GPU; the silver seal; the wider test dirs listed above.

**Handoff:**
- **Current status:** the four findings are fixed on doubles and tested; silver left open for a PM decision; no live call made.
- **What was already done:** the build, round 0 checks, and the fixes above with 9 killed mutants.
- **What the next agent must do:** review the delta once (seal, binding, content_id, family); run the wider test dirs; decide silver sealing with the PM; at the live run, judge with a new keyword run id (old judgments of an earlier run id have no seals or families and are refused) and run the Codex one-sheet smoke first.
- **What must not be repeated:** mutants on a src-only copy; long basetemp names under `.tmp` (Windows 260-character limit on the silver two-judge test); treating the seal as a secret-keyed signature.

## Review round 2 fixes (2026-11-14; Codex high re-review, two residual P2; counted fix round 2 of 3)

**Root cause (S31), confirmed by reading `judgment_seal.py:94`, `keyword_judge.py:259`, `keyword_agent_labels.py:262-324, 420-438`:** round 1 still bound two pieces of evidence by identity instead of content: the sheet by its storage KEY (`sheet_file`, in the binding, the seal and every row) with no hash of its bytes, and the judge's family by recomputing `family_of(model, current profile)` in the fit guard instead of reading the family persisted on the label; same cause, two places. Confirmed, no correction.

**Pre-mortem of the fix (test per risk):** sheet replaced after export and before judging (runner refuses, no child started); sheet replaced after judging (import refuses, also when judgments were already imported and the rerun would resume); batch rows that disagree on the sheet (refused); a batch exported before this round without the hash (refused, export again under a new run id); stored family `Claude` but the profile mapping omitted or changed (same-family refusal from the stored record; stored family missing or different from the profile's refused); scorer family from the current profile stays (the scorer has no stored record). Risk left: the hash lives in a parquet and a seal that carry no secret (same as round 1).

**Class sweep (checked, with the verdict):** export row `content_id` (hash of the bytes the sheet was drawn from; fine) · export idempotence keyed by (source, path) (by design; the fit join compares `content_id`, fine) · runner `_answered_tags` by file name (the import then verifies seal and sheet, fine) · import `_check_judgments` family vs the current profile (a consistency refusal, fine) · fit `keyword_verdicts` joins by (source, path) and compares `content_id` to S0 (content-bound, fine) · `cal_inputs` stray-source set (name-bound but only a refusal beside the content check, fine) · `info["keyword_labels"]` copies the stored run record (fine) · `keyword_labels_of_families` reads the stored families (fine). Fixed: runner sheet copy, export hash, binding, seal, import, resume digest, fit guard.

**Changes:** `judgment_seal.py` (`sheet_digest`; `binding_of`, `make_seal`, `check_seal` take `sheet_sha256`; seal body and expected fields carry it); `keyword_review.py` (`sheet_sha256` column on the batch row, hash computed from the sheet bytes written; `sheet_identity(rows)` refuses rows naming two sheets or no hash); `review/run.py` (`SheetChanged`, `SHEET_CHANGED`, overridable `_sheet_bytes`, a mismatch writes `done.outcome=sheet_changed` and starts no child); `keyword_judge.py` (binding and seal use the identity; `_sheet_bytes` verifies the hash); `keyword_agent_labels.py` (`_batches` re-hashes the stored sheet before anything else; seal check gets the hash; resume digest includes sheet identities; `keyword_for_scorer` uses the stored judge family, refuses a missing one and one differing from the profile's); docs (implementation-notes, G-ground-truth, contracts README). No new profile key, no new literal beyond `SHEET_CHANGED` (protocol-bound outcome code) and the `sheet_sha256` column (protocol-bound). The batch table has no JSON contract in `contracts/schemas` (checked: only judgment, label, excluded), so no schema change.

**Tests (12 new, all fail on 1cad8e7 with the five changed sources restored from `git show HEAD:`, all pass now):** export hash and seal carry it; sheet replaced before judging (runner refuses, one call only); replaced after judging and import / resumed import; replaced before first import; missing sheet; replaced sheet plus rewritten batch hash (seal binding stops it); batch without hash or rows naming two sheets (unit, import, runner); guard with the stored family and the mapping omitted (reproduction); missing stored family (3 forms); stored family differing from the profile (2 forms). One existing test updated (`labels_by` takes a stored family; the mapped-family case now stores the family it claims) and the `_batch_table` helper gets the new column.

**Mutants (scratch copy of the whole tree, 7 of 7 killed, unmutated copy 90 passed):** import skips the sheet check; runner copies unchecked; binding and seal ignore the sheet hash; guard recomputes family from the current mapping; missing stored family accepted; stored vs profile family unchecked; rows naming two sheets accepted.

**Configuration audit delta:** no new user value, key or default. `ground_truth.silver.families` is now also compared with the family stored on labels at fit time (override test: stored `Claude` + scorer mapped to `Claude` with the judge mapping omitted; refusal tests: stored family missing, stored family differing from the profile's). Literals added: `SHEET_CHANGED` outcome code and `sheet_sha256` column (protocol-bound). No `defect` row.

**Checks (exact):** `ruff check src tests`: `All checks passed!`; `ruff format --check src tests`: `526 files already formatted`; `mypy src` plus the changed tests: `Success: no issues found in 272 source files`; `python -m curation.profile.export --dir contracts/schemas --check`: exit 0 (no schema file changed). `tests/review tests/ground_truth tests/fit tests/profile` (-n 2, basetemp `.tmp/t022d-f2/w`): 3145 passed, 6 skipped, 2 failed, both in `tests/fit/test_fit_keyword_labels.py` (my fixture `_kw_labels` stored no judge family, which the stricter guard now refuses; fixture fixed and an assertion added); that file and `test_rvw_keyword_judge.py` rerun after the fix: 101 passed, then 29 passed after a format-only edit. The other three dirs were not re-run after that fixture edit (nothing else changed). `tests/profile` includes `test_config_key_effect.py`; `test_evidence_hash_scopes` and `test_json_depth` do not exist in this tree. Every test file importing a changed module is in those four dirs (Grep).

**not_run:** live Claude or Codex judge call, Codex smoke, any real fit or GPU; tests outside the four dirs (no importer of a changed module lives there); the silver seal (still the PM's decision, see round 1).

**Noticed, not done:** the silver judge binds its sheet by key the same way (`silver_agent_labels`, `silver_review`): same fix class, out of T-022d scope and already open as a PM decision; `keyword_for_scorer` checks only the labels, not the `excluded` answers (they only drop rows, never score a scorer; left as is).

**Handoff (round 2):**
- **Current status:** both residual P2 fixed on doubles with 12 new tests (fail on 1cad8e7, pass now), 7 of 7 mutants killed; no live call.
- **What was already done:** round 0 and round 1 work, plus the sheet-byte binding (export hash, runner check, binding, seal, import, resume digest) and the stored-family guard.
- **What the next agent must do:** review the delta once (seal, `sheet_identity`, `_sheet_bytes`, `keyword_for_scorer`); at the live run use a NEW keyword run id (batches exported before this round have no `sheet_sha256` and are refused), then the Codex one-sheet smoke; decide silver sealing with the PM.
- **What must not be repeated:** binding evidence by key or by the current profile; mutants on a src-only copy; long basetemp names under `.tmp`; treating the seal as a keyed signature.

## AUTO PROGRESS [t022d-dev] 2026-11-14T15:34:25+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (<project root>\.tmp\worktrees\t022d\.tmp\t022d\mutroot):
  - `## t022d`
  - `M ../../../configs/curation.example.yaml`
  - `M ../../../contracts/README.md`
  - `M ../../../contracts/schemas/profile.v0.schema.json`
  - `M ../../../docs/execution.md`
  - `M ../../../docs/implementation-notes.md`
  - `M ../../../docs/stages/G-ground-truth.md`
  - `M ../../../docs/stages/S6-router.md`
  - `M ../../../prompts/README.md`
  - `M ../../../src/curation/fit/__main__.py`
  - `M ../../../src/curation/fit/cal_inputs.py`
  - `M ../../../src/curation/fit/cal_settings.py`
  - `M ../../../src/curation/fit/evidence.py`
  - `M ../../../src/curation/fit/pairs.py`
  - `M ../../../src/curation/fit/router.py`
  - `... 24 more lines`
- last changed files: `<project root>\.tmp\worktrees\t022d\.tmp\t022d\mutants.py`; `<project root>\.tmp\worktrees\t022d\tasks\active\T-022d-keyword-judging.md`; `<project root>\.tmp\worktrees\t022d\tests\fit\test_fit_keyword_labels.py`; `<project root>\.tmp\worktrees\t022d\tests\review\test_rvw_keyword_judge.py`; `<project root>\.tmp\worktrees\t022d\src\curation\fit\router.py`; `<project root>\.tmp\worktrees\t022d\tests\ground_truth\test_keyword_review.py`; `<project root>\.tmp\worktrees\t022d\tests\ground_truth\conftest.py`; `<project root>\.tmp\worktrees\t022d\docs\implementation-notes.md`; `<project root>\.tmp\worktrees\t022d\docs\stages\G-ground-truth.md`; `<project root>\.tmp\worktrees\t022d\docs\stages\S6-router.md`
- last assistant text: Adding the integration tests for 'load_cal_inputs' (with doubles) and the digest binding.
