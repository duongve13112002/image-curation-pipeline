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
  tree: {agent_review: false, pair_block: 10}   # 43 concepts x 10 neighbours: at most 430 pairs, 43 to 215 blocks
vlm:
  backends: {main: {base_urls: ["http://127.0.0.1:8089/v1"]}}
  budget_calls: {main: 60}                       # run 1: a small pair budget; the stop leaves the open block uncommitted
  roles:
    relation_labeler: {max_tokens: 32, sampling: {temperature: 0.0, top_p: 1.0, top_k: 0, min_p: 0.0, presence_penalty: 0.0, frequency_penalty: 0.0, repetition_penalty: 1.0, seed: 0, stop: []}, reasoning: {mode: "off", effort: backend_default, budget_tokens: null, template_kwargs_key: enable_thinking}}   # the dev example values (the smoke profile's are load-only)
```
(If `apply.journal` is not a key of this schema, drop it; check with `python -m curation.profile --help` then `--mode tree` on the overlay before the go.)

Commands (project root, `.venv` python, `-B`; PIDs recorded; run guide `docs/run-guide.md`):
0. `python -B -m curation.profile <overlay> --project-root . --mode tree` (exit 0 expected); `python -B tools/agent-workflow/run_approval_gate.py check --run t023-tree-smoke --profile .tmp/T-023/tree-smoke.yaml` (expect REFUSED for a scratch profile, as T-RCON-SMOKE line 33; record/approve only with the user's go).
1. Preflight: `nvidia-smi` (VRAM per device, compute apps), port 8089 free, `verify_models.py` as T-RCON-SMOKE b.
2. `python -B -m curation score --profile .tmp/T-023/tree-smoke.yaml --project-root . --run-id t023-score-1` with `vram_sampler.py`; teardown check (VRAM back to baseline).
3. `llama-server -m <gguf> --mmproj <mmproj> --host 127.0.0.1 --port 8089 -ngl 99 -c 8192 -np 1 --reasoning off --no-webui --cache-ram 0` (N171; the paths verified in step 1), PID recorded, `/health` 200.
4. Run 1: `python -B -m curation tree --profile .tmp/T-023/tree-smoke.yaml --project-root . --run-id t023-tree-1` with the sampler: expect `S3 concept_tree: not_run: stopped (folder_src: BudgetExhausted ...)`, exit 4 (the budget stop = the killed block).
5. Raise `vlm.budget_calls.main` to 600 in the overlay (no other change: `pair_block` or a tree value would re-ask every block); run 2 `--run-id t023-tree-2` and press Ctrl-C once when about half of the pairs have been asked (server log): expect exit 3 with `interrupted`, the committed blocks kept.
6. Run 3 `--run-id t023-tree-3`: expect `done`, "N committed before" > 0 (resumed at the first uncommitted block), exit 0.
7. Unchanged rerun `--run-id t023-tree-4`: expect `resumed`, "0 request(s) sent", exit 0, and no new request in the server log.
8. Stop `llama-server` by recorded PID; port free; `nvidia-smi` back to baseline; no process of the run alive.

Report (from the `S3 concept_tree` lines and the tables `concept_pairs`, `concept_relations`, `concept_relation_calls`): pairs, labelled, unlabelled by status, requests sent per run (run 5: 0), contradictions by kind (`same_conflict` expected 0, `unmeasured`), VRAM (server resident; text-call VRAM `unmeasured` until sampled), requests/s = requests sent / step elapsed seconds (the facts line), a measurement of one run.

### Configuration audit (row by row)

No profile key was added. The mode reads existing keys; the rows are the values the changed path reads or decides.

| Value | Where validated | Example profile | Non-default override test | Refusal test | Class |
| --- | --- | --- | --- | --- | --- |
| mode `tree` refuses the S3 sentinels (`reads.MODES["tree"]`) | `Config.check_mode` | both examples (tree keys `design_required` in `curation.example.yaml`, filled in the dev example) | `test_tree_tolerates_..._and_refuses_a_tree_sentinel` (a ready profile runs) | same test: `concepts.tree.pair_block: design_required` -> exit 1 "in mode 'tree'" | protocol-bound (mode table) |
| `concepts.health.**`, `concepts.references.**` tolerated in `tree` | `reads.refusals` | example: `fit_from_gt`, `fit_from_reference_outliers` | same test: both sentinels set, `tree` exit 0, `route` still refuses health | M7 mutant (killed) | protocol-bound |
| `concepts.tree.pair_block` (and every `concepts.tree.*`) reaches the stage | `TreeSettings.from_config` | dev example 20 | `test_tree_runs_one_step_...`: 7 reaches `inputs.tree.pair_block` | `pair_block: 0` -> exit 1 | configurable (existing key) |
| `concepts.tree.role` | `VlmSettings.from_config` / `TreeInputs.build` | `relation_labeler` | the double sees `inputs.role.name` | `no_such_role` -> exit 1 | configurable (existing key) |
| `vlm.roles.<role>.prompt_id`, `.output.format` | `check_role` | example `concept_relation_v0`, `json_schema` | n/a (artifact binding) | `other_prompt_v0`, `text` -> exit 1 | artifact-bound (existing) |
| backend, budget of the role | `VlmSettings` | dev example | stage test budget 7 then 200 | budget stop -> `not_run` exit 4 | configurable (existing) |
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
