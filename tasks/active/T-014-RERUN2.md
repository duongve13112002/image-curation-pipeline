# T-014-RERUN2

T-014 pilot rerun with the calibrated local VLM (decision 287) and the fit-4 health operating point (plan row 8e); brief from the PM.

## Brief header
- **Kind:** run (dev GPU smoke). R-001, R-004, R-006, R-031, R-034, R-040; decisions 86, 88, 210, 223, 266, 287, 291, 292, 305, 307, 308. Main `63baae9`.
- **Goal:** (1) one try of the per-kind local `llama-server` first-token calibration on the T-VLMKINDS collection set, adopted per kind only within `fit.calibration.ece_max` 0.05; (2) the T-014 pilot chain (route, decide, review-export, apply dry run) on current main, references off; (3) comparison with T-014-pilot and T-014-rerun.
- **Done check:** brief's list (calibration evidence per kind, comparison table, VRAM lines, PIDs, GB written, scratch removed, `## Handoff`).
- **Scope:** scratch profiles and scripts under `.tmp/T-014-RERUN2/`, run logs under `runs/t014-rerun2-2026-11-18/`, new chunk sets in `data/t022b-cal`, a new data root `data/t014-rerun2/`, this file. **Out of scope:** source, tests, `configs/`, any paid call, apply `--execute`.

## Step 0

**State: read-only so far** (reads, `--help` of `curation.fit` and `fit collect-artifact`, `nvidia-smi` 0 of 8151 MiB). Nothing written except this file. About 20 tool calls.

### Collection set (the T-VLMKINDS per-kind fit set)
- **Sources:** the three `wrong_folder` scenarios in `data/t022b-cal`: a `sc-6333676d054a2b1b`, b `sc-a5b968921837a27d`, c `sc-9915e4ddefdfa4da` (decision 266). Haiku profiles `.tmp/vkfit/f-{a,b,c}.yaml` → `.tmp/vkrun/p4-*.yaml` → `.tmp/T-VLMCAL/vlmcal-m2-full.yaml` → `.tmp/T-ROW8B/row8b.yaml` → `configs/curation.dev.fitted.yaml`; `max_calls_per_cluster` 2, probes seed 1, other 0.08, own 0.05, `top_candidate`.
- **Requests:** the 396 are only the *new paid* ones; the fit used every queue row. Haiku queues: a 1535, b 1758, c 1540 (sum 4833, shared questions once). Labelled rows the Haiku fit read (dev | test, present + absent): own 357+65 | 437+88; candidate 46+342 | 60+404; keyword 229+73 | 40+44 (2185 rows; `T-VLMKINDS.md:460,576-580`).
- **Label provenance:** gold structure of the user's `dataset/real_dataset/` mixed into scenarios (`labels_gt`). Present = the gold folder. Own absent = `own_wrong_folder` (pessimistic). Candidate and keyword absent = construction negatives (key names no such tag). No label comes from a model: Haiku answers are not labels, and no Qwen-family output labels anything. So R-007 holds. Known noise: 4 of 5 opened wrong-side negatives were label errors (`T-VLMKINDS.md:584-587`), so false-accept counts are upper bounds.
- **Entry points:** queue `src/curation/vlm/stage.py:322` (`build_queue`), S7 `stage.py:755` (`run_adjudication`), per-kind start check `stage.py:772-778`, collection file `src/curation/fit/collect.py:69`, fit `src/curation/fit/vlm.py:345` (`fit_vlm`; `ece_max` at `vlm.py:240,266`), CLI `src/curation/fit/__main__.py:36`.

### Commands (env: `.venv/Scripts/python.exe -B`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=src`; `TEMP`/`TMP` = `.tmp/T-014-RERUN2/tmp`; logs, `pids.txt`, VRAM samples in `runs/t014-rerun2-2026-11-18/`)
1. **Preflight (once):** model files by size and SHA-256 against the T-022a record (`.tmp/T-RCON-SMOKE/verify_models.py`, no download); `nvidia-smi` baseline; port 8089 free; `run_approval_gate.py check --run t014-rerun2 --profile .tmp/T-014-RERUN2/l-a.yaml` (expected: the known missing-manifest refusal; recorded, not bypassed); SHA-256 of every profile.
2. **Local collection profiles** `l-{a,b,c}.yaml` extend `.tmp/vkfit/f-X.yaml`, with these differences only:
   - `vlm.roles.{scorer,keyword_scorer}.backend: main`, with the sampling and mode of `configs/curation.dev.fitted.yaml` (`score_first_token`) instead of row8b's cloud nulls;
   - `vlm.stage.chunk_set: <scenario>-local` (the Haiku sets stay untouched);
   - `vlm.stage.calibration_artifact: vlm_collect_local.json`;
   - `budget_calls: {main: <main ledger objects now + measured new count>, cloud_claude: 0, cloud_gemini: 0}`.
   `python -m curation.fit collect-artifact --profile .tmp/T-014-RERUN2/l-a.yaml --project-root . --run-id t014r2-collect --name vlm_collect_local.json`.
3. **Job 1 (GPU, then STOP):** server with the N171 flags of T-RCON-SMOKE d2 (`--help` re-read), PID recorded. Then, per source in turn: `.tmp/vkrun/s456.py l-X.yaml t014r2-s456-X` (S4-S6 on CPU), `.tmp/vkrun/count_s7.py` (queue count and overlap with the Haiku queue by content, kind, concept and keyword), and `python -m curation route --profile .tmp/T-014-RERUN2/l-X.yaml --project-root . --run-id t014r2-col-X`. Then stop the server by PID, and check the port and VRAM.
4. **Fit (CPU):** `python -m curation.fit --profile .tmp/T-014-RERUN2/fitl.yaml --project-root . --run-id t014r2-vlmfit-1 --overlay .tmp/T-014-RERUN2/overlay.yaml --scenario sc-6333676d054a2b1b --scenario sc-a5b968921837a27d --scenario sc-9915e4ddefdfa4da --vlm-calls`.
   - `fitl.yaml` extends `l-a.yaml`, with `fit.vlm_artifact: vlm_fitted_local.json` and `fit.vlm_runs` = the three `-local` sets (`data_root: null`).
   - `fit.calibration.ece_max` 0.05, `vlm_precision_min` 0.99/0.99/0.99 and `min_items_per_class` 30 are inherited unchanged.
   - Evidence and report roots go under `runs/t014-rerun2-2026-11-18/fit/`.
   - The overlay is a scratch copy of `configs/curation.dev.fitted.yaml`; `configs/` is never written.
   - Recorded: the ECE per kind, the rule that chose each entry (map or identity), the cuts, and the SHA-256 of the evidence report and of `vlm_fitted_local.json`.
5. **Job 2 (GPU, then STOP):** pilot `score` into the new root: `python -m curation score --profile .tmp/T-014-RERUN2/r2.yaml --project-root . --run-id t014r2-score-1`, with the sampler. This is T-RCON-SMOKE row b; S1-S5 are needed because the root is new.
6. **Job 3 (GPU route, then CPU):**
   - `copy_cal` puts the fit-4 router calibrator in the new root, plus `vlm_fitted_local.json` if it is adopted.
   - Server (PID recorded), then `route --profile r2-collect.yaml --run-id t014r2-route-1`, then the server is stopped by PID.
   - `decide --run-id t014r2-decide-1`, `review-export --run-id t014r2-review-1`, then `python -m curation.apply run --profile r2-collect.yaml --project-root .` (no `--execute`).
7. **Compare (read only):** adapt `.tmp/T-014/compare_rerun.py` and `.tmp/T-RCON-SMOKE/compare_rc.py` against `t014-decide-1`, `t014r-decide-1` and `t014r2-decide-1`. Add the foreign keeps one by one, the R-001 check and S7 calls by kind, then a 10-item sample with verdicts.
`--help` of `score`, `route`, `decide`, `review-export`, `apply run` and `llama-server` is read before first use.

### Profile diff against T-014-rerun (`.tmp/T-014/pilot-*-rerun.yaml`)
The new profiles `r2.yaml`, `r2-route.yaml` and `r2-collect.yaml` are copies of T-RCON-SMOKE's `rc*.yaml`, the newest main chain with references off and the decision 307 root rule merged. Differences from T-014-rerun:
- `router.candidate_p_min`: 0.00867972 (uncommitted) → **0.008943302036629075** (committed fit-4).
- `concepts.health`: `min_coherence` 1.0 → **0.90**, with `coherence_rank_fraction` **0.4878** (fit-4 operating point, inherited from `configs/curation.dev.example.yaml:88-89`).
- `decision.vlm_candidate_present_p_min` 1.0 and `vlm_candidate_absent_p_max` 0.0: new keys, the decision 308 smoke values.
- `info_root: null` on both sources.
- `storage.data_root` → `data/t014-rerun2/work`; the three `apply.*` roots → `data/t014-rerun2/…`.
- If a kind is adopted, `vlm.stage.calibration_artifact: vlm_fitted_local.json` (else `vlm_collect.json`, the identity map), plus the cuts the fit *confirmed*.
- Unchanged (smoke-only, as T-014-rerun): `router.present_p_min` 1.0, `absent_p_max` 0.0, `absent_proto_cos_max` -1.0, own `decision.vlm_present_p_min` 1.0 and `vlm_absent_p_max` 0.0, keyword `p_min` 1.0, the five filters off, and cap `main 1200`, cloud 0.

### Fit-4 values used
- `router.candidate_p_min` 0.008943302036629075 (`configs/curation.dev.fitted.yaml:117`).
- Health 0.4878 / 0.90.
- The fit-4 router calibrator copied from `data/t022b-cal`, as in T-RCON-SMOKE.
- `router.candidate_strong_p_min` stays the sentinel `fit_from_gt` (unconfirmed; S8 sends score-evidence retags to review).
- `router.keyword_present_p_min` stays the sentinel (tolerated with auto-accept off).

### Data roots and run ids
- Calibration: in place in `data/t022b-cal`, with new chunk sets `<scenario>-local` and the local answers and `main` ledger objects added. S4-S6 states are rewritten per source, as the Haiku fit run did.
- Pilot: new root `data/t014-rerun2/work` (about 26 MB, as T-RCON-SMOKE).
- Run ids carry the `t014r2-` prefix.
- `data/t014-pilot/`, `data/t-rcon-smoke/` and the Haiku chunk sets stay untouched.

### Expected local calls and time (estimate, not a benchmark)
- **Collection:** every local request is new, because `ask_key` holds the backend identity (`stage.py:489-496`). Shared questions across a, b and c are asked once. The union is at most 4833; about 2300 to 2600 is likely (2185 labelled rows plus unlabelled ones). The exact count is measured by `count_s7.py` before the send and sets the cap.
- **Collection time:** at the T-014 rate of about 0.46 s per request (`-np 1`, sequential), about **18 to 37 min** of S7, plus about 2 to 5 min of CPU S4-S6 per source.
- **Pilot:** about 351 local calls (T-RCON-SMOKE, same scenario and code, new root), cap 1200, about 3 min.
- **Whole task:** score about 5 min, fit a few minutes; about 1.5 to 2 h of wall time including the stops.
- **Paid calls:** 0.

### Risks
1. **A partially adopted map cannot be used.** S7 refuses to start when a configured kind has no entry (`stage.py:775-778`), and the fit writes no entry for a kind that fails ECE (T-VLMFIT2). See Q1.
2. **Unconfirmed cuts change no decision.** An adopted map gives `p_present`, but S8 acts only through the cuts. Any cut the fit leaves unconfirmed keeps its smoke value (1.0 / 0.0), so decisions cannot move. Doubt stays a keep with `doubt:uncertain` (decision 291). See Q2.
3. **The collection inputs may be stale.** The T-ROOTFREE code bumps (concepts.v2, flags.v4, router.v3) may make the S3 states of the three sources stale; `s456.py` runs only S4-S6. The queue may then differ from the Haiku queue: "same requests" then holds only for the measured overlap (labels stay gold). See Q4.
4. **Ledger cap.** The cap counts ledger objects, retries included. It is set from the `main` objects already in `data/t022b-cal` plus the measured new count, never answered + N (T-VLMKINDS lesson).
5. **Label noise and family.** The noise in the construction negatives inflates false-accept counts. The 4B Q2 model said "present" for 4 of 5 foreign images in T-014-rerun, so a high keyword ECE is plausible and the keyword kind may fail.

### Questions (ranked; my proposal in brackets)
1. **If only some kinds pass:** S7 refuses the fitted file. [The chain runs with the local identity map, as T-RCON-SMOKE did (every VLM row unadjudicated, so candidate and keyword stay review-only), and the fitted file is evidence only. I report the per-kind start check as a code gap for the PM. I never hand-build a mixed artifact.]
2. **Cuts:** [I use only the cuts the fit confirmed. Unconfirmed ones keep the smoke values of the T-014 chain and decision 308, and I list which ones they are.]
3. **Calibration root:** [In place in `data/t022b-cal` with new `-local` chunk sets; S4-S6 states get rewritten, as in the Haiku fit run. The alternative is a 0.43 GB copy, which S41 discourages.]
4. **Stale S3 on the collection sources:** [First a CPU probe: `s456.py` for source a with CUDA hidden. If it refuses, one extra `score` job (GPU, then STOP) on the three sources before Job 1. I report the overlap with the Haiku queue either way.]
5. **Stops:** [I stop and report after each GPU job (1 collection, 2 pilot score, 3 pilot route). The CPU steps after a job (fit; decide, review-export, apply dry run) run without a stop. The new pilot root needs Job 2 (`score`, about 26 MB): approve.]

**Awaiting PM approval and the GPU peer notice before Job 1.**

## Worker log

**Go (2026-11-18): PM approved Step 0, Q1-Q5 as proposed (PM decisions pending user review).** Records in `runs/t014-rerun2-2026-11-18/`.
- **Profiles:**
  - `.tmp/T-014-RERUN2/l-{a,b,c}.yaml` extend `.tmp/vkfit/f-X.yaml`. They differ in the roles `scorer` and `keyword_scorer` (backend `main`, `score_first_token`, neutral sampling, seed 0), the chunk set `<scenario>-local`, `vlm_collect_local.json`, scratch, and cloud caps 0.
  - Each also restates its one source with `info_root: null`, now required (E2E3): without it the profile is refused (`input.sources[0].info_root: missing key`).
  - sha256: l-a `214f45eb0d463787…`, l-b `30d05d06d452f2d2…`, l-c `00a2fa9ba642cc3f…`; full hashes of these and of the parent chain in `profile_hashes.txt`.
- **Calibration keys:** `keydiff.py` gives the same 8-field `score_first_token` key per kind for l-a/b/c and for the pilot `rc-collect.yaml`, e.g. `('score_first_token','openai_compatible','Qwen3.5-4B','e87f1764…','concept_visibility_abcd_v0',1024,'original','own')`.
- **Preflight:**
  - Models: gguf 1940825248 B `79aa0b58…` and mmproj 672423616 B `cd88edcf…` match the `T-ROW8SCOUT.md` record; `llama-server.exe` is `384981a0…` (b12329). No download.
  - GPU: RTX 5070 Laptop, 0 of 8151 MiB, driver 616.92, no compute app; port 8089 has no listener.
  - Gate: `run_approval_gate.py check --run t014-rerun2 --profile .tmp/T-014-RERUN2/l-a.yaml` gives `REFUSED: no approval manifest t014-rerun2.json` (the known case; not bypassed).
  - Q3 baseline: `hashtree.py` hashed 17337 files of `data/t022b-cal` (`ground_truth/` excluded) to `.tmp/T-014-RERUN2/hash_before.json`.
- **Q4 probe (CPU):** `.tmp/vkrun/s456.py l-a.yaml t014r2-s456-a` exited 1. S4 and S5 were `done`; S6 refused with `RouterInputError: S3 is not current for source 'sc-6333676d054a2b1b': concept_text shard 49718667…: stage_hash_mismatch` (the T-ROOTFREE concepts.v2 bump).
  - So an extra `score` job: `score3.ps1` runs `python -m curation score --profile l-X.yaml --run-id t014r2-score-X` for a, b and c in turn, using the same one-source profiles as S4-S7, with the 1 s sampler. Then STOP.
- **Q4 score job (GPU live, smoke), done.** Each source: S0/S1 and S2 `resumed` (0 shards written); S3 `done` (concept_text, concepts, stats, scores, health); S4 and S5 `done`, or `resumed` for a, which the CPU probe had already written.
  - Exits: a, b and c all **4**: `not_run` only (blur, compression, watermark and the other unfitted filters), with 0 error or traceback lines (3 stderr lines each: the transformers token-id notices and the weight-loading bar). S3 took 17.2 s for a.
  - a's exit code is read from its log line `curate score: exit 4`: `score3.ps1` did not cache the process handle, so `ExitCode` came back empty and the loop stopped after a. b and c then ran with `score_bc.ps1` (handle cached): exit 4 each.
  - PIDs: a 25140 (sampler 24232), b 4972 (5932), c 29420 (15320). All six are gone.
  - VRAM, sampled at 1 s (not a measured peak): a 186, b 678, c 186 MiB. End: **0 MiB** (baseline 0), 0 compute apps.
- **Q3 byte check after the score job** (`hashtree.py`, then `hashcmp.py hash_before.json hash_after_score.json`; 17337 files before, 17450 after):
  - **Every one of the 12420 VLM-stage and ledger paths is unchanged** (the Haiku chunk sets, the answer store, `vlm-budget`).
  - **All 20 top-level artifacts are byte-equal**, among them `router_calibrator.json` (fit-4), `vlm_collect_kinds.json` and `vlm_fitted_kinds*.json`.
  - Changed: 38 state files, only under S3 (`concept_*`, `concepts`), S4 (`dedup_*`) and S5 (`flags`). Added: 113 shard files of those stages plus 2 probe records. Removed: 0.
- **Job 1, CPU part** (`count3.sh`; logs `s456-X.out`, `q7-X.out`, `union.txt`): `s456.py` exit 0 with S6 `done` for each source; `q7.py` exit 0.
  - **The local queues equal the Haiku chunk sets**: a 1535, b 1758, c 1540 requests. The identity is (content, kind, concept, keyword index): overlap 100%, local-only 0, Haiku-only 0, the same counts by kind (a own 638, candidate 611, keyword 286; b 734 / 710 / 314; c 682 / 660 / 198).
  - **Union of new ask_keys: 2121** (own 905, candidate 795, keyword 386, plus 35 that get no label). 0 were already in the store. This is under the 3000 stop line.
  - Ledger: `openai_compatible` holds 50 objects, so the cap is `main` 2171, written to l-a/b/c. New sha256: l-a `e73f7fcd…`, l-b `5553f15e…`, l-c `4144eba5…` (`profile_hashes.txt`).
  - `fit collect-artifact --name vlm_collect_local.json` exit 0, 3 keys, sha256 `19e313678aca8c3c…`.
- **Job 1, GPU part:** `job1.ps1` starts the server, runs `route` for a, b and c, and always tears down; it records `job1.txt`, `pids.txt`, `job1.vram.txt`, `route-X.*.log` and `server.*.log`.
- **STOP after the Q4 job, as instructed** (done; the PM gave the go for Job 1).
- **Job 1 result (GPU live, smoke; incomplete: only source c was collected).**
  - Server: PID 16356, `/health` 200 after 2 s, 3232 MiB resident; sampler PID 24860.
  - Route PIDs and exits: a 29960 exit 0 (112 s), b 27144 exit 0 (5 s), c 17168 exit 0 (731 s). stderr: 0 lines each.
  - **a and b:** `S6 router: done: 6 shard(s), bands: uncertain 931`, warning `REPRESENTATIVE_UNROUTED`, then `S7 vlm: done: 0 queued, 0 request(s) sent`. Their chunk sets have a marker but no chunk 0, so the fit refuses them (`FitInputError … has its marker but no committed chunk 0`).
  - **Cause, my run order, not a source defect:** `count3.sh` ran `s456.py` for a, b and c first and routed afterwards. The S4/S5 states of a data root belong to the last source run (`T-VLMKINDS.md:462`), so routes a and b recomputed S6 on c's S4/S5 and routed none of their own representatives. T-VLMKINDS ran S4-S6 immediately before each source's route; I did not.
  - **c:** `S6 resumed`, `S7 vlm: done: 1540 queued, 1540 request(s) sent`, `CALIBRATION_MISSING x1540` (the identity map, as designed).
    - `s7stats.py` over `sc-9915e4ddefdfa4da-local`: 1540 rows, all `score_first_token`, `attempts_sent` 1 for all, so 0 retries, and 0 failed. All are `unadjudicated` with reason `CALIBRATION_MISSING`.
    - Raw p_present by kind (q10 / q50 / q90; count > 0.5): own 682 rows, 0.641 / 0.987 / 0.998, 624 above 0.5; candidate 660, 0.295 / 0.806 / 0.982, 507; keyword 198, 0.635 / 0.945 / 0.994, 185.
    - A strong "present" lean: about 92% of the candidate rows are gold-absent by construction (c's labels in `q7-c.out`), yet 507 of 660 are above 0.5. That is a lead for the fit, not a measurement of it.
  - **Local calls sent: 1540** (own 682, candidate 660, keyword 198); 0 paid. The ledger `openai_compatible/4a7c11a7913f653e` went from 50 to 148 files. The new files are named `<id>-16`, which looks like block leases of 16 calls (98 × 16 = 1568 ≥ 1540; assumption, not verified in source).
  - **VRAM:** sampled peak 3388 MiB (1 s samples on the server PID, 665 samples). Teardown line: `server alive False, sampler alive False, listeners on 8089 0, VRAM 0 MiB, compute apps 0`. All five PIDs are gone.
  - **Q3 after Job 1** (`hash_after_job1.json`): every one of the 12420 VLM-stage and ledger paths that existed before is unchanged, and all 20 top-level artifacts are byte-equal. Changed: S3-S6 states only (`router` 16, `router_index` 1 newly changed). Added 690 files.
- **Job 1b (GPU live, smoke; PM go; `job1b.ps1`; logs `job1b.txt`, `routeb-X.*.log`, `s456b-X.*`).**
  - Cap: `main` 2203 (2171 plus the PM's 32 margin). Profiles rehashed: l-a, l-b and l-c in `profile_hashes.txt`.
  - Server: PID 30136, health after 2 s, 3232 MiB; sampler PID 23972.
  - Source a: `s456b-a` (31340) exit 0, S6 `done`. Then `routeb-a` (1636) exit 0, 207 s: `S6 resumed`, `S7 vlm: done: 1535 queued, 375 request(s) sent`.
  - Source b: `s456b-b` (4284) exit 0. Then `routeb-b` (31540) exit 0, 122 s: `S7 vlm: done: 1758 queued, 206 request(s) sent`.
  - Teardown line: `server alive False, sampler alive False, listeners on 8089 0, VRAM 0 MiB, compute apps 0`. After it, `s456b-c` (29344) exit 0 restored c's S4-S6 states. All 8 PIDs of the job are gone. Sampled peak VRAM 3388 MiB.
  - Warnings: `CALIBRATION_MISSING` on every row (identity map, as designed), and `IMAGE_FORMAT_CHANGED` x2 (a) and x4 (b) ("the image has transparency, which JPEG cannot hold: the copy is PNG"). Each route's stderr is that one line.
  - **Local calls: Job 1 1540 + Job 1b 581 (a 375, b 206) = 2121 = the measured union**, so no leftover and the cap was not reached. Ledger `openai_compatible` holds 187 files. 0 paid.
  - `s7stats.py`: every row of the three `-local` sets is `score_first_token` with `attempts_sent` 1, so **0 failed and 0 retried**. Rows: a 1535, b 1758, c 1540.
  - Raw p_present median by kind: own 0.985-0.987, candidate 0.763-0.808, keyword 0.942-0.946.
- **Step 4, the fit (CPU).**
  - The first try, `t014r2-vlmfit-1`, exited 2: `refused: stage S3 (concept scores): no current tables for source 'sc-a5b968921837a27d': … not a folder-mode source of the profile`. My profile input: `fitl.yaml` inherited only l-a's single source. I fixed `fitl.yaml` to list the three sources (sha256 `a86980b2…`).
  - `python -m curation.fit --profile .tmp/T-014-RERUN2/fitl.yaml --project-root . --run-id t014r2-vlmfit-2 --overlay .tmp/T-014-RERUN2/overlay.yaml --scenario sc-6333676d054a2b1b --scenario sc-a5b968921837a27d --scenario sc-9915e4ddefdfa4da --vlm-calls` → **exit 0** (`fit2.out`).
  - The labelled rows per kind equal the Haiku fit's exactly (`vlm_kind_balance`).

  | kind | dev present / absent | test present / absent | map tried | map test ECE [95% CI] | raw test ECE [95% CI] | Brier map vs raw (diff, CI) | rule | entry |
  |---|---|---|---|---|---|---|---|---|
  | own | 357 / 65 | 437 / 88 | isotonic | n/a (map rejected) | **0.0257** [0.0217, 0.0516] | map worse: +0.0100 [+0.0021, +0.0191] | `identity_map_brier_worse` | **adopted (identity: raw as is)** |
  | candidate | 46 / 342 | 60 / 404 | Platt | 0.1085 [0.0814, 0.1361] | 0.5979 [0.5656, 0.6312] | −0.3901 [−0.4342, −0.3457] | `no_entry_raw_ece_over` | **none: review-only** |
  | keyword | 229 / 73 | 40 / 44 | isotonic | 0.2014 [0.1219, 0.2859] | 0.3070 [0.2227, 0.4009] | −0.0696 [−0.0937, −0.0475] | `no_entry_raw_ece_over` | **none: review-only** |

  - **Own** passes `ece_max` 0.05 by the configured `point_estimate` rule (0.0257). The upper bound of its interval, 0.0516, lies above 0.05, so a stricter `interval` rule would refuse it. Stated, not acted on: the rule is the profile's.
  - **Cuts:** `vlm.present` unconfirmed: cut 0.67323 reaches precision 0.99 on dev (352/355) but not on test (415/436, 0.952). `vlm.absent` not_run (capped below an unconfirmed present cut). `vlm.keyword`, `vlm.candidate_present` and `vlm.candidate_absent` not_run (no calibrated key). **No cut is confirmed.**
  - **Evidence:** `runs/t014-rerun2-2026-11-18/fit/evidence/t014r2-vlmfit-2/fit_evidence.md`, sha256 `baff406a12e11a7e7f498d165dddcec573026b35e0030c39415ff64709121c61`. Artifact `data/t022b-cal/vlm_fitted_local.json` (1 entry, own), sha256 `b63890f6f623829a088e17a908420e59d25268eb7d0c4184b0c27536bf0935d7`. Report tables are under `runs/…/fit/report/t014r2-vlmfit-2/`.
  - **Scratch overlay** `.tmp/T-014-RERUN2/overlay.yaml`: the only key written is `vlm.stage.calibration_artifact: vlm_fitted_local.json`, with its evidence entry. `configs/` is untouched.
  - **Consequence (Q1, approved):** candidate and keyword have no entry, so S7 would refuse `vlm_fitted_local.json` at start (`src/curation/vlm/stage.py:772-778`). The pilot chain therefore runs with the local identity map (`vlm_collect.json`); every S7 row stays unadjudicated, and candidate and keyword stay review-only.
  - **Unconfirmed cuts, which keep their smoke values in the chain (Q2):** `decision.vlm_present_p_min` 1.0, `vlm_absent_p_max` 0.0, `vlm_candidate_present_p_min` 1.0, `vlm_candidate_absent_p_max` 0.0 (decision 308), `vlm.keyword_verification.p_min` 1.0.
- **Q3 after the fit** (`hash_after_fit.json`, `hashcmp_fit.txt`): all 12420 earlier VLM and ledger paths and all 20 earlier top-level artifacts are unchanged (0 `CHANGED`). `git status`: this task file only.
- **STOP after the fit, as instructed.** Next, after the go: Job 2, the pilot `score` into `data/t014-rerun2/work`.
- **PM decision (pending user review): Jobs 2 and 3 skipped.** T-RCON-SMOKE (`rc-decide-1`, `data/t-rcon-smoke/work`) stands as the T-014 rerun on current main.
  - **Profile check:** the `r2*.yaml` profiles were **never written**, because Jobs 2 and 3 were never started, so no file diff exists.
  - By the approved plan (Step 0), they would have been `rc*.yaml` with only `storage.data_root` and the three `apply.*` roots changed. The two conditional changes did not trigger: no full VLM map was adopted (Q1), so the collection file stays `vlm_collect.json`; and no cut was confirmed (Q2).
  - `data/t014-rerun2/` is **absent** (never created).
- **Step 7, read-only comparison** (`.tmp/T-014-RERUN2/compare3.py`; output in `runs/t014-rerun2-2026-11-18/compare3.out.txt`; key = the 1124 `labels_gt` rows of `sc-f786b53b9e4a4cb3`, all found in each manifest):

  | | T-014-pilot `t014-decide-1` | T-014-rerun `t014r-decide-1` | T-RCON-SMOKE `rc-decide-1` (current main) |
  |---|---|---|---|
  | keep | 11 | 0 | **1003** |
  | review | 992 | 1003 | 0 |
  | no_match | 0 | 0 | 0 |
  | duplicate | 122 | 122 | 122 |
  | invalid | 2 | 2 | 2 |
  | `UNCERTAIN_CONCEPT` / `uncertain` | 65 | 76 | **827** (keeps flagged uncertain, decision 291) |
  | tagged rows | 11 | 0 | 827 |
  | key `keep` (661) → | review 656, keep 5 | review 661 | **keep 661** |
  | key `None` (463) → | review 336, dup 121, keep 6 | review 342, dup 121 | keep 342, dup 121 |
  | R-001: key keep removed / forbidden hits / removed without reason | 0 / 0 / 0 | 0 / 0 / 0 | **0 / 0 / 0** |
  | keeps carrying a tag the key lacks | 5 | 0 | **185** (top tags: Skyline TP.HCM 27, Áo bà ba 14, Lục quân đại lễ phục 11, Hủ tiếu nước 11, Áo yếm 11, Nhà giàn DK1 10) |
  | S7 rows (own / candidate / keyword) | 76 (63 / 8 / 5), 76 sent | 76 (63 / 0 / 13), 11 sent | 351 (315 / 0 / 36), 351 sent (log) |
  | S7 status | all `unadjudicated` | all `unadjudicated` | all `unadjudicated` (identity map) |

- **The pilot's 5 foreign keeps, one by one, in T-RCON-SMOKE:** all 5 are `keep` with their host folder's tags and `UNCERTAIN_CONCEPT`. In the rerun all 5 were `review`. Band `partial`; one keyword request each; raw p shown below, uncalibrated.
  - `Ao_giao_linh_quai_thao/d075fceb…` (wooden clogs; key Guốc mộc): tags Áo giao lĩnh and Nón quai thao; raw 0.89.
  - `…non_quai_thao/203a031c…` (pink áo dài in a field; key Áo bà ba): 3 host tags; raw 0.79.
  - `…/481b9a38…` (pottery wheel; key Làm gốm): 3 host tags; raw **0.24**, the VLM says no, but nothing can act on it.
  - `…/b429bb6f…` (soldiers in a field; key Biên phòng): 3 host tags; raw 0.81.
  - `…/d4366170…` (green blouse; key Áo bà ba): 3 host tags; raw 0.96.
  - Cause: the decision 291 keep of doubt, plus the identity map (no probability) and the smoke cuts. Tag correctness of the 185 waits on a calibrated keyword or candidate verifier, which the local 4B Q2 model failed to provide in this task (ECE 0.20 and 0.11 after mapping).
- **10-item sample** (sheet `.tmp/T-014-RERUN2/sample10.png`, opened; originals at a uniform scale; rows from `rc-decide-1`):

  | # | Image (contents seen) | S6 band, S7 (kind, raw p, calibrated) | Manifest row | Verdict |
  |---|---|---|---|---|
  | 1 | `Ao_giao_linh_quai_thao/d075fceb…` wooden clogs | partial; keyword 0.89, none | keep, tags Áo giao lĩnh + Nón quai thao, `UNCERTAIN_CONCEPT` | **misses**: wrong tags; flagged uncertain |
  | 2 | `…/203a031c…` pink áo dài, rice field | partial; keyword 0.79, none | keep, 3 host tags, uncertain | **misses**: wrong tags; flagged |
  | 3 | `…/481b9a38…` pottery wheel | partial; keyword 0.24, none | keep, 3 host tags, uncertain | **misses**: the VLM leans no, but uncalibrated it cannot act |
  | 4 | `…/b429bb6f…` soldiers digging | partial; keyword 0.81, none | keep, 3 host tags, uncertain | **misses**: wrong tags; flagged |
  | 5 | `…/d4366170…` green embroidered blouse | partial; keyword 0.96, none | keep, 3 host tags, uncertain | **misses**: wrong tags; flagged |
  | 6 | `yem/183c0fd7…` woman in halter top with a lotus leaf | own 0.49, none | keep, Áo yếm, uncertain | **meets target** (key keep, right tag) |
  | 7 | `Bánh_Bột_Lọc/5eafa065…` Bến Thành market | no S7 (folder unhealthy) | keep, Bánh bột lọc, `FOLDER_UNHEALTHY` + `UNCERTAIN_CONCEPT` | **misses**: wrong tag (key Chợ Bến Thành); flagged twice |
  | 8 | `Bánh_Chưng/e2300dee…` generals shaking hands | none | duplicate, `NEAR_DUP`, remove | **meets target** (key has no keep; reason code present; the kept copy was not opened) |
  | 9 | `t014_broken_truncated.jpg` (not decodable) | none | invalid, `TRUNCATED`, remove | **meets target** |
  | 10 | root file `2b461e92…` soldier and farmer at harvest | none (root file, decision 307) | keep, tags [], no reason | **partial**: kept (R-001 holds), untagged by design though the key has 2 tags |

## Noticed, not done
- **Possible R-031 defect (the PM routes it): S6 accepts another source population's S5 representatives and only warns.**
  - In Job 1, `route` for a and b ran after `s456.py` had last written c's S4/S5 in the same data root. The result was `S6 router: done … uncertain 931` with `REPRESENTATIVE_UNROUTED`, and S7 queued 0, all with exit 0.
  - Where S6 reads S5: the representative table is one data-root-wide shard, `REP_SHARD = rep_shard_id()` (`src/curation/router/inputs.py:38`, read at `inputs.py:153,251`; the writer commits it under `shard_id_for(stage, "all")`, `inputs.py:36`). It is not keyed by the source set.
  - The input digest `router.inputs.v1` (`inputs.py:147-157`) holds each folder source's S3 attempt ids plus `rep.attempt_id`. So the digest **did** catch the change: S6 recomputed (`done`, not `resumed`).
  - Nothing compares the source population the S5 table was built for with the profile's `input.sources`. The representatives absent from the routed jobs are then routed as orphans (`router/run.py:270-273`, `unrouted_representatives` at `run.py:278`, `route_orphans` at `run.py:294`), with a warning instead of a refusal.
  - An input digest or stage hash cannot catch this as built: the digest pins *which* S5 attempt was read, not that it belongs to these sources. The fix would be a population check (for example the S5 plan's source ids in the rep state, compared with the S6 sources), refusing on a mismatch.
  - Not verified: whether S8 has the same gap.
- `IMAGE_FORMAT_CHANGED` (transparent images re-encoded to PNG) appears on 6 local requests. The Haiku runs were not checked for the same warning.
- The own entry passes `ece_max` only by the `point_estimate` rule (interval upper bound 0.0516).
- The candidate raw answers are strongly biased toward "present" (raw test ECE 0.598): the 4B Q2 local model cannot verify candidates or keywords without a better map or model.

## Superseded proposals
- **Proposed Job 1b** (superseded; it ran as above):
  - Server once. Per source, `s456.py` and then `route` right after it: a, then b. c is not rerun, but to be safe `s456 c` is run last to restore c's S4-S6 for the record.
  - Expected new local calls: 2121 − 1540 = **581** (the union is order-independent).
  - (Superseded text kept as written.) The cap stays 2171 = 50 + 2121. **Risk:** if the ledger reserves blocks of 16, the last block may trip the cap a few calls early. Then the leftover is reported, not forced.

## Handoff

**Result.** The decision 287 local calibration try ran once, with 0 paid calls. It adopts only **own**, as the raw answer used as is (identity). **Candidate** and **keyword** stay review-only. **No cut is confirmed.** By PM decision, T-RCON-SMOKE stands as the T-014 rerun on current main.

| kind | test present / absent | test ECE (map / raw) | rule | adopted |
|---|---|---|---|---|
| own | 437 / 88 | isotonic rejected (Brier worse) / **0.0257** [0.0217, 0.0516] | `identity_map_brier_worse` | yes (identity) |
| candidate | 60 / 404 | 0.1085 / 0.5979 | `no_entry_raw_ece_over` | no |
| keyword | 40 / 44 | 0.2014 / 0.3070 | `no_entry_raw_ece_over` | no |

- **Evidence:** `runs/t014-rerun2-2026-11-18/fit/evidence/t014r2-vlmfit-2/fit_evidence.md`, sha256 `baff406a12e11a7e7f498d165dddcec573026b35e0030c39415ff64709121c61`. Artifact `data/t022b-cal/vlm_fitted_local.json`, sha256 `b63890f6f623829a088e17a908420e59d25268eb7d0c4184b0c27536bf0935d7` (evidence only, Q1; S7 would refuse it, `vlm/stage.py:772-778`).
- **Collection:** 2121 local calls (own 905, candidate 795, keyword 386, plus 35 that get no label), 0 failed, 0 retried. The queues equal the Haiku ones 100%.
- **Comparison:** keep 11 → 0 → 1003, duplicate 122 and invalid 2 throughout, doubt 65 → 76 → 827.
  - R-001 holds in all three runs.
  - The 5 foreign keeps of the pilot are kept again on current main, flagged uncertain. 185 keeps carry a tag the key lacks.
- **S6 population note:** S6 routes against a data-root-wide S5 representative table with no source-population check, and only warns (`REPRESENTATIVE_UNROUTED`). This is a possible R-031 defect; details are under `Noticed, not done`.
- **Checks and teardown:**
  - VRAM was back at 0 MiB after each GPU job, with 0 compute apps.
  - Every PID in `runs/t014-rerun2-2026-11-18/pids.txt` is gone, and port 8089 is free.
  - The Haiku chunk sets, the ledger and the fit-4 artifacts are byte-identical (Q3, three checks).
- **Written:** `data/t022b-cal` 1288 files, **0.0162 GB**; `runs/t014-rerun2-2026-11-18/` 3.3 MB. `data/t014-rerun2/` is **absent** (never created).
- **Scratch:** removed `scratch/` (144 MB, no links), `tmp/`, and two intermediate hash lists. Kept in `.tmp/T-014-RERUN2/` (7.3 MB): the profiles, overlay, scripts, the `q7-*.json` reports, `hash_before.json`, `hash_after_fit.json`, `hashcmp_fit.txt` and `sample10.png`.
- **Configuration audit (summary):** no source, test or `configs/` change.
  - Values live only in scratch profiles (hashes in `profile_hashes.txt`): roles on `main` with `score_first_token`, the `-local` chunk sets, cap 2203 (2121 measured + 50 + the PM's 32 margin), cloud 0.
  - No threshold was typed: the fit's bounds are inherited unchanged.
  - Refusal seen: the approval gate (missing manifest, the known case).
- **`not_run`:** Jobs 2 and 3 (PM decision); the position-bias second pass (rule 8, out of scope); the agent review of batches.
- **Current status:** done. The calibration try is complete, and the comparison and sample are recorded. Nothing is committed (`git status`: this file only).
- **What was already done:** the Q4 S3-S5 refresh of the three sources, the local collection of 2121 calls, the per-kind fit, the three-way comparison, the 10-item sample, and cleanup.
- **What the next agent must do:** (PM) route the S6 population check (R-031); decide whether candidate and keyword verification needs another model or more data, since the local 4B Q2 fails ECE; decide whether the own identity entry, at its 0.0516 upper bound, is enough to fit cuts later; announce "GPU free".
- **What must not be repeated:** do not recollect the local answers (2121 are stored in `data/t022b-cal` under the `-local` sets; a rerun costs 0 calls); do not run S4-S6 for all sources before routing in one data root; do not treat `vlm_fitted_local.json` as usable by S7 while candidate and keyword lack entries.
