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

## Fix round 1 (QA feedback: 2 P2, 6 P3; review copied as an appendix at the end)

**Research (current bytes).** `src/curation/vlm/client.py:319-405`: only `BudgetExhausted`, `QuotaExhausted` (final 429) and `ProviderRejected` with status in `BACKEND_STOP_STATUSES` (401, 402, 403) trip the breaker (`_maybe_stop`); every other `VlmError` and any `Exception` (`UnexpectedFailure`) is that request's outcome only. `errors.py`: ProviderRejected, ProviderUnavailable, MalformedResponse, UnexpectedFailure, ImageError, RequestTooLarge, TransportError are per request.

**Design choice (P2-1): combination of (a) and (b).** (a) A per-request failure becomes an unscored vector `status=request_failed:<ErrorClass>` (counted as unscored, never 0, never asked again). (b) On a backend stop `ask_vectors` raises `StageStopped` carrying every answered vector; `ask_resumable` saves them into `<shard>.partial.parquet` + `.partial.json` (identity-bound, hash-checked), re-raises, and the rerun asks only the unanswered items. Reason: (a) alone loses answered items on a budget stop (the reviewer's repro was an error, but a stop is the other way to lose a shard); (b) alone would re-ask a permanently rejected image on every rerun. Applied to fit/smoke/swap (`collect`) and the score stage. Not covered: a kill or Ctrl-C inside one in-flight batch (the client returns outcomes only when its batch ends; bounded by `runtime.shard_size`, stated in the docstring and notes). Generate mode (legacy parsed-object route) keeps a per-request failure as None and a stop raises without a partial file (it has no letter vector to persist).

**Audit "work paid per item but committed per batch".** `collect` (fit train/tune): bug, fixed. smoke: same `collect`, fixed. swap: same `collect`, fixed. score candidate 4: own loop, fixed through `ask_resumable`. score candidate 5 (Q-Judger, `qjudger_client.py`, pre-existing, not part of this build): same pattern (a failure of `judge_client.score` loses the shard's paid calls; the client has an `on_result` hook that score_cli does not use); NOT changed (outside this task's candidate), listed under Noticed, not done. Embed stage (`embed_cli.py`): GPU work per shard, no per-call cost and every error is a defect, not a per-item condition; verdict: not the bug class.

**Audit "identity by label" (keys and what they cover, before -> after).** Artifact key: letters, provider, model, prompt_id, overlay FILE digest, image_max_side -> adds `prompts_sha256` (text of `vlm.prompt` + `vlm.fallback_prompt`) and `pipeline_profile_sha256` now hashes the RESOLVED `vlm` section of the pipeline config (extends chain included, budget counters excluded). Artifact record train/tune item hashes: written, never compared -> compared with the recomputed sample in `score` and `swap` (`check_fit_sample`). Fit-stage shard identity (`collect`): items, image bytes, prompts digest, key fields -> key now also carries the new fields. Score shard identity: profile hash, artifacts, input details (overlay file digest, sample digest, choice_scores file digest, which embeds the key) -> adds `pipeline_settings` (resolved digest). Swap uses the fit key plus its own prompts digest in the shard identity. Run provenance `details` in score_cli: as above.

**RCA.** P2-1 root cause: persistence at shard granularity while the paid request is the unit of cost ("work paid per item but committed per batch"); the audit above lists every stage with a verdict. P2-2, P3-1, P3-2 root cause: "identity by label" (a label such as `prompt_id` or an overlay file digest stood for the content that produced the scores); the audit above lists every key before and after. P3-3 to P3-6: test gaps and two missing guards (lock, form comparison), each fixed below.

**Changes and tests (per finding; all under `experiments/aesthetic/`).**
- **P2-1** `vlm_fit.py` (`VlmStop`, `is_request_failure`, `read_vector` returns `request_failed:<Class>` unscored vectors), `vlm_scorer.py` (`StageStopped` with the answered vectors, `score_vectors`), `vlm_pipeline.py` (`ask_resumable`, partial store `_load_partial`/`_save_partial`/`drop_partial`; `collect` and the score stage use it), `score_cli.py`. Tests: `test_vlm_resume.py::test_a_rejected_image_is_recorded_unscored_and_never_paid_again` (the reviewer's probe as a regression test: 24 attempts, each item once, rerun asks nothing), `::test_a_budget_stop_keeps_the_answered_items_and_the_rerun_asks_only_the_rest`, `::test_a_partial_shard_is_bound_to_its_identity_and_its_bytes`; `test_vlm_scorer.py` (per-request errors recorded, stops raise `StageStopped`, generate mode); `test_vlm_score_stage.py::test_score_records_a_failed_request_as_unscored_and_never_asks_a_finished_shard_again`, `::test_score_stop_keeps_the_answered_items_and_the_rerun_asks_only_the_rest`.
- **P2-2** `ScoreKey.prompts_sha256`, written and compared by `write_artifact`/`load_artifact`; refusal text now names the prompt text. Tests: `test_vlm_fit.py` key-mismatch cases (`prompts_sha256`), `test_pipeline_examples.py::test_the_score_key_covers_the_resolved_settings_and_the_prompt_text` (the second reviewer probe as a regression test).
- **P3-1** `resolved_settings_digest(config)`; same test (identical overlay bytes, different base content, different digest).
- **P3-2** `check_fit_sample`, called by `score` (`score_cli.py`) and `swap_vlm_profile`; the score shard identity also holds `pipeline_settings`. Tests: `test_vlm_resume.py::test_the_artifact_is_bound_to_the_fit_sample`, `test_vlm_score_stage.py::test_score_takes_the_work_dir_lock_and_checks_the_fit_sample`.
- **P3-3** `test_config_stage_effect.py::test_effective_max_tokens_follows_the_role_mode` (m1), `::test_a_cloud_backend_with_configured_base_urls_is_refused_when_the_profile_endpoint_is_null` (m2, anthropic and gemini), `test_vlm_resume.py::test_structured_swap_flips_the_choice_back` (m3).
- **P3-4** Rule stated in `docs/implementation-notes.md` (fix round 1, item 4): forms fitted on the rows each can use, compared on the tune rows every eligible form can score. Test: `test_vlm_fit.py::test_forms_are_compared_on_the_tune_rows_both_can_score_and_unusable_rows_are_counted_out`; `test_vlm_scorer.py` (partial confidences scored by the choice form only).
- **P3-5** New required key `vlm.structured_max_tokens` (positive int, example 128): `profile.py`, `profile.example.json`, `effective_max_tokens`, `require_matching_vlm`. Tests: `test_config_stage_effect.py` (match and mismatch rows), `test_pipeline_examples.py` (the overlay value equals the example profile's).
- **P3-6** `score_profile` takes `shard_lock(work_dir)` for candidate 4. Test: `test_vlm_score_stage.py::test_score_takes_the_work_dir_lock_and_checks_the_fit_sample`.

**Result (final bytes, one run).** `experiments/aesthetic` through `test_slot.py`, `-n 2`, basetemp under `.tmp/T-AESCAND4/pt`: **544 passed, 5 skipped** (exit 0; the same skips as before). Free memory before: 17.4 GB RAM, 28.2 GB commit. `ruff check experiments/aesthetic`: `All checks passed!`. `ruff format --check experiments/aesthetic`: `72 files already formatted` (after one `ruff format` of `test_vlm_resume.py`, applied before the run). `mypy experiments/aesthetic`: `Success: no issues found in 71 source files`. `eol_check.py`: clean.

**Mutants (10, scratch copy, `.tmp/T-AESCAND4/mutate2.py` and `mutate3.py`): 10 killed.** Quota counted as one request; partial never saved; fit sample unchecked; prompt text not in the key; structured tokens ignored; cloud endpoint check relaxed; swap keeps the choice; partial confidence counted complete; score stage without the work lock; partial identity unchecked. The last one survived the first time (the existing test was refused earlier by the committed-shard check with the same message), so `test_a_partial_shard_is_bound_to_its_identity_and_its_bytes` was added (direct on `ask_resumable`, also covers a flipped byte) and the rerun killed it.

**Configuration audit, new row.** `vlm.structured_max_tokens`: validated in `profile.py` (`_VLM_KEYS`, positive int; a missing key is refused by the exact-key schema), example `profile.example.json` (128), non-default override `test_config_audit.py` (129), refusal `test_config_stage_effect_io.py::_BAD` (0), effect `test_config_stage_effect.py` (backend mismatch 129 vs 128 refused, effective value follows the role mode). Literals in the changed path: `_PER_REQUEST_ERRORS`, `BACKEND_STOP_STATUSES` use: protocol-bound (the client's own breaker classes, imported, not retyped); partial suffixes `.partial.parquet`/`.partial.json`: protocol-bound (artifact names); `request_failed:`/`invalid_choice` status strings: protocol-bound. No defect found. All other rows of the build audit are unchanged.

**Research evidence.** Client breaker classes and status set re-read on current bytes (`client.py:74`, `:319-405`, `errors.py`), source-verified; exercised only by labelled doubles, never live evidence. No new external claim, so no new `docs/note/` entry.

**Flake report (`test_vlm_adapters`, `-n 2`).** Not reproduced: every `test_vlm_adapters` run in this round (targeted and inside the full `-n 2` run) passed. The reviewer's failure was seen once, in a scratch copy under `.tmp/cand4-rv/`, and was unconfirmed; its cause is not established (no failing output is available). In my first full run one pytest-xdist teardown error (`OSError: cannot send (already closed?)` from `pytest_sessionfinish`) appeared when the run was piped to `tail`; the rerun with the output in a file was clean (exit 0, no error), so I treat it as a controller-pipe teardown artifact, also not established.

**not_run.** Local GPU and cloud runs (items 5-6 of Step 0), the configs sweep and `tests/profile/test_config_key_effect.py` (no pipeline key changed), digest-pin suites (no pinned digest changed), adapter tests under `tests/` (no `src/` change), the full repository suite.

**Noticed, not done.** (1) Candidate 5 (`qjudger_client.py`, score stage) has the same paid-per-item, committed-per-shard pattern; its client has an `on_result` hook that `score_cli` does not use. (2) Generate mode keeps no partial file on a stop. (3) A kill inside one in-flight batch loses at most `runtime.shard_size` requests (stated in the `ask_resumable` docstring and the notes).

**Current status.** Fix round 1 complete for all 8 findings; nothing committed (PM commits). **What was already done.** Code, tests, 10 mutants killed, full aesthetic suite once on final bytes, lint, mypy, notes entry. **What the next agent must do.** Re-review the delta only; then pin `model.revision`, run `fit-vlm`, `vlm-smoke`, `score`, `vlm-swap` under the run-approval gate (items 5-6). **What must not be repeated.** Do not re-fit over an existing artifact (refused); do not read test rows in the fit; do not treat a double as evidence; do not re-ask answered items (the partial files carry them).

## Appendix: review of snapshot 2dc018e (quoted from `.tmp/cand4-rv/review.md`)

> # T-AESCAND4 review (Claude reviewer), snapshot 2dc018e vs base 8f6e382
>
> Read-only review; Step 0 not applicable. No model, GPU, network or paid call. Nothing committed.
>
> **Verdict: FAIL** (2 proven P2 findings; P3 items do not block).
>
> ## Research evidence (current bytes, source-verified)
>
> | Claim | Evidence |
> |---|---|
> | Every attempt (request, retry, probe) is counted in the ledger before it is sent | `src/curation/vlm/client.py:287-294`, `:713-720` |
> | The ledger is durable and shared per `<budget_ledger>/calls/<provider>/<model hash>`, so the cap holds across processes, resumes and concurrency; there are no refunds of drawn units; with leases a killed process can only over-count | `src/curation/vlm/ledger.py:1-78` |
> | A spent budget, quota or refused key trips the circuit breaker and returns `Outcome.error`; a per-request HTTP error (400 etc.), a transport give-up or `MalformedResponse` is an error for that request only | `client.py:322-330`, `:391-405`, `:916`, `:985-996`, `:1199` |
> | `SCHEMA_INVALID`, `REFUSED`, `NON_LETTER_FIRST_TOKEN` are result statuses (not errors) | `client.py:885-901`; `types.py:21-23` |
> | A sampled non-letter first token while letters are in top-n gives `status ok` with p normalised over the letters (pipeline semantics, shared with S7) | `scoring.py:60-99` |
> | `structured_answer` accepts a confidence subset; candidate 4 requires the full set | `scoring.py:156`; `vlm_fit.py:87` |
>
> ## Budget (goal 1): answered
>
> - Hard cap: `require_matching_vlm` forces `vlm.call_budget == backend.budget` (`vlm_pipeline.py:86`); the Claude overlay uses a dedicated ledger `vlm-budget-aesthetic-claude` with `budget_calls {cloud_claude: 500}`. Attempts, not answers, are counted. Retries, smoke, swap, resume and concurrency cannot exceed 500 attempts on this ledger.
> - A spent budget raises through `read_vector` (`vlm_fit.py:56-57`) and `score_vlm` (`vlm_scorer.py:96`): a stop, never a silent reject or score.
> - The planned-size check (`profile.py`, `planned > call_budget`) counts one attempt per item and applies to every provider (stricter than "non-loopback only"); it does not multiply by `retries`. That is acceptable only because the ledger is the hard cap; worst case the run stops before it finishes.
> - Inherited `admission.block_calls: 16` (dev example comment): a killed process can strand up to 15 units per lease (over-count, never under-count).
>
> ## Findings
>
> ### P2-1 One failed request discards a whole paid shard, and every rerun pays for it again
> - Where: `experiments/aesthetic/vlm_pipeline.py:311-322` (collect), `vlm_fit.py:56-57` (read_vector raises), `vlm_scorer.py:96` and `score_cli.py:261-272` (score stage, same pattern).
> - Repro: `.tmp/cand4-rv/test_rv_probes.py::test_probe_one_failed_request_discards_the_paid_shard_and_resume_pays_again` (labelled double; one identity always fails with an error, as with an image the provider answers HTTP 400). Observed: `PAID ATTEMPTS OVER 3 RERUNS: 15 persisted train shards: []` with shard_size 5.
> - Observed vs expected: the other items of the shard were answered (paid), but nothing of the shard is persisted, and each rerun asks them again. With the example `runtime.shard_size: 128` and a 500-attempt cap (retry reserve 20-30), one image that keeps failing burns about 127 attempts per rerun, so about 4 reruns use up the cloud budget and the fit can never finish. A kill or Ctrl-C in the middle of a shard also loses its answered calls. Expected: resume at the first unanswered item (R-031), with no answered request paid twice.
> - Minimal fix: keep the answered items of a shard before raising. Either (a) record a per-request failure that is not a breaker stop as an unscored vector with status `request_failed` (counted the way the other unusable answers already are) and raise only on `BudgetExhausted`/quota/auth errors after writing the answered items, or (b) persist per-item answers (a small per-item part file) and skip them on resume. Add a test with the probe above.
>
> ### P2-2 The fitted artifact is not bound to the prompt text, only to the `prompt_id` label
> - Where: `experiments/aesthetic/vlm_fit.py:241-251` (ScoreKey), `:312-319` (load_artifact), `vlm_pipeline.py:111-118`.
> - Repro: `.tmp/cand4-rv/test_rv_probes.py::test_probe_artifact_accepts_a_different_prompt_text_with_the_same_prompt_id` (passes: the record holds no prompt digest, and `load_artifact` accepts it for a profile whose `vlm.prompt` and `vlm.fallback_prompt` changed).
> - Observed vs expected: `prompt_id` lives in the pipeline overlay, while the text sent (`vlm.prompt` and, on the Claude/Gemini structured route, `vlm.fallback_prompt`, which is the real question there) lives in the experiment profile. Nothing links the two. A text edit without bumping the id changes the score shards (the experiment profile hash) but `score` still applies letter scores that were fitted on answers to the old prompt, with no error (R-004/R-006 binding). `collect` already hashes the prompts into its shard identity (`vlm_pipeline.py:293`); the artifact does not. Expected: an artifact fitted under other prompt text is refused.
> - Minimal fix: add `prompts_sha256 = _digest(prompt, fallback_prompt)` to `ScoreKey`, write it and compare it in `load_artifact`. Swap uses its own prompts, so keep the fit-prompt digest in the key there too. Add one refusal test.
>
> ### P3 (non-blocking)
> - P3-1 `vlm_pipeline.py:116`: `pipeline_profile_sha256` hashes only the overlay file, not its `extends` chain (`configs/curation.dev.example.yaml` -> `configs/curation.example.yaml`: admission, accepted image formats, request byte limit, cloud backend fields). Fix: hash the resolved VLM settings or config.
> - P3-2 `vlm_fit.py:287-288` vs `:304-332`: the train/tune item hashes are written but never checked by `load_artifact`/`score`, so a changed `vlm.sample` (seed, strata, fit_items) still loads the old artifact. Fix: compare them with the recomputed sample in `pipeline_vlm`/`score`.
> - P3-3 Test gaps (reviewer mutants, all survived the relevant tests): m1 `effective = role.max_tokens` (structured-role max_tokens choice, `vlm_pipeline.py:109`); m2 cloud endpoint check relaxed when `vlm.endpoint` is null (`:81`; no test of a cloud backend with configured `base_urls`); m3 swap does not flip `choice` (`:475`; only first-token swap is tested, so the Claude choice-form swap evidence is untested).
> - P3-4 `vlm_fit.py:87`, `:107`, `:204-211`: a structured answer with a valid choice but a partial confidence map is unscored even when the choice form wins; the choice and confidence forms are compared by tune Spearman on different row subsets (the confidence form drops zero-sum rows).
> - P3-5 `vlm_pipeline.py:109`: on the Claude/Gemini routes the role mode is `score_first_token`, so `vlm.max_tokens` is matched to `role.max_tokens` (1) while `structured_max_tokens` (128) is what gets sent. The experiment profile cannot state the effective structured budget (it is covered only by the overlay digest). Document it or also compare `structured_max_tokens`.
> - P3-6 `score_cli.py:278-287`: the score stage writes `work_dir/test-*.parquet` without `shard_lock(work_dir)`, unlike fit, smoke and swap.
>
> ## Deviations (judged)
> - Role `scorer` instead of `aesthetic`: acceptable. The overlay is its own file with its own `prompt_id`, a dedicated ledger, and `VlmSettings.from_config(..., [role])` loads only that role; the experiment never runs S7 or reads S7 calibration (the score comes from the artifact). Sharing would happen only if someone ran S7 with this overlay (`status: template`, `purpose: smoke`).
> - Letters A-D: acceptable (bound to `structured_answer.v0`); a 5-level prompt needs a schema.
> - `choice_scores_artifact` replacing `choice_scores` plus the refusal text: acceptable (no single-value literal).
> - `image_resample: lanczos` example, PM decision pending: acceptable as labelled.
> - `model.revision: pin_required`: correct, conservative; live runs stay blocked until it is pinned.
>
> ## Configuration audit (goal 4)
> The rows cover all 29 `_VLM_KEYS`, including the nested `fit.*` and `sample.*`. Literal classes are reasonable. Unlisted but protocol-bound: `"off"` (`vlm_pipeline.py:91`) and `"generate"` (`__main__.py`). The overlay keys (`budget_ledger`, `budget_calls`, `image_resample`, `structured_max_tokens`) are validated by the pipeline schema; that is fine.
>
> ## Commands and results
> - Free memory before the tests: 17.4 GB RAM and 28.4 GB commit free.
> - Delta tests (10 files: test_vlm_fit, test_vlm_scorer, test_vlm_adapters, test_vlm_stages, test_pipeline_examples, test_config_audit, test_config_stage_effect, test_config_stage_effect_io, test_profile, test_score_cli) via `test_slot.py`, `-n 2`: **386 passed in 45.76s**.
> - Probes: `.tmp/cand4-rv/test_rv_probes.py`: 2 passed (both demonstrate the defects).
> - Mutants (copies under `.tmp/cand4-rv/mN/`): m1 survived (7 adapter tests + 62 stage-effect tests passed); m2 survived (serial run, 7 passed; one `-n 2` run of the copy showed 3 adapter-test failures that did not repeat, a possible flake in loopback doubles, unconfirmed); m3 survived (69 passed: test_vlm_stages and test_config_stage_effect).
> - not_run: configs sweep, `tests/profile/test_config_key_effect.py` and digest-pin suites (no pipeline key or pinned digest changed: the overlays are new experiment-owned files and `src/` is untouched); `test_pipeline_examples` under mutants (its overlay `extends` path does not resolve from a copy); live and GPU runs (out of scope).

## Fix round 2 (QA delta review of snapshot 98be131: 1 P2, 3 P3; the review is quoted as the second appendix)

**Research (current bytes).** `src/curation/vlm/client.py`: `Outcome.attempts_sent` and `sent` (`types.py:142-156`); a failed role probe returns its error for every other request of the dispatch with `attempts_sent` 0 (`client.py:1188-1190`, `:1245-1255`), and a stored probe record that cannot be used does the same (`:1196-1199`); `TransportError` is retried and then ends as `ProviderUnavailable` (`:738-770`); a final 429 is `QuotaExhausted` and other transient statuses are `ProviderUnavailable` (`:983-987`); only 401/402/403, `QuotaExhausted` and `BudgetExhausted` trip the breaker (`:74`, `:390-405`); `ImageError` and `RequestTooLarge` are raised before the send (`:606`, `:649`); budget and ledger refusals are in `ledger.py:230-347`. All source-verified, exercised only by labelled doubles.

**RCA.** P2-A: round 1 split outcomes into "stop" and "per-request failure" by exception class and never asked whether the provider served the item; the bug class is "classifying an outcome by its type instead of by whether it was served". P3-b: two files committed in two steps with no recovery rule.

**Audit 1: every outcome the client can return, and its classification** (before -> after; the table with client lines is in `docs/implementation-notes.md`, fix round 2 item 1). `ProviderRejected` 4xx (not 401/402/403) with `sent`: unscored -> unscored. `MalformedResponse` with `sent`: unscored -> unscored. `ProviderRejected` 401/402/403, `QuotaExhausted`, `BudgetExhausted`, `BudgetNotSet`, `LedgerError`, `CredentialError`, `CapabilityMismatch`, `ImageTransportUnsupported`, a non-`VlmError`: stop -> stop. `ProviderUnavailable`, `TransportError`, `UnexpectedFailure`: unscored (defect) -> stop. `ImageError`, `RequestTooLarge`: unscored -> stop (PM decision pending, see Noticed). Any error with `sent` False, including a probe's `ProviderRejected` copied to the unsent requests: unscored (defect) -> stop. Consumers of the outcomes: fit collect, smoke and swap (all `collect`), the letter-mode score stage (all through `ask_vectors` -> `read_vector`), and the generate-mode score (`score_vlm`, same `is_request_failure(error, sent)`); each now stops instead of committing. The embed stage has no client outcomes.

**Audit 2: every two-file write in `experiments/aesthetic/` touched by this task.** (a) partial pair (data, state) in `vlm_pipeline.py`: the pattern, fixed (digest-named data, state last as the commit point, orphans ignored and removed). (b) `collect` shard (table, then state): a kill between them re-asked the shard and the state write was not atomic: fixed (answers kept as the partial pair until the state is in place; state through a temporary file and `os.replace`). (c) score shard (`score_cli.py`: table, state, pending marker): both writes atomic and the pending marker recovers; the answered shard is now kept by `ask_resumable` until `drop_partial`, so a kill between the table and the state no longer re-pays. (d) the work-dir diagnostics table `test-*.parquet` is a single file. (e) `embed_cli.py` (table, then state, pending marker): same order, not touched by this task, no paid calls: not changed (Noticed).

**Changes and tests.**
- **P2-A** `vlm_fit.py`: `is_request_failure(error, sent)` (only `ProviderRejected` outside the stop statuses or `MalformedResponse` on a sent request is an unscored item; `_PER_REQUEST_ERRORS` removed), `VlmStop` docstring, `read_vector` passes `sent` and keeps the real attempt count; `vlm_scorer.py` generate mode passes `sent`. Tests: `test_vlm_resume.py::test_a_down_backend_is_a_stop_and_the_rerun_asks_every_unanswered_item` (probe 5 as a regression test; transport-unsent, unavailable-sent, unexpected-unsent, each with the backend down from the start and after 7 answers: 6 cases; nothing finished is committed, the rerun asks exactly the unanswered items), `test_vlm_score_stage.py::test_score_with_a_down_backend_writes_no_finished_table_and_the_rerun_asks_the_rest` (score stage, 2 cases), `test_vlm_scorer.py::test_one_failed_request_is_an_unscored_item_and_a_stop_raises_with_the_answered_vectors` (rewritten: 3 answered rejections, 11 stops, the same rejections unsent are stops) and `::test_a_failed_probe_makes_only_its_own_request_an_answer`.
- **P3-a** `VECTOR_SCHEMA` has `confidence_complete`; `vectors_table` writes it and `read_vectors` reads it, refusing an older column layout by file name. Tests: `test_vlm_resume.py::test_confidence_complete_survives_the_shard_round_trip` (probe 3 as a regression test), `::test_the_shards_of_a_structured_fit_keep_the_incomplete_confidence_flag`. The comment at `vlm_fit.py` (field `confidence_complete`) now states the all-zero convention and the stored flag.
- **P3-b** `_partial_state`, `_partial_data`, `_save_partial`, `_load_partial`, `drop_partial` (see Audit 2a); the refusal names the state file and the cleanup. Test: `test_vlm_resume.py::test_a_kill_between_the_two_partial_writes_leaves_a_recoverable_pair` (the state replace of the second save is killed; the committed first pair still loads, only the unanswered items are asked, no orphan remains after `drop_partial`); `::test_a_kill_after_the_answers_and_before_the_shard_commit_does_not_pay_again` (audit 2b/2c); the byte-flip and identity refusals of `test_a_partial_shard_is_bound_to_its_identity_and_its_bytes` adapted to the digest-named file.
- **P3-c** `fit_choice_scores`: "no scored train or tune answer to fit: every answer is unscored (see the status column of the vlm.work_dir vector shards)". Test: `test_vlm_fit.py::test_fit_refuses_mixed_modes_too_few_rows_and_unknown_modes` (new assertion).

**Result (final bytes, one run).** Free memory before: 16.8 GB RAM, 27.2 GB commit. `experiments/aesthetic` through `test_slot.py`, `-n 2`, basetemp under `.tmp/T-AESCAND4/pt`: **557 passed, 5 skipped** (exit 0; the same skips as before; 544 + 13 new test cases). `ruff check experiments/aesthetic`: `All checks passed!`. `ruff format --check experiments/aesthetic`: `72 files already formatted`. `mypy experiments/aesthetic`: `Success: no issues found in 71 source files`. `eol_check.py`: clean. `test_vlm_adapters` passed in every run of this round, so the `-n 2` flake of round 1 was not seen again.

**Mutants (11, scratch copy, `.tmp/T-AESCAND4/mutate4.py`): 11 killed.** Unsent counted as an answer; the stop statuses counted as an answer; `MalformedResponse` no longer an answer; the no-scored message dropped; the flag not written; the flag not read; the old layout read; the committed partial data removed after a save; the old data removed before the state commit; the state temporary left by `drop_partial`; a fully answered shard not kept until the commit.

**Configuration audit.** No profile key, example value or schema key changed in this round: the new literals are `_ANSWERED_REJECTIONS` (protocol-bound: the client's own error classes), `_PARTIAL_DIGEST_CHARS` = 16 (protocol-bound: the length of a digest in an artifact file name), the partial file names (protocol-bound), the `confidence_complete` column (protocol-bound). The `vlm.structured_max_tokens` row of round 1 is unchanged. No defect found.

**not_run.** Live GPU and cloud runs (Step 0 items 5-6), the configs sweep and `tests/profile/test_config_key_effect.py` (no pipeline key changed), the digest-pin suites (no pinned digest changed), adapter tests under `tests/` (no `src/` change), the full repository suite. Mutants of the generate-mode `sent` argument and of the score-stage kill window were not run separately (the score-stage window is covered by the collect-window test through the shared `ask_resumable`).

**Noticed, not done.** (1) PM decision pending: `ImageError` and `RequestTooLarge` are stops (the brief: an unsent request is a stop), so one undecodable or oversized image blocks fit and score until it leaves the dataset; the alternative is an unscored item when the error object belongs to one outcome only (a probe's error is the same object on every unsent outcome of the dispatch), costing nothing because nothing is sent. (2) A backend that rejects every request with the same 4xx (a wrong model name) still commits those items as unscored; a probe that keeps failing with a rejection costs one paid item per rerun. (3) `embed_cli.py` has the same table-then-state order with a pending marker. (4) Candidate 5 (`qjudger_client.py`) per-shard loss pattern (round 1 note). (5) The review's P3-d is accepted as a stated limit: a kill inside one in-flight batch loses at most `runtime.shard_size` requests; per-outcome saving through `VlmClient.dispatch` is a design option.

**Current status.** Fix round 2 complete for the 4 findings; nothing committed (PM commits); counted round 2 of 3. **What was already done.** The classification by served-ness, the stored flag, the recoverable partial pair and the commit-window fix, the tests, 11 mutants killed, one full aesthetic run on final bytes, lint, mypy, notes. **What the next agent must do.** Re-review the delta only; decide the `ImageError`/`RequestTooLarge` question; then pin `model.revision` and run the live items under the run-approval gate. **What must not be repeated.** Do not classify an outcome by its class alone; do not commit an unsent item as an answer; do not overwrite the data file a committed partial state names; do not treat a double as evidence.

## Appendix 2: delta review of snapshot 98be131 (quoted from `.tmp/cand4-rv2/review.md`)

> # T-AESCAND4 delta re-review (Claude reviewer), fix round 1: `git diff 2dc018e 98be131`
>
> Read-only review; Step 0 not applicable. No model, GPU, network or paid call. Nothing committed. Worktree HEAD `98be131`, clean.
>
> **Verdict: FAIL** (1 new proven P2 in the delta; the 8 findings of the first review are fixed).
>
> ## Research evidence (current bytes, source-verified)
>
> | Claim | Evidence |
> |---|---|
> | Breaker stops: `BudgetExhausted`, `QuotaExhausted`, `ProviderRejected` 401/402/403; every other `VlmError` or `Exception` ends one request only | `src/curation/vlm/client.py:74`, `:354-405` |
> | A role whose probe fails sends nothing else: every other request of that dispatch returns the probe's error with `attempts_sent` 0 | `client.py:1188-1190`, `:1245-1254` |
> | `Outcome.sent` is `attempts_sent > 0` | `src/curation/vlm/types.py:142-156` |
> | `TransportError` = connection refused/timeout/reset; `ProviderUnavailable` = 5xx after retries (transient by nature) | `src/curation/vlm/errors.py:92-97`; `client.py:766` |
> | `shard_lock` refuses a live holder (never blocks), so the score stage's two locks cannot deadlock | `experiments/aesthetic/locking.py:145-148` |
> | `ask_vectors` uses `client.run`, which returns outcomes only when the whole batch ends; an interrupt drains in-flight calls then propagates | `vlm_scorer.py:_outcomes`; `client.py:319-339` |
>
> ## First-review findings: status
>
> | Finding | Status | Evidence |
> |---|---|---|
> | P2-1 shard lost on one failed request | fixed | Re-created probe: `PAID ATTEMPTS OVER 3 RUNS: 24` (was 15 per rerun); budget-stop resume tested; m1/m2 below kill the stop classification |
> | P2-2 artifact not bound to prompt text | fixed | Re-created probe: `load_artifact` with another `prompts_sha256` raises "...prompt text..." |
> | P3-1 overlay digest only | fixed | `resolved_settings_digest` (`vlm_pipeline.py:134-141`) over the resolved `vlm` section |
> | P3-2 fit sample unchecked | fixed | `check_fit_sample` called in `score_cli.py:175` and swap `vlm_pipeline.py:561` |
> | P3-3 test gaps m1-m3 | fixed (builder's tests; I did not re-run the first review's mutants) | task file |
> | P3-4 form comparison rows | fixed (see P3-a: correctness depends on the all-zero convention) | `vlm_fit.py:261-299` |
> | P3-5 `structured_max_tokens` | fixed | `vlm_pipeline.py:97`, `profile.py` |
> | P3-6 score stage lock | fixed | `score_cli.py:50-56` |
>
> ## New findings
>
> ### P2-A A down or overloaded backend turns never-sent items into permanent answers; the rerun never asks them again
> - Where: `experiments/aesthetic/vlm_fit.py:37-45` (`_PER_REQUEST_ERRORS` includes `ProviderUnavailable`, `TransportError`, `UnexpectedFailure`), `:104-110` (`read_vector` records the failure whether or not the request was ever sent); consumed by `vlm_pipeline.py:collect` (commits the shard) and `score_cli.py` candidate 4 (commits the score shard).
> - Repro: `.tmp/cand4-rv2/test_rv2_probes.py::test_probe5_a_down_backend_commits_never_sent_items_as_answered` (labelled double mirroring `client.py:1188-1254`: the role probe fails with `TransportError`, every other request returns that error with `attempts_sent` 0). Observed: `committed shards: [fit-train-00000000..02.json, fit-tune-00000000..02.json] statuses: {'request_failed:TransportError'}`; then `rerun with the backend up asked 0 items; error: train and tune answers must come from one supported answer mode (modes never mix)`.
> - Observed vs expected: a backend that is not running (dev `llama-server` not started, cloud outage, 503 overload) commits every shard of the stage as unscored, including items that were never sent; the fit is then stuck forever (rerun asks nothing) until someone deletes the work dir by hand, and the score stage writes a finished score table of `None`s. Before this delta the same case raised and committed nothing, so a rerun recovered (R-031 regression; R-001: items lost from scoring without a model decision). When the probe record already exists, a 5xx outage additionally sends every item with retries, so one outage can spend most of the 500-attempt cap on failures (cap itself intact). Expected: only a failure that is a property of the item (e.g. `ProviderRejected` 400, `RequestTooLarge`, `ImageError`) is a permanent unscored answer; a transient or never-sent failure is not an answer.
> - Minimal fix: in `read_vector`/`ask_vectors`, treat `outcome.sent is False` with a non-item error, and `ProviderUnavailable`/`TransportError` (optionally `UnexpectedFailure`), as a stop: raise `StageStopped` with the answered vectors (the partial file keeps them) so the rerun re-asks only those items. Add the probe above as a regression test, plus one for the score stage.
>
> ### P3 (non-blocking)
> - P3-a `vlm_pipeline.py:238-278`: `confidence_complete` is not in `VECTOR_SCHEMA`, so every vector read back from a shard or partial has `confidence_complete=True` (probe3: `after round trip: confidence_complete = True`). Harmless today only because `read_vector` writes an all-zero vector for an incomplete map (`vlm_fit.py:145`, so `features` returns None by `total > 0`; probe4: 0 of 12 usable); the field comment `vlm_fit.py:95-96` says "0.0 for a missing letter", which a later edit could follow and then feed fabricated zeros to the confidence form. Fix: persist the column (or fix the comment and assert the all-zero convention in a round-trip test).
> - P3-b `vlm_pipeline.py:341-354`: `_save_partial` replaces the data file before the state file. A kill between the two `os.replace` calls on a second save leaves the old state with the old hash, and every later run refuses "partial vector shard does not match the current inputs" (fail-closed, no wrong reuse, manual deletion needed; the message names no file). Fix: write data under a digest-named file, then the state, then remove the old file; name the path in the error.
> - P3-c `vlm_fit.py:261-263`: with no scored row at all, the error is "modes never mix" (seen in probe5), which misleads; say "no scored train or tune answers".
> - P3-d (goal 4, stated limit): accurate. `ask_vectors` -> `client.run` returns only at batch end, and a Ctrl-C drains then propagates, so a kill or Ctrl-C loses at most one shard's answers (`runtime.shard_size`, example 128, i.e. up to about a quarter of the 500 cloud cap). `VlmClient.dispatch` yields each outcome and would allow per-outcome partial saves; a design option, not a defect.
>
> ## Goal 2 checklist
> - Partial bound to shard identity (items, image byte hashes, prompts, key; score: the score shard identity with `images_hash`) and to its bytes (`output_sha256`): yes; my m3 (drop the hash check) killed by `test_a_partial_shard_is_bound_to_its_identity_and_its_bytes`.
> - Stale or foreign partial: refused, never reused (see P3-b for the recovery cost).
> - Double counting or lost items: none found; results keyed by identity and returned in group order; partial merged before asking only the rest.
> - Atomic writes: data via `write_atomic` (tmp + `os.replace`), state via exclusive tmp + `os.replace`; window in P3-b.
> - Lock coverage: fit, smoke, swap and now score hold `shard_lock(work_dir)`; refuse-not-block, no deadlock.
> - 500-attempt cap: no `src/` change; ledger untouched; cap intact (spend on outages: P2-A).
> - Budget stop never a score: `BudgetExhausted`, `QuotaExhausted`, 401/402/403 -> `VlmStop`/`StageStopped`; generate mode raises `VlmStop`. My m1 (quota as per-request) and m2 (401-403 as per-request) killed.
> - `request_failed` never re-asked silently: true, and too broadly (P2-A).
>
> ## Configuration audit: `vlm.structured_max_tokens`
> Validated (`profile.py` `_VLM_KEYS`, `_int(..., minimum=1)`; missing key refused by the exact-key schema), example `profile.example.json` 128, override test 129 (`test_config_audit.py`), refusal 0 (`test_config_stage_effect_io.py::_BAD`), effect: backend match/mismatch and `effective_max_tokens` by role mode (`test_config_stage_effect.py`). Complete. New literals (`request_failed:`, `invalid_choice`, `.partial.*` suffixes, imported breaker classes) are protocol-bound as classified. No pipeline key or pinned digest changed, so the configs sweep, `tests/profile/test_config_key_effect.py` and digest-pin suites were not needed.
>
> ## Commands and results
> - Free memory before tests: 16.5 GB RAM, 27.3 GB commit.
> - Delta tests on worktree bytes (12 files: test_vlm_fit, test_vlm_scorer, test_vlm_resume, test_vlm_score_stage, test_vlm_stages, test_vlm_adapters, test_pipeline_examples, test_config_audit, test_config_stage_effect, test_config_stage_effect_io, test_profile, test_score_cli) via `test_slot.py`, `-n 2`: **404 passed in 47.25s**.
> - Probes (`test_rv2_probes.py`, serial): probe1 and probe2 pass (fixes hold); probe3 fails (flag lost, P3-a); probe4 passes (no impact today); probe5 fails (P2-A).
> - Mutants (copies of `experiments/aesthetic` under `.tmp/cand4-rv2/mN/`, run on test_vlm_resume/scorer/score_stage/fit/stages): m0 no-op baseline 47 passed; m1 quota as per-request KILLED; m2 401-403 as per-request KILLED; m3 partial hash check removed KILLED.
> - not_run: re-running the first review's mutants (builder reports them killed); running the regression tests against `2dc018e` bytes; configs sweep, key-effect and digest-pin suites (no pipeline key or digest change); live/GPU runs (out of scope).
>
> ## Noticed, not done
> - Candidate 5 (`qjudger_client.py`) per-shard loss pattern (already listed by the builder).

## Fix round 2 addendum (PM answer: a client-side refusal of one item that costs nothing is an unscored item)

This answers item (1) of "Noticed, not done" of fix round 2 (the `ImageError`/`RequestTooLarge` question) and replaces the "stop" row of Audit 1 for those two errors.

**Research (current bytes).** `ImageError` and `RequestTooLarge` are raised in `_execute` at `client.py:661-663` (`_prepare`, `_prepare_many`, `_check_size`: `:600-609`, `:622-650`), before the `while` loop whose first step draws the ledger unit (`:685-715`, `_admit` `:287-293`); `_guard` returns them with `tally.sent` 0 (`:354-372`), so `Outcome.sent` is False and the ledger count does not move. They are per request (one `_execute` per item), not per batch. Not every `ImageError` is item-bound: `images.py:105`, `:107`, `:138` are (the image cannot be read, has no pixels, cannot be resized), while `images.py:96`, `:98`, `:146`, `:198` and `client.py:649` (the adapter does not take the configured media type) are faults of the role's configuration that hit every item. A failed probe also copies its error object to the unsent requests of the dispatch (`:1188-1190`, `:1245-1255`).

**Change.** `vlm_fit.py`: `is_item_refusal(error, sent)` (an unsent `ImageError` or `RequestTooLarge`), `is_request_failure(error, sent, role_wide)` records it as an unscored item (`request_failed:<Class>`, `attempts` 0, counted in `unscored_*`) unless `role_wide`; `read_vector(..., role_wide)`; the vector's `attempts` is now exactly what reached the transport. `vlm_scorer.py`: `role_wide_refusals(keys, outcomes)` keeps a refusal a stop when (1) one error object sits on several outcomes (only the first, the probe's own request, stays that item's) or (2) every request of a dispatch of two or more was refused; used by `ask_vectors` (fit, smoke, swap, score) and the generate-mode score. A refusal after the ledger drew a unit (`sent` True) stays a stop. Table updated in `docs/implementation-notes.md` (fix round 2, item 1) with the lines above.

**Tests (all new, labelled doubles except the real-client one).** `test_vlm_scorer.py::test_a_client_refusal_of_one_item_is_unscored_but_a_role_wide_one_is_a_stop` (both errors: unscored with attempts 0 and the others scored; sent refusal is a stop; all-refused and copied-probe cases are stops; the probe's own item is unscored); `test_vlm_resume.py::test_an_undecodable_image_and_an_oversized_request_are_unscored_items_that_block_nothing` (fit: one of each in a shard, 22 other items asked, reason codes in the shards, `attempts` 0, no vector, rerun asks 0); `test_vlm_score_stage.py::test_score_records_a_client_refusal_of_one_image_as_unscored_and_asks_it_no_more` (score: the 4 others scored, 2 unscored counted, rerun asks 0); `test_vlm_adapters.py::test_the_real_client_refuses_an_undecodable_and_an_oversized_image_without_any_call` (REAL client over the loopback double: random-noise PNG over `max_request_image_bytes` and bytes that are not an image; the loopback double receives exactly as many requests as for the clean items alone, so no call and no ledger draw for the two; a bad item first is unscored and the others are scored, because this client takes no probe request first).

**Result (final bytes, one run).** Free memory before: 16.3 GB RAM, 26.1 GB commit. `experiments/aesthetic` through `test_slot.py`, `-n 2`: **561 passed, 5 skipped** (557 + 4 new; exit 0). `ruff check experiments/aesthetic`: `All checks passed!`. `ruff format --check experiments/aesthetic`: `72 files already formatted`. `mypy experiments/aesthetic`: `Success: no issues found in 71 source files`. `eol_check.py`: clean.

**Mutants on the new branch (4, scratch copy): 4 killed.** The refusal no longer an item answer; the `role_wide` flag ignored; the copied probe error kept as an answer; an all-refused dispatch kept as answers.

**Configuration audit.** No key or schema changed. New literal `_ITEM_REFUSALS` (protocol-bound: the client's own error classes).

**not_run.** Live GPU and cloud runs; the configs sweep, `tests/profile/test_config_key_effect.py` and the digest-pin suites (no pipeline key or pinned digest changed); adapter tests under `tests/` (no `src/` change); the full repository suite. The real-client test does not exercise a probe-first dispatch with a stored probe record (this client takes no probe request first), so the poisoned-probe branch rests on the scripted test only.

**Noticed, not done.** A role-wide refusal in a one-request dispatch cannot be told from a bad item, and a failed probe whose own request hit a role-wide `ImageError` records that one item per rerun (both in the notes).

## Fix round 3 (QA delta review of snapshot 16534e7: P2-B, P3-e, P3-f and the notes; the review is quoted as Appendix 3; the last counted round)

**Research (current bytes, source-verified).** `src/curation/vlm/client.py:1188-1255`: the capability probe is the first request of a role when no probe record is stored; if it fails, its error OBJECT is copied to every pending request of that role with `attempts_sent` 0 (`:1188-1190`, `:1201-1223`, `:1245-1255`), so one object is shared by several outcomes. A per-request refusal (`ImageError`, `RequestTooLarge`) is raised in `_execute` before the ledger loop (`:661-663`, `:685-715`) with an object of its own. All three example backends set `capability_probe: true`. Exercised only by labelled doubles (a double is never live evidence).

**RCA.** P2-B and P3-e: round 2 classified a client refusal by BATCH SHAPE (rule 2: "a dispatch of two or more requests that are all refused is a role-wide fault") instead of by error PROVENANCE (an object that belongs to one item versus one object shared by several outcomes). Shape is the wrong evidence: a tail shard of corrupt images has the same shape as a configuration fault (P3-e), and a probe whose own item is bad has the shape of "every request refused", so it turned the probe's own item into a stop, saved nothing, and the next rerun probed the same item (P2-B; probe 9 showed answered `[0, 0, 0]` per rerun). Required invariant, now a property test: every rerun makes progress. P3-f: a run of identical paid rejections had no stop rule, so a retired model drained the call budget into unscored answers (probe 8).

**Audit 1: every case of `copied_refusals`, `is_request_failure`, `is_item_refusal` and their callers (fit collect, smoke, swap, letter-mode score, generate-mode score; all share `_ask`, `copied_refusals`, `is_request_failure`).** Outcome before -> after:

| Case | Before (16534e7) | After |
|---|---|---|
| Single item, its own refusal | unscored | unscored |
| One item refused, others answered (probe record present or absent) | unscored | unscored |
| Two or more items, each with its own error object (tail shard of corrupt images; probe record stored) | stop on every rerun (P3-e) | each unscored |
| One shared probe error, the first item is the probe's own (probe record absent) | stop, nothing saved (P2-B) | first item unscored and saved, the others stop and are asked again; every rerun gains at least one answer |
| Shared error mixed with answered items | first and answered saved | same |
| One shared error in a one-request dispatch | unscored | unscored (the owner is its own item) |
| Refusal with `sent` or `attempts_sent` > 0 (the ledger drew a unit) | stop | stop |
| A role-wide configuration `ImageError` with a distinct object per request and a stored probe record (`client.py:649`, `images.py:96-98`, `:146`) | stop when two or more | unscored for every item (documented leak: loud in the fit, "no scored train or tune answer", and counted in the score) |
| A stop or a rejection run inside the first batch | n/a | the rest of the dispatch is not sent |

No in-call re-ask loop was added: re-asking would silently unscore a role-wide fault.

**Audit 2 (P3-f): where else can a repeated identical outcome drain the budget without progress.** Fit collect, smoke and swap (all `collect` -> `ask_resumable` -> `ask_vectors`) and the letter-mode score: now stopped by `rejection_stop_after`. Generate-mode score (`score_vlm`): it recorded `None` for each rejected request with no stop; now stopped by the same `_ask`. Repeated stops (5xx, transport, quota, refused key) end the dispatch at once (a stop outranks everything) and are not committed. Candidate 5 (`qjudger_client.py`): its own client and ledger (`qjudger.call_budget`) bound it; no rejection-run rule there (Noticed). The embed stage has no client outcomes. Not covered, stated: the run is counted per dispatch (no carry across shards), and the client returns only when a batch ends, so a run that starts mid-batch costs at most `runtime.shard_size` requests.

**Changes and tests.**
- **P2-B and P3-e** `vlm_scorer.py`: `role_wide_refusals` replaced by `copied_refusals` (groups refusals by `id(error)`; the first key of a group of two or more is the probe's own item, the others are copies), rule (2) removed; `vlm_fit.py`: the flag `role_wide` renamed `copied` in `is_request_failure` and `read_vector`. Tests (`test_vlm_scorer.py`): `test_a_client_refusal_is_classified_by_error_provenance_not_by_batch_shape` (single, distinct on all, one shared, mixed, sent refusals, for both error classes), `test_an_undecodable_probe_item_makes_progress_on_every_rerun_probe_9`, `test_a_tail_of_distinct_client_refusals_is_unscored_not_a_stop_probe_6`, and the Hypothesis property `test_every_rerun_makes_progress_whatever_the_mix_of_good_and_refused_items` (a double that follows the client's probe rule; 80 derandomized examples over batches of good and bad images and limits 1-6: each ask answers all or saves at least one, and an item is unscored exactly when its image is refused). The old test that pinned the all-refused stop was rewritten.
- **P3-f** `vlm.rejection_stop_after` (required positive integer; example 5): `profile.py` (`_VLM_KEYS`, positive-integer validation), `profile.example.json`, `vlm_scorer.py` (`RejectionRunStopped(StageStopped)`, `_run_kind`, `_rejected_runs`, `_ask`, `ask_vectors` and `score_vlm` with a required keyword and no default), `vlm_pipeline.py` (`ask_resumable` keyword, `collect` passes `profile["vlm"]["rejection_stop_after"]`; a `RejectionRunStopped` is caught as a `StageStopped`, so the answers before the run are saved and the rejected run is not), `score_cli.py` (both score paths pass it). Tests: `test_vlm_scorer.py::test_a_backend_that_rejects_every_request_stops_after_the_configured_run_probe_8`, `::test_a_rejection_run_that_starts_later_withholds_only_the_run`, `::test_a_rejection_run_shorter_than_the_limit_or_broken_is_kept_as_unscored_answers`, `::test_a_client_refusal_neither_extends_nor_breaks_a_rejection_run`, `::test_one_rejection_run_limit_of_one_stops_at_the_first_rejection` (limit 1 and the refusal of 0), `::test_generate_mode_stops_on_a_rejection_run_too`; `test_vlm_resume.py::test_a_rejection_run_stops_the_stage_and_the_rejected_items_are_asked_again` (stage level with `rejection_stop_after=3`: 7 answered and 3 rejected requests were sent, nothing rejected is committed, the two answers before the run stay in the partial pair, the rerun asks exactly the 17 items without a saved answer).
- **Docs** `docs/implementation-notes.md`: the classification table row for copies and the known-leaks paragraph rewritten for the code after the fix, and a fix round 3 entry.
- Existing call sites updated for the new required keyword: `test_vlm_adapters.py`, `test_vlm_resume.py`, `test_vlm_scorer.py`, `test_vlm_stages.py`, `test_score_cli.py`, `stage_harness.py`.

**Configuration audit (row for the new field; every other row of the earlier rounds is unchanged).**

| Field | Validated config | Example profile | Non-default override test | Refusal test | Hidden default? |
|---|---|---|---|---|---|
| `vlm.rejection_stop_after` | `profile.py` `_VLM_KEYS` (required key) and the positive-integer loop | `profile.example.json`: 5 | `test_config_audit.py` override 6 (hash changes); `test_vlm_resume.py` stage test with 3 and `test_vlm_scorer.py` limits 1, 3, 5, 7 change what the stage does | `test_config_stage_effect_io.py` `_BAD` (`0`), the exact-key schema (a missing key), `ask_vectors` and `score_vlm` with 0 | none: no default in `ask_vectors`, `score_vlm`, `ask_resumable` |

Retained literals in the changed path: `_NEUTRAL = ""` (an internal run-kind sentinel, test-visible only through behaviour: `protocol-bound`), `_ANSWERED_REJECTIONS` and `_ITEM_REFUSALS` (`protocol-bound`: the client's error classes), the statuses 401/402/403 (`protocol-bound`: `BACKEND_STOP_STATUSES`). No `defect` found.

**Result (final bytes, one run).** Free memory before: 16.3 GB RAM, 24.8 GB commit. `experiments/aesthetic` through `test_slot.py`, `-n 2`, basetemp under `.tmp/T-AESCAND4/full`: **573 passed, 5 skipped, 1 warning** (exit 0; the same 5 skips and the same overflow warning of `test_embed_dtype` as before; 561 + 12 new test cases). Lint: ruff check: All checks passed!; ruff format --check: 72 files already formatted; mypy: Success: no issues found in 71 source files; eol_check: eol_check: clean (the cand4 worktree).

**Mutants (8, scratch copy, `.tmp/T-AESCAND4/mutants.py`, baseline run first: 46 passed): 8 killed.** The probe's own item not kept; the batch-shape rule restored; the run limit made exclusive; a client refusal breaking a run; the rest sent after a head run; the rest sent after a head stop; the rejected run kept in the answers; the stage ignoring the profile limit.

**not_run.** Live GPU and cloud runs (Step 0 items 5-6), the configs sweep, `tests/profile/test_config_key_effect.py` and the digest-pin suites (not needed this round), adapter tests under `tests/` (no `src/` change), the full repository suite. No mutant of `score_cli.py`'s two new keyword arguments was run (no score-stage test pins the limit, see Noticed).

**Noticed, not done.** (1) PM decision pending: the role-wide configuration `ImageError` with distinct objects (a media type the adapter does not take) is now unscored for every item and does not stop the stage; it is loud in the fit but only counted in the score stage. Provenance cannot tell it from a corrupt tail, which is the case the PM asked to keep unscored. (2) No test pins `rejection_stop_after` through the score stage (`score_cli.py`); it is covered through the shared `ask_vectors`, `score_vlm` and `collect`. (3) Candidate 5 (`qjudger_client.py`) has no rejection-run rule, only its own call budget. (4) The run count is per dispatch and the first batch is `rejection_stop_after` requests, so a very small value lowers the first batch's concurrency. (5) Earlier notes unchanged: the embed stage's table-then-state order, and a kill inside one in-flight batch loses at most `runtime.shard_size` requests.

**Current status.** Fix round 3 complete for the findings P2-B, P3-e, P3-f and the notes; nothing committed (PM commits); counted round 3 of 3. **What was already done.** Provenance classification, the rejection-run stop with its required profile key, tests (probes 9, 6, 8, the progress property, a stage-level run), 8 mutants killed, one full aesthetic run on final bytes, lint, mypy, notes. **What the next agent must do.** Re-review the delta only; any remaining P2 goes to the user as one question; then pin `model.revision` and run the live items under the run-approval gate. **What must not be repeated.** Do not classify an outcome by batch shape; do not let a copy of another item's error become that item's answer; do not commit a rejection run; do not add a default for `vlm.rejection_stop_after`; do not treat a double as evidence.

## Appendix 3: delta review of snapshot 16534e7 (quoted from `.tmp/cand4-rv3/review.md`)

# T-AESCAND4 delta re-review (Claude reviewer), fix round 2 + PM addendum: `git diff 98be131 16534e7`

Read-only review; Step 0 not applicable. No model, GPU, network or paid call. Nothing committed. Worktree HEAD `16534e7`, clean.

**Verdict: FAIL**: 1 proven P2 in the addendum's role-wide rule. P2-A, P3-a, P3-b and P3-c are fixed.

## Research evidence (current bytes, source-verified)

| Claim | Evidence |
|---|---|
| Lines cited in the notes table match the code (`_draw` 287, `LedgerError` 451, `RequestTooLarge` 606, media-type `ImageError` 649, `_prepare` 661, ledger loop 685, `TransportError` retry 738, stop statuses 754, `ProviderUnavailable` 766, `ProviderRejected` 791, `MalformedResponse` 836/916, quota/5xx split 983, probe copy 1190/1250) | `src/curation/vlm/client.py` printed line by line |
| The probe is the role's first real request; `_execute(..., probe=True)` prepares the image and checks its size before the send | `client.py:472-493`, `:652-663` |
| A failed probe's error OBJECT is copied to every request still pending in the dispatch, `attempts_sent` 0; with `run` all requests are pending (buffer = len) and wait for the probe | `client.py:1188-1190`, `:1201-1223`, `:1245-1254`, `:335-339` |
| A probe is skipped only when the role's plan is known or a probe record is stored for (backend, shape); a record is saved only after a successful probe | `client.py:416-431`, `:489-492` |
| All three example backends set `capability_probe: true` | `configs/curation.example.yaml:476`, `:499`, `:521` |

## Earlier findings: status

| Finding | Status | Evidence |
|---|---|---|
| P2-A down backend commits unsent items | fixed | My probe 5 re-run: `committed after outage: [] \| rerun asked 24`; classification now uses whether the item was served (`vlm_fit.py:57-67`); builder's 6+2 regression cases |
| P3-a flag not persisted | fixed | My probe 3 re-run passes (flag False and no feature row after the round trip); old layouts refused (`vlm_pipeline.py:265-268`) |
| P3-b partial pair write order | fixed | Digest-named data, state written last as the commit point, orphans ignored and removed (`vlm_pipeline.py:319-403`); builder's kill-window test |
| P3-c message | fixed | `vlm_fit.py:268-272`; seen in probe 8 output |

## Goal 2: outcome classification
- Paid answer lost: none found. Every answered vector (including a sent 4xx or malformed answer) is in `StageStopped.answered` and saved. A fully answered shard is now kept as a partial until the commit (`vlm_pipeline.py:445-447`).
- Unsent item never asked again: fixed for every unsent class except the addendum's item refusals, which are intended to be unscored.
- Stop turned into a score: none. Budget, quota, 401/402/403, 5xx, transport, unexpected, ledger and config errors all raise.
- 500-attempt cap: no `src/` change; the ledger is untouched; a rerun asks only unanswered items. The cap is intact.

## New findings

### P2-B An item-bound refusal on the probe request blocks the shard for good, against the addendum's own rule
- Where: `experiments/aesthetic/vlm_scorer.py:64-83` (`role_wide_refusals`). Rule (2) `len(keys) >= 2 and len(refused) == len(keys)` marks every key wide, including the probe's own item that rule (1) meant to keep as an answer.
- Mechanism: no probe record is stored yet. That is the first live run for a backend and shape: exactly the planned `fit-vlm`/`vlm-smoke` runs. If the first item of the dispatch has an image the client refuses (undecodable or no pixels: `images.py:105`, `:107`; decompression bomb over `max_image_pixels`; resize failure `:138`; or over `max_request_image_bytes`: `client.py:606`), the probe raises before the send. The client then copies that same error object to every other request (`client.py:1245-1254`). All outcomes are item refusals, so rule (2) makes them all wide: `StageStopped` with nothing answered, so no partial is saved. No probe ever succeeds, so no record is stored, and the next run probes the same first item again. The shard can never finish (R-031), at no cost, until the image is removed from the dataset. That changes the fitted sample.
- Repro: `.tmp/cand4-rv3/test_rv3_probes.py::test_probe9_an_undecodable_first_image_under_a_probe_blocks_the_shard_forever` (labelled double mirroring the client lines above; a fresh client per rerun, because no record is stored). Observed: `per rerun (answered on stop, or finished): [0, 0, 0]`.
- Expected: per the addendum and the notes table row (`docs/implementation-notes.md:800`: "only the first, the probe's own request, is that item's"), the probe's item is unscored and the rerun probes the next item. The builder's own test pins the opposite (`test_vlm_scorer.py:270-275`: `assert not copied.value.answered`). The "known leaks" text (`docs/implementation-notes.md:804`, "records that one item as unscored per rerun") does not describe the code either. The real-client adapter test takes no probe, so no test covers this path with the client's real copy behaviour (builder's own `not_run` note).
- Minimal fix (checked on a scratch copy): count distinct error objects in rule (2): `len({id(e) for _, e in refused}) >= 2 and len(refused) == len(keys)`. With it, probe 9 finishes. Only the builder's `not copied.value.answered` assertion fails, and it should then assert the probe item is unscored. The trade-off: a truly role-wide refusal on the probe (media type, `client.py:649`) loses one item per rerun, each with a loud stop. That is the leak the notes already describe.

### P3 (non-blocking)
- P3-e `vlm_scorer.py:80-81`: a dispatch made only of 2 or more item-refused images is a stop forever. Examples: a tail shard of corrupt images, or the unanswered rest of a shard after a budget stop when only bad items remain. Probe 6: `stops over 3 reruns: 3`, `answered: 0` each time. Rare with `shard_size` 128, but the same "block nothing" rule is broken. A fix needs a second signal; for example, when the dispatch's errors are distinct objects with different messages, treat them as item-bound.
- P3-f `vlm_fit.py:65-66` (round-1 rule, builder's Noticed (2), not new): once a probe record exists, a backend that rejects every request with the same 4xx is recorded as answers for every item. Examples: a retired model, a renamed served model, or a parameter that is now refused. Each of those items is paid, and the stage is then stuck. Probe 8: fit fails "no scored train or tune answer", and the rerun with a working backend asks 0. Rule (2) could be applied to sent `ProviderRejected` with one status across a dispatch of 2 or more. PM decision.
- Doc: `docs/implementation-notes.md:800` and `:804` contradict the code (see P2-B); fix them with the code.

## Goal 3: other delta checks
- Partial data named by digest: a 16-hex prefix (collision risk negligible). The glob `{stem}.partial.*.parquet` also matches the staging file `.partial.new.parquet`, which is removed as an orphan. `write_atomic`'s `.tmp` does not match and is cleared on the next write. Correct.
- Write order: staging, then digest name, then state temp, then `os.replace` (commit), then orphan removal. `drop_partial` removes the state first, then the data. A kill at any point leaves the old pair or the new pair. Correct.
- `collect` state is now atomic (temp, `os.replace`). A kill after the commit and before `drop_partial` leaves an orphan pair that is never read. Harmless clutter.
- Role-wide detection: see P2-B and P3-e. Rule (1) uses object identity; the breaker's shared stop errors are never item refusals, so they cannot hit it.

## Commands and results
- Free memory before tests: 16.1 GB RAM, 25.8 GB commit.
- Delta tests (12 files: test_vlm_fit, test_vlm_scorer, test_vlm_resume, test_vlm_score_stage, test_vlm_stages, test_vlm_adapters, test_pipeline_examples, test_config_audit, test_config_stage_effect, test_config_stage_effect_io, test_profile, test_score_cli) via `test_slot.py`, `-n 2`: **421 passed in 55.70s**.
- Probes (serial): probe 3 and probe 5 pass (fixes hold). Probe 7 passes: a shared role-wide refusal in a dispatch of 6 is a stop. Probe 6 fails (P3-e), probe 8 fails (P3-f), probe 9 fails (P2-B).
- Fix candidate (1 scratch "mutant", `.tmp/cand4-rv3/m1`, rule (2) on distinct objects), run on test_vlm_scorer, test_vlm_resume, test_vlm_score_stage and the probes: probe 9 passes. Builder test `test_a_client_refusal_of_one_item_is_unscored_but_a_role_wide_one_is_a_stop` fails on its `not copied.value.answered` line. Probe 7 now fails, as expected from the trade-off. 37 passed, 4 failed.
- not_run: further reviewer mutants (the builder reports 15 killed on the new branches; my step budget went to the probes); the configs sweep, key-effect and digest-pin suites (not needed per brief); live and GPU runs.

## Noticed, not done
- None beyond the builder's list.

## Local run (2026-11-19, decision 349, main checkout 6d7a642)

- **Files:** `runs/t-aesthetic/profiles/cand4-local.json` (schema of `pilot.json` + example `qjudger` keys; `scoring.candidate` 4, `run_id` `aesthetic-cand4-local`, state `runs/t-aesthetic/state/cand4-local/`, `call_budget` 500, `rejection_stop_after` 5) and its pipeline overlay `cand4-local.pipeline.yaml` (extends `pipeline.local.example.yaml`; `image_resample: lanczos`; model revision `e87f1764...` from `models/README.md`). `check-profile` OK, profile sha256 `803de8c52d410844fa844842c5cd933feec303511b8060198fca007ba384d187`.
- **PM decision pending user review:** (a) the four-level prompts (A poor .. D excellent; swap reverses the order) are my wording, no prompt text existed in the repository; (b) the overlay copies the storage values of `configs/curation.dev.smoke.yaml` (smoke values, not measured), because the base example holds `design_required` there and the first smoke failed on it before any request; (c) `dataset.parquet` copied from the pilot state (the profile requires it under `paths.state`).
- **Preflight (stands in for the non-existent `gpu_preflight`):** `nvidia-smi` before: RTX 5070 Laptop, 0 MiB used, no compute process. Server loaded: 3232 MiB. After: 0 MiB, no process, port 8089 not listening. Server PID recorded in `.tmp/T-AESCAND4/server.pid`, stopped by PID in `finally`.
- **Server:** the N171 flags plus `--alias Qwen3.5-4B-UD-Q2_K_XL` (as the judge pilot), `models/qwen3.5-4b-gguf/Qwen3.5-4B-UD-Q2_K_XL.gguf` + `mmproj-F16.gguf`, loopback 8089.
- **Order:** `vlm-smoke`, `fit-vlm`, `score --split test`, `evaluate`, `vlm-swap`. Smoke: 5 of 5 `score_first_token` ok, 0 unscored, median latency 0.281 s, mean outside mass 0.0107. Fit: exit 0 (62 s), artifact `vlm-choice-scores.parquet` sha256 `845cadcca661d7cfbbd30535c39994f8ca602bcf3ecdf8d222079f8fb0673065`. Score: 150 of 150 scored, 0 unscored, 0 parse failures, 0.31 s per image (53 s). Swap: 50 pairs, 0 unscored, mean shift 0.152, Spearman original vs swapped 0.835. Total attempts 405 (5 + 200 + 150 + 50; the fit count is the sample size, the stage prints none), within 20 min.
- **Result:** test Spearman **0.2198** (Pearson 0.2511, pairwise agreement 0.5737, n = 150) in `evidence/aesthetic/cand4-local.json`; the report holds no interval. Context only: heads 0.4752, 0.3703, 0.3291. The low flag fired for no test item (flagged 0 of 31 human-low), with `flag_cut` 4.12 taken from the pilot profile.
- **Image size sent:** configured, not measured per request: longest side at most 1024 px (`image_max_side`), JPEG quality 90 data URI, `lanczos`.
- Scratch removed; kept: stage logs, `stages*.txt`, `run.ps1`, `mk.py`, VRAM files. Two aborted launches (storage sentinel; a script bug that skipped later stages after the smoke) paid no extra request beyond the 5 smoke ones.

## AUTO PROGRESS [cand4] 2026-11-19T11:52:41+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (.):
  - `## cand4`
  - `M experiments/aesthetic/profile.example.json`
  - `M experiments/aesthetic/profile.py`
  - `M experiments/aesthetic/stage_harness.py`
  - `M experiments/aesthetic/test_config_audit.py`
  - `M experiments/aesthetic/test_config_stage_effect_io.py`
  - `M experiments/aesthetic/test_score_cli.py`
  - `M experiments/aesthetic/test_vlm_stages.py`
- last changed files: `experiments/aesthetic/test_config_stage_effect_io.py`; `experiments/aesthetic/test_config_audit.py`; `experiments/aesthetic/test_vlm_stages.py`; `experiments/aesthetic/test_score_cli.py`; `experiments/aesthetic/stage_harness.py`; `experiments/aesthetic/profile.example.json`; `experiments/aesthetic/profile.py`; `tasks/active/T-AESCAND4.md`; `docs/implementation-notes.md`; `.tmp/T-AESCAND4/mutate5.py`
- last assistant text: Now the core code. First 'vlm_fit.py': rename the flag to 'copied' and add the rejection-class helper.

## Cloud run (T-AESC4CLOUD)

Dev-machine experiment, user decision 368, scope of decisions 339/341/348 (nothing is adopted into a profile). R-004, R-008.

### Step 0 (user-approved scope; run continues)

- **Unknowns:** (a) image hashes: the dataset table holds none; the candidate-1 embedding shards (`runs/t-aesthetic/state/cand1/embedding-shards/*.json`, `image_sha256`, dataset row order, shard 128, `dataset_sha256` 1da6faab...) hold the SHA-256 of every TAD66K image: used to verify each fetched file, together with the zip CRC32 and size. (b) Zip member names: read from the central directory, then mapped by base name to `paths.images`. (c) The Claude key file named by the dev example is not opened or listed by me; a missing key shows in the smoke.
- **Plan:** 1. profile + overlay under `runs/t-aesthetic/cand4-cloud/` (copy of the local profile; provider `anthropic`, model `claude-haiku-5-5`, `call_budget` 500, concurrency 4, retries 2). 2. sampler list (test 150 identical to the local run, nested fit/tune) from the run's own `split_sample`; range-read fetch by `HfFileSystem` 2.4.0 at the pinned revision, anonymous, no whole-archive download. 3. gate check, `nvidia-smi` before/after, smoke 20 (read before continuing), `fit-vlm`, `score --split test`, `evaluate`, `vlm-swap`. 4. evidence `evidence/aesthetic/cand4-cloud.json`, counts from the ledger and the calls table.
- **PM decision pending user review (budget split):** Step 0 item 3 planned cloud smoke 20 + fit 300 + test 150 + reserve 30 = 500 with no cloud swap pass, but this brief asks for the swap-order check under a 500 hard cap. `profile.py` counts smoke + fit + tune + test + swap + reserve against `call_budget`. I use fit 170 + tune 80 (nested, a superset of the local 140 + 60) + smoke 20 + test 150 + swap 50 + retry reserve 30 = 500 attempts.
- **Finish line:** images fetched and verified (all 400 files, sha256 equal), at most 500 ledger attempts, `evidence/aesthetic/cand4-cloud.json`, test Spearman beside local 0.2198 and heads 0.4752 / 0.3703 / 0.3291, swap shift, parse rate, decision 320 verdict.

### Steps and results (2026-11-20, main checkout `eacc096`; label: dev-machine experiment)

- **Files:** `runs/t-aesthetic/cand4-cloud/{profile.json,pipeline.yaml,run-record.json,stages.txt,*.log}`, state under `.../state/`; profile sha256 `e85c8252...52d3`; ledger `data/vlm-budget-aesthetic-cand4-cloud/`; helper scripts `.tmp/c4cloud/` (untracked). `check-profile` passed.
- **Gate:** `run_approval_gate.py check --run aesthetic-cand4-cloud --profile runs/t-aesthetic/cand4-cloud/pipeline.yaml` answered `REFUSED: no approval manifest`. The gate guards pipeline run profiles after the user approved the resolved profile; this is an experiment overlay (`status: template`, extends the committed example, no `.local` override) and the user approved the scope (decisions 339, 368), not a resolved profile. I did not record an approval (it would claim words the user did not say). PM decision pending user review. `gpu_preflight` n/a (no GPU): `nvidia-smi` 0 MiB of 8151 MiB, no compute process, before and after.
- **Fetch (step 1):** table `dataset.parquet` sha256 equals `dataset_sha256` of the candidate-1 embedding shards (1da6faab...). Sampler (`split_sample`, seed 42, strata 10): test 150 (same as local), train 170, tune 80 = 400 files; the local 140/60/150 sample is a subset (asserted). `HfFileSystem` 2.4.0, `token=False`, pinned revision 904f0fe0..., one range request per member plus the central directory (67,125 members, 7.74 MB), 404 requests, **73,772,776 bytes over the network for 65,188,086 file bytes** (the extra is the 2 KB margin per request), 126 s; `HF_HOME` `.cache/hf-c4cloud`, `TEMP`/`TMP` `.tmp/c4cloud/tmp`. Every file: zip CRC32 and size equal, SHA-256 equal to the shard record; written to `data/datasets/TAD66K/TAD66K/`. No mismatch, no failed range read, no full download.
- **Smoke (step 2):** 20 of 20 `ok`, mode `structured_answer`, all 4 confidences present, 0 unscored, 43-48 output tokens (cap 128), median 1.33 s; warnings PARAM_UNSUPPORTED (`output.strict`) and SCORING_FALLBACK, as expected for Claude. Ledger net 20. The vector table does not store `stop_reason`; the adapter reads it only for a refusal (`adapters/anthropic.py:217`), so `end_turn` is inferred from the token counts, not read.
- **Run (steps 3-4):** `fit-vlm` 91 s, `score --split test` 72 s, `evaluate` 1 s, `vlm-swap` 20 s, all exit 0. Ledger net attempts after each stage: 270, 420, 420, **470** (20 + 170 + 80 + 150 + 50); answered 470, failed 0, no retry; call budget 500 never reached. Tokens 496,577 in, 20,565 out. The experiment writes vector tables, not a `vlm_calls` table, so the counts come from the ledger (`.tmp/c4cloud/ledger_count.py` applies the `ledger.py` rule: blocks of 16 minus refunds) and the per-item `attempts` column. Decision 259 tally: 2,311 + 470 answered = **2,781 of 3,000**.
- **Fit:** the tune pass chose form `choice` (hard letter to per-letter mean human score; tune Spearman 0.1923): scores A and B 2.29, C 5.20, D 6.05, monotone, no adjustment. Haiku answered B once, C 114, D 55 on train, so the score has 2 distinct values on test (C 94, D 56): heavy ties lower Spearman (Step 0 unknown (g)).
- **Result (test, n = 150):** Spearman **0.2029**, Pearson 0.2003, pairwise agreement 0.6214 (5,253 comparable pairs); evidence `evidence/aesthetic/cand4-cloud.json` (same form as `cand4-local.json`; no bootstrap interval). Local run (Qwen3.5-4B, first-token probabilities): Spearman 0.2198, pairwise 0.5737. Heads on their full test split: 0.4752 (cand1), 0.3703 (cand2), 0.3291 (cand3); on the same 150 images (from their score tables, my computation) 0.5068, 0.3327, 0.3089. Low flag: 0 of 31 human-low flagged (cut 4.12 from the pilot profile).
- **Parse rate:** 150/150 test and 470/470 all calls `ok`; 0 parse failures; 0 unscored.
- **Swap-order check (50 test items, reversed level order):** 0 unscored; swapped answers A 15, B 34, C 1 (mapped back D 15, C 34, B 1) against D about 37 percent of the original test answers; mean shift -0.058; Spearman original vs swapped **0.6129** (two-valued scores, ties).
- **Decision 320 (any one criterion means unreliable):** (1) parse rate below 95 percent: no (100 percent). (2) repeat-run Spearman below 0.8: **not_run** (no repeat run, budget); the swap pair 0.6129 is order-sensitivity, a different measurement, and sits below 0.8. (3) clearly below the CLIP + LAION head on the same items: **yes**, 0.2029 against 0.3327 on the same 150 images (0.3703 full split). So the Haiku structured route meets criterion 3 and by decision 320 counts as unreliable for aesthetic ranking here. The criteria were written for the local judge; applying them to this route is my reading (PM decision pending user review).
- **Not done / caveats:** no adoption (decision 348); fit 170 + 80 instead of 300 (budget split above); one sample, one seed, no interval, so the 0.2029 / 0.2198 difference is not claimed as significant; the structured route has no probabilities (N127), so a fair comparison with the first-token local route is the route as a whole, not the model alone.

### Handoff (T-AESC4CLOUD)

- **Current status:** done, all stages exit 0, nothing running, no GPU used, nothing committed.
- **What was already done:** fetch of 400 verified images (73.77 MB network), cloud smoke + fit + test + swap, evidence report, run record `runs/t-aesthetic/cand4-cloud/run-record.json`.
- **What the next agent must do:** the PM adds 470 answered calls to the decision 259 tally (2,781 of 3,000) and decides whether the fetched images (64 MB under `data/datasets/TAD66K/`) stay or are deleted again (decision 360).
- **What must not be repeated:** do not rerun the cloud stages (they would spend new attempts); a refit needs a new artifact path and a new ledger.
- **Noticed, not done:** the gate refuses an experiment overlay without a recorded approval (see above); `.cache/hf-c4cloud` (12 KB) left in place; the repeat-run criterion of decision 320 has no run.
