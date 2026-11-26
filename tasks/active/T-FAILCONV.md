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

## Part 2

Brief: finish the S31 class audit outside decision 523's list, fix the supervision sites, run M6-M8. Base `bd4b316e`. PM decision pending user review: a supervision site (decides abort, retry, interrupt, rank or the recorded failure) gets part 1's mechanism; a log-only site stays, classified.

### Step 0

- **Unknowns:** (1) which hits handle a *received* class (adapter, callback, unpickled, foreign) versus own or library types matched by `except T` (real type); (2) whether `copy_diagnostic` copies keep the received class: **yes** (`Diagnostic._rich`: `base.__new__(self.cls)`), so a lying `__class__` survives a copy and the sites that read copies depend on what was stored; (3) the slot contention (one slot, not FIFO).
- **Site count (step 1):** `.tmp/T-FAILCONV/p2/sites.txt` (raw, 1310 lines); `p2/classify.py` dedups to **1259 hits** and pairs each with its enclosing `except`: `p2/sites_classified.tsv`. Outside storage: 603 `except` clauses (165 catch-all), 248 `isinstance` hits of which **31** test an exception type (the rest test config values), 52 `type(e).__name__`, 60 `str(e)`, 15 `__class__`, 3 `.args`, 147 f-string renderings.
- **Plan:** classify (table below); red tests for each supervision gap on a scratch copy of the unchanged `src` (`p2/src-red`, 6.6 MB); fixes through part 1's primitives (`_is`, `is_interrupt`, `snapshot`, and `detached_failure`'s rendering factored out once as `_rendered_text`, exposed as `converted_text`); M6-M8 plus N1-N6 in one slot hold; folder tests; lint.

### Site table (part 2, on `bd4b316e`)

| # | Site | Origin | Decides | Class | Gap | Fix |
|---|---|---|---|---|---|---|
| P1 | `gpu_pass/channel.py:68,72,79` `_read_failure` | received (result queue: unpickled frames, a raw `get`) | rank of the reader's recorded `error` (exit, interrupt, cancelled, ordinary) | supervision | yes: a `ValueError` claiming `SystemExit` makes `detached_exit` raise, so `_read_failure` raises and `error` is never set; one claiming `Cancelled` is recorded as a cancellation; a raising getter raises out | `_is(type(...), ...)` |
| P2 | `channel.py:215` | `failure` built by `_read_failure` (built-in/project types) | final note or error | supervision | no (own-built value) | none |
| P3 | `external.py:53,66,71,75,83` `project_error` | received (a foreign exception) | terminal or not, exit/cancel/interrupt, `Uncontained`, notes | supervision | yes: a `KeyboardInterrupt` subclass claiming `ValueError` becomes `OSError` (interrupt lost, never published); one claiming `SystemExit` raises in `detached_exit`; a `ValueError` claiming `Uncontained` is promoted; a raising getter raises; `getattr(__notes__)` runs a received `__getattribute__` | `is_interrupt`, `_is`, `snapshot(...).notes` |
| P4 | `gpu_pass/devices.py:133,135`; `decode/pool.py:291,295`; `cli/compose.py:420` | `copy_diagnostic` of values `project_error`, `converted_failure` or `terminal_candidate` built | rank of a probe/pool/stage terminal | supervision | no once P3 holds (the stored values are built-in or project types) | none |
| P5 | `gpu_pass/host.py:101,104` `ModelHost.use` | received (model adapter `load`) | re-raise an interrupt or wrap as `ModelLoadError` | supervision | yes: a `KeyboardInterrupt` claiming `ValueError` is wrapped as an ordinary `ModelLoadError`; a raising getter or `__str__` replaces the load failure | `_is`, `is_interrupt`, `converted_text` |
| P6 | `host.py:30` `_discard` | received (adapter `unload`) | log line, but evaluated inside P5's handler | supervision (a raise replaces P5's failure) | yes: `exc.__class__.__name__` raises | `converted_text` |
| P7 | `gpu_pass/worker.py:65` `_text` (callers `:101-117`) | received (shard work: adapters, models) | the reported error and its fatal flag | supervision | yes: a raising getter or `__str__` in the `except Exception` handler escapes to the outer handler, which reports the job **fatal** instead of retryable | `converted_text` |
| P8 | `gpu_pass/modelstore.py:144-147` | received (fetch threads: hub client, OS) | raise the failure or wrap it as `ArtifactError` | supervision | yes: a `ValueError` claiming `ArtifactError` escapes raw (the received object leaves the stage); a raising getter replaces it | `_is`, `converted_text` |
| P9 | `vlm/client.py:450` `_unexpected` (callers `:446`, `:1306`) | received (an unexpected failure of one request) | the request's recorded failure text; redaction | supervision + secret | yes: `str(exc)` may return a `str` subclass that hides the key from `scrub` (`__contains__`, `replace`): the key reaches `UnexpectedFailure`; a raising `__str__` aborts the run (`:445` promises it does not) | `redact_cut(converted_text(exc))` |
| P10 | `vlm/stage.py:574-603,631,1011`; `vlm/client.py:461,470-477,1306`; `concepts/context.py:784-796`; `concepts/tree/run.py:146,481-484`; `vlm/client.py:87` | `VlmError` values the client builds (own); `:1306` own `_needs_probe` | stage stop, retry, status | supervision | no (own classes, no `__class__` override; P9 makes the unexpected path own-built) | none |
| P11 | `vlm/ledger.py:480`; `fit/overlay.py:586-588`; `decode/pool.py:376` | own code (`_reserve` over converted storage errors; `load_profile`; a project `StartFailure` from own child) | early refill; `FitError` wrap; start reply | supervision | no (own) | none |
| P12 | `vlm/transport.py:301-311` | urllib3 (library classes) | `TransportError` kind | supervision | no: matched by the real type first; urllib3's classes do not override `__class__` (assumption: its exception module was not read) | none |
| P13 | `storage/shards.py:246` | the `with` body | abort or not | supervision | no: `isinstance(exc, BaseException)` is true by the real type (never reads `__class__`); the rank is `is_interrupt` (part 1) | none |
| P14 | 165 catch-all handlers that render (`decode/generation.py:73,102`, `decode/pool.py:77` (guarded), `gpu_pass/run.py:691,713,800`, `apply/undo.py:186`, `vlm/ledger.py:256-418`, `cli/rows.py:80`, `cli/compose.py:524-557`, `vlm/stage.py:1060`, `vlm/scoring.py:120`, `ground_truth/transforms.py:96`, `adapters/pyiqa_metric.py:65`, `dedup/run.py:456`, `flags/inputs.py:163`, `timing.py:445,685`, `gpu_pass/custody.py:146`, ...: `sites_classified.tsv` rows `REVIEW`) | own code, OS, storage-converted or library types | message text of a project error or a note | log-only | no (no received class; custody's value is part 1's conversion) | none |
| P15 | 438 typed `except T as e` clauses and their 216 renderings | project, OS or library types, matched by the real type | re-raise or message text | log-only | no | none |
| P16 | `teardown.py:376-379` `describe` | any | rendering; callers guard it (`external.diagnostic`) or use `detached_describe` | log-only | no (guarded callers) | none |

### Part 2 steps

1. Enumeration and table done (above). Red tests: `tests/gpu_pass/test_failconv_p2.py` (P1 x3, P3 x4, P5 x2, P7 x2, P8), `tests/vlm/test_failconv_unexpected.py` (P9). Red run `rd` queued on `p2/src-red` at 01:59; slot held by other agents (PID 62752 from 01:44, then 74980 from 02:01).
2. Fixes applied; ruff, format, mypy clean (results below). Next: red result, mutants, folder runs.
3. Slot: my red run waited 01:59-02:15 (holders PID 62752 from 01:44, 74980 from 02:01, 44776 from 02:12; the limiter is not FIFO); past the brief's 15 minutes it was stopped (background task, process tree; no waiter left, checked by command line). Red, mutants and folder runs: `not_run`.

### Part 2 changes and reasons

- `storage/pool.py`: `detached_failure`'s guarded rendering factored out as `_rendered_text` (one copy, unchanged behaviour); new `converted_text(exc)`: `Type: message`, total, exact `str`: the real type's name (`_type_name`) and `_rendered_text(exc)` for an ordinary or OS failure, `detached_describe` (trusted record, no received code) for an interrupt. It renders `exc` itself, not its hidden terminal (`converted_failure` switches to a hidden terminal, which would change the text of an ordinary failure). It ranks nothing.
- `gpu_pass/channel.py` (P1): `_is(type(...), SystemExit | Cancelled)`. `external.py` (P3): `is_interrupt`, `_is`, notes from `snapshot(terminal).notes` (guarded). `gpu_pass/host.py` (P5, P6): `_is(type(exc), ModelLoadError) or is_interrupt(exc)`; message and log line via `converted_text`. `gpu_pass/worker.py` (P7): `_text = converted_text`. `gpu_pass/modelstore.py` (P8): `_is`, `converted_text`; `f.exception()` read once. `vlm/client.py` (P9): `redact_cut(converted_text(exc), secret)`.
- Text changes for a genuine exception: none for an ordinary failure with an exact-`str` `__str__` (same `Type: message`); an interrupt's text in P6/P7 is now its record (`detached_describe`: `Type: args; notes`, no trailing `": "`); the `_discard` log line has one `%s`.
- New layering: `gpu_pass/host`, `gpu_pass/worker`, `gpu_pass/modelstore`, `vlm/client` import `curation.storage.pool` (custody and decode already did in part 1; `worker` already imported `curation.storage`).

### Part 2 Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Rank of a caught exception from `type()` and the MRO at P1, P3, P5, P8 | n/a | n/a | n/a | `test_failconv_p2.py` (`not_run`: slot) | safety-bound |
| `converted_text` rendering (exact `str`, record fallback) | n/a | n/a | n/a | `test_failconv_p2.py`, `test_failconv_unexpected.py` (`not_run`) | safety-bound (also keeps the key redaction effective) |
| `"http://127.0.0.1:9"`, `"a" * 40`, `dummy-key-7781`, `--timeout=120`, the doubles | tests | n/a | n/a | n/a | test-only |

No new user value, profile key, default, stage-hash input or digest: the digest-pin suites, configs sweep and `test_config_key_effect` do not apply. No `defect` literal.

### Part 2 result and evidence

| Check | Result |
|---|---|
| Enumeration | `p2/sites.txt` (1310 raw lines), `p2/sites_classified.tsv` (1259 hits), table P1-P16: 7 supervision gaps (P1, P3, P5-P9), fixed |
| ruff check / `ruff format --check` (7 src, 2 test files) | `All checks passed!` / `9 files already formatted` |
| mypy `--platform win32` / `linux` (7 src files) | `Success: no issues found in 7 source files`, both |
| `git diff --check` | clean |
| QA round (PM run 07:29 invalid) | Causes: (a) `--timeout=120` passed by me, but pytest-timeout is not installed (exit 4); (b) the mutant runners (part 1's too) counted any nonzero exit as killed; (c) found here: the repository ini `pythonpath = ["src"]` puts `<rootdir>/src` ahead of `PYTHONPATH`, so a scratch `src` copy was **never imported**: part 1's M1-M5 "kills" and any scratch red run were invalid as evidence. Fixes: no `--timeout`; `-o pythonpath=<src>`; scratch plugin `p2/origin_probe.py` (usage error unless `curation` imports from the expected src; origin printed); verdict: exit 1 with >= 1 failed = killed (failing id printed), exit 0 with passed = SURVIVED, anything else = ERROR failing the batch; an unmutated baseline M0 must pass. Collection: raising-getter parameters broke pytest collection; the parametrized cases now take factories |
| Red on `bd4b316e` (`rd.log`, origin `p2/src-red`) | **13 failed** at the intended assertions (TypeError/RuntimeError escapes, `Cancelled`, `OSError`, `Uncontained`, `ModelLoadError` instead of the interrupt, `ClaimsArtifactError` escaping raw, key in the text) |
| Green (`gr.log`, origin worktree `src`) | **13 passed** |
| Mutants (`p2/mut/summary.txt`, two slot holds) | M0 baseline 24 passed (both batches); **killed**: M1, M3, M4, M5 (part 1, re-run validly), M6, M7, M8, N1-N6, each by a named test; M2's line moved into `_rendered_text` and N4 is the same mutation there (killed by `test_a_sealed_failure_holds_exact_text_never_the_received_rendering`); batch valid, 0 errors |
| Folder runs | `tests/vlm`+`tests/storage` whole (`fv.log`): stopped by me at 12 % after 10 min (too long for the tool window), 0 failures until then. Narrowed to the 53 test files importing a changed module (`p2/importers.txt`): storage/vlm/profile/cli part (`ia.log`) stopped at 70 % by the 10-minute background limit: **718 passed, 2 skipped, 0 failed so far (partial)**; gpu_pass/concepts/stages part (25 files): **not_run** (step budget spent). No existing expectation changed |

### Part 2 handoff

- **Current status (QA round):** red 13 failed, green 13 passed, all 15 mutants killed with a passing baseline (import origin asserted); the importer run is partial (718 passed, 0 failed at 70 %); the gpu_pass/concepts/stages importers are `not_run`. Remaining next step: run the rest of `p2/importers.txt` (gpu_pass, concepts, stages; split under 10 min, e.g. per folder with `-n 2`) and the last 30 % of the `ia` set. `p2/src-red`, `p2/mut/src` deleted. Earlier status (part 2 first round): audit complete; 7 supervision gaps fixed through part 1's primitives plus one shared `converted_text`; lint, format and mypy (both platforms) clean. Uncommitted on `failconv`.
- **What was already done:** sites enumeration and classification (P1-P16); red tests written (`tests/gpu_pass/test_failconv_p2.py`: 13 cases; `tests/vlm/test_failconv_unexpected.py`: 1); fixes; mutant runner `p2/mutants.py` (M6-M8 + N1-N6); runner `p2/run.ps1 <log> <src> <pytest args>`; unchanged source copy `p2/src-red` (6.6 MB, kept for the red run).
- **What the next agent must do:** when the slot is free: (1) red: `p2/run.ps1 rd <wt>/.tmp/T-FAILCONV/p2/src-red <both test files> --timeout=120 -rf`; expect every case red at its assertion; the modelstore case is unproven: if it passes on red, its setup does not reach `fetch_file` (check `read_token`/download settings); (2) green: the same run with `<wt>/src`; (3) `test_slot.py -- <venv python> -B .tmp/T-FAILCONV/p2/mutants.py`; (4) `tests/gpu_pass`, `tests/vlm`, `tests/storage`, importers, split under 10 min; existing tests asserting the old `_discard` log format or the interrupt text of `worker._text` may need their expectation updated; then delete `p2/src-red`, `p2/mut/src`.
- **What must not be repeated:** do not queue a per-mutant slot wait under a subprocess timeout (part 1's M6-M8 loss): run the batch in one slot hold; do not edit `src` while a red run waits on the worktree source: point it at a scratch copy.

### Part 2 acceptance (PM, 2026-11-26 09:15)

- **Importers (PM run):** all 53 files of `p2/importers.txt` through `test_slot.py`: part A (gpu_pass, concepts, stages) 589 passed, 7 skipped; part B (storage, vlm, profile, cli) 1023 passed, 2 skipped; 4 errors were `protected_names.SweepRefused` because the PM's `--basetemp` sat outside the worktree `.tmp`; those 5 test ids rerun with a marked base temp: 5 passed.
- **Review 1 (Claude Sonnet 5.5, a different model from the builder; Codex weekly quota at 99%):** PASS, no P0-P2. Report `.tmp/T-FAILCONV/review-sonnet.md` (copy `.tmp/pm-state/reviews/T-FAILCONV.review1-sonnet.md`). Open P3, not fixed before the deadline (decision 538):
  - F1: `teardown.attach` (`teardown.py:384`) raises `TypeError` on an interrupt subclass with a raising `__setattr__`; `gpu_pass/run.py` ~397/~401 uses it on received failures; the site is missing from the P1-P16 table.
  - F2: `host.py:127` `first = first or exc` evaluates a hostile `__bool__`.
  - F3: a 5,000-character `ValueError` message now gives a 200-character `UnexpectedFailure` text instead of 212 (the type prefix moved inside the cut), so "no text change for an ordinary failure" is false above the cut.
  - F4: mutants H1 (`_discard` log line) and E1 (`project_error` notes) survive, so P6 and the `snapshot(...).notes` change have no effective test.
  - Notes: F5 the interrupt text of `worker._text` is now `'KeyboardInterrupt'`; F6 `gpu_pass/run.py:156` `with_traceback(None)` on a received exception (static only).
