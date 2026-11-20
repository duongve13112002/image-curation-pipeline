# T-E2EAPPLY: apply currency check d runs in the CLI; production min_side_px 32

## Brief header

- **Goal:** one result, finished in one run; a redo loop is the failure.
- **Done check:** a runnable command or checkable item (a passing test, a rendered file, a size, hash or command output), never vague; the worker stops when it passes.
- **Scope:** the files the task may change; one owner per file.
- **Out of scope:** what the worker must not do (side refactors, audits, other stages, optional checks); found issues go under `Noticed, not done`.
- **Output:** the report format and a size cap (for example "report under 15 lines; details in the task file").
- **Step budget:** about how many tool calls the task should take; past it, stop and report (split larger work into phases).
- **Run limit:** time, plus what is not allowed (GPU, network, paid calls).
- **Trivial:** `yes` only for a wording or configuration-value edit; it skips Step 0.

## Step 0 (before any edit)

Unless the header says `Trivial: yes`, write into the task file first:

1. **Unknowns and failure modes:** how this could fail (tools, data, formats, edge cases, rule conflicts, hooks or CI reading the files).
2. **Questions:** at most 5, ranked by impact, each with a proposed answer.
3. **Plan:** what exists, what is missing, the steps, and finish checks mapped to the done check.

A file-changing task then replies with Step 0 and stops until the plan is approved (who reads it: `.agents/policy/PM_POLICY.md` section 4; a code path, not a link, so the text stays valid when copied into `tasks/active/`). Reviewers, scouts, checkers and researchers put Step 0 at the top of their report and continue. Step 0 reuses `Research required before code` and the hazard map; it adds no separate research step.

After approval, build one step at a time inside scope, with a two-line summary per step under `## Steps` in the task file. Deliver the output, the plan, the check results and `not_run` (what was not done, with the reason).

> [!IMPORTANT]
> Runtime work cannot start until `Configuration impact` is complete and cannot be accepted until every changed operational value has a tested row in `Configuration audit`. Missing or ignored configuration is a failed task.

Use this compact template for every delegated task. Remove irrelevant rows only when the `Configuration impact` section explains why they are not applicable.

## Task brief

- **Task name:**
- **Responsible role:**
- **Task difficulty and assigned model:** (host, model and `.claude/agents/*.md` definition on Claude Code)
- **Reasoning effort and reason:**
- **Preloaded skills:**
- **Current status:**
- **What was already done:**
- **Expected output:** (goal, done check and scope: brief header)
- **Constraints and security cautions:**
- **What must not be repeated:**
- **Ignored evidence paths:** (required for review and audit briefs) local, Git-ignored files the verdict depends on, such as `configs/**/*.local.yaml`, `runs/` reports and `.tmp/` evidence; write `None` with a reason.

### Research required before code

List the questions that must be answered from primary sources before any implementation: official docs, model cards, papers, library source at the installed version, and existing notes under `docs/note/`. Write `None` only with a concrete reason, for example "pure refactor of project-owned code, no external API or algorithm". The implementer records answers in `Research evidence` before the first code change. A handoff without it fails.

### Configuration impact

Name every affected model/provider/path/device/resource/concurrency/inference/timeout/lifecycle setting and its schema plus profile source. Write `None` only with a concrete reason.

## Completion report

- **Work completed:**
- **Result and evidence:**
- **Important changes and reasons:**
- **Problems, risks and remaining work:**

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
|  |  |  |  |  |

Every external function, class, algorithm, formula, model convention or protocol the change relies on has a row. Re-use an existing note by citing it rather than re-researching. Reviewers check this table first; an unbacked external claim is a finding.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
|  |  |  |  |  | Configurable / protocol-bound / artifact-bound / safety-bound / test-only / defect |

An unclassified runtime literal, ignored configured field, hidden material default, or a setting without both an override test and a refusal test, is a release blocker.

# T-E2EAPPLY record (filled from the template above)

## Brief header (filled)

- **Task name:** T-E2EAPPLY. **Role:** dev (Claude Code worker, model Sonnet 5.5). **Kind:** code. **R-IDs:** R-002, R-003, R-029, R-031; decisions 363, 367, 370, 372. **Trivial:** no.
- **Goal / Done check:** (1) `python -m curation.apply run` runs check `d_decisions_current` against the real S8 inputs and reports `passed` on a current manifest, refuses on a stale one, and opens nothing for writing; (2) `configs/curation.server.proposal.yaml` holds `integrity.min_side_px: 32` (decision 372, user design value), docs match.
- **Scope:** `src/curation/apply/`, `src/curation/cli/compose.py` (shared composition), their tests, `configs/curation.server.proposal.yaml`, `evidence/final-config/proposal.md`, docs, this file. **Out of scope:** `src/curation/fit/`, profile loader, `experiments/e2elarge/`, dev/e2elarge profiles, `apply --execute` on real data.

## Step 0 (user-approved scope, decisions 367 and 372; continues without stopping)

1. **Unknowns / failure modes:** (a) check (d) reads far more than `latest.json`: `StorageDecisionInputs` reaches the S3 chain (`prepare_source`: `input_view`, `map_reads`, `plan_s2`, `project_root`, `settings`), `RoutingReader`, `read_listed_table`/`open_parquet`; a hand-extended method-by-method view would miss one and either crash late or tempt a write path. (b) `Storage.read_table`/`open_listed` default to a scratch-cache download (a write outside the journal). (c) the `apply` profile mode refuses sentinels only in CORE and APPLY keys, so S8 settings may be unbuildable from an `apply`-mode config. (d) the existing CLI tests assert `delete` is refused and run with no S8 inputs; they change meaning.
2. **Questions (none blocking, defaults taken):** Q1 delete mode in the CLI becomes allowed when (d) passes (the library contract already says so). PM decision pending user review: yes, because (d) is the proof the brief names; the dry run only plans. Q2 an unbuildable S8 composition (sentinel, stale chain, missing stage) refuses the run (fail closed) instead of falling back to `not_run`. PM decision pending user review.
3. **Plan:** (i) `ReadOnlyExport` becomes a `Storage` subclass built WITHOUT `Storage.open` over a backend wrapper whose write calls raise `ApplyRefused`, with `open_listed` forced to direct ranged reads (no scratch). (ii) shared composition helpers in `cli/compose.py` used by `decide`, `review-*` and apply (one code path, S31 root cause). (iii) `apply/compose.py` builds `S8Check`; `__main__` passes it and closes the view. (iv) tests, mutants. (v) part 2 config + docs. **Finish line:** the done check above; targeted suites green; ruff, format, mypy clean; EOL clean.

## Configuration impact

No new profile key. Check (d) reads existing validated keys through the existing builders (`DecisionSettings.from_config`, `ConceptsSettings.from_config`, `FlagsSettings.from_config` via `rep_hash`, `runtime.adopt_stale_config` via `ConceptsSettings.adopt_stale_config`, `storage.*` via `StorageSettings.from_config`, `storage.read.range_read_mb` for the direct read block). No new literal except the capability-record placeholder strings of the view (protocol-bound, never written). Part 2: `integrity.min_side_px` (positive int, in `DecodeSettings.hash_view`) set to 32 in the server production proposal profile (decision 372: user design value; dev and e2elarge profiles unchanged). The S0/S1 stage hash of production changes from sentinel to value; no committed production data exists.

## Pre-mortem (high-risk: read-only guarantee and which manifest is current)

| # | Failure mode | Consequence | Mitigation in code | Test |
|---|---|---|---|---|
| F1 | A read path of check (d) writes through the new view (scratch cache, shard writer, sweep, `open_writer`, probe record) | apply writes under the data root or scratch in a dry run (breaks R-029) | the view is a `Storage` over a backend wrapper whose `open_writer`, `delete`, `copy`, `remove_empty_dir` raise `ApplyRefused`; `open_listed` never uses scratch; `Storage.open` (probe, record) is never called; `close()` takes no run id | spy backend counts write opens (must be 0) during the full CLI dry run; each write method on the view raises; directory snapshot before/after; scratch dir not created |
| F2 | Check (d) skipped silently (S8 composition fails and the CLI falls back to `not_run`) | apply acts on a manifest nobody proved current | any composition or `DecisionNotRun` error is an `ApplyRefused`; no `not_run` path remains in the CLI | refusal tests: unbuildable settings, missing decode index, stale decisions |
| F3 | (d) hashes inputs differently from S9 (adopted omitted, other source ids, other `chunk_set`/`rep_stage_hash`) so it either always fails or passes a stale manifest | false refusal, or a stale manifest accepted | one shared composition helper used by `decide`, `review-*` and apply; `adopted` passed iff the profile lists `runtime.adopt_stale_config` | pass on current; fail after S8 settings change; fail after an input shard is replaced; adopted listed: collect called and result passed |
| F4 | Stale manifest passes because (d) compares only some shards or ignores the profile | wrong files copied or quarantined | `committed_shards` re-checks every decode shard under the CURRENT `DecisionSettings.stage_hash` and input digest and compares with `latest.json` | settings-change test (stage hash), inputs-change test (digest) |
| F5 | The view reads a different data root than S9 wrote | false refusal | same `StorageSettings` and `resolve_location` as before (unchanged) | existing recover tests plus CLI pass test |
| F6 | Close/leak: read pool threads or the backend outlive the command | hung process on Windows | `main` closes the view in `finally` | close called on success and on refusal |
| F7 | Delete mode now allowed because (d) can pass | a deletion plan on a current manifest only | `remove_mode: delete` still needs (d) passed; the CLI dry run only plans; `--execute` never run on real data | CLI: delete mode plans on a current world, refuses on a stale one |

## Root-cause audit (S31): "a currency or integrity check the CLI never wires, so it reports not_run"

Checks of `currency.check_current` (source-verified): (a) manifest bytes, (b) export stage hash, (c) committed S9 shard equals `latest.json`: always run and wired. (d) decisions current: the ONLY optional check; it runs only when the caller passes `S8Check`, and `grep "S8Check("` in `src` finds no production caller (the library docs said the composition root "will" build it). Other apply-time checks: `manifest_bytes` is checked against `latest.json` (not optional); the `source_changed` content-id check runs always. So (d) is the single unwired check of the class; no other apply check can report `not_run`. The library no-`s8` path and its string stay for library callers; the CLI has no path to it after this change. Sibling consumers building S8 inputs: `decide` and `review-export`/`review-import` (compose.py 459, 501) are refactored onto the same helper so the three compositions cannot drift.

## Steps

1. Read scout plans and source (verified each cited line: `currency.py:124-142`, `__main__.py:57-60`, `compose.py` 459/501, `layer.py` read surface). Result: check (d) reaches the whole reader surface, so the view became a `Storage` subclass. Next: code.
2. `cli/compose.py`: `decision_inputs`, `adopted_states`, `decision_parts`; `decide` and both review chains now use them. `apply/readonly.py` rewritten (write-refusing backend, direct ranged reads, no scratch, no probe). `apply/compose.py` new (`build_s8_check`, fail-closed). `__main__` passes `s8`, closes the view. `currency.py` catches `DecisionError` and `StorageError`.
3. Tests: `tests/apply/test_apply_currency_d.py` (16 tests, pre-mortem F1-F7), `test_apply_cli.py` moved to a ready smoke-profile world (the old `ready_data` profile has invalid model pins for the S3 settings); `apply_helpers.make_world` takes `s8` and `export_settings`. 11 mutants, all killed (see Handoff).
4. Part 2: `configs/curation.server.proposal.yaml` `integrity.min_side_px: 32`; resolution probe (`.tmp/e2eapply/resolve.py`): proposal, fitted and deploy profiles give 32, no sentinel, no mode problem; dev fitted and example keep the sentinel; dev e2elarge keeps 1. Docs: proposal.md rows 6a/6b and gap J and loader counts, run-guide, execution.md, implementation-notes.

## Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| What does check (d) read from the store? | `decision/run.py:321-336`, `decision/inputs.py:177-397`, `concepts/run.py:174-215,482-540`, `router/run.py:339-410`, `decode/index.py:152-165`, `storage/layer.py:87-530`, `storage/shards.py:192-262` | raw | `read_state`, `resume_check`, `read_table`/`open_parquet` (via `open_listed`), `input_view`, `map_reads`, `project_root`, `settings`; writes only in `shard_writer`, `sweep_orphans`, `open_writer`, `delete`, scratch lease | source-verified |
| Does `Storage.__init__` write anything? | `storage/layer.py:119-138` | raw | no: pools are lazy objects, no I/O; probes and the record are in `Storage.open` only | source-verified |
| Which pytest `pythonpath` wins for mutants? | `pyproject.toml:74-75` | raw | ini `pythonpath = ["src"]` precedes `PYTHONPATH`; mutants run with `-o pythonpath=<scratch src>` (the first mutant run was invalid and was redone) | source-verified + experiment |
| Does the proposal value 32 resolve as intended and avoid the fitted-origin rules? | `.tmp/e2eapply/resolve.py` over the six profiles | experiment | proposal, fitted, deploy: 32, no sentinel, no problem in `score` and `decide`; `curation.server.fitted.yaml` lists no `integrity` key in `fitted.keys` | experiment |

## Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| S8 settings and inputs read by check (d) | `decision.*`, `concepts.*`, `input.sources`, `vlm.stage.chunk_set` (existing keys, `DecisionSettings.from_config`, `ConceptsSettings.from_config`, `rep_hash(FlagsSettings)`) | the stage builders (unchanged) | every profile | override: `concepts.max_tags` 9 (changed S8 hash) and `vlm.stage.chunk_set: set-a` reach the reader (`test_the_shared_composition_...`); refusal: stale hash, rerun S8, population error, no decode index | configurable |
| `runtime.adopt_stale_config` hand-off to check (d) | `runtime.adopt_stale_config` (existing) | `ConceptsSettings` | dev examples | override `["decode"]` collected through the view; empty list not collected (`test_the_profiles_adopted_stages_...[listing0/1]`) | configurable |
| Read block of the view's ranged reads | `storage.read.range_read_mb` (existing) | `StorageSettings` | every profile | exercised by `test_the_view_reads_what_the_writer_committed_...` (profile value 1) | configurable |
| Data root of the view | `storage.data_root`, `storage.backend`, `storage.posix` (existing) | `ReadOnlyExport` posix-only and directory checks (unchanged) | every profile | existing `test_apply_recover` refusals (object store, missing root) | configurable |
| Placeholder capability record `("posix", "apply-readonly", {}, "")` | none (never stored, never read by a reader) | n/a | n/a | `test_every_write_call_of_the_view_is_refused...` (`close(run_id)` refused) | protocol-bound |
| `integrity.min_side_px` | `integrity.min_side_px` (positive int, existing, `DecodeSettings.hash_view`) | schema range; `tests/profile/test_validation.py` zero and 64 cases (unchanged) | `curation.server.proposal.yaml: 32` (decision 372, user design value) | override: the resolution probe plus the existing profile tests (dev 8, 64); refusal: existing `test_validation` zero case, `fit_from_gt` sentinel refusal in `decide` mode (`test_examples_and_modes.py:282`) | configurable (user design value, not a fit) |

No new profile key, so no `config_key_effect` row changes. No hidden default; the S8 composition has no fallback.

## Completion report

- **Work completed:** (1) apply CLI runs check (d) through a write-refusing `Storage` view; `decide` and review chains share the composition. (2) production `integrity.min_side_px: 32` (decision 372).
- **Result and evidence:** `tests/apply` 139 passed, 1 skipped; wider run (`tests/apply tests/cli tests/profile tests/fit/test_devprov_profile.py`, `-n 2`): 2583 passed, 4 skipped, 1 failed (`test_apply_recover` asserted the old "view cannot run (d)"; updated to the new contract, then `tests/apply` green). 11 mutants (M1 no s8, M2 writer allowed, M3 scratch used, M4 adopted dropped, M5 narrow except, M6 no close, M7 chunk_set, M8 close(run_id), M9 digest compare dropped, M10 adopted always, M11 rep hash): 11 killed (the first run imported the unmutated `src` because `pyproject` `pythonpath` wins; redone with `-o pythonpath`). Two initial survivors (M7 equivalent under `chunk_set: null`, M9 unreachable) led to new tests. Ruff, `ruff format --check`, mypy (changed files) and `eol_check` clean. No Hypothesis test: no parser or validator changed. Configs sweep: no key added; `tests/profile` including `test_config_key_effect.py` green. Digest pins: no pinned digest input changed (a production profile value only); the pin suites were not run separately, `not_run`.
- **Problems, risks and remaining work:** `mypy tests/apply/test_apply_fix_round1.py:76` reports a pre-existing `write_segment` export error (untouched file). Direct ranged reads do not re-hash listed files. Check (d) cost is that of an S8 resume check (S3 chain, routing tables). Apply profiles must now be ready for `decide`. Not run: real-data dry run (PM step), `apply --execute`, review by two reviewers (high-risk class, required).

## Noticed, not done

- `docs/implementation-notes.md` "Command limit" lines of T-013b still read as history; superseded by the new section.
- `ExportStore` protocol docstring in `currency.py` still describes the view as "no records"; accurate.

## Handoff

- **Current status:** implemented and self-checked; awaiting two reviewers (other families) and PM acceptance. Nothing committed.
- **What was already done:** all code, tests, docs and the config change listed above; scratch under `.tmp/e2eapply/` cleaned (kept `resolve.py`, `mutants.py`, `mem.py`).
- **What the next agent must do:** review the pre-mortem rows F1-F7; run the apply dry run on real held-out data (`python -m curation.apply run --profile runs/e2elarge/held.yaml --project-root .`, expect check d `passed`, a profile ready for `decide`); record decisions 367/372 `applied:`; answer the two "PM decision pending user review" points (delete mode now allowed after (d) passes; fail-closed refusal when S8 inputs cannot be built).
- **Review fix round 1 (4 P3, one attempt):** (1) `docs/execution.md:69` now says delete is allowed once (d) passes; class audit grep over docs, configs, evidence, src and tests found two more stale texts, fixed: `docs/implementation-notes.md` "Command limit" (marked superseded) and a test comment "never opens the storage layer" (now "never calls `Storage.open`"); older task files keep their history. (2) every `integrity.min_side_px` citation of decision 372 now cites 374 (proposal yaml comment, implementation-notes bullet without the quote, run-guide two places, proposal.md three places); resolved value 32 unchanged in the proposal, fitted and deploy profiles (probe `.tmp/e2eapply/resolve.py`). (3) `rep_stage_hash` is computed again at composition time in `_decide` and `_review` and passed to `decision_inputs` (optional argument, apply computes it itself); audit of `git diff 5f1331d` of `compose.py`: it was the only value moved into `steps(store)` (`DecodeSettings.from_config` was already inside the export step). New test `test_the_representative_hash_is_computed_when_the_chain_is_composed_...` (3 chains). (4) the no-decode-index test pins "no committed decode index" and "decode pass"; the three other refusal tests (stale settings, stale inputs, delete on stale) pin "has no current `decisions` shard"; rerun and population tests were already pinned. Mutants N1 (decide), N2 (review), N3 (given hash ignored): all killed. Checks: ruff, ruff format, eol clean; mypy `--platform win32` clean; `--platform linux` one pre-existing error `tests/apply/apply_helpers.py:220` (`_winapi.CreateJunction`, not changed here). Tests: `tests/apply tests/cli` 252 passed 1 skipped; with `test_config_key_effect`, `test_examples_and_modes`, `test_devprov_profile` 369 passed 2 skipped. No pinned digest input changed (comment-only config change).
- **What must not be repeated:** do not run mutants with `PYTHONPATH` only (use `-o pythonpath`); do not run `--execute` on real data without the user; do not reintroduce a `not_run` path in the CLI.
