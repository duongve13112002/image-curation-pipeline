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

## Noticed, not done

- S8 `_chunk_states` does not itself refuse a pool shorter than the extent (a budget stop at chunk k returns k chunks); the queue binding by the caller surfaces it. Not widened.
- `test_evidence_hash_scopes` and `test_json_depth` are absent from the repository, as the brief said.
