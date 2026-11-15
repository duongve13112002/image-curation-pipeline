# T-CROPFIT

Kind: run. R-IDs: R-004, R-005, R-007, R-031, R-040. Brief: `.tmp/pm-state/briefs/T-CROPFIT.md` (PM copy). Decisions: 217 (merge only after the fit confirms precision on `test_split`), 225 (dev-GPU jobs one at a time, VRAM check before and after).

## Task brief

- **Task name:** T-CROPFIT, real crop-copy band fit (plan row 7).
- **Responsible role:** run worker. **Model:** Sonnet 5.5 (host Claude Code); effort not set by me.
- **Current status:** Step 0 written, waiting for PM approval. No GPU, no fit, no overlay change yet.
- **What was already done:** read decision 217, `fit/dedup.py` (`fit_crop`, `_best_crop`), `python -m curation.fit --help`, the near_dup evidence of the earlier fits, the T-022 build/score notes, the data roots, `configs/curation.dev.fitted.yaml` (dedup block).
- **Expected output:** the fit ran; evidence written; overlay changed only on `fitted`; `git status` shows only the intended files; four labels filled.
- **Constraints:** no source change (a blocking defect is reported, not patched); no `dataset/` or `.secrets/` access by me; no Git writes; scratch only `.tmp/T-CROPFIT/`, `runs/cropfit/`.
- **What must not be repeated:** re-scouting the stored tables (findings below).
- **Ignored evidence paths:** `runs/cropfit/`, `.tmp/T-CROPFIT/`, `data/` (Git-ignored).

### Research required before code
Not applicable (no code).

### Configuration impact
No source or schema change. Run-time values only, from the profile: `dedup.crop_copies.enabled` (true in a scratch profile only), `fit.dup_merge_precision_min` (0.99), `fit.confirm`, `dedup.near_dup.start.*`, GPU device and batch size (profile, scratch copy). The committed overlay changes only the key `dedup.crop_copies.band`, and only on `fitted`.

## Step 0

### Findings (read-only, evidence)

1. **Stored tables do NOT hold the inputs.**
   - No `near_duplicates` scenario exists in any canonical data root. `data/t022b-cal` holds gold_baseline, merged_folders, wrong_folder and composite scenarios (14 ids); `data/softsweep` and `data/t022a-silver` hold gold_baseline and defect_positives. The scenarios of the adopted near_dup fits (`sc-299e344fbd0960c1` and 7 others, T-022b-A / T-CLRUN) lived in the removed `.tmp/worktrees/trun` data root.
   - Every stored `dedup_pairs` table (`data/t022b-cal`: 12 files, 37 rows; `data/e2e-smoke`) has columns `a, b, phash_dist, sscd_cos, via` only: no `sem_cos`. S4 ran with `crop_copies.enabled` off.
   - What does exist: `gpu_pass/{copy_descriptor,embedding}.parquet` for the 1374 gold images (gold_baseline, `data/t022b-cal`), so originals need no new GPU work. The copies a `near_duplicates` build creates are new contents with no descriptor.
2. **A GPU job is needed** (the SSCD descriptor and main-model embedding of the new copies), plus CPU steps: build, S0/S1 decode, S4 pairs with `crop_copies.enabled: true`, then the fit. Chain: (a) CPU `ground_truth build` of the near_duplicates scenarios (reads gold `dataset/` through the pipeline's own builder, see Q1); (b) score run S0-S4 with a scratch profile that has the option on; S2 GPU pass is the only GPU stage; (c) CPU fit.
3. **The fit can come out `not_run` regardless**: `fit_crop` needs `dedup.near_dup` fitted and confirmed in the SAME run (`dedup.py:520`). Earlier results: 5 instances confirmed (phash 4, sscd 0.99807); 8 instances confirmed (phash 6, sscd 0.99329, in the overlay now); phase-1 with 1 instance was `unconfirmed` (test precision 53/54 below 0.99). So the instance count matters.

### Unknowns and failure modes
- Does S4 accept `enabled: true` with the band still the sentinel (fit mode must read pairs without a band)? Not verified; the smoke answers it, and a refusal is a defect to report, not patch.
- near_dup not confirmed on the rebuilt data gives `not_run` for the crop band (valid outcome, with counts).
- Crop true pairs with SSCD cosine under the envelope 0.86 are unreachable; counts are in the evidence.
- GPU: peak 3096 MiB in T-022b-A (full S2 heads); T-SOFTSWEEP hit 5004 MiB at batch 16. The guard is 5000 MiB sampled.
- Run gates: `run_approval_gate.py check` will print `REFUSED` (quote it, continue under 225); `gpu_preflight` is absent, so `nvidia-smi` before and after into `runs/cropfit/`. Current `nvidia-smi`: 0 MiB of 8151 MiB used.

### Questions (ranked, each with a proposed answer; none blocks Step 0)
1. **Building scenarios reads gold `dataset/`** (the builder does, through the project's own code; I never open it by hand). Proposed: allowed, as T-022b-A did. If the PM says no, the run is `not_run`.
2. **Instance count.** Proposed: 8 `near_duplicates` instances (the count that confirmed near_dup in T-CLRUN), copies from the profile's builder config (transforms include `crop keep_fraction 0.9`). Fewer instances risk an unconfirmed near_dup.
3. **Where the data lives.** Proposed: a scratch data root `.tmp/T-CROPFIT/data` that links nothing in; the 1374 gold descriptors are re-computed (about 1374 x 0.114 s, 2.6 min) rather than copying tables between roots. Reusing `data/t022b-cal` would write new scenarios into a shared store another worker uses.
4. **Profile.** Proposed: `.tmp/T-CROPFIT/profile.yaml` extending `configs/curation.dev.fitted.yaml` + `curation.dev.smoke.yaml` (both `purpose: smoke`), `dedup.crop_copies.enabled: true`, device and batch from the dev profile with a batch cap that holds 5000 MiB (start at batch 8, smoke first).
5. **Evidence home.** Proposed: smoke and any non-adopted run: scratch roots `.tmp/T-CROPFIT/evidence` and `runs/cropfit/`; adoption run only if the smoke shows `fitted` is reachable (or simply run the real fit once; it writes `evidence/fit/cropfit-fit-1/` and the overlay only on `fitted`).

### Plan
1. (CPU, about 3 min) Scratch profile; `python -m curation.ground_truth build` for 8 near_duplicates instances plus gold_baseline into the scratch data root. Check: scenario ids and row counts (about 1124 each).
2. (**GPU, wait for the run message**) Smoke: one near_duplicates instance, S0-S4, batch 8: records VRAM peak, `sem_cos` column present, no refusal of the sentinel band. Then the full score run: about 8 x 1124 + 1374 gold = about 10,400 files; at the measured 0.114 s per file about 20 min (range 15-35 min, shared gold with the instances reduces it). Heads: the profile's full S2 set (a GPU-stage subset is not available without a profile change I cannot verify; if the smoke shows a lighter set works through the profile, I will use it and say so). Before and after `nvidia-smi` saved under `runs/cropfit/`; VRAM must return to 0 MiB.
3. (CPU, about 1-5 min) Fit, one command:
   `PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src .venv/Scripts/python.exe -B -m curation.fit --profile .tmp/T-CROPFIT/profile.yaml --project-root D:/Project_github/image-curation-pipeline --run-id cropfit-fit-1 --overlay configs/curation.dev.fitted.yaml --scenario <8 near_duplicates ids> --scenario <gold_baseline id>`
   Evidence goes to `fit.evidence_root` = `evidence/fit/cropfit-fit-1/` and bulky tables to `runs/cropfit/` (set in the scratch profile). For the smoke the overlay is a scratch copy. If the real fit is not `fitted`, `evidence/fit/cropfit-fit-1/` is moved to the scratch root (or kept as a small cited report if the PM wants it tracked), and the committed overlay is verified unchanged by `git diff`.
4. Read back (`fit_result.json`, table counts: true pairs in/below envelope, crop-edge precision dev/test), clean `.tmp/T-CROPFIT/` scratch, `git status`, fill the four labels.

**Finish line:** fit exit 0 with `fit_result.json`; `dedup.crop_copies` status recorded with counts; overlay diff limited to `dedup.crop_copies.band` (or empty); `git status` limited to the task file, the overlay (if fitted) and the evidence directory; no process left.
**Time:** Step 0 done; run about 60 min total (build 3, smoke 10, GPU run about 20-35, fit 5, read-back 10). **Tool calls:** about 30 for the run.

## Steps
- Build (CPU, 82 s, `cropfit-gt-build-1`, scratch data root): gold_baseline sc-d0bc086ce2646b01 (1374 rows) + 8 near_duplicates, 1124 rows each. Instances 0-4 got the T-022b-A ids; instances 5-7 got new ids (sc-53a02d6340c11761, sc-6d527a31a1da0d0d, sc-cd9c0df4bfe62957), not the T-CLRUN ones (that run used another instance config; not investigated).
- Decode (CPU, 64 s): 9,928 ok, 438 non_image. Profiles kept in `runs/cropfit/profiles/`: gpu_pass heads iqa, nsfw, watermark, nudenet, text all disabled (S4 needs only the SSCD descriptor and the main embedding), batch 8, `dedup.crop_copies: {enabled: true, band: fit_from_audit}`.
- Gates: `run_approval_gate.py check` printed `REFUSED: no approval manifest cropfit-gpu-smoke-1.json: record it after the user approved the profile` and the same for `cropfit-gpu-1.json`; continued under decision 225. `gpu_preflight` absent; `nvidia-smi` before/after in `runs/cropfit/nvidia-smi-{smoke,full}.txt`.
- GPU smoke (`cropfit-gpu-smoke-1`, 1 shard, 144 contents): 36 s, sampled peak 1,678 MiB, before and after 0 MiB, no compute process.
- GPU full (`cropfit-gpu-1`, PID not recorded by the driver, exit 0, all shards, 9,752 ok): 437 s, sampled peak 1,680 MiB (guard 5,000 not approached), after 0 MiB, no compute process. **Last GPU job ended 2026-11-15 15:15:18 (+07:00) with VRAM back at the 0 MiB baseline.**
- Score (CPU, `CUDA_VISIBLE_DEVICES=-1`, 396 s, exit 4 = documented `not_run`): S4 pairs ran with the option on and the sentinel band (no refusal, so no blocking defect); S4 clusters `not_run: thresholds unfitted: dedup.crop_copies.band`, S5 `dedup_rep` not_run; other S5 filters not_run as unfitted.
- Fit (CPU, `cropfit-fit-scratch-1`, scratch overlay copy and scratch evidence root, 9 scenarios): **`dedup.crop_copies` = `unconfirmed`**, so no adoption run was made. Report: `runs/cropfit/fit_evidence_scratch.md`, `fit_result_scratch.json`; tables `runs/cropfit/fit-scratch/cropfit-fit-scratch-1/` (incl. `dedup_unlabelled_pairs.parquet`, 1 row, not inspected).

## Worker completion

**Result.** The fit ran on real gold-derived data and the band is **not adopted**: dev picked sscd_cosine_min 0.99789077, semantic_cosine_min 0.998048425 (near: 4, 0.998573899): dev crop-edge precision 37/37 (Wilson [0.906, 1.000]); **test 40/41 = 0.9756 (Wilson [0.874, 0.996]), below the 0.99 target under `point_estimate`**, hence `unconfirmed`. Nothing merges, per decision 217. Counts: true pairs dev 634 / test 663; in the search envelope 616 / 645; never stored 18 / 18; below envelope 0 / 0; near+crop merges 59/634 dev (9.3%), 55/663 test (8.3%) (near alone 22/634 and 15/663 in this run). The second signal works: at the dev cuts the SSCD cut alone would admit 3 false pairs and the semantic cut alone 20; both together admit 0.
**Reading, labelled as such (not verified):** the one false test edge may be a real near-duplicate pair no key row names (the fit counts those as false merges); `dedup_unlabelled_pairs.parquet` holds 1 row to inspect. One count, not a defect of the fit. Also noted: only 8-9% of true pairs are merged even with the band, because most true pairs fail both near signals (227 dev true pairs pass neither near signal: the same ceiling as T-022b-A).
**Not adopted / unchanged:** the overlay `configs/curation.dev.fitted.yaml` and `evidence/fit/` are untouched (`git status`: only `tasks/STATUS.md` (not mine) and this file). The scratch fit also fitted near_dup (4, 0.998573899), max_cluster_size 5 and medoid_cosine_min 0.813087642 on these 8 instances; those went to the scratch overlay only, they are not adopted and differ from the adopted T-CLRUN values (6, 0.9933; 11; 0.7837). A PM call, not mine.
**not_run:** the adoption fit (`cropfit-fit-1`, tracked evidence), because the band is not `fitted`; S4 clusters / S5 `dedup_rep` with the crop band (sentinel); unit tests (no source change).
**Cleanup:** `.tmp/T-CROPFIT/` removed (2.6 GB; the scratch data root went with it, so a rerun costs about 1.5 min build + 1 min decode + 7.5 min GPU + 6.5 min score). Profiles, drivers, logs, nvidia-smi files and the cited reports stay in `runs/cropfit/` (Git-ignored). No process left (the GPU is at 0 MiB). No Git writes.
**Noticed, not done:** T-CLRUN instances 5-7 ids differ from today's build; how many contents the 9 scenarios share across instances (gold copies at identical content) was not examined; the 1 unlabelled test pair.

## Inspect: the one false test crop edge (read-only, no GPU, no fit, no rebuild; PM decision: option stays off, band stays a sentinel)

**Verdict: not decidable from stored data; the two thumbnails cannot be opened.** No relative path exists to quote.
- The pair (`runs/cropfit/fit-scratch/cropfit-fit-scratch-1/dedup_unlabelled_pairs.parquet`, `why` crop_unlabelled, split test): `a_content_id` `sha256:8e84a9151d9ef0d6131b7364526ca6772247ba31341620f1af887fbd9f24f389`, `b_content_id` `sha256:382df6c8b28aec46394015fa9e99a04e27d0681ca2df4126cbbf9ccb053f6b98`; pHash distance 0, SSCD cosine 0.9979376793 (above the dev SSCD cut 0.99789077 by 0.00005, below near's 0.99857).
- The table holds content ids only; the logs name no path. The registry, decode tables and thumbnails that map a content id to a `relative_path` lived in the scratch data root `.tmp/T-CROPFIT/data`, deleted by the cleanup. I searched the `content_id` and `relative_path` columns of all 158 `decode*` tables in `data/t022b-cal`, `data/softsweep`, `data/t022a-silver` and `data/e2e-smoke/work` (script `.tmp/T-CROPFIT-inspect/find.py`, now removed): neither id appears.
- Inference (source-checked only for the table layout; the reading is an assumption): both ids are absent although `data/t022b-cal` holds the 936 gold images of gold_baseline, so both contents are builder-made copies (resize, re-encode or 0.9 crop), which exist only in the deleted scratch. A pHash distance of 0 plus an SSCD cosine of 0.998 is the numeric signature of one photo, but that is not a visual judgment, so I do not call it a gold-label gap, and I do not call it a false merge either.
- Cheapest way to settle it (needs a PM go, since the instruction was to rebuild nothing): rebuild the 8 `near_duplicates` instances (`cropfit-gt-build-1` config is in `runs/cropfit/profiles/build.yaml`, ids are deterministic, about 82 s CPU) plus decode (64 s CPU), look both ids up in the `decode_index` table, open the two files with the project's reader. No GPU, no fit.
- Changed: this section and the handoff labels only. `.tmp/T-CROPFIT-inspect/` removed.

## Handoff
- **Current status (updated after the inspect):** the two thumbnails of the false test edge are not recoverable (the scratch root is gone); verdict open, see Inspect. Earlier: run finished; `dedup.crop_copies.band` stays `fit_from_audit` (result `unconfirmed`: test precision 40/41 under 0.99); no overlay or evidence change; GPU back at baseline (15:15:18).
- **What was already done:** build, decode, smoke, full GPU pass, S4 with the option on, scratch fit, cleanup; evidence in `runs/cropfit/`.
- **What the next agent must do:** PM decision taken: the crop option stays off and the band a sentinel (`not_run` / `unconfirmed`, decision 217), no rerun. The PM records it in STATUS and plan row 7. Optional, only on a PM go: the rebuild-and-look check for the one false test edge (Inspect section), about 3 minutes of CPU; it would show whether gold has a label gap to report to the user.
- **What must not be repeated:** the table scouting and the GPU pass for these 8 scenarios, unless the data root is needed again (it was deleted by instruction).
