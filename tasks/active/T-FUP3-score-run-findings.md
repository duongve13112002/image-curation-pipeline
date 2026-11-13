# T-FUP3: `curate score` run findings and T-013a review P3

## Task brief

- **Task name:** T-FUP3 (feature). R-IDs: R-040, R-011, R-013, R-031.
- **Responsible role:** implementer. **Worktree:** `.tmp/worktrees/tfup3`, branch `tfup3` from `259173e`.
- **Current status:** Step 0 written; waiting for PM approval. No code changed.
- **Done check:** the new tests of every item pass, the touched test sets pass (tests/storage, tests/cli, tests/concepts, tests/flags and every test importing a changed module), ruff clean, 5-10 targeted mutants killed.
- **Scope:** `src/curation/storage/layer.py`, `src/curation/decode/run.py`, `src/curation/concepts/{run,discover}.py`, `src/curation/vlm/stage.py`, `src/curation/flags/run.py`, `src/curation/cli/{main,compose,outcome}.py`, `src/curation/review/export.py` (only to share the run-id check), `docs/run-guide.md`, tests for these. No `configs/` change planned.
- **Out of scope:** the other three T-013a P3 (unreachable `skipped` exit code, drift-test breadth, review modes inheriting `decide`'s `export.*` keys).

### Research required before code (done for Step 0, evidence below)

## Step 0

### Root-cause hypothesis, item 1 (S31)

There are two resolutions because the project root reaches S0/S1/S7 through a helper that sits next to one caller, not in the layer:

- `src/curation/decode/run.py:106-110` `resolve_root(store, root)` joins a relative root to `store.project_root`; S0/S1 (`decode/run.py:121`) and the S7 image reader (`vlm/stage.py:168-172`) call it before `store.input_view(...)`.
- `src/curation/concepts/run.py:109` calls `store.input_view(source.root)` with the raw profile text. `Storage.input_view` (`src/curation/storage/layer.py:389`) then does `fspath.resolve(Path(location))`, and `Path.resolve` on a relative path uses the process working directory.
- The layer already holds `self.project_root` (`layer.py:131`) and has `_resolve_dir` (`layer.py:58`) for scratch and data root, and `profile/paths.py:59` has `resolve_location(root, text)`; `input_view` is the one profile path that uses neither.
- Why silent: S3 gets its folder list from the S0 `files` table (correct), so a wrong view root only makes every `view.stat(".../concept.txt")` return `None`; `discover.py:_read_text_file` returns `None` and the precedence loop falls to `folder_name` with no problem string and no count.

### Audit of every profile path (what I read, result)

| Path | Resolved by | Against | Verdict |
|---|---|---|---|
| input root, S0/S1 and S7 | `decode/run.py:resolve_root` (no link check) | project root | ok, but a private copy |
| input root, S3 | `layer.py:389` | **cwd** | defect (this item) |
| data root, scratch | `layer.py:_resolve_dir` | project root, contained | ok |
| models dir, model paths | `gpu_pass/artifacts.py` via `profile/paths.resolve_location` | project root | ok |
| object key file, CA bundle | `storage/object_store.py:108,114` | project root (own `if is_absolute`) | ok (a third copy of the same rule) |
| apply roots, mapping CSV, gold root | `apply/settings.py:_path`, `ground_truth/build.py:68` | project root | ok; the mapping CSV is a key inside the input view, so it follows the fix |
| review work dir | `review/agent_settings.py:_work_dir` | `project_root.resolve()` | ok |
| VLM key file, schema dir, prompts | `vlm/secret.py`, `vlm/scoring.py:109`, `review/run.py:224` | project root | ok |
| profile file | `cli/main.py:78` | cwd, documented in `--help` (the one legitimate cwd anchor with `--project-root`) | ok, keep |
| `--project-root` itself | CLI argument | cwd, then `.resolve()` | ok; `load_profile`/`check_mode` get it unresolved vs resolved, to unify in `main` |

Plan for item 1: `Storage.input_view` resolves a relative location against `self.project_root` through `profile.paths.resolve_location` (one function, links resolved, absolute and `s3://` unchanged); `decode/run.py:resolve_root` is deleted and its two callers pass the raw root. The root must exist and be a directory (`StorageConfigError` naming the key, so the wrong root is refused at S3 start, not after hours). S3 counts concepts per `keywords_source` and prints it in the run line (`text_file N, csv N, folder_name N`); a folder-mode source where `text_file` is the first precedence and zero text files were read while some concepts exist gets a `warning:` line. Residual: I cannot know from the layout alone that a text file "should" exist (S0 does not list concept files, `exclude_concept_files`), so a legitimately missing file stays a per-concept `folder_name` fallback, now counted.

### Unknowns and failure modes

1. Rows and wall time per stage: the stage state records only `created_at`, file key/size/sha256, no row count and no duration (`storage/state.py`). See question 1.
2. Resumed S5: the `flags` report file stores per-filter `ran`; `_lines` (`flags/run.py:186`) re-renders it on resume, hence `ran` for `ai_metadata`. Fix at render time, the stored report stays as written.
3. `KeyboardInterrupt` with `parallel_stages: true`: the signal is raised in the main thread inside `pool.map`; stage threads cannot be interrupted, and leaving the `with` block joins them. See question 2.
4. `run_id` check: `review_prefix` is in `review/export.py:81`; `main.py` must call one shared validator, not a copy (no drift).
5. Hooks/CI reading changed files: `reads.py` read-rules and digest pins are untouched as no `configs/` or pinned file changes (to be re-checked with `git diff --stat` before handoff).

### Questions (ranked, each with my proposed answer)

1. **Wall time source.** State has no duration; `created_at` gaps are not a duration. Proposal: the CLI measures each step's elapsed time itself (`time.monotonic()` around `step.run()`), printed as measured for this invocation (a resumed stage shows its small re-check time); rows come from the Parquet footers (`num_rows`) of the Parquet files listed by that stage's committed state files (`gpu_pass`, `decode`, `concepts`..., stage names above), read through `read_range`. Rows of a resumed stage are "committed rows". Is a measured per-invocation time acceptable as "no new timing claims"? Alternative: rows only, no time.
2. **Ctrl-C with parallel stages.** Proposal: first Ctrl-C sets a stop flag, no further wave starts; steps not started are `skipped: interrupted`; the step running in the main thread is `failed: interrupted`; running stage threads are waited for (their own commit is atomic, R-031) with a printed notice, a second Ctrl-C leaves immediately (non-zero exit, summary printed, `store.close` still attempted). The stage code has no cancel hook, so I cannot abort a worker thread mid-shard; stage subprocess workers get the same console Ctrl-C themselves. OK?
3. **Missing root.** Refuse in `input_view` (all three callers) rather than in S3 only? Proposal: yes, `StorageConfigError` for a posix root that is not an existing directory.
4. **`docs/run-guide.md` line 43:** reword to "`fit_from_*` keys are written by `fit`; the smoke profile types `features.working_size_long_side: 512` as a load-only value, not measured". The `parallel_stages` default: the profile model has no default (`Bool()` required, `profile/model.py:402`), only `configs/curation.example.yaml:44` sets `true`. Is "no code default; the example profile sets `true`, the key is required" the wording you want?
5. **Where the shared run-id check lives:** move it to a small function in `curation/profile/paths.py` (imported by `review/export.py` and `cli/main.py`)? Proposal: yes; `review_prefix` keeps raising `DecisionInputError` from it.

### Plan, files and finish line

Steps: (1) `input_view` resolution + root check + `resolve_root` removal + S3 keyword-source counts; (2) S5 resume lines; (3) per-stage rows and time in the CLI summary; (4) interrupt handling + run-id argument check; (5) docs; (6) tests, mutants, ruff, cleanup.

Files: `storage/layer.py`, `decode/run.py`, `vlm/stage.py`, `concepts/run.py`, `concepts/discover.py` (counts only), `flags/run.py`, `cli/main.py`, `cli/compose.py`, `cli/outcome.py`, `profile/paths.py`, `review/export.py`, `docs/run-guide.md`, tests under `tests/storage`, `tests/cli`, `tests/concepts`, `tests/flags`.

Finish line: (a) a test starts S3 with a relative root from a different cwd and gets the same discovery digest as from the project root; (b) a resumed S5 prints no `ran`; (c) summary rows show rows and time per stage; (d) a `KeyboardInterrupt` double yields every outcome so far, `failed: interrupted`, exit 3; (e) a bad run id exits 2 before any storage open; (f) run-guide lines changed; (g) pytest and ruff output quoted.

### Configuration impact

No new operational value. Existing keys read: `input.sources[].root` (already read by S0, S1, S7, APPLY; S3 now also resolves it, so `profile/reads.py:103` gains `S3` if the read-rule test requires it), `runtime.parallel_stages`. No new key, so no new override or refusal test column beyond: relative root (override: absolute root unchanged), refusal: nonexistent root. Retained literals: none added (`interrupted` and keyword-source names are protocol-bound output labels).

### Pre-mortem of the new code (how it fails, the test that shows it holds)

| Failure | Test |
|---|---|
| New resolver changes an absolute root (or an `s3://` URI) | `test_input_view_absolute_root_unchanged`, `..._uri_untouched` |
| Symlinked project root: root resolved, children compared after link resolution, a spurious "outside" refusal | symlink project root test (skipped with a reason where the OS forbids links); relative root resolves to the same real directory as via the link |
| Windows drive-relative (`C:folder`) or rooted-no-drive (`\x`) path read as relative to cwd | `looks_absolute` already catches both; test that the new path refuses them like `check_project_dir` |
| Resumed stage now reported as recomputed (or the reverse, `done` shown as `resumed`) | S5 test: second run all `resumed`, a changed threshold gives `done`; `not_run` filter stays `not_run` on resume |
| Row count of a resumed stage read from a stale/partial state | count only files listed by a state that `resume_check` accepts; test with a state whose Parquet is missing: reported unavailable, not 0 |
| Ctrl-C inside a worker pool leaves children/threads | double raising `KeyboardInterrupt` in sequential and parallel mode: summary printed, nothing started after, exit 3; a real-subprocess probe of the decode pool is `not_run` unless a CPU-only tiny one is cheap |
| Run-id check rejects a run id the stages accept (or the opposite) | one shared validator; property test over run ids: CLI accepts iff `review_prefix` accepts |
| New root check refuses a root that exists but is read-through a link | symlinked root test |

Mutants planned (5-10): relative-root join dropped, cwd used again, root-exists check inverted, `ran`→`resumed` mapping removed, `not_run` mapped to `resumed`, interrupted outcome status changed, run-id check bypassed, rows sum off by one file, exit code on interrupt 0.

## Finish

- **reads.py question (item 1 of the finish brief):** `test_a_changed_input_root_makes_s3_recompute_when_it_changes_what_s3_reads` (tests/concepts/test_s3_keyword_sources.py) passes without a code change: S3's input digests already carry what a root yields (concept file bytes via `files_digest`, folder counts, keywords including the root folder's name via the text attempt), so a root that changes S3 outputs recomputes S3 and a root that yields equal inputs changes nothing. No rule added; a comment at `profile/reads.py:103` records it. A first version of the test failed only because my harness used a constant text attempt and counts digest; fixed in the test, not in the code.
- **Mutants (item 2):** `.tmp/T-FUP3/mutate.py`, 11 mutants, one narrowest test file each, run sequentially through the limiter. The script prints only at the end, so M1 to M3 ran to completion but their results were not captured; M4 was still running when the 50-minute budget ended and the run was stopped by task ID. **Killed of 11: unknown (0 confirmed). `not_run`.**
- **Tests:** `tests/concepts/test_s3_keyword_sources.py` 5 passed on the formatted tree. The other touched files (tests/cli, the S5 file, storage input-root, `test_config_key_effect.py`) were not re-run on the formatted tree: `not_run`.
- Follow-up kept out of scope: `concepts/tree/review.py` run-id rule.

## Fix round 1 (review `.tmp/rfup3/review.md`: P2-1, P3-1, P3-2, P3-3, P3-5)

- **P2-1** cause: `tests/stages/test_pass.py` lines 151, 655, 714 replaced `store.input_view` with `lambda loc:` doubles, so the new `what=` keyword raised `TypeError`. Change: the three lambdas take `**kw` and forward it to the real view call. Bug class: Grep of `input_view` over `tests` and `src` finds doubles only in that file (no `def input_view`, no `input_view=` stand-in elsewhere); the other widened signatures are compatible by default arguments (`execute(..., timings=None)`, `Step.stages=()`, `_lines(..., resumed=False)`, `SourceReport.keyword_sources`). Why my run missed it: my only broad run was cut at ~71% by the harness before reaching `tests/stages` and I read "no F seen" as a pass; later re-runs were stopped, so it was never run (not a pass).
- **P3-1** cause: `pool.shutdown(wait=False)` does not stop non-daemon stage threads; `concurrent.futures` joins them at exit. Change: comment, stderr notice, docstring and `docs/run-guide.md` now say the summary prints at once and the process ends when the running stages stop; no daemon threads (a stage teardown could be skipped).
- **P3-2** cause: `Storage.project_root` stored as given. Change: `fspath.resolve` once in `Storage.open` (before scratch, data root and object client use it) and in `Storage.__init__`. Tests: `test_a_relative_project_root_is_resolved_once_when_the_storage_is_opened`, `test_a_directly_built_storage_also_holds_an_absolute_project_root`.
- **P3-3** cause: the run-id rule was the character set only; `Storage.open` also applies the portable-name rule. Change: one copy of that rule in the leaf module `src/curation/components.py` (`component_problem`, `MAX_COMPONENT_BYTES`); `storage.keys.validate_component` calls it; `profile.paths.run_id_problem` applies charset then `component_problem`, so `a.`, `CON`, `nul.txt` and a 300-byte id are refused at argument time (exit 2); no import cycle (the module imports nothing from the package). `review_prefix` and the CLI raise the returned message. Tests: the four ids added to the argument-time refusal test; the property test also asserts every id the CLI accepts passes `validate_component`.
- **P3-5** `mutate.py` M7 pattern fixed to the formatted tree; the line in `compose.py` was also reflowed (comment above, `running = [s]` on one line).
- **Mutants (final bytes, one narrow test file each):** M7, M12 (`Storage.__init__` keeps the root as given), M14 (trailing dot allowed), M15 (run id skips the name rule), M16 (device names allowed): 5 of 5 KILLED. M1 to M6, M8 to M11 (earlier round): not re-run, results never captured.
- **Tests on the final bytes:** narrow set (tests/stages/test_pass.py, storage input-root, keys, input-view wiring, input keys, tests/cli, tests/flags/test_s5_stage.py, concepts s3 keyword sources and discover): 249 passed, 4 skipped, 1 ERROR. The error is the session teardown of the `moto_endpoint` fixture (`tests/storage/storage_fixtures.py:64`, a `storage-*` thread still alive at session end), reported on whichever test ends a worker (first on `test_s3_finds_...`, then `test_text_file_with_bom_...`); every file passes when run alone (`test_rvw_export.py` 26 passed alone). One cause was mine (a directly built `Storage` in a new test; its two pools are now closed); the remaining one is **not isolated** (cause unknown: not shown to be pre-existing or mine).
- **Not run to completion (`not_run`, not "no F seen"):** the requested full sets (storage, cli, flags, concepts, stages, vlm, review, decision, export, fit, ground_truth, three profile files). Two attempts crawled on the shared machine (4% and 12% after 25 to 30 minutes) and were stopped by task ID.

## Steps

Step 0 approved by the PM with answers 1-5 as proposed (QA FEEDBACK).

1. Item 1: `Storage.input_view(location, *, what)` resolves through `profile.paths.resolve_location(project_root, ...)`, refuses a drive-relative or foreign-rooted path and a posix root that is not a directory (key path in the message); `decode/run.py:resolve_root` deleted, S0/S1, S7 and S3 pass the raw root. S3 counts `keywords_source` per source (`SourceReport.keyword_sources`, printed as `keywords from ...`) and `keyword_source_warning` adds a `warning:` when text files are enabled, none was read and some concept fell back.
2. Item 2: `flags/run.py:_lines(report, resumed=True)` shows a filter that ran when the table was computed as `resumed` (flag count kept); `not_run`/`disabled` stay as stored; the stored report is unchanged.
3. Item 3: `cli/rows.py` (committed rows from Parquet footers of the files listed by committed state files; any problem reads `unavailable`, never 0), `compose.py` measures each step with `time.monotonic()` and adds one line per step: `committed rows ...; elapsed this invocation X s`.
4. Item 4: `compose.run_steps` catches `KeyboardInterrupt` (sequential: running step `failed: interrupted`, others `skipped: interrupted`; parallel wave: first Ctrl-C waits for the stage threads, a second leaves), always leaves a `failed` outcome, exit 3; `profile.paths.run_id_problem` is the one run-id rule (CLI `type=` at argument time, exit 2; `review_prefix` keeps `DecisionInputError`).
5. Docs: `docs/run-guide.md` (relative paths, summary lines, run id, Ctrl-C and its residual, `parallel_stages` required, `fit_from_*` wording, exit codes 2 and 3).
**Results at the budget stop (honest):** new tests passed before the final `ruff format` (storage 10 with 1 skipped for no symlink right, concepts 4, cli 17, S5 1). One run of tests/cli, storage, flags, concepts, profile, vlm, review, stages, decision reached about 71% (3161 passed, 0 F/E) before the harness cut it at 10 min; two re-runs crawled on a saturated machine and were stopped by task ID, so the rest of those sets on the formatted tree is `not_run`. ruff check clean, mypy clean on changed src and new tests, `ruff format` applied to changed files only. Mutants: script `.tmp/T-FUP3/mutate.py` (11 mutants) written, 0 run (first one waited ~30 min for a test slot): `not_run`. Also `not_run`: symlinked project root (skipped here), a real-signal Ctrl-C in a live decode pool. Noticed, not done: `profile/reads.py:103` lists `input.sources[].root` for S0, S1, S7, APPLY but not S3, which also reads it (hash scope question for the PM); `concepts/tree/review.py:review_prefix` has its own run-id rule.

6. Tests: `tests/storage/test_storage_input_root.py` (10), `tests/concepts/test_s3_keyword_sources.py` (4), `tests/cli/test_curate_fup3.py` (17 incl. Hypothesis run-id property), one S5 test; `test_command_line_refusals` updated (bad run id is now exit 2, SystemExit, by design of item 4).

## AUTO PROGRESS [tfup3-review] 2026-11-13T08:21:48+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\image-curation-pipeline\.tmp\worktrees\tfup3):
  - `## tfup3`
- last changed files: `D:\Project_github\image-curation-pipeline\.tmp\worktrees\tfup3\.tmp\rfup3\probe2.py`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\tfup3\.tmp\rfup3\review.md`; `D:\Project_github\image-curation-pipeline\.tmp\worktrees\tfup3\.tmp\rfup3\probe1.py`
- last assistant text: Set (c) finished: 1220 passed, 3 skipped, 0 failures. The two tests I was told to watch in 'tests/fit' pass. I'm now running the (a) directories one by one to find the slow ones.
