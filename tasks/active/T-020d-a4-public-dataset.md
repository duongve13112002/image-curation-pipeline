# T-020d: A4 on a public concept-labelled dataset

## Brief header

- **Goal:** run experiment A4 (SigLIP 2 against Qwen3-VL-Embedding-2B) a second time on a downloaded public dataset labelled by concept, with enough groups for the pre-registered rule to decide (decision 163), the user's gold staying the primary evidence.
- **Done check:** phase 1 (scout): a ranked shortlist in `.tmp/T-020d/scout.md` with every number verified from a primary source; phase 2 (build and run, separate brief): the dataset in the project under the configured data root with a note (URL, revision, licence, SHA-256), the A4 report under `evidence/a4-public/`.
- **Scope:** phase 1 reads the web only; phase 2 scope is set in its own brief.
- **Out of scope:** changing the profile default (SigLIP 2 stays unless the user decides otherwise, decision 158); the user's gold folders (read only).
- **Output:** scout reply under 20 lines; details in `.tmp/T-020d/scout.md`.
- **Step budget:** about 60 tool calls for the scout.
- **Run limit:** scout 60 minutes; no download, no GPU, no paid call.
- **Trivial:** no.

## Step 0, phase 2a (Caltech-256 preparation, CPU only; written 2026-11-12)

**Unknowns and failure modes** (class: documented = read this session, NF = not yet verified)
- Archive facts NF in this phase: image count (scout: 30,607 incl. clutter?), class count, clutter class, per-class min and median, archive format and checksum (scout: 1.2 GB tar, v1.0, CC BY 4.0). All measured after download (decision 161), none taken from the scout.
- Untrusted tar: path traversal, links, non-image members, odd names (`.DS_Store`, `Thumbs.db`) -> extract with `tarfile` member checks into a new empty dir, run with `python -I`; refuse links and absolute or `..` names; the gold reader refuses links and sub-folders.
- Gold reader reads concept files only as `info.txt` line 1 (separator `|`) -> a class name containing `|` would split; verify none. Caltech has no per-class description: `info.txt` holds one line (empty description is safe: `queries.py:34` falls back to the name).
- Split (`docs/stages/G-ground-truth.md`, Split): `split_group` = keyword component. Caltech keywords are unique per folder, so I expect about one group per class (about 256) and not the scout's 143 (which assumed run 1's 56 % share); `dev_fraction` 0.5 comes from the example, the dry-run measures the real number. Two classes with equal folded names would merge into one group (checked).
- Size: 256 x 80 = 20,480 images is about 22 times run 1's 936 for the later GPU phase (S2 for two models): affects phase 2b time, not 2a. Windows: path length and `.`-in-folder names (`001.ak47`) are fine; copies are real files (no links).
- Rules: no hash list or safety claim (R-009); clutter, if present and documented as non-concept, is excluded with the source cited, else kept out of `exclude` only on the PM's word.

**Questions (ranked)**
1. Per-concept sample size N: proposal N = 80 if the measured minimum is at least 80 (scout: min 80, NF), else the minimum; seed 0 (driver value, written to the task file and `runs/a4-public/sample.json`). A smaller N (40) would halve the GPU time of 2b. OK?
2. Gold folder names: proposal keep the dataset's `NNN.name` verbatim (provenance), `info.txt` keyword = `name` with the numeric prefix removed. OK?
3. `ground_truth.split`: proposal `keyword_components`, `dev_fraction` 0.5, `pinned: null`, `seed` 0, all other scenarios off (as run 1). OK?
4. Arm data roots: proposal `data/datasets/caltech256/data/` for the ground-truth build (as ordered) and `data/datasets/caltech256/a4-siglip` and `.../a4-qwen` for the arms' S2/S3 data. OK?
5. Do I fetch the dataset's record page (`data.caltech.edu`) for URL, licence text, checksum and file size, from the same primary host as the archive? Proposal: yes, that page and its API only.

**Plan** (finish line = the six plan items of the brief with the numbers in this file and in note N163)
1. Download the tar + record page into `raw/` (one file, hash it, compare with the host's published checksum if any).  2. Extract into an empty dir; count images, classes, clutter, min and median per class; write N163.  3. Convert to `gold/` with a driver at `runs/a4-public/prepare.py` (SHA-256 recorded).  4. `python -m curation.ground_truth build` with `CUDA_VISIBLE_DEVICES=-1`.  5. Dry-run the split on the gold folders: groups and images per side.  6. Write the four arm profiles (drop `export.tag_separator`) and record their SHA-256.  Then STOP (no GPU, no Git writes).

**PM answers of 2026-11-12:** all five proposals accepted; N = 80 with seed 0 (or the measured minimum), plus the nested N = 40 list (first 40 of the same seeded order); disk of `data/datasets/caltech256/` recorded against the 30 GB budget.

## Steps (phase 2a)

- Step 1 (record): `runs/a4-public/fetch_record.py` (SHA-256 of record.json c0736da5...8106): a first call with the default urllib user agent got HTTP 403; with the generic client name `dataset-fetch/1.0` it worked. Record: title "Caltech 256", version 1.0, DOI 10.22002/D1.20087, licence `cc-by-4.0` (spdx; "Creative Commons Attribution 4.0 International"), one file `256_ObjectCategories.tar`, 1,183,006,720 bytes, published checksum `md5:67b4f42ca05d46448c6bb8ecd2220f6d`; description text: 256 categories, 30,607 images in total, minimum 80 per category, "a new and larger clutter category".
- Step 1b (download): the content link redirects to `caltech2.osn.mghpcc.org` (the record's own storage back end; same file, verified by the host's md5). Single stream measured about 0.26 MB/s (about 75 min, above the 60-minute run limit), so it was stopped (TaskStop of my own background task, partial file overwritten) and replaced by `download_ranged.py`: HTTP Range blocks over 6 connections (host answers 206, probe `range_probe.py`).

- Step 1c (verified): 1,183,006,720 bytes, md5 = published, SHA-256 `08ff01b03c65566014ae88eb0490dbe4419fc7ac4de726ee1163e39fd809543e`, 809 s (`runs/a4-public/download_ranged.log`).
- Step 2 (measured): safe extract 30,608 regular files; 257 folders (256 + `257.clutter`), 30,607 images, all JPEG, min 80, median 100, max 827; 2 non-image files (`056.dog/greg`, `198.spider/RENAME2`). Note N163 written (`docs/note/`, index row added).
- Step 3 (gold): `prepare.py convert --seed 0 --n 80 --exclude 257.clutter` (clutter: the record's own description calls it a background-rejection category): 256 folders, 20,480 images, `info.txt` = the name without `NNN.`; no `|` and no case-folded duplicate among the names (the driver refuses otherwise). `runs/a4-public/sample.parquet` (whole seeded order, `in_sample`, `in_nested` = first 40: 10,240 images).
- Step 4 (ground truth): `python -m curation.ground_truth build --profile runs/a4-public/a4pub.base.yaml --project-root <main> --run-id gt-caltech256`, `CUDA_VISIBLE_DEVICES=-1`: `gold_baseline` `sc-09ae85fae44c72c5`, crawl `crawl-e251af54d153458e`, 20,480 rows (`runs/a4-public/gt_build.log`); key dir `data/datasets/caltech256/data/shards/acca9adcf04f21f97b6d4285c484186b/ground_truth/410766ea928f4f79b70c55d48f90f639`.
- Step 5 (split, from the build's own `labels_gt`, strategy `keyword_components`, `dev_fraction` 0.5, seed 0): **dev 128 groups, 10,240 images; test 128 groups, 10,240 images; 256 groups in all** (one per class: no shared keyword). 10 rows have `expected_outcome` null (4 dev, 6 test); by the documented baseline rule these are byte-identical duplicate files (`dup_group` set), not separately checked here.
- Step 6 (profiles): five files in `runs/a4-public/` load at `mode=score` (`.tmp/T-020d/check_profiles.py`). Disk of `data/datasets/caltech256/`: raw 1.183 GB + extracted 1.159 GB + gold 0.847 GB + data 0.849 GB = 4.039 GB of the 30 GB budget (decision 162).

### Profile and driver SHA-256 (the run gate of T-020a: check before phase 2b)

| File | SHA-256 |
| --- | --- |
| a4pub.base.yaml | `530dadcbc87287010142ad2555004d22a9f204c7ecd73529363d5c8228b25393` |
| a4pub.siglip.yaml | `9e154a2d6cf2bfdd3e93a363d9fa901205de28bcebd4ca05c0851a063de1f918` |
| a4pub.qwen-raw.yaml | `7d652f028b3d412003190126ffd5a746df39393c59e4dc4d4ae0a06185878cb7` |
| a4pub.qwen-instr.yaml | `2eba10b8afdc549e7c55a4a9f89854da29b72f2f4692c36f765801dd92bced2f` |
| a4pub.qwen-cased.yaml | `126c298291425658841de09b5f55be3226ca950464fc68e6d8f66e508e1e8d60` |
| prepare.py | `47ede6f83d92b8a75c6aba5d32c39c6a00ec6f357825bdab5a52752655f61810` |
| download_ranged.py | `a0cc801fc473c1e4687c56e46a84c6cf1d6053e6f3de0a675b18366c82b4695d` |
| fetch_record.py | `ccfa7366cecfcac3a540ba0081555f1b57da8e35d2a455f0abfad1d3d51bf8fb` |
| download.py (stopped, superseded) | `5a12d5055fce74c9ffc3fdfd2f7df0a3fe5b23471b23fc3fb02827b9e36029bb` |
| sample.parquet | `7a1aa3ee47417b8f9e738a3cc8c20a58385ac3d8b2c8d412dda28d791f0f5784` |

Driver values (not profile keys; recorded here): sample seed 0, N = 80, nested N = 40, order key = SHA-256 of `seed NUL folder NUL file name`.

## Phase 2b: SigLIP arm at N = 80 (GPU authorized for this task only; 2026-11-12, dev machine, RTX 5070 Laptop 8151 MiB)

Gate: `runs/a4-public/preflight.py` checked the five profile SHA-256 against the table above (all `OK`, none changed) and read `nvidia-smi` per device before every GPU stage and after it: baseline 0 MiB, no compute process each time, so no wait was needed (log `runs/a4-public/vram_log.txt`). Driver `drive.py` is run 1's copy plus process-tree RSS (own process and its descendants found by parent pid, never by name) and a 2 s timeline `stage_*.timeline.jsonl` (VRAM, tree RSS, file count under `<data_root>/shards`, which grows by 5 files per committed S2 shard). Environment `env.sh`, caches under the worktree `.tmp/T-020d/`, `HF_HUB_OFFLINE=1`.

| Stage (entry point as in run 1) | Wall time | Result | Peak VRAM sampled | Peak RSS (process tree) |
| --- | --- | --- | --- | --- |
| S0/S1 decode (CPU) | 79.4 s | 20,480 ok in 103 shards of 200 | none (CPU) | 1,369 MiB |
| S2 smoke (1 shard, 200 images) | 43.3 s | 200 ok | 1,956 MiB (worker's own peak 1,802 MB) | 3,095 MiB |
| S2 rest (102 shards) | 1,100.8 s | 20,276 ok, failed {}, unfinished [] | 1,956 MiB (worker 1,802 MB) | 3,169 MiB |
| S3 concepts | 42.7 s | ok | 1,630 MiB | 2,715 MiB |
| export-arm | seconds not timed | `arms/siglip`: 20,480 images, 256 concepts | none | not sampled |

Measured S2 split (startup versus steady state, from the timeline): in the rest run the first shard was committed at 29.1 s (process start, model load and the first shard); from that commit to the end 101 shards = 20,200 images took 1,071.1 s = 10.6 s per shard = **18.9 images per second** (this includes the pass's own writes). SigLIP arm total on the GPU stages (smoke + rest + S3) = 43.3 + 1,100.8 + 42.7 = 1,186.8 s (19.8 min); with decode 79.4 s: 1,266.2 s.

Step 5 (after the arm): VRAM 0 MiB, no compute process on device 0 (preflight after S2 rest, after S3 and a final check at 18:15:29, all `exit 0`); every process of mine ended (the driver and the background shell exited, no process left to stop); no Git write. The one warning in the logs is the transformers message "eos_token_id must be None or an integer within the vocabulary ... got 49407" for the SigLIP text config, and a `torch.jit.load` FutureWarning (no effect on the result; the same S3 model runs as in run 1).

**Estimate for the other three arms (NOT measured; inputs shown):** run 1 measured the Qwen S2 rest at 213.84 s against 119.14 s for SigLIP on the same 788 images (ratio 1.79, both include startup); S3 per arm took 52.9 s (qwen-raw, run 1) against 56.8 s for SigLIP there and 42.7 s here (S3 does not scale with the image count). Applying 1.79 to 1,100.8 s gives about 1,970 s (about 33 min) for the Qwen S2 (shared by the three Qwen arms), plus 3 S3 of about 50 s each (about 2.5 min) and one more decode of 80 s: about 37 min for the other arms at N = 80. For N = 40 (10,240 images) the S2 steady part would halve; that needs its own gold, ground-truth and decode, and is not built.

Files (SHA-256): `runs/a4-public/drive.py` `56d1f8d81e64084dc2c8986ca7d13e29bc06023ae841ea49dd599414b3b41ac9`; `preflight.py` `5c178021e463a6448c4db5203c78dc8dcfbf92e70a753c0e3b442583c34dc608`; `run_siglip.sh` `c95cadf06a3b8be0775d74f5d98131ca77b6c5196fc6515f15980065e1ff7e77`; `env.sh` `9b98c5903d54a5f222703423f0f10f5302b20a89b0da9351bb60b83977de0d99`; also `stage_*_siglip.json`, `stage_*_siglip.timeline.jsonl`, `run_siglip.log`, `arms/siglip/`. Data: `data/datasets/caltech256/a4-siglip` (0.98 GB).

## Phase 2c: the three Qwen arms and the compare (GPU authorized; 2026-11-12)

- Gate: all five profile SHA-256 `OK` before the Qwen decode, before the S2 rest and before each S3; `nvidia-smi` per device before and after every GPU stage: 0 MiB, no compute process, each time (`runs/a4-public/vram_log.txt`).
- Qwen decode 77.9 s; S2 smoke read first (200 ok, 48.5 s, 4,980 MiB, no missing key); S2 rest 1,795.4 s (102 shards, 20,276 ok, steady 11.5 images/s); S3 raw / instr / cased 48.1 / 43.1 / 51.1 s; arms exported right after their own S3. Totals in `evidence/a4-public/report.md` section 4.
- Incident: the first S3 attempt (`run_qwen.log`) failed at profile load for all three arms (the PM's T-012 merge changed the main checkout's example configs under the profiles' relative `extends`; worktree code did not know the new keys). No state changed. Repaired by loading byte-identical profile copies from the worktree `runs/a4-public/` (same file SHA-256, same config hashes as the S2 records): `run_qwen_s3.sh`, `run_qwen_s3.log`. Gate gap for T-TOOL-4: the file-hash gate does not cover extended configs.
- Compare (`run_compare.sh`, CPU): `{"winner": "siglip", "separated": true, "dev_separates": true, "test_replicates": true}`; difference A - B (qwen-cased minus siglip), `keyword@1`: dev -8.0 [-11.8, -4.8] over 128 groups, test -8.8 [-13.5, -4.3] over 128 groups. SigLIP `keyword@1` 95.1 dev / 92.6 test; best Qwen 87.1 / 83.7.
- Gold comparison (report section 5): same direction as run 1 (dev -9.9 [-25.3, 2.9], 19 groups; test -19.5 [-40.9, -3.7], 15 groups; no winner there); this run separates the models, run 1's recorded verdict is unchanged.
- Written: `evidence/a4-public/report.md`, `evidence/a4-public/numbers.json` (in the worktree, untracked until the PM commits). `embedding.main_model.chosen` and the profile default were not touched. Final GPU check 18:58:08: 0 MiB, no compute process.
- Scripts (`runs/a4-public/`, Git-ignored): `run_qwen.sh` (SHA-256 of the files is in `runs/a4-public/` only; not gated), `run_qwen_s3.sh`, `run_compare.sh`; scratch scripts kept under `.tmp/T-020d/`: `timing.py`, `steady.py`, `make_numbers.py`, `check_profiles.py`, `hash_check.py`, `case_check.py`, `json_equal.py`, `peek_result.py`, `show_record.py`, `split_stats.py`.

## Task brief

- **Task name:** T-020d, A4 on a public dataset. R-IDs: R-004, R-007, R-008.
- **Responsible role:** scout (phase 1), then dev (phase 2).
- **Task difficulty and assigned model:** scout: Claude Sonnet 5.5, medium effort.
- **Reasoning effort and reason:** `medium`: web research with primary-source verification.
- **Preloaded skills:** `handoff-report`.
- **Current status:** scout brief written.
- **What was already done:** T-020a ran A4 on the gold (no winner; 19 dev groups); T-020b made the main embedding a profile choice and added the pinned split and A4 options; T-020c analyses run 1 on CPU.
- **Expected output:** see the brief header.
- **Constraints and security cautions:** downloads only within decision 162 (at most 30 GB in total, into the project, Git-ignored, read only, recorded in a note); licences recorded, not blocking (decision 4); every number from a primary source (R-008, decision 161); never assume a dataset's size, class count or licence from memory.
- **What must not be repeated:** a guessed dataset statistic.
- **Ignored evidence paths:** None: the scout reads public pages only.

### Research required before code

Listed in the scout brief: the dataset's image count, class count, per-class image counts, class names and descriptions, licence, download size, file format and host (with revision pinning).

### Configuration impact

None for the scout. Phase 2 lists the data root and ground-truth source keys it uses.

## Completion report

- **Work completed:** phase 2a, steps 1 to 6 above (download, verify, measure, convert, ground truth, split, profiles). No GPU, no paid call, no Git write, nothing under `.secrets/`, `runs/a4/` or `dataset/` touched.
- **Result and evidence:** see Steps; counts in N163 and `runs/a4-public/measure.json`.
- **Important changes and reasons:** (1) the single-stream download was too slow for the run limit, so it was replaced by Range blocks over 6 connections of the same file (same host link; the content is served from the record's storage back end `caltech2.osn.mghpcc.org`, verified by the host's md5); (2) a default Python user agent was refused with 403, a generic client name was used; (3) `a4pub.base.yaml` gains explicit `ground_truth.gold_source`, `seed`, `split` keys (same values as run 1's inherited ones apart from the gold root) and drops `export.tag_separator`.
- **Problems, risks and remaining work:** (a) phase 2b size: 20,480 images is about 22 times run 1's 936; the N = 40 list (10,240 images) needs its own gold and ground-truth build (not built: the PM decides from the one-arm timing); (b) five class names keep a `-101` suffix from the dataset (verbatim by the PM's rule), which the text encoders see as part of the query; (c) 2 stray non-image files in the archive, skipped; (d) the `gold_baseline` crawl keeps the folder names `NNN.name` in its paths (it is the untouched layout by design); A4 scores image embeddings against keyword text and never reads paths, so this is no leak for A4; (e) overlap with the encoders' training data is unknown.
- **`not_run`:** S0/S1 decode, every GPU stage, `gpu_preflight`, `run_approval_gate.py check` (cannot record here, T-TOOL-4 D7), pytest (no tracked code changed), mutation tests (none needed).
- **Noticed, not done:** the shell guard allows no deletes under `data/`, so the superseded partial download file was overwritten by the new one rather than removed; `.tmp/T-020d/` keeps four small scripts (`show_record.py`, `split_stats.py`, `check_profiles.py`, `scout.md`).

## Handoff

- **Current status:** phase 2a done and stopped; the dataset, tables and profiles are ready for phase 2b under `data/datasets/caltech256/` and `runs/a4-public/`.
- **What was already done:** archive verified (md5 and SHA-256), 256 concepts x 80 images in the gold layout, `gold_baseline` built (20,480 rows), split dev 128 / test 128 groups (10,240 images each), five profiles loading at `mode=score`, note N163.
- **What the next agent must do:** the PM sends the peer notice; then phase 2b: check the profile SHA-256 above, `gpu_preflight` (nvidia-smi baseline), decode (S0/S1) into the two arm data roots, ONE arm first (S2 smoke on one shard, then the rest) and report its measured time so the PM can choose N = 80 or the nested N = 40; then the other arms, `compare` with `--key-dir data/datasets/caltech256/data/shards/acca9adcf04f21f97b6d4285c484186b/ground_truth/410766ea928f4f79b70c55d48f90f639`.
- **What must not be repeated:** the single-stream download (about 0.26 MB/s); the default Python user agent (HTTP 403); `python -I` for project code (it drops `PYTHONPATH`); re-sampling (the order is fixed by seed 0, the table is `runs/a4-public/sample.parquet`).
