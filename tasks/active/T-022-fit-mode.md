# T-022: `fit` mode for the T-014 pilot

## Task brief

- **Task name:** T-022 of [tasks/IMPLEMENTATION_PLAN.md](../IMPLEMENTATION_PLAN.md), scoped by decision 135: the `fit` mode of [docs/execution.md](../../docs/execution.md) and the experiments that fit the `fit_from_*` values the T-014 pilot reads, each with a committed evidence report (data, metric, confidence interval, chosen value; decision 71). R-IDs: R-001, R-004, R-006, R-007, R-031, R-032, R-034.
- **Scope, in two pieces:**
  - **T-022a (now):** the `fit` framework (fit runs, evidence reports, a dev-only fitted overlay with `purpose: smoke`); the silver-label step of [G](../../docs/stages/G-ground-truth.md) step 3 (teacher first the dev VLM with swapped answer order, accepted only after its gold check; disagreements to agent review); fits of the filter cut points that have a model (`min_side`, `aspect`, `file_bytes`, `blur`, `compression`, `watermark`, `nsfw.level_map`), the S3 folder health values, and the S4 near-duplicate values (A7: `near_duplicates` scenario plus an agent audit sample).
  - **T-022b (after the S6 and S7 pieces of T-012 merge):** the router calibrator and band limits (S6), the VLM calibration per answer mode for the dev backend and `vlm.keyword_verification` (S7, A2 to A5 on the dev split).
- **Responsible role:** dev (Claude Code workers through `cli_worker.py`), after an approach scout.
- **Task difficulty and assigned model:** large feature; Claude Sonnet 5.5 (`dev-large`) per piece.
- **Reasoning effort and reason:** `high`: statistics with confidence intervals on a small gold set, circularity rules (R-007), dev-GPU runs.
- **Preloaded skills:** `config-audit`, `handoff-report`, `gpu-live-run`.
- **Current status:** task file created; approach scout next.
- **What was already done:** the ground-truth scenario builder with dev/test split (T-003b); S0 to S4 (T-006 to T-011); the S7 client (T-012a to T-012c); the concept tree (T-010, in review); S5 to S8 in progress (T-012).
- **Expected output:** `curate fit` (or the module entry point the plan names) that runs each experiment on the dev split, confirms on the test split, writes the evidence report under `runs/` and proposes the profile change; dev-only fitted values in a separate overlay, never in the production example profile; CPU tests with tiny synthetic tables; dev-GPU runs only through the `gpu-live-run` procedure with the VRAM check before and after.
- **Constraints and security cautions:** fitted values from the dev machine serve dev runs only (`purpose: smoke`, decisions 55 and 61); a value whose data cannot support a fit stays a sentinel and its stage reports `not_run`, never a typed value; a model never scores labels it produced and an agent never judges items whose key rows it wrote (R-007); paid calls only to the Anthropic model of decision 88, at most 800 for this task (decision 139), counted in the run record, with the expected count reported to the PM before any call; never touch `.secrets/`.
- **What must not be repeated:** a typed threshold; a fit scored on the same split it was fitted on; changing the T-012 or T-010 files.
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
