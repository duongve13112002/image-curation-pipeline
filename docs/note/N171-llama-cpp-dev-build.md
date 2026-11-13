# N171 llama.cpp Windows CUDA build for the dev VLM: release choice, asset digests and the phase A smoke

- **Source:** GitHub release `b12329` of `ggml-org/llama.cpp` (https://github.com/ggml-org/llama.cpp/releases/tag/b12329, pre-release flag set, commit `0d69255c5205c3af9eb15d8a7fc027594848041f`, published 2026-11-12), read through `gh api repos/ggml-org/llama.cpp/releases/tags/b12329`; build rules from `.github/workflows/release.yml` and `ggml/src/ggml-cuda/CMakeLists.txt` at master; NVIDIA CUDA compatibility guide, minor version compatibility page (https://docs.nvidia.com/deploy/cuda-compatibility/minor-version-compatibility.html, read through a summarising fetch, not raw).
- **Class:** asset names, sizes and digests = documented (GitHub API) and experiment (SHA-256 re-computed from the downloaded bytes); CUDA choice = source-verified (build files) with a documented driver rule; smoke = experiment (GPU live, dev smoke only).
- **Verified by:** T-022a phase A worker, 2026-11-13.
- **Used in:** dev machine S7 backend ([dev-machine](../dev-machine.md)), T-022a.

## Release choice

The release marked "latest" (`v0.9.0`) carries one asset (`nightly-tag.txt`); binaries are published on the `b<N>` pre-release tags. `b12329` was the newest tag with Windows assets on 2026-11-13 (PM decision pending user review; no older tag was tested). `llama-server --version`: `0.9.0-dev (build 12329, commit 0d69255c5)`, built with Clang 20.1.8 for Windows x86_64. Licence of the code: MIT (`gh api repos/ggml-org/llama.cpp`, `license.spdx_id`); the archive ships only `LICENSE-LLVM-OpenMP`; the `cudart` archive holds NVIDIA runtime DLLs (`cudart64_13.dll`, `cublas64_13.dll`, `cublasLt64_13.dll`) under NVIDIA's terms (not read).

## Which CUDA build

- The GPU is an RTX 5070 Laptop, compute capability 12.0 (`nvidia-smi --query-gpu=compute_cap`), driver 616.92, `nvidia-smi` header "CUDA UMD Version: 13.4".
- `ggml-cuda/CMakeLists.txt` comments `120 == Blackwell, needs CUDA v12.8`; the release job builds with `GGML_NATIVE=OFF` and no `CMAKE_CUDA_ARCHITECTURES`, so the default list applies: `120a-real` is added only when the toolkit is 12.8 or newer. The `win-cuda-12.4` build therefore has no sm_120 device code (only PTX for older architectures, run by the driver's JIT); the `win-cuda-13.5` build has it. The 13.5 build was chosen.
- NVIDIA's minor-version rule (summary): an application built with a CUDA 13.x toolkit runs on any driver of the 13 family, minimum 580, with a limited feature set. Driver 616.92 reports 13.4 and the runtime is 13.5, so this relies on that rule; the smoke below ran without error.

## Assets used (digests are GitHub's published `digest` field; each equals the SHA-256 of the downloaded bytes)

| Asset | Size (bytes) | SHA-256 |
| --- | --- | --- |
| `llama-b12329-bin-win-cuda-13.5-x64.zip` | 178114552 | `acc68408a5e450fcd18fc3b62c64923f1fe70087e4ab0096a16411c5862080be` |
| `cudart-llama-bin-win-cuda-13.5-x64.zip` | 426314199 | `c2bf4cc202bfbaaa7a0b75f5082457c3811326947bb216059b72839d844e9cba` |

Extracted into `models/llama.cpp-b12329-win-cuda/` (56 entries, about 751 MB) with project Python (`zipfile`, member paths checked); no installer, PATH or registry change. Extracted `llama-server.exe` SHA-256 `384981a0f0ecaa464520604bc52dc37c5b78e039982468063ef3045eb5d713c1`, `ggml-cuda.dll` `55f399c304ca9d3150184859ca42b77417431849d8bb195934c165b892a7406f`.

## Server flags of the smoke (read from `llama-server --help` of this build)

`-m <Q2_K_XL gguf> --mmproj <mmproj-F16 gguf> --host 127.0.0.1 --port 8089 -ngl 99 -c 8192 -np 1 --reasoning off --no-webui --cache-ram 0`. Reasons: loopback only; all layers on the GPU; one slot with 8192 tokens because the GPU has 8151 MiB and the measured resident VRAM was 3378 MiB (headroom for larger images); thinking off (R-006); no web UI; no host prompt cache. The build warns at load: "Qwen-VL models require at minimum 1024 image tokens to function correctly on grounding tasks ... try adding --image-min-tokens 1024"; not applied in phase A (a phase B decision, since it changes image tokens and cost).

## Smoke result (S7 client, provider `openai_compatible`, role `scorer`, prompt `concept_visibility_abcd_v0`, three gold images read only)

- Startup: server listening about 7 s after launch (model and projector load, warm disk cache); resident VRAM 3378 MiB (baseline 0).
- Capability probe (first request of the role): logprobs over the answer letters came back, scoring mode `score_first_token`, no client warning; all four letters A-D present in the top 20 on every request (`incomplete_letters` empty); outside-letter mass 0.03, 0.10, 0.09.
- Answers valid (one letter `D` each; the first token). Image sent: the client's rule with `vlm.image_max_side: 1024` downscaled each original (3404x5116, 1024x1177, 1229x2560) to 681x1024, 891x1024, 492x1024 JPEG (121-252 KB); prompt tokens 754, 977, 575.
- Latency per request (client-side `latency_ms`): 610, 531, 297 ms (steady state after the first, one slot, no throughput claim; a dev smoke value). Concept names were the folder names verbatim; no quality verdict is drawn (three images, 2-bit 4B model).
- Teardown: server stopped by recorded PID 12556 (its one child process, PID 23332, was gone afterwards); port 8089 free; VRAM 0 MiB, no compute process.
