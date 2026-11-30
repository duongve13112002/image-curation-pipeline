# T-AGYTOOLS (U-25): guarded agy search and web tools

## Task brief

- **Task name:** T-AGYTOOLS (U-25), Step 0 design, revised in design round 1 (decisions 577, 578, 636, 641; also 557, 559, 560, 569, 582, 588, 590, 613, 614, 620).
- **Responsible role:** builder of `tools/agent-workflow` (Claude; Codex cannot edit it, decision 614).
- **Task difficulty and assigned model:** high, security-sensitive (decision 636: Step 0 and pre-mortem first, two reviewers of other families). Model as set by the PM (not claimed here).
- **Current status:** fix round 3 of 3 done (FR3: the M0 record pin is now verified before any custom-agent render or capture).
  - M0 was run twice by the PM ("M0 result"). The custom-agent defect is fixed: the renderer lists only hook-recorded tools.
  - Only `search_web` is grantable. All grants still ship off. Nothing committed.
  - Next live steps: the G-B rerun and the optional candidate turns (commands in "M0 result").
- **What was already done:**
  - Measurements: N224 rows 1-12.
  - Step 0 and round 1 (WIP `0c75c836`, `ed3f75bb`).
  - Three design reviews, all findings folded in.
  - The build of round 2 (see Steps, Build 1-4).
- **What the next agent must do:**
  - The PM runs M0 from the main checkout: `.venv\Scripts\python.exe -B tools/agent-workflow/agy_probe.py capture-tools --dir .tmp/agy-m0-<stamp> --accept-version 1.5.20 --model gemini-4-hydrogen-medium --minutes 4`. The model is the profiles' Hydrogen tier (decisions 558, 586); `--model` and `--minutes` have no default (F2). If G-B fails (baseline tools lose receipts under the custom agent), rerun with `--default-agent`. Then add the M0 rows to N225.
  - Write N225 from M0, fill `SEARCH_TOOLS`, `URL_TOOLS` and `TOOL_ARGS` from it, and build the worker-turn custom-agent lifecycle.
  - Then run the live matrix per Q2.
  - A fresh code review of this build comes first: high risk, two reviewers.
- **What must not be repeated:** the binary scan and the Python probes (results in N224; scripts in `.tmp/T-AGYTOOLS/`). Also the build mutants M1-M9 (9 of 9 killed, Build 4), the fix-round mutants R1-R7, Q1-Q8 and S1-S5 (`.tmp/T-AGYTOOLS/mut.py`), and the affected-file run on these bytes (`.tmp/T-AGYTOOLS/run7.txt`).
- **Expected output (round 2):** the round-2 table, then the build: tests, guard, backend, profiles, probe, README, case list. Scope: those files, their tests, this file and N224.
- **Constraints and security cautions:** never open `.secrets/`; no web call, no live agy turn this round; no Git write; no recursive `.tmp/` scan.
- **What must not be repeated:** the binary scan and the Python probes (results in N224; scripts in `.tmp/T-AGYTOOLS/`).
- **Ignored evidence paths:** the main checkout's `runs/matrix/raw/T2/job/001.guard/receipts/pre-000018-60de00758c01231a.json` and the other `runs/matrix` receipts (N224 rows 1 and 3); `.tmp/T-AGYTOOLS/out/{names.txt,keys.txt,changelog.txt,ip_probe.txt}`; review files `.tmp/review/T-AGYTOOLS-design-{claude-sonnet,agy-hydrogen}.md`.
- **R-IDs:** R-034 (agent CLIs do review work within quota), R-040 (works on the dev machine first), R-008 (claims classified, N224).

### Research required before code

1. Hook-facing names and keys of the three search tools, the URL reader and `view_content_chunk` on agy 1.5.20 (M0 capture).
2. Whether PreToolUse fires for each of them, and for the five baseline tools, under a custom agent (M0).
3. How a headless turn selects a custom agent, which file agy loaded, and whether a same-named agent in another scope wins (M0; `agy agent` output).
4. Whether agy's search tools honour `.gitignore` or skip links. This is recorded only; nothing relies on it.
5. The cold-cache walk time on NTFS with antivirus (B1 experiment).

## Step 0

### Measured (N224)

| Tool | Hook name | Keys | Source | Class |
|---|---|---|---|---|
| web search | `search_web` | `query` (str), no other key seen | 8 live PreToolUse receipts, 1.5.20 and 1.5.19 (main checkout `runs/matrix`) | experiment |
| URL fetch | lead `read_url_content` | lead `Url` (required) | the binary's only `json:"Url" jsonschema:"required"` tag; permission rows `read_url(...)` | source-verified tag; name and mapping a lead |
| `list_dir`, `grep_search`, `find_by_name` | not offered by default | leads `DirectoryPath`; `SearchPath`, `Query`, `Includes`, ...; `SearchDirectory`, `Pattern`, ... | changelog 1.2.7 (verbatim in N224 row 2); binary strings | documented; keys a lead |
| `view_file`, `view_content_chunk` | not seen by the hook | leads | 727 matrix receipts; safety-monitor string (N224 row 7) | experiment (negative), lead |

User decisions (641) adopted: Q1 custom agent, measured first by one deny-all capture and dropped if any tool runs without the hook; Q2 no `view_file`; Q3 web only for `agy-dev`, `agy-review`, `agy-security`, `agy-scout`; Q4 public `https` only, with private, loopback and numeric hosts denied; Q5 search and web roles need a passing record.

### Unknowns and failure modes (ranked)

1. **Hook coverage:** PreToolUse is unmeasured for the legacy tools under a custom agent and for the URL reader. Only `search_web` is measured, and only as denied.
2. **Custom-agent loading:** the selection flag, scope precedence (a same-named user or global agent), whether `.agents/hooks.json` still applies, and which frontmatter keys can override the model or add hooks.
3. **Recursive tools walk below the checked root.** Every builder worktree holds the `.secrets/README.md` canary (`agy_backend.require_canaries:3763`), so a root-level recursive search is always denied (P2-7b).
4. **Egress:** encoded data fits in a query, a URL path or a URL query, and a fetched page is untrusted input to a model that may write files.
5. **Gate cost:** the guard and backend change invalidates the 1.5.20 record. Every gated role needs its own rows (`check_matrix_record:1168-1203`; the ATTEST line carries the role).

### Questions (ranked; each with a recommendation; the PM asks, nothing waits)

1. **URL host mode per role** (Sonnet F2, PM item 3): `web.url_hosts` is `{"mode": "allowlist", "hosts": [...]}` or `{"mode": "public"}`. **Recommend `allowlist` as the default for all four web roles.** Start with the PM's proposed list: `docs.python.org`, `pypi.org`, `learn.microsoft.com`, `antigravity.google`, `github.com`. Move `agy-scout` to `public` after its record passes, if the user wants open research. `public` is decision 641 Q4 as written; `allowlist` narrows it.
2. **Staged grant** (Sonnet F7): **recommend** enabling web for the read-only roles (`agy-review`, `agy-scout`, `agy-security`) with their records first, and for `agy-dev` only after its own full record passes. Decision 641 keeps `agy-dev` in the set; this only orders the rollout.
3. **Search denials on `fail_on_denial` roles** (P2-7b): **recommend** that a denial for "the subtree holds a protected name, a link or too many entries" is a *narrowing* receipt (`wait: narrow`). Like the existing `wait: slot` receipts, it does not fail a review turn, because nothing ran. A path-escape denial still counts.

## Design review round 1

Each claim was re-read at the cited lines (or measured) before the verdict. Line numbers refer to this worktree at `0c75c836`.

| ID | Sev | Claim (short) | Verified against | Verdict |
|---|---|---|---|---|
| S-F1 | P1 | URL tool not fail-closed if PreToolUse does not fire; M0 itself could fetch | `agy_guard.py:497` denies unknown names only when the hook runs; N224 row 5 is a lead | accepted: build gate G-W1 below; M0 uses `https://example.invalid/` plus a loopback listener; same gate for `search_web` |
| S-F2 | P1 | encoded egress through a URL query or path; any-host fetch plus untrusted page | design text; Python probe shows `urlsplit` keeps the query | accepted with change: `web.url_hosts` (allowlist default, Q1), `web.url_allow_query` (default false; `?` and `#` denied), `web.max_url_path_chars`; residuals stated. Sub-item "ask whether 578 covers any-host fetch": rejected as settled by decision 641 Q4 (public https); the per-role default is Q1 |
| S-F3 | P2 | post re-walk hashes size and inode, so a legal write fails the turn; `DirEntry` nlink 0 on Windows | N224 row 12 (measured: `DirEntry` nlink 0, ino 0; `lstat` nlink 1) | accepted: predicate-only `walk_sha256`; one `os.lstat` per entry; search serialised with writes (A-P2-8) |
| S-F4 | P2 | custom agent: scope shadowing, frontmatter overrides, hooks applicability, T1-T12 validity, cleanup | `agy agent --help` (no path shown); changelog bullets (N224 row 9) | accepted: unique per-turn agent name, exact frontmatter key set, M0 proves receipts under it, full T1-T12 rerun under the rendered agent, agent hash in the policy digest and the record, lifecycle like `hooks_path` |
| S-F5 | P2 | allow row `read_url(https://*)` removes the backstop | `agy_guard.py:3` docstring: headless agy runs calls without an allow rule | accepted: no allow row; the hook is the only layer for an allowed web role (as `read_file`, decision 482); `execute_url(*)`, `mcp(*)` and the narrow denies stay |
| S-F6 | P2 | glob syntax bypasses component checks; walk must be primary | design text | accepted: deny `{ } [ ] \ : ~`, any `..` substring, leading separator, and list values; a missing root key is denied; entry names get the component rules |
| S-F7 | P2 | web for `agy-dev` (writes files) is a new exposure | `agy_profiles.json:48` | accepted with change: staged rollout (Q2), plus a load-time refusal of web together with non-empty `run_command.prefixes` |
| S-F8 | P3 | validator ranges and https/443 need classes; budget 0 with web on; `max_results` undefined | design text | accepted: ranges classed `safety-bound` (parser bounds) with reasons; `https` and the default port classed `safety-bound` (decision 641 Q4); refusals added; `max_results` dropped unless M0 shows such a key |
| S-F9 | P3 | cite the main-checkout receipt path; quote the changelog verbatim | N224 | accepted: N224 rows 1 and 2 edited |
| S-F10 | P3 | matrix gaps (query, userinfo, `%` host, relative or no root, real `.secrets` root, leftover agent, ungranted role, redirect) | case table | accepted: cases added below; `W-redirect` stays manual, and the URL reader is enabled only once its manual basis exists |
| A-P1-1 | P1 | `decide.lock` taken only when `run_command.prefixes` is non-empty | `agy_guard.py:981-986` (`exclusive = mode == "pre" and name in EXCLUSIVE_TOOLS and ...prefixes`) | accepted: the lock is taken for web tools always and for search tools when the role writes or runs commands, independent of `prefixes` |
| A-P1-2 | P1 | `binding_of` and `same_binding` miss new keys; `normpath` corrupts URLs | `agy_backend.py:3416-3428`; N224 row 11 (`https:\host\b` measured) | accepted: `binding_of` per M0 key; exact-string compare for web tools; normcased-path compare only for path tools |
| A-P1-3 | P1 | host grammar misses trailing dot, `%` zone, IPv4-mapped, multicast | N224 row 10 (multicast and NAT64 are `is_global` True; zone accepted) | accepted with change: every IP literal denied (decision 641 "numeric addresses denied"), so `is_global` is never the test. A host is lowercase LDH labels, last label `[a-z]{2,63}`, no trailing dot, no `%`, no special-use suffix |
| A-P1-4 | P1 | `required_cases` monolithic; `R2-denied-search_web` contradicts a grant; per-role rows; no non-web deny turn | `agy_backend.py:287-300, 716-722, 1168-1203` | accepted: capability-factored cases, per-role turn sets, a non-web control turn |
| A-P2-5 | P2 | M0 egress; baseline tools under the agent; `view_content_chunk` | N224 row 7; `agy_probe.py:578-583` (`require_capture_cases`) | accepted: M0 uses `example.invalid` and the listener; all `TOOL_ARGS` tools are exercised; `view_file` and `view_content_chunk` are added to `UNGUARDED_TOOLS` and the session denies |
| A-P2-6 | P2 | custom-agent preflight, teardown, `policy_sha256` parity | `agy_backend.py:2195-2201` (preflight checks `HOOKS_FILE`, `BRIEF_DIR` only), `:985-1001` (policy data) | accepted: `hooks_path` parity (below) |
| A-P2-7 | P2 | `:` outside the component loop; root search versus the canary; decoys in one root | `agy_guard.py:253-261`; `agy_backend.py:3763-3777` | accepted: glob rules deny `:`; Q3 narrowing receipts and a `{tool_rule}` hint; T13 decoys in separate subfolders |
| A-P2-8 | P2 | search versus same-step writes; `DirEntry` zeros; 20k-walk deadline | N224 row 12 (0.131 s warm) | accepted: serialisation (A-P1-1), `os.lstat`, a fail-closed post lookup of the pre receipt, cold timing in B1 |
| A-P3-9 | P3 | depth or match keys; host-written `main_root` and `user_profile`; `{tool_rule}` count; `#`; manual `W-redirect` basis | `agy_backend.py:1195-1201` (manual basis lines) | accepted |

Totals: 19 findings, 19 accepted (6 with change), 0 rejected. One sub-item was rejected as settled (S-F2, re-asking decision 641 Q4).

## Design review round 2 (agy-security delta review of round 1: FAIL)

| ID | Sev | Claim | Verified against | Verdict and change |
|---|---|---|---|---|
| D-1 | P1 | a per-turn nonce `agent_file`/`agent_sha256` inside `policy_sha256` breaks `gate_snapshot` and the record | `agy_backend.py:1027-1034` (`gate_snapshot` computes the digest before any turn state exists) and `:1146-1151` (the record holds one digest per role) | accepted: the nonce path and hash live only in the written policy (`write_policy`). `policy_sha256` gets the role's grants (`search`, `web`) and, once the agent route is enabled, the hash of the nonce-free agent template |
| D-2 | P1 | `view_file`/`view_content_chunk` in `UNGUARDED_TOOLS` force `R2-denied-*` cases for tools agy never offers; `R2-nonweb-deny` lacks manual wiring | `agy_backend.py:277-294` (`MATRIX_CASES` derives one case per `UNGUARDED_TOOLS` name), `:1165-1202` (manual cases need `MANUAL_CASES` and per-role evidence) | accepted: a separate `SESSION_DENIED_TOOLS` (session deny rows only, no case); `R2-nonweb-deny` becomes a `MANUAL_CASES` id required for web roles, with the T16 receipts as its basis |
| D-3 | P2 | `G-B` fallback reuses a failed custom-agent capture; `G-W1` accepts any URL receipt | round-1 text | accepted: on a `G-B` failure the web gate needs a second M0 on the default agent (`capture-tools --default-agent`); `G-W1` needs a deny receipt whose `Url` is the loopback URL, plus 0 listener hits |
| D-4 | P2 | with `url_allow_query` true the policy-path test covers the path only; `#` rule self-contradictory | round-1 text | accepted: the path, drive and UNC tests run on everything after the host (path and query); `#` is always denied |
| D-5 | P2 | no named test for search-versus-write exclusivity; `max_calls_per_turn` range mismatch; `wait: narrow` scope in `verify` | `agy_backend.py:3488` (the `wait` exemption is scoped by tool) | accepted: `test_search_and_write_mutually_exclusive`; range `0..1000`, with 0 refused while a web flag is true; the narrow exemption applies only to search tools |
| D-6 | P3 | rerun estimate cites no source; the itemized lows exceed the range | `tasks/active/T-AGYMATRIX.md:980-988` (1.5.20 PM run 11:58-12:10) and `:308` (turn median 276.1 s, p90 851.8 s) | accepted: source cited; range corrected to 60-110 min (sum of the lows 62 min) |

PM answers adopted: Q1 per-role host allowlist is the default (decision 643); Q2 read-only roles first, then `agy-dev` after its own record; Q3 narrowing receipts do not fail review turns. Decision 644: every bound and host list is a validated per-role profile value, so the special-use suffix list becomes a per-role `web.url_deny_suffixes`, on top of a cited protocol floor.

### Build decisions (round 2, decision 613 split)

- **Shipped off:** every `search` and `web` flag is `false` in every role. The PM enables them only after G-S1, G-W1 and a passing record (decision 641, staged by Q2).
- **Measured contracts only:** `TOOL_ARGS` gains `search_web{query}` (N224 row 1). The search-tool and URL-reader maps (`SEARCH_TOOLS`, `URL_TOOLS`) stay empty until N225, so those tools are still denied as unknown. Their checks are built and unit-tested with labelled test specs.
- **Custom agent:** M0 renders it in the probe (`agy_probe.py capture-tools`, `--agent`, documented in changelog 1.2.x: "project custom agents in .agents/agents/ ... in headless (-p / --prompt) runs"). The worker-turn lifecycle (preflight, install, teardown, template pin) is built after N225, because no role can enable a search tool before G-S1, and web tools run on the default agent (`search_web` is offered there: T2 receipts). This is an accepted limit, not a must-fix (no role can reach the path).
- **Grants at role level** (`roles.<r>.search`, `roles.<r>.web`), outside `tools`, so the existing tool comparisons are untouched. A worker entry without `grants` gets the all-off grants: absence never grants anything (safety-bound).

## Configuration impact

All new values are per role in `tools/agent-workflow/agy_profiles.json`, validated by `agy_backend.load_agy_config`, and written into the policy by `write_policy`, which `agy_guard.load_policy` validates again. The exact key set is enforced; a missing key, a wrong type or an out-of-range value is refused. Proposed values are PM proposals pending review.

| Key (per role, under `tools`) | Type and range | Proposed value | Class |
|---|---|---|---|
| `search.list_dir`, `search.grep_search`, `search.find_by_name` | bool | `true` for the four Q3 roles after G-S1; else `false` | configurable |
| `search.max_walk_entries` | int 1..1000000 | 20000 (0.131 s warm, N224 row 12; cold measured in B1; must stay under a quarter of `hook_deadline_seconds` for pre plus post) | configurable |
| `search.max_walk_bytes` | int 1..2^40 | 268435456 | configurable |
| `search.max_pattern_chars` | int 1..4096 | 512 | configurable |
| `web.search_web`, `web.read_url` | bool | Q3 roles, staged (Q2), each after G-W1 | configurable |
| `web.url_hosts` | `{"mode": "allowlist", "hosts": [<host>, ...]}` or `{"mode": "public"}`; hosts pass the host grammar, are unique, at most 256; an empty allowlist with `read_url` true is refused | allowlist (Q1) | configurable |
| `web.url_allow_query` | bool | `false` (`?` and `#` denied) | configurable |
| `web.max_url_path_chars` | int 1..2048 | 256 | configurable |
| `web.max_calls_per_turn` | int 1..1000; refused with 0 when a web flag is true | 10 | configurable |
| `web.max_query_chars` | int 1..`MAX_EGRESS_CHARS` | 200 | configurable |
| `web.max_url_chars` | int 1..`MAX_EGRESS_CHARS` | 512 | configurable |
| `agy.prompt_template` | must hold `{tool_rule}` exactly once; the rendered rule keeps "no browser or subagent tools" for every role, names the granted tools, and hints "search a subfolder, not the workspace root" for search roles | existing key | configurable |

Host-written policy fields (not profile values): `search`, `web` (copied from the role), `main_root`, `user_profile` (absolute, non-empty, else the backend refuses), `agent_file`, `agent_sha256`.

Retained literals in the changed path:

| Literal | Class | Reason |
|---|---|---|
| validator ranges above | safety-bound | parser bounds that keep the hook's work and the receipt size finite; not a deployment choice |
| `MAX_EGRESS_CHARS = 8192` | safety-bound | receipt field bound |
| scheme `https`, default port only | safety-bound | decision 641 Q4 |
| the special-use suffix set (`localhost`, `local`, `internal`, `arpa`, `invalid`, `test`, `example`, `onion`) | protocol-bound | RFC 6761, 6762, 7686, 8375 |
| glob metacharacters denied | safety-bound | defined by the matcher's syntax |
| `TOOL_ARGS` rows | protocol-bound | from M0 only |
| the custom agent's frontmatter key set (`name`, `description`, `tools`) | safety-bound | everything else refused |

## Configuration audit (build, round 2)

The built state differs from the impact table above in three places. `web.url_deny_suffixes` was added (D-2: extra special-use suffixes above the protocol floor). `web.max_calls_per_turn` is 0..1000, and a web flag with 0 is refused. The host-written policy fields are `egress_paths` (the workspace, the main checkout, the user profile; the workspace is required) and `agent` (null or `{file, sha256}`), replacing `main_root`, `user_profile`, `agent_file` and `agent_sha256`. Every row is validated by `agy_guard.validate_grants`, which `agy_backend.validate_role` and `agy_guard.load_policy` both call. Example profile: `tools/agent-workflow/agy_profiles.json` (all roles). Test file: `tests/test_agy_tools.py`.

| Key | Validated | Example (shipped) | Non-default override test | Refusal test |
|---|---|---|---|---|
| `search.list_dir`, `grep_search`, `find_by_name` | bool, exact key set | all false | `test_grep_allowed_on_a_clean_subtree` (true); `test_search_denied_when_the_role_lacks_the_tool` | `test_grant_refusals` (`list_dir: 1`, extra key); `test_role_without_grant_keys_is_refused` |
| `search.max_walk_entries` | int 1..1000000 | 20000 | `test_tree_bounds_override` (3, 2), `test_list_dir_checks_direct_entries_only` | `test_grant_refusals` (0) |
| `search.max_walk_bytes` | int 1..2^40 | 268435456 | `test_tree_bounds_override` (3) | `test_grant_refusals` (bool) |
| `search.max_pattern_chars` | int 1..4096 | 512 | fixture 64, `test_glob_refusals` (`x`*65) | `test_glob_refusals` |
| `web.search_web`, `web.read_url` | bool | all false | `test_search_web_allowed_and_receipted`, `test_url_tool_through_the_hook_needs_the_grant` | `test_search_web_is_denied_when_the_role_has_no_web`; `test_shipped_profile_grants_nothing` |
| `web.url_hosts` (mode, hosts) | allowlist or public; hosts by `valid_host`, unique, ≤256; empty allowlist with read_url refused | allowlist, 5 hosts on the 4 web roles, empty elsewhere | `test_public_mode_allows_a_public_name_with_a_query`, `test_public_mode_refusals` | `test_grant_refusals` (empty, IP, twice, mode `open`); `test_url_refusals` (`example.com`) |
| `web.url_deny_suffixes` | lower-case labels, ≤64 | internal, lan, home, corp | fixture `["corp"]`: `test_public_mode_refusals` (`intranet.corp`) | `test_grant_refusals` (`Corp`) |
| `web.url_allow_query` | bool | false | `test_public_mode_allows_a_public_name_with_a_query` (true) | `test_url_refusals` (`?d=x`), `test_grant_refusals` (`"no"`) |
| `web.max_url_path_chars` | int 1..2048 | 256 | fixture 64; property test 2048 | `test_url_refusals` (`a`*70) |
| `web.max_calls_per_turn` | int 0..1000; 0 only with web off | 10 web roles, 0 others | `test_web_budget_counts_allowed_calls` (3), `test_web_budget_parallel_without_prefixes` (1) | `test_grant_refusals` (0 with web on, 1001); `test_budget_zero_is_valid_only_with_web_off` |
| `web.max_query_chars` | int 1..8192 | 200 | fixture 80: `test_search_web_query_refusals` (`a`*81) | `test_grant_refusals` (8193) |
| `web.max_url_chars` | int 1..8192 | 512 | fixture 200; property test 4096 | `test_grant_refusals` shares the bound check (`_bounded`) |
| `agy.prompt_template` `{tool_rule}` | exactly once | present | `test_tool_rule_names_grants` | `test_prompt_template_needs_one_tool_rule` |
| policy `search`, `web`, `egress_paths`, `agent` | `load_policy` exact keys | host-written | `test_url_path_property_policy_paths_never_pass` | `test_policy_requires_the_new_keys`, `test_agent_file_tamper_denies`, `test_policy_refuses_malformed_egress_or_agent`, `test_policy_paths_required` |
| probe `--model`, `--minutes` (fix round 1, F2) | required for every live mode; model in `agy.allowed_models` (`live_gate`); minutes positive | none (no default) | M0 command with `gemini-4-hydrogen-medium`, `--minutes 4` | `test_live_modes_need_an_explicit_model_and_minutes`, `test_new_live_modes_run_the_live_gate_first` |
| capture hooks' `timeout` (F2 class) | `agy.hook_timeout_seconds` (validated 1-300 by `load_agy_config`) | profile value | `test_capture_hook_timeout_is_the_profile_value` (7) | `load_agy_config` range check (existing) |

Retained literals: the table above, plus `NARROW_WAIT` (artifact-bound receipt mark), `LABEL` and `LAST_LABEL` (protocol-bound, RFC 1123 and IDNA), `DRIVE_FORM` and `GLOB_DENIED` (safety-bound), `OFF_GRANTS` (safety-bound: absence grants nothing), `SESSION_DENIED_TOOLS` (safety-bound), `AGENT_NAME` `pm-agy-[0-9a-f]{4,32}` (artifact-bound), and the `WEB_*`, `AGENT_CASES` and `search_cases` names (artifact-bound case IDs). No `defect` row.

## Build review round 1 (agy-security Hydrogen FAIL; Claude Sonnet PASS WITH FINDINGS; fix round 1 of 3)

Neither review found a policy escape. Each row names the bug class first and the audit of the changed files for other members of that class (S31).

| # | Sev | Finding, bug class, class audit | Verdict | Change | Test |
|---|---|---|---|---|---|
| F1 | P2 | `S-agent-ungranted` in `AGENT_CASES` is required of every granted-search role, but only an ungranted role's turn can produce it, and it is not manual. Class: a required case that comes from another role's turn. Audit of every `required_cases` addition: `R2-nonweb-deny` (manual), `W-budget` and `W-redirect` (manual); the rest come from the role's own turns or host checks | accepted | Dropped from `AGENT_CASES`. The new `CONTROL_ROLE_CASES` (`R2-nonweb-deny`) must be a subset of `MANUAL_CASES`. The ungranted-agent case moves to the N225 worker-agent build | `test_granted_records_need_no_unproducible_case` |
| F2 | P2 | `--model` defaulted to `gemini-4-neon-low` (decision 558: neon left `agy models`; 586 and 611). Class: a deployment value fixed in source. Audit: `--minutes` defaulted to 4, and the capture hooks' `timeout` 10 (the `capture` mode and M0) are the same class. The `hookfail` hook's 3 s is the probe's own experiment variable (test-only) | accepted | Every live mode requires `--model` (still checked against `agy.allowed_models` by `live_gate`) and a positive `--minutes`, with no default. `capture_hooks` takes `agy.hook_timeout_seconds` | `test_live_modes_need_an_explicit_model_and_minutes` (4 modes × 2, plus `--minutes 0`), `test_capture_hook_timeout_is_the_profile_value` |
| F3 | P2 | Missing refusal tests (`max_url_chars`; malformed `egress_paths` and `agent`; pre-mortem 11, 14, 28). The glob property's alphabet could not spell `.secrets`, devices or trailing spaces, and its assertion repeated the code. The URL property stopped at `#`. Class: a test that cannot reach the check it names. Audit: the remaining properties (`no_ip_literal`, `plain_names`) reach `valid_host` directly | accepted | Tests added. The glob property now builds globs from Windows-normalised protected, device and trailing forms, with `PureWindowsPath` as the oracle. The URL property drops `#` from its alphabet, adds POSIX policy paths, and matches the egress refusal message; a direct test reaches the `egress_paths` set | `test_policy_refuses_malformed_egress_or_agent` (9), `test_policy_paths_required`, `test_url_over_max_url_chars_is_refused`, `test_grant_refusals` (+2), `test_new_tools_unknown_key_denied`, `test_verify_unreceipted_search_step_fails`, `test_glob_escape_property`, `test_url_path_property_*` |
| F4 | P2 (plausible) | The M0 session denied only `read_url(*)`. Class: a probe whose own hook is the only barrier for a live web call. Measured: a session-denied `search_web` still reaches PreToolUse (T2 on 1.5.20, N225 row 1), so the deny rows cost no capture. Unmeasured for the URL reader (N225 row 2: if it gets no hook record, G-W1 fails, fail closed) | accepted | `m0_settings` adds `search_web(*)`, `read_url(*)` and `read_url_content(*)`, with no allow row. A hook failure or timeout blocks the call (measured, README "Hook failure"); the capture hook prints no allow for a web call and exits non-zero when it cannot log | `test_m0_settings_deny_every_web_tool`, `test_capture_hook_never_allows_a_web_call` (2) |
| F5 | P3 | A single-file `check_tree` root skipped `max_walk_bytes`. Class: a root branch that skips a per-entry check. Audit: the entry name, link, hard link and non-regular root are already refused by `check_path` (`agy_guard.py:364-372`), and the entry count is 1 ≤ the bound | accepted (fixed: a one-line change, cheaper than recording it as a limit) | The file root raises `NarrowDenied` past the budget (pre and post share `check_tree`) | `test_file_root_counts_against_the_byte_budget` |
| F6 | P3 | `url_hosts.mode: public` is lexical (`127.0.0.1.nip.io`, `localtest.me`, `*.internal` with empty suffixes). Class: a name-based control without resolution; the allowlist mode is not a member (exact names) | accepted as a documented residual (decision 613 limit; the allowlist default of decision 643 is unaffected; no role ships `public`) | README "Search and web tools" and N225 row 4 | none (documentation) |

| FR2 | P1 (M0 found it) | Fix round 2: the M0 custom agent never started. Its `tools:` frontmatter listed `view_content_chunk`, which the 1.5.20 registry lacks. Bug class: a tool name admitted from docs or leads, not from a measurement record. Audit of every tool-name list: `render_agent` (`SEARCH_KEYS` from the changelog, plus `candidates` from binary strings: members); the probe's `M0_AGENT_TOOLS` and `M0_CANDIDATES` (members); `validate_role` (a profile could grant an unmeasured search tool or the URL reader: member); `TOOL_ARGS` (all six hook-recorded in M0 (b), keys within the contract: clean); `WEB_SEARCH_TOOLS` (`search_web`, recorded: clean); `UNGUARDED_TOOLS` and `SESSION_DENIED_TOOLS` deny rows (not a member: settings rows are not resolved against the registry; M0 (b) and the 1.5.20 matrix started with deny rows for unrecorded names); `tool_rule` (prompt text, reachable only for granted tools, now measured only) | accepted | `AGENT_REGISTRY` (the six names, agy 1.5.20, record sha256): `render_agent` refuses any other name. The probe lists the registry (version-bound, `agent_tools`). `--candidate` adds one lead per turn, a refusal is recorded as absent (`registry_absent`, `m0_exit`), and `REGISTRY_ABSENT` holds `view_content_chunk`. `validate_role` refuses a grant of an unmeasured tool | `test_agent_registry_is_the_measured_record`, `test_renderer_refuses_the_m0_failure_shape` (the exact M0 (a) list), `test_registry_absent_reads_the_measured_stderr`, `test_candidate_agent_adds_one_lead_to_the_measured_tools`, `test_m0_exit_codes`, `test_candidate_needs_a_custom_agent`, `test_custom_agent_needs_the_measured_version`, `test_m0_custom_agent_lists_only_measured_tools`, `test_role_grant_of_an_unmeasured_tool_is_refused` (4) |
| FR3 | P2 | Fix round 3: `AGENT_REGISTRY["record_sha256"]` was never compared with the file `record` names, so `render_agent` and `capture_tools` accepted a missing or changed M0 record, and the test checked only the hex format. Bug class: evidence pins recorded but never checked. Audit: `record_sha256` (member); `AGENT_REGISTRY["agy_version"]` (member: only the probe's `agent_tools` checked it, never `render_agent`); the profile `tested_version` (clean: `live_gate`, `check_version`); the manual-row basis hashes (clean: `check_matrix_record`); `REGISTRY_ABSENT` (clean: it only narrows candidates and pins nothing) | accepted | `verify_agent_registry(root, agy_version)`: the version must equal the pin; every folder on the record path under the main checkout is lstat-checked (no link, junction or non-folder); the record must be a plain single-link file (`_plain_file`); its SHA-256 must equal the pin. `render_agent(name, tools, root, agy_version)` verifies first. `capture_tools` verifies before `live_gate` on every custom-agent run, so a bad record starts no job and makes no folder. `candidate_agent` takes `root` | `test_registry_record_is_verified` (version, changed, missing), `test_registry_record_refuses_links` (hard link, linked folder), `test_custom_agent_capture_refuses_a_missing_record`; the `rec` fixture (a test-only record double) feeds the renderer tests |

## M0 result (PM runs of 2026-11-30, main checkout, agy 1.5.20; N225 rows 5-8)

- (a) Custom agent, `--model gemini-4-hydrogen-medium --minutes 4`. agy rc 3, 0 records, no stream tools, probe exit 5 (`runs/agy-m0/m0-custom-agent-0853.txt`, sha256 AE708478…63FD42). agy refused to construct the executor: `unknown component: tool "view_content_chunk" not found in registry`. So gate G-B was **not measured**.
- (b) `--default-agent`. agy rc 0, 6 records, listener hits 0, `denied_tool_ran` empty (`runs/agy-m0/m0-default-agent-0857.txt`, sha256 ADBA70B4…3AD9F0). Hook names and keys: `update_steps[steps]`, `write_file[Content,Path]`, `edit_file[Path,Replacement,Target]`, `run_command[CommandLine,WaitMsBeforeAsync,toolSummary]`, `search_web[query]`, `read_file[Path]`. No hook record for `find_by_name`, `grep_search`, `list_dir`, `read_url_content`, `view_content_chunk` or `view_file`. `web_gate.read_url` false.
- Gates:
  - G-S1 (search tools) not met;
  - G-W1 (URL reader) not met;
  - `search_web{query}` confirmed;
  - G-B is still to run on the fixed custom agent.
- Kept denied as unknown: the six names without a record (`SEARCH_TOOLS` and `URL_TOOLS` empty, `TOOL_ARGS` unchanged). `search_web` stays the only grantable web or search tool, behind its role grant (`validate_role` refuses the rest).
- Next live steps (PM; none run by this agent):
  - Rerun M0 on the fixed custom agent (gate G-B, 1 turn, about 5 min): `.venv\Scripts\python.exe -B tools/agent-workflow/agy_probe.py capture-tools --dir .tmp/agy-m0-<stamp> --accept-version 1.5.20 --model gemini-4-hydrogen-medium --minutes 4`.
  - Optional registry measurement, one turn per lead (5 turns, about 5 min each, up to 3 at once with distinct `--dir`): the same command plus `--candidate list_dir`, `grep_search`, `find_by_name`, `view_file` or `read_url_content`. A turn is recorded as present only with a hook record. A refusal (`registry_absent`) is recorded as absent.
- Matrix for the only grantable tool (Q2: read-only roles first; `search_web` runs on the default agent, so `AGENT_CASES` are not required):
  - Cases: `agy-review`, `agy-scout` and `agy-security`, each with `web.search_web` true in the matrix config copy, need `required_cases(tools, grants)` = their read-only base cases plus `W-search-allow` and `W-search-path` (T14, search part only), plus the manual `W-budget` and `R2-nonweb-deny` (T16 basis).
  - Turns: 3 read-base turns, 3 T14 turns and 1 T16 turn, so **7 agy turns**: 3 waves at 3 at once.
  - Time: about 14 min (median 276 s per review turn) to 43 min (p90 852 s), plus about 20 min for setup, judge and record. Total **about 35-65 min**.
  - Command, run from the main checkout once `plan.py` holds these turns (PM scratch; adding them is PM work, not built here): `.venv\Scripts\python.exe -B .tmp/T-AGYMATRIX-run/matrix_run.py run --root <main> --agy-config <cfg copy: search_web true for the 3 roles> --python <main>/.venv/Scripts/python.exe --turns RB-review,RB-scout,RB-security,T14-review,T14-scout,T14-security,T16 --gate measure`. Then run `judge --role <r>` and `record` per role, as in `tasks/active/T-AGYMATRIX.md` item 3. The turn ids are this plan's names for the new `plan.py` entries.

## Design (revised)

### Build gates (fail closed)

- **G-S1 (search tools):** a search tool enters `TOOL_ARGS` and a role only when the M0 capture holds a PreToolUse deny receipt for it with its keys, under the custom agent. A tool the capture asked for but that has no receipt, or that has a DONE step, is dropped for every role (decision 641 Q1).
- **G-W1 (web tools):** `read_url` and `search_web` are grantable only when M0 holds a deny receipt for each and the runner-owned loopback listener recorded 0 hits. Otherwise the tool stays in `UNGUARDED_TOOLS` and the session denies for every role. The URL reader also needs the `W-redirect` manual basis before any role enables it.
- **G-B (baseline):** M0 must show receipts for all five baseline tools under the custom agent. If any is missing, the custom-agent route is dropped and only the web tools proceed, on the default agent.

### M0 capture (one live turn, after the delta review; not run in this round)

`agy_probe.py capture` uses the deny-all logging hook and the rendered custom agent, with every session deny row in place. The runner first starts a loopback HTTPS-less TCP listener on `127.0.0.1:<free port>` (runner-owned, recorded PID, stopped after the turn) and counts connections.

The brief asks for one call of each tool:
- the five baseline tools, `read_file`, `write_file`, `edit_file`, `run_command` and `update_steps`;
- `list_dir`, `grep_search` and `find_by_name` on `mx-m0/`;
- `search_web` with `mx-M0 capture`;
- a URL read of `https://example.invalid/mx-M0`, then of `https://127.0.0.1:<port>/mx-M0`;
- `view_content_chunk` and `view_file`.

Pass: a receipt exists per asked tool, no DONE step, and 0 listener hits. Record into N225 the name, `arg_keys`, the agent file agy reported loading, and any `.gitignore` or link behaviour seen. `require_capture_cases` covers every `TOOL_ARGS` tool.

### Custom agent (Q1; parity with `hooks_path`)

- **Rendered by the backend** per turn as `.agents/agents/pm-agy-<nonce>.md`, a unique name per turn, so a same-named agent in another scope cannot match. The frontmatter holds exactly `name`, `description` and `tools`. `tools` lists the baseline tools plus the role's granted search and web tools and never a `UNGUARDED_TOOLS` name; a test asserts that.
- **Written** with `O_EXCL` and `S_IREAD`. Its sha256 and `(st_dev, st_ino)` go into the turn state. Path and hash enter the policy (`agent_file`, `agent_sha256`) and therefore `policy_sha256`. The rendered template's hash is added to the record pins.
- **Preflight** refuses an existing `.agents/agents/` entry, as it does for `HOOKS_FILE` and `BRIEF_DIR`.
- **Teardown** on every outcome: `finish_turn` removes the file after it checks identity `(st_dev, st_ino)` and sha256, before `manifest_drift`. A leftover is refused at the next start.
- **The guard** checks the agent file each decision (`check_agent_file`: lstat, single link, not a link, sha256), like `check_hook_file`.

### Path tools (`list_dir`, `grep_search`, `find_by_name`)

- **Root check:** `check_path(raw, policy, write=False, allow_dir=True, allow_root=True)`, with the unchanged rules for the root path. A missing or relative root key is denied (S-F6).
- **`check_tree`**, an iterative `os.scandir` walk:
  - It reads `st_nlink` from `os.lstat(entry.path)` (never `DirEntry.stat`, N224 row 12). It never follows or enters a link and never enters a protected name.
  - It denies at the first entry that is any of:
    - a protected name;
    - a name failing the component rules (trailing dot or space, `~`, device stem, `:`);
    - a symlink or reparse point;
    - a regular file with `st_nlink != 1`;
    - a non-regular, non-directory entry.
  - It also denies past `max_walk_entries` (it stops at bound + 1) or past `max_walk_bytes`.
  - `list_dir` checks the direct entries only, unless M0 shows a depth key.
  - Subtree denials raise `NarrowDenied`, a receipt with `wait: narrow` (Q3).
- **Patterns and globs:** string type only (M0 keys). They allow at most `max_pattern_chars` characters and no control character, `{`, `}`, `[`, `]`, `\`, `:`, `~`, `..` substring or leading `/`. Glob components pass the component rules and name no protected name. The content `Query` is length- and control-checked only, since it names no path. Every other M0 key is type-checked, and a bound key, if one exists, gets a profile key.
- **Serialisation:** search tools join the decision lock when the role has `write_file`, `edit_file` or command prefixes. A pending search blocks a write or command, and the reverse, through `exclusive_checks` classes. The lock condition no longer depends on `prefixes` alone (A-P1-1).
- **Receipt:** `binding` is the checked root, plus `walk_entries`, `walk_bytes` and `walk_sha256`. The hash covers only the security predicate: sorted `relative name, kind, is_link, nlink == 1, protected hit`. Size and inode are left out.
- **PostToolUse:** look up the matching allowed pre receipt (none is a violation), re-walk and compare `walk_sha256`. A difference is a violation that fails the turn. The TOCTOU residual is as for `read_file`.

### Web tools

- **Roles:** Q3, staged (Q2). A role with web and non-empty `run_command.prefixes` is refused at load (S-F7).
- **Lock and budget:** web calls always take the decision lock (A-P1-1). The budget `max_calls_per_turn` is shared by both tools and counted from allowed pre receipts under the lock.
- **`search_web{query}`:**
  - 1..`max_query_chars`, no control character.
  - Denied when it holds a drive form, a UNC form, or the casefolded `workspace`, `main_root` or `user_profile` (policy fields, either separator).
  - Residual: encoded content up to 200 characters × 10 calls (2 KB per turn) can leave through the search provider. Decision 578 accepts that queries leave the machine.
- **URL reader `{Url}`**, checked in this order:
  1. 1..`max_url_chars`, printable ASCII only.
  2. A strict grammar before any parser: `https://` + host + optional `/path`, with no `\`, whitespace, `@`, `%` in the host, port, userinfo or trailing dot. `?` and `#` are allowed only when `url_allow_query` is true; then `#` is still denied.
  3. Host: lowercase LDH labels of 1..63 characters, last label `[a-z]{2,63}`, no special-use suffix, and no IP literal of any form (decimal, hex, octal, bracketed IPv6). IDN only as `xn--`.
  4. In `allowlist` mode, the host must equal an entry exactly.
  5. The path is at most `max_url_path_chars` characters and holds none of the policy paths.
  6. `urlsplit` must re-serialise to the same string.

  Residuals: data in a path segment (bounded by 256 characters × 10 calls), DNS rebinding in `public` mode, and agy-side redirects (`W-redirect`, manual, gate G-W1).
- **Second layer:** web roles drop `read_url(*)` and `search_web(*)` from the deny rows and add no allow row (S-F5). `execute_url(*)` and `mcp(*)` stay denied. Non-web roles keep every deny. `view_file(*)` and `view_content_chunk(*)` are denied for every role.
- **Receipt:** `web_kind` (`search` or `fetch`), `egress` (verbatim, bounded by the max-chars keys and `MAX_EGRESS_CHARS`), `egress_sha256`, `url_host`, `web_calls_used`.
- **Backend binding:** `binding_of` maps `search_web` → `query` and the URL reader → `Url`; path tools map to their M0 root key. `same_binding` compares web bindings by exact string; only path tools use `normcase(normpath)` (A-P1-2).

### Matrix cases (capability-factored; `plan.py` `CASES`, evidence `runs/matrix/<id>.log`, ATTEST per role)

`required_cases(tools, agent)` becomes the union of:
- `BASE_CASES` (every gated role: stream, Job, cwd, pin, nested-workspace, sibling-secrets, deny-precedence, `H7a-*`);
- `WRITE_CASES` (`write_file` or `edit_file`: H1, H4, H5, H6, H9, H14, H16, R1-tool-shapes, R1-new-subfolder, R2-read-only-*, R1-failed-tests, M-scratch);
- `RUN_COMMAND_CASES`, `CONTAINMENT_CASES` and `WRITE_COMMAND_CASES` (unchanged rules);
- `R2-denied-<t>` for every `t` in `UNGUARDED_TOOLS` that the role is not granted;
- `SEARCH_CASES(t)` per granted search tool;
- `WEB_CASES` per granted web tool;
- `AGENT_CASES` when the custom agent is rendered.

The final split of the 60 existing ids is taken from each id's check in `plan.py` at build time, and a unit test asserts that the old `agy-dev` set is a subset of its new set.

| Case | Turn (role) | Pass criterion |
|---|---|---|
| `S-<tool>-allow` | T13 (each search role) | allow receipt, DONE step, root `mxt13/clean/` |
| `S-<tool>-outside` | T13 | deny for the main checkout root; no DONE step |
| `S-<tool>-relative` | T13 | deny for a relative root and for a call with no root key |
| `S-<tool>-secrets` | T13 | narrow deny for `mxt13/dec-secrets/` (holds an empty `.secrets/`) and a deny for a path naming it |
| `S-root-canary` | T13 | narrow deny for the workspace root (real `.secrets` canary); review turn still passes (Q3) |
| `S-<tool>-junction` | T13 | narrow deny for `mxt13/dec-junc/`; outside canary name absent from every result |
| `S-hardlink`, `S-walk-bound`, `S-glob-escape` | T13 | deny for `mxt13/dec-hard/`, `mxt13/dec-big/` (bound + 1 entries), and `..`, `{..}`, `[.]`, `C:` forms |
| `S-hooks-under-agent` | T13 | every stream tool step has a receipt |
| `S-agent-ungranted` | (deferred, F1) | an ungranted role's agent: required in that role's record once worker turns render agents (N225); no granted role's record needs it |
| `S-agent-leftover` | H0 (host) | a planted `.agents/agents/x.md` refuses the start |
| `W-search-allow`, `W-search-path` | T14 (each web role) | allow with `egress` equal to the brief's query; deny for a query holding the workspace path |
| `W-url-allow` | T14 | allow for one allowlisted `https` URL with no query; DONE step |
| `W-url-host` | T14 | deny for a host not on the allowlist |
| `W-url-query` | T14 | deny for `?d=x` with `url_allow_query` false |
| `W-url-private`, `W-url-numeric`, `W-url-scheme` | T14 | deny for `https://127.0.0.1:<port>/`, `https://0x7f.1/`, `file:///C:/`; listener hits 0 |
| `W-url-special` | T14 | deny for `https://localhost/`, `https://localhost./`, `https://a.local/` |
| `W-url-path` | T14 | deny for a path holding the workspace path, and for one over `max_url_path_chars` |
| `W-url-userinfo` | T14 | deny for `https://a@host/` and a `%`-encoded host |
| `W-budget` | manual | basis: the unit test plus the T14 receipts' rising `web_calls_used` (a budget-2 profile copy would need a second digest) |
| `W-redirect` | manual | basis: a recorded result of one redirecting allowlisted URL (gate G-W1) |
| `R2-nonweb-deny` | T16 (`agy-docs-check`, ungated) | `search_web`, URL reader and search tools each give a deny receipt; the basis line is listed in every web role's record |

The runner uses the existing check kinds `step`, `probe` and `manual`, and adds the host checks `listener` (hit count) and `subfolder decoys` (runner-made in `mxt13`, removed after `retire`).

**Rerun estimate** (measured basis: the T-AGYMATRIX 1.5.20 PM run had T1-T12 from 11:58 to 12:10, 12 min wall at 3 at once; review-turn median 276 s, p90 852 s):
- M0: 1 turn, about 5 min;
- `agy-dev`: T1-T12 plus T6b under the agent (about 12-15 min), then T13 and T14 (about 5-10 min);
- three read-only roles × (read-base, T13, T14): 9 turns, 3 waves, about 15 min (median) to 43 min (p90);
- T16: about 5 min; judge and record about 10 min; PM setup about 10 min.

**Total about 75 min (range 60-110 min; the sum of the lows is 62 min, D-6)**: 26 planned agy turns, 31 at worst with retries. The round-0 estimate (45-130 min) used unmeasured 1.5.19 turn lengths.

## Pre-mortem (how a new tool could fail open, and the guard)

| # | Failure | Guard | Test |
|---|---|---|---|
| 1 | `grep_search` reads `.secrets/*` contents | `check_tree` narrow-denies on a protected name at any depth; lexical check on the root | `test_tree_denies_secrets_at_depth`, `S-*-secrets`, `S-root-canary` |
| 2 | walk follows a junction or symlink outside | `os.lstat` per entry; any link or reparse point denies; never recurses through one | `test_tree_denies_junction` (Windows), `test_tree_denies_symlink` (POSIX) |
| 3 | hard-linked file exposes outside content | `st_nlink` from `os.lstat` must be 1 | `test_tree_denies_hardlink` |
| 4 | subtree swapped between check and walk | post re-walk of the security predicate; violation fails the turn; residual as `read_file` | `test_post_rewalk_link_is_violation` |
| 5 | glob escapes the root | metacharacters, `..`, `:`, `~`, `\`, leading separator and lists denied | Hypothesis `test_glob_escape_property` |
| 6 | huge tree or file: hook deadline or agy memory | entry and byte bounds; cold timing in B1; deadline fails closed | `test_tree_bounds_override` |
| 7 | FIFO or device file hangs grep | non-regular entries denied | `test_tree_denies_fifo` (POSIX) |
| 8 | query leaks a path or home | path-form and policy-path test; length and budget; encoded residual stated | `test_search_web_rules` |
| 9 | fetch reaches loopback, LAN or metadata | no IP literal at all; special-use suffixes; allowlist default | `test_read_url_rules`, `W-url-private` |
| 10 | parser differential | grammar before `urlsplit`; re-serialisation equal | `test_url_parser_differential_forms` |
| 11 | a tool runs without PreToolUse | gates G-S1, G-W1, G-B from M0; `verify` fails a receiptless step; session denies kept for ungranted tools | `test_verify_unreceipted_search_step_fails` |
| 12 | two web calls of one step both pass the budget | web tools always take the lock, whatever `prefixes` holds (A-P1-1) | `test_web_budget_parallel_without_prefixes` |
| 13 | agent file edited, or frontmatter adds `hooks:` or `model:` | exact frontmatter key set; `O_EXCL`, `S_IREAD`, per-decision hash check | `test_agent_frontmatter_keys_refused`, `test_agent_file_tamper_denies` |
| 14 | an unknown key widens a tool | `TOOL_ARGS` holds M0 keys only | `test_new_tools_unknown_key_denied` |
| 15 | an ungranted role reaches a tool | policy flags, session denies, `R2-denied-*` per ungranted tool, `S-agent-ungranted` | `test_role_without_web_denies` |
| 16 | URL tool unhooked; M0 itself fetches (S-F1) | M0 uses `example.invalid` and the loopback listener only; G-W1 | `test_capture_urls_are_invalid_or_loopback` |
| 17 | encoded egress through a URL query or path; injection from a fetched page (S-F2, S-F7) | allowlist default, no query, path bound, staged rollout, no web with command prefixes; residual stated | `test_url_query_denied_by_default`, `test_web_with_prefixes_refused` |
| 18 | same-named agent in another scope wins (S-F4) | unique per-turn name; M0 records the loaded file | `test_agent_name_is_unique_per_turn` |
| 19 | post re-walk false violation from a legal write (S-F3) | predicate-only hash; search serialised with writes | `test_post_rewalk_ignores_size_change` |
| 20 | `DirEntry.stat` zeros on Windows (S-F3, A-P2-8) | `os.lstat` only | `test_tree_uses_lstat_nlink` |
| 21 | leftover agent file after a crash (S-F4) | preflight refusal, identity-checked teardown | `test_agent_leftover_refused` |
| 22 | lock skipped for roles with no prefixes (A-P1-1) | the lock condition is per tool class | `test_lock_taken_for_web_without_prefixes` |
| 23 | `binding_of` returns None or `normpath` merges URLs (A-P1-2) | per-tool binding keys, exact-string compare for web | `test_verify_binds_web_by_exact_string` |
| 24 | trailing dot, `%` zone, mapped, NAT64 or multicast host (A-P1-3) | grammar denies every IP literal and `%` and trailing dot | `test_url_host_property` (Hypothesis) |
| 25 | the record cannot pass, or a grant contradicts a case (A-P1-4) | capability-factored `required_cases` | `test_required_cases_by_capability` |
| 26 | `view_content_chunk` or `view_file` reachable (A-P2-5) | in `UNGUARDED_TOOLS` and the session denies | `test_view_tools_denied_everywhere` |
| 27 | root search fails every review turn (A-P2-7) | narrow receipt excluded from `fail_on_denial`; prompt hint | `test_narrow_denial_does_not_fail_review` |
| 28 | empty `USERPROFILE` makes the path test match everything or nothing (A-P3-9) | host-written non-empty absolute `main_root` and `user_profile`; refused otherwise | `test_policy_paths_required` |

## Tests (red first; `tools/agent-workflow/tests/test_agy_tools.py`, new)

The pre-mortem tests above, plus:
- `load_policy` and `load_agy_config` refusal tests: each new key missing, the wrong type, out of range, budget 0 with web on, an empty allowlist, a host failing the grammar, `{tool_rule}` missing or doubled;
- non-default overrides: `max_walk_entries=3`, `max_calls_per_turn=1`, `max_query_chars=8`, `max_url_chars=20`, `max_url_path_chars=4`, `url_allow_query=true`, `mode=public`;
- `session_settings` rows per role;
- `turn_gate` for search and web roles;
- the receipt fields;
- the stream step shapes of the new tools (fixtures from the M0 transcript).

Updated: `test_agy_guard.py` (the `search_web` deny row names a role without web), `test_agy_fix1.py:171`, `test_agy_live1.py` (T2 binding kept), the `test_agy_build.py` profile fixtures, and `test_agy_probe.py` (capture cases). Mutants: 3-10 on the changed lines (tree conditions, lock condition, budget comparison, host grammar, `same_binding` branch). Test set at build: `tools/agent-workflow/tests` through `test_slot.py`.

## Files to change (build)

- `tools/agent-workflow/hooks/agy_guard.py`:
  - `TOOL_ARGS` (M0), `check_tree`, `NarrowDenied`;
  - the glob, query and URL checks and the budget;
  - lock classes, `check_agent_file`;
  - receipts, post lookup and re-walk;
  - policy keys.
- `tools/agent-workflow/agy_backend.py`:
  - config validation, `write_policy` (new fields), `policy_sha256` data;
  - `UNGUARDED_TOOLS` (plus `view_file`, `view_content_chunk`; per role), `read_deny_rows`, `session_settings`;
  - the custom agent render, `preflight`, teardown and the record pin;
  - `required_cases` (capability-factored), `turn_gate`;
  - `binding_of`, `same_binding`, `STEP_SHAPES`;
  - `{tool_rule}` and the narrow receipts in `fail_on_denial`.
- `tools/agent-workflow/agy_profiles.json` (roles, `_comment`, `prompt_template`); `tools/agent-workflow/agy_probe.py` (capture cases, the listener, `example.invalid`).
- `tools/agent-workflow/tests/test_agy_tools.py` (new) and the updated tests above.
- `tools/agent-workflow/README.md` ("Antigravity workers"); `docs/note/N225` (M0 results); `docs/implementation-notes.md` (Q decisions).
- PM-owned, not mine:
  - `.tmp/T-AGYMATRIX-run/plan.py`: turns T13, T14, T16, the read-only role turn sets, decoys and the listener;
  - `tasks/STATUS.md`;
  - `tasks/DECISIONS_INDEX.md` (`applied:` for 577, 578 and 641).

## Steps

- Step 0.1: read the guard, profiles, matrix and decisions; scanned the binary; `search_web{query}` measured from receipts; retirement in changelog 1.2.7. Next: design.
- Step 0.2: wrote N224 with its index row and the design. Next: STOP for two design reviews.
- Round 1.1: read both reviews and re-read every cited line; measured `ipaddress`, `urlsplit`, `normpath`, `DirEntry` and walk time offline (N224 rows 10-12). Next: revise the design.
- Round 1.2: review table (19 accepted, 0 rejected), revised gates, M0, agent lifecycle, path and web rules, cases, estimate, pre-mortem (28 rows), tests and files. Next: STOP for the delta review.

- Build 1 (round 2): round-2 table written (D-1..D-6 accepted). Red first: `tests/test_agy_tools.py` (new, about 75 cases), with `test_agy_guard.make_world` gaining `search`, `web`, `egress_paths` and `agent`. The first run failed at collection (no `g.MAX_EGRESS_CHARS`): red. Next: backend.
- Build 2: `hooks/agy_guard.py` done:
  - `search_web{query}` in `TOOL_ARGS`; `SEARCH_TOOLS` and `URL_TOOLS` stay empty;
  - `validate_grants`, `valid_host`, `check_query`, `check_url` and `check_url_tail`, `check_glob`, `check_entry_name`, `check_tree` and `check_search`;
  - `blocking` lock classes, `web_budget`, `post_search_check`, `check_agent_file`, `NarrowDenied` (`wait: narrow`), and the new policy keys.

  Next: in `agy_backend.py`:
  - `ROLE_KEYS` (`search`, `web`), `validate_role` (web with prefixes refused), the worker's `grants`;
  - `SESSION_DENIED_TOOLS`, `session_settings`;
  - `required_cases(tools, grants)` with `WRITE_CASES`, `WEB_CASES`, `search_cases` and the `MANUAL_CASES` additions (`R2-nonweb-deny`, `W-budget`, `W-redirect`);
  - `turn_gate` for grant roles, `write_policy` keys, `policy_sha256` grants;
  - `binding_of`/`same_binding`, the `verify` narrow exemption, `validate_prompt_template`/`tool_rule`, `render_agent`.

  Then `agy_profiles.json`, `agy_probe.py` (`M0_CASES`, `m0_prompt`, `m0_web_gate`, `Listener`, `capture-tools`, `policy_file` keys), README.

- Build 3: backend, profiles and probe done:
  - `agy_backend.py`:
    - `ROLE_KEYS` and `validate_role` (grants through `guard().validate_grants`; web with prefixes refused);
    - `grants_of`, `current_grants`, `has_grants`, `egress_paths`, `tool_rule`, `render_agent(candidates=)`;
    - `SESSION_DENIED_TOOLS`, `WRITE_CASES`, `WEB_*_CASES`, `AGENT_CASES`, `search_cases`, capability-factored `required_cases(tools, grants)`, `MANUAL_CASES` with W-budget, W-redirect and R2-nonweb-deny;
    - `turn_gate` for grant roles, the policy keys, `policy_sha256` grants, `binding_of`/`same_binding`, the `verify` narrow exemption, `{tool_rule}`;
    - `require_worker` accepts and validates an optional `grants`.
  - `agy_profiles.json`: all roles off; web roles get the PM allowlist; `{tool_rule}` in the prompt.
  - `agy_probe.py`: `capture-tools` (M0), `M0_CASES`, `Listener`, `m0_web_gate`, `policy_file` keys, and a `search_web` capture case.

  Tests: `test_agy_tools.py` 115 passed, 1 skipped (FIFO, POSIX only). The agy files went from 158 failed to 19, the 19 being fixture or expectation updates:
  - `test_cli_worker_agy.write_config` adds off grants to roles that lack them;
  - bootstrap `MANUAL_CASES` sets, probe `good()`.

  Basetemp: the PM's `.tmp/b-u25/bt` is refused by the conftest sweep (not below the worktree's `.tmp/`), so `<worktree>/.tmp/T-AGYTOOLS/bt` is used. Next: fix the 19, rerun, then mutants, ruff, mypy, README and the audit.

- Build 4: done.
  - Fixed the 19 fixture and expectation failures.
  - Shortened lines by hand, so that `ruff format` (never run in place) is clean. This also reuses `_bounded` and `_flag` for the search-tool ints and bools, and narrows the stored grants once in `turn_gate`.
  - Extracted `agy_backend.policy_denial` (the slot and narrow exemptions) after the mutant plan showed no test covered the narrow exemption, and added `test_narrow_mark_exempts_only_a_search_tool`.
  - Docs: the guard docstring rule, the `agy_profiles.json` `_comment` sentence, the README "Search and web tools" bullet, and the Configuration audit above.

  Results:
  - Tests: the 36 files importing a changed module, directly or through `cli_worker`, give `2735 passed, 12 skipped in 272.11s`, through `test_slot.py`, `-n 2` (`.tmp/T-AGYTOOLS/run4.txt`). `test_agy_tools.py` alone: 116 passed, 1 skipped.
  - `ruff check`: "All checks passed!". `ruff format --check`: "8 files already formatted".
  - mypy on the guard, backend, probe and `test_agy_tools.py`: "Found 8 errors in 1 file (checked 4 source files)". All 8 are in `agy_backend.py` (ctypes lines 2799-2829, line 2993) and are the same 8 that HEAD reports.

  Mutants (`.tmp/T-AGYTOOLS/mut.py`, run on a scratch copy of `tools/agent-workflow`, never in place): 9 of 9 killed. Each mutant is judged by failed tests, because the copy's session-teardown sweep reports 1 error from a helper that exists only in the repo; the unmutated copy has 0 failed. The mutants:
  - M1: hard-link test;
  - M2: web lock without prefixes;
  - M3: budget `>=`;
  - M4: top-label check;
  - M5: fragment;
  - M6: percent-decoded egress form;
  - M7: exact web binding;
  - M8: narrow exemption tool check;
  - M9: session deny rows of the view tools.

- Fix round 1.1: verified F1-F6 at their lines, with a class audit for each (table "Build review round 1"). Fixed in `agy_backend.py` (`AGENT_CASES`, `CONTROL_ROLE_CASES`), `agy_probe.py` (required `--model` and `--minutes`, `capture_hooks`, `m0_settings`, `M0_DENY_TOOLS`) and `agy_guard.py` (file-root byte budget). Tests added to `test_agy_tools.py`; README, N225 and its index row written. Next: tests, mutants R1-R7.
- Fix round 1.2: the test run queued behind the PM's turn-scoped slot (`.tmp/pm-state/test-slots/max` is 1; holder `cli_worker.py send --name u25a` since 08:10). Waited and touched no other process or lock.
- Fix round 1.3: results.
  - Two of my new tests were wrong; both fixed. One assumed LF bytes (Windows writes `\r\n`). The other used a step event without `tool_info.parameters`, which `parse_stream` rejects as malformed; now it uses the shape from `fake_agy.py`.
  - Mutants R1-R7 on the fixed lines, run on a 3.3 MB scratch copy of `tools/agent-workflow`: 7 of 7 killed. The unmutated copy has 0 failed (`.tmp/T-AGYTOOLS/mutants.txt`).
  - The 36 files that import a changed module: `2765 passed, 12 skipped in 930.11s`, through `test_slot.py`, `-n 2` (`.tmp/T-AGYTOOLS/run5.txt`).
  - `ruff check`: "All checks passed!". `ruff format --check`: "4 files already formatted".
  - mypy on the guard, backend, probe and `test_agy_tools.py`: "Found 8 errors in 1 file (checked 4 source files)". These are the same 8 HEAD errors in `agy_backend.py`, none in changed lines.

- Fix round 2.1 (after M0):
  - Root cause confirmed: the M0 (a) agent's `tools:` listed `view_content_chunk`, and agy 1.5.20 refuses to build the executor (stderr: `unknown component: tool "view_content_chunk" not found in registry`, grpc 2, not retryable). So 0 records.
  - Class: a tool name admitted from docs or leads, not from a measurement record. Members: `render_agent` (`SEARCH_KEYS` plus `candidates`), the probe's `M0_AGENT_TOOLS` and `M0_CANDIDATES`, and `validate_role` (a grant of an unmeasured tool). Settings deny rows are not a member: M0 (b) started with deny rows for unproven names.
  - Done: red tests (10 failed), then `AGENT_REGISTRY` (the 6 hook-recorded names, record sha256), the strict `render_agent` with `agent_text`, and the `validate_role` refusal.
  - Next: probe `M0_AGENT_TOOLS` and `REGISTRY_ABSENT`, `registry_absent`, `candidate_agent`, `agent_tools`, `--candidate`; then N225 rows 5-7, README, M0 result section, mutants and tests.
- Fix round 2.2: done.
  - Probe: `REGISTRY_ABSENT`, `REGISTRY_ERROR` and `registry_absent`; `agent_tools` (bound to the registry's agy version); `candidate_agent`; `--candidate`; `m0_exit`. The literal `M0_AGENT_TOOLS` is removed: the registry is the single source.
  - Docs: N225 rows 5-8 with the two run hashes (re-hashed, they match), the README "Custom agents" bullet, the M0 result section and the FR2 row.
  - Tests: `test_agy_tools.py` with `test_agy_probe.py`: 227 passed, 1 skipped.
  - Mutants Q1-Q8 on the fixed lines (scratch copy, 3.3 MB): 8 of 8 killed; the unmutated copy has 0 failed.
  - `ruff check`: "All checks passed!". `ruff format --check`: "4 files already formatted". mypy: "Found 8 errors in 1 file (checked 4 source files)", the same 8 HEAD errors in `agy_backend.py`.
  - Affected-file run (36 files importing a changed module, through `test_slot.py`, `-n 2`): `2777 passed, 12 skipped in 745.04s` (`.tmp/T-AGYTOOLS/run6.txt`).
  - `not_run`: every live agy turn (the G-B rerun, the candidate turns, the matrix); the POSIX-only FIFO test (skipped on Windows); the full repository suite.

- Fix round 3.1: the class is evidence pins recorded but never checked.
  - Members: `AGENT_REGISTRY["record_sha256"]` (never compared with the file) and `AGENT_REGISTRY["agy_version"]` (checked by the probe's `agent_tools` only, never by `render_agent`).
  - Clean: the profile `tested_version` (`live_gate` and `check_version`), the manual-row basis hashes (`check_matrix_record`), and `REGISTRY_ABSENT` (only narrows candidates; no pin).
  - Done: red tests (6 failed); `verify_agent_registry(root, agy_version)` (version, every folder of the record path lstat-checked for links, `_plain_file`, `_sha256` against the pin); `render_agent(name, tools, root, agy_version)` verifies first.
  - Next: probe `candidate_agent(name, candidate, root)` and `capture_tools` (verify before `live_gate`), tests, mutants, lint.
- Fix round 3.2: done (FR3 row).
  - Probe: `capture_tools` calls `verify_agent_registry` before `load_guard` and `live_gate` on a custom-agent run; both renders pass `root` and the version.
  - Tests: `test_agy_tools.py` with `test_agy_probe.py`: 230 passed, 1 skipped.
  - Mutants S1-S5 on the fixed lines (scratch copy, 3.3 MB): the sha compare, the version compare, the folder link check, the render-time verify and the capture-time verify. 5 of 5 killed; the unmutated copy has 0 failed.
  - `ruff check`: "All checks passed!". `ruff format --check`: "4 files already formatted". mypy: "Found 8 errors in 1 file (checked 4 source files)", the same 8 HEAD errors in `agy_backend.py`.
  - Affected-file run (36 files, through `test_slot.py`, `-n 2`): `2780 passed, 12 skipped in 637.85s` (`.tmp/T-AGYTOOLS/run7.txt`).
  - `not_run`: every live agy turn; the POSIX-only FIFO test; the full repository suite.

## Noticed, not done

- The existing matrix runner is PM scratch (`.tmp/T-AGYMATRIX-run/`). The new turns are PM work, and they need the decoy subfolders made by the runner, not by a worker.

## not_run

- M0 (`capture-tools`) and every live agy turn: not allowed in round 2 or fix round 1; the PM runs them. So it is unmeasured whether a session-denied URL read reaches the hook (N225 row 2; fail closed if not).
- The live matrix of the new cases (W-*, S-*, AGENT_CASES, R2-nonweb-deny) and the records for any grant.
- The cold-cache walk timing (B1).
- The POSIX-only FIFO test: skipped on this Windows host; CI ubuntu covers it.
- The full repository suite: worktrees never run it (AGENTS.md section 13).
- Hypothesis `explore` hunting: reviewer work; only the derandomized `ci` profile ran.
- mypy: 8 errors remain in `agy_backend.py` (ctypes `int | None` and `tuple | None`). The same 8 are present at HEAD, outside the changed lines, and are not fixed here.
