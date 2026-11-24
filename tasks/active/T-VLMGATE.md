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
