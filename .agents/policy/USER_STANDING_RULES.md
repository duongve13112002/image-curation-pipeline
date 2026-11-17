# User standing rules (injected whole at every PM session start)

Only rules the user stated: `Sxx | rule | source | check`; `remembered only` = no gate yet; `seed` = the seed rules (verbatim, with S05 and S08 to S12, in `tasks/archive/seed-2026-11-09/`); IDs are never reused. Decisions: `tasks/DECISIONS_INDEX.md`.

S01 | Never assume; unclear means ask. Ask only what is the user's: new product meaning, overriding a decision, spend beyond budget | seed | remembered only
S02 | Do every decidable next step yourself; the user must not chase | seed "đừng để tui giục" | remembered only
S03 | Never re-ask a settled point: search DECISIONS_INDEX, the archive and `recall.py search` first | seed | `question_guard.py` (warns)
S04 | Outcome-deciding defaults (route, verifier, deadline, fail-closed) go to the user with an example BEFORE a costly run; smoke one job, read its record | seed | `run_approval_gate.py check`
S06 | Questions to the user: recommendation and example per question, end with "Việc bạn cần làm:" | seed | `question_guard.py` (warns)
S07 | GPU: `nvidia-smi` first, tell the peer "starting GPU job" and "GPU free", busy = recheck every 30 min and never kill, one heavy model | seed; AGENT_PEER_RULES.md | remembered only
S13 | Every user decision enters DECISIONS_INDEX in the same session with an `applied:` marker | seed | `decisions_applied.py check`
S14 | Delegate per ORCHESTRATION.md (read before each assignment); at most 8 running agents; Claude workers only via `cli_worker.py` | seed | `cli_worker.py`
S15 | Reuse warm agents; a large build gets a fresh worker if the warm one is over ~120K; retire over ~250K or on an area change | seed | remembered only
S16 | Every brief: Step 0 then STOP, footer, `Kind:`, R-IDs (feature), class test sets (code) | seed | `brief_lint.py` in `cli_worker.py start/send`
S17 | Effort: the lowest that can meet the gate; raise effort before changing model; `high` for builds, P2+ and high-risk reviews | seed; N093 | remembered only
S18 | Models and reviewers per PM_POLICY section 2: Gemini 3.8 Flash reviews ordinary work first; high-risk = pre-mortem plus 2 reviewers of different families; Fable 5.2 only after Opus 5.5 `high` fails | user 2026-11-10 | remembered only
S19 | Relay every worker finding in full, decision conflicts first; check a cited decision verbatim before relaying a question | seed | remembered only
S20 | Each own mistake: a LESSONS_LEARNED line with its prevention | seed | remembered only
S21 | Scout audit for forgotten plan items each wave and before a long absence | seed "thường xuyên kiểm tra plan" | `audit_brief.md`
S22 | Periodic audit: one-shot read-only Haiku 5.5 scout, daily while active and before GPU rounds (met / not met / cannot tell + evidence); the PM checks each "not met" | seed | `audit_brief.md`, `audit_extract.py`
S23 | Config everything: no source constant for a limit, window, provider or model; an absent key is refused | seed | config sweep tests
S24 | Lean live files within character budgets; repository text English, replies to the user in Vietnamese | seed | `doc_budgets.json` via `session_context.py`
S25 | Facts from the store or run record, never from memory | seed | remembered only
S26 | Supervisor every 45 min while work is active (at most 50; PM_POLICY section 3); a quota-reset wait counts as active; none with no task left or a complete block (decision 100) | seed; user 2026-11-10, 2026-11-11 | `pm_invariants.py`
S27 | No hardcode to pass, nor as a checker: anything that may vary is config or model; no per-language rules | seed | remembered only
S28 | A status request also refreshes STATUS.md and gives each unfinished task's deadline | seed; user 2026-11-16 | remembered only
S29 | Wait for the user only on a truly important decision; else keep working | seed | remembered only
S30 | Prefer the ambitious, experiment-proven option to the safest; budgets, gates, S01 stay | seed | remembered only
S31 | No fix loops: root cause + full audit of the bug class BEFORE any fix; one complete fix | seed | `brief_lint.py` (RCA section in fix briefs)
S32 | Quotas: check 5-hour and weekly usage before each dispatch round; use a provider until its quota is out, then move its work; stop when all are out | user 2026-11-10 | `usage_snapshot.py`
S33 | Goal of agent orchestration: the fewest tokens for the best quality | user 2026-11-10 | remembered only
S34 | CI visibility: public only while a PM-started GitHub Actions run is in progress, private after it (green or red); read back visibility at session start and after each run | decisions 75, 80 | remembered only
S35 | User usually away: decide (conservative, reversible), note it in STATUS.md, ask in chat, keep working; ask first only on an uncheckable point affecting the workflow | decision 78 | remembered only
S36 | No hardcode, rule-based content logic or brute force, keywords included: keywords are data; matching and retagging come from models and fitted cuts | decisions 79, 81 | remembered only
S37 | Clean `.tmp/`: when a task, agent, worktree or run is done, delete its trees (worktree, base temps, scratch, model copies equal to `models/`) that session; keep small cited reports; report what stays and why | decision 153 | `purge_tmp.py`
S38 | Never idle at a red or exhausted Claude 5-hour limit: arm a wake just after its reset (PM_POLICY section 1), no worker turn until then | decision 173 | remembered only
S39 | Public research datasets are pipeline test data only: never hold one back over licence, privacy or source; record those as facts | decision 228 | remembered only
S40 | Stop and retire every finished agent at once (`retire --purge-transcript`); keep a worker only while its task still needs it (RAM, page file) | decision 248 | remembered only
S41 | Spare the SSD: read data, models and worktrees in place; scratch copies hold only the files a change needs; no repeated full rewrites or re-reads; bounded tests; report the GB a heavy run wrote | decision 250 | remembered only
S42 | Shared machine: at most 5 busy workers and 2 concurrent test runs; one heavy model on the GPU | decision 297 | `test_slot.py` (limit file `.tmp/pm-state/test-slots/max` = 2)
S43 | Use the server to capacity: concurrent requests up to the profile's parallelism, no stage-wide barrier, decode once and reuse, back off only on real overload signals, never trade accuracy for speed; prove equality with the serial path by a differential test | decision 296 | remembered only
