# T-CDXHOOK review (Claude Opus 5.5, merge-gating; high-risk)

Scope: `git diff ca47e6e c086844` (branch `cdxhook`, commit `c086844`). R-008; decisions 60, 403. Read only except this file and `.tmp/`.

## Step 0 (review role, no stop)

- Unknowns: does the per-version key set fail closed both ways; is version order numeric; does compaction stay out of context; do the Follow-up 1 messages leak event text while still naming the check; does the probe really exercise the new path.
- Plan: read the diff, guard, host, probe, README, N205 and the new tests; write reviewer probes plus 1 mutant in `.tmp/T-CDXHOOK-review/test_review_probes.py`; run them once through `test_slot.py`.
- Finish line: this file ends with a verdict.

## Research evidence

| Claim | Source | Class |
|---|---|---|
| Launcher refuses a binary whose `--version` is not exactly `codex-cli <tested_codex_version>` | `codex_hooks.py:402-421` `check_version` | source-verified |
| Guard picks the PostModelRequest key set from the policy `tested_codex_version`; missing/inexact refuses | `codex_guard.py:212-216`, `codex_hooks.py:56-69` | source-verified + probe |
| 0.169 vs 0.171 schema delta | N205 (implementer fetch); not re-fetched by me (no network in scope) | documented (lead, via N205) |
| Shared tool-guard checks raise no plain `ValueError` with dynamic text; `guard_config` raises `ConfigError` (subclass, class shown only) | grep of `hooks/tool_guard.py`, `hooks/process_guard.py`, `hooks/guard_config.py` | source-verified |

## Commands and results

- `.venv/Scripts/python.exe -B <root>/tools/agent-workflow/test_slot.py -- .venv/Scripts/python.exe -m pytest -p no:cacheprovider --basetemp .tmp/b .tmp/T-CDXHOOK-review/test_review_probes.py -q -rA` (cwd worktree, `PYTHONPATH=src`, `TEMP`/`TMP` under `.tmp/T-CDXHOOK-review/t`): 34 passed, 2 failed. The two failures are a wrong assertion in my own probe (`error` wrong type with a completed sampling event records context 777, not None); they still confirm the event is admitted (finding 3). `.tmp/b` and `t` removed; the probe file is kept as the cited report.
- Mutant M1 (reviewer, monkeypatch on the imported module, no file edited): `observe` treats every kind as `sampling` (compaction becomes a `context` receipt). The implementer's unit test `test_0171_event_of_each_kind_is_accepted_with_the_right_receipt` kills it in the suite, but the host probe test `test_probe_checks_a_post_model_request_receipt_per_kind_on_0171[False]` **passes** under it: the probe survives this mutant (finding 1).
- Not run: whole suite, Gemini's checks, configs sweep and digest-pin suites (out of scope); any live Codex 0.171 call (no live call allowed); a re-fetch of the N205 schemas.

## Checks requested by the brief

1. **Fail closed.** Confirmed by probes: 0.171 shape under 0.169.0 and 0.170.0 policies refused; 0.169 shape under 0.171.0 refused; policy version `None`/`""`/`0.171`/`True`/`171` refused; unknown key, `kind` `Sampling`/list/None, `attempt_number` 1.0, empty `response_id`, int `request_id`, bad `status`, wrong `hook_event_name` refused. Gap (pre-existing): wrong-type `error` and `token_usage` are admitted (finding 3).
2. **Version order.** `re.fullmatch` on ASCII `[0-9]` plus int tuples: 0.17.5 < 0.170.99 < 0.171.0 <= 0.1710.0, 1.0.0; pre-release, trailing newline, leading space, `v` prefix, two-part, Arabic-Indic digits, non-strings refused. `00.171.00` parses as 0.171.0 (harmless: `check_version` compares the exact string with the binary and `codex_backend` pins the same regex).
3. **Context.** Only `sampling` writes `context`; compaction writes `model_request` (fixed keys); `read_receipts` refuses a `model_request` of kind `sampling` and ignores compaction for context. Retries: last `context` wins, nothing is summed (probe: failed attempt 1, completed attempt 2 = 300, then a 9000-token foreground compaction and a cancelled background one: context 300).
4. **No echo.** A marker in an unknown key, `kind`, `status`, `request_id` (with NUL), `thread_id`, `response_id`, `token_usage.input_tokens`, `attempt_number`, `hook_event_name`, `cwd` never reaches stdout, stderr, receipts or the policy directory (rc 1 each). The implementer's tests cover the Bash/patch/view_image paths, `ConfigError`, JSON constants and probe `main`; I found no plain `ValueError` with dynamic text in the shared checkers. Tool-guard denials and warnings name the section (`check: <section>`): the PM can see which check fired there. Process-guard denials cannot (finding 2).
5. **Probe.** Removes the policy and the launch `.jsonl` in `finally`; the stale-shape variant fails; a 0.171 profile exercises the new keys (rc 0 needs `identity` to admit them) and the unknown-key control. It does not inspect receipt types (finding 1).
6. **README.** The "Codex host hooks" paragraph and checklist step 5 match the code: exact keys per `tested_codex_version`, 0.171.0-and-newer share the 0.171 set, sampling-only context, probe sends one event per kind plus an unknown-key control and removes receipts, "fails if any is refused". The README correctly says the probe proves the guard only and asks for a live `context` line.
7. **`tested_codex_version` 0.167.0.** A fresh launch with this change on the 0.171.0 host is refused before any turn by `check_version` (`codex_hooks.py:417`: `codex-cli 0.171.0` != `codex-cli 0.167.0`), so the change alone does not make Codex workers usable; it fails closed. With a real 0.167.0 binary the guard uses the old key set, which the old code ran against (measured 2026-11-08). Workers on 0.171 need the PM to set 0.171.0 in the profile, run the probe (now reporting `post_model_request`) and one live turn showing a `context` line and no `hook_failure` (README step 5). The cut is binary (< 0.171.0 old, >= new): a 0.170.x pin is assumed to have the old shape without schema evidence (N205 compares 0.169.0 and 0.171.0 only); any mismatch refuses, so it fails closed.

## Findings (most severe first; no P0-P2)

1. **P3 probe accepts wrong receipt classification.** `tools/agent-workflow/codex_hook_probe.py:105-107`. Reproduction: M1 above (`observe` writes compaction as `context`) then `test_probe_checks_a_post_model_request_receipt_per_kind_on_0171[False]` passes. Observed: the version-bump gate checks only rc 0 and `{}`, so a guard that admits every kind but miscounts compaction as context passes it. Expected: the probe proves the per-kind receipt the README describes. Minimal fix: before the `finally` unlink, read the launch `.jsonl` and require exactly one `context` line (the sampling event, `input_tokens` 1), one `model_request` line per compaction kind and one `hook_failure` line for the control; add the mutant as a probe test.
2. **P3 process-guard denial names no rule.** `tools/agent-workflow/hooks/codex_guard.py:288`. Reproduction: `taskkill /IM python.exe /F`, `pkill -f python`, `wmic process where name='x' delete` through `guard.main --event PreToolUse` all deny with the same text `shell command refused by the process guard` (probe `test_process_guard_denial_names_no_rule`). Observed: the PM and the worker cannot tell which rule fired; tool-guard denials do name their section. Expected (brief item 4): which check fired stays visible. Minimal fix: have `process_guard._classify` return (or map to) a fixed rule identifier (for example `name-pattern-stop`, `taskkill`, `wmic`, `nesting-depth`) and show only that identifier.
3. **P3 (pre-existing) wrong-type `error` and `token_usage` admitted.** `tools/agent-workflow/hooks/codex_guard.py:408-416` (no check of `error`; `isinstance(usage, dict)` else branch). Reproduction: 0.171.0 policy, `token_usage` `"x"`, `[1]` or `5`, or `error` `{"a": 1}` or `7`, or `status` `failed` with `input_tokens` `"x"`: `invoke(..., "PostModelRequest") == {}` (probe `test_wrong_type_admitted`). Observed: admitted; the context becomes unknown (or, for a bad `error`, the token count is kept). Expected: schema types (`error` string or null, `token_usage` object or null with integer counts) refused like the new fields. Not introduced by this change (the old `observe` had the same branch) and it cannot widen tool admission; nothing is echoed. Minimal fix: in `model_request_fields`-style validation for both shapes, refuse `error` not `str | None` and `token_usage` not `dict | None`, and validate `input_tokens` whenever `token_usage` is a dict.
4. **P3 `attempt_number` has no upper bound.** `tools/agent-workflow/hooks/codex_guard.py:190`. Reproduction: `attempt_number = 10**60` on a compaction event is admitted and written verbatim to the receipt (probe `test_attempt_number_above_uint32_is_stored`). Observed vs expected: N205 says uint32; the guard accepts any non-negative int. Minimal fix: `0 <= attempt_number <= 2**32 - 1`.
5. **Nit, comments overstate.** `codex_guard.py:410` says "a receipt never carries a raw event value", but receipts carry `attempt_number`, `session_id`, `turn_id` (validated); `codex_hooks.py:484` still lists completed destination paths whose names derive from call ids (needed for recovery). Fix: reword both comments to say "only validated typed values / custody paths needed for recovery".

## Noticed, not done

- `read_receipts` ignores receipt lines of an unknown `type` (pre-existing, `codex_hooks.py:447-470`, no `else`).
- If the receipt `unlink` in the probe's `finally` raises, `policy.unlink()` is skipped (`codex_hook_probe.py:275-276`).

## Handoff labels

- **Current status:** review done; no P0-P2; four P3 and one nit.
- **What was already done:** diff, guard, host, probe, README, N205 and new tests read; 36 reviewer probes and 1 mutant run once.
- **What the next agent must do:** PM merges; optionally fix P3 1-4 in a follow-up; bump `tested_codex_version` to 0.171.0 only after the probe and a live `context` receipt (README step 5).
- **What must not be repeated:** the cross-version, version-order, marker and retry probes above (`.tmp/T-CDXHOOK-review/test_review_probes.py`).

Verdict: PASS
