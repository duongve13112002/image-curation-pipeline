# tools/ci: CI inside a public-visibility window

GitHub Actions CI ([.github/workflows/ci.yml](../../.github/workflows/ci.yml)) runs on `ubuntu-latest` and `windows-latest` (decision 76). The repository stays private and is public **only while a run is in progress**, then private again, green or red (decision 75). The PM runs the window from the dev machine with the logged-in `gh` (decision 80); no token secret is created. Only `workflow_dispatch` starts the workflow, so no push or pull request can start a run. **Deployment:** nothing in this repository can be deployed yet, so there is no CD job.

| File | Role |
| --- | --- |
| `gh_ci.py` | Host tool: `run`, `ensure-private`, `status`, `--dry-run`, `--assume-lock-holder-gone` (standard library, Windows and Linux) |
| `ci_config.json`, `ci_config.py` | Every setting, all required, unknown keys refused, paths kept inside the project root |
| `assert_public.py` | First check of each job: REST `GET /repos/{GITHUB_REPOSITORY}` with the automatic token; fails unless `visibility` is `public` |
| `tests/` | Tests; `tests/fake_cli.py` is the labelled fake `gh`/`git` |
| `ruff.toml` | Lint settings of this tree, self-contained; first-party modules named explicitly so `ruff check tools/ci` (discovery, as the workflow and the self-check run it) and `ruff check --config tools/ci/ruff.toml tools/ci` agree |

## Use

Before public opening, `run` checks the configured platform gitleaks binary's path, SHA-256 and version, enumerates remote heads and tags, requires their objects locally, and scans their reachable history with built-in rules. Missing pins or objects, scan failures, malformed reports and findings refuse the window. Findings identify only file, commit and rule; temporary reports are removed. Windows is pinned to 8.30.1; Linux remains `pin_required`. `ensure-private` never requires a scan. See [N184](../../docs/note/N184-gitleaks-8-30-1.md).

The scan refuses shallow or grafted history, disables Git replacement objects and removes environment overrides that redirect Git history. Scanner-only settings are validated for `run`; private recovery does not depend on them.

The configured `gitleaks_ignore_path` contains only reviewed exact fingerprints, each immediately preceded by a reason comment, and `gitleaks_ignore_sha256` pins its bytes. To add an entry, the PM reviews the finding at its commit, adds its fingerprint and reason, updates the SHA-256 pin and commits the change. A real secret must never be accepted: revoke it and tell the user. The tool refuses a root `.gitleaksignore`, invalid entries, missing reasons, a missing file or a changed hash.

```
python tools/ci/gh_ci.py run --dry-run     # read-only preflight, then the commands it would run
python tools/ci/gh_ci.py run               # the window: exits with the run's result
python tools/ci/gh_ci.py ensure-private    # after a crash, power loss or network outage
python tools/ci/gh_ci.py status            # read-only report
```

`run` checks the clean checkout, pushed head, forbidden paths and history, authentication, repository binding and absence of unfinished runs. It records state, switches public with read-back, dispatches with a correlation value and binds the run. At `run_wait_timeout_seconds` it cancels the owned run and waits up to `cancel_wait_timeout_seconds`. Recovery identifies the owned run by stored id or correlation and commit, and confirms completion before switching private with read-back and clearing state. Other runs are reported, never cancelled. `ensure-private` uses the same recovery rules.

Run-view errors are retried up to `run_view_retry_limit` attempts, with `poll_interval_seconds` between attempts. Exhaustion leaves visibility unchanged and retains state without cancelling. A successful correlation lookup that stays empty through `run_appearance_timeout_seconds` records no run and restores private. Failed or ambiguous lookup retains state. If state is corrupt, recovery checks unfinished runs and restores only if none are found; it never cancels without an identity. When already private, recovery checks the owned run without cancelling: it clears state only after completion and retains it when the run is active or unknown. When a private repository's state records no run (`no_run`) or a lookup by the stored correlation value returns without error and finds nothing, the state is cleared with exit 5, as on the public path; a state with neither run id nor correlation value is kept (exit 3). A completed run is followed by the private switch and visibility read-back. `diagnostic_limit` bounds command diagnostics in characters.

**Ctrl-C:** from before the public switch the first Ctrl-C ends the wait and every later one is ignored, so a second press cannot abort the restore; `gh` and `git` children run in their own process group (Windows `CREATE_NEW_PROCESS_GROUP`, POSIX `start_new_session`), so the console's Ctrl-C does not kill a restore call. A closed terminal, kill or power loss still skips the restore: see residual risks.

**Lock:** created atomically (a hard link of a fully written file), it records the holder's PID, process creation time (`tools/agent-workflow/cli_worker.py`: `GetProcessTimes` on Windows, `/proc` start time on Linux), a token and the command. A lock whose PID is gone, or is reused by a process created at another time, is a crash leftover and is removed at once. A live holder's lock is never removed. When liveness cannot be established (damaged lock, identity unreadable) the tool refuses and names the one flag that overrides: `python tools/ci/gh_ci.py <command> --assume-lock-holder-gone`. A takeover moves the lock aside under a unique name and removes it only if it is still the content it judged, so two concurrent takeovers never remove a fresh lock. Release removes the lock only while its token is the invocation's own.

Exit codes: 0 green; 1 run finished, not successful; 2 refused, nothing changed; **3 restore failed, the repository may still be public: run `ensure-private` or switch by hand**; 4 run hit the wait limit and was cancelled; 5 other error (switch, dispatch, run not found, commit mismatch); 130 interrupted.

The SessionStart hook `tools/agent-workflow/hooks/ci_visibility.py` warns when the state file exists or when the repository is public with no unfinished run, naming `python tools/ci/gh_ci.py ensure-private`. It always exits 0 and its live check is bounded by `session_check_timeout_seconds`. Recovery retains a corrupt state file for investigation.

## Configuration (`ci_config.json`)

`gh_command`, `git_command` (argument lists), `git_remote`, `workflow_file` (name in `.github/workflows`), `ref` (`null` = `git.integration_branch` of `.agents/project.json`), `correlation_input` (must match the workflow input), `forbidden_tracked_paths` (literal root-relative paths that must never be published, here every local-only tree: `.secrets`, `models`, `dataset/real_dataset`, `data`, `runs`, `.venv`, `.tmp`; a file tracked on purpose is listed as `:(exclude)<path>` under one of them, here `.secrets/README.md` and `models/README.md`; at least one plain path, every entry inside the root, no other pathspec magic or wildcard), `command_timeout_seconds` (each child call), `poll_interval_seconds`, `run_appearance_timeout_seconds`, `run_wait_timeout_seconds` (keep it above the workflow's `timeout-minutes`), `cancel_wait_timeout_seconds`, `visibility_poll_interval_seconds`, `visibility_poll_timeout_seconds`, `restore_retries`, `restore_backoff_seconds`, `run_list_limit`, `state_file`, `lock_file`, `session_check_timeout_seconds`. The repository is never typed: `gh repo view` derives it from the checkout and it must match the URL of `git_remote`.

## What each switch does (documented, [N100](../../docs/note/N100-repository-visibility-consequences.md), https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/managing-repository-settings/setting-repository-visibility)

- **To public:** the code and the whole Git history can be read by everyone; Actions history and logs are public; anyone can fork; stars and watchers are erased; all push rulesets are disabled (the page does not say they return: check them after the first window).
- **To private:** forks made while public **stay public** and are detached, so the return to private does not undo a fork; stars and watchers are erased; code scanning becomes unavailable without Code Security; a GitHub Pages site is unpublished on GitHub Free.

## Residual risks (accepted, not mitigated by code)

- Remote refs outside heads and tags (such as GitHub `refs/pull`, which the PM states contain no local commits of ours) are unscanned; a local attacker able to swap `.tmp/tools` between hashing and execution already controls the machine.

- **Forks and copies made during the window** stay outside the owner's control. Forking can be turned off only for private repositories owned by an organization (documented, [N100](../../docs/note/N100-repository-visibility-consequences.md)); no documented setting stops forks of this user-owned public repository.
- **Kill, power loss or network outage during a window:** no watchdog daemon or scheduled task exists (no detached or system-level process is allowed). Recovery is the state file, the SessionStart warning and `ensure-private`, which works at once after a crash (the dead holder's lock is recognised by PID and creation time; no PID probe by signal, since `os.kill` terminates on Windows).
- **Lock takeover window (milliseconds):** between moving a dead holder's lock aside and putting back a lock that changed meanwhile, a third invocation can create its own lock, so two holders can coexist briefly; the operator sees two invocations start, and the second `run` is still refused by the preflight's "a run is queued or in progress" check. If both reach the public switch anyway, run `python tools/ci/gh_ci.py ensure-private` after they end.
- **Ctrl-C a few bytecodes before the restore starts:** a first Ctrl-C landing between the end of the wait and the first line of the restore aborts the restore; the operator sees a traceback with exit 130 and the state file left in place (the SessionStart hook warns). Recovery: `python tools/ci/gh_ci.py ensure-private`.
- **Secrets in history:** gitleaks detects only what its built-in rules recognize; unknown secrets can still be published. Remote objects that have not been fetched cause refusal.
- **Token permission:** assumed that `contents: read` lets the workflow token read the repository's `visibility` (the REST page names no permission); confirmed only by the first run.
