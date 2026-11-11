# T-012 piece 2: S6 router and the S7 adjudication stage

## Task brief

- **Task name:** piece 2 of [T-012](T-012-flags-router-decisions.md): the S6 router ([docs/stages/S6-router.md](../../docs/stages/S6-router.md)) and the S7 adjudication stage over the merged client ([docs/stages/S7-vlm.md](../../docs/stages/S7-vlm.md), [VLM rules](../../docs/rules/VLM_VERIFIER_RULES.md)), including the handling of a `LedgerError` inside a run. R-IDs: R-001, R-004, R-006, R-020, R-031, R-032.
- **Responsible role:** dev (Claude Code worker through `cli_worker.py`).
- **Task difficulty and assigned model:** large feature; Claude Sonnet 5.5 (`dev-large`).
- **Reasoning effort and reason:** `high`: calibrated bands, a resumable stage of concurrent VLM requests under a call budget.
- **Preloaded skills:** `config-audit`, `handoff-report`, `gpu-live-run` (dev-GPU smoke only when the PM authorizes it).
- **Current status:** Step 0.
- **What was already done:** see the parent task file; approach note of the scout under `.tmp/T-012/approach.md` (local).
- **Expected output:** stages `router` and the S7 stage, resumable per shard, Parquet tables per [contracts](../../contracts/README.md), CPU tests on tiny synthetic tables and a labelled fake OpenAI-compatible server.
- **Constraints and security cautions:** as the parent; decision 138 confirmed: S6 and S7 refuse at load while their values are sentinels; a request stopped by ledger contention is recorded as unadjudicated with a warning, goes to review in this run and is asked again on resume; no paid call.
- **What must not be repeated:** a 0.5 threshold or any typed value; changing `client.py`, `ledger.py`, `transport.py` (T-012c owns them), T-010 or the other pieces' files.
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
