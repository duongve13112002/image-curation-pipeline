# T-TOOLP3 review (Claude Opus 5.5, merge-gating; high-risk)

- **Scope:** `git diff 720484d 478048d` (branch `toolp3`, commit `478048d`); task file; `test_slot.py`, `codex_backend.py` (`write_paths`, `slot_grant`, `resolve_worker`, `filesystem_table`, `check_override`), `codex_hooks.py`, `codex_hook_probe.py`, `hooks/codex_guard.py`, `codex_profiles.json`, N205, the changed tests, README.
- **Step 0 (review role, continued without stopping):** unknowns: whether the Codex Windows sandbox can open the PM's processes (not testable here, no live Codex call); plan: (1) read the diff and the grant code, (2) probe `main_checkout` and `_alive` on scratch, (3) check guard, probe, N205, tests and README, (4) write findings and verdict.

## Probes (actual)

Script `.tmp/rv-toolp3/probe_slot.py` (removed after), run once through the canonical limiter: `<venv python> -B tools/agent-workflow/test_slot.py -- <venv python> -B -I .tmp/rv-toolp3/probe_slot.py <worktree> <scratch>`. It loads the worktree's `test_slot.py` and calls `main_checkout`/`_alive` on scratch checkouts under `.tmp/rv-toolp3/s`. Output:

```
A unrelated repo, fabricated worktree name -> D:\...\.tmp\rv-toolp3\s\unrelated-repo
A back-pointer file exists: False
B .git junction to main .git -> D:\...\.tmp\rv-toolp3\s\wt-b
C _alive(4 System, alive): False
C _alive(own pid): True
C OpenProcess(4) handle: 0 GetLastError: 5
D back-pointer: D:/Project_github/image-curation-pipeline/.tmp/worktrees/toolp3/.git | real resolution: D:\Project_github\image-curation-pipeline
```

## Findings

### F1 (P2, PLAUSIBLE): a slot owned across the sandbox boundary is seen as dead and its live lock is deleted
- **Where:** `tools/agent-workflow/test_slot.py:100-102` (`OpenProcess` NULL means dead), `:107-110` (POSIX `os.kill` `PermissionError` means dead), used at `:150-151` (`unlink`).
- **Reproduction:** probe C: PID 4 (System) is alive, `OpenProcess(0x1000)` returns NULL with `GetLastError` 5 (`ERROR_ACCESS_DENIED`) and `_alive(4)` returns `False`. So `_acquire` unlinks a live lock whenever the checker cannot open the owner.
- **Why the change makes it reachable:** before, a sandboxed Codex worker could not write the directory (errno 13), so it never reclaimed anything. Now sandboxed workers (`codex_profiles.json`: `"windows_sandbox": "elevated"`) and unsandboxed runners (PM, Claude workers) share one directory. Assumption (not verified here; no live Codex call allowed): the elevated Windows sandbox runs commands under a separate sandbox account or restricted token, which cannot open the PM user's process, and the reverse holds too. Linux: a `bwrap`/PID-namespace sandbox writes namespace-local PIDs, and `EPERM` reads as dead (source-verified for `EPERM`; the namespace part is an assumption).
- **Observed vs expected:** observed: a live owner it cannot query is reclaimed, so two test commands run while `max` is 1, which breaks decision 403 on the very path this change opens. Expected: a lock is reclaimed only when the owner is provably gone.
- **Minimal fix:** in `_alive`, treat "cannot query" as alive: on Windows, load kernel32 with `use_last_error=True` and return `True` when the handle is NULL and `ctypes.get_last_error() == 5`; return `False` only for `ERROR_INVALID_PARAMETER` (87). On POSIX, catch `ProcessLookupError` as dead and `PermissionError` as alive. Optional for Linux: write the PID-namespace id (`os.stat("/proc/self/ns/pid").st_ino`) into the lock and reclaim only a lock from the same namespace. Test: monkeypatch the Windows/POSIX probe to report access-denied/EPERM and assert the lock survives. The pre-mortem's live check (one Codex worker takes a slot) would not show this; it needs two runners on opposite sides of the boundary.

### F2 (P3): the `.git` pointer is trusted without git's back-pointer, so it can redirect the lock to any repository
- **Where:** `tools/agent-workflow/test_slot.py:69-77`.
- **Reproduction:** probe A: `wt-a/.git` = `gitdir: <scratch>/unrelated-repo/.git/worktrees/never-created`, where only `unrelated-repo/.git/` exists (no `worktrees/never-created`, no `gitdir` file). `main_checkout` returns `unrelated-repo`, so `_acquire` would `mkdir` `unrelated-repo/.tmp/pm-state/test-slots` and take a private lock there. The pointer may name a path outside the project, for example another repository on the disk.
- **Observed vs expected:** observed: any directory holding a `.git` directory is accepted as the main checkout. Expected: only the real owner of this worktree is accepted, as git itself checks.
- **Minimal fix:** require `gitdir.is_dir()` and require that `(gitdir / "gitdir").read_text().strip()` resolves to `(checkout / ".git").resolve()`. Git writes that back-pointer; probe D shows it is present and readable for this worktree. Otherwise raise `SlotRootError`. This also makes the docstring true: today the function already stats and resolves the main `.git` (`common.is_dir()`, `resolve()`), so "works in a sandbox that cannot read the main repository" (`:51-53`) overstates what it does. Reachability is low: a worker would have to rewrite its own `.git` file, and an agent that can do that can skip the limiter anyway. Not blocking.

### F3 (P3): a `.git` link or junction makes a worktree its own "main checkout" (private lock)
- **Where:** `tools/agent-workflow/test_slot.py:59-60` (`marker.is_dir()` follows the link).
- **Reproduction:** probe B: `wt-b/.git` is a junction to the main repository's `.git`. `main_checkout(wt-b)` returns `wt-b`, so the lock would be `wt-b/.tmp/pm-state/test-slots`, the private lock the change is meant to remove. The junction was removed afterwards with `os.rmdir`, which does not touch the target.
- **Minimal fix:** refuse a `.git` that is a link or reparse point (same `lstat` test as `fs_links.is_link`) before `is_dir()`. Add the case to `test_an_unresolvable_main_checkout_is_refused_not_replaced_by_a_private_lock`.

### F4 (P3): the accepted `max`/fake-lock risk has a smaller grant than the one chosen
- **Where:** `tools/agent-workflow/codex_backend.py:532-544` (grant = the whole `test-slots`, which holds `max`), `test_slot.py:87-93` (`max` read there; missing or invalid falls back to 2).
- **Reproduction (source-verified):** a Codex worker can write `max` = 8, or delete it so the fallback of 2 applies, which breaks decision 403's limit of 1. Fake lock files with a live PID can block the slot (accepted DoS). The grant cannot reach siblings: `write_paths` resolves it to one absolute directory, `check_override` admits only stored grants, and the test `test_every_codex_worker_may_write_exactly_the_slot_directory_of_pm_state` checks `cli-workers.json`, the ledger, hook policy and the inbox. Case variants and short names name the same object. A junction made inside the directory does not widen an OS-enforced grant; that last point is an assumption about the sandbox's enforcement, not tested live. The unsandboxed limiter only opens `slot-N.lock` with `O_CREAT|O_EXCL` and unlinks links, never writes through them.
- **Minimal mitigation:** keep `max` at `.tmp/pm-state/test-slots/max` (decision 403's path) and move the locks into a child `test-slots/locks/`. Grant only `.tmp/pm-state/test-slots/locks` (`SLOT_PARTS`/`SLOTS_PARTS` + `"locks"`, created by `slot_grant`). The worker can then still read `max` but no longer write it. Consider making the missing-`max` fallback 1, the stricter value under decision 403. Fake locks stay an accepted, documented risk.

### F5 (P3, docs): the README contradicts the code and decision 403
- `tools/agent-workflow/README.md` `test_slot.py` row: "Machine-wide limiter ... (max 4, 2 during GPU jobs ...)". Decision 403 sets one pytest per project, and the live `max` is 1. The text is also "project-wide", not machine-wide. The `test_slot.py:4-6` docstring carries the same numbers and is kept on purpose for `settings_drift.py`. At least the README row should name the decision-403 value.
- The README observe paragraph says "`input_tokens` a non-negative integer when present". The code (`hooks/codex_guard.py:450-454`) requires it for a `completed` request whose `token_usage` is an object: `{}` is refused. Expected: "required for a completed request with a usage object, type-checked when present otherwise".
- N205 (lines 11-12) records `error` (string or null), `token_usage` (`TokenUsage` object or null) and `attempt_number` (uint32, minimum 0). The `error`/`token_usage`/uint32 checks match it for 0.169.x and 0.171.0. N205 does not record the field types inside `TokenUsage`, though, so the README's and comment's "schema types (... `input_tokens` ...)" (`codex_guard.py:445`) cites N205 for something it does not contain. Fix: add the `TokenUsage.input_tokens` type to N205 from the same schema files, or label that check as the pre-existing receipt rule.

## Checks of the brief's items with no finding
- (1) The canonical script, a worktree copy (probe D: the real worktree resolves to the main checkout), the Codex sandbox (the grant is the main root's absolute `test-slots`, built from `resolve_worker`'s `root`, the same directory `main_checkout` yields here) and a Claude worker (runs either copy, and both land in one directory) all share the directory. The fallback forms fail closed: a relative `gitdir:` is joined to the checkout as git does; a missing main `.git` is refused; on Windows an MSYS `/d/...` pointer becomes `D:\d\...`, is missing and is refused; a Windows drive path is relative on Linux and is refused; BOM, NUL and empty text are refused. Exceptions: F2 and F3.
- (2) Exactness: see F4. `refuse_link_components` runs before `mkdir` in `slot_grant`, and `write_paths` checks links again. Test `writable_by` models the sandbox rule lexically: component-wise `is_relative_to`, so `test-slots-x` and `test-slotsx` are not covered.
- (3) `process_rule` returns only ids from the fixed table or `unclassified`, and the denial text is `...: rule <id>`. The template test and the Hypothesis property cover it, so nothing leaks.
- (4) uint32 bound `0 <= attempt <= 2**32-1` with `type(...) is int` (bool and float refused) matches N205. `error`/`token_usage` null-or-type matches both versions.
- (5) `test_probe_fails_a_guard_that_admits_every_kind_but_writes_the_wrong_receipt[compaction_as_context]` changes the event's kind to `sampling` inside the real `observe`. `receipts_expected` then fails on the `type` key (`context` versus `model_request`), so the probe check does fail in that case.
- (6) The five changed existing tests now pass the worker's stored grants (`worker_dict(world)["codex"]["write"]` / `worker["codex"]["write"]`) to `check_argv`. Their forbidden inserts and missing-pin refusals are unchanged. `cx["write"] == []` became the slot directory, which is the new expected value. They still test what they tested.
- (7) README grant and probe paragraphs match the code, except F5.

## not_run
- Pytest sets and mutants: `not_run`. The findings are missing checks proven by the probe above, not regressions, and the implementer's run of the same bytes (1386 passed) was not repeated (AGENTS.md section 13).
- A live Codex sandbox taking or reclaiming a slot: `not_run` (no live Codex call allowed). The F1 cross-account premise is an assumption.

## Noticed, not done
- Worktrees branched before `478048d` still carry the old copy, which keeps a private lock and limit 2, until they are rebased. Briefs should keep naming the main checkout's absolute `test_slot.py`.
- `test_slot.py` with a relative interpreter path that uses `/` on Windows (`.venv/Scripts/python.exe`) fails with WinError 2 (`_prepare` passes it unresolved). Seen while running the probe; pre-existing.

## Findings index
| ID | Sev | file:line | Summary |
|---|---|---|---|
| F1 | P2 | `tools/agent-workflow/test_slot.py:100` | access-denied or EPERM owner is treated as dead, so a live cross-sandbox lock is unlinked |
| F2 | P3 | `tools/agent-workflow/test_slot.py:69` | `gitdir:` trusted without git's back-pointer, so it can redirect to any repository |
| F3 | P3 | `tools/agent-workflow/test_slot.py:59` | a `.git` junction or link gives a private lock |
| F4 | P3 | `tools/agent-workflow/codex_backend.py:532` | the grant covers `max`; grant a `locks/` child only |
| F5 | P3 | `tools/agent-workflow/README.md` (test_slot row, observe paragraph); `hooks/codex_guard.py:445` | stale limit numbers; `input_tokens` rule misstated; N205 lacks `TokenUsage` field types |

## Handoff labels
- **Current status:** review written; one P2 (F1) blocks.
- **What was already done:** diff read, probes A-D run, items (1)-(7) checked.
- **What the next agent must do:** the implementer fixes F1-F5 in one attempt, with F1 and F3 tests. Re-review covers only that delta.
- **What must not be repeated:** probes A-D and the item (3)-(6) checks.

Verdict: FAIL
