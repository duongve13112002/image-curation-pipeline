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

## Steps A-B (decisions 563-568, 570; implementation command 568)

### Step 0 delta (code step)

1. **Exact cut.** The fit chose an observed calibrated level: `91/93 = 0.978494623655914` (the artifact's keyword map,
   block [0.9545-0.96]); `0.978495` is its 6-digit print (`cal_cuts.py:91`). Typing 0.978495 would drop the 93-row level.
   The confirmation therefore takes the cut from the freeze file and refuses one that is not a level of the frozen map.
2. **Two artifact hashes.** File bytes `sha256` e42df6b7...; body digest (its `sha256` member, `fit/artifacts.py:12-17`)
   `d38d2a56...`. The confirmation checks the body digest (survives a re-save); both are frozen below.
3. **calx items:** `data/e2elarge-x` is gone; its 104 images were decoded in the calibration run roots. Default (PM decision
   pending): every content id of the c-cal S1 export (`export-run`) is a used input (all of them were seen), so calx is
   excluded by sha256 even without item ids.
4. **Kind filter vs `max_calls_per_cluster`:** the filter keeps the listed kinds of the queue S7 would build (after the
   per-cluster cut), so the fresh keyword requests are exactly those a full run asks; only `collect` may filter (S8 rebuilds
   the full queue). Default chain (all three kinds) keeps every stage hash.
5. **Gold:** decision 570, public images only; no gold path is built.
- Questions: none blocking (defaults above).

### Configuration impact

| Value | Path | Class |
|---|---|---|
| extras side | spec `side` (`calibration` or `held_out`, required) | configurable |
| used inputs | spec `used_inputs` (list of `{kind: label_table|content_ids, path, column}`, required, may be empty only on the calibration side) | configurable |
| dev share | spec `dev_share` (float on calibration, `null` required on held_out) | configurable |
| request kinds | profile `vlm.stage.request_kinds` (required, non-empty unique subset of own/candidate/keyword; a subset only under `collect`) | configurable |
| confirmation freeze | freeze YAML (`artifact`, `artifact_sha256`, `request_kind`, `cut`, `precision_min`, `confirm`, `min_rows_at_cut`, `marker_dir`), all required | configurable (run layer) |
| interval method, confidence | profile `ground_truth.intervals` (existing, read through `CalSettings`) | configurable |
| read-once marker | `<marker_dir>/<split digest>.json`, exclusive create | safety-bound (R-004/R-007 single read) |
| request kind names | `REQUEST_KINDS` | protocol-bound |
| digest stability | extras digest omits `side`/`used_inputs` when `calibration` and `[]`; S7 hash adds `request_kinds` only when a subset | artifact-bound (existing builds and chunks) |

### Freeze (written before any fresh image is read; decision 549)

- **Cut:** `vlm.keyword_verification.p_min` = `0.978494623655914` (= 91/93, the keyword map level; printed 0.978495), on
  the calibrated probability of key `structured_answer | anthropic | claude-haiku-5-5 | keyword_visibility_abcd_v0 | 1024 |
  original | keyword`. Rows at or above the cut: calibrated p >= cut (`cal_cuts.at_cut`).
- **Artifact:** `runs/kwrefit/c-cal/vlm_calibration_kwrefit.json`, file sha256
  `e42df6b72fdf4c401814049cf248ec4fea8d7bee2907c17eb604e9e91d3a9e00`, body digest
  `sha256:d38d2a563ef1f2bc6f303859ffd5b680f99cbb7c459615423d4d34fc982630bc` (both computed from the file today by
  `.tmp/T-KWHOLD/freeze_read.py`; the plan's prefix `d38d2a56...630bc` is the body digest). Fit `kwrefit-vlmfit`: dev
  393/395, test 613/623, status `unconfirmed` (`fit_result.json`).
- **Rule:** `point_estimate`, `k/n >= 0.99 - 1e-9` (`fit/result.py:168-176`, decision 566); Wilson 95% reported beside it.
  **Confirmed** only with n >= 1,000 rows at or above the cut and the rule met; **rejected** when the rule fails with
  n >= 1,000; n < 1,000 is `insufficient` (no decision, the sentinel stays). Scored uncorrected (decision 564); no user
  verdict or exclusion row may touch a fresh row (refused).
- **Exclusion rule:** a fresh item is refused when its source item id or its file sha256 equals any item of:
  `data/e2elarge/label_table.parquet` (15,474 rows, gold copy included by sha256), `data/e2elarge-x2/label_table.parquet`
  (1,540 rows), every content id of the c-cal run export (covers `calx`, 104 images, and every image any calibration fit
  read), and `data/e2elarge-h2/label_table.parquet` (675 rows, read by the T-KWFIX diagnosis). Used public items by set
  (section 2, 1c): caltech256 8,872, voc2012 1,043, food101 2,570, flowers102 1,048, oxfordpet 1,932. The build prints the
  overlap count by id and by sha256; it must be 0.
- **One read:** the confirmation writes `<marker_dir>/<split digest>.json` before it reports; a second run on the same
  rows is refused.

### Progress

- A: Freeze written (hashes verified from the file); `experiments/e2elarge/kwhold.freeze.yaml` holds the same values.
- B1 extras: `side`, `used_inputs`, nullable `dev_share`; held-out key; overlap counts printed and refused. **Deviation:**
  code was written before its tests (not red-first); tests `experiments/e2elarge/test_extras_heldout.py`.
- B2 `vlm.stage.request_kinds` (model, schema, both examples, helpers); filter after the per-cluster cut; S7 stage hash
  and `hashed_values` leave a full set out, so no pin moved (no re-pin). Tests `tests/vlm/test_kwhold_request_kinds.py`.
- B3 `src/curation/fit/vlm_confirm.py` (freeze, artifact body digest, one fresh test split, exclusive marker, k/n,
  Wilson, per-level reliability). Tests `tests/fit/test_kwhold_confirm.py`.
- B4 no pre-count existed (greps of `src/curation/vlm`, `cli`); `src/curation/vlm/precount.py` + `compose.s7_inputs_of`
  (factored out of `_route`, same reader). Tests in `test_kwhold_request_kinds.py`.
- Checks: ruff check "All checks passed!"; mypy win32 "Success: no issues found in 6 source files"; `ruff format` applied
  to 9 changed files (tool, not Edit). Test slot: single slot (`max` 1) held by `testhyg2` from 11:28; see Checks.

### Commands for C, D, E (not run; PM/user run them in order)

- **C build** (main root, after merge): export the c-cal S1 content ids, then write the held-out spec and build:
  `python -m experiments.e2elarge export-run --profile runs/kwrefit/kr-cal.yaml --project-root . --run-id kwhold-export --out runs/kwhold/ccal-export`
  (its S1 table gives `content_id`); spec `runs/kwhold/corpus.kwhold.e2elarge.yaml` = `corpus.extras2.e2elarge.yaml` with
  `output_root: data/e2elarge-kh`, `seed: 20261127`, `source.name: calk`, `side: held_out`, `dev_share: null`,
  `used_inputs: [{kind: label_table, path: data/e2elarge-x2/label_table.parquet, column: null}, {kind: label_table, path:
  data/e2elarge-h2/label_table.parquet, column: null}, {kind: content_ids, path: <S1 export file>, column: content_id}]`
  (`data/e2elarge/label_table.parquet` is always read as the base), folder counts PROPOSED for about 2,250 images in
  translated/ambiguous folders; dry plan `python -m experiments.e2elarge plan-extras --spec <spec>`, then
  `python -m experiments.e2elarge build-extras --spec <spec> --out data/e2elarge-kh` (must print `overlap with earlier
  builds: by item id 0, by sha256 0`), then `install-key --built data/e2elarge-kh --side held_out --profile <kh profile>
  --project-root .`.
- **D run:** profile `runs/kwhold/kh.yaml` (kr-cal chain, data root of the fresh mix, `vlm.stage.calibration_use: collect`,
  `vlm.stage.request_kinds: [keyword]`, probe fractions 0, Haiku budget cap 3,000); S1-S6 on the dev GPU (`nvidia-smi`
  before/after, one job); `python -m curation.vlm.precount --profile runs/kwhold/kh.yaml --project-root .` (free; > 3,000
  goes back to the user); 20-request smoke (`vlm.budget_calls` 20, chunk set `kh-smoke`); collection under the cap; ledger
  sum before and after.
- **E confirm once:** `python -m curation.fit.vlm_confirm --profile runs/kwhold/kh-fit.yaml --project-root . --freeze
  experiments/e2elarge/kwhold.freeze.yaml --scenario calk-<held_out suffix> --run-id kwhold-confirm --out
  runs/kwhold/confirm.parquet` (`fit.vlm_runs` names the collection; no `fit.user_verdicts` rows on it). **Do not run:**
  held-out provenance validation is not yet implemented (fix round 1 turn 2).

### Configuration audit

| Value | Path | Validation | Example/profile | Override / refusal test | Class |
|---|---|---|---|---|---|
| side | spec `side` | `v_enum(calibration, held_out)`, required | both extras specs `calibration` | held-out build tests / `test_refusals` `both`, missing-key sweep (`test_extras.py`) | configurable |
| used inputs | spec `used_inputs` | list of `{kind, path, column}`; column null/text by kind; inside project, file; no duplicate; held_out needs one; bad column or hash refused | specs `[]` | `test_the_content_id_input_changes_the_plan` / `test_refusals`, `test_a_missing_column_or_a_bad_hash_is_refused`, `test_hash_reader_property` | configurable |
| dev share | spec `dev_share` | float [0.01, 0.99] on calibration, null on held_out | specs 0.5, 0.25 | existing override / `test_refusals` (0.5 on held_out), `test_a_calibration_side_without_a_dev_share_is_refused` | configurable |
| extras digest | `digest_values` | n/a | n/a | `test_a_calibration_spec_keeps_the_digest_its_builds_carry` | artifact-bound |
| request kinds | `vlm.stage.request_kinds` | model `ListOf(enum, min 1, unique)`, schema; `request_kinds_of` (list, known, distinct, subset only under collect) | both examples, helpers: all three | `test_a_keyword_only_collection_...` / `test_a_bad_value_is_refused`, `test_the_key_left_out_is_refused`, `test_a_subset_is_refused_for_a_deciding_run` | configurable |
| hash stability | `_stage_hash`, `hashed_values` | full set left out | n/a | `test_the_stage_hash_moves_only_for_a_subset`, `test_every_kind_leaves_every_profile_hash...`, unchanged pins | artifact-bound |
| freeze values | `kwhold.freeze.yaml` (8 keys) | `freeze_of`: exact keys, types, ranges, digest pattern, paths inside project | shipped freeze | `test_a_non_default_floor_and_target_reach_the_decision` / `test_a_bad_freeze_value_is_refused`, `test_a_missing_freeze_key_is_refused`, `test_the_shipped_freeze_file_holds_the_frozen_values` | configurable |
| interval | `ground_truth.intervals` (existing) | `CalSettings` | existing | `ci_lower` case of the boundary test | configurable |
| read once | marker `<marker_dir>/<digest>.json` (`open(..., "x")`) | after refusals, before scoring | n/a | `test_a_second_read_...`, `test_a_refusal_writes_no_marker` | safety-bound |
| cut is a level | `prepare` | isotonic level equality | n/a | `test_a_refusal_writes_no_marker` (0.978495) | safety-bound |
| statuses, rules, kinds | `CONFIRMED`..., `RULES`, `KINDS`, `SCHEMA` | n/a | n/a | boundary and insufficient tests | protocol-bound |

### Checks (through `test_slot.py`, `-n 2`; free RAM 13.0 GiB, commit 21.0 GiB)

- Run f1 (12 files: new tests, extras, `test_s7s_settings/queue/probes`, probe pins, `test_t030p3_schedule_profile`,
  `test_t032_fix1_identity`, `test_validation`): **3 failed, 824 passed** (386 s). Pins and validation: green, no re-pin.
  Failures: (1) **real S8 defect** I introduced: `decision/inputs._QueueSettings` (S8's queue rebuild) lacked
  `kinds_filtered` (fixed: always False, S8 rebuilds every kind); (2) pre-count test data asked keyword index 1 of a
  one-keyword concept (fixed); (3) the extras override test compared plans that cannot differ (rewritten: content-id
  hashes reach `read_used_inputs`, absent without the input).
- Rerun f3 of the fixed files + `tests/decision`: **not_run** (slot wait plus run exceeded the 10-minute call; stopped by
  me with no result). Not run at all: the rest of `tests/vlm`, `tests/fit`, `tests/profile`, `experiments/e2elarge`,
  the configs sweep and `test_config_key_effect` (slot held by `testhyg2` ~35 min; step budget spent). Mutants: not_run.
- ruff check "All checks passed!"; ruff format applied, then `--check` "14 files already formatted" (before the last 3
  fix files, which `ruff format` reformatted: "2 files reformatted"); mypy win32 and linux "Success: no issues found in 7
  source files" and in `decision/inputs.py`.

### QA round 1 (finish the checks; head `9c7836b6`)

- Lint on the final bytes (15 changed `.py`): `ruff format --check` "15 files already formatted"; `ruff check` "All
  checks passed!". `tests/profile/test_config_key_effect.py` is absent (only named in `profile/reads.py:5`); the configs
  sweep (`test_canonical_and_cli`, `test_fit_header`) runs inside the sets. Memory: free RAM 11.6 GiB, commit 18.9 GiB.
- Sets split into 8 chunks (`.tmp/T-KWHOLD/chunks.py`, 161 files). c0: 3 failed / 624 passed (`test_kwrefit_exclusions`
  x3, under `-n 2` with 19 other files). Alone, after the wait: `test_kwrefit_exclusions.py` **14 passed** (same bytes):
  an order or worker interaction, cause unproven (T-KWREFIT saw a similar `-n 2`-only failure in a neighbour file).
- Slot: held by `testhyg2` (PID 22780) from 12:25 to about 13:24 (waits of 540+540+540+420+480+330 s,
  `.tmp/T-KWHOLD/wait_slot.py`, read-only); my two queued runs were killed at the background limit before they started.
- Red on parent bytes (QA item 4): scratch copy `.tmp/T-KWHOLD/red/` (0.5 MiB, `red_setup.py`: `experiments/e2elarge` at
  the new test files with `extras.py` and both extras specs at `865781aa`; parent `extras.py` holds none of `_hex`,
  `digest_values`, `overlap_counts`, `HELD_OUT`, grep count 0). **Run: not_run** (slot). By the diff: every test of
  `test_extras_heldout.py` imports `_hex`, `digest_values`, `overlap_counts` from `extras`, absent in the parent, so the
  module fails at collection; and in `test_extras.py` the parent schema has no `side`/`used_inputs`, so `extras_values()`
  (which now holds them) is refused as unknown keys in every spec-building test, and `test_spec_files_load_with_the_new_keys`
  fails on the parent YAML (no `side` key).
- Mutants (QA item 3): harness `.tmp/T-KWHOLD/mutants.py`, 9 mutants (queue filter off; S8 rebuild filtering to
  `keyword`; second read allowed; cut-level check off; subset under adjudicate; hash dropping a subset; S7 hash ignoring a
  subset; used-input ids dropped; overlap refusal off). Run 4 (13:31, through `test_slot.py`): **m2 S8 rebuild KILLED**
  (`test_s7s_probes`), **m3 second read KILLED**, **m1 queue filter KILLED**; **m9 overlap refusal SURVIVED, a harness
  defect, not evidence**: the `exp` copy's tests most likely imported the worktree's `experiments` package, not the
  mutated copy (`test_verify_unique_refuses_an_overlap` must fail on that mutant). m4-m8: not_run (budget).
- c1: **1487 passed** (370 s). c2-c7: **not_run** (the 60-minute slot wait was spent; step budget about 40 used).
- Configuration audit: the rows for `vlm.stage.request_kinds`, `side`, `used_inputs`, `dev_share` and the freeze file
  (above, "Configuration audit") stand; each names its non-default override and refusal tests, all in c0 or c1 or run alone.

### QA round 2 progress

- Turn 3: c5 fix verified with `test_slot.py -- <venv python> -m pytest -p no:cacheprovider -q -n 2 --basetemp=.tmp/bf tests/fit/test_fit_round1.py`: **42 passed**.
  `src/curation/fit/cal_settings.py:108` obtains the stage block at line 125 and reads its calibration fields (e.g. lines 151 and 387-390), never `request_kinds`.
  `src/curation/fit/cal_inputs.py:195` reads committed calls; lines 535-548 pass them to `vlm_rows`. The collection selector is not a fit input, so the sweep's prior assumption was wrong.
- Added `test_earlier_label_table_item_ids_are_excluded`: actual earlier non-gold item IDs must appear in `all_used_ids`, independently of content hashes. m8 scratch copy: **1 failed, 3 passed** (killed); real code: **1 passed**. No runtime or configuration change.
- Controlled c0 reproduction (`-n 2 -p no:randomly`, all c0 files): **627 passed** (438.12 s), `.tmp/T-KWHOLD/c0-turn3.log`. First nine co-scheduled files plus the exclusions file: **399 passed**, `.tmp/T-KWHOLD/c0-half1.log`; other ten plus exclusions: **242 passed**, `.tmp/T-KWHOLD/c0-half2.log`. No traceback was generated in these runs; the original three failures' traceback was not retained. Cause and branch attribution remain **unproven**; no c0 fix made.
- Changed-test checks: `ruff check tests/fit/test_fit_round1.py experiments/e2elarge/test_extras_heldout.py`: **All checks passed!**; `ruff format --check` on those files: **2 files already formatted**.
- Turn 3 scratch roots left because recursive removal was previously rejected by execution policy and was not retried: `.tmp/b0`, `.tmp/bf`, `.tmp/bh1`, `.tmp/bh2` (in addition to the earlier listed roots). Links exist under b0 and bh1; do not follow them. No owned process remains.
- Turn 2: c5 **610 passed, 1 failed** (`test_fit_round1.py::test_every_value_the_settings_read_changes_the_hashed_view[vlm.stage.request_kinds]`, assertion equal views); c6 **418 passed, 1 skipped**; c7 **671 passed, 3 skipped**. All through test slot with `-n 2`, `.tmp/b5`, `.tmp/b6`, `.tmp/b7` respectively. c5 root cause: `cal_values()` gained S7-only `request_kinds`, but the fit sweep treats every helper leaf as read; `CalSettings.from_values` does not read it, and `cal_inputs` consumes stored calls rather than filtering by this setting. Fix and verification pending.
- m6 equivalence: validated request kinds are distinct known members of the three-kind universe. A validated list of length three must therefore equal the full set, making the removed equality test redundant for valid profiles.
- m8: **survived**, 19 passed in 6.15 s on the mutated copy under `.tmp/m8`; its copied `tiny_corpus.py` used a shorter fixture directory to stay within Windows' limit. The test suite does not detect dropping the additional item IDs; coverage of distinct IDs independent of content hashes remains open. The earlier `.tmp/m8` attempt failed at 261 characters before shortening the fixture directory.
- c5 fix: `tests/fit/test_fit_round1.py` excludes the S7-only `vlm.stage.request_kinds` from its fit-settings leaf sweep; the c5 failure is the red measurement. Targeted verification pending.
- c0 controlled reproduction: `test_slot.py -- <venv python> -m pytest -p no:cacheprovider -p no:randomly -q -n 2 --basetemp=.tmp/b0 <chunk0.txt files>`, output `.tmp/T-KWHOLD/c0-round2.log`: **not_run**, stopped while waiting when the step budget was spent; last holder `testhyg2`, PID 30340. No new traceback or cause; bisection **not_run**. Targeted verification of the c5 test fix **not_run** for the same budget limit.
- Cleanup pending: prior recursive removal was rejected by execution policy, so it was not retried. Exact remaining scratch roots: `.tmp/T-KWHOLD/b2`, `.tmp/T-KWHOLD/b3`, `.tmp/T-KWHOLD/b4`, `.tmp/b5`, `.tmp/b6`, `.tmp/b7`; b4 and b7 contain test-created links, which must be removed without following them before recursive cleanup. The small cited logs and harness remain under `.tmp/T-KWHOLD/`. No process started by this turn remains running.
- In progress: slot-limited checks. The 161 listed test files still exist and no new test files appear in the five chunk trees; no regeneration needed. `curation` import origin is this worktree's `src/curation/__init__.py`.
- The mutant harness now puts the experiment copy first in pytest's `pythonpath` and `PYTHONPATH`, retaining the copy as rootdir. Red-copy test queued behind slot holder `agydeny` PID 29956; no test result yet. R-004, R-007, R-030, R-031.
- Parent red: `test_slot.py -- python -m pytest -p no:cacheprovider -q -o "pythonpath=.tmp/T-KWHOLD/red src tests" --rootdir .tmp/T-KWHOLD/red --basetemp=.tmp/T-KWHOLD/br .tmp/T-KWHOLD/red/experiments/e2elarge/test_extras_heldout.py`: **1 collection error** importing missing `_hex` from the parent copy, as expected. An initial run lacked `tests` on the path and failed on `scratch_dirs` (invalid setup).
- Mutants via `.tmp/T-KWHOLD/mutants.py`: m4 **killed** (1 failed, 4 passed); m5 **killed** (1 failed, 10 passed); m6 **survived** (14 passed): removing the set equality changes only invalid length-three inputs because valid lists are unique and contain known kinds; m7 **killed** (1 failed, 2 passed); m9 **killed** (1 failed). m8 **invalid**: its fixture's copied project root exceeds Windows path limit (269 > 259); details in `.tmp/T-KWHOLD/m8_used_input_ids_dropped.log`. The harness was corrected for copied test helper imports and stale m4/m7 text; it no longer counts collection errors as kills.
- Chunk commands: project venv `python -B tools/agent-workflow/test_slot.py -- <venv python> -m pytest -p no:cacheprovider -q -n 2 --basetemp=.tmp/T-KWHOLD/b<N> <chunkN.txt files>`, with worktree `src` in `PYTHONPATH` and `TEMP`/`TMP` under `.tmp/T-KWHOLD`. Unit results: c2 **541 passed** (141.92 s); c3 **484 passed, 2 skipped** (130.18 s); c4 **683 passed** (201.39 s). c5-c7 **not_run** (step budget). Initial c0 failure traceback was not retained; controlled interaction measurement **not_run** (step budget), cause unproven.
- Cleanup: removal of b2 and b3 was denied by the execution policy; b4 contains a test-created reparse point (`popen-gw1/test_the_ground_truth_output_r0/project/gt_link`) and was left untouched. No test process remains running. The existing Git status reports deletion of a tracked file under the denied secrets path; it was not accessed or changed by this QA.
- Configuration audit: no runtime or tracked test changes in round 2; existing row-by-row audit above stands without new evidence for c5-c7. Lint from round 1: `ruff check` **All checks passed!**, `ruff format --check` **15 files already formatted**; not repeated.
- **Current status:** TESTING; branch is not ready for review. **What was already done:** c2-c4, parent red, m4-m7/m9 as above. **What the next agent must do:** c5-c7, m8 with a shorter fixture root, diagnose c0 with a measured reproduction, and dispose of owned scratch safely. **What must not be repeated:** passing chunks, lint, killed mutants, parent red, or the invalid long-path m8 fixture.

### Labels (QA round 1)

- **Current status:** lint clean on the final bytes; c0 (624 passed, 3 failed only under `-n 2`, 14 passed alone) and c1
  (1487 passed) run; c2-c7 not_run; 3 of 4 mutants killed, the 4th an invalid harness run.
- **What was already done:** chunk lists (`.tmp/T-KWHOLD/chunk0..7.txt`), runners, the red copy and the mutant harness.
- **What the next agent must do:** run `runmany.sh 2 3 4 5 6 7` when a slot is free; fix the `exp` branch of
  `mutants.py` (run from the copy with `--rootdir` and the copy first on `sys.path`) and run m9, m8, m4-m7; run the red
  copy's `test_extras_heldout.py`; read the `-n 2` interaction of `test_kwrefit_exclusions`.
- **What must not be repeated:** lint, c0, c1, the alone run of `test_kwrefit_exclusions`, m1-m3.

### Labels (steps A-B)

- **Current status:** A done; B built (4 pieces), lint and mypy clean; tests: see Checks below. No build, stage, GPU,
  VLM, network or paid call ran; nothing is running.
- **What was already done:** freeze (hashes from the file), the four code pieces with tests, audit, the C/D/E commands.
- **What the next agent must do:** fresh review of the delta (high-risk: evidence binding); then C, D, E in order.
- **What must not be repeated:** reading the kwrefit test split again; recomputing the freeze hashes (cited above).

## Noticed, not done

- The kr-cal profile chain lacks `vlm.stage.request_kinds` now required; any reuse (C/D) must add it (all three or
  `[keyword]` under collect).
- `docs/stages/S7-vlm.md`, `contracts/README.md`, `docs/implementation-notes.md`: docs at acceptance (decision 13 rule).
- The "5 kwfix scenarios" list includes `calxb-cal`; the main e2elarge cal side holds 4 sources. No action.
- The `calx` build (`data/e2elarge-x`) no longer exists on disk; its item ids are unknown (hash check covers it only if the files survive in a data root). Unverified.
- `tasks/STATUS.md` and the DECISIONS_INDEX rows 87/88 are in the archive (`tasks/archive/DECISIONS_INDEX-2026-11-15.md`); the live index has no row for 88's current total.

### Worker completion — turn 3 (historical)

- [x] **Changes** — Turn 3 adds held-out label-table and installed-key digest bindings, build-record and item/hash checks, and refusal of the unbuilt sentinels; historical exclusion verification is still missing.
- [x] **Checks** — Focused confirmation tests 56 passed; configs sweep 155 passed; earlier combined key-effect run 96 passed; three scratch mutants killed; scoped Ruff, format, mypy and diff checks passed.
- [x] **Cleanup** — No owned process remains; scratch roots remain as listed below because the available cleanup helper scans entries prohibited by the assignment.
- [x] **Remaining** — F1 remains open: enforce the frozen exclusion list and bind the direct in-memory path; complete the configuration audit and tests. Do not use confirmation.

### Fix round 1 turn 3 configuration impact

#### Fix round 1 completion: root cause (S31)

Historical exclusions and the in-memory bypass share one root cause: provenance verification was placed in the CLI wrapper instead of a single mandatory scoring entry. The CLI `main` reaches `score` at `src/curation/fit/vlm_confirm.py:381,434`; direct callers reach it through `confirm_once` at `src/curation/fit/vlm_confirm.py:330,339` (including `tests/fit/test_kwhold_confirm.py:92`); `score` itself is also callable at `src/curation/fit/vlm_confirm.py:307`. These line numbers describe the starting revision `8c387868`.

#### Completion configuration impact

The freeze must name the main, x2, h2 label-table paths and digests, c-cal storage profile and source IDs and a content-set digest, and the unavailable calx source and reason. All are required validated run-layer configuration; the shipped digests remain `fit_from_build`. Held-out build/key paths and digests, scenario, interval, marker and report paths remain as previously audited. No provider, model selection, device, budget, inference, retry, network or lifecycle setting changes. The result must retain the unavailable-source reason. Plan: (1) establish coverage and identity evidence (in progress); (2) enforce common verification before answer access; (3) verify focused tests, audit, mutants and static checks.

#### Research evidence — completion

| Question | Source at 8c387868 | Read | Finding | Class |
|---|---|---|---|---|
| Historical table hashes | `experiments/e2elarge/extras.py:264-291,641-645` | raw | Label tables store SHA-256; main includes gold-copy hashes. | source-verified |
| S1 content | `src/curation/fit/inputs.py:347-357` | raw | `_read_files` reads the current committed files table, and refuses missing or stale decode state. | source-verified |
| Key binding | `experiments/e2elarge/install.py:115-130`, `experiments/e2elarge/extras.py:493-503` | raw | The canonical key digest includes files, labels, scenario and report; key files include original item ID and byte hash. | source-verified |
| Scored identity | `src/curation/fit/pairs.py:557-573` | raw | VLM rows carry source and content ID, not original source item ID. | source-verified |
| Missing calx coverage | `tasks/active/T-KWHOLD.md:20,135-137,323-324`; `experiments/e2elarge/corpus.extras.e2elarge.yaml:5-9` | raw | The original build is absent; records claim decoded coverage but explicitly say hash coverage is unverified, so complete coverage is not proven. | documented; coverage assumption unverified |
| Entrypoints | `src/curation/fit/vlm_confirm.py:203-251,307-339,381-438` | raw | The CLI verifies build/key before loading answers; direct `confirm_once` bypasses those checks. | source-verified |

- Progress: completed the S31 trace and source inventory. No export table is required for S1; calx needs explicit unavailable-source treatment until coverage is proved. Next: implement and test a shared pre-answer verification path.

#### Completion worker results

## Completion report

#### Fix round 1 completion — turn 2 (R-001, R-004, R-006, R-007, R-030, R-031)

- **Implementation:** `confirm_once` calls `verify_provenance` before inspecting a supplied sequence or invoking the CLI's answer loader. It verifies held-out table bytes, build records, scenario, installed key digest and item membership; hashes each historical label table and c-cal's current S1 content IDs; rejects overlaps; reserves the cohort; checks returned row identities; then scores. The result includes `exclusions_unavailable`. CLI freeze/profile paths must resolve under the project root and scenario/run ID must be nonempty. The old Step C `export-run` instruction above is superseded for confirmation: no S1 export table is used; the original calx build is unavailable and its complete hash coverage is unproven.
- **Freeze:** `kwhold.freeze.yaml` names main, x2, h2 and c-cal with `fit_from_build` digests, and lists `calx` under `exclusions_unavailable` with its reason. No sentinel was filled. Step C must calculate table digests from raw bytes and c-cal's digest from UTF-8 JSON of sorted, unique non-null S1 `content_id` values with `ensure_ascii=False` and separators `(',', ':')`.
- **Tests (unit/mock_contract):** red-first direct nonexistent-build test failed (`DID NOT RAISE`). Combined slot run of `tests/fit/test_kwhold_confirm.py tests/vlm/test_kwhold_request_kinds.py tests/profile/test_config_key_effect.py tests/profile/test_canonical_and_cli.py tests/profile/test_examples_and_modes.py tests/fit/test_fit_header.py tests/fit/test_fit_profile.py`: **270 passed**. After CLI validation and additional tests, the entire confirmation file passed **96**; the subsequent per-source exclusion delta passed **10**. The separate eight calibration-key override tests passed. These are synthetic tests and labelled doubles, not live confirmation. All pytest commands used `python -B tools/agent-workflow/test_slot.py -- <venv python> -m pytest -p no:cacheprovider -q -n 2 --basetemp <worktree>/.tmp/codex-run/kwhfix2-1c3b1878a1/tmp/<name>` with project venv, worktree `PYTHONPATH`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1` and task-local `TEMP`/`TMP`. Basetemps: `red2`, `green2`, `sweep3`, `keytests2`, `final3`, `sourcefinal`. `sweep2` collected no tests because two test paths were wrong; corrected in `sweep3`. A redundant queued `final2` was interrupted before it ran.
- **Mutants (unit, scratch):** deleting the build byte digest, key item comparison, or historical-overlap rejection each caused its respective direct provenance test to fail (`DID NOT RAISE`): **3 killed**. Each used test-slot pytest `-n 2`, plugin `-p kwh_mutant`, selector `test_direct_confirmation_verifies_sources_before_answers[build|key|excluded]` in three separate commands and basetemps `mutbuild`, `mutkey`, `mutexcluded`. Import-origin output named the corresponding `.tmp/codex-run/kwhfix2-1c3b1878a1/tmp/mutant_{build,key,excluded}.py` scratch file. The first mutant-creation attempt stopped on a non-unique search string; the corrected scratch script generated all three.
- **Static:** `python -m ruff check src/curation/fit/vlm_confirm.py tests/fit/test_kwhold_confirm.py`: `All checks passed!`; `python -m ruff format --check` on those files: `2 files already formatted`; `python -m mypy --cache-dir <task tmp>/mypy2` on them: `Success: no issues found in 2 source files`. These outputs preceded the final per-source test-only delta; rerun status is recorded below. `git diff --check` passed before the final task-file edits.
- **Final delta checks:** source-exclusion synthetic tests passed **10** again with basetemp `sourcefinal2`. Final ruff check: `All checks passed!`; final format check: `2 files already formatted`; final mypy: `Success: no issues found in 2 source files`. An intermediate mypy run found `dict.get` receiving `str | None`; fixed by using an empty lookup key and reran the affected tests. Scoped `git diff --check` passed.
- **Importers and pins:** the only test importing the changed runtime module is `tests/fit/test_kwhold_confirm.py` (PowerShell search of `tests/**/*.py`). Filename search found no `test_evidence_hash_scopes` or `test_json_depth`; no changed source was found in a digest-pin suite. No build, held-out answer, GPU, VLM, network or paid call was used.

##### Configuration audit — completion (supersedes open rows above)

All freeze examples are in `experiments/e2elarge/kwhold.freeze.yaml`; synthetic overrides and refusals below are in `tests/fit/test_kwhold_confirm.py` unless otherwise stated. `missing` means `test_a_missing_freeze_key_is_refused`; `invalid` means `test_a_bad_freeze_value_is_refused`.

| Value | Validation | Override / refusal test | Class |
|---|---|---|---|
| `artifact` | contained path; file required | `test_artifact_path_digest_cut_and_marker_overrides` / invalid | configurable |
| `artifact_sha256` | digest shape, matching parsed body | `test_artifact_path_digest_cut_and_marker_overrides` / `test_an_artifact_of_another_digest_is_refused` | configurable |
| `request_kind` | known kind and calibration key equality | `test_calibration_key_fields_override_and_refuse_mismatch` / invalid | configurable |
| `cut` | (0,1], frozen isotonic level | `test_artifact_path_digest_cut_and_marker_overrides` / `test_a_refusal_writes_no_marker` | configurable |
| `precision_min` | (0,1] | `test_a_non_default_floor_and_target_reach_the_decision` / invalid | configurable |
| `confirm` | enum | `test_the_point_estimate_rule_decides_at_the_boundary` / invalid | configurable |
| `min_rows_at_cut` | positive integer | `test_a_non_default_floor_and_target_reach_the_decision` / invalid | configurable |
| `marker_dir` | contained path; exclusive create | `test_artifact_path_digest_cut_and_marker_overrides` / invalid and `test_a_second_read_of_the_frozen_cohort_is_refused_even_after_rows_change` | configurable / safety-bound |
| `calibration_key.scoring_mode` | nonempty, exact entry | `test_calibration_key_fields_override_and_refuse_mismatch` / mismatch in same test | configurable |
| `calibration_key.provider` | nonempty, exact entry | same key-fields test / mismatch in same test | configurable |
| `calibration_key.model_id` | nonempty, exact entry | same key-fields test / mismatch in same test | configurable |
| `calibration_key.model_revision` | null or nonempty, exact entry | same key-fields test / mismatch in same test | configurable |
| `calibration_key.prompt_id` | nonempty, exact entry | same key-fields test / mismatch in same test | configurable |
| `calibration_key.image_max_side` | null or positive integer, exact entry | same key-fields test / mismatch in same test | configurable |
| `calibration_key.image_source` | nonempty, exact entry | same key-fields test / mismatch in same test | configurable |
| `calibration_key.request_kind` | matches kind and exact entry | same key-fields test / mismatch in same test | configurable |
| `interval_method` | supported; equals profile | `test_interval_override_and_invalid_freeze_values` / `test_confirmation_refuses_intervals_other_than_the_freeze`, missing | configurable |
| `interval_confidence` | (0,1); equals profile | same interval tests / missing | configurable |
| `heldout_label_table` | contained path, real table and build records | `test_direct_confirmation_verifies_sources_before_answers` / `test_heldout_table_without_build_record_is_refused`, invalid | configurable |
| `heldout_build_sha256` | sentinel or digest; sentinel and mismatch refused | direct provenance test / `test_each_exclusion_sentinel_refuses_before_build_read`, `test_unbuilt_frozen_cohort_is_refused_before_any_input_is_opened`, invalid | configurable |
| `heldout_key_sha256` | sentinel or digest; digest and item set bound | direct provenance test / `test_installed_key_must_match_frozen_digest_and_build_items`, invalid | configurable |
| `exclusion_tables.main.path/sha256` | required contained file and byte digest | direct provenance test `excluded_main` / `table_digest`, `test_exclusion_configuration_refuses_bad_values`, missing, `test_each_exclusion_sentinel_refuses_before_build_read` | configurable |
| `exclusion_tables.x2.path/sha256` | same | direct provenance test `excluded` / same refusals | configurable |
| `exclusion_tables.h2.path/sha256` | same | direct provenance test `excluded_h2` / same refusals | configurable |
| `exclusion_ccal.profile` | contained profile | direct provenance test / `test_exclusion_configuration_refuses_bad_values`, missing | configurable |
| `exclusion_ccal.scenarios` | nonempty distinct source IDs, `_read_files` must find each | direct provenance test / `test_exclusion_configuration_refuses_bad_values` | configurable |
| `exclusion_ccal.sha256` | canonical set digest; sentinel refused | direct provenance test `excluded_ccal` / `ccal`, `test_each_exclusion_sentinel_refuses_before_build_read` | configurable |
| `exclusions_unavailable` | required calx reason, nonempty strings; included in result | direct provenance test reads Parquet / `test_exclusion_configuration_refuses_bad_values`, missing | configurable |
| `--profile` | contained; profile loader validates | `test_second_cli_read_is_refused_before_loading_changed_rows` / `test_cli_refuses_invalid_identity_or_input_path` | configurable |
| `--project-root` | resolved root for contained paths | CLI tests use synthetic root / `test_cli_refuses_invalid_identity_or_input_path`, `test_cli_refuses_invalid_or_existing_output` | configurable |
| `--freeze` | contained; exact mapping and digests | `test_the_shipped_freeze_file_holds_the_frozen_values` / `test_cli_refuses_invalid_identity_or_input_path`, missing | configurable |
| `--scenario` | exactly one nonempty ID, matches build | direct provenance test / `test_build_identity_refuses_changed_bytes_and_non_held_out_rows`, `test_cli_refuses_invalid_identity_or_input_path` | configurable |
| `--run-id` | nonempty; propagated to result | `test_second_cli_read_is_refused_before_loading_changed_rows` / `test_cli_refuses_invalid_identity_or_input_path` | configurable |
| `--out` | contained, parquet, both outputs absent | `test_second_cli_read_is_refused_before_loading_changed_rows` / `test_cli_refuses_invalid_or_existing_output` | configurable |
| historical labels and content IDs | SHA-256 format; all key/build hashes compared before answers | direct provenance test per source / malformed exclusion values and changed digest tests | safety-bound |
| `main`, `x2`, `h2`, `calx`, JSON digest encoding, marker name, report column | frozen source/schema and digest identity | source tests and report Parquet test | artifact-bound / protocol-bound |

- **Current status:** REVIEWING; implementation and unit verification complete, independent review remains.
- **What was already done:** shared provenance verification, fail-closed source digests, explicit calx limitation, tests and three killed mutants above.
- **What the next agent must do:** review the complete diff and configuration audit; after approval perform step C and bind the sentinel digests, using the c-cal content-set algorithm above.
- **What must not be repeated:** do not treat synthetic doubles as live evidence, read held-out answers, run a GPU or paid VLM call, or silently assert calx coverage.

##### Previous worker turn (historical; superseded by completion above)

- Turn 2 progress: the direct-call regression failed red (`1 failed`: nonexistent build accepted). Shared verification and sentinel-backed exclusion configuration are being implemented; next is synthetic provenance integration and the named verification sets.
- Turn 2 progress: source gate, lazy CLI loader, frozen label-table and c-cal content digests, and calx unavailability were added. Synthetic source-gate tests passed in the initial 62-test confirmation run; expanded tests and the combined requested sweep are in progress. C-cal digest is SHA-256 over compact UTF-8 JSON of sorted distinct `content_id` strings; label-table digests cover raw Parquet bytes.

## Worker completion

- [x] **Changes:** Bound question coverage, reservation identity and build item IDs; guarded scoring and correction inputs; checked calx absence and wrapped provenance errors.
- [x] **Checks:** Final confirmation suite 119 passed; the broader sweep's two Windows path-length failures passed in the shorter-path rerun; four mutants killed. Static results and full evidence are in the fix-round report below.
- [x] **Cleanup:** This turn's completed test and mutation scratch was removed; prior-turn scratch remains as recorded. No owned test process remains and no Git write was made.
- [x] **Remaining:** Independent review and future authorized question collection and sentinel binding; no held-out build or answers were read. Complete calx coverage remains unproven and disclosed.

#### Superseded turn records

The historical turn records below, through the next Handoff, are superseded by the [fix round 2 report](#fix-round-2-r-001-r-004-r-006-r-007-r-030-r-031); their open and not-run labels describe earlier bytes only.

- **Work completed:** documented S31 root cause, every scoring entry point, configuration impact and source evidence above. No runtime, freeze or test file changed. The proposed calx coverage is not established by the surviving cited records; the explicit unavailable-source/reason case applies unless later evidence proves coverage.
- **Result and evidence (unit):** with `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=<worktree>/src`, and `TEMP`/`TMP=<worktree>/.tmp/codex-run/kwhfix2-1c3b1878a1/tmp`, the project venv ran `python -B tools/agent-workflow/test_slot.py -- <venv python> -m pytest -p no:cacheprovider -q -n 2 --basetemp <TEMP>/confirm-probe tests/fit/test_kwhold_confirm.py::test_confirmation_uses_s7_cut_tolerance`: **1 passed**. This synthetic test confirms `confirm_once` currently scores without a real build; it is not a fix. Package origin was verified as `<worktree>/src/curation/__init__.py`. `git diff --check -- tasks/active/T-KWHOLD.md` passed. An earlier command with a malformed basetemp was interrupted while waiting for a slot and did not run pytest.
- **Research searches:** PowerShell filename search found neither `test_evidence_hash_scopes` nor `test_json_depth` under `tests`; search of Python files found the direct importer `tests/fit/test_kwhold_confirm.py` only. `rg` was unavailable. No changed runtime module requires a digest-pin run in this turn.
- **Configuration audit:** no runtime configuration was changed in this turn. The preceding fix-round audit and turn-3 rows remain open; no override/refusal claims were added. Historical exclusion bindings, shared verification and the unavailable-source result column remain unimplemented.
- **Not run:** requested implementation, full named suites, configuration sweep, mutants, ruff, format, mypy and row-by-row closure; no held-out build or answers, GPU, VLM, network or paid call. This is not an acceptance handoff.
- **Cleanup:** the owned `<worktree>/.tmp/codex-run/kwhfix2-1c3b1878a1/tmp/confirm-probe` remains. Its resolved path was checked and its contents inspected for reparse points; `Remove-Item -LiteralPath ... -Recurse -Force` was rejected by policy, and was not retried. No owned test process remains. No Git write.
- **Current status:** IMPLEMENTING; F1 and F7 are open.
- **What was already done:** prior worker's F2–F10 work and focused evidence remain as recorded; S31 and source research for this turn are above.
- **What the next agent must do:** implement and test the shared provenance gate, all frozen historical sources and explicit calx unavailability; complete every configuration audit row, requested tests, mutations and static checks; arrange cleanup of the cited scratch directory.
- **What must not be repeated:** do not treat the passing synthetic test as safety evidence, fill a real digest, build the held-out set or read held-out answers before the gate is fixed and reviewed.

- Build label-table path and digest, installed key identity, and exclusion evidence are confirmation freeze inputs; paths must be project-contained and digest sentinels must refuse scoring. The build has not happened, so the shipped freeze cannot contain an actual digest. `VlmRow` holds source ID, relative path and content hash, not original item ID; `extras.key_rows` records original item ID and hash in `source_relative_path` and `sha256` for binding. No model, device, provider, network, resource, retry or lifecycle configuration is added. Audit each added freeze field and test overrides and refusals before handoff.
- Plan: red-first provenance and sentinel regressions; bind the full held-out identity and historical exclusions before answer loading; run the named scoped tests, configuration sweep and mutations. In progress: research and red tests.

| Turn 3 value | Validated freeze path | Example | Override / refusal evidence | Class |
|---|---|---|---|---|
| held-out label table | `heldout_label_table`: nonempty project-contained path | `data/e2elarge-kh/label_table.parquet` | `test_build_identity_refuses_changed_bytes_and_non_held_out_rows` / `test_a_bad_freeze_value_is_refused`, `test_a_missing_freeze_key_is_refused` | configurable; full CLI override not_run |
| build table digest | `heldout_build_sha256`: `fit_from_build` or SHA-256; sentinel refused by confirmation | `fit_from_build` pending C | `test_build_identity_refuses_changed_bytes_and_non_held_out_rows` / `test_unbuilt_frozen_cohort_is_refused_before_any_input_is_opened`, `test_a_bad_freeze_value_is_refused`, `test_a_missing_freeze_key_is_refused` | configurable; full CLI override not_run |
| installed key digest | `heldout_key_sha256`: `fit_from_build` or SHA-256; sentinel refused by confirmation | `fit_from_build` pending C | `test_installed_key_must_match_frozen_digest_and_build_items` / `test_a_bad_freeze_value_is_refused`, `test_a_missing_freeze_key_is_refused` | configurable; full CLI override not_run |
| historical exclusions | no binding implemented | required by Freeze section | not_run: the absent calx label table and c-cal S1 source require verified coverage | defect |

#### Turn 3 result and handoff

- **Changes:** `vlm_confirm.py` validates the frozen table digest, held-out split, scenario and build state/report; reserves using the build digest and sorted original item IDs; checks installed key digest and item/hash membership before answer loading; checks returned VLM source/hash membership before scoring. The freeze has project-contained label-table path and `fit_from_build` build/key digests. `confirm_once` refuses those sentinels as well. Tests cover the missing build, changed table, wrong split/scenario/key/items and input ordering. The frozen cut and calibration digest were not changed.
- **Source evidence:** `extras.py:493-503` gives each key file its original item ID and byte hash. `extras.py:455-487` supplies source ID, split, config hash, item ID and file hash in the label table. `install.py:115-130` defines the installed-key digest. `pairs.py:557-573` shows a scored row has source ID and content ID but no original item ID; matching both the key's item/hash set to the build and a scored row's source/hash is necessary. `tasks/active/T-KWHOLD.md` Freeze names the old main, x2, h2 and c-cal data exclusions; `data/e2elarge-x` is absent. The c-cal S1 content can be read from its existing storage without requiring an exported S1 table (`fit/inputs.py:_read_files`), but this turn did not implement or verify that exclusion path.
- **Checks (unit):** new provenance tests failed red on the prior bytes; `test_kwhold_confirm.py` **56 passed** after changes. `test_canonical_and_cli.py test_examples_and_modes.py test_fit_header.py test_fit_profile.py` **155 passed** (configs sweep). Earlier combined `test_kwhold_confirm.py test_kwhold_request_kinds.py test_config_key_effect.py` **96 passed**, before the later build-record and ordering changes. Direct importer list for this turn's changed module: `tests/fit/test_kwhold_confirm.py`. Three targeted mutants on a scratch source snapshot: removing held-out side check, removing key digest check, and removing interval matching each killed (1 failed, 2 passed per mutant; unmutated probes 3 passed); probe tests and snapshot are `.tmp/codex-run/kwhfix1-c7053b34c3/tmp/test_mutants.py` and `vlm_confirm_mutant_source.py`. Scoped `ruff check`: `All checks passed!`; `ruff format --check`: `2 files already formatted`; mypy: `Success: no issues found in 2 source files`; `git diff --check` passed.
- **Open defects:** no frozen historical exclusion list is checked; a non-sentinel freeze can still score an overlapping historical item. `confirm_once` with non-sentinel values bypasses the CLI build/key verification. The audit above and the prior audit still have untested override/refusal rows. These are acceptance blockers; the frozen sentinel is a fail-closed safeguard for the unbuilt set, not completion of F1. No held-out confirmation was run. Full suite, GPU, build, VLM, network and paid calls were outside scope.
- **Current status:** IMPLEMENTING; F1 remains open. **What was already done:** source identity and installed-key checks and verification above. **What the next agent must do:** bind and verify all four frozen historical exclusion sources, including c-cal's existing S1 data without depending on an export table; protect the in-memory scoring entry; complete the configuration audit and test the integrated path. **What must not be repeated:** do not fill either sentinel or read fresh answers until that path is fixed and reviewed.
- **Cleanup:** this turn's basetemps `.tmp/ke`, `.tmp/kg3`, `.tmp/ki3`, `.tmp/kj3`, `.tmp/kk3`, `.tmp/kl3`, `.tmp/km3`, `.tmp/kn3`, `.tmp/ko3`, `.tmp/kp3`, `.tmp/kq3`, `.tmp/kr3`, `.tmp/ks3` remain, as do the two cited small mutation-probe files. The cleanup helper scans entries forbidden by the assignment, so no recursive cleanup was attempted. No owned process remains. Scoped Git status lists only `kwhold.freeze.yaml`, `vlm_confirm.py`, `test_kwhold_confirm.py` and this task file modified; no Git write occurred.

### Fix round 1 — root causes and configuration impact (R-001, R-004, R-006, R-007, R-030, R-031)

- Turn 2 configuration impact: any cohort identity, held-out build and exclusion inputs must be explicit freeze values, validated against the completed build; marker location remains `marker_dir`. Interval method/confidence are bound by the freeze; output paths are CLI values. Precount uses existing validated backend retry configuration. No device, model selection, endpoint or lifecycle setting changes. Plan: provenance and reservation; columnar output and interval; precount; focused and class verification. In progress: provenance evidence.
- Turn 2 progress: planned `export-run` does not export S1 content IDs (`experiments/e2elarge/run_score.py:export_run`); `StorageFlagInputs.load().content_ids` reads S1 feature IDs, but export coverage and exclusion binding remain unimplemented. Added an exclusive freeze-wide CLI reservation before the input store: red test failed on the old behavior, then `tests/fit/test_kwhold_confirm.py` passed 38 tests. Reservation is a conservative partial F2 mitigation; provenance and the public in-memory confirmation path remain open.
- Turn 2 further progress: red tests for Parquet output and interval mismatch failed before their fixes; aggregate and reliability tables now write as Parquet, and freeze interval values are checked before the CLI reserves. Confirmation suite passed 41 tests before the latest interval override test. F1, the callable-path read-once gap, the full F7 audit, and F10 remain open.

- Evidence identity was inferred after answer loading instead of binding a verified held-out cohort before any read (F1–F3); audit the builder's historical hashes, provenance, scenario selection, input roots and reservation together.
- Confirmation duplicated S7 artifact parsing, key binding and scoring instead of using its validated entry and cut predicate (F5, F8, F9); audit every entry and threshold path together.
- Correction filtering occurs before the uncorrected guard (F4); audit all verdict and exclusion inputs before row construction.
- Output and configuration contracts were incompletely carried through (F6, F7); audit each freeze field, interval settings and result table separately. Precount collapses request identity across kinds and omits attempt accounting (F10).
- Configuration impact: confirmation freeze `artifact`, `artifact_sha256`, `request_kind`, `cut`, `precision_min`, `confirm`, `min_rows_at_cut`, `marker_dir` (`Freeze`/`freeze_of`, `experiments/e2elarge/kwhold.freeze.yaml`); calibration key and cohort identity require explicit validated bindings. Interval method/confidence come from `CalSettings` and profile; output path is CLI validated. Historical exclusions come from extras `used_inputs` and main label table; precount retries come from backend settings. No model, provider, GPU, deployment, timeout or lifecycle setting is newly selected; model and provider are identity fields only. Audit rows and named override/refusal tests remain required before acceptance.
- Plan: (1) audit data provenance and add red tests; (2) fix shared causes using existing S7 APIs; (3) run scoped slot-limited tests, mutation and static checks, then complete the audit and handoff. In progress: provenance audit.
- Progress: red tests demonstrated F3, F4, F5, F8 and missing key binding F9; historical hashes, S7 parser/scoring, exact key and pre-load correction refusal patched. F1/F2 cohort provenance and reservation, F6/F7 outputs/audit, F10 precount remain; confirmation is not safe to run. Next: scoped verification and handoff of the incomplete patch.

#### Configuration audit — fix round 1 (incomplete; not acceptance)

| Operational value | Validation and example | Override / refusal evidence | Class |
|---|---|---|---|
| artifact path | `freeze_of`, project-contained; shipped freeze | existing missing/path tests; override not verified | configurable, open |
| artifact digest | `freeze_of` pattern and S7 parser; shipped freeze | changed artifact refusal test; successful override not separately verified | configurable, open |
| request kind | `freeze_of` known kind and key agreement; shipped freeze | invalid test; successful override not verified | configurable, open |
| cut | `freeze_of` share, isotonic level; shipped freeze | invalid and level refusal tests; successful override not verified | configurable, open |
| precision target | `freeze_of` share; shipped freeze | `test_a_non_default_floor_and_target_reach_the_decision` / invalid test | configurable |
| decision rule | `freeze_of` enum; shipped freeze | boundary test exercises `ci_lower`; invalid test | configurable |
| row floor | `freeze_of` positive integer; shipped freeze | non-default target test / invalid test | configurable |
| marker directory | `freeze_of` contained path; shipped freeze | path invalid test; override not verified; identity unsafe (F2) | configurable, defect |
| calibration key: scoring mode | `freeze_of` nonempty text and exact S7 entry; shipped freeze | alternate key refusal; successful override not verified | configurable, open |
| calibration key: provider | same | successful override and refusal not separately verified | configurable, open |
| calibration key: model id | same | successful override and refusal not separately verified | configurable, open |
| calibration key: model revision | nullable nonempty text and exact entry | successful override and refusal not separately verified | configurable, open |
| calibration key: prompt id | nonempty text and exact entry | alternate prompt refused; successful override not verified | configurable, open |
| calibration key: image max side | null or positive integer and exact entry | successful override and refusal not separately verified | configurable, open |
| calibration key: image source | nonempty text and exact entry | successful override and refusal not separately verified | configurable, open |
| calibration key: request kind | nonempty text, equality to request kind and exact entry | successful override and refusal not separately verified | configurable, open |
| interval method and confidence | existing `ground_truth.intervals`, `CalSettings`; shipped profile does not bind promised Wilson 95% | F7 remains open | configurable, defect |
| correction inputs | existing verdict/exclusion paths; refused for confirmation before input load | new parameterized refusal test; acceptance without tables covered by prior tests | safety-bound |
| historical hash, map parser and threshold | label-table hashes, S7 `parse_calibration`, `Entry.apply`, `at_or_above` | focused regressions; mutation tests not_run | artifact-bound / protocol-bound |

#### Turn 2 audit delta (incomplete)

| Operational value | Validated path | Validation | Example | Override / refusal | Class |
|---|---|---|---|---|---|
| interval method | `Freeze.interval_method` | one of `fit.intervals.METHODS`; must equal profile | `kwhold.freeze.yaml`: wilson | `test_interval_override_and_invalid_freeze_values` / `test_confirmation_refuses_intervals_other_than_the_freeze`, `test_a_missing_freeze_key_is_refused` | configurable |
| interval confidence | `Freeze.interval_confidence` | finite number in (0, 1); must equal profile | `kwhold.freeze.yaml`: 0.95 | `test_interval_override_and_invalid_freeze_values` / `test_confirmation_refuses_intervals_other_than_the_freeze`, `test_a_missing_freeze_key_is_refused` | configurable |
| report output | `--out` | project-contained `.parquet`, both paths must not exist | Step E command above | `test_confirmation_persists_metric_and_reliability_as_parquet`; refusal and path override tests not_run | configurable, open |
| reservation marker | freeze `marker_dir` | exclusive create before CLI input store; one reservation per directory | shipped freeze | `test_second_cli_read_is_refused_before_loading_changed_rows`, `test_in_memory_confirmation_refuses_changed_answers_of_reserved_cohort`; unbound provenance remains F1 | safety-bound, open |
| attempt ceiling | existing `vlm.budget_calls` and backend retries | sum of validated budgets, zero if no pending asks; retries separately shown | existing profiles | `test_precount_reports_each_kind_when_ask_keys_collide_and_retry_bound`; retry override/refusal not_run | configurable, open |

- Turn 2 class evidence: `tests/fit/test_kwhold_confirm.py` and `tests/vlm/test_kwhold_request_kinds.py` directly import the two changed runtime modules. `experiments/e2elarge/test_extras.py`, `test_extras_fingerprint.py`, `test_extras_heldout.py` import the earlier changed extras module and were run in turn 1. The profile key-effect suite is `tests/profile/test_config_key_effect.py` (contrary to the earlier QA note, it exists). Configs sweep and requested mutations remain not_run.

#### Fix round 1 completion report and handoff

- **Work completed:** `vlm_confirm.py` uses the strict S7 parser, `Entry.apply`, S7 cut comparison and an eight-field freeze key; it rejects configured correction tables before loading. `extras.py` uses historical main-table hashes including gold copies and refuses a source that changes between planning and copying. The shipped freeze now names the previously recorded calibration identity. Regression tests were added in `test_kwhold_confirm.py` and `test_extras_heldout.py`.
- **Research evidence:** review 1 and 2 at `c23c9701` (raw); `stage_calibration.py` (`KEY_FIELDS`, `parse_calibration`, `Entry.apply`), `cuts.py`, `vlm_confirm.py`, `extras.py`, `pairs.py`, `cal_inputs.py`, `kwhold.freeze.yaml`, task Freeze and existing tests (raw; source-verified). The original freeze's keyword key and null model revision were checked in the recorded calibration artifact; its digest and cut were not changed. The held-out build is not yet made.
- **Result and evidence (unit):** all pytest commands used project `.venv/Scripts/python.exe -B tools/agent-workflow/test_slot.py -- ... -m pytest -p no:cacheprovider -q -n 2` with worktree `src` in `PYTHONPATH` and basetemps under `.tmp/`. Before fixes: F5 and F8 new tests 2 failed; F3 new test 1 failed; F9 new test 1 failed; F4 two parameter cases failed. After fixes: `tests/fit/test_kwhold_confirm.py` 35 passed before the final F4 change; `experiments/e2elarge/test_extras_heldout.py` 21 passed; `test_extras.py test_extras_fingerprint.py` 30 passed. Final confirmation rerun pending slot at report drafting. Ruff and mypy final results below.
- **Problems and remaining work:** F1/F2 remain unsafe: `split_digest` depends on answer and label and reservation follows `load_cal_inputs`; `test` does not prove held-out provenance. F6 remains JSON-only; F7 is incomplete as shown in the audit; F10 remains. F3 source-change and gold-copy paths, F9 valid alternate override, and parser/key refusal matrix need broader tests. No red-first tests for F1/F2/F6/F7/F10, no targeted mutants, no config sweep or digest-pin suites were run; these are `not_run` and the task is not ready for review or use. Full suite, build, GPU, VLM, network and paid calls were not run (scope).
- **Noticed, not done:** pre-existing tracked deletion under the denied secrets path was reported by read-only `git status`; it was neither inspected nor changed. Prior QA scratch belongs to previous workers.
- **Current status:** IMPLEMENTING, incomplete; do not execute confirmation.
- **What was already done:** focused F3/F5/F8 regressions green; F9 test green before the last test refinements; correction guard red-first tests added; no frozen cut or artifact digest changed.
- **What the next agent must do:** complete F1/F2 cohort provenance and pre-read reservation, F6/F7/F10, all missing red/green, mutation, config and import-dependent suites, finish audit and review this partial patch.
- **What must not be repeated:** do not read the held-out answers or repeat prior calibration tests to choose a cut; do not treat the partial patch as a safe confirmation.
- **Final focused verification:** the same slot command on `tests/fit/test_kwhold_confirm.py` completed **37 passed** after waiting for `agydeny` PID 39900; this includes both F4 cases and the refined F9 case. `ruff check` on the four changed Python files: `All checks passed!`; `ruff format --check`: `4 files already formatted`; `python -m mypy --cache-dir .tmp/codex-run/kwhfix1-c7053b34c3/tmp/mypy` on the same files: `Success: no issues found in 4 source files`. `git diff --check` on the six scoped files passed. No owned process remains.
- **Cleanup:** this turn's pytest basetemps `.tmp/kf`, `.tmp/kg`, `.tmp/kh`, `.tmp/kj`, `.tmp/kk`, `.tmp/kl`, `.tmp/km`, `.tmp/kn`, and mypy cache under `.tmp/codex-run/kwhfix1-c7053b34c3/tmp/mypy` remain. The available cleanup helper's help says it scans nested protected names, including secret-directory entries; the assignment prohibits listing those entries, so it was not used. No recursive deletion was attempted.

#### Fix round 1, turn 2 handoff

- **Work:** `vlm_confirm.py` reserves a single marker before CLI input loading and before direct scoring, writes separate aggregate and reliability Parquet files, and requires the profile interval to equal the frozen interval. `kwhold.freeze.yaml` binds Wilson 95%. `precount.py` counts unique `(ask_key, kind)` pairs, reports each backend's retries and uses the configured call budgets as a conservative attempt ceiling; field rejection and probe fallback are not bounded by `retries.max` alone. Tests cover each change.
- **Result (unit):** through the test slot with `-n 2`, the combined `tests/fit/test_kwhold_confirm.py tests/vlm/test_kwhold_request_kinds.py tests/profile/test_config_key_effect.py` command passed **87 tests** in 133.42 s. Red-first runs: the second CLI read, changed in-memory answer, Parquet writer, interval mismatch (two cases), and cross-kind pre-count all failed before their corresponding changes. F1 red test not_run. `ruff check`: `All checks passed!`; `ruff format --check`: `6 files already formatted`; mypy: `Success: no issues found in 6 source files`; scoped `git diff --check` passed.
- **Open:** F1 has no held-out build identity or frozen exclusion verification; earlier calibration test rows can still be accepted. The planned c-cal `export-run` does not export S1 content IDs (`experiments/e2elarge/run_score.py:export_run`), so the documented exclusion input cannot yet be produced by that command. F2 is only conservative per-marker-directory reservation until its marker is bound to the verified cohort. F7 still lacks all per-value override/refusal tests; F10 reports the hard budget ceiling and retry configuration separately, not a tighter retry-derived ceiling. Configs sweep, F1 red/green, and all requested mutants are not_run; no claim of completion or safe confirmation.
- **Research evidence:** source-verified `src/curation/flags/inputs.py` exposes S1 feature content IDs via `Inputs.content_ids`; `run_score.py` exports signals, clusters, routing, VLM calls and answers but no content-ID table. `client.py:_execute` permits field-rejection resends beyond transient `retries.max`; `_probe` can retry using the structured fallback. Budget is the defensible current ceiling, not a measured request estimate.
- **Current status:** IMPLEMENTING, incomplete. **What was already done:** see changed files and 87-test evidence above; no frozen cut or artifact digest changed. **What the next agent must do:** implement F1 with the approved exclusions and installed-key binding; bind F2 to that identity; complete F7, assess the F10 bound against the requested semantics, run the remaining tests and mutants, and review the full patch. **What must not be repeated:** do not read the held-out answers until the provenance and reservation path is fixed and reviewed; do not use this patch for confirmation.
- **Cleanup:** new pytest basetemps `.tmp/k2` through `.tmp/k9` and `.tmp/ka` through `.tmp/kc` remain, along with the prior scratch listed above. The available cleanup helper scans protected names, including forbidden secret-directory entries; no recursive cleanup was attempted. No owned process remains. No build, GPU, VLM, network, paid call or Git write was made.

## Handoff

- **Current status:** ACCEPTED for merge (steps A-B and fix rounds 1-2), 2026-11-29. Re-reviews of fix round 2 both PASS: Claude (`.tmp/pm-state/reviews/T-KWHOLD.review5-claude.md`, 7 probes) and agy (`T-KWHOLD.review6-agy.md`). Steps C-E not run.
- **Known limitations (P3, accepted):** (1) the read-once registry `.kwhold-confirm-reservations` lives under the checkout's project root, so steps C-E must run from the main checkout only; another checkout or worktree would have its own registry. (2) The reservation is taken before the answer loader runs, so a loader error burns the cohort (fail-closed); recovery is a new held-out build and a new freeze. (3) calx coverage is unproven and disclosed through `exclusions_unavailable`.
- **What was already done:** shared provenance gate inside `confirm_once`, historical source binding, frozen question coverage, build-keyed reservation, unavailable calx disclosure, audit and tests (fix round 2 report above).
- **What the next agent must do:** step C (build the held-out set, compute the frozen digests and the question coverage before any answer is read), then D and E as in "Commands for C, D, E", from the main checkout.
- **What must not be repeated:** reading held-out answers or reusing earlier test scores to choose a cut.

## Fix round 2 (R-001, R-004, R-006, R-007, R-030, R-031)

**RCA (S31):** The shared cause is that membership was checked but coverage and identity were not bound: `confirm_once` (`src/curation/fit/vlm_confirm.py:451-478`) accepts a subset after `verify_provenance` (`:288-355`), while `reserve_cohort` (`:486-499`) uses only the configurable marker directory and receives no build item IDs. Entry points are CLI `main` (`:520-579`), direct `confirm_once`, direct `prepare` (`:397-425`) and direct `_score` (`:428-448`). Identity inputs are the freeze path and bytes (`:118-237`), marker path (`:218`), build table and build digest (`:240-270`), installed key and digest (`:273-285`), exclusion tables and c-cal profile/scenarios/digests (`:288-355`), scenario and run ID (`:451-468`), calibration artifact/key/cut (`:358-377`, `:397-425`), and question `ask_key`s (`:380-386`); the latter are not frozen before answers are read. `pairs.py:618,704` shows an unsure verdict is dropped before `VlmRow` creation, so direct confirmation cannot identify its cause from rows alone.

### Configuration impact

The coverage digest/count and calx path require validated freeze keys with shipped sentinel/path examples and override/refusal tests. Freeze bytes and build identity must bind reservation independent of `marker_dir`; contained path checks remain mandatory. No model, provider, device, concurrency, timeout, resource or lifecycle setting changes. Existing freeze settings remain audited above.

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Confirmation entry points and identities | `src/curation/fit/vlm_confirm.py:118-237,240-355,358-499,520-579` at `626be7b3` | raw | Source paths and gap are enumerated in RCA. | source-verified |
| Question and verdict representation | `src/curation/fit/pairs.py:558-573,605-618,704` | raw | `VlmRow` contains an ask key but an unsure verdict is omitted before the row exists. | source-verified |
| Freeze and tests | `experiments/e2elarge/kwhold.freeze.yaml:1-35`, `tests/fit/test_kwhold_confirm.py:52-86,284-373,418-445` | raw | Digests are sentinels; tests use synthetic provenance. | source-verified |

- Plan: (1) red-first coverage regression, (2) bind coverage and identity and fix remaining findings, (3) run specified tests, mutants and static checks. In progress: research and red regression.

- Turn 2 progress: coverage count and digest, build item reservation, freeze byte digest, build-keyed root reservation, shared verdict-input refusal, guarded scoring helpers, and calx absence were implemented with synthetic tests. The confirmation suite passed 102 cases before the additional guard tests; the expanded sweep is running. The guard rejected a shell command that attempted to create a scratch directory; that directory creation was not retried, and the existing task scratch directory is being used.

#### Previous turn (superseded by the turn 2 report below)

- Progress: the synthetic five-item/one-row regression is red (`1 failed`: no refusal). The c-cal provenance gate wraps `ProfileError` and `FitInputError` in `ConfirmRefused` with their causes; its 12 synthetic provenance cases passed through `test_slot.py`, `-n 2`, basetemp `.tmp/codex-run/kwhfix3-6efd423eb2/tmp/errors-fixed`.
- Configuration audit: no freeze keys or operational values changed in this partial patch; error wrapping changes failure reporting only (protocol-bound). The planned coverage, unavailable path and reservation identity rows remain **not implemented**, and the preceding completion audit does not cover them.
- Checks: `ruff check src/curation/fit/vlm_confirm.py tests/fit/test_kwhold_confirm.py`: `All checks passed!` before the final test-only constructor correction; `ruff format --check` before that correction: `2 files already formatted`; mypy after correction: `Success: no issues found in 2 source files`. Initial mypy rejected the synthetic exception constructor; corrected. Required full test sets, config sweep, digest pins and mutants: **not_run**. No held-out build or answers, GPU, VLM, network, paid call or Git write.
- **Current status:** IMPLEMENTING, incomplete; the P2 remains reproducible and confirmation must not be used.
- **What was already done:** RCA and research above, red coverage test, and provenance exception wrapping with 12 passing synthetic cases.
- **What the next agent must do:** finish coverage freeze and reservation identity, direct entry and unsure safeguards, calx absence, historical table cleanup, all audit rows, required suites, mutations and static checks. The red test needs the new frozen five-question coverage value to prove exact coverage.
- **What must not be repeated:** do not fill real sentinel digests, build the held-out set, inspect held-out answers or treat synthetic provenance as live evidence. Scratch basetemps and mypy cache remain under `.tmp/codex-run/kwhfix3-6efd423eb2/tmp`.

#### Turn 2 completion report

- **Changes:** `vlm_confirm.py` freezes the keyword question count and compact UTF-8 JSON SHA-256 over sorted ask keys, checks loaded coverage, binds the exact freeze bytes and sorted build item IDs in the reservation, and uses a project-root build-digest reservation to prevent a changed marker directory from minting another read. The shared `confirm_once` input boundary refuses verdict and exclusion files before invoking its loader, including dropped `unsure` verdicts (`pairs.py:704`); preparation/scoring require an active verified-path token. `verify_provenance` checks the configured unavailable calx path and wraps `ProfileError`/`FitInputError` with causes. The freeze adds three required keys; sentinels remain unfilled. Historical turn records above are explicitly superseded.
- **Question freeze procedure:** construct the full held-out keyword question identities before reading answers using the S7 queue and `ask_key_of` (`src/curation/vlm/precount.py:27-38`), and pass the sorted question identities to `question_coverage`; bind the returned count and digest in the freeze before reading any answers. Do not use `count_requests` for this step: it reads the answer store at `precount.py:39-40`. `merge_runs` deduplicates by `(ask_key, kind)` (`pairs.py:773-783,822-830`), so freeze the distinct keyword identities. This procedure is not executed here.
- **Checks (unit):** all pytest commands used project `.venv/Scripts/python.exe -B tools/agent-workflow/test_slot.py -- <venv python> -m pytest -p no:cacheprovider -q -n 2`, project `src` in `PYTHONPATH`, and one worktree basetemp each. The first expanded sweep collected no tests because two fit test paths were incorrectly under `tests/profile`; corrected. The corrected named sweep plus `tests/cli/test_fix3_structure.py` returned **314 passed, 2 failed**; both failures were Windows path-length refusals at `src/curation/storage/keys.py:193` from the deep basetemp. `tests/fit/test_kwhold_confirm.py tests/fit/test_fit_header.py` with `.tmp/kwh2` returned **121 passed**, including both failed cases. Two added question identity/property tests with `.tmp/kwh3`: **2 passed**. Final `tests/fit/test_kwhold_confirm.py` after the verified-token refinement, basetemp `.tmp/kwh4`: **119 passed**. Direct importer search: `tests/fit/test_kwhold_confirm.py`; the two named absent test files were absent by filename search, and no pin of `vlm_confirm.py` was found in test-source search.
- **Mutations (unit):** four scratch-only source copies, verified by the printed module origin in each xdist process, were killed: bypass coverage (five-to-one test), erase item IDs (reservation test), key the global reservation by freeze rather than build digest (second-marker test), and bypass the verdict-file refusal (direct input-boundary test). These ran before the later token-lifetime refinement; their mutated lines were unchanged by it. The initial harness printed to stdout and broke xdist bootstrap (`AssertionError: b'm'`); it was corrected to print to stderr before the four runs. No mutation changed the worktree source.
- **Static checks:** `ruff check src/curation/fit/vlm_confirm.py tests/fit/test_kwhold_confirm.py`: `All checks passed!`; `ruff format --check` on those files: `2 files already formatted`; project Python `-m mypy` on both: `Success: no issues found in 2 source files`. `git diff --check` passed before this report.

##### Configuration audit delta

| Operational value | Validated configuration path | Validation and example | Override / refusal tests | Class |
|---|---|---|---|---|
| Question count | freeze `question_count` | positive integer or refused `fit_from_collection`; shipped sentinel | `test_coverage_and_reservation_bind_build_and_freeze` / `test_coverage_and_calx_configuration_refuses_invalid`, `test_unfrozen_question_coverage_refuses_before_answers`, `test_a_missing_freeze_key_is_refused` | configurable |
| Question digest | freeze `question_sha256` | SHA-256 of sorted JSON ask-key list or refused sentinel; shipped sentinel | `test_coverage_and_reservation_bind_build_and_freeze` / `test_same_count_with_changed_question_is_refused`, `test_incomplete_five_question_cohort_is_refused`, invalid, sentinel and missing tests above | configurable |
| Unavailable calx path | freeze `calx_path` | project-contained resolved path; must not exist; shipped `data/e2elarge-x` | `test_calx_unavailable_path_must_not_exist` / invalid-path and missing-key tests above | configurable |
| Marker directory | freeze `marker_dir` | contained path plus project-root build-digest reservation | `test_artifact_path_digest_cut_and_marker_overrides` / `test_coverage_and_reservation_bind_build_and_freeze`, invalid-path test | configurable / safety-bound |
| Freeze bytes and build IDs | `--freeze`, `heldout_build_sha256`, verified build rows | exact freeze-file SHA-256, verified build digest and sorted IDs recorded before loading; build digest determines global reservation | `test_freeze_file_digest_binds_exact_bytes`, `test_coverage_and_reservation_bind_build_and_freeze` / second reservation and build digest refusal tests | artifact-bound / safety-bound |
| Correction inputs | `CalSettings.user_verdicts_file`, `vlm_label_exclusions_file` | both absent in the shared path before loader | synthetic no-correction confirmation / `test_direct_confirmation_refuses_verdict_input_before_loader` | safety-bound |
| Literal classification | digest prefix, JSON encoding, status and sentinel strings; registry folder; ephemeral token | digest/JSON and statuses are protocol-bound; sentinel is configuration-bound; registry folder and token enforce read-once safety | coverage, reservation, sentinel and direct-entry tests | protocol-bound / configurable / safety-bound |

- **Not run:** held-out build and answers, production confirmation, GPU, VLM, paid calls, network, full suite and independent review. No known-content hash list exists; this task does not implement hash screening. Unit evidence uses synthetic data and labelled doubles only.
- **Current status:** REVIEWING; independent review remains.
- **What was already done:** see changes, verification and audit above; no real sentinel was filled.
- **What the next agent must do:** review the delta and audit; after separate authorization, collect and freeze the questions before reading answers and bind the build-related sentinels.
- **What must not be repeated:** do not read held-out answers before coverage is frozen; do not treat synthetic tests as live evidence, or reuse the earlier test scores to choose a cut.

## Step C run (R-004, R-007, R-030)

**Step 0 (user-approved scope, decisions 565, 568, 570; no stop).** Unknowns: whether the c-cal export and the plan work on merged code. Plan: export, spec, dry plan, build, key, freeze, one test; finish line = the overlap line, the digests and the test. Env: project `.venv`, `PYTHONPATH=src;.`, no GPU, VLM or paid call (`gpu_preflight` and the One-job smoke apply to step D). Status: **STOPPED at step 3** (plan cannot reach 1,500); steps 4, 5 and the held-out freeze keys are `not_run`.

**Progress and results**
- Step 1 `export-run` as written fails twice: (a) `runs/kwrefit/kr-cal.yaml` is refused by `load_profile` (`vlm.stage.request_kinds: missing key`; T-KWHOLD B2 made it required and the old profile predates it); (b) after adding the key in a scratch profile, `export-run` needs a committed S7 `vlm_calls` chunk for run id `kwhold-export` ("no committed chunk"): c-cal has none, so the command cannot export an S1 table (fix round 2 already said no S1 export is used). Instead `.tmp/kwhc1/ccal.py` read the S1 files of the 5 scenarios through the same reader as `vlm_confirm._verify_provenance` (`_read_files`, read-only) and wrote `runs/kwhold/ccal-export/s1_content_ids.parquet` (column `content_id`, 6,936 sorted unique ids). Digest by the freeze algorithm: `sha256:f22f8b6256441c5b04eba5b78f4de78e97b06b0a5f4572642b2014096733df09`.
- `runs/kwhold/kr-cal-load.yaml` = `kr-cal.yaml` + `vlm.stage.request_kinds: [own, candidate, keyword]` (same data root `runs/kwrefit/c-cal`). **Deviation for PM review:** the freeze's `exclusion_ccal.profile` now names this file, because `vlm_confirm` calls `load_profile` on it and would refuse `kr-cal.yaml` in step E. A source fix of the old profile or this redirect is the PM's choice.
- Step 2 spec `runs/kwhold/corpus.kwhold.e2elarge.yaml` written as the task file states. Counts rule: translated 64 + ambiguous 48 folders of 18 own + 2 misplaced = 2,240 images (extras2 ratio 20:15, ≈2,250), numbered 0, plain 0.
- Step 3 `plan-extras`: **refused**: `folders.translated: asked for 64, only 10 classes have 20 unused images`. Capacity probes (plan-extras only, `own+misplaced` per folder → classes with that many unused images): translated 20→10, 10→12, 5→15, 3→17; ambiguous 20→2, 10→6, 5→10, 3→12; for reference numbered 20→253, plain 20→339. A dry plan at translated 10 + ambiguous 2 (18+2) reaches `held_out_files` 240 (216 own, 24 misplaced). Translated and ambiguous folders alone cannot reach 1,500 images (best about 240); reaching it needs numbered and plain folders (a PM choice of mix; their counts exist) or a smaller per-folder size at lower keyword-class coverage.
- Step 4 `build-extras` and step 5 `kh.yaml` + `install-key`: `not_run` (stopped at step 3; `data/e2elarge-kh` does not exist: 0 GB written).
- Gate: `python tools/agent-workflow/run_approval_gate.py check --run kwhold-c --profile runs/kwhold/kh.yaml` → `REFUSED: no approval manifest kwhold-c.json: record it after the user approved the profile` (accepted refusal type; `kh.yaml` is not yet written).
- Step 6 freeze keys filled (those that do not need the build): `exclusion_tables.main/x2/h2.sha256` = `sha256sum` of the raw files (`sha256:1a8eb3c7…bfe480`, `sha256:5a3c5c60…05dc`, `sha256:75bc13b7…b522`); `exclusion_ccal.sha256` = `sha256:f22f8b62…3df09` (command above). Still `fit_from_build`: `heldout_build_sha256`, `heldout_key_sha256`; `fit_from_collection`: `question_count`, `question_sha256`.
- Step 7 `tests/fit/test_kwhold_confirm.py` through `test_slot.py`, `-n 2`, basetemp `.tmp/kwhc1/bt/t` (removed after): **119 passed** in 40.45 s (synthetic tests, not live evidence; the filled freeze is not read by them, so this does not prove it parses: not_run for the real freeze parse).
- Side effect: `eol_check.py --fix` (run for a CRLF warning on the freeze file written by my script) also rewrote line endings of `tasks/STATUS.md` and `tasks/archive/status-running-2026-11-25-1030.md`; `git diff --stat` shows no content change in them, and `evidence/aesthetic/aesscore-part1.json` is also listed modified (not touched by me).
- Noticed, not done: the `export-run` command in "Commands for C, D, E" is unusable for c-cal and should be replaced by the S1 reader; `kr-cal.yaml` needs `request_kinds` for any `load_profile` use.

**Handoff.** Current status: step C stopped before the build. What was already done: c-cal digest, content-id file, spec, freeze exclusion digests. What the next agent must do: PM chooses the folder mix (or lower per-folder size), edit `corpus.kwhold.e2elarge.yaml` counts, rerun `plan-extras`, then `build-extras` (overlap 0/0), `kh.yaml`, `install-key`, and fill `heldout_build_sha256` and `heldout_key_sha256`. What must not be repeated: `export-run` on c-cal; reading answers.

#### Step C run, turn 2 (PM ruling, pending user review, reversible: all four folder kinds as in `calxb`)

- Spec counts: numbered 48, plain 53, translated 10, ambiguous 2; 18 own + 2 misplaced per folder (20 images, never fewer); 113 folders, 2,260 images (2,034 own, 226 misplaced). `plan-extras` passed at once (no count lowered): `held_out_files` 2,260, `multi_keyword_folders` 12.
- Build: `build-extras` printed `plan: 2260 files, 113 folders, 0 items skipped for equal bytes`, **`overlap with earlier builds: by item id 0, by sha256 0`**, `built 2260 rows; content checked against {'calibration': 10339, 'held_out': 19150}`. Written: **112 MB** (about 0.11 GB) in `data/e2elarge-kh2`.
- **Output root is `data/e2elarge-kh2`, not `data/e2elarge-kh` (deviation, PM to review).** The first attempt built the 2,260 files into `data/e2elarge-kh` (112 MB), then failed writing the key store: the tracked base `corpus.e2elarge.yaml` holds `deploy_required` for `runtime.teardown_timeout_s` and `storage.map_timeout_s` (known: T-032 "cannot be rebuilt since ba819cb6"). Rerunning with a deployed base refused the old directory ("holds a build of another specification": `base_spec` text is part of the extras digest) and the tool guard blocks shell deletion under `data/`, so I did not delete it or route around the block. **`data/e2elarge-kh` is a partial, failed build (no key, unusable); the PM deletes it.** Spec, freeze and `kh.yaml` use `kh2`.
- `runs/kwhold/corpus.base.kwhold.yaml` = tracked base with only the two timeouts set (0.3 s decision 445, 60 s decision 468, as the h2 build); `runs/kwhold/names.example.yaml` is the names file copied beside it (its path text is part of the base digest). Checked: base spec digest equal to the tracked base's (`0a71b64ad228…`), so `gold_fingerprint` is unchanged. The spec's `base_spec` is `corpus.base.kwhold.yaml` (extras2 has `corpus.e2elarge.yaml`).
- **`runs/kwhold/kr-cal-load.yaml` exists because** `load_profile` refuses `runs/kwrefit/kr-cal.yaml` (the required `vlm.stage.request_kinds` key, added by T-KWHOLD B2, is missing there); it is `kr-cal.yaml` plus that key, with the same c-cal data root. `kh.yaml` extends it and the freeze's `exclusion_ccal.profile` names it.
- `runs/kwhold/kh.yaml` (extends `kr-cal-load.yaml`; the chain already had `calibration_use: collect` and probe fractions 0, restated): source `calk` = `data/e2elarge-kh2/crawl/heldout/calk` (folder mode), `storage.data_root: runs/kwhold/kh`, scratch `.tmp/kwhold-scratch`, `fit.report_root/evidence_root` under `runs/kwhold/`, `vlm.budget_calls {main 0, cloud_claude 3000, cloud_gemini 0}`, `chunk_set: kh`, `request_kinds: [keyword]`. Not run: any stage. `install-key --built data/e2elarge-kh2 --side held_out --profile runs/kwhold/kh.yaml --project-root .` → `{'scenario_id': 'calk', 'kind': 'wrong_folder', 'rows': 2260, 'status': 'installed'}`. The held-out scenario id is `calk` (the "calk-<suffix>" of the D/E commands does not exist here: use `--scenario calk`).
- Freeze filled (script `.tmp/kwhc1/bind.py`): `heldout_build_sha256` = sha256 of the raw label-table bytes = `sha256:9cee1094df3abbef7904d818c5f42a2c2ded7e4d2158c73530e871cc904b4679`; `heldout_key_sha256` = `install.digest` of scenario `calk` read from `runs/kwhold/kh` = `sha256:fd45d886832d1a67221f3bc337938718bbc39c96023bd55c8a77e3079e3b8aa1` (2,260 rows); `heldout_label_table` = `data/e2elarge-kh2/label_table.parquet`. Still `fit_from_collection`: `question_count`, `question_sha256` (step D).
- **Held-out mix differs from the calibration mix in folder-kind shares (step E must report it).** Calibration comparator `calxb` (extras2, 77 folders, 1,540 images): numbered 20 (26.0%), plain 22 (28.6%), translated 20 (26.0%), ambiguous 15 (19.5%); several-keyword folders 35 of 77 (45.5%). Held-out `calk` (113 folders, 2,260 images): numbered 48 (42.5%), plain 53 (46.9%), translated 10 (8.9%), ambiguous 2 (1.8%); several-keyword folders 12 of 113 (10.6%). Cause: only 10 translated and 2 ambiguous classes have 20 unused images (capacity table in turn 1). The pooled c-cal key also has the main-corpus sources; only `calxb` is compared here.
- Gate: `run_approval_gate.py check --run kwhold-c --profile runs/kwhold/kh.yaml` → `REFUSED: no approval manifest kwhold-c.json: record it after the user approved the profile` (accepted type).
- Test: `tests/fit/test_kwhold_confirm.py` through `test_slot.py`, `-n 2`, basetemp `.tmp/kwhc1/bt/t` (removed): **118 passed, 1 failed**: `test_unbuilt_frozen_cohort_is_refused_before_any_input_is_opened` reads the real freeze and assumed the build digests are still `fit_from_build` (it expects a refusal before `load_profile`); with them filled, `main` reaches `load_profile` ("profile opened"). A stale premise of that test, not a source defect; I changed no test or source. The PM decides: pin the test to a copy of the freeze with sentinels, or have the check refuse on `question_*` sentinels earlier.
- `git status --short` (after both turns): ` M evidence/aesthetic/aesscore-part1.json`, ` M experiments/e2elarge/kwhold.freeze.yaml`, ` M tasks/STATUS.md`, ` M tasks/active/T-KWHOLD.md`, ` M tasks/archive/status-running-2026-11-25-1030.md`. `git diff --stat` and `--numstat` for `tasks/STATUS.md`, the archive file and `evidence/aesthetic/aesscore-part1.json` print nothing: git sees no content difference (status shows them modified only through the index stat or line-ending normalization); the PM restores them if wanted. The evidence file was not touched by me.
- Left running: nothing. Scratch kept: `.tmp/kwhc1/` scripts and logs (small).
- Next (step D, not run here): `gpu_preflight` and the One-job smoke; S1-S6 on `kh.yaml`; `precount`; approval manifest `kwhold-c.json` needed by the gate.

#### Step C run, turn 3: stale test fix (test-only; no file under `src/` or `experiments/` changed)

- Root cause confirmed: `test_unbuilt_frozen_cohort_is_refused_before_any_input_is_opened` passed the tracked freeze to the CLI, so filling its build digests (a run output) changed the test's input; `main` then went on to `load_profile`. Bug class = tests reading the tracked freeze (Grep of `tests/` and every `*.py` for `kwhold.freeze` / `freeze.yaml`; only `tests/fit/test_kwhold_confirm.py` matches, three tests): `test_freeze_file_digest_binds_exact_bytes` (copied the live bytes), `test_the_shipped_freeze_file_holds_the_frozen_values` (kept on purpose: it pins the frozen design values cut, precision, confirm, `min_rows`, kind and artifact digest of the shipped file, none a run output) and the stale test.
- Change: helpers `freeze_raw` (the old `freeze` mapping), `freeze` (unchanged behaviour) and new `freeze_file` (synthetic freeze written to `tmp_path/freeze.yaml`). The digest test and the unbuilt-cohort test now use a synthetic copy (the latter with `fit_from_build` build and key digests, project root `tmp_path`); assertions and the "profile opened" guard are unchanged. New `test_the_tracked_freeze_with_unfrozen_questions_is_refused_before_any_answer` (turn 4 form): loads the tracked freeze, forces `question_count` and `question_sha256` to `fit_from_collection` in a `tmp_path` copy, and `confirm_once` raises `ConfirmRefused` ("question coverage is still fit_from_collection") before `verify_provenance` and the answer loader (both fail the test if reached). The code already refuses this case (`vlm_confirm.py:531`). Turn 4 removed its dependence on live freeze state, so it stays valid after step D fills `question_*`; mypy on the test file passed in turn 4. Review: agy Gemini 4 Hydrogen PASS, one doc P3 (this line), fixed.
- Checks: `tests/fit/test_kwhold_confirm.py` through `test_slot.py`, `-n 2`, basetemp `.tmp/kwhc1/bt/t`: **120 passed**; `ruff check` "All checks passed!"; `ruff format --check` "1 file already formatted". Mutant (scratch plugin `kwh_mutant`, `if False:` in place of the sentinel check, removed after): new test **killed** (`AssertionError: provenance opened`). `not_run`: mypy on the test file; tests outside this file (none reads the freeze).

## Step D run (R-001, R-004, R-006, R-007, R-008, R-031, R-040)

**Step 0 (user-approved scope, decisions 563, 567; no stop).** Unknowns: (1) the entry points have no single-shard switch (`python -m curation score|route` take only profile, root, run id), so the "single shard" smoke is read as: one `score` job, stopped at its end for the 5-item check before anything paid; (2) the fresh data root `runs/kwhold/kh` holds only the key, so the fitted calibrators are copied from the c-cal source root `runs/kwfix/c-cal` (hash-equal, as T-032 H2 did; `runs/kwhold/copy_artifacts.txt`). Plan: VRAM check and gate; `score` (S0-S5, GPU) with VRAM and RSS sampling; check 5 items; `route` with budget 0 (S6 and the S7 plan, no request); `precount`; freeze `question_*`; paid smoke 20; collection; ledger counts. Finish line: frozen coverage written before any answer exists, paid calls counted, VRAM back to baseline. Env: project `.venv`, `PYTHONPATH=src`, `TEMP/TMP` under `.tmp/kwhd/`. `gpu_preflight` does not exist in this repository (no such file under `tools/agent-workflow`); the manual check is `nvidia-smi`.
- Step 1: `nvidia-smi` before: `NVIDIA GeForce RTX 5070 Laptop GPU, 0 MiB, 8151 MiB`; compute apps: none. Gate: `REFUSED: no approval manifest kwhold-d.json: record it after the user approved the profile` (accepted type).
- Step 2 GPU job (script `.tmp/kwhd/runjob.py`, sampling `nvidia-smi` and the process-tree working set every 2 s; log `runs/kwhold/kh-score.log`, summary `runs/kwhold/kh-score.summary.json`): `python -m curation score --profile runs/kwhold/kh.yaml --project-root . --run-id kwhold-d-score`, 2,260 images in 2 decode shards, **exit 4 = one `not_run` filter only (`possible_dup`: not fitted `dedup.possible_dup_band`), no failure**. **595.6 s** (S0/S1 17.8 s, S2 335.2 s, S3 concepts 24.9 s, S4 9.5 s, S5 6.4 s, S3 probe 209.2 s). **VRAM baseline 0 MiB (8,151 MiB card, no compute process), peak 2,896 MiB, after 0 MiB, no compute process of mine after**; RSS peak (process tree) **3,880 MB**. GPU worker lifecycle: start 0.157 s, ready 0.75 s, graceful exit 2.14 s, VRAM return 0.203 s. Label: GPU live (dev, smoke profile, no timing claim). Single-shard switch: none exists, so the whole `score` ran as the one job and the 5-item check was done at its end, before anything paid.
- 5-item check (`.tmp/kwhd/sample.py` → `.tmp/kwhd/sample/sheet.png`: original beside the thumbnail S2 read, S1 features, S3 own-concept rank and z; only the first decode shard's S1/S2/S3 tables and the crawl files were read, never the key under `shards/*/ground_truth`): `001/0b585c4c3430.jpg` flower, thumb faithful, own rank 13 (folder `001` is a number: no text signal) **meets target**; `068.fern/67261dc0ea65.jpg` fern, rank 1 **meets target**; `182.self-propelled-lawn-mower/613a90e54c89.jpg` lawn mower, rank 1 **meets target**; `cartman/e3873003678e.jpg` is a soda can in a "cartman" folder, rank 59, so a foreign image sits far from its folder **meets target**; `soda-can/fbce16281672.jpg` shows a vending machine, rank 2, a near-category foreign image **meets target**. Thumbnails match the originals (256 px long side).
- Step 3 route with a zero budget (`runs/kwhold/kh-plan.yaml`: kh.yaml with budget 0 and chunk set `kh-plan`, so nothing could be sent): `route` 6.6 s, S6 done (bands partial 240, uncertain 2,020; no general-only band), S7 stopped `BUDGET_EXHAUSTED`, 0 requests. **Pre-count** (`python -m curation.vlm.precount --profile runs/kwhold/kh.yaml --project-root .`, `runs/kwhold/precount.log`): queue 460 keyword requests, 460 distinct questions, already answered 0, would send 460, attempt upper bound 3,000: **460 ≤ 3,000, no stop**. **Finding for the PM:** 460 questions is below the freeze's `min_rows_at_cut: 1000` (rows at or above the cut): step E can only report `insufficient` unless that n target is changed by the user (decision needed; the 3,000 cap is not the limit, the queue is: S7 asks only the uncertain and partial bands' candidate keywords).
- Step 4 freeze: the coverage is computable before any answer (the queue's `ask_key_of` per keyword request, the keys S7 writes to `vlm_calls.ask_key`). Command `PYTHONPATH="src;." python -B .tmp/kwhd/coverage.py runs/kwhold/kh.yaml` (queue built as `precount` builds it, then `vlm_confirm.question_coverage`) → `{"question_count": 460, "question_sha256": "sha256:110f8ddb0082735152b146a0f76646eba73ed1c7dc67e5209a88ab6fce3c45f3", "distinct": 460}` (`runs/kwhold/coverage.out`), written to `experiments/e2elarge/kwhold.freeze.yaml` (`question_count`, `question_sha256` only) before the smoke, so before any answer existed. After the collection `.tmp/kwhd/post.py` (reads ask keys, attempts and null counts only) found 460 distinct collected keyword ask keys with the same digest `sha256:110f8ddb…45f3`: the frozen plan equals what was asked. Risk kept for E: `vlm_rows` drops a call with no raw probability or with no label from the key (`no_raw_probability`, `unknown_or_partial`, `without_label`); the loaded count can then be below 460 and `confirm_once` would refuse "loaded question coverage does not match the freeze" (not checkable without opening the key; raw nulls collected: 0). E must name only the `kh` chunk set run, not `kh-smoke` (480 rows with duplicates would not match).
- Step 5 paid smoke (`runs/kwhold/kh-smoke.yaml`: budget 20, chunk set `kh-smoke`, 20-request chunk; `route`, 13.1 s): `S7 not_run: stopped: BUDGET_EXHAUSTED; 20 request(s) sent` (the stop at the budget is the intended end of the smoke). Shape (`.tmp/kwhd/shape.py`): 20 keyword rows, `scoring_mode structured_answer`, provider `anthropic`, model `claude-haiku-5-5`, status `unadjudicated` (collection mode), raw probability non-null 20/20 within [0.01, 0.98], calibrated `p_present` empty, 20 distinct ask keys, `attempts_sent` 1 each; warnings `PARAM_UNSUPPORTED` (`output.strict`) and `SCORING_FALLBACK` (no logprobs: structured-answer fallback), as the VLM rules expect. Ledger before 0 (no ledger existed in the fresh root); after 20 units (blocks 16 + 4, no refund); not compared to the key.
- Step 6 collection (`runs/kwhold/kh.yaml`, budget 3,000, chunk set `kh`; `route`, **94.4 s**, exit 0, `S7 vlm: done: 460 queued, 440 request(s) sent`, 20 answers served from the smoke's store): **paid calls: smoke 20 + collection 440 = 460** (one question one request; 460 `attempts_sent` rows for the 460 questions, the 20 smoke questions counted again in the `kh` chunk, 480 rows in all). **Ledger units: before the collection 20, after 460** by `curation.vlm.ledger.count_names` over the ledger objects (`.tmp/kwhd/ledger.py`: 29 blocks of 16 and one of 4 = 468, minus one refund object of 8; equals the 460 calls); 460 ≤ 3,000. (My first count, 476, used a wrong name parser and is withdrawn.) No answer was scored or compared; VRAM 0 MiB and no compute process throughout the route runs.
- Written: `runs/kwhold/kh` **43 MB**, the other `runs/kwhold` logs and profiles about 1 MB; scratch `.tmp/kwhold-scratch` (43 MB) and `.tmp/kwhd/tmp` removed; `.tmp/kwhd` keeps the small cited scripts and the sample sheet. No process left running (all jobs exited; no GPU process).
- Profiles written: `runs/kwhold/kh-plan.yaml`, `runs/kwhold/kh-smoke.yaml`; artifact copies `runs/kwhold/copy_artifacts.txt` (router and probe calibrators, collection artifact from `runs/kwfix/c-cal`, hash-equal).
- `not_run`: held-out confirmation (step E), any comparison of answers to the key, `apply`, tests (no source change). Noticed, not done: the `possible_dup` filter is `not_run` in every held-out score run (no `dedup.possible_dup_band` fit); `precount` prints no ask-key list (the coverage script rebuilds it).

**Handoff.** Current status: step D finished; freeze `question_count` 460 and `question_sha256` bound before any answer existed; 460 paid keyword answers collected in `runs/kwhold/kh` (chunk set `kh`). What was already done: score, route, pre-count, freeze, smoke, collection. What the next agent must do: PM/user decide on `min_rows_at_cut` (460 questions vs 1,000) before E, then E: `fit.vlm_runs` names only the `kh` collection, no `fit.user_verdicts` rows, `--scenario calk`, confirm once (the first E run reserves the cohort). What must not be repeated: do not rerun the collection (the answer store holds all 460; a rerun sends nothing but must not change the chunk set); do not open the key or score answers before E.

## Option A build (decision 607; R-001, R-004, R-006, R-007, R-030, R-031, R-037)

**Step 0 (user-approved scope, decision 607; no stop).** Unknowns: how many unused images each folder kind still has once calk (`data/e2elarge-kh2`) is excluded; whether the question rate per image (0.204 on calk) holds on a mix with almost no several-keyword folders. Plan: spec, `plan-extras`, `build-extras`, `kh2.yaml` + `install-key`, freeze update, one test run, STOP before any GPU. Finish line: overlap 0/0, digests bound, freeze reset to `fit_from_collection`, test green. Env: project `.venv`, `PYTHONPATH="src;."`; no GPU, VLM or paid call this turn (`gpu_preflight` does not exist; the One-job smoke belongs to the later GPU step).
- Step 1 spec `runs/kwhold/corpus.kwhold2.e2elarge.yaml` (from the calk spec): `output_root data/e2elarge-kh3`, **seed 20261129**, `source.name calk2`, `side held_out`, `used_inputs` x2, h2, **kh2 added**, c-cal S1 ids. Capacity (`plan-extras`, one kind at a time, 18+2 per folder, calk excluded): translated 2, ambiguous 2, numbered 231, plain 316 classes with 20 unused images (before calk: 10, 2, 253, 339). Counts: translated 2, ambiguous 2, numbered 141, plain 155 (the 20:22 ratio of the remaining 5,920 images) = 300 folders. Dry plan: `held_out_files` 6,000 (5,400 own, 600 misplaced), `multi_keyword_folders` 2. Risk: only 2 several-keyword folders (calk had 12 of 113), so the question rate per image may fall below 0.204; the pre-count after S6 will tell; the maximum possible is (2+2+231+316)×20 = 11,020 images.
- Step 2 `build-extras --spec runs/kwhold/corpus.kwhold2.e2elarge.yaml --out data/e2elarge-kh3` (exit 0, log `.tmp/kwhe1/build.log`): `plan: 6000 files, 300 folders, 0 items skipped for equal bytes`; **`overlap with earlier builds: by item id 0, by sha256 0`**; `built 6000 rows`. Written **316 MB** (0.31 GB) in `data/e2elarge-kh3`. Independent check (`.tmp/kwhe1/bind.py`, label tables only): overlap by item id and by sha256 is 0 and 0 against the main table (14,951 rows), x2 (1,540), h2 (613) and kh2/calk (2,260); 6,000 distinct sha256.
- Step 3 `runs/kwhold/kh2.yaml` (extends `kh.yaml`): source `calk2` = `data/e2elarge-kh3/crawl/heldout/calk2` (folder mode), `storage.data_root runs/kwhold/kh2`, scratch `.tmp/kwhold2-scratch`, report/evidence roots `runs/kwhold/fit2`, `evidence2`, chunk set `kh2`, `vlm.budget_calls cloud_claude 2540`; calibrators and collection artifact copied from `runs/kwhold/kh` (the three hashes equal). **Cap enforcement:** the budget ledger is a folder under the data root (`vlm.budget_ledger`, a plain file name, `profile/model.py:1146`), so one ledger cannot span two roots: kh keeps its 460 units (`count_names` 460), kh2 counts from 0 and is capped at 2,540, so the two collections together are at most 460 + 2,540 = **3,000**. The bound holds per root by the ledger and across roots by this arithmetic (the PM sums both `count_names` results before and after, as in step D); raising `cloud_claude` in kh2.yaml above 2,540 would break it. `install-key --built data/e2elarge-kh3 --side held_out --profile runs/kwhold/kh2.yaml --project-root .` → `{'scenario_id': 'calk2', 'kind': 'wrong_folder', 'rows': 6000, 'status': 'installed'}`. Gate: `python tools/agent-workflow/run_approval_gate.py check --run kwhold-e --profile runs/kwhold/kh2.yaml` → `REFUSED: no approval manifest kwhold-e.json: record it after the user approved the profile` (accepted type).
- Step 4 freeze (`experiments/e2elarge/kwhold.freeze.yaml`; values by `.tmp/kwhe1/bind.py`, output `.tmp/kwhe1/bind.out`): `heldout_build_sha256` = raw label-table bytes of kh3 = `sha256:255723bf5edd9db67c5dc7206192280b8630153a5aa5bcd81f6b4e113174e92b`; `heldout_key_sha256` = `install.digest` of `calk2` read from `runs/kwhold/kh2` = `sha256:138bcb81866f7ebd10520e40d8df90bc5985ba19c4a46e257c97331017a3c6cc` (6,000 rows); `heldout_label_table` = `data/e2elarge-kh3/label_table.parquet`; `question_count` and `question_sha256` reset to `fit_from_collection`. The scenario is not a freeze key: step E passes `--scenario calk2`. **Exclusion tables:** `freeze_of` accepts exactly `main`, `x2`, `h2` (`vlm_confirm.py:189`), so `kh2` cannot be added without a source change (not done: out of scope). `verify_provenance` therefore does not re-check kh3 against calk at confirm time; the build's own overlap check and the independent intersection above cover it (0 and 0). Noticed, not done: a source change to allow more exclusion tables, if the PM wants confirm-time proof for calk.
- Step 5 `tests/fit/test_kwhold_confirm.py` through `test_slot.py`, `-n 2`, basetemp `.tmp/kwhe1/bt/t` (removed): **120 passed** in 58.86 s (synthetic; the freeze tests use copies).
- Stopped before any GPU work as ordered. `not_run`: S1-S6, pre-count, coverage freeze, paid smoke and collection (next, after the GPU go), step E. Written: `data/e2elarge-kh3` 316 MB, `runs/kwhold/kh2` 1 MB (key and calibrators), logs and profiles below 1 MB. Scratch `.tmp/kwhe1` keeps only the cited `bind.py`, `bind.out`, `build.log`. A peer's change to `tasks/active/T-023-tree-mode.md` is in `git status`; not mine.

**Handoff (option A).** Current status: calk2 built and keyed, freeze bound, GPU step not started. What was already done: spec, plan, build (overlap 0/0), profile, key, freeze, test. What the next agent must do: after the GPU go, run the step D recipe with `runs/kwhold/kh2.yaml` (copy `.tmp/kwhd/runjob.py` usage with `PROFILE=runs/kwhold/kh2.yaml`, plan profile and smoke profile as `kh-plan.yaml` and `kh-smoke.yaml` but extending `kh2.yaml`, so they must be written first; `coverage.py` and `post.py` read the profile path and the root `runs/kwhold/kh`, so point `post.py` at `runs/kwhold/kh2`), freeze `question_*` before any answer, smoke 20, collection under 2,540 total for kh2. If the pre-count is below 1,000, stop and report. What must not be repeated: never read the calk or calk2 key before step E; do not raise the kh2 cap.

## Option A GPU and collection (decision 607; R-001, R-004, R-006, R-007, R-008, R-031, R-040)

**Step 0 (user-approved scope, decision 607; no stop).** Unknowns: whether the kh2 queue reaches 1,000 distinct keyword questions (the build had only 2 several-keyword folders; the pre-count decides). Plan: `nvidia-smi` check; write `kh2-plan.yaml` and `kh2-smoke.yaml`; `score` as the one GPU job with `.tmp/kwhd/runjob.py` sampling; 5-item check; `route` with budget 0; `precount`; if below 1,000 STOP (S46: data limit), else freeze `question_*`, gate, smoke 20, collection (kh2 cap 2,540; kh 460). Finish line: VRAM back to baseline, no process left, STOP before step E. Env: project `.venv`, `PYTHONPATH="src;."`, `TEMP/TMP` under `.tmp/kwhf/`. `gpu_preflight` does not exist in this repository; the manual check is `nvidia-smi`.
- Step 1: `nvidia-smi` before: `NVIDIA GeForce RTX 5070 Laptop GPU, 0 MiB, 8151 MiB`; compute apps none. Profiles written: `runs/kwhold/kh2-plan.yaml` (budget 0, chunk set `kh2-plan`), `runs/kwhold/kh2-smoke.yaml` (budget 20, chunk set `kh2-smoke`, 20-request chunk). Ledger count before (`.tmp/kwhf/ledger2.py`, `count_names`): kh **460**, kh2 **0**, sum 460.
- Step 2 **BLOCKED before any GPU work (S46: must-fix, blocks the goal; not fixable inside this brief's scope).** `PROFILE=runs/kwhold/kh2.yaml python .tmp/kwhf/runjob.py kh2-score score kwhold-a-score` exited 1 after 2.8 s: `refused: profile refused: 1 problem(s) / runs/kwrefit/kr-cal.yaml:4: extends: parent profile '../../.tmp/worktrees/t032/.tmp/T-032D1/d1-cal.yaml' does not exist [parent_missing]`. Cause: the chain `kh2.yaml -> kh.yaml -> kr-cal-load.yaml -> runs/kwrefit/kr-cal.yaml -> .tmp/worktrees/t032/.tmp/T-032D1/d1-cal.yaml` ends in the t032 worktree, which existed at step D (T-KWFIX line 166: "still exists") and was removed afterwards (finished-agent cleanup, decision 73): `git worktree list` has no `t032`, no `t032` branch, no `d1-cal.yaml` anywhere under `.tmp/` or `runs/`, and `d1-cal.yaml` extends further parents in that worktree (not recoverable). Registry records hold no resolved-profile snapshot. The profile load refuses before any stage starts: **0 images scored, 0 GPU use (VRAM 0 MiB before, peak 0, after 0; no compute process), 0 VLM requests, 0 paid calls**. `runs/kwhold/kh2` still holds only the key, calibrators and registry copies (885 KB); the failed run left `runs/kwhold/kh2-score.{log,pid,samples.json,summary.json}` (a 2-line log).
- Not guessed: rebuilding `d1-cal.yaml` and its parents from `tasks/active/T-032.md` text would pin hash-affecting settings by memory (AGENTS.md section 5). Safe repairs the PM can choose: (a) restore the t032 worktree files from a backup, or (b) write a flat `runs/kwhold/kh-base.yaml` from the T-032 notes and prove it by stage-config-hash equality with the step D registry records (`runs/kwrefit/c-cal/registry`, `runs/kwhold/kh/registry`), then point `kr-cal-load.yaml` and `kh2.yaml` at it. The same break affects `runs/kwrefit/kr-cal.yaml` and `runs/kwfix/kw-cal.yaml` (any later run from them).
- `not_run`: GPU score, 5-item check, `route`, pre-count, coverage freeze (`question_count` and `question_sha256` stay `fit_from_collection`), approval gate, paid smoke, collection, step E. Ledger after: kh 460, kh2 0, sum 460 (unchanged). Written: `runs/kwhold/kh2-plan.yaml`, `runs/kwhold/kh2-smoke.yaml` (ready, untested: their parent chain is missing), `.tmp/kwhf/{runjob.py,ledger2.py,score.out}` (cited); under 1 MB in all, no data GB. No process running; GPU free.

## Option A rebuild of the lost profile chain (QA turn 2; PM ruling S46; R-001, R-004, R-006, R-031)

- **Rebuilt:** `experiments/e2elarge/kwhold.base.yaml` (tracked; extends only the tracked `configs/curation.dev.e2elarge.cal.yaml`). First broken link: `runs/kwrefit/kr-cal.yaml:5` (`extends:` now `../../experiments/e2elarge/kwhold.base.yaml`; no other line changed; `kr-cal-load.yaml`, `kh.yaml`, `kh2.yaml` untouched; `runs/kwfix/kw-cal.yaml` not edited, still broken, not in this chain). Values and their written source: ground-truth, fit design values, router-fit fitted block (`dedup`, `filters`, `router.calibrator`, `keyword_present_p_min`) = `runs/e2elarge/overlay.router.yaml` (readable); `input.sources`, `router.candidate_p_min 0.0` = `runs/e2elarge/calxb-layer.yaml`; probe `enabled true, compute cpu, cpu_processes 2, hard_negatives {200, 5}` and the three-key budget 0 = T-032 step 5 plan (`T-032.md` line 161-163) and the H2 resolved dump `runs/t032h2/resolved-h2-s7.txt` (same values for every `concepts.probe.*` key); `decision.probe.doubt_p_max` (B) from `T-032.md` line 876 ("c-cal = a-cal + B frozen from the arm (a) overlay, C sentinel") with the digits of the H2 dump (same overlay, line 889); C `confirm_p_min` stays the sentinel; `gpu_pass` clocks (unhashed) as `kr-cal.yaml`. **Not recoverable from the record:** the exact B digits of the c-cal overlay itself (taken from the H2 dump of the chain built on the same overlay); they enter only S8 and S6's probe part as the boolean "calibrator required", so every S0-S7 hash is unaffected; any later `decide` on this chain must re-prove them.
- **First attempt (without B) differed:** `router_index` `hash_parts.probe` recorded `f2a4dfd7…` vs resolved `3095504918…` (calibrator-required flag false with C and B both sentinels); S6 rewrote the index and 8 of 15 S7 chunks got new input digests (a consequence of the new index attempt). With B set the two parts are equal.
- **Proof (code's own checks, no re-implementation):** `.tmp/kwhf/kh-eq.yaml` (= `kh.yaml`, data root = a byte copy of `runs/kwhold/kh`, 43 MB, budget 0, `CUDA_VISIBLE_DEVICES=""`, so any stage needing the GPU would fail): `curation score` exit 4 (the same one `possible_dup` `not_run` as step D): S0/S1 resumed 2/2, S2 resumed 2/2 (0 written), S3 resumed, S3 probe resumed (113 concepts, 0 blocks run, 4 resumed), S4 center/pairs/clusters resumed, S5 flags/dedup_rep resumed; `curation route` exit 0: S6 resumed 2 shards, S7 `resumed: 460 queued, 0 request(s) sent` (calibration artifact `vlm_collect_haiku_e2e.json`, router and probe calibrators byte-equal to the copies; identity checks passed). A resume keeps a shard only when its recorded stage hash and input digest equal the current ones (`docs/execution.md` Stage hash). Recorded vs resolved (`.tmp/kwhf/statediff.py`, every `registry/state/*/*.json` of the original against the resumed copy):

| Stage (state dir) | Records | stage_hash equal | input_digest equal | hash_parts equal (config, libraries, code, model.*, format.*) | Output file sha equal |
|---|---|---|---|---|---|
| decode / decode_index (S0/S1) | 2 / 2 | 2 / 2 | 2 / 2 | 2 / 2 | 2 / 2 |
| gpu_pass (S2; model revisions in its hash) | 2 | 2 | 2 | 2 | 2 |
| concepts, concept_text, concept_stats, concept_scores, concept_health (S3) | 1, 1, 2, 2, 1 | all | all | all | all |
| concept_probe_plan, concept_probe (S3 probe) | 1, 4 | all | all | all | all |
| dedup_center, dedup_pairs, dedup_recall, dedup_clusters (S4) | 1, 9, 1, 1 | all | all | all | all |
| flags, dedup_rep (S5) | 1, 1 | all | all | all | all |
| router, router_index (S6) | 2, 1 | all | all | all (`probe` `f2a4dfd7…` = resolved, `probe_calibrator` `2cf53a5f…`) | all |
| vlm_calls, vlm_answers (S7) | 15, 30 | all | all | all | all |
| ground_truth | 1 | 1 | 1 | 1 | 1 |

Result: **83 of 83 records equal in every field, `diff -rq` of `shards/` and `registry/state/` between the original and the resumed copy: 0 lines.** Direct check of the one component that differed first: `.tmp/kwhf/probepart.py` (`router.run.probe_identity_of`) resolved `sha256:f2a4dfd7f7128c8a…e165bc` = recorded. Not compared: S8/S9 (step D ran none). Copy `.tmp/kwhf/khcopy` removed after the check.

(The turn 1 block and handoff of the previous section are history; the chain is repaired, see this section.)

## Option A GPU run and stop (QA turn 2; R-001, R-004, R-006, R-007, R-031, R-037, R-040)

- Step 1 GPU preflight: `nvidia-smi` before: 0 MiB, no compute process (`gpu_preflight` does not exist in this repository). Failed turn 1 run files removed first.
- Step 2 the one GPU job (`.tmp/kwhf/runjob.py`, sampling every 2 s; `runs/kwhold/kh2-score.{log,summary.json,samples.json}`): `python -m curation score --profile runs/kwhold/kh2.yaml --project-root . --run-id kwhold-a-score`, 6,000 images, 3 decode shards: **exit 4 = one `not_run` filter only (`possible_dup`: not fitted `dedup.possible_dup_band`), no failure; 2,347.7 s** (S0/S1 56.0 s, S2 779.9 s, S3 concepts 38.4 s, S4 14.7 s, S5 8.5 s, S3 probe 1,466.1 s on CPU, 300 concepts, 10 blocks). **VRAM baseline 0 MiB, peak 2,896 MiB, after 0 MiB; no compute process of mine after**; process-tree RSS peak 4,058 MB. Label: GPU live (dev, smoke profile, no timing claim).
- Step 3 5-item check (`.tmp/kwhf/sample.py` → `.tmp/kwhf/sample/sheet.png`, original beside the thumbnail S2 read, S1 features, S3 own-concept rank; first decode shard only, tables and crawl files only, never the key): `135.mailbox/004b3588fac8.jpg` mailbox, thumb faithful, own rank 1 **meets target**; `188.smokestack/07128a55003d.jpg` smokestack, rank 1 **meets target**; `229.tricycle/045812574771.jpg` tricycle, rank 1 **meets target**; `beagle/0d05dc3b7009.jpg` beagle, rank 1 **meets target**; `faces-easy/ff64e5c1ab38.jpg` a face in a face folder, rank 3 (other face-like concepts score higher; thumbnail faithful) **meets target**.
- Step 4 `route` with `runs/kwhold/kh2-plan.yaml` (budget 0, chunk set `kh2-plan`; `runs/kwhold/kh2-route.log`): exit 4 (the `not_run` is the S7 stop, as in step D): S6 done 3 shards, **bands partial 40, uncertain 5,960** (no general-only band), S7 `not_run: stopped: BUDGET_EXHAUSTED; 0 request(s) sent`. Calibrator identity checks passed. **Pre-count** (`python -m curation.vlm.precount --profile runs/kwhold/kh2.yaml --project-root .`, `runs/kwhold/kh2-precount.log`): `queue_requests` **40** (all `keyword`), `distinct_questions` **40**, `already_answered` 0, `would_send` 40, attempt upper bound 2,540.
- **STOP (brief rule: fewer than 1,000 distinct keyword questions). Class S46: accepted data limit, not a defect.** S7 asks a keyword question only for a candidate keyword of a several-keyword folder in the partial and uncertain bands; calk2 has 2 several-keyword folders of 300 (calk: 12 of 113), so 40 questions for 6,000 images (rate 0.0067 per image; calk 0.204), as the build step warned (Option A build, step 1 "Risk"). Even the maximum possible mix cannot reach 1,000 questions without more several-keyword folders; `min_rows_at_cut: 1000` stays unreachable for this input. **No freeze** (`question_count`, `question_sha256` stay `fit_from_collection`), no approval gate run, **0 paid calls**, no smoke, no collection. Ledger count after: kh **460**, kh2 **0**, sum 460 of 3,000 (unchanged).
- Written: `runs/kwhold/kh2` **112 MB (0.11 GB)** (S1-S6 state and tables, key and calibrators), logs and profiles in `runs/kwhold/` about 1 MB, the tracked `experiments/e2elarge/kwhold.base.yaml` 5 KB; the 43 MB equality copy `.tmp/kwhf/khcopy` removed; `.tmp/kwhf/tmp` removed; `.tmp/kwhf` keeps the cited scripts (`runjob.py`, `ledger2.py`, `dump.py`, `probepart.py`, `statediff.py`, `statediff2.py`, `sample.py`, `recorded.py`, `kh-eq.yaml`) and `sample/sheet.png`. No process running, VRAM 0 MiB.
- `not_run`: coverage freeze, approval gate, paid smoke, collection, step E, S8/S9, tests (no source change). Noticed, not done: `runs/kwfix/kw-cal.yaml` still extends the removed `d1-cal.yaml` (not on this chain); the c-cal overlay's own B digits could not be read (see rebuild bullet 1).

**Handoff (option A GPU, stopped at the pre-count).** Current status: chain rebuilt and proven equal; calk2 scored (S0-S5, probe) and routed on `runs/kwhold/kh2`; pre-count 40 questions, so the paid collection did not start. What was already done: rebuild and hash proof, score, 5-item check, plan route, pre-count. What the next agent must do: the PM/user decide what a 40-question collection is worth (option: collect those 40 for 40 calls and add them to the 460 of calk, giving 500 questions, still below `min_rows_at_cut: 1000`, so step E would still report `insufficient`) or choose another input with many several-keyword folders; nothing in this turn needs a rerun. What must not be repeated: do not rerun `score` or `route` on `kh2` (all shards committed); never read the calk or calk2 key before step E; do not raise the kh2 cap above 2,540.

## Option A2 merged kind (code)

### Step 0

**Goal and finish:** R-001, R-004, R-007, R-011, R-013, R-030, R-031, R-037; decisions 79, 81, 570, 607, 613, 615. Add seeded, disjoint merged folders to the existing extras path; synthetic tests, fingerprint compatibility, 3–6 scratch mutants and scoped Ruff checks pass. No data build, stage, GPU, VLM, paid call, profile or Git write.

**Source-verified answers:**
- (a) No: `extras.py:393-407,463-485` sets own `true_tags` and calls `label_table.expectation`; `label_table.py:116-124,141-147` makes a BASE row's `expected_tags` *all* folder keywords, with no unknowns. `key_label_row` preserves them (`label_table.py:301-321`); `pairs.py:148-153,117-120,663-674` grades each keyword from that union, so all members would be present. Smallest scoped fix: in extras row construction for merged BASE rows set `expected_tags` to the image's own class only and `unknown_tags` empty, retaining known tags; add a test through `key_rows`/`truth_of`/`vlm_rows` for present and absent. No install or confirm change is needed for this correction. This is the brief's construction-label semantics, not evidence that an image cannot depict multiple classes.
- (b) `cal_inputs.py:528-552` can read calls from multiple `fit.vlm_runs` data roots, but joins them to one loaded scenario's truth and concepts. Confirm CLI requires exactly one scenario (`vlm_confirm.py:620-626,640-641`); `verified_build` binds one scenario and build and `verify_installed_key` binds its key (`vlm_confirm.py:266-283,299-311,339-340`). Separate kh and new scenarios therefore cannot be pooled as one confirmation without changing provenance and cohort binding; the new root must independently reach 1,000 rows *at the cut* (`vlm_confirm.py:489-499`). A pooling redesign is outside this code-only builder goal; no confirm change proposed.
- (c) Proposed `folders.merged` count and `merged_keywords_per_folder` k (integer >= 2; required when count > 0); validate divisibility and origins. Both absent means the kind was not requested, not an operational fallback: omit both from normalized digest input and leave the old plan path/order untouched. The absence marker is **protocol-bound** legacy schema compatibility, not a selected k or hidden deployment default; explicit merged requests require k, and malformed/partial declarations are refused. Preserve old bytes and digest with regression tests; `extras.py:143-155,186-192,359-390` currently requires exact keys and hashes normalized values.
- (d) `layout.py:104-106,309-329` uses folder name itself as the sole keyword for `folder_name`, and joins keywords with the configured separator only for `text_file` or `csv`. Merged folders therefore select only those origins and refuse if neither has positive weight; no separator-bearing folder name.

**Unknowns and failure modes:** Humanized class collisions, folder-name collisions and limited per-class surplus could prevent a disjoint valid plan; refuse clearly, never reuse an input or silently weaken the requested count. Misplaced rows must use the source image's own class, including when sourced from a merged folder. The floor counts answered rows at the cut, not planned questions. Preserve old serialized plan and fingerprint; no run proves a new corpus will meet the floor. The docs procedure is `tasks/active/T-E2ELARGE-cfg.md` (linked from `docs/execution.md:18`); verify its extras section before editing.

**Questions (ranked; proposed answers for PM approval):** 1. Treat other merged members as absent construction labels even though class membership cannot exclude additional depicted objects? Proposed: yes, as explicitly requested; report this limit. 2. Pool kh with a different scenario? Proposed: no, keep current single-cohort provenance; new cohort must meet floor alone. 3. Legacy omission? Proposed: both keys absent means no merged kind; any requested merged count needs explicit k.

**Plan:** 1. In progress: PM reviews Step 0 and explicit implementation authorization. 2. Validate optional legacy schema without changing old digest or streams; add seeded disjoint member selection, balanced own images, valid origins and source-class tags for misplaced rows. 3. Correct merged BASE key rows locally in the builder and document extras spec; test end-to-end truth, validation, old fingerprints and k=3. 4. Run named test sets through the limiter, 3–6 isolated scratch mutants with import-origin evidence, and Ruff once; record configuration audit, counts, limits and `not_run`.

### Configuration impact

Builder-only `ExtrasSpec` (`experiments/e2elarge/extras.py`), not `curation.profile.approval`: new `folders.merged` and `merged_keywords_per_folder`; existing `seed`, `own_per_folder`, `misplaced_per_folder`, `keyword_origin_shares`, base folder separator and description template affect the new path. Validate k, divisibility, disjoint availability and allowed origin; example and override/refusal tests required. Legacy key absence is a protocol-bound version marker as above. Model, provider, endpoint, device, resource budgets, concurrency, timeout, lifecycle and runtime profiles are unaffected; no external API or dependency is introduced. Full row-by-row audit follows implementation.

**Status:** awaiting PM approval and the explicit `BẮT ĐẦU IMPLEMENTATION T-KWHOLD` command required by AGENTS.md. No code or tests run.

## Worker completion

- **Changes:** Appended Option A2 Step 0 and configuration impact to this task file only.
- **Checks:** Inspected the builder, key, confirmation and layout source paths; verified the task-file diff has 24 insertions before this completion entry. Tests, mutants and lint are not run before approval.
- **Cleanup:** No task scratch or processes were created; recall index was rebuilt as required by the brief.
- **Remaining:** PM approval and explicit implementation command, then implementation, documentation, tests, mutants, lint and configuration audit.

### Steps (approval follow-up)

- Step 1: PM approved the plan and confirmed decision 568 supplies the implementation command; rulings 1–6 supersede the Step 0 proposals where different.
- Step 2: Builder and initial synthetic checks drafted; next verify truth, legacy compatibility, refusal paths and formatter output.
- Step 3: Initial named suite: 172 passed, 2 failed, both the same must-fix (`Stream` labels require strings); converted all new index labels to strings and added folded-keyword disjointness across merged folders. Targeted retest is queued through the limiter.
- Step 4: Added the spec and single-cohort sizing guidance to `tasks/active/T-E2ELARGE-cfg.md`; next complete tests, mutants and audit.
- Step 5: Named suites: 174 passed in 32.27 s after the Stream-label fix; scratch mutants killed 3/3. Original HEAD scratch import produced legacy plan SHA-256 `246347176c45cac42a2a5a82261984164ed14d1fb20c16da414df3f377154b46`, matched by the changed builder (1 passed).
- Step 6: Added tests for seed, CSV/separator/template and zero count. The delta run could not set up any of its 3 tests: `PermissionError [WinError 5]` creating `.tmp/e2e/orvbop2d`; policy forbids retrying a denied operation. Those added assertions are unverified. Ruff check: `All checks passed!`; Ruff format: `2 files already formatted`.

## Completion report (approval follow-up)

**Work completed:** `experiments/e2elarge/extras.py` implements seeded merged folders, balanced member images, origin restriction, actual-class misplaced tags, merged own-key truth and summary counts. `experiments/e2elarge/test_extras.py` adds synthetic checks; `tasks/active/T-E2ELARGE-cfg.md` documents settings and single-cohort sizing. No confirmation, profile or source-package change.

**Checks (unit):** project venv, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, worktree `src` on `PYTHONPATH`, `TEMP`/`TMP` under `.tmp/t-kwhold-a2/tmp`; package origin was this worktree's `src/curation/__init__.py`. Through `test_slot.py -- python -m pytest -p no:cacheprovider -q` the four named files (`test_extras.py`, `test_extras_heldout.py`, `test_extras_fingerprint.py`, `tests/fit/test_kwhold_confirm.py`) first yielded 172 passed / 2 failed (both integer Stream labels), then 174 passed in 32.27 s after fixing them. The subsequent legacy-snapshot delta passed 1/1. Three separate scratch-copy mutant pytest runs: 3 killed / 3; each printed the scratch `extras.py` import origin. A final 3-test delta run errored at fixture setup as above; no assertions executed. Last commands `ruff check experiments/e2elarge/extras.py experiments/e2elarge/test_extras.py` -> `All checks passed!`; `ruff format --check` on those files -> `2 files already formatted`.

**Research evidence:** project-owned behavior, source-verified: `src/curation/ground_truth/rng.py:23,43` Stream labels are strings; `experiments/e2elarge/label_table.py:116-147,301-321` and `src/curation/fit/pairs.py:117-120,148-153,663-674` key truth; `experiments/e2elarge/layout.py:309-329` metadata writer; `src/curation/fit/vlm_confirm.py:266-283,299-311,640-641` one-cohort binding. No new external API.

### Configuration audit (approval follow-up)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override / refusal evidence | Retained-literal class |
|---|---|---|---|---|---|
| Merged count | extras `folders.merged` | paired, integer >= 1; shortage refused | `tasks/active/T-E2ELARGE-cfg.md` | `test_merged_plan_and_key_truth`, `test_merged_three_and_refusals`; zero-count assertion added but not run | configurable |
| Members per folder | extras `merged_keywords_per_folder` | paired, integer >= 2; own count divisible | same doc | `test_merged_three_and_refusals` k=3, bad k, missing pair, nondivisible and shortage passed before final test-only additions | configurable |
| Omitted merged keys | extras schema | both absent selects legacy protocol; one absent refused | existing specs | `test_legacy_spec_digest_is_unchanged` passed against HEAD plan snapshot and digest; partial-pair refusal passed | protocol-bound |
| Origin selection | extras `keyword_origin_shares` | positive text or CSV share required; renormalize | same doc | text override and all-folder-name refusal passed; new CSV override assertion not run | configurable |
| Seed and own/misplaced counts | extras `seed`, `own_per_folder`, `misplaced_per_folder` | existing integer validators, plus divisibility and available pools | existing extras specs | existing `test_non_default_override_changes_the_plan`, missing-key/refusal suite and merged balance passed; new seed override assertion not run | configurable |
| Separator and description | base `layout.folder_source.keyword_separator`, `description_template` | existing corpus schema and writer | existing corpus spec | new merged CSV separator/template assertion not run after fixture permission denial | configurable; incomplete evidence |
| Own-class truth and naming | construction schema and seeded `Stream` | own tag only; unknown empty; generated name token length is artifact convention | documented construction semantics | `test_merged_plan_and_key_truth` and truth mutant passed/killed | protocol-bound / artifact-bound |

**Limits:** Source sets are single-label; a member image may depict another member, yielding unknown label noise (not measured; decision 613); the run must check five merged-folder images. No measured question yield or assurance of 1,000 at the cut. The two ignored held-out spec files were not executed; legacy compatibility is proven on a synthetic pre-change plan and digest only. No data build, stages, GPU, VLM, paid calls, profile/config/digest-pin sweeps or Git writes (`not_run`: out of scope or not applicable). The initial recursive documentation search encountered an access-denied `.secrets` path; no secret contents were read, and no retry was made. The final fixture access denial and a subsequent failure to create the cleanup script mean task scratch cleanup is unconfirmed; do not retry denied operations in this session.

## Handoff (approval follow-up)

- **Current status:** BLOCKED on denied fixture/scratch access; final added assertions and complete configuration audit evidence remain unverified.
- **What was already done:** Builder code passed the named 174-test set; 3/3 mutants killed; synthetic pre-change legacy plan and digest match; Ruff clean.
- **What the next agent must do:** Resolve fixture/scratch permissions, run the last merged/legacy delta assertions, complete audit evidence and clean only owned scratch without traversing links; review the final diff. PM handles the pre-existing `.secrets/README.md` status without this worker inspecting it.
- **What must not be repeated:** Do not build held-out data, run GPU/stages or spend calls; do not rerun passed checks on unchanged bytes without a reason; no Git write by worker.

## Worker completion (approval follow-up)

- **Changes:** Builder, synthetic tests, spec procedure and this append-only report.
- **Checks:** 174 passed; three mutants killed; legacy baseline 1 passed; final test delta 3 setup errors; Ruff clean.
- **Cleanup:** Scratch removal unconfirmed after access-related failures; no process started by this task remains running.
- **Remaining:** Resolve permission failure, run unverified assertions, complete audit and review; PM owns delivery.

## Worker completion

- [x] **Changes:** Merged-folder builder, synthetic tests, spec guidance and task report.
- [x] **Checks:** 174 passed before the last test additions; three mutants killed; legacy snapshot passed; final delta had three fixture setup errors; Ruff clean.
- [x] **Cleanup:** No owned process remains; task scratch cleanup is unconfirmed after a failed cleanup-script write.
- [x] **Remaining:** Resolve fixture permissions, run the unverified assertions, complete the audit and review, and clean owned scratch; PM owns Git delivery.

### PM host run (final bytes; the worker's fixture permission denial does not apply on the host)

- `.tmp/pm-scripts/kwmg1_tests.ps1` (project venv, worktree `src;.` on `PYTHONPATH`, basetemp `<worktree>/.tmp/b`, removed after) through `test_slot.py`, `-n 2`: `experiments/e2elarge/test_extras.py test_extras_heldout.py test_extras_fingerprint.py tests/fit/test_kwhold_confirm.py` = **174 passed in 37.72 s**, including the three new tests `test_merged_plan_and_key_truth`, `test_merged_three_and_refusals`, `test_legacy_spec_digest_is_unchanged` with the final assertions (seed, CSV, separator, template, zero count). `ruff check` on both changed files: `All checks passed!`; `ruff format --check`: `2 files already formatted`. The audit rows marked "not run" above are covered by this run.

### Review of the merged kind (Codex `codex-review`; recorded by the PM: the role hook blocked the reviewer's edit and its pytest setup)

- Verdict FAIL with two P2; source review otherwise confirmed own-class-only truth, donor exclusion for merged hosts, seeded selection, the refusals and legacy digest omission. Reviewer pytest and mutants `not_run`.
- **A2-1:** a member class whose humanized name contains the configured `keyword_separator` would be split by the metadata reader (`layout.py:326`, `src/curation/concepts/discover.py:716`), so its own images would be graded absent. **PM classification (decision 613): accepted Limit, measured impact 0 for this run:** the separator is `|` (`runs/kwhold/corpus.base.kwhold.yaml:72,81`) and the class names are dataset folder names, which cannot contain `|` on Windows; the run step also counts members whose keyword contains the separator and stops if the count is above 0.
- **A2-2:** folded keyword disjointness is enforced among merged folders but not between a merged member and a plain folder chosen later (`extras.py:383`), so `red fox` and `RED FOX` could land in two folders. **PM classification: accepted Limit, impact measured on the real plan:** the run step counts folded keyword collisions across all folders of the dry plan before the build and stops if the count is above 0 (then a fix round is a must-fix).
- PM acceptance: merged with both limits and their run-time checks.
