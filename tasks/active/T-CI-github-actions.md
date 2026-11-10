# T-CI GitHub Actions CI with the PM-run visibility toggle

Kind: code
R-IDs: R-040
Task file: tasks/active/T-CI-github-actions.md
Approach note: none: the PM read tools/agent-workflow/README.md and docs/rules/PLATFORM_GPU_RULES.md; the hazards are listed in this brief and a pre-mortem by another model family is merged into the Step 0 answer
Test sets: not applicable: PM tooling and a workflow file, no pipeline configuration keys, evidence hashes or importers exist yet

## Brief header

- **Goal:** a GitHub Actions workflow that runs the whole repository check suite on `ubuntu-latest` and `windows-latest`, plus a PM host tool that makes the repository public only while such a run is in progress and private again afterwards, whatever the outcome (decisions 75, 76, 77, 80).
- **Done check:** (a) `.venv/Scripts/python.exe -B tools/agent-workflow/test_slot.py -- .venv/Scripts/python.exe -m pytest -q -p no:cacheprovider --basetemp .tmp/T-CI/basetemp tools/ci/tests` passes; (b) `ruff check` and `ruff format --check` on `tools/ci` pass; (c) the workflow file parses as YAML and every `uses:` reference and runner label is backed by a row in `Research evidence`; (d) a dry run of the host tool against the labelled fake `gh` prints the planned command sequence ending in private. Paste the real output of each into this file.
- **Scope (may create or change):** `.github/workflows/ci.yml`; `tools/ci/` (host tool, its JSON configuration, README, `tests/` with a labelled fake `gh`); one requirements file for the tooling test profile and its row in `docs/dependencies-and-environments.md`; a SessionStart warning when the repository is public with no CI run in progress (the smallest change to `tools/agent-workflow/hooks/` and `tools/agent-workflow/settings.example.json`, with its tests and `settings_drift.py` still at 0 drift); `docs/note/` (one note per external claim group, plus the index); `docs/test-plan.md` (CI section only); `tools/agent-workflow/README.md` (one pointer line); this task file.
- **Out of scope:** running anything against the real GitHub repository (no `gh repo edit`, no `gh workflow run`, no `git push`, no visibility change: only the PM does that); fixing existing test failures of `tools/agent-workflow/tests` (list them under `Noticed, not done`); pipeline code; deployment (nothing is deployable yet: say so in the README, do not invent a CD job); `tasks/STATUS.md`, `tasks/DECISIONS_INDEX.md`, `AGENTS.md`.
- **Output:** a reply under 15 lines in the ORCHESTRATION 8.4 format; details in this file.
- **Step budget:** about 30 tool calls for Step 0 and research, then about 60 for the build; past it, stop and report.
- **Run limit:** 3 hours; no GPU, no paid calls; network only for reading primary documentation and `gh ... --help`.
- **Trivial:** no.

## The user's decisions (verbatim, do not narrow)

- "tạo github action ci/cd cho project khi chạy github action ci/cd thì cần support latest linux version kèm với window và khi chạy chuyển repo từ private sang public khi xanh thì chuyển về private (hoặc đỏ cần fix chuyển về private nha)".
- "cứ github action thì chuyển public"; "tui chỉ cần bạn chuyển repo từ private sang public khi test githubaction"; "Bạn sẽ phải tự làm" (the PM performs the toggle from the dev machine with the logged-in `gh`; no token secret is created).
- "github action xử lý mọi thứ ... bất chấp nó có đỏ từ trước hay ko ... code có bug tự giác sửa ko phải là việc của mình ko sửa".
- "tránh hardcode hay rulebase brute force".

## Design the PM fixed (propose changes in Step 0 if a primary source contradicts one)

1. **Workflow trigger:** manual dispatch only, so that no run can start while the repository is private; the first job step fails fast with a clear message when the repository is not public (read the visibility from a documented context or API field). Minimal `permissions` (read only); no secrets are used; action references pinned as the primary source recommends.
2. **Matrix:** `ubuntu-latest` and `windows-latest`, Python at the project minimum (`python.min_version` in `.agents/project.json`) and the newest version the dev machine uses (3.12); `fail-fast: false`; every check step runs even when an earlier one failed, so one run reports everything (tests of `tools/agent-workflow/tests` and `tools/ci/tests` through `test_slot.py`, `ruff check`, `ruff format --check`, `decisions_applied.py check`, and other repository checks that need no agent CLI). Job time limits are stated once in the workflow.
3. **Host tool** (`tools/ci/`, standard library only, Windows and Linux): one command that (i) refuses a dirty or unpushed tree, (ii) records the intent in a state file under `.tmp/pm-state/`, (iii) makes the repository public, (iv) dispatches the workflow on the pushed commit and finds that exact run, (v) waits for it, (vi) in a `finally` path makes the repository private, verifies it by reading the visibility back, and only then clears the state file, (vii) exits with the run's result. A second command `ensure-private` restores private when the state file or the live visibility shows a leftover public state and no run is in progress. A dry-run mode prints the commands without running them.
4. **Failure paths to cover with tests (fake `gh`):** the public switch fails; the dispatch fails after the switch; the run never appears; the run fails; the wait times out; interruption (KeyboardInterrupt); the private switch fails once and succeeds on retry; it fails on every retry (loud non-zero exit and the state file kept); another run is still in progress at restore time (stay public until it ends, bounded by the configured limit, then report); a second invocation while one holds the lock.
5. **Configuration (no source constants):** workflow file name, ref (default from `git.integration_branch` in `.agents/project.json`), repository (derived from `gh`, never typed in source), poll interval, run-appearance timeout, wait timeout, restore retries and backoff, state and lock file paths, the `gh` command. Every value lives in the JSON configuration with validation; a missing or unknown key is refused; each has an override test and a refusal test (Configuration audit rows).
6. **Session warning:** at PM session start a visible line when the repository is public and no CI run is in progress, naming `ensure-private`. It must never block or slow the session (bounded timeout from configuration, exit 0 on any failure, no output when `gh` is absent).

## Task brief

- **Task name:** T-CI GitHub Actions with visibility toggle.
- **Responsible role:** implementer; Step 0 in this file, then stop until the PM approves.
- **Task difficulty and assigned model:** hard, high-risk (repository visibility, authorization, process lifecycle); Claude Code CLI worker, Opus 5.5.
- **Reasoning effort and reason:** high; a failure path that leaves the repository public is the main risk.
- **Preloaded skills:** `config-audit`, `handoff-report`.
- **Current status:** no `.github/` directory; the repository is private; `gh` 2.100.0 is logged in on the dev machine with scopes `repo` and `workflow`; `.venv` holds pytest 9.2.0, pytest-xdist 3.8.0, hypothesis 6.170.15, ruff 0.17.4, mypy 2.4.1.
- **What was already done:** decisions 75 to 77 and 80 recorded and applied to `AGENTS.md` and `docs/rules/PLATFORM_GPU_RULES.md`; standing rule S34 added.
- **Expected output:** see the brief header.
- **Constraints and security cautions:** never call the real `gh` with a state-changing subcommand and never run a Git write; tests use only the labelled fake; never read `.secrets/`; no token, user name or repository name in source, tests or documentation examples (use placeholders); all scratch files under `.tmp/T-CI/`; Windows and Linux both supported, no shell-specific syntax in shared logic; hypothesis property tests for the configuration validator (derandomized `ci` profile); 3 to 10 targeted mutations on the changed lines, recorded in this file.
- **What must not be repeated:** assuming a `gh` flag, an Actions context field or a runner label without reading it in `--help` output or the official documentation; a success-shaped mock in place of a real code path.
- **Ignored evidence paths:** `.tmp/T-CI/` (Git-ignored; holds the fake-`gh` transcripts and test output the verdict depends on).

### Research required before code

1. `gh` at the installed version: exact flags and output of `gh repo edit --visibility`, `gh repo view --json`, `gh workflow run`, `gh run list`, `gh run watch` or `gh run view` (`--help` output, read-only).
2. How to find the run created by one dispatch reliably (documented fields; no guess by "latest run").
3. Official GitHub documentation: current `ubuntu-latest` and `windows-latest` labels, the current major versions of the checkout and Python setup actions and the pinning recommendation, the context or API field that gives the repository visibility inside a run, `permissions` syntax.
4. Official documentation on the consequences of switching visibility (forks, stars, features that change) and on Actions usage for public repositories; record them as notes with URL and class.
5. Existing hooks: how `session_context.py`, `standing_rules.py` and `settings_drift.py` register and test a SessionStart entry.

### Configuration impact

New host-tool configuration file under `tools/ci/` (keys in design item 5) and one optional hook setting (timeout) in the existing hook configuration. No pipeline profile changes.

## Step 0

(worker fills: unknowns and failure modes, at most 5 ranked questions with proposed answers, plan with finish checks)

## Steps

## Completion report

### Research evidence

### Configuration audit

## Handoff
