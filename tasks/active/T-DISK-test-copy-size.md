# T-DISK: test fixture copies Git-ignored trees

Kind: code. R-IDs: R-031 (tooling); AGENTS.md section 6. Trivial: no.

## Step 0

### Unknowns and failure modes
- `copy` fixture (`tools/agent-workflow/tests/test_setup_project.py:34-46`) runs `copytree(ROOT)` ignoring only a short deny-list, so every Git-ignored tree (`models/`, `data/`, `dataset/`, `runs/`, `wheelhouse/`, `.cache/`, and `.secrets/`) is copied per test. Copying `.secrets/` is a second defect (AGENTS.md section 6).
- Tracked files: 820 files, about 1.8 MB, so a tracked-only copy is tiny.
- Git may be missing, or the source may not be a checkout; in a worktree `.git` is a file.
- A tracked file deleted in the working tree is still listed by `git ls-files`: skip it, do not fail.
- Other copiers: `tests/fit/conftest.py:34-39` (`configs/`, `contracts/schemas`, `evidence/`) and `tests/profile/profile_helpers.py:251-252` (`contracts/schemas`, `configs/`) copy whole directories that may hold Git-ignored files (`*.local.yaml`, evidence copies). `tests/ground_truth/test_gt_config.py:67` copies a tmp-only tree; `test_pm_supervisor.py:31` copies single tool files; `purge_tmp.py:963` and `setup_project.py:714` are product code, not fixtures. Sizes of these are not yet measured.

### Questions (proposed answers)
1. Allow-list or `git ls-files`? Proposed: `git ls-files --cached --others --exclude-standard -z` of ROOT (never lists ignored files), copied file by file; Git missing or failing: `pytest.fail` with a clear message, no fallback.
2. Where does the helper live? Proposed: a helper in `tools/agent-workflow/tests/conftest.py`. The configs sweep tests are "not touched" per the brief, so `tests/fit` and `tests/profile` stay as they are and are listed under the class sweep with measured sizes (and under `Noticed, not done` if they hold ignored files).
3. Size bound? Proposed: copy size at most the sum of tracked file sizes from Git, so no typed constant.

### Plan
1. Measure with `du`-style sizing only (never copying `models/`, `data/`, `dataset/`): the ignored top-level dirs, `configs/`, `evidence/`; and the base temp of one unmodified `test_setup_project.py` run (`-n 2`, basetemp under `.tmp/T-DISK/`), the "before" number.
2. Replace the fixture's `copytree` with the tracked-file copy (links kept as links, missing paths skipped, Git failure fails the test).
3. Regression tests: the copy has no Git-ignored top-level directory and is at most the tracked total; a synthetic tiny Git repo in `tmp_path` whose ignored dir must not be copied; Git failure fails clearly.
4. Re-measure the base temp ("after"); run importing tests through `test_slot.py` with `-n 2`; ruff check and format; remove `.tmp/T-DISK/`.

Finish line: before and after sizes reported, regression tests pass, class sweep lists each copier with its measured size.

## Steps and results
- Fixture now uses `copy_tracked`/`tracked_paths` (`tools/agent-workflow/tests/conftest.py`); 3 regression tests added in `test_setup_project.py` (tracked-only and size bound from Git, synthetic repo with ignored `models/` and `.secrets/`, Git failure). Correction to Step 0: the tracked total is about 9 MB (the 1.8 MB figure was one `du` batch).
- Decision pending user review: `.secrets/README.md` is tracked and AGENTS.md links to it (the `links` check fails without it), so the copy keeps that one tracked file; the assertion is that `.secrets` holds nothing Git does not track, not that it is absent.
- Measured (size walk, names and sizes only, `.secrets` skipped): main checkout, per old-fixture copy: `models` 9793.8 MB, `data` 6054.3, `.cache` 2232.5, `runs` 870.7, `dataset` 194.0, `.mypy_cache` 135.8, tracked trees about 9 MB: about 19.3 GB per test. The worktree holds no ignored trees: old fixture about 9.0 MB per copy.
- After: one `test_setup_project.py` run, `-n 2`: 12 passed, base temp 53.9 MB (about 9 MB per copy, 6 copies). Before, the same run from the worktree was not executed (the old fixture would copy `.secrets/`); by the 9.0 MB walk it would equal about 54 MB, and from the main checkout it would be about 6 x 19.3 GB.
- ruff check and format --check: clean.

## Class sweep
- `tests/fit/conftest.py:34-39`: `configs/` 72 KB, `contracts/schemas` 112 KB, `evidence/` 336 KB (tracked 520 KB total); the main checkout has no ignored file in them today. It can copy an ignored `*.local.yaml` if one exists. Not changed (brief).
- `tests/profile/profile_helpers.py:251-252`: same `configs/` and `contracts/schemas`; same note.
- `test_gt_config.py:67`: tmp-only tree. `test_pm_supervisor.py:31`: single files. `purge_tmp.py:963`, `setup_project.py:714`: product code.

### Configuration impact
None: test-only change, no runtime value, no profile field; the only literals are Git command names (`test-only`).
