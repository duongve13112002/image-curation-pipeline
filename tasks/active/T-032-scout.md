# T-032 condition scout (read only), 2026-11-22

Decision 413: T-032 (per-folder classifiers on frozen embeddings) is built only if a measurement shows off-topic images are still missed. Scout: Claude Haiku 5.5, read only. PM check: the decide5 counts were recomputed independently by the PM with `.tmp/pm-scripts/check_t032.py` (same key, same fold, same rule) and match exactly: 436 off-topic, 63 removed, 328 uncertain, 31 retagged, 14 missed, 0 unmatched.

## Result

Population: held-out key rows (`data/e2elarge/label_table.parquet`, `split` = `held_out`, 10,045 rows) with `off_topic` true, minus the 1 row whose key says the folder keyword is present: 436 construction negatives (the rule of `experiments/e2elarge/score.py`, `construction_negative`, `key_says_folder_present`).

| Class of the 436 off-topic rows (held-out) | decide2 | decide5 (current) |
|---|---|---|
| Removed (`remove` true; reason `REVIEW_REJECT`) | 75 (17.2%) | 63 (14.4%) |
| Kept, flagged `uncertain` (`UNCERTAIN_CONCEPT`) | 316 (72.5%) | 328 (75.2%) |
| Kept without the folder tag, no flag (retagged) | 31 (7.1%) | 31 (7.1%) |
| **Caught in total** | **422 (96.8%)** | **422 (96.8%)** |
| **Missed: kept with the folder tag, not flagged** | **14 (3.2%)** | **14 (3.2%)** |

- 95% Wilson interval for 14 of 436: 1.9% to 5.3% (scout's computation, not rechecked).
- The 14 missed rows: `web-folders` 9, `gold-copy` 5; 8 carry `KEYWORD_SUBSET`, 6 no reason. About 0.14% of the 10,045 held-out rows.
- Manifests: `data/e2elarge-run/exports/e2e-held2-decide2/` and `.../e2e-held2-decide5/`, four sources each (`relative_path`, `remove`, `tags`, `uncertain`, `reasons`); joined on `relative_path`, then (`source_name`, `relative_path_in_source`); NFC + casefold + NFC fold.
- T-031 changed nothing for this number (its commits `f85b751`, `6489fd2` touch only `experiments/e2elarge/` and its task file; decision 378 dropped the shadow mode).

## Condition and PM decision

Condition (decision 413, "off-topic images are still missed"): **NOT MET**. 3.2% of off-topic images are kept unflagged with the folder tag; the rest are removed, retagged or flagged.

PM decision pending user review: T-032 is not built. Caveats recorded for the user: (1) three quarters of the off-topic images are caught only as an `uncertain` flag (kept, R-001), so a per-folder classifier could still cut review load as a second signal; that is a different goal from decision 413's condition; (2) the key's off-topic rows are construction negatives on a synthetic corpus, 436 rows; a real crawl may differ. Noticed, not done: `label_table.parquet` was not cross-checked against the per-shard `labels_gt.parquet` files.
