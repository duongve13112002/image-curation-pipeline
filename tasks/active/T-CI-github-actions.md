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

### Research done in Step 0 (read-only; full table goes to `Research evidence` at build)

| Claim | Source | Class |
| --- | --- | --- |
| `gh repo edit --visibility {public,private,internal}` needs `--accept-visibility-change-consequences` | `gh repo edit --help`, gh 2.100.0 | source-verified |
| `gh workflow run <file> --ref <branch-or-tag>` (no SHA ref); "The created workflow run URL will be returned if available" | `gh workflow run --help` | source-verified |
| REST dispatch returns **200** with `workflow_run_id`, `run_url`, `html_url` | docs.github.com/en/rest/actions/workflows#create-a-workflow-dispatch-event | documented |
| `gh run list` filters `--workflow --event --commit --branch --status --limit`; JSON fields include `databaseId,displayTitle,headSha,event,status,conclusion,createdAt` | `gh run list --help`, `--json` | source-verified |
| `gh run view <id> --json ...` and `--exit-status`; `gh run watch --exit-status --interval` | `--help` | source-verified |
| `gh repo view --json` has `visibility`, `isPrivate`, `nameWithOwner` | `gh repo view --json` | source-verified |
| `github` context has **no** visibility field; the `workflow_dispatch` payload section lists only `inputs`, `ref`, `workflow` | docs …/contexts; …/webhook-events-and-payloads | documented (design item 1 needs another source, Q1) |
| `ubuntu-latest` (rows with 24.04, 22.04, 26.04; links to 24.04) and `windows-latest` (with 2025, 2025-vs2026, 2022; links to 2025) are current labels; standard runners "free and unlimited on public repositories" | docs …/github-hosted-runners | documented |
| Latest releases: `actions/checkout` v7.0.1 = commit `3d3c42e5aac5ba805825da76410c181273ba90b1`; `actions/setup-python` v7.1.0 = commit `6d4fd22b20465ccc0f7354476588e8df7c9ca0e0` (lightweight tags to commits) | `gh api` GET releases/latest and git/ref/tags (read-only) | source-verified |
| "Pin references to actions to a commit SHA"; tags only if you trust the creator; lockfiles "supersede SHA pinning"; least-privilege `GITHUB_TOKEN` | docs …/security/secure-use | documented |
| Private→public: anyone can fork; stars and watchers erased; Actions history and logs visible to everyone; all push rulesets disabled. Public→private: **current public forks stay public and are detached**; stars and watchers erased; Pages unpublished on Free | docs …/setting-repository-visibility | documented |

Repository facts: `main...origin/main` in sync at `57a36fc`; `.secrets/` and `dataset/` are Git-ignored; tracked data are only READMEs and `dataset/_example/` text files. SessionStart has three entries (`standing_rules.py`, `session_context.py`, `tool_health.py`), each `timeout: 30`; `settings_drift.py` compares (matcher, timeout, script) per event with the live `.claude/settings.local.json`.

### Unknowns and failure modes

1. **Exposure that private does not undo:** a fork made during the public window stays public (documented). The whole Git history is published, so a secret ever committed is exposed. Mitigation inside scope: short window (dispatch → wait → private), plus a preflight that refuses when any tracked path is under `.secrets/` (no content scan; no hand-written secret rules).
2. **Process dies without `finally`** (terminal closed, power loss, second Ctrl-C during restore): the state file stays, `ensure-private` and the SessionStart warning catch it. On Windows `os.kill(pid, 0)` is not a probe (it terminates), so a stale lock is never judged by PID; it is broken only by `--break-stale-lock` when older than a configured age.
3. **Wrong run picked:** another dispatch or a concurrent PM call; mitigated by Q2 (run id from the dispatch, cross-checked by a nonce and `headSha`).
4. **Pushed commit moves between preflight and dispatch** (`--ref` takes a branch, not a SHA): the run's `headSha` is compared with the checked SHA; a mismatch still waits for completion, then restores private and exits non-zero.
5. **`gh` hangs or prompts:** every call has a configured timeout; `GH_PROMPT_DISABLED` set for child calls (to verify in `gh help environment` at build); no `gh run watch` (polling `gh run view --json status,conclusion` is bounded and testable).
6. **Existing `tools/agent-workflow/tests` failures on Linux/Windows runners** (agent CLIs, PowerShell, paths): CI will report them; listed under `Noticed, not done`, not fixed here.
7. **Live drift:** a new SessionStart entry makes `settings_drift.py --live` report drift until `setup_project.py apply` re-renders the Git-ignored live settings (Q4).

### Questions (ranked, with proposed answers)

1. **Visibility check inside the run** (design item 1): no documented context field exists. Proposed: first step runs `tools/ci/assert_public.py` (stdlib) that calls REST `GET {GITHUB_API_URL}/repos/{GITHUB_REPOSITORY}` with the automatic `GITHUB_TOKEN` (`permissions: contents: read`; no created secret) and fails unless `visibility == "public"`. Rejected: `github.event.repository.visibility` (not documented for `workflow_dispatch`).
2. **Finding the exact run:** proposed both: parse the run id from the URL `gh workflow run` prints, and the workflow takes a required `correlation_id` input shown in `run-name`; the tool verifies `displayTitle` and `headSha` with `gh run view <id> --json`; if no URL is printed, it polls `gh run list --workflow F --event workflow_dispatch --commit SHA --json databaseId,displayTitle,...` for the exact nonce until the appearance timeout. Never "latest run".
3. **Another run still in progress at restore time, past the configured limit:** proposed: make private anyway (exposure is the main risk), report the run id loudly, exit non-zero. Alternative: stay public and only report. Which?
4. **Live settings:** may I run `python tools/agent-workflow/setup_project.py apply` (writes Git-ignored `.claude/settings.local.json`) so `settings_drift.py --live` stays at 0, or does the PM run it after acceptance? Proposed: PM runs it; I report `--live` drift as expected-until-apply and the template check at 0.
5. **Pins and lockfile:** proposed: SHA pins with a version comment (v7.0.1, v7.1.0); not adopting Actions lockfiles now (new feature, separate research); tooling requirements file `requirements-tooling.txt` with exact `==` pins of the installed versions (pytest, pytest-xdist, hypothesis, ruff), Python-3.11 support verified from PyPI metadata, labelled "not a lockfile, no hashes"; plus PyYAML for the workflow-parse test: may I `python -m pip install PyYAML` into `.venv` (project-only, rule 4)? If not, done check (c) stays `not_run` locally and runs on CI.

### Plan (finish line = brief Done check a-d)

1. `tools/ci/ci_config.json` + `config.py`: strict validator (missing/unknown key refused; types and ranges); `ref: null` means `git.integration_branch`; `gh_command`, `git_command`, `git_remote`, poll/appearance/wait timeouts, per-call timeout, restore retries and backoff, in-progress wait limit, stale-lock age, state and lock paths (contained under the root), session-check timeout. Hypothesis tests (`ci` profile). Check: tests pass.
2. `tools/ci/gh_ci.py` with `run`, `ensure-private`, `status`, global `--dry-run`: preflight (clean tree, HEAD equals `git ls-remote` of the ref, no tracked `.secrets/`), lock (`O_EXCL`), state file, public, dispatch, find run, poll, `finally` restore with retries and read-back, clear state, exit codes (0 green, 1 run red, 2 refusal, 3 restore failed: repository may be public, 4 run missing or timeout). Check: failure-path tests of design item 4 through a labelled fake `gh` and fake `git` (Python scripts driven by a scenario file, transcript under basetemp), run through the real subprocess path.
3. `.github/workflows/ci.yml`: `workflow_dispatch` with `correlation_id`, `run-name`, `permissions: contents: read`, matrix 2 OS × {3.11, 3.12}, `fail-fast: false`, one `timeout-minutes`, assert-public step, then each check step with `if: ${{ !cancelled() && steps.public.outcome == 'success' }}`; install from `requirements-tooling.txt`. Check: PyYAML is not in `.venv` (verified), and installing it needs approval; proposed: add `PyYAML==<pin>` to `requirements-tooling.txt` and a test that parses the workflow with `yaml.safe_load` and checks triggers, permissions, matrix and pins, `skip` with a reason when PyYAML is absent (so done check (c) is `not_run` locally until the PM approves the install into `.venv`).
4. `tools/agent-workflow/hooks/ci_visibility.py` + 4th SessionStart entry: state file (local, no network) first, then `gh repo view`/`gh run list` within the configured deadline; silent when `gh` is absent; exit 0 always; skips worker sessions like `session_context.py`. Check: hook tests, `settings_drift.py` template check.
5. Docs: notes and index, `docs/test-plan.md` CI section, dependency row, README pointers (`tools/ci/README.md` states nothing is deployable yet, no CD job); mutations (3-10) on scratch copies; dry-run transcript (d); ruff; cleanup `.tmp/T-CI/`.

## Steps

- Step 0 (2026-11-11): research of `gh` 2.100.0 help, REST dispatch, contexts, runners, pinning, visibility docs; 5 questions and plan written above.
- Next: stop for PM approval; no runtime file created yet.
- Build 1: PM approved with Q3 changed (cancel our run at the wait limit, never foreign runs) and pre-mortem items 1-5. PyYAML 6.0.3 installed into `.venv`; config validator, host tool, fake `gh`/`git`, `assert_public.py`, hook and workflow written.
- Build 2: 162 tests pass; ruff clean; 10/10 mutants killed; dry run against the fake ends private; notes N099-N101, READMEs, test-plan and dependency rows written; `test_guard_settings.py` expected hook list updated.

## Completion report

Behaviour: `python tools/ci/gh_ci.py run` makes the repository public only for one dispatched run and always ends with a verified private (read-back polled), whatever happens; `ensure-private` and the SessionStart hook cover kills and outages; the workflow (`workflow_dispatch` only) checks visibility first and then runs every repository check on 2 OS x 2 Python versions.

### Done check (real output)

(a) `.venv/Scripts/python.exe -B tools/agent-workflow/test_slot.py -- .venv/Scripts/python.exe -m pytest -q -p no:cacheprovider --basetemp .tmp/T-CI/basetemp tools/ci/tests` (run with the absolute `.venv` path: Git Bash's CreateProcess does not find the relative `.venv/Scripts/python.exe`):
```
162 passed in 42.55s
```
(b) `ruff check tools/ci` → `All checks passed!`; `ruff format --check tools/ci` → `10 files already formatted`. The hook (outside `tools/ci`): `ruff check --config tools/ci/ruff.toml tools/agent-workflow/hooks/ci_visibility.py` → `All checks passed!`, format → `1 file already formatted`.
(c) `yaml.safe_load` of `.github/workflows/ci.yml` in `test_workflow_and_assert.py` (passes): one trigger `workflow_dispatch`; `permissions: {contents: read}`; matrix `[ubuntu-latest, windows-latest]` x `["3.11", "3.12"]`; `uses:` pins equal the SHAs in rows R9-R10 below; every `run` step has `shell: bash`; one `timeout-minutes`.
(d) `gh_ci.py run --dry-run --config .tmp/T-CI/dryrun/ci_config.json --root .tmp/T-CI/dryrun` with the fake (`<fake>` = `python tools/ci/tests/fake_cli.py gh`):
```
DRY-RUN  1: write state file .tmp/pm-state/ci-visibility.json
DRY-RUN  2: <fake> repo edit OWNER/REPO --visibility public --accept-visibility-change-consequences
DRY-RUN  3: <fake> repo view OWNER/REPO --json nameWithOwner,visibility  (poll until PUBLIC)
DRY-RUN  4: <fake> workflow run ci.yml --ref main -R OWNER/REPO -f correlation_id=b23c047bc5c64b9297de89a173dc3328
DRY-RUN  5: bind the run id from the dispatch output, else match b23c047bc5c64b9297de89a173dc3328 on commit aaaa…aaaa
DRY-RUN  6: <fake> run view <run-id> -R OWNER/REPO --json ...  (poll until completed)
DRY-RUN  7: on the wait limit: <fake> run cancel <run-id> -R OWNER/REPO
DRY-RUN  8: <fake> run list -R OWNER/REPO ...  (report unfinished runs of others; never cancel them)
DRY-RUN  9: <fake> repo edit OWNER/REPO --visibility private --accept-visibility-change-consequences
DRY-RUN 10: <fake> repo view OWNER/REPO --json nameWithOwner,visibility  (poll until PRIVATE)
DRY-RUN 11: clear state file; exit with the run's result
exit=0
calls made: ['status --porcelain', 'rev-parse HEAD', 'ls-remote origin', 'ls-files --', 'auth status', 'repo view', 'run list']  (read-only only)
```
Other checks: `settings_drift.py --live <absent>` → `0 drift(s)` (template checks; CI case). `settings_drift.py` with the live file → `hooks.SessionStart: 4 example hook(s) vs 3 live`: expected until the PM runs `setup_project.py apply` (Q4). `doc_id_unique.py` → `0 duplicate id(s)`; `eol_check.py` → clean. Targeted agent-workflow tests (`test_guard_settings`, `test_hook_robustness`, `test_setup_project`, `test_session_context`): 2 failed after the update: `test_apply_binds_a_copy_and_is_idempotent` (baseline failure) and `test_the_real_checkout_has_no_failures` (the same live drift, gone after `apply`).

### Mutations (scratch copies under `.tmp/T-CI/mut/`, each through `test_slot.py`)

| # | Mutant | Result |
| --- | --- | --- |
| M01 | state file not cleared after a verified private | killed |
| M02 | `restore_retries` loop one short | killed |
| M03 | wait limit: no cancel (`finished = True`) | killed |
| M04 | foreign unfinished runs cancelled | killed |
| M05 | unpushed-HEAD preflight removed | killed |
| M06 | a stale read-back is a failure (no polling) | killed |
| M07 | unknown config keys accepted | killed |
| M08 | session warning ignores the state file | killed |
| M09 | correlation value ignored when binding by list | killed |
| M10 | `assert_public.py` passes anything that is not `"private"` | killed |

### Research evidence

| # | Claim | Source | Class |
| --- | --- | --- | --- |
| R1 | `gh repo edit --visibility` needs `--accept-visibility-change-consequences` | `gh repo edit --help` 2.100.0 | source-verified |
| R2 | `gh repo view --json visibility` returns `"PRIVATE"` (upper case) | live read-only call | source-verified |
| R3 | `gh workflow run --ref <branch/tag> -f k=v`; prints the run URL "if available" | `--help` | source-verified |
| R4 | REST dispatch → 200 with `workflow_run_id`, `html_url` | docs REST workflows | documented |
| R5 | `gh run list` filters and JSON fields; `gh run view --json`; `gh run cancel <id>` | `--help` | source-verified |
| R6 | `GH_PROMPT_DISABLED`, `GH_NO_UPDATE_NOTIFIER`, `NO_COLOR`, `GH_SPINNER_DISABLED` | `gh help environment` | source-verified |
| R7 | No visibility field in the `github` context; dispatch payload = `inputs, ref, workflow`; REST repo has `visibility` | docs contexts, webhooks, REST repos | documented |
| R8 | `ubuntu-latest`, `windows-latest` labels; free on public repositories | docs github-hosted-runners | documented |
| R9 | `actions/checkout` v7.0.1 = `3d3c42e5aac5ba805825da76410c181273ba90b1` | `gh api` GET releases/latest, git/ref/tags | source-verified |
| R10 | `actions/setup-python` v7.1.0 = `6d4fd22b20465ccc0f7354476588e8df7c9ca0e0` | same | source-verified |
| R11 | Pin to commit SHA; least-privilege token | docs secure-use | documented |
| R12 | Visibility consequences (forks stay public, history public, stars/watchers erased, push rulesets disabled) | docs setting-repository-visibility | documented |
| R13 | Forking policy only for organization-owned private repositories | docs forking policy | documented |
| R14 | `systemMessage` shown to the user; SessionStart `additionalContext`; matching hooks run in parallel | code.claude.com hooks | documented |
| R15 | Requires-Python: hypothesis >=3.11, mypy/pytest >=3.10, xdist >=3.9, PyYAML >=3.8, ruff >=3.7 | installed METADATA | source-verified |

Notes: [N099](../../docs/note/N099-github-actions-ci.md), [N100](../../docs/note/N100-repository-visibility-consequences.md), [N101](../../docs/note/N101-claude-code-sessionstart-output.md).

### Configuration audit

Every key lives in `tools/ci/ci_config.json` (example profile = the shipped file), validated by `ci_config.parse`; a missing key is refused (`test_missing_key_is_refused[<key>]`, all keys) and an unknown key is refused (`test_unknown_key_and_non_object_are_refused`, property `test_property_unknown_keys_are_refused`).

| Key | Validation | Override test | Refusal test |
| --- | --- | --- | --- |
| `schema_version` | == 1, not bool | n/a (artifact-bound) | `test_bad_value_is_refused` (2, True) |
| `gh_command` | non-empty list of strings | every gh_ci test (fake path); `test_every_value_overrides` | bad value ("gh", []) |
| `git_command` | same | every gh_ci test; `test_every_value_overrides` | bad value ([""]) |
| `git_remote` | trimmed non-empty | `test_overrides_reach_the_command_lines` (upstream) | bad value (" origin") |
| `workflow_file` | file name, no separator | same (other.yml) | bad value (path, "") |
| `ref` | null → integration_branch, or name | same (release); `test_green_run…` (null→main); `test_null_ref_reads_the_integration_branch` | bad value (5, ""); missing integration_branch |
| `correlation_input` | trimmed non-empty | same (nonce); workflow test ties it to the input | bad value (None) |
| `forbidden_tracked_paths` | non-empty list; literal root-relative paths inside the root, plus `:(exclude)<path>` under a listed path (round 2) | same (private-dir); `test_exclusion_of_a_file_tracked_on_purpose_is_accepted`; real checkout `test_real_checkout.py` | bad value (str, [""], [], ".", escaping/absolute plain or exclusion, exclusion-only, exclusion outside, other magic, wildcard, backslash); property `test_property_escaping_exclusions_are_refused`; preflight `tracked-secret` |
| `command_timeout_seconds` | finite > 0 | `test_slow_gh_call_is_bounded_by_command_timeout` | bad value (0, -1, True, "5", nan); property |
| `poll_interval_seconds` | finite > 0, ≤ wait | `test_wait_timeout_override…`; `test_every_value_overrides` | bad value; `test_interval_above_its_limit_is_refused` |
| `run_appearance_timeout_seconds` | finite > 0 | `test_run_that_never_appears_ends_private` | bad value |
| `run_wait_timeout_seconds` | finite > 0 | `test_wait_timeout_override_changes_when_the_run_is_cancelled` | bad value |
| `cancel_wait_timeout_seconds` | finite > 0 | `test_cancel_that_never_finishes_still_ends_private` | bad value |
| `visibility_poll_interval_seconds` | finite > 0, ≤ its limit | `test_stale_read_back_is_not_a_failure` | bad value; interval above limit |
| `visibility_poll_timeout_seconds` | finite > 0 | `test_public_read_back_that_never_flips_is_an_error` | bad value |
| `restore_retries` | int ≥ 1 | `test_private_switch_fails_every_retry…` (4 attempts) | bad value (0, 1.5, True, "3") |
| `restore_backoff_seconds` | finite ≥ 0 | `test_backoff_zero_allowed_negative_refused`; `test_every_value_overrides` | -1 |
| `run_list_limit` | int ≥ 1 | `test_overrides_reach_the_command_lines` (7) | bad value |
| `state_file` | inside root after resolve, ≠ lock | `test_state_file_override_holds_the_failed_restore` | "../outside.json", absolute; property escaping paths |
| `lock_file` | inside root, ≠ state | `test_overrides_reach…`; `test_every_value_overrides` | ".", equal to state_file |
| ~~`stale_lock_seconds`~~ | removed in round 1 (F1): liveness by PID + creation time, no age gate | n/a | now an unknown key: refused |
| CLI `--assume-lock-holder-gone` | flag, default off; only for an UNKNOWN holder, never an ALIVE one | `test_unidentifiable_lock_needs_the_explicit_flag` (on) | same test (off: refused, names the command); `test_lock_of_a_live_holder_is_never_broken` (on: still refused) |
| `session_check_timeout_seconds` | finite > 0 | `test_slow_gh_is_bounded_and_the_state_warning_still_shows` (1) | bad value |
| workflow `timeout-minutes: 45`, `--timeout 30` of `assert_public.py` | stated once in ci.yml | n/a (workflow file is the profile) | `assert_public` `--timeout 0` refused |

Retained literals: `SCHEMA_VERSION`, `COMMENT_KEY`, `RUN_URL`, `COMPLETED`, `SUCCESS`, `GH_ENV`, `ACCEPT`, the `--json` field lists and the upper/lower-case visibility values: protocol-bound. `ENSURE_HINT` and the hook's default config path: artifact-bound (repository layout). `OWNER/REPO`, `dummy-test-token`, `FIRST_RUN_ID`: test-only. No `defect` literal found.

### Decisions and deviations (PM to review)

- Checkout and setup-python run before the visibility check: the script lives in the repository and needs Python; every later step depends on `steps.public`.
- On interrupt or any error while our run is unfinished, the restore path cancels that run (by id) before private, as for the wait limit; foreign runs are never cancelled (PM Q3).
- `tools/ci/ruff.toml` is self-contained: `tools/agent-workflow/ruff.toml` extends a root `pyproject.toml` that does not exist.
- The hook reuses `session_context.is_worker` by loading that module; a config problem prints a `check unavailable` line (no output only when `gh` is absent and no state file exists).

### Noticed, not done

- `ruff check` and `ruff format --check` of `tools/agent-workflow` fail locally: `ruff.toml` extends a missing `pyproject.toml` (the CI step will be red until fixed).
- The baseline Windows failures of `tools/agent-workflow/tests` (PM list) were not run in full here; CI runs them on both OSes.
- Actions lockfiles ("supersede SHA pinning") not researched or adopted.
- Push rulesets after a public→private round trip: the docs do not say whether they come back; check after the first window.

## Round 1

Progress (fix round of `T-CI-review-claude.md` F1-F8):
- R1-1: research done (gh repo view/auth status help, git 2.55 `log --all` doc, workflow-syntax/expressions/variables/workflow-commands/contexts pages, CREATE_NEW_PROCESS_GROUP, checkout action.yml). Plan: lock = JSON {pid, created (process creation time via `cli_worker.process_state`, loaded by path, not copied), token}; GONE leftovers taken over at once by rename-to-unique + content verify; ALIVE never broken; UNKNOWN (damaged lock or identity unreadable) needs `--assume-lock-holder-gone`; `stale_lock_seconds` and `--break-stale-lock` removed. F2: `dispatched` flag before dispatch, id stored when parsed, restore falls back to correlation lookup. F3: target bound to `git remote get-url <git_remote>` vs `gh repo view --json url`. F4: `git log --all -1 -- <paths>`. F5: accurate hook line when live read says private. F7: one-shot SIGINT handler from before the public switch; children in a new process group/session.
- R1-2: code, tests, README done; suite, ruff and mutants below. Step 0 unknown 2 ("never judged by PID; `--break-stale-lock` by age") is superseded by F1.

### Round 1 checks (real output)

- `python -B tools/agent-workflow/test_slot.py -- python -m pytest -q -p no:cacheprovider -n 2 --basetemp .tmp/T-CI/basetemp tools/ci/tests` → `183 passed in 36.26s` (absolute `.venv` interpreter; an earlier run showed `test_stale_read_back_is_not_a_failure` timing-flaky under `-n 2` with a 0.2 s poll limit: the test now sets its own 30 s limit, the loop ends on the third read).
- `ruff check --config tools/ci/ruff.toml tools/ci tools/agent-workflow/hooks/ci_visibility.py` → `All checks passed!`; `ruff format --check` (same) → `12 files already formatted`.
- Mutants (`.tmp/T-CI/mutate1.py`, scratch copies, each through `test_slot.py`, `-x`), result file `.tmp/T-CI/mutants-r1.txt`: 9/9 killed.

| # | Mutant (changed line) | Result |
| --- | --- | --- |
| R01 | F1: `if holder == ident.ALIVE` → `if False` (live holder treated as leftover) | killed |
| R02 | F1/F7: `if moved == judged` → `if True` (takeover without content check) | killed |
| R03 | F2: `dispatched` stored as False before dispatch | killed |
| R04 | F2: correlation fallback returns None | killed |
| R05 | F3: remote binding comparison removed | killed |
| R06 | F4: `git log --all` history check removed | killed |
| R07 | F5: accurate private session line removed | killed |
| R08 | F7: second Ctrl-C raises again | killed |
| R09 | F7: release ignores the token | killed |

### Fixes per finding (`tools/ci/gh_ci.py` unless named)

| Finding | Fix | Regression tests (`tools/ci/tests/`) |
| --- | --- | --- |
| F1 (P2) | Lock JSON `{pid, created, token, command, acquired_at}`; `created` = `cli_worker.own_start()`, liveness = `cli_worker.process_state` (module loaded by path, not copied): `holder_state`, `acquire_lock`. GONE (dead PID or reused PID with another creation time) → removed at once, no age gate; ALIVE → refused always ("never broken"); UNKNOWN → refused naming `python tools/ci/gh_ci.py <command> --assume-lock-holder-gone`. `stale_lock_seconds` and `--break-stale-lock` removed (config, validator, README). Hook and every refusal name the exact command. | `test_round1.py::test_crash_leftovers_at_each_phase_end_private_with_ensure_private[after-lock,after-public,after-dispatch,during-wait,during-restore]` (real process killed by PID at a fake hang point, then `ensure-private` → exit 0, private, state and lock gone, own run cancelled where it existed); `test_lock_of_a_dead_pid_with_a_damaged_time_is_cleared_at_once` (reviewer probe shape); `test_gh_ci.py::test_lock_of_a_live_holder_is_never_broken`, `test_unidentifiable_lock_needs_the_explicit_flag`, `test_lock_of_a_reused_pid_is_a_leftover` |
| F2 | `dispatch` writes `dispatched: true` before `gh workflow run` and `run_id` the moment it is parsed or found; `restore` (and `ensure-private`) use `own_run_from_state`: stored id, else one lookup by stored correlation value + head commit (exactly one hit). Log line now "is not identified as this tool's run (no matching run id or correlation value)". | `test_own_run_is_cancelled_when_run_view_fails_after_dispatch` (reviewer probe), `test_own_run_found_by_correlation_when_dispatch_errors_after_creating_it`, `test_ensure_private_finds_dispatched_run_by_correlation` (cancels 1001, never foreign run 7) |
| F3 | `bound_repo`: `git remote get-url <git_remote>` and `gh repo view --json url` reduced by `remote_slug` to (host, owner/name), case-folded; mismatch or unparsable → Refused in preflight, naming `gh repo set-default`. `ensure-private` uses the repository recorded in the state file, else `bound_repo`. | `test_target_must_be_the_repository_of_git_remote[other-repo,other-owner,other-host,unparsable]`, `test_remote_url_forms_bind_to_the_same_repository`, `test_property_remote_slug_forms_agree` (Hypothesis), `test_remote_slug_refuses_non_repository_urls` |
| F4 | Preflight adds read-only `git log --all --format=%H -1 -- <forbidden paths>`. Remaining limit stated in `tools/ci/README.md` (residual risks): no content scan, only refs present locally. | `test_forbidden_path_anywhere_in_history_is_refused` (asserts the exact argv) |
| F5 | `session_warning`: state file + live private → "…left over…, but the repository is private (live read). Run `python tools/ci/gh_ci.py ensure-private` to clear it." No PUBLIC claim. | `test_session_line_is_accurate_when_the_repository_is_private` (reviewer probe) |
| F6 | Research rows R16-R33 below (documented / source-verified); unverified claims kept and marked assumption (R30-R33). No claim deleted. | n/a |
| F7 | `interrupt_guard` installed before the state file and the public switch: first Ctrl-C raises once, later presses are logged and ignored; `restore` also sets SIG_IGN. Children start with `CREATE_NEW_PROCESS_GROUP` (Windows) / `start_new_session` (POSIX), so a console Ctrl-C does not reach a restore call. Takeover race: `_remove_leftover` renames the lock to a unique `.stale` name and unlinks it only if the content equals what was judged; otherwise puts it back with `os.link` (never overwrites); `_create_lock` is a hard link of a fully written temp file (atomic, fails if present). Remaining window, stated precisely: a kill or closed terminal (not Ctrl-C) still skips the restore; recovery is F1. | `test_second_ctrl_c_is_ignored_once_the_first_was_seen`, `test_children_run_outside_the_console_ctrl_c_group`, `test_concurrent_takeover_never_removes_a_fresh_lock`, `test_release_keeps_another_invocations_lock` |
| F8 | Retained literals classified below. | n/a |

### Research evidence added in round 1 (F3, F4, F6, F7)

| # | Claim | Source | Class |
| --- | --- | --- | --- |
| R16 | `run-name` may use the `github` and `inputs` contexts | docs workflow-syntax `run-name` | documented |
| R17 | `shell: bash` on Windows runs Git for Windows bash, `bash --noprofile --norc -eo pipefail {0}` | docs workflow-syntax `jobs.<id>.steps[*].shell` | documented |
| R18 | `permissions: contents: read|write|none` syntax | docs workflow-syntax `permissions` | documented |
| R19 | `success()` implicit; `always()`, `cancelled()`; `!cancelled()` recommended over `always()` | docs expressions, status check functions | documented |
| R20 | `steps.<id>.outcome` ∈ success, failure, cancelled, skipped | docs contexts `steps` | documented |
| R21 | `github.token` authenticates "on behalf of the GitHub App installed on your repository" | docs contexts `github` | documented |
| R22 | `GITHUB_API_URL`, `GITHUB_REPOSITORY` are default variables (`GITHUB_TOKEN` is not one; it is passed via `env`) | docs variables, default environment variables | documented |
| R23 | `::error ...::{message}` creates an error message in the log | docs workflow-commands | documented |
| R24 | checkout `persist-credentials` default `true`, `token` default `${{ github.token }}` | actions/checkout v7.0.1 `action.yml` | source-verified |
| R25 | `gh auth status` exits 1 on an authentication problem (`--json` always 0) | `gh auth status --help` 2.100.0 | source-verified |
| R26 | `gh run view --json` fields include databaseId, displayTitle, headSha, status, conclusion, event | `gh run view --help` 2.100.0 | source-verified |
| R27 | `gh repo view [<repository>]`, `--json` field `url` | `gh repo view --help` 2.100.0 | source-verified |
| R28 | `git remote get-url [--push] [--all] <name>` | git 2.55 `git-remote` doc | source-verified |
| R29 | `git log --all`: "Pretend as if all the refs in refs/, along with HEAD, are listed" | git 2.55 `git-log.html:897` (local doc) | source-verified |
| R29b | `CREATE_NEW_PROCESS_GROUP`: "CTRL+C signals will be disabled for all processes within the new process group" | Microsoft Process Creation Flags | documented |
| R29c | `start_new_session` is a POSIX-only `Popen` argument passed to the child fork/exec (`Lib/subprocess.py:785,1034`, Python 3.12.10); that it calls `setsid()` so the terminal's SIGINT does not reach the child is from the Python docs, not re-read | stdlib source; docs | source-verified (argument) / assumption (setsid effect; not exercised on Linux here, CI runs it) |
| R30 | `timeout-minutes` on a job cancels it after that time; `fail-fast` default true | docs page truncated in research | assumption |
| R31 | setup-python `python-version` accepts `"3.11"` | not re-read in round 1 | assumption |
| R32 | `contents: read` lets the workflow token read `visibility` of `GET /repos/{repo}` | REST page names no permission | assumption (first window confirms) |
| R33 | The `url` of `gh repo view` has the same host/owner/name as the git remote URL for github.com and GHES | form check by tests only | assumption |

### Retained literals (F8)

| Literal | Where | Class |
| --- | --- | --- |
| `LOCK_ATTEMPTS = 3` | `gh_ci.py` | safety-bound (bounds the create/takeover loop against a contending invocation; not a user choice) |
| `DISPATCH_EVENT = "workflow_dispatch"`, `RUN_URL`, `COMPLETED`, `SUCCESS`, `GH_ENV`, `--json` field lists, visibility values | `gh_ci.py` | protocol-bound |
| Exit codes 0/1/2/3/4/5/130 | `gh_ci.py` | artifact-bound (documented CLI contract) |
| `TOOL`, `ENSURE_HINT`, `CLI_WORKER` path, lock temp suffixes `.new`/`.stale` | `gh_ci.py` | artifact-bound (repository layout and file naming) |
| 2 s creation-time tolerance | `cli_worker.process_state` (reused, not changed) | artifact-bound to that module |
| `-n 2`, `--timeout 30`, `timeout-minutes: 45` | `.github/workflows/ci.yml` | configurable: the workflow file is the profile, stated once there |
| Hook registration `timeout: 30` vs `session_check_timeout_seconds` (5) | `settings.example.json` | safety-bound harness cap above the configured live check; harmless |
| `OWNER/REPO`, `FIRST_RUN_ID`, `999_999_999`, hang `seconds` 60 | tests | test-only |

No `defect` literal found.

## Round 2

Fix round of `T-CI-review-claude.md` Retest round 1 (R1-1, P2) plus the PM's wider list, the class sweep and two documented residuals.

| Item | Fix | Tests |
| --- | --- | --- |
| 1. R1-1 | `ci_config.forbidden_paths`: entries are literal root-relative paths (same `contained_path` rule as before for plain entries, now also enforced: earlier any non-empty string passed) or `:(exclude)<path>`; at least one plain path; every exclusion inside the root and under a listed path (git applies an exclusion-only pathspec to every file, R34); other magic (`:(top)`, `:!`), wildcards `*?[`, backslashes and surrounding space refused; empty list refused (the guard cannot be switched off silently: safety-bound). New protocol-bound literals `EXCLUDE_MAGIC`, `PATHSPEC_WILDCARDS`. | `test_ci_config.py::test_bad_value_is_refused` (14 new cases), `test_exclusion_of_a_file_tracked_on_purpose_is_accepted`, `test_property_escaping_exclusions_are_refused` (Hypothesis) |
| 2. Wider list | Shipped: `.secrets` + `:(exclude).secrets/README.md`, `models` + `:(exclude)models/README.md`, `dataset/real_dataset`, `data`, `runs`, `.venv`, `.tmp`. Read-only check (git 2.55.0.windows.3), per path `git ls-files -- <p>` and `git log --all --format= --name-only -- <p>`: `models` → `models/README.md` only (tracked and in history); `dataset/real_dataset`, `data`, `runs`, `.venv`, `.tmp` → nothing; `.secrets` checked by counts only with its exclusion (tracked 0, history 0; no file names printed). No unexpected tracked file, so nothing to stop for. Full list: `git ls-files` 0 lines, `git log --all -1` 0 lines. | `test_real_checkout.py` |
| 3. Class sweep | `tools/ci/tests/test_real_checkout.py`, read-only, through `Tool.git` with the shipped config (same argv as preflight): tracked paths, reachable history, each exclusion still names a tracked file, `git_remote` URL names one repository (URL not printed), shipped ref is a valid branch name, the clean-tree command runs. Skipped with a reason when there is no git, no Git metadata, or the root is not the work-tree top level (a nested copy). Not covered (network): `ls-remote` head equality and the `gh` side of the binding; clean tree and pushed HEAD depend on the moment, so only the command is exercised. | 6 tests, all ran here (none skipped) |
| 4. Residuals | `tools/ci/README.md` residual risks: lock-takeover millisecond window and Ctrl-C just before the restore, each with what the operator sees and `python tools/ci/gh_ci.py ensure-private`. | n/a |

Research: R34 | `:(exclude)` long-form pathspec magic; "After a path matches any non-exclude pathspec, it will be run through all exclude pathspecs (magic signature: ! or its synonym ^). If it matches, the path is ignored. When there is no non-exclude pathspec, the exclusion is applied to the result set as if invoked without any pathspec" | git 2.55 `gitglossary.html` (local doc, pathspec) plus the live read-only runs above | source-verified. N099 updated.

Checks (real output):
- `test_slot.py -- python -m pytest -q -p no:cacheprovider -n 2 -rs --basetemp .tmp/T-CI/basetemp tools/ci/tests` → `205 passed in 38.93s` (before the top-level skip guard was added); after it, in place `tools/ci/tests/test_real_checkout.py` → `6 passed in 0.18s` (none skipped), and the scratch baseline below skips them as intended.
- `ruff check --config tools/ci/ruff.toml tools/ci` → `All checks passed!`; `ruff format --check` → `12 files already formatted`.
- Mutants (`.tmp/T-CI/mutate2.py`, result `.tmp/T-CI/mutants-r2.txt`); unmutated scratch baseline `199 passed, 6 skipped` (real-checkout tests skip in a nested copy, by design):

| # | Mutant | Result |
| --- | --- | --- |
| S01 | shipped list without `:(exclude).secrets/README.md` | killed (in place the real-checkout tests also fail: verified by the reviewer's reproduction) |
| S02 | exclusions skip `contained_path` | survived: equivalent; an exclusion must resolve under a contained listed path, so an escaping one is still refused (by the inclusion rule) |
| S03 | exclusion outside every listed path accepted | killed |
| S04 | other pathspec magic accepted | killed |

- `python tools/ci/gh_ci.py run --dry-run` (last step) → `[gh_ci] refused: the working tree is not clean: commit and push first (nothing was changed)`, exit 2. The remaining refusal is the clean-tree check (other workers' uncommitted `src/`, `pyproject.toml`, `requirements-cpu.txt`, `contracts/` changes and this round's files); it runs before the forbidden-path checks, which `test_real_checkout.py` exercises with the same argv and shipped config: both return nothing, so no refusal comes from them. The remote-head check is not reached (the PM has not pushed).

## Handoff

- **Current status:** round 1 (F1-F8) fixed; `tools/ci/tests` 183 passed, ruff clean; nothing was run against the real repository (no visibility change, no dispatch, no push); live hook settings not re-rendered.
- **What was already done:** host tool, config and validator, in-run visibility check, workflow, SessionStart hook and template entry, tests with a labelled fake, 10 mutants killed (round 0) plus round-1 mutants (see `## Round 1`), notes N099-N101, docs rows; PyYAML 6.0.3 installed into `.venv`. Round 1: process-identity lock with immediate crash recovery, own-run fallback by correlation, remote binding, history guard, accurate session line, Ctrl-C guard and child isolation.
- **What the next agent must do:** PM: run `python tools/agent-workflow/setup_project.py apply` and `claude doctor`; commit and push; then the first real window `python tools/ci/gh_ci.py run --dry-run`, then `run`; after it, check push rulesets and that `assert_public.py` could read visibility with `contents: read`; fix the missing `pyproject.toml` for the agent-workflow ruff config (separate task).
- **What must not be repeated:** relative `.venv/Scripts/python.exe` from Git Bash (use the absolute path); assuming a visibility field in the `github` context; binding a run by "latest".
- **Not run:** the workflow on GitHub (`not_run`: needs the PM window); full `tools/agent-workflow/tests` (`not_run`: worktree rule, CI covers it); mypy on the new files (`not_run`: not in the done check).

## T-CI-2

Step 0 (plan approved by the PM): unknowns: how `tests/profile` and the entry point find `src` (answer: pytest `pythonpath`, mypy `mypy_path`, `PYTHONPATH=src` for `-m`), which line length the agent tooling tree was formatted with (measured), why the two `ruff check tools/ci` invocations disagree (verified). Plan: wire T-005, measure and pin the agent-workflow ruff settings, pin first-party modules in `tools/ci/ruff.toml`, refuse NUL, then run every workflow command locally as written. Finish line: the table below, all lint and test steps green except listed defects of untouched code.

Progress: S1 measured line lengths, fixed both ruff settings, NUL refusal; S2 workflow wired, every step run locally (found and fixed a missing `.tmp/ci` parent for `--basetemp`); S3 docs, table.

### Item results

1. **T-005 wired:** one install step `python -m pip install -r requirements-cpu.txt` (it `-r`-includes `requirements-tooling.txt`); new steps `Tests of tests/profile`, `ruff check src tests`, `ruff format --check src tests`, `python -m mypy`, schema drift `python -B -m curation.profile.export --dir contracts/schemas --check` with step `env: PYTHONPATH: src`, all with `!cancelled() && steps.install.outcome == 'success'`; no install of the project (`pyproject.toml` locates `src` by pytest `pythonpath = ["src"]` and mypy `mypy_path`; `tests/profile/test_canonical_and_cli.py` runs `-m curation.profile` with `PYTHONPATH=src`). Defect found by the class sweep and fixed: `--basetemp .tmp/ci/<x>` fails with `INTERNALERROR> FileNotFoundError` when `.tmp/ci` is missing (fresh checkout): new step `mkdir -p .tmp/ci` before the tests.
2. **Agent tooling ruff settings** (ruff 0.17.4, `ruff format --check --isolated --target-version py311 --line-length N tools/agent-workflow`, files that would change of 82): 79 → 78, 88 → 76, 96 → 70, 98 → 63, 99 → 48, **100 → 8**, 101 → 43, 102 → 56, 104 → 62, 110 → 67, 120 → 70, 130 → 71, 140 → 72. `tools/agent-workflow/ruff.toml` is now self-contained at 100 (no `extend`; root rules E,F,W,I,B,UP minus E501). Reformatted with `ruff format` (formatting only, LF kept): `brief_lint.py`, `cli_worker.py`, `project_config.py`, `run_approval_gate.py`, `setup_project.py` (522 → 818 lines: long collapsed lines split), `tests/test_agy_sanitize.py`, `tests/test_setup_project.py`, `tests/test_standing_rules.py`. The agent-workflow suite after it: the same 2 baseline failures, 3103 passed.
3. **`ruff check tools/ci` disagreement:** PM's guess verified (`ruff config src`, ruff 0.17.4: `src` defaults to the directory of the nearest settings file and its `src`; "If a configuration file is explicitly provided (e.g., via the `--config` command-line flag), the current working directory will be considered the project root"). So by discovery `ci_config`/`gh_ci` are first-party (root `tools/ci`), with `--config` from the project root they are third-party. A `src` value cannot satisfy both; fix: `[lint.isort] known-first-party = ["assert_public", "ci_config", "gh_ci", "conftest", "fake_cli"]` (the tree's own modules, protocol-bound to the file layout); imports re-sorted by `ruff check --fix`. Both invocations: `All checks passed!`. Self-check now uses the workflow's invocation (`ruff check tools/ci`, `ruff format --check tools/ci`).
4. **R2-1:** `contained_path` refuses a NUL character with `ConfigError` (`{key}: contains a NUL character`); tests in `test_bad_value_is_refused` for `forbidden_tracked_paths` (plain and exclusion), `state_file`, `lock_file`.
5. **Known red steps:** listed in the table.

### Workflow steps run locally (done check)

Run by `.tmp/T-CI-2/steps.py`: each `run:` read from `ci.yml`, run from the project root with Git for Windows bash `--noprofile --norc -eo pipefail -c`, the job `env`, the step `env`, `.venv/Scripts` first on PATH (as setup-python + pip on a runner), `TEMP`/`TMP` under `.tmp/T-CI-2/`. Outputs: `.tmp/T-CI-2/steps.txt`, `steps-tests.txt`. Windows 11, Python 3.12.10 (.venv); Linux and Python 3.11 `not_run` (no such interpreter or OS here; CI covers them).

| # | Step | Command | Local result |
| --- | --- | --- | --- |
| 1-2 | checkout, setup-python | `uses:` actions | not runnable locally (runner actions) |
| 3 | Require a public repository | `python tools/ci/assert_public.py --timeout 30` | not run: needs a runner (`GITHUB_API_URL`, `GITHUB_REPOSITORY`, the job token); its tests use a local HTTP server |
| 4 | Install the CPU test profile | `python -m pip install -r requirements-cpu.txt` | ran `… install --dry-run --no-index -r requirements-cpu.txt` (no network, no change): exit 0, all requirements already satisfied |
| 5 | Create the test scratch directory | `mkdir -p .tmp/ci` | exit 0 |
| 6 | Tests of tools/agent-workflow | `python -B tools/agent-workflow/test_slot.py -- python -m pytest -q -p no:cacheprovider -n 2 --basetemp .tmp/ci/agent-workflow tools/agent-workflow/tests` | exit 1: `2 failed, 3103 passed, 4 skipped in 160.05s`: `test_pm_invariants.py::test_read_of_the_result_silences_it_until_it_changes`, `test_setup_project.py::test_apply_binds_a_copy_and_is_idempotent` (the known baseline, code not touched by this task; a later task) |
| 7 | Tests of tools/ci | same with `--basetemp .tmp/ci/ci tools/ci/tests` | exit 0 after the test fix: `210 passed in 36.64s` (first run `1 failed`: `test_tests_run_through_the_slot_limiter` pinned two pytest steps; now checks the three trees, distinct basetemps under `.tmp/ci/`, and the `mkdir` step first) |
| 8 | Tests of tests/profile | same with `--basetemp .tmp/ci/profile tests/profile` | exit 0: `611 passed, 1 skipped in 46.51s` |
| 9 | ruff check src tests | `ruff check src tests` | `All checks passed!` |
| 10 | ruff format --check src tests | `ruff format --check src tests` | `27 files already formatted` |
| 11 | mypy | `python -m mypy` | `Success: no issues found in 27 source files` |
| 12 | Schema drift | `python -B -m curation.profile.export --dir contracts/schemas --check` (`PYTHONPATH=src`) | exit 0, no output |
| 13 | ruff check tools/agent-workflow | `ruff check tools/agent-workflow` | `All checks passed!` |
| 14 | ruff format --check tools/agent-workflow | `ruff format --check tools/agent-workflow` | `82 files already formatted` |
| 15 | ruff check tools/ci | `ruff check tools/ci` | `All checks passed!` |
| 16 | ruff format --check tools/ci | `ruff format --check tools/ci` | `12 files already formatted` |
| 17 | Decision applied markers | `python -B -I tools/agent-workflow/decisions_applied.py check` | exit 0: `rows from 1: 92; applied 91; pending 1 (91); bad 0` |
| 18 | Settings and docs drift | `python -B -I tools/agent-workflow/settings_drift.py` | exit 0: `0 drift(s)` |
| 19 | Line endings | `python -B -I tools/agent-workflow/eol_check.py` | exit 0: `eol_check: clean` |
| 20 | Unique note and decision ids | `python -B -I tools/agent-workflow/doc_id_unique.py` | exit 0: `0 duplicate id(s)` |

Local deviation, steps 6-8 only: the inner `python` after `test_slot.py --` was given as the absolute `.venv/Scripts/python.exe`. As written it resolved to the base `Python312\python.exe` (`No module named pytest`): `test_slot.py` uses `subprocess.call(command)`, and on Windows the `.venv` `python.exe` launcher starts the base interpreter, whose directory `CreateProcess` searches before `PATH` (Microsoft `CreateProcess` search order: documented; the launcher behaviour: experiment here). On a runner `python` is setup-python's real interpreter, the one pip installed into, so the line stays as written there (assumption until the first window).

Configuration audit: no user value added. New retained literals: `known-first-party` module names (artifact-bound: this tree's file names), `line-length = 100` (artifact-bound: the measured width the tree is formatted with), `.tmp/ci` (artifact-bound: the workflow's scratch root, stated once), the NUL check (safety-bound: no path may contain NUL).

Noticed, not done:
- `pyproject.toml` line 2 still says `tools/agent-workflow/ruff.toml extends this file`; it no longer does (T-005 owns the file).
- `test_slot.py` resolves its command through `CreateProcess` on Windows, so `-- python …` under a `.venv` launcher picks the base interpreter; passing `sys.executable` or resolving with `shutil.which` would fix local runs (tooling task).
- The 2 baseline failures of `tools/agent-workflow/tests` stay red in CI until their task.

Handoff (T-CI-2): **Current status:** done check met; nothing run on GitHub, no Git writes. **What was already done:** items 1-5, table above. **What the next agent must do:** PM: commit; the first window will show Linux and Python 3.11 results and steps 3-4 for real. **What must not be repeated:** self-checks with `--config` while the workflow uses discovery; a `--basetemp` whose parent may be missing.

## AUTO PROGRESS 2026-11-11T01:14:37+07:00 (PreCompact, trigger=auto)
Written by the worker's PreCompact hook (mechanical); the sections above stay authoritative.
- git status (D:\Project_github\image-curation-pipeline):
  - `## main...origin/main [ahead 12]`
  - `M tasks/STATUS.md`
  - `M tasks/active/T-005-profile-schema-loader.md`
  - `M tasks/active/T-CI-github-actions.md`
  - `M tools/ci/ci_config.json`
  - `M tools/ci/ci_config.py`
  - `M tools/ci/gh_ci.py`
  - `M tools/ci/tests/conftest.py`
  - `M tools/ci/tests/fake_cli.py`
  - `M tools/ci/tests/test_ci_config.py`
  - `M tools/ci/tests/test_gh_ci.py`
  - `?? tools/ci/tests/test_round1.py`
- last changed files: `D:\Project_github\image-curation-pipeline\tools\ci\tests\fake_cli.py`; `D:\Project_github\image-curation-pipeline\tools\ci\tests\test_round1.py`; `D:\Project_github\image-curation-pipeline\tools\ci\tests\test_gh_ci.py`; `D:\Project_github\image-curation-pipeline\tools\ci\gh_ci.py`; `D:\Project_github\image-curation-pipeline\tools\ci\tests\test_ci_config.py`; `D:\Project_github\image-curation-pipeline\tools\ci\tests\conftest.py`; `D:\Project_github\image-curation-pipeline\tools\ci\ci_config.json`; `D:\Project_github\image-curation-pipeline\tools\ci\ci_config.py`; `D:\Project_github\image-curation-pipeline\tasks\active\T-CI-github-actions.md`; `D:\Project_github\image-curation-pipeline\tools\agent-workflow\tests\test_guard_settings.py`
- last assistant text: Now the tests: replace the two lock tests and add the round-1 tests (crash leftovers per phase, live holder, F2, F3, F4, F5, F7). First the reviewer's probes.
