# T-CIFIX-1205B: the two failure groups of CI run 47498144931 (main 5fc7d89f)

## Brief header

- **Goal:** root cause of each failure group, then one complete fix; both groups green locally in the CI's order.
- **Done check:** root cause with evidence per group; `tests/test_unbounded_waits.py`, `tests/dedup/`, `tests/apply/` and the tests importing a changed module green; FAISS file green with `CUDA_DEVICE_ORDER` unset and set; 3-6 mutants killed; ruff, `ruff format --check`, mypy win32 and linux on changed files.
- **Scope:** the two failure groups, their tests, this task file. **Out of scope:** an apply stop path, profile keys.
- **Step budget:** about 60 tool calls. **Run limit:** GPU only for the FAISS test file (PM note mid-task: no CUDA run while a peer job holds the GPU). **Trivial:** no.
- R-IDs: R-031, R-040; decisions 75-77, 523, 702.

## Step 0 (approved in the brief)

1. **Unknowns and failure modes:** (a) whether the apply waits can be bounded without a new profile key; (b) which process-wide state the FAISS tests inherit and why the ubuntu job changed; (c) a fix that hides the leak instead of removing it; (d) weakening the production order check (forbidden).
2. **Questions:** none open. Proposed answer to (a), taken as a PM decision pending review: no (see Group 1).
3. **Plan:** reproduce each group; fix group 1 (bound or classify with evidence); fix group 2 at the cause (env leak between tests) and make the FAISS fixture set its own precondition; run the test sets, mutants, lint, mypy.

## Task brief

- **Task name:** T-CIFIX-1205B. **Responsible role:** dev (assigned agent). **Model:** Claude Code, claude-opus-5-5 (from the session environment; effort not stated to me).
- **Constraints:** no commit, no `git stash`, no `.secrets/`, no paid or network calls, no `apply --execute`.

### Research required before code

Project-owned code only (no external API is relied on beyond pytest's `MonkeyPatch` and xdist's `-n`, both already used across the suite). Files read: `tests/test_unbounded_waits.py`, `tests/unbounded_waits.json`, `src/curation/teardown.py` and `src/curation/cancel.py` (API outline), `src/curation/apply/execute.py`, `src/curation/gpu_pass/environment.py`, `src/curation/dedup/search.py` (diff 2d0913c4..5fc7d89f), `tests/dedup/test_t011b_faiss_gpu.py`, `tests/dedup/test_p3_search_timeout.py`, `tests/dedup/test_gpu_exact_device_dispatch.py`, `tests/conftest.py`, `.github/workflows/ci.yml` (pipeline group: one pytest per tree, `-n 2`).

### Configuration impact

None: no runtime source changes. The changes are a test fixture, a test helper, a test and the wait allowlist; no profile key, stage hash input or default changes.

## Steps

1. Group 1 reproduced: three unclassified waits, all in `apply/execute.py::_run_plan` (`future.result`, `wait`, `with ThreadPoolExecutor`). The T-AF-24 refactor moved the pool from `run_apply` into `_run_plan` (plus FIRST_COMPLETED back-pressure); the old `run_apply` row (class `defect`, T-HANG Q4/C2) no longer matched.
2. Group 1 decision: `src/curation/apply/` has no `cancel`, `teardown` or timeout anywhere (grep), and the apply CLI installs no stop scope, so `await_settled`/`stop_cutoff` would have no stop to bound against and no configured clock; bounding needs an apply stop path plus a new profile key (out of scope; the brief expects no key change). Rows re-located to `_run_plan` with the same `defect` class and reason, one per call.
3. Group 2 reproduced (order unset, this machine): FAISS file alone 14 failed / 21 passed; `test_gpu_exact_device_dispatch.py` then the FAISS file in one process (`-p no:xdist`): 59 passed. Cause: `set_cuda_device_order` writes `os.environ` directly; dispatch tests that reach it without monkeypatching the variable leave `PCI_BUS_ID` set for every later test on that process, and the `use_faiss` fixture (a GPU-build double already in `sys.modules`) passed only on that inherited value.
4. Why after 4d413cf8: CI runs each tree with `pytest -n 2` (load scheduling). `tests/dedup -n 2`, order unset: with the new `test_p3_search_timeout.py` 3 FAISS failures, 380 passed; same run with `--ignore` of that module: 377 passed. The new module changed which xdist worker received the FAISS tests relative to the leaking tests (CI saw 14 on gw0).
5. Fix: root autouse fixture `_a_test_leaves_cuda_device_order_as_it_found_it` (`tests/conftest.py`) rewinds the variable after every test through `tests/process_env.py::rewound` (removes the leak); `use_faiss` sets `CUDA_DEVICE_ORDER=PCI_BUS_ID` with `monkeypatch` (the precondition a GPU worker establishes before importing FAISS). `set_cuda_device_order` is untouched.
6. Verification: FAISS file unset 35 passed, set 35 passed; `tests/test_unbounded_waits.py` + new isolation tests 9 passed; `tests/dedup -n 2` unset 386 passed; mutants 6/6 killed; lint, format, mypy clean.

## Completion report

- **Work completed:** both groups root-caused and fixed (test side only).
- **Result and evidence:** see Steps 3-6 and Checks.
- **Important changes and reasons:**
  - `tests/unbounded_waits.json`: `run_apply` row replaced by three `_run_plan` rows (class `defect`), re-located by T-AF-24.
  - `tests/conftest.py`: autouse rewind of `CUDA_DEVICE_ORDER` (cause of group 2).
  - `tests/process_env.py` (new): the `rewound` context manager.
  - `tests/dedup/test_t011b_faiss_gpu.py`: `use_faiss` establishes the order itself.
  - `tests/dedup/test_cuda_order_isolation.py` (new): 3 tests of `rewound` (absent stays absent after production writes it; present restored after change or removal; restored when the body raises).
- **Problems, risks and remaining work:** PM decision pending user review: the apply chunk pool stays an unbounded `defect` until the apply script gains a stop path and a teardown budget (a new apply profile key). Leak removal is a rewind, not a failure, because writing the variable is the intended product effect.

### Checks (commands through `tools/agent-workflow/test_slot.py`, basetemp `.tmp/cfx/bN`)

| Check | Result |
|---|---|
| FAISS file, `-p no:xdist`, order unset / `PCI_BUS_ID` | 35 passed / 35 passed |
| `tests/test_unbounded_waits.py tests/dedup/test_cuda_order_isolation.py` | 9 passed |
| `tests/dedup -n 2`, order unset | 386 passed |
| `tests/apply -n 2`, order unset | 189 passed, 2 skipped |
| `tests/gpu_pass -n 2`, order unset | 1119 passed, 22 skipped |
| `tests/apply tests/gpu_pass tests/concepts -n 2` in one command | stopped at the 20-min background limit, no result; its two pytest processes had exited when checked (none left) |
| Mutants (scratch copies; runner kept at `.tmp/T-CIFIX-1205B-mutants.py`): M1 absent not removed, M2 no `finally`, M3 present not restored, M4 drop `wait` row, M5 drop `future.result` row, M6 stale `run_apply` row | 6/6 killed; baselines 0 failures |
| `ruff check` (4 changed .py) | `All checks passed!` (after fixing one I001 in the new test) |
| `ruff format --check` | `4 files already formatted` |
| mypy `--platform win32` / `linux` | `Success: no issues found in 4 source files` (both) |
| VRAM | before 0 MiB, no compute process; after 0 MiB, none |

`not_run`: a mutant removing the `use_faiss` setenv (its effect is the pre-fix run of step 3: 14 failed on the same fixture bytes; not re-run because the PM held CUDA runs mid-task); `tests/concepts` (writes the order through `concepts.worker`; step budget spent after the combined run timed out); the full suite (worktree rule; the conftest fixture affects every tree, so CI is the full check); a CI run (PM).

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Does production write the order process-wide? | `src/curation/gpu_pass/environment.py:25-36`, `src/curation/concepts/worker.py:174` | raw | `os.environ["CUDA_DEVICE_ORDER"] = ...`, no restore | source-verified |
| Does apply have a stop path or clock? | grep `cancel|teardown|timeout` in `src/curation/apply/` | raw | no match | source-verified |
| Does the CI split trees across xdist workers? | `.github/workflows/ci.yml:242` | raw | `pytest -q -p no:cacheprovider -n 2 ... "$tree"` | source-verified |
| Did the new module shift the failure? | runs b4/b5 (step 4) | experiment | 3 failed with it, 0 without | experiment |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| `_CUDA_ORDER_VAR = "CUDA_DEVICE_ORDER"` (`tests/conftest.py`) | n/a | n/a | n/a | n/a | protocol-bound (CUDA runtime variable name) |
| `"FASTEST_FIRST"` in the isolation test | n/a | n/a | n/a | n/a | test-only |
| Apply pool waits (`_run_plan`) | none (no apply clock exists) | n/a | n/a | n/a | defect (classified, pending a stop path) |

## Handoff

- **Current status:** both groups fixed locally; not committed.
- **What was already done:** see Steps and Checks.
- **What the next agent must do:** the PM reviews and commits; confirm on CI (ubuntu pipeline group, fit-vlm jobs); decide whether to queue an apply stop path plus teardown budget to bound the three `_run_plan` waits.
- **What must not be repeated:** the base-vs-new xdist reproduction (step 4) and the leak reproduction (step 3); do not weaken `set_cuda_device_order`.

## Noticed, not done

- `tests/dedup/test_gpu_exact_device_dispatch.py` tests that call `_cuda_devices` without monkeypatching the variable still write it; harmless now (rewound per test), so left as is.
