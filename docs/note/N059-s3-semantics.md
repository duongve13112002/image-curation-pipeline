# N059 Amazon S3 consistency, atomicity, listing, copy and multipart

- **Source:** https://docs.aws.amazon.com/AmazonS3/latest/userguide/Welcome.html
- **Class:** documented (documented, source-verified, experiment or assumption)
- **Verified by:** Research agent read the primary page; the PM did not re-read it (also API_ListObjectsV2, API_CopyObject, qfacts and mpuoverview pages)
- **Checked:** 2026-11-09
- **Used in:** storage backends

## What this project relies on

Strong read-after-write consistency for PUT and DELETE in all regions and LIST reflects new objects; updates to a single key are atomic but there is no atomic update across keys; with concurrent PUTs the latest timestamp wins. ListObjectsV2 returns up to 1,000 keys per page with continuation tokens. CopyObject copies up to 5 GB in one call, larger objects need UploadPartCopy. Multipart upload: parts of 5 MiB to 5 GiB, at most 10,000 parts, the object appears only after CompleteMultipartUpload, advised for objects of 100 MB or more. No rename, hardlink or symlink operation appears in the S3 documentation (an absence, so an inference).

## Caveats

Maximum object size is 50 TB on one page and 48.8 TiB on another; unresolved.
