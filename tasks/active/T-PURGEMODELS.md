# T-PURGEMODELS: finished pytest base temps removable by `purge_tmp.py` (decision 321, R-031, standing rule S37)

## Task brief

- **Task name:** T-PURGEMODELS
- **Responsible role:** dev (code, tests only)
- **Goal:** a finished pytest base temp holds no directory name that `purge_tmp.py` protects, so `purge_tmp.py` dry run then delete succeeds on it; the guard is not changed.
- **Done check:** (1) fresh base temp after the affected test sets: a scan with the guard's own `_protected_name` finds no protected directory; (2) `purge_tmp.py base-temp create`, pytest into it, then `purge-children` removes it; (3) new test passes; checks clean.
- **Scope:** `tests/**` helpers, conftests and tests; `tools/agent-workflow/tests/**` conftest and tests. **Out of scope:** `purge_tmp.py`, `src/`, `configs/`, trees outside the worktree.
- **Step budget:** about 15 tool calls for Step 0 (used about 14).
- **Current status:** Step 0 written; waiting for PM.

### Configuration impact

None for production: no `src/` or `configs/` change. Test-only values: the model folder name the tests pass as `paths.models_dir` (already a validated profile value, `Str(kind="project_dir")`, `src/curation/profile/model.py:555`). Test-only literal class: `test-only`.

## Step 0

### RCA (confirmed from code and from the stuck trees)

**Guard** (`tools/agent-workflow/purge_tmp.py:73-80,318-377`): `PROTECTED_NAMES = {pm-state, pm-archive, models, .venv, runs, .secrets, cli-jobs}`, pairs `(agy-work,_results)`, `(.tmp,tools)`, compared case-folded at any depth. `_find_protected` refuses the whole target when a nested directory has such a name, except `.secrets` and `models` that hold only `README.md` regular files (`PLACEHOLDER_DIRS`, line 365). A directory with model files, a key file or any other entry is refused. (Only the exact name `.venv` is protected, not `.venv*`.) The verified-base-temp exception (line 352) needs a PM-ledger marker, which a worker never has.

**Confirmed cause:** the fixtures give a fake project root a model store literally named `models`, or credential/state directories literally named `.secrets`, `runs`, `.venv`, `pm-state`, `cli-jobs`, and nothing removes them when the session ends. Measured on the stuck trees in the main checkout `.tmp/` (read-only `find`, only the directory names counted):

| Stuck path pattern (under `bt/popen-gwN/`) | Count | Creator |
|---|---|---|
| `gN/p/models`, `fN/p/models`, `dN/p/models`, `cN/p/models`, `rN/p/models`, `gN/p/N/models` | 516, 307, 206, 126, 15, 12 | session roots `mktemp("g"/"f"/"d"/"c"/"r") / "p"` of the conftests, filled by `gp_helpers.write_model_files` (`tests/gpu_pass/gp_helpers.py:80`, `root / "models" / id / "weights.bin"`), called from `gp_values` (line 196) and by tests (see D1) |
| `test_a_bad_value_is_refused_wiN/models`, `test_a_missing_field_is_refuseN/models` | 35, 12 | `tests/concepts/test_s3_settings.py:17` (`ROOT = Path(".")`, the temp cwd) through `c_helpers.s3_values` (`tests/concepts/c_helpers.py:270`) -> `gp_values` -> `write_model_files(Path("."))` |
| `rN/p/.secrets`, `rN/project/.secrets` | 143, 91 | `tests/storage` (`storage_helpers`, `write_key_file`, `test_storage_object.py:148`) and `tests/vlm` (`test_vlm_secret.py:40-89`, `vlm_helpers.py:119`) |
| `.../root/.venv`, `root/.secrets`, `root/wt/.secrets`, `prop*/.tmp/pm-state`, `wt/cli-jobs`, `wt/runs`, `guard-repo*/runs` | many (pm-ck12 base temp) | `tools/agent-workflow/tests` (hooks, `setup_project`, `cli_worker`, `purge_tmp`, write-guard tests build fake checkouts) |

Why `models` is only a fixture choice: `paths.models_dir` is a free validated project directory (`artifacts.py:39-44`, `settings.py:313`); nothing asserts that a test root must call it `models`. The profile example sets `models_dir: models` for the real checkout only. The literal is hard-coded twice in `gp_helpers` (creation line 80 and value line 181) and then repeated by readers (D1).

Why `.secrets` and the others need the literal: `check_secret_path` and the credential loaders require credential files under `.secrets/` (a production safety rule, `tests/profile/test_paths.py:133-157`); the `tools/agent-workflow` tests exercise guards keyed on exactly these names. Renaming them would change what the test proves.

### Affected fixtures and fix per fixture

| Id | Where | Name | Fix | Why |
|---|---|---|---|---|
| D1 | `gp_helpers.write_model_files` + `gp_values` (`models_dir`), and every direct reader of `root / "models"`: `test_adapters_tiny.py:70,102,223`, `test_download.py:56,57,69,130,975`, `test_models_files.py:29,83`, `test_pyiqa_adapter.py:63,176`, `test_s2_adopt_pass.py:40`, `test_t008b_text_signal.py:53`, `test_t008c_nudenet.py:61`, `test_checkout_guard.py:70-85` (its `repo / "models"` there is a fake repo, see D3), `tests/concepts/test_text_adapter.py:77,80,150`, `c_helpers.py:276` (`"path": "models/siglip2-so400m"`), `test_a4_s3_pair.py:42` | `models` | Add one constant in `gp_helpers` (`MODELS_DIR = "model-store"`, `test-only`), used by creation, by `paths.models_dir` and by every reader; no source change. | Profile allows any project directory; this is the main 1.4 GB cause. |
| D2 | `tests/profile/test_paths.py:78-81` (`check_project_dir(root, "models")` on a `mkdir`'d dir) | `models` | Use the constant name (or any non-protected name); the test is about "an existing project directory is accepted", not about the name. | Fixture choice only. |
| D3 | `tests/gpu_pass/test_checkout_guard.py:26-85`, `tests/checkout_guard.py:21` | `models` | Keep the literal: these tests assert the guard of the real `models/` tree of a fake repo. Teardown removal (D5). | The name is the subject of the test. |
| D4 | `.secrets`: `tests/vlm/test_vlm_secret.py`, `vlm_helpers`, `tests/storage/*` (`write_key_file`), `tests/gpu_pass/test_download.py:195`, `tests/profile/test_paths.py:133-178` | `.secrets` | Keep the literal; teardown removal (D5). | Production rule requires the name. |
| D5 | New one helper `tests/protected_names.py` plus an autouse session fixture in `tests/conftest.py` and in `tools/agent-workflow/tests/conftest.py`: at session end (per xdist worker, its own `tmp_path_factory.getbasetemp()` only) walk the base temp, never entering a link, and remove every directory whose name the guard protects. The names come from the guard itself (`purge_tmp.PROTECTED_NAMES`, `PROTECTED_PAIRS`, loaded by `importlib` as the agent-workflow tests do), so a name added to the guard is covered automatically. Removal checks: the resolved path is inside the base temp, never the base temp or an ancestor, no link entered or followed, bounded (entry-count limit, then fail the fixture instead of looping), removal through `shutil.rmtree` with a read-only clearing `onerror`. Names only are used: contents are never read or printed. | `.secrets`, `runs`, `.venv`, `pm-state`, `cli-jobs`, `models` (D3), `pm-archive` | Per-fixture teardown would need ~20 edits and misses new tests; one sweep tied to the guard's own list closes the bug class. A single fixture (not a `purge_tmp.py` bypass) acts only on the test session's own temp tree. | Covers tests that must keep the literal and any future one. |
| D6 | `tools/agent-workflow/tests/test_purge_tmp.py` and other agent-workflow tests that build fake checkouts | all protected names | Same D5 sweep. No test there asserts a protected tree remains after the session. | They must keep the names (the guard is the subject). |

Not touched: `purge_tmp.py`, no exception list, no "inside a pytest base temp" bypass, no flag.

### Risks and unknowns

1. Tests asserting the literal default `models` layout: D1 touches about 15 files. Risk: a test compares a path string such as `"models/siglip2-so400m"` (`c_helpers.py:276`, `test_a4_s3_pair.py:42`); each is moved to the constant, the run of `tests/gpu_pass`, `tests/concepts`, `tests/profile` proves it. Tests of the **shipped** profile (`configs/`, `models_dir: models`) must keep reading the real value: they load the profile and do not create the directory.
2. Session-scope fixtures sharing a root (`p`): the sweep runs after the last test of the worker, so a later test in the same worker still sees its dir. A worker that is killed leaves its tree: only a clean exit is covered (`not_run`: a hard kill).
3. Windows: read-only files and long paths when removing; `shutil.rmtree` with an `onerror` that clears the attribute; paths in the worktree base temp are short (`.tmp/pm9/bt`).
4. Deleting a `.secrets` test dummy: name-only, contents never read; these are tests' owned dummies (AGENTS section 6).
5. Hook/CI reading `tests/conftest.py`: the existing `_checkout_is_left_untouched` fixture stays first; the new fixture is added after it.
6. Concern for the PM: the sweep removes protected-name trees from the test's own base temp, which is not the same as weakening `purge_tmp.py`; stated here so it is not read as a bypass.

### Questions (ranked, each with a proposed answer)

1. Is one sweep fixture (D5) plus renaming where allowed (D1, D2) acceptable, rather than only per-fixture teardown? **Proposed: yes.**
2. Constant name `MODELS_DIR = "model-store"` in `tests/gpu_pass/gp_helpers.py`? **Proposed: yes (any non-protected name).**
3. Import the protected names from `purge_tmp.py` (tests depend on the tool) rather than copy the list? **Proposed: import, so the new test stays in step with the guard.**

### Plan

1. Task file Step 0 (this). 2. D1 + D2: constant and readers; run `tests/gpu_pass`, `tests/concepts`, `tests/profile` through `test_slot.py` (`-n 2`, basetemp `.tmp/pm9/bt`). 3. D5 helper, conftest fixtures (`tests`, `tools/agent-workflow/tests`), new test `tests/test_protected_names_swept.py` (builds a base temp subtree with each protected name, runs the sweep, asserts none remain, a link is not entered, the base temp itself and a sibling are kept). 4. Mutants (3 to 5: skip the walk, enter links, drop one name, remove the base temp itself, wrong containment). 5. Before/after: run the same sets, scan the base temp with `purge_tmp._protected_name`; `base-temp create` then `purge-children` dry run/removal in the worktree; GB written stated. 6. mypy (both platforms), ruff check, ruff format --check on changed files; remove `.tmp/pm9`.

Finish line: after the affected sets, `0` protected names under the base temp; `purge_tmp.py` removes it with exit 0; before (current tree: counts above) vs after recorded here.

### Before evidence

The counts in the RCA table (main checkout `.tmp`, read-only `find` of directory names, `*/bt/*` paths, base temps `pm-mt-0318`, `pm-ck12`, `testfix/.tmp/fr*`). Nothing under them was deleted or read.

## Steps

Step 0 approved (D1 to D6). PM notes: sweep acts only on `getbasetemp()`, refuses a base temp not below the project's `.tmp`, never prints names under `.secrets`, never reads contents; tests for the refusal and for a link removed as an entry.

1. D1/D2: `MODELS_DIR = "model-store"` in `tests/gpu_pass/gp_helpers.py` (creation, `paths.models_dir`, 11 readers in `gpu_pass`, `concepts`; `test_paths.py` uses `store`). Left on purpose: string-only `models/alt`, `models/qwen-v`, `models/mine` (never created) and the fake-repo `models` of `test_checkout_guard.py` (D3, the name is the subject).
2. D5/D6: `tests/protected_names.py` (sweep through the guard's own `_protected_name`, `_is_link`, `_checked_identity`, `_remove`; refusals: link in spelling, not below `<root>/.tmp`, inside a protected tree, guard of another checkout, more than `MAX_ENTRIES` (test-only 1,000,000) entries, a removal that failed; `.secrets` detail lines hidden). Session fixture `_base_temp_holds_no_protected_name` in `tests/conftest.py` and `tools/agent-workflow/tests/conftest.py` (loads the helper by path).
3. New tests `tools/agent-workflow/tests/test_protected_names_swept.py` (21 tests; 1 real inner pytest run of `tests/vlm/test_vlm_secret.py` with the sweep switched off by a labelled plugin as control, then as shipped). **Deviation from Step 0:** placed under `tools/agent-workflow/tests/`, not `tests/`, because CI runs `tests/<group>` one by one and would never run a top-level `tests/test_*.py`.
4. Lint: first `ruff check` found I001 in `tests/conftest.py` and `ruff format --check` 2 files; fixed by hand.

5. Mutants on a scratch copy (5 files copied, ~0 GB; `tools/agent-workflow/tests/test_protected_names_swept.py`, `-n 0`, baseline `20 passed, 1 deselected`; the deselected test runs the real inner pytest and is covered by the set run below):

| Mutant (in `tests/protected_names.py`) | Result |
|---|---|
| M1 protected-name links kept (skip link removal) | killed (1 failed) |
| M2 no containment below `.tmp` (wrong containment) | killed (2 failed) |
| M3 no link/spelling check (enter links) | killed (1 failed) |
| M4 does not descend (skip the walk) | killed (13 failed) |
| M5 failures swallowed | killed (1 failed) |
| M6 `.secrets` detail lines shown | killed (1 failed) |

   "Drop one name" is covered by `test_every_protected_name_is_removed_at_any_depth` (parametrised over the guard's own list, so a dropped name is a failing case); "remove the base temp itself" by `test_the_sweep_refuses_the_project_root_itself_and_the_tmp_directory` plus `find_protected` never listing `base`; both were not mutated separately (`not_run`).

6. Before / after (venv `.venv` of the main checkout, `-n 2`, `test_slot.py`, one command at a time, `-p no:cacheprovider`, `.tmp/pm9/bN` base temps; scan = the guard's own `_protected_name`, links not entered):

| Set | Result | Protected names left |
|---|---|---|
| `tests/gpu_pass` | 695 passed, 14 skipped | 0 (7281 dirs) |
| `tests/concepts` | 5 failed, 480 passed (see Noticed: Windows 260-char path) | 0 (20031 dirs) |
| the 5 failed, rerun `-n 0` | 8 passed | 0 |
| `tests/profile` | 2205 passed, 2 skipped (602 s) | 0 (11830 dirs) |
| agent-workflow: swept, purge_tmp, setup_project, cli_worker, hook_robustness, guard_settings, write_guard_cd_drive, clean_checkout | 423 passed, 1 skipped | 0 (2675 dirs) |
| **Before** (stale `.tmp/pm9/bt` left by the crashed builder, pre-sweep) | `purge-children .tmp/pm9 bt` -> `refused bt: protected tree ...\project\.secrets`, exit 0, nothing removed | 2 |
| **After**: `base-temp create .tmp/pm9/fin` (exit 0), pytest `tests/gpu_pass` into `fin/bt` (695 passed, 14 skipped), scan 0 | `purge-children .tmp/pm9/fin bt` -> `removed bt (0.14 GB)`, **exit 0** | 0 |

   Main-checkout trees from the RCA were not touched (before counts in the RCA table). GB written: about 0.14 to 0.2 GB per base temp, all removed.
7. Lint: `ruff check --no-cache tests tools/agent-workflow/tests` -> `All checks passed!`; `ruff format --check` -> `408 files already formatted`; `python -m mypy` -> `Success: no issues found in 576 source files`; `python -m mypy --platform linux` -> same. Not applicable: configs sweep, `test_config_key_effect`, digest-pin suites (no `src/`, `configs/` change); `test_evidence_hash_scopes`, `test_json_depth` do not exist.

## Configuration audit (test-only)

| Row | Value | Class | Config, example, override test, refusal test |
|---|---|---|---|
| `MODELS_DIR = "model-store"` (`tests/gpu_pass/gp_helpers.py`) | test model folder | `test-only` | passed as validated `paths.models_dir`; override: the gpu_pass/concepts sets run with a non-default value; refusal: existing `tests/profile/test_paths.py` cases |
| `MAX_ENTRIES = 1_000_000` (`tests/protected_names.py`) | sweep bound | `test-only` | refusal test `test_a_runaway_tree_fails_instead_of_being_swept` |
| `.secrets`, `runs`, `.venv`, `pm-state`, `cli-jobs`, `models` literals kept in tests | guard/credential rule subjects | `test-only` | removed at session end by the sweep |

No `src/` or `configs/` value changed; no hidden default, no unclassified literal added.

## Handoff

- **Current status:** done and verified on the final bytes: after the affected sets 0 protected names; `purge_tmp.py` removes a base temp filled by `tests/gpu_pass` with exit 0; ruff, format, mypy (both platforms) clean; 6/6 mutants killed. Uncommitted in worktree `purgemodels`.
- **What was already done:** D1/D2 rename, D5/D6 sweep helper + two session fixtures, 21 tests (Steps 1-4), mutants, before/after, lint (Steps 5-7).
- **What the next agent must do:** PM: review, commit, integrate. Optional: reviewer probes a hard-killed worker (`not_run`: only a clean exit is swept).
- **What must not be repeated:** do not re-run the full sets; do not add a `purge_tmp.py` exception; do not rename the `.secrets`/`runs`/`.venv`/`pm-state`/`cli-jobs` literals the tests need.

### Worker completion

Done check met (counts above). Not run: GPU, models, hard-kill of a worker, separate mutants for "drop one name" and "base temp itself". `.tmp/pm9` removed.

## Noticed, not done

- `tests/concepts` (`test_refscore.py::test_b3`, `test_s3_overlap.py::test_equal[1|2]`, `test_fault[die|hang]`) fail with `StorageKeyError ... 260 characters, over the Windows limit of 259` under `-n 2` in this worktree (path `...\.tmp\worktrees\purgemodels\.tmp\pm9\b2\popen-gwN\...` is 1 char over); they pass with `-n 0` and a shorter path. The key path has no models folder, so this change did not cause it; the tests need shorter names or a shorter base temp on deep worktrees.

- The shell `cd` to the main checkout in two read-only `find` calls moved the harness working directory; further commands use the worktree.
- `purge_tmp.py` protects only the exact name `.venv`, not `.venv*` as the brief assumed (documented here; the guard is out of scope).

## PM integration (2026-11-19)

- Review: Gemini 3.8 Flash PASS (lite lane, decision 329), two P3, not fixed: (1) in `tests/conftest.py` the sweep fixture is defined before `_checkout_is_left_untouched` (Step 0 risk 5 said after); its teardown therefore runs last; harmless because the sweep only touches the session's own base temp, recorded as a deviation; (2) the "guard of another checkout" refusal (`tests/protected_names.py:77`) has no dedicated test. Report `.tmp/agy-work/_results/purgemodels-gem1.json` (main checkout).
- The five `tests/concepts` path-length failures are rechecked in the wave's group run from the main checkout (shorter paths).
