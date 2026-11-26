# T-GATEFIX: approval gate checks a profile against a branch worktree's source

R-002, R-004, R-034, R-040; decisions 538, 540; standing rule S04. Kind: code. Branch `gatefix` from `f3874b9d`.

## Step 0

### Unknowns and failure modes

1. A root package already in `sys.modules` (the gate imported in-process after `curation` was loaded, as `tests/profile/test_approval_adapter.py` does) makes an in-process import from the branch tree silently return the root module: a check of the wrong code that looks clean.
2. A meta-path finder (an editable install of the package) outranks `sys.path`, so even a fresh interpreter could import the package from elsewhere. The venv has none today (only `distutils-precedence.pth`), but the gate must not depend on that.
3. A loader that prints to stdout would corrupt a child's JSON answer.
4. A tree path that is a link or junction out of the root, a missing tree, a tree without `python.src_dir`, a tree whose runtime module does not import: each must refuse (exit 2) with no retry from the root source.
5. Callers: `.agents/skills/gpu-live-run/SKILL.md` step 5 names the command; `docs/execution.md` does not (grep); `brief_lint.py` only matches `run_approval_gate.py check`, which stays valid.

### Questions (answered with the conservative choice; decision 540 approves the scope)

1. Option shape? **`--worktree DIR`** (global option, used by `record` and `check`): a checkout inside the project root; the code is imported from `DIR/<python.src_dir>` of the root binding. The user names the worktree they ran in, not the binding's `src_dir`. Rejected: deriving the tree from the profile's location (implicit: a profile under the root would silently use the root source; a profile under `.tmp/worktrees/x/` that the user meant to check against main would silently switch code).
2. Which binding and project root? The root's `.agents/project.json` and the explicit `--project-root`; the loader still gets the project root (profile paths, data root and the manifest location unchanged). The manifest schema does not change.
3. Subprocess? **Yes, for `--worktree` only**: a fresh `-I -B` interpreter of the same executable imports only from the branch tree; the in-process path (no option) is unchanged, so the existing behaviour and tests stay. Both paths share one `load_flat` function that also refuses a runtime module whose file is not inside the asked tree (guards item 2). The child writes JSON to the real stdout after redirecting `sys.stdout` to stderr (item 3).
4. Relative `--worktree` spelling? Resolved against the project root, like `--profile`.
5. Child timeout? None, matching the in-process path (a timeout would be a new deployment literal); a hang is bounded by the caller.

### Plan

1. Red tests in `tools/agent-workflow/tests/test_run_approval_gate.py` (fixture project with a strict loader double that refuses unknown profile keys; a branch tree under `.tmp/worktrees/b` whose loader knows `new_key`): branch profile refused from the root source; accepted with `--worktree` (record, check, and a changed branch value refused); outside path, missing tree, missing `src_dir`, broken module refused with no fallback; root module pre-imported does not leak; `load_flat` refuses a module imported from another tree.
2. Build: `runtime_binding`, `source_tree`, `load_flat`, `load_in_child`; `resolve_values(root, profile, worktree=None)`.
3. Tool tests through `test_slot.py`; about 5 mutants on a scratch copy.
4. Update `.agents/skills/gpu-live-run/SKILL.md`, the gate docstring and `tools/agent-workflow/README.md` row if needed; ruff, format, mypy (win32, linux).
Finish line: the new tests fail on the base and pass after; the whole gate test file passes; mutants killed.

### Configuration impact

New CLI option `--worktree` (optional; absent = today's behaviour). No runtime profile, `src/`, stage hash or deployment value changes. Retained literals: interpreter flags `-I -B` (safety-bound: isolation of the child import), JSON answer keys `values`/`error` (protocol-bound, parent-child wire).

## Steps

1. Red tests: 9 new tests (10 with the characterization test) in `tools/agent-workflow/tests/test_run_approval_gate.py`, using strict loader doubles for the root and the branch. Run against a scratch mirror of the base gate (`.tmp/T-GATEFIX/mirror.py --base`): `9 failed, 28 passed, 1 error` (`red.log`). As expected, the 9 worktree, leak and refusal tests failed and the characterization test passed. The error was a mirror defect (no `purge_tmp.py` in the mirror at session teardown), not the gate.
2. Build: `runtime_binding`, `source_tree`, `load_flat` (adds an origin check, and import errors of every kind become exit 2), `CHILD` plus `load_in_child` (`sys.executable -I -B -c`, JSON on stdout), `resolve_values(root, profile, worktree=None)`, and the global `--worktree` option. Updated the docstring and `.agents/skills/gpu-live-run/SKILL.md` step 5. `docs/execution.md` does not name the gate, so it is unchanged.
3. Green: through `test_slot.py`, `-n 2`, on the gate tests, `test_project_config`, `test_setup_project`, `test_brief_lint` and `tests/profile/test_approval_adapter.py`: `2 failed, 231 passed, 3 skipped` (`green.log`). Both failures are in `test_setup_project` and pre-exist: base `tasks/active/T-032.md` lines 88/218/314/623 hold `D:/Project_github` foreign tokens. All gate tests passed.
4. Mutants: `not_run`. Six were prepared in `.tmp/T-GATEFIX/mutants.py`. The single machine slot (`max` = 1) stayed held by other builders: PID 101864 (11:02), PID 8596 (11:57), PID 32672 (13:03). I waited about 90 minutes in total over calls of 10 minutes or less (11:36-13:06), then stopped as the brief says.

5. Turn 2, README: added a `--worktree` sentence to the gate's row in `tools/agent-workflow/README.md` (what it loads, what it refuses, no fallback).
6. Turn 2, mutants: first run at 13:10-13:19. The control mirror gave `37 passed, 1 error`, and the error was a harness artifact: the mirror's conftest sweep refuses a base temp outside the mirror root. m1 survived because the `src` containment check refuses every tree reachable without links. Fixes: each mirror now gets its own marked base temp; a new test, `test_a_worktree_outside_the_root_is_refused_even_when_its_src_links_back_inside`, uses a junction (`aw_helpers.make_link`, no privilege needed). Gate tests in place: `38 passed`, 0 skipped (`green2.log`). Rerun at 13:21-13:24 (`mutants.log`):

| Mutant | Changed line | pytest | Result |
|---|---|---|---|
| m0-control | none | exit 0, 38 passed | control clean |
| m1-outside-check | `if not tree.is_relative_to(base):` -> `if False:` | exit 1, 1 failed | killed |
| m2-origin-check (module file outside the asked tree) | origin check -> `if origin is None:` | exit 1, 1 failed | killed |
| m3-in-process | `load_in_child(...)` -> `load_flat(...)` | exit 1, 1 failed | killed |
| m4-stdout-redirect | child stdout not redirected | exit 1, 1 failed | killed |
| m5-src-dir-check | `if not src.is_dir():` -> `if False:` | exit 1, 1 failed | killed |
| m6-record-ignores-worktree | `record` drops `args.worktree` | exit 1, 1 failed | killed |
| m7-check-ignores-worktree | `check` drops `args.worktree` | exit 1, 1 failed | killed |

7. Cleanup: `purge_tmp.py purge-children` removed `bt` and `tmp`. It refused `mut`: each mirror's own `.tmp/pm-state` base-temp ledger is a protected name. The tree is left for the PM (under 1 MB, only small copied sources and ledgers).

## Completion report

- **Work completed:** `run_approval_gate.py --worktree <dir> record|check` loads the profile with `<dir>/<python.src_dir>` in a fresh `-I -B` interpreter. The manifest, its location, the project root and the refusal rules are unchanged.
- **Result and evidence:** red and green as in Steps 1 and 3. `ruff check`: `All checks passed!`. `ruff format --check`: `2 files already formatted`. `mypy --platform win32` and `--platform linux`: 0 errors in `run_approval_gate.py`; 14 errors in the test file, all on unchanged pre-existing lines (62, 77-193, 290, 582; the base file had the same set).
- **Important changes and reasons:** a subprocess is used for the worktree path only. An in-process import cannot drop a root package already in `sys.modules`, and purging the caller's modules would mutate its process. The origin check in `load_flat` (both paths) refuses a module whose file is outside the asked tree, which also covers meta-path finders such as editable installs. Import failures other than `ImportError` (for example `SyntaxError`) were tracebacks before; they are now exit 2.
- **Problems, risks and remaining work:** mutants are `not_run` (slot). The symlink-out case of the outside test runs only where symlinks can be created; on Windows without the privilege only the path spellings run. A hanging loader hangs the child, as it hangs in process today: no timeout was added (Question 5).

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| What does `-I` do for the child? | CPython 3.12 docs, command line `-I` (implies `-E -P -s`); venv `.venv` Python 3.12.10 | summary | No PYTHONPATH, no user site, no script or cwd entry on `sys.path`; venv site-packages are still loaded | documented |
| Does an editable install of `curation` outrank `sys.path`? | `.venv/Lib/site-packages` listing | raw | No `__editable__` finder or `curation` `.pth` today (only `distutils-precedence.pth`); the origin check guards the case anyway | source-verified |
| How is the binding resolved? | `tools/agent-workflow/project_config.py` (`load`, `_relpath` for `src_dir`) | raw | `src_dir` is relative and validated; the binding of `--project-root` is used | source-verified |
| Who calls the gate? | grep `run_approval_gate` | raw | SKILL step 5, README row, `brief_lint` (`run_approval_gate.py check` regex still matches), `tests/profile/test_approval_adapter.py` | source-verified |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Source tree of the check | CLI `--worktree` (absent = root `python.src_dir`) | `source_tree`: exists, is a directory, inside the root after resolving links, has `src_dir` | SKILL step 5, gate docstring | override: `test_the_worktree_option_records_and_checks_with_the_branch_source`; refusal: `test_a_worktree_outside_the_project_root_is_refused`, `test_a_missing_or_broken_tree_is_refused_without_falling_back` (5 cases) | configurable |
| Child flags `-I -B` | none | n/a | n/a | `test_a_root_module_already_imported_does_not_leak_into_the_branch_check` | safety-bound (import isolation) |
| Child answer keys `values` / `error` | none | parent checks type and exit code | n/a | parent-child wire, exercised by every `--worktree` test | protocol-bound |
| Module origin check | none | `load_flat` | n/a | `test_load_flat_refuses_a_module_imported_from_another_tree` | safety-bound |

Turn 2 delta audit: no new operational value. The new test strengthens the refusal coverage of the `--worktree` row (an outside tree whose `src` is a link back into the root); the README row documents the option. No retained literal changed.

## Noticed, not done

- `.tmp/T-GATEFIX/mut` was not removed: `purge_tmp.py` protects the mirrors' own `.tmp/pm-state` ledgers (PM cleanup).

- `test_setup_project` fails on the base: foreign tokens `D:/Project_github` in `tasks/active/T-032.md`.
- `tools/agent-workflow/README.md` row for the gate does not mention `--worktree` (PM docs at acceptance).
- `.claude/skills/gpu-live-run/SKILL.md` needs the PM sync (`setup_project.py apply`).

## Handoff

- **Current status:** built and ready for review. Gate tests: 38 passed. Mutants: 7 of 7 killed, control clean. README row and SKILL updated. Ruff on the changed test file: `All checks passed!` and `1 file already formatted`.
- **What was already done:** Step 0, red evidence, build, green runs (turn 1 related tool tests; turn 2 gate file), SKILL and README updates, mutants, Configuration audit.
- **What the next agent must do:** a fresh reviewer reviews the delta; the PM syncs `.claude/skills/`, removes `.tmp/T-GATEFIX/mut`, then commits.
- **What must not be repeated:** the red, green and mutant runs (logs in `.tmp/T-GATEFIX/`); the design choice between a subprocess and an in-process import.
