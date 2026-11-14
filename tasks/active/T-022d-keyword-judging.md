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

## Live run: smoke (2026-11-14; decision 186; run id `t022d-kw-smoke-20261114-1`; CPU, agent CLIs only, no GPU, no paid API)

Step 0: the brief's step list was the approved plan (decision 186); no code or `configs/` change, so no test run was needed.

- **Profile (scratch, PM decision pending user review):** `.tmp/worktrees/t022d/.tmp/t022d-live/keyword.yaml` extends `configs/curation.dev.smoke.yaml` (no tracked config edited, so no `tests/profile` run); `storage.data_root` = `.tmp/worktrees/t022d/data`; only `gold_baseline` built; `review.batch_size: 20`, grid 4x5, thumbnails 256 px (as the silver sheets); providers: `claude_example` model `claude-sonnet-5-5` effort `medium` budget 1, `codex_example` model `gpt-6.1-sol` effort `medium` budget 1, `agy_example` budget 0; `min_judges: 2` (example value). Project root = the canonical root (the gold set exists only there), `PYTHONPATH` = this worktree's `src` (asserted: import origin is the worktree).
- **Gate (quoted):** `run_approval_gate.py check --run t022d-kw-smoke-20261114-1 --profile ...keyword.yaml` printed `REFUSED: no approval manifest t022d-kw-smoke-20261114-1.json: record it after the user approved the profile`. No manifest was forged; same as T-022a/T-022c (decision 172: no runtime loader is bound to the gate); decision 186 is the user's approval of this judging.
- **Export:** `ground_truth build` rebuilt `sc-d0bc086ce2646b01` (1374 rows, CPU); `keyword-export`: 114 images (dev 102, test 12) of 936 gold images, **318 image-keyword pairs**, **6 sheets** (20, 20, 20, 20, 20, 14 images; 72, 56, 52, 56, 46, 36 questions), no cap. **Expected full run: 6 sheets x 2 judges = 12 CLI calls** (2 already spent in the smoke, 10 left; each budget must be raised from 1 to at least 6; `agy_example` stays eligible with budget 0, so the runner will keep reporting `budget_spent` and exit 3 even when both judges finished: set it aside in the full-run profile).
- **Smoke result: the two calls ran in parallel and landed on DIFFERENT sheets** (the runner gives each provider the first sheet it can take and the budget stops at one call): Claude judged sheet 1, Codex judged sheet 2. Both calls `answered`, exit code 0, parsed, sealed. The "exactly one sheet by both judges" condition is therefore NOT met: no sheet has two judges, so no agreement can be read. Closing it needs one more call (Codex on sheet 1 or Claude on sheet 2): not made (budget of the brief: one call each).

| | Claude (sheet 1) | Codex (sheet 2) |
|---|---|---|
| Command (resolved from the provider entry, `{...}` filled by the runner; prompt on stdin) | `claude -p --model claude-sonnet-5-5 --effort medium --tools Read --permission-mode dontAsk --add-dir <job folder> --output-format json`; answer key `result` | `codex exec --image <job>/sheet.png --model gpt-6.1-sol -c model_reasoning_effort="medium" --sandbox read-only --skip-git-repo-check --ephemeral`; stdout is the answer |
| Exit code, wall time | 0, 25.9 s | 0, 46.1 s |
| Raw answer + seal | `data/review/t022d-kw-smoke-20261114-1/keyword-verdicts-1-c6cd3e2a26617f8f.seal.json` (field `answer`; rows in the `.parquet` beside it) | `.../keyword-verdicts-2-92ff6452f92b27ab.seal.json` / `.parquet` |
| Parsed | yes, schema-valid, binding echoed, covers all 20 images and 72 keywords; evidence text on all 72 rows | yes, schema-valid, binding echoed, 20 images, 56 keywords; evidence on 25 of 56 rows |
| Values | visible 61, unsure 10, not_visible 1 | visible 42, unsure 14, not_visible 0 |
| Recorded PID | 24160 (gone, `tree_stopped` false, `gone` true; not running now) | 30868 (same) |

The runner's sheet-hash check (round 2) passed on both real calls (a mismatch would have written `sheet_changed`). Codex read the image through `--image` and answered in the schema; no workaround was needed.

**My read of 3 pairs per judge (sheet images opened):**
- Claude: sheet 1 #1 "Nón quai thao" visible: **meets target** (a woman holds a large flat woven hat, cross-collar teal robe). Sheet 1 #5 "Khăn vành dây" visible: **meets target** (blue round cap with a chin strap on the woman). Sheet 1 #17: three garment keywords `unsure`, "Khăn xếp" `not_visible`: **partial** (the couple wears ornate yellow robes and yellow round caps; `unsure` for the garments is honest at thumbnail size and "Khăn xếp" not visible fits the yellow caps, but I cannot verify the garment names at 256 px). Also sheet 1 #18 (all four `unsure`, tiny figures in a boat) is the right answer.
- Codex: sheet 2 #11 "Tình quân dân" visible: **meets target** (soldiers and civilians clearing a wooden house). Sheet 2 #1 "Khăn vành dây" visible: **meets target** (round red hat on the woman, plausible; low resolution). Sheet 2 #9 border-guard uniform keyword `unsure` (and "Tình quân dân" `unsure`): **misses** (green camouflage uniforms and a local woman are clearly visible; `unsure` is the safe direction, it loses a label and does not make a wrong one). Pattern: Codex answered `unsure` for the long uniform keyword on all 12 images of that folder.
- Both judges give almost no `not_visible`: the sheets are gold folders where every keyword is expected to appear, so the negatives the router head needs will be rare; the smoke says nothing about how many the full run will find.

- **Step 4 (partial import): skipped.** `import_keyword_judgments` commits one final shard for the whole run and has no smoke or partial mode; with one judge per sheet and `min_judges` 2 every keyword would be `not_judged` anyway. Seals were therefore not verified by the import (not run).
- **Lifecycle:** both recorded PIDs are gone; the job folder `.tmp/t022d-live/jobs/` holds no job; nothing runs. No `.secrets/` access, no Git write, no GPU.
- **Kept:** `data/` of the worktree (scenario, run `t022d-kw-smoke-20261114-1` with 6 sheets and 2 verdict files) so the full run continues the same run id; `.tmp/t022d-live/{keyword.yaml,readback.py,judge.out}`.
- **not_run:** the other 5 sheets for either judge, the second judge on a shared sheet, the import, any fit.

**Current status:** smoke done and stopped; both judges answered a real sheet in the schema, on different sheets.
**What was already done:** profile, gate quote, build, export (6 sheets, 318 pairs), one call per judge, read-back, my 3-pair read per judge.
**What the next agent must do:** PM decides (a) one extra call (Codex on sheet 1) to give a shared sheet, or accept the per-judge evidence; (b) the full run: budgets at least 6 each, `agy_example` out of the profile, then `keyword-judge`, `keyword-import`, `fit --router --keyword-labels`; (c) whether Codex's `unsure` on the long uniform keyword needs a prompt change before 5 more sheets.
**What must not be repeated:** do not re-export (a new export under this run id adds nothing; a new run id loses the two answered sheets); do not treat `answered []` in the judge summary as failure (the runner counts a sheet answered only when every eligible provider, `agy_example` included, answered it).

## Live run: full (2026-11-14; decision 194; same run id `t022d-kw-smoke-20261114-1`; CPU, agent CLIs only, no GPU, no paid API)

PM decisions applied (pending user review): no extra call, no prompt change mid-run, Codex's `unsure` pattern reported only.

- **Profile:** the same scratch file, only the budgets changed (both judges 6). sha256 of `.tmp/t022d-live/keyword.yaml` = `98b9cab808c83e2d9901e0939ae9dbb6f201040c51c61df770d044f2d740009e`. **Deviation:** `agy_example` could not be removed: the profile merge rule (`load.py`: maps merge by key, a child cannot delete a parent key) keeps it; it stays with `call_budget: 0` (no call, same effect; the runner still prints `not run {budget_spent}` and exits 3 because that provider never answers).
- **Gate (quoted again):** `REFUSED: no approval manifest t022d-kw-smoke-20261114-1.json: record it after the user approved the profile` (decision 172 precedent, decision 186 approval; no manifest forged).
- **Plan before the run:** 5 calls each, 1 on record of 6 budgeted.
- **Run:** 23:40:34 to 23:42:53 (139 s wall, two parallel streams), exit 3 (agy only), `calls {claude: 5, codex: 5}`, `failed {}`. All 12 calls (smoke 2 + 10 now) `answered`, returncode 0, `gone` true, no retry used:

| Sheet | Claude s, PID | Codex s, PID |
|---|---|---|
| 1 | 25.9, 24160 (smoke) | 32.9, 22548 |
| 2 | 25.5, 6276 | 46.1, 30868 (smoke) |
| 3 | 24.7, 36408 | 27.6, 33728 |
| 4 | 22.4, 33752 | 31.5, 29620 |
| 5 | 19.0, 32404 | 22.8, 34880 |
| 6 | 17.8, 21024 | 22.7, 25092 |

  Every call parsed (a verdict file and its seal exist). Read by `.tmp/t022d-live/report.py` from the record files.
- **Step 3:** every one of the 6 sheets holds 2 verdict files and 2 seals (one per judge).
- **Import (`keyword-import`, exit 0):** `636 judgment(s) in 12 file(s) of 6 batch(es), judges [claude_example, codex_example], min_judges 2; 260 agent label(s) {'visible': 260}, excluded {'unsure': 52, 'judges_disagree': 6}`. `not_judged` 0. The seals and sheet hashes passed the import's checks. Path: `.tmp/worktrees/t022d/data/shards/f6c8d8dc9b69e2dce2ae1e21ce930806/keyword_judge/01f92e8e18324962a7c56b47fc5fd615/` (`keyword_agent_labels.parquet`, `keyword_agent_excluded.parquet`, `keyword_agent_run.json`).
- **Per judge (318 questions each):** Claude visible 276, unsure 38, not_visible 4; Codex visible 295, unsure 19, not_visible 4. **Per pair:** both agree 265 (visible 260, unsure 5), differ 53 (unsure vs visible 45, not_visible vs visible 6, not_visible vs unsure 2), not_judged 0. Check: unsure-containing pairs 5 + 45 + 2 = 52 = the import's `unsure`; the 6 `judges_disagree` are exactly not_visible vs visible. Unsure by sheet (Claude / Codex): 1: 10/2, 2: 6/14, 3: 9/2, 4: 7/1, 5: 2/0, 6: 4/0. The Codex `unsure` pattern is therefore mostly sheet 2 (border-guard uniform keyword), as in the smoke; Claude's is spread over the garment keywords on small figures.
- **Key finding: the run produced 0 `not_visible` labels.** Neither judge's `not_visible` was ever shared (the 4 + 4 `not_visible` answers all met a `visible` or `unsure` from the other judge), so the router head gets no own-folder negatives from this run: 260 positives only. Excluded pairs go to review (R-001) as the PM decided.

**My read of 3 pairs on each of 2 sheets I had not opened (sheets 5 and 6), against both judges:**
- Sheet 5 #1 "Nón lá" (both visible): **meets target** both (a woman in a conical hat). Sheet 5 #16 "Khăn rằn" (both visible): **meets target** both (checkered scarf on her shoulders, hat in her hands). Sheet 5 #3 "Nón lá" (Claude visible, Codex not_visible): Claude **meets target** (the woman holds a conical hat at her side), Codex **misses** (a wrong `not_visible`; the disagreement correctly excluded it).
- Sheet 6 #1 "Khăn rằn" (both visible): **meets target** both (scarves worn by the group). Sheet 6 #10 "Mấn xoắn thắt bím" (Codex visible, Claude not_visible, "No twisted braided sash seen"): Codex **meets target** (a white braided band is worn on the head), Claude **misses** (probable: I read the keyword as that braided head band, the only candidate in the image; I cannot be sure of the term). Sheet 6 #13 same keyword (same split of values): **partial** for both: the head wrap is small and dark at 256 px.
- Also from the disagreement list (sheet 1 #4, opened in the smoke): Codex `not_visible` for "Nón quai thao" where a woman holds a large flat hat before her face: Codex misses. So in this sample every lone `not_visible` was wrong or doubtful, which supports excluding disagreements.

- **Lifecycle:** all 12 recorded child PIDs are gone (checked), no job folder content left, nothing running. No `.secrets/`, no Git write, no GPU, no fit.
- **Kept:** worktree `data/` (scenario, sheets, 12 verdict and 12 seal files, committed shard), `.tmp/t022d-live/{keyword.yaml,report.py,diffs.py,pairs.py,readback.py,full.out,judge.out}`.
- **not_run:** the router fit with `--keyword-labels`; the review of the 58 excluded pairs; any run with a prompt change; the `tests/profile` suites (no tracked file changed).

**Noticed, not done:** `agy_example` cannot be dropped by a child profile (an `agy`-free full run needs a profile that does not extend the example, or a delete mechanism in the merge rule; this makes every keyword run exit 3); the full-run judge summary prints `answered []` even though all sheets were answered by both judges.

**Current status:** 6 of 6 sheets judged by both judges, imported: 260 `visible` labels, 58 excluded, 0 `not_visible`; no fit run.
**What was already done:** budget edit, gate quote, 10 remaining calls, seal and sheet check, import, read-back, my 6-pair read on sheets 5 and 6.
**What the next agent must do:** `fit --router --keyword-labels t022d-kw-smoke-20261114-1` with this worktree's data root (the PM's other agent); report that the keyword head gets only positive own-folder labels, so the own-negative ECE target depends on the cross-concept rows only; send the 52 `unsure` and 6 `judges_disagree` pairs to review if own negatives are still wanted.
**What must not be repeated:** do not re-run `keyword-judge` or re-export (all sheets are answered; a rerun sends nothing); do not read `answered []` as failure; do not edit the prompt now (the six sheets share one sealed protocol).

## Prompt experiment v0 vs v1 (2026-11-14; decisions 196, 197; CPU, agent CLIs only, no GPU, no paid API)

Step 0: the brief's step list is the approved plan (user away, decision 78: no wait). Question: does one shared v1 prompt (narrow `unsure`, appearance match counts) and/or 512 px cells lower the `unsure` rate and raise judge agreement on the sheet holding the border-guard uniform folder (v0 sheet 2)? Finish line: the 4 judge calls (or 2 if 512 px is not possible), the comparison table, a winner by the decision-196 rule, then STOP.

**Pre-mortem (before step 1): three likeliest wrong answers and the check for each**
1. *v1 turns doubtful pairs into false `visible`* (the lower `unsure` rate is bought with wrong labels; R-001 says a wrong label is worse than a lost one). Check: I open the sheet and judge 6 pairs per arm myself, picking the pairs where v1 `visible` replaced a v0 `unsure` and the garment is small; any `misses` there makes the rule's "lower unsure" not a win, and I report it.
2. *The cell-size effect and the prompt effect are mixed* (v1 at 512 px compared only with v0 at 256 px). Check: three cells, v0/256 (existing), v1/256, v1/512, same 20 images and same 318-pair subset; the v1/256 arm isolates the prompt, v1/512 minus v1/256 isolates the size. The new sheets must list the same (source, path) rows in the same order as v0 sheet 2 (compared by `content_id`), and each seal must carry the v1 `prompt_id` and file hash.
3. *One call per judge per arm is noise* (an LLM answer varies run to run; a 20-image sheet gives one sample per cell, so a few pairs can swing the rates). Check: report counts with the pair numbers, name which differences are on the uniform folder and which on the other 8 images, and call the result "split" or "weak" instead of a win when the margin is under about 3 pairs (a judgment I state, not a tested threshold).

Plan: (1) `prompts/keyword_visibility_v1.md` + README entry [done]; (2) profile keys; (3) two new run ids, a scratch export of v0 sheet 2's rows only, 2 judge calls per arm; (4) compare; (5) rule, stop.

**Result (2026-11-14, steps 1-5 done; stopped as the brief says)**

- **Step 1:** `prompts/keyword_visibility_v1.md` (sha256 prefix `ee48f8e5cdf4`; v0 is `0901c24742fe`) and its README entry (status: experiment, not validated). No keyword list, no example from the dataset. No `src/` or tracked `configs/` change, so no `tests/profile` or `tests/ground_truth` run (`not_run`, nothing tracked that they pin changed; the pin `test_a_non_default_prompt_id...` already loads `keyword_visibility_v1` as an id only).
- **Step 2 (keys):** prompt: `review.keyword_judge.prompt_id`; cell size: `review.contact_sheet.thumb_long_side`. The sheet is drawn by `review/export.py:contact_sheet` from the full crawl-copy image (`image_reader`), not from a stored thumbnail, so 512 px needs only a profile value: both arms ran. Scratch profiles (PM decision pending user review): `.tmp/t022d-live/kw_v1_256.yaml` (extends `keyword.yaml`; prompt v1; project root = this worktree because the v1 file lives here only, so `data_root: data`, budgets 1/1/0) and `kw_v1_512.yaml` (extends it; 512).
- **Step 3 (runs):** `keyword-export` has no sheet filter and `keyword-judge` has no sheet pick (with budget 1 per judge and 6 sheets, the smoke put the two judges on different sheets). So `.tmp/t022d-live/export_one.py` calls the same `export_keyword_review` with the 20 rows of v0 sheet 2 and writes ONE sheet per new run id. Checked by `cmp_rows.py`: rows (content_id, sheet_index, keywords) identical to v0 sheet 2 in both runs; the v1/256 sheet hash equals the v0 sheet hash (byte-identical sheet, so the prompt is the only change); the v1/512 sheet differs (cell size). Seals carry the v1 prompt hash on all 4 files (`prompt_id` is in the verdict rows).
- **Gate (quoted):** `REFUSED: no approval manifest t022d-kw-v1a-20261114-1.json: record it after the user approved the profile` and the same text for `t022d-kw-v1b-20261114-1.json` (exit 1; decision 172 precedent, decisions 196/197 are the approval; no manifest forged). `gpu_preflight` not applicable: no GPU.
- **Calls** (command lines as resolved from the provider entries, prompt on stdin, no secrets; runner command `python -B -m curation.ground_truth keyword-judge --profile <arm profile> --project-root <worktree> --run-id <run>`, both exit 3 only because `agy_example` has budget 0, as in the full run):

| Run id (arm) | Judge | Provider command | rc | s | PID (gone) | Parsed |
|---|---|---|---|---|---|---|
| `t022d-kw-v1a-20261114-1` (v1, 256) | Claude | `claude -p --model claude-sonnet-5-5 --effort medium --tools Read --permission-mode dontAsk --add-dir <job> --output-format json` | 0 | 22.3 | 17776 yes | yes, 56 answers |
| same | Codex | `codex exec --image <job>/sheet.png --model gpt-6.1-sol -c model_reasoning_effort="medium" --sandbox read-only --skip-git-repo-check --ephemeral` | 0 | 27.4 | 8860 yes | yes, 56 |
| `t022d-kw-v1b-20261114-1` (v1, 512) | Claude | same | 0 | 22.0 | 16600 yes | yes, 56 |
| same | Codex | same | 0 | 25.0 | 26132 yes | yes, 56 |

  Wall time of each arm: 51 s (23:48:05-23:48:56) and 48 s (23:49:00-23:49:48); judge summary `calls {claude_example: 1, codex_example: 1}, failed {}, not run {budget_spent: [1]}` (that is `agy_example`).
- **Step 4: comparison** (same 20 images, 56 pairs; script `.tmp/t022d-live/cmp_arms.py`; `not_visible` is 0 in every cell):

| Arm / scope | Claude visible / unsure | Codex visible / unsure | Judges agree (of pairs) |
|---|---|---|---|
| v0, 256, all 56 | 50 / 6 | 42 / 14 | 38 |
| v1, 256, all 56 | 55 / 1 | 56 / 0 | 55 |
| v1, 512, all 56 | 56 / 0 | 56 / 0 | 56 |
| v0, 256, uniform folder (24 pairs, 12 images) | 24 / 0 | 11 / 13 | 11 |
| v1, 256, uniform folder | 24 / 0 | 24 / 0 | 24 |
| v1, 512, uniform folder | 24 / 0 | 24 / 0 | 24 |
| v0, 256, other 8 images (32 pairs) | 26 / 6 | 31 / 1 | 27 |
| v1, 256, other 8 images | 31 / 1 | 32 / 0 | 31 |
| v1, 512, other 8 images | 32 / 0 | 32 / 0 | 32 |

  The unsure rate over the 112 judge answers: v0 20 (17.9 %), v1/256 1 (0.9 %), v1/512 0. The one v1/256 `unsure` is Claude on sheet #4 "Khăn xếp" (v0: both judges `unsure`).
- **My read of 6 pairs per arm (sheet opened; the 256 sheet is the same image for v0 and v1/256, the 512 sheet is the larger one):**
  - v0/256: #9 uniform keyword, Codex `unsure`: **misses** (green camouflage uniforms are clear). #9 "Tình quân dân", Codex `unsure`: **misses** (soldiers dig beside a local woman). #6 "Áo Nhật Bình", Claude `unsure`: **partial** (couple is tiny, `unsure` is honest). #6 "Khăn xếp", Claude `unsure`: **partial** (same). #1 "Khăn vành dây", Claude `unsure`: **partial** (the hat is a large red round one; plausible, not certain). #4 "Khăn xếp", both `unsure`: **partial** (small dark cap on the man, honest).
  - v1/256: #9 uniform, both `visible`: **meets target**. #9 "Tình quân dân": **meets target**. #6 "Áo Nhật Bình", both `visible`: **partial** (red robe with striped hem readable, tiny figures). #6 "Khăn xếp": **partial** (the man's dark cap is a few pixels). #1 "Khăn vành dây", both `visible`: **partial** (round red hat with a band; plausible, I cannot confirm the exact item). #4 "Khăn xếp", Codex `visible`: **partial** (small dark cap, plausible).
  - v1/512: #9 uniform: **meets target**. #20 "Tình quân dân": **meets target** (soldiers and a local man in a flooded paddy). #6 "Áo Nhật Bình": **meets target** (red robe with wave hem, navy robe, readable). #6 "Khăn xếp": **partial** (dark cap visible but small). #4 "Khăn xếp": **partial**. #1 "Khăn vành dây": **partial** (as above).
  - None of my 18 reads is a clear `misses` for a v1 `visible`; the six v1 `visible` that replaced a v0 `unsure` on the small-figure items (#1, #4, #6) are all `partial`, not wrong, but I cannot confirm the garment names there (unverified keyword meaning). v1 turned both Codex `unsure` on the uniform folder, which I rate `misses` in v0, into `meets target`.
- **Step 5: rule (decision 196).** The version with the lower `unsure` rate AND the higher agreement is kept: **v1 wins**, on both counts and on the uniform folder alone (unsure 13 -> 0, agreement 11 -> 24 of 24). Not split. The cell-size effect, v1/512 against v1/256, is 1 pair (unsure 1 -> 0, agreement 55 -> 56), below my "about 3 pairs" noise margin: 512 px is **not separated from noise** here; the prompt effect (20 -> 1 unsure, 38 -> 55 agree) is the result. 512 px cells quadruple the sheet pixels (the 20-cell sheet is 2560x2048) for no measured gain.
- **Limits (pre-mortem checks reported):** (1) false `visible`: this sheet has no negative at all (gold folders, 0 `not_visible` in any cell, also in v0 on this sheet), so it cannot show whether v1 turns a true mismatch into `visible`; the only evidence is my 18 reads, which found none wrong but could not verify the small-figure garment names. The full v0 run had 6 `judges_disagree` (all `not_visible` vs `visible` on other sheets): rerunning v1 on those is the test that matters and was not run. (2) The effects are separated (v1/256 vs v1/512 vs v0/256 on a byte-identical 256 sheet). (3) One call per judge per arm: a single sample, so the 20 -> 1 drop is large but the exact counts can move on a rerun; the 1-pair 512 px difference cannot be read at all.
- **Lifecycle:** the 4 recorded child PIDs are gone (runner `gone` true; `tasklist` shows none of them); the job folders hold no job file; no `.secrets/`, no Git write, no GPU, no paid API, no import, no fit, no other sheet judged.
- **Kept:** `data/review/t022d-kw-v1a-20261114-1/` and `t022d-kw-v1b-20261114-1/` (sheet, batch, 2 verdicts, 2 seals each), `.tmp/t022d-live/{kw_v1_256.yaml,kw_v1_512.yaml,export_one.py,cmp_rows.py,cmp_arms.py,v1a.out,v1b.out}`.
- **not_run:** the other 5 sheets with v1, the import, any fit, v1 on the disagreement pairs, `tests/ground_truth` and `tests/profile` (no tracked code or config changed; the new tracked files are the v1 prompt and its README entry), any mutation test (no code changed).
- **Noticed, not done:** the keyword runner has no sheet filter (a one-sheet experiment needs a scratch export script); `keyword_visibility_v0` is still the example profile's `review.keyword_judge.prompt_id`; the G-ground-truth stage doc is unchanged (the experiment is not accepted; docs once, at acceptance).

**Current status:** the experiment is done and stopped; v1 wins the decision-196 rule on the uniform sheet at 256 px; 512 px adds nothing measurable.
**What was already done:** v1 prompt and README entry, two one-sheet runs (4 judge calls), comparison, my 18-pair read, the rule.
**What the next agent must do (PM/user):** decide whether v1 becomes the default (`review.keyword_judge.prompt_id` in `configs/curation.example.yaml` and the `tests/profile` pins, then the G-ground-truth doc) and whether to rerun the 5 other sheets with v1 (new run id; 10 calls) or only the 6 disagreement and 52 `unsure` pairs of the v0 run, which tests v1 on the doubtful pairs where false `visible` would show up; keep the cell at 256 px unless a larger one is measured on more than one sheet.
**What must not be repeated:** do not re-run these two arms (a rerun only samples noise); do not import them (each holds one sheet, no second prompt version is allowed in one fit); do not read "56 of 56 visible" as proof that v1 detects negatives (there are none on this sheet).

## Live run: v1 (2026-11-14; PM decisions pending user review: v1 is the keyword-judge prompt, cells stay 256 px, decoy check before trust; run id `t022d-kw-v1-20261114-1`; CPU, agent CLIs only, no GPU, no paid API)

Step 0: the brief's step list is the approved plan. Configuration impact (step 1 changes a tracked profile value, no runtime code): `review.keyword_judge.prompt_id` in `configs/curation.example.yaml` v0 -> v1 (classification: `configurable`, already validated, example-profile value; the override test now uses v0 as the non-default, the refusal test is unchanged, `tests/profile/test_t022d_profile.py` pins the new default and the `KJ`-only stage effect).

- **Step 1 (default to v1):** `configs/curation.example.yaml` (the dev profiles inherit it; no other tracked profile names the id), `tests/profile/test_t022d_profile.py` (default pin v1; override and `KJ`-effect tests use v0), `prompts/README.md` (v1 current, v0 "superseded, kept for the record"). **Tests (through `test_slot.py`, `-n 2`):** `tests/profile`: `1872 passed, 2 skipped, 2 errors in 395.21s`; both errors were `checkout_guard.CheckoutWriteError` ("added: data/review/t022d-kw-v1-...") on `test_yaml_strict.py::test_a_child_list_replaces_the_parent_list_whole` and `test_wait_limits.py::test_a_wait_the_platform_cannot_take_is_refused_at_load_naming_the_key[...connect_s]`: my live run was writing `data/` in this worktree while the suite ran (a test-environment collision, not a test failure); the two re-run alone with nothing writing: `19 passed in 7.60s` (the second test id is parametrized, all its cases). `tests/ground_truth`: `324 passed, 1 skipped in 45.28s`. The digest-pin suites and `test_config_key_effect.py` are inside `tests/profile` and ran. Lint and `ruff format --check`: `not_run` (a test file and a YAML value changed; no runtime code).
- **Gate (quoted):** `REFUSED: no approval manifest t022d-kw-v1-20261114-1.json: record it after the user approved the profile` (exit 1; decision 172 precedent; no manifest forged). Same text for the decoy run `t022d-kw-v1decoy-20261114-1.json`.
- **Step 2 (run):** scratch profile `.tmp/t022d-live/kw_v1_full.yaml` (extends `kw_v1_256.yaml`: v1, 256 px, budgets 6/6/0; project root = this worktree, data root `data`). `keyword-export` (114 images, 318 pairs, 6 sheets): rows and sheet hash of every sheet are identical to the v0 run (`cmp_sheets.py`: ALL True), so only the prompt differs. `keyword-judge` 23:52:40-23:55:37 (177 s, two parallel streams), exit 3 (only `agy_example`, budget 0), `calls {claude: 6, codex: 6}`, `failed {}`. Per call (all `answered`, returncode 0, parsed, sealed, PID gone):

| Sheet | Claude s, PID | Codex s, PID |
|---|---|---|
| 1 | 23.7, 7104 | 39.1, 31000 |
| 2 | 20.5, 5016 | 30.0, 21912 |
| 3 | 26.5, 24236 | 25.8, 33844 |
| 4 | 21.0, 25888 | 31.1, 14080 |
| 5 | 14.0, 36408 | 29.1, 32152 |
| 6 | 20.3, 8384 | 20.7, 15024 |

- **Step 3 (import, exit 0):** `636 judgment(s) in 12 file(s) of 6 batch(es), judges [claude_example, codex_example], min_judges 2; 297 agent label(s) {'visible': 294, 'not_visible': 3}, excluded {'judges_disagree': 14, 'unsure': 7}`. Path: `.tmp/worktrees/t022d/data/shards/c7be5381bf557f0dab2a5195f5937f67/keyword_judge/c667478efcd4423a95b13290078ba6f5/` (`keyword_agent_labels.parquet` 297 rows, `keyword_agent_excluded.parquet` 21 rows, `keyword_agent_run.json`). The v0 import stays at `.../f6c8d8dc.../keyword_judge/01f92e8e.../`.

| | Claude | Codex | Both judges |
|---|---|---|---|
| v0 (318 questions each) | visible 276, unsure 38, not_visible 4 | visible 295, unsure 19, not_visible 4 | agree 265, differ 53 |
| v1 | visible 295, unsure 7, not_visible 16 | visible 314, unsure 0, not_visible 4 | agree 297 (visible 294, not_visible 3), differ 21 (not_visible vs visible 14, unsure vs visible 7) |

  Labels: v0 260 (0 not_visible), excluded 58 (52 unsure, 6 disagree); v1 297 (3 not_visible), excluded 21 (7 unsure, 14 disagree).
  **The 58 pairs excluded in v0 now** (`v0_vs_v1.py`): 34 `visible` label, 3 `not_visible` label, 6 still `unsure`, 14 still excluded as `judges_disagree` (5 were disagreements before, 9 were `unsure` before and are now a `not_visible` vs `visible` split), 1 v0 disagreement became a `visible` label. One pair that v0 labelled `visible` is now excluded (disagreement); no v0 `visible` label became `not_visible`.
- **My read of pairs (sheets opened: 3 and 6):** sheet 3 #10 and #11 "Mấn xoắn thắt bím" (the 2 new `not_visible` labels, both judges): **partial** (pink áo dài on a studio or garden background, only a thin pale hair band or flower headband, I cannot say whether it is that sash). Sheet 6 #10 and #11 same keyword, Claude `not_visible`, Codex `visible`, excluded: Claude **misses**, Codex **meets target** (a white braided band is worn on the head; same finding as the v0 run). Sheet 6 #12 and #14 (floral braided head wreath), Claude `not_visible`, Codex `visible`: Codex **partial**. Sheet 3 #6 "Mấn tròn" split: **partial** (large hat with red ribbon, I cannot identify the item). Sheet 1 #10 "Khăn xếp" (the 3rd `not_visible` label): not opened (`not_run`). The headline: in this sample the Claude `not_visible` answers on the head sash keyword are mostly its misses; the disagreement exclusion removes them, the two shared `not_visible` labels are plausible but unverified.
- **Step 4 (decoy check; run id `t022d-kw-v1decoy-20261114-1`; 2 calls, v1, 256 px; gate quoted above):** `export_decoy.py` (scratch, not tracked): 20 images drawn with `random.Random(seed 0)` (the profile's `ground_truth.seed`, the same seed the export uses) from the 114 asked images of the v1 run; per image one decoy keyword drawn by the same generator from the keywords of the other concept folders of the run (never a keyword the image itself lists); picks in `.tmp/t022d-live/decoy_picks.json`. 20 images, 76 questions (56 own + 20 decoys). Judge 23:56:32-23:57:35 (63 s), exit 3 (agy only); Claude 32.3 s PID 34056, Codex 29.1 s PID 21388, both `answered`, rc 0, parsed, PIDs gone.

| | Own keywords (56) | Decoys (20) |
|---|---|---|
| Claude | visible 47, unsure 3, not_visible 6 | not_visible 20, **visible 0**, unsure 0 |
| Codex | visible 56 | not_visible 20, **visible 0**, unsure 0 |

  **Decoy `visible` answers: 0 of 20 for each judge**, so there is no decoy `visible` to explain; I opened the sheet and none of the 20 decoys is clearly shown (one doubt: #7, a red wide-sleeved robe with a flat hat for the decoy "Áo Nhật Bình", where the decoy robe may look similar; both judges said `not_visible`, I cannot verify the garment name). Reading: specificity against construction negatives is 20/20 for both judges on this sample (one sample of 20; a decoy from a visually near concept would be a harder test, not run). Note Codex answers `visible` to all 56 own keywords including the ones Claude calls `not_visible` (6) or `unsure` (3): it separates decoys from own keywords by the concept, not by fine garment detail; the disagreement exclusion (`min_judges` 2) therefore does the work on hard own keywords.
- **Lifecycle:** all recorded child PIDs (14 calls: 12 + 2) are gone (runner `gone` true); the job folders hold no job file; no `.secrets/`, no Git write, no GPU, no fit, no other import.
- **Kept:** `data/review/t022d-kw-v1-20261114-1/`, `.../t022d-kw-v1decoy-20261114-1/`, the committed v1 shard, `.tmp/t022d-live/{kw_v1_full.yaml,kw_v1_decoy.yaml,export_decoy.py,decoy_picks.json,decoy_read.py,cmp_sheets.py,v0_vs_v1.py,locate.py,v1full.out,v1decoy.out}`.
- **not_run:** the router fit, the review of the 21 excluded pairs, a decoy from a near concept, sheet 1 #10 read, the decoy run's import (never imported: it holds decoy keywords, not dataset labels).
- **Noticed, not done:** the profile example now defaults to v1 while `docs/stages/G-ground-truth.md` and `docs/execution.md` still describe the keyword prompt generically (no v0 id named there; docs once, at acceptance); the keyword runner has no sheet filter.

**Current status:** v1 run imported (297 labels: 294 visible + 3 not_visible, 21 excluded); decoy check 0 of 20 decoys `visible` for both judges; stopped, no fit.
**What was already done:** default switched to v1 with tests and README, gate quote, 12 judge calls and import, v0-to-v1 comparison of the 58 excluded pairs, decoy sheet and its 2 calls, my pair reads.
**What the next agent must do:** `fit --router --keyword-labels t022d-kw-v1-20261114-1` with this worktree's data root (v1 shard above, not the v0 one); report that own-folder negatives are now 3 (still almost none); send the 21 excluded pairs to review if more are wanted; decide whether a near-concept decoy test is worth 2 calls.
**What must not be repeated:** do not import the decoy run; do not re-run the v1 judging; do not read 0 of 20 decoys as validation against hard negatives (the decoys came from other folders of an easy kind).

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
