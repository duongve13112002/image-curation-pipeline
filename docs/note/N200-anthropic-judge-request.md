# N200 Anthropic Messages request for the aesthetic judge (system prompt, text, image, text)

- **Verified by:** T-QJCLOUD Step 0, 2026-11-19. Installed source and existing notes only; no network, no provider call.
- **Used in:** T-QJCLOUD design (`experiments/aesthetic/qjudger_anthropic.py`, planned); reuses `src/curation/vlm/adapters/anthropic.py` constants and `parse`.
- **Installed code (source-verified):** no `anthropic` SDK is in `.venv` (site-packages hold `urllib3` 2.8.0 only; the adapter docstring says "No SDK is used", `anthropic.py:1`). The request goes through `curation.vlm.transport.Transport` with `AuthScheme("x-api-key", "")` (`anthropic.py:83-84`). The adapter's `build` takes one `prompt_text` and one image, image first, and has no `system` field (`anthropic.py:86-101`), so it cannot build the judge layout; `parse(doc)` needs no backend and is reusable (`anthropic.py:206-232`).

## Claims

| Claim | Source | Class |
| --- | --- | --- |
| Body fields `model`, `max_tokens` (required), `messages`, `system` (top-level), `stop_sequences`, `thinking`, `output_config`; header `anthropic-version` optional | N127 (Messages page, first 100,000 characters) | documented |
| Image block `{"type":"image","source":{"type":"base64","media_type":...,"data":...}}`; media types jpeg, png, gif, webp | N127, N172; `anthropic.py:39,63-72` | documented, source-verified |
| A user turn may hold text, image, text in that order (the adapter already sends a text label, an image, then text for several images) | N198 (vision page examples), `anthropic.py:92-97` | source-verified |
| `temperature`, `top_p`, `top_k` are removed in API version `2026-10-21`: a 400 on every model; no `seed` or `repetition_penalty` field exists | N127 (versioning page and experiment `row8b-route-2`) | documented, experiment |
| Thinking off for Haiku 5.5 is `{"thinking":{"type":"disabled"}}` at effort `high` or below; the value depends on the model, so it is a profile fragment | N127, `anthropic.py:151-155`, `configs/curation.example.yaml:496` | documented |
| Image limits: 128 MB per request on the first-party API, 8000x8000 px per image, 5 MB per base64 image on some cloud platforms | N198 | source-verified (page lines) |
| Billing count: `usage.output_tokens` is the inclusive billing total; `usage.input_tokens`; `stop_reason` values `refusal` and `max_tokens` (200 status, billed) | N127 (usage section, structured-output page) | documented |
| Errors: body has no `param`; 401, 402, 403 refuse the key or account; 429 spend cap has no `retry-after`; 529 overload; 408, 429, 5xx transient | N127; `client.py:71-74` | documented |
| The first-party API downscales an image whose long edge is above a documented size, so a 1024 px square is sent as is | not read in this task | assumption: the build re-reads the vision page before code |

## Still not verified (the build re-reads the raw pages before code, Research evidence rows R9-R11 of the task file)

The `system` field type (string or text blocks) and the exact text/image/text acceptance on the first-party API; the current `anthropic-version` value (N127 says only that `2026-10-21` is the page's example); whether the Messages body accepts an unknown key (`row8b-route-2` shows `Extra inputs are not permitted`, so the judge sends none).
