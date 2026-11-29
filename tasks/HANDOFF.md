# Handoff report (deadline 30/11 20:00, decision 574)

End-to-end runs and results: [e2e-results](../docs/e2e-results.md).

State of `main` at `979de359` (30/11 01:55), plus docs-only commits to `9771faba`. Last CI: run 46297993304 on `979de359`, ubuntu and windows, success; the repository is private (read back). Full local suite on `979de359`: 17,343 passed, 65 skipped, 0 failed (1:18:43). Merged since 29/11 13:30: T-R031GAP, T-SCANFIX (decision 624), T-UNFINISHED-1129, T-CIFIX-1130, T-E2EDOC-1130. Unfinished-work list: [T-UNFINISHED-1129](active/T-UNFINISHED-1129.md). Item-by-item audit: [T-PLANAUDIT-1129](active/T-PLANAUDIT-1129.md), with 29 met, 21 not met and 6 cannot tell across 56 items. Live state: [STATUS](STATUS.md). User guide: [run-guide](../docs/run-guide.md).

## What works on the dev machine (R-040)

- **Pipeline S0-S9 and the manifest (R-029).** Folder and free-style sources, the concept tree mode, the VLM verifier on llama-server or a cloud API, and review export, judge and import.
  - Smoke manifest: `data/t-vlmlocal-haiku/work/exports/latest.json` (1,127 rows; `relative_path`, `remove`, `tags`; [T-RUNGUIDE3](active/T-RUNGUIDE3.md)).
  - The apply script plans copy, move, quarantine and undo. Only `--execute` changes files, and that is the user's decision.
- **Recall safety (R-001).** Simulated gold crawl: 661/661 keyed keeps kept, 20 of 1,127 items sent to monitoring (Gate 1).
  - Two-judge review replay: 7,787/7,791 kept-correct = 0.9995. The 4 removed rows follow the key's `expected_outcome`, and the tag key calls them correct removals ([T-E2EREV2](active/T-E2EREV2.md)).
- **Resume (R-031).** Every stage resumes per shard. The tree mode was checked live on the dev GPU (decision 618, [T-023](active/T-023-tree-mode.md) turn 4):
  - Ctrl-C: exit 3 `interrupted`, and the block in flight committed (7 blocks).
  - Resume: 7 committed before, 0 re-asked; then BudgetExhausted at 150 calls, 0 paid.
  - Budget-stop resume and the unchanged rerun (0 requests) are shown in turn 3.
- **Agents.** Codex is the main worker. Claude handles tooling, security reviews and runs from the main checkout. agy-dev is qualified on agy 1.5.20 (matrix 52 pass, 8 manual, 0 fail; real-gate turn rc 0; [T-AGYMATRIX](active/T-AGYMATRIX.md)). Its first code task was merged as `271397b5`.

## Known limits (measured; not defects)

| Limit | Evidence |
|---|---|
| Keyword cut unconfirmed: 637 rows at the cut against a floor of 1,000; precision 0.9937. Partial matches stay `uncertain` and go to review | decision 617, [T-KWHOLD](active/T-KWHOLD.md) |
| Off-topic per-folder probe: 0/42 removed (all `uncertain`); D3 failed confirmation | [STATUS](STATUS.md) T-032 |
| Tree relations: the 4B dev model over-uses `sibling`/`related` (2 of 5 and 3 of 5 sampled pairs doubtful or partial); soft evidence only | T-023 turns 2-3 |
| "First uncommitted block first" on resume shown only indirectly (150 distinct pairs, each asked at most once) | T-023 turn 4 |
| No hash screening exists (R-009); the NSFW model flags and agent review judges; no CSAM screening is claimed | AGENTS.md R-009 |
| Rare visible console windows come from agy's own child processes (`--bg-updater`, run shells), which are outside our launch flags; 0 visible in 60 minutes of sampling | `.tmp/pm-state/proc-watch.log` |

## What needs the user (Gate 3: the server run, decision 462)

The checklist with owners is in [run-guide "Gate 3 checklist"](../docs/run-guide.md#production-server-run-proposal). In short:

1. Deploy placeholders and server benchmarks (gap H).
2. Labelled crawl data and the production-fit code (gap B). The code is built on branch `pfit` (T-022P, task file `tasks/active/T-022P-production-fit.md` on that branch), review 6 PASS, and it merges without conflict; it is not merged because fix round 4 went beyond the three counted rounds, so it waits for your agreement. Until then the loader on `main` refuses `origin: production`.
3. S7 collection and calibration on your backend (gaps C, D).
4. The timed full run.
5. Your go for `apply --execute`.

Still open from the plan, each needing your data, scope or approval: T-014 real-crawl sample, T-020 A3/A5, T-021, T-022 production fit, A7, A8, A11, A12, A15, T-033 to T-035.

## Cleanup and leftovers

- The worktrees and branches of finished workers were removed (30/11: `scan`, `pfitg2`, `pfitg5`, `cifx`, `e2edoc`). Linked worktrees that remain:
  - the agy matrix's PM-made decoy and turn worktrees (`mxt*`, `mxtr`, `mxtp`, `mxh0`, `mxcmp`, `mxsib`) and the matrix runner `agymatrix`, kept for the next matrix rerun;
  - `d3x` (T-D3X part 2, tip `32322eac` of 26/11, not merged, recorded in STATUS);
  - `pfit` (T-022P, unmerged, see above) and `pfagy` (validator branch, tip `22bc0058`, already contained in `pfit`; its worktree holds a sandbox-owned `.tmp/b`, so purge refuses it).
- Left for the user to delete by hand, because purge refuses them by design: `.tmp/T-AGYVER4/B` (test decoy `.secrets` folder), `.tmp/worktrees/scfx` and `.tmp/worktrees/pfagy/.tmp/b` (sandbox-owned), `.tmp/b-full` (a stopped suite's base temp holding a fixture folder named `models`); the other items of U-31 in [T-UNFINISHED-1129](active/T-UNFINISHED-1129.md).
