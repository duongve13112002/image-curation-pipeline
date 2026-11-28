# T-AGYBUILD2: merge preparation (agy-dev grant ships disabled)

R-IDs: R-034, R-040; decisions 557, 559, 560. Step 0: not applicable (decision 560 fallback; scope fixed by the PM from reviews 3).

## Merge preparation

### Configuration impact (delta)

| Value | Where | Class | Change |
|---|---|---|---|
| `agy-dev` `run_command` (prefixes, flags, test_roots) | `agy_profiles.json` | configurable | now `[]`, `[]`, `[]` (grant built, disabled, decision 560) |
| `agy-retest` `run_command` | `agy_profiles.json` | configurable | unchanged (contained prefix). Evidence: `turn_gate` (`agy_backend.py:976-999`) sends every role with a prefix, read-only too, through `check_matrix_record`, whose `required_cases` adds `CONTAINMENT_CASES` for any non-empty prefix. **A retest turn is refused without a matrix record, and none exists.** Left as built (fail-closed); no existing test breaks. The PM may empty its prefix if retest must run before the matrix. |
| test grant form `GRANT`, `NO_COMMAND` | `tests/test_agy_build.py` | test-only | one constant used by build4, build5, review1, review2 |
| drive-qualified word check | `agy_backend.validate_tools` | safety-bound | new: refused in a builder prefix; drive stripped before the limiter-name check |
| builder refusal word list | `agy_backend.BUILDER_PLACEHOLDERS` | artifact-bound | `@venv_python`, `@contain` only |

No `src/` profile, `configs/` or hash change.

### Open items that block enabling the grant (do not build now)

- **P3-1** same-step pair: a `run_command` and a `write_file`/`edit_file` in one model step can pass the hook-time check before the command's process exists (`agy_guard.py:551`). Fix: measure order in `G-write-during-command` (brief asks for both in one step), list the same-step pair as a named residual in README if agy parallelizes.
- **P3-2** blind hook: if the hook's immediate Job lacks the agy pin, `no_live_command` passes silently (never-deny). Fix: pin the agy path in the policy and deny a file tool when `job_images()` lacks it. Touches matrix-bound `agy_guard.py` and `agy_backend.py`; do it before the first matrix run.
- **agy-retest** (review 4 P3): its contained prefix needs a live-matrix record with `CONTAINMENT_CASES`; until one exists every retest turn is refused (fail-closed). Empty its prefix only if retest must run before the matrix.
- **P3-5** a command turn holds one test slot for the whole turn (up to 60 min for `agy-dev`, 30 for `agy-retest`); at `max` 1 every other worker's test command waits. Fix: document in the README; decide the slot policy before enabling.

### Review-3 P3 fixes done

- P3 (agy) drive-qualified words (`C:foo.py`, `C:test_slot.py`) refused in a builder prefix; drive stripped before the limiter-name check; builder refusal lists only `@venv_python` and `@contain`.
- P3-3 tests for the unqueryable Job member, the truncated list (`assigned != listed`, incl. `MAX_JOB_PIDS`), the failed query and the unreadable image (`test_the_job_query_fails_closed`, labelled kernel32 double).
- P3-4 note N219 (Learn page re-read: NULL handle = caller's Job, immediate Job when nested: documented; nested Jobs listed: experiment; buffer-too-small return and structure layout page: assumption).
