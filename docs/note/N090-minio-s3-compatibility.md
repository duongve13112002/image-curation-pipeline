# N090 MinIO S3 API compatibility page

- **Source:** https://docs.min.io/enterprise/aistor-object-store/reference/s3-api-compatibility.html
- **Class:** documented (documented, source-verified, experiment or assumption)
- **Verified by:** Research agent read the primary page; the PM did not re-read it (addressing style and size limits come from search excerpts and conflicting sources, so they are secondary)
- **Checked:** 2026-11-09
- **Used in:** storage backends

## What this project relies on

Supported: ListObjectsV2, CreateMultipartUpload, UploadPart, UploadPartCopy, CopyObject. AbortIncompleteMultipartUpload is not supported with PutBucketLifecycle. GetObject with Range is not addressed on the page. No rename, hardlink or symlink is mentioned. Path-style access works; virtual-host style needs MINIO_DOMAIN with wildcard DNS and certificate (secondary). Minimum multipart part 5 MiB (secondary); maximum object and part sizes conflict between sources (5 TiB or 50 TiB; 5 GiB or 5 TiB). Consistency model and request throttling defaults were not confirmed.

## Caveats

min.io/docs pages now redirect to the AIStor enterprise documentation, which may describe a different edition from the one deployed. Probe Range GET, multipart copy, listing pagination and read-after-write on the real build.
