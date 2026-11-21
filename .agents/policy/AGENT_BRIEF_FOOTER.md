# Agent brief footer (append verbatim to every brief)

A broken rule fails the handoff.

**Step 0 first:** unless the brief marks the task `trivial`, write the template's Step 0 in your task file, reply with it and stop for PM approval (read-only roles: atop the report, then continue). Then build step by step, two task-file lines per step.

1. **Environment:** project `.venv` only (path in `.agents/project.json`); `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`; `PYTHONPATH` = the worktree's `python.src_dir` (forward slashes); when `python.package` is set, assert its import origin first; pytest `-n` at most 2; basetemp, `TEMP`, `TMP` and scratch under `<worktree>/.tmp/<task>/` (absolute, no `..`); create nothing outside the project. No installs, GPU, models, downloads, provider or network calls unless the brief allows.
2. **Never** touch `.secrets/` (open, list, search, copy, print); run Git commands that write `.git` (the PM commits); or edit PM-owned `tasks/STATUS.md`, `PROJECT_CONTEXT.md`, `IMPLEMENTATION_PLAN.md`, `DECISIONS_INDEX.md` unless the brief names the file and the edit. Denied by permission or policy: report, do not retry or reword; your own malformed input: fix it.
3. **No assumptions.** Verify library behaviour, defaults and file claims against installed source or primary docs; cite; label the rest assumptions. Ambiguous semantics, permissions, model identity: stop, ask.
4. **Report truthfully:** quote exact lint and `ruff format --check` output; unrun tests or mutants are `not_run` with a reason; a double is never live evidence.
5. **Mutants and probes** run on a scratch copy, never in place; copy only the files they change (S41: read data, models and worktrees in place, never copy those trees; state the GB of any larger copy).
6. **Faulthandler:** in subprocess tests use only `-X faulthandler` or `faulthandler.enable()`; never pytest `faulthandler_timeout`, `dump_traceback_later` or a repeating timer. Bound hangs by test timeouts; report crashes and hangs, never retry them away.
7. **Leave nothing running:** stop every process you started, by recorded PID only, never by name or command line.
8. **Clean up** scratch before handoff (keep small cited reports); never recurse through links or junctions.
9. **Configuration:** AGENTS.md section 5 and the template's audit.
10. **Test slots:** run every pytest, mutant or probe command through the limiter from the project root: `<venv python> -B tools/agent-workflow/test_slot.py -- <interpreter> -m pytest -p no:cacheprovider ...`. It allows 4 test commands at once (limit file `.tmp/pm-state/test-slots/max`, else 2); never bypass it.
11. **Economy:** final reply about 10 short lines (details in the task file; reviewers add the full findings index); keep tool output small (`pytest -q`, grep, tail; no whole files or diffs).
12. **GPU for models:** allowed model work runs on the GPU through the profile's device setting; GPU busy: wait or report, never fall back to CPU (CPU: tiny doubles and unit tests).
13. **Hooks:** obey `[ctx-nudge]` and `[loop-warning]`.
14. **Recall first:** before asking or deciding, `<venv python> -B -I tools/agent-workflow/recall.py build`, then `recall.py search "<words>"`; never re-ask a settled point.
15. **Tools:** read with Read, search with Grep or Glob (scoped path); change tracked files only with Edit or Write (shell writes only under `.tmp/`, run logs under `runs/`; never `/tmp`, `$env:TEMP` or home); multi-line logic goes in a script file; check `--help` before using a CLI; one state change per call, then verify it.
16. **No word lists:** no natural-language word list or per-language rule in source; meaning comes from model output or structure. Propose the ambitious, experiment-proven design and name the narrow one dropped.
17. **Focus:** work only toward the brief's Goal and Done check, inside Scope; never do Out-of-scope work, refactors or audits nobody asked for: list them as one line each under `Noticed, not done` in the report. Keep a 2-5 item plan with one item in progress. Every about 8 tool calls write one progress line in the task file (step, concrete result, next). Stop as soon as the done check passes; when the step budget is spent, or the same step fails twice for a reason you cannot fix, stop and report what blocks instead of trying a third way. A missing optional tool or a fixable failure blocks nothing: fix it, or mark that check `not_run` with the reason and finish the rest; finish a partial patch while budget is left. Return a condensed report and file paths, never long logs.
