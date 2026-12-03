# T-AF-02: Storage orphan-claim recovery

## Task brief

- **Goal:** Recover orphan claims safely with increasing fencing tokens (F-068; R-030, R-031, R-032; decisions 671, 672, 675, 678, 685, 686).
- **Responsible role:** Implementer. **Status:** IMPLEMENTING; legacy policy clarified, recovery and fencing remain incomplete.
- **Scope:** storage authority and callers, lease profile and tests, this task file. No commit, GPU, network, downloads, paid calls or apply execution.
- **Done check:** reproduction and recovery/concurrency/fencing tests; 3–8 killed mutants with import origin; mypy on both platforms; ruff; affected fast tests; configuration audit and handoff.
- **Step budget / limit:** about 70 calls / two hours, excluding slot waits.
- **Ignored evidence:** `tests/audit_repro/av01/test_f_068.py` was supplied from an external worktree scratch reproduction; its scenario is copied into `tests/storage/test_prior_boot_claim_recovery.py`.

## Step 0 (approved in assignment)

**Root cause:** `CustodyRegistry.claims` reclaims only if `row.node == self.node` and `_gone(row.pid)`. The reproduction writes a version 2 claim whose node is `prior-boot`, with a dead PID. It remains unsettled.

**Unknowns and failure modes:** legacy node values cannot identify host and boot separately. On Linux `_node` hashes boot ID and PID namespace; on Windows it hashes MachineGuid, so neither encoding preserves the requested pair. A PID proven dead locally says nothing about the same PID on another host. Concurrent recovery and a pre-existing asynchronous write need atomic fencing at the storage mutation itself; `StorageBackend` offers atomic whole-object writes but no compare-and-swap or conditional publication. Monotonic deadlines cannot be compared across boots/hosts.

**Resolved by PM, decision 675:** Legacy claims without host/boot evidence remain blocked unless owner death is proven or a recorded creation time establishes lease expiry. If no creation time is recorded, report the claim path and a manual recovery step. The original red test expected recovery of an opaque legacy node without evidence; that expectation is superseded. The prior-boot scenario must instead include explicit host and boot evidence, with a legacy refusal counter-test.

**Plan:** (1) inspect claims, gates, storage callers and backend publication; (2) document configuration and sweep before runtime changes; (3) implement only with safe owner evidence and atomic fencing; (4) run specified tests, mutants, static checks and handoff. Finish only when all done checks pass. Step 0 was approved by the assignment.

**Fencing options (continuation 2):** (A) put the current epoch and shard state in one atomic compare-and-swap object; recovery replaces that object with epoch+1 and the unchanged committed state, and publication succeeds only if the same object still has the issuer's epoch. This requires backend-verified conditional writes and equivalent cross-process filesystem locking, and migration of existing state. (B) immutable epoch-named state plus a reader-visible epoch: readers must avoid accepting an old in-flight write after takeover while still preserving the last previously committed state; this also needs a safely elected, durable epoch and migration. (C) reread a separate claim immediately before an ordinary replace: rejected because an issuer can pause between the check and replace. Recommend A: it gives one linearization point for takeover and state publication and preserves the last committed state. The existing object backend uses unconditional managed uploads, and a separate claim read plus `os.replace` is not a conditional commit. Backend capabilities, all mutation sites and mixed-version migration still need implementation and verification before reclaim is enabled.

### Research required before code

Inspect `src/curation/storage/authority.py`, `layer.py`, `shards.py`, backend and tests; `docs/execution.md`; installed platform APIs for boot identity. API boot-identity research remains not_run: no runtime implementation was made.

### Configuration impact

Required new operational value: lease length, validated positive finite profile field in `curation.profile.approval` / `curation.storage.settings.StorageSettings`, declared in example profiles; must be passed to every `CustodyRegistry` and `WriteAuthority` construction and tested for override and refusal. Cross-host clock basis and renewal protocol also need specification. Existing `storage.map_timeout_s` controls admission wait and must not silently become the lease. Existing scratch path identifies the gate root. Other model, provider, device, inference and resource settings are unaffected. No runtime edits made.

### Claim and fence sweep

| Path | Who may recover | Proof of owner death | Fencing | Verdict |
|---|---|---|---|---|
| `authority.py` `claims` / `admit` | Any registry, through `_recoverable` | v4: same host and (PID gone or boot differs), or lease past `created`; legacy: same node dead PID only | `recover` writes an exclusive revocation marker with a higher epoch | **Fixed:** prior boot, dead PID and lease recovered; live local owner refused; legacy stays blocked with the manual step |
| `authority.py` `register_worker` / `claim` | Registry scans worker, prepare, publish, sweep | Same as above (claims are version 4) | Each claim carries host, boot, creation time and epoch (`_floor()+1`) | **Fixed** (epoch unique only under no concurrent issue; equal epochs are harmless, see Limits) |
| `authority.py` `check`, `abandon`, `close` | Issuer controls its gate | Gate byte and process | Local gate byte; `verify()` adds the durable marker and claim re-read | **Fixed** for shard publication; `check` alone is still local |
| `layer.py` construction / `open` / sweep | Registry admission before use | Delegates to authority | `settings.claim_lease_s` passed to all three constructions | **Fixed** (read-only registry, writer, worker) |
| `shards.py` prepare and publish | Authority through claim | Delegates to authority | State writer has `precondition = authority.verify(target)` run by the backend before the object is visible | **Fixed** for the state file; data files of an attempt are never trusted until a state names them |
| `base.py` / `posix.py` / `object_store.py` writers | Callers through backend | Not applicable | `AtomicWriter.precondition` hook; posix `_commit` calls it just before `os.replace`; object `_commit` just before the upload; posix `create_exclusive` (hard link) | **Fixed** for posix; **limit** for object (no conditional put through `upload_file`) |
| `concepts/schedule.py`, `ground_truth/build.py`, `layer.py` sweep (other `claim` users) | Same registry | Same | Claim carries epoch; no publication hook | **Not changed:** they mutate under a claim but publish no state file; a stale holder there is bounded by the lease only (noticed, not done) |

## Steps

1. Inspected F-068 reproduction, claim implementation, gate checks, core storage callers and backend interface. Identified incompatible legacy proof and atomic publication constraints.
2. PM clarified the legacy policy and superseded the original red expectation. Added a legacy refusal counter-test; the explicit host/boot prior-boot reproduction remains to implement.
3. Added an actionable error for unprovable foreign-node legacy claims on both admission paths. Targeted tests and static checks passed; no recovery or fencing protocol was implemented.
4. Evaluated conditional publication options and selected single-object compare-and-swap as the design to pursue. Added a strict expected-failure regression that fences the issuer between its authority check and state commit; running it with `--runxfail` confirmed the stale commit does not raise.

## Completion report

- **Work completed:** `src/curation/storage/authority.py` reports the claim key and manual recovery instruction for unknown legacy nodes on admission and claim; `tests/storage/test_prior_boot_claim_recovery.py` tests both paths. No automatic recovery was added.
- **Result and evidence:** Final bytes: project venv `python -B tools/agent-workflow/test_slot.py -- python -m pytest tests/storage/test_prior_boot_claim_recovery.py tests/storage/test_writer_authority.py tests/storage/test_live_fence.py tests/cli/test_fix3_structure.py -q --tb=line -p no:cacheprovider --basetemp=.tmp/pmb/af02`: **44 passed, 1 xfailed in 12.91s**. Running `tests/storage/test_prior_boot_claim_recovery.py::test_fenced_writer_cannot_publish_after_authority_check` with `--runxfail` through the slot gives **1 failed**: `DID NOT RAISE CommitError` (0.99s). Project venv `python -m ruff check src/curation/storage/authority.py tests/storage/test_prior_boot_claim_recovery.py`: `All checks passed!`; `python -m ruff format --check` on the same files: `2 files already formatted`; `python -m mypy src/curation/storage/authority.py` and `python -m mypy --platform linux src/curation/storage/authority.py`: each `Success: no issues found in 1 source file`.
- **Important changes and reasons:** No automatic legacy reclaim: the record has no information distinguishing a prior boot from a foreign live host. Explicit boot/host claim format and prior-boot reproduction remain unimplemented.
- **Problems, risks and remaining work:** Need fencing that atomically rejects stale in-flight commits, a durable monotonic token, lease configuration and all associated tests; no passing acceptance claimed. Full sweep, installed boot API verification, PM importer file list and broad fast tests remain open. Mutants 0 run (required 3–8); object store and multi-host not_run as directed. A botocore service-model inspection command was blocked by the PreToolUse `inline_interp` shell guard; its conditional-write support was not verified.

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Legacy node proof | `src/curation/storage/authority.py`, current worktree | raw | Node hash omits recoverable host/boot pair; PID check is local. | source-verified |
| Backend conditional write | `src/curation/storage/base.py`, current worktree | raw | Backend protocol has atomic writer, no conditional write method. | source-verified |
| Reproduction | `tests/storage/test_prior_boot_claim_recovery.py` | raw | A v2 record says only `prior-boot` and an exited local PID. | source-verified |
| Windows/Linux boot identity | installed platform APIs | not_run | Requires investigation before implementation. | assumption |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Lease expiry | Not implemented | not_run | not_run | not_run | configurable; open defect |
| Legacy claim refusal and manual recovery instruction | Not configurable; safety behavior | Existing claim decoding | Not applicable | `test_legacy_claim_without_owner_evidence_requires_manual_recovery` | protocol-bound versions, safety-bound refusal |

## Build (Claude)

**Design (what shipped).**
- Claim version 4 adds `host` (machine GUID, or hostname plus PID namespace on Linux), `boot` (Linux `boot_id`; Windows Prefetch `BootId`, "" when unreadable), `created` (wall time) and `epoch`. Versions 1-3 stay legacy: only a same-node dead PID recovers them, otherwise the actionable refusal stays.
- `CustodyRegistry._recoverable`: live owner on this host and boot is never recoverable; same host with a dead PID or a different boot is recoverable (object backend: worker claims only, because an upload may still land); any other owner is recoverable once `storage.claim_lease_s` has passed since `created`.
- `recover(key, row)`: exclusive-creates `registry/custody-revoked/<claim name>` holding the next epoch (`_floor()+1`, above every live claim and marker), then removes the claim. Posix election is `PosixBackend.create_exclusive` (hard link of an fsynced temporary): of two concurrent recoverers one returns True.
- Stale-write refusal at the publication step: `AtomicWriter.precondition`; `ShardWriter._publish` sets it to `WriteAuthority.verify(state_key)`; posix `_commit` runs it after the fsync, immediately before `os.replace`; the object writer runs it immediately before the upload. `verify` refuses on a local fence, a revocation marker, a missing claim or a changed epoch, for every claim the authority holds on the target (prepare and publish).
- Rejected: compare-and-swap on a combined epoch-and-state object (design A) needs a conditional put and a state-format migration; not available (below). Epoch-named state (B) needs reader changes.

**Research evidence (conditional writes).**

| Question | Source | Finding | Class |
|---|---|---|---|
| Can the object backend's upload carry If-Match or If-None-Match? | `.venv/Lib/site-packages/s3transfer/manager.py` `ALLOWED_UPLOAD_ARGS` (lines 204-217), grep of `s3transfer` and `botocore/*.py` for `IfMatch`/`IfNoneMatch` | `upload_file` ExtraArgs accept only `CopySourceIf*`; no conditional put argument on the upload path | source-verified |
| Does the botocore S3 service model define `PutObject` `IfMatch`/`IfNoneMatch`? | `botocore/data/s3/2006-03-01/service-2.json.gz` | the model is gzip-compressed; the Read/Grep tools cannot open it and inline Python is barred | not_run |
| Windows boot identity | `HKLM\SYSTEM\CurrentControlSet\Control\Session Manager\Memory Management\PrefetchParameters\BootId` read by a scratch script on the dev machine (value present, REG_DWORD) | present here; Microsoft does not document it as a contract | experiment, assumption beyond this machine |

**Limits (decision 613; accepted, with test where stated).**
1. Residual window: the revocation check and the replace (posix) or upload (object) are two operations. On posix it is one syscall after the check; on the object backend it is the upload duration. A holder paused exactly there still publishes. Closing it needs a conditional put on the claim or state object. The object backend and a backend without `create_exclusive` are covered by `test_backend_without_exclusive_create_both_recoverers_win` and `test_object_backend_publish_claim_waits_for_the_lease` (an object-store publish claim is recovered only after the lease, so an in-flight upload has had that long to land).
2. Lease is wall-clock from the recorded creation time with no renewal: it must exceed the longest claim life, clock skew between hosts and an in-flight upload. A live owner on another host past the lease is fenced, not waited for. The dev value 3600 is a PM decision pending user review.
3. Without `create_exclusive` (object store) two recoverers may both win; each writes a later epoch and each still fences the owner.
4. Epochs are not unique under concurrent issue (two claims may share one); recovery epochs are strictly above the recovered claim's, which is what fencing needs.
5. A PID reused by another process looks alive. With both boots known and equal the claim stays blocked until that PID exits or the boot changes, whatever the lease (safe direction; the refusal names the claim and the manual removal). With a boot unknown on either side (fix round 1) it is recoverable once `storage.claim_lease_s` has passed since `created`.
6. Other `claim` users (`concepts/schedule.py`, `ground_truth/build.py`, sweep) have no publication hook; see the sweep row.

**Mutants** (scratch copy of `src/curation` about 6 MB under `.tmp/af02/mut`, runner `.tmp/af02/mutants.py`, `-o pythonpath=` the copy, import origin of `curation.storage.authority` asserted to be the scratch path before each run): 8 of 8 killed by `tests/storage/test_prior_boot_claim_recovery.py`: M1 boot compare `!=`→`==`; M2 lease `>=`→`<`; M3 revocation marker check inverted; M4 election always wins; M5 posix `_verify()` removed (the race regression fails); M6 live local owner treated as dead; M7 lease bound `open_=False` (zero accepted); M8 `held` registration removed.

**Tests (new, `tests/storage/test_prior_boot_claim_recovery.py`, 34 passed):** prior-boot recovery with a higher epoch; same-boot dead PID; live owner refused past the lease; other host refused before and recovered after the lease; lease value is the profile value; stale holder refused after recovery (no state written); two concurrent recoverers, one wins; epoch increases across nested claims; no-exclusive backend limit; object publish claim waits for the lease; legacy claim blocked; the race regression (xfail removed, passes); precondition failure leaves no object or temporary; `create_exclusive` keeps the first content; lease override reaches the authority; lease refusal (8 bad values plus missing); registry refusal; v4 claim round-trip (Hypothesis) and invalid-field refusal.

**Static checks (final bytes).** `python -m mypy` and `python -m mypy --platform linux`: `Success: no issues found in 757 source files` each. `ruff check src/curation/storage tests/storage experiments/e2elarge`: `All checks passed!`; `ruff format` applied to the changed storage files and tests (2 files reformatted by it, rest unchanged).

**Profile and test wiring changed for the new required key:** `storage.claim_lease_s` in `profile/model.py`, `profile/reads.py` (read rule and `UNHASHED_CLOCKS`, so it never enters a stage hash), generated `contracts/schemas/profile.v0.schema.json` (regenerated with `python -m curation.profile.export --write`; drift test), `configs/curation.example.yaml` (`deploy_required`), `configs/curation.dev.example.yaml` (3600), the three `experiments/e2elarge/corpus.*.yaml`, `experiments/e2elarge/spec.py` (identity excludes it like `map_timeout_s`), and the test helpers that build a `storage` block (`storage_helpers`, `stage_helpers`, `fit_helpers`, `gt_helpers`, `cli_helpers`, `profile_helpers`, two fit tests).

**PM selection of test files for the later run:** `tests/storage/test_prior_boot_claim_recovery.py`, `tests/storage/test_writer_authority.py`, `tests/storage/test_live_fence.py`, `tests/profile/test_config_key_effect.py`, `tests/profile/test_schema_export.py`, the configs sweep and digest-pin suites, `tests/cli/test_fix3_structure.py`, plus every test importing `curation.storage` or `curation.profile` (whole `tests/storage`, `tests/profile`, `tests/fit`, `tests/stages`, `tests/ground_truth`, `experiments/e2elarge`).

**Noticed, not done:** the botocore service model stays unread (gzip); live object-store conditional put and multi-host runs are `not_run`.

### Configuration audit (final)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Claim lease | `storage.claim_lease_s` → `StorageSettings.claim_lease_s` → `CustodyRegistry.lease` (Storage open, read-only registry, worker) | `_num` positive finite; schema number > 0 or `deploy_required`; registry refuses non-positive, bool, inf, nan | `configs/curation.example.yaml` (`deploy_required`), `configs/curation.dev.example.yaml` (3600) | `test_claim_lease_override_reaches_the_authority`, `test_lease_value_is_the_profile_value`; `test_claim_lease_refusal`, `test_registry_refuses_a_bad_lease` | configurable |
| Host and boot identity | Platform probes `_host`, `_boot` (not user values) | Claim decode: host is 64 hex, boot at most 128 characters | not applicable | `test_prior_boot_claim_is_recovered_with_a_higher_epoch`; `test_v4_claim_invalid_fields_are_refused` | protocol-bound (`HOST_ID`, `BOOT_ID_MAX`) |
| Revocation directory `registry/custody-revoked` and claim format versions | Fixed layout | Claim decode | not applicable | recovery and stale-publication tests | protocol-bound |
| Object backend recovers only worker claims on a dead PID | Backend capability, not a deployment choice | n/a | n/a | `test_object_backend_publish_claim_waits_for_the_lease` | safety-bound (kept from the previous rule) |
| Legacy claim refusal | Safety behavior | Claim decode | n/a | `test_legacy_claim_without_owner_evidence_requires_manual_recovery` | safety-bound |

### Final test runs (slot commands, project venv, `-p no:cacheprovider`)

- `tests/storage` (`-n 2`): 820 passed, 4 skipped, 1 failed: my own `test_v4_claim_roundtrip` (a Hypothesis `characters()` argument mix-up). Fixed.
- `tests/storage/test_prior_boot_claim_recovery.py`, `test_writer_authority.py`, `test_live_fence.py`, `tests/profile/test_schema_export.py`, `tests/profile/test_config_key_effect.py`: **683 passed** (final bytes; includes the fixed roundtrip test and the schema drift test after `profile.v0.schema.json` was regenerated).
- Whole-profile hash pins moved by design (the new key is an unhashed clock, so only whole-profile hashes change; `PIN_STAGE_INPUTS`, `E2E_STAGE` and the S8 inputs did not): re-pinned `WITH_CLOCKS` (4 profiles) and the legacy `del` in `tests/profile/test_t030p3_schedule_profile.py`, `E2E_CONFIG` in `tests/profile/test_t032_fix1_identity.py`, `PIN_CONFIG_HASH` in `tests/fit/test_probe_confirm_pins.py` (new values from `.tmp/af02/hashes.py`).
- Final: `test_t030p3_schedule_profile`, `test_t032_fix1_identity`, `test_gpustart_profile`, `test_e2elarge_profiles`, `test_probe_confirm_pins`, `test_kwhold_confirm`, `test_production_loader_guard`, `tests/decision/test_s8_settings.py`, `test_production_ingestion_cli`, `experiments/e2elarge/test_spec_split.py`, `tests/cli/test_fix3_structure.py`: **415 passed** (81 s).
- Two wider runs (all of `tests/profile` plus `tests/fit`, `tests/stages`, `tests/ground_truth`, `experiments/e2elarge`, `tests/cli`) were started and stopped by PID after hours of slot and CPU contention from other workers (about 3-10% progress): **`not_run` to completion**. The first partial run passed 1818 tests of `tests/storage` and `tests/profile` before it hit the (since fixed) schema drift. The PM's later run covers the remainder: `tests/profile` (whole), `tests/fit`, `tests/stages`, `tests/ground_truth`, `tests/cli`, `experiments/e2elarge`, `tests/gpu_pass`.
- `not_run`: live object store (and any conditional put), multi-host (host identity, clock skew, other-host recovery are simulated by planting a claim with another host id), Linux execution of `_host`/`_boot` (mypy `--platform linux` only).
- Scratch removed (`.tmp/af02/mut`, `.tmp/pmb/af02*`); kept `.tmp/af02/mutants.py`, `hashes.py`, `run3.txt`.

## Fix round 1 (Claude, after the agy and Claude reviews; decisions 613, 672, 685, 686)

**Class sweep** (callers of the changed functions; all in `src/curation`, grep verified):

| Function | Callers | Verdict |
|---|---|---|
| `_host`, `_boot`, `_node` | only `CustodyRegistry.__init__` | `_host` and `_node` now fail closed through `_read`; `_boot` returns "" |
| `_recoverable` | only `CustodyRegistry.claims` (used by `admit` and `claim`) | one rule change, one call site |
| `create_exclusive` | only `CustodyRegistry.recover` (posix; the object backend has none) | `recover` wraps any `OSError` |
| `WriteAuthority.verify` | only `ShardWriter._publish` (precondition of the state writer) | check now tested |

**Per finding:**

| Finding | Change | Test (fails on the old behaviour; mutant that restores it) |
|---|---|---|
| agy F1 (P2) | `_recoverable`: same host with a boot unknown on either side and a live PID is recoverable after the lease (`return False if known else self._expired(row)`); both boots known and equal stays never recoverable; dead PID or differing known boots unchanged | `test_live_pid_with_an_unknown_boot_waits_for_the_lease` (3 cases) / M1; `test_live_pid_with_known_equal_boots_is_never_recoverable` |
| agy F2 (P2) | Linux `_host` identity is hostname, PID namespace and the machine id from `_machine_id()` (`/etc/machine-id`, else `/var/lib/dbus/machine-id`); if neither is readable the identity is the old hostname plus namespace and the code comment says two same-hostname root-namespace machines then collide. Claim version stays 4 and the digest stays 64 hex; a claim written before the upgrade looks foreign (different digest) and waits for the lease, then is recovered | `test_linux_host_identity_separates_machines_by_machine_id`, `test_machine_id_reader_falls_back_to_the_dbus_copy` (monkeypatched readers) / M2 |
| agy F3 (P3) | Chosen: fail closed. `_host` and `_node` read every input through `_read`, which turns `OSError`/`UnicodeError` into `CommitError("cannot read <input> ...; data root refused")`. Reason: the recovery rules compare identities, so a partial or guessed identity (using only the inputs that were read) could make two hosts equal. `_boot` catches `(OSError, UnicodeError)` on both platforms and returns "" | `test_unreadable_host_input_refuses_with_a_named_input` (3 errors; patches the platform's input) / M3; `test_boot_identity_with_an_undecodable_value_is_unknown` / M4 |
| agy F4 = Claude F3 (P3) | test only | `test_object_writer_refuses_a_stale_holder` (moto `object_store` fixture, recovery from another host with lease 1e-6 while the writer is open; `CommitError`, no state, no uploaded object) / M7 |
| Claude F1 (P3) | Limit 5 corrected above; `_unsettled` refusal for a live local owner now names the claim and the manual step ("wait for that process to exit, or ... manually remove claim <key>") | `test_live_pid_with_known_equal_boots_is_never_recoverable` / M8 |
| Claude F2 (P3) | kept (reachable: a claim rewritten under the same key); tested | `test_claim_rewritten_under_the_same_key_refuses_publication` (other session, other epoch) / M6 |
| Claude F4 (P3) | `recover` turns any `OSError` from `create_exclusive` (including a refused hard link) into `CommitError` naming the claim and the manual removal; no fallback, claim and marker untouched. Done in `recover`, which knows the claim key; posix `create_exclusive` stays generic | `test_filesystem_refusing_hard_links_fails_closed_with_the_claim_named` / M5 |
| Claude F5 | no change (assumption labelled) | none |

**Mutants (8 of 8 killed)** by `tests/storage/test_prior_boot_claim_recovery.py` on a scratch copy of `src/curation` (runner `.tmp/af02f/mutants.py`, `-o pythonpath=` the copy, import origin of `curation.storage.authority` asserted to be the scratch path each run; each mutant restores the pre-fix behaviour): M1 unknown boot never lease-recoverable; M2 machine id dropped; M3 unreadable input raises raw; M4 `_boot` misses `UnicodeError`; M5 marker `OSError` not wrapped; M6 changed-owner check removed; M7 object writer `_verify` removed; M8 manual step dropped from the refusal.

**Checks (final bytes):** `python -m mypy` and `python -m mypy --platform linux`: `Success: no issues found in 757 source files` each. `ruff check src/curation/storage tests/storage`: `All checks passed!`; `ruff format src/curation/storage tests/storage`: `65 files left unchanged` (after one formatting pass). One slot command: `tests/storage/test_prior_boot_claim_recovery.py tests/storage/test_writer_authority.py tests/storage/test_live_fence.py`: **83 passed in 10.88s** (48 in the first file).

**Configuration audit (round 1):** no new user value. Retained literals in the changed path: the machine-id paths `/etc/machine-id` and `/var/lib/dbus/machine-id`, `/proc/self/ns/pid`, `/proc/sys/kernel/random/boot_id` are platform identity probes (protocol-bound, not deployment choices); the lease stays `storage.claim_lease_s` (rows unchanged, tests `test_claim_lease_override_reaches_the_authority`, `test_claim_lease_refusal`). The unknown-boot lease rule uses the same profile value; its non-default override is `test_lease_value_is_the_profile_value`, the refusal `test_registry_refuses_a_bad_lease`.

**`not_run`:** Linux execution of `_linux_identity`, `_machine_id`, `_boot` and the `/proc` readers (only their logic through monkeypatched readers; mypy `--platform linux` passes); the Linux branch of the unreadable-input and `_boot` tests (written, runs only on Linux); multi-host and live object store; the PM's wide selection (config-key-effect, configs sweep, digest pins, every test importing `curation.storage`).

**Noticed, not done:** a machine without any readable machine id (container images often strip `/etc/machine-id`) still collides on equal hostname plus root namespace; a deployment sharing one store between such machines should set distinct hostnames or mount a machine id. Scratch removed (`.tmp/af02f/mut`, `.tmp/pmb/af02f*`); `.tmp/af02f/mutants.py` kept.

## Handoff

- **Current status:** FIX ROUND 1 DONE (all reviewer findings closed as ruled, tests above); recovery, lease, epoch and stale-write refusal implemented. Round 1 re-review covers the delta only (`_recoverable`, `_read`/`_host`/`_node`/`_boot`, `recover`, `_unsettled`, the tests).
- **What was already done:** Everything in Build (Claude); the race regression passes; 8 of 8 mutants killed; mypy both platforms and ruff clean; the schema regenerated.
- **What the next agent must do:** Review once (high-risk: GPU/process lifecycle and authorization class, two reviewers per AGENTS.md section 13); decide whether to close the residual window with a conditional put once the botocore `PutObject` model is verified; run the PM's later suites (config-key-effect, configs sweep, digest pins).
- **What must not be repeated:** Do not treat an unknown node or locally dead PID as proof a foreign owner is dead; do not read the gate UUID as a fence epoch; do not add `claim_lease_s` to a stage hash (it is in `UNHASHED_CLOCKS`).

## Worker completion

- [x] **Changes:** Task record, legacy-refusal counter-test, actionable error in `authority.py`, and a strict expected-failure regression for the check-to-commit race; prior-boot recovery is not implemented.
- [x] **Checks:** Final targeted slot run 44 passed and 1 xfailed; the xfail independently fails with `DID NOT RAISE CommitError`. Mypy both platforms and ruff check/format passed. Mutants and remaining tests not_run.
- [x] **Cleanup:** The test command exited; no owned service or background process remains. No scratch cleanup was performed; the pytest basetemp may remain under `.tmp/pmb/af02`.
- [x] **Remaining:** Implement explicit host/boot evidence, lease expiry and conditional stale-write fencing; make the regression pass, then complete the requested audit, mutants and verification. Object-store and multi-host tests remain not_run.
