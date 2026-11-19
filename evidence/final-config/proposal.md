# Final configuration proposal: the best configuration on the tested sets (T-FINALCFG, T-DEVPROV; decisions 218, 279, 354, 355, 356)

**ACCEPTED BY THE USER on 2026-11-19 (decision 357)**, as committed, including the recommendations typed in for the questions below. Sentinel rows stay sentinels until they are fitted on a real crawl; no `apply --execute` runs without the user's separate approval. Profiles, in extends order: [configs/curation.server.proposal.yaml](../../configs/curation.server.proposal.yaml) (hand values and sentinels) <- [configs/curation.server.fitted.yaml](../../configs/curation.server.fitted.yaml) (dev-tested values and their provenance) <- [configs/curation.server.deploy.example.yaml](../../configs/curation.server.deploy.example.yaml) (machine values). Run order: [docs/run-guide.md](../../docs/run-guide.md) "Production server run (proposal)". Task files: `tasks/active/T-FINALCFG.md`, `tasks/active/T-DEVPROV.md`.

**What this is (decision 354).** The best configuration on the sets the PM tested (gold, 1417 files in 43 folders, and the benchmarks run), not a template of sentinels. **Dev-tested values (decision 355).** Eleven keys come from the dev-fitted overlay `configs/curation.dev.fitted.yaml`. They keep `fitted.origin: dev` (the fit record says dev) and `curation.server.fitted.yaml` declares `fitted.production_use: {source_overlay: configs/curation.dev.fitted.yaml}`. The loader (`src/curation/profile/rules.py`, rule `fitted_origin`; `docs/note/N151`) accepts that only when: purpose is `production` and no chain file has purpose `smoke`; exactly one chain file sets `fitted` and it declares `production_use`; every key is bound to the evidence report of the run that fitted it and its `fit_result.json` agrees; every bound result is `fitted` or `start_retained` (never `unconfirmed` or `not_run`); every binding and value equals the source overlay's (a refit of the overlay makes this profile fail until updated); every model in both registries has one repository and revision. The S9 export report and the manifest's Parquet or Arrow metadata carry `fitted_provenance` (`fitted_origin`, `production_use`, `evidence`), so a manifest is identifiable without the profile. **Refit on the real crawl when labelled data exists**; nothing labels a dev value as a production fit.

**Unconfirmed fits stay safe (decision 356).** A cut whose experiment did not reach its target is not a value: it is a sentinel (or `review`), and this report gives its best measured operating point and its real precision below (rows 4, 7, 9, 11, 17-19, 22, 23). No production VLM is named (decision 52). Timeouts, retries and role sampling take the values tested on the dev machine, labelled "dev-tested, DE line" in the proposal (Q2 of T-DEVPROV); memory, VRAM and shard bounds stay `design_required` / `fit_from_bench`.

**Loader checks (this run).** `python -m curation.profile configs/curation.server.fitted.yaml --project-root .` and the deploy example: exit 0, "accepted at inspect level: template profile", 159 sentinels listed in the deploy example (22 `deploy_required`, 3 `ask_user`, 55 `design_required`, 2 `fit_from_audit`, 44 `fit_from_bench`, 22 `fit_from_gt`, 10 `fit_from_pilot`, 1 `fit_from_reference_outliers`). `--mode route`: exit 1, "profile refused: 32 problem(s)"; `--mode decide`: "profile refused: 20 problem(s)"; every problem is `status: template` or a named sentinel (`tests/fit/test_devprov_profile.py`).

## Table: every inventory row

Status: **DT** = dev-tested value in `curation.server.fitted.yaml` (decision 355, refit on the real crawl); **UD** = user decision; **PM-rec** = PM recommendation pending user review; **SR** = start retained, not a fit result (also `DT`); **SENT** = sentinel kept; **DEPLOY** = placeholder in the deploy example (decision 231). "Commit" is the commit that holds the cited evidence.

| # | Key | Value | Status | Source evidence and commit, best measured point | Gap |
|---|---|---|---|---|---|
| 1 | `dedup.near_dup.phash_hamming_max`, `.sscd_cosine_min` | 6, 0.9932936429977417 | DT | `fitted`, `evidence/fit/t022b-clrun-fit-1` (`1c226ea`), synthetic `near_duplicates` scenarios; the earlier 4 / 0.99807 (`t022b-A-fit-1`, `13dc09f`) is released | B |
| 2 | `dedup.max_cluster_size`, `.medoid_cosine_min` | 11, 0.783653199672699 | DT | same run | B |
| 3 | `dedup.possible_dup_band` | `fit_from_audit` | SENT | A7 `not_run` in every run; needs `fit.false_flag_budget.possible_dup_band` (0.05, decision 298) | B |
| 4 | `dedup.crop_copies.band` (`enabled: false` kept) | `fit_from_audit` | SENT | unconfirmed: dev 37/37, best test 40/41 = 0.9756 < 0.99 (`tasks/active/T-CROPFIT.md`); decision 217 | E |
| 5 | `filters.min_side.flag_below`, `filters.aspect.flag_above`, `filters.file_bytes.flag_below` | 256, 3.0, 5120 | DT, `start_retained` | not contradicted by gold: `evidence/fit/rebuild-cal-router-v1-1/fit_evidence.md:14-16` (`4a9f5ee`); flagged dev 0/2/0 of 468, test 0/1/0 of 458; each only flags (R-003). Not a fit result | none |
| 6 | `integrity.min_side_px`, `features.working_size_long_side` | `fit_from_gt` | SENT | no experiment fits them (`docs/run-guide.md`); starts 32 and 512 are not adopted | J |
| 7 | `filters.blur.threshold`, `filters.compression.threshold` | `fit_from_gt` | SENT | `evidence/softsweep/summary.md` (`8718340`): blur share does not transfer, best re-weighted precision 0.46-0.56 (recall 0.854 on Kwentar); compression `not_run` (AUC 0.94, no cut reaches the precision); decision 224 | G |
| 8 | `fit.label_sources.assumed_prevalence.{blur,compression,watermark,nsfw}` | `fit_from_pilot` | SENT | decision 224: nothing adopted until a measured crawl sample | G |
| 9 | `filters.watermark.{slight,medium,obvious}_min`, `filters.text_heavy.threshold`, `filters.ai_detected.threshold` | `fit_from_gt` | SENT | watermark `not_run` (rank AUC 0.70 / 0.76 synthetic, 0.63 PITA, `evidence/softsweep/summary.md`); `text_heavy` and AI fits `not_run` | G |
| 10 | `filters.nsfw.level_map` | high/low/medium `review`, neutral `none` | DT | `fitted` on silver teacher labels, `t022b-A-fit-1` (`13dc09f`); it maps nothing to `nsfw_suggestive`/`nsfw_explicit`, so it only routes to review | G |
| 11 | `filters.nsfw.nudenet_cuts.suggestive/.explicit` | `fit_from_gt` | SENT | `evidence/nsfwfit/summary.md` (`d02df14`): `suggestive` unconfirmed in 8 cells (recall 0.004 dev, 0 test), `explicit` `not_run` (binary label); needs a code change to read `nsfw_level`. R-009: see the safety statement | G |
| 12 | `concepts.health.coherence_rank_fraction`, `.min_coherence` | 0.4878, 0.90, named in `fit.operating_points` | UD (decision 245) + PM-rec Q2 | decision 245; the record's own fit is 0.4878 / 1.0 (an edge value), the user's point is 0.90 (`evidence/fit/rebuild-cal-router-v1-1/fit_evidence.md`, `4a9f5ee`); bound to SigLIP 2 and 43 gold folders; refit on a real crawl sample | none (Q2) |
| 13 | `concepts.references.outlier_z` | `fit_from_reference_outliers` | SENT | not needed while `router.reference` stays absent (decision 292) | none |
| 14 | `embedding.main_model.chosen` | `siglip2-so400m` | PM-rec Q4 (decisions 158, 159) | `evidence/a4/closing-report.md` (`2e1de05`); `evidence/a4-public/report.md` (`0e157a3`); the 8B arm (decision 232) has no result, decision 306; required by the router bindings | I (8B optional) |
| 15 | `router.calibrator.kind`, `.artifact` | `logistic`, `router_calibrator.json` | DT | `fitted`, `routerv1-fit-4` (`04d47e0`), test ECE 0.0184, bound to SigLIP 2. **Known limit:** the file lives in the Git-ignored data root and the record names no artifact hash, so another `router_calibrator.json` is detected by its self-hash and identity only; compare it with `sha256:27e07b1a...` (the hash the VOC record cites) before a run | B |
| 16 | `router.candidate_p_min`; `router.candidate_recall_target` | 0.008943302036629075; 0.975 | DT; UD (decisions 244, 246, 254) | `fitted`, `routerv1-fit-4` (`04d47e0`): test recall 424/433 = 0.9792 against the target 0.975 | B |
| 17 | `router.present_p_min`, `.absent_p_max`, `.absent_proto_cos_max` | `fit_from_gt` | SENT | present `unconfirmed`: best cut 0.605836, test 6151/6282 = 0.9792 against 0.99; absent `not_run` (proto cos 0.781114 not confirmed on test) (`routerv1-fit-4`, `04d47e0`) | F |
| 18 | `router.keyword_present_p_min` | `fit_from_gt` | SENT | `unconfirmed` in fit-4: cut 0.672419, test 5554/5617 = 0.9888 against 0.99; the older 0.6349 (`rebuild-cal-router-v1-1`) is released, not a value | F |
| 19 | `router.candidate_strong_p_min` | `fit_from_gt` | SENT | gold `unconfirmed`: cut 0.445756, test 214/379 = 0.5646. **VOC2012 external (`0850ca7`, `evidence/fit/t-candext-voc-ext/`): `unconfirmed`: 1 of 5 folds confirm (4 are needed), pooled 12/14 = 0.857, Wilson [0.6006, 0.9599]; scale shift ECE 0.0686 > 0.05; the combine step is `not_run`.** Decisions 242, 256, 263 | A |
| 20 | `router.precision_target` | 0.99 | PM-rec Q1 | the dev value of `curation.dev.example.yaml:114`, a target, not a fit result | none (Q1) |
| 21 | `router.present_auto_accept`, `.keyword_auto_accept` | false, false | UD (decision 210) | `curation.example.yaml` | none |
| 22 | `vlm.keyword_verification.{form,p_min}` | `fit_from_gt` | SENT | keyword calibration failed (ECE 0.201 against 0.05); keywords stay review-only (decision 287) | C |
| 23 | `decision.vlm_present_p_min`, `.vlm_absent_p_max`; `.vlm_candidate_present_p_min`, `.vlm_candidate_absent_p_max` | `fit_from_gt` | SENT | T-014-RERUN2 (`63baae9`): own kind calibrated locally (test ECE 0.0257), no cut confirmed (present precision 0.99 dev, best test 0.952 against 0.99); candidate ECE 0.1085; Haiku fits `vlmcal-fit-2/3` unconfirmed (`c7470ef`); the production backend is uncalibrated (decision 52) | D, C |
| 24 | `vlm.stage.calibration_artifact` | `vlm_calibration.json` (example value, inherited) | SENT (the file) | `vlm_collect_haiku.json` is a Haiku-family artifact, not the production VLM; collect on the user's backend | C |
| 25 | `vlm.budget_calls.main`; `vlm.max_calls_per_cluster` | `fit_from_pilot` | SENT | the user's per-run call budget; both need a pilot on your backend | C (pilot) |
| 26 | `vlm.budget_calls.cloud_claude`, `.cloud_gemini` | `ask_user` | SENT | decisions 88, 188, 259, 278: recommendation 0 for production, left as the sentinel because the budget is the user's value | none |
| 27 | `vlm.image_max_side` | `null` | UD (decision 89) | `curation.example.yaml` | none |
| 28 | `vlm.backends.main.*` (`base_urls`, `dialect`, `model.id/revision`, `accepted_image_formats`, `max_request_image_bytes`); `timeout_s`, `retries.*`, `structured_max_tokens`; `max_concurrency` | `deploy_required`; `design_required`; `fit_from_bench` | DEPLOY (decisions 51, 52, 231); SENT | placeholders in the deploy example; backend timeouts and retries stay `design_required` (the dev example sets none for a production backend) | H (`max_concurrency`) |
| 29 | `vlm.roles.{teacher,context_writer,relation_labeler}` `max_tokens`, `sampling`, `reasoning` | greedy sampling (temperature 0, seed 0), thinking off, `max_tokens` 256 / 256 / 32 | dev-tested, DE lines 203-212 | the PM defaults tested on the dev machine (R-006: thinking off); the token limits are estimates; `prompt_id` stays `design_required` | none |
| 30 | `review.batch_size`, `.contact_sheet.grid`, `.contact_sheet.thumb_long_side`, `.cross_family_check_fraction` | `fit_from_pilot` | SENT | needs a pilot; review runs on the dev machine (R-034) | none |
| 31 | `review.monitor_sample_max`; `decision.uncertain_action`; `decision.recall_target`; `decision.review_budget_fraction` | 500; keep_flagged x4 + `single_signal_reject: review`; 0.98; 0.05 | PM-rec Q1 (500); UD (R-035, R-036, decisions 214, 291) | `tasks/REQUIREMENTS.md`; `DECISIONS_INDEX.md` | none |
| 32 | `fit.precision_min`; `fit.false_flag_budget`; `fit.dup_merge_precision_min`; `fit.calibration.ece_max`; `fit.vlm_precision_min.*`; `fit.min_folders_per_class`; `ground_truth.min_items_per_class` | 0.95 x5 + 0.99 x2; 0.05 x3; 0.99; 0.05; 0.99 x3; `design_required`; `design_required` | UD (decisions 166, 298); PM-rec Q1; SENT | targets, not fit results; `min_folders_per_class` and `min_items_per_class` need the user | B |
| 33 | `paths.thumb_*`, `runtime.shard_size`, `storage.read/write/scratch/object.multipart`, `dedup.candidate_search.*`, `models.*.batch_size/.vram_gb` (14 entries) | `fit_from_bench` | SENT | A8 and the S4 index benchmark never ran on a server GPU; only the user's server can measure | H |
| 34 | `runtime.vram_budget_gb`, `deployment.*`, `input.sources[].root`, `storage.object.*`, `storage.scratch.path/max_gb`, `apply.output_root`, `apply.quarantine_root`, `dedup.candidate_search.max_resident_gb`, `model_store.download.max_total_gb` | `deploy_required` | DEPLOY (decision 231) | `configs/curation.server.deploy.example.yaml` | none |
| 35 | `runtime.retry_limit`, `runtime.vram_check.{wait_timeout_s,poll_s,query_timeout_s}`, `gpu_pass.{shard_timeout_s,worker_stop_s}`, `concepts.run.{shard_timeout_s,worker_stop_s}`, `model_store.download.{timeouts,retries,claim}` | 1; 600 / 10 / 30; 900 / 30; 900 / 30; 15 / 60, 3 / 2, 120 / 2 / 3600 | dev-tested, DE lines 22-23, 53-55, 59-60, 67 | smoke-run resource bounds tested on the dev machine, not measured on a server; the remaining `design_required` keys (`vram_check.tolerance_mb`, `concepts.stats.host_memory_gb`, `storage.*` timeouts and retries, `concepts.tree.*`, `concepts.references.ann.*`, cloud backend timeouts) stay inherited sentinels: memory, VRAM and shard bounds are the server's | none |

## Dev-tested values: provenance and limits (decision 355)

- Count: 11 keys (every key of the dev-fitted overlay; 3 are `start_retained`); no unconfirmed fit is adopted. Source overlay and evidence: `configs/curation.dev.fitted.yaml`, `evidence/fit/{rebuild-cal-router-v1-1,routerv1-fit-4,t022b-A-fit-1,t022b-clrun-fit-1}`.
- **Refit rule:** when `curation.dev.fitted.yaml` is refit (any record or value changes), `curation.server.fitted.yaml` fails to load with "the overlay was refitted, update this profile" until its values, evidence and records are copied from the new overlay. When labelled real-crawl data exists, refit on it (gap B) and replace the block.
- **Known limit P10:** `routerv1-fit-4` names no calibrator artifact hash, so the profile binds the fitted cut's probability scale to the artifact's file name and identity only (the artifact itself is checked by S6 against its own self-hash).
- **Known limit P5:** the dedup records (`t022b-clrun-fit-1`) bind no SSCD model (`embedding_model: null`). The loader compares the repository and revision of every model both registries name, which covers SSCD by the registry, not by the record.
- **Known limit P2:** a value typed by hand into a server profile without this block is still not refused (the hand-copy limit of N151). Closing it (refuse a typed value in a key whose example value is a fit sentinel unless bound or named in `fit.operating_points`) is a follow-up task, because it touches user-decided values such as `router.precision_target`.
- Provenance reaches the S9 report and manifest metadata only when `fitted.production_use` is declared; a dev run on `curation.dev.fitted.yaml` is unchanged.

## Gaps (what must run before a value is honest)

| Gap | What must run | Needs |
|---|---|---|
| A | VOC2012 external cut: ran (decisions 261, 263, `0850ca7`) and is `unconfirmed` (1 of 5 folds, pooled 12/14 = 0.857, ECE 0.0686 > 0.05); the combine step is `not_run`; a larger external set or a recalibrated scale is needed | The user; dev GPU; output stays dev evidence |
| B | A production fit on production-origin data: today `fit` writes only the dev overlay; the dev-tested values above stand in until it exists | The user (Q1); code change and review |
| C | Candidate and keyword VLM cuts; an S7 collection and calibration on the production backend | The user's backend; no paid call for production |
| D | Own-kind VLM cuts: no cut confirmed (present precision 0.952 test, target 0.99) | A larger labelled set, a lower target by user decision, or the folds scope |
| E | Crop band: T-CROPFIT 40/41 = 0.9756 < 0.99 (decision 217); `crop_copies.enabled: false` stays | none; a known limit |
| F | Router `present`/`absent`/keyword cuts: `unconfirmed` / `not_run` everywhere (best points in rows 17-18) | Folds fit on dev; production needs gap B |
| G | Soft filters and NSFW cuts: a measured crawl prevalence, another compression signal, a stronger watermark signal, a code change to read `nsfw_level` | The user (crawl sample); code |
| H | `fit_from_bench` benchmarks (S2 batch and VRAM, S4 index, storage) with the `nvidia-smi` baseline rule | The user's server (the dev GPU is 8 GB) |
| I | The 8B A4 arm, if wanted | Server and a user choice (Q4) |
| J | `integrity.min_side_px`, `features.working_size_long_side`: a design value or a fit mode that does not exist | The user |

## Questions for the user, with recommendations

1. **Targets and budgets** (`fit.calibration.ece_max`, `fit.vlm_precision_min`, `fit.dup_merge_precision_min`, `router.precision_target`, `review.monitor_sample_max`, `fit.min_folders_per_class`, `vlm.budget_calls.main`)? Recommendation, typed in the proposal: 0.05, 0.99 for all three kinds, 0.99, 0.99, 500. `min_folders_per_class` and the per-run `vlm.budget_calls.main` stay sentinels: the PM does not invent them.
2. **Accept decision 245's operating point (0.4878 / 0.90) for production?** Recommendation: yes, marked "refit on a real crawl sample".
3. **Ship `min_side` 256, `aspect` 3.0, `file_bytes` 5120 as "start retained"?** Now part of the dev-tested block (row 5). Recommendation: yes with that wording.
4. **Main embedding:** SigLIP 2 (decisions 158, 159) or the 8B A4 on your server first? Recommendation: SigLIP 2, the 8B an optional server arm (decision 306).
5. **Sentinels no experiment can fit before the server run:** ship them as explicit sentinels with the best measured point per row, so `route`/`decide` refuse until you fit on your data. Also: cloud budgets 0 for production.
6. **Close the hand-copy limit (P2)** in a follow-up task. Recommendation: yes.

## Aesthetic findings (decisions 301, 319, 320, 344, 348)

- Aesthetic is ranking or flag only, never a reject (decision 301). **The production profile has no aesthetic gate**, and `curation.example.yaml` has no aesthetic key.
- Candidates 1-3 (heads): all `fit-flag` fits refused at recall 0.90 with `max_flag_rate` 0.60 (decisions 344, 348; `evidence/aesthetic/flagfit-summary.md`, `75c6439`). Candidate 4 (local judge, T-AESCAND4): test Spearman 0.2198 (`evidence/aesthetic/cand4-local.json`, `6398ab8`). AADB external: candidate 1 Spearman 0.5088 (`aadb-cand1.json`, `04e8de2`, head bound to its tower, decision 352), candidate 2 0.4856 (`aadb-cand2.json`), candidate 3 0.3778 (`aadb-cand3.json`, `e1b9f8d`).
- The judges are unreliable by the criteria of decision 320 (pilot evidence `7da78b1`; cloud judge `a10d84e`, at most 500 paid Haiku calls, decision 319). Nothing from this experiment enters the profile.

## Safety statement (R-009)

No known-content hash list exists, so **there is no hash screening and no CSAM screening**. The NSFW model flags, the NSFW cuts are unfitted (row 11), and agent review judges. The proposal does not claim more.

## Noticed, not done

- `docs/run-guide.md` says `integrity.min_side_px` has no fit, while `filters.min_side.flag_below` is kept by retention: two different keys, easy to confuse.
- Row 5 looks fitted in `curation.dev.fitted.yaml`, but it is a retained start value; row 10 maps no label to a reject or flag.
