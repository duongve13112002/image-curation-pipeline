# T-TOOL-4: small defects of the agent tooling (list, not yet a brief)

Kind: code
R-IDs: R-040
Status: list collected by the PM from reviews and CI windows of 2026-11-11; decision 96 (the user): done in parallel with the pipeline tasks where no files are shared and quota allows; it never delays a pipeline task. An approach scout triages the list first (decision 582); the developer brief follows as a new section of this file.

None of these blocks the pipeline. Items marked **guard** or **delete** change a safety guard or a deletion path: they are high-risk (pre-mortem, two reviewers) and go in their own part.

## A. CI tool and its tests (`tools/ci`)

- A1. `gh_ci.py`: one transient API error while polling (an HTTP 500 from `gh run view`) cancelled a whole run (run 42905227280). The poll must retry a transient error within a profile-bound limit before it gives up.
- A2. `gh_ci.py` about line 184: `gh_json` drops the command's stderr from the error it raises.
- A3. `gh_ci.py` about line 486: every run logs "run <id> does not show the correlation value in its title" although the workflow sets `run-name: CI ${{ inputs.correlation_id }}`; find out whether the check or the workflow is wrong.
- A4. `tools/ci/tests/conftest.py`: the test defaults hold wall-clock limits of 0.5, 0.3 and 0.2 s; T-TOOL-5 raised them per test where a slow runner could miss an injected fault; sweep the rest.

## B. Antigravity launchers and purge ledger

- B1. `gemini-ws.ps1` must refuse a task file that is empty or not in the given commit (it wrote an empty note once and the job returned nothing).
- B2. `gemini-review.ps1`: `-LintWaive` is needed for every one-line prompt; let it lint the note the prompt names instead.
- B3. `agy-record.ps1` has no automated test (T-TOOL-2 retest, N1 P3); N2 to N6 (P4) are in [T-TOOL-2-review.md](T-TOOL-2-review.md).
- B4. `scripts/agy-runner/invoke-job.ps1` writes no purge-ledger line for jobs it starts.

## C. Worker tooling, reports and lint

- C1. `pm_invariants` keeps listing worker results as unread after the PM read them.
- C2. The Codex result file keeps only the completion block of the reply.
- C3. `test_slot.py` picks the system Python on Windows in one path instead of the project interpreter.
- C4. `brief_lint.py`: the `Approach note: none: ...` line accepts only names ending in py, md, yaml, yml, json or ps1 as "the file read" (a `.log` or `.txt` evidence file is refused).
- C5. `ruff check` reports `I001` in `tools/agent-workflow/hooks/tool_monitor.py:28`.
- C6. `test_run_approval_gate.py` depends on the live project binding.
- C7. T-002 residuals: one P3 in `tools/env_report.py` (see the T-002 review record) and no CI smoke step for it.
- C8. The worker PreCompact hook rewrites the `AUTO PROGRESS` section of a task file from a reviewer's session when reviewer and developer share a worktree (seen in T-005a).
- C9. `cli_worker.py`: the job-number lookup (`job_dir.glob`) swallows a listing error.
- C10. Temp trees a Codex job creates on Windows are owned by the Codex sandbox account (`windows_sandbox: elevated`, `tools/agent-workflow/codex_profiles.json:6`), so the user's account is denied access and only an administrator shell removes them (seen: three pytest base temps of the T-TOOL-1 review; the user removed them by hand on 2026-11-11). The job must leave no temp tree behind: it removes what it created before it ends, or the launcher removes it through the same sandbox identity (assumption to verify in the installed Codex: `codex sandbox` runs as that account). The sandbox mode is not loosened.
- C11. `decisions_applied.py check` accepts an `applied:` path that exists only because it is Git-ignored on the machine running the check (decision 119 named `.tmp/pm-state/pm-continuation.md`: clean locally and in the pre-push lint, red in CI window 13); a marker must name a file tracked by Git (or present in the commit being checked).
- C12. `cli_worker.py retire --purge-transcript` deletes the whole Claude project folder of the worker's working directory, so it also removes the transcript of another live worker in the same folder (seen 2026-11-11 with `gpu-dev` and `gpu-review-cl`); purge only the retired session's own file and leave the folder unless it is empty.

## D. Guards and deletion paths (high-risk part)

- D1. **guard** The shell write guard reads `sed -n "${A},${B}p" file` as a write.
- D2. **guard** Session-root ancestor links: a link in an ancestor of the session root is not checked (from the T-TOOL-1 review).
- D3. **delete** `cli_worker.py` and `codex_backend.py` still check a path and then act on the path (check-then-use); move those removals onto the descriptor-anchored operations of `anchored_fs.py`.
- D4. **delete** `purge_tmp.py` cannot remove a test base temp that holds fixture folders named like protected trees or junctions (`.tmp/pm-bt/*` and the worktree base temps stay in `pending_cleanup`); it needs a safe path for base temps the PM created. Same class: `git worktree remove` of `tool-fix` unregistered the worktree and then stopped with "Filename too long" inside a base temp, leaving the plain folder `.tmp/worktrees/tool-fix` (long paths must be handled too).
- D5. **delete** `purge_tmp.py:114-115`: a manifest whose `files` value is a number or `null` ends in a `TypeError` traceback (before any removal); a manifest caught half-written blocks every purge until it is complete (T-TOOL-3 review record, two P4).
- D6. **guard** `process_guard` accepts any literal numeric PID, so a PID copied from a command-line search passes (2026-11-12: worker t012-s67-dev ran `taskkill /PID <n> /T /F` on PIDs from `CommandLine -like '*r2*mut*'` and killed another project's processes). Refuse tree kills (`taskkill /T`, `Stop-Process` over a child query, `kill -- -<pgid>`) and any kill in the same command as a process search (`Get-CimInstance Win32_Process`, `Get-Process`, `pgrep`, `ps`, `wmic`); a PID ledger written by the worker at spawn is the allowed source.
- D8. **CI** `tools/ci/gh_ci.py run` (window 30, 2026-11-12, run 43272613392): `gh run view` returned HTTP 404 right after the dispatch (the new run not yet visible), the tool treated it as an error, tried to cancel ("Cannot cancel a workflow run that is completed", although the run was `in_progress`), and set the repository private while the run kept going; the PM cancelled the run and started window 31. Fix: retry `run view` on 404 for a bounded, configured time after the dispatch, and never set private or report a cancel failure as completion while the run's real status is unknown.
- D7. **gate** `run_approval_gate.py record` exits 2 here: `.agents/project.json` binds no `python.runtime_config_module` (seen 2026-11-12 for the A4 run); bind the project's profile loader so live runs can pass the gate.

## Pieces P4 and P5

Developer, worktree `ttool4`, HEAD b88b1c0. High-risk (deletion path, approval gate): pre-mortem below, two reviewers. Order: P4 (D5, D7) then P5 (D4), same file `purge_tmp.py`.

### Step 0

Root causes (one line each):
- D5: `_protected_paths` (`purge_tmp.py:114-118`) assumes `files` is a list and treats a non-object manifest, a non-object entry or a non-string `path` as "binds nothing" (the number/null case crashes; the other shapes fail open silently).
- D7: the binding is `null`, and the only loader in `src/curation` (`curation.profile.load_profile(path, *, project_root, mode=None) -> Config`, `src/curation/profile/load.py:161`) does not have the interface the gate calls (`loader(profile, root)` then `.settings.model_dump(mode="json")`, `run_approval_gate.py:165-168`): `project_root` is keyword-only, `Config` (`config.py:98`) has `.values` (a `FrozenDict` holding `Sentinel` objects, JSON only via `canonical_json()`), no `.settings`. Per PM answer 2 the gate keeps refusing; no binding change.
- D4: `_find_protected` (`:264-278`) refuses on any nested directory named like a protected tree at any depth and has no way to tell a fixture folder from a real one; `_remove` (`:327-336`) uses path-based `shutil.rmtree` with no `\\?\` prefix, so trees past 259 characters on Windows are left partially.

Class sweep:
- Deletion entry points sharing the protected-name or manifest logic: only `purge_tmp.py` (`archive-remove`, `purge-children`, `purge-older`). Finding: `archive_remove` (`:394-428`) never calls `_protected_paths`, so a project candidate manifest binding a file inside a worktree target does not protect it (fix in P4). Other removers (`agy_purge.py` via `anchored_fs`, `cli_worker.py`/`codex_backend.py` = D3/C12 in P8, `setup_project.py:704-716` skill sync) share none of this logic; not touched.
- Readers of `python.runtime_config_module`: `project_config.py:131-171` (validation), `run_approval_gate.py:147-163`, tests `test_project_config.py`, `test_run_approval_gate.py:218-225` (its live profile `configs/evaluation/r3-gen-8gb.example.yaml` does not exist here), docs `.agents/skills/agent-setup/SKILL.md:24`, `config-audit/SKILL.md:14`. No change needed while the binding stays `null`.

Plan:
1. P4/D5: any manifest that is not an object, lacks a list `files`, or has an entry that is not an object with a string `path` -> `SystemExit("refusing: malformed candidate manifest <path>: <what>")`, before any removal; half-written JSON keeps refusing.
2. P4/class: `archive-remove` checks manifest-bound files like the other two commands (kept, reported, exit 1).
3. P4/D7: no code or binding change; record the interface mismatch here; one test proves a bound loader of the wrong signature still exits 2 (never 0).
4. P5/D4 marker: new `purge_tmp.py base-temp create <dir> --creator "<command>"` makes the directory exclusively (refuses an existing path), writes `<dir>/.base-temp-marker.json` {schema, absolute path, directory identity (st_dev, st_ino), 128-bit nonce, creator, time} and appends the same record to `.tmp/pm-state/base-temps.jsonl`. pytest gets `--basetemp <dir>/bt`, because pytest 9.2.0 deletes and recreates the given basetemp (`_pytest/tmpdir.py:194-198`, source-verified), which would erase a marker stored inside it. A marked tree is valid only when the marker is a regular file at the tree root, its path and identity equal the live directory, and the ledger holds the same nonce, path and identity. In a valid marked tree, nested protected names are fixtures; it is removed through `anchored_fs` `open_chain` + `Dir.remove_tree` (links removed as entries, never entered). Every other guard stays: inside `.tmp`, no protected ancestor, top-level name not protected, busy-cwd, manifest binding; the walk skips only the verified marked subtree. Unmarked trees behave as today.
5. P5/long paths: containment is checked on the normalized absolute path first, the `\\?\` form is built after that; if `anchored_fs._win_open` lacks long-path support, fix it there (adds `test_anchored_fs`, `test_agy_purge` to the test set).
6. P5/adoption of today's trees (`.tmp/pm-bt`, `pm-bt2`..`pm-bt8`, `ci-baseline`, `pm-verify`, base temps inside worktree `vlm-dev`): `base-temp list <dir>` prints a bounded listing (top-level entries, every protected-name occurrence with its kind: directory, link, placeholder; size) and its SHA-256; `base-temp adopt <dir> --listing-sha <sha> --by "<decision/user words>"` takes one path (no glob), recomputes the listing, writes the marker and an `adopt` ledger line only if the digest matches. A worktree itself is never adopted; its marked base temps go first, then `archive-remove` of the worktree.

Pre-mortem (each item has a test, synthetic trees under `--basetemp`):
- D5: null/number/string/object/true `files`, entry `{"path": 5}` or `"x"`, top-level list -> refusal naming the file, no traceback, a sentinel file in a sibling child survives; truncated JSON still refuses; the refusal comes before the first removal (three children, manifest seen after two sort first).
- class: project manifest binds a file inside an `archive-remove` target -> kept, exit 1.
- D7: binding `null` -> exit 2; binding to a wrong-signature loader (temp binding, labelled double module) -> exit 2, manifest not written.
- D4 forged marker: copied to another directory (path mismatch), nonce missing from the ledger, directory removed and re-created at the same path (identity change), marker that is a link or a directory, hand-written marker without ledger line -> refused as today.
- D4 `create` on an existing directory, or a path outside `.tmp` / under `pm-state` -> refused, nothing written.
- D4 links: a junction (Windows, skip if refused) or symlink inside a marked tree, also one named `.secrets`, pointing at an outside directory with a sentinel -> link gone, sentinel intact.
- D4 guards kept: marked tree under `.tmp/pm-state/x`, a marked tree named `models`, busy cwd inside, manifest-bound file inside -> refused or kept.
- D4 walk skip: a worktree with a marked base temp holding `.secrets` fixtures plus an unmarked sibling `models/` with real content -> refused for the sibling.
- D4 long path: a tree deeper than 300 characters is removed fully; `..` and a `\\?\`-prefixed outside path are refused.
- D4 adoption: tree changed after `list` -> refused; two paths or a glob -> refused; ledger `adopt` line written once.
- D4 partial removal (a labelled double makes one entry fail) -> "left partially", exit 1, never "removed".

Research required before code: `anchored_fs` `remove_tree` link handling and `_win_open` long-path behaviour (source); `os.stat(dir).st_ino` on Windows NTFS in Python 3.12.10 (source plus experiment); `os.scandir`/`lstat` with `\\?\` paths (experiment). Notes go in `docs/note/` only if an external claim is used.

Configuration impact: tooling outside the runtime profile; no profile key. New literals: marker file name, ledger path, schema id (protocol-bound); `PROTECTED_NAMES` unchanged (safety-bound); nonce size (safety-bound). Configs sweep, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, digest-pin suites: not applicable (tooling outside the runtime profile).

Tests (once, after the last edit, through `test_slot.py`): `tools/agent-workflow/tests/test_purge_tmp.py`, `test_run_approval_gate.py`, `test_project_config.py`, plus `test_anchored_fs.py`, `test_agy_purge.py` if `anchored_fs.py` changes; ruff check and format check on changed files; 3-10 targeted mutants.

Finish line: every pre-mortem test passes, the mutants are killed, `ruff` clean, and `base-temp list` runs on a synthetic copy of a `pm-bt`-like tree and prints a digest. No deletion runs against a real tree.

Questions (default applied if no answer):
1. A manifest without a `files` key: refuse (default) or treat as binding nothing?
2. D7: keep refusing (default, per answer 2), or add an adapter `curation.profile.load_runtime_settings(profile, root)` returning resolved settings (runtime code, config audit)?
3. `adopt` is PM-only by convention plus the ledger log (default); should a worker-mode `tool_guard` rule block it as well (a guard change, outside P4/P5)?
4. Fold the `archive-remove` manifest gap into P4 (default yes)?
5. If long paths need it, may `anchored_fs.py` (shared with `agy_purge.py`) change (default yes, with its tests)?

PM answers (2026-11-12): 1 refuse; 2 keep refusing, adapter later; 3 convention plus log, worker-mode `tool_guard` block goes to P7; 4 yes; 5 yes if needed.

### Build log

- Research: probe `.tmp/T-TOOL-4/probe_long.py`: `anchored_fs.open_chain("\\\\?\\<scratch>")` + `remove_tree` removed a 478-character tree (14 entries, no failure), so `anchored_fs.py` needs no change; NTFS directory `st_ino` differs after rmdir + mkdir at the same path (experiment); `LongPathsEnabled` = 1 on this machine, so the `\\?\` form is what keeps other machines working.
- P4 done in code: `_bound_paths` refuses every malformed manifest shape; `archive_remove` checks manifest-bound files. P5 in code: marker, ledger, `base-temp create|list|adopt`, verified-subtree skip in `_find_protected` and `_archive_reports`, `_remove_tree` through `anchored_fs` for every directory (replaces `shutil.rmtree` + `_on_error`; read-only files cleared first, as `_on_error` did). Next: tests.
- Tests written (every pre-mortem group); dev run found `\\?\` paths refuse `/` (fixed in `_inventory`). Self-review found a fail-closed gap: a worker's `create` writes its worktree's ledger, which the PM's purge did not read; fixed (`_checkout_of`, ledger of the worktree holding the target) with a test both ways. Docs updated. Next: final checks.

### Handoff (P4 and P5)

**Result.** D5: every malformed candidate manifest (not an object, `files` missing, `null`, a number, a string, an object or `true`, an entry that is not an object with a string `path`) is `refusing: malformed candidate manifest <path>: <what>` before any removal, for all three commands; a half-written one still refuses (`cannot parse`). Class sweep: `archive-remove` now keeps a target holding a manifest-bound file (exit 1). D7: no code or binding change. The binding stays `null` because `curation.profile.load_profile(path, *, project_root, mode=None)` takes `project_root` by keyword only and returns a `Config` with `.values` (a `FrozenDict` holding non-JSON `Sentinel` objects, JSON only via `canonical_json()`), not `.settings.model_dump()`; a test proves that binding it still exits 2 and writes nothing. D4: `base-temp create|list|adopt` as planned; verified base temps are removable with protected-name fixtures; every directory removal goes through `anchored_fs` with the `\\?\` form on Windows.

**Checks (final bytes, once):** `test_slot.py` + `pytest -q -n 2` on `test_purge_tmp.py`, `test_run_approval_gate.py`, `test_anchored_fs.py`, `test_agy_purge.py`, `test_project_config.py`: `332 passed, 7 skipped in 7.57s` (skips pre-existing: gate live profile, 5 anchored_fs/agy_purge platform or symlink-privilege skips). `ruff check` on the 3 changed Python files: `All checks passed!`; `ruff format --check`: `3 files already formatted`. Mutants (scratch copies via `.tmp/T-TOOL-4/mutants.py`, tracked file never edited; result `.tmp/T-TOOL-4/mutants.txt`): 11/11 killed (M1 `files` not a list read as nothing, M2 missing key, M3 archive-remove ignores manifest, M4 marker path, M5 identity, M6 ledger, M7 create on existing dir, M8 adopt digest, M9 adopt a checkout, M10 nested protected name inside a marked dir skipped, M11 any ancestor's ledger trusted). CLI smoke: `base-temp list` on a synthetic tree in this worktree's `.tmp` printed the listing and digest, exit 0. No deletion, `create` or `adopt` ran outside test base temps.

**Tests added (pre-mortem group -> test):** D5 shapes x 3 commands (27 cases), half-written x 3, empty list passes, Hypothesis property on `_bound_paths` (150 derandomized examples); class: archive-remove keeps a bound file; D7: null binding, wrong-signature real loader; create refusals (existing, `pm-state/x`, `models`, `..` escape into `pm-archive`, glob, outside, `.tmp` itself, link, empty creator); 7 forgeries (copied, moved, ledger line missing, re-created, hand-written, marker directory, marker junction); links inside (one named `.secrets`) removed, sentinel intact; guards kept (protected ancestor, protected own name, busy cwd, manifest-bound file); walk skips only the marked subtree; worker ledger verified only inside a checkout; long path (> 300 characters) marked tree and plain `_remove`; `\\?\` outside path refused; adoption happy path (logged once, no `.secrets` names printed, second adopt refused), changed tree x 4, one path / glob / empty `--by` / checkout; partial removal (labelled double on `anchored_fs.Dir.unlink`) reported as "left partially", exit 1.

**Configuration audit.** No runtime profile key (tooling outside the profile); the configs sweep, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth` and digest-pin suites do not apply. CLI values: `--creator`, `--by`, `--listing-sha`, `<dir>`: validated, override (happy-path) and refusal tests above. Literals: `MARKER_NAME`, `MARKER_SCHEMA`, `MARKER_EVENTS`, ledger path, `GLOB_CHARS`, `\\?\`/`\\?\UNC\` prefixes, pytest `<dir>/bt` hint: protocol-bound; `NONCE_BYTES` (16), `MAX_MARKER_BYTES` (64 KiB), `PROTECTED_NAMES` (unchanged): safety-bound; `LISTED_PER_SECTION` (40): protocol-bound (report layout; the digest covers every entry).

**Deviations (reasons):** (1) `_remove` uses `anchored_fs` for every directory, not only marked ones: one removal path, no link followed anywhere from the project root down, long paths everywhere, and it retires the deprecated `shutil.rmtree(onerror=)`. (2) Ledger lookup also reads the worktree holding the target (found in self-review; without it worker base temps never verify). (3) `_archive_reports` skips verified base temps (fixtures are not reports). (4) The protected-name walk of an unmarked tree keeps plain paths (the T-TOOL-3 denial tests match plain paths); past 259 characters with the system long-path setting off it fails closed ("cannot list"), never open.

**Risks.** Marker plus ledger trust equals write access to the tree and the ledger (same model as the worker registry); `adopt` is PM-only by convention plus the ledger line. `_clear_readonly` is path-based (lstat then chmod): a file swapped for a link in between gets its target's read-only attribute cleared, never deleted.

**not_run:** POSIX run of the new tests (Linux CI covers it: symlink branches of `make_link`); the PM's adoption of today's trees (after the merge, by the PM).

**Noticed, not done:** a `load_runtime_settings` adapter in `curation.profile` (later runtime task with its own configuration audit); a worker-mode `tool_guard` block for `base-temp adopt` (new P7 item); `test_run_approval_gate.py` live-profile test names `configs/evaluation/r3-gen-8gb.example.yaml`, which does not exist here (C6); `git worktree remove` "Filename too long" comes from Git (`core.longpaths`), so a hint `git -c core.longpaths=true worktree remove <path>` in ORCHESTRATION is the PM's call.

**Changed files:** `tools/agent-workflow/purge_tmp.py`, `tools/agent-workflow/tests/test_purge_tmp.py`, `tools/agent-workflow/tests/test_run_approval_gate.py`, `tools/agent-workflow/README.md` (purge_tmp row), `.agents/ORCHESTRATION.md` (section 4 Step 0), this file. Git: uncommitted, no Git writes.

- **Current status:** P4 and P5 built and checked; awaiting two reviewers (high-risk).
- **What was already done:** D5, the archive-remove gap, D7 record, D4 marker/ledger/adoption/long paths, tests, 11 mutants, docs.
- **What the next agent must do:** review `purge_tmp.py` (`_bound_paths`, `archive_remove`, `_find_protected`, `_base_temp_problem`, `_checkout_of`, `_remove_tree`, `base_temp_*`) and the new tests; after merge the PM adopts `.tmp/pm-bt`, `pm-bt2`..`pm-bt8`, `ci-baseline`, `pm-verify` and the base temps inside `vlm-dev` one by one (`base-temp list`, read, `adopt`), then purges.
- **What must not be repeated:** the long-path probe (`anchored_fs` needs no change); binding `curation.profile.load_profile` to the gate (proven not to fit).

### Fix round 1 (reviews of a3be4c5: Claude FAIL 1 P2; Codex partial, probes)

Progress log:
- Codex probes `.tmp/rp45/test_review_probes.py` on a3be4c5: `1 failed, 9 passed`; REPRO printed for: adoption of a replaced tree with a stale listing, digest replayed at another path, worker forgery via worktree ledger, removal race, malformed manifest of the target checkout ignored, ancestor junction, target checkout's valid manifest ignored; D7 control passed (exit 2, nothing written); `purge-older` partial control failed only because the probe passed `-1` hours (probe input, not a defect). All leads confirmed.
- Code done in `purge_tmp.py`: (1) `_LedgerCache` reads only this checkout's ledger (reverses my round-0 "read the worktree's ledger" addition, per PM decision); `_holds_checkout_state` refuses a checkout, a `.tmp`, or a ledger holder as a base temp (verify and adopt). (2) digest v2 (`LISTING_SCHEMA`) binds target path, root identity, per-entry identity and `st_mtime_ns`; `list` logs a `listing` event; `adopt` needs the latest listing of that path and a fresh equal digest. (3) identity captured before the checks (`_checked_identity`) and compared in `_remove` and under the held handle in `_remove_tree` (POSIX re-check before rmdir kept). (4) `_find_protected` collects nested checkouts; their manifests are read (`_checkout_bindings`): malformed -> per-target refusal + exit 1, bound file -> kept. (5) `_inside_project` refuses any spelling whose abspath differs from the resolved path (link in any component). (6) NUL -> `refusing: cannot resolve`. (7) `removed` ledger events consume the nonce (`_consume`).
- Tests: 164 passed (dev run). Next: confirm the new tests fail on a3be4c5 (scratch copy), mutants, probes rerun, cleanup of `.tmp/rp45` trees, docs, final run.
- Done: see the handoff below.

**Root causes (one line each, all confirmed):**
1. P2: `_LedgerCache` also trusted `<worktree>/.tmp/pm-state/base-temps.jsonl`, a file the worker writes, so a hand-made marker plus ledger line verified any tree in that worktree (its `.tmp` included). **This reverses my round-0 addition** ("read the worktree's ledger"): per PM decision only the ledger of the checkout where the purge runs is trusted, and a worker's base temp goes only after the PM adopts it.
2. The listing digest hashed only kind, path and size, unbound to the target path or to entry identity, and `adopt` accepted any digest equal to a fresh one, listed or not.
3. Checks ran on a path and the removal re-resolved the same path later: a tree swapped in between was removed unchecked.
4. Manifests were read only for the checkout enclosing the target's parent; a checkout inside the target (the worktree itself) was never scanned, so its malformed manifest was skipped and its bound files were deleted.
5. `_inside_project` resolved links before checking, so `alias/x` silently became `actual/x`.
6. `_protected_paths` caught `OSError`/`RuntimeError` only; `Path.resolve` raises `ValueError` for a NUL.
7. A ledger record stayed valid after its tree was removed, so a replayed marker in a re-created directory with a reused `(st_dev, st_ino)` verified again.

**Fixes:** 1 `_LedgerCache` reads only `_ledger_path()` of this checkout; `_holds_checkout_state` refuses a checkout, any `.tmp`, or a tree holding a ledger (`pm-state/` or `.tmp/pm-state/`) in verify and adopt. 2 `LISTING_SCHEMA` `base-temp-listing/2`: rows (root included) carry kind, path, size, `st_mtime_ns`, `st_dev`, `st_ino`; the digest also hashes the target path; `list` appends a `listing` line; `adopt` needs the latest listing of that path and a fresh equal digest. Content hashing rejected: it reads gigabytes and fixture credentials, and the identity plus mtime already change on any rewrite. 3 `_checked_identity` before the checks; `_remove` compares it, `_remove_tree` holds the target handle (Windows: blocks rename) and compares again before removing anything (POSIX re-check before `rmdir`). 4 `_find_protected` collects every checkout met (outside verified base temps); `_checkout_bindings` per checkout: malformed -> per-target refusal plus exit 1 (never mid-loop `SystemExit`, so earlier targets are not half-handled), bound file -> kept. 5 `_inside_project` refuses when `abspath` differs from the resolved path. 6 `ValueError` joins the caught set. 7 `_consume` appends a `removed` line for every verified base temp a removal took; verify refuses a consumed nonce.

**Probe evidence:** Codex probes on a3be4c5: 8 REPRO lines plus the D7 control (pass) and the `purge-older` control (failed on the probe's own `-1` input). Same probes on the fix: the 7 defect probes now fail (the defects are gone; `test_guard_to_delete_replacement` fails by `TypeError` because its wrapper takes one argument, and my own race test covers that scenario). New tests run on a scratch copy of a3be4c5's `purge_tmp.py` (`.tmp/T-TOOL-4/old_check.py`): `27 failed, 3 passed` (the 3 are the pre-existing added/removed/resized cases).

**Class sweep (where a tree is judged removable; data a worker can write?):** marker verify: marker is worker-writable, now matched only against the PM ledger, plus path, identity and unconsumed nonce. Ledger read: PM ledger only (worker cannot write it unless it runs main's copy, the same trust as the worker registry). Adoption digest: tree data is worker-writable, now bound to path, identity and mtime, plus the PM-ledger listing line. Manifest scan: enclosing checkout and every checkout inside the target (worker-writable manifests can only keep a tree, never free one). Link and ancestor checks: target link removed as a link; any linked component refused; protected ancestors as before. Check-to-removal gap: identity re-checked under a held handle. Busy registry: PM state, unchanged. `_archive_reports` skip: only PM-verified base temps. **Residual (recorded, not fixed):** the content of a held directory can still change after the scan (a worker moving a protected tree into a target it owns between the check and the removal; the handle pins the directory, not its children); `_clear_readonly` is path-based (attribute only).

**Checks (final bytes, once):** `test_slot.py` + `pytest -q -n 2` on `test_purge_tmp.py`, `test_run_approval_gate.py`, `test_anchored_fs.py`, `test_agy_purge.py`, `test_project_config.py`: `356 passed, 7 skipped in 18.04s` (the same 7 pre-existing skips). `ruff check`: `All checks passed!`; `ruff format --check`: `3 files already formatted`. Mutants (scratch copies, `.tmp/T-TOOL-4/mutants_r1.py`, result `mutants-r1.txt`): 6/6 killed (R1 checkout verifies, R2 digest without identity/mtime, R3 held identity not compared, R4 nested manifests skipped, R5 alias accepted, R6 consumed nonce accepted).

**Cleanup:** removed with `anchored_fs` (entry by entry, links as entries): the reviewers' `.tmp/rp45/{bt1, hypothesis, outside-al, proj-*}` and my scratch. **Left:** `.tmp/rp45/control-bt`, `probe-bt`, `suite-bt` refuse access to this account (`WinError 5`): Codex-sandbox-owned trees (item C10), so an administrator shell or the sandbox identity must remove them; `.tmp/codex-run` is not mine. Kept: both review files, `test_review_probes.py`, and `probe.py`/`run_suite.py` (files, not trees).

**Changed files (round 1):** `tools/agent-workflow/purge_tmp.py`, `tools/agent-workflow/tests/test_purge_tmp.py`, `tools/agent-workflow/README.md`, `.agents/ORCHESTRATION.md`, this file. Git: uncommitted, no Git writes.

- **Current status:** fix round 1 complete; all 7 findings confirmed and fixed; ready for the delta re-review.
- **What was already done:** root causes, fixes, 27 new tests failing on a3be4c5, 6 mutants killed, probes rerun, docs, cleanup.
- **What the next agent must do:** re-review the delta (`_LedgerCache`, `_holds_checkout_state`, `_base_temp_check`, `_consume`, `_inventory`/`_listing_digest`/`_latest_listing`, `base_temp_adopt`, `_checked_identity`/`_remove`/`_remove_tree`, `_checked_refusal` nested manifests, `_inside_project`); remove the three sandbox-owned `.tmp/rp45` trees with the right identity.
- **What must not be repeated:** trusting a worktree's ledger; a digest without path and identity binding.

### Linux fix (T-TOOL-4L)

CI window 24 (run 43207475676, main 9568ab7; tools unchanged at 5720522): ubuntu 3.11/3.12 red on two `test_purge_tmp.py` tests, Windows green. Worktree `ttool4l`. R-031 (tooling), decisions 73, 153. Log: `.tmp/T-TOOL-4L/ci24-failed.log`.

#### Step 0

Root causes:
- F1 `forged...[recreated]` (`:983`): `_base_temp_check` (`purge_tmp.py:600-650`) binds the tree only by path, directory `(st_dev, st_ino)` and a nonce; the nonce is retired only by a purge removal (`_consume`), and the forge removes with plain `_remove` (as any `rm -rf`, `shutil.rmtree` or worker cleanup would). Linux: a freed inode number is handed out again, so the re-created directory gets the same `(st_dev, st_ino)`: CI proves it (the only path to `None` is `identity == _identity(tree)`, experiment class). Windows passes: Python 3.12 `st_ino` is the NTFS 64-bit file reference number whose top 16 bits are a sequence number bumped on MFT-record reuse (documented, Microsoft file-ID docs, recalled; no network in this task) and experiment here (`.tmp/T-TOOL-4L/probe_identity.py`, Python 3.12.10, NTFS): re-created directory and file get a new `st_ino`. No birth time on Linux: `os.statx` absent in 3.12.10 (experiment), `st_birthtime` not filled on Linux (Python `os.stat_result` docs, recalled). POSIX `st_ctime` is the status-change time: set at creation, updated by write, chmod, chown, link, unlink, rename and utime, never settable by the owner (man 7 inode, recalled); Windows `st_ctime_ns` equals `st_birthtime_ns` (experiment) and a hard link leaves it unchanged (experiment; harmless there because file IDs are not reused).
- F2 `replayed...` (`:1428`): two identity sources. `_remove_tree` (`:526-531`) compares `expected` (via `_identity`) with the raw `held.ident` on POSIX but with `_identity(os.lstat(held.path))` on Windows, so the `_identity` double holds only on Windows. The double is right; the code is wrong: one source, `_identity(held.stat())`, on both platforms.

Fix (F1, chosen from the evidence): bind the marker FILE too. `_mark` writes the marker first (exclusive), takes its `fstat` stamp `[st_dev, st_ino, st_ctime_ns]`, waits until a probe file in the tree gets a later `st_ctime_ns` (bounded), then appends the ledger line with that stamp (on any failure it removes its marker; a marker without ledger line never verifies anyway). Verify requires the live marker's stamp (and the opened file's `fstat`) to equal the ledger's. A re-created tree needs a new marker file whose change time is later than the bound one (the clock wait makes that hold even inside one timestamp granule); a kept-alive original via hard link or rename gets a new ctime on POSIX. Rejected: birth time (absent on Linux), ext4 `i_generation` ioctl (not on every file system, no Windows analogue), a secret in the tree (copyable). Residual: root changing the clock or the FS timestamps; Windows binds creation time (settable), but there the file ID is never reused. `MARKER_SCHEMA` -> `base-temp/2` (old markers stop verifying with a clear reason).

Class sweep (identity treated as unique over time):
- marker binding: strengthened (above).
- held-handle recheck before removal: written reason. A reused number needs a newly created directory at the path between check and removal, which gives no more than moving content into the checked tree in that window (the recorded round-1 residual); the guard targets a rename of an existing tree (inode kept). Post-empty recheck: the fd is held (pins the inode) in `anchored_fs._remove_dir`; in `_remove_tree` after close only `rmdir` follows, which removes only an empty directory.
- adopt digest: written reason. Rows bind path and kind directly; contents were never hashed, and an in-place rewrite with `utime` already keeps identity and mtime, so reuse adds no capability.
- `removed` consumption: keyed by a 128-bit random nonce, not identity. Safe.
- `listing` line `identity`: informational, read by nothing. Safe.
- `anchored_fs` `open_dir`/`read_file` lstat-vs-fstat: a reused number still names an object inside the held parent opened with `O_NOFOLLOW` (kind rechecked on the fd), so no link is followed and nothing outside the chain is reached. Safe.

Plan (finish line: both CI tests pass by the reasoning shown and on Windows by running; new tests pass here):
1. Tests: F2 double also patches `_ctime_ns` ("inode and granule both reused", so the `removed` line is what refuses); new: re-created tree under an `_identity` double refused on every platform; `_mark` returns only after a fresh file's ctime passes the bound one; `_remove_tree` honours the `_identity` double on both platforms; `_mark` ledger failure leaves no marker; `Dir.stat()` in `test_anchored_fs.py`.
2. Code: `_ctime_ns`, marker stamp, `_mark` order plus clock wait, verify check, schema bump; `anchored_fs.Dir.stat()`; `_remove_tree` single identity source.
3. 3-6 mutants (scratch), ruff and format check, test sets once with `-n 2`, README row; ORCHESTRATION section 4 only if behaviour it states changes.

Configuration impact: tooling outside the runtime profile; no profile key. New literals: probe file name (protocol-bound), clock-wait deadline 5 s and poll 10 ms (safety-bound), schema id (protocol-bound).

Questions (default applied if no answer):
1. Old `base-temp/1` markers (any made since 9568ab7) stop verifying; recovery is delete the marker by hand, then `list` + `adopt`. Default: bump, README line; `adopt` keeps refusing a tree that holds a marker.
2. Clock wait bound 5 s, poll 10 ms; on timeout `create`/`adopt` refuse and remove their marker. Default yes.
3. Held-handle recheck and adopt digest: written reasons only (default), or also bind `st_ctime_ns` there (stricter; a tree changing during the checks would be kept)?
4. Hard-link and rename replay on POSIX: written reason only (a POSIX-only test cannot run here). Default yes.

PM answers (2026-11-12): approved as planned; 1 bump to `base-temp/2`, one README recovery line; 2 yes (5 s, 10 ms, refuse on timeout); 3 written reasons only; 4 written reason, citing why `link()` and `rename()` change the marker's ctime.

#### Build log

- Tests first: 7 new or changed tests failed on the unfixed code on Windows (the `_identity` double reproduces the Linux inode reuse: `test_a_recreated_tree_with_a_reused_identity_never_verifies`), 9 control tests passed.
- Fix: `anchored_fs.Dir.stat()`; `_remove_tree` uses `_identity(held.stat())`; `_ctime_ns`, `_marker_stamp`, `_fs_clock_ns`, `_await_clock`; `_mark` marker first, clock wait, ledger line with `marker` stamp, marker removed on failure; `_base_temp_check` compares lstat/fstat stamps and the ledger stamp; schema `base-temp/2`. Targeted run: 16 passed. Next: full sets, mutants, lint, docs.
- First full run (`-n 2`): 3 then 2 base-temp tests failed intermittently with "marker was replaced while it was read". Experiment (400 fresh files, NTFS, Python 3.12.10): by-name `os.lstat` reported a different `st_ctime_ns` than `fstat` of the same file for 21 of them (about 11 ms apart); `st_dev`/`st_ino` always equal, and the handle-based values agree with each other. Fix: the stamp is read from the open marker handle (as `_mark` takes it); lstat and fstat are compared by `_identity` only. Stress probe after the fix: 400/400 create-then-verify cycles verified.

#### Handoff (T-TOOL-4L)

**Result.** A re-created tree with a copied marker no longer verifies on Linux or Windows: the PM ledger also binds the marker file's `[st_dev, st_ino, st_ctime_ns]` (read from its open handle), and `_mark` returns only after the file-system clock has passed that change time (probe files with fresh random names, at most `CLOCK_WAIT_SECONDS` 5 s, polling every 10 ms; on timeout `create`/`adopt` refuse and the directory stays unmarked; any failure after the marker is written removes it). `MARKER_SCHEMA` is `base-temp/2`; `/1` markers are refused ("marker does not match base-temp/2"). `_remove_tree` takes the held identity from one source on both platforms, `_identity(held.stat())` (new `anchored_fs.Dir.stat()`: POSIX `fstat` of the descriptor, Windows the pinned path; a closed `Dir` raises `EBADF`).

**Why the two CI tests pass on Linux (reasoning; the PM's CI window is the proof):**
- `:983` `[recreated]`: the re-created directory may reuse the inode, so path, directory identity, nonce and ledger entry all match and no `removed` line exists. The marker in it is a new file written after `create` returned, so its change time is later than the bound one (`_await_clock` made the file-system clock pass the bound value before the ledger line was written). The ledger entry's `marker` differs, so the reason is "the marker file was replaced or changed after it was marked", never None; `purge_children` refuses it (1). On Windows the directory identity already differs.
- `:1428` replay: with `_identity` and `_ctime_ns` doubled to constants, `_checked_identity` and `_identity(held.stat())` both give `[1, 2]` on POSIX as on Windows, so the first removal goes through and writes the `removed` line; the clock wait reads the real ctime (`_fs_clock_ns`), so it ends. The re-created tree then fails on the consumed nonce, as asserted.

**Class sweep (identity as unique over time):** marker binding: strengthened (above). Held-handle recheck before removal: safe by reason; a reused number needs a newly created directory at the path between check and removal, which gives no more than moving content into the checked tree in that window (the recorded round-1 residual); the guard targets a rename of an existing tree, which keeps its inode. Post-empty recheck: in `anchored_fs._remove_dir` the descriptor is held, so the inode cannot be freed and reused; in `_remove_tree` only `rmdir` follows the closed handle, and `rmdir` removes only an empty directory. Adopt digest: safe by reason; rows bind path and kind directly, contents were never hashed, and an in-place rewrite plus `utime` already keeps identity and mtime, so reuse adds no capability. `removed` consumption: keyed by a 128-bit random nonce. `listing` line `identity`: informational, read by nothing. `anchored_fs` `open_dir`/`read_file`: a reused number still names an object inside the held parent, opened with `O_NOFOLLOW` and kind-checked on the descriptor, so no link is followed and nothing outside the chain is reached. Hard-link or rename replay on POSIX (the original marker inode kept alive outside the tree, then put back into a re-created tree): `link()` "shall mark for update the last file status change timestamp of the file" (POSIX.1-2017 `link`, documented, recalled: no network in this task); Linux inode(7): `st_ctime` changes when inode information such as the link count changes (documented, recalled). For `rename()` POSIX leaves the source's ctime update to the implementation; ext4 (`ext4_rename`: "set the ctime for inodes on a rename") and tmpfs (`shmem_rename2`, `simple_rename_timestamp`) update it (source, recalled, not re-read). Either way the put-back marker gets a later ctime than the bound one. Residual: root changing the clock or timestamps; a file system that keeps ctime on rename (rename replay only); on Windows the bound time is the creation time (settable by the owner), harmless there because NTFS file IDs are not reused (experiment: re-created directory and file get new `st_ino`).

**Checks (final bytes, once):** `test_slot.py` + `pytest -q -n 2` on `test_purge_tmp.py`, `test_anchored_fs.py`, `test_agy_purge.py` (every test importing a changed module): `307 passed, 6 skipped in 8.16s` (pre-existing platform skips). `ruff check` on the 4 changed Python files: `All checks passed!`; `ruff format --check`: `4 files already formatted`. Before the fix the 7 new or changed tests failed on Windows (the `_identity` double reproduces the Linux reuse). Mutants (scratch copies, tracked files untouched): 6/6 killed: M1 held identity not compared, M2 ledger marker stamp ignored, M3 no clock wait, M4 marker kept on failure, M5 stamp without change time, M6 `Dir.stat` on a closed handle.

**Tests added or changed:** `test_a_replayed_marker_of_a_removed_tree_never_verifies_again` (also doubles `_ctime_ns`); `test_a_recreated_tree_with_a_reused_identity_never_verifies` (labelled `_identity` double, every platform); `test_a_mark_returns_only_after_the_file_system_clock_passed_the_marker`; `test_a_failed_mark_leaves_no_marker_and_no_ledger_line` x2 (clock double, ledger double); `test_a_marker_of_the_previous_schema_no_longer_verifies`; `test_the_held_identity_comes_from_identity_on_every_platform` x2; `test_stat_of_a_held_directory_names_that_directory` (`test_anchored_fs.py`).

**Configuration audit.** No runtime profile key; the configs sweep, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth` and digest-pin suites do not apply. New or changed literals: `MARKER_SCHEMA` `base-temp/2`, `CLOCK_PROBE_NAME`: protocol-bound; `CLOCK_WAIT_SECONDS` 5.0, `CLOCK_POLL_SECONDS` 0.01: safety-bound (PM answer 2; timeout refusal tested with a labelled double). No other value added.

**not_run:** the Linux run of these tests (the PM's CI window on this branch); the POSIX-only `Dir.stat` branch (`fstat`) runs only there.

**Changed files:** `tools/agent-workflow/purge_tmp.py`, `tools/agent-workflow/anchored_fs.py`, `tools/agent-workflow/tests/test_purge_tmp.py`, `tools/agent-workflow/tests/test_anchored_fs.py`, `tools/agent-workflow/README.md` (purge_tmp row: marker stamp, clock wait, `/1` recovery), `.agents/ORCHESTRATION.md` (section 4: `/1` markers count as unmarked), this file. Scratch removed (41 205 entries through `anchored_fs`, no failure) except `.tmp/T-TOOL-4L/ci24-failed.log`. Git: uncommitted, no Git writes.

**Noticed, not done:** other by-name `lstat` timestamp reads on Windows (`_inventory` rows take `st_mtime_ns` by name; a stale value would only make `adopt` refuse, fail closed).

- **Current status:** T-TOOL-4L built and checked on Windows; awaiting the PM's CI window (Linux) and review.
- **What was already done:** root causes, regression tests (fail before, pass after), fix, NTFS lstat-vs-fstat finding and fix, 6/6 mutants, ruff, README, ORCHESTRATION section 4.
- **What the next agent must do:** run CI on branch `ttool4l`; review `_mark`, `_await_clock`, `_fs_clock_ns`, `_base_temp_check`, `_remove_tree`, `Dir.stat`; after merge, re-adopt any tree with a `base-temp/1` marker (delete marker, `list`, `adopt`).
- **What must not be repeated:** treating `(st_dev, st_ino)` as unique over time on POSIX; reading the marker stamp by name on Windows (use the open handle).

#### Review test gaps (Opus review PASS of `5720522..b597018`; tests only)

- Tests: reused-identity test now copies the marker with `shutil.copy2` plus `os.utime` to the bound mtime; new `test_a_mark_waits_through_a_clock_reading_equal_to_the_marker_change_time` (`_fs_clock_ns` double: bound, then bound+1) and `test_a_marker_whose_open_file_is_not_the_inspected_entry_is_refused` (module `open` double opens a same-bytes decoy, plus a real control). Mutants on scratch copies: R-a mtime binding, R-b `<` clock wait, R-c lstat-vs-fstat check deleted, S-1 schema `/1`: all killed, each by its pinning test. Final bytes: `309 passed, 6 skipped` (`-n 2`, three files); ruff `All checks passed!`, format `1 file already formatted`. No source change.
- Guards and pinning tests (fails when removed or weakened): clock wait: M3 (no wait), R-b (`<`); stamp binding: M2 (ignored), M5 (no ctime), R-a (mtime); one identity source: M1, `test_the_held_identity_comes_from_identity_on_every_platform`; `Dir.stat`: M6 (closed handle), `test_stat_of_a_held_directory_names_that_directory`; lstat-vs-fstat check: R-c; `/1` refusal: S-1; marker removal on failure: M4.

## Piece P1

### Step 0

**Goal and finish:** R-040, R-031; fix A1-A4 and D8 in the scoped CI tooling, with fake-CLI regression tests, the requested suite, lint and scratch mutants; no real GitHub calls or Git writes.

**Root causes:** A1/D8: `verify_bound` immediately propagates `run_view` errors; `restore` treats an unreadable status as unfinished, ignores the cancellation result, and makes the repository private without confirmed completion. `wait_completed` also conflates expired polling with unknown status. A2: `_exec` joins successful stdout and stderr, so a JSON parse error loses the stderr context; unsuccessful commands retain only the final stderr line without a length bound. A3: both `run_view` and the check request `displayTitle`, and the workflow declares the expected run name; the cause of the observed warning remains unverified and needs a faithful fake-CLI or installed-source investigation. A4: shared fixture deadlines of 0.2-0.5 seconds can expire before slow subprocesses reach injected faults.

**Class sweep:** `verify_bound`, `wait_completed`, `restore`, `cancel_run`, `find_run` and `own_run_from_state` all read run state or correlate dispatch; errors, ambiguous dispatch and failed cancellation must not be interpreted as confirmed completion. `run` always calls `restore`; `ensure_private` also calls it and clears state if already private. `wait_visibility` retries failed reads, `make_private` retries edits/read-back, and `run` switches public; inspect each transition and preserve state whenever an owned run may still exist. `unfinished_runs` failure currently becomes an empty list in `restore`; it cannot prove completion. Other runs remain outside this task's cancellation scope.

**Research and unknowns:** `ci_config.json` is the required-key example/profile, validated by `ci_config.py`; add retry bounds there, with override and refusal tests. `fake_cli.py:63-67` injects counted or permanent failures, but `run view` currently only returns exit 1 for a missing fake run without stderr; extend its scenarios. `gh --version` and `gh run view --help` both failed before execution because the environment denied access to GitHub CLI configuration; actual installed-version exit code and stderr remain unverified, not evidence of a 404 format. The project `.venv/Scripts/python.exe` is absent, so required recall and tests cannot currently run. No retry of the denied access was attempted.

**Configuration impact:** CI tool only, outside the runtime profile. Add validated required operational retry limit(s) to `CiConfig` and `tools/ci/ci_config.json`; reuse configured polling interval, command and lifecycle deadlines where applicable. Audit each changed bound, example, non-default effect, missing/invalid refusal, and retained literal before handoff.

**Plan:** (1) Resolve the installed `gh` research and interpreter availability, then establish A3 with a faithful fake/source evidence; (2) implement bounded transient retries and confirmed-completion gating for all owned-run recovery paths, preserving unknown state and nonzero exit; separate JSON stdout from bounded stderr diagnostics; (3) sweep shared test deadlines and add regressions, update scoped docs; (4) run `tools/ci/tests` once after final edits through the test slot with `-n 2`, ruff checks and 3-10 scratch mutants, then audit and remove scratch.

**Pre-mortem tests:** 404 then visible; persistent 404 until configured limit; one 500 then success; cancel failure or unknown status never makes private; normal green and red runs become private and visibility is confirmed; ambiguous dispatch and `ensure_private` recovery retain state; stderr with successful JSON and malformed JSON; non-default retry effect and missing/invalid limits; slow fake subprocess reaches injected faults; A3 title check with actual requested fields and realistic response.

**Questions (ranked, proposed defaults; approval required before implementation):** 1. Can PM provide an accessible project `.venv` and the installed `gh` version/help and missing-run stderr/exit evidence from an authorized environment? Default: leave these as blockers, never guess or make a live request. 2. Approve the plan, including leaving visibility unchanged and state retained whenever completion of a possibly dispatched run is unconfirmed? Default: yes, as required by D8.

### Build log

- Step 0: inspected the code, profile, workflow and fake-CLI fault mechanism; identified the access and interpreter blockers. Next: PM review and resolution of the evidence/environment gaps.

### Handoff

- **Current status:** Step 0 awaiting PM approval; implementation not started.
- **What was already done:** scoped source inspection and hazard map; no GitHub API call or Git write.
- **What the next agent must do:** resolve the recorded research/environment blockers, then implement only after approval and explicit implementation command.
- **What must not be repeated:** treat failed run lookup or cancellation as completion, or assume the installed CLI's 404 format.

### Build log and interim audit (PM approval, 2026-11-13)

- Added required `run_view_retry_limit`, HTTP 404/5xx view retries, bounded diagnostics, a completion guard, fake failures, initial tests and README text. A3 remains open: the workflow sets `CI ${{ inputs.correlation_id }}` and `run_view` requests `displayTitle`; the fake constructs that title, which cannot establish the real warning's cause. Warning retained.
- The mandated test-slot command failed before pytest: main checkout `test_slot.py` tried to unlink `<main checkout>\.tmp\pm-state\test-slots\slot-0.lock` and got `PermissionError: [WinError 5] Access is denied`. No retry or bypass. Suite and mutants are **not_run**; implementation is incomplete and must not be accepted. Ruff on six changed Python files: `All checks passed!`; format: `6 files already formatted`. Empty scratch directory removed; no test process started.

### Research evidence

| Question | Source | Read | Finding | Class |
|---|---|---|---|---|
| Installed gh and missing run | PM report of gh 2.100.0 (2026-09-03), CI window 30 log line 2, 2026-11-12 | PM-provided experiment, not independently read | exit 1, stderr `failed to get run: HTTP 404: Not Found (https://api.github.com/repos/<owner>/<repo>/actions/runs/<id>?exclude_pull_requests=true)` | experiment |
| Fake fault injection | `tools/ci/tests/fake_cli.py` | source | counted or permanent failures, extended to view 404/500 | source-verified |
| Correlation warning | workflow and `gh_ci.py` | source | matching requested title field and workflow expression; real discrepancy unresolved | source-verified / open question |

### Configuration audit (interim; not accepted)

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override test and refusal test | Retained-literal class |
|---|---|---|---|---|---|
| View retry attempts | `CiConfig.run_view_retry_limit` | integer >= 1, required | `tools/ci/ci_config.json` | `test_retry_limit_override_changes_effect`, `test_invalid_run_view_retry_limit_is_refused`, `test_missing_key_is_refused`; all not_run | configurable |
| Retry interval | `CiConfig.poll_interval_seconds` | existing positive finite validation | `tools/ci/ci_config.json` | retry effect not yet verified; existing refusal tests not_run | configurable |
| Diagnostic length | `DIAGNOSTIC_LIMIT` | 4096-character output bound | source | bounded stderr tests still needed | protocol-bound, pending review |
| HTTP 404/5xx and completion status | wire responses | recognized HTTP status / `completed` | wire protocol | tests added, not_run; further failure-path review required | protocol-bound |

**Remaining:** restore behavior and all existing tests need review, including ambiguous dispatch, cancellation errors, already-private recovery, stderr JSON, and the contradictory earlier README paragraph; run the suite once on final bytes after the slot permission issue is resolved, 3-10 mutants, full audit and handoff. This is an unverified intermediate patch, not a completed fix.

### Continuation result and configuration audit

PM corrected the limiter path to this worktree; the prior denial concerned the main checkout's slot directory. Reviewed ambiguous dispatch, unreadable/corrupt state, run-view errors, unconfirmed cancellation and already-private recovery. Unknown completion retains state and visibility; a known completed run restores private and verifies read-back. A3 remains unresolved: the local fake models the expected title but cannot establish GitHub's actual cause; warning retained.

Checks on final Python bytes: `python -B tools/agent-workflow/test_slot.py -- <project-python> -m pytest tools/ci/tests -q -n 2 --basetemp <scratch>/pytest`: `225 passed in 87.80s (0:01:27)`. An earlier suite had 224 passed before the retry-interval test was added. `ruff check` on the seven changed Python files: `All checks passed!`; `ruff format --check`: `7 files already formatted`. Three scratch-copy mutants, each run through the worktree test slot and the JSON diagnostics tests: unbounded failed-command stderr, combined stderr and stdout for JSON, and discarded malformed-JSON stderr: 3/3 killed. Scratch removed after checking for reparse points; test-slot directory empty.

| Operational value or behavior | Validated configuration path | Validation | Example/profile | Non-default override and refusal tests | Retained-literal class |
|---|---|---|---|---|---|
| Run-view attempts | `CiConfig.run_view_retry_limit` | required integer >= 1 | `ci_config.json`: 5 | `test_retry_limit_override_changes_effect`; `test_invalid_run_view_retry_limit_is_refused`, `test_missing_key_is_refused` | configurable |
| Retry interval | `CiConfig.poll_interval_seconds` | required finite positive number and no greater than wait | `ci_config.json`: 15 | `test_retry_uses_overridden_poll_interval`; `test_interval_above_its_limit_is_refused`, `test_missing_key_is_refused` | configurable |
| stderr diagnostic bound | `DIAGNOSTIC_LIMIT` | 4096 characters | source | `test_json_error_preserves_bounded_stderr` for failed command and malformed JSON | protocol-bound: bounds diagnostic text, not a deployment choice |
| HTTP transient and completion values | GitHub response protocol | 404/5xx retry; only `completed` proves termination | fake CLI and wire fields | `test_transient_view_error_recovers`, `test_persistent_404_retains_public_and_state`, existing green/red tests | protocol-bound |
| Fixture time limits | `base_config` test fixtures | test-only | `conftest.py` | suite above | test-only |

**Research evidence:** PM-provided gh 2.100.0 and missing-run experiment and the source/fake findings remain in the table above; no live GitHub call was made. `not_run`: real GitHub API and real CI window, prohibited by brief; A3 real warning cause remains an open question. Configs sweep, `test_config_key_effect`, `test_evidence_hash_scopes`, `test_json_depth`, digest pins are not applicable to this tooling per brief. No Git write or push.

- **Current status:** P1 implemented and locally checked; A3 warning cause remains open.
- **What was already done:** retry/diagnostics, confirmed-completion recovery, tests, docs, audit, 225 tests and 3 mutants.
- **What the next agent must do:** independently review failure paths and audit, including already-private recovery and ambiguous dispatch; resolve A3 when evidence becomes available.
- **What must not be repeated:** treating unknown state or a failed cancel as completion; using the main checkout's test-slot path from this sandbox.

### P1 QA round 1: root cause and class sweep

- F1/F4: recovery equates a missing correlation hit or corrupt state with permanent uncertainty; distinguish a bounded successful empty lookup from failed or ambiguous queries, and use the unfinished-run listing conservatively when state is corrupt.
- F2: `run_view` retries only selected stderr text and the general exception path may cancel after a later read; all read errors must exhaust the configured retry budget and leave the run untouched when the budget is exhausted.
- F3: the title is judged only at binding, before a later response can carry the correlation value; defer its warning until completion.
- F5: already-private recovery enters the same cancel path as public recovery; inspect state and never cancel while private.
- F6: a source diagnostic bound is an operator-facing choice; move it into the strict CI profile and cover override and refusal. Successful JSON stderr also needs a bounded warning.
- Sweep: `dispatch`/`find_run`/`own_run_from_state` handle missing or ambiguous runs; `run_view`, `verify_bound`, `wait_completed`, `cancel_run`, and `restore` handle status errors; `ensure_private` covers corrupt/private states; `gh_json`/`_exec` handle stderr; README, fake CLI and config tests must match. Preserve unknown on failed list queries or multiple matches. No GitHub call.

### P1 QA round 1: fix and handoff

- F1: a successful empty correlation search through the configured appearance window records `no_run`, restores private with read-back, and returns a nonzero reason for both `run` and `ensure-private`; lookup errors or multiple matches retain state. F2: every command failure in `run view` uses the configured retry limit; exhausted reads mark the status unknown so the restore path cannot cancel the run. F3: title warning is deferred to completion, where the current title is checked; real GitHub cause remains unknown. F4/F5: corrupt state checks unfinished runs conservatively; already-private recovery never cancels. F6: diagnostic length is a required profile setting, and successful JSON stderr is logged with that bound.
- Final checks: worktree `test_slot.py -- <project-python> -m pytest tools/ci/tests -q -n 2 --basetemp <scratch>/pytest-final`: `237 passed in 122.00s (0:02:02)`; earlier intermediate bytes: `236 passed in 99.24s`. Ruff check: `All checks passed!`; format check: `6 files already formatted`. Three scratch mutants, each run through the slot, killed: first-error abort (`test_connection_error_during_poll_does_not_cancel`), absent-run lookup failure (`test_run_that_never_appears_ends_private`), unbounded diagnostics (`test_json_error_preserves_bounded_stderr`). Mutation checks preceded the final exit-code adjustment and exercised unchanged fixed lines. Scratch removed after reparse-point inspection; no slot lock remains.

**Configuration audit delta** (supersedes the prior diagnostic-bound row):

| Value / behavior | Validated path | Validation | Example | Override and refusal tests | Class |
|---|---|---|---|---|---|
| Diagnostic character limit | `CiConfig.diagnostic_limit` | required integer >= 1 | `ci_config.json`: 4096 | `test_json_error_preserves_bounded_stderr` uses 24 and checks truncation; `test_bad_value_is_refused`, `test_missing_key_is_refused` | configurable |
| Retry attempts and interval | `CiConfig.run_view_retry_limit`, `CiConfig.poll_interval_seconds` | existing required integer/finite interval checks | `ci_config.json` | `test_retry_limit_override_changes_effect`, `test_retry_uses_overridden_poll_interval`, `test_invalid_run_view_retry_limit_is_refused`, `test_missing_key_is_refused` | configurable |
| No-run observation window | `CiConfig.run_appearance_timeout_seconds` | existing required finite positive value | `ci_config.json` | `test_run_that_never_appears_ends_private`, `test_bad_value_is_refused`, `test_missing_key_is_refused` | configurable |
| Status and HTTP response handling | GitHub response protocol | all command errors retried; `completed` confirms termination | fake CLI | `test_connection_error_during_poll_does_not_cancel`, `test_persistent_404_retains_public_and_state` | protocol-bound |

Research evidence unchanged: gh 2.100.0 missing-run shape is the PM-provided experiment; fake CLI tests are doubles. `not_run`: real GitHub and live CI, forbidden; actual A3 warning cause remains open. No Git writes or push. Changed files: `tools/ci/gh_ci.py`, `ci_config.py`, `ci_config.json`, `README.md`, `tests/fake_cli.py`, `tests/test_ci_config.py`, `tests/test_gh_ci.py`, `tests/test_round1.py`, and this task file.

- **Current status:** round 1 fixes and checks complete, awaiting delta review.
- **What was already done:** all six findings addressed, final suite and lint passed, 3 mutants killed, audit updated.
- **What the next agent must do:** review the delta, especially no-run evidence, retry exhaustion and corrupt/private recovery; A3 real cause remains open.
- **What must not be repeated:** treating a failed read as completion or cancelling on retry exhaustion; treating one empty lookup as a completed appearance window.

### P1 QA round 2: root cause and class sweep

F7: the private recovery branch returns before checking the recorded run, so completed runs leave state indefinitely. Use read-only correlation lookup when needed and retried `run_view`: clear only after `completed`, retain on running or unknown, never cancel. The hook must describe this conditional recovery. Sweep: `run` calls restore after its own public window, `status` is read-only, and the SessionStart hook only reports state; `ensure-private` is the only already-private recovery path. Corrupt state retains its separate unfinished-run check; a dispatched state with no resolvable identity remains unknown.

### P1 QA round 2: fix and handoff

F7 fixed: already-private recovery resolves the recorded id (or correlation), reads the run with configured retries and clears state only for `completed`; active or unknown runs retain state and exit nonzero, with the active run id and rerun instruction. No cancellation occurs. The SessionStart message now describes the conditional check; `status` is read-only and `run` handles its own public window. Tests cover completed, active, unknown and correlation-only states and the hook message.

Final checks: worktree `test_slot.py -- <project-python> -m pytest tools/ci/tests -q -n 2 --basetemp <scratch>/pytest`: `240 passed in 113.91s (0:01:53)`; ruff `All checks passed!`; format `3 files already formatted`. Two scratch mutants killed by `test_already_private_checks_owned_run_without_cancelling`: inverted completion condition (2 failed), omitted state clear (1 failed). Scratch removed after reparse-point inspection; test-slot directory empty. No Git writes or real GitHub calls.

Configuration audit delta: no new setting or changed profile. Private recovery reuses validated `CiConfig.run_view_retry_limit` and `poll_interval_seconds` (example `ci_config.json`, override tests `test_retry_limit_override_changes_effect` and `test_retry_uses_overridden_poll_interval`, refusal tests `test_invalid_run_view_retry_limit_is_refused` and `test_missing_key_is_refused`); completion status `completed` remains protocol-bound. Tests above exercise completed, active and retry-exhausted outcomes. `not_run`: live GitHub/CI (forbidden); A3 real warning cause remains open. Changed: `tools/ci/gh_ci.py`, `tools/ci/README.md`, `tools/ci/tests/test_gh_ci.py`, `tools/ci/tests/test_round1.py`, this task file.

- **Current status:** F7 fixed and checked; awaiting delta review.
- **What was already done:** private read-only recovery, hook wording, regression tests, suite, lint and two mutants.
- **What the next agent must do:** review the delta, including correlation-only and unknown states.
- **What must not be repeated:** clear state for an unfinished or unknown run, or cancel an already-private run.

## Worker completion

- [x] Changes: F7 private recovery, hook message, tests and README; see round 2 audit delta above.
- [x] Checks: 240 passed; ruff and format passed; 2/2 round 2 mutants killed.
- [x] Cleanup: scratch removed and test-slot directory empty.
- [x] Remaining: F7 delta review; A3 correlation warning cause remains open pending real evidence.
