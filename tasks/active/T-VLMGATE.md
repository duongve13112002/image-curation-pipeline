# T-VLMGATE: cooperative stop at every VLM spend boundary and the request check before storage, in `route` S7 and `score` `concept_context`

## Brief header

- **Goal:** `route` S7 and `score` `concept_context` honour a cooperative stop at every boundary where new paid requests would be admitted, and refuse a bad wire setting before `Storage.open` (decision 466; R-006, R-031, R-040; decisions 456, 460).
- **Done check:** four gap tests (S7 stop, S7 request build, context stop, context request build) fail on `350ed367` and pass after; named existing S7 and context tests pass unchanged; targeted mutants 3-10; ruff, format, mypy (win32, linux) clean on changed files; importer suite green.
- **Scope:** `src/curation/vlm/stage.py`, `src/curation/concepts/context.py`, `src/curation/cli/compose.py`, new tests, `docs/execution.md` (stop text), this file.
- **Out of scope:** `aesthetic/vlm_stage.py` (audit and report only), client internals, profile keys.
- **Output:** reply under 10 lines; full report here. **Step budget:** about 70 tool calls. **Run limit:** CPU only; no network, GPU, server, model or paid call. **Trivial:** no.

## Step 0

### Class re-audit on the bytes of `350ed367`

| # | Boundary (admits paid requests) | file:line on `350ed367` | Cancellation check |
| --- | --- | --- | --- |
| V1 | S7: the feeder yields the next request into the dispatcher (initial fill and every refill) | `vlm/stage.py:968-996` (`_Feeder.__iter__`), pulled by `Dispatch._fill` `vlm/client.py:1195-1205` | none |
| V2 | S7: the next `Dispatch.__next__` submits buffered requests to free slots (`_fill` -> `_submit`, `client.py:1196`) before it pulls | `vlm/stage.py:1073-1075` (`_Run.ask` loop) | none; the client never reads the stop (T-023 T6) |
| V3 | S7 owned client and its dry build | `vlm/stage.py:799-800`, after `Storage.open` `cli/compose.py:530`; `_route` `cli/compose.py:722-760` builds `StageSettings` only | no composition check |
| C1 | context: the next block of a source (`_run_source` block loop) | `concepts/context.py:574-595` | none |
| C2 | context: a later wave of a block (`_block_rows` wave loop: waiting requests past `room`, re-asks) | `concepts/context.py:672-682` | none |
| C3 | context: the next source | `concepts/context.py:534-540` | none; covered once C1 is checked (a source spends only through its blocks) |
| C4 | context client and its dry build | `cli/compose.py:124` (`run_context_stage`), inside the step; `ctx_vlm` at `cli/compose.py:615` | no composition check |
| A1 | the aesthetic VLM stage (`run_from_profile`, runner `run_aesthetic_vlm_stage`) | `aesthetic/vlm_stage.py:289` | client built in stage after storage opens: same pattern; outside decision 466, reported only |

Reproductions (to be run as tests first): V1/V2 with `cancel.scope()` and `cancel.request()` from the double's first reply: the dispatcher keeps submitting buffered and pulling new requests; V3/C4: a ready `route` (or `score` with `create_context.enabled`) profile with `vlm.backends.main.extra_body: {model: x}` opens storage, then exits 3; C1/C2: a stop after the first block (or wave) still sends the next.

### Unknowns and failure modes

1. A `Cancelled` raised inside the feeder generator travels `Dispatch._fill` -> `__next__` -> `_Run.ask`, whose `except BaseException` drains in-flight and commits (`_salvage`): source-verified, no new path needed.
2. `check_requests` at `_route` composition could refuse profiles existing route tests use (they run with doubles and never built a client): the importer suite shows it.
3. A stop after a paid context wave must keep that wave's answers: the block commits first, then `Cancelled` (as a budget stop with paid answers does).
4. Bit-identity without a stop: every added check is a no-op read when nothing is recorded.

### Questions (none blocking; proposed answers applied)

1. Does a stop mid-block in `concept_context` commit the paid rows? Proposed: yes, the block commits its paid answers (unsettled rows wait, as with the budget stop), then `Cancelled` leaves the stage.

### Plan

1. Gap tests first (S7 stop x2 boundaries, S7 request build, context stop x2 boundaries, context request build); run on `350ed367` bytes: must fail.
2. Fixes: `cancel.check` at V1 (feeder before each yield), V2 (after each outcome in `_Run.ask`), C1 (block loop head), C2 (before each later wave; paid wave: commit then raise); `check_requests` in `_route` and in `_score` when `ctx_vlm` is built.
3. Gap tests pass; named existing tests pass unchanged; mutants; lint, format, mypy.
4. Importer suite through `test_slot.py`; docs `execution.md` line on stages without a safe point; audit and handoff.

### Configuration impact

None changes: no profile key is added, removed or read differently. The checks read the cancellation token (runtime state, not configuration). `check_requests` reads the already validated `vlm.*` settings (`vlm.backends.*`, `vlm.roles.*`, their `extra_body`, `output.schema_id`) that the client already checked at construction; only the time of the check moves (before `Storage.open`).

## Steps

- Step 1 (gap tests first): `tests/vlm/test_vlmgate_stop.py` (V1, V2), `tests/concepts/test_ctxgen_stop.py` (C1 after a block, C1 before the first block, C2), `tests/cli/test_vlm_request_gate.py` (V3 `route`, C4 `score`). On `350ed367` src: 6 failed (the C1-before test was added with the fix, see mutant M3). Next: fixes.
- Step 2 (fixes): `cancel.check` at V1 (`_Feeder.__iter__` before each yield), V2 (`_Run.ask` after each outcome), C1 (block loop head, `_run_source`), C2 (before each later wave in `_block_rows`; a paid wave breaks to commit, then the check after `commit_shard` raises); `check_requests` in `_route` and `_score` (when `create_context` is enabled). All 7 gap tests pass. Next: lint, existing tests, mutants.
- Step 3 (lint, mutants): ruff, format, mypy win32 and linux clean; 8 mutants all KILLED (table below); the compose harness first gave a false kill (identity copy failed under a whole-module exec), fixed by a function swap whose identity control passes. Next: importer suite, docs.
- Step 4 (docs, suite): `docs/execution.md` safe-point list and the "without a safe point" line corrected; importer suite run (result below).

### Checks (`.venv` of the main checkout, Python 3.12.10; `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` = worktree `src`, import origin asserted; `TEMP`/`TMP` and basetemp under the worktree `.tmp/`; free RAM 14.6 GB, commit 22.2 GB; every pytest through `test_slot.py`, `-n 2`)

- ruff check: `All checks passed!`; `ruff format --check`: `6 files already formatted`; mypy (win32) and `--platform linux` on the three src files: `Success: no issues found in 3 source files` each.
- Gap tests on `350ed367` src: 6 failed (`DID NOT RAISE Cancelled` x4, `(4, [1], ...) != (1, [], [])` and the route analogue); after: 7 passed.
- Importer suite (`.tmp/vlmgate/importers.sh`, basetemp `.tmp/i`): `tests/vlm tests/concepts tests/cli` plus 58 test files outside them that import `curation.vlm`, `curation.cli` or `curation.concepts`, or a helper module that does (`s8_helpers`, `silver_helpers`, `s6_helpers`): **3418 passed, 5 skipped, 0 failed**, 2 warnings, 18 min. Log `.tmp/vlmgate/imp.log`.
- Unchanged existing tests inside it (the no-stop bit-identity evidence): `tests/vlm/test_resopt_vlm.py::test_resopt_the_stream_writes_the_serial_path_tables_and_answers`, `tests/vlm/test_s7s_stage.py`, `tests/vlm/test_s7s_resume.py`, `tests/concepts/test_ctxgen_stage.py::test_targets_get_a_generated_text_s3_reads_it_and_a_rerun_sends_nothing`, `::test_an_unserializable_answer_is_reasked_then_the_folder_name_with_a_reason` (exercises the later-wave check with no stop), `tests/concepts/test_ctxgen_cli_e2e.py::test_generate_rerun_recompute_export_and_in_place_through_the_command`, `tests/cli/test_route_population.py` (route composition now runs `check_requests`).
- Not run: the configs sweep and `tests/profile/test_config_key_effect.py` (no `configs/` key changed); digest-pin suites outside the importer set (no pinned digest input changed); Linux execution (mypy `--platform linux` only); the C1 stop-before-run test on the base (added with the fix; mutant M3 shows it needs the block-head check); live runs (out of scope).

## Completion report

- **Work completed:** decision 466 for `route` S7 and `score` `concept_context`: cooperative stop at every spend boundary through the shared `cancel.check`; the client's pure `check_requests` at composition before `Storage.open`. No new flag, checker or profile key.
- **Result and evidence:** 7 new tests (6 fail on `350ed367` src, all 7 pass after); 8 targeted mutants killed; named unchanged tests pass (below).
- **Important changes and reasons:**
  - `src/curation/vlm/stage.py`: `cancel.check` in `_Feeder.__iter__` before each yield (V1: a stop during the reads of the initial fill or a refill admits no request) and in `_Run.ask` after each outcome (V2: the next `Dispatch.__next__` would send the buffered requests to free slots before it pulls). `Cancelled` takes the existing interrupt path: `_salvage` drains the requests in flight and commits their answers, `feeder.close()`, the owned client closes in `run_adjudication`'s `finally`; the step wrapper (`compose._stage_result`) reports `failed: interrupted`. The client still never reads the stop (T-023 T6).
  - `src/curation/concepts/context.py`: `cancel.check` at the block loop head (C1, admits the first wave of every block) and after `commit_shard` (a stop that withheld a later wave leaves once the paid rows are committed); in `_block_rows` a check before every later wave (C2): with paid answers it breaks so the block commits them (the unsettled rows wait, as a budget stop does), with nothing paid it raises.
  - `src/curation/cli/compose.py`: `check_requests(stage.vlm)` in `_route`, `check_requests(ctx_vlm)` in `_score` when `create_context` is enabled, both before `Storage.open`, as `_tree` does; key files, ledger and transport stay with the run's client.
  - `docs/execution.md`: the safe-point list names S3 `concept_context` and S7; the "stage without a safe point" line no longer lists them.
- **Problems, risks and remaining work:** A1 (below) is the same build-in-stage gap, outside decision 466. A stop recorded during the last outcome of S7 or the last block of `concept_context` still makes the step `failed: interrupted` although all work finished (the shared cutoff semantics of `cancel`, same as `tree`).

### Mutants (scratch copies under `.tmp/vlmgate/mut/`, exec plugin `.tmp/vlmgate/mutplug.py`)

| ID | Mutation | Tests | Result |
| --- | --- | --- | --- |
| M1 | no feeder check (V1) | `tests/vlm/test_vlmgate_stop.py` | KILLED (1 failed) |
| M2 | no check after an outcome (V2) | same | KILLED (1 failed) |
| M3 | no block-head check (C1) | `tests/concepts/test_ctxgen_stop.py` | KILLED (1 failed: the stop-before test) |
| M4 | no check after `commit_shard` | same | KILLED (1 failed: C2) |
| M5 | no later-wave check (`if False`) | same | KILLED (1 failed) |
| M6 | later-wave check always raises (paid answers dropped) | same | KILLED (1 failed) |
| M7 | `_route` skips `check_requests` | `tests/cli/test_vlm_request_gate.py` | KILLED (1 failed, 1 passed) |
| M8 | `_score` skips `check_requests` | same | KILLED (1 failed, 1 passed) |

Harness identity controls (unmutated copies): stage 2 passed, context 3 passed (whole-module exec), compose 2 passed (function swap `_route,_score`; the whole-module exec of compose failed its identity control, so its first M7/M8 kills were discarded).

### A1: `aesthetic/vlm_stage.py` (audited, not changed, outside decision 466)

`run_from_profile` (`src/curation/aesthetic/vlm_stage.py:264-300`) builds `VlmSettings` and the client (`:289`, `VlmClient(vlm, store)`, which runs `_checked`) inside the stage, after `Storage.open`; the composition step `run_aesthetic_vlm_stage` (`cli/compose.py:113-116`) calls no `check_requests`. Reproduction (source-verified, not executed): a profile with `aesthetic.enabled: true`, `aesthetic.source: vlm` and `vlm.backends.<its backend>.extra_body: {model: x}` passes composition, opens storage and fails in the stage (exit 3, not 1). Its request loop was not audited for cancellation.

### Research evidence

| Question | Source | Read | Finding | Class |
| --- | --- | --- | --- | --- |
| The shared stop primitive | `src/curation/cancel.py:195-272` (`requested`, `request`, `check`, `Cancelled(KeyboardInterrupt)`) | raw | `check` raises `Cancelled` when a press or `request` is recorded; no-op otherwise | source-verified |
| How a step reports `Cancelled` | `src/curation/cli/compose.py:302-309` (`_stage_result`) | raw | `KeyboardInterrupt` -> `oc.interrupted(step, exc, INTERRUPTED)`, `stopped` | source-verified |
| Where S7 admits and sends | `src/curation/vlm/client.py:1157-1255` (`Dispatch.__next__`, `_fill`, `_submit`) | raw | the dispatcher pulls the feeder in the caller's thread; `_fill` first submits buffered requests to free slots, then pulls; `stop()` drops the buffer, `drain()` waits for in-flight | source-verified |
| S7 interrupt path | `src/curation/vlm/stage.py` `_Run.ask`, `_salvage`, `run_adjudication` `finally` | raw | any `BaseException` in the loop drains and commits in-flight answers, then the feeder and the owned client close | source-verified |
| Pure request checks | `src/curation/vlm/client.py:117-202` (`check_requests`, `_checked`, `_dry_build`) | raw | adapters, schemas (read under `project_root`), exact dry build; no storage, transport or key file | source-verified |
| Model of the change | `src/curation/concepts/tree/run.py:242-245, 538`, `compose._tree`, `tests/concepts/test_s3t_cli_stage.py`, `tests/cli/test_curate_tree_mode.py:124-145` | raw | the T-023 F1/F2 patterns reused | source-verified |
| VLM verifier rules | `docs/rules/VLM_VERIFIER_RULES.md` | grep | no rule on stops or composition checks; nothing conflicts | source-verified |

No external library API is newly relied on.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
| --- | --- | --- | --- | --- | --- |
| Request checks before `Storage.open` (`route`, `score` with context) | `vlm.backends.*` (`extra_body`, `provider`, `accepted_image_formats`), `vlm.roles.*` (`output.schema_id`, `image.transport`, `mode`) | existing `VlmSettings.from_config` + `check_requests` (unchanged code, earlier call) | `configs/` smoke profile (unchanged) | refusal: `test_a_refused_wire_setting_exits_1_before_storage_opens[route|score]` (exit 1, 0 opens); valid control in the same test (1 open); override coverage unchanged (`tests/vlm`) | configurable (no new value) |
| `concept_context` gate is conditional | `input.folder_mode.create_context.enabled` | existing | smoke profile | the `score` case sets it true; existing `test_ctxgen_cli_e2e.py` disabled case unchanged | configurable (no new value) |
| Safe-point labels `f"{STAGE} request"`, `f"{STAGE} dispatch"`, `f"{STAGE_CONTEXT} {shard}"`, `f"{STAGE_CONTEXT} wave"` | none | n/a | n/a | n/a | protocol-bound (diagnostic text of `Cancelled`) |
| `waves` counter | none | n/a | n/a | M5 | protocol-bound (loop state, not a setting) |

No profile key added, removed or read differently: the configs sweep and `tests/profile/test_config_key_effect.py` are not required (no `configs/` key changed); no pinned digest input changed.

## Handoff

- **Current status:** built and checked in worktree `vlmgate` (base `350ed367`), not committed.
- **What was already done:** class re-audit (Step 0); 7 gap tests, 6 failing on the base; fixes in `vlm/stage.py`, `concepts/context.py`, `cli/compose.py`; `docs/execution.md`; 8 mutants killed; lint, format, mypy clean; importer suite (below).
- **What the next agent must do:** review the delta (`git diff 350ed367 -- src docs tests`); the PM decides whether A1 (`aesthetic/vlm_stage.py:289`) becomes a task.
- **What must not be repeated:** the importer suite on the same bytes; the whole-module exec harness for `compose` (it fails its identity control: use the function swap).

## Fix round 1 (Codex review FAIL on `7be28989`: F1, F2)

### Step 0: class audit (S31), on the bytes of `7be28989`

(a) Work between the last cancellation check and the first send of a wave or request:

| # | Stage | Last check | Work before the send | Send | Member? |
| --- | --- | --- | --- | --- | --- |
| A1 | `concept_context` first wave | block head `concepts/context.py:579` | `_block_rows` builds every request, reading its images (`_request` `:670` -> `:765`, storage reads) | `client.run` `:700` (the wave check `:680-685` skips wave 1) | **yes (F1)** |
| A2 | `concept_context` later wave | wave check `:685` | `budget.room()`, slicing (memory) | `:700` | no |
| A3 | S7 request admission | feeder `vlm/stage.py:993`, before each yield | `_take` (buffer), `_submit` (memory) | `Dispatch._submit` `vlm/client.py:1252` | no |
| A4 | S7 buffered request at the next pull | after each outcome `vlm/stage.py:1083` | none (`__next__` -> `_fill` -> `_submit`); within one `__next__` every `wait` return yields an outcome first (`_finish` appends, `client.py:1269`) | `client.py:1252` | no |
| A5 | `tree` proof request | `tree/run.py:538` | prompt build (memory) | `:539` | no |
| A6 | `tree` the rest of a block after its proof | proof check `:538` (before the proof request) | the proof request's whole round trip (`_prove`, network) | `client.run` `:441` | **yes**: a stop recorded while the proof is answered still sends the other `pair_block - 1` pairs (T-023 rated it "the block in flight, by design"; under this class rule it is a separate wave) |
| A7 | `tree` a block whose proof is already answered | block head `:245` | prompt build (memory) | `:441` | no (covered by the A6 fix too) |

(b) Paths that return a successful outcome without passing a safe point while a stop may be recorded:

| # | Stage | Path | Member? |
| --- | --- | --- | --- |
| B1 | S7 | no leaders (empty queue, or every chunk resumed or answered) `vlm/stage.py:1070`; a dispatch with zero outcomes (every read failed); a stop recorded after the last outcome's check (`_commit`, `_write_ready`) | **yes (F2)** |
| B2 | `concept_context` | no source, no target, every block resumed, a `_Stop` return (nothing paid) then `return report` `concepts/context.py:543`; a stop during the last block's final wave | **yes** (same class as F2; the post-commit check `:609` covers only a committed block) |
| B3 | `tree` | `run_concept_tree` `return report` `tree/run.py:182` after: every block done, a single-concept source (`:198-200`), a `_Stop`, or a stop recorded during the last block's `client.run` followed by `_contradictions_and_review` | **yes** |

### Plan

1. Regression tests first (in-process transport double, no sockets): F1 (stop from the first image preparation: 0 sends, 1 close, interrupted outcome), F2 (empty S7 queue, stop from the routing read: `failed: interrupted`, 0 sends, 1 close), B2 (context, no target), A6 (tree, stop while the proof is answered), B3 (tree, stop during the last block); show them failing on `7be28989`.
2. Fixes, `cancel.check` only: A1 the wave check on every wave (the `waves` counter goes; the paid branch stays); B1 a final check in `run_adjudication` after the owned client closes; B2 a final check in `run_concept_context` (the post-commit check `:609` then is redundant and goes); A6 a check right before the block's `client.run` in `_label_block`; B3 a final check in `run_concept_tree`.
3. Mutants, lint, format, mypy; tests of the importers of the changed modules; `docs/execution.md:66`; audit and handoff.

No configuration impact: no profile key added, removed or read differently.

### Steps (fix round 1)

- Step 1 (regressions first, in-process transport double `tests/vlm/inproc_transport.py`: no socket; it patches the `Transport` name `VlmClient.__init__` resolves, so stage-owned clients use it): F2 in `tests/vlm/test_vlmgate_stop.py`; F1, B2, A6, B3 in `tests/concepts/test_vlmgate_fix1.py`. On `7be28989` src: **5 failed** (F1 `(2, [1]) != (0, [1])`; B2 outcome `resumed`; A6 `(5, [1]) != (1, [1])`; B3 first form `DID NOT RAISE`; F2 outcome `done`). Next: fixes.
- Step 2 (fixes, `cancel.check` only): `context._block_rows` checks immediately before every wave, the first included (the `waves` counter is gone; the paid branch breaks so the block commits); `run_concept_context` checks before it returns, so the post-commit check is redundant and removed (a paid-wave break now leaves at the next block head or at the return check); `run_adjudication` checks before it returns, after the owned client closed; tree `_label_block` checks right before the block's `client.run`, and `run_concept_tree` before it returns. Module docstring of `tree/run.py` and `docs/execution.md:66` updated. 19 tests of the stop files and `test_s3t_cli_stage.py` pass.
- Step 3 (mutants): the first B3 form (stop in `_contradictions_and_review`) did not isolate the return check: the review writer path passes another safe point (`teardown.py:650`, seen by the probe `.tmp/vlmgate/probeplug.py`). Rewritten to the every-block-done rerun (stop from `_ensure_pairs`): passes on the fix, fails on `7be28989`'s `run_concept_tree` (function swap) and under N5. The harness also missed the package re-export `curation.concepts.tree.run_concept_tree`; fixed (every loaded `curation` module's re-export is repointed), then every mutant rerun.

### Mutants (fix round 1; harness `.tmp/vlmgate/mutplug.py`, identity control M0t: unmutated `tree/run.py`, 4 passed)

| ID | Mutation | Tests | Result |
| --- | --- | --- | --- |
| N1 | S7 return check removed | `tests/vlm/test_vlmgate_stop.py` | KILLED (1 failed: F2) |
| N2 | context wave check removed (`pass`) | `tests/concepts/test_vlmgate_fix1.py` | KILLED (1 failed: F1) |
| N3 | context return check removed | same | KILLED (1 failed: B2) |
| N4 | tree block-wave check removed | same | KILLED (1 failed: A6) |
| N5 | tree return check removed | same | KILLED (1 failed: B3) |
| N6 | context wave check always raises (paid answers dropped) | `tests/concepts/test_ctxgen_stop.py` | KILLED (1 failed: C2) |
| N7 | context block-head check removed | same | KILLED (1 failed: images prepared after a stop) |

The T-023 tree block-head check (`tree/run.py:249`) is kept unchanged: with the new block-wave check it no longer decides any send (it still avoids the re-ask plan and prompt work of a block), so a mutant of it would survive; not mutated (not a changed line).

### Checks (fix round 1)

- ruff check on the 3 src and 4 test files: `All checks passed!`; `ruff format --check`: `7 files already formatted`; mypy win32 and `--platform linux` on `vlm/stage.py`, `concepts/context.py`, `concepts/tree/run.py`: `Success: no issues found in 3 source files` each.
- Importer tests of the modules this round changed (`.tmp/vlmgate/importers1.sh`: 32 test files importing `curation.vlm.stage`, `curation.concepts.context`, `curation.concepts.tree` or the stop-test helpers; free RAM 14.4 GB, commit 22.3 GB): **719 passed, 0 failed**, 7 min 50 s (log `.tmp/vlmgate/imp1.log`). Unchanged tests inside it as no-stop evidence: `tests/vlm/test_resopt_vlm.py`, `tests/vlm/test_s7s_stage.py`, `tests/concepts/test_ctxgen_stage.py`, `tests/concepts/test_ctxgen_cli_e2e.py`, `tests/concepts/test_s3t_cli_stage.py`.
- Not run: the broad importer suite (unchanged bytes outside these modules, per brief); configs sweep and `test_config_key_effect.py` (no `configs/` key changed); digest-pin suites outside the set (no pinned digest input changed); Linux execution; live runs.

### Configuration audit (fix round 1)

No row changes: the added checks read the cancellation token only; the safe-point labels `f"{STAGE} summary"`, `f"{STAGE_CONTEXT} report"`, `f"{STAGE_RELATIONS} block"`, `f"{STAGE_RELATIONS} report"` are protocol-bound diagnostic text; the `waves` counter is gone. No profile key added, removed or read differently.

### Behaviour notes

- A tree stop recorded while the proof request is answered leaves the block uncommitted: the rerun pays that one proof request again (the tree's existing rule for a stopped block, module docstring "the calls already paid for that block are paid again on the rerun"). The alternative, sending the other `pair_block - 1` pairs after the stop, spends more; this reverses T-023's "T4 by design" rating under the class rule of this round (PM to confirm).
- A stop recorded after a stage's last request still makes that step `failed: interrupted` (the return checks), as for every other stage with a safe point.

### Handoff (fix round 1)

- **Current status:** F1, F2 and class members B2, A6, B3 fixed in worktree `vlmgate` (head `7be28989` plus uncommitted changes), not committed.
- **What was already done:** class audit; 5 regressions failing on `7be28989` and passing after; 7 mutants killed; lint, format, mypy clean; importer tests of the changed modules; `docs/execution.md:66`.
- **What the next agent must do:** re-review the delta only (`git diff 7be28989 -- src docs tests`); confirm the A6 tree change (decision 460 scope).
- **What must not be repeated:** the broad importer suite on unchanged bytes; mutant harnesses that do not repoint package re-exports (check an identity control and a known kill first).

## Fix round 2 (Codex re-review FAIL on `3689bd1b`: F3, F4)

### Step 0: class audit (S31), on the bytes of `3689bd1b`

(a) Where a VLM step's successful outcome is built, relative to its last safe point and its owned client's close:

| # | Step | Last stage check | Owned client closes | Outcome built | Member? |
| --- | --- | --- | --- | --- | --- |
| W1 | S7 `route` | `vlm/stage.py:857` (after the close) | `vlm/stage.py:845-846` (`run_adjudication`'s `finally`) | `cli/compose.py:762` (`oc.from_adjudication`), then `_guarded` `:473` | narrow: a stop after `:857` (summary build, projection) still yields `done` |
| W2 | S3 `concept_context` | `concepts/context.py:545` | after it: `cli/compose.py:127-128` (`run_context_stage`) | `cli/compose.py:640` (`oc.from_context`), then `:473` | **yes (F3)** |
| W3 | S3 `concept_tree` | `concepts/tree/run.py:185` | after it: `cli/compose.py:139-140` (`run_tree_stage`) | `cli/compose.py:995` (`oc.from_tree`), then `:473` | **yes (F3)** |
| W4 | S9 `aesthetic_vlm` (report only) | none read for this audit | inside `aesthetic/vlm_stage.py` (`:289` builds it) | `cli/compose.py:862-864`, then `:473` | yes (no step-level check) |
| R1 | `run_steps` | `cli/compose.py:272` reads `cancel.requested()` only before a wave | n/a | never: it stores what `_stage_result` returns | after the last wave nothing reads the stop: a stop recorded in the last wave whose steps return `done` ends the run as a success |
| R2 | `cli/outcome.py` `from_context`, `from_tree`, `from_adjudication` | none | n/a | pure projections of a returned report | not the owner (no stop read) |

The one place every step's outcome is built is `_guarded` (`cli/compose.py:467-497`), called by `_stage_result` (`:306`) on the step's body thread, after `step.run()` (which includes the owned client's `finally: close` and the store lease, `:539-541`) returned.

(b) Planning of a further source or block after the last block of a source:

| # | Stage | Interval | Member? |
| --- | --- | --- | --- |
| P1 | `concept_context` | after the last block's `commit_shard` (`concepts/context.py:602`) `_run_source` returns; the next source's `plan_source` (`:540`, storage reads) runs before any check (the block head `:582` is after it); a planning error replaces the stop | **yes (F4)** |
| P2 | `tree` | after the last block commit (`tree/run.py:261`) and the source's review step, the next source's `_run_source` runs `_ensure_pairs` (`:199`, reads, may commit a pairs shard), `read_listed_table` (`:230`), `_reask_plan` (`:244`) before the block head check `:249` (`locate` of every source runs up front, `:172`) | **yes (same class)** |
| P3 | S7 | every chunk is planned (`vlm/stage.py:814-842`) before `run.ask` (`:843`); nothing is planned after a send | no |

### Plan

1. Regression tests first: F3 context and tree (stop recorded in the transport's close, after a complete first run: `failed: interrupted`, 1 close), F4 (two sources, stop from the first source's reply, the second's planning raises `OSError`: first block committed, only `main` entered planning, `failed: interrupted`), P2 (tree, two sources, stop during the first source's last block: the second source's pairs never built), the run-level case of R1 (one step returning `done` with a stop recorded in it). Show them failing on the complete `3689bd1b` modules.
2. The step-level rule in `_guarded`: after `step.run()` returned, when its outcomes claim success (`done` or `resumed`) and none failed, `cancel.check(f"{step.name} outcome")`; `Cancelled` then takes the existing interrupt path of `_stage_result` (`oc.interrupted`). A returned failure or a raised exception keeps its own outcome. The stage-level return checks stay for direct callers.
3. F4 and P2: the safe point moves to where a source is admitted: `cancel.check` at the head of the source loops (`context.py:535`, `tree/run.py:177`), before any planning of that source. Deviation from the brief's "restore the post-commit check": with the source-head check, the post-commit check decides nothing (after a commit the next action is either the next block head, the next source head or the report check, each a check), so its mutant would survive; the source-head check also covers a stop recorded after the commit, which the post-commit check does not (PM to confirm).
4. Mutants, lint, format, mypy; `tests/cli/` and the importers of the changed modules; `docs/execution.md` one sentence; audit and handoff.

No configuration impact: no profile key is added, removed or read differently; the check reads the cancellation token only.

### Steps (fix round 2)

- Step 1 (regressions first): `tests/concepts/test_vlmgate_fix2.py` (R1 x2 statuses, failure-kept control, no-stop control, F3 context, F3 tree, F4 context, P2 tree); socket-free plugin `.tmp/vlmgate/nosock.py` (bind, connect, `getaddrinfo`, `sendto`, `socketpair` refused; `waits._ask_socket` given the test-only positive answer). The old-revision run uses a full copy of the unchanged `src` (4.6 MB, `.tmp/vlmgate/old/src`, `git diff --quiet 3689bd1b -- src` true when copied) through the normal import names (origin asserted). A first attempt was killed while queued on the shared slot (limit 1, held by another session); its two queued processes were stopped by PID. Next: fixes.
- Step 2 (fixes): the rule in `compose._guarded` (check after `step.run()` when an outcome is `done`/`resumed` and none failed); source-head checks in `context.run_concept_context` and `tree.run_concept_tree`; `docs/execution.md:66`. Next: old run result, new run, mutants.
- Step 3 (old versus new): a first "old" run was invalid: `pyproject.toml:75` (`pythonpath = ["src"]`) makes pytest prepend the worktree `src`, so it ran the new code (its one failure was the F4 test's own rerun hitting the injected `OSError`; the test now injects it only while a stop is recorded and its rerun runs in a fresh scope). Rerun with `-o pythonpath=<old src>`, origin printed inside pytest by the plugin (`.tmp/vlmgate/old/src/curation/__init__.py`): **6 failed, 6 passed** (R1 `done` and `resumed` returned `done`/`resumed`; F3 context and tree `done`; F4 and P2 `OSError: test: second source storage read failed`; the two controls and the 4 round-1 tests passed). New `src`: **12 passed**. Next: mutants, importer suite.
- Step 4 (scope correction): the first importer run (rule applied to every step) gave **610 passed, 2 failed**: `tests/cli/test_curate_cancel.py::test_j1_a_press_recorded_while_the_supervisor_is_held_counts_at_the_result_cutoff` and `tests/cli/test_curate_fup3.py::test_the_first_ctrl_c_in_a_parallel_wave_waits_for_the_stages_then_stops_with_a_failed_outcome` (`S3 concepts`, `S5 flags` became `interrupted`): non-VLM steps keep the documented run-level rule (`docs/execution.md:70`). The rule is now limited to the VLM steps, still decided in `_guarded` only, membership in one protocol-bound set `compose.VLM_STEPS` = {`VLM_STEP` ("S7 vlm", the existing label now named), `CONTEXT_STEP`, `TREE_STEP`}. Tests: R1 parametrized over the three names and both statuses, a non-VLM control, a mixed `done`+`failed` case (added after mutant K2 survived the first pass).
- Step 5 (final bytes, `.tmp/vlmgate/final2.sh`, log `final2.out`): static checks clean; old 10 failed / 7 passed, new 17 passed; mutants K0-K8 below; importer suite below.

### Final regression evidence (fix round 2)

| Test (`tests/concepts/test_vlmgate_fix2.py`) | Old modules (`3689bd1b`, full `src` copy, origin printed in pytest) | New |
| --- | --- | --- |
| `test_a_vlm_step_that_returns_success_after_a_stop_is_the_interruption` x6 (S7, context, tree x `done`, `resumed`) | 6 FAILED (outcome `done`/`resumed`) | pass |
| `test_context_a_stop_during_the_owned_client_close_is_the_interruption` (F3) | FAILED (`done`) | pass: 2 sends, 1 close, `failed: interrupted`; rerun 0 sends, `resumed` |
| `test_tree_a_stop_during_the_owned_client_close_is_the_interruption` (F3) | FAILED (`done`) | pass: 1 close; rerun 0 sends |
| `test_context_a_stop_in_the_last_block_of_a_source_plans_no_further_source` (F4) | FAILED (`OSError: test: second source storage read failed`) | pass: planning entered `["main"]` only, 2 sends, 1 close, `failed: interrupted`; rerun sends only the second source's 2 |
| `test_tree_a_stop_after_the_first_source_plans_no_further_source` (P2) | FAILED (same `OSError`) | pass: `_ensure_pairs` entered `["main"]` only |
| controls: non-VLM step keeps `done`; failure returned, mixed or raised keeps its outcome | pass | pass |

Socket-free: `.tmp/vlmgate/nosock.py` refuses bind, connect, `connect_ex`, `sendto`, `getaddrinfo`, `socketpair`; `curation.profile.waits._ask_socket` gets the test-only positive answer (the Windows loopback `socketpair` probe); the transport is the in-process double.

### Mutants (fix round 2; full-`src` scratch copy `.tmp/vlmgate/m/src`, driver `.tmp/vlmgate/mutants2.py`)

| ID | Mutation | Result |
| --- | --- | --- |
| K0 | identity control | 13 passed |
| K1 | `_guarded` check removed | KILLED (8 failed) |
| K2 | the "none failed" exclusion dropped | KILLED (1 failed: mixed case) |
| K3 | `resumed` not a success status | KILLED (3 failed) |
| K4 | check moved before `step.run()` | KILLED (8 failed) |
| K5 | context source-head check removed | KILLED (1 failed: F4) |
| K6 | tree source-head check removed | KILLED (1 failed: P2) |
| K7 | membership condition dropped (every step) | KILLED (1 failed: non-VLM control) |
| K8 | `TREE_STEP` removed from `VLM_STEPS` | KILLED (3 failed) |

### Deviation, behaviour notes (PM to confirm)

- **Post-commit check not restored** (brief item 2): the source-head checks (`concepts/context.py`, `concepts/tree/run.py`, before any planning of a source) are the safe point that decides "no source is planned after a stop"; after a block commit the next action is always a block-head, a source-head or the report check, so a restored post-commit check would decide nothing (its mutant would survive), and it would not cover a stop recorded just after the commit, which the source-head check does.
- **The rule is limited to VLM steps** (Step 4): applied to every step it broke two documented run-level behaviours. Non-VLM steps are unchanged.
- S7 has no "plan the next source after the last block" interval (P3): every chunk is planned before the first send.
- The stage-level return checks (`vlm/stage.py:857`, `context.py` report, `tree/run.py` report) stay for direct callers.
- S9 `aesthetic_vlm` (W4) is not in `VLM_STEPS` (outside decision 466; it has no safe point at all): noticed, not done.

### Configuration audit (fix round 2)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override and refusal test | Retained-literal class |
| --- | --- | --- | --- | --- | --- |
| Step-level stop rule membership `VLM_STEPS` | none (step identity) | n/a | n/a | K7, K8 | protocol-bound (the run-report labels of the steps that own a VLM client) |
| `VLM_STEP = "S7 vlm"` | none | n/a | n/a | existing route tests (label unchanged) | protocol-bound (existing report label, now named) |
| Safe-point labels `f"{step.name} outcome"`, `f"{STAGE_CONTEXT} {source.id}"`, `f"{STAGE_RELATIONS} {source.id}"` | none | n/a | n/a | n/a | protocol-bound (diagnostic text of `Cancelled`) |

No profile key added, removed or read differently: the configs sweep and `tests/profile/test_config_key_effect.py` are not required; no pinned digest input changed.

### Checks (fix round 2; `.venv` of the main checkout, Python 3.12.10, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `TEMP`/`TMP` and basetemps under the worktree `.tmp/`; every pytest through `test_slot.py`, `-n 2`, one at a time; free RAM 13.4 GB, commit 20.9 GB)

- `ruff check --no-cache` (3 src files and `test_vlmgate_fix2.py`): `All checks passed!`; `ruff format --check`: `4 files already formatted`; mypy win32 and `--platform linux` on `cli/compose.py`, `concepts/context.py`, `concepts/tree/run.py`: `Success: no issues found in 3 source files` each.
- Importer suite (normal fixtures, worktree `src`): the whole `tests/cli/` plus `test_vlmgate_fix2.py` and the 23 files outside `tests/cli/` that import a changed module, a `curation.cli` module or the stop-test helpers (`.tmp/vlmgate/imp2b.txt`): **625 passed, 1 skipped, 0 failed**, 7 min 28 s. No-stop evidence inside it (unchanged): `tests/concepts/test_ctxgen_stage.py`, `test_ctxgen_cli_e2e.py`, `test_s3t_cli_stage.py`, `tests/vlm/test_vlmgate_stop.py`, `tests/cli/test_route_population.py`, `tests/cli/test_curate_tree_mode.py`, and the two cancel tests of Step 4.
- Not run: the broad importer set of `curation.vlm` (`vlm/stage.py` unchanged this round); configs sweep and `test_config_key_effect.py` (no `configs/` key changed); digest-pin suites (no pinned digest input changed); Linux execution (mypy `--platform linux` only); live runs (out of scope).

### Handoff (fix round 2)

- **Current status:** F3, F4 and the tree member P2 fixed in worktree `vlmgate` (head `3689bd1b` plus uncommitted changes), not committed.
- **What was already done:** class audit (W1-W4, R1-R2, P1-P3); the step-level rule for VLM steps in `compose._guarded` (`VLM_STEPS`); source-head checks in `concept_context` and `tree`; `docs/execution.md:66`; 13 tests in `tests/concepts/test_vlmgate_fix2.py`, 10 failing on the complete `3689bd1b` modules; 8 mutants killed; lint, format, mypy clean; importer suite green.
- **What the next agent must do:** re-review the delta only (`git diff 3689bd1b -- src docs tests`); the PM confirms the two deviations (post-commit check replaced by the source-head check; rule limited to VLM steps) and whether S9 `aesthetic_vlm` joins `VLM_STEPS`.
- **What must not be repeated:** the importer suite on these bytes; an old-revision run without `-o pythonpath=<old src>` (`pyproject.toml:75` prepends the worktree `src`); applying the rule to every step (breaks the documented run-level rule).

## Fix round 3 (Codex re-review 2 FAIL on `559a796d`: F5, F6)

### Step 0: outcome and bookkeeping table (S31), on the bytes of `559a796d`

(a) Every outcome a VLM step (`compose.VLM_STEPS`) can produce:

| # | Outcome | Produced at | Round-2 rule (`compose.py:484-489`) | Required |
| --- | --- | --- | --- | --- |
| O1 | `done` | `outcome.py:292` (context), `:336` (tree), S7 `from_adjudication` after `:390` | checked | interrupted if a stop precedes the cutoff |
| O2 | `resumed` | same lines | checked | same |
| O3 | `not_run` (budget or backend stop, a normal partial return) | `outcome.py:283-287` (context), `:325-330` (tree), `:374-388` (S7, two branches) | **not checked (F5)** | same as O1 |
| O4 | `failed` returned (alone or with other outcomes) | stage projections; a returned list with one `failed` | excluded | kept |
| O5 | raised `Exception` | `compose.py:491-498` (`oc.failed`, or `unrenderable_line`) | n/a (the check is in the `try` body only) | kept |
| O6 | raised terminal (`KeyboardInterrupt`/`Cancelled`, `SystemExit`, a hidden terminal) | `compose.py:499-512` re-raise; `_stage_result` `:311-336` | n/a | kept (already the interrupt/exit path) |
| O7 | `skipped` | never returned by a VLM step body (only `run_steps` `:264`, `:283` writes it, outside `_guarded`) | n/a | treated as a non-failure if it ever appears |

(b) Every operation after `step.run()` returned, until completion is published:

| # | Operation | file:line | Before the round-2 check? |
| --- | --- | --- | --- |
| B1 | `Outcome.detached(value)` over the returned values | `compose.py:483` | before |
| B2 | the round-2 check `cancel.check(f"{step.name} outcome")` | `compose.py:489` | (the check) |
| B3 | timing sample `clock[step.name] = time.monotonic() - started` (`finally`) | `compose.py:514` | **after (F6)** |
| B4 | `tuple(...)`, `_StageResult(...)` | `compose.py:310` | after |
| B5 | `self.result = ...` (result stored) | `teardown.py:650` | after |
| B6 | `self._target = _spent` | `teardown.py:655` | after |
| B7 | **completion published**: `self.ended.set()`; from here `cancel.outstanding()` no longer lists the step (`cancel.py:317`) and `_run_wave` may read the record | `teardown.py:656` | after |
| B8 | `publications.notify_all()` | `teardown.py:657-658` | after |

### Plan (fix round 3)

1. Regression tests first (`tests/concepts/test_vlmgate_fix3.py`): F5 (context, two targets, `max_calls=1`, `block_folders=1`, stop recorded in the transport's close: `failed: interrupted`; resume with budget asks only the second target), F6 (context, stop recorded during the timing sample B3 while `outstanding()` still lists the step: `failed: interrupted`; resume 0 sends), the `not_run` case of R1 for the three names, the completed-wave control (a stop after the cutoff, before the next wave: `done` kept, next step `skipped: interrupted`, run `failed: interrupted`, resume 0 sends). Show F5/F6/R1-`not_run` failing on the complete `559a796d` modules (`.tmp/vlmgate/old/src`, `diff -rq` equal to `src` when copied).
2. Fix: move the check out of `_guarded` into `_stage_result`, after `_guarded` returned (B1, B3 done), as the last operation before B4-B7, the completion cutoff: for a `VLM_STEPS` step whose outcomes contain no `failed` (O1, O2, O3, O7), `cancel.check(f"{step.name} completion")`; `Cancelled` takes the existing `except KeyboardInterrupt` path (`oc.interrupted`, published). O4-O6 unchanged. The cutoff is the read of the recorder itself (`requested()`): a stop appended before the read is before the cutoff; one appended after it keeps the outcome and counts at the run level (`run_steps` wave gap `:276`, command `cancel.cutoff()`). B4-B6 are the result object and its storage; they hold no bookkeeping.
3. `docs/execution.md:66` exact rule; `_guarded` docstring and the `VLM_STEPS` comment; mutants, lint, format, mypy; `tests/cli/` and the importers; audit and handoff.

No configuration impact: no profile key is added, removed or read differently.

### Steps (fix round 3)

- Step 1 (regressions first): `tests/concepts/test_vlmgate_fix3.py` (7 tests). Old modules: `.tmp/vlmgate/old/src`, a full copy of the unchanged `src` at `559a796d` (`git diff --quiet 559a796d -- src` true, `diff -rq` equal, 4.6 MB), origin printed inside pytest by `nosock.py`: **5 failed, 2 passed** (F5 `not_run`, F6 `done`, R1-`not_run` x3; the non-VLM and completed-wave controls passed). Next: fix.
- Step 2 (fix): the check moved from `_guarded` to `_stage_result` (after `_guarded` returned: projection B1 and timing B3 done), condition "VLM step and no `failed`"; `_guarded` docstring, `VLM_STEPS` comment, `docs/execution.md:66`, fix2 docstring. New: fix1+fix2+fix3 **24 passed**; lint, format, mypy clean. Next: mutants L0-L6, final run, importers.
- Step 3 (final bytes, `.tmp/vlmgate/final3.sh`, log `final3.out`): static checks clean; old 5 failed / 2 passed on the final test bytes; mutants L0-L6 below; importer suite 632 passed. Scratch removed (`m3`, `old`, basetemps `o`, `m`, `i`, mypy cache: about 334 MB); small logs and scripts kept under `.tmp/vlmgate/`.

### Final regression evidence (fix round 3)

| Test (`tests/concepts/test_vlmgate_fix3.py`) | Old modules (`559a796d`, full `src` copy, origin printed in pytest) | New |
| --- | --- | --- |
| `test_a_vlm_step_that_returns_not_run_after_a_stop_is_the_interruption` x3 (S7, context, tree) | 3 FAILED (`not_run` kept) | pass |
| `test_context_a_stop_during_the_close_of_a_budget_limited_run_is_the_interruption` (F5) | FAILED (`not_run`, "max_calls 1 reached") | pass: 1 send, 1 close, `failed: interrupted`; resume (`max_calls=5`) sends only the second target (2 total), `done` |
| `test_context_a_stop_during_the_timing_sample_is_the_interruption` (F6) | FAILED (`done`; `outstanding()` listed `step not ended: S3 concept_context` when the stop was recorded) | pass: `failed: interrupted`; resume 0 sends, `resumed` |
| `test_context_a_stop_after_completion_keeps_done_and_stops_the_run` (completed-wave control: stop after `ended`, `outstanding()` lists no step) | pass | pass: step `done`, next step `skipped` and never started, `run` `failed: interrupted`; resume 0 sends, `resumed` |
| `test_a_non_vlm_step_that_returns_not_run_after_a_stop_keeps_it` | pass | pass |

Socket-free as in round 2 (`.tmp/vlmgate/nosock.py`: bind, connect, `connect_ex`, `sendto`, `getaddrinfo`, `socketpair` refused; `waits._ask_socket` given the test-only positive answer); the transport is the in-process double (LABELLED TEST DOUBLE). F6 injects the stop through a copy of the `time` namespace bound to `compose.time` only, on the step's body thread after its body returned.

### Mutants (fix round 3; full-`src` scratch copy `.tmp/vlmgate/m3/src`, driver `.tmp/vlmgate/mutants3.py`, tests fix2 + fix3)

| ID | Mutation | Result |
| --- | --- | --- |
| L0 | identity control | 20 passed |
| L1 | cutoff check removed | KILLED (13 failed) |
| L2 | "no failure" exclusion dropped | KILLED (1: failure-kept control) |
| L3 | round-2 `done`/`resumed` filter restored (F5) | KILLED (4: F5, `not_run` x3) |
| L4 | round-2 position restored, check in `_guarded` before the timing sample (F6) | KILLED (1: F6) |
| L5 | `VLM_STEPS` membership dropped | KILLED (2: non-VLM controls) |
| L6 | `not_run` counted as a failure | KILLED (4: F5, `not_run` x3) |

### Behaviour notes (PM to confirm)

- **The cutoff is the read itself.** `cancel.check` reads the shared recorder (`requested()`, the lists the handler and `request` append to) once; a stop appended before that read is before the cutoff. A separate timestamp comparison was not added: a monotonic stamp is taken just before its append, so "stamp before a cutoff stamp" could miss a stop whose append lands after the read, while the read has no such gap.
- **Residual window, by definition after the cutoff:** between the read (`compose.py:316`) and `Body.ended.set()` (`teardown.py:656`) only the result object is built and stored (B4-B6, no bookkeeping). A stop recorded there keeps the outcome and counts at the run level (wave gap or command `cancel.cutoff()`), as the brief defines; `outstanding()` can list the step for that instant. Closing it fully would need a completion hook in the generic `teardown.Body` (broader scope; not done).
- `skipped` (O7) is never returned by a VLM body; if it were, it is treated as a non-failure (checked).
- S9 `aesthetic_vlm` stays outside `VLM_STEPS` (decision 471).

### Configuration audit (fix round 3)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override and refusal test | Retained-literal class |
| --- | --- | --- | --- | --- | --- |
| Step-level stop rule membership `VLM_STEPS` (unchanged set) | none (step identity) | n/a | n/a | L5; fix2 K8 | protocol-bound |
| Status selection "no `oc.FAILED`" (was "`done`/`resumed` and no `failed`") | none (existing outcome identities, `outcome.py:17`) | n/a | n/a | L2, L3, L6 | protocol-bound |
| Safe-point label `f"{step.name} completion"` (was `outcome`) | none | n/a | n/a | n/a | protocol-bound (diagnostic text of `Cancelled`) |

No profile key added, removed or read differently: configs sweep and `tests/profile/test_config_key_effect.py` not required; no pinned digest input changed.

### Checks (fix round 3; `.venv` of the main checkout, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `TEMP`/`TMP` and basetemps under the worktree `.tmp/`; every pytest through `test_slot.py`, `-n 2`, one at a time; free RAM 14.4-14.7 GB, commit 20.3-22.4 GB)

- `ruff check --no-cache` (`cli/compose.py`, `test_vlmgate_fix2.py`, `test_vlmgate_fix3.py`): `All checks passed!`; `ruff format --check`: `3 files already formatted`; mypy win32 and `--platform linux` on `cli/compose.py`: `Success: no issues found in 1 source file` each; `git diff --check` clean.
- Importer suite (normal fixtures, worktree `src`): whole `tests/cli/` plus 25 files (`.tmp/vlmgate/imp3u.txt`: `git grep -l` importers of `curation.cli.compose`/`curation.cli.outcome` outside `tests/cli/`, union the round-2 list, plus `test_vlmgate_fix3.py`): **632 passed, 1 skipped, 0 failed**, 7 min 12 s (2 warnings: an existing `PytestRemovedIn10Warning` on a non-collection `parametrize`, not in the changed tests).
- Not run: configs sweep, `test_config_key_effect.py`, digest-pin suites (inapplicable, see audit); Linux execution (mypy `--platform linux` only); live runs (out of scope).

### Handoff (fix round 3)

- **Current status:** F5 and F6 fixed in worktree `vlmgate` (head `559a796d` plus uncommitted changes), not committed.
- **What was already done:** outcome and bookkeeping table (O1-O7, B1-B8); the step-level rule moved from `_guarded` to `_stage_result` as the completion cutoff, after the timing sample, for every non-failure outcome of a `VLM_STEPS` step; `docs/execution.md:66`; 7 tests in `tests/concepts/test_vlmgate_fix3.py`, 5 failing on the complete `559a796d` modules; 6 mutants killed; lint, format, mypy clean; importer suite green.
- **What the next agent must do:** re-review the delta only (`git diff 559a796d -- src docs tests`); the PM confirms the two behaviour notes (cutoff = the recorder read; the result-storage window counts as after the cutoff).
- **What must not be repeated:** the importer suite on these bytes; an old-revision run without `-o pythonpath=<old src>`; patching the global `time.monotonic` for F6 (it moves `cancel`'s stamps too; patch `compose.time` only).
