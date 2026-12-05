# Agent Task and Configuration Audit Template

## Brief header

- **Goal:** one result, finished in one run; a redo loop is the failure.
- **Done check:** a runnable command or checkable item (a passing test, a rendered file, a size, hash or command output), never vague; the worker stops when it passes.
- **Scope:** the files the task may change; one owner per file.
- **Out of scope:** what the worker must not do (side refactors, audits, other stages, optional checks); found issues go under `Noticed, not done`.
- **Output:** the report format and a size cap (for example "report under 15 lines; details in the task file").
- **Step budget:** about how many tool calls the task should take; past it, stop and report (split larger work into phases).
- **Run limit:** time, plus what is not allowed (GPU, network, paid calls).
- **Trivial:** `yes` only for a wording or configuration-value edit; it skips Step 0.

## Step 0 (before any edit)

### T-ANCHORWRITE: design, not implementation

**Unknowns and failure modes.** Official Python/Linux and Microsoft pages could not be accessed; Windows sharing, relative rename/delete and network filesystem behavior remain unverified. A held Linux directory descriptor pins an object, not its continuing location: a rival may rename an opened ancestor outside the root. Mount changes, hard links to outside inodes, existing handles, reparse points, leaf substitution, path aliases and cross-volume moves require explicit threat-model limits. Parent or leaf check followed by an absolute-path action is unsafe. PyArrow ownership/flush and crash recovery need tests. Existing roots may be links; this changes accepted profiles. Decision 697 was supplied in the brief but is absent from the local decision index/recall snapshot.

**Questions, ranked; recommendations are proposals, not approvals.**
1. Is the security boundary a pinned directory object with a trusted, non-renamable ancestor chain, or must the directory remain under its original pathname even against a process allowed to rename ancestors and change mounts? Recommend the latter only where the OS can enforce it; otherwise explicitly refuse the root/environment. Specify the attacker and trusted root provisioning before implementation.
2. Refuse writable roots and their ancestors that are links/reparse points, even though apply currently permits a linked root? Recommend yes, with a clear migration error; allow user-selected absolute roots under decision 366.
3. Preserve existing distinct replace, no-replace and verified removal semantics, even when a filesystem lacks the needed primitive? Recommend yes, fail closed rather than silently weaken them, including cross-volume cases.
4. Keep object-store behavior unchanged and secure only each local staging/cache root in these waves? Recommend yes; object-store conditional writes need a separate threat model, not a false local-path guarantee.
5. For Windows, NFS/SMB and other filesystems without a verified enforceable chain, refuse writes until native capability tests and primary-source review prove the contract? Recommend yes; document exact supported platforms and bounds rather than guessing.

**Plan and finish check.** Research primary sources and installed versions, complete a semantic inventory, prove a feasible shared contract with native adversarial prototypes, then migrate helpers and direct writers by risk. This Step 0 delivers only the task file and indexed note; it does not authorize code. The implementation finish line below is conditional on the open research and user decisions.

### Proposed shared contract

A root capability is obtained from a trusted existing OS anchor, one component at a time, with no link/reparse traversal, retaining the handles and checking identity/type; path components reject empty, dot, dot-dot, separators, absolute paths and platform aliases. The configured root itself must satisfy the chosen trust policy, including safe creation of a missing root. All methods accept relative components only. Explicit operations: exclusive regular-file creation returning an owned writable file object; mkdir and rmdir; unlink of the entry itself; rename and atomic replacement with independently anchored source and destination; hard-link/no-replace publication only where it preserves the existing contract. No fallback to path resolution or path-based reopening; close handles on all outcomes. Distinguish replace from no-replace, same-filesystem errors, absent entries, and link refusal. Do not follow an existing leaf or modify a multiply-linked outside inode; write new exclusive files and publish names. Preserve file fsync, supported directory fsync, retry bounds and journal ordering. Supply the open sink to Arrow/Parquet and keep handle ownership explicit. A path returned for a third-party writer is not a secure substitute.

Linux candidate: traverse from a trusted root using `dir_fd`, `O_DIRECTORY` and `O_NOFOLLOW`; operations use parent descriptors, with no-follow/exclusive leaf open and `src_dir_fd`/`dst_dir_fd` where supported. Check availability and errors, and research stronger `openat2` constraints. **Crucial limit:** ordinary directory FDs do not stop a hostile ancestor rename or mount change; holding the FD only anchors the inode. Prove the chosen continuous containment model or reject environments that do not meet its trust preconditions.

Windows candidate: hold a verified chain of directory handles with reparse points opened rather than followed, and deny delete sharing where enforceable; establish per-component identity, final path, namespace and volume, then use verified handle-relative native primitives for every operation. Ancestor locks plus absolute names are only an unproven alternative: pre-existing delete-sharing handles, rename races, junctions, volume and filesystem behavior must be resolved from primary documentation and native tests. Fail closed when guarantees cannot be established. Linux and Windows expose identical success, refusal, atomicity and no-clobber semantics; unsupported capabilities are refusals, not fabricated parity. Reads that determine destructive actions and metadata changes also need anchored handles. Separately define authorized apply moves and source verification; normal pipeline inputs stay read-only.

### Inventory and proposed waves (estimates, one engineer; elapsed excludes external review/CI queue)

The PM's 22 helper entries and 168 sites / 29 modules are leads, not verified totals. A scoped recursive lexical scan of `src/curation` for common write/remove/rename primitives found 227 matching lines, including wrappers, non-writes and test-like contexts; it misses aliases, dynamic calls and third-party sinks. Largest candidate line counts: `gpu_pass/fetch.py` 22, `fit/evidence.py` 22, `storage/scratch.py` 19, `fit/vlm_confirm.py` 11, `embedding_eval/aigc_materialize.py` 10. `storage/posix.py` uses path-based exclusive open, replace and unlink; `apply/fsops.py` explicitly documents the mkdir race; `apply/journal.py` uses path temp/replace; `fspath.py` only compares resolved paths. A recursive search found no `dir_fd`, `O_NOFOLLOW`, or `O_DIRECTORY` in `src/curation` Python files. Counts are lexical, not the number of independently vulnerable operations. Before code, classify every candidate by root, writer, primitive, leaf behavior, cleanup, caller and backend; include `shutil`, `tempfile`, libraries, metadata, indirect aliases and subprocesses. Maintain a checked-in coverage inventory during implementation.

| Wave | Scope and outputs | Tests and estimate |
| --- | --- | --- |
| 0 | Complete primary-source review, capability/threat model and semantic inventory; native prototypes; decision gate. | Demonstrate root/ancestor rename and mount limits, no-follow, hard links and existing Windows handles; 2-4 engineer-days. |
| 1 | Shared anchored module; local storage backend, `storage/keys.py`, base/tables/shards/layer, timing and scratch; handle-based Arrow. | Per primitive deterministic old-bytes and new-bytes race repro; no-clobber, retry, durability, crash/resume and sink ownership tests; 4-7 days. |
| 2 | Apply fsops, journal and lock; VOC import, pins, custody and authority, GPU fetch and model publication. | Parent swap for both sides of rename/link, verified-delete and recovery at every journal cut; cross-volume and existing destination; 4-7 days. |
| 3 | Fit evidence, VLM confirmation and overlay, review run/process, concepts context, embedding materialization/fetch. | Each migrated direct entry point gets old/new race repro, outside sentinel unchanged, exceptions and resume evidence; 4-7 days. |
| 4 | Decode frames/generation, exit/cancel, profile export, probes and every remaining classified writer; retire or ban unsafe direct calls. | Per-entry race and cleanup probes, regression scan with explicit reviewed exceptions, end-to-end synthetic resume and manifest invariants; 3-6 days. |
| 5 | Independent high-risk review, integration and cross-platform CI. | Whole suite on ubuntu-latest and windows-latest, native races on each; CI visibility decisions 75-77: public only while running, private after green or red; review and fixes 2-4 days. |

**Race test rule:** on an isolated synthetic tree, a deterministic hook pauses after parent acquisition/check and an adversarial actor swaps a parent for an outside link/junction before the action; run each applicable open/write, atomic replace, unlink, mkdir, rmdir, rename and hard-link/publication case against old bytes and show the outside sentinel or operation demonstrates the old failure, then against new bytes require safe refusal or the specified safe result and unchanged outside state. Test source and destination separately, root bootstrap, nested swaps, leaf replacement, already-open handles and cleanup/error paths. An operation that cannot be reproduced on a platform is `not_run` with a reason, never counted as proof. Native Windows junction permissions and Linux tests must run on real OSes, not doubles; no `apply --execute` on real data. The whole-suite CI and review are future work, not run here. Total estimate 19-35 engineer-days, not a measured schedule; inventory and unresolved Windows feasibility may expand it.

**Implementation acceptance:** all semantically inventoried local write/replace/remove sites have an anchored route or a documented reviewed non-applicability; native race tests demonstrate old failure and new safety per applicable operation and migrated entry point; root/link/hard-link and unsupported-filesystem cases refuse as specified; existing atomicity, no-clobber, R-029 manifest, R-030 Arrow/Parquet and R-031 resume contracts pass; R-040 dev machine and both CI platforms pass; every affected configuration audit row has profile, override/refusal tests and literal classification. No implementation before the explicit implementation command and approved decisions.

### Progress

1. Completed source and writer reconnaissance; next: primary platform documentation and feasible native threat-model proof.
2. Recorded indexed partial research and migration design; next: obtain missing platform evidence and answers.
3. Copied the approved design and research note, recorded decisions and trust preconditions; native Windows probe queued in the shared slot.
4. Source review confirms local-path checks return pathnames and apply/journal have independent path-based writes; a second native relative-operation probe is queued. Lexical search is only a lead, not the required semantic inventory.
5. Recorded a source-verified partial inventory for storage and apply; repository-wide semantic classification remains open. Both native probes remain queued behind occupied test slots.
6. Native Windows `NtCreateFile` relative exclusive create succeeded in a prototype, but `SetFileInformationByHandle(FileRenameInfo)` with a directory handle and relative name returned error 87; relative rename remains unproven. A direct `NtSetInformationFile` variant is queued, alongside the parent-swap probe.
7. Native direct `NtSetInformationFile(FileRenameInformation)` relative rename and handle disposition deletion passed with relative create on this machine (one pytest smoke test, 0.57 s). This does not prove no-replace collisions, parent/leaf races, reparse rejection, independent roots, filesystem capability detection or durable behavior. Parent-swap probe remains queued.
8. (Claude takeover) Wrote `src/curation/storage/anchored.py` (pin chain, exclusive create, kind, unlink, rmdir, rename replace/no-replace, fsync; Windows ctypes, Linux dir_fd) and `tests/storage/test_anchored.py`: Windows native 10 passed, 2 Linux-only skipped; traverse-access pin blocks rename (sharing violation), prior delete handle refuses the pin (winerror 32), `FileRenameInformationEx`/`FileDispositionInformationEx` POSIX flags work on NTFS. Next: race tests.
9. Migrated `storage/posix.py` writes onto `anchored.pin`; `tests/storage/test_posix_anchored_race.py`: old HEAD bytes (sha256 prefix 3d0d6275b27d23d4) 8 failed (outside changed in each), new bytes 16 passed (8 check-then-act refusals, 8 act-after-pin). Next: tests/storage, tests/apply, mutants, lint.
10. First tests/storage+apply run: 1038 passed, 7 failed. Six failures injected faults through `os.replace`/`os.link`/`fsync_dir`, which the backend no longer calls: their seam moved to `anchored.PlatformDir.rename` / `anchored._fsync_dir`, assertions unchanged (deviation from "tests unchanged", see handoff). Seventh: `test_read_state_survives_a_concurrent_replace_in_another_process`, diagnosis pending (two reruns never got a slot within their 1-hour limits). ruff, format and mypy (win32, linux) clean; mutants 8/8 killed, baseline 27 passed.
11. Read-race diagnosis: POSIX-semantics rename moved a replaced, reader-held file to `\$Extend\$Deleted`, so the reader's `local_path` saw it outside the root (also 2 apply custody tests). Switched to classic `FileRenameInformation`/`FileDispositionInformation` (os.replace/os.unlink parity). Final bytes: storage+apply 1045 passed, 8 skipped; mutants 8/8 killed; lint and mypy clean.


Unless the header says `Trivial: yes`, write into the task file first:

1. **Unknowns and failure modes:** how this could fail (tools, data, formats, edge cases, rule conflicts, hooks or CI reading the files).
2. **Questions:** at most 5, ranked by impact, each with a proposed answer.
3. **Plan:** what exists, what is missing, the steps, and finish checks mapped to the done check.

A file-changing task then replies with Step 0 and stops until the plan is approved (who reads it: `.agents/policy/PM_POLICY.md` section 4; a code path, not a link, so the text stays valid when copied into `tasks/active/`). Reviewers, scouts, checkers and researchers put Step 0 at the top of their report and continue. Step 0 reuses `Research required before code` and the hazard map; it adds no separate research step.

After approval, build one step at a time inside scope, with a two-line summary per step under `## Steps` in the task file. Deliver the output, the plan, the check results and `not_run` (what was not done, with the reason).

> [!IMPORTANT]
> Runtime work cannot start until `Configuration impact` is complete and cannot be accepted until every changed operational value has a tested row in `Configuration audit`. Missing or ignored configuration is a failed task.

Use this compact template for every delegated task. Remove irrelevant rows only when the `Configuration impact` section explains why they are not applicable.

## Task brief

- **Task name:** T-ANCHORWRITE (decision 697; R-029, R-030, R-031, R-040)
- **Responsible role:** Step 0 design researcher
- **Task difficulty and assigned model:** high-risk design; model not explicitly assigned.
- **Reasoning effort and reason:** not explicitly assigned.
- **Preloaded skills:** config-audit.
- **Current status:** partial Step 0; platform primary sources unavailable.
- **What was already done:** local source reconnaissance and installed PyArrow research.
- **Expected output:** design and indexed research; scope `tasks/active/T-ANCHORWRITE.md` and `docs/note/` only.
- **Constraints and security cautions:** no runtime code, commit, GPU, downloads, paid calls or apply execute; no secret access.
- **What must not be repeated:** do not assert unverified platform guarantees.
- **Ignored evidence paths:** None; research uses repository files and installed PyArrow source.

### Research required before code

Complete N232's Python, Linux and Microsoft primary-source targets; verify Windows handle-relative operations and ancestor rename threats, Linux descriptor and mount limits, PyArrow ownership and all local writer callers. Resolve the threat model before code.

### Configuration impact

Wave 0 documents and probes only; it changes no runtime setting. Proposed wave 1 affects the configured local data root and `storage.posix.replace_retries` in `curation.storage.settings`, declared in `configs/curation.example.yaml` and applicable overlays. Existing retry bounds, durable writes and input-root read-only behavior must remain effective; root and ancestor link refusal and capability failure are mandatory security invariants. User-selected absolute roots remain allowed (decision 366). No new knob is proposed; native capability constants are protocol-bound. Before runtime edits, map and audit exact profile fields, overrides and refusal tests; other roots are future-wave scope. Device, model, provider and inference settings are unaffected.

### Wave 0 threat model and trust preconditions

The protected object is a pinned writable directory, not a promise that an inode remains at its initial pathname. A concurrent unprivileged actor may swap a checked parent or leaf for a link, junction or other entry, race publication/removal, and hold handles opened before pinning. Roots and ancestors that are links or reparse points must be refused with migration guidance. Privileged mount or namespace changes and hostile filesystem implementations cannot be assumed safe; a platform/filesystem is eligible only after its relevant native semantics are proven. No write may fall back to a checked absolute pathname. Cross-volume and unavailable atomic operations fail closed. Existing external hard links and leaf substitution must never turn writes into modifications of outside inodes. Object-store semantics remain unchanged; only local staging/cache roots are within these waves.

Decisions 699-701 approve these constraints and authorize implementation. Independent source and destination anchors, no-replace publication, cleanup, ownership and fsync are part of the contract. On Windows, pre-existing delete-capable handles, reparse inspection, native relative creation, rename and deletion still require proof; a single successful lock probe is insufficient. Linux `dir_fd` pins directory objects but does not prevent an ancestor rename or mount change; trusted namespace and filesystem preconditions must be explicit and enforced or refused.

**Verdict (wave 0, Claude takeover):** the threat model holds on the Windows dev machine with a handle-based design, proven natively; on Linux it holds under the stated precondition (no write access outside the root for the attacker, or the act lands in the moved, pinned directory). Trust preconditions enforced in code: drive-letter local NTFS (Windows: device type disk, not remote; `GetVolumeInformationByHandleW` = NTFS) or ext2/3/4 / tmpfs (Linux `fstatfs`), every component from the volume root a plain directory, no `dir_fd` = refusal. Same-user DOS-device remapping (`subst`) is inside the trust domain (per-logon-session, cannot be changed by another user).

### Design choices (wave 1)

- `anchored.pin(root, parts, create)` walks from the volume root; Windows keeps the whole chain open (`FILE_TRAVERSE`, no delete sharing) for the life of the pin, Linux keeps only the acting descriptor (descriptor budget). Each pin is independent, so rename source and destination are anchored separately.
- Operations: `create_file` (exclusive, owned `BinaryIO`), `kind` (no follow), `unlink`, `rmdir`, `rename(replace=True|False)`, `fsync`. No-replace: Windows `FileRenameInformation` with `ReplaceIfExists` FALSE (atomic); Linux `linkat` + `unlinkat` (renameat2 is not in Python `os`). Directory rename is not offered (files only), refused on both platforms.
- Windows renames and deletes use the classic information classes (10, 13), the behaviour `os.replace`/`os.unlink` gave the layer; POSIX semantics were tried and rejected (N232: a concurrent reader's path check saw the replaced file under `\$Extend\$Deleted`). Unsupported information classes raise `AnchorRefused`, never a path fallback.
- `storage/posix.py` keeps `local_path` as the pre-check (key rules, containment message, Windows length) and acts only through pins. A pin sharing violation is retried with the existing `storage.posix.replace_retries` policy (counter `posix.anchor`). `retire_record` keeps a plain (replace) rename to a random name, so it needs no hard links.
- Rejected: ancestor locks plus absolute names (pre-existing handles, still path-resolved); `SetFileInformationByHandle(FileRenameInfo)` relative (error 87); `O_PATH` intermediates (fsync impossible on them; kept `O_RDONLY`).

### Wave 0/1 plan

1. Done: Windows parent swap reproduced against old bytes and refused by the handle design (native).
2. Done (partial semantic depth, see doc): inventory `docs/anchored-writes-inventory.md`.
3. Done: `storage/anchored.py`, `storage/posix.py` migrated; race tests old-fail/new-pass.
4. Done: tests/storage + tests/apply, mutants, ruff, mypy (win32 and linux); audit and handoff below.

**PM decision pending user review:** decision 699.5 read strictly, so Linux XFS, Btrfs and overlayfs data roots are refused (only ext2/3/4 and tmpfs are accepted). A production server on XFS would refuse writes until a native test adds it. Reversible: one entry in `_LINUX_FILESYSTEMS` plus a CI proof.

## Completion report

- **Work completed:**
- **Result and evidence:**
- **Important changes and reasons:**
- **Problems, risks and remaining work:**

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
| Windows handle-relative create/rename/delete, pin sharing, reparse refusal | [N232](../../docs/note/N232-anchored-filesystem-writes.md) native section; `.tmp/pm-state/anchor-research.md` (Microsoft CreateFileW, NtCreateFile, FILE_RENAME_INFO pages) | Raw tests on this machine; PM summary | Proven on local NTFS (see N232) | experiment + documented |
| Linux dir_fd, O_NOFOLLOW (final component only), renameat2 absent from `os` | `.tmp/pm-state/anchor-research.md` (man7 open/openat2/renameat2, docs.python.org os) | PM summary | Implemented; not run on Linux here | documented; Linux behaviour assumption until CI |
| Python 3.12.10 `os.supports_dir_fd`, `O_NOFOLLOW`, `_winapi.CreateJunction`, `msvcrt.open_osfhandle`, `ctypes.WinError` | installed interpreter | measured | empty set; absent; present; used | source-verified / experiment |
| Arrow and Parquet sinks | [N232](../../docs/note/N232-anchored-filesystem-writes.md), installed PyArrow 26.0.1 `parquet/core.py`, `io.pxi`, IPC docstring | Raw | Supports file-like sinks as described in note; ownership needs testing | source-verified |
| Existing writes and contracts | `src/curation/storage/posix.py`, `apply/fsops.py`, `apply/journal.py`, `fspath.py`, `docs/execution.md`, `contracts/README.md` | Raw excerpts | Path-based act/check gap and existing output/resume requirements | source-verified |

Every external function, class, algorithm, formula, model convention or protocol the change relies on has a row. Re-use an existing note by citing it rather than re-researching. Reviewers check this table first; an unbacked external claim is a finding.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Retry of the replace and of a pin sharing violation | `storage.posix.replace_retries.max` / `.backoff_s` (`PosixSettings`), unchanged | existing validation | `configs/curation.example.yaml` (unchanged) | override: `test_the_posix_retry_count_and_backoff_come_from_the_profile` (now through the anchored replace); refusal: existing settings refusal tests (unchanged, pass) | configurable |
| Local data root | `data_root` / backend root, unchanged; root and ancestors must be plain directories | `anchored.pin` refuses links/reparse points (decision 699.2) | unchanged | `test_root_or_ancestor_link_is_refused`, `test_link_on_route_is_refused`; user absolute roots still accepted (all storage tests on absolute basetemp) | safety-bound |
| Proven filesystems | none (no knob): `_PROVEN_FILESYSTEMS = {"NTFS"}`, `_LINUX_FILESYSTEMS = {0xEF53, 0x01021994}` | refusal `AnchorRefused` | n/a | `test_windows_unproven_roots_are_refused`, `test_linux_unproven_filesystem_is_refused` (Linux, CI) | safety-bound (decision 699.5) |
| Windows/NT constants (access masks, share modes, dispositions, options, info classes 64/65, statuses), Linux magic numbers, `O_*` flags | none | n/a | n/a | covered by the native tests and mutants m0-m7 | protocol-bound |
| `_PIN_ACCESS` (traverse + read attributes) | none | n/a | n/a | `test_pinned_parent_swap_cannot_redirect_a_write`; mutant m0 killed | protocol-bound (native experiment, N232) |
| `create_string_buffer(512)` statfs buffer | none | n/a | n/a | Linux CI | protocol-bound (struct statfs 120 bytes on 64-bit glibc) |
| Test switch `CURATION_RACE_OLD_POSIX` | test env only | n/a | n/a | old-bytes run (8 failed as expected) | test-only |

No new profile knob. Device, model, provider and inference settings unaffected.

An unclassified runtime literal, ignored configured field, hidden material default, or a setting without both an override test and a refusal test, is a release blocker.

## Handoff

- **Result:** wave 0 written (threat model verdict, trust preconditions, design choices above; inventory `docs/anchored-writes-inventory.md`; N232 native section). Wave 1 core: `src/curation/storage/anchored.py` (pin, create_file, kind, unlink, rmdir, rename replace/no-replace, fsync; Windows ctypes/NT handles, Linux dir_fd) and `storage/posix.py` migrated (every root-changing call acts through a pin).
- **Checks:** race tests: old HEAD bytes 8/8 failed with the outside tree changed; new bytes 8/8 check-then-act refused + 8/8 act-after-pin safe. Native anchored tests 10 passed, 2 Linux-only skipped. Mutants (driver `.tmp/anc-mut/run_mutants.py`, project interpreter, scratch copies loaded by a meta-path finder): unmutated baseline 27 passed, 2 skipped; 8/8 killed. tests/storage + tests/apply on final bytes (`-n 2`): `1045 passed, 8 skipped in 243.60s`. ruff check, ruff format --check, mypy `--platform win32` and `--platform linux` on the two modules: clean.
- **Deviation:** six existing storage tests injected faults through `os.replace`, `os.link` or `posix.fsync_dir`, which the anchored backend no longer calls; their seam moved to `anchored.PlatformDir.rename` / `anchored._fsync_dir`, assertions unchanged (`test_storage_posix.py` x3, `test_storage_probe.py`, `test_af19_create_if_absent.py`, `test_prior_boot_claim_recovery.py`). "Existing tests pass unchanged" therefore does not hold literally for these six.
- **not_run:** Linux branch of `anchored.py` and the Linux variants of every test (no Linux here; they run in CI); PM sweeps (`tests/profile/test_config_key_effect.py`, configs, digest pins, AST suites); Linux mutants.
- **Current status:** wave 0 and wave 1 core (shared module + posix backend) done on Windows; awaiting review and Linux CI.
- **What was already done:** see Progress 1-11; Codex probes kept; old-bytes demonstration via `CURATION_RACE_OLD_POSIX`.
- **What the next agent must do:** run Linux CI (ext4 statfs magic, `dir_fd` walk, symlink race variants); PM decision on XFS/Btrfs/overlayfs refusal; wave 1 remainder (`storage/scratch.py`, `authority.py` direct claim files, `layer.py`/`probe.py` mkdirs) then waves 2-4 per inventory; refresh `probe.py`'s "os.replace" capability text.
- **What must not be repeated:** POSIX-semantics rename/delete on Windows (breaks concurrent readers' path checks, N232); metadata-only pin handles (do not block rename); `SetFileInformationByHandle` relative rename (error 87).

## Fix round 1

Review `.tmp/cli-jobs/anc1r/001.result.md` (PASS WITH FINDINGS), decision 713 (from the brief; not yet in this checkout's DECISIONS_INDEX).

- **Item 1 (P2) fixed:** new required key `storage.posix.filesystems` (list of names from `profile/enums.py` `POSIX_FILESYSTEMS`: ntfs, ext4 (= ext2/3/4), tmpfs, xfs, btrfs, nfs, smb, overlayfs). Validated in `profile/model.py` (enum list, `_added` upgrade hint) and `storage/settings.py` `_filesystems` (missing, empty, non-list, unknown and duplicate refused); `PosixSettings.filesystems` -> `PosixBackend` -> `anchored.pin(..., filesystems=)` (required keyword; unknown/empty names are an `AnchorRefused` too). `_PROVEN_FILESYSTEMS` and `_LINUX_FILESYSTEMS` removed; `WINDOWS_VOLUME_NAMES` / `LINUX_STATFS_MAGICS` are the protocol-bound name-to-identity maps. Example profile: `[ntfs, ext4, tmpfs, xfs, btrfs]`; dev example: same, set explicitly. Schema regenerated. Docstrings `posix.py:1`, `:15`, `create_exclusive` and `anchored.py` header aligned. Magic numbers recorded in N232 as **assumption** (no web call allowed, no local `magic.h`).
- **Item 2 (P3) fixed:** `_refuse_link(error, parent, name, where)` maps ENOTDIR to a no-follow `os.stat(dir_fd=parent)`; a symlink is refused as a link, a plain file stays `NotADirectoryError`. Test `test_enotdir_on_a_symlink_is_reported_as_a_link` (Linux only, labelled `os.open` double; not run here).
- **Item 3 (P3) fixed:** Windows `create_file` closes the fd (and the handle) if `open(fd, "wb")` raises. Test `test_a_failing_writer_wrap_closes_the_new_file`.
- **Item 4 (P3) fixed:** `remove_empty_dir` catches `anchored.AnchorRefused` around `kind`/`rmdir`. Test `test_remove_empty_dir_skips_a_directory_swapped_for_a_link_after_its_kind` (labelled `rmdir` double).
- **Item 5 (docs) fixed:** inventory "Limits" lists the path-based `copy` source read and the refusal of every reparse tag (OneDrive placeholders, WOF, dedup) and of ReFS/Dev Drive volumes.
- **Ripple (required by the missing-key refusal):** test helpers building a full posix block or `PosixSettings` got the key (`storage_helpers.py`, `fit_helpers.py`, `gt_helpers.py`, `stage_helpers.py`, `test_af19_confirmation_reservation.py` incl. child sources, `test_kwhold_confirm.py`, `test_af19_create_if_absent.py`, `test_posix_anchored_race.py`).

**Checks.** Targeted tests (storage: test_anchored, test_posix_anchored_race, test_storage_posix, test_storage_config, test_af19_create_if_absent; profile: test_config_key_effect, test_examples_and_modes, test_e2elarge_profiles, test_validation; stages/test_settings): `1108 passed, 3 skipped in 618.59s` (over the 5 min target: the profile sweeps dominate). After format-only edits: test_anchored + test_storage_config + fit/test_af19_confirmation_reservation + fit/test_kwhold_confirm `6 failed, 286 passed, 3 skipped` (child-process sources missed), fixed, then test_af19_confirmation_reservation `19 passed`. Mutants (`.tmp/T-ANCHORWRITE-fr1/run_mutants.py`, meta-path loaded scratch copies): baseline `153 passed, 3 skipped`; 6/6 killed (item 3 guard removed; Windows list ignored; unknown names accepted in pin; settings duplicates accepted; settings unknown accepted; item 4 catch reverted). ruff check `All checks passed!`; ruff format --check `16 files already formatted`; mypy win32 and linux on the 5 changed source modules `Success: no issues found in 5 source files`.

**Configuration audit (new row).**

| Value | Config path | Validation | Example/profile | Override test / refusal test | Class |
|---|---|---|---|---|---|
| Accepted data-root filesystems | `storage.posix.filesystems` | schema enum list (unique, min 1) + `settings._filesystems` + `anchored._accepted_names` | `configs/curation.example.yaml`, `configs/curation.dev.example.yaml` (`[ntfs, ext4, tmpfs, xfs, btrfs]`) | override: `test_a_non_default_posix_value_reaches_the_settings[posix.filesystems]`, `test_a_profile_without_ntfs_refuses_an_ntfs_root` (Windows), `test_linux_filesystem_not_listed_is_refused_and_listed_is_accepted` (Linux, CI); refusal: `test_a_missing_key_is_refused_never_defaulted[posix.filesystems]`, 5 `REFUSALS` rows (unknown, label case, empty, scalar, duplicate), `test_unknown_or_empty_filesystem_names_are_refused` | configurable |
| Name -> Windows volume name / Linux statfs magic | none (`WINDOWS_VOLUME_NAMES`, `LINUX_STATFS_MAGICS`) | `test_every_profile_filesystem_name_has_a_native_identity` | n/a | mutant m1 | protocol-bound |
| Windows remote-device refusal | none | `_check_volume` | n/a | existing UNC test | safety-bound (no Windows name maps a remote device; limit documented) |

Row "Proven filesystems ... safety-bound (decision 699.5)" above is superseded by this table.

**not_run:** Linux variants (item 2 test, Linux filesystem test, Linux mutants): no Linux here, CI runs them. Primary-source check of the magic numbers (web calls not allowed). PM merge selection and digest-pin suites (configs/example changed: any digest pin of the example profiles or the schema will move).

**Limits:** Windows accepts only `ntfs`; listing nfs/smb does not enable Windows network roots (UNC and remote devices stay refused). XFS/Btrfs/NFS/SMB/overlayfs accept by statfs magic without a native test.

### Noticed, not done

- `storage/probe.py:112` still describes atomic replace as "os.replace" (text only).
- `.tmp/anc-proof/bt*` (Codex basetemps) deny listing to this session; left in place (not recursed, may hold junctions).


## Step 0 handoff details

- **Work completed:** partial design and indexed research; no runtime files changed.
- **Result and evidence:** see Step 0 and N232. Official platform documentation unavailable; cannot mark the requested research gate or done check complete.
- **Problems, risks and remaining work:** obtain and read primary Python, Linux and Microsoft sources, verify feasibility and finalize decisions before implementation. Decision 697 not present in this checkout's local index; supplied by brief. Hook denied one inline interpreter inspection; no retry. `rg` is unavailable; PowerShell scoped searches used. Existing Git status reports a pre-existing deletion at `.secrets/README.md`; not inspected or changed.
- **Tests:** not_run: plan-only; no code or tests changed. No CI, GPU, paid call or apply execution.
- **Current status:** partial Step 0; blocked on external primary-source access.
- **What was already done:** scoped source reads, lexical inventory, installed PyArrow source review, decision recall and proposal.
- **What the next agent must do:** complete official-source research, resolve the five questions, then seek explicit implementation command.
- **What must not be repeated:** do not assert unverified Windows/Linux containment or treat a directory descriptor as protection against ancestor relocation.

## Worker completion

- [x] **Changes:** Created this Step 0 task file and N232; indexed the note. No runtime files changed.
- [x] **Checks:** Inspected scoped repository sources and installed PyArrow 26.0.1, ran a lexical writer scan and decision recall, and checked scoped Git status. Tests and CI were not run: documentation-only task.
- [x] **Cleanup:** Removed the task's temporary recall database and its empty scratch directory. No process was left running.
- [x] **Remaining:** Complete official Python, Linux and Microsoft primary-source research, resolve the ranked decisions, and obtain the explicit implementation command. Step 0 remains partial because official documentation was unreachable.


