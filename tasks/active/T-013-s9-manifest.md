# T-013: S9 manifest, latest.json and report

Status: built and checked (Step 0 approved by the PM 2026-11-12); waiting for review.

## Task brief

- **Task name:** T-013 S9 manifest writer and reader, `exports/latest.json`, S9 report.
- **Responsible role:** implementer (Claude Code, worktree `.tmp/worktrees/t013`, branch `t013` from main a78fd54).
- **Task difficulty and assigned model:** feature, medium; model as set by the PM (Opus 5.5 reported by the session; not self-chosen).
- **Reasoning effort and reason:** as set by the PM; not changed by the worker.
- **Preloaded skills:** none loaded; `config-audit` and `handoff-report` formats followed from the template.
- **Current status:** Step 0 below; stopped for PM approval.
- **What was already done:** research reads listed in `Research evidence`; one pyarrow probe (`.tmp/T-013/probe_n159.py`, scratch).
- **Expected output:** goal, done check and scope of the PM brief (R-002, R-029, R-030, R-031, R-001, R-009, R-037).
- **Constraints and security cautions:** no GPU, models, network, Git writes, `.secrets/`; scratch only under `.tmp/T-013/`.
- **What must not be repeated:** the PM's reading of `docs/stages/S9-export.md`, `contracts/README.md` (Manifest, Tags) and the `export:` block (no scout).
- **Ignored evidence paths:** None: the task reads only tracked sources and synthetic test tables.

### Research required before code

1. Installed pyarrow: `list_` with `nullable=False`, Parquet and Arrow IPC round trip of an all-empty list column (N159 re-check).
2. How S8 stores `decisions` (columns, shards, state, config hash) and how a reader finds the current shards.
3. How stages record resume state (`docs/execution.md`, `src/curation/storage/`), and how an atomic replace works per backend.
4. Every `export.*` key in the profile model, its validation and its stage-view row.

### Configuration impact

| Key | Schema (src/curation/profile/model.py) | Profile | Effect in T-013 |
|---|---|---|---|
| `export.format` | `enum(parquet, arrow)` | example line 531 | manifest encoding (shard file and published file) |
| `export.extra_columns` | `ListOf(enum(MANIFEST_EXTRA_COLUMNS), unique)` | line 533 | optional columns copied verbatim from `decisions` |
| `export.remove.outcomes` | `ListOf(enum(OUTCOMES), unique)` | line 535 | `remove` true for these outcomes |
| `export.remove.no_match` | `Bool` | line 536 | `remove` of `no_match` rows (decision 66, default false) |
| `export.remove.unresolved_review` | `Bool` | line 537 | `remove` of `review` rows (decision 65, default false) |
| `export.remove.flags` | `ListOf(enum(FLAGS), unique)` | line 538 | `remove` true when a row carries one of these flags, also when kept |
| `export.untagged_folder` | `Str(kind=filename)` | line 532 | not used by S9 output (APPLY uses it); in the S9 stage hash only because the brief binds the whole `export` block |
| `storage.*` (data_root, backend, write.*) | existing storage settings | existing | where files go; through `Storage` only, not in the S9 hash |
| `decision.review_budget_fraction`, `input.sources[].{id,mode}` | existing, validated by `DecisionSettings` | existing | report only (review rate, folder health per folder-mode source); covered by the S8 stage hash of the decisions S9 reads |

No new profile key is planned. `manifest.v0` changes (Q3), so the schema is regenerated.

## Step 0

### 1. Unknowns and failure modes

- **pyarrow accepts a null row in a `nullable=False` field.** Probe on 26.0.1: `pa.Table.from_pylist([{..., "tags": None}], schema=<nullable=False>)` is accepted. The writer must check `null_count == 0` itself, never trust the schema flag. The probe also showed `list<item: string not null> != list<string>`: inner-field nullability takes part in type equality (inner name does not, N159). `decisions.tags` uses the non-null inner field (`STR_LIST`). So the reader checks "list (not large_list) whose value type is string", not `==` one exact type.
- **Stale decisions.** S9 must read only the current committed `decisions` shards. It reuses `curation.decision.run.committed_shards` (as the review export does), which raises `DecisionNotRun` for a missing or stale shard. S9 is then `not_run` with that reason and writes nothing.
- **Resume key.** execution.md lists S9 as a global stage (one shard). Using the generic `config.stage_hash_input("S9")` would bind `storage.*`, `runtime.*`, `decision.*` and `input.*` too; the brief says export block plus decisions read, nothing else. So the hash and digest are built explicitly (plan step 2).
- **Contract location vs commit protocol.** `shard_writer` writes under `shards/` only; the contract path is `exports/<run_id>/<source_id>/manifest.<ext>`. A file outside a shard has no state, so it cannot be the resume truth (a stage never does its own file test).
- **`content_id` null.** `decisions.content_id` is null for never-decoded files (`non_image`, `unprocessed`), but `manifest.v0` requires a `sha256:` string there. With `extra_columns: [content_id]` every non-image row would break the published schema.
- **Folder health and the re-crawl list are not specified as data.** Only S3's text says an unhealthy folder "goes to whole-folder agent review and the re-crawl list".
- **Profile values that contradict each other.** `export.remove.outcomes` may list `no_match` or `review` (the enum allows any outcome) while their dedicated keys say `false`. It may also list `keep`.
- **Windows.** Key length of `exports/<run_id>/<source_id>/manifest.parquet` (259 limit, checked by `local_path`); a sharing violation during `latest.json` replace (handled by the posix writer's bounded retry); source ids that differ only in case collide in one shard (`check_case_collisions` refuses the commit clearly).
- **Hooks/CI.** `tests/profile` digest pins and the schema drift check run if `records.py` changes; CI has no `tests/export` step yet (the PM adds it).

### 2. Questions (ranked; each with the proposed answer the plan uses)

1. **Storage layout and resume.** Proposed:
   - Stage `export`, one global shard `all` (execution.md "Shards"), committed with `shard_writer`: `<source_id>/manifest.<ext>` per source plus `report.json`.
   - Then the files are *published* by byte copy through `Storage.open_writer` to `exports/<run_id>/<source_id>/manifest.<ext>` and `exports/<run_id>/report.json`, each checked against the state entry's size and sha256.
   - `exports/latest.json` is written last.
   - The committed shard is the resume truth; the published copies are views (R-002). The cost is a second copy of a small table.
   - Rejected: pointing `latest.json` into `shards/` (changes the contract path); writing only the published files (no committed state, so no `resume_check`).
2. **No-op rerun and `run_id`.** Proposed: when `resume_check` says done and `latest.json` already names the committed attempt id and its published files exist with the listed sizes, S9 writes nothing, even under a new `run_id`. `latest.json` keeps naming the run that built it, and the summary says `resumed`. When the shard is done but publishing is missing or partial (killed after the commit, or deleted by hand), S9 republishes from the committed bytes without rebuilding.
3. **`extra_columns` mapping and nulls.** Proposed:
   - Each name is the same-named `decisions` column, copied verbatim. `run_id` and `config_hash` are those of the S8 row: they say which run and profile computed the decision.
   - This keeps the manifest a pure function of decisions and the export block. The current profile hash would rebuild it on any unrelated key; the apply script's check is T-013b's, and `latest.json` carries the S9 stage hash and the attempt for it.
   - Column order is fixed: `relative_path`, `remove`, `tags`, then the extras in contract order (not YAML order).
   - `content_id` becomes nullable in `MANIFEST_SPEC` (`records.py`), and `manifest.v0` is regenerated.
4. **Folder health and re-crawl list inputs.** Proposed: derived from `decisions` only, so that no S3 table enters S9's inputs.
   - Folder health, per folder of each folder-mode source (the folder = parent of `relative_path`): rows, rows per outcome, kept rows, and rows with reason `FOLDER_UNHEALTHY`.
   - Re-crawl list: the folders with at least one `FOLDER_UNHEALTHY` row.
   - S3's coherence numbers stay in the S3 report.
   - Warnings: `SCORING_FALLBACK`, `PARAM_UNSUPPORTED`, `PROVIDER_REFUSED` and `QUOTA_EXHAUSTED`, counted over `inputs.vlm_rows()` (already bound into every decisions shard's input digest). `ORPHAN_VERDICT`, `STALE_VERDICT` and `PROVIDER_REFUSED` come from the shards' `decide_counts.json` and `review_queue.warnings`. `REVIEW_BUDGET_EXCEEDED` comes from the review rate against `decision.review_budget_fraction` (through `DecisionSettings`).
5. **Contradicting `remove` settings.** Proposed: `ExportSettings` refuses `no_match` or `review` in `export.remove.outcomes`, because each has its own key (decisions 65, 66). It also refuses `keep`: removing every kept row is never a recall-first choice (R-001), and `remove.flags` covers removing some kept rows. Each refusal names the key and the dedicated key. The check is at stage level (like `DecisionSettings`), not a new loader rule, so `profile.v0` is untouched. Report format: one `report.json` (sorted keys, versioned `layout`), with a `text()` summary on the returned object for the T-013a command; no Markdown file.

### 3. Plan

**What exists.**
- S8 `decisions` with `DECISIONS_SCHEMA` and `committed_shards`.
- The storage layer: `shard_writer`, `resume_check`, `open_writer` (atomic temp+fsync+`os.replace` on posix with the Windows retry; one PUT on an object store), `read_table` (by magic).
- `export.*` keys validated by the loader.
- `MANIFEST_SPEC` and the generated `manifest.v0`.

**What is missing.** A stage-level `ExportSettings`, the manifest builder and writer, the reader, the S9 stage with resume and publishing, the report, tests, and the docs.

**Steps** (package `src/curation/export/`; the name matches the profile block and `S9-export.md`; tests in `tests/export/`):
1. `settings.py`: `ExportSettings.from_values(values)` and `from_config`, every refusal with its dotted key. `stage_hash = sha256("export.v1\0" + canonical JSON of the whole export block)`.
2. `manifest.py`:
   - `MANIFEST_TAGS_TYPE = pa.list_(pa.string())` and `manifest_schema(extra)`.
   - `remove_of(row, settings)`, a pure function.
   - `build_manifest(decisions_tables, settings)`: rows in decode listing order; refuses a null `tags` row, an empty or repeated tag, a null `relative_path`, an unknown outcome.
   - `check_manifest(table, name)` and `read_manifest(file, name)`: the reader refuses any `tags` type other than list<string> (string, `large_list`, `list<null>`, list<int>), a null row and a null element. The message names the file, the column and the type found, and gives the S9 rebuild hint.
3. `run.py`, `run_export(store, settings, dsettings, inputs, *, run_id) -> ExportSummary`:
   - Calls `committed_shards`.
   - `input_digest = digest_parts` over each decisions shard's (id, attempt_id, stage_hash, input_digest, sha256 of `decisions.parquet`).
   - Then `resume_check("export", "all", ...)`, build, commit, publish, and write `latest.json` (`layout: exports_latest.v1`, run_id, stage_hash, input_digest, attempt_id, format, manifests by source, report key).
   - `not_run` on `DecisionNotRun`.
4. `report.py`: the counts of Q4, rows per outcome and per reason, rows per tag, rows with several tags, untagged rows, the review rate and budget, and the R-009 statement ("no hash-based CSAM screening ran: no known-content hash list exists; the NSFW model flags and agent review judges").
5. Tests and checks:
   - Tests: settings override and refusal per key; the remove truth table over every key; Hypothesis `ci` for the reader; manifest, report and `latest.json` written for free-style and folder-mode sources (posix store on `tmp_path`); a no-op rerun commits nothing (state attempt and published bytes unchanged); an export-only change rebuilds with S0-S8 state untouched (state files hashed before and after); stale decisions give `not_run`; the N159 facts as a test.
   - Mutants (about 6) on a scratch copy.
   - Docs: S9-export.md, the contracts Manifest lines (nullable `content_id`, `latest.json` layout, report), the N159 "Used in" line, `docs/test-plan.md` row, implementation notes.
   - Regenerate the schema.

**Finish checks against the done check.**
- The `tests/export` cases above.
- `tests/profile` (schema export, config sweep, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, digest pins): run because `records.py` and `manifest.v0` change.
- `tests/decision` and `tests/review`: run only if an S8 import surface changes (not planned).
- Lint and drift exactly as CI.

**CI path the PM needs:** `tests/export`.

## Completion report

- **Work completed:** package `src/curation/export/` (`settings.py`, `manifest.py`, `report.py`, `run.py`, `errors.py`, `__init__.py`); tests `tests/export/` (`conftest.py`, `s9_helpers.py`, `test_s9_settings.py`, `test_s9_manifest.py`, `test_s9_stage.py`); `MANIFEST_SPEC.content_id` nullable (`src/curation/profile/records.py`) and `contracts/schemas/manifest.v0.schema.json` regenerated; docs `docs/stages/S9-export.md`, `contracts/README.md` (Manifest), N159, `docs/test-plan.md`, `docs/implementation-notes.md`.
- **Result and evidence:** see `## Checks` below.
- **Important changes and reasons:** the five Step 0 answers (Q1-Q5, confirmed by the user, decision 167), recorded in `docs/implementation-notes.md` (T-013 entry); the S9 stage hash is the export block only (reason in the same entry).
- **Problems, risks and remaining work:** CI does not run `tests/export` yet (the PM adds it; Linux is `not_run`); object-store backend `not_run`; see `Noticed, not done`.

## Checks

Environment: project `.venv` (Python 3.12.10, pyarrow 26.0.1, hypothesis 6.170.15), `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`, `PYTHONPATH=<worktree>/src` (import origin asserted: `<worktree>\src\curation\__init__.py`), TEMP/TMP and basetemp under `.tmp/T-013/`, every pytest through `tools/agent-workflow/test_slot.py`, `-n 2`.

- `tests/export`: **103 passed** (5.9 s), final bytes.
- Lint from the worktree root, final bytes: `ruff check src tests` -> `All checks passed!`; `ruff format --check src tests` -> `408 files already formatted`; `python -m mypy` -> `Success: no issues found in 374 source files`; `python -B -m curation.profile.export --dir contracts/schemas --check` -> no output, exit 0; `eol_check.py --root .` -> `eol_check: clean`.
- Mutants (scratch copies `.tmp/T-013/mut/m<n>`, `tests/export -x`): 9 of 9 killed. They were: (1) `remove_of` ignores `remove.no_match`; (2) vectorised remove adds `no_match` instead of `review`; (3) null `tags` rows not refused; (4) reader accepts `large_list`; (5) `content_id` non-nullable; (6) `no_match`/`review` accepted in `remove.outcomes`; (7) stage hash from `format` only; (8) `latest.json` equality check removed (no republish); (9) report counts removed rows as kept.
- First `tests/profile` attempt (slot PID 26672) was stopped by the shell's background time limit at about 20 min, while the mutants loaded the machine; its whole process tree (26672, 8388, 15856, 9656, 3864, 4716, 27180) was confirmed gone afterwards. Rerun as slot PID 8236.
- `tests/profile` (applies: `records.py` and `manifest.v0` changed; holds the configs sweep, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, digest pins and the schema export test): **1575 passed, 2 skipped in 2831 s** (exit 0; slowest `test_every_required_key_is_refused_when_missing` 791 s, machine loaded).
- `tests/decision`, `tests/review`: not run, because no module they import changed (S8 and the review export are only imported by S9, not edited).
- Hypothesis: `ci` profile (derandomized, 60 examples) for the reader and the vectorised remove. One `explore` hunt was not run (reviewers hunt with `explore`).

### Decisions recorded (confirmed by the user, decision 167)

Q1 stage `export`, shard `all`, publish by checked byte copy, `latest.json` last. Q2 no-op even under a new run id; republish of partial publishing (tested). Q3 extras verbatim in contract order, `content_id` nullable, `manifest.v0` regenerated, contracts updated. Q4 folder health and re-crawl from `decisions` only; warnings as proposed. Q5 `keep`, `no_match`, `review` refused in `export.remove.outcomes`; one `report.json` (`export_report.v1`) plus `text()`.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| manifest encoding | `export.format` | loader enum; `ExportSettings` refuses other, null, sentinel, missing | example line 531 | `test_every_key_override...[format arrow]`, `test_arrow_format_end_to_end`; refusals `csv`, null, sentinel, missing | configurable |
| untagged folder name (apply only; in S9 hash) | `export.untagged_folder` | loader `filename`; non-empty text, missing refused | line 532 | override `no_tag` changes the hash; refusals `""`, `3`, missing | configurable |
| optional manifest columns | `export.extra_columns` | loader enum list unique; same in `ExportSettings` | line 533 | overrides `[config_hash, outcome]` (contract order), `[]` (three columns, stage test too); refusals `tags`, duplicate, non-list, missing | configurable |
| outcomes removed | `export.remove.outcomes` | enum list unique; `keep`, `no_match`, `review` refused naming the governing key | line 535 | override `[duplicate]`, `[]`; refusals unknown, duplicate, each of the three, missing | configurable |
| remove `no_match` | `export.remove.no_match` | bool, missing, null refused | line 536 | truth table both values; export-only stage rebuild with `true`; refusals `"false"`, `0`, missing | configurable |
| remove unresolved `review` | `export.remove.unresolved_review` | bool | line 537 | truth table both values; refusals null, missing | configurable |
| flags that remove kept rows | `export.remove.flags` | enum list unique | line 538 | override `[nsfw_explicit]` unit, `[blur]` stage; refusals unknown, duplicate, missing | configurable |
| unknown or retired export keys | `export`, `export.remove` | refused with names (incl. `tag_separator`) | n/a | `test_unknown_and_retired_keys_are_refused` | configurable (refusal) |
| review budget in the report | `decision.review_budget_fraction` (through `DecisionSettings`, existing) | existing S8 validation | existing | existing S8 tests; report uses it (`fraction 2/9` asserted) | configurable (existing) |
| data root, backend | `storage.*` (existing `Storage`) | existing | existing | existing storage tests; S9 never builds a path itself | configurable (existing) |
| `FORMATS` file names, `STAGE`/`SHARD`/`exports`/`latest.json`/`report.json`, layouts `exports_latest.v1`, `export_report.v1` | none | n/a | n/a | n/a | protocol-bound |
| `CODE_VERSION = export.v1` | none | n/a | n/a | n/a | artifact-bound |
| warning codes, `FOLDER_UNHEALTHY`, `folder`, `no_match`, `review` | none | n/a | n/a | n/a | protocol-bound (contracts enums) |
| R-009 statement | none | n/a | n/a | asserted in stage test | safety-bound |
| test values in `s9_helpers.py`, `S8 = settings()` | none | n/a | n/a | n/a | test-only |

No new profile key; no runtime value is hard-coded; no `defect` row.

## QA round 1 (verdict PASS, two P3 fixed in one attempt)

1. **P3 `run.py` `_current_latest`.** It checked only the size of a published file. It now also compares the SHA-256 of the state entry: each published file is read back, since these are small tables and one report.
   - Tests: `test_a_damaged_published_file_is_republished_from_the_commit`, covering {truncated, same-size byte flip} x {manifest, report}. Each case must republish the committed bytes, leave the S9 state unchanged, then resume.
2. **P3 `manifest.py`.** `build_manifest` now refuses an outcome outside `OUTCOMES`.
   - Class sweep: every enum column the builder reads is checked the same way: `outcome`, `flags` (FLAGS, used by remove) and `reasons` (REASON_CODES, used by the report). `reasons` is now a required column. Each message names the value, the row and its path.
   - Every reason literal in `src/curation/decision/policy.py` is in `REASON_CODES` (Grep).
   - Tests: three new cases in `test_builder_refuses_broken_decisions`.
   - Rest of the sweep: `publish` already checked size and SHA-256 (`read_listed` on the committed bytes and the writer's `WriteResult`); the `latest.json` read already requires equality with the expected document.
3. **Decision 167.** "Pending user review" for Q1-Q5 is replaced in this file, `docs/implementation-notes.md`, `docs/stages/S9-export.md` and the docstrings of `run.py`, `report.py` and `settings.py`. The S9 doc and `docs/test-plan.md` also gained the new checks.

**Checks (round 1):**
- `tests/export`: **110 passed** (11.4 s). After that run, one parametrize entry in `test_s9_manifest.py` was rewrapped by hand to satisfy `ruff format` (whitespace only); the suite was not rerun on those final bytes.
- `ruff check src tests`: `All checks passed!`
- `ruff format --check src tests`: `408 files already formatted`
- `python -m mypy`: `Success: no issues found in 374 source files`
- Schema drift: exit 0.
- Mutants (scratch copies of the final bytes): (r1) SHA-256 comparison removed, killed (`1 failed, 60 passed`); (r2) outcome enum check removed, killed (`1 failed, 47 passed`).
- No profile key, schema or hash scope changed, so `tests/profile` was not run.

## Noticed, not done

- No command-line entry (T-013a) and no apply script (T-013b): `read_manifest` is ready for both; `latest.json` carries the attempt, stage hash and per-file sha256 for T-013b's checks.
- Superseded `export` attempts under `shards/` are never swept (S8 does not sweep either).
- A rebuild under the same run id in another format leaves the old manifest file beside the new one.
- `input.sources` ids that differ only in case are not refused at load; the S9 commit would refuse them (`check_case_collisions`).
- CI step for `tests/export` (PM, at the merge); `.github/workflows/ci.yml` not touched.
- `contracts/README.md` line 3 still says "No schema code exists yet (task T-005)" (stale, not in scope).

## Handoff

- **Current status:** QA round 1 PASS; both P3 findings fixed (see `## QA round 1`); ready to merge. The Q1-Q5 decisions are confirmed by the user (decision 167).
- **What was already done:** `src/curation/export/` and `tests/export/` (103 tests); `manifest.v0` with a nullable `content_id`; docs (S9, contracts Manifest, N159 with three new experiment rows, test plan, implementation notes); 9 of 9 mutants killed; lint, format, mypy, drift and EOL clean.
- **What the next agent must do:**
  - Reviewer: check the publish and republish logic (`run.py`), the S9 hash scope, and the reader refusals.
  - PM: add `tests/export` to CI, merge, and record the merge in STATUS (Q1-Q5 are decision 167).
  - T-013a and T-013b: import `run_export` and `read_manifest`.
- **What must not be repeated:** the pyarrow probes (now `test_n159_facts_hold_on_the_installed_pyarrow`); the S8 and storage research (table above).

## Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| all-empty list inference, explicit type round trip | `.venv` pyarrow 26.0.1, `.tmp/T-013/probe_n159.py`; N159 | raw | infers `list<null>`; explicit `list_(string)` `nullable=False` stays `list<string>` through Parquet (`element`) and Arrow IPC (`item`), `null_count` 0 | experiment (re-confirms N159 on 26.0.1) |
| null row in a `nullable=False` field | same probe | raw | `Table.from_pylist` accepts it: the writer must check `null_count` | experiment |
| list type equality | same probe | raw | inner name ignored; inner nullability not ignored; `large_list` differs | experiment |
| S8 `decisions` layout and currency | `src/curation/decision/{tables,run,inputs,settings}.py`, contracts S8 table | raw | one shard per decode shard, `decisions.parquet` + `review_queue.parquet` + `decide_counts.json`; `committed_shards` refuses stale; input digest binds every upstream commit incl. `vlm_calls` | source-verified |
| resume and commit protocol | `docs/execution.md` (Shards, Resume), `src/curation/storage/{shards,layer,posix}.py` | raw | state written last; `resume_check` per (stage, shard, stage hash, input digest); S9 is a global stage; `open_writer` refuses `registry/`, `shards/` and is atomic (temp, fsync, `os.replace` with bounded Windows retry) | source-verified |
| `export.*` keys | `src/curation/profile/model.py:761`, `reads.py:246-249`, `records.py`, `manifest.v0` | raw | four keys plus `remove.*` as in Configuration impact; `manifest.v0` `content_id` is a non-null `sha256:` string | source-verified |
| concept files never listed | `src/curation/decode/listing.py:40` | raw | S0 excludes them from the listing (`exclude_concept_files`), so decisions hold none | source-verified |

## Steps

Approved by the PM 2026-11-12 ("[PM APPROVAL: T-013 Step 0]"); Q1-Q5 accepted, later confirmed by the user (decision 167).

1. Settings: `src/curation/export/settings.py` (`ExportSettings`, refusals, stage hash = `export.v1` + export block). Tests `tests/export/test_s9_settings.py`.
   Result: every key has an override and a refusal test; the stage hash ignores keys outside `export`.
2. Manifest and reader: `src/curation/export/manifest.py` (`remove_of`, vectorised remove, `build_manifest`, `check_manifest`, `read_manifest`). Tests `test_s9_manifest.py` (truth table, N159 facts, Hypothesis `ci`).
   New experiment found by the property test: Parquet writes a null row of a required `list` field as `[]` without an error; Arrow IPC keeps the null. Added to the N159 test and to the module docstring.
3. Stage: `src/curation/export/run.py` (`run_export`, `publish`, `latest.json`) and `report.py`. Tests `test_s9_stage.py` (both modes, no-op, export-only rebuild, partial publish, stale decisions, arrow).
   Result: 103 tests pass; `ruff check`, `ruff format --check`, `mypy` and the schema drift check are clean.
4. Contract: `MANIFEST_SPEC.content_id` nullable, `manifest.v0` regenerated (one line).
   Next: `tests/profile`, mutants, docs.
