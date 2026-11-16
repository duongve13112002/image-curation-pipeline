# T-VLMFITID: the VLM fit reads every kind of a shared answer, and all three collection sources of one data root

Worker: Sonnet 5.5 (set by the PM's dispatch). R-IDs: R-006, R-007, R-004, R-030, R-031 (decisions 259, 264, 266). Branch `tvlmfitid` from 6ecf8f4. Not trivial. Code starts after PM approval of this Step 0.

## Step 0 (written before any edit; research was read-only, no command that writes)

### Unknowns and failure modes
- (A) `merge_runs` (`src/curation/fit/pairs.py:642-667`) keys `seen` by `VlmRow.identity()` = `ask_key` (`pairs.py:489-495`); a second row of the same ask_key but another kind is counted as `duplicate_of_an_earlier_run` and dropped, so the kind counts depend on the run order (live: candidate present 22|27 instead of 46|60). Failure modes of the fix: a key that is too wide (adds `population` or `source_id`: the scenario copies of one gold image would count twice again, which the existing test `test_a_gold_image_copied_into_two_scenarios_counts_once` forbids); a conflict check that is lost when the key widens (a label or split disagreement across kinds would pass silently).
- (B) see the verdict below. Failure mode: promising a "0 request" rerun that is not free.

### Verdict on B (source citations): the no-code route is NOT proven, and I think it does not hold
1. **S7 accepts several sources and carries no source in the chunk id.** `run_adjudication` builds ONE queue from `inputs.routing()` (`vlm/stage.py:775-779`), which is `curation.router.read_routing(store)` (`router/run.py:297-314`): the one global S6 index of the data root, every routing row carrying its own `source_id`. The chunk is `shard_id_for("vlm", str(index))` (`vlm/stage.py:794`): index only, no source, no run. The kind of a row is not a function of the source: `build_queue` (`stage.py:342-354`) gives `own` for an uncertain cluster with its own concept, `keyword` for partial, and `candidate` for every entry of `r["candidates"]`; the kind comes from the routing row (a candidate may be another source's concept, R-005).
2. **The queue of a joint run is not the union of the three single-source queues.** S4 is corpus-global: one `dedup_center` shard `"corpus"` (`dedup/run.py:161`, `:174-196`) with the corpus mean over every node of every listed source and clusters over all of them; S5 and S6 follow it (S6 index single shard `INDEX_SHARD`, `router/run.py:290-302`). A `content_id` that sits in two scenarios (the 98 cross-kind questions are exactly this) becomes one node and one cluster with one representative, the other copy's folder turning into a candidate. So a joint S4-S6 changes clusters, representatives, `call_id`s and possibly asks questions the store does not hold. "0 requests" is therefore not provable from source; it can only be MEASURED (rebuild the queue with `build_queue` + `ask_key_of` against the answer store, as the phase-1 `count_s7.py` did), which needs a rewrite of the data root's S4-S6 states or a 0.43 GB scratch copy (S41 gate 0.6 GB). The joint run is also not the experiment decisions 259/266 costed (396 new paid requests per-source, 434 or 630 otherwise).
3. **S8 reads the same ids.** `decision/inputs.py:215-222` (`_chunk_states`) and `:235` (global digest) read `vlm/0..N`, joined by `call_id` in `decision/bind.py:47-56, 75-81`. A change of the chunk id must change S8 with it.
4. **The fit's input model is one run per data root:** `cal_inputs.py:123-155` (`_vlm_calls`, `vlm/0..N`, refuses mixed stage hashes and a repeated call id) and `cal_settings.py:226-252` (`_vlm_runs`: distinct ids AND distinct data roots, "the same chunks would be read twice"). Separate data roots would split the answer store and ledger (paid twice, S41 forbids the copy).

**Smallest change proposed for B (needs your approval; I will not code it before):** a chunk-set label in the S7 shard id.
- New profile value `vlm.stage.chunk_set` (non-empty string, plain name like `fit.vlm_artifact`; example `main`). S7 writes `shard_id_for("vlm", chunk_set, str(index))`; S8 (`decision/inputs.py:215-222`, same profile block `vlm`, `decision/settings.py:104`) reads the same set; the fit entry gains `chunk_set` (null = the profile's own value) and `_vlm_runs` requires distinct (data_root, chunk_set) pairs instead of distinct roots; `_vlm_calls` reads that set. Phase 2 then runs source a, b, c one after another in `data/t022b-cal` with `chunk_set` a, b, c (S4-S6 states stay global and are replaced by each route, which the fit does not read), and `fit.vlm_runs` lists the three sets with one data root.
- **Resume and digest consequences:** the stage hash does NOT change (the label decides where a view sits, not what it holds, like `chunk_requests`' neighbours not in it: I keep it out of `stage_hash`, `stage.py:410-430`); the chunk digest (`digest_parts(routing_digest, index, call|ask|folder)`, `stage.py:804-811`) does not change. The existing `vlm/N` chunks of `data/t022b-cal` (94 live) are not read under the new id: one free S7 rerun rebuilds them from the answer store with 0 requests (the phase-1 step-1 behaviour, ledger unchanged), and the old `vlm/N` files stay as orphan objects (no deletion by me). `CODE_VERSION` stays `vlm_stage.v5` (no table layout change). Digest-pin suites that spell `vlm/0` change their expected shard id.
- Narrow alternatives dropped: (a) a joint 3-source route (not free, differs from the costed experiment, point 2); (b) digest-of-routing in the shard id (no config, but `attempt_id` changes at every S6 rerun, so the fit entry would need a hash the user cannot know in advance); (c) reading `vlm_calls` from the answer store (an answer holds no source, content, concept or path, so it cannot be labelled).
- **If you prefer to stop at A:** the fit then still cannot read three sources of one data root; phase 2 must collect each source in its own turn and fit after a data-root-level workaround you decide.

### Class sweep: every site that dedups or keys VLM rows or calls by `ask_key` or `call_id` alone, and every reader of `vlm/N`

| # | Site (file:line) | Key today | Must kind (A) / source-run (B) be in the key? | Action |
|---|---|---|---|---|
| 1 | `fit/pairs.py:489-495` `VlmRow.identity` | `ask_key` | A: yes, the calibration population is per kind (`vlm.stage.calibration_kinds`) | returns `(ask_key, kind)` |
| 2 | `fit/pairs.py:642-667` `merge_runs` | `seen[identity]` | A: yes; also keep a per-`ask_key` conflict check across kinds | two maps: `by_kind[(ask_key, kind)]`, `by_ask[ask_key]`; new per-run count `kept_as_another_kind` |
| 3 | `fit/pairs.py:535-603` `vlm_rows` | none (one row per answered call; `ask_key` only copied) | no | none |
| 4 | `fit/cal_inputs.py:149-154` `_vlm_calls` repeated `call_id` | `call_id` (it already holds cluster, kind, source, ordinal, keyword, prompt: `stage.py:200-211`) | A and B: no, kind and source are inside | none |
| 5 | `fit/cal_inputs.py:134-148` `_vlm_calls` chunk reader, mixed stage hash check | `vlm/N` of one data root | B: yes (chunk set) | read `vlm/<set>/N` (only if B approved) |
| 6 | `fit/cal_inputs.py:334-351` `fit.vlm_runs` loop | (id, data root) | B: yes | pass the entry's chunk set (B) |
| 7 | `fit/cal_settings.py:226-252` `_vlm_runs` | distinct ids, distinct roots | B: pairs (root, chunk set) | B |
| 8 | `vlm/stage.py:779-794` chunk writer | `vlm/N` | B: yes | B |
| 9 | `vlm/stage.py:900-940` `_ask_in_waves` (`leaders.setdefault(keys[...])`, `by_key`) | `ask_key`: asks one request for equal questions | no: it only avoids a double ask; every `call_id` still gets its own row with its own kind (`stage.py:849-852`) | none (decision 3) |
| 10 | `vlm/stage_answers.py:144,152,162` answer store | `ask_key` | no, by decision 3 (no change to ask_key or store keys) | none |
| 11 | `decision/bind.py:47-56, 75-81` `_vlm_by_call` / `bind_routes` | `call_id` + `content_id` check | A: no (kind and source in `call_id`; row looked up per queue item). B: follows the chunks | none |
| 12 | `decision/inputs.py:215-222` `_chunk_states`, `:235` digest | `vlm/N` | B: yes, same set as S7 | B |
| 13 | `fit/vlm.py`, `fit/collect.py`, `vlm/stage_tables.py:55-95` | no dedup | no | none |
| scratch | the pre-count scripts under `.tmp/` | out of scope | n/a | none |

### Questions (at most 5, ranked)
1. **B design:** approve `vlm.stage.chunk_set` as above (my recommendation; rows 5-8 and 12), or choose another route? Proposed answer: approve. I stop here until you reply.
2. (A) per-run key name `kept_as_another_kind` (a row kept because its ask_key was seen in another kind in an earlier run); a same-kind repeat still counts `duplicate_of_an_earlier_run`. Proposed: as named.
3. (A) the conflict check compares label, split and raw per `ask_key` against the FIRST row of that ask_key, whatever its kind; `population` is not compared (own_wrong_folder vs construction may differ and the labels agree). Proposed: as stated.

### Plan
1. A: `identity()` and `merge_runs` in `fit/pairs.py`; docstrings. 2. Tests in `tests/fit/test_fit_cal_fits.py` (or a new `tests/fit/test_fit_vlm_kind_identity.py`): own in run 1 + candidate in run 2 (both kept, one per kind, `kept_as_another_kind` = 1); the same kind twice (one kept); label and split conflict across kinds (refused, split leak too); the existing merge tests re-pinned; a run-order test (a,b,c and c,b,a give the same per-kind counts); 3-10 mutants on the changed lines on scratch copies. 3. B (after approval): chunk set in S7, S8, fit; tests in `tests/vlm/`, `tests/decision/`, `tests/fit/test_fit_vlm_runs.py`; multi-source free rerun check on a tiny fixture if a fixture path exists, else `not_run`. 4. Class sets, ruff, mypy. 5. Pre-mortem and the handoff report.
Finish line: the A tests green and killing the mutants; the class-sweep table filled with actions done; B decided and built or declared; audit rows.

### Configuration impact
- **A:** None new. `merge_runs` uses no user value; kind names `own/candidate/keyword` are protocol-bound (`vlm.stage.calibration_kinds` keeps naming the groups; the merge key uses the request kind, not the group, so two kinds named into one group are still counted per kind; the fit's pooling by group is a later step). `ground_truth.min_items_per_class` is the user's value, unchanged.
- **B (if approved):** new `vlm.stage.chunk_set` (schema: non-empty plain name, no path separators; profile source: `configs/curation.example.yaml` and the dev example; S7 settings `vlm/stage_settings.py`, S8 `decision/settings.py`), `fit.vlm_runs[].chunk_set` (null = profile's value; `fit/cal_settings.py`); override test (a non-default set writes and is read under `vlm/<set>/N`), refusal tests (missing, empty, path-like, duplicate (root, set) pair), an S8 test that a set without chunks is not read from another set. Not in `stage_hash`.

---

## Build (after the PM's approval of Step 0 with the changes: `null` keeps `vlm/N`, key required, shard-id-safe bounded name, `kept_as_another_kind`, population compared within a kind only)

### Steps
1. **A** (`fit/pairs.py:489` `VlmRow.identity` = `(ask_key, kind)`; `:638` `merge_runs` two maps `seen[(ask_key, kind)]`, `by_ask[ask_key]`, `_same_answer` per ask_key across kinds, `kept_as_another_kind`; the population comment names why it is not compared across kinds). 2. **B settings**: `vlm/chunk_sets.py` (new: `chunk_set_problem`, `chunk_shard_id`), `profile/enums.py` `CHUNK_SET_PATTERN`/`CHUNK_SET_MAX_LEN`, `profile/model.py` (`vlm.stage.chunk_set`, `fit.vlm_runs[].chunk_set`), `profile/reads.py` (S8 reads the key), `vlm/stage_settings.py` `chunk_set_of`, `decision/settings.py` `_chunk_set`. 3. **B readers/writer**: `vlm/stage.py:794`, `decision/inputs.py:224` (+ `StorageDecisionInputs(chunk_set=...)` required keyword, `cli/compose.py` twice), `fit/cal_inputs.py:123-137,338-348`, `fit/cal_settings.py:226-270` (`VlmRunEntry`). 4. configs, schemas regenerated (`python -m curation.profile.export --dir contracts/schemas --write`, then `--check`: no output, exit 0). 5. tests, mutants, docs (`docs/implementation-notes.md` entry, `docs/execution.md` Shards bullet, `docs/stages/S7-vlm.md` x2, `docs/stages/S8-policy.md`).

### Research evidence (verified in the installed source, this tree)
| Claim | Class | Source |
|---|---|---|
| `shard_id_for` hashes its length-prefixed parts to 32 hex, so `("vlm", name, i)` can never equal `("vlm", i)` | source-verified | `storage/keys.py:137-145`; tested by `test_a_set_never_gives_the_id_of_another_set_or_of_the_unnamed_layout` |
| the unnamed layout id is unchanged | source-verified + test | `test_the_unnamed_layout_is_the_one_every_existing_data_root_has` (pinned against the literal old call) |
| the S7 stage hash and the chunk digest do not hold the set | source-verified + test | `vlm/stage.py:410-430` (stage_hash body unchanged), `:804-811` (digest unchanged); `test_the_stage_hash_and_the_chunk_rows_do_not_depend_on_the_set`, `test_the_runs_of_two_sets_share_the_answer_store...` |
| `profile/reads.py` lists the readers per key (S8 added) | source-verified | `profile/reads.py:249-250`; `tests/profile/test_config_key_effect.py` |

### Class sweep, after the build (13 sites of Step 0)
| # | Site | Result |
|---|---|---|
| 1 | `fit/pairs.py:489-501` `VlmRow.identity` | **done**: `(ask_key, kind)` |
| 2 | `fit/pairs.py:638-690` `merge_runs` | **done**: per-kind seen, per-ask_key conflict check, `kept_as_another_kind` |
| 3 | `fit/pairs.py` `vlm_rows` | unchanged (no dedup) |
| 4 | `fit/cal_inputs.py:149-154` repeated `call_id` | unchanged (call_id holds cluster, kind, source, ordinal, keyword, prompt); tested per set (`test_one_sets_stage_hash_and_call_id_checks_ignore_the_other_sets`) |
| 5 | `fit/cal_inputs.py:123-148` `_vlm_calls` | **done**: reads chunk `i` of the given set (`chunk_shard_id`) |
| 6 | `fit/cal_inputs.py:338-348` `fit.vlm_runs` loop | **done**: passes `entry_set`; `test_the_loader_reads_each_listed_chunk_set_and_pools_one_answer_once_per_kind` (mutant m9 killed) |
| 7 | `fit/cal_settings.py:226-270` `_vlm_runs` | **done**: `chunk_set` required per entry, distinct (data_root, chunk_set) pairs |
| 8 | `vlm/stage.py:794` chunk writer | **done**: `chunk_shard_id(settings.chunk_set, index)` |
| 9 | `vlm/stage.py:900-940` `_ask_in_waves` | unchanged (one request per equal ask_key; one row per call_id keeps its kind) |
| 10 | `vlm/stage_answers.py` answer store | unchanged by decision 3 |
| 11 | `decision/bind.py:47-56,75-81` | unchanged (call_id holds kind and source) |
| 12 | `decision/inputs.py:215-224` `_chunk_states`, `:235` digest | **done**: reads the configured set only; the digest takes that set's chunk attempt ids |
| 13 | `fit/vlm.py`, `fit/collect.py`, `vlm/stage_tables.py` | unchanged |
New sites found during the build: `cli/compose.py` (two `StorageDecisionInputs(...)` calls, now pass `ds.chunk_set`); `profile/reads.py`; `configs/curation.example.yaml` (the only profile in `configs/` with a `vlm.stage` block; the dev examples inherit it); `contracts/schemas/profile.v0.schema.json`. No other reader of `vlm/N` exists in `src/` (grep of `shard_id_for("vlm"`).

### Configuration audit (row by row; literal class: configurable, protocol-bound, artifact-bound, safety-bound, test-only, defect)
| Setting | Value / default | Path | Validation | Example profile | Override test | Refusal test | Literal class |
|---|---|---|---|---|---|---|---|
| `vlm.stage.chunk_set` | `null` or a name; no default (required) | `profile/model.py:930`, `vlm/stage_settings.py:133`, `decision/settings.py:289`, `profile/reads.py:250` | schema pattern + `chunk_set_problem` in both settings readers; a sentinel is refused | `configs/curation.example.yaml` (`chunk_set: null`) | `tests/vlm/test_s7s_settings.py::test_s7s_a_non_default_value_reaches_the_settings` (3 names), `tests/decision/test_s8_settings.py::test_a_non_default_value_is_taken`, `tests/profile/test_validation.py` (named set, 64 chars), `tests/vlm/test_s7s_chunk_sets.py` (written and read under the name), `tests/decision/test_s8_s5_store.py::test_s8_reads_the_chunks_of_the_configured_set_only` | missing key (S7, S8, schema), sentinel, `12345`, `a/b`, `a\b`, `..`, `-lead`, `has space`, empty, 65 chars, number, bool | configurable |
| `fit.vlm_runs[].chunk_set` | `null` or a name; required in each entry | `profile/model.py:1085`, `fit/cal_settings.py:226-270` | same pattern; entries must be distinct (data_root, chunk_set) pairs | `configs/curation.example.yaml` (`chunk_set: null`) | `test_a_non_default_vlm_kind_run_and_artifact_setting_is_taken` (three entries, one root two sets), the property test, `test_the_loader_reads_each_listed_chunk_set...` | entry without the key, bad names (digits, separator, empty, 65, number), same pair twice, same unnamed pair twice (`test_a_bad_calibration_setting_is_refused_with_its_key`, `tests/profile/test_validation.py`) | configurable |
| `CHUNK_SET_MAX_LEN` 64, `CHUNK_SET_PATTERN` | 64; letters, digits, `_`, `-`, first a letter or digit, not only digits | `profile/enums.py:12-14` | one copy for the schema and the hand-built settings | n/a | boundary names 64/65 in S7, S8, fit and profile tests | same | protocol-bound (a short shard-id-safe token) |
| `"vlm"` first part of the shard id | `VLM_CHUNK_STAGE_PART` | `vlm/chunk_sets.py` | n/a | n/a | pinned against the old literal call | n/a | artifact-bound (existing data roots) |
| `(ask_key, kind)`, `kept_as_another_kind` | none (no setting) | `fit/pairs.py` | n/a | n/a | `tests/fit/test_fit_vlm_kind_identity.py` | conflict across kinds refused | protocol-bound (kind names `own/candidate/keyword`) |
No hidden default: a profile without `vlm.stage.chunk_set` or an entry without `chunk_set` is refused. No device, endpoint, timeout, budget or model setting changed.

### Tests (new or changed) and results
- New: `tests/fit/test_fit_vlm_kind_identity.py` (8: own+candidate kept, order independence over all 6 orders of 3 runs, same kind twice, a repeat plus a second kind, split/label/raw conflict across kinds x3, conflict after a second kind was kept, population not compared across kinds, different ask_keys); `tests/vlm/test_s7s_chunk_sets.py` (unnamed layout pinned to the old literal, no id collision, name accept/refuse lists, a named set writes only its ids, two sets share the store and keep their chunks (0 requests), stage hash equal across sets, an interrupted run resumes in its own set only); `tests/decision/test_s8_s5_store.py::test_s8_reads_the_chunks_of_the_configured_set_only`; `tests/fit/test_fit_vlm_runs.py` (3: sets read apart, a set without chunks refused, per-set checks); `tests/fit/test_fit_keyword_labels.py::test_the_loader_reads_each_listed_chunk_set_and_pools_one_answer_once_per_kind` (the real `load_cal_inputs` VLM branch, both entry orders; stored calls are TEST DOUBLES); profile cases in `tests/profile/test_validation.py`.
- Changed to the new shapes: `tests/fit/cal_helpers.py`, `test_fit_round1.py`, `test_fit_cal_fits.py` (stats keys, entries, property test now over (root, set) pairs), `tests/decision/s8_helpers.py`, `test_s8_settings.py`, `tests/vlm/s7s_helpers.py` (`calls(store, chunk_set)`), `test_s7s_settings.py`.
- Mutation sweep (14 mutants, scratch copy of `src` 4 MB, deleted afterwards; script `.tmp/tvlmfitid/mut.py`, result lines `.tmp/tvlmfitid/mutants_report.txt`, through `test_slot.py`): **14 of 14 killed** — m1 identity ignores kind; m2 cross-kind conflict check dropped; m3 `kept_as_another_kind` not counted; m4 split dropped from the conflict check; m5 `chunk_shard_id` ignores the set; m6 id parts swapped; m7 S7 writer ignores `settings.chunk_set`; m8 S8 reader ignores the set; m9 `load_cal_inputs` does not pass the entry's set (no existing test reached that call, found by reading the mutant list before the run, so `test_the_loader_reads_each_listed_chunk_set...` was written first; no mutant survived); m10 `_vlm_runs` distinct by data root only; m11 digits-only refusal removed; m12 S8 reads a missing key as null; m13 S7 reads a missing key as null; m14 `_vlm_calls` ignores the set.
### Pre-mortem of the new code (how it fails)
1. **A profile written before this change** (a user overlay or an older scratch profile under `.tmp/`) has no `vlm.stage.chunk_set` or a `vlm_runs` entry with two keys: it is refused at load with the key named (the PM's "required, no hidden default"); the fix is one line per file. Not silent.
2. **S8 and the S7 profile view hashes move once** for a profile that adds the key (`profile/reads.py` lists S8 as a reader): S8 decisions recompute once. The S7 chunk stage hash, the chunk digest and every answer-store key are unchanged (tests). I did not run a live S8 on an existing data root (`not_run`).
3. **A set typo at S8** (`chunk_set: sc-a` in S8's profile while S7 wrote `sc-b`) reads no chunks: S8 then sees every request as unadjudicated, the same as a run that never happened. It does not mix sets and is not silent in the digest (no chunk attempt ids). A guard that refuses an S8 with chunk 0 missing was NOT added (it would change today's S8 behaviour on a budget stop at chunk 0); the PM may want it.
4. **Order dependence of `by_ask`:** the first row of an ask_key is the reference for the conflict check; a later conflicting row raises whichever order the runs come in (a three-run permutation test covers the counts, the conflict test covers the refusal after a second kind).
5. **`kept_as_another_kind` for a third kind of one ask_key** (not a real case: keyword prompts differ from the scorer's, so an ask_key is own or candidate): it would count once per additional kind, consistent with the rule.
6. **Population mixing inside a kind** (e.g. the same ask_key as `own_wrong_folder` in run 1 and `gold` in run 2, both `own`): the within-kind duplicate keeps the first, label and split must still agree, the population is not compared. This is the existing duplicate path (the PM's answer 3), and a label difference would be refused.
7. **The digits-only refusal** rejects a set named `2026`: a name such as `s2026` works. Chosen so a set never reads as a chunk index; it is conservative, not a collision rule.
8. **Windows path length** (MAX_PATH 259): shard ids stay 32 hex whatever the name, so a long set name adds no path length (tested by the 64-character names).
9. **Old `vlm/N` chunks under a named set**: not read. A profile switching `null` to a name finds no chunk until S7 reruns (free from the answer store); the old files stay (no deletion by this task).

### Final verification (commands, from the worktree, `PYTHONPATH=<worktree>/src`, base temps under `.tmp/tf/`)
All through `python -B tools/agent-workflow/test_slot.py -- <venv python> -B -m pytest ... -q -n 2 -p no:cacheprovider --basetemp .tmp/tf/<n>` (short base-temp names):
- `tests/fit tests/vlm tests/decision tests/cli tests/stages tests/router` (final run on the final bytes): `2639 passed, 2 skipped in 358.68s`. (The first run, started before my last edits, gave `1 failed, 2637 passed`: the failing test monkeypatched `_vlm_calls` with a two-argument lambda; fixed in the test, then 40 passed in `test_fit_keyword_labels.py` + `test_fit_vlm_runs.py`.)
- `tests/profile` (includes `test_config_key_effect`, the digest-pin suites, the schema drift test): `2078 passed, 2 skipped in 770.80s` — digest pins green with no edit. That run was collected before I added the 11 chunk-set cases to `tests/profile/test_validation.py`; those ran apart: `11 passed` (`-k "chunk_set or vlm_runs"`).
- `tests/export tests/gpu_pass tests/ground_truth` (the other directories that read `configs/`): `1334 passed, 15 skipped in 134.41s`.
- `ruff check src tests`: `All checks passed!`; `ruff format --check src tests`: `617 files already formatted`; bare `python -m mypy`: `Success: no issues found in 539 source files`; `python -m curation.profile.export --dir contracts/schemas --write` then `--check`: exit 0, no output; `tools/agent-workflow/eol_check.py`: `eol_check: clean`.
- Mutation sweep: `.tmp/tvlmfitid/mut.py`, 14 of 14 killed (above). Scratch `.tmp/tf/` (the base temps of the runs; 8 test-made directory links removed as links, none left) deleted.
- `not_run`: `test_evidence_hash_scopes` and `test_json_depth` (absent in this tree, as in the T-VLMKINDS reconcile); `tests/review`, `tests/flags`, `tests/dedup`, `tests/concepts`, `tests/apply`, `tests/storage`, `tests/embedding_eval` (no changed module imported, none reads `configs/`; no full suite in a worktree, AGENTS.md section 13); the Hypothesis `explore` profile; a real three-source S7 rerun and a live S8 on `data/t022b-cal` (no store of that size here; the PM's run phase); any GPU, provider call or paid request (none made).

### Noticed, not done
(1) `tests/review` needs a short base-temp name on Windows (known; not run: the changed modules are not imported there). (2) A guard making S8 refuse a configured set that has no chunk 0 (pre-mortem 3) is a PM decision. (3) `docs/implementation-notes.md` T-VLMKINDS bullets (lines 654-655) still say "same ask_key counts once"; the new section says it replaces that sentence (an old section is not edited). (4) The profile overlays under `configs/overlays/` have no `vlm.stage` block, so none needed the key. (5) A real three-source S7 rerun on `data/t022b-cal` stays the PM's live check.

### Handoff labels
- **Current status:** A and B built in the worktree `tvlmfitid`, uncommitted; the done check is below; the PM commits.
- **What was already done:** the `(ask_key, kind)` merge with `kept_as_another_kind`; `vlm.stage.chunk_set` (S7 writer, S8 reader, fit reader, profile schema, example, regenerated schema); `fit.vlm_runs[].chunk_set`; 14 mutants killed; docs (`implementation-notes`, `execution`, S7 and S8 stage docs).
- **What the next agent must do:** review (fresh agent; high-risk lifecycle path: two reviewers if the PM follows section 13), then the PM's free S7 rerun per source with `chunk_set` = the scenario id on `data/t022b-cal`, then the per-kind fit with `fit.vlm_runs` listing the three sets; decide the S8 missing-chunk guard (pre-mortem 3).
- **What must not be repeated:** do not count rows by ask_key alone across kinds; do not read the fit's chunks from `vlm/N` when the run used a set; do not give `tests/review` a long base-temp name; do not run the unnamed and a named set as the same run; do not delete the orphan `vlm/N` files of `data/t022b-cal` without the PM.

---

## Review (Opus)

Reviewer: Claude Opus 5.5 (fresh agent, did not write the change). Scope: `git diff 6ecf8f4 HEAD` (commit `34d4a5f`). Read-only on tracked files except this section.

### Step 0 (read-only role, then continued)
- Unknowns: whether any reader of `vlm_calls` besides S7/S8/fit enumerates shards (would mix sets); whether `stage_hash` hashes the whole settings object (would move the null path); whether the PM's approval note "population compared within a kind only" is implemented; whether the other-data-root branch of `load_cal_inputs` is tested with a named set.
- Plan: (1) pre-mortem; (2) read the source diff and every `vlm_calls` reader; (3) run the changed tests once; (4) 2 revert spot-checks + at most 3 own mutants through a one-module overlay (`.tmp/rv/plug/mutplug.py`, a meta-path finder serving ONE scratch file; src never edited); (5) findings. Finish line: items 1-7 of the brief answered with evidence.

### Pre-mortem (how this change could silently lose answers, read another set's chunks, or double-count a fit row)
1. A reader still builds `shard_id_for("vlm", i)` by hand (reads the null layout under a named profile). Checked: grep of `src/` finds only `chunk_shard_id` call sites (S7 `vlm/stage.py:794`, S8 `decision/inputs.py:224`, fit `fit/cal_inputs.py:137`); no shard listing API exists (`storage/`), so nothing enumerates all sets. Held.
2. `stage_hash` serialises the whole `StageSettings` (the new field would move the null-path hash and force a chunk rebuild). Checked: `vlm/stage.py:410-436` names its fields; `chunk_set` is absent. Held.
3. A fit pools one set twice: blocked by distinct `(data_root, chunk_set)` strings, and even an alias of one root (`null` vs the explicit path, string-distinct; pre-existing) only yields `(ask_key, kind)` duplicates that `merge_runs` drops. Held.
4. A conflict check lost when the key widened: `_same_answer` runs for every row of an ask_key against its first row, same kind or not (`fit/pairs.py:667-671`); x1 below confirms a test pins the same-kind branch. Held.
5. S8 reads an empty set after a profile edit and treats every request as unadjudicated: real, R-001-safe, see F2.
6. Order dependence: per-kind counts are order-free (tested over 6 orders); the population of a within-kind repeat is first-wins: see F1.

### Checks 1-7
1. **Null path**: `chunk_shard_id(None, i)` = `shard_id_for("vlm", str(i))` (`vlm/chunk_sets.py:40-44`, pinned by `test_the_unnamed_layout_is_the_one_every_existing_data_root_has`); stage hash and chunk digest (`vlm/stage.py:804-811`) unchanged; answer-store keys untouched; S8 and fit read the same ids for `null`. Old data roots read unchanged. PASS.
2. **Name rule**: `shard_id_for` length-prefixes parts (`storage/keys.py:137-145`), so 3-part ids never equal 2-part ids and two names never collide short of a SHA-256 truncation collision. Python validation uses `re.fullmatch` (`profile/spec.py:180`, `chunk_sets.py:33`). Classification protocol-bound is right (bounded token, not a deployment choice). PASS (see F4 for the exported JSON schema).
3. **Isolation**: S7 resume uses `resume_check(STAGE, shard, ...)` with the set's shard id, so it resumes only in its own set; S8 and the fit read only the configured set; `_vlm_calls` stale-hash and duplicate-call-id checks run per set (`test_one_sets_stage_hash_and_call_id_checks_ignore_the_other_sets`). PASS.
4. **Identity (A)**: `(ask_key, kind)`; repeats within a kind count once; label/split/raw conflicts refused across and within kinds; no split leak (split is compared for every row of an ask_key). Population is NOT compared within a kind: F1.
5. **Refusals**: absent `vlm.stage.chunk_set` refused in S7 (`_get` raises, `vlm/settings.py:164-171`), S8 (`decision/settings.py:289-299`) and the schema (`required`); absent `fit.vlm_runs[].chunk_set` refused (`fit/cal_settings.py:249`, schema `required`). Example profile and exported schema agree with the model. S8 profile-view hash moves once (even for `null`, because `profile/reads.py:250` lists S8 as a reader): ACCEPTABLE, S8 is a pure function of stored scores (R-002), recompute is free and sends no request, and the move is the honest signal that S8 now depends on the key.
6. **S8 typo guard**: F2 (P3).
7. **Old-code failure**: r1 (revert `identity()` to `ask_key`) -> `test_one_answer_asked_as_own...counts_once_per_kind` FAILED; r2 (revert `decision/inputs.py:224` to `shard_id_for("vlm", str(n))`) -> `tests/decision/test_s8_s5_store.py` 1 failed, 3 passed. The implementer's `.tmp/tvlmfitid/mutants_report.txt` lists m1-m14 all killed, matching the claim.

### Reviewer mutants (3, one-module overlay, src untouched)
| id | mutation | tests | result |
|---|---|---|---|
| x1 | `fit/pairs.py`: conflict check only when the first row's kind differs (same-kind repeat unchecked) | kind_identity, cal_fits, keyword_labels | killed (1 failed, 7 passed) |
| x2 | `decision/inputs.py`: S8 silently falls back to the null layout when the named set has no chunk 0 | test_s8_s5_store | killed (1 failed, 3 passed) |
| x3 | `fit/cal_inputs.py:348`: the other-data-root branch drops the entry's set (`_vlm_calls(other, entry_id, None)`) | test_fit_vlm_runs, keyword_labels, cal_fits | **survived** (112 passed): F3 |

### Findings index (none blocks)
- **F1 P3** `src/curation/fit/pairs.py:673-675` (and comment `:664-666`). The PM's approval note (Build header: "population compared within a kind only") and brief item 4 are not implemented: a within-kind repeat is dropped without comparing `population`. Reproduction (probe `.tmp/rv/probes/test_probe_pop.py`, deleted): `row("own","ak:1",population=own_wrong_folder)` in r1 and `row("own","ak:1",population=construction)` in r2 -> merge keeps `own_wrong_folder` for order r1,r2 and `construction` for r2,r1, no error. Expected: compared (refused, or at least counted). Impact: `population` is read only by the report counts (`fit/vlm.py:218`), not by the fitted values, and it needs two scenarios with different gold items for one content; hence P3. Minimal fix: in the `r.identity() in seen` branch, `if seen[r.identity()][1].population != r.population: raise FitInputError(...)` (or a `population_disagrees_within_kind` count if the PM prefers counting), plus one test; correct the "same value by construction" comment.
- **F2 P3** `src/curation/decision/inputs.py:219-227`. An S8 whose `vlm.stage.chunk_set` differs from the set S7 wrote reads no chunks; every request is unadjudicated, VLM evidence lost without a refusal. P3 because S7 and S8 read the same key of one profile (a mismatch needs a profile edit between them, e.g. switching `null` to a name and running `decide` before S7 reruns), the direction is R-001-safe (doubt goes to review, nothing auto-rejected), and old behaviour is unchanged. Shard ids are hashes and the store has no listing, so S8 cannot discover another named set; proposed guard: (a) cheap: refuse a named set with no chunk 0 while the null layout's chunk 0 exists and the rebuilt queue is non-empty (names the cause: "rerun S7 under the set; it is free from the answer store"); (b) complete: S7 commits a per-set marker state (`shard_id_for("vlm", name, "set")`, a non-digit third part so it cannot equal a chunk id) at run start, BEFORE chunk 0, and S8 refuses a named set with a non-empty queue and no marker. A budget stop at chunk 0 leaves the marker, so it keeps working as today; the null layout stays exempt (old data roots).
- **F3 P3 (test gap)** `src/curation/fit/cal_inputs.py:348`. No test reaches the other-data-root branch of `load_cal_inputs` with a named set (only settings-level tests use a non-null `data_root`; implementer's m9 mutated only the profile-root branch at `:340`). Code is correct today. Fix: one loader test with an entry `{data_root: <second root>, chunk_set: "s1"}` whose chunks sit only under `s1` (kills x3).
- **F4 P3 (pre-existing convention)** `contracts/schemas/profile.v0.schema.json` chunk_set `pattern`: the exporter (`profile/spec.py:203-204`) writes Python fullmatch patterns unanchored, and JSON Schema `pattern` is a search, so an external validator would accept `a/b` or `../x`. The repository's own loader is correct (fullmatch), and the shard id hashes the name, so no path hazard. Same for the existing `sha256` pattern. Fix (separate task): anchor in the exporter (`^(?:...)$`).

Noticed, not done: (1) a same-set rerun after an S6 change with fewer chunks leaves trailing chunks with the same stage hash that `_vlm_calls` reads (pre-existing since T-VLMKINDS; S8 is safe because it binds by call id); (2) `fit.vlm_runs` distinctness compares root strings, so `null` and the explicit path of the same root pass (pre-existing; harmless because `merge_runs` dedups).

Commands (worktree, `PYTHONPATH=<worktree>/src`, all through `tools/agent-workflow/test_slot.py`, basetemp `.tmp/rv/bt/<n>`): changed test files `tests/fit/{test_fit_vlm_kind_identity,test_fit_vlm_runs,test_fit_keyword_labels,test_fit_cal_fits,test_fit_round1}.py tests/vlm/{test_s7s_chunk_sets,test_s7s_settings}.py tests/decision/{test_s8_s5_store,test_s8_settings}.py -n 2`: `377 passed in 22.04s`; `tests/profile/test_validation.py -k "chunk_set or vlm_runs"`: `11 passed, 518 deselected`; r1, r2, x1-x3 as above. `not_run`: the full suite (section 13), the Hypothesis `explore` profile, a live S7/S8 on `data/t022b-cal`, ruff/mypy (implementer's quoted output not re-run on the same bytes). Scratch `.tmp/rv` (45 MB, base temps and probes) deleted after the run; no links found in it.

**Verdict: PASS** (no P0-P2; F1-F4 are P3).

---

## Brief header (template, kept below)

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

A file-changing task then replies with Step 0 and stops until the plan is approved (who reads it: [PM_POLICY](../../.agents/policy/PM_POLICY.md) section 4). Reviewers, scouts, checkers and researchers put Step 0 at the top of their report and continue. Step 0 reuses `Research required before code` and the hazard map; it adds no separate research step.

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

## Handoff

- **Current status:**
- **What was already done:**
- **What the next agent must do:**
- **What must not be repeated:**
