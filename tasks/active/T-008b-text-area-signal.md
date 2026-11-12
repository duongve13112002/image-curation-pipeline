# T-008b: optional text-area signal in S2c

## Task brief

- **Task name:** T-008b (decision 142): the text-area signal (`text_heavy` in S5) is optional and chosen in the profile: PaddleOCR text detection by default, an embedding probe or the VLM as options ([docs/stages/S2-gpu-pass.md](../../docs/stages/S2-gpu-pass.md) S2c, [docs/stages/S5-soft-flags.md](../../docs/stages/S5-soft-flags.md)). R-IDs: R-003, R-035.
- **Responsible role:** dev (Claude Code worker through `cli_worker.py`), after an approach scout.
- **Task difficulty and assigned model:** medium feature plus a dev-GPU smoke; Claude Sonnet 5.5 (`dev-large`).
- **Reasoning effort and reason:** `high`: a new model family in the S2 pass (detection, not recognition), its dependency footprint, VRAM discipline on an 8 GB GPU.
- **Preloaded skills:** `config-audit`, `handoff-report`, `gpu-live-run`.
- **Current status:** task file created; approach scout next.
- **What was already done:** S2 pass with the baseline heads (T-008); S5 reports `text_heavy` as `not_run` because no model produces the signal (T-012 piece 1).
- **Expected output:** a profile choice `filters.text_area.method` (or the name the scout proposes) with PaddleOCR detection as the default implementation, pinned and verified like every model (repository, revision, files, hashes; downloaded by the PM), a per-image text-area fraction written by S2c, S5 consuming it with a fitted cut point (sentinel until fitted), CPU tests with labelled doubles, a dev-GPU smoke.
- **Constraints and security cautions:** install only into the project `.venv`; one heavy model at a time; no paid call; never touch `.secrets/`; no keyword lists, regular expressions or per-language rules (detection gives area, not content).
- **What must not be repeated:** a typed threshold; reading the recognised text to decide anything.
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
