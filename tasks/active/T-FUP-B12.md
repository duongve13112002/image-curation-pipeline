# T-FUP-B12: test and tooling P3 follow-ups (backlog batches B1 and B2)

Brief: `.tmp/pm-state/briefs/T-FUP-B12.md` (PM). Backlog rows 2, 3, 4 of `tasks/active/T-FUP-BACKLOG.md` (this worktree). Copy the sections of `.agents/policy/AGENT_TASK_TEMPLATE.md` below this line and fill them.

## Step 0

- **Unknowns and failure modes:** subprocess pipe ownership and platform availability; fixture settings may have other invalid fields; changing fixture values may affect digest pins. No network or GPU evidence is authorized.
- **Questions:** None blocking; the brief approves this plan and specifies the start gate.
- **Plan / finish line:** (1) inspect crash assertions, settings and bounded waits, recording root causes and class sweeps; (2) update tests, fixture and evidence classification; (3) run specified suites and scratch mutants within the budget; finish with audited results and cleanup. R-031, R-004.

## Task brief

- **Task name / role:** T-FUP-B12, worker; model and effort not explicitly assigned.
- **Expected output:** close backlog rows 2–4; scope tests, helper, supervisor test, N164 and this task file.
- **Constraints:** project interpreter and limiter, CPU only; no network, Git writes or secrets.
- **Research required before code:** inspect project implementation, settings validation and N164 provenance; no external API changes.

### Configuration impact

No runtime code or operational settings change is planned. Fixture values are test-only; the supervisor wait bound remains unchanged and is tested.

## Steps

- Step 0: approved in the assignment; inspect the three gaps and relevant callers next.
- Root causes: row 2 allowed either aggregate error although a shard stores a specific crash reason; the only other either-text assertion is the intentional timeout case, which checks the detailed timeout separately.
- Row 4: the general profile fixture was not checked against stage settings; S6 accepts logistic/gbm and S7 refuses subset_call. Remaining values need the stage and consumer suite to check them.
- Row 3: existing supervisor tests cover complete streams but not streams held open after child exit. Both 45-second callers share Invoke-Bounded; its process and stream waits share one budget; the remaining sleep is the poll interval, covered by event/heartbeat tests.
- Pre-mortem: an aggregate error can hide a wrong shard reason; fixture changes can invalidate digest pins or other consumers; a short timeout test can pass without exercising an exited child or leave a grandchild running. Pin the detailed reason, run consumer suites and use an owned self-terminating child for any future stream test.
- Implementation: updated fixture, removed its CLI overrides, pinned the shard crash reason, and corrected N164 provenance. A protection hook denied the supervisor-test edit; no retry.
- Verification: launched the combined CPU suites through this worktree's limiter; remaining work is to capture results and hand off the blocked supervisor test.
- Targeted crash plus CLI suite: 86 passed; existing supervisor tests: 12 passed. Ruff check: `All checks passed!`; format: `3 files already formatted`.
- Consumer sweep found VLM tests importing the helper indirectly, so the remaining VLM suite runs separately; combined suite continues.
- Scratch mutation preparation: copying src succeeded, but the hook rejected the scratch write because its path argument was not literal. Mutants not run; no retry or bypass.
- Additional unit results: remaining VLM suite `509 passed, 1 skipped in 267.60s`; combined suite interrupted after 53% at the tool-call budget, so it has no final result. Supervisor suite `12 passed in 20.34s`.
- Cleanup: `.tmp/T-FUP-B12` retained: test trees contain reparse points and `.secrets` paths. Removal of the independent `mutant-src` copy was rejected by the hook for a computed target; no retry. The interrupted limiter command returned exit 1; descendant teardown was not independently verified.

## Completion report

- **Work completed:** tests/gpu_pass/test_spawn.py, tests/profile/profile_helpers.py, tests/cli/cli_helpers.py; N164 claim classes corrected.
- **Important changes and reasons:** fixture now uses values accepted by stage settings; assertions inspect the shard failure; primary source was not read for N164 PowerShell source claims.
- **Result and evidence:** unit: limiter plus `-m pytest -q tests/gpu_pass/test_spawn.py::test_a_hard_crash_loses_only_the_shard_in_progress_and_a_rerun_resumes tests/cli --basetemp .tmp/T-FUP-B12/pytest-target -p no:cacheprovider`: 86 passed in 24.71s. Limiter plus `-m pytest -q tools/agent-workflow/tests/test_pm_supervisor.py --basetemp .tmp/T-FUP-B12/pytest-supervisor -p no:cacheprovider`: 12 passed. Limiter plus `-m pytest -q tests/vlm --ignore=tests/vlm/test_vlm_settings.py --basetemp .tmp/T-FUP-B12/pytest-vlm -p no:cacheprovider`: 509 passed, 1 skipped. Combined `tests/gpu_pass tests/profile tests/cli tests/apply/test_apply_cli.py tests/vlm/test_vlm_settings.py tools/agent-workflow/tests/test_pm_supervisor.py` interrupted at 53%, no result. Scoped `git diff --check` clean. Ruff: `All checks passed!`; `3 files already formatted`. Named `test_evidence_hash_scopes` and `test_json_depth` not found in searched test trees.
- **Problems, risks and remaining work:** supervisor test blocked by a PreToolUse protection hook; mutants not_run because scratch mutation write was denied. Other settings' full acceptance, combined suite, scratch cleanup and descendant teardown remain to be verified. No GPU/network run authorized; not_run.

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Crash reason | src/curation/gpu_pass/run.py at 3438b40 | raw | Worker crash and timeout have distinct shard reasons | source-verified |
| S6/S7 values | src/curation/router/settings.py, src/curation/vlm/stage_settings.py at 3438b40 | raw | logistic and per_keyword_calls are accepted | source-verified |
| Redirection provenance | docs/note/N164-powershell-start-process-redirection-and-waitforexit.md | raw note; upstream summary | Upstream PowerShell source was not read directly | assumption |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Fixture calibrator and verification form | router.calibrator.kind; vlm.keyword_verification.form | S6 and S7 settings | test fixture only | Existing settings tests; test results pending | test-only |
| Supervisor status bound `-StatusTimeoutSeconds` (PM, after the hook block) | parameter, default 45, `ValidateRange(1, 3600)` | the PM supervisor command line (default unchanged) | `-StatusTimeoutSeconds 2` against a held-pipe double: `cli_status_timeout` | `0` refused by `ValidateRange` | tooling bound, configurable |

## Handoff

- **Current status:** DONE after PM completion (2026-11-15): the PM added `-StatusTimeoutSeconds` and its two tests in `tools/agent-workflow/` (closed to workers by the hook), reran `tests/cli tests/gpu_pass tests/profile tests/vlm` outside the Codex sandbox (3176 passed, 17 skipped) and the supervisor tests (pass); Gemini review PASS. Worker mutants stay `not_run` (scratch write denied). Original worker status: BLOCKED; supervisor test and scratch operations rejected; budget reached.
- **What was already done:** fixture and crash assertion edits, N164 provenance correction, suite launched.
- **What the next agent must do:** add the supervisor timeout test through an authorized channel; complete verification, class sweep and scratch mutants; inspect and safely clean retained scratch without touching `.secrets` or traversing links; verify descendant teardown.
- **What must not be repeated:** the rejected protected-file edit; do not bypass the protection hook.

## Worker completion
- [x] Changes: pinned crash reason, corrected fixture values and CLI overrides, relabeled N164 provenance.
- [x] Checks: 86 targeted/CLI, 12 supervisor, 509 VLM passed; one skipped; combined suite interrupted at 53%; Ruff passed.
- [x] Cleanup: scratch retained because it contains links and `.secrets` paths; deletion of the independent copy was blocked; descendant teardown unverified.
- [x] Remaining: supervisor timeout test, mutants, combined suite, class sweep and safe scratch cleanup; see handoff.
