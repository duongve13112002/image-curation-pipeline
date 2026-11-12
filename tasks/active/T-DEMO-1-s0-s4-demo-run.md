# T-DEMO-1: demo run of S0 to S4 on the dev GPU

## Task brief

- **Task name:** T-DEMO-1 (decision 144): a real run of the merged stages on the dev machine, so the user sees outputs, not only tests. Input: the scenario `composed_crawl` of [G](../../docs/stages/G-ground-truth.md) (a shuffled, augmented copy of the gold set with its answer key: merged and wrong folders, split folders, near-duplicate transformed copies, a flat free-style part), built under `data_root`, never the gold folders themselves (decision 86). Stages: ground-truth build, S0/S1 decode, S2 GPU pass, S3 concept scores, S4 `dedup_center` and `dedup_pairs` (`dedup_clusters` reports `not_run` while its thresholds are sentinels). R-IDs: R-001, R-004, R-005, R-031, R-040.
- **Responsible role:** dev in a run role (Claude Code worker through `cli_worker.py`).
- **Task difficulty and assigned model:** medium run; Claude Sonnet 5.5 (`dev-large`).
- **Reasoning effort and reason:** `high`: a first end-to-end run on real images, GPU lifecycle and VRAM discipline, an honest reading of the outputs against the answer key.
- **Preloaded skills:** `gpu-live-run`, `handoff-report`.
- **Current status:** not started.
- **What was already done:** the stages are merged and tested on CPU and in CI; the S2 pass passed a dev-GPU smoke (T-008); S3 and S4 have never run on the GPU or on the gold copies.
- **Expected output:** under `runs/demo-1/` (Git-ignored): the exact commands, the profile used and its hash, model identities, VRAM before and after each GPU stage, per-stage durations and counts, and a `report.md` that measures the outputs against the scenario's answer key without any threshold: for S4, where each injected copy ranks among its original's candidate pairs by SSCD cosine and by pHash distance, and the separation of copy pairs from other pairs (ranks, ROC AUC); for S3, the own-concept rank of clean images against images injected into a wrong folder (ranks, ROC AUC), per scenario step; for S2, the score distributions of IQA, NSFW and watermark; plus contact sheets (PNG) of real samples: the closest copy pairs, the hardest missed copies, the lowest-ranked clean images and the best-ranked wrong images, each with a verdict `meets target`, `partial` or `misses` and the reason.
- **Constraints and security cautions:** the gold folders stay read only; the dev profile with its smoke values (`purpose: smoke`), no typed threshold; one GPU job at a time, `nvidia-smi` before and after (rule S07), baseline restored; no paid call, no network beyond what a stage needs locally; never touch `.secrets/`; no change to tracked files except this task file; a driver script, if one is needed because the command-line entry points (T-013a) do not exist yet, lives under `runs/demo-1/` and calls the stages' own run functions.
- **What must not be repeated:** a claimed quality the numbers do not show; a threshold typed to make a table look better; deleting or editing anything under `dataset/`.
- **Ignored evidence paths:** None.

### Research required before code

How each stage is started (run functions and their arguments in `src/curation/*/run.py`), how the ground-truth builder names scenarios and sources, how the dev profile's paths resolve from the run's working directory.

### Configuration impact

None expected (a run); any profile overlay for the run lives under `runs/demo-1/` and is listed in the report.

## Completion report

- **Work completed:**
- **Result and evidence:**
- **Important changes and reasons:**
- **Problems, risks and remaining work:**

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
|  |  |  |  |  |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
|  |  |  |  |  | Configurable / protocol-bound / artifact-bound / safety-bound / test-only / defect |

## Handoff

- **Current status:**
- **What was already done:**
- **What the next agent must do:**
- **What must not be repeated:**
