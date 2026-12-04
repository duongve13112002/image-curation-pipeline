# Agent Task and Configuration Audit Template

## QA feedback fix round: Step 0 and configuration impact

- Unknowns: fresh import ordering, lazy export discovery, platform static checks and slot availability.
- Questions: none; the supplied scope and Step 0 are approved.
- Plan: (1) Add discovery and regression coverage; (2) run the requested static and slot checks; (3) record results and handoff.
- Finish: both findings fixed and every requested check reported. P3 fixes are explicitly requested by the assignment.
- Configuration impact: none; module introspection exposes existing public API names and changes no operational setting, profile or deployment choice.
- Research evidence: current `src/curation/fit/__init__.py` and `tests/fit/test_import_order_cifix.py` read raw; lazy `__getattr__` exports three runner names, and the subprocess test covers five initial imports (source-verified).
- Step 1: Added `__dir__`, the sixth fresh import order, and isolated API discovery and missing-attribute tests.
- Step 2: Initial ruff B009 fixed; final ruff check and format pass, and sequential Windows/Linux mypy checks pass. Next: wait for the shared test slot.

## Brief header

- **Goal:** one result, finished in one run; a redo loop is the failure.
- **Done check:** a runnable command or checkable item (a passing test, a rendered file, a size, hash or command output), never vague; the worker stops when it passes.
- **Scope:** the files the task may change; one owner per file.
- **Out of scope:** what the worker must not do (side refactors, audits, other stages, optional checks); found issues go under `Noticed, not done`.
- **Output:** the report format and a size cap (for example "report under 15 lines; details in the task file").
- **Step budget:** about how many tool calls the task should take; past it, stop and report (split larger work into phases).
- **Run limit:** time, plus what is not allowed (GPU, network, paid calls).
- **Trivial:** `yes` only for a wording or configuration-value edit; it skips Step 0.

## Step 0 (before any edit)

Unless the header says `Trivial: yes`, write into the task file first:

1. **Unknowns and failure modes:** how this could fail (tools, data, formats, edge cases, rule conflicts, hooks or CI reading the files).
2. **Questions:** at most 5, ranked by impact, each with a proposed answer.
3. **Plan:** what exists, what is missing, the steps, and finish checks mapped to the done check.

A file-changing task then replies with Step 0 and stops until the plan is approved (who reads it: `.agents/policy/PM_POLICY.md` section 4; a code path, not a link, so the text stays valid when copied into `tasks/active/`). Reviewers, scouts, checkers and researchers put Step 0 at the top of their report and continue. Step 0 reuses `Research required before code` and the hazard map; it adds no separate research step.

After approval, build one step at a time inside scope, with a two-line summary per step under `## Steps` in the task file. Deliver the output, the plan, the check results and `not_run` (what was not done, with the reason).

> [!IMPORTANT]
> Runtime work cannot start until `Configuration impact` is complete and cannot be accepted until every changed operational value has a tested row in `Configuration audit`. Missing or ignored configuration is a failed task.

Use this compact template for every delegated task. Remove irrelevant rows only when the `Configuration impact` section explains why they are not applicable.

## Task brief

- **Task name:**
- **Responsible role:**
- **Task difficulty and assigned model:** (host, model and `.claude/agents/*.md` definition on Claude Code)
- **Reasoning effort and reason:**
- **Preloaded skills:**
- **Current status:**
- **What was already done:**
- **Expected output:** (goal, done check and scope: brief header)
- **Constraints and security cautions:**
- **What must not be repeated:**
- **Ignored evidence paths:** (required for review and audit briefs) local, Git-ignored files the verdict depends on, such as `configs/**/*.local.yaml`, `runs/` reports and `.tmp/` evidence; write `None` with a reason.

### Research required before code

List the questions that must be answered from primary sources before any implementation: official docs, model cards, papers, library source at the installed version, and existing notes under `docs/note/`. Write `None` only with a concrete reason, for example "pure refactor of project-owned code, no external API or algorithm". The implementer records answers in `Research evidence` before the first code change. A handoff without it fails.

### Configuration impact

Name every affected model/provider/path/device/resource/concurrency/inference/timeout/lifecycle setting and its schema plus profile source. Write `None` only with a concrete reason.

## Completion report

- **Work completed:** Deferred fit runner exports; added fresh-process import order and public API regression.
- **Result and evidence:** CPU unit: `python -B tools/agent-workflow/test_slot.py -- <project-python> -m pytest -p no:cacheprovider -q tests/ground_truth tests/fit --basetemp=.tmp/t-cifix-1204/pt`: 2525 passed, 4 skipped in 916.49s. CPU subprocess import sweep: 87 modules passed. `python -m ruff check src/curation/fit/__init__.py tests/fit/test_import_order_cifix.py`: `All checks passed!`; `python -m ruff format --check` on those files: `2 files already formatted`. `python -m mypy --platform win32` and `--platform linux` on both files: each `Success: no issues found in 2 source files`.
- **Important changes and reasons:** Lazy exports break the package initialization cycle while preserving public objects. R-007 and R-031 behavior and configuration are unchanged.
- **Problems, risks and remaining work:** Digest-pin sweep delegated to PM, not run here; no pins edited. Mutation tests not run: task requests one slot run. External calls and GPU not run, not authorized. Independent review remains with PM. Scratch cleanup was blocked by the write_guard hook; `.tmp/t-cifix-1204/` remains for PM cleanup.

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
| Import graph and public exports | `src/curation/fit/__init__.py`, `run.py`, `pairs.py`, `cal_inputs.py`, `src/curation/ground_truth/concept_review.py`, `concept_pairs.py`, and importers, current worktree | Raw | Eager runner creates cycle; only module-level ground-truth imports into fit are concept_pairs and concept_judge_cli | source-verified |

Every external function, class, algorithm, formula, model convention or protocol the change relies on has a row. Re-use an existing note by citing it rather than re-researching. Reviewers check this table first; an unbacked external claim is a finding.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Public runner export names | N/A | N/A | N/A | N/A: no operational configuration changes | protocol-bound |

An unclassified runtime literal, ignored configured field, hidden material default, or a setting without both an override test and a refusal test, is a release blocker.

## Handoff

- **Current status:** REVIEWING.
- **What was already done:** Structural fix, import sweep, targeted suite, lint and both mypy platforms.
- **What the next agent must do:** PM performs separate digest pins and remaining checks specified in the brief.
- **What must not be repeated:** Import reordering as a fix; original fresh-process import failed as reported.


## Step 0

- Unknowns: import order, public API compatibility, platform checks and slot availability.
- Questions: none; approved scope and implementation command supplied.
- Plan: trace imports and reproduce; implement structural fix and regression; run import sweep, lint, type checks and slot tests.
- Finish: all five import orders and every module import successfully; requested checks reported.

## Task-specific details

- T-CIFIX-1204; R-007, R-031; scope and constraints as assigned; no GPU, network or commit.
- Research required before code: fit package, runner, pairs, cal_inputs, ground truth concept modules and their importers.
- Configuration impact: not applicable: import structure only; no setting, profile, behavior value or runtime literal changes.
- Research evidence: source-verified in worktree: fit/__init__.py eagerly imports run; run imports concept_review; concept_review imports concept_pairs; concept_pairs imports fit.pairs. concept_judge_cli also imports fit.errors at module level. Other cross-package imports are function-local or fit-to-ground-truth.

## Steps

- Step 1: traced package imports and identified eager runner as the common back edge.
- Next: add a fresh-process regression and reproduce before the fix.
- Step 2: fresh import of concept_review reproduced the reported ImportError and confirmed the worktree package origin.
- Step 3: defer runner exports with module __getattr__; regression checks all five import orders and export identity.
- Step 4: ruff check: `All checks passed!`; ruff format --check: `2 files already formatted` after formatting correction.
- Next: wait for the test slot, module sweep, and sequential Windows/Linux mypy checks.
- Step 5: mypy --platform win32 and --platform linux each reported `Success: no issues found in 2 source files`.
- The requested task filename held a prior tracked task record; that record is preserved verbatim below.
- Step 6: fresh subprocess sweep passed: 87 modules, 0 failures.
- Step 7: shared slot suite passed: 2525 passed, 4 skipped; no digest pin edits.

### Task-specific audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Runner export names | N/A: public Python API | N/A | N/A | N/A: no configuration value | protocol-bound |

No model, provider, endpoint, device, resource, path, timeout, lifecycle, or inference setting changes.

## Worker completion

- [x] **Changes:** Deferred fit runner exports and added fresh-process import-order regression coverage.
- [x] **Checks:** 87 imports passed; 2525 tests passed, 4 skipped; ruff and both mypy platform checks passed.
- [x] **Cleanup:** Scratch remains at `.tmp/t-cifix-1204/`; write_guard blocked its removal.
- [x] **Remaining:** PM review, digest-pin sweep and scratch cleanup; no commit made.

## Previous T-CIFIX-1204 task record (preserved)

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

### Previous worker completion

- [x] **Changes:** Six CI failure classes addressed with targeted mypy, test and wait-inventory changes; sibling sweep recorded above.
- [x] **Checks:** 104 passed; torch hidden: 59 passed and 14 reasoned skips; both hidden-hub mypy platforms and changed-file Ruff checks passed.
- [x] **Cleanup:** Scratch removal was rejected by execution policy; `.tmp/pmb` remains, with no reparse points found.
- [x] **Remaining:** PM removes scratch and runs the broader suite and CI; the existing unbounded materializer filesystem wait is recorded as a defect.

## QA feedback fix-round handoff

- **Fix round:** P3-1 and P3-2 fixed: `concept_judge_cli` import order, public exports and unknown attribute tested; `__dir__` lists lazy exports before access.
- **Result and evidence:** `python -B -m ruff check src/curation/fit/__init__.py tests/fit/test_import_order_cifix.py`: `All checks passed!`; `python -B -m ruff format --check` on those files: `2 files already formatted`. `python -B -m mypy --platform win32` and `--platform linux` on those files, sequentially: each `Success: no issues found in 2 source files`. Project venv and worktree `PYTHONPATH` used; package origin verified in worktree.
- **Unit:** `python -B tools/agent-workflow/test_slot.py -- <project-python> -m pytest -p no:cacheprovider -q tests/fit/test_import_order_cifix.py --basetemp=.tmp/t-cifix-1204-qa/pt`: `8 passed in 15.06s`.
- **Configuration audit:** public export discovery is protocol-bound; validated configuration, profile, override and refusal tests are N/A because no operational value or user setting changed. No new runtime literal.
- **Limits / not_run:** merged suite, mutation, GPU and network not run: PM owns merged checks and other work is outside scope. Scratch cleanup was refused by the `write_guard` hook; `.tmp/t-cifix-1204-qa/` remains for PM. The existing `.secrets/README.md` deletion shown by Git was not touched by this task.
- **Current status:** REVIEWING.
- **What was already done:** Both requested fixes and specified checks completed.
- **What the next agent must do:** PM removes scratch with permitted tooling and runs the merged selection.
- **What must not be repeated:** Do not rerun the same targeted checks on unchanged bytes; earlier suite results apply to previous bytes.

## Worker completion

- [x] **Changes:** Added lazy export discovery and the requested import and public API regression checks.
- [x] **Checks:** Ruff and sequential Windows/Linux mypy passed; slot test: `8 passed in 15.06s`.
- [x] **Cleanup:** The `write_guard` hook refused scratch removal; `.tmp/t-cifix-1204-qa/` remains for the PM.
- [x] **Remaining:** PM removes scratch with permitted tooling and runs the merged selection; no commit made.
