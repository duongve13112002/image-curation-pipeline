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

## Review (Opus)

**Step 0 (read-only role):** unknowns: whether the partial-band own concept counts as "uncertain own concept" (PM answer 2); whether a resumed export must equal an uninterrupted one. Plan: read the `61ce655..f214e70` diff (policy, S8 run, review export, monitor, S9, profile); probe the sample (cap edges, big stratum, empty pool, resume after a partial export); run the four named test files; 3 mutants on a scratch copy; findings below. Finish line: every brief check 1-6 answered with evidence.

**Checks run:** `test_slot.py -- python -m pytest -q -n 1 --basetemp=<wt>/.tmp/rr/bt tests/decision/test_s8_keep_flagged.py tests/review/test_rvw_monitor.py tests/export/test_s9_manifest.py tests/export/test_s9_stage.py`: 101 passed. Probe `.tmp/rr/probe_monitor.py` (200 items, 9 strata): cap 0/1/8/9/10/199/200/201/null -> sizes 0/1/8/9/10/199/200/200/200, all 9 strata covered from cap 8 (items carry 2-3 strata); a 32-item stratum at cap 5 -> 5; empty pool -> []; rerun at the cap -> 0. Mutants (`.tmp/rr/mut.py`, scratch copy of `src`, 3.7 MB each, sequential): M1 cap ignores earlier monitoring items, M2 uncertain own concept drops folder tags, M3 a `keep` verdict leaves `uncertain`: 3/3 killed. Disk written: under 0.02 GB; `bt/` had no links and was deleted. `not_run`: apply tests, byte-identity probe (the builder's `.tmp/nr/probe_identity.py` already sets all five kinds to `review` and compares decisions, review_queue and counts with hash columns dropped; same bytes, not repeated).

**Brief checks:** (1) R-001 holds: two-signal reject unchanged (`policy.py:265`), a lone signal follows `single_signal_reject`; `unprocessed`/`too_large` return before any doubt rule (`:244`); every kept doubt carries its reason codes; only a verdict gives `REVIEW_REJECT` (`:491`); an uncertain own concept keeps the folder tags (`:469`), a weak candidate is dropped with `UNCERTAIN_CONCEPT` while the verified own subset stays (`:448-450`). Exception: F1. (2) R-002: `decide` is pure; `review` mode returns the old `Decision` unchanged on every branch (read), and the builder's probe gave IDENTICAL digests. (3) Sample: deterministic key (`monitor.py:37`), bottom-k per stratum is exact (an item at position >= budget can never be reached, since every skipped item is picked and counts against the budget), never over the cap, previous batches counted (`export.py:337-338`), the judge's prompt gets S5 flags only (`run.py:688-700`, no `uncertain`, no `monitor_sample`), verdicts bound by (source, path, content) and applied by S8 like any verdict. Exceptions: F2, F4. (4) `uncertain` always written (`manifest.py:55`), the reader refuses a manifest without it with the rebuild message (`:255`), `export.remove.flags: [uncertain]` sets `remove` (`_remove_column`), apply reads only `relative_path`/`remove`/`tags`/`content_id` (builder's evidence; apply tests not_run here). (5) Audit rows complete; missing kind, unknown kind, wrong value, missing/negative/bool cap and negative seed refused (`settings.py:202-220`, `review/settings.py:97-103`, `_int`). Budget as doubt rate is consistent with R-036's decision-291 sentence and keeps the fit modes' meaning; the docs lag (F3). (6) `to_pylist()` per `review_queue` shard is not a defect: memory is one shard's queue rows (at most the shard's rows), and only the bottom-k candidates survive across shards (O(cap x strata)); with `monitor_sample_max: null` the whole pool is held, which is the documented old load.

| # | Sev | File:line | Finding | Reproduction | Observed vs expected | Minimal fix |
|---|---|---|---|---|---|---|
| F1 | P3 | `src/curation/decision/policy.py:469` | Under `keep_flagged`, an own concept in band `partial` with no verified keyword gets `tags = []`, while a weaker `general_only`/unrouted route keeps the full folder tags (`:403-405`) | folder-mode rep, `route.band = partial`, `keyword_auto_accept: false`, no verified keyword answer, no candidates, `uncertain_concept: keep_flagged` -> `:438` skipped, `:456-462` no branch, `:469` `keep_own = None` | observed `KEEP`, `()`, `UNCERTAIN_CONCEPT`; expected (brief check 1, PM answer 2 "uncertain own concept keeps the folder tags") the folder tags, or a PM rule that says partial-unverified adds nothing. Documented in `S8-policy.md:27` ("a keyword subset needs its verification"), so not blocking | PM decides; if folder tags: `keep_own = own if state in (UNCERTAIN, PARTIAL) else None` plus a test |
| F2 | P3 | `src/curation/review/export.py:337-340`, `monitor.py:83` | A resumed export after a partial write chooses a different sample than an uninterrupted one (cap still holds) | probe: cap 20, first k sampled items already in a batch, rerun -> symmetric difference with the uninterrupted sample 2-4 items for 18 of 19 k | observed: final sample depends on the crash point; expected: equal to the uninterrupted sample (R-031, "deterministic per seed, run and image") | feed the earlier monitoring items back as candidates (strata from their batch rows), choose with budget = cap and `covered = ()`, send chosen minus already sent |
| F3 | P3 | `docs/stages/S8-policy.md:42`, `:61` | Report text still says `REVIEW_BUDGET_EXCEEDED` "when the review share passes" the budget; code compares review plus kept `uncertain` (`run.py:420`, `report.py:136`) | read | stale wording vs line 27 | say "the doubt share (review plus kept `uncertain`)"; PM records the doubt-rate meaning of R-036 in DECISIONS_INDEX |
| F4 | P3 | `src/curation/review/run.py:694-695` | The judge is not told, but can infer, that an item is a monitoring item: with the example profile only `unprocessed`/`too_large`/`single_signal_reject` stay `pending`, so any other `queue_reason`, or a reason mix such as `KEYWORD_SUBSET` + `UNCERTAIN_CONCEPT`, marks a kept item | read with `configs/curation.example.yaml:654` | "blind" holds only as "not told" | document the limit in `S8-policy.md`/`monitor.py`; optional: show kept items the doubt's queue reason and doubt reasons only |

Noticed, not done: none.

Verdict: PASS (no P0-P2; F1-F4 are P3).

## Fix round 1

1. F1 `policy.py` fallthrough: `keep_own = own if state in (UNCERTAIN, PARTIAL) else None`. F2 `review/export.py`: earlier monitoring items re-added as candidates, `SampleBuilder(cap)`, send chosen minus sent, capped at `cap - sent`. F3: `S8-policy.md` (report, failure modes, item 6), `S9-export.md`, `contracts/README.md` warnings, `implementation-notes.md` (7)-(8); `monitor.py` docstring (resume rule, F4 limit).
2. Tests: `test_a_partial_own_concept_with_no_verified_keyword_keeps_the_folder_tags_when_kept`, `test_an_interrupted_then_resumed_export_sends_the_uninterrupted_sample[3-0,5-9,6-4]` (export killed after k = 1..cap-1 batch writes, then resumed); the two files: 31 passed. Next: fails-before and mutants (`.tmp/tnorev/fix1_checks.py`), lint, class sets.
3. Fails before (pre-fix `policy.py` and `review/export.py` from `git show f214e70`, scratch copy of `src`): `2 failed, 2 passed` (the F1 test, and 1 of the 3 F2 (cap, seed) cases; for the other two the old code happened to choose the same sample). Mutants (scratch copy, about 2 MB each): `partial_drops_folder_tags` killed (6 failed), `absent_keeps_folder_tags` killed (5), `resume_budget_minus_sent` killed (3), `resume_ignores_cap_left` killed (3): 4/4.

**Sweep F1** (every `keep_flagged` branch of `decision/policy.py`, its outcome and whether the own folder tags survive):

| Branch | Outcome under `keep_flagged` | Own folder tags |
|---|---|---|
| filter / single-signal doubt (`_flagged(doubt, rest)`) | the concept rules' outcome + `uncertain` | as the rules give them (kept doubt in `rest` uses the rows below) |
| unrouted, no route | `keep`, `()` | none: S8 has no own concept for the file (no route names it) |
| `general_only` naming its concept | `keep`, folder tags | kept |
| `folder_review` (`_flagged(unhealthy, _route_rules)`) | the rules' outcome + `FOLDER_UNHEALTHY` | as the rules give them |
| partial with a verified subset + weak candidate | `keep`, verified subset + strong retags | the verified subset (the old evidence rule) |
| fallthrough, own `uncertain` | `keep`, folder tags + strong retags | kept |
| fallthrough, own `partial`, no verified keyword | `keep`, folder tags + strong retags | kept (F1 fix) |
| fallthrough, own `absent` with weak/unadjudicated candidates | `keep`, strong retags only | none: two signals said absent (as `no_match`) |
| fallthrough, no own concept | `keep`, strong retags only | none to keep |

**Sweep F2** (selections that depend on how many runs an export took): the monitoring choice (fixed); stratum order (`choose(covered)` no longer used by the export, so the order is fixed); batch numbering and composition (`number = max(held) + 1`, items cut by `review.batch_size`), and through it `cross_family_sampled(seed, run, number)`: an interrupted export numbers and cuts the remaining items differently, so which items share a batch and which batches get the cross-family check depend on the crash point. That is the pre-T-NOREVIEW behaviour for `pending` items too; not changed here (Noticed, not done).

**Noticed, not done:** F4 (the judge can infer a monitoring item from the queue reason or reason mix; documented in `monitor.py`); batch numbering and cross-family selection depend on the crash point (above).

4. Class sets (`test_slot.py`, `-n 2`, base temp under `.tmp/tnorev/`): tests/decision, tests/review, tests/export, `test_s5_filters`, `test_keyword_review`, `test_silver`, `test_curate_fup3`, `test_curate_modes`: `999 passed, 3 skipped in 484.91s` (the skips are platform guards: POSIX-only process tests and symlink creation). tests/apply + the 6 profile importer files: `370 passed, 1 skipped in 681.68s`. Format-only edits followed (two test files, plus one `list[str]` annotation and a docstring placement), so the two files ran again: `31 passed in 316.92s`.
5. Lint, final bytes: `ruff check src tests` -> `All checks passed!`; `ruff format --check src tests` -> `644 files already formatted`; `mypy` -> `Success: no issues found in 556 source files`; `mypy --platform linux` -> `Success: no issues found in 556 source files`. (The first pass found 2 unformatted test files and `Need type annotation for "written"`; both fixed. The first rerun was stopped at its background time limit inside `mypy --platform linux` and run again on its own.)

**not_run:** configs sweep, key-effect and digest pins (no config key, salt, layout or hash moved in this round); `test_evidence_hash_scopes`, `test_json_depth` (absent from the repository); full suite (forbidden in worktrees).

**Configuration audit delta:** no new key; F1 reads `decision.uncertain_action.uncertain_concept` (existing row; the new test covers `review` and `keep_flagged`); F2 reads `review.monitor_sample_max` and `review.monitor_sample_seed` (existing rows; the new test overrides them to (3,0), (5,9), (6,4)). No retained literal added.

- **Current status:** F1-F3 fixed with tests; class sets, ruff, format and both mypy passes are clean; not committed.
- **What was already done:** the fixes, fails-before (2 failed before the fix), 4/4 mutants killed, the F1 and F2 sweeps, the docs for F3.
- **What the next agent must do:** re-review the delta only (`policy.py` fallthrough, the `review/export.py` monitor block, the `monitor.py` docstring, the two test files, S8/S9/contracts/implementation-notes wording); the PM commits; F4 and the batch-numbering crash-point dependence go to the backlog.
- **What must not be repeated:** the class sets and lint on these bytes; the mutants (`.tmp/tnorev/fix1_checks.py`).

## Review 2 (delta)

**Step 0 (read-only role):** unknowns: whether F1 leaves `absent` untouched; whether resume equals one uninterrupted export for other caps, batch sizes and several crashes. Plan: read `git diff f214e70 5fc8379`, check the builder's F1 sweep against `_route_rules`/`_concept`, probe F2 with my own harness, 2 mutants, docs against `decision/run.py` and `export/report.py`. Finish line: brief checks 1-4 answered with evidence.

**Checks run** (`test_slot.py -n 1`, base temp `.tmp/rr2/bt`): `tests/decision/test_s8_keep_flagged.py` + `tests/review/test_rvw_monitor.py`: 33 passed together with my probe (first run; the probe's batch size 3 exceeded the contact-sheet grid, fixed to 2 and rerun alone: 3 passed). Probe `.tmp/rr2/probe_rr2.py` (14 bulk files, (cap, seed, batch_size) = (4,3,2), (7,1,2), (5,11,1); the export killed in `_put_table` after 1, 2 | 1,1 | 1,2 | 2,1,1 | 0,3 writes, then finished): each run's monitoring set equals the uninterrupted set, no (occurrence, content) item appears in two batches, size <= cap; a rerun at the cap sends 0; a lowered cap (cap-2, earlier items above it) sends 0 and the sample is unchanged.
**Mutants** (scratch `src` copies, `-o pythonpath=<copy>`): M1 `keep_own = own` for every state: killed (2 failed: the F1 test and the sweep test). M2 the earlier monitoring items not re-added to the pool: killed (`[5-9]`, `[6-4]` failed; `[3-0]` passes, as the builder noted; `test_review_mode_sends_the_queue_as_before...` also failed in the copy, which I did not diagnose: a copy artifact or a coupling, not a verdict on the delta). My first run of M1 lacked the pytest `pythonpath` option, so it ran the real `src` and "survived": my harness error, rerun fixed. Disk written: about 0.01 GB; `bt` and the scratch copies deleted (`mut.py` and `probe_rr2.py` kept).

**Findings**
- F1: no defect. `keep_own = own if state in (UNCERTAIN, PARTIAL)`: the fallthrough is reached with own `ABSENT`, `PARTIAL` with no verified keyword, `UNCERTAIN` or no own concept; `absent` and `own is None` still give no folder tags. The other branches match the builder's sweep (re-read `_concept`/`_route_rules`). P3 (not a defect of this task): the `state in (ABSENT, PARTIAL)` strong-retag branch above it drops the partial own tags in both modes (a retag replaces a partial concept: old behaviour).
- F2: no defect. After a crash the pool equals the whole pool (only chosen items were written), so the same candidates and keys give the same `choose()`; `fresh[:cap - len(earlier)]` keeps the cap (0 when earlier >= cap).
- F3: no defect. `decision/run.py:420` and `export/report.py:136` use (review + kept `uncertain`) / all occurrences; S8, S9, contracts and the example profile say the same. P3 (pre-existing, out of scope): `docs/implementation-notes.md:582` and `fit/dedup.py` use `review_budget_fraction` as a clean false-flag share for a fit rule.
- Builder's note (batch numbering and the cross-family check depend on the crash point): not a defect of this task (P3, backlog). It predates T-NOREVIEW for `pending` items, and no sample item is lost or duplicated by it; R-031's equal-sample guarantee needs only the set of monitoring items.

**Verdict: PASS** (no P0-P2).

## AUTO PROGRESS [tnorev] 2026-11-17T15:32:21+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (.):
  - `## tnorev`
  - `M contracts/README.md`
  - `M docs/implementation-notes.md`
  - `M docs/stages/S8-policy.md`
  - `M docs/stages/S9-export.md`
  - `M src/curation/decision/policy.py`
  - `M src/curation/review/export.py`
  - `M src/curation/review/monitor.py`
  - `M tasks/active/T-NOREVIEW.md`
  - `M tests/decision/test_s8_keep_flagged.py`
  - `M tests/review/test_rvw_monitor.py`
- last changed files: `tasks/active/T-NOREVIEW.md`; `tests/review/test_rvw_monitor.py`; `.tmp/tnorev/fix1_checks.py`; `tests/decision/test_s8_keep_flagged.py`; `docs/stages/S8-policy.md`; `docs/implementation-notes.md`; `contracts/README.md`; `docs/stages/S9-export.md`; `src/curation/review/monitor.py`; `src/curation/review/export.py`
- last assistant text: Writing the sweep results and the remaining fix-round notes into the task file while these run.
