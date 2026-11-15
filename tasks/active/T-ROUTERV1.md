# T-ROUTERV1: v1 router fit on data/t022b-cal

Brief: `.tmp/pm-state/briefs/T-ROUTERV1.md`. Kind: run (merged code `4c5dd60`, no source change). R-IDs: R-004, R-006, R-007, R-001, R-031. Plan row 5 of `tasks/STATUS.md`.

## Task brief

- **Task name:** T-ROUTERV1.
- **Responsible role:** run agent (Claude Code, Sonnet 5.5).
- **Reasoning effort and reason:** default; a CLI run plus reading results.
- **Current status:** Step 0 written, waiting for PM approval.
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

(none yet: waiting for PM approval)
