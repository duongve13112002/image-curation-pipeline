# N045 WebDataset

- **Source:** https://github.com/webdataset/webdataset
- **Class:** documented (documented, source-verified, experiment or assumption)
- **Verified by:** Research agent read the primary page; the PM did not re-read it
- **Checked:** 2026-11-09
- **Used in:** S1 thumbnail shards

## What this project relies on

BSD-3; sequential tar shards in which files sharing a basename form one sample. The README says it reads from local disk or from any pipe, so cloud object stores can be reached (example: HTTPS through curl into tar), with purely sequential reads.

## Caveats

S3-specific usage was not confirmed (the documentation site returned 404).
