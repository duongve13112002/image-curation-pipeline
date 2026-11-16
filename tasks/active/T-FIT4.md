# T-FIT4: router and health refit with the T-CANDKEYS code (CPU)

## Brief header
Kind: run (no source edit). R-IDs: R-001, R-004, R-007. Decisions 242, 244-246, 252-254. Code: main `e9de689`. Run id `routerv1-fit-4`. Template: `.agents/policy/AGENT_TASK_TEMPLATE.md`. Approach: `tasks/active/T-REFIT-KW.md` Run 2, `tasks/active/T-CANDKEYS.md`.

## Step 0
**Unknowns:** (1) the gate says `REFUSED: no approval manifest routerv1-fit-4.json` (missing manifest only): proceed as fit-2 and fit-3 did, PM decision pending user review. (2) Both cuts may stay sentinels: fit-3 had `candidate_p_min` recall 0.9792 on test at target 0.98 (now 0.975, so it may confirm) and the new strong cut has no prior measure. A refusal or an `unconfirmed` cut is a finding, not a failure. (3) `candidate_strong_p_min` fitted on gold is provisional (decision 253). No question needs an answer first.

**Health release needs no health experiment** (source-verified): `run.py:286-287,293-294` skip the health shard under `--router-only`, but `run.py:479-480` still applies `settings.operating_points` and passes them to the overlay; `overlay.py:217-222` (`merge`) releases every old overlay key listed as an operating point "whatever ran" (docstring `overlay.py:194-196`). `operating.py:30-35` makes both health keys eligible, `operating.py:76-114` reads them from `fit.operating_points` of `curation.dev.example.yaml:111-114` (decision 245). So `--router --router-only` removes `concepts.health.coherence_rank_fraction` (0.4878, same value) and `concepts.health.min_coherence` (1.0) from `configs/curation.dev.fitted.yaml:56-57` and from `fitted.keys`/`records`, and the child then shows the parent's 0.4878 / 0.90 (`curation.dev.example.yaml:82-83`). Smallest run: the router shard alone (the health fit would add a CPU run and write nothing new for these keys).

**Command (one job, CPU; launcher records PID in `.tmp/T-FIT4/fit4.pid`, exit in `fit4.exit`, log `fit4.log`):**
`PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=<root>/src CUDA_VISIBLE_DEVICES=-1 TEMP=TMP=.tmp/T-FIT4/tmp .venv/Scripts/python.exe -B .tmp/T-FIT4/launch.py fit4 -- -m curation.fit --profile .tmp/T-FIT4/cell.yaml --project-root . --run-id routerv1-fit-4 --overlay configs/curation.dev.fitted.yaml --router --router-only --keyword-labels t022d-kw-v1-20261114-1 --concept-labels t-noise-kw-1 --scenario <the 14 ids of .tmp/T-ROUTERV1/scenarios.txt>`

**Scratch profile (built):** `.tmp/T-FIT4/{cell,score,base}.yaml` and `launch.py`, copied from `.tmp/T-ROUTERV1/{cell,score,base}-adopt.yaml` and `launch.py` (the fit-3 chain; fit-3's own `.tmp/T-REFIT-KW/` was cleaned). Only the scratch path (`.tmp/T-FIT4/scratch`) and the `extends` names changed. Chain: cell -> score (14 sources under `data/t022b-cal/ground_truth/`) -> base (`extends ../../configs/curation.dev.fitted.yaml`, `storage.data_root: data/t022b-cal`, smoke fills). Not committed.

**Keys it may write:** `router.calibrator.{kind,artifact}`, `router.keyword_present_p_min`, `router.candidate_p_min`, `router.candidate_strong_p_min`; `present_p_min` and `absent_*` may be adopted or stay sentinels per the fit (reported either way). Released: both `concepts.health.*`. Never touched: `dedup.*`, `filters.*`. Also overwrites `data/t022b-cal/router_calibrator.json`, writes `evidence/fit/routerv1-fit-4/` and `runs/fit/routerv1-fit-4/`.

**Pre copies (done):** `.tmp/T-FIT4/pre/{curation.dev.fitted.yaml (sha256 6468f5cb...), router_calibrator.json (f99c644d..., = fit-3 result)}`.

**Expected:** exit 0 with `fit_result.json`; health keys gone from the overlay; the F5 shadow warning absent on load; `candidate_p_min` and `candidate_strong_p_min` fitted or `unconfirmed`. Exit 2 = refusal, reported. **CPU time** 7-15 min (fit-3 order). **Disk writes:** under 0.1 GB (fit-3: `runs/` 1.5 MB, `evidence/` 32 KB, calibrator 4 KB; data read in place, S41). `gpu_preflight`: not applicable (CPU-only fit, no model loaded).

**Result:** see the section `## Result` at the end of this file.

**Plan:** (1) gate, run once; (2) read `fit_result.json`, `git diff --stat configs/`; (3) report old vs new; (4) clean scratch, keep `pre/` and small reports. **Finish line:** exit code reported; overlay diff limited to router keys, the two health keys and `fitted.*`; effective health 0.4878 / 0.90 shown by the profile loader.

## Result (`routerv1-fit-4`, exit 0; evidence `evidence/fit/routerv1-fit-4/`)
Gate REFUSED for the missing manifest only (PM decision pending user review). One CPU job, no GPU (`gpu_preflight` not applicable). The first launch failed on my own argument error (`--scenario` needs one flag per id; argparse exit 2, nothing written); the one real run used the repeated flag.
`git diff --stat configs/`: `curation.dev.fitted.yaml` 5 insertions, 10 deletions. Changed keys: `concepts.health.coherence_rank_fraction` and `min_coherence` released (block removed); `router.candidate_p_min` added (0.008943302036629075); evidence pointer `fit-3` -> `fit-4`. Effective health after the run (loader, fit mode): 0.4878 / 0.9; the shadow warning (3 lines in the log before the release) is gone from the profile check.

| Key | fit-3 | fit-4 |
|---|---|---|
| `router.calibrator.*` | logistic, `router_calibrator.json` | kind/artifact unchanged; file sha `f99c644d` -> `8064a39e`; test ECE identical |
| `router.candidate_p_min` | unconfirmed (recall 424/433 = 0.9792 < 0.98) | **fitted 0.008943**, target 0.975: dev 1547/1586 = 0.9754 [0.9666, 0.9820], test 424/433 = 0.9792 [0.9610, 0.9890]; absent past cut dev 0.5306, test 0.5225 |
| `router.candidate_strong_p_min` | n/a | **unconfirmed**, sentinel: cut 0.445756, dev 109/110 = 0.9909, test 214/379 = 0.5646 [0.5143, 0.6137] (target 0.99). Provisional on gold (decision 253) even if confirmed |
| `router.keyword_present_p_min` | unconfirmed (0.9888) | unconfirmed, same: cut 0.672419, dev 5097/5148 = 0.9901, test 5554/5617 = 0.9888 [0.9857, 0.9912] |
| `router.present_p_min` | unconfirmed (0.9791) | unconfirmed, same: cut 0.605836, dev 6290/6353 = 0.9901, test 6151/6282 = 0.9791 [0.9753, 0.9824] |
| `router.absent_*` | not_run | sentinel (present cut not fitted) |

Test ECE (bound 0.05): concept 0.0184 [0.0180, 0.0191]; keyword own population 0.0475 [0.0440, 0.0520]; by role `keyword_own_gold` 0.0645 [0.0608, 0.0682], `keyword_own_agent` 0.0908 [0.0022, 0.2370], `keyword_own_wrong_folder` 0.2170 [0.1879, 0.2484]. Identical to fit-3.

**Findings:** (1) the strong cut does not transfer: dev precision 0.9909 on 110 candidates, test 0.5646 on 379, so it stays a sentinel and S8 keeps sending such candidates to review (`CANDIDATE_STRONG_UNFITTED`). Not worked around. (2) The calibrator file hash changed with identical ECE: not investigated. (3) `keyword_present_p_min` and `present_p_min` still miss 0.99 on test.
Written: `evidence/` 40 KB, `runs/fit/routerv1-fit-4/` 2.1 MB, calibrator 4 KB: about 0.002 GB. Cleanup: scratch removed; kept `.tmp/T-FIT4/{pre/,fit4.log,fit4.exit}`. No process left.
