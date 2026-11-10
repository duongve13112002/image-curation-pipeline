# Dev machine (small-VRAM GPU)

Source: user statements of 2026-11-09 and 2026-11-10 (decisions 12, 13, 34). The GPU and its VRAM are profile values, not assumed here. **Role: smoke tests and plumbing only.** Its VLM's scores never calibrate the production verifier or support a timing claim (calibration belongs to the production model, prompt and image size: R-004, [VLM_VERIFIER_RULES](rules/VLM_VERIFIER_RULES.md)); its labels may serve as silver labels only if they pass the gold check on `dataset/` (decision 55).

## What runs here

| Item | Choice | Evidence |
| --- | --- | --- |
| Test VLM | Qwen3.5-4B, 2-bit GGUF from `unsloth/Qwen3.5-4B-GGUF`, plus a projector file for images | [N056](note/N056-unsloth-qwen3-5-4b-gguf.md): Apache-2.0; 2-bit files UD-IQ2_XXS 1.52 GB, UD-IQ2_M 1.76 GB, UD-Q2_K_XL 1.94 GB; projector mmproj-F16 0.67 GB |
| Which 2-bit file | `Qwen3.5-4B-UD-Q2_K_XL.gguf` (1.94 GB) with `mmproj-F16.gguf`, chosen by the user (decision 13); about 2.6 GB of weights before KV cache and image tokens (derived), which should fit a GPU of about 8 GB [P] | [N056](note/N056-unsloth-qwen3-5-4b-gguf.md) |
| Server | `llama-server` (llama.cpp) started with `--mmproj`, thinking off with `--reasoning off` or per request `chat_template_kwargs {"enable_thinking": false}`; check `--help` of the installed build first | [N055](note/N055-llama-cpp-server.md) |
| Client | The same client S7 uses against the user's backend; only `base_url` and model differ (provider `openai_compatible`) | [N057](note/N057-vllm-openai-server.md), [S7](stages/S7-vlm.md) |
| Embeddings | SigLIP 2 So400m fits; Qwen3-VL-Embedding-8B in BF16 is about 16 GB and does not [derived from parameters, N010]; the 2B model needs a measurement | [N008](note/N008-siglip2.md), [N010](note/N010-qwen3-vl-embedding.md) |

Model files go under `models/` (Git-ignored) with a manifest entry (repository, revision, file, size, SHA-256) before use ([model-storage](model-storage.md)). The server listens on loopback only.

## Differences from production (why thresholds do not transfer)

| | Dev machine | Server |
| --- | --- | --- |
| VLM | Qwen3.5-4B, 2-bit | the configured model on the user's backend or a cloud API |
| Engine | llama.cpp server, GGUF | the user's backend (outside this repository) |
| Concurrency | what the VRAM allows (often one request) | one replica per GPU, concurrent requests |
| Logprob path | to be probed | to be probed |
| Use | smoke, plumbing | calibration, runs |

## VRAM before and after every job

A small GPU cannot hold the VLM server and the embedding models together. Before a job, record the VRAM in use and the processes holding it; load one heavy model at a time; stop the server when its queue drains; after the job, confirm VRAM is back at the recorded baseline with no process of yours left on the GPU (AGENTS.md section 8, [gpu-execution](gpu-execution.md#vram-discipline), standing rule S07). CPU work (decode, features, policy) still runs in parallel meanwhile.

## Capability probe

At start, S7 sends one request with a test image. With token logprobs over the answer letters it scores from them; without them it switches to the structured answer with a `SCORING_FALLBACK` warning (decision 53); unsupported parameters are dropped with a warning (decision 54).

## Not verified

Support for the dev GPU and Windows in the installed llama.cpp build and CUDA version; whether the installed build behaves like the master source on `logprobs` and `max_tokens` for the chat route ([N055](note/N055-llama-cpp-server.md)); the quality of a 2-bit 4B model for presence checks; throughput; whether Qwen3.5-4B thinks by default. Task T-002 reads the machine; T-012a tests the client against this server.

Profile: [configs/curation.dev.example.yaml](../configs/curation.dev.example.yaml).
