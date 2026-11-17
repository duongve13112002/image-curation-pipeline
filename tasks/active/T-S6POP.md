# T-S6POP

S6 refuses a representative table that was not built for the profile's sources (possible R-031 defect found in T-014-RERUN2; brief from the PM).

## Brief header
- **Kind:** code. R-005, R-031, R-001; decisions 92, 307. Base: main `d7f93c5`, branch `s6pop`.
- **Finding (T-014-RERUN2 Job 1):** S4-S6 were rebuilt for sources a, b, c in turn in one data root, then a and b were routed. S6 read the representative table of the whole data root (`src/curation/router/inputs.py:38,153`), which then held source c's S4/S5 rows. The input digest noticed the change and S6 recomputed (`inputs.py:147-157`), but nothing checked that the table matched the profile's sources: every a/b representative was routed as an orphan with only the warning `REPRESENTATIVE_UNROUTED` (`router/run.py:270-273`), and S7 queued 0.
- **Done check:** brief's list.
- **Scope:** `src/curation/router/` (and the S4/S5 reader it uses only if needed), its tests, `docs/stages/S6-router.md`, `docs/execution.md`, this file.

## Step 0

### 1. Unknowns and findings so far (read-only; no runtime edit made)

**When an orphan is legitimate today.** `unrouted_representatives` (`router/run.py:278-291`) returns every representative whose `cluster_id` is in no committed routing shard. A representative reaches a routing shard only through `route_shard` (folder-mode source with a concept, via its S3 score shards) or `free_row` (job per configured source); both read `reps_by_source[sid]`, keyed by the profile's sources (`run.py:207-209,226-236`). So an orphan arises when (a) the rep's `source_id` is a configured source but no S3 score shard of it holds that occurrence (pinned by `tests/router/test_s6_router.py:483-505`, double `HoldsNothingOf`; described in `docs/stages/S6-router.md:17`), or (b) the rep's `source_id` is not a configured source at all (the T-014-RERUN2 case). Only (a) is legitimate; (b) is a table of another population.

**Where the S5 state records the sources.** `StorageInputs.digest` (`router/inputs.py:147-157`) reads only `rep.attempt_id`. The rep state's `stage_hash` is `rep_hash(settings)` (`flags/run.py:114-116`): hash of `{representative_order, source_modes}` + library versions + `CODE_VERSION="flags.v4"` (`run.py:75-84`); `source_modes` is `{source id: mode}` of the sources S5 ran for (`flags/settings.py:152-168`). **The identity exists but only as a hash** (source ids and modes, not recoverable as names). The state's `input_digest` (`flags/run.py:224`) hashes the S4 clusters attempt and the flags attempt, no source ids. The rep table rows carry `source_id` (`router/inputs.py:42-53`). No plain list of sources is recorded. The S4 clusters state (`dedup/run.py:406-412`, `dedup/stagehash.py:109-121`) records no sources either (center and pair attempts only).

### 2. Questions (ranked, with my proposal)

1. **Which identity to check?** Proposal: two checks, no S5 change, no code-version bump. (A) hash check: S6 recomputes the expected rep stage hash from the profile (`FlagsSettings.from_config(config)`, `rep_hash`) and compares it with `state.stage_hash`; this catches a table built for other sources (c only) and for a *subset* (S5 for a only, profile a+b: today b's clusters vanish with not even an orphan). (B) row check, only to make the message useful: sources present in `clusters_rep` rows with cluster counts versus the profile's sources. Dropped alternative: add `source_ids` to the S5 report; it forces a `CODE_VERSION` bump (else a resumed S5 never rewrites the field and S6 refuses forever) and stales every S5 rep state, S6, S7, S8.
2. **How does S6 get the expected hash?** `RouterInputs` is a protocol with test doubles. Proposal: `StorageInputs.__init__` takes a required `rep_stage_hash: str | None`, built in `cli/compose.py:350-361` from the same config; `None` only for the read-only collectors `fit/cal_inputs.py:100,126` (named "unchecked", they route nothing). The refusal is a new `RouterPopulationError(RouterInputError)` raised in `StorageInputs.digest()` (before any shard work); I will confirm in a CLI test that it ends as a refusal, not a crash (`cli/main.py:55-57` maps refusals to exit 1; `EXIT_FAILED` is 3).
3. **Also refuse a mismatch caused by `representative_order`, library versions or code version?** Proposal: yes, same rule as S5's own `_committed_flags` (`flags/run.py:199-207`): "run S5 again". An interrupted S5 commits nothing (state last), the previous state is judged by the same rule.
4. **Test doubles:** the protocol gets no new method; the check lives in `StorageInputs`, doubles are unaffected (the legitimate-orphan test stays unchanged).
5. **Other readers with the same defect** (S5 reading the data-root-wide S4 clusters state, S7, S8, review export, fit): only S6 is fixed; the rest go under `Noticed, not done` with severity after the sweep.

### 3. Plan (finish line = the brief's Done check)

1. RCA table (all readers of data-root-wide tables) here, before any edit. Verified rows: S6 `inputs.py:153` (writer identity = stage hash only, mismatch not refused: the gap); S5 `run_dedup_rep` reads S4 `dedup_clusters/all` (`flags/inputs.py:117-125,146-147`): identity = attempt id only, source set not checked (other stage: noticed). Remaining rows (S4 index, S7, S8, review export, fit collectors) by `rg` after approval.
2. Regression first (fails on `d7f93c5`): sources a and b in one root, S4/S5 built for b only, route a: today orphans + warning; must raise. Plus the subset case.
3. Implement the check in `router/inputs.py` (+ `RouterPopulationError` in `router/errors.py`, naming profile sources, the table's sources with counts and the hash mismatch) and wire `rep_stage_hash` in `cli/compose.py`; the orphan path and `REPRESENTATIVE_UNROUTED` are untouched.
4. Tests: refusal (other population, subset, other `representative_order`), non-default override (a profile with another source set accepted once S5 is rebuilt for it), legitimate orphan still routed with the warning, repeated S5 with the same profile accepted, free-style and root-only (decision 307) sources accepted, CLI exit code.
5. Mutants 3-6, class sets in one run, ruff and mypy (Windows and `--platform linux`), docs (`S6-router.md`, `execution.md`), `## Handoff`.

**Pre-mortem:** (1) a free-style or root-only folder-mode source (decision 307) refused because the expected hash is built from the wrong source list: tests with free-style-only and root-only profiles that must pass; (2) an S5 rerun with the identical profile, or a resume after an interrupted S5, refused: test that runs S5 twice with the same settings and routes; (3) a legitimate orphan refused or its warning lost: `test_s6_router.py:483` stays green unchanged. **Code-version bump:** none (S6 `router.v3` and S5 `flags.v4` untouched, no new field in any state), so no existing state goes stale; the only new refusal is for tables that were already wrong.

**Not run:** configs sweep and `test_config_key_effect` (no config key changes expected); `test_evidence_hash_scopes`, `test_json_depth` (do not exist).

Step 0 approved by the PM (PM decisions pending user review): Q1-Q5 as proposed, plus: the message names the profile's sources, the table's sources with cluster counts and the next command, no path or secret; the subset case is its own regression; the S5 reader of the S4 clusters state gets a severity and a one-line fix in the RCA table, not fixed here.

## RCA (cause class: a stage reads a data-root-wide table written by another run's source set and trusts it after a digest-only check)

Probe on the base behaviour (reader with `rep_stage_hash=None`, which is the `d7f93c5` behaviour; real decode pass and real S5, `S5Memory` double): (1) T-014 sequence, S5 for b then route a: warnings `REPRESENTATIVE_UNROUTED`, `unrouted` = all 3 b clusters, shards `a done`, `* done` (orphan shard), so S7 would queue nothing for them. (2) **Subset, S5 for a only, profile a+b: routing rows = only the 2 a clusters, `warnings == []`, `unrouted == []`, shards `a done`, `b done`: the 3 clusters of b are lost with no orphan and no warning at all.**

| Reader of a data-root-wide table | file:line | What identifies the writer's population | Refused today? | Severity and one-line minimal fix (fix only S6 here) |
|---|---|---|---|---|
| S6 reads the `dedup_rep/all` table | `router/inputs.py:153,251` (before), now `_rep_state` | state `stage_hash` = `rep_hash` (order, `source_modes`, libraries, code version), `flags/run.py:114-116`; digest = S4 clusters + flags attempts | **No (fixed here)**: only `attempt_id` was read | High (silent loss of VLM checks, R-001): fixed, `RouterPopulationError` |
| S5 `run_dedup_rep` reads the S4 `dedup_clusters/all` state | `flags/inputs.py:117-125,146-147,293-307` | attempt id only; S4 state records no source ids (`dedup/run.py:406-412`, `stagehash.py:109-121`) | **Yes, by content**: `_clusters` requires `set(clusters.content_id) == set(decode content ids)` (`:303`) and edges inside it (`:311-317`) | Low (a different source set with the very same content ids passes). Fix: write `source_ids` into the S4 clusters report and compare them in `_clusters` (needs an S4 code-version bump, so its own task) |
| S5 `flags` own state | `flags/run.py:199-207` (`_committed_flags`) | stage hash + input digest | Yes | none |
| S7 and S8 read the router index (`read_routing`) | `router/run.py:339-356`; S7 `vlm/stage.py:784`, S8 `decision/inputs.py:241,291` | the index rows carry `source_id` per shard (plain) and the S6 stage hash records `sources` (`router/run.py:121`) | **No**: attempt ids and the shard-versus-index hash only | Medium (S6 run for another profile, then S7/S8: routing of other sources, or fewer clusters, trusted). Fix: `read_routing(store, source_ids)` refuses when the index's non-orphan `source_id`s differ from the profile's |
| S8 reads the `dedup_rep` table | `decision/inputs.py:207-211,281-287` | attempt id only (`global_digest`, `:239`) | **No** | Medium (a file with no cluster counts as its own representative, `decision/policy.py:156`, so a subset table does not fail loudly: consequence not run, assumption). Fix: pass `rep_hash(FlagsSettings)` into `StorageDecisionInputs` and refuse a state with another stage hash, as S6 now does |
| S4 center, pairs, clusters read the per-source decode and GPU shards | `dedup/corpus.py:100,112`, `dedup/run.py:406-412` | per-source states of the profile's sources; the digest binds their attempts | n/a: not a data-root-wide input; another source set changes the digest and recomputes | none |
| S9 export and review read per-shard outputs listed by the decode index of the profile's sources | `export/adopted.py:60-80`, `export/run.py:281` | the decode index entries of the profile's sources | n/a (per source), not read further | not assessed beyond this line |
| Fit collectors read the S3 chain per source | `fit/cal_inputs.py:100,126` | `open_chain` of the named source (stale refused) | n/a: no representative table; they pass `rep_stage_hash=None` with a comment | none |

## Change summary (so far)

- `router/errors.py`: `RouterPopulationError(RouterInputError)`. `router/inputs.py`: `StorageInputs(store, settings, rep_stage_hash)`, `_rep_state()` (used by `digest()` and `representatives()`, checked once) and `_population_message`; the profile's sources come from `settings.gpu.source_ids` because `ConceptsSettings.sources` holds folder-mode sources only (first draft printed an empty list; the test caught it). `cli/compose.py` `_route`: `rep_hash(FlagsSettings.from_config(config))`. `fit/cal_inputs.py:100,126`: `None` with a comment each. Orphan path, `REPRESENTATIVE_UNROUTED`, S5, S6 stage hash and `router.v3` untouched: no code-version bump, no committed state goes stale.
- Tests: `tests/router/test_s6_population.py` (7), `tests/cli/test_route_population.py` (3); callers updated in `tests/router/test_s6_rep_store.py` and `tests/concepts/test_rootfree_chain.py`. On `d7f93c5` the new tests cannot run (the constructor takes no hash: `TypeError`); the failing behaviour is the probe above.
- `tests/fit/test_s3_references_linear.py`: the reader double takes the new argument (the class run caught the `TypeError` in `fit/cal_inputs.py:101`).
- Docs: `docs/stages/S6-router.md` (paragraph "Representative table population"), `docs/execution.md` (one sentence at the global-stage line).

## Checks (exact)

- Class set, one run on the final formatted bytes, `-n 2`, via `test_slot.py`, base temp `<root>/.tmp/s6pp/bt-cls`: `tests/router tests/cli tests/fit tests/vlm tests/decision tests/concepts/test_rootfree_chain.py tests/concepts/test_info_tree.py tests/concepts/test_reference_discovery.py tests/ground_truth/test_silver_cli.py tests/review/test_noise_cli_settings.py`: `3 failed, 2642 passed, 1 skipped in 377.77s`; the 3 failures were the `fit` reader double (fixed). After the fix: `22 passed in 13.84s` for `test_s3_references_linear.py`, `test_s6_population.py`, `test_route_population.py`, `test_s6_rep_store.py`, `test_rootfree_chain.py` (only the double changed after the class run, so the other 2642 were not rerun).
- `ruff check` on the 10 changed files: `All checks passed!`; `ruff format --check`: `10 files already formatted`.
- `mypy` (config `files`, so src and the tests the project lists; plain `mypy src tests` stops on the duplicate `conftest` modules of the repository, not on my change): Windows `Success: no issues found in 574 source files`; `--platform linux` the same line.
- Mutants (scratch copy of `src` per mutant, 4 MB, `.tmp/s6pp/mutants.py`; changed lines only; pinned tests: the two new files plus `test_s6_router.py` and `test_s6_rep_store.py`): M1 check removed KILLED (2 failed); M2 comparison inverted KILLED (2 failed); M3 legitimate orphan refused KILLED (`test_s6_router.py` orphan test, 1 failed); M4 record ignored (`compose.py` passes `None`) KILLED (1 failed); M5 profile sources taken from the folder-mode list (the first-draft bug) KILLED (1 failed); M6 `representatives()` bypasses the check KILLED (1 failed). 6/6 killed. (A first mutant run shared its base temp with the class run and was discarded: both were stopped and rerun with separate base temps.)
- Written to disk: about 0.56 GB under `<root>/.tmp/s6pp` (the four base temps); see `not_run` for the purge.

`not_run`: configs sweep and `tests/profile/test_config_key_effect.py` (no config key changed); digest-pin suites (no pin or code version moved); `test_evidence_hash_scopes`, `test_json_depth` (do not exist); full suite (forbidden); other test directories not importing a changed module; no live S4/S5 run on real data (doubles only for the S5 numeric inputs; decode pass and S5 writer are real). `purge-children` on `<root>/.tmp/s6pp`: the tool refuses a path outside this worktree's tmp ("refusing path outside project tmp"), so the four base temps `bt`, `bt-cls`, `bt-cls2`, `bt-mut` in the main checkout's `.tmp/s6pp` are left for the PM.

## Pre-mortem result

(1) free-style or root-only source refused: `test_s6_population.py` runs free-style sources through `run_router` with the profile's own hash (accepted), and `test_rootfree_chain.py` (decision 307, folder-mode source without concept and root-only) passes with `rep_hash(fs)`. (2) S5 rerun or resume refused: `test_s5_and_s6_rerun_with_the_same_profile_resume_and_are_accepted` (S5 `resumed`, S6 `resumed`). (3) legitimate orphan refused or warning lost: `test_s6_router.py:483` unchanged and green; M3 shows it pins the path. Code-version bump: none; no committed state goes stale.

## Noticed, not done

- S7 and S8 read the router index without checking its sources against the profile (`router/run.py:339-356`): Medium; fix: `read_routing(store, source_ids)` compares the index's non-orphan `source_id`s with the profile's.
- S8 reads the `dedup_rep` table with only an attempt id (`decision/inputs.py:207-211`): Medium (consequence of a subset table not run); fix: pass `rep_hash(FlagsSettings)` and refuse another stage hash like S6.
- S5 reads the S4 clusters state by attempt id; refused today only by content-set equality (`flags/inputs.py:303`): Low; fix: record `source_ids` in the S4 clusters report (S4 code-version bump) and compare in `_clusters`.
- Messages of `RouterPopulationError` name sources and counts but cannot say which of representative order, library or code version differs when the sources match (hash only): Low; would need S5 to record the plain parts.
- A `StorageInputs` hash mismatch is also raised for a rep state written by an older `flags.vN` code version, which is intended, but then the operator must rerun S5 even when only S6 settings moved: none needed.

## Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Expected representative stage hash | none new: derived from `input.sources` (ids, modes) and `dedup.representative_order` through `FlagsSettings.from_config`, `rep_hash` | `FlagsSettings` (existing: every source needs a valid mode, order validated) | all profiles (`configs/*.yaml`), no key added | override: `test_route_follows_a_non_default_representative_order`, `test_a_table_built_for_the_profile_is_routed...` (another source set); refusal: `test_t014...`, `..._subset_...`, `..._superset_...`, `..._another_representative_order_are_refused` | configurable (derived) |
| `rep_stage_hash=None` (unchecked) | not a profile value: a constructor argument for the two fit collectors that read no representative table | typed `str \| None`, no default (required) | n/a | `test_none_reads_the_table_unchecked_for_the_read_only_collectors`; refusal: the constructor needs the argument (`TypeError` seen in the class run before the double was fixed) | safety-bound (read-only, no routing) |
| Message text and next command ``python -m curation score`` | none | n/a | n/a | message pinned in `test_t014...` (names, counts, command, no path) | protocol-bound (CLI mode name) |
| Exit code of the refusal | CLI convention: a failed stage is `EXIT_FAILED` (3), S7 skipped | `cli/compose.py` `_guarded` | n/a | `test_a_population_refusal_is_a_failed_stage_that_skips_s7` | protocol-bound |

No new literal, threshold, path, model or hard-wired route was added; the check keys on the recorded stage hash, never on names or paths.

## Handoff

- **Current status:** done and checked as listed; nothing committed (the PM commits). Changed: `src/curation/router/{errors,inputs,__init__}.py`, `src/curation/cli/compose.py`, `src/curation/fit/cal_inputs.py`; tests `tests/router/test_s6_population.py` (8), `tests/cli/test_route_population.py` (3), `tests/router/test_s6_rep_store.py`, `tests/concepts/test_rootfree_chain.py`, `tests/fit/test_s3_references_linear.py`; docs `docs/stages/S6-router.md`, `docs/execution.md`; this file. Scratch in this worktree: `.tmp/s6pp/` (logs, `mutants.py`, `probe/`); processes started: none left.
- **What was already done:** RCA table with severities; probe of the base behaviour for both the T-014 sequence and the new subset case; the check, wiring, tests, docs; 6/6 mutants killed; class sets green.
- **What the next agent must do:** the PM purges `<root>/.tmp/s6pp/bt*` (about 0.56 GB), reviews and commits; decides whether to open tasks for the three `Noticed, not done` readers (S7/S8 routing index, S8 rep table, S4 population record).
## Fix round 1 (F1, Codex P2: `_rep_checked` was one boolean, bound to no state identity)

**RCA (cause class: a validation result cached apart from the identity of what it validated; a stage reading the same input state twice in one run).** Readers that read a state more than once per run:

| Reader | file:line | Two reads can see different attempts? | Mismatch caught? |
|---|---|---|---|
| S6 representative state (`digest()` then `representatives()`) | `router/inputs.py:158` and `:290` via `_rep_state` (build `d39e981`) | Yes: S5 can commit between them | **No**: the first read set `_rep_checked`, the second skipped the hash comparison and any attempt comparison (F1, reproduced by Codex: 2 shards of source b, `REPRESENTATIVE_UNROUTED`) |
| S6 S3 chain per source | `router/inputs.py:141-147` (`_chains` cache) | No: the chain is opened once and cached, every table is read from it | n/a (pinned already) |
| S6 decode states in `shard_files` | `router/inputs.py:227` | Yes in principle | Yes: compared with `ref.job.decode_attempt_id` (`:228` area) |
| S6 routing shards (`read_routing`) | `router/run.py:344-356` | Index read once, each shard state compared with the index attempt | Yes |
| S5 `dedup_rep` reads the S4 clusters state twice (`clusters_attempt()` for the digest, then `load()` to `_clusters`) | `flags/run.py:219,231`; `flags/inputs.py:117-125,293-296` | Yes if S4 commits between | **No** (the content-set equality at `flags/inputs.py:303` catches a different population only): Low, other stage, noticed |
| S8 `_rep_state()` in `global_digest` and in `clusters()` | `decision/inputs.py:239,282` | Yes | **No**: Medium, other stage, noticed (same pin as below) |

**Fix:** `_rep_pinned: ShardState | None` replaces `_rep_checked`. The first `_rep_state()` call reads, hash-checks (when a hash is given) and pins the state; every later call re-reads the committed state and returns the pinned one only if the attempt id is the same; otherwise a different hash raises `RouterPopulationError`, the same hash raises `RouterInputError` ("changed during this run"). The data and the digest therefore come from the one attempt that was checked. Nothing weakened: first-read refusals, the orphan path and the `None` mode are unchanged (the `None` mode also pins now).

**Tests of the fix** (`tests/router/test_s6_population.py`, 11 now; `build_s5` got a `digest` argument so S5 commits a new attempt for the same sources):
- `test_f1_a_state_for_other_sources_committed_after_the_digest_is_refused` (the Codex probe idea: swap after `digest()`, then `run_router`; expects `RouterPopulationError`, nothing routed);
- `test_f1_a_new_attempt_for_the_same_sources_committed_after_the_digest_is_refused` (same sources, new attempt: `RouterInputError` "changed during this run", nothing routed);
- `test_the_pinned_attempt_is_read_again_without_refusal_when_nothing_changed`.
- On the base build `d39e981` (scratch copy of `src` with that `inputs.py`, `.tmp/s6pp/fixmut.py`): the two F1 tests FAIL (`2 failed, 1 passed`, the passing one is the no-change test); after the fix all 11 pass (`11 passed in 4.46s`).
- Mutants on the changed lines (scratch copies, new files plus `test_s6_rep_store.py` and `test_route_population.py`), 4/4 killed: FM1 pin dropped (1 failed); FM2 attempt comparison inverted (5 failed); FM3 cache restored, i.e. return the pinned state without comparing (2 failed); FM4 hash check skipped after the pin (1 failed).
- Class set, one run, `-n 2`, via `test_slot.py`, base temp `<root>/.tmp/s6pp/bt-cls`: `tests/router tests/cli/test_route_population.py tests/concepts/test_rootfree_chain.py tests/fit/test_s3_references_linear.py`: `283 passed in 20.74s` (these are all the test files importing `router.inputs`/`StorageInputs` apart from the dedup `StorageInputs`, a different class).
- `ruff check src tests`: `All checks passed!`; `ruff format --check src tests`: `668 files already formatted`; `mypy` Windows: `Success: no issues found in 574 source files`; `mypy --platform linux`: the same line.
- Docs: `docs/stages/S6-router.md` (the pin sentence in "Representative table population"); `docs/execution.md` needs no change.
- `not_run`: configs sweep and `test_config_key_effect` (no key change); digest pins (none moved); `test_evidence_hash_scopes`, `test_json_depth` (do not exist); the rest of `tests/cli`, `tests/vlm`, `tests/decision`, `tests/fit` (do not import the changed module; the 2642-test class run of round 0 covered them before this delta, which touches only `_rep_state` and its field).
- Noticed, not done (added): the S5 double read of the S4 clusters state and the S8 double read of the rep state (rows in the RCA table above), Low and Medium.

**Handoff (fix round 1):**
- **Current status:** F1 fixed and checked as listed; nothing committed. Changed in this round: `src/curation/router/inputs.py` (`_rep_pinned`, `_rep_state`), `tests/router/test_s6_population.py`, `docs/stages/S6-router.md`, this file. Scratch left: `.tmp/s6pp/` in this worktree (logs, `mutants.py`, `fixmut.py`); no process running.
- **What was already done:** round 0 (check, RCA, 8 tests, 6 mutants) and the Codex F1 reproduction reviewed; the pin, 3 tests, 4 mutants, class set.
- **What the next agent must do:** the PM purges the children of `<root>/.tmp/s6pp`: `bt`, `bt-cls`, `bt-fx` (`purge-children` refuses that path from this worktree); review the delta (`_rep_state` only) and commits; decides on the S8 and S5 double-read tasks.
- **What must not be repeated:** one base temp per concurrent pytest run; do not cache a validation result without the identity (attempt id) of what it validated; do not use `ConceptsSettings.sources` as the profile's sources (folder-mode only; use `gpu.source_ids`); do not add the sources to the S5 report (forces a code-version bump).
