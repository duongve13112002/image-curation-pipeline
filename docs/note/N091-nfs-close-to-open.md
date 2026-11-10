# N091 nfs(5): close-to-open consistency

- **Source:** https://man7.org/linux/man-pages/man5/nfs.5.html
- **Class:** documented (documented, source-verified, experiment or assumption)
- **Verified by:** Research agent read the primary page; the PM did not re-read it
- **Checked:** 2026-11-09
- **Used in:** storage backends (RWX PVC)

## What this project relies on

NFS uses close-to-open (CTO) cache consistency: a client writes back on close and revalidates on open; `nocto` disables it. 'NFS settles for weaker cache coherence that satisfies the requirements of most file sharing types.' `noac` gives attribute coherence among clients.

## Caveats

Applies only if the RWX volume is NFS-backed; the real backend (NFS, CephFS or another driver) is unknown.
