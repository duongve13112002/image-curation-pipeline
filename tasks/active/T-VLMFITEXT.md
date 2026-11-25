# T-VLMFITEXT: the VLM fit reader refuses a partial or mixed-hash S7 pool

R-IDs: R-004, R-006, R-031; decisions 513, 528 (scope approved). Source: T-VLMCAL re-review 2, P3-A.

## Brief header

- **Goal:** `fit/cal_inputs.py` refuses an S7 chunk pool whose extent exists and (a) holds a chunk of another stage hash than the extent's, or (b) holds fewer chunks than the extent's `n`.
- **Done check:** two red tests (cross-run mixed hash, in-run budget stop) fail on `40daef42` at the intended assertion and pass after the fix; a no-extent byte-equality test passes before and after; `tests/fit tests/vlm tests/decision` plus the importers of `cal_inputs.py` pass through `test_slot.py`; ruff, format, mypy win32 and linux clean.
- **Scope:** `src/curation/fit/cal_inputs.py`, new test file `tests/fit/test_fit_vlm_extent.py`, this task file.
- **Out of scope:** S8 (`decision/inputs.py`), `vlm/stage.py`, profile keys, docs beyond a changed-line note (docs once at acceptance).
- **Step budget:** about 60 tool calls. **Run limit:** no GPU, network, paid or VLM call.
- **Trivial:** no.

## Step 0

1. **Unknowns and failure modes:**
   - Extent `n` is known only by matching `chunk_extent_digest(k)` while reading chunks; when a chunk is missing before the match, `n` is unknown (only "more than k").
   - Checks must not pre-empt the existing refusals (marker with no chunk 0; no committed chunk; mixed hashes among chunks): the new checks run after them.
   - `_check_request` also calls `_run_chunks`; it must stay valid for legacy stores (no extent; `_LegacyChunk0` double has no `stage_hash`).
   - A resumed chunk is rewritten under the new stage hash (S7 `resume_check` keys on it), so a complete same-run pool always matches the extent's hash; the new refusal cannot hit a finished run.
2. **Questions (none blocking):** (1) message text and error class: `FitInputError` (the fit's other identity refusals, caught as `FitError` in `fit/__main__.py`), proposed. (2) S8 count gap (see audit): report only.
3. **Plan:** (1) class audit table; (2) red tests; (3) fix `_run_chunks` to return the extent and a reached flag, check in `_vlm_calls` after the existing refusals, remove the dead `index += 1`; (4) test sets via `test_slot.py`; (5) 3-6 mutants; (6) lint, format, mypy; (7) audit and labels.

## Configuration impact

None: no new user value. The fix reads the extent state S7 already commits (`chunk_extent_shard`, `chunk_extent_digest`, protocol-bound). No profile key, schema or default changes, so no stage-hash input moves (digest-pin suites expected unaffected).

## Class audit (S31): readers of S7 `vlm_calls` chunk tables

| Reader | Extent | Stage hash bound | Chunk count (all n read) | Reachable gap |
|---|---|---|---|---|
| `fit/cal_inputs._vlm_calls` (fit; `experiments/e2elarge/run_score.py:467` calls it) | read, caps the pool at n | only "all chunks share one hash"; not compared with the extent's | not checked | YES: the P3-A sequences. Fixed here. |
| `decision/inputs._chunk_states` (S8, `bind_routes`, `compare_runs.vlm_rows`, export through the same reader) | required once chunk 0 exists | each chunk against the profile's S7 hash, extent hash too | not checked in the reader; the caller binds the rows to the S7 queue by call id, so a missing chunk is a missing row there | none found in the reader's contract (a count shortfall surfaces as unbound queue rows); NOT changed, reported. |
| `cli/compose.py:768` | writes/executes S7 only (stage names for the step graph), no chunk read | n/a | n/a | none |
| other grep hits for `chunk_shard_id`, `chunk_extent`, `CALLS_FILE`, `stage_tables` | only `vlm/stage.py` (writer) and the two readers above | n/a | n/a | none |

`evaluate` and replay tools: no source reads `vlm_calls` chunk tables besides the rows above (grep over `src`, `experiments`, `tools`).

## Steps

1. Class audit above (S31): only the fit has the reachable gap; S8's count shortfall is bound downstream by the queue (reported, not changed).
2. Red tests `tests/vlm/test_vlmfitext.py` on `40daef42` (the fix not yet applied): `test_a_pool_of_an_earlier_run_under_a_newer_extent_is_refused` and `test_a_run_stopped_inside_its_queue_is_refused_naming_the_chunks_read` fail with `DID NOT RAISE FitInputError` at the `pytest.raises` (lines 62 and 88; the setup assertions before it pass); `test_a_set_with_no_extent_reads_the_same_rows_as_before` passes (byte-equal rows with and without the extent).
3. Fix in `src/curation/fit/cal_inputs.py`: `_run_chunks` returns `_RunChunks(states, extent, reached)`; `_vlm_calls` refuses, after the existing refusals (marker with no chunk 0, no chunk, mixed hashes), an extent whose stage hash differs from the pool's one hash, and a pool that did not reach the extent's length ("Run S7 to its end"); `_check_request` reads `.states`; the dead `index += 1` removed. No extent: unchanged path.
4. Suites (background via `test_slot.py`, `-n 2`, log `.tmp/vlmfitext/suite.log`, shell PID 215305): `tests/fit tests/vlm tests/decision tests/review/test_noise_cli_settings.py experiments/e2elarge/test_extras_fingerprint.py` = **2606 passed, 2 skipped** in 648.79 s (the two format-only edits of the new test file came after launch; its 3 tests passed in an earlier targeted run: 22 passed with fix1, fix2 and `test_fit_vlm_runs`).
5. Lint: `ruff check` all passed; `ruff format --check` 2 files already formatted; `mypy --platform win32` and `--platform linux` on the two files: no issues.

## Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Refusal of a mixed-hash or partial pool | none (a read-side identity check; no user value) | n/a | n/a | refusal tests: the two red tests; no override exists | n/a |
| Extent shard and digest (`chunk_extent_shard`, `chunk_extent_digest`) | none | S7 writes them | n/a | existing S7/S8 tests | artifact-bound |
| Message prefix `stage S7 (vlm_calls)` | none | n/a | n/a | the tests match it | protocol-bound |

No new literal, no config key, no stage-hash input changed (digest-pin suites not run: none apply).

## Handoff

- **Current status:** fix, tests, final-bytes rerun and 6 mutants done (QA feedback, decision 528).
  - Rerun on the final bytes (`.tmp/vlmfitext/run_all.py` inside one `test_slot` slot, free RAM 10.9 GiB, commit 13.6 GiB at start): `tests/vlm/test_vlmfitext.py` plus the importers of `fit/cal_inputs.py` (`test_vlmcal_fix1/2`, `test_abspop_fit`, `test_fit_cal_fits`, `test_fit_calibration_only`, `test_fit_cv`, `test_fit_refann`, `test_fit_keyword_labels`, `test_fit_vlm_runs`, `test_fit_vlmheld`, `test_labelfix_verdicts`, `test_s3_references_linear`, `test_noise_cli_settings`, `e2elarge/test_extras_fingerprint`): **330 passed in 52.87 s** (`.tmp/vlmfitext/qa_run1.log`).
  - Mutants on a scratch copy of `src` (4.7 MB), 6 of 6 killed (`.tmp/vlmfitext/qa2.log`, `mutants.py`; the pytest `pythonpath = ["src"]` ini is overridden with `-o pythonpath=<copy>`; the first attempt left the real `src` first on the path, so its 6 SURVIVED were a harness defect, not evidence, and are discarded):
    - M0 hash check inverted, M1 hash check dropped, M5 extent guard inverted: killed by `test_a_pool_of_an_earlier_run_under_a_newer_extent_is_refused`.
    - M2 count check inverted, M3 count check dropped, M4 `reached` forced true: killed by `test_a_run_stopped_inside_its_queue_is_refused_naming_the_chunks_read`.
  - Processes: the slot runner exited by itself; none left running. Scratch `mut/`, `rbt/`, `bt*` removed.
- **What was already done:** class audit, red tests, fix, lint, suites.
- **What the next agent must do:** PM review; note the S8 count shortfall (caller-bound) if a stricter S8 is wanted.
- **What must not be repeated:** the full suite (2606 passed).

## Fix round 1 (reviews 1 agy and 2 Claude FAIL; decision 528; head `998e0760`)

R-IDs: R-001, R-004, R-006, R-031; decisions 513, 528, 530. Findings: F1 P2 (retryable rows accepted), F1b (the same on the
no-extent path), F2 P3 (routing digest not in the stage hash or extent: NOT this round).

### Class table (S31): every row state S7 can commit in a `vlm_calls` chunk (`vlm/stage.py`: `classify` 569-605, `row_from_answer` 709-767, `_write` 1288-1316) and how the fit treats it

| Row state (`status`, `reason`, `retryable`) | Source | Raw probability | Fit before round 1 | Fit after round 1 |
|---|---|---|---|---|
| answered: `unadjudicated`, `CALIBRATION_COLLECT`, False (collection run) | stored `ok` answer, `row_from_answer` 750 | yes | used | used |
| answered but unusable: `unadjudicated`, `INCOMPLETE_LETTERS` / `NO_CONFIDENCE`, False | `_unusable` 735, 741 | no | counted `no_raw_probability` (a final no-answer) | unchanged |
| failed final: `failed`, `REQUEST_REJECTED` / `IMAGE_UNDECODABLE` / `MALFORMED_RESPONSE` / `UNEXPECTED_FAILURE` / `CLIENT_ERROR`, False | `classify` 585-604 (stored) | no | counted `no_raw_probability` | unchanged |
| final non-answers: `refused`, `schema_invalid`, `non_letter`, False | `row_from_answer` 722-729 | no | counted | unchanged |
| **retryable, asked and refused**: `unadjudicated`, `LEDGER_CONTENTION` / `BUDGET_EXHAUSTED` / `BUDGET_NOT_SET` / `QUOTA_EXHAUSTED` / `PROVIDER_STOPPED` / `PROVIDER_UNAVAILABLE` / `CAPABILITY_MISMATCH` / `CLIENT_CONFIG`, True | `row_from_error` 702 | no | **accepted as a pool, counted `no_raw_probability` (gap)** | refused |
| **retryable, never asked** (stop reason; chunk reached by the stop): `unadjudicated`, stop reason, True | `_write` 1300-1302 | no | **accepted (gap, F1)** | refused |
| **retryable, unreadable original**: `unadjudicated`, `IMAGE_READ_FAILED`, True, with no stop | `Feeder` 1091 | no | **accepted (gap, F1b)** | refused |
| request with no row (chunk never reached) | absent | n/a | the chunk is missing: refused by the count check (T-VLMFITEXT) when an extent exists | unchanged |

Every gap row has `retryable=True`, and `retryable=True` is exactly what S7's own completion test uses (`stage.py:932`: a chunk with one is retried, never resumed). One mechanism covers all of them: `_vlm_calls` refuses any row with `retryable` true, on both the extent path and the no-extent path (the check sits after the chunk reads, outside the `run.extent is not None` branch), naming the count per `reason` and the remedy (run S7 to its end). A final no-answer (`retryable` false) stays counted. Refusing loses no image (R-001): the fit sits before every threshold and the stored answers are reused when S7 runs again. The `retryable` column is in `CALLS_SCHEMA` since S7's first commit (`1cc0d5c5`), so it is read directly, as `pairs.py:628` reads `p_present`.

F2 follow-up (not done): `routing_digest` is not an input of the S7 stage hash or of the extent digest (`stage.py:466-497`, `:905`); a same-hash pool of two runs with another routing is accepted. The fix changes the extent contract S8 shares (`decision/inputs.py:360`): its own task.

### Steps (round 1)

1. Class table above (every gap row is `retryable=True`; one mechanism).
2. Red tests (`tests/vlm/test_vlmfitext.py`, on `998e0760` with the fix absent): all four fail with `DID NOT RAISE FitInputError` at the `pytest.raises` line, their setup assertions passing first: `test_a_chunk_committed_on_a_budget_stop_is_refused_naming_its_retryable_rows[1]` and `[2]` (F1: a real S7 run on the loopback double, 3 requests in one chunk, budget 1 and 2; both stop with `BUDGET_EXHAUSTED`, the extent equals chunk 0's hash and `n=1`, rows retryable; a roomy rerun then returns 3 final rows), `test_a_run_with_no_stop_whose_originals_are_unreadable_is_refused` (F1b with an extent: `stopped None`, 0 sends, 2 `IMAGE_READ_FAILED` rows), `test_a_set_with_no_extent_and_a_retryable_row_is_refused_too` (F1b without an extent, through `_round0_writer`). The review's "budget 2, 2 items" setting did not stop in this fixture (both answered, `stopped None`), so the test uses 3 requests per chunk and reads the retryable count from the committed rows.
3. Fix `src/curation/fit/cal_inputs.py` `_vlm_calls`: after the extent checks and outside their branch, `pending = Counter(reason of every row with retryable true)`; a non-empty `pending` raises `FitInputError` naming "N of M row(s) are retryable", the count per reason and "Run S7 to its end". `from collections import Counter` added; the docstring lists the refusals. `tests/fit/test_fit_vlm_runs.py` doubles gain the `retryable` column through one helper (`_row`): they model S7 rows, which always have it (since `1cc0d5c5`).
4. Tests through `test_slot.py` (free RAM 13.1 GiB, commit 19.0 GiB at start, each at least 8 GiB): `tests/vlm/test_vlmfitext.py` plus the importers of `fit/cal_inputs.py` (`test_vlmcal_fix1/2`, `test_abspop_fit`, `test_fit_cal_fits`, `test_fit_calibration_only`, `test_fit_cv`, `test_fit_refann`, `test_fit_keyword_labels`, `test_fit_vlm_runs`, `test_fit_vlmheld`, `test_labelfix_verdicts`, `test_s3_references_linear`, `test_noise_cli_settings`, `e2elarge/test_extras_fingerprint`): **334 passed in 46.58 s**. The first run showed 6 failures in `test_fit_vlm_runs.py` (`KeyError: 'retryable'`, a test double with no such column), fixed in the double. After ruff's import sort and format of the new test file, the four test files it touches reran: 26 passed in 16.77 s.
5. Mutants (scratch copy of `src`, 4.7 MB, `-o pythonpath=<copy>`; `.tmp/vlmfitext/mutants.py`): 5 of 5 killed. M0 filter inverted: `test_a_run_stopped_inside_its_queue...`; M1 refusal dropped: budget-stop test `[1]`; M2 refusal only with an extent: the no-extent test; M3 only a budget stop counts: the unreadable-originals test; M4 count message uses the reason count: budget-stop test `[1]`.
6. Lint: `ruff check` "All checks passed!" and `ruff format --check` "3 files already formatted" on the three changed files; `mypy --platform win32` and `--platform linux` on `cal_inputs.py` and `test_vlmfitext.py`: "Success: no issues found in 2 source files" both.

### Configuration audit (round 1)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Refusal of a pool with a `retryable` row | none (a read-side check of S7's own `retryable` column; no user value) | n/a | n/a | refusal tests: the four above (budget 1 and 2, unreadable with and without an extent); no override exists; the accepting side is the roomy rerun and the `test_fit_vlm_runs` doubles | n/a |
| Message prefix `stage S7 (vlm_calls)` and the column name `retryable` | none | S7 writes the column (`CALLS_SCHEMA`) | n/a | the tests match the message | protocol-bound / artifact-bound |

No config key, schema, default or stage-hash input changed (the digest-pin suites, the configs sweep and `test_config_key_effect` do not apply); no literal beyond the message text and the column name.

### Handoff (round 1)

- **Current status:** F1 and F1b fixed with one mechanism (red, then green, 5/5 mutants killed, lint and mypy clean). F2 (P3) is not in this round.
- **What was already done:** class table, 4 red tests, the fix, 334-test importer set, 26-test rerun on the final bytes, mutants, lint, scratch removed (`mut/`, `r1bt`, `mbt*`); nothing left running.
- **What the next agent must do:** review the delta (`cal_inputs.py` `_vlm_calls`, the `_row` helper, 4 new tests). Follow-up task for F2: add the routing digest to the S7 extent's input digest or parts, and make the fit and S8 (`decision/inputs.py:360`) compare it with each chunk's part; it changes the extent contract S8 shares.
- **What must not be repeated:** the full suite and the 330-test importer set on unchanged bytes; re-deriving F1, F1b or F2.

### Noticed, not done (round 1)

- F2 (above). The fit never compares the extent's stage hash with the one the fit profile's S7 settings give (review 2): only the request identity is checked.

## Noticed, not done

- S8 `_chunk_states` does not itself refuse a pool shorter than the extent (a budget stop at chunk k returns k chunks); the queue binding by the caller surfaces it. Not widened.
- `test_evidence_hash_scopes` and `test_json_depth` are absent from the repository, as the brief said.
