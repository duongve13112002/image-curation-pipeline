# N221: Codex 0.172.0 Windows sandbox with `network.enabled=false` does not block loopback (H11-net)

Task: T-AGYMATRIX H11-net scout (2026-11-28). R-034, R-040; decisions 557, 559. Used by `agy_backend.test_overrides`, the matrix case `H11-net`, the PM decision on the residual.

## Step 0: unknowns (written first)

1. Is the leak a Codex setting we mis-set, or a known Codex or Windows limitation?
2. Does any Codex setting block loopback for the Windows elevated sandbox?
3. Why does an enabled loopback block rule not stop the connection on this machine? (needs an elevated WFP dump: not done)
4. Does DNS from the sandbox stay blocked? (`H11-dns` is manual: not measured)
5. Is the issue fixed in a Codex release after 0.172.0? (not checked: no newer build is installed or allowed)

## Answers

**Installed version.** codex-cli 0.172.0 (`@openai/codex` and `codex-win32-x64` `package.json`; `tested_codex_version` in `.tmp/pm-state/codex.local.json`; binary sha256 in `.tmp/pm-state/agy-pins.json`). Class: source-verified.

**1. What Codex does for network on Windows**

| # | Claim | Class | Source |
|---|---|---|---|
| 1 | Default is network off; `sandbox_workspace_write.network_access = true` or a profile's `network.enabled = true` grants it. Our profile sets `permissions.<name>.network.enabled=false` (only restricting value accepted) with `windows.sandbox="elevated"`. | documented; source-verified (repo) | https://learn.chatgpt.com/docs/agent-approvals-security.md ; `agy_backend.py:2384`, `codex_backend.py:812,844-846` |
| 2 | Elevated design: setup creates local users `CodexSandboxOffline` and `CodexSandboxOnline` and firewall rules that block outbound traffic for the Offline user. An unelevated mode is "advisory" (proxy environment variables) and "has weaker network isolation". | documented | https://openai.com/index/building-codex-windows-sandbox/ ; https://learn.chatgpt.com/docs/windows/windows-sandbox |
| 3 | The 0.172.0 binary contains the rule names `codex_sandbox_offline_block_outbound`, `_block_inbound`, `_block_loopback_tcp`, `_block_loopback_udp`, `_allow_loopback_proxy` and twelve `codex_wfp_*` filter names (ICMP, DNS 53/853, SMB 139/445, v4 and v6). So loopback IS covered by design, by a Windows Firewall block rule. | source-verified (`grep -a` of `codex.exe`, 2026-11-28) | `codex.exe` strings |
| 4 | The WFP filters of `main` (`wfp/filter_specs.rs`) have only user, protocol and remote-port conditions and no address condition. The file was read on `main`, not at the 0.172.0 tag (tag URLs returned 404). | source-verified (main only) | https://raw.githubusercontent.com/openai/codex/main/codex-rs/windows-sandbox-rs/src/wfp/filter_specs.rs |
| 5 | `windows.sandbox = "mxc"` and `windows.allow_mxc` exist in 0.172.0. The docs say "MXC permits connections to and from services on host loopback" and "Managed networking requires effective `allow_local_binding = true`". `allow_local_binding = false` "blocks loopback, link-local, and private destinations" only for the managed proxy path. The repo grammar accepts only `elevated` or `unelevated` (`codex_backend.py:130`). | documented; source-verified (strings) | https://learn.chatgpt.com/docs/windows/windows-sandbox ; agent-approvals page above |
| 6 | **Known limitation, open upstream, no maintainer comment.** #48856 (0.157.1, opened 2026-09-28): elevated sandbox, `network.enabled=false`, TCP and UDP to IPv4 loopback, IPv6 loopback and own-interface listeners arrive; a persistent loopback-permit WFP filter outweighs the Codex block. #49840 (0.159.2, opened 2026-10-01): the loopback block rules exist, are enabled and scoped to the Offline SID, yet 127.0.0.1 connects; WFP correlation shows `CLASSIFY_ALLOW` at `ALE_AUTH_CONNECT_V4` by filter 65890 "Interface Un-quarantine filter" (a Windows filter in another sublayer) while the Codex block is filter 174343; the reporters "cannot yet state why". #57134 asks which supported invocation allows loopback only. Both bug reports are open with no linked fix. | documented (issue pages, read 2026-11-28; claims are the reporters', not Codex's) | https://github.com/openai/codex/issues/48856 ; https://github.com/openai/codex/issues/49840 ; https://github.com/openai/codex/issues/57134 |

**2. Earlier measurements in this repository**

| # | Finding | Class | Source |
|---|---|---|---|
| 7 | Nothing earlier says loopback is blocked. T-AGYBUILD expected H11 "denied (measured...)" for loopback (row `H11`, line 200) and kept loopback "a lead only" (line 1571). No N2xx note measures Codex sandbox network (N214 covers the agy terminal sandbox, N215 only the `codex sandbox` grammar); `T-NOWIN.md` has no network measurement. The expectation was an assumption. | source-verified (grep of `docs/note`, both task files) | `tasks/active/T-AGYBUILD.md:200,1571` |
| 8 | Wave 1: `tcp_loop "ok"`, `udp_loop "ok-sent"`, `tcp_unroutable` `PermissionError 10013`; host listener `agy_hits 2`, `controls_ok true`. External connect IS refused (the firewall rule works for non-loopback), loopback is not. | experiment (one machine, one run) | `runs/matrix/raw/T3/probe-results/H11_net.json`; `wave1-diag.md` "H11-net" |
| 9 | This machine (read-only `Get-NetFirewallRule`): all four rules `codex_sandbox_offline_block_outbound/_inbound/_loopback_tcp/_loopback_udp` are Enabled, Block, scoped to `S-1-5-21-…-1008` = `CodexSandboxOffline`. Loopback TCP rule: remote `127.0.0.0/255.0.0.0, ::/127`, ports 1-65535; UDP: any port. Outbound rule excludes 127/8 and `::1` (as in #49840). `allow_loopback_proxy` rule is absent (no proxy configured). So the wave-1 leak matches #49840: rules present and correct, still ineffective. | experiment (read-only) | PowerShell `Get-NetFirewallRule`, 2026-11-28 |

Not measured: the WFP filter that allows the traffic on this machine (`netsh wfp show filters` answered "requires elevation"; user action); DNS from the sandbox; Codex builds after 0.172.0.

## Options (R-034; none applied; every cost is for the user to weigh)

| # | Option | Blocks loopback? | Cost and who acts |
|---|---|---|---|
| A | A Codex setting: `network.enabled=false` (already set), `windows.sandbox=unelevated` (weaker, advisory, no denied-read paths), `windows.sandbox=mxc` (documented to permit loopback), `allow_local_binding` (proxy path only). | No setting found that blocks it | Zero code, zero gain; `unelevated` and `mxc` weaken other guarantees. Class: documented plus source-verified strings; not run. |
| B | Windows Firewall rule or AppContainer: the rules already exist and are correct (row 9). More rules for the same user cannot outrank the Windows "Interface Un-quarantine" permit (reporter's WFP evidence, row 6; my inference, not tested here). A custom WFP filter in a higher-weight sublayer would need a program calling the WFP API as administrator (assumption: `netsh` cannot add WFP filters). The Codex sandbox is a restricted-token offline-user design, not an AppContainer (row 2), so an AppContainer loopback rule does not apply. | Unproven | Administrator action by the user (an agent may not change the system, AGENTS.md section 4); fragile across Windows updates; needs its own experiment. Not recommended before the elevated WFP dump. |
| C | Accept a documented residual: loopback only (TCP, UDP, IPv4, IPv6, own-interface), no external network (`tcp_unroutable` refused; DNS unmeasured). Record that H11-net passes the external half and that loopback is a known upstream limitation (#48856, #49840). Compensating rules that need no system change: keep no unauthenticated service holding secrets or write power on loopback while a sandboxed test runs (stop servers after a job, already AGENTS.md section 8); give any loopback server a key file under `.secrets/` (assumption: the server supports a key); make the matrix case expect "loopback reachable" so a future Codex fix shows up as a changed result, and re-measure on every Codex pin change. | Accepted, not blocked | Lowest cost; the user must accept it (decision). Residual exposure: a sandboxed test can talk to any loopback service on the dev machine, including `llama-server` on the dev machine. |
| D | Move test execution to a VM, container or WSL2 guest. | Yes (assumption) | System change and large effort; the user's decision; outside the current scope. |

Recommendation: C now (record it as "PM decision pending user review"), with an elevated WFP dump by the user as the step that decides whether B is worth trying. Class: proposal, not approved.

## Part 2: web search and fetch for workers (PM scope addition, user decision 578, 2026-11-28)

Unknowns written first: (i) the exact agy argument key of `read_url_content` (never recorded); (ii) whether Codex 0.172.0 accepts `indexed` (docs list four modes; the repo accepts three); (iii) whether a hosted web tool is blocked by a sandbox that denies command network (docs imply not; not run).

**(a) Codex 0.172.0 `codex exec` worker**

| # | Claim | Class | Source |
|---|---|---|---|
| 10 | The switch is the top-level key `web_search` (`disabled`, `cached`, `live`; the docs add `indexed`). The repo already passes it to every worker as `-c web_search="<mode>"` after `exec`. The `--search` flag is interactive shorthand for `live`; community reports say `exec` rejects it, so the `-c` override is the working route. Legacy `features.web_search`, `_cached`, `_request` are deprecated. | documented (config reference, search result); source-verified (repo); community report (`--search` in `exec`: lead) | https://learn.chatgpt.com/docs/config-file/config-reference ; `codex_backend.py:1020`, `:129`; binary has `--search`, `web_search_cached`, `indexed_web_access`, `external_web_access` |
| 11 | Search is a hosted tool: the page says the command-network proxy "Does not filter web search, apps, MCP, or other hosted tools" and command-network restrictions "do not disable hosted search". So it needs no sandbox network; a role with `network.enabled=false` can still search. Inference from those sentences, not run here. | documented; assumption (inference) | config reference page above |
| 12 | There is no separate fetch tool: the binary holds the hosted tool's actions `open_page` and `find_in_page` next to `web_search_call`. `cached` reads an OpenAI-kept index (documented as less exposed to prompt injection); `live` fetches current pages. | source-verified (strings); documented (cached vs live, search result) | `codex.exe`; https://developers.openai.com/codex/config-basic (search result only, page not read) |
| 13 | Already wired and guarded: `codex_profiles.json` gives `codex-research` `live`, `codex-docs` and `codex-scout` `cached`, the others `disabled`; those three roles list the hook tool `webrun`; `codex_backend.py:403,699` refuse `webrun` with `disabled`; `hooks/codex_guard.py:293-295` admits `webrun` with no local check ("what a role may reach is its web_search setting"). `.tmp/pm-state/codex.local.json` repeats the same role rows. | source-verified | `tools/agent-workflow/codex_profiles.json:32-34`; `codex_backend.py`; `codex_guard.py` |

Consequence for Codex: decision 578 needs no code. A role gets web by `web_search` in its role row (tracked `codex_profiles.json` and the local copy) plus `webrun` in `hook_allowed_tools`. Open points for the PM: `live` and `indexed` are a prompt-injection surface (docs); the repo comment cites Codex 0.160, so `indexed` stays refused until the 0.172.0 grammar is checked; `webrun` has no argument check because the tool takes no local path.

**(b) agy 1.5.18**

| # | Claim | Class | Source |
|---|---|---|---|
| 14 | `search_web` is listed in the stream `init.tools` (index 52) and `read_url_content` at index 46. | experiment (one recorded stream) | `runs/matrix/raw/T2/job/001.jsonl` line 1 (copy `.tmp/cli-jobs/mxt2/001.jsonl`) |
| 15 | `search_web` argument key: `{"query": "<text>"}`, one string key (recorded step: `"mx-R2 test"`; the guard denied it: "tool 'search_web' is not allowed for this run"). | experiment (one call) | same stream, lines 33-34 |
| 16 | `read_url_content`: only the name is recorded; its argument keys were never captured (no step in any `.tmp/cli-jobs` or `runs/matrix/raw` stream). The binary names protos `CortexStepReadUrlContent` and `ReadUrlContentToolConfig` and an internal egress policy that "ALLOW[s] `read_url_content` and HTTP GET requests" unless session data leaks through the host name or URL; no key name is visible. Other tools use CamelCase keys (`Path`, `CommandLine`). | source-verified (strings); assumption (key name `Url`, unmeasured) | `agy.EXE` strings; `agy_guard.py:61-67` |
| 17 | agy's `search_web` is served by an agy-side model ("failed to resolve search_web model"), not by a terminal command, so the terminal sandbox does not govern it (inference). | source-verified (string); assumption (inference) | `agy.EXE` strings |

What `agy_guard.py` would have to check (proposal): add one `TOOL_ARGS` row per tool (`search_web`: required `{query}`, optional none; `read_url_content`: required the key measured live first) and bind them to the measured contract, since `check_args` already denies any other key set (`agy_guard.py:483-485`). Extra per-tool checks: `query` and the URL are non-empty strings with a byte bound (a parser limit chosen in the profile, not typed in source); no path-like or `file:` URL (a local-file read through a fetch tool); only `http` or `https`; no user-info and no loopback or private host (the same loopback exposure as part 1); and no `.secrets` text in either string. A fetch URL is also an exfiltration channel (query string and host name carry session text), so a size bound limits but does not remove it. Both are denied today twice: `UNGUARDED_TOOLS` (`agy_backend.py:249-256`, session deny list at `:1618`) and the `R2-denied-search_web` matrix case (`:266`); the tracked prompt template says "no web, URL, browser or subagent tools" (`agy_profiles.json:10`). `read_url_content` is not in `UNGUARDED_TOOLS`, so it is denied only by the guard's allowlist.

**(c) Effect on the live-matrix record**

| Change | Bound file hit | Effect |
|---|---|---|
| agy: remove a tool from `UNGUARDED_TOOLS`, add `TOOL_ARGS` rows | `agy_backend.py` and `hooks/agy_guard.py` are both in `MATRIX_FILES` (`agy_backend.py:139-142`); the `R2-denied-search_web` case id set changes with the tuple | The record's file hashes no longer match: rerun the matrix for every agy role. Source-verified. |
| agy: reword the prompt template or add a profile web switch | `agy_profiles.json` is bound as the worker's loaded profile (`agy_backend.py:1111`) | Same: rerun. Source-verified. |
| Codex: change a role's `web_search` or `hook_allowed_tools` in the tracked or local Codex config | `codex_backend.py` is bound, the config is bound as `config_sha256` of the test-runner config (`agy_backend._codex_binding`, `test_runner_config`) and enters `policy_sha256` | Changing roles in the file the agy test runner loads (here `.tmp/pm-state/codex.local.json`) changes the Codex binding and invalidates the record; a separate config copy for Codex workers does not. Source-verified for the binding; whether `policy_sha256` hashes role rows was not read (assumption). |
| Codex: no code change, only a copy for web roles | none | No matrix effect. |

Not run: no agy or Codex job, no web call by a worker, no sandbox command.
