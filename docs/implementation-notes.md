# Implementation notes

Decisions, deviations, assumptions, tradeoffs, rejected alternatives and risks, with links (AGENTS.md section 9). A proposal here is never an approval.

## 2026-11-11 multi-keyword concepts (latest)

- **User input:** decisions 79 and 81 and standing rule S36 ([DECISIONS_INDEX](../tasks/DECISIONS_INDEX.md)). The specs now describe an ordered keyword list per concept; the work is documentation only, no code.
- **PM proposals, pending the user's review (none is approved):**
  1. Folder-name fallback is one keyword, never split.
  2. Data problems never stop a run: an empty piece is dropped, an exact duplicate (after NFC and trimming) keeps its first occurrence, both listed in `concepts.keyword_problems`; with no keyword left the next source applies (CSV, then folder name).
  3. Configuration problems are refused: separator missing, empty, or equal to `export.tag_separator` at profile load; a keyword containing `export.tag_separator` when concepts are loaded (S3), before any GPU work, listing every offender.
  4. Keywords compare after NFC only (no case or accent folding: a language rule, S36); `Áo bà ba` and `áo bà ba` are two tags.
  5. Per-keyword scores live in a new S3 table `keyword_scores`; S6 gets a band `partial` for multi-keyword concepts whose composite check did not pass; a composite-absent image is never rejected on the composite alone, it goes through keyword evidence, then review. This raises the review rate of multi-keyword folders; measure it in A6.
  6. S7 per-keyword verification, partial band only, inside the call budget; two forms, `per_keyword_calls` and `subset_call`, chosen by new experiment A16 on ground truth, not by assertion. A one-token logprob distribution gives no per-keyword probability from a single generated subset, hence the two forms. A16 is not yet in the proposal's A1 to A15 list: the PM adds it to the plan.
  7. New reason code `KEYWORD_SUBSET` (an image kept with a subset of its own keywords); `RETAGGED` stays for another concept. `concepts.max_tags` counts distinct keyword texts.
  8. Gold gives positives only: no negative label exists for one keyword of a multi-keyword folder, so partial-match scenarios carry silver negatives.
- **Profile keys added to the example (values `fit_from_gt` or default):** `input.folder_mode.keyword_separator: "|"`, `router.keyword_present_p_min`, `vlm.keyword_verification: {form, p_min}`.
- **Tests T-005 must add:** override (separator `;` splits line 1 and the CSV name column the same way; a non-default `export.tag_separator`), refusal (separator missing, empty, equal to `export.tag_separator`; keyword containing `export.tag_separator`, with the offender list and before any GPU stage), data-problem tests (empty piece, duplicate, nothing left falls to CSV then folder name, folder name `A | B` stays one keyword), a shared keyword across folders is one tag, and Hypothesis property tests for the splitter (NFC, trimming, order, idempotence).
- **Not done:** no code, no experiment; thresholds stay `fit_from_gt`.

## 2026-11-09 MinIO, RWX PVC and the Kubernetes layout

- **User input:** MinIO; RWX PVC mounted in the VS Code pod; raw and durable results on MinIO, PVC as scratch; GPU Jobs mount the same PVC; the user built the environment and wants no I/O bottleneck; code is deployed by the user (decisions 17 to 22).
- **Risk found:** the MinIO community repository was archived on 2026-04-25 ([N089](note/N089-minio-repository-status.md)); the deployed edition is unknown, so probes run at start.
- **Interpretations:** decision 21 is read as "the agent does not create Jobs"; decision 22 means no credential or path in code. Both await confirmation.
- **Design added:** deployment overlay, scratch tiers, bottleneck map, benchmark matrix, proposals P12 to P14.
- **Agent-read, not re-read:** N089 to N092. **Not done:** no benchmark, no check of the user's MinIO build.

## 2026-11-09 request configuration, structured output and storage (later still)

- **User input:** UD-Q2_K_XL chosen (decision 13); VLM request fields incl. top-k, top-p, penalties, thinking and effort (14); work fast on SSD, S3 and PVC (15); `json_schema` and schema format (16).
- **Verified in source by the PM:** vLLM v0.11.0 `ChatCompletionRequest` fields and llama.cpp master chat-route handling of logprobs, reasoning and `response_format`; llama.cpp server defaults are not neutral ([vlm-request](../contracts/vlm-request.md)).
- **Agent-read, not re-read:** storage facts N058, N059, N082 to N087 (Haiku research agent); N088 is an assumption.
- **Interpretation:** "schema format" is read as the schema file format for structured output and profile roles (JSON Schema 2020-12 files in `contracts/schemas/`); schemas for the whole profile and manifest are planned in T-005.
- **Proposals added:** P10 (request rules), P11 (storage layer). Rule files now say `data_root` may be a URI.
- **Not done:** no storage benchmark; no check of S3-compatible vendors; structured output together with thinking is untested.

## 2026-11-09 dev machine and OpenAI-compatible VLM (later the same day)

- **User input:** RTX 5070 8 GB dev machine, test with Qwen3.5-4B 2-bit GGUF (decision 12). Files and sizes verified in [N056](note/N056-unsloth-qwen3-5-4b-gguf.md); llama.cpp and vLLM protocol facts in [N055](note/N055-llama-cpp-server.md) and [N057](note/N057-vllm-openai-server.md).
- **PM proposals added:** P8 (OpenAI-compatible protocol for S7), P9 (dev results are plumbing only); the 2-bit file choice is an open question.
- **Unverified:** logprobs and `allowed_token_ids` on the chat route of both servers; Blackwell and Windows support in llama.cpp; 2-bit quality.
- **Note counts:** 79 notes (7 source-verified, 66 documented, 6 assumption).

## 2026-11-09 repository seeding

- **Built from:** the PM's Technical Proposal ([N000](note/N000-proposal-provenance.md)), the sibling project's `CLAUDE.md`, `.agents/`, `tasks/` policy files and `tools/agent-workflow` (copied verbatim, see the rebinding inventory (archived: [tasks/archive/seed-2026-11-09/](../tasks/archive/seed-2026-11-09/))).
- **Deviation from the sibling CLAUDE.md:** sections 8 and 10 rewritten for a batch pipeline; section 4 and 6 gained the `.venv-vllm` and `data_root` exceptions as proposals P1 and P2 (pending user review, [tasks/STATUS.md](../tasks/STATUS.md)); header and section 12 adjusted. Everything else is unchanged and keeps the sibling's decision numbers as provenance.
- **Assumption:** the user's "keep rules, new state" answer means the policy files stay verbatim even though they name the sibling project; hence P5 and T-001.
- **Rejected:** a code skeleton (CLAUDE.md forbids stubs and implementation before an explicit command); the sibling's task history (1,500 files of old evidence).
- **Risk:** 66 of 79 research notes are agent-read and not re-read by the PM; seven are source-verified; six are assumptions ([note index](note/README.md)).
- **Not done:** no tool, hook or test of `tools/agent-workflow` was run here (`not_run`); the hook settings template was not registered.
