# T-013b: separate apply script

Status: built after PM approval of Step 0 (2026-11-13); handed off for review (two reviewers, high risk).

## Task brief

- **Task name:** T-013b, separate apply script over an S9 manifest.
- **Responsible role:** implementer (Claude Code worker, worktree `.tmp/worktrees/t013b`, branch `t013b` from main d0d5a6c).
- **Task difficulty and assigned model:** high risk (file moves and deletion); model and effort as set by the PM in the dispatch (not chosen by the worker).
- **Reasoning effort and reason:** as dispatched; not changed by the worker.
- **Preloaded skills:** config-audit, handoff-report (read when the steps need them).
- **Current status:** built; see Completion report and Handoff below.
- **What was already done:** S9 (T-013): `curation.export.read_manifest` / `check_manifest`, `exports/latest.json` (`exports_latest.v1`), profile keys `apply.*` already in the schema (`src/curation/profile/model.py:776`) and examples (`configs/curation.example.yaml:540`, `configs/curation.dev.example.yaml:120`); read rules `apply.**` and `export.untagged_folder` already feed mode `apply` (`src/curation/profile/reads.py:246-250`); profile rule `paths_contained` already refuses a configured writable path inside a read-only input root (`src/curation/profile/rules.py:904`).
- **Expected output:** brief header Goal, Done check and Scope (PM message of T-013b).
- **Constraints and security cautions:** execute only on tiny synthetic trees under `.tmp/T-013b/` inside tests; never on `dataset/`, `data/` or real input (decision 88); no Git writes, no `.secrets/`, no GPU, no network.
- **What must not be repeated:** the `tags` checks (reuse `read_manifest`); the S9 publication checks (reuse its layout constants).
- **Ignored evidence paths:** None: the work is synthetic-tree tests only; no `runs/` or local profile evidence is used.

### Research required before code

1. `docs/execution.md` apply section and resume rules; `docs/stages/S9-export.md`; `contracts/README.md` "Manifest (S9)" (read for Step 0).
2. `curation.export` reader and `latest.json` layout (`src/curation/export/run.py:160-207`, read for Step 0).
3. Storage helpers: `curation.fspath` (`resolve`, `is_under`, `is_nested`), `storage/posix.py` replace-with-retry, `storage/scratch.py` link-then-replace pattern; profile path checks `profile/paths.py:113` (read for Step 0; the scratch pattern is re-read before code).
4. Python 3.12.10 (the project `.venv`): `shutil.copy2` (overwrites silently), `os.replace` (overwrites on POSIX; fails across volumes), `os.rename` (Windows refuses an existing target, POSIX overwrites), `os.link` (`FileExistsError` on an existing target, `EXDEV` / WinError 17 across volumes, unsupported on FAT/exFAT), `os.open(O_EXCL)`, `fcntl.flock` / `msvcrt.locking`, Windows `\\?\` long paths: to be cited from docs.python.org/3.12 and the installed `Lib/` source before code.
5. Worker pools from the profile: `flags/settings.py:97` resolves `"auto"` to `os.cpu_count()`; `runtime.retry_limit` is the existing retry bound.

### Configuration impact

Existing keys read (validation exists in the schema; apply-side settings class adds the cross checks): `apply.mode` (copy | move), `apply.output_root`, `apply.remove_mode` (quarantine | delete), `apply.quarantine_root`, `apply.workers` (auto | int >= 1), `apply.journal`, `apply.unsafe_char_replacement`, `export.untagged_folder`, `input.sources[*].id/root/mode`, the configured concept file names (`input.folder_mode` text-file name and CSV auto name), `storage.data_root` (where `exports/latest.json` is), `runtime.retry_limit`. Proposed new key (Q4): `apply.chunk_ops` (operations per worker task and per journal segment; resource bound, example value, PM decision pending). New cross checks at load: replacement is non-empty and itself file-name safe; `untagged_folder` is file-name safe after mapping; output, quarantine and journal roots pairwise not nested and none nested with any input root (after resolving links, also at run time). Generated `contracts/schemas/profile.v0` changes only if a key is added.

## Step 0

### 1. Unknowns and failure modes (pre-mortem)

| Hazard | Guard planned |
|---|---|
| Partial copy on crash | write `<dest dir>/.<name>.<op_id>.part`, fsync, publish with `os.link(part, dest)` (fails on an existing dest: no clobber), unlink part; a resume removes only the exact `.part` names its own plan derives, never a glob |
| File system without hard links (FAT/exFAT) | Windows: `os.rename` refuses an existing target, so it is the no-clobber publish; POSIX without links: `O_EXCL` placeholder then `os.replace` of the part over our own placeholder, refused if the placeholder is not ours (size 0 and token check) |
| Move across volumes | `os.link` same-volume fast path; `EXDEV` / WinError 17 falls back to copy, verify size and sha256, then unlink the source; the source is never removed before every destination of the row is verified |
| Windows long paths | every file operation on Windows goes through one helper that adds the `\\?\` prefix to the resolved absolute path; the plan records path length; tests use a deep synthetic tree |
| Case-insensitive collisions | the plan compares destinations by `casefold()` on every platform (one plan on Linux and Windows); two tags mapping to one folder name, or a tag folder equal to `untagged_folder`, refuse the plan |
| Source changed after the manifest | the copy streams a sha256 and compares it with the row's `content_id`; a mismatch discards the part and reports `source_changed`; the source is left alone |
| Symlinks or junctions under input or output roots | a source that is a link or reparse point is reported `source_is_link` and left alone; every destination directory is resolved after creation and must stay under its root |
| Output or quarantine root inside an input root | refused at profile load (existing rule) and again at run time after resolving links (`is_nested`) |
| Concurrent runs on one journal | an OS lock on `<journal>/<plan_id>/lock` (`fcntl.flock` / `msvcrt.locking`, released by the OS when a process dies, so a crashed run never blocks resume); a second run is refused |
| Delete mode with a stale manifest | the currency check (Q1) is mandatory; delete still verifies `content_id` before unlinking and journals the hash; dry-run is the default |
| Concept files | a row naming a configured concept file is refused even though S9 never lists one |
| Destination exists | identical size and sha256: done (resume); different: `conflict`, reported, left alone |

### 2. Questions (ranked, each with a proposed answer)

1. **Stale-manifest check.** `latest.json` has no `config_hash`, and the manifest's `config_hash` is the hash of the whole profile (`decision/settings.py:43`), so it changes when only `apply.*` changes. Proposed: (a) the manifest bytes must equal the size and sha256 that `latest.json` lists for that source; (b) `latest.json`'s `stage_hash` must equal the current profile's `ExportSettings.stage_hash`; (c) the committed `export/all` state must match `latest.json`'s attempt id, stage hash and input digest; (d) when the caller passes S8 `DecisionInputs` (the T-013a command will), `committed_shards` + `input_digest` must equal `latest.json`'s input digest; delete mode refuses without (d). `config_hash` and `run_id` columns, when present, must each hold one value and are reported.
2. **Destination layout.** Proposed: `<output_root>/<tag folder>/<file name>`, flat; when two planned files land on one name (casefold), every member of the collision gets the suffix `~<first 8 hex of sha256(source_id NUL relative_path)>` before the extension, decided at plan time so resume is stable (the docs' "collision-safe names"). Quarantine keeps the path: `<quarantine_root>/<apply_run_id>/<source_id>/<relative_path>`. Alternative dropped: keep `relative_path` under each tag folder (no collisions, but nested folders inside a tag folder).
3. **`move` with several tags.** Proposed: copy into every tag folder, verify each, then remove the source once (journalled); a single-tag row on the same volume is a link-then-unlink move.
4. **Journal granularity.** Proposed new key `apply.chunk_ops` (example 1000; PM decision pending user review): workers take chunks, each finished chunk is one atomically written Arrow IPC segment; `plan.parquet` and `report.json` sit beside them; a kill loses at most one chunk of records, and its file operations are recognised as done by the identical-destination rule. Alternative: one segment per operation (too many files at scale, R-037).
5. **Command shape and `content_id`.** Proposed: `python -m curation.apply plan|execute|undo --profile <file> [--source <id>] [--manifest <file>]`; mode and roots come only from the profile (no `--mode` / `--output` overrides, the docs line is updated). Input roots must be local paths (an object-store root is refused, naming the key). The manifest must carry `content_id` (`export.extra_columns`); rows with null `content_id` (never decoded) are copied or quarantined with size verification only and reported `unverified`.

### 3. Plan

Exists: the reader, `latest.json`, the `apply.*` schema and examples, the path helpers. Missing: everything that acts.

1. `src/curation/apply/settings.py`: `ApplySettings.from_values` (cross checks above, `"auto"` workers resolved like other stages), errors module.
2. `naming.py`: tag to folder name (control characters, `<>:"/\|?*`, trailing dot or space, Windows device names, `.`/`..`, 255-unit length: protocol-bound file-system limits), every replacement reported; collision refusal.
3. `plan.py`: currency check (Q1), manifest read through `read_manifest`, the plan as an Arrow table (op_id, kind, source, destinations, expected hash) and the dry-run report; nothing touched.
4. `execute.py` + `journal.py` + `lock.py`: worker pool over chunks, no-clobber publish, verify, segments, resume; `undo.py`: quarantine back to the original path, no clobber, its own journal.
5. `__main__.py`, docs lines (`docs/execution.md`, `S9-export.md`), example and profile key if Q4 is accepted.

Tests `tests/apply/`: dry run touches nothing (tree snapshot before and after); execute produces exactly the plan; kill midway (subprocess killed between chunks, and a stray `.part`) resumes with no duplicate or loss; undo byte for byte; overwrite, conflict, collision, outside-root, link source, nested roots, concurrent lock and stale manifest refused; Hypothesis (`ci` profile) on the name mapping (output always safe, injective or refused) and the plan (every kept row lands in each tag folder or the untagged folder, every removed row once in quarantine, no two operations share a destination). Then about 3-10 targeted mutants on a scratch copy, the named suites through `test_slot.py` with `-n 2`, ruff, ruff format, mypy, schema drift.

Finish checks map one to one to the Done check of the brief.

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Apply design and resume rules | `docs/execution.md` (main d0d5a6c), `docs/stages/S9-export.md`, `contracts/README.md` Manifest (S9) | raw | design as implemented; `config_hash` check reworded (see implementation notes) | documented (project) |
| S9 reader and `latest.json` | `src/curation/export/run.py:40-266`, `manifest.py:232-250` | raw | `read_manifest(bytes, name=)`; `latest.json` holds attempt, stage hash, input digest, files with size and sha256; `committed_shards` + `input_digest` are S9's own currency functions | source-verified |
| Manifest `config_hash` scope | `src/curation/decision/settings.py:43,95`, `profile/config.py:128` | raw | hash of the whole canonical profile, so `apply.*` changes it | source-verified |
| `StorageDecisionInputs` for check (d) in the command | `src/curation/decision/inputs.py:156-235` | raw | needs `ConceptsSettings` and the relations provider; the relations enter the global digest, so the command cannot build it faithfully (T-013a) | source-verified |
| Containment helpers | `src/curation/fspath.py`, `profile/paths.py:59-126`, `profile/rules.py:875-912` | raw | `resolve`/`is_under`/`is_nested` on plain forms; `paths_contained` already refuses writable paths in input roots | source-verified |
| `os.link`/`os.rename`/`os.replace`/`shutil.copy2`/`msvcrt.locking` | CPython 3.12.10 docstrings and dev-machine experiment, [N165](../../docs/note/N165-python-no-clobber-file-operations.md) | raw | link and Windows rename refuse an existing target; replace and copy2 overwrite; POSIX claims are assumptions covered by the Linux CI run | source-verified, experiment, assumption |
| Worker bound from the profile | `src/curation/flags/settings.py:97` | raw | `"auto"` resolves to `os.cpu_count() or 1` | source-verified |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| kept-row operation | `apply.mode` | schema enum; `ApplySettings._choice` | `copy` | override: `test_move_mode_...`, `test_overrides_take_effect`; refusal: `test_refusals_name_the_key[apply.mode]`, profile REFUSALS | configurable |
| output root | `apply.output_root` | `data_path`; `_path`; `check_roots` | `deploy_required` / dev `data/apply-output` | override: `test_overrides_take_effect`, CLI test (dev value); refusal: sentinel, nested roots, link-resolved overlap | configurable |
| removal | `apply.remove_mode` | enum; delete needs check (d) | `quarantine` | override: `test_delete_mode_...`; refusal: `shred`, CLI delete refusal | configurable |
| quarantine root | `apply.quarantine_root` | as output root | `deploy_required` / dev `data/quarantine` | override: `test_overrides_take_effect`; refusal: null, nested | configurable |
| worker threads | `apply.workers` | `auto` or int >= 1 | `auto` | override: 3, `auto`, 1 (resume test); refusal: 0, `True` | configurable |
| journal root | `apply.journal` | `data_path`; nesting | `data/apply-journal` | override: `j2`; refusal: `../j`, inside output | configurable |
| replacement text | `apply.unsafe_char_replacement` | `filename` + `is_safe_replacement` | `"_"` | override: `-` (plan and settings tests); refusal: `/`, empty, `x.` | configurable |
| operations per chunk and segment (new) | `apply.chunk_ops` | schema `integer(min=1)`; `ApplySettings` | 1000 in both examples | override: `test_chunk_ops_sets_the_number_of_journal_segments` (4 and 10), profile OVERRIDES 50; refusal: 0, 2.5, missing (apply and profile REFUSALS) | configurable |
| untagged folder | `export.untagged_folder` | schema + safe-name check | `_untagged` | override: `no-tag`; refusal: `CON`, `a/b`, `x.`, `lpt1.txt` | configurable |
| export block (check b) | `export.*` | `ExportSettings` | example block | override/refusal: `test_a_stale_or_altered_export_...[export_block_changed]`, CLI stale test | configurable |
| input roots, ids, modes, concept CSV | `input.sources[]` | local path only | examples | override: CLI test (`in/a`, `in/f`), `test_concept_names_...`; refusal: object-store root, empty list | configurable |
| concept-file names | `input.folder_mode.concept_text_file.*`, `concept_csv.auto_name` | lists and names | `info.txt`, `mapping.csv` | override: `about.txt`, `map.csv`, enabled false; refusal: skip rows test | configurable |
| retries | `runtime.retry_limit` | int >= 0 | `design_required` (dev value set) | override: 4; refusal: -1 | configurable |
| file-system name rules (`INVALID_CHARS`, `DEVICE_NAMES`, `MAX_NAME_UNITS`), error codes, kinds and statuses | — | — | — | name cases and Hypothesis property | protocol-bound |
| collision suffix length 8 (Q2), I/O buffer 1 MiB | — | — | — | suffix tests | protocol-bound |
| `apply.v1`, `apply_report.v1`, `apply_undo_report.v1`, op id 24 hex, `.part`/lock/segment names | — | — | — | plan id test | artifact-bound |
| `PAUSE_S`, `WAIT_S`, test byte strings | — | — | — | — | test-only |

## Steps

PM approval 2026-11-13: Q1 to Q5 approved as proposed (Q5 tightened: a row without `content_id` is never deleted, it is quarantined and reported `unverified`); PM decisions pending user review.

1. Profile and settings: `apply.chunk_ops` added (schema, both examples); APPLY now reads input roots, concept-file keys and the export block (`reads.py`); `curation/apply/{errors,naming,settings}.py` written.
   Next: fsops, currency check (a)-(d), plan.
2. `fsops.py` (no-clobber link/rename publish, `\\?\` on Windows), `currency.py` (checks a-d through `read_manifest`, `committed_shards`), `plan.py` (folder mapping, collision suffix, quarantine layout) written.
   Next: journal, lock, execute, undo, CLI; then tests.
3. `journal.py`, `lock.py`, `execute.py`, `undo.py`, `__main__.py` written; ruff/mypy clean on the package. `tests/apply/test_apply_run.py` (real S8 -> S9 export over a synthetic tree): 21 passed.
   Next: naming and plan property tests, settings override/refusal, kill-and-resume subprocess, path hazards; profile tests; docs.
4. Tests added: `test_apply_plan.py` (names, plan, two Hypothesis properties), `test_apply_settings.py`, `test_apply_paths.py`, `test_apply_kill.py` + `kill_child.py`, `test_apply_cli.py`. The plan property found quarantine paths differing only in case → collision suffix extended to quarantine destinations (`plan.py`).
   Next: profile cases, schema, docs, lint, mutants.
5. `apply.chunk_ops` in profile OVERRIDES/REFUSALS; `profile.v0` regenerated; docs (`execution.md`, `S9-export.md`, `contracts/README.md`, `implementation-notes.md`, N165) updated; 3 more tests for mutant gaps; 10/10 mutants killed; lint clean.
   Next: handoff.

## Completion report

- **Work completed:** `curation.apply` (settings, naming, currency checks a-d, plan, no-clobber fsops, journal, lock, execute, undo, command) with tests and docs; `apply.chunk_ops` added; APPLY reads input roots, concept-file keys and the export block.
- **Result and evidence (worktree, CPython 3.12.10, Windows; each tree once through `test_slot.py`, `-n 2`):**
  - `tests/apply`: 87 passed, 1 skipped (`test_a_source_that_is_a_file_link_is_not_touched`: not_run here, WinError 1314, file symlinks need a privilege; runs on Linux CI).
  - `tests/export`: 110 passed.
  - `tests/profile` (`test_validation`, `test_config_key_effect`, `test_examples_and_modes`, `test_schema_export`), `-n 2`: 970 passed in 1455 s.
  - Mutants (scratch copy `.tmp/T-013b/mut`, `tests/apply` without the CLI file): 10/10 killed (no-clobber publish, link-path hash check, copy-path hash check, suffix rule, check (b), delete of rows without `content_id`, device names, undo hash check, resume filter, root nesting).
  - `ruff check src tests`: `All checks passed!`; `ruff format --check src tests`: `429 files already formatted`; `python -m mypy`: `Success: no issues found in 386 source files`; `python -B -m curation.profile.export --dir contracts/schemas --check`: exit 0, no output.
- **Important changes and reasons:** see Steps and `docs/implementation-notes.md` (2026-11-13 T-013b): `config_hash`/`run_id` reported, not compared (deviation from Q1 wording, with reason); the command refuses delete until T-013a supplies the S8 inputs.
- **Problems, risks and remaining work:** known limits listed in the implementation notes (POSIX no-hard-link placeholder after a crash; network-FS locks; undo leaves the quarantined copy when the original already holds the bytes; empty source folders stay; a change between copy and removal is seen by size only).
- **not_run:** the whole `tests/profile` tree (the first `-n 2` run exceeded the tool's 20-minute limit and was stopped by the harness, no process left; the four suites that read the new key ran instead); other suites importing `curation.profile` (only the APPLY read view and one schema key changed); `test_evidence_hash_scopes`, `test_json_depth` and the "digest-pin suites for apply keys" named in the brief do not exist in this tree; Linux behaviour (POSIX link/flock/symlink paths) runs only in CI; the execute path on real data (decision 88).
- **Cleanup (rule slip, reported):** `.tmp/T-013b` was removed with `rm -rf` while it still held five test-made junctions; every target (`outside`, `in/a`, `elsewhere`) lay inside the same pytest temp root, so nothing outside the scratch could be touched. The path tests should end by removing their junctions (`os.rmdir` on the link) before teardown; not changed here.
- **Noticed, not done:** the CI step for `tests/apply` (PM); undo for kept rows moved in `move` mode (not requested); the composition root building `S8Check` for the command (T-013a).

## Handoff

- **Current status:** built and self-checked; ready for the two reviews.
- **What was already done:** everything in Steps 1-5; the scratch tree removed.
- **What the next agent must do:** review `src/curation/apply/` (focus: `execute._place`, `fsops.publish`, `currency.check_current`, `plan.build_plan`), the profile read map change and the docs; the PM adds the CI step and records Q1-Q5 and the `config_hash` deviation as PM decisions pending user review.
- **What must not be repeated:** the Step 0 research; re-running the mutants or the unchanged test trees on the same bytes; running `--execute` on real data.
