# T-ROUTERREFIT: refit of `router.keyword_present_p_min` with more paid Haiku data (decision 452), Step 0

Kind: scout (read only, no paid or live call, no GPU, no test run, `.secrets/` not opened, no Git write). R-IDs: R-001, R-004, R-006, R-007, R-008; decisions 266, 269, 278, 319, 368, 382, 452. Worktree `.tmp/worktrees/trefit`, branch `trefit` at `2ad33a7`. Scratch: `.tmp/T-ROUTERREFIT/{countledgers,mtimes,dups}.py` (read-only counters; `countledgers.py` mirrors `src/curation/vlm/ledger.py:167` `count_names`). Data and `runs/` live in the main checkout (`D:/Project_github/image-curation-pipeline/{data,runs}`; the worktree has none).

## Step 0

### Headline: the premise of decision 452 does not match the code (needs a PM/user answer before anything is paid)

The cut `router.keyword_present_p_min` is fitted by `python -m curation.fit --router` on the **S3 SigLIP feature head** (ridge logistic, `router.calibrator`), with gold-present rows, construction negatives and agent keyword labels (Sonnet 5.5 plus Codex judges, run `t022d-kw-v1-20261114-1`). It reads **no Haiku answer**:
- `evidence/fit/routerv1-fit-1/fit_evidence.md:24` "ridge logistic regression per head fitted on dev"; `:9` labels = gold + 297 agent keyword labels; `:27` keyword test ECE 0.0497; cross-concept (`keyword_cross`) test ECE 0.05867 [0.05713, 0.06022] with 419 present / 31741 absent test rows (dev 3047 / 38465).
- `grep -i "vlm|haiku|ledger|anthropic" src/curation/fit/router.py` matches only line 286 (a docstring); `src/curation/fit/pairs.py` references the VLM only in `VlmRow`/`vlm_rows` (lines 38-61, 548-578), a different function from `router_pairs`. `docs/stages/S6` line 25: `keyword_present_p_min` drives no decision while `router.keyword_auto_accept: false`.
- Haiku answers feed a different fit: `--vlm-calls` (`vlm.calibration`, kinds own/candidate/keyword, `keyword_verification.p_min`), not this cut.
So 400 new paid Haiku requests would change **no input** of `keyword_present_p_min` (measured by grep above; a Haiku-fed variant of the router head does not exist, would be new code and a new design). I stop here per AGENTS.md section 2 (no silent guess of product semantics).

### 1. Paid-call accounting (read only; counted with `count_names` semantics: sum of block weights minus refunds)

All ledgers under `data/` and `runs/` (`python -B -I .tmp/T-ROUTERREFIT/countledgers.py data runs`; `runs/` holds none). Provider anthropic = Haiku 5.5 (model-hash dir `26f6cf65acbd6086`):

| Ledger (under `data/`) | Units | Decision / source of the cap | In the 5000 pool? |
|---|---|---|---|
| `t022b-cal/vlm-budget/.../anthropic/26f6cf65acbd6086` | **3593** | 259/266/278; `runs/collect278/refit-ledger-before.txt` "anthropic 3593 / all 3650"; `progress.md`: Phase A 2266 -> 2757 (491 incl. 20 smoke), Phase B 2757 -> 3593 (836) | yes |
| `vlm-budget-aesthetic-cand4-cloud/.../anthropic/...` | **470** (39 blocks, 16 refunds) | 339/368, "at most 500", "also count against decision 278" | yes |
| decision 319 cloud pilot: `evidence/aesthetic/cloud-smoke.json` (delta 4) + `cloud-pilot.json` (delta 60, ledger 4 -> 64) | **64** | 317/319 "inside the decision 259 ceiling" | yes; **its ledger directory is not on disk** (no anthropic ledger of 64 under `data/`; count taken from the evidence JSON, `unmeasured` on disk) |
| **Used in the 5000 pool** | **4127** (3593 + 470 + 64) | | remaining 5000 - 4127 = **873** |
| `vlm-budget-aesthetic-aesscore/.../anthropic/...` | 901 (23 refunds) | decision 377: "from the remaining decision-364 allowance" (`T-AESSCORE.md:238`) | no (E2E allowance) |
| `e2elarge-cal` 9678, `e2elarge-run` 9252, `e2elarge-smoke/work` 49 | 18979 | decisions 359/364/372 (50000) | no; with aesscore 901 = 19880 of 50000 |
| `e2elarge-al/cal` 9678, `e2elarge-al/held` 9252 | not counted | `dups.py`: object names identical to `e2elarge-cal` / `e2elarge-run` (610/610 and 580/580 common, 0 only-a, 0 only-b; different inodes, nlink 1): copies, not new calls | no |
| `t022b-cal/.../gemini/0c0cf0da093cb637` | 2 | Gemini, not Haiku | no |
| openai_compatible ledgers (local llama-server: b2p3 2698 + 2682, e2e-smoke 14, t-e2e-smoke-4 351, t014-pilot 87, t022a-silver 1872, t022b-cal 2171, aesthetic-local 5 + 405) | not paid | local backend | no |

Notes: (a) `runs/collect278/ledger-after.txt` is a stale copy (identical to `ledger-before.txt`, 2266); the true post-collection count is `refit-ledger-before.txt` 3593 (consistent with the file mtimes: 2266 objects dated 15-16 Nov, 1327 on 17 Nov 00:00-01:59). (b) The ledger shows 2266 before decision 278's collection while decision 278/266 recorded 2247: the ledger is 19 higher (unexplained, `unmeasured`; I use the ledger, the conservative figure). (c) Decision 382's 20% margin is not used in this plan.

**Projection:** 4127 + 20 smoke + about 400 = **4547 <= 5000** (margin 453; 873 free). It would FAIL only if the 901 aesscore units were counted in the pool (5028 used, 5448 projected); decision 377 text puts them in decision 364's allowance, so I keep them out, but the PM should confirm that reading. Smoke and the 400 are counted separately (conservative; Phase A's 491 included its 20-smoke).

### 2. Data plan (no data fixed yet; depends on the answer to Q1)
- If the target is the S3 router head (what the cut really is): no paid call. Weak population = `keyword_cross` rows (the head's cross ECE 0.0587 vs own-population rows; 419 present test rows vs 31741 absent, the base rate is 1.3% so the bins are sparse). New data would be more gold images of multi-keyword / sibling folders from gold `dataset/` (R-007, never the held-out test split) with S3 scores already computed (`T-022d` F2: no recompute), labelled by the existing two-judge agent run (Sonnet + Codex, quota not paid Haiku). Selection count and which folders: `unmeasured`; planned measurement = count gold images per folder not yet in the 14 scenarios `fit_evidence.md:8` and their cross-keyword candidates.
- If the target is a Haiku-fed keyword probability (`vlm.calibration` keyword kind, `keyword_verification.p_min`): the paid path is `--vlm-calls` (collection by S7 over scenario sources, as `runs/collect278`; 14 sources, `data_root` `data/t022b-cal`). That is a different cut and different gate; it would not change 0.6349.

### 3. Commands (existing; flags from `python -m curation.fit --help` and the cited run records)
- Router refit (free, CPU), from `T-REFIT-KW.md:15,140`: `PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src CUDA_VISIBLE_DEVICES=-1 .venv/Scripts/python.exe -B -m curation.fit --profile <scratch cell.yaml> --project-root . --run-id <id> --overlay configs/curation.dev.fitted.yaml --router --router-only --keyword-labels t022d-kw-v1-20261114-1 --concept-labels t-noise-kw-1 --scenario <14 ids>`. `storage.data_root: data/t022b-cal`. The scratch chain `.tmp/T-REFIT-KW/` **no longer exists** (checked), so it must be rebuilt from the tracked `configs/curation.dev.fitted.yaml`: `unmeasured` until rebuilt. The approval gate refuses for the missing manifest (T-REFIT-KW:153, a PM decision pending).
- Haiku collection + VLM fit: fit side `python -m curation.fit --profile .tmp/collect278/fit.yaml --project-root . --run-id c278-refit1 --overlay <overlay> --scenario <ids> --vlm-calls` (`runs/collect278/plan.md:194`). The collection/route CLI used by `.tmp/collect278/phase.sh` is **not** recovered (script gone): its exact flags are `unmeasured`; planned measurement: read `--help` of the S4-S7 route CLI before any call. Not invented here.
- Resume without paying twice: S7 stores each answer under `vlm_calls.ask_key` (`fit/pairs.py:562-563`), the same question is a stored answer, not a new request; the ledger counts every sent request with no refund of drawn units (`ledger.py:71`). A rerun on the same `data_root` reuses stored answers (assumption until the 20-request smoke shows 0 new ledger units on a repeat).

### 4. Acceptance test (to run after approval)
Fit evidence for the same gate as today: keyword head test ECE with its bootstrap interval (`fit.calibration.bootstrap_resamples` 1000) <= `ece_max` 0.05 under `fit.confirm` (today `point_estimate`: 0.0497 [0.0484, 0.0510]) and also reported per role (cross ECE today 0.0587; target <= 0.05, a design target not a measurement); then the cut and its precision/recall on the test split (today dev 5260/5313 = 0.9900, test 6062/6063 = 0.9998 by `fit_evidence.md:78-79`; R-001 recall to be reported at the cut). If ECE still fails: no calibrator is written, the cut stays the sentinel (`fit_from_gt`) or the current 0.6349 is kept as the dev value with its "marginal" flag, `ece_max` stays 0.05 (decision 269; R-004). The PM chooses between those two; I propose the sentinel.

### 5. Code change
Expected none for the router refit (`--keyword-labels`, `--router-only` exist). A Haiku-fed router head would be new code on a paid path: it needs an Opus pre-mortem first (decision 347). Config rows: none changed in this turn.

### Questions (ranked, with proposed answers)
1. **Which cut does decision 452 mean?** The cut is not Haiku-fed (see Headline). Proposal: refit it free with more gold-labelled cross-concept keyword rows (agent-judged), pay nothing; paid Haiku stays reserved for the `--vlm-calls` kinds.
2. If the user still wants paid Haiku for this cut: confirm a new design (Haiku keyword probability as a router feature); proposal: no, it adds a paid dependency to a CPU head (R-006 limits S7 to uncertain bands).
3. Are the 901 aesscore units outside the 5000 (decision 377)? Proposal: yes; if not, nothing paid fits (5448 > 5000).
4. Rebuild the scratch profile chain and accept the manifest-gate refusal (decisions 172/220 as in T-REFIT-KW)? Proposal: yes.
5. The 19-unit ledger vs decision-record gap (2266 vs 2247) is unexplained; proposal: keep the ledger figure.

## Run (2026-11-23, QA FEEDBACK: free refit approved; PM answers 1-3 accepted; manifest-gate refusal accepted as for fit-4 and T-VLMCAL, STATUS near line 138)

**Result: STOP, no refit.** New gold-labelled rows beyond the current fit = **0** (measured below), so the refit could only reproduce `routerv1-fit-4`. No paid call, no GPU job, no process started (no PID to stop), approval gate not run (no fit was started), no committed value changed.

**Measurement (read only, `.tmp/T-ROUTERREFIT/roles.py`, `ls`/`find` counts):**
| Source | Available | Used by the current fit (`routerv1-fit-4`, `fit_evidence.md:8`) | New |
|---|---|---|---|
| Scenarios under `data/t022b-cal/ground_truth/` | 14 (`ls`) | 14 (same ids) | 0 |
| Gold files in `dataset/real_dataset/` (43 folders) | 1417 (`find -type f`) | all 1417 present in the gold baseline copy `sc-d0bc086ce2646b01` (`find` 1417 files; count-equal, not hash-compared) | 0 |
| Keyword agent labels `data/t022b-cal/review/` | one keyword run `t022d-kw-v1-20261114-1` (297 labels) | same run | 0 |
| Concept labels | one run `t-noise-kw-1` | same run | 0 |
| Other review runs (`t022a-silver-dev-20261115-1`) | silver (not keyword) | not a keyword source | not applicable |
Any further gold needs user annotation (R-007) and new S2/S3 scores need a GPU job (not allowed here), so there is no free source of new rows. Expected ECE change from the row count: none (same rows, deterministic fit); for scale, the current test interval is [0.0440, 0.0520] (half-width 0.0040 on 5914 present + 417 absent test rows, `fit_result.json` `counts.keyword`).

**Premise corrections found (need the PM's attention):**
1. The cut 0.6349 and the cross ECE 0.0587 belong to `routerv1-fit-1` (older design). The latest fit `routerv1-fit-4` (`configs/curation.dev.fitted.yaml:77`, option (a) of `T-REFIT-KW.md:107`) does **not fit cross rows** (`counts.keyword.cross_rows_not_fitted`: dev 41512, test 32160) and fits the S6 population only: own gold present test 5900, own agent 16, own wrong-folder absent 415. There the keyword test ECE is **0.04747 [0.04405, 0.05203]** (overall) and `keyword_cross` is not measured at all. Per role in fit-4: `keyword_own_gold` ECE 0.0645 [0.0608, 0.0682] (all present rows, 0 absent), `keyword_own_wrong_folder` 0.217 [0.188, 0.248] (415 absent), `keyword_own_agent` 0.091 [0.002, 0.237] (16 rows).
2. In fit-4 the cut is **unconfirmed** (`fit_evidence.md:19,81`: test precision 5554/5617 = 0.9888 < 0.99; cut 0.672419 per `T-REFIT-KW.md:158`) and `router.keyword_present_p_min` is not in `configs/curation.dev.fitted.yaml` (grep: no match; only `curation.dev.e2elarge.yaml:77` holds 1.0). So the committed state is already the sentinel for this key, and STATUS line ~287 (0.6349 "marginal") describes fit-1, not what is committed. The point-estimate gate passes (0.0475 <= 0.05) but the upper bound 0.0520 is above it.

**Options for the PM/user (none run):** (a) keep the sentinel (current state) and update the STATUS wording; (b) accept the `point_estimate` pass for the calibrator only (already so) and leave the cut unconfirmed; (c) T-FITCV `fit.confirm_scope: folds` / `fit.replicated_rows: once` change the estimate, not the data, and need a PM decision first (STATUS "Router and fits" line); (d) more own-population absent rows (415 test, from wrong-folder scenarios) need new labelled data: user annotation plus a GPU S3 job, `unmeasured` cost.

## Steps
1. Counted all ledgers (read only): used 4127 of 5000 (+ 64 on evidence only); projection 4547.
2. Found the router cut reads no Haiku data; stopped for PM approval. No paid call made, no process started, no test run.

Noticed, not done: `runs/collect278/ledger-after.txt` is stale; `decision 452` row says `applied: pending`.
