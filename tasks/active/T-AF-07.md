# Agent Task and Configuration Audit Template

## Fix round 1

Step 0 approved; implementation command given. Must-fix: all five requested findings, including the explicit P3 tests. Plan: (1) repair S2 adoption and error translation; (2) cover adoption, load race and path guard; (3) run scratch mutants, static checks and one final slot selection; (4) report. No unresolved product choices.

### Configuration impact
`runtime.adopt_stale_config` is already validated in the runtime profile and examples; `GpuPassSettings` carries it to `adoption_of`. This fix honors that existing value without new settings, models, paths, resource or lifecycle choices. Digest and path refusals are safety-bound.

### Research evidence
| Question | Source | Finding | Class |
|---|---|---|---|
| S2 adoption | `src/curation/gpu_pass/reader.py:24`, `adopt.py` | `is_current` checks exact hash or permitted config-only change; digest separately checked | source-verified |
| Reproduction | `.tmp/af07rb/test_probe.py` | Real S2 reader accepts adopted shard while head rejected it | source-verified |
| Projection errors | `src/curation/decode/digest.py` | `IndexStale` and `StorageError` report missing or changed decode input | source-verified |

Progress: sources and existing configuration gate inspected; implementation and tests in progress.
Progress: adoption and error translation implemented; four focused regressions added. First mutation attempt hit the Windows path-length guard before the target assertion; the adoption test now uses the existing short-root fixture.
Progress: scratch mutations for S2 adoption, post-load digest and escaped path each fail their respective test with the scratch import origin asserted; static and final selection next.

### Class sweep (fix round 1)
| Site | Result |
|---|---|
| `aesthetic/head.py:embedding_states` | S2 equality was defective; now `is_current` with S2 adoption and separate digest/attempt checks. |
| `aesthetic/vlm.py:read_answers` | `stage_hash != LAYOUT` checks immutable answer schema layout, not profile currency; answer keys bind request identity. |
| `aesthetic/vlm.py:answer_states`, `aesthetic/head.py:digest_parts`, `aesthetic/column.py` | Read or bind committed identity, do not re-derive stage currency by equality. |
| `dedup/groups.py:group_cosine_reader` | Exact center hash and input digest match the producer `dedup/run.py:_current`; dedup center does not implement stale-config adoption. |
| Other `aesthetic/` readers | No other stage-hash equality check; feeder receives committed decisions from its caller. |

### Configuration audit
| Operational behavior | Validated configuration | Profile | Override and refusal evidence | Literal class |
|---|---|---|---|---|
| S2 stale-config adoption | `runtime.adopt_stale_config`, `profile/adopt.py` and `GpuPassSettings`; missing list is explicitly optional | Existing example profiles | `test_adopted_s2_shards_and_unlisted_stale_refusal` tests listed acceptance and unlisted refusal; `test_probe.py` independently confirms reader parity | configurable |
| Decode identity | Decode attempt and S2 input digest, existing stage contract | Existing profiles | `test_stale` tests changed attempt/input and stage; `test_projection_storage_error_is_actionable` tests failure translation | artifact-bound / safety-bound |
| Input path containment | `input.sources`, storage input-view validation | Existing profiles | `test_storage_original_path_and_non_file_reader`; `test_image_path_refuses_escape` | configurable / safety-bound |
| Dedup center identity | `DedupSettings`, committed stage hash and `StorageInputs.digest` | Existing profiles | `test_input_digest_changes_during_load`, `test_foreign_center_stage_is_refused_before_loading`, `test_changed_s2_generation_is_refused` | artifact-bound / safety-bound |

### Fix-round completion report
- Work: `head.py` adopts valid S2 shards and translates decode projection failures; four test files cover both acceptance/refusal, the projection error, load-time race and escape guard, and remove the unused fixture.
- Unit / mock-contract evidence: final slot command was the 30 named test paths in the prior final selection plus `.tmp/af07rb/test_probe.py`, using the exact slot/pytest options specified in this brief; **395 passed in 493.12s**. These CPU doubles are not live model evidence.
- Scratch mutations: **3/3 killed**, each plugin-asserted scratch import origin: exact S2 hash instead of adoption (`test_adopted_s2_shards_and_unlisted_stale_refusal`); removed post-load digest recheck (`test_input_digest_changes_during_load`); removed path guard (`test_image_path_refuses_escape`). First attempt at the S2 mutant was invalid due to a Windows long path; the short fixture fixed it before the counted run. The first digest attempt used a zero-row test table and was not counted; it was fixed before the counted run.
- Static checks: mypy default and `--platform linux` on the six changed runtime files: each `Success: no issues found in 6 source files`. Ruff `check` on all 14 changed Python files: `All checks passed!`; `format --check`: `14 files already formatted`.
- Explicitly running strict mypy on the four changed test files produced **47 errors in 4 files**, including existing untyped fixtures and test-double types; these test paths are not in the repository's configured mypy file set. Therefore the literal all-changed-files mypy done check is **not met**; no suppression was added. Linux strict test-file mypy was not run after this failure.
- `not_run`: PM-owned config sweep and digest-pin suites; GPU, network, downloads, paid calls, live object-store tests and apply execution (outside brief). No commit.
- **Current status:** BLOCKED on the requested all-changed-files strict mypy check; functional and test checks passed.
- **What was already done:** fixes, class sweep, 395 tests, three scratch mutants, runtime mypy and Ruff checks above.
- **What the next agent must do:** resolve or explicitly scope the strict typing requirement for the four test files; then repeat static checks and the final selection on any changed test bytes. PM runs reserved config and digest suites.
- **What must not be repeated:** do not count the two invalid mutation attempts; do not infer live model or object-store evidence from CPU doubles.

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

## Handoff

- **Current status:**
- **What was already done:**
- **What the next agent must do:**
- **What must not be repeated:**



## T-AF-07 approved Step 0

R-002, R-005, R-030, R-031; decisions 671, 672, 675, 685, 686. Code implementation authorized; no commit, network, paid calls, GPU, downloads or object-store smoke.

Unknowns and failure modes: source identity may change between checks and reads; stage-hash and generation must be checked independently; file_url cannot safely name a file unless the server path and verified bytes coincide. Storage exceptions differ from OS exceptions. Existing tests use synthetic identities and may need valid fixture data.
Questions: none blocking; use current producer readers and fail closed when identity cannot be established.
Plan: (1) inventory readers and complete this gate; (2) copy six reproductions and implement fixes; (3) run targeted tests, mutants and static checks; (4) complete audit and handoff.

Root causes: F-002 no hash verification before submission; F-014 no image_path; F-070 ObjectNotFound is not OSError; F-037 no validation of S2 inputs or stage identity; F-035 compares content IDs but not center input digest or stage hash; F-092 stale module description.
All are must-fix for this brief, including the explicitly requested documentation reproduction.

### Class sweep (initial; line numbers before changes)

| Site | Defect / identity |
|---|---|
| aesthetic/vlm_stage.py:90 decision_items | reads caller-provided committed S8 states; caller must provide current states |
| aesthetic/vlm_stage.py:115 _requests | F-002/F-014/F-070: original lacks hash check, server path, storage missing handling |
| aesthetic/head.py:169 embedding_states | F-037: current S2 stage hash and upstream projection unchecked |
| aesthetic/head.py:191 read_scores | relies on embedding_states; file/model checked but freshness absent |
| aesthetic/column.py:27 digest_inputs | binds head state metadata; relies on embedding_states for freshness |
| aesthetic/column.py:37 column_scores | uses same reader; VLM answers keyed by content and identity |
| aesthetic/vlm.py:264 answer_states / read_answers | checks layout and answer keys; answer generation included in export digest |
| dedup/groups.py:38 group_cosine_reader | F-035: center digest and stage hash unchecked |
| dedup/corpus.py:78 StorageInputs.digest | producer identity via current S2 reader, projected input, attempt and stage hash |
| aesthetic/settings.py:94 from_values | F-092 description stale; fields require validation and active profile binding |

### Configuration impact (T-AF-07)
Existing settings: aesthetic.enabled/source/head.path/head.sha256/vlm.role/vlm.prompt/vlm.scores in AestheticSettings, GPU-pass model and execution configuration in GpuPassSettings, dedup settings in DedupSettings, input.sources and VLM transport configuration from active profile. Profiles: configs/curation.example.yaml, configs/curation.dev.example.yaml and overlays as applicable. No proposed new operational choice: identity and refusal are safety-bound, not user-tunable; changes to settings require an audit row and example/override/refusal tests. Other model, provider, endpoint, device, resources, timeouts and lifecycle remain governed by their existing configurations.

### Research evidence before code
| Question | Source | Finding | Class |
|---|---|---|---|
| Audit findings | tasks/active/T-AUDIT1201.md, findings and T-AF-07 | Six scoped defects and acceptance | source-verified |
| Producer identity | src/curation/gpu_pass/plan.py, reader.py; src/curation/dedup/corpus.py, run.py, stagehash.py | GPU reader checks stage and projected digest; center binds corpus digest and center_hash | source-verified |
| File path and storage | src/curation/vlm/types.py, client.py; src/curation/storage/errors.py | file_url requires a server path; missing objects raise ObjectNotFound | source-verified |
| Dedup contract | docs/stages/S4-dedup.md | Group reader must refuse changed corpus | documented |

## Steps
- Step 0: approved by brief; audit and primary source inspection started.
- Next: bind identities and copy reproductions, after completing the gate.
- Step 1: copied all six reproductions; F-002 original bytes now checked against the decode SHA-256 identity, and F-070 handles storage's ObjectNotFound.
- Step 2: dedup center checks the current input digest and center stage hash before loading and rechecks the digest afterward; F-092 description corrected. Targeted test command queued.
- Whole-repository mypy and mypy --platform linux: each reported `Success: no issues found in 762 source files` on the current bytes.
- Ruff check on changed Python files failed: four import errors in the copied F-070 and F-035 reproductions; fixture cleanup required after the queued test exits.

### Configuration audit (work in progress)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Original content identity | Decode content_id | SHA-256 comparison, mismatch refused | Existing decode contract | F-002 reproduction; positive test pending | safety-bound |
| Missing original | storage backend | ObjectNotFound and OSError become unreadable | Existing profile backend | F-070 reproduction pending | protocol-bound |
| Dedup center input and stage | DedupSettings and StorageInputs | stage hash and digest equality | Existing profiles | F-035 reproduction pending; current test pending | safety-bound |

### Limits and options under review

- F-014: an absolute original path can change after the content check and a remote server might see different bytes. Passing the path alone cannot establish identity. A safe implementation needs a server-visible immutable copy with an owned lifecycle, or a supported byte transport; verify the existing transport contract before selecting.
- F-037: S9 supplies decision states, while the active GPU settings are not passed to the head reader. Flow the active producer identity to the reader, and compare its current decode projection and stage hash before binding the output.

## Partial handoff (not complete)

- **Current status:** IMPLEMENTING; the done check is not met. No commit.
- **What was already done:** six reproductions copied; original-byte identity and missing-object checks, dedup center digest/stage checks and settings description changed. Import origin asserted as this worktree's `src/curation/__init__.py`.
- **What the next agent must do:** implement F-014 and F-037 end to end; fix the synthetic content identity fixtures; add positive and refusal tests for each branch, class sweep and full audit; format and rerun final-byte checks; perform 3–8 scratch mutants and record outcomes. Reassess file_url against the verified original byte race.
- **What must not be repeated:** do not treat an absolute path as proof of server-side image bytes; do not claim passing tests based on type checking or fixture doubles; object-store smoke requires user authorization.
- **Test command:** `python -B tools/agent-workflow/test_slot.py -- python -m pytest tests/aesthetic/test_original_content_identity.py tests/aesthetic/test_original_file_url_path.py tests/aesthetic/test_original_missing.py tests/aesthetic/test_embedding_freshness.py tests/aesthetic/test_settings_description.py tests/dedup/test_group_input_freshness.py tests/dedup/test_group_cosines.py tests/aesthetic/test_aesgate_stop.py tests/aesthetic/test_aesthetic_sources_e2e.py -q --tb=line -p no:cacheprovider --basetemp=.tmp/pmb/af07` (both interpreters were the project .venv). Result: 26 passed, 9 failed. The F-014 and F-037 reproductions failed; seven existing tests used synthetic IDs inconsistent with their image bytes. Four remaining reproductions passed. Tests used doubles; no live model evidence.
- **Ruff:** changed-file `ruff check`: `All checks passed!`; `ruff format --check`: `7 files would be reformatted, 2 files already formatted`. Whole-repository Ruff, final-byte mypy, full importing selection, mutants and configuration audit completion: `not_run` or incomplete. Object-store smoke: `not_run`, user authorization required. No GPU, provider, network or paid calls.
- **Risks:** changed runtime code is unreviewed and the targeted test set is red; do not integrate. The original verification raises an error on mismatch. File URL can still reopen changed bytes and producer stage identity remains unchecked in the head.

## Worker completion

- [x] **Changes:** Fix round 1 honors S2 stale-config adoption, wraps projection errors, tests the post-load digest and path guard, and removes an unused fixture; class sweep and audit are recorded above.
- [x] **Checks:** 395 passed, including the reviewer probe; 3/3 valid scratch mutants killed; six runtime files pass mypy on Windows and Linux; Ruff passed on 14 Python files. Strict mypy on four changed test files reported 47 errors.
- [x] **Cleanup:** Owned test and checker processes exited; mutation source and plugin files removed. Owned pytest base temps remain under `.tmp/pmb/` and `.tmp/af07fix/`; no commit was made.
- [x] **Remaining:** Resolve strict test-file mypy errors and rerun checks on any changed bytes; PM owns configuration and digest-pin suites. Live object-store smoke was not authorized.

## Turn 2

Step 0 approved. Must-fix: F-014 original path, F-037 S2 hash and decode projection, and fixtures that violate content identity. Unknowns: existing path resolution and current GPU-pass adoption semantics must be preserved; object storage has no local path. Plan: (1) flow the current S2 settings and original local path, (2) repair fixtures and add branch tests, (3) run bounded test selection, static checks and scratch mutants, (4) complete audit and handoff. No questions block this plan.

PM decision pending user review: pass the absolute original path for `file_url`, without copying or new transport. Residual: the server may reopen changed or different bytes after the client verifies the original; `src/curation/vlm/types.py:42` and `src/curation/vlm/adapters/openai_compatible.py:133` describe the path-based transport. Follow-up: investigate a server-visible immutable verified asset contract.

Turn 2 progress: path is resolved only for local originals after the storage reader's containment check; object-store paths stay absent. Head reader now checks active S2 hash and current decode projection, and the profile loader carries GPU settings. Reproduction fixtures are being repaired to use actual SHA-256 identities; next run the targeted set and resolve regressions.

Turn 2 interim: 98 passed in 90.99 seconds on the 14 selected test files; formatting was concurrently changing these files so this is not a final-byte check. Synthetic S8 IDs were replaced with SHA-256 identities of fixture bytes. Whole-repository mypy reported `Success: no issues found in 762 source files`; Ruff lint `All checks passed!`; format check still had six files with extra final blank lines or a line-wrap difference. Added an actual storage-reader path test after that run.

Configuration audit: no new profile values. Original input path derives from validated `input.sources` and the selected storage backend; VLM transport remains the configured role setting. Content-id SHA-256 is protocol-bound; mismatch refusal is safety-bound. The S2 expected hash derives from active `GpuPassSettings`; its projection and committed generation are artifact identities. Dedup center uses active `DedupSettings` and `StorageInputs` identity. Refusal coverage: `test_original_content_identity.py`, `test_original_missing.py`, `test_embedding_freshness.py`, `test_group_input_freshness.py`; path behavior: `test_original_file_url_path.py`. Existing example profiles remain unchanged because no setting was added. The exact-hash policy refuses even an adopted stale S2 shard for the aesthetic head.

Class sweep remains the table above: original feeder and head embedding reader had defects; column delegates to the head reader; answer-store layout and request keys bind the answer identity; S4 center reader had the defect while `StorageInputs.digest` already verifies its producer. No extra aesthetic operational setting was introduced. S9 input digest already includes each embedding attempt, stage hash and listed file SHA-256; updated output generations therefore invalidate its resume.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override and refusal coverage | Literal class |
|---|---|---|---|---|---|
| Original source and path | `input.sources`, `storage.backend` | Existing storage input-root and containment validation; no path for object storage | Existing examples | `test_storage_original_path_and_non_file_reader`; `test_missing_image_is_unreadable` | configurable / safety-bound |
| Original bytes | Decode `content_id` | SHA-256 equality before request | Decode contract | `test_original_path_reaches_request`; `test_changed_original_is_not_submitted_under_old_identity` | protocol-bound / safety-bound |
| S2 producer | Active `GpuPassSettings` from profile | Exact stage hash and current decode projection; absent identity refused | Existing examples | `test_stale` covers matching, foreign stage and projection | configurable / artifact-bound |
| Dedup center | Active `DedupSettings` and `StorageInputs` | Center stage hash and source digest before load, source digest checked again | Existing examples | `test_changed_s2_generation_is_refused`, `test_foreign_center_stage_is_refused_before_loading`, `test_group_cosines.py` | configurable / artifact-bound |
| VLM source | `aesthetic.source` and role configuration | Existing aesthetic and VLM validation | Existing examples | Existing `test_aesthetic_column.py` and `test_aesthetic_sources_e2e.py` | configurable |

Final test selection: `tests/aesthetic/test_original_content_identity.py`, `test_original_file_url_path.py`, `test_original_missing.py`, `test_embedding_freshness.py`, `test_settings_description.py`, `test_aesgate_stop.py`, `test_aesthetic_sources_e2e.py`, `test_aesthetic_column.py`, `test_aesthetic_fix2.py`; `tests/dedup/test_group_input_freshness.py`, `test_group_cosines.py`, `test_group_guard_basis.py`; `tests/cli/test_aesgate_gate.py`, `test_curate_modes.py`, `test_t030p3_lazy_compose.py`; `tests/profile/test_aesthetic_reads.py`; `tests/apply/test_apply_adopt.py`, `test_apply_cli.py`, `test_apply_fix_round1.py`, `test_apply_run.py`; `tests/concepts/test_rootfree_chain.py`, `test_t030p3_lazy_full.py`; `tests/export/test_devprov_export.py`, `test_s9_adopt.py`, `test_s9_manifest.py`, `test_s9_settings.py`, `test_s9_stage.py`; `tests/fit/test_production_loader_guard.py`; `tests/probe/test_probe_fix3.py`; `tests/review/test_rvw_audit.py`. Slot command: project `.venv` Python `-B tools/agent-workflow/test_slot.py --` project `.venv` Python `-m pytest` the named files `-q --tb=line -p no:cacheprovider --basetemp=.tmp/pmb/af07`. Result: **388 passed in 522.54s**. Test doubles are not live evidence.

Mutation results: **3/3 killed**. Inverted identity comparison: `test_changed_original_is_not_submitted_under_old_identity` failed. Removed ObjectNotFound handling: `test_missing_image_is_unreadable` failed with ObjectNotFound. Removed original path: both `test_original_path_reaches_request` and `test_storage_original_path_and_non_file_reader` failed. Each mutated only `aesthetic/vlm_stage.py` in `.tmp/pmb/mutant_vlm_stage.py`; a pytest plugin asserted the imported module's resolved origin was that scratch file. Each used the slot limiter and project Python with `-o pythonpath=.tmp/pmb -p mutant_plugin -s` and its named test. Scratch mutation source and plugin files were removed after the runs.

Final static checks on the final Python bytes: `python -m mypy` and `python -m mypy --platform linux` each: `Success: no issues found in 762 source files`. Changed-file `python -m ruff check`: `All checks passed!`. Changed-file `python -m ruff format --check`: `14 files already formatted`.

Final finding results: F-002 verifies original SHA-256; F-014 supplies the absolute original path for local storage, with the recorded transport residual; F-070 records missing originals as unreadable; F-037 validates the S2 stage hash and decode projection; F-035 validates the dedup center stage and source identities before use and rechecks source identity after load; F-092 updates the settings description. All six reproductions passed in the 388-test command. No digest pin was changed: the profile and stage-hash formulas were not altered; export input identity already binds the current embedding generation and content.

Final handoff (supersedes the partial handoff above):
- **Current status:** IMPLEMENTED, awaiting independent review.
- **What was already done:** Runtime changes, six reproductions, 388 passing selected tests, three killed scratch mutants, final type and Ruff checks; no commit.
- **What the next agent must do:** Review the implementation and run the PM-owned config sweep and digest-pin suites; authorize and run object-store smoke separately if desired.
- **What must not be repeated:** Do not assume `file_url` proves the server read the verified bytes; do not treat CPU doubles as object-store or GPU evidence.
- **not_run:** object-store smoke (user authorization required); GPU, paid calls, downloads and web calls were outside scope. PM-owned config sweep and digest-pin suites were reserved for the PM.
- **Cleanup:** mutation source files removed; pytest base temps under `.tmp/pmb/` remain because their protected contents cannot be inspected under the no-secrets rule. No agent-owned test or checker process remains running.
- **Git status:** modified `src/curation/aesthetic/`, `src/curation/dedup/groups.py`, `src/curation/export/settings.py`, `tests/aesthetic/`; new six reproduction files and this task file. No commit.

## PM acceptance (2026-12-04)

- Reviews: agy (read-only) PASS WITH FINDINGS (2 P3) and Claude Sonnet (probes, mutants) PASS WITH FINDINGS (1 P2: S2 adoption ignored in `embedding_states`, 2 P3 test gaps). Fix round 1 (Codex) closed all; agy delta re-review PASS WITH FINDINGS (1 P3).
- PM closed the delta P3: `test_adopted_s2_shards_and_unlisted_stale_refusal` now asserts that a changed decode attempt and a changed S2 input digest are refused under the listed stage.
- Residual by PM ruling: the `file_url` transport post-check race (section above).
- **Current status:** accepted; merged on main after the PM selection.
