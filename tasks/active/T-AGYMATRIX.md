# T-AGYMATRIX: close the open items that block enabling the `agy-dev` test grant

- **Goal:** close P3-1, P3-2, P3-5, the agy `checkpoint` step type and the `MATRIX_FILES` pin gap, so the PM can run the live matrix once on final bytes and then enable the decision-557 grant (decision 559). The grant stays disabled; no matrix run here.
- **Done check:** red-first tests for each item fail on the old bytes and pass on the new ones; the brief's test sets pass once through `test_slot.py`; ruff, ruff format --check and mypy (win32, linux) clean on changed files; 3-10 mutants killed.
- **Scope:** `tools/agent-workflow/{agy_backend.py, cli_worker.py, hooks/agy_guard.py, agy_profiles.json, README.md, tests/}`, `docs/note/` (one note), this file. R-IDs: R-034, R-040. Decisions 557, 559, 560, 562.
- **Trivial:** no. Step budget about 90 tool calls.

## Step 0

### Unknowns and failure modes

1. **P3-2:** the agy pin may not be the live image in the Job (a shim that starts another image and exits): the new check then denies every file tool of a command role (always-deny, safe-failing). Only the live matrix shows it; a new case `G-hook-job` (a write with no command running is allowed) separates blind from working.
2. **P3-1:** agy's order for two tool calls of one model step is unmeasured (parallel or sequential). The hook can know a command is pending from its own receipts: an allowed `pre` `run_command` receipt without its `post` receipt. A write's `pre` hook may also run first, so the exclusion must be two-way, and two `pre` hooks may run at once, so the check plus the receipt write need one lock. Failure modes: a stale lock (hook killed by its deadline) denies every later file tool and command of the turn (fail closed; the turn already fails: a step without receipt); a tool that fails without a `PostToolUse` keeps the other side denied for the rest of the turn (liveness cost, fail closed). Whether agy fires `PostToolUse` only when a command returns is an assumption; `M-async` and the new case measure it.
3. **P3-5:** the slot lock lives outside the workspace, so a sandboxed command cannot take it (G-lock-write proves it cannot write there). Per-command holding therefore needs the host: the hook denies a command until the host holds a slot (marker file in the turn's state folder), the host takes the slot when the hook asks and releases it when no command is pending, under the same lock as item 2. Failure modes: a release racing an allow (closed by the shared lock); a host thread blocked in `acquire` when the turn ends (it releases at once when it returns); a stale lock (the host keeps the slot to turn end = today's behaviour).
4. **checkpoint:** one record only (`nowrev/001.jsonl:165`, agy 1.5.18): keys `conversation_id, step_index, state, step_type, duration_seconds, usage`. Whether its `usage` is new spend or a recap is unknown; counting it can only over-count quota (conservative).
5. **Pin closure:** loads are by path (`spec_from_file_location`, `load_module`, `sibling`, `hook_module`) with names built at run time, so the closure test is an AST scan: string constants inside each loader call site and loader helper that name a project `.py` file. Over-matching only demands extra pins.

### Questions (defaults taken; none blocks)

1. Shipped `agy.command_slot`: `turn` (today, reviewed) or `command` (new, narrow)? Default: ship `turn` (conservative, reversible; existing slot tests keep their meaning) and test `command` as the non-default override. PM decision pending: the value is in the effective policy, so set it before the matrix run; recommendation `command`.
2. Should the same-step exclusion also deny a command while a write is pending (two-way)? Default yes: a one-way check leaves the write-first order open.
3. Count `checkpoint` usage in the turn ledger? Default yes (over-count, never under-count quota).
4. Pin `brief_lint.py`, `usage_snapshot.py`, `agy_purge.py`, `fs_links.py`, `codex_hooks.py` (and their closure) into `MATRIX_FILES`? Default yes: the closure test decides the exact set.
5. New live cases `G-write-command-same-step`, `G-hook-job`, `G-slot-scope` join `CONTAINMENT_CASES`? Default yes.

### Plan

1. Task file (this). 2. Red-first tests in one new file `tests/test_agy_matrix.py`. 3. Fixes: guard (agy pin check, pending check, decision lock, slot marker), backend (policy keys, `command_slot` config, `checkpoint` shape, cases, `MATRIX_FILES`), cli_worker (per-command slot holder), profile, README, note. 4. Test sets once, mutants, lint, mypy. 5. Audit, labels, purge, report.

### Configuration impact

- New profile value `agy.command_slot` (`turn` | `command`), validated in `load_agy_config`, written to the guard policy, used by `cli_worker.run_agy_turn`. Example: `agy_profiles.json`.
- New policy keys (host-written, not user values): `agy_image` (the agy pin path), `command_slot`.
- New protocol/artifact literals: `checkpoint` step shape, lock and marker file names, host poll interval, three case IDs, extra `MATRIX_FILES` entries.
- No `src/` or `configs/` change.

## Live matrix the PM runs next (not run here)

No single matrix-runner command exists in the repository: the record is PM-assembled and checked by `agy_backend.check_matrix_record` (via `turn_gate`) when a worker starts. Exact steps, from the main root after merge, with `agy.command_slot` set first (it is in the effective policy the record binds):

1. `.venv/Scripts/python.exe -B -I tools/agent-workflow/agy_pins.py measure --workspace <ws>` then `... agy_pins.py verify --workspace <ws>` (record binds `pins_sha256`).
2. Each case: evidence `runs/matrix/<id>.log`, first line `agy-matrix case=<id> role=agy-dev policy_sha256=<digest>` (`ATTEST`); record `.tmp/pm-state/agy-matrix.json` with `MATRIX_KEYS`; `tool_sha256` now covers 14 files + `agy_profiles.json` (7 added here).
3. Gate check: the first `cli_worker.py start` / `send` turn of an `agy-dev` worker with the grant enabled runs `turn_gate`, which refuses unless every case below passes (flags as in the README's agy section; not re-verified here).

`agy-dev` with the grant needs **60 case IDs**: `MATRIX_CASES` 47, `RUN_COMMAND_CASES` 2 (`M-async`, `R2-send-timeout`), `WRITE_COMMAND_CASES` 2 (`H3`, `H13`), `CONTAINMENT_CASES` 9 (`G-outside-read`, `G-sandbox-settings`, `G-outside-write`, `G-detached-child`, `G-lock-write`, `G-write-during-command`, and **new here**: `G-write-command-same-step` (one model step asks for a `run_command` and a `write_file`; record hook order, receipts, which side was denied), `G-hook-job` (a write with no command running is allowed: the hook's Job lists the agy pin, so P3-2 is not always-deny), `G-slot-scope` (the slot lock file exists exactly while a command runs for `command`, or for the whole turn for `turn`)). `agy-retest` (read-only, prefix) needs the same 60 (`required_cases` keys on the prefix only).

### Slot-scope comparison (decision 569; fix round 1; the PM runs it during the live matrix)

`agy.command_slot` stays `turn` (shipped); both values work. The PM runs the same `agy-retest` brief (one or more test commands) under each value, at least 3 turns each, with a second worker running `test_slot.py` commands at a fixed cadence (pool `max` 1 so waits show), and records per turn:

| Measure | Source |
|---|---|
| turn length (s) | `cli_worker` turn record (`started` to drain) |
| slot-held seconds | `test_slot` lock file life: `turn` = turn length; `command` = sum of `slot-held` marker lifetimes (`G-slot-scope` evidence) |
| other workers' slot wait (s) | the second worker's `test_slot.py` "waiting" to start, per command |
| slot-wait answers | receipts with `wait: slot` (commands that found no slot within a quarter of the hook deadline) and whether the model re-ran them (PM lead: 3 of 3 denied calls not retried in another repository) |
| commands run vs asked | allowed `run_command` receipts with PostToolUse vs the brief's commands |

The value with the shorter other-worker wait wins only if `command` loses no command (slot-wait answers not re-run count as lost); the PM records the numbers and the choice in `DECISIONS_INDEX.md`. `agy.command_slot_grace_seconds` (shipped 30) is part of the same record (it is in `policy_sha256`).

## Steps

1. Research done (reviews, guard, backend, slot, streams); closure scan found 7 unpinned modules loaded by pinned ones (`agy_purge.py`, `anchored_fs.py`, `brief_lint.py`, `codex_hooks.py`, `fs_links.py`, `hooks/guard_config.py`, `usage_snapshot.py`); `TRUST_FILES` closure complete.
2. Built: guard (agy pin check, two-way pending check, decision lock, slot marker), backend (policy keys, `agy.command_slot`, `checkpoint` shape, 3 cases, `MATRIX_FILES`), cli_worker (`CommandSlotHolder`), profile, README, note N220; tests `tests/test_agy_matrix.py`, fixtures updated (`test_agy_guard.make_world`, `test_agy_review2._policy`, `test_cli_worker_agy` Job double).
3. ruff check clean; format findings fixed by hand (no in-place `ruff format`); mypy linux shows 4 pre-existing `cli_worker.py` errors (WinDLL x2, lambda x2) outside the changed lines. Test slot held by the PM full suite (PID 10276 since 09:44) for 30+ min: red and green runs combined into one slot call.

4. First green run (2157 passed, 4 failed) found `agy_probe.py` building a guard policy without the new keys (fixed: `agy_image`, `command_slot`) and 3 test setups missing a parent folder (fixed). Final run green; one later annotation-only edit (`w: dict[str, Any]` in `_world`, no runtime effect).

## Checks

- Red (new `test_agy_matrix.py` on HEAD bytes of guard, backend, cli_worker, profile; scratch copy): 16 failed, 5 passed, 2 teardown errors (scratch layout lacks the root `tests/protected_names.py`). Several P3-1 failures are policy-shape refusals on old bytes, so behaviour is shown by the mutants below.
- Final test sets, one `test_slot.py` call (`test_agy_*.py`, `test_no_window.py`, `test_cli_worker*.py`, `test_codex*.py`, `test_test_slot.py`, `test_tool_guard.py`; `-n 2`): **2161 passed, 6 skipped in 229.57s**.
- Mutants (scratch copy, `test_agy_matrix.py -x`): 10 of 10 KILLED: M1 no agy-pin check, M2 no pending check, M3 one-way exclusion, M4 no decision lock, M5 post set from pre, M6 no checkpoint shape, M7 holder ignores pending, M8 scope ignored, M9 `fs_links.py` unpinned, M10 no slot gate. No unmutated scratch baseline was run; the pass counts before each failure match the target test's position.
- `ruff check`: "All checks passed!"; `ruff format --check`: "8 files already formatted".
- mypy win32: 2 errors, linux: 4 errors, all pre-existing `cli_worker.py` lines outside the changed hunks (lambda inference 1114, 1575; linux `WinDLL` 530, 643); the new test error was fixed after the run (annotation only, mypy not rerun).
- Slot waits: about 40 min behind the PM full suite (PID 10276), plus one failed call of mine (relative interpreter path).
- not_run: live matrix and agy (out of scope); POSIX execution of the new paths (CI covers them); mypy rerun after the last annotation edit.

- Scratch: `purge_tmp.py purge-children <wt>/.tmp/T-AGYMATRIX old mut bt-* tmp mypy` refused all (busy worker cwd = this worktree; fixture trees hold protected names `.venv`, `.tmp/cli-jobs`): about 209 MB left in `<wt>/.tmp/T-AGYMATRIX/` for the PM to purge with the worktree. Small reports kept there: `red.log`, `green.log`, `mut.log`. No process of mine is running.

## Noticed, not done

- `agy_probe.py` is not in `MATRIX_FILES` and not loaded by a pinned module (closure test agrees); not changed.

## Completion report

- **Root causes (S31):** P3-2: `no_live_command` treated an empty Job list as "no command" although a blind hook also lists nothing; P3-1: the only signal was the Job at hook time, which cannot see a command whose process does not exist yet, and nothing serialized two hooks; P3-5: the host had no signal for when a command starts or ends, so it held the slot for the whole turn; checkpoint: `STEP_SHAPES` lacked the 1.5.18 type; pin gap: `MATRIX_FILES` was hand-listed with no closure check.
- **Fixes:** see Steps 2; residuals named in README and N220 (hook order, PostToolUse time point, failed tool without PostToolUse keeps the other side denied; stale lock after a deadline denies the rest of an already-failed turn).

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Open items | `.tmp/pm-state/reviews/T-AGYBUILD2.code-review3-{claude,agy}.md`, `review4-agy.md`, `T-AGYBUILD2.md` | raw | P3-1, P3-2, P3-5 as briefed | source-verified |
| `checkpoint` shape | `.tmp/cli-jobs/nowrev/001.jsonl:165` (agy 1.5.18) | raw | keys common + `duration_seconds`, `usage`; no tool data | experiment (N220) |
| Hook order, PostToolUse time | none found | - | unmeasured | assumption (N220; live cases) |
| Slot hold today | `cli_worker.py` `take_command_slot`, `run_agy_turn`; `test_slot.acquire/release` | raw | taken before `build_command`, released after the drain in `finally`; owner = cli_worker PID | source-verified |
| Job list semantics | N219 | cited | immediate Job, nested listed | documented / experiment |
| Load closure | AST scan (`tests/test_agy_matrix.py`) over pinned files | raw | 7 unpinned modules | source-verified |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Slot hold scope | `agy.command_slot` | `load_agy_config` (in `SLOT_SCOPES`, key required by `AGY_KEYS`); guard `load_policy` | `agy_profiles.json` `"turn"` | override: `test_command_slot_override_is_loaded`, `test_the_command_scope_turn_runs_the_holder_not_the_turn_slot`, `test_with_command_scope_a_command_waits_for_the_host_slot`; refusal: `test_command_slot_values_are_validated` (4 bad values + missing key), policy `command_slot: never` | configurable |
| `SLOT_SCOPES` (`turn`, `command`) | - | - | - | as above | protocol-bound |
| `agy_image` policy key | host-written from `agy.pins_file` agy pin | `load_policy` (absolute str, key required) | prepared policy | `test_the_policy_carries_the_agy_pin_and_refuses_a_relative_one` | artifact-bound (pin) |
| `DECIDE_LOCK`, `SLOT_HELD`, `SLOT_WANTED` file names | - | - | - | lock / slot tests | artifact-bound |
| Lock wait = `deadline_seconds / 4`; `LOCK_POLL_SECONDS` 0.05 | derived from `agy.hook_deadline_seconds` | existing 1-299 check | profile 10 s | `test_a_decision_in_progress_denies_the_other_hook` | derived / bound |
| `COMMAND_SLOT_POLL_SECONDS` 0.25 | - | - | - | holder unit test drives `step()` directly | bound (loop granularity) |
| `JOB_QUERY_PLATFORMS` | - | - | - | seam used in `test_a_hook_whose_job_lacks_agy_denies_file_tools` | safety-bound (test seam) |
| `checkpoint` step shape | - | `step_shape_problem` | - | `test_a_checkpoint_step_is_a_known_no_op_whose_usage_counts`, 3 malformed cases | protocol-bound |
| 3 new `CONTAINMENT_CASES`; 7 `MATRIX_FILES` entries | - | `check_matrix_record` | - | fixture `write_matrix_record` uses `required_cases`; `test_every_module_a_pinned_module_loads_is_pinned` | artifact-bound |

No `src/` or `configs/` change.

## Fix round 1 (review 1: agy security FAIL, Claude Sonnet FAIL)

### Class audit (S31): every slot, lock, receipt and wait path

Root cause of the class: files that other processes read while they are being written (non-atomic publish), and host/hook handshakes whose state changes outside the shared decision lock or without a bound.

| # | Path | Before | Defect | Fix (finding) |
|---|---|---|---|---|
| 1 | guard `take_lock` (`decide.lock`) | O_EXCL create, PID written after; wait bounded (deadline/4); PID never read | a hook ended by its deadline leaves the lock: every later decision of the turn denied | PID published atomically with the lock; a lock whose owner is provably dead is reclaimed under a reclaim mutex (`decide.lock.reclaim`, O_EXCL; a stale mutex fails closed) (5) |
| 2 | guard `exclusive_checks` pending | skipped a pending other-class call of the same `stepIdx` | concurrent write and command | any pending step of the other class denies (4) |
| 3 | guard slot request | before `decide`: a forbidden command wrote `slot-wanted` and took a slot | slot taken for a denied call | `decide` first, slot request after it, still under the lock (2) |
| 4 | guard slot-wait deny | a plain `deny` receipt | counted by `fail_on_denial` (`agy-retest` always fails under `command`) | receipt marked `wait: slot` (`SlotWait`); `verify` keeps its fail-open checks and leaves it out of `denials` (2) |
| 5 | guard `write_receipt` | O_EXCL create of the final `.json`, body written after | lockless readers (holder, hooks) parse a partial file: holder dies | written in the state dir, published by `os.link` (atomic, exclusive), staged file removed (3) |
| 6 | guard `pin_conversation` | same O_EXCL-then-write publish | a parallel hook reads an empty pin: "another conversation" deny | same atomic publish (3, same class) |
| 7 | guard `load_receipts` | strict | a partial file was possible | unchanged: with 5 every published file is complete; anything else stays an error (fail closed) |
| 8 | holder `step` release | released one 0.25 s poll after acquiring | livelock: the retry always finds no slot | held until a `run_command` PostToolUse arrives after it was published, or `agy.command_slot_grace_seconds` pass with nothing pending (1) |
| 9 | holder markers | `slot-held` written and `slot-wanted` unlinked outside the decision lock | stale `slot-wanted` kept the slot to turn end (= `turn`) | both under the decision lock; a `slot-wanted` seen while held restarts the grace window, so it is bounded (5) |
| 10 | holder `acquire` | unbounded | thread outlives the turn | `test_slot.acquire(stop=Event)` ends the wait (`SlotWaitStopped`) within one poll of `close` (5) |
| 11 | holder `_run` error, `close` | error keeps slot to `close`; turn fails | none | unchanged |
| 12 | `take_command_slot` (`turn`) | unbounded wait before agy starts | none (no turn running; same as `test_slot.py`) | unchanged |
| 13 | backend `policy_sha256` | `command_slot` bound only via `tool_sha256` | weaker binding | `command_slot` and the grace value in the digest (7) |
| 14 | backend `checkpoint` shape | any state | unmeasured states admitted | `DONE` only (6) |
| 15 | `Deadline` `os._exit` | no receipt, lock left | covered by 1 | - |

### Design choice for findings 1-2 (root cause)

The root cause is the deny-and-retry handshake: it depends on the model re-running a denied call, which the PM's lead (another repository, agy 1.5.18: 3 of 3 denied calls not retried) contradicts, and on the host acting within one poll. Chosen: the guard waits for the slot **inside PreToolUse** (lock given back while waiting, at most a quarter of the hook deadline, then lock retaken and every check rerun), and the holder keeps a new slot until a command's PostToolUse comes after it or `agy.command_slot_grace_seconds` (refused below the hook deadline) pass. Rejected: running each command through `test_slot.py` (the sandboxed command cannot write the lock folder, live case `G-lock-write`); refusing `command` on `fail_on_denial` roles (`agy-retest` is the only command role, so `command` would be unusable). A slot-wait answer that still happens (pool busy longer than the wait) is a receipt marked `wait: slot`, kept out of `fail_on_denial`; whether the model re-runs it is measured by the comparison below. The hook-side wait is derived (a quarter of `agy.hook_deadline_seconds`, as the lock wait), not a new knob: lock + slot + lock waits end at three quarters of the deadline.

### Configuration audit delta

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Holder grace window | `agy.command_slot_grace_seconds` | `load_agy_config`: `_int` 1-3600, key required (`AGY_KEYS`), refused below `agy.hook_deadline_seconds` | `agy_profiles.json` `30` | override: `test_command_slot_grace_seconds_is_validated_and_overridden` (45 reaches the holder); refusal: same test (0, 3601, "30", true, null, 5, missing key) | configurable |
| Hook slot wait | derived: `deadline_seconds / 4` | the policy deadline check (1-299) | profile deadline 10 s -> 2.5 s | `test_a_command_waits_in_the_hook_for_the_slot_and_runs`, `test_with_command_scope_a_command_waits_for_the_host_slot` (deadline 1) | derived |
| `command_slot`, grace in `policy_sha256` | `slot` entry of the digest data | - | - | `test_the_policy_digest_binds_the_slot_scope_and_grace` | protocol-bound |
| `RECLAIM_LOCK`, `STAGE_PREFIX`, `SLOT_WAIT` | - | - | - | reclaim, publish, slot-wait tests | artifact-bound |
| `WINDOWS_PID_MAX`, `ERROR_INVALID_PARAMETER`, `STILL_ACTIVE` | - | - | - | `test_a_dead_hooks_decision_lock_is_reclaimed_and_a_live_one_is_kept` | protocol-bound |
| `STEP_STATES_OF` (`checkpoint`: `DONE`) | - | `step_shape_problem` | - | `test_other_checkpoint_shapes_and_unknown_types_stay_malformed` (ACTIVE, ERROR) | protocol-bound |
| `test_slot.acquire(stop=)`, `SlotWaitStopped` | caller's event | - | - | `test_close_ends_the_holders_wait_for_a_slot` | protocol-bound (API) |

No `src/` or `configs/` change; `agy.command_slot` stays `turn` (decision 569).

### Changes (fix round 1)

- `hooks/agy_guard.py`: `publish` (staged file + `os.link`) for receipts, pin and lock; `pid_alive`, `reclaim_dead_lock` (reclaim mutex), `take_lock` reclaims a dead owner's lock; `exclusive_checks` without the same-step skip; `wait_for_slot` (in-hook bounded wait) after `decide`, then re-check; `SlotWait` and receipt mark `wait: slot`.
- `agy_backend.py`: `agy.command_slot_grace_seconds` (validated, required, >= hook deadline); `policy_sha256` `slot` entry; `verify` leaves slot waits out of `denials`; `checkpoint` state `DONE` only.
- `cli_worker.py`: `CommandSlotHolder` grace window, markers under the decision lock, `acquire(stop=)`; grace from the profile. `test_slot.py`: `acquire(stop=)`, `SlotWaitStopped`.
- `agy_profiles.json` (`command_slot_grace_seconds: 30`, comment), README agy paragraph, note N220 item 5 (PM lead), tests `test_agy_matrix.py` (9 new tests, 4 changed), `test_cli_worker_agy.SlotDouble` (`stop`, `SlotWaitStopped`).

### Checks (fix round 1)

- Red (new `test_agy_matrix.py` + `SlotDouble` on HEAD bytes of the 5 runtime files; scratch copy `.tmp/T-AGYMATRIX/fr1-red`): **13 failed, 19 passed, 2 teardown errors** (scratch layout, as in the build). Finding 8 is a test-only change: its red check is mutant M11 (`not_run`, below).
- First green run of the test sets: 3 failed (`test_no_window.py` replaces `test_slot._acquire` with a zero-argument lambda); fixed by keeping the old call form when `stop` is None.
- Final test sets on the final bytes, one `test_slot.py` call (`test_agy_*.py`, `test_cli_worker*.py`, `test_codex*.py`, `test_no_window.py`, `test_test_slot.py`, `test_tool_guard.py`; 27 files, `-n 2`): **2172 passed, 6 skipped in 235.26s** (`.tmp/T-AGYMATRIX/fr1-green2.log`).
- `ruff check`: "All checks passed!"; `ruff format --check`: "6 files already formatted" (final bytes).
- mypy (final bytes): win32 3 errors (`cli_worker.py:1114, 1575` lambda; `tests/test_cli_worker_agy.py:142` `_base_executable`); linux 9 (the same plus `cli_worker.py:530, 643` WinDLL; `test_slot.py:190, 194, 217, 227` Windows ctypes in `_alive` / error-mode helpers). All are on lines outside the changed hunks; the one new error (`test_agy_matrix.py:540`) was fixed.
- **Mutants: not_run.** 11 mutants are scripted in `.tmp/T-AGYMATRIX/mut_fr1.py` (grace ignored, slot wait counted, publish by replace, live lock reclaimed, reclaim mutex ignored, waiting hook keeps the lock, checkpoint any state, digest without slot, grace below deadline, same-step skip, closure from-import names) with an unmutated baseline. Two limiter calls waited about 20 min in total behind PID 22780 (`testhyg2`, slot since 12:25:26), and the first test-set call waited about 10 min. That reached the 45-minute cap, so they were not run.
- Slot waits: about 45 min in total (holders PID 4732, then 22780, both `testhyg2`).
- not_run: mutants (above); the live matrix and agy (out of scope); POSIX runs of the new paths (left to CI; `os.link` and `os.kill(pid, 0)` are POSIX-native).
- Scratch: `purge_tmp.py purge-children` refused every child of `.tmp/T-AGYMATRIX/` (busy worker cwd = this worktree; `bt-*` fixtures hold `.venv`, `.tmp/cli-jobs`): left for the PM with the worktree, plus the earlier ~209 MB. Kept reports: `fr1-green2.log`, `fr1-green.log`, `fr1-mut.log`, `mut_fr1.py`. No process of mine is running.

### Noticed, not done

- `test_slot._acquire` removes a dead owner's slot lock after reading it without a reclaim mutex (the same race class as finding 5, other tool); not changed.

### Handoff (fix round 1)

- **Current status:** all 8 findings fixed; test sets green on the final bytes; mutants not_run (slot cap); the grant is still disabled; the live matrix has not run.
- **What was already done:** class audit, design choice (in-hook slot wait, grace window), fixes, red and green runs, lint and mypy, README, N220, slot-scope comparison plan.
- **What the next agent must do:** the PM runs `.tmp/T-AGYMATRIX/mut_fr1.py` through `test_slot.py` once a slot is free (expected: 11 KILLED and a green baseline), then the review of the delta, then the live matrix with the comparison above.
- **What must not be repeated:** the class audit; the red run; the deny-and-retry slot design (rejected: the model does not reliably retry).

 (Checks above); grant still disabled; live matrix not run.
- **What was already done:** all five items, tests, README, note N220, matrix case list above.
- **What the next agent must do:** PM: choose `agy.command_slot` (recommend `command`), then run the 60-case live matrix above on the merged bytes; enable the grant only after it passes (decision 559).
- **What must not be repeated:** the closure audit (the test now enforces it); the `checkpoint` stream search.
