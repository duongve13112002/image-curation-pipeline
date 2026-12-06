# T-AGYFAST: fast, safe per-version agy test

R-IDs: R-040; decisions 676, 703, 704, 709, 726, 727 (727 refined 06/12 08:51: an agy version bump runs only the
adoption probe; the full live matrix runs only when our own guard or worker code changes).

## Step 0 (approved by the user, "Ok nha", decision 727 refined)

1. **Unknowns and failure modes:** (a) after a passing adoption the live-matrix record still binds the old agy
   version, binary and pins digest, so today the turn needs a 3-case live smoke (T-AGYFIX): the version bump must be
   accepted from the adoption alone, but only for the exact binary and pins the adoption wrote (a later hand
   re-measure of another pin must not ride along); (b) concurrent starts each run `agy_probe.py adopt` (no lock,
   T-AGYMATRIX-1206); (c) a refused version is re-probed by every start (quota); (d) a probe timeout or error must
   count as refusal; (e) a waiter must not wait forever; (f) a tool-file edit outside SMOKE_FROZEN (e.g.
   `cli_worker.py`) is smoke-rebindable today, decision 727 wants the full matrix for any change of our code.
2. **Questions (answered by the refined decision 727; none open):** Q1 does a version bump need the smoke? No, the
   adoption probe only. Q2 which code changes need the matrix? Every bound tool file (`tool_sha256` of the record).
3. **Plan:** reuse the adoption record (an optional `pins_sha256` per entry, written by `adopt`), the pins and
   `tool_hashes`; `check_matrix_record` tolerates version, binary and pins drift exactly when an adoption entry holds
   the current binary sha and pins digest; SMOKE_FROZEN = every bound file; `cli_worker.run_adoption` runs under a
   cross-process lock (the registry lock class generalised to a path and a validated wait budget
   `agy.adopt_lock_wait_seconds`), re-reads the record inside the lock, and writes a refusal record (version, binary
   sha, tool-bytes digest, reason) on any failure, timeout included; a refused binary is refused without a probe
   until our tool bytes change or the PM removes the record. Finish: the five goal tests, the touched suites, ruff,
   mypy and 3-10 mutants.

## Task brief

- **Task name:** T-AGYFAST
- **Responsible role:** dev (Claude Code, Opus 5.5, effort set by the PM)
- **Expected output:** brief goal (1)-(3); done check: tests through `test_slot.py`, ruff, mypy, mutants.
- **Constraints:** no live agy run, no commit, no `.secrets/`.

### Research required before code

Project-owned code only (no external API): `agy_probe.adopt`, `agy_backend` (adoption record, pins, matrix record,
smoke), `cli_worker` (agy start path), `RegistryLock`.

### Configuration impact

- New tooling profile key `agy.adopt_lock_wait_seconds` (int seconds, 1..14400, required, no default) in
  `tools/agent-workflow/agy_profiles.json`, validated by `agy_backend.load_agy_config`: how long a start waits for
  another start's adoption before it is refused. No pipeline profile key.
- Derived artifact paths beside `agy.adoption_record`: `<record>.lock` (the adoption lock) and
  `<stem>.refused<suffix>` (the refusal record), both PM custody (outside the workspace, plain files).
- `SMOKE_FROZEN` widened to every bound file (safety-bound, decision 727).

## Steps

1. Backend (`agy_backend.py`): optional `pins_sha256` per adoption entry; `adoption_covers` admits version, binary
   and pins drift of the matrix record only for an entry of the installed binary and current pins digest;
   `SMOKE_FROZEN` = every bound file; refusal record (`refusal_path`, `load_refusal`, `write_refusal`,
   `recorded_refusal`, `tools_digest`); `adoption_lock_path`; key `agy.adopt_lock_wait_seconds`.
2. `agy_probe.adopt` writes `pins_sha256` (digest of the pins file after its write) into the entry.
3. `cli_worker.py`: `RegistryLock` takes a path and a wait budget (registry behaviour unchanged: 600 attempts);
   `run_adoption` = lock, in-lock re-check (adopted binary with current pins: no probe), recorded refusal (no probe),
   else `probe_adoption` once; any failure, launch error or timeout writes the refusal record and refuses naming the
   version and the probe output (failing cells).
4. Profile key and `_comment`, README paragraph, one ORCHESTRATION line; tests (new `test_agy_fast.py`, adapted
   `test_agy_fix_smoke.py` drift fixtures and `test_agy_ver8.py` probe and config tests).

## Completion report

- **Work completed:** brief goals (1)-(3).
- **Result and evidence:** commands from the worktree, venv python, footer env, through `test_slot.py`:
  - `pytest -n 2 test_agy_fast.py test_agy_ver8.py test_agy_fix_smoke.py`: 168 passed; after adding the pins test,
    `test_agy_fast.py`: 18 passed.
  - every other test file importing a changed module (38 files, `test_agy_*`, `test_cli_worker*`, guards, hooks):
    3413 passed, 12 skipped, 434 s.
  - ruff check and format: clean on the 6 changed Python files. mypy on `agy_backend.py`, `cli_worker.py`,
    `agy_probe.py`, `test_agy_fast.py`: 16 errors, all on unchanged lines (adopted_config, ctypes helpers,
    agy_version_gate, two lambdas): pre-existing, none in the diff hunks.
  - mutants (`.tmp/T-AGYFAST/mutants.py`, 10, all KILLED): M1 pins digest ignored, M2 binary ignored, M3 old frozen
    set, M4 refusal ignores tool bytes, M5 no lock, M6 refusal not read, M7 timeout passes, M8 refusal not written,
    M9 no in-lock re-check, M10 entry without pins digest.
- **Important changes and reasons:** see Steps; the smoke stays only for drift no adoption explains (old entries
  without `pins_sha256`, pins re-measured by hand), so nothing weaker than T-AGYFIX admits an unadopted binary.
- **Problems, risks and remaining work:**
  - This change edits frozen files (`agy_backend.py`, `cli_worker.py`, the profile): the current live-matrix record
    is stale by design and the full matrix is needed once after merge (decision 727).
  - The existing 1.5.24 adoption entry has no `pins_sha256`: a future bump from it is unaffected (new entries carry
    it); only a record already drifted on 1.5.24 would still need a smoke.
  - `adopt_lock_wait_seconds: 3660` (adopt timeout plus one minute) is a PM decision pending user review.
  - The refusal record is keyed by binary sha and tool-bytes digest; retrying the same binary under the same code
    needs the PM to delete `.tmp/pm-state/agy-adoption.refused.json`. A refusal from a transient launch error is
    also recorded (conservative, decision 727: an error counts as refusal).
  - `agy_probe.py adopt` run by hand does not take the lock (cli_worker holds it around its own subprocess; taking
    it inside would deadlock): the PM runs a manual adopt only while no agy start is pending.
  - `not_run`: live agy probe or matrix (forbidden here; the PM runs the live probe after merge).

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Where does start adopt? | `tools/agent-workflow/cli_worker.py` `agy_gates`, `run_adoption`, `agy_version_gate` | raw | `pins_drift == ["agy"]` -> `run_adoption`; `agy_version_gate` adopts on `VersionMismatch`; no lock | source-verified |
| What does adopt write? | `tools/agent-workflow/agy_probe.py` `adopt` | raw | probes, then pins (agy entry only), then one adoption entry; exit 0 already adopted (no probe) | source-verified |
| How does the record gate drift? | `agy_backend.check_matrix_record`, `check_turn_record`, `check_smoke` | raw | version, binary, pins and non-frozen tool drift -> smoke; frozen tool drift -> full matrix | source-verified |
| Lock helper | `cli_worker.RegistryLock` | raw | O_EXCL file with pid, token, creation time; dead owner broken; fixed path and 60 s | source-verified |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Wait for another start's adoption | `agy.adopt_lock_wait_seconds` | `load_agy_config` `_int` 1..14400, required | `agy_profiles.json` 3660 | `test_adoption_overrides_load` (7); `test_a_missing_adoption_key_is_refused`, `test_a_bad_adoption_value_is_refused` (0, 14401, "60", True); behaviour `test_a_start_waits_only_its_budget_for_another_adoption` | configurable |
| Lock and refusal file paths | derived from `agy.adoption_record` | custody: no link component, outside the workspace, plain file | `.tmp/pm-state/agy-adoption.json.lock`, `.refused.json` | refusal: `test_a_malformed_refusal_record_refuses_without_a_probe` | artifact-bound |
| Probe timeout | `agy.adopt_timeout_seconds` (existing) | existing | 3600 | `test_a_probe_timeout_or_launch_error_is_a_recorded_refusal`, `test_run_adoption_refuses_on_exit_and_on_timeout` | configurable |
| `REFUSAL_SCHEMA = 1`, `REFUSAL_KEYS` | none | exact shape on load | n/a | malformed record test | protocol-bound |
| `REFUSAL_REASON_CHARS = 4000` | none | tail bound of stored text | n/a | n/a (bound) | protocol-bound |
| `REGISTRY_LOCK_ATTEMPTS = 600`, `LOCK_POLL_SECONDS = 0.1` | none | the registry lock's existing values, named | n/a | existing `test_cli_worker_identity` lock tests | protocol-bound |
| `SMOKE_FROZEN` = all bound files | none | decision 727 | n/a | `test_every_bound_file_is_frozen`, `test_a_tool_bytes_change_still_needs_the_full_matrix` | safety-bound |
| Optional `pins_sha256` in adoption entries | adoption record (PM-owned) | 64 lowercase hex | written by `agy_probe adopt` | `test_the_adoption_entry_binds_the_pins_it_wrote`, `test_an_adoption_entry_pins_digest_is_validated` | artifact-bound |

No pipeline profile key changed (configs sweep, digest pins, `test_config_key_effect`, `test_evidence_hash_scopes`,
`test_json_depth` not applicable).

## Handoff

- **Current status:** implemented and tested in the worktree; not committed.
- **What was already done:** backend, probe, cli_worker, profile key, docs, tests, 10 mutants (all killed).
- **What the next agent must do:** review (lifecycle/concurrency: Claude per PM_POLICY D); after merge the PM runs
  the live adoption probe on the installed agy and, since frozen files changed, the full live matrix once.
- **What must not be repeated:** do not re-probe 1.5.25 expecting another result; do not add the lock inside
  `agy_probe.py adopt` (deadlock with the cli_worker holder).

## Fail-closed hook feasibility

1. **Already built, 0 lines to change:** `hooks/agy_guard.py:1644-1665` `main` catches `BaseException` (argv, policy, stdin, decision) and prints a deny with exit 0 (`failed`, :1608). The `Deadline` watchdog (:1612-1641) prints the deny and calls `os._exit(0)` after `agy.hook_deadline_seconds`, which `agy_backend.py:2186` forces below `agy.hook_timeout_seconds` (the `timeout` of the hook entry, :3335). Our guard never exits 1 and answers before agy's timeout once its own code runs.
2. **Residuals no change on our side can cover (agy 1.5.25 fails open on each):** the interpreter fails to start (missing or replaced exe, DLL or venv fault); a syntax or import error before `main` (module imports :35-50 and module-level code run outside the `try`); the process is killed (OOM, Job or console kill) or crashes natively; startup alone exceeds agy's timeout on an overloaded host (the watchdog starts only in `main`, :1654); stdout is closed or the write fails, so agy gets no answer.
3. **Adoption probe:** `hookfail` tests agy itself, not our guard. It installs its own broken hook, `FAIL_HOOK` (`agy_probe.py:345-351`: exit 1, or sleep 120 s against `"timeout": 3`, :447-452), as the only hook and passes only if agy blocks the read (:901-908). So `hookfail-exit` and `hookfail-timeout` stay exit 3 on 1.5.25 whatever our hook does. 1.5.25 can pass adoption only through a user decision to change the criterion (for example, accept agy's fail-open because our guard is fail-closed, as a residual for the cases in item 2). That decision weakens containment and is the user's to take, not a code fix.

## Review reviewer-claude (diff-only, Step 0 approved)

**Verdict: PASS** (no P0-P2). Read: full diff, `agy_probe.adopt`, `check_matrix_record`, `run_adoption`/`probe_adoption`, `agy_gates`, `agy_version_gate`, `RegistryLock`, `load_adoption`, `query_runner`, the new tests. Paths hunted, all closed by the code: (1) an unadopted or refused binary runs only via the contained probe or `--version` query; `agy_gates` calls `run_adoption` on pins drift before `preflight`/record gate, `agy_version_gate` before any smoke, and `adopted_config` still refuses an unadopted version afterwards (fail closed). (2) A stale entry is not accepted: `adoption_covers` needs this binary's sha and `pins_sha256` equal to the whole current pins file (an entry without it, or a re-measured pin, explains nothing); any tool-byte change is stale because `SMOKE_FROZEN` = all bound files. (3) Lock: same O_EXCL/pid/token protocol on a separate path, deadline-only wait (validated 1..14400), released in `__exit__` on every exit, dead owner broken; the child `agy_probe adopt` takes no lock, the registry lock is not held around `run_adoption`, so no deadlock. (4) A timeout, launch error or non-zero exit returns a reason string, never `None`; `run_adoption` writes the refusal before refusing. (5) The refusal is keyed by binary sha and tool digest, so a newer binary is probed again; a malformed record blocks until the PM removes it (conservative, by design).

Findings:
- P3 test gap, `tests/test_agy_fast.py:240`: `test_a_refusal_is_probed_again_after_our_tool_bytes_or_the_binary_change` changes only `h.tools`; `BINARY` is a constant lambda, so the rule "a newer binary is not blocked by the refusal" (`agy_backend.py` `recorded_refusal`, `found["agy_sha256"] != binary`) is not proven. Mutant: drop that comparison and the suite stays green. Reading shows the code is right. Minimal fix: set `_sha256` to return another value after the refusal and assert 2 probes.
- P3 nit, `agy_backend.py` `check_matrix_record`: `if changed: drifted(...)` is now unreachable (every changed bound file is frozen, so `stale` raises first); harmless dead code.
- P3 residual (documented): `agy_probe.py adopt` run by hand bypasses the lock; the adoption entry binds no tool-bytes digest, so an adoption measured under other code bytes still explains a bump when the record's bytes are current (the guard row is a code constant, so impact is marginal).

Tests: I queued `test_agy_fast.py` through `test_slot.py` (short basetemp); it stayed at "waiting for one of 2 test slots" for about 25 minutes (other sessions), and the first 3-file run was killed by the 10-minute background limit with no output. I therefore did not re-run the suites; the builder's counts (18 / 168 / 3413 passed, 10 mutants killed) are unverified by me. Probes used: 0. Nothing left running (queued job stopped, see below).
