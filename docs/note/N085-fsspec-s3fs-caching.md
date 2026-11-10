# N085 fsspec caching and s3fs

- **Source:** https://filesystem-spec.readthedocs.io/en/latest/features.html
- **Class:** documented (documented, source-verified, experiment or assumption)
- **Verified by:** Research agent read the primary page; the PM did not re-read it (also https://s3fs.readthedocs.io/en/latest/)
- **Checked:** 2026-11-09
- **Used in:** storage backends

## What this project relies on

fsspec caching file systems: filecache (a real local file), blockcache (block-wise download, needs sparse-file support), simplecache (thread and process safe, for static targets). s3fs implements only binary read and write modes with blocked caching.

## Caveats

Default block sizes are not stated; measure.
