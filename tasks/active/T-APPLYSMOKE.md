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
