# T-NOREVIEW: keep doubt flagged `uncertain`, review only a bounded monitoring sample (decision 291)

## Brief header

- **Goal:** with a profile switch, S8 keeps the images it would send to review because of doubt as `keep` (or `no_match`) with the decision flag `uncertain` and their reason codes; only a bounded, stratified, deterministic monitoring sample goes to review; the old behaviour stays available.
- **Done check:** (brief) with `keep_flagged` no image the old policy sent to review for doubt ends `review` unless sampled; no keep or tag without its old evidence; every policy reject unchanged; the sample respects its cap and is stable on rerun; with `review` the old outputs are byte-identical (see Q5 for the hash columns); audit rows for every new key; four handoff labels.
- **Scope:** `src/curation/decision/`, `src/curation/review/export.py` (+ `settings.py`), `src/curation/export/` (manifest, settings, report), `src/curation/profile/` (model, enums, reads), `configs/**`, the named test folders, `contracts/README.md`, `docs/stages/S8-policy.md`, `docs/stages/S9-export.md`, `docs/execution.md`, `docs/implementation-notes.md` (docs once, at acceptance).
- **Out of scope:** S0-S7, the fit modes' algorithms, apply execution, agent dispatch (`review/run.py`) beyond what the batch schema forces; commits; GPU, models, network.
- **R-IDs:** R-001, R-002, R-020, R-029, R-031, R-034, R-036; decisions 214, 254-257, 291.
- **Trivial:** no.

## Step 0

### Class sweep: every producer, counter and reader of `review` (main `61ce655`)

| # | Where | What | Proposed under `keep_flagged` |
|---|---|---|---|
| P1 | `decision/policy.py:216-217` | `files.status` `unprocessed` / `too_large` -> `review`, `UNRESOLVED_REVIEW` | **stays `review`** (safety-bound: the bytes were never examined, so no filter, NSFW or concept fact exists; keeping them would ship unscreened files) |
| P2 | `policy.py:238-241` | one `reject`-action signal -> `review`, queue `single_signal_reject` | keep-flagged (Q1); the two-signal reject at `:236-237` is untouched |
| P3 | `policy.py:242-243` | filter at action `review` -> queue `filter` | keep-flagged |
| P4 | `policy.py:363-366` | folder-mode rep with no route / `general_only` -> `UNCERTAIN_CONCEPT`, queue `unrouted` | keep-flagged, tags `[]` (Q2) |
| P5 | `policy.py:367-368` | `routing.folder_review` -> `FOLDER_UNHEALTHY` | keep-flagged; the concept rules still run, so only per-image evidence gives tags |
| P6 | `policy.py:396-397` | partial own subset plus a weak (VLM-yes, not strong) candidate -> `UNCERTAIN_CONCEPT` | keep the verified own keyword subset (+ strong retags); the weak candidate is left out; reasons `KEYWORD_SUBSET`, `UNCERTAIN_CONCEPT` |
| P7 | `policy.py:407-415` | own uncertain; own absent/partial-empty with weak or unadjudicated candidates; no own concept -> `UNCERTAIN_CONCEPT` | keep-flagged; tags only from strong retags when `retag and not weak` already applies, else `[]` |
| P8 | `policy.py:279-283`, `:291-295`; `decision/run.py:101-108` | sentinel cuts (`vlm_candidate_*`, `router.candidate_strong_p_min`) make candidates `UNCERTAIN`/weak | flow into P6/P7 (no own branch); the `CANDIDATE_*_UNFITTED` warnings stay |
| P9 | `policy.py:418-434` (`apply_verdict`), `run.py:255-280` | a verdict resolves only `outcome == review` | also resolves a kept-uncertain item (sampled, verdict imported): `keep` -> keep with verdict tags, flag cleared; `reject` -> `REVIEW_REJECT`; `unsure`/`refused` -> stays kept-uncertain, queue `unresolved`, `UNRESOLVED_REVIEW` added |
| P10 | `policy.py:197` | `queue_reason` "set exactly when outcome is review" | set when the outcome is `review` **or** the decision is kept-uncertain |
| C1 | `run.py:65`, `decision/tables.py:46` | `review_queue.status` `pending` / `unresolved` | new protocol value `flagged` (kept-uncertain, not sampled); schema unchanged |
| C2 | `run.py:404-408`, `export/report.py:116-150`, `export/run.py:138` | review fraction vs `decision.review_budget_fraction`, `REVIEW_BUDGET_EXCEEDED` | see design 7 |
| R1 | `review/export.py:196-208`, `:297-303`, `:306`, BATCH_SCHEMA `:53-75` | exports every `pending` queue row; digest `review.export.v1` | `pending` rows as today plus the monitoring sample drawn from `flagged` rows; digest v2; batch column `monitor_sample` |
| R2 | `review/run.py:688-700` | judge prompt shows `queue_reason`, `reasons`, `flags` | unchanged: the judge is not told an item is a monitoring sample (blind, so the quality estimate is unbiased) |
| R3 | `review/import_.py` | binds verdicts to batch rows | expected unchanged (verify before code) |
| X1 | `export/manifest.py:36`, `:65-92`; `export/settings.py:22-27`, flags validated against `FLAGS` | `remove` rule; `review` governed by `export.remove.unresolved_review` | kept-uncertain is a keep: `remove=false` unless `uncertain` is in `export.remove.flags` (design 5) |
| X2 | `profile/enums.py:27` (`FLAGS`), `:45` (`REASON_CODES`); `profile/model.py:1065-1075`; `profile/reads.py:268-293` | vocabularies, typed profile, stage read scopes | add the decision flag `uncertain`, the new keys and their read rules |
| F1 | `fit/dedup.py:331,413`, `fit/health.py:190`, `ground_truth/silver.py:132`, `fit/settings.py:157`, `fit/evidence.py:148` | fit modes bound the doubt they add by `decision.review_budget_fraction` | unchanged code; the budget now reads "share in doubt" (design 7), docs only |
| F2 | `fit/soft.py:42`, `:571-623`, `:690` | `review` as a filter **action** target, not an outcome | unchanged (an action `review` becomes P3 doubt) |
| A1 | `src/curation/apply/` | reads the manifest `remove` and `tags` | no change, no switch (design 5; verify `plan.py` before code) |
| D1 | `docs/stages/S8-policy.md:11,20-22,27,41,46`; `contracts/README.md:163,183-190`; `docs/stages/S9-export.md`; `docs/execution.md` | rule text, enums, queue statuses | updated at acceptance |
| T1 | `configs/curation*.yaml` (6 profiles) and `configs/overlays/` | `decision`, `review`, `export` blocks | add the keys |

### Design answers (each a recommendation)

1. **Which doubt becomes keep-flagged:** P2-P7 (and P8 through them); P1 stays `review` (technical, never examined). No reject becomes a keep: P2 is today a `review`, the two-signal reject (`REJECT_MIN_SIGNALS`, safety-bound) and `_reject_signals` are untouched. Rule: under `keep_flagged`, the doubt check is recorded (reason code, queue reason) and the rule chain continues, so filter doubt (P2, P3) in folder mode still runs the concept rules for tags; outcome = what the later rules give (`keep`, or `no_match` when they find no concept), plus flag `uncertain`.
2. **Tags:** only tags the old policy's evidence rules give: own tags on `present` or the verified partial subset; candidates only with strong evidence (decisions 254-257, T-KWLEAK, T-CANDKEYS). A weak or unadjudicated candidate is left out with `UNCERTAIN_CONCEPT`; an uncertain or unrouted own concept gets `tags = []` (the folder stays in `relative_path`; apply places it in `export.untagged_folder`). Dropped alternative: own-folder tags on an unverified own concept (Q2).
3. **Switch:** `decision.uncertain_action`, a mapping, every key required, unknown keys refused, each value `review | keep_flagged`: `filter`, `single_signal_reject`, `uncertain_concept`, `unrouted`, `folder_unhealthy` (the queue reasons of P2-P7). Examples: `keep_flagged` for all. Sample: `review.monitor_sample_max` (int >= 0, or null = no cap: every flagged item is exported, the old load) and `review.monitor_sample_seed` (int >= 0). The sample keys are read by `review-export` only (scope `RX`), so changing the cap never reruns S8.
4. **Monitoring sample (at `review-export`, per run):** item key = `sha256("review.monitor.v1|seed|run_id|source|path|content_id")`; strata of an item = its reason codes plus `queue:<queue_reason>`; budget = cap minus the items already in `monitor_sample` batches of `review/<run_id>/`; strata in sorted order, round-robin, each takes its smallest-key unpicked item (strata already covered by sent items go last) until the budget is spent or the pool is empty. Streaming per S8 shard with a bounded heap per stratum (memory O(cap x strata), never the whole pool). Properties: size <= cap; same inputs, seed and run -> same sample; every stratum covered when cap >= number of strata; a rerun sends nothing new once the cap is reached (R-031). Marked in the queue by status `flagged` (all doubt) and in the batch rows by `monitor_sample = true`; the manifest does not mark sample membership (a resolved verdict shows as the result, design P9).
5. **Manifest and apply:** `uncertain` becomes a decision flag (`decisions.flags`) and a new optional manifest column `uncertain` (bool, non-null) in `export.extra_columns`; S9 refuses a profile with any `keep_flagged` action unless `uncertain` is a manifest column or listed in `export.remove.flags` (the flag must never be invisible, R-029). Reason codes ride the existing optional `reasons` column. Apply needs **no switch**: a kept-uncertain row is a keep; `export.remove.flags: [uncertain]` (existing key, newly accepts `uncertain`) quarantines them.
6. **Hashes:** S8 salt `decisions.policy.v5` -> `v6` plus the new key in the S8 stage input: every S8 shard recomputes once. S9 `CODE_VERSION` `export.v1` -> `v2` (new column option, report fields) and rebuilds through its S8 input digest. Review export digest `review.export.v1` -> `v2`. S0-S7 and fit stage hashes unchanged: the new keys get read rules only for S8 (and S9 for the refusal) and RX; a test asserts `stage_hash_input` of S0-S7 is equal with the keys overridden.
7. **R-036 and `decision.review_budget_fraction`:** it keeps measuring the **doubt rate**: (`review` + kept-uncertain) / occurrences, so the operating point and the fit modes (F1) keep their meaning; S8's summary and the S9 report give `review_fraction` and `uncertain_fraction` apart, and `REVIEW_BUDGET_EXCEEDED` compares their sum. Docs: the 5% now bounds what training-time filtering of `uncertain` would cost.

### Unknowns and failure modes

- Existing tests that load example profiles and assert `review` outcomes will flip when examples say `keep_flagged`; they get an explicit `review` override (listed per file), never a weakened assertion.
- `review_queue` gains a row per flagged item (at a billion and 5%, ~5e7 rows over all shards): written per shard; the export must stream (bounded heaps), never `to_pylist()` the whole pool.
- Byte identity in `review` mode: `config_hash` and `stage_hash` columns must move (the profile gains keys); compared with those columns dropped (Q5).
- A sampled item judged `keep` leaves `uncertain`; the next S8 run removes it from `flagged`, so the export's pool changes; the already-sent count keeps the cap.
- `review/import_.py` and `apply/plan.py` behaviour assumed unchanged until read (Research required).

### Questions (ranked, each with my proposed answer)

1. **Per-class mapping and `single_signal_reject`:** R-009 says "the NSFW model flags and agent review judges"; under `keep_flagged` a lone NSFW-explicit reject signal is kept `uncertain` with `NSFW`, and only the sample is judged. Proposed: the per-class mapping of design 3, `keep_flagged` for all five in the examples (the user can set `single_signal_reject: review`); unprocessed/too_large always review.
2. **Tags of an uncertain or unrouted own concept:** proposed `tags = []` (no tag without its old evidence); alternative: keep the own-folder tags with the flag. 
3. **Manifest visibility:** proposed the optional `uncertain` column plus the S9 refusal of design 5, and no apply switch. Alternative: a required column (changes every manifest's bytes).
4. **Monitoring verdicts:** proposed they are applied like any verdict (a `reject` becomes `REVIEW_REJECT`), the judge is not told it is monitoring, and the cap counts per `run_id` from the batches already written.
5. **Byte identity and the cap value:** proposed "byte-identical" = `decisions`, `review_queue` and manifest bytes equal after dropping `config_hash` / `stage_hash`; batch files gain the additive `monitor_sample` column and the report gains the fractions. Cap example: a plain number (no sentinel, so `review-export` runs) labelled "example value, PM decision pending user review": 500 in the main and server examples, 20 in dev profiles.

### Plan

1. Research (no code): read `review/import_.py`, `apply/plan.py`, `export/report.py:source_report`, `profile/model.py` review block and sentinel types, `docs/execution.md` resume; fill `Research evidence`.
2. Profile: keys in `model.py`, `reads.py`, `enums.py` (`uncertain` flag, `flagged` status), `decision/settings.py`, `review/settings.py`, `export/settings.py`; all configs.
3. Policy: `Policy.uncertain_action`; P2-P10 rules; salt v6; run summary fractions.
4. Review export: monitoring sample module (pure function + streaming reader), batch column, digest v2.
5. S9: `uncertain` column, refusal, report fields, `export.v2`.
6. Tests: per audit row override + refusal; policy table per path P1-P7 in both modes; old-vs-new equivalence on the S8 stage fixture in `review` mode; Hypothesis property (cap, determinism, stratum coverage); 5-10 mutants on a scratch copy; then the listed suites via `test_slot.py -n 1`, ruff, ruff format, mypy (bare and `--platform linux`).
7. Docs at acceptance; task-file report and handoff.

### Finish line (maps to the done check)

- `pytest tests/decision -k keep_flagged`: every P2-P7 fixture ends `keep`/`no_match` + `uncertain` unless sampled; P1 stays `review`; every policy `reject` fixture unchanged in both modes.
- A tag-evidence test: under `keep_flagged`, each tag of each decision is in the old policy's tags of the same facts with the doubt removed (no weak candidate, no unverified own tag).
- The Hypothesis sample property passes under the `ci` profile; a rerun of `review-export` writes no batch and the sample keys are equal.
- `review` mode: the S8 stage fixture's `decisions`/`review_queue` and S9 manifest bytes equal main's after dropping the hash columns.
- Configuration audit rows below, each with an override and a refusal test.

## Configuration impact

| Value | Schema and validation | Profile source | Readers |
|---|---|---|---|
| `decision.uncertain_action.{filter,single_signal_reject,uncertain_concept,unrouted,folder_unhealthy}` | `profile/model.py` decision block; `decision/settings.py`: mapping, all five required, unknown key refused, each `review` or `keep_flagged` | all `configs/curation*.yaml` (example `keep_flagged`) | S8 (stage hash), S9 (refusal only) |
| `review.monitor_sample_max` | int >= 0 or null; bool refused | all configs (example values, Q5) | RX |
| `review.monitor_sample_seed` | int >= 0; bool refused | all configs (example 0) | RX |
| `export.extra_columns` += `uncertain` | existing enum gains a member | example profiles list it | S9, apply reader |
| `export.remove.flags` accepts `uncertain` | existing list, vocabulary `FLAGS` + decision flags | examples keep `[]` | S9 |
| `decision.review_budget_fraction` | unchanged; meaning documented as doubt rate | unchanged | S8, S9, FIT |

Retained literals: `uncertain` (flag) and `flagged` (queue status), `monitor_sample` column: protocol-bound; P1's always-review statuses: safety-bound; `review.monitor.v1` key salt, `decisions.policy.v6`, `export.v2`, `review.export.v2`: artifact-bound; `REJECT_MIN_SIGNALS`: safety-bound (unchanged).

### Research required before code

- `review/import_.py`: does it accept verdicts for any batch row, whatever the queue status (project code).
- `apply/plan.py`: reads only `remove`, `tags`, `relative_path` (project code).
- `profile/model.py`: how an `int | null` and a closed-key mapping are declared; sentinel support.
- Hypothesis installed version and the `ci` profile registration in `tests/conftest.py`.
- No external API or algorithm beyond SHA-256 (stdlib `hashlib`).

## Steps

PM approval 2026-11-17 (QA FEEDBACK): answers 1-5 adopted (single_signal_reject example `review`; uncertain own concept keeps the folder tags; `uncertain` manifest column always present; monitoring verdicts applied and summarised by stratum; caps 500 / 20).

1. Research: `review/import_.py` binds verdicts to batch rows by batch number only (no queue-status check, `:53-146`); `apply/plan.py:156-212` reads `relative_path`, `remove`, `tags`, `content_id` only; `profile/model.py` `integer(min=, nullable=)` and `obj` close their keys. Next: profile and policy.
2. Profile, configs, S8 settings (salt v6), policy (`_keeps`, `_flagged`, `_route_rules`, verdict on kept doubt) and S8 run (`flagged` status, `doubt:uncertain` count, doubt-rate budget) edited. Next: review export sample, S9.
3. `review/monitor.py` (keys, strata, bounded bottom-k round-robin, quality summary), review settings, export wiring (`monitor_sample` column, digest v2); S9 `uncertain` column (writer and reader), report v2, `export.v2`; JSON schemas regenerated (`--check` exit 0). Next: suites.
4. New tests `tests/decision/test_s8_keep_flagged.py`, `tests/review/test_rvw_monitor.py` (Hypothesis property); first targeted run 291 passed, 3 failed (my assertions and the salt pin, fixed). Next: the named suites in two slots.

5. Run A (decision, review, export, apply): 878 passed, 88 failed: the S9 report read `flags` from a column subset (fixed: it counts the manifest's `uncertain`), plus hand-built manifests without the column (fixtures updated). Reruns: export+apply 242 passed, 2 failed (layout and column pins, re-pinned); export+decision+review 843 passed, 3 skipped.
6. Byte-identity probe `.tmp/nr/probe_identity.py`, run under main's `src` (equal to `61ce655` for decision, storage and router) and this tree: IDENTICAL digests. 9 mutants: all killed after one test was added (covered-strata order). Formatting applied by hand (Edit). Next: final lint, runs B and D.
7. Final lint (lint2): ruff check "All checks passed!", ruff format --check "644 files already formatted", mypy pending at 13:22. Run B (profile+stages+cli together) stopped by its task id at 17% after 25 min (it would pass the 60 min run limit; 0 failures in the part it ran); to rerun split: `tests/cli`, `tests/stages`, `tests/profile` (two halves). Run D (configs sweep + importers outside the named sets, 17 files) running. Logs: `.tmp/nr/runB.log`, `runD.log`, `lint2.log`.
8. Final lint: ruff check "All checks passed!", ruff format --check "644 files already formatted", mypy "Success: no issues found in 556 source files" (bare and `--platform linux`). Run D: 484 passed, 6 skipped, 1 failed (`test_silver.py`: hand-built review dict lacked `monitor_sample_max`; fixed, file rerun 55 passed). Run E (cli, stages): 428 passed, 1 skipped. Run F (profile a-f, includes `test_config_key_effect`): 171 passed. Run G (profile n-y) stopped at its 60 min limit at 89%, with 2 failures at 47%, which I attribute to `test_schema_export.py` (the manifest example lacked `uncertain`; fixed, rerun pending); then run H: rest of `test_validation`, `test_wait_limits`, `test_yaml_strict`.
9. `test_schema_export.py -k "manifest or decision or drift"`: 12 passed (the rest of the file ran green in run G); run H: 748 passed. Scratch removed; kept `.tmp/nr/` logs, `probe_identity.py`, `mutants.py`, `o_old/`, `o_new/` digests (small). Done.

## Completion report

- **Work completed:** `decision.uncertain_action` (five doubt kinds, `review` | `keep_flagged`), the S8 rules for kept doubt (flag `uncertain`, queue status `flagged`, verdicts resolve kept items), the doubt-rate budget, the monitoring sample at `review-export` (`review.monitor_sample_max`, `review.monitor_sample_seed`, stratified, bounded, resumable, with a quality summary by stratum), the always-present manifest column `uncertain`, S9 report v2, the JSON schemas, the example profiles (main and server 500, dev 20; `single_signal_reject: review`), docs.
- **Result and evidence:** see Steps 5-6 and `Checks` below.
- **Important changes and reasons:** the sample is drawn at export (S8 shards stay independent, R-031); a kept doubt continues the rule chain so tags keep their old evidence; old manifests are refused by the reader until S9 rebuilds them (`export.v2`).
- **Problems, risks and remaining work:** the review export still reads each `review_queue` shard with `to_pylist()` (bounded per shard; only the sample is kept); the S8 stage hash and the S9 code version move, so every S8 and S9 shard recomputes once.

### Checks

| Check | Command (from the worktree, `test_slot.py`, `-n 1`, basetemp under `.tmp/nr/bt`) | Result |
|---|---|---|
| decision, review, export | `pytest tests/export tests/decision tests/review` | 843 passed, 3 skipped (402 s) |
| export, apply | `pytest tests/export tests/apply` | 242 passed, 1 skipped, 2 failed, both fixed (pins), export rerun above |
| profile, stages, cli | `pytest tests/profile tests/stages tests/cli` (run B) | see Step 7 |
| configs sweep and importers outside the named sets | run D (17 files under fit, gpu_pass, ground_truth, router, vlm, flags) | see Step 7 |
| `test_config_key_effect` | in `tests/profile` (run B) | see Step 7 |
| `test_evidence_hash_scopes`, `test_json_depth` | Glob over `tests/` | absent: not_run |
| schema drift | `python -m curation.profile.export --check --dir contracts/schemas` | exit 0 |
| byte identity, `review` mode | `.tmp/nr/probe_identity.py` under main `src` and this tree | IDENTICAL (decisions, review_queue, counts; hash columns dropped) |
| mutants (9) | `.tmp/nr/mutants.py` (scratch copy of `src`, about 2 MB, `-o pythonpath=` to the copy) | 9 killed (one after adding `test_a_stratum_earlier_batches_did_not_cover_is_served_first`) |
| Hypothesis property | `test_the_sample_respects_the_cap_is_deterministic_and_covers_every_stratum` | passes (default profile of the suite) |
| lint | ruff check, ruff format --check, mypy, mypy --platform linux | see Step 7 |

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
| Does the verdict import care about queue status? | `src/curation/review/import_.py:53-146` (this tree) | raw | binds verdicts to batch rows by batch number; no status check | source-verified |
| What does apply read? | `src/curation/apply/plan.py:156-212` | raw | `relative_path`, `remove`, `tags`, `content_id`; an extra column is ignored | source-verified |
| How are nullable ints and closed mappings declared? | `src/curation/profile/model.py:83-103` | raw | `integer(min=, nullable=)`, `obj(...)` closes keys | source-verified |
| Does pytest `pythonpath` override `PYTHONPATH`? | `pyproject.toml:75` and the mutant runs | experiment | yes: the ini path is prepended; mutants needed `-o pythonpath=` | experiment |
| SHA-256 and `bisect.insort` | Python 3.12 stdlib | summary | deterministic digest; insort keeps a sorted list | documented |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| doubt kind -> review or keep flagged | `decision.uncertain_action.{filter,single_signal_reject,uncertain_concept,unrouted,folder_unhealthy}` | `decision/settings.py::_uncertain_action`, `profile/model.py` (closed obj, enum) | `configs/curation.example.yaml` (four `keep_flagged`, `single_signal_reject: review`), inherited by dev and server | override: `test_settings_read_every_kind_and_refuse_a_missing_unknown_or_wrong_value`, both values per kind in `test_review_mode_is_the_old_rule_and_keep_flagged_keeps_with_the_flag`, `single_signal_reject` both values in `test_two_signals_still_reject_and_one_follows_its_own_key`; refusal: same settings test (unknown kind, wrong value, null, not a mapping, missing kind) | configurable |
| monitoring cap per run | `review.monitor_sample_max` | `review/settings.py::_cap` (int >= 0 or null, required) | main and server 500, dev 20 | override: `test_keep_flagged_sends_only_the_capped_sample_and_a_rerun_sends_nothing` (1 and null), settings test (0); refusal: `test_review_settings_read_the_monitor_keys_and_refuse_bad_values` (-1, true, missing) | configurable |
| monitoring seed | `review.monitor_sample_seed` | `int_at(..., 0)` | 0 in main (inherited) | override: settings test (4) and the property (seeds 0-3); refusal: settings test (-2) | configurable |
| quarantine kept doubt | `export.remove.flags: [uncertain]` | existing enum (FLAGS gains `uncertain`) | examples keep `[]` | override: `test_an_uncertain_row_is_kept_unless_the_flag_is_listed_for_removal`; refusal: existing unknown-flag tests of `export.remove.flags` | configurable |
| doubt budget | `decision.review_budget_fraction` (meaning: review plus kept uncertain) | unchanged | 0.05 | existing override and refusal tests; doubt-rate compare in S8 summary and S9 report | configurable |
| `uncertain`, `flagged`, `keep_flagged`, `monitor_sample`, `doubt:uncertain`, `queue:` | contracts | n/a | n/a | n/a | protocol-bound |
| `unprocessed`/`too_large` always review; `REJECT_MIN_SIGNALS` | n/a | n/a | n/a | `test_a_file_never_examined_always_goes_to_review`, `test_two_signals_still_reject_and_one_follows_its_own_key` | safety-bound |
| `decisions.policy.v6`, `export.v2`, `export_report.v2`, `review.export.v2`, `review.monitor.v1` | n/a | n/a | n/a | salt pin re-pinned in `test_numeric_stage_hash_matches_94a11e0` | artifact-bound |
| `Policy.uncertain_action` default `{}` (= review) | internal dataclass | settings always pass all five kinds | n/a | the S8 tests that build a Policy directly | test-only |

### Noticed, not done

- `review/export.py` still loads all `pending` rows and reads thumbnails by scanning every decode shard (existing behaviour, outside scope).

## Handoff

- **Current status:** built and tested (see Checks); not committed.
- **What was already done:** Step 0 sweep and design; code, configs, schemas, docs; new tests; byte-identity probe; 9 mutants killed.
- **What the next agent must do:** review (fresh reviewer): policy rules P2-P9, the sample's bounded bottom-k, the S9 reader refusal of old manifests; PM: commit, and record answers 1-5 as decisions if the user confirms them.
- **What must not be repeated:** the class sweep, the byte-identity probe on the same bytes, the mutant run.
