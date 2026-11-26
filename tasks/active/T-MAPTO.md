# T-MAPTO: `storage.map_timeout_s` as a bound that fits a crawl of any size

## Brief header

- **Goal:** redesign `storage.map_timeout_s` from a whole-map deadline into a bound that does not scale with the item count (decision 468), with regression tests.
- **Done check:** the A6-shape test fails on base `41635074` and passes after; the stuck-item test fails within the window; `tests/test_unbounded_waits.py` and `tests/test_hang_bounds.py` green; importer set green; 3-10 mutants; ruff, format, mypy (win32, linux) clean on changed files.
- **Scope:** `src/curation/storage/{pool,completion,layer}.py`, `src/curation/profile/waits.py`, `src/curation/storage/settings.py` (text only), shipped profile comments, `docs/execution.md` "Teardown clocks", new tests under `tests/storage/`, this file.
- **Out of scope:** new values (decision 445: a value change needs the user); removing the 60 s stopgap; commits.
- **Output:** reply under 10 lines; details here. **Step budget:** about 60 tool calls. **Run limit:** CPU only, no network, GPU, model or paid call. **Trivial:** no.
- R-IDs: R-031, R-037, R-040; decisions 445, 467, 468.

## Step 0

### 1. Unknowns and failure modes

- Every user of the key (source-verified, `git grep -n map_timeout_s` at `41635074`): `storage/pool.py:348` (`BoundedPool._map`: one deadline from submission for the whole map, source iteration included, nested maps take `min(parent.deadline, ...)`); `storage/layer.py:562` (`Storage.prefetch`: one deadline from generator creation for every delivery, consumer think time included); `storage/layer.py:715` (`read_ahead`: one `Completion` per read, deadline from submission, queue wait included); `flags/inputs.py:129` (passes the value into an S5 adapter, which builds a `BoundedPool`); `storage/settings.py:189` (`local_interval` validation); `profile/model.py:668` (`number(DEP, min=0, min_open=True)`); `profile/waits.py:218` (registry text); `profile/reads.py:118,579` (read by CORE; excluded from stage hashes); `experiments/e2elarge/spec.py:468` (excluded from the corpus identity).
- `Borrow.deadline` is also read by `storage/authority.py:278` (a writer claim records the borrow's deadline; peers treat the claim as unhealthy past it) and `:331` (abandon check). A sliding or per-map deadline would make a claim written inside a long but healthy map look dead to peers: the deadline a claim sees must be the deadline of the unit of work that writes it.
- Failure modes to cover: (a) a stuck item while other items progress; (b) a slow but progressing map (A6: 1,417 copies, total far over the window); (c) a source iterator that blocks; (d) queued items behind workers held by abandoned (leaked) stuck threads of an earlier map, or behind another map's legitimate queue in the shared pool; (e) concurrent closers sharing `close_deadline`; (f) the stop-relative teardown rule (T-HANG: cutoff `first_stop + teardown_timeout_s`); (g) nested maps on a worker run inline.

### 2. Design comparison and choice

| Case | Per-item only (each item from its start) | No-progress only (map fails when nothing completes for the window) |
|---|---|---|
| (a) stuck item, others progressing | fails within the window of its start | masked while the others progress; fails only after the last progress, so a stuck item can hold the map for N x item time |
| (b) slow, progressing map | passes | passes |
| (c) blocking source | not covered unless each source step is a unit | covered |
| (d) queued behind leaked stuck workers | no running item of this map, so no clock: **unbounded wait** | covered |
| (e), (f) | unchanged (separate cutoffs) | unchanged |
| claim deadline (`authority.py`) | fixed per item: correct | slides: a claim's recorded deadline is stale |

**Choice: per-unit bound with a no-progress guard for queued work.** A map's unit of work is one call of `fn` on one item, or one step of the source iterator (`iter()` then each `next()`); each unit must end within `map_timeout_s` of its start. Work that has not started (queued for a worker) is bounded by pool progress: it fails when no job of that pool starts or ends within the window. This is per-item where something runs (case a: fails within the window) and no-progress where nothing runs (case d), so neither pure design's gap remains. The parent borrow still caps a nested map; a stop still ends the map at `first_stop + teardown_timeout_s`; `close_deadline` is unchanged. An item published after its own unit deadline is unsettled, as the base treated a publication after the map deadline. Dropped narrower alternative: pure per-item (unbounded under (d)); pure no-progress (masks (a), stale claim deadlines). The same unit rule applies to `prefetch` (each source step, each load from its start; a load not yet started: pool progress; consumer pops count as progress, so consumer think time never counts) and `read_ahead` (the read from its start; queued: pool progress).

Key name kept: "map timeout" still names the bound of an ordered map's unit of work.

### 3. Questions (none blocking; conservative answers taken)

1. Do 1.7 s (dev) and the 60 s stopgap still make sense? Proposed: answered in the reply and Handoff from the new meaning; values untouched (decision 445).
2. Should the window apply to queued items from submission instead of pool progress? Proposed: no, a FIFO queue behind another map's healthy work is not a fault.

### 4. Plan and finish checks

1. Tests first (`tests/storage/test_map_unit_bound.py`): A6 shape (many items, total far over the window, each well under it) for `BoundedPool.map` and `Storage.prefetch`; stuck item fails within the window; blocking source fails; queued-behind-leaked-worker fails. Run on base: the A6 shape must fail.
2. Code: `pool.py` (`_Workers.progress`, per-unit borrows, waiter cutoff), `completion.py` (start-relative window), `layer.py` (`prefetch`, `read_ahead`).
3. Text: `waits.py`, `settings.py` message if it names the meaning, shipped profile comments, `docs/execution.md`.
4. Checks: importer set, gate tests, configs sweep and `test_config_key_effect.py` once, mutants, ruff, format, mypy.

## Task brief

- **Task name:** T-MAPTO. **Responsible role:** implementer. **Task difficulty and assigned model:** Claude Code, model as set by the PM (not self-reported). **Reasoning effort:** as set by the PM. **Preloaded skills:** none.
- **Current status / What was already done:** see Handoff.
- **Constraints:** no new value; key stays out of every stage hash; T-HANG bounds not weakened.
- **Ignored evidence paths:** none (brief).

### Research required before code

None external: project-owned code only (no library API beyond `threading`, `time.monotonic`, `concurrent.futures.Future`, already used as is).

### Configuration impact

- `storage.map_timeout_s` (schema `contracts/schemas/profile.v0.schema.json:302`, model `profile/model.py:668`, validator `storage/settings.py:189` `local_interval`; base `configs/curation.example.yaml:55` `deploy_required`, dev `configs/curation.dev.example.yaml:131` 1.7, overlays 60): **meaning changes** from a whole-map deadline to a per-unit bound (above); domain, validation, refusal and stage-hash exclusion unchanged; no value changes.
- `runtime.teardown_timeout_s`: unchanged (still bounds stop and close).
- New literals: none beyond `math.inf` as "no parent cap" (protocol-bound: the absence of a limit, never a value).

## Steps

1. Tests first: `tests/storage/test_map_unit_bound.py` (A6 shape for map, source and prefetch; stuck item, blocking source, queued behind an abandoned worker, late item, stuck read-ahead, stuck prefetch load). Base run on a scratch copy of the unchanged `src` (`.tmp/mt/base`), queued behind the shared slot (limit 1, held by another session since 17:01).
2. Code: `pool.py` (`_Workers.progress`, `BoundedPool.progress`, `_unit` per-item borrow, source-step borrow, waiter bound, own-unit late check), `completion.py` (`window` from start, `progress` while queued), `layer.py` (`prefetch` no-progress due, `read_ahead`), `waits.py` text, profile comments, `docs/execution.md`; test double `tests/cli/test_fix3x2_findings.py` gains `progress`. ruff clean; format fixed; mypy win32 and linux clean on the four source files. Next: base run, importer set, mutants (`.tmp/mt/mutants.py`).
3. 17:44: the first base run was stopped at its 30-minute background limit, never admitted: the only test slot (limit file says 1) was held by another session's suite (PID 99712, `tests/cli tests/vlm tests/review ...`, since 17:01). Queued again: importer set (PID 69816, `.tmp/mt/importers.log`), then base run plus mutants (`.tmp/mt/chain.ps1`).
4. Harness fixes: the runner bound a test path as `-Root` (now always explicit); the scratch copies lacked the top-level `tests/*.py` helpers (now copied). The scratch copies still raise one session-teardown ERROR (the conftest sweep loads `tools/agent-workflow/purge_tmp.py`, absent from the copy): an artifact of the copy, so I judge base and mutant runs by FAILED lines only.
5. First run on the new code: 3 test defects of mine, now fixed. Stuck item: later queued indices are correctly listed too, so the regex now checks only that index 3 is the lowest. Late item moved to the end of a long map, since the old shape failed the same way on base. Prefetch stuck load took W + teardown: after a unit cutoff the release now abandons at once, as the base did (`gave_up`). Prefetch A6 test: depth 1 and loads slower than the consumer, so the base fails it deterministically.

## Completion report

- **Work completed:** `storage.map_timeout_s` now bounds each unit of work, never a whole map (design in Step 0 section 2). `BoundedPool._map`: per-item `Borrow` from the item's start (`_unit`, so a writer claim records that item's end), per-source-step `Borrow`, queued work bounded by `_Workers.progress` (set when a job is queued, starts or ends), and an item published after its own unit end counts as unsettled. `Completion`: `window` from the start of the action, pool progress while it is queued (`read_ahead`). `Storage.prefetch`: no-progress due (source step, load start, delivery, consumer pop), counting pool progress while the head load is still queued.
- **Result and evidence:** see the table below. Raw logs: `.tmp/mt/{base-run,new-run,importers,mutants}.log` (49 KB together, kept as cited reports).

| Check | Command (through `test_slot.py`, `--basetemp` `.tmp/m` or `.tmp/b`, `TEMP`/`TMP` `.tmp/mt/t`) | Result |
|---|---|---|
| Free memory before each pytest | `.tmp/mt/run.ps1` | at least 13 GB RAM and 17.8 GB commit free each time |
| New tests on base `41635074` (scratch copy of the unchanged `src`) | `-q test_map_unit_bound.py` | **4 failed** (A6 map, slow source, late item at the end of a long map, prefetch with consumer time), 5 passed (stuck item, blocking source, queued behind abandoned worker, stuck read-ahead, stuck prefetch load), plus the copy-only teardown ERROR |
| New tests + changed double on the change | `-q test_map_unit_bound.py tests/cli/test_fix3x2_findings.py` | **36 passed** in 11.01 s |
| Importer set (after the last source fix) | `-q -n 2 tests/storage tests/profile tests/test_unbounded_waits.py tests/test_hang_bounds.py tests/cli/test_fix3x2_findings.py tests/flags tests/ground_truth tests/vlm` | **5075 passed, 8 skipped** in 1500 s (includes the configs sweep, `test_config_key_effect.py` and the hash pins `test_t030p3_schedule_profile.py`: no pin moved) |
| Mutants (`.tmp/mt/mutants.py`, scratch copy) | 7 on changed lines | 6 killed (M1 queued no-progress bound, M2 running-item bound, M3 source-step bound, M5 read-ahead start window, M6 prefetch window, M7 whole-map deadline restored); **M4 survived** (late check ignores the item's own unit end): it needs an item to publish after its unit end but before the waiter wakes, and no test can force that race; the waiter's own unit bound normally fires first |
| ruff check, `ruff format --check` | changed .py files | `All checks passed!`; `6 files already formatted` (after the wrapping fixes) |
| mypy `--platform win32` and `--platform linux` | pool, layer, completion, waits | `Success: no issues found in 4 source files`, both platforms |

- **Important changes and reasons:** queued work uses pool progress, not the time since submission: a FIFO queue behind another map's healthy work is not a fault, while a worker held by an abandoned item stops all progress. `BoundedPool.progress()` is public so that `layer.py` does not read `_state`. The test double in `tests/cli/test_fix3x2_findings.py` (a `ThreadPoolExecutor` as `read_pool`) gains `progress = time.monotonic`.
- **Problems, risks and remaining work:** M4 survived (above). The validation message (`waits.local_interval`: "must be a positive finite wait of at most ... seconds") is generic, shared with `runtime.teardown_timeout_s`, and says nothing about whole-map timing, so I left it unchanged. The queued check scans no list: `len(pending) > len(running)`; `running` holds at most the pool size.
- **Values (decision 445; nothing changed):** the dev value 1.7 s came from whole-map durations of the T-030PP fixtures, so as a per-unit bound it is at least as loose as before on those fixtures. On A6 (about 240 files/s, about 4 ms per copy) the 1,417-file build would no longer fail at 1.7 s. It is still unmeasured for a single large unit (a 64 MB shard write, an object read, a slow source step). The 60 s stopgap still works but now only delays the failure of a stuck unit to 60 s. It stays until the user says otherwise. Measurement that would set them: on the dev machine, record per unit the item time from start to publish, the source-step time and the longest pool idle gap while work is queued, over the A6 build, a `score`/`route` write map and the largest prefetch. Then take the peak plus a margin, the method decision 438 used, for the user to approve.
- **Noticed, not done:** the prefetch consumer wait has no stop-relative cutoff of its own (true on base too). The scratch-copy teardown ERROR shows that `tests/conftest.py` needs `tools/agent-workflow/purge_tmp.py` to be importable.

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Users and semantics of the key | `git grep -n map_timeout_s` at `41635074`; `pool.py`, `layer.py`, `completion.py`, `authority.py:277-331` | raw | listed in Step 0 section 1; `Borrow.deadline` is recorded in writer claims | source-verified |
| `Condition.wait` with an infinite span | `cancel.wait_due` (`cancel.py:235`); a span of `inf` would reach `Condition.wait(inf)` | raw | the waiter passes `None` when no finite bound applies | source-verified (project code); the CPython `TIMEOUT_MAX` limit is already noted in `profile/waits.py` |
| `cancel.publications` re-entrant | `cancel.py:208` `threading.Condition()` (default lock: `RLock`) | raw | `BoundedPool.progress()` can take the lock from inside `Completion._wait` | source-verified |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Per-unit bound of ordered maps, prefetch, read-ahead | `storage.map_timeout_s` | `storage/settings.py:189` `local_interval` (0 < v <= TIMEOUT_MAX); `profile/model.py:668`; schema `profile.v0.schema.json:302` | base `deploy_required` (`configs/curation.example.yaml:55`), dev 1.7, A6 overlays 60 (values unchanged) | override: `tests/storage/test_map_unit_bound.py` (0.5 s through `BoundedPool(map_timeout_s=...)` and `replace(settings, map_timeout_s=...)`); refusal: `tests/profile/test_e2elarge_profiles.py:94-95` (`deploy_required` refused), `tests/profile/test_t030p3_schedule_profile.py:65` (missing key), both green in the importer run | configurable |
| No parent cap | `math.inf` in `pool.py` | n/a | n/a | n/a | protocol-bound (the absence of a limit, not a value) |
| Test window and steps | `WINDOW`, `STEP`, `COUNT` in the new test | n/a | n/a | n/a | test-only |

Stage hashes: the key stays excluded (`profile/reads.py:579`, `experiments/e2elarge/spec.py:468`, unchanged); no pinned digest input changed.

## Handoff

- **Current status:** done, uncommitted on branch `mapto` (10 modified files plus 2 new: this file and `tests/storage/test_map_unit_bound.py`). Not reviewed.
- **What was already done:** design, code, docs and comments, regression tests failing on base, importer set green, 6/7 mutants killed, lint, format and mypy clean.
- **What the next agent must do:** fresh review (GPU/process lifecycle class: consider the second reviewer); PM: record that values stay pending a per-unit measurement, and decide whether to keep the 60 s stopgap.
- **What must not be repeated:** don't run the base check against the worktree `src` (it is changed now: use a scratch copy); don't judge scratch-copy runs by exit code alone (copy-only teardown ERROR); the importer set takes 25 min with `-n 2`, so don't rerun it on these bytes.

## Fix round 1

Brief: fix Codex review F1-F5 (FAIL on `8fcc296a`; review `.tmp/mapto-rv/review.md`), head `0f3007f9` (main `1340c052` merged). Scope approved (decision 468), so no Step 0 stop.

### Class audit (S31, on `0f3007f9` bytes)

| Timed wait | file:line | What starts its clock | What may legitimately advance it | Late result accepted? |
|---|---|---|---|---|
| Ordered map owner wait | `storage/pool.py:489` | running item: its `_unit` start (`:534`); source step: `stepping` set before `iter()` **and** the first `next()` together (`:426`); queued: `_Workers.progress` | only an actual worker start or end (`serve`, `:270,287`); **defect F1**: `submit` (`:310`) also refreshes it, so any submission keeps a starved queued map alive; **F3**: `iter` and the first `next` share one window | items: no (`settled` checks `published <= due`, `:499`); source step: **yes, F3**: an overrun step is scheduled when the owner wakes after publication (`:434-448`) |
| Pool close | `pool.py:564` | `close_deadline = min(now, first_stop) + teardown_timeout_s`, shared by closers (`:558`, `fence`) | nothing (fixed) | n/a (abandon at cutoff) |
| Worker idle, `wait_released` | `pool.py:264,579` | none (untimed by design, listed in `tests/unbounded_waits.json`) | n/a | n/a |
| `Completion._wait` (read-ahead `value`, `wait_release`) | `storage/completion.py:112` | started: `run` start + window (`:71`); queued: `progress() + window` (`:107`); stop + interval; `clock.cutoff` | queued: only pool starts and ends; **F1**: `progress()` also moved by submissions, and the record's own admission is no floor | **yes, F4**: `value()` returns a result once `finished` is seen, whatever its publication time (`:119-125`); no seal time |
| Prefetch consumer wait | `storage/layer.py:666` | one shared `progress` (`:572`) | **F2**: moved by every load start (`:581`), every producer step (`:608`), deliveries (`:620`) and consumer pops (`:673`), so a blocked head load lives on while later loads start or the source steps; queued head: `read_pool.progress()` (submissions, F1) | loads: no seal or own deadline (a head load published after its window is delivered); steps: not checked |
| Prefetch release wait | `layer.py:683` | `now + teardown_timeout_s`, or the unit cutoff if the consumer gave up (`:681`) | **F5**: ignores `first_stop + teardown_timeout_s`; the consumer wait has no stop cutoff at all (base too) | n/a |
| Prefetch producer waits | `layer.py:613,627,637` | none (detached producer, listed `unbounded_waits.json:38-40`) | n/a; the consumer bounds them | n/a |
| Callers | `concepts/compute.py:200` (prefetch), `decode/shard.py:169`, `vlm/stage.py:967,1016` (read-ahead), `flags/inputs.py:129`, `layer.map_reads/map_writes` (ordered map) | inherit the rows above | | |

Shared activity clocks deriving deadlines: `_Workers.progress` (pool, read-ahead, prefetch queued head) and prefetch `progress`. Rule applied: each unit owns its deadline from its own start (an item; a source step from its own call; a load); a queued unit from its own admission, extended only by an actual worker start or end in its pool; every result or error sealed with its completion time and refused past its unit deadline whenever observed; consumer and release waits also end at `first_stop + runtime.teardown_timeout_s`, the release keeping the earlier consume cutoff. F6: confirmed fixed on main (`Dispatch.settle` raises `copy_diagnostic(self._cutoff)`, `vlm/client.py`); nothing done.

### Progress

1. Research re-read on `0f3007f9` (review, task file, pool, completion, layer prefetch and read-ahead, cancel, callers, docs, test double). Class audit written. Next: code.
2. Code in `pool.py`, `completion.py`, `layer.py`; ruff and mypy clean. New `tests/storage/test_map_unit_cutoffs.py`: 22 passed together with `test_map_unit_bound.py` on the fix; on a scratch copy of `0f3007f9` `src` (`.tmp/m1/base/src`, the only `src` diff is the three storage files): **11 failed, 2 passed** (the passing ones are the kept M4 test, already killed on base, and the in-window sanity test). Next: mutants.
3. Mutants (`.tmp/m1/mutants.py`, scratch copy `.tmp/m1/mut/src`, 4.7 MB): 7 of 8 killed on the first pass. M10 survived because it was equivalent: the release loop re-reads the stop on every wake, so the first-stop term in the initial cutoff did nothing. I removed that term and its replacement mutant M10b (the in-loop stop removed) is killed. Next: importer set.

### Changes and reasons

- **F1** `pool.py`: `_Workers.submit` no longer moves `progress` (only `serve` starts and ends do). The ordered map keeps an `admitted` deque of (index, admission time). Its oldest queued entry bounds the wait at `max(admission, pool progress) + window`. Started or published entries drop off the front (amortized, no scan). `Completion` gains `admitted` and bounds a queued record at `max(admitted, progress()) + window`.
- **F3** `pool.py` `step()`: `iter()` and each `next()` own a window from their own call. The overrun check runs under the condition in a `finally`, before the item is admitted or scheduled. A late `StopIteration` or late error therefore becomes `Unsettled ... step overran`, whenever the owner wakes. Late items were already refused through `settled` (own `due`); the reviewer's M4 test is kept.
- **F4** `completion.py`: `publish` and `fail` seal `sealed = time.monotonic()`. `value()` refuses a record with a window whose seal is past `deadline`: it discards the record and raises `Unsettled`. A record without a window (generic use) is unchanged.
- **F2** `layer.py` `prefetch`: the shared `progress` clock is gone. Each load is a `_Load` record (admitted, started, sealed), and the consumer's bound is the earliest of these:
  - the current source step's end;
  - the head load's own end (`started + window`, or while queued `max(admitted, read_pool.progress()) + window`);
  - the producer's in-between phase from its own start;
  - the first stop plus the teardown.

  When the producer waits for room, the consumer's take ends that wait, so the next phase starts at the take. Consumer think time is never a unit. A head load sealed after its window is refused (`Unsettled`), and a refused value becomes an orphan that the producer closes. Delivery stays in order.
- **F5** `layer.py`: the consumer wait includes `first_stop + teardown_timeout_s`. The release cutoff starts at `now + teardown`, takes the consume cutoff (`gave_up`) if one was observed, and re-reads the stop on every wake.
- Text: `docs/execution.md` "Teardown clocks", `profile/waits.py` registry text, the comments in `configs/curation.example.yaml`, `curation.dev.example.yaml`, `curation.dev.a6.yaml` and `curation.dev.a6-build.yaml`. Values are unchanged (1.7 s dev, 60 s overlays; decision 445).
- Call forms of the listed producer waits are unchanged (`tests/unbounded_waits.json:38-40` stay exact).

4. Importer set green (below); `test_hang_bounds.py` green with `PYTHONPATH` unset. Scratch removed. Done.

### Result and evidence

All pytest runs go through `.tmp/m1/run.ps1`. It checks free RAM and commit memory (>= 8 GB each; actual 11.7-12.8 GB RAM and 15.8-18.9 GB commit), then asserts the import origin under the given `src`. It sets `TEMP`/`TMP` to `.tmp/m1/t`, `--basetemp .tmp/m1/<x>`, `PYTHONNOUSERSITE`, `PYTHONDONTWRITEBYTECODE` and `-p no:cacheprovider`, and runs one pytest at a time through `test_slot.py`. Logs: `.tmp/m1/{importers,mutants,mutants2}.log` (cited, 42 KB with scripts).

| Check | Result |
|---|---|
| `test_map_unit_cutoffs.py` + `test_map_unit_bound.py`, fix | 22 passed (later 23 with the admission test, inside the importer run) |
| `test_map_unit_cutoffs.py` on `0f3007f9` scratch `src` | **11 failed**, 2 passed (kept M4 test; in-window keep test). Failures cover F1 (progress on submit, starved map under traffic), F2 (head load 2.0 s window), F3 (shared `iter`+`next` window; overrun iter/next/stop accepted), F4 (late value and late error returned), F5 (consumer waited the 2 s window; release took a fresh 0.4 s) |
| Mutants on changed lines (scratch copy) | 8 run, 7 killed (M1 submit moves progress, M2 no admission floor, M3 no step overrun check, M5 no seal check, M7 newest load as head, M9 consumer ignores stop, M10b release ignores stop); M10 equivalent, removed from the code (above) |
| Importer set: every `tests/` file that imports `curation.storage`, `storage.pool/layer/completion` or `profile.waits` (`git grep -l`, `.tmp/m1/importers.args`), plus `tests/storage`, `tests/concepts`, `test_unbounded_waits.py`, `test_hang_bounds.py`, `cli/test_fix3_structure.py`, `profile/test_examples_and_modes.py` (configs sweep), `profile/test_config_key_effect.py`; `--numprocesses=2` | **3622 passed, 7 skipped** in 2528 s |
| `tests/test_hang_bounds.py`, `PYTHONPATH` unset | 23 passed in 8.67 s |
| `ruff check`, `ruff format --check` (pool, layer, completion, waits, new test) | `All checks passed!`; `5 files already formatted` |
| mypy `--platform win32` / `linux` (same 5 files) | `Success: no issues found in 5 source files`, both |
| F6 | `tests/cli/test_fix3_structure.py` green in the importer run (fixed on main, `vlm/client.py:1253`) |

`not_run`: digest-pin suites (no pinned input changed: YAML edits are comments, the key stays out of every stage hash); Linux runtime, CI, live A6 (out of scope).

### Configuration audit (fix round 1)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Per-unit deadline of items, source steps, loads, queued units (admission-relative) and the late-seal refusal | `storage.map_timeout_s` | unchanged: `storage/settings.py:189` `local_interval`, `profile/model.py:668`, schema `:302` | values unchanged: base `deploy_required`, dev 1.7, A6 overlays 60; comments updated | override: `test_map_unit_cutoffs.py` (0.5 s, 1 s, 2 s via `BoundedPool(map_timeout_s=...)`, `Completion(window=...)`, `replace(settings, map_timeout_s=...)`); refusal: `test_examples_and_modes.py` (sentinel), `test_e2elarge_profiles.py`, invalid-wait tests, green in the importer run | configurable |
| Stop-relative cutoff of the prefetch consumer and release | `runtime.teardown_timeout_s` | unchanged `local_interval` | dev 0.3, deployment values elsewhere | override: F5 tests (0.2 s, 0.4 s via `replace(settings, teardown_timeout_s=...)`); refusal: same pre-existing wait tests | configurable |
| No finite bound; `min(..., default=begun + window)` | `math.inf`, `None`, the wait's own start | n/a | n/a | n/a | protocol-bound |
| `WINDOW`, `SLACK`, `HOLD`, step and clock-advance literals in tests | n/a | n/a | n/a | n/a | test-only |

### Handoff

- **Current status:** fix round 1 is done and uncommitted on `mapto`: 9 files modified, `tests/storage/test_map_unit_cutoffs.py` new, plus this file. Not reviewed.
- **What was already done:** class audit; F1-F5 fixed with one rule; 13 regression tests (11 fail on `0f3007f9`); 7 of 8 mutants killed (one equivalent, removed); importer set, hang bounds, lint, format and mypy on both platforms clean; F6 confirmed fixed on main.
- **What the next agent must do:** delta re-review of `pool.py` (`step`, `admitted`), `completion.py` (seal), `layer.py` `prefetch`, and the new tests. PM: values stay pending a per-unit measurement (decision 445).
- **What must not be repeated:** don't rerun the 42-minute importer set on these bytes. In `run.ps1`, pass `--numprocesses=2`, not `-n 2`: PowerShell binds `-n` to `-NoPath`. Write mutant files as bytes: `write_text` turns LF into CRLF on Windows.
- **Noticed, not done:** a prefetch source step that overruns has no dedicated deterministic test; the mutant that removes its check (`layer.py` `step`) was not run. Same for a late non-head prefetch load (`late()` always False).

## Fix round 2

Brief: fix Codex re-review 1 F7-F9 (FAIL on `5c13dad7`; review `.tmp/mapto-rv/review2.md`, kept). Scope approved (decision 468), so no Step 0 stop. Root cause (brief): no explicit per-unit state machine; a queued expiry is not latched, and an in-window seal keeps its start-relative deadline until the consumer takes it.

### Per-unit state table (S31, on `5c13dad7` bytes, before any fix)

| Unit and state | Clock starts | Clock stops | May renew it | Checked at (file:line) | Defect |
|---|---|---|---|---|---|
| Ordered-map item, **queued** | admission (`pool.py:454`, `admitted` deque) | worker start of this item (`_unit`, `:550-555`) | a genuine worker start or end in the same pool (`serve`, `:272`, `:289`), only while the interval is still live | owner wait `:501-504` (`max(admission, progress) + window`) | **F8**: no latch; a worker end after the gap writes `progress = now` (`:289`), the start (`:272`) too, and `_unit` (`:551`) gives a fresh start deadline without checking that the queue survived |
| Ordered-map item, **running** | `_unit` start (`:551`, `started` `:419-420`) | publication (`complete`, `:411`, pops `running`) | nothing (fixed) | owner `:500` (`running`), `settled` `:515-516` (`published <= due`) | none |
| Ordered-map item, **sealed / handed off** | publication | owner collects (`:537`) | n/a | `settled` `:516`; the owner loop ends on `exhausted and not pending` (`:498`) | none |
| Ordered-map source step | its own call (`step`, `:428`) | its return (`:433-435`) | nothing | owner `:500` (`stepping`); overrun refused `:434` | none |
| Read-ahead `Completion`, **queued** | `admitted` (`completion.py:45`) | `run` start (`:72-78`) | `progress()`, the pool's last worker start or end | owner `_wait` `:112-114` | **F8**: `run` (`:75-77`) starts the action with a fresh deadline without checking the queued deadline; `progress()` returns the latest event, so a gap is overwritten |
| Read-ahead, **running** | `run` start (`:77`) | seal (`publish`/`fail`, `:58`, `:67`) | nothing | `_wait` `:115`; a late seal is refused in `value()` `:128-132` | none |
| Read-ahead, **sealed / handed off** | seal | `value()` returns | n/a | `value()` `:128-137` | none |
| Prefetch load, **queued** | `_Load.admitted` (`layer.py:651`) | `timed` start (`:595-597`) | a read-pool worker start or end (`read_pool.progress()`), only while live | consumer `due()` `:625-626` | **F8**: as for the map: no latch, and `timed` (`:596`) starts without checking |
| Prefetch load, **running** | `timed` start (`:596`) | seal (`:601-602`) | nothing | `due()` `:627-628`; producer `late()` `:604-605`, `:663`, `:668` | none |
| Prefetch load, **sealed, waiting for the producer** | seal (`:602`) | the producer takes the future (`:659-671`) | n/a | `due()` `:627-628` still applies `started + window` | **F7**: an in-window seal keeps its start deadline while the producer fills the batch (steps `:644-654`); `timed` does not notify the consumer at the seal (`:601-602`) |
| Prefetch producer phases: source step, between units, awaiting the head, waiting for room | the step call (`:610`); the phase start (`between`, `:617`, `:662`, `:667`, `:683`); room (`:678`) | the step return; the next phase; the consumer's take (`:729-730`) | nothing; the take starts the next phase | `due()` `:622`; an overrun step is refused `:618-619` | the "awaiting the head" phase has no clock of its own (`between = None`, `:657`), so it borrows the head's start deadline (F7) |
| Prefetch value, **ready / delivered** | append (`:671`) | consumer pop (`:728`) | n/a | consumer loop `:720` | none (consumer think time is no unit) |
| Consumer and release waits | the wait start; the first stop | n/a | n/a | `due()` `:629-632`; release `:739-748` | none (F5 kept) |

Rules applied (brief): a queued unit is latched as expired at the latest at any worker start or end in its pool, refused before its action starts and on the owner wake path, and never revived; pool progress renews a queued unit only while it is live, and only from genuine starts and ends. A seal inside its window stops that unit's deadline and notifies the consumer. The producer handoff that follows is timed from its own phase: awaiting the head, from that wait's start or the seal, whichever is later. A seal after its deadline is still refused.

### Progress (round 2)

1. Research re-read on `5c13dad7`: both reviews, this file, pool, completion, layer prefetch and read-ahead, `cancel.wait_due`, the tests and the test double. Scratch copy `.tmp/m2/base/src` of the unchanged `src` (4.7 MB; `git diff --stat 5c13dad7 -- src` is empty). State table written. Next: code.
2. Code in `pool.py` (`_Workers.renew` latch, `queued_due`, `_unit` start check, owner bound), `completion.py` (`queue` callable, start check), `layer.py` (`timed` start check and seal notify, `awaiting` handoff phase in `due()`, read-ahead `queued_due`), text (F9). Tests: the new `test_map_unit_states.py` plus the F7 control in `test_map_unit_cutoffs.py`. On the fix, the 3 storage files and `test_fix3x2_findings.py`: 57 passed. On the base copy: 5 failed (the 4 F8 cases and F7), 16 passed. Next: lint, mutants, importer set.
3. Mutants (`.tmp/m2/mutants.py`, scratch copy `.tmp/m2/mut/src`, 4.7 MB): the first pass killed 6 of 8. M5 and M8 survived because no test woke an owner while a latched unit was still queued. The owner-path test is now parametrized over map, read-ahead and prefetch (a second held job keeps the unit queued), and the second pass killed 8 of 8. Next: importer set.

### Changes and reasons (round 2)

- **F8 latch** (`pool.py`): `_Workers` gets the pool's `window` (`map_timeout_s`). At each genuine worker start or end, `renew()` first checks the gap since the previous one. A gap of at least `window` latches `lapsed = now - window`: every unit admitted by then and still queued has expired. Then `renew()` sets `progress`. `queued_due(admitted)` returns the latched expiry for such a unit and `max(admitted, progress) + window` otherwise, so a later event never revives it. `lapsed` only grows, so the latest lapse alone answers "was any gap after this admission too long?" without a history or a scan. Submissions still never count (F1 kept).
- **Before the action starts:** `_unit` (map item), `Completion.run` (read-ahead) and prefetch `timed` refuse a unit when `now >= queued_due(admission)`. The worker start that runs the unit latches first, so that start never revives it, and the action is not called. `Completion.run` seals an `Unsettled` error. `_unit` and `timed` raise it. A refused prefetch load keeps `started = None`, so `late()` refuses it at the producer too.
- **Owner wake path:** the map owner bound, `Completion._wait` and the prefetch `due()` take `queued_due`, so a latched unit's bound stays in the past. `Completion`'s fourth argument is now `queue(admitted) -> deadline`, not `progress() -> time`; without it, the queued deadline is `admitted + window`, as before. `read_ahead` passes `read_pool.queued_due`. `BoundedPool.progress()` stays public (tests read it).
- **F7** (`layer.py`): `timed` notifies the consumer at the seal. In `due()`, a head sealed inside its window stops its start-relative deadline. The consumer is then bounded by the producer's own phase: a source step, the phase between units, or `awaiting` (the producer's wait for the head future), whose bound is `max(awaiting, sealed) + window`. A running head keeps `started + window`, and so does one sealed late (refused). A queued head takes `queued_due`.
- **F9** text: `docs/execution.md` "Teardown clocks", the `profile/waits.py` registry text and the comments in `configs/curation.example.yaml`, `curation.dev.example.yaml`, `curation.dev.a6.yaml` and `curation.dev.a6-build.yaml` now say that a running unit's deadline is fixed, and that any same-pool worker start or end renews a queued interval only while it is still live, then latches. Values are unchanged (1.7 s and 60 s, decision 445).
- Tests: the round-1 `Completion` cases pass `lambda admitted: admitted + 1.0`, and the `tests/cli/test_fix3x2_findings.py` double gets `queued_due = admitted + 5.0` (its loads start at once). Kept from earlier rounds: F1-F5, the stop-relative cutoff, ordered delivery, producer ownership of orphans, the shared close deadline, generic `Completion` and the A6 shape (all their tests are green).

### Configuration audit (fix round 2)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Per-unit deadline: running unit fixed from its start; queued unit from admission, renewed only while live, latched once expired; in-window seal ends the unit, handoff timed from the producer's phase | `storage.map_timeout_s` (the pool's `map_timeout_s` is also its queue window: `Storage` builds both pools from the same value, `layer.py:175-188`) | unchanged: `storage/settings.py:189` `local_interval`, `profile/model.py:668`, schema `:302` | values unchanged (base `deploy_required`, dev 1.7, A6 overlays 60); comments clarified (F9) | override: `test_map_unit_states.py` (1.0 s via `BoundedPool(map_timeout_s=...)` and `replace(settings, map_timeout_s=...)`), the F7 control (0.5 s); refusal: unchanged sentinel and invalid-wait tests (`test_examples_and_modes.py`, `test_e2elarge_profiles.py`), run in the importer set | configurable |
| No lapse yet | `-math.inf` initial `lapsed`/`lapse_from` | n/a | n/a | n/a | protocol-bound (the absence of a lapse) |
| `WINDOW`, `JUMP`, `HOLD`, the 0.05 s and 5 s test waits, the double's `admitted + 5.0` | tests only | n/a | n/a | n/a | test-only |

4. Importer set (117 paths, `.tmp/m2/importers.args`, `--numprocesses=2`): admitted to the slot at about 21:13, still 28% done at the 90-minute background limit, stopped there (22:33); no process left. Round 1's set took 42 min in all. One `F` showed at about 1%; `-q` names a failure only in the summary, so the test is unknown. A diagnostic rerun of the first 8 files with `--durations` never got the slot in 20 min (limit 1, at least 6 other sessions waiting), and was stopped. Scratch removed (`.tmp/m2` keeps 40 KB of scripts and logs). Step budget spent: stopped here (rule 17).

5. QA feedback (decision 493: the long importer set runs once, at premerge, by the PM; not here). `.tmp/m2/qa.ps1`, through `run.ps1 -Src src` and the slot, in a background job with a 2-hour limit. (a) The first 7 entries of `.tmp/m2/importers.args`, `tests/apply/apply_helpers.py` to `tests/cli/test_curate_fix6.py`, with `-v --tb=short --durations=15 --numprocesses=2`: **58 passed, 1 skipped** in 199 s (`.tmp/m2/qa-first.log`). The early `F` did not reproduce, so no test can be named and there was nothing to run on base. The slowest items were cancel and exit subprocess tests (23.5 s, 19.1 s) and `test_apply_currency_d.py` setups (8-15 s each). (b) `tests/profile/test_examples_and_modes.py` (configs sweep) and `tests/profile/test_config_key_effect.py`: **112 passed** in 1661 s (`.tmp/m2/qa-configs.log`). (c) `tests/test_hang_bounds.py`, `PYTHONPATH` unset: **not_run**, refused twice by the memory gate (RAM 8.1 GB, commit 6.9 GB at 01:15; then RAM 7.4 GB, commit 5.4 GB); `.tmp/m2/qa-hang.log`.
6. Slowdown, recorded as is: round 1's set (143 entries) took 42 min. Round 2's set (117 paths, a superset) reached 28% in 80 min while another session's tests and mutants used the same CPU. The PM measured a second project pytest running outside the slot from 22:57. Contention is therefore a lead, not a proven cause. The first files alone took 199 s here, against no per-file baseline from round 1. The early `F` stays unidentified: it did not recur in its own files run alone, so it is plausibly load-dependent, and that is unproven too.

### Result and evidence (round 2)

Every pytest goes through `.tmp/m2/run.ps1` (free RAM and commit >= 8 GB: 10.1-12.2 GB RAM and 14.8-17.6 GB commit; import origin asserted; `TEMP`/`TMP` `.tmp/m2/t`; `--basetemp .tmp/m2/<x>`; one pytest at a time through `test_slot.py`).

| Check | Result |
|---|---|
| `test_map_unit_states.py`, `test_map_unit_cutoffs.py`, `test_map_unit_bound.py`, `tests/cli/test_fix3x2_findings.py` on the fix | **57 passed** in 15.85 s; after the owner-path parametrization, `test_map_unit_states.py` **8 passed** in 0.88 s |
| The same new tests on the base copy of `5c13dad7` | **6 failed, 2 passed** for `test_map_unit_states.py`: F8 map, read-ahead and prefetch `DID NOT RAISE Unsettled` (they returned `too late`), and owner path x3 (`bound = now + 1.0`, renewed). F7 control in `test_map_unit_cutoffs.py`: **failed** (Unsettled). The two missing-test cases (prefetch step overrun, late non-head load) pass on base, as the re-review found |
| Mutants (8, scratch copy) | **8 killed** on the second pass (M1 no latch, M2 `_unit` runs an expired item, M3 map owner bound from latest progress, M4 `Completion.run` ignores expiry, M5 no queued bound in `Completion._wait`, M6 prefetch `timed` runs an expired load, M7 in-window seal keeps its start deadline, M8 prefetch consumer queued bound from latest progress); the first pass left M5 and M8 alive (see step 3) |
| `ruff check --no-cache`, `ruff format --check --no-cache` (pool, layer, completion, waits, the 3 changed tests) | `All checks passed!`; `7 files already formatted` (and `1 file already formatted` for the last edit) |
| mypy `--platform win32` / `linux` (pool, layer, completion, waits) | `Success: no issues found in 4 source files`, both |
| Importer set | **not completed**: 28% after 80 min, one unidentified `F` at about 1% (step 4); by decision 493 the PM runs it at premerge |
| First importer files (`-v --durations=15`) | **58 passed, 1 skipped** in 199 s: the early `F` did not reproduce (step 5) |
| Configs sweep + `test_config_key_effect.py` | **112 passed** in 1661 s |

`not_run`: the rest of the importer set (decision 493: premerge, PM); `tests/test_hang_bounds.py` with `PYTHONPATH` unset (memory gate: commit 6.9 GB, then 5.4 GB, below the 8 GB floor); digest-pin suites (no pinned input changed); Linux runtime, CI and live A6 (out of scope).

Stage hashes: the key stays excluded (`profile/reads.py:579`, `experiments/e2elarge/spec.py:468`). The YAML edits are comments only and `waits.py` changes a description string, so no pinned digest input changed and the digest-pin suites are `not_run` (brief).

### Handoff (round 2)

- **Current status:** F7-F9 done, uncommitted on `mapto` (12 modified files plus the new `tests/storage/test_map_unit_states.py`), ready for the delta review. The early importer `F` did not reproduce in its own files (58 passed, 1 skipped), and the configs sweep and `test_config_key_effect.py` are green. Open: `test_hang_bounds.py` with `PYTHONPATH` unset (`not_run`, memory gate) and the full importer set (decision 493: the PM, at premerge).
- **What was already done:** the state table; the latched queue expiry (`_Workers.renew`/`queued_due`) checked at the unit start and on all three owner paths; the in-window seal ending the prefetch head's deadline, with the handoff timed from the producer's `awaiting` phase; F9 text; regression tests failing on base (F8 x3, owner path x3, F7) plus the two missing prefetch tests; 8 of 8 mutants killed; lint, format and mypy clean on both platforms.
- **What the next agent must do:** the delta review of `pool.py` (`renew`, `queued_due`, `_unit`, the owner bound), `completion.py` (`queue`, the `run` check), `layer.py` (`timed`, `due()`/`awaiting`, `read_ahead`) and the new tests. Run `tests/test_hang_bounds.py` with `PYTHONPATH` unset once there is at least 8 GB of RAM and commit memory free. PM: run the importer set at premerge (decision 493) with `-v`, so an intermittent failure is named.
- **What must not be repeated:** in `run.ps1`, pass `-Src src` explicitly (a test path given first binds to `-Src`). Its `*>` log is UTF-16: read it with `Get-Content -Encoding Unicode`, not grep. Don't launch the importer set with a 90-minute background limit while the slot is contended: it gets stopped. Use `-v` (or `--tb=line`) so a stopped run has already named its failures. Don't rerun the first importer files or the configs sweep on these bytes (green above). Don't run the whole importer set in a fix round (decision 493).
- **Noticed, not done:** `[eol-warning]` that `tasks/STATUS.md` has CRLF line endings (PM-owned; I did not touch it).

## Fix round 3

Brief: fix Codex re-review 2 F10 (P2) and F11 (P3) (FAIL on `cd428aa0`; review `.tmp/mapto-rv/review3.md`, kept). Last counted round. Step 0 is the RCA and class audit below (fix round of an approved task: no stop).

### Root cause (S31, on `cd428aa0` bytes, before any edit)

- **F10:** the latch and the expiry test use different arithmetic. `_Workers.renew` (`pool.py:263-264`) detects the gap by addition (`now >= progress + window`) but stores the membership threshold by subtraction (`lapsed = now - window`), and `queued_due` (`:270`) tests membership as `admitted <= lapsed`. Every start check and owner wait (`pool.py:584`, `completion.py:83`, `layer.py:600`, `cancel.wait_due` `cancel.py:243`) tests expiry by addition (`now >= admitted + window`). For `admitted + window == now` in float, `now - window` can round below `admitted` (32768.9999997 - 1.0 = 32767.999999699998 < 32767.9999997), so the unit is not latched, `queued_due` falls through to `max(admitted, progress) + window` with `progress = now`, and the expired unit runs. The fix must state membership and expiry with the same forward sum: a unit admitted at `a` is expired by a gap from `f` to `t` iff `max(a, f) + window <= t`. Float addition is monotonic, so this also agrees with the gap test `f + window <= t` (if `a > f` then `fl(a + w) >= fl(f + w)`).
- **F11:** one `(lapsed, lapse_from)` pair holds only the latest lapse. A second gap overwrites it (`:264`), and `queued_due` then answers a unit latched by the first gap from the second gap's start (`max(a, lapse_from_2) + window`), so the reported cutoff moves later (1.000 s to 3.000 s). A latched expiry is a property of the unit (its first latching gap after admission), so the pool must keep every latching gap that a still-queued unit can need, in order, and answer with the first one.

### Class audit: every comparison of a time with a deadline or cutoff (on `cd428aa0`)

Clock: `time.monotonic()` everywhere (each module's `time`); latch read and written under the pool condition (`cancel.publications`). Expected rules: a unit at or past its deadline never starts (`now >= due` refuses); an end exactly at its deadline is in time (`<=` accepted, `>` refused); a latched cutoff never moves; a stop cutoff only moves earlier.

| # | file:line | Comparison | Rule | Verdict |
|---|---|---|---|---|
| 1 | `pool.py:107` | `Borrow.check`: `now >= deadline` (or revoked) | start/use at deadline refused | ok |
| 2 | `pool.py:263` | gap test `now >= progress + window` (sum) | latch at equality | ok |
| 3 | `pool.py:264` | `lapsed = now - window` (difference), single pair overwritten | same sum as the expiry test; first latch kept | **defect F10, F11** |
| 4 | `pool.py:270-272` | membership `admitted <= lapsed`; answer from the latest pair | `max(a, f) + window <= t`, first latching gap | **defect F10, F11** |
| 5 | `pool.py:457`, `:463` | source step `end = min(limit, now + window)`; refused if `now > end` | end at deadline in time | ok |
| 6 | `pool.py:524-527`, `:542` | owner cutoff `min(limit, close_deadline)`, `stop + teardown`, `now + teardown` (min only) | stop cutoff only earlier | ok |
| 7 | `pool.py:530-534` | owner bound: `min(cutoff, running, stepping, queued_due(oldest queued))` | reads the latch (row 4) | ok once row 4 is fixed |
| 8 | `pool.py:536`, `:618`; `completion.py:129`; `layer.py:736`, `:760` | `cancel.wait_due`: `now >= deadline` returns False (`cancel.py:243`) | expiry at equality | ok |
| 9 | `pool.py:546` | `settled`: `published <= min(cutoff, due)` | end at deadline in time | ok |
| 10 | `pool.py:584-588` | `_unit` start: `now >= queued_due(admission)` refuses; `end = min(scope.deadline, now + window)` | reads the latch (row 4) | ok once row 4 is fixed |
| 11 | `pool.py:603`, `:612` | close deadline `min(existing, new)`; `min(now, first_stop) + teardown` | only earlier | ok |
| 12 | `completion.py:26-27` | `StopClock.stop`: `min(now, first_stop) + interval`, kept by `min` | only earlier | ok |
| 13 | `completion.py:76` | `queued_due`: `queue(admitted)` or `admitted + window` | reads the latch (row 4) | ok once row 4 is fixed |
| 14 | `completion.py:82-90` | `run`: `now >= queued` refuses; `deadline = now + window` | start at deadline refused | ok |
| 15 | `completion.py:124-128` | owner limits: `deadline`, `queued_due` while not started, `clock.cutoff`, `stop + interval` | reads the latch (row 4); a refused record is `finished`, so it is not re-read | ok once row 4 is fixed |
| 16 | `completion.py:140` | `value()`: `sealed > deadline` refused | end at deadline in time | ok |
| 17 | `layer.py:599-603` | `timed`: `now >= queued_due(admitted)` refuses; `started = now` | start at deadline refused | ok, but a refused load keeps `started = None`, so the consumer's `due()` (row 20) re-reads the pool latch for it after the refusal: the fix must not let that answer move (see changes) |
| 18 | `layer.py:613` | `late`: `sealed > started + window` (or never started/sealed) | end at deadline in time | ok |
| 19 | `layer.py:618`, `:626` | step `end = now + window`; refused if `between > end` | end at deadline in time | ok |
| 20 | `layer.py:629-644` | consumer `due()`: `stepping`, `between + window`, `queued_due(head)`, `started + window`, `max(awaiting, sealed) + window`, `stop + teardown`, `begun + window` | reads the latch (row 4) | ok once rows 4 and 17 are fixed |
| 21 | `layer.py:753-760` | release cutoff `now + teardown`, `min(gave_up)`, `min(stop + teardown)` | only earlier | ok |

Fix for the class (rows 3, 4, 17): `_Workers` keeps the latching gaps as an ordered list of `(from, to)` event pairs (append only, under the condition). `queued_due(a)` takes the first gap with `to >= a` (bisect on `to`): if `max(a, from) + window <= to` it is the expiry; otherwise the next gap (its `from >= a`, so it always latches). With no latching gap, `max(a, progress) + window`, as before. A latched answer is a function of its first gap only, so later gaps never move it. Bound: the list is cleared when the pool drains (a worker end with no queued job and no running worker: no unit of this pool is queued or between its pop and its start check), so it holds at most one entry per gap within one busy period. A refused prefetch load records its expiry on the `_Load`, so the consumer's bound for it never re-reads the pool after the pool drains.

### Progress (round 3)

1. Research re-read on `cd428aa0` (review3, "Fix round 2", pool, completion, layer, `cancel.wait_due`, the three test files); RCA and class audit above. Fix: `pool.py` (`_Workers.lapse_from`/`lapse_to`, `renew`, `queued_due`), `layer.py` (`_Load.expired`, `timed`, `due()`). Tests appended to `test_map_unit_states.py`: F10 exact boundary x3, F11 two gaps x3, drained-pool latch clearing. Runner `.tmp/m3/run.ps1` (copy of round 2's, `.tmp/m3/` scratch). Next: run on the fix, then on a base copy.
2. Added an exhaustive reference test (every sequence of up to four events with gaps of 0.5, 1 or 2 windows or exactly at the unit's cutoff, three admission offsets, rounding-prone base time; `queued_due` against a direct simulation) and a spy assertion that the prefetch consumer never re-reads the pool for a refused load. ruff and format on the three files: `All checks passed!`, `1 file already formatted` (after one reformat of `_owner_of`); mypy win32 and linux on pool and layer: `Success: no issues found in 2 source files`. Base copy `.tmp/m3/base/src` (4.7 MB, pool and layer from `cd428aa0`), mutant copy `.tmp/m3/mut/src` (4.7 MB), 7 mutants in `.tmp/m3/mutants.py`. The first pytest is queued behind another session's slot (limit 1). Next: fix run, base run, mutants.
3. `.tmp/m3/seq.ps1` (log `.tmp/m3/seq.log`): fix set 81 passed; new tests on base 8 failed; mutants 7 of 7 killed. The hang run in that sequence was mis-bound: without `-Src` the test path bound to `-Src` (the round-2 warning, repeated by me), so pytest collected the whole tree with `PYTHONPATH` unset: 113 collection errors in 881 s, no test of `test_hang_bounds.py` run. Rerun with `-Src src -NoPath` (`.tmp/m3/hang.log`).

### Changes and reasons (round 3)

- **F10, F11** (`pool.py` `_Workers`): the single `(lapsed, lapse_from)` pair is replaced by the ordered lists `lapse_from`/`lapse_to` of every latching gap. `renew()` appends a gap when `progress + window <= now` (forward sum, unchanged test). `queued_due(a)` bisects for the first gap ending at or after `a`: its expiry `max(a, from) + window` counts when it is `<= to` (the forward sum the start checks and `cancel.wait_due` use, so a unit due exactly at the event is latched); otherwise the next gap answers (`from + window`, it starts after `a`); with none, `max(a, progress) + window` as before. A later gap never changes an earlier answer, so the first latched cutoff stays. Rejected: keeping a subtracted threshold with an epsilon (still a second arithmetic), and per-unit expiry scans at each latch (O(queue) per gap).
- **Bound** (`renew()`): the lists are cleared when the pool drains (an end with no queued job and no running worker). At that point no unit of the pool is queued or between its pop and its start check (`running` counts popped jobs, raised under the same condition). Residual, an assumption: a unit whose owner recorded its admission but had not yet submitted it when the pool drained, and that stays unsubmitted for a whole window, loses its latch; its owner's own timed wait still ends at that unit's bound. This needs a stall of one window between two adjacent statements of the producer.
- **Refused prefetch load** (`layer.py`): `_Load.expired` records the latched expiry when `timed` refuses the load. The consumer's `due()` uses it instead of re-reading the pool (which may have drained and dropped its latches), so that cutoff never moves either.
- **Tests** (`tests/storage/test_map_unit_states.py`, appended): F10 exact boundary on map, read-ahead and prefetch (progress 32766.0 s, admission 32767.9999997 s, holder ends at `admission + 1.0`; the prefetch case also asserts that the consumer makes no `queued_due` call after the refusal); F11 two gaps on all three paths (the owner's bound is exactly `admission + window`); an exhaustive reference test of `queued_due` against a direct simulation (every event sequence up to length four over four gap kinds, including events at exactly the unit's cutoff; the test asserts more than 300 valid cases); the drained pool clears its latches. Doubles: the private clock, the private-clock wait, the thread hook and the spy are labelled in the file.
- Docs: none changed. `docs/execution.md` and `profile/waits.py` say "an expired queue is latched", which stays true; no value or key changed.

### Configuration audit (fix round 3)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Queued-unit latch: first latching gap kept, forward-sum membership, cleared on drain | `storage.map_timeout_s` (unchanged; the pool's window) | unchanged: `storage/settings.py:189` `local_interval` | values unchanged (base `deploy_required`, dev 1.7, A6 overlays 60) | override: the new tests (1.0 s via `BoundedPool(map_timeout_s=...)` and `replace(settings, map_timeout_s=...)`); refusal: unchanged sentinel and invalid-wait tests (round 2, 112 passed, not rerun: no profile value or pinned input changed) | configurable |
| Empty latch lists, `_Load.expired = None` | n/a | n/a | n/a | n/a | protocol-bound (absence of a latch) |
| `EDGE_PROGRESS`, `EDGE_ADMISSION`, the reference steps and offsets, `edge` marker | tests only | n/a | n/a | n/a | test-only |

No new key. The configs sweep, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth` and the digest-pin suites are not needed: no profile value, comment or pinned input changed in this round.

### Result and evidence (round 3)

Every pytest through `.tmp/m3/run.ps1` (memory gate, import origin asserted, `TEMP`/`TMP` `.tmp/m3/t`, `--basetemp .tmp/m3/<x>`, `test_slot.py`, serial).

| Check | Result |
|---|---|
| New tests on the fix (first run, `-k` new boundary, two-gap, drain) | **7 passed** (RAM 10.9 GB, commit 16.8 GB) |
| Scoped set on the fix: the 3 storage files, `test_fix3x2_findings.py`, `test_unbounded_waits.py`, `test_fix3_structure.py` | **81 passed** in 58.38 s (RAM 12.7 GB, commit 19.2 GB) |
| The 8 new tests on the base copy of `cd428aa0` | **8 failed**: F10 x3 (each action ran), F11 x3 (bound `admission + 3.0`), reference (e.g. `32769.9999997 != 32768.9999997` for an event exactly at the cutoff), drain test (`AttributeError: lapse_to`, white-box: it has no behaviour on base) |
| Mutants (7, scratch copy `.tmp/m3/mut/src`) | **7 killed**: M1 subtracted membership, M2 latest gap only, M3 no next-gap fallback, M4 latches never dropped, M5 dropped at a start, M6 refused load's expiry ignored, M7 strict gap test |
| ruff / format (pool, layer, the test file) | `All checks passed!`; first `1 file would be reformatted, 2 files already formatted` (the test file), after the fix `1 file already formatted` |
| mypy `--platform win32` / `linux` (pool, layer) | `Success: no issues found in 2 source files`, both |
| `tests/test_hang_bounds.py`, `PYTHONPATH` unset (`-Src src -NoPath`) | **23 passed** in 12.89 s (RAM 11.4 GB, commit 17 GB) |

`not_run`: the importer set (decision 493: the PM, at premerge); the configs sweep, config-key effect, evidence-hash, JSON-depth and digest-pin suites (no value or pinned input changed); Linux runtime, CI, live A6 (out of scope).

Scratch: `.tmp/m3/base` and `.tmp/m3/mut` (4.7 MB each) and the pytest basetemps removed; kept `.tmp/m3/` scripts and logs (`run.ps1`, `seq.ps1`, `mutants.py`, `seq.log`, `hang.log`).

### Handoff (round 3)

- **Current status:** F10 and F11 fixed, uncommitted on `mapto` (`pool.py`, `layer.py`, `test_map_unit_states.py`, this file), ready for the delta review.
- **What was already done:** RCA and the 21-row class audit; one arithmetic for latch membership and expiry; every latching gap kept in order and the first one answering; the drain bound; the refused prefetch load keeping its expiry; 8 regression tests failing on `cd428aa0`; 7 of 7 mutants killed; lint, format, mypy clean on both platforms.
- **What the next agent must do:** review the delta of `_Workers.renew`/`queued_due`, `_Load.expired` and `due()`, and the residual (an admitted but unsubmitted unit across a drain). PM: the importer set at premerge (decision 493).
- **What must not be repeated:** in `run.ps1`, always pass `-Src` explicitly, also with `-NoPath` (a test path binds to `-Src`, and pytest then collects the whole tree: 881 s lost). Don't rerun the configs sweep or digest pins for this delta (no value changed).

## Redesign Step 0 (decision 498)

Brief: Codex review4 FAIL on `8a6d0610` (F12, F13 P2, `.tmp/mapto-rv/review4.md`); three counted rounds spent; the user chose a redesign (decision 498: each admission registers its first deadline atomically with its queue entry; the pool keeps no gap list). Step 0 only, no code; a Codex reader checks it (decision 497). R-031, R-037, R-040; decisions 445, 464, 468, 493, 497, 498. Read on `8a6d0610` bytes: `pool.py`, `completion.py`, `layer.py` (`prefetch`, `read_ahead`), the callers (`rg "Completion\(|map_timeout_s"`: `decode/shard.py:148,225` and `vlm/stage.py:899` use generic `Completion` without a window; `flags/inputs.py:129` builds a `BoundedPool`; the rest are profile reads and tests), the three `tests/storage/test_map_unit_*.py`, `tests/cli/test_fix3x2_findings.py:528-540`, `tests/unbounded_waits.json:36-43`, `tests/cli/test_fix3_structure.py:45`, all four reviews, this file and `docs/execution.md:78`. Recall (`recall.py build/search`, `.tmp/mapto-s0/`): nothing on 497 or 498 beyond the brief.

**Verdict: the atomic registration is necessary but not sufficient.** It closes F12's admission-to-enqueue gap. Alone, it cannot carry the semantics `docs/execution.md:78` and decision 468 require: a queued unit is renewed by pool progress while live (FIFO behind healthy work is no fault, and `_map` queues every item at once with no backpressure). A fixed first deadline would fail the A6 shape (1,417 items on one worker at 1.7 s), and renewal without a stored per-unit latch brings F8, F10 and F11 back. Four more pieces are needed (section 2): the latch stored on the unit by the event that expires it; the start check in the same critical section as the pop; every reader using only its unit's record; and the prefetch registration refusing after a stop or a consumer give-up.

### 1. Root cause of F7-F13

The rule "a queued unit's deadline is renewed by pool events while live, then final" is a property of each unit. Since round 1 it has been stored as pool-wide data (`progress`, then `lapsed`, then `lapse_from`/`lapse_to`) and recomputed at every read by four readers: the map owner, `Completion._wait`, the prefetch `due()`, and three separate start checks (`_unit`, `Completion.run`, `timed`). The unit's own registration was split: owners stamped admission (`pool.py:496`, `completion.py:46`, `layer.py:667`) before the pool queue held the job (`pool.py:343`), and prefetch appended to `loads` after `submit` (`layer.py:668-670`). Each round changed the inputs of the recomputation, not where the answer lives, so each fix opened a new path in which pool data changed under a unit that could still ask:

| Round | Fix | Why it reopened |
|---|---|---|
| 1 (F1-F5) | pool `progress` clock; deadline `max(admitted, progress) + window` computed at read time | expiry was never recorded, so a later worker event revived an expired unit (**F8**); the prefetch head's "sealed in window" was not a state, so the start deadline kept running (**F7**); the docs described the implicit rule ambiguously (**F9**) |
| 2 (F7-F9) | one pool-level latch `lapsed = now - window` | a second arithmetic beside the forward sum of every start check (**F10**, rounding); one slot overwritten by the next gap (**F11**) |
| 3 (F10, F11) | pool history of every latching gap, cleared at a full drain | history must cover every unit that can still ask, so reclamation needs a moment when none can. A drain is wrong both ways: a unit stamped but not yet queued can still ask (**F12**), and a held worker prevents any drain (**F13**, one entry per map) |

Bug class: **a per-unit deadline derived on read from shared mutable pool history, plus a non-atomic registration.** Fix the class, not the instance: the answer is a field of the unit, written once at the transition that decides it, under the pool condition; nothing outside the unit is consulted once it is final.

### 2. Invariant and unit state

**Invariant.** Every timed unit is in exactly one state at all times: queued, expired, running or sealed. Each state has a deadline stored on the unit (`Ticket`) or derivable only from the unit's own fields and the pool's current `progress`. A unit enters "queued" (admission stamped) in the same critical section that appends its job. The first worker event at or after its queued deadline `max(admitted, progress) + window` latches that value onto the unit before `progress` moves, and a latched or started deadline is never recomputed.

`Ticket` (new, `pool.py`; slots dataclass, written only under `cancel.publications`, which is `_Workers.condition`):

| Field | Set by | Meaning |
|---|---|---|
| `name` | owner | diagnostic only |
| `admitted: float` | `_Workers.submit`, under the lock, at `jobs.append` | start of the queued interval |
| `expired: float \| None` | `_Workers.renew` (the latching event) | the latched queued cutoff, final |
| `started: float \| None` | `_Workers.serve` at the pop, same section as the expiry check | start of the fixed running deadline `started + window` |

`Ticket.due(progress, window)`: `expired` if set, else `started + window` if started, else `max(admitted, progress) + window`. The forward sum is the only arithmetic; `cancel.wait_due` and the pop check compare `now >= due` (F10 by construction).

Pool state (`_Workers`): `progress` (kept, F1: only starts and ends), `jobs` (each entry gains its ticket or `None` for untimed `submit`), and `live: deque[Ticket]`, the unexpired queued tickets in admission order. `live` is a subset of `jobs`: entries are appended in the same section and stamped with a nondecreasing clock, so latched tickets always form a prefix of the timed jobs. **No gap list.** `renew(now)`: while `live` and `live[0].due(progress) <= now`: latch `expired = due`, `popleft`; then `progress = now`. Because due is nondecreasing along `live`, the walk stops at the first live ticket. Each ticket is latched at most once, so the cost is amortized O(1) per ticket, and memory is bounded by the queued jobs (F13). Pop in `serve`, one section: `renew(now)` (the start event latches first, as now), then for a timed job: if `expired` is set, refuse (the future gets `Unsettled(... expired in the queue at {expired})` and the action never runs); else `live.popleft()` (its identity is asserted: it is the front) and `started = now`. Each record's seal (`published`, `Completion.sealed`, `_Load.sealed`) is unchanged.

### 3. Uses

- **Ordered map** (`BoundedPool._map`): `produce` registers in one section: `stepping` stays at the step's end until this section, then `scope.check()`, `errors` check, `pending.add`, `ticket` creation, `state.submit(action, ticket)` (re-entrant lock), `admitted.append((index, ticket))`, `scheduled[index] = future`. The section then sets `stepping = now + window` as the producer's between-units phase (prefetch's `between`; the next `step()` replaces it). The owner is then always bounded by a producer phase, and the base's unclocked stretch from registration to the next step is gone. `skip` becomes dead (no error can appear between the check and `scheduled`) and goes. `add_done_callback` stays outside the lock. The owner bound uses `admitted[0]`'s `ticket.due(progress)`. Entries leave the front once `index in due` or `index not in pending`, so an item popped but not yet inside `_unit` is bounded by `started + window`. `_unit` drops its own expiry check (the pop refused it already) and takes `end = min(scope.deadline, ticket.started + window)`. Nested inline maps carry no ticket, as now.
- **Read-ahead** (`read_ahead`, `Completion`): `Completion(name, clock, window, queue)` takes `queue: Callable[[], float] | None`, a zero-argument reader of the queued deadline, now `lambda: read_pool.queue_due(ticket)`. `admitted` stays only for a windowed record without `queue` (tests). `read_ahead` builds the record, then `read_pool.enqueue(ticket, record.run, leased)`. `run` takes `deadline = ticket.started + window` and loses its expiry branch. The done callback (now `cancelled`) also seals a pool refusal: `ticket.expired is not None and not record.started` → `record.refuse(ticket.expired)`. That reads the ticket, never `future.exception()`, so `tests/unbounded_waits.json` gets no new call form.
- **Prefetch:** the producer registers in one `cancel.publications` section: if `stopped or gave_up is not None`, it ends (review F12: no submission after a stop or the consumer's give-up); else ticket, `enqueue(ticket, timed, item, unit)`, `pending.append`, `loads.append(unit)`. Today `loads` is appended after `submit`. The consumer sets `stopped = True` in the same section as `gave_up`, before it raises. `_Load` keeps `sealed` and gains `ticket`; `started` and `expired` move to the ticket. `due()` takes `head.ticket.due(progress)` for an unstarted head, and `late()` reads `ticket.started`. `timed` loses its expiry check. A refused load's future raises `Unsettled`, and the producer's existing `late(loads.popleft())` path handles it, so the call forms `future.result` and `pending.popleft().result` (`unbounded_waits.json:39-40`) stay exact.
- **Drain:** nothing special. No history exists to drop, and a ticket is answered by its own fields.
- **Close, fence, stop:** unchanged (`close_deadline`, first-stop cutoffs, F5). A job popped while stopped is cancelled as now; its ticket leaves `live` at the pop.
- **Generic `Completion` without a window** (`decode/shard.py`, `vlm/stage.py`, `test_cifix6_completion.py`): no ticket, no queue, no seal check, unchanged.
- **Public API:** `BoundedPool.queued_due(admitted)` is replaced by `queue_due(ticket)` and `enqueue(ticket, fn, *args)`. `submit` and `progress()` are kept. The only production caller is `layer.py`.

### 4. Tests

Stay unchanged (public API, or private attributes the design keeps: `_state.jobs`, `running`, `borrows`, `progress`): all 9 in `test_map_unit_bound.py`. In `test_map_unit_cutoffs.py`: submission never moves progress (F1), starved map under traffic (F1), queued window from its own admission, later loads never extend a blocked head (F2), in-window head through batch fill (F7), `iter`/first `next` windows (F3), step overrun `[iter, next, stop]` (F3), late item before the owner wakes (M4), consumer stop cutoff (F5), release keeps the stop cutoff (F5). In `test_map_unit_states.py`: map, read-ahead and prefetch expired-never-runs (F8), owner wake path `[map, read-ahead, prefetch]` (F8), prefetch step overrun, late non-head load, two gaps `[3]` (F11). Outside these files: `test_storage_pool.py`, `test_storage_close.py`, `test_cr1_publication.py`, `test_cifix6_completion.py`, `flags/test_cr1_indexed.py`, `test_unbounded_waits.py`, `cli/test_fix3_structure.py` (key `_Workers.serve` kept) and `test_hang_bounds.py`.

Change:
- `test_map_unit_cutoffs.py` late seal `[value, error]` (F4) and in-window or no-window kept: `Completion(..., lambda admitted: admitted + 1.0)` becomes a zero-argument `queue`.
- `test_map_unit_states.py` exact boundary `[3]` (F10): the prefetch spy wraps `queue_due(ticket)`, not `queued_due(admitted)`, and keeps the assertion that the consumer never re-reads the pool after the refusal.
- `test_map_unit_states.py` direct-simulation reference: it drives `_Workers.renew` with several registered tickets interleaved with events, compares each ticket's `due` with `_reference_due`, and keeps the exhaustive short sequences. A Hypothesis property over longer sequences is added (derandomized `ci` profile; whether Hypothesis is installed in the `.venv` is checked at build).
- `tests/cli/test_fix3x2_findings.py:528-540`: the `ThreadPoolExecutor` double with `queued_due` becomes a real `BoundedPool(2, ...)`, since a ticket needs a pool that stamps it.

Go: `test_a_drained_pool_drops_its_latches` (asserts `lapse_from`/`lapse_to`, which no longer exist). The F13 test replaces it.

New. Each must fail on a scratch copy of the `8a6d0610` `src` and pass after:

| Finding | New test (`tests/storage/test_map_unit_tickets.py`) | Fails on `8a6d0610` because |
|---|---|---|
| F12 map, read-ahead, prefetch (`[3]`) | review4's schedule (private clock, admission 100 s, latch at 102 s, drain, resume). Park hook: `_Workers.submit` entry, with a bounded wall wait, since on the redesign the hook runs inside the registration section. Assert the invariant from observed owner bounds (spy on `cancel.wait_due`): once a bound the owner observed has expired it never moves later, and the action never starts at or after it | the bound moved from 101 s to 103 s and the action ran |
| F12 prefetch after give-up | the real consumer wait times out on a queued head; the producer resumes afterwards; assert zero load calls after `gave_up` and no new submission | the load ran once after the consumer returned |
| F13 | one worker held in a two-worker pool, serial one-item maps with two-window private-clock gaps; `tracemalloc` bytes retained by `storage/pool.py` after 1,024 maps minus after 128 maps stays under a fixed allowance (test-only); plus `len(live) <= len(jobs)` at each sample | history grows by one gap per map (review4: 85,640 bytes at 2,048) |
| Invariant | the producer's between phase bounds the map owner after registration (owner bound finite while all items are done and the producer is parked after registration) | **passes on base** (a control: the base's stretch is code-bounded and cannot be parked without patching inside `_map`); listed, not claimed as a regression |

F1-F11: they are fixed on `8a6d0610`, so no behavioural test of them can fail there. Their regression tests are the ones kept or changed above; each failed on its own base, as recorded in rounds 1-3. F6 is a VLM item fixed on main and outside this scope; F9 is docs only. Question 1 asks the PM to confirm this reading of "one per finding".

Mutants (build, 5-8 on changed lines): pop check skipped; latch after `progress = now`; walk with `<`; `admitted` stamped before the lock; `loads.append` after `submit`; prefetch registration ignores `gave_up`; `live` not popped at start; `_unit` deadline from `now` instead of `ticket.started`.

### 5. Configuration impact

- `storage.map_timeout_s` (schema `contracts/schemas/profile.v0.schema.json:302`, model `profile/model.py:668`, validator `storage/settings.py:189` `local_interval`; base `configs/curation.example.yaml:55` `deploy_required`, dev 1.7, overlays 60): **meaning unchanged** from `docs/execution.md:78` and decision 468. The only change is that admission is the queue-entry instant; the owner's earlier stamp was at most a few statements before it. Domain, validation, refusal, stage-hash exclusion (`profile/reads.py:579`, `experiments/e2elarge/spec.py:468`) and values are unchanged (decision 445).
- `runtime.teardown_timeout_s`: unchanged (stop, close, release cutoffs).
- `storage.read.prefetch_shards`, pool sizes: unchanged.
- No new key or value. Docs at acceptance: one clause in `docs/execution.md:78` ("a unit is admitted when it enters its pool's queue"), and the `profile/waits.py:219` text only if it names admission.

Retained literals in the changed path:

| Literal | Where | Class |
|---|---|---|
| `math.inf` (no parent cap, no finite bound) | `pool.py` `_map` | protocol-bound |
| `None` for `Ticket.expired`/`started`, `ticket=None` for untimed jobs | `pool.py` | protocol-bound (absence) |
| `<=` latch and `>=` refusal (one forward sum) | `renew`, pop, `cancel.wait_due` | protocol-bound (the equality rule of the class audit) |
| window, teardown | from `storage.map_timeout_s`, `runtime.teardown_timeout_s` | configurable |
| private clock bases (100.0, 32766.0), `WINDOW`, map counts (128, 1,024), byte allowance, wall park bound | tests | test-only |

No `defect` literal is known.

### Changes for SD1-SD5 (Codex Step 0 read, `.tmp/mapto-rv/step0-redesign.md`)

- **SD1 (expired producer phase admits work).** Every registration section checks the outgoing producer phase before it appends, with that phase's own rule. Map: the optional between-units clock (question 4) is dropped; the section refuses when `now > stepping` (the step's own end rule, review F3), before `stepping` is cleared, then `scope.check()` (revoked by an owner that gave up, in the owner's own locked section). Prefetch: the section ends the producer if `stopped or gave_up is not None`, and refuses when `now >= between + window` or `now >= first_stop + teardown`; the consumer sets `stopped` in the section that sets `gave_up`. Timeline closed: step or phase ends at 100 s (cutoff 101 s), producer stalls, registers at 102 s; it is now refused before a fresh ticket (due 103 s) can replace the expired bound.
- **SD2 (taken unit invokes its action after its fixed cutoff).** The take-time queue decision stays in `_Workers.serve`; each wrapper adds an action-entry check against `ticket.started + window` with the start rule (`now >= end` refuses): `_unit` already has `Borrow.check()` on `end = min(scope.deadline, started + window)`; `Completion.run` refuses (and seals) when `now >=` its pool deadline, and takes that same value as its fixed deadline; `timed` raises before `load`. The standalone windowed `Completion` (no queue) keeps `admitted + window` at start and `now + window` running. Timeline closed: taken at 100.75 s (fixed cutoff 101.75 s), worker parked, resumes at 102 s: refused at entry, the action never runs.
- **SD3 (F12 replay cannot observe drain while the hook holds the lock).** Read-ahead also registers under `cancel.publications` (record creation plus `enqueue`), so on the redesign every timed `_Workers.submit` entry runs inside its registration section. The F12 tests park at that entry with a bounded wall wait, then probe the condition with `acquire(timeout=...)`: lock held (redesign: stamp and entry atomic) means resume first, wait for the committed queue entry, then run the 102 s latch and drain; lock free (base: stamp already taken outside) means run the latch and drain while parked, then resume. The assertion is behavioural on both: zero action calls and an `Unsettled` outcome on all three paths. A harness timeout is asserted separately and is never failure evidence. The fourth case keeps the real consumer wait and asserts no committed submission after `gave_up`.
- **SD4 (F10 prefetch waits for a worker call that no longer exists).** The replay waits on the pool being idle (the refusal happened), like the map and read-ahead cases; the spy wraps `queue_due(ticket)` and asserts that every value the consumer reads after the refusal is the latched `admission + window`; zero action calls kept.
- **SD5 (F13 metric).** One test-only metric on both versions: `tracemalloc` bytes attributed to `storage/pool.py`, retained after 1,024 serial one-item maps minus after 128 (`gc.collect()` before each sample); at both samples the same values were returned, the queue is empty and exactly one worker is running. The allowance (test-only) is set between the two measured values and recorded; `len(live) <= len(jobs)` is an extra check read with `getattr` so it is neutral on base.

### 6. Questions (ranked; conservative default taken if unanswered)

1. "One new test per F1-F13, each failing on `8a6d0610`" cannot hold for F1-F11, which are fixed there. Default: new failing tests for F12 (4) and F13. F1-F11 keep their existing regression tests (failed on their own bases, recorded), F6 is out of scope, and F9 is docs.
2. Is the API change acceptable (`queued_due(admitted)` becomes `queue_due(ticket)` plus `enqueue`; `Completion`'s `queue` takes zero arguments)? Default: yes; the only production caller is `layer.py`.
3. Should the `test_fix3x2_findings.py` prefetch double become a real `BoundedPool`? Default: yes (a labelled ticket-aware double is the alternative).
4. Should the map gain a between-units clock (registration plus window until the next step)? It is new hardening, the same rule prefetch already applies. Default: yes; without it, the base's code-bounded unclocked stretch stays.
5. Routing: this touches process-lifecycle code. Default: a pre-mortem in the build report and two fresh reviewers (AGENTS.md section 13), with counted rounds restarting for the redesign (PM decision).

### 7. Finish line and budget

Done when:
- the 5 new F12/F13 tests fail on a scratch copy of the `8a6d0610` `src` and pass on the redesign;
- every stay and change test above is green;
- `git grep -n "lapse_\|queued_due("` in `src` is empty, and no reader outside `Ticket.due` computes a queued deadline;
- 5-8 mutants are killed (any survivor explained);
- `ruff check`, `ruff format --check` and mypy (`--platform win32`, `linux`) are clean on the changed files;
- the decision-493 build sets are green, once each: changed-module tests, the configs sweep, `tests/profile/test_config_key_effect.py`, the digest-pin suites and `tests/test_unbounded_waits.py`, plus `tests/test_hang_bounds.py` with `PYTHONPATH` unset;
- docs are updated at acceptance.

Step budget: about 50 tool calls. Rough split: 8 for `pool.py`, 6 for `completion.py` and `layer.py`, 10 for tests, 4 for the base copy and base run, 6 for mutants, 4 for lint and mypy, 8 for the test sets, 4 for the report.

Progress: Step 0 written; no code or test changed; scratch `.tmp/mapto-s0/` (recall index) removed at handoff. Next: PM and Codex Step 0 check (decision 497), then `BẮT ĐẦU IMPLEMENTATION`.

## Redesign build

### Progress (build)

1. Research re-read on `8a6d0610` (Step 0, Codex read, pool, layer, completion, `cancel.wait_due`, the three test files, review4 F12/F13 schedules). "Changes for SD1-SD5" added above. New `tests/storage/test_map_unit_tickets.py` (5 tests) written first; runner `.tmp/mb/run.ps1`.
2. The 5 new tests on the unchanged `src` (`8a6d0610` bytes, import origin the worktree `src`): **5 failed** in 9.43 s + 19.40 s: drain `[map]` `assert [0] == []`, `[read-ahead]` `assert [None] == []`, `[prefetch]` `assert [0] == []` (each action ran at 102 s); give-up `assert 'commit' not in ['returned', 'commit']`; F13 `assert (18195 - 2643) < 4096` (15,552 bytes retained by `storage/pool.py` from map 128 to 1,024). Next: `pool.py`.
3. Built `pool.py` (`Ticket`, `_Workers.live`/`renew`/`queue_due`/take check, `enqueue`, map registration section), `completion.py` (zero-argument `queue`, SD2 entry check, `refuse`), `layer.py` (read-ahead section, `_Load.ticket`, prefetch registration checks, `stopped` with `gave_up`); changed tests per Step 0 section 4 plus the Hypothesis property. The 4 map-unit files: **45 passed** in 40.62 s; F13 alone: **0 bytes** retained (allowance 4,096 sits between 0 and base 15,552). ruff `All checks passed!`, format `7 files already formatted`, mypy win32 and linux `Success: no issues found in 3 source files`. Docs: `docs/execution.md` (teardown clocks), `docs/implementation-notes.md` (T-MAPTO section). Added the SD1 control `test_a_prefetch_step_that_ends_after_the_give_up_admits_nothing` (meant to kill M6; written after the 45-pass run, **not yet run**). Next: scoped set, mutants (`.tmp/mb/mutants.py`), hang bounds.
4. Scoped set (`tests/storage/`, `test_unbounded_waits.py`, `cli/test_fix3_structure.py`, `cli/test_fix3x2_findings.py`, `profile/test_config_key_effect.py`, `test_examples_and_modes.py`, `test_canonical_and_cli.py`, `-n 2`): attempt 1 stopped by the 10-minute background limit, no output captured. Attempt 2 (`.tmp/mb/s2.log`): one `F` at 8% (test not identified: `-q` under xdist), then **no progress at 96% for more than 8 minutes**. I stopped it by recorded PIDs (69552, 69160, 84780, 32520, 81152). Attempt 3 (serial `-v`, to name the stalled test): first refused by the memory gate (free RAM 3.3 GB, commit 2.4 GB, while another session's `llama-server` PID 90012 held about 12 GB), then queued behind another session's slot (`t032`, limit 1) for more than 20 minutes. I stopped it, past the step budget. Stopping attempt 2 did not hang the pytest teardown (each PID gone).

### Changes and reasons (build)

- `pool.py`: new `Ticket` (`admitted`, `expired`, `started`, `due()`). `_Workers.live` (deque of unexpired queued tickets). `renew()` latches the due prefix before `progress` moves. The take latches first, then refuses an expired ticket with `Unsettled` (the action never runs) or pops `live` and stamps `started`, then notifies. `submit(action, ticket)` stamps admission with the queue entry. `BoundedPool.enqueue` and `queue_due` replace `queued_due`. Map: one registration section (step cutoff `now > stepping`, `scope.check()`, ticket, submit, records), `skip` removed, `_unit` end from `ticket.started`. Gap lists and `bisect` removed.
- `completion.py`: `queue` takes no argument; `run` refuses an entry at or after the deadline (pool record: "entered at ..., after its cutoff"; standalone: "expired in the queue") and keeps the take deadline; new `refuse(expired)`; `queued_due` renamed `queue_due`.
- `layer.py`: read-ahead builds the record and enqueues in one section; the done callback seals a pool refusal from `ticket.expired`. `_Load` holds `ticket` and `sealed`. `timed` has the SD2 entry check. `due()` and `late()` read the ticket. The prefetch registration section checks `stopped`/`gave_up` (ends), the phase (`now >= between + window`) and the stop cutoff (raises). The consumer sets `stopped` with `gave_up`.
- Tests: new `test_map_unit_tickets.py` (F12 x3, F12 give-up, F13, SD1 control); `test_map_unit_states.py` (F10 prefetch spy on `queue_due` waiting for the idle pool, SD4; reference test on tickets through `renew`; Hypothesis property, derandomized, 300 examples; drain-list test removed); `test_map_unit_cutoffs.py` (zero-argument `queue`); `cli/test_fix3x2_findings.py` (real `BoundedPool(2)`).
- Docs: `docs/execution.md` teardown clocks (admission at queue entry, latch on the unit, entry refusal, producer admission rules); `docs/implementation-notes.md` new T-MAPTO section.

### Pre-mortem (concurrency, lifecycle)

- The take's `assert head is ticket`: `live` is a FIFO subset of `jobs`, and only the take or a latch removes a ticket. No other code mutates `jobs` (grep). If it ever failed, the worker would die with `running` raised: an invariant, not a recovery path. A ticket must not be enqueued twice (one per unit).
- Lock order: every new section uses the one re-entrant `cancel.publications`. Futures are settled and callbacks run outside it; the read-ahead callback takes it after `Future` released its own condition (CPython `_invoke_callbacks` runs after the `with`).
- A latch pass under the global condition is O(latched tickets): amortized O(1) per ticket, but one end after a long hold can latch a whole backlog in one pass (Codex research row 3).
- **Open:** the attempt-2 stall at 96% is unexplained. It may be my change or pre-existing; it was not reproduced or isolated, and the same set on `8a6d0610` was not run for comparison.

### Configuration audit (build)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Per-unit queued, latched and running deadline on `Ticket` | `storage.map_timeout_s` (unchanged meaning, decision 468) | unchanged `storage/settings.py` `local_interval` | unchanged (base `deploy_required`, dev 1.7, overlays 60) | override: the new and changed tests (1.0 s through `BoundedPool(map_timeout_s=...)` and `replace(settings, map_timeout_s=...)`); refusal: the existing sentinel and invalid tests (not rerun: no value changed) | configurable |
| Prefetch stop-cutoff admission check | `runtime.teardown_timeout_s` (unchanged) | unchanged | unchanged | existing F5 tests in `test_map_unit_cutoffs.py` (in the 45 passed) | configurable |
| `math.nan` (unstamped `admitted`), `None` (`expired`, `started`, `ticket`) | n/a | n/a | n/a | n/a | protocol-bound (absence) |
| `<=` latch, `>=` entry refusal, `>` step end | `renew`, take, wrappers | n/a | n/a | F10 exact-boundary tests, reference and property tests | protocol-bound (equality rule) |
| `BASE`, `WINDOW`, `JUMP`, `PARK`, `EARLY`/`LATE` (128/1,024), `ALLOWANCE` 4,096 B (measured 0 versus 15,552), `_GAPS`, `_FRACTIONS`, `max_examples=300` | tests | n/a | n/a | n/a | test-only |

No new key, no profile value or pinned input changed. No `defect` literal.

### Result and evidence (build)

| Check | Result |
|---|---|
| 5 new tests on `8a6d0610` bytes | **5 failed** (step 2 above) |
| 4 map-unit files on the redesign | **45 passed** in 40.62 s (RAM 12.7 GB, commit 18.4 GB) |
| F13 on the redesign | 0 bytes retained (base 15,552) |
| ruff check / format --check (7 files) | `All checks passed!` / `7 files already formatted` |
| mypy `--platform win32` / `linux` (pool, layer, completion) | `Success: no issues found in 3 source files`, both |
| `git grep -n "lapse_\|queued_due("` in `src` | empty after the rename |
| Scoped set | **not completed**: one unidentified `F`, a stall at 96% (step 4) |
| SD1 control test | **not_run** (written after the last completed run) |
| Mutants M1-M7 (`.tmp/mb/mutants.py`) | **not_run**: the slot and memory were blocked and the step budget was spent |
| `tests/test_hang_bounds.py` with `PYTHONPATH` unset | **not_run** (same reason) |
| Importer set | not_run (decision 493: the PM, at premerge) |

Scratch: basetemps and the mypy cache removed; kept `.tmp/mb/run.ps1`, `mutants.py`, `memwait.ps1`, `s2.log`, `s3.log`. No process of mine is running.

### Handoff (build)

- **Current status:** redesign built, uncommitted on `mapto`; **not ready for review**. The scoped set has one unidentified failure and an unexplained stall at 96%; mutants and hang bounds were not run.
- **What was already done:** the SD1-SD5 paragraph; 5 new tests failing on `8a6d0610` and passing on the redesign; the ticket redesign in pool, completion and layer; changed tests; docs; lint, format and mypy clean; the audit above.
- **What the next agent must do:** when the slot is free (limit 1) and memory is at least 8 GB, run the step-4 set serially with `-v` into a log to name the `F` and the stalled test. Fix it (or show it also fails on `8a6d0610`). Run the SD1 control, `python -B -I .tmp/mb/mutants.py` (7 mutants on a scratch `src` copy) and `test_hang_bounds.py` with `-Src src -NoPath`.
- **What must not be repeated:** don't run the whole scoped set under `-q -n 2` in a foreground or 10-minute background call (no test name on a stall, and the limit kills it); don't pass pytest flags directly to `run.ps1` (PowerShell binds `-q`, `-s`, `-p` to its own parameters): use `-PyArgs @(...)`.

## Redesign checks (decision 498)

### Progress (checks)

1. 09:27: `pyproject.toml` `[tool.pytest.ini_options]` sets no per-test timeout, so none is used (no flag invented). Step-1 set started serially with `-v` in background mode (90-minute limit) through `.tmp/mf/step1.ps1` (waits up to 40 min for RAM and commit >= 8 GB, then `.tmp/mb/run.ps1`), log `.tmp/mf/s1.log`: `tests/storage`, `test_unbounded_waits.py`, `cli/test_fix3_structure.py`, `cli/test_fix3x2_findings.py`, `profile/test_examples_and_modes.py`, `profile/test_config_key_effect.py`. Commit memory was 2.4 GB at start; the gate passed at about 09:30 (RAM 11.3 GB, commit 10.9 GB, origin the worktree `src`), then the run queued for the only slot (limit 1), held by another session's `t032` (PID 66760, since 08:51). Next: the names of the failing and the stalled test.
2. 10:17-10:57 step-1 set ran serially (874 collected): **855 passed, 4 skipped, 0 failed** up to 98%; the xdist `F` did not reproduce serially. Last finished test 10:50 `test_config_key_effect.py::test_every_read_rule_matches_some_key_of_the_profile`; the next, `test_changing_a_key_changes_its_owner_stage_input_and_no_other_stage` (loops every profile leaf and rebuilds every stage hash input; no storage-pool code), ran > 7 min until the 90-minute background limit killed the run (my slot holder PID 11548 gone, no process of mine left; 15 tests unreached). `git worktree add` refused by `tool_guard` (`git worktree` may only `list`), so the base is `.tmp/mf/base/src`: the worktree `src` with the 3 changed files from `git show 8a6d0610:` (`.tmp/mf/mkbase.py`; only diff vs `src`: those 3 files). Next: `.tmp/mf/seq.ps1` (SD1 control, hang bounds, mutants, config-key effect on redesign and base, `tests/storage -n 2 -v`).
3. 11:05-11:58 `.tmp/mf/seq.ps1` (log `seq.log`, each step through `step1.ps1`): all green, results below. Scratch `.tmp/mf/base`, `.tmp/mb/mut` and every basetemp removed. Done.

### Result and evidence (checks)

| Check | Result |
|---|---|
| Step-1 set serial `-v` (`.tmp/mf/s1.log`), redesign | 855 passed, 4 skipped, **0 failed** of 874; killed at the 90-minute limit inside the slow test below (15 unreached, all run in A) |
| Stall: `test_config_key_effect.py::test_changing_a_key_changes_its_owner_stage_input_and_no_other_stage` | **not a hang, pre-existing slowness**: redesign `-n 2 --durations` (`a.log`) **27 passed** in 1132.56 s, that call 1110.20 s; base `src` (`b.log`, origin `.tmp/mf/base/src`) **27 passed** in 850.37 s, that call 823.44 s. The test rebuilds every stage hash input per profile leaf; the code it runs is byte-identical (only the 3 storage files differ), so the gap is machine load. It explains the builder's "96% stall" (> 8 min). Not fixed here |
| Unnamed xdist `F` at 8% (`s2.log`) | **not reproduced**: serial set 0 failed; `tests/storage -n 2 -v` (`f.log`) **717 passed, 4 skipped** in 636.86 s. No name was recorded, so a base comparison is impossible; it stays an unexplained one-off under `-n 2` load |
| `test_map_unit_tickets.py` incl. the SD1 control (`c.log`) | **6 passed** in 26.29 s |
| `tests/test_hang_bounds.py`, `PYTHONPATH` unset (`d.log`) | **23 passed** in 17.08 s |
| Mutants M1-M7 (`.tmp/mb/mutants.py`, `e.log`) | **7 of 7 killed** by assertion failures (M1 `DID NOT RAISE Unsettled`, M2 `Left contains one more item: 0`, M3 `DID NOT RAISE Unsettled`, M4 `... None`, M5 `... 0`, M6 `'commit' not in ['returned', 'commit']` (the SD1 control), M7 `len(jobs)`). The script labels them `rc 2`: xdist exits 2 when `-x` stops the session, not a collection error (each line shows `N failed`) |
| Configs sweep `test_examples_and_modes.py`, `cli/test_fix3_structure.py`, `cli/test_fix3x2_findings.py`, `test_unbounded_waits.py` | green inside the step-1 serial run |

`not_run`: importer set (decision 493, PM at premerge); digest-pin suites (no pinned input changed); Linux runtime, CI. `git worktree add` refused by `tool_guard`; the base is the 3-file `git show` copy instead. Kept logs: `.tmp/mf/*.log` (s1 126 KB, f 204 KB), scripts `step1.ps1`, `seq.ps1`, `watch.ps1`, `mkbase.py`. No process of mine is running.

### Handoff (checks)

- **Current status:** every check of the build is green on the redesign; ready for the delta review. No source or test edited in this round.
- **What was already done:** the step-1 set serially; the stall named and shown pre-existing on base (slow, 823 s base, 1110 s redesign); the xdist `F` not reproduced (serial and `-n 2`); SD1 control, hang bounds, 7 of 7 mutants killed.
- **What the next agent must do:** the delta review of the redesign (`pool.py`, `completion.py`, `layer.py`, the ticket tests). PM: run the importer set at premerge with `-v` and a background limit well above 20 minutes for `test_config_key_effect.py`; consider a separate task for that test's runtime.
- **What must not be repeated:** don't treat `test_changing_a_key_changes_its_owner_stage_input_and_no_other_stage` as a hang (14-19 min alone); don't run the step-1 set in one 90-minute background call when the slot may be held (the wait counts against the limit); `git worktree add` is refused for workers.

## Fix round 1 (review 5)

Brief: Codex review 5 FAIL on `dfc0ba67` (F14, F15 P2; F16, F17 P3; `.tmp/mapto-rv/review5.md`). R-031, R-037, R-040; decisions 445, 468, 493, 497, 498.

### Site audit (S31, on `dfc0ba67` bytes, before any edit)

Class: a cutoff check separated from the act it guards by a wait (a lease, a lock, a new phase). Every site in `src/curation/storage/` where a ticket, phase or cutoff check precedes an act:

| # | Site (`dfc0ba67`) | Check | Wait between check and act | Act | Act after the cutoff? |
|---|---|---|---|---|---|
| 1 | prefetch `step()` entry, `layer.py:616-618` | none: the producer's `between` phase is replaced by `stepping` unchecked | the lock acquisition (any producer stall since the last section) | a new source step, then a registration with `between is None` | **yes (F14)**: phase ended 100 s (cutoff 101 s), entry at 102 s erases it; the load runs at 102 s |
| 2 | prefetch awaiting entry, `layer.py:679-682` | none: `between` replaced by `awaiting` | lock acquisition after the registration section | waiting on the head, then publishing it | **yes (new)**: `between` 100 s, entry at 102 s; the head sealed in window gets bound `max(awaiting, sealed) + window` = 103 s and is delivered |
| 3 | prefetch after `result()`, `layer.py:686-697` | `late(head)` only (the load's own window) | `Future.result()` wake-up and the lock | `ready.append(result)` (publication to the consumer) | **yes (new)**: load sealed in window at 100 s, consumer bound `max(awaiting, sealed) + window` = 101 s, producer wakes at 102 s and publishes |
| 4 | prefetch room entry, `layer.py:702-708` | none: `between` replaced by the room wait, then reset to now | lock acquisition after the publish section | the next step and registration | **yes (new)**: consumer took the value at 100 s with `room` False (bound `between + window` = 101 s); producer enters at 102 s and restarts `between` |
| 5 | prefetch registration, `layer.py:662-677` | `stopped`, `gave_up`, phase, stop cutoff | none (one section with `enqueue`) | admission | no |
| 6 | prefetch `timed`, `layer.py:599-604` | `queue_due(ticket)` under the lock | none (lock release only) | `load(item)` | no |
| 7 | read-ahead `Completion.run` -> `leased`, `completion.py:93-111`, `layer.py:842-844` | `queue_due` under the lock | **`self.lease()` acquires `cancel.publications`** | `action()` | **yes (F15)**: checked at 100 s, lease entered at 102 s, action at 102 s |
| 8 | pool take, `pool.py:304-333` | latch and expiry under the lock | the future's own condition (`set_running_or_notify_cancel`) | the wrapper (`_unit`, `Completion.run`, `timed`) | no: every timed wrapper rechecks at entry (6, 7 after the fix, 9) |
| 9 | map `_unit`, `pool.py:633-643` | `unit.check()` after its lock section | none | `fn(item)` | no |
| 10 | map registration, `pool.py:525-541` | step end, `scope.check()`, errors | none (one section with `submit`) | admission | no |
| 11 | map `step()`, `pool.py:500-508` | end check in the exit section | none | the step result's use (registration re-checks it, site 10) | no |
| 12 | `Storage.lease`, `layer.py:369-372` | `_close_deadline` | none (one section) | lease count | no |
| 13 | `Storage._finish_close`, `layer.py:391-396` | `now < _close_deadline` | none (the record write is the first step) | run-record write | no (a bounded I/O act that starts immediately) |
| 14 | `authority.claim`, `authority.py:275-316` | `check()` | `write_bytes`, the peer wait | `yield` (the writer's act) | no: `check()` again at `:314` after every wait |
| 15 | `ShardWriter._begin` / commit, `shards.py:89-95`, `:210-214` | `authority.check()` | lease and claim (claim rechecks, 14) / the state write | claim / `commit()` | no: rechecked after the write, before `commit()` |
| 16 | `Completion._wait`, `BoundedPool._map` owner, `close`, release waits | observers, not acts | | | n/a |

One fix for the class: every producer phase change goes through one check (`leave`, site 1, 2, 4) in the section that would replace the phase; the handoff publication (3) checks its own bound `max(awaiting, sealed) + window` in the publishing section; the read-ahead action (7) rechecks its ticket after the lease wait, immediately before the action.

### Progress (review 5 round 1)

1. Audit above. New `tests/storage/test_map_unit_checks.py` (4 prefetch sites, F15, F16 x3) and the F17 change to `test_map_unit_states.py` written first; on the `dfc0ba67` src **7 failed** at their intended assertions (`values == expected` x4, `ran == []`, `first.done()`, `second.done()`); `live append` and F17 passed there (expected, see below). Two harness defects found and fixed before that count (polling under the pool lock; a consumer double that judged a stale cutoff after its delayed wake).
2. Fix in `layer.py` and `pool.py`; 11 passed; step-4 set and hang bounds green; B0 replay and 9 mutants (`.tmp/r5/mutants.py`); lint, format, mypy clean; scratch removed. Done.

### Changes and reasons (review 5 round 1)

- `layer.py` prefetch: new `leave(now)` (refuses `now >= between + window`) called in the section that replaces the phase: step entry (F14), the registration (replaces the inline check), the awaiting entry, the room entry. New `overran(unit, now)`: `late(unit)`, or sealed in window but taken at or after `max(awaiting, sealed) + window`; both post-`result()` sections use it before resetting `awaiting`, so a head is never published after its handoff cutoff.
- `layer.py` read-ahead `leased`: after `self.lease()`, recheck `now >= pool.queue_due(ticket)` under `cancel.publications` and raise `Unsettled` (sealed as a failure by `Completion.run`) before `action()` (F15).
- `pool.py` `_Workers.submit`: append the job first, then the live ticket; a failed `live` append pops the job in the same section (F16). `serve`: the take is guarded; the FIFO `assert` became a `StorageError` checked before `popleft`; a failed take removes the ticket from `live`, latches `ticket.expired` (every owner reads a refusal), settles the future with `detached_failure(exc)` and keeps the worker (F16).
- Tests: `test_map_unit_checks.py` (new, 8 cases); `test_map_unit_states.py` F10 case: the producer holds the refused head (labelled `Future.result` double) until the consumer read it once, and the read is asserted explicitly (F17).
- Docs: none in this round (decision: docs once, at acceptance). At acceptance, `docs/execution.md` teardown clocks should gain one clause: a producer phase is checked in the section that ends it, and a read-ahead action rechecks after its lease.

### Configuration audit (review 5 round 1)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Producer phase and handoff cutoffs, read-ahead lease recheck | `storage.map_timeout_s` (meaning unchanged, decision 468) | unchanged `settings.py` `local_interval` | unchanged | override: the new tests (1.0 s via `replace(settings, map_timeout_s=...)`); refusal: the existing sentinel/invalid tests (not rerun: no value changed) | configurable |
| `>=` in `leave`, `overran`, the lease recheck | n/a | n/a | n/a | the new site tests, N5 | protocol-bound (the start rule) |
| `StorageError` on a broken FIFO, `ticket.expired` latched on a failed take | n/a | n/a | n/a | F16 `take` case, N8 | safety-bound (invariant failure path) |
| `BASE`, `WINDOW`, `JUMP`, `PARK`, `SITES` | tests | n/a | n/a | n/a | test-only |

No new key, no profile value, no digest or pinned input changed. No `defect` literal.

### Result and evidence (review 5 round 1)

| Check | Result |
|---|---|
| New/changed tests on `dfc0ba67` src (before the fix) | 7 failed, 4 passed (passes: `live append`, the F17 case x3: test-only finding, base code correct) |
| B0: final tests with the `dfc0ba67` `pool.py`/`layer.py` | 7 failed, 2 passed (the `live append` and F17 prefetch cases) |
| Mutants N1-N9 on changed lines (`.tmp/r5/mutants.py`) | **9 of 9 killed**: N1-N4 each by its own site case, N5 (strict, shifted phase rule) by 3 site cases, N6 by F15 `ran == []`, N7 by `(1, 0) == (0, 0)`, N8 by `first.done()`, N9 (latch off the forward sum) by the new F17 explicit read `32769.9999997 == 32767.9999997 + 1.0` |
| `test_map_unit_*.py` (5 files), `cli/test_fix3x2_findings.py`, `cli/test_fix3_structure.py`, `test_unbounded_waits.py`, `-n 2`, final bytes | **95 passed** in 16.49 s |
| `tests/test_hang_bounds.py`, `PYTHONPATH` unset, final bytes | **23 passed** in 9.04 s |
| ruff check / format --check (4 files) | `All checks passed!` / `4 files already formatted` |
| mypy `--platform win32` / `linux` (`pool.py`, `layer.py`) | `Success: no issues found in 2 source files`, both |
| `git diff --check` | clean |

`not_run`: mypy on the test files (only sources were checked); importer set, digest-pin suites, `test_evidence_hash_scopes`, `test_json_depth`, configs sweep and `test_config_key_effect` (PM at premerge; no key or digest input changed); Linux runtime, CI. Kept: `.tmp/r5/mutants.py`. No process of mine is running.

### Handoff (review 5 round 1)

- **Current status:** F14-F17 and the three new reachable sites (awaiting entry, handoff publication, room entry) fixed, uncommitted on `mapto`; ready for the delta review.
- **What was already done:** the site audit (16 sites, 5 reachable); 8 new cases plus the F17 change, red on `dfc0ba67` where a code defect exists; the fix; 9 of 9 mutants killed; scoped set, hang bounds, lint, format and mypy green.
- **What the next agent must do:** delta review of `layer.py` (`leave`, `overran`, `leased`), `pool.py` (`submit`, `serve` take) and `test_map_unit_checks.py`; PM: premerge sets, and the `docs/execution.md` clause at acceptance.
- **What must not be repeated:** in a consumer-wait double, return True after a delayed wake (the caller re-reads its state); a double that judges the cutoff passed in before the park reports a false refusal. Never poll with `time.sleep` while holding `cancel.publications`.

## Fix round 2 (review 6)

Brief: Codex review 6 FAIL on `c86b7dd3` (F18 P2, F19 P3, three audit corrections; `.tmp/mapto-rv/review6.md`). R-031, R-037, R-040; decisions 445, 468, 493, 497, 498.

### Audit corrections (to the review 5 site table)

- **New row 4b**, consumer take, `layer.py:777-779`: no check; it writes the producer's `between` when `room`. Act: the producer's next section reads that stamp through `leave` and the consumer's `due()`.
- **Row 13 corrected:** the record write is not the first step. `_write_record` builds its payload from `self.counters.snapshot()`, which waits on the counters lock, so the `now < _close_deadline` check is separated from the write by that lock wait. A late write is the closer thread's own teardown act. The close owner abandons at `_close_deadline` when its wait times out. Qualified (review 7, F21): `cancel.wait_due` reports the notify, so a caller whose lock reacquisition is delayed past the cutoff until the closer has written the record and set `_close_done` leaves the wait as completed and observes the completion after the deadline (`layer.py:356-365`). This is a late observation of the close outcome, not a stamp overwrite. No value is delivered, the stamp is not overwritten, and the row is not in this class.
- **Row 14 corrected:** the final `check()` at `authority.py:314` covers the borrow and the fence only. The peer-wait cutoff `admission` is a separate bound, checked only inside the loop while a conflicting claim remains (`:309`). Once no conflict remains, nothing rechecks it, by design: the writer acts under its borrow deadline.

### Stamp-overwrite check (S31, on `c86b7dd3` bytes, before any edit)

Class (F14, F15, F18): a later event writes over a cutoff stamp that an earlier event defined and that still binds. Every timestamp or cutoff write in the rows above:

| # | Stamp write | Value overwritten | Still binding when overwritten? |
|---|---|---|---|
| 1 | step entry `stepping = now + window`, `between = None` (`layer.py:634-635`); step exit `stepping, between = None, now` (`:641`) | entry: `between`, checked by `leave(now)` in the same section; `stepping` is None (one step at a time). Exit: `stepping`, checked (`between > end`) in the same section. The prior `between` is None, because the consumer writes it only when `room` is set, and `room` is False during a step | no |
| 2 | awaiting entry `between, awaiting = None, now` (`:698`) | `between`, checked by `leave` in the same section; `awaiting` is None | no |
| 3 | post-`result()` `between, awaiting = now, None` (`:705`, `:712`) | `awaiting`, read by `overran` in the same section; `between` is None, set at the awaiting entry, and `room` is False | no |
| 4 | room entry `between, room = None, True` (`:724`); room exit `if between is None: between = now` (`:728-729`) | entry: `between`, checked by `leave`. Exit: guarded, so it keeps a consumer stamp | no |
| 4b | consumer take `if room: between = now` (`:778-779`) | the stamp of an earlier take in the same room wait: `room` stays True until the producer wakes, and that earlier stamp is the producer's binding phase start | **yes (F18)**: pops at 100 s and 102 s; the 102 s pop erases the 101 s cutoff |
| 5 | registration: `ticket.admitted` (`pool.py:381`), once per ticket in the admission section | none (a fresh ticket) | no |
| 6 | `timed` `unit.sealed` (`layer.py:609`) | none: the pool runs an action at most once | no |
| 7 | `Completion.run` `deadline` (`completion.py:108`), once; `sealed` in `publish`, `fail`, `refuse`, and the run-entry refusal | `refuse` is guarded by `finished`, the run-entry refusal and `publish`/`fail` are exclusive branches of the single `run`, and a refused unit never runs | no |
| 8 | pool `renew`: `expired = due` for live tickets only, popped once (`pool.py:287`); `progress = now` (`:288`). Take `started = now` (`:322`) when live; take failure `expired` only if `started` and `expired` are both None (`:328`) | `progress`: every due live ticket is latched before it moves, so no binding queued deadline is lost (renewal by design, decision 498). `started` and `expired` are written at most once | no |
| 9-11 | map `step` `source.deadline = stepping` (`pool.py:537`); `started(index)` `due[index] = running[index]` (`:529`); publication `published[index] = time.monotonic()` (`complete`, `:520`; the producer handler for its unregistered index, `:585`); owner `cutoff` recomputed on every wake from `limit`, `close_deadline` and `first_stop` (`:609-612`), `cutoff = bound` on a timeout, then break (`:622`); interrupt `limit = min(...)` (`:627`) (rows completed in review 7, F21) | the previous step's end, checked in its exit section (`:543`) before the next entry; per index, `due`, `running` and `published` are written once (a registered index publishes only in `complete`, the unregistered one only in the handler); `cutoff` is a local derived from sources that only move earlier, so a recomputation never loses one; `limit` takes `min` | no |
| 12-13 | `Storage.close` `_close_deadline` guarded by `is None` (`layer.py:348-350`); `pool.fence` takes `min` (`pool.py:669`); `pool.close` guarded by `is None` (`:676-678`); `StopClock.stop` takes `min` (`completion.py:27`) | only ever moved earlier | no |
| 14 | `claim` `admission`, `limit`: locals computed once (`authority.py:278-280`) | none | no |
| 15 | `ShardWriter`: no stamp write | none | n/a |
| 16 | consumer `cutoff = due(begun)` recomputed on every wake from the producer's stamps and the head ticket (`layer.py:767`); `gave_up` (`:769`), written once, then raise; release `cutoff = now + teardown`, then `min` with `gave_up` and each wake's `first_stop` (`:790-796`); `cancel.first_stop` reads the first event (`cancel.py:211-214`) (owner cutoff updates added in review 7, F21) | consumer `cutoff`: a local derived from the stamps of rows 1-4b, so a recomputation never erases a binding stamp; the rest: none, or only moved earlier | no |

Result: one reachable overwrite, 4b (F18). No new row. Fix: stamp only the first take of a room wait (`if room and between is None`); the producer's room exit already keeps that stamp.

### Progress (review 6 round 2)

1. The audit above, then the tests. The new F18 case and the `take opaque` cases of F19 were run on the `c86b7dd3` src and were **red at their intended assertions**: F18 `values == [0, 1]` (got `[0, 1, 2, 3]`), F19 `first.done()` (a pending future).
2. The fixes, then the scoped set, the mutants, lint and mypy, all green except mutant M2 (see below). Scratch removed. Done.

### Changes and reasons (review 6 round 2)

- `layer.py` consumer take: `if room and between is None`. Only the first take of a room wait starts the producer's next phase, so a later take never erases a binding cutoff (F18).
- `pool.py` new `_take_failure(exc)`, which is total. It tries `detached_failure`, then the trusted `reserved_failure`, then a fixed `StorageError`. `serve` converts a take failure before `set_running_or_notify_cancel`, so the future is never left pending and the worker survives (F19).
- `test_map_unit_checks.py`:
  - New case `test_a_second_take_in_one_room_wait_never_restarts_the_producer_phase`, with the `_RoomGate` double (the producer's room wait is a delayed wake).
  - F16/F19 faults `take opaque` (a `__class__` lookup that raises) and `take opaque, no record` (the `reserved_failure` double raises too, to cover the last fallback).
  - The take cases now assert `type(...) is StorageError`.
- Docs: none in this round (docs once, at acceptance). At acceptance, the `docs/execution.md` clause noted in round 1 should also say that only the first take of a room wait starts the producer's phase.

### Configuration audit (review 6 round 2)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Producer phase start on the first take of a room wait | `storage.map_timeout_s` (meaning unchanged, decision 468) | unchanged | unchanged | override: the F18 case (1.0 s); refusal: existing tests (not rerun: no value changed) | configurable |
| `between is None` guard | n/a | n/a | n/a | F18 case, M1 | safety-bound (a binding stamp is never overwritten) |
| `_take_failure` fallback order and its fixed `StorageError` text | n/a | n/a | n/a | `take opaque` cases, M3-M6 | safety-bound (a failure path always settles the unit) / protocol-bound diagnostic text |
| `_RoomGate`, `_Opaque`, `unrecorded`, `FAULTS` | tests | n/a | n/a | n/a | test-only |

No new key, profile value, digest or pinned input changed. No `defect` literal.

### Result and evidence (review 6 round 2)

| Check | Result |
|---|---|
| New cases on the `c86b7dd3` src, before the fix | F18 and `take opaque` failed at their intended assertions (above) |
| B0: final tests with the `c86b7dd3` `pool.py`/`layer.py` in a scratch src (`.tmp/mapto-r6/mutants.py`) | 3 of 3 failed (F18, both `take opaque` cases) |
| Mutants M1-M6 on changed lines | **5 of 6 killed**: M1 (every take stamps) by F18 `values`; M3 (conversion unguarded), M4 (trusted record skipped) by `first.done()`; M5 (fixed fallback dropped) by `take opaque, no record`; M6 (raw failure settled) by both `take opaque` cases. **M2 survived** (it drops the `room` conjunct, which predates this round and is untested). It is not equivalent: a take while the producer awaits a head that starts later would bound the consumer at `take + window` and could refuse an in-window stream. Recorded, not fixed (out of this round's budget) |
| `test_map_unit_*.py` (5 files) and `cli/test_fix3x2_findings.py`, `-n 2`, final bytes | **84 passed** in 19.28 s |
| `tests/test_hang_bounds.py`, `PYTHONPATH` unset, final bytes | **23 passed** in 10.87 s |
| ruff check / format --check (3 files) | `All checks passed!` / `3 files already formatted` |
| mypy `--platform win32` / `linux`, `pool.py` and `layer.py` | `Success: no issues found in 2 source files`, both |
| mypy on `test_map_unit_checks.py` | 11 errors (8 on `c86b7dd3`). The 3 new ones are in the new F18 case's `_thread` hook, the same pattern as the existing ones (`attr-defined`, `no-any-return`); tests are not mypy-gated |
| `git diff --check` | clean |

Harness note: the pyproject's `pythonpath = ["src"]` comes ahead of `PYTHONPATH`, so a scratch src needs `-o pythonpath=<scratch>` (`.tmp/mapto-r6/run.ps1`). The first mutant pass, run without it, used the worktree src and was discarded.

Rule deviation: free commit memory was 5.5 GiB (under 8 GiB) before the final scoped run. That run had already started when the reading was shown, and it passed.

`not_run`: importer set, digest-pin suites, `test_evidence_hash_scopes`, `test_json_depth`, configs sweep and `test_config_key_effect` (PM at premerge; no key or digest input changed); Linux runtime and CI. Kept: `.tmp/mapto-r6/{mutants.py,run.ps1,lint.ps1,origin.py,mem.ps1}`. No process of mine is running.

Noticed, not done: `Completion.fail` (`completion.py:67`) and the producer's `detached_failure` (`layer.py:731`) have the F19 conversion class. Both are bounded: the owner refuses at its deadline, and the outer handler converts the new error. M2 needs a test.

### M2 follow-up (QA feedback, round 2): blocked, no test added

- **Design tried:** depth 2 and one read worker. The producer is parked before load 1's registration, and a foreign job is queued between load 0 and load 1. The consumer takes load 0 at 100.5 s while the producer awaits head 1. The job ends at 100.8 s, so load 1 starts (deadline 101.8 s) and seals at 101.6 s. Expected on current bytes: `[0, 1]` and no error. Under M2 the take stamps `between`, so the consumer's cutoff is 101.5 s and it refuses.
- **Outcome:** the first run on the current bytes (free RAM 11.8 GiB, commit 16.0 GiB) hung for over 4 min with no output; the harness bounds are 5-10 s. Output was piped and buffered, so no assertion or stack was seen. I stopped the run (my background task), and no leftover process was found. The cause is not diagnosed. An unproven guess: the test fails or stalls early, a lease is still held, and `store.close()` waits the full `teardown_timeout_s` (or `_release_backend` waits without bound).
- **Action:** the step budget is spent, so I removed the hanging test. The file is back to the 11 cases that passed earlier. The removal was not re-run after the edit; ruff and format were not run on it. M2 is still unkilled; its reachability argument is in the round-2 table above.
- **Next:** rerun the design unpiped, with output to a file under `.tmp/` and `-x -v`, to see where it stalls. Check first that the foreign `submit` job, which has no ticket, cannot make `renew` latch load 1 ahead of its take.

### M2 follow-up 2 (progress)

1. Scratch probe `.tmp/T-MAPTO/test_m2_probe.py`: the M2 test plus phase markers and a one-shot bounded watchdog that dumps thread stacks; there is no pytest timeout plugin. The first run's log reads only `test_slot: waiting for one of 1 test slots`: `max` is 1 and `locks/slot-0.lock` (written 13:07:41) belongs to another session. So the earlier ">4 min hang" was very likely the limiter queue, not the test; the old run's output was piped and never seen. That queued run was stopped at its 10-min background limit. PIDs 50248 and 43488, which held the slot, are another session's: their parent bash session is alive and their command lines do not mention the probe. They were not touched.
2. **Verdict: neither a test-design defect nor a product hang.** The wait was in `test_slot.py`, before pytest started.
   - Once a slot was free, the probe on the current bytes passed in 1.29 s (`.tmp/T-MAPTO/probe2.log`) and every phase marker was reached; the watchdog never fired (no `stacks.txt`).
   - With M2 applied in a scratch copy (`mutate_m2.py`, 3.9 MiB, `-o pythonpath=` that copy), it failed at the intended assertion, `'error' not in outcome`, with `Unsettled('unsettled prefetch release at cutoff 101.5')`: the take-stamp cutoff predicted in the round-2 table (`probe_m2.log`). M2 is reachable and is now killed.
3. The test `test_a_take_while_the_producer_awaits_its_head_never_bounds_the_consumer` (with the `_JudgingWait` double) went into `tests/storage/test_map_unit_checks.py` unchanged from the probe, minus the markers and watchdog. The file: **12 passed** in 0.82 s through `test_slot.py`. Ruff: `All checks passed!`; format: `1 file already formatted`. Free RAM and commit memory were at least 8 GiB before each run. Mutants of round 2: **6 of 6 killed**. Lesson: never pipe a `test_slot.py` run; send its output to a file, so a queue wait shows as `test_slot: waiting`.

### Handoff (review 6 round 2)

- **Current status:** F18 and F19 are fixed and the audit is corrected, uncommitted on `mapto`; ready for the delta review.
- **What was already done:** the stamp-overwrite check of every row (only 4b reachable); red-then-green tests; 5 of 6 mutants killed; scoped set, hang bounds, ruff, format and source mypy green.
- **What the next agent must do:** delta review of `layer.py:777-781`, `pool.py` `_take_failure` and the `serve` take branch, and the new test cases. Decide on M2 (a test for the `room` conjunct). PM: the premerge sets.
- **What must not be repeated:** a mutant run on a scratch src without `-o pythonpath=` silently tests the worktree src. Passing `-p` through a PowerShell script's remaining arguments collides with its parameter binding.

## Post-review fix (review 7)

Brief: Codex review 7 PASS on `6edff06d` with P3 findings F20 (pool take) and F21 (audit text; corrected in place above: rows 9-11, 13, 16). R-031, R-037, R-040; decisions 445, 468, 493, 497, 498.

### Work-before-cancel check (S31, on `6edff06d` bytes, before any edit)

Class (F20): work (conversion, load, diagnostic) done for a future or ticket before the check that it is still wanted (`set_running_or_notify_cancel`, `cancelled()`, `stopped`, `gave_up`, `errors`).

| # | Site | Work before the check? | Reachable |
|---|---|---|---|
| W1 | `serve` failed take (`pool.py:346-350`): `_take_failure(failed)` runs before `set_running_or_notify_cancel` | yes: a cancelled job's diagnostic runs received code (`__class__`) and holds the worker while the next job waits | **yes (F20)** |
| W2 | `serve` take bookkeeping (`pool.py:329-342`): `renew`, `live` pop, `started` or `expired` under the condition | pool state, not work for the unit: every ticket must leave `live` whether or not its future was cancelled; no received code | no |
| W3 | `serve` stopped, expired and run branches (`pool.py:352-368`) | no: `cancel()` first, or the `Unsettled` and the action only after `set_running_or_notify_cancel()` | no |
| W4 | map registration (`pool.py:561-578`) | no: the `stepping` cutoff, `scope.check()` and `errors` are checked in the section before `submit` | no |
| W5 | map `complete` (`pool.py:498-526`) | `cancelled()` first; the conversion is of a done future's own failure, which the owner still wants until its cutoff | no |
| W6 | map `_unit` (`pool.py:669-681`) | runs after the take's `set_running_or_notify_cancel`; `unit.check()` before `fn` | no |
| W7 | prefetch `timed` (`layer.py:597-610`) | `queue_due` check before `load` | no |
| W8 | prefetch registration (`layer.py:679-691`) | `stopped`, `gave_up`, `leave`, stop cutoff checked before `enqueue` | no |
| W9 | prefetch release (`layer.py:733-753`) | `cancel()` every pending load first; `result()` only of loads that were already running and own a value to close | no |
| W10 | `read_ahead` `leased` and `ended` (`layer.py:865-884`) | `leased` runs after the take; the lease wait precedes its deadline check by design (F15). `ended` checks `cancelled()` first | no |

Result: one reachable site, W1 (F20). No new row. Fix: `set_running_or_notify_cancel()` first, then `_take_failure` only for a future that is still wanted. `_take_failure` is total, so a running future is still always settled (F19 holds).

Neighbouring class, not this one (noticed, not done): in map `complete` (`pool.py:510-515`) and the prefetch producer's handler (`layer.py:731` before the cancels at `:733`), the failure conversion runs before the later units are cancelled. A waiting diagnostic there delays the cancel, so queued later units can still be taken and run. Minimal fix: cancel first, then convert.

QA feedback (same class, S31): these sites belong in this fix. Rows added on the post-F20 bytes:

| # | Site | Work before the check? | Reachable |
|---|---|---|---|
| W11 | map `complete` failure (`pool.py:509-515`): `detached_failure` runs before the later units are cancelled and before `errors` is published, so the producer's `errors` check (`:566`) also still admits | yes: while a waiting diagnostic converts, a free worker takes a queued later index and runs `fn` | **yes** |
| W12 | prefetch producer handler (`layer.py:730-734`): `detached_failure` before the `finally` cancels `pending` | yes: a queued load is taken and loaded while the diagnostic waits | **yes** |
| W13 | map producer handler (`pool.py:580-588`): `detached_failure` before the `scheduled` futures are cancelled | yes: the same as W11, for a source failure | **yes** |
| W14 | prefetch outer handler (`layer.py:754-755`) | no: the inner `finally` already cancelled `pending` | no |

Why the first pass missed them: it read the class as "work for unit X before X's own cancel check" and audited each unit's own gate (`set_running_or_notify_cancel`, `cancelled()`). It never counted a cancel that one unit's failure issues for the others, so a conversion ahead of that cross-unit cancel was set aside as a different class. W13 was not even listed as neighbouring: it was audited only as "the producer's own error, no future" (W4 covered only its registration section).

Fix design: in each handler, first mark the failure and cancel the later units, then convert. In the map, a `failing` flag is set in the same critical section as the snapshot of the later futures; their cancellation runs after the unlock, before the conversion, so a worker may take a queued unit in between (review F23). The producer's registration refuses on it (`errors or failing`), and the cancelled branch of `complete` records no `Unsettled` while it is set, so a cancelled lower index never outranks the real failure (W13: index 1 is cancelled for the source's failure at index 2).

### Progress (review 7)

1. Audit W1-W10 and the F21 corrections written; the F20 case `test_a_cancelled_unit_whose_take_fails_never_runs_its_diagnostic_before_the_next_job` added. Red run on the `6edff06d` src queued behind another session's test slot (`max` 1). Next: the fix once the red run has finished.
2. The F20 case on the `6edff06d` src: **red at its intended assertion**, `second.done()` (`<Future state=pending>`), 1 failed in 2.18 s (`.tmp/T-MAPTO/red.log`). The first queued attempt was stopped at its background limit before pytest started (slot wait only).
3. Fix, scoped set, mutants, lint and mypy: all green. Done.
4. QA follow-up: rows W11-W14 written (W11-W13 reachable); cases `test_a_map_failure_cancels_the_later_units_before_its_diagnostic[unit failure|source failure]` (W11, W13) and `test_a_prefetch_source_failure_cancels_its_queued_loads_before_its_diagnostic` (W12) added. The red run is held: free RAM was 6.6 GiB, under the 8 GiB gate. Next: the red run, then the fix.
5. Red on the post-F20 bytes (PID 13972, `.tmp/T-MAPTO/red2.log`): **3 failed** at the intended `assert not started` (the later unit started while the diagnostic converted). Then the fix, the groups, the mutants and lint: all green. Done.

### Changes and reasons (review 7, QA follow-up)

- `pool.py` `_map`: a new `failing` flag. `complete` (W11) and the producer handler (W13) now set it and snapshot the later futures in one critical section; the cancellation runs after the unlock and before the conversion, so a worker can still take a queued unit between the unlock and its `cancel()` (that unit runs; the producer admits nothing more, because `failing` is already set). Review F23 corrected this wording. The producer's registration refuses on `errors or failing`. While `failing` is set, the cancelled branch of `complete` records no `Unsettled`, so a lower cancelled index never outranks the real failure (W13 cancels earlier indices too).
- `layer.py` prefetch producer (W12): cancel `pending` before `detached_failure`; the `finally` cancel stays, and it is idempotent.
- `test_map_unit_checks.py`: `_waiting`/`_hold_conversion` doubles and three cases: `test_a_map_failure_cancels_the_later_units_before_its_diagnostic[unit failure]` (W11) and `[source failure]` (W13, also asserting that the error is not a cancelled index's `Unsettled`), and `test_a_prefetch_source_failure_cancels_its_queued_loads_before_its_diagnostic` (W12).
- Configuration: no new value. `failing` is safety-bound (no unit is admitted after a known failure, and every later queued unit is cancelled; a unit a worker took between the flag and its cancellation may still start: the W11/W13 race, corrected by T-FAILCONV for review 9 F26); the 0.5 s wait and the doubles are test-only. No key, profile value or digest input changed.

### Result and evidence (review 7, QA follow-up)

| Check | Result |
|---|---|
| New cases on the post-F20 bytes | 3 failed at `assert not started` (PID 13972) |
| Mutants N1-N4 (`.tmp/T-MAPTO/mutants8.py`, scratch src 4.7 MB, removed; logs decoded by BOM) | **4 of 4 killed**: N1 (`complete` cancels nothing) by `[unit failure]`; N2 (producer cancels nothing) and N4 (cancelled unit records while failing) by `[source failure]`; N3 (prefetch cancel dropped) by the prefetch case. PIDs 114256, 17400, 3216, 100376 |
| Groups (PID 61544): `test_map_unit_*.py` `-n 2` / `cli/test_fix3x2_findings.py` / `test_hang_bounds.py` (`PYTHONPATH` unset) | **62 passed** in 17.26 s / **27 passed** in 1.89 s / **23 passed** in 9.00 s. Run before two comment-only moves that `ruff format` asked for (`layer.py` W12 comment, a test comment); the mutant runs used the final bytes, and in each one the 2 unmutated new cases passed |
| ruff check / format --check (`pool.py`, `layer.py`, the test file) | `All checks passed!` / `3 files already formatted` |
| mypy `--platform win32` / `linux`, `pool.py` and `layer.py` | `Success: no issues found in 2 source files`, both |
| `git diff --check` | clean |

Memory gate: one reading was 6.6 GiB, so that run waited (`memwait.ps1`); every run started with at least 11.3 GiB free RAM and 14.7 GiB free commit memory. `not_run`: the PM premerge sets (no key or digest input changed); Linux runtime and CI.

### Handoff (review 7, QA follow-up; supersedes the labels above)

- **Current status:** F20, W11-W13 and F21 are fixed, each code fix with red-then-green tests; uncommitted on `mapto`.
- **What was already done:** audit W1-W14 (W1, W11-W13 reachable); 8 of 8 mutants killed across both passes; groups, ruff, format and source mypy green.
- **What the next agent must do:** delta review of `pool.py` `complete`, the producer handler and registration (`failing`), `layer.py:730-734`, and the four new cases. PM: the premerge sets.
- **What must not be repeated:** `run.ps1` logs are UTF-16 when PowerShell is launched from Python and UTF-8 with a BOM otherwise, so decode by BOM. Audit a cross-unit cancel as well as each unit's own gate.

### Changes and reasons (review 7)

- `pool.py` `serve` failed take: `set_running_or_notify_cancel()` first, then `future.set_exception(_take_failure(failed))`. A cancelled unit's failure is never converted, so a waiting diagnostic never holds the worker from the next job (F20). `_take_failure` is total, so a running future is still settled (F19). If even the fixed fallback allocation fails (memory exhaustion, review 7's F19 note), the future is left running instead of pending: the same bound as before, because the ticket's `expired` is already final.
- `test_map_unit_checks.py`: new case `test_a_cancelled_unit_whose_take_fails_never_runs_its_diagnostic_before_the_next_job` (`_Waiting` double: a `__class__` lookup that waits). It also asserts that the getter never ran and that the ticket stays refused.
- Task file: F21 corrections to rows 9-11, 13, 16 (above); the audit W1-W10. Docs: none (docs once, at acceptance).

### Configuration audit (review 7)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Cancel check before the take-failure conversion | n/a | n/a | n/a | F20 case, M1, M2 | safety-bound (no work for an unwanted unit) |
| `map_timeout_s=60`, `teardown_timeout_s=1`, the 1.0 s wait, `_Waiting` | tests | n/a | n/a | n/a | test-only |

No new key, profile value, digest or pinned input changed. No `defect` literal.

### Result and evidence (review 7)

| Check | Result |
|---|---|
| F20 case on `6edff06d` | failed at `second.done()` (above) |
| Mutants M1-M4 on the changed lines (`.tmp/T-MAPTO/mutants7.py`, scratch src, 4.7 MB copy, removed) | **4 of 4 killed**: M1 (convert before the cancel check) and M2 (cancel result ignored, conversion still run) by the F20 case; M3 (raw failure settled) by `[take]`, `[take opaque]`, `[take opaque, no record]`; M4 (untrusted `detached_failure`) by both `take opaque` cases. The script's summary line misread the UTF-16 logs as "survived"; the verdicts come from the decoded `mut-M*.log` files |
| `test_map_unit_*.py` (5 files), `-n 2` | **59 passed** in 14.20 s |
| `cli/test_fix3x2_findings.py` | **27 passed** in 1.71 s |
| `tests/test_hang_bounds.py`, `PYTHONPATH` unset | **23 passed** in 9.97 s |
| ruff check / format --check (`pool.py`, the test file) | `All checks passed!` / `2 files already formatted` |
| mypy `--platform win32` / `linux`, `pool.py` | `Success: no issues found in 1 source file`, both |
| `git diff --check` | clean |

Free RAM and commit memory were at least 8 GiB before every run (lowest 10.6 / 15.1 GiB).

`not_run`: importer set, digest-pin suites, `test_evidence_hash_scopes`, `test_json_depth`, configs sweep and `test_config_key_effect` (PM at premerge; no key or digest input changed); mypy on the test file (tests are not mypy-gated); Linux runtime and CI.

Noticed, not done: the neighbouring class under the W table (conversion before the cancel of later units, `pool.py:510-515`, `layer.py:731`).

### Handoff (review 7)

- **Current status:** F20 is fixed with a red-then-green test, F21 is corrected, and the W1-W10 audit is recorded. Uncommitted on `mapto`.
- **What was already done:** the root-cause audit (only W1 is reachable); 4 of 4 mutants killed; scoped set, hang bounds, ruff, format and source mypy green.
- **What the next agent must do:** PM: run the premerge sets and decide on the neighbouring class (cancel later units before converting).
- **What must not be repeated:** PowerShell 5.1 `*>` writes UTF-16, so read `run.ps1` logs as UTF-16. Pass absolute test paths to `run.ps1`, because it runs from the project root.

## Fix round 3 (review 8)

F22 (P2) is the F19 class again: a diagnostic conversion of a received exception (`detached_failure` reads the overridable `__class__` through `isinstance`, and `str()`) can raise. Round 2 made only the worker take total (`_take_failure`); the map handlers, the prefetch handlers and `Completion.fail` still called `detached_failure` raw. F23 (P3): W11/W13 wording corrected above (the flag and the snapshot share a critical section; cancellation runs after the unlock, before the conversion).

Sites in `src/curation/storage/` that convert, format, classify or read attributes of a caught exception (`rg` for `except`, `__class__`, `type(`, `str(`, `detached_failure`, `reserved_failure`):

| # | Site (head `8913f6e3`) | Exception origin | Reachable | Effect when the conversion raises |
|---|---|---|---|---|
| X1 | `pool.py:351` worker take, `_take_failure` | worker take | yes, already total (F19) | none |
| X2 | `pool.py:521` map `complete`, `detached_failure` | `fn` (received) | **yes** | the callback dies before its bookkeeping; the index stays pending; the map raises `Unsettled` at the unit cutoff, the failure lost |
| X3 | `pool.py:594` map producer handler (F22) | the source (received) | **yes** | no error is published; the map returns the partial `[0]` |
| X4 | `pool.py:453` `map`: `exc.with_traceback(None)` | an inline nested map re-raises `fn`'s raw exception | **yes** (attribute read: a received class can override `with_traceback`) | the override's error replaces the failure |
| X5 | `layer.py:734` prefetch producer handler | source or load (received) | **yes** | the outer handler converts the getter's own error: the source failure is replaced by `RuntimeError` |
| X6 | `layer.py:756` orphan `close()` failure | a received value | **yes** | the remaining orphans are never closed; the getter's error replaces the release failure |
| X7 | `layer.py:758` prefetch outer handler | only what the inner `finally` raises (X6 today) | via X6 only (the X6 test covers it) | as X6 |
| X8 | `completion.py:67` `Completion.fail` (read-ahead action) | the action (received) | **yes** | the record never seals; `value()` raises `Unsettled` at the cutoff, the failure lost |
| X9 | `pool.py:365`, `completion.py:112` | received | no conversion: stored or passed to X8 | n/a |
| X10 | `pool.py:634-659` interrupts, `errors[...].add_note`, `copy_diagnostic` | wait interrupts; errors already converted by this module | no (project-built or built-in values) | n/a |
| X11 | `layer.py:405-416` close errors | received | no: `trusted_failure` first, `rank` in a guarded `try` (RR4-2) | n/a |
| X12 | `layer.py:244-248`, `probe.py:95-96` (`type(exc).__name__`, `str(exc)`) | the project backend (OS, botocore) | no received code | n/a |
| X13 | `adopt.py`, `state.py`, `shards.py`, `base.py`, `posix.py`, `scratch.py`, `keys.py`, `tables.py`, `object_store.py`, `authority.py` | project, OS, botocore or pyarrow types caught by named `except` clauses (they match subclasses, by the real type, not only the exact class; review 9 F26); they re-raise, count, or `str()` a project error. Exception: `shards.py:243` `ShardWriter.__exit__` classified the received body failure with `isinstance` (fixed by T-FAILCONV, site S7) | no | n/a |
| X14 | `pool.py:84` `call_with_retries` passes the caught error to the caller's `retryable` classifier (`posix.py:106,204` `isinstance(e, PermissionError)`, `object_store.py:234` `_retryable`) | backend I/O (OS, botocore) run by project code | no received class (review 9 F26 row) | n/a |

Why rounds 1 and 2 missed the map handlers: round 2 fixed the one site F19 named (the take) and documented `detached_failure` as the trusted primitive, so its callers were read as trusted; review 7's fix moved the map and prefetch conversions after the cancel and audited their order, never their totality. Neither round searched for every caller of the conversion.

Mechanism: one total helper `pool.converted_failure(exc, preserve=())` (the former `_take_failure`, now with `preserve`): `detached_failure`, else the trusted record `reserved_failure`, else a fixed `StorageError`. It never raises (short of the fallback allocation failing) and never returns the received object. X1-X3 and X5-X8 call it; X4 calls the `BaseException.with_traceback` descriptor directly.

### Progress (review 8)

1. Site table and F23 wording written; six cases added to `test_map_unit_checks.py` (X2, X3 `[unit failure|source failure]`; X4; X5; X6-X7; X8). Baseline src copied to `.tmp/T-MAPTO/redsrc` (4.7 MB, `git diff 8913f6e3 -- src` empty) for the red run; fix applied in `src`. Waiting on the memory gate (8.5 GiB RAM, 6.3 GiB commit). Next: red run, then the groups.
2. Red, groups, mutants, lint and mypy: all done (below).

### Changes and reasons (review 8)

- `pool.py`: `_take_failure` becomes the public `converted_failure(exc, preserve=())`, the one total conversion (`detached_failure`, then `reserved_failure`, then a fixed `StorageError`, whose text is now "storage operation failed (diagnostic unavailable)" because the helper no longer serves only the take). `serve` (X1), `complete` (X2) and the producer handler (X3) call it, so their publication and bookkeeping always run. `map` (X4) calls `BaseException.with_traceback(exc, None)`.
- `layer.py`: the prefetch producer handler (X5), the orphan `close()` failures (X6) and the outer handler (X7) call `converted_failure`. `completion.py`: `Completion.fail` (X8) calls it.
- `test_map_unit_checks.py`: `test_a_map_failure_whose_diagnostic_raises_still_fails_the_map[unit failure|source failure]` (X2, X3), `test_an_inline_nested_map_reraises_the_received_failure_itself` (X4, `_Retraced` double), `test_a_prefetch_failure_whose_diagnostic_raises_still_fails_the_consumer` (X5), `test_every_orphan_is_closed_when_a_close_failure_diagnostic_raises` (X6, X7), `test_a_read_ahead_failure_whose_diagnostic_raises_is_sealed` (X8).
- Task file: F23 wording (review 7 fix design and changes) and this section. Docs: none (docs once, at acceptance).

### Configuration audit (review 8)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Total conversion order (detached, reserved record, fixed error) and the fixed fallback text | n/a | n/a | n/a | the six new cases, `take opaque` cases, P1-P7 | safety-bound (a failure always settles and is never replaced or lost) / protocol-bound diagnostic text |
| `map_timeout_s=3`/`60`, `teardown_timeout_s=1`, the 0.2 s hold, `_Opaque`, `_Retraced` | tests | n/a | n/a | n/a | test-only |

No new key, profile value, digest or pinned input changed. No `defect` literal.

### Result and evidence (review 8)

| Check | Result |
|---|---|
| New cases on the `8913f6e3` src (scratch copy, 4.7 MB, removed), PID 59148, `red3.log` | **6 failed** at the intended assertions: `[source failure]` DID NOT RAISE (returned the partial result); `[unit failure]` and read-ahead got `Unsettled`; inline nested got `ValueError`; prefetch and orphan got the getter's `RuntimeError` |
| Group 1 `test_map_unit_*.py` (5 files) `-n 2`, PID 35428 | **68 passed** in 15.83 s (a first attempt, PID 29304, bound only the first file through `-File`: 9 passed; rerun with `-Command`) |
| Group 2 `cli/test_fix3x2_findings.py`, PID 66860 | **27 passed** in 1.73 s |
| Group 3 `tests/test_hang_bounds.py`, `PYTHONPATH` unset (`run-nopp.ps1`), PID 70232 | **23 passed** in 8.72 s |
| Mutants P1-P7 (`.tmp/T-MAPTO/mutants9.py`, scratch src 4.7 MB, removed; logs decoded by BOM) | **7 of 7 killed**: P1 by `[unit failure]`, P2 by `[source failure]`, P3 by the inline nested case, P4 by the prefetch case, P5 by the orphan case, P6 by the read-ahead case, P7 (helper returns the received object) by 2 failures; pytest then hit an INTERNALERROR rendering the raw `_Opaque`, so the script's "survived" label is wrong. PIDs 64412, 102116, 110628, 10640, 78724, 41000, 62540 |
| ruff check / format --check (3 src files, the test file) | `All checks passed!` / `4 files already formatted` |
| mypy `--platform win32` / `linux` (`pool.py`, `layer.py`, `completion.py`) | `Success: no issues found in 3 source files`, both |
| `git diff --check` | clean |

Memory gate (`memwait.ps1`) before every run: the first reading was 8.5 / 6.3 GiB, so the red run waited until 8.7 / 8.2 GiB; later runs had at least 8.9 / 8.6 GiB.

`not_run`: the PM premerge sets (importer set, digest pins, `test_evidence_hash_scopes`, `test_json_depth`, configs sweep, `test_config_key_effect`); no key or digest input changed. mypy on the test file (not gated); Linux runtime and CI.

Noticed, not done: raw `detached_failure` callers outside `storage/` (`concepts/schedule.py:276`, `decode/pool.py:329`, `decode/run.py:244`, `gpu_pass/custody.py:133,145`) may share the class; they are out of this brief's scope.

### Handoff (review 8; supersedes the labels above)

- **Current status:** F22 is fixed for the whole class in `storage/` (X2-X8, one total helper), each reachable site with a red-then-green test; F23 wording corrected. Uncommitted on `mapto`.
- **What was already done:** the site table X1-X13; 7 of 7 mutants killed; groups, ruff, format and mypy green.
- **What the next agent must do:** delta review of `converted_failure` and its callers, `map`'s `with_traceback`, and the six cases. PM: the premerge sets; decide on the out-of-scope callers listed above.
- **What must not be repeated:** `run.ps1 -File` binds only the first `-Rest` value; call it through `-Command` with an `@(...)` array. An INTERNALERROR run has no `FAILED` lines, so read the summary, not the parser's label.
