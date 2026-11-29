# User standing rules

User rules: `Sxx | rule | source | check`; `remembered only` = no gate; `seed` = seed rules (verbatim, with S05, S08-S12, in `tasks/archive/seed-2026-11-09/`); IDs never reused; decisions: `tasks/DECISIONS_INDEX.md`.

S01 | Never assume; unclear = ask. Ask the user only about product meaning, overriding a decision, spend over budget | seed | remembered only
S02 | Do every decidable next step yourself; the user must not chase | seed "đừng để tui giục" | remembered only
S03 | Never re-ask a settled point: search DECISIONS_INDEX, the archive and `recall.py search` first | seed | `question_guard.py` (warns)
S04 | Outcome-deciding defaults (route, verifier, deadline, fail-closed): show the user an example before a costly run; smoke one job first | seed | `run_approval_gate.py check`
S06 | Questions to the user: recommendation and example each, end with "Việc bạn cần làm:" | seed | `question_guard.py` (warns)
S07 | GPU: `nvidia-smi` first, tell peers "starting GPU job" and "GPU free"; busy = recheck every 30 min, never kill; one heavy model | seed; peer rules | remembered only
S13 | Each user decision enters DECISIONS_INDEX the same session with an `applied:` marker | seed | `decisions_applied.py check`
S14 | Delegate per ORCHESTRATION.md (read before each assignment); Claude workers only via `cli_worker.py` | seed | `cli_worker.py`
S15 | Reuse warm agents; fresh worker for a large build above ~120K; retire above ~250K or on an area change | seed | remembered only
S16 | Every brief: Step 0 then STOP, footer, `Kind:`, R-IDs (feature), class test sets (code) | seed | `brief_lint.py` via `cli_worker.py`
S17 | Effort: the lowest that meets the gate; raise effort before changing model; `high` for builds, P2+ and high-risk reviews | seed; N093 | remembered only
S18 | PM_POLICY section 2: Gemini 3.8 Flash first for ordinary reviews; high-risk = pre-mortem + 2 reviewers of different families; Fable 5.2 only after Opus 5.5 `high` fails | user 2026-11-10 | remembered only
S19 | Relay every worker finding in full, decision conflicts first; verify a cited decision verbatim first | seed | remembered only
S20 | Each own mistake: a LESSONS_LEARNED line with its prevention | seed | remembered only
S21 | Scout audit for forgotten plan items each wave and before a long absence | seed "thường xuyên kiểm tra plan" | `audit_brief.md`
S22 | Audit: read-only Haiku 5.5 scout daily and before GPU rounds (met/not met/cannot tell + evidence); PM checks each "not met" | seed | `audit_brief.md`, `audit_extract.py`
S23 | Config everything: no source constant for a limit, window, provider or model; an absent key is refused | seed | config sweep tests
S24 | Live files within character budgets; repo text English, user replies Vietnamese | seed | `doc_budgets.json` via `session_context.py`
S25 | Facts from the store or run record, never from memory | seed | remembered only
S26 | Supervisor every 45 min (max 50) while work or a quota wait runs; none with no task left (decision 100) | seed; user 2026-11-10/11 | `pm_invariants.py`
S27 | No hardcode to pass, nor as a checker: anything that may vary is config or model; no per-language rules | seed | remembered only
S28 | A status request also refreshes STATUS.md and gives each unfinished task's deadline | seed; user 2026-11-16 | remembered only
S29 | Wait for the user only on a truly important decision | seed | remembered only
S30 | Prefer the ambitious, experiment-proven option; budgets, gates, S01 stay | seed | remembered only
S31 | No fix loops: root cause + full audit of the bug class BEFORE any fix; one complete fix | seed | `brief_lint.py` (fix-brief RCA)
S32 | Quotas: check 5-hour and weekly usage before each dispatch round; use a provider until out, then move its work; stop when all are out | user 2026-11-10 | `usage_snapshot.py`
S33 | Goal of agent orchestration: fewest tokens, best quality | user 2026-11-10 | remembered only
S34 | CI: public only during a PM-started CI run, private after (green or red); read back at session start and after each run | decisions 75, 80 | remembered only
S35 | User usually away: decide conservatively, reversibly; log in STATUS.md, ask in chat, keep working; ask first only on an uncheckable workflow point | decision 78 | remembered only
S36 | No hardcode, rule-based content logic or brute force; keywords are data; matching and retagging from models and fitted cuts | decisions 79, 81 | remembered only
S37 | Clean `.tmp/` once a task, agent, worktree or run is done; keep small cited reports; say what stays | decision 153 | `purge_tmp.py`
S38 | Claude 5-hour limit red or out: arm a wake just after its reset (PM_POLICY section 1), no worker turn until then | decision 173 | remembered only
S39 | Public research datasets are test data: never hold one back over licence, privacy or source; record those as facts | decision 228 | remembered only
S40 | Retire every finished agent at once (`retire --purge-transcript`); keep a worker only while its task needs it | decision 248 | remembered only
S41 | Spare the SSD: read data, models, worktrees in place; scratch only changed files; bounded tests; report the GB a heavy run wrote | decision 250 | remembered only
S42 | Shared machine: max 3 agents per PM (Claude, Codex, Gemini together), one pytest per project, full suite only after asking peer PMs, 8 GiB free RAM and commit to start | decisions 297, 403 | `test_slot.py`
S43 | Use the server to capacity: no serial requests or stage barriers; decode once; back off only on overload; no accuracy loss; prove equal to serial | decision 296 | remembered only
S44 | Models: never add, drop, switch or turn off a pipeline model, or pick its tier, without asking the user | decision 306 | remembered only
S45 | Numbers or nothing: every claim, decision, report and worker brief has measured numbers with source (record path, command output); no assumption shown as settled; else `unmeasured` + a planned measurement | decision 424 | remembered only
S46 | Limit or must-fix: classify every defect first; fix only what blocks the goal or breaks R-001/R-031, list the rest as limits with measured impact; no fix rounds on details; cheapest way in time and tokens; never avoid a hard task (agy gets real coding work) | decision 613 | brief footer item 18
