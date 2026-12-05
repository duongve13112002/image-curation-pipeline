# T-AIGCWAIT — supervised materializer (R-031, R-040; decisions 347, 523, 702)

## Brief header

- **Goal:** Bound materialization and terminate its owned writer tree before reporting timeout.
- **Done check:** byte-identical output, bounded teardown and lock exclusion, restart, config refusals and overrides, mutations, lint and both mypy platforms.
- **Scope:** materializer and config, example, tests, platform seam if needed, execution documentation, this task file.
- **Out of scope:** GPU, network, installs, unrelated changes; no commit.
- **Output:** under eight lines, details here. **Step budget:** about 70 calls. **Trivial:** no.

## Step 0

- **Unknowns and failure modes:** process creation and teardown must retain ownership across Windows and Linux; a killed lock owner must not leave live writers; output identity and old state hashes must stay stable.
- **Questions:** none; PM confirmed free RAM 18 GiB and commit 30 GiB at 03:44 for all pytest and mutation runs this turn.
- **Plan:** (1) inventory waits and reuse containment; (2) add validated budgets and owned child without altering publication; (3) verify timeout, exclusion, recovery, bytes and config, then static checks and mutants.

## Task brief

- **Task name:** T-AIGCWAIT. **Responsible role:** implementer. **Current status:** REVIEWING.
- **Expected output:** bounded materializer ownership and required tests. **Constraints:** CPU only; no secrets, Git writes or external activity.
- **Ignored evidence paths:** none; no external evidence used.

### Research required before code

Read materializer, config, driver and materializer tests, recorded design, process-tree helper and platform lifecycle rules; verify process APIs and failure paths.

### Configuration impact

The materializer's `MaterializeConfig` and `experiments/aigc_pilot.materialize.example.json` require two new independent finite positive values: materialization deadline and tree termination budget. They affect only lifecycle, not output identity or source fingerprint. Existing input/output paths, worker count and image/resource bounds remain configured as before; no model, provider, device or inference setting is changed. Example values require PM decision pending user review. Network fetch timeout is unrelated and must not be reused.

## Steps

- Research: reused `curation.review.process.run_child`, its Windows job/POSIX group and `N170` ownership evidence.
- Implementation: supervised the complete lock owner; excluded lifecycle budgets from the existing shard fingerprint.
- Verification: embedding-evaluation suite, fresh materialization byte equality, three targeted mutants and both mypy platforms passed; see evidence below.

## Completion report

- **Work completed:** materializer supervision, validated budgets, example config, tests and execution documentation. Example 3600 s deadline and 10 s termination budget are PM decisions pending user review.
- **Result and evidence:** CPU unit: `test_slot.py -- <venv python> -X faulthandler -m pytest -p no:cacheprovider -q -n 2 tests/embedding_eval --basetemp .tmp/T-AIGCWAIT/f`: 218 passed, 1 skipped in 22.54 s; after strengthening fresh-output equality, focused test 1 passed in 4.16 s. Earlier runs: 216 passed, 1 skipped, 1 failed on double import; focused retry exposed Windows diagnostic-file cleanup race; fixed and focused timeout regression passed. Three mutated validation checks each produced the expected failure. `ruff check`: `All checks passed!`; `ruff format --check`: `3 files already formatted`; mypy win32 then linux: each `Success: no issues found in 3 source files`.
- **Important changes and reasons:** existing supervisor reports `gone`; failure to confirm tree teardown is an error, never a successful timeout. A killed Windows process can briefly retain a diagnostic-file handle: cleanup failure warns without masking the actual timeout. New lifecycle fields do not alter shard identities.
- **Problems, risks and remaining work:** Linux live process behavior not_run (Windows host); POSIX process-group escape and abrupt parent death residuals remain as documented in N170. An OS-unreaped writer or unavailable process accounting produces an explicit teardown failure, not a timeout success. Independent review not_run. The changed example is a tool JSON, not a pipeline profile: profile config sweep, `test_config_key_effect`, and digest-pin suites do not apply. No pinned profile changed. Scratch cleanup command was rejected by the execution approval guard; `.tmp/T-AIGCWAIT` remains for the PM to remove.

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Ownership design | `tasks/active/T-P3-1205D.md:55` | raw | Child owns lock; parent bounds and reaps tree. | source-verified |
| Existing process helper | `src/curation/review/process.py`, `src/curation/review/winjob.py` | raw | Job/group containment and bounded teardown return `gone`; PID identity is protected. | source-verified |
| Platform process semantics | `docs/note/N170-process-tree-ownership-job-objects-and-process-groups.md` | raw | Windows job and POSIX group residuals and external documentation. | documented / source-verified |
| Lock behavior | `experiments/aesthetic/locking.py` | raw | Nonblocking OS lock, default zero wait, recovered after owner exits. | source-verified |
| Existing wait | `src/curation/embedding_eval/aigc_materialize.py` | raw | Executor map and context shutdown wait inside owned lock without deadline. | source-verified |

### Wait inventory

| Site | Verdict |
|---|---|
| `aigc_materialize.py` executor `map` iteration and executor context shutdown | unbounded-fixed: confined in supervised process, deadline and bounded tree teardown |
| `aigc_materialize.py` `total_lock` acquire | unbounded-fixed: same supervised process; blocked native I/O cannot keep caller waiting after teardown |
| `aigc_materialize.py` `owned_lock` acquire | safe: nonblocking attempt, default zero wait (`experiments/aesthetic/locking.py`) |
| `aigc_materialize.py` `run_child` wait and teardown | bounded by configured deadline and termination budget; failure to confirm stopped is reported |
| `aigc_fetch.py` `owned_lock` acquire | safe: same zero-wait lock |
| Other `aigc_*.py` explicit join/result/wait/queue-get/subprocess waits | none found by scoped source search; dictionary `.get` calls are not waits |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Materialization deadline | `MaterializeConfig.deadline_seconds` | required finite positive number | `experiments/aigc_pilot.materialize.example.json`: 3600, PM decision pending user review | `test_nondefault_budgets_reach_supervisor_and_unconfirmed_teardown_fails`, `test_timeout_owns_lock_and_tree_and_restart`; `test_invalid_lifecycle_budgets_are_refused`, `test_every_materialization_key_is_required` | configurable |
| Termination budget | `MaterializeConfig.termination_budget_seconds` | required finite positive number | same example: 10, PM decision pending user review | `test_nondefault_budgets_reach_supervisor_and_unconfirmed_teardown_fails`, `test_timeout_owns_lock_and_tree_and_restart`; `test_invalid_lifecycle_budgets_are_refused`, `test_every_materialization_key_is_required` | configurable |
| Response limit, child envelope keys and exit/timeout values | `run_child` and child JSON protocol | bounded response; teardown result checked | n/a | supervisor regression and existing helper tests | protocol-bound |

## Handoff

- **Current status:** REVIEWING; implementation and requested Windows CPU checks complete.
- **What was already done:** implementation, wait inventory, tests, mutants and static checks above.
- **What the next agent must do:** independent review and Linux process test when that host is available; review proposed example budgets.
- **What must not be repeated:** do not reuse network timeout, silently change shard fingerprints, or claim teardown success when `gone` is false.

## Worker completion

- [x] Changes: Fixed child import origins and cwd shadowing; re-keyed the supervised wait inventory entry.
- [x] Checks: 225 passed and one skipped with PYTHONPATH unset; two process regressions passed after the final delta; four mutants killed; Ruff and both mypy platforms passed.
- [x] Cleanup: No commit; `.tmp/T-AIGCWAIT` and `.tmp/T-AIGCWAIT-fix` remain for PM cleanup after the earlier cleanup request was rejected.
- [x] Remaining: Re-review the fix delta, verify on Linux, and review example budgets.

Cost: no paid calls, GPU, network, installs or downloads; task scratch remains as noted.

## Review claude-reviewer-aigcwait

**Step 0 (read-only, approved):** unknowns: CI import environment, inventory test coupling, Linux path (reading only). Plan: read diff, materializer, `review/process.py`, `winjob.py`, `cancel.py` start path, design note; run the test sets; at most 3 probes. Finish line: verdict plus findings. Footer note: the brief's footer sha256 `33d449f5…` does not match the file (`2b5cf5fe…`, same at HEAD and main checkout); the file was read whole and applied.

**Verdict: FAIL** (two proven P1, both CI-red on both OSes).

| Sev | file:line | Reproduction | Observed vs expected | Minimal fix |
|---|---|---|---|---|
| P1 | `src/curation/embedding_eval/aigc_materialize.py:175-186`; `tests/embedding_eval/test_aigc_materialize.py:337` | Probe: same pytest command with `PYTHONPATH` unset (as the CI test step runs it, `.github/workflows/ci.yml:238-256`; `pyproject` `pythonpath=["src"]` edits only the parent's `sys.path`) | 12 failed, 38 passed: every `materialize()` caller raises `RuntimeError ... ModuleNotFoundError: No module named 'curation'`; the stuck test raises `KeyError: 'PYTHONPATH'`. HEAD passes (in-process). The child's import also depends on the caller's cwd for `experiments` and may import a different `curation` than the parent. | Build the child env from the parent's own import origins: prepend `Path(curation.__file__).parents[1]` and the parent dir of `experiments` to `PYTHONPATH` in a copied env; in the test use `os.environ.get("PYTHONPATH", "")`. Rerun the file with `PYTHONPATH` unset. |
| P1 | `tests/unbounded_waits.json:19` | `pytest tests/test_unbounded_waits.py` (brief env) | `test_every_unbounded_wait_is_classified` fails: site now in `_materialize`, row keyed `materialize`, class still `defect` (the task's wait inventory claims "unbounded-fixed" but the allowlist was not updated). | Re-key the row to `_materialize` and reclassify it with the supervised-child bound as `why`. |
| P3 | `aigc_materialize.py:207-213` | Child raises `FileNotFoundError`, `PermissionError`, `TimeoutError`, `BadZipFile`, `ArrowInvalid` | Re-raised as `RuntimeError` (OSError subclasses, errno and filename lost); `main()` does not catch, so CLI impact is the type only. | Accepted limit, or map by `issubclass` against a closed set. |
| P3 | `aigc_materialize.py:100` | `deadline_seconds = 10**400` in JSON | `OverflowError` from `math.isfinite`, not `ValueError` (still refused). | Accepted limit. |
| P3 | `aigc_materialize.py:215-220` | Cleanup `OSError` under `-W error` | `warnings.warn` in `finally` would replace the primary exception; under default filters it neither masks the outcome nor leaks a parent handle (`ExitStack` closes out/err before `_head`; `gone=True` means no live job process). Leftover `.tmp/aigc-*` accumulates after a warning or `gone=False`. | Accepted limit. |
| P3 | `tests/embedding_eval/test_aigc_materialize.py:352,370` | PID reuse / loaded CI | Grandchild "gone" uses `process_start(pid) is None`, not an identity compare; 7 s marker window against cold import of pyarrow/PIL. | Compare recorded identities. |

**Checked and sound:** every return path checks `gone` before reporting (timeout, child crash, nonzero exit); `KeyboardInterrupt` and parent exceptions tear down in `run_child` before re-raise; spawn failure creates no child. Caller wait is bounded by spawn + deadline + termination budget (`_wait` slices, `_teardown` deadline, `_head` bounded, `winjob` waits bounded); stuck test measured 9.66 s for 8 s + 4 s. Lock and writer threads live in one child process, so the OS lock cannot be released while a writer runs. Budgets validated (missing, string, bool, 0, negative, ±inf, NaN refused) and kept out of `profile_digest`: the identity dict equals HEAD's, and the byte-equality and state-reuse test passes. Linux (reading): `start_new_session`, `killpg(SIGKILL)` before reaping, zombies excluded from the group scan, and `cancel.starting`/`external_argv` are pass-through outside a command. Residuals already in N170: an abruptly killed POSIX parent leaves the child running to completion while it still holds the lock (exclusion kept, deadline not), and a second Ctrl-C during POSIX teardown skips the kill confirmation.

**Tests (Windows, CPU):** `test_slot.py -- <venv python> -X faulthandler -m pytest -p no:cacheprovider`, `PYTHONPATH=<worktree>/src`: `tests/embedding_eval/test_aigc_*.py` (12 files) `-n 2`: 153 passed, 1 skipped, 23.2 s; `tests/test_unbounded_waits.py`: 1 failed, 5 passed. Probe (`PYTHONPATH` unset): 12 failed, 38 passed. Config sweep, `test_config_key_effect`, digest pins: not applicable (example covered by `test_aigc_materialize.py:164`; `tests/pins` holds profile hashes only). Linux live: `not_run` (Windows host). Mutants: `not_run` (both P1 already block). Own scratch `.tmp/T-AIGCWAIT-rv` removed.

## Review reviewer-1

Step 0 (read-only): unknown is Linux live behaviour (`not_run`); plan: read diff, `run_child`/`_teardown`, tests, run suites. **Verdict: FAIL** (one proven P2; the supervision design itself holds).

- **P2 `tests/unbounded_waits.json:19`**: the `with ThreadPoolExecutor` entry names function `materialize`; the pool now lives in `_materialize` (`aigc_materialize.py:430`). Repro: `test_slot.py -- python -m pytest -q tests/test_unbounded_waits.py` -> `test_every_unbounded_wait_is_classified` FAILS (`('src/curation/embedding_eval/aigc_materialize.py', '_materialize', 'with ThreadPoolExecutor')` unlisted); the builder ran only `tests/embedding_eval`. Fix: re-key the entry to `_materialize` and reclassify (`protocol-bound`: bounded by the supervising parent's deadline and termination budget); the old `defect` text is now false.
- **P3 `aigc_materialize.py:206-212`**: child errors are mapped by exact type name; subclasses (`FileNotFoundError`, `PermissionError`, `JSONDecodeError`, `BadZipFile`, `ArrowInvalid`) become `RuntimeError` (message kept). The old direct path raised the real type; the builder re-pointed `test_disk_write_failure...` at `_materialize`. No in-repo caller catches types. Fix: map via `isinstance` over a tuple, or document.
- **P3 `aigc_materialize.py:164-170,192-195`**: the scratch dir `.tmp/aigc-*` leaks when `run_child` raises (KeyboardInterrupt, unconfirmed teardown) because `gone` stays False. On that path `run_child` still runs `_teardown` (`process.py:630`), so the tree is ended within `kill_wait_s`, but if that teardown fails the original exception is re-raised with no "not stopped" signal. Under `-W error` the cleanup `warnings.warn` would replace the timeout error. Accepted limits.
- **P3 `aigc_materialize.py:182`**: the child gets `cwd=Path.cwd()` and the inherited env; `experiments.aesthetic.locking` resolves only when cwd or `PYTHONPATH` holds the repo root (the timeout test adds it explicitly). Fine for `python -m` from the root; elsewhere the child fails with a clear RuntimeError.
- **P3 timeout test / Linux**: the 7 s marker wait vs 8 s deadline depends on interpreter and pyarrow start under load (flake risk; not seen: 218 passed, 1 skipped in 29.6 s, `-n 2`). Linux read-verified, `not_run`: `start_new_session`, `killpg` before the reap, `_reap` reaps, zombies skipped by `_group_members`. Abrupt parent death (SIGKILL/SIGTERM) leaves the child running with the lock and no bound (N170 residual; PDEATHSIG only at the hard entry).

Answers: (1) timeout, KeyboardInterrupt, spawn failure and child crash all pass through `_teardown` before returning; the OS lock is owned by the child, so it is released only when that process dies. (2) both budgets refused when missing/None/str/bool/0/negative/inf/nan; `timeout_s` and `kill_wait_s` enforced; child output read is a bounded 64 KiB `_head`; no other wait left. (3) digest = old `asdict` minus the two budgets, unchanged; state and byte equality test passes. (4) cleanup failure only warns after `gone`; the parent holds no handle. (6) test proves PIDs gone, lock exclusion, restart. The example config is a tool JSON: profile sweeps and digest pins not applicable. Probes/mutants run: 0 of 3. Scratch `.tmp/T-AIGCWAIT-rev` for the PM to remove (shell delete not attempted).

## Fix round 1

- **Classification:** F1 child imports and F2 stale wait inventory are must-fix CI failures. Review P3 findings are accepted limits below.
- **Configuration impact:** no new operational settings or profiles; existing `MaterializeConfig` deadlines, worker count, paths and lifecycle remain unchanged. Child import roots are derived from the actual imported package files, followed by the existing optional `PYTHONPATH`; inherited environment otherwise stays unchanged.
- **Plan:** correct child environment and inventory, run the requested CI-equivalent suite without `PYTHONPATH`, mutation checks and static checks.
- **Result:** F1 and F2 fixed; re-review pending. Import roots come from `curation.__file__` and `experiments.aesthetic.locking.__file__`; an existing `PYTHONPATH` follows them, and an absent value is accepted. The only moved inventory row is `aigc_materialize.py` / `materialize` / `with ThreadPoolExecutor`, re-keyed to `_materialize` and classified `configurable` because the parent's two configured budgets bound the owning child. No other row names the moved function or file.
- **Evidence:** unit/CPU Windows: set `$env:PYTHONPATH=$null`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `TEMP`/`TMP` under `.tmp/T-AIGCWAIT-fix`, then `<venv python> -B tools/agent-workflow/test_slot.py -- <venv python> -X faulthandler -m pytest -p no:cacheprovider -q -n 2 tests/embedding_eval tests/test_unbounded_waits.py --basetemp <worktree>/.tmp/T-AIGCWAIT-fix/b`: **225 passed, 1 skipped in 26.56 s**. This includes every importing test found. After adding `-P` and a cwd decoy, the two changed process regressions ran with the same limiter and no `PYTHONPATH`: **2 passed in 12.91 s**. `test_nondefault_budgets_reach_supervisor_and_unconfirmed_teardown_fails` verifies both roots and preservation of the existing value.
- **Mutations:** scratch plugin via the test-slot limiter: remove curation root, remove experiments root, omit inherited path, or remove `-P`: **4 killed**, each one expected test failure. Ruff `All checks passed!`; `ruff format --check`: `2 files already formatted`; mypy `--platform win32` then `--platform linux`: each `Success: no issues found in 2 source files`.

### Child environment audit

| Dependency | Verdict |
|---|---|
| Import paths | Explicit parent package origins precede the optional inherited `PYTHONPATH`; regression covers absent value, arbitrary cwd and a decoy package. Python `-P` prevents the cwd from being prepended (`<venv python> --help`, CPython 3.12.10, documented). |
| Working directory | `Path.cwd()` is passed to the supervisor; child imports use explicit roots and `-P`, so do not require or search the project cwd first. The cwd must still exist. |
| Other environment variables | A copied environment preserves process, platform and library settings; only child `PYTHONPATH` is changed. Tests set isolation flags and remove `PYTHONPATH` before pytest. |
| Encoding and streams | Config file is UTF-8 JSON; child response uses JSON's ASCII escaping; parent parses response bytes as JSON and decodes diagnostics as UTF-8 with replacement. Inherited Python encoding flags still govern interpreter startup and diagnostic encoding. |
| Interpreter and platform | `sys.executable` identifies the parent's interpreter; OS path separator joins roots; supervisor owns the child and bounded output files. |

### Configuration audit, fix round

| Value | Schema / validation | Profile | Override / refusal evidence | Class |
|---|---|---|---|---|
| Child import roots and optional inherited `PYTHONPATH` | Derived from loaded module paths; missing environment value accepted | inherited environment; no profile change | existing-value assertion and missing-value real-child regression above | artifact-bound roots; inherited environment |
| Materialization deadline | `MaterializeConfig.deadline_seconds`, finite positive and required | example 3600 s, PM decision pending user review | prior audit rows and the passing full test set | configurable |
| Termination budget | `MaterializeConfig.termination_budget_seconds`, finite positive and required | example 10 s, PM decision pending user review | prior audit rows and the passing full test set | configurable |

### Limits

- Accepted P3: uncommon child exceptions lose original subclass/errno/filename; review found no in-repo caller catching those types. Huge integers are refused with `OverflowError` rather than `ValueError` (review example `10**400`).
- Accepted P3: cleanup can leave scratch after errors, and warnings-as-errors can mask an exception; frequency/size not measured. Abrupt POSIX parent death can leave the child running with the lock (N170); Linux live test not_run on this Windows host.
- Accepted P3: stuck-worker test uses a 7 s marker window and PID absence rather than identity; review observed no flake (218 passed, 1 skipped), risk not quantified.
- No configs sweep, `test_config_key_effect`, digest pins, GPU, network or paid calls: not applicable or prohibited by brief. The earlier `.tmp/T-AIGCWAIT` cleanup was denied by the execution guard; it was not retried. New `.tmp/T-AIGCWAIT-fix` test scratch remains for PM cleanup under the same guard restriction.

### Handoff

- **Current status:** REVIEWING; fix round 1 complete, re-review pending.
- **What was already done:** both CI failures fixed and requested tests, four mutants and static checks passed.
- **What the next agent must do:** review the fix delta and arrange Linux live verification; remove the two task scratch directories under PM authority.
- **What must not be repeated:** do not repeat the broad suite on these bytes or reuse the fetch timeout.

Cost: no paid calls, GPU jobs, downloads or network calls.
