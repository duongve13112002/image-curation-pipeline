# T-AF-17: Silver-judge independence and review-truth currency

## Brief header

- **Goal:** Fix audit findings `F-076`, `F-077`, `F-043`, and `F-039` (plus same-class siblings in `src/curation/review/` and `src/curation/ground_truth/`): ensure silver/keyword judge family independence against the configured model registry (`ground_truth.silver.families`), reject absent/null or stale content identities in review truth, resume identical sealed concept-pair imports (`store.resume_check`, R-031), and verify two-family judge provenance and content-identity agreement for `vlm_label_exclusions` (decision 552).
- **Done check:**
  1. Step 0, class sweep, pre-mortem, and `Configuration impact` recorded in this task file before code edits.
  2. Four red reproductions copied into `tests/` pass, plus refusal/regression tests per changed branch.
  3. 3-8 targeted mutants of changed lines killed on a scratch copy under `.tmp/` and documented.
  4. All tests in the brief test list plus new tests pass via the allowed `pytest` command.
  5. `Configuration audit`, `Research evidence`, `Completion report`, and the 4 `Handoff` sections completed.
- **Scope:** `src/curation/review/`, `src/curation/ground_truth/`, their tests, and `tasks/active/T-AF-17.md`.
- **Out of scope:** Edits to `src/curation/fit/`, `src/curation/profile/` (no new validated key needed), `configs/`, PM-owned files (`tasks/STATUS.md`, `PROJECT_CONTEXT.md`, `IMPLEMENTATION_PLAN.md`, `DECISIONS_INDEX.md`), `.secrets/`, Git writes, GPU/network/paid calls. Out-of-scope observations go under `Noticed, not done`.
- **Output:** Task report in `tasks/active/T-AF-17.md`; final reply under 8 lines (per-finding result, pre-mortem outcome, pins moved, mutants killed/total, test summary lines, `not_run`).
- **Step budget:** ~120 tool calls.
- **Run limit:** 6 hours; CPU only, no network, no paid calls, no `git` writes.
- **Trivial:** `no` (Step 0 pre-approved by brief line 18).

## Task brief

- **Task name:** T-AF-17 (`F-076`, `F-077`, `F-043`, `F-039`; R-007, R-030, R-031, R-034; decisions 235, 552, 671, 672, 675, 685)
- **Responsible role:** Implementer (agy)
- **Task difficulty and assigned model:** L2/high-risk; model inherited
- **Reasoning effort and reason:** High; R-007 judge-family independence and content-identity binding
- **Preloaded skills:** `config-audit`, `handoff-report`
- **Current status:** Step 0 recorded prior to runtime edits; ready to reproduce red tests and implement fixes.
- **What was already done:** Read brief, audit rows (`T-AUDIT1201.md`), 4 red reproductions (`.tmp/repro/test_f_*.py`), `src/curation/review/`, `src/curation/ground_truth/`, `src/curation/profile/`, `src/curation/fit/label_exclusions.py`, `src/curation/fit/cal_inputs.py`, stage docs, and `docs/rules/VLM_VERIFIER_RULES.md`.
- **Expected output:** Verified fixes in `src/curation/review/` and `src/curation/ground_truth/`, passing tests, killed mutants, complete audit tables.
- **Constraints and security cautions:** Read/write inside worktree only; never touch `.secrets/`; keep decision 235 warned fallback (`warn_unmapped` via `family_of`) intact; never infer families from file names or hardcoded prefixes.
- **What must not be repeated:** Do not remove `warn_unmapped` fallback; do not allow S8 (`_Runner` without `families`) to read `ground_truth.silver.families` (forbidden by `profile/reads.py` and `profile/families.py`); do not reintroduce unverified `(name, sha256)` tuples as judge evidence.
- **Ignored evidence paths:** `None` (no local config or live run report relied on; CPU tests use temporary stores and explicit fixtures).

## Step 0 (before any edit)

### 1. Root cause per finding, unknowns, and failure modes

- **F-076 (`src/curation/review/run.py:341`, `:439`, `src/curation/ground_truth/silver_judge.py:375`):**
  - `_Runner._eligible` and `_Runner._may_take` check only `family_barred(p.barred_names(), barred)`, comparing `p.agent` and `p.annotator_aliases` against `exclude_agents`. A silver teacher writes `annotator = f"vlm:{provider}:{model_id}"` (`silver.py:228`). When `p` is another agent/model in the same family under `ground_truth.silver.families` (e.g., `agent="claude_cli"`, `model="claude-opus"` vs `"vlm:anthropic:claude-sonnet"` where both map to `"anthropic"`), `family_barred` returns `False`.
  - Sibling gaps: `plan_silver_judge` (`silver_judge.py:375`) lacks `families` and performs the same incomplete check (`silver_judge_cli.py:49` already loads `families` and fails to pass it); `silver_agent_labels._check_judgments` (`:204`) and `keyword_agent_labels._check_judgments` (`:257`) only check `family_barred([r["agent"]], e["barred"])`, not the judge row's model family.
  - **Failure mode to avoid:** Never infer family from the `"vlm:<provider>:"` prefix or file names; extract the model ID after `vlm:<provider>:` (or direct model ID / family name) and resolve both judge model and excluded model through `families` (`family_of` with decision 235 `warn_unmapped` fallback). Also never touch S8's `_Runner` when `families` is absent so `profile/reads.py` (`families` read-rule `("SJ", "KJ")`) stays untouched.
- **F-077 (`src/curation/ground_truth/review_truth.py:471`, `:209`, `:289`):**
  - `evaluation_rows` checks `(r["source_id"], r["relative_path"]) in current and current[(r["source_id"], r["relative_path"])] == r["content_id"]`. When S0 failed to decode or has `content_id=None` and the row carries `content_id=None`, `None == None` evaluates `True`. `_kind_rows` (`:209`) has the identical `!= content_id` bug (`None != None` is `False`), and `check_rows` (`:289`) does not reject `content_id=None` or `""`.
- **F-043 (`src/curation/ground_truth/concept_review.py:290`):**
  - `import_pairs` computes `digest` and builds `record`, then enters `store.shard_writer(...)` directly without calling `store.resume_check(CONCEPT_STAGE, shard, stage_hash, digest)`, allocating a new shard attempt on every identical re-import.
- **F-039 (`src/curation/ground_truth/vlm_label_exclusions.py:187`, `vlm_label_exclusions_cli.py:48`):**
  - `build_rows` accepts arbitrary `(filename, sha256)` 2-tuples and only checks `len(set(digests)) >= 2`. `vlm_label_exclusions_cli.py` hashes arbitrary file bytes without checking file format, judge family, `.seal.json` integrity, or that two distinct judge families actually observed the excluded `(source_id, content_id, keyword)` pair as visible.

### 2. Questions (with design options & recommendations)

1. **Q1 (F-039 API & CLI contract):** Existing `tests/ground_truth/test_vlm_label_exclusions.py` passes dummy `(name, hex)` pairs `EVIDENCE = (("judge-a.csv", "a" * 64), ("judge-b.txt", "b" * 64))` to `build_rows`/`import_exclusions`, while `.tmp/repro/test_f_039.py` passes `[("a.txt", sha), ("b.txt", sha)]` directly to `build_rows` expecting `ExclusionError`. How should `build_rows` and `vlm_label_exclusions_cli` validate evidence without breaking `vlm_label_exclusions.v1` / `fit/label_exclusions.py`?
   - **Option A (Recommended):** Introduce a verified `JudgeEvidence(file, sha256, family, judged_present)` dataclass in `vlm_label_exclusions.py` plus `load_judge_evidence(path, families=...)` which reads real judgment Parquet files (`keyword-verdicts-*.parquet` columns `source_id, content_id, keyword, value, agent, model, family, schema_id`, verifying any sibling `.seal.json` via `judgment_seal` rules and verifying `family == family_of(model, families)` when `families` is given). `build_rows` and `import_exclusions` reject bare 2-tuples or dicts without verified `JudgeEvidence`, require `>= 2` distinct SHA-256 digests AND `>= 2` distinct judge `family` values, and require every excluded `(source_id, content_id, keyword)` row (folded with `compare`) to appear in `judged_present` for `>= 2` distinct judge families. Update `tests/ground_truth/test_vlm_label_exclusions.py` to use `JudgeEvidence` + real verdict Parquet fixtures for CLI tests. Keep `SCHEMA` (`vlm_label_exclusions.v1`) intact so `fit/label_exclusions.py` and `test_kwrefit_exclusions.py` stay compatible.
   - **Option B:** Keep accepting 2-tuples in `build_rows` and only validate in CLI. *Rejected:* `.tmp/repro/test_f_039.py` calls `build_rows(..., [(p.name, sha256) ...])` directly and requires `ExclusionError`.
2. **Q2 (F-076 S8 `_Runner` vs `_SilverRunner`/`_KeywordRunner`):** Should `_Runner` read `ground_truth.silver.families` during S8 `review-run`?
   - **Recommendation:** No. Per `src/curation/profile/reads.py` (`ground_truth.silver.families.**` -> `("SJ", "KJ")`) and `src/curation/profile/families.py:6-7`, S8 does not compare families. Put model-family barring in `_Runner._is_barred` gated strictly on `getattr(self, "families", None) is not None` (populated by `_SilverRunner`, `_KeywordRunner`, `PairRunner`) plus shared `excluded_model_families` helper used by `plan_silver_judge`, `silver_agent_labels`, and `keyword_agent_labels`.
3. **Q3 (F-043 resume return value):** Should resumed `import_pairs` return the exact stored `concept_run.json` dict (or add `"resumed": True`)?
   - **Recommendation:** Read and return the committed `concept_run.json` from `verdict.state` (`store.read_listed(verdict.state, listed_key(verdict.state, "concept_run.json"))`) so `record` schema stays unchanged for callers (`test_f_043.py` checks `shard.attempt_id` unchanged).
4. **Q4 (F-077 stale truth on `None == None`):** Should `_kind_rows` and `check_rows` also reject missing/null `content_id` in addition to `evaluation_rows`?
   - **Recommendation:** Yes: reject `not isinstance(cid, str) or not cid` in `evaluation_rows`, `_kind_rows` (counted in `skips.stale_content`), and `check_rows` (`ReviewTruthError`), plus ensure `receipts.vouched` cannot match a null/empty `content_id`.

### 3. Class sweep across `src/curation/review/` and `src/curation/ground_truth/`

| Class | Site | Status / Defect | Disposition |
|---|---|---|---|
| (1) Judge model family vs barred/teacher family | `src/curation/review/run.py:341,439` (`_Runner._eligible`, `_may_take`) | Only checks `p.barred_names()`, ignores `p.model` family vs `vlm:<prov>:<model>` | **Fix** (use `self.families` when present via shared helper) |
| (1) Judge model family vs barred/teacher family | `src/curation/ground_truth/silver_judge.py:375`, `silver_judge_cli.py:49` (`plan_silver_judge`) | Lacks `families` arg; CLI loads `families` and drops it | **Fix** (`families` param passed from CLI; shared helper) |
| (1) Judge model family vs barred/teacher family | `src/curation/ground_truth/silver_agent_labels.py:204,240` | `_check_judgments` only checks `r["agent"]`, never model family vs `e["barred"]` | **Fix** (refuse with `SilverError` naming the family) |
| (1) Judge model family vs barred/teacher family | `src/curation/ground_truth/keyword_judge.py:236` (`_KeywordRunner`), `concept_review.py:124` (`PairRunner`) | Subclass `_Runner` with `self.families`; inherit `_Runner._is_barred` fix | **Covered** by `run.py` fix |
| (1) Judge model family vs barred/teacher family | `src/curation/ground_truth/keyword_agent_labels.py:257` | `_check_judgments` only checks `r["agent"]`, never model family vs `e["barred"]` | **Fix** (refuse with `SilverError` naming the family) |
| (1) Judge model family vs barred/teacher family | `src/curation/review/export.py`, `review/import_.py`, `review/audit.py` | S8 bars prior review `agent` names (`family_barred`); profile forbids reading `ground_truth.silver.families` in S8 | **Noted for PM** (if S8 later adds model-family registry access) |
| (2) Truth row without bound content ID / generation | `src/curation/ground_truth/review_truth.py:471` (`evaluation_rows`) | `None == None` passes when row and `current` both have `None` | **Fix** (require non-empty `str` `content_id`) |
| (2) Truth row without bound content ID / generation | `src/curation/ground_truth/review_truth.py:209,289` (`_kind_rows`, `check_rows`) | Same `None != None` and unvalidated `content_id` on read/check | **Fix** (skip as `stale_content` in `_kind_rows`; refuse in `check_rows`) |
| (2) Truth row without bound content ID / generation | `src/curation/review/receipts.py` (`slot_key`, `vouched`) | Matches user row `content_id` to receipt `content_id`; null matches null if passed | **Fix** (`vouched` returns `False` when `content_id` is empty/`None`) |
| (2) Truth row without bound content ID / generation | `src/curation/review/export.py`, `review/import_.py` | `bound_key` carries nullable `content_id` for undecodable S8 review items | **OK** (S8 reviews non-decoded items intentionally; `review_truth` filters them out) |
| (3) Concept review reuse on unchanged/changed inputs | `src/curation/ground_truth/concept_review.py:290` (`import_pairs`) | Missing `store.resume_check` before `shard_writer` | **Fix** (`resume_check` reusing committed shard attempt; `digest` binds batches/verdicts/seals/`families`/`minimum`) |
| (3) Concept review reuse on unchanged/changed inputs | `src/curation/ground_truth/concept_review.py:307` (`export_pairs`) | Checks held batch count, schema, membership, chunks, and sheet digest | **Verified OK** |
| (3) Concept review reuse on unchanged/changed inputs | `silver_agent_labels.py:359`, `keyword_agent_labels.py:403`, `vlm_label_exclusions.py:283`, `user_verdicts.py:381`, `review_truth.py:425` | Already call `store.resume_check` with full stage + input digests | **Verified OK** |
| (4) Exclusions weaker than content ID / unverified evidence | `src/curation/ground_truth/vlm_label_exclusions.py:187`, `vlm_label_exclusions_cli.py:48` | Accepts arbitrary `(name, sha256)` 2-tuples without judge structure, family distinctness, or row coverage | **Fix** (`JudgeEvidence` + Parquet/seal loader + 2 distinct families + `(source_id, content_id, kw)` match) |
| (4) Exclusions weaker than content ID / unverified evidence | `src/curation/ground_truth/vlm_label_exclusions.py:88` (`match_key`), `user_verdicts.py` | Already key exclusions/verdicts by `content_id` | **Verified OK** |

*Out of scope noticed for PM:* `src/curation/fit/cal_inputs.py` (reads `review_truth` and `vlm_label_exclusions`) and `src/curation/fit/label_exclusions.py` lie outside `src/curation/review/` and `src/curation/ground_truth/`; `evaluation_rows` and `vlm_label_exclusions` fixes protect their inputs cleanly without touching `src/curation/fit/`. Also if S8 ever needs cross-CLI model family barring across different provider names for the same model family in `review-run`, `READ_RULES` for `ground_truth.silver.families` would need extending to `RV`.

### 4. Pre-mortem

- **How could a same-family judge still slip through?**
  1. Via `vlm:<provider>:<model_id>` where `model_id` contains `:` (e.g., `vlm:local:qwen:7b`), if split naively with `.split(":")` instead of `.split(":", 2)`. *Proof test:* include a teacher annotator with `:` in `model_id` mapped in `families` and assert `_SilverRunner._eligible` refuses it.
  2. Via `plan_silver_judge` when `--plan-only` runs or `plan_silver_judge(..., families=...)` is called directly. *Proof test:* `plan_silver_judge` with a same-family provider (`claude-opus` vs `vlm:anthropic:claude-sonnet`) shows `eligible []` and names none in `still to judge`.
  3. Via a pre-written `silver-verdicts-*.parquet` or `keyword-verdicts-*.parquet` dropped into storage whose `agent` string differs from `exclude_agents` but whose `model` shares the barred teacher's family. *Proof test:* `import_silver_judgments` and `keyword_agent_labels.import_keyword_judgments` raise `SilverError` naming the barred family.
  4. Via an unmapped model ID where decision 235's `warn_unmapped` fallback applies: distinct unmapped model IDs must still warn and remain distinct, while identical unmapped model IDs must still be barred. *Proof test:* unmapped distinct judge vs teacher passes with warning; identical unmapped model ID is barred.
- **How could a stale or missing-identity truth row still leak?**
  1. `r["content_id"] = None` matched against `current[occ] = None` in `evaluation_rows`, or empty string `""`, or row missing from `current`. *Proof test:* copied F-077 test (`None == None` -> `[]`) + `""` test + stale replacement test.
  2. In `_kind_rows` (`build_rows`) when a broken/undecoded occurrence (`current[occ] = None`) pairs with verdicts having `content_id = None`, or in `check_rows` on a tampered Parquet table with `content_id=None`. *Proof test:* `build_rows` counts `skips.stale_content == 1` and emits `[]`; `check_rows` raises `ReviewTruthError` when `content_id` is `None` or `""`.
  3. Tampered `receipts.vouched` with `content_id=None`. *Proof test:* `vouched({"content_id": None, ...}, slots, "review")` is `False`.

### 5. Plan

1. Write this Step 0 into `tasks/active/T-AF-17.md` (done).
2. Copy the 4 red reproductions from `.tmp/repro/` into `tests/review/` and `tests/ground_truth/` (fixing only `test_f_043`'s `parents[3]` -> `parents[2]` fixture path) and run pytest to confirm all 4 fail red.
3. Implement F-076 (`review/run.py`, `silver_judge.py`, `silver_judge_cli.py`, `silver_agent_labels.py`, `keyword_agent_labels.py`), F-077 (`review_truth.py`, `review/receipts.py`), F-043 (`concept_review.py`), and F-039 (`vlm_label_exclusions.py`, `vlm_label_exclusions_cli.py`), plus targeted unit/refusal tests and `test_vlm_label_exclusions.py` fixture update.
4. Run all 14 brief tests + new tests via allowed `pytest` command and capture exact summary lines.
5. Run 4-8 targeted mutants on scratch copies under `.tmp/` via allowed `pytest` harness, verify kills, then remove scratch files and confirm final clean green test run.
6. Complete `Configuration audit`, `Completion report`, and `Handoff`.

### Research required before code

- Four audit rows and repros (`T-AUDIT1201.md`, `.tmp/repro/test_f_*.py`) — checked.
- `review/` and `ground_truth/` callers & helpers (`review/run.py`, `silver_judge.py`, `silver_agent_labels.py`, `keyword_judge.py`, `keyword_agent_labels.py`, `concept_review.py`, `review_truth.py`, `vlm_label_exclusions.py`) — checked.
- Model family registry (`src/curation/profile/families.py`, `src/curation/profile/reads.py`, `src/curation/agent_family.py`) — checked.
- Rules & stage docs (`docs/rules/VLM_VERIFIER_RULES.md`, `docs/stages/G-ground-truth.md`, `docs/stages/S8-policy.md`, `contracts/README.md`) — checked.

### Configuration impact

- **Security review follow-up:** No new configuration; apply existing `ground_truth.silver.families` to keyword plan and treat missing sealed `sheet_index` as a protocol refusal. Both reviewer P3s are user-directed must-fix for this task. Plan: reproduce both, fix, mutate and run checks.
- **No new validated configuration keys are added.** All four fixes enforce behavior on existing validated configuration keys:
  - `ground_truth.silver.families` (validated mapping `model_id -> family`, `READ_RULES` owners `SJ`, `KJ`; fallback `warn_unmapped` per decision 235)
  - `review.agents.providers.<name>.model`, `.agent`, `.annotator_aliases` (`AgentSettings`)
  - `review.truth.min_agent_judges` (`ReviewTruthSettings`)
  - `review.keyword_judge.min_judges` (`import_pairs` minimum `>= 2`)
  - `fit.vlm_label_exclusions.file`, `input.folder_mode.keyword_compare`, `input.folder_mode.keyword_separator`

## Steps

- **Security review fixes:** Both regressions reproduced red (`2 failed in 4.24s`); added missing `sheet_index` refusal and propagated configured families into keyword planning. Both scratch mutants were killed. First combined run used an overlong Windows basetemp and failed 11 paths; rerun uses a shorter path.
- **QA clean-up plan:** (1) clear lint/types and isolate CLI guard (in progress); (2) rerun guard mutant; (3) run importer suite excluding the two PM-verified Windows cases; (4) complete literal/configuration audit and handoff. Static failures block the requested done check.
- **QA clean-up progress:** Ruff check/format and mypy Windows/Linux now pass on all 17 changed Python files; added the accepting-loader guard test and nine audit rows. Mutant and combined suite are waiting for shared test slots.
- **QA slot wait:** Both slots are held by live processes in other worktrees; neither queued command has started. No locks or processes belonging to others were altered.
- **QA rerun:** Requeued the isolated CLI mutant and the combined importer/audit suite through the shared limiter; both currently wait for slots. Next: record their actual summaries and audit results.
- **QA feedback plan:** (1) reproduce both F-039 gaps (in progress); (2) require sealed evidence and configured families; (3) run mutant, static and importer checks; (4) finish audit and handoff. Both gaps are must-fix under R-007.
- **QA feedback progress:** Both reproductions failed before the change (`2 failed in 4.33s`) and passed immediately after (`2 passed in 3.49s`); sealed-fixture focused suite passed (`42 passed in 11.97s`) before the final explicit registry-entry guard. Next: finish importer run, mutation probes and audit.
- **Step 0:** Authored Step 0 root causes, class sweep, pre-mortem, plan, and Configuration impact in `tasks/active/T-AF-17.md`; **Next:** copy the 4 red reproductions into `tests/` and confirm they fail red.
- **Completion review:** Reviewed runtime diff and four targeted regressions; F-039 has a must-fix provenance bypass. Worktree `.venv` is missing; next restore the permitted environment, fix and verify F-039.

## Completion report

- **Work completed:** Reviewed the four findings and builder tests; removed `tests/_tmp_af17_mutant_probe.py`. No runtime edits or Git writes by this agent.
- **Result and evidence:** Source review only: F-076 guarded by `tests/review/test_f076_silver_judge_model_family.py`; F-077 by `tests/ground_truth/test_f077_review_truth_absent_content_id.py`; F-043 by `tests/ground_truth/test_f043_concept_pair_reimport_resume.py`. These are provisional closures pending independent test execution. F-039 remains open: `JudgeEvidence` is publicly constructible with arbitrary digest, family and rows, accepted by `build_rows` and `import_exclusions`; the CLI also makes registry verification optional when the mapping is missing. The existing tests construct such evidence themselves. The seal check does not compare the sheet and questions against committed batch artifacts. These are must-fix R-007 provenance gaps. Existing seal hashes do not authenticate a deliberately rewritten artifact (`judgment_seal.py` documents this limitation).
- **Important changes and reasons:** `git diff --check -- src/curation/ground_truth src/curation/review tests/ground_truth/test_vlm_label_exclusions.py tests/fit/test_kwrefit_exclusions.py` returned exit 0. Builder's 7/7 mutant and 449 passed and PM's 91 passed are prior reported evidence, not independently rerun or validated here; the F-039 bypass is outside those tests.
- **Problems, risks and remaining work:** `ruff check`, `ruff format --check`, mypy for Windows/Linux and the requested slot test are **not_run**: `.venv/Scripts/python.exe` is absent in this worktree, and using the parent workspace environment would violate the brief's project-venv constraint. No test summary exists for this turn. The shell write guard rejected deletion of `.tmp/t-af-17/mutants`; it remains. No retry was attempted. PM-owned configuration sweep and digest pins remain with PM; no pins moved here. GPU, paid calls, network, downloads and `apply --execute` not_run by scope.

### Candidate test files importing changed modules

Static text scan (including relative or dynamic imports may require further inspection): `tests/cli/test_curate_modes.py`, `tests/fit/test_fit_agent_labels.py`, `tests/fit/test_fit_keyword_labels.py`, `tests/fit/test_fit_soft_run.py`, `tests/fit/test_kwrefit_exclusions.py`, `tests/ground_truth/test_af19_keyword_filter.py`, `tests/ground_truth/test_cli_profile_path.py`, `tests/ground_truth/test_f039_exclusions_arbitrary_evidence.py`, `tests/ground_truth/test_f043_concept_pair_reimport_resume.py`, `tests/ground_truth/test_f077_review_truth_absent_content_id.py`, `tests/ground_truth/test_family_guard.py`, `tests/ground_truth/test_noise_pair_contract.py`, `tests/ground_truth/test_read_only_plans.py`, `tests/ground_truth/test_review_truth.py`, `tests/ground_truth/test_vlm_label_exclusions.py`, `tests/profile/test_review_truth_profile.py`, `tests/review/test_af13_reused_group_leader.py`, `tests/review/test_f076_silver_judge_model_family.py`, `tests/review/test_noise_cli_settings.py`, `tests/review/test_noise_pair_review.py`, `tests/review/test_rvw_audit.py`, `tests/review/test_rvw_import.py`, `tests/review/test_rvw_keyword_judge.py`, `tests/review/test_rvw_p3batch9.py`, `tests/review/test_rvw_run.py`, `tests/review/test_rvw_silver_judge.py`, `tests/vlm/test_hang_dispatch.py`. Helper `tests/cli/cli_doubles.py` also imports a changed module; inspect its callers.

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Teacher annotator format (`F-076`) | `src/curation/ground_truth/silver.py:228` (HEAD worktree) | Read raw | `Teacher.annotator` emits `f"vlm:{provider}:{model_id}"` | source-verified |
| Family fallback & read isolation (`F-076`) | `src/curation/profile/families.py:1-94`, `src/curation/profile/reads.py:397`, `src/curation/ground_truth/silver.py:794` | Read raw | `ground_truth.silver.families` belongs to `SJ`, `KJ` (plus `G`, `FIT`), never S8; `family_of` calls `warn_unmapped` for unmapped model IDs (decision 235) | source-verified |
| Review truth currency (`F-077`) | `src/curation/ground_truth/review_truth.py:187-245,270-293,456-472` | Read raw | `evaluation_rows` (`==`) and `_kind_rows` (`!=`) accept `None == None`; `check_rows` lacks non-empty `content_id` check | source-verified |
| Concept pair resume & seal (`F-043`) | `src/curation/ground_truth/concept_review.py:161-304`, `src/curation/ground_truth/keyword_agent_labels.py:399-424` | Read raw | `import_pairs` calls `store.shard_writer` without calling `store.resume_check` first | source-verified |
| Exclusion evidence validation (`F-039`) | `src/curation/ground_truth/vlm_label_exclusions.py:177-250`, `vlm_label_exclusions_cli.py:23-67`, `judgment_seal.py:76-124` | Read raw | `build_rows` only checks distinct hashes of `(file, sha256)` 2-tuples; `judgment_seal.v1` and `keyword_judge.JUDGMENT_SCHEMA` provide structured verifiable artifacts | source-verified |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Judge families and exclusions | `ground_truth.silver.families` | `keyword_families`, explicit evidence-model mapping, `family_of` fallback in other stages | `configs/curation.example.yaml` | Override `test_teacher_family_is_ineligible`, `test_load_judge_evidence_verifies_parquet_seal_and_refuses_tampering`; refusal `test_cli_registry_guard_precedes_accepting_loader` and the latter seal test | configurable |
| Provider model, agent and aliases | `review.agents.providers.<name>.model`, `.agent`, `.annotator_aliases` | `AgentSettings` validates nonempty model/agent and alias sequence | `configs/curation.example.yaml` | `tests/review/test_rvw_agent_settings.py::test_a_non_default_value_is_taken` and `test_a_bad_value_is_refused_naming_the_key` | configurable |
| Minimum truth judges | `review.truth.min_agent_judges` | `ReviewTruthSettings` integer >= 1 | `configs/curation.example.yaml` | `tests/profile/test_review_truth_profile.py::test_a_non_default_min_agent_judges_is_accepted_and_moves_the_stage_hash` and `test_a_wrong_min_agent_judges_is_refused` | configurable |
| Minimum pair judges | `review.keyword_judge.min_judges` | `min_judges_of` bounds against available providers; concept pair import enforces two | `configs/curation.example.yaml` | `tests/profile/test_t022d_profile.py::test_a_non_default_prompt_id_and_min_judges_load_and_reach_the_settings` and `test_a_bad_min_judges_is_refused_by_the_profile` | configurable; safety-bound minimum |
| Exclusion table selection | `fit.vlm_label_exclusions.file` | `CalSettings` checks table name or explicit null | `configs/curation.example.yaml` | `tests/fit/test_kwrefit_exclusions.py::test_the_block_is_required_for_the_vlm_fit_and_null_means_none` exercises named override, missing and malformed refusal | configurable |
| Keyword comparison | `input.folder_mode.keyword_compare.unicode_normalization`, `.case_fold` | `Compare` and profile schema | `configs/curation.example.yaml` | `tests/fit/test_kwrefit_exclusions.py::test_the_block_is_required_for_the_vlm_fit_and_null_means_none` overrides to NFKC/false; `tests/profile/test_validation.py::test_every_required_key_is_refused_when_missing` refuses missing required fields | configurable |
| Keyword separator | `input.folder_mode.keyword_separator` | profile schema requires nonempty string | `configs/curation.example.yaml` | `tests/profile/test_validation.py::test_a_non_default_value_is_accepted_and_reaches_the_config` and `test_an_invalid_value_is_refused_naming_the_key` | configurable |
| Evidence schema, keys, seal, values, two families | No profile key: `judgment_seal.v1`, keyword verdict schema, decision 552 | schema and seal checks, recomputed SHA-256, distinct families and visible agreement | not applicable | `test_load_judge_evidence_verifies_parquet_seal_and_refuses_tampering`, `test_invented_evidence_is_refused`, `test_two_distinct_judge_files_are_required_at_import_and_at_load` | protocol-bound; artifact-bound digests; safety-bound agreement |
| Truth content identity and pair resume | No profile key: nonempty current content, storage stage and artifact identity | truth filters, `vouched`, `resume_check` | not applicable | F-077 and F-043 regression files | safety-bound identity; protocol-bound stage/version; artifact-bound record name |

Literal scan: `git diff -U0` for all ten runtime modules classifies schema/JSON keys, `vlm:` and colon split (protocol-bound), stage/version strings and `concept_run.json` (artifact-bound), null/empty identity refusal and two-family floor (safety-bound), and the profile values above (configurable). New error messages and booleans describe those same checks; test doubles and fixture constants are test-only. Unmapped-model fallback in silver/keyword is decision 235; exclusion evidence requires an explicit map entry as requested. The combined run included every test named in these nine rows and returned `1413 passed, 1 skipped in 471.89s (0:07:51)`; pytest did not report the skip's identity or reason in its summary.

Security-review delta: the existing `ground_truth.silver.families` row now also covers keyword plan eligibility, tested by `test_plan_and_run_bar_the_same_teacher_family`; missing `sheet_index` is a protocol-bound field refusal tested by `test_sealed_answer_without_sheet_index_is_refused`. No new user configuration or deployment literal.

## Handoff

- **Current status:** REVIEWING; both security review fixes and their checks completed.
- **What was already done:** Malformed seals refuse missing `sheet_index`; keyword plans use the same configured family barring as the runner; both targeted mutants killed, importer suite green.
- **What the next agent must do:** PM runs `tests/profile/test_config_key_effect.py`, configs sweep, digest pins and AST structure suites, reviews the earlier uncharacterized skip and handles retained scratch.
- **What must not be repeated:** Do not treat an unkeyed seal as authentication, rerun the two process tests in this sandbox, delete other workers' scratch, or treat historical results as checks of current bytes.

## QA clean-up result

- **Security review follow-up:** Before fixes `2 failed in 4.24s` (uncaught `KeyError`, unsupported plan `families` argument); after fixes the nine importer and regression files returned `190 passed in 46.82s` through `test_slot.py`. Two scratch-copy mutants killed: omitting the `sheet_index` guard reproduced `KeyError` (`1 failed in 5.89s`), and removing the plan family filter admitted both providers (`1 failed in 4.25s`). An earlier combined run returned `11 failed, 179 passed in 42.09s` because the chosen basetemp exceeded Windows path limits; shortening basetemp resolved it. Exact static output across the three runtime and two test files: Ruff `All checks passed!`; Ruff format `5 files already formatted`; mypy Windows and Linux each `Success: no issues found in 5 source files`. The tests use labelled CLI doubles, not live agents. Scratch mutation files were deleted; test basetemp directories remain for PM cleanup under the established filesystem restriction. No GPU, paid calls, network, downloads, apply execute, commit or push.
- **Queued checks completed:** CLI-guard mutant killed: `test_cli_registry_guard_precedes_accepting_loader` failed on the mutant because the accepting loader was reached (`1 failed in 4.98s`); this is the expected mutation failure, not a failure on production bytes. The combined non-mutant importer/audit suite returned `1413 passed, 1 skipped in 471.89s (0:07:51)`. The two named Windows process-recovery cases were excluded per PM instruction; the PM reported 91 passed outside the sandbox on earlier bytes. The skip was not identified in the pytest summary.
- **Static checks:** project interpreter against all 17 changed Python files: Ruff check exact output `All checks passed!`; Ruff format check `17 files already formatted`; mypy `--platform win32` and `--platform linux` each `Success: no issues found in 17 source files`.
- **Changes:** sorted imports, typed test doubles and the resumed-record return, and added `test_cli_registry_guard_precedes_accepting_loader`. The accepting loader and configuration reader are labelled doubles and provide no live-provider evidence.
- **Previous queue attempt:** Both slots were occupied; those earlier queued sessions were cancelled and did not run. The later results above supersede that attempt. The prior `639 passed, 2 failed` is historical evidence only.
- **Audit:** nine rows populated with tests and classifications. The completed run covered the initial importer list above plus `tests/ground_truth/test_f039_provenance_repro.py`, `tests/fit/test_fit_profile.py`, `tests/profile/test_t022d_profile.py`, `tests/profile/test_validation.py`, and `tests/review/test_rvw_agent_settings.py`.
- **Scratch:** PM owns all previously listed scratch folders; no deletion attempted this turn. No GPU, paid calls, network, downloads, `apply --execute`, commit or push.

## QA feedback result

- **Reproduction:** `tests/ground_truth/test_f039_provenance_repro.py` before fix: `2 failed in 4.33s`; after fix: `2 passed in 3.49s`. Sealed-fixture targeted run before the final registry-entry restriction: `42 passed in 11.97s`.
- **Change:** `vlm_label_exclusions.py` reloads the source Parquet and sidecar, recomputes the artifact SHA-256, validates seal and answer, requires an explicit registry entry for the model, and compares the result to the evidence object at use. `vlm_label_exclusions_cli.py` refuses absent/invalid `ground_truth.silver.families`; fixture tests now create sealed judgment files. The registry restriction is specific to exclusion evidence; the other judge paths' decision-235 fallback is unchanged. A caller can still supply a fabricated registry to the low-level loader, and unkeyed seals do not authenticate against deliberate rewriting; the CLI obtains its registry from the loaded profile. Binding the seal's sheet/questions against committed batch artifacts remains unimplemented.
- **Mutations:** 2 killed of 3 on scratch copies: disabling evidence revalidation killed by `test_invented_evidence_is_refused`; disabling model-family lookup killed by `test_load_judge_evidence_verifies_parquet_seal_and_refuses_tampering`; removing the CLI guard survived because the loader independently rejects a missing registry. Every mutant used the shared slot runner.
- **Importer tests:** one slot run of the candidate test-file list above plus `tests/ground_truth/test_f039_provenance_repro.py`: `2 failed, 639 passed in 172.27s (0:02:52)`. Both failures are `tests/review/test_rvw_run.py` Windows process-recovery tests: `test_an_interrupted_call_keeps_counting_and_its_recorded_child_is_stopped_by_pid` and `test_a_teardown_that_fails_stops_the_provider_keeps_the_attempt_open_and_a_resume_recovers_it`, reporting `STILL_RUNNING`; recorded child PIDs were absent after completion. The PM previously reported the same tests passed outside the sandbox on earlier bytes. Candidate list was a text scan and is not a proof of complete dynamic-import coverage.
- **Ruff:** on the six F-039 files, exact output `All checks passed!` and `6 files already formatted`. On all 17 changed source/test files, check: `Found 5 errors.` (import order in `src/curation/review/run.py`, import placement/order in `tests/ground_truth/test_f043_concept_pair_reimport_resume.py`); format: `3 files would be reformatted, 14 files already formatted` (F-043, F-077 and F-076 test files). Those paths are outside the QA feedback edit scope.
- **Mypy:** Windows and Linux on all 17 changed files each reported `Found 42 errors in 8 files (checked 17 source files)`, including existing `src/curation/ground_truth/concept_review.py` return typing and untyped or incompatible pre-existing test doubles. The two F-039 source files plus `test_f039_provenance_repro.py` and `test_vlm_label_exclusions.py` each passed on both platforms: `Success: no issues found in 4 source files`.
- **Literal scan:** reviewed added lines of the two F-039 runtime modules (`git diff -U0`): judgment columns, field names, seal suffix and schema/value identifiers are protocol-bound; file-name/digest metadata and evidence paths are artifact-bound; nonempty evidence, registry checks and two-family agreement are safety-bound; family mapping is configurable; error strings are diagnostics. No new deployment default was introduced. This scan does not cover the other eight changed runtime modules.
- **Configuration audit delta:** `ground_truth.silver.families` is required for exclusions (example: `configs/curation.example.yaml`); override and refusal evidence: `test_load_judge_evidence_verifies_parquet_seal_and_refuses_tampering` exercises explicit mapping, wrong and missing model mappings, and missing registry; `test_cli_refuses_missing_family_registry` tests CLI refusal. The importer slot run included both tests. Other audit rows above still lack named verified override/refusal tests; the full audit is incomplete and acceptance must not be claimed.
- **Cleanup:** The PM explicitly owns `.tmp/t-af-17/` mutant copies. This turn's `.tmp/af17qa/`, `.tmp/b17mut1/`, `.tmp/b17mut2/`, `.tmp/b17mut3/` remain because the filesystem policy rejected removal; `.tmp/b17/` contains links and was left untouched. No network, GPU, paid calls, downloads, apply execute, commit or push.

## Worker completion

- [x] Changes: Refuse seal judgments missing `sheet_index`; keyword plan receives and applies configured judge families.
- [x] Checks: Both regressions red before fix, 190 importer tests passed after; 2/2 mutants killed; Ruff and both mypy platforms clean.
- [x] Cleanup: Scratch mutant files deleted; PM handles retained test basetemps and previously listed scratch.
- [x] Remaining: PM runs reserved sweeps and reviews the earlier uncharacterized skip; unkeyed seals are not authenticity guarantees.
