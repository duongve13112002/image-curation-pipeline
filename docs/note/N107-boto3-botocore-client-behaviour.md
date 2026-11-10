# N107 boto3 and botocore 1.44.0: what the client reads from the machine and which settings the layer pins

- **Source:** the installed packages in the project `.venv` (boto3 1.44.0, botocore 1.44.0, s3transfer 0.19.3), read 2026-11-11: `botocore/configprovider.py` (lines 54 to 61, `BOTOCORE_DEFAUT_SESSION_VARIABLES`), `botocore/session.py` (the `session_vars` argument, lines 101 to 160), `botocore/args.py` (`ignore_configured_endpoint_urls`, `request_checksum_calculation`), `botocore/httpsession.py` (`certifi.where()` as the default CA bundle, lines 96 to 107); and the T-005a tests `tests/storage/test_storage_object.py` (decoy environment and home)
- **Class:** source-verified for the lines above; **experiment** for the decoy behaviour (the tests plant `AWS_*` variables, a `~/.aws` folder and a proxy variable and show none is used); retry and checksum behaviour was exercised against the `moto` test double only ([N109](N109-moto-threaded-server.md)), not a real store
- **Checked:** 2026-11-11
- **Used in:** src/curation/storage/object_store.py (`build_client`), docs/storage-backends.md (Object backend), requirements-cpu.txt

## What this project relies on

- **Default session variables read the machine.** In botocore 1.44.0 `profile` defaults to `(None, ['AWS_DEFAULT_PROFILE', 'AWS_PROFILE'], None, None)`, `config_file` to `(None, 'AWS_CONFIG_FILE', '~/.aws/config', None)`, and `credentials_file` likewise to `~/.aws/credentials`. A client built without care therefore reads those environment variables and home files.
- **`session_vars` override them.** `botocore.session.Session(session_vars={...})` updates the variable map (`session.py` line 159 to 160). The layer maps `profile` to `(None, None, None, None)` (no environment lookup, no default) and the two files to `os.devnull` with no environment name. A pinned profile name instead (`profile="default"`) fails with `ProfileNotFound` when the file is empty; the decoy test found this.
- **Explicit credentials** passed to `session.client(..., aws_access_key_id=..., aws_secret_access_key=..., aws_session_token=...)` make the credential chain (environment, shared files, container and instance metadata) unreachable for that client.
- **Client `Config` knobs the layer sets from the profile or fixes:** `retries={"total_max_attempts": 1}` (the layer retries itself), `connect_timeout`, `read_timeout`, `max_pool_connections` (the larger of `read.parallel_reads` and `write.parallel_writes`), `proxies={}`, `ignore_configured_endpoint_urls=True`, `use_dualstack_endpoint=False`, `use_fips_endpoint=False`, `s3={"addressing_style": ...}`, `request_checksum_calculation="when_required"`, `response_checksum_validation="when_required"` (several S3-compatible stores reject trailing checksums; the state file's sha256 is the integrity check).
- **TLS trust:** with `verify=True` botocore's HTTP session uses the CA bundle that `certifi.where()` returns (`httpsession.py`), **not the operating system store**. `verify=<path>` uses a project-supplied bundle; `verify=False` disables checks.
- **Transfers:** `boto3.s3.transfer.TransferConfig(use_threads=False, ...)` keeps `s3transfer` from starting its own threads, so the layer's pools bound all parallelism.

## Not verified

Behaviour against a real S3-compatible store (vendor differences in multipart, `Range`, listing and checksum handling); the effect of `request_checksum_calculation` on stores other than the test double; whether an instance-metadata endpoint is contacted by a client with explicit credentials (not expected; not measured).
