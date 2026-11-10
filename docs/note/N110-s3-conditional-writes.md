# N110 S3 conditional writes (`If-None-Match`, `If-Match`)

- **Source:** <https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes.html> (read 2026-11-11)
- **Class:** documented (AWS S3; S3-compatible vendors were not read)
- **Checked:** 2026-11-11
- **Used in:** docs/storage-backends.md (two writers, open item); not used by the code

## What the page says

- Conditional writes add the HTTP `If-None-Match` or `If-Match` header to a write. Requests must be signed with AWS Signature Version 4.
- `If-None-Match` expects `*` and fails when an object with the key exists; it applies to `PutObject`, `CompleteMultipartUpload` and `CopyObject`. With no existing object the write returns `200 OK`; otherwise `412 Precondition Failed`. "If multiple conditional writes or copies occur for the same object name, the first write operation to finish succeeds. Amazon S3 then fails subsequent writes with a `412 Precondition Failed` response." A concurrent delete can give `409 Conflict`.
- `If-Match` takes an ETag and applies to the same three operations; a mismatch gives `412`, a missing object `404`.
- Conditional writes do not consider in-progress multipart uploads. The page recommends a lifecycle rule with `AbortIncompleteMultipartUpload` to bound the cost of incomplete uploads.

## Consequence for the layer

The state file is written by a plain atomic PUT (last write wins). A conditional put could make the second writer notice an existing state file, a follow-up recorded as an open item in [storage-backends](../storage-backends.md#two-writers-of-one-shard-decision-92); it is not built. Support by the user's store (MinIO edition and version unknown) is not verified, and posix has no equivalent without locks.
