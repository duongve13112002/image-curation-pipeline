# Task T-AF-09: Decision-chain wiring: concept tree into S8 and review-import, S5 filter freshness (F-003, F-062, F-054, F-055)

## Step 0

1. **Unknowns and failure modes:**
   - **Blocked external reproductions:** `brief-001.md` names four reproduction files under `D:\Project_github\image-curation-pipeline\.tmp\auditv\`, which sits outside the worktree `D:\Project_github\image-curation-pipeline\.tmp\worktrees\af09`. Reading them via `read_file` was denied by the pre-tool hook (`agy_guard: path outside the workspace`). Per `brief-001.md` and `AGENTS.md`, we must not retry outside-workspace reads or leave work unfinished: we verify all four root causes directly from `tasks/active/T-AUDIT1201.md` and the worktree source files, and author faithful reproduction + regression tests inside `tests/cli/` and `tests/concepts/`.
   - **F-003 (`decide` without a committed concept tree / with tree sentinels):** `decision_inputs` is shared by `decide`, `review-export`, `review-import`, `review-run`, and `apply` (`build_s8_check`). `reads.py` assigns `concepts.tree.**` and `vlm.roles.relation_labeler.**` to `S3` only, so `decide` profiles are allowed to leave tree keys as `design_required` when the concept tree has never run (`NoRelations()` + `RELATIONS_ABSENT`, decision 136). Wiring `open_tree` unconditionally would break profiles without a committed tree or with tree sentinels. Fix: detect whether any folder-mode source has committed `STAGE_PAIRS` (`concept_pairs`); if none, pass `relations=None` (preserving decision 136); if at least one has committed `STAGE_PAIRS`, build `TreeInputs` and provide `SourceRelations` via `open_tree` + `effective_relations` (raising `DecisionNotRun` if the tree is stale/incomplete for any folder source, or `DecisionInputError` if tree settings are invalid).
   - **F-055 (`review-import` without committed S3 / with no concept-tree files):** `tests/cli/test_curate_modes.py` runs `review-import` with `Calls()` doubles against an empty `Storage` (no committed S3 shards). Concept-tree verdict import must only run `TreeInputs.build` / `locate` / `import_verdicts` for folder-mode sources that actually have `review/<run_id>/concept-tree/<slug>/verdicts-<n>.parquet` files or a committed `concept_verdicts` shard, leaving all S8-only `review-import` runs unchanged.
   - **F-054 (`same` edges in contradictions and existing `test_s3t_graph.py` assertions):** `graph.py:108` skips `rel == SAME` when building `inside` (`SAME_CONFLICT`) and `between` (`LABEL_CONFLICT`), and `graph.py:126` skips `SAME` when building `on_cycle` (`CYCLE`). Consequently `Contradiction.pairs` and `contradicted_pairs(...)` omit the `same` edges that collapsed concepts into a conflicting class, so `review.py:pairs_for_review` can never send a mistaken `same` edge to review. Existing unit/property assertions in `tests/concepts/test_s3t_graph.py` (lines 60, 68, 112-113, 120-123, 130) explicitly encoded that exclusion and must be updated alongside the fix. `RelationGraph` (`tags.py`) only checks `(PARENT, CHILD, RELATED)` in `_constraining`, so including `same` edges in `Contradiction.pairs` preserves all tag constraint rules and permutation invariance.
   - **F-062 (S5 filter freshness in `s7_inputs_of`):** Under `gpu_pass.schedule.mode: lazy`, `s7_inputs_of` passes `hooks.election` to `StorageInputs`. Under `eager`, `s7_inputs_of` passed `election=None`, so `StorageInputs._rep_state()` only checked `state.stage_hash == rep_hash(flags)` (which hashes only `representative_order` and `source_modes`, not `filters.*`, S4, or S2). Passing `eager_s5_current(...)[1]` as `election` in eager mode ensures `StorageInputs` rejects changed S5 filters (and stale S4/S2/decode inputs) with `RouterInputError`, matching `decision_inputs`.
   - **Teardown `SweepRefused`:** Per `brief-001.md`, a session-teardown `SweepRefused` error after the pytest summary line is expected when running without `--basetemp`.

2. **Questions (at most 5, ranked by impact, with recommended answers — Step 0 pre-approved by `brief-001.md`):**
   1. *When `decide` runs with no committed concept tree (`STAGE_PAIRS` absent for all folder-mode sources), should `decision_inputs` pass `relations=None` (`RELATIONS_ABSENT`)?* Recommended: Yes, per decision 136 and `docs/stages/S8-policy.md`; when any folder-mode source has committed `STAGE_PAIRS`, wire `open_tree` + `effective_relations` (refusing stale/partial trees with `DecisionNotRun`).
   2. *Which `same` edges belong in `Contradiction.pairs` for `SAME_CONFLICT`, `LABEL_CONFLICT`, and `CYCLE`?* Recommended: All `same` edges whose endpoints lie in the involved equivalence class(es) (`same_in_class[c]` for `SAME_CONFLICT`, `same_in_class[lo] + same_in_class[hi]` for `LABEL_CONFLICT`, `same_in_class[k]` for `k in component` for `CYCLE`). This is canonical, permutation-invariant, and matches `Contradiction.concepts` (which already includes all `members[c]`).
   3. *How should `review-import` combine S8 `ImportReport` and concept-tree `ImportReport`?* Recommended: Add optional `tree_import: Callable[..., Any] | None = None` to `Runners` (wired to `curation.concepts.tree.import_verdicts` in `default_runners()`), run it per folder-mode source that has concept-tree verdict files or a committed `concept_verdicts` shard, and fold `committed`, `files`, `n_rows`, `n_new`, `n_unsure`, and `notes` into the returned `ImportReport` so existing `from_review_import` formatting and exit codes work without editing `outcome.py`.
   4. *In `s7_inputs_of` under eager mode, should `reader` (`RoutingReader`) also be wrapped with `current_routing`?* Recommended: No — `CurrentRoutingReader` requires `relations` to match `plan_routing` and eager S7 keeps `RoutingReader` unchanged while `s7_inputs_of` runs S6 (`StorageInputs`) before S7 in `route`; passing `election` to `StorageInputs` closes F-062 cleanly without breaking eager S7 readers.
   5. *How to handle the blocked external repro files under `.tmp/auditv/`?* Recommended: Record the `agy_guard` denial honestly under `not_run` / `Problems` and write faithful reproduction + regression tests inside `tests/cli/` and `tests/concepts/` from `T-AUDIT1201.md` and source inspection.

3. **Sibling call sites sweep:**
   - `StorageInputs`: `compose.py:s7_inputs_of` (F-062, fixed here); `compose.py:decision_inputs` (lazy only, already passes `hooks.election`; eager checks `eager_s5_current` directly via `eager=`); `fit/cal_inputs.py` does not use `StorageInputs`.
   - `decision_inputs`: shared by `_decide`, `_review("review-export")`, `_review("review-import")`, `_review_run`, and `apply/compose.py:build_s8_check`. Fixing `decision_inputs` wires the concept tree consistently across all consumers.
   - `find_contradictions` / `contradicted_pairs`: called by `concepts/tree/tags.py:RelationGraph` (ignores `SAME` in `_constraining`, unaffected), `concepts/tree/review.py:pairs_for_review` (benefits directly from F-054 fix), `concepts/tree/run.py` (reports `Contradiction` list), `decision/bind.py:TreeRelations` (via `RelationGraph`, unaffected).

4. **Plan:**
   1. Fix `src/curation/concepts/tree/graph.py` (F-054) and update `tests/concepts/test_s3t_graph.py` + add regression tests for `same` edges in `SAME_CONFLICT`, `LABEL_CONFLICT`, `CYCLE`, and `pairs_for_review`.
   2. Fix `src/curation/cli/compose.py` for F-062 (`s7_inputs_of` eager `election`), F-003 (`decision_inputs` concept tree `relations`), and F-055 (`_review("review-import")` concept-tree verdict import).
   3. Add reproduction + regression tests in `tests/cli/test_decision_chain_wiring.py` covering F-003, F-062, and F-055 (including branch coverage for no-tree fallback, stale tree refusal, lazy vs eager, and `review-import` with and without concept-tree verdicts).
   4. Run existing + new pytest suites (`tests/concepts/test_s3t_graph.py`, `tests/concepts/test_s3t_tags.py`, `tests/concepts/test_s3t_review.py`, `tests/cli/test_curate_modes.py`, `tests/cli/test_curate_tree_mode.py`, `tests/cli/test_decision_chain_wiring.py`, `tests/profile/test_config_key_effect.py`).
   5. Run 3 targeted mutants on scratch backups in `.tmp/af09/`, verify each is killed, restore original bytes, and rerun tests to prove restoration.
   6. Complete Configuration audit and handoff sections.

## Task brief

- **Task name:** T-AF-09: Decision-chain wiring: concept tree into S8 and review-import, S5 filter freshness (F-003, F-062, F-054, F-055)
- **Responsible role:** Implementer
- **Task difficulty and assigned model:** Standard; Antigravity (Gemini 4 Hydrogen, High)
- **Reasoning effort and reason:** High; multi-stage composition and graph invariants across S3/S5/S6/S8/review.
- **Preloaded skills:** `config-audit`, `handoff-report`
- **Current status:** IMPLEMENTING
- **What was already done:** Read `.agents/agy/brief-001.md`, `tasks/active/T-AUDIT1201.md`, `src/curation/cli/compose.py`, `src/curation/concepts/tree/graph.py`, and related stage/profile/test modules.
- **Expected output:** Fixes in `compose.py` and `graph.py`, reproduction + regression tests, 3 killed mutants, Configuration audit, and handoff report.
- **Constraints and security cautions:** Read/write only inside workspace; never touch `.secrets/`; never commit; run only the allowed pytest command.
- **What must not be repeated:** Attempting to read `.tmp/auditv/` outside the workspace (`agy_guard` blocks it).
- **Ignored evidence paths:** `None` (no ignored local profiles or live runs used).

### Research required before code

Pure project-owned wiring and graph structure analysis; all contracts verified from repository source (`src/curation/cli/compose.py`, `src/curation/concepts/tree/{graph.py,reader.py,review.py,plan.py,tags.py}`, `src/curation/decision/{inputs.py,bind.py,run.py}`, `src/curation/flags/{run.py,chain.py}`, `src/curation/router/inputs.py`, `src/curation/review/import_.py`, `src/curation/profile/reads.py`, `tests/profile/test_config_key_effect.py`).

### Configuration impact

No new configuration keys or schema changes are introduced. Existing validated settings read by the wired paths:
- `gpu_pass.schedule.mode`, `filters.*`, `dedup.*` (`FlagsSettings`, `DedupSettings`) in `s7_inputs_of` (`compose.py`) for eager S5 freshness.
- `concepts.tree.*`, `vlm.roles.<tree.role>.*` (`TreeSettings`, `VlmSettings`, `TreeInputs`) in `decision_inputs` and `_import_tree_verdicts` (`compose.py`), only when committed tree shards or concept-tree review files/shards exist.

## Steps

- **Step 0:** Verified root causes for F-003, F-062, F-054, F-055 and swept sibling call sites; recorded `agy_guard` block on external `.tmp/auditv/` paths; wrote `tasks/active/T-AF-09.md`.
- **F-054 fix and graph tests:** Updated `find_contradictions` in `src/curation/concepts/tree/graph.py` to include participating `same_in_class` edges in `SAME_CONFLICT`, `LABEL_CONFLICT`, and `CYCLE` `Contradiction.pairs`; updated `tests/concepts/test_s3t_graph.py` and added regression checks (15 passed).
- **F-062, F-003, F-055 fixes and CLI tests:** Updated `src/curation/cli/compose.py` (`s7_inputs_of` eager `election`, `_tree_relations` -> `decision_inputs`, `Runners.tree_import` + `_import_tree_verdicts` + `_merge_tree_imports` in `_review("review-import")`) and added `tests/cli/test_decision_chain_wiring.py` (3 passed).
- **Targeted mutations & restoration:** Executed 3 targeted mutants against backups in `.tmp/af09/` (`graph.py` `LABEL_CONFLICT` omission, `compose.py` eager `election=None`, `compose.py` `relations=None`), confirmed all 3 killed, restored original bytes, and reran verification tests (`106 passed, 1 error in 525.44s`, error = expected `SweepRefused` session teardown without `--basetemp`).

### Research evidence

| Claim | Class | Source |
|---|---|---|
| `find_contradictions` skipped `rel == SAME` for `inside`/`between`/`on_cycle`, excluding mistaken `same` edges from `pairs_for_review` | source-verified | `src/curation/concepts/tree/graph.py`, `src/curation/concepts/tree/review.py` |
| `StorageInputs` checks `election` in `_rep_state()` only when non-None; eager `rep_hash` excludes `filters.*`, S4, and S2 | source-verified | `src/curation/router/inputs.py`, `src/curation/cli/compose.py`, `src/curation/flags/run.py` |
| `decision_inputs` is shared by `decide`, `review-export`, `review-import`, `review-run`, and `apply`; decision 136 allows no-tree `decide` runs (`RELATIONS_ABSENT` / `None`) | source-verified | `src/curation/cli/compose.py`, `src/curation/decision/inputs.py`, `src/curation/apply/compose.py` |
| `_review("review-import")` ran only S8 `import_verdicts`; concept-tree `import_verdicts` handles `review/<run_id>/concept-tree/<slug>/verdicts-<n>.parquet` | source-verified | `src/curation/cli/compose.py`, `src/curation/concepts/tree/review.py` |

### Configuration audit

No new configuration keys or schema fields were added. Every operational setting exercised by the wired paths comes from existing validated settings classes:

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Eager vs lazy S5 freshness check before routing | `gpu_pass.schedule.mode`, `filters.*`, `dedup.*` | `FlagsSettings.from_config`, `DedupSettings.from_config` | `configs/curation.example.yaml`, `configs/curation.dev.smoke.yaml` | `test_s7_inputs_of_eager_checks_s5_filter_freshness_f062` (override `filters.blur.threshold` `0.05` -> `0.25` refused before S5 rerun, passes after S5 rerun; lazy branch tested) | configurable |
| Concept-tree settings/role in S8 & `review-import` | `concepts.tree.*`, `vlm.roles.<tree.role>.*` | `TreeSettings.from_config`, `VlmSettings.from_config`, `TreeInputs.build` | `configs/curation.example.yaml`, `configs/curation.dev.smoke.yaml` | `test_decision_inputs_wires_committed_concept_tree_f003` (wired when `STAGE_PAIRS` committed; `None` when absent; `DecisionNotRun` on stale concepts); `test_review_import_wires_concept_tree_verdicts_f055` (valid import, idempotent rerun, invalid verdict failure) | configurable |
| Tree relations input digest domain & absence marker | `"tree.relations.v1"`, `"no verdicts"` (`compose.py`) | `digest_parts` in `_tree_relations` | internal digest only | `test_decision_inputs_wires_committed_concept_tree_f003` verifies digest change on verdict commit | artifact-bound |
| Tree verdict report note format & empty/key checks | `"/"`, `0`, note string (`compose.py`) | `ImportReport` merge & `store.list_pages` key split | internal report/storage protocol only | `test_review_import_wires_concept_tree_verdicts_f055` verifies note text & `n_new`/`n_unsure` | protocol-bound |
| Tarjan component sentinel fallback on cycle edges | `-1`, `-2` (`graph.py:143`) | `component_of.get(..., -1/-2)` | internal graph algorithm only | `tests/concepts/test_s3t_graph.py` | safety-bound |

## Completion report

1. **Work completed:**
   - [src/curation/concepts/tree/graph.py](file:///D:/Project_github/image-curation-pipeline/.tmp/worktrees/af09/src/curation/concepts/tree/graph.py): Fixed F-054 so `find_contradictions` includes participating `same_in_class` edges in `Contradiction.pairs` for `SAME_CONFLICT`, `LABEL_CONFLICT`, and `CYCLE`.
   - [src/curation/cli/compose.py](file:///D:/Project_github/image-curation-pipeline/.tmp/worktrees/af09/src/curation/cli/compose.py): Fixed F-062 (`s7_inputs_of` eager `election=eager_s5_current(...)[1]`), F-003 (`decision_inputs(..., relations=_tree_relations(...))`), and F-055 (`Runners.tree_import`, `_import_tree_verdicts`, `_merge_tree_imports` wired in `_review("review-import")`).
   - [tests/concepts/test_s3t_graph.py](file:///D:/Project_github/image-curation-pipeline/.tmp/worktrees/af09/tests/concepts/test_s3t_graph.py): Updated 5 legacy assertions that expected `same` exclusion and added `test_contradictions_include_same_edges_of_all_contradiction_kinds_and_skip_unrelated_same`.
   - [tests/cli/test_decision_chain_wiring.py](file:///D:/Project_github/image-curation-pipeline/.tmp/worktrees/af09/tests/cli/test_decision_chain_wiring.py): Added reproduction and regression tests for F-062, F-003, and F-055.

2. **Result and evidence:**
   - `tests/concepts/test_s3t_graph.py` (unit): `15 passed, 1 error in 7.54s` (`SweepRefused` session teardown without `--basetemp`).
   - `tests/cli/test_decision_chain_wiring.py` (integration over `Storage`): `3 passed, 1 error in 59.05s` (`SweepRefused` session teardown without `--basetemp`).
   - Post-restoration rerun of `tests/concepts/test_s3t_graph.py tests/concepts/test_s3t_tags.py tests/concepts/test_s3t_review.py tests/cli/test_decision_chain_wiring.py tests/cli/test_curate_modes.py tests/cli/test_curate_tree_mode.py`: `106 passed, 1 error in 525.44s (0:08:45)` (`SweepRefused` teardown only). Note: `tests/profile/test_config_key_effect.py` was also run prior to final test-file cleanup (`task-159`, passing all non-graph tests; 124 passed before `test_s3t_graph.py` update).
   - **Targeted mutants (3/3 killed):**
     1. Mutant 1 (`src/curation/concepts/tree/graph.py` — omitted `same_in_class` from `LABEL_CONFLICT`): `tests/concepts/test_s3t_graph.py` -> `2 failed, 13 passed, 1 error in 2.52s` (killed), restored from backup.
     2. Mutant 2 (`src/curation/cli/compose.py` — reverted `s7_inputs_of` eager `election` to `None`): `tests/cli/test_decision_chain_wiring.py` -> `1 failed, 2 passed, 1 error in 55.67s` (`DID NOT RAISE RouterInputError`; killed), restored.
     3. Mutant 3 (`src/curation/cli/compose.py` — set `relations=None` in `decision_inputs`): `tests/cli/test_decision_chain_wiring.py` -> `1 failed, 2 passed, 1 error in 50.33s` (`assert None is not None`; killed), restored.
   - `not_run`:
     - External repro scripts under `D:\Project_github\image-curation-pipeline\.tmp\auditv\` could not be read (`agy_guard: path outside the workspace`).
     - Static checks (`mypy`, `ruff`) and the remaining repository pytest suite were not run (outside the single allowed pytest command in `brief-001.md`).

3. **Important changes and reasons:**
   - `_tree_relations` returns `None` when no folder-mode source has a committed `STAGE_PAIRS` shard, preserving decision 136 (`RELATIONS_ABSENT`) and allowing `decide` profiles without a tree run or with tree sentinels.
   - `_import_tree_verdicts` runs `TreeInputs.build` only when a folder-mode source has `verdicts-*.parquet` files under `review/<run_id>/concept-tree/<slug>` or a committed `STAGE_VERDICTS` shard, keeping S8-only `review-import` runs unchanged.

4. **Problems, risks and remaining work:**
   - Backup artifacts under `.tmp/af09/` (`graph.py`, `compose_f062_f003.py.bak`) remain in `.tmp/af09/` per brief workflow; PM should run `mypy`, `ruff`, full pytest, and clean `.tmp/af09/` before committing.

5. **Current status:** READY_FOR_REVIEW
6. **What was already done:** Implemented fixes for F-003, F-062, F-054, F-055; added and ran reproduction/regression tests; killed 3/3 targeted mutants and restored original bytes; rerun verification passed (106 passed, expected teardown `SweepRefused`).
7. **What the next agent must do:** Run `mypy`, `ruff check`, full pytest suite with `--basetemp`, review diff across `compose.py`, `graph.py`, and tests, and optionally execute the external `.tmp/auditv/` repro scripts from the root repo.
8. **What must not be repeated:** Do not attempt to read `.tmp/auditv/` paths from inside the `af09` worktree (`agy_guard` blocks paths outside workspace).
9. **Lessons learned:** None (existing `Runners` seam and `eager_s5_current` reused without duplication).

## Fix round 1

1. **Root cause & fix (P2 — single-capture concept-tree verdict read & digest in S8):**
   - Previous `_tree_relations` in [src/curation/cli/compose.py](file:///D:/Project_github/image-curation-pipeline/.tmp/worktrees/af09/src/curation/cli/compose.py#L1000-L1060) read `STAGE_VERDICTS` three separate times (`effective_relations` -> `read_verdicts_checked` -> `store.read_state`), allowing a verdict commit between the read and digest construction to stamp the new `attempt_id` onto S8 rows built from the old verdict rows.
   - Added `_read_tree_verdicts(store, tree_inputs, src)` in [src/curation/cli/compose.py](file:///D:/Project_github/image-curation-pipeline/.tmp/worktrees/af09/src/curation/cli/compose.py#L1000-L1017) to read `STAGE_VERDICTS` once, load `FILE_VERDICTS` from that captured `ShardState`, validate `stage_hash` and `inputs_digest`, and return `(state, table)` (`(None, table)` when absent, stale, or empty).
   - Updated `source_relations` in `_tree_relations` ([src/curation/cli/compose.py](file:///D:/Project_github/image-curation-pipeline/.tmp/worktrees/af09/src/curation/cli/compose.py#L1044-L1058)) to merge `read_relations(store, chain)` with `[verdicts]` via `merge_decisions` and hash `"no verdicts" if v_state is None else v_state.attempt_id` from that single capture.
   - Added regression test `test_decision_inputs_verdict_commit_between_read_and_digest_f003` in [tests/cli/test_decision_chain_wiring.py](file:///D:/Project_github/image-curation-pipeline/.tmp/worktrees/af09/tests/cli/test_decision_chain_wiring.py#L600-L729), monkeypatching `store.read_table` to commit a `"child"` verdict right after S8 reads `"parent"` and asserting Run 1 hashes `v1` and Run 2 recomputes (`status == "done"`, not `"resumed"`).
2. **Configuration impact & audit:** No new configuration keys or schema changes; existing `STAGE_VERDICTS` validation and `"tree.relations.v1"` / `"no verdicts"` digest contract unchanged.
3. **Verification & `not_run`:**
   - **Wiring suite (fixed):** `tests/cli/test_decision_chain_wiring.py` -> `4 passed, 1 error in 91.77s (0:01:31)` (expected `SweepRefused` teardown without `--basetemp`).
   - **Pre-fix failure reproduction (restored two-read form):** `tests/cli/test_decision_chain_wiring.py -x --tb=short` -> `FAILED tests/cli/test_decision_chain_wiring.py::test_decision_inputs_verdict_commit_between_read_and_digest_f003` (`1 failed, 3 passed, 1 error in 88.45s (0:01:28)` on `assert rel1["crawl"].digest == expected_v1_digest`).
   - **Targeted mutants (3/3 killed, backup `.tmp/af09/compose.py.bak`):**
     1. Mutant 1 (`src/curation/cli/compose.py` — forced `"no verdicts"` in digest instead of `v_state.attempt_id`): `tests/cli/test_decision_chain_wiring.py -x --tb=short` -> `1 failed, 1 passed, 1 error in 44.87s` (killed on `assert rel_after.digest != rel_before.digest`).
     2. Mutant 2 (`src/curation/cli/compose.py` — re-read `store.read_state(STAGE_VERDICTS, ...)` after reading `FILE_VERDICTS` in `_read_tree_verdicts`): `tests/cli/test_decision_chain_wiring.py -x --tb=short` -> `1 failed, 3 passed, 1 error in 70.52s (0:01:10)` (killed on `test_decision_inputs_verdict_commit_between_read_and_digest_f003`).
     3. Mutant 3 (`src/curation/cli/compose.py` — omitted `[verdicts]` from `merge_decisions`): `tests/cli/test_decision_chain_wiring.py -x --tb=short` -> `1 failed, 1 passed, 1 error in 36.16s` (killed on `assert rel_after.decisions[(0, 1)] == Decision("unrelated", SOURCE_AGENT)`).
   - **Post-restoration rerun:** `tests/cli/test_decision_chain_wiring.py tests/concepts/test_s3t_graph.py` -> `19 passed, 1 error in 93.29s (0:01:33)` (expected `SweepRefused` teardown only).
   - **`not_run`:** `mypy`, `ruff`, `tests/profile/test_config_key_effect.py`, configs sweep, and digest-pin suites (PM-run after turn, outside the allowed pytest command in `brief-002.md`).

## Handoff

- **Current status:** READY_FOR_REVIEW
- **What was already done:** Implemented single-capture `_read_tree_verdicts` + `merge_decisions` wiring in `src/curation/cli/compose.py`, added `test_decision_inputs_verdict_commit_between_read_and_digest_f003` in `tests/cli/test_decision_chain_wiring.py`, confirmed pre-fix failure on the two-read form (`1 failed, 3 passed, 1 error in 88.45s (0:01:28)`), killed 3/3 targeted mutants and restored `compose.py`, and passed `tests/cli/test_decision_chain_wiring.py` + `tests/concepts/test_s3t_graph.py` (`19 passed, 1 error in 93.29s (0:01:33)`).
- **What the next agent must do:** Run Codex re-review on the fix round 1 delta, `mypy`, `ruff`, `tests/profile/test_config_key_effect.py`, configs sweep, and digest-pin suites, and clean `.tmp/af09/` before integrating.
- **What must not be repeated:** Do not pass `NotificationTimeoutSeconds` or omit `WaitMsBeforeAsync` >= `3600000` or pass `::` nodeids to `run_command` under `agy_guard`, and do not read `.tmp/auditv/` paths outside the worktree.
