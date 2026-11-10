# T-CI review (second reviewer, Claude family)

Kind: review
R-IDs: R-040
Task file: tasks/active/T-CI-review-claude.md
Test sets: not applicable: PM tooling and a workflow file, no pipeline configuration keys, evidence hashes or importers exist yet

## Brief header

- **Goal:** one independent high-risk review of commit `eb4bb9d` ("Add GitHub Actions CI and the PM-run visibility toggle"), which you did not write: find every path that could leave the repository public, start a run while it is private, or act on a run or repository the tool does not own.
- **Done check:** a findings list in this file under `## Review`, each with severity P0 to P3, file and line, a reproduction (a test you ran or the exact code path), observed versus expected and a minimal fix, then one line `PASS` or `FAIL` (FAIL only for a proven P0 to P2).
- **Scope (read):** `git show eb4bb9d` and the files it adds or changes: `.github/workflows/ci.yml`, `tools/ci/` (all), `tools/agent-workflow/hooks/ci_visibility.py`, `tools/agent-workflow/settings.example.json`, `tools/agent-workflow/tests/test_guard_settings.py`, `requirements-tooling.txt`, `docs/note/N099-github-actions-ci.md`, `docs/note/N100-repository-visibility-consequences.md`, `docs/note/N101-claude-code-sessionstart-output.md`, `tools/ci/README.md`, and the implementer's task file `tasks/active/T-CI-github-actions.md` (brief, Step 0, research evidence, configuration audit). You may write only this task file and probe tests under `.tmp/T-CI-review/`.
- **Out of scope:** fixing anything; style-only remarks; the existing failures of `tools/agent-workflow/tests`; any call that changes the real GitHub repository (never run the host tool against the real `gh`; never run a state-changing `gh` subcommand; reading `gh ... --help` is allowed); Git writes.
- **Output:** a reply under 15 lines (verdict, count of findings by severity, the three most severe in one line each); details in this file.
- **Step budget:** about 45 tool calls; past it, stop and report.
- **Run limit:** 60 minutes; no GPU, no paid calls, no network except `gh ... --help`.
- **Trivial:** no.

## What to check (in this order)

1. **Research evidence first:** every `gh` flag, REST field, Actions context field, runner label and pinned action reference used in the code has a row in the task file's `Research evidence`; an unbacked external claim is a finding.
2. **Ends private:** walk every exit path of the host tool after the public switch (exception, KeyboardInterrupt, dispatch failure, run never appears, wait limit, restore failure on every retry, another run still in progress, lock held by a second invocation). For each: is the repository private at exit, or is the failure loud with the state file kept? Add up to 3 mutations or probe tests of your own with the labelled fake `gh` under `.tmp/T-CI-review/`.
3. **Ownership:** the tool cancels or waits only for the run it dispatched, identified by a returned id or its own correlation value, never by "latest"; the repository comes from `gh`, never from a literal; nothing in source, tests or documentation names the real user, repository or a token.
4. **Workflow:** exactly one trigger (manual dispatch); read-only `permissions`; the visibility check fails closed (a failed or unreadable API answer must fail the job, not pass it); every check step runs even when an earlier one failed; both runners; pinned references match the research rows.
5. **Configuration audit:** every operational value is in the JSON configuration with validation, an override test and a refusal test; no source constant caps or replaces one; classify every retained literal you find (`configurable`, `protocol-bound`, `safety-bound`, `test-only`, `defect`).
6. **Session hook:** it warns when the state file exists even without `gh`; it never blocks or delays the session beyond its configured timeout; it prints nothing misleading when the repository is private.
7. **Lifecycle and platforms:** every subprocess has a timeout and is waited for; no shell strings; Windows and Linux paths; no detached process.
8. **Tests:** real code paths, not success-shaped mocks; the fake `gh` is labelled; hypothesis tests of the configuration validator use the derandomized profile.

## Task brief

- **Task name:** T-CI review, second reviewer.
- **Responsible role:** reviewer (read-only; Step 0 at the top of `## Review`, then continue).
- **Task difficulty and assigned model:** high-risk review; Claude Code CLI worker, Sonnet 5.5 (fresh session; the implementer was a different session and model).
- **Reasoning effort and reason:** high; repository visibility and authorization.
- **Preloaded skills:** `config-audit`, `handoff-report`.
- **Current status:** the change is committed locally as `eb4bb9d`, not pushed; nothing was run against the real repository. The implementer reports 162 passing tests in `tools/ci/tests` and 10 killed mutants.
- **What was already done:** a pre-mortem by Gemini (merged into the build); a parallel review by Gemini 3.8 Flash runs at the same time (you do not see it).
- **Expected output:** see the brief header.
- **Constraints and security cautions:** never read `.secrets/`; run tests only through `tools/agent-workflow/test_slot.py` with the project `.venv` interpreter (use its absolute path from Git Bash); scratch only under `.tmp/T-CI-review/`; remove it before the report except small cited files.
- **What must not be repeated:** rerunning the implementer's whole suite (run only your probes and the tests of the lines you question); unproven or style-only findings.
- **Ignored evidence paths:** `.tmp/T-CI/` (the implementer's fake-`gh` transcripts and test output, Git-ignored).

### Research required before code

None: a review; external claims are checked against the implementer's `Research evidence` table and, where a row is missing, against `gh ... --help`.

### Configuration impact

None: read-only review.

## Review

### Step 0 (read-only reviewer)

Unknowns: whether the real `gh` resolves the repository like `git_remote` does (cannot be probed: no real `gh` calls); the live GitHub behaviour of `contents: read` on `GET /repos` (the implementer's own assumption). Plan: read the commit, check research rows against `gh --help`, walk every exit path of `run`/`ensure-private`, probe with the labelled fake `gh`. Finish line: findings list and one PASS/FAIL line.

Probes: `.tmp/T-CI-review/p/test_probe.py` (labelled; uses a scratch copy of the implementer's labelled fake; run through `test_slot.py`, 4 probes, all behave as described below). Verified from `gh` 2.100.0 `--help`: `run list` flags `--workflow --event --commit --limit` and JSON fields `databaseId, displayTitle, headSha, status, workflowName`; `workflow run --ref/-f` and "URL returned if available"; `auth status` exits 1 on auth problems.

### Findings (most severe first)

**F1 · P2 · `tools/ci/gh_ci.py:222-246` (`acquire_lock`), `:559` (`main`), `:471` (`ensure_private`): after a crash the recovery command is refused for up to `stale_lock_seconds`, so the repository stays public.**
- Reproduction (probe `test_probe_ensure_private_blocked_by_fresh_lock_after_crash` and `..._break_stale_flag_does_not_help...`): state file `phase: running` + a fresh `ci-visibility.lock` (what a killed process, closed terminal or power loss leaves) + fake repo `PUBLIC`. `gh_ci.py ensure-private` exits 2 `refused: another gh_ci invocation holds ci-visibility.lock (0 s old)`, no `repo edit` is issued; `--break-stale-lock` is refused too (younger than `stale_lock_seconds`, shipped value 7200).
- Observed: the documented recovery path (hook line: "Run `ensure-private`") cannot restore private for up to 2 hours after the most likely failure modes (the very ones `ensure-private` exists for). Expected: recovery works right after a crash. No test covers "crash leftovers + ensure-private" (the lock tests only use an empty lock file with `run`).
- Minimal fix: `ensure-private` must not be gated by lock age: either an explicit `--force-unlock` (operator asserts no tool is running) that ignores age, or a PID/start-time liveness probe stored in the lock (Windows: `OpenProcess` via `ctypes`; Linux: `os.kill(pid, 0)`); name the flag in the hook and refusal messages; add the probe above as a test.

**F2 · P3 · `gh_ci.py:446-447` and `:468`, `:372-380`: a run dispatched by this invocation is left uncancelled when a step fails before `run_id` is assigned.**
- Reproduction (probe `test_probe_orphan_run_when_run_view_fails_right_after_dispatch`): dispatch succeeds (run 1001 returned), the follow-up `run view` inside `dispatch()` times out → `CommandError` → `run_id` stays `None` → `restore(repo, None, ...)`. Result: exit 5, repository private (good), run 1001 still `queued`, no `run cancel`; the log then says "run 1001 ... was not dispatched by this invocation: not cancelled". The same happens on "run never appears" (`find_run` raises, the run exists but is hidden). A late run then executes on the private repository (assert step fails it fast, but a job already past that step would burn private-minutes up to 45 min x 4 jobs).
- Expected: the tool's own run is cancelled by id (the id is known right after the URL is parsed) or by its correlation value. Minimal fix: store `run_id` in `state`/`self` as soon as `RUN_URL` matches (before `run_view`), and in `restore` fall back to a correlation-value lookup for the run when no id is known; fix the misleading log line.

**F3 · P3 (PLAUSIBLE, not probed) · `gh_ci.py:141,271`: the repository is whatever `gh repo view` (no argument) resolves, never tied to `git_remote`.**
- Preflight compares `HEAD` with `git ls-remote <git_remote>`, but the visibility switch targets `gh`'s default repository (`gh repo set-default`, or the parent/other remote when a checkout has several). With a second remote or a set-default pointing elsewhere, the tool would make a different repository public. Fake `gh` cannot model this. Minimal fix: derive the target from `git remote get-url <git_remote>` (or require `gh repo view <that url>` to return the same `nameWithOwner`) and refuse on mismatch.

**F4 · P3 · `gh_ci.py:263-266`: the secret guard looks only at currently tracked paths.**
- `git ls-files -- .secrets` does not see history, other branches or tags, all of which become public. Checked now: `git log --all -- .secrets` is empty, so no present exposure; the limit is stated in the implementer's Step 0 but not in `tools/ci/README.md`. Minimal fix: use `git log --all --oneline -1 -- <paths>` in addition (read-only), or state the limit in the README.

**F5 · P3 · `tools/agent-workflow/hooks/ci_visibility.py` / `gh_ci.py:517-521`: the state-file warning is printed even when the live read shows private.**
- Probe `test_probe_hook_warns_public_when_repo_is_already_private`: state present + repo `PRIVATE` → "the repository may be PUBLIC". Misleading after a hand fix or a crash between the private read-back and `clear_state`. Minimal fix: when the live read succeeds and says private, print "state file left over; repository is private; run `ensure-private` to clear it".

**F6 · P3 · `.github/workflows/ci.yml` and `tools/ci/assert_public.py`: external claims without a `Research evidence` row.**
- No row for: `run-name` accepting the `inputs` context; `!cancelled()` and `steps.<id>.outcome`; `timeout-minutes`, `fail-fast`; checkout `persist-credentials`; setup-python `python-version`; `GITHUB_API_URL` and `GITHUB_REPOSITORY` default variables; `github.token`; the `::error::` command; `shell: bash` on `windows-latest`; `gh auth status` exit code; `workflowName` and the `run view --json` field list (R5 says only "JSON fields"; I confirmed `workflowName` and the `run list` fields from `--help`, not the `run view` ones). N099 itself marks the `contents: read` sufficiency for `GET /repos` as an assumption until the first run. Fix: add rows (class `documented`) or mark them assumptions.

**F7 · P3 · narrow races, code path only (not probed):**
- `gh_ci.py:461-468,355`: SIGINT is ignored only once `restore()` has started; a second Ctrl-C while the `except KeyboardInterrupt` handler runs (before `signal.signal`) aborts `restore` with a traceback, leaving the repository public with the state file kept (loud, recoverable only through F1's path). On Windows the console Ctrl-C also reaches the child `gh`, so repeated presses burn restore attempts. Fix: install the ignore before the `try` of `run()`'s `finally`, or at the start of `run()` after the switch.
- `gh_ci.py:225-237`: two `--break-stale-lock` invocations can each unlink the other's fresh lock (age read, then unlink). Fix: rename the stale lock to a unique name and unlink that.

**F8 · P3 · configuration audit gaps (no `defect` found):** retained literals not classified in the implementer's list: `range(2)` lock retry (`gh_ci.py:225`, safety-bound), `"workflow_dispatch"` event filter (`:305`, protocol-bound), the exit-code values (artifact-bound), `-n 2`, `--timeout 30`, `timeout-minutes: 45` are listed. The session-check timeout has no tie to the hook's registered `timeout: 30` (a configured value above 30 is cut by the harness; harmless).

Checked and sound (no finding): single `workflow_dispatch` trigger and `contents: read` (test + file); `assert_public.py` fails closed (HTTP error, URL error, timeout, bad JSON, missing field, any non-`public`; an uncaught exception also exits 1); every check step has `!cancelled()` plus `steps.public/install.outcome`, so one failure never hides the others; both runners x two Pythons, `fail-fast: false`; the SHAs and runner labels match R8-R10 (not re-fetched: no network allowed); runs are bound by returned id then `nonce + headSha`, never "latest", foreign runs never cancelled; no real user, repository, token or e-mail in the added source, tests or docs (grep clean); every child call has a timeout and an argument list (no shell strings); no detached process; hypothesis uses the derandomized `ci` profile; the hook warns from the state file without `gh`, exits 0 on every path and is bounded by `session_check_timeout_seconds`; ends private on: public switch fails, read-back never flips, dispatch fails, run fails, wait limit, cancel never finishes, KeyboardInterrupt in the wait, another run in progress, retries exhausted (exit 3, state kept) per the implementer's tests and my reading.

Counts: P0 0, P1 0, P2 1, P3 7 (F2-F8). Mutations: 0 added (3 probes used instead); `not_run`: real `gh`, the workflow on GitHub.

PASS/FAIL: **FAIL** (F1, proven P2: after a crash the tool's own recovery command is refused for up to `stale_lock_seconds`).

## Retest round 1 (delta `eb4bb9d..dea5fc8`, `tools/ci` + N099)

Probes: `.tmp/T-CI-review/p/test_probe.py` (labelled; scratch copy of the new labelled fake; through `test_slot.py`): **21 passed**. Own mutants: 0 (probes used instead). Linux paths (`/proc`, `start_new_session`) and a real `gh`: `not_run` (Windows dev machine only).

**Correction of my round-0 F4 text:** I wrote that `git log --all -- .secrets` was empty. That was a misreading: it prints one commit, and `git ls-files -- .secrets` prints one tracked file (`.secrets/README.md`, the `.gitignore` exception `!.secrets/README.md`). Counts only were read; no file was opened.

### New finding

**R1-1 · P2 · `tools/ci/ci_config.json` (`forbidden_tracked_paths: [".secrets"]`) with `gh_ci.py:442` and `:445`: the shipped configuration makes every real preflight (and `--dry-run`) refuse on this repository.**
- Reproduction (read-only, counts): `git ls-files -- .secrets` → 1 line; `git log --all --format=%H -- .secrets` → 1 commit. Both checks then raise `Refused` ("tracked files under forbidden_tracked_paths…" first, line 443), exit 2, nothing changed. The tracked file is the intended `.secrets/README.md`, not a secret. The pre-existing `ls-files` check had the same flaw (I missed it in round 0); round 1's history check adds a second refusal.
- Observed: the host tool cannot run its first real window as shipped. Expected: preflight passes on the clean repository. All tests use the fake git, so none shows it.
- Minimal fix (config only, verified by me): `"forbidden_tracked_paths": [".secrets", ":(exclude).secrets/README.md"]` → `git ls-files` and `git log --all` both return 0 on this checkout (the validator accepts any non-empty string). Add one test that runs the two git commands of the shipped config against the real checkout (read-only) and expects empty output.

### F1-F8 verification

| # | Result | Evidence |
| --- | --- | --- |
| F1 | **fixed at the root** | Lock holds pid + creation time + token; `process_state` from `cli_worker` (loaded by path). Probes: dead holder at every phase (`switching-public`, `public`, `running` with and without `run_id`, `restoring`, `restore-failed`) → `ensure-private` exits 0, visibility private, state file and lock removed (6 passed); live holder (this process) → exit 2 with and without `--assume-lock-holder-gone`, no `repo edit`, lock kept; reused PID (own PID, creation time -5000 s) → treated as gone, exit 0; damaged lock → exit 2 and the message prints exactly `python tools/ci/gh_ci.py ensure-private --assume-lock-holder-gone`, with the flag exit 0 and private; lock of the old format → exit 0. Removal is rename-aside plus content compare, release only by token. Hook message names `ensure-private`. |
| F2 | fixed | `dispatched` written before the call, `run_id` right after parse; probe (`run view` times out after dispatch): exit 5, private, run 1001 `cancel_requested: True`; the misleading "not dispatched by this invocation" log is replaced. |
| F3 | fixed | `bound_repo` compares host and owner/name of `git remote get-url` and `gh repo view --json url`; `remote_slug` probes: scp-like with other case and `.git`, `ssh://…:22/…/` with trailing slash, `https://token@host`, host mismatch (refused), other repo (refused), three-segment path (refused), `C:/dir/repo` (refused). Fail-safe for ssh host aliases (refused, usability only). |
| F4 | fixed as designed, but see R1-1 | `git log --all --format=%H -1 -- <paths>` is wired; a path with no history prints nothing (checked: `git log --all -1 -- nonexistent` → 0 lines). Repository with no commits: not run (`git init` is denied to workers); `rev-parse HEAD` fails first and preflight refuses (code path). |
| F5 | fixed | probe: state file + live private → "left over… repository is private… Run `ensure-private` to clear it", no "PUBLIC". |
| F6 | fixed | research rows R16-R33 and N099 additions; unverified items kept and marked assumption (R30-R33). I re-checked `gh run list`/`gh repo view` fields from `--help` (`url`, `nameWithOwner`, `visibility` present). |
| F7 | fixed | `interrupt_guard` is installed before the state file and the public switch (first Ctrl-C raises once, later ones ignored; `restore` sets `SIG_IGN`); children start with `CREATE_NEW_PROCESS_GROUP` / `start_new_session`; `subprocess.run` still kills a timed-out or interrupted child (its own `except` path); no tool-owned child outlives the tool by code reading (POSIX not run). Lock takeover race is now rename-aside with restore-by-hard-link. |
| F8 | fixed | `LOCK_ATTEMPTS`, `DISPATCH_EVENT`, exit codes, `GH_ENV` classified in code comments. |

Item 2 checks: script start from the repository root and from an unrelated directory on Windows (`python …/gh_ci.py ensure-private`, 2 probes) → exit 0, so the `cli_worker` import by path works; `stale_lock_seconds`, `--break-stale-lock` and "break stale" appear nowhere in `tools/ci`, the hook or N099 (grep empty).

Residual, not a finding (P3, accepted): the takeover of a moved-aside lock has a millisecond window between `rename` and the restoring `os.link` in which a third invocation can create its own lock, so two holders can briefly coexist; `run`'s preflight (unfinished-run refusal) is the second barrier. A first Ctrl-C landing between the end of the `try` body and the first line of `restore` (a few bytecodes) would still abort the restore.

Verdict: F1-F3 and F5-F8 fixed at the root; F4 works but exposes R1-1.

PASS/FAIL: **FAIL** (R1-1, proven P2: the shipped `forbidden_tracked_paths` refuses this repository, so the first real window cannot start; config-only fix verified).

## Retest round 2 (delta `dea5fc8..fb1d48d`)

Probes: `.tmp/T-CI-review/p2/test_probe2.py` (labelled; read-only real `git`, no index or file writes) plus the implementer's `tools/ci/tests/test_real_checkout.py`, through `test_slot.py`: 44 passed, 1 failed (the NUL probe, finding R2-1). Own mutants: 0. A real `gh`, a Linux run and a GitHub runner: `not_run`.

1. **R1-1 fixed.** With the shipped `ci_config.json` (9 entries: `.secrets`, `models`, `dataset/real_dataset`, `data`, `runs`, `.venv`, `.tmp` plus the two README exclusions) the two commands the tool builds return nothing on this checkout: `git ls-files -- <entries>` → 0 lines, `git log --all --format=%H -1 -- <entries>` → 0 lines; `ls-files -- data runs .venv .tmp dataset/real_dataset` → 0. Without the exclusions `git ls-files -- .secrets models` still finds the 2 tracked READMEs, so the exclusions are what makes it pass and they are exact. A tracked tree is still refused: `git ls-files -- docs ':(exclude)docs/README.md'` and the same `git log --all` command still return files (real git; `docs` stands in for a forbidden tree, nothing added to the index); the fake-git tests `tracked-secret` and `test_forbidden_path_anywhere_in_history_is_refused` cover the refusal path in the tool.
2. **Grammar is sound.** Accepted: `.secrets`, `.secrets` + exclusion under it, `.secrets/`, `./.secrets`. Refused (34 probes, all `ConfigError`): empty list; exclusion-only list; exclusion with no listed parent (`x/y` with `z`; `a`, `a/b` alone); exclusion equal to its parent (`x` + `:(exclude)x`, `x/`); bare `:(exclude)`; doubled prefix; `:(EXCLUDE)`, `:(glob)`, `:!`, `:/`, `:^`; `*`, `?`, `[`; backslash; `..` leaving the root (also `a/../../x`); absolute, `C:/x`, `.`; empty and blank; leading/trailing/inner-leading space, also after the prefix and trailing in the exclusion; exclusion leaving the root; non-string entries, non-list values. Case: on this Windows checkout `Sec` + `:(exclude)sec/README.md` is accepted (resolve gives the real case and git's `core.ignorecase` matches case-insensitively, so validator and git agree); on a case-sensitive filesystem it would be refused as "not inside any listed path" (fail-safe). No bypass found. Symlinks: `contained_path` resolves links while git refuses a pathspec "beyond a symbolic link" (CommandError → Refused): fail-safe.
3. **`test_real_checkout.py`:** read-only (`ls-files`, `log`, `remote get-url`, `check-ref-format`, `status --porcelain`), skipped with a stated reason without `git`, without Git metadata or when the root is not the work-tree top level; 6 passed locally. Prediction for a GitHub runner (not a fact, `not_run`): `actions/checkout` makes a shallow clone with one commit and `origin` as an https URL, so `git log --all` sees only that boundary commit, whose tree has only the two excluded READMEs under the forbidden trees → the history and tracked tests pass; the remote test passes (`remote_slug` parses the https form, remote name `origin` is the shipped value); a detached HEAD does not matter (`check-ref-format --branch` and `integration_branch` read `.agents/project.json`, tracked); the exclusions test passes (both READMEs tracked); the top-level comparison passes unless a Windows short-name or junction path makes `rev-parse --show-toplevel` differ after `resolve()` (small risk, then a skip, not a failure). I expect all six to pass on both runners. A failure would indicate a real defect, except a future change of the remote name or `integration_branch`.
4. **Nothing else changed unintentionally.** Diff read: `ci_config.forbidden_paths` replaces the old list check (empty list is now refused: intended, a safety improvement; `gh_ci.py`'s `if paths:` guard is now dead but harmless); `test_round1.py` now asserts the exact argv with the exclusions; README/N099 text only. The new entries `models`, `dataset/real_dataset`, `data`, `runs`, `.venv`, `.tmp` are all untracked today; a future deliberately tracked file there makes the preflight refuse until an exclusion is added (loud, fail-safe).

### Finding

**R2-1 · P3 · `tools/ci/ci_config.py:97` (`contained_path`): an entry containing a NUL (JSON `"\u0000"`) raises `ValueError: stat: embedded null character` instead of `ConfigError`.** Reproduction: probe `test_nul_entry_refused_cleanly` (fails). `main()` catches only `ConfigError`, so a configuration typo prints a traceback instead of "configuration refused" (exit 1 instead of 2); nothing has changed at that point. The same applies to `state_file` and `lock_file` (older code). Minimal fix: in `contained_path` catch `ValueError` around `.resolve()` and raise `ConfigError`.

Counts: P0 0, P1 0, P2 0, P3 1.

PASS/FAIL: **PASS** (R1-1 fixed and verified on the real checkout; only the P3 above remains).
