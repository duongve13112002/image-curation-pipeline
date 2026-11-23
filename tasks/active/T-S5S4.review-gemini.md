# T-S5S4 review (Gemini Flash, job gem-s5s4, 2026-11-23)

Scope: `b263be8..bf097d8`, workspace notes (brief, delta.diff, task file). Read-only review; no commands run by the reviewer.

**Verdict: PASS.** 0 P0, 0 P1, 0 P2.

- P3: `StorageFlagInputs` reads the S4 clusters state twice on first access (`src/curation/flags/inputs.py:184-197`): once inside the cached check and once in `clusters_state()` to detect a replacement during the read. No fix required; the second read is the concurrent-replacement guard.

Brief questions answered by the reviewer:

1. All eager S5 entry points (`run_flags`, `run_dedup_rep`, `eager_s5_current`, `run_s5`, `src/curation/flags/run.py`) construct `StorageFlagInputs(..., s4=s4)`; no reader trusts only the attempt id.
2. With no committed clusters state the check returns `None` without calling S4; eager flags run and the representative election reports `not_run` (`tests/flags/test_s5_storage_inputs.py`).
3. The caught set (`DedupError, GpuPassError, IndexStale, LookupError, StorageError`) covers currency and lookup failures; `TypeError`, `ValueError`, `AttributeError` and `AssertionError` still propagate.
4. `tests/flags/test_s5_s4_freshness.py` reproduces `['resumed', 'resumed']` on the old code and covers stale refusal, unfitted cuts, replacement during reads and recovery after S4 reruns, for both eager phases.
5. No stage hash or input digest changed; `clusters_attempt()` still emits the attempt id, so committed shards keep resuming.
6. A library caller without `s4=` and with committed clusters gets `FlagsInputError("committed S4 clusters require the S4 currency check")`, documented in `docs/execution.md`.

Test numbers in the reviewer's report (811 passed, 3 skipped, 4 mutants killed) are quoted from the task file, not rerun by the reviewer.
