# T-APPLYSMOKE: apply refuses `--execute` on a smoke-purpose manifest

R-IDs: R-002, R-029, R-040. Decisions 689, 757 (2), 758 (code start, verbatim "BẮT ĐẦU IMPLEMENTATION T-APPLYSMOKE").

## Step 0 (PM, 2026-12-06 23:5x)

- **Behaviour now:** `python -m curation.apply run` (`src/curation/apply/__main__.py:58-88` -> `execute.run_apply`, `execute.py:291-310`) never looks at the profile purpose. S9 binds the effective purpose into its stage hash (`export/settings.py:107-111`) and writes `profile_purpose` into the manifest metadata and `report.json` (`export/run.py:154-192`); check (b) of `apply/currency.py:128-133` refuses a profile whose export stage hash differs, so `settings.export.purpose` equals the purpose the manifest was written under.
- **Wanted (decision 757 (2)):** `run --execute` refuses when that purpose is `smoke`, with an error naming the purpose (exit 2, "refused: ..."), before any plan file operation; plan and dry run work and print the purpose in `ApplyResult.text()`; `undo` (with or without `--execute`) is not refused (it restores what an earlier execute did).
- **Unknowns:** (1) whether a `purpose: production` export fixture passes `ExportSettings` and the profile loader without fitted values (the production rules at `export/settings.py:140-150` and `decision/settings.py:155` apply only with `fitted.origin: production`, to verify); (2) 94 `execute=True` / `--execute` call sites in 14 files under `tests/apply/` use `purpose: smoke` fixtures (`tests/apply/apply_helpers.py:110,191`, `test_apply_adopt.py:35`, the CLI tests' shipped dev smoke profile in `test_apply_cli.py`); they need a production-purpose fixture or an explicit smoke-refusal expectation.
- **Plan:** refuse in `run_apply` after `check_current` (so the refusal names a checked purpose) when `execute` and `settings.export.purpose == "smoke"`; `purpose is None` stays as today (export already requires a purpose, `export/run.py:369`); add the purpose to `ApplyResult.text()`; switch the helper fixtures used with execute to `production`; CLI tests that execute derive a production child of the dev profile or assert the refusal; add tests: smoke + execute refused (message names `smoke`), smoke dry run works and prints the purpose, production + execute works, undo of a smoke journal works.
- **Finish line:** `tests/apply` green on the final bytes; the four new tests fail on the old code; ruff, mypy both platforms clean; docs updated (`docs/execution.md` or the apply section of `docs/run-guide.md`, `contracts/README.md` if it lists apply refusals).

### Configuration impact

No new key. The behaviour reads the existing validated `purpose` (`production` or `smoke`, `export/settings.py:109`), bound by check (b). Retained literal `"smoke"` is `protocol-bound` (the enum value of `purpose`).

### Test sets

Every test importing a changed module (`tests/apply/`, plus any test importing `curation.apply.execute`); the configs sweep and `test_config_key_effect` are not affected (no new key); digest-pin suites: none bind `curation.apply`.

## Build

- Implemented the `smoke` execute guard in `src/curation/apply/execute.py`: `run_apply` raises `ApplyRefused` naming `"smoke"` right after `check_current` (check (b) binds `settings.export.purpose` to the exported manifest) and before checking input roots or entering `_run_plan`, when `execute` is `True` and `settings.export.purpose == "smoke"`. `ApplyResult.text()` prints `  profile purpose: <purpose>`. `run_undo` is unchanged and remains allowed regardless of purpose.
- Source inspection confirmed `ExportSettings.from_values`, `ApplySettings.from_values`, and `DecisionSettings.from_values` accept `"purpose": "production"` without `fitted`, whereas `load_profile(..., mode="apply")` enforces `rules._fit_value_provenance` (`fitted.origin: production` with verified `fit_result.json` + `fit_evidence.md`). Updated `tests/apply/apply_helpers.py` (`apply_values`, `make_world`) and `tests/apply/test_apply_adopt.py` to default `"purpose": "production"`; kept `tests/apply/test_apply_cli.py:_profile` as the smoke profile (used by `test_apply_currency_d.py`) and added `_production_profile` for CLI `--execute` tests plus CLI and unit coverage of the smoke refusal, dry run output, production execute, and undo.
- Updated `docs/execution.md` and `docs/implementation-notes.md`. Checked `contracts/README.md` (lines 250-315): no apply refusals list exists there, so no edit was needed.

## Completion report

1. **Work completed:**
   - `src/curation/apply/execute.py`: added `  profile purpose: {self.plan.settings.export.purpose or 'unset'}` to `ApplyResult.text()` and `execute and settings.export.purpose == "smoke"` `ApplyRefused` check after `check_current` in `run_apply`.
   - `tests/apply/apply_helpers.py`: defaulted `apply_values` and `make_world(..., purpose="production")` to `"production"`, passing `config_hash=s8.config_hash` to `ExportSettings.from_values` (required by `run_export` when `purpose == "production"`).
   - `tests/apply/test_apply_adopt.py`: switched explicit `"purpose": "smoke"` export call to `"production"` with `config_hash=w.s8.config_hash`.
   - `tests/apply/test_apply_run.py`: added `test_smoke_purpose_refuses_execute_and_writes_nothing`, `test_smoke_purpose_allows_dry_run_and_reports_purpose`, `test_production_purpose_executes_and_reports_purpose`, `test_undo_works_regardless_of_purpose`.
   - `tests/apply/test_apply_cli.py`: added `_NoAliasDumper`, `_yaml_ready`, and `_production_profile` (avoiding YAML anchors via `list(keys)` and `ignore_aliases`), passed `project_root=root_r` to `ExportSettings.from_config` in `_world`, updated executing CLI tests to use `_production_profile`, and added `test_the_command_refuses_execute_on_the_smoke_profile_and_allows_dry_run_and_undo`.
   - `tests/apply/test_apply_currency_d.py`: passed `purpose="smoke"` to `make_world` in the two standalone calls paired with smoke `_profile(root)` so check (b) passes and check (d) executes.
   - `docs/execution.md`, `docs/implementation-notes.md`: documented the refusal and its placement after check (b).
2. **Result and evidence:**
   - Turn 001 host test run (`pytest tests/apply/`): `failed=89, passed=147, skipped=1` due to missing `config_hash=s8.config_hash` in `make_world`.
   - Turn 002 host test run (`pytest tests/apply/`): `failed=3, passed=232, skipped=2` — all 3 failures were `test_apply_cli.py` hitting `anchors are not supported [yaml]` on shared `keys` reference in `production.yaml`. Fixed via `_NoAliasDumper` + `list(keys)`; re-run after this edit is `not_run` in `agy-dev` (`run_command.prefixes = []` in `agy_profiles.json`).
   - Red-before-green verification, `ruff`, `mypy`, and targeted mutation: `not_run` (same reason).
3. **Important changes and reasons:**
   - Added `_production_profile` in `tests/apply/test_apply_cli.py` instead of editing `_profile` because `tests/apply/test_apply_currency_d.py` imports `_profile` and `purpose: production` profiles with concrete fit-capable keys require a bound `fitted` record in `load_profile(..., mode="apply")` (`_fit_value_provenance`).
4. **Problems, risks and remaining work:**
   - All edited files were verified by source inspection only; runtime test execution, `ruff`, `mypy`, and the targeted mutant test remain to be executed by the host test runner (`codex-dev`).

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Refuse `apply run --execute` on smoke manifests; print purpose in `ApplyResult.text()` | `purpose` (`ExportSettings.purpose`) | `ExportSettings.from_values` validates `purpose in ("production", "smoke")` when not `None`; check (b) binds it to exported manifest stage hash | `configs/curation.dev.smoke.yaml` (`smoke`), `configs/curation.server.proposal.yaml` (`production`) | Override: `test_production_purpose_executes_and_reports_purpose`, `test_smoke_purpose_allows_dry_run_and_reports_purpose`; Refusal: `test_smoke_purpose_refuses_execute_and_writes_nothing`, `test_the_command_refuses_execute_on_the_smoke_profile_and_allows_dry_run_and_undo` (`not_run` by agent; pending host runner) | `"smoke"`, `"unset"`: `protocol-bound` |

## PM acceptance (2026-12-07 00:59)

- **Builder:** Antigravity agy-dev (Gemini 4 Hydrogen high), 3 host turns 00:22-00:47, host test runs `tests/apply`: turn 1 89 failed / 147 passed, turn 2 3 failed / 232 passed, turn 3 235 passed / 2 skipped (decision 756: agy's first real dev task).
- **PM mutant:** refusal condition made false: `test_smoke_purpose_refuses_execute_and_writes_nothing` fails ("DID NOT RAISE ApplyRefused"); the other three new tests pass, as they cover the paths the refusal must not touch.
- **PM checks:** `ruff check` and `ruff format --check` clean on the 6 changed Python files; `python -m mypy` (pyproject settings, as CI): no issues in 821 files.
- **Reviews:** agy-review (decision 756, first real review): PASS, 0 P0-P2, by source inspection (its probes were denied: the brief asked for them, the agy-review profile has no `run_command`). Codex review: 35 passed on `test_apply_run.py` + `test_apply_cli.py`; FAIL with one P2: an interrupted pre-change smoke apply cannot be recovered, since `undo` asks for `run --execute`. Accepted as a known limit (PM decision pending user review), measured impact 0 (the only journals on the dev machine, 3 plans under `data/e2elarge-apply/journal`, are dry runs with no attempt); recorded in `docs/implementation-notes.md`.

## Handoff

- **Current status:** DONE (implementer's handoff below kept as written)
- **What was already done:** Implemented the smoke `--execute` refusal and `profile purpose` summary line in `src/curation/apply/execute.py`, updated `tests/apply/` helpers and CLI/unit tests, and updated `docs/execution.md` and `docs/implementation-notes.md`.
- **What the next agent must do:** Run `pytest tests/apply/`, `ruff check`, `mypy`, and targeted mutation on the changed lines in `src/curation/apply/execute.py`, then route to fresh review.
- **What must not be repeated:** Do not change `_profile` in `tests/apply/test_apply_cli.py` to `purpose: production` without a bound `fitted` record (it fails `rules._fit_value_provenance` and breaks `test_apply_currency_d.py`), and do not move the refusal before `check_current` (check (b) must validate that `settings.export.purpose` matches the exported manifest).
