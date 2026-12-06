# T-AGYTMP: short temp folder for the agy test runner

Decisions 747, 748 (user chose option B: change the matrix-bound runner temp layout, then rerun the agy matrix). R-040.

## Problem (measured 06/12)

After each agy-dev turn the host runs the PM's `--tests-file` through the Codex test runner (`agy_backend.resolve_test_runner`). Its TEMP is `<worktree>/<runtime.scratch_dir>/agy-test-<name>-<10 hex>/tmp` (about 112 characters), so pytest temp paths reach 292 characters and about 130 tests per run fail on the pipeline's deliberate Windows check (`src/curation/storage/keys.py:26`, 259 characters; this check stays).

## Step 0 design (Claude Opus high, read-only, `.tmp/cli-jobs/agytmp/001.result.md`)

- TEMP = `<root>/<agy.test_tmp_dir>/<id8>/t`: new required field `test_tmp_dir` in `agy_profiles.json` (example `.tmp/at`), `id8` = `sha256("agy-test-<name>")[:8]`. The host creates the base with a root marker and `<id8>` with an owner marker (scheme of `codex_backend.py:1082-1129`), then `t`. The sandbox gets one write entry, `t` only; the Codex scratch (markers, hypothesis, mypy) stays in the worktree; `codex_backend.py` and the Codex config are unchanged.
- Lengths: 41 + 19 = 60 for TEMP; with `pytest-of-ADMIN/pytest-0/popen-gw1/` and a 144-character test tail 240; worst case (20-character user, `pytest-999`) 257 of 259. Old layout 292.
- Files: `agy_backend.py` (key list, validation via `validate_check_dir`, `resolve_test_runner` grant `cx["write"] == [job tmp]`, helpers `test_tmp_path` / `prepare_test_tmp` / `remove_test_tmp`, `test_cycle` sets TEMP/TMP/TMPDIR before `tmp_identity`, `policy_sha256` uses a `<test-tmp-id>` marker); `cli_worker.py` (`agy_clean_test_scratch` removes `<id8>` after a run and on retire); `agy_profiles.json` (new field). All three are matrix-bound: matrix rerun required (accepted, decision 748).
- Invariants kept: exactly one grant, `extra_write_paths` still refused; `write_paths` checks (inside root, no links, no deny overlap); `refuse_venv_writes`; base folder outside the worktree, not under `.tmp/worktrees`, no overlap with `check_dir` or `.tmp/pm-state`; scratch strictly inside the checkout; ownership markers (unmarked or linked folders never deleted); relinked-tmp check unchanged; one digest across worktrees; sandbox cleanup of 0o700 dirs still runs inside the sandbox.
- Tests: (a) layout outside the worktree and the 259 sum, fails on the old layout; (b) exactly one write entry; (c) override honoured, missing / absolute / `..` / `.tmp/worktrees/x` / overlap refused; (d) unmarked folder, foreign owner and junction refused, nothing deleted (junction case in `win32_only_tests.json`); (e) cleanup after a cycle and on retire, relinked `t` reported and not followed; (f) digest stable across names and worktrees, changes with `test_tmp_dir`. Change `test_agy_build.py:601-611` (asserts no write entry); recheck `test_agy_build2.py:548-575`, `test_agy_fix1.py:492`, `test_agy_live1.py:241-389`, `test_agy_build.py:684-689`; fixtures need the new field.
- Pre-mortem: first host-run test grant outside the worktree (bounded to the job's own `t`); leftovers outside the worktree must be removed by retire, orphans reported; unverified assumptions: a `codex sandbox` write entry outside `-C` works and leaves no ACL state outside the folder (verify by a probe before building on it).
- Estimate: 40-50 tool calls build, about 8 mutants; matrix rerun separate.

## Plan

Build (Claude Opus high, worktree `.tmp/worktrees/at`, probe of the grant assumption first) -> two reviewers (security and lifecycle, other families) -> one fix round -> PM targeted run -> merge -> agy matrix rerun -> push. Then decision 750 audit.

## Build progress

- Step 1 probe: passed (section Research evidence). Next: code.
- Step 2 code in `agy_backend.py`, `cli_worker.py`, `agy_profiles.json`; first agy run 1707 passed, 1 failed (the expected old no-grant assertion, `test_agy_build.py:611`). Next: new tests `test_agy_tmp.py`.
- Step 3 tests: `test_agy_tmp.py` 19 passed; 8 mutants on a scratch copy, all caught. Next: lint, bug-class audit, final run.

## Research evidence

| Claim | Class | Evidence |
|---|---|---|
| A `codex sandbox` (installed Codex pin `codex.exe`, `windows.sandbox="elevated"`) `"write"` filesystem entry outside `-C` lets the sandboxed process write there, including a `0o700` folder it creates, and remove what it wrote | experiment (06/12, this machine) | `.tmp/agytmp/probe.py` (removed after handoff; output below), run through the root limiter: `-C <wt>`, one write entry `<root>/.tmp/at-probe/g0000000/t`, payload CPython 3.12.10 `-I -S`; rc 0, `write_grant_file ok, mkdir_grant_0o700 ok, write_in_0o700 ok, rm_in_0o700 ok, rmdir_0o700 ok, rm_grant_file ok` |
| Writes beside the grant stay denied | experiment | same run: `write_parent_id8 PermissionError` (`<id8>` folder), `write_probe_base PermissionError` (`.tmp/at-probe`) |
| No ACL change outside the granted folder | experiment | `icacls` before and after: `<root>/.tmp`, `.tmp/at-probe`, `.tmp/at-probe/g0000000` identical. Changed: the granted `t` (gains `CodexSandboxUsers:(OI)(CI)(M)` and one `S-1-5-21-...` capability ACE, inherited entries copied) and the `-C` worktree (the same two ACEs; existing behaviour of every test run, not new) |
| The host can remove the granted folder after the sandboxed payload emptied it | experiment | `[IO.Directory]::Delete` of `t`, `g0000000`, `at-probe` succeeded; `.tmp/at-probe` gone |
| pytest makes its temp folders with `mkdir(mode=0o700)` | source-verified earlier (`agy_backend.py` SCRATCH_CLEAN_CODE comment, pytest 9.2.0) | reused, not re-read |

## Bug-class audit (runner or scratch temp derived from the worktree)

- `agy_backend.test_cycle` runner TEMP: fixed here (60 characters on this machine).
- `codex_backend.child_env` (called by `cli_worker.run_codex_turn` for Codex workers, and still for the agy runner's Codex scratch): TEMP = `<cwd>/<runtime.scratch_dir>/<name[:40]>-<10 hex>/tmp`. For a Codex worker in `.tmp/worktrees/<wt>` this is 93 + len(name) characters on this machine (62-character worktree, 2-character name `at`; up to 133 with a 40-character name), so a pytest run that falls back to TEMP (no `--basetemp`) reaches 259 the same way (about +27 for `pytest-of-ADMIN/pytest-N/` plus the test tail). Not fixed: `codex_backend.py` is out of scope; workers today pass `--basetemp <wt>/.tmp/<task>` (footer rule 1), which avoids `pytest-of-<user>`.
- `agy_backend.fresh_check_dir` (`<root>/<check_dir>/<32 hex>`, 98 characters): probe reader files only, no pytest; cannot reach 259.
- `agy_probe.py:223` `--basetemp=.agents` (workspace-relative, matrix probe): not in the changed files; short basetemp, no `pytest-of-<user>`; noted only.
- `cli_worker.py`: no other TEMP derivation (grep of `TEMP|TMPDIR|basetemp|scratch_dir`).

## Completion report

### Work completed

- `tools/agent-workflow/agy_backend.py`: new required key `agy.test_tmp_dir` (`AGY_KEYS`, `validate_test_tmp_dir`: `validate_check_dir` rules plus no overlap with `.tmp/pm-state`, `check_dir`, `matrix_record`, `pins_file`, `acl_record_dir`, `adoption_record`, `smoke_record`, case-folded); helpers `test_tmp_path`, `test_tmp_problem`, `prepare_test_tmp` (marker scheme of `codex_backend.prepare_scratch`, owners `root` and `agy-test-<name>`); `resolve_test_runner` grants exactly `[<root>/<test_tmp_dir>/<id8>/t]` through `codex_backend.write_paths` (links, outside-root and deny overlap refused) plus `refuse_venv_writes`, refuses a base overlapping the Codex scratch root or inside the worktree, still refuses `extra_write_paths`; `test_cycle` prepares the folder, checks it equals the grant, sets TEMP/TMP/TMPDIR to it before `tmp_identity`, and records it for cleanup; `policy_sha256` marks `<root>/<test_tmp_dir>/<id8>` as `<root>/<test_tmp_dir>/<test-tmp-id>`.
- `tools/agent-workflow/cli_worker.py`: `agy_clean_test_tmp` (ownership check, identity check, no-follow removal of `t`, then the job marker and `<id8>`; the marked base stays); `agy_clean_test_scratch` calls it after every run (captured path and identity) and on retire (from the profile, even when the runner no longer resolves).
- `tools/agent-workflow/agy_profiles.json`: `"test_tmp_dir": ".tmp/at"` and its `_comment` sentence.
- Tests: new `tests/test_agy_tmp.py` (design tests a-f, 19 cases); `tests/test_agy_build.py::test_test_profile_has_no_grant_and_network_off` now asserts exactly one write row (the runner tmp, outside the worktree) and TEMP equal to it; `tests/win32_only_tests.json` lists the one new turn-driving test.

### Important changes and reasons

- The `<id8>` folder is removed after every run (not only on retire), so no sandbox-ACL'd folder stays outside the worktree between turns; the base keeps its root marker, as the Codex scratch root does.
- Overlap with the Codex scratch root is checked in `resolve_test_runner` (it needs the loaded Codex runtime); the PM-path overlap is checked at profile load.
- `test_tmp_problem` / `prepare_test_tmp` reuse `codex_backend._marker_owner` and `_marked_directory` (unchanged module) instead of copying them.

### Result and evidence

| Check | Command (through `tools/agent-workflow/test_slot.py`, `.venv`, `PYTHONPATH=<wt>/src`, basetemp `<wt>/.tmp/b`, `-n 2`) | Result | Label |
|---|---|---|---|
| Probe | `.tmp/agytmp/probe.py` (kept, with `probe-report.json`) | passed (Research evidence) | CPU live (Codex sandbox, no network, no model) |
| New tests | `pytest tools/agent-workflow/tests/test_agy_tmp.py` | 19 passed | unit + labelled doubles |
| Final set | 51 files: every `tests/test_agy_*.py` (they import `agy_backend` / `cli_worker` directly or through `test_agy_build`) plus `test_process_guard, test_tool_guard, test_guard_settings, test_hook_robustness, test_no_window, test_pm_invariants, test_pm_supervisor, test_precompact_snapshot, test_fs_links, test_cli_worker_agy, test_cli_worker_codex, test_cli_worker_identity, test_cli_worker_live, test_codex_hook_probe, test_codex_hooks, test_ctx_nudge, test_brief_lint, test_clean_checkout, test_cli_worker` | 3971 passed, 14 skipped, 0 failed (421 s) | unit + labelled doubles |
| Lint | `ruff check` and `ruff format --check` on the 4 changed Python files | `All checks passed!`, `4 files already formatted` | static |
| mypy | `mypy agy_backend.py cli_worker.py` | 13 errors, all on unchanged lines (`agy_backend.py:3137, 3885-3889, 3915, 4079`; `cli_worker.py:1144, 1631, 3259, 3262`); none on changed lines | static (pre-existing) |
| Mutants | `.tmp/agytmp/mutants.py` (fresh 3.3 MB copy of `tools/agent-workflow` per mutant, plus `tests/protected_names.py`, `tests/scratch_dirs.py`; `test_agy_tmp.py` + the updated `test_agy_build` test; baseline M0 20 passed) | 8 of 8 caught | mutation |

Mutants (all caught): M1 PM-path overlap only on equality; M2 scratch-root overlap one way only; M3 digest marker drops `test_tmp_dir`; M4 TEMP not overridden; M5 any job-marker owner accepted; M6 cleanup ignores the recorded identity; M7 unmarked base used; M8 retire skips the runner tmp.

`not_run`: the agy matrix (the PM runs it after review, brief); POSIX run of the new tests (no POSIX host here; CI covers it); configs sweep, `test_config_key_effect`, digest-pin suites (pipeline sets, unaffected per brief); full suite (brief).

### Problems, risks and remaining work

- Matrix-bound: `agy_backend.py`, `cli_worker.py`, `agy_profiles.json` changed and the effective-policy digest now holds one write row and the `<test-tmp-id>` marker, so every live-matrix record is stale; matrix rerun required (decision 748).
- First host-run test write grant outside the worktree: bounded to `<root>/.tmp/at/<id8>/t`; the probe shows the elevated Codex sandbox adds two persistent ACEs on that folder only; the folder is removed after every run, so the ACEs go with it.
- Limits (decision 613, not fixed): (1) when `prepare_test_tmp` refuses after creating `<id8>` (for example a planted link at `t`), the after-run cleanup has no record of it; the folder (empty, marked) stays until retire, which removes it or reports it; impact: one empty folder outside the worktree per refused run. (2) The marked base `<root>/.tmp/at` stays, like the Codex scratch root. (3) Orphan `<id8>` folders of workers retired before this change cannot exist (the layout is new); no orphan scan was added.
- Same bug class open in `codex_backend.child_env` for Codex workers in worktrees (Bug-class audit); out of scope.

### Configuration audit

| Setting | Validated config | Example profile | Non-default override test | Refusal test |
|---|---|---|---|---|
| `agy.test_tmp_dir` | `validate_test_tmp_dir` in `load_agy_config` (required key in `AGY_KEYS`, no default) | `agy_profiles.json`: `.tmp/at` | `test_agy_tmp.py::test_override_is_honoured` (`tt/x`, path follows); `test_digest_is_one_across_names_and_follows_the_setting` (`.tmp/at2` changes the digest) | `test_bad_values_are_refused` (missing, absolute, `..`, `.tmp/Worktrees/x`, `.tmp/pm-state/at`, `.tmp`, overlap with `check_dir`, empty, non-string); `test_runner_refuses_a_base_holding_the_codex_scratch` |

New literals: `TEST_TMP_ROOT_MARKER`, `TEST_TMP_JOB_MARKER`, `TEST_TMP_LEAF` (`t`), `TEST_TMP_ID_CHARS` (8), owner string `agy-test-<name>`: artifact-bound; `TEST_TMP_ID_MARK`: protocol-bound (digest marker); `PM_STATE_DIR` (`.tmp/pm-state`): safety-bound; `PROD_ROOT`, `PYTEST_TAIL`, `WINDOWS_PATH_LIMIT`, `.tmp/codex-run` in `test_agy_tmp.py`: test-only. No defect literal.

## Handoff

- **Current status:** REVIEWING (build done; awaiting two reviewers, then PM targeted run and matrix rerun).
- **What was already done:** probe passed; design built as approved; 3971 passed / 14 skipped on the 51 files using the changed modules; 8/8 mutants caught; ruff clean; scratch removed (kept `.tmp/agytmp/probe.py`, `probe-report.json`, `mutants.py` as cited evidence).
- **What the next agent must do:** review security (the one grant, link and marker checks, ACL evidence) and lifecycle (cleanup after run and retire, Limits 1); then the PM reruns the agy matrix.
- **What must not be repeated:** the grant probe (evidence above); the full 51-file run on the same bytes; mutants without basetemp under the copy's own `.tmp` (the protected-names sweep refuses it).

### Noticed, not done

- `codex_backend.child_env` worker TEMP length (Bug-class audit).
- 13 pre-existing mypy errors in `agy_backend.py` / `cli_worker.py`.
