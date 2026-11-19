# Flag-cut fit, candidates 1-3 (T-AESFLAG)

**Dev-machine experiment, nothing adopted (decision 301).** CPU, 2026-11-19. Rule (decision 344): fit the cut on the tune split for target recall 0.90 of human-low rows (`human <= 4.12`, 211 of 1,000 tune rows) with `max_flag_rate` 0.60; refuse if the cut flags more.

| Cand | Status | Refused cut | Tune flags at that cut | Tune recall | Tune flag rate | Test Spearman* | Test recall | Precision | Test flag rate | Gap | Wilson |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 (SigLIP 2 head, refit) | refused | 5.8633 | 749 / 1000 | 0.90 (target) | 0.749 | 0.4752 | not run | not run | not run | n/a | n/a |
| 2 (LAION CLIP head) | refused | 5.7370 | 802 / 1000 | 0.90 (target) | 0.802 | 0.3703 | not run | not run | not run | n/a | n/a |
| 3 (v2.5 head) | refused | 6.2813 | 792 / 1000 | 0.90 (target) | 0.792 | 0.3291 | not run | not run | not run | n/a | n/a |

No `fit-flag` report was written (refusal), so `evaluate` could not run (it requires the report); no test recall, precision, flag rate, gap or Wilson interval exists. *Spearman is not an `evaluate` output: it was computed read-only with `scipy.stats.spearmanr` from each `scores-flag.parquet` (14,079 rows, all scored).

Reading: at a 0.90 tune recall the cut must flag 75-80% of images, above the 0.60 cap, so none of the three scorers separates human-low rows well enough for a flag at this target. The cap and target are unchanged (PM call); sensitivity targets 0.80/0.95 were not reported because the refusal aborts before them.

**cand1 refit head:** `runs/t-aesthetic/state/flag-cand1/head-flag.parquet`, SHA-256 `05247035e922a17236c3a6f8de52b722810a024aa3faf46e5063864773363bee`. Test Spearman 0.4752 against the earlier 0.4736: difference +0.0016 (the new value equals the `evidence/aesthetic/cand1-e100.json` overall Spearman 0.47523 to four decimals). Not explained further: the two figures were not compared at the same code path, and no repeat-run noise estimate exists.

## Bindings

Profiles `runs/t-aesthetic/profiles/flag-candN.json` (SHA-256): cand1 `875b10099fd24f99b8ff50f26fb31866c38770edac9ca1ec362ce8e6bc22f10f`, cand2 `902d1afee4618894caf8805dbca915c3776532819118ca23122fc4c63a724e51`, cand3 `932cdd11502191f1b069dd84d07e12af5d4976549bf73f82a085146aced3412c`.
Embedding tables: cand1 `9786430ccaeb775ff7ee73246f5c7f0d6db97a27162700cb39128b17ff585e6d`, cand2 `564812657a04bd197aab61eae6e925b8396154b7372aabb5adb2034d6aa2ecc0`, cand3 `085d40298a74400c46b729b28e523ee95b15927bc07310eaa2895cbab8a358eb`. `dataset.parquet` `1da6faab244f70ec2d3dbd22559669dbc8e70561cdffdc0dacfc65d23c7b2cce`.
Score tables (tune / test): cand1 `2726c4b9...afc4a` / `3a5a92ad...c1dd3cf9`; cand2 `7d06619c...724516` / `a828d7b5...9a02ede`; cand3 `c069fcf5...780ba8` / `5234bc4f...e3eeac` (full digests in `runs/t-aesthetic/state/flag-stageB-log.jsonl`).

## Sensitivity (read-only)

Read-out outside `fit-flag`/`evaluate`, not adopted (decision 301), 2026-11-19. Cuts come from `fit_flag_cut` (same rule: smallest cut reaching the recall rank on tune, flagged means predicted <= cut, human-low means human <= 4.12) called with `max_flag_rate` 1 so it never refuses; the 0.60 cap is only marked in the last column. Test figures apply the tune cut to the test score table (14,079 rows). Smoke: cand2 at 0.90 reproduces the refused cut 5.737001419067383 and 802/1000 flags. Tune recall exceeds the target at some rows because of ties and rank rounding.

| Cand | Target | Cut | Tune recall | Tune flag rate | Tune precision | Test recall | Test flag rate | Test precision | Within 0.60 cap |
|---|---|---|---|---|---|---|---|---|---|
| 1 | 0.80 | 5.4342 | 0.801 | 0.527 | 0.321 | 0.811 | 0.538 | 0.316 | yes |
| 1 | 0.85 | 5.6725 | 0.853 | 0.663 | 0.271 | 0.902 | 0.662 | 0.285 | no |
| 1 | 0.90 | 5.8633 | 0.900 | 0.749 | 0.254 | 0.945 | 0.747 | 0.265 | no |
| 1 | 0.95 | 6.0596 | 0.953 | 0.837 | 0.240 | 0.970 | 0.823 | 0.247 | no |
| 2 | 0.80 | 5.5366 | 0.801 | 0.666 | 0.254 | 0.851 | 0.652 | 0.273 | no |
| 2 | 0.85 | 5.6066 | 0.853 | 0.720 | 0.250 | 0.888 | 0.705 | 0.264 | no |
| 2 | 0.90 | 5.7370 | 0.900 | 0.802 | 0.237 | 0.937 | 0.791 | 0.248 | no |
| 2 | 0.95 | 5.8497 | 0.953 | 0.868 | 0.232 | 0.967 | 0.856 | 0.237 | no |
| 3 | 0.80 | 5.9688 | 0.806 | 0.668 | 0.254 | 0.838 | 0.677 | 0.259 | no |
| 3 | 0.85 | 6.1875 | 0.863 | 0.754 | 0.241 | 0.895 | 0.759 | 0.247 | no |
| 3 | 0.90 | 6.2813 | 0.900 | 0.792 | 0.240 | 0.911 | 0.791 | 0.241 | no |
| 3 | 0.95 | 6.5938 | 0.962 | 0.868 | 0.234 | 0.958 | 0.878 | 0.228 | no |

Base rate of human-low rows is about 0.21 (tune 211/1000), so precision 0.23-0.32 is only about 1.1-1.5x chance.
