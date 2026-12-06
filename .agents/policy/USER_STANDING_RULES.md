# User standing rules

User rules: `Sxx | rule | source | check`; `remembered only` = no gate; IDs never reused; decisions: `tasks/DECISIONS_INDEX.md`. Decision 745 (743 E) merged S01, S02, S04, S07, S15-S17, S19-S23, S25-S31, S33, S35-S37, S40-S47 into S48-S57; their wording is verbatim in `tasks/archive/standing-rules-2026-12-06/`; older wording in `tasks/archive/standing-rules-2026-11-30/`, seed rules in `tasks/archive/seed-2026-11-09/`.

S48 | Results first: every task brings the user closer to running the pipeline on their data and seeing a result; each day ends with something they can run or open; no tooling work unless the user asks; fewest tokens, best quality | decision 743 A, B, D; S30, S33 | remembered only
S49 | Simplest complete change: small changes (about 50 lines, tests, docs, scripts) by the PM with targeted tests, no brief, no review; large pipeline code: one build, one review, one fix round; root cause and bug-class audit before any fix; reuse warm agents, retire them when done | decision 743 C; S15, S16, S17, S31, S40, S47 | `brief_lint.py` via `cli_worker.py`
S50 | Never block, never guess: user away = conservative reversible choice, logged as "PM decision pending user review", asked in chat, keep working; ask only on product meaning, overriding a decision or spend over budget; do every decidable step yourself | S01, S02, S29, S35 | remembered only
S51 | Numbers or nothing: every claim, report, decision and brief cites a measured number and its source, else `unmeasured` + a planned measurement; facts from the store or run record, times from Get-Date; relay worker findings in full | S19, S25, S45 | remembered only
S52 | Config, models, thresholds: no hardcoded value, rule-based content logic or brute force; thresholds from fit experiments; never add, drop or switch a pipeline model or its tier without asking; outcome-deciding defaults shown and smoked before a costly run | S04, S23, S27, S36, S44 | `run_approval_gate.py check`, config sweep tests
S53 | Shared machine: 8 GiB free RAM and commit before anything heavy; max 3 agents per PM, one pytest per project, full suite after asking peers; GPU: `nvidia-smi` first, "starting GPU job" / "GPU free" to both peer PMs, wait if busy, never kill, VRAM back to baseline; spare the SSD; run servers to capacity, proven equal to serial | S07, S41, S42, S43 | `test_slot.py`
S54 | Paid calls and irreversible actions: paid cloud calls only within a call count the user gave, counted in the run record; apply `--execute` and production GPU jobs only on the user's go; never touch `.secrets/` | seed rules | remembered only
S55 | Clean up at once: retire finished agents with purged transcripts; delete their worktrees, branches and temp trees; keep small cited reports; check disk each wake | S37, S40 | `purge_tmp.py`
S56 | Learn by removing: each own mistake adds one LESSONS line that removes or replaces a rule, never only adds one | S20, decision 743 E | remembered only
S57 | Visible plan: `.tmp/pm-state/next-tasks.md` is a ranked queue (owner, Get-Date deadline) worked top-down; a status request refreshes STATUS.md with deadlines; supervisor every 45 min only while work runs; audit forgotten plan items before a long absence | S21, S22, S26, S28, S46 | `pm_invariants.py`, `audit_brief.md`
S03 | Never re-ask a settled point: search DECISIONS_INDEX, the archive and `recall.py search` first | seed | `question_guard.py` (warns)
S06 | Questions to the user: recommendation and example each, end with "Việc bạn cần làm:" | seed | `question_guard.py` (warns)
S13 | Each user decision enters DECISIONS_INDEX the same session with an `applied:` marker | seed | `decisions_applied.py check`
S14 | Delegate per ORCHESTRATION.md (read before each assignment); Claude workers only via `cli_worker.py` | seed | `cli_worker.py`
S18 | PM_POLICY s2: Gemini 3.8 Flash first for ordinary reviews; high-risk = pre-mortem + 2 reviewers of other families; Fable 5.2 only after Opus 5.5 `high` fails | user 2026-11-10 | remembered only
S24 | Live files within character budgets; repo text English, user replies Vietnamese | seed | `doc_budgets.json` via `session_context.py`
S32 | Quotas: check 5-hour and weekly usage before each dispatch; use a provider until out, then move its work; stop when all are out | user 2026-11-10 | `usage_snapshot.py`
S34 | CI: public only during a PM-started run, private after (green or red); read back at start and after each run | decisions 75, 80 | remembered only
S38 | Claude 5-hour limit red or out: wake just after its reset (PM_POLICY s1), no worker turn until then | decision 173 | remembered only
S39 | Public research datasets are test data: never hold one back over licence, privacy or source; record those as facts | decision 228 | remembered only
