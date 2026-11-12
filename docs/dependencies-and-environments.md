# Dependencies and environments

No lockfile exists and none may be invented (AGENTS.md section 4). This file records verified facts and the planned profile split.

## Facts

| Fact | Source | Class |
| --- | --- | --- |
| The production VLM runs on the user's own backend or a cloud API, outside this repository (decision 51) | user statement | user requirement |
| Hardware is not fixed: GPU count, VRAM, CUDA and torch versions are read on each machine (T-002) and recorded here; models are uploaded in advance and runs need no internet | user statement (decision 34) | user requirement |
| SAM 3 needs Python 3.12+, torch 2.7+, CUDA 12.6+ | [N021](note/N021-sam3.md) | documented |
| Dev profile: a small-VRAM GPU; test VLM Qwen3.5-4B 2-bit GGUF with a projector, served by llama.cpp `llama-server` | user statement; [N056](note/N056-unsloth-qwen3-5-4b-gguf.md), [N055](note/N055-llama-cpp-server.md) | user requirement, files verified; GPU and OS support of the installed build to check on the machine |
| The S7 VLM client (`src/curation/vlm`, T-012a) calls the providers over HTTP with `urllib3` 2.8.0 directly, no provider SDK: the package is already pinned in the CPU profile for the storage layer's `boto3`, so no package is added; it is also listed as a direct runtime dependency in `pyproject.toml` (`urllib3>=2.8,<3`, the same line as the pin) | [N130](note/N130-urllib3-request-behaviour.md) | source-verified (installed source) |
| PaddleOCR is a separate framework (Paddle) | [N039](note/N039-paddleocr.md) | documented; compatibility with the server untested |

## Planned profiles

| Profile | Contents | Status |
| --- | --- | --- |
| `.venv` (main, torch as installed on the machine) | decode, features, embeddings, heads, clustering, policy | to create in T-002 |
| OCR profile | PaddleOCR text detector | to decide in T-002; may be a container |
| CPU profile ([requirements-cpu.txt](../requirements-cpu.txt)) | tests, policy replay and the profile loader without a GPU: since T-011b the file is `-r requirements-base.txt` plus the one `faiss-cpu` line (the shared packages, `packaging` included, live in the base file; both profiles include it, see the base row below); the base file includes `requirements-tooling.txt`, plus `jsonschema` 4.26.0 and its dependencies (`jsonschema-specifications`, `referencing`, `rpds-py`, `attrs`, `typing_extensions`), all MIT ([N102](note/N102-jsonschema-python.md)); the storage layer's runtime packages `boto3` 1.44.0 (with `botocore`, `s3transfer`, `jmespath`, `python-dateutil`, `urllib3`, `six`) and `pyarrow` 26.0.1, Apache-2.0 ([N107](note/N107-boto3-botocore-client-behaviour.md), [N108](note/N108-pyarrow-s3-filesystem-limits.md)); and, **test only**, `moto` 5.2.5 with its server dependencies (Flask, Werkzeug, Jinja2, cryptography, requests, responses and others, listed in the file under a test-only comment), a labelled test double of an S3 store never imported by `src/curation` ([N109](note/N109-moto-threaded-server.md)); the decode pass (T-006/T-007): `numpy` 2.4.6, `pillow-heif` 1.8.1 and `opencv-python-headless` 5.0.0.93, with the image library `Pillow` 13.0.0 kept at its own pinned line, shared with the ground-truth builder (licence field `MIT-CMU` in its package metadata, no runtime dependencies; [N113](note/N113-pillow-13-save-behaviour.md), [N120](note/N120-pillow-13-decode-behaviour.md), [N122](note/N122-libvips-wheels.md): no libvips, the `vips` fallback is refused); the S4 duplicate search (T-011): `faiss-cpu` 1.16.0 (MIT, with `packaging` 26.3), the approximate nearest-neighbour index used above `dedup.candidate_search.exact_below_occurrences`, installed and run on `win_amd64` Python 3.12 only; the PM's pip resolver check against PyPI (2026-11-12, experiment) found wheels for Linux and Windows on Python 3.11 and 3.12, which is not an install proof: the first CI run is, and a missing wheel fails the install step. On a machine without it the index adapter tests skip, and a run that needs the index is refused, never replaced by all pairs ([N135](note/N135-faiss-and-numpy-facts-for-s4.md)); installed into the project `.venv` only; wheels exist for `win_amd64` and `manylinux2014_x86_64` on Python 3.11 and 3.12 (experiment, pip dry-run reports; for `faiss-cpu` the PM's resolver check, see above); not a lockfile; the S2c detector (T-008c): `onnxruntime` 1.31.1, the CPU build (MIT; its dependencies `flatbuffers` 25.12.19 and `protobuf` 7.36.2 sit in the base profile), wheels for `win_amd64` and `manylinux_2_28_x86_64` on Python 3.11 and 3.12 (PyPI JSON, source-verified); **test only** `onnx` 1.23.2 with `ml_dtypes` 0.6.0 in `requirements-tooling.txt` (a tiny synthetic graph; [N158](note/N158-onnxruntime-1-31-1-wheels-and-cuda-provider.md)) | in use (T-005) and installed by the CI workflow (one install step, T-CI-2); more packages join with their stages |
| GPU profile ([requirements-gpu.txt](../requirements-gpu.txt)) | the S2 GPU pass (T-008): includes `requirements-base.txt` (T-011b: no longer `requirements-cpu.txt`, so the two faiss builds are never listed together), plus the S4 faiss build chosen by environment marker (`faiss-gpu` 1.16.0 on Linux x86_64, `faiss-cpu` 1.16.0 on every other platform, the Windows dev machine included: no faiss GPU wheel exists for `win_amd64`, [N155](note/N155-faiss-gpu-distributions-per-platform.md); the CUDA 12 runtime of `faiss-gpu` beside torch's CUDA 13.0 is an **open risk, `not_run`**, never claimed working), plus `torch` 2.14.0 and `torchvision` 0.29.0 from the PyTorch **cu130** index (`+cu130`; the dev GPU is Blackwell, compute capability 12.0, driver 616.92 with CUDA 13.4; the cu128 index stops at torch 2.11.0, so 2.14.0+cu128 does not exist), `transformers` 5.22.2, `safetensors` 0.8.0, `timm` 1.0.31 and their installed dependencies, all exact; installed by the PM into the project `.venv` only; CI never installs it, so no module of `src/curation` imports a GPU library at import time and the real-model tests skip with a reason; the S2c detector (T-008c): `onnxruntime-gpu` 1.31.1 (CUDA 13.0 build) on `win_amd64` and Linux x86_64, the CPU build elsewhere, never both (one import name); the dev-GPU smoke passed with it (decision 151), Linux with CUDA is `not_run` ([N158](note/N158-onnxruntime-1-31-1-wheels-and-cuda-provider.md)) | installed 2026-11-11 (PM report, Windows, Python 3.12.10, wheels only; PM decision pending user review for the cu130 choice); a Linux install is not tested and pulls torch's NVIDIA runtime wheels; **`pyiqa` 0.1.16 and `facexlib` 0.3.0 are installed with `python -m pip install --no-deps` only** (PM decision 124): pyiqa's declared requirements pull a GUI `opencv-python` and about ten packages the TOPIQ-NR path never imports, and `facexlib` is imported unconditionally by `pyiqa.archs.topiq_arch`; the adapter imports `CFANet` only, never `create_metric` ([N132](note/N132-pyiqa-0-1-16-topiq-nr-path.md)). Their licences (PolyForm-Noncommercial for the code, `cc-by-nc-sa-4.0` for the TOPIQ-NR weights) are non-commercial (decision 129); not a lockfile |
| Base profile ([requirements-base.txt](../requirements-base.txt), T-011b) | every package of the CPU and GPU profiles except faiss (the list in the CPU row above): never installed alone; exists because `faiss-cpu` and `faiss-gpu` both ship the module `faiss/` with the same file names and would overwrite each other ([N155](note/N155-faiss-gpu-distributions-per-platform.md) row 6) | in use through the two profiles |
| Tooling test profile ([requirements-tooling.txt](../requirements-tooling.txt)) | pytest, pytest-xdist, hypothesis, ruff, mypy, PyYAML for `tools/agent-workflow` and `tools/ci` tests and lint; exact versions of the dev `.venv` (all support Python 3.11+); not a lockfile | in use: dev `.venv`; reaches the CI workflow through `requirements-cpu.txt` |

Measured per machine by T-002, never asked: Python version, whether `pip` works online or only from a wheelhouse, CPU cores, GPUs and VRAM. Record tested versions and driver details here when measured.

## Run guide: the faiss GPU check on a Linux GPU server (`not_run` until a user runs it)

Why the agents did not run it: no faiss GPU wheel exists for Windows, so the dev machine runs `faiss-cpu` with `dedup.candidate_search.compute: cpu`, and CI has no GPU ([N155](note/N155-faiss-gpu-distributions-per-platform.md)). The check needs a Linux x86_64 machine with an NVIDIA GPU, Python 3.12 and the project `.venv`. It answers the open risk of the CUDA 12 runtime of `faiss-gpu` beside torch's CUDA 13.0 and records a measured VRAM figure beside the estimate of [N156](note/N156-faiss-gpu-index-api-v1-16-0.md). Run it from the project root with `PYTHONNOUSERSITE=1`, only into the project `.venv`:

```text
# 0. the interpreter is the project venv, by path (a bare `python` may be absent or the system one, which PEP 668 protects)
export PYTHONNOUSERSITE=1
PY=.venv/bin/python
# 1. install the GPU profile (Linux x86_64 resolves faiss-gpu 1.16.0; no other faiss may be present). A venv that was set
#    up from requirements-cpu.txt holds faiss-cpu: both distributions own the files of `faiss/`, so a later uninstall of one
#    deletes the other's files. Remove both first, then install (or start from a fresh `python -m venv .venv`):
$PY -m pip uninstall -y faiss-cpu faiss-gpu
$PY -m pip install -r requirements-gpu.txt
$PY -m pip list --format=freeze | grep -i -E "^(faiss|torch|numpy|nvidia-)"
#    expected: faiss-gpu==1.16.0 and NO faiss-cpu line (if one shows, repeat the uninstall of both and the install); torch==2.14.0+cu130; numpy==2.4.6; nvidia-*-cu12 and nvidia-*-cu13 packages side by side

# 2. VRAM and holders before (record both outputs; if another process holds the GPU, wait: standing rule S07)
nvidia-smi --query-gpu=index,name,memory.used,memory.total --format=csv
nvidia-smi --query-compute-apps=pid,process_name,used_memory --format=csv

# 3. the check: save the script below as .tmp/faiss_gpu_check.py and run it (device 0; exit code 0 and the line "faiss gpu check ok" mean it passed)
$PY -B .tmp/faiss_gpu_check.py

# 4. VRAM after: it must return to the baseline of step 2 (a difference is a defect to report)
nvidia-smi --query-gpu=index,memory.used --format=csv
nvidia-smi --query-compute-apps=pid,process_name,used_memory --format=csv
```

`.tmp/faiss_gpu_check.py` (a tiny synthetic index of 4096 vectors of 64 floats; torch is initialised first so both CUDA runtimes are loaded in one process):

```python
import faiss
import numpy as np
import torch

print("faiss", faiss.__version__, "visible GPUs", faiss.get_num_gpus(), "torch", torch.__version__)
assert faiss.get_num_gpus() >= 1, "faiss sees no GPU (is this the faiss-gpu wheel?)"
torch.zeros(1, device="cuda")  # the CUDA 13 runtime of torch is initialised first
free0, total = torch.cuda.mem_get_info(0)
rng = np.random.default_rng(0)
x = rng.standard_normal((4096, 64)).astype("float32")
x /= np.linalg.norm(x, axis=1, keepdims=True)
cpu = faiss.index_factory(64, "IVF16,Flat", faiss.METRIC_INNER_PRODUCT)
faiss.ParameterSpace().set_index_parameter(cpu, "nprobe", 16)  # set on the CPU index, as S4 does; every list probed
cpu.train(x)
cpu.add(x)
options = faiss.GpuMultipleClonerOptions()
options.shard = False  # replicate, the profile's gpu_layout
gpu = faiss.index_cpu_to_gpus_list(cpu, co=options, gpus=[0])
free1, _ = torch.cuda.mem_get_info(0)
scores_gpu, ids_gpu = gpu.search(x[:8], 5)
scores_cpu, ids_cpu = cpu.search(x[:8], 5)
assert (ids_gpu[:, 0] == np.arange(8)).all(), "a query must find itself first"
assert np.allclose(scores_gpu, scores_cpu, atol=1e-4), "GPU and CPU scores differ"
(torch.zeros(1, device="cuda") + 1).item()  # torch still works after faiss moved an index to the GPU
estimate = 4096 * (64 * 4 + 8)  # N156: n x (code_size + 8) bytes, a lower bound (scratch memory excluded)
print(f"clone VRAM measured {(free0 - free1) / 2**20:.1f} MiB (includes scratch memory); estimate {estimate / 2**20:.2f} MiB")
print("faiss gpu check ok")
```

Record in the task report: the two `pip list` lines, the script output, both `nvidia-smi` outputs, and the GPU model with its compute capability (the index page does not state the wheel's architecture coverage). An import failure, a missing kernel image for the GPU or a clash between the two CUDA runtimes is the finding: report it, then set `compute: cpu` for S4 on that machine (a profile choice, never an automatic fallback).
