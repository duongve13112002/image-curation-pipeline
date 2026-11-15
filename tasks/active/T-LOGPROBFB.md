# T-LOGPROBFB: no-logprobs fallback for a cloud model that has none, and usage tokens per answer

Status: Step 0 written, waiting for PM approval. Worktree `.tmp/worktrees/tlogp`, branch `tlogp`, base `4f649d6`.
Requirements: R-006, R-008, R-030, R-031 (decisions 53, 54, 188, 237, 238). No runtime file is edited yet.
Template headings below follow `.agents/policy/AGENT_TASK_TEMPLATE.md`; Configuration impact is complete (proposed, pending approval).

## Step 0

### 1. Findings so far (source-verified in this tree, 17 reads; no provider call, no `.secrets/`)

**RCA defect 1 (Gemini 400 "Logprobs is not enabled for this model" ends as `REQUEST_REJECTED`).**
- Chain: `adapters/gemini.py:49` `supports_logprobs = True` (a static, per-API flag) -> `client.py:390` `_initial_plan` keeps `score_first_token` -> the request carries `responseLogprobs` and `logprobs` -> a 400 -> `client.py:650` `named_field` (`adapters/base.py:390`) looks for one wire field in `error.param`, `details[].fieldViolations`, then a whole-token occurrence of exactly one sent wire name in the message -> none found (the text names no field the way the client sent it) -> `client.py:661` raises `ProviderRejected` (final, counted, no refund) -> the role never reaches `_NoLogprobs`/`structured_answer`.
- The two fallback triggers exist only for (a) a 200 without logprobs (`client.py:744`) and (b) a 400 that names `logprobs.enabled` (`client.py:582`). A model that rejects the request with a message that names no field is a third way, and by design it cannot be matched on the text (AGENTS.md section 10, no hand-written rules on provider text).
- Root cause class: **"does this model return logprobs" is a provider fact per model, but the code holds it as one static boolean per adapter (per API) and otherwise discovers it by paying for a request.** To confirm in the first test step: replay the recorded text through `named_field` with the real Gemini wire names (a double, no network) to see which branch of the matcher it falls through (I read the matcher, not run it).
- Also: with `capability_probe: false` and a model without logprobs there is no fallback at all (`client.py:446` `_save_probe` and `_plan_for` skip the probe; a missing logprobs raises `CapabilityMismatch`). That is the same fact missing from the profile.

**Audit of the bug class: every place that decides "this backend has logprobs".**

| # | Place | What it decides | Problem |
|---|---|---|---|
| 1 | `adapters/openai_compatible.py:73` `supports_logprobs = True` | llama-server, vLLM, openai_generic: all True | A hosted OpenAI-style model that has none (or a vLLM build without them) pays one request to find out; a 200 without logprobs is caught at `client.py:744`, so it works but costs one call per role |
| 2 | `adapters/anthropic.py:62` `supports_logprobs = False` | goes straight to structured, zero waste | Correct for Messages API per N127 (no logprobs field on the pages read); stays a static adapter fact, but it must be consistent with the new profile value (see Q1) |
| 3 | `adapters/gemini.py:49` `True` | whole Gemini API | Defect 1: `gemini-3.1-flash-lite` rejects; the page does not say which models support them (below) |
| 4 | `client.py:384-392` `_initial_plan` | uses only the adapter flag | no per-model input |
| 5 | `client.py:367-382`, `422-443` `_needs_probe`/`_probe` | the probe is the first real request; falls back only on `_NoLogprobs` | covers 200-without-logprobs and 400-naming-field only |
| 6 | `client.py:582` and `:744` `_no_logprobs` | the two triggers | after the probe, a non-probe request raises `CapabilityMismatch` (never silently switches mode: correct) |
| 7 | `ledger` probe record (`load_probe`/`save_probe`, shape key) | a found fallback is stored, so it is paid once per role and shape | an unsupported model still pays the first request; a rejected probe stores nothing |
| 8 | `stage.py:277` `backend_identity` and `stage_answers.py` ask key | `capability_probe` enters the identity | the new profile value must enter it too (it changes what an answer means) |

Every way a model can lack logprobs: (a) the API has no field (Anthropic); (b) the API has the field, the model rejects it with a 400 that names the field (handled), (c) with a 400 that does not name it (defect 1), (d) a 200 that omits `logprobs` (handled by the 200 trigger, one wasted call), (e) a 200 with `logprobs: null` or an empty `content` (the adapter returns `entries None`: handled as (d); not tested here, I will check), (f) a gateway that silently drops the field (same as (d)), (g) a model that returns logprobs only for some requests (out of scope: a mode must never change inside a run, `CapabilityMismatch`).

**Provider facts (documented vs not).**
- Gemini `usageMetadata` fields, `documented`, read 2026-11-15 at `https://aistudio.google.com/api-reference/generate-content`: `promptTokenCount`, `cachedContentTokenCount`, `candidatesTokenCount`, `toolUsePromptTokenCount`, `thoughtsTokenCount` ("Number of tokens of thoughts for thinking models"), `totalTokenCount` (prompt + tool-use prompt + thoughts + candidates). `responseLogprobs` and `logprobs` are on the page ("Only valid if response_logprobs=True", the top count in [0, 20]); **the page says nothing about which models support them, nor any error**. So per model support is `undocumented` there; the T-ROW8B 400 is the only evidence (`experiment`, one request). N128 already says this.
- Anthropic Messages `usage`: **not yet read from the primary page**. `https://platform.claude.com/docs/en/api/messages` is 1.3 MB; the fetch covered the first 100 000 characters (request parameters only). N127 says the response `usage` was not reached. I will read on with `offset` before code; until then `input_tokens` and `output_tokens` are an `assumption`.
- OpenAI-compatible `usage`: `https://platform.openai.com/docs/api-reference/chat/object` returned HTTP 403. Third-party mirrors name `prompt_tokens`, `completion_tokens`, `total_tokens`, `completion_tokens_details.reasoning_tokens` (a search summary, not primary). For llama-server and vLLM the fields come from their docs/source (N055, to re-read). Class today: `assumption`. I will try the OpenAI primary page through another URL and the llama-server and vLLM docs; if one is unreachable it stays `assumption` in the note and the column is nullable.

**RCA defect 2 (no usage in the answer store).** `client.py:796` puts `parsed.usage` (a scrubbed dict from each adapter, `anthropic.py:207`, `openai_compatible.py:251`, `gemini.py:204`) into `VlmResult.usage`, but `stage_answers.py` `ANSWER_SCHEMA` (`vlm_answers.v2`) and `Answer` have no usage columns, and the stage that builds `Answer` from a `VlmResult` (in `stage.py`, to be read in the code step) does not copy it. The ledger counts calls only. Bug class: every persisted record built from a `VlmResult`: `vlm_answers` (this), `vlm_calls` view (derived from the answers, so it needs nothing stored), the concept-tree labeler and the teacher (generate mode, N140: they keep `raw` or `text`; to audit in the code step, listed under `Noticed, not done` if outside scope).

**Defect 3 (structured mode carries `role.max_tokens`).** Source-verified: `client.py:545` uses `backend.structured_max_tokens` only when `plan.fallback` is true; a role whose `mode` is `structured_answer` uses `role.max_tokens`. The profile validator accepts `max_tokens: 1` there (`settings.py:579` only requires `>= 1`). So a profile with a `structured_answer` role and `max_tokens: 1` is accepted and then every answer is cut (`finish_reason`/`MAX_TOKENS`, schema invalid). It is a profile trap, not a code constant: `role.max_tokens` is the validated profile value and the T-ROW8B fix (512 by hand) used it as designed. Two honest options are in Q3. Not confirmed as a code defect; a confusing split of one setting across two keys is.

### 2. Questions (ranked, each with my proposed answer)

1. **Shape of the new key (blocking).** Proposed: `vlm.backends.<n>.logprobs`, required, one of `supported`, `unsupported`, `probe`, a profile value with no default and a refusal of a missing or other value (same loader style as `capability_probe`). Behaviour: `unsupported` -> a `score_first_token` role goes straight to `structured_answer` with the existing `SCORING_FALLBACK` warning and zero wasted calls; `supported` -> first-token, a response without logprobs stays `CapabilityMismatch` (the mode never silently switches); `probe` -> today's behaviour. The adapter flag `supports_logprobs = False` (Anthropic) then must agree: `logprobs: supported` or `probe` on an Anthropic backend is refused by `rules.py`-style provider checks (the API has no field, N127). Interaction with `capability_probe`: it keeps meaning "store and reuse the learned dropped parameters", and `logprobs: probe` with `capability_probe: false` is refused (nowhere to find out and no reuse). Decide: OK?
2. **Example values.** Proposed: base example profile: Gemini backend `logprobs: probe` (the primary page does not say; `unknown`), local llama-server `probe`, Claude `unsupported` (documented N127, to be re-confirmed with the usage read). The dev example (`curation.dev.example.yaml`) sets `cloud_gemini` to `unsupported` with the comment "experiment, T-ROW8B `row8g-route-1`, one request, 400 on `gemini-3.1-flash-lite`", citing the note. The `logprobs` value enters the answer-store key. OK?
3. **Defect 3.** Proposed: do not add a hidden constant. Keep `role.max_tokens` as the one limit of a role that is directly `structured_answer`, and add a refusal at load: a `structured_answer` role cannot have `max_tokens` below the number a JSON answer of the schema needs? That needs a derived minimum, which is a hand-made number. The alternative that needs no number: a `structured_answer` role uses `backend.structured_max_tokens` as the fallback does (one key for "structured answer length per backend"), and `role.max_tokens` must stay 1 only for `score_first_token`. That changes the answer key for existing structured roles (a new layout bump anyway). Which of: (a) option 1, docs and example comment only (smallest), (b) use `structured_max_tokens` for every structured request (one setting, my recommendation)?
4. **Usage columns.** Proposed: nullable `int64` columns `usage_input_tokens`, `usage_output_tokens`, `usage_thinking_tokens` in `vlm_answers` (layout `vlm_answers.v3`), each filled only from the provider's documented field: Anthropic `usage.input_tokens`, `usage.output_tokens`; Gemini `usageMetadata.promptTokenCount`, `candidatesTokenCount`, `thoughtsTokenCount`; OpenAI-style `usage.prompt_tokens`, `completion_tokens`, and `completion_tokens_details.reasoning_tokens`; null when the field is absent or not an int. The mapping is protocol-bound code in each adapter (`Usage` dataclass in `adapters/base.py`), not a profile value. Cached tokens (`cache_*`, `cachedContentTokenCount`) are not stored (not asked, no cost use today). Old `v2` shards are not reused (layout hash bump; their calls are paid and stay in the ledger; the 21 existing answers are asked again only if a run wants them, which costs calls: confirm that is acceptable or that the PM wants a migration of v2 rows with null usage, which is cheaper but keeps old layout readable). Proposed: bump, as T-ANTHFIX did.
5. **Scope of the audit.** Proposed: fix defects 1 and 2 (and 3 per Q3); list the other record builders (teacher, concept-tree relation labeler) under `Noticed, not done` instead of changing them. OK?

### 3. Plan and finish line (done check mapping)

1. Finish the primary reading (Anthropic response `usage` with `offset`, Gemini `usageMetadata` done, OpenAI-style `usage`); update N127 and N128 (and a note for OpenAI-style usage and llama-server/vLLM) and `docs/note/README.md` index.
2. Settings: `BackendSettings.logprobs` (`settings.py`), the profile model entry (`profile/model.py`), schema JSON (`contracts/schemas/profile.v0.schema.json`), example profiles (`curation.example.yaml` three backends, `curation.dev.example.yaml`), `rules.py` cross-checks (Anthropic must be `unsupported`; `probe` needs `capability_probe: true`).
3. Client: `_initial_plan` goes structured fallback when the backend says `unsupported`, probe unchanged for `probe`; the dry-build and the warning stay; `backend_identity` and the answer key get the new value.
4. Usage: adapters fill a typed `Usage` (input, output, thinking, all nullable); `Answer`, `ANSWER_SCHEMA`, `LAYOUT` -> `vlm_answers.v3`, the stage's builder copies it.
5. Defect 3 per Q3; docs `docs/stages/S7-vlm.md`, `contracts/vlm-request.md`.
6. Tests (doubles only, no network, no key): first a replay of the recorded Gemini 400 body (the text only) to prove today's `REQUEST_REJECTED`; then `unsupported` -> 0 wasted calls and the warning; `probe` unchanged; refusal of a missing/other value and of Anthropic `supported`; usage mapping per provider with present, absent and non-int values; layout bump ignores v2 shards; config sweep `rg -l "configs/" tests`, `tests/profile/test_config_key_effect.py` (non-default override and refusal per new key), digest-pin suites, every test importing a changed module (`tests/vlm/*`, `tests/profile/*`). `test_evidence_hash_scopes` and `test_json_depth` do not exist in this tree (checked with `find`/`ls`: still true). Hypothesis property test for the new enum validator. 3-10 targeted mutants on changed lines, on a scratch copy. All through `tools/agent-workflow/test_slot.py`, basetemps created with `purge_tmp.py base-temp create`.
7. Finish line: new and existing VLM and profile tests green, ruff clean, audit table complete, no live call.

### 4. Failure modes and risks

- Digest pins and answer-key tests will change by design (new key, layout bump): the pinned expected values need updating with a reason each, not blindly.
- The profile schema is validated in three places (`model.py`, JSON schema, `settings.py`): a miss in one fails a sweep test.
- A shared ledger probe record keyed by `shape`: `_hash_doc` must include `logprobs` or a stored `probe` plan would be reused after the profile says `unsupported`.
- `structured_max_tokens` is not in `backend_identity` (`stage.py:277`) although it changes a fallback request; noticed, to be settled with Q3.
- Hooks and CI read `configs/` examples (sweep): both examples change together.

## Task brief

- **Task name:** T-LOGPROBFB
- **Responsible role:** developer (Claude Code worker), Step 0 only so far
- **Preloaded skills:** config-audit
- **Current status:** Step 0 done; waiting for PM approval; no runtime edit.
- **What was already done:** read `client.py`, `settings.py`, the three adapters, `stage_answers.py`, `stage.py` identity, example profiles, N127/N128 notes, T-ROW8B Gemini record; fetched the Gemini primary page.
- **Constraints:** no `.secrets/`, no provider call, no commit.
- **What must not be repeated:** re-reading the client; fetching the Gemini page again.

### Research required before code

1. Anthropic Messages response `usage` fields (primary page, read on with `offset` past 100 000 characters). 2. OpenAI Chat Completions `usage` (primary; try another URL) plus llama-server and vLLM `usage`. 3. Gemini: whether `gemini-3.1-flash-lite` returns logprobs (page read: not stated; search the models page once; else `experiment` only).

### Configuration impact

| Setting | Schema / profile source | Note |
|---|---|---|
| `vlm.backends.<n>.logprobs` (`supported`, `unsupported`, `probe`) | new, required, `settings.py` + `profile/model.py` + `profile.v0.schema.json`; example `curation.example.yaml` (3 backends), dev example | provider fact per model; no default |
| Usage columns | none (not a profile value: a storage layout of documented provider fields, protocol-bound) | layout bump `vlm_answers.v3` |
| Structured-mode token limit | existing `vlm.backends.<n>.structured_max_tokens` and `vlm.roles.<r>.max_tokens`; changes only per Q3 | no new constant |
| Anthropic `supports_logprobs = False` | stays `protocol-bound` (documented API fact, N127) | cross-checked with the new key |

## PM decisions after Step 0 (pending user review)

Q1 yes (required `vlm.backends.<n>.logprobs`: supported / unsupported / probe; Anthropic cross-check; `probe` needs `capability_probe: true`). Q2 yes (dev example `cloud_gemini: unsupported`, `experiment`; the value also enters the answer-store key and the ledger probe-record hash). Q3 (b): every structured request uses `backend.structured_max_tokens`, which enters `backend_identity`; `role.max_tokens` is refused where it would be ignored. Q4 yes (three nullable int64 usage columns, `vlm_answers.v3`, no migration). Q5 yes (other builders under `Noticed, not done`).

## Research evidence (T-LOGPROBFB)

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Anthropic response `usage` | `platform.claude.com/docs/en/api/messages` chars 100000-200000; `working-with-messages` examples (raw) | summary + raw examples | `input_tokens`, `output_tokens`, `output_tokens_details.thinking_tokens`, cache fields; example `{"input_tokens": 12, "output_tokens": 6}` | documented (N127) |
| Gemini `usageMetadata` | `aistudio.google.com/api-reference/generate-content` | summary | `promptTokenCount`, `candidatesTokenCount`, `thoughtsTokenCount`, `totalTokenCount` | documented (N128) |
| Gemini model support of logprobs | same page | summary | not stated; one 400 observed for `gemini-3.1-flash-lite` | experiment (N128) |
| OpenAI chat `usage` | `developers.openai.com/api/reference/.../completions/methods/create` (the older `platform.openai.com` pages: HTTP 403) | summary | `prompt_tokens`, `completion_tokens`, `total_tokens`, `completion_tokens_details.reasoning_tokens` | documented (N185) |
| llama-server `usage` | llama.cpp `tools/server/README.md` | first 100000 of 139878 chars | `usage` with `completion_tokens`, `prompt_tokens`, `total_tokens`, `prompt_tokens_details.cached_tokens`; no reasoning field seen | documented (N185) |
| vLLM `usage` | `vllm/entrypoints/openai/chat_completion/protocol.py` | partial | `usage: UsageInfo`; `UsageInfo` itself not read | assumption (N185; column nullable) |

## Pre-mortem (write before code; the PM asked for it, two reviewers follow)

Assume the change merged and a paid run went wrong. Likely causes and the guard for each:
1. **A stored v2 answer or a stored probe record is reused after the profile changed** (a Gemini role that is now `unsupported` still follows an old `probe` plan from the ledger). Guard: the new `logprobs` value enters `_hash_doc` (shape key of the probe record), `backend_identity` (ask key and stage hash), and the layout bump makes v2 shards unreadable. Test: same profile except `logprobs` gives a different ask key and a different shape.
2. **`unsupported` wastes a call anyway** (a path that still builds a first-token request, for example the `capability_probe` branch sending a probe first). Guard: `_initial_plan` returns the fallback plan; `_needs_probe` must not send a probe whose only purpose was finding out about logprobs. Test with a counting transport double: 0 requests before the first real one and the first request carries no logprobs fields.
3. **A silently switched mode inside one calibration** (supported model that stops returning logprobs). Guard: `supported` keeps `CapabilityMismatch`; only `probe` may switch, and only at the probe. Test both.
4. **Structured answer cut by a token limit** (defect 3). Guard: one limit, `structured_max_tokens`, for every structured request; `role.max_tokens` must be 1 where ignored (schema-level refusal, same rule as first-token), so no value is silently ignored. Test: the request body of a direct structured role carries `structured_max_tokens`.
5. **Usage mapped from the wrong field or a lie** (for example Gemini output counted with thoughts, a boolean read as int). Guard: each adapter reads only its documented field; non-int, bool, negative and missing are null; the unit tests feed hostile shapes.
6. **Secret or provider text leaks** into the new columns. Guard: the columns hold integers only; `usage` is scrubbed before it reaches the result and only ints are copied.
7. **Profile drift across the three validators** (`model.py`, `profile.v0.schema.json`, `settings.py`) or the examples. Guard: tests for the missing, wrong-type and wrong-value case in each; the sweep test over `configs/`.
8. **Resume behaviour**: an interrupted run with v2 shards on disk then runs on v3 code: numbering must continue past the old shards (existing `load` loop does this) and not reuse them. Test with a v2 shard in a fake store.
9. **A paid request in tests**: every test uses the transport double; no key file is read (a dummy path under tmp).

## Implementation (what changed)

- `src/curation/vlm/settings.py`: `LOGPROBS_SUPPORT`, `BackendSettings.logprobs` (required, `_choice`), refusal of an anthropic backend that is not `unsupported` and of `probe` without `capability_probe`; refusal of a `structured_answer` role whose `max_tokens` is not 1 (the limit would be ignored).
- `src/curation/profile/model.py`, `rules.py`, `contracts/schemas/profile.v0.schema.json`, `vlm_role.v0.schema.json`: the key (enum), the two cross rules, and `max_tokens` const 1 for `structured_answer` (the same pattern the first-token branch already had; `design_required` allowed in the profile schema only). The three validators say the same.
- `src/curation/vlm/client.py`: `_initial_plan` starts on the structured answer for `unsupported`; `_no_logprobs` switches mode only for `probe` at its probe request (`supported` raises `CapabilityMismatch`); every structured request uses `structured_max_tokens` (also in the dry build and the request hash); `_hash_doc` holds `logprobs` and `structured_max_tokens` (probe-record shape and request hash).
- `src/curation/vlm/stage.py`: `backend_identity` holds `logprobs` and `structured_max_tokens` (ask key and stage hash); `CODE_VERSION` `vlm_stage.v4`; the answer builder copies the usage counts.
- `src/curation/vlm/types.py`, `adapters/*.py`: `TokenUsage` (input, output, thinking), `count_of`/`count_at` (an int that is not a boolean and not negative, else null), each adapter reads only its documented fields (N127, N128, N185).
- `src/curation/vlm/stage_answers.py`: three nullable int64 columns, layout `vlm_answers.v3`.
- Examples: `configs/curation.example.yaml` (main `probe`, Claude `unsupported`, Gemini `probe`), `configs/curation.dev.example.yaml` (`cloud_gemini: unsupported`, experiment). Docs: S7 stage page, `contracts/vlm-request.md`, `contracts/README.md`, notes N127, N128, N185 and the index.
- Tests: new `tests/vlm/test_logprobs_support.py` (38); existing tests that switched the capability probe off now say `logprobs: supported` (a profile that says `probe` with the probe off is refused by design); `test_s7s_answers.py` answer-key cases for `logprobs`, `structured_max_tokens`; `tests/profile/test_validation.py` accept and refusal cases.

**Which validator expresses the `role.max_tokens` refusal (Q3):** all three, the same way the first-token role already did: the role JSON schema (`vlm_role.v0`) and the profile schema (`profile.v0`, with `design_required` allowed) hold `max_tokens: const 1` for `structured_answer`, and `settings.py` refuses a role value other than 1 for a config that skipped the profile. "Null-only" was not chosen: the key is required and typed integer in every validator, and 1 is the value the first-token roles already hold.

**Own slip, repaired:** early in the build seven edits went to the main checkout by a wrong path. I saved the diff, redid them in this worktree, and reversed them in the main checkout by hand (git apply is blocked for workers). Main's tracked files show no change now (`git status` there, tracked files only); the PM should check that once.

## Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Does the model return token logprobs (per backend) | `vlm.backends.<n>.logprobs` | `settings.py` `_choice` over `LOGPROBS_SUPPORT`; `model.py` enum; `profile.v0.schema.json` (generated, drift test green); rules `provider_fields` | base example: main `probe`, `cloud_claude` `unsupported` (N127), `cloud_gemini` `probe`; dev example `cloud_gemini: unsupported` (`experiment`, T-ROW8B `row8g-route-1`) | override: `test_logprobs_value_reaches_the_settings` (3 values), `test_validation.py` cases `unsupported`, `supported`; refusal: `maybe`, `""`, wrong case, null, bool, int, list, missing key (`test_logprobs_a_missing_or_unknown_value_is_refused`, validation cases), Hypothesis property (only the three names) | `LOGPROBS_SUPPORT` protocol-bound (the three states the client implements) |
| anthropic backend must be `unsupported` | same key | `settings.py` and rule `provider_fields` | `cloud_claude: unsupported` | refusal: `test_logprobs_an_anthropic_backend_must_be_unsupported[supported, probe]` (settings and profile), validation case | `supported`/`probe` refusal is `safety-bound` (documented API fact, N127) |
| `probe` needs `capability_probe: true` | `vlm.backends.<n>.logprobs`, `capability_probe` | `settings.py`, rule | main and Gemini examples have both true | refusal: `test_logprobs_probe_needs_the_capability_probe`, validation case; override: tests that set the probe off now set `supported` | protocol-bound |
| Token limit of every structured request | `vlm.backends.<n>.structured_max_tokens` (existing key, now used for direct structured roles too, and in `backend_identity` and the request hash) | existing `integer(min 1)`; example `design_required`, dev 128 | dev example | override: `test_a_direct_structured_answer_role_sends_the_backends_structured_limit` (321), answer-key case `structured_max_tokens`; refusal: existing zero case | `configurable` (no constant) |
| Role limit that would be ignored | `vlm.roles.<r>.max_tokens` for mode `structured_answer` | role schema const 1, profile schema `1` or `design_required`, `settings.py` | scorer examples hold 1 | refusal: `test_a_structured_answer_role_cannot_hold_a_limit_that_would_be_ignored[2, 512]`, `test_roles.py` refusal; override: `test_a_valid_structured_answer_scorer_is_accepted` (1) | `1` is the neutral value, `protocol-bound` (the same one the first-token branch already holds) |
| Usage columns (storage layout, not a user value) | none | layout `vlm_answers.v3`, code `vlm_stage.v4` | n/a | tests: per provider mapping, hostile shapes, v2 shard unread, usage lands in the store | `protocol-bound` (documented provider fields N127, N128, N185) |

No unclassified literal was added. Existing `defect`-class items noticed, not changed: none new.

## Results

- **Lint:** `ruff check` on the 18 changed `.py` files: `All checks passed!`; `ruff format --check`: `18 files already formatted`; `mypy src/curation/vlm src/curation/profile`: `Success: no issues found in 39 source files`. Schema export `--check`: exit 0.
- **Tests (all through `test_slot.py`, doubles only, no network, no key, basetemps from `purge_tmp.py base-temp create`):** (1) `tests/vlm` full: first run 11 failed, all because the tests set `capability_probe: false` with the example's `probe` (refused by design) or ran Gemini on the new dev `unsupported`; fixed in the tests only. (2) wide sweep of `tests/profile cli fit ground_truth router export concepts review stages decision flags` on the same code: `9 failed, 5025 passed, 7 skipped`; the failures were the committed generated `profile.v0.schema.json` (regenerated with `python -m curation.profile.export --write`, check exit 0) and two profile tests that put `max_tokens: 64` on a structured role (changed to 1 by design, one refusal test added). (3) Final run on the final bytes: `tests/profile/test_roles.py test_schema_export.py test_validation.py test_config_key_effect.py tests/vlm`: `1823 passed, 1 skipped in 486.11s`; after `ruff format`, `tests/vlm/test_logprobs_support.py test_vlm_settings.py tests/profile/test_roles.py test_schema_export.py`: `745 passed`. `tests/profile/test_config_key_effect.py` passes (the key is owned by the `vlm.backends.*.**` rule). `test_evidence_hash_scopes` and `test_json_depth` do not exist in this tree (checked).
- **Mutants (12, on a scratch copy, `.tmp/logp/mutants2.out`): 12 killed, 0 survived**: unsupported skip, supported switch at the probe, structured limit, `logprobs` in the probe-record key and in the ask key, usage field mapping (output from input, Gemini thinking), anthropic check, probe-without-capability check, boolean as a count, layout not bumped, ignored structured role limit. A first mutant run used the real `src` (pyproject `pythonpath = ["src"]` comes first) and showed false survivors; it is invalid and was discarded, the script was fixed to override `pythonpath`.
- **not_run:** any live or paid call (none made, none authorised); the PM's live check after merge. Tests outside the swept directories (`tests/apply`, `dedup`, `embedding_eval`, `gpu_pass`, `storage`) were not run: they do not import the changed modules in a way the sweep list covers; the PM's merge suite covers them.

## Noticed, not done

- The teacher (`ground_truth/silver.py`) and the concept-tree relation labeler (`concepts/tree/run.py:605`) build records from `VlmResult` and keep no usage counts; they could copy `VlmResult.tokens` the same way (Q5: not in scope).
- Usage columns hold provider counts verbatim: Anthropic and OpenAI-style `output` already contains `thinking`, Gemini `output` (`candidatesTokenCount`) does not; a cost figure needs the provider's own rule (documented in `TokenUsage`, N128, N185). No derived total column was added.
- The 21 smoke answers of `vlm_answers.v2` are not read by v3 (no migration, as decided).
- `docs/note/README.md` class column for N128 still says `documented` only (it now also holds one `experiment`); counts line not recounted.
- The recorded Gemini 400 text was replayed only as a double (`test_logprobs_probe_leaves_a_400_that_names_no_field_a_final_rejection`); whether `named_field` would also match it with the real wire names is shown by that test (it ends as `ProviderRejected` with one request).

## Handoff

- **Current status:** built, tested and linted in `.tmp/worktrees/tlogp`; nothing committed; two reviewers are due (paid-request path and answer key).
- **What was already done:** research (N127, N128, N185, index), key `vlm.backends.<n>.logprobs` through the three validators and both examples, client plan and `_no_logprobs`, one structured token limit, usage columns `vlm_answers.v3` and `vlm_stage.v4`, docs, tests, 12 mutants.
- **What the next agent must do:** review the paid path (`client.py` `_initial_plan`, `_no_logprobs`, `_execute` structured limit) and the key (`stage.py` `backend_identity`, `client.py` `_hash_doc`); check that no stored `probe` record can be read under another `logprobs` value; re-run `tests/apply tests/dedup tests/storage` if the merge needs them; the PM checks the main checkout's tracked files are clean (my slip, repaired).
- **What must not be repeated:** editing by a path outside the worktree; running mutants without `-o pythonpath=<scratch src>`; hand-editing `profile.v0.schema.json` (it is generated).

## Steps

- Step 0 (this file): findings, RCA, audit, 5 questions, plan. Approved by the PM with the answers above.
- Research (done): Anthropic, Gemini, OpenAI-style usage read; N127, N128 updated, N185 added, index updated.
- Build (done): settings, profile model, rules, schemas (generated), client, adapters, stage and answer store, examples, docs. Tests and 12 mutants green; scratch `.tmp/logp` reduced to `mutants.py` and `mutants2.out`. Status: ready for the two reviewers; nothing committed.
