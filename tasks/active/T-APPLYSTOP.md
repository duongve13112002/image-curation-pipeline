# Agent Task and Configuration Audit Template

## Brief header

- **Goal:** one result, finished in one run; a redo loop is the failure.
- **Done check:** a runnable command or checkable item (a passing test, a rendered file, a size, hash or command output), never vague; the worker stops when it passes.
- **Scope:** the files the task may change; one owner per file.
- **Out of scope:** what the worker must not do (side refactors, audits, other stages, optional checks); found issues go under `Noticed, not done`.
- **Output:** the report format and a size cap (for example "report under 15 lines; details in the task file").
- **Step budget:** about how many tool calls the task should take; past it, stop and report (split larger work into phases).
- **Run limit:** time, plus what is not allowed (GPU, network, paid calls).
- **Trivial:** `yes` only for a wording or configuration-value edit; it skips Step 0.

## Step 0 (before any edit)

Unless the header says `Trivial: yes`, write into the task file first:

1. **Unknowns and failure modes:** how this could fail (tools, data, formats, edge cases, rule conflicts, hooks or CI reading the files).
2. **Questions:** at most 5, ranked by impact, each with a proposed answer.
3. **Plan:** what exists, what is missing, the steps, and finish checks mapped to the done check.

A file-changing task then replies with Step 0 and stops until the plan is approved (who reads it: `.agents/policy/PM_POLICY.md` section 4; a code path, not a link, so the text stays valid when copied into `tasks/active/`). Reviewers, scouts, checkers and researchers put Step 0 at the top of their report and continue. Step 0 reuses `Research required before code` and the hazard map; it adds no separate research step.

After approval, build one step at a time inside scope, with a two-line summary per step under `## Steps` in the task file. Deliver the output, the plan, the check results and `not_run` (what was not done, with the reason).

> [!IMPORTANT]
> Runtime work cannot start until `Configuration impact` is complete and cannot be accepted until every changed operational value has a tested row in `Configuration audit`. Missing or ignored configuration is a failed task.

Use this compact template for every delegated task. Remove irrelevant rows only when the `Configuration impact` section explains why they are not applicable.

## Task brief

- **Task name:**
- **Responsible role:**
- **Task difficulty and assigned model:** (host, model and `.claude/agents/*.md` definition on Claude Code)
- **Reasoning effort and reason:**
- **Preloaded skills:**
- **Current status:**
- **What was already done:**
- **Expected output:** (goal, done check and scope: brief header)
- **Constraints and security cautions:**
- **What must not be repeated:**
- **Ignored evidence paths:** (required for review and audit briefs) local, Git-ignored files the verdict depends on, such as `configs/**/*.local.yaml`, `runs/` reports and `.tmp/` evidence; write `None` with a reason.

### Research required before code

List the questions that must be answered from primary sources before any implementation: official docs, model cards, papers, library source at the installed version, and existing notes under `docs/note/`. Write `None` only with a concrete reason, for example "pure refactor of project-owned code, no external API or algorithm". The implementer records answers in `Research evidence` before the first code change. A handoff without it fails.

### Configuration impact

Proposed new required `apply.teardown_timeout_s`: ApplySettings and profile schema; example profile; positive finite seconds. Existing `apply.workers`, `apply.chunk_ops`, roots and `runtime.retry_limit` remain in use. No model, provider, GPU or inference settings change. Executor lifetime and journal-lock ownership must remain coupled at the deadline.

## Completion report

- **Work completed:**
- **Result and evidence:**
- **Important changes and reasons:**
- **Problems, risks and remaining work:**

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
|  |  |  |  |  |

Every external function, class, algorithm, formula, model convention or protocol the change relies on has a row. Re-use an existing note by citing it rather than re-researching. Reviewers check this table first; an unbacked external claim is a finding.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
|  |  |  |  |  | Configurable / protocol-bound / artifact-bound / safety-bound / test-only / defect |

An unclassified runtime literal, ignored configured field, hidden material default, or a setting without both an override test and a refusal test, is a release blocker.

## Handoff

- **Current status:**
- **What was already done:**
- **What the next agent must do:**
- **What must not be repeated:**


## Step 0 — T-APPLYSTOP (approved by brief)

- Unknowns: timed-out thread workers can outlive the coordinator and journal lock; executor threads also delay interpreter shutdown. Journal recovery must not race a live copy.
- Questions: None for user; safe ownership and bounded exit are implementation requirements.
- Plan: inspect journal, lock and stop semantics; implement bounded run and undo with exclusive ownership and profile validation; verify interruption, recovery, guards, tests, mutants and static checks.
- Finish: all four wait defects removed, interrupted runs resume safely, requested checks and audit pass. R-029, R-031, R-040; decisions 523 and 702.

## Steps

- Research: journal intents precede copy; segments follow completion. Journal lock releases when its context exits; executor workers are threads.
- Next: design deadline ownership without releasing the lock while a worker can still mutate files.

## T-APPLYSTOP research and handoff

- **Work completed:** inspected the apply journal, lock, executor loops, settings, CLI, cancellation and teardown primitives; no runtime change was made.
- **Research evidence:** `src/curation/apply/journal.py` documents intent-before-action and outcome-after-action; `src/curation/apply/lock.py` releases the OS lock on context exit; `src/curation/teardown.py:732` abandons an unsettled operation at the cutoff; `src/curation/apply/__main__.py` currently has no cancellation scope. Source-verified in this worktree.
- **Must-fix:** a worker abandoned at cutoff must not race a later journal recovery; bounded CLI exit must also account for executor threads. The existing dedup teardown pattern alone does not establish these properties for file-mutating workers.
- **Configuration audit:** not applicable to completed work; the proposed timeout has not been implemented or validated.
- **Tests, mutation checks, lint, format and mypy:** not_run; there is no implementation to validate. Apply is not a pipeline stage, so no stage digest was changed.
- **Current status:** IMPLEMENTATION NOT STARTED; the requested goal remains unmet.
- **What was already done:** research and configuration impact recorded above; no source, profile, tests or docs changed.
- **What the next agent must do:** implement safe deadline and lock ownership, interruption recovery tests, profile validation, documentation and all requested checks.
- **What must not be repeated:** do not merely abandon the pool while allowing the journal lock to release; do not treat dedup's in-memory search workers as proof that this is safe for mutating apply workers.
- **Limits:** no proof of bounded stop or resumability under interruption exists for this task yet. No GPU, network, installations, real-data apply or commits were performed.

## Attempt 2 (Claude Code, Opus 5.5)

### Steps

- Research re-read (execute, undo, recover, lock, journal, cancel, teardown, dedup/search pattern): reconcile closes every intent without an outcome; segments are atomic; pool workers are non-daemon threads joined at interpreter exit. Design: shared `apply/drive.py` pool driver, process ends at the cutoff while holding the lock.
- Built `drive.run_chunks` (stop or chunk failure ends submission; running chunks bounded by `apply.teardown_timeout_s`; cutoff writes the stop report then `os._exit(3)`), wired `execute._run_plan`, `undo.run_undo`, CLI `cancel.scope` + exit 3, planning safe points; 4 guard rows removed; 15 new tests green (two subprocess cutoff tests). Next: full test sets, lint, mypy, mutants, docs.

### Research evidence (attempt 2)

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Does a rerun close a chunk whose intent has no outcome? | `src/curation/apply/recover.py` `reconcile`, `execute._run_plan` (reconcile of the current and earlier plan dirs), `undo.run_undo` | raw | removes intent-named `.part`, restores tomb/capture, writes a `failed` outcome; the op is then redone | source-verified |
| Are journal segments atomic under process death? | `journal.write_segment` -> `write_atomic` | raw | yes (temp + rename) | source-verified |
| Is the lock released by process death? | `lock.py` docstring, `msvcrt.locking` / `fcntl.flock` | raw | OS releases on process end | source-verified (+ subprocess test) |
| Why `os._exit` and not a return at the cutoff | CPython 3.12 `concurrent/futures/thread.py` registers `_python_exit` via `threading._register_atexit`, joining every worker without a timeout | raw (installed stdlib) | a normal exit would wait for the hung worker | source-verified |
| `shutdown(wait=False)` without `cancel_futures` | same file, `ThreadPoolExecutor.shutdown` | raw | `cancel_futures=True` cancels submitted-but-not-started chunks (seen as `CancelledError` in a first test run), so it is not used | source-verified + experiment |
| Stop token and waits | `src/curation/cancel.py` (`scope`, `request`, `requested`, `stop_cutoff`), `teardown.py` (`await_settled`, `close_deadline`, `wake`) | raw | as used by `dedup/search.py` `MultiTorchExact.search` | source-verified |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Teardown budget after a stop | `apply.teardown_timeout_s` (`profile/model.py` number > 0; `profile/waits.py` wait row; `ApplySettings.from_values` finite > 0, not bool; in `reads.UNHASHED_CLOCKS`, so it moves no stage hash) | refuses 0, negative, NaN, inf, text, bool, null, missing | `configs/curation.example.yaml` 60 (example value, PM decision pending user review); dev inherits | override: `test_the_teardown_budget_is_read_from_the_profile` (2.5, 7), profile case 2.5, subprocess tests use 0.5; refusal: `test_a_bad_or_missing_teardown_budget_is_refused` (8 cases), profile cases 0 and missing | configurable |
| Workers, chunk size, retries | `apply.workers`, `apply.chunk_ops`, `runtime.retry_limit` (unchanged) | unchanged | unchanged | existing tests; new tests set workers 1/2, chunk_ops 1/2 | configurable |
| `EXIT_STOPPED = 3` | none | n/a | documented in `__main__` and docs | CLI test asserts 3 | protocol-bound |
| `STOP_LAYOUT`, `STOP_REPORT`, `UNDO_STOP_REPORT` | none | n/a | contracts/README.md | tests read them | artifact-bound |
| `STOP_REQUESTED`, `TEARDOWN_CUTOFF` reasons | none | n/a | contracts | tests assert both | protocol-bound |
| Test constants `CHILD_TIMEOUT_S`, `PAUSE_S`, `HANG_S` | none | n/a | n/a | n/a | test-only |

Apply is not a pipeline stage: no stage hash or digest pin changes.

### Checks (attempt 2)

- `tests/apply/test_apply_stop.py` 15 passed (+ CLI stop test, guard test: 26 passed after the last drive edit).
- ruff check: `All checks passed!`; `ruff format --check`: `12 files already formatted`; mypy `--platform win32` and `--platform linux` on 6 changed source files: `Success: no issues found in 6 source files`.
- Mutants (scratch copies loaded through a meta-path finder, never in place): 9/9 killed: drive `>=`->`>` back-pressure, drive stop-break removed, drive `return False`, drive failure not recorded, execute stop report skipped, execute stale report kept, settings `0 <=`, undo stop report skipped, plan safe point removed. Not mutated: the cutoff deadline lines (only the subprocess tests reach them; a mutant there hangs or kills the child, the parent's bounded timeout would report it).
- Full sets, first run (apply, top-level `tests/test_*.py`, `tests/profile`, config sweep; 40 min): `242 failed, 3265 passed, 16 skipped`. Every failure came from the new profile key: 234 in `test_schema_export.py` (`contracts/schemas/profile.v0.schema.json` not regenerated), `test_wait_limits` (key missing from `profile/waits.py` `WAIT_KEYS`), and 7 whole-profile hash pins (t030p3 x4, t032 identity, probe pins x2).
- Fixes: copied the generator's output (`python -m curation.profile.export --write` into `.tmp`, identical bytes) into the schema with Edit; added a `WAIT_KEYS` row; added the key to `reads.UNHASHED_CLOCKS`, because without it the APPLY view moved the stage-input digest. Re-pinned with comments. `.tmp/T-APPLYSTOP/pins.py` shows that removing only this key restores every old pin and that `PIN_STAGE_INPUTS` does not move. In the fit pins, only `PIN_FIT_JSON` and `PIN_OVERLAY` moved (both embed the profile hash); the calibrator pin stayed the same.
- Affected sets rerun on the final bytes (`tests/profile`, `tests/fit/test_probe_confirm_pins.py`, `tests/apply`, guard): `2824 passed, 4 skipped` (22 min). The top-level `tests/test_*.py` and the config sweep passed in the first full run apart from the pin and schema failures listed above; they were not rerun after the re-pin (`not_run` on the final bytes; the delta touches only profile hashing, schema and pins, all covered by the rerun sets).
- Cleanup: scratch removed (mutants, basetemps, logs, a `torchinductor_ADMIN` cache a test left under the task TEMP); kept `.tmp/T-APPLYSTOP/pins.py` (cited by the pin comments).

### Handoff (attempt 2)

- **Current status:** implemented; four defect rows removed from `tests/unbounded_waits.json`.
- **What was already done:** `apply/drive.py` (bounded pool: a stop or failure ends submission, running chunks get `apply.teardown_timeout_s`, past it the stop report is written and the process ends with `os._exit(3)` while it still holds the journal lock); `execute._run_plan` and `undo.run_undo` use it; the CLI records Ctrl+C (`cancel.scope`) and exits 3 on a stop; planning has two `cancel.check` safe points; new profile key with schema, example value, tests; docs (`execution.md` "Stop", `run-guide.md`, `contracts/README.md`).
- **What the next agent must do:** review; the PM confirms the example value 60 s (PM decision pending user review).
- **What must not be repeated:** never release the journal lock while a chunk worker may still write; never pass `cancel_futures=True` to the apply pool (it cancels chunks that were submitted but had not started yet).
- **Limits:** a planner stopped by Ctrl+C reacts at its next manifest row (it holds no pool). A completed run's outputs and `execute_report.json` are unchanged; only a stopped run writes `stop_report.json`.
- **Noticed, not done:** `tests/apply/test_t_af_24_plan.py::test_the_spool_holds_every_operation_and_is_removed_when_not_published` failed once under `-n 2` with a Windows `PermissionError` on `plan.discard` (the test leaves `pq.ParquetFile(plan.path)` open); it passed alone; this change does not touch that code path.

## Worker completion

- [x] **Attempt 2 changes:** `src/curation/apply/{drive.py (new), execute.py, undo.py, __main__.py, settings.py, plan.py}`, `src/curation/profile/model.py`, `configs/curation.example.yaml`, `tests/unbounded_waits.json`, `tests/apply/{test_apply_stop.py, stop_child.py (new), test_apply_cli.py, apply_helpers.py}`, `tests/profile/test_validation.py`, `docs/execution.md`, `docs/run-guide.md`, `contracts/README.md`; for the new key also `contracts/schemas/profile.v0.schema.json`, `src/curation/profile/{reads.py, waits.py}`, and the pins in `tests/profile/test_t030p3_schedule_profile.py`, `tests/profile/test_t032_fix1_identity.py`, `tests/fit/test_probe_confirm_pins.py`.
- [x] **Changes (attempt 1):** Created this task file and recorded the configuration impact, research and handoff. No runtime files changed.
- [x] **Checks:** Inspected the journal, lock, executor and teardown code; tests and static checks were not run because implementation has not started.
- [x] **Cleanup:** No task scratch trees or subprocesses were created; no cleanup was required.
- [x] **Remaining:** Implement both safe bounded stop paths, configuration, tests, documentation, mutation checks and the requested validation.

## Review 1 — T-APPLYSTOP

### Step 0 (approved in the review brief)

- Unknowns: exceptional lock release, simultaneous stop and failure, and whether the new clock alone changes profile identity. No product decision needed for the review.
- Plan: trace run, undo, planning, journal ownership and stop deadlines. Check configuration and pins. Exercise the Windows delta and three bounded scratch probes, then record the findings and verdict. R-029, R-031, R-040. Decisions 523 and 702.
- Progress: source trace, configuration audit, Ruff and baseline digest comparison complete. Three Windows probes reproduced their target defects. All requested Windows CPU batches finished through the shared limiter.

### Findings index and reproduction

1. **R1-1 P2 — `src/curation/apply/drive.py:106`** — A failed cutoff report can unlock the journal with a live writer. Reproduce by holding one chunk mid-write, requesting a stop, and making the cutoff report raise `OSError(ENOSPC)` (or making its atomic rename fail). Observed in the Windows probe: a second owner acquired the real journal lock and the first worker wrote while the second owner held it. The exception escaped before `end_process`. The lock context unlocked at `lock.py:40` during unwinding. On the CLI, the ordinary refusal path then reaches the interpreter's unbounded executor join. A second apply can reconcile or retry the same intent while the old worker can publish files or a segment. Expected: every path with an unsettled mutating worker keeps journal ownership until process death. Minimal fix: guarantee the hard exit even if reporting/flush raises, and keep fallible diagnostics within a bound so stalled fsync or stream flush cannot prevent it. Cover this with the native journal lock.
2. **R1-2 P2 — `src/curation/apply/drive.py:74`** — Getting the next apply chunk can bypass the teardown deadline. Reproduce with `workers=1`, a first chunk that remains in flight, and a reader that holds the next `next()` beyond the budget. Request stop once the reader is entered. The coordinator is in `enumerate(chunks)` before back-pressure at line 75, so no deadline is checked. The production reader at `execute.py:317` reads Parquet synchronously and may scan arbitrarily many already-done or skipped rows before yielding a chunk, without a cancellation check. Expected: a stop or failed chunk reaches the drain independently of the next read. Minimal fix: check capacity and terminal state before advancing, add safe points to the pending scan, and ensure a blocked reader cannot own the only deadline enforcement path while a mutating worker is alive.
3. **R1-3 P2 — `src/curation/apply/drive.py:109`** — A settled chunk failure masks a recorded stop. Reproduce by recording a stop and raising an `OSError` from a submitted chunk (e.g. segment write failure) while all futures settle within the budget. Observed: driver re-raises, `__main__.py:80` prints a refusal and returns 2, and neither stop-report writer runs. Expected: exit 3 and a resumable stop report with the chunk failure preserved. Minimal fix: carry the failure alongside the stop result, preserve the original refusal path for a failure without a stop, and include the failure in the stop report.
4. **R1-4 P2 — `src/curation/apply/undo.py:250`** — Default dry-run undo silently succeeds after Ctrl+C during planning. Reproduce by requesting stop from the restore enumeration and letting it complete. Observed: dry undo returns an ordinary result, and the CLI returns 0. The run planner has a related gap: the initial tag pass at `plan.py:223` scans all rows without a safe point, and a short final batch at line 303 can publish the dry-run plan after a recorded stop. Expected: planning honours Ctrl+C and exits 3. Minimal fix: add safe points in the planning loops and before publishing or returning a dry-run plan, including each partial batch.
5. **R1-5 P3 — `docs/execution.md:116`** — The cutoff docs claim unsettled chunks always have intents and only `.part` files can remain. Cutoff can land before intent publication or during a journal atomic rename or source capture. The rerun can see a journal `.tmp`, a tomb, or a capture directory. Minimal fix: document the conditional intent and the actual temporary paths, and distinguish journal temporary files from recoverable image attempt names.

### Research evidence

| Topic | Source | Class | Result |
|---|---|---|---|
| Lock and recovery | `apply/lock.py:24`, `apply/journal.py:94`, `apply/journal.py:147`, `apply/recover.py`, `apply/execute.py`, `apply/undo.py` | Source-verified | The lock surrounds the plan and worker drain. Windows uses non-blocking byte-range locking. Linux uses POSIX flock. Journal records use a sibling temporary, fsync and replacement. Recovery pairs intent and outcome by (op_id, token) and only cleans the recorded attempt paths. |
| Deadline | `cancel.py:101`, `cancel.py:217`, `teardown.py:724`, `teardown.py:732`, `apply/drive.py:94` | Source-verified | Stop receipt is timestamped and wakes the condition. In the actual drain the cutoff is the earlier of failure observation and first stop plus the configured budget. |
| Signals and hard exit | Installed CPython 3.12.10 `Doc/html/library/{signal,os}.html`, `Lib/concurrent/futures/thread.py`, `docs/note/N210-cpython-exit-joins-and-skipped-atexit-handlers.md` | Documented and source-verified | SIGINT dispatches at main-thread Python execution points. Windows console events require a shared console. Normal shutdown joins pool workers. `os._exit` skips stdio flushing and exit handlers. Driver flushes the two standard streams explicitly, and uses the atomic journal writer for the stop report. The separate CLI has no buffered log sink in the changed path. |
| Identity | `.tmp/T-APPLYSTOP/pins.py`, the three repinned test files, `profile/reads.py:659` | Windows CPU experiment and source review | Removing only the new key restored all four previous shipped profile hashes and the old probe config hash. The stage-input digest stayed identical. The fit JSON and overlay embed the profile hash. The calibrator pin is unchanged. |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Teardown budget | `apply.teardown_timeout_s`, profile model and JSON Schema, runtime `ApplySettings.from_values`, registered in `WAIT_KEYS` and `UNHASHED_CLOCKS` | Required finite positive number, excluding bool | Base example 60 seconds, inherited by dev | `test_the_teardown_budget_is_read_from_the_profile`, both cutoff child tests at 0.5, `test_a_bad_or_missing_teardown_budget_is_refused`, and validation override and refusal cases | configurable |
| Existing pool size, chunk size and retries | `apply.workers`, `apply.chunk_ops`, `runtime.retry_limit` | Existing validators | Base example | Existing apply tests and new stop tests use workers 1/2, chunk ops 1/2 | configurable |
| CLI status and stop reasons | exit 3, `stop_requested`, `teardown_cutoff` | CLI/report protocol | Execution docs and contracts | CLI and subprocess stop tests assert them. R1-3 covers mixed stop and failure. | protocol-bound |
| Stop layout, journal names and payload fields | `apply_stop_report.v1`, the two stop report paths, report counts, reasons and resume hint | Artifact contract | Contracts | Run and undo stop tests decode both report paths and assert fields | artifact-bound |
| Parallel pool bookkeeping | Future calls use zero timeout after `done()`. Numeric counters begin at zero. | Executor completion state and counts | N/A | Exercised by apply execution tests | safety-bound (non-deployment invariants) |
| Test deadlines and doubles | Probe and builder test fixtures | N/A | N/A | Test-only durations, test inputs and failure injections | test-only |

### Checks

Commands used the canonical project venv and a worktree-local `PYTHONPATH` and temp directory. The test runner used `PYTHONNOUSERSITE=1` and `PYTHONDONTWRITEBYTECODE=1`. With `$p` set to `<project>/.venv/Scripts/python.exe` and `$t` set to the absolute `.tmp/T-APPLYSTOP` directory, the commands were:

```powershell
& $p -B tools/agent-workflow/test_slot.py -- $p -m pytest -q -p no:cacheprovider --basetemp=$t/r1a tests/apply tests/test_unbounded_waits.py tests/fit/test_probe_confirm_pins.py tests/profile/test_t030p3_schedule_profile.py tests/profile/test_t032_fix1_identity.py
& $p -B tools/agent-workflow/test_slot.py -- $p -m pytest -q -p no:cacheprovider -n 2 --basetemp=$t/r1p tests/profile/test_validation.py tests/profile/test_config_key_effect.py tests/profile/test_examples_and_modes.py tests/profile/test_wait_limits.py tests/profile/test_schema_export.py
$sweep = git grep -l -F 'configs/' -- tests | Where-Object { $_ -match '/test_[^/]+\.py$' -and $_ -notmatch 'test_probe_confirm_pins.py|test_t030p3_schedule_profile.py|test_t032_fix1_identity.py|test_examples_and_modes.py|test_schema_export.py|test_gpu_smoke.py|test_real_models.py' }
$sweep += @('tests/cli/test_profile_path_all_entry_points.py','tests/profile/test_obj_builder.py','tests/stages/test_settings.py','tests/storage/test_writer_authority.py','tests/vlm/test_vlm_settings.py')
& $p -B tools/agent-workflow/test_slot.py -- $p -m pytest -q -p no:cacheprovider -n 2 -m 'not gpu_smoke and not real_models' --basetemp=$t/r1s @sweep
```

- Review base: `aa3cd65d` plus the uncommitted T-APPLYSTOP changes.
- Windows apply, wait guard and three digest-pin suites (`r1a` above): `254 passed, 2 skipped in 214.09s (0:03:34)`.
- Windows profile validation, examples, key effects, wait limits and schema (`r1p` above): `1432 passed in 927.57s (0:15:27)`.
- Windows configs sweep and changed-importer spot checks (`r1s` above): `1254 passed, 5 skipped in 401.61s (0:06:41)`. The initial sweep command was replaced while waiting for a slot to explicitly filter both GPU smoke and real-model marks. It never entered pytest.
- Three Windows CPU probes via `test_slot.py`, `pytest -q -s -p no:cacheprovider --basetemp=<worktree>/.tmp/T-APPLYSTOP/r1x .tmp/T-APPLYSTOP/review1_probes.py`: `3 passed in 5.49s`. These are reproductions of the existing behavior, with test doubles for report I/O, failed chunk and stop during undo planning. The native lock is real.

- CPython origin assertion pointed at this worktree's `src/curation/__init__.py`.
- `ruff check --no-cache` on the 17 changed Python files: `All checks passed!`
- `ruff format --check --no-cache` on those files: `17 files already formatted`.
- `git diff --check -- src tests configs docs contracts`: clean.
- `<venv python> -B .tmp/T-APPLYSTOP/pins.py <worktree>`: All five reported `restored True` and the script reported `stage inputs unchanged True`.
- Recall: `recall.py build` indexed 243 files, refused 0. Queries: `T-APPLYSTOP`, `teardown cutoff`.
- Linux live, actual console interrupt delivery, full suite, GPU, network, mypy, real-data apply and extra mutation runs: `not_run`. Scope was Windows CPU review and synthetic fixtures. No code, config, tests, docs or Git metadata changed.
- Cleanup removed the review basetemps, probes, recall database and temporary caches. The last pass removed 48,327,521 bytes after clearing the read-only flag on owned Git fixture files. The earlier pass removed additional scratch before encountering the first read-only fixture. Retained this small report and the builder's pre-existing `pins.py`. All review processes exited.
- Worktree delivery: the Codex PreToolUse hook rejected the edit to `tasks/active/T-APPLYSTOP.md` with “tool name not on the exact role allowlist.” This scratch section can be copied into the task file by the PM.

### Handoff

- **Current status:** REVIEWING — FAIL, R1-1 through R1-4 block.
- **What was already done:** Reviewed the uncommitted delta and traced lock, journal, cancellation and configuration branches and verified the old config and stage digest baselines.
- **What the next agent must do:** Put this section in the task file, fix R1-1 through R1-4, and test those paths in the fix delta.
- **What must not be repeated:** Keep the journal lock until every mutating worker settles or dies. Keep diagnostic work within the teardown bound. Reuse the unchanged verification results.

## Worker completion

- [x] **Changes:** Recorded Review 1 and its five findings in this scratch report. The role hook denied the direct task-file edit.
- [x] **Checks:** Windows CPU suites and three reproduction probes returned 2,943 passed and seven skipped. Ruff lint and format passed. The stage digest stayed unchanged. Linux and native console signal delivery were untested.
- [x] **Cleanup:** All review processes exited. Removed the review test fixtures, probes, recall database and caches. Retained this report and the builder's pre-existing pin script.
- [x] **Remaining:** Copy this review and completion checklist into the task file, fix R1-1 through R1-4, and verify the fix delta.

## Fix round 1 (Claude Code, Opus 5.5)

### Steps

- Review report appended verbatim above. Next: design the driver changes (R1-1, R1-2, R1-3), then planner and undo safe points (R1-4), docs (R1-5).
- Wrote 9 regression tests (3 new `stop_child.py` modes) first; on the unfixed code all 9 failed (`9 failed, 15 deselected in 129.86s`). Next: fix.
- Fixed `drive.py` (deadline guard thread, capacity-first reader, `_Cutoff` bounded hard exit, `Drained` result), `execute.py`, `undo.py`, `plan.py` safe points; docs and contract updated. ruff and mypy win32/linux clean. Next: test sets, mutants.
- Test sets green; 6/6 mutants killed; scratch removed. Done.

### Classification (decision 613)

R1-1 to R1-4: must-fix (R-031: a live writer outside the journal lock, or a stop that does not stop or is reported as a refusal). R1-5 (P3): fixed with the docs because the cutoff behaviour changed in the same lines; no extra round spent.

### Fixes

| Finding | Fix | Before (unfixed code) | After |
|---|---|---|---|
| R1-1 | `drive._Cutoff.exit`: the first thread at the cutoff starts `on_cutoff` and the stream flush on a helper thread; every caller waits for them at most one more `apply.teardown_timeout_s`, then `os._exit(3)` in a `finally`, so a raising or stalled report cannot unwind the lock context. A failing report prints `stop report not written: ...` to stderr. The drain also takes the hard exit for any exception while a chunk is unsettled (a failing `collect` included). | `..._holding_the_lock[run-report-raises]`: child exit 98 (the second owner acquired the native journal lock while the copier was still writing); `[run-report-hangs]`: timed out | both exit 3; rerun reconciles and finishes |
| R1-2 | The coordinator checks capacity and terminal state before `next(chunks)` and does not submit a chunk read after a stop; a daemon deadline guard thread (acts only after a stop or a failure, decision 467) ends the process at the cutoff while a chunk is unsettled, wherever the coordinator is; a failure is recorded by the future's done callback, so it moves the deadline without the coordinator; `_pending_chunks` has a safe point per plan row. | `test_a_blocked_chunk_reader_cannot_bypass_the_teardown_cutoff[1]` and `[2]`: timed out (40 s); `test_the_pending_scan_has_a_safe_point`: DID NOT RAISE | exit 3 with `unsettled == [0]`; Cancelled at the first row |
| R1-3 | `run_chunks` returns `Drained(stopped, failure)`; with a stop, a chunk or reader failure is returned (a `Cancelled` from the reader's own safe point is no failure); without a stop it is raised as before (exit 2). `ApplyResult`/`UndoResult.failure`, `text()` line `failed chunk: ...`, stop reports field `failure` (both reasons). | `test_a_failed_chunk_after_a_stop_is_a_resumable_stop_with_the_failure`: OSError raised (CLI exit 2) | stopped, report `stop_requested` with `failure`; rerun finishes and removes the report |
| R1-4 | Safe points: per row in the tag pass (`plan._folder_names`), per row of the second pass and before the final (short) batch, before publishing the plan and before returning a dry run (`execute._run_plan`), per segment record in `undo._restores` and before returning a dry undo. | dry undo: DID NOT RAISE; tag pass read 11 rows after the stop (`assert 11 == 1`); last-row stop: DID NOT RAISE (plan published) | all raise `Cancelled` (CLI exit 3); tag pass reads 1 row; nothing published |
| R1-5 | `docs/execution.md` Stop bullet: failure with a stop, guard thread, bounded report (may be missing), intent may be absent, recoverable `.part`/`.tomb`/`.capture` versus journal `.<name>.<random>.tmp` (ignored by readers, never swept, not an image); `contracts/README.md` stop report row: `failure`, conditional reconcile, missing report. | n/a | docs |

### Research evidence (fix round 1)

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Does a done callback run where it can read the failure without waiting? | CPython 3.12 `concurrent/futures/_base.py` `Future.set_result`/`set_exception` -> `_invoke_callbacks` after releasing `_condition`; `add_done_callback` runs at once if already done | raw (installed stdlib) | callback sees a done future; `exception(timeout=0)` returns at once; no lock-order inversion with `cancel.publications` (futures never take it) | source-verified |
| Is `cancel.publications` reentrant? | `cancel.py:214` `threading.Condition()`; CPython `threading.Condition(lock=None)` creates an `RLock` | raw | yes (`_Cutoff.exit` may be reached by a thread that held it earlier; the guard releases it before calling `exit`) | source-verified |
| Do journal temporaries collide or get swept? | `apply/journal.py:96` `.<name>.<uuid12>.tmp`; `read_records` filters `seg-*.arrow`; no `.tmp` sweep in `apply/` | raw | unique names (two concurrent report writers cannot corrupt each other); readers ignore them; nothing removes them | source-verified |
| Does `os._exit` work off the main thread? | `docs/note/N210-cpython-exit-joins-and-skipped-atexit-handlers.md`; CPython `os._exit` docs | raw | ends the process from any thread without exit handlers or joins | documented |

### Configuration audit (fix round 1)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Teardown budget, now also the bound of the cutoff report and flush (at most one more budget) | `apply.teardown_timeout_s` (unchanged key, validation and schema) | unchanged | unchanged (60 s) | override 0.5 s in the four cutoff child tests and the R1-1 tests; refusal unchanged (`test_a_bad_or_missing_teardown_budget_is_refused`) | configurable |
| Deadline guard heartbeat | `cancel.POLL_S` (existing) | n/a | n/a | never extends a cutoff (`wait_due`) | safety-bound (existing) |
| Stop report field `failure` | `apply_stop_report.v1` | n/a | contracts/README.md | R1-3 test reads it | artifact-bound |
| Test constants `FAST_CHILD_S`, `LOCK_RELEASED_EXIT`, `LOCK_HELD_EXIT` | none | n/a | n/a | n/a | test-only |

No profile key added or changed, so the profile hash, schema, pins and config sweep are untouched.

### Checks (fix round 1)

- Before (unfixed code, 9 new tests): `9 failed, 15 deselected in 129.86s` (details in the table).
- After: `tests/apply tests/test_unbounded_waits.py tests/test_hang_bounds.py` (`-n 2`): `243 passed, 2 skipped in 89.45s`. Top-level `tests/test_*.py` (3 files) plus the other importers of `curation.apply` (`tests/storage/test_writer_authority.py`, `tests/cli/test_profile_path_all_entry_points.py`): `87 passed, 1 skipped in 12.98s`.
- Mutants (scratch overlay modules loaded through a `sitecustomize` meta-path finder; never in place): 6/6 killed: M1 guard never breaks (child timeout), M2 `os._exit` not in `finally` (child timeout), M3 failure outranks stop, M4 pending-scan safe point removed, M5 stop report drops `failure`, M6 tag-pass safe point removed.
- `ruff check`: `All checks passed!`; `ruff format --check`: `6 files already formatted`; mypy `--platform win32` and `--platform linux` on the 4 changed sources: `Success: no issues found in 4 source files`; `git diff --check`: clean.
- `not_run`: digest-pin suites, profile tests and the config sweep (no profile key changed; brief scopes them to a key change); Linux; a real console Ctrl+C; full suite.
- Cleanup: removed the basetemps, logs, drafts, mutant overlays and the task TEMP; kept `review1.md` and `pins.py`. No process of this worktree left running (checked by command line).

### Limits

- At the cutoff the process can live up to two budgets after the first stop (one to settle, one for the report and flush); then it ends regardless.
- If the guard and the coordinator reach the end at the same instant, the guard's `teardown_cutoff` report can replace the coordinator's `stop_requested` one; both are resumable stops with exit 3, and the journal is correct either way (the lock is released only by process death or after every chunk settled).
- Redundant safe points (dry-run checks before publish/return and the undo dry-run return check) are backed by the per-row checks, so mutating one alone is not observable; not counted as mutants.

### Noticed, not done

- Journal `.tmp` siblings left by a cutoff are never swept (documented; a sweep would be a separate change).

### Handoff (fix round 1)

- **Current status:** R1-1 to R1-5 fixed; awaiting delta re-review.
- **What was already done:** driver hard exit made unconditional and bounded, deadline guard thread and capacity-first reading, stop-with-failure result and report field, planning and undo safe points, docs and contract; 9 regression tests (fail before, pass after), 6 mutants killed.
- **What the next agent must do:** re-review the delta only (`drive.py`, the `execute.py`/`undo.py`/`plan.py` hunks, the new tests and `stop_child.py` modes, docs); the PM still confirms the 60 s example value.
- **What must not be repeated:** never let an exception unwind the journal lock while a chunk is unsettled; never put the only deadline enforcement on a thread that can block in the reader; never pass `cancel_futures=True`.

## Review 2 (delta) — T-APPLYSTOP

**Verdict: PASS** (no P0-P2). Three P3 nits, none blocking.

### Findings index

1. **R2-1 P3 — `src/curation/apply/drive.py:167`** — The guard decides "a chunk is unsettled" under `cancel.publications`, releases it, and only then calls `shared.unsettled()` and `cutoff.exit` (line 172). A chunk that settles in that gap lets the coordinator finish normally while the guard still reports `teardown_cutoff` (`unsettled_chunks: 0`) and ends the process with exit 3, possibly after the coordinator removed the stop report or released the lock. Static finding (needs a chunk to settle at the exact budget instant, microsecond window); not reproduced. Effect: a spurious exit 3 with a resumable journal, never a live writer. Minimal fix: take the unsettled list inside the lock, break only if non-empty, and re-check `shared.finished` before the exit. Accepted limit.
2. **R2-2 P3 — `src/curation/apply/drive.py:226`** — A failing `collect` (journal write error) while other chunks are unsettled calls the hard exit at once, before the budget, and the report says `teardown_cutoff`. Conservative and lock-safe; the docs describe only the budget cutoff. Accepted limit.
3. **R2-3 P3 — `contracts/README.md:256`** — the `stop_report.json` row does not list `problems`, which the run's report writes (`execute.py:368`; the undo report has none). Docs nit.

### Closure of Review 1

| Finding | Result |
|---|---|
| R1-1 | Closed. Child under the real native journal lock, workers=1, copier ticking into a file, stop requested: report raises ENOSPC → exit 3 after 2.09 s (budget 0.5 s; startup included), `stop report not written` on stderr; report hangs 120 s → exit 3 after 2.5 s; report ok → exit 3, report file written. Marker never grew after exit; a second owner never wrote while holding the lock. One first-run "lock acquired while child alive" flag was a probe artifact (the OS released the lock during process teardown before `poll()` saw the exit); the refined probe (size must grow while the lock is ours) passed 3×. |
| R1-2 | Closed. workers=2, reader blocked in `next()` after a stop, chunk 0 never settling → exit 3 in 2.28 s with `unsettled == [0]`. Failure without a stop (chunk 1 fails, reader blocked, chunk 0 hangs) → exit 3 in 1.94 s (failure moves the deadline). |
| R1-3 | Closed. `run_chunks`: stop plus failure → `Drained(True, failure)`; failure alone → raises; no stop, no failure, chunk longer than the budget → no cut (decision 467). |
| R1-4 | Closed by the builder's tests (dry undo, tag pass, last-row stop), re-run green in the delta set. |
| R1-5 | Closed; docs match the code (conditional intent, `.tmp` siblings, bounded report). |

### New-code review

- Guard lifecycle: daemon thread, starts inside the outer `try`, returns when `finished` is set (`finally`); after a normal run no `-deadline` thread remains (probe 3). Acts only after a stop or failure. Bounded: the exit waits at most one more budget, then `os._exit` in `finally`.
- Journal safety: the report thread dies with the process, so nothing can write after the lock is released; the lock is released only by process death or after every chunk settled. Exactly one report thread (`_due`/`first` under `publications`), unique journal temp names, so the coordinator and the guard cannot corrupt each other.
- `failure` field: present in both stop reports (null without a failure), text only; the contract row covers it (R2-3 aside).
- Accepted limits confirmed: process lives up to two budgets after the first stop (measured 1.8-2.5 s total at 0.5 s with child start-up); the report race of the Limits section is lock-safe.

### Checks

- Probes (3, within the budget): `r2p/test_r2.py` through `test_slot.py`: first run `5 passed, 1 failed` (the artifact above), refined: `4 passed`; probe 3 `passed`.
- Delta tests `tests/apply/test_apply_stop.py tests/apply/test_apply_cli.py tests/test_unbounded_waits.py tests/test_hang_bounds.py` (`-n 2`): `58 passed in 28.20s`.
- Not run: Linux, real console Ctrl+C, full suite, profile/pin suites (no key changed), ruff/mypy (builder's results not re-run).
- Cleanup: removed my probes and basetemps. `.tmp/T-APPLYSTOP/r2t` and `r2-recall.sqlite` pre-date this session; `r2t` is unreadable (permission denied), left for the PM.

### Handoff

- **Current status:** PASS; R1-1 to R1-5 closed; R2-1 to R2-3 P3 accepted limits.
- **What was already done:** probes rerun against the fix, guard/helper-thread/report/contract reviewed, delta tests green.
- **What the next agent must do:** PM may accept; optionally fix R2-1 (atomic unsettled snapshot) and R2-3 (one contract word) in passing.
- **What must not be repeated:** do not rerun the builder's suites; do not read a lock acquisition during process teardown as a live writer without checking file growth.

