# VLM request contract

Every VLM call is built from a **role** in the profile (`vlm.roles.<name>`) plus the **backend** the role binds to (`vlm.roles.<name>.backend`, defined in `vlm.backends.<backend>`). The profile uses engine-neutral keys; an adapter maps them to the request of the engine. The profile side is validated by the T-005 loader (`src/curation/profile/`); the request adapters are `src/curation/vlm/adapters/` (T-012a, [S7](../docs/stages/S7-vlm.md)). Requirements R-024, R-026; providers (`openai_compatible`, `anthropic`, `gemini`) per decision 51; warn-and-continue per decision 54.

## Rules

1. **Every field is required** in a non-template profile; there are no implicit sampling defaults. llama.cpp's own server defaults are not neutral (temperature 0.8, top_k 40, top_p 0.95, min_p 0.05, repeat_penalty 1.1; [N055](../docs/note/N055-llama-cpp-server.md)), so a scorer role must state neutral values explicitly: temperature 0, top_p 1.0, top_k 0 (disabled), min_p 0.0, penalties 0.0, repetition_penalty 1.0.
2. **Warn and continue on unsupported parameters (decision 54).** A value the provider cannot take is dropped from the request with a `PARAM_UNSUPPORTED` warning naming the field, recorded in `vlm_calls.warnings`, and the run continues (`vlm.backends.<backend>.unsupported_param_policy: warn`); it is never dropped silently. Provider-specific fields not covered below go in `vlm.backends.<backend>.extra_body` and are merged last.
3. **Reasoning is a profile value.** `reasoning.mode` (`off`, `on`, `auto`), `reasoning.effort` (`none`, `minimal`, `low`, `medium`, `high`, `xhigh`, `max`, `backend_default`) and `reasoning.budget_tokens`; the name of the template switch (`enable_thinking` for Qwen templates) is the profile value `reasoning.template_kwargs_key`, never hard-coded. The scorer role uses `mode: off` ([VLM_VERIFIER_RULES](../docs/rules/VLM_VERIFIER_RULES.md)); the ground-truth teacher role uses `mode: on`.
4. **Scoring reads raw logprobs when they exist.** Without token logprobs (for example the Claude API) the role switches to `mode: structured_answer`: JSON with the chosen option and a confidence per option, schema-validated, with a `SCORING_FALLBACK` warning (decision 53). For `mode: score_first_token` the probabilities come from logprobs of the first generated token over the answer letters. Sampling parameters must not change them: the smoke test sends the same image with different `top_k`, `top_p` and penalties and requires the four letter probabilities to stay equal within a stated tolerance (invariance test). If a letter is missing from `top_n`, the call is stored with `incomplete_letters` and its probability is bounded by the smallest returned logprob, never guessed.
5. **Calibration is bound to the request.** `vlm_calls.request_hash` hashes the role, prompt id, image settings, sampling, logprobs, reasoning, backend engine and version, and model revision. A calibration fitted for one hash is not valid for another.
6. **Structured output and first-token scoring do not mix.** A `score_first_token` role must use `output.format: none`: constrained decoding changes the token distribution; `structured_answer` uses a schema. A `generate` role may use `json_object` or `json_schema`.
7. **Validate after the engine.** With any structured format `output.validate_response` must be true: the response is parsed and validated against the schema file; an invalid response is stored as `schema_invalid` and counted, never repaired by guessing. A constrained engine does not remove this check.
8. **Schemas are files.** JSON Schema draft 2020-12 files in [schemas/](schemas/), versioned in the name (`teacher_label.v0`); a change is a new version; `vlm_calls` stores `schema_id` and `schema_hash`. The role itself has a schema, [vlm_role.v0](schemas/vlm_role.v0.schema.json), for the final form of a profile role.
9. **Reasoning with structured output is unverified**: whether the constraint applies before or after thinking text depends on the engine and parser; test it in experiment A2 before using both together.

## Role fields

| Key | Meaning |
| --- | --- |
| `mode` | `score_first_token` (S7 with logprobs), `structured_answer` (S7 fallback) or `generate` (teacher, concept tree) |
| `prompt_id`, `image.{format, jpeg_quality, transport}` | Prompt contract id; encoding of a downscaled copy and the transport (`data_uri` or `file_url`); an unchanged image keeps its original bytes |
| `vlm.image_max_side` (one value for every role, provider and request form; decision 89) | `null`: the original image is sent untouched. A positive integer N: an image whose longest side is at most N is sent unchanged; otherwise a copy is downscaled, aspect ratio kept, so that the longest side is N (never upscaled). Anything else is refused. The value is in the S7 config hash and in `request_hash`, so resume and calibration are bound to it. PM proposal pending review: the resampling filter (`vlm.image_resample`) and the format and quality of the copy are profile values; the original file is never modified (the copy lives in memory or under `data_root`) |
| `max_tokens`, `sampling.{temperature, top_p, top_k, min_p, presence_penalty, frequency_penalty, repetition_penalty, seed, stop}` | Generation limits and sampling |
| `logprobs.{enabled, top_n, mode, answer_tokens_only}` | Token logprobs; `mode` is `raw` or `processed`; `answer_tokens_only` restricts generation to the answer letters where the engine supports it |
| `reasoning.{mode, effort, budget_tokens, template_kwargs_key}` | Thinking control |
| `output.{format, schema_id, strict, transport, validate_response}` | `format` is `none`, `json_object` or `json_schema`; `schema_id` names a file in `contracts/schemas/`; `strict` asks the engine for strict schema adherence; `transport` is `response_format` (the OpenAI field) or `engine_native` (for example vLLM `structured_outputs`); `validate_response` is always present in a profile role and must be `true` when the format is not `none` |

A role carries `backend`, the name of an entry in `vlm.backends` (the loader refuses an unknown name); `image` has no `long_side` (the size is the one profile value `vlm.image_max_side`, decision 89); a `structured_answer` role names its `output.schema_id`, a file in `contracts/schemas/` that the loader checks is a valid draft 2020-12 schema. A role is validated against [vlm_role.v0](schemas/vlm_role.v0.schema.json); at inspect level a role of a template may still hold sentinels.

## Backend fields (`vlm.backends.<name>`)

| Key | Meaning |
| --- | --- |
| `provider` | `openai_compatible`, `anthropic` or `gemini` |
| `base_urls` | list of endpoints, tried in rotation; required for `openai_compatible` (the route `/chat/completions` is appended), optional for the cloud providers (empty: the provider's public endpoint; a value replaces it, for a proxy or a test double). A non-loopback endpoint must be `https`; a URL with credentials in it is refused |
| `dialect` | `openai_compatible` only (T-012a): `llama_server`, `vllm` or `openai_generic`, the field names of the engine behind the endpoint; `null` for the cloud providers; never inferred from the URL or the model name |
| `structured_max_tokens` | token limit of a `structured_answer` request (the fallback of a first-token role, whose own `max_tokens` is 1); no default in source |
| `api_key_file` | a file under `.secrets/` (required for the cloud providers); `null` when the backend needs none. Never opened by the loader |
| `model.{id, revision}` | model identity; `revision` is a pinned string, `null` for a cloud model that has none, or a sentinel: `pin_required` (a revision this project pins) or `deploy_required` (a model on the user's own backend, whose revision the user states) |
| `model.{source, file, mmproj_file}` | optional: where a local artifact comes from (for example a GGUF file and its projector) |
| `extra_headers`, `extra_body` | provider-specific additions, merged last (rule 2); `{}` when none. `extra_body` is **deep-merged** key by key into the built body (a nested object is never replaced whole); a value that changes a built field is applied and warned as `PARAM_OVERRIDDEN` naming `vlm.backends.<backend>.extra_body.<path>`; an override of the model, the messages or a required field (`max_tokens`, the thinking-off switch while `reasoning.mode` is `off`) is refused when the client is built. `extra_headers` merge case-insensitively and cannot replace the auth header |
| `max_concurrency`, `timeout_s`, `retries.{max, backoff_s}` | request limits, all profile values; `timeout_s` bounds the whole request, not each socket read |
| `retries.retry_429_without_retry_after` | required boolean: whether a 429 with no `Retry-After` header is retried (`false` for `anthropic`: its spend-cap 429 has none and keeps failing, N127; `true` in the other example backends). PM decision pending user review (T-012a fix round 1, choice A) |
| `retries.max_retry_after_s` | required seconds: the longest `Retry-After` the client waits for; above it the request ends without another send as `QuotaExhausted` (429) or `ProviderUnavailable`. PM decision pending user review (choice A) |
| `retries.jitter` | required fraction 0 to 1 added to a retry wait (`wait * (1 + jitter * u)`, `u` a hash of the request id and the retry number: repeatable, no random source) |
| `thinking_off_wire` | the object sent as `thinking` when `reasoning.mode` is `off`: **required for `anthropic`** (a non-empty map of text to text; `deploy_required` until the user names it), `null` and refused if set for any other provider. The source types no provider value (T-012a fix round 1, choice B, PM decision pending user review) |
| `capability_probe`, `scoring_fallback`, `unsupported_param_policy` | the probe at start, the structured-answer fallback and the warn-and-continue policy |

`vlm.budget_calls` has exactly one entry per backend: a non-negative integer, `ask_user` or `fit_from_pilot` (decision 88). A sentinel sends nothing: the first request raises `BudgetNotSet`. `vlm.budget_ledger` (T-012a, decision 92) is the one-name folder under `data_root` that holds the shared call ledger; the budget counts per (provider, model id) across runs and processes, so two backends on the same model must carry the same number.

## Engine mapping

Provider adapters (T-012a). Class: **documented** from the provider pages ([N127](../docs/note/N127-anthropic-messages-and-errors.md), [N128](../docs/note/N128-gemini-generate-content.md), [N129](../docs/note/N129-llama-server-chat-route-and-openai-reference.md)); **assumption** where a note says so (the OpenAI reference page was not readable; the Anthropic response section was not reached; the Gemini auth header, error body and logprobs layout). A double in the tests is never evidence for them.

**Open assumptions (nothing below is verified against a live provider; each is also in the task file's list):** Anthropic `temperature`, `top_p`, `top_k` and `stop_sequences` as top-level fields (N127 lists the request fields but the page was read for thinking, output and errors, not sampling); the Anthropic response shape (`content[].text`, `stop_reason: refusal`, `usage`); the Gemini auth header, the nesting of `logprobsResult.chosenCandidates` and `topCandidates` (nested and flat fallback), `finishReason` and `promptFeedback.blockReason` strings; OpenAI `message.refusal` and `finish_reason: content_filter`; `Retry-After` read as delta-seconds only (an HTTP date is treated as absent: the backoff applies); the llama-server 400 body and `error.param`; `reasoning_effort: "none"` on `openai_generic`.

| Profile key | `anthropic` (Messages) | `gemini` (`generateContent`) |
| --- | --- | --- |
| route, key | `<base>/v1/messages`, header `x-api-key`; `anthropic-version` only if the profile's `extra_headers` carry it | `<base>/v1beta/models/<model.id>:generateContent`, header `x-goog-api-key` (assumption), never `?key=` |
| image | `{"type": "image", "source": {"type": "base64", ...}}`, media types jpeg, png, gif, webp (MPO is sent as `image/jpeg`; any other decodable format is re-encoded in the role's format with `IMAGE_FORMAT_CHANGED`) | `inlineData {mimeType, data}` |
| sampling (assumption: field names and placement) | `temperature`, `top_p`, `top_k`, `stop_sequences`; `min_p`, penalties, `repetition_penalty` and `seed` are not in the API: dropped with `PARAM_UNSUPPORTED` | `generationConfig`: `temperature`, `topP`, `topK`, `presencePenalty`, `frequencyPenalty`, `seed`, `stopSequences`, `maxOutputTokens`; `min_p` and `repetition_penalty` dropped |
| `logprobs.*` | no token logprobs: the role is on the `structured_answer` fallback from the start | `responseLogprobs`, `logprobs` (count); `mode` and `answer_tokens_only` dropped |
| `reasoning.*` | thinking off is the profile's `thinking_off_wire` object (N127: `{"type": "disabled"}` for Haiku 5.5, Sonnet 5.5 needs `between_tools`; no value is typed in the source) and is always sent (an omitted field means adaptive thinking on); `on` is `enabled` with `budget_tokens`, or `adaptive`; `effort` goes to `output_config.effort` | off is `thinkingConfig {thinkingBudget: 0}` (assumption); `on` with `budget_tokens` is `thinkingBudget`, with `effort` it is `thinkingLevel` |
| `output.format: json_schema` | `output_config.format {type: json_schema, schema}` (a forced `tool_choice` is refused by the newer models); `json_object` has no equivalent and is dropped | `responseMimeType: application/json`, `responseJsonSchema` |

The OpenAI-compatible adapter sends, per `dialect`: `top_k`, `min_p` as top-level fields on `llama_server` and `vllm` and drops them on `openai_generic`; `repetition_penalty` as `repeat_penalty` (`llama_server`), `repetition_penalty` (`vllm`) or drops it; `reasoning.mode` as `chat_template_kwargs {<template_kwargs_key>: bool}` (`llama_server`, `vllm`) or `reasoning_effort: none` (`openai_generic`, off only). Every field the profile requests is sent or dropped with a warning; `max_tokens` and `reasoning.mode: off` are required fields, never dropped (a 400 that names one is a `ProviderRejected`).

Corrections to the table below, with the reason: `top_k`, `min_p` and `repetition_penalty` are sent as top-level fields, not through `extra_body`, because both engines read them there (the same fields N055 and the vLLM source list); `logprobs.answer_tokens_only: true` is dropped with a warning on every engine, including vLLM, because `allowed_token_ids` needs the token ids of the letters, which need the engine's tokenizer, and the client has none (a profile that needs it sets `extra_body`). `output.transport: engine_native` is refused when the client reads the profile (an adapter gap, a deviation from rule 2's merge-last advice: `extra_body` is the route for an engine-native field). `output.strict` is sent only on the `response_format` form; where a provider has no such flag it is dropped with a warning.

Status: **src** = verified in source by the PM on 2026-11-09 (vLLM v0.11.0 `ChatCompletionRequest`, llama.cpp master `server-common.cpp`); **doc** = in a README or guide; **A** = not verified, test in experiment A2. The pinned versions may differ ([N016](../docs/note/N016-vllm-torch-pin.md): vLLM 0.33.0).

| Profile key | OpenAI field | vLLM | llama.cpp server |
| --- | --- | --- | --- |
| `temperature`, `top_p`, `seed` | same | same, src | same; defaults 0.8, 0.95, random (doc) |
| `top_k`, `min_p` | not in the OpenAI schema | `top_k`, `min_p`, src (via `extra_body`) | `top_k` (default 40), `min_p` (default 0.05), doc |
| `presence_penalty`, `frequency_penalty` | same | same, src (default 0.0) | same, default 0.0, doc |
| `repetition_penalty` | not in the OpenAI schema | `repetition_penalty`, src | named `repeat_penalty` (default 1.1), doc |
| `max_tokens`, `stop` | same | same, src (`max_completion_tokens` also exists) | A |
| `logprobs.enabled`, `logprobs.top_n` | `logprobs`, `top_logprobs` | both, src | chat route maps `logprobs` to `n_probs = top_logprobs` (default 20 when absent), src |
| `logprobs.mode` | - | server flag `--logprobs-mode` (default raw, [N017](../docs/note/N017-vllm-sampling-params.md)); per-request form A | `post_sampling_probs` per request (doc); by default pre-sampling logits are used (src) |
| `logprobs.answer_tokens_only` | - | `allowed_token_ids`, src (via `extra_body`) | no equivalent; `logit_bias` changes probabilities and is not used, so the adapter drops `true` with `PARAM_UNSUPPORTED` (rule 2) |
| `reasoning.mode` | - | `chat_template_kwargs {<template_kwargs_key>: bool}`, src | same, src; or `reasoning_effort: none` disables, src |
| `reasoning.effort` | `reasoning_effort` | `low`, `medium`, `high` only, src | any level is passed to the template; `none` disables, src; server flag lists minimal to max (doc) |
| `reasoning.budget_tokens` | - | no request field found, A | server flag `--reasoning-budget` (server-wide, doc) |
| `output.format: json_object` | `response_format {type: json_object}` | `response_format`, src | `response_format` `json_object` with optional `schema`, src |
| `output.format: json_schema` | `response_format {type: json_schema, json_schema: {name, schema, strict}}` | `response_format` with `name`, `schema`, `strict`, src; native alternatives `guided_json` and `structured_outputs` (names at v0.11.0; later versions may differ, A) | `response_format` `json_schema` (nested or flat `schema`), or the native `json_schema` field, src; `strict` is not read in the code seen, A |
| response reasoning text | - | `include_reasoning` bool, src | `reasoning_format` `none` or `deepseek`, doc |

## Stored with every call

`vlm_calls` keeps `schema_id`, `schema_hash`, `request_hash`, `engine`, `engine_version`, `reasoning_mode`, `incomplete_letters` and the raw top logprobs, so a calibration or an audit can be replayed ([contracts/README.md](README.md)).

## Tests (planned)

Mapping contract test per engine from a table of profile fragments to request bodies; warning tests for an unsupported field (dropped, warned, run continues); the invariance test above; a test that a missing required field is refused; a probe test with a fake server labelled as a double; schema tests: every file in `schemas/` is a valid draft 2020-12 schema, sample outputs validate, an invalid output is recorded as `schema_invalid`, and a scorer role with a structured format is refused.
