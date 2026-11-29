# T-CIFIX-1129: fix every failure of CI run 46198913774

Kind: code. R-IDs: R-031, R-040; decisions 75, 76, 77, 288. Branch `cifix` at `b11a340a`. Pre-approved (decisions 76, 77).

## Step 0

- Unknowns: what makes agy containment unverifiable on Linux; why Windows agy tests fail; why the T-SUITEFIX fix still fails on CI; which test raised `probe_values`, `'exited' == 'unknown'`, `IndexError`.
- Questions: none (fixing defects CI reveals is pre-approved).
- Plan: group the log failures by root cause, name the breaking commit, audit the class, fix each class once, run the affected files through the limiter. Finish line: every failing id of the log has a fix or a precise skip, and the affected files pass locally.

## Configuration impact

No profile key, default or example changes. Retained literals in the changed path: `newline="\n"` (protocol-bound: evidence bytes are the same on every OS); `win32_only_tests.json` ids and reason (test-only); the CI basetemp form and Windows alias-link step (test-only CI environment).

## Root causes (class audit, S31)

| Group | Evidence in the log | Root cause | Breaking commit | Fix |
|---|---|---|---|---|
| A. agy, ubuntu (68 ids x 2 jobs) | `agy process containment unverified` (26), plus nt-only assertions (`'exited' == 'unknown'` from GetExitCodeProcess 259, `IndexError` in test profile ACL lists, `.venv/Scripts/python.exe`, `not running in a venv`, DID NOT RAISE) | The tests widen `CONTAINED_PLATFORMS` to POSIX (seam of `8f4d005a`), but POSIX `run_contained` returns `unverified` by design (F4) and the builder turn treats that as a problem (`cli_worker.py:2143`); the rest assume nt semantics. The builder turn runs only on win32 in production. The last green CI (19/11) predates these tests (25/11 onward). | `8f4d005a` and later T-AGYBUILD/T-AGYMATRIX tests | Precise skip off win32 for exactly the 68 measured ids (`tools/agent-workflow/tests/win32_only_tests.json`, conftest hook). A listed id that no longer exists is a usage error. Production check untouched. |
| B. agy, windows (272 per job) | `pins.interpreter: base folder entry python3.exe is a reparse point` (`agy_backend.py:833`) | The World fixture pins the job's real base interpreter (`test_cli_worker_agy.py:146`); the toolcache folder holds `python3.exe` as a link, which the D2 check refuses. Host-shape dependence (the dev machine base has none). | T-AGYBUILD2 pins (D1'') | `ci.yml` step (Windows, agent-workflow shard): removes only file links to a regular file in the same folder, fails on any other reparse entry. Production check untouched. |
| C. `tests/cli/test_decide_e2e.py` collection | `No module named 'probe_values'` via `tests/decision/s8_helpers.py:14` | `s8_helpers` relied on `tests/decision/conftest.py` for `tests/stages` on `sys.path`; the CI `tests/cli` session has no such conftest. | `dfff4ee5` | `s8_helpers` puts `tests/stages` on `sys.path` itself. |
| D. shard test | `assert [...] == found` | `tests/probe` (added `dfff4ee5`) in no shard; class audit: `tests/test_*.py` (3 files, `6a18c46d`, `ea5c2882`) ran in no shard and were not checked. | `dfff4ee5` | Added to `fit-vlm`; the test now also requires top-level test files. |
| E. `test_legacy_precision_fit_bytes_are_pinned` (ubuntu) | fit and overlay sha differ | `fit/probe.py` wrote the report and overlay in text mode: CRLF on Windows; the pins were Windows bytes. Code defect (evidence bytes differ by OS). Class: `fit/probe_confirm.py:339` overlay, same fix. | `c637e8df` | `newline="\n"`; pins set to the ubuntu CI values, which the dev machine now reproduces. |
| F. `test_gpustart_fix1b` (ubuntu) | `('.../python', -1)` | The double recorded an absent `creationflags` as -1; Popen's default is 0 and the POSIX stdio spawn omits it. | `19927504` | Absent reads as 0 (win32 still requires the group flag). |
| G. `test_vlm_label_exclusions` (windows) | key path 260 > 259 | CI basetemp `.tmp/ci/tests-ground_truth/...` under `D:\a\<repo>\<repo>` leaves no margin. Breaking commit not isolated (test from `f83f5f4b` passed on 19/11). | not isolated | CI basetemp drops the `tests/` prefix (6 characters). |
| H. `test_pool_thread_guard` (ubuntu 3.11) | `storage-read_3` alive, `_1` gone | The test pinned the serial `_1`; `BoundedPool.serial` only grows and an idle worker can retire. | `4aa4eb9c` | Asserts each pool's name prefix, not a serial. |
| I. profile shard | `test_no_dev_profile_has_an_8b_entry` only | Overlay extended an untracked profile. | `654f3cb7` | Already fixed by `b11a340a` (file absent, confirmed). No other failure in that job. |

## Tests (limiter, `-n 2`, basetemp under `.tmp/cifix/`, Windows dev machine)

- `tests/cli/test_decide_e2e.py` 3 passed (own session); `tests/decision` 348; `tests/probe` 145; `tests/fit/test_probe_confirm_pins.py` + `test_probe_fit.py` 22; `test_gpustart_fix1b.py` 7; `test_pool_thread_guard.py` 10; `test_vlm_label_exclusions.py` 23; `tools/ci/tests` 286; top-level `tests/test_*.py` 45 passed, 1 skipped.
- The 17 agy files with listed ids: 646 passed, 4 skipped (pre-existing skips); `-k pid_state` 6 passed (no false stale error).
- Linux branch simulated: scratch probe (monkeypatched `sys.platform`) 3 passed: listed ids skip with the reason, others run, win32 skips nothing, a stale id is a usage error, a node-id selection is not.
- `ruff check` (8 changed .py files): `All checks passed!`; `ruff format --check`: `8 files already formatted`. mypy win32 and `--platform linux` on `s8_helpers.py`, `fit/probe.py`: `Success: no issues found in 2 source files`. Pre-existing mypy error not in the delta: `tests/fit/test_probe_confirm_pins.py:118` `body_sha256` not explicitly exported.
- Mutants (scratch copies): hook `in listed` -> `not in` killed; platform condition inverted killed; stale check inverted killed; identity copy passes. `newline="\n"` removal: the pre-fix bytes are that mutant (dumped CRLF, old hash), so the new pin kills it.

## not_run

- Linux execution (no Linux host): groups A, E, F, H are shown by the log and simulated; the Windows CI alias-link step (B) and the path margin (G) are not reproducible here. Whether other base-folder checks pass on the toolcache once the link is gone is unproven until CI runs.
- Group A: the 34 non-containment Linux ids are skipped by their nt error signature, not traced to code one by one.

## Noticed, not done

- `fit/probe.py:423` stores the report path with OS separators in the calibrator (the test normalises it).
- POSIX coverage of the agy file-editing turn would need a POSIX containment proof; production refuses the role there.

## Fix round 1 (review FAIL, 3 blocking + 1 P3 + class audit)

- F1 (P1) `test_agy_build2.py` `test_measure_pins_defaults_...`: off the list; outside a venv the test sets `sys.prefix` apart from `sys.base_prefix` (the only two values `default_interpreter`, `agy_pins.py:41-47`, reads with `_base_executable`).
- F2 (P2) `test_agy_guard.py::test_command_allowlist`: off the list; only the `TESTS/` case is gated on `os.name == "nt"` (case-insensitive file system).
- F3 (P2) `test_cli_worker_agy.py::test_binding_...`: off the list; platform paths, and the mixed-slash spelling only on win32 (`same_binding`, `agy_backend.py:3393`, `normpath`).
- Audit find: `test_agy_fix5.py::test_pid_state_...` x3 was a test assumption: `pid_state` has a `posix` branch seam (`agy_probe.py:278`) the test never passed, so off win32 the POSIX branch ignored the `Kernel32Double`. Off the list; the test passes `posix=False`.
- F4 (P3) conftest: a listed module that no longer exists is a usage error on every run, whatever the selection.
- Skip list: 68 -> 62.

### Per-entry audit of the 62 remaining ids (CI log of run 46198913774, ubuntu 3.12, traced by a scratch parser plus a read of each test site)

All 62 have one production cause, C1. Each is a builder (`agy-dev`) turn through `TB.Build`/`AW.World`, which launches the fake agy through the real `run_contained`. On POSIX that returns `unverified` (`agy_backend.py:4336`), the builder turn records `agy process containment unverified` (`cli_worker.py:2143-2145`), and production refuses builder roles off win32 (`agy_backend.py:1371`, `CONTAINED_PLATFORMS`). The turn ends before the step the test checks. The failure seen per id:
- The message itself (34): bootstrap `test_a_bootstrap_turn_...`; build `test_denial_...`, `test_missing_canary_...`, `test_startup_check_failure_...`, `test_test_run_wall_timeout_...`, `test_tests_run_through_root_...`; build2 `test_launcher_variables_...`, `test_limiter_argv_...`, `test_limiter_cwd_...`, `test_limiter_path_...`, `test_relative_home_...`, `test_startup_check_and_codex_...`; build5 `test_a_command_turn_holds_...`; deny `[False]`; fix1 `test_agy_turn_and_startup_...`, `test_test_argv_...`, `test_test_runner_codex_version_...`, `test_test_scratch_is_emptied_...`; fix3 both; fix4 `test_interpreter_changed_after_...`, `..._between_steps_...`, `..._launcher_target_...`, `test_steps_launch_the_admitted_prefix`, `test_test_cycle_refuses_a_prefix_...`; fix5 `test_pyvenv_cfg_...`, `test_steps_launch_exactly_...`; live1 `test_a_failed_sandboxed_cleanup_...`, `test_a_normal_allowed_turn_...`, `test_a_write_into_a_placeholder_...`, `test_the_cleanup_is_refused_...`, `test_the_cycle_ends_...`, `test_the_sandbox_deny_placeholders_...`; matrix both; matrixb (expects `survivors_killed`, gets `unverified`); review11 `test_a_passing_auto_fix_chain_...` and `[False]`.
- A downstream symptom of the aborted turn (28):
  - No test cycle ran: `b.runs` is empty, so `IndexError` (build `test_test_profile_denies_...`, `test_test_profile_has_no_grant_...`) or a count mismatch (fix5 `test_codex_binding_changed_...` `0 == 1`, build2 `test_scratch_tmp_relinked_...`, fix4 `launch_options` x3).
  - No `001.tests.json` or `002.prompt.md` was written, so `FileNotFoundError` (build `feedback_bytes` x2, build2 `test_test_step_drain_failure_...`, live1 `probe_drain_failure` `[refusal]`/`[timeout]`).
  - A double is never reached, so DID NOT RAISE (live1 `[interrupt_in_remove_check_dir]`, live1 `test_an_unnoted_interrupt_...`, review2 x2, fix2 `test_test_scratch_is_cleaned_after_an_exception`).
  - A second gate or turn never happens (fix2 `test_every_turn_repeats_...` `1 == 2`).
  - The status is `error` instead of `failed-tests` (fix1 `test_failed_test_set_...`).
  - The probe or cleanup ran nowhere (build `test_probe_writes_only_fresh_pm_dir_...`, review11 `[True]`, live1 `test_an_unverified_cleanup_launch_...`).
  - The probe raised `startup probe containment unverified` (`agy_backend.py:4398`; live1 `[probe]`).
  - `start` printed `turn 1 ... ERROR agy process containment unverified` (bootstrap `test_start_writes_the_mode_...`; checked in its captured stdout).

### CRLF class audit (`src/` outside `fit/`)

Text-mode writers: `embedding_eval/__main__.py:81,84` (`a4_result.json`, `a4_numbers.md`), `embedding_eval/snapshot.py:77` (`arm.json`), `review/run.py:579,593` (scratch marker, prompt file), `storage/scratch.py:376` (lease), `fit/vlm_confirm.py:572,588` (markers). None is hashed or pinned: they are read back by `json.loads` or by an agent, and the markers and leases are one-line JSON. No change. Noticed, not done: the a4 reports are OS-dependent bytes (unhashed).

### Round 1 tests (limiter, `-n 2`, basetemp `.tmp/cifix/`)

- The 17 agy files: 646 passed, 4 skipped (Windows). Probe of the module-existence check: 2 passed.
- Simulated (`.tmp/cifix/sim_plugin.py`): `SIM=novenv` measure_pins 1 passed; `SIM=posix` (`sys.platform`, `os.name`, `os.path`) binding 1 passed, pid_state 6 passed. Not simulable: `test_command_allowlist`, because swapping in `posixpath` makes the Windows-absolute workspace non-absolute (`agy_guard.py:434`, `policy workspace is not absolute`). On real Linux CI its first three allowed cases passed; the denied cases after the loop never ran on Linux (`not_run`).
- `ruff check`: `All checks passed!`; `ruff format --check`: `5 files already formatted`. Ad hoc mypy (win32 and linux, `--ignore-missing-imports --follow-imports=silent`): 6 and 10 errors, none on a changed line, all older (for example `test_agy_build2.py:764` `sys._base_executable`).
- Mutants (scratch conftest copies): `if gone:` -> `if not gone:` killed; existence test -> `if False` killed; identity copy passes.

## Turn 3 (user-reported console window)

- Defect (test-only): `test_agy_build.py` `GRANDCHILD` started `sys.executable` with `DETACHED_PROCESS`. On Windows the venv `python.exe` is a launcher whose base-interpreter child inherits no console and allocates one, so Windows Terminal showed a window (`error 0x800700e8` when the test killed it mid-launch).
- Fix: the detached spawn starts `getattr(sys, "_base_executable", sys.executable)` directly; the `DETACHED_PROCESS` flag is kept, so the test still proves a detached grandchild is killed. The same class, fixed the same way: `test_agy_build5.py` `INNER` (`DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP`) and `test_agy_review1.py` `SPAWN`. `test_no_window.py:802` already used the base interpreter. Grep of `tests/` found no detached or new-console spawn.
- Checks: the 3 files through the limiter, `-n 2`: 71 passed. `ruff check`: `All checks passed!`; `ruff format --check`: `3 files already formatted`. Whether a window still appears is not observable from this session (`not_run`; the user's screen is the check).

## Handoff

- **Current status:** all groups fixed or skipped with a measured list; local checks green; CI not run.
- **What was already done:** root causes A-I with breaking commits; edits listed in the report.
- **What the next agent must do:** PM: merge, run CI; on red, read the new log for groups B and G first.
- **What must not be repeated:** the log triage above; the local runs of the listed files.

## Run 46204967046 (T-CIFIX-1129B; R-040, decisions 75-77, 610, 613; tests only, no runtime edit)

**Step 0.** Unknowns: none blocking. Plan: (A) find where the prefix is refused and what differs in CI; (B) find the CPython release from the primary source; fix both in tests; run the failing sets. Finish line: A set + `test_no_window.py` and `test_scratch_dirs.py` green; one A test red without the fix. Configuration impact: none (no runtime value, no source edit; test-only).

**Root cause A (the PM lead is refuted by source).** `codex_backend.py:833` (`check_prefix`) refuses any prefix except a one-element list. The fixture admits its fake through `test_cli_worker_codex.py` `seam_check_prefix`, which compared the list to `FAKE_PREFIX = [sys.executable, "-B", fake]` by exact equality. The agy test-runner admission, `agy_backend.py:3628-3630` (`resolve_test_runner`), rewrites `command[0]` to `Path(...).resolve()` before `startup_check` calls `check_prefix` (`codex_backend.py:1244`). So the seam passes only when `sys.executable` is already spelled as its resolved path. `0754d461` changed no Codex fixture: `FAKE_PREFIX` still uses `sys.executable`, and the base interpreter appears only in detached grandchildren (`GRANDCHILD`, `INNER`, `SPAWN`), which never reach the admission. On CI the interpreter is spelled differently from its resolved form (run log: resolved `C:\hostedtoolcache\windows\Python\3.11.9\x64\python.exe`; the exact `sys.executable` spelling is not in the log: assumption); a local lower-cased interpreter path reproduces the same mismatch (below).
**Change A.** `seam_check_prefix` now admits the fake when the list has the same length and flags and `command[0]` is the same file (`normcase(realpath)`) as `FAKE_PREFIX[0]`; every other prefix still reaches the real validator. The admitted interpreter stays the project's own `sys.executable`; the source admission is unchanged. Which spawn needs which interpreter: fake Codex/agy children run attached, inheriting the console of the test process, so they use `sys.executable` (project interpreter, required by the admission); only detached spawns (`DETACHED_PROCESS`) need `_base_executable`, and those stay as they are.

**Checks A (limiter; waited about 1 h for the single slot, held by another session).** Before (original fixture in a scratch copy, interpreter spelled lower-case): `test_a_bootstrap_turn_runs_and_logs_every_gate_call` failed with the CI text `test cycle refused: refused command prefix [...python.exe, '-B', '...fake_codex.py']: exactly one executable path is allowed` (a teardown error on a missing scratch-copy file is an artifact of the copy). After, same lower-cased spelling: 1 passed. After, whole set `test_agy_*.py`, `test_cli_worker_codex.py`, `test_cli_worker_agy.py`, `test_no_window.py`, `-n 2`: 1456 passed, 7 skipped, 0 failed. Local default spelling never failed, which is why it was green before: the venv path equals its resolved path here. `ruff check`: `All checks passed!`; `ruff format --check`: `2 files already formatted`.
**Checks B.** `tests/test_scratch_dirs.py`: 16 passed, 1 skipped (the POSIX umask test). On this Python 3.12.10 the guarded test runs; the skip branch (3.11.9) is not exercised here: `not_run`, derived from the version rule only.

**Root cause B.** `tests/test_scratch_dirs.py:158` asserted owner-only `mkdtemp` on every Windows Python. CPython restricts it from 3.11.10 and 3.12.4 (N223); CI Python 3.11.9 inherits. **Change B.** `MKDTEMP_OWNER_ONLY` version rule plus a `skipif` with the reason on the one test; `test_windows_directory_inherits_its_parent_access_rules` tests the helper on every version.

## Review of fix 2 (Codex `codex-review`; recorded by the PM because the review hook blocked the reviewer's own edit)

- Verdict PASS, no P0-P2. A: the seam still requires the fake's exact flags and script. P3 Limit (decision 613, not fixed, test-only seam): on a case-sensitive Windows directory `normcase(realpath())` could equate two files that differ only in letter case (`os.path.samefile` would not). B: the 3.11.10 / 3.12.4 cutoff matches N223 and the installed 3.12 docs; the inheritance test stays on for every version.
- Checks: the reviewer's scoped `git diff --check` passed; its pytest run was `not_run` (hook). The implementer's runs on these bytes stand: agy, codex and no-window set 1456 passed, 7 skipped; `tests/test_scratch_dirs.py` 16 passed, 1 skipped. Real CI pending.
