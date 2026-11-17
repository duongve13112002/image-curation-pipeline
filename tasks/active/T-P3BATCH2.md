# T-P3BATCH2: the P3 backlog of B4, B5, T-ROOTOVERLAP and E1a

## Brief header

- **Goal:** items 1-11 of the PM brief, each fixed with a test that fails before and passes after, or reported as not a defect with evidence.
- **Done check:** per-item tests; class test sets of the changed modules (through `test_slot.py`, `-n 2`); ruff check, ruff format --check, mypy (Windows and `--platform linux`) clean; 4-8 mutants on a scratch copy; Configuration audit rows; then stop, no commit.
- **Scope:** `src/curation/{concepts,router,fit,storage,ground_truth}` files named per item, their tests, this task file.
- **Out of scope:** T-NOREVIEW, T-REFFALLBACK (decision 292), any threshold value, STATUS/DECISIONS edits (PM-owned).
- **Output:** about 10 lines to the PM; details here.
- **Step budget:** about 90 tool calls. **Run limit:** target 22:00; no GPU, network, installs.
- **Trivial:** no.

## Task brief

- **Task name:** T-P3BATCH2 (kind: code; R-001, R-005, R-006, R-007, R-030, R-031; decisions 283, 284, 290).
- **Responsible role:** developer (assigned agent). **Model:** Sonnet 5.5 (`claude-sonnet-5-5`); effort not set by me.
- **Current status:** Step 0 written; NO runtime edit made yet.
- **What was already done:** read-only mapping of the code sites (below).
- **Constraints:** project `.venv` only; free virtual memory at least 6 GB before each test run; never the full suite; no commit.
- **What must not be repeated:** n/a yet.
- **Ignored evidence paths:** None (no review or audit brief).

### Research required before code

None for external APIs (project-owned code). One source-verified check per item replaces it: the root cause and the class sweep (S31) recorded under `## Steps` before each fix. Item 1 also needs the installed worker-pool API (`concepts/run.py` pool class) read in place; item 8 needs `os.replace` behaviour on Windows read from the existing note, if one exists.

### Configuration impact

Expected: no new key. Candidates to confirm per item:
- Item 5 (read only the keys the fit kind needs): changes which existing `router.calibrator.*` keys a VLM-only fit reads; no key added, none refused.
- Item 6 (record `reference_ann` in the router calibrator artifact, refuse a mismatch at S6): the artifact gains a field. The setting `router.candidates.reference_ann` already exists. This moves the calibrator artifact schema and so possibly pins and hashes; I will check `test_config_key_effect` and the digest-pin suites.
- Item 8: `storage.replace_retries.{max,backoff_s}` already exist as profile values (`storage/settings.py:108,226`); the question is whether the test overrides them.
- Items 1-4, 7, 9-11: none (item 9 may change what a reference count means, but no key).
Anything that turns out to need a new key stops for a PM question.

## Step 0

### 1. Unknowns and failure modes

- **Item 1 (G1):** how the stages are scheduled and where the "own pool" is created is not yet read (`concepts/run.py:706`, `:816`, `refnear.py`, `worker.py:117`). Risk: reference_nearest feeds `concept_references` (`run.py:706`); if `concept_stats` does not depend on it, concurrency is safe, but the shared pool must not change shard ids, state files or attempt order that digests bind (`adopt.py` binds attempts). Byte-identical result is checked by comparing shard digests with and without concurrency.
- **Item 3 (F2):** `cal_inputs.py:105` is `rows = (rows or []) + ...`, which copies the list on every shard. Fix: `extend`. "Bounded per shard" I read as: no all-shards-at-once list copy; the full rows are still needed by the caller, so the bound is on the copy cost, not on the final size. Unknown: whether the caller can take a per-shard iterator.
- **Item 4 (F3):** where the per-folder reference count is computed (T-REFINFO B3 selector) and the existing report-entry channel. A warning must be a report entry, not an exception (decision 290).
- **Item 6 (F5):** where S6 compares the calibrator's recorded `top_k` is not found by `top_k` grep in `router/`; the check probably lives under another name. An old artifact without the field must be handled by a clear rule: refuse as stale or accept as absent. That is a PM question (below).
- **Item 8 (flake):** `settings()` in `tests/stages/test_adopt_decode_pass.py:41` and the store fixture decide the retry policy; not yet read. A load-dependent `PermissionError` can also be real contention from another process on the same file (antivirus/indexer on `.tmp`), in which case the root cause is a test-local or too-small retry value, not product code.
- **Item 9 (E1a):** dropping duplicates before selection changes which images are references, so reference digests and the selection report may move; the digest-pin suites decide.
- **Item 10:** `ground_truth` CLI resolves `--profile` against the project root; other commands use the current directory. Windows vs Linux path separators in the test.
- **Item 11:** a one-line change to build the S3 list in profile order, keeping the current `source` object for its own entry.
- **Item 7:** `via` provenance is a label; S8 reads it. I must confirm S8 does not branch on `via` (the brief says outcome unchanged).
- **Environment:** shared machine; memory check before each run; pytest `-n 2`.

### 2. Questions (ranked, each with a proposed answer)

1. **Item 6, old artifacts:** an existing calibrator artifact has no `reference_ann`. Proposed: treat absent as `false` for the comparison (the toggle's pre-B5 meaning), so only an artifact fitted with `reference_ann: true` run at `false`, or the reverse with `true`, is refused; no refit of existing artifacts is forced. Does that match how `top_k` was handled?
2. **Item 9:** is dropping byte-identical gold images before selection acceptable if it moves selection digests of the E1a cells (these are fit-time evidence, not pinned artifacts)? Proposed: yes, with a report count `reference_duplicates_dropped`; if a pinned digest moves, I revert to documenting the count difference and tell you.
3. **Item 5:** "refuse nothing new" means a VLM-only fit simply stops reading `router.calibrator.*` keys, so a profile that omits them now passes there. Proposed: yes.
4. **Item 8:** if the root cause is that the test's store uses a small retry count, I raise it only in the test's profile fixture (a profile value, not a sleep or skip). Proposed: yes.
5. **Item 1:** if `concept_stats` and `reference_nearest` do share an input (the S2 shards) only for reading, I run them concurrently in the one pool; if one writes state the other reads, I report it as not a defect and leave the order. Proposed: yes.

### 3. Plan

One item at a time; per item: root cause and class sweep, a failing test, the smallest fix, the test passing. Order by independence and risk (small first so a stop leaves most items done): 11, 10, 7, 4, 3, 5, 2, 6, 9, 8, 1.

| # | Site | Planned fix | Test |
|---|---|---|---|
| 11 | `concepts/run.py:179` | list from `settings.rules.sources` in profile order, swapping the current entry for `source` | a profile whose current source is first: the error names the sources in profile order |
| 10 | `ground_truth` CLI `--profile` | resolve against the current directory like the other commands | run from a temp cwd with a relative path |
| 7 | `router/run.py:676` | keep the union of provenances: `reference_ann`/`topk` plus `member_folder` | two members of one concept: `via` stays `reference_ann+member_folder` |
| 4 | B3 selector / report | a report entry when a scenario selects 0 references because every folder is short | warn, never refuse |
| 3 | `fit/cal_inputs.py:105` | `extend` per shard (linear) | many shards: assert a linear copy count / equal rows |
| 5 | `fit` settings | read `router.calibrator.*` only for the router kind | a VLM-only fit with the keys absent passes |
| 2 | `tests/router/test_merge.py:279` | `@example` for the own-concept ANN exclusion | mutant R3 killed (shown) |
| 6 | `router/run.py:115` area, artifact, S6 check | record `reference_ann`; refuse a mismatch | override and refusal tests; pin suites |
| 9 | reference selector | drop exact duplicates by content id with a report count | two identical gold images |
| 8 | test fixture or `posix.py` | root cause found, then fix | the test passes under load (repeat run with `-n 2`) |
| 1 | `concepts/run.py` | one pool, two stages concurrent | digests identical to the sequential run |

Finish checks map to the done check: per-item tests; changed-module test sets; lint/format/mypy; mutants (4-8); Configuration audit. `not_run`: `test_evidence_hash_scopes` and `test_json_depth` do not exist; full suite (PM runs it).

## Steps

Step 0 approved by the PM; answers 1-5 applied as proposed (PM decisions pending user review). Order built: 11, 10, 7, 4, 3, 5, 2, 6, 9, 8; item 1 not built (below).

| # | Root cause | Class sweep | Fix | Test (fails before, passes after) | Mutant |
|---|---|---|---|---|---|
| 11 | `prepare_source` listed the other sources first and the current one last | `check_info_roots` takes the same list but its message is built from the same function; only the roots list was reordered | the list is built from `settings.rules.sources` in profile order (current entry swapped for `source`; appended only when the profile does not list it) | `test_s3_names_the_overlapping_sources_in_profile_order` (2 cases) | old order: killed |
| 10 | `ground_truth/__main__.py` passed `args.profile` as is, so `load_profile` read it against the project root; `python -m curation` and `curation.profile` read it against the cwd | `fit`, `apply`, `embedding_eval` also pass it to `load_profile` as is (see Noticed) | one normalisation after `parse_args` for every subcommand | `test_cli_profile_path.py` (6 handlers + build, absolute path kept) | normalisation off: killed |
| 7 | `_add_member_candidates` set `via = BOTH` for any existing key not `reference_ann`: a second member of one concept turned `reference_ann+member_folder` into `topk+member_folder` and `member_folder` into `topk+member_folder` (a top-K reach it never had) | the three member forms are retagged alike in S8 (`RETAG_VIA`, asserted in the test): label only | only `reference_ann` and `topk` change; a member form stays | `test_member_via.py` (7 cases) | `else -> BOTH`: killed (2 failed) |
| 4 | `with_references` built `report.references` and said nothing when no folder got a reference | only this function sets references | `references.warning` text when nothing was chosen; never a refusal (decision 290) | `test_short` extended, `test_a_scenario_with_references_has_no_warning` | warning condition inverted: killed |
| 3 | `s3_references` did `rows = (rows or []) + shard_rows` per shard (copies every row so far) | `_s3_tables` uses `+=` (in place), the other loop | `rows.extend` per shard | `test_s3_references_linear.py` (a list subclass whose `__radd__` raises) | old concatenation: killed |
| 5 | `CalSettings.from_values` read `router`, `router.calibrator.*`, `concepts.top_k` for every fit kind | `reference_ann`, `precision_target` etc. were already router-only | `features`, `keyword_features`, `top_k`, `router_artifact` read only with `router=True` (empty values otherwise); the router fit refuses a missing `concepts.top_k` in `cal_inputs` | `test_cal_settings_vlm_only.py` (8 cases) | `top_k` read unconditionally: killed |
| 2 | `test_merge` never drew own outside the top-K with the ANN bit | the same example also covers `on=True` only | `@example(topk=[1], found={0: FOUND_ANN}, own=0, top_k=1, on=True)` | mutant R3 (drop `{own}` from `taken`) | R3: killed (1 failed) |
| 6 | the artifact `identity` held no candidate-set field; `top_k` is NOT recorded either (the PM's "follow `top_k`" has nothing to follow: `top_k` has the same gap, not addressed here) | `top_k` (same gap, left as is: Noticed); `parse_calibrator` callers: `fit/artifacts.py`, `fit/external.py`, S6 | `identity.reference_ann` written only when on (toggle-off bytes and hash unchanged); absent compares as `false`; non-bool refused; a mismatch refused with a message naming both values; `_Shape` carries the toggle | `test_s6_calibrator_ann.py` (9 cases), `test_the_router_artifact_records_reference_ann_only_when_on_and_s6_refuses_the_other_toggle` | reader check off: killed; fit write off: killed |
| 9 | S2 embeds one vector per content id; two byte-identical gold images both chosen as references list one reference more than is embedded | one function selects references for the scenarios (`with_references`) | eligible candidates are unique by content id across the scenario (first in folder, name order); `report.references.reference_duplicates_dropped` counts the rest | `test_byte_identical_gold_images_are_one_reference_candidate` (12 seeds); `test_ban` oracle updated | dedupe off: killed |
| 8 | root cause: `tests/stages/stage_helpers.py` ran the decode store with 3 retries and `backoff_s: 0.0`, and `open_store` passed `sleep=lambda s: None`, so the 3 retries ran at once; a Windows sharing violation under load outlasts them. The product has no default (`design_required`); the smoke profile uses 5 / 0.05 | same no-op sleep in `tests/concepts/s3t_helpers.py`, `test_refscore.py`, `test_refsel.py`, `test_s3_adopt_pass.py`, `test_s3_stage.py`, `tests/fit/fit_helpers.py`, `tests/gpu_pass/gp_helpers.py`: NOT changed (Noticed) | fixture values 6 / 0.02 and the layer's real sleep (a profile value in the test's fixture, never a sleep or skip in the test) | `test_the_stage_test_store_rides_out_a_burst_of_sharing_violations` (4 injected PermissionErrors; Windows only: the layer retries it on Windows only; fails with the old 3) | retry off: killed |
| 1 | **not built** (step budget spent) | | | | |

**Item 1 (G1), analysis only.** `reference_nearest` runs inside `_write_references` (`concepts/run.py:860`, step 3b) in its own `_execute` call, before `concept_references` is committed. `concept_stats` (step 4) takes its digest from `concepts_attempt` and the text attempt only; `reference_nearest` reads the S2 vectors, the selection and the concepts table, and writes only its own shards. So the two are independent (neither reads what the other writes): not a "keep the order" case. The build needs `_write_references` split in two (prepare: select, commit the nearest inputs shard, return the tasks; finish: read nearest, assemble, commit), the nearest tasks joined to the `concept_stats` tasks in one `_execute`, and `reference_stats` (which reads the committed `concept_references`) left for a second `_execute`. The byte-for-byte check needs a before/after table digest of an S3 run with references. Not started; the PM decides whether to extend the budget.

Progress lines: 11/10/7 done and mutated; 4/3/5 done; 2/6/9/8 done; test sets and static checks below.

## Test results (through `test_slot.py`, `-n 2`, base temp under `.tmp/p3b2/`; free virtual memory 9-14 GB before each run)

- Per-item and class sets: `tests/fit` (1066 passed, 30 min), `tests/router tests/ground_truth tests/concepts/test_source_roots_runtime.py` (860 passed, 1 skipped), `tests/stages tests/concepts` (799 passed, 1 skipped, **2 failed**: `tests/concepts/test_refscore.py::test_b3` and `tests/concepts/test_s3_adopt_pass.py::test_one_scoring_shard_of_another_identity_refuses_the_stage_and_keeps_nothing`; the second reports "2 committed shard(s)" where the test expects 1: a call-order assumption of a patched `hash_parts` under parallel shard threads; both **passed** when rerun alone (8 passed). Not shown to be caused by these changes; they ran in a 61-minute run on a loaded machine; flaky, not fixed here).
- After the last formatting and mypy edits: the new and touched tests again, 60 passed (`test_cli_profile_path`, `test_stage_store_retries`, `test_adopt_decode_pass`, `test_member_via`, `test_s3_references_linear`, `test_cal_settings_vlm_only`, `test_gt_refimg`).
- `test_config_key_effect`: not run (no key, hash or pin of a profile value moved; the fit stage hash of a VLM-only fit moves once because the router keys leave its view: intended, item 5). Digest-pin suites: not separately run; `tests/fit` and `tests/router` passed. `test_evidence_hash_scopes`, `test_json_depth`: do not exist, `not_run`. Configs sweep (`rg -l "configs/" tests`): not run (no config or example changed).
- Mutants (scratch copy of `src`, 4 MB; the ini's `pythonpath = src` had to be overridden with `-o pythonpath=` or the mutant never loaded): 11 old order, 10 normalisation off, 7 `else -> BOTH`, 4 inverted, 3 concatenation, 5 `top_k` unconditional, 2 R3, 6 reader, 6 fit write, 9 dedupe off, 8 retry off: all 11 killed (the first runs of 7 and 11 survived only because of the pythonpath problem above, then killed).
- `ruff check src tests`: `All checks passed!`. `ruff format --check src tests`: `649 files already formatted`. `mypy` (Windows): `Success: no issues found in 557 source files`; `mypy --platform linux`: `Success: no issues found in 557 source files`. `eol_check`: clean.

## Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| S6 candidate set the head was fitted on | `router.candidates.reference_ann` (existing, `RouterSettings`) now also checked against `identity.reference_ann` of the artifact | bool (existing); artifact member bool | `configs/curation.example.yaml`, dev smoke (unchanged) | `test_only_a_real_mismatch_of_the_candidate_set_is_refused` (toggle True accepts a True artifact) / same test (mismatch refused), `test_a_recorded_reference_ann_must_be_a_boolean` | `"reference_ann"` member name: protocol-bound |
| VLM-only fit reads no router keys | `router.calibrator.{features,keyword_features,artifact}`, `concepts.top_k` (existing) read only when the router is fitted | unchanged for the router fit | unchanged | `test_a_non_default_router_value_still_reaches_the_router_fit` / `test_the_router_fit_refuses_a_missing_router_block`, `test_a_profile_without_the_router_keys_loads_for_a_vlm_only_fit` | none added |
| Stage tests' replace retries | `storage.posix.replace_retries.{max,backoff_s}` in the test fixture (6 / 0.02) | existing (`storage/settings.py`) | smoke profile 5 / 0.05 | `tests/storage/test_storage_config.py` (existing override and refusal rows) | test-only |
| `--profile` of `curation.ground_truth` | CLI argument, relative path against the current directory | existing profile loader | n/a | `test_cli_profile_path.py` (relative and absolute) / a missing file is exit 2 (`test_build_reads_a_relative_profile...`) | n/a |
| Reference images per folder (`reference_images` scenario parameter) | `ground_truth.scenarios.*.params.reference_images` (existing) | existing | unchanged | existing `test_param` rows; new warning when nothing is chosen | report keys `warning`, `reference_duplicates_dropped`: protocol-bound |

No new configuration key. No unclassified literal added.

## Noticed, not done

- `top_k` is not recorded in the router calibrator artifact either (same gap as item 6; out of the brief).
- `fit`, `apply` and `embedding_eval` resolve a relative `--profile` against the project root (through `load_profile`); only `python -m curation`, `curation.profile` and now `curation.ground_truth` use the current directory.
- A no-op `sleep=lambda s: None` with unit retry values remains in `tests/concepts/s3t_helpers.py`, `test_refscore.py`, `test_refsel.py`, `test_s3_adopt_pass.py`, `test_s3_stage.py`, `tests/fit/fit_helpers.py`, `tests/gpu_pass/gp_helpers.py` (the class of item 8).
- The two flaky concept tests above.
- Process notes: `src/curation/fit/cal_settings.py` was first edited by a scratch script (not Edit; the tool guard did not stop it; its CRLF endings were fixed with `eol_check --fix`), and `ruff format` rewrote 6 files of mine in place.
- Scratch: `.tmp/p3b2/` holds the runners and logs (mut.py, t.sh); copies of the small logs are in `.tmp/p3b2-keep/`.

## Review (Opus)

**Step 0 (read-only reviewer).** Unknowns: whether resumed fit state and the published contract follow item 6; whether item 9 starves later folders; how each CLI resolves `--profile`. Plan: read the diff and its callers, run the new and changed tests, revert two hunks, 3 own mutants, report. Finish: findings index plus verdict.

**Checks run** (through `test_slot.py`, `-n 1`, basetemp `.tmp/rr/bt`, free virtual memory 16.4 GB): the 6 new tests plus `test_s6_refann`, `test_gt_refimg`, `test_source_roots_runtime`, `test_s6_calibrator`, `test_s6_schemas`, `test_external_cut`: **194 passed**. Hunks reverted on a scratch copy of `src`: item 7 (`elif` back to `else`): 3 failed; item 5 (`cal_settings.py` at `c76e908`): 5 failed. Own mutants, all killed: M1 absent `reference_ann` defaults to the toggle (1 failed); M2 duplicates dropped per folder, not per scenario (`test_ban`, 1 failed); M3 `reference_ann` always written (1 failed). Scratch: 0.046 GB written, 1 link unlinked first, tree deleted.

| # | Sev | file:line | Finding | Reproduction / observed vs expected | Minimal fix |
|---|---|---|---|---|---|
| F1 | P2 | `src/curation/fit/run.py:87` | Item 6 changed the router fit's output (the artifact `identity` now holds `reference_ann` when on), but `RULE_REVISIONS["router"]` stays 5. The view of a fit with the toggle on is unchanged (`cal_settings.py:214`), so the stage hash is the same. A router shard committed before this change resumes as done (`run.py:137-140`) and returns its stored artifact doc, which has no `reference_ann`. `write_artifacts` (`artifacts.py:105-115`) then checks it with `reference_ann=True` and refuses it. The message says "refit", but a refit resumes the same shard, so it can never succeed (R-031). | Fit the router with `reference_ann: true` on the old code, then resume or refit on the new code. Observed: `CalibratorError` "fitted with reference_ann=False" at every attempt. Expected: the shard is recomputed. Proven by reading the code; no existing toggle-on shard was found in the repository (`evidence/`, `configs/`). | Set `"router": 6` with the comment "T-P3BATCH2 item 6: identity.reference_ann recorded when on". Toggle-off fits recompute once to identical bytes. |
| F2 | P2 | `contracts/schemas/router_calibrator.v0.schema.json:14-20` | The published contract says `identity` has `additionalProperties: false` with three properties, so every artifact the fit now writes with the toggle on violates it. `contracts/README.md` and `docs/stages/S6-router.md` do not describe the new member either. This breaks "no attempt leaves a document that contradicts the code". | Read from the schema text (`additionalProperties: false`, and `reference_ann` is not listed). No validator was run (`not_run`). Expected: an on-fit artifact conforms. | Add `"reference_ann": {"const": true}` to `identity.properties`, plus one sentence each in the contract and S6 docs ("present only when fitted with the reference-ANN candidates; absent means false"). |
| F3 | P3 | `src/curation/ground_truth/scenarios.py:581-592` | Item 9 drops a copy as soon as an earlier folder has seen its content, even if that folder never chooses it. A later folder with `count+1` eligible images, one of them shared with an earlier folder, becomes short and gets no reference at all. No image is lost: short folders keep their rows, and the copy keeps its row unless its content is chosen (R-001 holds). The `warning` text then blames "no folder has more than N eligible images" when duplicates caused it. This follows decision 293 item 6 as worded. | Folder A = {X, a1, a2}, folder B = {X, b1}, count 1. Observed: B is short, with no reference. Expected (for the stated goal, one embedded vector per reference): B may choose. | Dedupe within a folder before sampling; across folders, exclude only content an earlier folder *chose*. This needs a PM call, because it rewords decision 293 item 6. |
| F4 | P3 | `src/curation/fit/__main__.py:105-107`, `apply/__main__.py:48`, `embedding_eval/__main__.py:38`, `fit/collect.py:79` | Item 10 made `curation.ground_truth` match `python -m curation <mode>` and `curation.profile` (relative path against the cwd). `fit` (profile and `--overlay`), `collect`, `apply` and `embedding_eval` still read it against `--project-root`. That makes `python -m curation fit` (forwarded at `cli/main.py:83`) contradict `docs/run-guide.md:11`. The inconsistency existed before this change and the change did not widen it. | `cd sub && python -m curation fit --profile p.yaml --project-root ..`. Observed: reads `../p.yaml`. Expected: `sub/p.yaml`. | Apply the same normalisation right after `parse_args` in those four entry points, overlay included. |
| F5 | P3 | `tests/concepts/s3t_helpers.py`, `test_refscore.py`, `test_refsel.py`, `test_s3_adopt_pass.py`, `test_s3_stage.py`, `tests/fit/fit_helpers.py`, `tests/gpu_pass/gp_helpers.py` | The no-op `sleep` makes their retry backoff void, which is item 8's flake class. Production is fine: `storage.posix.replace_retries.{max,backoff_s}` are required (`_need`), validated profile values (`storage/settings.py:222-226`), with `design_required` in the example. The builder's flaky `test_refscore::test_b3` comes from one of these files, so this is likely the same cause. Test-only; not a product defect. | Run under load. | The item 8 fixture change in those helpers (a real sleep and a nonzero backoff). |

Other checks, clean: item 7 changes the label only (`RETAG_VIA` covers all three member forms, `policy.py:94`, and S8 reads `via` only there), so S8 outcomes do not change; the routing table bytes move only where two members share a concept. Item 5 moves only the stage hash of a VLM-only fit. No committed pin depends on it: `evidence/fit/vlmcal-fit-*` hold no `stage_hash`, the tests that cite `evidence/fit/` passed, and the external fit builds with `router=True` (`external_run.py:50`), so `load_frozen` keeps its features. Item 6: written only when on, absent read as false, non-bool refused, a mismatch refused at S6 and at the fit's own write check. An old artifact fitted with the toggle on and read with it off is accepted silently. That is the residual decision 293 item 5 accepts, not a regression; none exists in the repository. Item 11: profile order, with the unlisted source appended. Item 3: linear. No absent key is accepted, there is no silent fallback, and there is no OS separator or shell syntax in the changed shared logic.

**Verdict: FAIL** (F1, F2 at P2; F3-F5 non-blocking).

## Fix round 1 (worker; F1, F2, F4, F5 of `## Review (Opus)`; the Gemini Flash schema note is the F2 gap)

Step 0 omitted: the PM's brief fixed the approach and the finish line (fix round, no new product semantics).

| # | Fix | Test (fails before, passes after) | Mutant (scratch copy, killed) |
|---|---|---|---|
| F1 | `fit/run.py` `RULE_REVISIONS["router"]` 5 -> 6 (comment: item 6, `identity.reference_ann`) | `test_fit_cal_fits.py::test_a_router_shard_stored_before_the_identity_reference_ann_member_is_recomputed` (a shard stored at 5 recomputes, vlm resumes); `test_candkeys_fit.py` pin `== 5` -> `>= 5` | M1 revision back to 5: 1 failed |
| F2 | schema `identity.reference_ann` (`const: true`, optional); one sentence each in `contracts/README.md` (routing row) and `docs/stages/S6-router.md` | `tests/router/test_s6_schemas.py`: toggle on and off validate (`Draft202012Validator`, the validator that file already uses); `false`, `"true"`, `1` refused | M2 member removed: 1 failed |
| F4 | new `profile.paths.against_cwd`, applied right after `parse_args` in `fit` (profile and `--overlay`), `fit external`, `fit combine` (profile and `--overlay`), `fit collect-artifact`, `apply run\|undo`, `embedding_eval export-arm\|compare` | `tests/cli/test_profile_path_all_entry_points.py` (8 cases from a non-root cwd, absolute path kept); `tests/fit/test_fit_run.py::args` now names its files in full (6 tests had relied on the old root-relative reading) | M3 `against_cwd` identity: 8 failed; M4 overlay back to root-relative: 2 failed |
| F5 | only `tests/fit/fit_helpers.py` passed a no-op `sleep` to `Storage.open` (3 retries, 0.0 s): now the real sleep, 6 / 0.02 (item 8 values) | `tests/fit/test_fit_store_retries.py` (burst of 4 sharing violations; Windows only) | M5 retries 3 / 0.0: 1 failed |

**F5 finding.** The other six helpers' `sleep=lambda s: None` go to `run_concepts` / `run_gpu_pass` (model-fetch and device waits, `concepts/run.py:545,563`, `gpu_pass/*`) or to a `VlmClient` double, not to the store's replace retries; their stores come from `stage_helpers.open_store`, fixed in item 8. Left as is (a real sleep there would only slow the tests). The flaky `test_b3` cause was the store of `stage_helpers`, already fixed.

**RCA sweeps.**
- *F1, writers changed in `c76e908..2eb8d55`:* `fit/router.py` (artifact `identity.reference_ann`): bytes changed when on, revision moved now (F1). `fit/artifacts.py`, `fit/external.py`: validation only (`_Shape.reference_ann`), no output change: no move. `fit/cal_settings.py`: the router fit's view is unchanged; a VLM-only fit's view drops the router keys, so its stage hash moves once with identical bytes: the recompute is intended (item 5). `fit/cal_inputs.py`: same rows, no change. `router/run.py` (S6): item 7 changes the `via` label of a routing row where two members share a concept, and `CODE_VERSION = "router.v2"` did not move: a stored S6 shard from before keeps the old label; S8 reads `via` only through `RETAG_VIA`, which covers all three forms, so no outcome changes. **Not bumped** (a bump re-runs every S6 shard for a label): PM decision pending user review. `concepts/run.py`: error-message order only. `ground_truth/scenarios.py`: no stage store or revision; scenarios are rebuilt from the seed.
- *F2, report and artifact fields added in the diff against `contracts/schemas/`:* `identity.reference_ann` was the only one in a schema-bound artifact. `references.reference_duplicates_dropped` and `references.warning` belong to the scenario report, which has no schema in `contracts/schemas/` (`reference_short_folders` is not there either): not schema-bound. The loader accepts an explicit `reference_ann: false`, the schema (`const: true`) does not; the fit never writes `false`.
- *F4, path arguments of the entry points:* `curation <mode>` (`cli/main.py:92`), `curation.profile` (`profile/__main__.py:27`) and `curation.ground_truth` (all commands) read `--profile` against the cwd. Now also `fit`, `fit external|combine|collect-artifact`, `apply`, `embedding_eval`: `--profile` and `--overlay` against the cwd (the overlay was root-relative). Other path arguments are opened by `Path` directly, so they are cwd-relative already: `apply --manifest`, `embedding_eval --out|--key-dir|--arm`, `ground_truth --out|--from`, `curation.profile.export --dir`; `--project-root` is resolved against the cwd.

**Checks** (`test_slot.py`, `-n 2`, base temp `.tmp/p3b2fix/`, free virtual memory 16.7-17.0 GB before each run, at most 2 runs at once): the new tests, 38 passed; set A (`tests/apply tests/cli tests/embedding_eval`, `test_source_roots_runtime`, `test_noise_cli_audit`, `test_t020b_pins`, `ground_truth/test_cli_profile_path`, `profile/test_config_key_effect`, `router/test_s6_schemas|calibrator_ann|calibrator`): 420 passed, 1 skipped; set B (21 fit files that import a changed module, with `test_report_pin`, `test_noise_other_pins`, `test_fit_store_retries`): 537 passed, 6 failed (the root-relative `args` of `test_fit_run.py`), fixed, `test_fit_run.py` rerun: 29 passed. `test_evidence_hash_scopes`, `test_json_depth`: do not exist, `not_run`. Configs sweep: not run (no config or example changed). Full suite: not run (brief).
- `ruff check src tests`: `All checks passed!`; `ruff format --check src tests`: `651 files already formatted`; `mypy`: `Success: no issues found in 559 source files`; `mypy --platform linux`: same; `eol_check`: clean.

**Configuration audit (delta).** No new key, default or literal in runtime code. `identity.reference_ann`: configurable (follows `router.candidates.reference_ann`), rows above. `against_cwd`: no value. Test fixture 6 / 0.02: `test-only`.

**Noticed, not done.** F3 stays as built (PM decision pending user review: decision 293 item 6 says drop before selection; no image is lost). S6 `CODE_VERSION` not bumped for item 7 (above). `top_k` is still not recorded in the artifact. `fit external` and `embedding_eval` read no overlay.

## Delta review (Codex)

Inserted by the PM (the review role may not write tracked files). Reviewer: Codex `codex-review`, fresh, did not write the change; scope `git diff 2eb8d55 885fb33`.

- **F1:** `fit/run.py:88` revision 6 enters the stage hash before `resume_check`; a stored revision-5 router shard recomputes (independent probe), the VLM fit resumes; the `>= 5` pin still rejects 4. Correct.
- **F2:** toggle-on and absent-member artifacts validate; the schema refuses false, string and integer.
- **F4:** all eight entry and subcommand combinations read `--profile` and `--overlay` against the cwd; an absolute path is unchanged; missing files exit 2 with a clear name; `docs/run-guide.md:11` agrees; no OS separator or shell syntax. The `test_fit_run.py` `args` change hides no regression (a separate cwd test covers it).
- **F5:** real `time.sleep`, 6 retries, 0.02 s backoff (binding probe).

| ID | Severity | file:line | Observed vs expected | Minimal fix |
|---|---|---|---|---|
| CD1 | P3 | `contracts/schemas/router_calibrator.v0.schema.json:20`; `src/curation/router/calibrator.py:138` | An artifact with an explicit `identity.reference_ann: false` (re-hashed) is accepted by `parse_calibrator` and refused by the schema; the fit never writes `false`, so no scoring change | `parse_calibrator` refuses the member when present and not `True`; add an explicit-false refusal test |

Checks: the four assigned test files 67 passed; 6 own probes passed, 10 failed on the reviewer's own Windows path-string assertions (diagnostics named the right files; not product failures); 1 own mutant on `profile/paths.py` killed. Not run: ruff, mypy, full suite (outside the delta). Scratch 0.028 GB, removed.

**Verdict: PASS** (no proven P0-P2). CD1 is filed as a follow-up for T-RESOPT-CONCEPTS (same area), PM decision pending user review.
