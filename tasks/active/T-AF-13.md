# T-AF-13: lifecycle, cancellation and decode recovery

## Delta review

**Verdict: PASS WITH FINDINGS.** I found no proven P0–P2 defect. I read both patches and the touched source and ran nothing, since the brief made this read-only.

**Per-item results**
- **(a) First-round findings.**
  - Closed: F1 (`process.py:122-147`), R1-02/F3 (`stdio.py:185-210`, `host.py:98-124`, `concepts/worker.py:92-100`), F2 (`review/run.py:357-362`), F4 (`analyse.py:341-361`), F5 (`external.py:318-321`) and N1 (`features.py:243-246`, `analyse.py:341,347`).
  - R1-01/R1-03 are only partly closed. Recovery now re-reads the leader's identity and refuses (`process.py:480-504`). The enumeration itself still skips an unreadable member (`process.py:233-235`); see F2 below.
- **(b) Identity.** Correct. The Linux record is `linux:<boot_id>:<ticks>`, there is no tolerance window, and legacy, malformed and unreadable identities return `STILL_RUNNING` (`process.py:459-470`). The error names the PID and the record key. Windows stays numeric, and `wait_gone` now treats an unreadable identity as not gone (`process.py:435-438`). The `/proc` pages are in `.tmp/af13docs/proc-research.md`, but no `docs/note/` entry or index update is in the patch; the PM does that at acceptance.
- **(c) Teardown chaining.** The original error is preserved at every changed `finally`/`except`, and the teardown error is chained under it. One exception: a genuine KeyboardInterrupt or SystemExit raised during teardown is swallowed (F1).
- **(d) Start deadline.** Correct, with one change of behaviour. Cancellation at or before the cutoff raises `Cancelled`; a timeout alone raises `TimeoutError` (`external.py:318-321`). I checked the three branches by hand. The sampler path catches the error as an `Exception` note (`gpu_pass/run.py:749`). With no `start_s`, a timeout with no stop recorded now raises `TimeoutError` instead of `Cancelled`; the only production caller (`timing.py:284`) always passes `start_s`.
- **(e) Decode.**
  - Orientation: the fallback transpose map matches Pillow's.
  - Flags: `metadata_invalid` is only a flag (R-003), and `FLAGS` (`enums.py`) feeds the manifest and export validation.
  - Version bump: `decode.v3` flows through `meta_document` into `stage_hash_of`. `gpu_pass/shard.py:79`, `dedup/corpus.py:103`, `router/inputs.py:259`, `concepts/context.py:341` and `embedding_eval/aigc_s2.py:100` key on the decode attempt id, so those consumers are covered.
  - Digest pins: no hex literal of a decode stage hash appears in the tests I searched. `test_crop_off_path_pins.py` does not mention decode. A pin move is therefore unlikely, but I did not run the suite.
- **(f) Version mutant.** The pre-bump failure is adequate for the `v2`→`v3` move. The regression test drives a real `run_inline` resume and asserts `skipped == 0`, so reverting the bump to `v2` would fail it. A revert to `v1` would not, because HEAD shipped `v1` (F5).

**Findings**

| # | Sev | File:line | Scenario → observed vs expected | Minimal fix |
|---|---|---|---|---|
| F1 | P3 | `host.py:117-123`, `host.py:27-34` (`_discard`), `stdio.py:197-201`, `concepts/worker.py:92-99` | The new teardown catches `BaseException`, so a genuine KeyboardInterrupt or SystemExit raised during teardown is swallowed into `__cause__` and the ordinary primary is re-raised. Before the fix, an interrupt in `_discard` or `close()` propagated. `teardown.rank` says a genuine terminal exception always wins. Impact is low because the stop request is still recorded in `cancel` state. | Catch `Exception` for the teardown error, or use `teardown.first_terminal(primary, cleanup)`. |
| F2 | P3 | `process.py:233-235`, `process.py:446-451` | `_group_members` skips an unreadable `/proc/<n>/stat`. For a non-leader member, recovery can return `GONE`, or `STOPPED` after a kill, with that member still running. Only the leader's own identity fails closed. | Treat `IdentityUnavailable` in the enumeration as unknown and refuse (`ORPHANS` or `STILL_RUNNING`). |
| F3 | P3 | `process.py:459-470`, `process.py:498-504` | A legacy or `None` identity is refused even when no process with that PID exists, so the attempt stays blocked after the user stops the child, and the message gives no command to resolve it. A non-numeric `created` on Windows returns `GONE` instead of refusing. | Return `GONE` when `process_start` is `None` and the group is empty. Name the exact resolution step in the message. Refuse a malformed Windows `created`. |
| F4 | P3 | `features.py:152-171`; `tests/stages/test_af13_palette_icc.py:55,70` | Both high-depth and `LA` tests monkeypatch `profileToProfile`. A gray base image with an RGB profile now reaches LittleCMS for the first time on high-depth input and fails with `icc_unusable` on a valid image. That is not fatal, but it is untested. | Add a real-LCMS case with a gray profile and an RGB profile. |
| F5 | P3 | `tests/stages/test_index_and_resume.py:94-107` | The test never asserts `CODE_VERSION == "decode.v3"`, so a revert to `v1` survives. The bump goes `v1`→`v3` and skips `v2`. | Add the explicit version assertion, as `flags_run` does. |
| F6 | P3 | `tasks/active/T-AF-13.md:143,145,179,204-208` | The audit and handoff rows still say `decode.v2` is open or unchanged and that the status is BLOCKED. The contract note is placed between the removal and flag paragraphs (`contracts/README.md:208`). | The PM rewrites the handoff at acceptance. |

## Task brief

Delta fixes: lifecycle error ranking, recorded-process safety, ICC source-mode handling and decode-version regression only; no new configuration fields, profiles, deployment choices or thresholds. Existing timeout and thumbnail ICC/alpha configuration remains as in the audit. The metadata and process identities are protocol/safety-bound. User approved all six fixes; review reproduced above verbatim.

Delta fix progress: pre-fix slot produced eight intended failures for F1-F4; F5 adds an explicit version assertion to the existing pre-bump failing resume test and F6 corrects task prose. The resumed prior slot was unavailable after CLI exit. Current implementation ranks teardown errors while attempting all bootstrap handles, refuses unknown group enumeration, releases absent legacy identities, and converts grayscale for RGB ICC profiles; real LittleCMS RGB and constructed grayscale profile cases pass in the focused run. Final named importer/resume/pin suite is running; both mypy platforms and Ruff are clean.

- **Task name:** T-AF-13; **responsible role:** assigned implementer.
- **Task difficulty and assigned model:** high-risk lifecycle; host/model not specified. **Reasoning effort:** not specified.
- **Preloaded skills:** config-audit, handoff-report. **Current status:** IMPLEMENTING.
- **What was already done:** audit findings and reproductions supplied; Step 0 approved and implementation authorized.
- **Expected output:** fix F-048, F-049, F-050, F-058, F-065, F-051, F-052 and direct sibling defects; R-001, R-003, R-030, R-031; validate as brief specifies.
- **Constraints and security cautions:** no GPU, network, downloads, paid calls, secrets, commits or processes owned by others.
- **What must not be repeated:** do not use whole-directory pytest or bypass test slots.
- **Ignored evidence paths:** audit reproduction files in `.tmp/auditv/` are supplied read-only.

### Research required before code

Audit rows and supplied reproductions, named source and callers, platform rules, installed Pillow EXIF/ImageCms and process creation-time platform APIs.

### Configuration impact

Existing configured startup/teardown deadlines, worker counts, model lifecycle, thumbnail ICC and alpha options continue to apply; no new values or profiles intended. Runtime schema: `curation.profile.approval`; GPU settings `curation.gpu_pass.settings`; decode settings `curation.decode.settings`. Model/provider/path/device/precision/inference/retry settings are not changed. Lifecycle and color behavior are affected and require audit rows. Turn 3 extends the existing validated `export.remove.flags` enumeration with `metadata_invalid`; the example profile remains unchanged, with override and refusal tests required. The decision and manifest record flag schema use the same enumeration.

## Step 0

**Unknowns and failure modes:** OS process identity may be unavailable; auxiliary EXIF can fail after pixels decode; teardown can mask the original failure; cancellation ranking must preserve terminal failures. Imported Pillow behavior and callers must be checked before edits.

**Questions:** none: the brief supplies approved semantics and authorizes conservative implementation choices.

**Plan:** (1) research named sites, callers and class siblings, record evidence and sweep; (2) fix lifecycle, outcome classification and decode, preserve supplied reproductions; (3) run targeted tests, mutants, lint and both mypy platforms; (4) complete audit and handoff. Finish only against the brief's seven reproductions, regression branches and validation checks.

**Pre-mortem:** a teardown error may mask the original and leave later handles open: exercise dead pipes plus a failing primary; failed model use may retain VRAM: test close on load and task failures; stale identity may signal an unrelated process: test reused PID and unreadable creation time without signaling; a timeout may become cancellation or vice versa: test both deadlines; malformed metadata might turn a bad decode into silent success or discard valid pixels: test both corrupt pixels and valid pixels with malformed metadata; ICC error may silently skip conversion: assert profile transform on P and PA. GPU/VRAM proof remains a separately authorized live smoke.

### Class sweep (initial inventory; complete before fixes)

| Site | Class and assessment |
|---|---|
| `gpu_pass/stdio.py:35` | dead-pipe close: defect F-048 |
| `external.py:318` | local deadline reported as cancellation: defect F-049 |
| `gpu_pass/modelstore.py:144` | future error ranking: defect F-050 |
| `concepts/worker.py:194` | model release skipped on failure: defect F-058 |
| `review/process.py:471` | group identity ignores reused leader: defect F-065 |
| `decode/analyse.py:343` | EXIF transpose may raise after valid decode: defect F-051 |
| `decode/features.py:85` | palette ICC input mode unsupported: defect F-052 |
| `decode/pool.py:295` | favors genuine terminal interrupt over cancellation, no ordinary failure outranks cancellation at this site |
| `gpu_pass/stdio.py:173` | bootstrap reader close or kill may mask primary and prevent remaining cleanup: defect |
| `gpu_pass/launch.py:68,104` | close exceptions propagate to caller; caller-level teardown preservation still requires inspection |
| `gpu_pass/host.py:114` | cleanup on failed load can replace original load error: defect |
| `gpu_pass/worker.py:113`, `concepts/worker.py:287` | both final cleanup actions are attempted; error recorded |
| `review/process.py:170,424,427` | PID check used a two-second POSIX creation-time tolerance that could identify a reused PID as the original: defect; now exact |
| `review/process.py:223` | enumerates process group without creation identity; used in recorded recovery at F-065 |
| `decode/features.py:234` | EXIF software access caught, but error is silently omitted rather than flagged: defect |
| `decode/features.py:78` | high-depth branch returns before configured ICC conversion: defect |
| `vlm/images.py:124` | out of scope: EXIF transpose can lose a decodable image if auxiliary EXIF serialization fails; PM follow-up |
| `storage/layer.py:900` | completion callback checks `future.cancelled()`; no failure ranking at this site |

## Steps

## Fix round 1

Step 0 approved in brief. Plan: (1) record causes and sweep; (2) fix identity, error chains, decode and cancellation; (3) verify red/green, mutants and final checks; (4) audit and hand off. R-001, R-003, R-031.

Configuration impact: no new user setting; existing review kill wait, startup/teardown deadlines and decode settings retain their schemas and profiles described above. Process identity is a safety-bound persisted protocol; legacy records must fail closed if identity is unprovable. No model, provider, resource, path or inference choices change.

| Item | Root cause and class sweep |
|---|---|
| R1-01/R1-03 | Group enumeration skips unreadable stat and recovery mistakes empty enumeration for proof of absence; test real enumeration on POSIX. |
| F1 | Epoch-based Linux identity depends on adjustable boot time; all `process_start`, `own_start`, `is_same_process`, `kill_tree`, `wait_gone`, `stop_recorded`, record write/read sites need identity-format review. |
| R1-02/F3 | `stdio` close/bootstrap, `concepts/worker` and `gpu_pass/host` failed-load replace an existing cause; host outer cleanup already preserves it. |
| F2 | Recovery error omits identity uncertainty and a safe manual resolution. |
| F4 | Decode orientation read succeeds but transpose metadata serialization failure returns unrotated pixels. |
| F5 | Start deadline compares teardown cutoff rather than earlier cancellation time. |
| N1 | `features.ai_marks` suppresses EXIF software read errors; `analyse._features` has the other EXIF read and transpose. `vlm/images.py` is excluded by the brief. |

Research: Linux proc(5) primary documentation was not available locally in the reviewed notes; network calls are forbidden by the brief, so the requested direct primary-source verification remains pending. The brief specifies boot ID plus raw `/proc/<pid>/stat` start ticks; this is an unverified external claim until primary documentation can be read. Existing source inspected: `review/process.py`, `review/run.py`, the supplied `.tmp/af13r/af13.patch`, and all EXIF and explicit cause sites in the named packages.

Progress: inventory completed; next implement safety-preserving recovery and the independent fixes.

Progress: inspected patch index and test-import inventory; no Linux proc manual was found in local project notes or Git for Windows, and `wsl --list --quiet` reports WSL is not installed. The brief forbids web calls and requires this primary-source research before code. Implementation is blocked at that gate; no runtime or test files were changed in this round.

### Fix round 1 handoff (historical; superseded by continuation)

- **Work completed:** Step 0, root-cause/class inventory and configuration impact above; no fixes implemented. R1-01, F1, R1-02/F3, R1-03, F2, F4, F5 and N1 remain open.
- **Research evidence:** project source and supplied patch inspected (source-verified for current implementation). Linux proc(5) and boot-id semantics: not verified; no primary source available locally and web access expressly forbidden.
- **Result and evidence:** `wsl --list --quiet`: WSL not installed; local Git man directory has no proc page; search of `docs/note/` for `boot_id`, `starttime`, `proc_pid_stat` returned no matches. Pre-fix tests, post-fix tests, mutants, mypy, ruff and format: `not_run`, because the research gate precedes code. Prior turn's test evidence above is not evidence for this round.
- **Configuration audit delta:** no runtime changes in this round; lifecycle/deadline/decode settings and literal classifications remain as previously recorded, and the requested tested delta is `not_run` pending implementation.
- **Current status:** BLOCKED: required primary Linux proc documentation is unavailable offline.
- **What was already done:** causes and class inventory recorded; existing changes preserved, no commit.
- **What the next agent must do:** obtain the authoritative proc documentation under the user's allowed access, verify `starttime` and `boot_id`, implement all eight findings and complete every requested red/green, mutation, static, suite and audit check.
- **What must not be repeated:** do not treat the supplied identity description as independently verified, infer Linux behavior from Windows, run GPU/network work without authorization, or count previous-round checks as final-byte evidence.
- **Noticed, not done:** `src/curation/vlm/images.py:124` remains in T-AF-27, per scope.

## Worker completion

- [x] Changes: addressed delta F1-F6: terminal ranking, fail-closed process-group enumeration, absent and malformed identities, LittleCMS profile-mode handling, version assertion and task audit/handoff.
- [x] Checks: eight pre-fix red cases for F1-F4; final slot 474 passed and 1 skipped; both mypy platforms and Ruff clean. F5 strengthens the prior pre-bump regression; F6 is a task-file correction, with no independent red test.
- [x] Cleanup: removed 45,472,986 bytes of owned delta scratch without following junctions; no commit made.
- [x] Remaining: assess missing pre-fix red evidence for F5 and F6 and run outside-sandbox process tests per standing policy; VLM EXIF follow-up remains T-AF-27.

### Delta fix completion

- **F1:** teardown uses `teardown.rank` / `first_terminal`, attempts all bootstrap and model unload actions, preserves earlier ordinary cause chains, and lets genuine terminal errors win. `test_terminal_unload_outranks_failed_load` failed on both KeyboardInterrupt and SystemExit before the fix; final suite also covers both-handle cleanup and worker cleanup.
- **F2:** unreadable or unparsable process-group membership propagates uncertainty; live scope and teardown treat it as potentially occupied and recovery refuses. `test_unreadable_nonleader_prevents_absent_group` failed before and passed in the final suite.
- **F3:** a legacy or missing identity is recoverable only when PID and POSIX group are absent; a present malformed Windows identity refuses. Windows `OpenProcess` failure is absent only for error 87 (`ERROR_INVALID_PARAMETER`); other failures are unavailable. The two absent-legacy cases and the malformed Windows case failed before and passed in the final suite. Recovery now directs the user to stop the owned process, confirm the group exited and retry so the runner closes the record.
- **F4:** RGB ICC profiles use an RGB base for grayscale/high-depth inputs; grayscale ICC profiles retain an L base, and alpha is preserved. Both real-LittleCMS RGB cases failed before and passed after; two real-LittleCMS grayscale-profile cases also pass.
- **F5:** `test_old_decode_version_is_recomputed` explicitly asserts `decode.v3` and retains the old-shard recomputation check. The pre-bump regression previously failed on v2; no independent before/after run of the assertion itself was performed.
- **F6:** current audit and handoff now describe `decode.v3` and the PM's outside-sandbox evidence; old blocked handoff is labeled historical. No independent red test was run for this task-file correction.
- **Evidence:** final slot: 474 passed, 1 skipped in 466.47 s; both `python -m mypy` and `python -m mypy --platform linux` reported `Success: no issues found in 775 source files`; Ruff `All checks passed!`; format `20 files already formatted`. The previously named Windows process test files were not rerun; the PM reported 139 passed, 2 skipped on both worktree and main outside the sandbox. No digest pin moved.
- **Configuration audit delta:** lifecycle/error ordering and PID/group proof are safety-bound, Linux and Windows OS identities and ICC color-space names are protocol-bound, and the decode code version is artifact-bound; no profile value or deployment default was introduced. Existing startup, teardown and thumbnail settings retain their prior validation and tests in the audit below.
- **Not run / limits:** native Linux run, GPU jobs, network and paid calls. The automated verbatim comparison of `.tmp/af13rv/Review-delta.md` against the copied section was blocked by the `inline_interp` hook and not retried; the text was copied from the reviewed file. A broad ICC-file search was interrupted and returned no output; it was not repeated. Windows error 87 is used as the platform protocol constant; no independent primary-source lookup was performed in this network-free round.
- **Current status:** REVIEWING; the requested pre-fix red evidence for F5 and F6 was not obtained. **What was already done:** F1-F6 fixes and final tests above. **What the next agent must do:** assess the missing F5/F6 red evidence and run outside-sandbox process verification. **What must not be repeated:** do not rerun the two Windows process files in this sandbox or claim unrun red tests or a new mutant.

### Fix round 1 research evidence, turn 2

PM supplied `.tmp/af13docs/proc-research.md`, read here; these are the PM's primary-source readings, not an independent fetch by this worker.

| Fact | Primary source and quotation | Class |
|---|---|---|
| `/proc/pid/stat` field 22 starttime | https://man7.org/linux/man-pages/man5/proc_pid_stat.5.html: "The time the process started after system boot"; "Since Linux 2.6, the value is expressed in clock ticks" | documented |
| `comm` parsing at last `)` | Same page: executable filename in parentheses, no parsing rule | assumption, existing parser |
| `boot_id` | https://man7.org/linux/man-pages/man4/random.4.html: `boot_id` "was generated once" | documented; new on each boot is an assumption |
| `btime` | https://man7.org/linux/man-pages/man5/proc_stat.5.html: boot time in seconds since epoch | stability across clock steps undocumented |

Missing or unreadable boot ID or start ticks is unproven identity. Legacy POSIX numeric records are refused and reported with record path and pid. Research gate cleared by PM feedback; no web call was made.

Turn 2 progress: implemented the eight fixes and record contract; seven AF-13 files passed 28 tests before later test additions. Standard and Linux mypy each reported `Success: no issues found in 775 source files`; Ruff reported `All checks passed!` and `16 files already formatted`. The broader named-file final-byte slot is running. Scratch pre-fix source files were reconstructed from HEAD plus `.tmp/af13r/af13.patch`; targeted mutations are prepared.

### Turn 2 completion evidence and audit delta

### Continuation: R-031 decode version

PM explicitly approved extending scope to `src/curation/decode/run.py` for a decode code-version bump. Configuration impact: no profile setting, key, or default changes; the artifact-bound stage identity changes and must force stale decode shards to recompute. Research is project source (`decode/run.py`, `decode/shard.py`, `decode/adopt.py`, `decode/index.py`, `gpu_pass/plan.py`, `concepts/inputs.py`, `aesthetic/head.py`, `export/adopted.py`); no external API change.

PM reports both af13 and main `tests/review/test_rvw_process.py tests/review/test_rvw_run.py` passed outside sandbox: 139 passed, 2 skipped each (af13 186 s, main 258 s), evidence in main checkout `.tmp/pm-runs/af13-rvw.out`. This is PM-reported evidence; these files will not be rerun here. The previous sandbox failures are environment effects per PM comparison.

Consumer sweep: `meta_document` embeds the code version; `stage_hash_of` hashes metadata, configured `DecodeSettings.hash_view`, and library versions; `_preflight`, `ShardRunner.resume_check`, `shard_writer` and `decode_index` use that hash. `decode/adopt.hash_parts` classifies code as non-adoptable identity, so stale-code adoption is refused. `export/adopted.py` checks the expected decode stage hash. `gpu_pass/plan.py` binds the indexed decode attempt and projected thumbnail digest; `concepts/inputs.py` and `aesthetic/head.py` verify the indexed decode attempt and relevant projections. Downstream artifacts rerun when their actual input digests change; an unchanged projection may safely remain reusable. The profile `config_hash` and `stage_hash_input` depend on profile data, not `CODE_VERSION` (`profile/config.py`), so they do not move from this bump alone.

Continuation evidence: `test_old_decode_version_is_recomputed` failed on `decode.v2` because the old and current stage hashes were identical; the final-byte slot covering the direct importers, resume and adoption tests, S2 consumers, config-key effects, and dedup/fit/ground-truth digest pins passed **432, skipped 1** in 589.37 s. No pinned digest moved; the actual decode stage hash is expected to change because `meta_document.code_version` changes from `decode.v2` to `decode.v3`. `python -m mypy` and `python -m mypy --platform linux` each: `Success: no issues found in 775 source files`; Ruff: `All checks passed!`; format: `2 files already formatted`.

The requested version mutant is **not_run**: the `write_guard` PreToolUse hook refused the PowerShell command that would have created the scratch copy under `.tmp/pmb`; the blocked command was not retried. This is distinct from the five earlier round mutants. The import origin of the unmutated `curation.decode.run` was asserted in this worktree, but that is not mutant evidence.

Configuration audit delta: decode version is an artifact-bound identity literal, not a profile value; `stage_hash_of`, resume/adoption and the new old-shard test cover it. No user configuration, profile override, or refusal behavior changed. Delta review accepted the pre-bump failure as evidence for the v2 revert and requested the explicit v3 assertion for the v1 revert; that assertion is now present. The scratch mutant remains not run. **Current status:** IMPLEMENTING delta fixes. **What was already done:** version bump, consumer sweep, regression, prior suite and static checks. **What the next agent must do:** review this delta after final validation. **What must not be repeated:** do not rerun the PM-verified Windows process files or claim the earlier five mutants cover the version bump.

- **Changes:** tagged Linux boot-id/ticks identity; fail-closed missing, unreadable and old identities; actionable record path and PID; preserve original exception causes; apply readable EXIF orientation despite serialization errors; flag software EXIF read errors; cancellation before startup deadline outranks timeout. Windows remains numeric. Seven-file regression tests and existing identity consumers updated; stale `test_gpustart` timeout expectation fixed. `contracts/README.md` documents the record change. No commit.
- **Unit / mock-contract:** pre-fix scratch files reconstructed from `HEAD` plus `.tmp/af13r/af13.patch`; 10 targeted cases failed and one initially passed; the revised cancellation and legacy tests then both failed for the intended reasons. The pre-fix origin of every loaded module was asserted. Five changed-line scratch mutants killed (5/5): raw ticks, cancellation order, orientation, EXIF software flag, and cleanup chain; each asserted import origin.
- **Suite:** first slot, named AF-13 and importing tests: 1,279 passed, 11 skipped, 20 failed, 7 warnings in 1620.03s. Second slot after identity/cancellation test improvements: 324 passed, one outdated sampler expectation failed in 334.28s; corrected test alone: 1 passed. Runtime source was unchanged across these slots; two regression tests changed between slots, and one test expectation changed after the second. This is not a fully green final-byte combined suite.
- **Static:** final sequential `python -m mypy` and `python -m mypy --platform linux`: each `Success: no issues found in 775 source files`. `ruff check`: `All checks passed!`; `ruff format --check`: `17 files already formatted`.
- **Windows child termination failures (known sandbox note, not retried):** `tests/review/test_rvw_process.py::test_a_kill_needs_the_creation_time_that_was_recorded`, `::test_stop_recorded_reports_gone_stopped_and_never_touches_a_stranger`, `::test_a_teardown_that_does_not_take_effect_is_reported_as_not_gone`; `tests/review/test_rvw_run.py::test_an_interrupted_call_keeps_counting_and_its_recorded_child_is_stopped_by_pid`, `::test_a_teardown_that_fails_stops_the_provider_keeps_the_attempt_open_and_a_resume_recovers_it`.
- **Windows native handle-count failures (cause unproven; not retried):** `tests/review/test_rvw_process.py::test_the_window_starts_after_the_garbage_of_earlier_tests_and_runs_without_the_collector`; `::test_a_failure_at_any_native_acquisition_step_releases_everything_acquired_before_it[DuplicateHandle-1]`, `[DuplicateHandle-2]`, `[InitializeProcThreadAttributeList-2]`, `[UpdateProcThreadAttribute-1]`, `[UpdateProcThreadAttribute-2]`; `::test_a_duplicate_that_reports_success_but_returns_no_handle_is_a_failed_spawn[3]`; `::test_a_failure_of_the_registration_itself_releases_the_resource_just_acquired[1]`, `[2]`, `[3]`, `[4]`; `::test_a_failure_while_the_job_is_being_set_up_closes_the_job_handle`; `::test_a_failed_look_at_the_child_while_closing_the_scope_does_not_keep_its_handle`; `::test_a_program_that_cannot_start_leaves_no_handle_or_descriptor_behind`; `::test_an_output_file_that_cannot_be_opened_leaves_no_handle_or_descriptor_behind`. Each bracketed suffix belongs to the immediately preceding full node name.
- **Not run:** native Linux execution, PM-owned configs sweep and digest-pin suites, GPU jobs, network and paid calls. No observed pin movement; digest-pin suite was not run.

| Behavior | Configuration / validation | Profile | Test evidence | Literal class |
|---|---|---|---|---|
| Recorded process identity and recovery | No user setting; unavailable/legacy identity refused; existing kill wait unchanged | Existing review profile | identity, unreadable stat and legacy tests; Windows termination cases above failed | protocol-bound format and safety-bound refusal |
| Error chaining and owned cleanup | Existing model lifecycle settings unchanged | Existing GPU profiles | AF-13 stdio and text-model cleanup tests; five mutation cases above | safety-bound |
| Start timeout and cancellation | Existing startup and teardown limits remain validated | Existing profiles | AF-13 sampler tests, corrected `test_gpustart` case | configurable deadlines; safety-bound ranking |
| EXIF orientation and metadata flag | Existing decode and export flags unchanged | Existing decode profile | AF-13 bad EXIF tests and pre-fix/mutation probes | protocol-bound EXIF mappings; safety-bound flag |
| Decode resume invalidation | `decode.v3` in `src/curation/decode/run.py`; artifact identity, not a user setting | Existing decode profile | `test_old_decode_version_is_recomputed`; continuation importer/resume suite 432 passed, 1 skipped | artifact-bound |

- **Current status:** IMPLEMENTING delta review fixes; PM confirmed the Windows process results outside the sandbox and approved the `decode.v3` bump.
- **What was already done:** implementation, pre-fix reproductions, five mutants, version bump, continuation importer/resume/pin suite and static checks above.
- **What the next agent must do:** review the delta fixes and verify the final checks after this round.
- **What must not be repeated:** do not claim the first mixed-test-byte suite is final-byte proof, or ascribe handle-count failures to taskkill without evidence; do not rerun the five listed sandbox failures here.
- **Noticed, not done:** `src/curation/vlm/images.py:124` remains in T-AF-27.

- Research: inspected the audit rows, seven supplied reproductions, initial sites and platform rules. Next: finish sibling sweep and installed-library source review.
- Research: Pillow 13.0.0 EXIF transpose rewrites remaining EXIF; its ICC transform needs a compatible input mode. ModelHost cleanup can mask load failures. Next: finish sweep and implement.
- Red reproductions: seven copied scenarios, seven failures through `test_slot.py` on 2026-12-04; no fixture adjustment. Ranking choice: preserve the repository's genuine terminal priority; cancellation outranks ordinary failure, and the other failure is retained as a diagnostic note.
- Initial fixes: seven reproductions and five extra branch checks passed together (`12 passed`); additional model-host cleanup test added afterward. The broader named-file slot run is in progress.
- Lifecycle sibling work: bootstrap cleanup now attempts kill and both handles, and model unload failures are chained; tests added. ICC now attempts conversion for palette, high-depth and other Pillow modes, preserving grayscale alpha.
- Resume and identity: `decode.v1` -> `decode.v2` so changed pixels/facts invalidate old shard results. POSIX identity now compares the exact recorded platform creation-time value; a same-PID process with a nearby creation time is refused.
- Initial contract impact (resolved by the turn 3 scope extension): S8 propagates every file flag (`decision/policy.py:258`); the published flag schemas and `contracts/README.md` now include `metadata_invalid`.
- Diagnostic slot run (mixed bytes because code changed while it ran): 978 passed, 18 failed, 11 skipped in 1200.23 s. Windows child termination, recovery and native handle accounting account for 17 failures; a decode-resume case also failed while the version changed. This is not final-byte evidence.
- Mutation testing: 3/3 killed in one slot run. The plugin asserted `curation.external`, `curation.decode.analyse` and `curation.decode.features` each loaded its scratch mutant; the three matching tests failed for the intended mutations. Final-byte focused and profile checks are running.
- Focused slot: the final run used the seven AF-13 files, `cli/test_fix3_structure.py`, `review/test_noise_cli_settings.py`, `review/test_rvw_hard_exit.py`, `stages/test_settings.py`, `stages/test_adopt_decode_parts.py`, `stages/test_adopt_decode_pass.py`, `profile/test_wait_limits.py`: `339 passed, 5 skipped in 68.25s`. A prior focused run passed 310 before the identity correction.
- Second slot: the named-file list above excluding the seven AF-13 files and `review/test_rvw_process.py`, `review/test_rvw_run.py`, plus `concepts/test_info_tree.py`, `concepts/test_source_roots_runtime.py`, `export/test_s9_adopt.py`, `stages/test_cutover_consumers.py`, `stages/test_failconv_decode.py`, `stages/test_reference_listing.py`: `911 passed, 9 skipped in 1105.52s`. Identity code changed during this run; review-process consumers in it are diagnostic, not final-byte proof. Earlier timed-out Windows tests were not retried.
- Final static checks: both `python -m mypy` and `python -m mypy --platform linux`: `Success: no issues found in 775 source files`; Ruff: `All checks passed!`; format: `16 files already formatted`.
- Additional repository-wide sibling searches were blocked by the shell `write_guard` hook. The existing sweep inventory is partial and has not been represented as exhaustive; the blocked commands were not retried.
- Identity correction: when the original identity does not match and a group leader remains, recovery re-reads creation time; an unreadable or missing value refuses recovery instead of guessing. The F-065 test double now supplies a mismatched creation time because the original fixture mocked only the boolean identity check, not the new platform query. Windows unavailable identity is also refused when the API raises `IdentityUnavailable`.
- Turn 3: PM expanded scope to the published flag contracts. Added `metadata_invalid` to `curation.profile.enums.FLAGS`, regenerated `decision.v0` and `profile.v0`, updated `contracts/README.md`, and confirmed `python -m curation.profile.export --dir contracts/schemas --check` exits 0. The S8 function already propagates all file flags for identical input facts, so `decisions.policy.v12` is unchanged; `decode.v2` changes the decode stage hash and new decode attempts invalidate dependent inputs. No measured digest pin changed; the PM-owned pin suite is not run.
- Turn 3: exact 18 previously failed node IDs, identity tests and contract regressions ran together through `test_slot.py`: 21 passed, 5 failed in 78.10s. Thirteen of the 18 previously failed nodes passed, including the interrupted decode resume and all native-handle cases; the five remaining cases all failed on recorded Windows child termination (`test_a_kill_needs_the_creation_time_that_was_recorded`, `test_stop_recorded_reports_gone_stopped_and_never_touches_a_stranger`, `test_a_teardown_that_does_not_take_effect_is_reported_as_not_gone`, and the two recovery tests `test_an_interrupted_call_keeps_counting_and_its_recorded_child_is_stopped_by_pid`, `test_a_teardown_that_fails_stops_the_provider_keeps_the_attempt_open_and_a_resume_recovers_it`). Their cause is not established.
- Turn 3: clean-HEAD baseline `git archive --format=tar --output=.tmp/af13base/base.tar HEAD src tests configs contracts docs prompts pyproject.toml` was blocked by the `git_guard` pre-tool hook (two findings, no detailed reason shown). No baseline was created; the empty scratch directory was removed. The matching Windows `kill_tree` and `_taskkill` branches are unchanged in the patch, but this does not prove pre-existing failure without the requested base run.
- Turn 3 contract-specific final-byte slot: `tests/profile/test_decision_contract_schema.py`, `tests/profile/test_schema_export.py::test_metadata_invalid_export_flag_override_and_unknown_refusal`, `tests/decision/test_s8_policy.py::test_malformed_metadata_flag_survives_without_rejection`: 3 passed. Identity double tests passed in the 21-pass group above. `src/curation/vlm/images.py:124` still has the out-of-scope EXIF sibling for the PM.
- Turn 3 final static checks: `python -m mypy` and `python -m mypy --platform linux` each report `Success: no issues found in 775 source files`; `ruff check` reports `All checks passed!`; `ruff format --check` reports `20 files already formatted`.

### Named-file slot run

The in-flight invocation names these paths, all under `tests/`: `cli/test_fix3_structure.py`, `cli/test_fix3x2_findings.py`, `cli/test_fix3x_findings.py`; `concepts/test_af13_text_model_cleanup.py`, `test_refnear.py`, `test_refscore.py`, `test_s3_overlap.py`, `test_s3_spawn.py`, `test_s3_stage.py`, `test_text_adapter.py`; `flags/test_s5_filters.py`; `gpu_pass/test_abandon.py`, `test_adapters_tiny.py`, `test_af13_dead_worker_pipe.py`, `test_af13_parallel_failures.py`, `test_af13_sampler_timeout.py`, `test_cr2_external.py`, `test_failconv_p2.py`, `test_fix8_helpers.py`, `test_gpustart_fix1b.py`, `test_gpustart_fix2.py`, `test_gpu_settings.py`, `test_models_files.py`, `test_pyiqa_adapter.py`, `test_shared_preparation.py`, `test_t030pp.py`, `test_timing.py`; `review/test_af13_reused_group_leader.py`, `test_noise_cli_settings.py`, `test_rvw_hard_exit.py`, `test_rvw_process.py`, `test_rvw_run.py`; `stages/test_af13_bad_exif.py`, `test_af13_palette_icc.py`, `test_decode_cutoff.py`, `test_facts.py`, `test_features.py`, `test_index_and_resume.py`, `test_opencv_guard.py`, `test_pass.py`, `test_pool.py`, `test_process_state.py`. The first path after each prefix establishes the directory for the following bare names.

## Completion report

- **Work completed:** implemented F-048, F-049, F-050, F-058, F-065, F-051, F-052 and model-host/bootstrap/high-depth siblings; copied seven reproductions, added branch tests, and extended the published flag contracts. No commit.
- **Result and evidence:** turn 3 exact failure and identity rerun: 21 passed, 5 failed; final contract slot: 3 passed; export schema `--check` passed. Previously 339 focused tests passed with 5 skips; mutants 3/3 killed with scratch origins asserted. Earlier broad run failed 18; see Steps. Static checks are recorded there.
- **Important changes and reasons:** decode code version advanced to `decode.v2` to invalidate stale shards; cancellation keeps established terminal ranking and records other errors. F-065 fixture adds a creation-time double for the new identity query.
- **Problems, risks and remaining work:** five Windows kill/recovery tests failed again and are unattributed; clean-HEAD baseline creation was blocked by `git_guard`. The sibling sweep is incomplete after a shell guard block. Digest-pin suites and GPU smoke are `not_run`; GPU is prohibited by this brief. No measured digest pins moved; the decode stage hash necessarily changes with `decode.v2`.

### Research evidence

| Question | Source (version) | Read | Finding | Class |
|---|---|---|---|---|
| Audit findings | `tasks/active/T-AUDIT1201.md:90` | raw | Seven reproductions identify affected paths. | source-verified |
| Process ownership | `docs/rules/PLATFORM_GPU_RULES.md` and `src/curation/review/process.py` | raw | Own process trees and creation times must be checked. | documented |
| EXIF transpose | `.venv/Lib/site-packages/PIL/ImageOps.py:745` (Pillow 13.0.0, shared project venv) | raw | Rotates pixels then serializes remaining EXIF, which can fail on malformed auxiliary data. | source-verified |
| ICC transforms | `.venv/Lib/site-packages/PIL/ImageCms.py:361` (Pillow 13.0.0, shared project venv) | raw | Input and output profiles must support the respective image modes. | documented |
| Process creation time | `src/curation/review/process.py:80` | raw | Uses Windows GetProcessTimes and Linux procfs; psutil is not installed. | source-verified |

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Sampler startup and teardown deadline | `gpu_pass.worker_start_timeout_s`, `runtime.teardown_timeout_s` | `GpuPassSettings` and `curation.profile.waits` | `configs/curation.example.yaml` | `tests/gpu_pass/test_gpu_settings.py::test_a_non_default_value_is_accepted_and_reaches_the_settings`, `test_an_invalid_value_is_refused_naming_the_key`; outcome test `test_start_cutoff_distinguishes_timeout_and_cancellation` | configurable |
| Thumbnail ICC, alpha, background | `paths.thumb_color.icc`, `.alpha`, `.background_rgb` | `DecodeSettings` enum and RGB validation | `configs/curation.example.yaml` | `tests/stages/test_settings.py::test_non_default_value_is_used`, `test_bad_value_is_refused_naming_its_key`; transform tests in `tests/stages/test_af13_palette_icc.py` | configurable |
| Worker/model release; failure priority and process identity | Existing lifecycle, no new setting | N/A | N/A | `test_cleanup_preserves_primary_and_chains_pipe_error`, `test_bootstrap_failure_attempts_all_cleanup`, `test_failed_later_model_retains_load_and_prior_unload_errors`, `test_terminal_parallel_failure_wins`, `test_orphan_group_without_leader_still_refused` | safety-bound |
| EXIF failure flag `metadata_invalid`; image modes `P`, `PA`, `LA`, `L`, `RGB`, `CMYK`, `RGBA`, `1` | Existing decoded-image schema and Pillow mode protocol | N/A | N/A | `test_bad_auxiliary_exif_does_not_discard_pixels`, `test_palette_valid_icc`, `test_grayscale_alpha_preserves_alpha_and_profile_mode` | protocol-bound |
| Export removal choice for the new flag | `export.remove.flags` | `curation.profile.model` enum from `FLAGS` | `configs/curation.example.yaml` | `test_metadata_invalid_export_flag_override_and_unknown_refusal` (3 passed, contract slot) | configurable |

## Handoff

- **Current status:** IMPLEMENTING delta review fixes.
- **What was already done:** `decode.v3` version bump and passing continuation importer/resume/pin suite; PM reports 139 passed, 2 skipped on both worktree and main outside the sandbox.
- **What the next agent must do:** review the delta fixes and final validation when complete. The VLM EXIF site remains out of scope.
- **What must not be repeated:** do not rerun the PM-verified Windows process files in the sandbox; no GPU or network calls under this brief.

## Worker completion (previous round)

- [x] Changes: seven runtime fixes, regressions and schema support for `metadata_invalid`; see Steps.
- [x] Checks: schema exporter check passed; turn 3 exact rerun 21 passed, 5 failed; contract-specific slot 3 passed; earlier mutants 3/3 killed; both mypy platforms and Ruff passed.
- [x] Cleanup: empty failed-baseline scratch directory removed; prior pytest basetemp and shared-name `.tmp/pmb` caches remain for PM cleanup. All test-slot sessions exited.
- [x] Remaining: five unattributed Windows termination failures, blocked clean-HEAD comparison, incomplete class sweep, PM digest pins and authorized GPU smoke; see Handoff.
