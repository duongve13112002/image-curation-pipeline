# Gitleaks 8.30.1 release

Source: https://github.com/gitleaks/gitleaks/releases/tag/v8.30.1. Class: source-verified by the PM on 2026-11-15; release files and checksums reported in the task brief.

| File | Bytes | SHA-256 |
| --- | ---: | --- |
| `gitleaks_8.30.1_windows_x64.zip` | 8,438,883 | `d29144deff3a68aa93ced33dddf84b7fdc26070add4aa0f4513094c8332afc4e` |
| `gitleaks_8.30.1_linux_x64.tar.gz` | 8,230,402 | `551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb` |
| `gitleaks_8.30.1_checksums.txt` | 999 | Not supplied |

The PM reports both archive hashes match the release checksums. The extracted Windows binary SHA-256 is `17157e2ee8b76fc8b1d8bee607a250e34b8a8023c8bc81822d4b5ee4d78fcb7c`, and its `version` prints `8.30.1`; the Linux binary has not been extracted or pinned.

The PM-captured `gitleaks git --help` says `--log-opts string` supplies git log options; `--redact` redacts secrets from logs and stdout; `--report-format string` supports JSON; and `--report-path string` selects the report file. Help also states configuration can come from environment variables or the target's `.gitleaks.toml`, so a built-in-rules-only invocation must account for those sources.

Captured help quotes: `--config ... order of precedence: 1. --config/-c 2. env var GITLEAKS_CONFIG 3. env var GITLEAKS_CONFIG_TOML with the file content 4. (target path)/.gitleaks.toml`; `If none of the four options are used, then gitleaks will use the default config`. It also says `--gitleaks-ignore-path string   path to .gitleaksignore file or folder containing one`, `--ignore-gitleaks-allow   ignore gitleaks:allow comments`, and `--report-format string   output format (json, csv, junit, sarif, template)`.

**Experiment (PM, 2026-11-15, gitleaks 8.30.1):** with the seven reviewed fingerprints in a file supplied to `--gitleaks-ignore-path`, `gitleaks git --log-opts=--all --redact --report-format json ... --ignore-gitleaks-allow .` exited 0 and wrote `[]`. An empty ignore directory yielded exit 1 and seven findings. Comment lines beginning `#` were accepted.
