# T-TESTFIX: platform-numeric pin in the VLMHELD test and the VLM transport flake

Kind: code (test-only). R-IDs: R-031, R-008. Decisions 75, 77, 297. Brief: `.tmp/pm-briefs/testfix.md` in the main checkout.

## Task brief

- **Task name:** T-TESTFIX. **Role:** dev (test-only). **Model:** Sonnet 5.5 (set by the host; effort not set by me).
- **Current status:** Step 0 written; waiting for PM approval. No file other than this one changed.
- **What was already done:** read `tests/fit/test_fit_vlmheld.py` 377-484, `tests/vlm/{conftest,doubles,test_vlm_transport}.py`, `src/curation/fit/vlm.py` calibration path, `tests/fit/report_pin.py`; audited all 64-hex pins and `hexdigest()` users under `tests/`.
- **Expected output:** goals 1-3 of the brief; done check: ruff clean, quoted counts, stress runs before/after, `## Handoff`.
- **Constraints:** no source change (stop and report if a fix needs one), no commit, no CI dispatch, `-n` at most 2, scratch under `.tmp/testfix/`.
- **What must not be repeated:** do not re-pin on this platform's current output; do not add retries or timeout bumps.
- **Ignored evidence paths:** None (no review brief).

### Research required before code

None external. Primary sources are the repository files above; the CI log of run 44204313452 is read only through `gh` (not yet read: see Q1).

### Configuration impact

None. Test-only change: no model, provider, path, device, concurrency, inference, timeout or lifecycle setting of the product is read or changed. Test literals stay `test-only`.

## Step 0

### 1. Defect 1: platform-numeric pin (cause: source-verified class, number not yet reproduced)

- `vlm.calibration` comes from `choose_method` (Platt fit with L2, `max_iter`, `tolerance`; isotonic; K-fold Brier) and `brier_difference` (seeded bootstrap), `src/curation/fit/vlm.py:190-205`. These are iterative float computations (optimizer, BLAS, numpy RNG), so the last bits, or a convergence step, differ across OS and library builds. The pin is a SHA-256 of the exact JSON text, so one differing bit changes it. The five band results do not read the calibration numbers, which matches the CI log (only `vlm.calibration` differs).
- Calibration does not read the held bounds (T-VLMHELD adds them to the band keys), so its bytes are not what this test must prove.
- Unknown: whether the report digest (line 468) also moves on CI. The RCA says "likely"; I will check by computing the report text with and without the calibration result.

**Chosen fix.** Keep the base-commit byte pins for the five band results (they are platform-stable: they matched on all CI legs). Drop `vlm.calibration` from the base pin, with a comment saying why. Replace it with two platform-independent checks computed in the same run: (a) the calibration result of each held variant is byte-equal to the unheld run's (`held=None`) on the same platform, so a held value cannot change it; (b) a coarse structural check of the calibration result (name, status, method, keys) from the base. The report digest is recomputed on the base sources (`git show d7f93c5:src/curation/fit/{cal_settings,vlm,run}.py` into `.tmp/testfix/base/`, the scenario code run against them) over the report **without** the calibration section if calibration numbers are printed in it; the method is written in the test comment. If the report turns out not to contain calibration numbers, its pin stays untouched.

**Rejected alternative:** rounding the calibration JSON to 7 digits (the `report_pin.py` approach). It still straddles a rounding boundary on some platform and cannot absorb an optimizer that stops one iteration earlier, so it can only move the flake. It also pins numbers this test does not need.

### 2. Audit list (pins of computed floats under `tests/`)

| File:line | What is pinned | Platform risk | Action |
|---|---|---|---|
| `tests/fit/test_fit_vlmheld.py:382-416` | SHA-256 of `to_json(full=True)` per result and of the report | `vlm.calibration` varies (confirmed on CI); five band results stable | fix as above |
| `tests/fit/test_noise_concept_pairs.py:75-80` | SHA-256 of JSON of per-row scores (z, margin, cosine) | numpy float math in principle; not seen failing on CI | to read the code path at Step 1; fix with the same method if it uses BLAS or an optimizer, else keep and record |
| `tests/router/test_s6_refann.py:46-51` (`MAIN_PIN`) | feature, routing and state bytes | same as above | outside `tests/fit` and `tests/vlm`: list under `Noticed, not done` |
| `tests/fit/test_fit_cv_evidence.py:117-120`, `tests/fit/test_noise_other_pins.py:39-40` | `report_hash` of Parquet files, floats rounded to 7 digits | already tolerant (rounding boundary risk only) | keep |
| `tests/dedup/test_crop_off_path_pins.py:22-24` | table and stage hashes of the dedup path | integer or hash data, not numeric floats (to confirm) | outside scope: list |
| `tests/profile/test_t_qwen8b_profile.py:31-39` | hub file SHA-256 and size | artifact identity, not computed | keep |
| `tests/vlm/*` `body_sha256`, `hexdigest()` | digests of test-made files and bodies | computed from test-owned text, not floats | keep |

### 3. Defect 2: transport flake (cause NOT confirmed yet)

Facts: the two errors are in the last two tests of the file, both with fixtures `transport` then `double`; they are errors, not failures; the file alone passes 24/24; T-022d recorded the same kind of single error (`...error_statuses_are_returned_not_raised`, "a transport fixture error under -n 2") in a wide run. I have not seen the error text and the group-suite log is not in the repository.

Hypotheses from the fixtures, ranked:
1. **Teardown assertion reads process-global state.** `make_double` (`tests/vlm/conftest.py:57`) fails the teardown of any test if any thread named `vlm-test-double` is alive, and `Double.stop()` (`tests/vlm/doubles.py:119-123`) ends with `thread.join(timeout=10)` without checking the result. A double that is slow to stop in one test (or one from `tests/concepts/conftest.py:81`, which uses the same name in the same worker) turns the next teardown into an error. This fits "adjacent tests, teardown error, file alone clean".
2. **Setup bind or connect under load.** `ThreadingHTTPServer((LOOPBACK, 0), ...)` runs `socket.getfqdn` in `server_bind`, and a busy machine can exhaust ephemeral ports. This fits a setup error under a wide run.
3. `Transport.close()` in the `transport` fixture teardown raising on a pooled connection that the double closed first (fixture order: double is torn down first).

**Plan:** reproduce before fixing, to get the exact error text (`--tb=long -rE`). Run `tests/vlm/test_vlm_transport.py` plus a neighbour file under `-n 2` in a loop with a loopback connection churner as extra load, at least 20 runs, record how many error. Then pick the fix by evidence: for H1, make `stop()` return only when the thread is gone and make the fixture assert on **its own** doubles (the thread objects it made), not on a global name scan; for H2/H3 the fix follows what the log shows. If 20 runs do not reproduce it, I stop and report that the cause stays unconfirmed, with the hypotheses and the fix for H1 as a proposal rather than claim it fixed.

CI: `gh run list` and logs, read only, for the transport tests (Q1).

**Stress method:** a script in `.tmp/testfix/stress.py` that starts the churner (PID recorded, stopped by PID), runs the file N times through `test_slot.py` with `-n 2`, counts errors, prints one line per run. Same script before and after the fix, same N (at least 20).

### Questions (ranked)

1. May I read CI logs with `gh run view --log` for run 44204313452 and the earlier runs to see whether the transport tests ever errored there? (Proposed: yes, read only.)
2. If I cannot reproduce the flake in 20 stress runs, accept the H1 hardening as a proposed fix marked "not reproduced" rather than keep hunting? (Proposed: yes.)
3. For `tests/fit/test_noise_concept_pairs.py`, which is inside `tests/fit/`: fix now if its path uses BLAS/optimizer, else leave it. (Proposed: as stated in the audit table.)

### Plan and finish line

1. Read CI logs (read only); compute base-source digests of the three scenarios into `.tmp/testfix/`; check whether the report moves with calibration.
2. Edit the VLMHELD test (comment with the method). Run `tests/fit/test_fit_vlmheld.py`; 3 mutants on a scratch copy (a changed band result, a changed held-variant calibration, a changed report line) must fail.
3. Fix the other `tests/fit/` pin if the audit says so.
4. Reproduce the flake, fix, stress run after; mutant: reintroduce the global thread scan (or the unchecked join) and show the stress run fails.
5. `ruff check`, `ruff format --check` on changed files; the two test files plus any changed in the audit; fill `Handoff`.

## Steps

1. CI (read only, `gh run view --log`, runs 44204313452, 44173868572, 44151183234, 44112460991, 43947612635, 43937749461): no pytest error or failure of a `test_vlm_transport` test in any; the only "1 error" lines are mypy (43937749461). Every `tests/vlm` leg of 44204313452 passed 875. So CI has not shown the flake. The three `tests/fit` failures of 44204313452 are the VLMHELD test only.
2. Defect 1 built. Base pins made by `.tmp/testfix/make_base.py` (scratch copy of `src/curation`, 3 files replaced by `git show d7f93c5:...`) and `.tmp/testfix/pins.py`: on base the old pins reproduce (report and all six results), so the method is sound. The report prints calibration numbers (180 floats, about 100 appear in the text), so the report pin was recomputed without the calibration result (3 new digests). `vlm.calibration` removed from the byte pins; replaced by status/keys check and same-platform equality to the unheld run. `tests/fit/test_fit_vlmheld.py`: 53 passed (`-n 2`).
3. `tests/fit/test_noise_concept_pairs.py:75-80`: read the path (`router_pairs` -> `router/run.py::_feature_row`): plain Python `rank / n` and pass-through of literal inputs, no numpy, BLAS or optimizer, so IEEE-deterministic on every platform. Kept as is.
4. Stress "before" (20 runs of `tests/vlm/test_vlm_transport.py`, `-n 2`, with 2 loopback churners and 2 CPU burners) started in the background: `.tmp/testfix/stress_before.txt`.

5. Defect 1 mutants (scratch copies, `.tmp/testfix/mutants_vlmheld.py`), all KILLED for the intended reason: M1 a band pin changed; M2 report pin changed; M3 report includes the calibration result; M4 a held variant shifts the calibration (`brier_difference`); M5 the success scenario runs the no-cut branch.
6. Defect 2: stress "before" (`tests/vlm/test_vlm_transport.py`, `-n 2`, 2 loopback churners + 2 CPU burners, per-run 300 s limit): 20 runs, 0 bad. NOT REPRODUCED (an earlier attempt died at its time limit after 7 clean runs, probably waiting for a test slot; the loop got a per-run limit and was redone). Landed the approved H1 hardening, marked "not reproduced": `Doubles.stop()` raises if its own thread outlives the wait; the `make_double` teardown stops every own double and asserts on those only (the global name scan is gone). New `tests/vlm/test_vlm_double_lifecycle.py` (4 tests). Mutants (`mutants_double.py`) KILLED: D1 old global scan restored (foreign same-name thread breaks the teardown); D2 `stop()` silent on a surviving thread; D3 teardown stops no double. Stress "after" (transport file + the new file): 20 runs, 0 bad.
7. Tests: `tests/fit/test_fit_vlmheld.py` + `tests/vlm/test_vlm_double_lifecycle.py` + `tests/vlm/test_vlm_transport.py`: 81 passed. Importers of the changed `doubles.py`: `tests/vlm` + `tests/concepts/test_s3t_review.py` + `test_s3t_stage.py`: 945 passed, 1 skipped in 476.9 s (before the last comment-only and rename edits). `ruff check`: All checks passed! `ruff format --check`: 4 files already formatted.

## Handoff

- **Current status:** done and checked; nothing committed. Changed: `tests/fit/test_fit_vlmheld.py`, `tests/vlm/conftest.py`, `tests/vlm/doubles.py`; new `tests/vlm/test_vlm_double_lifecycle.py`; this file. No source change. Scratch reports kept in `.tmp/testfix/` (`pins_base.txt`, `stress_before.txt`, `stress_after.txt`, scripts).
- **What was already done:** defect 1 fixed (five band results and the report stay byte-pinned to base `d7f93c5`; `vlm.calibration` out of the byte pins, checked by status/keys and same-platform equality to the unheld run; report pins recomputed without the calibration result because the report prints about 100 of its numbers). Defect 2: cause NOT confirmed, not reproduced in 20 + 20 stress runs; CI has not shown it in the 6 runs read; H1 hardening landed as approved.
- **What the next agent must do:** the PM reviews the diff and commits. The flake can only be confirmed by seeing its error text in a future group-suite run; if it recurs after this change, read that text (it now names the double that did not stop). CI check of the VLMHELD fix needs a CI run (not dispatched by me): `not_run` on ubuntu and windows 3.12; verified only on the dev machine (Windows, 3.11).
- **What must not be repeated:** do not re-pin `vlm.calibration` bytes from one platform's output; do not add retries or timeout bumps to the transport tests; do not claim the flake fixed.

## Noticed, not done

- `tests/concepts/conftest.py:81` has the same global `vlm-test-double` thread scan as the old `tests/vlm/conftest.py` (same defect class; outside `tests/fit`/`tests/vlm`).

- `tests/router/test_s6_refann.py:46-51` and `tests/dedup/test_crop_off_path_pins.py:22-24`: pins outside `tests/fit` and `tests/vlm`; platform risk not yet judged.

## Fix round 1

### Step 0

- RCA known and approved: F1 teardown wait not bounded end to end (blocking `server.shutdown()`), F2 numeric held values never reach the calibration equality, F3 the structural check accepts an empty fitted calibration.
- Plan: bound and parallelise the stop in `doubles.py`/`conftest.py`; add numeric-held calibration equality and a base-schema assertion in `test_fit_vlmheld.py`; reproductions before and after on scratch copies.
- Finish line: three reproductions fail before and pass after, 2 own mutants killed, ruff clean, suites green. Test-only, no source change.

### Steps

1. **F1 confirmed and fixed.** CPython `socketserver.BaseServer.shutdown` waits on an `Event` with no timeout. `tests/vlm/doubles.py`: `Double.begin_stop()` signals and runs `server.shutdown()` on a daemon helper thread; `finish_stop(deadline)` bounds both the loop wait and the thread join by ONE monotonic deadline, always closes the listening socket, and raises naming the double's URL; `stop(timeout)` = both; new `stop_all(doubles, budget)` signals every loop before the first wait, shares one budget, cleans every double after a failure and returns one message per leaked double; `POLL_S = 0.05` (test-only, was the 0.5 s default) so a healthy stop fits a small budget. `tests/vlm/conftest.py` `make_double` teardown calls `stop_all(made, doubles.STOP_WAIT_S)`. New tests in `test_vlm_double_lifecycle.py`: a real stalled loop (via `service_actions`) with two doubles stays inside the budget, names only the stalled one, and the other is stopped; two stalled doubles are both named.
2. **F2 fixed.** `test_a_numeric_held_band_cut_never_moves_the_calibration_result`: 3 scenarios x 4 numeric held cuts (own and candidate, present and absent); the whole calibration JSON digest equals the unheld run of the same scenario.
3. **F3 fixed.** `assert_base_calibration_schema` (used by the byte-equality test and the new test, on reference and held runs): status FITTED, `values` = the artifact name, the one artifact `vlm_fitted.json`, schema `vlm_calibration.v1`, identity fields, one entry per request kind (`candidate`, `keyword`, `own`) each with a method and equal-length non-empty `x`/`y`, the three tables `reliability_vlm_test`, `vlm_calibration_keys`, `vlm_kind_balance` non-empty, `counts.keys` equal to the key table. Structure read from the current code (the review's base replay showed the same three entries and tables); no float is pinned.
4. **Bug class audit.** `seen_after_teardown` already asserts a non-empty list; `test_nothing_held_leaves_the_absent_result_notes_as_they_were:190` is negative-only but byte-pinned by the digests (left, not a defect); `not got.target and not got.notes` (unconfirmed branch) is what the base writes and is byte-pinned. No further change.

### Evidence (before and after)

| Finding | Before the fix | After the fix |
| --- | --- | --- |
| F1 | `.tmp/testfix/fr1/f1_probe.py old` (HEAD `doubles.py` and the fixture's loop): teardown with a 0.5 s budget still blocked after 2.0 s, second double alive, elapsed 2.03 s, no error named | `f1_probe.py new`: not blocked after 2.0 s, elapsed 0.5 s, second double stopped, one message naming the stalled URL; all threads ended |
| F2 | M1 (calibration changes only for a numeric held own-present cut) SURVIVED on the old test (4 passed) | KILLED, 3 failed (digest differs) |
| F3 | M2 (empty FITTED calibration) SURVIVED on the old test (4 passed) | KILLED, 15 failed (`{} == {'vlm.stage.calibration_artifact': ...}`) |
| M3 sentinel (reviewer) | KILLED 3 of 3 | KILLED 3 of 3 |
| own M4 (calibration loses `vlm_kind_balance`) | SURVIVED | KILLED, 15 failed |
| own M5 (changes only for a numeric held candidate-absent cut) | SURVIVED | KILLED, 3 failed |

Unmutated sanity: old 4 passed, new 16 passed. Scripts: `.tmp/testfix/fr1/mutants_fr1.py` (scratch copies in `mut`, removed) and `f1_probe.py`.

### Checks

- `tests/fit/test_fit_vlmheld.py`, `tests/vlm/test_vlm_double_lifecycle.py`, `tests/vlm/test_vlm_transport.py` (`-n 2`): 95 passed in 10.77 s (before the formatter).
- Final, after the formatter: `tests/vlm` + `tests/concepts/test_s3t_review.py` + `tests/concepts/test_s3t_stage.py` + `tests/fit/test_fit_vlmheld.py` (`-n 2`, through `test_slot.py`): **1013 passed, 1 skipped in 385.27 s**.
- `ruff check` on the four files: `All checks passed!`; `ruff format --check`: `4 files already formatted`.
- Not applicable (no source or config change): configs sweep, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, digest-pin suites. `not_run`: Ubuntu and remote CI, the transport flake stress loop (still unconfirmed), live models.

### Configuration audit

No runtime setting is affected. Literals in the changed path: `STOP_WAIT_S`, `POLL_S`, scenario inputs, `NUMERIC_HELD` values = `test-only`; the schema name `vlm_calibration.v1`, the artifact name and the table names = `artifact-bound` to the code that writes them. No `defect`.

### Handoff

- **Current status:** F1 to F3 fixed and checked; nothing committed. Changed: `tests/fit/test_fit_vlmheld.py`, `tests/vlm/doubles.py`, `tests/vlm/conftest.py`, `tests/vlm/test_vlm_double_lifecycle.py`, this file. No source change. Scratch kept: `.tmp/testfix/fr1/{mutants_fr1.py,f1_probe.py,suite.txt}`; `.tmp/testfix/fr1/bt2` was not removed (a test created a `models` directory inside it that `purge_tmp.py` protects), left for the PM.
- **What was already done:** all of the above, with before and after reproductions.
- **What the next agent must do:** review the delta only (the three test files and the new test groups); CI on both platforms is still `not_run`.
- **What must not be repeated:** do not call `server.shutdown()` on the teardown's own thread; do not pin calibration floats; do not check held independence only with sentinels.

### Noticed, not done

- `tests/concepts/conftest.py:80` still calls `d.stop()` per double in turn (out of scope); it works with the new `stop(timeout)` default but keeps a per-double 10 s budget.

## Fix round 2

### Step 0

- RCA known and approved (F4 unbounded `server.shutdown()` helper thread, F5 two owners of the listening-socket close); confirmed in installed CPython 3.12.10 `socketserver` (`handle_request` registers the socket with its selector on the calling thread; `shutdown()` waits on an `Event` without timeout; `ThreadingMixIn.server_close` joins nothing for daemon handlers).
- Plan: the double's own loop `while not stop_event.is_set(): server.handle_request()` with `server.timeout = POLL_S`, the serving thread owns `server_close()` in its `finally`; teardown only sets the event and joins against the shared deadline, closing the socket itself only for a never-started double.
- Finish line: both reviewer reproductions are tests that fail on the old `doubles.py` and pass on the new; 3 to 5 mutants; ruff clean; suites green. Test-only.

### Steps

1. `tests/vlm/doubles.py`: `Double._serve` (the loop above), `server.timeout = POLL_S`, `_started` flag, `begin_stop()` = `stop_event.set()` (no helper thread, no `_stopper`), `finish_stop(deadline)` joins the serving thread and raises naming the double if it lives; it closes the socket itself only when `_started` is false. `stop_all` and `stop` unchanged.
2. `tests/vlm/test_vlm_double_lifecycle.py`: the two F1 tests now stall the loop through the instance attribute `handle_request` (was `service_actions`, which the new loop does not call). New tests: F4 `..._leaves_no_helper_thread_behind_and_ends_cleanly_after_release`, F5 `..._released_after_the_teardown_ends_quietly` (gates `Thread.run` of the thread named `vlm-test-double`, so it holds on the old and the new code), `..._a_double_that_never_started_is_closed_by_its_stop`.
3. Bug-class audit of `doubles.py` and `conftest.py`: the threads are the serving thread (now the sole closer), the per-request handler threads (daemon, started by `ThreadingMixIn`; they wait on `stop_event`, which teardown sets first, so `hang` and `delay_s` end at once; they are not joined: they act only on the double's own `received` under its lock and on their own connection) and the `make_double` fixture (one call, `stop_all`). `conftest.py` starts no thread itself; the session `moto_endpoint` fixture lives in `tests/storage/storage_fixtures.py` (out of scope). No further defect.
4. F4 test flake found and fixed in the round: with a 0.05 s budget the healthy peer, still inside its 0.05 s poll, was also named (2 leaks). The test now stops the healthy peer first, then runs `stop_all([stalled, other], 0.05)`. The F1 tests (0.5 s and 0.3 s budgets) are unchanged in budget.

### Evidence (before and after)

| Finding | Old `doubles.py` (HEAD copy in `.tmp/fr2/old`, stall hook `service_actions`) | New |
| --- | --- | --- |
| F4 | FAILED: `AssertionError: ['vlm-test-double', 'vlm-test-double-stop']` (helper thread alive after the teardown) | passed |
| F5 | FAILED: `[ValueError('Invalid file descriptor: -1')]` raised by the late serving thread | passed |
| never started | FAILED (`RuntimeError ... did not stop`: the old `begin_stop` runs a `shutdown()` that never returns) | passed |

Note: the "before" run used the F4 test as first written (it still had the healthy-peer race of step 4; it failed on the helper thread assertion, line 152, after the leak check passed).

Mutants on a scratch copy (`.tmp/fr2/mutants_fr2.py`: `test_vlm_double_lifecycle.py` plus a two-fixture mini conftest copied from the real one): M0 unmutated: 9 passed. M1 serving thread no longer closes: KILLED. M2 never-started double not closed: KILLED. M3 a live thread is not reported: KILLED. M5 no poll timeout: KILLED (error after the 10 s wait). M6 teardown closes the socket AND the loop has no stop check before its first pass (the F5 shape): KILLED. **M4 teardown closes the socket itself, alone: SURVIVED**, an equivalent mutant: the stop check before the first pass already makes the early close harmless (the late thread never reaches the selector); the single-owner rule and the check are two defences and M6 removes both.

### Checks

- `ruff check` on `tests/vlm/doubles.py`, `tests/vlm/test_vlm_double_lifecycle.py`, `tests/vlm/conftest.py`, `tests/fit/test_fit_vlmheld.py`: `All checks passed!`; `ruff format --check`: `4 files already formatted` (final bytes).
- Suite (`tests/vlm`, `tests/concepts/test_s3t_review.py`, `tests/concepts/test_s3t_stage.py`, `tests/fit/test_fit_vlmheld.py`, `-n 2`, `test_slot.py`): **1016 passed, 1 skipped in 404.64 s**. It ran before the last edit (the F4 test's `other.stop()` line and a comment move in `doubles.py`). On the final bytes I re-ran `test_vlm_double_lifecycle.py`, `test_vlm_client.py` and `test_s3t_review.py` three times: **148 passed** each (93.2, 87.5, 88.5 s). The full set was not re-run on the final bytes (`not_run`).
- Not applicable (no source or config change): configs sweep, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, digest-pin suites. `not_run`: Ubuntu and remote CI, live models.

### Configuration audit

No runtime setting affected. `STOP_WAIT_S`, `POLL_S`, the 0.05/0.3/0.5 s budgets and the 30 s gate and stall ceilings = `test-only`; `LOOPBACK` = `safety-bound` (the double never binds elsewhere). No `defect`.

### Handoff

- **Current status:** F4 and F5 fixed with before and after reproductions; nothing committed. Changed: `tests/vlm/doubles.py`, `tests/vlm/test_vlm_double_lifecycle.py`, this file (`tests/vlm/conftest.py` unchanged: it still calls `stop_all`). No source change. Scratch left: `.tmp/fr2/{mutants_fr2.py,src_show.py,suite.txt}` (small) and `.tmp/fr2/bt` (the scratch tree was 65.4 MB logical in total, 0.065 GB; `purge_tmp.py` refuses `bt` because a test creates a `models` directory inside it; for the PM to remove). Other scratch removed.
- **What was already done:** F1 to F3 (round 1) kept; F4 and F5 fixed; the stop path has no helper thread and the serving thread alone closes the socket.
- **What the next agent must do:** delta re-review of `doubles.py` and the lifecycle test file only; CI on both platforms is still `not_run`.
- **What must not be repeated:** do not close the listening socket from the teardown thread while the serving thread is alive; do not use `serve_forever` plus `shutdown()` for a bounded stop; do not use a budget below the poll interval with a healthy peer that is not yet stopped.

### Noticed, not done

- `tests/concepts/conftest.py:80` (already listed in round 1).

## Fix round 3

### Step 0

- RCA known and approved: F6 (an idle `handle_request` poll cannot be woken, so a healthy double's exit time depends on `POLL_S`), F7 (`_started = True` recorded before `Thread.start()` succeeds). Test-only, no source or config change.
- Plan: `begin_stop` sets the event and opens one loopback connection to the double's own address (ignoring `OSError`); an inner `Server.verify_request` drops it (no handler thread; checked in installed CPython 3.12.10 `_handle_request_noblock`: a refused request is only `shutdown_request`ed). `start()` marks started after `Thread.start()`; a failed launch closes the socket and re-raises.
- Finish line: two reproductions as tests that fail before and pass after; 3-5 mutants; ruff clean; suite on the final bytes.

### Steps

1. `tests/vlm/doubles.py`: `import socket`; `WAKE_TIMEOUT_S`; inner `Server(ThreadingHTTPServer).verify_request`; `start()` (a second call raises `already started` without touching the running socket; `_started` set after the launch; `except BaseException: server_close(); raise`); `begin_stop()` wakes the loop only on the first call and only when the thread is alive (a connect to a closed port is slow on Windows).
2. `tests/vlm/test_vlm_double_lifecycle.py`: the F4 test no longer stops the healthy peer first (it stays RUNNING at the 0.05 s budget, only the stalled double is named). New: F6 `..._an_idle_loop_in_a_long_poll_stops_at_once_...` (deterministic: `POLL_S` patched to 5 s, budget 1 s); F7 `..._a_rejected_thread_launch_closes_the_socket_...` (fails only this double's thread at `threading._start_new_thread`, the reviewer's injection); `..._a_second_start_fails_and_leaves_the_running_double_alone`.
3. Bug-class audit (state recorded before its operation succeeds; exit timing that depends on a poll): `doubles.py` handler (`in_flight += 1` then `try/finally` decrement: balanced), `make_double` in `conftest.py` (`made.append(d)` after `start()` returned; a failed start now cleans itself), `stop_all`/`finish_stop` (no state). Hang/delay replies wait on `stop_event`, a signal, not a poll. No further defect.

### Evidence (before and after)

| Finding | Old `doubles.py` (HEAD copy in a scratch dir with a mini conftest) | New |
| --- | --- | --- |
| F6 | FAILED: `leaked == ['the double on http://127.0.0.1:56363 did not stop within its wait budget']` | passed |
| F7 | FAILED: `assert d.server.socket.fileno() == -1` was `932` (socket left open) | passed |
| second start | message differs only (`threads can only be started once` vs `already started`); not a finding | passed |

F6 stability on the final bytes: the F6 test and the F4 test together, 20 runs: 20 times `2 passed` (1.9-2.3 s each).

Mutants (scratch copy, `.tmp/fr3/mutants.py`, test file + mini conftest): M1 no wake-up connection: KILLED. M2 `_started` set before the launch: KILLED. M3 failed launch does not close the socket: KILLED. M4 a second start closes the socket: KILLED. M5 never-started double not closed by stop: KILLED.

### Checks

- `ruff check tests/vlm tests/fit/test_fit_vlmheld.py`: `All checks passed!`; `ruff format --check`: `28 files already formatted`; `eol_check.py`: clean.
- Suite on the FINAL bytes (`tests/vlm`, `tests/concepts/test_s3t_review.py`, `tests/concepts/test_s3t_stage.py`, `tests/fit/test_fit_vlmheld.py`, `-n 2`, `test_slot.py`): **1019 passed, 1 skipped in 403.64 s** (1016 before plus the 3 new tests). Importers of `tests/vlm/doubles.py` under `tests/concepts/`: `conftest.py`, `s3t_helpers.py`, `test_s3t_review.py`, `test_s3t_stage.py`; the two helpers run through those tests. `tests/stages/test_process_state.py` only names VLM tests by id; `not_run`.
- Not applicable (no source or config change): configs sweep, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, digest-pin suites. `not_run`: Ubuntu and remote CI, live models.

### Configuration audit

No runtime setting affected. `WAKE_TIMEOUT_S`, `POLL_S`, `STOP_WAIT_S` and the 0.05/0.3/0.5/1.0 s budgets = `test-only`; `LOOPBACK` = `safety-bound`. No `defect`.

### Handoff

- **Current status:** F6 and F7 fixed with before and after evidence; nothing committed. Changed: `tests/vlm/doubles.py`, `tests/vlm/test_vlm_double_lifecycle.py`, this file. Scratch left: `.tmp/fr3/{mkmini.py,mutants.py,suite.txt}` (small) and `.tmp/fr3/bt`: `purge_tmp.py` refused it because a test creates a `models` directory inside; for the PM to remove. Written: about 0.37 GB logical (369 MB, nearly all in `bt`); physical SSD writes unmeasured.
- **What was already done:** F1 to F5 kept; F6 and F7 fixed; stop wakes the idle loop at once and the serving thread still alone closes the socket.
- **What the next agent must do:** delta re-review of `doubles.py` and the lifecycle test file only; CI on both platforms still `not_run`.
- **What must not be repeated:** do not mark state before the operation that makes it true; do not let an exit depend on a poll interval; do not close the socket from the teardown thread while the serving thread is alive.

### Noticed, not done

- `tests/concepts/conftest.py:80` (listed in rounds 1 and 2). The F4 regression keeps a 0.05 s timing budget with a running peer, so it stays sensitive to a heavily loaded machine; the F6 test is the deterministic one.

## Acceptance fix

### Step 0

- RCA known and approved: mypy `arg-type` at `doubles.py:167` (`server_address[:2]` is `tuple[str | bytes | bytearray, int]`); F8 (`stop_all` interleaves signalling with blocking wake connects that are not bounded by the shared deadline).
- Plan: one typed `_address()` used by `url` and the wake; split `begin_stop` into `signal_stop()` (event only, says whether a wake is due) and `wake(deadline)` (connect timeout `min(WAKE_TIMEOUT_S, remaining)`, skipped when none remains); `stop_all` signals all, then wakes; `stop()` uses its own deadline. F9 recorded only.
- Finish line: mypy clean on both platforms; one F8 test failing before and passing after; 2-3 mutants; ruff clean; suites on the final bytes.

### Steps

1. `tests/vlm/doubles.py`: `_address()` returns `(str(host), int(port))` (used by `url` and the wake; no `type: ignore`). `begin_stop` is replaced by `signal_stop()` (sets the event, no I/O, returns whether a wake is due) and `wake(deadline)` (connect timeout `min(WAKE_TIMEOUT_S, remaining)`, skipped when `remaining <= 0`). `stop_all` sets every event first, then wakes each running double; `finish_stop` (so `stop()`) signals and wakes with its own deadline. No other caller of `begin_stop` existed (grep).
2. `tests/vlm/test_vlm_double_lifecycle.py`: new F8 test `..._the_wakes_of_many_non_accepting_doubles_share_the_end_to_end_budget` (5 doubles, `WAKE_TIMEOUT_S` 0.4, budget 0.7 s; a labelled `doubles.socket` stand-in blocks for the timeout it is given, like a saturated accept queue; ~0.7 s runtime). It asserts every event is set at the first wake, every connect timeout is positive and within the time left, fewer wakes than doubles, elapsed < budget + 0.3, nothing named as leaked. A real backlog saturation was not used (platform-dependent queue sizes); the stand-in is a test double, not live evidence.

### Evidence (before and after)

| Item | Old `doubles.py` (HEAD) | New |
| --- | --- | --- |
| mypy | `arg-type` at `doubles.py:167` (as briefed) | `python -m mypy` and `--platform linux`: `Success: no issues found in 576 source files` |
| F8 | FAILED: wakes at 0.0, 0.39, ... 1.59 s with the first call seeing events `[True, False, False, False, False]` (later doubles not yet signalled; five 0.4 s waits, 2.0 s total against a 0.7 s budget) | passed; stable, 5 of 5 runs of the module `13 passed` (2.1 s each) |

Mutants (scratch copies `.tmp/fr4/{m1,m2,m3}`, mini conftest): M1 wake timeout ignores the remaining time: KILLED. M2 `stop_all` wakes inside the signalling loop (interleaved): KILLED. M3 no skip when no time remains: KILLED (`sleep length must be non-negative`, a negative timeout reached the connect). Note: a first M3 run survived at budget 1.0 s because the sums were borderline; the budget was lowered to 0.7 s and the test now also asserts `0 < timeout` and `len(calls) < len(many)`.

F9 (P3, `doubles.py` start path: an interruption after a successful native launch closes the listener early): recorded as noticed, NOT fixed (out of scope).

### Checks

- `ruff check tests/vlm tests/fit/test_fit_vlmheld.py`: `All checks passed!`; `ruff format --check`: `28 files already formatted`; `eol_check.py`: clean. `python -m mypy` and `python -m mypy --platform linux`: `Success: no issues found in 576 source files` each (re-run after the last edit).
- Suite on the FINAL bytes (`tests/vlm`, `tests/concepts/test_s3t_review.py`, `tests/concepts/test_s3t_stage.py`, `tests/fit/test_fit_vlmheld.py`, `-n 2`, `test_slot.py`): **1020 passed, 1 skipped in 405.57 s** (1019 before plus the new F8 test).
- Not applicable (no source or config change): configs sweep, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, digest-pin suites. `not_run`: Ubuntu and remote CI, live models.

### Configuration audit

No runtime setting affected. `WAKE_TIMEOUT_S`, `POLL_S`, `STOP_WAIT_S` and the test budgets (0.4 / 0.7 s) = `test-only`; `LOOPBACK` = `safety-bound`. No `defect`.

### Handoff

- **Current status:** mypy gate fixed and F8 fixed with before and after evidence; nothing committed. Changed: `tests/vlm/doubles.py`, `tests/vlm/test_vlm_double_lifecycle.py`, this file. Scratch left: `.tmp/fr4/{scratch.py,suite.txt}` (small) and `.tmp/fr4/bt` (369 MB): `purge_tmp.py purge-children` refused it (a test creates a `models` directory inside), for the PM to remove. Written: about 0.37 GB logical (nearly all in `bt`); physical SSD writes unmeasured. Mutant scratch dirs deleted.
- **What was already done:** F1 to F8 fixed; F9 noticed only.
- **What the next agent must do:** the PM decides acceptance (the three counted rounds are used); CI on both platforms is `not_run`.
- **What must not be repeated:** do not put blocking I/O between stop signals; bound every wake by the shared deadline; keep wake timing assertions off borderline sums.

### Noticed, not done

- F9 (P3): an injected interruption after a successful thread launch closes the listener early.
- `tests/concepts/conftest.py:80`: unchanged, out of scope.
