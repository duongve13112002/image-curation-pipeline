# N217: GPU worker start, exit and VRAM-return durations on the dev machine (T-GPUSTART)

Class: **experiment** (dev machine, smoke scale only; not a benchmark of any other machine). Date: 2026-11-25. Code `1cdbc6d4` (13 runs), then `31b4a3d9` (kill-path smoke t04). Full per-run samples: `runs/gpustart/measure.md` and `runs/gpustart/gpustart-*.json` (project root, Git-ignored).
Used by: `configs/curation.dev.example.yaml` (`gpu_pass.worker_{start,exit}_timeout_s`, `concepts.run.worker_{start,exit}_timeout_s`), `docs/gpu-execution.md`, `docs/stages/S2-gpu-pass.md`, `docs/stages/S3-concept-scores.md`.

## Setup

1x NVIDIA GeForce RTX 5070 Laptop GPU (8151 MiB), Windows 11, project `.venv`, `python -m curation score` over `data/e2elarge-smoke/crawl` (300 images, 3 decode shards, `create_context` off: no VLM, no network, no paid call), `runtime.resume: false` so S2 and S3 start fresh workers every run, `runtime.vram_check.poll_s` 0.5, every worker bound and `runtime.teardown_timeout_s` 30 s (measurement overlay `configs/curation.dev.gpustart.measure.yaml`). 10 normal runs (`gpustart-r01..r10`, exit 4: only `possible_dup` is not fitted) and 3 Ctrl-C runs (`gpustart-t01..t03`, exit 3). Before and after every run: 0 MiB used, no compute app, no process left.

## Samples (seconds, one worker per stage per run)

| stage, key | n | min | median | max |
|---|---|---|---|---|
| S2 start_s | 13 | 0.125 | 0.141 | 0.203 |
| S2 ready_s | 13 | 0.703 | 0.765 | 1.172 |
| S2 graceful_exit_s, normal close | 10 | 1.734 | 1.781 | 2.609 |
| S2 graceful_exit_s, after Ctrl-C (30 s stop window) | 3 | 10.797 | 11.468 | 11.516 |
| S2 reap_s | 13 | 0 | 0 | 0.016 |
| S2 vram_return_s | 13 | 0.031 | 0.094 | 1.156 |
| S3 start_s | 10 | 0.125 | 0.164 | 0.500 |
| S3 ready_s | 10 | 2.375 | 2.962 | 4.937 |
| S3 graceful_exit_s | 10 | 0.719 | 0.851 | 0.922 |
| S3 reap_s | 10 | 0 | 0 | 0 |
| S3 vram_return_s | 10 | 0.047 | 0.172 | 0.500 |

## Values (decision 445 rule: maximum plus one observed range, rounded up to 0.1 s; PM decision pending user review, decision 527)

`gpu_pass.worker_start_timeout_s` 0.3 (0.203 + 0.078); `concepts.run.worker_start_timeout_s` 0.9 (0.500 + 0.375); `gpu_pass.worker_exit_timeout_s` 2.3 (1.156 + 1.125) + dev `runtime.vram_check.poll_s` 10 = **12.3**; `concepts.run.worker_exit_timeout_s` 1.0 (0.500 + 0.453) + 10 = **11.0**. The poll is added because the return check re-reads only while the next pause fits inside the exit deadline: with `poll_s` 10 and a key below it a single read is made, and 4 of the 23 samples (0.5 s or more) are inferred to have needed a second read at `poll_s` 0.5 (inferred, not checked in the logs).

## Limits

1. **Kill-path reap, S2 only, n 3** (2026-11-27, code `04b57044`, runs `gpustart-t10..t12`, kill overlay: `teardown_timeout_s` 0.3, `vram_check.poll_s` 0.5). The 30 s measure overlay never killed the worker (graceful exit about 11 s). With 0.3 s the worker is killed at stop + 0.3 s: `reap_s` 0.109 / 0.172 / 0.141, `vram_return_s` 0.297 / 0.265 / 0.047, reap + return 0.406 / 0.437 / 0.188 s; same rule: 0.437 + 0.249 = 0.7 s, + `poll_s` 10 = 10.7 s, inside `gpu_pass.worker_exit_timeout_s` 12.3 (unchanged). S3 is skipped on a stop run, so the S3 kill-path reap stays `not_run`. Decision 502's 10.016 s reap on A6 is not reproduced here (max 0.172 s). `gpustart-t07` gave no sample: it exited 1 on a cancelled facts read after the stop, fixed in `cli/rows.py` `describe`.
2. Kill-path smoke `gpustart-t04` (profile with `teardown_timeout_s` 0.3): exit 3, no process left, VRAM 0 MiB, but the console log held no stage outcome line: the hard exit `os._exit` dropped the block-buffered stdout (fixed in `cli/main.py` `_flush_outputs`; claim in [N210](N210-cpython-exit-joins-and-skipped-atexit-handlers.md) claim 6). t04 gives no duration sample.
3. One GPU, one worker per stage, 300 images; peak VRAM (3192 MiB normal, 2902 MiB stop runs) is the driver's `nvidia-smi` sampling, not the pass's figure.
