# T-P3B review (Gemini Flash, job p3b-gem1, delta f40bfdf..8f1d1d8)

The PM copied this from the job result; its absolute workspace links are rewritten as repository-relative links, nothing else changed.

### Review of T-P3B (`notes/delta.diff`, `notes/T-P3B.md`)

#### 1. Verification of Items

1. **`stderr_fail_text` ([src/curation/review/agent_settings.py](../../src/curation/review/agent_settings.py#L280-L285), [src/curation/review/answer.py](../../src/curation/review/answer.py#L114-L129)):**
   - Required key in provider mapping, validated by `_stderr_fail_text` (rejects missing, empty, or whitespace-only strings via `DecisionConfigError`).
   - `check_stderr` matches case-insensitively using `.casefold()` on UTF-8 decoded stderr (`errors="replace"`). If not matched and `stderr_truncated` is true, fails closed with `stderr_unchecked`.
   - Called before `pick` in all three runners: S8 runner ([src/curation/review/run.py](../../src/curation/review/run.py#L814)), silver judge ([src/curation/ground_truth/silver_judge.py](../../src/curation/ground_truth/silver_judge.py#L300)), and keyword judge ([src/curation/ground_truth/keyword_judge.py](../../src/curation/ground_truth/keyword_judge.py#L321)).
   - Stated in all example providers ([configs/curation.example.yaml](../../configs/curation.example.yaml#L643-L671)).

2. **`envelope.denied_absent` ([src/curation/review/agent_settings.py](../../src/curation/review/agent_settings.py#L262-L277), [src/curation/review/answer.py](../../src/curation/review/answer.py#L104-L105)):**
   - Required when `envelope` is a mapping; strictly enforced to be `None` when `denied_key` is null, and one of `("ignore", "fail")` when `denied_key` is set.
   - In `check_envelope`, a missing `denied_key` raises `envelope_denied` only when `denied_absent == "fail"`.
   - Example provider `agy_example` uses `ignore`, matching `gemini-review.ps1:60`.

3. **Codex CLI Attempt Failures & Residual ([configs/curation.example.yaml](../../configs/curation.example.yaml#L656), [tests/review/test_rvw_run.py](../../tests/review/test_rvw_run.py#L263), [docs/execution.md](../../docs/execution.md#L93)):**
   - No runtime code changes. Verified by tests that non-zero exit (`nonzero_exit`), empty stdout (`no_json`), and malformed stdout (`no_json`) fail the attempt and write no verdict. Residual documented in docs and example config.

4. **Reserved Folders in `verdict_files` ([src/curation/review/export.py](../../src/curation/review/export.py#L154-L161), [src/curation/review_paths.py](../../src/curation/review_paths.py#L30)):**
   - Subfolders matching `RESERVED_FOLDERS` (`concept-tree`, `dispatch*`) under the run prefix are excluded from `ignored`. Unrelated stray folders and casing variations (e.g. `Concept-Tree`) remain reported.

5. **Blank Agent Refusal ([src/curation/review/import_.py](../../src/curation/review/import_.py#L404-L440)):**
   - Agent rows with whitespace or blank `agent` (`not family_key(agent)`) are refused via `_refuse` before any verdicts are written, recorded in `import-refusals.parquet`, and raise `DecisionInputError`. User rows and `agent=None` checks remain unaffected.

6. **Test Slot Limiter ([tools/agent-workflow/test_slot.py](../../tools/agent-workflow/test_slot.py#L151-L277)):**
   - *Can two runners exceed `max`?* No. Lock creation uses atomic `os.O_CREAT | os.O_EXCL`, bounded by `_limit() - legacy`. The post-creation check `_live_locks(slots, skip=slot) + legacy >= _limit()` immediately unlinks the newly created lock and yields if the combined pool of both layouts is at or above capacity.
   - *Does any path free a lock whose owner is not provably gone?* No. Locks are unlinked only when `not _alive(owner)`. Unreadable locks and impossible/out-of-range PIDs (Windows `<= 0` or `> WINDOWS_PID_MAX`; POSIX `<= 0` or `OverflowError`) return `True` (treated as live), so they are never deleted.

7. **Scoped Time Mocking ([tools/agent-workflow/tests/conftest.py](../../tools/agent-workflow/tests/conftest.py#L1194-L1211)):**
   - `patch_module_sleep` replaces only `module.time` with `_ScopedTime`, leaving `builtins` / `sys.modules["time"].sleep` unmodified. Subprocess timed waits (e.g., `Popen.wait` on POSIX) do not call the test mock.
   - All 12 workflow test patches were migrated. The only remaining global `time.sleep` patch in the repo is in [tests/profile/test_wait_limits.py:450](../../tests/profile/test_wait_limits.py#L450), which runs only profile schema checks without subprocess calls.

#### 2. Configuration & Pins
- Schema updated: [contracts/schemas/profile.v0.schema.json](../../contracts/schemas/profile.v0.schema.json#L1810-L1837) reflects `stderr_fail_text` and `denied_absent`.
- Pins: `AgentSettings.config_hash` (`review.agents.v1`) moves as expected due to added keys in `_plain()`. S8, `agent_reviews`, and `audit_reviews` stage hashes are unchanged.
- Contracts and docs ([contracts/README.md](../../contracts/README.md#L44-L47), [docs/execution.md](../../docs/execution.md#L93), [docs/run-guide.md](../../docs/run-guide.md#L106-L120)) match implementation.

#### 3. Findings
None (no P0–P3 defects found).

#### 4. What Could Not Be Checked
- Live execution on a Linux environment (`test_slot.py` POSIX `os.kill` / `wait` paths; running on Windows).
- Live execution of external CLI binaries (`claude`, `codex`, `agy`).
- Execution of commands/test suites in this turn (per run rules: read-only inspection, no commands run).

Verdict: PASS
