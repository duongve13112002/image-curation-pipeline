# N129 llama-server README (chat route) re-read, and the OpenAI reference (not reachable)

- **Source:** <https://raw.githubusercontent.com/ggml-org/llama.cpp/master/tools/server/README.md> (first 100,000 of 138,720 characters; read through a page-summarising web tool); <https://platform.openai.com/docs/api-reference/chat/create> returned **HTTP 403** and was not read
- **Class:** documented for the README statements; **assumption** for everything attributed to the OpenAI reference
- **Checked:** 2026-11-11
- **Used in:** src/curation/vlm/adapters/openai_compatible.py, tests/vlm (labelled doubles). Extends [N055](N055-llama-cpp-server.md) (source-verified at master by the PM)

## What this project relies on

- **README (documented):** `/v1/chat/completions` is "OpenAI-compatible"; content parts `type: "image_url"` with `image_url.url` as a remote URL, base64 (raw or `data:image/...;base64,`) or a local path with `--media-path` and a `file://` prefix; `-mm, --mmproj` loads the projector. `response_format` accepts `{"type": "json_object"}` or a `json_schema` form (with `schema`, and the OpenAI wrapper form). `chat_template_kwargs` is a JSON object (example `{"enable_thinking": false}`); `reasoning_effort` `none` disables reasoning, other values go to the template; reasoning text returns in `reasoning_content`. A `usage` object (`completion_tokens`, `prompt_tokens`, `total_tokens`) and `timings` are returned. Authentication: `--api-key`, `--api-key-file` or `LLAMA_API_KEY`; the chat example sends `Authorization: Bearer no-key`. `GET /health` (also `/v1/health`) returns 200 `{"status": "ok"}` and `503` with `{"error": {"code": 503, "message": "Loading model", "type": "unavailable_error"}}` while the model loads; `GET /props` returns `default_generation_settings`, `total_slots`, `modalities` and more.
- **From N055 (source-verified at master):** the chat route reads `logprobs` and maps it to `n_probs = top_logprobs` (default 20); structured output fields as in N055.

## Not verified (assumptions; each has a test that says so)

- The README does **not** describe `logprobs`, `top_logprobs` or the response layout `choices[0].logprobs.content[i].top_logprobs[]` for the chat route (probabilities are documented for `/completion` as `n_probs` and `completion_probabilities`). The parser reads the OpenAI layout `choices[0].logprobs.content[i].{token, logprob, top_logprobs[].{token, logprob}}` from recollection of the OpenAI reference; a reply without it is "no logprobs", never a guess.
- How the route treats unknown request fields, the status and body of a 400 or 401, and `max_tokens`/`stop` handling are not documented in the part read. The OpenAI error object `{"error": {"message", "type", "param", "code"}}`, `choices[0].finish_reason`, `message.refusal` and the `Retry-After` header are recollection of the OpenAI reference.
- The experiment A2 smoke test (T-014) is the only place these are confirmed on the user's build.
