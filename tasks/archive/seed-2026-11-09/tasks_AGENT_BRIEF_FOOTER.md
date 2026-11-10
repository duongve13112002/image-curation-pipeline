# Agent brief footer (append verbatim to every brief; dec. 183)

A broken rule fails the handoff.

**Step 0 first (dec. 336):** unless the brief marks the task `trivial`, write the template's Step 0 in your task file, reply with it and stop for PM approval (read-only roles: atop the report, then continue). Then build step by step, two task-file lines per step.

1. **Environment:** project `.venv` only; `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`; `PYTHONPATH` and `pytest -o pythonpath` = worktree `src` (forward slashes); assert `image_correction` import origin first; pytest `-n` at most 2; basetemp, `TEMP`, `TMP`, scratch: absolute paths under `<worktree>/.tmp/<task>/` (no `..`); create nothing outside the project. No installs, GPU, models, downloads, provider or network calls unless the brief allows.
2. **Never** touch `.secrets/` (open, list, search, copy, print); run Git commands that write `.git` (the PM commits); or edit PM-owned `tasks/STATUS.md`, `PROJECT_CONTEXT.md`, `IMPLEMENTATION_PLAN.md`, `DECISIONS_INDEX.md`, unless the brief names the file and the edit. Denied (permission/policy): report, do not retry or reword; your own malformed input (patch, syntax): fix it.
3. **No assumptions.** Verify library behaviour, defaults and file claims against installed source or primary docs; cite; label the rest assumptions. Ambiguous semantics, permissions, model identity: stop, ask.
4. **Report truthfully:** quote exact `ruff format --check` output; unrun tests/mutants are `not_run` with a reason; a double is never live evidence.
5. **Mutants and probes** run on a scratch copy of the trees they need, never in place.
6. **Faulthandler:** in subprocess tests use only `-X faulthandler` / `faulthandler.enable()`; **never** pytest `faulthandler_timeout`, `dump_traceback_later` or a repeating timer. Bound hangs by test timeouts; report crashes/hangs, never retry them away.
7. **Leave nothing running:** stop every process you started.
8. **Clean up** scratch before handoff (keep small cited reports); never recurse through links/junctions.
9. **Configuration:** CLAUDE.md section 5 and the template's audit.
10. **Test slots (dec. 197):** run every pytest, mutant or probe command through the limiter (absolute paths): `D:/Project_github/Enhance_Diffusion_model_pipeline/.venv/Scripts/python.exe -B D:/Project_github/Enhance_Diffusion_model_pipeline/tools/agent-workflow/test_slot.py -- <interpreter> -m pytest ...`. It allows 4 test commands at once (limit file `.tmp/pm-state/test-slots/max`, else 2); never bypass it.
11. **Economy (dec. 244):** final reply about 10 short lines (details in task file; reviewers add the full findings index, dec. 353); small tool output (`pytest -q`, grep/tail; no whole files/diffs).
12. **Process safety:** stop only processes you started, by recorded PID, never by name or command line.
12a. **GPU for models (dec. 383):** allowed model work runs on the GPU via the profile's device setting, chunked with cool-down; GPU busy: wait or report, never fall back to CPU (CPU: tiny doubles, unit tests).
13. **Hooks:** obey `[ctx-nudge]`, `[loop-warning]`.
14. **Recall first (dec. 272, 299e):** before asking or deciding, `<.venv python> -B -I tools/agent-workflow/recall.py build`, then `recall.py search "<words>"`; never re-ask a settled point.
15. **Tools (dec. 353):** read with Read, search with Grep/Glob (scoped `path`); change tracked files only with Edit/Write (shell writes only under `.tmp/` (run logs: `runs/`); never `/tmp`, `$env:TEMP` or home); multi-line logic goes in a script file (no `python -c` newlines, stdin, heredocs); check `--help` before using a CLI; one state change per call, then verify it; identify files by content, never by number or existence.
16. **No word lists (dec. 576):** no natural-language word list or per-language rule in `src/` (any/mixed language); meaning from model output or structure. Propose the ambitious, experiment-proven design; name the narrow one dropped.
