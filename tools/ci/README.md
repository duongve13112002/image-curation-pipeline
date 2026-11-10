# tools/ci: CI inside a public-visibility window

GitHub Actions CI ([.github/workflows/ci.yml](../../.github/workflows/ci.yml)) runs on `ubuntu-latest` and `windows-latest` (decision 76). The repository stays private and is public **only while a run is in progress**, then private again, green or red (decision 75). The PM runs the window from the dev machine with the logged-in `gh` (decision 80); no token secret is created. Only `workflow_dispatch` starts the workflow, so no push or pull request can start a run. **Deployment:** nothing in this repository can be deployed yet, so there is no CD job.

| File | Role |
| --- | --- |
| `gh_ci.py` | Host tool: `run`, `ensure-private`, `status`, `--dry-run`, `--break-stale-lock` (standard library, Windows and Linux) |
| `ci_config.json`, `ci_config.py` | Every setting, all required, unknown keys refused, paths kept inside the project root |
| `assert_public.py` | First check of each job: REST `GET /repos/{GITHUB_REPOSITORY}` with the automatic token; fails unless `visibility` is `public` |
| `tests/` | Tests; `tests/fake_cli.py` is the labelled fake `gh`/`git` |
| `ruff.toml` | Lint settings of this tree |

## Use

```
python tools/ci/gh_ci.py run --dry-run     # read-only preflight, then the commands it would run
python tools/ci/gh_ci.py run               # the window: exits with the run's result
python tools/ci/gh_ci.py ensure-private    # after a crash, power loss or network outage
python tools/ci/gh_ci.py status            # read-only report
```

`run`: (1) preflight, all read-only, any failure refuses and changes nothing: clean tree, `HEAD` equals the remote head of the ref (`git ls-remote`), nothing under `forbidden_tracked_paths` is tracked, `gh auth status` passes, no workflow run is queued or in progress; (2) lock and state file `.tmp/pm-state/ci-visibility.json`; (3) public, read back until the API shows it (a stale read is not a failure); (4) dispatch with a fresh correlation value and bind the run by the returned id (else by correlation value and commit); (5) wait; at `run_wait_timeout_seconds` cancel exactly that run and wait up to `cancel_wait_timeout_seconds`; (6) always: report unfinished runs of others (never cancelled), switch to private with `restore_retries`, read back, and only then delete the state file. Ctrl-C during the wait cancels the tool's own run and still restores private.

Exit codes: 0 green; 1 run finished, not successful; 2 refused, nothing changed; **3 restore failed, the repository may still be public: run `ensure-private` or switch by hand**; 4 run hit the wait limit and was cancelled; 5 other error (switch, dispatch, run not found, commit mismatch); 130 interrupted.

The SessionStart hook `tools/agent-workflow/hooks/ci_visibility.py` warns when the state file exists (no network needed) or when the repository is public with no unfinished run, naming `ensure-private`. It always exits 0 and its live check is bounded by `session_check_timeout_seconds`.

## Configuration (`ci_config.json`)

`gh_command`, `git_command` (argument lists), `git_remote`, `workflow_file` (name in `.github/workflows`), `ref` (`null` = `git.integration_branch` of `.agents/project.json`), `correlation_input` (must match the workflow input), `forbidden_tracked_paths`, `command_timeout_seconds` (each child call), `poll_interval_seconds`, `run_appearance_timeout_seconds`, `run_wait_timeout_seconds` (keep it above the workflow's `timeout-minutes`), `cancel_wait_timeout_seconds`, `visibility_poll_interval_seconds`, `visibility_poll_timeout_seconds`, `restore_retries`, `restore_backoff_seconds`, `run_list_limit`, `state_file`, `lock_file`, `stale_lock_seconds`, `session_check_timeout_seconds`. The repository is never typed: `gh repo view` derives it from the checkout.

## What each switch does (documented, [N100](../../docs/note/N100-repository-visibility-consequences.md), https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/managing-repository-settings/setting-repository-visibility)

- **To public:** the code and the whole Git history can be read by everyone; Actions history and logs are public; anyone can fork; stars and watchers are erased; all push rulesets are disabled (the page does not say they return: check them after the first window).
- **To private:** forks made while public **stay public** and are detached, so the return to private does not undo a fork; stars and watchers are erased; code scanning becomes unavailable without Code Security; a GitHub Pages site is unpublished on GitHub Free.

## Residual risks (accepted, not mitigated by code)

- **Forks and copies made during the window** stay outside the owner's control. Forking can be turned off only for private repositories owned by an organization (documented, [N100](../../docs/note/N100-repository-visibility-consequences.md)); no documented setting stops forks of this user-owned public repository.
- **Kill, power loss or network outage during a window:** no watchdog daemon or scheduled task exists (no detached or system-level process is allowed). Recovery is the state file, the SessionStart warning and `ensure-private`. The lock is never broken by a PID probe (on Windows `os.kill` terminates); `--break-stale-lock` removes it only when older than `stale_lock_seconds`.
- **Secrets in history:** the preflight refuses tracked files under `forbidden_tracked_paths` but does not scan content; a secret committed elsewhere would be published.
- **Token permission:** assumed that `contents: read` lets the workflow token read the repository's `visibility` (the REST page names no permission); confirmed only by the first run.
