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

