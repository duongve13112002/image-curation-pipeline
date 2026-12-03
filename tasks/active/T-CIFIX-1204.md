# Agent Task and Configuration Audit Template

## Brief header

- **Goal:** Fix CI run 47220965653 defects; R-030, R-031, R-040; decisions 75-77.
- **Done check:** Named tests, dependency-absent paths, both mypy platforms, changed-file ruff and class sweep pass.
- **Scope:** Named files and siblings, optional-import mypy override, wait classification, and this task file.
- **Out of scope:** CI workflow, tools, production safety changes, installs, network, GPU, paid calls, commits.
- **Output:** Under eight lines to PM; full evidence here.
- **Step budget / run limit:** Approximately 80 calls / two hours.
- **Trivial:** No. Implementation command given; Step 0 approved by brief.

## Step 0 (before any edit)

1. **Unknowns and failure modes:** Optional packages differ from dev environment; subprocess import paths and Windows path length differ from local pytest; executor shutdown may depend on external work; GPU checks must remain intact. All six reported failures are must-fix for CI.
2. **Questions:** None blocking; use existing test patterns and inspect implementation before deciding whether executor wait requires a timeout.
3. **Plan:** (1) Inspect failure blocks, workflow, relevant tests and sweep siblings. (2) Fix narrow causes and classify waits, with no runtime changes unless required. (3) Run named tests via slot, dependency-absent checks, mypy and ruff; report audit and evidence.

| Class | Reported root cause and sweep | Status |
|---|---|---|
| 1 | CPU CI lacks optional huggingface_hub; targeted module override follows GPU-only modules; CPU profile includes faiss. | Fixed |
| 2 | Child Python lacks src path; sibling `test_curate_units.py` passes a child environment; other Python subprocess calls surveyed. | Four calls fixed |
| 3 | Materializer executor shutdown lacks classification; worker reads already-fetched local archives and writes local files, without stop bound. | Classify as defect |
| 4 | Torch-only cases assume optional package; direct imports and importorskip occurrences surveyed; dedup sibling uses explicit reasons. | 14 cases guarded |
| 5 | Windows shard path reaches store limit due to test root; stages conftest and sibling factory roots surveyed. | Existing short root fixture |
| 6 | CLI tests use GPU concepts compute without hardware double; CLI run_dedup callers and compute settings surveyed. | CPU profile for affected file |

## Task brief

- **Task name:** T-CIFIX-1204
- **Responsible role:** Implementer
- **Task difficulty and assigned model:** Not specified.
- **Reasoning effort and reason:** Not specified.
- **Preloaded skills:** config-audit, handoff-report.
- **Current status:** Researching.
- **What was already done:** CI failure classes supplied in brief.
- **Expected output:** Six classes fixed with transparent skips; tests and audits.
- **Constraints and security cautions:** No secrets, installation, GPU, network, commits or other workers' resources.
- **What must not be repeated:** Do not weaken runtime checks or remove tests.
- **Ignored evidence paths:** CI failed-job log supplied in brief.

### Research required before code

Read six failure blocks, CI dependency profile, mypy overrides, executor implementation and wait inventory, sibling tests for each class.

### Configuration impact

None anticipated: changes are test-only, mypy optional-import configuration, and classification of existing wait; no runtime operational values, profiles, timeouts or literals changed. Reassess if executor worker performs external operations.

## Steps

- Step 0: Approved in assignment; workflow, failure blocks, patterns and local worker I/O inspected.
- Step 1: Applied targeted mypy, subprocess, optional torch, short root, CPU concepts and wait inventory fixes; test batch queued at shared slot.
- Step 2: Full mypy succeeds on both platforms with hub hidden (770 source files each); a control without override reproduces import-not-found. Ruff passes.
- Step 3: Named slot batch: 104 passed; torch-hidden slot batch: 59 passed, 14 skipped with explicit reasons. Final audit and cleanup.

## Completion report

- **Work completed:** Targeted optional-module mypy override; four child environments; fourteen torch-only cases guarded; short Windows test root; explicit CPU concepts in CLI tests; classified materializer wait.
- **Result and evidence:** Unit: `python -B tools/agent-workflow/test_slot.py -- python -m pytest tests/fit/test_af19_confirmation_reservation.py tests/test_unbounded_waits.py tests/dedup/test_medoid_order_repro.py tests/dedup/test_medoid_path_ties.py tests/stages/test_resume_root_identity.py tests/cli/test_decision_chain_wiring.py -q --tb=line -p no:cacheprovider --basetemp=.tmp/pmb/cif` (project venv for both interpreters; parent PYTHONPATH unset): **104 passed in 102.06s**. Unit: same slot runner, `pytest tests/dedup/test_medoid_order_repro.py tests/dedup/test_medoid_path_ties.py -p hide_torch -q -rs --tb=line -p no:cacheprovider --basetemp=.tmp/pmb/hidden-torch` with scratch plugin setting `sys.modules['torch'] = None`: **59 passed, 14 skipped**, all with reason `torch is an optional GPU-profile dependency`.
- **Static checks:** Project venv `python -B -m mypy --cache-dir .tmp/pmb/mypy-hidden-win` and `python -B -m mypy --platform linux --cache-dir .tmp/pmb/mypy-hidden-linux`: each `Success: no issues found in 770 source files`. Scratch `sitecustomize` hid hub from directory listing and stat; a scratch control configuration without the override produced `aigc_fetch.py:241` import-not-found, confirming the simulation. Normal installed-hub runs also passed both platforms. Changed-file `ruff check`: `All checks passed!`; `ruff format --check`: `5 files already formatted`. `git diff --check` clean.
- **Important changes and reasons:** The materializer is a standalone local archive and filesystem operation; its executor has no stop bound, recorded as `defect` using the existing inventory schema, not misrepresented as a timeout. No operational configuration, runtime code, profiles, or digest pins changed.
- **Problems, risks and remaining work:** The local filesystem executor wait remains an existing unbounded defect, now visible in the inventory. Scratch cleanup of `.tmp/pmb` was rejected by execution policy; the tree was verified to have no reparse points and remains for the PM to remove. `not_run`: full suite, profile/config/digest suites (PM's later run); Linux execution, CI rerun, GPU, paid calls, network and mutation tests (outside this task's requested checks or prohibited). No commit requested.

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| CI dependencies and mypy | `.github/workflows/ci.yml`, `pyproject.toml` at task start | Raw | CPU profile; existing targeted optional-import overrides. | source-verified |
| Materializer workers | `src/curation/embedding_eval/aigc_materialize.py:150-340` | Raw | Already-fetched local file reads, decoding and writes; no network, shutdown has no bound. | source-verified |
| Wait inventory | `tests/unbounded_waits.json`, `tests/test_unbounded_waits.py` | Raw | Inventory records local unbounded I/O as defect and detects stale and missing sites. | source-verified |
| Short test roots | `tests/stages/conftest.py` | Raw | Existing root fixture uses a short factory name to fit Windows paths. | source-verified |
| CI failure blocks | `.tmp/pm-runs/ci47/failed.log` at task commit, lines 15, 128, 519-520, 927-929, 1265-1269, 1356 | Raw | Missing hub, child source path, unclassified executor, torch missing, Windows path 260 and concepts GPU probe. | source-verified |
| Child path and optional torch | `tests/cli/test_curate_units.py:128-129`, `tests/dedup/test_engines.py:57-59` | Raw | Supply PYTHONPATH to child and use explicit optional dependency skip. | source-verified |
| CPU concepts | `src/curation/concepts/run.py:579`, `.github` CI log around line 1356 | Raw | Failure comes from concepts compute; test explicitly selects CPU. | source-verified |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| None | N/A | N/A | N/A | N/A | No runtime values or literals changed; CPU selection and skip reasons are test-only. No timeout added. |

## Handoff

- **Current status:** COMPLETE; PM integration and CI pending.
- **What was already done:** All six classes fixed; 104 tests passed; absent torch: 59 passed and 14 transparent skips; both hidden-hub mypy platforms clean; changed-file ruff clean.
- **What the next agent must do:** Remove `.tmp/pmb` using permitted PM tooling; run the broader suite and CI, then handle integration; no pin moved.
- **What must not be repeated:** Do not loosen storage or GPU checks, reinstall optional dependencies, or treat the classified unbounded wait as bounded.

## Worker completion

- [x] **Changes:** Six CI failure classes addressed with targeted mypy, test and wait-inventory changes; sibling sweep recorded above.
- [x] **Checks:** 104 passed; torch hidden: 59 passed and 14 reasoned skips; both hidden-hub mypy platforms and changed-file Ruff checks passed.
- [x] **Cleanup:** Scratch removal was rejected by execution policy; `.tmp/pmb` remains, with no reparse points found.
- [x] **Remaining:** PM removes scratch and runs the broader suite and CI; the existing unbounded materializer filesystem wait is recorded as a defect.
