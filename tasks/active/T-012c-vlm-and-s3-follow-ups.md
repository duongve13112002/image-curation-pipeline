# T-012c: S7 client follow-ups and the S3 text-stage VRAM record

## Task brief

- **Task name:** T-012c, the open items left by T-012b and T-009 (see `tasks/STATUS.md`, "Open for T-012c", and the two review reports the brief names).
- **Responsible role:** dev (Claude Code worker through `cli_worker.py`).
- **Task difficulty and assigned model:** small bugfix set; Claude Sonnet 5.5 (`dev-large`).
- **Reasoning effort and reason:** `high`: one item is a timer race in the HTTP client's connection pool.
- **Preloaded skills:** `config-audit`, `handoff-report`.
- **Current status:** built, not committed, not yet reviewed (see Handoff).
- **What was already done:** the S7 client, provider adapters and budget ledger (T-012a, T-012b, merged, CI green); stage S3 (T-009, merged).
- **Expected output:** each item fixed with a test that fails without the fix, docs corrected, CPU only.
- **Constraints and security cautions:** no paid call, no GPU, no network beyond loopback, never touch `.secrets/`.
- **What must not be repeated:** tests whose result depends on scheduling luck or wall-clock speed (the T-012b class 1); a bound checked on part of its inputs.
- **Ignored evidence paths:** `.tmp/T-012b/opus-retest1.md` (Git-ignored retest report with the reproductions of N1 and N2).

### Research required before code

1. urllib3 2.8.0 pool: what `_get_conn`, `_put_conn`, `release_conn` and `HTTPResponse.close` do with a closed socket (read in Step 0, rows R1-R3; N130 covers the rest).
2. What the platform accepts for a timeout: `threading.Timer`, `socket.settimeout` (rows R4-R5; Linux `not_run`).
3. S2's `gpu_meta.json` writer, to copy field name and file kind (row R6).

### Configuration impact

- **New profile key: none.** No schema, example-profile or `schema --check` change.
- **(A)** `vlm.backends.<n>.timeout_s` (schema `profile/model.py:106`, read at `vlm/settings.py:382`, used at `client.py:584` and `transport.py:186-190`): gains a load-time upper bound. Examples (`configs/*.example.yaml`) hold sentinels or small values and stay valid.
- **(B)** none (transport internals; `READ_BACKSTOP_FACTOR` stays `safety-bound`).
- **(C), (D)** none (comments, docs, tests).
- **(E)** none: one new evidence file in the S3 text shard (`concept_text_meta.json`), no setting.

## Step 0

**Unknowns and failure modes.** Read-only so far; two probes run in scratch (results below, scratch deleted).

| Item | Root cause (confirmed) | Evidence |
|---|---|---|
| (A) | `timeout_s` is validated only as finite and `> 0` (`settings.py:382`). Its three consumers have platform limits: `threading.Timer(timeout_s)` (limit `TIMEOUT_MAX`), `urllib3.Timeout(connect=timeout_s)` and `read=2*timeout_s` (`transport.py:186`) both reach `socket.settimeout`. Probe, Windows 11, Python 3.12.10: `TIMEOUT_MAX` 4294967; `socket.settimeout` accepts at most 2147483.647 (= `INT_MAX` ms, exactly `TIMEOUT_MAX / 2`); a `Timer` with `timeout_s` above `TIMEOUT_MAX` dies in its thread with `OverflowError` (reported to `threading.excepthook` only), so the request keeps **no total deadline** and ends only on the 2x backstop, which itself overflows at `settimeout`. A bound of `TIMEOUT_MAX` alone, like the other waits, would still be a bound checked on part of its inputs: on Windows `timeout_s` between 1073741 and 4294967 would load and fail at the first request. | probes `probe_a.py`, `probe_a2.py` (R4, R5) |
| (B) | Check-then-act in `Transport.post` (`transport.py:207-213` checks `watch.expired`, then `:228` cancels the timer, `:234` returns the connection with `release_conn()`). A timer that fires in that gap closes the socket of a connection that is already read to the end; urllib3 then pools it with a closed descriptor and the next `_get_conn` fails in `is_connection_dropped` (`poll` on fd -1). Reproduced with a timer double whose `cancel()` fires the deadline first: request 1 returns 200, request 2 on the same pooled connection raises `TransportError connection: ValueError: file descriptor cannot be a negative integer (-1)`, request 3 succeeds (the failed connection was dropped). After `timer.join()` (`:229`) `expired` is final, so the fix looked like one decision there: close the response when `expired` is set (**disproved at the build, see Steps 1 and N138: urllib3 had already pooled the connection inside `read()`; the fix is connection ownership**). | probe `probe_b.py` (R1-R3) |
| (C) | Docs say a settle residual needs a removal that outlasts the wait. With three or more contenders, two other contenders' *new* refused tries written during the settle also raise the recount, whatever the delete latency (N1). Deterministic with the ledger's `sleep` seam: the sleep callback of A's settle deletes X's object and writes Y's and Z's tries. | `opus-retest1.md` N1 |
| (D) | No test row sits near `pause_s * (max_tries + 1)` (`settings.py:406`), so removing `+ 1` survives (mutant mc, 93 passed). Rows `pause_s = 0.95 * TIMEOUT_MAX / 5` (loads) and `1.1 * TIMEOUT_MAX / 5` (refused) with `max_tries` 4 fail only with the `+ 1`. | `opus-retest1.md` N2 |
| (E) | S2 writes `peak_vram_mb` into `gpu_meta.json` in its shard (`gpu_pass/shard.py:237-251, 353`; contract `contracts/README.md:81`); S3's `run_text_task` measures it (`compute.py:148`), checks it, stores it in `TaskResult.peak_vram_mb` (in memory only) and commits only `concept_text.parquet`. | `opus-retest1.md` N-F1 (T-009) |

Failure modes of the fix: (A) a probe call at load on a platform with another limit (it asks the platform, so it cannot drift); (B) closing the connection of a *good* answer costs one reconnect, no more; (E) a new file in the text shard must not disturb the shard's listing readers (`read_listed_table` reads by name) or the resume check (digest, not file set).

**Class sweep plan (instance lists go into the task file at the build; counts in the report).**
- (A) every wait or window value of `vlm.backends.<n>` and `retries.*`: `timeout_s` (**no bound: defect**), `retries.backoff_s` with `retries.max` and `backoff_shape`, `retries.max_retry_after_s` (both bounded by `_check_longest_wait`), `admission.pause_s` with `admission.max_tries` (`_check_settle_wait`), `retries.jitter` (a fraction, no unit), the derived admission pause (inside the settle bound). Seen so far: 5 values + 1 derived, 1 defect. Outside the VLM package, about 9 other `*_timeout_s` / `retries` keys in `profile/model.py` (S0 to S3, download, storage) have no `TIMEOUT_MAX` check: `Noticed, not done`.
- (B) every read or change of a connection's state after a timer or another thread may have touched it: `post` release at `:234` (**defect**), the `:207` check, `fire` reading `conn.sock`, `_register` and `_mark_connected` (write-then-read ordering, R2-1), the urllib3 error path (closes the connection and pools `None`, `connectionpool.py:855-870`: safe, read), `Transport.close` (`_pool.clear()` while requests are in flight), `client.py:218` `close` (the client holds no connection). Seen: 7, 1 defect. A test per defect or an argument per safe site.
- (C) and (D) every statement of the residual risk: `ledger.py:37-42` and `:286-291`, `docs/stages/S7-vlm.md:34`, `docs/implementation-notes.md:38` and `:40`, `tests/vlm/test_vlm_ledger.py:155` and `:512`, `tests/vlm/test_vlm_client.py:635-643`; then every `raise VlmConfigError` check in `settings.py` against a row that pins its boundary (the four numeric bounds, the budget agreement, the wire depth), each unpinned one gets a row or is listed.
- (E) every measured runtime value of S2 and S3: S2 `gpu_meta.json` has `images`, `statuses`, `peak_vram_mb` (recorded); S3 has `statuses` and `peak_vram_mb` (in `TaskResult`, in memory) and `worker_id`, `sweep_note` (run report only); no stage measures a duration. Only the S3 text-stage peak is lost after the run. Stats and score tasks measure no VRAM (their backend is not a model host): `Noticed, not done`.

**Files I will touch.** `src/curation/vlm/settings.py` (A), `transport.py` (B), `ledger.py` (C comments); `src/curation/concepts/compute.py`, `tables.py` (E); tests: `tests/vlm/test_vlm_settings.py`, `test_vlm_transport.py`, `test_vlm_ledger.py` (comments and one new test), `tests/concepts/test_s3_stage.py` (E); docs: `docs/stages/S7-vlm.md`, `S3-concept-scores.md`, `docs/implementation-notes.md`, `contracts/README.md`, `contracts/vlm-request.md`, notes `N137` (timeout limits, experiment) and `N138` (urllib3 pool release of a closed connection, source-verified) with the `docs/note/README.md` index; this task file. Nothing else.

**Questions (ranked, each with my proposal).**
1. **(A) What is the bound?** The platform's real limits are not a published constant (`socket.settimeout` has none). Proposal: refuse at load unless `timeout_s <= TIMEOUT_MAX` (the `Timer`) **and** `socket.settimeout(timeout_s * READ_BACKSTOP_FACTOR)` is accepted (called on an unconnected socket, no network), so the bound is what the platform takes, same reasoning as the other waits; boundary test finds the platform's limit by bisection, so it holds on Linux too. Narrow design dropped: `TIMEOUT_MAX` alone (leaves the Windows gap above).
2. **(B) A fully read answer whose deadline fired in the gap:** proposal: return the answer (the call is already counted and paid, R-001) and leave the pooled connection untouched (decided wording; fix round 1 refines it: only a deadline that fired *after* the hand-back returns the answer, one that fired before it may have cut the read and ends as `read_timeout`); the narrow alternative (always raise `read_timeout`) throws away a finished call.
3. **(E) File name and keys:** proposal `concept_text_meta.json` (stage-prefixed like `decode_meta.json`, `pairs_meta.json`, `gpu_meta.json`) with `peak_vram_mb` (same name as S2), `compute` (`cpu` or `gpu`, so a null peak is explained) and `texts` (rows encoded); written for every text shard, evidence only, read by no stage.
4. **(C)** Proposal: add the three-contender case as a deterministic test through the `sleep` seam, named and commented as a *pinned documented residual* (it asserts the false `BudgetExhausted`, so a future fix must change the test and the docs together).
5. **Out of scope, for your information:** the other `*_timeout_s` keys outside `vlm` have no load-time bound (listed above); I will not touch them unless you ask.

**Plan and finish line.** (1) failing tests first for B, A, D, E, C (the B test must fail on current code every run); (2) fixes A, B, E; (3) comments and docs C, contracts; notes N137, N138; (4) B test in a repeat loop of 50, `tests/vlm`, `tests/concepts`, `tests/profile` once each in separate `test_slot.py` calls; (5) 3 to 6 mutants on changed lines in a scratch copy; (6) audit rows, clean scratch. Finish line: the five items each fixed with a test that fails without the fix, and the three pytest calls green.

**PM answers (build approval):** all six accepted. Question 5 is in scope (one complete fix per class): the shared validator bounds every wait key of the profile. Notes N137 and N138 used (N139 unused).

## Steps

1. Item 2 first (failing test), then found the real cause is wider than Step 0 said: urllib3 releases the connection inside `resp.read()` (N138), so a first fix in `post`'s `finally` failed the test; fixed with connection ownership (`_Deadline.hold`, `let_go`, `_hand_back` in both pool classes).
2. Item 1 and the class: `curation/profile/waits.py` (`wait_problem`, `retry_wait_problem`, `WAIT_KEYS`), rule `wait_limits`, schema regenerated, VLM loader uses the same validator; tests `tests/profile/test_wait_limits.py` (40) and rows in `test_vlm_settings.py`.
3. Item 5 rows, item 6 (`concept_text_meta.json`), item 3 (ledger texts and pinned test), docs, N137, N138; ruff, mypy, 7 mutants, 50-run loops; the three suites once each.

### Class sweep: instances

- **(A) every time-valued key of the profile: 26** (`waits.WAIT_KEYS`, a test compares the table with the key set of a ready profile). Bounded: 8 waits (`runtime.vram_check.poll_s` sleep, `query_timeout_s` subprocess wait, `storage.scratch.claim_stale_s` heartbeat `Event.wait`, `claim_poll_s` sleep, `model_store.download.claim.stale_s` heartbeat, `claim.poll_s` sleep, `gpu_pass.worker_stop_s` and `concepts.run.worker_stop_s` process join), 5 socket timeouts (`storage.object.timeouts.connect_s` and `read_s`, `model_store.download.timeouts.connect_s` and `read_s`, `vlm.backends.<n>.timeout_s` at factor 2 = Timer, connect and read backstop), 3 doubling retry chains (`storage.object.request_retries`, `storage.posix.replace_retries`, `model_store.download.retries`), 3 VLM keys checked by the VLM loader with the same `wait_problem` (`retries.backoff_s` with its chain, `max_retry_after_s`, `admission.pause_s`). Left without a bound, reason in the table (compared with a clock or a file age; their loops wait on other keys): `runtime.vram_check.wait_timeout_s`, `gpu_pass.shard_timeout_s`, `concepts.run.shard_timeout_s`, `storage.write.orphan_min_age_s`, `integrity.decode_time_limit_s` (wait cut to 0.5 s), `integrity.worker_start_timeout_s` (same), `model_store.download.claim.wait_timeout_s`. Defects found: 16 keys had no bound (the 8 + 5 + 3 above); the VLM `timeout_s` was the worst (a silent dead timer).
- **(B) reads or changes of a connection's state after a timer or another thread may have touched it: 8.** `post` release (defect, fixed), `fire` reading `conn.sock` (defect: it could close a pooled connection; fixed by the lock and `let_go`), the `:207` expiry check (kept, correct: it decides the label before the answer is accepted), `_register` and `_mark_connected` (write then read, R2-1, unchanged), urllib3's error path (pools `None`, safe), `Transport.close` with requests in flight (urllib3 `_put_conn` on a closed pool closes the connection, not changed), `client.py` close (holds no connection), `HTTPResponse.read`'s own release (the new fact, N138).
- **(C)/(D) residual-risk statements: 8 sites** corrected or checked: `ledger.py` module docstring and `_settle` docstring, `S7-vlm.md` Budget bullet, `implementation-notes.md` (2 paragraphs), tests `test_vlm_ledger.py` (the two-process docstring corrected, the R-B test statement is accurate and unchanged), `test_vlm_client.py` docstring corrected. Load-time numeric checks of `vlm/settings.py`: the four wait checks now have boundary rows (settle: the `+ 1` pinned, mutant mc killed; retry floor: existing; longest wait: existing; request timeout: new), `jitter` had refusals but no boundary row (added), the `_int`/`_number` lower bounds have refusal rows only (their boundary is the schema's `min`; not added).
- **(E) measured runtime values of S2 and S3:** S2 `gpu_meta.json`: `images`, `statuses` (counts), `peak_vram_mb`, recorded. S3: `peak_vram_mb` of the text task (was in memory only, now `concept_text_meta.json`), `statuses` counts (in the tables' row counts; `texts` added to the meta), `worker_id` and `sweep_note` (run report only, not measurements). No stage measures a duration. Noticed, not done: the S3 stats and score tasks measure no VRAM (their backend is not a model host).

## Completion report

- **Work completed:** items 1 to 6 (A to E and the class of A).
- **Result and evidence:** (B) `test_vlm_transport_a_deadline_after_the_answer_was_read_returns_it_and_leaves_the_pooled_connection_untouched` (named `..._and_never_pools_the_connection` at the build; renamed in fix round 1, because urllib3 does pool the connection) fails on HEAD's transport 50 of 50 and passes after the fix 50 of 50 (one process, `pytest.main` in a loop; the unit test `..._only_while_the_request_holds_it` also 50 of 50); (A) `test_vlm_settings_a_request_timeout_the_platform_cannot_take_is_refused_at_load` and `tests/profile/test_wait_limits.py` (one override and one refusal test per checked key, 16 + 16 rows); (D) mutant mc killed by `..._a_settle_wait_no_sleep_can_take_is_refused_at_load[...-4-False]`; (C) `test_vlm_ledger_pinned_residual_risk_...`; (E) `test_the_text_stage_records_its_peak_vram_...` and `..._a_null_peak_on_a_cpu_run...`. Suites, each once after the last edit except one added test file run alone afterwards (`test_vlm_settings.py`, the jitter row, 97 passed): `tests/vlm` 425 passed 1 skipped (77.8 s), `tests/concepts` 128 passed (57.8 s), `tests/profile` 1250 passed 2 skipped (151 s). `ruff check` clean, `ruff format --check` clean, mypy clean on the changed packages and test files, `python -m curation.profile.export --check` clean (schema regenerated for the new rule).
- **Important changes and reasons:** `profile/waits.py` (new) and rule `wait_limits` (a class fix, PM answer 2); `vlm/transport.py` ownership of the connection (N138); `vlm/settings.py` uses the shared validator; `concepts` writes `concept_text_meta.json` and `run_text_task` takes a required `compute`; docs and contracts updated; N137, N138.
- **Problems, risks and remaining work:** Linux and Python 3.11 `not_run` (the limits are asked of the platform, so the code is platform-neutral, but no Linux figure was read). A profile may now load on one platform and be refused on the other (documented). `time.sleep` is held to `TIMEOUT_MAX`, stricter than Windows needs (N137); the process join was wrongly held to `TIMEOUT_MAX` alone (fixed in round 1, Opus F1). The S7 stage's handling of a contended admission (`LedgerError`) is still T-012 (out of scope). While deleting scratch I ran `Remove-Item -Recurse` over `.tmp/T-012c`, which held five pytest `current` links pointing inside the same tree: nothing outside it was touched (`git status` unchanged), but the rule says never recurse through links.

### Mutants (7, scratch copy, `-o pythonpath=`, scratch `pyproject.toml`; deleted)

| # | Mutation | Result |
|---|---|---|
| m1 | `waits.py` socket probe disabled (`socket_factor > 1e18`) | killed (`test_a_wait_the_platform_cannot_take_is_refused_at_load[storage.object.timeouts.connect_s]`) |
| m2 | `waits.py` chain exponent `retries - 1` to `retries` | killed (`..._largest_wait_..._loads[storage.object.request_retries.backoff_s]`) |
| m3 | `transport.py` `_hand_back` does not let go | killed (the end-to-end test) |
| m4 | `transport.py` `let_go` never closes a fired connection | killed (the unit test) |
| m5 | `settings.py` socket factor `READ_BACKSTOP_FACTOR` to 1 | killed (`test_vlm_settings_a_request_timeout_...`) |
| mc | `settings.py` settle `(max_tries + 1)` to `max_tries` | killed (`..._settle_wait_..._[954437.11-4-False]`) |
| m6 | `compute.py` meta peak written as null | killed (the S3 stage tests; the first failure was `test_the_stage_runs_every_step_and_writes_the_documented_tables`, the dedicated test is not the one that stopped the run) |

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
| R1 Does a closed socket in a pooled connection fail the next request? | urllib3 2.8.0 `connectionpool.py:262-298` (`_get_conn` calls `is_connection_dropped`), probe `probe_b.py` (Step 0, deleted) | raw | pooled connection with a closed descriptor: next request raised `ValueError: file descriptor cannot be a negative integer (-1)`, mapped to `connection` | source-verified, experiment (Windows) |
| R2 Does `HTTPResponse.close()` close the connection? | urllib3 2.8.0 `response.py:1309-1319` | raw | `close()` closes `_fp` and `self._connection`; `release_conn()` (`:810-815`) then pools the (closed, `sock` None) connection, which reconnects cleanly | source-verified |
| R3 What does urllib3's error path pool? | `connectionpool.py:855-870` | raw | on an exception it closes the connection and pools `None`: a late `fire` cannot touch a connection another request owns | source-verified |
| R4 What can a `Timer` take? | probe `probe_a.py` (Windows, 3.12.10) | raw | `TIMEOUT_MAX` 4294967 works; above it the timer thread raises `OverflowError` (only `threading.excepthook` sees it) and never fires | experiment (Linux `not_run`) |
| R5 What can `socket.settimeout` take? | probe `probe_a2.py` (bisection) | raw | largest accepted 2147483.647 s = `TIMEOUT_MAX / 2` on this machine; urllib3's connect and read (2x) timeouts pass through it | experiment (Linux `not_run`) |
| R7 When does urllib3 pool the connection after a complete read? | urllib3 2.8.0 `response.py:957-976` (`_error_catcher` `finally`: `release_conn()` once the original response is closed), N138 | raw | inside `resp.read()`, before the caller's check; a first fix in `post`'s `finally` therefore failed the test | source-verified, experiment |
| R6 S2's meta writer | `gpu_pass/shard.py:347-363`, `contracts/README.md:81` | raw | JSON, sorted keys, compact separators, written with `write_bytes` in the shard; key `peak_vram_mb` | source-verified |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| `vlm.backends.<n>.timeout_s` | `vlm.backends.<n>.timeout_s` | finite, above 0, `<= TIMEOUT_MAX`, `2 *` it accepted by `socket.settimeout` (`wait_problem`, VLM loader and rule `wait_limits`) | example profiles unchanged (60 or sentinel) | override: `test_vlm_settings_..._override` (7.5) and `test_wait_limits[vlm.backends.<n>.timeout_s]` (largest accepted loads); refusal: `test_vlm_settings_a_request_timeout_the_platform_cannot_take_...` and the rule's refusal row | configurable |
| the 15 other bounded keys (5 sleep and lock waits, 3 process waits, 4 socket timeouts, 3 retry chains; list in `waits.WAIT_KEYS`; fix round 1 moved the 3 process keys to their own kind) | their existing paths | `wait_limits` rule at load: not negative or NaN; `<= TIMEOUT_MAX`; process keys also what `multiprocessing.connection.wait` takes on a ready pipe (POSIX `poll()` limit); socket keys also `INT_MAX` ms and a blocking `recv` after `settimeout`; chains `backoff_s * 2 ** (max - 1)` | example profiles unchanged (all sentinels or small) | per key in `tests/profile/test_wait_limits.py`: an override row, a refusal row (next float and 1e300), a row that runs the real primitive at the largest accepted value; process kind also at load with a labelled POSIX `poll()` double | configurable; `INT_MAX` ms (`POLL_MAX_S`) is protocol-bound |
| 7 time-valued keys that reach no wait (`wait_timeout_s` x2 kinds, `shard_timeout_s` x2, `orphan_min_age_s`, `decode_time_limit_s`, `worker_start_timeout_s`) | unchanged | unchanged (compared with a clock or a file age) | unchanged | listed with the reason in `WAIT_KEYS`; the completeness test fails when a new `*_s` key is not classified | configurable (no bound needed) |
| `admission.pause_s * (max_tries + 1)` settle check | `vlm.backends.<n>.admission.*` | `wait_problem(settle)` | unchanged | boundary rows `TIMEOUT_MAX / 5.5` (loads) and `/ 4.5` (refused) pin the `+ 1` | configurable |
| `READ_BACKSTOP_FACTOR = 2` | none | n/a | n/a | `test_the_table_is_consistent` pins the table's factor to it | safety-bound (unchanged) |
| `HEARTBEAT` divisors, `0.5 s` decode wait cut, `QUEUE_POLL_S` | none | n/a | n/a | not touched | safety-bound / protocol-bound (unchanged) |
| `concept_text_meta.json` name and keys | none (artifact name) | n/a | n/a | tests read the file back (GPU run: peak 123.5; CPU run: null with `compute: cpu`) | artifact-bound (file name), `peak_vram_mb` is a measurement |
| `run_text_task(compute=...)` | `concepts.run.compute` (reaches it through the worker's `args.compute`) | required argument, no default | unchanged | both compute values tested | configurable |

## Handoff

(Build handoff of `f15f58f`, superseded by the Fix round 1 handoff at the end of this file.)

- **Current status:** build finished, nothing committed; the worktree holds the changes listed by `git status` (new: `profile/waits.py`, `tests/profile/test_wait_limits.py`, N137, N138); all three required suites green on Windows.
- **What was already done:** items 1 to 6, the whole-profile class fix of item 2, notes, docs, contracts and the regenerated profile schema; a review is not done (a fresh agent must review it; the connection ownership in `transport.py` is the high-risk part).
- **What the next agent must do:** review (correctness of `_Deadline.hold` / `let_go` / `_hand_back`, `wait_limits` on the Linux CI jobs: Windows 3.11 and Ubuntu runs are the first Linux evidence, a profile that loads here might be refused there for the socket limit or the reverse); the PM commits, runs the CI window, and records the PM decisions pending user review (the wait bound as a profile load rule, the returned late answer, the meta file); T-012 (S7 stage) keeps the `LedgerError` handling.
- **What must not be repeated:** a bound checked on part of its inputs (check every consumer of a value, not the first one); a fix tested only on the symptom (the first `finally` fix passed review-by-reading and failed the test, because urllib3 had already released the connection); a timing-dependent race test (the timer double fires in `cancel()`); editing the profile schema file by hand (regenerate with `python -m curation.profile.export --write`).

## Fix round 1

**Step 0 (QA feedback of the two reviews of `f15f58f`; the PM decided the design points).**

| Finding | Root cause | Fix and proof | Files |
|---|---|---|---|
| Opus F1 P2 | one primitive's limit (`TIMEOUT_MAX`, thread locks) applied to waits that reach another: POSIX `Process.join` and a captured `subprocess` wait go `PollSelector.select` -> `math.ceil(timeout * 1e3)` -> `poll()` (a C int; `test_poll.py:182`: `INT_MAX + 1` raises `OverflowError`); Windows joins reach `WaitForSingleObject` (DWORD) | new check kind `process` for `query_timeout_s`, `gpu_pass.worker_stop_s`, `concepts.run.worker_stop_s`: asks `multiprocessing.connection.wait([ready_end], timeout)` on a `Pipe` that already holds a message; tests run the real primitive with the largest accepted value on every platform | `profile/waits.py`, `rules.py` (kind), `tests/profile/test_wait_limits.py`, `profile_helpers.py` |
| Opus lead (sockets on Linux) | the C source is not installed (Lib and headers only); but CPython's own `Lib/test/test_socket.py` `testLargeTimeout` (gh-126876, in 3.12.10) says a timeout above `INT_MAX` ms must be clamped "in the poll() code path" and that Windows `settimeout` raises `OverflowError`: so the socket blocking call on POSIX is also an int-ms `poll()`, clamped only from that fix on (3.12.x; 3.11, the project's minimum, is out of bugfix support and has no such fix: assumption). A probe on ready data cannot see a truncation | socket keys also get the poll limit `INT_MAX` ms as a protocol-bound constant (`POLL_MAX_S`), the platform probe stays; the probe now runs the blocking call (`recv` on a ready `socketpair`), not only `settimeout` | same files |
| Opus F2 P3 | `let_go` does not say whether the deadline fired before the hand-back; the check after `read()` treats a deadline that fired after urllib3's in-read release as a cut-off read | `released_clean` set under the lock in `let_go`; `post` raises only `expired and not released_clean`; deterministic test fires right after `_hand_back` | `vlm/transport.py`, `tests/vlm/test_vlm_transport.py` |
| Opus F3 P3 | test name and docstring say the opposite of the assertion | rename `..._returns_it_and_leaves_the_pooled_connection_untouched`, docstring, wording in this file and `docs/implementation-notes.md` | tests, docs |
| Opus F4 P3 | the TLS `_put_conn` override has no test | unit test over `_WatchedPool` and `_WatchedTlsPool` with a fake connection; mutant X2 rerun | tests |
| Gemini N1 P4 | `wait_problem` passes a negative value to the probe | guard before any probe (negative or NaN is a problem string) and catch only the probe's documented error; test | `waits.py`, tests |
| Gemini N2 P4 | helper comment says 1e12 s is beyond every platform | comment states why 1e12 suffices | `profile_helpers.py` |

**Class 2 sweep plan:** every statement about a late timer, a pooled connection and the wait bounds in `transport.py`, `S7-vlm.md`, `implementation-notes.md`, N137, N138, `contracts/*`, `waits.py` and this file, checked against the code after the fix (results in the table below once done). **Class 1 sweep:** table of every bounded key, its final primitive on Linux and on Windows, from the installed 3.12.10 `Lib` (below).

### Fix round 1: research evidence (added to the table above)

| Question | Source (file plus version) | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| R8 What does a POSIX process join or captured subprocess wait finally call? | CPython 3.12.10 `Lib/selectors.py:405-415` (`math.ceil(timeout * 1e3)` then `self._selector.poll(timeout)`), `Lib/subprocess.py:242-245, 2097, 2115`, `Lib/multiprocessing/connection.py:1117-1128`, `popen_fork.py:36-44`, `process.py:142-149` | raw | `Process.join(t)` and `subprocess.run(capture_output=True, timeout=t)` both end in `PollSelector.select` -> `poll()` with an int of milliseconds | source-verified |
| R9 What does `poll()` do above `INT_MAX` ms? | `Lib/test/test_poll.py:182-183` (`assertRaises(OverflowError, pollster.poll, INT_MAX + 1)`); the C code (`Modules/selectmodule.c`) is **not installed, not read** | raw (test) | `OverflowError`; the largest accepted second value is `INT_MAX / 1000`; the C error text is not quoted | source-verified (test), C unread |
| R10 Does a Windows process wait refuse a large value? | `popen_spawn_win32.py:103-112`, `subprocess.py:1583-1591`; probe (scratch, deleted) `multiprocessing.connection.wait` on a ready pipe at `TIMEOUT_MAX`, its next float, 4295000, 1e10, 1e12, 1e300 | raw, experiment | no error at any value on a ready object; the DWORD wrap of `WaitForSingleObject` above `TIMEOUT_MAX` s is **assumed** (`_winapi` C unread) and cannot be seen by a probe | experiment, assumption |
| R11 Does a Linux blocking socket call take any `settimeout`? | `Lib/test/test_socket.py:5067-5071` (gh-126876: a timeout above `INT_MAX` ms is "replaced with INT_MAX in the poll() code path"); `Modules/socketmodule.c` **not installed, not read** | raw (test) | in 3.12.10 a large value is clamped, so a ready-data probe cannot see the limit; before that fix an overflow was possible; whether 3.11 has the fix is not read (*assumption*: no). The Opus lead is therefore **not confirmed as a defect of 3.12.10, but is fixed the same way** (the constant `INT_MAX` ms for sockets), because 3.11 is the project's minimum | source-verified (test), assumption (3.11) |
| R12 Windows socket after `settimeout` and a blocking `recv` on a ready `socketpair` | probe (scratch, deleted), bisection | raw, experiment | accepted up to 2147483.647 s exactly (`fl(2147483.647)`), `OverflowError` for the next float | experiment |

### Class 1 sweep: every key the `wait_limits` rule bounds (19 of 26) and the primitive it finally reaches

Read in the installed CPython 3.12.10 `Lib` (line numbers in N137). Only `Lib` and headers are installed: the C code of `poll()`, `settimeout`, `WaitForSingleObject` and `time.sleep` was **not readable**; what it does comes from the CPython tests that pin it (`test_poll.py:182`, `test_socket.py:5068`) or is marked *assumption*. The check column is what the validator does after the fix.

| Key(s) | Primitive reached (the call) | Linux | Windows | Bound the validator applies |
|---|---|---|---|---|
| `runtime.vram_check.poll_s`, `storage.scratch.claim_poll_s`, `model_store.download.claim.poll_s` (3) | `time.sleep` | C, not readable; *assumption*: takes at least `TIMEOUT_MAX` | takes more than `TIMEOUT_MAX` (4299261 s ran; 1e10 raises), experiment | `TIMEOUT_MAX` (stricter than needed on Windows) |
| `storage.object.request_retries.backoff_s`, `storage.posix.replace_retries.backoff_s`, `model_store.download.retries.backoff_s` (3 chains) and the VLM `retries.backoff_s`, `retries.max_retry_after_s`, `admission.pause_s` (3 loader keys) | `time.sleep` of the longest doubled wait | as above | as above | `TIMEOUT_MAX` on `backoff_s * 2 ** (max - 1)` (`retry_wait_problem`), on the settle and the `Retry-After` floor in the VLM loader |
| `storage.scratch.claim_stale_s`, `model_store.download.claim.stale_s` (2) | `Event.wait(stale / 3 or 4)` (a lock wait) | `TIMEOUT_MAX` (documented) | `TIMEOUT_MAX` 4294967.0, `OverflowError` above (experiment) | `TIMEOUT_MAX` |
| `runtime.vram_check.query_timeout_s` (1) | `subprocess.run(capture_output=True, timeout=)` (`devices.py:66`) | `Popen._communicate` -> `PollSelector.select(timeout)` -> `math.ceil(t * 1e3)` -> `poll()` (C int ms; `OverflowError` above `INT_MAX`, `test_poll.py:182`) (`subprocess.py:242-245, 2097, 2115`, `selectors.py:412-415`) | `Thread.join(remaining)` x2 (`subprocess.py:1628, 1632`), then `_wait` -> `WaitForSingleObject(handle, int(t * 1000))` (`subprocess.py:1583-1591`) | `TIMEOUT_MAX` **and** the platform's process wait, asked with `multiprocessing.connection.wait` on a ready pipe (kind `process`) |
| `gpu_pass.worker_stop_s`, `concepts.run.worker_stop_s` (2) | `Process.join(<= key)` three times in teardown (`gpu_pass/run.py:293, 297, 300`) | `popen_fork.wait` -> `connection.wait([sentinel], t)` -> `PollSelector` (`popen_fork.py:36-44`, `connection.py:1117-1128`): the same `poll()` | `popen_spawn_win32.wait`: `msecs = max(0, int(t * 1000 + 0.5))`, `WaitForSingleObject(handle, msecs)` (`popen_spawn_win32.py:103-112`); DWORD, wraps silently above `TIMEOUT_MAX` s (*assumption*, `_winapi` not readable) | as `query_timeout_s` |
| `storage.object.timeouts.connect_s`, `.read_s`, `model_store.download.timeouts.connect_s`, `.read_s` (4) | `socket.settimeout(t)` then blocking calls | `poll()` int of ms; CPython clamps a larger value only since gh-126876 (`test_socket.py:5068-5071`, in 3.12.10; 3.11 *assumption*: not) | `OverflowError` above `INT_MAX` ms (experiment) | `INT_MAX` ms (`POLL_MAX_S`, protocol-bound) **and** a blocking `recv` on a ready `socketpair` after `settimeout` (kind `socket`) |
| `vlm.backends.<n>.timeout_s` (1) | `threading.Timer(t)` (a lock wait) and urllib3 `Timeout(connect=t, read=2 t)` -> `settimeout` | `TIMEOUT_MAX`; `2 t` as above | as above | `TIMEOUT_MAX` on `t`, the socket bound on `2 t` (factor `READ_BACKSTOP_FACTOR`) |

Counts: 19 bounded = 3 sleeps + 6 chains and loader keys (sleep) + 2 lock waits + 3 process waits + 5 socket timeouts. **Defect found by this sweep: 3** (the process keys were held to the thread-wait limit that does not apply to them on POSIX). The sockets' Linux limit was already covered by the constant, the process keys were the instances missed in the build. The 7 keys that reach no wait are unchanged (reasons in `WAIT_KEYS`).

### Class 2 sweep: statements about a late timer, a pooled connection and the wait bounds, against the code after the fix

| # | Site | Statement | Verdict |
|---|---|---|---|
| 1 | `transport.py` module docstring, paragraph "A timer owns its connection" | the answer of a request whose deadline fired in the gap stands | **wrong for one order** (a deadline that fired before the hand-back raises `read_timeout`, and the code raised it for both orders): rewritten with `released_clean` |
| 2 | `transport.py` `let_go` docstring | closes a connection whose socket the deadline shut | true; extended: records `released_clean` under the lock |
| 3 | `transport.py` `post` comment on the expiry check | "a cut-off read can look like the clean end of a body" | true; now says only a deadline before the hand-back counts |
| 4 | `transport.py` `fire`, `_register`, `_mark_connected`, `_shut` comments | write-then-read ordering, which timer sets which label | true, unchanged |
| 5 | `docs/stages/S7-vlm.md` "Request deadline" | refused at load unless `TIMEOUT_MAX` and the socket accepts `2 * timeout_s`; the answer never closes a pooled connection | **incomplete** (the `INT_MAX` ms bound on every platform) and **overstated** (always returns the answer): rewritten |
| 6 | `S7-vlm.md` "Retries" bullet | longest wait against `TIMEOUT_MAX`; `timeout_s` bounds the whole request | true (sleep keys), unchanged |
| 7 | `contracts/vlm-request.md` `timeout_s` row | `TIMEOUT_MAX` for the timer, `settimeout(2 t)` asked of the platform; never closes a pooled connection | **incomplete and overstated** as row 5: rewritten |
| 8 | `contracts/vlm-request.md` `max_retry_after_s` row | twice the value must not pass `TIMEOUT_MAX` | true (a sleep) |
| 9 | `contracts/README.md` "Waits are bounded at load" | `TIMEOUT_MAX` for a wait; process join named among the waits it bounds | **wrong for a process join on POSIX**: rewritten with the process kind, the socket constant and the negative rule |
| 10 | `docs/implementation-notes.md` first T-012c bullet | assumption that a process join is held to `TIMEOUT_MAX`; probe on `settimeout` only | **wrong** (the assumption was the defect): rewritten, counts re-split (5 sleep and lock, 3 process, 5 socket, 3 chains, 3 loader) |
| 11 | `implementation-notes.md` second T-012c bullet | answer returned when the deadline fires after the read | **overstated**, as row 1: rewritten |
| 12 | `implementation-notes.md` backoff and settle bullets | `TIMEOUT_MAX` is platform-dependent (4294967 s Windows, about 9.2e9 s Linux, unverified) | true, consistent with N137's assumption |
| 13 | N137 | process join and subprocess "no wait is known to take more"; validator asks `settimeout` on an unconnected socket | **wrong** (POSIX `poll()` limit) and **stale** (now a blocking `recv`, a constant): rewritten with the primitive table and the unreadable C code marked |
| 14 | N138 | the pool receives a closed connection when the deadline fired | true only for fired-before; rewritten (untouched when fired after) and `released_clean` |
| 15 | `docs/note/README.md` N137 title | lists the primitives | incomplete: "a process join" added |
| 16 | `waits.py` module docstring and `WAIT_KEYS` `goes_to` texts | where each value goes | **stale** for the process keys (named one primitive): rewritten, `goes_to` of the two teardown keys made exact (three joins) |
| 17 | `vlm/settings.py` `_check_request_timeout` docstring | three platform calls, a silently dying `Timer` | true, unchanged |
| 18 | `tests/vlm/test_vlm_transport.py` race test name and docstring | "never pools the connection" | **wrong** (urllib3 pools it; the timer must not touch it): renamed (F3) |
| 19 | `tests/profile/profile_helpers.py` comment on 1e12 | "beyond every platform" | **wrong** (1e12 only exceeds `TIMEOUT_MAX`, where the tests' `min()` clamps): corrected (N2) |
| 20 | this task file: Step 0 (B), question 2, completion report, audit rows | "close the response", "close its connection", `TIMEOUT_MAX` for a process join, "15 other keys" split | **wrong or stale** x4: corrected or marked superseded |

**Count: 20 sites checked; 15 changed** (9 wrong or overstated: rows 1, 9, 10, 11, 13, 14, 18, 19, 20; 4 incomplete or stale: 5, 7, 15, 16; 2 extended: 2, 3); **5 true and left alone** (4, 6, 8, 12, 17).

### Fix round 1: completion report

| Finding | Result | Test that proves it |
|---|---|---|
| Opus F1 P2 | **fixed**: kind `process` for the 3 keys (`query_timeout_s`, `gpu_pass.worker_stop_s`, `concepts.run.worker_stop_s`; the sweep found no other); the validator asks `multiprocessing.connection.wait` on a pipe holding one message; the exact error is `OverflowError` (source: `selectors.py:412-415` converts, `test_poll.py:182` pins the C error); same selector for `subprocess` on POSIX (`subprocess.py:242-245, 2097, 2115`) | `test_a_process_wait_above_what_poll_takes_is_refused_by_the_probe_...` and `test_a_process_key_above_what_poll_takes_is_refused_at_load_naming_the_key[x3]` (labelled POSIX `poll()` double, run on Windows: fail with a `TIMEOUT_MAX`-only bound, i.e. the Linux defect); on Linux the real-primitive rows `test_the_first_float_above_the_largest_accepted_process_wait_...`, the 16 per-key `..._refused_at_load` rows (next float of the bisected limit) and the 16 `test_the_largest_accepted_value_really_passes_the_primitive_of_its_key` rows fail with the old bound; Linux itself is `not_run` |
| Opus lead (sockets, Linux) | **partly confirmed, fixed the same way**: `socketmodule.c` is not installed (not read); CPython's own `test_socket.py:5068-5071` (gh-126876, present in 3.12.10) shows a Linux timeout above `INT_MAX` ms is clamped, so 3.12.10 is not defective, but a ready-data probe cannot see it and 3.11 (the project's minimum) is assumed not to have the fix; socket keys are held to `INT_MAX` ms on every platform (`POLL_MAX_S`, protocol-bound) and the probe now runs a blocking `recv` | `test_a_platform_that_clamps_a_socket_timeout_silently_is_still_held_to_the_poll_limit` (labelled clamping double), `test_the_first_float_above_the_largest_accepted_socket_timeout_is_refused_by_the_platform`, `test_the_factor_of_a_socket_key_is_applied_before_the_protocol_limit` |
| Opus F2 P3 | **fixed**: `_Deadline.released_clean` set under the lock in `let_go`; `post` raises `read_timeout` only when `expired and not released_clean` | `test_vlm_transport_the_deadline_firing_at_the_hand_back_decides_the_answer_without_a_clock[after the hand-back]` (answer returned, second request on the same connection, one handler thread) and `[before the hand-back]` (the kept fire-before-let-go behaviour: `read_timeout`, then a clean reconnect); no sleep, the deadline fires inside a wrapped `_hand_back`; the unit test asserts `released_clean` both ways. Mutants m1 and m2 (together the pre-fix behaviour) killed |
| Opus F3 P3 | **fixed**: renamed `..._returns_it_and_leaves_the_pooled_connection_untouched`, docstring corrected; wording aligned here, in `implementation-notes.md`, N138, `S7-vlm.md`, `vlm-request.md` | the renamed test (3 answers, 3 counted calls, one connection) |
| Opus F4 P3 | **fixed** | `test_vlm_transport_both_pool_classes_let_the_watch_go_when_they_take_a_connection_back[http, https]` (fake connection, no handshake); mutant X2 (TLS `_put_conn` override deleted) **killed** by the `https` case |
| Gemini N1 P4 | **fixed**: negative and NaN are refused first (`not seconds >= 0`), and the probes catch only `OverflowError` (documented) and `OSError` | `test_wait_problem_answers_a_negative_or_nan_wait_with_a_problem_and_never_an_exception` (4 values x 3 call shapes); mutant m3 killed |
| Gemini N2 P4 | **fixed**: `_bisect_largest` comment says why 1e12 s suffices (it exceeds `TIMEOUT_MAX`, where the tests' `min()` clamps) and `largest_socket_timeout_s` documents that it is not the true limit then | comment and docstring |

**Sweeps:** class 1 = 19 keys bounded (3 of them were defects: the process keys); class 2 = 20 sites, 15 changed, 5 left alone (tables above).

**Mutants (7, scratch copies with `-o pythonpath=` and a scratch `pyproject.toml`, scratch deleted; control: 98 passed):** m1 `let_go` `released_clean = not fired` -> `True` killed (`..._[before the hand-back]`); m2 `post` ignores `released_clean` killed (`..._[after the hand-back]`); m3 negative guard removed killed; m4 `rules.py` passes `process=False` killed (`..._process_key_above_what_poll_takes_...`); m5 `POLL_MAX_S + 0.001` first **survived** (on Windows the real probe refuses the next float, so the constant was unobserved), a clamping double test was added and m5 is now **killed**; m6 process probe swallows `OverflowError` killed; X2 killed.

**Checks (after the last edit; Windows 11, CPython 3.12.10, `CUDA_VISIBLE_DEVICES=-1`, each pytest through `test_slot.py`):** `tests/vlm` 430 passed 1 skipped (281 s); `tests/profile` 1285 passed 2 skipped (2675 s, the machine was loaded); `tests/gpu_pass` 404 passed 6 skipped (342 s; the skips are the `real_models` and `gpu_smoke` marks, `not_run`); `python -m curation.profile.export --dir contracts/schemas --check` clean (no schema change); `ruff check`, `ruff format --check`, `mypy` clean on the 6 changed Python files. **Order caveat:** `tests/vlm` ran before I made the last edit to `waits.py`, two `goes_to` description strings (no behaviour, only read by the table-shape test); `tests/profile` and `tests/gpu_pass` ran after it. `tests/vlm/test_vlm_transport.py` plus `tests/profile/test_wait_limits.py` also ran alone (94 and 74 passed) while the tests were written.

**`not_run`:** Linux and Python 3.11 (the POSIX `poll()` limit is emulated by a labelled double and the real Linux primitives are asked by the same code, but no Linux machine ran them: CI is the first evidence); the C code of `poll()`, `socketmodule.c`, `_winapi` and `time.sleep` was not readable; a repeat loop of the new F2 test (deterministic, no clock: not needed).

**Notes:** N137 and N138 rewritten (index title of N137 updated); N139 unused. **Scratch:** `.tmp/f1` (mutation copies, basetemps, probes) deleted; one background `tests/profile` run was stopped at the 10-minute background limit and rerun with a longer limit; no process of mine is left. **Not touched:** `tasks/STATUS.md`, PM-owned files, `.secrets/`, git (nothing committed).

### Fix round 1: Configuration audit (rows that changed since the build)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| the 3 process keys | their existing paths | not negative or NaN; `<= TIMEOUT_MAX`; `multiprocessing.connection.wait` on a ready pipe accepts it (kind `process`) | unchanged (sentinel or small) | override: `..._largest_wait_the_platform_can_take_loads_...[x3]` and `..._really_passes_the_primitive_...`; refusal: `..._a_wait_the_platform_cannot_take_is_refused_...[x3]`, the poll-double rows | configurable |
| the 4 socket keys and VLM `timeout_s` (factor 2) | their existing paths | as before, plus `value * factor <= INT_MAX` ms and a blocking `recv` after `settimeout` | unchanged | the same three kinds of rows; the clamping double | configurable; `INT_MAX_MS = 2**31 - 1` (`POLL_MAX_S`) **protocol-bound** (the int of milliseconds `poll()` and the Windows socket timeout take) |
| the 5 sleep and lock keys, 3 chains, 3 loader keys | unchanged | not negative or NaN added | unchanged | the primitive row (a real lock, event or sleeping thread at the largest value) | configurable |
| `_Deadline.released_clean` | none (internal state) | n/a | n/a | the two hand-back orders | n/a (no literal) |
| the test helper bounds `1.0` and `1e12` (`_bisect_largest`) | none | test-only | n/a | n/a | test-only |

### Fix round 1: handoff

- **Current status:** round 1 fixes done in the worktree, nothing committed; all three suites green on Windows.
- **What was already done:** F1 (process kind, socket probe and constant), F2 (`released_clean`), F3, F4, N1, N2; both class sweeps; N137, N138, docs, contracts and this file updated; 7 mutants (1 first survived, then killed); schema, ruff, format, mypy clean.
- **What the next agent must do:** review the delta once (focus: `waits.py` process and socket probes, `transport.py` `let_go`/`released_clean`); the PM commits and runs the CI window, where Ubuntu is the first real Linux evidence for the `poll()` limits (the Windows 3.11 job for the socket clamp); PM decisions pending user review: the `INT_MAX` ms socket constant (applied on every platform), the process kind probe, the late answer that stands.
- **What must not be repeated:** applying one primitive's limit to a wait that reaches another (name the primitive per key and test the real one); a probe on ready data as proof of a limit a library clamps silently; a test name or docstring that says the opposite of its assertion; a mutant that survives on one platform without a double for the other.

## AUTO PROGRESS 2026-11-12T06:33:44+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\image-curation-pipeline\.tmp\worktrees\t012c):
  - `## t012c`
  - `M src/curation/profile/rules.py`
  - `M src/curation/profile/waits.py`
  - `M tasks/active/T-012c-vlm-and-s3-follow-ups.md`
  - `M tests/profile/profile_helpers.py`
- last changed files: `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t012c\tests\profile\profile_helpers.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t012c\src\curation\profile\rules.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t012c\src\curation\profile\waits.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t012c\.tmp\f1\probe_p.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t012c\tasks\active\T-012c-vlm-and-s3-follow-ups.md`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t012c\tests\vlm\test_vlm_settings.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t012c\.tmp\T-012c\loop.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t012c\.tmp\T-012c\prefix.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t012c\.tmp\T-012c\mut.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\t012c\tests\vlm\test_vlm_ledger.py`
- last assistant text: Now the profile tests. Updating the helper and 'test_wait_limits.py'.
