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
