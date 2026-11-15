# T-DOCS-CONDENSE-2: bring STATUS, DECISIONS_INDEX and LESSONS_LEARNED under their budgets

Kind: docs. Requirements: AGENTS.md section 9 (token economy), S24, S13 (decision 165). Configuration impact: none (no runtime edit).

## Step 0

**Unknowns / risks**
1. `decisions_applied.py check` baseline: `rows from 1: 216; applied 214; pending 2 (218, 231); bad 0`. If the checker reads only the live file, moving rows changes the row count; I will quote before and after and report the difference (the verdict, bad 0 and pending 218/231, must stay).
2. STATUS cannot reach 80% without touching lines the brief fixes (line 21 = T-014/T-KWLEAK/T-REFIT-KW, 3,911 chars, and the pending-decision section); expected about 85%.

**Plan**
- DECISIONS_INDEX (39,855 chars): move live condensed rows 23-100 verbatim to `tasks/archive/DECISIONS_INDEX-2026-11-16.md` (same header and table columns as the 11-15 archive); replace them with a pointer sentence in line 3 ("rows 23-100 condensed in the 2026-11-16 archive"). Rows 101-231 stay (218 and 231 pending stay). Expected about 26,700 (76% of 35,000).
- LESSONS_LEARNED (24,153): move dated entries lines 28-54 (2026-11-11 to the 2026-11-13 GPU/fit entries) verbatim to `tasks/archive/LESSONS_LEARNED-2026-11-16.md`; add about 4 digest lines so each moved Prevention is covered once; keep entries 25-27 and 55-71. Expected about 15,500 (78% of 20,000).
- STATUS (30,491): move verbatim to `tasks/archive/status-2026-11-16-sixth-wave.md`: lines 13-20 (state 2026-11-15 and merge narratives, 11,483 chars), 22-26 (2,534), 37-41 (1,903), 43 (736), 65-72 (answered questions, about 900). Replace by one line per done task with its commit (T-CI54FIX, T-QPOOL, T-ROUTERV1, T-PRESENTSENT, T-ABSENTSENT, T-NSFWFIT, T-ABSPATH, T-NSFWFIT2, T-SCRATCHRACE, T-GITLEAKS, T-PRECOMPACTREL, T-QWEN8B, T-ROW8A, T-S7RESUME, T-ROW8B, T-SEMODE, T-LOGPROBFB, T-ANTHFIX, T-FAM190, T-ROUTE210, T-SYNTH), copying every "PM decision pending user review" sentence unchanged into those lines. Lines 21 (T-014, T-KWLEAK, T-REFIT-KW) and 49-57 untouched. Expected about 17,000 (85% of 20,000), under budget.
- Archive README: one line for the three new files.
- Verify: `.tmp/T-DOCS-CONDENSE-2/verify.py` (every removed line byte-present in the archives; pending-text sentences still in live STATUS), `wc -m`, `decisions_applied.py check` before and after, `recall.py build` then searches "keyword_auto_accept" and "decision 228".

**Finish line:** counts under budget; verify script prints 0 missing lines; checker verdict unchanged; both recall searches find their source.
