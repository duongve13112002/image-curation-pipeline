# Dependencies and environments

No lockfile exists and none may be invented (AGENTS.md section 4). This file records verified facts and the planned profile split.

## Facts

| Fact | Source | Class |
| --- | --- | --- |
| The production VLM runs on the user's own backend or a cloud API, outside this repository (decision 51) | user statement | user requirement |
| Hardware is not fixed: GPU count, VRAM, CUDA and torch versions are read on each machine (T-002) and recorded here; models are uploaded in advance and runs need no internet | user statement (decision 34) | user requirement |
| SAM 3 needs Python 3.12+, torch 2.7+, CUDA 12.6+ | [N021](note/N021-sam3.md) | documented |
| Dev profile: a small-VRAM GPU; test VLM Qwen3.5-4B 2-bit GGUF with a projector, served by llama.cpp `llama-server` | user statement; [N056](note/N056-unsloth-qwen3-5-4b-gguf.md), [N055](note/N055-llama-cpp-server.md) | user requirement, files verified; GPU and OS support of the installed build to check on the machine |
| PaddleOCR is a separate framework (Paddle) | [N039](note/N039-paddleocr.md) | documented; compatibility with the server untested |

## Planned profiles

| Profile | Contents | Status |
| --- | --- | --- |
| `.venv` (main, torch as installed on the machine) | decode, features, embeddings, heads, clustering, policy | to create in T-002 |
| OCR profile | PaddleOCR text detector | to decide in T-002; may be a container |
| CPU profile | tests and policy replay without a GPU | to create |

Measured per machine by T-002, never asked: Python version, whether `pip` works online or only from a wheelhouse, CPU cores, GPUs and VRAM. Record tested versions and driver details here when measured.
