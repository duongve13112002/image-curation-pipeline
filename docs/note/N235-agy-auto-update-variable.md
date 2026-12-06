# N235: Antigravity CLI (`agy`) auto-update opt-out variable

Checked 2026-12-06 by the PM (decision 753).

- **Documented:** the official troubleshooting page says to opt out of auto-updates by setting `AGY_CLI_DISABLE_AUTO_UPDATE` to `true` ("export AGY_CLI_DISABLE_AUTO_UPDATE=true"); the Windows install folder is `%LOCALAPPDATA%\agy\bin`. Source: https://antigravity.google/docs/cli/troubleshooting/ (section on the updater lock).
- **Reported with logs (not yet measured here):** issue #1046 of `google-antigravity/antigravity-cli` shows that `AGY_CLI_DISABLE_AUTO_UPDATE=1` does NOT disable the updater (`auto_updater.go:305] Spawned background update process`), while `=true` logs `Auto-update disabled via environment variable AGY_CLI_DISABLE_AUTO_UPDATE`; a comment reproduces it on 1.5.20. Source: https://github.com/google-antigravity/antigravity-cli/issues/1046 (open, labelled bug).
- **Observed on this machine (consistent with the issue):** with the user variable set to `1`, agy replaced 1.5.24 with 1.5.25 twice on 2026-12-06 (22:31:18 and 23:12:33; at 23:12 the matrix configs also filtered the variable out).
- **Consequence:** every launch environment must carry the exact value `true` (the user variable and the PM's worker launches); `agy.env_allow` passes the name through. Measurement planned: the ninth matrix run hashes `agy.EXE` after each step with the value `true`.
