# T-GITLEAKS

## Brief header

- **Goal:** Fail-closed CI-window gitleaks scan (decision 229; R-008, R-031).
- **Done check:** All specified paths tested; 3–6 mutants killed; specified lint clean; documentation and configuration audit complete.
- **Scope:** CI tool, its configuration and tests, purge protection and tests, CI documentation, release note and this task file.
- **Out of scope:** Real repository scan, visibility changes, custom patterns and unrelated changes.
- **Output:** English handoff in eight lines, with details here.
- **Step budget:** 15 minutes for Step 0; 60 minutes and about 45 tool calls for build.
- **Run limit:** No GPU, network, downloads or installs; PM runs real scan and sandbox-blocked process tests.
- **Trivial:** no.

## Step 0

### Unknowns and failure modes

- Pinned binary is absent in this worktree; its `git --help`, JSON shape, remote-ref selection and redact semantics require verification before code.
- Missing or altered binary, wrong version, inaccessible refs, failed scan, malformed report or findings must refuse opening without leaking secrets; temporary reports require cleanup on every path.
- Existing private recovery must be reconciled with the requested gate before visibility changes; remote refs could be stale or absent. Windows and Linux process behavior and sandbox restrictions need consideration. Linux stays unpinned.

### Questions (ranked; proposed answers)

1. Where is the pinned executable available for required help research? Proposed: inspect the canonical project artifact if accessible without a download; otherwise report the blocker.
2. Does the gate also prevent emergency restoration to private? Proposed: preserve private recovery while gating public opening, subject to PM confirmation and decision 229.

### Plan

1. After approval and the required implementation command, research listed code, tests, rules and pinned binary help; verify scan flags and gate placement.
2. Complete configuration impact; implement validated platform pins, fail-closed remote-ref scan and redacted disposable reports; protect `.tmp/tools/`.
3. Test pass and failure paths and cleanup, run requested applicable suites through the slot limiter, kill 3–6 changed-line mutants and run Ruff.
4. Update CI documentation and release note; complete configuration audit and handoff. PM runs the real scan from canonical checkout.

## Task brief

- **Task name:** T-GITLEAKS
- **Responsible role:** assigned implementer.
- **Task difficulty and assigned model:** feature; model not explicitly set.
- **Reasoning effort and reason:** not explicitly set.
- **Preloaded skills:** config-audit and handoff-report.
- **Current status:** TESTING complete; PM live scan and cleanup remain.
- **What was already done:** CI scanner, fixtures, tests, documentation and PM purge protection.
- **Expected output:** See brief header and plan.
- **Constraints and security cautions:** Never access `.secrets/`, change visibility, run real scan, install or download; do not write Git metadata or PM-owned files.
- **What must not be repeated:** Do not retry denied operations or claim doubles as live evidence.
- **Ignored evidence paths:** `.tmp/tools/gitleaks/8.30.1/` absent in worktree; canonical artifact availability unverified.

### Research required before code

Inspect `tools/ci/gh_ci.py`, its configuration and tests, `tools/agent-workflow/purge_tmp.py` and tests, `docs/rules/PLATFORM_GPU_RULES.md`, `docs/dependencies-and-environments.md`, and pinned binary `gitleaks git --help`. Record release v8.30.1 PM evidence and verified flags before code.

### Configuration impact

Per-platform binary path, version and SHA-256 belong in `tools/ci/ci_config.json` and `CiConfig`/`parse` in `tools/ci/ci_config.py`; paths use `contained_path`, and Linux uses `pin_required`. Existing `git_remote` selects the remote, `git_command` performs ref discovery, and `command_timeout_seconds` bounds commands. Reports are ephemeral under project `.tmp/`, created and removed by the scan; no persistent output setting is needed. No model, provider, GPU or inference settings apply. Audit each pin, remote, timeout and report lifecycle with overrides and refusal tests.

## Steps

- QA fix round 1: refuse shallow or grafted history, disable replace objects, test dry-run scanning, tag coverage and commit peeling, and decouple private recovery from scanner configuration. Residual risks: non-head/tag refs and local hash-then-exec swaps.
- Configuration impact: existing `gitleaks_pins`, `gitleaks_ignore_path` and `gitleaks_ignore_sha256` remain strictly validated for `run`; recovery and status must not depend on these scan-only values. No new deployment settings.
- Round 1 implementation: shallow or unknown repositories and graft files refuse the scan; replace objects and Git history redirection environment variables are disabled. Recovery and status skip scan-only configuration validation. Focused checks: 163 passed; Ruff check `All checks passed!`; Ruff format `563 files already formatted`.
- Final CI check: `<venv python> -B tools/agent-workflow/test_slot.py -- <venv python> -m pytest -q -x -n 2 tools/ci/tests --basetemp=.tmp/tgitleaks-r1/final2` -> 285 passed. An earlier attempt failed Git ownership checking because sanitization removed the sandbox's `safe.directory` configuration; the final change preserves Git configuration and removes only history redirection variables.
- Reviewer mutants killed on scratch copies through `test_slot.py`: skip scan for dry-run (`test_dry_run_scans_before_plan`); refuse tag refs; drop `^{commit}` (`test_tags_are_scanned_and_objects_peeled`). Each exited 1 with one failing test.
- Residual risks (PM): GitHub refs outside heads and tags, including `refs/pull`, are unscanned and the PM states they carry no local commits of ours; a local attacker able to swap `.tmp/tools` between hashing and execution already owns the machine.
- Cleanup: mutant copies and bases removed; purge refused four test scratch trees because they contain protected `pm-state` fixtures. PM cleanup remains.

### Step 0: accepted findings (R-008, R-031)

- **Unknowns and failure modes:** A missing, outside-root or unreadable configured file, malformed fingerprint, absent adjacent reason or second root ignore file must refuse the scan. Colons in paths and empty comments require careful parsing; suppressions must not widen beyond the exact PM-reviewed fingerprints. A remaining finding must still refuse public opening; recovery must remain independent.
- **Questions:** None: the PM specified the exact file, content, validation, overrides and experiment. Proposed interpretation: parse fingerprints from the right so file paths can contain colons, and require a nonempty `#` reason immediately above each fingerprint.
- **Plan:** (1) Add required root-contained ignore-file configuration, the seven supplied entries and strict preflight validation; pass the configured path to gitleaks. (2) Add refusal, override and finding tests, run the CI suite through the limiter, kill 1–3 changed-line mutants in scratch, and run both Ruff checks. (3) Record the PM decision as pending user review, the PM experiment in N184, CI review instructions, and the completed configuration audit.
- **Finish check:** Specified refusal and override tests pass; no nonempty scan report is accepted; 1–3 mutants killed; CI tests and Ruff results recorded; documentation and audit complete. PM runs any real scan.
- **Configuration impact:** Add required `gitleaks_ignore_path` to `tools/ci/ci_config.json` and `CiConfig`/`parse` in `tools/ci/ci_config.py`; validate root containment and require a readable file at scan time. Update fake fixtures and add non-default path and refusal tests. Existing pins, remote, timeout, environment, reports and private recovery retain their behavior.
- **Status:** Build and checks complete; PM real scan and review remain.
- **PM decision pending user review:** Pin the accepted-findings file by configurable SHA-256; a mismatch refuses until the file is reviewed and the pin updated. Configuration impact: add required `gitleaks_ignore_sha256` beside `gitleaks_ignore_path`, validate as lowercase SHA-256 and test a non-default pin and mismatch refusal.
- **Implementation:** Added the seven PM-reviewed exact fingerprints, configured path and pin, strict scan-time checks, CI review guidance and PM experiment note. Existing inline-allow protection and nonempty-report refusal remain in force.
- **Checks:** Focused scanner tests 24 passed; two scratch mutants (inverted pin comparison and missing-reason guard) killed. `ruff check src tests tools`: `All checks passed!`; `ruff format --check src tests`: `563 files already formatted`. Full CI suite: 274 passed.
- **Commands:** `<venv python> -B tools/agent-workflow/test_slot.py -- <venv python> -m pytest -q -x -n 2 tools/ci/tests --basetemp=.tmp/tgitleaks-accepted/suite`; focused `test_gitleaks.py` with `--basetemp=.tmp/tgitleaks-accepted/focused`. Both use the worktree slot limiter. Mutants ran `test_gitleaks.py` through the same limiter on separate scratch copies, each exit 1 with a failing test.
- **Cleanup:** Mutant copies and focused scratch removed; suite scratch remains because the purge tool refused its protected `pm-state` fixtures. PM research retained. Real scan not_run; PM supplies the live evidence.

- PM reports `PROTECTED_PAIRS` now includes `(".tmp", "tools")`; its dedicated purge test file passed 180 tests. Do not redo that edit.
- PM classified account-home lookup and process-tree termination failures as `not_run (sandbox)`; PM runs them outside the sandbox.
- PM decisions: enumerate `git ls-remote --heads --tags`, require each listed object as a local commit and scan exactly those SHAs; empty, malformed or unavailable refs refuse with "fetch the remote first". Strip gitleaks config environment, refuse repository `.gitleaks.toml`, use an empty ignore directory and ignore inline allows; private recovery is never gated.
- Build resumed with the captured help and PM decisions; next implement validated pins and scan before public opening.
- Implemented platform pin validation and scan before `run` opens visibility; private recovery remains separate. Next: focused tests and documentation.
- Purge protection edit was denied by the protected-launcher hook; it was not retried. PM must make that change.
- Unit checks: `test_gitleaks.py` 16 passed; combined prior scanner/config run 143 passed. CI suite stopped after 128 passes and one failure: existing fake fixture has no scanner binary.
- `ruff check src tests tools`: `All checks passed!`; `ruff format --check src tests`: `563 files already formatted`.
- Workflow suite stopped: 437 passed, 2 skipped, 2 failed (account home lookup and process-tree termination). The latter left PID 15372 alive; stopped by that recorded PID and verified absent. Process-tree inspection separately received access denied and was not retried.
- Research: read captured help, CI config and preflight, purge protection, CI rules and dependency documentation. Next: verify remote-ref coverage and built-in-rule isolation before implementing the gate.
- Research limitation: worker hook blocked `git ls-remote -h`; no retry. Captured help shows config precedence includes environment and target `.gitleaks.toml`.
- Release note: recorded PM-supplied checksums and captured help in N184; scanner gate is present.
- Fixture and verification: real subprocess fake-gitleaks cases pass; CI suite 265 passed, purge suite 180 passed; three mutants killed.
- Cleanup: purge removed six scratch trees; it refused five because they contain protected `pm-state` test fixtures. PM must remove or retain them using the repository's approved cleanup process.

## Completion report

- **Work completed:** Scanner and platform pins, fake binary and subprocess integration, CI documentation and N184. PM added purge protection and its test.
- **Result and evidence:** `test_slot.py -- python -m pytest -q -x -n 2 tools/ci/tests --basetemp=.tmp/tgitleaks-ci-final`: 265 passed; same command for `tools/agent-workflow/tests/test_purge_tmp.py` with `--basetemp=.tmp/tgitleaks-purge-final`: 180 passed. Updated `test_gitleaks.py`: 16 passed. Prior full workflow failures: account-home and process-tree tests `not_run (sandbox)` per PM; other workflow results 437 passed, 2 skipped. Real scan `not_run` (PM).
- **Important changes and reasons:** Remote-ref listing and gitleaks subprocess follow the PM decisions; recovery is independent of the scan.
- **Problems, risks and remaining work:** Five test scratch trees contain protected `pm-state` fixtures, so purge refused them; PM cleanup is needed. Linux remains `pin_required`. PM runs real scan and sandbox-limited tests outside.

### Mutation evidence

Scratch copies, each run through `test_slot.py` against `test_gitleaks.py`: inverted SHA-256 comparison, inverted version comparison, and inverted JSON-array check. Each mutant produced exit 1 and one failing test; 3 killed. Scratch mutation copies were removed by purge.

Ruff: `python -m ruff check src tests tools` -> `All checks passed!`; `python -m ruff format --check src tests` -> `563 files already formatted`.

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| CI configuration | `tools/ci/ci_config.json`, worktree | Raw | CI tool has separate required-key configuration. | source-verified |
| Scan options | `.tmp/gitleaks-research/git-help.txt`, captured v8.30.1 help | Raw | `--log-opts string` is git log options; `--redact` redacts secrets; `--report-format` supports JSON; `--report-path` names the report. | source-verified (PM capture) |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Binary path | `gitleaks_pins.<platform>.path` | Root containment | Windows configured; Linux sentinel | `test_containment_and_required_pin`; override observed by `test_pass_scans_remote_and_strips_configuration` | configurable |
| Version | `gitleaks_pins.<platform>.version` | Nonempty; compared with binary | Windows configured; Linux sentinel | `test_fail_closed[version]`; non-default test version in pass test | configurable |
| SHA-256 | `gitleaks_pins.<platform>.sha256` | 64 lowercase hex; compared with binary | Windows configured; Linux sentinel | `test_fail_closed[hash]`; non-default test hash in pass test | configurable |
| Platform pin | `gitleaks_pins` | Keys required; sentinel refused for scan | Windows configured; Linux sentinel | `test_fail_closed[pin]`, `test_containment_and_required_pin` | configurable |
| Remote and Git command | `git_remote`, `git_command` | Required nonempty name and command | CI configuration | `test_pass_scans_remote_and_strips_configuration` uses another remote; `test_bad_value_is_refused` refuses invalid values; fixture overrides Git command | configurable |
| Command timeout | `command_timeout_seconds` | Required finite positive number | CI configuration | `test_pass_scans_remote_and_strips_configuration` checks override; `test_bad_value_is_refused` refuses invalid values | configurable |
| Temporary report | Project `.tmp` | Containment, temporary directory cleanup | CI tool | `test_gitleaks_subprocess_gate` verifies clean and failed cleanup; containment via `contained_path` | safety-bound |
| Git and gitleaks flags, report keys | Command protocol | Fixed documented flags and JSON keys | N184 | `test_pass_scans_remote_and_strips_configuration`, `test_fail_closed`, `test_findings_only_show_identifiers`, `test_gitleaks_subprocess_gate` | protocol-bound |
| Accepted-findings file path | `gitleaks_ignore_path` | Required root-contained path; missing/unreadable file refused at scan | `tools/ci/ci_config.json` | `test_pass_scans_remote_and_strips_configuration` uses `different.ignore`; `test_accepted_findings_configuration_refuses_bad_values` and `test_accepted_findings_refusals[missing]` | configurable |
| Accepted-findings SHA-256 | `gitleaks_ignore_sha256` | Required 64 lowercase hex; compared to file bytes | `tools/ci/ci_config.json` | `test_pass_scans_remote_and_strips_configuration` uses a test-derived non-default pin; `test_accepted_findings_refusals[mismatch]` and `test_accepted_findings_configuration_refuses_bad_values` | configurable |
| Fingerprint and reason syntax; root ignore refusal | Gitleaks fingerprint protocol and PM decision | Strict commit, file, rule and positive line; immediate nonempty reason; root ignore refused | `tools/ci/gitleaks/.gitleaksignore` | `test_accepted_findings_refusals`, `test_fingerprint_line_must_be_positive` | protocol-bound / safety-bound |
| History integrity and Git environment | Git protocol and safety behavior, no deployment setting | Shallow/unknown and graft files refused; replacement objects disabled; history-redirection environment stripped | CI tool | `test_shallow_or_unknown_history_is_refused`, `test_grafts_refused`, `test_git_history_environment_is_sanitized`, `test_tags_are_scanned_and_objects_peeled` | safety-bound / protocol-bound |
| Scanner config on recovery | `gitleaks_pins`, `gitleaks_ignore_path`, `gitleaks_ignore_sha256` | Strict for run; ignored for recovery/status | CI configuration | `test_private_recovery_ignores_invalid_scan_config` proves each invalid key permits recovery and refuses run | configurable |

## Handoff

- **Current status:** QA round 1 fixes complete; PM review and protected scratch cleanup remain.
- **What was already done:** History integrity checks, independent recovery, three reviewer mutants killed, CI suite 285 passed and Ruff clean.
- **What the next agent must do:** Review the delta, run the canonical scan if needed and handle protected scratch.
- **What must not be repeated:** Do not retry the denied Git command, perform a real scan or change visibility.

## Worker completion

- [x] Changes: QA fixes for shallow history, grafts, replace refs, environment and recovery; residual risks documented.
- [x] Checks: CI 285 passed; three reviewer mutants killed; Ruff clean; real scan not_run.
- [x] Cleanup: Mutant scratch removed; four test scratch trees refused due to protected `pm-state`; PM research retained.
- [x] Remaining: PM delta review, canonical scan if needed and protected scratch cleanup; Linux pin_required.

## Review 2

**Step 0 (read-only, reviewer 2; R-008, R-031):** unknowns: real-binary behaviour of tags, `--log-opts`, suppression sources; plan: read diff, probe the pinned binary on scratch repos with a local bare remote (no network), 3 mutants, run `tools/ci/tests` and the purge tests. No question needed.

**Verdict: FAIL** (one proven P2; the rest are P3 notes).

### Findings

1. **P2 (fail-open) `tools/ci/gh_ci.py:510-520`: a shallow local checkout scans clean.** `cat-file -e <oid>^{commit}` passes for the shallow tip, and `gitleaks git --log-opts <sha>` stops at the shallow boundary, so history before it is never scanned.
   - Reproduction: probe `.tmp/rv2/shallow.py`. Commit 1 holds a dummy AWS-style access key id (documentation example form; the literal is not repeated here), commit 2 removes it, commit 3 is clean. Push to a local bare remote, then `git clone --depth 1`. Copy the pinned binary and ignore file into the clone and call `Tool.scan_secrets()`. Observed: returns clean (`git rev-parse --is-shallow-repository` prints `true`). Expected: `Refused`, because the scan is documented to cover every remote head and tag.
   - The current checkout is not shallow (`false`), so the defect is latent.
   - Minimal fix: before the scan, refuse unless `self.git("rev-parse", "--is-shallow-repository").strip() == "false"` ("fetch full history first"). Add a test with a fake git returning `true`.
2. **P3 (test gaps; mutants survived on scratch copies, `test_gitleaks.py` + `test_gh_ci.py`, 90 passed each time):**
   - M1: scan moved after the dry-run return. No test pins "dry-run also scans".
   - M2: `refs/tags/` refused in the ref check. No test feeds a tag ref, although tags are the point of the change. The real-binary probe handles the tag correctly.
   - M3: `^{commit}` dropped from `cat-file`.
   - Add tests for all three.
3. **P3 (recovery coupling, pre-existing pattern):** `main` loads the whole config before dispatch (`gh_ci.py:991`). A malformed new gitleaks key (exact `win32`/`linux` set, ignore SHA) therefore also refuses `ensure-private`. Scan logic itself is never reached by recovery (`test_private_recovery_never_calls_scanner`).

### Probed and clean (real gitleaks 8.30.1, SHA matches the pin)

- Annotated tag whose commit is only reachable from the tag: found, report removed, no `gitleaks-*` directory left.
- Clean scan writes `[]`, exit 0.
- Root `.gitleaks.toml` is refused.
- Inline `gitleaks:allow` is ignored through `--ignore-gitleaks-allow`.
- Findings expose only `File`, `Commit` and `RuleID`. The `Secret` and `Match` fields are `REDACTED` in the report.
- Only `GITLEAKS_CONFIG` and `GITLEAKS_CONFIG_TOML` exist in the binary strings, and both are stripped.
- Ordering: scan runs after `preflight` and before `write_state` and `set_visibility`; `Refused` propagates and nothing is swallowed.
- `.tmp/tools` purge pair matches only a `tools` directory whose parent is named `.tmp`; the new test passes.
- Tests: `tools/ci/tests` 275 passed; `test_purge_tmp.py` 180 passed. Running both paths in one pytest command gives 7 collection ImportErrors; each run alone passes (invocation artefact, not a defect).

### Noticed, not done

- Hash-then-exec and ignore-file read-then-use TOCTOU exist (local-actor threat, inherent).
- Remote refs outside heads and tags (`refs/pull/*`, notes) are not scanned.
- The built-in default allowlist skips paths such as `*.svg` and `gitleaks.toml`.
- `.git/info/grafts` and `refs/replace` can hide history.

### Cleanup

Scratch `.tmp/rv2/` (probe scripts, scratch repos holding a dummy AKIA example key, and a copy of the pinned binary) remains. `purge_tmp.py purge-children` refused (`PermissionError` listing `.tmp/tgitleaks-ci`, not mine). It was not retried. PM purges `.tmp/rv2`.
