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
3. Green: through `test_slot.py`, `-n 2`, on the gate tests, `test_project_config`, `test_setup_project`, `test_brief_lint` and `tests/profile/test_approval_adapter.py`: `2 failed, 231 passed, 3 skipped` (`green.log`). Both failures are in `test_setup_project` and pre-exist: base `tasks/active/T-032.md` lines 88/218/314/623 hold foreign tokens (absolute paths of the dev machine's project parent folder). All gate tests passed.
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
- **Problems, risks and remaining work:** mutants: 7 of 7 killed (Step 6). The symlink-out case of the outside test runs only where symlinks can be created; on Windows without the privilege only the path spellings run. A hanging loader hangs the child, as it hangs in process today: no timeout was added (Question 5).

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

- `test_setup_project` fails on the base: foreign tokens (absolute dev-machine paths) in `tasks/active/T-032.md`.
- `.claude/skills/gpu-live-run/SKILL.md` needs the PM sync (`setup_project.py apply`).

## Fix round 1 (review 2, agy: 3 P1, 1 P3)

### Root cause classes and audit (written before the first edit, S31)

| Class | Instances found | Audit of every site in the changed files |
|---|---|---|
| A. Containment check against the wrong base | `source_tree` line 174 checked `src` against the project root, but the question is "is the source inside the asked checkout" (a `src` link back to `<root>/src` passed); `--worktree ""` and `.` resolve to the root, so the "checkout" was the root itself | `approvals_dir` (resolved dir vs root: right base, the dir must be in the root); `normalize_profile` (lexical profile path vs root: right base; it names a profile, loaded by the project loader, unchanged); `source_tree` tree vs root (right base); `source_tree` src vs root (**defect**, now vs `tree`); `load_flat` origin vs `tree` (right base); empty or root-equal worktree (**defect**, now refused: the root's source is the default without the option) |
| B. A lint pattern that tracks a CLI form by hand | `brief_lint._GATE_CHECK` matched only `run_approval_gate.py check`, not the documented `run_approval_gate.py --worktree <dir> check` (global options come before the sub-command) | Gate-command patterns in code: only `_GATE_CHECK` (grep `run_approval_gate` in `*.py`: brief_lint, the gate, its two test files, `tests/profile/test_approval_adapter.py` which imports the gate by path). Fix: the pattern accepts any run of `--option value` pairs before `check`, so a new global option needs no lint edit; an option without a value, or a different sub-command, stays refused |
| C. A spawn site added without the shared helper | `load_in_child` `subprocess.run` lacked `creationflags=no_window.creationflags()` | Spawn sites in the changed files: `run_approval_gate.py` 1 (`load_in_child`, **defect**); `brief_lint.py` 0; the tests' spawns are tests, outside the production sweep. Fix: load `hooks/no_window.py` by path like the 8 sibling tools; the child imports the gate, which loads it again at no cost |

Links: the repository refuses a linked path only where a path authorizes writes (`codex_backend.refuse_link_components`). The gate follows the rule of AGENTS.md section 6 (resolve links, then contain), now with the right base; a link that stays inside the checkout is not an escape.

### Steps

1. Red tests (current bytes, `red2.log`): `test_a_src_that_links_back_to_the_root_source_is_refused` (junction), `test_an_empty_or_root_worktree_is_refused` (6 spellings: empty, blank, `.`, `./`, `src/..`, the root's absolute path), `test_run_brief_accepts_the_gate_check_with_global_options` (7 forms, later 9), and the existing `test_every_production_spawn_site_uses_the_helper`: `11 failed, 228 passed, 3 skipped`.
2. Fixes: `source_tree` checks `src` against `tree` and refuses `tree == base` (message names the root and says to omit the option); `_load_no_window` by path plus `creationflags=no_window.creationflags()` in `load_in_child`; `_GATE_CHECK` accepts `--name value` pairs (bare or quoted value) before `check`, then `check` not followed by a word character.
3. Green on the final bytes (`green3.log`, before two extra lint cases): gate, brief_lint, no_window, guard_settings, audit_extract, cli_worker (3 files), `tests/profile/test_approval_adapter.py` (every test file importing or naming a changed module): `455 passed, 3 skipped`. The last in-place run of gate + brief_lint + no_window + adapter: `242 passed, 3 skipped`; after a blank-line format fix, gate + no_window + adapter: `84 passed`. The 3 skips are pre-existing (platform/privilege skips; the junction tests ran: they failed red, so were not skipped).
4. Ruff: `All checks passed!`; `ruff format --check`: `4 files already formatted` (both gate and lint modules and both test files).
5. Mutants (`mutants2.log`, scratch copy `mut2.sh` with the slot; control `240`/`241 passed, 3 skipped`): m1 `src` vs `base` -> killed (1 failed); m2 `tree == base` -> `False` -> killed (6 failed); m3 `creationflags` dropped -> killed (1 failed, the spawn sweep); m4 option value optional in the lint pattern -> first survived (a one-space gap makes it equivalent), killed after the `--worktree  check` case was added; m5 word-boundary removed -> killed (`checks` case); m6 `\s+` -> `\s*` after the option name -> killed. A first m4 that I wrote with an unbalanced group only failed at import and is not counted.
6. Cleanup: `purge_tmp.py purge-children` removed `r1` and `mut2` (junctions inside were not followed; root `src` verified intact). Kept: logs, `mut2.sh`.

Not run: `mypy` (unchanged typing surface: one `Any` loader like the 8 sibling tools; the PM's CI runs it); `test_setup_project` (pre-existing base failures, unrelated).

### Fix round 1 audit

| Value or behavior | Config path | Validation / tests | Class |
|---|---|---|---|
| Worktree must be a checkout strictly inside the root, with `src` inside it | `--worktree` | `source_tree`; refusal `test_a_src_that_links_back_to_the_root_source_is_refused`, `test_an_empty_or_root_worktree_is_refused`; override (a real branch tree) is the existing `test_the_worktree_option_records_and_checks_with_the_branch_source` | configurable |
| Lint pattern for the gate check | none (tooling regex) | `test_run_brief_accepts_the_gate_check_with_global_options` (accept and refuse forms) | protocol-bound (CLI shape of the gate) |
| Hidden-console flag | `hooks/no_window.py` | spawn sweep | safety-bound (decision 562) |

No new deployment value. Noticed, not done: `normalize_profile` checks the profile path lexically, so a link under `configs/` that points outside the root is the loader's concern (unchanged, not asked).

## Fix round 2 (review 3, agy: 1 P2, 1 P3; both in `_GATE_CHECK`)

**Change** (`brief_lint.py`, one pattern, one edit): a leading boundary `(?<![\w-])` before `run_approval_gate\.py`, and the bare option value `[^\s\-]\S*` became `[^\s\-"'][^\s"']*` (no quote character anywhere in a bare value). Class check of the whole pattern: a quoted value can fake the sub-command in two ways, by backtracking out of the quoted branch (the reviewed P2) and by a quote inside a bare-looking value (`--worktree a"b check"`: the old `\S*` ate `a"b`, then ` check"` matched). The new bare value closes both. Other points checked and left: `check` followed by a quote still matches (harmless); a quoted script path (`'x/run_approval_gate.py' check`) does not match, as before (not asked).

**New cases** in `test_run_brief_accepts_the_gate_check_with_global_options` (9 -> 19 cases):

| Case | Expect | Proves |
|---|---|---|
| `tools/agent-workflow/run_approval_gate.py check`, `tools\agent-workflow\run_approval_gate.py check` | accept | the boundary keeps path prefixes with both separators |
| `--worktree 'w x' --project-root . check` | accept | a quoted and a bare option still chain |
| `--worktree "a check" record --run R`, same with `'a check'` | refuse | `check` inside a quoted value is not the sub-command (P2) |
| `--worktree "a check"`, same with `'a check'` | refuse | the same with no sub-command (P2) |
| `--worktree a"b check"` | refuse | a quote inside a bare-looking value cannot hide the sub-command (class) |
| `other_run_approval_gate.py check`, `my-run_approval_gate.py check` | refuse | another script is not the gate (P3; hyphen prefix too) |

**Tests** (each once, through the slot, project venv, worktree `src` on the path): `test_brief_lint.py` + every importer of `brief_lint` (`test_guard_settings`, `test_audit_extract`, `test_cli_worker_identity`, `test_cli_worker_live`, `test_cli_worker`): `383 passed, 3 skipped` (the 3 skips are pre-existing). After two comment-only shortenings for the formatter, `test_brief_lint.py` alone: `168 passed, 3 skipped` (the gate form test grew by 10 cases). Ruff: `All checks passed!`; `ruff format --check`: `2 files already formatted`.

**Mutants** (scratch copy of `tools/`, `hooks/`, `.agents/`; runner `.tmp/T-GATEFIX/mut3.py`; control `168 passed, 3 skipped, 1 error`; the error is also in the control, absent in place, cause not investigated): m1 old bare value `[^\s\-]\S*` -> killed (5 failed); m2 lookbehind removed -> killed (2 failed); m3 lookbehind `(?<!\w)` only -> killed (1 failed, the hyphen case); m4 bare value `[^\s\-"']\S*` (the reviewer's minimal fix) -> killed (1 failed, the `a"b check"` case: that minimal fix alone leaves the class open).

Cleanup: `purge_tmp.py` removed `bt`; refused `.tmp/T-GATEFIX/mut3` (a test inside it left a `.tmp/pm-state` tree, protected): PM to remove. Not run: `mypy` (regex-only change), `test_setup_project` (pre-existing base failures). No configuration value changed: the pattern stays protocol-bound (CLI shape of the gate); audit row of Fix round 1 holds.

## Handoff

- **Current status:** fix round 1 done: the 3 P1 and the P3 of review 2 are closed; the three affected test files plus every importer pass (`455 passed, 3 skipped`, then `242 passed, 3 skipped` on the final gate/lint/no_window/adapter set); mutants 7 of 7 killed after one added case; ruff clean. Nothing committed (the PM commits).
- **What was already done:** Step 0, build, README and SKILL, turn-2 mutants, Fix round 1 (class audit, red, fixes, green, mutants, cleanup).
- **What the next agent must do:** the delta-only re-review of `source_tree`, `load_in_child`/`_load_no_window` and `_GATE_CHECK` plus their tests; the PM syncs `.claude/skills/`, removes `.tmp/T-GATEFIX/mut`, then commits.
- **What must not be repeated:** the red, green and mutant runs (logs in `.tmp/T-GATEFIX/`); the subprocess-versus-in-process design choice; the class audit above.
