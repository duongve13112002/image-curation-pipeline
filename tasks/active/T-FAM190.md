# T-FAM190: same-family guard for a Claude-family VLM scorer, and the dev Haiku budget drift

Decisions 190 (the Haiku calibration and scoring never use labels a Claude model judged), 188 (Haiku budget 5000 in total, replaces 2000). R-006, R-007, R-008. Found by T-ROW8B Step 0 (`tasks/active/T-ROW8B.md` of the canonical checkout, section f).

## Brief header

- **Goal:** (1) no Claude-judged label can reach a fit or a score of a Claude-family scorer through any path; today `ground_truth.silver.families` is `{}` (`configs/curation.example.yaml:726`), so `silver_for_scorer` (`src/curation/ground_truth/silver.py:779-802`) treats each model id as its own family and a Sonnet label passes for a Haiku scorer. (2) The dev example's `vlm.budget_calls.cloud_claude: 2000` (`configs/curation.dev.example.yaml:118`) matches decision 188's 5000.
- **Done check:** a test where a silver label judged by one Claude model id is refused for a scorer that is another Claude model id, through every caller that consumes labels for a VLM, embedding or keyword scorer; the empty-map behaviour is either refused or proven safe; the dev example says 5000 with its comment citing decision 188; the configuration audit rows and tests exist.
- **Scope:** `src/curation/ground_truth/`, `src/curation/fit/` callers of the family guard, `configs/*.example.yaml` family entries, the matching tests and docs.
- **Out of scope:** any paid call, any run, the S7 stage, the T-ROW8B smoke.

## Configuration impact

Completed in Step 0 below (proposal, awaiting PM approval; no runtime edit made).

## Step 0 (2026-11-15, read-only; nothing edited except this file)

### Root cause analysis (S31)

Class: **a same-family guard that passes when the family map has no entry.** `family_of(model_id, families)` returns `families.get(id, id)` (`silver.py:779-781`), and `families` is `{}` in every example profile (`curation.example.yaml:726`), so each model id is its own family and two Claude ids (`claude-sonnet-5-5`, `claude-haiku-5-5`) are "different families". Nothing else is wrong in the comparison logic; the defect is the default of a missing entry, plus a second gap: no guard is reached by a Claude VLM scorer at all.

Evidence from stored data (read only, `data/t022a-silver`): the silver teacher table `silver_labels.parquet` records `provider=openai_compatible`, `model_id=Qwen3.5-4B`; the agent table `silver_agent_labels.parquet` records judge `model=claude-sonnet-5-5`, `family=claude-sonnet-5-5` (the id itself, because the map is empty). Scorer ids of the profile: `vlm.backends.cloud_claude.model.id=claude-haiku-5-5` (provider `anthropic`), S2 heads and the S3 embedding model of the dev profile. A Haiku scorer's family is `claude-haiku-5-5`, so `agent_for_scorer` would pass the Sonnet labels. The example review provider says `model: sonnet` (an alias), the run recorded `claude-sonnet-5-5`: two spellings of one model, which a per-id map must list separately.

Audit of every place a label's judge is compared with a scorer or another judge:

| # | Place | Compared | Empty or partial map |
|---|---|---|---|
| 1 | `silver.silver_for_scorer` (called by `fit/soft_inputs.py:339`) | teacher `model_id` vs S2 head ids (`scorer_models`) | passes: id = own family. Scorers there are non-Claude heads, so no Claude path today |
| 2 | `silver_agent_labels.agent_for_scorer` (`soft_inputs.py:341`) | stored judge `family` vs scorer family | passes (Sonnet vs Haiku). Stored `family` is the id when written under `{}` |
| 3 | `keyword_agent_labels.keyword_for_scorer` (`cal_inputs.py:229`) | same, scorer = S3 embedding model | passes; scorer is the embedding model, never a Claude id |
| 4 | `cal_inputs.py:215` concept-pair judges | judge family vs embedding family | passes; same reason |
| 5 | `keyword_agent_labels.keyword_labels_of_families` | selects judges by a caller-named family list | **no caller in `src`**; with `{}` the caller must name a model id as a "family". This is the helper decision 190 needs for Haiku (Codex-judged labels only) |
| 6 | `fit/vlm.py:46-48` | none: gold only, no teacher or silver label | safe by construction, but also **no guard and no scorer id**: the day a label source is added it is unguarded |
| 7 | `silver_judge` / `import_silver_judgments` (teacher vs judge) | `exclude_agents` agent names and aliases, not families | alias list must be complete; `silver_judge.py:240` stores `family_of(model)` = own id under `{}` |
| 8 | review imports (`keyword_judge`, `silver_judge`, `concept_review`) | judge `family` stored at judging time, checked equal to the profile's | accepts the own-id family; same class |
| 9 | `profile/rules.py:185-199` (`min_judges`) | distinct families among providers | Sonnet + Haiku would count as two independent judges under `{}` |

So the live exposure is rows 2, 3, 4, 5, 6 for a Claude scorer; rows 1, 7, 8, 9 share the empty-map default.

### Design question: behaviour of a missing entry

Recommended: **fail closed at the guards.** `family_of` keeps its mapping but the guards (1 to 4, and 5 once it takes a scorer id) use a strict lookup `family_of_strict` that raises `FamilyUnmapped` (a `SameFamilyError` subclass, so callers already catching it keep working) when the scorer id or any label's judge/teacher model id has no entry. The profile validator (`profile/rules.py`) adds the same check for the profile's own ids: every `review.agents.providers.<p>.model`, every `vlm.backends.<b>.model.id` and the S2/S3 model ids named in the profile must be keys of `families`, except a value that is still a sentinel (`deploy_required`, `fit_from_*`). `{}` therefore means "nothing may be compared" instead of "everything is its own family". Rows 7 to 9 use the same strict lookup when a family is stored or compared, so a label can no longer be written under an unmapped model.

Values to set (ids only from profiles and run records, nothing invented). Family names are the user's grouping; I propose these and mark them "PM decision pending user review":
- `claude-haiku-5-5`, `claude-sonnet-5-5`, `sonnet` (the alias in the base example): family `claude`.
- `gpt-6.1-sol` (Codex review row of the base example): family `codex`.
- `Qwen3.5-4B` (dev VLM teacher and scorer): family `qwen`; `topiq-nr` (dev `iqa`), `siglip2-so400m` (dev `main_model.chosen`): one family each named after the id. The watermark, NSFW and NudeNet head ids come from the dev profile's own keys; I read them before the edit and map only ids found there. A name for a family is a profile value, not a rule.

Dropped narrow options:
- **Provider-derived family** (`anthropic` from the backend provider). Rejected: `silver_labels` records `provider`, but the agent judges (CLI) and the S2/S3 models record none, so it covers one of three label kinds and still needs a map for the rest.
- **Model-name prefix or list in source** (`claude-*`): forbidden (S36, no hand-written rules).
- **Keep `{}` = own family and only add Claude entries to the examples**: leaves the defect for the next provider.

Cost of the recommendation: every test and helper that uses `families: {}` (12 test files) must map its ids; the base example's `families: {}` makes a fit refuse until the user maps the ids of their profile (the intended behaviour; documented in the comment of that key). `deploy_required` sentinels are exempt in the validator, so the base example still loads.

Also proposed for row 6 and 5: `keyword_labels_of_families` gains a scorer-oriented sibling `keyword_labels_for_scorer(labels, scorer_model_id, families)` that returns the labels whose judges are all of other families, refusing when none remain, and `fit/vlm.py` gets the scorer id (from the bound backend) so any later label source goes through it. I do not wire a Claude silver source into the VLM fit: gold-only stays (decision 190, R-007). Say if you want the VLM-fit wiring left out of this task; then rows 5 and 6 get the helper and a test only.

### Dev budget (decision 188)

`configs/curation.dev.example.yaml:118` `cloud_claude: 2000` becomes `5000`, the comment citing decision 188 (replaces decision 88's 2000, Gemini stays 5). Other places stating the 2000: `docs/implementation-notes.md:209` ("at most 2000 Anthropic"; update to 5000 with decision 188). No test, profile or doc other than these two states the Haiku budget of 2000 (grep of `configs docs tests contracts src AGENTS.md`).

### Configuration impact (proposal)

| Key | Contract | Who fills | Missing entry |
|---|---|---|---|
| `ground_truth.silver.families` | map model id (exact string recorded on the label or in the profile) to a non-empty family name | the user, per profile; example values above | refused (`FamilyUnmapped`) at every guard; profile validator names the unmapped id |
| `vlm.budget_calls.cloud_claude` (dev example) | total Anthropic calls | user, decision 188 | unchanged (`ask_user` in the base example) |

Tests planned (after approval): failing first: Sonnet-judged labels refused for scorer `claude-haiku-5-5` in `silver_for_scorer`, `agent_for_scorer`, `keyword_for_scorer`, the `cal_inputs` concept check and `keyword_labels_for_scorer`; unmapped id refused at each; non-default override test (a family map that joins the two Claude ids); validator refusal test with Hypothesis (`ci` profile) over generated maps and ids; then `tests/ground_truth/`, `tests/fit/`, config sweeps, `test_config_key_effect` and the digest pins. 3 to 5 mutants (drop the strict lookup in one guard, invert the sentinel exemption, skip the stored-family compare).

### Questions (ranked)

1. Approve fail-closed (recommended) over the provider-derived family?
2. Approve the family names above (`claude`, `codex`, `qwen`), or give others?
3. Wire the scorer id into `fit/vlm.py` now, or helper and test only?

Progress: Step 0 written; no edit; about 22 tool calls used.

## Design change (decision 235, 2026-11-15): supersedes PM answer 1 (fail closed)

The user rejected fail closed: which models share a family is an admin setting (`ground_truth.silver.families`); a model id with no entry is its own family, the run continues, and a warning names the id. PM answers 2 (families `claude`, `codex`, `qwen`, one family per other id), 3 (helper and tests only) and 4 (`cloud_claude: 5000`) stand. Decision 234: agent CLIs judge labels; no API judging path was added.

**Behaviour built**
- `family_of` (`ground_truth/silver.py`) returns the map's name or the id itself; for an id with no entry it calls `warn_unmapped` (`profile/families.py`), which logs once per id per process on the project's logger convention (`logging.getLogger("curation....")`, as `curation.vlm` at `vlm/client.py:63` and its `log.warning` at `vlm/client.py:869`): logger `curation.profile.families`. The profile side (`warn_unmapped_model_ids`, called at the end of `Config.check_mode`, `profile/config.py`) uses the same function and returns no `Problem`; modes `fit`, `silver-judge`, `keyword-judge` (`FAMILY_MODES`), never `score` or `route`. `FamilyUnmapped` and the validator refusal are removed.
- Guards (`silver_for_scorer`, `agent_for_scorer`, `keyword_for_scorer`, `keyword_labels_of_families` with a new `model_families` argument, new `keyword_labels_for_scorer`, the concept-label check in `fit/cal_inputs.py`) compare the family recomputed from the recorded model id through the current map.
- **Stored family conflict (answer to the question):** a stored `family` is refused only when it is neither the recomputed family nor the model id itself (`recorded_family`), naming both. Labels stored under `{}` store the model id itself (the Sonnet agent labels of `t022a-silver` hold `claude-sonnet-5-5`), so the refusal does NOT fire for them once the dev map is set: the stored column is ignored and the current map decides (a Sonnet label is then refused for `claude-haiku-5-5`, accepted for a scorer of another family). Safe because the model id, the evidence of who judged, is recorded verbatim next to the column and the comparison never reads the stored value. The refusal does fire for a stored name that is foreign, missing, or from an older non-empty map that has since changed (import the judgments again): a provenance conflict, not a missing entry.
- With `{}` (base example) a Sonnet label and a Haiku scorer are different families and pass with two warnings; this is the user's decision 235, not a defect.

**Current status:** built; `ruff check` "All checks passed!"; `ruff format --check`: only `docs/dependencies-and-environments.md` (not mine, unformatted before this task); bare `python -m mypy`: "Success: no issues found in 502 source files"; 7 of 7 mutants killed on scratch copies (`family_of` ignores the map, conflicting stored family accepted, stored family compared, scorer family not removed from the selection, warning not deduplicated, `score` in `FAMILY_MODES`, agent clash never raised). Not committed (worker).

**Tests (through `test_slot.py`, `-n 2`, short basetemp):** `tests/profile tests/ground_truth tests/fit tests/review tests/vlm tests/cli`: `4315 passed, 7 skipped in 1178.30s` (covers `test_config_key_effect`, the schema export and digest suites, every file importing a changed module). `not_run`: `tests/decision`, `export`, `apply`, `flags`, `gpu_pass`, `storage`, `dedup`, `embedding_eval`, `concepts`, `router`, `stages` (they load the shipped profiles but import no changed module; the earlier fail-closed build passed `router` and `stages` with the same config files, only the family comments and the dev map changed since). No live, GPU, network or paid call.

**What was already done**
- Code: `silver.py` (`family_of`, `recorded_family`), `profile/families.py` (new), `profile/config.py`, `keyword_agent_labels.py`, `silver_agent_labels.py`, `keyword_judge.py` (docstring), `fit/cal_inputs.py`, `profile/{spec,model,reads,rules}.py` (dotted model-id keys, `SJ` and `KJ` read `families`, rule text), `profile.v0.schema.json` regenerated with `python -m curation.profile.export --dir contracts/schemas --write`.
- Configs: dev example maps 20 ids (`claude-haiku-5-5`, `claude-sonnet-5-5`, `sonnet` -> `claude`; `gpt-6.1-sol` -> `codex`; `Qwen3.5-4B` -> `qwen`; the rest, including `gemini-3.8-flash-high` and `gemini-3.1-flash-lite`, named after the id) and `cloud_claude: 5000` (decision 188); base example keeps `{}` with a comment. Docs: `docs/implementation-notes.md` (budget line 209, superseded note, T-FAM190 section), `docs/stages/G-ground-truth.md` row.
- Tests: new `tests/ground_truth/test_family_guard.py`, `tests/profile/test_family_modes.py`; updated `test_silver.py`, `test_rvw_keyword_judge.py`, `test_rvw_silver_judge.py`, `test_noise_pair_review.py`, `test_fit_keyword_labels.py`, `test_config_key_effect.py` (dotted key).

**What the next agent must do:** two reviewers (high-risk); the PM records decisions 234 and 235 as applied.

**What must not be repeated:** do not refuse an id for a missing entry; do not compare the stored `family` column; do not wire a scorer id into `fit/vlm.py`; do not add an API judging path.

### Research evidence (decision 235 build)
| Claim | Class | Source |
|---|---|---|
| `MapOf` keys forbade a dot, so dotted model ids could not be mapped | source-verified | `profile/spec.py` `_KEY`, old note in `docs/implementation-notes.md` |
| Stored silver agent labels: judge `claude-sonnet-5-5`, family `claude-sonnet-5-5`; teacher labels `Qwen3.5-4B`, provider `openai_compatible` | experiment (read-only parquet read of `data/t022a-silver`) | `silver_agent_labels.parquet`, `silver_labels.parquet` |
| The project warns through `curation.*` loggers | source-verified | `vlm/client.py:63,869`, `gpu_pass/host.py:19` |
| Only `fit`, `silver-judge`, `keyword-judge` compare families | source-verified | `fit/__main__.py:102`, `fit/collect.py:64`, `silver_judge_cli.py:36,73`, `keyword_judge_cli.py:88,128`, `concept_judge_cli.py:33` |

### Configuration audit (decision 235 build)
| Value | Validated config | Example profile | Non-default override test | Refusal test | Literal class |
|---|---|---|---|---|---|
| `ground_truth.silver.families` (model id -> family) | `MapOf(model_ids=True)`; non-empty family names | dev example 20 ids; base `{}` | `test_a_family_map_that_joins_two_claude_ids_refuses_the_clash`, `test_labels_stored_under_an_empty_map_are_compared_by_the_recomputed_family`, `test_families_accept_a_dotted_model_id` | `test_a_stored_family_that_conflicts_with_the_map_is_refused` (conflict), `test_families_accept_a_dotted_model_id_key_and_refuse_a_bad_one` (key), `test_a_model_id_resolves_through_the_map_or_is_its_own_family` (Hypothesis, derandomized); an unmapped id is not refused (decision 235): `test_an_unmapped_id_passes_as_its_own_family_with_one_warning`, `test_fit_warns_about_an_unmapped_profile_model_id_and_loads` | configurable |
| `vlm.budget_calls.cloud_claude` (dev example) | existing integer budget key | `5000`, decision 188 | existing ledger budget tests (key unchanged) | existing | configurable |
| `FAMILY_MODES` | data table, `profile/families.py` | n/a | `test_the_judge_modes_warn_about_an_unmapped_review_provider_model` | `test_score_and_route_stay_silent_with_an_incomplete_map`, `test_a_sentinel_model_id_is_skipped` | protocol-bound |
| `_MODEL_ID_KEY` pattern, logger name `curation.profile.families` | `MapOf.model_ids` | n/a | dotted key test | `bad id` refused | protocol-bound |

No hidden default: an unmapped id is its own family by decision 235 and says so in a warning; no value is invented. `fit/vlm.py` unchanged.

### Noticed, not done (decision 235 build)
- Wiring a scorer id into `fit/vlm.py` (gold only; PM answer 3); `keyword_labels_for_scorer` is ready for it.
- S2 head ids other than `iqa` and the S3 text model are known only from stage tables; the guard warns for them at comparison time, the profile check does not see them.
- The warning is once per process; a long-lived process that wants it again calls `reset_warned()`.
- `docs/dependencies-and-environments.md` fails `ruff format --check` before this change.
- Process slip: some tracked source and test edits were applied with small Python scripts under `.tmp/tfam190/` instead of the Edit tool, and the schema, formatting and import order by their tools (`profile.export`, `ruff`); results verified by diff and tests.

### Pre-mortem for the decision 235 design (replaces the fail-closed one below)

1. **A stored `family` is compared.** A label written under `{}` stores `claude-sonnet-5-5`; comparing it with a Haiku scorer mapped to `claude` would pass it. Caught by `test_labels_stored_under_an_empty_map_are_compared_by_the_recomputed_family` (each guard) and mutant M3.
2. **An unmapped id lets a same-family label through silently.** Under decision 235 that passes by design, but it must not be silent, and the same unmapped id on both sides must still clash. Caught by `test_an_unmapped_id_passes_as_its_own_family_with_one_warning` (warning captured, once per id), `test_the_same_unmapped_id_on_both_sides_still_clashes_as_its_own_family`, mutant M5.
3. **A valid run is blocked.** The conflict refusal could fire on labels written under `{}` once the map is set, or the validator could turn an unmapped id into an error or fire in `score` and `route`. Caught by the same legacy test (legacy labels stay usable), `test_fit_warns_about_an_unmapped_profile_model_id_and_loads` (no `Problem`), `test_score_and_route_stay_silent_with_an_incomplete_map`, mutants M2 and M6.

## Superseded: handoff of the fail-closed build (kept for the record; replaced by the decision 235 sections above)

**Current status:** built; `ruff check` "All checks passed!"; `ruff format --check`: only `docs/dependencies-and-environments.md` (pre-existing, not mine) would be reformatted; bare `python -m mypy` "Success: no issues found in 502 source files"; 6 of 6 mutants killed (scratch copy: `family_of` default restored, stored family trusted, scorer family not removed from the selection, `score` mode in `FAMILY_MODES`, agent clash never raised, sentinel reported). Not committed (worker).

**Tests (through `test_slot.py`, `-n 2`):** `tests/profile tests/ground_truth tests/fit tests/review`: 3 failed, 3565 passed, 37 errors; the 37 errors were the silver-judge fixtures refusing my 95-character basetemp (limit 93), not code; the 3 failures were tests that relied on the old own-family default (`test_silver`, `test_noise_pair_review`) or on undotted keys (`test_config_key_effect`); all fixed and rerun green (`test_rvw_silver_judge`, `test_noise_pair_review`, `test_silver`, `test_config_key_effect`, the two new files: 150 passed; `test_silver` + `tests/vlm tests/cli tests/router tests/stages`: 1238 passed, 2 skipped; final recheck of the three edited files: 93 passed). `tests/decision`, `tests/export`, `tests/apply`, `tests/flags`, `tests/gpu_pass`, `tests/storage`, `tests/dedup`, `tests/embedding_eval`, `tests/concepts` (they load profiles but import no changed module) were not run: `not_run` (a combined sweep was stopped for time). No live, GPU or network call.

**What was already done**
- `family_of` fails closed (`FamilyUnmapped`, a `SameFamilyError`); `recorded_family` recomputes a judge's family and refuses a stored one that differs, naming both (`silver.py`, `errors.py`).
- Guards on the recomputed family: `silver_for_scorer`, `agent_for_scorer`, `keyword_for_scorer`, `keyword_labels_of_families` (new `model_families` argument), new `keyword_labels_for_scorer`, the concept-judge check of `cal_inputs.py`; judges and importers use the strict lookup (`keyword_judge`, `silver_judge`, imports).
- Profile: `profile/families.py` (`FAMILY_MODES`: `fit`, `silver-judge`, `keyword-judge`; mode source `profile/reads.py:46-56` `MODES`, callers `fit/__main__.py:102`, `fit/collect.py:64`, `silver_judge_cli.py:36,73`, `keyword_judge_cli.py:88,128`, `concept_judge_cli.py:33`), `Config.check_mode` reports `family` problems; `MapOf(model_ids=True)` lets a key carry a dot (`Qwen3.5-4B`, `gpt-6.1-sol` were unmappable); `ground_truth.silver.families.**` read by `SJ` and `KJ`; schema `profile.v0.schema.json` regenerated by `python -m curation.profile.export --dir contracts/schemas --write`.
- Configs: dev example maps the ids (claude, codex, qwen, the rest named after the id, including `gemini-3.8-flash-high` and `gemini-3.1-flash-lite` found by the new test) and `cloud_claude: 5000` (decision 188); base example keeps `{}` with a comment. Docs: `docs/implementation-notes.md` (budget line 209, superseded note, new T-FAM190 section), `docs/stages/G-ground-truth.md` families row.

**What the next agent must do:** two reviewers (high-risk); the PM records the decisions; re-import any stored label written under `{}` (for example the Sonnet agent labels of `t022a-silver`, stored family `claude-sonnet-5-5`) before a fit reads them: the guards now refuse them naming both families.

**What must not be repeated:** do not trust a stored `family`; do not add a default family for an unmapped id; do not wire a scorer id into `fit/vlm.py` (gold only, decision 190); no `Qwen3.5-4B` style id may be put in a key-restricted map without the `model_ids` option.

### Research evidence
| Claim | Class | Source |
|---|---|---|
| Keys of `MapOf` forbid a dot, so dotted model ids could not be mapped | source-verified | `profile/spec.py` `_KEY` (before the change), `docs/implementation-notes.md` old line 494 |
| Stored silver agent labels hold `claude-sonnet-5-5` with family `claude-sonnet-5-5`; teacher labels hold `Qwen3.5-4B`, provider `openai_compatible` | experiment (read-only parquet read of `data/t022a-silver`) | `silver_agent_labels.parquet`, `silver_labels.parquet` |
| Only modes in `FAMILY_MODES` compare families | source-verified | callers listed above |

### Configuration audit
| Value | Validated config | Example profile | Non-default override test | Refusal test | Literal class |
|---|---|---|---|---|---|
| `ground_truth.silver.families` (model id -> family) | `MapOf(model_ids=True)`; guard `family_of` (non-empty family) | dev example lists 20 ids; base `{}` with comment | `test_a_family_map_that_joins_two_claude_ids_refuses_the_clash`, `test_families_accept_a_dotted_model_id`, `test_families_accept_a_dotted_model_id_key_and_refuse_a_bad_one` | `test_an_unmapped_model_id_is_refused_not_its_own_family`, `test_a_stored_family_that_differs_from_the_map_is_refused`, `test_an_empty_family_name_is_not_a_family`, `test_fit_refuses_an_unmapped_profile_model_id`, `test_the_judge_modes_refuse_an_unmapped_review_provider_model`, `test_a_model_id_resolves_through_the_map_or_is_refused` (Hypothesis, derandomized) | configurable |
| `vlm.budget_calls.cloud_claude` (dev example) | existing integer budget key | `5000`, decision 188 | existing ledger budget tests (key unchanged) | existing | configurable |
| `FAMILY_MODES` (modes and the keys they compare) | data table in `profile/families.py` | n/a | `test_the_judge_modes_refuse_an_unmapped_review_provider_model` | `test_score_and_route_accept_an_incomplete_map` (accepting modes), `test_a_sentinel_model_id_is_exempt` | protocol-bound (which keys name a model) |
| `_MODEL_ID_KEY` pattern | `MapOf.model_ids` | n/a | dotted key test | `bad id` refused | protocol-bound |
| Literals: the error class names, `"family"` problem code | n/a | n/a | n/a | n/a | protocol-bound |

No hidden default: an unmapped id is refused, never replaced. `fit/vlm.py` unchanged.

### Noticed, not done
- Wiring a scorer id into `fit/vlm.py` (it stays gold only; PM answer 3): `keyword_labels_for_scorer` is ready for it.
- S2 head ids other than `iqa` and the S3 text model are not checked at profile level (known only from stage tables); the runtime guard refuses them.
- `docs/dependencies-and-environments.md` fails `ruff format --check` before this change (not mine).
- Process slip: some tracked source and test edits were applied with small Python scripts under `.tmp/tfam190/` (not the Edit tool) and the schema, formatting and import order by their tools (`profile.export`, `ruff`); results were verified by diff and tests.

## PM answers (2026-11-15, pending user review) and pre-mortem (high risk: evidence binding)

PM answers: (1) fail closed, with (a) every guard recomputes the family from the recorded model id through the profile map and refuses a stored `family` that disagrees (names both), (b) the profile check runs only in label-consuming modes, (c) sentinels exempt; (2) families `claude`, `codex`, `qwen`, one family per other id named after the id, in the dev example only (base example keeps `{}` with a comment); (3) helper `keyword_labels_for_scorer` and tests, no wiring into `fit/vlm.py`; (4) `cloud_claude: 5000`, notes updated.

Pre-mortem (three ways the change could pass a same-family label or block a valid run):
1. **A stored `family` is trusted.** A label written under `{}` stores `claude-sonnet-5-5` as its own family; after the map joins the two Claude ids a guard comparing the stored value would still pass it. Caught by: tests that store the id as family (and a stale mapped name) and expect a refusal naming the stored and the recomputed family at `agent_for_scorer`, `keyword_for_scorer`, `keyword_labels_for_scorer`, `keyword_labels_of_families` and the `cal_inputs` concept-judge check.
2. **An id spelling or entry is missing.** The alias `sonnet` and the recorded `claude-sonnet-5-5` are two ids; a map listing one lets the other through as its own family. Caught by: unmapped label id and unmapped scorer id refused at every guard (`FamilyUnmapped`), a map naming only one spelling refused, and a Hypothesis test over generated maps (an id absent from the map is always refused; present always yields the mapped family).
3. **A valid run is blocked.** The check could fire in `score` or `route` (no label read), on a `deploy_required` / `fit_from_*` sentinel, or a gold-only fit (no silver or keyword label supplied) could be refused by the strict lookup. Caught by: `check_mode` tests (accepting `score` and `route` with an incomplete map, refusing `fit`, `silver-judge`, `keyword-judge`), a sentinel-exempt test, and the existing gold-only VLM fit tests staying green.

## Review (Opus)

**Step 0 (read-only reviewer, 2026-11-15).** Unknowns: whether any comparison still reads the stored `family` column; how the real `t022a-silver` labels behave under the dev map; whether the warning is deduplicated across threads and processes. No questions (the brief settles the scope). Plan: (1) read the diff and every `family` use in `src`; (2) run probes on a scratch copy, including the real stored labels read only; (3) run 3 mutants; (4) run the targeted class sweep. Finish line: findings below, then PASS or FAIL.

**Scope read:** `ef6d233..81f892f`. I checked every `family_of` and `["family"]` use in `src/curation`.

**Check 1: every comparison uses the recomputed family**
- `silver_for_scorer` (`silver.py:813-818`), `agent_for_scorer` (`silver_agent_labels.py:405-415`), `keyword_for_scorer` and `keyword_labels_of_families`/`_for_scorer` (`keyword_agent_labels.py:441-500`) and the `cal_inputs.py:213-221` concept check all compare `family_of`/`recorded_family`.
- `min_judges` uses the map: the rule at `rules.py:190-193` and `min_judges_of` at `keyword_judge.py:120`.
- The imports compare the stored family with `family_of` under the current map: `silver_agent_labels.py:240`, `keyword_agent_labels.py:256` (reused by `concept_review.import_pairs`). Because of that check, the later stored-family grouping in `family_values` (`:157`) and `concept_review.py:261` uses values already validated against the map.
- `silver_judge` stores `family_of(p.model)` (`silver_judge.py:313`). No path decides on the stored column alone.
- Probe: a Sonnet label (stored as `claude` or as its own id) is refused for `claude-haiku-5-5` at every guard, and a Codex label is accepted. The alias `sonnet` also maps to `claude` and is refused.

**Check 2: real labels from `data/t022a-silver`, read only**
- The table holds 179 rows, all judged by (`claude-sonnet-5-5`, stored family `claude-sonnet-5-5`).
- `agent_for_scorer` with the dev map refuses them for `claude-haiku-5-5` ("claude-sonnet-5-5 (family claude)"). It accepts them for `gpt-6.1-sol` and `Qwen3.5-4B`, and with `{}` (179 rows).
- The stored data holds no Codex-judged rows, so I relabelled the same rows synthetically as `gpt-6.1-sol`: they are accepted for Haiku.

**Check 3: unmapped ids and warnings**
- An unmapped id never raises. 8 threads × 50 calls produced one warning per id per process. Two subprocesses produced one warning each. An empty family name is treated as unmapped and gives no second warning.
- `FAMILY_MODES` holds only `fit`, `silver-judge` and `keyword-judge`; `concept_judge_cli` loads in `keyword-judge` mode. `test_score_and_route_stay_silent_with_an_incomplete_map` passed under `-n 2`; the dedupe set lives per process, and the tests call `reset_warned()`.

**Check 4: stale names and `{}` labels**
- A stored `anthropic` is refused with a `SilverError` naming both `'anthropic'` and `'claude'`. A missing (None) family is refused.
- Labels stored under `{}` stay usable.

**Mutants** (scratch copies under `.tmp/fam-rv/m1..m3`; each ran 5 test files, 197 tests):
- M3 (`silver_for_scorer` ignores the map for the teacher): **killed** (2 failed).
- M1 (`cal_inputs` concept check compares the stored family): **survived**.
- M2 (`keyword_labels_of_families` excluded branch selects by the stored family): **survived**.

**Findings (none is P0-P2):**
1. **P3, test gap.**
   - Where: `tests/fit/test_fit_keyword_labels.py`, the concept-label `load` cases.
   - Observed: M1 survives because every concept test maps each model to itself, so the stored and recomputed families never differ. Pre-mortem item 1 claims the legacy `{}` case is covered at each guard, but `cal_inputs` is not.
   - Expected: a concept record whose judge is stored under its own id (for example `{"model": "judge", "family": "judge"}`) with `families = {"judge": "F", "emb": "F"}` raises `FitInputError` ("matches the scorer").
   - Fix: add that case. The code is correct (my probe and a read of the code agree).
2. **P3, test gap.**
   - Where: `tests/ground_truth/test_family_guard.py:155-172`.
   - Observed: M2 survives because the excluded answers store the mapped name. With the mutant, a legacy excluded answer (`gpt-6.1-sol` stored as its own id) is dropped from `keyword_labels_for_scorer`. That loses recall but leaks no label; the real code keeps it (my probe returned row `c3`).
   - Fix: add one excluded answer stored under its own id and assert its row is returned.
3. **P3, robustness.**
   - Where: the import checks at `silver_agent_labels.py:240` and `keyword_agent_labels.py:256`.
   - Observed: they still require stored == mapped, while `recorded_family` also accepts the model id. Judgment files written under `{}` therefore cannot be re-imported after the map is set (refused with both names). That fails closed, and the labels already imported stay usable.
   - Decide whether to accept the model id at import too, or keep this documented as "judge again".

**Targeted class sweep** (clean tree, `test_slot.py`, `-n 2`): the configs sweep, `test_config_key_effect`, schema export and digest pins, and every test file importing a changed module.
- Result: 2116 passed, 1 skipped, 37 errors.
- The 37 errors were all in `test_rvw_silver_judge.py`: the fixture refused my 96-character basetemp (limit 93). Rerun with a shorter basetemp: 41 passed.
- `not_run`: `tests/gpu_pass/test_gpu_smoke.py`, `test_real_models.py` (GPU and models, not authorized).
- No network, provider or GPU call. `.secrets/` was not touched. The scratch folder `.tmp/fam-rv/` was removed.

**Verdict: PASS** (no P0-P2; three P3 items, non-blocking).

## Fix round 1 (tests only; no source changed)

- **M1 (P3, test gap), fixed:** `tests/fit/test_fit_keyword_labels.py::test_concept_join_refuses_stale_identity_and_same_family` gains two cases for the `cal_inputs` concept check. A legacy judge stored under its own id (`{"model": "judge", "family": "judge"}`) with the map `{"judge": "F", "emb": "F"}` raises `FitInputError` ("matches the scorer"); the same legacy label with `{"judge": "F", "emb": "G"}` is accepted (stored column ignored). The test's `load` helper takes an optional config.
- **M2 (P3, test gap), fixed:** `tests/ground_truth/test_family_guard.py::test_an_excluded_answer_stored_under_its_own_model_id_is_selected_by_the_recomputed_family`: an excluded keyword whose Codex answer is stored under its own id (`gpt-6.1-sol`) and a Sonnet answer; `keyword_labels_for_scorer(..., claude-haiku-5-5, ...)` returns the Codex-only row (value `visible`), and `keyword_labels_of_families` selects by `codex` and `claude` through the recomputed family.
- **Third P3:** unchanged, PM decision (the import still requires stored == mapped; "judge again" after a map change).
- **Mutants, scratch copies, reviewer's M1 and M2:** M1 (concept check compares the stored family) killed by the new `cal_inputs` case; M2 (excluded branch selects by the stored family) killed by the new excluded-answer test. Both ran 40 tests (`test_fit_keyword_labels.py`, `test_family_guard.py`) against the mutated `src`; each fails exactly the one new test.
- **Checks:** `test_slot.py` on the two touched files: `40 passed`; `ruff check`: "All checks passed!"; `ruff format --check`: only `docs/dependencies-and-environments.md` (pre-existing, not mine); bare `python -m mypy`: "Success: no issues found in 502 source files"; `eol_check` clean. Scratch removed. Not committed (worker).
