# N088 Commit by manifest on object stores (common practice)

- **Source:** https://hadoop.apache.org/docs/r3.4.1/hadoop-mapreduce-client/hadoop-mapreduce-client-core/manifest_committer_protocol.html
- **Class:** assumption (documented, source-verified, experiment or assumption)
- **Verified by:** Secondary source or search snippet only; no primary page read
- **Checked:** 2026-11-09
- **Used in:** storage backends (commit)

## What this project relies on

Hadoop's manifest committer notes that S3 offers an atomic way to create a file, the PUT; table formats such as Delta and Iceberg commit through a log or metadata pointer; `_SUCCESS` is a Hadoop and Spark convention.

## Caveats

No official S3 or Parquet recommendation of a commit pattern was found. The manifest-last protocol in docs/storage-backends.md is the PM's design.
