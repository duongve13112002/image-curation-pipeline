# T-CIFIX-1204c

## Task brief

- **Goal:** Fix CI run 47323427220 failures on both platforms (R-031, R-040; decisions 75–77).
- **Done check:** failure cases and skip paths, class sweep, both mypy platforms, ruff and one limited test run.
- **Scope:** failing tests and helpers; runtime only for environment-dependent identity; this task file. No workflow changes or commit.
- **Constraints:** CPU only, no network, no GPU, project interpreter and test-slot limiter.
- **Current status:** IMPLEMENTING

### Research required before code

CI log, affected tests, Prefetcher signature, requirements and CI workflow; investigate digest history and interpreter/package sweep.

### Configuration impact

None anticipated: test portability and labelled settings doubles only. Reassess before any runtime change.

## Step 0

**Unknowns and failure modes:** (1) subprocess import paths may differ from pytest's path; (2) optional GPU packages differ from CPU CI; (3) torchvision's mypy error varies with installation; (4) the changed prefetcher requires its pixel setting; (5) pin changes may be intentional or environment-dependent. Class sweep may identify additional instances.

**Questions:** No user question: the approved brief specifies conservative outcomes; inspect source and history before deciding pins.

**Plan:** 1. Reproduce pins and research CI, requirements and all five groups. 2. Fix confirmed must-fix tests and sweep same classes. 3. Verify missing-package skips, lint, platform mypy and one slot run; record evidence and four handoff labels.

## Steps

1. In progress: CI uses pytest's configured source path and installs requirements-cpu.txt; subprocesses need the resolved package source path. Next: reproduce pins and inspect dependency usages.
2. Baseline pins: both fail locally, with exactly the same four observed hashes on Linux and Windows CI. `git log -p` shows 890d6ed1 Clipstral adds two model entries and a candidate to the example profile; T-AF-14 makes `integrity.max_image_pixels` part of the S2 stage identity. T-AF-18 embeds the full profile hash in fit evidence and overlay references that evidence. These are deliberate identity changes, not platform differences. Next: verify reversal and update pins.
3. Updated pins and scoped tests; a proposed inline reversal probe was refused by the shell hook (inline_interp), so it was not retried. Linux and Windows CI plus local measurements match; history establishes the changed inputs, but reversal is unverified. Combined suite running; skip proof queued.
4. Ruff: `All checks passed!`; `5 files already formatted`. Mypy `--platform win32` and then `--platform linux`: each `Success: no issues found in 5 source files`. Combined run nearing completion with four failures; wait for details and queued skip proof.
5. Combined suite: `4 failed, 2750 passed, 23 skipped, 8 warnings in 720.56s`; four failures exceeded Windows path budget due to my long basetemp. Short-basetemp rerun plus pins/imports `14 passed in 34.99s`; optional-package probe `14 skipped in 0.49s`; backend-guard delta `2 passed in 23.09s`. Next: complete sweep and obtain a clean single combined run.
6. QA continuation: inventoried `sys.executable` in `tests/` and `experiments/`, classified test sites below and tied all four moved pins to commits and fields. The short-path combined selection is running; four serial in-place mutants will follow only after it ends, restoring and checking original hashes.
7. Short-base combined slot run: `2754 passed, 23 skipped, 8 warnings in 1655.42s (0:27:35)`. Four serial mutants killed: child source path, fit JSON pin, profile hash pin, Prefetcher pixel argument; each restored and original SHA-256 checked by driver.
8. Cleanup: `purge_tmp.py purge-children .tmp c3 cif3-mut m0 m1 m2 m3` removed all six owned trees and freed approximately 0.53 GB.

### Class sweep (`sys.executable`, `tests/` and `experiments/`)

| Class and files | Finding / disposition |
|---|---|
| `tests/fit/test_import_order_cifix.py` | Both fresh children now inherit resolved package source path. |
| `tests/fit/test_af19_confirmation_reservation.py` | Four children explicitly set source path. |
| `tests/test_hang_bounds.py`, `tests/cli/test_curate_fix6.py` | Source path explicitly passed to children importing project code; other child commands do not import project code. |
| `tests/concepts/test_text_adapter.py`, `tests/gpu_pass/test_adapters_tiny.py`, `test_pyiqa_adapter.py` | Module-level optional package skips already precede imports. |
| `tests/gpu_pass/test_mistral_embedding.py`, `test_cache_review4.py` | Added skips to affected tests and opt-in live smoke. |
| `tests/apply/test_apply_kill.py`, `tests/decision/test_s8_policy.py`, `tests/profile/test_canonical_and_cli.py` | Explicit `PYTHONPATH` includes source root. |
| `tests/cli/test_curate_cancel.py`, `test_curate_units.py`, `test_hard_exit_flush.py` | Explicit child environment includes source root (and helper directory where needed). |
| `tests/cli/cli_flush_child.py`, `cli_forced_child.py` | Child is a standard-library sleeper; no project import. |
| `tests/gpu_pass/test_a4_qwen_registry.py`, `test_t030p3_eager_identity.py` | Explicit source path in child environment. |
| `tests/gpu_pass/test_adapters.py` | Isolated child inserts the passed source path into `sys.path` (environment intentionally ignored under `-I`). |
| `tests/gpu_pass/probe_fixture.py`, `test_cutover4_boundary.py`, `test_fix6_children.py`, `test_fix7_children.py`, `test_fix8_helpers.py`, `test_gpustart_fix1b.py` | Interpreter redirector or probe doubles run standard-library print/sleep code only. |
| `tests/review/test_rvw_hard_exit.py`, `test_rvw_process.py` | Project-importing launchers pass parent `sys.path`; remaining descendants use standard-library scripts only. |
| `tests/review/cli_double.py`, `test_noise_cli_settings.py`, `test_rvw_double.py`, `test_rvw_keyword_judge.py`, `test_rvw_run.py`, `test_rvw_silver_judge.py` | Children are standard-library provider doubles, writers or sleepers; no project import. |
| `tests/stages/test_facts.py` | Child imports OpenCV and NumPy only. |
| `tests/stages/test_opencv_guard.py`, `test_pass.py`, `test_pool.py`, `test_process_state.py` | Project-importing children receive source path; nested pytest child uses pytest's configured pythonpath. |
| `tests/storage/storage_helpers.py`, `test_storage_crash_process.py`, `test_writer_authority.py` | Explicit source root or parent `sys.path` passed to child. |
| `tests/storage/test_prior_boot_claim_recovery.py`, `test_storage_close.py` | First child executes `pass`; second explicitly passes source path as argument and inserts it in child code. |
| `tests/test_scratch_dirs.py` | Child receives helper directory as an argument and imports only that helper. |
| `tests/vlm/test_resopt_fix1.py`, `test_vlm_ledger.py` | Explicit source root and storage helper path. |
| `experiments/aesthetic/test_locking.py` | Child environment explicitly includes project root and source root. |
| `experiments/e2elarge/active_learning.py` | Production helper, not a test; its reference is an executable selection, outside test sweep. |

### Moved pin provenance

| Pin | Commit | Changed identity input |
|---|---|---|
| `PIN_CONFIG_HASH` | `890d6ed1` Clipstral | `models.mistral-multimodal-embed-1b`, its text model, and `embedding.main_model.candidates`. |
| `PIN_STAGE_INPUTS` | `890d6ed1` T-AF-14 and Clipstral | `integrity.max_image_pixels` added to S2 read rules; model and candidate profile inputs also changed. |
| `PIN_FIT_JSON` | `890d6ed1` Clipstral; `59a9b686` T-AF-18 | `profile_config_hash` in fit report binds the modified full profile. |
| `PIN_OVERLAY` | `890d6ed1` Clipstral; `59a9b686` T-AF-18 | Fitted evidence report SHA-256 changes when the fit report's profile hash changes. |

## Completion report

- **Work completed:** Fresh import children receive the resolved package root; tests dependent on optional packages skip with package names; torchvision mypy import is dynamic; Prefetcher double supplies max_pixels; fit pins reflect intentional merged identity changes.
- **Result and evidence:** unit: `python -B tools/agent-workflow/test_slot.py -- python -m pytest -p no:cacheprovider -q -n 2 tests/fit tests/gpu_pass tests/test_hang_bounds.py tests/fit/test_import_order_cifix.py tests/fit/test_probe_confirm_pins.py tests/gpu_pass/test_cache_review4.py tests/gpu_pass/test_mistral_embedding.py --basetemp=.tmp/c3` (project interpreter, absolute base temp): `2754 passed, 23 skipped, 8 warnings in 1655.42s (0:27:35)`. Prior long-base run: `4 failed, 2750 passed, 23 skipped, 8 warnings in 720.56s`; those failures were Windows path limit refusals. Missing-package import-hook probe: `14 skipped in 0.49s`. Ruff check: `All checks passed!`; format: `5 files already formatted`. Mypy platform win32 and linux: `Success: no issues found in 5 source files` each. Four serial test-only mutants run through `test_slot.py`: child-source killed (1 failed in 3.45s), fit-pin killed (1 failed in 6.14s), profile-pin killed (1 failed in 0.98s), pixel-argument killed (1 failed in 1.10s); each restored with original SHA-256 verified.
- **Important changes and reasons:** 890d6ed1 adds Clipstral model profile entries and the candidate; T-AF-14 adds max_image_pixels to S2 identity. T-AF-18 embeds profile identity in the fit report, overlay binds its hash. Linux and Windows CI and local results agree. Identity reversal probe was blocked by a shell hook; no reversal experiment claimed.
- **Problems, risks and remaining work:** Native Linux suite, GPU, model, network and paid calls not_run (not authorized/available). Agent review remains for the PM. The prior long-base scratch and the continuation scratch were each removed (approximately 0.53 GB each).

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| CI setup | `.github/workflows/ci.yml` at 7f624baf | raw | CPU requirements; pytest source path | source-verified |
| Failures | `.tmp/pm-runs/ci-main3-failed.log` | raw | Package omissions and failing groups reported in brief | source-verified |
| Dependencies | `requirements-cpu.txt`, `requirements-base.txt`, `requirements-gpu.txt` | raw | GPU stack optional in CPU CI | source-verified |
| Pixel limit | `src/curation/gpu_pass/shard.py` | raw | Prefetcher requires keyword max_pixels | source-verified |
| Identity changes | `git log -p` 890d6ed1 and 59a9b686 | raw | Clipstral profile keys and T-AF-14 S2 read rule; T-AF-18 embeds profile hash in fit report | source-verified |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| None anticipated | N/A | N/A | N/A | N/A | test-only |

## Handoff

- **Current status:** REVIEWING; implementation and requested checks complete.
- **What was already done:** Per-file subprocess sweep, clean short-base combined run, four killed mutants with hash-verified restoration, and pin provenance are above.
- **What the next agent must do:** Review changes and integrate through the PM workflow.
- **What must not be repeated:** Do not bypass test-slot limiter or rerun the long base-temp suite; do not update pins without identifying their source changes.

## Worker completion

- [x] Changes: Fixed child import paths, optional dependency skips, torchvision typing, Prefetcher double, and identity pins; five test files changed.
- [x] Checks: Combined selection 2754 passed, 23 skipped; four mutants killed and restored by hash; skip probe 14 skipped; Ruff and both mypy targets passed.
- [x] Cleanup: Prior and continuation scratch removed (approximately 0.53 GB each); no commit.
- [x] Remaining: PM review; native Linux and GPU tests not run.
