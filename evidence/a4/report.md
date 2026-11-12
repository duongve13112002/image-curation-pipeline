# A4 report: SigLIP 2 So400m against Qwen3-VL-Embedding-2B as the main embedding (T-020a, R-004, R-008, R-014, R-040)

`purpose: smoke` (dev machine, one RTX 5070 8 GB). These numbers decide the A4 choice for the dev overlay only; they never enter a threshold or a calibration. Evidence class per claim: **experiment** = measured in this run; **assumption** = not measured.

## Verdict by the pre-registered rule (no rule change after seeing the numbers)

**No winner: the gold set cannot separate the two models by the rule.** Rule (N153, `embedding.bakeoff`): a winner only if the dev interval of the paired difference excludes 0 AND the test difference has the same non-zero sign. Result: dev difference (best Qwen arm minus best SigLIP arm, primary metric `keyword@1`) = -9.9 points, 95% percentile interval [-25.3, 2.9] over 19 dev groups: includes 0, so the rule gives no winner. On test the difference is -19.5 [-40.9, -3.7] over 15 groups (same sign, excludes 0). *Reading, not a rule outcome:* every point estimate favours SigLIP on both splits (`keyword@1` SigLIP 54.7 dev / 70.4 test against the best Qwen arm 44.7 / 50.8), and the dev interval is wide because only 19 groups exist. `embedding.main_model.chosen` is therefore **not** written: no overlay `curation.dev.a4-overlay.yaml` exists, and the dev example's value stays as it is (experiment).

Chosen arm per model (dev only, then frozen for test): Qwen `qwen-cased` (keyword text keeps its case), SigLIP `siglip`. Concept-retrieval query form: Qwen `name_and_description/max`, SigLIP `name/max`.

## Numbers

Full tables with Wilson 95% intervals for every arm, split and metric: `runs/a4/a4_numbers.md` (`a4_result.json` is the machine form). Units: 936 images (472 dev, 464 test; 19 and 15 `split_group` groups), 1140 image-keyword pairs (664 dev, 476 test). Headline (percent, Wilson 95%):

| arm | `keyword@1` dev | `keyword@1` test | `keyword@5` dev | `keyword@5` test |
|---|---|---|---|---|
| siglip | 54.7 [50.9, 58.4] | 70.4 [66.1, 74.3] | 81.5 | 90.5 |
| qwen-raw | 44.1 [40.4, 47.9] | 48.3 [43.9, 52.8] | 58.9 | 78.2 |
| qwen-instr | 42.2 [38.5, 46.0] | 47.3 [42.8, 51.8] | 57.4 | 79.0 |
| qwen-cased | 44.7 [41.0, 48.5] | 50.8 [46.4, 55.3] | 64.2 | 89.5 |

Concept retrieval (`name_and_description/max` @1, test): siglip 70.9, qwen-raw 69.4, qwen-instr 70.7, qwen-cased 67.9: the two models are close on that form; the gap is in per-keyword retrieval.

Per language: **not reportable**: `labels_gt` has no language column and no per-keyword language, and no language rule was applied (experiment: schema read).

## Passes (experiment; sampled peak = `nvidia-smi` every 2 s, worker peak = the worker's own CUDA figure)

| pass | images | seconds | worker peak MB | sampled peak MiB | VRAM before -> after | compute apps after |
|---|---|---|---|---|---|---|
| SigLIP S2 smoke (1 shard) | 144 | 162 | 1802 | 1956 | 0 -> 0 MiB | none |
| SigLIP S2 rest (6 shards) | 788 | 119 | 1804 | 1958 | 0 -> 0 | none |
| SigLIP S3 | 43 concepts, 133 texts | 57 | 1574 | 1718 | 0 -> 0 | none |
| Qwen S2 smoke (1 shard) | 144 | 80 | 5030 | 5186 | 0 -> 0 | none |
| Qwen S2 rest (6 shards) | 788 | 214 | 5158 | 5314 | 0 -> 0 | none |
| Qwen S3 raw / instr / cased | 43 concepts | 53 / 36 / 38 | not listed | 5254 each | 0 -> 0 | none |

Batch sizes used were the dev example's guesses, unchanged (image batch 4 for Qwen with declared `vram_gb` 6.0, 16 for SigLIP with 2.0; text batch 16 and 64): everything fit (Qwen worker peak 5158 MB of 8151), so no overlay lowering was needed. Image size sent: the S1 thumbnails (long side 640), resized by the Qwen processor within `max_pixels` 1310720 (its own resize); the SigLIP preprocessing follows its profile entry (not re-read here). RSS: only the driver process was sampled (about 80 MiB in S2, 130 MiB in S3); the worker's RSS was not measured (`not_run`). Log: `runs/a4/vram_log.txt`; JSON per pass: `runs/a4/stage_*.json`.

## Smoke verdicts (sample of real outputs)

- SigLIP S2 shard: 144 vectors (1152), norms 0.9999 to 1.0001, finite; nearest neighbours of three sampled gold images (Banh Chung, Banh Bot Loc) are all in their own concept folder (cosine 0.78 to 0.86): `meets target`.
- Qwen S2 shard (first real `from_pretrained`): no missing or unexpected key, 144 vectors (2048), unit norm, finite; neighbours of two of three samples in their own folder (0.55 to 0.82), the Banh Bot Loc sample had two Bun Dau Mam Tom neighbours (also food, 0.64 and 0.57): `meets target` for load and numerics, `partial` for that one neighbourhood.
- Thumbnails were not opened as images in this run; the folder names of neighbours stand for the content check (limit of this smoke).

## Row gap, 936 against 932 (explained from the tables, `.tmp/T-020a/gap_932.py`)

Decode has 936 `ok` images but only 931 distinct `content_id` (five pairs of byte-identical files: one in `yem`, two in `Làm_gốm`, one in `Nhà_giàn_DK1_việt_nam_VnExpress`, and one pair across the two concept folders `Luc_quan_Mùa_hè` / `Luc_quan_xuan_he`). S2 embeds one row per content id per shard: 931 ids, one of which falls in two shards, gives 932 rows. All 936 images are covered (no `ok` id lacks an embedding), and the exported arms map all 936 images (experiment).

## Deviations and decisions (PM decision pending user review)

- `export.tag_separator` set to `~` in `runs/a4/a4.base.yaml` only: `,` is inside a gold keyword (S3 refused it) and `;` inside 8 gold inputs; `~` occurs in none of 48 folder names, 46 `.txt` and 1 `.csv` (scan `.tmp/T-020a/scan_sep.py`). The example profiles' default is unchanged.
- `compare` first refused the `qwen-cased` arm (its keyword text differs from the lowercased one by design). The check now compares keyword texts case-insensitively (code and test `test_a_cased_arm_scores_the_same_keywords_as_a_lowercased_one`); the unit definition is unchanged. The rule and the arms were fixed before any number was seen.
- The model folders for the Qwen and SSCD artifacts were copied into the worktree `models/` from the main checkout (hash-checked); a first S2 attempt tried a download (blocked by an SSL error, nothing fetched).

## Profile files (SHA-256 of each file; full values in `runs/a4/profile_sha256.txt`; the run-approval gate is unbound, T-TOOL-4)

base `a0418c68...3848` (changed by the separator line), siglip `d5ca2b24...1f5c0`, qwen-raw `f1344288...bbe`, qwen-instr `527e5a79...a9a60`, qwen-cased `2e82ec9d...ec6b` (the arm files only extend the base). Each pass started after the file hash was checked against this list.

## `not_run` and limits

fp16 for Qwen; batch size or VRAM tuning; worker RSS; a repeat with another bootstrap seed; a larger gold set (19 dev groups limit the dev interval, which is the reason no winner is declared); any use of these numbers as a threshold. The instruction sentence of `qwen-instr` is an adaptation to images (assumption, not a model-card text); it did not help here.

## Limitations (review of f09fc3c)

**Limitations (review F7, F8; no rerun, the verdict does not change).** (F7) The per-arm Wilson intervals are unclustered and descriptive: they treat the 664 dev and 476 test keyword units as independent although they come from 19 and 15 `split_group` groups, so they are too narrow; only the A - B difference uses the group bootstrap. (F8) `keyword@1` ranks an image's own sibling keywords of the same concept among the competitors: 294 of 664 dev units belong to concepts with 2 to 4 keywords against 24 of 476 test units, so dev has a lower ceiling than test (SigLIP 54.7 against 70.4). With the siblings excluded the reviewer's probe gives a dev difference of -13.6 [-32.2, 1.4]: the same verdict (no winner). The next bake-off should define the metric over distinct concepts or exclude the siblings in advance.

**Deviation from Step 0 (review F9): arm set.** Step 0 (question 4) planned lowercase on/off for SigLIP and raw / instruction for Qwen. The run used one SigLIP arm (`siglip`) and three Qwen arms (`qwen-raw`, `qwen-instr`, `qwen-cased`; the cased arm was added). The arm profiles were fixed at 08:18, before the first GPU job (09:44) and before any number existed. Choosing the best of three Qwen arms on dev favours Qwen on dev, so the deviation is conservative for the "no winner" outcome.
