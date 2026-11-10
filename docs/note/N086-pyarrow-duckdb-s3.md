# N086 pyarrow S3FileSystem and DuckDB httpfs

- **Source:** https://arrow.apache.org/docs/python/filesystems.html
- **Class:** documented (documented, source-verified, experiment or assumption)
- **Verified by:** Research agent read the primary page; the PM did not re-read it (also https://duckdb.org/docs/2.0/core_extensions/httpfs/s3api.html)
- **Checked:** 2026-11-09
- **Used in:** storage backends (tables)

## What this project relies on

pyarrow S3FileSystem takes a region and an endpoint override, and `pq.read_table('s3://...')` works. DuckDB httpfs reads `read_parquet('s3://bucket/*.parquet')`, supports partial reading from S3, uses `CREATE SECRET (TYPE s3)` and `ENDPOINT` and `URL_STYLE` for S3-compatible stores.

## Caveats

Read-ahead and range-cache defaults are not stated; the DuckDB page was read in the 2.0 documentation because the current path redirected.
