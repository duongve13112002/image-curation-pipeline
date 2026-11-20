# T-FAMKEY: one agent-family comparison everywhere (R-007, R-001; decisions 375, 387)

## Step 0 (user-approved scope; recorded P3 finding of T-P3BATCH9)
- Unknowns: none blocking. Questions: none.
- Plan: (1) audit every agent/family comparison in src/ and experiments/; (2) route each through `curation.agent_family`; (3) one variant test per site; (4) S8 digest pins, ruff, mypy, mutants.
- Finish line: no comparison of agent names left verbatim; pin suites unchanged; tests green.

## Configuration impact
None expected and none found: no user value, default or literal added or changed; behaviour differs only for case/space variants of one family name.

## Audit (before -> after)
| Site | Before | After |
|---|---|---|
| decision/verdicts.py `judge_of` | inline strip().casefold() | `family_key` (output byte-identical) |
| ground_truth/silver_judge.py plan `eligible` | verbatim set `&` | `family_barred` |
| ground_truth/keyword_judge.py plan `eligible` | verbatim set `&` | `family_barred` |
| ground_truth/silver_agent_labels.py import `r["agent"] in e["barred"]` | verbatim | `family_barred` |
| ground_truth/keyword_agent_labels.py import (same) | verbatim | `family_barred` |
| ground_truth/hooks.py `without_annotators` | verbatim `not in set` | `family_barred` |
| review/run.py, review/import_.py, review/agent_settings.py, review/export.py `_judged_families` | already `family_key`/`barred` | unchanged |
| ground_truth/silver_judge.py `agent_key` (verdict file-name hash, verbatim by design: artifact identity) | not a family comparison | unchanged |
| ground_truth/concept_review.py `barred` | stored, never compared in that file | unchanged |
| review/export.py `exclude_agents`, `judged` | records verbatim names; consumers compare by family_key | unchanged |
| ground_truth `family_of`/`SameFamilyError` (model id -> config-mapped family) | different notion (model family) | out of scope |
| fit/pairs.py, hooks.py `annotator == "user"` | protocol constant, not an agent family | unchanged |
| experiments/ | no agent-family comparison (folder-name casefolds; annotator labels written only) | unchanged |
