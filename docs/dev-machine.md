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

## RAM and page file (measured 2026-11-16, decision 248)

Measured, not assumed: 31.6 GB of RAM; the page file `C:\pagefile.sys` is set to a fixed 8 GB (automatic management off), yet Windows had grown it to 31.4 GB (peak use 12.8 GB). The System log holds one "Virtual Memory Minimum Too Low" popup at 2026-11-15 21:48, when Windows enlarged the page file. At that hour, from the two worker registries: this repository had about 4 Claude or Codex workers in turns, and the peer `prompt-enhancer-pipeline` about 8, each a `claude -p` process with Node children and `pytest -n 2` workers. Which process held the most memory is not recorded (no low-memory detector event names one); the concurrent worker count is the likely cause (assumption). On 2026-11-16 after the stop, the 17 `claude` processes held 4.4 GB and 30 `node` processes 1.9 GB of committed memory.

Rules on this machine: stop and retire a worker as soon as its task is done (standing rule S40); count both repositories' busy workers against the RAM, not each one alone; prefer fewer concurrent workers to a page file that grows. Changing the page-file setting is a system setting: only the user does that.

**Memory agreement between the three sessions on this machine (2026-11-17, decision 280).** The sessions are this PM, prompt-enhancer and caption training. The binding limit is the commit charge (RAM plus the 8 GB page file, about 39.6 GB), not free physical RAM: commit-free fell to 0.8-1.5 GB while 11 GB of RAM was still free, and that caused MemoryError, page-file errors (WinError 1455) and failed thread starts.
- Start a heavy job only when free physical RAM (`Win32_OperatingSystem.FreePhysicalMemory`) is at least 8 GB **and** commit-free (`FreeVirtualMemory`) is at least 6 GB. Heavy jobs are: a test suite, a new worker, a data pass. Otherwise wait 10 minutes and check again.
- Each session runs at most 3 workers and 1 full suite at a time.
- Send the other two sessions one-line `heavy job start: <what>, about N GB` and `heavy job done` notices, like the GPU notices.
- A `pytest -n 2` run holds about 7 GB of commit (each xdist worker about 3.6 GB).

## Capability probe

At start, S7 sends one request with a test image. With token logprobs over the answer letters it scores from them; without them it switches to the structured answer with a `SCORING_FALLBACK` warning (decision 53); unsupported parameters are dropped with a warning (decision 54).

## Not verified

Support for the dev GPU and Windows in the installed llama.cpp build and CUDA version; whether the installed build behaves like the master source on `logprobs` and `max_tokens` for the chat route ([N055](note/N055-llama-cpp-server.md)); the quality of a 2-bit 4B model for presence checks; throughput; whether Qwen3.5-4B thinks by default. Task T-002 reads the machine; T-012a tests the client against this server.

Profile: [configs/curation.dev.example.yaml](../configs/curation.dev.example.yaml).
