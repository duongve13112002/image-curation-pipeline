# T-ROOTFREE: root-level images of a folder-mode source are free-style (decisions 307, 309)

Brief: `.tmp/pm-briefs/rootfree.md` (PM). Sections follow `.agents/policy/AGENT_TASK_TEMPLATE.md`.

## Brief header

- **Goal:** decision 307 end to end: files directly in a folder-mode source root are free-style from S3 on (general filters only, never a concept, never a tag from the root name, a root `info.txt` or a CSV row; member-folder candidates as for any free-style image).
- **Done check:** differential + partition + regression tests pass; docs and examples updated; configuration audit row by row; `ruff check`, `ruff format --check`, mypy (win32 and `--platform linux`) clean; `## Handoff` with the four labels; 5-line pre-mortem.
- **Scope:** files listed in Plan step list below; tests under `tests/`; docs named in the brief.
- **Out of scope:** per-source switch (options b, c); VLM calibration; any model change (S44); refactors.
- **Output:** reply about 10 lines; details here. **Step budget:** about 90 tool calls (Step 0 used about 50). **Run limit:** CPU only, no network, no models. **Trivial:** no.
- R-IDs: R-001, R-011, R-013, R-029, R-031, R-041; decisions 79, 81, 291, 307, 309 (adopt rules: 265, 267).

## Step 0

### Option for `input.folder_mode.root_level_images`: recommend option 2 (remove the key, refuse it when present)

- The user chose "always" (decision 307): there is no choice left, so a key with one allowed value is dead configuration. `test_config_key_effect.py:203` already lists it as a key with no effect, and AGENTS.md section 5 forbids single-value pins of choices; option 1 would add a `protocol-bound` pin whose only job is to be typed.
- Both options refuse an old profile (`root_folder_concept` is no longer valid either way), so neither silently changes what an old profile means (R-031). Option 2 makes the refusal message name decision 307 and say "delete the key"; option 1 would make every profile carry a line that cannot vary.
- Where the refusal lives: the profile model/schema drop the key (`profile/model.py:527`, `contracts/schemas/profile.v0.schema.json:95,177`, `profile/reads.py:127`). A present key is refused with a targeted message naming decision 307 in `profile/rules.py` (before the generic unknown-key error) and in `FolderRules.from_values` (`concepts/discover.py:97-100`, which S3 reaches without the loader in tests).
- Dropped narrow alternative: option 1 (`root_level_images: free_style`, protocol-bound).

### Consumer trace ("which concept owns this file" and the root concept)

| # | Consumer | file:line | Today | Change |
|---|---|---|---|---|
| 1 | Root concept constant, key check, hash view | `concepts/discover.py:31, 97-100, 161` | `ROOT_CONCEPT` pinned; key required; key in `hash_view` | remove the constant, the field and the hash-view entry; refusal naming decision 307 |
| 2 | Discovery loop | `concepts/discover.py:507-517, 551-597` | folder `""` is a concept named by `root_folder_name` (282-294); counts in `leaf_counts` (so a subfolder with the root's name loses its unique CSV leaf match) | skip `""` before the loop and before `leaf_counts`; a root concept text file goes into `notes` as ignored (decision 307); `root_folder_name` and its note go (no other caller: grep) |
| 3 | CSV / text file / folder-name keyword sources | `discover.py:553-576`, `_match_row` 609-634 (path match already needs `folder` non-empty, 619) | root got keywords from root `info.txt`, a CSV leaf row, or the root name | not reached for `""` (row 2) |
| 4 | Info-tree match, references | `discover.py:420-442, 445-489` | `""` can match an info-tree root folder; a reference folder directly under the root attaches to the root concept | `""` is not in `folders`/`known`: the existing note "holds no image directly, so it is not a concept" (482-485) gets a decision-307 wording for the root |
| 5 | S3 prepare: folder counts, empty source | `concepts/run.py:192-205`, `inputs.py:146-156` | counts include `""`; no folder -> `ConceptsInputError` (194) | counts of concept folders only; root-only source: see "Empty-root case" |
| 6 | S3 image population (statistics, scores, keyword scores, prototypes, references) | `compute.py:176-200` (`fill_slab` over every embedded row), `compute.py:286-297` (`own_ordinals`), `compute.py:319-320`, `prototypes.py:30-32, 76`, `refstage.py:256-257`, `refnear.py:148`, `run.py:204, 852` | every S2 row of the source, root images included, gets a `concept_scores` row and enters every concept's median/MAD | one reader `concept_population(store, ref, dim, folder_to_ordinal)` in `inputs.py`: an S2 row is in S3 iff it has an `ok` occurrence in a concept folder of that shard (exactly the rows with a non-empty `own_concept_ids`); `n_images` counts that population. Free-style files have no S3 row, so root files must not have one either, and the subfolder statistics must not see them |
| 7 | S3 health | `health.py:21-45` | reads own ids | no change (root never owns) |
| 8 | S5 representative election | `flags/rep.py:49-50` (`folder_mode_first`), stage keys `flags/run.py:113`, `CODE_VERSION` `flags/run.py:44` | a root file ranks as folder mode | rank by the effective mode (root of a folder source -> free-style); bump `flags.v3` -> `flags.v4` |
| 9 | S6 routing | `router/run.py:195-205` (jobs), `503-584` (`route_shard`; 553-557 makes a rep with no concept `uncertain`), `320-347` (`free_row`), `255-280` (orphans), `CODE_VERSION` 51 | a root rep is routed in its S3 shard with the root concept as own (or `uncertain` without one) | in `route_shard`, a rep whose folder is the root goes through `free_row` (general_only, or uncertain with member-folder candidates only: exactly the free-style row); a folder source with no concept gets the free job (`free_shard_id`) like a free-style source; bump `router.v2` -> `router.v3`. The defensive `uncertain` for a non-root folder without a concept stays (R-001) |
| 10 | S6 `is_own` / own pairs | `router/run.py:427-483` (`concept_pairs`), `602-620` | own ordinal from `folder_ordinal.get(folder)` | no change: root never in `folder_ordinal`; root reps never reach it (row 9) |
| 11 | S7 own requests | queue built from routing rows (`decision/inputs.py:143-166`, imported S7 `build_queue`) | own request when `concept_ordinal` is set | no change: free rows have `concept_ordinal=None` |
| 12 | S8 facts and tags | `decision/run.py:205-207` (`source_mode` per source), `policy.py:277-282` (free-style: plain keep, no tags), `396-405` | a root file is decided as folder mode (`_concept`, root tags) | `Facts.source_mode` = effective mode; policy salt `decisions.policy.v6` -> `v7` (`decision/settings.py:117`) |
| 13 | S8 `remove` reasons / S9 manifest `tags` | `export/manifest.py`, `export/run.py:130` | tags from decisions | no change (rows follow S8) |
| 14 | S9 report folder health | `export/report.py:72-93` (`""` is a folder row, line 84) | root listed as a folder | skip `""` (not a concept folder); bump `export.v2` -> `export.v3` (`export/settings.py:31`) |
| 15 | Apply by-tag layout | `apply/plan.py:242-250` | kept untagged -> `settings.untagged_folder` (249), whatever the mode | no change; regression test: root file kept without tag lands in the untagged folder |
| 16 | Review export | `review/export.py:272-299` (`_own_folder_concept`), `397-402` (`no_folder_concept` count) | a root item of a folder source gets the root concept as own | effective mode: no own concept and not counted as `no_folder_concept` |
| 17 | Ground-truth answer keys | `ground_truth/scenarios.py:179-195` (`free_style_mix`: `expected=()`), `composed.py:190-201, 220-228` (flat root: "no concept is known to the pipeline") | answer keys already expect no tag for root files | no change (now the pipeline agrees); `benchmarks.py` imports defect benchmarks only (no concept): no change |
| 18 | Fit collectors | `fit/inputs.py:98-140` (folder items via `ordinal_of`, root counted `without_concept` 138-140), `fit/pairs.py:287-288, 379-399` (iterates S3 score rows) | root images give own-concept rows of the root concept | no code change: root has no S3 row (row 6), so no pair row, as S6; `without_concept` stops counting root folders only if I exclude `""` there (yes, one line, so the count means "folder S3 should have scored") |
| 19 | Profile model / reads / schema export | `profile/model.py:527`, `profile/reads.py:127`, `contracts/schemas/profile.v0.schema.json:95,177`, `tests/profile/test_schema_export.py` | key required, read by S3 | key removed; regenerated schema; targeted refusal (option 2) |
| 20 | Examples and tests' values | `configs/curation.example.yaml:28`, `tests/concepts/c_helpers.py:240`, `test_discover.py:145-152, 202`, `test_s3_adopt_parts.py:63`, `test_config_key_effect.py:203` | key present | remove the line; replace the tests (below) |
| 21 | Docs | `contracts/README.md:13` (Identity), `:102, :104` (concepts table, report notes), `docs/stages/S3-concept-scores.md:7`, `docs/implementation-notes.md:381`, S6/S8 stage docs where they say "folder-mode representative" | root files belong to the root concept | new Identity rule (decision 307); S3 population rule; empty-root case |

Out of the trace (checked, unaffected): S0/S1 decode and listing (`decode/listing.py:96`, root `info.txt` stays excluded by `input.listing.exclude_concept_files`), S2 embeds every image (dedup needs them), `gpu_pass/plan.py:157` (reference jobs per concept folder).

Shared rule: one pure helper `effective_mode(source_mode, folder) -> "folder" | "free_style"` in a new dependency-free module `src/curation/source_mode.py` (root = `""`, the `files.folder` of a root file, `decode/tables.py:106`), used by rows 8, 9, 12, 14, 16, 18, so no stage re-derives it.

### Empty-root case (folder-mode source whose images all sit in the root)

- S3: no crash. The source gets status `no_concepts` in the S3 run report with a warning line `source <id>: folder mode with no subfolder holding images: its <n> images are free-style (decision 307)`; S3 commits a zero-row `concepts` shard (so "S3 ran, no concept" is distinguishable from "S3 not run") and no text/stats/scores shards. Replaces the refusal at `concepts/run.py:193-194`.
- S6: the source gets the free job; every rep is `general_only` (or `uncertain` with member candidates from other sources).
- S8/S9: every image passes the general filters; kept rows have empty `tags`; the S9 report counts them in `kept_untagged_rows` and the manifest holds every row (never an empty manifest). A regression test runs S3 -> S6 -> S8 -> S9 on such a source.
- To verify while building: how `RouterInputs._chain` (`router/inputs.py`) reads a source with a zero-row concepts shard; if it needs the stats chain, the zero-concept branch is taken before `_chain`.

### Identity bump (R-031, decisions 265, 267)

- `concepts/plan.py:37` `CODE_VERSION` `concepts.v1` -> `concepts.v2`: it enters every S3 stage hash (`plan.py:93`) and is the `code` part of the adoption parts (`adopt.py:37`); `storage/adopt.py:31, 53, 106` treat `code` as identity, so `adopt_stale_config: [concept_scores]` never adopts a v1 shard ("stage code version changed"). The `hash_view` loses `root_level_images` as well.
- Downstream bumps: `flags.v4`, `router.v3`, `decisions.policy.v7`, `export.v3` (rows 8, 9, 12, 14).
- Test: commit S3 under the current code, rerun with the new code: every S3 shard recomputed (`resume_check` not done), and with `adopt_stale_config` listing `concept_scores` the old shard is refused with the code-version reason, never adopted.

### Questions (ranked; proposed answer in brackets, taken as the PM decision unless overruled)

1. Option 2 (remove and refuse the key)? [yes, reasons above]
2. Root images leave the S3 population (statistics and scores), not just the concepts: subfolder z-scores change for sources that had root files (they change anyway: the root column and ordinal 0 disappear, so every ordinal of such a source shifts by one). [yes: "byte-for-byte like free-style from S3 on" needs it]
3. "Candidates exactly as for any free-style image" means member-folder candidates only (R-005), no S3 text top-K candidates for root images. [yes: `free_row`, `router/run.py:320-324`]
4. The differential test: no S0-S9 harness exists in `tests/`; I build it per stage on the same two layouts (S3 harness of `tests/concepts/c_helpers.py`, S5 `elect`, S6 `run_router` with the test inputs double, S8 shard decision, S9 manifest), each comparing the root layout with the free-style layout. [acceptable; a full-chain harness is a separate task]
5. Ordinal shift: committed concept-tree verdicts and review verdicts that reference ordinals of a source with root files are bound to the old S3 attempt and become stale. [expected; they rerun through their own digests; listed as a risk, no migration]

### Plan

1. Shared helper + discovery (rows 1-4, 19-20): `source_mode.py`, `discover.py`, profile model/reads/rules/schema, example config.
2. S3 population and empty-root case (rows 5-7): `inputs.py`, `compute.py`, `prototypes.py`, `refstage.py`, `refnear.py`, `run.py`, `plan.py` (v2).
3. S5, S6, S8, S9, review (rows 8, 9, 12, 14, 16, 18) with their version bumps.
4. Docs (row 21) and `docs/implementation-notes.md` entry.
5. Tests and checks below; mutants; cleanup; handoff.

### Tests (new or changed)

- `tests/concepts/test_discover.py`: replace `test_root_level_images_belong_to_the_root_folder_concept` with: root files give no concept; a root `info.txt` and a CSV row naming the root (path `""` or the root leaf) give no keyword and a note; a subfolder named like the root folder now matches its CSV leaf row; subfolder concepts equal to the expected ones (regression on the `tree_files` layout, which has 2 root files: `c_helpers.py:47-49`). Refusal: `root_level_images` present (any value) -> error naming decision 307.
- Hypothesis partition test (`ci` profile, derandomized): random trees with root files; every image belongs to exactly one of {its subfolder's concept, the free set}; root images never to a concept.
- `tests/concepts/test_s3_stage.py`: statistics over concept-folder images only (update `test_statistics_are_the_exact_median_and_mad_over_all_images`); root contents have no `concept_scores`/`keyword_scores` row; S3 differential (tree vs the same tree without its root files: equal `concepts`, stats and scores rows apart from the digest columns); empty-root source -> `no_concepts`, zero-row concepts shard, no crash.
- Identity: old-code shards recomputed, never adopted (`test_s3_adopt_parts.py` replaces line 63's key with the code-version case).
- S5/S6/S8/S9/review/apply differential and regressions: root rep routes to the free-style row; root occurrence decided `keep` without tags; manifest row equal to the free-style row apart from `source_id`, `relative_path` (and `occurrence_id`, shard ids, input digests, attempt ids); review export gives no own concept and no `no_folder_concept` count; apply puts a kept untagged root file in the untagged folder.
- Profile: `test_config_key_effect.py` row removed; schema export test; refusal test for the old key.
- Class sets through `test_slot.py`, `-n 2`, basetemp `<root>/.tmp/rootfree/bt`: `tests/concepts`, every test importing a changed module, the configs sweep (`rg -l "configs/" tests`), `test_config_key_effect`, digest-pin suites, `tests/profile/test_schema_export.py`; `tests/ground_truth` only if benchmarks change (they do not: `not_run` expected). `test_evidence_hash_scopes`, `test_json_depth`: `not_run` (do not exist).
- Mutants (4-8, scratch copy): skip of `""` in discovery; population filter; `effective_mode`; `route_shard` root branch; S8 `source_mode`; the code-version bump; the refusal.

### Unknowns and failure modes

- `RouterInputs` reading a zero-concept source (empty-root case) may need its own branch (noted above).
- S3 GPU worker path (`concepts/worker.py`) may read embeddings itself: the population filter must cover it, or scores and statistics disagree on `n_images` (`fill_slab` raises `ConceptsStale` on a count mismatch, so the failure would be loud).
- Digest-pin suites will change (code versions); the new pins are recomputed, never typed by hand.

## Steps

- Step 0 written (about 50 tool calls). Approved by the PM (QA FEEDBACK, questions 1-5 as proposed).
- Step 1: `source_mode.py` (`effective_mode`, `ROOT_FOLDER`, retired-key text); `discover.py` skips the root (notes for the root count and a root text file), `root_folder_name` removed; profile key retired through `Obj._retired` (`model.py`), `reads.py` row and schema entries removed; example config line removed.
- Step 2: S3 population = contents with an `ok` file in a subfolder (`inputs.read_population`, `population_rows`) used by `fill_slab`, `score_shard`, `score_reference_shard`; `concepts.v2`. Unknown resolved: `concepts/worker.py` reads no embedding (grep: no `read_`/`embedding`), it gets the parent's arrays. Root-only source: Step 0 said "zero-row concepts shard and no other shard"; built instead as a full EMPTY chain (text shard of 0 rows committed in the parent without a model, 0 stats blocks, empty score shards committed in the parent, empty health) so every `open_chain` reader works unchanged. Tests: `test_s3_rootfree.py` (differential, root-only), `test_s3_stage.py` counts 8->7 concepts, 29->27 images; 2 + 41 pass.
- Step 3 (done in code): S5 `flags/rep.py` effective mode, `flags.v4` (+ hash test in `tests/flags/test_s5_rep.py`); S6 `router/run.py` root reps -> `free_row`, folder sources with 0 concepts -> free job and no calibrator, `router.v3` (`tests/router/test_s6_rootfree.py`: differential, zero-concept, hash; pin in `test_s6_refann.py` recomputed: only stage hash + routing changed); S8 `DecisionSettings.occurrence_mode` used by `decision/run.py` Facts and `review/export.py` (both call sites), salt `decisions.policy.v7` (`POLICY_SALT`; pin in `test_s8_settings.py` recomputed from the test output); S9 report folder health skips the root, `export.v3` (`test_s9_stage.py` 2 expectations); fit `fit/inputs.py` skips root files of folder items. Suites tests/decision, export, review, router, fit: 2147 passed, 3 failed (the 3 expectations, fixed after).
- Step 3b: `tests/decision/test_s8_rootfree.py` (S8 differential via `run_decisions` on `MemInputs`, review-export `_own_folder_concept` for a root item, `occurrence_mode` table); `tests/profile/test_rootfree_profile.py` (example loads; the key refused with "removed: decision 307 ... delete this line" for two values). Apply: no code change (`apply/plan.py:249` sends any kept untagged row to `export.untagged_folder`, covered by `tests/apply/test_apply_plan.py:205`).
- Step 4: docs: `contracts/README.md` (Identity `concept_id`, `concepts.folder`/`folder_name`, report `notes`), `docs/stages/S3-concept-scores.md` (Concepts paragraph), `docs/implementation-notes.md` (new T-ROOTFREE entry; the line-381 key list marks the key retired), `configs/curation.example.yaml` comment.
- Step 5: ruff check/format clean, mypy clean on both platforms (quoted below); 8 mutants, all killed; class sets below.
- Step 5b: A1 found 7 stale root-concept expectations in `tests/concepts`, fixed: `test_reference_discovery.py` (concepts `["A"]`, index 0; the root's `reference/` is now an orphan note, 2 notes in `test_max_k`; outcome line `1 concept(s), 1 used of 2 usable`), `test_s3_spawn.py` (29 -> 27 scores), `test_s3_keyword_sources.py` (a renamed root now changes no digest: asserted equal), `test_s3t_stage.py` (8 -> 7 concepts). Code fix found by them: the orphan note of a root `reference/` folder said "holds no image directly" (false when the root holds images); it now says "the source root is never a concept (decision 307)" (`discover.py` `attach_references`; doc line in `docs/stages/S3-concept-scores.md`), as Step 0 table row 4 planned.

## Completion report

- **Work completed:** decision 307 end to end (S3 discovery and population, S5 election, S6 routing, S8 facts, review export, S9 report, fit folder items, profile, schema, example, docs).
- **Result and evidence:** differential tests per stage pass (S3 `test_s3_rootfree.py`, S5 `test_s5_rep.py::test_s5_rep_a_root_file_of_a_folder_source_ranks_as_free_style`, S6 `test_s6_rootfree.py`, S8 `test_s8_rootfree.py`); partition property test (`test_discover.py::test_discovery_partitions_every_image_into_one_concept_or_the_free_set`, Hypothesis, the suite's `ci` profile); subfolder regression (`test_subfolder_concepts_are_unchanged_by_root_files`, and the S3 differential); empty-root case (`test_a_folder_source_with_only_root_images_has_no_concept_and_s3_does_not_fail`, `test_a_folder_source_without_a_concept_is_routed_as_free_style_without_a_calibrator`).
- **Differential columns that may differ:** S3: none of the table columns (floats to 1e-6: keyword statistics and prototype sums differ in the last bits when the decode shards group other files; concepts, concept statistics and health are bit-equal); the states' shard ids, input digests, attempt ids and the concept report `notes`. S5: occurrence ids. S6: `source_id`, `relative_path`. S8: `occurrence_id`, `rep_occurrence_id`.
- **Important changes and reasons:** see `docs/implementation-notes.md` T-ROOTFREE (1)-(8). Deviation from Step 0: the root-only source commits a full EMPTY S3 chain (not a lone zero-row concepts shard), so no `open_chain` reader (S6, S8, tree, export, fit) needs a branch; the text shard of 0 rows and the empty score shards are committed in the parent with no worker and no model.
- **Problems, risks and remaining work:** ordinal shift for sources that had root files (tree and review verdicts bound to the old S3 attempts go stale and rerun; no migration). A root-only folder source now passes S3 where it was refused before (`concepts/run.py:193` still refuses a source with no image at all). S9 report rows of root files leave `folder_health` (they stay in every count).

### Commands and results

- Base temp: `purge_tmp.py base-temp create --creator "pytest T-ROOTFREE" .tmp/rootfree/bt` (marker at `bt/`). Pytest wrapper `.tmp/rootfree/t.sh` (test_slot.py, `-n 2`, `--basetemp=.tmp/rootfree/bt/<run>`, `PYTHONPATH` = worktree `src`, `curation` imported from the worktree: asserted).
- Class set B (fit, cli, dedup importers, embedding_eval, gpu_pass importers, ground_truth importers, stages, storage importers, vlm, configs sweep `tests/export/test_s9_settings.py`): `3269 passed, 14 skipped in 401.08s`. Ran before the final `ruff format` (format-only edits) of the changed files.
- Class set A (first attempt, one command): stopped by the 10-minute background limit, no result; a CIM lookup of its basetemp found no leftover process. Rerun as A1 (`tests/concepts`) and A2 (`tests/profile`, `flags`, `apply`, `decision`, `export`, `review`, `router`).
- A1 `tests/concepts`: `7 failed, 460 passed in 435.91s` (the 7 stale expectations of Step 5b); rerun of the 5 affected files (a3: `test_reference_discovery.py`, `test_s3_spawn.py`, `test_s3_keyword_sources.py`, `test_s3t_stage.py`, `test_discover.py`): `86 passed in 151.12s`. Comment-only moves (line length) were made after a3 started; ruff and mypy below ran on the final bytes.
- A2: `3639 passed, 6 skipped in 800.56s`. It started before the Step 5b note-wording change in `discover.py`; that change reaches only the S3 reference notes, covered by a3.
- x1 `test_s9_stage.py::test_the_decision_307_export_code_version_changes_the_stage_hash`: `1 passed in 1.00s`; ruff check `All checks passed!`, format `1 file already formatted`.
- Earlier runs on the same code before formatting: `tests/decision export review router fit` 2147 passed, 3 failed (the 3 expectations, then fixed: 130 passed on the changed files).
- `ruff check src tests`: `All checks passed!`; `ruff format --check src tests`: `660 files already formatted`. Final bytes: `ruff check .`: `All checks passed!`; `ruff format --check .`: `1 file would be reformatted, 1187 files already formatted`, the one file being `docs\dependencies-and-environments.md:72:44`, not touched by this task (pre-existing).
- `mypy` (configured files): `Success: no issues found in 568 source files`; `mypy --platform linux`: `Success: no issues found in 568 source files`.
- Mutants (`.tmp/rootfree/mutants.py`, copy of `src` 3.8 MB each, `-o pythonpath=<copy>`): m1 root kept as a concept (discover) killed by `test_discover.py:147`; m2 root files in the S3 population killed (`test_s3_rootfree.py:87`, 29 == 27); m3 `effective_mode` folder for the root killed (`test_s8_rootfree.py:73`); m4 S6 root reps through the concept path killed (`test_s6_rootfree.py:78`); m5 S8 source mode instead of occurrence mode killed (`test_s8_rootfree.py:73`); m6 `concepts.v1` kept killed (`test_s3_adopt_parts.py:72`); m7 retired key accepted by S3 killed (`test_discover.py`, DID NOT RAISE); m8 zero-concept source keeps score jobs killed (`test_s6_rootfree.py:106`). 8/8 killed.
- Cleanup: no process of mine left (CIM lookup of `rootfree/bt|mut|tmp` command lines: 0); `purge_tmp.py purge-children .tmp/rootfree bt mut mypy ruffc tmp`: `freed ~1.94 GB` (bt 1.79, mut 0.02, mypy 0.13); scripts `t.sh`, `mt.sh`, `mutants.py` and the empty `.tmp/rootfree` removed.
- `not_run`: `test_evidence_hash_scopes`, `test_json_depth` (do not exist); `tests/ground_truth` as a whole (not touched; only its importers of changed modules ran in set B); the full suite (brief: never).

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Consumers of the root concept and of "which concept owns a file" | trace table in Step 0 (file:line at `54fec58`) | raw | 7 places change; S7, apply, ground-truth keys need none | source-verified |
| Does a retired profile key give a targeted message? | `src/curation/profile/spec.py:414-424`, `model.py:64-78` (`_retired`) | raw | `unknown key ... (removed: <why>)` | source-verified |
| Is the S3 code version identity for adoption? | `src/curation/storage/adopt.py:31,49-53,106`, `concepts/adopt.py:24-38` | raw | `code` is identity: "stage code version changed" | source-verified |
| Does the S3 worker read embeddings itself? | `src/curation/concepts/worker.py` (grep `read_`, `embedding`: none) | raw | no; the parent's `fill_slab`/`score_shard` arrays reach it | source-verified |
| Do S5/S6/S8/S9 hashes carry their code version? | `flags/run.py:75-83`, `router/run.py:101-127`, `decision/settings.py:117`, `export/settings.py:31` | raw | yes, each bump changes its stage hash | source-verified |
| External API | none | n/a | project-owned code only | n/a |

### Configuration impact

- `input.folder_mode.root_level_images`: removed (decision 307, no choice left); refused when present by the loader (`Obj._retired`) and by `FolderRules.from_values`. No other setting changes; no new setting.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Root files are free-style (no switch) | none: product rule of decision 307 | n/a | example comment `configs/curation.example.yaml:27` | refusal: `tests/profile/test_rootfree_profile.py` (2 values), `test_discover.py::test_configuration_refusals` (2 values); behaviour: the differential tests | protocol-bound (decision 307) |
| `ROOT_FOLDER = ""` | `files.folder` of a root file (`decode/tables.py:106`) | n/a | n/a | partition property test | protocol-bound |
| `FOLDER`, `FREE_STYLE` in `source_mode.py` | `input.sources[].mode` enum | profile enum | example sources | existing mode refusals (`decision/settings.py:238`, `router/settings.py:204`) | protocol-bound |
| `OK_STATUS = "ok"` in `concepts/inputs.py` | `files.status` (contracts) | n/a | n/a | `test_s3_rootfree.py` | protocol-bound |
| `ROOT_LEVEL_IMAGES_RETIRED` message | n/a | n/a | n/a | message asserted in both refusal tests | protocol-bound |
| `max(n_images, 1)` in `block_width` | n/a | n/a | n/a | root-only S3 test | safety-bound (no division by zero for 0 columns) |
| `NO_TEXT_ENCODER` | n/a | raises if ever called | n/a | root-only S3 test (0 rows, never called) | safety-bound |
| Version strings `concepts.v2`, `flags.v4`, `router.v3`, `decisions.policy.v7`, `export.v3` | stage hashes | n/a | n/a | `test_s3_adopt_parts.py::test_a_concepts_v1_shard_is_refused_never_adopted`, `test_s5_rep.py::...code_version...`, `test_s6_rootfree.py::...code_version...`, `test_s8_settings.py::test_numeric_stage_hash_matches_94a11e0`, `test_s9_stage.py::test_the_decision_307_export_code_version_changes_the_stage_hash` | artifact-bound |

### Pre-mortem of the new code

1. A reader of `concept_scores` that assumed one row per embedded content now meets root contents without a row: S6 routes them first (`route_shard`), and `refstage` checks only population contents, but an untested reader could still raise.
2. The empty chain of a root-only source depends on `stats_blocks` planning 0 blocks for 0 concepts; if that ever changes, `block_width(…, 0)` keeps the width defined but a block of 0 columns would be planned.
3. The float tolerance in the S3 differential (1e-6) could hide a real small change in keyword statistics; concept statistics, concepts and health are compared bit-for-bit to bound it.
4. `effective_mode` relies on `files.folder == ""` meaning the root; a decode change of that convention would silently move every root file into folder mode (the partition test and m3 would catch it).
5. Stale ordinal-bound verdicts (tree, review) of sources that had root files rerun only through their digests; a consumer that caches ordinals outside a digest would mislabel.

### Noticed, not done

- `concepts/run.py:193` still refuses a folder source with no image file at all (out of scope; unchanged meaning).
- `tests/fit` collectors count root files nowhere now; the fit report has no "free-style root files" count (not asked).

## Handoff

- **Current status:** implementation done in the worktree, uncommitted; lint, format and mypy clean; mutants 8/8 killed; class sets A (A1 + fixed-file rerun, A2, x1) and B passed; `.tmp/rootfree` removed.
- **What was already done:** Step 0 (approved), steps 1-5, docs, tests, mutants.
- **What the next agent must do:** review (fresh agent) the delta; the PM commits and records decisions 307/309 applied plus the option 2 and empty-chain deviation as PM decisions pending user review.
- **What must not be repeated:** the consumer trace (Step 0 table), the mutant runs, class sets A and B, the pin recomputation (values come from the test output).

## Review (Gemini Flash)

Reviewer: Gemini 3.8 Flash (high), read-only workspace on `54fec58..25a2dbe`. Verdict: **PASS**, no P0-P3. Checked S3 discovery and population, S5 rep election, S6 `route_shard` and member candidates, S7 queue (no own request without an ordinal), S8 `Facts.source_mode`, S9 report and manifest, review export, apply untagged fallback, the four differential tests, the empty-root chain, the five version bumps with `adopt_stale_config` refusal, R-001, schema, READ_RULES, example profile and docs. It judged the full empty S3 chain correct. Full report: PM state `rootfree-gem1-review.md`.

## Review (Codex)

Reviewer: Codex (codex-review profile), branch `rootfree` HEAD `25a2dbe`. Verdict: **FAIL, review incomplete**; 0 proven P0-P2. The 50 assigned tests passed.
- RF-C1 / P3 / `tests/concepts/test_s3_rootfree.py:117`: the root-only regression stops at S3; S6 and S8 coverage uses doubles, so no committed test runs real readers through S3 -> S5 -> S6 -> S8 -> S9 for a root-only source, nor the layout nested `outer/inner` concepts plus root files, root `info.txt`, a CSV row and `reference/` directly under the root.
- Two reviewer probes stopped on setup (missing `tests/` on `sys.path`; Windows path over 259 characters from a long base temp), not on product behaviour.
- PM action: fix round 1 adds the real-reader regressions with short paths (RF-C1).

## Fix round 1

Brief: PM `[NEW TASK] T-ROOTFREE fix round 1` (RF-C1, P3). Fresh worker; build `25a2dbe`. Tests first; product code only if a new test exposes a defect (then stop and report with the RCA).

### Step 0

**RCA (S31).** RF-C1 cause class: an end-to-end behaviour proven only stage by stage, with doubles at the stage boundaries (S6 `NoConceptInputs`, S8 `MemInputs`), so no committed test joins the real S3 chain to the real S5/S6/S8/S9 readers.

**Sweep: readers of the S3 chain, and which committed test reads an empty or root-only chain with the real reader**

| # | Reader | file:line | Committed real-reader test on an empty/root-only S3 chain | New test |
|---|---|---|---|---|
| 1 | S3 readers (`open_chain`, `read_concepts`, scores, stats, health, report) | `concepts/reader.py:38` | `tests/concepts/test_s3_rootfree.py:117` | (a), (b) |
| 2 | S3 resume (`current_chain`, `ran`) | `concepts/run.py:473`, `:138` | `test_s3_rootfree.py:131-132` (`ran == []`) | (c) |
| 3 | S6 router inputs `StorageInputs` (`_chain`, concepts, health, keyword stats, score shards) | `router/inputs.py:139-241` | none (`test_s6_rootfree.py:93,109` is the `NoConceptInputs` double) | (a), (b), (c) |
| 4 | S6 zero-concept free job / root rep branch in `route_shard` | `router/run.py:195-205, 503-584` | none on real inputs (double only) | (a), (b) |
| 5 | S7 queue from real routing rows (`rebuild_queue` -> `vlm/stage.py:317 build_queue`) | `decision/inputs.py:159` | none | (a) asserts the empty queue |
| 6 | S8 `StorageDecisionInputs` (`_chain`, `concept_keywords`, `concept_folders`) | `decision/inputs.py:216, 247, 316` | none (`test_s8_rootfree.py:66` is `MemInputs`) | (a), (b), (c) |
| 7 | S9 `run_export` / manifest / report over `DecisionInputs` | `export/run.py:263` | none | (a), (b), (c) |
| 8 | S9 adopted S3 states | `export/adopted.py:70` | none | not covered -> Noticed |
| 9 | Review export (`concept_folders`, `concept_keywords`) | `review/export.py:368` | none (`test_s8_rootfree.py:80` calls `_own_folder_concept` only) | not covered -> Noticed |
| 10 | Review import / review run `TagBook(concept_keywords)` | `review/import_.py:126`, `review/run.py:666` | none | not covered -> Noticed |
| 11 | Fit inputs over the S3 chain | `fit/inputs.py:364-370` | none | not covered -> Noticed |
| 12 | Concept tree S3t over S3 concepts | `concepts/tree/reader.py:107` | `test_s3t_stage.py:796` (free-style source only; root-only folder source: none) | not covered -> Noticed |
| 13 | Embedding-eval export | `embedding_eval/export.py:54` | none | not covered -> Noticed |
| 14 | CLI compose committed-row counts | `cli/compose.py:300` | none | not covered -> Noticed |

**Helpers reused (research, source-verified):** `c_helpers.build_project` (`tests/concepts/c_helpers.py:320`: real S0/S1 decode + S2 `run_pass` with the labelled tower doubles, including `scores.parquet`, `gpu_pass/shard.py:461`), `test_s3_rootfree.run` (`:33`, real `run_concepts`), `concepts/conftest.py:50` short `root` fixture; S5 `run_s5(store, settings)` with the real `StorageFlagInputs` (`flags/run.py:255-258`, `flags/inputs.py:110`), `s5_values` (`tests/flags/s5_helpers.py:94`); labelled S4 singleton double written through `store.shard_writer(CLUSTERS_STAGE, ...)` (as the Codex probe); S6 `run_router(store, settings, StorageInputs(...))` (`router/run.py:161`, `router/inputs.py`), `s6_settings` / `s6_calibrator_doc` / `s6_write_json` (`tests/router/s6_helpers.py:71, 85, 133`); S7 `rebuild_queue` (`decision/inputs.py:159`); S8 `run_decisions(store, settings, StorageDecisionInputs(...), run_id=)` (`decision/run.py:338`), `s8_helpers.values/settings` (`:35, :88`); S9 `run_export(...)` (`export/run.py:263`), `s9_helpers.export_settings` (`:42`). Resume fields: S3 `ran`, S5 `PhaseResult.status` (`flags/run.py:52`), S6/S8 `ShardResult.status` (`router/run.py:81`, `decision/run.py:74`), S9 `ExportSummary.status` (`export/run.py:50`).

**Test plan** (one new file `tests/concepts/test_rootfree_chain.py`; it adds `tests/flags`, `router`, `decision`, `export` to `sys.path` as the sibling conftests do; short fixture names, the `root` fixture, base temp `.tmp/rf1/bt`):
- Shared `_chain(project, sources)` helper: S3 (real) -> labelled S4 singletons -> S5 real readers (general filters: test-only typed blur threshold so every image carries a general-filter flag, as the Codex probe) -> S6 real `StorageInputs` (labelled calibrator doc only when the source has concepts) -> S7 `rebuild_queue` -> S8 real -> S9 real; returns the summaries, routing rows and manifest rows.
- (a) root-only folder source (`r1.jpg`, `r2.jpg`, root `info.txt`): every image in the manifest, `remove` false, `tags == []`, general-filter reason present, routing `general_only` with `concept_ordinal` null, S7 queue `[]`, S8 and S9 `done`.
- (b) layout `outer/{a,b}.jpg`, `outer/inner/{a,b}.jpg` (+ its `info.txt`), root `r1.jpg`, root `info.txt`, `mapping.csv` with a row for the root, `reference/` directly under the root. Asserts: concept folders `["outer", "outer/inner"]`, no keyword/tag from the root text file or CSV row anywhere (concepts, routing, manifest); S3 concepts/stats/scores equal to the same tree without the root files (as `test_s3_rootfree.py:76`); the root file's S6 routing row and S8/S9 manifest row equal to the same file in a free-style source, apart from source, path, occurrence and shard/digest/attempt/run columns. If subfolder images make the S7 queue non-empty, the profile sets no VLM call (`vlm.max_calls_per_cluster` budget 0 -> empty queue; R-001 keeps them `uncertain`), checked at build time.
- (c) rerun (a) and (b) on the same stores: S3 `ran == []` per source; S5 phases, S6 and S8 shards `resumed`; S9 `resumed`.
- Test-only helper change if needed: an optional `mode` for the main source in `c_helpers.build_project` (default unchanged) to build the free-style twin.
- Mutants (scratch copy of the one changed file, `-o pythonpath=<copy>`): m1 `router/run.py route_shard` sends a root rep down the concept path; m2 `discover.py` keeps the root as a concept; m3 `decision/run.py` uses the source mode instead of `occurrence_mode`; (m4 optional) `router/run.py` zero-concept source keeps its score job. (a) must kill m1 and m2.
- Class set (test_slot, `-n 2`): the new file, `tests/concepts/test_s3_rootfree.py`, `tests/router/test_s6_rootfree.py`, `tests/decision/test_s8_rootfree.py`, `tests/export`. Configs sweep, `test_config_key_effect`, digest pins: `not_run` (no config, no pin change).

**Unknowns:** whether a folder source with concepts needs the S6 calibrator file through `StorageInputs` (expected yes: labelled doc); whether the subfolder images of (b) leave a non-empty S7 queue (handled by the zero-call budget above); the exact CSV row format of `mapping.csv` (`stage_helpers.py:75`). Questions: none.

### Steps (fix round 1)

- Step 0 approved (QA FEEDBACK). Step 1: `c_helpers.build_project(mode=...)` (test-only, default unchanged); `tests/concepts/test_rootfree_chain.py` (a), (b), (c x2): 4 passed. S7 in (b): the labelled calibrator double (`p = sigmoid(20 is_own - 10)`) leaves the queue empty (asserted `queue == []`), so neither the S7 double nor a zero budget was needed. Next: mutants.

- Step 2: mutants via `.tmp/rf1/mutants.py` (overlay of ONE mutated module plus `__init__` shims that put the overlay first on the package `__path__`; the rest of `curation` read in place; `-o pythonpath=<overlay>`). m0 (unmutated overlay): 4 passed. Then ruff, format, mypy; class set.

### Results (fix round 1)

- **Changed files:** `tests/concepts/test_rootfree_chain.py` (new), `tests/concepts/c_helpers.py` (`build_project(..., *, mode="folder")`: `main`'s mode in the decode and S2 values, and `Project.sources` set for a non-folder main so S3 settings see it). No product code, config, doc or pin changed.
- **What the tests prove (real S3 -> S5 -> S6 -> S7 queue -> S8 -> S9 readers/writers, one store per tree):** (a) root-only folder source (2 root images + root `info.txt`): 0 concepts, S5 phases `done`, S7 queue `[]`, S8/S9 `done`, both images in the manifest, `remove` false, `tags == []`, general-filter reasons present, routing `general_only` with `concept_ordinal` null; routing and manifest rows equal to the same bytes in a free-style source apart from `WHERE` columns (source, path, occurrence ids, run id, config hash, S6 stage hash, which binds the profile's source modes). (b) nested `outer`, `outer/inner` + root image, root `info.txt`, CSV rows for `""` and the root leaf `in`, `reference/` under the root: concept folders exactly `["outer", "outer/inner"]`; concepts, concept stats, concept and keyword scores equal to the tree without the root files; every manifest tag is a subfolder-concept keyword; the root row equals its free-style twin; every subfolder routing and manifest row equals the stripped tree's; `outer/inner` images carry that concept's keywords. (c) both layouts rerun on the same store: S3 `ran == []`, S5 phases, S6 and S8 shards `resumed`, S9 `resumed`, manifest unchanged.
- **Labelled doubles:** S0-S2 tower doubles (`c_helpers`), S4 singletons written through `store.shard_writer` (pattern of `tests/flags/test_s5_storage_inputs.py:80`), S6 calibrator file `p = sigmoid(20 is_own - 10)` built from `s6_calibrator_doc` (only for a folder source with a concept). No S7 double: the queue is empty in every case (asserted), so no zero-budget key either.
- **Mutants** (`.tmp/rf1/mutants.py`, one file each, overlay; each run of the new file, `-n 0`): m0 unmutated overlay `4 passed`; m1 `router/run.py:524-525` root reps down the concept path: KILLED by (b) only (`1 failed, 3 passed`); m2 `discover.py:282` root concept restored: KILLED by (a), (b), (c x2) (`4 failed`); m3 `decision/run.py:207` S8 decides a root file in folder mode: SURVIVED (`4 passed`); m4 `router/run.py:175` zero-concept source keeps its score jobs: KILLED by (a), (c root_only) (`2 failed, 2 passed`).
  - Brief deviation: (a) cannot kill m1 by construction: a source with no concept gets the free job (`router/run.py:175, 202-211`) and never reaches `route_shard`; m1 is killed by (b), the layout where root reps share an S3 shard with concept reps.
  - m3 survival (cause corrected by the Codex delta re-review, RF-C2 P3): on these layouts the root files leave S8 early through the general-filter review return, before the source mode is consulted, so the S8 occurrence mode is behaviour-equivalent end to end here (a `general_only` row alone would not make the two modes equivalent); it stays pinned by the unit test `tests/decision/test_s8_rootfree.py:73` (killed m5 in the build round). A root copy of a subfolder image (mixed cluster) is the input that could separate it: not built (semantics of the root occurrence's tags in a mixed cluster not settled here; see Noticed).
- **Lint and types:** `ruff check tests/concepts/test_rootfree_chain.py tests/concepts/c_helpers.py`: `All checks passed!`; `ruff format --check` (same files): `2 files already formatted`; `mypy` (configured files): `Success: no issues found in 568 source files`; `mypy --platform linux`: `Success: no issues found in 568 source files`. The new file is not in the configured mypy `files` (only `tests/concepts/test_s3_*.py` matches); `mypy tests/concepts/test_rootfree_chain.py` alone: `error: Cannot find implementation or library stub for module named "s9_helpers"  [import-not-found]` (`tests/export` is not on `mypy_path`; config change out of scope).
- **Class set** (`.tmp/rf1/t.sh cs -n 2`, through `test_slot.py`, base temp `.tmp/rf1/bt/cs`): the new file, every test file importing `c_helpers` or `s3t_helpers` (20 files in `tests/concepts`, `tests/decision/test_s8_s5_store.py`, `tests/router/test_s6_rep_store.py`), `tests/router/test_s6_rootfree.py`, `tests/decision/test_s8_rootfree.py`, `tests/export`: `552 passed in 413.58s (0:06:53)`, on the final bytes.
- **Cleanup:** `purge_tmp.py purge-children .tmp/rf1 bt mut mypy mypyl tmp`: `freed ~0.37 GB` (bt 0.20, mypy caches 0.13 + 0.13; about 0.4 GB written in total, the reused `a1` base temps included). Kept small: `.tmp/rf1/mutants.py`, `t.sh`, `cs.log`. No process left (every pytest returned).
- `not_run`: configs sweep and `test_config_key_effect` (no config changed); digest-pin suites (no pin changed); `test_evidence_hash_scopes`, `test_json_depth` (do not exist); full suite (brief: never).

### Pre-mortem of the new test code

1. The calibrator double makes the queue empty by construction; a future S6 change that needs S7 for own concepts would fail (b) loudly (`queue == []`), not silently pass.
2. `WHERE` could hide a real difference in `stage_hash`/`config_hash`; every other column (outcome, reasons, flags, tags, band, ordinals, candidates) is compared exactly.
3. The S4 singleton double writes the S4 shard once; if S5 one day binds S4 by stage hash, (c) would still pass because the attempt is unchanged (intended: S4 is not under test).
4. Importing helpers from `test_s3_rootfree` couples the files; a rename there breaks this file at import (loud).
5. `outer` images go to review on the S2 score doubles' colour-driven NSFW/WATERMARK flags; (b) therefore asserts tags only on `outer/inner`, and the stripped-tree equality covers `outer` rows.

### Noticed, not done (fix round 1)

- Sweep rows 8-14 have no real-reader test on a root-only/empty S3 chain: S9 adopted states (`export/adopted.py:70`), review export (`review/export.py:368`), review import/run `TagBook` (`review/import_.py:126`, `review/run.py:666`), fit inputs (`fit/inputs.py:364`), concept tree on a root-only folder source (`concepts/tree/reader.py:107`), embedding-eval export (`embedding_eval/export.py:54`), CLI compose row counts (`cli/compose.py:300`).
- Mixed cluster (a root file that is an exact copy of a subfolder image): end-to-end behaviour of the root occurrence not tested; would separate mutant m3.
- `tests/export` is not on mypy `mypy_path` and the new file is outside the mypy `files` list.

### Handoff (fix round 1)

- **Current status:** RF-C1 addressed by tests only; new tests green; mutants m1, m2, m4 killed, m3 survived (explained); ruff, format, mypy (both platforms, configured set) clean; uncommitted.
- **What was already done:** Step 0 sweep table; `test_rootfree_chain.py` (a), (b), (c x2); `build_project(mode=)`; mutants m0-m4; class set (below).
- **What the next agent must do:** PM: review the delta (2 test files) and commit; decide whether the `Noticed` rows (review export, fit, tree on root-only chains; mixed root/subfolder cluster) become a task.
- **What must not be repeated:** the sweep, the mutant runs, the class set on these bytes; long base temps (use `.tmp/rf1/bt/<2 chars>`).

## Review (Codex delta, fix round 1)

Reviewer: Codex (codex-review profile, fresh session), delta `25a2dbe..ef4fd21`. Verdict: **PASS**, 0 P0-P2. RF-C1 closed: the four chain tests pass on real readers and writers; a probe confirmed non-empty concepts, stats and score tables, a 5-image nested manifest and a truly free-style twin; m1 re-run on a scratch copy is killed by (b). RF-C2 / P3: the m3 survival cause was misstated; corrected by the PM in the Fix round 1 section above. Full report: `<worktree>/.tmp/rootfree-cdx2-review.md` (copied to PM state).

## AUTO PROGRESS [rootfree] 2026-11-17T23:52:48+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (.):
  - `## rootfree`
  - `M ../../configs/curation.example.yaml`
  - `M ../../contracts/README.md`
  - `M ../../contracts/schemas/profile.v0.schema.json`
  - `M ../../docs/implementation-notes.md`
  - `M ../../docs/stages/S3-concept-scores.md`
  - `M ../../src/curation/concepts/compute.py`
  - `M ../../src/curation/concepts/discover.py`
  - `M ../../src/curation/concepts/inputs.py`
  - `M ../../src/curation/concepts/plan.py`
  - `M ../../src/curation/concepts/refstage.py`
  - `M ../../src/curation/concepts/run.py`
  - `M ../../src/curation/decision/run.py`
  - `M ../../src/curation/decision/settings.py`
  - `M ../../src/curation/export/report.py`
  - `... 23 more lines`
- last changed files: `<outside-root>/T-ROOTFREE.md`; `<outside-root>/test_s9_stage.py`; `<outside-root>/mt.sh`; `<outside-root>/mutants.py`; `<outside-root>/test_s8_rootfree.py`; `<outside-root>/test_rootfree_profile.py`; `<outside-root>/test_config_key_effect.py`; `<outside-root>/implementation-notes.md`; `<outside-root>/S3-concept-scores.md`; `<outside-root>/README.md`
- last assistant text: Seven more 'tests/concepts' expectations still assume a root concept. Inspecting them.
