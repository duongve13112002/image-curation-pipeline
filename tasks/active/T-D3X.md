# T-D3X: the best measured way to remove off-topic images now kept `uncertain` (decision 549)

## Brief header

- **Goal:** measure the candidate directions (a) router.absent refit, (b) fresh ground truth, (c) agent review of the monitoring sample; keep the best measured one; build only if a change is needed and confirmed.
- **Done check:** a comparison table (off-topic removed of off-topic `uncertain`, correct lost, Wilson 95%, on a test side used once) with log paths, and a verdict; a build only with red-first tests.
- **Scope:** worktree `.tmp/worktrees/d3x`, `runs/d3x/`, copies of evidence; `dataset/` read only; paid calls only after a pre-count, STOP above 500.
- **R-IDs:** R-001, R-004, R-007, R-032, R-034; decisions 291, 516, 535, 543, 544, 549.
- **Trivial:** no. Step 0 written, then continued (scope approved by decision 549).

## Step 0

### Measured facts this plan rests on (sources in `tasks/active/T-032.md`)

- H2 (re-mixed held-out, seen images): off-topic `uncertain` 42/42, of which **healthy 10, unhealthy 32**; correct `uncertain` 114 (healthy 19, unhealthy 95) ("H2 S7 run round").
- The D1 removal pair (`decision/policy.py` `_own_state`: VLM `q <= decision.vlm_absent_p_max` **and** `p_own <= router.absent_p_max`, band `uncertain`) needs an S7 own answer; S7 skips `folder_review` rows (`vlm/stage.py:343`), so it **can act on healthy folders only: at most 10 of the 42 H2 off-topic `uncertain`**.
- `router.absent` (existing fit, all own pairs, one cal split): cut 0.4287 on the **refit** calibrator scale (`bea60638`), not the S6 scale the shards were scored with (`9f5b578e`, restored); test 1777/1819 = 0.9769 [0.9689, 0.9829] < 0.98 (D1 step 4).
- D3 option B (`runs/t032d3/fit.json`): healthy acting test 28 correct < floor 30; healthy all pairs `p_own` test 588/602 = 0.977; unhealthy `p_probe` 0.975.
- The cal test side has been read by the D1 router fit, worker 11 and D3B: it cannot be the "test side used once" for any new cut.
- H2 and cal share the S6 router calibrator (`router_calibrator.json` sha `9f5b578e…` in both `data/e2elarge-h2-run` and `runs/t032d1/c-cal`), so a cut on S6 `p_present` fitted on cal applies to H2 unchanged.
- Review machinery (contracts/README.md, S8 and review tables): `uncertain` rows are `flagged` in `review_queue`, the pool of the monitoring sample `review.monitor_sample_max` (e2elarge 500 > H2's 189 `uncertain`); an agent `reject` removes only with `decision.reject_min_judges` (>= 2) independent judge families and no `keep`.

### Unknowns and failure modes

1. **The recall rule is a near coin flip at the target** (`fit/cal_cuts.py:155-162`: the dev cut is the extreme one losing exactly up to `floor(0.02 n)`; confirmation `point_estimate` then asks test recall >= 0.98 of a cut whose true recall is about 0.98). More data narrows the interval but does not raise the pass rate; to be measured, not assumed.
2. Population choice for `router.absent_p_max` (all own pairs, healthy class, healthy `uncertain` band): smaller populations may fall under the floor 30 on the test side.
3. H2 as the fresh confirmation side: its healthy absent count may be below 30 (floor), giving `not_run`.
4. Fresh ground truth (b): every `dataset/` folder is already used (decision 518: 13 cal, 30 held-out); a new mix reuses seen images; new bytes need S1-S6 on the GPU (not authorized here), and S7 calls.
5. (c) needs two independent agent families per item; agent accuracy against gold is not measured anywhere (no source found by recall or grep), so its effect can only be bounded.

### Questions (ranked, with the choice taken; user away, decision 78)

1. Which test side confirms a refit cut? *Taken:* fit on **cal dev only** (S6 `p_present` scale), confirm once on **H2** (never used for any router cut; key `75bc13b7…`; `1a8eb3c7…` never read); every H2 number labelled "re-mixed held-out (seen images)".
2. Which populations? *Taken:* existing rule (recall_cut + small_reason + `fit.confirm`) on (P1) all labelled own representatives, (P2) healthy class, (P3) healthy band `uncertain`; plus the existing `folds` method (`fit.folds.k` over whole folders) on cal dev as a stability check. No new rule (decisions 516, 535).
3. A refit that confirms needs no new key when P1 is used (`router.absent_p_max` exists); P2/P3 would need a per-class key: built only if it confirms and wins.
4. (b) without GPU: *Taken:* design and size only (Wilson half-width), pre-count `not_run` (needs S6 of a new root); 0 paid calls.
5. (c): *Taken:* estimate only from counts (no live review), bounds stated.

### Plan

1. `.tmp/T-D3X/rows.py`: per labelled occurrence on cal (`runs/t032d1/c-cal`, read only) and H2 (`data/e2elarge-h2-run`, read only): label, split, health, band, representative `p_own`, folder; S8 replays at router cuts (0 VLM requests, nothing written).
2. `.tmp/T-D3X/fit_a.py`: the cuts on cal dev for P1-P3 and folds; one H2 confirmation read; the D1 pair effect on H2 (off-topic removed of `uncertain`, correct lost, Wilson).
3. If (a) does not confirm: (b) sizing; (c) estimate; comparison table; verdict.
4. A build only if one direction confirms and needs code or profile; else STOP and report.

**Finish line:** the table in `## Results` with log paths under `runs/d3x/`, 0 VLM requests unless a pre-count is recorded, and the four labels.

## Steps

- Step 1 (rows): `.tmp/T-D3X/rows.py` replays S8 read only (0 VLM requests, `Storage.open_read_only`). H2 at the chain cut 0.0 reproduces the scored H2 numbers exactly (off-topic 42/42 `uncertain`, correct 114 `uncertain`, 7 removed; `runs/d3x/h2-rows0.log`); cal 2,410 labelled rows (`cal-rows0.log`). Free RAM 13.0-14.7 GiB, commit 18.3-20.6 GiB before each run.
- Step 2 (a): `.tmp/T-D3X/fit_a.py` (`runs/d3x/fit_a.log`, `fit_a.json`): cuts on cal dev with the project's `recall_cut`/`small_reason`/`meets`, H2 read once as the test side; H2 effect by replay at each cut (`h2-rows-cuts.log`), cause in `diag.log`. (b) and (c) sized from these counts; no paid call, no GPU.

## Results (CPU only, 0 VLM requests, 0 paid calls, no GPU, nothing written to any store; cal test not read)

Rule from the profile: `decision.recall_target` 0.98, `fit.confirm` `point_estimate`, Wilson 95%, floor 30. Points = S6 `p_own` (scale of `router_calibrator.json` `9f5b578e`, shared by cal and H2) of labelled representatives. H2 numbers are **re-mixed held-out (seen images)**; H2 is the test side, used once.

### (a) `router.absent_p_max` refit

| Population (cal dev fit) | Cut | Dev kept | H2 kept (recall) [Wilson] | Rule status | Folds on cal dev (k 5, need 4) | H2 off-topic removed of 42 `uncertain` | H2 correct lost (non-duplicate) |
|---|---|---|---|---|---|---|---|
| P1 all own representatives | 0.3996 | 1229/1254 | 489/497 = 0.9839 [0.9686, 0.9918] | **confirmed** (point estimate) | 2 of 5 confirm, OOF 1223/1254 = 0.9753 [0.9651, 0.9825]: **unconfirmed** | **2/42 = 0.048 [0.013, 0.158]** | **0/504 [0, 0.0076]** |
| P2 healthy class | 0.6180 | 765/780 | 356/386 = 0.922 [0.891, 0.945] | `not_run`: H2 10 absent < 30 (and recall would fail) | n/a | 2/42 | 0/504 |
| P3 healthy, band `uncertain` | 0.5218 | 604/616 | 314/318 = 0.987 | `not_run`: H2 7 absent < 30 | n/a | 2/42 | 0/504 |

- **The rule is a coin flip at the target (unknown 1, measured):** on 400 random halvings of the cal dev folders, the single-split rule confirms **205/400 (51%)** for P1. P1's H2 pass is one such draw; the folds procedure on the same dev rows fails. More ground truth narrows the interval but does not change these odds.
- **Ceiling of the D1 pair on H2 (`diag.log`):** of 42 off-topic `uncertain`: healthy `uncertain` 7, healthy `partial` 3, unhealthy `partial` 29, unhealthy `uncertain` 3. S7 never asks unhealthy folders (`vlm/stage.py:343`) and `_own_state` applies the pair to band `uncertain` only, so only **7** are reachable and **35** are not. At the P1 cut 5 of the 7 have `p_own` <= cut; 2 are removed (`NO_MATCH`); the other 3 keep `UNCERTAIN_CONCEPT` (VLM `q` above 0.125 or an asked candidate left in doubt, `policy.py:584`; not split further). Even P2's looser 0.618 removes the same 2.
- **Adoption path does not exist yet:** `python -m curation.fit --router` refits the calibrator (D1 step 4: `9f5b578e` → `bea60638`), so it cannot emit a cut on the S6 scale the shards use; adopting 0.3996 needs a fit on the frozen S6 calibrator (new code) or an S6 rerun on the new calibrator (then the cut must be refit). Changing `router.absent_p_max` also enters the S6 stage identity (`router/run.py:138`; band `absent` stays off by `absent_proto_cos_max` -1.0, `bands.py:62-66`) and moves the S7 priority midpoint (`router/settings.py:215-219`, `bands.py:84`), so S6 reruns and the S7 order changes (stored answers should be reused by request hash: assumption, not measured).

### (b) Fresh ground truth (design and size only; `not_run`)

- Every `dataset/` folder is already used (decision 518: 13 cal, 30 held-out), so a new mix gives new pairs of **seen images**, not fresh images; new augmented bytes need S1-S6 on the GPU (not authorized here), and the S7 pre-count needs that S6 (so `not_run`).
- Size for Wilson 95% half-width: recall near 0.98 → 0.01 needs about 753 present pairs, 0.005 about 3,012; an off-topic removal rate near 0.5 → 0.10 needs about 96 off-topic `uncertain`, 0.05 about 384 (H2 has 42). H2 cost 1,248 S7 requests for 675 key rows (about 1.85 per labelled row), so 3,000 pairs ≈ 5,500 paid calls: above the 500 STOP of this task; inside the 10,000 cap of decision 519 (1,226 spent on H2; 0 in this task).
- Effect on (a): narrower intervals only; the 51% pass rate and the 7-of-42 ceiling stay.

### (c) Agent review of the monitoring sample (estimate only; no live review)

- Supported today (contracts/README.md, S8 and review tables): `uncertain` rows are `review_queue` status `flagged`; `review-export` writes `batch-<n>.parquet` and contact sheets of the monitoring sample (`review.monitor_sample_max` 500, `monitor_sample_seed`); `import_verdicts` fills `agent_reviews`; S8 reruns. A removal needs `decision.reject_min_judges` (>= 2) independent agent families rejecting and none keeping (`REVIEW_REJECT`); one reject leaves `UNCONFIRMED_REJECT`. No code change needed.
- Reach on H2: all 189 `uncertain` fit in one sample (189 < 500), so it reaches **all 42** off-topic (including the 35 unhealthy or `partial` ones the D1 pair cannot reach) and all 114 correct `uncertain`. Effect = 42 x P(both families reject an off-topic); loss = 114 x P(both reject a correct). **Agent accuracy against gold is not measured anywhere** (recall and grep: none), so the estimate is the bound 0-42 removed: `cannot tell`. Scale limit: at production size the sample stays at `monitor_sample_max` per run (decision 291), so (c) removes at most that many per run.
- Cost of the measurement: 2 agent families x 189 items (about 10 contact sheets each), agent CLI quota, 0 paid API calls.

### Verdict

- **Best measured: (a) P1, +2 of 42 off-topic removed on H2, 0 correct lost.** It is not built: (1) the existing fit cannot produce the value on the S6 scale (new code or an S6 rerun needed); (2) its two existing confirmation methods disagree (test split passes, folds fail) and the split rule passes 51% of the time, so adopting it means choosing the method after seeing both (the overfitting decision 549 warns about); (3) its ceiling on H2 is 7 of 42 by construction.
- **Largest lever: (c)**, the only direction that reaches the 35 unhealthy or `partial` off-topic rows, with no code change; its value is unmeasured. Recommended next: one live two-family review of the 189 H2 `uncertain` (R-034), scored against the H2 key (agents never scored on their own family's labels, R-007).

## Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Recall target, confirm rule, intervals, floor, seed | `decision.recall_target`, `fit.confirm`, `ground_truth.intervals`, `ground_truth.min_items_per_class`, `ground_truth.seed` (existing) | existing | read from `.tmp/worktrees/t032/.tmp/T-032D1/d1-adj.yaml` | n/a (no tracked change) | configurable |
| `FOLDS_K` 5, `FOLDS_MIN` 4, `HALVINGS` 400 in `fit_a.py` | none (scratch experiment) | n/a | shape example `configs/curation.example.yaml:742` | n/a | test-only |
| H2 S8 values and key prefixes in `rows.py` | copies of `runs/t032h2/resolved-h2-s7full.txt`, `verify_build.txt` | asserted B equals the profile's | scratch | n/a | test-only / artifact-bound |
| `router.absent_p_max` refit | not changed (no build) | — | — | — | — |

No production code, tracked profile, key, default or stage hash changed.

## Checks

- pytest, configs sweep, `test_config_key_effect`, digest pins, mutants, ruff, format, mypy: `not_run`: no tracked source, test or profile changed (only this task file); scratch scripts are not part of the package.
- Cleanup: the row JSON files (1.2 MB) and `.tmp/T-D3X/t` were deleted; `rows.py` regenerates them; the scripts stay in `.tmp/T-D3X/`, the logs and `fit_a.json` in `runs/d3x/`. No process left running.
- 0 VLM requests (replays only), 0 paid calls, no GPU, held-out key `1a8eb3c7…` never read (rows.py refuses any key but `75bc13b7…`), cal test not read.

## Handoff

- **Current status:** experiment done, STOP. (a) P1 removes 2/42 H2 off-topic `uncertain` with 0 correct lost, but is not adoptable as is; (b) `not_run` (GPU, seen images, > 500 calls); (c) unmeasured, the only direction reaching the other 35 of 42. Nothing built.
- **What was already done:** S8 replays on cal and H2 (validated against the H2 score), the (a) fits on three populations with H2 confirmation, folds and the rule's pass rate, the H2 ceiling diagnosis, (b) sizing, (c) reach and bounds.
- **What the next agent must do:** PM and user choose: (1) a live two-family agent review of the 189 H2 `uncertain` to measure (c) — recommended; (2) adopt (a) P1 via a frozen-calibrator router fit (new code) for +2/42; (3) D2 (S7 on unhealthy folders, paid) is the only VLM route to the 32 unhealthy rows.
- **What must not be repeated:** the replays, the (a) fits and the H2 read for `router.absent_p_max` (H2 is now used once for it).
- **Noticed, not done:** the existing `router.absent` fit refits and overwrites `router_calibrator.json` while S6 shards keep the old scale (D1 step 4 already noted); the split rule's 51% pass rate applies to every recall cut confirmed by `point_estimate`, not only this one.
