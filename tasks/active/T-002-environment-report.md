# T-002 Environment report (read-only)

Kind: scout
R-IDs: R-033, R-037
Task file: tasks/active/T-002-environment-report.md

## Brief header

- **Goal:** replace every assumption about the machine with a measured fact, in one report file, so the plan's estimates can be corrected. The agent runs the script on the dev machine; the user runs the same script on the server themselves (decision 61) and pastes the output. Measurements that need the GPU are task T-002b, which waits for the run gates (`run_approval_gate.py` needs the runtime package from T-005; `gpu_preflight.py` is not in the tooling).
- **Done check:** a read-only script `tools/env_report.py` (stdlib only, runnable on any machine) and its output on the dev machine, `.tmp/T-002/environment-report.md`, which lists, with the exact command and its output for each: CPU core count, RAM, free disk on the intended `data_root`, OS, Python version, whether `pip` works online or only from a wheelhouse, GPU model and count, driver and CUDA version, installed torch and transformers versions, the file-system type of the data and scratch paths (read-only `df -T`), and the CPU and memory limits of the process (cgroup files when present); the report marks each missing item `unknown` with the reason, and any value that needs a GPU or a model is `not_run` with the reason.
- **Out of scope:** benchmarks, model loads, installs, any fix to what the report finds (list it under `Noticed, not done`).
- **Output:** the report file plus a reply under 15 lines.
- **Step budget:** about 25 tool calls.
- **Scope:** may create `tools/env_report.py` and write `.tmp/T-002/`; the script runs read-only commands only (`nvidia-smi` is read-only and allowed once, after checking with the PM that no other session runs a GPU job). No decode benchmark, no VLM smoke test and no model load: those are T-002b.
- **Run limit:** under 10 minutes; no downloads, no paid calls, no network, no model load.
- **Trivial:** no.
- **PM note 2026-11-11:** the user approved this Step 0 (decision 81). No PM-owned GPU job is running, so `nvidia-smi` may run once. The intended `data_root` is the default `data/` in the repository (measure the free disk of the repository's drive). `.venv` already exists (tooling test packages only); report it, change nothing.

## Task brief

- **Task name:** T-002 environment report.
- **Responsible role:** scout (read-only; Step 0 at the top of the report, then continue).
- **Task difficulty and assigned model:** easy; the PM states the model at assignment.
- **Reasoning effort and reason:** medium; commands are simple and output must be copied exactly.
- **Preloaded skills:** `handoff-report`.
- **Current status:** nothing measured; all timings in `docs/gpu-execution.md` are FLOP estimates.
- **What was already done:** nothing.
- **Expected output:** the report file, a completion report with `not_run` for every skipped item, and a handoff.
- **Constraints and security cautions:** follow standing rule S07 (other sessions share the GPU); never kill another process; stop every process you start; change no environment.
- **What must not be repeated:** guessing a value that a command can show.
- **Ignored evidence paths:** `.tmp/T-002/`, which is Git-ignored and holds the report the verdict depends on.

### Research required before code

1. Which commands report each fact on Windows and on Linux (`nvidia-smi`, `wmic` or `Get-CimInstance`, `lscpu`); verify with `--help` before use.
2. Whether the installed Python, torch and transformers versions can be read without importing heavy libraries (`pip list` or package metadata).

### Configuration impact

None, because this task only reads the machine and writes one report under `.tmp/T-002/`; the intended `data_root` path is an input given by the user and is not stored in any profile by this task.

# Agent brief footer (append verbatim to every brief)

A broken rule fails the handoff.

**Step 0 first:** unless the brief marks the task `trivial`, write the template's Step 0 in your task file, reply with it and stop for PM approval (read-only roles: atop the report, then continue). Then build step by step, two task-file lines per step.

1. **Environment:** project `.venv` only (path in `.agents/project.json`); `PYTHONNOUSERSITE=1`, `PYTHONDONTWRITEBYTECODE=1`; `PYTHONPATH` = the worktree's `python.src_dir` (forward slashes); when `python.package` is set, assert its import origin first; pytest `-n` at most 2; basetemp, `TEMP`, `TMP` and scratch under `<worktree>/.tmp/<task>/` (absolute, no `..`); create nothing outside the project. No installs, GPU, models, downloads, provider or network calls unless the brief allows.
2. **Never** touch `.secrets/` (open, list, search, copy, print); run Git commands that write `.git` (the PM commits); or edit PM-owned `tasks/STATUS.md`, `PROJECT_CONTEXT.md`, `IMPLEMENTATION_PLAN.md`, `DECISIONS_INDEX.md` unless the brief names the file and the edit. Denied by permission or policy: report, do not retry or reword; your own malformed input: fix it.
3. **No assumptions.** Verify library behaviour, defaults and file claims against installed source or primary docs; cite; label the rest assumptions. Ambiguous semantics, permissions, model identity: stop, ask.
4. **Report truthfully:** quote exact lint and `ruff format --check` output; unrun tests or mutants are `not_run` with a reason; a double is never live evidence.
5. **Mutants and probes** run on a scratch copy of the trees they need, never in place.
6. **Faulthandler:** in subprocess tests use only `-X faulthandler` or `faulthandler.enable()`; never pytest `faulthandler_timeout`, `dump_traceback_later` or a repeating timer. Bound hangs by test timeouts; report crashes and hangs, never retry them away.
7. **Leave nothing running:** stop every process you started, by recorded PID only, never by name or command line.
8. **Clean up** scratch before handoff (keep small cited reports); never recurse through links or junctions.
9. **Configuration:** AGENTS.md section 5 and the template's audit.
10. **Test slots:** run every pytest, mutant or probe command through the limiter from the project root: `<venv python> -B tools/agent-workflow/test_slot.py -- <interpreter> -m pytest ...`. It allows 4 test commands at once (limit file `.tmp/pm-state/test-slots/max`, else 2); never bypass it.
11. **Economy:** final reply about 10 short lines (details in the task file; reviewers add the full findings index); keep tool output small (`pytest -q`, grep, tail; no whole files or diffs).
12. **GPU for models:** allowed model work runs on the GPU through the profile's device setting; GPU busy: wait or report, never fall back to CPU (CPU: tiny doubles and unit tests).
13. **Hooks:** obey `[ctx-nudge]` and `[loop-warning]`.
14. **Recall first:** before asking or deciding, `<venv python> -B -I tools/agent-workflow/recall.py build`, then `recall.py search "<words>"`; never re-ask a settled point.
15. **Tools:** read with Read, search with Grep or Glob (scoped path); change tracked files only with Edit or Write (shell writes only under `.tmp/`, run logs under `runs/`; never `/tmp`, `$env:TEMP` or home); multi-line logic goes in a script file; check `--help` before using a CLI; one state change per call, then verify it.
16. **No word lists:** no natural-language word list or per-language rule in source; meaning comes from model output or structure. Propose the ambitious, experiment-proven design and name the narrow one dropped.
17. **Focus:** work only toward the brief's Goal and Done check, inside Scope; never do Out-of-scope work, refactors or audits nobody asked for: list them as one line each under `Noticed, not done` in the report. Keep a 2-5 item plan with one item in progress. Every about 8 tool calls write one progress line in the task file (step, concrete result, next). Stop as soon as the done check passes; when the step budget is spent, or the same step fails twice, stop and report what blocks instead of trying a third way. Return a condensed report and file paths, never long logs.
