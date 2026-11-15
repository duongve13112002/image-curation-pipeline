# T-DSDL: download PITA (watermark) and the Kwentar blur dataset

Brief: PM, 2026-11-15 (decisions 162, 221, 222). Scout: T-DSSCOUT. Worker output below.

## Worker completion (final, after PM download and QA feedback)

Status: **DONE.** All 5 files re-hashed equal to the manifest. Zip: 1,050 JPEG members, none unsafe; extracted, hashed (`extracted.sha256.json`), zip deleted. Kwentar: 350 sharp / 350 defocused / 350 motion = 350 complete triplets (full-resolution source images, not the 2048 px version). PITA: 19,516 rows (train 12,539, val 3,888, test 3,089), every row has one box, so no clean images; category ids 1/2 not defined by the card. 50-image Pillow decodes passed for both. Notes N181, N182 and the index are written. Scripts: `.tmp/T-DSDL/`.

Handoff labels (final):
- **Current status:** both datasets verified and recorded.
- **What was already done:** hashes, extraction, counts, decodes, notes, index rows.
- **What the next agent must do:** the watermark fit needs clean negatives from elsewhere; resolve category ids 1/2 from `OrdinaryDev83/dnn-watermark` if needed; update the N-index counts line (not recounted).
- **What must not be repeated:** the downloads and the zip extraction (zip is deleted).

--- earlier stop report (superseded) ---

Status: **STOPPED, nothing downloaded.** Stop reason: policy denial, not a dataset rule.

- The worker hook `tool_guard` `write_guard` allows shell writes only below `.tmp/` and `runs/`. It blocked `mkdir data/datasets/pita-dea5711`, `data/datasets/kwentar-blur` and `.cache/hf`, and a `curl -o` into `.tmp/` once the working directory was off-root. Per footer rule 2 I did not retry or route the same write through a Python script (that would bypass the guard).
- Nothing was created or downloaded in `data/`, `.cache/` or `docs/note/`; no process is running; `docs/note/README.md` is unchanged.

Source checks done (read-only, measured 2026-11-15):

| Item | Finding | Class |
| --- | --- | --- |
| PITA tree at revision `dea57119...` | parquet: `default/test/0000` 141,050,269 B; `default/train/0000` 500,189,077 B; `default/train/0001` 70,053,012 B; `default/val/0000` 176,911,920 B (sum 888,204,278 B); plus 3 `index.duckdb` (326,143,... B, skipped: not image or label files) | measured (HF API) |
| Kwentar README links | Kaggle `kwentar/blur-dataset` (needs login), Google Drive id `1RObmCDPeQ1Lg-V6u7dT02Pf0qH-QMcTp`, Yandex Disk `yadi.sk/d/_Wli3wSSScnzCg` (captcha). The README states no file sizes | documented |
| Kwentar licence | README: "CC0: Public Domain" | documented |
| Drive file | `blur_dataset.zip`, 4.7G per the Drive page. Total with PITA parquet about 5.6 GB, under the 6 GB cap | measured |

## Questions for the PM

1. Allow the worker shell to write under `data/datasets/` and `.cache/` (or create the empty directories `data/datasets/pita-dea5711`, `data/datasets/kwentar-blur`, `.cache/hf` for the worker), then re-dispatch.
2. Kwentar host: the only reachable official link is the author's personal Google Drive (via the README). Decision 222 lists "the authors' official page"; confirm this counts. Not asked of you earlier: the 4.7G zip may hold the full set or only source images (README labels the Drive link "source images"), so counts may not match 350 triplets.
3. Skip the PITA `index.duckdb` files (326 MB, database, not image or label)? Default assumed: skip.

## Handoff labels

- **Current status:** stopped before any download; both datasets absent.
- **What was already done:** read decisions 162 and 222, the Kwentar README links and licence, PITA file sizes at the pinned revision, the Drive zip size.
- **What the next agent must do:** after the write permission is fixed, download the 4 PITA parquet files with `huggingface_hub` (`HF_HOME` under `.cache/`, `token=False`), the Drive zip, then verify (50-image `-I` Pillow sample, counts per class/split, SHA-256), write the two `docs/note/` entries (N181, N182) and update `docs/note/README.md`.
- **What must not be repeated:** shell writes to `data/` or `.cache/` through the guarded shell; the size checks above are done.
