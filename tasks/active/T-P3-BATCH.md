# T-P3-BATCH: three P3 test and coupling gaps left by accepted reviews

Brief: `.tmp/pm-state/briefs/T-P3-BATCH.md` (PM). Copy the sections of `.agents/policy/AGENT_TASK_TEMPLATE.md` below this line and fill them.

## Worker completion
- [x] Changes: renamed cosine helper; added GC and fit guard tests, moved fitted check to put, added direct-write token detection.
- [x] Checks: suite 1545 passed, 3 skipped, 10 failed before correction; 19 delta tests passed after correction; three scratch mutants killed; Ruff passed.
- [x] Cleanup: `.tmp/T-P3-BATCH/` remains, including base, retest, retest2, mutants, mutant-base and mutant-base2; PM will remove it. No recorded failing process PID remained.
- [x] Remaining: five review process termination failures remain unexplained; review and platform verification pending. Alias and open write forms are excluded by PM.

## Task brief

- **Task name:** T-P3-BATCH
- **Responsible role:** worker
- **Task difficulty and assigned model:** not explicitly assigned
- **Reasoning effort and reason:** not explicitly assigned
- **Preloaded skills:** config-audit, handoff-report
- **Current status:** REVIEWING; full suite not green
- **What was already done:** verified HEAD is c4d980e and inspected the named GC fixture and cosine helper references.
- **Expected output:** R-004, R-031, R-005: pin GC restoration; detect both config write routes; expose the shared cosine helper; run the requested tests and scratch mutants.
- **Constraints and security cautions:** no GPU, network, Git writes or secrets; tests through limiter; project venv only; 60 minutes and about 45 calls.
- **What must not be repeated:** do not overwrite pre-existing changes or touch denied paths.
- **Ignored evidence paths:** None; no test evidence produced.

## Step 0

1. **Unknowns and failure modes:** GC fixture ordering must be demonstrated; write detection must cover actual paths and helpers; the public helper rename must preserve all callers. PM confirmed decisions 86 and 135 authorize this work and identified the project-root interpreter.
2. **Questions:** (1) Provide `BẮT ĐẦU IMPLEMENTATION T-P3-BATCH` to satisfy the explicit start gate; proposed action after receipt: implement the brief. (2) Provide an authorized project venv at this worktree's configured `.venv` path; proposed action: use it for the limiter and tests.
3. **Plan:** In progress: inspect the guard and all config writes, then fill Configuration impact. Next: add ordered GC and write-route regression tests and rename the cosine helper. Finally: run scoped tests, 3–6 scratch mutants, pre-mortem probes and audit; report results and clean owned scratch. Done when these checks pass.

### Research required before code

Inspect the project-owned test helpers and writer call sites, pytest fixture ordering evidence, and every cosine helper caller. Verify external behavior against installed sources where needed; installed environment currently unavailable.

### Configuration impact

None: the cosine helper is renamed without changing its arguments, calculations, literals, configuration or behavior; no deployment setting or profile is touched. The test-only guard concerns fixture ownership, not runtime configuration.

## Steps

- PM correction: limiter is worktree-local; interpreter is project-root venv. Other write forms are explicitly out of scope (Noticed, not done).
- Verification: worktree limiter ran review, fit, dedup and changed-module importer `tests/profile/test_validation.py`; 1545 passed, 3 skipped, 10 failed. Five fit failures were fixed and pass in the delta; five review process termination failures remain.
- Mutants: scratch copies removed GC restoration, disabled the put guard, and removed AST direct-write detection; all three selected tests failed for the intended reason.
- Noticed, not done: aliases and open can evade direct-write detection; PM explicitly excluded expanding the scanner in this task.
- Approval: decisions 86 and 135 cover the started scopes; project-root .venv is present. Next: implement and verify.
- Guard cause: token scan approximates indirect writes because tests pass fixture paths through helpers and fit entry points; it lacks path/content semantics. Write routes observed: put/local/local_profile, Path.write_text/write_bytes, open, overlay writer and fit entry points; evidence and storage writes target other trees.

- Step 0: HEAD c4d980e; task file existed with a PM placeholder. Next: resolve the implementation start gate and missing worktree venv.
- Inspection: GC restoration fixture and private helper references found; no runtime changes made. Next: inspect write guard and config-writing routes.

## Completion report

- **Work completed:** changes listed in Worker completion. Public cosine calculation unchanged; put checks top-level fitted key; direct writes use AST call/path structure; GC test explicitly advances fixture teardown after a window.
- **Result and evidence:** HEAD c4d980e; import origin is this worktree's src/curation/__init__.py. `python -B tools/agent-workflow/test_slot.py -- python -m pytest -q tests/review tests/fit tests/dedup tests/profile/test_validation.py --basetemp=<task>/base`: 1545 passed, 3 skipped, 10 failed in 661.20s. Five fit failures were a false positive from comments; after fix, limited `pytest -q tests/fit/test_fit_region_ownership.py tests/fit/test_fit_profile.py::test_a_missing_fit_key_is_refused tests/review/test_rvw_process.py::test_collector_restored_after_window --basetemp=<task>/retest2`: 19 passed. Three scratch mutant selected tests: 3 failed as intended. Ruff check: `All checks passed!`; ruff format --check: `5 files already formatted`.
- **Important changes and reasons:** token scan approximates indirect helper/fit writes rather than observing destinations; direct Path writes are detected by AST call and target, while the common put writer checks the actual content. The former substring check matched a comment in copied example YAML; restrict it to a top-level key.
- **Problems, risks and remaining work:** five review tests failed to stop recorded Windows processes (process.py tests at lines 137, 151, 406; run.py tests at lines 358, 617); cause not established. Get-Process found no remaining recorded PIDs 11788, 10192, 18980. Full suite not repeated after fixes; review not_run. PM confirmed apparent secrets README deletion is a sandbox artifact; denied path untouched.
- **Pre-mortem:** GC test could pass if cleanup does not run: explicit next() teardown and deletion mutant failed. Put check could pass on block-style YAML: disabled guard mutant failed. Direct write check could pass on live overlay: removed AST detection mutant failed. Alias/open alternatives are out of scope, documented above.

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| GC restoration and cosine coupling | tests/review/test_rvw_process.py; src/curation/dedup/{clusters,groups}.py at c4d980e | matching lines | fixture restores GC; groups imports private helper | source-verified |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Cosine helper public name; calculation unchanged | None | Existing behavior tested in dedup suite | None changed | Not applicable: no user-configurable setting | No new runtime literals |

## Handoff

- **Current status:** REVIEWING; five review process tests failed.
- **What was already done:** implementation, delta tests, three mutants and Ruff completed; details above.
- **What the next agent must do:** investigate the five process termination failures and review the diff; assess final acceptance with PM.
- **What must not be repeated:** do not use the denied project-root limiter or access denied secrets paths; use worktree limiter. PM owns scratch cleanup.
