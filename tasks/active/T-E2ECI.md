# T-E2ECI: fix the two CI failures of run 44593822473 (main `df8b14c`)

Copied from `.agents/policy/AGENT_TASK_TEMPLATE.md` (who reads Step 0: `.agents/policy/PM_POLICY.md` section 4). Decision 77: defects CI reveals in this repository's code are fixed unasked. R-IDs: R-031, R-037, R-040; decisions 56, 75-77.

## CI evidence (PM, from `gh run view 44593822473 --log-failed`)

1. **Windows path length, `pipeline` shard (windows-latest, Python 3.11 and 3.12): 1 failed, 24 errors.** Every `experiments/e2elarge/` test whose fixture builds a corpus and installs a key raises `curation.storage.errors.StorageKeyError: the path for key 'shards/<32 hex>/ground_truth/<7 hex>' is 266 characters, over the Windows limit of 259; use a shorter data_root or shorter names` (`src/curation/storage/keys.py:184-190`, `WINDOWS_MAX_PATH_CHARS` 259). Affected modules: `test_build.py`, `test_integration.py`, `test_fixround1.py`, `test_fit_restriction.py`, `test_score.py`. These pass on the dev machine (shorter base path). The storage check itself is correct (protocol-bound); the defect is in the test fixtures' data roots.
2. **Linux, `profile` shard (ubuntu-latest, Python 3.11 and 3.12): 1 failed.** `tests/profile/test_e2elarge_profiles.py::test_a_data_root_outside_the_project_is_refused[/]`: a child of `configs/curation.dev.e2elarge.yaml` with `storage.data_root: "/"` loads with no problem on Linux (`_child` returned `[]`); the `../outside-the-project` case passes. On Windows `/` is refused. Unknown: is this a product defect (a data root of `/` on POSIX is accepted at profile load although it is outside the project root, AGENTS.md section 6, decision 56) or a test assumption (containment is checked later, at run time, and Windows refuses `/` for another reason)?

## Task brief

- **Task name:** T-E2ECI
- **Responsible role:** developer (Claude worker)
- **Expected output:** both failure classes fixed at their root cause; Linux behaviour of failure 2 proven by a test that runs on the dev machine too (simulate the POSIX path handling, or test the shared validator with a POSIX-shaped root, without depending on the host OS).
- **Constraints:** no `src/curation/storage/keys.py` limit change; no profile key change unless the root cause needs it (then a Configuration audit row); no network, GPU or paid call; never commit.
- **What must not be repeated:** do not lengthen or disable the Windows path check; do not mark the tests `skipif` a platform.

### Research required before code

How the `experiments/e2elarge/` fixtures pick their data roots and which base path CI gives them (`tmp_path` versus a repository `.tmp/` folder); how other suites in `tests/` keep Windows paths short (search for `WINDOWS_MAX_PATH_CHARS`, `short` fixtures or `basetemp` use); where `storage.data_root` containment is validated (`src/curation/profile/`, `src/curation/storage/`) and why `/` passes on POSIX.

### Configuration impact

Expected `None` (test fixtures only) unless failure 2 is a product defect in data-root validation; then `storage.data_root` validation is the affected setting.

## Steps

Step 0: user-approved scope (decision 77). Root-cause and class audit (S31), written before the fixes:

1. **Failure 1 root cause.** A fixture's longest file is `o/key/calibration/shards/<32 hex>/ground_truth/<32 hex>/ground_truth_scenarios.parquet` = 134 characters below the project root (measured on a built tiny corpus, `.tmp/T-E2ECI/measure.py`); the storage check adds `/` and the 38-character temporary suffix (`TEMP_SUFFIX_CHARS`), 173 in all, so the root may hold 259 - 173 = 86 characters. Every module fixture took its root from `tmp_path_factory.mktemp`, i.e. pytest's `--basetemp` of `ci.yml` (`<checkout>/.tmp/ci/experiments-e2elarge/popen-gwN/<name>`): about 94 characters on the Windows runner (assumption: default workspace `D:\a\image-curation-pipeline\image-curation-pipeline`; gives 267 against the 266 logged), 77-81 on the dev machine. The defect is the base path's dependence on the runner and its xdist folder, not the storage check.
2. **Class audit (`experiments/e2elarge/`).** Six roots came from `mktemp` (`test_build`, `test_fit_restriction`, `test_fixround1`, `test_integration` twice, `test_score`; all build a corpus and open key stores): all moved to one helper. The remaining tests use function `tmp_path` without a key store (plan, defect, spec tests; `test_integration.py:493` and `test_score` CLI tests write reports only, and none appeared in the CI list). No conftest existed; `tests/` has no short-root helper to reuse (`WINDOWS_MAX_PATH_CHARS` appears only in `tests/storage/test_storage_keys.py`, `tests/review/test_rvw_silver_judge.py`, `tests/concepts/test_s3t_stage.py`, which test the check itself). Installed stores (`run/<name>`, `r/c`) are shorter than `o/key/calibration`.
3. **Failure 2 root cause.** `storage.data_root` is a `location_data` key (`profile/model.py:625`), checked by `rules.py::_check_location` -> `paths.py::check_data_path`: a relative path must resolve inside the project, **any absolute path is allowed (decision 56, docstring and `tests/profile/test_paths.py:98-103`)**; the storage layer (`storage/layer.py:159-173`) adds no containment for an absolute root either. `/` is absolute on POSIX, so it is accepted there by design. On Windows `_foreign_absolute` refuses it only because a drive-less rooted path is "of another operating system". The old test asserted the Windows side effect as if it were the rule. **Not a product defect:** AGENTS.md section 6 "an outside path fails clearly" is read, in the code and in `docs/model-storage.md:19`, as "relative paths stay inside; an absolute data root is the user's explicit choice" (decision 56). Changing it would reverse decision 56 (mounted PVC, absolute data roots) and is not mine to do.
4. **Class audit, other path keys of the same code.** `check_project_dir` (models, gold subset) and `check_relative` refuse an outside or absolute path on both platforms (tests in `test_paths.py`); `check_data_path` is shared by `data_path` and `location_data/location_input` kinds, all deliberately "anywhere". Noticed, not done: AGENTS.md section 6 wording ("same containment validation") is ambiguous against decision 56; the PM may want one line there.

Fixes:
- Failure 1: `experiments/e2elarge/tiny_corpus.py` gets `short_project_root()` (`<repo>/.tmp/e2e/<8 chars>`, `tempfile.mkdtemp(dir=...)`, project-local, no OS temp) and `remove_short_roots()`; new `experiments/e2elarge/conftest.py` removes the roots at session end; the six `mktemp` sites use the helper. Base is now checkout + 9 + 9 characters (about 70 on CI, margin about 16). `src/curation/storage/keys.py` untouched.
- Failure 2: the test now asserts only what holds on both platforms (a relative `../outside-the-project` is refused; a host-absolute root elsewhere is accepted, decision 56) and a new test simulates both path flavours by patching `curation.profile.paths.Path` to `PurePosixPath` / `PureWindowsPath` (no platform skip): `/` and `/srv/data` accepted under POSIX flavour, `C:\data` refused; under Windows flavour `/` refused as another operating system's, `C:\data` accepted.
- New `experiments/e2elarge/test_short_roots.py` (4 tests): root location and name length; the longest file of a built fixture, re-rooted at the CI checkout, passes `check_windows_length` with a 10-character margin; the old CI base overflows the same key path (`StorageKeyError`, host independent); the cleanup removes only the roots it is given.

Progress: tests run, mutants run, ruff/format/mypy/eol clean (below).

## Configuration audit

No profile key, default or schema changed; no `src/` file changed. `storage.data_root` is read-only analysed.

| Setting / literal | Where | Class | Validated config | Example profile | Override test | Refusal test |
|---|---|---|---|---|---|---|
| `storage.data_root` (relative inside, absolute anywhere) | `profile/paths.py::check_data_path` (unchanged) | configurable | yes (unchanged) | `configs/curation.dev.e2elarge.yaml` | `test_an_absolute_data_root_elsewhere_is_accepted_by_design` | `test_a_relative_data_root_outside_the_project_is_refused`; flavour test |
| `SHORT_BASE` `<repo>/.tmp/e2e`, 8-char names | `tiny_corpus.py` | test-only | n/a | n/a | `test_the_short_root_is_a_project_local_folder...` | n/a |
| `CI_CHECKOUT`, `CI_OLD_ROOT`, `MARGIN_CHARS = 10` | `test_short_roots.py` | test-only | n/a | n/a | n/a | `test_the_old_pytest_base...` |
| `WINDOWS_MAX_PATH_CHARS = 259`, `TEMP_SUFFIX_CHARS = 38` | `storage/keys.py`, `posix.py` (unchanged) | protocol-bound | n/a | n/a | n/a | existing `tests/storage` |
| fixture key path (134 chars) | `experiments/e2elarge/label_table.py` layout (unchanged) | artifact-bound (experiment layout) | n/a | n/a | measured in the test from a real build | same |

Digest pins: no pinned digest input changed (no `src/` edit), so the digest-pin suites were not run. Configs sweep and `test_config_key_effect.py`: no profile key changed, not run.

## Handoff

**Current status:** both fixes written and checked on the dev machine (Windows). Not committed (PM commits). A CI run on both OS is the remaining proof of failure 1 (`not_run`: no network).

**What was already done:** root-cause and class audit (above); `short_project_root` + conftest; 7 fixture sites; new `test_short_roots.py`; rewritten failure-2 test plus a platform-flavour simulation.

**Checks (actual):** `test_slot.py -- python -X faulthandler -m pytest -q -p no:cacheprovider -n 2 --basetemp .tmp/T-E2ECI/bt experiments/e2elarge tests/profile/test_e2elarge_profiles.py` -> `182 passed in 28.13s` (181 before the cleanup test was added). `ruff check`: `All checks passed!`; `ruff format --check`: `26 files already formatted`; bare `python -m mypy`: `Success: no issues found in 588 source files`; `eol_check.py --fix`: `clean`. `tests/storage/` not run: no `src/` module changed.

**Mutants (8 on a scratch copy of the changed lines):** M1 `SHORT_BASE` back to the old CI-shaped base, M2 a long `mkdtemp` prefix, M3 cleanup `rmtree` removed, M4 cleanup list not updated, M5 POSIX flavour replaced by Windows flavour: all killed (M1/M2 by the location/name test; the build-based test could not run in the deep scratch path, so M1/M2 are not shown killed by it, and the old-base overflow is proven by its own constant test). M6, M7 (profile tests `absolute elsewhere` -> relative, `relative outside` -> inside path): `not_run` as evidence: the scratch copy cannot load profiles (the absolute-root test fails there unmutated), so their result means nothing. Fail-before for failure 1 = M1 (old base reproduces `StorageKeyError ... over the Windows limit`, 279 characters in the scratch path); for failure 2 the old test failed on POSIX by construction (`/` accepted), shown by the flavour test.

**Open questions for the PM:** (1) Confirm failure 2 is a test fix, not a decision-56 change (my reading: absolute data roots are allowed on purpose). (2) AGENTS.md section 6 says "the same containment validation"; consider one clarifying line (not edited; PM-owned). (3) The runner checkout path `D:\a\...` is an assumption; the CI log of the next run confirms it.

**What the next agent must do:** push and watch CI on both OS; nothing else open.

**What must not be repeated:** do not lengthen or disable the Windows check; do not skip a platform; do not put corpus roots back on `tmp_path_factory` (the pytest base of CI is too long); do not run profile-load tests in a scratch copy.

Noticed, not done: none beyond question 2.

### Review (PM, 2026-11-20)

Gemini Flash review `e2eci-gem1` (workspace W-gemci, snapshot `eb10fc0`): **PASS**, no P0-P2. One P3 (the audit said seven `mktemp` sites; there are six) fixed at integration. Could not check: live pytest, the CI runner path (the next CI run confirms it).
