# T-ROUTERV1: v1 router fit on data/t022b-cal

Brief: `.tmp/pm-state/briefs/T-ROUTERV1.md`. Kind: run (merged code `4c5dd60`, no source change). R-IDs: R-004, R-006, R-007, R-001, R-031. Plan row 5 of `tasks/STATUS.md`.

## Task brief

- **Task name:** T-ROUTERV1.
- **Responsible role:** run agent (Claude Code, Sonnet 5.5).
- **Reasoning effort and reason:** default; a CLI run plus reading results.
- **Current status:** run finished (2026-11-15); see `## Worker completion`.
- **What was already done:** nothing run. Research below.
- **Expected output:** goal: adopt the v1 router fit through `python -m curation.fit` only. Done check: the fit and adopt recorded here (commands, run ids, metrics table, evidence path and hash, changed profile keys, `not_run`); a committed example profile holds adopted values only with their evidence.
- **Constraints:** no GPU, paid API, `agy` or CLI judge; runs under `runs/`, `evidence/fit/` (the CLI's own roots) and the data root `data/t022b-cal`; never `dataset/` or `.secrets/`; no Git writes; stop every process by PID. `gpu_preflight`: not applicable.
- **What must not be repeated:** the re-score, the judging (`t-noise-kw-1` is sealed and imported), a hand edit of `router.precision_target`, a cut or `ece_max`, an overwrite of `router_calibrator.json` outside the fit.
- **Ignored evidence paths:** `data/t022b-cal/` (S2/S3 shards, `review/t-noise-kw-1/`), `runs/fit/*`, `.tmp/T-NOISE/` (decide.py, cells).

### Research required before code (answered)

| Question | Source | Finding | Class |
|---|---|---|---|
| Fit and adopt CLI | `python -m curation.fit --help`; `src/curation/fit/overlay.py:1-12`, `run.py:152-175,337-348` | No subcommands and no `--plan-only`. The fit run itself is the adopt path: it writes `fit.evidence_root` (tracked `evidence/fit/<run-id>/fit_evidence.md` + `fit_result.json`), the bulky tables to `fit.report_root` (`runs/fit/<run-id>/`, Git-ignored), the artifact `router_calibrator.json` into the data root, and updates the overlay `configs/curation.dev.fitted.yaml` (the keys the run adopted replace their old values and cite the new evidence; other keys keep theirs). Exit 0 = finished (a `not_run` is a result), 2 = refusal. `--router-only` is allowed with `test_split` (needed only for `folds`). | source-verified |
| Router keys the fit owns | `src/curation/fit/router.py:299-315`, `reads.py:221-226` | `router.calibrator.{kind,artifact}`, `present_p_min`, `absent_p_max`, `absent_proto_cos_max`, `candidate_p_min`, `keyword_present_p_min`. `absent` needs an adopted `present_p_min` (`router.py:337-342`). `router.precision_target` and `fit.calibration.ece_max` are inputs (`curation.dev.example.yaml:94`, `curation.dev.fitted.yaml:51`), not outputs. | source-verified |
| Where the sentinels sit | `configs/curation.example.yaml:432-439` | `fit_from_gt` for `calibrator.kind`, `present_p_min`, `absent_p_max`, `absent_proto_cos_max`, `candidate_p_min`, `precision_target`, `keyword_present_p_min`. `curation.dev.example.yaml:88-94` holds only `present_auto_accept: false` and `precision_target: 0.99`. The dev overlay today adopts `router.calibrator.kind/artifact` and `keyword_present_p_min` (0.6349206950070423) from `rebuild-cal-router-v1-1`; no present, absent or candidate cut. | source-verified |
| `--concept-labels` | `T-NOISE` task file lines 24-30, 122; `cal_inputs.py` | Joins the sealed concept-pair verdicts of `t-noise-kw-1` into the concept head's candidate rows only (both judges `visible` for every keyword flips a negative; unsure or disagreement stays excluded). T-NOISE ran its three fits with `--keyword-labels t022d-kw-v1-20261114-1 --concept-labels t-noise-kw-1`; decisions 206/209/210 rest on those numbers. | documented (T-NOISE) |

### Configuration impact

No source or schema change. Values touched only through the fit's own writer: overlay keys `router.*` (and `fitted.keys/records/evidence`) in `configs/curation.dev.fitted.yaml`. Inputs unchanged: `fit.confirm_scope` default `test_split`, `fit.replicated_rows` default `every`, `fit.calibration.ece_max` 0.05, `router.precision_target` 0.99, `present_auto_accept: false`. A scratch profile under `.tmp/T-ROUTERV1/` supplies the resource and path fills of the dev smoke profile (`.tmp/T-NOISE/base.yaml`, copied) with `storage.data_root: data/t022b-cal`; it is not committed. No configuration audit rows (no operational value added); the committed overlay changes are checked by the three suites in step 6.

## Step 0

**Unknowns and failure modes.**
1. The ECE gate: keyword test ECE was 0.0497 (interval [0.0484, 0.0510]) against 0.05, so any drift refuses the calibrator and every `router.*` cut with it.
2. A refused router experiment removes its keys from the overlay (`overlay.py:4`): a bad adopt run would leave the committed dev profile weaker than today.
3. **Gap found (needs the PM):** `router.present_p_min` is unconfirmed on `test_split` (0.9688) so it will not be adopted, and it stays `fit_from_gt`. `RouterSettings` reads it as a required fraction (`router/settings.py:62`) and `assign_band` uses it to pick `uncertain` (`bands.py:40-41`), so S6 `route` cannot load this profile although decision 210 says the present cut still decides which pairs become `uncertain`. `absent_p_max` and `absent_proto_cos_max` also stay sentinels (`absent` needs `present`). Fixing this needs a decision or code, not a hand-typed value (R-004).
4. The fit overwrites `data/t022b-cal/router_calibrator.json` when it adopts; the old file is copied to `.tmp/T-ROUTERV1/pre/` first.
5. Code drift since T-NOISE (T-ROUTE210, T-SYNTH, T-CI54FIX): none should touch the fit, but the smoke proves it by reproducing the T-NOISE numbers exactly.
6. The gate (`run_approval_gate.py check`) will print `REFUSED: no approval manifest <id>.json`; continue under decision 172 / 220.

**Questions (ranked), each with a proposal.**
1. *Use `--concept-labels t-noise-kw-1`?* Yes, with `--keyword-labels t022d-kw-v1-20261114-1`, as T-NOISE ran. Without it the candidate head is 0.9755 (unconfirmed) and the decisions 209/210 branch is not the one the user took. Limit to state in the evidence: the join relabels candidate negatives from two agent judges (silver, R-007), is one-sided, and is never gold.
2. *Run sequence and ids:* below.
3. *What is adopted:* if the ECE gate passes: `router.calibrator.kind`, `router.calibrator.artifact`, `router.keyword_present_p_min` (re-adopted under the new evidence id) and `router.candidate_p_min` (expected 425/433 = 0.9815 on `test_split`, confirmed). Stay sentinels with a `not_run`/unconfirmed reason: `router.present_p_min` (0.9688 < 0.99 and < 0.985; the dev cut 0.37538 stays in the evidence only), `router.absent_p_max` and `router.absent_proto_cos_max` (need `present`). The k 4 and k 5 folds are reported, never adopted (decision 206).
4. *If the gate refuses on merged code:* the scratch smoke shows it before any committed file changes. Then I do not run the adopt run, change nothing in the overlay, and report the ECE and counts; `ece_max` and the target are not touched (R-004); the PM asks the user. If the smoke passes but the adopt run refuses (it cannot, same bytes), I leave the result as the repository wrote it and report; no hand restore.
5. *The present-cut gap (unknown 3):* propose the PM raises it as one question to the user: an unconfirmed dev `present_p_min` allowed as the `uncertain` edge when `present_auto_accept` is false (a code change with its own task), or `route` stays blocked. Logged in `tasks/STATUS.md` terms as "PM decision pending user review"; I do not edit STATUS (PM-owned).

**Plan (run sequence, run ids; one job at a time for the smoke, then two CPU fits at once).**
1. Setup in `.tmp/T-ROUTERV1/`: record `sha256` of the overlay and of `router_calibrator.json`, copy both to `pre/`; scratch profile `fit.yaml` (extends the committed fitted overlay) and a scratch cell and overlay for the smoke; read-only verify the 14 scenario ids (same list as `.tmp/T-NOISE/gen_cells.py`).
2. Gate: `python -B tools/agent-workflow/run_approval_gate.py check --run <id> --profile <profile>` for each id; quote each `REFUSED` line, continue.
3. **Smoke `routerv1-smoke-1`** (scratch overlay, evidence root, report root and artifact name; `test_split`, rows `every`, `--router --router-only --keyword-labels t022d-kw-v1-20261114-1 --concept-labels t-noise-kw-1 --scenario <14>`; about 7 min, CPU, `CUDA_VISIBLE_DEVICES=-1`). Pass: reproduces T-NOISE `noise-ts-1` (present 6280/6482, candidate 425/433, keyword ECE 0.0497 below 0.05, concept head counts 7845/55539 dev and 6483/57314 test). A mismatch stops the task and is reported.
4. **Adopt `routerv1-fit-1`** (same command, committed overlay `configs/curation.dev.fitted.yaml`, `evidence/fit/routerv1-fit-1/`, `runs/fit/routerv1-fit-1/`, artifact `router_calibrator.json`), in parallel with the folds **`routerv1-k4-1`** (k 4, 3 of 4 folds) and then **`routerv1-k5-1`** (k 5, 4 of 5), both scratch overlays, scratch artifact names, report only. Recorded PIDs in `.tmp/T-ROUTERV1/*.pid`.
5. Read: `fit_result.json` of the three runs into the metrics table (present, candidate, keyword and concept ECE, `test_split` and the pooled folds, `.tmp/T-NOISE/decide.py` style); `diff` of the overlay against `pre/` (expected: only `router.*`, `fitted.keys`, `fitted.records`, `fitted.evidence`); `sha256` of `fit_evidence.md`, `fit_result.json` and the artifact.
6. If the overlay changed: `test_config_key_effect`, the configs sweep (`rg -l "configs/" tests`) and the digest-pin suites, each once through `test_slot.py`, `-n 2`.
7. Stop PIDs, remove `.tmp/T-ROUTERV1/{tmp,scratch,runs}` big trees (keep small reports), finish the report.

**Finish line (checkable):** smoke equals T-NOISE counts; `routerv1-fit-1` exit 0 with `fit_result.json`; overlay diff limited to router keys; every adopted key cites `evidence/fit/routerv1-fit-1/fit_evidence.md`; metrics table recorded; no process left. **Target:** 90 minutes, about 60 tool calls (setup 8, gates 3, smoke 8, adopt and folds 12, read 12, tests 8, report 8).

## Steps

1. Setup: `.tmp/T-ROUTERV1/gen.py` wrote the scratch profiles from `.tmp/T-NOISE/` (14 scenario ids, `cell-{smoke,k4,k5,adopt}.yaml`), `launch.py` records PIDs. Pre-run `sha256`: overlay `ba505fcf...`, `router_calibrator.json` `866d10d5...`, both copied to `.tmp/T-ROUTERV1/pre/`.
2. Gate for the four ids: each printed `REFUSED: no approval manifest <id>.json: record it after the user approved the profile` (`routerv1-smoke-1`, `routerv1-fit-1`, `routerv1-k4-1`, `routerv1-k5-1`); continued under decisions 172 and 220.
3. Smoke `routerv1-smoke-1` (scratch overlay and artifact name, exit 0, PID 12836): present 6280/6482, candidate 425/433, keyword ECE 0.0497 [0.0484, 0.0510], concept ECE 0.0187; `report.py --cmp` against `noise-ts-1`: absent, candidate, keyword_present and present results IDENTICAL; only the artifact name and bootstrap interval bounds (about 1e-5) differ. ECE gate passed, so the adopt run went ahead.
4. Adopt `routerv1-fit-1` (committed overlay, exit 0, PID 19928) in parallel with `routerv1-k4-1` (PID 16116), then `routerv1-k5-1` (PID 5084); all exit 0, all three equal their T-NOISE counterparts on every router result (present, absent, candidate, keyword).
5. Overlay `diff` against `pre/`: only the router block and `fitted` metadata. Tests (step 6) green.

## Worker completion

**Commands (project root, `PYTHONPATH=src`, CPU only, `CUDA_VISIBLE_DEVICES=-1`, launcher `.tmp/T-ROUTERV1/launch.py`; scenario ids in `.tmp/T-ROUTERV1/scenarios.txt`):**
`python -B -m curation.fit --profile .tmp/T-ROUTERV1/cell-<c>.yaml --project-root . --run-id <id> --overlay <overlay> --router --router-only --keyword-labels t022d-kw-v1-20261114-1 --concept-labels t-noise-kw-1 --scenario <14 ids>` for `routerv1-smoke-1` (scratch overlay, `routerv1_smoke.json`), `routerv1-fit-1` (overlay `configs/curation.dev.fitted.yaml`, default roots `evidence/fit`, `runs/fit`, artifact `router_calibrator.json`), `routerv1-k4-1` (folds k 4, 3 of 4, rows `once`) and `routerv1-k5-1` (k 5, 4 of 5, rows `once`), the last two on scratch overlays.

**Metrics (held-out k/n; `test_split` decides, decision 206; folds are reported only):**

| Head | `test_split` (`routerv1-fit-1`, same as smoke) | k 4 pooled | k 5 pooled | Result |
|---|---|---|---|---|
| `router.present` (target 0.99) | 6280/6482 = 0.9688 [0.9643, 0.9728]; dev 6379/6443 at cut 0.37538 | 1091/1106 = 0.9864 (3 of 4 folds, needs 3) | 1102/1114 = 0.9892 (4 of 5, needs 4) | unconfirmed, not adopted (decision 210) |
| `router.candidate` (recall 0.98) | 425/433 = 0.9815 [0.9640, 0.9906]; dev 1557/1586; cut 0.008419 | 537/546 = 0.9835 (fitted) | 528/546 = 0.9670 (unconfirmed) | **fitted on `test_split`, adopted** |
| `router.keyword_present` (0.99) | 6062/6063 = 0.99984; dev 5260/5313; cut 0.6349207 | 1145/1162 = 0.9854, unconfirmed (2 of 4) | 1141/1153 = 0.9896, unconfirmed (2 of 5) | fitted on `test_split`, adopted (value unchanged) |
| `router.absent` | not_run: `present_p_min` not fitted | not_run | not_run | sentinel stays |
| Calibrator ECE (bound 0.05) | concept 0.0187 [0.0181, 0.0193]; keyword **0.0497 [0.0484, 0.0510]** (point estimate passes, upper end 0.0510 does not) | pooled out-of-fold concept 0.0051, keyword 0.0093 | concept 0.0057, keyword 0.0139 | gate passed on `test_split` |

Keyword ECE by role (test): `keyword_cross` 0.0587 alone (unchanged; the head passes only because gold own rows dilute it). Concept head rows (dev/test): 7845 present, 55539 absent / 6483, 57314. Smoke equals `noise-ts-1`, and `routerv1-k4-1`/`-k5-1` equal `noise-k4-1`/`-k5-1` on every router result (`report.py --cmp`).

**Evidence:** `evidence/fit/routerv1-fit-1/fit_evidence.md` `sha256 c97aed786f75466bd6dc6253832a428a87df917debf177453cf9016fb90d7047`; `fit_result.json` `sha256 d0df4eff6e45807c2895afc1c9f6f894d6c6710ccb51d5eb48ce313d8a8f9bb5`; bulky tables `runs/fit/routerv1-fit-1/` (Git-ignored); smoke and fold evidence `.tmp/T-ROUTERV1/evidence/routerv1-{smoke,k4,k5}-1/`. Calibrator `data/t022b-cal/router_calibrator.json` (Git-ignored data root) `sha256 5b799616ef002620f69b02e442ce53404a8139fd23da116806f01c3a5f4d416c`, replaced from `866d10d5...` (backup in `.tmp/T-ROUTERV1/pre/`); the concept labels changed its training rows. Overlay `configs/curation.dev.fitted.yaml` `sha256 23f4c6e4733f029b49c339b47f64b8cbe3571e672ab000441ae198e4101fc9ed` (was `ba505fcf...`).

**Changed profile keys (overlay, all cite `routerv1-fit-1`):** new `router.candidate_p_min` = 0.008418984217515746; re-adopted under the new evidence: `router.calibrator.kind` = logistic, `router.calibrator.artifact` = `router_calibrator.json`, `router.keyword_present_p_min` = 0.6349206950070423 (value unchanged). `fitted.keys`, `fitted.records`, `fitted.evidence` updated by the writer; the v1-1 record keeps only its technical and health keys. Nothing typed by hand.

**Stay sentinels (`fit_from_gt`), with reasons:** `router.present_p_min` (0.9688 on `test_split` is below 0.99 and 0.985; the dev cut 0.37538 lives only in the evidence); `router.absent_p_max` and `router.absent_proto_cos_max` (`absent` needs an adopted `present_p_min`). `router.precision_target` and `fit.calibration.ece_max` are inputs, unchanged.

**Limit of the labels (state for every reader):** the joined concept verdicts are silver (two agent judges, prompt v1, 256 px cells), not gold. They relabel candidate negatives only (9 of 37 candidate pairs flipped to present, 5 excluded; controls are measurement only and not joined). The audit is one-sided (only negatives that scored above a cut were audited), so unaudited negatives and wrong positives stay. `router.candidate_p_min` is therefore fitted against partly agent-relabelled labels (decision 209), and the keyword head also uses the 297 agent keyword labels. Line 1 of the evidence header still says "Fits on gold only (no silver labels...)": generic text, contradicted by lines 9 and 10 of the same file.

**Tests (overlay changed; once, through `test_slot.py`, `-n 2`, CPU, absolute interpreter):** `tests/profile/test_config_key_effect.py`, the configs sweep (`rg -l "configs/" tests`: 18 test files; the two `gpu_pass` files and the two helper modules left out) and the digest-pin suites (`tests/fit/test_report_pin.py`, `test_noise_other_pins.py`, `test_fit_cv_evidence.py`): **1116 passed, 1 skipped in 193.22 s**. A first attempt with a relative interpreter path never started (`test_slot: cannot run '.venv/Scripts/python.exe'`); not counted.

**not_run:** `router.present` and `router.absent` cuts (sentinels, reasons above); `route` and any VLM step; `tests/gpu_pass/test_gpu_smoke.py` and `test_real_models.py` (GPU); ruff and mypy (no source change); the full suite. **Scratch cleanup not done:** a shell `rm -rf` of `.tmp/T-ROUTERV1/{tmp/pt,scratch,runs}` was denied by the permission policy and not retried; about 382 MB remains under `.tmp/T-ROUTERV1`. The data root also keeps small scratch artifacts `routerv1_{smoke,k4,k5}.json` and the scratch fit shards of the four run ids.

**Noticed, not done:** (1) **the present-cut gap:** `router.present_p_min` stays a sentinel, S6 (`router/settings.py:62`) reads it as required, so `route` cannot load the dev profile although decision 210 assumes the present cut decides `uncertain`; the PM raises it with the user (a code task allowing an unconfirmed dev cut when `present_auto_accept` is false, or `route` stays blocked); no value typed. (2) The evidence header "gold only" line is stale. (3) The keyword gate sits at its edge (0.0497) and the folds do not confirm `keyword_present_p_min` (2 of 4, 2 of 5); only `test_split` does (decision 206 decides).

**Lifecycle:** fit PIDs 12836, 19928, 16116 and 5084 exited 0 and are gone; no process left; `nvidia-smi` 0 MiB, no GPU used; no paid API, no `agy`, no judge call; `dataset/` and `.secrets/` untouched; no Git write. About 40 tool calls.

**Current status:** `routerv1-fit-1` adopted `router.candidate_p_min` and re-adopted the calibrator and `keyword_present_p_min` into `configs/curation.dev.fitted.yaml` with `evidence/fit/routerv1-fit-1/`; present and absent stay sentinels; tests green.
**What was already done:** steps 1 to 7 except the scratch deletion.
**What the next agent must do:** the PM commits the overlay, `evidence/fit/routerv1-fit-1/` and this file and raises the present-cut gap with the user; then deletes `.tmp/T-ROUTERV1/{tmp,scratch,runs}` and, if wanted, the scratch artifacts in the data root.
**What must not be repeated:** the fits, the judging or the re-score; a hand edit of `router_calibrator.json`, a cut, `router.precision_target` or `ece_max`; quoting 0.9688 or 0.9892 as a true precision.
