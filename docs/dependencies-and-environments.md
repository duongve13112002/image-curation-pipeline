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
| CPU profile ([requirements-cpu.txt](../requirements-cpu.txt)) | tests, policy replay and the profile loader without a GPU: includes `requirements-tooling.txt`, plus `jsonschema` 4.26.0 and its dependencies (`jsonschema-specifications`, `referencing`, `rpds-py`, `attrs`, `typing_extensions`), all MIT ([N102](note/N102-jsonschema-python.md)); the storage layer's runtime packages `boto3` 1.44.0 (with `botocore`, `s3transfer`, `jmespath`, `python-dateutil`, `urllib3`, `six`) and `pyarrow` 26.0.1, Apache-2.0 ([N107](note/N107-boto3-botocore-client-behaviour.md), [N108](note/N108-pyarrow-s3-filesystem-limits.md)); and, **test only**, `moto` 5.2.5 with its server dependencies (Flask, Werkzeug, Jinja2, cryptography, requests, responses and others, listed in the file under a test-only comment), a labelled test double of an S3 store never imported by `src/curation` ([N109](note/N109-moto-threaded-server.md)); the decode pass (T-006/T-007): `numpy` 2.4.6, `pillow-heif` 1.8.1 and `opencv-python-headless` 5.0.0.93, with the image library `Pillow` 13.0.0 kept at its own pinned line, shared with the ground-truth builder (licence field `MIT-CMU` in its package metadata, no runtime dependencies; [N113](note/N113-pillow-13-save-behaviour.md), [N120](note/N120-pillow-13-decode-behaviour.md), [N122](note/N122-libvips-wheels.md): no libvips, the `vips` fallback is refused); installed into the project `.venv` only; wheels exist for `win_amd64` and `manylinux2014_x86_64` on Python 3.11 and 3.12 (experiment, pip dry-run reports); not a lockfile | in use (T-005) and installed by the CI workflow (one install step, T-CI-2); more packages join with their stages |
| GPU profile ([requirements-gpu.txt](../requirements-gpu.txt)) | the S2 GPU pass (T-008): includes `requirements-cpu.txt`, plus `torch` 2.14.0 and `torchvision` 0.29.0 from the PyTorch **cu130** index (`+cu130`; the dev GPU is Blackwell, compute capability 12.0, driver 616.92 with CUDA 13.4; the cu128 index stops at torch 2.11.0, so 2.14.0+cu128 does not exist), `transformers` 5.22.2, `safetensors` 0.8.0, `timm` 1.0.31 and their installed dependencies, all exact; installed by the PM into the project `.venv` only; CI never installs it, so no module of `src/curation` imports a GPU library at import time and the real-model tests skip with a reason | installed 2026-11-11 (PM report, Windows, Python 3.12.10, wheels only; PM decision pending user review for the cu130 choice); a Linux install is not tested and pulls torch's NVIDIA runtime wheels; **`pyiqa` is not listed**: version 0.1.6.2 declares the GUI `opencv-python`, which must not join `opencv-python-headless`, and it also needs eleven packages that were not installed (the `iqa` proposal waits for the PM, task file T-008); not a lockfile |
| Tooling test profile ([requirements-tooling.txt](../requirements-tooling.txt)) | pytest, pytest-xdist, hypothesis, ruff, mypy, PyYAML for `tools/agent-workflow` and `tools/ci` tests and lint; exact versions of the dev `.venv` (all support Python 3.11+); not a lockfile | in use: dev `.venv`; reaches the CI workflow through `requirements-cpu.txt` |

Measured per machine by T-002, never asked: Python version, whether `pip` works online or only from a wheelhouse, CPU cores, GPUs and VRAM. Record tested versions and driver details here when measured.
