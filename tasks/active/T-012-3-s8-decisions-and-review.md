# T-012 piece 3: S8 decisions and the review hand-off

## Brief header

- **Goal:** the S8 `decisions` stage (every outcome, tags, `no_match`, reason codes) as a pure function of the stored tables and the profile, plus the review batch export and verdict import of the agent review hand-off, resumable per shard.
- **Done check:** the new tests under `tests/decision/test_s8_*.py` and `tests/review/test_rvw_*.py`, plus `tests/profile`, pass once after the last edit through `test_slot.py`; the schema export `--check` is clean; ruff, `ruff format --check` and mypy are clean on the changed paths.
- **Scope:** new `src/curation/decision/` and `src/curation/review/`; their profile keys in `src/curation/profile/`; both example profiles; the S8 and review sections of `contracts/README.md`, `docs/stages/S8-policy.md` and `docs/execution.md` (agent review hand-off); notes N160 to N162; this task file.
- **Out of scope:** S9 (`remove`, the manifest; T-013), the agent review stage that dispatches CLI jobs (T-013c), S5 to S7 and the concept tree code (pieces 1, 2, T-010), the VLM client files, `.github/workflows/ci.yml` and `tools/ci/` (the PM adds the CI step at the merge).
- **Output:** Step 0 reply under 30 lines; final reply under 20 lines with the four handoff labels; details here.
- **Step budget:** about 150 tool calls for the build; stop and report past it.
- **Run limit:** Step 0 45 minutes, build 150 minutes; no GPU, no network beyond loopback, no paid call.
- **Trivial:** no.

## Task brief

- **Task name:** piece 3 of [T-012](T-012-flags-router-decisions.md): S8 decisions ([docs/stages/S8-policy.md](../../docs/stages/S8-policy.md)) and the review export and verdict import ([docs/execution.md](../../docs/execution.md#agent-review-hand-off-decision-72)). R-IDs: R-001, R-002, R-003, R-005, R-020, R-031, R-034.
- **Responsible role:** dev (Claude Code worker through `cli_worker.py`).
- **Task difficulty and assigned model:** large feature; Claude Sonnet 5.5 (`dev-large`).
- **Reasoning effort and reason:** `high`: a pure-function policy over many tables, recall-first rules (two signals before `reject`), idempotent verdict import.
- **Preloaded skills:** `config-audit`, `handoff-report`.
- **Current status:** brief written; Step 0 pending.
- **What was already done:** pieces 1 (S5 flags, `dedup_rep`) and 2 (S6 router, S7 stage) merged; T-010 concept tree merged (`concept_relations`, verdicts); T-TAGS merged (`tags` is `list<string>`, `[]` = untagged, decision 152); approach note of the scout under `.tmp/T-012/approach.md` (local, section "Piece 3" and hazards 1 to 12).
- **Expected output:** see the brief header.
- **Constraints and security cautions:** as the parent; never `reject` on one signal (R-001); S8 never writes `remove` (S9 does); tags constrained by directly labelled concept pairs only (decision 136); no keyword lists, regular expressions or per-language rules for content (S36); never touch `.secrets/`.
- **What must not be repeated:** a typed threshold; changing pieces 1 and 2, T-010 or VLM client files; test modules named like another tree's.
- **Ignored evidence paths:** None: no local evidence decides this task.

### Research required before code

To be listed in Step 0 (at least: `ShardWriter` and `resume_check` for a stage that reads many upstream stages; how the T-010 verdict merge `user` over `agent` over `model` is exposed; the S5, S6, S7 table columns S8 reads, from the merged code).

### Configuration impact

To be completed in Step 0.

## Completion report

- **Work completed:**
- **Result and evidence:**
- **Important changes and reasons:**
- **Problems, risks and remaining work:**

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
|  |  |  |  |  |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
|  |  |  |  |  | Configurable / protocol-bound / artifact-bound / safety-bound / test-only / defect |

## Handoff

- **Current status:**
- **What was already done:**
- **What the next agent must do:**
- **What must not be repeated:**
