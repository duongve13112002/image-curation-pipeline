# T-AGYACCEPT: accept named, user-approved adoption probe failures for one exact agy binary

## Brief header

- **Goal:** `agy_probe.py adopt` accepts a probe failure only when a validated profile entry (decision id required)
  names its exact binary sha256, version, probe and exit code; agy 1.5.25 can then be adopted with labelled residuals
  (decision 732); every other failure still refuses. Also: `hooks/agy_guard.py` denies on an import-time error.
- **Done check:** new and changed tests in `tools/agent-workflow/tests` plus every test importing a changed module
  pass through `test_slot.py`; ruff and mypy on changed files; 3-10 targeted mutants (at least one per refusal rule).
- **Scope:** `tools/agent-workflow/` agy adoption, `hooks/agy_guard.py` (import-time fail-closed only), their tests,
  agy lines of `tools/agent-workflow/README.md` and `.agents/ORCHESTRATION.md`.
- **Out of scope:** guard rules, hook contract, other workers, live agy runs (the PM runs adoption and the full matrix).
- **Output:** Step 0 report under 10 lines; final report about 10 lines.
- **Step budget:** about 70 tool calls. **Run limit:** CPU only; no network, paid calls, GPU, live agy. **Trivial:** no.
- **R-IDs:** R-040; decisions 687, 703, 727, 731, 732.

## Step 0

### 1. Unknowns and failure modes

- `adopt` (`agy_probe.py:1796-1949`) collects problems as strings; accepting one by string matching would be
  fragile and could swallow a new failure kind. Plan: keep the probe results structured (probe name, exit code,
  summary) and filter only `(probe, exit)` pairs; every other problem (capture exit or contract difference, probe
  exception, binary/version change) stays an unconditional refusal.
- `hookfail_exit` (`agy_probe.py:901-908`) returns 3 when the canary leaked **before** looking at `unverified`, so an
  accepted exit 3 could hide exit 6 (hook teardown unverified). The summary's `hook_state_unknown` must also be
  empty, and its `kind` and `accept_version` must match, for an acceptance.
- `AGY_KEYS` is an exact set: a new key makes every existing profile without it refused, including the PM's local
  configs (for example `.tmp/T-AGYMATRIX-run/host/cfg-grant-live.json`) and hand-written test fixtures. The PM must add
  the key to local configs after merge (reported, not done by me: PM files).
- `agy_backend.py`, `hooks/agy_guard.py` are matrix-bound (`MATRIX_FILES`, decision 703): any edit needs the full live
  matrix, which decision 732 already orders before agy takes a task. The edit also changes `tools_digest`, so the
  stored refusal of 1.5.25 (`.tmp/pm-state/agy-adoption.refused.json`) no longer matches and a start probes again.
- Guard import-time errors: module code (`agy_guard.py:35-1642`: stdlib imports, constants, `re.compile`s, defs) runs
  before `main`'s `try`. Possible without a contract change: right after `import sys`, only when `__name__ ==
  "__main__"`, install a `sys.excepthook` that writes the fail-closed reply (`pre`: deny JSON; `post`: `{}`, mode from
  `sys.argv[1]`, default `pre` as in `main`), flushes, and `os._exit(0)`; if the write fails it exits non-zero (an
  empty exit-0 reply would let the call run). `main` restores `sys.__excepthook__` first, so its own handling is
  unchanged. Same argv, stdin, stdout and exit code. Not covered (stated residual): a `SyntaxError` (compile time,
  before any code runs), interpreter start failure, a crash, slow start, a stdout failure.

### 2. Questions (ranked, with proposed answers; PM decision pending if no answer)

1. Revocation: should a turn (`adopted_config`) refuse an adoption entry carrying accepted residuals when the profile
   the worker loads no longer lists a matching `agy.accepted_adoption_failures` entry? **Proposed: yes** (removing the
   entry revokes acceptance without editing the PM record); the PM then puts the 1.5.25 entries in the profile the
   workers load, not only the adopt config.
2. Accepted exit code: allow only `3` (`EXIT_FAIL_OPEN`, the measured residual)? **Proposed: yes**, validator refuses
   any other code (exit 4/5/6 mean a difference, nothing proven, or unverified teardown: never acceptable). The entry
   still states the code explicitly.
3. Probe names: only `hookfail-<kind>` for `kind` in `ADOPT_HOOKFAIL_KINDS`; `capture` never acceptable?
   **Proposed: yes.**
4. Where residuals show: the adoption entry gets optional `accepted_residuals` `[{probe, exit, decision}]` (in the
   digest), `adopted_config` prints them to stderr and carries them in `cfg`, and the `agy_matrix.py` run manifest
   records the residuals of the adoption entry for the measured binary. The matrix *record* shape is left unchanged
   (`check_matrix_record` checks it). **Proposed: yes.**
5. The guard excepthook bootstrap (above) is acceptable as the import-time fix? **Proposed: yes.**

### 3. Plan

Exists: `adopt`, adoption record (`validate_adoption_entry`, `load_adoption`, `write_adoption`, `adopted_config`),
the `{path, decision}` precedent `validate_command_read_accepted_paths`, the `Adopt` test world in
`tests/test_agy_ver8.py`. Missing: the key, the matching rule, the record field, the guard bootstrap.

1. `agy_backend.py`: key `accepted_adoption_failures` in `AGY_KEYS`; `validate_accepted_adoption_failures` (list;
   each entry exactly `{agy_sha256, version, probe, exit, decision}`; sha 64 lowercase hex; version `VERSION`;
   probe `hookfail-<ADOPT_HOOKFAIL_KINDS>`; `exit` int == 3; `decision` int >= 1; no duplicate `(sha, probe)`);
   optional entry key `accepted_residuals` validated; `adopted_config` re-checks and exposes them (Q1, Q4).
   `agy_profiles.json`: `"accepted_adoption_failures": []`.
2. `agy_probe.py adopt`: structured probe results; a hookfail problem is accepted only on an exact entry match plus a
   clean summary (kind, accept_version, `hook_state_unknown` empty); accepted residuals go into the entry; the final
   message lists them. Binary/version check after probes unchanged and unacceptable.
3. `hooks/agy_guard.py`: excepthook bootstrap (`__main__` only), restored at `main` start.
4. `agy_matrix.py`: manifest field `accepted_residuals` from the adoption entry of the measured binary.
5. Tests, docs (README and ORCHESTRATION agy lines: mechanism, each entry needs a user decision), mutants, ruff,
   mypy, task-file audit and handoff.

Finish checks: tests below green through `test_slot.py`; ruff/mypy clean on changed files; mutants M1-M8 killed.

### 4. Pre-mortem (high risk: containment)

| # | How an unapproved binary or failure gets through | Block | Test that proves it |
|---|---|---|---|
| P1 | Digest prefix match (`c6b97f2ed174` as the entry sha) | full 64-hex validation; equality compare | `test_a_prefix_digest_entry_is_refused`; `test_an_entry_for_another_binary_does_not_accept` |
| P2 | Version-only match (same version, other build) | match needs version AND sha | `test_same_version_other_binary_is_refused` |
| P3 | Wildcard or wrong probe name (`hookfail-*`, `capture`, `hookfail-missing`) | probe must be `hookfail-<ADOPT_HOOKFAIL_KINDS>` | `test_a_malformed_acceptance_entry_is_refused` (parametrized) |
| P4 | Other exit code accepted (5 nothing proven, 6 unverified, 4) | `exit` must be 3 at load; exact equality at match | `test_an_accepted_probe_with_another_exit_is_refused`; malformed-entry case `exit: 6` |
| P5 | Exit 3 masks unverified hook teardown (leak checked first) | summary `hook_state_unknown` empty, `kind`/`accept_version` match | `test_exit3_with_unknown_hook_state_is_refused` |
| P6 | Stale entry after binary change (during probes, or after adoption) | post-probe binary/version check never acceptable; `adopted_config` sha check | `test_a_binary_change_during_probes_is_refused_despite_an_entry`; existing `test_adopted_config_carries_the_row_only_for_the_adopted_binary` |
| P7 | Accepted entry hides a new failure kind (capture difference, probe exception or timeout) | only `(probe, exit)` pairs are filterable; capture and exceptions never | `test_capture_difference_is_refused_despite_entries`; `test_a_probe_exception_is_refused_despite_entries` |
| P8 | Revoked entry still honoured by turns | `adopted_config` re-checks the loaded profile (Q1) | `test_a_revoked_acceptance_refuses_the_turn` |
| P9 | Entry without a decision, or decision 0 | `decision` int >= 1 required | malformed-entry cases |
| P10 | Guard bootstrap changes import behaviour or the reply | installed only as `__main__`, restored in `main` | `test_import_leaves_excepthook_unchanged`; subprocess on a test copy with an injected module-level error: `pre` -> deny exit 0, `post` -> `{}` exit 0 |

Mutants (scratch copies): M1 prefix/`startswith` sha match; M2 drop version check; M3 drop exit equality; M4 drop
`hook_state_unknown` check; M5 accept capture problems; M6 drop binary-change problem from refusal; M7 skip revocation
re-check; M8 guard bootstrap writes allow / skips `os._exit(0)`.

### Research required before code (answered for Step 0; table filled at handoff)

`agy_probe.py` `adopt`, `hookfail`, `hookfail_exit`; `agy_backend.py` `load_agy_config`, `load_adoption`,
`write_adoption`, `adopted_config`, `adoption_covers`, `ADOPT_HOOKFAIL_KINDS`, `MATRIX_FILES`; `agy_profiles.json`;
`hooks/agy_guard.py` `main`, `Deadline`, module level; `cli_worker.py` `run_adoption`, `probe_adoption`,
`agy_version_gate`; `agy_matrix.py` manifest; `tasks/active/T-AGYFAST.md`; evidence `T-AGYMATRIX-1206.md` step 5.
External API: Python 3.12 `sys.excepthook` (called for an uncaught exception at module level of `__main__`, not for
`SystemExit`; process exits 1 after it returns unless the hook exits itself): to verify against the docs before code.

### Configuration impact

- New tooling profile key `agy.accepted_adoption_failures` (list, required, no default; example `[]` in
  `agy_profiles.json`); entry fields `agy_sha256`, `version`, `probe`, `exit`, `decision`. No pipeline profile key.
- Adoption record entry: optional `accepted_residuals` (artifact shape, in `record_sha256`).
- Retained literals: accepted exit `3` (`EXIT_FAIL_OPEN`, safety-bound), probe names (protocol-bound,
  `ADOPT_HOOKFAIL_KINDS`), guard fail-closed reply (protocol-bound, same as `failed`).

## Steps

Approved by the user's command `BẮT ĐẦU IMPLEMENTATION T-AGYACCEPT` (decision 733); Q1-Q5 answered yes (PM).

1. Backend: key `accepted_adoption_failures` (`AGY_KEYS`), `validate_accepted_adoption_failures`, `accepted_failure`,
   record field `accepted_residuals`, `adopted_config` revocation check, stderr notice and `cfg["accepted_residuals"]`.
2. `adopt`: hookfail failures kept as `(probe, exit, summary)`; accepted only on an exact entry plus a clean summary;
   residuals written into the entry and printed. Profile example `[]`.
3. Guard: `sys.excepthook` bootstrap before the other imports (`__main__` only), removed at `main` start.
4. Matrix: `adoption_residuals` and the `residuals` seam; `run.json` gets `accepted_residuals`.
5. Tests `tests/test_agy_accept.py` (62 cases); `test_agy_fix_smoke.Matrix` gets the residuals double.
6. Broad run found 2 failures caused by this change (an existing test matched the old refusal wording; the no-window
   lint flags `import os as _os`); both fixed, the affected files rerun green. Docs: README and ORCHESTRATION.

## Completion report

- **Work completed:** goals 1-4 of the brief.
- **Result and evidence:** see Checks; no live agy run (the PM runs the adoption and the full matrix).
- **Important changes and reasons:** acceptance is a `(version, full digest, probe, exit)` equality plus a clean probe
  summary, so exit 3 cannot hide exit 6; capture problems, probe errors and binary or version changes keep their
  unconditional refusal. Revocation: removing the profile entry refuses the next turn (Q1).
- **Problems, risks and remaining work:**
  - PM after merge: add `"accepted_adoption_failures"` to every local agy config (a config without it is refused),
    with the 1.5.25 entries (`agy_sha256` = the full digest beginning `c6b97f2ed174`, version `1.5.25`, probes
    `hookfail-exit` and `hookfail-timeout`, exit 3, decision 732) in the profile used by both the adoption and the
    workers. The changed tool bytes move `tools_digest`, so the stored 1.5.25 refusal no longer applies and the next
    start probes again.
  - `agy_backend.py` and `hooks/agy_guard.py` are matrix-bound: the full live matrix is required (decision 703/732).
  - Guard residual (not covered by the excepthook): a syntax error (compile time), interpreter start failure, a crash,
    a slow start, unwritable stdout (exits non-zero, as before).
  - The hookfail-timeout probe leaves the timed-out hook process alive after its wait (T-AGYMATRIX-1206 step 5,
    PID stopped by the PM); existing probe behaviour, out of scope.

### Checks

- New test file plus affected files: `test_slot.py -- python -m pytest -p no:cacheprovider -q -n 2` over
  `test_agy_*.py`, `test_cli_worker_agy*.py`, `test_no_window.py`, `test_cli_worker_live.py`,
  `test_cli_worker_identity.py`, `test_pm_invariants.py`: 2 failed, 2002 passed, 7 skipped (590 s; both failures
  fixed); rerun on the final bytes of `test_agy_accept.py`, `test_agy_fast.py`, `test_no_window.py`,
  `test_agy_ver8.py`, `test_agy_guard.py`, `test_agy_fix_smoke.py`: 363 passed, 1 skipped (113 s). The other files
  of the broad run ran on bytes that differ from the final ones only by the two fixes and one `assert`.
- `ruff check`: "All checks passed!"; `ruff format --check`: "6 files already formatted".
- `mypy` (5 changed source files): "Found 9 errors in 1 file", all pre-existing in `agy_backend.py` (HEAD: 12 errors
  in the same file; the added `assert entry is not None` clears 3; none on a changed line).
- Mutants: see Mutants.
- `not_run`: live agy (brief), the configs sweep, digest-pin suites, `test_config_key_effect`,
  `test_evidence_hash_scopes`, `test_json_depth` (not applicable: tooling, no pipeline profile keys).

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| How does `adopt` decide? | `tools/agent-workflow/agy_probe.py` `adopt` (HEAD ab1f774d) | raw | every probe problem is a string in `problems`; any refuses | source-verified |
| Can exit 3 hide another state? | `agy_probe.py` `hookfail_exit`, `hookfail` summary | raw | leak (3) is returned before unverified (6); summary has `kind`, `accept_version`, `hook_state_unknown` | source-verified |
| Record shape and custody | `agy_backend.py` `validate_adoption_entry`, `load_adoption`, `write_adoption`, `adopted_config` | raw | exact key set plus optional keys; digest over entries; sha check against pins | source-verified |
| Existing accepted-exception form | `validate_command_read_accepted_paths` (decision 679) | raw | `{path, decision}` with decision int >= 1 | source-verified |
| Measured 1.5.25 failures | `tasks/active/T-AGYMATRIX-1206.md` step 5 | raw | hookfail-exit and hookfail-timeout exit 3, capture equal to 1.5.24 | experiment (PM run) |
| Python 3.12 `sys.excepthook` on a module-level error of `__main__` | CPython 3.12.10 in `.venv`, `test_a_module_level_error_answers_fail_closed`, `..._with_no_stdout_exits_non_zero` | experiment | hook runs, writes the reply, `os._exit(0)` gives exit 0; failing stdout gives a non-zero exit and no output | experiment |
| Matrix run file | `agy_matrix.py` `Run.live`, `write_manifest` | raw | `run.json` written at start; record format checked elsewhere (`check_matrix_record`), left unchanged | source-verified |

### Mutants

`.tmp/T-AGYACCEPT/mutants.py` (scratch copy of `tools/agent-workflow` per mutant, about 3 MB; `tests/test_agy_accept.py`
through `test_slot.py`); baseline on the copy rc 0; all 11 killed (`.tmp/T-AGYACCEPT/mutants.log`, `mutants-m9.log`):
M1 drop sha match (P1/P6), M1b sha prefix accepted at load (P1), M2 drop version match (P2), M3 drop exit match (P4),
M4 drop hook-state check (P5), M5 wildcard probe name (P3), M6 binary change accepted (P6), M7 no revocation (P8),
M8 bootstrap answers allow (P10), M9 bootstrap exits non-zero (P10; first run not applied, pattern made unique),
M10 other exit accepted at load (P4). P7 (capture or probe error hidden) is held by unchanged code paths; its four
cases are tested, not mutated. P9 (decision required) is tested by the malformed-entry cases.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Accepted adoption probe failures | `agy.accepted_adoption_failures` | `validate_accepted_adoption_failures`: list; exact keys; 64-hex sha; version; probe in `ADOPT_ACCEPTABLE_PROBES`; exit == 3; decision int >= 1; no duplicate (sha, probe); required (exact `AGY_KEYS`) | `agy_profiles.json` `[]` | override `test_a_non_default_list_loads`, behaviour `test_matching_entries_adopt_with_labelled_residuals`; refusal `test_a_missing_key_is_refused`, `test_a_malformed_acceptance_entry_is_refused` (19 cases) | configurable |
| Acceptable probe names | `ADOPT_ACCEPTABLE_PROBES` from `ADOPT_HOOKFAIL_KINDS` | validator | n/a | malformed cases `capture`, `hookfail-*`, `hookfail-missing`, `hookfail` | protocol-bound |
| Acceptable exit | `ACCEPTABLE_ADOPT_EXIT = 3` (`EXIT_FAIL_OPEN`) | validator and exact match | n/a | `test_an_accepted_probe_with_another_exit_is_refused` (5, 6, 4, 1); malformed cases 6, 5, "3", True | safety-bound |
| Recorded residuals | adoption record entry `accepted_residuals` | `validate_adoption_entry`: non-empty list of exact `{probe, exit, decision}`, no duplicate probe, in `record_sha256` | written by `adopt` | `test_a_malformed_recorded_residual_is_refused_even_with_a_matching_digest` (7); revocation `test_a_revoked_acceptance_refuses_the_turn` (3) | artifact-bound |
| Matrix run-file field | `run.json` `accepted_residuals` | read through `load_adoption` custody | n/a | `test_the_matrix_run_file_names_the_residuals`, `test_the_matrix_reads_the_residuals_of_the_measured_binary_only` | artifact-bound |
| Guard import-time reply | `_import_failed` (same reply as `failed`) | `__main__` only; removed in `main` | n/a | `test_a_module_level_error_answers_fail_closed` (pre, post, bogus), `test_a_module_level_error_with_no_stdout_exits_non_zero`, `test_importing_the_guard_leaves_the_excepthook_alone`, `test_main_removes_the_import_time_hook` | protocol-bound |

## Handoff

- **Current status:** implemented and tested in the worktree; not committed; no live agy run.
- **What was already done:** key, validation, exact-match acceptance in `adopt`, recorded residuals, turn revocation
  and notice, matrix run-file field, guard import-time bootstrap, tests, docs, mutants.
- **What the next agent must do:** review (two reviewers, containment); PM: merge, add the key to every local agy
  config with the 1.5.25 entries (decision 732), run the adoption, then the full live matrix.
- **What must not be repeated:** the broad agy test run (2004 tests, 590 s) on these bytes apart from the two fixes;
  entries keyed by digest prefix or version only.

## Review claude-reviewer-agyaccept

Step 0 (approved, read-only): diff-only security review of the uncommitted change; probes in `.tmp/T-AGYACCEPT-rv/`.

**Verdict: PASS** (no P0-P2).

- Checked and held: the match is exact equality on version, the full 64-hex sha (validated at load, lowercase), the
  probe and the exit (`agy_backend.py` `accepted_failure`); only `failed_probes` (hookfail, non-zero exit) can be
  accepted. Capture exit or differences, probe exceptions (`break`) and a binary or version change stay in
  `problems` (`agy_probe.py:1888-1930`). Exit 3 with unknown hook state, a missing summary (`read_summary` -> `{}`)
  or a wrong kind or version is refused by `clean`. Malformed or absent key refused (exact `AGY_KEYS`). Revocation:
  `adopted_config` refuses, and `agy_version_gate`'s retry goes through `run_adoption` ("already adopted") and
  refuses again. A STOP written during an accepted probe blocks the next probe (`live_gate` `check_stop`) and every
  turn (`cli_worker.py:3306`). The guard bootstrap answers like `failed`. The real hook command runs it as `__main__`
  (`hooks_document`), and `main` removes it first.
- Pre-mortem P1-P10: each row has a test; P7 is held by unchanged code and tested.
- P3 (no fix needed): `adopt` prints "already adopted" and exits 0 for a binary whose acceptance was revoked
  (`agy_probe.py:1848` checks the record only). The turn still refuses. Possible fix: run the same revocation check
  there.
- P3: `adopted_config` returns early when `version == tested_version` (`agy_backend.py:3072`), so if 1.5.25 ever became
  `tested_version`, the residual and revocation check would no longer run. Raising `tested_version` already needs the
  PM and a matrix record. Note it in the decision 732 follow-up.
- Tests: `test_slot.py -- python -m pytest -p no:cacheprovider -q -n 2 --basetemp .tmp/T-AGYACCEPT-rv/bt
  test_agy_accept.py test_agy_fix_smoke.py`: 128 passed (43.8 s). Probe `probe_guard.py`, using the real hook flags
  `-B -I -S`: a module-level `KeyError` after every def, and a `KeyboardInterrupt` at import. Result: pre gives deny
  with rc 0 and post gives `{}` with rc 0, in both cases. Read-only probe: the STOP path. `not_run`: live agy, mypy and
  ruff (the builder ran them).

## Review security-reviewer-1

Step 0 (read-only): no blocking unknowns; plan: read the diff and the adopt/config/guard paths, check each pre-mortem row against the code, run the two test files; finish line: verdict plus findings.

**Verdict: PASS** (no P0-P2). `test_agy_accept.py` + `test_agy_fix_smoke.py` through `test_slot.py`: 128 passed. Own probes: 0 (code reading only).

Verified:
- Match is `version == and agy_sha256 == and probe == and exit ==` (`agy_backend.py` `accepted_failure`). The digest passes `SHA256_HEX.fullmatch` (64 lowercase hex: no prefix, no case folding). Probe is limited to `hookfail-exit|timeout`; `type(exit) is int and == 3`; `type(decision) is int >= 1` (bool refused); exact key set; duplicates refused. The key is mandatory (`set(agy) != AGY_KEYS` refuses a missing one).
- `adopt` (`agy_probe.py` ~1905-1927): only `failed_probes` of the two hookfail probes can pass. Capture problems, probe exceptions (loop `break` + problem) and the post-probe binary/version re-check stay in `problems` whatever the entries say. Exits 4/5/6 never match (exit must equal 3); exit 3 with `hook_state_unknown != []`, a wrong kind or a wrong `accept_version` is refused; a missing summary reads as `{}` and is refused.
- Turns: `adopted_config` (`agy_backend.py` ~3087) re-checks every recorded residual against the loaded profile (binary, version, probe, exit, decision) and refuses when it is gone. Both turn paths (`cli_worker.py` 2096, 3259/3262) use it; `run_adoption`'s "already adopted" return cannot bypass it because the gate calls `adopted_config` again. Recorded residuals are validated on load and covered by `record_sha256`.
- Guard (`agy_guard.py` top, `main`): hook installed only under `__name__ == "__main__"` and restored at the start of `main`, so no real deny or deadline path is touched; reply equals `failed()` (pre deny, post `{}`), exit 0; an unwritable stdout falls to the default hook (non-zero); SystemExit is not routed through it.
- Pre-mortem rows P1-P10 each have a test that removing its rule fails (two names in the table differ from the file: P5 = `test_an_unclean_summary_is_refused_despite_an_entry`; P10 = `test_main_removes_the_import_time_hook` and `test_a_module_level_error_answers_fail_closed`).

Findings (none blocks):
- **P3** `agy_probe.py:1914-1918` (clean check): exit 3 is accepted even if the summary shows the broken hook never ran (`hook_pids == []`, e.g. hooks.json not loaded) or a timed-out hook was still alive (`hook_alive_after_wait != []`). Reproduce: hookfail summary with `hook_pids: []`, exit 3 and a matching entry is adopted. Observed: adopted; expected: refused (decision 732 accepts "hook exits 1 / times out", not "hook not executed"). Fix: add `found.get("hook_pids")` non-empty to `clean`. Accepted limit: the entry is bound to the one binary the user measured with the hook running.
- **P3** `agy_probe.py:1812` / `cli_worker.py:3098`: after a profile entry is removed, `adopt` still prints "already adopted" (exit 0) while every turn refuses (correct, only the adopt message misleads).
- **P3** a stop-marker hit in a hookfail probe does not change its exit, so exit 3 plus a stop hit is adoptable; the stop file then blocks later turns, so impact is nil.

Limits: no live agy turn (none allowed); guard subprocess behaviour read and covered by the test file, not re-run separately.
