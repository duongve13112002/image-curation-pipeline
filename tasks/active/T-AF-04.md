# T-AF-04 — Apply and model publication

## Task brief
- **Goal:** Fix F-015, F-022, F-023, F-033 and F-072; R-001, R-002, R-029, R-030, R-031; decisions 671, 672, 675, 685, 686.
- **Responsible role:** assigned implementer; model and effort not explicitly set.
- **Current status:** IMPLEMENTING. Step 0 approved by the assignment.
- **What was already done:** audit findings and reproductions supplied by PM.
- **Expected output:** fixes, reproduction and regression tests, class sweep, mutation and static checks, audit and handoff. No commit.
- **Constraints and security cautions:** synthetic fixtures only; no network, GPU, paid calls, real apply, or secret access.
- **What must not be repeated:** do not mutate working source for mutation tests; assert scratch import origin.
- **Ignored evidence paths:** audit reproductions under `.tmp/auditv/`; synthetic tests only.

### Research required before code
Audit rows and five reproductions; apply fsops, execution, journal, plan and currency; model fetch; execution documentation; installed CPython file operations and existing N168.

### Configuration impact
No new operational setting: existing `apply.journal`, input/output/quarantine roots, replacement, mode, workers, chunk size and retry limit remain governed by `curation.apply.settings.ApplySettings` and profiles. Model destination and transfer settings remain governed by existing artifact and download schemas. Publication and filesystem-reserved characters are safety/protocol behavior, not user choices. No model, provider, device, resource, timeout or lifecycle configuration changes are intended.

## Step 0
- **Unknowns and failure modes:** concurrent publishers may overwrite others; recovery may leave a tomb hidden; name mapping may collide or exceed limits; old plans and undo must remain readable; filesystem primitive availability differs.
- **Questions:** none pending; implement fail-closed when safe publication is unavailable, and reconcile or refuse historical attempts under the existing journal lock.
- **Root causes:** F-022 selects a plan-specific journal after an attempt change; F-023 replaces a competing placeholder; F-033 replaces a destination after transfer; F-015 chooses the first content match before applying source selection; F-072 leaves quarantine components unmapped.
- **Pre-mortem:** a rival file could be replaced or a tomb removed before its source is restored. Exercise a competing writer and check its bytes, and an older journal with a real tomb and check that recovery or refusal preserves it. Verify quarantine mapping and undo using fixture data.
- **Plan:** (1) map sibling sites and research primitives; (2) implement fail-closed publication, recovery, source selection and portable quarantine names; (3) run supplied reproductions and branch regressions, mutations and static checks; (4) record audit and handoff. Finish requires all assignment checks.

### Initial class sweep
| Site | Class and status |
|---|---|
| `apply/fsops.py:205` | F-023 defective placeholder fallback; shared by apply and undo. |
| `gpu_pass/fetch.py:588` | F-033 defective replace; claim paths are internal, not artifact publication. |
| `apply/execute.py:309` | F-022 defective plan-specific recovery; `apply/undo.py` also selects a plan-specific journal. |
| `apply/currency.py:209` | F-015 defective content selection. |
| `apply/plan.py:241` | F-072 defective quarantine components; kept file/tag names already use `safe_name`. |
| `apply/journal.py:101` | Internal journal replacement under journal lock, not user/model file publication. |
| `embedding_eval/aigc_fetch.py:180` | Defect outside scope: check/download then replace can clobber an arriving file. |
| `embedding_eval/aigc_materialize.py:272` | Defect outside scope: existence check followed by replace; local lock does not fence other processes. |
| `ground_truth/voc_import.py:443` | Defect outside scope: existence check followed by replace. |
| `storage/scratch.py:532` | Defect candidate outside scope: unsupported-hardlink fallback replaces a cache entry; ownership and concurrent-writer guarantees require separate review. |
| `apply/fsops.py:154` | Must-fix candidate: POSIX rename onto a journalled random tomb can replace a competing file. The random name lowers likelihood but does not prove the requested no-clobber guarantee. |
| `gpu_pass/fetch.py:317,434` | Attempt-token claim and part paths; token collision and third-party interference not fully audited. |
| `fit/evidence.py:451`, `apply/journal.py:101`, `storage/posix.py:103` | Intentional replacement of owned metadata or storage entries; user-file no-clobber classification requires caller-specific review. |
| `concepts/context.py:1011`, `fit/vlm_confirm.py:900`, `storage/posix.py:371,406` | Hard-link publication sites; further caller-specific inspection not completed. |

## Steps
- Research: audit rows, supplied reproductions and existing N168 examined; next verify full sibling inventory and implement.
- Implementation: changed publication, prior journal recovery, source selection and quarantine mapping; N228 records interpreter evidence. The F-023 fixture now schedules its competitor at the link boundary because the removed placeholder no longer exists; a separate test exercises unsupported hard links.
- Validation: initial focused run 137 passed, one obsolete replace-interception test failed; after updating that test, 138 passed. The expanded run after historical-journal path checks passed 267 tests, 1 skipped. Five copied test files had trailing blank lines removed during that run; semantics unchanged, but the run is not strictly on final bytes. Initial simultaneous mypy runs interfered through a shared cache; isolated-cache reruns succeeded.

## Turn 2
- **Step 0 (approved):** tomb overwrite and interrupted hard-link recovery are must-fix R-001/R-031 failures. A pre-existing tomb must survive; a crash after linking must retain the source and reconcile the journal. Two real processes must demonstrate competing destination survival; a portable reserved-name mapping must round-trip through undo.
- **Plan:** (1) implement no-replace tomb movement and recovery with refusal/crash tests; (2) add process race and mapped-name undo tests, complete the sibling sweep and configuration audit; (3) run four scratch mutants with import-origin assertions and final-byte tests, mypy and Ruff. No new configuration is introduced. Unknown: no additional product semantics; use the explicitly supplied design.
- **Research:** reread `fsops.py`, `recover.py`, `journal.py`, turn 1 notes N168/N228 and the prior task evidence. Windows rename refusal is an experiment; POSIX link semantics are documented-not-re-read in N228.

## Turn 3
- **Step 0 (approved):** the source-name unlink race is a must-fix R-001 failure. A private capture created on the source filesystem, journalled before execution, must preserve both a racing replacement and the original across failures at every step. A pre-existing capture name, interrupted rename, or occupied restore path must refuse safely.
- **Plan:** (1) journal a 128-bit attempt capture name and implement link, private capture rename, inode verification, and recovery; (2) test source replacement, occupied restores and injected crashes; (3) run scratch mutations, serial type checks, Ruff and the named final suite; (4) record results and limits. Configuration impact is unchanged: existing apply roots, mode, worker, chunk and retry settings remain validated; capture naming and directory permissions are safety-bound, not new configuration.
- **PM decision pending user review:** capture-then-verify as specified in the turn 3 brief. Rejected `ctypes`/`renameat2`: Linux-only and requires a fail-closed path elsewhere. A capture directory must be on the source filesystem; a private attempt-owned sibling of the source meets that constraint even when the configured quarantine root is on another volume.
- **Implementation and targeted validation:** journalled 128-bit capture names, private directory creation, capture identity comparison, restoration and capture-first recovery added. The POSIX branch was selected with a labelled OS double on Windows; actual filesystem calls remained real. Source replacement with free and occupied source names and five injected crash points passed: `28 passed, 1 skipped` with the related apply recovery tests. Next: mutation, final audit and full final-byte checks.
- **Crash and mutation evidence:** a sixth crash after linking the competitor back, before removing the capture, is covered by `test_crash_after_competitor_restore_link_preserves_both_files`; the expanded targeted run was `19 passed, 1 skipped`. Two scratch-only `fsops.py` mutants were killed, with `remove_verified.__code__.co_filename` asserted and printed: removing the inode comparison failed both competitor cases; unlinking the capture after a refused restore failed the occupied-source case. No runtime module was mutated in place.
- **Configuration audit delta:** no new user setting; capture location follows the source filesystem and the existing journal/roots. The 128-bit attempt token, private directory mode `0o700`, capture suffix and entry name are safety-bound or protocol-bound. Existing configurable rows and their override/refusal tests remain in the Turn 2 audit.
- **Residuals:** the source-side test chooses the POSIX branch on Windows using a labelled selector; actual POSIX host execution and the POSIX-only old crash test are not run here. Capture safety assumes other actors do not tamper with the attempt-owned capture directory or its entries; `0o700` restricts access but does not isolate mutually untrusted processes sharing an account or directory-parent authority. Shared-store multinode and real-data apply remain not run.
- **Final validation:** the Turn 2 named-file slot command plus `tests/apply/test_af04_capture.py`, on final bytes: `285 passed, 2 skipped in 186.48s`. One skip is the native POSIX-only crash test on Windows; the other skip reason was not collected. Sequential mypy commands with separate local caches each returned `Success: no issues found in 771 source files`; Ruff check: `All checks passed!`; Ruff format: `16 files already formatted`. `git diff --check` passed.
- **Implementation:** tomb publication now uses `publish`, refusing an existing tomb; recovery removes a tomb only when it is the same file as the source. A synthetic two-process race, reserved source-name undo, tomb conflict and interrupted-link recovery passed with the five reproductions (10 passed). Next: mutation, sweep, audit and final checks.
- **Mutations:** four scratch modules, one changed line each; each imported module's `__file__` was asserted and printed under `.tmp/pmb/mutants/`. `test_competing_tomb_is_never_replaced` killed the tomb-refusal mutant; `test_fallback_does_not_overwrite_competitor` killed the publication-result mutant; `test_equal_manifests_select_requested_source` killed the source-selection mutant; `test_reserved_source_name_is_mapped_and_undone` killed the name-mapping mutant. The first name run survived because `execute` had already imported the original function; the harness was corrected to bind the scratch function, and the rerun killed it. Four killed of four valid runs.
- **Final checks:** sequential isolated-cache mypy, Windows and Linux platforms, each `Success: no issues found in 771 source files`. Changed-file Ruff: `All checks passed!` and `13 files already formatted`. Expanded final-byte test command is running; no runtime or test edits until it exits.
- **Final suite paths:** `tests/apply/test_af04_safety.py`, `test_audit_old_journal.py`, `test_audit_no_clobber.py`, `test_audit_manifest_source.py`, `test_audit_quarantine_names.py`, `test_apply_adopt.py`, `test_apply_cli.py`, `test_apply_currency_d.py`, `test_apply_fix_round1.py`, `test_apply_fix_round2.py`, `test_apply_kill.py`, `test_apply_legacy_report.py`, `test_apply_paths.py`, `test_apply_plan.py`, `test_apply_recover.py`, `test_apply_run.py`, `test_apply_settings.py`; `tests/gpu_pass/test_audit_fetch_race.py`, `test_download.py`; `tests/cli/test_profile_path_all_entry_points.py`; `tests/storage/test_writer_authority.py`; `tests/test_hang_bounds.py`. Command: project `.venv` Python `-B tools/agent-workflow/test_slot.py -- <project .venv Python> -m pytest` followed by the named paths, `-q --tb=line -p no:cacheprovider --basetemp=.tmp/pmb/af04`.
- **Must-fix source-side race:** a controlled pytest probe at `.tmp/pmb/test_af04_source_interleaving.py` selected the POSIX branch with a labelled OS double and used real filesystem links and replacement on Windows. It replaced the source with `new image` after the same-file check and before unlink; `remove_verified` deleted that new file. Output: `PROVEN: replacement at source was unlinked`, `1 passed in 2.43s` (the assertion demonstrates the defect). The explicitly requested POSIX link-then-unlink cannot atomically guard the source name against that interleaving, so the R-001 no-loss goal is not established. A platform-specific atomic no-replace rename or a stronger source-writer coordination contract needs review; neither was authorized by the prescribed primitive. This finding blocks acceptance.

### Turn 2 class sweep (supersedes initial statuses)
| Class/site | Defect? disposition |
|---|---|
| `apply/fsops.py:151,204` | Yes, fixed: tomb and final destination now use no-replace Windows rename / POSIX link, refusal on unsupported filesystem. |
| `gpu_pass/fetch.py:588` | Yes, fixed: model final publication uses no-replace. |
| `apply/execute.py:299`, `apply/undo.py:79,90`, `apply/recover.py:145` | Yes, fixed in execute: old journals reconciled or refused before a later apply; undo explicitly refuses its own unfinished apply and recovers its own attempts. |
| `apply/currency.py:202` | Yes, fixed: the explicit source is applied to matching manifest content. `apply/__main__.py:64` forwards source IDs, not another content selector. |
| `apply/plan.py:160,239,246`, `apply/settings.py:136` | Yes at quarantine components, fixed. Tag and kept-file components and untagged folder already use `safe_name`; plan stores original path for undo. |
| `embedding_eval/aigc_fetch.py:180`, `embedding_eval/aigc_materialize.py:272`, `ground_truth/voc_import.py:443` | Yes, outside scope: check-then-replace can overwrite a competing download or image. PM follow-up. |
| `ground_truth/voc_import.py:546,555` | Yes, outside scope: text and sidecar check then write/replace can race a competing file. PM follow-up. |
| `storage/scratch.py:530,532` | Yes, outside scope for a cached file: replace follows a size or token check. PM follow-up; no user/model destination in this path. |
| `concepts/context.py:1011`, `fit/vlm_confirm.py:900`, `storage/posix.py:371,406` | No same check-replace defect at these sites: atomic hard-link create; conflicts are refused or handled by caller. |
| `apply/journal.py:101`, `embedding_eval/aigc_fetch.py:199`, `embedding_eval/aigc_materialize.py:322,373`, `fit/evidence.py:80,86,451`, `fit/overlay.py:577,591`, `storage/posix.py:103` | Internal state/report replacements, or backend primitive intended to replace; not no-clobber user/model final publication. Caller authority remains a separate concern. |
| `gpu_pass/fetch.py:434` | Yes, fixed: adoption of an earlier model part used POSIX rename onto a token name; now uses no-replace linking and refuses an existing part. `test_adoption_never_replaces_a_competing_part` exercises the POSIX branch with a real link. |
| `gpu_pass/fetch.py:317,331`, `storage/scratch.py:404,413` | Claim or scratch coordination, not model/user final publication. Random-token claim behavior is outside these five findings. |

### Turn 2 configuration audit
| Operational value or behavior | Validated configuration | Validation / example | Override and refusal evidence | Class |
|---|---|---|---|---|
| Output root | `apply.output_root` | `ApplySettings.from_values`; example profiles | `test_overrides_take_effect`; `test_refusals_name_the_key`, `test_nested_roots_are_refused` | configurable |
| Quarantine root | `apply.quarantine_root` | `ApplySettings.from_values`; example profiles | `test_overrides_take_effect`; `test_refusals_name_the_key`, `test_nested_roots_are_refused` | configurable |
| Journal root | `apply.journal` | `ApplySettings.from_values`; example profiles | `test_overrides_take_effect`; `test_refusals_name_the_key`, `test_nested_roots_are_refused` | configurable |
| Input source IDs and roots | `input.sources` | `ApplySettings.from_values` and `source`; example profiles | `test_equal_manifests_select_requested_source`, `test_manifest_refuses_unrelated_requested_source`, `test_refusals_name_the_key` | configurable |
| Kept-row mode | `apply.mode` | `ApplySettings.from_values`; example profiles | `test_overrides_take_effect`; `test_refusals_name_the_key` | configurable |
| Removed-row mode | `apply.remove_mode` | `ApplySettings.from_values`; example profiles | `test_overrides_take_effect`; `test_refusals_name_the_key` | configurable |
| Worker count | `apply.workers` | `ApplySettings.from_values`; example profiles | `test_overrides_take_effect`; `test_refusals_name_the_key` | configurable |
| Chunk size | `apply.chunk_ops` | `ApplySettings.from_values`; example profiles | `test_overrides_take_effect`; `test_refusals_name_the_key` | configurable |
| Retry limit | `runtime.retry_limit` | `ApplySettings.from_values`; example profiles | `test_overrides_take_effect`; `test_refusals_name_the_key` | configurable |
| Untagged folder | `export.untagged_folder` | `ApplySettings.from_values` / `safe_name`; example profiles | `test_overrides_take_effect`; `test_an_unsafe_untagged_folder_is_refused` | configurable |
| Portable quarantine name replacement | `apply.unsafe_char_replacement` | `ApplySettings.from_values` / `is_safe_replacement`; example profiles | `test_reserved_source_name_is_mapped_and_undone` with `_` and `-`; `test_refusals_name_the_key` rejects invalid replacements | configurable; reserved character and device-name sets protocol-bound |
| Existing model source, path, digest and transfer settings | `ArtifactFile`, `ModelSpec`, `DownloadSettings` | Existing registry/profile validation, no schema or default changes | `test_a_given_folder_is_used_as_is_and_never_downloaded_into`; `test_an_unpinned_revision_or_a_bad_repository_is_never_downloaded`, `test_a_wrong_file_that_appears_under_the_final_name_is_never_overwritten` | configurable |
| Publication, historical recovery and same-file reconciliation | No new setting; no hidden default | No-clobber safety invariant, journal protocol; unsupported filesystem and unresolved recovery refused | `test_two_processes_preserve_competing_destination`, `test_competing_tomb_is_never_replaced`, `test_interrupted_tomb_link_is_reconciled`, `test_new_attempt_refuses_unresolved_old_tomb` | safety-bound |
| New or changed runtime literals | `apply.v4` plan identity; existing `INTENTS`, `SEGMENTS`, `UNDO`; `errno.EEXIST`, `errno.ENOTSUP`; statuses and diagnostic strings; `os.name == "nt"` | Plan version binds destination rule; journal names/status and OS/error codes are protocol/API identities; errors report safety refusal | Plan, journal, conflict and race tests above | artifact-bound (`apply.v4`), protocol-bound (names/status/OS/error identities), safety-bound (refusal messages/conditions) |

## Fix round 1

- **Turn 2 scope extension:** PM authorized changes to `gpu_pass/fetch.py` and its tests. Both claim restoration and stale part adoption must retain both names if their post-link identities diverge. Plan: add checks and racing-writer regressions, run two scratch mutants, then serial mypy, Ruff and the named fetch test slot. Configuration impact: no new user setting; existing `DownloadSettings` and artifact configuration remain unchanged; file identity is a safety invariant.
- **Turn 2 progress:** both identity checks and four synthetic race cases (source or destination replacement for each site) implemented. Named fetch tests passed: 320 passed. Next: scratch mutants and serial platform type checks.
- **Step 0 (approved):** R-1 is a must-fix recovery defect; R-2, T-1 and D-1 are explicitly required by the assignment. Parent suffixes can misclassify journalled tombs and cause an `rmdir` on a user directory. A post-link replacement can invalidate the identity assumption before capture removal. No additional product decisions are needed.
- **Plan:** (1) classify journalled paths using their recorded operation and token and exact generated shape; (2) add recovery, race and property regressions and the operator guidance; (3) verify pre-fix failures, scratch mutations, static checks and final-byte tests. Finish when the brief's checks pass.
- **Configuration impact:** no new operational values; operation, token, suffix, part index and capture entry are journal protocol, and the inode check is a safety invariant. Existing configuration audit rows remain applicable.
- **Progress:** implemented journal-identity classification and capture-restore identity check, added synthetic folder/property/race tests and operator guidance. The first test run exposed two test-fixture errors (invalid `.` filename and a race hook firing too early), corrected; the final-byte named apply run passed 60, skipped 2. Next: static checks and scratch mutation evidence.

| Class sweep site | Finding |
|---|---|
| `recover.py` part, tomb and capture routing; `Leftover.is_tomb` | Suffix-only matching is unsafe; use recorded identity and generated shape for routing, explicit leftover kind for status. |
| `recover.py` generated paths; `execute.py` and `undo.py` | Constructed directly from the attempt; no name-based discovery. |
| `journal.py` segment suffix | Journal segment format, unrelated to user file classification. |
| `gpu_pass/fetch.py` part names | Constructed using destination and validated claim token, no suffix classification. POSIX adoption and `_put_back` now recheck identity before unlinking (scope extended in turn 2). |
| `fsops.py` link then unlink | Publication already rechecks identity; capture restore needs the same check. |

### Fix round 1 evidence and configuration audit

- **R-1:** journal identity and generated part/tomb/capture structure determine routing; leftover status follows the explicit failure kind. Synthetic `x.capture` and `x.tomb` tests cover interrupted attempts and tomb recovery using native Windows and a POSIX branch double. Hypothesis `ci` exercises generated and arbitrary names. Reconstructed old suffix routing on a scratch module failed both `x.capture` branches.
- **R-2:** capture is retained if the restored source no longer names the same inode; a replacement-after-link test killed the scratch mutant that omitted the check (equivalent to pre-fix behavior).
- **T-1:** a replacement-after-link test killed the scratch mutant that omitted `publish`'s existing identity check. **D-1:** `docs/execution.md` explains the refusal and operator recovery.
- **Mutation (unit):** 5/5 changed-line mutants killed: capture name, tomb name, part name, restore identity, publish identity. Each scratch module `__file__` was asserted and printed. A sixth run reconstructed the old recovery routing and failed as expected. Test command: `python -B tools/agent-workflow/test_slot.py -- python -m pytest tests/apply/test_af04_fix1.py -q --tb=no -s -p mutplugin -p no:cacheprovider --basetemp=.tmp/pmb/f4-mut/<mutant>` with project interpreter and scratch-only module plugin.
- **Final tests (unit/mock contract):** `python -B tools/agent-workflow/test_slot.py -- python -m pytest tests/apply/test_af04_fix1.py tests/apply/test_af04_capture.py tests/apply/test_af04_safety.py tests/apply/test_apply_fix_round1.py tests/apply/test_apply_fix_round2.py tests/apply/test_apply_paths.py tests/apply/test_apply_recover.py tests/apply/test_audit_no_clobber.py tests/apply/test_audit_old_journal.py -q --tb=line -p no:cacheprovider --basetemp=.tmp/pmb/f4`: 60 passed, 2 skipped in 31.23s, using the canonical project venv interpreter. Initial run: 2 test fixture failures, corrected before final run.
- **Static:** sequential `python -m mypy --cache-dir .tmp/pmb/f4-mypy-win` and `python -m mypy --platform linux --cache-dir .tmp/pmb/f4-mypy-linux`: each `Success: no issues found in 771 source files`. Changed Python files: `ruff check`: `All checks passed!`; `ruff format --check`: `3 files already formatted`.
- **Research evidence:** supplied R-1/R-2/T-1/D-1 reviews, recovery, fsops, execute lines 290-330, capture tests and N228 read. N228's POSIX primitive behavior is documented-not-reread; filesystem race tests are synthetic experiments, not native POSIX evidence.

| Operational value or behavior | Configuration / validation / example | Override and refusal evidence | Literal class |
|---|---|---|---|
| Journal attempt path structure, operation and token matching; `entry`, part index and suffixes | No new setting: existing journal protocol | `test_classifier_matches_only_generated_names`; `test_user_suffix_folder_survives_recovery` | protocol-bound |
| Post-link file identity verification and conflict refusal | No new setting: preservation invariant | `test_capture_restore_preserves_capture_if_link_is_replaced`; `test_publish_preserves_part_if_link_is_replaced` | safety-bound |
| Existing roots, modes, workers, retries and paths | Existing `ApplySettings` and profiles, unchanged | Existing Turn 2 configuration audit rows and override/refusal tests | configurable |

- **Limits / noticed, not done:** native POSIX, shared-store, GPU, real-data apply, paid calls and external downloads `not_run`; full config and digest suites are the PM's later selection. Two apply test skips were not individually classified. File identity checks cannot close a replacement race occurring after the check and before unlink.
- **Cleanup and Git:** scratch mutant modules, mypy caches and environment directory removed. `.tmp/pmb/f4` kept because a test-created reparse point was detected; no recursion through it. Scoped status: modified `docs/execution.md`, `src/curation/apply/fsops.py`, `src/curation/apply/recover.py`; added `tasks/active/T-AF-04.md`, untracked `tests/apply/test_af04_fix1.py`. No commit.
- **Current status:** REVIEWING; apply and fetch fixes and requested checks complete.
- **What was already done:** apply routing, fetch identity checks, race regressions, guidance, 7/7 mutants and test/static checks as above and below.
- **What the next agent must do:** PM arrange independent review and the deferred configuration and digest suites.
- **What must not be repeated:** do not mutate working source or treat the POSIX double as native POSIX evidence; no real-data apply, network, GPU or secret access.

### Fix round 1 turn 2 evidence and audit

- **Changes:** `_put_back` checks `samefile(seized, claim)` before unlinking and retains seized on link or identity failure. `_adopt_dead_part` checks `samefile(dead, mine)` before unlinking and refuses on mismatch or unavailable identity, preventing the caller from writing into a contested part. Both source and destination replacement cases preserve both files in labelled synthetic tests.
- **Tests (unit/mock contract):** canonical project Python, `-B tools/agent-workflow/test_slot.py -- <project-python> -m pytest tests/gpu_pass/test_audit_fetch_race.py tests/gpu_pass/test_download.py tests/gpu_pass/test_data.py tests/gpu_pass/test_gpu_settings.py -q --tb=line -p no:cacheprovider --basetemp=.tmp/pmb/f42`: 320 passed in 72.15s. `test_download.py` uses a local fake hub; no external service was called. Search for fetch imports/references identified these four files.
- **Mutants:** 2/2 killed using the test-slot limiter and a scratch `curation.gpu_pass.fetch` module, whose origin was asserted and printed. Removing the claim check failed both `test_claim_restore_preserves_both_files_if_link_changes` cases; removing the adoption check failed both `test_adoption_preserves_both_files_if_link_changes` cases.
- **Static:** serial `python -m mypy --cache-dir .tmp/pmb/f42-mypy-win` and `python -m mypy --platform linux --cache-dir .tmp/pmb/f42-mypy-linux`: each `Success: no issues found in 771 source files`. Changed fetch Python files: `ruff check`: `All checks passed!`; `ruff format --check`: `2 files already formatted`.

| Operational value or behavior | Configuration / validation / example | Override and refusal evidence | Literal class |
|---|---|---|---|
| Fetch claim and adopted part identity checks and mismatch refusal | No new configuration; existing `DownloadSettings` and artifact profiles unchanged | `test_claim_restore_preserves_both_files_if_link_changes`; `test_adoption_preserves_both_files_if_link_changes` | safety-bound; diagnostics are protocol-bound |

- **Cleanup:** turn 2 scratch, pytest basetemp and mypy caches removed after checking for reparse points. Earlier `.tmp/pmb/f4` remains because it contains a test-created reparse point. No commit.

## Fix round 1 worker completion

- **Changes:** Journal-bound recovery classification, apply and fetch post-link identity checks, race regressions and operator guidance; detailed sweep and configuration audit above.
- **Checks:** Named apply suite 60 passed, 2 skipped; fetch suite 320 passed; both mypy targets and Ruff clean; 7/7 scratch mutants killed with origins asserted.
- **Cleanup:** Scratch mutant modules, mypy caches and turn 2 pytest basetemp removed; `.tmp/pmb/f4` retained because it contains a test-created reparse point. No commit.
- **Remaining:** PM review and deferred configuration and digest suites; native POSIX verification remains not run.

## Turn 1 completion report (superseded)
- **Work completed:** apply and fetch changes, five copied reproductions, separate unsupported-hardlink test, execution docs and N228. Five reproductions passed in the 138-test intermediate run; F-023 fixture adjusted as above.
- **Result and evidence:** `python -m mypy --cache-dir .tmp/pmb/mypy-win` and `python -m mypy --platform linux --cache-dir .tmp/pmb/mypy-linux`: each `Success: no issues found in 771 source files`. Changed-file `ruff check`: `All checks passed!`; `ruff format --check`: `11 files already formatted`. Unit/mock-contract suite via `tools/agent-workflow/test_slot.py`: 267 passed, 1 skipped in 181.06 s. Named paths: `tests/apply/test_audit_old_journal.py`, `test_audit_no_clobber.py`, `test_audit_manifest_source.py`, `test_audit_quarantine_names.py`, `test_apply_adopt.py`, `test_apply_cli.py`, `test_apply_currency_d.py`, `test_apply_fix_round1.py`, `test_apply_fix_round2.py`, `test_apply_legacy_report.py`, `test_apply_paths.py`, `test_apply_plan.py`, `test_apply_recover.py`, `test_apply_run.py`, `test_apply_settings.py`; `tests/gpu_pass/test_audit_fetch_race.py`, `test_download.py`; `tests/cli/test_profile_path_all_entry_points.py`; `tests/storage/test_writer_authority.py`; `tests/test_hang_bounds.py`. The five copied tests were formatted while this run was in progress.
- **Important changes and reasons:** atomic Windows rename or POSIX hard link; no safe fallback for unsupported hard links. A changed model destination is kept, since ownership can change between inspection and deletion. Old plan journals reconcile under the existing apply journal lock.
- **Problems, risks and remaining work:** `fsops.remove_verified` still renames onto a tomb on POSIX, which may overwrite an arriving tomb; the no-overwrite acceptance condition is therefore not established. Class sweep remains incomplete; review out-of-scope sibling sites above. Windows reserved-name undo test, two-process race, targeted mutants, complete final-byte test inventory, and independent review remain outstanding. No claim of completion. `not_run`: two-host shared-store and real user-data apply (not authorized), GPU, paid calls and downloads.
- **Scratch:** `.tmp/pmb/af04`, `.tmp/pmb/mypy-win`, and `.tmp/pmb/mypy-linux` remain; recursive cleanup was not attempted because test-created trees were not audited for links or junctions.

### Research evidence
| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| File operation semantics | `docs/note/N168-python-no-clobber-file-operations.md`; installed CPython 3.12.10 `os` docstrings | raw | replace overwrites; Windows rename refuses existing in prior experiment; link creates a hard link. | source-verified / experiment |

### Configuration audit
| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Apply paths, replacement, mode, workers, chunk size and retries | `ApplySettings` existing fields | Existing validation | Existing profiles | Existing tests; non-default and refusal coverage for this change not fully audited | configurable |
| Portable reserved name mapping | `apply.unsafe_char_replacement` | `safe_name` and settings validation | Existing profile | F-072 reproduction; dedicated undo and override/refusal tests not yet complete | protocol-bound |
| No-clobber publication and old-journal recovery | No new setting | Fail closed on unsupported filesystem or unresolved prior recovery | N/A | F-022, F-023, F-033 reproductions; race and failure coverage incomplete | safety-bound |
| Plan version `apply.v4` | N/A | Artifact identity | N/A | Plan tests in expanded suite | artifact-bound |

## Turn 1 handoff (superseded)
- **Current status:** TESTING; incomplete, not ready for acceptance.
- **What was already done:** implementation and intermediate 138-test run; isolated type checks and lint pass.
- **What the next agent must do:** finish the class sweep, add the missing race and reserved-name undo tests, execute and record 3–8 scratch mutants with import origin, complete audit and final-byte checks, and obtain required review.
- **What must not be repeated:** do not access secrets or run on user data; do not run platform mypy checks concurrently against one cache.

## Turn 1 worker completion (superseded)

- **Changes:** Partial fixes for the five audit findings, copied reproductions, an updated fetch regression, execution documentation and N228. The POSIX tomb publication issue remains open.
- **Checks:** Expanded suite: 267 passed, 1 skipped; five test files received whitespace-only edits during the run. Isolated Windows and Linux mypy runs passed; Ruff check and format passed. Mutants and independent review were not run.
- **Cleanup:** No processes started by this worker remain running. The task's pytest and mypy scratch trees under `.tmp/pmb/` remain because they were not audited for links or junctions before recursive cleanup.
- **Remaining:** Fix no-clobber tomb publication, finish the class sweep and configuration audit, add the two-process race and reserved-name undo tests, run scratch mutants with import-origin assertions, and complete final-byte validation and review. Real-data apply and multinode tests were not authorized.

## Turn 2 completion report (superseded)
- **Work completed:** no-replace tomb and model-part publication, same-inode journal recovery, mixed-source refusal, reserved-name quarantine mapping and undo, regression tests, class sweep and configuration audit. Destination publication and tomb-name competitors were preserved in synthetic tests.
- **Result and evidence:** final named-file slot command listed in Turn 2: `277 passed, 2 skipped in 179.26s`; one skip is the POSIX-only crash-point test on Windows, the other skip reason was not collected. Windows and Linux mypy platform runs, serial and with separate project-local caches: `Success: no issues found in 771 source files` each. Ruff: `All checks passed!`; format: `13 files already formatted`. Four changed-line scratch mutants killed of four, origin asserted, as detailed above. Probe of the POSIX branch with a labelled scheduler double and real Windows filesystem operations demonstrated deletion of a concurrently replaced source (`1 passed`, proving the defect).
- **Important changes and reasons:** Windows `os.rename`, POSIX `os.link` followed by unlink; fail closed on pre-existing destination or unsupported publication. Mixed source selection refuses unmatched requests. Old apply and undo journals reconcile or refuse before a newer apply.
- **Problems, risks and remaining work:** R-001 remains blocked by the demonstrated source-name replacement race in the prescribed POSIX link/unlink sequence. An atomic no-replace rename on POSIX, refused when unavailable, is the recommended alternative, but conflicts with the brief's explicit primitive and was not implemented. The three original out-of-scope publication defects and additional importer/cache findings are in the sweep table. Independent review remains with the PM.
- **Not run:** Linux live POSIX crash-point test; shared-store two-process and two-host tests (authorization required); real-data apply, GPU, paid calls and downloads. The full config and digest suites are the PM's later run.
- **Cleanup and Git:** task-owned `.tmp/pmb/af04`, mutation sources, mypy caches and scripts removed after checking for links/junctions. Scoped Git status has the apply and fetch sources, related tests, `docs/execution.md`, `docs/note/`, and this task file changed; no commit.

## Turn 2 handoff (superseded)
- **Current status:** BLOCKED for acceptance by the source-side race and conflicting prescribed primitive.
- **What was already done:** five findings addressed in their reported paths; final named tests and static checks passed, and four mutants were killed. A controlled probe demonstrated the additional R-001 race.
- **What the next agent must do:** resolve the primitive conflict with the user/PM, fix and test the source-side race, rerun final checks, then obtain independent review. Track out-of-scope sweep findings separately.
- **What must not be repeated:** do not treat link/unlink as an atomic source move; do not run platform mypy jobs concurrently with one cache; do not apply to real data.

## Turn 2 worker completion (superseded)
- **Changes:** apply, fetch, documentation and test changes as listed above; no commit.
- **Checks:** final suite 277 passed and 2 skipped; four mutants killed; both mypy platforms and Ruff passed. Probe demonstrated a residual source deletion race.
- **Cleanup:** task-owned test, mutation and mypy scratch removed after a link/junction scan.
- **Remaining:** obtain a resolution of the conflicting POSIX primitive requirement, fix the demonstrated race, rerun checks and arrange review.

## Completion report
- **Work completed:** the PM's capture-then-verify ruling is implemented for POSIX source removal; each attempt records a 128-bit private capture path, and recovery restores captures before tombs. Windows retains no-replace rename. Original five finding fixes and the previous sibling sweep remain in the patch.
- **Result and evidence:** synthetic filesystem source-replacement and occupied-restore tests record conflicts and preserve both files; six injected crash points are covered, using real filesystem operations and a labelled POSIX-branch selector on Windows. Final named-file slot suite: `285 passed, 2 skipped`. Two new scratch mutants killed of two, import origin asserted. Serial `python -m mypy --cache-dir .tmp/pmb/mypy-win` and `python -m mypy --platform linux --cache-dir .tmp/pmb/mypy-linux`: `Success: no issues found in 771 source files` each. Ruff check: `All checks passed!`; format: `16 files already formatted`.
- **Important changes and reasons:** a private capture directory is created beside the source on its filesystem and named in the journal before action; an inode mismatch preserves the competitor at source or in the capture. Linux-only `ctypes`/`renameat2` was rejected under the PM ruling. The ruling is a PM decision pending user review.
- **Problems, risks and remaining work:** capture safety assumes no external tampering with the attempt-owned private directory or its parent; mode `0o700` does not isolate untrusted processes under the same account. PM independent review remains. Out-of-scope sibling defects are listed in the Turn 2 sweep.
- **Not run:** native POSIX host and native POSIX-only crash test; shared-store two-process and two-host testing; real user-data apply, GPU jobs, paid calls, and downloads. The second suite skip reason was not collected. Config-sweep and digest-pin suites are the PM's later run.
- **Cleanup and Git:** mutation copies, scripts and mypy caches removed. `.tmp/pmb/af04` remains because the no-follow cleanup scan found a link or junction; it was not traversed or removed. No commit.

## Handoff
- **Current status:** REVIEWING; implementation and named tests complete, PM independent review pending.
- **What was already done:** source replacement, occupied-source recovery and six crash points tested; four earlier and two new scratch mutants killed; full named suite and serial static checks passed.
- **What the next agent must do:** independently review the change, especially capture-directory ownership assumptions and native POSIX behavior; run the PM's broader suites and authorized shared-store checks as applicable.
- **What must not be repeated:** do not run apply on real data; do not treat Windows POSIX-branch doubles as native POSIX evidence; do not recurse through the retained test link/junction.

## Worker completion

- **Changes:** Recovery classification, apply and fetch identity checks, race tests and execution guidance; no commit.
- **Checks:** Apply 60 passed, 2 skipped; fetch 320 passed; 7/7 mutants killed with import origins asserted; both mypy targets and Ruff clean.
- **Cleanup:** Turn 2 scratch and caches removed. Earlier `.tmp/pmb/f4` remains because it contains a test-created reparse point.
- **Remaining:** PM independent review and deferred configuration and digest suites; native POSIX verification not run.
