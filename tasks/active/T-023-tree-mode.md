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

### Turn 4: Ctrl-C and resume (decision 618)

R-IDs: R-006, R-031, R-040; decisions 603, 606, 612, 618. User go: "2026-11-29, decision 618, user: Ok tui cho phép nha" (one dev-GPU tree run, fresh data root, at most 150 local calls, 0 paid).

**Step 0 (user-approved scope; continued without stopping).** Unknowns: none blocking. Risks: Ctrl-C not delivered (turn 3 cause fixed in the driver); the 150-call budget ends run 2 before the 199 pairs are asked (acceptable, `not_run`). Plan: overlay and gate, preflight, one-job score, server, run 1 with one Ctrl-C, run 2 resume, teardown. Finish line: exit 3 `interrupted` with blocks committed, then a resume with `committed before` > 0 and 0 re-asked. Configuration impact: none (no source change); the overlay changes only roots and `vlm.budget_calls.main` (150, decision 618). `gpu_preflight` does not exist in this repository (preflight done by hand with `nvidia-smi`, `netstat`, `tasklist`).

- Overlay `.tmp/T-023/tree-ctrlc.yaml` (`extends: tree-smoke.yaml`; data root `data/t023-tree-ctrlc/work`, apply roots under `data/t023-tree-ctrlc/`, budget 150). Profile check `--mode tree`: exit 0. Gate `record --run t023-tree-ctrlc ... --approved-by "2026-11-29, decision 618, user: Ok tui cho phép nha"` (1094 keys, exit 0), `check`: 0 differences, exit 0 (run with `MSYS_NO_PATHCONV=1`).
- Preflight: 0 MiB, no compute apps, port 8089 free, no `llama-server`.
- **Score `t023k-score-1`: exit 4 (the expected `not_run` filters, e.g. blur not fitted), 254.7 s** (harness `.tmp/T-023/run_score.py`). `S3 concepts: done: folder_src: ran concept_text, concepts, concept_stats, concept_scores, concept_health, committed before nothing`, `keywords from text_file 34`. VRAM baseline 0, peak 2974 MiB, 0 MiB after exit (`runs/t023-tree-smoke/ctrlc-score.vram.txt`).
- Server PID 57504 (flags N171, `server4.*.log`, `/health` 200, resident 3232 MiB), sampler PID 43904 (peak 3248 MiB, `ctrlc-tree.vram.txt`). Driver `.tmp/T-023/drive_ctrlc.py` (profile as `--profile`, keeps `SetConsoleCtrlHandler(None, False)`).
- **Run 1 `t023k-tree-1` (PID 35592): Ctrl-C delivered at 18.78 s with 62 requests seen (`--after 60`); output: `curate: interrupt received; ...`, `S3 concept_tree: failed: interrupted: KeyboardInterrupt`, `curate tree: exit 3 (a stage failed)`; elapsed 23.1 s.** The server saw 70 requests: the block in flight (the 7th, requests 61-70) finished and committed. Tables: 7 shards, 70 relation rows and 70 call rows (7 blocks of 10), all `ok`. The interrupted stage prints no folder_src summary line, so "blocks committed 7" comes from the tables and from run 2's `7 committed before`.
- **Run 2 `t023k-tree-2` (resume, PID 53840, no Ctrl-C): `folder_src: 34 concept(s), 199 pair(s), 20 block(s): 7 committed before, 8 ran, 0 re-asked (0 pair(s)); 80 labelled, 0 unlabelled; 80 request(s) sent (the probe included); contradictions: none`; then `S3 concept_tree: not_run: stopped (folder_src: BudgetExhausted: vlm.budget_calls.main is 150 and at least 150 calls were found ...)`, exit 4** (`not_run`, as allowed), 27.9 s.
- Totals: 150 requests (server log `processing task` count 150 = 70 + 80); calls table 150 rows, 150 distinct pairs, max 1 ask per pair (`.tmp/T-023/peek5.py`), all `ok`; median latency 281 ms; relations unrelated 74, sibling 64, related 9, same 3. 49 pairs of the 199 remain unasked (budget; not raised).
- Verdict: **R-031 live check met for the interrupt-and-resume path**: Ctrl-C stops the stage at a block boundary with the in-flight block committed (exit 3, `interrupted`), and the resume skips the committed blocks, asks no pair twice and continues. "First uncommitted block first" is shown only indirectly (no duplicate pair over 150 calls, 7 + 8 blocks contiguous in count); the order of blocks was not read from a log.
- Teardown: server 57504 and sampler 43904 stopped by PID; PIDs 53840, 35592, 33036 (driver), 44784 (score runner) not alive; `nvidia-smi` 0 MiB, no compute apps, port 8089 no listener. 0 paid calls, no `.secrets/` access, no Git write, no tracked file changed except this section.
- Not run: the remaining 49 pairs (budget), unchanged-rerun check on this root, `apply`. Limits: none new. New scratch: `.tmp/T-023/{tree-ctrlc.yaml,drive_ctrlc.py,run_score.py,vram_sampler.py,peek5.py}`; runs `runs/t023-tree-smoke/{t023k-*,server4.*,ctrlc-*,drive-k*}`; data `data/t023-tree-ctrlc/`; approval `.tmp/pm-state/approvals/t023-tree-ctrlc.json`.

## Carried from worktree t023fix (agy turn 1 and PM review; moved to t023b on 29/11 because the t023fix workspace ACL kept three explicit grant ACEs that the reset correctly refuses to drop)


## Source fix (decision 606)

R-IDs: R-006, R-015, R-031, R-040; decisions 89, 466, 606. Base: `9802b0c2` (`t023fix`).

### Step 0 (2026-11-29; user-approved scope, decision 606; continuing without stopping)

1. **Unknowns and failure modes:**
   - **Full set of image-only keys in `VlmSettings`:** Besides `vlm.image_max_side` and `vlm.image_resample`, `VlmSettings.from_config` (`src/curation/vlm/settings.py:191-206`) also unconditionally reads `integrity.max_image_pixels` and `vlm.image_memo_bytes`, and `_backend` (`:481, :484`) unconditionally reads `vlm.backends.<name>.accepted_image_formats` and `vlm.backends.<name>.max_request_image_bytes` (both `deploy_required` in `configs/curation.example.yaml`). Skipping only `image_resample` would leave `tree` failing on the remaining image-only keys when absent or holding sentinels.
   - **Malformed image key on the tree path (decision & rationale, following `reads.py`):** The profile loader (`curation.profile.load_profile`, `PROFILE_SPEC` in `profile/model.py`) validates schema types and bounds for every key in the YAML file regardless of run mode, so a schema-malformed image key (e.g. `vlm.image_max_side: 0`, `vlm.image_memo_bytes: -1`, `accepted_image_formats: ["bmp"]`) is **refused at profile load** before `check_mode("tree")` runs. At the mode-check (`reads.py`) and client-settings (`VlmSettings.from_config`) layers, keys a mode does not read are **neither required nor read**: sentinels (`design_required` on `vlm.image_resample`, `deploy_required` on backend image keys), absent keys in a `DictConfig`, and stage-only semantic checks (such as Pillow's `Image.Resampling` lookup for `vlm.image_resample`) are not inspected when all requested roles have `role.image is None`, matching how `reads.py` treats keys a mode does not read and how `VlmSettings.from_config` skips unused roles (`settings.py:4-5`). No default or fallback is introduced: image-only attributes become `None` on text-only `VlmSettings`/`BackendSettings`, and any image-sending path (`_prepare_data`, `_check_role`, `_check_size`, `_role_formats_accepted`) refuses `None` loudly with `VlmConfigError`.
   - **Mixed roles (text-only + image role) in one `VlmSettings`:** `needs_images = any(r.image is not None for r in role_settings.values())` ensures top-level image keys are required whenever any requested role sends images; per-backend `backend_images = any(r.image is not None for r in role_settings.values() if r.backend == role.backend)` ensures backend image keys are required for any backend with an image role and unread for a text-only backend.
   - **Hash and probe-shape invariance for `tree` profiles that hold vs omit image keys:** `VlmClient._hash_doc` (`client.py:593-628`) already sets `"image": None` when `role.image is None`, but unconditionally wrote `"accepted_image_formats": sorted(backend.accepted_image_formats)`. Omitting `"accepted_image_formats"` from `_hash_doc["backend"]` when `role.image is None` keeps all image-role hashes (S7, G, S9 aesthetic, S3 `context_writer`) byte-for-byte identical while making a text-only role's `request_hash` and probe `shape` independent of whether `accepted_image_formats` is present. `relations_stage_hash` (`concepts/tree/plan.py:96-125`) already reads no image key.
   - **`reads.py` and `test_config_key_effect.py`:** `vlm.image_max_side`, `vlm.image_resample`, `vlm.image_memo_bytes` (`reads.py:281-283, 372-374`) and `integrity.max_image_pixels` (`:181, :377`) already exclude `S3` (so `MODES["tree"] = ("CORE", "S3")` already accepts sentinels in them). However, `ReadRule("vlm.backends.*.**", bound=True)` (`:277`) binds `vlm.backends.<name>.accepted_image_formats` and `max_request_image_bytes` to `S3` via `relation_labeler`/`context_writer`. Modifying `readers()` to drop `S3` on `cloud_gemini` would make those two leaves unowned in `tests/profile/test_config_key_effect.py:variant` (where only `relation_labeler` binds `cloud_gemini`). Instead, `reads.refusals` exempts `BACKEND_IMAGE_KEYS` (`accepted_image_formats`, `max_request_image_bytes`) in `mode == TREE_MODE` (`"tree"`), preserving all stage views and `test_config_key_effect.py` while letting `--mode tree` accept `deploy_required` sentinels on backend image keys.
   - **`concepts/context.py:239`:** `context_writer` (`S3 concept_context`, run only in `score` when `create_context.enabled` is true) sends images (`role.image is not None`, enforced by `context.check_role` and `rules._context_writer`), so `VlmSettings.from_config(config, root, ("context_writer",))` continues to require and validate all six image keys. `context.py:239` reads `vlm.get("image_max_side")` and `vlm.get("image_resample")` through `_plain(...)` only when `create_context.enabled` is true and never raises on a sentinel or `None`, so `_tree`'s call to `ConceptsSettings.from_config` is unaffected.

2. **Questions:** None blocks (user decision 606 approves the scope; malformed-key behavior follows `reads.py` as stated above).

3. **Plan:**
   - Step 1: Update `src/curation/vlm/settings.py` so `VlmSettings.from_config` and `_backend` require and validate the six image-only keys iff at least one requested role (or role bound to that backend) has `role.image is not None`, leaving them `None` and unread otherwise; update `_role_formats_accepted` accordingly.
   - Step 2: Update `src/curation/vlm/client.py` so `_check_role`, `VlmClient.__init__` (`PreparedMemo`), `_hash_doc`, `_check_size`, and `_prepare_data` never require image-only fields for text-only roles (`role.image is None`), while refusing missing image settings loudly if any image path is invoked.
   - Step 3: Update `src/curation/profile/reads.py` (`refusals`) so `mode == "tree"` tolerates sentinels in `vlm.backends.<name>.{accepted_image_formats, max_request_image_bytes}`.
   - Step 4: Add unit tests in `tests/vlm/test_vlm_settings.py`, `tests/concepts/test_s3t_cli_stage.py`, and `tests/cli/test_curate_tree_mode.py`; update owning lines in `docs/stages/S7-vlm.md` and `docs/execution.md`; complete the Configuration audit and handoff.
   - Finish checks: host runs `tests/vlm`, `tests/concepts`, `tests/cli/test_curate_tree_mode.py`, and `tests/profile`; existing refusal tests pass unchanged; new tree tests pass with image keys absent and with image sentinels.

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
| --- | --- | --- | --- | --- |
| How `VlmSettings` is built and where every image-only key is read | `src/curation/vlm/settings.py:131-207, 339-349, 383-508, 561-571` (`9802b0c2`) | raw | `from_config` unconditionally parses `vlm.image_max_side`, `vlm.image_resample`, `integrity.max_image_pixels`, `vlm.image_memo_bytes`, and `_backend` unconditionally parses `accepted_image_formats` and `max_request_image_bytes` regardless of `role.image`. | source-verified |
| Whether `tree` or text-only `VlmClient` ever prepares an image | `src/curation/concepts/tree/settings.py:112-113`, `tree/plan.py:56-67, 96-125`, `tree/run.py:415-426`, `src/curation/cli/compose.py:1102-1121`, `src/curation/vlm/client.py:120-276, 585-732`, `adapters/{openai_compatible,anthropic,gemini}.py` (`9802b0c2`) | raw | `tree` enforces `role.image is None`, sends text-only `VlmRequest`s (`image=None`, `images=()`), and never calls `_prepare_data`. `_check_role:150-156`, `__init__:275`, `_hash_doc:619`, and `_check_size:673` were the only client sites touching image fields when `role.image is None`. | source-verified |
| How `concepts/context.py:239` uses image keys | `src/curation/concepts/context.py:207-274`, `src/curation/cli/compose.py:653-661`, `src/curation/profile/rules.py:129-158` (`9802b0c2`) | raw | `concept_context` (`context_writer`) sends images (`role.image is not None`, enforced by `check_role` and `rules._context_writer`); `_hash_view:239` reads `vlm.get("image_max_side")` and `vlm.get("image_resample")` through `_plain` only when `create_context.enabled` is true. | source-verified |
| How `reads.py` drives `--mode tree` and `test_config_key_effect.py` | `src/curation/profile/reads.py:46-71, 181, 277-284, 372-377, 427-440, 526-596`, `src/curation/profile/config.py:248-289`, `src/curation/profile/model.py:194-245, 718, 1134-1138`, `tests/profile/test_config_key_effect.py:25-190` (`9802b0c2`) | raw | `MODES["tree"] = ("CORE", "S3")`. Top-level image keys (`vlm.image_*`, `integrity.max_image_pixels`) already exclude `S3`, so `check_mode("tree")` accepts their sentinels. `vlm.backends.*.**` (`bound=True`) binds backend image keys (`accepted_image_formats`, `max_request_image_bytes`) to `S3`, so `refusals` must exempt them in `mode == "tree"` without unowning them in `variant`. | source-verified |
| How image-sending stages build `VlmSettings` | `src/curation/vlm/stage_settings.py:116-124`, `src/curation/vlm/stage.py:420-567`, `src/curation/aesthetic/vlm_stage.py:271-291`, `src/curation/aesthetic/vlm.py:231-255`, `src/curation/ground_truth/silver.py:230-280` (`9802b0c2`) | raw | S7 (`scorer`, `keyword_scorer`), G (`teacher`), S9 aesthetic (`aesthetic.vlm.role`), and S3 `concept_context` (`context_writer`) all use roles with `role.image is not None`, so every image key remains required and validated identically for them. | source-verified |

### Configuration impact

| Setting | Schema (`profile/model.py`) | Profile sources (`curation.example.yaml`, `curation.dev.example.yaml`) | Impact |
| --- | --- | --- | --- |
| `vlm.image_max_side` | `integer(min=1, nullable=True)` | `null` / `1024` | Required & validated in `VlmSettings.from_config` iff any requested role has `role.image is not None`; unread (`None`) for text-only role sets (`tree`). |
| `vlm.image_resample` | `text(DES)` | `design_required` / inherited `design_required` | Required & validated via `_resample` iff any requested role has `role.image is not None`; unread (`None`) for text-only role sets (`tree`). |
| `vlm.image_memo_bytes` | `integer(min=0)` | `268435456` / `268435456` | Required & validated iff any requested role has `role.image is not None`; unread (`None`, client uses `PreparedMemo(0)`) for text-only role sets (`tree`). |
| `integrity.max_image_pixels` | `integer(min=1)` | `89478485` / inherited | Required & validated in `VlmSettings.from_config` iff any requested role has `role.image is not None`; unread (`None`) for text-only role sets (`tree`). |
| `vlm.backends.<name>.accepted_image_formats` | `ListOf(enum(IMAGE_FORMAT_NAMES), min_items=1, unique=True)` or `deploy_required` | `deploy_required` (main), lists (cloud) / `[jpeg, png]` | Required & validated in `_backend` and `_check_role` iff any requested role bound to `<name>` has `role.image is not None`; unread (`None`) otherwise; `reads.refusals` exempts sentinels in `mode == "tree"`. |
| `vlm.backends.<name>.max_request_image_bytes` | `integer(DEP, min=1)` | `deploy_required` (main), ints (cloud) / `16777216` | Required & validated in `_backend` iff any requested role bound to `<name>` has `role.image is not None`; unread (`None`) otherwise; `reads.refusals` exempts sentinels in `mode == "tree"`. |

No profile key is added, removed, or renamed; no default or fallback value is added; no config file is edited.

### Steps

- Step 1 (`src/curation/vlm/settings.py`): gated `vlm.image_max_side`, `vlm.image_resample`, `integrity.max_image_pixels` and `vlm.image_memo_bytes` on `needs_images = any(role.image is not None for role in role_settings.values())`, and per-backend `accepted_image_formats` / `max_request_image_bytes` on `backend_images` for roles bound to that backend; kept all validation and error messages identical for image-sending roles and updated `_role_formats_accepted`. Next: `client.py`.
- Step 2 (`src/curation/vlm/client.py`): guarded `accepted_image_formats` in `_check_role` and `_hash_doc` on `role.image is not None`, used `PreparedMemo(0)` when `image_memo_bytes is None`, returned early in `_check_size` when `prepared` is empty, and added explicit `VlmConfigError` guards in `_check_role`, `_check_size` and `_prepare_data` if an image path ever sees `None`. Next: `reads.py`.
- Step 3 (`src/curation/profile/reads.py`): exempted `BACKEND_IMAGE_KEYS` (`accepted_image_formats`, `max_request_image_bytes`) from sentinel refusals in `mode == TREE_MODE` (`"tree"`), preserving all stage views (`readers` / `test_config_key_effect.py`) and all non-`tree` refusals. Next: tests and docs.
- Step 4 (tests and docs): added tests in `tests/vlm/test_vlm_settings.py`, `tests/concepts/test_s3t_cli_stage.py`, and `tests/cli/test_curate_tree_mode.py`; updated owning lines in `docs/stages/S7-vlm.md` and `docs/execution.md`. Next: host test run.

## Completion report

- **Work completed:** Text-only VLM role sets (`role.image is None`, including S3 concept tree `relation_labeler`) no longer require or read the six image-only VLM keys (`vlm.image_max_side`, `vlm.image_resample`, `vlm.image_memo_bytes`, `integrity.max_image_pixels`, `vlm.backends.<name>.accepted_image_formats`, `vlm.backends.<name>.max_request_image_bytes`), and `--mode tree` tolerates sentinels in them; every image-sending stage (`S7`, `G`, `S9` aesthetic, `S3` `concept_context`) keeps identical validation and refusal messages.
- **Result and evidence:** Tests, lint (`ruff check` / `ruff format --check`), mypy, and mutant execution are `not_run` in this turn (no shell command permitted in this turn; the host runs `tests/vlm`, `tests/concepts`, `tests/cli/test_curate_tree_mode.py`, and `tests/profile` after this turn).
- **Planned mutants (3 changed lines, `not_run` in this turn):**
  - M1 (`src/curation/vlm/settings.py`, `needs_images = any(role.image is not None ...)` -> `True`): killed by `test_vlm_settings_text_only_role_does_not_require_or_read_image_keys`, `test_tree_run_without_image_keys_passes_check_requests_and_matches_full_profile`, and `test_tree_mode_accepts_image_key_sentinels_and_route_still_refuses_them`.
  - M2 (`src/curation/vlm/settings.py`, `needs_images` -> `False` or `backend_images` -> `False`): killed by `test_vlm_settings_refusal_names_the_key`, `test_vlm_settings_missing_keys_are_refused_not_defaulted`, and the image-role refusal loop in `test_vlm_settings_text_only_role_does_not_require_or_read_image_keys`.
  - M3 (`src/curation/profile/reads.py`, removing `if mode == TREE_MODE and _is_backend_image_key(path): continue` or inverting `mode == TREE_MODE` to `True`): killed by `test_tree_mode_accepts_image_key_sentinels_and_route_still_refuses_them` (tree accepts, route refuses).
- **Important changes and reasons:** `src/curation/vlm/settings.py` (gate top-level and per-backend image keys on `role.image is not None`), `src/curation/vlm/client.py` (guard image-only checks/memo/hash on `role.image is not None` and non-empty `prepared`), `src/curation/profile/reads.py` (exempt backend image keys from sentinel refusal in `mode == "tree"` without unowning leaves in `test_config_key_effect.py`), `docs/stages/S7-vlm.md` and `docs/execution.md` (owning lines).
- **Problems, risks and remaining work:** Host must run pytest (`tests/vlm`, `tests/concepts`, `tests/cli/test_curate_tree_mode.py`, `tests/profile`), ruff, mypy, and the 3 mutants above. Digest pin check via grep (`sha256` pins of `settings.py`) is `not_run` (no shell/grep tool available in this turn); source inspection confirmed S7/S9/G image-role hashes are byte-identical and `relations_stage_hash` reads no image key.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
| --- | --- | --- | --- | --- | --- |
| `vlm.image_max_side` required iff any role has `role.image is not None` | `vlm.image_max_side` | `None` or positive int when image role present; unread (`None`) when text-only | `curation.example.yaml` `null`, dev `1024` | Override: existing `test_vlm_settings_non_default_values_reach_the_settings` (333) + text-only absent `test_vlm_settings_text_only_role_does_not_require_or_read_image_keys`; Refusal: existing `REFUSALS` (`0`, `"big"`, `True`), missing on `scorer`, schema refusal `0` in `test_tree_mode_accepts_image_key_sentinels_and_route_still_refuses_them` | Configurable |
| `vlm.image_resample` required iff any role has `role.image is not None` | `vlm.image_resample` | `PIL.Image.Resampling` member when image role present; unread (`None`) when text-only | both examples `design_required` | Override: existing `test_vlm_settings_non_default_values_reach_the_settings` (`bicubic`) + text-only absent/sentinel in `test_vlm_settings_text_only_role_does_not_require_or_read_image_keys`, `test_tree_mode_accepts_image_key_sentinels_and_route_still_refuses_them`; Refusal: existing `REFUSALS` + missing on `scorer` + `route` sentinel refusal | Configurable |
| `vlm.image_memo_bytes` required iff any role has `role.image is not None` | `vlm.image_memo_bytes` | int >= 0 when image role present; unread (`None`, `PreparedMemo(0)`) when text-only | both examples `268435456` | Override: text-only absent `test_vlm_settings_text_only_role_does_not_require_or_read_image_keys`; Refusal: existing `REFUSALS` (`-1`, `True`) + missing on `scorer` | Configurable |
| `integrity.max_image_pixels` required in `VlmSettings` iff any role has `role.image is not None` | `integrity.max_image_pixels` | int >= 1 when image role present; unread (`None`) when text-only | both examples `89478485` | Override: existing `test_vlm_settings_non_default_values_reach_the_settings` (333000) + text-only absent; Refusal: existing `REFUSALS` + missing on `scorer` | Configurable |
| `vlm.backends.<name>.accepted_image_formats` required iff any role bound to `<name>` has `role.image is not None`; sentinel exempted in `--mode tree` | `vlm.backends.<name>.accepted_image_formats` | non-empty unique `IMAGE_FORMAT_NAMES` + adapter `media_types` when image role bound; unread (`None`) otherwise | main `deploy_required`, dev `[jpeg, png]` | Override: existing `test_vlm_settings_non_default_values_reach_the_settings` (`["webp", "png", "jpeg"]`) + text-only/split/anthropic in `test_vlm_settings_text_only_role_does_not_require_or_read_image_keys` and `--mode tree` in `test_tree_mode_accepts_image_key_sentinels_and_route_still_refuses_them`; Refusal: existing `REFUSALS` + missing on `scorer` + `route` sentinel refusal | Configurable (`BACKEND_IMAGE_KEYS`, `TREE_MODE` = protocol-bound) |
| `vlm.backends.<name>.max_request_image_bytes` required iff any role bound to `<name>` has `role.image is not None`; sentinel exempted in `--mode tree` | `vlm.backends.<name>.max_request_image_bytes` | int >= 1 when image role bound; unread (`None`) otherwise | main `deploy_required`, dev `16777216` | Override: text-only/split absent in `test_vlm_settings_text_only_role_does_not_require_or_read_image_keys` and `--mode tree` sentinel in `test_tree_mode_accepts_image_key_sentinels_and_route_still_refuses_them`; Refusal: missing on `scorer` + `route` sentinel refusal | Configurable (`BACKEND_IMAGE_KEYS`, `TREE_MODE` = protocol-bound) |

Retained literals added in changed runtime paths: `TREE_MODE = "tree"` and `BACKEND_IMAGE_KEYS = frozenset({"accepted_image_formats", "max_request_image_bytes"})` in `src/curation/profile/reads.py` (both `protocol-bound`: profile mode and key names); `0` in `PreparedMemo(0 if settings.image_memo_bytes is None else settings.image_memo_bytes)` in `src/curation/vlm/client.py` (`protocol-bound`: `PreparedMemo`'s documented off sentinel when no role sends images). No default or fallback added for any image stage.

## Handoff

- **Current status:** Source fix, tests, docs, and audit written in worktree `t023fix`; awaiting host test, lint, mypy, and mutant runs.
- **What was already done:** `VlmSettings.from_config`/`_backend`/`_role_formats_accepted` (`src/curation/vlm/settings.py`), `VlmClient` (`src/curation/vlm/client.py`), `reads.refusals` (`src/curation/profile/reads.py`), 3 new tests (`tests/vlm/test_vlm_settings.py`, `tests/concepts/test_s3t_cli_stage.py`, `tests/cli/test_curate_tree_mode.py`), 2 doc lines (`docs/stages/S7-vlm.md`, `docs/execution.md`), Step 0 and Configuration audit in this file.
- **What the next agent must do:** Host runs `tests/vlm`, `tests/concepts`, `tests/cli/test_curate_tree_mode.py`, `tests/profile` (including `test_config_key_effect.py`), ruff, mypy (win32/linux), and executes the 3 mutants M1-M3; send any failures back in the next turn.
- **What must not be repeated:** Re-designing `reads.readers()` to drop `S3` from `vlm.backends.*.**` (breaks `test_config_key_effect.py:variant` where only `relation_labeler` binds `cloud_gemini`).

Noticed, not done: `vlm.roles.context_writer.**` is bound to `S3` unconditionally in `reads.py:299` (separate from image keys; out of scope for decision 606).

## PM host checks and review of the source fix (recorded by the PM; the reviewer's task-file edit was blocked by its role hook)

- Host run (PM, `t023fix-tests.json`): `tests/vlm tests/concepts tests/cli/test_curate_tree_mode.py tests/profile` = 4104 passed, 3 skipped, 8 failed in 3,878.7 s; all 8 failures are `StorageKeyError` paths of 260 characters under the long default basetemp (environment limit). Rerun with a short basetemp: the 8 plus 2 more passed (10), and `tests/concepts/test_s3_overlap.py` 7 passed. ruff, mypy and mutants M1-M3: `not_run` by the PM.
- Review (Codex `codex-review`): **FAIL, two P2, both must-fix (decision 613)**. The three changed test files: 146 passed in 100.65 s.
  - **F1 (P2, blocks the goal):** a YAML `tree` profile that omits `vlm.image_resample` (or any of the six image keys) is still refused by the loader (`missing_key`, `src/curation/profile/spec.py:433`) before tree composition; the passing omission test (`tests/concepts/test_s3t_cli_stage.py:188`) deletes keys from a loaded `DictConfig`, so it bypasses the loader. Fix: allow omission at the schema layer only when no role sends an image, validate where images are sent, and add a YAML-level regression test.
  - **F2 (P2, R-031):** a mixed S7 profile (an image `scorer` on one backend, a text-only `keyword_scorer` on another) makes the S7 stage hash call `sorted(None)` for the text-only backend (`src/curation/vlm/settings.py:493`, `src/curation/vlm/stage.py:428`); before the change the configured formats were serialized. Fix: keep the old hash input byte-identical for profiles that set the keys, handle omitted formats explicitly, test both.
  - Audit confirmed by the reviewer: image roles still refuse a missing `image_max_side`, `image_resample`, `image_memo_bytes`, `max_image_pixels`, `accepted_image_formats`, `max_request_image_bytes`; the tree sentinel exemption is confined to the two backend keys; route refusal test passes.
- Next: agy fix turn 2 on F1 and F2 after the agy ACL fix (T-AGYACLFIX3) merges, since turn 1 ended with the workspace ACL error that fix addresses.

## Fix round 1 (F1, F2)

### Step 0

- **Unknowns and failure modes:** F1 and F2 are must-fix under decision 613: they block tree profiles and R-031 respectively. Schema export and mode-specific missing-key checks must agree; `integrity.max_image_pixels` is also required by decoding. A mixed-role hash must preserve configured backend formats and represent genuinely absent formats explicitly. The configured worktree `.venv` is absent; this may prevent the required pre-change digest and verification.
- **Questions:** None: decision 606 and the assignment authorize this fix; missing tooling is reported rather than installed outside the project.
- **Reader audit:** Searches covered all six names recursively in `src/curation/` and `configs/`. Readers and definitions: `profile/{enums,model,reads}`, `vlm/{settings,client,images,stage,stage_answers,stage_calibration,types,errors}`, `concepts/context`, `aesthetic/vlm`, `ground_truth/silver`, `decode/{adopt,analyse,opencv_guard,run,settings}`, and `fit/{cal_inputs,collect,pairs,vlm_confirm}`. Profiles: `curation.example.yaml`, `curation.dev.example.yaml`, `curation.dev.a6.yaml`, `curation.dev.e2elarge.yaml`, `curation.server.deploy.example.yaml`, `curation.server.proposal.yaml`. Hash/identity readers include `vlm/stage.py` (`backend_identity`, `request_identity`, `_stage_hash`), `vlm/client.py` (`_hash_doc`), `concepts/context.py`, `ground_truth/silver.py`, `aesthetic/vlm.py`, `decode/settings.py`, and fit identity keys; profile stage views also hash configured leaves via `profile/reads.py`.
- **Configuration impact:** The six existing settings and schema/profile sources are listed in the carried Configuration impact table immediately above. The fix changes presence requirements only; no new deployment choice or default is authorized. `max_image_pixels` remains required where decoding or a VLM image role reads it; backend keys remain required for each backend used by an image role.
- **Plan:** (1) Verify the missing-key and mixed-backend hash paths and capture a pre-change S7 digest. (2) Correct conditional schema presence and preserve configured image formats in backend identity, with loader-level and mixed-backend regressions. (3) Run the requested targeted suites, scratch mutants, lint and mypy; report exact results and audit rows. Completion requires the digest pin and every specified check.

### Progress

- Step 1: Confirmed `Obj._check` refuses missing keys before tree composition and `backend_identity` calls `sorted` on the `None` assigned to text-only backends. The worktree `.venv/Scripts/python.exe` does not exist; verifying the configured interpreter before any runtime edit.
- Step 2: Platform rules authorize the canonical project `.venv` for worktrees; import origin verified as this worktree's `src/curation/__init__.py`. F2 partial patch preserves configured formats and gives missing formats an explicit `None` identity. Next: F1 and full verification remain outstanding.
- QA continuation: F2 mixed-backend S7 hash test passed; a scratch comparison using HEAD's actual `settings.py` and `stage.py` against the worktree and the same synthetic ready profile derived from tracked examples produced `sha256:763a02ca5a3aac714efdd8e2c242ea06f0dbb7fce70131858f87672045131574` for both. This is not a digest of an unmodified tracked profile: the tracked dev example cannot build S7 settings because `vlm.roles.scorer.sampling.seed` is `design_required`.
- F1: `Obj` retains image-key `missing_key` errors unless all configured roles explicitly send no image; S0 modes retain `integrity.max_image_pixels`. Standalone YAML loader regressions pass for all six keys and all keys omitted (7 tests), including image-role and S0 refusal. Next: mutants and required suites.
- QA continuation mutants: 3 scratch-source mutations detected by 3 focused probes (`.tmp/t023c1/test_mutants.py`): text-only gate, S0 guard and absent-format hash; `3 passed`. These are mutation probes, not a run of the regular suite against each mutant. The combined requested suite started through `test_slot.py`; its final result is recorded below when complete.
- QA continuation checks completed: combined `tests/vlm`, `tests/profile`, `tests/concepts/test_s3t_cli_stage.py`, `tests/cli/test_curate_tree_mode.py`, Python test files matching `configs/`, and hash-pin search results: **4222 passed, 9 skipped** in 2967.92 s; limiter and `.tmp/b` used. An attempted stop of the recorded limiter PID 51304 was denied by Windows, so the run was allowed to finish. The names `test_evidence_hash_scopes` and `test_json_depth` were not found in tracked files, `tests`, or `tools`; those named checks are `not_run`.
- Tracked-profile hash: `configs/curation.dev.a6.yaml`, the unchanged file and its tracked extends chain, loaded through `load_profile`; `StageSettings.from_config`; HEAD `settings.py` and `stage.py` from `git show` vs worktree. Both `_stage_hash` values are `sha256:747ad3edc2fbf46ceb1fe7f3592792290dfd95d7e96065945a01f389085fb804`, using the same synthetic all-zero calibration digest (A6 collects calibration). The scratch comparison and ready-profile pin: `2 passed`; the new tracked-profile pin: `1 passed`.
- Final static checks: `ruff check` on changed Python files: `All checks passed!`; `ruff format --check`: `8 files already formatted`; `mypy` on `profile/{problems,load,spec}.py` and `vlm/{settings,stage}.py`: `Success: no issues found in 5 source files`.
- Remaining contract limitation: `Obj._json()` and the checked-in exported JSON Schema still list the image keys as unconditionally required, while the runtime loader admits the documented text-only omission. An external JSON Schema validator will therefore reject such a runtime-valid profile. Updating the checked-in contract is outside the brief's file scope; this is unresolved and the work is not ready for acceptance.

### QA continuation configuration audit

| Operational value | Validated profile path | Validation and profile | Override and refusal evidence | Class |
| --- | --- | --- | --- | --- |
| Image size | `vlm.image_max_side` | Positive integer or null; `configs/curation.dev.example.yaml` | Existing settings non-default test; new YAML omission/image-role refusal | configurable |
| Image resampling | `vlm.image_resample` | Resampling name; `configs/curation.example.yaml` | Existing settings non-default/refusal test; new YAML omission/image-role refusal | configurable |
| Prepared-image memo | `vlm.image_memo_bytes` | Nonnegative integer; `configs/curation.example.yaml` | `test_resopt_image_memo_bytes_override_decides_whether_one_image_is_prepared_once`; `test_vlm_settings_refusal_names_the_key`; new YAML omission/image-role refusal; combined run pending | configurable |
| Image pixel limit | `integrity.max_image_pixels` | Positive integer; `configs/curation.example.yaml` | Existing settings non-default/refusal test; new YAML omission/image-role and S0 refusal | configurable |
| Accepted formats | `vlm.backends.<name>.accepted_image_formats` | Nonempty unique format list or deployment sentinel; `configs/curation.dev.example.yaml` | Existing non-default/refusal test; new mixed-backend stage identity and YAML omission/image-role refusal | configurable |
| Image request bytes | `vlm.backends.<name>.max_request_image_bytes` | Positive integer or deployment sentinel; `configs/curation.dev.example.yaml` | `test_ctxgen_the_byte_cap_refuses_before_any_count_and_admits_the_exact_limit`; new YAML omission/image-role refusal; combined run pending | configurable |

The key strings and `missing_key`/`S0` mode identifier in the conditional schema check are protocol-bound. The omission marker `None` in S7 backend identity is the canonical JSON null for an absent value (protocol-bound). Final acceptance still requires the complete requested suite and audit evidence.

### Completion report (partial)

- **Work completed:** `src/curation/vlm/settings.py` retains concrete formats for a text-only backend, and `src/curation/vlm/stage.py` serializes omitted formats as null. `tests/vlm/test_vlm_settings.py` exercises mixed backends with concrete and omitted formats. F1 remains unfixed; F2 is not complete without the requested stage-hash digest pin and broader checks.
- **Result and evidence (unit):** canonical project Python, `test_slot.py -- <python> -m pytest -p no:cacheprovider tests/vlm/test_vlm_settings.py -q --basetemp=<worktree>/.tmp/b`: 128 passed, 1 failed; failure was sentinel handling in the first patch. After correction, the failed test and new mixed-backend test: 2 passed. `ruff check src/curation/vlm/settings.py src/curation/vlm/stage.py tests/vlm/test_vlm_settings.py`: `All checks passed!`; `ruff format --check` on the same files: `3 files already formatted`; `mypy src/curation/vlm/settings.py src/curation/vlm/stage.py`: `Success: no issues found in 2 source files`.
- **Not run:** full requested suites and config sweep, pre/post digest pin, mutants, live model/GPU/network. No claim of hash byte identity is made. Schema behavior requires a correct conditional presence design and regression through the real YAML loader; no schema patch has been made.
- **Problems and limits:** Both review findings are must-fix (decision 613). F1 still rejects omitted keys; F2 has only partial unit coverage. The requested configuration audit remains incomplete and this change is not ready for acceptance.
- **Cleanup:** `.tmp/b` and `.tmp/t023c1` remain: the policy rejected the `Remove-Item -LiteralPath ... -Recurse -Force` command. Both resolved inside this worktree; the prior scan reported no reparse points. Do not retry a policy denial in this session.

### Configuration audit (partial)

| Operational value | Validated path | Example | Override and refusal | Class |
| --- | --- | --- | --- | --- |
| Backend formats / identity | `vlm.backends.<name>.accepted_image_formats` | `configs/curation.dev.example.yaml` | Mixed-backend concrete/omitted unit test passed; pinned S7 digest and full refusal suite not run on final bytes | configurable |
| Remaining five image settings | Carried Configuration impact table | Shipped examples | Conditional schema omission and loader regression not implemented | configurable; audit incomplete |

### Handoff

- **Current status:** IMPLEMENTING; partial fix, not ready for review.
- **What was already done:** both failures confirmed, reader inventory recorded, F2 partial patch and targeted tests as above.
- **What the next agent must do:** implement F1 with schema and loader regression; capture and verify S7 digest against pre-change behavior; finish all requested suites, mutants, configuration audit, and cleanup.
- **What must not be repeated:** treating a `DictConfig` deletion as a YAML-loader test; reporting the pre-correction full-file run as passing; using `_get` to inspect a tolerated sentinel.

## Worker completion

- [x] **Changes:** Implemented F1 and F2, pinned the S7 hash, and regenerated the profile schema with conditional image-key requirements.
- [x] **Checks:** Latest scoped schema suite 3011 passed, 9 skipped; 2/2 scratch mutation probes detected; exporter check, Ruff, format and mypy passed. Earlier 4222-test results remain recorded above.
- [x] **Cleanup:** `.tmp/b` and `.tmp/t023c1` remain for PM cleanup because the previous removal was policy-denied; all started runs completed.
- [x] **Remaining:** Review the delta and locate `test_evidence_hash_scopes` and `test_json_depth` if available; S0 pixel-limit presence is enforced by the loader because the JSON document contains no run mode.

## Fix round 1, schema export

### Step 0

- **Unknowns and failure modes:** The draft 2020-12 condition must cover all configured roles; the exported schema has no run-mode argument, so the loader must still enforce the S0 pixel-limit requirement. Preserve role references, sentinel handling and all unrelated required fields. This discrepancy is a must-fix under decision 613.
- **Questions:** None; the QA feedback approves the scope and continuation.
- **Plan:** (1) Correct only the six generated presence rules, preserving their role condition and documenting the S0 gate. (2) Regenerate, check the export and test resolved YAML, a shipped profile and unrelated missing keys. (3) Run scratch mutants, the scoped tests and static checks; complete the audit and handoff.
- **Configuration impact:** No runtime operational value changes. The schema representations of `vlm.image_max_side`, `vlm.image_resample`, `vlm.image_memo_bytes`, `integrity.max_image_pixels`, and backend `accepted_image_formats` and `max_request_image_bytes` must match the existing loader gate and six-row audit above; examples remain unchanged.
- **Research evidence:** Project-owned `profile/export.py`, `Obj._check`, `_text_only_image_omissions`, and the existing `jsonschema` validator are source-verified; no external API is introduced.

### Progress

- Step 1 in progress: inspect the generated backend mapping and schema tests, then implement the six conditional presence rules.
- Step 1–3: generated schema now uses a draft 2020-12 `if`/`then` over all configured roles; the mode-only S0 pixel requirement is described as loader-enforced. Export `--write` and `--check` exit 0; resolved YAML regression passes. Two scratch mutation probes detected the text-only and backend-image requirement mutants (2/2). Initial mutant collection failed twice from a missing test-helper import path, corrected in scratch; no product test failed.
- Step 4: the limiter ran `pytest -p no:cacheprovider -n 2 tests/profile <test files matching profile.v0.schema, profile.export or configs/> -q --tb=short --basetemp=<worktree>/.tmp/b`: **3011 passed, 9 skipped in 864.17 s**. The separate resolved-YAML regression passed once before that suite. `test_evidence_hash_scopes` and `test_json_depth` remain not found in `tests`, `tools`, or the tracked file list.
- Final checks: `python -B -m curation.profile.export --dir contracts/schemas --write` and `--check` both exited 0; `ruff check src/curation/profile/export.py tests/profile/test_schema_export.py`: `All checks passed!`; `ruff format --check` on those files: `2 files already formatted`; `mypy src/curation/profile/export.py`: `Success: no issues found in 1 source file`.

### Configuration audit

| Operational value | Validated configuration path | Validation and profile | Override and refusal evidence | Class |
| --- | --- | --- | --- | --- |
| Image size | `vlm.image_max_side` | Positive integer or null; dev example | `test_text_only_yaml_image_key_presence_matches_export`; `test_image_roles_still_require_each_image_key_in_export`; prior `test_vlm_settings_non_default_values_reach_the_settings` | configurable |
| Resampling | `vlm.image_resample` | Resampling name; main example | Same export tests and prior `test_vlm_settings_non_default_values_reach_the_settings` / `test_vlm_settings_refusal_names_the_key` | configurable |
| Prepared-image memo | `vlm.image_memo_bytes` | Nonnegative integer; main example | Same export tests and prior `test_resopt_image_memo_bytes_override_decides_whether_one_image_is_prepared_once` / `test_vlm_settings_refusal_names_the_key` | configurable |
| Image pixel limit | `integrity.max_image_pixels` | Positive integer; main example; S0 presence remains loader-enforced | Same export tests, including S0 `missing_key`, and prior `test_vlm_settings_non_default_values_reach_the_settings` / `test_vlm_settings_refusal_names_the_key` | configurable |
| Accepted image formats | `vlm.backends.<name>.accepted_image_formats` | Nonempty unique list or deployment sentinel; dev example | Same export tests and prior `test_vlm_settings_non_default_values_reach_the_settings` / `test_vlm_settings_refusal_names_the_key` | configurable |
| Request image bytes | `vlm.backends.<name>.max_request_image_bytes` | Positive integer or deployment sentinel; dev example | Same export tests and prior `test_ctxgen_the_byte_cap_refuses_before_any_count_and_admits_the_exact_limit` / `test_vlm_settings_missing_keys_are_refused_not_defaulted` | configurable |

The export's schema paths, JSON Schema keywords and key names are protocol-bound; no deployment choice, runtime behavior or default changed. Prior behavior tests were covered by the earlier 4222-test run; the new export tests passed in the 3011-test run.

### Completion and handoff

- **Work completed:** `src/curation/profile/export.py` expresses the loader's all-roles image condition in draft 2020-12; `contracts/schemas/profile.v0.schema.json` was regenerated only by the exporter; `tests/profile/test_schema_export.py` verifies resolved text-only YAML, shipped example, unrelated required key and all six image-role refusals.
- **Result and evidence:** 3011 passed, 9 skipped; 2/2 scratch mutants detected by probes; exporter check, Ruff, format and mypy passed as above. Two requested named tests were not found; live model/GPU/network calls `not_run` (outside scope).
- **Current status:** REVIEWING. **What was already done:** schema parity for image-role presence, runtime S0 loader guard, scoped tests and audit. **What the next agent must do:** review the delta and locate the two unavailable named tests if they exist elsewhere. **What must not be repeated:** the earlier 4222-test run, the denied scratch cleanup, or completed checks on unchanged bytes.
- **Cleanup and limits:** `.tmp/b` and `.tmp/t023c1`, including scratch mutant sources, remain for PM cleanup after the previously denied removal; no process remains running. The JSON document has no execution mode, so `integrity.max_image_pixels` for S0 is enforced by the loader and documented in the schema, not independently by JSON Schema.

## Worker completion — QA continuation

- [x] **Changes:** F1 runtime loader conditional and YAML regressions; F2 hash handling and mixed-backend regression; HEAD digest pinned for tracked A6 and a ready derived profile. Prior worker-completion statements above are historical.
- [x] **Checks:** 4222 passed, 9 skipped in the combined run; tracked digest probe and both pins passed; three scratch mutation probes detected three mutants; Ruff and mypy passed as recorded above. Two named test files were not found.
- [x] **Cleanup:** `.tmp/b` and `.tmp/t023c1` remain, including the scratch HEAD and mutant sources and probe scripts. Prior cleanup was policy-denied and was not retried. All started tests completed and released their slots.
- [x] **Remaining:** The schema discrepancy was resolved in the schema-export section above. Locate the two unavailable named tests and review the delta. **Current status:** REVIEWING. **What must not be repeated:** the 49-minute combined run on unchanged bytes, the denied stop or cleanup, or treating the synthetic calibration digest as live evidence.

## Worker completion

- [x] **Changes:** Regenerated the profile schema with conditional image-key requirements and added schema regression tests.
- [x] **Checks:** 3011 passed, 9 skipped; two scratch mutation probes detected both mutants; export check, Ruff, format and mypy passed.
- [x] **Cleanup:** `.tmp/b` and `.tmp/t023c1` remain for PM cleanup following the prior policy denial; all started runs completed.
- [x] **Remaining:** Review the delta and locate the two unavailable named tests if present elsewhere; S0 pixel-limit presence remains loader-enforced.

## Review 2 of fix round 1 (Claude reviewer, 2026-11-29; delta vs `be1292b0`, read only)

**Verdict: PASS.** No P0-P2. Two P3 (Limits, no fix round, decision 613).

**Step 0:** unknowns: hash identity for profiles that set the keys, schema/loader parity, silent defaults. Questions: none. Plan: read the delta, re-measure the A6 hash on old code, run the slot suite, 2 mutants.

**Checks (this review, on these bytes)**
- Slot run: `test_slot.py -- <venv python> -B -m pytest -q -p no:cacheprovider -n 2 --basetemp=<wt>/.tmp/r2/bt tests/vlm/test_vlm_settings.py tests/profile/test_schema_export.py tests/vlm/test_s7s_stage.py` = **772 passed in 199.11 s**; import origin asserted (worktree `src`).
- `python -B -m curation.profile.export --dir contracts/schemas --check`: exit 0 (file is generated, not hand-edited).
- Independent hash re-measure (scratch overlay: worktree `src` with `vlm/{settings,stage,client}.py` from `be1292b0`, `PYTHONPATH` override): `configs/curation.dev.a6.yaml` through `load_profile` + `StageSettings.from_config` + `_stage_hash(.., "sha256:"+"0"*64)` = `sha256:747ad3edc2fbf46ceb1fe7f3592792290dfd95d7e96065945a01f389085fb804` on both old and new code. Identical.
- Mutants (scratch copy, run with `-o pythonpath=<scratch src>` because `pyproject.toml` `pythonpath=["src"]` otherwise shadows `PYTHONPATH`; my first run used unmutated code and is discarded): M1 `spec.py` `if not decode:` -> `if True:` (S0 pixel guard dropped): killed by `test_text_only_yaml_image_key_presence_matches_export`. M2 `stage.py` omitted formats `None` -> `[]`: killed by `test_mixed_backends_preserve_or_omit_formats_in_stage_identity`. 2/2 killed; third not run (implementer's 3/3 and 2/2 cover the others).
- Not run: full suite, class sets (not applicable), ruff/mypy (PM evidence), live calls.

**1. F1 holds.** `_text_only_image_omissions` (`spec.py:455`) runs once at the root `Obj`, and drops `missing_key` only when `vlm.roles` is non-empty and every role has `image` present and null. One image role, or a role without the `image` key, keeps all six refusals (`test_yaml_text_only_profile_omits_image_keys_but_image_roles_refuse`, six parametrized keys, through `load_profile`). Only the six named paths are removed (three `vlm.*`, `integrity.max_image_pixels`, the two backend keys at depth 4). `integrity.max_image_pixels` is kept when `MODES[mode]` contains `S0` (`score`), proven by the `mode="score"` refusal assertion and by M1. `tree` sentinel exemption stays limited to the two backend keys (`reads.py:546`). No other key loosened.

**2. F2 and R-031 hold.** For an image-scorer profile, `needs_images` is true, so image side, resample, pixels, memo and every backend's formats are read exactly as before; `backend_identity` sorts the same list: A6 digest identical (above). Mixed two-backend: a text-only backend keeps its configured formats when it is a list (`settings.py:491-497`), `None` only when omitted or a sentinel; identity is `sorted(list)` or JSON null, both deterministic. Answer keys (`client.py:_hash_doc`) are unchanged for text-only roles (formats are added only for image roles).

**3. Schema parity holds.** The `if` (`export.py:76`) is true unless every role is `{image: null}`; roles has five required fixed names in both schema and loader, so the empty-roles case (where the two would differ) cannot occur. `then` requires the three `vlm` keys, the two keys on every backend and `max_image_pixels`: the same set the loader requires when any role sends an image. Every profile the loader admits validates (text-only: keys optional; image: keys required in both); the one intended asymmetry is `max_image_pixels` for a text-only profile in `score`, which the loader refuses and the schema accepts (the schema has no run mode; stated in the property description and tested). Shipped example validates; unrelated missing key still rejected; each of the six keys missing under an image role rejected (`test_image_roles_still_require_each_image_key_in_export`).

**4. Configuration audit.** No new default: absent keys are never replaced by a value; they become `None` only where no requested role reads them, and image roles refuse (`check_requests`/`client.py:151,680,707`, tests above). Literals: `TREE_MODE`, `BACKEND_IMAGE_KEYS` (protocol-bound, classified in `reads.py`), the six key strings and `"S0"` (protocol-bound), `None` hash marker (protocol-bound). No `defect`.

**Findings (both P3, Limits)**
- **P3-1** `src/curation/vlm/settings.py:196-205`, `stage.py:445,483`, `aesthetic/vlm.py:248`: when every requested role is text-only, `image_max_side`, `image_resample`, `max_image_pixels` become `None` even if the profile sets them, so an S7 stage hash or aesthetic identity built from only text-only roles differs from `be1292b0`. Impact: none in shipped profiles (S7 `scorer` and the aesthetic role send images; the tree role has no such hash). Expected: unchanged. Minimal fix if ever needed: read the keys when present.
- **P3-2** `src/curation/ground_truth/silver.py:273`: `sorted(backend.accepted_image_formats)` raises `TypeError` for a text-only `teacher` whose backend omitted the formats (now loader-admissible in an all-text profile); before, the key was always required. Impact: unclear error text in a nonsensical config (silver judging needs images). Expected: a named `VlmConfigError`.

**Noticed, not done:** `test_evidence_hash_scopes` and `test_json_depth` absent in this checkout (already reported). **Cleanup:** my `.tmp/r2` removed; `.tmp/b`, `.tmp/t023c1`, `.tmp/codex-run` are the implementer's, left for the PM. No process left running.

## P3-2 fix (agy)

### Step 0 (user-approved scope: T-023 implementation, decisions 605, 613; continuing without stopping)

1. **Unknowns and failure modes:**
   - Error class choice: `GroundTruthConfigError` (`src/curation/ground_truth/errors.py:10`, subclass of `GroundTruthError`) vs `VlmConfigError` (`src/curation/vlm/errors.py:10`, subclass of `VlmError`). Source-verified `src/curation/ground_truth/silver_cli.py:106` catches `(ProfileError, GroundTruthError, StorageError, VlmError)` and prints `refused: <exc>` with exit 2; `T-023-tree-mode.md:479` specifies `VlmConfigError`, matching `vlm/client.py:152,708`.
   - `tests/ground_truth/test_silver.py:236` has `"image_none": {"image": None}` in `ANSWER_SETTINGS` (with `accepted_image_formats=("jpeg", "png")`); refusing `spec.image is None` inside `Teacher.from_vlm` would break that existing test and make `silver.py:254-255` dead code, whereas refusing `backend.accepted_image_formats is None` targets the exact P3-2 crash site while leaving image-backend fingerprints and `"image_none"` untouched.
   - Tool execution: `run_command` is denied by `agy_guard` for this role (`command is not on the role allowlist`); the backend/PM runs `tests/ground_truth/test_silver.py` after the turn, so pytest and live 3-way mutant runs are `not_run` here.
2. **Questions:** none blocking.
3. **Plan:**
   - Class audit across `src/curation` for `accepted_image_formats`, `image_resample`, `max_image_pixels`.
   - Refuse `backend.accepted_image_formats is None` in `Teacher.from_vlm` (`src/curation/ground_truth/silver.py`) with `VlmConfigError` naming role and backend, before any request or table write.
   - Add refusal test + passing control in `tests/ground_truth/test_silver.py`.
   - Finish line: `silver.py` refuses text-only teacher backend with `VlmConfigError` naming role and backend; image-backend fingerprint unchanged; class audit and `Configuration audit` recorded; PM test run passes.

### Class audit (`src/curation`, outside image path)

Read-only source audit of `accepted_image_formats`, `image_resample`, and `max_image_pixels` across `src/curation`:

| Site | Field & operation | Reachable by image-less backend? | Verdict |
| --- | --- | --- | --- |
| `src/curation/ground_truth/silver.py:273` | `sorted(backend.accepted_image_formats)` in `Teacher.from_vlm` | Yes (`accepted_image_formats` is `None` for text-only backend) | **Defect (P3-2)**: fix with `VlmConfigError` before `_digest` |
| `src/curation/ground_truth/silver.py:258-259` | `settings.image_resample`, `settings.max_image_pixels` in `_digest` dict | No (guarded by `None if spec.image is None else ...`; scalar JSON values) | Safe, no change |
| `src/curation/vlm/settings.py:199-205,491-499` | `VlmSettings.from_config`, `_backend` | Yes (`None` when `needs_images` is false; `_image_formats` validates non-empty list/tuple when present) | Safe, no change |
| `src/curation/vlm/settings.py:589-594` | `role.image.format not in accepted` in `_role_formats_accepted` | No (`if role.image is None: continue`, and checks `if accepted is None`) | Safe, no change |
| `src/curation/vlm/client.py:150-160` | `for name in backend.accepted_image_formats` in `_check_role` | No (`if role.image is not None` and explicit `if backend.accepted_image_formats is None` refusal) | Safe, no change |
| `src/curation/vlm/client.py:600-606,618-619` | `image_resample`, `sorted(backend.accepted_image_formats or ())` in `_hash_doc` | No (`role.image is not None` guard + `or ()`) | Safe, no change |
| `src/curation/vlm/client.py:706-714` | `sorted(raw_accepted)`, `image_resample`, `max_image_pixels` in `_prepare_data` | No (`role.image is not None` path + explicit `None` refusal) | Safe, no change |
| `src/curation/vlm/stage.py:428-430` | `sorted(b.accepted_image_formats)` in `backend_identity` | Yes, guarded (`if b.accepted_image_formats is not None else None`) | Safe, no change |
| `src/curation/vlm/stage.py:446-447,484-485,563` | `image_resample`, `max_image_pixels` in `request_identity`, `_stage_hash`, `ask_key_of` | Yes, scalar JSON values only (no `sorted`/`len`/`in`/iteration) | Safe, no change |
| `src/curation/aesthetic/vlm.py:249-250` | `image_resample`, `max_image_pixels` in `role_identity` | Yes, scalar JSON values only (already tracked as P3-1 Limit) | Safe, no change |
| `src/curation/concepts/context.py:239` | `vlm.get("image_resample")` in `_hash_view` | No (reads raw profile dict; `check_role` refuses `role.image is None`) | Safe, no change |
| `src/curation/decode/settings.py:232` | `max_image_pixels=_int(integrity, "integrity", "max_image_pixels", 1)` | No (`spec.py:472-473` keeps `integrity.max_image_pixels` required for S0 modes) | Safe, no change |

### Research required before code

None: pure project-owned code fix; external libraries are unchanged, and callers (`silver_cli.py`, `vlm/settings.py`, `vlm/errors.py`, `ground_truth/errors.py`) are source-verified directly in the workspace.

### Configuration impact

None: no profile key, schema, default, or digest-pinned input is added or changed. Only a missing-`accepted_image_formats` error path in `Teacher.from_vlm` (`src/curation/ground_truth/silver.py`) is converted from `TypeError` to `VlmConfigError`.

### Steps

- Step 1 (class audit & Step 0): read `silver.py`, `vlm/settings.py`, `vlm/client.py`, `vlm/stage.py`, `aesthetic/vlm.py`, `concepts/context.py`, `decode/settings.py`, `silver_cli.py`, `test_silver.py`; logged Step 0, class audit, and Configuration impact.
- Step 2 (code & test edits): added `VlmConfigError` refusal in `src/curation/ground_truth/silver.py:247-252` when `backend.accepted_image_formats is None`; added `test_a_text_only_teacher_backend_is_refused_before_any_request` in `tests/ground_truth/test_silver.py:280-305` (with passing control).

### Completion report

- **Work completed:** P3-2 fixed in `src/curation/ground_truth/silver.py:247-252` (`VlmConfigError` import at `:37`); regression refusal test and passing control added in `tests/ground_truth/test_silver.py:280-305` (`VlmConfigError` import at `:65`); class audit completed across `src/curation`.
- **Result and evidence:** Source-verified fix and caller error handling (`silver_cli.py:106` catches `VlmError`, parent of `VlmConfigError`, printing `refused: ...` and returning exit code 2). Runtime test/lint/mutant commands could not run in this session (`run_command` denied by `agy_guard: command is not on the role allowlist`); the backend/PM runs `tests/ground_truth/test_silver.py` after the turn.
- **Important changes and reasons:** Checked `backend.accepted_image_formats is None` rather than `spec.image is None` so the existing `ANSWER_SETTINGS["image_none"]` test (`test_silver.py:236`) and `silver.py:261-262` remain intact while fixing the `TypeError` at `silver.py:280` (`273` before edit); `_digest({...})` was left untouched so stored silver fingerprints are unchanged.
- **Problems, risks and remaining work:** `tests/ground_truth/test_silver.py`, `ruff`, `mypy`, and the 3-way mutation check are `not_run` in this session due to `agy_guard`; PM/backend execution is required to confirm green tests and kill the 3 planned mutants (`drop`, `invert`, `wrong field`). Also note: `test_silver.py` asserts `control.request_fingerprint.startswith("sha256:")` and equivalence across format order rather than a hardcoded SHA-256 hex literal (none existed in the repo and no Python process could run here to compute one).

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
| --- | --- | --- | --- | --- |
| Does `silver_cli.py` report `VlmConfigError` cleanly? | `src/curation/ground_truth/silver_cli.py:82-108` | Raw file | Catches `(ProfileError, GroundTruthError, StorageError, VlmError)` and prints `refused: {exc}` with exit 2; `VlmConfigError` subclasses `VlmError` (`src/curation/vlm/errors.py:10`). | source-verified |
| How does `VlmSettings` admit an image-less teacher backend? | `src/curation/vlm/settings.py:183-217,491-499` | Raw file | When requested roles have `image is None`, `accepted_image_formats` is `None` unless configured as a list/tuple. | source-verified |
| Does `test_silver.py` rely on `Teacher.from_vlm` accepting `image=None`? | `tests/ground_truth/test_silver.py:236,250-255` | Raw file | Yes: `ANSWER_SETTINGS["image_none"]` passes `image=None` with `accepted_image_formats=("jpeg", "png")`. | source-verified |

### Configuration audit

No profile key, schema, or default was added or changed.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
| --- | --- | --- | --- | --- | --- |
| Teacher requires image-capable backend (`accepted_image_formats` non-null) | `vlm.backends.<backend>.accepted_image_formats` (via `Teacher.from_vlm` on `vlm.roles.<role>`) | `VlmSettings.from_config` (`_image_formats`); `Teacher.from_vlm` refuses `None` with `VlmConfigError` | `configs/curation.dev.example.yaml` (`accepted_image_formats: [jpeg, png, webp]`) | Override: `test_an_answer_affecting_setting_changes_the_request_fingerprint["accepted_image_formats"]`; Refusal: `test_a_text_only_teacher_backend_is_refused_before_any_request` (`not_run` here, PM runs post-turn) | `protocol-bound` (`silver judging sends images` refusal message & `VlmConfigError` contract) |

### Checks and mutants

- Backend turn 001 run (`tests/ground_truth/test_silver.py` + `tests/ground_truth/test_silver_cli.py`, `rc=1`): **55 passed** (including `test_a_text_only_teacher_backend_is_refused_before_any_request`), **14 failed** (`test_silver.py`), **3 errors** (`test_silver_cli.py` `world` fixture). All 14 failures and 3 errors are `StorageKeyError` (`284 characters, over the Windows limit of 259`) caused by the host runner's long `--basetemp` (`...\worktrees\agyf1\.tmp\codex-run\agy-test-agyf1-b86886b3b0\tmp\...`), not by P3-2 (matches `T-023-tree-mode.md:158,172`, which requires `--basetemp=<wt>/.tmp/<1-2 chars>` on Windows).
- `ruff check`, `ruff format --check`, `mypy`: `not_run` (`run_command` denied by `agy_guard`).
- 3-way mutation check on `silver.py:247` (`if backend.accepted_image_formats is None:`): `not_run` (`run_command` denied by `agy_guard`; 0/3 run). Planned mutants for PM verification: (1) drop condition -> `TypeError` instead of `VlmConfigError`; (2) invert (`is not None`) -> passing control fails with `VlmConfigError`; (3) wrong field (e.g. `spec.image is None` or `backend.model_revision is None`) -> fails on `teacher_spec(backend_over={"accepted_image_formats": None})` or passing control.

### PM checks (29/11, after the agy turns)

All checks ran in the `agyf1` worktree with `--basetemp=.tmp\b` under the worktree. The backend runner's long basetemp caused the `StorageKeyError` above. That is a harness limit, not a defect of this change.

| Check | Result |
| --- | --- |
| `tests/ground_truth/test_silver.py` + `test_silver_cli.py` | 72 passed |
| `ruff check`, `ruff format --check` | clean |
| `mypy` (`silver.py`, `test_silver.py`) | clean |

Mutants of `silver.py:247` (`.tmp/pm-scripts/mut_agyf1.ps1`, `test_silver.py`): 3 of 3 killed. The file was restored after each mutant.

| Mutant | Result |
| --- | --- |
| drop | 1 failed |
| invert | 21 failed |
| wrong field `spec.image is None` | 2 failed |

### Handoff

- **Current status:** Code and test edits are complete in the worktree (`agyf1`) and unchanged since turn 1. The backend turn 001 test run hit Windows 259-char `StorageKeyError` (284 chars) on 14 `test_silver.py` tests and 3 `test_silver_cli.py` fixture setups due to the runner's long `--basetemp` path, while 55 tests (including the new refusal test) passed.
- **What was already done:** Audited `accepted_image_formats`, `image_resample`, and `max_image_pixels` across `src/curation`; added `VlmConfigError` refusal in `src/curation/ground_truth/silver.py:247-252`; added `test_a_text_only_teacher_backend_is_refused_before_any_request` in `tests/ground_truth/test_silver.py:280-305`; diagnosed the `StorageKeyError` in `brief-002.md` against `src/curation/storage/keys.py:190-196,225` and `tests/ground_truth/conftest.py:42`.
- **What the next agent must do:** PM: re-run `tests/ground_truth/test_silver.py` and `tests/ground_truth/test_silver_cli.py` with a short `--basetemp` (e.g. `<wt>/.tmp/bt`, per line 158/172), plus `ruff check`, `ruff format --check`, `mypy`, and the 3-way mutation check on `silver.py:247`.
- **What must not be repeated:** Do not modify `src/curation/storage/keys.py` (`WINDOWS_MAX_PATH_CHARS = 259`) or `tests/ground_truth/conftest.py` to work around a long runner `--basetemp`; do not refuse `spec.image is None` inside `Teacher.from_vlm` without updating `ANSWER_SETTINGS["image_none"]` in `tests/ground_truth/test_silver.py:236`; do not touch `_digest({...})` in `silver.py:255-286`.
