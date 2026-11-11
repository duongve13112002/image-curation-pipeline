# T-012: S5 flags, S6 router, S7 stage, S8 decisions and review export/import

## Task brief

- **Task name:** T-012 of [tasks/IMPLEMENTATION_PLAN.md](../IMPLEMENTATION_PLAN.md): S5 soft flags ([docs/stages/S5-soft-flags.md](../../docs/stages/S5-soft-flags.md), including `dedup.possible_dup_band` and the `dedup_rep` representative stage moved from S4), S6 router ([docs/stages/S6-router.md](../../docs/stages/S6-router.md)), the S7 adjudication stage over the merged client ([docs/stages/S7-vlm.md](../../docs/stages/S7-vlm.md), including the handling of a `LedgerError` inside a run moved here from T-012c), S8 decisions with every outcome, tags and `no_match` ([docs/stages/S8-policy.md](../../docs/stages/S8-policy.md)), and the review batch export and verdict import of the agent review hand-off ([docs/execution.md](../../docs/execution.md#agent-review-hand-off-decision-72)). R-IDs: R-001, R-002, R-003, R-004, R-006, R-020, R-031, R-032, R-034.
- **Responsible role:** dev (Claude Code workers through `cli_worker.py`); the approach scout may split the build into pieces with disjoint files.
- **Task difficulty and assigned model:** large feature; Claude Sonnet 5.5 (`dev-large`) per piece.
- **Reasoning effort and reason:** `high`: pure-function policy over many tables, a resumable stage on the paid or local VLM under a call budget, calibrated thresholds that stay `fit_from_*` sentinels until fitted.
- **Preloaded skills:** `config-audit`, `handoff-report`, `gpu-live-run` (dev-GPU smoke with `llama-server` only when the PM authorizes it).
- **Current status:** approach note pending (scout), then Step 0 per piece.
- **What was already done:** S0/S1 decode (T-006, T-007), S2 GPU pass with stored quality and safety scores (T-008), S3 concept scores (T-009), S4 duplicate clusters (T-011), the S7 client with adapters, capability probe, structured-answer fallback and call budget ledger (T-012a, T-012b, T-012c in review), the storage layer and shard state (T-005a), the profile schema and loader (T-005). The concept tree (T-010) is being built in parallel and owns `src/curation/concepts/tree*` and the `relation_labeler` role.
- **Expected output:** the four stages and the review hand-off per the stage documents and [contracts/README.md](../../contracts/README.md), each resumable per shard, Parquet or Arrow tables, tested on CPU with tiny synthetic tables and labelled doubles (a fake OpenAI-compatible server); thresholds stay `fit_from_*` sentinels and a stage whose thresholds are unfitted reports `not_run` with the reason, never a guessed value.
- **Constraints and security cautions:** no paid call (decision 88 budgets are for pipeline tests the PM runs); no keyword lists, regular expressions or per-language rules for content (S36); never `reject` on one signal (R-001); S8 never writes `remove` (S9 does); never touch `.secrets/`; no GPU and no network beyond loopback in the build.
- **What must not be repeated:** a typed threshold; brute-force all-pairs work; changing T-010's tree files or the S3/S4 registry entries; test modules named like another tree's (the brief reserves prefixes); notes numbered outside the range the brief reserves.
- **Ignored evidence paths:** None: no local evidence decides this task yet.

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
