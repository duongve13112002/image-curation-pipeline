# T-AIMETA: exif_software presence must not reject

Kind: code (fix). R-IDs: R-035, R-001, R-003, R-002, R-036. Brief: `.tmp/pm-state/briefs/T-AIMETA.md` (canonical checkout). Source finding: `tasks/active/T-EXIFSCOUT.md`.

## Step 0

**Unknowns:** S1 detects presence, not verified meaning; C2PA, XMP and PNG keys may describe other content. R-001 requires two independent signals for rejection, conflicting with the requested single C2PA rejection. S5 merges by flag and S8 discards levels. Cached stages and schema pins could conceal changes. N053 is an assumption, not proof.

**Ranked questions:**
1. Should presence-only C2PA/XMP/PNG reject alone despite R-001? Recommend flag/review until generation is verified and an independent signal agrees; this conflicts with the requested C2PA regression.
2. Should general S8 single-soft-reject behavior be fixed here? Recommend a separately scoped design: `decision/policy.py:192-194` accepts any single reject, and defining independent signals needs a product decision.
3. Should mark reasons appear on flagged-but-kept images? Recommend distinct manifest flags and reasons for outcomes, as current policy does; confirm if reasons must also record non-acting flags.

**Plan:** (1) Resolve rule conflict, establish mark semantics, finish generic consumer and silver trace. (2) Implement exact action map and distinct mark flags/reasons; regenerate schemas and update profiles/docs, without touching fitted evidence. (3) Run requested test sets, importers, property tests and 3–8 scratch mutants through the limiter; audit configuration. Finish when software-only does not reject, stronger marks follow the decided policy, identity survives export, and tests pass.

### Class sweep (preliminary; complete consumer trace before code)

| Filter / consumer | Location | Finding |
|---|---|---|
| ai_metadata | `src/curation/flags/filters.py:255-260`, `src/curation/decode/features.py:233-255` | Defect: six presence marks share one action; proof for stronger marks is unverified. |
| min_side, aspect, file_bytes | `filters.py:105-125,364-383` | Each has one threshold/action; merge uses the strongest action and loses individual reason identity; single soft reject possible. |
| blur, compression | `filters.py:128-153` | One threshold band/action each; blur requires listed signals, compression one signal; single-signal reject possible. |
| watermark | `filters.py:156-171` | Three strengths have separate actions; no shared-action defect; a configured reject acts alone. |
| text_heavy | `filters.py:175-186` | One threshold band/action; screenshot has no signal; single-signal reject possible. |
| nsfw | `filters.py:189-235` | Separate target actions and uncertain path; one-model reject capped only when configured. |
| ai_detected, aesthetic, possible_dup | `filters.py:35-39,283-301,306-315` | First two have no model; possible_dup has one band/action and two bounds; no mixed-mark action found. |
| S8 / manifest | `src/curation/decision/bind.py:41`, `policy.py:32-40,185-197`; `src/curation/profile/enums.py:20,48` | Bind discards level, generic AI_METADATA reason; a lone reject rejects. Generated decision/manifest schemas need updated enums. |
| review / fit / silver | `src/curation/review/export.py:375-376`; `src/curation/fit/soft_settings.py:39,123`, `soft.py:217` | Review copies decision reasons; soft fit reads action settings. No explicit ai_metadata reader found in searched runtime directories; finish generic and silver trace. |
| input / docs | `src/curation/flags/inputs.py:213`, `settings.py:52`; `docs/stages/S1-features.md:15`, `S5-soft-flags.md:24`; `contracts/README.md:135` | Inputs retain marks; settings and docs describe a merged flag. |

**Design:** `filters.ai_metadata.actions` has exactly `png_parameters`, `png_prompt`, `png_workflow`, `exif_software`, `xmp_digital_source_type`, `c2pa`, values `flag|review|reject`; refuse missing and unknown keys in loader, settings and generated schema. Example Software action is `flag`; other defaults depend on question 1. One distinct flag and uppercase reason per mark, e.g. `ai_metadata_exif_software` / `AI_METADATA_EXIF_SOFTWARE`; preserve simultaneous marks and their actions. The 74 no longer reject due to Software; their final outcome depends on other policy and cluster decisions and requires a rerun. No name lists.

**Pre-mortem:** (1) merge erases a strong action: mixed-mark end-to-end test verifies both flags/actions; (2) validator maps a mark incorrectly: per-mark override plus refusal and Hypothesis tests; (3) Software still rejects via legacy mapping or stale shards: image-to-S5-to-S8 regression and hash invalidation test. C2PA rejection test depends on question 1.

## Task brief

- **Role / status:** implementer; build complete, review pending. Model and effort not explicitly set.
- **Goal / done / scope:** per-mark actions and reasons, validation, affected consumers, profile, tests and docs; check the plan above.
- **Constraints:** no GPU, model, provider, paid call, network, Git writes, secrets, fitted file or evidence changes. Use specified worktree test limiter and pre-created task temp; no installs.
- **Must not repeat:** scout hashing and visual sample; no editor/generator name list.
- **Ignored evidence:** scout scratch is informational; no fitted file or data modified.
- **Budget:** Step 0 about 20 calls and 25 minutes; reply under 20 lines and stop before code.

### Research required before code

Verify C2PA, DigitalSourceType and PNG semantics against primary sources and installed parser behavior, recording evidence/class. Trace S5, S8, manifest, review, fit, silver and cache hashes. N053 is an assumption. Resolve rejection semantics before choosing defaults.

### Configuration impact

`filters.ai_metadata.actions` changes from one action to six required per-mark values, validated by `src/curation/profile/model.py`, `flags/settings.py` and generated `contracts/schemas/profile.v0.schema.json`; example source `configs/curation.example.yaml`. Check dev profiles and overlays for explicit overrides. Every value needs non-default behavior and missing/unknown/invalid refusal tests. Flag/reason vocabulary is protocol-bound. Verify stage hashes/resume and evidence scopes; fitted values/evidence stay untouched. No model, provider, endpoint, device, resource, concurrency, inference, timeout, path or lifecycle setting changes planned.

## Completion report

**Work completed:** Added six required per-mark actions, S5 rows and S8 reasons, generated schemas, example defaults and affected documentation. R-035, R-001, R-003, R-002, R-036.

**Result and evidence:** All pytest commands used the worktree `tools/agent-workflow/test_slot.py`, main checkout interpreter, mandated environment and `--basetemp` under `.tmp/T-AIMETA/bt`. `pytest -q -x tests/flags tests/decision tests/profile/test_schema_export.py`: 869 passed then enum-doc failure, fixed; full `pytest -q -x -n 2 tests/profile`: 1886 passed, 2 skipped; config/fit/export/CLI/VLM importer selection: 821 passed; additional config sweep and evidence tests: 475 passed, 1 skipped; final metadata-focused selection: 20 passed; extended image-to-S8 case: 1 passed. The CV evidence/depth checks run were `tests/fit/test_fit_cv_evidence.py`; evidence binding run was `tests/fit/test_t020b_fitted_binding.py`; named `test_evidence_hash_scopes` / `test_json_depth` do not exist here. Initial combined suite was interrupted near 90% after no output, with an undiagnosed failure; do not count it as passed. First focused failure was fixed by listing enums in contracts.

**Mutation evidence:** Three mutants on `.tmp/T-AIMETA/mutant` killed: forced reject by `test_metadata_marks_from_images_follow_actions`; merged flags by `test_metadata_actions_are_independent_per_mark`; generic reason by `test_metadata_mark_reasons_preserve_identity_and_action`. Each ran via the limiter. Ruff output: `All checks passed!`; format output: `22 files already formatted`.

**Important changes and reasons:** PM decisions pending user review: software presence flags; other five marks review by default; configured actions remain explicit. S5 code version increased to invalidate old stage output. `not_run`: GPU/model tests forbidden; full original combined command did not finish. The fitted file and evidence were not edited. Independent fresh-agent review remains for PM.

**Problems, risks and remaining work:** S8 single soft reject is out of scope (Noticed, not done). `Remove-Item` on the verified scratch mutant directory was rejected by policy; no retry, so `.tmp/T-AIMETA/mutant` and test temp remain for PM cleanup. The denied `.secrets/README.md` deletion was pre-existing; untouched. A generic `git diff --stat` encountered a permission denial there; no retry or contents read. No Git writes.

Build progress: traced S5 merge, S8 binding, export enums, review copying, soft fit targets and silver sources; S5 hash includes settings and code version. Implemented per-mark rows and actions; next regenerate schemas and test.
Build progress: regenerated three schemas, documented PM defaults, added property and per-mark policy tests. Initial flags/decision/profile run is in progress; next inspect results and complete image and hash regressions.
Build progress: added real synthetic EXIF/JPEG and C2PA/PNG inputs, independent action and S8 reason tests; initial ruff check passes after correcting misplaced assertions. Test suite still running; next verify new tests and hashes.
Build progress: image test now reads actual example profile, all six action overrides have behavioral cases, and action hash coverage was added. Direct importer sweep found additional CLI, export, fit and VLM tests; run them after the current suite.
Build progress: initial combined suite has passed 80% with one failure so far; waiting for its full diagnostic before fixing and rerunning affected cases.
Build progress: initial suite stalled without output near 90% and was interrupted, with one undiagnosed failure. A focused run reached 869 passed then exposed missing literal enum documentation, fixed in contracts; expanded targeted checks now running. Scratch source copy prepared for mutants.
Build progress: expanded targeted checks passed 821. Three scratch mutants (forced reject, merged flags, generic reason) were killed by the corresponding image, mixed-mark and S8 tests; final focused tests are running.
Build progress: focused tests 20 passed; additional config/fit/export/router/VLM tests 475 passed, 1 skipped. Ruff reports `All checks passed!` and `22 files already formatted`. Scratch mutant removal was blocked by policy; no retry. Full profile suite now running separately.
Build progress: extended synthetic image regression through S8 for keep/review/override-reject; this last test edit awaits execution after full profile suite releases the required base temp.

Recall build indexed 178; search `ai metadata independent signals C2PA` returned no hits. `rg` unavailable; used read-only PowerShell searches. One broad search was blocked by the command guard; no retry of that denied action.

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Mark semantics | `src/curation/decode/features.py:21-29,233-255` | raw | Presence checks only | source-verified |
| External proof | `docs/note/N053-ai-generation-metadata.md` | raw | Secondary snippet; explicitly assumption | documented |
| Decisions | `src/curation/decision/bind.py:41`, `policy.py:185-197` | raw | Level discarded; any reject immediately rejects | source-verified |

### Configuration audit

| Operational behavior | Validated path | Validation | Example | Override and refusal tests | Literal class |
|---|---|---|---|---|---|
| PNG parameters action | `filters.ai_metadata.actions.png_parameters` | required enum, exact keys | review | `test_each_metadata_action_override_controls_its_mark`, `test_metadata_action_map_accepts_exact_marks_and_refuses_missing_unknown_and_invalid` | configurable |
| PNG prompt action | `filters.ai_metadata.actions.png_prompt` | same | review | same two tests | configurable |
| PNG workflow action | `filters.ai_metadata.actions.png_workflow` | same | review | same two tests | configurable |
| EXIF Software action | `filters.ai_metadata.actions.exif_software` | same | flag | same two tests; `test_metadata_marks_from_images_follow_actions` | configurable |
| XMP DigitalSourceType action | `filters.ai_metadata.actions.xmp_digital_source_type` | same | review | same two tests | configurable |
| C2PA action | `filters.ai_metadata.actions.c2pa` | same | review | same two tests; `test_metadata_actions_are_independent_per_mark` | configurable |
| Mark names, flag and reason vocabulary; presence signal value | schema / S1 contract | exact known names | S1 docs / enums | image, mixed-mark and S8 reason tests | protocol-bound |
| S5 version | internal hash | version changes when rule changes | n/a | `test_s5_every_key_flags_reads_changes_its_stage_hash` | protocol-bound |

The named tests passed in the 20-case focused run; row coverage is complete for this change. End-to-end manifest export from real image bytes is not yet covered by one test.

## Handoff

- **Current status:** REVIEWING; implementation and scoped checks complete, independent review and scratch cleanup remain.
- **What was already done:** per-mark actions, reason codes, schemas, docs, audit, tests and three killed mutants as above.
- **What the next agent must do:** review changes and audit; PM removes denied scratch and handles the pre-existing deleted file without asking this worker to read it.
- **What must not be repeated:** do not re-hash or re-view scout gold evidence; do not claim presence proves generation or repeat checks on unchanged bytes.

## Worker completion

- [x] **Changes:** Per-mark actions, distinct flags and reasons, schema generation, profile, tests and documentation as above.
- [x] **Checks:** Full profile 1886 passed, 2 skipped; scoped suites and three killed mutants as above; ruff and format clean. Initial combined run interrupted.
- [x] **Cleanup:** No started process remains. Removal of scratch mutant directory was denied by policy; scratch and base temp remain.
- [x] **Remaining:** Independent review, PM cleanup of scratch, and the separately scoped S8 single-soft-reject issue.

## Review (Claude)

Verdict: **PASS** (no P0-P2). Delta `4007a26..9b715eb`, read in full (src, configs, docs, contracts, tests). 3 probes (one scratch test file, 4 cases) under `.tmp/T-AIMETA-rv/probe/`, run through the limiter: 4 passed. No reviewer mutants run (probes used the budget); the implementer's 3 mutants are not re-verified.

**Probes**
1. Old `actions: {ai_metadata: reject}`: the S5 loader raises `FlagsConfigError: filters.ai_metadata.actions.png_parameters is missing`; the profile loader reports `unknown_key ai_metadata` plus six `missing_key` problems with file and line. Refused, clear.
2. One image with `exif_software` and `c2pa`, example action map: two rows (`ai_metadata_exif_software` flag, `ai_metadata_c2pa` review); S8 gives `review`, reasons `("AI_METADATA_C2PA",)`; Software alone gives `keep`. Never reject.
3. `flags_hash` differs when exactly one per-mark action changes, for all six marks (the committed hash test covers only `c2pa`). `CODE_VERSION` is also bumped to `flags.v3`.
4. Schema drift: `export.drift(SCHEMAS) == []` is asserted by `test_generated_schema_files_have_no_drift_and_are_valid` (generator vs committed; in the PM's run). Not re-run.

**Named coverage:** stage hash scope = `test_s5_every_key_flags_reads_changes_its_stage_hash` and `test_s5_a_profile_change_reruns_only_the_stage_that_reads_it`; JSON depth = `tests/fit/test_fit_cv_evidence.py` (record size and depth). The changed fields enter no evidence JSON or fitted file, so no gap.

**Configuration audit:** six rows verified (required, exact keys, example values, override test per mark, Hypothesis refusal test); vocabulary rows protocol-bound; no leftover single-action reader (grep of src, tools, configs, contracts). Docs, contracts README, schemas and enums agree.

**Findings**
- F1 P3 `configs/curation.example.yaml:427`: unlike its neighbours the line has no comment (presence only; why only `exif_software` is `flag`; a configured `reject` acts alone in S8). Fix: add it.
- F2 P3 `docs/implementation-notes.md:491`: heading is H1; every other entry is H2 with date and R-IDs, and the entry omits rejected alternatives (all-`reject` for one mark; one merged flag). Fix: `## T-AIMETA: ...` with date, R-IDs, alternatives.
- F3 P3 `tests/flags/test_s5_stage.py:197`: the hash-scope parametrization covers `c2pa` only; the other five marks are covered only by this review's probe. Fix: parametrize all six marks.

**PM decisions judged:** per-mark defaults (Software `flag`, five `review`) fit R-001/R-003 and the scout (74 of 936): acceptable. Leaving the S8 single-soft-reject rule out is right: a configured `reject` is the user's explicit choice, the example ships none for these marks, and the general rule needs a product decision. Cost to note: five `review` marks can add queue load; measure on the next run.

## Review (Gemini)

Gemini 3.8 Flash (high), read only, delta `4007a26..9b715eb`: PASS, no P0-P2 findings. It traced mark identity through S1, the S5 merge, S8 bind and policy, the enums and the three generated schemas; the refusal of missing, unknown and legacy keys; the S5 stage hash (`flags.v3`, action map hashed); and the docs.

## PM acceptance

The PM reran `tests/flags tests/decision tests/profile tests/fit tests/export tests/vlm tests/cli tests/stages tests/review` on `9b715eb` outside the sandbox: 4403 passed, 7 skipped. Merged into main as `8027edb`. The three Claude P3 findings stay open in `tasks/STATUS.md`.
