# N092 code-server Helm chart

- **Source:** https://coder.com/docs/code-server/helm
- **Class:** documented (documented, source-verified, experiment or assumption)
- **Verified by:** Research agent read the primary page; the PM did not re-read it
- **Checked:** 2026-11-09
- **Used in:** deployment context

## What this project relies on

Community-maintained Helm chart. Persistence is enabled by default with 10Gi and accessMode ReadWriteOnce (not RWX); the security context is enabled with fsGroup 1000 and runAsUser 1000. code-server is MIT licensed (https://github.com/coder/code-server).

## Caveats

The user's VS Code product and chart are unknown (code-server is assumed); where the home directory is mounted is not clearly stated.
