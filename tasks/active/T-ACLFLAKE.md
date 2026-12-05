# T-ACLFLAKE: CI failure of `test_real_stale_inherited_allow_is_refused_and_the_record_kept`

## Brief header

- **Goal:** root cause of the Windows/Python 3.11 CI failure (run 47493259949, main 2d0913c4), then one complete fix.
- **Done check:** root cause with evidence; fix; `test_agy_aclfix.py` green locally; 1-3 mutants killed; ruff, `ruff format --check`, mypy win32 and linux on changed files.
- **Scope:** `tools/agent-workflow/tests/test_agy_aclfix.py`, the ACL restore guard only if it is the cause, this file.
- **Out of scope:** commits, frozen files without a stated need, other tests.
- **Output:** report under 8 lines. **Step budget:** about 50. **Run limit:** no network, GPU, paid calls, agy turns.
- **Trivial:** no (Step 0 approved by the PM in the brief).

## Step 0

1. **Unknowns and failure modes:** guard fail-open for some parent DACL layouts vs. a test precondition that does not hold on some runners; ACL edits must stay under this worktree's `.tmp`.
2. **Questions:** none open (the brief settles scope; decision 77 gives the implementation command).
3. **Plan:** read the test, helpers and `restore_turn_acl`; reproduce with a runner-like parent layout (print `problems` and SDDLs); fix the guard or the test; mutants; lint.

## Task brief

- **Task name:** T-ACLFLAKE. **Responsible role:** dev. **Model/effort:** not stated by the PM for this file.
- **Constraints:** ACLs changed only under `.tmp/T-ACLFLAKE/`; no `~/.gemini`; no `.secrets/`; no Git writes.

### Research required before code

The test and helpers (`DENY.managed`, `_parent_inherits`, `_with_parent_aces`), `restore_turn_acl`, `grant_turn_acl`, note N222.

### Configuration impact

None: test-only change; no runtime code, profile key or default touched.

## Steps

1. Read the CI log (`.tmp/ci-47493259949-failed.log` lines 417-443): only `problems` lacks "differs"; `tmp_path` is `D:/a/.../popen-gw0/...` under Python 3.11.9.
   Hypothesis: the "stale" `(A;OICIIOID;GA;;;BA)` is produced by the runner's parent (drive-root default inherit-only `GA;;;BA`).
2. Probe (`.tmp/T-ACLFLAKE/probe/test_probe_acl.py`, scratch, removed): local parent `D:(A;OICIID;FA;;;SY)(A;OICIID;FA;;;BA)(A;OICIID;FA;;;OW)` -> "differs", record kept (pass);
   drive-root-default parent -> parent SDDL holds `(A;OICIIOID;GA;;;BA)`, the OS keeps it, `problems == []`: the CI failure reproduced; a fabricated-SID stale ACE -> "differs" under both layouts.
3. Fix in the test: `STALE_SID = "S-1-5-21-1-2-3-9"` (no parent can produce it), an explicit precondition assert on the parent SDDL, and a `drive_root` parametrization that writes the drive-root default DACL on a scratch parent (the CI layout).
   `test_agy_aclfix.py` 74 passed; with `test_agy_aclfix3.py` (imports it) 85 passed.
4. Mutants (scratch copies under `.tmp/T-ACLFLAKE/mut/`, removed): M1 `STALE_SID = "BA"` killed (both params, the precondition fires); M3 precondition inverted killed; M2 `drive_root` reset dropped survives (equivalent: with a fabricated SID the outcome does not depend on the parent layout).

## Completion report

- **Work completed:** root cause found and reproduced; test fixed; guard unchanged.
- **Result and evidence:** root cause: the test's precondition ("the stale ACE is not produced by the scratch parent") did not hold on the CI job. `tmp_path` on Python 3.11.9 is not protected (os.mkdir ignored mode 0o700 on Windows before the gh-118486 fix; assumption on the exact backport version, consistent with 3.12 passing), so the scratch parent inherits the drive-root default whose inherit-only `(A;OICIIO;GA;;;BA)` produces exactly `(A;OICIIOID;GA;;;BA)`. That ACE is real, not stale; the OS keeps it, the restore is exact and returning `[]` is correct. Not a fail-open defect: the final SDDL equals the recorded before SDDL, no allow ACE is added.
- **Important changes and reasons:** `tools/agent-workflow/tests/test_agy_aclfix.py`: stale ACE trustee is a fabricated SID; precondition assert; `drive_root` parametrization covering the CI layout locally.
- **Problems, risks and remaining work:** `agy_backend.py` (SMOKE_FROZEN, decision 703) untouched, so no smoke or matrix evidence is needed. The CI layout is emulated (drive-root default DACL), not read from the runner.

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| What failed on CI | `.tmp/ci-47493259949-failed.log` 417-443 | raw | only "differs" missing; Python 3.11.9, `D:/a/...` basetemp | experiment |
| Guard behaviour | `tools/agent-workflow/agy_backend.py:3986-4023` | raw | "differs" only when `dacl_equal(before, after)` is false | source-verified |
| Parent layout effect | probe, local Windows 11, Python 3.12.10 | raw | drive-root parent produces `(A;OICIIOID;GA;;;BA)`; restore exact | experiment |
| mkdir 0o700 on Windows by Python version | CPython gh-118486 (memory, not re-read) | summary | 3.12.4+ protects; 3.11.9 predates the fix | assumption |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| `STALE_SID`, `DRIVE_ROOT_DEFAULT` | none (test fixtures) | n/a | n/a | n/a | test-only |

### Checks

- `ruff check tools/agent-workflow/tests/test_agy_aclfix.py`: `All checks passed!`; `ruff format --check`: `1 file already formatted`.
- `mypy --platform win32` and `--platform linux` on the file: `Success: no issues found in 1 source file` (each).
- `not_run`: the CI rerun (the PM commits and pushes).

## Handoff

- **Current status:** done; the test file green locally (74 passed; 85 with `test_agy_aclfix3.py`).
- **What was already done:** root cause reproduced; test fixed; 3 mutants (2 killed, 1 equivalent).
- **What the next agent must do:** commit and push; confirm the Windows 3.11 CI job passes.
- **What must not be repeated:** do not change the guard in `agy_backend.py`: it is correct (the "stale" ACE was real on the runner).
