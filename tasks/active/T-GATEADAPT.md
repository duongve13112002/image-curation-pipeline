# T-GATEADAPT — approval-gate adapter

## Task brief

- **Goal / done check:** Bind the approval gate to the existing full profile loader; record and check a dev profile, refuse one changed value and a missing profile; setup check remains green. R-040; decisions 424 and 435; S04.
- **Responsible role:** assigned worker; **model and effort:** not explicitly set.
- **Scope:** profile adapter, `.agents/project.json`, tests, this task file, applicable gate documentation. No Git writes, GPU, network or paid calls.
- **Current status:** READY FOR PM REVIEW; platform mypy and setup check remain PM-owned or blocked.
- **What was already done:** adapter, real binding and targeted test completed.
- **What must not be repeated:** do not waive the gate or implement another parser.
- **Ignored evidence paths:** none yet; test evidence is not yet produced.

## Step 0

1. **Unknowns and failure modes:** full resolved values could omit sections or encode sentinels incorrectly; inherited profiles and changed values must be checked; the project interpreter and test tools are unverified.
2. **Questions:** (1) Implementation command required by AGENTS.md: request `BẮT ĐẦU IMPLEMENTATION T-GATEADAPT`. (2) Scratch profile restriction: `record` help says `configs/`, but `normalize_profile` checks only project-root containment; actual loader behavior remains to be tested.
3. **Plan:** (a) finish research and configuration impact; (b) add a thin adapter around `load_profile` and bind it; (c) verify record/check/refusal, required suites, static checks and 3–5 scratch mutants; (d) complete audit and handoff. Finish when all requested checks are reported with evidence.

### Research required before code

Read the full approval gate, project binding, profile loader and schema, CLI profile entry, and gate tests; verify the installed interpreter and import origin. No external API is proposed.

### Configuration impact

The binding fields `.agents/project.json:python.runtime_config_module` and `python.runtime_config_loader` select the loader. The adapter must expose the complete validated `Config.values` from `src/curation/profile/load.py` and `spec.py`, including inherited sections and sentinels, without adding profile keys or defaults. Model, provider, paths, resources, concurrency, timeout and lifecycle values remain the existing profile values; each is covered by the full-profile serialization audit. Profile path is the existing gate input, validated by `normalize_profile` and the loader; no path restriction change is planned.

## Steps

- Step 0: source inspection began; `runtime_config_module` is null and `load_profile` returns `Config.values` rather than `.settings`.
- Next: await the required implementation-start command; finish research and verify the adapter contract.
- Step 1: decision 436 authorizes implementation; CLI `src/curation/cli/main.py:300` calls the same loader, and package import resolved to this worktree's `src/curation/__init__.py`.
- Next: bind an adapter using `to_json_data(Config.values)`; this avoids `canonical_json()`, which intentionally omits one eager-schedule block (`config.py:96`).
- Step 2: added `src/curation/profile/approval.py` and `tests/profile/test_approval_adapter.py`; the test supplies a labelled temporary binding because the real binding edit was rejected.
- Next: run the requested suite and static checks; a pre-tool hook rejected the combined `.agents/project.json` patch as `protected target`, and a separate gate-test edit as `hook/launcher files are protected`.
- Step 3: PM set `.agents/project.json:13` to `curation.profile.approval`; the test now asserts the real binding and loader without a substitute.
- Next: focused pytest is queued for 1 slot; 4 scratch mutants prepared, and both Ruff checks pass.
- Step 4: focused pytest passed 1 test; 4 of 4 scratch mutants failed, including a null binding.
- Next: PM runs win32 and Linux mypy; resolve setup check access outside this worker's permissions.

## Completion report

- **Work completed:** adapter `src/curation/profile/approval.py`; PM-set binding `.agents/project.json:13`; real-binding test `tests/profile/test_approval_adapter.py`.
- **Result and evidence:** PM reports 1053 recorded and checked keys, 0 differences, and missing-profile exit 2 for `configs/curation.dev.smoke.yaml`, with `.tmp/pmgate/appr`; PM reports profile, binding, gate and setup tests: 2477 passed, 2 skipped in 3938 s. Focused command: main-checkout `test_slot.py -- <venv-python> -m pytest tests/profile/test_approval_adapter.py -q -p no:cacheprovider -o pythonpath=src --basetemp .tmp/gate2`: 1 passed in 6.62 s. Test changes inherited `storage.read.parallel_reads` 5 to 6: check exit 1; missing profile exit 2.
- **Important changes and reasons:** `to_json_data(Config.values)` includes the complete inherited profile, including the eager schedule omitted by profile hashing.
- **Problems, risks and remaining work:** direct setup check failed with `PermissionError` on a denied path; PM runs mypy on win32 and Linux. PM reports `.tmp/gate` ACL-locked in worker sandbox and used `.tmp/pmgate`. Prior protected edits were not retried. `runs/` profile acceptance remains unmeasured; test covers `.tmp/`.
- **Checks:** `ruff check` output `All checks passed!`; `ruff format --check` output `2 files already formatted`. Four scratch mutants killed: null binding, empty settings tree, invalid root, missing adapter result; focused pytest failed for each. No profile key, stage hash or JSON reader changed, so conditional sweeps do not apply. GPU, paid calls, live model and worker mypy: not_run by scope.

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Existing loader | `src/curation/profile/load.py:235`, `src/curation/profile/config.py:66` | raw | Validated merged values and JSON-ready sentinel conversion exist. | source-verified |
| Path restriction | `tools/agent-workflow/run_approval_gate.py:128,236`; `tests/profile/test_approval_adapter.py` | raw and test | Help says `configs/`; gate enforces root containment. A `.tmp/` inherited profile passed the focused test; `runs/` is unmeasured. | source-verified / experiment |
| CLI and binding | `src/curation/cli/main.py:300`, `tools/agent-workflow/project_config.py:148` | raw | CLI loads the validated profile; binding selects the adapter by module and function. | source-verified |
| Full serialization | `src/curation/profile/config.py:66,96` | raw | `to_json_data` includes all values and preserves sentinels; `canonical_json` intentionally drops eager schedule. | source-verified |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Module and loader binding | `.agents/project.json:python.runtime_config_module` and `python.runtime_config_loader` | `project_config.parse` validates identifier and package; gate refuses missing or invalid binding | `.agents/project.json:13-14` | `test_gate_with_real_adapter`: real non-null module; null-binding mutant killed; gate tests cover non-importable loader | configurable |
| Complete resolved values and inherited overrides | full `Config.values`, validated by `PROFILE_SPEC` and `run_rules` | `load_profile` merges and validates the profile chain | `configs/curation.dev.smoke.yaml` and `.tmp/` test overlay | `test_gate_with_real_adapter`: 5 to 6 refuses, missing profile refuses; equality checks all 1053 flattened values | configurable |
| JSON representation and sentinel identity | `Config.values` JSON serialization | `to_json_data` converts sentinels and nested immutable containers | `configs/curation.dev.smoke.yaml` | empty-tree mutant killed; complete output equality tested | protocol-bound (`json` mode) |

## Handoff

- **Current status:** READY FOR PM REVIEW; setup permission and platform mypy remain open.
- **What was already done:** real binding, adapter, 1 passing focused test and 4 killed scratch mutants.
- **What the next agent must do:** run both platform mypy checks and resolve setup check access; review and commit.
- **What must not be repeated:** no second profile parser, no Git writes, no secret access.

## Worker completion

- [x] **Changes:** adapter, real binding, integration test and task file.
- [x] **Checks:** 1 focused test passed, 4/4 mutants killed, Ruff passed; setup check denied, platform mypy PM-owned.
- [x] **Cleanup:** 7 scratch mutant files removed; pytest `.tmp/gate2` remains for PM cleanup; `.tmp/gate` ACL-locked per PM.
- [x] **Remaining:** PM platform mypy, setup permission and review.
