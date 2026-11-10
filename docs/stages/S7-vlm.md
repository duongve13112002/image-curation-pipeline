# S7 VLM adjudication

**Purpose.** Decide whether a concept is clearly visible to a person, merging the visibility check into one call. Rules for changing this stage: [VLM_VERIFIER_RULES](../rules/VLM_VERIFIER_RULES.md).

**Input and output.** Representative thumbnail plus concept (`name`, `description`, sibling names from the tree when available), then `vlm_calls` with `p_a`, `p_b`, `p_c`, `p_d`, the scoring mode used and any warning.

**Model.** Whatever the bound backend names (`vlm.backends.<name>.model`); the repository fixes no production VLM (decision 52). The dev profile uses Qwen3.5-4B 2-bit GGUF through `llama-server` ([dev-machine](../dev-machine.md)). Thinking is off for scoring when the backend allows it.

**Backends (decisions 51, 69).** Named backends in `vlm.backends`; each role binds to one (`vlm.roles.<role>.backend`), so the scorer can use the user's backend while calibration or the teacher uses a cloud backend, or the reverse. Providers:

| Provider | What it is | Key |
| --- | --- | --- |
| `openai_compatible` | the user's own backend over HTTP in OpenAI Chat Completions style (production), or `llama-server` on the dev machine | `api_key_file` under `.secrets/` if the backend needs one |
| `anthropic` | Claude API (cloud) | `api_key_file` under `.secrets/` |
| `gemini` | Gemini API (cloud) | `api_key_file` under `.secrets/` |

A cloud provider is used only when the profile selects it and the user has set a call budget (`vlm.budget_calls`); before the first paid call of a run the PM asks the user for that number.

**Scoring modes (decision 53).** A capability probe at start decides the mode per backend and model:
1. `score_first_token` (preferred): the image comes first, then a four-option question ([prompt contract](../../prompts/README.md)); the probabilities of A to D come from the logprobs of the first generated token (`max_tokens=1`, `logprobs`), following VQAScore ([N019](../note/N019-vqascore.md)).
2. `structured_answer` (fallback when the backend returns no token logprobs, for example the Claude API): the model returns JSON with the chosen option and a confidence for each option, validated against a schema. The run logs a warning `SCORING_FALLBACK` and continues.

`P_present = p_C + p_D`; "too small to see" (B) counts as absent under the user's rule; prominence is `p_D`. Each mode is calibrated separately, per backend and model, on ground truth; a calibration never transfers between modes or models.

**Request configuration (R-024).** Sampling, `max_tokens`, logprobs, image encoding and reasoning are per-role profile values mapped by a provider adapter ([contracts/vlm-request.md](../../contracts/vlm-request.md)). A value the provider does not support is dropped with a recorded warning and the run continues (decision 54); the effective request is what `request_hash` stores.

**Decisions.** Never threshold at 0.5: models over-answer yes ([N020](../note/N020-pope.md)); calibrate on ground truth. At most `vlm.max_calls_per_cluster` calls (own concept plus at most two candidates). The four-option prompt is a PM proposal; if it does not beat a Yes/No question in experiment A3, fall back to Yes/No and a separate visibility step.

**Compute.** Depends on the backend, which the user deploys; the client keeps up to `max_concurrency` requests in flight per backend and spreads them over the endpoints in `base_urls`. Image tokens are about one per 32x32 pixels, so thumbnails are resized to about 448 to 768 px (200 to 600 tokens) before sending.

**Depends on.** S6.

**Failure modes.** Yes bias and option-position bias (check by swapping the A to D order on a sample); ambiguous boundaries between B, C and D; cultural items the model does not know; reasoning left on by a backend default; a first token that is not an answer letter; verbal confidences in `structured_answer` are poorly calibrated and need their own fit; cloud quota or rate limits.

**Experiments.** A2 (smoke test on the dev profile), A3 (A to D versus Yes/No), A11 (throughput against the user's backend).

**References.** N017, N019, N020, N049, N055, N057.
