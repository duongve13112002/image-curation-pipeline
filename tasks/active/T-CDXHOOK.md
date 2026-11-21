# T-CDXHOOK: Codex host guard refuses every PostModelRequest event of codex-cli 0.171.0

Kind: code (tooling only, lite lane, decision 329). R-IDs: R-008; decisions 60, 403. Branch `cdxhook` from `ca47e6e`. No Git write by the agent.

## Brief header

- **Goal:** the guard accepts the 0.171.0 PostModelRequest input shape per tested version, still refuses unknown or malformed keys, and counts only `kind == "sampling"` as context.
- **Done check:** the test sets below pass; probe checks a PostModelRequest receipt per kind.
- **Scope:** `hooks/codex_guard.py`, `codex_hooks.py`, `codex_hook_probe.py` (`codex_backend.py` read, unchanged), their tests, README "Codex host hooks", note N205 and its index, this file.
- **Out of scope:** `src/`, `configs/`, worker profiles, `codex_profiles.json`, `.tmp/pm-state/`, live Codex.
- **Step budget:** about 35 tool calls (about 40 used). **Trivial:** no.

## Step 0

1. **Unknowns and failure modes:** whether the generated schemas really changed (verify at both tags); how the guard learns the tested version (policy file is written by `codex_hooks.prepare`, so the version goes there); legacy policies without the field (refuse, never default); the probe cannot see a real dispatch without a model call (README checklist covers it).
2. **Questions:** none blocking. Proposed answers taken: `response_id` and `thread_id` validated as plain text only; `thread_id` not bound to `session_id` (not in the schema).
3. **Plan:** (a) fetch and diff both tags (b) note N205 (c) guard/hooks/probe edit (d) tests, mutants (e) README. Finish line: test sets green, ruff and mypy clean on changed runtime files.

## Research required before code

Read: `codex_guard.py` identity/observe, `codex_hooks.py` prepare/read_receipts/check_version, `codex_backend.py` (version regex only), `codex_hook_probe.py`, README "Codex host hooks", the tests above. `.tmp/pm-state/codex-probe-0.171.0.json` exists (the PM state tree; read only): its `tested_codex_version` is `0.171.0` and it has no PostModelRequest field, which agrees with the lesson.

### Research evidence

| Question | Source | Read raw or summary | Finding | Class |
|---|---|---|---|---|
| Did the PostModelRequest input change in 0.171.0? | `raw.githubusercontent.com/openai/codex/rust-v0.169.0` and `rust-v0.171.0` `/codex-rs/hooks/schema/generated/model-request.command.input.schema.json` | raw JSON, parsed | Added required `attempt_number` (uint32, min 0), `kind` (3 values), `request_id`, `thread_id`; in the PostModelRequest branch `response_id` (string or null). No `additionalProperties`. | source-verified |
| Did any other generated schema change? | the same directory, 24 files per tag listed on github.com/openai/codex/tree/<tag>/codex-rs/hooks/schema/generated, all fetched | raw, compared by bytes | The other 23 are byte-identical (so their key sets are unchanged). Listing pages say "View all files": only listed names compared. | source-verified |

Detail and URLs: [N205](../../docs/note/N205-codex-hook-model-request-schema.md).

## Exact-key and enum checks in the four files (S31 audit)

| Site | Check | Change |
|---|---|---|
| `hooks/codex_guard.py` `shape` (170-177) | exact required/optional key set, used by `identity` (the event) and by tool inputs at 243, 288, 296, 301 | tool inputs unchanged; event key set now version-dependent |
| `hooks/codex_guard.py` `identity` (`common`/`extra` dict, the PostModelRequest entry) | exact key set per event | PostModelRequest set from `host.post_model_keys(policy["tested_codex_version"])` |
| `hooks/codex_guard.py` `identity` `hook_event_name != kind` | event-name equality | unchanged |
| `hooks/codex_guard.py` `check_tool` image `detail` in (`high`, `original`) (about 297) | enum of the `view_image` tool input | unchanged (its schema is not in the hook schema set) |
| `hooks/codex_guard.py` `patch_targets` headers (128) | enum of patch headers | unchanged |
| `hooks/codex_guard.py` `parse_args` `--event` choices | enum of the four hooked events | unchanged (no new event hooked) |
| `hooks/codex_guard.py` `observe` | `status == "completed"`; every request counted as context | `kind` decides context versus `model_request` receipt; `status` is not enum-checked (before and after) |
| `codex_hooks.py` `options` (102), `hook_table` checks (263, 278, 290), `DISABLED_FEATURES`, `TOOLS`, `EVENTS` | exact key sets and names of the host's own declarations | unchanged (not Codex input) |
| `codex_hooks.py` `read_receipts` | `item["type"]` chain | added `model_request` branch |
| `codex_backend.py` 52, 157, 924, 1281, 1296 | env allowlist, `USAGE_FIELDS` of the exec JSON stream, permission profile name | unchanged: not the hook input; version regex 670-673 reused for meaning only |
| `codex_hook_probe.py` 146-195 | exact reply shapes of the PreToolUse controls | unchanged; PostModelRequest probe added |

## Steps

- Fetched and diffed both tags; wrote N205 and the index row.
- `codex_hooks.py`: `POST_MODEL_KEYS*`, `POST_MODEL_KINDS`, `POST_MODEL_SINCE`, `version_tuple`, `post_model_keys`; `prepare` stores `tested_codex_version` in the policy; `read_receipts` refuses a `model_request` receipt of kind `sampling`.
- `codex_guard.py`: `identity` selects the key set by version and validates `kind`, `request_id`, `thread_id`, `attempt_number`, `response_id` (`model_request_fields`); `observe` writes `context` only for `sampling`, else `model_request` (kind, status, input_tokens, request_id, attempt_number).
- `codex_hook_probe.py`: `post_model_request` sends one synthetic event per kind of the tested version plus an unknown-key control; the probe fails on any refusal and removes its own receipt file.
- README: line on the version-dependent shape and checklist item 5 (version bump).

## Configuration impact

None expected, confirmed: no `src/` or `configs/` change, no new user-facing value. `tested_codex_version` already exists in the validated Codex profile (`runtime.tested_codex_version`, exact `x.y.z`, refusal test `test_tested_version_profile_refusal`); the guard now reads it from the policy and refuses a missing or inexact one (`test_post_model_request_refuses_a_policy_without_an_exact_version`).

### Configuration audit

| Value or behaviour | Path | Validation | Profile | Override and refusal tests | Class |
|---|---|---|---|---|---|
| PostModelRequest key set by release | `runtime.tested_codex_version` to policy `tested_codex_version` | `version_tuple` (exact `x.y.z`) | `codex_profiles.json` (0.167.0, unchanged) | `test_0169_shape_follows_the_tested_version` (0.169.0 and 0.171.0 overrides); refusal test above | configurable |
| `POST_MODEL_SINCE` (0, 171, 0) | none | n/a | n/a | the 0.169/0.171 test and the property test | protocol-bound (N205) |
| `POST_MODEL_KINDS` | none | `model_request_fields` | n/a | one test per kind; wrong-kind refusals; property test | protocol-bound (N205) |
| `attempt_number` non-negative int | none | `model_request_fields` | n/a | boundary acceptance (0, 1, 2**32-1), refusals (-1, True, "1", 1.5, None) | protocol-bound (N205) |

## Tests and mutants

- `tools/agent-workflow/tests/test_codex_hooks.py` (new section): one test per kind with a realistic 0.171.0 event and receipt check; failed compaction with null `response_id`; each of 5 missing keys refused; 16 malformed values refused; attempt boundaries; unknown key refused; 0.169-shape accepted under 0.169.0 and refused under 0.171.0 (and the reverse); missing or inexact policy version refused; compaction receipt not context; invalid `model_request` receipt refused; Hypothesis properties (`model_request_fields` against an independent oracle, `post_model_keys` against the release order; derandomized `ci` profile from `tests/conftest.py`).
- `tests/test_codex_hook_probe.py`: doubles updated; new test runs the real guard on a 0.171.0 profile (three kinds plus control, receipts removed) and a stale-shape variant that must fail.
- Commands (from the worktree, through `test_slot.py`, `-n 2`, `--basetemp .tmp/b`): `pytest -q` on `test_codex_hooks.py`, `test_codex_hook_probe.py`, `test_cli_worker_codex.py`, `test_fs_links.py` (every file importing a changed module, found with `git grep`): 650 passed, 3 skipped. `ruff check` and `ruff format --check`: clean on the 5 changed files. `mypy --platform win32` and `linux` on the 3 runtime files: only `hooks/process_guard.py:1171` (not changed here, not touched). The two test files carry the repo's existing mypy noise in the same classes (`type-arg`, `object` kwargs, 95 findings), not cleaned.
- Mutants on a scratch copy (`.tmp/T-CDXHOOK/mutants.py`, 5, all killed; baseline green 41 passed): compaction counted as context; attempt 0 refused (first run survived, a boundary test was added); `>=` to `>` on the 0.171.0 boundary; `isinstance` instead of `type is int` (bool accepted); sampling accepted as a `model_request` receipt.
- `not_run`: any live Codex or model call; whole suite; `test_config_key_effect`, configs sweep, digest-pin suites (not applicable: tooling only); a real 0.171.0 stdin capture (the shape rests on the generated schema).

## Pre-mortem

- A real 0.171.0 event may carry a key outside the schema: refused, as before for unknown keys; the worker turn fails loudly with `hook_failure` (the task's stated policy). The README step 5 asks for a live receipt check on a bump.
- `thread_id` may differ from `session_id` (shared session): only text-validated, the `session_id` binding is unchanged.
- A policy written by an older launcher lacks `tested_codex_version`: PostModelRequest is refused with "exact release version"; policies are rewritten at every launch (`prepare`), so only a stale policy under a running worker is affected.
- Raising `tested_codex_version` to 0.171.0 in the profile is now required for the new shape; with 0.167.0 or 0.169.x an 0.171 event is refused (tested). The PM profile change is out of scope here.
- The trust digest covers `codex_hooks.py` and `hooks/codex_guard.py`: running workers must be relaunched after the merge.

## Noticed, not done

- `status` is not checked against the schema enum (`completed`, `failed`, `cancelled`) in the guard, before or after.
- `PreModelRequest` exists in the schema `oneOf`; it is not hooked here.
- `process_guard.py:1171` mypy `no-any-return` is pre-existing.
- `codex_profiles.json` still has `tested_codex_version` 0.167.0 while the host runs 0.171.0 (PM-owned).

## Handoff

- **Current status:** implemented and checked; scratch to be removed; not committed (PM commits).
- **What was already done:** the schema diff and N205, code, tests, README, mutants.
- **What the next agent must do:** PM review and commit; set `tested_codex_version` to 0.171.0 in the local profile and run the probe (it now reports `post_model_request`), then one live exec turn and look for a `context` receipt (README step 5).
- **What must not be repeated:** the schema fetch (N205 has the result); a 0.171 version bump without the PostModelRequest probe.

## Follow-up 1: no key name, value or exception text in denials, receipts, output

Step 0 (lite lane): unknown is whether shared checkers (`process_guard`, `tool_guard`, `guard_config`) quote command words or configured values; plan: audit, replace each leak with fixed text or counts, test each with a marker `sk-marker-123`. Finish line: marker absent from denial, receipt files and captured stdout/stderr.

### Leak-site audit (line numbers before the edit)

| Site | What it emits | Class | Fix |
|---|---|---|---|
| `codex_guard.py:176` `shape` | fixed text only | fixed text | now adds counts: "N unexpected, M missing keys" (names never) |
| `:43` `strict_json` | `non-finite JSON constant: {value}` (token of the input) | leak (bounded) | fixed text |
| `:249` `admit` | `str(exc)` of any ValueError from `check_tool`, including subclasses raised by shared code (`ConfigError` quotes `got {value!r}`) | leak | plain `ValueError` (this file's literals) shows its text; a subclass shows `admission refused: <class>` |
| `:282` process-guard reason | `pg._classify` text quotes command words, e.g. "kill target `{a}`..." | leak | fixed "shell command refused by the process guard" |
| `:295` `"; ".join(found)` | tool-guard messages quote targets/commands | leak | "refused by N finding(s) of check: <section>" (section names are config constants) |
| `:297-305` warnings `additionalContext` | the same quoted messages, to the model | leak | "N shell guard warning(s) in: <sections>" |
| `:525` `failure_reply` PreToolUse | `str(exc)` for `AdmissionRefusalError` | fixed after the `admit` fix (every source is now literal or class name) | none |
| `:487` / `:545-557` failure reasons, hook_failure receipt | `type(exc).__name__` | fixed text | none |
| `observe()` receipts | context: ints; image: validated `call_id` and path (custody data); compaction: `kind`, `status`, `request_id`, `attempt_number` | leak: raw `status` and `request_id` stored | `status` and `kind` enum-checked before storing; `request_id` dropped (no consumer); receipt keys are now fixed |
| `codex_hooks.py` custody receipts | `...receipt: call_2` (call ids) | leak (event value) | count only |
| `codex_hooks.py` `CustodyError` `{exc}`, `move_image` paths | OS error text with call-id paths | leak (event-derived path) | class name; fixed text; completed-transfer paths kept (custody evidence) |
| `codex_hooks.py` `read_receipts` "host hook failed (event): reason" | event name from argparse choices, reason from the failure receipt (class name) | fixed text | none |
| `codex_hooks.py` other `ValueError(f"...{path/field}")` (118-232, 421) | configured paths and the `--version` output (operator data, not worker events) | host config text, not event | none; named here, out of the request's scope |
| `codex_hook_probe.py` messages | probe-owned folder/canary paths and fixed text; `:303` printed any exception text | leak (config/subprocess text) | `ProbeError` for the probe's own verdicts (text printed); other errors print `<class> (text withheld)`; cleanup message shows the OS error class |

Residual: plain `ValueError`s from the standard library inside `target()` (for example a path parse error) pass their fixed interpreter text; `text()` has already refused control characters. Not covered: the Claude-side `tool_guard` messages themselves (shared module, out of scope).

### Tests and mutants

- New tests (end of `test_codex_hooks.py`): unknown key named by the marker refused in 0.169.0 and 0.171.0 shape, in `apply_patch`, `Bash` and `view_image` inputs; 7 bad values (kind, status, attempt, request_id, thread_id, response_id, token_usage); `observe` unknown status writes no receipt; compaction receipt has a fixed key set; `kill <marker>` (process guard) and `echo hi > <marker>.txt` (tool guard) denials; guard warnings; `ConfigError` subclass shows its class only; JSON constant; probe `main` prints class only for foreign errors. Each asserts the marker is absent from the denial, the captured stdout and stderr, and every file in the policy/receipt directory. Updated: custody count and `request_id` assertions.
- Commands (through `test_slot.py`, `-n 2`, `--basetemp .tmp/b`): `test_codex_hooks.py`, `test_codex_hook_probe.py`, `test_cli_worker_codex.py`, `test_fs_links.py`: 668 passed, 3 skipped. `ruff check` and `ruff format --check`: clean (5 files). `mypy` win32 and linux on the 3 runtime files: only `process_guard.py:1171` (pre-existing, untouched).
- Mutants (6 plus baseline on a scratch copy, `.tmp/T-CDXHOOK/mutants2.py`): classifier text echoed, subclass text echoed, `request_id` stored, raw status stored, unexpected key names echoed: all killed. `not_run`: whole suite; live Codex.

### Pre-mortem

- A real shell denial is less specific for the worker (section name and count only): it must rerun with a simpler command; the PM sees the full text in the Claude-side guard only. Accepted per the lesson.
- Enum check on `status` also applies to legacy 0.169.x events: the 0.169.0 schema has the same enum (N205), so no legacy event is newly refused.
- `ProbeError` subclasses `ValueError`: callers catching `ValueError` are unchanged.
- The hook digest covers the changed files: relaunch running workers after merge.

### Noticed, not done

- `tool_guard`/`process_guard` still quote command text in their own (Claude-side) messages.
- `codex_hooks.py` config-validation messages quote configured paths and values (operator data).
