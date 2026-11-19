# T-AESCAND4: T-AESTHETIC candidate 4, the pipeline VLM as an aesthetic scorer

Stub written by the PM. The worker copies the sections of `.agents/policy/AGENT_TASK_TEMPLATE.md` here and fills them.

## User decisions (verbatim sources in `tasks/DECISIONS_INDEX.md`)

- 336: build and run candidate 4 now; no candidate is dropped (the user wants to choose among all four).
- 337: the scorer goes through the pipeline's provider-agnostic VLM client: the user's OpenAI-style backend, the dev `llama-server`, or a cloud API (Claude, Gemini) selected by profile; `choice_scores` are fitted per provider and model; cloud calls only within a budget the user set.
- 339: test both routes: local `llama-server` on a small sample (leave the machine to other agents) and cloud with at most 500 paid calls for candidate 4, on Claude with the model the user named in decision 88, counted against decision 88's 2000-call total; Claude and Gemini must both be supported in code, only Claude is called live.

## State from T-AESTHETIC (read `tasks/active/T-AESTHETIC.md`)

- Candidate 4 profile not written: needs a pipeline VLM role whose settings match `vlm.*` (`require_matching_vlm`), an aesthetic prompt and fitted `choice_scores` (R-004, R-006); `choice_scores` A 10.0, B 1.0 in other profiles are inert placeholders; real pipeline construction and mismatch tests are `not_run` (config audit row `scoring.pipeline_profile`).
- Local server procedure: T-AESTHETIC.md around "Candidate 4 requires the user or run worker to start the project-local Windows CUDA `llama-server.exe`" and note N171.
- Candidates 1-3 test spearman: 0.4752279586100024 (cand1, 100 epochs), 0.37027252780801556, 0.32910463978181165; split 51,248 / 1,000 / 14,079 (TAD66K).

## Brief header

- **Goal:** candidate 4 (the pipeline VLM as an aesthetic scorer) works unchanged through the pipeline client for `openai_compatible` (user backend, dev `llama-server`), `anthropic` and `gemini`; per-(mode, provider, model) `choice_scores` fitted on train/tune only, evaluated once on test (R-004, R-006).
- **Done check:** see section 6 (finish line).
- **Scope (build, after approval):** `experiments/aesthetic/{vlm_scorer,score_cli,profile,fit_cli,profile.example.json}.py/json`, their tests, one experiment-owned pipeline profile per route under `experiments/aesthetic/` (no `src/` change planned), this task file. **Out of scope:** `src/curation/vlm/**`, pipeline profile schema, candidates 1-3 and 5, adoption of any candidate (use stays ranking or flag only, decision 301).
- **Step budget:** Step 0 about 30 calls (spent 30); build about 120. **Run limit:** local run 20 min wall; cloud at most 500 paid calls. **Trivial:** no.

## Step 0

### 0. Research evidence (read in the worktree at `8f6e382`; class = source-verified unless noted)

| Claim | Evidence |
|---|---|
| `openai_compatible` asks for token logprobs; engine support is found by a probe, not assumed | `src/curation/vlm/adapters/openai_compatible.py:76` (`supports_logprobs = True`, "the probe finds out"), `:146-176` (request fields), `:278-302` (first token + `top_logprobs` parsed) |
| A role in `score_first_token` on a backend with `logprobs: probe` falls back to `structured_answer` at the probe request when logprobs are missing, with `SCORING_FALLBACK`; `logprobs: supported` refuses instead (two modes never mix) | `src/curation/vlm/client.py:437-455` (plan), `:487`, `:858-863` (warning), `:878`, `:947-955` (probe-only switch, refusal text) |
| `anthropic` has NO token logprobs: `supports_logprobs = False`, the first-token role goes straight to the structured answer with no call spent; the logprobs block yields one `PARAM_UNSUPPORTED` warning | `adapters/anthropic.py:42` (`NO_LOGPROBS`), `:77`, `:123-127`; note N127 (documented: the Messages page shows no logprobs). Structured output uses `output_config.format` (`:182`) |
| `gemini`: API has `responseLogprobs`/`logprobs` (`supports_logprobs = True`), whether a given model returns them is a probe/profile fact; the example profile marks `gemini-3.1-flash-lite` `logprobs: unsupported` (N128 experiment, HTTP 400) so it also uses the structured answer | `adapters/gemini.py:62`, `:125-147`, `:237`; `configs/curation.dev.example.yaml:180` |
| Result types: `FirstTokenScore.p` is None when a letter is missing, `outside_mass` is recorded; `StructuredAnswer.verbal_confidence` is "not a probability" | `src/curation/vlm/types.py:64-87`, `src/curation/vlm/scoring.py:60-97` |
| **Gap 1:** `score_vlm` never reads `result.first_token`; it takes `parsed[score_key]` or `structured.choice` only, so a first-token role cannot be scored today | `experiments/aesthetic/vlm_scorer.py:55-60` |
| **Gap 2:** `require_matching_vlm` hard-wires `provider == "openai_compatible"` (a deployment literal, AGENTS 5) and `score_with_profile` accepts only role modes `generate`/`structured_answer`, so Claude, Gemini and `score_first_token` are refused | `experiments/aesthetic/score_cli.py:365-381`, `:399-400` |
| **Gap 3:** no fit step for candidate 4 exists: `choice_scores` occurs only in `profile.py`, `score_cli.py`, `vlm_scorer.py` and tests; the inline values (A 2.0/B 7.0 and similar) are typed placeholders (R-004) | grep of `experiments/aesthetic` (no match in `fit_cli.py`) |
| Call counting: the ledger counts every ATTEMPT durably before sending (retries included, no refund for failures) under `<vlm.budget_ledger>/calls/<provider>/<hash of model id>/`; decision 237 counts only ANSWERED requests against the user's totals | `src/curation/vlm/ledger.py:1-46`; decision 237 |
| Decision 88 headroom: ledger `data/t022b-cal/vlm-budget/calls/anthropic/` (main checkout, untracked) holds **3593 objects** (attempts; one model-hash dir seen; `gemini` holds 2 of its 5); answered Haiku count **2246** (`tasks/STATUS.md:89`; decision 319 text says 2247). Totals: decision 88 said 2000, decision 188/config comment `curation.dev.example.yaml:192` say 5000 replaces it, decision 278 says 5000, decision 259 away ceiling 3000; decision 319 reserved a further 500 for the Q-Judger fallback (use not found in STATUS). I did not find a record of the candidate-4 route or of any aesthetic Haiku calls | greps above; not reconciled by me |
| Local latency: 297-610 ms per request on 3 images, one slot (`-np 1`), "a dev smoke value, no throughput claim" (assumption for planning only; measure in the smoke) | `docs/note/N171-llama-cpp-dev-build.md:36` |
| Preflight: `scripts/gpu_preflight.py` does NOT exist in this repository (also not in main); the brief lint only names it. I use the `nvidia-smi` preflight of `.agents/skills/gpu-live-run/SKILL.md`. Measured now: RTX 5070 Laptop, 0 MiB of 8151 MiB used | `ls`, `nvidia-smi` at Step 0 |

**Unknowns (label: assumption until checked in the build):** (a) how an `anthropic`/`gemini` backend states its endpoint in `BackendSettings.base_urls` (the matcher compares `base_urls == (endpoint,)`); (b) whether `VlmSettings.from_config` accepts a new role name (`aesthetic`) without a pipeline schema change; (c) which `output.schema_id` fits "choice + per-letter confidence" for the structured fallback; (d) average TAD66K image size and Claude image-token cost at `vlm.image_max_side` (not cited, not claimed); (e) whether the reduced 5-letter prompt produces non-letter first tokens on the 4B model (counted, not retried); (f) letter and yes bias (rule 8) is unmeasured; (g) Claude structured scores have only K distinct values (ties lower Spearman) - expected, reported not hidden.

### 1. Questions (ranked, each with a default; I continue on the defaults, logged as "PM decision pending user review")

1. **Which Claude total applies to the 500 calls?** Decision 339 says "its 2000-call total", but 2246 are already answered, and decisions 188/278 raised the total to 5000 (259 away ceiling 3000). Default: use the 5000 of decision 278; 2246 + 500 = 2746 stays under the 3000 away ceiling, so no further approval is needed; the PM states the count in chat before the run (decision 251) and the run record counts attempts. If the user means 2000, the cloud route cannot run.
2. **Claude and Gemini give no probabilities, so the score has few distinct values. May the structured route fit its own map on the verbal confidences?** Default: yes. Two fitted forms compared on tune, the better one kept: (a) hard choice -> per-letter mean human score; (b) ridge map from the K verbal confidences. Never mixed with the first-token fit; keyed by mode.
3. **Sample sizes.** Default: one nested, seeded, human-score-stratified sample from the TAD66K train/tune/test split; test = 150 images, the SAME for both routes; local fit 200 (140 train, 60 tune); cloud fit 300 (200 train, 100 tune). OK, or a bigger local test?
4. **Pipeline profile files.** Default: one experiment-owned pipeline profile per route (local, Claude, Gemini example) with a dedicated role named `aesthetic`; no pipeline schema change. Alternative (reuse role `scorer`) rejected: it shares prompts and calibration with S7.
5. **Ledger.** Default: a dedicated ledger directory for this run with `vlm.call_budget` 500 as the hard cap; the PM adds the answered count to the global tally. Alternative: the shared `t022b-cal` ledger (budget = 3593 + 500).

### 2. Design

**Prompt (profile value, English, no model name; `prompt_id` versioned, rule 7).** One rating question with ordered answer choices, for example five levels: `A` very poor, `B` poor, `C` average, `D` good, `E` excellent, then "Answer with one letter." Thinking off (`reasoning.mode: off`, `thinking: false`), temperature 0, `max_tokens: 1` for first-token. `vlm.fallback_prompt` asks for the structured answer (choice plus a confidence per letter) under the role's schema. A swapped-order variant (`E` first) runs on a sample of test items to report position shift (rule 8); this second pass is evidence only, never mixed into the score.

**Score from choice probabilities.**
- First-token mode: `p_k` = `first_token.p[k]` (normalised over the letters); score = `sum_k p_k * s_k` (expected score). An item with `p is None` (a letter missing) or status `non_letter_first_token` is `unscored` and counted (the existing `unscored_images`/`parse_failures` state fields), never retried silently, never scored 0. `outside_mass` is stored per item (new column) and its mean reported.
- Structured mode (Claude, Gemini, any backend without logprobs): form (a) `s_choice` or form (b) `sum_k c_k * s_k` over the verbal confidences, whichever wins on tune (Q2); `SCORING_FALLBACK` stays in the run warnings.

**Fit (`fit` mode, train/tune only, R-004).** One VLM pass over the train+tune sample stores per-item letter vectors (`p` or confidences, mode, outside mass) as Parquet (R-030, resumable per shard, R-031). Then `s` = ridge least squares of the human score on the vectors, `lambda` from the profile grid chosen by tune Spearman, then forced non-decreasing along the letter order (letters are ordered by construction; a violation is reported in the evidence). Test items are never read by `fit` (checked by an item-id disjointness assert against the split file). The artifact stores `s`, mode, provider, model id, `prompt_id`, pipeline-profile hash, `vlm.image_max_side`, train/tune item hashes; `score` refuses a key mismatch. Existing `fit_cli` cut fitting (`metrics.human_low_cut`, `flag_cut`) is reused unchanged on the tune scores. Calibration maps are unnecessary for rank correlation (Spearman is invariant under monotone maps).

**Evaluate.** `evaluate_cli` on the test items only: Spearman with the bootstrap interval already in `metrics.py`, plus parse failures, unscored count, mean outside mass, latency, calls and tokens (`VlmResult.tokens`, `usage`), position-swap shift, and the per-(mode, provider, model) key. Per route one evidence report; candidates 1-3 are compared on the same 150 test images as well as on their full test split.

### 3. Sample plan

- **Local (`llama-server`, `-np 1`, shared GPU):** smoke 5 images; fit 200 (140+60); test 150; swapped pass on 50 of the test images = about 405 requests. Planning estimate at 0.3-0.6 s each (N171, 3 images, not a throughput claim) is 2-4 min; **time budget 20 min wall**: after the smoke the median latency is measured and the run is cut to fit 20 min if the projection is longer (the cut keeps the 150 test items first); an unfinished run resumes at the first unfinished shard. The server is started only when the nvidia-smi preflight shows no other holder.
- **Cloud (Claude, at most 500 attempts, ledger-counted incl. retries):** smoke 20 (inside the 500, decision 259 rule) + fit 300 (200+100) + test 150 + retry reserve 30 = 500. `vlm.retries` and the reserve are sized so that attempts never exceed 500; a spent budget sends the rest nowhere (hard cap in the ledger, never a reject). Gemini: code and profile example only, covered by labelled doubles (a fake transport through the REAL adapter parse path, with and without `logprobsResult`); no live call (decision 339).
- Sampling: fixed `vlm.sample.seed`; the local fit set is a prefix subset of the cloud fit set; test sets are identical.

### 4. Configuration impact (profile fields; each needs validation, example, a non-default override test and a refusal test)

| Field (experiment profile) | Change | Validation / refusal | Override test (effect) | Literal class |
|---|---|---|---|---|
| `vlm.provider` | new; replaces the hard-coded `openai_compatible` in `require_matching_vlm` | enum {`openai_compatible`,`anthropic`,`gemini`}; refuse unknown and a pipeline-backend mismatch | switch to `anthropic` with a double: structured route chosen, scores written | configurable |
| `vlm.mode` | new; must equal the pipeline role mode (`score_first_token` or `structured_answer`; `generate` kept) | refuse other values and a role mismatch | first-token vs structured changes the score table | configurable |
| `vlm.prompt_id` | new; bound into the fit key and score shards | non-empty text; refuse a fit key with another id | changing it invalidates the artifact (refused) | configurable |
| `vlm.choice_letters` | new ordered list; replaces the keys of `choice_scores` | non-empty, unique, each stripped token non-empty; refuse a prompt/letters mismatch is not checkable (no word rules): refuse only duplicates and empties | 3 vs 5 letters changes the vector size and the score | configurable |
| `vlm.choice_scores` | inline map replaced by the sentinel `fit_from_train` plus `vlm.choice_scores_artifact` (path under `paths.artifacts`) | `score` refuses the sentinel without an artifact and any key mismatch (mode, provider, model, prompt_id, profile hash) | a different fitted artifact changes scores | configurable (fitted) |
| `vlm.fit.lambda_grid`, `vlm.fit.min_items` | new | grid finite, positive, sorted unique; `min_items >= len(choice_letters)`; refuse a sample smaller than `min_items` | grid change changes the chosen lambda | configurable |
| `vlm.sample.{fit_items,tune_items,test_items,seed}` | new | ints >= 1; refuse when `fit+tune+test+smoke+swap+retry_reserve` exceeds `call_budget` for a non-loopback endpoint | other sizes change shard count and inputs | configurable |
| `vlm.swap_prompt`, `vlm.swap_items` | new (rule 8) | text non-empty; `swap_items` 0..`test_items` | `swap_items: 0` writes no swap evidence | configurable |
| `vlm.smoke_items`, `vlm.retry_reserve`, `vlm.time_budget_seconds` | new | ints >= 1 (time > 0, local only) | run cut at the time budget with a resumable state | configurable |
| existing `vlm.{endpoint,model,timeout_seconds,concurrency,retries,call_budget,max_tokens,temperature,top_k,seed,thinking,image_max_side}` | kept; `require_matching_vlm` compares them for every provider (cloud `base_urls` per unknown (a)); `image_max_side` (decision 89) added to the compared set and the shard hash | existing refusals kept (`thinking: true` refused) | existing rows in `test_config_stage_effect*.py` | configurable |

Retained literals to classify in the build: `"openai_compatible"` in `score_cli.py:370` -> defect, removed; the `{generate, structured_answer}` set at `:399` -> protocol-bound after adding `score_first_token`; `choice_scores` placeholders in `profile.example.json`, `stage_harness.py:145`, `test_config_audit.py:103`, `test_profile.py:89` -> test-only/defect, replaced by the sentinel.

### 5. Run plan (after the user's `BẮT ĐẦU IMPLEMENTATION T-AESCAND4`)

1. Build with doubles only (CPU): first-token and structured paths through the real OpenAI-style, Anthropic and Gemini adapters with a fake transport; real `VlmClient` construction from the pipeline profiles (closes the `not_run` row `scoring.pipeline_profile`).
2. User approves the resolved profile per route -> `run_approval_gate.py record --run <id> --profile <p> --approved-by "<date, words>"`; before every live job `run_approval_gate.py check --run <id> --profile <p>` (exit 0 required; no `.local` override unrecorded).
3. **Local:** `nvidia-smi --query-gpu=name,memory.used,memory.total --format=csv` and the process list (wait if another session holds VRAM, S07); `gpu_preflight` does not exist in the repository, so this nvidia-smi preflight stands in and the report says so. Start the project-local `llama-server.exe` with the N171 flags (loopback port, `-np 1`, `--reasoning off`) via `Start-Process -PassThru`, write the PID to `.tmp/T-AESCAND4/server.pid`, wait for health. **One-job smoke** (5 images): check first token is a letter, probe result recorded, latency, outside mass. Then `score`/`fit`/`evaluate` shards. Stop the server by the recorded PID only (`finally`), verify VRAM back to the baseline.
4. **Cloud (Claude):** the PM states the expected count in chat (decision 251) and the run uses a fresh run id and ledger with `call_budget` 500; key by `api_key_file` under `.secrets/` (never opened by me; only project Python loads it); smoke of 20, then fit, then test; counts read from the ledger and `vlm_calls` afterwards and written into the evidence report (attempts, answered, failed).
5. Evidence reports under `evidence/aesthetic/` per route; scratch under `.tmp/T-AESCAND4/` removed at the end.

**Test sets (build):** every test importing a changed module (`experiments/aesthetic/test_{vlm_scorer,score_cli,profile,fit_cli,evaluate_cli,config_audit,config_effect,config_stage_effect,config_stage_effect_io,cli}.py`, plus the adapter tests under `tests/` that import `curation.vlm` only if `src/` changes, which is not planned); the configs sweep and `tests/profile/test_config_key_effect.py` only if a pipeline profile key or schema changes (planned: none); digest-pin suites only if a pinned digest changes; property tests (Hypothesis, derandomized `ci`) for the fit and for the letter-vector reader; targeted mutants (3-10) on the expected-score formula, the monotone step and the train/test disjointness assert. `test_evidence_hash_scopes` and `test_json_depth` do not exist. All through `test_slot.py`, `-n` at most 2.

### 6. Finish line (checkable)

1. Doubles: first-token, structured and unscored paths pass for the OpenAI-style, Anthropic and Gemini adapters; `pytest` of the sets above green (exact counts reported); `ruff check` and `ruff format --check` clean.
2. `require_matching_vlm` accepts a matching profile for each of the 3 providers and refuses each differing field (one test per field, incl. `provider`, `mode`, `image_max_side`).
3. `fit` refuses any test-split item id; artifact key mismatch refused by `score`; the sentinel without artifact refused.
4. Configuration audit table complete, every row with validation, example, override and refusal test.
5. Local run: smoke passed, 150-image test scored, evidence report with Spearman and its interval, `outside_mass`, unscored count, position shift; server PID stopped, VRAM at baseline; run within 20 min or cut and reported.
6. Cloud run: at most 500 ledger attempts (count quoted from the ledger), the test Spearman reported, Gemini `not_run` live (doubles only).
7. Docs/notes: notes for each external claim (N127/N128 reused, a new note only for new facts), `docs/implementation-notes.md`, `tasks/active` report; Noticed-not-done listed.

### 7. Noticed, not done

- `scripts/gpu_preflight.py` named by the brief lint does not exist in the repository.
- Decision 339's "2000-call total" conflicts with decisions 188/278 (5000).
- The attempt ledger count (3593 under `anthropic`) exceeds the answered count (2246) by design (decision 237); not reconciled here.

## Build progress (decision 341 accepted Step 0 with Q1-Q5 defaults; venv `../../../.venv`, PYTHONPATH `<worktree>/src`)

Plan: (1) code, (2) profile + example + pipeline overlays, (3) tests (doubles through the real adapters via `tests/vlm/doubles.py`), (4) docs/notes, (5) mutants + audit + pre-mortem.

- Step 1 done: new `experiments/aesthetic/vlm_fit.py` (pure: `read_vector`, `sample_rows` nested stratified, ridge/class-means + PAVA fit, artifact write/load key check), `vlm_pipeline.py` (`require_matching_vlm` for all providers, `pipeline_vlm` lifecycle, resumable `collect` shards, `fit_vlm_profile`, `smoke_vlm_profile`, `swap_vlm_profile`, `Deadline`), `vlm_scorer.py` rewritten (`ask_vectors`, `score_vlm`), `score_cli.py` (candidate 4 uses the sample, artifact, deadline, test-vectors diagnostics), `profile.py` (`_vlm_section`), `__main__.py` (`fit-vlm`, `vlm-smoke`, `vlm-swap`). `ruff check experiments/aesthetic` passes at this point.
- **Findings that change Step 0 (report to PM):** (a) the pipeline profile schema allows only fixed role names (`vlm.roles.aesthetic: unknown key`, probe `.tmp/T-AESCAND4/probe_load.py`), so Q4's role `aesthetic` is replaced by the existing role `scorer` inside the experiment-owned pipeline profile files (no `src/` change; the file is its own run, so S7 shares nothing); (b) `structured_answer.v0` is bound to letters A-D, so the prompt uses four ordered levels A-D (not five); a five-level prompt needs a new schema file; (c) the `fit_from_train` sentinel is dropped: `vlm.choice_scores` is removed (a one-value field is a pinned literal); the fitted artifact path `vlm.choice_scores_artifact` replaces it and `score` refuses a missing artifact with the text "fit_from_train: run the fit-vlm stage first"; (d) the pipeline profile loads at inspect level with sentinels, `VlmSettings` refuses `model.revision: pin_required` and `image_resample: design_required`; the local overlay sets `image_resample: lanczos` (example, pending PM review) and keeps `pin_required`.

## Handoff (build, finish-line items 1-4 and 7; items 5-6 `not_run`)

**Result.** `experiments/aesthetic` suite: 526 passed, 5 skipped (the skips are the torch-absent and GPU-only cases that were already there), `-n 2` through `test_slot.py`, basetemp under `.tmp/`. `ruff check`: All checks passed. `ruff format --check`: 70 files already formatted. `mypy experiments/aesthetic`: Success, no issues in 69 source files. 10 targeted mutants on a scratch copy (`.tmp/T-AESCAND4/mutate.py`): 10 killed; the first run let one survive (lambda chosen on train), so `test_the_winning_lambda_is_the_best_on_tune_even_where_train_prefers_another` was added and the rerun killed it.

**Tests added.** `test_vlm_fit.py` (maths, artifact key and disjointness, Hypothesis `ci`-style derandomized properties for the letter reader, the confidence features, the monotone step and the fit), `test_vlm_scorer.py` (rewritten), `test_vlm_adapters.py` (the REAL pipeline client and the openai_compatible, anthropic and gemini adapter parse paths through loopback doubles, with and without logprobs, nested and flat Gemini), `test_vlm_stages.py` (fit, smoke, swap, resume, time budget, input binding), `test_pipeline_examples.py` (the three overlays load through the real loader and `VlmSettings`). Migrated: `test_config_audit`, `test_config_stage_effect`, `test_config_stage_effect_io` (every new refusal, nested paths), `test_profile`, `test_score_cli`. `require_matching_vlm` has a parametrized refusal test over every field plus an anthropic and gemini match test.

**Configuration audit** (all in `experiments/aesthetic`; validation in `profile.py`, example in `profile.example.json`, override in `test_config_audit.py::OVERRIDES["vlm"]`, refusal in `test_config_stage_effect_io.py::_BAD` unless noted). Rows: `vlm.provider`, `mode`, `endpoint` (cloud must be null), `model`, `prompt_id`, `prompt`, `timeout_seconds`, `concurrency`, `retries`, `call_budget` (refusal 424: below the planned total), `max_tokens`, `temperature`, `top_k`, `seed` (nullable), `thinking` (false only, `test_profile`), `image_max_side`, `score_key`, `fallback_prompt`, `choice_letters` (single, duplicate, padded), `choice_scores_artifact` and `work_dir` (outside state, absolute, equal), `fit.lambda_grid` (empty, decreasing, zero), `fit.min_items`, `sample.{fit_items,tune_items,test_items,seed,strata}`, `smoke_items`, `retry_reserve`, `time_budget_seconds`, `swap_items`, `swap_prompt`, `swap_fallback_prompt` (`deploy_required` sentinel refused). Each has an example value and a non-default override test; the missing-field refusal is `test_profile_refuses_missing_nested_fields`.

**Literal classification.** `MODE_FIRST_TOKEN`, `MODE_STRUCTURED`, `MODE_GENERATE`, `FORM_*`, `FORMS_OF_MODE`, `FIT_SPLITS`, `SPLITS`, `DATASET_COLUMNS`, `ROLE_MODES`: protocol-bound. `_EPSILON_WEIGHT=1e-12`: safety-bound (numeric floor of a pool weight). `SAMPLING_KEYS`: protocol-bound. `VLM_PROVIDERS`, `VLM_MODES` in `profile.py`: protocol-bound (the pipeline's own names). `lambda_grid`, `min_items`, sample sizes, seed, strata, budgets, letters: configurable. No defect found.

**Research evidence.** Cited adapter code re-read on current bytes: `client.py` plans (`score_first_token` with probe, `structured_answer` fallback, `SCORING_FALLBACK`), `adapters/anthropic.py` (`supports_logprobs=False`), the Gemini adapter parse paths (nested and flat `topCandidates`), all source-verified and exercised by the doubles. No new external claim, so no new `docs/note/` entry. Doubles are never live evidence.

**Pre-mortem of the new code.** (1) A provider that returns fewer than four letters in its logprobs: an unscored vector, counted, never 0 (tested). (2) A fit run against a different pipeline profile or `image_max_side`: `load_artifact` refuses (tested for each key field). (3) Interrupted stage: finished shards resume, a changed prompt, key or image refuses (tested). (4) Test-row leakage: the sample for fit never draws a test row and the artifact write asserts disjointness (tested, mutant killed). (5) Time budget is checked between shards only, so one slow shard can overrun it by one shard; stated, not hidden. (6) Swap evidence flips letters back; a model that ignores the reversal shows negative Spearman (tested).

**not_run.** Local GPU run and cloud run (items 5-6), the configs sweep and `tests/profile/test_config_key_effect.py` (no pipeline profile key or schema changed), adapter tests under `tests/` (no `src/` change), digest-pin suites (no pinned digest changed), the full repository suite (worktrees never run it). Real construction of the pipeline client against a live server: not run.

**Deviations from Step 0.** Role `scorer` instead of `aesthetic`; four letters A-D; `choice_scores_artifact` replaces `choice_scores`; `image_resample: lanczos` is an example value (PM decision pending user review); `model.revision` stays `pin_required`.

**Current status.** Build complete for items 1-4 and 7; nothing committed. **What was already done.** Code, profile, three overlays, tests, notes, lint, mypy, mutants. **What the next agent must do.** Pin the model revision, run `fit-vlm`, `vlm-smoke`, then `score` and `vlm-swap` on the dev machine under the run-approval gate (items 5-6). **What must not be repeated.** Do not refit over an existing artifact (refused); do not read test rows in the fit; do not treat a double as evidence.

**Noticed, not done.** `flag_cut` fit stays with decision 342.

## AUTO PROGRESS [cand4] 2026-11-19T10:32:56+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (.):
  - `## cand4`
  - `M experiments/aesthetic/__main__.py`
  - `M experiments/aesthetic/profile.example.json`
  - `M experiments/aesthetic/profile.py`
  - `M experiments/aesthetic/score_cli.py`
  - `M experiments/aesthetic/stage_harness.py`
  - `M experiments/aesthetic/test_config_audit.py`
  - `M experiments/aesthetic/test_config_stage_effect.py`
  - `M experiments/aesthetic/test_config_stage_effect_io.py`
  - `M experiments/aesthetic/test_profile.py`
  - `M experiments/aesthetic/test_score_cli.py`
  - `M experiments/aesthetic/vlm_scorer.py`
  - `?? experiments/aesthetic/pipeline.claude.example.yaml`
  - `?? experiments/aesthetic/pipeline.gemini.example.yaml`
  - `?? experiments/aesthetic/pipeline.local.example.yaml`
  - `... 3 more lines`
- last changed files: `experiments/aesthetic/test_config_stage_effect_io.py`; `experiments/aesthetic/test_score_cli.py`; `experiments/aesthetic/test_config_audit.py`; `experiments/aesthetic/test_profile.py`; `experiments/aesthetic/test_config_stage_effect.py`; `experiments/aesthetic/stage_harness.py`; `experiments/aesthetic/profile.example.json`; `experiments/aesthetic/pipeline.gemini.example.yaml`; `.tmp/T-AESCAND4/gemini.yaml`; `.tmp/T-AESCAND4/claude.yaml`
- last assistant text: Needs three-part paths; I'll extend '_set_path' and the list.
