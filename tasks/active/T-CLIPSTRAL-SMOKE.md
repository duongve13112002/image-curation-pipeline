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
