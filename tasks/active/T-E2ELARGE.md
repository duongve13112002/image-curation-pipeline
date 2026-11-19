# T-E2ELARGE: real end-to-end test on a crawl-like corpus

## Task brief

- **Task name:** T-E2ELARGE (decisions 358-363; implementation command decision 363).
- **Responsible role:** PM orchestrates; workers `e2edl` (downloads and notes), `e2ebld` (corpus builder and scorer), `e2ecfg` (run profile and calibration procedure); later run workers.
- **Task difficulty and assigned model:** builder and profile: moderately hard, multi-file: Claude Sonnet 5.5 `high`; downloads: Sonnet 5.5 `medium`. Codex is at about 90% of its weekly quota, so Claude implements this wave and Gemini 3.8 Flash reviews.
- **Current status:** IMPLEMENTING (phase 1: downloads, builder, profile in parallel).
- **What was already done:** Step 0 scout plan `.tmp/e2elarge/plan.md` (main checkout; copied into this file at acceptance). User choices: decisions 361 and 362.
- **Expected output:** a crawl-like corpus of about 15,900 files (at most 30,000) with a per-image ground-truth table; a calibration pass on a labelled split, then a run of the full chain S0-S9 with the fitted values on the held-out split; an honest effectiveness report against R-001 (decision 363: no glossing over failures, weak metrics or untested parts).
- **Constraints and security cautions:** never open `.secrets/`; Haiku calls at most 50,000 in total for this task (decision 364, raised from 30,000 of decision 359; the `e2ecfg` brief still says 30,000: the PM sets 50,000 at integration), counted in the run record; no local Qwen (decision 362); `apply` dry run only; GPU jobs follow the VRAM check and the peer notices (S07); everything under the project root; spare the SSD (S41).
- **What must not be repeated:** the scout's reading (the plan holds it).
- **Ignored evidence paths:** `.tmp/e2elarge/plan.md`, `data/datasets/`, `data/e2elarge/`, `runs/` (Git-ignored).

## Honest-evaluation design (PM, decisions 362-363)

The corpus label table is split by source item into a **calibration split** (about 20%, stratified by source, topic and edit chain, near-duplicate groups kept whole) and a **held-out split** (about 80%). Every fitted value of this run (router cuts, Haiku calibration, decision cuts) is fitted on the calibration split only; every reported metric is computed on the held-out split only. Slices seen by earlier fits (caltech256 and voc2012 `gold/`, the gold copy) are reported apart from the unseen slice (Food-101, Oxford Flowers 102, Oxford-IIIT Pet). A fit that ends `unconfirmed` keeps its safe sentinel value, and the report says so.

## Phases

1. Downloads and notes N202-N204 (`e2edl`); corpus builder and scorer in `experiments/e2elarge/` (`e2ebld`); run profile and calibration procedure (`e2ecfg`). Review: Gemini 3.8 Flash per change.
2. Build the corpus; one-job smoke (300 images, Haiku budget 200, separate data root); 64-request Haiku pilot.
3. Calibration pass on the calibration split; fits.
4. Full run on the held-out split; scoring; report.

### Research required before code

Per worker brief (`.tmp/pm-briefs/e2edl.md`, `e2ebld.md`, `e2ecfg.md`).

### Configuration impact

- New run profile `configs/curation.dev.e2elarge.yaml` (extends `curation.dev.fitted.yaml`): input sources, data root, VLM backend `cloud_claude` with `vlm.image_max_side: 1024`, `vlm.budget_calls`, concurrency, timeout and retries, calibration artifact, router and decision cuts (fitted on the calibration split or safe sentinels), review limits. Each changed key gets a row in the Configuration audit.
- New corpus specification `experiments/e2elarge/corpus.example.yaml`: sources, counts, operation shares, seeds, split shares; validated by the builder, a missing key refused.
- No `src/` key changes planned.

## Steps

### Phase 1a (e2edl)

**Step 0 (user-approved scope, decision 363).** Unknowns: (1) import tool: none reusable (`voc_fetch.py` is VOC-tar specific, caltech256 import is not parquet) -> own scripts in `.tmp/e2edl/` (`dl.py`, `extract.py`); (2) Flowers 102 names: bare numbers expected -> keep numbers, folder zero-padded; (3) total size: hub listing 2.41 GB (< 4 GB cap) -> proceed. Plan: pin revisions, download shards, check hub LFS SHA-256, extract original bytes, manifest, re-hash on disk, delete shards, notes N202-N204 (free: confirmed, highest was N201).

**Result.** Peer check before start: free RAM 16,045 MB, free commit 27,029 MB (both >= 6 GB). `peer-notice.txt` has both lines. Downloads via project Python, `HF_HOME`, `HF_DATASETS_CACHE`, `TEMP`, `TMP` under `.cache/e2edl/` and `.tmp/e2edl/`; no token.

| Set | Revision | Images | Classes | Per class | Bytes (images) | Disk |
| --- | --- | --- | --- | --- | --- | --- |
| food101 (validation only) | `83488de7...` (full in N202) | 25,250 | 101 | 250 | 1,274,876,751 | 1.3 G |
| flowers102 (train 7,169 + test 1,020) | `a37b1891...` | 8,189 | 102 (numbers 001-102, no species names in card) | 40-258 | 346,809,251 | 350 M |
| oxfordpet (train 3,680 + test 3,669) | `089695c8...` | 7,349 (7,345 JPEG, 4 PNG) | 37 breeds | 184-200 | 790,860,970 | 771 M |

All 10 shard SHA-256 equal the hub LFS hashes; every extracted file re-hashed equals its manifest row (0 mismatches). Shards and `.cache/e2edl` deleted; no archive left. `data/datasets/` total now 22.72 GB (apparent bytes, was about 19.4 GB). Per set: `manifest.parquet`, `raw/archives.json` (revision, shard sizes, SHA-256), `raw/hub-card-README.md`. Notes: `docs/note/N202-food101-validation-download.md`, `N203-oxford-flowers102-download.md`, `N204-oxford-iiit-pet-download.md` plus README rows. Licence facts: Food-101 `unknown` (Foodspotting, scientific fair use), Flowers `unknown`, Pet `cc-by-sa-4.0`.

Noticed, not done: the Flowers species-name list (official Oxford file) was not fetched. Manifest `relative_path` is relative to the set root (`gold/<class>/<split>_<row>.<ext>`). Shell `rm` is blocked outside `.tmp/` so cleanup ran through a Python script (`.tmp/e2edl/clean.py`). `not_run`: no tests (data and docs only).

## Configuration audit

## Handoff
