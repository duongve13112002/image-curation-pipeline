# T-012e: a test writes into the checkout's `models/`

## Task brief

- **Task name:** T-012e tests write into the real `models/` (R-030; AGENTS.md section 6, section 7).
- **Responsible role:** dev (Claude Code, worktree `.tmp/worktrees/t012e`, branch `t012e` from main `75580ff`).
- **Task difficulty and assigned model:** small test-only fix plus a class guard; Sonnet 5.5 (as launched; effort not set by the agent).
- **Preloaded skills:** config-audit.
- **Current status:** fix and guard written; verification in the report below.
- **What was already done:** nothing before this task.
- **Expected output:** goal: no test writes into the checkout it runs in; done check: `models/` of the worktree lists the same files before and after `tests/gpu_pass tests/profile ... -n 2`; the guard has a test that proves its refusal. Scope: `tests/` only plus the `known-first-party` and `mypy_path` lines of `pyproject.toml`.
- **Constraints and security cautions:** nothing under `models/` deleted; no Git writes, no network, no GPU, no `.secrets/`.
- **What must not be repeated:** the RCA (below); stray-file attribution.
- **Ignored evidence paths:** `.tmp/t012e/` (run logs, before/after lists; removed at handoff).

### Step 0 (short RCA replaces it; the symptom is proven)

Unknowns: which test; how its root resolves; why nothing refused it. Plan: add a refusing guard, run the suites, read the first failure, fix the callers, prove with before/after listings and mutants.

### Research required before code

None: project-owned test code, no external API (pathlib, pytest `monkeypatch.chdir`, `os.walk` are standard and used in the repository already).

### Configuration impact

None: test-only. No profile key, schema, example profile, default or digest changes. Literals added: `GUARDED_TREES = ("models", ".cache", "data")` and the allowed `.tmp` folder in `tests/checkout_guard.py` are `test-only` (they mirror AGENTS.md section 6, they are not deployment choices).

## RCA

**Writer:** `tests/gpu_pass/gp_helpers.py:write_model_files(root)` writes `<root>/models/<id>/weights.bin` (bytes `f"weights of {id}" * (n+1)`) for the five ids of `MODEL_IDS`. `gp_values(root)` calls it whenever the caller passes no `models=` registry.

**Caller that passes the checkout:** three test modules of `tests/concepts` use `ROOT = Path(".")` (a relative path) and build settings with `c_helpers.s3_values(ROOT)` -> `gp_values(root)` -> `write_model_files(root)`:

- `tests/concepts/test_s3_settings.py:17` (`ROOT`, used by `load()` and five direct `s3_values(ROOT)` calls; about 87 tests),
- `tests/concepts/test_discover.py:44` and `:201` (`s3_values(__import__("pathlib").Path("."))`),
- `tests/concepts/test_a4_s3_pair.py:17` (`ROOT`, `qwen_values()`).

`Path(".")` resolves against the working directory. Pytest is started from the project root, so the "temporary project root" of these settings-only tests was the checkout, and the tiny files landed in `<checkout>/models/<id>/weights.bin`. Found by running the suite with a refusing guard: 87 failures, all `CheckoutWriteError` at `gp_helpers.py:41` with `path = WindowsPath('.')`.

**Why nothing refused it:** (1) no check existed that a test root lies outside the repository; (2) `gp_values` documents "no tiny test files are written under `root`, which matters for the real project root" and relies on each caller passing `models=` (only `test_real_models.py` does); (3) the files are valid, tiny, and the settings tests assert only on values, so no assertion noticed an extra file; (4) `models/` is Git-ignored, so `git status` never showed it.

**Not the cause (read and cleared):** `tests/gpu_pass/test_t008c_nudenet.py:59-69` (`_entry` writes `models/nudenet-test/...` below a fixture root; the stray list has no `nudenet-test`), `tests/profile/profile_helpers.py:158` (strings only: `READY_VALUES[...files[0].path]`, no file is written), `tests/gpu_pass/test_models_files.py:295` (writes `folder/weights.bin` under the `root` fixture).

**Stray files attributed (main checkout, for the PM to remove; I removed nothing).** Size and bytes checked equal to what the helper writes (`f"weights of {id}" * n`, n = position in `MODEL_IDS` + 1):

| File (main) | Size | Helper bytes | Equal |
|---|---|---|---|
| `models/siglip2-so400m/weights.bin` | 25 | 25 | yes |
| `models/sscd-disc-mixup/weights.bin` | 52 | 52 | yes |
| `models/topiq-nr/weights.bin` | 57 | 57 | yes |
| `models/freepik-nsfw/weights.bin` | 92 | 92 | yes |
| `models/watermark-siglip2/weights.bin` | 140 | 140 | yes |

The T-010 worktree has the same five names (`.tmp/worktrees/t010/models/<id>/weights.bin`; sizes not read). The brief's "25 to 140" matches; `topiq-nr` is 57 (19 chars x 3), not a different file. The real model files in the same folders (`config.json`, `model.safetensors`, `.cache`) are not touched by the helper and must stay.

## Fix

1. `tests/checkout_guard.py` (new): `refuse_checkout_target(path)` raises `CheckoutWriteError` when the resolved path is inside the repository but not under `.tmp/`; `snapshot` / `changed_since` / `assert_unchanged` compare the file lists of `models/`, `.cache/`, `data/`.
2. `tests/conftest.py` (new, rootdir conftest for every tree): session autouse fixture `_checkout_is_left_untouched` takes the snapshot and calls `assert_unchanged` at the end, so ANY writer into those trees fails the session loudly (the net for helpers without a call to layer 1).
3. `tests/gpu_pass/gp_helpers.py:write_model_files` and `test_t008c_nudenet.py:_entry` call `refuse_checkout_target(root)` first (the cause fails at the line that would write).
4. `tests/concepts/conftest.py`: fixture `temp_cwd` (`monkeypatch.chdir(tmp_path)`); the three modules above use it through `pytestmark`, so `Path(".")` is an empty temporary directory.
5. `tests/gpu_pass/test_checkout_guard.py` (new): 6 tests (refusal of the checkout, its guarded trees and a relative root, acceptance under `.tmp/` and outside, the helper refuses the checkout and writes nothing, the helper still works under a temp root, the session check reports an added, a removed and a changed file and ignores `.tmp/` and `src/`).
6. `pyproject.toml`: `checkout_guard` in `known-first-party`, `tests` in `mypy_path` (the test modules import each other by bare name).

## Class sweep (every test helper, fixture or call that writes below a `root`, `models`, `data_root`, `.cache` or repository path)

Method: grep of every helper with a `root`/`project`/`base`/`target`/`cache` parameter in `tests/` and `tools/`; grep of every non-fixture root (`REPO`, `ROOT`, `HERE`, `Path(".")`, `Path.cwd()`, `os.getcwd()`, `chdir`); reading each writer; then the executed proof (the run with the guard on, listing `models/` before/after).

| Writer or helper | Root it receives | Verdict |
|---|---|---|
| `gp_helpers.write_model_files`, `gp_values` default models, `settings_of`, `build_decoded`, `ensure_child`, `fetch_child`, `download_values` users | `root` fixture (`tmp_path_factory`) in gpu_pass, dedup, flags, concepts, storage, vlm, fit, router | writes only under pytest's temp dir; now guarded |
| `tests/concepts/test_s3_settings.py`, `test_discover.py`, `test_a4_s3_pair.py` (`Path(".")`) | the working directory = the checkout | **WROTE INTO THE CHECKOUT: the defect.** Fixed with `temp_cwd` and guarded |
| `tests/gpu_pass/test_t008c_nudenet.py:_entry` | `root` fixture | temp only; guarded |
| `tests/gpu_pass/test_pyiqa_adapter.py:_checkpoint`, `test_adapters_tiny.py:tiny_registry` | `root` fixture | temp only |
| `tests/gpu_pass/test_models_files.py` (`folder/weights.bin`), `test_download.py` (`setup(root)`, claim files) | `root` fixture | temp only |
| `tests/gpu_pass/test_real_models.py` (opt-in `real_models`) | `REPO`, but `models=` is passed (no write) and `ModelHost`/`resolve_files` only read; scratch in `tmp_path` | read-only on the checkout; `not_run` here (opt-in) |
| `tests/gpu_pass/test_gpu_smoke.py` (opt-in `gpu_smoke`) | `REPO/.tmp/gpu-smoke` (data root under `.tmp/`), `Storage.open(..., REPO, ...)` | writes only under `.tmp/` by design (allowed by the guard); `not_run` here (GPU) |
| `tests/stages/test_settings.py:316` | `REPO/.tmp/T-006/ready-profile.yaml` | under `.tmp/`, allowed |
| `tests/profile/profile_helpers.py:make_root`, `tests/fit/conftest.py:configs/project`, `ground_truth` fixtures | `tmp_path` copies of `configs/`, `contracts/schemas`, `evidence/` (read from `REPO`) | temp only (REPO only read) |
| `tests/profile/profile_helpers.py:158` | strings in a dict, no write | not a writer |
| `tests/embedding_eval/test_a4_compare.py:118`, `router/test_s6_settings.py:139`, `stages/test_settings.py:264`, `vlm/test_vlm_scoring.py` | `REPO` read by `load_profile` / `load_schema` | read-only |
| `tests/storage/test_storage_config.py:167` (`_all_keys(Path("."))`) | `root` argument is ignored by the function | no write |
| `tests/storage/test_real_store.py` (`PROJECT_ROOT`) | read; not in the brief's sets | not read in depth; the session guard covers it (`not_run` in this task) |
| `tools/agent-workflow/tests/test_purge_tmp.py` (`pt.PROJECT / "models"`) | `pt` fixture monkeypatches `PROJECT` to `tmp_path / "proj"` | temp only |
| `tools/agent-workflow/tests/test_session_context.py` (`hook.ROOT / "tasks"`) | `monkeypatch.setattr(module, "ROOT", tmp_path)` | temp only |
| `tools/agent-workflow/tests/test_project_config.py` (`Path(".")`) | parse only | no write |
| other `tools/agent-workflow/tests` | not individually read (about 40 files); `tests/conftest.py` applies only to tests below `tests/`, so the session net does not cover them | `not_run`: noticed, not done (see below) |

Residual hole: a writer outside `models/`, `.cache/`, `data/` and `.tmp/` (for example `src/` or `configs/`) is caught by layer 1 only where the helper calls `refuse_checkout_target`; the session net covers the three guarded trees.

## Results

All commands through `tools/agent-workflow/test_slot.py`, project `.venv`, `PYTHONPATH=<worktree>/src` (import origin asserted: `curation` from the worktree), basetemp/TEMP/TMP under `.tmp/t012e/`, `-n 2`.

1. **Defect reproduced by the guard (before the fix):** `tests/gpu_pass -n 2` passed (no writer there); `tests/profile flags fit router concepts embedding_eval -n 2` gave `87 failed, 2346 passed, 2 skipped`, every failure `CheckoutWriteError` from `write_model_files(Path("."))` in the three concepts modules.
2. **After the fix:** `pytest tests/gpu_pass tests/profile tests/flags tests/fit tests/router tests/concepts tests/embedding_eval -n 2 -q`: `2938 passed, 9 skipped, 7 warnings in 497.34s` (the 9 skips are the opt-in `real_models`/`gpu_smoke` tests and the existing skips). Worktree `models/` before: `models/README.md`; after: `models/README.md` (identical `find models -type f` lists, `diff` empty): no new file. After the last formatting-only edit: `152 passed` over the guard test, `test_t008c_nudenet.py` and the three fixed concepts modules.
3. **Lint and types:** `ruff check` on the nine touched test files: `All checks passed!`; `ruff format --check`: `9 files already formatted` (after formatting two new files); `mypy tests/checkout_guard.py tests/conftest.py tests/gpu_pass/test_checkout_guard.py tests/gpu_pass/gp_helpers.py`: `Success: no issues found in 4 source files`.
4. **Mutants** (scratch copy of `tests/`, never in place; script and logs removed; 5, all killed by a real assertion):

| Mutant | Killed by |
|---|---|
| M1 guard never refuses (`if False:`) | `test_the_checkout_itself_and_its_guarded_trees_are_refused` |
| M2 no `.resolve()` | `test_a_relative_root_is_resolved_before_the_check` |
| M3 `changed:` never reported | `test_the_session_check_reports_an_added_a_removed_and_a_changed_file` |
| M4 `temp_cwd` does not chdir | `test_s3_settings.py::test_the_test_profile_loads_and_exposes_every_value` (CheckoutWriteError) |
| M5 `write_model_files` unguarded | `test_the_helper_that_writes_tiny_weights_refuses_the_checkout_and_writes_nothing` (+ the session net errors at teardown) |

A first mutant run was invalid (the scratch basetemp parent was missing, giving setup errors instead of failures); fixed in the scratch script and rerun.

## Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| none: no operational value, profile key, schema or default is added or changed | n/a | n/a | n/a | n/a | n/a |
| `GUARDED_TREES = ("models", ".cache", "data")`, allowed folder `.tmp` in `tests/checkout_guard.py` | n/a (they mirror AGENTS.md section 6, not a deployment choice) | refusal tests in `test_checkout_guard.py` | n/a | refusal and acceptance tests exist | test-only |

Not applicable by the brief: configs sweep, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, digest-pin suites (no profile key or digest changed).

## Noticed, not done

- `tools/agent-workflow/tests` (about 40 files) are not covered by the session net; their `PROJECT`/`ROOT` writers that I read are monkeypatched to `tmp_path`.
- `tests/storage`, `tests/stages`, `tests/dedup`, `tests/vlm`, `tests/ground_truth` were not run (outside the brief's sets); the session net protects them when they run.
- The session net can report a false positive if another session downloads into the same checkout's `models/` while the suite runs.
- Opt-in `real_models` and `gpu_smoke` tests are `not_run` (no model files in the worktree, no GPU).

## Handoff

- **Current status:** fix, guard and proof done in worktree `t012e` (uncommitted; the PM commits). Nothing under `models/` was deleted.
- **What was already done:** RCA, guard (`tests/checkout_guard.py`, `tests/conftest.py`), `temp_cwd` for three concepts modules, guard calls in two writers, `tests/gpu_pass/test_checkout_guard.py`, `pyproject.toml` first-party and mypy path lines, mutants, runs above.
- **What the next agent must do:** PM removes the five stray `weights.bin` files in main `models/<id>/` and in the T-010 worktree (only those; the real files in the same folders stay); merge `t012e`; main's `tests/conftest.py` then guards every run.
- **What must not be repeated:** the RCA and the 8-minute suite run; do not delete `models/<id>/config.json`, `model.safetensors` or `.cache`.
