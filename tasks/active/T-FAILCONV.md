# T-FAILCONV: trusted failure conversion for F24-F26 and the four outside-storage callers

## Brief header

- **Goal:** every caught-exception site in `storage/` and the four callers (`concepts/schedule`, `decode/pool`, `decode/run`, `gpu_pass/custody`) ranks a caught exception from its real type and MRO and settles through the one total conversion (decision 523; review 9 F24-F26).
- **Done check:** red-then-green tests for F24, F25 and each reachable caller gap; the four test folders and the importers of changed modules green through `test_slot.py`; 4-8 mutants killed; a Hypothesis property test of the rank; ruff, format, mypy win32 and linux clean.
- **Scope:** `src/curation/storage/pool.py`, the four callers, new tests, this task file, the F26 audit lines of `tasks/active/T-MAPTO.md`. One fix round; a redesign of the storage conversion goes back to the user.
- **Out of scope:** other modules that classify caught exceptions (listed under `Noticed, not done`); docs (once, at acceptance).
- **Output:** reply under 10 lines; details here. **Step budget:** about 100 tool calls. **Run limit:** 28/11 12:00; no GPU, network or paid call. **Trivial:** no.
- R-IDs: R-001, R-031, R-037, R-040; decisions 468, 498, 523.

## Step 0

### 1. Unknowns and failure modes

- Root cause (S31): `pool.detached_failure` ranks with `isinstance` (which consults an overridable `__class__` when the real type does not match, and raises when that getter raises) and keeps `str(exc)` whatever its type (a `str` subclass can hold the exception: F25). `converted_failure` only guards against a raise, so a lying `__class__` (F24) passes through as a wrong rank, and the four callers call `detached_failure` raw or classify with `isinstance` themselves, so a raising getter skips their publication (review 9 follow-up).
- Risk: the rank change must not move any legitimate exception to another rank: for a real type, `_is(type(exc), X)` equals `isinstance` (CPython `object_isinstance` tries the real type first). A test asserting the current message texts must keep passing; the texts stay.
- Risk: `reserved_failure` and `detached_failure` disagree on `ReadOnlyError` with non-`str` fields; the fix keeps exact-`str` fields in both.
- `observe_preflight` (teardown) calls `project_error` unguarded; the fix makes `decode/run._decode_failure` total instead of changing the shared teardown helper.
- Test-slot contention and the 8 GiB memory gate may delay runs.

### 2. Questions (none blocking; conservative answers taken)

1. Fix the rank inside `detached_failure` (root) or add an agreement check in `converted_failure`? Proposed: both, minimal: `detached_failure` ranks by `teardown._kind(type(exc))`-equivalent MRO checks and keeps only exact-`str` text (else the trusted record's text); `converted_failure` accepts the rendered result only when `same_record` agrees with the trusted `reserved_failure` rank (F24 wording), else the reserved record. Not a redesign: same order, same helpers.
2. Callers move to `converted_failure` (no second copy); the classifications in `schedule` and `decode/pool` use the teardown MRO helpers (`_is`, `is_interrupt`, `terminal_candidate`-style). Proposed: yes.
3. F26 audit corrections go into the T-MAPTO task file lines the review cites plus this file's site table. Proposed: yes.

### 3. Plan and finish checks

1. Site table (below). 2. Red tests in `tests/storage/test_failconv.py` (F24, F25, property test) and per caller in their folders; red on the unchanged source (scratch copy). 3. Fixes. 4. Test groups through `test_slot.py`. 5. 4-8 mutants on a scratch copy. 6. ruff, format, mypy win32/linux. 7. Audit and labels.

### Configuration impact

None: the change is the classification and rendering of caught exceptions (safety-bound behaviour); no profile key, default, stage-hash input or digest changes.

## Site table (S31, on `297e7c61` bytes, before any edit)

Class: a caught exception is classified or rendered from attacker-controllable or overridable attributes (`isinstance` consults `__class__` when the real type does not match and raises when that getter raises; `str()` runs `__str__` and may return a `str` subclass; `exc.with_traceback` and `type(exc).__name__` are attribute reads). Search: `rg "except .* as |isinstance\((exc|err|error|winner|ranked|failure)|detached_failure|converted_failure"` over `src/`. Trusted conversion = `pool.converted_failure`.

| # | Site | Origin of the exception | Classifies / re-raises / renders | Trusted before | Reachable gap | Fix |
|---|---|---|---|---|---|---|
| S1 | `storage/pool.py:122-156` `detached_failure` (under `converted_failure`) | received (map `fn`, source, read-ahead action) | `isinstance` rank, `str()` text kept whatever its type | no | **F24** (lying `__class__` → `KeyboardInterrupt`), **F25** (`str` subclass kept in `args[0]`) | rank from `type()` and MRO (`teardown._kind`), exact-`str` text else the trusted record's text, exact-`str` `ReadOnlyError` fields, `_type_name` |
| S2 | `pool.py:351`, `:523`, `:596`, `completion.py:67`, `layer.py:734`, `:756`, `:758` | received | convert through `converted_failure` | yes (via S1) | only through S1 | none beyond S1 |
| S3 | `pool.py:84` `call_with_retries` → `retryable(exc)` (posix `isinstance(e, PermissionError)`, object store `ClientError`) | backend I/O: OS, botocore (project `fn`) | classifies (retry) | n/a: no received class | no | none (F26 row) |
| S4 | `pool.py:365`, `layer.py:701-708`, `completion.py:112` | received | store or re-raise only; converted later at S2 | yes | no | none |
| S5 | `pool.py:453-455` `map` | received (inline nested map) | re-raise via the `BaseException.with_traceback` descriptor | yes | no | none |
| S6 | `pool.py:636` `except (KeyboardInterrupt, SystemExit)` | the wait itself | `except` matching uses the real type (probe below) | yes | no | none |
| S7 | `storage/shards.py:243` `ShardWriter.__exit__` `isinstance(exc, Exception)` | the `with` body (stage code, received failures) | classifies (abort or not) | no | yes: a raising getter replaces the body failure; an interrupt claiming `ValueError` is aborted as ordinary | `not is_interrupt(exc)` (MRO) |
| S8 | `layer.py:244-248`, `probe.py:95-96`, `adopt.py`, `state.py`, `shards.py:185/292/406/428`, `tables.py`, `object_store.py`, `authority.py`, `base.py`, `posix.py`, `scratch.py`, `keys.py` | project, OS, botocore, pyarrow types caught by `except <Type>` clauses (subclass matching by the real type, not exact) | re-raise, count or `str()` a project/backend error | n/a | no received class | none (X13 qualified) |
| C1 | `concepts/schedule.py:258-281` `_call` | received (`node.start`/`finish`) | `isinstance` rank, raw `detached_failure` | no | yes: a raising getter aborts the handler: `effects_done` set, `step.error` never recorded | `_kind(type())` rank, `converted_failure` |
| C2 | `decode/pool.py:325-336` `_run` | the scan, an injected clock (received) | `isinstance` rank, `isinstance(exc, PoolError)`, raw `str(exc)`, `type(exc).__name__`, raw `detached_failure` | no | yes: a raising getter skips `_failed` and `_fence` | `is_interrupt`, `_is`, `converted_failure` text, `_type_name` |
| C3 | `decode/run.py:243-244` `_decode_failure` (`observe_preflight` `project_error`, `fail`) | received (preflight, metadata, shard work) | raw `detached_failure` | no | yes: `observe_preflight` calls it unguarded: no seal, the wait ends `Cancelled` at the cutoff | `converted_failure` |
| C4 | `decode/run.py:230-231` `exc.with_traceback(None)` | `_run_pass` failures (mostly converted; a backend double's raw failure) | attribute read | no | reachable only through a received `with_traceback` override; same class as X4 | `BaseException.with_traceback` descriptor |
| C5 | `gpu_pass/custody.py:132-133`, `:144-147` | received (launcher, `make_args`, queue close) | raw `detached_failure`, f-string of it | no | yes: a raising getter leaves `error` None: `start()` returns with no worker and no error | `converted_failure` |

Other `src/` sites that classify caught exceptions with `isinstance` (`gpu_pass/channel.py:68-79,215`, `gpu_pass/host.py:101`, `gpu_pass/devices.py:135`, `external.py:53,75`, `vlm/*`, `fit/overlay.py:586`, `concepts/context.py`, `concepts/tree/run.py`): out of this brief's scope (decision 523 names storage and four callers); listed under `Noticed, not done`.

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Does `isinstance` read an overridden `__class__`? | CPython 3.12.10 (`.venv`), `Objects/abstract.c` `object_isinstance`; probe `.tmp/T-FAILCONV/probe_mro.py` | raw | Real type first (`PyObject_TypeCheck`); only when that fails, `__class__` is looked up and tested: a `ValueError` subclass claiming `KeyboardInterrupt` gives `isinstance(e, KeyboardInterrupt) True`; a raising getter makes `isinstance` raise; a matching real type never reads it | source-verified + experiment |
| Does `except T` read `__class__`? | same probe | raw | No: the liar is caught by `except Exception`, not `except KeyboardInterrupt` (matching uses the real type) | experiment |
| Trusted primitives | `src/curation/teardown.py:63-110, 209-260` | raw | `_is`, `_kind`, `_type_name`, `snapshot` read `type()`, the MRO and built-in descriptors only | source-verified (project) |

## Steps

1. Site table written (S1-S8, C1-C5). Red run on the unchanged `297e7c61` source (`red2.log`, PID 5964): **9 failed** at the intended assertions (F24 x2 `KeyboardInterrupt`, F25 `_Echo`, property `ValueError` claiming `Cancelled`, shard exit `[True, True]`, parent step no record, decode manager `_failed` None, preflight `OperationCutoff`, custody DID NOT RAISE). A first red run (PID 15432) hung in the unbounded preflight wait (the defect itself); stopped by PID, test bounded by `operation_deadline`.
2. Fixes applied; ruff, format, mypy win32/linux clean. Groups (PID 34900): storage 3 failed / 741 passed: the W11/W12 doubles held on the `__class__` read the fix removes; moved to `__str__`. Concepts failures: Windows 259-char key limit from the deep basetemp (environment); basetemp shortened to `.tmp/fc/`. Next: reruns, mutants.
3. Mutants (`.tmp/T-FAILCONV/mutants.py`, scratch copy of `src`, 4.7 MB): M1-M5 **killed** (`mut/M1-M5.log`: 1 failed each under `-x`). M6-M8 `not_run`: the runner's own 900 s subprocess limit expired while M6 queued for the single test slot (held by another agent); its orphaned slot wait (PIDs 58736, 4624) stopped by PID. Reruns `h1`-`h4` (PID 35272) queued behind the same slot.

## Changes and reasons

- `storage/pool.py` `detached_failure`: rank from `_kind(type(exc))` (the trusted rank `reserved_failure` records), never `isinstance` (F24); text kept only as an exact `str`, else `_record_text` (built-in rendering of the snapshot's primitive arguments) (F25); `ReadOnlyError` rebuilt only from exact-`str` fields; `_type_name` for the interrupt record. `converted_failure` keeps its order (detached, reserved, fixed) and is now documented as the one conversion for every caller. The rendered result can no longer disagree with the trusted rank: the rank is computed once from the real type, the rendering only brings text. Comment at `complete` corrected (F26).
- `storage/shards.py` `ShardWriter.__exit__` (S7): `not is_interrupt(exc)`.
- `concepts/schedule.py` (C1): `_kind(type(winner))`, `is_interrupt`, `converted_failure`. `decode/pool.py` (C2): `is_interrupt`, `_is(type(exc), PoolError)`, text through `converted_failure`, `_type_name`; the failure is built before the lock, then published and fenced. `decode/run.py` (C3, C4): `_decode_failure` → `converted_failure`; `BaseException.with_traceback` descriptor. `gpu_pass/custody.py` (C5): both sites `converted_failure`.
- `tests/storage/test_map_unit_checks.py` `_waiting`: the W11/W12 hold moved from the `__class__` lookup (which the fix removes) to `__str__` (still run by the conversion).
- F26: `tasks/active/T-MAPTO.md` X13 qualified (subclass matching, S7 exception), X14 retry-classifier row added, the safety-bound sentence corrected (no admission after a known failure; a unit taken before its cancellation may start).
- New tests: `tests/storage/test_failconv.py` (F24 x2, F25, Hypothesis property of the rank over 12 bases x lying/raising `__class__` x `str`-subclass rendering, `ci` profile via `storage_fixtures`; shard exit), `tests/concepts/test_failconv_parent_step.py`, `tests/stages/test_failconv_decode.py` (manager; preflight x2), `tests/gpu_pass/test_failconv_custody.py` (x2). The `unfielded` doubles (exact `ReadOnlyError` without fields) pin the caller-level total conversion, since the fixed `detached_failure` no longer raises on a lying `__class__`.

## Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Rank of a caught exception from `type()` and the MRO; exact-`str` text | n/a | n/a | n/a | the new tests, property test, M1-M5 | safety-bound (a failure keeps its real rank and settles its unit) |
| Fallback text "storage operation failed (diagnostic unavailable)" | n/a | n/a | n/a | unchanged | protocol-bound diagnostic text |
| `operation_deadline=+5 s`, intervals 1-2 s, pool size 2, `map_timeout_s=30`, the doubles | tests | n/a | n/a | n/a | test-only |

No profile key, default, stage-hash input or digest changed: the digest-pin suites, configs sweep and `test_config_key_effect` are not applicable. No `defect` literal.

## Result and evidence

| Check | Result |
|---|---|
| Red on `297e7c61` (`red2.log`) | 9 failed at the intended assertions (step 1) |
| ruff check / format --check (6 src, 4 test files) | `All checks passed!` / `10 files already formatted` |
| mypy `--platform win32` / `linux` (6 src files) | `Success: no issues found in 6 source files`, both |
| Groups on the fixed source (`g1`-`g3`) | storage 741 passed, 3 failed (doubles fixed above); concepts: Windows path-limit failures from the deep basetemp (environment); gpu_pass 947 passed, 4 failed (same path limit, `test_shared_preparation.py`); importers: INTERNALERROR (missing basetemp parent) |
| Reruns (short basetemp, PID 35272) | `h1` storage (`test_map_unit_checks.py`, `test_failconv.py`) 27 passed; `h2` `tests/concepts` **580 passed**; `h3` (`test_shared_preparation.py`, `test_failconv_custody.py`) 23 passed; `h4` importers (15 files) 168 passed, 5 failed: 4 in `test_cifix6_bounded_fail.py` (doubles signalled from the removed `__class__` read, and notes only the old rendering made) and 1 in my own decode-manager assertion (a non-`PoolError` failure is type-only by design) |
| Fix round (one) | `decode/run.fail()` keeps its own guarded `detached_failure` projection (T-CIFIX6 note path still reachable); `_decode_failure` (preflight) stays `converted_failure`. CIFIX6 doubles moved their signal to `__str__`; the hidden-interrupt case asserts that nothing is held (no received code runs); assertions on "projection failed/disagreed" notes replaced by the agreeing record text. Rerun `i4` (PID 106972): **22 passed** |
| Final ruff / format on the round's files; `git diff --check` | `All checks passed!` / `3 files already formatted`; clean. mypy win32/linux after the round: `Success: no issues found in 6 source files`, both |
| Mutants | M1-M5 killed; M6-M8 `not_run` (runner timeout while queued for the slot) |

Whole-folder runs of `tests/storage` and `tests/gpu_pass` were done on the fixed source before the double changes (741 and 947 passed; the failures there were fixed or environmental and rerun above). Their final-byte deltas were rerun file by file, not as whole folders.

## Noticed, not done

- `gpu_pass/channel.py:68-79,215`, `gpu_pass/host.py:101`, `gpu_pass/devices.py:135`, `external.py:53,75` classify caught (possibly received) exceptions with `isinstance`: same class, outside decision 523's list.
- `teardown.observe_preflight` calls `project_error` unguarded and its owner deadline renews on every wake, so an unsealed preflight waits without bound (shown by the first red run).
- `test_slot.py` is not FIFO: later mutant commands took the slot ahead of the queued rerun.

## Handoff

- **Current status:** F24, F25 fixed at the root (`detached_failure` ranks by the real type, keeps exact text); F26 audit corrected; the four callers and `ShardWriter.__exit__` use the trusted rank and `converted_failure`. Uncommitted on `failconv`.
- **What was already done:** site table; 9 red-then-green targets; lint, format, mypy both platforms; M1-M5 killed.
- **What the next agent must do:** read the `h1`-`h4` rerun results (`.tmp/T-FAILCONV/h*.log`); run M6-M8 (`mutants.py`, raise its 900 s limit or run when the slot is free); delta review.
- **What must not be repeated:** a basetemp under `.tmp/T-FAILCONV/bt-*` exceeds the Windows 259-char key limit in concepts and gpu_pass tests; use `.tmp/fc/<2 chars>`. Python stdout to a file is block-buffered: set `PYTHONUNBUFFERED=1` to see a hang.
