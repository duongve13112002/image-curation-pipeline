# T-012c: S7 client follow-ups and the S3 text-stage VRAM record

## Task brief

- **Task name:** T-012c, the open items left by T-012b and T-009 (see `tasks/STATUS.md`, "Open for T-012c", and the two review reports the brief names).
- **Responsible role:** dev (Claude Code worker through `cli_worker.py`).
- **Task difficulty and assigned model:** small bugfix set; Claude Sonnet 5.5 (`dev-large`).
- **Reasoning effort and reason:** `high`: one item is a timer race in the HTTP client's connection pool.
- **Preloaded skills:** `config-audit`, `handoff-report`.
- **Current status:** Step 0 pending.
- **What was already done:** the S7 client, provider adapters and budget ledger (T-012a, T-012b, merged, CI green); stage S3 (T-009, merged).
- **Expected output:** each item fixed with a test that fails without the fix, docs corrected, CPU only.
- **Constraints and security cautions:** no paid call, no GPU, no network beyond loopback, never touch `.secrets/`.
- **What must not be repeated:** tests whose result depends on scheduling luck or wall-clock speed (the T-012b class 1); a bound checked on part of its inputs.
- **Ignored evidence paths:** `.tmp/T-012b/opus-retest1.md` (Git-ignored retest report with the reproductions of N1 and N2).

### Research required before code

To be listed in Step 0 (urllib3 connection-pool behaviour at the installed version for item 2; N130 exists).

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
