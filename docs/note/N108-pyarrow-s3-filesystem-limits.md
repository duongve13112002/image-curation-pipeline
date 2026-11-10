# N108 pyarrow 26.0.1: Parquet and Arrow over file-like objects; why `S3FileSystem` is not the object backend

- **Source:** the installed pyarrow 26.0.1 docstring of `pyarrow.fs.S3FileSystem` (read 2026-11-11 with `.tmp/T-005a/pa_probe2.py`), and the T-005a tests `tests/storage/test_storage_tables.py`
- **Class:** documented (the installed docstring) for the S3FileSystem statements; **experiment** for the Parquet and Arrow round trips and the ranged read of one column
- **Checked:** 2026-11-11
- **Used in:** src/curation/storage/tables.py, docs/storage-backends.md (principle 10 and Object backend), requirements-cpu.txt

## What this project relies on

- **Credential lookup:** the docstring says that when neither `access_key` nor `secret_key` nor `role_arn` is given, `S3FileSystem` tries, in order, the `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` and `AWS_SESSION_TOKEN` environment variables, configuration files such as `~/.aws/credentials` and `~/.aws/config`, and the EC2 instance metadata service. The constructor in 26.0.1 has no argument that switches that lookup off; it has `anonymous`, `role_arn`, `proxy_options`, `request_timeout`, `connect_timeout`, `retry_strategy` (default `AwsStandardS3RetryStrategy(max_attempts=3)`), `tls_ca_file_path`, `force_virtual_addressing`, `background_writes` and others. The layer must never take credentials or settings from the machine, and its retries are counted by the layer, so `S3FileSystem` is **not used** for object I/O (PM decision on the T-005a answers: boto3 for the store, pyarrow for tables).
- **Tables over file-likes:** `pyarrow.parquet.ParquetFile` and `pyarrow.ipc` read from any seekable binary file object, so the layer hands them a scratch copy or a `RangeReader` (ranged GETs with read-ahead). The test reads one column of one row group of a large file and fetches under half of the bytes.
- **Writing:** `pyarrow.parquet.write_table` and an IPC writer write into the layer's atomic writer (a staged file that is committed or discarded); an encoder error raises `pyarrow.ArrowException`, which the layer treats as a failed attempt (nothing is committed).

## Not verified

The read-ahead and block-size defaults of `S3FileSystem` (not read); its multipart behaviour against S3-compatible stores; Parquet read performance over real object storage (the storage benchmark, T-002b, measures it).
