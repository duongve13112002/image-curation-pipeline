# N128 Gemini API `generateContent`

- **Source:** <https://aistudio.google.com/api-reference/generate-content> (the old `ai.google.dev/api/generate-content` redirects here)
- **Class:** documented (read through a page-summarising web tool by the T-012a developer, not as raw markdown; the summary said the generation fields appear in the page's auth-token section, so their placement in the request body is itself unconfirmed)
- **Checked:** 2026-11-11
- **Used in:** src/curation/vlm/adapters/gemini.py, docs/stages/S7-vlm.md

## What this project relies on

- **URL:** `POST /v1beta/models/{model}:generateContent`.
- **Request (documented):** `Content` has `parts` and an optional `role` (`user` or `model`); an image part is `inlineData` with `mimeType` and `data` (camelCase only on the page). Generation fields named on the page: `temperature`, `topP`, `topK`, `maxOutputTokens`, `stopSequences`, `seed`, `presencePenalty`, `frequencyPenalty`, `responseLogprobs`, `logprobs`, `responseMimeType`, `responseJsonSchema`, and `thinkingConfig` with `thinkingBudget` and `thinkingLevel` (values `MINIMAL`, `LOW`, `MEDIUM`, `HIGH`).
- **Response (documented):** `candidates[].content`, `candidates[].finishReason` (values include `STOP`, `MAX_TOKENS`, `SAFETY`, `RECITATION`, `MALFORMED_FUNCTION_CALL`, `CONTINUATION` and others), `candidates[].logprobsResult` with `topCandidates` and `chosenCandidates`, each entry having `token`, `tokenId` and `logProbability`; `promptFeedback.blockReason` (values include `SAFETY`, `OTHER`, `BLOCKLIST`, `PROHIBITED_CONTENT`, `IMAGE_SAFETY`); `usageMetadata`.

## Not verified (assumptions; each has a test that says so)

The authentication header (`x-goog-api-key`; the adapter never puts a key in a URL); `responseSchema` (the page lists only `responseJsonSchema`); the error codes and body shape (`429 RESOURCE_EXHAUSTED` and the `error` object); whether the named model returns logprobs; which `thinkingConfig` field turns thinking off for that model; the exact `topCandidates` nesting (`topCandidates[].candidates[]` is assumed from recollection).
