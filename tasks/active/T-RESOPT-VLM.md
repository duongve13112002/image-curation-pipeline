# T-RESOPT-VLM: S7 sliding-window dispatch and ledger admission off the slot

Kind: feature. R-IDs: R-006, R-030, R-031, R-001 (decision 296, standing rule S43). Scout findings: `tasks/active/T-RESOPT.md` ranks 1-3 (main checkout). Worktree `.tmp/worktrees/rvlm`, branch `rvlm` from `21cb8ed`. High risk (paid calls, budget): pre-mortem below, two reviewers.

## Brief header

- **Goal:** S7 keeps `max_concurrency` requests in flight per backend while work is queued; results equal the serial path.
- **Done check:** Step 0 + pre-mortem approved; three changes built with differential tests; Configuration audit complete; `docs/stages/S7-vlm.md`, `docs/gpu-execution.md` match; ruff check, ruff format --check, mypy (win32 and `--platform linux`) clean, output quoted; handoff here. No commit.
- **Scope:** `src/curation/vlm/{stage.py,client.py,ledger.py,images.py,stage_answers.py,stage_settings.py,settings.py}`, `src/curation/profile/model.py` (new keys), `configs/*.yaml` (new keys), tests under `tests/vlm/` (+ the config sweep tests if they enumerate keys), the two docs.
- **Out of scope:** GPU pass, S3, review export, thresholds, real providers, GPU or paid calls, `vlm.max_calls_per_cluster` values, an adaptive width controller (Q4).
- **Step budget:** about 90 tool calls (Step 0 used 20).

## Step 0

### What exists (code read, file:line at `21cb8ed`)

- `stage.py:779-872`: queue cut into chunks; per chunk `_ask_in_waves` (`:898-945`) cuts the todo into waves of `sum(max_concurrency)`; `_run_wave` (`:948-1008`) reads every image of the wave (`store.map_reads`), then `client.run` (new pool per call, `client.py:296-305`, waits for the slowest); `answers.put` commits one answer shard per wave (`stage_answers.py:150-162`); the chunk's calls table is written after its last wave. Stop reason: first verdict stop met, or `BACKEND_DOWN` when every sent request of the WAVE failed on the connection and none answered (`:1006`). With width 1 that is "one connection failure stops the stage".
- `client.py:568-672`: per attempt: breaker check, build, `with self._slots[backend]` -> breaker check -> `ledger.admit` (write + LIST of the whole calls prefix, `ledger.py:235-277`) -> breaker check(admitted) -> POST. Transient waits (`TRANSIENT_STATUSES`, Retry-After) sleep outside the slot (`:655`). Probes run alone, first, per role (`:271-289`).
- `client.py:518-536`: `prepare_image` per request (`images.py:98-140`: probe open, verify, decode, EXIF transpose, re-encode); no reuse.
- `ledger.py:1-52` is the contract: an object per attempt, count = listing, last-admitted-write proof, refused tries remove their own object, settle before `BudgetExhausted`, over-count never under-count, no refunds; "a blocked design is the answer for budgets of many thousands".
- `storage/pool.py:80-120` `BoundedPool.submit/map`; storage has no create-exclusive write (posix `os.replace`, object `put_object`), so a sequence-number ledger is not available.

### Proposed design (the ambitious one; narrow ones dropped are named)

**D1 Sliding window (rank 1).** `VlmClient` gets a streaming entry `stream(requests: Iterable[VlmRequest]) -> Iterator[tuple[int, Outcome]]` (position, outcome, in completion order) over a long-lived `ThreadPoolExecutor` per backend of `max_concurrency` workers, created on first use, shut down in `close()`. A dispatcher keeps a per-backend buffer filled from the lazy iterable (bounded in total by the new key `vlm.stage.prefetch_requests`) and submits the next buffered request of a backend the moment one of its workers frees; one backend's full slots never block another's. Probe: the first request of a role that needs one runs alone for that role; the role's other requests stay buffered until it ends (other roles continue); a failed probe fails its role's requests with `attempts_sent` 0, as today. `run()` stays as a wrapper over `stream()` (input order), so callers and tests keep their contract. The stage flattens every non-resumed chunk's leaders into ONE stream (no chunk or wave barrier); images are read ahead through the storage read pool, at most `prefetch_requests` ahead, one read per path inside the window. A chunk's calls table is written as soon as all its items are final (rows in chunk order, as now). Dropped: keep waves but overlap two (still a tail barrier).
- **Commit unit:** new key `vlm.stage.commit_answers` (int >= 1): every `commit_answers` FINAL answers in completion order become one `vlm_answers` shard, rows sorted by queue position; every exit path (end, stop, fatal error, interrupt) first drains the in-flight requests (they are paid) and commits the rest in `finally`. A hard kill loses at most `commit_answers - 1` answers plus those in flight (1 = only in flight; today: the wave in flight). See Q1.
- **Stop:** on a stop verdict the dispatcher pulls nothing more, drains in-flight, commits; chunks with any request submitted are written (unasked items as retryable `unadjudicated` rows, so a resume re-asks only those, from the store first); chunks with nothing submitted are "not reached". `BACKEND_DOWN`: the last W sent outcomes (completion order, W = `sum(max_concurrency)`, the old wave width) were all connection failures with no answer among them: identical to today at width 1 (Q3).
- **In-flight log:** per backend the dispatcher counts `slot_idle_with_work` (a free worker while a request of that backend was buffered, sampled at each dispatch step) and peak in-flight; the stage summary and log carry them (decision 296 "logs of requests in flight and idle gaps").

**D2 Admission off the slot, block leases (rank 2).** New key `vlm.backends.<n>.admission.block_calls` (int >= 1). A client reserves units in blocks: one complete admission (write ONE object of weight k, list, sum weights, keep or remove, retries, settle) per block, then each attempt draws one unit locally under a per-backend lock, BEFORE taking the send slot (no I/O in the slot). A refused block of k is retried with `k' = budget - others` (>= 1) so the last units stay usable (never less evidence). Refill starts when the lease falls to `max_concurrency` units left (derived low-water mark, not a constant), so other workers keep drawing during the refill I/O. Unused units are returned on `close()`, on a backend stop and when a stream ends: write the used-weight object first, then delete the block object (transient over-count only; a failed delete keeps the block counted). `block_calls: 1` writes exactly today's objects (name `<32 hex>`, weight 1). A weighted object is `<32 hex>-<k>`; the count regex accepts both (posix temp names are `<name>.<32hex>.tmp`, still skipped). Listing cost becomes linear in calls/k. The ledger docstring proof is extended to weights and shrink. Dropped: compaction of old objects (an under-count path if a fold races a delete), create-exclusive counters (storage has no such primitive).

**D3 Image memo (rank 3).** New key `vlm.image_memo_bytes` (int >= 0; 0 = off). A client-level LRU of `PreparedImage` keyed by (sha256 of the input bytes, `image_max_side`, `image_resample`, `max_image_pixels`, role `image.format`, `jpeg_quality`, sorted accepted formats, adapter media types); bounded by the sum of prepared byte lengths; an entry larger than the bound is not kept; concurrent misses on one key decode once (a per-key future). Deterministic `ImageError` is not memoized (an error is cheap and must keep its text per request).

### Questions (ranked; proposed answer; PM decision pending user review if unanswered)

1. **Commit order.** Completion-count blocks (rows sorted by position inside a block) vs strict submission-order prefix blocks. Prefix blocks give an answer log byte-identical to serial but hold finished paid answers behind a slow head (lost on a kill). *Proposed: completion-count.* The differential claim is then: calls tables byte-identical, the answer set identical per ask_key (latency fixed by an injected clock), the answer-log shard grouping timing-dependent (it already depends on width today).
2. **Block lease format.** Weighted objects are invisible to a process running the older code (it would under-count them), and a killed process leaves up to `block_calls - 1` reserved units counted for all runs (over-count, never refunded). *Proposed: accept, document "all processes sharing a ledger run this version", example `block_calls: 16`; `1` = today's protocol.*
3. **`BACKEND_DOWN` rule** as the last-W-outcomes window above. *Proposed: yes.*
4. **Adaptive width (AIMD).** None exists; today a transient answer backs off that request only (Retry-After, outside the slot) and width is never lowered, which meets "back off only on real signals, never a low safe start". *Proposed: no width controller in this task (would be a new task with its own keys).*
5. **Example values** (not measured, labelled so): `prefetch_requests: 64`, `commit_answers: 16`, `image_memo_bytes: 268435456`, `block_calls: 16`; dev examples the same. *Proposed: yes.*

### Pre-mortem (each item gets a test; `tests/vlm/test_resopt_vlm.py` unless noted)

| # | Failure | Test |
|---|---|---|
| P1 | Over-spend: two threads refill a lease at once, or several clients share one ledger | 3 clients x width 4 on one in-memory store, budget N, B in {1, 3, 16}: sent attempts <= N, all N spent when work remains |
| P2 | Over-spend: partial-grant arithmetic off by one | Hypothesis (`ci`): budget, B, contenders, failure points -> sum of kept weights <= budget and >= sent |
| P3 | Under-count: lease shrink deletes before the smaller object exists, or a failed write/delete | store that fails at each step: listing count >= sent at every observed instant |
| P4 | Paid answer lost on a fatal error mid-stream (stage bug, storage error, interrupt) | fault injected after k outcomes: every final answer whose attempt was sent is in the store; resume sends none of them |
| P5 | Paid answer lost on a stop (budget, final 429, 401) | stop mid-run: in-flight drained and committed; resume re-sends nothing stored |
| P6 | Double send on resume, or a duplicate ask key sent twice in one run | transport records bodies; resume: no stored ask_key reaches it; duplicates asked once |
| P7 | Answers reordered or chunk rows misplaced | jittered fake transport, width 1 vs 4 vs 2 backends: calls tables byte-identical, answers equal per key |
| P8 | Stored answer bytes changed (memo, lease count) | same run with memo on/off, B=1/B=16: identical request bodies (sha256) and answers |
| P9 | In-flight drops below width while work is queued | gated transport: exactly W held at once; release one -> next starts; `slot_idle_with_work` 0 with prefetch >= W |
| P10 | Breaker: admitted-off-slot attempts sent after a provider trip | after a 401 trip: no POST after the trip except attempts already past the last check (<= width), all counted |
| P11 | Pool threads leak / interrupt sends queued work | after `close()` no `vlm-client` thread alive; KeyboardInterrupt: buffered requests never admitted |
| P12 | Memo grows past its bound or serves another setting | bound respected after N inserts; a changed `jpeg_quality` misses |

### Research required before code

- `concurrent.futures` (`wait(FIRST_COMPLETED)`, `as_completed`, `shutdown(cancel_futures=True)`, `Future.cancel`) in installed CPython 3.12.10 `Lib/concurrent/futures/{_base,thread}.py`; Windows vs Linux differences (none expected: pure threads).
- Storage guarantees as stated: `storage/layer.py:460-465` (listing not a snapshot), `ledger.py:9-25` (list-after-write premise), posix temp name `posix.py:32,49`, object store `put_object` (no exclusive create).

### Configuration impact

| Key (new) | Schema | Profiles | Meaning |
|---|---|---|---|
| `vlm.stage.prefetch_requests` | `profile/model.py` stage obj, int >= 1, required | every `configs/*.yaml` with `vlm.stage` | requests read ahead and buffered beyond those in flight (memory bound) |
| `vlm.stage.commit_answers` | int >= 1, required | same | final answers per answer shard (kill loss bound) |
| `vlm.backends.<n>.admission.block_calls` | admission obj, int >= 1, required | every backend block | ledger units reserved per admission |
| `vlm.image_memo_bytes` | int >= 0, required | every `vlm` block | prepared-image memo bound; 0 off |

Existing keys read, unchanged: `vlm.backends.<n>.max_concurrency` (width; now per-backend pool size), `admission.max_tries/pause_s`, `retries.*`, `timeout_s`, `vlm.stage.chunk_requests` (now the calls-shard size only, not a barrier), `storage` read pool size (read-ahead workers). Removed literal: none. The stage hash: the new keys change scheduling, not what is asked or how the view is cut, so they stay out of `stage_hash` and `ask_key` (as concurrency and budget do today; `chunk_requests` stays in `stage_hash` because it cuts the chunks, `stage.py:418`).

## Steps

PM approved Step 0 with answers Q1-Q5 as proposed (QA FEEDBACK 2026-11-17; PM decisions pending user review).

1. Keys: `profile/model.py`, `vlm/settings.py`, `vlm/stage_settings.py`, both example profiles (`block_calls: 16`, `image_memo_bytes: 268435456`, `prefetch_requests: 64`, `commit_answers: 16`, labelled unmeasured).
   Test helpers: `ledger_child.py` and one `admission=` override in `test_vlm_client.py` carry `block_calls: 1`. Next: ledger leases.
2. D2 `ledger.py`: weighted objects `<32hex>-<k>` (regex bounded 18 digits), count = sum of weights, `reserve(units)` with partial grant `max(1, min(w, budget - others))`, `shrink` (write used, then remove), `Lease` (draw with no I/O, early refill below `max_concurrency` free, `release`). Docstring extended (weights proof, version rule, why no marker).
   `admit` = `reserve(1)`: byte-identical object and payload to before. Settings/ledger suites: 158 passed.
3. D3 `images.py` `PreparedMemo` (sha256 of original bytes + every prepare argument; LRU by prepared bytes; single-flight; errors not kept); `client._prepare` uses it.
   Client: per-backend long-lived pools (`vlm-client-<backend>`), `Dispatch` sliding window (`dispatch()` context, `stop`, `drain`, `peak`, `idle_waits`, `dropped`), `run()` = dispatch over the list, `_draw` before the slot, leases released when the last run/call ends and at `close`.
4. Client suite after step 3: 5 failures left (below). Step budget spent (about 85 calls): stopped here per footer rule 17.

## Handoff (partial; budget spent)

Resumed by a fresh worker (2026-11-17; PM: put the breaker check back before the send slot).

5. Breaker check re-added right before `_draw` (`client._execute`). The 5 tests re-judged: interrupt hooks `Dispatch.stop` (buffer dropped, sends <= width-1, nothing dropped counted, no thread after `close`); N-6 runs a dispatch (1 send, 1 counted, Claude peak 1); N-4, R-C, F2 pinned to `block_calls: 1` (their `admit` hook is the count). New: a request held in its build until a 401 trip is neither counted nor sent (B=1 and 16). `test_vlm_client.py` 119 passed. Next: stage.
6. Stage D1 (`stage.py` `_Run`, `_Feeder`): one stream over every unfinished chunk; `Dispatch.buffered`, `in_flight`; a failed probe yields its own outcome before the unsent ones. Stage tests re-judged (kill test: `commit_answers: 2`; `ContendedClient` patches `_guard`, passes `dispatch`, `undo()`). S7 stage files 117 passed.
7. `tests/vlm/test_resopt_vlm.py` (26 passed); docs; ruff, format, mypy x2, eol clean. Class sets: 222 failed (profile metadata, step 8).
8. QA round: `vlm.image_memo_bytes` READ_RULES row (`profile/reads.py`, owners S7 and G like `vlm.image_max_side`); `contracts/schemas/profile.v0.schema.json` gets exactly the four hunks `python -m curation.profile.export --dir <scratch copy> --write` produced (applied with Edit); `export --dir contracts/schemas --check` exit 0. Class set (84 files, test_slot, `-n 2`, basetemp `D:/Project_github/image-curation-pipeline/.tmp/rvfin/bt`, 1.2 GB written, deleted): **3974 passed, 15 skipped, 0 failed** (log `.tmp/T-RESOPT-VLM/classsets.txt`; it ran before a comment-only shortening of the new `reads.py` line). Mutants (scratch copy of `src/`, 3.8 MB, `-o pythonpath=<copy>/src`, import origin asserted; 7 VLM test files, `-x`; `.tmp/T-RESOPT-VLM/mutants.txt`): client.py 2/2 killed (M1 pre-draw breaker check, M2 probe-outcome order), stage.py 4/5 killed (M3 post-stop unsent ignore, M4 uncommitted gate, M5 read-window target, M6 `in_flight == 0` arm; **M7 `if not trigger` -> `if True` SURVIVED**), ledger.py 1/1 (M8 no shrink on release), images.py 1/1 (M9 memo key without settings): 8/9 killed. ruff check "All checks passed!"; ruff format --check "67 files already formatted"; mypy win32 and `--platform linux` "Success: no issues found in 42 source files"; eol_check clean; `export --check` exit 0.

### Research evidence

| Claim | Source (installed CPython 3.12, `Python312/Lib/concurrent/futures`) | Class |
|---|---|---|
| A worker turns any BaseException (KeyboardInterrupt) into the future's exception and keeps running | `thread.py:54-60` `_WorkItem.run` | source-verified |
| `wait(fs, return_when=FIRST_COMPLETED)` returns once one future is done | `_base.py:263` | source-verified |
| `Future.cancel()` is False for a RUNNING/FINISHED future, True otherwise (used by `_Feeder.close`) | `_base.py:364-381` | source-verified |
| `shutdown(wait=True, cancel_futures=True)` cancels queued items, joins workers (`VlmClient.close`) | `thread.py:220-223` | source-verified |
| Pure threads: no Windows/Linux difference in these paths | same files, no platform branch | source-verified |

### Decisions taken (PM decisions pending user review)

- Breaker read right before the count (PM answer). A dispatch never waits for the send semaphore (pool size = slots), so "waits for a slot" = waits for a pool worker; such a request is checked before it is counted.
- A key repeated across chunks is asked once per run (its first item); before, a later chunk re-asked a key whose earlier ask failed retryably. Saves a likely-failing paid call; the next run retries it.
- After a stop, an unsent outcome (breaker-withheld, probe-failed) is not recorded, and an unsent outcome that triggers the stop is counted in `n_asked` but not recorded: which of several racing triggers wins must not decide which chunk is written.
- `BACKEND_DOWN` (Q3 refined): also when every sent request since the last answer failed on the connection and none is in flight; needed so a failed probe (sent alone) still stops, as at width 1 before.
- A chunk's calls table waits until its answers are committed (a table never names an answer missing from the store).
- P1 across clients: units leased by a live client are invisible to others until released (at most `block_calls - 1` per client); the test gives every client more work than the budget, so the budget is spent in full.

### Configuration audit

| Key | Validated in | Example profiles | Non-default override test | Refusal test |
|---|---|---|---|---|
| `vlm.stage.prefetch_requests` | `stage_settings.py:109` `_int(..., 1)` | both `configs/*.example.yaml` (64, unmeasured) | `test_resopt_prefetch_requests_override_bounds_the_reads_ahead` (2: reads <= 3) | `test_resopt_the_stage_keys_refuse_a_bad_value` (0, True, 1.5) |
| `vlm.stage.commit_answers` | `stage_settings.py:110` `_int(..., 1)` | both (16, unmeasured) | `test_resopt_commit_answers_override_sets_the_answers_per_shard` (2: 3 shards of 6) | same test (0, False, "16") |
| `vlm.backends.<n>.admission.block_calls` | `settings.py` (first worker) | both (16) | `test_resopt_block_calls_override_sets_the_units_per_ledger_admission` (1 vs 16) | `test_vlm_settings.py:76-79` (0, 1.5, True, sentinel) |
| `vlm.image_memo_bytes` | `settings.py` (first worker) | both (268435456) | `test_resopt_image_memo_bytes_override_decides_whether_one_image_is_prepared_once` (0 vs bound) | `test_vlm_settings.py` refusal rows (first worker) |

Retained literals in the changed path: `_PROBE_RUNNING/_PROBE_DONE/"failed"` protocol-bound (internal states); `max(1, ...)` read-window floor safety-bound (the stream must move); `BACKEND_DOWN` protocol-bound. No deployment value in source.

**Second worker (2026-11-17), supersedes the labels below:**
- **Current status:** D1 (client + stage), D2, D3 built; work items 1-4 of the PM brief done; ready for the two reviewers. Not committed.
- **What was already done:** see Steps 5-8 above. Runs (test_slot, `-n 2`, commit-free memory 14.7-18.1 GB): `test_vlm_client.py` 119 passed; S7 stage files 117 passed; `test_resopt_vlm.py` 26 passed (Hypothesis lease property, `ci` profile, inside it); class sets (84 files: configs sweep, `test_config_key_effect`, pin suites, importers of changed modules): **222 failed, 3752 passed, 15 skipped** (1082 s; log `.tmp/T-RESOPT-VLM/classsets.txt`). All 222 failures are the new keys missing from profile metadata, not behaviour: 221 in `tests/profile/test_schema_export.py` (the generated profile JSON schema has no `image_memo_bytes` etc.: "Additional properties are not allowed ('image_memo_bytes' was unexpected)") and 1 in `test_config_key_effect.py::test_every_leaf_of_the_profile_has_an_owner_stage` ("keys no stage reads (add a READ_RULES row): ['vlm.image_memo_bytes']"). **Not fixed: step budget spent.** `ruff check` "All checks passed!"; `ruff format --check` "49 files already formatted"; mypy win32 and `--platform linux` "Success: no issues found in 24 source files"; eol_check "clean".
- **What the next agent must do:** (QA round done: schema + READ_RULES fixed, class set green, mutants 8/9.) Add the test that kills M7: patch `VlmClient._guard` so every request returns `Outcome(id, None, BudgetExhausted(...), 0)`; with the rule, `run_adjudication` writes no chunk (`chunks_not_run == len(chunks)`); with M7 chunk 0 is written. Then review (two reviewers, high risk); 3-10 mutants on changed lines (`_execute` pre-draw check, `_Run._outcome` trigger/stop rules, `_Feeder._top_up` target, `_write_ready` uncommitted gate, `Dispatch._finish` order) — not_run here; P11 "KeyboardInterrupt: buffered never admitted" is covered by the client interrupt test (nothing dropped is counted); the differential compares calls rows value by value (`calls()`), not raw Parquet bytes.
- **What must not be repeated:** Step 0; the 5 client test re-judgements; the stop/trigger rule analysis (Decisions above).
- **Noticed, not done:** CLI `cli/outcome.py` does not print `peak_in_flight`/`idle_waits` (out of scope); adaptive width (Q4 follow-up).
- **not_run:** mutants (step budget); `test_evidence_hash_scopes`, `test_json_depth` (not in this repository); full suite (never, by brief).

**First worker's labels (history):**
- **Current status:** D2, D3 and the client half of D1 are written; the stage half of D1 is NOT started. Not commit-ready.
- **What was already done:** keys + both example profiles; ledger leases; memo; `Dispatch`. Run: `tests/vlm/test_vlm_settings.py tests/vlm/test_vlm_ledger.py` 158 passed (through test_slot, `-n 2`, free virtual memory 18.3 GB). Earlier run of `test_vlm_client.py`+ledger+settings: 262 passed, 7 failed; the 2 settings ones are fixed since.
- **Known failing (5, `tests/vlm/test_vlm_client.py`), cause = tests pinned to the old mechanics, not yet re-judged:**
  - `..._an_interrupt_stops_what_is_still_queued_and_leaves_no_thread`: patches `ThreadPoolExecutor.shutdown` of the per-run pool; pools are long-lived now. Rewrite: hook `Dispatch.stop` (queued dropped first, then release the gate); assert `dropped` non-empty and sends <= width.
  - `..._requests_queued_behind_a_final_429_...` (:1214), `..._not_sent_when_another_slot_tripped_the_breaker_meanwhile` (:1311), `..._sent_when_the_budget_itself_tripped_...` (:1353), `..._a_provider_stop_after_a_budget_trip_still_withholds_...` (:1408): the `Slot` gate helper (:1236) assumes admission INSIDE the slot. The admission now runs before the slot (the brief's rank 2). The guarantees (N-4, R-C, breaker) must be re-proved with the gate moved to `_draw`; one inside-slot breaker check before admission was dropped (`client.py` `_execute`), which can count one more withheld attempt per waiting request after a provider trip. The next agent must decide whether to re-add a check between `_draw` and the slot.
- **What the next agent must do:** (1) fix the 5 tests above; (2) the stage half of D1 in `stage.py`: one stream over all non-resumed chunks via `client.dispatch(source, buffer=prefetch_requests)`, read-ahead through the storage read pool with one read per path inside the window, answer commits per `commit_answers` in completion order (rows sorted by queue position), `drain()` and commit in `finally`, chunk table written when complete, the `BACKEND_DOWN` last-W rule, `peak`/`idle_waits` into `StageSummary`; (3) the pre-mortem tests P1-P12 plus the override tests (`block_calls`, `image_memo_bytes`, `prefetch_requests`, `commit_answers`; only the `block_calls`/`image_memo_bytes` refusal cases exist, in `test_vlm_settings.py`); (4) docs `docs/stages/S7-vlm.md` (line 42 wave text; ledger version rule), `docs/gpu-execution.md`; (5) the class test sets, ruff, mypy; (6) the `Configuration audit` table.
- **What must not be repeated:** Step 0 design and questions (approved); the `Lease` misplacement (it was inserted inside `CallLedger` once and cut off the probe-record methods; fixed).
- **Noticed, not done:** adaptive width (step down on 429 or overload, back up when it clears): PM files it as a follow-up task (Q4).
- **not_run:** stage tests, the configs sweep, `test_config_key_effect`, digest-pin suites, ruff, mypy, mutants, Hypothesis property test: not reached within the step budget. `test_evidence_hash_scopes`, `test_json_depth`: not in this repository.
