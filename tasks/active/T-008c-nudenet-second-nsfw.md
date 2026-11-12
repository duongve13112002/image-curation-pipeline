# T-008c: NudeNet as the second NSFW model in S2c

## Task brief

- **Task name:** T-008c (decision 143): NudeNet joins S2c as the second NSFW model, so an explicit image is auto-rejected only when both NSFW models agree (R-001 two independent signals); disagreement goes to review ([docs/stages/S2-gpu-pass.md](../../docs/stages/S2-gpu-pass.md) S2c, [docs/stages/S5-soft-flags.md](../../docs/stages/S5-soft-flags.md)). R-IDs: R-001, R-009, R-035.
- **Responsible role:** dev (Claude Code worker through `cli_worker.py`), after an approach scout.
- **Task difficulty and assigned model:** medium feature plus a dev-GPU smoke; Claude Sonnet 5.5 (`dev-large`).
- **Reasoning effort and reason:** `high`: a detector with its own runtime (the scout must say which: ONNX or other), mapping detector output to a per-image score without hand-written rules, VRAM discipline.
- **Preloaded skills:** `config-audit`, `handoff-report`, `gpu-live-run`.
- **Current status:** task file created; approach scout next.
- **What was already done:** S2c NSFW classifier (Freepik model, T-008); S5 `filters.nsfw.level_map` (T-012 piece 1, merge pending).
- **Expected output:** a pinned, verified NudeNet artifact (downloaded by the PM), a second NSFW score per image written by S2c, S5 combining both signals per the profile (agreement rule configurable, cut points fitted, sentinels until then), CPU tests with labelled doubles, a dev-GPU or CPU smoke as the runtime allows. Reports keep saying there is no hash screening (R-009).
- **Constraints and security cautions:** install only into the project `.venv`; one heavy model at a time; no paid call; never touch `.secrets/`; never claim CSAM screening; test fixtures must be synthetic (no explicit images in the repository).
- **What must not be repeated:** a typed threshold; a per-label hand-written rule list (the mapping of detector labels to the score is a profile value and the cut points are fitted).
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
