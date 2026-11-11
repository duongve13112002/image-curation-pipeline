[NEW TASK: T-012a] Build the S7 VLM client: an OpenAI-compatible client with a capability probe, provider adapters (`openai_compatible` for the user's backend and `llama-server`, `anthropic`, `gemini`), the structured-answer fallback, warn-and-continue for unsupported fields, image preparation and call budgets. Step 0 first, then STOP until the PM approves the plan.

Kind: code
R-IDs: R-006, R-008, R-031, R-038, R-040
Task file: tasks/active/T-012a-vlm-client.md
Approach note: none: the stage is specified in `docs/stages/S7-vlm.md`, the request roles and wire shape in `contracts/vlm-request.md`, the verifier rules in `docs/rules/VLM_VERIFIER_RULES.md` (read before any prompt work) and `docs/gpu-execution.md` (VLM stage), all read by the PM
Test sets: not applicable: the seed project's class sets do not exist in this repository; a new test tree `tests/vlm` (no network, no paid call: a local labelled HTTP test double), run once after the last edit together with `tests/profile`

## Brief header

- **Goal:** a client library `src/curation/vlm/` that, given a validated profile, sends verifier requests concurrently to the configured provider over HTTP and returns for each request either a probability from first-token logprobs or, where the backend has no logprobs, the structured answer (with a warning), plus the raw response record for audit. No routing, no calibration, no decision (S6, T-022 and S8 own those).
- **Behaviour required (R-006, decisions 88, 89, 95):** thinking off; the request roles of `contracts/vlm-request.md`; a capability probe per provider and model (logprobs, image input, structured output, which sampling fields are accepted) recorded and reused; unsupported parameters dropped with one warning each, never a silent change of meaning; image preparation by `vlm.image_max_side` (null sends the original; N downsizes so the longest side equals N, ratio kept, never upscales; every provider); concurrency, timeouts, retries with backoff for transient errors only, and a hard call budget per provider in the profile, counted and persisted in the run record so that a resumed run never exceeds it (decision 88: at most 2000 requests to the Anthropic model and 5 to the Google model in total, across runs); a refused or exhausted budget stops cleanly with a named error.
- **Credentials:** the key file of each provider is a profile value naming a file inside the project's `.secrets/` folder (containment validated after resolving links; the example profile holds a `deploy_required` sentinel; the user's overlay sets the names given in `.secrets/README.md`, decision 93); project Python reads it at run time and passes it straight to the HTTP client; it is never logged, persisted, echoed in errors or placed in a URL; tests use owned dummy key files in their temp folder. Never open, list or search anything under `.secrets/`, the README included.
- **Configuration (AGENTS.md section 5):** provider, base URL, model id, budgets, concurrency, timeouts, retries, image side, sampling fields are profile values; the model id is never typed in source or in the example profile (the repository never names the VLM, R-006: the example uses a `deploy_required` sentinel or the user's own overlay); an absent key is refused.
- **Tests:** every adapter against a local labelled HTTP test double that reproduces the provider's documented request and response shapes (with and without logprobs, refusals, rate limits, malformed bodies, timeouts); the probe; the fallback; field dropping; image preparation (sizes, ratio, no upscale, formats); budgets across a simulated resume; concurrency limits; credential handling (no key in any log, error or record: test it). Hypothesis property tests for the response parsers. Mutation testing on the changed lines (about 5 to 10). No live call in the suite.
- **Live calls:** none in this task without a separate PM message. A `llama-server` smoke on the dev machine and the paid comparison belong to T-014; if Step 0 shows a live check is needed to verify an API shape, list it as a question with the number of calls.
- **Scope:** `src/curation/vlm/**` (new), `tests/vlm/**` (new), the profile model, example profiles and exported schema, `contracts/vlm-request.md` (only to correct it, with the reason), `docs/stages/S7-vlm.md`, `docs/gpu-execution.md`, `docs/dependencies-and-environments.md` and the CPU requirements file (an HTTP client already pinned there is preferred; a new package needs PM approval in Step 0), `docs/note/**` and its index (every provider API behaviour you rely on gets a note with URL and class, R-008), `docs/implementation-notes.md`, this task file.
- **Out of scope:** S6 router, S8 policy, calibration (T-022), prompts beyond what the contract fixes, the review export, `src/curation/gpu_pass/**` (T-008, another developer in parallel), `src/curation/decode/**` and `src/curation/storage/**` (report a needed change), Git writes, live or paid calls, installs before approval.
- **Research required before code:** one row each in a `Research evidence` table with the primary document URL (or file:line of an installed SDK) and its class: the chat-completions request and response shape with logprobs for the OpenAI-compatible form and for `llama-server`; the Anthropic Messages API image input, logprob availability and structured output; the Gemini API image input and logprobs; the rate-limit and error responses of each. Without network in this task, use only documents already recorded in `docs/note/` and the installed packages; anything else is an `assumption` row and a Step 0 question.
- **High-risk task** (credentials, paid-call budget): Step 0 includes a pre-mortem (a key in a log or exception, a budget exceeded across a resume or by concurrent workers, a retry that repeats a paid call, an unsupported field silently changing the answer, a fallback answer treated as a probability) with the test that stops each. Two reviewers of different families.
- **Output:** Step 0 under `## Step 0` (citations checked, unknowns, at most 5 ranked questions each with your recommended answer, the plan with a checkable finish line, the pre-mortem, Configuration impact), then STOP. After approval: the build, then a reply under 20 lines in the ORCHESTRATION 8.4 format; full report, commands and audit rows in this file.
- **Step budget:** Step 0 about 40 tool calls; build about 250. **Run limit:** Step 0 45 minutes. No network, no install during Step 0.
- **Trivial:** no.

## Rules

- You work in the worktree and branch you are started in (`vlm-dev`); never edit the main checkout. Tests run through `tools/agent-workflow/test_slot.py` with `<main checkout>/.venv/Scripts/python.exe` and a short `--basetemp` under your worktree's `.tmp/` (create the parent first); one test tree per pytest call.
- Python 3.11 and 3.12, Windows and Linux; no OS-specific separators or temp behaviour in shared logic; tests never write outside the project root; the HTTP test double binds to the loopback address only and is stopped by every test.
- Edit with the edit tools only. No sub-agents. Never open, list or search `.secrets/`.

## Task brief

- **Task name:** T-012a S7 VLM client.
- **Responsible role:** developer.
- **Task difficulty and assigned model:** large, high-risk; Claude Code, Sonnet 5.5.
- **Reasoning effort and reason:** high (credentials, budgets, several provider contracts).
- **Current status:** not started. `main` has the profile loader (T-005) and the environment report (T-002).
- **What was already done:** the stage document, the request contract and the verifier rules; no code.
- **Constraints and security cautions:** no key ever leaves the HTTP client; no live or paid call; budgets are hard limits.
- **What must not be repeated:** the profile loader review (T-005); do not reopen its refusals.

## Step 0

Status: written 2026-11-11, no code and no edit outside this file. No network, no install, no `.secrets/` access. Recall search found no settled point on the ledger, the HTTP client or the key read (`recall.py search`, 4 queries).

### 1. Citations checked (what exists in the worktree)

- Read in full: `docs/stages/S7-vlm.md`, `contracts/vlm-request.md`, `docs/rules/VLM_VERIFIER_RULES.md`, `contracts/schemas/vlm_role.v0.schema.json`, `prompts/README.md` (prompt text is the caller's, not this client's), `docs/note/N055`, `N057`, `N111`; the `vlm` block of both example profiles; `src/curation/profile/model.py` (`_backend()` lines 68-94, `vlm` lines 377-388), `rules.py` (backend rules 93-141), `paths.py` (`secret_path`), `decode/settings.py` (the `from_config` pattern I will copy).
- **Defects found in the existing material (to fix or note):** (a) `contracts/schemas/structured_answer.v0.schema.json` does not exist, although the example profile and `tests/profile/test_roles.py` name `structured_answer.v0`; the fallback cannot validate without it. (b) `vlm_role.v0` fixes `max_tokens = 1` for `score_first_token`, so the structured fallback of the same role has no token limit in the profile. (c) `contracts/vlm-request.md` uses `repetition_penalty` for vLLM and `repeat_penalty` for llama.cpp, but the profile has no key saying which engine an `openai_compatible` backend is. (d) The cloud backends' `base_urls` is optional, so the cloud endpoints must be a provider constant; tests need an override to reach the loopback double.
- **Installed (main `.venv`, read from `dist-info` names):** `urllib3` 2.8.0 (runtime, pinned through boto3), `Pillow` 13.0.0, `jsonschema` 4.26.0, `hypothesis` 6.170.15, `pytest` 9.2.0, `pytest-xdist`. `requests` 2.34.2 is pinned but labelled test-only (moto). **No** `anthropic`, `openai`, `google-genai` or `httpx` package is installed. Plan: talk HTTP directly with `urllib3`; no new package, no SDK.
- **Settled points reused, not reopened:** decisions 51, 52, 53, 54, 59, 88, 89, 93, 95, 119; T-005 refusals (the loader already refuses unknown role bindings, a missing budget entry, a missing cloud key file, a key file outside `.secrets/`).

### 2. Research evidence (before code)

| Question | Source | Read raw or summary | Finding | Class |
| --- | --- | --- | --- | --- |
| llama-server chat route: image parts, `logprobs` to `n_probs`, `chat_template_kwargs`, `reasoning_effort`, `response_format` | `docs/note/N055` (llama.cpp `tools/server` README, `server-common.cpp`, master, 2026-11-09) | note, PM read raw | as recorded; `max_tokens` and `stop` on the chat route NOT checked; build-specific | source-verified (master, not the user's build) |
| vLLM chat route: fields, `image_url`, `top_k`/`min_p`/`repetition_penalty`, `allowed_token_ids`, `chat_template_kwargs` | `docs/note/N057` (v0.11.0 `protocol.py`) | note, PM read raw | as recorded; names at v0.11.0, behaviour needs A2 | source-verified (v0.11.0) |
| OpenAI Chat Completions response shape with logprobs: `choices[0].logprobs.content[i].{token, logprob, top_logprobs[].{token, logprob}}`, `finish_reason`, `message.refusal`, error object `{error:{message,type,param,code}}`, `Retry-After` | none in `docs/note/` | my recollection of the public API reference | the shape the double will reproduce; llama-server and vLLM claim compatibility (N055, N057) but the exact `top_logprobs` layout of each is unverified | **assumption** |
| Anthropic Messages API: `POST /v1/messages`, headers `x-api-key` and `anthropic-version`, image block `{type:image, source:{type:base64, media_type, data}}`, `max_tokens` required, `temperature`/`top_p`/`top_k`/`stop_sequences`, no `seed`/`min_p`/penalties, no token logprobs, thinking off by omitting `thinking`, errors `429`/`529`/`5xx`, `stop_reason: refusal`, structured output (tool use with forced `tool_choice`, or a native JSON-schema output) | none | my recollection | adapter shape; the native structured-output field name and whether a Claude 5 model rejects `temperature` together with `top_p` are unknown | **assumption** |
| Gemini API: `POST {base}/v1beta/models/{model}:generateContent`, key in header `x-goog-api-key` (never `?key=`), `contents[].parts[].inline_data{mime_type,data}`, `generationConfig{temperature, topP, topK, maxOutputTokens, stopSequences, seed, presencePenalty, frequencyPenalty, responseLogprobs, logprobs, responseMimeType, responseJsonSchema}`, `thinkingConfig`, response `candidates[].logprobsResult`, `finishReason`, `promptFeedback.blockReason`, errors `429 RESOURCE_EXHAUSTED` | none | my recollection | adapter shape; whether the named model returns logprobs, and the exact thinking-off field for it, are unknown | **assumption** |
| Rate-limit and error bodies of the three | none | recollection | status classes only: transient = 408, 429, 500, 502, 503, 504, 529 and connect or read timeouts; fatal = other 4xx; `Retry-After` honoured when present | **assumption** |
| urllib3 2.8.0: `PoolManager`, `request(..., redirect=False, retries=False, timeout=Timeout(connect, read))`, exception classes, whether a header can reach a log | installed package source, `.venv/Lib/site-packages/urllib3` | will read raw at build step 1 | needed before the HTTP module is written | to verify (source-verified at build) |
| Pillow 13 resize, `Image.Resampling`, `ImageOps.exif_transpose`, JPEG save | `docs/note/N113`, `N120`, `N121`, installed source | notes | reuse of the decode pass conventions | documented, re-read at build |
| `fcntl.flock` and Windows `msvcrt.locking`, `os.replace`, `os.fsync` | `docs/note/N111`; Python docs for `msvcrt` | note | flock is one-node only (N111); `msvcrt.locking` not yet recorded | documented; `msvcrt` is an **assumption** until a note is added |
| jsonschema Draft 2020-12 validation | `docs/note/N102` | note | reuse | documented |

**Consequence:** three of the four provider contracts the brief asks for are `assumption` rows. I do not want to ship adapters on recollection (Question 1).

### 3. Unknowns and failure modes

1. Provider shapes above are unverified; a wrong field name in a cloud adapter either wastes a paid call (Gemini has 5 in total) or silently changes the request.
2. The probe is itself a paid call: against Gemini (5 calls) every probe request is 20% of the budget.
3. A backend that silently ignores a field (llama-server ignores unknown JSON keys, assumption) cannot be detected by any probe that only reads status codes.
4. The budget must survive a crash between "decide to send" and "record the send".
5. `data_root` may become an object-store URI (decision 56); an exact counter cannot be kept on a store without atomic append.
6. Windows and Linux differ for file locks and `os.replace` (PermissionError on an open handle, N111).
7. Hooks: `tool_guard` blocks inline `python -c` and bare pytest; every probe is a script file under `.tmp/T-012a/` run through `test_slot.py`.
8. Both example profiles hold `deploy_required` or `design_required` for `timeout_s`, `retries`, `max_concurrency`: the client must refuse a sentinel at construction, and the tests must use a complete ready profile (a helper exists in `tests/profile/profile_helpers.py`).

### 4. Questions (5, ranked by impact; each with my recommended answer)

1. **Provider API facts.** May I read the public API reference pages (Anthropic Messages and errors, Gemini `generateContent` and logprobs, OpenAI Chat Completions, urllib3 docs) with `WebFetch` in the build, **no key, no provider call**, to turn the assumption rows into `documented` notes N127 onward? This is reading documentation, not a provider call, but the brief says "no network in this task". *Recommended: yes, at most 8 page reads, recorded in notes. Otherwise the cloud adapters ship labelled `assumption`, and T-014 must spend at least 1 Anthropic and 2 Gemini calls (inside decision 88) to verify the shapes.*
2. **Additive profile keys and one schema file.** To close defects (a) to (c) I propose: backend key `dialect` (`llama_server`, `vllm`, `openai_generic`; required for `openai_compatible`, `null` for the cloud providers; `deploy_required` in the main example, `llama_server` in the dev example); backend key `structured_max_tokens` (integer at least 1, `design_required`; used only when the fallback runs, because `max_tokens` is fixed at 1 for a first-token role); profile key `vlm.budget_ledger` (`data_path`, example `data/vlm-budget`, a local directory; refused when `data_root` is an object URI, see Question 3); and a new file `contracts/schemas/structured_answer.v0.schema.json` (`{choice: one of A to D, confidence: {A..D: number 0..1}}`, `additionalProperties: false`). All are inside the stated scope except the new contract schema file, which I list here because the brief names `contracts/vlm-request.md` only. *Recommended: yes to all four, with `profile.v0` regenerated by the exporter and the existing T-005 tests updated, not reopened.*
3. **Budget semantics.** Proposed: (i) **every request that leaves the client counts**: probes, retries after 429 or timeouts, and requests the server then rejects; no refunds; (ii) the count is reserved and fsynced **before** the send, so a crash can only over-count; (iii) the ledger is a local append-only JSONL file per backend under `vlm.budget_ledger`, guarded by a thread lock plus an OS file lock, valid on **one machine** (N111: flock is one-node); two machines sharing one budget are not supported and the doc says so; (iv) the ledger header names `provider` and `model.id`, and a backend renamed onto the same ledger with another model is refused; (v) a budget of `ask_user` or `fit_from_pilot`, or a count already at or above the profile limit, refuses every request with `BudgetExhausted`/`BudgetNotSet` before any I/O; (vi) the probe runs only when the profile's `capability_probe` is `true` and costs **one** counted request per (backend, model, effective request shape), its result stored beside the ledger and reused on resume; with `capability_probe: false` no probe call is made, the role's mode is trusted, and a real response without the expected logprobs raises `CapabilityMismatch` instead of falling back silently. *Recommended: accept all six. Please note for the user: with Gemini's 5 calls, `capability_probe: true` leaves 4 scoring calls.*
4. **Image transport on cloud providers.** `file_url` (a path on the server's disk) only makes sense for the user's own backend. For `anthropic` and `gemini` a role asking `file_url` is **refused at client construction** (`ImageTransportUnsupported`), not downgraded, because a quiet downgrade changes what leaves the machine. *Recommended: refuse.*
5. **Unsupported-field detection on the user's backend.** The client cannot see a field a backend silently ignores. Proposed: (a) fields are mapped by `dialect` and by the documented provider table, and a field the table lacks is dropped with one `PARAM_UNSUPPORTED` warning per (backend, field) per run, listed in every call record; (b) a `400` whose error body names a field (`error.param`) drops that one field, warns, retries once per field (each retry counted); (c) any other `4xx` raises `ProviderRejected` with a sanitized message, never a guess; (d) a silently ignored field remains undetected and is covered only by the invariance smoke test of T-014, which the report says plainly. *Recommended: accept.*

If the user is away I will take the recommended answers as "PM decision pending user review" only for Questions 3 to 5 (reversible, inside the brief); Questions 1 and 2 change scope and need the PM.

### 5. Plan

**API boundary.** The S7 stage (T-022) builds the prompt text and picks the image; the client receives `VlmRequest(request_id, role_name, prompt_text, image_path or None, answer_letters, probe: bool)` and returns a `VlmResult` that is **either** `FirstTokenScore` (`p` per letter, normalised over the letters, `outside_mass`, `incomplete_letters`, raw `top_logprobs`) **or** `StructuredAnswer` (`choice`, verbal `confidence`, `schema_valid`) **or** a named non-answer (`refused`, `schema_invalid`, `non_letter_first_token`), always with `warnings`, `request_hash`, `latency_ms`, `attempts`, `endpoint_index` (never the URL's secret parts), `provider`, `model_id`, `scoring_mode`, `usage` and the raw response record (key-free by construction). It writes no table and takes no decision; the answer letters come from the caller (the prompt contract fixes A to D), not from a client constant.

**Modules (`src/curation/vlm/`):** `errors.py` (named errors) / `settings.py` (profile to frozen settings, sentinels refused with the dotted key) / `secret.py` (read after link-resolved containment re-check, redacting wrapper) / `images.py` (prepare by `vlm.image_max_side`, `vlm.image_resample`, role `image.{format, jpeg_quality}`; original never modified; EXIF orientation and alpha handled as the decode pass does) / `ledger.py` (budget and probe store, OS lock in a small platform-named helper) / `transport.py` (the only place a key becomes a header; redirects off; urllib3 retries off; sanitized errors) / `adapters/{openai_compatible,anthropic,gemini}.py` (request builder, response parser, field table, refusal and error classification) / `scoring.py` (letters from `top_logprobs`, structured-answer validation against the schema file) / `probe.py` / `client.py` (bounded thread pool, per-backend semaphore of `max_concurrency`, round-robin over `base_urls`, retry with backoff `backoff_s * attempt` or `Retry-After` when larger, injectable sleep and clock; stops submitting after `BudgetExhausted`; shuts the pool down in `finally`).

**Steps (about 14, two task-file lines each):** 1 read urllib3 source, write notes (after Question 1) / 2 errors, settings, profile additions, example profiles, regenerate `profile.v0`, `structured_answer.v0` / 3 secret + tests / 4 images + tests / 5 ledger + tests (threads, simulated resume, two processes) / 6 double server (loopback only, labelled, stopped by a fixture finalizer) / 7 transport + tests / 8 openai_compatible adapter (both dialects) / 9 anthropic / 10 gemini / 11 scoring + Hypothesis parsers / 12 probe / 13 client, concurrency, retries / 14 docs (S7, gpu-execution, dependencies, contracts correction, implementation-notes), mutation testing (7 to 10 mutants on a scratch copy), cleanup.

**Finish line (checkable):** one `test_slot.py -- ... pytest tests/vlm -n 2` call and one for `tests/profile`, both green after the last edit; `ruff check` and `ruff format --check` clean; the profile export `--check` has no drift; a grep for the dummy key across test logs, ledger and probe files finds only the double's received header; about 8 mutants killed, survivors named; every audit row below has its override and refusal test; `git status` shows only scope paths; no process left (double server PIDs recorded and stopped).

### 6. Pre-mortem (what goes wrong, and the test that stops it)

| # | Failure | Stopped by (test name starts `test_vlm_`) |
| --- | --- | --- |
| 1 | A key reaches a log, exception text or chain, repr, record, ledger, probe file or URL; or a 3xx sends it to another host; or it travels over plain HTTP | `key_never_in_logs_errors_records_files` (dummy key through success, 401, 429, timeout, malformed body, budget error, probe, the double echoing the key back in an error body; `caplog` at DEBUG for `urllib3` and the package, `str`/`repr`/`__cause__` chain, all files under the temp tree); `key_only_in_auth_header_never_url_or_body` (the double records what it received); `redirect_not_followed_header_not_forwarded` (a second loopback listener sees nothing); `plain_http_non_loopback_refused`; `key_file_outside_secrets_or_symlink_escape_refused`; `empty_or_missing_key_file_refused`; Hypothesis over arbitrary key text |
| 2 | Budget exceeded by concurrent workers or across a resume or after a crash | `budget_hard_limit_16_threads` (exactly `limit` requests reach the double); `budget_survives_resume_new_client_same_ledger`; `budget_two_processes` (ledger only, no network); `budget_reserved_before_send_crash_overcounts`; `budget_torn_last_line_counts`; `budget_corrupt_middle_refused`; `budget_sentinel_refuses_before_io`; `budget_exhausted_stops_submitting_and_pool_closes`; `ledger_identity_mismatch_refused` |
| 3 | A retry repeats a paid call or retries something that cannot succeed | `retry_counts_every_attempt` (429, 429, 200 = 3 counted); `retry_only_transient_statuses` (400, 401, 403, 404, 413, 422, refusal and a malformed 200 are sent once); `retry_budget_exhausted_mid_retry`; `timeout_counts_and_retry_bounded_by_profile`; `retry_after_honoured_with_fake_clock` |
| 4 | An unsupported field is dropped without a warning, or changes the answer silently | `every_role_field_is_sent_or_warned` (Hypothesis over role fragments and the three providers: sent plus dropped equals all); `drop_warns_once_per_backend_field`; `request_hash_changes_when_field_dropped`; `answer_tokens_only_dropped_on_llama_with_warning`; `error_param_drops_one_field_and_retries_once`; `unnamed_400_raises_provider_rejected` |
| 5 | A verbal confidence is treated as a probability, or modes mix | `result_types_split_first_token_vs_structured` (no shared probability accessor); `anthropic_never_yields_first_token_score`; `fallback_carries_scoring_fallback_warning`; `probe_false_missing_logprobs_raises_capability_mismatch`; `mode_change_on_resume_refused`; `incomplete_letters_bounded_by_smallest_logprob`; `non_letter_first_token_counted_not_retried`; `schema_invalid_recorded_not_repaired` |
| 6 | Image sent in the wrong size or the original modified | the six tests named in `docs/stages/S7-vlm.md` plus `image_original_file_unchanged`, `image_formats_png_jpeg_webp_alpha_exif` |
| 7 | Lifecycle: hung request, leaked thread, double left running | `client_close_stops_threads`; `timeouts_bounded_by_profile` (double that never answers); fixture asserts the double's socket is closed |

### 7. Configuration impact

| Value | Profile path | Source and validation | Literal class |
| --- | --- | --- | --- |
| provider, base URLs, model id and revision | `vlm.backends.<n>.{provider, base_urls, model}` | exists (T-005); client refuses sentinels and a missing `base_urls` for `openai_compatible`; a non-loopback endpoint must be `https` | configurable; the HTTPS rule is safety-bound |
| cloud endpoint when `base_urls` is absent | provider constants in the two cloud adapters | provider identity, overridable by `base_urls` | artifact-bound |
| dialect | `vlm.backends.<n>.dialect` (new, Q2) | enum, required for `openai_compatible`, refused otherwise | configurable |
| key file | `vlm.backends.<n>.api_key_file` | exists; re-validated after link resolution at read time | configurable; `.secrets` name safety-bound (existing constant) |
| concurrency, timeout, retries, backoff | `max_concurrency`, `timeout_s`, `retries.{max, backoff_s}` | exist; sentinels refused | configurable |
| probe on or off | `capability_probe` | exists; semantics of `false` fixed in Q3 | configurable |
| fallback and field policy | `scoring_fallback`, `unsupported_param_policy` | exist as free text; client accepts only `structured_answer` and `warn` and refuses any other value (no silent fallback to a default) | protocol-bound |
| fallback token limit | `vlm.backends.<n>.structured_max_tokens` (new, Q2) | integer at least 1 | configurable |
| call budgets | `vlm.budget_calls.<n>` | exists; `ask_user` and `fit_from_pilot` refuse | configurable |
| ledger folder | `vlm.budget_ledger` (new, Q2) | `data_path`, local only | configurable |
| image side, resampling filter, copy format and quality, transport | `vlm.image_max_side`, `vlm.image_resample`, role `image.*` | exist; filter checked against the installed `Image.Resampling` | configurable |
| sampling, logprobs, reasoning, output, `max_tokens`, `extra_body`, `extra_headers` | role fields and backend fields | exist (T-005) | configurable |
| answer letters | argument of the request, from the prompt contract | caller supplies; none in the client | configurable (caller) |
| retryable HTTP status set; `Retry-After`; backoff shape `backoff_s * attempt` | adapter constants | wire classes of HTTP; the linear shape is my choice and is recorded in `implementation-notes.md` | protocol-bound (shape: `defect` risk, flagged for the PM) |
| provider header names and API version string (`anthropic-version`) | adapters | wire constants, overridable by `extra_headers` | protocol-bound |

Audit rows (override test + refusal test) will be filled per row in the completion report.

### 8. Out of this task, noticed

- `prompts/README.md` line 3 shows the link text `tasks/VLM_VERIFIER_RULES.md` while the target is `../docs/rules/VLM_VERIFIER_RULES.md` (the target is right, the text is stale): not mine, one line for the PM.
- Request-result caching for R-031 resume belongs to the S7 stage runner (T-022): the client exposes `request_id`, `request_hash` and the ledger, not a result store.

**Waiting for PM approval of the plan and answers to Questions 1 and 2 (Questions 3 to 5 proceed on the recommended answers if no reply).**

### PM answers (build message, decision 78, pending user review)

1 docs read, at most 8 pages, class `documented`; 2 yes to `dialect`, `structured_max_tokens`, `vlm.budget_ledger`, `structured_answer.v0`; 3 budget accepted with ONE change (decision 92): the ledger lives on shared storage through the storage layer's public calls (one object per admitted request, unique key, count from a listing after the write, refuse and remove own object when the count passes the budget; no process-local lock decides correctness); 4 `file_url` refused on cloud providers at construction; 5 accepted (silently ignored fields go under `Noticed, not done`).

## Steps

(two lines per step; newest last)

1. **Docs read (8 pages used, 5 usable):** OpenAI reference HTTP 403 (not read, stays `assumption`); llama.cpp README read (first 100k of 138k chars); Anthropic messages page read (first 100k of 1.3M chars; response section not reached) and errors page read whole; Gemini page read. Findings that changed the design: **Claude 5.x thinking is on unless `thinking` is sent, and the off value differs per model (Haiku 5.5 `disabled`, Sonnet 5.5 `between_tools`)**; forced `tool_choice` is refused by newer models, so structured output uses `output_config.format`; the Anthropic error body has no `param`; `anthropic-version` is optional on the page and the errors page example shows `2026-10-21`. Notes N127 to N130 written (index not yet updated).
2. **Profile (done):** `dialect`, `structured_max_tokens` (backend), `vlm.budget_ledger` (a one-name folder under the data root), rule `provider_fields` extended, `ReadRule` added, both examples updated, `profile.v0` regenerated, `structured_answer.v0.schema.json` added, `tests/profile/profile_helpers.py` READY_VALUES gets `structured_max_tokens` for the cloud backends. `tests/profile` run once mid-build: 870 passed, 2 skipped (not the final run).
3. **Package written, not yet run (this entry):** `src/curation/vlm/` errors, types, settings, secret, images, ledger (storage-backed, optimistic admission, decision 92), transport (urllib3, redirects off, retries off), scoring, adapters (openai_compatible with 3 dialects, anthropic, gemini), client (probe = first real request, fallback, 400 field drop, retries counted, concurrency). Design choices to record in `implementation-notes.md`: probe is the first real request (no extra call, 2 calls when logprobs are missing); `reasoning.mode: off` is never dropped by a 400 (a failure beats thinking silently on); `engine_native` output transport refused at load (adapter gap); JPEG with alpha becomes PNG with `IMAGE_FORMAT_CHANGED`; `anthropic-version` comes only from `extra_headers`; backoff `backoff_s * attempt`, `Retry-After` honoured up to `timeout_s`.
4. **Package lint/types clean; tests written and green so far (dev runs, not the final run):** `ruff check`, `ruff format --check`, `mypy --strict` clean on `src/curation/vlm` (15 files). Test files in `tests/vlm/`: `doubles.py` (loopback HTTP TEST DOUBLE), `vlm_helpers.py`, `conftest.py` (posix and moto object storage fixtures), `test_vlm_settings.py` (47 passed), `test_vlm_secret.py` (11 passed, 1 skipped: file symlink needs a privilege this Windows account lacks; the directory-link variant ran), `test_vlm_images.py` (passed with secret), `test_vlm_scoring.py` + `test_vlm_ledger.py` (45 passed, both storage backends and a two-process run), `test_vlm_transport.py` (found a REAL defect: a connection with unread bytes was returned to the pool after an oversized answer; fixed in `transport.py` by closing an incompletely read response).
5. **Decisions made during the build (record in implementation-notes):** `reasoning.mode: off` is a required field (never dropped by a 400: failing beats thinking silently on); `reasoning.mode: on` on the generic OpenAI dialect and on Gemini is warned (no explicit switch); every requested profile field is sent or warned (Mapper.finish asserts it; a Hypothesis test checks it per adapter); settings read `vlm.budget_calls.<b>` with the loader's `KeyError` turned into `VlmConfigError`; the ledger folder is a one-name folder under the data root; admission = write, list, refuse and delete own object (proof in `ledger.py` docstring).
6. **Adapter and client tests written and green (dev runs, not the final run):** `test_vlm_adapters.py` 59 passed (build tables per dialect and provider, a Hypothesis test that every requested field is sent or warned on all 5 adapter cases, parser robustness: only `MalformedResponse` ever raised, `named_field` table). The Hypothesis test first failed on a wrong test premise (the sub-settings of a logprobs request that is not sent are not requested either), fixed in the test, not in the adapter. `test_vlm_client.py` 49 passed (probe = first real request, fallback in 2 calls, resume from the stored probe record, 400 field drop remembered, retries counted, `Retry-After` cap, timeout, budget hard across threads, clients and the object backend, concurrency limit, endpoint rotation, image resize, credential leak test with an echoing double, `file_url` refused on cloud). Two test premises were wrong and fixed in the tests: a first token that is not a letter but has a letter among the top tokens is scored (with `outside_mass`), `non_letter_first_token` needs no letter at all among them. `ruff check`, `ruff format --check` clean on `tests/vlm` and `src/curation/vlm`; `ruff --fix` reordered imports in 4 test files because `vlm_helpers`, `doubles` and `storage_fixtures` are not in `known-first-party` of `pyproject.toml` (PM line, not edited).
7. **Mutants, docs, final runs (done):** 14 mutants on a scratch copy (table below); docs updated (S7, gpu-execution, dependencies and `requirements-cpu.txt` comment, contracts/vlm-request.md with the corrections and reasons, implementation-notes, note index N127 to N130); `eol_check` clean; `profile.export --check` no drift; final runs below; scratch cleaned.

## Completion report (T-012a)

**Result per plan step:** all 14 steps built. `src/curation/vlm/` (15 files, about 3,000 lines): errors, types, settings, secret, images, ledger, transport, scoring, three adapters (`openai_compatible` with dialects `llama_server`, `vllm`, `openai_generic`; `anthropic`; `gemini`), client. Profile: `dialect`, `structured_max_tokens`, `vlm.budget_ledger`, rule `provider_fields`, `structured_answer.v0`, both example profiles, `profile.v0` regenerated (the three defects named in the build message are fixed here: the missing schema file, `structured_max_tokens`, `dialect`).

**Checks (run once on the last bytes, through `test_slot.py`, `-n 2`):**
- `tests/vlm`: **244 passed, 1 skipped** (34.1 s). The skip is the file-symlink variant of the key-file containment test, which needs a privilege this Windows account lacks (the directory-link variant ran). Linux would run it.
- `tests/profile`: **888 passed, 2 skipped** (93.4 s; was 870 before the last edit: 9 rows added to `test_validation.py` for `dialect`, `structured_max_tokens` and `vlm.budget_ledger`, three overrides and six refusals, which cover the extended `provider_fields` rule; the two skips are unchanged from before this task).
- `ruff check src tests/vlm tests/profile`: `All checks passed!`. `ruff format --check src tests/vlm tests/profile`: `99 files already formatted`. `mypy src/curation --strict` (pyproject config): `Success: no issues found in 76 source files`. `curation.profile.export --dir contracts/schemas --check`: no output, exit 0 (no drift). `eol_check`: `clean`.
- A grep for the dummy key (`sk-DUMMY`) over the saved test logs: 0 matches; the credential test walks every file of its temp project root (ledger objects, probe records, configs) and asserts the key is only in the key file.

**Tests that fail on `main` and pass now:** the whole `tests/vlm` tree (244): `main` has no `curation.vlm`, so collection fails with `ModuleNotFoundError`; it also lacks the `dialect`, `structured_max_tokens` and `vlm.budget_ledger` profile keys and `structured_answer.v0.schema.json` that the settings tests read. Not run on `main` (a worktree must not touch the main checkout): argued from the missing package, `not_run` as an execution. In `tests/profile` the 9 new rows (override and refusal of the three new keys) fail on `main`, whose model does not know the keys.

**Mutants (14, scratch copy under `.tmp/T-012a/mut`, runner `.tmp/T-012a/mutate.py`, report `.tmp/T-012a/mutants.txt`):**

| # | Changed line | Result |
| --- | --- | --- |
| M1 | retry bound `<` to `<=` (`client.py`) | killed (`retries_stop_at_the_configured_maximum`) |
| M2 | 404 added to the transient statuses | killed (`other_client_errors_and_redirects_are_final[404]`) |
| M3 | budget compare `>` to `>=` (`ledger.py`) | killed (`ledger_counts_every_admission_and_refuses_over_budget`) |
| M4 | a refused admission keeps its object | killed (same test) |
| M5 | image boundary `<=` to `<` (`images.py`) | killed (`max_side_never_upscales`) |
| M6 | first token not stripped (`scoring.py`) | killed (`leading_space_and_duplicate_tokens`) |
| M7 | `scrub` returns the value unchanged | killed (`secret_scrub_text_keys_values_and_nesting`) |
| M8 | a 400 may drop a required field | killed (`a_400_that_names_nothing_droppable...[body1]`) |
| M9 | `Retry-After` not capped by `timeout_s` | killed (`retry_after_is_honoured_but_never_longer...`) |
| M10 | `redirect=False` to `True` alone | **survived, equivalent**: `retries=False` already stops redirects in urllib3 ([N130](../../docs/note/N130-urllib3-request-behaviour.md)); the pair is covered by M10b |
| M10b | `retries=3` and `redirect=True` | killed (`redirect_is_not_followed_and_nothing_reaches_the_target`) |
| M11 | Anthropic `thinking: disabled` not sent | killed (`anthropic_request_shape`) |
| M12 | fallback flag not set after a missing-logprobs probe | killed (`missing_logprobs_at_the_probe_fall_back...`) |
| M13 | a 400 that rejects `logprobs` is not detected | **survived the first time**: no test covered it. Added `a_400_that_rejects_the_logprobs_field_is_a_fallback_at_the_probe_and_a_mismatch_after`; re-run: killed |

Real defects found by the tests (all fixed): a pooled connection with unread bytes was reused after an oversized answer (`transport.py`); a missing `vlm.budget_calls.<b>`, `vlm.image_max_side` or `vlm.image_resample` raised a bare `KeyError` instead of a `VlmConfigError` naming the key.

**Research evidence:** N127 Anthropic Messages and errors (documented, response section not reached), N128 Gemini `generateContent` (documented; auth header and error body not confirmed), N129 llama-server README chat route and the OpenAI reference (documented / assumption: the reference page returned HTTP 403), N130 urllib3 2.8.0 (source-verified, installed source). Docs read: 8 pages of the 8 allowed. Every adapter row that rests on an assumption says so in its adapter docstring and in `contracts/vlm-request.md`; the doubles are labelled and are not evidence for them.

**Configuration audit (row by row; "override" = a test with a non-default value, "refusal" = a test that a bad value is refused; all in `tests/vlm/` unless named):**

| Value | Profile path | Example profile | Override test | Refusal test | Literal class |
| --- | --- | --- | --- | --- | --- |
| provider | `vlm.backends.<n>.provider` | all three | adapter and client tests on each provider; `settings_non_default_values_reach_the_settings` | `settings_refusal_names_the_key[provider=other]` | configurable |
| base URLs | `...base_urls` | main `deploy_required`, dev loopback | `attempts_rotate_over_the_configured_base_urls`; non-default settings test | `[]`, a sentinel item, `http` non-loopback, credentials in the URL, a query string | configurable; https rule safety-bound |
| model id, revision | `...model.{id,revision}` | yes | `request_hash_follows_the_sent_request` (revision change); Gemini `endpoint_auth_and_model_id` | sentinel rows; `not usable in the Gemini URL path` | configurable |
| dialect (new) | `...dialect` | main `deploy_required`, dev `llama_server`, cloud `null` | the three dialect build tables in `test_vlm_adapters.py` | `None`, `other_engine`, sentinel; cloud with a dialect (`cloud_backend_rules`); loader rule `provider_fields` in `tests/profile` | configurable |
| key file | `...api_key_file` | cloud `.secrets/*.key` | `test_vlm_secret.py` (read, strip, BOM), client tests send the key in the auth header | missing file (`the_key_file_is_read_once_per_client...`), outside `.secrets`, directory link, oversized, empty | configurable; `.secrets` name safety-bound |
| max concurrency | `...max_concurrency` | `fit_from_bench` / `design_required` | `requests_run_concurrently_up_to_the_backend_limit_and_no_more` (2) | `0`, sentinel | configurable |
| timeout | `...timeout_s` | yes | `a_request_timeout_is_retried_then_named` (0.3 s) | `0`, `nan`, `True`, sentinel | configurable |
| retries, backoff | `...retries.{max,backoff_s}` | yes | `transient_statuses_are_retried...` (max 2, backoff 0.5), `retry_after...` | `-1`, `-0.5`, sentinel | configurable (the linear `backoff_s * attempt` shape is the one protocol-neutral choice, recorded, flagged for the PM) |
| capability probe | `...capability_probe` | `true` | `probe_off_with_logprobs_just_scores`, `probe_off_and_logprobs_missing_is_a_capability_mismatch` | `"yes"` | configurable |
| fallback policy, param policy | `...scoring_fallback`, `...unsupported_param_policy` | `structured_answer`, `warn` | the fallback flows (single accepted value) | `plain_text`, `drop_silently` | protocol-bound |
| structured token limit (new) | `...structured_max_tokens` | `design_required`, dev 128 | `missing_logprobs_at_the_probe...` (body `max_tokens` equals the backend value), settings override 77 | `0`, sentinel | configurable, no default in source |
| call budget | `vlm.budget_calls.<n>` | `fit_from_pilot` / `ask_user` | `budget_is_hard_across_threads_and_clients` (7), Gemini 2, object backend 3 | `-1`; a sentinel keeps the value and the first request raises `BudgetNotSet` (`test_vlm_ledger.py`) | configurable |
| ledger folder (new) | `vlm.budget_ledger` | `vlm-budget` | non-default `ledger-x` | empty string | configurable |
| image side | `vlm.image_max_side` | `null` (dev 1024) | `image_is_downscaled_to_the_profile_side_and_never_upscaled`, `test_vlm_images.py` | `0`, `"big"`, `True` | configurable |
| resampling filter | `vlm.image_resample` | `lanczos` | non-default `bicubic`; `test_vlm_images.py` | unknown name, sentinel | configurable |
| image format, quality, transport | role `image.*` | jpeg 90 / 95, `data_uri` | resize test (jpeg copy), `file_url_transport_only_for_an_unchanged_absolute_path` | `carrier_pigeon`; `file_url` on a cloud provider refused at construction (`file_url_is_refused_on_a_cloud_provider_at_construction`) | configurable |
| sampling, logprobs, reasoning, output, `max_tokens` | role blocks | yes | the per-dialect and per-provider build tables; Hypothesis `every_requested_field_is_sent_or_warned_property` (5 adapter cases) | a sentinel in any leaf, `max_tokens` 0, mode `guess`, `engine_native` output (`engine_native_output_is_refused`) | configurable |
| `extra_body`, `extra_headers` | backend | `{}` (`anthropic-version` on cloud_claude) | `structured_output_and_extra_body_last`, `extra_headers_and_auth_scheme` | `Authorization`, `x-api-key` in `extra_headers` | configurable |
| answer letters | request argument | n/a | `answer_letters_come_from_the_caller_never_from_the_client` (letters X, Y) | no letters: `VlmConfigError`, nothing counted | configurable (caller), none in the client |

Literals kept in the changed path, classified: `TRANSIENT_STATUSES` {408, 429, 500, 502, 503, 504, 529} protocol-bound (HTTP and [N127](../../docs/note/N127-anthropic-messages-and-errors.md)); `ERROR_TEXT_CHARS = 200` and `MAX_RESPONSE_BYTES` (16 MiB) and `MAX_KEY_FILE_BYTES` (65,536) are bounded parser and diagnostic limits, safety-bound; the provider public endpoints and header names (`x-api-key`, `x-goog-api-key`, `Authorization`) artifact-bound or protocol-bound, `base_urls` overrides the endpoint; the 32-hex object names and the 32-character probe shape key are artifact-bound identities; `THINKING_LEVELS` and the Anthropic `thinking` values are protocol-bound ([N127](../../docs/note/N127-anthropic-messages-and-errors.md), [N128](../../docs/note/N128-gemini-generate-content.md)); `backoff_s * attempt` is the one **defect-risk** literal (a retry shape no user approved, kept linear and recorded); the thread-pool size is derived from the profile (`sum(max_concurrency)`); test constants are test-only. No `defect` literal other than the backoff shape.

**Noticed, not done (for the PM):**
- `pyproject.toml`: `mypy` `files` and `mypy_path` do not list `tests/vlm`; `known-first-party` lacks `vlm_helpers`, `doubles`, `storage_fixtures` (ruff sorted the test imports by the current config); `urllib3` should be a declared runtime dependency of `src/curation/vlm`.
- A user backend that silently ignores a field the profile sets cannot be detected (T-014 live check).
- The Anthropic 400 "temperature and top_p cannot both be specified" names two fields, so it is a `ProviderRejected` rather than a drop.
- Assumptions still open (labelled in the adapters and contract): Anthropic refusal `stop_reason`, Gemini thinking-off field, `logprobsResult` layout, auth header and error body, the OpenAI logprobs layout; `anthropic-version` value comes only from `extra_headers`.
- `Outcome.sent=False` with `BudgetExhausted` also covers a retry refused after its first attempt went out; the ledger count is the truth.
- The ledger count is a listing, linear in the calls; two backends sharing a model with different budgets are refused only among the backends a client was built for.
- The structured-fallback prompt text is the caller's (`fallback_prompt_text`); `prompts/README.md` line 3 shows a stale link text.

**`not_run`:** any live provider or `llama-server` call (a double is not evidence for provider behaviour); the GPU and VRAM discipline (no GPU used, none started); Linux execution (reasoning written per test, CI covers it); the file-symlink containment test (privilege); `tests/vlm` on `main` as an execution; a speed-up measurement of concurrency (only the in-flight limit was tested).

**Git status:** 23 entries, all in scope (profile model, rules, reads, `tests/profile` helper and `test_validation.py`, both example configs, `profile.v0` and `structured_answer.v0` schemas, the docs above, `requirements-cpu.txt`, `src/curation/vlm/`, `tests/vlm/`, notes N127 to N130, this file); nothing committed (the PM commits).

**Current status:** built and verified as above; waiting for the PM's review. **What was already done:** everything in the plan, the doc updates and the note index. **What the next agent must do:** T-022 (stage runner, caching by `request_id` and `request_hash`, routing and calibration), T-014 (live check of the assumption rows, with the user's budget). **What must not be repeated:** the extra probe call (the first real request is the probe); a silent drop of a thinking switch; reading `.secrets/` outside project Python; a hand-written retry or budget outside `ledger.py`.

## AUTO PROGRESS 2026-11-11T15:09:25+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\image-curation-pipeline\.tmp\worktrees\vlm-dev):
  - `## vlm-dev`
  - `M configs/curation.dev.example.yaml`
  - `M configs/curation.example.yaml`
  - `M contracts/schemas/profile.v0.schema.json`
  - `M src/curation/profile/model.py`
  - `M src/curation/profile/reads.py`
  - `M src/curation/profile/rules.py`
  - `M tasks/active/T-012a-vlm-client.md`
  - `M tests/profile/profile_helpers.py`
  - `?? contracts/schemas/structured_answer.v0.schema.json`
  - `?? docs/note/N127-anthropic-messages-and-errors.md`
  - `?? docs/note/N128-gemini-generate-content.md`
  - `?? docs/note/N129-llama-server-chat-route-and-openai-reference.md`
  - `?? docs/note/N130-urllib3-request-behaviour.md`
  - `?? src/curation/vlm/`
  - `... 1 more lines`
- last changed files: `D:\Project_github\image-curation-pipeline\.tmp\worktrees\vlm-dev\tests\vlm\test_vlm_adapters.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\vlm-dev\tasks\active\T-012a-vlm-client.md`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\vlm-dev\tests\vlm\test_vlm_transport.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\vlm-dev\tests\vlm\ledger_child.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\vlm-dev\tests\vlm\test_vlm_ledger.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\vlm-dev\tests\vlm\test_vlm_scoring.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\vlm-dev\tests\vlm\test_vlm_images.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\vlm-dev\tests\vlm\test_vlm_secret.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\vlm-dev\tests\vlm\test_vlm_settings.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\vlm-dev\tests\vlm\vlm_helpers.py`
- last assistant text: Updating the adapters so every requested field is either sent or warned, with no silent skips, before I write their tests.
