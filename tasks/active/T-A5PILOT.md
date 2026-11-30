# T-A5PILOT: A5 language-stratified embedding comparison, local pilot

Worker a5p1 (Codex, scout, worktree a5p detached at f2050cd4); file copied to main by the PM on 2026-11-30. Decision 635; T-OPTALL-1130 row U21 A5.

## Brief header

- **Goal:** A5 language-stratified comparison on existing A4 evidence; R-008, R-007, R-040; decisions 635, 306/S44, 424.
- **Done check:** sourced per-stratum A4 metrics with counts and Wilson intervals, or the specified stop reason and, if needed, a GPU command.
- **Scope:** this task file and main checkout `runs/a5pilot/` only; no runtime changes or commit.
- **Out of scope:** paid calls, GPU, downloads, VLM calls, model switch, `apply --execute`.

## Step 0

1. **Unknowns and failure modes:** A4 may not retain per-keyword scores; gold may have no language field; main checkout output path is outside writable roots. Data and evidence must remain read-only.
2. **Questions:** (1) Are explicit gold keyword languages available? If not, stop; language-ID model selection belongs to the user. (2) Are A4 per-keyword outputs available for both models? If not, specify GPU command where evidence supports one.
3. **Plan:** trace A4 driver, command, models, metrics and output schema; inspect gold and mapping metadata without image folders; if both prerequisites exist, calculate per-language counts and Wilson intervals from stored data; otherwise document the exact blocker.

## Configuration impact

None: scout report only; no runtime code, configuration, profiles, or schema changes.

## Steps

- Step 1: traced `runs/a4/drive.py`, profiles, run guide, report, snapshots and retrieval implementation. Stored arms contain vectors and keyword metadata, not a precomputed score table; existing CPU retrieval computes ranks from them.
- Step 2: gold README and A4 report specify no per-keyword language field; baseline uses concept text files, and the example mapping has no language column. Stopped here as instructed; a language-ID model is a user choice.

## Completion report

- **Result and evidence:** A4 built `gold_baseline`, decoded S0/S1, ran S2 and S3 via `runs/a4/drive.py`, exported four arms and ran `python -m curation.embedding_eval compare` as in `runs/a4/RUN_GUIDE.md`. Dev-selected arms: SigLIP 2 So400m (`a4.siglip.yaml`) and Qwen3-VL-Embedding-2B (`a4.qwen-cased.yaml`). A4 measured image-keyword `keyword@1` by dev/test; Wilson intervals are descriptive and unclustered. The stored `arm.json` files each list 936 image paths, 47 distinct keyword texts and 43 concepts; `arm.npz` files exist. Snapshot source specifies image and keyword vectors and retrieval source computes similarity/rank on CPU. This is not a newly executed reproduction.
- **Important changes and reasons:** no stratification without reliable language labels; no hand-written language inference (S36, R-032). A4 ran `gold_baseline`, not `split_folder`; the A4 base profile disables `split_folder`. Existing arms support the baseline comparison but do not establish A5 performance on split-folder scenarios.
- **Problems, risks and remaining work:** no language field in the documented gold `info.txt` format, A4 `labels_gt` or arm metadata. All 43 gold folders use `info.txt`, which takes precedence over the mapping CSV; the example CSV header is `folder,name,description`. A4 explicitly reported per-language results unavailable. A user-selected language-ID model or supplied language labels are required. The main checkout `runs/a5pilot/` was outside the worker's writable roots; nothing was written there.

| Language stratum | Keywords | A4 `keyword@1`, Wilson interval | Reason |
|---|---:|---|---|
| Unmeasured | unmeasured | unmeasured | Per-keyword language source unavailable; stop at step 2. |

- **not_run:** CPU stratification and intervals (missing language labels); GPU, model downloads, paid or VLM calls (prohibited); tests, lint and mutation (no code changed); split-folder scoring (not present in the A4 baseline evidence).
- **Noticed, not done:** A4's historical profile includes the removed `export.tag_separator`; T-020c reports it is refused by current loading, so the historical command is provenance, not a validated current rerun command.

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| A4 command, inputs, metric, model arms | `runs/a4/RUN_GUIDE.md`, `runs/a4/report.md`, `runs/a4/a4.*.yaml`, `runs/a4/drive.py` (main checkout, Git-ignored) | raw | Gold baseline, S2/S3, four arms; dev/test keyword@1 and selected arms; no language column. | documented |
| Stored scores or sufficient inputs | `runs/a4/arms/{siglip,qwen-cased}/arm.json`, `arm.npz`; `src/curation/embedding_eval/snapshot.py`, `retrieval.py` at f2050cd4; `tasks/active/T-020c-a4-closing-analysis.md` | raw | Vectors, metadata and CPU ranking available; no precomputed per-keyword score table. | source-verified |
| Language source | `dataset/README.md`, `dataset/_example/mapping.csv`, `contracts/README.md` labels_gt, `runs/a4/report.md` | raw | Gold metadata has keyword and description; no language. | documented |
| Scenario relevance | `docs/stages/S2-gpu-pass.md`, `S3-concept-scores.md`, `G-ground-truth.md`; `runs/a4/a4.base.yaml` | raw | A5 listed for S2/S3 and split-folder; A4 profile disables split-folder. | documented |

### Configuration audit

None: no runtime change.

## Handoff

- **Current status:** BLOCKED at step 2 on a language source (user choice); scout complete.
- **What was already done:** identified baseline arms, retrieval inputs, metric and the missing keyword language evidence.
- **What the next agent must do:** with a user-selected language-ID model or user-supplied per-keyword language labels, validate split-folder scope and whether a GPU pass is needed, then compute stratified metrics from the stored arms on CPU.
- **What must not be repeated:** no language heuristics, model choice, paid calls, GPU run or A4 rerun without authorization; no claim that baseline arms cover split-folder.
