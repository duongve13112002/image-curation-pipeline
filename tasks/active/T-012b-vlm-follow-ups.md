# T-012b: S7 VLM client follow-ups (CI window 16 failure, R2-1 to R2-4, backoff shape)

## Step 0

Author: Claude Code (Sonnet 5.5, effort high). Read: `tasks/active/T-012a-vlm-client.md` (skimmed for the design), `src/curation/vlm/{ledger,client,transport,settings}.py`, the three evidence files, `docs/note/N130`, urllib3 2.8.0 `connection.py` and `connectionpool.py`, CPython 3.12.10 `ssl.py`. Scratch: `.tmp/T-012b/` (a mirror of `src`, `tests`, `tools`, `contracts`, `configs`; probes live only there). No tracked file changed yet.

### Root cause of item 1 (reproduced; not a timeout, not a flaky test)

The CI log gives only `sum(sent) == 8` (the `and` stops at the first false term, so `d.count` and the ledger count are unknown). I could not make the test fail by repetition (40 runs idle and 40 runs under 20 busy processes: 80/80 passed), so I forced the interleavings instead. **Three independent defects reproduce deterministically; each gives 8 of 9 (or fewer) sends. The log cannot tell which one hit CI.**

| # | Defect | Forced interleaving (probe, scratch mirror) | Observed | Expected |
|---|---|---|---|---|
| R-A | **Liveness:** contenders in lockstep refuse each other on every try. `ledger.py` `_pause` waits `backoff_s * attempt * (1 + jitter * spread)`, which is 0 when `backoff_s` is 0 (the test profile, `vlm_helpers.py:65`) and `jitter` is a spread added to a base, never a source of one. The test rig also injects `sleep=rig.sleeps.append`, so even a configured pause is never slept. | 8 of 9 admitted; two ledgers, a store that makes both write before either lists and both delete before either re-lists (a rendezvous, 3 tries). Then the same at client level (two clients, 10 requests each) | ledger outcomes `LedgerError, LedgerError`, 8 of 9 objects; clients: **0 sends, 20 × `LedgerError`** | one of the two is admitted (the 9th call) |
| R-B | **False exhaustion trips the breaker:** `_admit` ends with `remaining >= budget` -> `BudgetExhausted`, but `remaining` counts a contender's *transient* object (written, not yet removed) exactly like an admitted one (same name, same prefix). `client._maybe_stop` then stops the backend for that client's life. | budget 9, 8 admitted, `retries.max` 0; B removes its object only after A has re-counted | A: `BudgetExhausted`, B: `LedgerError`, **8 of 9 objects left** | A must not call a budget spent while a unit is free |
| R-C | **N-4 withholds an attempt the ledger already counted, when the breaker was tripped by the budget itself** (`client.py:561`, added in fix round 2). The request that took the last unit is admitted; another request of the same client then gets `BudgetExhausted` and trips the breaker before the first one reaches the re-check, which raises `_Stopped`. | budget 1, 2 requests, `admit` of the first held until the second tripped the breaker | ledger 1, **double 0**, both outcomes `BudgetExhausted` | the admitted request is sent (spent 1, sent 1) |

Which rule makes the current expectation (`sent == 9`) right: R-001 recall first and the hard-budget rule of decision 88: a correct concurrent run spends the whole budget when there is enough work, and an admitted attempt is by construction inside the budget. So the code is wrong in all three; **the test expectation stays**. Test-side, the rig's recorded no-op sleep is part of R-A and is changed in this one test (it needs a real pause).

R-B and R-C change what happens *after* a refusal or a trip; none touches the write, list, `count <= budget` rule, so the proof in `ledger.py` (the last admitted write sees every admitted object; admitted objects are never removed) and the hard budget (never more than the budget counted or sent, across threads and processes) are unchanged. `src/curation/storage/**` is **not** the root cause and is not touched.

### Class sweep

**Contention outcome -> budget or breaker decision** (`ledger.py`, `client.py`):

| Place | Turns | Outcome |
|---|---|---|
| `ledger._admit` `count <= budget` | listing -> admit | correct (the proof) |
| `ledger._admit` retry loop, zero pause | lost race -> retry at once | **defect R-A** (no desynchronisation) |
| `ledger._admit` `not removed -> break` | a failed delete -> stop retrying | correct: the leftover is counted (no refunds, decision 121); noted, but the `remaining >= budget` that follows is exact here (the leftover is a real counted call) |
| `ledger._admit` `remaining >= budget` -> `BudgetExhausted` | retry exhausted -> budget spent | **defect R-B** (transient objects counted as spent) |
| `ledger._admit` `LedgerError("stayed contended")` | retry exhausted with room -> failure, no trip | correct class (no trip); it is how R-A shows |
| `client._guard` -> `_maybe_stop` (`BudgetExhausted`) | any raised `BudgetExhausted` -> breaker for life | consequence of R-B; correct once R-B is |
| `client._execute` `_raise_if_stopped` before the slot and before `admit` | breaker -> no admission | correct (nothing counted) |
| `client._execute` `_raise_if_stopped` after `admit` (`:561`) | breaker -> admitted attempt withheld | **defect R-C** for a budget trip; correct for 401/402/403/429 trips (the provider refuses us) |
| `client._execute` `_maybe_stop` in-slot (`:593`) | final 429/401 -> breaker | correct (not a ledger decision) |

**Transport phase flags** (`transport.py`; line numbers as in the worktree):

| Flag | Written | Read | Verdict |
|---|---|---|---|
| `expired` | `_Deadline.fire` `:78` (first statement) | `_register` `:99`, `post` `:192`, `:206` | correct; **no read between connect and request** (R2-1) |
| `connected` | `_register` `:98` (pooled socket open), `_mark_connected` `:106` | `_Deadline.error` `:74` | **`_register` sets it before it checks `expired`; `_mark_connected` never checks `expired`** (R2-1, R2-2) |
| `watch.conn` | `_register` `:96` | `fire` `:79` | for `http://` registered before `connect()`, for `https://` only at `request()` (after `_validate_conn` connected: urllib3 `connectionpool.py:1117-1125`) |

Sockets the timer cannot reach (source-verified, urllib3 2.8.0, Python 3.12.10): (1) the plain-HTTP socket inside `_new_conn()` (DNS and TCP connect), until `connect()` assigns `self.sock` (`connection.py:398`); (2) the TLS handshake: the raw socket is `self.sock` at `connection.py:827` but `ssl.SSLSocket._create` calls `sock.detach()` (`ssl.py:978`), so the timer would close a detached object, and the connection is not registered for `https://` until `request()`; the handshake is bounded only by urllib3's per-operation connect timeout; (3) none else (a read or `getresponse` runs on `conn.sock`, which `fire` reaches; the timer is cancelled and joined before `release_conn`). The reasoning that closes (1) and (2): `fire` writes `expired` and then reads `sock`; `connect()` writes `sock` and then (new) reads `expired`. Whichever ran second sees the other, so a deadline can no longer fall in the gap (a check-then-act between two threads made safe by write-then-read on both sides).

**Retry and backoff computations in `src/curation/vlm/**`:** `client._delay` (`client.py:814`, the provider retry: `max(backoff_s * retry_no, Retry-After)`, spread by `jitter`); `ledger._pause` (`ledger.py:262`, the admission retry: `backoff_s * attempt * (1 + jitter * spread)`); no third one (`_retry_wait` calls `_delay`; `_sleep_for` only sleeps). **The ledger's admission retry reads the same profile block `retries.*` as the provider retry; it has no block of its own.**

### Design per item

1. **R-C (client).** `_raise_if_stopped` gets a flag for the post-admission call: a breaker reason of class `BudgetExhausted` does not withhold an admitted attempt; `QuotaExhausted` and `ProviderRejected` (stop statuses) still do. Test (events, no clock): budget 1, 2 requests, the first `admit` held until the second tripped the breaker; assert sent 1, ledger 1, double 1, the other `BudgetExhausted`. **R-A and R-B (ledger):** see Q1 and Q2; summary: the admission retry gets its own validated values (tries and a pause with full jitter), and a refusal that ends the tries is *settled* before it may be called `BudgetExhausted`. Tests: the rendezvous probes become the regression tests (lockstep for the first try only, then the pause hook orders the contenders by event: exactly one admitted, ledger = budget; the false-exhaustion store: A's settle recount sees B's removal and A raises `LedgerError`, not `BudgetExhausted`); the pause is within `(0, pause_s * attempt]` (derandomized bounds, two keys differ); the two-clients test gets a real `sleep`.
2. **R2-1.** `_mark_connected` raises `TimeoutError` when `watch.expired` is set, before setting `connected` (so urllib3's own error path closes the socket, and the label is `connect`). Deterministic test: manual timer fired inside a wrapped `_new_conn` (the probe `test_probe_t.py`: today `read_timeout` at 1.0 s with 1 request seen by the server; expected `connect` at once, server count 0).
3. **R2-2.** Same check, in both `connect()` overrides and in `_register` (the expired check moves before `connected = True`, so a request that never sent a byte is `connect`); module docstring and the TLS comment rewritten to say what is true: the handshake cannot be interrupted by the timer (detached socket), is bounded per operation by urllib3's connect timeout, and a deadline that passed during it ends the request right after it as `connect`. Test without a TLS double: `_mark_connected` and `_register` called under a `_CURRENT.watch` whose `expired` is set (fake connection with an open `sock`): raises, `connected` stays False, `error().kind == "connect"`.
4. **R2-3.** Not verifiable here: no Linux, no network, no CPython C source or man page on this machine (the venv holds `Lib/` only). Per the brief's own condition I do **not** drop the base `close` on Linux; I record the risk in N130 with its class (fd-reuse race between the timer's `close` and a reader of another request on Linux, theoretical, not reproduced, Linux `not_run`) and the condition under which it would be removed. No platform branch in shared logic (AGENTS.md section 4).
5. **Backoff shape.** Required `vlm.backends.<n>.retries.backoff_shape`: `linear` (`backoff_s * n`) or `exponential` (`backoff_s * 2 ** (n - 1)`); profile model (`enum`), settings field on `BackendSettings`, one helper used by `client._delay`; both example profiles `linear`; schema regenerated. Load-time refusal that follows from the formula: with `exponential`, `backoff_s * 2 ** (retries.max - 1)` must be finite (an overflow would crash `time.sleep` at run time). Tests: override (`exponential` gives 0.5, 1.0, 2.0 for `backoff_s` 0.5), refusal (absent, `"quadratic"`, a non-string, the overflow case), the existing linear tests stay. The ledger is not touched by this key if Q1 is answered as recommended (it gets its own values).
6. **R2-4.** Comment at `tests/vlm/test_vlm_settings.py:56` corrected (the openai_generic dialect has a thinking fragment; `openai_compatible` with the `llama_server` dialect has none).

### Questions (ranked), with proposed answers

1. **Admission settings (needs your decision; adds profile keys).** Recommended: a required block `vlm.backends.<n>.admission: {max_tries, pause_s}` (`max_tries` integer >= 1, `pause_s` number > 0; `design_required` in the example profile, which the user sets), separate from the provider `retries.*`. The admission pause is `uniform(0, pause_s * try)` (full jitter, drawn from the random token of the refused object, as today), independent of `retries.jitter`. Reason: the same knobs conflate two things (a user who sets `retries.max: 0` or `backoff_s: 0` for a fast local server silently turns off the ledger's contention handling, which is exactly what the CI profile did). Narrow option, dropped: keep `retries.*`, make the ledger pause full-jitter, and leave `backoff_s: 0` / `max: 0` able to livelock (documented only). Ambitious option, also dropped: a key-ordered tie-break or a claims prefix for a progress guarantee; it changes the protocol the hard-budget proof rests on and needs its own review.
2. **Settle before `BudgetExhausted`.** After the last refused try, wait one more full-jitter pause (`pause_s * (max_tries + 1)` upper bound) and count again; `BudgetExhausted` only if that count is still `>= budget`, else `LedgerError` ("contended", no breaker). A trip stays for the client's life as decided. Residual risk (to be written in the note): a third contender's transient object at the settle count can still trip the breaker early; the budget is then in the hands of live contenders, so it is spent by them, but a client that has the only remaining work stops. Alternative if you prefer: no settle, and `BudgetExhausted` stops the backend only when two counts a pause apart agree (same cost, same residual).
3. **Item 5 and the ledger.** If you answer Q1 "narrow", the shape helper is shared by the ledger pause; otherwise the ledger ignores `backoff_shape`. Proposed: Q1 recommended, ledger ignores it.
4. **R2-3.** Proposed: N130 note only (above). If you want the platform branch (`shutdown` only where documented to wake a reader), I need a Linux run or a primary source this task may fetch.
5. **Order of work and test slots.** Proposed: R-C, R2-1/2, backoff shape, R-A/R-B last (they need Q1), then docs once; `tests/vlm` and `tests/profile` each once after the last edit.

### Files I will touch

`src/curation/vlm/{client,ledger,settings,transport}.py`; `src/curation/profile/model.py` (and `rules.py` only if the overflow refusal is a cross-field rule); `configs/curation.example.yaml` (and `configs/curation.dev.example.yaml` only if it overrides `retries`); regenerated `contracts/schemas/*` through `python -m curation.profile.export`; tests `tests/vlm/{test_vlm_client,test_vlm_ledger,test_vlm_transport,test_vlm_settings,ledger_child,vlm_helpers}.py`, `tests/profile/{profile_helpers,test_validation}.py`; docs once at the end: `docs/stages/S7-vlm.md`, `docs/implementation-notes.md`, `docs/note/N130-urllib3-request-behaviour.md` and `docs/note/README.md` if an index row changes. `contracts/vlm-request.md`: the wire does not change. Out of scope and untouched: `src/curation/storage/**`, `gpu_pass/**`, `decode/**`.

### Finish line

Each of the six items has a test that fails before the fix (probes already do for R-A, R-B, R-C, R2-1); the two-clients test passes with its expectation unchanged and with a real pause; hard-budget tests (threads and two processes) still pass; `tests/vlm` and `tests/profile` once each; `ruff check`, `ruff format --check`, `mypy`, `eol_check` clean; schema export `--check` exit 0; 5-8 mutants on the fixed lines with results here; scratch under `.tmp/T-012b/` removed (no `.secrets` link was created by anything of mine).

### Progress log

- Step 0: read evidence and code; probes for R-A, R-B, R-C, R2-1 reproduce in the scratch mirror (`.tmp/T-012b/mirror/tests/vlm/test_probe_*.py`); stress loop 80/80 passed, so the race is shown by forcing, not by repetition. Next: PM answers Q1 to Q4, then R-C first.
- Step 1 (R-C): `_raise_if_stopped(admitted=True)`; regression test fails on the old code (0 winners), passes now.
- Step 2 (R2-1, R2-2): `_mark_connected` and `_register` check `expired` first; two tests, both fail on the old code.
- Step 3 (shape and admission keys): model, settings, example profile, schema regenerated, override and refusal tests.
- Step 4 (R-A, R-B): own `admission` block, full-jitter pause, settle; probes became regression tests; two-clients test with real sleep passes 25/25 under load.
- Step 5: ruff, format, mypy, eol clean; 9 mutants, 9 killed; `tests/vlm` 405 passed, `tests/profile` 1132 passed; docs once.

## Brief as received

[NEW TASK: T-012b] Follow-ups of the S7 VLM client (T-012a, merged). Kind: code. R-IDs: R-006, R-008, R-030, R-031, R-040. Task file: this file. Approach note: none; the PM read `.tmp/T-012a/opus-retest2.md`, `.tmp/T-012a/ci16-failed.log`, `.tmp/T-012a/gemini-review.md` and they are the specification. Test sets: none from the seed; run `tests/vlm` and `tests/profile`, each once after the last edit, in separate pytest calls through `test_slot.py`. Root cause: item 1 not yet known (finding it is part of Step 0); items 2 and 3 share one class (a deadline that expires while no socket exists is never re-checked once the socket appears; check-then-act across the timer thread and the request thread); item 5 is a deployment choice left in source. Class sweep: item 1: every place the ledger or the client turns a contention outcome (lost race, removed object, retry exhausted) into a budget or breaker decision; items 2 and 3: every point in `transport.py` where a phase flag (`connected`, `expired`) is written or read and every socket the timer cannot reach; item 5: every retry or backoff computation in `src/curation/vlm/**`; list each instance and its outcome in the task file. Evidence (main checkout, read only): the three `.tmp/T-012a` files above.

Items:

1. **CI window 16 failure (P2, blocks CI):** `tests/vlm/test_vlm_client.py::test_vlm_client_two_clients_on_one_storage_share_one_budget_while_running_together` failed on GitHub Actions windows-latest, Python 3.12.10: two clients on one storage, budget 9, 10 requests each, `sum(o.sent) == 8` (expected 9); passed on the other three jobs and locally. PM hypotheses (unverified): (a) ledger admission gives up after `retries.max + 1` tries and reports a false budget exhaustion (which may trip the breaker); (b) an attempt is admitted and counted but not sent (decision 121), then the expectation would be wrong only if a send was legitimately withheld; (c) a thread join timeout. Find the real cause by reproduction (a deterministic test that forces the interleaving: events, barriers, a slowed storage call; not a loop until it fails). Fix the code if the code is wrong; fix the test only if the code is right and the expectation is wrong, and then say which rule makes it right. The hard budget (never more than the budget sent or counted, across threads and processes) must stay exact, and a correct concurrent run must spend the whole budget when there is enough work.
2. **R2-1 (P3):** a deadline that passes during a plain-HTTP connect is never enforced afterwards. Deterministic test: fire inside `_new_conn`, the request ends at once with kind `connect`.
3. **R2-2 (P4):** TLS-handshake label wording (or the same check as item 2, so a request that never sent a byte is `connect`); keep comment and docstring true.
4. **R2-3 (P4, theoretical):** closing the descriptor from the timer thread on Linux while another thread may `recv` on a reused fd number. Use the base close only where `shutdown` does not wake a reader, if verified in the sources; otherwise record the risk in N130 with its class. Linux is `not_run` here.
5. **Backoff shape (Gemini Finding 2, P3):** `delay = backoff_s * attempt` is a shape no user approved. PM decision pending user review: a required profile value `vlm.backends.<n>.retries.backoff_shape`, `linear` or `exponential` (`backoff_s * 2 ** (attempt - 1)`), both example profiles `linear`; validated, schema regenerated, override and refusal tests. If the ledger's admission retry uses its own backoff, give it the same treatment only if it is a separate profile block today.
6. **R2-4 (P4):** stale comment at `tests/vlm/test_vlm_settings.py:56`.

Rules: no GPU, no network beyond loopback, no provider call, never touch `.secrets/` (a fixture's dummy `.secrets` folder under a basetemp: unlink links one by one, never recurse); no Git writes; `src/curation/gpu_pass/**` and `src/curation/decode/**` out of scope; `src/curation/storage/**` only if item 1's root cause is there (say so in Step 0 first). Schema regenerated with `python -m curation.profile.export`; `ruff check`, `ruff format --check`, `mypy`, `eol_check` clean. Targeted mutants on the fixed lines (5-8), results here. Configuration audit rows for every new or changed key. Docs once, at the end. Scratch under `.tmp/T-012b/`, removed afterwards. Run limit 150 minutes. Reply under 20 lines in the ORCHESTRATION 8.4 format with the four labels; full record in this file. (The standard agent brief footer is appended to the original message and is not repeated here.)

## Task brief

- **Task name:** T-012b, follow-ups of T-012a (merged `a0417a4`; record `tasks/active/T-012a-vlm-client.md`).
- **Responsible role:** dev (Claude Code worker through `cli_worker.py`, profile `dev-large`).
- **Task difficulty and assigned model:** medium-high (concurrency in the budget ledger); Claude Sonnet 5.5.
- **Reasoning effort and reason:** `high`: a CI-only race in the shared budget ledger, a timer and socket window in the transport.
- **Preloaded skills:** `config-audit`, `handoff-report`.
- **Current status:** implemented and verified; see the Completion report and Handoff below.
- **What was already done:** T-012a built `src/curation/vlm/**`; review, two fix rounds and retest 2 PASS; `tests/vlm` green locally (375 passed, 1 skipped) and on 3 of 4 CI jobs in window 16.
- **Expected output:** every item of the PM brief (`## PM brief` below) fixed with a test that fails before the fix; the CI failure explained by a reproduced root cause, not by a longer timeout or a retry of the test.
- **Constraints and security cautions:** no GPU, no network beyond loopback, no provider call, never open, list, search or copy anything under `.secrets/`; no Git writes.
- **What must not be repeated:** the T-012a review rounds; findings N-1 to N-6 and P1-1, P2-1 are fixed and must stay fixed (their tests must still pass).
- **Ignored evidence paths:** `.tmp/T-012a/ci16-failed.log` (the CI log of the failure), `.tmp/T-012a/opus-retest2.md` (R2-1 to R2-4 with reproductions), `.tmp/T-012a/gemini-review.md` (its Finding 2: the backoff shape), all in the main checkout `D:/Project_github/image-curation-pipeline/`; read only.

### Research required before code

- urllib3 2.8.0 as installed in `.venv`: where an `http://` connection is opened (`HTTPConnectionPool._make_request`, `_validate_conn`, `HTTPConnection.connect`, `_new_conn`), and how an exception raised from `connect()` is turned into an error and the socket closed. Re-use N130 if it already answers; add rows to it otherwise.
- Python 3.11 and 3.12 `socket.close` and `shutdown` from another thread on Windows and Linux (R2-3): cite N130 or the CPython docs; what cannot be verified on this machine is labelled `not_run`.
- None external for the ledger race: project-owned code (`src/curation/vlm/ledger.py`, `client.py`, `src/curation/storage/**` as used).

### Configuration impact

- New: `vlm.backends.<n>.retries.backoff_shape` (`linear` or `exponential`), required, no default; both example profiles `linear` (behaviour unchanged). Schema regenerated with `python -m curation.profile.export`.
- Possibly changed by the ledger fix: the admission retry count or backoff (`vlm.ledger.*` or the backend `retries.*` it uses today); any value the fix needs is a validated profile value with override and refusal tests.

## PM brief

The message that started this task is the brief; it is copied here by the worker in its first edit (section `## Brief as received`).

## Completion report

- **Work completed:** all six items. (1) CI window 16: R-A livelock, R-B false exhaustion and R-C withheld admitted attempt fixed (client and ledger); (2) R2-1 and (3) R2-2 fixed by one check in `transport.py`; (4) R2-3 recorded in N130 as an assumption; (5) `retries.backoff_shape`; (6) stale comment. `src/curation/storage/**` was not the cause and is untouched.
- **Result and evidence** (every command through `test_slot.py`, project `.venv`, Python 3.12.10, Windows 11, CPU only, `CUDA_VISIBLE_DEVICES=-1`):

  | Check | Result |
  |---|---|
  | `pytest -n 2 tests/vlm` (once, after the last code edit) | **405 passed, 1 skipped** (the file-symlink test, privilege); 73 s |
  | `pytest -n 2 tests/profile` (once, separate call) | **1132 passed, 2 skipped**; 122 s |
  | `ruff check src tests/vlm tests/profile` | `All checks passed!` |
  | `ruff format --check src tests/vlm tests/profile` | `123 files already formatted` |
  | `mypy` (as configured, strict) | `Success: no issues found in 181 source files` |
  | `python -m curation.profile.export --dir contracts/schemas --check` | exit 0 (schema regenerated with `--write` first) |
  | `eol_check` on every changed file | clean |
  | the two-clients test, 25 runs under 12 busy processes | 25 passed, 0 failed |
  | both example profiles load with the new keys | `linear`, `4`, `0.05` for `main`, `cloud_claude`, `cloud_gemini` in `curation.example.yaml` and `curation.dev.example.yaml` (the dev profile inherits) |

  Tests that fail before the fix: the Step 0 probes (scratch mirror, old code) failed for R-A (0 sends, 20 × `LedgerError`, 8 of 9), R-B (`BudgetExhausted` with 8 of 9 objects), R-C (ledger 1, double 0) and R2-1 (`read_timeout` at 1.0 s, server saw the request). The regression tests, run against the old code, also fail: R-C (`0 == 1` winners), R2-1 (the request did not end within 20 s), R2-2 (`DID NOT RAISE`). The ledger tests need the new settings fields and cannot run on the old code; the mutants below show they kill the old behaviour.
- **Important changes and reasons:**
  - `client.py`: `_raise_if_stopped(..., admitted=True)` after admission ignores a `BudgetExhausted` reason (R-C); `_delay` uses `BackendSettings.retry_backoff`.
  - `ledger.py`: own `admission` values, full-jitter `_pause`, settle (pause and recount) before `BudgetExhausted` (R-A, R-B); module docstring rewritten, residual risk stated.
  - `transport.py`: `_mark_connected` raises `TimeoutError` when `expired` is set (before `connected`), `_register` checks `expired` before `connected`; docstrings say what the timer cannot reach.
  - `settings.py`, `profile/model.py`, `configs/curation.example.yaml`, schema: `retries.backoff_shape`, `admission.{max_tries, pause_s}`; load refusal for a longest wait above `threading.TIMEOUT_MAX`.
  - Tests: new regression tests for R-A (lockstep, forced by a rendezvous store), R-B (transient object), R-C (events), R2-1, R2-2, shape and admission (override and refusal), the load refusal; the two-clients test keeps its expectation, uses real `time.sleep` and `admission.pause_s` 0.02, and names the guard of each defect; the two-process test now asserts the sum is exactly 7 (children retry a contended refusal and stop at a spent budget).
  - Docs once: `docs/stages/S7-vlm.md` (retries, circuit breaker next to decision 121 with the R-C rule, budget with the settle and the residual risk, deadline), `docs/implementation-notes.md` (a T-012b section and two older lines pointed at it), `contracts/vlm-request.md` (two profile-key rows; the wire is unchanged), `docs/note/N130` (reachability rows and the R2-3 assumption with the condition for dropping the close), `docs/note/README.md` (class cell).
- **Problems, risks and remaining work:**
  - The CI log cannot tell which of R-A, R-B, R-C hit; all three are fixed. The guarantee that a concurrent run spends the whole budget is probabilistic (random pause), not absolute; the residual risk of a false trip by a *third* contender's transient object is documented (two contenders cannot hit it). No Linux run, so R2-3 and the `shutdown` path stay `not_run`.
  - Items 1 (admission block, settle) and 5 (shape) are PM decisions pending user review: the PM records them in `tasks/STATUS.md` (I did not edit PM-owned files).
  - Noticed, not done: `_maybe_stop` keeps the first stop reason (`setdefault`), so a provider refusal that follows a budget trip in the same client is not recorded as the reason (the backend is stopped either way); TLS has no loopback double, so the handshake path is covered by a unit test of `_mark_connected` and `_register`, not end to end (`not_run`); `docs/implementation-notes.md` is 61 KB (no budget entry in `doc_budgets.json`).
  - Cleanup: scratch under `.tmp/T-012b/` removed at the end (see Handoff); no `.secrets` link was created by anything of mine (the tests' fixture projects live under `.tmp/T-012b/bt*`, which I removed after checking for links, see below).

### Mutants (scratch copy `.tmp/T-012b/mut`, one replacement each; the named test files run with `-x`)

| # | Mutation | Result |
|---|---|---|
| M1 | `client.py` post-admission check withholds after a budget trip again | killed (`..._an_admitted_request_is_sent_when_the_budget_itself_tripped_...`) |
| M2 | the post-admission check never withholds (provider trips too) | killed (the N-4 test) |
| M3 | `_mark_connected` does not check the deadline | killed (`..._passes_inside_a_plain_http_connect_...`) |
| M4 | `_register` sets `connected` before checking the deadline | killed (`..._passed_before_the_connection_was_used_...`) |
| M5 | admission pause without the random spread | killed (`..._differs_for_the_same_request_id`) |
| M6 | no settle before `BudgetExhausted` (body replaced by `pass`) | killed (`..._full_ledger_is_budget_exhausted_...`; the R-B test also asserts `LedgerError`) |
| M7 | exponential off by one (`ldexp(.., n)`) | killed (settings shape test) |
| M8 | one admission try too many | killed (`..._the_pause_between_tries_...`) |
| M9 | longest wait not checked at load | killed (`..._refused_at_load[exponential...]`) |

9 run, 9 killed, 0 survived; no equivalent mutant claimed.

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
| Where is an `http://` connection opened, where is `sock` set | urllib3 2.8.0 `.venv`: `connectionpool.py` 343, 455-545 (`_validate_conn`, `_make_request`), 770-870 (`urlopen` error path closes the connection), `connection.py` 398 | raw | `http://` connects inside `conn.request()`; `self.sock` is set when `connect()` returns; an exception from `connect()` reaches `conn.close()` and, with `retries=False`, is re-raised as the original error | source-verified |
| `https://`: handshake and registration | `connectionpool.py` 1117-1125, `connection.py` 827-896; CPython 3.12.10 `Lib/ssl.py` 978 | raw | `_validate_conn` connects before `request()`; the raw socket is `self.sock` during the handshake but `SSLSocket._create` detaches it; so the timer reaches neither | source-verified |
| Do the three defects reproduce without a clock | `.tmp/T-012b/mirror/tests/vlm/test_probe_{det,a2,b,t}.py` (scratch, now removed; the regression tests carry the same interleavings) | n/a | R-A: 8 of 9, 20 × `LedgerError`; R-B: false `BudgetExhausted`; R-C: ledger 1, double 0; R2-1: `read_timeout` at 1.0 s | experiment |
| Plain repetition of the CI test | 40 runs idle, 40 under 20 busy processes | n/a | 80/80 passed: the race is not reachable by repetition here | experiment |
| Does `shutdown` wake a reader on Linux (R2-3) | none available (no Linux, no network, no CPython C source or man page in the venv) | n/a | not verified; the base `close` is kept; the risk and the condition for dropping it are in N130 | assumption (`not_run`) |
| `threading.TIMEOUT_MAX` as the sleep bound | CPython `threading` documentation (stdlib, not re-read online) | summary | used only as a conservative upper bound for a wait, never as a provider fact | assumption |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Shape of the provider retry wait | `vlm.backends.<n>.retries.backoff_shape` | profile model `enum("linear", "exponential")`; `settings._choice` refuses other text, null, a number, a sentinel; absent refused (`missing from the profile`); a longest wait above `threading.TIMEOUT_MAX` refused at load | `linear` in `curation.example.yaml` (three backends; the dev example inherits) | override: `test_vlm_settings_non_default_values_reach_the_settings`, `test_vlm_settings_the_backoff_shape_gives_...`, `test_vlm_client_the_exponential_backoff_shape_doubles_...`, `tests/profile` OVERRIDES; refusal: `REFUSALS` (5 rows), the missing-key test, `test_vlm_settings_a_wait_no_sleep_can_take_is_refused_at_load` (6 rows), `tests/profile` refusals (2 rows) | configurable; `BACKOFF_SHAPES` is protocol-bound (the shapes the code implements) |
| Admission tries per request under contention | `vlm.backends.<n>.admission.max_tries` | integer >= 1 (`_int`, bool refused), profile `integer(min=1)` | `4` (example value, not measured) | override: settings override test (7), ledger tests (`admission_max_tries` 1 to 4), `tests/profile` (7); refusal: `REFUSALS` 0, -1, 1.5, True, sentinel; missing-key rows; `tests/profile` 0 | configurable |
| Upper bound of the admission pause | `vlm.backends.<n>.admission.pause_s` | finite number > 0 (`_number` open low; NaN, inf, bool, text, sentinel refused), profile `number(min=0, min_open=True)` | `0.05` s (example value: about one ledger write, list and delete; not measured) | override: settings override test (0.125), ledger bound tests (0.5), the two-clients test (0.02); refusal: `REFUSALS` 0, -0.1, NaN, inf, True, "fast", sentinel; missing-key rows; `tests/profile` 0, -1, text | configurable |
| Tries of the ledger admission (was `retries.max + 1`) | now `admission.max_tries` | as above | as above | `test_vlm_ledger_lost_contention_...` (2 tries), `..._full_ledger_...` (3 tries) | the former hidden coupling to `retries.max` is gone (was `defect`) |
| Settle pause before `BudgetExhausted` | derived: `admission.pause_s * (max_tries + 1)` upper bound | n/a (no new key) | n/a | `test_vlm_ledger_full_ledger_...` (bound 0.5 × 4), R-B test (bound 0.5 × 2) | derived from `admission.*`, no literal |
| Post-admission breaker rule (budget trip does not withhold) | behaviour, not a value | n/a | n/a | R-C test and mutants M1, M2 | safety-bound (hard budget and decision 121) |
| Deadline check after connect | behaviour | n/a | `timeout_s` stays the profile value | R2-1 and R2-2 tests, mutants M3, M4 | protocol-bound (urllib3 phases) |
| `READ_BACKSTOP_FACTOR = 2` (unchanged) | – | – | – | – | safety-bound |
| `2` in the longest-wait check (jitter at most doubles a wait) | – | – | – | settings load-refusal test | protocol-bound (`retries.jitter` is at most 1) |

## Handoff

- **Current status:** T-012b done and verified as listed above; nothing committed (the PM commits); the PM must record the two decisions pending user review in `tasks/STATUS.md`.
- **What was already done:** items 1 to 6 with tests, mutants, docs, schema; Step 0 answers applied (separate `admission` block with example values, settle with residual risk written in the note and S7 doc, ledger ignores `backoff_shape`, N130 assumption row, R-C rule in S7 next to decision 121, two-clients test with real sleep and named guards).
- **What the next agent must do:** review once (fresh agent): focus on `ledger._admit` (settle), `client._raise_if_stopped(admitted=True)` and `transport._mark_connected`; a Linux run of `tests/vlm` (CI covers it) would close R2-3's condition; the PM decides whether `STATUS.md` needs the CI re-run after the push.
- **What must not be repeated:** looping the CI test until it fails (80/80 passed, it proves nothing); raising a timeout or retrying the test; reusing `retries.*` for the ledger pause; a `design_required` sentinel for a contention knob.

## Fix round 1

Author: Claude Code (Sonnet 5.5). Spec: `.tmp/T-012b/opus-review.md` (F1-F6) and `.tmp/T-012b/gemini-review.md` (G1-G3); PM answers are in the brief of this round. Scratch: `.tmp/T-012b-fix1/` (removed at the end).

### Step 0

**Root cause per finding**

| Finding | Root cause | Fix | Files |
|---|---|---|---|
| F1 | The lockstep store rendezvouses after the write and the delete but not after the first listing, so the second party can list, refuse and delete before the first has listed (class 1: a rendezvous that does not cover every step) | third rendezvous after the first listing (the listing is materialised first); test parametrised over "nobody late / A lists late / B lists late" (late = a real sleep before the listing, which only moves the order); the `Rendezvous` fail-safe stays | `tests/vlm/test_vlm_ledger.py` |
| F2 | `_maybe_stop` keeps the first reason (`setdefault`) and R-C made the reason decide whether an admitted attempt is sent, so a stored `BudgetExhausted` hides a later provider stop (class 2) | a provider stop replaces a stored `BudgetExhausted`, never the other way; test from the probe (budget 2, three slots, events) | `client.py`, `test_vlm_client.py` |
| F3, F5 | The settle wait is `uniform(0, ...)`, so it can be about 0 and a contender's removal can outlast it; the docs say two contenders cannot hit it (class 3: a bound claimed without checking the removal time); the upper-bound-only test lets mutant 1 survive | settle = fixed `pause_s * (max_tries + 1)` (the longest wait a contender can have spent between two tries, so a removal that began before the contender's last pause has ended by then); test pins it exactly; every "two contenders cannot" statement corrected; cost written | `ledger.py`, `test_vlm_ledger.py`, 2 docs |
| F4 | `_check_longest_wait` leaves out the `Retry-After` floor `retries.max_retry_after_s` (class 3) | `longest = max(backoff, max_retry_after_s) * 2`; refusal rows; docs say `TIMEOUT_MAX` is platform-dependent | `settings.py`, `test_vlm_settings.py`, docs |
| F6 | N130 states the R2-3 premise as documented behaviour; it is an assumption | reword | `docs/note/N130-*.md` |
| G1 | The two-process test asserts `sum == 7`; every contention failure uses up one of 8 attempts and the code gives no liveness guarantee across processes (class 1: a finite number of attempts) | assert what the code guarantees (sum <= budget, listing count >= sum, exits 0, no timeout); children get 40 attempts; the exact spend is not asserted because it is probabilistic (see the settle) | `test_vlm_ledger.py`, `ledger_child.py` |
| G2 | The two-clients test: `join(60)` result not checked, 10 requests per client can be eaten by `LedgerError`, exact `== 9` is not guaranteed | `assert not t.is_alive()`, 30 requests per client, guaranteed properties only | `test_vlm_client.py` |
| G3 | `elapsed < 10.0` | removed: the guaranteed properties (label `connect`, server count 0, the join in `finish` did not time out) stay | `test_vlm_transport.py` |

**Class sweep plan.** Class 1: grep `tests/vlm` for threads, processes, rendezvous, `join`, `sleep`, `monotonic`, timers; classify each. Class 2: grep `_stopped`, `_maybe_stop`, `_raise_if_stopped`, `_Stopped` in `src` and tests. Class 3: read every load-time bound in `settings.py`; grep docs, comments and tests for "two contenders", "cannot happen", `TIMEOUT_MAX`. Results at the end of this section.

**Files I will touch.** `src/curation/vlm/{client,ledger,settings}.py`; tests `tests/vlm/{test_vlm_ledger,test_vlm_client,test_vlm_transport,test_vlm_settings,ledger_child}.py`; docs once at the end: `docs/stages/S7-vlm.md`, `docs/implementation-notes.md`, `docs/note/N130-urllib3-request-behaviour.md`. No new profile key (the settle derives from `admission.*`); schema unchanged (checked with `--check`). Out of scope and untouched: `gpu_pass/**`, `decode/**`, `storage/**`.

**Finish line.** F1 test: 50 repeats in separate processes, 0 failures, forced late-lister cases pass; F2 test fails on the old `_maybe_stop`; settle pinned (mutant 1 killed); `tests/vlm` and `tests/profile` once each; ruff, format, mypy, eol, schema `--check`; about 5 mutants; scratch removed.

### Class sweep results

**Class 1: every test in `tests/vlm` that uses threads, processes, a rendezvous, `join`, a real sleep or `time.monotonic`** (G = guaranteed by the code or by events; L = likely only).

| Test (file) | Property asserted | Class | Outcome |
|---|---|---|---|
| `test_vlm_ledger_two_contenders_..._lockstep_...` (ledger) | R-A: exactly one of two admitted, ledger 9 | was **L** (no rendezvous after the first listing: F1) | fixed: third rendezvous, materialised listing, parametrised over no-late / A-late / B-late (real 0.2 s sleep, moves only the order), `assert not t.is_alive()` |
| `test_vlm_ledger_a_transient_object_of_a_contender_is_not_a_spent_budget` (ledger) | R-B: A and B end `LedgerError`, 8 objects | was **L**: same class, not in the review (A removed right after its own listing, so a late B listing could count 9 and be admitted) | fixed: A removes only after B's first listing is complete; settle pinned `== [1.0]`; `assert not t.is_alive()` |
| `test_vlm_ledger_two_processes_never_exceed_the_budget` (ledger, `ledger_child.py`) | was `sum == 7` | was **L** (G1) | fixed: asserts `sum <= 7`, listing count `>= sum`, exit 0, bounded wait, children killed by handle on failure; 40 requests per child; exact spend not asserted (probabilistic) |
| `test_vlm_ledger_threads_never_exceed_the_budget[True/False]` | `admitted <= 5`, count `== admitted`; `== 5` when serialised | **G** (the proof; the local lock serialises whole admissions, so no transient object exists) | unchanged |
| `test_vlm_ledger_two_clients_one_store_never_exceed_the_budget` | `admitted <= 6`, count `== admitted` | **G** (the proof) | unchanged |
| `test_vlm_client_two_clients_on_one_storage_..._while_running_together` (client) | was `sent == 9` | was **L** (G2) | fixed: 30 requests per client, `assert not t.is_alive()`, `sent <= 9`, `d.count == sent`, `spent >= sent`, every unsent request is `BudgetExhausted` or `LedgerError` |
| `test_vlm_client_an_interrupt_stops_what_is_still_queued_...` (client) | `d.count <= workers` after a `KeyboardInterrupt`; no worker thread left | was **L** (a 0.5 s `threading.Timer` released the workers; on a slow machine they could drain the queue before the interrupt reached the caller) **and vacuous**: the first request is the probe, which runs outside the pool, so the interrupt never met a queue | fixed: probe off so `r0` runs in the pool; a labelled pool double releases the workers only after `shutdown(cancel_futures=True)` cancelled the queue; the test asserts that path was taken |
| N-6 `SlotGate` test, N-4 test, R-C test, F2 test (client) | breaker and admission order | **G** (events; the waits are fail-safes of 20 to 30 s that a green run never reaches; the R-C test polls `_stopped` every 5 ms up to 30 s for an event) | unchanged / new |
| `test_vlm_client_requests_run_concurrently_up_to_the_backend_limit_and_no_more` (client) | `max_in_flight == 2` | **G** (a barrier of two, 30 s fail-safe) | unchanged |
| `test_vlm_client_a_request_timeout_is_retried_then_named` (client), `..._read_timeout_is_a_named_error_...`, `..._library_timeout_comes_first_...`, the two drip tests (transport) | label `read_timeout`, server saw the requests / `sent >= 1` | **L by design**: they test the real 1 s (or 0.5 s) deadline and need the loopback connect and the first byte to complete inside it | unchanged, out of this round's delta, no review finding; the comments already say why 1 s |
| three manual-fire transport tests, R2-2 tests | label by phase | **G** (events, `ManualDeadline`; `finish` asserts the join did not time out) | unchanged |
| R2-1 test (transport) | label `connect`, server saw nothing | had a wall-clock bound `< 10 s` (G3) | fixed: bound removed; the two remaining assertions fail without the check on any machine |
| `doubles.py` `stop_event.wait(...)`, `join(10)` in the double and the drip server, the fixture's thread-gone assertion | cleanup | **G** (a stop event, a 10 s join margin that is asserted) | unchanged |

**Class 2: every place a stop or breaker reason is stored, replaced or read.** Stored: `client._maybe_stop` only (one site), now first-wins except that a provider stop replaces a `BudgetExhausted` (F2, unit test with every pair). Read: `_raise_if_stopped` at four sites (`_guard`, loop head, slot entry: all `admitted=False`, they withhold for any reason; after admission: `admitted=True`, ignores only `BudgetExhausted`); the reason is returned as `_Stopped.error` in the outcome of every withheld request, so a later request now carries the provider reason, the more informative one. Not a stop reason: `probe_failed[role]` in `run` is assigned once per role and only withholds that role's other requests; `_plans` is a plan, not a breaker. No other store.

**Class 3: every load-time bound in `settings.py` and every statement about the ledger's residual risk.**

| Instance | Outcome |
|---|---|
| `_check_longest_wait`: backoff only | fixed (F4): includes `max_retry_after_s`, boundary rows in terms of `TIMEOUT_MAX`, message names the platform |
| the settle wait `pause_s * (max_tries + 1)` was unchecked (a huge `pause_s` or `max_tries` loads and then fails with `OverflowError` at the first contended admission) | fixed here (code of this task): `_check_settle_wait`, refusal test rows, docs |
| `timeout_s` (feeds `threading.Timer` and urllib3 timeouts, no upper bound) | **not fixed, `Noticed, not done`** (touches the transport's backstop factor; one line each in the report) |
| every other field: per-field minimum (`_int` >= 1, `_number` > 0 or >= 0, finite) | correct (each is a bound on that one input, none is a function of several) |
| statements "two contenders cannot hit it": `ledger.py` module docstring (named a third contender only), `docs/implementation-notes.md`, `docs/stages/S7-vlm.md`, the comment in the two-process test | all corrected: any number of contenders, cost written (the review's 160 natural trials, on the previous random-draw settle, not repeated) |
| `threading.TIMEOUT_MAX` differs by platform | in the `settings.py` docstring, S7 doc, implementation notes, `contracts/vlm-request.md`; Windows value read here (4294967 s), the Linux value is the review's figure (assumption) |

### What happens to a request that ends as `LedgerError` (Gemini F2 question)

`CallLedger._admit` raises it when the tries are spent with room left, or when the settle recount is below the budget. In `VlmClient.run`, `_guard` turns any `VlmError` into that request's `Outcome(error=LedgerError, attempts_sent=0)`; it is **not retried in the same run** (the admission tries are the only retry) and does **not** trip the breaker (only `BudgetExhausted`, `QuotaExhausted`, a refused key do). Nothing was sent and nothing counted. No stage in this repository calls `VlmClient.run` yet (grep of `src`: only `vlm/` itself), so what a production run does with it is not decided anywhere: if the S7 stage records an error outcome as "done, no verdict" the verification is lost, which R-001 forbids (a lost verification is worse than a kept doubt); if it leaves the request for a resume (R-031), nothing is lost. See `Noticed, not done` for the proposed fix; not built in this round.

### Completion report (fix round 1)

**Work completed.** Opus F1 to F6 and Gemini G1 to G3, plus two instances found by the class sweep (the R-B test's own missing gate; the interrupt test's timer and vacuous probe path) and the unchecked settle wait.

| Finding | Change |
|---|---|
| F1 | `_LockstepStore` gets the rendezvous after the first listing (listing materialised first) and a `late_s` delay; the test is parametrised no-late / A-late / B-late; `assert not t.is_alive()` |
| F2 | `client._maybe_stop`: a provider stop replaces a stored `BudgetExhausted`, never the reverse; integration test from the probe (budget 2, three slots) and a unit test over every pair |
| F3, F5 | `ledger._settle`: fixed `pause_s * (max_tries + 1)`, no random draw; pinned exactly in two tests; every "two contenders cannot" statement corrected; cost written in S7 doc and implementation notes |
| F4 | `_check_longest_wait` includes `max_retry_after_s`; 5 refusal/boundary rows; docs say `TIMEOUT_MAX` differs by platform |
| F6 | N130: the R2-3 premise (and the Linux `shutdown` sentence in the timer row) is an assumption |
| G1 | two-process test asserts only guaranteed properties; 40 requests per child; children killed by handle on failure |
| G2 | two-clients test: 30 requests per client, `assert not t.is_alive()`, guaranteed properties only |
| G3 | wall-clock bound removed from the R2-1 test |

**Checks** (project `.venv`, Python 3.12.10, Windows 11, CPU only, `CUDA_VISIBLE_DEVICES=-1`, every pytest through `test_slot.py`):

| Check | Result |
|---|---|
| F1 loop: the three lockstep variants, 50 separate pytest processes | **50 of 50 passed (150 test runs), 0 failures** (`f1.log`) |
| forced late-lister cases (A late, B late: 0.2 s before the first listing) | pass in each of those runs; with the new rendezvous removed from the rig (mutant M7) the `A_lists_late` case fails at once |
| clean repeat loop: the two-process, two-clients-one-store, threads, R-B and lockstep tests (8 tests per run), 20 separate pytest processes, own basetemp | **20 of 20 passed, 0 failures** (`g1b.log`) |
| clean repeat loop: client two-clients, F2, interrupt and breaker unit tests (4 tests per run), 20 separate processes, own basetemp | **20 of 20 passed, 0 failures** (`g2b.log`) |
| `pytest -n 2 tests/vlm` (once, after the last edit) | **419 passed, 1 skipped** (the file-symlink test, privilege); 78 s |
| `pytest -n 2 tests/profile` (once, separate call, after the last edit) | **1132 passed, 2 skipped**; 128 s |
| `ruff check src tests/vlm tests/profile` | `All checks passed!` |
| `ruff format --check src tests/vlm tests/profile` | `123 files already formatted` |
| `mypy` (as configured) | `Success: no issues found in 181 source files` |
| `python -m curation.profile.export --dir contracts/schemas --check` | exit 0 (no key added or changed) |
| `eol_check` on every changed file | clean (a Python `read_text`/`write_text` rewrite had made one file CRLF; fixed with `--fix` and the later edits used `write_bytes`) |

An earlier pair of repeat loops that shared one pytest `--basetemp` failed many runs (one process wiped the other's directory); that was my harness, the runs are discarded and replaced by the clean loops above.

**Mutants** (scratch copy `.tmp/T-012b-fix1/mut`, one replacement each, `-x`; 8 run, 8 killed, 0 survived; M7 mutates the test rig, not the code):

| # | Mutation | Result |
|---|---|---|
| M1 | settle `(max_tries + 1)` -> `1` (the reviewer's mutant 1, which survived) | killed (`..._full_ledger_...`: the settle is pinned) |
| M2 | `_maybe_stop` back to `setdefault` | killed (F2 integration test) |
| M3 | `_maybe_stop` last reason wins | killed (breaker unit test) |
| M4 | longest wait without the `Retry-After` floor | killed (`..._retry_after_floor_...[4294967.0-False]`) |
| M5 | floor not doubled by the jitter | killed (same test) |
| M6 | settle does not wait (`return None`) | killed (`..._full_ledger_...`) |
| M7 | lockstep rig without the rendezvous after the first listing | killed (`[A_lists_late]`; the no-late variant still passes, which is why the late variants exist) |
| M8 | settle wait unchecked at load | killed (`..._settle_wait_..._refused_at_load[1e+300-4-False]`) |

**Configuration audit rows (changed in this round; no new key).**

| Operational value | Path | Validation | Example | Override and refusal tests | Class |
|---|---|---|---|---|---|
| settle wait | derived `admission.pause_s * (admission.max_tries + 1)`, now FIXED | refused at load when above `threading.TIMEOUT_MAX` (new `_check_settle_wait`) | `0.05 * 5` s | override: ledger tests with `admission_pause_s` 0.5 and 3 tries pin `== 2.0`; refusal: 5 rows in `..._a_settle_wait_no_sleep_can_take_is_refused_at_load` | configurable (derived, no literal) |
| longest retry wait | `retries.backoff_s`, `.max`, `.backoff_shape`, `.max_retry_after_s` | now includes the `Retry-After` floor | unchanged | override: `max_retry_after_s` 1e6 loads; refusal: 4 rows in `..._retry_after_floor_...`, the 6 older rows | `2` (jitter at most doubles) stays protocol-bound; `threading.TIMEOUT_MAX` is platform-bound (documented) |
| breaker reason rule | behaviour | first wins, a provider stop replaces `BudgetExhausted` | n/a | F2 tests and M2, M3 | safety-bound (hard budget, decision 121) |

No other literal was added; the test-only values (`0.2` s late delay, 20/30 s fail-safes, 40 and 30 request counts) are `test-only`.

**Noticed, not done** (one line each):
- `LedgerError` outcomes are lost to the run: `VlmClient.run` returns them as `attempts_sent` 0 and never retries them; no stage calls `run` yet. **Proposed fix:** a bounded second pass inside `run` for requests whose only failure is `LedgerError` (fresh admission tries, after the contenders have drained), and, in the future S7 stage, record such a request as `unverified` for the resume (R-031, R-001: a kept doubt, never a lost verification); needs a PM decision on the pass count (a profile value).
- `vlm.backends.<n>.timeout_s` has no upper bound at load (it feeds `threading.Timer` and the urllib3 timeouts, so a huge value fails at run time the same way F4 described); proposed fix: check `timeout_s * READ_BACKSTOP_FACTOR` against `TIMEOUT_MAX` in `settings.py` (needs the transport constant moved or passed in).
- Real-timer tests (the 1 s and 0.5 s deadline tests, the drip tests) are likely, not guaranteed, by design (they test the real timer); a loopback connect that takes over a second on a starved runner would change their label. No manual-timer variant exists for the drip case.
- `docs/implementation-notes.md` is about 61 KB with no entry in `doc_budgets.json` (unchanged from the previous round).
- Pre-existing (Opus, not in the delta): the transport timer can fire between the `expired` check and `timer.cancel()`, releasing a complete response's connection with a closed descriptor to the pool; the next request on it fails as `connection`.
- Not re-measured: the review's 160 natural trials were taken on the random-draw settle; the fixed wait was not re-run.

**Cleanup.** Scratch `.tmp/T-012b-fix1/` removed: the 10 links that the tests' fixtures had created under the basetemps (dummy `.secrets` and `linked` fixtures, none a real `.secrets`) were unlinked one by one by a script that never recursed through a link, then the tree was deleted. No process of mine is left running (every loop wrote its `DONE` line). `.tmp/T-012b-review/` is the reviewer's, untouched.

### Handoff (fix round 1)

- **Current status:** all findings F1 to F6 and G1 to G3 fixed and verified as listed; nothing committed (the PM commits); the PM records in `tasks/STATUS.md` that the settle wait is now fixed (the earlier decision pending user review stands, its text changed) and the two `Noticed, not done` proposals for a decision.
- **What was already done:** the three R-A/R-B/R-C code fixes, R2-1/R2-2, `backoff_shape`, `admission` block (round 0); this round: deterministic lockstep and R-B tests, the breaker rule, the fixed settle, the `Retry-After` floor and settle-wait load refusals, the guaranteed-only two-process and two-clients tests, the interrupt test made real, docs once.
- **What the next agent must do:** review the delta once (`git diff`): focus on `ledger._settle`, `client._maybe_stop`, `settings._check_longest_wait` / `_check_settle_wait` and the rewritten tests; the PM decides on the `LedgerError` second pass and on the `timeout_s` bound; a Linux run of `tests/vlm` (CI) remains the only check of the Linux values quoted for `TIMEOUT_MAX`.
- **What must not be repeated:** asserting an exact spend across contenders (it is probabilistic: assert the guaranteed properties and cover liveness by forced interleavings); a rendezvous that leaves a step of the claimed interleaving free; a first-wins breaker that lets a weaker reason hide a stronger one; two repeat loops sharing one pytest `--basetemp`; writing a file with Python `read_text`/`write_text` on Windows (CRLF).
