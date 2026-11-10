# N082 Amazon S3 Inventory

- **Source:** https://docs.aws.amazon.com/AmazonS3/latest/userguide/storage-inventory.html
- **Class:** documented (documented, source-verified, experiment or assumption)
- **Verified by:** Research agent read the primary page; the PM did not re-read it
- **Checked:** 2026-11-09
- **Used in:** storage backends (input listing)

## What this project relies on

Reports in CSV, ORC or Parquet, daily or weekly; it does not use List and does not affect the request rate; the first report can take up to 48 hours; it is eventually consistent.

## Caveats

Needs the bucket owner to enable it; a user-made manifest is the alternative.
