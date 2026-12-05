# T-SPOOLRETRY — R-029, R-031, R-040

**PM acceptance (2026-12-06 02:0x):**
- Decision 720: key `apply.spool_unlink_timeout_s`, example 10 (PM default pending user review). Decision 721 C: one pin file, `tests/pins/profile_hashes.json`.
- Review 1 (Claude Opus, merge gate, decision 347): PASS with F1 P2 (the pin guard missed a removed reader), F2/F3 P3. Fix round 1 (Codex) fixed F1-F3 (86 passed, 2 guard mutants killed). The PM read the guard delta.
- PM run on main (`tests/apply tests/profile tests/fit/test_probe_confirm_pins.py` and the top-level tests): 2901 passed, 5 skipped, in 19 min 30 s.
- Limits:
  - F4: a cleanup budget expiry replaces an earlier error or Ctrl+C. This was pre-existing and is accepted.
  - The guard's reader-file list is fixed in the test (P3, PM note).
  - Native Linux runs only in CI.

## Brief header

- **Goal:** Bounded, honest spool unlink retry and one file for whole-profile pins.
- **Done check:** Sharing-violation, timeout, immediate error, configuration, pin guard, mutation and static checks described in the assignment.
- **Scope:** Apply spool cleanup, profile key and examples, documentation, pins and tests, this task file.
- **Out of scope:** GPU, networking, installs, apply execution, commits.
- **Output:** Under ten lines, with details here.
- **Step budget:** About 80 tool calls.
- **Run limit:** CPU only; target 2026-12-06 00:50.
- **Trivial:** no.

## Step 0

- **Unknowns and failure modes:** Windows handle contention may outlive the budget; other permission errors must not retry. Profile hashes also bind generated evidence. Wait inventory and stage identity require explicit treatment.
- **Questions:** None blocking; fail loudly after the budget and retain the original exception details.
- **Plan:** Inspect cleanup, configuration and pin consumers; implement and test the bounded retry and required key; consolidate and guard pins; run requested checks and report gaps. User approved Step 0 and implementation.

## Task brief

- **Task name:** T-SPOOLRETRY
- **Responsible role:** implementer
- **Task difficulty and assigned model:** not specified
- **Reasoning effort and reason:** not specified
- **Preloaded skills:** config-audit
- **Current status:** QA continuation; final short-path selection running.
- **What was already done:** T-SPOOLUNLINK closed the reader; actual external handle owner remains unproven.
- **Expected output:** Bounded retry and centralized profile pins, validated by the assignment's checks.
- **Constraints and security cautions:** No secrets, live apply, downloads, GPU or commit.
- **What must not be repeated:** Do not claim the spool handle owner was identified.
- **Ignored evidence paths:** None required for the implementation.

### Research required before code

Read T-SPOOLUNLINK, T-APPLYSTOP, apply plan and settings, profile model/read/load paths and named pin tests. Verify the repository's Windows error classification and wait inventory.

### Configuration impact

`apply.spool_unlink_timeout_s` is a required positive finite duration in the profile schema and `ApplySettings`, declared in shipped example profiles. It controls only the deadline for removing each private plan spool, including startup sweep; it does not change plan artifacts and must be excluded from stage identity. A bounded short sleep is a safety-bound retry cadence. Existing journal path and spool lifecycle are affected; model, provider, device, inference, worker and storage choices are unchanged.

## Steps

- Inspected prior spool incident, configuration audit, cleanup paths and wait inventory; ownership of the transient handle remains unknown. Next inspect profile loading and pinned identities.
- Added a per-spool sharing-violation deadline and required profile key; centralized the known changing pins. Initial targeted run: 46 passed, 8 failed (seven stale pins and one test assertion); fixes are unverified. Next complete pin guard, documentation and verification.
- Focused run after the first fixes: 54 passed in 41.20 s. Added inventory and value-change assertions and a Windows open-handle test afterwards; the expanded test selection reached 98% with a large failure cluster and has not completed.
- Ruff check: `All checks passed!`; format check: `13 files already formatted`. Mypy win32: `Success: no issues found in 13 source files` before the final test edits; Linux: `tests\\apply\\apply_helpers.py:224: error: Module has no attribute "CreateJunction"  [attr-defined]` (existing platform-specific helper).
- QA continuation: captured first failure (`run2.txt`: 720 passed, 2 skipped, 1 failed): generated profile JSON schema lacked the new key, a defect caused by this diff. Updated the schema; generator `--check` passed and `run3.txt` reports 830 passed, 2 skipped, including Windows apply tests. Remaining profile and top-level tests are running.
- `run4.txt`: 2126 passed, 3 skipped, 1 failed, stopped early; ground-truth pin test exceeded the Windows path limit (267 vs 259 characters). That test passed with a shorter base in this checkout and in the main checkout; Git refused to verify main checkout status due to dubious ownership, so environment classification remains unproven. The failing test source does not reference `.secrets/README.md`.
- `short.txt`: 3 passed, including the pin guard's unused-entry and changed-key probes and real Windows transient handle. `held.txt`: 1 passed, a real handle held past the budget. Three scratch-copy mutants killed (sharing code, deadline, unlink), details in `mutants.txt`.
- Final Ruff: `All checks passed!`; format: `13 files already formatted`; mypy win32: `Success: no issues found in 13 source files`; mypy linux: `tests\\apply\\apply_helpers.py:224: error: Module has no attribute "CreateJunction"  [attr-defined]` (unchanged helper line). Final short-path top-level and pin selection running as `run5.txt`.
- `run5.txt`: pytest summary `108 passed, 1 skipped in 20.09s`; PowerShell wrapper exited 1 after capturing a test's expected stderr as `NativeCommandError`. No test process remains. The requested every-importer selection was not enumerated; native Linux tests were not run.

## Completion report

- **Work completed:** Retry, required profile key, schema, example, documentation, pin data and regression tests.
- **Result and evidence:** QA continuation counts and commands are recorded in Steps; the last pytest summary passed but its wrapper exited 1.
- **Important changes and reasons:** Retry only sharing violations, bound cleanup per spool, preserve the caught error and include path and budget; profile timeout is excluded from stage identity.
- **Problems, risks and remaining work:** Linux mypy reports the existing helper issue. The 267-character-path failure passed with a short base, but main checkout cleanliness could not be verified after Git's ownership refusal. The inventory enforces listed keys and shipped profile values; independently establishing actual consumption of every fit pin remains an open guard limitation. Every changed-module importer was not enumerated, and native Linux tests were not run. No commit or apply execution.

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Prior cleanup | tasks/active/T-SPOOLUNLINK.md | raw | Reader closes; handle owner was not established. | experiment |
| Sweep and discard | src/curation/apply/plan.py | raw | Both currently unlink once and ignore only missing files. | source-verified |
| Timeout inventory | src/curation/profile/waits.py | raw | Time-valued keys require an inventory entry. | source-verified |
| Prior timeout configuration | tasks/active/T-APPLYSTOP.md; src/curation/apply/settings.py; src/curation/profile/model.py, reads.py, load.py | raw | Required positive finite key is read by settings and excluded from stage identity. | source-verified |
| Windows error classification | src/curation/apply/fsops.py | raw | Existing code reads the optional winerror attribute. | source-verified |
| Profile pins | tests/profile/test_t030p3_schedule_profile.py, test_t032_fix1_identity.py; tests/fit/test_probe_confirm_pins.py | raw | Four profile pins and three derived fit/profile pins change; historical pins have distinct guards. | source-verified |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Spool unlink deadline | apply.spool_unlink_timeout_s | profile number > 0; settings finite positive, not bool; required | configs/curation.example.yaml (inherited) | test_spool_budget_override, test_bad_spool_budget_is_refused, test_discard_reports_a_held_windows_handle_after_the_budget; passed | configurable |
| Retry cadence and error code | N/A | 0.05 s cap; Windows error 32 only | N/A | test_transient_sharing_violation_sweeps_spool, test_other_permission_error_is_immediate, test_discard_waits_for_an_open_windows_handle; passed | safety-bound / protocol-bound |

## Handoff

- **Current status:** Implementation and requested core regressions complete; remaining verification limitations above.
- **What was already done:** Implementation, pin migration, schema correction, focused and expanded tests, three killed mutants, static checks above.
- **What the next agent must do:** Resolve the main-checkout verification blocker, prior full-file Linux mypy helper issue and unenumerated importer tests; review fix round 1 below.
- **What must not be repeated:** Do not infer handle ownership from WinError 32.

## Worker completion

- [x] **Changes:** Bounded spool retry, profile key, schema, examples, documentation, centralized pins and fix-round reader guard and error rendering are in the worktree.
- [x] **Checks:** Fix round 1: 86 passed, two guard mutants killed; Ruff and format passed; mypy win32 and linux passed on four changed Python files. Earlier broader results and limitations remain recorded above.
- [x] **Cleanup:** No test process remains; no commit or apply execution. Task scratch is retained, including captured reports and test trees that may contain links, to avoid traversing them.
- [x] **Remaining:** Independent delta review; prior main-checkout verification and unenumerated importer and native Linux checks remain open.

Cost: tool calls exceeded the approximate 80-call budget including waits; QA continuation wall time approximately 60 minutes, plus prior 45 minutes.

## Review 1

Step 0 (read-only, approved): unknowns were whether the retry is limited to WinError 32 and to the budget, whether the key works end to end, and how strong the pin guard is. Plan: read the diff and decisions 675/720/721, run the brief's test sets once, run at most 3 probes. Finish line: verdict and findings here.

**Verdict: PASS with one P2 finding.** Under the brief's rule only proven P0-P2 findings block, so the PM decides whether F1 must be fixed before the merge.

Checks: test_slot `pytest -q -n 2`: `test_spool_retry`, `test_t_af_24_plan`, `test_apply_settings`, `test_t030p3_schedule_profile` (pin guard), `test_t032_fix1_identity`, `test_config_key_effect`, `test_probe_confirm_pins`, `test_wait_limits`, `test_examples_and_modes`, `test_production_loader_guard`, `test_gpustart_profile`, `test_validation`. Result: `985 passed in 673.44s`. Probes (2): (a) Linux mypy on a scratch copy of `main:tests/apply/apply_helpers.py` gives `apply_helpers.py:223: error: Module has no attribute "CreateJunction"`, so the error already exists on main (the line is unchanged; it moved to 224 because one line was added above it). (b) A real held handle and `_unlink_spool(p, 0.1)` keep `winerror 32`, `errno 13` and `filename`, and the message includes the path and the budget.

Verified correct:
- `plan.py:191-206`: only `winerror == 32` is retried, and any other `PermissionError` is raised again at once. The total time is the budget plus one unlink, because each sleep is `min(0.05, remaining)`. The error that is raised is the original object, so its traceback and `winerror` are kept.
- The journal lock is held while retrying, which the sweep's single-planner invariant requires.
- If the sweep's budget runs out, the error is raised before `build_plan`, so the run refuses instead of skipping the file. `docs/execution.md` documents this.
- The key is in model, schema, settings, `execute.py`, `UNHASHED_CLOCKS` and `waits.py` (`none`, consistent with the other clock-compared keys). Excluding it from the hashes matches decision 675 (F-074/PF-018).
- The dev, server and e2elarge profiles inherit the key through `extends`. `experiments/e2elarge/corpus*.yaml` have no `apply` block.
- None of the moved pins changed what it guards: historical = old `PINNED`, `E2E_CONFIG` = the shipped e2elarge pin (old values equal), and `PIN_CALIBRATOR_POSIX` and `PIN_STAGE_INPUTS` are unchanged.
- The Windows real-handle tests are bounded (budget 0.1 or 2 s, `join(timeout=2)`), and the doubles are labelled.
- The 267-character path failure is environmental: it comes from the long basetemp and passes with a short one.

Findings:
- **F1 P2** `tests/profile/test_t030p3_schedule_profile.py:168-175`: the guard compares the JSON's top-level keys with a fixed set and checks only the `shipped` hashes. It never checks that some test reads `probe_fit`, `probe_overlay`, `probe_config` or `historical`. Reproduction (static, source-verified): replace `_PROFILE_PINS["probe_fit"]` in `tests/fit/test_probe_confirm_pins.py:45` with a literal and the guard still passes. Observed: "every pin is used" (decision 721 C) is enforced only for an added unknown key. Expected: dropping a consumer fails the guard. Minimal fix: for each top-level key, the guard asserts that at least one `tests/**/*.py` file other than itself contains both `profile_hashes.json` and `["<key>"]`.
- **F2 P3** `plan.py:201-203`: the message reads `[WinError 32] [WinError 32] …: '\\?\…': could not remove spool … within 0.1 seconds: '\\?\…'`, with the code twice and the path three times. Fix: build `message` from `exc.strerror`, not from `str(exc)`.
- **F3 P3** `configs/curation.example.yaml:894`: the comment lacks the sibling keys' "example value, PM decision pending user review" tag, and `tests/pins/profile_hashes.json` records no commit for its measurements. The "(was …)" trail in `test_probe_confirm_pins.py` and `test_t030p3_schedule_profile.py` has no T-SPOOLRETRY entry for the old values (`9a7ab85f…`, `65f69e44…`, `da187822…`, `ffcc6b85…`, `85d4ed65…`, `bd45f263…`, `4dc9b01c…`).
- **F4 P3** (behaviour that already existed): `build_plan` (`except BaseException: plan.discard()`) and `_planned`'s `finally`. If the budget runs out, the `PermissionError` replaces a pending `KeyboardInterrupt` or failure as the error the caller sees; the first one stays only as `__context__`. Before this change one unlink did the same, but it is now delayed by up to the budget. Accepted limit.

`not_run`: native Linux tests (CPU Windows host); a full-suite run (not allowed in worktrees); the importer sweep beyond the sample above. Scratch: `.tmp/rv` removed.

## Fix round 1

- **F1:** Guard parses the two test sources that load the pin file and requires every pin group to flow from a pin-file assignment into an assertion in a separate test; the historical and shipped groups are parametrized by profile. `test_profile_pin_inventory_detects_a_removed_reader` removes `probe_fit`'s source reader in memory and checks refusal. The existing guard also rejects an unused entry and a changed shipped key. The source scan is deterministic under xdist.
- **F2:** Timeout text uses `strerror`, preserves the original exception and existing filename, and adds the budget; real Windows handle test checks one `WinError 32` and one rendered filename. Labelled doubles without a filename receive the spool path.
- **F3:** Annotated example 10 as PM default pending user review (decision 720); [pin README](../../tests/pins/README.md) records the measurement command. F4 is an accepted limit and was not changed.
- **Checks:** `test_slot.py -- python -m pytest -p no:cacheprovider -q -n 2 --tb=short tests/apply/test_spool_retry.py tests/apply/test_t_af_24_plan.py::test_discard_reports_a_held_windows_handle_after_the_budget tests/profile/test_t030p3_schedule_profile.py tests/profile/test_t032_fix1_identity.py tests/fit/test_probe_confirm_pins.py tests/profile/test_config_key_effect.py --basetemp .tmp/fy`: **86 passed**. First attempt: 84 passed, 2 failed because Windows renders the filename as a representation; fixed and reran. Two scratch-copy guard mutants killed: ignoring missing readers and rejecting all readers (`guard-mutants.txt`). Ruff: `All checks passed!`; format: `4 files already formatted`; mypy win32 then linux: `Success: no issues found in 4 source files` for each.
- **Configuration audit:** No new setting or changed operational literal; the existing `apply.spool_unlink_timeout_s` audit row and override/refusal tests above remain applicable. The error rendering and test-only AST checks add no configurable behavior.
- **Current status:** Fixes complete; independent delta review pending. **What was already done:** tests and two mutants above. **What the next agent must do:** review the fix and prior remaining limits. **What must not be repeated:** do not infer the handle owner from WinError 32. No test process remains; scratch reports and test trees are retained.

Cost: approximately 30 tool calls; wall time approximately 11 minutes.
