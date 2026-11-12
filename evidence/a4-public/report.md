# A4 on Caltech-256: SigLIP 2 So400m against Qwen3-VL-Embedding-2B as the main embedding (T-020d, decision 163; R-004, R-007, R-008)

`purpose: smoke` (dev machine, one RTX 5070 Laptop 8151 MiB). Same experiment, same metric, same rule and same code as A4 run 1 (`evidence/a4/report.md`); only the labelled set differs. These numbers never enter a threshold or a calibration. Evidence class: **experiment** = measured in this run; **documented** = read from the dataset host's record; **assumption** = not measured. Percentages are shown with one decimal; full precision is in `numbers.json`.

## 1. Verdict by the pre-registered rule (unchanged since run 1; no rule change after seeing numbers)

**`siglip` wins.** Rule (N153, `embedding.bakeoff`): a winner only if the dev interval of the paired difference excludes 0 AND the test difference has the same non-zero sign. Primary metric `keyword@1`, `siblings: count`, scope `pooled`, paired bootstrap over `split_group` (2000 resamples, seed 0, 95 %). Best arm per model, chosen on dev: `qwen-cased` (A) and `siglip` (B). Difference A - B:

| split | difference (points) | 95 % interval | groups |
|---|---|---|---|
| dev | -8.0 | [-11.8, -4.8] | 128 |
| test | -8.8 | [-13.5, -4.3] | 128 |

The dev interval excludes 0 (`dev_separates` true) and the test difference has the same sign and also excludes 0 (`test_replicates` true). `embedding.main_model.chosen` is **not** written by this task: the profile default is unchanged (decision 158) and no overlay exists; what the result means for the decision of record is the PM's and the user's call.

## 2. Numbers (percent; Wilson 95 % interval, then the `split_group` bootstrap interval; n = 10,240 images per split, 128 groups)

| arm | `keyword@1` dev | `keyword@1` test | `keyword@5` dev | `keyword@5` test |
|---|---|---|---|---|
| siglip | 95.1 [94.7, 95.5] g [92.7, 97.2] | 92.6 [92.0, 93.1] g [89.1, 95.5] | 98.4 [98.1, 98.6] g [96.5, 99.8] | 97.6 [97.3, 97.9] g [95.3, 99.3] |
| qwen-raw | 87.1 [86.5, 87.8] g [83.3, 90.7] | 83.7 [83.0, 84.4] g [78.9, 87.9] | 96.4 [96.0, 96.7] g [93.9, 98.5] | 96.3 [95.9, 96.6] g [93.4, 98.4] |
| qwen-instr | 86.7 [86.1, 87.4] g [83.1, 90.1] | 84.4 [83.7, 85.1] g [80.2, 88.2] | 96.1 [95.7, 96.4] g [93.9, 97.8] | 96.5 [96.1, 96.8] g [94.8, 97.8] |
| qwen-cased | 87.1 [86.5, 87.8] g [83.3, 90.7] | 83.7 [83.0, 84.4] g [78.9, 87.9] | 96.4 [96.0, 96.7] g [93.9, 98.5] | 96.3 [95.9, 96.6] g [93.4, 98.4] |

Concept retrieval (`name/max`, the only distinct concept form here) @1 dev / test: siglip 95.1 / 92.6; qwen-raw and qwen-cased 87.0 / 83.7; qwen-instr 86.7 / 84.4. Every metric of every arm, with both intervals, is in `numbers.json`; `runs/a4-public/a4_numbers.md` is the compare tool's own table.

Reading the table, not a rule outcome: only the A - B difference on `keyword@1` is a paired test. The per-arm intervals are descriptive (the Wilson ones treat images as independent and are too narrow, F7 of run 1). No paired difference was computed for `keyword@5`, so no statement is made about it beyond the point values.

Two facts about this dataset that make rows identical (asserted by `make_numbers` over every field of dev and test, `metrics_equal_to` in `numbers.json`): (a) `qwen-cased` equals `qwen-raw` exactly because all 256 keywords are already lowercase (0 of 256 contain an uppercase letter), so `lowercase: false` changes no text; (b) `keyword-nosib` equals `keyword`, and the four concept query forms are equal to each other, because every concept has one keyword and the dataset has no description (so `name_and_description` is the name). The sibling problem of run 1 (review F8) therefore does not arise, and the description effect of run 1's closing report cannot be tested here.

## 3. Dataset record (N163, `docs/note/N163-caltech-256-v1-0-record-archive-and-measured-counts.md`)

CaltechDATA record `nyy15-4j048`, DOI 10.22002/D1.20087, version 1.0, licence "Creative Commons Attribution 4.0 International" (documented). Archive `256_ObjectCategories.tar`: 1,183,006,720 bytes, md5 equal to the published `67b4f42ca05d46448c6bb8ecd2220f6d`, SHA-256 `08ff01b03c65566014ae88eb0490dbe4419fc7ac4de726ee1163e39fd809543e` (experiment). Measured: 257 folders (256 categories + `257.clutter`), 30,607 images (all JPEG), per-folder minimum 80, median 100, maximum 827; two stray non-image files skipped. `257.clutter` excluded (the record's description calls it a background-rejection category). Gold copy: 256 concepts x 80 images (seed 0, SHA-256 order), 20,480 images, `info.txt` = the class name without its numeric prefix. Split (`keyword_components`, `dev_fraction` 0.5, seed 0): dev 128 groups / 10,240 images, test 128 groups / 10,240 images (one group per class; no shared keyword).

## 4. Arm timings (experiment; sampled peak = `nvidia-smi` every 2 s; RSS = the driver plus all its descendants; VRAM before and after every GPU stage: 0 MiB and no compute process, `runs/a4-public/vram_log.txt`)

| stage | wall time | result | peak VRAM sampled | peak RSS (tree) |
|---|---|---|---|---|
| SigLIP decode (CPU) | 79.4 s | 20,480 ok (103 shards of 200) | none | 1,369 MiB |
| SigLIP S2 smoke (1 shard) | 43.3 s | 200 ok | 1,956 MiB (worker 1,802 MB) | 3,095 MiB |
| SigLIP S2 rest (102 shards) | 1,100.8 s | 20,276 ok | 1,956 MiB | 3,169 MiB |
| SigLIP S3 | 42.7 s | ok | 1,630 MiB | 2,715 MiB |
| Qwen decode (CPU) | 77.9 s | 20,480 ok | none | 1,613 MiB |
| Qwen S2 smoke (1 shard) | 48.5 s | 200 ok, no missing key, no close error | 4,980 MiB (worker 4,824 MB) | 4,015 MiB |
| Qwen S2 rest (102 shards) | 1,795.4 s | 20,276 ok, nothing failed or unfinished | 4,944 MiB (worker 4,788 MB) | 3,858 MiB |
| Qwen S3 raw / instr / cased | 48.1 / 43.1 / 51.1 s | ok | 4,296 MiB each | 4,247 / 4,910 / 2,332 MiB |

Steady state (from the 2 s timeline, 5 files per committed shard): SigLIP S2 18.9 images/s (101 shards after the first commit at 29.1 s, 1,071.1 s); Qwen S2 11.5 images/s (101 shards after the first commit at 44.0 s, 1,750.1 s, 17.3 s per shard). Arm totals (decode excluded): SigLIP 1,186.8 s (19.8 min); Qwen S2 + three S3 = 1,986.2 s (33.1 min); with the Qwen decode 2,064.1 s (34.4 min). Phase 2b's estimate for the three Qwen arms was about 37 min (inputs: run 1's S2 ratio 1.79 and S3 about 50 s); the measured value is 34.4 min. Batch sizes were the dev example's, unchanged (Qwen image batch 4, SigLIP 16); everything fit.

## 5. Comparison with the gold closing report (`evidence/a4/closing-report.md`; run 1, the user's 43 folders)

| | gold (run 1) | Caltech-256 (this run) |
|---|---|---|
| units | 936 images, 19 dev and 15 test groups | 20,480 images, 128 dev and 128 test groups |
| dev difference A - B, `keyword@1` | -9.9 [-25.3, 2.9] | -8.0 [-11.8, -4.8] |
| test difference | -19.5 [-40.9, -3.7] | -8.8 [-13.5, -4.3] |
| rule outcome | no winner (dev interval includes 0) | `siglip` wins |
| `keyword@1` SigLIP / best Qwen arm, dev then test | 54.7 / 44.7, 70.4 / 50.8 | 95.1 / 87.1, 92.6 / 83.7 |

**Same direction on both splits and both datasets (SigLIP ahead); different rule outcome.** The gold run could not separate the models by the rule (closing report: 19 dev groups, estimated power of the rule about 0.25 for a gap of the observed size, about 70 groups needed for 0.8; that estimate assumes the gap is real); this run has 128 groups per side and separates them. The two results are therefore consistent, not contradictory, and this run does not change run 1's recorded verdict "no winner on the gold". Not comparable between the runs: the absolute rates (different label sets and difficulty: 256 English single-keyword object classes against 43 mostly Vietnamese multi-keyword folders), and the closing report's other readings (description in the query, language, siblings), which need data this set does not have. What this set does not test: multilingual keywords, multi-keyword folders, descriptions, and web-crawl noise. Overlap of Caltech-256 with either model's training data is unknown (not stated in the sources read; N163).

## 6. Deviations and incidents (PM decision pending user review)

- **S3 first attempt failed at profile load, no state changed.** The first run of the Qwen S3 and exports (`run_qwen.log`) ended with `ProfileError: 9 problem(s)` for all three arms. Cause: the PM merged T-012 piece 3 into the main checkout at 18:43, after the Qwen S2 had started (18:20); the profiles' relative `extends: ../../configs/curation.dev.example.yaml` resolves to the main checkout's example configs, which now carry `review` and `decision` keys that this worktree's code (`bf8664f`) does not know. The driver refused before `Storage.open`, so no S2 or S3 data changed and no GPU was involved (VRAM 0 MiB after).
- **Fix:** `runs/a4-public/run_qwen_s3.sh` loads the profiles from byte-identical copies in the worktree's `runs/a4-public/` (SHA-256 equal to the recorded table), so `../../configs` is the worktree's own example set, the one the code matches. The config hashes equal those recorded by the earlier stages (`sha256:2dbc9a67...1a41` for the Qwen S2 and S3, `sha256:2f4df1d6...60b6` for the SigLIP S3), so the second attempt used the same configuration as the S2 passes. The compare ran from the same copy. This was a repair of my own driver call, not a change of the experiment.
- **Gate gap to note (T-TOOL-4):** the per-profile SHA-256 gate does not cover the files a profile extends; a change of the example configs under a running job is invisible to it.
- The Qwen S2 was one run of 102 shards (smoke shard read first, as required); the three Qwen arms share it. The SigLIP and Qwen pipelines used the same decode, shards, split and answer key.

## 7. `not_run` and limits

Not run: fp16 for Qwen, batch-size tuning, a repeat with another bootstrap seed, N = 40, any statement per language, any use of these numbers as a threshold; no review of this report by a second agent. The instruction sentence of `qwen-instr` is an adaptation to images (assumption, not a model-card text). `qwen-cased` adds nothing on this dataset (section 2), so the choice "best of three Qwen arms" is in effect a choice between two texts here.

## 8. State at the end

GPU: after the last S3 and export (18:54:42) and after the compare (18:58:08) `nvidia-smi` shows 0 MiB used and no compute process on device 0; no process of this task is running. Files: `runs/a4-public/` (Git-ignored: drivers, profiles, stage JSON with timelines, `a4_result.json` SHA-256 `58ee79984a79c52012751fa5c05d5bf04c476d88511cea3f5772104d837e321a`, `a4_numbers.md` SHA-256 `b4799cdb88de66f9ad01098f6ed1a1de57ef81ad70e4f9eea5191dfb8c298a95`, `vram_log.txt`), `evidence/a4-public/numbers.json` (SHA-256 `022d66d46f42743a65f9573414769466b7e5db09ee264f93cd1bf5aa7f089ec4`), `docs/note/N163-...`. Profile SHA-256 values: `tasks/active/T-020d-a4-public-dataset.md`.
