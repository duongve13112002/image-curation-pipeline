# T-CLIPSTRAL-SMOKE

## Task brief

- **Task name:** T-CLIPSTRAL-SMOKE (kind: run; R-040, R-006 S2, R-008; decisions 705, 306/S44).
- **Responsible role:** run agent (Claude Code, Sonnet 5.5; effort not set by the agent).
- **Preloaded skills:** `gpu-live-run`.
- **Expected output:** goal: final-byte CPU and GPU smoke evidence of the merged Clipstral path. Done check: per-job table, teardown, `not_run`. Scope: this file only; no source or tracked-file edit, no commit. Step budget about 45 calls. Run limit: 2026-12-06 06:30; no paid, download, web or install.
- **Constraints:** `.secrets/` untouched; models read in place; one job at a time; output below `runs/`, scratch below `.tmp/T-CLIPSTRAL-SMOKE/`.
- **Ignored evidence paths:** `runs/t-clipstral-smoke-2026-12-06/`, `.tmp/T-CLIPSTRAL-SMOKE/`.

## Step 0 (approved by the brief; run task under decision 705)

1. **Failure modes:** model files missing (stop, report); GPU held by a peer (wait, never kill); approval gate refusal (record verbatim; proceed only for the no-approval-record case); the production entry `python -m curation score` runs more stages than S2 (so the profile copy must limit the run, and any extra stage failure is reported, not hidden); profile `status: template` may be refused by the run mode.
2. **Questions:** none blocking.
3. **Plan:** (1) job 1 CPU test through `test_slot.py`; (2) job 2 after `nvidia-smi` baseline, gate check, profile copy under `.tmp/`, `python -m curation score` on <= 16 copied images, VRAM sampling; (3) teardown check, output sample verdicts, cleanup. Finish line: both jobs run or a named blocker with numbers.

### Research required before code
None: run task, no code; reads `tasks/active/T-EMB-CLIPSTRAL.md`, the dev Clipstral profile, the test and `--help` of the entries.

### Configuration impact
None: no source or profile change. Job 2 uses a profile copy under `.tmp/T-CLIPSTRAL-SMOKE/`; every changed key is listed in the job table.

## Steps

- Job 1 ran (CPU live, final bytes); it failed at the remote-code check before any weight load. Job 2 not run (same code path, named blocker below). Teardown clean, no GPU use.

## Per-job table

| | Job 1: CPU live smoke | Job 2: GPU pass |
|---|---|---|
| Label | CPU live (final bytes) | `not_run` |
| Command | `test_slot.py -- <venv python> -m pytest -p no:cacheprovider -m real_models -s -q --basetemp=.tmp/T-CLIPSTRAL-SMOKE/base tests/gpu_pass/test_mistral_embedding.py::test_cpu_live_mistral_smoke` (script `.tmp/T-CLIPSTRAL-SMOKE/job1.sh`; env: `CLIPSTRAL_PROJECT_ROOT`=project root, offline flags, TEMP/TMP/HF_HOME/TORCH_HOME under `.tmp/T-CLIPSTRAL-SMOKE/`) | `python -m curation score --profile <copy> --project-root . --run-id t-clipstral-smoke-2026-12-06` (planned; entry and flags read from `--help`) |
| Profile | none (test builds its own `ModelSpec` via `entry()`, `precision: fp32`) | `configs/curation.dev.clipstral.example.yaml` (not hashed: job not started) |
| Model identity | `models/mistral-multimodal-embed-1b` read in place; `model.safetensors` 2483290508 bytes; sha256 not recomputed (verification stopped earlier, see Result) | not reached |
| Runtime | torch/CUDA versions not captured (failure before model load); GPU `NVIDIA GeForce RTX 5070 Laptop GPU`, 0 MiB of 8151 MiB used, no compute process, read after job 1 | not reached |
| Wall time / RSS / VRAM | pytest `1 failed in 28.97 s` (04:17:42 to 04:18:10 +07:00); the test's own wall and peak-RSS print was never reached; peak RSS not measured; VRAM: none used | not measured |
| Output | `runs/t-clipstral-smoke-2026-12-06/job1-cpu-smoke.log` | none |
| Verdicts (4-sample) | none: no output produced | none |

## Result and blocker (must-fix for the brief's goal)

- `test_cpu_live_mistral_smoke` fails in `_prepare_module_cache` (`run.py:77`) -> `populate_module_cache` (`mistral_embedding.py:52`) -> `_verify_remote_modules` (`mistral_embedding.py:92`): `ModelLoadError: remote-code module is not verified: .cache/huggingface/trees/bfdaf7bd6fd65a1c3c5cbb3cecf884ce153751ff.json`.
- Cause (source-verified plus file timestamps): the checker walks the whole model directory and rejects every `.py` or `.json` file that is not a pinned artifact. The Hugging Face download left `models/mistral-multimodal-embed-1b/.cache/huggingface/` (created 2026-12-04 09:20, before this run) holding `trees/<hash>.json`. The same stray file exists in `models/qwen3-vl-embedding-2b/.cache/huggingface/trees/9f2f7e710d6d81056aa5c0a4f04764fec6bb7bda.json` (Qwen is not on this check path).
- Why job 2 was not run: the production S2 entry calls the same function (`run.py:368` `_prepare_module_cache`, also `concepts/schedule.py:401`), so it fails the same way in the parent before any worker or GPU use. A GPU job would add no information.
- Fix options (need a PM or user decision; I did none): (a) remove the leftover `models/mistral-multimodal-embed-1b/.cache` (a download-tool cache, not a pinned file; AGENTS.md forbids deleting under `models/` for agents, and the brief forbids source edits); (b) change `_verify_remote_modules` to skip the HF download-cache directory `.cache` (source edit, with a test; also needs a decision on whether other stray `.json` or `.py` files must stay refused).
- Earlier evidence of a live CPU smoke in `T-EMB-CLIPSTRAL.md` predates or avoided this directory state; it is not final-byte evidence for the present `models/` tree.

## Teardown

- No process of mine remains (the `test_slot.py` wrapper and pytest exited; EXIT=1 logged). No server, worker or port opened. `nvidia-smi` after: 0 MiB of 8151 MiB, no compute apps (baseline 0 MiB at 04:1x per the brief). No GPU was used.
- Removed my scratch: `.tmp/T-CLIPSTRAL-SMOKE/{tmp,hf,torch,base}` and `.tmp/pmb` (created by the test run). Kept `.tmp/T-CLIPSTRAL-SMOKE/job1.sh`, `logs/`. `.tmp/T-CLIPSTRAL-SMOKE/in` was never created. Git status: only this task file is new; no commit.

## not_run

- Job 2 (GPU pass), its `nvidia-smi` before/after sampling, `run_approval_gate.py check`, peak VRAM, the 4-output sample verdicts, model sha256 recomputation against the manifest, torch/CUDA/driver capture: not run because of the blocker above.
- Not applicable per the brief: configs sweep, `test_config_key_effect`, digest-pin suites.

## Cost

0 paid calls, 0 downloads, 0 web calls, 0 installs; GPU time 0 s.

## Handoff

- **Current status:** blocked at the remote-code directory check; no Clipstral live evidence exists for the current `models/` tree.
- **What was already done:** job 1 run and logged; GPU idle baseline read; scratch cleaned.
- **What the next agent must do:** PM picks option (a) or (b) above; then rerun job 1, and job 2 with the sequence in the table.
- **What must not be repeated:** do not rerun job 1 or start job 2 before the stray `.cache` is dealt with; do not delete under `models/` without an explicit decision.

## Rerun 2026-12-06

### Step 0 (approved by the brief; run task under decision 705)

1. **Failure modes:** model file missing (stop); GPU held by a peer (wait, never kill); approval gate refusal (record verbatim; proceed only for "no approval manifest"); `python -m curation score` runs S0-S5, so S3/S4/S5 outcomes are reported too; the tracked live test may have defects the first attempt never reached.
2. **Questions:** none blocking.
3. **Plan:** (1) job 1 CPU test via `test_slot.py`; (2) `nvidia-smi` baseline, manifest check, gate check, scratch profile, `score` on 16 copied images, VRAM and RSS sampling; (3) output sample verdicts, teardown, cleanup. Finish line: both jobs run or a named blocker with numbers.

### Steps

- Job 1 (CPU, tracked test) passed the T-CLIPCACHE verifier this time but failed at a new point (test setup defect, below). Two scratch-copy probes found two more test-order defects; stopped there, no fourth way tried.
- Job 2 (GPU, production `python -m curation score`) ran to the end: exit 4 (only unfitted-threshold `not_run` stages, no failure).

### Per-job table

| | Job 1: CPU live smoke | Job 2: GPU pass (production `score`) |
|---|---|---|
| Label | CPU live (final bytes), **failed before model load** (test defect); scratch probe also failed | GPU live (dev smoke, `smoke_only`; outputs enter no threshold) |
| Command | `.tmp/T-CLIPSTRAL-SMOKE/job1b.sh`: `test_slot.py -- <venv python> -m pytest -p no:cacheprovider -m real_models -s -q --basetemp=.tmp/T-CLIPSTRAL-SMOKE/base tests/gpu_pass/test_mistral_embedding.py::test_cpu_live_mistral_smoke` (`CLIPSTRAL_PROJECT_ROOT`=root, offline flags, TEMP/TMP/HF_HOME/TORCH_HOME under `.tmp/T-CLIPSTRAL-SMOKE/`) | `.tmp/T-CLIPSTRAL-SMOKE/job2.ps1`: `.venv\Scripts\python.exe -B -m curation score --profile .tmp\T-CLIPSTRAL-SMOKE\profile.clipstral.smoke.yaml --project-root . --run-id t-clipstral-smoke-2026-12-06` (same env; flags from `--help`) |
| Profile | none (test builds its own `ModelSpec`, `precision: fp32`) | `.tmp/T-CLIPSTRAL-SMOKE/profile.clipstral.smoke.yaml`, sha256 `209dc476d1ddb3acc7be8762bdc37a956328833e6c4c9c42114c56ccbf0ab5cd`; resolved profile hash `sha256:1f97b2e6264bece10d476d210910cce589526794e2b69676ede537c24df96e12`. Extends `configs/curation.dev.smoke.yaml` (sha256 `7f8123d7...1fed`) plus the keys of `configs/curation.dev.clipstral.example.yaml` (sha256 `780958a0...bb67`). Changed keys: `status: ready` (example says `template`), `input.sources` (one folder-mode source `.tmp/T-CLIPSTRAL-SMOKE/in`, `concept_csv: null`), `storage.data_root: runs/t-clipstral-smoke-2026-12-06/work`, `storage.scratch.path: .tmp/T-CLIPSTRAL-SMOKE/scratch`, `embedding.main_model.chosen`, `embedding.concept_queries`, `embedding.query_pooling`, `embedding.query_instruction`, `concepts.text_model`, `concepts.query_text.lowercase` (the last six equal the example profile) |
| Model identity | `mistralai/Mistral-Multimodal-Embed-1B` @ `bfdaf7bd6fd65a1c3c5cbb3cecf884ce153751ff`; not reached | same repository and revision (`configs/curation.example.yaml:185-186`); `model.safetensors` 2483290508 bytes, sha256 `e1ce98fbbe92b6110f5ce54a6e3dcc80d045f0b85409c63fae2358eb36e00641`, recomputed with `sha256sum` and equal to the manifest row (line 197); `gpu_meta.json` model_ref `...:1e83e7a3a91ff572`, precision bf16 |
| Runtime | torch 2.14.0+cu130, CUDA 13.0, Python 3.12.10, driver 621.40 (read after job 2) | same; GPU `NVIDIA GeForce RTX 5070 Laptop GPU`, 8151 MiB |
| Wall / RSS / VRAM | pytest `1 failed in 32.24 s`; peak RSS not reached; no VRAM | `score` wall 57.4 s (S0/S1 2.8, S2 30.7, S3 20.3, S4 5.4, S5 0.4 s per stage output); peak VRAM 2790 MiB (nvidia-smi, 0.5 s polls, baseline 0) and `gpu_meta.json peak_vram_mb` 2962.0 (S2); peak RSS 3.38 GB for each of the two GPU workers (PIDs 37304 and 34592, `PeakWorkingSet64`); parent RSS not isolated (venv launcher stub and peer python processes share the name) |
| Output | `runs/t-clipstral-smoke-2026-12-06/job1-cpu-smoke-rerun.log` (tracked test), `job1-cpu-smoke-probe.log` (scratch copy, last attempt) | `runs/t-clipstral-smoke-2026-12-06/` (`work/`, `job2-stdout.log`, `job2-stderr.log`, `job2-samples.txt`), 612 KB |
| Verdicts | none | below |

### Job 1 blocker (must-fix for the brief's goal; classification: test defect, no source change needed)

- The verifier fix works: the run got past `_verify_remote_modules`. The tracked test `test_cpu_live_mistral_smoke` then fails at `tests/gpu_pass/test_mistral_embedding.py:797` (`pin_worker_caches`): `GpuPassError: run module cache must be inside the configured gpu_pass cache`. Cause (source-verified): the test builds the module cache at `.tmp/pmb/module-runs/<uuid>/modules`, but `environment.py:119-122` requires it below `<cache>/gpu_pass` (production: `run.py:165-167` uses `<cache>/gpu_pass/runs/<uuid>/modules`).
- Scratch copy `.tmp/T-CLIPSTRAL-SMOKE/test_probe_mistral.py` (path corrected, import-origin line pointed at `src`, transformers import moved after the pin, a debug print) still fails: `ModelLoadError: transformers was imported before its offline module cache was pinned` (`mistral_embedding.py:287`). Cause (the debug print showed transformers already in `sys.modules`; the call order is source-read, the exact importer is not isolated): the test calls `_prepare_module_cache` (which uses transformers' dynamic-module code under the default cache) and only then `pin_worker_caches`, in one process; the pin needs the directory the prepare step creates. Production avoids this because the parent prepares and each spawned worker pins before any import (`worker.py:64-67`). So the in-process smoke cannot pass as designed; it needs a fix (for example run the load in a spawned child). The earlier "1 passed" of `T-EMB-CLIPSTRAL.md` predates the Review 6 test change.
- Not done: any test or source edit (forbidden here). Job 1 peak RSS and wall time are therefore not measured; job 2 covers the same adapter through the production path (GPU, bf16, not the CPU/fp32 path).

### Job 2 evidence and sample verdicts

- Preflight: `nvidia-smi` before: `NVIDIA GeForce RTX 5070 Laptop GPU, 0 MiB, 8151 MiB`, compute apps: none (04:48). Gate: `run_approval_gate.py check --run t-clipstral-smoke-2026-12-06 --profile .tmp/T-CLIPSTRAL-SMOKE/profile.clipstral.smoke.yaml` printed `REFUSED: no approval manifest t-clipstral-smoke-2026-12-06.json: record it after the user approved the profile`; proceeded only under decision 705 (no-approval-record case, `smoke_only`).
- Input: 16 copied (not moved) images, 4 each from `dataset/real_dataset/{Landmark_81, Ho_Chi_Minh_City_skyline, Guoc_moc, Hu_tieu_nuoc}` (`dataset/_example` holds no images); folder mode with folder names as concept text (no description, so the text query is the folder name only). Image size sent to the model: not re-measured per image (profile `features.working_size_long_side: 512` decode size, then the adapter's keep-ratio transform with `mistral_size: 448`).
- S2 outputs: 16 rows, `index.status` ok for 16, vector `fixed_size_list<halffloat>[1024]` (stored fp16), all finite, unit norm 0.99990 to 1.00010 (fp16 rounding). S3: 16 images over 4 concepts; own concept ranked first for 16 of 16 images.
- Sample (first image per folder; verdicts from the scores, I did not open the image files visually):

| Image | own score / margin / z | Verdict |
|---|---|---|
| `Guoc_moc/guoc_moc_000012.jpg` | 0.2647 / 0.1834 / 5.65 | meets target: top-1 with a wide margin |
| `Hu_tieu_nuoc/hu_tieu_000070.jpg` | 0.2361 / 0.1031 / 2.19 | meets target: top-1, clear margin |
| `Ho_Chi_Minh_City_skyline/ho_chi_minh_city_skyline_000013.jpg` | 0.2461 / 0.0471 / 0.78 | partial: correct top-1, thin margin (likely confusable with the Landmark 81 text) |
| `Landmark_81/landmark_81_000000.jpg` | 0.2597 / 0.0428 / 1.09 | partial: correct top-1, thin margin |

- Other stages (same run): S4 clusters, S5 filters and `dedup_rep` are `not_run` because their thresholds are unfitted (expected, exit 4); S2 also ran the other slot models of the base profile (SSCD, TOPIQ, Freepik NSFW, NudeNet, PP-OCR, watermark head) with 16 ok rows; no stage failed.
- Warnings in the log: `GPU utilization sampler: 1 sampler value(s) were not reported by nvidia-smi and are null`; torch `torch.jit.load` deprecation `FutureWarning` (SSCD).

### Teardown

- Job 2 processes (launcher PID 28908, GPU workers 37304 and 34592, GPU utilization sampler 51192) are gone (`Get-Process` per PID); no listening port owned by them. `nvidia-smi` after (04:50): 0 MiB of 8151 MiB, no compute app; equal to the baseline 0 MiB. The job 1 pytest and `test_slot.py` wrappers exited (EXIT logged).
- Removed my scratch: `.tmp/T-CLIPSTRAL-SMOKE/{in,tmp,hf,torch,base,scratch}`, `emb.npy`, `.tmp/pmb`. Kept the small scripts, the scratch profile and probe test under `.tmp/T-CLIPSTRAL-SMOKE/`, and all `runs/t-clipstral-smoke-2026-12-06/` evidence. `models/` untouched. `git status --short` showed no change before this edit; the only tracked change is this task file (no commit).

### not_run

- Job 1 pass with wall time and peak RSS: blocked by the test defects above. Parent-process peak RSS of job 2; per-image visual check of the originals; recomputation of the other 17 manifest files' sha256 (the run's own verification accepted them; only `model.safetensors` was hashed by hand).
- Not applicable per the brief: configs sweep, `test_config_key_effect`, digest-pin suites, bake-off.

### Cost

0 paid calls, 0 downloads, 0 web calls, 0 installs; GPU time about 57 s (one run).

### Handoff

- **Current status:** job 2 (GPU, production `score` with Clipstral) is final-byte evidence: run completed, 16 of 16 own-concept top-1, VRAM back to baseline. Job 1 (CPU in-process test) is blocked by test-order defects, not by the model or the adapter.
- **What was already done:** both jobs attempted, teardown verified, scratch cleaned, `runs/` evidence kept.
- **What the next agent must do:** PM decides on a fix for `test_cpu_live_mistral_smoke` (module-cache path under `<cache>/gpu_pass/runs/`, and prepare/pin order or a spawned child), then one CPU rerun for wall and peak RSS; thresholds, calibration and bake-offs must not use this smoke.
- **What must not be repeated:** do not rerun job 2 (clean pass); do not edit `models/` or retry job 1 unchanged; do not treat the 16-image margins as a model comparison.
