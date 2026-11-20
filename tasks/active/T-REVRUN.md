# T-REVRUN: three defects of the agent review runner (found in the live Gemini review T-E2EREV)

Kind: code. R-IDs: R-034, R-007, R-031; decisions 72, 367, 372. Cwd: worktree `.tmp/worktrees/revrun` (branch revrun at `f85b751`).
Scope: `src/curation/review/`, `src/curation/cli/`, `src/curation/profile/`, the judge consumers, `configs/curation.example.yaml`, `contracts/schemas/profile.v0.schema.json` (generated), tests, `docs/execution.md`, `docs/run-guide.md`, this file. No live agent call, network, GPU, paid call; no `.secrets/`; no commit. Step budget about 60 tool calls. Trivial: no.
Dispatch policy read: `.agents/policy/PM_POLICY.md` (code path, section 4).

## Step 0

1. **Root causes and failure modes**
   - (1) `review-run` is a row of `docs/execution.md` and a key of `profile/reads.MODES`, but `compose.PROFILE_MODES` and `_CHAINS` have no entry, so `cli/main.py` refuses it as an unknown mode. Fix: a `_review_run` chain composing `AgentSettings.from_config`, `DecisionSettings`, `decision_inputs` and `run_review`; PROFILE_MODES refuses the sentinels of `review-run` and `decide` (the runner reads S8 settings through `DecisionSettings`). The report must become outcomes with exit codes: `failed` for a failed batch, `not_run` for an unanswered one, `done` when nothing is left. Failure modes: `ReviewRunError` (missing executable, damaged record) must be a `failed` outcome, not a traceback; `DecisionNotRun` is `not_run` as for the review chains; Ctrl-C must set the runner's `cancel`.
   - (2) `answer.extract` reads only `answer_key` of the envelope. Fix: `ProviderSettings.envelope` (required key, nullable) checked inside `answer.pick`, the one function the runner, the silver judge, the keyword judge and the concept pair judge (a `_KeywordRunner`) all call, so no consumer can skip it; a failure is an `AnswerError("envelope_*")`, i.e. a failed attempt retried per `retries`. Failure modes: provider prints no envelope (`answer_key` null with an envelope set is refused at load); status key absent (failed attempt, fail closed); status of another type than text; denied key absent (taken as "nothing denied", as `gemini-review.ps1:59` does; documented); a non-empty `denied` value of any type (failed); an envelope key colliding with `answer_key`.
   - (3) `resolve_executables` loops over every provider. Fix: only providers with `call_budget > 0` are resolved; the others are listed in `RunReport.skipped_providers`. Failure modes: `_argv` for a provider that has no resolved executable (a fallback path calling a budget-0 provider) must raise `ReviewRunError`, never `KeyError`; `_may_take` already needs `spent < call_budget`.
   - Retry loop that never ends: attempts stay bounded by `failures < retries + 1` and `spent < call_budget`; an envelope failure counts as a failure like any other `AnswerError`.
2. **Questions** (none blocking, decision 367): (a) `envelope` is a required key (like `answer_key`): existing layers with their own providers (`runs/e2elarge/held2-review-layer.yaml`) must add `envelope: null` or the agy block. Proposed: required, per AGENTS section 5 (no hidden default). (b) Profile merge behaviour: report only.
3. **Plan**: (1) settings + schema key + `pick`; (2) runner skip + report; (3) CLI mode; (4) example, docs; (5) tests, mutants, lint, mypy. Finish checks: the test sets of the brief green, ruff/mypy/LF clean, 3-8 mutants killed.

## Configuration impact

New key `review.agents.providers.<name>.envelope`: `null` or `{status_key, ok_values, denied_key}` (`status_key` text, `ok_values` non-empty list of texts, `denied_key` text or null). Validated by `AgentSettings._provider` and the profile model `_review_provider`; example row on `agy_example`; read by RV, SJ, KJ (`review.agents.providers.**`). It enters `config_hash` (an attempt records it). Existing keys: `call_budget` now also decides which executables are needed. New mode `review-run` in `compose.PROFILE_MODES` (no new value).

## Steps

- Step 1 (settings): `Envelope` and `ProviderSettings.envelope` (`agent_settings.py`), key in the profile model and the generated `profile.v0.schema.json` (`python -m curation.profile.export --write`, `--check` rc 0). Next: `pick`.
- Step 2 (answer): `answer.check_envelope`, `extract`/`pick` take the envelope as a required argument; the runner, silver and keyword judges (and the concept pair judge, a `_KeywordRunner`) pass `p.envelope`. Next: executables.
- Step 3 (executables): `resolve_executables` skips `call_budget` 0 (`RunReport.skipped_providers`), `_argv` refuses an unresolved provider. Next: CLI mode.
- Step 4 (mode): `compose._review_run`, `PROFILE_MODES["review-run"] = ("review-run", "decide")`, `Runners.review_run`, `outcome.from_review_run`. Next: example, docs.
- Step 5 (example, docs): `agy_example` is the live T-E2EREV entry with the envelope; `docs/execution.md`, `docs/run-guide.md`, `cli/main.py` docstring. Next: tests.
- Step 6 (tests): runner, settings, answer (Hypothesis), both judges, CLI mode, profile. Two failures of my own tests (batch order, a dotted override that merges into the example mapping) fixed.
- Step 7 (checks): below.

## Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| What does agy's envelope report? | `tools/agent-workflow/gemini-review.ps1:55-60` | raw | JSON with `status` (must be `SUCCESS`), `response`, `denied_actions` (any truthy element is a denial); an absent `denied_actions` is an empty list in that script | source-verified |
| Who reads an agent CLI's answer? | `grep pick(` in `src/` | raw | exactly `review/run.py`, `ground_truth/silver_judge.py`, `ground_truth/keyword_judge.py`; `concept_review.PairRunner` inherits `_KeywordRunner._judge` | source-verified |
| Which modes does the docs table name? | `docs/execution.md:15-26`, `profile/reads.MODES` | raw | score, fit, route, review-export, review-run, silver-judge, keyword-judge, decide, apply (+ `context-export`, `review-import` in the text) | source-verified |
| Claude and Codex envelope fields | none read | - | not verified here, so their example entries keep `envelope: null` (codex has no `answer_key`) | assumption (left unchecked) |

## Class audit

1. **Modes with no `_CHAINS` entry** (docs table and `reads.MODES`): `review-run` (fixed). `fit`: passed through by `cli/main.py`, intended. `apply`: separate script, refused with its own message, intended. `silver-judge`, `keyword-judge`: documented with their own commands `python -m curation.ground_truth silver-judge|keyword-judge` (`ground_truth/__main__.py`), never a `curate` mode: listed, not changed (docs now say so). `review-import` and `context-export` have chains but no `reads.MODES` key (they use `decide` / no keys): by design, not a gap.
2. **Consumers ignoring an envelope**: `silver_judge.py`, `keyword_judge.py`, `concept_review.PairRunner` (inherits the keyword `_judge`) had the same gap; fixed through the same setting, in the one function (`answer.pick`) with a required argument, so a new consumer cannot skip it. `process.run_child` has no other caller of an agent CLI.
3. **Executable resolution**: `resolve_executables` is called by `run_review`, `silver_judge`, `keyword_judge`, `concept_review.run_pair_judge`, all the same base method; nothing else calls `shutil.which` for a provider (`gpu_pass/devices.py` is `nvidia-smi`, unrelated). The silver/keyword `--plan-only` paths read budgets only.

## Pre-mortem of the new code

- Provider prints no envelope: output that is not an object fails `one_object` (`no_json`); an object without `status_key` is `envelope_status`; `envelope` with `answer_key: null` is refused at load.
- Status key absent or not text: `envelope_status`, fail closed. Denied key absent: treated as nothing denied (as `gemini-review.ps1`); a provider that stops printing `denied_actions` would hide a denial, which is why the example documents it. Open question 2 below.
- Retry loop that never ends: an envelope failure is an `AnswerError` like any other, counted in `failures[(batch, provider)]` against `retries + 1` and in `spent` against `call_budget`; test `an_envelope_failure_is_retried_per_retries_and_then_ends` shows 6 calls for retries 2 over 2 batches.
- Budget-0 provider reached by a fallback path: `_may_take` needs `spent < call_budget` (never true for 0); `_argv` now raises `ReviewRunError` instead of `KeyError` for a provider without a resolved executable; `finish()` reports a batch whose only eligible provider has budget 0 as `budget_spent` (`not_run`), not `failed`.
- A provider with budget above 0 whose budget is already spent from records still needs its executable (the records are read after the resolve); conservative, not a defect.
- Mode: `ReviewRunError` and any exception become a `failed` outcome (`run_steps`), `DecisionNotRun` a `not_run`; Ctrl-C reaches `dispatch`, which sets `cancel` for every child before the error leaves.

## Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| CLI envelope check | `review.agents.providers.<name>.envelope` = null or `{status_key, ok_values, denied_key}` | `AgentSettings._envelope`, profile model `_review_provider`, generated schema; required; needs `answer_key`; keys distinct; hash in `config_hash` | `agy_example` (live form), `claude_example`/`codex_example` null | override: `test_an_envelope_is_taken_from_the_profile`, `test_a_non_default_envelope_loads_and_reaches_the_runner_settings`, runner and both judges (`test_rvw_run`, `test_rvw_keyword_judge`, `test_rvw_silver_judge`); refusal: `test_a_bad_envelope_is_refused_naming_the_key` (settings, profile, CLI), missing key in `test_a_missing_value_is_refused_naming_the_key` and `test_t013c_profile` | configurable |
| which executables are needed | `review.agents.providers.<name>.call_budget` (existing) | `AgentSettings._provider` (int >= 0) | all example budgets 0 | override: `test_a_provider_with_no_budget_needs_no_executable...`; refusal: `test_a_provider_with_a_budget_still_needs_its_executable`, existing budget refusal tests | configurable |
| mode `review-run` | `compose.PROFILE_MODES`, `reads.MODES["review-run"]` | `Profile.check_mode` + `AgentSettings.from_config` before `Storage.open` | `curation.example.yaml` | `test_review_run_*` in `tests/cli/test_curate_modes.py` (settings reach the runner, exit codes 0/3/4, refusal exit 1) | protocol-bound |
| status/denied codes `envelope_status`, `envelope_denied` | none (attempt codes) | - | - | asserted in `test_rvw_answer`, `test_rvw_run` | protocol-bound |
| `--print-timeout 10m` in the example command | inside `command` | argument of agy; the example and the run guide entry both set `timeout_s` 660, above it | `agy_example` | none (argument of the CLI) | configurable (in the command) |

No retained literal added to source other than the attempt codes and the three key names of the `envelope` mapping (schema keys, protocol-bound); no provider, model or status text is named in source.

## Completion report

- **Work completed:** (1) `review-run` is a real `curate` mode; (2) per-provider `envelope` check in the single answer reader used by the runner and the silver, keyword and concept judges; (3) only providers with `call_budget` above 0 need an executable, the rest are listed as skipped.
- **Result and evidence:** pytest through `test_slot.py`, `-n 2`, basetemp under `.tmp/rr/`: `tests/review tests/cli` + profile sets (`test_t013c_profile`, `test_t022c_profile`, `test_t022d_profile`, `test_schema_export`, `test_config_key_effect`, `test_validation`): 1918 passed, 3 skipped; earlier wider run (`tests/profile` whole, ground_truth profile/silver/keyword/noise-pair suites, `test_s8_rootfree`, `test_fit_profile`, settings suites, `test_e2esrc_release`, `test_refitfix_overlay`, review runner and CLI modes): 2995 passed, 3 skipped. `ruff check src tests`: All checks passed; `ruff format --check` on the 22 changed Python files: 22 already formatted; bare `python -m mypy --platform win32` and `--platform linux`: Success, no issues in 589 source files; no CR in any changed file; `python -m curation.profile.export --dir contracts/schemas --check` rc 0. Mutants (scratch copy of `src/`, `-o pythonpath`): 10 of 10 killed (skipped envelope check, non-empty denied passes, budget-0 resolved, silver/keyword/runner ignore the envelope, envelope without `answer_key` accepted, no unresolved-executable guard, mode drops `decide` sentinels, case-folded status). The first mutant run was void (pyproject `pythonpath` took the worktree `src` first, all survived); rerun with the override, M10 first survived only because `-k` skipped its test: renamed it.
- **Important changes and reasons:** `pick(stdout, answer_key, validator, envelope)` takes the envelope as a required argument so no consumer can skip it; `envelope` is a required key (null allowed), like `answer_key`, per AGENTS section 5 (a missing field is refused; the upgrade hint names what to write). `agy_example` now carries the live-verified command (`{prompt_file}`, `answer_key: response`) because the old `answer_key: null` entry could not read agy's envelope at all. Digest-pin suites: no pinned input changed (the example profile is not a digest pin), none run.
- **Problems, risks and remaining work:** (a) `runs/e2elarge/held2-review-layer.yaml` and any other layer with its own provider entries must add `envelope: null` or the agy block, or it is refused with the upgrade hint. (b) `claude_example` has `envelope: null`: Claude's envelope fields were not verified here. (c) No live agent CLI was called; the agy envelope shape comes from `gemini-review.ps1`, not from a run of this code.

### Open questions for the PM
1. **Profile merge (reported, not changed):** a layer's `review.agents.providers` map adds to the example's providers instead of replacing them (the loader merges mappings key by key: also seen in `test_review_run_refuses_a_bad_envelope...`, where setting `envelope: {status_key: ...}` kept the example's other keys). Consequence: example providers with budget 0 ride along in every layer (now harmless: no executable needed, listed as skipped) and an unwanted example provider cannot be removed by a layer. Replacing would be a rule of the whole loader (design question).
2. Should an absent `denied_key` fail closed (like an absent status)? It follows `gemini-review.ps1` today; fail-closed would need agy to always print `denied_actions` (not verified).
3. T-024 and the second-judge storage stay as in T-E2EREV (not in scope).

## Handoff

- **Current status:** the three fixes are implemented and checked in the worktree `revrun` (uncommitted, nothing committed); the task file and the two docs are updated.
- **What was already done:** see Steps and Completion report; scratch `.tmp/rr` removed.
- **What the next agent must do:** the PM reviews (high-risk lifecycle path: process/runner untouched except the resolve and the answer reader), commits, and updates the e2elarge layer with `envelope`.
- **What must not be repeated:** do not rerun the mutant script with `PYTHONPATH` only (pyproject `pythonpath` wins; use `-o pythonpath=`); no live call is needed to retest.
- **Review (PM, 2026-11-20):** Gemini revrun-gem1 PASS; merged `1bb32ee`. Open P3s for a later batch: (1) the runner does not inspect a CLI's stderr, while `tools/agent-workflow/gemini-review.ps1:62` fails a reply whose stderr says "partial output" (a cut but schema-valid answer would pass): add an optional per-provider stderr refusal setting or accept it as a residual; (2) an absent `denied_key` counts as nothing denied (fail open, as the wrapper does) while an absent status fails closed: decide after checking whether agy always prints `denied_actions`; (3) layer `runs/e2elarge/held2-review-layer.yaml` (Git-ignored) needs `envelope` before its next use.
- **Noticed, not done:** `docs/stages/S8-policy.md:50` still describes `run_review` as "mode `review-run`" (now true; no edit needed); `concept_judge_cli.py` was not read beyond its imports.
