# N084 Kubernetes emptyDir and local ephemeral storage

- **Source:** https://kubernetes.io/docs/concepts/storage/volumes/
- **Class:** documented (documented, source-verified, experiment or assumption)
- **Verified by:** Research agent read the primary page; the PM did not re-read it (also https://kubernetes.io/docs/concepts/storage/ephemeral-volumes/)
- **Checked:** 2026-11-09
- **Used in:** storage backends (scratch)

## What this project relies on

An emptyDir is created when a Pod is assigned to a node and its data is deleted permanently when the Pod leaves the node; it survives container crashes; the default medium is node storage; medium Memory is tmpfs counted against container memory; `sizeLimit` is drawn from node ephemeral storage.

## Caveats

Pages were truncated when read.
