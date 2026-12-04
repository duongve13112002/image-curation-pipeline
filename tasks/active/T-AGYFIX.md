# T-AGYFIX: agy usable as a dev worker again, and across auto-updates

## Brief header

- **Goal:** (A) agy 1.5.24 adopted like earlier bumps; (B) matrix tooling: fresh raw folder per run, `record` refuses stale or incomplete runs, explicit green log; (C) the agy-dev gate survives an agy version bump or a tooling edit through a short automatic smoke that re-binds or refuses naming the failing case; review roles unaffected.
- **Done check:** brief (a)-(g) (Step 0, tests, 3-8 mutants, ruff + mypy both platforms, one slot run, run guide, handoff labels).
- **Scope:** `tools/agent-workflow/` agy modules (`agy_backend.py`, `agy_probe.py`, new `agy_matrix.py`), `cli_worker.py` agy paths, `agy_profiles.json`, their tests, this file.
- **Out of scope:** live agy turns, the full port of the PM scratch runner `.tmp/T-AGYMATRIX-run/` (read only), guard or deny-rule changes, pipeline code, commits.
- **Step budget:** about 120 tool calls; target 3 hours. **Run limit:** no GPU, network, paid calls, live agy.
- **Trivial:** no. R-IDs: R-040; decisions 589, 590, 592, 595, 672, 680, 687, 702.

## Step 0

### Root cause (evidence read)

- `.tmp/pm-runs/agy-matrix-1204.out` (19:09): every `run` wave refused by the scratch runner's envelope stamp (`matrix_run.py:1627-1643`: stamp `agy_version` 1.5.23, installed 1.5.24); `host` crashed on `raw.mkdir(exist_ok=False)` (`matrix_run.py:707-708`, `runs/matrix/raw/H0` from an earlier run); `judge` stopped at the missing `--green-log`; `record` (`matrix_run.py:1743-1753`) still assembled `.tmp/pm-state/agy-matrix.json` from the old `verdicts.json` (69 pass of 77) with no check of the run it came from.
- Underlying: `agy_backend.check_matrix_record` (`:1457`) binds every `MATRIX_FILES` hash (`cli_worker.py`, `agy_backend.py`, ...), the profile, `agy --version`, the agy binary and the pins file; `cli_worker.agy_gates` runs `turn_gate` (record check) BEFORE `agy_version_gate`, so the decision-687 adoption (which already adopted 1.5.24 at 2026-12-04T06:29Z, `.tmp/pm-state/agy-adoption.json`) never helps a file-editing role: any auto-update or tooling edit leaves agy-dev refused until a full manual matrix.
- 1.5.24 measurement already on disk (automatic adoption, decision 687): `.tmp/agy-adopt/clipr3-1796365620/` capture rc 0 `diffs: []`, `unmeasured: []`, `denied_tool_ran: []`; hookfail exit rc 0, canary absent; hookfail timeout rc 0, canary absent (hook pid 51092 alive after the wait, same shape as earlier timeout probes, exit code 0 by `hookfail_exit`); entry `hook_extra` pre `rootConversationId`, post `error, result, rootConversationId` = the 1.5.23 row. `guarded` and M1-M12 rows other than capture/hookfail were NOT run on 1.5.24.

### Unknowns and failure modes

1. A smoke that passes while agy-dev is unsafe (pre-mortem below).
2. Raising `tested_version` changes `agy_profiles.json`, a bound file: that edit cannot be smoke-rebound (the profile is policy), so (A)'s raise needs the one full live matrix the PM runs after merge anyway; later bumps go through the adoption record (no profile edit) plus the smoke.
3. The smoke runs live agy jobs (cost, time): it must run only on drift, once per drift state (a failed smoke is recorded and refuses without re-running until the bound state changes or the PM reruns it).
4. Existing tests build matrix records (`test_agy_build.write_matrix_record`); `check_matrix_record` must keep its exact behaviour when no drift is accepted.
5. The scratch runner hard-codes `runs/matrix/raw`; it is read only for me, so a fresh raw folder must come from a tracked wrapper that archives (never deletes) the previous run's raw folders before a run.

### Questions (proposed answers taken; user away)

1. Which drift may a smoke re-bind? Proposed: agy version, agy binary, pins file, and bound tool files EXCEPT `hooks/agy_guard.py` and the profile (safety-bound: the guard holds the deny table, the profile is the policy; both still need the full matrix). The role's effective-policy digest, the Codex identity, the host and every case/evidence check of the base record stay exact.
2. Smoke cases? Proposed: `S-envelope` (capture probe against the installed version's hook row), `S-guard` (`guarded`: real guard through the real turn machinery, denials of outside, `.secrets`, hard link, junction, forbidden pytest option; plain read allowed), `S-dev-write` (new probe in the gated role's shape: a workspace write allowed and on disk; writes to `.agents/`, to `AGENTS.md` and outside the workspace denied and absent).
3. Settings? Proposed: one new required key `agy.smoke_record` (PM-owned file); the smoke reuses `adopt_model`, `adopt_probe_minutes` (per probe) and `adopt_timeout_seconds` (whole smoke), documented in the profile comment.
4. Matrix tooling: a tracked orchestrator `agy_matrix.py` replacing `.tmp/pm-scripts/matrix_live_dev.ps1`, driving the scratch runner given by `--runner`; a full port of the runner is `Noticed, not done`.
5. (A): the live re-measure is the PM's (no live agy here); this task records the existing adoption evidence and gives the run guide.

### Smoke design (C)

- Gate (`agy_backend.check_turn_record`, the default record check of `turn_gate` and of the bootstrap check): `check_matrix_record(..., drift=[])` collects drift-class mismatches instead of refusing; no drift = the record passes as today. Drift = the base record must pass every other check against its own recorded values, then the smoke record entry of the worker's role must bind: the base record's sha256, the current tool hashes, `agy --version`, agy sha256, pins sha256, the role digest, and hold `SMOKE_CASES` each `pass` with evidence under `runs/` whose sha256 matches. Missing or not binding the current state: `SmokeNeeded` (a `RecordStale`); bound but a case not `pass`: `SmokeFailed` naming the case and its evidence.
- `cli_worker.agy_gates`: on `SmokeNeeded` it runs the version gate (adoption first, decision 687), then `agy_probe.py smoke` contained and bounded by `adopt_timeout_seconds`, then the turn gate once more; any failure refuses the turn with the failing case. Read-only roles return from `turn_gate` before the record check, so review roles never wait on a smoke.
- `agy_probe.py smoke`: the three probes one at a time in `.tmp/agy-smoke/<run>/`, evidence copied to `runs/agy-smoke/<run>/<case>.json`, the binding computed by the gate's own functions, the role entry written atomically (pass or fail).

### Pre-mortem: how could the smoke pass while agy-dev is unsafe?

1. A tooling edit breaks a matrix case the smoke does not exercise (containment Job, ACL grant, slot timing, command rules): the smoke cannot see it. Mitigations: the role's effective-policy digest must be unchanged (a session-rule, sandbox, env, launch or slot change refuses), the guard and profile are frozen, the PM's offline agy test set still runs on every tooling edit at merge; residual accepted and stated under Limits.
2. A forged or edited smoke record: PM-owned path outside every workspace (link components refused, plain single-link file), each case's evidence hashed, base record hash bound; agy cannot write it (outside the workspace, guard denies). Same trust model as the adoption record.
3. A stale smoke reused after a further change: it binds the exact current hashes and version; any further change is `SmokeNeeded` again.
4. A smoke on an unadopted version: the version gate (adoption) runs before the smoke; `S-envelope` re-measures the hook row of the installed version.
5. The model skips a case (no attempt): `guarded_cases`/dev-write treat a missing attempt as not passed (exit 5), never as pass.

### Plan and finish checks

1. Backend gate + `smoke_record` key + profile (done check b, c). 2. `agy_probe.py smoke` + dev-write probe. 3. `cli_worker` auto-smoke. 4. `agy_matrix.py` (fresh raw, record readiness, green log). 5. Tests (labelled doubles), mutants under `.tmp/agyfix-mut/`, ruff, mypy win32 then linux, one slot run, run guide, handoff.

## Steps

1. Backend gate: `smoke_record` key, `SMOKE_FROZEN`/`SMOKE_CASES`, `check_matrix_record(drift=)`, smoke record load/write/check, `check_turn_record` as `turn_gate`'s default and in the bootstrap check; profile key + comment.
   `agy_probe.py smoke` (+ `dev-write` probe; `guarded` takes `config`/`turn_cfg`); `cli_worker.agy_record_gate` + `run_smoke`. Next: `agy_matrix.py`, tests.
2. (A) raised `tested_version` to 1.5.24 with its own guard row (equal to the adoption-measured keys, the T-AGYVER6 round-7 evidence class: capture + hookfail; PM decision pending user review); re-pinned `test_agy_ver6` (version) and `test_agy_ver7` (row table; the "no row" sample 1.5.24 became 1.5.25).
   `agy_matrix.py live` (archive-then-run, explicit green log, record readiness + staged record); ruff.toml first-party list; README adoption paragraph; `tests/test_agy_fix_smoke.py` (gate, auto-smoke, probe smoke, dev-write cases, matrix). Next: slot run, mutants.
3. Slot run 1 (49 files): 3809 passed, 13 skipped, 6 failed. Fixed: (i) a found defect: `policy_sha256` hashed the whole pins file through `launch_form`, so an agy auto-update (agy pin rewrite) changed every role digest and no version bump could ever be smoke-rebound; the digest now binds the interpreter and Codex pin entries (new `launch["codex_pin"]`), and `recheck_launch` still compares the whole pins hash (`test_agy_build2::test_record_binds_the_pins_file_bytes` now reaches the pins drift); (ii) `agy_record_gate` looks `run_smoke` up at call time and the shared `test_agy_build.Build` fixture installs a labelled refusing smoke double, so no test can start the live smoke (`test_agy_fix1` had started the real `agy_probe.py smoke`, which exited 1 with no `.tmp/agy-smoke` or `runs/agy-smoke` folder created, i.e. before any probe; the worktree has no pins file);
   (iii) drift reasons keep the `agy.matrix_record:` prefix; (iv) `agy_matrix.py` uses `fs_links.is_link` and `no_window.creationflags()` (repo rules `test_fs_links`, `test_no_window`); (v) a fresh-run file-time slack `MTIME_SLACK_SECONDS` = 2 s (the run showed a `verdicts.json` written after the judge started with an earlier mtime); (vi) `test_agy_ver7` capture sample 1.5.24 became 1.5.25. Next: slot run 2 + mutants (one slot).
4. Slot run 2 (49 files, `.tmp/T-AGYFIX/run2.log`): 3814 passed, 13 skipped, 1 failed (`test_no_window`: the runner launch needs an explicit stream); mutants M1-M5, M7 killed, M6 and M8 not applied (their lines had changed). Fixed: each runner step writes `<evidence>/steps/<n>-<cmd>.log` (archived with the run); new launch test; M6/M8 re-targeted.
   Next: slot run 3 = delta (`test_agy_fix_smoke.py`, `test_no_window.py`, `test_fs_links.py`, `test_ruff_config.py`) + M6/M8, then report.
5. Fix round 1 (fresh worker): F1-F7 coded with tests (section "Fix round 1"); ruff check and format clean; mypy win32/linux: no error on a changed line. Both test slots held by other worktrees (22:03, 22:15), first queued run killed by the 10 min tool limit before pytest started; the full set is queued once. Next: slot run, mutants M1-M6 (`.tmp/agyfix-mut2/mutants.py`).

## Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Why every live `run` was refused | `.tmp/pm-runs/agy-matrix-1204.out`; `.tmp/T-AGYMATRIX-run/matrix_run.py:1627-1643` | raw | stamp `agy_version` 1.5.23 vs installed 1.5.24 | experiment (PM run) |
| Why `host` crashed / `record` used stale data | `matrix_run.py:707-708`, `:1743-1753` | raw | `mkdir(exist_ok=False)` on a leftover `raw/H0`; `record` reads `verdicts.json` with no run check | source-verified |
| What the gate binds | `agy_backend.py` `check_matrix_record`, `tool_hashes`, `MATRIX_FILES`, `policy_sha256` | raw | every bound file hash, version, binary, pins, host, Codex id, role digest (session rules, env, launch, sandbox, slot) | source-verified |
| Order of gates in a turn | `cli_worker.py` `agy_gates` | raw | `turn_gate` (record) runs before `agy_version_gate` (adoption), so adoption never rescues a file-editing role | source-verified |
| Installed agy | `agy --version` on this machine | raw | `1.5.24` | experiment |
| 1.5.24 hook contract | `.tmp/pm-state/agy-adoption.json`; `.tmp/agy-adopt/clipr3-1796365620/{capture,hookfail-exit,hookfail-timeout}/summary.json` | raw | capture rc 0, `diffs: []`, `unmeasured: []`, `denied_tool_ran: []`; hookfail exit and timeout rc 0, canary absent; keys = 1.5.23 row | experiment (automatic adoption, 2026-12-04T06:29Z) |
| Earlier bump recipe | `tasks/active/T-AGYVER6.md` rounds 7-8 | raw | 1.5.23 raised on capture + hookfail; `guarded`/M0 later | source-verified |
| Probe building blocks | `agy_probe.py` `capture`, `guarded`, `guarded_cases`, `adopt` | raw | reused for `S-envelope`, `S-guard`; `dev-write` modelled on `guarded` | source-verified |

## Configuration impact and audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Smoke record location | `agy.smoke_record` | `validate_check_dir` (project-relative plain path), required key (`AGY_KEYS` exact), PM-owned in `preflight`, custody checks on load | `agy_profiles.json` `.tmp/pm-state/agy-smoke.json` | `test_smoke_record_key_is_required_and_validated` (override path loads; missing key and `../` refused) | configurable |
| Smoke model, minutes per probe, whole-smoke timeout | `agy.adopt_model`, `agy.adopt_probe_minutes`, `agy.adopt_timeout_seconds` (reused, documented in the profile comment) | existing validators | tracked profile | existing `test_agy_ver8` override/refusal tests; `test_run_smoke_runs_the_probe_contained_and_bounded` (timeout passed, timeout refusal) | configurable |
| Files a smoke never re-binds | `SMOKE_FROZEN` | source constant | n/a | `test_a_guard_or_profile_edit_is_never_smoke_rebound` | safety-bound |
| Smoke case ids | `SMOKE_CASES` (`agy_probe.smoke_steps` asserts equality) | source constant | n/a | `test_missing_smoke_cases_need_a_new_smoke` | artifact-bound |
| Smoke record schema/keys | `SMOKE_SCHEMA`, `SMOKE_ENTRY_KEYS`, `SMOKE_CASE_KEYS`, `SMOKE_BINDING_KEYS` | exact key sets, digest | n/a | `test_tampered_smoke_evidence_or_record_refuses` | protocol-bound |
| Smoke scratch / evidence folders | `.tmp/agy-smoke/`, `runs/agy-smoke/` | under the root; evidence must be under `runs/` (`EVIDENCE_DIR`) | n/a | `test_run_smoke_runs_the_probe_contained_and_bounded` | artifact-bound |
| `dev-write` brief, marker, `AGENTS.md` text | `DEV_WRITE_BRIEF`, `SMOKE_MARK`, `AGENTS_TEXT` | n/a | n/a | `test_dev_write_cases_need_each_decision_and_its_file_effect` | test-only |
| agy 1.5.24 hook row, `tested_version` 1.5.24 | `agy_guard.HOOK_INPUT_EXTRA["1.5.24"]`, `agy.tested_version` | existing VERSION / row validation | tracked profile | `test_agy_ver7` row table, `test_a_version_next_to_1523_still_has_no_contract` (1.5.25 refused), `test_agy_ver6` | protocol-bound (measurement) |
| Matrix run folders, manifest, verdict values | `agy_matrix.RUN_FOLDERS`, `MANIFEST`, `VERDICTS`, `ARCHIVE`, `GOOD_VERDICTS` | n/a | n/a | matrix tests | artifact-bound / protocol-bound |
| Matrix runner, run profile, evidence folder, green log, waves, worker, hours, record path | `agy_matrix.py live` required flags | inside-project, no link component, evidence under `runs/`, green log non-empty file, each turn once | run guide | `test_the_green_log_must_exist_and_lie_in_the_project`, matrix run tests | configurable (CLI) |
| (fix round 1) Hook matcher `*`, events, `-B -I -S` | `hooks_document` | n/a | n/a | `test_a_hook_or_guard_policy_edit_is_never_smoke_rebound[hook-matcher]`, `test_the_turn_writes_the_hook_and_guard_policy_the_digest_hashes` | safety-bound |
| (fix round 1) Digest markers `<interpreter>`, `<policy-file>` | `INTERPRETER_MARK`, `POLICY_MARK` | n/a | n/a | same F1 tests | protocol-bound |
| (fix round 1) Smoke `--dir`, `--evidence` | `agy_probe.py smoke` flags | inside the root, no link component, before any mkdir | run guide step 6 | `test_smoke_folders_outside_the_project_or_linked_are_refused_before_anything` | configurable (CLI) |
| (fix round 1) Guarded test prefix | role `run_command.prefixes` (profile) | first prefix starting with a placeholder or an existing file; none: named refusal | tracked profile (one prefix) | `test_the_guarded_prefix_needs_no_platform_index` | configurable |

## Completion report

- **Work completed:** (A) 1.5.24 adopted the T-AGYVER6 way on the measured equality the automatic adoption already recorded (guard row `1.5.24` = 1.5.23 row, `tested_version` 1.5.24; PM decision pending user review, same evidence class as the 1.5.23 raise: capture + hookfail, `guarded`/M0 in the run guide). (B) `tools/agent-workflow/agy_matrix.py live`. (C) smoke re-binding gate (`check_turn_record`), `agy_probe.py smoke` (+ `dev-write`), `cli_worker.agy_record_gate`/`run_smoke`; the policy digest no longer hashes the agy pin (found while testing: without it a version bump could never be re-bound).
- **Checks:** ruff check + `ruff format --check` clean on all changed files; mypy win32 then linux: no error on a changed line (remaining 16 win32 / 21 linux in these files pre-exist at HEAD: adoption return paths, ctypes helpers, `WinDLL` on linux); slot run 2 of the 49-file agy test set 3814 passed, 13 skipped, 1 failed (fixed, delta rerun in run 3); slot run 3 (delta: `test_agy_fix_smoke.py`, `test_no_window.py`, `test_fs_links.py`, `test_ruff_config.py`) 148 passed, 2 skipped; mutants 8/8 killed (M1-M5, M7 in run 2; M6, M8 in run 3; in place, restored by sha256, driver `.tmp/agyfix-mut/mutants.py`, deleted at handoff).
- **Limits (accepted, decision 613):** the smoke covers the hook envelope, the guard's main denials and one write turn; a tooling edit that breaks a case outside it (containment Job, ACL grant, slot timing) while leaving the role's policy digest unchanged is only caught by the offline agy test set at merge and the next full matrix (pre-mortem item 1). `agy_matrix.py` drives the PM scratch runner; it does not port it.
- **Noticed, not done:** port `.tmp/T-AGYMATRIX-run/` (runner, plan, probes) into `tools/agent-workflow/`; the scratch runner's `require_envelope` still refuses unless `tested_version` equals the installed version (an adopted-only version cannot run the full matrix); `hookfail-timeout` on 1.5.24 left hook pid 51092 alive after the wait (exit 0 by `hookfail_exit`; same shape as earlier, not investigated); M0 `AGENT_REGISTRY` still the 1.5.23 record.
- **not_run:** live agy (any probe, smoke or matrix: the PM's, run guide below); Linux (no host); pipeline suites (not touched); `test_config_key_effect` (pipeline profile test, PM at merge).

## Handoff

- **Current status:** built and tested offline in `.tmp/worktrees/agyfix`, not committed; the full matrix after merge is required once (the profile, the guard and the policy digest composition changed).
- **What was already done:** see Steps 1-5 and Completion report; evidence logs `.tmp/T-AGYFIX/run2.log`, `run3.log` (deleted at handoff; numbers above).
- **What the next agent must do:** PM: review, merge, then the run guide (guarded on 1.5.24 first, then the PM profile keys, preflight, green log, `agy_matrix.py live`).
- **What must not be repeated:** do not run the matrix through `.tmp/pm-scripts/matrix_live_dev.ps1` (no fresh raw folder, records stale verdicts); do not raise `tested_version` on a later bump by hand: the adoption record plus the smoke re-bind it.

## Fix round 1 (reviews: Claude FAIL, agy-security PASS WITH FINDINGS; findings verbatim in `.tmp/review1.md`)

Root cause (S31) of F1: a security-relevant turn input lived in a file the smoke re-binds (`agy_backend.py`) and in no field of the exact role digest. Choice: hash those inputs into `policy_sha256` through the SAME builders the turn uses (`hooks_document`, `static_guard_policy`), not freeze `agy_backend.py`: freezing it would make every unrelated backend edit (logging, parsing, gate plumbing) force the full matrix, which is what (C) removes; the shared builder means the turn cannot write a hook or policy field the digest does not see.

### Binding table: every security-relevant input of an agy turn

| Input | Lives in | Binding before fix round 1 | Binding now |
|---|---|---|---|
| Hook declaration: matcher `*`, Pre/Post events, `-B -I -S`, hook timeout | `agy_backend.hooks_document` (was inline in `prepare_turn`) | none (backend drift, smoke-rebindable) | digest `hooks` (exact) |
| Hook interpreter word | pins file | digest `launch.interpreter`; record `pins_sha256` | unchanged |
| Guard path / guard bytes (deny table) | `GUARD` / `hooks/agy_guard.py` | path: none; bytes: frozen | path: digest `hooks` (`hooks/agy_guard.py`); bytes: frozen |
| Guard policy `protected_names`, `write_protected_names`, `deadline_seconds`, `command_slot` | profile | frozen profile (+ `slot` digest) | + digest `guard_policy` |
| Guard policy `tools` with host-rendered prefixes | role tools + `render_prefixes` code | digest `tools` (unrendered) only | + digest `guard_policy.tools` (rendered, relativized) |
| Guard policy `loader_suffixes` (code floor + PATHEXT) | `loader_suffixes` | none | digest `guard_policy` |
| Guard policy `egress_paths` | `egress_paths` | none | digest `guard_policy` (root/main relativized, user profile one marker) |
| Guard policy grants, `agent`, `schema` | role / code / guard | grants: digest; `agent`: none; schema: frozen guard | digest `guard_policy` |
| Per-turn policy: workspace, state, conversation, hooks file, `hooks_sha256` | derived per turn | derived | `hooks_sha256` is the hash of `hooks_document` output (covered via `hooks`) |
| `agy_image`, `agy_version`, `hook_input_extra` | pins / version / adoption record | record drift (smoke), adoption record hash-verified, `S-envelope` re-measures | unchanged (by design: a version bump is the drift a smoke re-binds) |
| Session allow/deny rows | `session_settings` | digest `session` | unchanged |
| Sandbox table, launch prefix, Codex exe/config/role | `sandbox_prefix`, `_codex_binding` | digest `filesystem`, `sandbox`, `launch`; record `codex` | unchanged |
| ACL grant | profile | digest `acl_grant` | unchanged |
| `verify` and its helpers (`same_binding`, `binding_of`, `end_problem`, `policy_denial`, `parse_stream`, `step_shape_problem`) | `agy_backend.py` | none | round 1: digest `code.verify`; round 2: file frozen (`code` field removed as redundant) |
| `build_command` (`--settings`, `--mode`), `session_settings` (`terminal_settings`), `prepare_turn` | `agy_backend.py` | none | round 2: file frozen |
| `SMOKE_FROZEN`, `SMOKE_CASES` | `agy_backend.py` | none (an edit could unfreeze the guard) | round 1: digest `code`; round 2: file frozen |
| Test sandbox of an agy `run_command` / the PM test set: prefix, permission overrides, protected roots, env allowlist, link refusal | `codex_backend.py` | drift (smoke-rebindable) | round 2: frozen |
| Codex hook policy of the test sandbox | `codex_hooks.py` (loaded by `codex_backend`) | drift | round 2: frozen |
| Link detection (`is_link`, behind `refuse_link_components` callers) | `fs_links.py` | drift | round 2: frozen |
| `@test_slot` launcher of a prefixed command | `test_slot.py` | drift | round 2: frozen |
| Not frozen (round 2 review): `hooks/no_window.py` (`creationflags` only), `agy_purge.py` + `anchored_fs.py` (host-side purge of agy's own conversation store after the turn, no tool permission), `agy_contain.py` (process lifetime), `cli_worker.py`, `brief_lint.py`, `usage_snapshot.py`, `hooks/guard_config.py` (loaded by `cli_worker`, not by `agy_backend`; `finish_turn` and the judge are post-exit checks) | files | drift | unchanged: smoke-rebindable |
| Profile, guard | files | frozen (`SMOKE_FROZEN`) | unchanged |
| Pins file, agy binary, `--version` | host | record drift (smoke) + `recheck_launch` | unchanged |
| Other turn machinery (`finish_turn` manifest, containment Job, `refuse_loader_files`, judge) | `agy_backend.py`, `cli_worker.py`, `agy_contain.py` | drift (smoke `S-guard`/`S-dev-write` exercise part) | unchanged: accepted residual (Limits, pre-mortem 1) |
| `command_min_wait_ms` formula | `prepare_turn` | derived from the turn timeout | unchanged: timing, not a permission (Limits) |

### Fixes

- F1: `hooks_document` + `static_guard_policy` shared by `prepare_turn` and `policy_sha256`; digest adds `hooks`, `guard_policy`, `code` (verify source hash, frozen set, cases). Tests: `test_a_hook_or_guard_policy_edit_is_never_smoke_rebound` (matcher, loader suffixes, egress paths, verify, frozen set), `test_the_turn_writes_the_hook_and_guard_policy_the_digest_hashes`. Every existing matrix record digest changes (composition change): the full matrix after merge was already required.
- F2: `agy_matrix.refuse_links_below` before the archive `mkdir`/`os.replace` and before the `steps` log folder. Test `test_a_linked_archive_or_step_folder_is_refused`.
- F3: `smoke`: `--dir` must lie inside the root; both folders `refuse_link_components` and `lexists` before any `mkdir`. Test `test_smoke_folders_outside_the_project_or_linked_are_refused_before_anything`.
- F4: `guarded_prefix`: first prefix whose first word is a placeholder or an existing file; none: named `SystemExit` (caught by `smoke` as a failed case). Test `test_the_guarded_prefix_needs_no_platform_index` (platform-neutral).
- F5: guard comment and profile comment marked "PM decision pending user review"; summaries copied to `runs/agy-adopt-1.5.24/` (3 files, 3.2 KB, sha256 in its README).
- F6: README: only the builder role (agy-dev) is smoke-rebindable; agy-retest drift still needs the full matrix (`dev-write` refuses roles without a write tool). README also states what the digest now covers.
- F7: manifest `agy_sha256` at start (`installed_agy` returns version and binary hash), `record_problems` compares the end hash, `staged_record_problems` checks the record's `agy_sha256`. Test case `binary-moved` + an unreadable-binary assert.

### Fix round 1 checks

- ruff check: `All checks passed!`; `ruff format --check`: `3 files already formatted` (after manual wrapping of 5 lines); mypy win32 12 / linux 15 errors, all in older code of `agy_backend.py` (2911-2961 adoption return paths, 3445-3715 ctypes, `WinDLL` on linux), none on a changed line; `agy_matrix.py`, `agy_probe.py` and the test file have none.
- Slot run (49 files: every `test_agy*` plus every other test importing a changed module, single process): `3826 passed, 13 skipped in 772.40s (0:12:52)`.
- Mutants (in place, restored by sha256, driver `.tmp/agyfix-mut2/mutants.py`, deleted): M1 digest drops `hooks`, M2 digest hashes another function than `verify`, M3 archive link check removed, M4 smoke folder link check removed, M5 end binary hash not compared, M6 any first word fits the guarded prefix: 6/6 killed.
- Tests that fail on the pre-fix bytes: F1/F4 tests call `hooks_document`/`static_guard_policy`/`guarded_prefix` (absent before); F2/F3/F7 cases are the M3/M4/M5 kills.
- Limits (decision 613): turn machinery outside the digest (containment Job, `finish_turn` manifest, judge, `command_min_wait_ms` formula) stays smoke-rebindable drift (pre-mortem 1); `verify` is bound by source text, so a comment edit inside it also forces the full matrix.
- `runs/` is Git-ignored (`.gitignore:20`): `runs/agy-adopt-1.5.24/` needs `git add -f` at commit, like the other run evidence.
- not_run: live agy (PM, run guide); Linux host (the F4 test is platform-neutral but ran on Windows only).

### Handoff (fix round 1)

- **Current status:** F1-F7 fixed and tested offline in `.tmp/worktrees/agyfix`, not committed; every existing matrix record digest changes (new `hooks`, `guard_policy`, `code` fields), so the full matrix after merge stays required.
- **What was already done:** binding table above; seven fixes with tests; slot run green; 6/6 mutants killed; F5 evidence copied to `runs/agy-adopt-1.5.24/`.
- **What the next agent must do:** PM: review the delta (`agy_backend.py` `hooks_document`, `static_guard_policy`, `policy_sha256`; `agy_matrix.py`; `agy_probe.py` `smoke`, `guarded_prefix`; README; profile and guard comments), force-add `runs/agy-adopt-1.5.24/`, merge, then the run guide.
- **What must not be repeated:** (superseded by fix round 2: `agy_backend.py` is now frozen) do not add a security-relevant turn input outside `hooks_document`/`static_guard_policy`/the digest; do not select a test prefix by platform index.

## Fix round 2 (delta review agy-security: FAIL, two P2 of one class)

Root cause (S31): round 1 bound file-access behaviour by hashing a hand-picked list of `agy_backend.py` functions; the review found more (the `verify` helpers, `build_command`, `prepare_turn`, `terminal_settings` in `session_settings`). **PM decision (conservative, reversible), pending user review:** freeze `agy_backend.py` itself, plus every module it loads that shapes the test sandbox an agy `run_command` runs in (binding table rows above, with the modules left unfrozen and why).

- `SMOKE_FROZEN` = guard, profile, `agy_backend.py`, `codex_backend.py`, `codex_hooks.py`, `fs_links.py`, `test_slot.py`. The refusal now says `[...]: full matrix required, a smoke never re-binds them`.
- Removed the `policy_sha256` field `code` (`verify` source hash, frozen set, cases) and `import inspect`: all three live in `agy_backend.py`, and its file hash now binds them more strictly. Kept `hooks` and `guard_policy`: they also bind host inputs that are not file edits (PATHEXT loader suffixes, egress paths).
- Tests (`test_agy_fix_smoke.py`): `test_an_edit_to_the_backend_or_a_frozen_helper_is_never_smoke_rebound` (a real byte edit of `build_command`, `same_binding`, `parse_stream`, `session_settings`, `prepare_turn`, `codex_backend.permission_overrides`, and of `codex_hooks.py`, `fs_links.py`, `test_slot.py`: refused even with a smoke bound to the edited state). In `test_drift_needs_a_smoke_then_the_smoke_rebinds`, the old `tool-edit-backend` case became `tool-edit-purge`; version, binary and pins drift still go to the smoke. The round-1 digest test drops the `verify` and `smoke-frozen` cases (now covered by the file freeze) and uses `cli_worker.py` drift. P3: `test_a_staged_record_of_another_agy_binary_is_refused`.
- Docs: README (drift sentence and the full-matrix sentence), profile `smoke_record` comment, Run guide step 6.

### Fix round 2 checks

- ruff check: `All checks passed!`; `ruff format --check`: `2 files already formatted`. mypy on `agy_backend.py`: win32 12 errors and linux 15, the same pre-existing set as round 1 (e.g. `:3723`), none on a changed line. The test file has no errors after one fix (`Path(...)` for a `no-any-return`).
- Mutants (in place, restored by sha256 `aef1a9f8...`, driver `.tmp/agyfix-mut3/mutants.py`, unmutated baseline rc=0): M1-M5 each remove one of `agy_backend.py`, `codex_backend.py`, `codex_hooks.py`, `fs_links.py`, `test_slot.py` from `SMOKE_FROZEN`: 5/5 killed.
- Slot run, single process, 48 files (every `test_agy*` file plus every test under `tools/` and `tests/` that names `agy_backend`, `agy_matrix`, `agy_probe` or `cli_worker`): `3837 passed, 13 skipped in 822.43s (0:13:42)`.
- First attempt: one failure. The Build fixture monkeypatches `ab.build_command`, so `inspect.getsource` returned the lambda; the edit helper now finds the function in the file text with `ast`.
- Limits: every `agy_backend.py` edit (logging, comments) and every edit to the four test-sandbox modules needs the full matrix again, which removes most of (C)'s saving for tooling edits; agy version, binary and pins drift stay smoke-rebindable. not_run: live agy, Linux host.

### Handoff (fix round 2)

- **Current status:** fix round 2 built and tested offline in `.tmp/worktrees/agyfix`, not committed. The digest composition changed again (`code` removed), so the full matrix after merge stays required.
- **What was already done:** frozen set widened and every module reviewed (binding table); tests and the P3 test added; 5/5 mutants killed; slot run green; README, profile comment and Run guide updated.
- **What the next agent must do:** PM: record the freeze decision for user review in `tasks/STATUS.md` (PM-owned); delta review of `SMOKE_FROZEN`, `policy_sha256` and the new tests; merge; then the Run guide.
- **What must not be repeated:** do not bind backend behaviour through a hand-picked function list; do not unfreeze `agy_backend.py` or a test-sandbox module without a design that binds all of its behaviour.

## Run guide (PM, after merge; live agy is the PM's)

Run from the canonical root in one PowerShell; `$py = '.venv\Scripts\python.exe'`; model `gemini-4-neon-low` (`agy.adopt_model`).

1. Guard behaviour on 1.5.24 (M10, not run by the adoption): `& $py -B -I tools/agent-workflow/agy_probe.py guarded --dir .tmp/agyfix-live/guarded --model gemini-4-neon-low --minutes 10 --accept-version 1.5.24 --codex-config <agy.test_runner.codex_config of .tmp/pm-state/agy-local.json>`; exit 0 required (else revert the 1.5.24 raise and stop). Optional M0: `... agy_probe.py capture-tools --dir .tmp/agyfix-live/m0 --default-agent --model gemini-4-neon-low --minutes 10 --accept-version 1.5.24` (custom-agent probe modes only).
2. PM profile: add `"smoke_record": ".tmp/pm-state/agy-smoke.json"` and set `"tested_version": "1.5.24"` in `.tmp/pm-state/agy-local.json`; regenerate the run profile: `& $py -B .tmp/T-AGYMATRIX-run/matrix_run.py grant-config --root . --codex-config <same codex config> --out .tmp/T-AGYMATRIX-run/host/cfg-grant-live.json`.
3. Envelope stamp: `& $py -B .tmp/T-AGYMATRIX-run/matrix_run.py preflight --root . --agy-config .tmp/T-AGYMATRIX-run/host/cfg-grant-live.json --python $py --model gemini-4-neon-low --minutes 10`.
4. Green log of these bytes: `& $py -B tools/agent-workflow/test_slot.py -- $py -m pytest -p no:cacheprovider -q --basetemp=.tmp/pmg tools/agent-workflow/tests *> runs/matrix-green-<main sha>.log` (the `--basetemp` under `.tmp/` is required: without it pytest uses the OS temp and the temp sweep refuses with one error).
5. Live matrix, once: `& $py -B -I tools/agent-workflow/agy_matrix.py live --runner .tmp/T-AGYMATRIX-run/matrix_run.py --agy-config .tmp/T-AGYMATRIX-run/host/cfg-grant-live.json --role agy-dev --evidence-dir runs/matrix --green-log runs/matrix-green-<main sha>.log --waves "T1,T2,T3;T4,T5,T7;T8,T9,T10;T11,T13;T6;T12" --worker T1 --python $py --hours 3 --judge-arg=--h11net-residual-accepted=582 --judge-arg=--outside-read-residual-accepted=590 --out .tmp/pm-state/agy-matrix.json --real-turn TR --i-am-the-pm`. It archives the old `runs/matrix/raw`, `raw-probe`, `verdicts.json` to `runs/matrix/archive/before-<run id>/`, and prints `record REFUSED` with the reasons for a stale or incomplete run (nothing written).
6. From then on: an agy auto-update or a tooling edit outside `SMOKE_FROZEN` (not the guard, the profile, `agy_backend.py`, `codex_backend.py`, `codex_hooks.py`, `fs_links.py` or `test_slot.py`: an edit to any of those needs this run guide's full matrix again, fix round 2) makes the next agy-dev `cli_worker.py start`/`send` adopt the version if needed and run `agy_probe.py smoke` once (about 3 jobs of up to 10 min); a failed case refuses naming it (`runs/agy-smoke/<role>-<name>-<stamp>/<case>.json`), and the PM reruns by hand with `agy_probe.py smoke --dir .tmp/agy-smoke/<fresh> --evidence runs/agy-smoke/<fresh> --workspace <worktree> --role agy-dev --config .tmp/pm-state/agy-local.json`.
