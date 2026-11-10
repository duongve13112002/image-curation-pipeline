# Implementation notes

Decisions, deviations, assumptions, tradeoffs, rejected alternatives and risks, with links (AGENTS.md section 9). A proposal here is never an approval.

## 2026-11-09 MinIO, RWX PVC and the Kubernetes layout (latest)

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
