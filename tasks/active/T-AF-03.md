# T-AF-03 — Export publication (R-002, R-029, R-030, R-031)

## Turn 2 — approved Step 0 and configuration impact

- **Must-fix:** a reused run ID overwrites paths named by an older pointer; report verification has no parser bound; changed refusal branches need tests.
- **Choice:** use attempt-scoped publication paths `exports/<run>/<attempt>/<relative>`; retries of one committed attempt retain the same paths and resume. Refusing reuse would strand a committed S9 shard whose report already records that run ID. `latest.json` remains the authoritative path map.
- **Report limit:** a named 16 MiB protocol-bound JSON parser limit, matching the existing storage-state parser bound, is checked against the committed entry before `read_listed` and when building a report. Oversize reports fail explicitly. This introduces no profile key; range size remains `storage.read.range_read_mb`.
- **Failure modes:** stale pointer compatibility, old tests and consumers that construct paths instead of following the pointer, report size / checksum violations, authority recovery and injected copy failure. The authority's object-store check-to-PUT limitation remains inherited.
- **Plan:** implement scoped destinations and report bound; add race, reused-ID interruption, oversize and verification refusal regressions; adapt path-dependent tests; run importers, static checks and 3–8 scratch mutants. Real object-store smoke is not authorized.
- **Research:** `export/run.py` constructs destinations in `_latest_doc` and `copy`; `apply/currency.py` compares the pointer with `expected_latest`; `storage/authority.py` verifies recovered claims; `storage/state.py` defines the existing 16 MiB parser bound. All read raw, source-verified.
- **Progress 1:** implemented attempt-scoped destinations and report-size refusal before build and before reads; added injected failure, retry, oversized report and corrupt/short source regressions. Path-dependent tests now use the pointer.
- **Progress 2:** final named importer suite queued once; Ruff check and format both clean. Mypy and scratch mutants are in progress.
- **Progress 3:** the first suite found only two test assertion mismatches: the storage pool translates the inner export exception to `StorageError`. Fixed both; 516 other tests passed. The final suite, including three scratch mutants, is queued.
- **Configuration audit:** `MAX_EXPORT_REPORT_BYTES` is a protocol-bound parser limit (16 MiB, reusing `MAX_STATE_BYTES`); `test_oversize_report_is_refused_before_read` and `test_oversize_report_is_refused_before_shard_commit` cover refusal. `storage.read.range_read_mb` remains configurable and is validated by `StorageSettings`; `test_report_reads_follow_range_setting_and_refuse_corruption` observes a 2 MiB range and size, short-read and checksum refusals, and `test_a_wrong_or_unfitted_value_is_refused_with_its_key_path` rejects invalid input. Destination attempt IDs and pointer fields are artifact/protocol-bound, with `test_reused_run_interruption_preserves_old_files_and_retry` covering isolation and retry. No new profile fields or defaults.
- **Compatibility:** an existing legacy pointer names the previous path layout; rerun S9 to republish before apply. `contracts/README.md` also describes that legacy path and is outside this brief's change scope; PM to update it.
- **Final checks (unit):** `python -B tools/agent-workflow/test_slot.py -- python -m pytest` with the following literal files and `-q --tb=line -p no:cacheprovider --basetemp=.tmp/pmb/af03 -o pythonpath=`: 521 passed in 534.57 s. Both Python paths were the project `.venv/Scripts/python.exe` from the brief. Files: `tests/export/test_publication_race.py`, `tests/export/test_publication_bounded.py`, `tests/export/test_s9_run_docs.py`, `tests/export/test_devprov_export.py`, `tests/export/test_s9_adopt.py`, `tests/export/test_s9_manifest.py`, `tests/export/test_s9_settings.py`, `tests/export/test_s9_stage.py`, `tests/aesthetic/test_aesthetic_column.py`, `tests/aesthetic/test_aesthetic_sources_e2e.py`, `tests/apply/test_apply_adopt.py`, `tests/apply/test_apply_cli.py`, `tests/apply/test_apply_fix_round1.py`, `tests/apply/test_apply_run.py`, `tests/apply/test_apply_currency_d.py`, `tests/cli/test_aesgate_gate.py`, `tests/cli/test_curate_modes.py`, `tests/cli/test_decide_adopt.py`, `tests/cli/test_t030p3_lazy_compose.py`, `tests/concepts/test_rootfree_chain.py`, `tests/concepts/test_t030p3_lazy_full.py`, `tests/fit/test_production_loader_guard.py`, `tests/probe/test_probe_fix3.py`, `tests/profile/test_aesthetic_reads.py`, `tests/review/test_rvw_audit.py`, `tests/cli/test_fix3_structure.py`, `tests/storage/test_storage_config.py`, `.tmp/pmb/test_turn2_mutants.py`.
- **Mutants:** 3/3 killed in the final run, on scratch copies of `export/run.py`: attempt-scoped keys, report-read size refusal, report-build size refusal. Every scratch module asserted its import origin. Harness retained as `.tmp/pmb/test_turn2_mutants.py`.
- **Static:** `python -m mypy` and `python -m mypy --platform linux` each returned `Success: no issues found in 762 source files`, using separate project-local caches to avoid cross-platform cache interference. Final `python -m ruff check` on all changed Python files returned `All checks passed!`; `python -m ruff format --check` returned `11 files already formatted`.
- **Earlier failed check:** first run 516 passed and 2 failed because new tests expected `ExportPublishError` across a storage worker boundary that intentionally converts it to `StorageError`; the assertions were corrected. Concurrent mypy runs briefly contaminated the shared cache; isolated-cache reruns above passed.
- **Not run:** real object-store smoke requires user authorization; moto object variant was not run because its existing fixture opens a `.secrets/` path and the brief forbids that. Paid calls, GPU jobs, downloads, web calls and `apply --execute` were excluded. Config sweep and digest-pin suites are assigned to the PM's later run.
- **Cleanup:** no worker or test command remains running; no commit. Test scratch and mypy caches remain under `.tmp/pmb/`. A requested recursive removal of the two verified mypy-cache directories was rejected by the command policy; no retry was made. Space reclaimed: 0 bytes.
- **Current status:** completed in scope; awaiting PM review and the separate authorized real-store smoke.
- **What was already done:** attempt-scoped publication with claim fencing, bounded report verification and build refusal, S9 documentation, race/recovery/failure/resume and corruption tests, three killed mutants, final test and static checks.
- **What the next agent must do:** review the change and update the out-of-scope `contracts/README.md` path; run the PM's assigned sweeps and authorized real-store smoke.
- **What must not be repeated:** do not treat moto or unit results as a real-store smoke; do not rerun final checks on unchanged bytes; do not delete scratch through links or touch credential paths.

## Worker completion

- [x] **Changes:** S9 uses authority-fenced, attempt-scoped publication, bounded report and manifest verification, and documents the `decide` entry.
- [x] **Checks:** Turn 2 final run: 521 passed, including 3/3 killed mutants; both mypy platforms and changed-file Ruff checks passed.
- [x] **Cleanup:** No process remains and no commit was made; scratch remains after the command policy rejected cache cleanup.
- [x] **Remaining:** PM review, out-of-scope contracts path correction, PM-assigned sweeps and authorized real-store smoke; moto was not run.

## Turn 1 record — superseded by Turn 2

The following records the initial result and its then-open gaps; Turn 2 above supplies the current status and checks.

## Step 0 — approved by dispatch

- F-001 must-fix: publication of mutable export files and latest is outside the shard state publication claim; delayed old publisher can overwrite a newer commit. Hold the existing export state publish claim across copying and pointer commit, verify the current state under the claim, and fence each publication with that claim.
- F-012 must-fix: published manifests are verified with whole-object reads. Use bounded ranges controlled by existing validated storage.read.range_read_mb; reject short reads and changed checksums.
- F-017: S9 documentation denies the decide entry even though compose adds S9. Correct the entry.
- Unknowns: races during claim recovery and concurrent state changes; backend range behavior; fixture scheduling and object-store emulation. The pre-existing authority documents a remaining check-to-PUT window.
- Questions (approved recommendations): (1) serialize against shard commit via its existing state key, refuse obsolete state; (2) reuse range_read_mb without adding configuration; (3) repair the race fixture to run both publishers concurrently; (4) preserve existing object-store fencing limits and report them.
- Plan: research and inventory siblings; implement and copy tests; run focused slot suite, static checks and scratch mutants; record evidence and audit. Finish requires all brief checks.

### Sibling sweep before fix

| Class and location | Defect / disposition |
|---|---|
| export/run.py:273 published-file checksum | F-012 yes; fix |
| export/run.py:285-305 copies and latest | F-001 yes; fix |
| export/run.py:218 report verification | whole-object listed JSON read; report scales with folders and tags; remaining in-scope limitation |
| storage/shards.py:161-216 state pointer | existing claim and verify; no same defect established; recovery-to-PUT window documented by authority |
| storage/layer.py:504-509 listed-file verification | whole-object read, size unbounded; outside scope, report PM |
| apply/currency.py:167 manifest verification | whole-object read; outside scope, report PM |
| ground_truth/gold.py:255 listed file verification | whole-object read; outside scope, report PM |
| docs/stages/S3-concept-scores.md:17; S8-policy.md:36 | stale no-CLI claims; outside scope, report PM |
| docs/stages/S9-export.md:9 | F-017 yes; fix |

### Configuration impact — before runtime edit

- Existing StorageSettings.read.range_read_mb controls verification chunk size; storage profile schema validates it and example profiles declare it. No new key or default.
- Existing writer authority claim, lease and admission settings govern export publication; storage profile supplies them. No change to provider, model, path, device, inference or timeout settings.
- Copies and pointer share the current export state claim; run IDs and source paths retain existing validation. Lifecycle remains bounded by existing authority and storage pool settings.

### Research evidence before code

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Findings and reproduction | tasks/active/T-AUDIT1201.md F-001/F-012/F-017; .tmp/auditv/repro-av01, av02, av11 | raw | delayed publisher, whole read, stale CLI statement | source-verified |
| Storage authority and visibility | src/curation/storage/authority.py, shards.py, posix.py, object_store.py | raw | publish claim serializes by target, backend precondition verifies before replace/upload; object PUT has residual window | source-verified |
| Existing read budget | src/curation/storage/layer.py, base.py | raw | read_range and validated range_read_mb are used for bounded reads | source-verified |
| Export and run contract | src/curation/export/run.py; docs/stages/S9-export.md; contracts/README.md; src/curation/cli/compose.py | raw | export shard and pointer identify attempt and source manifests; decide chain includes S9 | source-verified |

## Steps

1. Research and approved plan recorded; next implement authority and bounded verification.
2. Implemented state-key authority, stale refusal, fenced writes and configured range reads; copied and adapted the three reproductions. Initial focused run: 18 passed; final importer set is queued.
3. Windows and Linux mypy initially clean; ruff check and format clean after edits. Next: collect final-byte results and mutation evidence.

## Implementation audit and handoff evidence

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Override and refusal evidence | Class |
|---|---|---|---|---|---|
| Range request size for pointer, manifest and copy | storage.read.range_read_mb, StorageSettings.read | positive strict integer (storage/settings.py:211) | configs/curation.example.yaml storage.read | test_publication_verification_uses_bounded_reads uses 2 MiB; test_a_non_default_value_reaches_the_settings and test_a_wrong_or_unfitted_value_is_refused_with_its_key_path passed; exact override effect needs a stronger assertion | configurable |
| MiB conversion 1024 * 1024 | storage.read.range_read_mb | unit conversion | existing storage profiles | range test above | protocol-bound (unit conversion) |
| Publication order and fencing | existing storage.map_timeout_s and storage.claim_lease_s | existing authority validation and claim | existing storage profiles | test_obsolete_shard_is_refused, test_recovered_claim_refuses_pointer, test_delayed_old_publisher_cannot_overwrite_new | configurable (existing settings) |
| S9 stage/shard, pointer key and canonical encoding | contracts/README.md; existing export layout | existing state and key validation | not a profile choice | S9 stage and copied documentation tests | protocol-bound |

Fixture changes: F-001 moves the second publisher to a thread because a correct shared claim must wait for the paused first publisher, and fixes the relative helper import. F-012 supplies a bounded range interface and the existing range setting. F-017 fixes the copied test's repository-root depth.

Limits: the existing authority documents a check-to-upload window on object stores. Reuse of one run ID for different attempts can overwrite a file still named by an older pointer if a later publication fails; this needs an immutable destination or explicit run-ID collision policy. `_report_of` still materializes an unbounded report JSON. These prevent asserting the complete goal.

Object-store moto and real smoke: not_run; existing moto fixtures use a loopback network service, and this brief forbids network calls; real smoke needs authorization. GPU, paid calls and downloads: not_run, excluded.

### Results and handoff

- **Current status:** incomplete because the two limits above remain and not every changed branch has a refusal test.
- **What was already done:** shared authority claim plus backend preconditions, stale-state refusal, range verification and copying, S9 CLI documentation, three copied and adjusted reproductions.
- **What the next agent must do:** design and test same-run collision handling and bounded report parsing without imposing an undocumented dataset limit; finish the complete sibling sweep and branch tests; run object-store checks when authorized, then review.
- **What must not be repeated:** do not rerun the 355-test set on these same bytes; do not treat the object-store precondition as an atomic conditional PUT.
- **Unit:** final slot command: `python -B tools/agent-workflow/test_slot.py -- python -m pytest` followed by the named files below and `-q --tb=line -p no:cacheprovider --basetemp=.tmp/pmb/af03`; 355 passed in 277.72 s. Both `python` paths were the project's `.venv/Scripts/python.exe` interpreter named in the brief.
- **Named files:** `tests/export/test_publication_race.py`, `test_publication_bounded.py`, `test_s9_run_docs.py`, `test_devprov_export.py`, `test_s9_adopt.py`, `test_s9_manifest.py`, `test_s9_settings.py`, `test_s9_stage.py` (all under `tests/export/`); `tests/aesthetic/test_aesthetic_column.py`, `test_aesthetic_sources_e2e.py`; `tests/apply/test_apply_adopt.py`, `test_apply_cli.py`, `test_apply_fix_round1.py`, `test_apply_run.py`; `tests/cli/test_aesgate_gate.py`, `test_curate_modes.py`, `test_decide_adopt.py`, `test_t030p3_lazy_compose.py`, `test_fix3_structure.py`; `tests/concepts/test_rootfree_chain.py`; `tests/fit/test_production_loader_guard.py`; `tests/probe/test_probe_fix3.py`; `tests/profile/test_aesthetic_reads.py`; `tests/review/test_rvw_audit.py` (abbreviated names inherit their preceding directory).
- **Static:** `python -m mypy` and `python -m mypy --platform linux`: each `Success: no issues found in 762 source files`. `python -m ruff check` changed Python files: `All checks passed!`; `python -m ruff format --check` same files: `4 files already formatted`.
- **Mutants / configuration (unit):** `python -B tools/agent-workflow/test_slot.py -- python -m pytest .tmp/pmb/test_mutants.py tests/storage/test_storage_config.py -q --tb=line -p no:cacheprovider --basetemp=.tmp/pmb/mutants -o pythonpath=`: 131 passed in 1.70 s, including 3/3 killed mutants (stale refusal, pointer precondition, bounded manifest read); each scratch module's import origin was asserted. Both interpreter paths use the project `.venv`. Scratch harness `.tmp/pmb/test_mutants.py` is retained as the small evidence artifact.
- **Scratch:** `.tmp/pmb/af03` and `.tmp/pmb/mutants` remain; removal was not attempted because the tests may contain credential-fixture paths and the brief forbids touching `.secrets/`; space reclaimed not measured.
- **Noticed, not done:** S3 and S8 stage docs contain stale CLI claims; apply, storage and ground-truth have whole-object verification reads. Full sweep remains incomplete.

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

- **Task name:** T-AF-03
- **Responsible role:** assigned implementation worker
- **Task difficulty and assigned model:** high-risk; model not explicitly set by the brief
- **Reasoning effort and reason:** not explicitly set
- **Preloaded skills:** config-audit, handoff-report
- **Current status:** incomplete
- **What was already done:** see Results and handoff above
- **Expected output:** audit findings F-001, F-012 and F-017; acceptance per brief
- **Constraints and security cautions:** no secrets, network, GPU, downloads, paid calls or commit
- **What must not be repeated:** see Results and handoff above
- **Ignored evidence paths:** `.tmp/auditv/repro-av01/test_f_001.py`, `.tmp/auditv/repro-av02/test_f_012.py`, `.tmp/auditv/repro-av11/test_f_017.py`, under the parent project root; reproduced under `tests/export/`.

### Research required before code

List the questions that must be answered from primary sources before any implementation: official docs, model cards, papers, library source at the installed version, and existing notes under `docs/note/`. Write `None` only with a concrete reason, for example "pure refactor of project-owned code, no external API or algorithm". The implementer records answers in `Research evidence` before the first code change. A handoff without it fails.

### Configuration impact

Name every affected model/provider/path/device/resource/concurrency/inference/timeout/lifecycle setting and its schema plus profile source. Write `None` only with a concrete reason.

## Completion report

- **Work completed:** see Results and handoff above.
- **Result and evidence:** see Results and handoff above.
- **Important changes and reasons:** shared state claim fences copies and pointer; existing range setting bounds reads.
- **Problems, risks and remaining work:** see Limits and handoff above.

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
| See pre-code research evidence above | Project sources and audit reproductions | raw | Findings documented above | source-verified |

Every external function, class, algorithm, formula, model convention or protocol the change relies on has a row. Re-use an existing note by citing it rather than re-researching. Reviewers check this table first; an unbacked external claim is a finding.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| See implementation audit above | Existing storage settings | Existing validators | Existing profiles | Tests documented above | configurable / protocol-bound |

An unclassified runtime literal, ignored configured field, hidden material default, or a setting without both an override test and a refusal test, is a release blocker.

## Handoff

- **Current status:** incomplete.
- **What was already done:** see Results and handoff above.
- **What the next agent must do:** resolve the listed limits and complete verification.
- **What must not be repeated:** see Results and handoff above.

## PM acceptance (2026-12-04)

- Reviews: agy (read-only) and Claude Sonnet (probes, 3/3 mutants killed), both PASS WITH FINDINGS, no P0-P2.
- PM fixed the P3 findings: `apply/currency.py` refuses an oversize or corrupt committed report (`ExportPublishError`) as an unreadable shard (test `tests/apply/test_apply_legacy_report.py`) and declares `settings` on `ExportStore`; attempt-scoped paths in `docs/stages/S9-export.md` and `contracts/README.md`; unused fixture removed.
- Accepted limit: the claim check runs before the replace, not atomically with it (`storage/authority.py`), owned by T-AF-02.
- **Current status:** accepted; merged on main after the PM selection.
