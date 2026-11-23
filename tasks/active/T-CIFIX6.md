# T-CIFIX6: Linux-only CI failures on `986c46d` (run 45247214671)

Kind: code. R-IDs: R-031, R-040. Decisions 75, 76, 429, 432, 456. Base: main `99166e7`.

## Observed (CI run 45247214671, ubuntu-latest, Python 3.11 and 3.12 identical; both windows-latest jobs passed)

Source: `gh run view 45247214671 --log-failed`, PM copy `.tmp/pm-state/ci-45247214671-failed.log` in the main checkout.

| # | Job | Test | Failure |
|---|---|---|---|
| F1 | data | `tests/gpu_pass/test_fix7_children.py::test_r7_2_the_vram_report_names_the_probe_not_seen_to_exit` | `assert -9 is None`, where `-9 = FaultPopen.poll()` (the probe was really killed) |
| F2 | data | `tests/gpu_pass/test_fix7_children.py::test_r7_2_a_terminal_in_the_reap_is_ranked_and_never_dropped_behind_the_kill_error` | `'PermissionError: probe kill refused'` missing from the record (`raised while cleaning up after: OSError: OSError: probe pipe failed ... exit unknown, signal settled, stdout=closed ..., stderr=closed ...`) |
| F3 | data | `tests/gpu_pass/test_fix8_helpers.py::test_r8_1_a_terminal_in_the_last_exit_read_is_ranked_and_the_probe_stays_owned` | `'SystemExit: 9'` and `'PermissionError: probe kill refused'` missing (`ending the VRAM probe failed: KeyboardInterrupt: ...`) |
| F4 | pipeline | `tests/stages/test_index_and_resume.py::test_no_index_is_written_when_a_shard_fails` | xdist `[gw0] node down: keyboard-interrupt`, "worker 'gw0' crashed" |

Data job totals: 3 failed, 924 passed, 19 skipped. Pipeline job: 1 failed, 241 passed (3.12) and 245 passed (3.11).

PM lead (assumption, not verified): on Linux the kill goes through `signal.pidfd_send_signal` (`src/curation/cancel.py:438-439`), so a test that injects a fault on `Popen.kill`/`poll` may never see it there, while Windows takes the `Popen` path. F4 shows a real `KeyboardInterrupt` reaching the pytest worker process on Linux: check whether any teardown or cancel path signals the own process, its group or the main thread (`cancel.py:109-129`, `:753`, `review/process.py:284,338`).

## Local test record (Windows, `986c46d`)

Group suite: 11,385 passed, 39 skipped, 1 failed (`experiments/aesthetic/test_head_binding.py` flake), 1 error (moto `storage-` leak). These four tests pass on Windows.

## Worker sections

(root cause per failure, fix, tests, audit, handoff labels: written by the worker below)

### Root cause (written before any fix; source of `99166e7`, CI log `.tmp/pm-state/ci-45247214671-failed.log`)

**F1-F3: the test fault models only the win32 kill path (test defect, not product).** Source-verified:
- The VRAM probe is a standalone custody child: `src/curation/external.py:149-167` (`children.starting(..., standalone=True)`, `slot.adopt(proc)`) -> `cancel.Child.capture` (`src/curation/cancel.py:474-478`) opens a pidfd on Linux for any `Popen` instance, `FaultPopen` included.
- `Child._signal` (`cancel.py:438-441`) then kills with `signal.pidfd_send_signal(self._pidfd, SIGKILL)` on Linux and calls `self.handle.kill()` only elsewhere. The tests inject `PermissionError("probe kill refused")` on `FaultPopen.kill`, which Linux never calls: the kill really succeeds.
- Log evidence: F1 `assert -9 is None`, `-9 = FaultPopen.poll()` (log line 80): the child died of SIGKILL. F2/F3: the notes hold the pipe and terminal diagnostics but no `PermissionError` (lines 112, 167); F3's pytest explanation shows both operands of the `and`, so `SystemExit: 9` was present and only the kill error was missing. One cause for all three.
- Product on Linux records a kill error the same way (`cancel.py:442-459` catches `BaseException` from either branch): no dropped error. Stdlib check (installed 3.12.10 `Lib/subprocess.py:2176-2216`): POSIX `Popen.kill` -> `send_signal` -> `os.kill(pid, sig)`, never `pidfd_send_signal`, so a test patch of `signal.pidfd_send_signal` cannot affect the test cleanup `REAL_POPEN.kill`.
- Sibling: `test_r7_2_a_probe_that_survives_its_kill_never_stalls_the_caller_behind_a_pipe_close` (fix7:81) has the same fault and passes on Linux only through its `"signal pending" or ...` branch, without exercising the refused kill.

**F4: a pass-internal stop is reported as a cooperative cancellation, which is a `KeyboardInterrupt` (product defect, P1).** Source-verified; no signal is involved:
- `cancel.Cancelled` subclasses `KeyboardInterrupt` (`cancel.py:68`). pytest re-raises a `KeyboardInterrupt` from a test call and ends the session as interrupted; xdist reports exit status 2 as `node down: keyboard-interrupt` (log line 523, 687). This is the only thing that reaches the worker: no `os.kill`/`killpg`/`raise_signal`/`interrupt_main` exists on the decode path (grep of `src/`), and no test under `tests/stages` sends SIGINT.
- Path: consumer A's `read_and_hash` raises `RuntimeError("disk on fire")` -> `fail` (`src/curation/decode/run.py:285-290`) stops the pass `StopClock` first. Consumer B, waiting in `Completion._wait(consuming=True)` (`src/curation/storage/completion.py:84-86`), sees `clock.cutoff is not None` and raises `Cancelled("stopped while waiting for ...")`, although no stop was recorded (`cancel.first_stop()` is None). `Teardown.resolve` (`teardown.py:775-778`) ranks the first terminal above every error, so the pass raises `Cancelled` instead of the `RuntimeError`: the test's `pytest.raises(RuntimeError)` lets it through.
- Linux-only by timing, not by a platform branch: it needs B to be inside a consuming wait when A stops the clock (two consumers, `prefetch_shards`). The Windows runs finished B's wait first; both Linux jobs hit it. Also `fail` appends after stopping, so B's error can even precede A's in `errors`.
- Same class audited: `vlm/stage.py:1000` stops its clock only on `close` (cleanup, no competing error ranking change needed). `review/process.py:284,338` kill a child's own process group (`os.killpg(self._pgid|pid, SIGKILL)`, the child's group from `start_new_session`), never group 0 or the own pid. `cancel.py:753` only ignores SIGINT. No self-signalling found.

### Fix

- **F4 (product)** `src/curation/storage/completion.py` `_wait`: a consuming wait raises `Cancelled` only for a recorded stop (`cancel.first_stop()`); a stop of the owner's `StopClock` alone raises `Unsettled("<name> abandoned: its owner stopped after a failure")` (an ordinary `StorageError`), still after `discard()`. `src/curation/decode/run.py` `fail`: the projected error is appended before the clock and `stop` are set (in `finally`), so an error the stop induces in another thread always lists after its cause and `Teardown.resolve` (no terminal) picks the cause. Behaviour under a real stop (press or `cancel.request`) is unchanged.
- **F1-F3 and sibling (test)** `tests/gpu_pass/probe_fixture.py` `refuse_custody_kill(monkeypatch, error)`: on Linux it patches `signal.pidfd_send_signal` (the arm `Child._signal` takes) to raise the same error; no-op elsewhere. Called next to the `kill` fault in fix7 `test_r7_2_a_probe_that_survives_its_kill_...`, `test_r7_2_the_vram_report_names_...`, `test_r7_2_a_terminal_in_the_reap_...` and fix8 `test_r8_1_a_terminal_in_the_last_exit_read_...`. No assertion changed, no skip.
- New `tests/storage/test_cifix6_completion.py`: a clock-only stop raises `Unsettled` (not a `KeyboardInterrupt`), discards the completion and loses to the cause in `Teardown.resolve`; a recorded stop still raises `Cancelled`.

### Checks (Windows, worktree bytes)

- Memory before tests: free RAM 14.8 GB, free commit 22.9 GB. Import origin: worktree `src/curation`.
- Suites once (`-n 2`, through `test_slot.py`): `tests/storage` 671 passed, 4 skipped; `tests/stages` 362 passed, 1 skipped (a first run failed 4 tests only because my basetemp made a 260-char path: `StorageKeyError ... over the Windows limit of 259`; rerun with a short basetemp green); fix7 12 passed; fix8 15 passed; `tests/vlm` 922 passed, 1 skipped.
- 10x loop (`.tmp/cifix6/run.sh`), each CI tree its own session: gpu_pass 27 passed x10; storage+stages 26 passed x10.
- Mutants (`.tmp/cifix6/mutants.py`, scratch copy of `src/`, `-o pythonpath=` override): M1 clock stop raises `Cancelled` again (the base behaviour) KILLED; M2 clock-only branch dropped KILLED; M3 recorded stop not `Cancelled` KILLED; M4 abandon without discard KILLED (after adding the discard assertion; it survived first).
- `ruff check`: `All checks passed!`; `ruff format --check`: `6 files already formatted` (and `1 file already formatted` after the last edit); `mypy --platform win32` and `--platform linux`: `Success: no issues found in 6 source files`.
- `not_run`: config sweep and `test_config_key_effect.py` (no `configs/` key changed); digest-pin suites (no pinned digest input changed); a mutant of the `fail` ordering in `decode/run.py` (no deterministic test orders two consumer failures; covered only by reasoning and the Linux CI test).

**Only Linux CI can prove:** the `refuse_custody_kill` arm in the four gpu_pass tests above (no pidfd on win32), and `tests/stages/test_index_and_resume.py::test_no_index_is_written_when_a_shard_fails` under the Linux timing that exposed F4.

### Configuration audit

No profile value, `configs/` key or default added or changed. Retained literals in the changed path: the `Unsettled` message text (`protocol-bound`: diagnostic wording); `INTERVAL_S`, `WAIT_S` in the new test (`test-only`). No row is missing.

### Noticed, not done

- With gpu_pass and stages test files in one `-n 2` session, `test_fix8_helpers.py::test_r8_3_contending_observers_do_not_dispatch_another_close` failed every time (`(row,) = timing.unsettled()`: more than one row, a cross-test leak of the process-global `timing` registry). Not CI's grouping (each tree is its own session), passes serially and per tree; not shown to come from this change (whose Windows test edits are no-ops). Not bisected.
- Scratch removed: the deleted basetemps held directory links that `tests/storage/test_storage_owned_names.py` creates (`alias`, `view`); their targets are siblings inside the same basetemp root.

### Handoff

- **Current status:** fixes and tests written, all local checks green; not committed; Linux arms unproven until CI.
- **What was already done:** root cause F1-F4 with source and log lines; product fix for F4, test fix for F1-F3 plus one sibling; new F4 unit tests; suites, 10x loop, 4 mutants, ruff, format, mypy (both platforms).
- **What the next agent must do:** review the delta; the PM commits and runs CI on both platforms to prove the Linux arms; decide whether the `timing.unsettled` cross-test leak needs a task.
- **What must not be repeated:** do not re-derive the root cause; do not run mutants without `-o pythonpath=<scratch src>` (pyproject `pythonpath = ["src"]` wins over `PYTHONPATH`); keep basetemps short on Windows (259-char limit).

## Fix round 1 (QA feedback: Codex P2 CIFIX6-RV1, `.tmp/cifix6-rv/review.md`)

### Root cause (written before the fix; bytes of `c4f60a6`)

- `c4f60a6` moved `projected = _decode_failure(exc)` ahead of `stop_clock.stop()` and `stop.set()` in `decode/run.py` `fail`, so that the cause is listed before the error the stop induces. `_decode_failure` -> `storage.pool.detached_failure` (`storage/pool.py:107-141`) calls `str(exc)` at `:124`: code of the received class runs. A rendering that blocks now delays the stop signal without bound. `_pace` (`run.py:490-501`) waits with no deadline until `stop` is set, and sibling consumers keep taking plans. The bounded teardown (`stop_clock.stop()` sets the cutoff `wait_threads` uses, `run.py:386-400`) never starts. On base `99166e7` the stop came first: the pass ended at the cutoff with `PoolError(... unsettled decode producers ...)` in 0.516 s; on `c4f60a6` it was still running after 2 s (reviewer probe).
- The class: any exception callback (`__str__`, `__repr__`, `__class__`, `__instancecheck__`) evaluated before a stop or completion is signalled. Audit of the diff and `completion.py`: `run.py` `fail` (defect, fixed). `completion.py` `_wait`, both branches: they render nothing (`self.name` is a project string), no change needed. `completion.py` `Completion.fail` renders (`detached_failure`) before `finished` is published. This was already the case on base and is outside this diff. Its waiter is bounded by its own `deadline` and the owner clock cutoff (`_wait` limits), and the stop is signalled by the owner, not by `Completion.fail`. Not changed: noted below.

### Fix

- `src/curation/decode/run.py` `fail`: under `lock` it reserves the error's slot with `teardown.trusted_failure([exc], ...)`. That gives the rank from the MRO through the trusted accessors (`_is`, `type`, the built-in `SystemExit.code` descriptor) and runs no code of the received class. Then, in `finally`, it calls `stop_clock.stop()` and `stop.set()` at once. After that, `_decode_failure(exc)` renders inside the bounded teardown (the same position as on base) and replaces the placeholder under `lock`, unless teardown has already taken the errors. Teardown sets `resolved` and copies `errors` under `lock` before `seq.resolve(collected)`, so a late projection never changes a resolved list. F4 is kept: the cause's slot exists before any stop, so an error the stop induces always lists after it. In the normal case the slot holds the exact projected type (the F4 test still gets `RuntimeError: disk on fire`). If the rendering never returns, the pass ends at the cutoff: the placeholder is the headline, with the `PoolError(... unsettled decode producers ...)` as its note.
- New `tests/stages/test_cifix6_bounded_fail.py`, from the reviewer's probe: `teardown_timeout_s` 0.5, a `shard_writer` failure whose `__str__` blocks; the pass must return within 2.0 s, with a non-interrupt error naming the unsettled teardown.

### Checks (Windows, worktree bytes on top of `c4f60a6`)

- Memory before tests: free RAM 14.5 GB, free commit 22.0 GB (12.8 / 15.1 GB at the loop, which ran beside the suite run).
- Once, `-n 2` through `test_slot.py`: `tests/stages tests/export tests/concepts tests/cli` (every test tree that imports `curation.decode.run`; `tests/decode/` does not exist): `1247 passed, 2 skipped, 2 warnings`.
- 10x loop (`.tmp/cifix6/run1.sh loop`): `test_cifix6_bounded_fail.py`, `test_index_and_resume.py` and `test_cifix6_completion.py`: 27 passed, 10 out of 10 runs.
- Mutants (`.tmp/cifix6/mutants1.py`, scratch copy of `src/`, 0.004 GB, `-o pythonpath=<scratch src>`): M0 `run.py` of `c4f60a6` KILLED (the new test fails before the fix); M1 placeholder renders (projection before the stop) KILLED; M2 projection never replaces the placeholder KILLED (F4 test: exact `RuntimeError`); M3 `stop.set()` after the projection KILLED.
- `ruff check`: `All checks passed!`; `ruff format --check`: `2 files already formatted`; `mypy --platform win32` then `--platform linux`: `Success: no issues found in 2 source files`.
- `not_run`: config sweep and `test_config_key_effect.py` (no `configs/` key changed); digest-pin suites (no pinned input changed); gpu_pass files (not touched this round). Not mutated: dropping the `resolved` guard. A late projection after teardown is not observable by a bounded test without a hook inside `resolve`.

### Configuration audit (round 1)

No profile value, `configs/` key or default added or changed; the bound is the existing `runtime.teardown_timeout_s`. Retained literals: the placeholder text `"decode failure (diagnostic pending)"` (`protocol-bound`: diagnostic wording); `TEARDOWN_S`, `RETURN_S`, `WAIT_S` in the new test (`test-only`).

### Noticed, not done (round 1)

- `storage/completion.py` `Completion.fail` renders (`detached_failure`) before publishing `finished`. This is the case on base too, and the waiter is bounded by its own deadline and the owner's cutoff. Out of this diff's class (it signals no stop).
- The `test_r8_3` `timing.unsettled` leak (P3, pre-existing) was left untouched as the brief asked.

### Handoff (round 1)

- **Current status:** P2 CIFIX6-RV1 fixed and tested locally; not committed; the Linux arms still need CI.
- **What was already done:** root cause; callback-free slot before the stop, rendering after it; regression test that fails on `c4f60a6`; importer suites, 10x loop, 4 mutants, ruff, format, mypy.
- **What the next agent must do:** re-review the delta `c4f60a6..` (`decode/run.py`, `tests/stages/test_cifix6_bounded_fail.py`); the PM commits and runs CI on both platforms.
- **What must not be repeated:** never call an exception's rendering (`str`, `repr`, `detached_failure`) before a stop is signalled; reserve with `trusted_failure`.

## Fix round 2 (QA feedback: Codex P2 CIFIX6-RV3, `.tmp/cifix6-rv/review.md` "Re-review 1")

### Root cause (written before the fix; bytes of `00cc0ab`)

- The reservation `trusted_failure([exc], ...)` (`teardown.py:281-290`) classifies only the outer exception by its MRO and returns `Diagnostic(type(exc), BaseException, kind, (what,), ...).fallback()`. It never walks `__cause__`/`__context__`, keeps no argument, no exact type and no cause, and an ordinary kind becomes a plain `Exception`. The bounded owners of T-030PP already collect more without foreign code: `terminal_in` (`teardown.py:395-458`, links read through the `BaseException` descriptors `_context`/`_cause`, rank through `_is(type(...))`) and `snapshot`/`Diagnostic` (`teardown.py:221-259`: MRO, `args` descriptor, primitives only, exact-`str` notes, OS fields). So when the projection is still blocked at the cutoff, (a) a genuine `KeyboardInterrupt`/`SystemExit` hidden in the chain of an ordinary error is reported as an ordinary `Exception`, losing terminal priority (`Teardown.resolve` ranks only what it receives), and (b) an exact `RuntimeError` loses its type, primitive message and cause types.
- Where the foreign code ran in the probe: `detached_failure` (`storage/pool.py:111`) calls `isinstance(exc, SystemExit)` on the hidden interrupt. `isinstance` falls back to the instance's `__class__` attribute, which a received class can override (the probe's blocking property). `terminal_in` itself ran no foreign code (it uses `type()`, the descriptors and `id()`).
- Projection-failure probe: when `_decode_failure` raised inside `fail`, the error left `fail`, the outer `leased_*` handler called `fail` again with it, and only generic placeholders stayed listed.

### Fix (round 2)

- `src/curation/storage/pool.py` `reserved_failure(exc, preserve)`, next to `detached_failure`, reuses only the trusted T-030PP primitives of `teardown.py`:
  - **Rank:** `terminal_in`, with the same choice rule as `detached_failure:108-110`: a hidden genuine terminal wins, else a hidden marker under a non-genuine outer.
  - **Record:** `snapshot` (MRO, `args` descriptor, primitives; a non-primitive argument becomes `<Type>`) and `Diagnostic._builtin_text` (built-in `__str__` of a built-in base over primitive arguments).
  - **Exit code and notes:** `detached_exit` and the trusted `add_note`.
  - **Chain walk:** the `_cause`/`_context` descriptors, cycle-guarded by `id`, at most `_GROUP_DEPTH` nodes, each rendered with `detached_describe`, which is total.
  - **Result types:**
    - `SystemExit(code)`; `Cancelled`; `KeyboardInterrupt()`; `RecordedInterrupt(text)` for another `BaseException`.
    - The exact ordinary type when it is one `detached_failure` keeps (`preserve` + the built-in list), with message and notes.
    - Else `StorageError("Type: message")`.
    - Linked exceptions become notes: `hidden by: <outer>`, `linked: <type: text>`.
  - **No received object reaches the result:** a received class is never instantiated (`rebuild` is not used), and no raw reference is kept.
- **Decision 432 limit:** no Python-level code of a received class runs in these primitives. `type()`, `id()`, the `BaseException`/`type` descriptors and built-in `dict`/`tuple` iteration do not dispatch to the received class (`teardown.py:63-80`, `90-111`, `221-259`, `395-458`). `sys.exception()` is a built-in read. No residual case is known. The bounded return still comes first: the stop is signalled in `finally` even if `reserved_failure` raises.
- `src/curation/decode/run.py` `fail`:
  - The reservation is `reserved_failure(exc, _PRESERVED)`; `_PRESERVED` is now shared with `_decode_failure`.
  - A projection that raises is caught after the stop. Its trusted text becomes a `projection failed:` note on the same slot, and a genuine terminal raised by the rendering gets its own reserved slot. Nothing leaves `fail`, so no second generic failure is collected.
  - A successful projection still replaces the slot, so the F4 test still sees the exact `RuntimeError("disk on fire")`.
- `tests/stages/test_cifix6_bounded_fail.py`: the RV1 test now also names the type, plus the three reviewer probes as tests:
  - hidden `KeyboardInterrupt` behind a blocking `__class__`: bounded return, `KeyboardInterrupt`, `hidden by: RuntimeError: ...`;
  - `RuntimeError` with a blocking argument and a `ValueError` cause: bounded return, exact `RuntimeError("<BlockingArgument>")`, `linked: ValueError: bad shard header`;
  - a `__class__` that raises: `StorageError: BrokenClassError: open failed` with a `projection failed: OSError: ...` note and no second `stage:` failure.

### Checks (round 2, Windows, worktree bytes on top of `00cc0ab`)

- Memory before tests: free RAM 14.9-16.0 GB, free commit 23.3-26.0 GB. The test-slot limit was 1, so the runs queued one after another.
- Once, `-n 2`, short basetemp `.tmp/c6/s`: `tests/stages tests/export tests/concepts tests/cli tests/storage` (importers of `curation.decode.run` and `curation.storage.pool`; `curation.teardown` is not changed): `1921 passed, 6 skipped, 2 warnings`. No 259-character failures.
- 10x loop: `test_cifix6_bounded_fail.py` (4), `test_index_and_resume.py` (F4 test included) and `test_cifix6_completion.py`: 30 passed, 10 out of 10 runs.
- Mutants (`.tmp/cifix6/mutants2.py`, scratch copy of `src/`, 0.004 GB, `-o pythonpath=<scratch src>`):
  - M0 `run.py` of `00cc0ab`: KILLED. The three new probe tests fail before the fix.
  - M1 hidden terminal ignored: KILLED.
  - M2 exact type dropped: KILLED.
  - M3 failed projection re-raised: KILLED, after adding the `stage: ` assertion; it survived first.
  - M4 chain not walked: KILLED.
- `ruff check`: `All checks passed!`; `ruff format --check`: `3 files already formatted` (after `ruff format` fixed the line wrapping of 2 files); `mypy --platform win32` then `--platform linux`: `Success: no issues found in 3 source files`.
- `not_run`: config sweep and `test_config_key_effect.py` (no `configs/` key changed); digest-pin suites (no pinned input changed); gpu_pass files (not touched); native Linux (CI only).

### Configuration audit (round 2)

No profile value, `configs/` key or default added or changed; the bound stays `runtime.teardown_timeout_s`. Retained literals:

| Literal | Class |
|---|---|
| `reserved_failure` labels `hidden by`, `linked`, `projection failed`, `diagnostic unavailable` | protocol-bound: diagnostic wording |
| chain walk limit, reuses `_GROUP_DEPTH` = 8 | protocol-bound: bounded record, an existing constant |
| `TEARDOWN_S`, `RETURN_S`, `WAIT_S`, `UNSETTLED` in the test | test-only |

### Noticed, not done (round 2)

- `reserved_failure` reads the private `Diagnostic._builtin_text` and the private `teardown` accessors (`_cause`, `_context`, `_GROUP_DEPTH`) across modules. A public name in `teardown.py` would be cleaner, but it widens the change to `teardown` and its test sets.
- Scratch cleanup: the removed basetemps held test-made links (`view`, `x`) created inside each test's own `tmp_path`. They were removed by the same `rm -rf` that listed them, so their targets were not inspected first. `git status` shows no tracked deletion afterwards. GNU `rm` unlinks a link without following it; that it does the same for MSYS junctions is an assumption.

### Handoff (round 2)

- **Current status:** RV3 fixed and tested locally; not committed; Linux arms still need CI.
- **What was already done:** root cause; `reserved_failure` from the trusted primitives; projection failures kept on the slot; three probe tests that fail on `00cc0ab`; importer suites, 10x loop, 5 mutants, ruff, format, mypy.
- **What the next agent must do:** re-review the delta `00cc0ab..` (`storage/pool.py`, `decode/run.py`, `tests/stages/test_cifix6_bounded_fail.py`); the PM commits and runs CI on both platforms.
- **What must not be repeated:** never use `isinstance`, `str`, `copy_diagnostic`/`rebuild` on a received exception before the stop; keep the reservation built from `terminal_in` + `snapshot` only.

## Fix round 3 (QA feedback: Codex P2 CIFIX6-RV4, P3 CIFIX6-RV5, `.tmp/cifix6-rv/review.md` "Re-review 2")

### Root cause (written before the fix; bytes of `5efe9cb`); PM root cause confirmed

- At this call site two sources of truth decide the slot. One is the trusted reservation (`reserved_failure`, `storage/pool.py:155-215`). The other is the untrusted projection (`_decode_failure` -> `detached_failure`, `pool.py:120-150`), whose `isinstance(exc, SystemExit|cancel.Cancelled|KeyboardInterrupt)` (`:124`, `:132`, `:134`) reads the received instance's overridable `__class__`.
  - `run.py:322` lets a completed projection replace the slot with whatever type it built. A `__class__` returning `KeyboardInterrupt` makes `detached_failure:134-135` manufacture `KeyboardInterrupt()`, which overwrites the reserved ordinary `StorageError` (variant `projection_impersonation`).
  - `run.py:317-318` appends a new slot for a genuine-looking exception that the projection raised. A `__class__` that raises `SystemExit(0)` adds a `SystemExit(0)` that `Teardown.resolve` (`teardown.py:775-778`) promotes over the ordinary cause (variant `projection_exit`).
- RV5: `reserved_failure` has no `ReadOnlyError` case, which `detached_failure:130-131` has; `ReadOnlyError(operation, key, backend)` (`storage/errors.py:33-44`) keeps its three fields as instance attributes, which `snapshot` keeps as trusted primitive `attrs`.
- **Invariant:** the trusted reservation alone decides a failure slot's rank, terminal identity, exit code and exception type. A projection may only replace it with a record of the same type (and the same exit code), and anything the projection raises or disagrees on becomes a note on that slot.

### Fix (round 3)

- `src/curation/decode/run.py` `fail`:
  - The reservation is kept as `reserved`.
  - A projection that raises (any `BaseException`) becomes `projection failed: <trusted text>` on the reserved slot; the slot is never re-raised and never followed by a new slot (the `is_genuine` extra slot of round 2 is removed).
  - A completed projection replaces the slot only when `same_record(projected, reserved)`, and then carries over the reservation's chain notes. Otherwise it is a `projection disagreed: <trusted text>` note.
  - A genuine terminal, direct or hidden (RV3), keeps priority because the reservation ranks it.
- `src/curation/storage/pool.py`:
  - `same_record`: same exact type and, for `SystemExit`, the same code through `detached_exit`. Both operands are built by this module from built-in or project types, so no received code runs.
  - `reserved_failure` now has the `ReadOnlyError` case. It rebuilds `ReadOnlyError(operation, key, backend)` from the exact-`str` fields `snapshot` kept in `attrs`, plus its notes, matching `detached_failure:130-131` (RV5).
- Tests (`tests/stages/test_cifix6_bounded_fail.py`), each failing on `5efe9cb`:
  - `projection_exit`: `__class__` raises `SystemExit(0)` -> `StorageError: ExitDiagnostic: ...` with a `projection failed: SystemExit` note and no `stage:` slot.
  - `projection_impersonation`: `__class__` returns `KeyboardInterrupt` -> `StorageError: ImpersonatingDiagnostic: ...` with a `projection disagreed: KeyboardInterrupt` note.
  - `ReadOnlyError` parity: reservation and projection are both `ReadOnlyError`, with equal fields and text, and `same_record`.

### Checks (round 3, Windows, worktree bytes on top of `5efe9cb`)

- Memory before tests: free RAM 14.5-15.1 GB, free commit 23.6-24.6 GB. Test-slot limit 1, so the runs were sequential.
- Once, `-n 2`, short basetemp: `tests/stages tests/storage tests/export tests/cli tests/concepts` (importers of `curation.decode.run` and `curation.storage.pool`): `1924 passed, 6 skipped, 2 warnings`; no 259-character failures.
- 10x loop: `test_cifix6_bounded_fail.py` (7 tests: RV1, RV3 x3, RV4 x2, RV5), `test_index_and_resume.py` (F4) and `test_cifix6_completion.py`: 33 passed, 10 out of 10 runs.
- Mutants (`.tmp/cifix6/mutants3.py`, scratch copy of `src/`, 0.004 GB, `-o pythonpath=<scratch src>`):
  - M0 `run.py` of `5efe9cb`: KILLED (both RV4 tests fail).
  - M1 every projection agrees: KILLED.
  - M2 a failed projection re-raised: KILLED.
  - M3 `ReadOnlyError` case dropped (the `5efe9cb` behaviour): KILLED.
  - M4 a disagreeing projection still replaces: KILLED.
- `ruff check`: `All checks passed!`; `ruff format --check`: `3 files already formatted`; `mypy --platform win32` then `--platform linux`: `Success: no issues found in 3 source files`.
- `not_run`: config sweep and `test_config_key_effect.py` (no `configs/` key changed); digest-pin suites (no pinned input changed); gpu_pass files (not touched); native Linux (CI only). Not mutated: the `SystemExit` exit-code comparison in `same_record`. No pass-level probe makes a projection and its reservation disagree only on the exit code.
- Cleanup: the 16 test-made links in the scratch basetemps were unlinked first (`find -type l -delete`, which does not follow them); then the link-free tree was removed.

### Configuration audit (round 3)

No profile value, `configs/` key or default added or changed. Retained literals:

| Literal | Class |
|---|---|
| `projection disagreed`, `projection failed` | protocol-bound: diagnostic wording |
| field names `operation`, `key`, `backend` | protocol-bound: the `ReadOnlyError` constructor signature |
| `ExitDiagnostic`, `ImpersonatingDiagnostic` doubles in the tests | test-only |

### Noticed, not done (round 3)

- The cross-module use of private `teardown` helpers (round 2 note) is unchanged.
- The `test_r8_3` leak is untouched (out of scope).

### Handoff (round 3)

- **Current status:** RV4 and RV5 fixed and tested locally; not committed; Linux arms still need CI.
- **What was already done:** confirmed root cause (two sources of truth); single-authority reservation (`same_record` gate, projection errors as notes only); `ReadOnlyError` parity; 3 tests failing on `5efe9cb`; importer suites, 10x loop, 5 mutants, ruff, format, mypy.
- **What the next agent must do:** re-review the delta `5efe9cb..` (`decode/run.py`, `storage/pool.py`, `tests/stages/test_cifix6_bounded_fail.py`); the PM commits and runs CI on both platforms.
- **What must not be repeated:** never let the projection add a slot, re-raise or change a slot's type or rank; the reservation is the only authority.
