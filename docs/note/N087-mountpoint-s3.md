# N087 Mountpoint for Amazon S3 semantics

- **Source:** https://github.com/awslabs/mountpoint-s3/blob/main/doc/SEMANTICS.md
- **Class:** documented (documented, source-verified, experiment or assumption)
- **Verified by:** Research agent read the primary page; the PM did not re-read it (also https://docs.aws.amazon.com/AmazonS3/latest/userguide/mountpoint.html)
- **Checked:** 2026-11-09
- **Used in:** storage backends

## What this project relies on

Rename renames the object immediately and directory rename is unsupported; hard and symbolic links are unsupported; writes must be sequential from offset 0 or appended at the end and a write after seeking elsewhere fails; lockf is unsupported; strong read-after-write for new objects; Linux only.

## Caveats

A mounted bucket is not a POSIX file system for views, journals or random writes.
