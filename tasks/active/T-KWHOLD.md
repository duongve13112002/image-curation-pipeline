# T-KWHOLD: a fresh, never-seen held-out set to confirm or reject the keyword-map cut (decision 549)

## Brief header

- **Kind:** scout (read-only; this whole task is Step 0). R-IDs: R-001, R-004, R-006, R-007, R-008, R-037. Decisions 545, 549, 552, 561.
- **Goal:** a plan for one fresh test set that decides whether the keyword cut `vlm.keyword` 0.978495 (T-KWREFIT: dev 393/395, test 613/623 = 0.9839, `unconfirmed`) holds 0.99.
- **Done check:** this file holds measured counts (commands and files cited), the builder answer, the sample-size table, the stage/budget table, at most 5 questions and a plan with a finish line.
- **Scope:** only this file and `.tmp/T-KWHOLD/` (counts kept: `measure.out`, `stats.out`, and their scripts `measure.py`, `stats.py`). `dataset/`, `data/`, `runs/` read in place, nothing copied.
- **Out of scope:** any pipeline stage, GPU job, VLM call, fit or code change. **Step budget:** about 50 tool calls (used about 42). **Trivial:** no.
- **Research read:** `tasks/active/T-KWREFIT.md`, `runs/kwrefit/evidence/kwrefit-vlmfit/fit_evidence.md`, `src/curation/fit/result.py:168-176`, `experiments/e2elarge/{corpus.e2elarge.yaml,corpus.extras2.e2elarge.yaml,extras.py}`, `tasks/active/T-E2ELARGE-bld.md`, `tasks/active/T-032.md` (H2 section), `.tmp/worktrees/t032/.tmp/T-032H2/make_spec.py`, `tasks/DECISIONS_INDEX.md` and its archive (87, 88, 188, 237, 243, 251, 259, 278, 359, 364, 519). Not read in full: `docs/rules/VLM_VERIFIER_RULES.md`, `src/curation/fit/pairs.py` beyond `vlm_rows`, `tasks/STATUS.md` (greps only). Memory before the heavy read: free RAM 14.6 GiB, free commit 24 GiB (each above 8 GiB).

## Step 0

### 1. Unknowns and failure modes

1. **The cut was fitted, and then measured twice, on one test split** (T-KWFIX, T-KWREFIT). A third look at it chooses nothing and confirms nothing (decision 549). A fresh set is the only valid confirmation, and the cut, the exclusion rule and the confirmation rule must be frozen before its first score.
2. **The point-estimate rule is a coin flip at the boundary** (section 4): even a cut whose true precision is exactly 0.99 passes about 55-65% of the time. A pass is meaningful only if the true precision is clearly above 0.99; a fail at 0.984-0.989 proves little. This must be said in the report whatever the outcome.
3. **Label noise on the negatives.** Keyword negatives are construction negatives (a sibling keyword the key cannot judge); decision 552 found 9 of them truly visible. The 10 test false accepts were never reviewed. A fresh set has the same noise: precision is a lower bound unless the false accepts are reviewed by two families (user decision, question 2).
4. **Contamination by reading:** H2 (`data/e2elarge-h2`) and the e2elarge held-out side informed the T-KWFIX diagnosis (the "7 low-raw H2 cases"), so they are not fresh for the keyword map even though no fit read them.
5. **Used-item bookkeeping is incomplete:** `extras.used_items(base)` reads only the main label table; `data/e2elarge-x2` items (1,540 rows) and the first extras build `calx` (104 images in the c-cal ledger, no label table: `data/e2elarge-x` is absent) are not excluded by it. A fresh build must exclude by item id and by file hash against all of them.
6. **The extras builder cannot write a held-out key** (`experiments/e2elarge/extras.py:612`: "The calibration key only ... `install-key --side held_out` is refused"). A fresh test set needs a small code task, so the plan has a code step that needs the user's command.

### 2. Measurements (read-only; scripts and outputs in `.tmp/T-KWHOLD/`)

Commands: `.venv/Scripts/python.exe -B -I .tmp/T-KWHOLD/measure.py <root>` -> `measure.out`; `.../stats.py <root>` -> `stats.out`. Exit 0 both.

**(1a) Gold under `dataset/real_dataset`: 43 folders, 936 images (1,417 files with 438 json and 43 txt). All are consumed; none is unseen.**

| Use | Folders | Distinct gold images |
|---|---|---|
| calibration side of the e2elarge build (`gold-copy-cal`, data root of `runs/kwrefit/c-cal`, `runs/t032d1`, `runs/kwfix`): fit dev 145, fit test 178 | 13 (`Bánh_Chưng`, `Bản_đồ_Việt_Nam_process`, `Chợ_Bến_Thành`, `Hu_tieu_nuoc`, `Landmark_81`, `Luc_quan_Mùa_hè`, `Luc_quan_dai_le_phuc`, `Luc_quan_thu_dong`, `Luc_quan_xuan_he`, `Lễ_hội_Cồng_chiêng`, `Pho_bo`, `Sen`, `Ấm_tích`) | 323 |
| held-out side of the e2elarge build (`gold-copy`, 672 rows) | 30 (the rest) | 613 |
| H2 (`data/e2elarge-h2`, 675 rows; seeds 20261125/20261126; `exclude` = the 13 above, `pinned` = the 30) | 30 | 613, **identical** to the held-out side |
| union of all builds | 43 | 936 (cal and held-out overlap: 0) |

`dataset/real_dataset` holds no folder or image that no build has read. Other consumers of the same 43 folders (T-014 pilot, A6/A11 smokes, D3X, T-032 arms) read them again; they do not add unseen images.

**(1b) What the keyword map actually read.** The fit's scenarios: `web-folders-cal`, `gold-copy-cal`, `calxb-cal` (the other two, `mixed-crawl-cal` and `root-files-cal`, are ignored for keyword rows). Unique keyword calls in `runs/kwrefit/c-cal` (by `call_id`): `calxb-cal` 1,356, `web-folders-cal` 754, **`gold-copy-cal` 8**; keyword rows in the fit: dev 700 (561 gold-present, 86 construction, 53 own-wrong-folder), test 1,259 (1,010 / 150 / 99). So the keyword map rests on **public-set folders** (`caltech256`, `voc2012`, `food101`, `flowers102`, `oxfordpet` through `web-folders-cal` and `calxb-cal`), not on `dataset/`: 34 of the 43 gold folders carry one keyword and get no keyword request. The 9 multi-keyword gold folders (2-4 keywords each, 114 images: `Ao_giao_linh_quai_thao` 4, `Ao_nhat_binh_5day_khan_vanh_day_ao_ngu_than_khan_dong` 24, `Bien_phong_tinh_quan_nhan_da_chien` 14, `Khan_man_tron_ao_ngu_than_non_quai_thao` 5, `Man_xoan_that_bim_ao_dai` 6, `Mu_coi_luc_quan_da_chien_tinh_quannhan` 23, `Non_la_ao_ba_ba` 18, `Non_la_ao_baba_khan_ran` 14, `yem_man_xoan` 6) all sit on the held-out/H2 side, which is not fresh (unknown 4). Other fit inputs read by the keyword map: the VLM label-exclusion table (9 rows, no images) and the probe calibration only. `runs/t032d1` is the ancestor data root (same rows).

**(1c) Unseen public images** (`data/datasets/<set>/gold/<class>/`, read in place; used = items in `data/e2elarge` plus `data/e2elarge-x2` label tables):

| Set | Files | Used | Unused | Classes with >=20 / >=50 / >=100 unused | Classes untouched |
|---|---|---|---|---|---|
| caltech256 | 20,736 | 8,872 | 11,864 | 220 / 157 / 0 of 256 | 0 |
| voc2012 | 2,265 | 1,043 | 1,222 | 12 / 9 / 8 of 15 | 0 |
| food101 | 25,250 | 2,570 | 22,680 | 101 / 101 / 101 of 101 | 61 |
| flowers102 | 8,189 | 1,048 | 7,141 | 100 / 63 / 15 of 102 | 62 |
| oxfordpet | 7,349 | 1,932 | 5,417 | 37 / 37 / 37 of 37 | 0 |

`seen_by_earlier_fits` is true for caltech256 and voc2012 (earlier fits read them) and false for the other three. Class-fresh material: food101 (61 untouched classes) and flowers102 (62) hold several thousand images of classes the keyword map never saw; image-fresh but class-seen material is large (food101, oxfordpet, caltech256). The pool is therefore not the limit; the builder is.

### 3. How the scenarios were built, and whether a fresh mix is possible

- **Main builder:** `python -m experiments.e2elarge build --spec <yaml> --out <dir>` (`experiments/e2elarge/`), spec `experiments/e2elarge/corpus.e2elarge.yaml` (seed 20261119, public sets with `take_per_class`, `gold_copy` through `curation.ground_truth build` with `composed_crawl`, split `keyword_components` 0.35 calibration, `fit_dev_share` 0.6 inside it). Output `data/e2elarge` (log `runs/e2elarge/build.log`: 15,474 rows; calibration keys 5,429, held-out 10,045). Install of a key into a run root: `python -m experiments.e2elarge install-key --built <dir> --side held_out --profile <yaml>`.
- **Extras (calibration only):** `experiments/e2elarge/extras.py` with `corpus.extras.e2elarge.yaml` (`calx`, `data/e2elarge-x`, absent now) and `corpus.extras2.e2elarge.yaml` (`calxb`, seed 20261121, `data/e2elarge-x2`, 1,540 rows, 77 folders: numbered 20, plain 22, translated 20, ambiguous 15; `own_per_folder` 18, `misplaced_per_folder` 2, `dev_share` 0.25). It takes only **unused** public items, hashes files, and writes the calibration key only.
- **H2 (the fresh-mix recipe for gold):** `.tmp/worktrees/t032/.tmp/T-032H2/make_spec.py` (changes only `output_root`, seeds, `gold_source.exclude` = the 13 calibration folders, `split.pinned` = `runs/t032h2/heldout-pins.parquet`, `defect_pools: []`, folder/free-style/root counts 0) -> `runs/t032h2/corpus.e2elarge-h2.yaml`, build log `runs/t032h2/build.log`, key hash in `runs/t032h2/hashes.log`, profile `runs/t032h2/h2.yaml`. The same recipe on `dataset/` cannot give a fresh mix: no image is left.
- **D3X:** `.tmp/worktrees/d3x/.tmp/T-D3X/` holds analysis scripts only (`make_synth.py`, `rows.py`, `judge_inputs.py`, `score_review.py`, ...); no separate mixing script exists there. D3X read the H2 root (`runs/d3x/h2-run`). T-032 mixed through the E2ELARGE builder as above.
- **Answer:** a fresh mix of **only unseen** images is possible for **public-set items** with the extras logic (unused items, hash check), after two code changes: (a) write a **held-out** key (test side only) from the extras builder, (b) take the used-item set from every earlier build (`e2elarge`, `e2elarge-x2`, `calx`, by id and by sha256). It is **not** possible from `dataset/`: all 936 gold images were read by a build and the 9 multi-keyword gold folders by H2. New gold would need new user-supplied folders in `dataset/` (decision 549 allows "add dataset where needed"); an offer for the user in question 3.

### 4. Sample size: the rule and the numbers

**Rule (`src/curation/fit/result.py:168-176`, `meets`):** with `fit.confirm` = `point_estimate` (the value in `runs/kwrefit/evidence`: "confirmation rule `point_estimate`") the cut is confirmed when `k / n >= 0.99 - 1e-9` on the test split, where n is the count of rows at or above the cut (T-KWREFIT: 623) and k the correctly present among them; with the other value the Wilson lower bound must reach 0.99; n = 0 never confirms. The interval is Wilson, 95% (`fit/intervals.py`; recomputed in `stats.py` with z = 1.959964).

Computations (`.tmp/T-KWHOLD/stats.out`; n = rows at or above the cut):

| n | errors allowed for k/n >= 0.99 | Wilson 95% at the boundary (k = 0.99n) | Wilson lower bound with 0 errors |
|---|---|---|---|
| 300 | 3 | [0.9710, 0.9966] | 0.9874 |
| 623 (test now) | 6 | [0.9791, 0.9956] | 0.9939 |
| 1,000 | 10 | [0.9817, 0.9946] | 0.9962 |
| 1,500 | 15 | [0.9836, 0.9939] | 0.9974 |
| 2,000 | 20 | [0.9846, 0.9935] | 0.9981 |
| 3,000 | 30 | [0.9858, 0.9930] | 0.9987 |

Probability that the point estimate reaches 0.99 when the true precision is p (binomial, `stats.py`):

| n | p = 0.980 | p = 0.984 | p = 0.990 | p = 0.995 |
|---|---|---|---|---|
| 300 | 0.149 | 0.292 | 0.647 | 0.935 |
| 623 | 0.034 | 0.130 | 0.569 | 0.961 |
| 1,000 | 0.010 | 0.076 | 0.583 | 0.987 |
| 2,000 | 0.000 | 0.015 | 0.559 | 0.998 |
| 3,000 | 0.000 | 0.003 | 0.548 | 1.000 |

Reading: at p = 0.990 a pass is a coin flip at every n (0.55-0.65); at p = 0.995, n = 1,000 passes 98.7%, n = 300 only 93.5%; a true 0.984 (today's test estimate) passes 7.6% at n = 1,000 and 1.5% at n = 2,000, so a larger n separates 0.984 from 0.995 sharply. The Wilson half-width at 0.99 is 0.0064 at n = 1,000. Under the `lower_bound` rule, 0 errors need n >= 381 and a true 0.995 needs n >= 1,441 (`stats.out`). **Recommended size: n >= 1,000 rows at or above the cut** (about 2,000 keyword rows in all, since 623 of 1,259 test rows, 49.5%, were at or above the cut; the share is a lead, not a promise). Smaller than 600 is not worth a paid run.

### 5. Stages and calls on the fresh mix

From `runs/kwrefit/c-cal/shards` (stage names) and the unique-call count of the collection (9,996 unique `call_id` in the copy; ledger 9,960 units in `runs/kwrefit/kwrefit-fit.ledger-after.txt`, 628 objects):

| Stage | Needed | GPU / network | Note |
|---|---|---|---|
| build of the fresh public mix, key install | yes | CPU, disk | code step first (section 3); file copies, hashes |
| S1 `decode`, S4 `dedup_*`, S5 `flags`, S6 `router`, S3 `concepts` (`concept_*`) | yes, the VLM queue is built from the router and the concept ranks | CPU, except as below | resume per shard |
| S2 `gpu_pass` (embeddings), concept text encoding | yes | **GPU** (dev GPU, `nvidia-smi` before and after, VRAM back to baseline; decision 517 covered T-032 only, so a new authorization is needed) | the probe and the router need the embeddings |
| S7 `vlm_calls`, `vlm_answers` | yes | **VLM, paid Haiku 5.5 over HTTP** (decisions 359, 364), image max side 1024 | collection run, raw answers, no calibration applied |
| fit stage (`vlm` experiment, calibration-only) | no refit; a **score-only** confirmation of the frozen cut | CPU, 0 calls | needs a small code path or profile (frozen artifact, test split only) |

Calls per image in the copy (all kinds, unique): `web-folders-cal` own 0.78, candidate 1.78, **keyword 0.52** (= 3.08); `calxb-cal` own 0.62, candidate 1.59, **keyword 0.89** (= 3.10); `gold-copy-cal` 3.05. Keyword calls per image are higher where folders are translated or ambiguous (several keywords). The probe adds keyword negatives (`other_keyword_fraction` 0.095 cost 282 calls in T-KWFIX).

Estimates (arithmetic, not measurements; the free pre-count gives the real number):

- About 2,000 keyword rows at 0.89 keyword calls per image: about **2,250 images** in several-keyword folders (translated and ambiguous, class-fresh food101 and flowers102 first).
- If S7 asks all kinds (no kind filter exists in `vlm/stage_settings.py`: only the probe fractions): about 3.1 x 2,250 = **about 7,000 paid calls**. Keyword-only would be about 2,000-2,300; I found no existing key for it (unknown, a PM/code question; the pre-count would show it).
- **Budget state (derived, not a ledger sum):** decision 88 (2,000 Haiku), raised to 5,000 by 188/259/278, then "50,000 in total" for T-E2ELARGE by decision 364. The last stated total was 20,081 of 50,000 (T-CONC8, 2026-11-20; "unchanged" afterwards); decision 519 added the H2 root (1,226 units, cap 10,000); T-KWFIX sent 282 (ledger 9,678 -> 9,960 in the copy). Sum: 20,081 + 1,226 + 282 = about **21,589 of 50,000 used, about 28,400 left** by arithmetic. No later budget decision exists in `tasks/DECISIONS_INDEX.md`. Whether decision 364's allowance (named "T-E2ELARGE paid-call") covers a new test is not stated: question 1. The first step of the run (before any paid call) is the free pre-count and a ledger sum over all roots.

### 6. Questions for the user (ranked, each with a default)

1. **Paid budget:** may the keyword confirmation spend up to **3,000 Haiku calls** (keyword-only, about 2,250 images) from decision 364's 50,000 allowance (about 28,400 left by arithmetic), with the free pre-count first and a 20-request smoke? Default: yes, cap 3,000; a pre-count above it comes back to you (as decision 519 did).
2. **Label noise on the fresh set:** may the false accepts of the fresh set be reviewed by two agent families (as decision 552) and corrected **before** the single scoring read, or must the fresh set be scored uncorrected? Default: score uncorrected first and report both numbers (uncorrected is the decision number; reviewed is evidence), because correcting after seeing the result is what decision 561 refused.
3. **Which fresh material:** new public images (food101 and flowers102 classes untouched, plus unused images of other sets) through a code change, or also new labelled gold folders you add to `dataset/`? Default: public images now; gold folders only if you want a gold-only check (each new multi-keyword folder adds few rows: 114 images gave at most about 300 keyword requests).
4. **Confirmation rule:** keep `point_estimate` (0.99 on the point estimate; n >= 1,000 above the cut), or require the Wilson lower bound (needs a true precision above about 0.995 and n >= 1,441)? Default: keep `point_estimate`, report the Wilson interval beside it.
5. **GPU:** authorize one dev-GPU score run (S2 and concept text) for the fresh mix, one job at a time with `nvidia-smi` before and after? Default: yes, after question 1.

## Plan (checkable finish line)

Order: A (measure, done here) -> user answers -> B code (needs `BẮT ĐẦU IMPLEMENTATION T-KWHOLD`) -> C build -> D score and collect -> E freeze and confirm -> F report.

- **A. Freeze (before any image is read):** write `tasks/active/T-KWHOLD.md` "Freeze": cut 0.978495, the `kwrefit` artifact hash (`vlm_calibration_kwrefit.json` sha256 `d38d2a56...630bc`), exclusion rule, `point_estimate` 0.99, n target, and the list of excluded used items. *Check:* the file hashes of the frozen artifact match.
- **B. Code (red-first, one task):** extras builder writes a held-out key; used items from every earlier build (id and sha256); a score-only confirmation that reads the frozen artifact and the fresh test rows once, refuses a second read (`fit_split` never reused), counts rows at or above the cut. *Check:* the new tests plus the neighbours of `extras.py` and `fit/pairs.py` pass; configuration audit rows (spec keys, profile keys, refusal tests).
- **C. Build:** fresh mix of unused public items, about 2,250 images in several-keyword folders (food101 and flowers102 untouched classes first), new seed, folders numbered, plain, translated and ambiguous as in `calxb`. *Check:* zero overlap with `data/e2elarge`, `data/e2elarge-x2`, `calx` by id and by sha256 (count 0, printed); build log row counts equal the plan.
- **D. Run:** S1-S6 on the dev GPU (one job at a time, VRAM baseline restored), then the free S7 pre-count, 20-request smoke, then the collection under the approved cap. *Check:* pre-count and ledger before/after printed; calls sent <= cap; no process left running.
- **E. Confirm once:** score the frozen cut on the fresh rows; report k/n at and above the cut, Wilson 95% interval, the other levels' reliability, and both numbers of question 2 if allowed. *Finish line:* `vlm.keyword` is **confirmed** (k/n >= 0.99 with n >= 1,000 above the cut) or **rejected** (below 0.99 with the interval); the sentinel rule follows the result, and no number is read twice.
- **F. Report:** counts, commands, `not_run`, ledger, docs at acceptance (`docs/implementation-notes.md`, `docs/rules/VLM_VERIFIER_RULES.md` if the cut moves).

## Noticed, not done

- The "5 kwfix scenarios" list includes `calxb-cal`; the main e2elarge cal side holds 4 sources. No action.
- The `calx` build (`data/e2elarge-x`) no longer exists on disk; its item ids are unknown (hash check covers it only if the files survive in a data root). Unverified.
- `tasks/STATUS.md` and the DECISIONS_INDEX rows 87/88 are in the archive (`tasks/archive/DECISIONS_INDEX-2026-11-15.md`); the live index has no row for 88's current total.

## Handoff

- **Current status:** Step 0 plan written; no stage, GPU, VLM call, fit or code change ran; nothing is running.
- **What was already done:** the measurements above (counts in `.tmp/T-KWHOLD/measure.out`, `stats.out`).
- **What the next agent must do:** wait for the user's answers (questions 1-5) and the implementation command; then step B.
- **What must not be repeated:** a third read of the T-KWFIX/T-KWREFIT test split to choose or confirm a cut; the measurement scripts need no rerun.
