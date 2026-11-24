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
