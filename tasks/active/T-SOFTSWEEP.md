# T-SOFTSWEEP: soft fits at a prevalence sweep (decision 224)

Brief: `.tmp/pm-state/briefs/T-SOFTSWEEP.md`. Kind: run, merged code `c7e5be9`, no source change. R-IDs: R-003, R-004, R-007, R-031, R-040.
Decision 224 (verbatim): "Soft-fit prevalence (blur, compression): fit at a sweep of assumed prevalences and report precision per level in the evidence; adopt no threshold until a measured crawl sample exists".

## Task brief

- **Task name:** T-SOFTSWEEP. **Role:** run worker (dev). **Status:** Step 0 written; waiting for PM approval; no GPU, model, network or Git write done.
- **Constraints:** never touch `dataset/` or `.secrets/`; `data/datasets/` read only; nothing adopted (the tracked overlay `configs/curation.dev.fitted.yaml` and `evidence/fit/` stay unchanged); GPU job only after the user approves it.
- **Ignored evidence paths:** `data/` (Git-ignored), `runs/` (Git-ignored); the sweep evidence goes to `runs/softsweep/` (see section 3).

## Step 0

### Research evidence (read in the tree; nothing external)

| Question | Source | Finding | Class |
|---|---|---|---|
| What defect positives exist | `tasks/active/T-SYNTH.md`, `docs/stages/G-ground-truth.md` (labels_defect section), `configs/curation.example.yaml:694-760` | `defect_positives` = `images_fraction` of `gold_exact` images: one untouched negative + one copy per `defects` entry (example: 3 blur, 1 reencode, 2 watermark = 6 copies); labels in `labels_defect`, never `labels_gt` | source-verified |
| Kwentar | N182 | 350 triplets, 1,050 JPG/MPO, 3,264 to 6,000 px widest side; class = folder, suffix `_S/_F/_M`; no severity | measured |
| PITA | N181 | 19,516 rows (train 12,539, val 3,888, test 3,089), 512x512 JPEG, all watermarked, **no clean images**, `category_id` 1/2 unmapped | measured |
| What the soft fits read | `src/curation/fit/soft_inputs.py:205` | only S0 `files`, S1 `features`, S2 `scores`: **no S3 or S4 is needed** (the `--help` text "S0 to S4" covers the other fits) | source-verified |
| Prevalence use | `fit/soft_sources.py:92` `class_weights` (positives `pi/P`, negatives `(1-pi)/N`), `:204-209`, `:343-348` (sentinel: `not_run`), `:573` (watermark) | the fit needs a numeric `assumed_prevalence` per defect; a sentinel decisive source writes nothing | source-verified |
| Where a fit writes | `fit/__main__.py --help`: `--overlay` required; evidence to `fit.evidence_root/<run_id>/`, tables to `fit.report_root/<run_id>/`; both profile and overlay need `purpose: smoke` | a **scratch overlay and scratch roots per level** isolate everything; nothing is adopted unless a path points at the tracked overlay | documented (help) + source-verified; override of the roots by a profile `extends` layer is an assumption checked in the smoke |
| Earlier GPU runs | `runs/demo-1/report.md` (S2 on 1,124 images: smoke 2,972 MiB sampled, rest 2,670 MiB, 0 MiB before and after, 608 s S2 total; S0/S1 56 s); `tasks/active/T-020d-a4-public-dataset.md:77` (S2 SigLIP steady 18.9 img/s on 20,200 images); `runs/t-e2e-smoke-2026-11-15/c1.vram.txt` (peak 2,682 MiB); RTX 5070 Laptop 8,151 MiB, 0 MiB used now (read-only `nvidia-smi` query) | see section 2 | measured (earlier runs) |
| Gold size | one `labels_gt.parquet` of `data/t022a-silver` has 1,374 rows | gold ~1,374 images (**assumption**: rows = images of `gold_exact`; the build prints the true count) | assumption |

### 1. Unknowns and failure modes
1. The numeric `assumed_prevalence` must pass the profile validator while `fit_from_pilot` is the example value: a scratch profile layer with a number is allowed (a number in (0, 1)); verified at the smoke, not assumed.
2. Does the scratch `fit.evidence_root` / `report_root` override work through `extends`, and is any tracked path touched? Check `git status` clean for `evidence/` and `configs/` after each level.
3. Domain shift: PITA (COCO 512 px) and Kwentar (phone 6,000 px) against gold; a head can separate by domain, so precision on the benchmarks is optimistic.
4. PITA has no clean negatives; Kwentar sharp images stand in (`clean_fields: [watermark]`) and are a different domain (see section 5).
5. Synthetic positives are uniform (one font, Gaussian or linear blur); the F3 caveat is in the evidence by construction.
6. GPU busy by another session: wait, never CPU fallback.
7. Kwentar full-resolution decode (12 to 24 MP) makes S0/S1 slower than on gold.
8. A fit at a level can end `not_run` (too few test positives); that is a result and is reported with counts.

### 2. Questions (ranked; each with my proposal; user away: I take the proposal and log it)
1. **Prevalence grid.** Proposal: `{0.01, 0.03, 0.10, 0.30}` per defect (blur, compression, watermark), the same value for all defects in one level, 4 levels. Reason: spans two orders of magnitude around plausible crawl rates; each level is one fit (CPU, seconds, no GPU). Cost of a finer grid is zero GPU, so the PM may ask for more levels. These are sweep points, not measured prevalences; nothing from them is a recommendation.
2. **Decisive source per defect** during the sweep. Proposal: as in the example (blur: benchmark Kwentar; compression: synthetic; watermark: synthetic); the other sources are cross-checks in every level. A second sweep with blur decisive = synthetic is a separate row in the same report (CPU only), so both are visible.
3. **PITA sample.** Proposal below (section 1 of Step 0 answers).
4. **`images_fraction`.** Proposal: 0.5 in the scratch profile (the example's 0.2 gives only about 140 test compression positives, an interval too wide to read precision per level).
5. **Where evidence goes.** Proposal: `runs/softsweep/<level>/` (Git-ignored) plus one committed summary `evidence/softsweep/report.md` written by the PM or me after review; no tracked overlay change.

### 3. Plan

**Answer 1, images (counts per source).** Total about 7,860 images to S0 to S2.

| Source | Images | How |
|---|---|---|
| `defect_positives` (synthetic) | 687 negatives + 4,122 copies = **4,809** (gold ~1,374 x 0.5 x (1 + 6 defects); with the example's 0.2: 275 + 1,650 = 1,925) | `ground_truth build` of the scratch profile; copies are PNG at gold size; copies inherit the source's split side |
| Kwentar (benchmark) | **1,050** (350 `_S` negatives, 700 `_F`/`_M` positives); all of them, not sampled: no cost saving worth losing the triplet pairing | `benchmark-import` reads in place, SHA-256 verified |
| PITA (benchmark) | **2,000** of 19,516, subsampled | `ground_truth.benchmarks.pita.max_images: 2000`, `seed: 11` (profile seed), sample split by `image_id`, `dev_fraction` 0.5 (about 1,000 per side) |

PITA is subsampled because it has positives only and is a cross-check, never decisive: its only output is the recall of the decisive cut on the test split; at n = 1,000 the Wilson interval half-width at recall 0.9 is about 1.9 points, so 19,516 rows would add GPU time (about 22 to 90 min at the rates below) for no decision. The sample is seeded, written as files under `data_root/.../benchmarks/bench-pita/`, never under `data/datasets/`.

**Answer 2, GPU job.** Order, one job at a time:
1. CPU, no approval needed once the plan is read: `ground_truth build` (scratch profile), `benchmark-import` (Kwentar, PITA), S0/S1 decode on the CPU pool (rate in demo-1: 1,124 images in 56 s, about 20 img/s, so about 7 min for 7,860; Kwentar's large files push it to an estimated 10 to 15 min).
2. **Smoke first (GPU job 1):** S2 on one shard (the profile's shard size) of mixed sources; read the shard's `gpu_meta.json`, row count, no missing key (`iqa`, `watermark_p`, `nsfw_level`), VRAM peak and the 0 MiB return.
3. **GPU job 2:** S2 on the rest, one worker (the profile's device setting, auto-discovery), models: the main embedding SigLIP 2 and SSCD (always on, T-008b U-c), the IQA head (`topiq-nr`), the watermark head (`watermark-siglip2`), the NSFW head and NudeNet as the profile lists them (kept on only if the fits need them: blur, compression, watermark need `iqa` and `watermark_p`; I propose disabling `nsfw_level`/`nudenet` in the scratch profile to shorten the job; a profile value, no code change).
4. No S3, S4 or VLM; no server is started; no paid or network call.

VRAM peak: estimate **about 3.0 GB** (2,972 MiB sampled at the demo-1 smoke, 2,682 MiB in the e2e smoke; gpu_meta 2,816), against 8,151 MiB total; the run is aborted if the sampled peak passes 5,000 MiB. Duration: **estimate 7 to 70 min** for 7,860 images: lower bound from 18.9 img/s (A4, SigLIP only, T-020d), upper bound from demo-1 (about 1.85 img/s: 1,124 images in 608 s, all heads). The demo-1 smoke fixes the real rate for this profile; I report it before the rest job and ask nothing more unless the estimate exceeds 90 min.

Gates: `run_approval_gate.py check` (record the approved profile first; I quote its output verbatim, expecting `REFUSED` for an unapproved difference such as the scratch prevalence keys until the user approves them with `approve`); `gpu_preflight` and a VRAM check before and after each job: `nvidia-smi --query-gpu=memory.used,memory.total --format=csv` plus `--query-compute-apps` (baseline 0 of 8,151 MiB now), saved under `runs/softsweep/`; after the job VRAM must return to the baseline and my PIDs are stopped by recorded PID only. **The PM sends the GPU peer notices; I do not.**

**Answer 3, sweep without a code change.** `python -m curation.fit` already accepts `--profile`, `--overlay`, `--run-id`, `--scenario <defect scenario id>` and `--benchmark-source <id>`. For each level L in the grid: a scratch profile `.tmp/softsweep/profile.L.yaml` that `extends` the score-run profile and sets only `fit.label_sources.assumed_prevalence.{blur,compression,watermark}: L`, `fit.evidence_root: runs/softsweep/L/evidence`, `fit.report_root: runs/softsweep/L/tables`; a scratch overlay `.tmp/softsweep/overlay.L.yaml` (`purpose: smoke`). Four runs of `python -m curation.fit` (CPU, seconds each) read the same S0 to S2 tables. The tracked overlay `configs/curation.dev.fitted.yaml` and `evidence/fit/` are never named, so **nothing is adopted**; I verify with `git status` (read only) after the runs. **The fit cannot run at a level without writing a value**: at a numeric prevalence the decisive source writes a value into the overlay it is given; that is why the overlay is a scratch file and its values are labelled "sweep point, not adopted". If the `extends` override of the roots is refused, I report it and stop (no source edit). The `fit_from_pilot` sentinel stays in every tracked file.

**Answer 4, report** (`runs/softsweep/report.md`, one table per defect, one row per level x source; Wilson interval from `fit.intervals`):

| Defect | Level (assumed prevalence) | Decisive source | Threshold (sweep point) | Precision on `test_split` (raw; re-weighted) with 95% interval | Recall | Counts (test positives / negatives / flagged) | Cross-checks (other sources at the same cut) |

plus per strength (recall at the cut, T-SYNTH deviation c), the `not_run` rows with reasons, the F3 and "synthetic positives may not match the crawl" caveats, and one line: no threshold adopted (decision 224). Blur: Kwentar decisive row and the synthetic cross-check; compression: synthetic decisive row (no other source has compression positives); watermark: see below. The decisive source per row is named in the last-but-one column.

**Answer 5, watermark.** Yes, it needs a prevalence: `fit_watermark` re-weights its top-down bands with `assumed_prevalence.watermark` (`soft_sources.py:573`, sentinel = `not_run`), and the three bands (`slight_min`, `medium_min`, `obvious_min`) move with it, so the sweep includes watermark at the same grid. PITA has no clean negatives, so a PITA-only fit has no false-positive rate: PITA yields recall of the synthetic-decisive cut on watermarked images only (a cross-check). Negatives for the cross-check are the Kwentar sharp images (`clean_fields: [watermark]`) and the synthetic untouched originals; both differ in domain from PITA (phone 6,000 px photos against COCO 512 px), so a head can separate by domain and the PITA numbers are optimistic. I state that in the report and never make PITA decisive.

### 4. Configuration impact
No source or tracked profile change. Scratch profile values only: `fit.label_sources.assumed_prevalence.*` (levels), `fit.evidence_root`, `fit.report_root`, `ground_truth.scenarios.defect_positives.images_fraction` (0.5), `ground_truth.benchmarks.pita.max_images` (2,000) and `seed` (11), optionally `models.*` enable flags for `nsfw_level` and `nudenet`; device, workers and VRAM budget from the profile. Every one is an existing validated key (T-SYNTH audit table); the run uses no hardcoded value. Scratch paths stay under the project root; `data/datasets/` read only.

### 5. Finish line (done check)
(1) Smoke job done, evidence read, VRAM back to 0 MiB. (2) S2 rest done for about 7,860 images. (3) Four fit runs (one per level) wrote evidence to scratch roots, `git status` shows no tracked change. (4) `runs/softsweep/report.md` has the table of answer 4 with every `not_run` explained. (5) nvidia-smi before/after saved, no process of mine alive, scratch under `.tmp/softsweep/` removed except small cited reports.

Gates: user approval of the GPU job; `run_approval_gate.py check` quoted.

`not_run` at Step 0: everything past the plan (no GPU, model, network, paid call, Git write).

## Progress
- RUN (decision 225). Gate: `run_approval_gate.py check --run t-softsweep --profile runs/softsweep/build.yaml` printed `REFUSED: no approval manifest t-softsweep.json: record it after the user approved the profile` (the tool takes profiles under `configs/` only); continued under decision 225. `gpu_preflight` does not exist in this tree (`scripts/gpu_preflight.py` absent): the driver `runs/softsweep/drive.py` refuses on any compute process and logs `nvidia-smi` before/after into `runs/softsweep/vram_log.txt`, aborting at 5,000 MiB.
- Correction to Step 0: gold is **936 images** (1,374 rows = 936 images + 438 side files), so synthetic is 468 sources x (1 + 6) = **3,276 images**; Kwentar 1,050; PITA 2,000; total 6,326. Profiles `runs/softsweep/{build,run}.yaml`; `gt_build.log` (build 4m32s, scenario `sc-2424268605761c3b`, 4,212 `labels_defect` rows), `bench_import.log` (Kwentar 1,400 rows = 1,050 blur + 350 clean-watermark; PITA 2,000, 14 s). S0/S1 decode on CPU: 6,326 ok, 77 s.
- Step 0 progress (earlier): one read-only `nvidia-smi` query (0 of 8,151 MiB) and one read-only row count of `data/t022a-silver` done. Next: PM approval, then the CPU build and smoke.

## Worker completion (T-SOFTSWEEP run, decisions 224, 225; R-003, R-004, R-007, R-031, R-040)

**Last GPU job ended 2026-11-15 14:48:44 (+07:00); VRAM back at the baseline 0 of 8,151 MiB with no compute process (checked 14:48:44 and again 14:52:12; `runs/softsweep/vram_log.txt`).** No process of mine is alive.

**Work completed.** Finish line met: smoke done, S2 on all 6,326 images, 16 fit runs on scratch roots, `runs/softsweep/report.md`, nothing adopted (`git status` shows no tracked change; no source edit).
- Images: synthetic 3,276 (468 of the 936 gold images x (1 + 6 copies); the Step 0 figure 4,809 assumed 1,374 gold images, which includes 438 side files), Kwentar 1,050, PITA 2,000 (seed 11, of 19,516).
- Gates: `run_approval_gate.py check` -> `REFUSED: no approval manifest t-softsweep.json: record it after the user approved the profile` (continued under decision 225). `gpu_preflight` does not exist in this tree; the driver `runs/softsweep/drive.py` refuses on any compute process and logs `nvidia-smi`.
- GPU jobs (one at a time): smoke 200 ok in 59 s, sampled peak 2,482 MiB (worker 2,328); rest attempt 1 **aborted by the 5,000 MiB guard** at a sampled 5,004 MiB (first benchmark shard; worker PID 24784 killed by the driver; 17 synthetic shards kept); rest attempt 2 with batch size 8 (`run2.yaml`, stage hash unchanged): 3,050 ok in 211 s, sampled peak 4,572 MiB. Before and after every job: 0 MiB, no compute apps.
- Sweep: prevalences {0.01, 0.03, 0.10, 0.30} x blur decisive {benchmark, synthetic} x precision target {0.99 (dev), 0.95} = 16 runs (the 0.95 family is my addition so compression and watermark show whether any target fits).

**Result and evidence.** `runs/softsweep/report.md` (tables per defect and level), `sweep_summary.json`, `diagnostic_auc.json`, per run `out/<name>/evidence/sweep-<name>/{fit_result.json,fit_evidence.md}`, logs `*.log`, scripts `runs/softsweep/scripts/`.
- **Blur:** benchmark (Kwentar) decisive: fitted at every level, share 0.857 x prevalence (recall 0.854), test precision 299/299, Wilson [0.987, 1.0]; at prevalence 0.3 and target 0.95: share 0.287, 327/328. Cross-check of that share on the synthetic set: re-weighted precision only 0.46 to 0.56 (raw 0.72 to 0.99); at prevalence 0.10 only 3 of 235 motion-blur copies flagged. Synthetic decisive: fitted only at prevalence 0.01 (share 0.0021, 42/42) and 0.30 at target 0.95 (share 0.104, 161/162); `unconfirmed` (no value) in the other rows. The two sources differ 2.8 to 4.1 times in share.
- **Compression and watermark: `not_run` at all 4 prevalences and both targets** (no share or cut reaches the re-weighted precision on dev). Rank AUC: `bytes_per_pixel` 0.94 for compression; `watermark_p` 0.70 (slight), 0.76 (obvious) on synthetic, 0.63 on PITA; Kwentar sharp and synthetic untouched negatives already differ in `watermark_p` (AUC 0.56).

**Important changes and reasons.** (a) Fit profiles copy five values (`min_items_per_class` 30, `min_folders_per_class` 8, `vlm_precision_min` 0.99, `ece_max` 0.05, `precision_min` 0.99) from the hand-written header of `configs/curation.dev.fitted.yaml` because the fit mode refuses sentinels it reads; they only let the profile load. (b) Batch size 8 for the benchmark shards after the guard abort (synthetic shards were scored at 16). (c) The guard was not raised.

**Problems, risks and remaining work.** F3 and domain shift stand (the benchmark share does not transfer to the synthetic set); the blur share is a share of a run's own scores, so it carries only at the assumed prevalence; mixed S2 batch sizes (no effect measured, `not_run`); `gpu_preflight` absent; the approval-gate tool accepts only profiles under `configs/`. `data/softsweep/` (2.8 GB, Git-ignored) stays for reruns; the PM decides its removal. Nothing is adopted; the sentinel stays.

**Configuration audit.** No source or tracked-profile change, so no new row. Every sweep value is an existing validated key set only in scratch profiles under `runs/softsweep/` (`images_fraction`, `assumed_prevalence.*`, `precision_min.*`, `fit.report_root/evidence_root`, `gpu_pass.heads.*.enabled`, `models.*.batch_size`, `data_root`); no hidden default, no literal added.

**not_run.** A fit on a measured crawl sample; any effect of the mixed batch size; PITA as cross-check (the decisive watermark fit wrote no value); pytest (no code change).

**Noticed, not done.** (1) `gpu_preflight.py` absent from the tree although the brief names it. (2) `run_approval_gate.py` accepts only `configs/` profiles. (3) The fit evidence's re-weighted interval is on the raw count (known approximation). (4) Mild blur (Gaussian radius 3) is a negative under `positive_levels.blur: [severe]`.

**Current status.** Run finished; report written; scratch `.tmp/softsweep` removed; no process, GPU memory or tracked change left.
**What was already done.** Build, import, S0 to S2 on 6,326 images, 16 fits, report, diagnostics.
**What the next agent must do.** PM reviews `runs/softsweep/report.md` and commits a summary; decide whether the weak `watermark_p` (AUC 0.63 to 0.76) and the compression negatives need another signal or a different design before any threshold; obtain a measured crawl sample for the prevalence (decision 224); rerun the fits with `python -m curation.fit` on the kept S0 to S2 tables (`data/softsweep`) if the sweep grid changes.
**What must not be repeated.** Do not raise the 5,000 MiB guard silently; do not adopt a sweep value into a tracked overlay or profile; do not pool label classes; do not rerun S2 for a new grid (the tables are kept).
