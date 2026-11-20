# T-UREJECT: a user reject is final; cloud backend example concurrency 8

- **Task name:** T-UREJECT (kind: code). R-001, R-007, R-002, R-035; decisions 387, 388, 375.
- **Responsible role:** developer (worktree `ureject`, no Git write, the PM commits).
- **Goal:** (1) a review `reject` by the user alone removes the image, a validated required profile key; (2) the Haiku cloud backend example `max_concurrency` is 8 with its T-CONC8 provenance.
- **Done check:** new tests in `tests/decision/test_s8_two_judges.py` pass; the named suites pass; ruff, ruff format --check and mypy clean on changed files.
- **Scope:** `src/curation/decision/`, `src/curation/profile/` (model, reads), example configs, docs, tests, this file.
- **Out of scope:** local backend values, the review export, `tasks/STATUS.md`, `DECISIONS_INDEX.md` (PM-owned).
- **Trivial:** no (Step 0 below; the brief approved the scope, so work continued).

## Step 0

1. **Unknowns and failure modes:** the S8 stage hash moves (pin tests); a key that is `Bool()` in the model must also be refused by the settings reader; a user reject against an agent `keep` (dissent rule of 375) needs a stated winner; `lead_verdict` ordering must not make an agent verdict lead when a user reject is present; the extended example profiles inherit the base `decision` block, so only the base needs the key.
2. **Questions:** none blocking. Proposed answers: key `decision.user_reject_final` (boolean, required, example `true`); user reject beats an agent keep (gold, R-007); salt stays `decisions.policy.v8` (the new required key is read by S8, so `stage_hash_input("S8")` moves with it, as T-R001 did).
3. **Plan:** (a) key in model, reads, settings, run, policy; (b) example profile; (c) tests; (d) docs; (e) two example concurrency values; (f) suites, lint, mypy, mutants.

## Configuration impact

| Setting | Schema | Profile source |
|---|---|---|
| `decision.user_reject_final` | `profile/model.py` `Bool()`, required | `configs/curation.example.yaml` `true`; inherited by every extending profile |
| `vlm.backends.cloud_claude.max_concurrency` (example) | existing integer key | `configs/curation.dev.e2elarge.yaml:116`, `experiments/aesthetic/pipeline.claude.example.yaml:13` |

Read rule: `decision.user_reject_final` -> `("S8",)` in `profile/reads.py`.

## Rule

`reject_confirmed(panel, min_judges, user_final)`: when `user_final` and the user's own verdict is `reject`, it is confirmed alone. Otherwise decision 375 as before (agent judges, floor 2, a `keep` among them is dissent). `lead_verdict` is unchanged: a user `keep`, `unsure` or `refused` leads, so it ends the question before `reject_confirmed` is asked.

| Panel | key true | key false |
|---|---|---|
| user reject alone | removed (`REVIEW_REJECT`) | `UNCONFIRMED_REJECT`, `second_judge` (375) |
| user reject + agent keep | removed (user wins, gold) | `UNCONFIRMED_REJECT` (dissent) |
| user keep + agent rejects | kept | kept |
| user unsure/refused (+ agent rejects) | not a reject, `UNRESOLVED_REVIEW` | same |
| agent rejects only | floor 2, a keep blocks | same |

## Steps

- Steps 1-2: key wired through model, reads, settings (`_bool`), run, policy; example profile `true`.
- Step 3: tests added (pure rule, key off, property, settings override/refusal/missing, stage). Docs updated: `docs/stages/S8-policy.md`, `contracts/README.md` (`docs/execution.md` does not state the two-judge rule; untouched).
- Step 4: Haiku examples set to 8 with T-CONC8 provenance.

## Configuration audit

| Operational value | Validated path | Validation | Example | Override + refusal tests | Class |
|---|---|---|---|---|---|
| user reject final | `decision.user_reject_final` | `Bool()` in the model; `settings._bool` refuses non-bool and a missing key | `configs/curation.example.yaml` true | `test_the_user_reject_key_reaches_the_policy_and_both_values_are_read`, `test_a_non_boolean_user_reject_key_is_refused_with_its_key`, `test_a_missing_user_reject_key_is_refused_never_defaulted` | configurable |
| `Policy.user_reject_final = False` | the Policy field | settings always pass the profile value | n/a | tests build it explicitly | test-only |
| `REJECT_MIN_JUDGES_FLOOR` (agent judges) | unchanged | unchanged | | unchanged tests | safety-bound |
| `USER_JUDGE = "user"` | unchanged | | | | protocol-bound |
| Haiku `max_concurrency` 8 | existing `vlm.backends.<name>.max_concurrency` | existing integer validation | the two example files | existing tests of the key | configurable |

## Results

- Suites (`-n 2`, `-o pythonpath=src`): `tests/decision`, `tests/profile/test_examples_and_modes.py`, `test_config_key_effect.py`, `tests/gpu_pass/test_gpu_settings.py`, `test_s2_adopt_parts.py`: 626 passed before the new tests; `tests/review tests/export tests/cli tests/profile` + two-judges file: 228 failed, all `tests/profile/test_schema_export.py` (schema drift); fixed by `python -m curation.profile.export --dir contracts/schemas --write` (only `profile.v0.schema.json`, +2 lines); `test_schema_export.py` + `test_examples_and_modes.py` then 645 passed; `test_s8_two_judges.py` + `test_config_key_effect.py` 76 passed after the last test edit.
- Pins: none of the four digest-pin suites moved. The S8 pin (`test_s8_settings.py:282`) is computed from a fixed `stage_input` stub in the unit-test helper, so the new read rule cannot change it there; the real S8 stage hash moves in production because `decision.user_reject_final` is in `stage_hash_input("S8")` (read rule), as the profile `config_hash` does. The policy salt stays `decisions.policy.v8`.
- Mutants (`.tmp/ureject-mutants.txt`): M1-M7 all killed (confirm returns False; user non-reject confirms; non-user reject confirms; key not passed in `apply_verdicts`; key ignored in `reject_confirmed`; `run.py` ignores the setting; bool check removed).
- Lint: ruff check clean, ruff format --check clean, mypy win32 and linux clean on the 7 changed source/test files.
- Other cloud-backend examples with 4: none (`experiments/aesthetic/pipeline.gemini.example.yaml:14` is 2, a Gemini backend; test fixtures with 4 are local `main` backends).
- Noticed, not done: the Gemini example's `max_concurrency: 2` has no T-CONC8-style measurement (not asked).

## Pre-mortem

A profile from before this change lacks the key and is refused (intended, a required value). A user `reject` row without `source: user` (an agent) never counts as the user (`judge_of`). A user reject on an item S8 did not send to review or keep in doubt is untouched (`apply_verdicts` returns `none`). `lead_verdict` with a user reject and an agent keep returns the first reject; either leads to `REJECT`.

## Handoff

- **Current status:** see the report.
- **What must not be repeated:** the full suite; a salt bump (the hash already moves with the key).
