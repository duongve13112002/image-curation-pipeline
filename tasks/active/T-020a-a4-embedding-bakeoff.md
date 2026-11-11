# T-020a: experiment A4, main embedding bake-off on the dev GPU

## Task brief

- **Task name:** T-020a, experiment A4 only of T-020 (decision 141): SigLIP 2 So400m against Qwen3-VL-Embedding-2B as the main embedding ([docs/stages/S2-gpu-pass.md](../../docs/stages/S2-gpu-pass.md) S2a, [N008](../../docs/note/N008-siglip2.md), [N010](../../docs/note/N010-qwen3-vl-embedding.md)), measured on the gold scenarios of [G](../../docs/stages/G-ground-truth.md) on the dev GPU, with the text-query form (`embedding.concept_queries`, `embedding.query_pooling`) compared at the same time. R-IDs: R-004, R-008, R-014, R-040.
- **Responsible role:** dev (Claude Code worker through `cli_worker.py`), after an approach scout.
- **Task difficulty and assigned model:** medium feature plus a dev-GPU run; Claude Sonnet 5.5 (`dev-large`).
- **Reasoning effort and reason:** `high`: a new model loader in the S2 pass (image and text towers), a fair comparison on a small gold set, VRAM discipline on an 8 GB GPU.
- **Preloaded skills:** `config-audit`, `handoff-report`, `gpu-live-run`.
- **Current status:** task file created; approach scout next.
- **What was already done:** S2 pass with SigLIP 2 (T-008), S3 concept scores with the SigLIP 2 text tower (T-009), the ground-truth scenario builder (T-003b).
- **Expected output:** a registry entry and loader for Qwen3-VL-Embedding-2B (pinned repository, revision, files, sizes, hashes; downloaded by the PM into `models/`), the A4 evaluation (concept retrieval quality per keyword and language on the dev split, confirmed on test, with intervals), and an evidence report under `runs/` that names the winner or says the gold set cannot separate them; the choice enters `embedding.main_model.chosen` of the dev fitted profile only.
- **Constraints and security cautions:** dev-GPU runs only through the `gpu-live-run` procedure with the VRAM check before and after; one heavy model at a time; no paid call; never touch `.secrets/`; a result on the dev machine is a dev result (`purpose: smoke`).
- **What must not be repeated:** a typed threshold; claiming a winner the intervals do not support; Meta CLIP 2 and the 8B model (not in decision 141).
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
