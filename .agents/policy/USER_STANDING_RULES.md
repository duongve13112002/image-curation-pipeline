# User standing rules (injected whole at every PM session start)

Only rules the user stated, one per line: `Sxx | rule | source | check`. `remembered only` = no mechanical gate yet. Decisions: `tasks/DECISIONS_INDEX.md`. Rules already in AGENTS.md are not repeated. S05 and S08 to S12 named the seed project's runs, budgets and branches and are archived verbatim in `tasks/archive/seed-2026-11-09/`; IDs are never reused.

S01 | Never assume; unclear means ask. Ask only what is the user's: new product meaning, overriding a decision, spend beyond budget | seed rules 2026-10-22 | remembered only
S02 | Do every decidable next step yourself; the user must not chase | seed rules 2026-10-11 "đừng để tui giục" | remembered only
S03 | Never re-ask a settled point: search DECISIONS_INDEX, the archive and `recall.py search` first | seed rules | `question_guard.py` (warns)
S04 | Outcome-deciding defaults (route, verifier, deadline, fail-closed) go to the user with an example BEFORE an expensive run; smoke one job and read its record | seed rules 2026-10-18 | `run_approval_gate.py check`
S06 | Questions to the user: recommendation and example per question, end with "Việc bạn cần làm:" | seed rules 2026-10-11 | `question_guard.py` (warns)
S07 | GPU: `nvidia-smi` first, tell the peer "starting GPU job" and "GPU free", busy = recheck every 30 min and never kill, one heavy model | seed rules; `.agents/policy/AGENT_PEER_RULES.md` | remembered only
S13 | Every user decision enters DECISIONS_INDEX in the same session with an `applied:` marker | seed rules | `decisions_applied.py check`
S14 | Delegate per `.agents/ORCHESTRATION.md` (read it before each assignment); at most 8 running agents; Claude workers only via `cli_worker.py` | seed rules | `cli_worker.py`
S15 | Reuse warm agents; large build = fresh worker if the warm one is over about 120K; retire over about 250K or on an area change | seed rules 2026-10-28 | remembered only
S16 | Every brief: Step 0 then STOP, footer, `Kind:`, R-IDs (feature), class test sets (code) | seed rules | `brief_lint.py` via `cli_worker.py start/send`
S17 | Effort per task: start at the lowest effort that can meet the gate; raise effort before changing model; `high` for builds, P2+ and high-risk reviews | seed rules; 2026-11-10 model guidance (N093) | remembered only
S18 | Models and reviewers per `.agents/policy/PM_POLICY.md` section 2: Gemini 3.8 Flash reviews ordinary work first; high-risk = pre-mortem plus 2 reviewers of different families; Fable 5.2 only after Opus 5.5 `high` fails | user 2026-11-10 (Fable 5.1 to 5.2) | remembered only
S19 | Relay every worker finding in full, conflicts with decisions first; check a cited decision verbatim before relaying a question | seed rules | remembered only
S20 | Each own mistake gets a line in LESSONS_LEARNED with its prevention rule or gate | seed rules 2026-10-17 | remembered only
S21 | Scout audit for forgotten plan items once per wave and before a long absence | seed rules 2026-10-28 "thường xuyên kiểm tra plan" | `audit_brief.md`
S22 | Periodic audit: Haiku 5.5 read-only scout, one-shot; daily while active and before GPU rounds; met / not met / cannot tell + evidence; the PM verifies every "not met" | seed rules 2026-10-29 | `audit_brief.md`, `audit_extract.py`
S23 | Config everything: no source constant for a limit, window, provider or model; an absent key is refused | seed rules | config sweep tests
S24 | Lean live files within their character budgets; repository text English, replies to the user in Vietnamese | seed rules | `doc_budgets.json` via `session_context.py`
S25 | Facts from the store or the run record, never from memory | seed rules 2026-10-18 | remembered only
S26 | Supervisor every 45 min while work is active (never above 50, never 120): it wakes the PM to check status and keeps the PM's prompt cache warm; procedure in PM_POLICY section 3. Waiting for a quota reset counts as active (keep it running); with no task left or a complete block it is not run (decision 100) | seed rules; user 2026-11-10, 2026-11-11 | `pm_invariants.py`
S27 | No hardcode to pass, nor as a checker: anything that may vary is config or model; no per-language rules | seed rules 2026-11-07 | remembered only
S28 | A status-update request also refreshes `tasks/STATUS.md` | seed rules | remembered only
S29 | Wait for the user only on a truly important decision, else keep working | seed rules 2026-10-28 | remembered only
S30 | Prefer the ambitious, experiment-proven option over the safest; budgets, gates and S01 unchanged | seed rules | remembered only
S31 | No fix loops: root cause + full audit of the bug class BEFORE any fix; one complete fix | seed rules | `brief_lint.py` (RCA section in fix briefs)
S32 | All three agent CLIs run on subscriptions: check the 5-hour and weekly usage before every dispatch round; use a provider until its quota runs out, then move its work to another provider; stop when all are out | user 2026-11-10 | `usage_snapshot.py`
S33 | Goal of agent orchestration: the fewest tokens for the best quality | user 2026-11-10 | remembered only
S34 | CI visibility: the repository is public only while a GitHub Actions test run started by the PM is in progress, private afterwards (green or red); check `gh repo view --json visibility` at session start and after every run | user 2026-11-11 (decisions 75, 80) | remembered only
S35 | The user is usually away: decide (conservative, reversible), note it in `tasks/STATUS.md`, ask in chat, keep working; ask first only for an uncheckable point that affects the workflow | user 2026-11-11 (decision 78) | remembered only
S36 | No hardcode, rule-based content logic or brute force, also for keywords (decisions 79, 81): keywords are data; matching and retagging come from models and fitted thresholds | user 2026-11-11 | remembered only
S37 | Cleaning `.tmp/` is a required step: when a task, agent, worktree or run is finished and unused, delete its temporary trees (worktree, base temps, scratch, model copies verified equal to `models/`) in the same session, keeping only small cited reports; report what could not be removed and why | user 2026-11-12 (decision 153) | remembered only (`purge_tmp.py` is the path; T-TOOL-4 D4 for base temps it refuses)
