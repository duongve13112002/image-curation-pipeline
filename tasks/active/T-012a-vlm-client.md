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

(to be written by the developer)
