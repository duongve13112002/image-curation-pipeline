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
| (B) | Check-then-act in `Transport.post` (`transport.py:207-213` checks `watch.expired`, then `:228` cancels the timer, `:234` returns the connection with `release_conn()`). A timer that fires in that gap closes the socket of a connection that is already read to the end; urllib3 then pools it with a closed descriptor and the next `_get_conn` fails in `is_connection_dropped` (`poll` on fd -1). Reproduced with a timer double whose `cancel()` fires the deadline first: request 1 returns 200, request 2 on the same pooled connection raises `TransportError connection: ValueError: file descriptor cannot be a negative integer (-1)`, request 3 succeeds (the failed connection was dropped). After `timer.join()` (`:229`) `expired` is final, so the fix is one decision there: close the response (urllib3 `close()` also closes the connection, `response.py:1309-1319`) when `expired` is set, so a fired connection never reaches `_put_conn`. | probe `probe_b.py` (R1-R3) |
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
2. **(B) A fully read answer whose deadline fired in the gap:** proposal: return the answer (the call is already counted and paid, R-001) and close its connection; the narrow alternative (raise `read_timeout`) throws away a finished call.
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
- **Result and evidence:** (B) `test_vlm_transport_a_deadline_after_the_answer_was_read_returns_it_and_never_pools_the_connection` fails on HEAD's transport 50 of 50 and passes after the fix 50 of 50 (one process, `pytest.main` in a loop; the unit test `..._only_while_the_request_holds_it` also 50 of 50); (A) `test_vlm_settings_a_request_timeout_the_platform_cannot_take_is_refused_at_load` and `tests/profile/test_wait_limits.py` (one override and one refusal test per checked key, 16 + 16 rows); (D) mutant mc killed by `..._a_settle_wait_no_sleep_can_take_is_refused_at_load[...-4-False]`; (C) `test_vlm_ledger_pinned_residual_risk_...`; (E) `test_the_text_stage_records_its_peak_vram_...` and `..._a_null_peak_on_a_cpu_run...`. Suites, each once after the last edit except one added test file run alone afterwards (`test_vlm_settings.py`, the jitter row, 97 passed): `tests/vlm` 425 passed 1 skipped (77.8 s), `tests/concepts` 128 passed (57.8 s), `tests/profile` 1250 passed 2 skipped (151 s). `ruff check` clean, `ruff format --check` clean, mypy clean on the changed packages and test files, `python -m curation.profile.export --check` clean (schema regenerated for the new rule).
- **Important changes and reasons:** `profile/waits.py` (new) and rule `wait_limits` (a class fix, PM answer 2); `vlm/transport.py` ownership of the connection (N138); `vlm/settings.py` uses the shared validator; `concepts` writes `concept_text_meta.json` and `run_text_task` takes a required `compute`; docs and contracts updated; N137, N138.
- **Problems, risks and remaining work:** Linux and Python 3.11 `not_run` (the limits are asked of the platform, so the code is platform-neutral, but no Linux figure was read). A profile may now load on one platform and be refused on the other (documented). `time.sleep` and a process join are held to `TIMEOUT_MAX`, stricter than Windows needs (N137). The S7 stage's handling of a contended admission (`LedgerError`) is still T-012 (out of scope). While deleting scratch I ran `Remove-Item -Recurse` over `.tmp/T-012c`, which held five pytest `current` links pointing inside the same tree: nothing outside it was touched (`git status` unchanged), but the rule says never recurse through links.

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
| the 15 other bounded keys (8 waits, 4 socket timeouts, 3 retry chains; list in `waits.WAIT_KEYS`) | their existing paths | `wait_limits` rule at load: `<= TIMEOUT_MAX`; socket keys also the platform's `settimeout`; chains `backoff_s * 2 ** (max - 1)` | example profiles unchanged (all sentinels or small) | one override row and one refusal row per key in `tests/profile/test_wait_limits.py` | configurable |
| 7 time-valued keys that reach no wait (`wait_timeout_s` x2 kinds, `shard_timeout_s` x2, `orphan_min_age_s`, `decode_time_limit_s`, `worker_start_timeout_s`) | unchanged | unchanged (compared with a clock or a file age) | unchanged | listed with the reason in `WAIT_KEYS`; the completeness test fails when a new `*_s` key is not classified | configurable (no bound needed) |
| `admission.pause_s * (max_tries + 1)` settle check | `vlm.backends.<n>.admission.*` | `wait_problem(settle)` | unchanged | boundary rows `TIMEOUT_MAX / 5.5` (loads) and `/ 4.5` (refused) pin the `+ 1` | configurable |
| `READ_BACKSTOP_FACTOR = 2` | none | n/a | n/a | `test_the_table_is_consistent` pins the table's factor to it | safety-bound (unchanged) |
| `HEARTBEAT` divisors, `0.5 s` decode wait cut, `QUEUE_POLL_S` | none | n/a | n/a | not touched | safety-bound / protocol-bound (unchanged) |
| `concept_text_meta.json` name and keys | none (artifact name) | n/a | n/a | tests read the file back (GPU run: peak 123.5; CPU run: null with `compute: cpu`) | artifact-bound (file name), `peak_vram_mb` is a measurement |
| `run_text_task(compute=...)` | `concepts.run.compute` (reaches it through the worker's `args.compute`) | required argument, no default | unchanged | both compute values tested | configurable |

## Handoff

- **Current status:** build finished, nothing committed; the worktree holds the changes listed by `git status` (new: `profile/waits.py`, `tests/profile/test_wait_limits.py`, N137, N138); all three required suites green on Windows.
- **What was already done:** items 1 to 6, the whole-profile class fix of item 2, notes, docs, contracts and the regenerated profile schema; a review is not done (a fresh agent must review it; the connection ownership in `transport.py` is the high-risk part).
- **What the next agent must do:** review (correctness of `_Deadline.hold` / `let_go` / `_hand_back`, `wait_limits` on the Linux CI jobs: Windows 3.11 and Ubuntu runs are the first Linux evidence, a profile that loads here might be refused there for the socket limit or the reverse); the PM commits, runs the CI window, and records the PM decisions pending user review (the wait bound as a profile load rule, the returned late answer, the meta file); T-012 (S7 stage) keeps the `LedgerError` handling.
- **What must not be repeated:** a bound checked on part of its inputs (check every consumer of a value, not the first one); a fix tested only on the symptom (the first `finally` fix passed review-by-reading and failed the test, because urllib3 had already released the connection); a timing-dependent race test (the timer double fires in `cancel()`); editing the profile schema file by hand (regenerate with `python -m curation.profile.export --write`).
