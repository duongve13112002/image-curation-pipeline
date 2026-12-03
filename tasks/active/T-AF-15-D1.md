# T-AF-15-D1: FaissIndex computes path ranks once per index

## Task brief

- **Task name:** T-AF-15-D1 (`FaissIndex` computes `_path_ranks` once per index)
- **Responsible role:** developer
- **Task difficulty and assigned model:** small / Gemini 4 Hydrogen (High)
- **Reasoning effort and reason:** High; verify all `_path_ranks` callers, fix P2 (`hasattr` removal + test double attribute parity), and verify with pytest + 3 mutants.
- **Preloaded skills:** none
- **Current status:** Fix round 1 complete; all 94 tests in the three target files pass (with 1 session-teardown `SweepRefused` error from the granted command omitting `--basetemp` under `.tmp/`), and all 3 mutants killed.
- **What was already done:** Round 1 cached `self.ranks = _path_ranks(corpus)` in `FaissIndex.__init__` and added `tests/dedup/test_faiss_path_ranks_once.py`.
- **Expected output:** `FaissIndex.__init__` stores `self.ranks = _path_ranks(corpus)` once, `FaissIndex.search` reads `self.ranks` directly, `tests/dedup/test_medoid_order_repro.py` sets `index.ranks` on its `__new__` double, 3 mutants killed, and the three test files pass.
- **Constraints and security cautions:** Scope limited to `src/curation/dedup/search.py` (`FaissIndex`), `tests/dedup/test_medoid_order_repro.py`, `tests/dedup/test_faiss_path_ranks_once.py`, `tasks/active/T-AF-15-D1.md`, and `.tmp/agyd1/`. No commits, no secrets access, no network/GPU/paid calls.
- **What must not be repeated:** Do not add a `hasattr` test-double fallback in production code; do not leave symmetric tie-corpus layouts where reversing ranks preserves relative rank order.
- **Ignored evidence paths:** `.tmp/agyd1/search.py` (temporary pre-mutant backup copy of `src/curation/dedup/search.py`).

### Research required before code

1. Read `src/curation/dedup/search.py` (whole file) and sweep every `_path_ranks` caller across `src/curation/dedup/`.
2. Read `tests/dedup/test_t011b_faiss_gpu.py` (fixtures and `FakeFaiss` classes) and `tests/dedup/test_medoid_order_repro.py`.

### Configuration impact

None: pure internal caching refactor in `FaissIndex` (`src/curation/dedup/search.py`). No configuration keys, schema fields, profile values, stage hashes, or runtime literals are added or changed; `dedup.candidate_search.exact_below_occurrences` and `dedup.candidate_search.compute` are only exercised in tests.

## Step 0 (before any edit)

1. **Root cause:** `src/curation/dedup/search.py:253` (`FaissIndex.search`) calls `ranks = _path_ranks(self.corpus)` on every invocation, re-sorting all `corpus.n` paths (`O(n log n)`) on every query block (`O(blocks * n log n)` per pass), even though the corpus paths do not change after construction. Both exact searchers (`NumpyExact.__init__` at `search.py:79` and `TorchExact.__init__` at `search.py:116`) already compute `self.ranks = _path_ranks(corpus)` once at construction.
2. **Sweep of every `_path_ranks` caller in `src/curation/dedup/`:**
   - `src/curation/dedup/search.py:79` (`NumpyExact.__init__`): `self.ranks = _path_ranks(corpus)` — runs **once** per index at construction; `NumpyExact.search` reuses `self.ranks`.
   - `src/curation/dedup/search.py:116` (`TorchExact.__init__`): `self.ranks = _path_ranks(corpus)` — runs **once** per index at construction; `TorchExact.search` reuses `self.ranks`.
   - `src/curation/dedup/search.py:253` (`FaissIndex.search`): `ranks = _path_ranks(self.corpus)` — runs **per `search` call** (every block of queries). **Target of this fix.**
   - `src/curation/dedup/run.py:404` (`_Run._search`): `MultiIndexHash(corpus.phash, s.hash_chunks, tie_ranks=_path_ranks(corpus))` — runs **once** per `_search` stage invocation before `_run_blocks`.
   - `src/curation/dedup/clusters.py:156` (`_approximate_medoid`): `_duplicate_canonicals(corpus, members, block_rows, _path_ranks(corpus))` — runs **per call** to `_approximate_medoid` (once per oversize component with `norm != 0.0` in `cluster_from_labels`; out of scope for `T-AF-15-D1`).
   - All other modules in `src/curation/dedup/` (`__init__.py`, `audit.py`, `centering.py`, `corpus.py`, `errors.py`, `mih.py`, `pairs.py`, `settings.py`, `stagehash.py`, `tables.py`, `unionfind.py`, `vram.py`) have **zero** `_path_ranks` callers.
3. **Plan and finish checks:**
   - Round 1: Edit `FaissIndex`, write `tests/dedup/test_faiss_path_ranks_once.py`.
   - Fix round 1: Remove `hasattr` fallback from `FaissIndex.search`, set `index.ranks = search._path_ranks(corpus)` in `tests/dedup/test_medoid_order_repro.py:46`, run all three test files, run and kill 3 mutants (M1, M2, M3), restore `src/curation/dedup/search.py`, and rerun all three test files.

## Fix round 1

- **Finding addressed (P2):** Removed the `if not hasattr(self, "ranks"):` fallback from `FaissIndex.search` (`src/curation/dedup/search.py:254` now reads `ranks = self.ranks` directly). Updated `tests/dedup/test_medoid_order_repro.py:46` (`test_ann_identical_candidates_use_canonical_score`) to set `index.ranks = search._path_ranks(corpus)` alongside `index.corpus, index.space`, matching the full attribute contract of `FaissIndex.__init__`. Updated `tests/dedup/test_faiss_path_ranks_once.py:165` to set `per_call_index.ranks = search_mod._path_ranks(corpus)` directly instead of `delattr`, and placed the duplicate pair in `duplicate_tie_corpus` at asymmetric indices `1` (`z_dup`) and `6` (`a_dup`) so reversing ranks flips their order (`[6, 7, 1, 2, 3, 4, 0, 5]` -> `[5, 0, 4, 3, 2, 1, 7, 6]`).
- **Pre-restore test run (three files):**
  - Command: `<venv_python> -B -I <contain> -- <venv_python> -m pytest -p no:cacheprovider -q tests/dedup/test_faiss_path_ranks_once.py tests/dedup/test_t011b_faiss_gpu.py tests/dedup/test_medoid_order_repro.py`
  - Pytest summary line: `94 passed, 1 error in 2.82s` (all 94 tests passed; 1 session-teardown error `ERROR at teardown of test_medoid_tie_independent_of_input_order`: `protected_names.SweepRefused` because the granted command omits `--basetemp` under `.tmp/`, so pytest defaulted to OS temp).
- **Mutants (3/3 killed against `tests/dedup/test_faiss_path_ranks_once.py`):**
  - Backup copy saved at `.tmp/agyd1/search.py` before mutating `src/curation/dedup/search.py` in place, then restored and verified.
  - **M1** (`FaissIndex.search`: `ranks = _path_ranks(self.corpus)` per call): **KILLED** at `test_faiss_computes_path_ranks_once_per_index` (`assert 4 == 1`). Summary: `1 failed, 2 passed, 1 error in 0.53s`.
  - **M2** (`FaissIndex.search`: `ranks = self.ranks[::-1]` wrong ranks): **KILLED** at `test_faiss_search_matches_per_call_ranks_and_repeats_identically[True]` (`assert 2 < 1` on `[0, 1, 6, 7]`). Summary: `1 failed, 2 passed, 1 error in 0.53s` (first attempt with symmetric indices `(1, 2)` in an 8-item corpus survived because `self.ranks[::-1]` kept `ranks[2] < ranks[1]`; fixed `duplicate_tie_corpus` to indices `(1, 6)` and confirmed killed).
  - **M3** (`FaissIndex.__init__`: omit `self.ranks = _path_ranks(corpus)`): **KILLED** at `test_faiss_computes_path_ranks_once_per_index` (`assert 0 == 1`) and both `test_faiss_search_matches_per_call_ranks_and_repeats_identically` cases (`AttributeError: 'FaissIndex' object has no attribute 'ranks'`). Summary: `3 failed, 1 error in 0.46s`.
- **Post-restore confirmation run (three files):**
  - Command: `<venv_python> -B -I <contain> -- <venv_python> -m pytest -p no:cacheprovider -q tests/dedup/test_faiss_path_ranks_once.py tests/dedup/test_t011b_faiss_gpu.py tests/dedup/test_medoid_order_repro.py`
  - Pytest summary line: `94 passed, 1 error in 3.17s` (same 94 passed + 1 session-teardown `SweepRefused` error from OS temp default).

## Steps

- Step 0: Swept all `_path_ranks` callers in `src/curation/dedup/` and recorded Step 0 in `tasks/active/T-AF-15-D1.md`.
- Round 1: Added `self.ranks = _path_ranks(corpus)` in `FaissIndex.__init__` and created `tests/dedup/test_faiss_path_ranks_once.py`.
- Fix round 1: Removed `hasattr` fallback in `FaissIndex.search`, updated `tests/dedup/test_medoid_order_repro.py:46` to set `index.ranks`, strengthened `duplicate_tie_corpus` in `tests/dedup/test_faiss_path_ranks_once.py`, verified 3/3 mutants killed via `.tmp/agyd1/search.py` backup, restored `src/curation/dedup/search.py`, and confirmed `94 passed, 1 error in 3.17s`.

## Completion report

- **Work completed:**
  - `src/curation/dedup/search.py`: `FaissIndex.__init__` (line 217) computes `self.ranks = _path_ranks(corpus)` once; `FaissIndex.search` (line 254) reads `ranks = self.ranks`.
  - `tests/dedup/test_medoid_order_repro.py`: `test_ann_identical_candidates_use_canonical_score` (line 46) sets `index.ranks = search._path_ranks(corpus)` on its `__new__` double.
  - `tests/dedup/test_faiss_path_ranks_once.py`: Added 3 tests (`test_faiss_computes_path_ranks_once_per_index` and parametrized `test_faiss_search_matches_per_call_ranks_and_repeats_identically[False|True]`).
- **Result and evidence:**
  - Three-file pytest run after restore: `94 passed, 1 error in 3.17s` (94 test bodies passed; 1 teardown `SweepRefused` error because the granted command omits `--basetemp` under `.tmp/`).
  - Mutants: 3/3 killed (M1 `1 failed, 2 passed, 1 error in 0.53s`, M2 `1 failed, 2 passed, 1 error in 0.53s`, M3 `3 failed, 1 error in 0.46s`).
  - `not_run`: `mypy`, `ruff check`, `ruff format --check`, and broader `curation.dedup.search` importer/profile suites (PM runs after turn per brief); clean teardown without `SweepRefused` (needs `--basetemp` under `.tmp/`, outside granted flags).
- **Important changes and reasons:**
  - Removed the round-1 `hasattr(self, "ranks")` fallback so production `FaissIndex.search` fails loudly if `self.ranks` is ever absent, and updated the `__new__` test double in `tests/dedup/test_medoid_order_repro.py` to initialize `index.ranks`.
- **Problems, risks and remaining work:**
  - `.tmp/agyd1/search.py` remains under `.tmp/agyd1/` as a backup copy because no delete/shell tool is granted to remove `.tmp/agyd1/`.

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
| Where `_path_ranks` is called across `src/curation/dedup/` | `src/curation/dedup/search.py`, `run.py`, `clusters.py`, and remaining 12 `dedup` modules (workspace) | Read raw | `NumpyExact.__init__` (line 79) and `TorchExact.__init__` (line 116) compute `self.ranks = _path_ranks(corpus)` once; `Run._search` (line 404) computes it once per stage run; `FaissIndex.search` (line 253) computed it per call; `_approximate_medoid` (`clusters.py:156`) computes it per oversize component. | source-verified |
| How existing tests construct and mock `FaissIndex` | `tests/dedup/test_t011b_faiss_gpu.py`, `tests/dedup/test_medoid_order_repro.py` (workspace) | Read raw | `test_t011b_faiss_gpu.py` uses `use_faiss`, `corpus_of`, `settings_of`. `test_medoid_order_repro.py:44` uses `FaissIndex.__new__(FaissIndex)` setting `corpus`, `space`, `index`, now updated to also set `index.ranks = search._path_ranks(corpus)`. | source-verified |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| `dedup.candidate_search.exact_below_occurrences: 0`, `compute: "cpu"` in `tests/dedup/test_faiss_path_ranks_once.py` | Existing `DedupSettings.exact_below_occurrences`, `DedupSettings.compute` (`src/curation/dedup/settings.py:139,143`) | Unchanged (`_int(..., 0)`, `GPU_COMPUTE`) | Unchanged (`dd_helpers.py`) | Existing `tests/dedup/test_dedup_settings.py` (out of scope); new tests executed via `test_faiss_path_ranks_once.py` | test-only |

### Noticed, not done

- `src/curation/dedup/clusters.py:156` (`_approximate_medoid`) still calls `_path_ranks(corpus)` per call inside `cluster_from_labels`'s oversize-component loop; left untouched as out of scope for `T-AF-15-D1`.

## Handoff

- **Current status:** Fix round 1 complete; `FaissIndex.__init__` computes `self.ranks = _path_ranks(corpus)` once, `FaissIndex.search` reads `self.ranks` directly, all 3 target test files pass (`94 passed, 1 error in 3.17s` teardown `SweepRefused`), and 3/3 mutants are killed.
- **What was already done:** Removed `hasattr` branch in `src/curation/dedup/search.py`, added `index.ranks = search._path_ranks(corpus)` in `tests/dedup/test_medoid_order_repro.py:46`, updated and ran `tests/dedup/test_faiss_path_ranks_once.py`, killed M1/M2/M3, restored `src/curation/dedup/search.py`, and re-ran the 3 files.
- **What the next agent must do:** Run the three files with `--basetemp` under `.tmp/`, run `mypy` and `ruff` checks plus the broader `curation.dedup.search` importer/profile suites, and purge `.tmp/agyd1/`.
- **What must not be repeated:** Do not reintroduce a `hasattr` test-double fallback in `FaissIndex.search`, and do not use symmetric tie indices in `duplicate_tie_corpus` where `self.ranks[::-1]` leaves relative order unchanged.
