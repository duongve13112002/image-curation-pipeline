# T-012 piece 1: S5 soft flags and the representative stage

## Task brief

- **Task name:** piece 1 of [T-012](T-012-flags-router-decisions.md): S5 soft flags ([docs/stages/S5-soft-flags.md](../../docs/stages/S5-soft-flags.md)), the `possible_dup` flag over S4's `possible` pairs, and the `dedup_rep` stage that writes `is_rep` and `rep_occurrence_id` after S5 ([S4](../../docs/stages/S4-dedup.md)). R-IDs: R-001, R-002, R-003, R-004, R-005, R-031, R-032.
- **Responsible role:** dev (Claude Code worker through `cli_worker.py`).
- **Task difficulty and assigned model:** medium feature; Claude Sonnet 5.5 (`dev-large`).
- **Reasoning effort and reason:** `high`: policy over many S1/S2/S4 columns, `not_run` while cut points are sentinels, a representative that must stay stable on resume.
- **Preloaded skills:** `config-audit`, `handoff-report`.
- **Current status:** Step 0.
- **What was already done:** see the parent task file; approach note of the scout under `.tmp/T-012/approach.md` (local).
- **Expected output:** stages `flags` and `dedup_rep`, resumable per shard, Parquet tables per [contracts](../../contracts/README.md), CPU tests on tiny synthetic tables.
- **Constraints and security cautions:** as the parent; decision 138 confirmed: `dedup_rep` writes its own table and S4's `clusters` stays unchanged; S5 reports `not_run` while its cut points are sentinels.
- **What must not be repeated:** a typed threshold; a reject on one signal; changing S4, T-010 or the other pieces' files.
- **Ignored evidence paths:** None.

### Research required before code

To be listed in the brief after the approach scout.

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
