# T-PERF-1: Python overhead fixes from T-PROF-1

**PM closure (2026-12-05): NOT MERGED.** Kept items (key validation cache, decode digest memo) cut operation counts (40 -> 4 component checks, 10 -> 1 Parquet opens on fixtures) but the expected saving is under 1 s per run (T-PROF-1 estimates, unmeasured) against about 380 s; both caches used `MAX_KEY_BYTES` (bytes per key) as an entry bound, a configuration-audit defect; the digest memo hashes the whole state per call and attaches state to the store object. Not worth the added code (no-over-engineering rule). Patch archived at `.tmp/T-PROF-1/perf1-not-merged.patch`. Items dropped with evidence: path-resolve cache (ordinary reads are not anchored: a cache could weaken containment), decode manager wake (lifecycle run stalled with the change), state parse cache (float-seconds mtime cannot identify a same-size rewrite). The real time is in S2 (GPU) and S7 (VLM); see T-PROF-1.

## Brief header

- **Goal:** one result, finished in one run; a redo loop is the failure.
- **Done check:** a runnable command or checkable item (a passing test, a rendered file, a size, hash or command output), never vague; the worker stops when it passes.
- **Scope:** the files the task may change; one owner per file.
- **Out of scope:** what the worker must not do (side refactors, audits, other stages, optional checks); found issues go under `Noticed, not done`.
- **Output:** the report format and a size cap (for example "report under 15 lines; details in the task file").
- **Step budget:** about how many tool calls the task should take; past it, stop and report (split larger work into phases).
- **Run limit:** time, plus what is not allowed (GPU, network, paid calls).
- **Trivial:** `yes` only for a wording or configuration-value edit; it skips Step 0.

## Step 0 (approved in brief)

- Unknowns: cache invalidation, filesystem races, manager wakeups and unchanged digest encoding.
- Questions: None; preserve existing behavior and fail closed.
- Plan: research paths and lifecycle; implement scoped optimizations with count/equality tests; run specified checks and report.

## Steps

- Research: profiling report located in the parent checkout; its recorded source revision matches this worktree.
- Safety finding: `PosixBackend.read` and `read_range` use pathname opens, whereas `_pin_parent` protects writes. Caching resolved parents for all callers would weaken existing read containment checks. Design and test the read and write paths separately.
- Continuation Step 0: path caching is excluded by PM decision; preserve current-attempt checks, key refusals, and bounded manager lifecycle. State-cache invalidation must account for backend timestamp precision.
- Plan: implement independent safe optimizations and count/equality tests; run the scoped tests and static checks; document any unsafe item and unfinished verification.
- Implemented successful-key memoization and a storage-scoped projection memo; the projection batch now combines framed bytes into one hash update. Tests compare against the pre-change scalar encoding and count operations.
- State cache dropped: the backend does not expose `mtime_ns`, and metadata-only cache hits could return an old state after a same-size rewrite. Next: exercise changes and inspect the manager wakeup design.
- Focused key and digest tests: 44 passed; key component calls 40 -> 4 and projection opens 10 -> 1 on bounded fixtures.
- Implemented manager wake-state filtering with a bounded deadline and a synthetic publication-count test; validating lifecycle tests and guards next.
- The digest memo stores a compact digest of each immutable state instead of retaining entire state file lists. The full storage/decode/top-level test selection is running; it began before the latest manager and digest edits, so its result alone cannot validate those final bytes.
- Broad selection: 954 passed, 8 skipped, 1 failed in 403.13 s; `test_every_unbounded_wait_is_classified` found three unclassified waits in unchanged paths. The final-byte focused selection is running.
- The lifecycle selection stopped making progress for several minutes and was interrupted; cause unknown. The manager optimization was removed rather than handing off unverified lifecycle behavior.
- Final key/digest selection: 44 passed. Final Ruff: `All checks passed!`; format: `4 files already formatted`; mypy win32 and linux: `Success: no issues found in 4 source files`.
- `_put_many` still decodes each serialized scalar to find its boundary, so the requested elimination of the per-value loop is unfinished; only hash update calls were batched.
- Direct-import selection: 351 passed, 1 skipped in 296.69 s. Three scratch mutants were killed: uncached key validation (40 != 4 calls), little-endian length framing (digest mismatch), and state-insensitive memo key (one open instead of two). Only changed modules were copied; mutant scripts and copies were deleted afterward.
- Finish-turn Step 0: PM narrows scope to key validation and digest memo/update; manager and state cache are dropped. Existing final-byte test and static-check evidence is reused without rerunning identical bytes.
- Audit: `MAX_KEY_BYTES` is a limit on bytes per S3 key (`keys.py`), not a limit on the number of keys or projection identities. The two memo entry bounds therefore remain configuration defects; resolving them needs a validated setting and propagation to validation callers, which was not completed.
- `projected_digest` uses `_MEMO_LOCK.acquire(blocking=False)` for both lookup and insertion and skips the memo when busy; neither acquisition waits. `functools.lru_cache` has implementation-managed synchronization; no claim is made about its internal wait bound.
- Cleanup: removed `.tmp/T-PERF-1` with a link-aware walker that did not recurse into links or junctions. No new processes remain from this finish turn.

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

- **Task name:**
- **Responsible role:**
- **Task difficulty and assigned model:** (host, model and `.claude/agents/*.md` definition on Claude Code)
- **Reasoning effort and reason:**
- **Preloaded skills:**
- **Current status:**
- **What was already done:**
- **Expected output:** (goal, done check and scope: brief header)
- **Constraints and security cautions:**
- **What must not be repeated:**
- **Ignored evidence paths:** (required for review and audit briefs) local, Git-ignored files the verdict depends on, such as `configs/**/*.local.yaml`, `runs/` reports and `.tmp/` evidence; write `None` with a reason.

### Research required before code

List the questions that must be answered from primary sources before any implementation: official docs, model cards, papers, library source at the installed version, and existing notes under `docs/note/`. Write `None` only with a concrete reason, for example "pure refactor of project-owned code, no external API or algorithm". The implementer records answers in `Research evidence` before the first code change. A handoff without it fails.

### Configuration impact

No new user setting planned. Existing storage roots and filesystem admission, decode worker counts and deadlines, and teardown timeouts remain governed by existing runtime profiles and `curation.profile.approval`; caches and wakeups must preserve those semantics. Cache bounds, if introduced, require classification and audit. No model, provider, device or inference setting changes.

## Completion report

- **Work completed:** `src/curation/decode/digest.py`, `src/curation/storage/keys.py`, and corresponding tests: cache immutable projection results per storage instance, combine framed hash updates, and cache successful key validations.
- **Result and evidence:** Focused tests: 44 passed; 10 repeated projection opens -> 1, 80 scalar hash updates -> 1, and 40 component checks -> 4. Equality tests compare scalar encoding and uncached validation. Full storage/decode/top-level selection: 954 passed, 8 skipped, 1 failed; the unbounded-waits guard reported three unclassified waits, including `apply/execute.py:_run_plan:future.result`. This run began before the final edits, so it is not final-byte evidence for changed modules. Wall time improvement unmeasured.
- **Important changes and reasons:** Memo hits still check the current shard state twice; a nonblocking lock avoids introducing an unbounded wait, and the memo keeps state digests rather than full state file lists. Anchored writes cannot justify caching pathname resolution for ordinary reads.
- **Problems, risks and remaining work:** Manager optimization removed after lifecycle run stopped producing progress for several minutes (cause unknown; interrupted). State metadata cache unsafe because backends expose float seconds, not nanosecond identity. Three mutants killed; no stage hash input changed, so digest pins not_run. No GPU, network, paid calls or installs.
- **Limits:** `_put_many` retains its per-value length-prefix loop; wall-time improvement unmeasured.
- **Noticed, not done:** manager wake change dropped after lifecycle run stalled, cause unknown; state cache dropped because float-second timestamps cannot identify a same-size rewrite; path caching excluded because ordinary reads are not protected by anchored writes; profile rows 3 and 7–10 out of scope.
- **Pre-existing:** PM identifies the three `apply/execute.py` unbounded-wait findings as red on main and assigned to T-CIFIX-1205B; the guard did not pass here.

### Research evidence

| Question | Source (URL or file plus version, commit or tag) | Read raw or summary | Finding | Class: documented / source-verified / experiment / assumption |
|---|---|---|---|---|
| Are ordinary reads protected by anchored opens? | `src/curation/storage/posix.py`, `src/curation/storage/anchored.py` at `132814ce` | raw | Reads use path-based opens; anchored pinning applies to writes. | source-verified |
| What is the state read path? | `src/curation/storage/shards.py` at `132814ce` | raw | It stats, reads and parses every request; missing objects return None. | source-verified |
| Is nanosecond state identity available? | `src/curation/storage/base.py`, `src/curation/storage/posix.py` at `132814ce` | raw | `ObjectInfo.modified` is float seconds and local stat uses `st_mtime`, not `st_mtime_ns`; metadata can collide for rewritten objects. | source-verified |
| How are keys validated? | `src/curation/storage/keys.py`, `src/curation/components.py` at `132814ce` | raw | Validation is a deterministic function of the key string; invalid types and every invalid key raise `StorageKeyError`. | source-verified |
| How are projections checked? | `src/curation/decode/digest.py`, `src/curation/storage/state.py` at `132814ce` | raw | The current committed immutable state guards each projection; ordered scalar JSON is length-prefixed. | source-verified |

Every external function, class, algorithm, formula, model convention or protocol the change relies on has a row. Re-use an existing note by citing it rather than re-researching. Reviewers check this table first; an unbacked external claim is a finding.

### Configuration audit

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| Key-validation memo capacity | N/A | `MAX_KEY_BYTES` bounds cached successful key entries; eviction causes revalidation | N/A | `test_repeated_key_validation_reuses_success_and_matches_original` and existing refusal/property tests | defect: key-byte limit does not justify entry-count limit |
| Projection memo capacity | N/A | `MAX_KEY_BYTES` bounds entries per storage instance; lock contention skips memoization | N/A | `test_projection_memo_counts_and_attempt_invalidation` | defect: key-byte limit does not justify entry-count limit |
| Digest framing | N/A | Eight-byte length prefix retained; serialized bytes compared with scalar implementation | N/A | `test_batch_values_match_serial_encoding`, `test_batch_hash_update_count` | protocol-bound |
| Existing storage and decode settings | Existing runtime profiles and `curation.profile.approval` | Unchanged | Existing examples | Existing override/refusal tests, not independently rerun in full | configurable |

An unclassified runtime literal, ignored configured field, hidden material default, or a setting without both an override test and a refusal test, is a release blocker.

## Handoff

- **Current status:** IMPLEMENTING; incomplete and guard red.
- **What was already done:** Key and digest optimizations, count/equality tests, focused tests and static checks above; manager attempt reverted.
- **What the next agent must do:** Replace the two unjustified cache entry bounds with validated configuration and profile/override/refusal coverage, then run the configuration sweep and final-byte checks.
- **What must not be repeated:** Do not present a byte-length limit as an entry-count protocol limit; do not retry the interrupted lifecycle run without investigating; do not claim wall-time speedups.

## Worker completion

- [x] Changes: Key and projection optimizations and their tests; manager attempt reverted.
- [x] Checks: 44 focused tests pass; direct-import selection 351 passed, 1 skipped; broad selection has one guard failure; Ruff and mypy pass; three scratch mutants killed.
- [x] Cleanup: Mutant copies, scripts and test scratch deleted. Interrupted process descendants from the earlier turn were not independently verified. No commit made.
- [x] Remaining: Replace the two unjustified cache bounds with validated configuration; rerun applicable checks on those new bytes.


