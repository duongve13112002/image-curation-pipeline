# T-PLANAUDIT-1129: read-only plan audit for the handoff

Kind: scout. R-IDs: R-001, R-004, R-006, R-011, R-013, R-029, R-031, R-034, R-040; decisions 548, 594, 613. Worker: Codex `plaud1` (review role), worktree `plaud` on `def34720`; finished 29/11. The scout hook refused the worker's write, so the PM saved the audit here from the worker's result.

**Result: 29 met, 21 not met, 6 cannot tell across 56 items** (37 pipeline task rows, 3 gates, 16 experiment references). No tests, GPU, paid calls or apply ran.

## Audit rows (not met and cannot tell; met rows are listed by id only)

Met: T-002, T-003, T-003b, T-005, T-005a, T-006, T-007, T-009, T-010, T-011, T-008c, T-011b, T-012, T-013, T-013b, T-013c, T-013a, Gate 1, T-024, T-025, T-030, T-031, T-RESOPT, T-AESTHETIC, T-FFBUDGET, A2, A4, A6, A10.

| ID | Verdict | Evidence | Smallest next step; user dependency |
|---|---|---|---|
| T-002b | not met | `docs/run-guide.md:179` server benchmark open | measure storage and VLM throughput on the server; user |
| T-008 | not met | pixel AI detector absent, `docs/stages/S5-soft-flags.md:26` | keep inert, carry to T-021; detector choice is the user's |
| T-008b | not met | alternative VLM text route and text cut open, `tasks/active/T-008b-text-area-signal.md:220` | keep `text_heavy` inactive until fitted; model choice is the user's |
| T-012a | cannot tell | `contracts/vlm-request.md:10` asks a same-image sampling-invariance check; no recorded result | |
| T-014 | not met | only simulated pilot, `tasks/active/T-014-pilot.md:126` | real-crawl sample; user data and server GPU |
| T-020 | not met | A3 and per-language result missing, `evidence/a4/closing-report.md:53` | smallest missing comparison; user approval for GPU or paid calls |
| T-021 | not met | image-type and pixel AI signals missing | first warranted probe; user approval |
| T-022 | not met | production fit blocked, `docs/run-guide.md:187`; decision 617 | production-origin fit on target labels; user data and budget |
| T-023 | not met | Ctrl-C not delivered, `tasks/active/T-023-tree-mode.md:219-224` | validate signal delivery, then interrupt and resume one block; dev GPU run and about 139 local requests need the user |
| Gate 2 | not met | 4 disputed key keeps removed, `tasks/active/T-E2EREV2.md:34`; router and keyword cuts failed | replay saved key against the current two-judge policy (no user action) |
| T-032 | not met | H2 0/42 removed, D3 failed, `tasks/STATUS.md:285` | keep D3 inactive, report the limit |
| T-033, T-034, T-035 | not met | deferred or out of scope | user scope decision |
| Gate 3 | not met | server run is the user's (decision 462); production blocked `docs/run-guide.md:187,199` | name the blocking values; user server run |
| A1 | cannot tell | no standalone verdict, `evidence/final-config/proposal.md:29` | |
| A3 | cannot tell | smoke used only the four-option prompt, `docs/stages/S7-vlm.md:59` | |
| A5 | not met | no language column, `evidence/a4/closing-report.md:126` | language-labelled data from the user |
| A7 | not met | possible-duplicate band `not_run`, `evidence/final-config/proposal.md:17-20` | refit from representative pairs |
| A8, A15 | not met | no server thumbnail sweep or disk budget | matched sweep on the server; user |
| A9 | cannot tell | no matched learned-IQA vs Laplacian result | |
| A11 | not met | target-backend throughput open, `tasks/STATUS.md:312` | measure on the target machine; user |
| A12 | not met | NSFW second-signal cuts unconfirmed, `evidence/final-config/proposal.md:27` | prevalence on a representative sample; user |
| A13, A14 | cannot tell | closing outcomes not established; A14 points to private criteria | |
| A16 | not met | per-keyword vs subset comparison missing; decision 617 | keep `uncertain`; future scope is the user's |

## PM priorities before 30/11 10:00 (worker ranking)

1. Run guide `docs/run-guide.md:173` still says "proposal pending user review"; decision 357 accepted the proposal (sentinels stay until fitted on a real crawl).
2. Verify and cite the smoke manifest pointer `data/t-vlmlocal-haiku/work/exports/latest.json` (1,127 rows, `tasks/active/T-VLMLOCAL.md:150`).
3. Replay the four disputed removals against the current two-judge policy; keep the keyword cut inactive (decision 617).
4. Verify Ctrl-C delivery before repeating the tree interruption test.
5. List the production-fit and deployment prerequisites for Gate 3.

Needs the user: target crawl, server and backend settings, GPU authorization for a fresh run, approval for new paid calls, model or target changes, or `apply --execute`.

## PM disposition (29/11)

- Items 1, 2, 5: one docs task (`T-RUNGUIDE3`, Codex).
- Item 3: already measured, no replay. `e2e-held2-decide4` is the two-judge result (`tasks/active/T-E2EREV2.md:34`): 4 key `keep` rows removed, kept-correct recall 7,787/7,791 = 0.9995. Those 4 rows follow the key's `expected_outcome`, while the tag key calls them correct removals. Replaying would reproduce the same numbers.
- Item 4: root cause already found and the driver already fixed (`tasks/active/T-023-tree-mode.md:219`: an inherited Ctrl-C ignore flag; `ctrlc_probe.py` variant B delivers the press). The only step left is the Ctrl-C-and-resume leg: about 139 local calls on the dev GPU, beyond the 200 approved by decision 612, so it waits for the user's authorization (asked in chat 29/11).

## Handoff labels

- **Current status:** audit done; the PM acts on priorities 1-5.
- **What was already done:** 56-row audit against `def34720`.
- **What the next agent must do:** the priority items assigned by the PM.
- **What must not be repeated:** this audit on `def34720`.
