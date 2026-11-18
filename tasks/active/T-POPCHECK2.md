# T-POPCHECK2: S7 and S8 population checks of the router index and the representative table

Kind: code. R-IDs: R-031, R-002, R-008 (decision 314; decision 307 for root-only and free-style sources). Brief: `.tmp/pm-briefs/popcheck2.md` in the main checkout. Base `e32b843`, branch `popcheck2`. Follow-up of T-S6POP (`tasks/active/T-S6POP.md`: `_rep_pinned`, `RouterPopulationError`, `rep_stage_hash` wiring in `cli/compose.py`).

## Brief header

- **Goal / Done check / Scope / Out of scope / Step budget:** as in the brief (about 60 tool calls; S6 and the S5 change of goal 3 are out of scope; no commit).
- **Trivial:** no.

## Step 0 (no runtime edit made yet; read-only so far)

### 1. RCA table (every reader, `rg -n "read_routing|dedup_rep" src tests` done)

| # | Reader | file:line | Identity checked today | Reads per run | Gap |
|---|---|---|---|---|---|
| 1 | S7 gets the router index through the callable `lambda: read_routing(store)` | `cli/compose.py:365` -> `vlm/stage.py:160,784` | index attempt id; each shard vs index attempt and stage hash (`router/run.py:350-352`) | 1 (`vlm/stage.py:784`) | **index sources never compared with the profile**: S6 run for sources {a} or {a,b,c}, profile {a,b}: queue built from another population |
| 2 | S8 `global_digest()` calls `read_routing(store)` | `decision/inputs.py:241` (called at `decision/run.py:325,345`, review export `review/export.py:366`) | same as 1 | >= 2 per run | same gap; plus **two unpinned reads** (digest, then `routing()`) |
| 3 | S8 `routing()` calls `read_routing(store)` | `decision/inputs.py:291` (`decision/run.py:367`, `review/export.py:371`) | same as 1 | 1 | same, second read not bound to the first |
| 4 | S8 `_rep_state()` used by `global_digest` and `clusters()` | `decision/inputs.py:207-211,239,282` (`decision/run.py:387`) | attempt id only | >= 2 | **no stage hash check** (S6 has it since T-S6POP); two unpinned reads |
| 5 | `read_routing` definition | `router/run.py:339-356` | see 1 | - | the one place that gets the source check and the pin |
| 6 | S5 `dedup_rep` reads the S4 clusters state (`clusters_attempt()` then `load()`/`_clusters`) | `flags/inputs.py:117-125,293-307`, `flags/run.py:219,231` | attempt id + content-id-set equality (`:303`) | 2 | Low, goal 3 (propose only) |

The index rows carry the plain `source_id` per shard (`router/run.py:330`); the orphan shard has `source_id == ORPHAN_SOURCE ("*")` (`router/run.py:58`). Every profile source gets a job: a folder-mode source with a concept, one per S3 score shard (`:228-234`); any other source (free-style, or folder-mode without a concept, decision 307) exactly one free job (`:236`). So the non-orphan source set of a current index equals the profile's `gpu.source_ids` (the set S6 itself loops over; `ConceptsSettings.sources` is folder-mode only, lesson of T-S6POP).

### 2. Questions (ranked, proposed answers)

1. **Equality or subset check of the index?** Proposal: set equality of the index's non-orphan `source_id`s with the profile's source ids, so a subset (a source missing) and a superset (a foreign source) are both refused, the orphan entry `*` ignored. The only way a profile source can lack an index entry is a folder-mode source with a concept but zero S3 score shards (no images); I will pin that case with a test before deciding, and refuse it too unless a legitimate path shows up (then I come back with one question).
2. **Error types and exit codes.** Proposal: `RouterPopulationError` (existing, `router/errors.py`) for the index, naming the profile's sources and the index's sources and the next command (`python -m curation route`); new `DecisionPopulationError(DecisionInputError)` in `decision/errors.py` for the S8 rep table (message like S6's: profile sources, table sources with cluster counts, next command `python -m curation score`). S8's existing `except RouterInputError -> DecisionNotRun` (`decision/inputs.py:242,292`) would turn the router refusal into a `not_run`; the population error is re-raised before it, so the step ends `failed` via `_guarded` (`cli/compose.py:215-221`), exit 3, S9 skipped (dependant `("S8 decisions",)`); the review chains catch only `DecisionNotRun`, so they fail too. Same mapping as `test_route_population.py` (S6/S7 in T-S6POP).
3. **Pin shape.** Proposal: a small reader object `RoutingReader(store, source_ids)` in `router/run.py` (exported), `__call__() -> (tables, digest)`. The first call reads the index state, checks the sources, pins the index attempt id; every later call re-reads the state and returns the same data only if the attempt id is the pinned one (else `RouterInputError` "changed during this run" or `RouterPopulationError` if the new index is also for other sources), never an unchecked read. `read_routing(store, source_ids)` stays as the one-shot function with `source_ids` required (no default). S7 gets `RoutingReader(store, source_ids)` in `cli/compose.py` instead of the lambda; `StorageDecisionInputs` builds its own reader from `source_ids` (it already takes them), so its digest read and its `routing()` read share one pin. The `StageInputs` protocol and S7 doubles are unchanged.
4. **S8 rep table.** Proposal: `StorageDecisionInputs(..., rep_stage_hash: str | None = ...)` has no default: a required keyword `rep_stage_hash: str` (the review and decide chains pass `rep_hash(FlagsSettings.from_config(config))` in `cli/compose.py` at `:400` and `:439`). `_rep_state()` becomes pin + check exactly like `router/inputs.py:161-180` (first read checked and pinned, later reads must be that attempt; other hash -> `DecisionPopulationError`, same hash but new attempt -> `DecisionInputError` "changed during this run"). The message reuses the S6 wording through one shared helper if it fits, else a short copy (decided in the code, noted in `implementation-notes.md`).
5. **Code versions.** Proposal: none bumped (no state format changes: S8 stage hash, `router.v3`, `flags.v4` untouched), so no committed state goes stale; the new refusals only hit tables that were already for another population.

### 3. Files I will change

- `src/curation/router/run.py` (`read_routing` + `RoutingReader`), `router/__init__.py` (export), `router/errors.py` (no new class expected; docstring only if needed).
- `src/curation/decision/inputs.py` (reader pin, rep hash check, population errors re-raised), `decision/errors.py` (`DecisionPopulationError`), `decision/__init__.py` (export).
- `src/curation/cli/compose.py` (`_route`: `RoutingReader` for S7; `_decide` and `_review`: `rep_stage_hash` argument).
- Callers of `read_routing` that need the new argument: tests only (`tests/router/s6_pin_case.py:65,74`, `test_s6_router.py:95,338,353`, `test_s6_rootfree.py:44`, `test_s6_refann.py:96`, `test_s6_population.py:147`, `tests/concepts/test_rootfree_chain.py:137,142`, `tests/decision/test_s8_s5_store.py:44,86`), `tests/cli/cli_doubles.py` if it builds decision inputs, `tests/vlm/test_s7s_stage.py:605` only if its routing callable is affected (expected: not).
- Docs: `docs/stages/S7-vlm.md` and `S8-policy.md` (one paragraph each), `docs/stages/S6-router.md` (one sentence: the index is checked by its readers), `docs/execution.md` (one sentence), `docs/implementation-notes.md` (the choices of questions 1 and 3-4).
- This file.

### 4. Test list

New: `tests/router/test_routing_population.py` (reader): index for other sources refused; subset refused; superset refused; message names both sets and the next command, no path; same profile rerun accepted; legitimate orphan (`*` entry) accepted unchanged; free-style-only and root-only folder-mode profiles accepted (decision 307, via real `run_router`); index replaced between two reads refused (other sources: `RouterPopulationError`; same sources, new attempt: `RouterInputError`); second read returns the pinned data when nothing changed; zero-score-shard source case pinned.
`tests/decision/test_s8_population.py`: rep table of another population / subset / superset refused with `DecisionPopulationError` before any write; same profile accepted (real `run_s5` store like `test_s8_s5_store.py`); router index of another population refused through `StorageDecisionInputs` (not mapped to `not_run`); rep state replaced after `global_digest()` refused; routing index replaced between `global_digest()` and `routing()` refused; free-style/root-only accepted.
`tests/cli/test_route_population.py` (extend) and new `tests/cli/test_decide_population.py`: S7 and S8 population refusals end `failed`, exit 3 (`EXIT_FAILED`), S9 skipped; `review-export` also failed (not `not_run`); `rep_stage_hash` passed from the profile equals `rep_hash(FlagsSettings.from_config(config))`.
Existing sets to run: every test importing a changed module (`tests/router`, `tests/vlm` importers of the routing reader, `tests/decision`, `tests/review` importers of `StorageDecisionInputs`, `tests/cli`, the `tests/concepts` chain tests), the configs sweep (`rg -l "configs/" tests`), `tests/profile/test_config_key_effect.py`, `test_evidence_hash_scopes` and `test_json_depth` (run if they exist; the T-S6POP file records they did not), the digest-pin suites. Mutants 3-8 on the changed lines on a scratch copy; whole-repository `python -m mypy` and `--platform linux`; `ruff check`, `ruff format --check`. Base temp `.tmp/pc/bt`, deleted after, GB stated.

### 5. Goal 3 proposal (S5 reads the S4 clusters state by attempt id; PM decides, nothing built)

Today it is refused only by content: `_clusters` requires the S4 clusters' content-id set to equal the decode tables' (`flags/inputs.py:303`) and the edges inside it (`:311-317`). Not caught: another source set whose images have exactly the same content ids (e.g. the same files crawled under another source id). Severity Low.
- **Option A (what a clean fix needs): an S4 report change, not a code-version bump of the whole stage.** Write the profile's `source_ids` into the S4 clusters report (`dedup_report.json`, from `dedup/run.py:406-420`) and have `_clusters` compare them. To make a rerun rewrite the field, the clusters stage hash needs a new key (like the crop off-path trick in `dedup/stagehash.py:109-121`: a key `report_v` added to `clusters_hash` only for the new layout) rather than `CODE_VERSION = "dedup.v2"` (`stagehash.py:15`), which enters every S4 hash and would stale center and pairs (the GPU and ANN work). Cost: one rerun of the S4 clusters phase (a graph step over the committed edges, no embedding or search) and, because their digests bind the clusters attempt, a rerun of S5 `flags` + `dedup_rep`, S6, S8 and S9; S7 answers come from the answer store (no new calls, assumption until measured). Every existing data root gets that one-off stale chain.
- **Option B (no S4 change, no stale chain):** S5 compares the clusters state's `input_digest` with the digest recomputed from the current S4 center and pairs states of the profile's sources (the S4 clusters digest is `digest_of("dedup_clusters.input.v1", center_attempt, *pair_attempts)`, `dedup/run.py:402-406`), as `_committed_flags` does for S5's own state. This detects the other source set only if the S4 center and pair states themselves bind the sources, which I have not verified (they are data-root wide too; assumption); needs a read of `dedup/run.py` center/pairs digests before it can be proposed as a fix.
- **My recommendation:** do not fix now (Low, needs identical content ids); if the PM wants it, a separate task with option B first (verify that the center/pairs digests bind the source list; if they do, it is free), else option A bundled with the next planned S4 report change so the stale chain is paid once.

### 6. Plan and finish line

1. Probe the base behaviour (scratch, `.tmp/pc/`): index for {a} with profile {a,b}: S7 queue built silently; S8 `routing()` returns the tables; rep table for {a} only: S8 accepts. Record in "RCA result" here.
2. Regression tests first (fail on `e32b843`), then `RoutingReader`/`read_routing`, then S8 pin + hash + errors, then compose wiring, then CLI tests.
3. Targeted class sets, mutants 3-8, mypy x2, ruff, docs, `## Handoff` with the four labels and the Configuration audit.

**Pre-mortem:** (1) a legitimate source refused: free-style-only, root-only and mixed profiles accepted by tests, orphan `*` ignored; (2) a rerun of S6/S7/S8 with the identical profile refused by the pin: pinned per reader object (per run), a new run builds a new reader; test "same profile rerun accepted"; (3) S8's `not_run` mapping masking the refusal: tested through the CLI exit code; (4) the review chains and S9 share the S8 reader: one pin for a `decide` run is intended (the digest, the routing and the rep table in one run must come from one attempt).

## Configuration impact

No new key. The expected sources come from the existing `gpu.source_ids` / `input.sources` (`StorageDecisionInputs` already takes the ids from `DecisionSettings.sources`), the expected representative hash from `FlagsSettings.from_config(config)` through `rep_hash`. `rep_stage_hash` has no default in `StorageDecisionInputs`, `source_ids` none in `read_routing`/`RoutingReader`.

## Step 0 approval (PM, decisions pending user review)

Q2-Q5 as proposed; goal 3 "do not fix now" accepted (option A/B text kept below). Q1 refinement: a profile source with no index entry is accepted only when verifiable cheaply; a foreign source is always refused; both pinned by tests. Built as: absence accepted iff the source's decode index is committed and lists no shard (S3 refs and S6 jobs come from that index: `concepts/run.py:285`, `router/inputs.py:226`); else refused by name with the reason. Choice recorded in `docs/implementation-notes.md` (T-POPCHECK2).

## Steps

- Step 1: `RoutingReader` + one-shot `read_routing(store, source_ids)` in `router/run.py`, exported; `DecisionPopulationError` in `decision/errors.py`. Next: S8 reader.
- Step 2: `StorageDecisionInputs` takes required `rep_stage_hash`, pins and checks the rep state, uses one `RoutingReader`, re-raises the population error before the `DecisionNotRun` mapping; `cli/compose.py` wires S7, decide and review chains (`_rep_stage_hash`). Next: tests.
- Step 3: new tests (router reader 12, S8 12, CLI 7), 10 existing callers updated; docs; checks; mutants 11/11 killed.

## RCA result (cause class: a stage reads a data-root-wide table after an attempt-id check only, and reads it more than once per run)

Rows 1-5 of the Step 0 table are fixed (S7 and S8 router index: `RoutingReader`; S8 rep table: hash check + pin); row 6 (S5 reads the S4 clusters state) is proposed only. Base behaviour (reasoned from `e32b843` source; the new tests cannot run there, `RoutingReader` and `rep_stage_hash` do not exist): S7 and S8 accepted an index for any sources; S8 accepted a rep table for any sources, and read each twice without comparing attempts. No separate base-run probe was made (a probe would only repeat what the code shows); this is a source-verified claim, not an experiment.

## Change summary

- `src/curation/router/run.py`: `RoutingReader` (first read checks and pins; later reads re-check; `_not_empty` for zero-job sources), `read_routing(store, source_ids)`; `router/__init__.py` export.
- `src/curation/decision/inputs.py`: `rep_stage_hash` (required keyword), `_rep_state` pin + hash check, `_population_message`, `_read_routing` (population error is not mapped to `DecisionNotRun`); `decision/errors.py`, `decision/__init__.py`: `DecisionPopulationError`.
- `src/curation/cli/compose.py`: S7 gets `RoutingReader(store, concepts.gpu.source_ids)`; `_rep_stage_hash(config)` for route, decide, review chains. `src/curation/vlm/stage.py`: docstring only.
- Tests: new `tests/router/test_routing_population.py` (12), `tests/decision/test_s8_population.py` (12), `tests/cli/test_decide_population.py` (7); `tests/decision/conftest.py` (adds `router` to the helper path); callers updated: `tests/router/{test_s6_router,test_s6_rootfree,test_s6_refann,test_s6_population,s6_pin_case}.py`, `tests/concepts/test_rootfree_chain.py`, `tests/decision/test_s8_s5_store.py`.
- Docs: `docs/stages/S6-router.md` ("Index population"), `S7-vlm.md`, `S8-policy.md`, `docs/execution.md`, `docs/implementation-notes.md`.

## Checks (exact, final bytes unless noted)

- Test commands: `<venv python> -B tools/agent-workflow/test_slot.py -- <venv python> -m pytest -q -p no:cacheprovider --basetemp .tmp/pc/<name> ... -n 2` (script `.tmp/pc/run.sh`).
- New and touched: `test_routing_population.py` 12 passed; `test_s8_population.py` 12 passed; `test_decide_population.py` + `test_route_population.py` 10 passed.
- Class set (every test dir importing a changed module, `tests/profile` which holds `test_config_key_effect` and the configs sweep, `tests/fit`, `tests/review`, `tests/export`, `tests/apply`, `tests/ground_truth`, 4 `tests/concepts` files, 2 `tests/storage` files, `tests/stages/test_reference_listing.py`, `tests/flags/test_s5_filters.py`), one run, `-n 2`: `16 failed, 6365 passed, 9 skipped, 37 errors in 1305.39s`. Causes: 52 of the 53 were `StorageKeyError ... over the Windows limit of 259` (the base temp `.tmp/pc/bt-cls/t` is deeper than the repository's short roots allow, test-only, not a defect of the change); the 53rd was mine (`test_s6_rootfree.py::test_a_folder_source_without_a_concept...` read the index for the default sources a and f; fixed by passing `["e"]`). Rerun of those 6 files with base temp `.tmp/pc/b` after the fix: `160 passed in 47.70s`.
- Digest-pin suites: no pin or code version moved (`router.v3`, `flags.v4`, decision stage hash untouched), so no pin test needed a change; they are inside the router and decision directories of the class run. `test_evidence_hash_scopes` and `test_json_depth`: no such test files exist in `tests/` or `tools/` (`find` returned nothing).
- `ruff check src tests`: `All checks passed!`; `ruff format --check src tests`: `673 files already formatted`.
- mypy (config `files`): first run found 1 error in my new test (`no-any-return`), fixed; final run on the final bytes: see the Handoff line (Windows and `--platform linux`).
- Mutants (scratch copy of `src` per mutant, `-o pythonpath=<scratch>` because the project's `pythonpath = ["src"]` otherwise loads the real source; a first run without it showed 3 false "SURVIVED" and was discarded; script `.tmp/pc/mutants.py`; pinned tests: the 3 new files plus `test_s6_router.py`): M1 population check skipped KILLED; M2 foreign source ignored KILLED; M3 missing source ignored KILLED; M4 source with shards counts as empty KILLED; M5 index pin dropped KILLED; M6 orphan entry not ignored KILLED (orphan test of `test_s6_router.py`); M7 rep hash check dropped KILLED; M8 population error mapped to `not_run` KILLED; M9 rep pin dropped KILLED; M10 S7 reader built with no sources KILLED; M11 pin comparison inverted KILLED. 11/11 killed.

`not_run`: no live S4/S5/S6 run on real data and no GPU (doubles only for S5 numeric inputs and CLI runners; decode pass, S5, S6 writers and the readers are real); a folder-mode source with a concept and zero S3 score shards through `run_router` (reader-level tests use the real decode index of an empty source instead; the S6 double has no decode index); the full suite (forbidden).

## Noticed, not done

- Goal 3 (S5 reads the S4 clusters state by attempt id; Low; PM decision pending user review: do not fix now). Option A: write the profile's `source_ids` into the S4 clusters report (`dedup/run.py:406-420`) and compare in `flags/inputs.py::_clusters`; a clusters-only hash key (like the crop off-path trick, `dedup/stagehash.py:109-121`) rather than `CODE_VERSION = "dedup.v2"` (`stagehash.py:15`), which would stale center and pairs; cost: one S4 clusters rerun, then S5 `flags` and `dedup_rep`, S6, S8, S9 on every data root (S7 answers from the store; unmeasured). Option B: S5 recomputes the S4 clusters input digest (`digest_of("dedup_clusters.input.v1", center_attempt, *pair_attempts)`, `dedup/run.py:402-406`) from the current center and pair states; free only if those states bind the source list (unverified; read `dedup/run.py` center/pairs digests first). Recommendation: B first as its own task, else A bundled with the next S4 report change.
- S5 reads the S4 clusters state twice (`flags/run.py:219,231`) without pinning the attempt (Low, same task as above).
- `tests/decision/conftest.py` now puts `tests/router` on the path (new tests import the router population helpers); a shared helper module would be cleaner (test-only refactor, not done).
- Base temps deeper than about 8 characters under this worktree hit the Windows 259-character key limit in the repository's own tests (`tests/review`, `tests/concepts`): use `.tmp/pc/b`.

## Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Expected sources of the router index (S7, S8) | `input.sources` -> `ConceptsSettings.gpu.source_ids` (S7), `DecisionSettings.sources` (S8); no new key | existing `from_config` validators | all `configs/*.yaml` | override: `test_route_with_other_sources_hands_s7_those_sources`, `test_an_index_built_for_the_profile_is_read_and_a_rerun_is_accepted`; refusal: `test_an_index_built_for_another_population_is_refused_naming_both_sets`, `..._for_a_subset_...`, `..._for_a_superset_...`, `test_a_router_index_for_another_population_fails_the_step_it_is_not_a_not_run` | configurable (derived) |
| Expected representative stage hash (S8) | `input.sources` + `dedup.representative_order` through `FlagsSettings.from_config`, `rep_hash`; constructor argument `rep_stage_hash` (required, no default) | `FlagsSettings` (existing); typed `str` | all profiles | override: `test_decide_follows_a_non_default_representative_order`; refusal: `test_a_representative_table_for_another_population_is_refused_before_anything_is_written` (3 cases), `test_the_same_sources_under_another_representative_order_are_refused` | configurable (derived) |
| `source_ids` argument of `RoutingReader`/`read_routing` | the profile's source ids (above) | required, no default | n/a | `test_read_routing_is_checked_the_same_way`; the constructor needs the argument (`TypeError` seen when the callers were updated) | configurable (derived) |
| Orphan index entry `*` ignored | none: `ORPHAN_SOURCE` (existing constant, `router/run.py:58`) | n/a | n/a | `test_s6_a_representative_no_score_shard_holds_is_routed_uncertain_and_reported` (reads through the reader); M6 | protocol-bound (index wire value) |
| A source with no routing shard is accepted only when its decode index lists no shard | none: a structural fact read from the decode index | `read_index` (existing) | n/a | accepted: `test_a_source_with_no_routing_shard_is_accepted_when_its_decode_index_lists_no_shard`; refused: `test_a_source_that_has_images_but_no_routing_shard_is_refused`, `test_a_source_whose_emptiness_cannot_be_shown_is_refused_by_name` | safety-bound (R-001: an empty source loses no cluster) |
| Pinned attempt, "changed during this run" | none | n/a | n/a | accepted unchanged: `test_a_reader_that_reads_the_same_attempts_again_is_never_refused`; refused: the two "replaced between two reads" router tests, the S8 rep and index swap tests; M5, M9, M11 | safety-bound |
| Exit code of a population refusal | CLI convention: a failed step is `EXIT_FAILED` (3), dependants skipped | `cli/compose.py::_guarded` | n/a | `test_an_index_refusal_in_s7_is_a_failed_step_with_exit_3`, `test_a_population_refusal_in_s8_is_a_failed_step_that_skips_s9`, `test_review_export_builds_the_same_reader_and_a_population_refusal_fails` | protocol-bound |
| Message text and next commands (`python -m curation route` / `score`) | none | n/a | n/a | pinned in the router and S8 refusal tests (names, counts, command, no path) | protocol-bound (CLI mode names) |

No new key, threshold, path, model or hard-wired route was added; the checks key on source ids and the recorded stage hash, never on names or paths.

## Handoff

- **Current status:** goals 1, 2, 4, 5 done and checked as listed; goal 3 proposed only; nothing committed (the PM commits). Changed: see "Change summary". Scratch: `.tmp/pc/` in this worktree (logs, scripts) until purged; no process of mine running.
- **What was already done:** RCA and Step 0 (approved), `RoutingReader` and the S8 reader, CLI wiring, 31 new tests, 10 callers updated, docs, class run, 11/11 mutants, ruff, mypy.
- **What the next agent must do:** the PM reviews the delta (`router/run.py` reader, `decision/inputs.py` reader, `cli/compose.py`) and commits; decides on goal 3 (option B first) and on the `StorageKeyError` note.
- **What must not be repeated:** do not run mutants with the project's `pythonpath = ["src"]` unoverridden (use `-o pythonpath=<scratch src>`); do not use a deep base temp (`.tmp/pc/b`); do not read the index with the default sources of a test helper (pass the profile's ids); do not map a population error to `not_run`; no code-version bump and no S5/S4 report change was made.

## PM integration (2026-11-18)

- Reviews: Claude Opus `high` PASS (3 P3), Gemini 3.8 Flash PASS (3 P3); reports `.tmp/popcheck2-cl-review.md` (this worktree, kept in the PM archive) and `.tmp/agy-work/_results/popcheck2-gem2.json` (main checkout).
- Fixed at integration (docs only): S8-policy and implementation notes now say a same-sources index replaced mid-run is `not_run` in the review chains and `failed` (exit 3) in `decide`; S6-router names both source lists. Correction to Step 0 and Checks: `tests/cli/test_route_population.py` was not extended; the S7 CLI test lives in `tests/cli/test_decide_population.py`.
- Residual (P3, not fixed): no end-to-end S8 test through `main()`; no `review-import` CLI refusal test (it shares `_review` with `review-export`, which is tested). mypy on both platforms: 578 files, no issues (reviewer run). Goal 3 (S5 reads S4 clusters by attempt id) stays open, PM decision.
