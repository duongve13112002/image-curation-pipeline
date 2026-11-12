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

## Step 0 (run role: written, then continuing without waiting; decisions 78 and 144)

**Facts found.** Python and caches: main checkout `.venv` (the worktree has none), `PYTHONPATH` = this worktree's `src`, TEMP/TMP/HF_HOME under `.tmp/T-DEMO-1/`. No `curate` command (T-013a), so a driver `runs/demo-1/drive.py` calls `run_decode_pass`, `run_gpu_pass`, `run_concepts`, `run_dedup` with settings from the profile. The five models exist only in the main checkout's `models/` (Git-ignored); the unchanged profile reads `models/...` under the project root, so they are copied byte for byte with project Python (no links) into this worktree's `models/`; no download. The gold set is copied the same way. `python -m curation.ground_truth build` builds every enabled scenario of the profile (no scenario filter); I run it as is and use only `composed_crawl`.

**Unknowns, ranked.** (1) The unchanged profile's `input.sources` is the gold folder, but the stages must run on the scenario crawl; the crawl root is a run argument, not a profile policy value. Conservative choice (PM decision pending user review): the driver loads the profile file unchanged (hash recorded) and builds the stage settings, then replaces only the source list by the one crawl root of `composed_crawl`; if a stage refuses that, stop and report. (2) Whether the crawl carries concept files for S3 (side files are omitted in composed scenarios; the builder's `concept_out` may write them): read from the build. (3) Models copied into the worktree rather than read from the main checkout (disk only, reversible, logged).

**Order.** CPU: copy gold, fingerprint check, ground-truth build, S0/S1 decode (CPU pool). GPU, one job at a time, `nvidia-smi` before and after each, baseline 0 of 8151 MiB: (a) S2 on one shard (smoke gate, read record and outputs), (b) S2 rest, (c) S3 (text tower, then scoring), (d) S4 `dedup_center`, `dedup_pairs` (GPU index only if the profile selects it). Then `dedup_clusters` = `not_run`. Analysis against the answer key on CPU (`runs/demo-1/analyse_*.py`), contact sheets, `report.md`.

**What could go wrong.** Another session holds VRAM (wait, never kill); VRAM over the 7 GB budget on the 8 GiB card; Windows 259-character paths (short run ids, crawl names are opaque); a stage refusing the crawl source or a sentinel (stop that stage, report with file and line, no fix); worker left running (record PIDs, check after each job); model hash mismatch after copy (stop).

**Finish line.** `runs/demo-1/report.md` with every item of the brief, VRAM table showing baseline restored, no process left, scratch removed except `runs/demo-1/`.

## Completion report

- **Work completed:** attempt 1 stopped on the unchanged dev profile (`status: template` + 45 sentinels). Attempt 2 with the PM's demo overlay `runs/demo-1/demo.profile.yaml`: ground-truth build (`composed_crawl`, 1124 images), S0/S1 (1124 ok, 56 s), S2 (smoke shard 199 ok, then rest 922 ok; 608 s), S3 (35 concepts, 1121 images, 125 s), S4 center and pairs (1118 nodes, 198 audit pairs); `dedup_clusters` `not_run` (sentinels). Analysis against the answer key and four contact sheets.
- **Result and evidence:** `runs/demo-1/report.md` (all tables, keys set with sources, hashes, VRAM before and after every GPU job: 0 of 8151 MiB each time, peaks 2972 / 2670 / 1718 MiB sampled). Key numbers: S4 exact SSCD ROC AUC 0.99999 and pHash 0.9944 over all pairs, every copy ranks 1 or 2 by SSCD, 3 of 188 copies (crops) missing from the audit table; S3 own-rank AUC 0.971 to 0.998 per step (all injected 0.980), 75.9 % of clean images at rank 1.
- **Important changes and reasons:** none to tracked files except this task file. Overlay deviations beyond the PM's list, both PM decisions pending user review: `dedup.candidate_search.compute: cpu` (installed faiss is CPU; S4 refused otherwise) and `features.working_size_long_side: 512` (a `fit_from_gt` sentinel S1 cannot run without). Models (5.1 GB) and gold (189 MB) copies remain in this worktree (Git-ignored); `data/` (483 MB) holds the stage outputs the analysis reads.
- **Problems, risks and remaining work:** five defects and gaps listed in the report (unrunnable dev example profile, `compute: gpu` with CPU faiss at `configs/curation.example.yaml:223` and `src/curation/dedup/search.py:121`, scratch path rule, no scenario selector, flat root becomes a pseudo concept). The build-time overlay file hash was not recorded. No GPU quality verdict for the S2 heads (images behind high watermark values not viewed).

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
|  |  |  |  |  |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
|  |  |  |  |  | Configurable / protocol-bound / artifact-bound / safety-bound / test-only / defect |

## Handoff

- **Current status:** done for S0 to S4 `pairs`; `dedup_clusters` `not_run`; nothing running; GPU at baseline.
- **What was already done:** everything in `runs/demo-1/`; inputs, `data/` and models stay in this worktree for reuse.
- **What the next agent must do:** the PM decides the two overlay deviations and the five gaps; a real run needs fitted values from T-002b and fit modes instead of the demo overlay; then delete this worktree's `models/`, `dataset/` and `data/` copies if no rerun is planned.
- **What must not be repeated:** copying gold and models again; running the stages again on the same store (they resume); typing thresholds.
