# N058 Amazon S3 request rates and parallelism

- **Source:** https://docs.aws.amazon.com/AmazonS3/latest/userguide/optimizing-performance.html
- **Class:** documented (documented, source-verified, experiment or assumption)
- **Verified by:** Research agent read the primary page; the PM did not re-read it (also https://docs.aws.amazon.com/AmazonS3/latest/userguide/optimizing-performance-guidelines.html)
- **Checked:** 2026-11-09
- **Used in:** storage backends

## What this project relies on

At least 3,500 PUT/COPY/POST/DELETE or 5,500 GET/HEAD requests per second per partitioned prefix; no limit on the number of prefixes; 503 Slow Down can occur while S3 scales. No limit on connections; parallel byte-range GETs with the Range header are recommended.

## Caveats

AWS S3 only: limits of S3-compatible vendors (MinIO, Ceph, R2) and S3 Express were not read. No official advice to pack small files was found; that is common practice.
