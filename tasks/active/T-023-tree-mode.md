# T-023 remainder: `tree` CLI mode, merge-rule test, T-010 smoke

Kind: feature. R-IDs: R-015, R-016, R-017, R-040, R-041. Decisions 68, 455, 460. Base: main `b04e0cc`.

## Scope (decision 460)

1. Wire a production CLI mode `tree` for `run_concept_tree` (`src/curation/cli/compose.py:716` has the function and no mode).
2. The missing merge-rule test in `tests/concepts/test_s3t_graph.py`: `{(0,1): same, (1,2): same, (0,2): parent}` gives `same_conflict` (the rule already exists, `src/curation/concepts/graph.py:93-117`), plus a Hypothesis property: a parent/child pair never sits inside one merged concept.
3. The T-010 dev-GPU smoke through the new mode (finish line `tasks/active/T-010-concept-tree.md:29`, `:60`): on the 43-gold-folder corpus with `agent_review` off, one source, a small pair budget, then an unchanged rerun (0 requests expected), then a killed-and-resumed block. Report pairs asked, answered, failed, contradictions by kind (`same_conflict` count expected 0, `unmeasured`), rerun requests, VRAM (text call VRAM `unmeasured`), requests/s.

## Evidence for the plan

Scout report `.tmp/pm-state/audit/runplan-2026-11-24.md` (main checkout), item 3: no tree run exists under `runs/` or `data/`; `purpose: smoke` fits; needs a `concepts.tree` block and a text-only `vlm.roles.<tree role>` on the local backend (`llama-server`, `json_schema`, thinking off, N055/N129).

## Worker sections

(Step 0, design, build, the smoke plan with exact commands, audit, handoff labels: written by the worker below)

### Step 0 (2026-11-24, worker; lane: user-approved scope, decision 329, building without waiting)

Research (source-verified on `b04e0cc`): `compose.py` `PROFILE_MODES`/`_CHAINS`/`run_mode` (generic supervision, lease, cancel phases, facts, store close), `run_context_stage` (client owned per run, closed after any outcome), `main.py` `_main`/`_run` (mode = first argument, `check_mode` per profile mode, exit record under the hard entry); `tree/run.py` `run_concept_tree(store, inputs, client, *, run_id)`, `tree/plan.py` `TreeInputs.build(settings, tree, vlm)` (role present, `check_role`, schema hash), `tree/settings.py` `TreeSettings.from_config`; `profile/reads.py` `MODES` (no `tree`), `concepts.tree.**` and `vlm.roles.relation_labeler.**` read by S3, `concepts.health.**`/`concepts.references.**` tolerant in `score` only; `graph.py:91-121` merge rule; `run_approval_gate.py` (`record`/`approve`/`check --run --profile`: a PM tool before a live run, no code change needed). Both example profiles already hold `concepts.tree.*` and `vlm.roles.relation_labeler`.

Unknowns, ranked:
1. Which sentinels `tree` refuses. Proposal: a profile mode `tree: (CORE, S3)` in `reads.MODES`, with `tree` added to `tolerant_in` of `concepts.health.**` and `concepts.references.**` (the tree never reads them; `score` tolerates them, so a dev profile that can score can build its tree). Dropped: reusing `score` (would refuse unfitted S4/S5 keys the tree never reads) and `()` (would miss a sentinel in `concepts.tree.*`).
2. Status mapping: a budget/quota/backend stop leaves blocks uncommitted: `not_run` (exit 4, rerun after fixing), as `concept_context`; every block committed before and nothing re-asked: `resumed`; else `done`. Contradictions are reported (count by kind), not a failure (they go to review).
3. S6 still passes `relations=None` (`compose.py:716`): consuming the tree in S6 is not in this scope (decision 460 lists the mode, the test, the smoke). Noticed, not done.
4. A live end-to-end CLI test needs a real S3 under a profile file; the mode test uses labelled doubles for wiring and the real stage (`run_tree_stage`) on the S3 test rig for resume and rerun.
5. No new profile key: the mode reads existing keys only; refusal and override tests cover the keys it reads at composition.

Questions: none blocks (1 and 2 are reversible PM proposals, logged here for review).

Plan (finish line: `python -m curation tree --help` lists the mode; tests below green; ruff, format, mypy clean on changed files; smoke plan written):
1. `reads.MODES["tree"]`, tolerance rows; `compose.py`: `PROFILE_MODES["tree"]`, `Runners.concept_tree`, `run_tree_stage` (owns the client), `_tree` chain (all settings at composition, refusal before `Storage.open`), `outcome.from_tree`.
2. Tests: `tests/cli/test_curate_tree_mode.py` (wiring, override, refusals, statuses, exit codes), `tests/concepts/test_s3t_cli_stage.py` (real stage through `run_tree_stage`: unchanged rerun 0 requests, budget stop then resume), merge-rule test and Hypothesis property in `test_s3t_graph.py`.
3. Mutants 3-10, lint, mypy; docs (`execution.md`, S3 doc, run guide, tree `__init__` docstring); smoke plan; audit; handoff.

### Build progress

- Step 1 done: `reads.MODES["tree"]`, tolerance rows; `compose.py` `PROFILE_MODES["tree"]`, `Runners.concept_tree`, `run_tree_stage`, `_tree`, `TREE_STEP`; `outcome.from_tree`. Next: tests.
- Step 3: ruff check and mypy (win32, linux) clean on the 7 changed code/test files; `ruff format` applied to 3 of them; docs updated (`execution.md` row, S3 entry sentence, run guide paragraph). Next: suites and mutants (running), smoke plan.

### Item 3: T-010 smoke plan through the `tree` mode (STOP: nothing below has been run; the PM runs or authorizes it)

Facts read 2026-11-24: `.tmp/T-RCON-SMOKE/rc.yaml` exists (`status: ready`, `purpose: smoke`, extends `configs/curation.dev.smoke.yaml`; sources `folder_src` = `data/t014-pilot/crawl-folder` (folder mode, the 43 gold folders) and `free_src` (free-style, skipped by the tree)); its data root `data/t-rcon-smoke/work` **no longer exists**, so S3 must be scored again first (GPU, peak 2,974 MiB in T-RCON-SMOKE b2). Server flags: N171 line 29. The tree runs every folder-mode source of the profile: here exactly one (`folder_src`).

Overlay `.tmp/T-023/tree-smoke.yaml` (scratch, written by the PM at the go; every value a smoke value, PM decision pending user review):
```yaml
schema_version: 1
extends: ../T-RCON-SMOKE/rc.yaml
status: ready
purpose: smoke
storage: {data_root: data/t023-tree-smoke/work}
apply: {output_root: data/t023-tree-smoke/apply-output, quarantine_root: data/t023-tree-smoke/quarantine, journal: data/t023-tree-smoke/journal}
concepts:
  tree: {agent_review: false, pair_block: 10, rejected_reasks: 0}   # 43 concepts x 10 neighbours: at most 430 pairs, 43 to 215 blocks; no re-ask, so run 7's zero-request criterion holds (F5)
vlm:
  backends: {main: {base_urls: ["http://127.0.0.1:8089/v1"]}}
  budget_calls: {main: 60}                       # run 1: a small pair budget; the stop leaves the open block uncommitted
  roles:
    relation_labeler: {max_tokens: 32, sampling: {temperature: 0.0, top_p: 1.0, top_k: 0, min_p: 0.0, presence_penalty: 0.0, frequency_penalty: 0.0, repetition_penalty: 1.0, seed: 0, stop: []}, reasoning: {mode: "off", effort: backend_default, budget_tokens: null, template_kwargs_key: enable_thinking}}   # the dev example values (the smoke profile's are load-only)
```
(If `apply.journal` is not a key of this schema, drop it; check with `python -m curation.profile --help` then `--mode tree` on the overlay before the go.)

PM amendment after re-review 1 (RR1-1, RR1-2; Codex review `.tmp/pm-state/reviews/T-023.review-codex.md`): **the smoke is blocked until the user sets two timeout values.** The overlay inherits `runtime.teardown_timeout_s` 0.3 and `storage.map_timeout_s` 1.7 from `configs/curation.dev.example.yaml` (decision 445, measured on test-sized maps). RR1-1 reproduced that a 0.3 s teardown cutoff fences storage before the block in flight commits after Ctrl-C (exit 3 `stage still running at teardown cutoff`, the block lost), and the T-002b build showed 1.7 s refuses a map of more than about 400 files. Before step 0 the overlay must carry user-approved values of both keys that cover one relation block (at most `pair_block` requests at the backend's `timeout_s`) and the largest storage map of the run; until then the step 5 expectation "the block in flight finishes and commits" holds only in the unit tests. RR1-2: the gate also accepts a project-relative profile outside `configs/` (Codex replay); `configs/` is the PM's choice, not a gate rule.

Fix round 1 (F3): the overlay above is written by the PM at the go as `configs/curation.dev.tree-smoke.yaml` (extends rebased to `../.tmp/T-RCON-SMOKE/rc.yaml`; PM decision pending user review), and `<P>` below names it. No job starts unless the check of the step before it printed a pass; a refusal stops the plan there.

Commands (project root, `.venv` python, `-B`; PIDs recorded; run guide `docs/run-guide.md`):
0. `python -B -m curation.profile <P> --project-root . --mode tree` (exit 0 expected). With the user's go only: `python -B tools/agent-workflow/run_approval_gate.py record --run t023-tree-smoke --profile <P> --approved-by "<date, the user's words>"` (budget 60), then `run_approval_gate.py check --run t023-tree-smoke --profile <P>`: **must pass** before step 1; a refusal stops the plan.
1. Preflight: `nvidia-smi` (VRAM per device, compute apps), port 8089 free, `verify_models.py` as T-RCON-SMOKE b.
2. `python -B -m curation score --profile <P> --project-root . --run-id t023-score-1` with `vram_sampler.py`; teardown check (VRAM back to baseline).
3. `llama-server -m <gguf> --mmproj <mmproj> --host 127.0.0.1 --port 8089 -ngl 99 -c 8192 -np 1 --reasoning off --no-webui --cache-ram 0` (N171; the paths verified in step 1), PID recorded, `/health` 200.
4. Run 1: `python -B -m curation tree --profile <P> --project-root . --run-id t023-tree-1` with the sampler: expect `S3 concept_tree: not_run: stopped (folder_src: BudgetExhausted ...)`, exit 4 (the budget stop = the killed block).
5. Budget change, authorized before its run: the user's authorization of 600 calls is recorded first, `run_approval_gate.py approve --run t023-tree-smoke --key /vlm/budget_calls/main --to 600 --source "<date, the user's words>"`; then edit `vlm.budget_calls.main` to 600 in `<P>` (no other change: `pair_block` or a tree value would re-ask every block), and `run_approval_gate.py check --run t023-tree-smoke --profile <P>` **must pass** (it lists only that approved difference). Then run 2 `--run-id t023-tree-2` and press Ctrl-C once when about half of the pairs have been asked (server log): expect exit 3 with `interrupted` (the block in flight finishes and commits; no further block or proof request is admitted, fix round 1 F1), the committed blocks kept.
6. `run_approval_gate.py check` again (unchanged profile; must pass), then run 3 `--run-id t023-tree-3`: expect `done`, "N committed before" > 0 (resumed at the first uncommitted block), exit 0.
7. Unchanged rerun `--run-id t023-tree-4` (check passes as in 6): expect `resumed`, "0 request(s) sent", exit 0, and no new request in the server log; this holds because the overlay sets `concepts.tree.rejected_reasks: 0` (F5: with re-asks left, a `provider_rejected` pair is asked again, `run.py` `_reask_due`).
8. Stop `llama-server` by recorded PID; port free; `nvidia-smi` back to baseline; no process of the run alive.

Report (from the `S3 concept_tree` lines and the tables `concept_pairs`, `concept_relations`, `concept_relation_calls`): pairs, labelled, unlabelled by status, requests sent per run (run 5: 0), contradictions by kind (`same_conflict` expected 0, `unmeasured`), VRAM (server resident; text-call VRAM `unmeasured` until sampled), requests/s = requests sent / step elapsed seconds (the facts line), a measurement of one run.

### Configuration audit (row by row)

No profile key was added. The mode reads existing keys; the rows are the values the changed path reads or decides.

| Value | Where validated | Example profile | Non-default override test | Refusal test | Class |
| --- | --- | --- | --- | --- | --- |
| mode `tree` refuses the S3 sentinels (`reads.MODES["tree"]`) | `Config.check_mode` | both examples (tree keys `design_required` in `curation.example.yaml`, filled in the dev example) | `test_tree_tolerates_..._and_refuses_a_tree_sentinel` (a ready profile runs) | same test: `concepts.tree.pair_block: design_required` -> exit 1 "in mode 'tree'" | protocol-bound (mode table) |
| `concepts.health.**`, `concepts.references.**` tolerated in `tree` (corrected, F4: the shared S3 settings parse the fit sentinels to None and `prepare_source` hashes their views; they never enter the tree's text, concept, pair or relation identities, nor any request) | `reads.refusals`; `ConceptsSettings.from_config` | example: `fit_from_gt`, `fit_from_reference_outliers` | same test: both sentinels set, `tree` exit 0, `route` still refuses health; fix round 1 `test_the_tolerated_health_and_reference_sentinels_change_no_tree_identity` (production `locate`: health hash differs, text/concepts attempt, digest, pair and relation hashes equal, every block reused, 0 requests) | M7 mutant (killed); `design_required` still refused | protocol-bound |
| `concepts.tree.pair_block` (and every `concepts.tree.*`) reaches the stage | `TreeSettings.from_config` | dev example 20 | `test_tree_runs_one_step_...`: 7 reaches `inputs.tree.pair_block` | `pair_block: 0` -> exit 1 | configurable (existing key) |
| `concepts.tree.role` | `VlmSettings.from_config` / `TreeInputs.build` | `relation_labeler` | the double sees `inputs.role.name` | `no_such_role` -> exit 1 | configurable (existing key) |
| `vlm.roles.<role>.prompt_id`, `.output.format` | `check_role` | example `concept_relation_v0`, `json_schema` | n/a (artifact binding) | `other_prompt_v0`, `text` -> exit 1 | artifact-bound (existing) |
| backend, budget of the role | `VlmSettings` | dev example | stage test budget 7 then 200 | budget stop -> `not_run` exit 4 | configurable (existing) |
| backend wire settings (`extra_body`, sampling, reasoning) against the exact request build (fix round 1, F2) | `check_requests` in `_tree`, before `Storage.open` (same code as `VlmClient.__init__`) | dev example | control run of the same test exits 0 with one storage open | `extra_body: {model: test-override}` -> exit 1, 0 storage opens, `test_a_refused_wire_setting_exits_1_before_storage_opens` | configurable (existing) |
| cooperative stop at the tree's spend boundaries (fix round 1, F1) | `cancel.check` (shared token) | n/a | n/a | `test_a_stop_recorded_after_a_block_...`, `test_a_stop_before_a_proof_request_sends_nothing` | protocol-bound (safe-point names) |
| `TREE_STEP = "S3 concept_tree"` | n/a | n/a | n/a | n/a | protocol-bound (report label) |
| status mapping in `from_tree` (stopped -> `not_run`, nothing written -> `resumed`) | n/a | n/a | stage and CLI tests | M1, M2 (killed) | protocol-bound (exit-code contract) |

Retained literals in the changed path: `"tree"` mode names (protocol-bound), the report wording (protocol-bound, display). No default, no fallback: a runner set without the tree runner is refused (`test_a_runner_set_without_the_tree_is_refused`).

### Checks (2026-11-24; `.venv` of the main checkout, `PYTHONPATH` = worktree `src`, import origin asserted; free RAM 13.2 GB, commit 21.9 GB)

- `tests/cli tests/profile -n 2` (slot): 2656 passed, 3 skipped, 3 failed: two help tests pinning the mode list (`test_curate_mode_position.py:65`, `test_curate_units.py:157`; updated to include `tree`) and my tolerance test (the dev chain pins `concepts.health.min_coherence` as an operating point, decision 245, so it cannot be a sentinel there; the test now checks health on `reads.refusals` and references through a loaded profile). Rerun of those plus `test_curate_tree_mode.py`, `test_s3t_cli_stage.py`, `test_s3t_graph.py`, `test_ctxgen_cli*.py`: all passed (29 + 8 after the fix).
- Not rerun: the full `tests/cli tests/profile` after the test-only fixes (no runtime byte changed since the 2656-pass run); `tests/concepts` beyond the files named (they import no changed module except through `curation.profile`, whose change is the mode table only): `not_run`, PM may run at acceptance.
- `ruff check`: "All checks passed!"; `ruff format --check`: "already formatted" (after `ruff format` on 3 files); mypy `--platform win32` and `linux`: "Success: no issues found" on the 4 source and 3 new/changed test files.
- Mutants (`.tmp/t023/mutants.py`, plugin re-executes one mutated copy into the module; only the mutated file copied): control M0 SURVIVED (25 passed); M1-M9 KILLED (from_tree stopped branch, resumed mapping, contradiction count, client close, missing-runner refusal, run id, health tolerance, `MODES["tree"]` stages, graph same-class rule). Log: `.tmp/t023/mutants.log`. Hypothesis property under the conftest `ci` profile (derandomized); `explore` hunt `not_run`.
- Item 3 smoke: `not_run` (STOP as briefed; plan above).

### Handoff

- **Current status:** items 1 and 2 built and tested; item 3 plan written, not run.
- **What was already done:** `tree` mode (`reads.MODES`, `PROFILE_MODES`, `Runners.concept_tree`, `run_tree_stage`, `_tree`, `from_tree`), tests (`tests/cli/test_curate_tree_mode.py`, `tests/concepts/test_s3t_cli_stage.py`, merge-rule test and Hypothesis property in `test_s3t_graph.py`), docs (`execution.md`, run guide, S3 doc, tree package docstring, `compose.py:716` comment).
- **What the next agent must do:** PM: review the two PM proposals (Step 0 items 1, 2), run or authorize the smoke plan after the VRAM check; S6 consuming the tree (`relations=None`) is a separate task.
- **What must not be repeated:** reusing `score` sentinels for `tree`; a health sentinel in a dev-chain profile (operating point); mutants with `-x` without a passing control.

Noticed, not done: S6 still reads `relations=None` (`compose.py` `_route`); `implementation-notes.md` entry for the two proposals (docs once, at acceptance).

- Step 2: three new/extended test files; first run 24 passed, 1 failed (my precondition: the smoke profile has no health sentinel); test now sets the sentinels itself. Next: affected suites.

## Fix round 1 (2026-11-24; review `.tmp/pm-state/reviews/T-023.review-codex.md`, FAIL on `6d9a126`, F1-F5)

### Step 0: class audit (S31), on the bytes of `6d9a126`

Spend boundaries of the tree stage (each one admits paid VLM requests):

| # | Boundary | file:line | Cancellation check on `6d9a126` |
| --- | --- | --- | --- |
| T1 | a new relation block (`_label_block` from the block loop) | `concepts/tree/run.py:240-243` | none (F1) |
| T2 | a re-ask block (`_reask_block`) | `concepts/tree/run.py:244-247` | none (F1) |
| T3 | each proof request before the first answer (`_prove` loop) | `concepts/tree/run.py:528-533` | none (F1) |
| T4 | the rest of a block after its proof (`client.run` of the block) | `concepts/tree/run.py:435-436` | the block in flight: finishes by design, no check needed |
| T5 | the next source (`run_concept_tree` loop) | `concepts/tree/run.py:174-179` | none; covered once T1-T3 are checked (a source spends only through them) |
| T6 | the client's own dispatch | `vlm/client.py:319-351` | none; the client never reads the stop (the stage owns the boundary) |

Other run modes that call the VLM:

| Mode / stage | Cancellation at spend boundaries | Adapter request build before storage opens |
| --- | --- | --- |
| `route` S7 (`run_adjudication`) | **gap**: the dispatch loop `vlm/stage.py:1062-1084` (`client.dispatch` over the whole feeder) reads no `cancel` state; `grep cancel src/curation/vlm` finds none. The client drains what is in flight only on an exception. | **gap**: `_route` (`cli/compose.py:722-760`) builds `StageSettings` (VLM settings) only; the client and its dry build are made inside the stage at `vlm/stage.py:800`, after `Storage.open` (`cli/compose.py:530`). |
| `score` S3 `concept_context` (`run_context_stage`) | **gap**: the block loop `concepts/context.py:574-595` and the wave loop `:672-682` read no `cancel` state. | **gap**: `ctx_vlm = VlmSettings.from_config` at `cli/compose.py:615`; the client is built at `cli/compose.py:124`, inside the step, after storage opens. |
| `context-export` | no VLM call (`export_concept_context`, `concepts/context.py:833`): not in the class | n/a |
| `score` aesthetic VLM (`aesthetic/vlm_stage.py:289`) | outside the brief's list; same construction-in-stage pattern seen, not audited further | client built in stage: same pattern, not audited |

Reproduction of the gaps outside `tree` (source-verified; not executed here, the PM files them): (a) cancellation: with `cancel.scope()`, `cancel.request()` after the first `client.dispatch` yield of S7 (or after the first block of `concept_context`): the loop keeps admitting requests from the feeder (next block), since no code between yields reads `cancel.requested()`; (b) request build: a ready `route` (or `score` with `create_context.enabled`) profile with `vlm.backends.main.extra_body: {model: x}` passes composition and exits 3 after `Storage.open`, as F2 does for `tree`.

Plan (user-approved scope, decision 460; building without stopping):
1. F1: `cancel.check` (shared primitive) at T1, T2 (block loop head) and T3 (before each proof request after the first of a block). Test: counted requests and closes, the committed block kept, the interrupted outcome through `run_tree_stage` and the step wrapper.
2. F2: a pure `check_requests(settings)` in `vlm/client.py` (adapters, schemas, dry build; no ledger, transport or key file), used by `VlmClient.__init__` and by `_tree` before storage opens. Test: exit 1 and zero storage opens.
3. F3, F5: the smoke plan gets a passing gate check before the first job and after the budget change, the budget change recorded under the user's authorization first, `rejected_reasks: 0` in the overlay; run guide line qualified.
4. F4: comments and audit corrected; a test through the production `locate` with the tolerated sentinels.
5. Checks, mutants, audit, handoff.

Progress:
- Steps 1-4 built: `cancel.check` at T1/T2/T3 (`run.py` block loop head, `_prove` before each request); `check_requests` (module-level `_checked`, `_check_role`, `_dry_build`, `_initial_plan` moved out of `VlmClient`, which now calls them; the key files are read after the checks, not before) called in `_tree`; smoke plan, overlay, run guide, `reads.py` comment and audit corrected; 4 new tests. ruff, format, mypy win32 and linux clean. Next: tests (waiting for the one machine slot).
- Tree tests on current bytes (`tests/concepts/test_s3t_cli_stage.py tests/cli/test_curate_tree_mode.py`, slot): 16 passed. Old bytes and mutants (`.tmp/t023/swapdefs.py`, a scratch plugin that execs the named functions of another file into the loaded module; `-k "stop or wire or tolerated"`, 6 selected): on `6d9a126` (`run._run_source`, `run._prove`, `compose._tree` from `git show 6d9a126`) 4 failed, 2 passed: the three F1 tests and the F2 test fail; the F4 test passes there by design (F4 is an accuracy fix: it pins that the behaviour already held), as does the existing budget test. Mutants M1 (no block safe point), M2 (no proof safe point), M3 (`_tree` skips `check_requests`), M4 (dry build never calls the adapter), M5 (`_checked` checks no role): all KILLED (1, 1, 1, 1, 4 failed). Next: importer suite.

### Fix round 1 checks (`.venv` of the main checkout, Python 3.12; `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH` = worktree `src`; `TEMP`/`TMP` and basetemp under the worktree `.tmp/`; free RAM 13.2 GB, commit 19.5 GB; every pytest through `test_slot.py`, slot limit 1)

- Importer suite (`.tmp/t023/run.sh i -q -n 2 --tb=line`, basetemp `<worktree>/.tmp/i`): `tests/cli tests/concepts tests/profile tests/vlm` plus the 15 test files outside them that import `curation.vlm`, `curation.cli` or `curation.concepts.tree` (aesthetic 2, apply 1, decision 1, fit 6, gpu_pass 2, router 1, stages 2; list in the command of the log `.tmp/t023/imp.log`): **4471 passed, 4 skipped, 0 failed**, 2 warnings (the existing pytest iterator deprecation), 28 min. The shorter basetemp cleared the review's six 259-character path cases.
- Not run: the configs sweep and `tests/profile/test_config_key_effect.py` (no `configs/` key changed); importers of `curation.profile` only outside `tests/profile` (`reads.py` changed by a comment only); digest-pin suites beyond those inside the importer set (no pinned digest input changed; S3 and VLM request pins ran inside it); Linux execution (mypy `--platform linux` only); live smoke (STOP, needs the user's go and a passing gate).
- `ruff check --no-cache` (6 changed Python files): `All checks passed!`; `ruff format --check --no-cache`: `6 files already formatted`; mypy `--platform win32` and `--platform linux` on the 4 source files: `Success: no issues found in 4 source files`; `git diff --check`: clean.
- Scratch: removed basetemps and copies (10 test junctions unlinked first, link only, all pointing inside the basetemp); kept small logs and scripts in `.tmp/t023/` (`probes.log`, `old.log`, `m1-5.log`, `new.log`, `imp.log`, `swapdefs.py`, `make_mutants.py`, `probes.sh`, `run.sh`, `clean.ps1`).

### Fix round 1 configuration audit (delta)

Rows updated above: health/reference tolerance (F4 corrected), wire settings before storage (F2), the cooperative stop (F1). No profile key added or changed. New retained literals: the safe-point names `f"{STAGE_RELATIONS} {shard}"` and `f"{STAGE_RELATIONS} proof"` (protocol-bound, diagnostic text of `Cancelled`); `Schemas` type alias (not a value). `check_requests` adds no default and no fallback: it raises the client's own errors, which `build` turns into `Refused` (exit 1).

### Fix round 1 handoff

- **Current status:** F1-F5 fixed in the worktree (uncommitted); tests, mutants, lint and types pass; ready for a delta review.
- **What was already done:** class audit (above); F1 `cancel.check` before each block and proof request (`concepts/tree/run.py`); F2 `check_requests` (pure adapter, schema and dry-build checks, shared with `VlmClient.__init__`) in `_tree` before `Storage.open` (`vlm/client.py`, `cli/compose.py`); F3/F5 smoke plan (a passing gate check before the first job and after each change, the budget raise recorded through `approve` before its run, overlay `rejected_reasks: 0`, the overlay must live under `configs/` for the gate); F5 `docs/run-guide.md` qualified; F4 `reads.py` comment, audit row and a production-lookup test. 5 new tests; 4 of them fail on `6d9a126`.
- **What the next agent must do:** reviewer: re-review the delta only (`git diff 6d9a126`). PM: file the confirmed cross-mode gaps as their own task (S7 `route` and `score` `concept_context`: no cooperative stop at their spend boundaries, and the request build after storage opens; `aesthetic/vlm_stage.py:289` has the same build-in-stage pattern, not audited); decide the `configs/curation.dev.tree-smoke.yaml` location for the gate (PM decision pending user review); run the smoke only with the user's go and a passing gate.
- **What must not be repeated:** the importer suite on these bytes; the old-bytes probe and M1-M5; a basetemp longer than `<worktree>/.tmp/<1-2 chars>` on Windows (path limit); passing MSYS `/d/...` paths to Windows Python (the first probe run failed on that, fixed).

Behaviour change to note: `VlmClient` now runs its request checks before reading key files (before: key files first), so a profile that is wrong in both places reports the request error first.

Noticed, not done: the S7/`concept_context`/aesthetic gaps above (PM files them); `answer_modes.py:3` still names `VlmClient._initial_plan`, which now delegates to the module function (accurate, not updated).

## Item 3 smoke run (R-006, R-031, R-040)

Run of 2026-11-29 on main `6c0f5fd6`, dev GPU, 0 paid calls, user go = decision 603 (smoke overlay only). `.venv` python of the main checkout, `PYTHONPATH` = `src`, `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`.

### Step 0 (user-approved scope, decision 603; continuing without stopping)

Unknowns: none blocks; the plan (lines 42-80) and decision 603 settle overlay values, the two timeouts (30, 300), budget 60 and the commands. Plan: (1) overlay and gate; (2) preflight, `score` (S3 must be rebuilt, the old data root is gone), server, run 1 (budget stop), 5-pair review, budget raise, run 2 (Ctrl-C), run 3 (resume), run 4 (unchanged rerun); (3) teardown, VRAM, report. Finish line: gate passes; run 1 `not_run` exit 4; run 3 `done` with "N committed before" > 0; run 4 `resumed` with 0 requests; VRAM back to baseline; no process of mine alive.

### Overlay and gate

- Overlay `configs/curation.dev.tree-smoke.yaml` (new; the plan's values, `extends: ../.tmp/T-RCON-SMOKE/rc.yaml`, plus `runtime.teardown_timeout_s: 30` and `storage.map_timeout_s: 300` of decision 603). One value added beyond the plan and the two timeouts: `vlm.backends.main.model.revision: e87f176479d0855a907a41277aca2f8ee7a09523` (class `test-only`/smoke; reason: the base smoke profile carries the load-only `rev-test`, which would mislabel the served model; the value is the repo sha of unsloth/Qwen3.5-4B-GGUF copied from `.tmp/T-RCON-SMOKE/rc-route.yaml`, T-022a download record). `apply.journal` is accepted by the schema (kept).
- Step 0 check: `python -B -m curation.profile configs/curation.dev.tree-smoke.yaml --project-root . --mode tree`: exit 0, "accepted at tree level: ready profile, hash sha256:a00fa55f...".
- `run_approval_gate.py record --run t023-tree-smoke --profile configs/curation.dev.tree-smoke.yaml --approved-by "28/11 21:5x, decision 603, the user's words: Tui accept nha"`: recorded 1094 keys; `check`: "1094 keys compared ... 0 difference(s), 0 approved, 0 NOT approved", exit 0.
- `gpu_preflight` does not exist in this repository (no such file); `nvidia-smi` stands in.
- Preflight (before any job): GPU 0 RTX 5070 Laptop 0 MiB used of 8151, no compute apps; port 8089 free; no `llama-server` process. `verify_models.py` on the overlay: RESULT PASS (7 models OK).

### Jobs (logs under `runs/t023-tree-smoke/`)

- `score` run `t023-score-1` (PID 31648, sampler `score-1.vram.txt`): S0-S5 done, exit 4 (the expected not_run filters); S3 concepts `done`, `folder_src: keywords from text_file 34`; VRAM baseline 0, peak 2974 MiB, back to 0 after exit. Data root `data/t023-tree-smoke/work` rebuilt.
- `llama-server` (PID 13024, plan step 3 flags, `/health` 200): resident 3232 MiB (baseline 0). Gate `check` before it: 0 differences, exit 0.
- **Run 1 `t023-tree-1` (PID 15300): REFUSED, exit not 0, before any storage open: `refused: VlmConfigError: vlm.image_resample: holds the sentinel 'design_required' (decided by the implementing task with evidence)`** (`tree-1.err.log`; `tree-1.out.log` empty). 0 requests reached the server (0 `chat/completions` lines in its logs). Cause: `VlmSettings.from_config` (`src/curation/vlm/settings.py:194`, `_resample` at `:341`) is built for the tree role and demands the image-only key `vlm.image_resample`, which neither the plan's overlay nor `configs/curation.dev.example.yaml`/the base smoke profile set (`rc-route.yaml` sets `image_resample: LANCZOS`, "value of the T-022a scratch profiles; unfitted key"). The tree sends text only, so the refusal is either a plan omission (overlay lacks a value) or a `tree`-mode defect (an image-only key refused in a text-only mode). Not decided here.
- Stopped as briefed (first refusal). Not added: `vlm.image_resample` in the overlay. Reason: it is a value outside decision 603 and the plan; adding it changes the profile the gate recorded, and I may not extend the user's approval (`record --replace` / `approve` need the user's words). Minimal fix for the PM to authorize, either (a) overlay `vlm.image_resample: LANCZOS` (smoke value, as `rc-route.yaml`), then `record --replace` or `approve --key /vlm/image_resample` under the user's words, rerun from run 1 (S3 data and the server steps stay valid); or (b) a source change so `tree` does not require image-only VLM keys (a separate task, `reads.MODES["tree"]` / `VlmSettings`).
- Teardown: `llama-server` stopped by PID 13024, sampler 31004 ended (`tree-vram.txt` peak 3232 MiB), no process of mine alive (PIDs 13024, 31004, 15300, 31648 checked); `nvidia-smi` 0 MiB, no compute apps; port 8089 only `TIME_WAIT` from the closed health probe, no listener.
- Not run (blocked by the refusal): 5-pair review, budget raise, run 2 (Ctrl-C), run 3 (resume), run 4 (unchanged rerun), every contradiction/requests-per-second figure.
- Config sweep for the new overlay: `tests/fit/test_fit_header.py tests/profile/test_t_qwen8b_profile.py tests/profile/test_config_key_effect.py` (the two that glob `configs/curation.dev*.yaml`, plus key effect) through `test_slot.py`, `-n 2`, basetemp `.tmp/t023s1/b`: 43 passed in 180.7 s; basetemp removed. Digest pins, `test_evidence_hash_scopes`: not run (no source change); `test_json_depth`: absent.
- (turn 1 changed-files line, superseded by turn 2: `configs/curation.dev.tree-smoke.yaml` no longer exists) `configs/curation.dev.tree-smoke.yaml` (new), this section. New data: `data/t023-tree-smoke/work` (score), `runs/t023-tree-smoke/*`, `.tmp/pm-state/approvals/t023-tree-smoke.json`. No Git write, no `.secrets/` access, 0 paid calls.

### Turn 2 (2026-11-29, main `f02bc0d1`; decision 606, user: "1. OK nha"; PM HOLD received mid-run)

- Overlay moved by the PM to `.tmp/T-023/tree-smoke.yaml` (`extends: ../T-RCON-SMOKE/rc.yaml`); added `vlm.image_resample: LANCZOS` (smoke, decision 606). Profile check `--mode tree`: exit 0, hash `sha256:bc1dea8b...`. Gate: `record --replace` (the manifest of turn 1 existed; `--replace` was needed, not in the brief's command) with `--approved-by "2026-11-29, decision 606, user: 1. OK nha"`: 1094 keys; `check`: 0 differences, exit 0. Preflight: 0 MiB, no compute apps, 8089 free, no `llama-server`.
- S3 score data of turn 1 **reused** (no rescore): the tree stage resumed from it without a stale or refusal message (the new key is not in S3's identity).
- Server `llama-server` PID 38708 (resident 3383 MiB, sampler peak 3399 MiB), run 1b `t023-tree-1b` (PID 31852): `S3 concept_tree: not_run: stopped (folder_src: BudgetExhausted ... 60 ...)`, exit 4, as the plan expects. `folder_src: 34 concept(s), 199 pair(s) (exact search), 20 block(s): 0 committed before, 6 ran, 0 re-asked; 60 labelled, 0 unlabelled; 60 request(s) sent (the probe included); contradictions: none`; 21.1 s step, about 2.8 requests/s (60 / 21.1, one run); calls table: 60 `ok`, median latency 296 ms, relations: sibling 27, unrelated 23, related 8, same 2. 34 concepts (not 43: 34 folders gave keywords from a text file; the others were not concepts of this mode's input, not examined).
- PM HOLD (Diffusion PM's GPU job, started 07:06) arrived with the result of the call that had already started server and run 1b; I stopped the server and sampler by PID at once (PIDs 38708, 25156, 31852 not alive; `nvidia-smi` 0 MiB, no compute apps). The Diffusion job's VRAM was not visible then (0 MiB); my server was up about 1 minute. No further GPU job was started.
- CPU-only 5-pair review (the one-job gate, before the rerun; `.tmp/T-023/peek3.py`, committed tables). The built request body is not persisted (`request_hash` covers role, backend and settings only, `client.py:973-979`, one distinct value over 60 calls by design; the llama-server log keeps no bodies), so the inputs below are the concept texts of the pair, the answer is the stored `relation`: (1) "áo giao lĩnh, nón quai thao" vs "đấu vật" -> `related`: doubtful (costume vs folk wrestling; `unrelated` expected); (2) "áo nhật bình" vs "bánh bột lọc" -> `unrelated`: correct; (3) "áo nhật bình" vs "guốc mộc" -> `sibling`: plausible (court dress vs wooden clogs, both traditional wear); (4) "đồng phục lục quân ... đại lễ phục" vs "... lễ phục" -> `same`: plausible, borderline `sibling`; (5) "áo giao lĩnh, nón quai thao" vs "ấm tích" (teapot) -> `related`: doubtful (`unrelated` expected). Verdict: 3 acceptable, 2 doubtful (both `related` for unrelated things): a quality note for the Q2_K 4B model, not a stage defect; a relation answer is soft evidence that goes to review, never an auto-reject (R-001).
- Not run (hold): runs 2-4 (budget raise, Ctrl-C and resume, unchanged rerun), their requests/s and the rerun's 0-request check. Contradictions: none in run 1b (`same_conflict` 0 of 60 answered pairs, `unmeasured` for the rest).
- (Superseded by turn 3 below: the budget authorization came with decision 612.) Open for the PM with the go: step 5 needs the user's words authorizing 600 local calls for `run_approval_gate.py approve --run t023-tree-smoke --key /vlm/budget_calls/main --to 600 --source "<date, the user's words>"`; decision 606 authorizes the profile with budget 60 only, and the budget counts all runs together (60 already used). Next commands after the go and a GPU check: preflight; server as in turn 1 (flags of N171 line 29; PID recorded); `approve` as above, edit `vlm.budget_calls.main` to 600 in `.tmp/T-023/tree-smoke.yaml`; `run_approval_gate.py check --run t023-tree-smoke --profile .tmp/T-023/tree-smoke.yaml`; `python -B -m curation tree --profile .tmp/T-023/tree-smoke.yaml --project-root . --run-id t023-tree-2` and one Ctrl-C at about half of the 199 pairs; then `t023-tree-3` (resume), `t023-tree-4` (0 requests); stop by PID.

### Turn 3 (2026-11-29, main `9802b0c2`; decision 612, user: "Tui ok nếu xài haiku tui cho hẳn 500 call nha"; PM reading: 200 local calls, 0 paid, Haiku out of scope)

- Preflight: 0 MiB, no compute apps, port 8089 free, no `llama-server`. `approve --key /vlm/budget_calls/main --to 200`: **the first call was mangled by MSYS path conversion** (key recorded as `C:/Program Files/Git/vlm/budget_calls/main`, an inert extra approval entry; `check` still refused the real key); redone with `MSYS_NO_PATHCONV=1`: "approved /vlm/budget_calls/main -> 200 (2 listed)". Overlay `vlm.budget_calls.main: 200` (decision 612 comment). `check`: 1 difference, 1 approved, 0 NOT approved, exit 0 (also before runs 3 and 4).
- Server PID 33288 (`server3.*.log`, health 200, resident 3232 MiB), sampler PID 20732 (peak 3248 MiB). Driver `.tmp/T-023/drive_tree.py` (hidden console, one CTRL_C_EVENT by console-attach helper after N server requests).
- **Run 2 `t023-tree-2`: Ctrl-C NOT delivered; the run completed.** The driver sent one press at 29.75 s (76 requests seen, helper rc 0), but the run printed no `interrupt received` line and ended `done`, exit 0: `6 committed before, 14 ran, 139 labelled, 139 request(s) sent`, step 56.6 s (about 2.46 requests/s), contradictions `label_conflict 3, same_conflict 1`. Cause found afterwards by `.tmp/T-023/ctrlc_probe.py` (CPU only): the harness shell passes an inherited Ctrl-C ignore flag to children; variant A (as run) child saw nothing, variant B (driver clears the flag with `SetConsoleCtrlHandler(None, False)`) child saw the press. So this is a harness defect of mine, not evidence about `tree`; the driver is fixed for any rerun. The press-1 behaviour of the tree stage stays proven only by the unit tests.
- Run 3 `t023-tree-3` (resume): `resumed`, `20 committed before, 0 ran`, 0 requests, exit 0, 4.05 s (the plan's "done with committed before > 0" cannot hold: run 2 committed everything). Run 4 `t023-tree-4` (unchanged rerun): `resumed`, 0 requests (server log: 0 new requests), exit 0, 2.81 s. The budget-kill resume is shown by run 1b (stopped, 6 blocks committed) then run 2 (`6 committed before, 14 ran`, first uncommitted block).
- Totals over runs 1b+2: 199 pairs asked, 199 answered (`ok`), 0 failed, 199 of the 200 budget used. Latency (all 199 calls): median 328 ms, p90 406 ms, max 859 ms. Relations: unrelated 98, sibling 88, related 9, same 4. Contradictions: `same_conflict` 1 (pair 15-28 `sibling`, while 0-15 and 0-28 are `same`), `label_conflict` 3; reported, not a failure (review).
- 5 more pair verdicts (my reading of the concept descriptions; no gold relation labels exist, so a judgement, not a measurement): (15 vs 28, "lễ phục" vs "đại lễ phục") `sibling`: partial (0-15 and 0-28 were `same`, so the model contradicts itself; this is the `same_conflict`); (23 vs 27, áo bà ba / nón lá / khăn rằn vs học sinh đeo khăn quàng đỏ) `sibling`: partial; (1 vs 14, áo giao lĩnh vs dã chiến uniform) `sibling`: partial; (15 vs 31, lễ phục vs áo bà ba) `unrelated`: meets; (2 vs 27, áo nhật bình vs khăn quàng đỏ) `sibling`: misses (court robe vs school scarf). With turn 2's five: the model separates clearly different things often, but over-uses `sibling` and `related` for any two clothing items and is inconsistent on near-duplicates; effectiveness as a final decider is doubtful, as soft evidence for review it is usable (R-001).
- Teardown: server and sampler stopped by PID (33288, 20732; run PID 3408 exited), `nvidia-smi` 0 MiB, no compute apps, port 8089 no listener. 0 paid calls, no `.secrets/` access, no Git write.
- Not run: the Ctrl-C-and-resume leg (needs about 139 more local calls on a fresh data root, a rescore of about 3 minutes and an authorization beyond the 200 used; the fixed driver is ready: `drive_tree.py t023-tree-X --server-log <server log> --after 70`); `apply`. Changed files: this section only; new scratch `.tmp/T-023/{drive_tree,ctrlc_probe,peek*}.py`, runs `runs/t023-tree-smoke/*`.
