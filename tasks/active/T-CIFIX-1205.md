# T-CIFIX-1205: fix every failure of CI run 47479179680 (main c3dea858)

Kind: code. R-IDs: R-030, R-031. Decisions 75-77, 710, 713. Implementation command: given (decision 77).

## Step 0 (approved by the brief)

- Unknowns: which call raised WinError 5 in the GT crawl writers (the write pool strips the worker traceback, `src/curation/storage/pool.py:494`).
- Plan: (1) e2elarge specs, (2) reserved-words containment test, (3) torch probe test, (4) Windows retries / path length / GT. Finish line: each class red then green, lean tests, lint, mypy, mutants.

## Configuration impact

No source default, literal or profile schema changes. Experiment specs gain the required `storage.posix.filesystems`
(decision 713), with the example value from `configs/curation.example.yaml:72`. Test fixtures: GT `replace_retries` moves to
the stage/fit fixture values (test-only).

## Configuration audit

| Value | Where | Class | Validated / refusal test |
|---|---|---|---|
| `storage.posix.filesystems` in `experiments/e2elarge/corpus.{example,smoke,e2elarge}.yaml` | experiment profile | configurable | `storage/settings.py:251` refuses missing key (CI log: `StorageConfigError ... missing`); override and refusal: `tests/storage/test_storage_config.py:63,92` (existing) |
| `replace_retries {max: 6, backoff_s: 0.02}` in `tests/ground_truth/gt_helpers.py` | test profile | test-only | same values as `tests/stages/stage_helpers.py:44`, `tests/fit/fit_helpers.py:140` |

## Per class

1. **e2elarge (82 errors, all platforms).** Cause: the corpus specs' `storage` block predates decision 713, so
   `CorpusSpec.storage_settings` (`experiments/e2elarge/spec.py:372`) gets no `posix.filesystems`. Red: CI log
   `settings.py:31: StorageConfigError: storage.posix.filesystems is missing from the profile` (85 frames via
   `spec.py:372`; not re-run red locally). Fix: the key in the 3 corpus specs (extras and AL specs inherit or overlay).
   Sweep: every experiment YAML with a `posix:` block; `experiments/aigc_pilot.*.example.yaml` are overlays over a full
   profile (not affected; their tests were green on CI).
2. **`test_reserved_words.py:311` (all platforms).** No word or literal involved: T-AF-05 made
   `ground_truth.output.root` data-rooted on purpose (`src/curation/profile/model.py:1565`, documented in
   `docs/stages/G-ground-truth.md`), so the test's escaping link at `<project>/gt_link` was off the resolved path. Red
   locally. Fix: the link sits under the data root; the check is unchanged and still fails without containment (mutant 2).
   Sweep: only this test failed on CI.
3. **`test_pf014_solver_synchronization.py:7` (CI without torch).** Cause: module-level `import torch`. Red: CI log
   `ImportError while importing test module` (fit-vlm, all 4 jobs; local venv has torch, so not reproducible here).
   Fix: `torch = pytest.importorskip("torch")` after the imports (pattern `tests/probe/test_probe_units.py:140`). Sweep:
   no other `test_*.py` under `tests/` or `experiments/` imports torch at module level without `importorskip`.
4. **Windows.**
   - Store retries `0 == 4` (red locally): T-ANCHORWRITE replaced `os.replace` with `AnchoredDir.rename` in the writer
     (`src/curation/storage/posix.py:159`, decisions 697, 699-701) on purpose; the tests patched `os.replace`. Fix: patch
     `anchored.PlatformDir.rename` (pattern `tests/storage/test_storage_posix.py:65`). Production retry still counted
     (`posix.replace.retries >= 4` passes).
   - AF-23a `ConceptsError` (red locally): CI detail `the path for key 'shards/.../concept_text/...' is 260 characters,
     over the Windows limit of 259`. Production refuses correctly; the test root (30-character test-name folder) exceeded
     the ~100-character root budget (`tests/concepts/test_s3t_stage.py:854`). T-AF-23a had not run on Windows CI before.
     Fix: `tmp_path_factory.mktemp("c")` (pattern `tests/concepts/conftest.py:50`).
   - GT `PermissionError [WinError 5]` (not reproduced locally: GT files 144/144 serial and 165/165 with `-n 2`): flaky,
     a different test per Python version, raised inside the parallel crawl writers (`build.py:229-236`); the worker
     traceback is stripped. GT fixture ran `replace_retries {max: 3, backoff_s: 0.0}`, the setting T-P3BATCH2 item 8
     diagnosed as losing Windows sharing bursts. Fix: the item 8 values. **Production cause unproven** (see Limits).

## Checks

- Lean set (decision 710, `-n 2`): `experiments/e2elarge`, the 6 failing test files, `tests/ground_truth` (importers of
  `gt_helpers`): **1346 passed, 5 skipped** (symlink privilege / chmod on Windows) in 401 s.
- Mutants (scratch `src` copies, `-o pythonpath=<copy>`): M1 `posix.py:164` retry predicate -> `False`: both retry tests
  fail with the injected PermissionError (killed). M2 `rules.py:2023` data-rooted containment -> `None`: reserved-words
  test fails (killed). No production line changed, so these guard the retargeted tests.
- `ruff check`: All checks passed! `ruff format --check`: 6 files already formatted.
- mypy win32 and linux: `Found 31 errors in 3 files`: `tests/concepts/test_refscore.py` (15) and `test_refsel.py` (5),
  unchanged and imported, and `tests/concepts/test_af23a_pf001.py` (12) on its untyped helpers (`def write(*args,
  **kwargs)`, unannotated `monkeypatch`), present before this change; not compared against HEAD (`not_run`).
- Configs sweep, `test_config_key_effect.py`, digest pins: `not_run` (no `configs/` profile key or hashed record changed).

## Limits

- GT WinError 5: only the fixture retry values changed; whether a production anchored call without retry
  (`retire_record` rename/unlink, `delete`, `_publish_new` rename, `create_file`) is the source is not proven. Next CI
  run shows whether the burst is ridden out.

## Noticed, not done

- `pool.py` strips worker tracebacks, so CI cannot show the failing frame of a pooled write.
- `tests/fit/test_fit_f079_combine_rollback.py`, `tests/fit/test_fit_run.py`, `experiments/aesthetic/test_*` still patch
  `os.replace`; green on CI, but they may no longer reach the writer path.

## Handoff labels

- **Current status:** all 4 classes fixed in tests/experiment specs; lean set green on Windows; not committed.
- **What was already done:** root causes above; lint, format, mutants; scratch removed.
- **What the next agent must do:** PM: commit; next CI run confirms Linux (classes 1-3) and the GT burst fix.
- **What must not be repeated:** do not search for a reserved word in class 2; it is the T-AF-05 data-rooted change.
