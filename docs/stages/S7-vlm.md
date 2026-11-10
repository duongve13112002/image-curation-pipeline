# S7 VLM adjudication

**Purpose.** Decide whether a concept is clearly visible to a person, merging the visibility check into one call. Rules for changing this stage: [VLM_VERIFIER_RULES](../rules/VLM_VERIFIER_RULES.md).

**Input and output.** Representative thumbnail plus concept (`keywords`, `description`, sibling keywords from the tree when available), then `vlm_calls` with `p_a`, `p_b`, `p_c`, `p_d`, the scoring mode used and any warning.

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

**Image preparation (decision 89).** Before every request the image is prepared by one profile value, `vlm.image_max_side` (maximum longest side in pixels; one value for every provider, role and request form). `null` (the default) sends the original image untouched. A positive integer N sends the image unchanged when its longest side is at most N, otherwise a copy downscaled with the aspect ratio kept so the longest side is N; an image is never upscaled. Validation: `null` or a positive integer, anything else refused at load. The value enters this stage's config hash, so resume is bound to it; calibration is per value, because the probability depends on the pixels sent (a changed value needs a new fit). The dev profile sets 1024. PM proposals, pending the user's review: the resampling filter (`vlm.image_resample`) and the format and quality of the copy (`image.format`, `image.jpeg_quality`) are profile values, never source constants; the original file is never modified (the copy lives in memory or under `data_root`). Tests (S7 code task): `test_vlm_image_max_side_null_sends_original`, `test_vlm_image_max_side_downscales_keep_ratio`, `test_vlm_image_max_side_never_upscales`, `test_vlm_image_max_side_override_1024`, `test_vlm_image_max_side_zero_or_non_integer_refused`, `test_vlm_image_max_side_in_config_hash`.

**Request configuration (R-024).** Sampling, `max_tokens`, logprobs, image encoding and reasoning are per-role profile values mapped by a provider adapter ([contracts/vlm-request.md](../../contracts/vlm-request.md)). A value the provider does not support is dropped with a recorded warning and the run continues (decision 54); the effective request is what `request_hash` stores.

**Decisions.** Never threshold at 0.5: models over-answer yes ([N020](../note/N020-pope.md)); calibrate on ground truth. At most `vlm.max_calls_per_cluster` calls (own concept plus at most two candidates). The four-option prompt is a PM proposal; if it does not beat a Yes/No question in experiment A3, fall back to Yes/No and a separate visibility step.

**Keyword verification (decisions 79, 81, 84; an image with no verified keyword goes to review, approved; the two forms below are a PM proposal [P], pending the user's review).** The folder is the unit of verification: the prompt carries the whole description and all keywords, and a composite `present` gives the image every keyword. Only images in band `partial` (S6; composite check not passed, multi-keyword concepts) get per-keyword verification, inside `vlm.budget_calls` and `vlm.max_calls_per_cluster`; keywords are queued by S3 keyword score, and a keyword left unverified when a cap or the budget is spent leaves the image in review, never rejected. Every per-keyword probability must be calibrated exactly like the existing output (R-006, [VLM_VERIFIER_RULES](../rules/VLM_VERIFIER_RULES.md) 3 and 6): per (mode, provider, model, prompt), on ground truth, never at 0.5. A first-token distribution is a single choice, so one generated subset cannot give a calibrated probability per keyword. Two forms are specified; `vlm.keyword_verification.form` stays `fit_from_gt` until experiment A16 chooses:
1. `per_keyword_calls`: one call per keyword with the same four-option prompt (the keyword as the subject, the folder description as context). Calibrated with the existing machinery (`score_first_token` or `structured_answer`). Cost: up to one call per keyword per partial image.
2. `subset_call`: one call per image, `structured_answer` returning, for each keyword, an option and a confidence, schema-validated; calibrated as its own mode with its own fit (`SCORING_FALLBACK` applies where logprobs are absent). Cost: one call, but verbal confidences are the weakest calibrated signal ([N020](../note/N020-pope.md)).

A16 (on ground truth, per backend and model) compares calibration quality (reliability and the recall of gold keywords at the precision target, with intervals), call count and position bias, and picks by those numbers, not by assertion. Result: the verified keywords become the image's tags (`RETAGGED` when another concept, `KEYWORD_SUBSET` when a subset of the own keywords), and no verified keyword sends the image to review (`UNCERTAIN_CONCEPT`). Thresholds: `vlm.keyword_verification.p_min`, `fit_from_gt`. No keyword list, regular expression or per-language rule decides anything (R-032).

**Compute.** Depends on the backend, which the user deploys; the client keeps up to `max_concurrency` requests in flight per backend and spreads them over the endpoints in `base_urls`. Image tokens are about one per 32x32 pixels, so `vlm.image_max_side` sets the cost of a call (decision 89); the source never resizes on its own.

**Depends on.** S6.

**Failure modes.** Yes bias and option-position bias (check by swapping the A to D order on a sample); ambiguous boundaries between B, C and D; cultural items the model does not know; reasoning left on by a backend default; a first token that is not an answer letter; verbal confidences in `structured_answer` are poorly calibrated and need their own fit; cloud quota or rate limits.

**Experiments.** A2 (smoke test on the dev profile), A3 (A to D versus Yes/No), A11 (throughput against the user's backend), A16 (per-keyword calls versus one subset call).

**References.** N017, N019, N020, N049, N055, N057.
