# T-E2EREV3: third judge (Codex) for the 32 held-out items still in `second_judge` (decision 386)

Kind: run. R-IDs: R-001, R-007, R-008, R-031, R-034; decisions 375, 380, 386, 387, 396. Cwd: main checkout at `8490761`, no worktree.
Scope: `runs/e2elarge/` (new files), new run ids under `data/e2elarge-run`, this file, `.tmp/e2elarge-run/rev3/`. No `src/`, `configs/`, `tests/`, `.secrets/`; no Git write; never `apply --execute`. No GPU, no paid API. Codex calls on the plan quota, at most 6. Trivial: no.

## Step 0 (user-approved scope, decision 386; continuing without stopping)

1. **Unknowns and failure modes**
   - Codex CLI untested live: stdout must be the answer itself (`answer_key: null`, `envelope: null`); if its output is not one parseable object, STOP and report (code change = separate task).
   - Layer needs `decision.user_reject_final` (decision 387); the load error names other missing keys.
   - A `review-export` run id also draws monitoring batches (audit is off): move them to `unused/`, never delete.
   - R-007: the batches bar `gemini_agy` and `claude_sonnet` (already judged); Codex is the OpenAI family, `agent: codex_sol`.
   - Model `gpt-6.2-sol` unconfirmed in this CLI: the smoke call shows it.
2. **Questions:** none blocking.
3. **Plan:** (1) layer, (2) export `e2e-held2-sj3`, confirm 32 items, move the rest, gate, (3) smoke 1 call then the rest, (4) import, decide `e2e-held2-decide5`, score, (5) record draft. Finish checks: decide5 counts, import line count, agreement table.

## Configuration impact

Run-layer values only (`runs/e2elarge/held2-review3-sj-layer.yaml`): Codex provider (command, model, effort, timeout, concurrency, call budget 6, retries), `decision.user_reject_final` true, audit off, other providers budget 0. Validated by the existing settings classes; no source change; existing tests cover them (not rerun).

## Steps

- Step 1-2: layer written; export refused until `decide --run-id e2e-held2-decide4u` ran (config hash changed by `user_reject_final`; result identical to decide4). Export `e2e-held2-sj3`: 32 items in batches 1-4, both families barred; 63 batches moved to `unused/`. Gate REFUSED (no manifest), accepted under decision 386.
- Step 3-4: smoke 1 Codex call OK (verdicts match sheet), then 3 more; 4 calls of 6, 0 failures. Import 32 rows (20 keep, 5 reject, 7 unsure). decide5: removals 306 -> 311, `second_judge` 32 -> 27, kept-correct recall 0.9995 unchanged.
- Step 5: `runs/e2elarge/rev3-record-draft.md` written; scratch removed. `not_run`: pytest (no code change); a further judge for the 27 left.

## Handoff

- **Current status:** run complete; manifest `e2e-held2-decide5`.
- **What the next agent must do:** PM merges the record draft; decides on the 27 remaining `second_judge` items.
- **What must not be repeated:** do not rerun or re-export `e2e-held2-sj3`.
