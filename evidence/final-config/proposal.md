# Final configuration proposal (T-FINALCFG, decisions 218 and 279)

**PROPOSAL, PENDING USER REVIEW.** Nothing here is approved (decision 279); no `apply --execute` runs. Profile: [configs/curation.server.proposal.yaml](../../configs/curation.server.proposal.yaml); machine values: [configs/curation.server.deploy.example.yaml](../../configs/curation.server.deploy.example.yaml); run order: [docs/run-guide.md](../../docs/run-guide.md) "Production server run (proposal)". Task file: `tasks/active/T-FINALCFG.md` (Step 0 inventory, cited sources). Built at code `f706f81`.

**What this is.** The proposal profile extends `curation.example.yaml` and types a value only where a user decision fixed it or this report makes a labelled recommendation (Q1-Q4). Every other fit-owned key stays a sentinel with its gap letter, so `route` and `decide` refuse the profile until the experiment of that gap runs on your data. **No fit evidence usable for a production value exists today:** every run under `evidence/fit/` is origin `dev`, `purpose: smoke`, gold of 1417 files in 43 folders, and the loader refuses a production profile built on it (`docs/note/N151`, "Design" and "Record check"). No dev-fitted value was copied. No production VLM is named (decision 52).

**Loader checks (this run).** `python -m curation.profile configs/curation.server.proposal.yaml --project-root .`: exit 0, "accepted at inspect level: template profile", 214 sentinels listed (22 `deploy_required` in the example; 3 `ask_user`, 102 `design_required`, 6 `fit_from_audit`, 44 `fit_from_bench`, 25 `fit_from_gt`, 10 `fit_from_pilot`, 1 `fit_from_reference_outliers`). `--mode route`: exit 1, "profile refused: 35 problem(s)"; `--mode decide`: exit 1, "profile refused: 23 problem(s)"; every problem is `status: template` or a named sentinel. The deploy example also loads at inspect level (exit 0), and it is the origin of all 22 `deploy_required` placeholders.

## Table: every inventory row

Status: **UD** = user decision; **PM-rec** = PM recommendation pending user review (question named); **SR** = start retained, not a fit result; **SENT** = sentinel kept; **DEPLOY** = placeholder in the deploy example (decision 231). "Commit" is the commit that holds the cited evidence.

| # | Key | Proposal value | Status | Source evidence and commit | Gap |
|---|---|---|---|---|---|
| 1 | `dedup.near_dup.phash_hamming_max`, `.sscd_cosine_min` | `fit_from_audit` | SENT | dev fit 6 / 0.99329 (`evidence/fit/t022b-clrun-fit-1`, `1c226ea`; earlier 4 / 0.99807, `t022b-A-fit-1`, `13dc09f`) not adopted (dev) | B |
| 2 | `dedup.max_cluster_size`, `.medoid_cosine_min` | `fit_from_audit` | SENT | dev fit 11 / 0.78365, same run (`1c226ea`), not adopted | B |
| 3 | `dedup.possible_dup_band` | `fit_from_audit` | SENT | A7 `not_run` in every run; needs `fit.false_flag_budget.possible_dup_band` (0.05, decision 298) | B |
| 4 | `dedup.crop_copies.band` (`enabled: false` kept) | `fit_from_audit` | SENT | T-CROPFIT unconfirmed, dev 37/37, test 40/41 = 0.9756 < 0.99 (`tasks/active/T-CROPFIT.md`); decision 217, PM chose no rerun | E |
| 5 | `filters.min_side.flag_below`, `filters.aspect.flag_above`, `filters.file_bytes.flag_below` | 256, 3.0, 5120 | SR + PM-rec Q3 | "start retained, not contradicted by gold": `evidence/fit/rebuild-cal-router-v1-1/fit_evidence.md:14-16` (`4a9f5ee`); flagged dev 0/2/0 of 468, test 0/1/0 of 458; each only flags (R-003) | none (Q3) |
| 6 | `integrity.min_side_px`, `features.working_size_long_side` | `fit_from_gt` | SENT | `fit` never writes `integrity.min_side_px` (`docs/run-guide.md`); starts 32 and 512 are not adopted | J |
| 7 | `filters.blur.threshold`, `filters.compression.threshold` | `fit_from_gt` | SENT | `evidence/softsweep/summary.md` (`8718340`): blur share does not transfer to the synthetic set (re-weighted precision 0.46-0.56); compression `not_run` (AUC 0.94, no cut reaches precision); decision 224 | G |
| 8 | `fit.label_sources.assumed_prevalence.{blur,compression,watermark,nsfw}` | `fit_from_pilot` | SENT | decision 224: nothing adopted until a measured crawl sample | G |
| 9 | `filters.watermark.{slight,medium,obvious}_min`, `filters.text_heavy.threshold`, `filters.ai_detected.threshold` | `fit_from_gt` | SENT | watermark `not_run` (rank AUC 0.70 / 0.76 synthetic, 0.63 PITA, `evidence/softsweep/summary.md`, `8718340`); `text_heavy` and AI fits `not_run` (`tasks/STATUS.md`) | G |
| 10 | `filters.nsfw.level_map` | `fit_from_gt` | SENT | dev map high/low/medium `review`, neutral `none` (`t022b-A-fit-1`, `13dc09f`) fitted on teacher labels (silver), not adopted; it maps nothing to `nsfw_suggestive`/`nsfw_explicit`, so it only routes to review | G |
| 11 | `filters.nsfw.nudenet_cuts.suggestive/.explicit` | `fit_from_gt` | SENT | `evidence/nsfwfit/summary.md` (`d02df14`): `suggestive` unconfirmed in 8 cells (recall 0.004 dev, 0 test), `explicit` `not_run` (binary label); needs a code change to read `nsfw_level`. R-009: see the safety statement below | G |
| 12 | `concepts.health.coherence_rank_fraction`, `.min_coherence` | 0.4878, 0.90, named in `fit.operating_points` | UD (decision 245) + PM-rec Q2 | decision 245 ("Q3: Ok nha"); `evidence/fit/rebuild-cal-router-v1-1/fit_evidence.md` (`4a9f5ee`); an operating point, bound to SigLIP 2 and 43 gold folders; refit on a labelled real-crawl sample | none (Q2) |
| 13 | `concepts.references.outlier_z` | `fit_from_reference_outliers` | SENT | not needed while `router.reference` stays absent (decision 292) | none |
| 14 | `embedding.main_model.chosen` | `siglip2-so400m` | PM-rec Q4 (decisions 158, 159) | `evidence/a4/closing-report.md` (`2e1de05`); `evidence/a4-public/report.md` (`0e157a3`); the 8B arm (decision 232) has no result, decision 306 | I (8B optional) |
| 15 | `router.calibrator.kind` | `fit_from_gt` | SENT | dev calibrator (`routerv1-fit-4`, `04d47e0`, test ECE 0.0184) bound to SigLIP 2, in the Git-ignored data root; not adopted | B |
| 16 | `router.candidate_p_min`; `router.candidate_recall_target` | `fit_from_gt`; 0.975 | SENT; UD (decisions 244, 246, 254) | dev cut 0.00894 (`04d47e0`) not adopted; measured dev test recall 424/433 = 0.9792 | B |
| 17 | `router.present_p_min`, `.absent_p_max`, `.absent_proto_cos_max` | `fit_from_gt` | SENT | `unconfirmed` / `not_run` in every router fit (`evidence/fit/routerv1-fit-4/fit_evidence.md:16-17`, `04d47e0`) | F |
| 18 | `router.keyword_present_p_min` | `fit_from_gt` | SENT | 0.6349 in `routerv1-fit-1/2`, `unconfirmed` in fit-3 and fit-4 (`fit_evidence.md:19`) | F |
| 19 | `router.candidate_strong_p_min` | `fit_from_gt` | SENT | `unconfirmed` (`routerv1-fit-4`, `:20`); decisions 242, 256, 263: the stricter of gold and the VOC2012 external cut, not run | A |
| 20 | `router.precision_target` | 0.99 | PM-rec Q1 | the dev value of `curation.dev.example.yaml:114`, a target, not a fit result | none (Q1) |
| 21 | `router.present_auto_accept`, `.keyword_auto_accept` | false, false | UD (decision 210) | `curation.example.yaml:445-446` | none |
| 22 | `vlm.keyword_verification.{form,p_min}` | `fit_from_gt` | SENT | keyword fit failed ECE 0.201 (`tasks/STATUS.md`); keyword stays review-only (decision 287) | C |
| 23 | `decision.vlm_present_p_min`, `.vlm_absent_p_max`; `.vlm_candidate_present_p_min`, `.vlm_candidate_absent_p_max` | `fit_from_gt` | SENT | T-014-RERUN2 (`63baae9`): own kind adopted locally (test ECE 0.0257), no cut confirmed (present precision 0.99 dev, 0.952 test); candidate ECE 0.1085; Haiku fits `vlmcal-fit-2/3` unconfirmed (`c7470ef`); a calibration on the production backend is also needed (decision 52) | D (own kind), C (candidate) |
| 24 | `vlm.stage.calibration_artifact` | `vlm_calibration.json` (example value, inherited) | SENT (the file) | `vlm_collect_haiku.json` (`vlmcal-fit-2`, `c7470ef`) is a Haiku-family artifact, not the production VLM; production needs a collection on its own backend or the identity map of the run guide | C |
| 25 | `vlm.budget_calls.main`; `vlm.max_calls_per_cluster` | `fit_from_pilot`; `fit_from_pilot` | SENT | the user's per-run call budget (Q1); both need a pilot on your backend | C (pilot) |
| 26 | `vlm.budget_calls.cloud_claude`, `.cloud_gemini` | `ask_user`, `ask_user` | SENT | decisions 88, 188, 259, 278: paid calls only test the pipeline; recommendation 0 for production (Q1/Q5), left as the sentinel because the budget is the user's value | none (Q1) |
| 27 | `vlm.image_max_side` | `null` | UD (decision 89) | `curation.example.yaml:526` | none |
| 28 | `vlm.backends.main.*` (`base_urls`, `dialect`, `model.id/revision`, `accepted_image_formats`, `max_request_image_bytes`); `timeout_s`, `retries.*`, `structured_max_tokens`; `max_concurrency` | `deploy_required`; `design_required`; `fit_from_bench` | DEPLOY (decisions 51, 52, 231); SENT | placeholders in the deploy example; the `design_required` timeouts and retries need a design value (Q5) | H (`max_concurrency`); none (design) |
| 29 | `vlm.roles.*` sampling, `max_tokens`, `reasoning`, `seed` | inherited `design_required` outside `scorer`/`keyword_scorer` | SENT | dev values (`curation.dev.example.yaml:201-212`) are PM defaults for smoke; `scorer` and `keyword_scorer` need thinking off (R-006) | none (Q5) |
| 30 | `review.batch_size`, `.contact_sheet.grid`, `.contact_sheet.thumb_long_side`, `.cross_family_check_fraction` | `fit_from_pilot` | SENT | needs a pilot; review runs on the dev machine (R-034) | none |
| 31 | `review.monitor_sample_max`; `decision.uncertain_action`; `decision.recall_target`; `decision.review_budget_fraction` | 500; keep_flagged x4 + `single_signal_reject: review`; 0.98; 0.05 | PM-rec Q1 (500); UD (R-035, R-036, decisions 214, 291) | `tasks/REQUIREMENTS.md:24-25`; `DECISIONS_INDEX.md` | none |
| 32 | `fit.precision_min`; `fit.false_flag_budget`; `fit.dup_merge_precision_min`; `fit.calibration.ece_max`; `fit.vlm_precision_min.*`; `fit.min_folders_per_class`; `ground_truth.min_items_per_class` | 0.95 x5 + 0.99 x2; 0.05 x3; 0.99; 0.05; 0.99 x3; `design_required`; `design_required` | UD (decisions 166, 298); PM-rec Q1 (0.99, 0.05, 0.99); SENT | `ece_max` 0.05 and `vlm_precision_min` 0.99 are the dev targets of `curation.dev.fitted.yaml:42-52` as targets, not fit results; `min_folders_per_class` and `min_items_per_class` need the user | B |
| 33 | `paths.thumb_*`, `runtime.shard_size`, `storage.read/write/scratch/object.multipart`, `dedup.candidate_search.*`, `models.*.batch_size/.vram_gb` (14 entries) | `fit_from_bench` | SENT | A8 and the S4 index benchmark never ran on a server GPU; the dev smoke values are guesses (`curation.dev.example.yaml:37,40`); only the user's server can measure | H |
| 34 | `runtime.vram_budget_gb`, `deployment.*`, `input.sources[].root`, `storage.object.*`, `storage.scratch.path/max_gb`, `apply.output_root`, `apply.quarantine_root`, `dedup.candidate_search.max_resident_gb`, `model_store.download.max_total_gb` | `deploy_required` | DEPLOY (decision 231) | `configs/curation.server.deploy.example.yaml` | none |
| 35 | other `design_required` keys (102 inherited): `retry_limit`, `vram_check.*`, `storage.*` timeouts and retries, `model_store.*`, `concepts.tree.*`, `concepts.references.ann.*`, `gpu_pass.shard_timeout_s`, `worker_stop_s`, `concepts.stats.host_memory_gb`, cloud backend timeouts | inherited, not restated | SENT | the loader refuses them in modes that read them; the dev smoke values are "not measured" and are not copied | none (Q5) |

Values typed in the proposal fall in three classes: user decisions restated for traceability (rows 16 target, 21, 27, 31 except `monitor_sample_max`, 32 `precision_min` and `false_flag_budget`), the user's operating point (row 12), and PM recommendations (rows 5, 14, 20, `monitor_sample_max`, row 32 `dup_merge_precision_min`, `ece_max`, `vlm_precision_min`). No sentinel has a typed value.

## Gaps (what must run before a value is honest)

| Gap | What must run | Needs |
|---|---|---|
| A | VOC2012 external cut (decisions 261, 263): phases A-C of `tasks/active/T-CANDEXT.md`; held: `data/datasets/` holds 29.609 GB of the 30 GB cap (decision 162), peak 33.6 GB | The user: raise the cap, allow a temporary overshoot or free a dataset; dev GPU; output stays dev evidence |
| B | A production fit on production-origin data: today `fit` writes only the dev overlay and the loader refuses `origin: production` (N151); needs a code task and a production labelled set | The user (Q1); code change and review |
| C | Candidate and keyword VLM cuts; an S7 collection and calibration on the production backend | The user's backend; no paid call for production |
| D | Own-kind VLM cuts: no cut confirmed (present precision 0.952 test, target 0.99) | A larger labelled set, a lower target by user decision, or the folds scope |
| E | Crop band: T-CROPFIT 40/41 = 0.9756 < 0.99 (decision 217); `crop_copies.enabled: false` stays | none; a known limit |
| F | Router `present`/`absent`/keyword cuts: `unconfirmed` / `not_run` everywhere; folds scope (T-FITCV) not recorded as run on the current gold | Folds fit on dev; production needs gap B |
| G | Soft filters and NSFW cuts: a measured crawl prevalence, another compression signal, a stronger watermark signal, a code change to read `nsfw_level` | The user (crawl sample); code |
| H | `fit_from_bench` benchmarks (S2 batch and VRAM, S4 index, storage) with the `nvidia-smi` baseline rule | The user's server (the dev GPU is 8 GB) |
| I | The 8B A4 arm, if wanted | Server and a user choice (Q4) |
| J | `integrity.min_side_px`, `features.working_size_long_side`: a design value or a fit mode that does not exist | The user |

## Questions for the user, with recommendations

1. **Targets and budgets** (`fit.calibration.ece_max`, `fit.vlm_precision_min`, `fit.dup_merge_precision_min`, `router.precision_target`, `review.monitor_sample_max`, `fit.min_folders_per_class`, `vlm.budget_calls.main`)? Recommendation, typed in the proposal: 0.05, 0.99 for all three kinds, 0.99, 0.99, 500. `min_folders_per_class` and the per-run `vlm.budget_calls.main` stay sentinels: the PM does not invent them.
2. **Accept decision 245's operating point (0.4878 / 0.90) for production?** Recommendation: yes, marked "refit on a real crawl sample".
3. **Ship `min_side` 256, `aspect` 3.0, `file_bytes` 5120 as "start retained"?** Recommendation: yes with that wording; dev gold flagged 0/2/0 of 468 and each only flags.
4. **Main embedding:** SigLIP 2 (decisions 158, 159) or the 8B A4 on your server first? Recommendation: SigLIP 2 in the proposal, the 8B an optional server arm (decision 306).
5. **Sentinels no experiment can fit before the server run:** ship them as explicit sentinels with the experiment per gap and a run order, so `route`/`decide` refuse until you fit on your data (recommendation); borrowing dev values is refused by the loader and R-004. VOC2012 (gap A): free a dataset and keep the 30 GB cap rather than raise it by about 4 GB. Also: cloud budgets 0 for production.

## Aesthetic findings (decisions 301, 319, 320, 344, 348)

- Aesthetic is ranking or flag only, never a reject (decision 301). **The production profile has no aesthetic gate**, and `curation.example.yaml` has no aesthetic key.
- Candidates 1-3 (heads): all `fit-flag` fits refused at recall 0.90 with `max_flag_rate` 0.60 (decisions 344, 348; `evidence/aesthetic/flagfit-summary.md`, `75c6439`). Candidate 4 (local judge, T-AESCAND4): test Spearman 0.2198 (`evidence/aesthetic/cand4-local.json`, `6398ab8`). AADB external: candidate 2 Spearman 0.4856 (`aadb-cand2.json`), candidate 3 0.3778 (`aadb-cand3.json`, `e1b9f8d`).
- The judges are unreliable by the criteria of decision 320 (pilot evidence `7da78b1`; cloud judge `a10d84e`, at most 500 paid Haiku calls, decision 319). Nothing from this experiment enters the proposal profile.

## Safety statement (R-009)

No known-content hash list exists, so **there is no hash screening and no CSAM screening**. The NSFW model flags, the NSFW cuts are unfitted (rows 10-11), and agent review judges. The proposal does not claim more.

## Noticed, not done

- `docs/run-guide.md` says `integrity.min_side_px` has no fit, while `filters.min_side.flag_below` is kept by retention: two different keys, easy to confuse.
- Rows 5 and 10 look fitted in `curation.dev.fitted.yaml`, but row 5 is a retained start value and row 10 maps no label to a reject or flag.
