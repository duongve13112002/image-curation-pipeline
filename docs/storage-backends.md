# Storage backends and I/O speed

Requirement R-025 (decision 15): the pipeline must work fast on a local SSD, on S3-compatible object storage and on Kubernetes PVC volumes. **Design decision 60; nothing here was measured.** Facts come from notes N058, N059, N082 to N088 and are tagged; the rest is the PM's design. Configuration: the `storage` block of [configs/curation.example.yaml](../configs/curation.example.yaml).

## Principles

1. **Read each original once.** S0 and S1 read the raw images once and pack thumbnails into large sequential tar shards ([N045](note/N045-webdataset.md)); every later stage reads shards, Parquet and fp16 embedding files, never millions of small objects [P].
2. **Two capability classes behind one layer.** `posix` (local SSD, NFS or PVC mount) and `object` (S3-compatible). Capabilities are **probed at start** and recorded in the run (`registry/storage/<run id>/<process id>.json`, one file per process, schema `storage_probe.v1`): `posix` probes `atomic_replace`, `append` and `random_write`; `object` probes `range_get`, `multipart_copy`, `list_v2`, `read_after_write` and `server_side_copy`. A probe the profile switches off (`storage.object.probes.<name>: false`) is recorded as `not_probed`; a stage that needs a missing or unprobed capability stops with its name and the backend (`CapabilityError`) instead of falling back silently. `server_side_copy` has no profile switch. The commit protocol needs `atomic_replace` (posix) or `read_after_write` (object).
3. **Node-local scratch.** `storage.scratch` on local NVMe or an `emptyDir` ([N084](note/N084-k8s-emptydir.md)) holds the hot working set: the thumbnail shards being read and the embedding shards loaded into GPU memory. Scratch is lost when a Pod leaves its node, so every result is committed to the durable store before the stage is marked done.
4. **Commit by manifest on object stores.** S3 updates a single key atomically but has no atomic update across keys ([N059](note/N059-s3-semantics.md)); a multi-file result is therefore written data first and a state file last (the "manifest object": keys, sizes, sha256), and readers trust only keys listed in it. This is the PM's design; common in table formats but not an official S3 recommendation ([N088](note/N088-manifest-commit-practice.md)). On `posix` every file, the state file included, is written to a temporary name and renamed. Details, two writers and the interface: sections below.
5. **The pipeline creates no views.** It writes the manifest only; the separate apply script ([execution](execution.md#apply-script-separate-decision-66-67)) copies, moves or quarantines files. On a POSIX volume a move is a rename; across volumes and on object storage it is copy then delete, using server-side copy where the store offers it (one call up to 5 GB; S3 has no rename, [N059](note/N059-s3-semantics.md)). Hardlinks and symlinks are not used.
6. **Do not LIST every key serially.** Take the input list from an inventory (S3 Inventory: CSV, ORC or Parquet, daily or weekly, first report up to 48 hours, [N082](note/N082-s3-inventory.md)) or a user manifest; or list the folder prefixes in parallel (1,000 keys per page, [N059](note/N059-s3-semantics.md)).
7. **Parallelism and key layout.** AWS documents at least 5,500 GET/HEAD and 3,500 write requests per second per prefix, no connection limit, and recommends parallel byte-range GETs ([N058](note/N058-s3-performance.md)); spread output keys over prefixes (by shard id) and back off on 503 Slow Down. S3-compatible vendors may differ (not read).
8. **Shard size.** `write.shard_target_mb` is fitted by the storage benchmark. Multipart upload is advised for objects of 100 MB or more; parts of 5 MiB to 5 GiB, at most 10,000 parts ([N059](note/N059-s3-semantics.md)).
9. **Embeddings.** fp16 Arrow shards (about 2.3 GB at 1152-d up to 8.2 GB at 4096-d per million images) are read sequentially into GPU memory once; no memory mapping over object storage. Copy the shard to scratch, then load.
10. **Tables.** Parquet is read with `pyarrow` or DuckDB directly from object storage (partial reads supported, [N086](note/N086-pyarrow-duckdb-s3.md)); read-ahead defaults are not documented, so they are measured.
11. **Caching.** Local caches (`filecache`, `blockcache`, `simplecache` of fsspec, [N085](note/N085-fsspec-s3fs-caching.md)) are options; block sizes are not documented, so measure.

## PVC notes

Access modes ([N083](note/N083-k8s-pvc-access-modes.md)): ReadWriteOnce is one node (several Pods on it), ReadOnlyMany is many nodes read-only, ReadWriteMany is many nodes read-write, ReadWriteOncePod is one Pod. Many workers reading the raw images need ReadOnlyMany or ReadWriteMany; per-worker scratch is node-local (`emptyDir`) or ReadWriteOnce. Whether a mode is available depends on the CSI driver, and network-volume speed is backend-specific (inference), so the benchmark below runs on the real cluster. Access modes do not enforce write protection after mounting, so the raw data is also protected by never writing under `raw/` in code.

## Deployment: MinIO, RWX PVC, VS Code pod, GPU Jobs

Decisions 17 to 22 (user): object storage is MinIO; a ReadWriteMany PVC is mounted in the pod that runs VS Code; raw images and durable results live on MinIO and the PVC is scratch; GPU work runs as separate Kubernetes Jobs with GPUs that mount the same PVC; the user built the environment and the agent's task is to make the pipeline not bottleneck on the PVC or on MinIO; code is edited in the VS Code dev environment and the user deploys it to the cluster, a server or another local machine. Overlay: [configs/overlays/k8s-minio-pvc.example.yaml](../configs/overlays/k8s-minio-pvc.example.yaml).

| Part | Role | Notes |
| --- | --- | --- |
| VS Code pod | edit code, inspect results (DuckDB over S3, files on the PVC) | assumed GPU-less [A]; code-server defaults to an RWO volume ([N092](note/N092-code-server-helm.md)), the user's differs |
| GPU Jobs | S2, S7 workers, concept tree | mount the RWX PVC; call MinIO; one image of the code for all `deployment.where` values |
| MinIO | raw images (read only) and durable results (shards, Parquet, manifests, views) | edition and version unknown; the community repository was archived on 2026-04-25 ([N089](note/N089-minio-repository-status.md)) |
| RWX PVC | shared scratch, control files, logs, hand-off between pods | backend unknown; if NFS-backed it has close-to-open consistency and weaker coherence between clients ([N091](note/N091-nfs-close-to-open.md)) |

The agent writes code, profiles and example manifests; it never runs `kubectl` or creates Jobs; the user's environment (a web VS Code connected to the storage) is set up by the user (decision 57). Profiles and scripts are location-agnostic: no path, endpoint or credential in code; credentials arrive as files or environment variables chosen by the deployment, and the profile holds only their names (decision 59).

## Bottleneck map (R-027)

| Where | Risk | Response in the design | How it is measured |
| --- | --- | --- | --- |
| MinIO throughput and concurrency | Request throttling defaults and per-drive limits are not confirmed ([N090](note/N090-minio-s3-compatibility.md)); AWS per-prefix rates do not apply to MinIO [A] | Large shards; many parallel range reads; keys spread by shard id; retries with backoff and a 503 counter | MB/s and error rate against the number of readers |
| RWX PVC | Metadata cost of many small files; weak coherence between clients if NFS-backed ([N091](note/N091-nfs-close-to-open.md)); network volume speed is backend-specific (inference) | One writer per file; large files only; no shared hot path unless measured; optional node-local tier above it (`scratch.tier`) | Same benchmark on the PVC, with and without parallel pods |
| CPU of the GPU pods | Decode is CPU-bound; a pod with few CPU requests starves its GPUs | `runtime.cpu_workers` follows the pod's CPU limit (cgroup); decode pool separate from GPU feeding; GPU decode later for JPEG | images/s per CPU, GPU utilisation |
| Pod and node network | Egress and node NIC limits are unknown | Thumbnails and shards replace repeated original reads; measure sustained MB/s per pod | iperf-like read test to MinIO |
| Listing every key | Serial LIST is slow (1,000 keys per page, [N059](note/N059-s3-semantics.md)) | Inventory or manifest, or parallel prefix listing | LIST rate |
| Memory limits | `emptyDir` with medium Memory counts against container memory ([N084](note/N084-k8s-emptydir.md)); page cache | Disk-backed scratch by default | pod memory metrics |
| GPU starvation | The GPU waits on reads | Prefetch at least `read.prefetch_shards` shards; overlap read, decode and compute | GPU utilisation, queue depth |
| Many pods writing one prefix or directory | Contention and listing cost | Output keys and directories spread by shard id | latency of commits |
| Unknown MinIO build | Archived community repository; Range GET and multipart copy are not covered by the compatibility page | Probes at start (`object.probes`): Range GET, multipart copy, ListObjectsV2 pagination, read-after-write | probe report |

Benchmark matrix (T-002b, run by the user): {MinIO direct, PVC direct, node-local scratch} x {1, 8, 32, 128 readers} x {large shard, small file}; the result fills the `fit_from_bench` values and decides the scratch tier.

## Bandwidth arithmetic (derived)

Time is total bytes divided by sustained read throughput. The raw-image size is not known yet.

| Raw size | at 0.2 GB/s | at 1 GB/s | at 5 GB/s |
| --- | --- | --- | --- |
| 1 TB | 83 min | 17 min | 3 min |
| 5 TB | 7 h | 83 min | 17 min |
| 10 TB | 14 h | 2.8 h | 33 min |

Decode is also CPU-bound, so the slower of the two limits S0 and S1 ([gpu-execution](gpu-execution.md)).

## Storage benchmark (T-002b)

On the real backend, measure with 1, 8, 32 and 128 parallel readers: sequential read MB/s of large files, small-file read rate, LIST rate, write and commit latency, and the first byte latency. Results set `read.parallel_reads`, `read.prefetch_shards`, `read.range_read_mb`, `write.shard_target_mb` and the choice between scratch caching and direct reads. Until then these are `fit_from_bench` sentinels, refused for a real run.

## Layout, state file and commit (T-005a, built)

Everything below `data_root` (a folder or `s3://bucket/prefix`) is a `/`-separated key; the same rules hold on Linux and Windows (`curation.storage.keys`): at most 1,024 bytes per key and 255 per component, none of `\ : < > " | ? *` or a control character, no trailing dot or space, no Windows device name (`CON`, `NUL`, `COM1`, ... with or without an extension), no two keys that differ only by case, and a full local path of at most 259 characters on Windows. A shard id is derived with `shard_id_for(*parts)` (32 hex digits); an original `relative_path` is never used as a key.

| Key | Content |
| --- | --- |
| `shards/<shard>/<stage>/<attempt>/<name>` (`key_prefix_spread: shard_id`) or `shards/<stage>/<shard>/<attempt>/<name>` (`none`) | data files of one attempt; `<attempt>` is 32 random hex digits, unique per `ShardWriter` |
| `registry/state/<stage>/<shard>.json` | the state file (`storage_state.v1`; `v2` adds `hash_parts` for `decode`, `gpu_pass` and `concept_scores`, [contracts](../contracts/README.md#commit-protocol)) written last; a shard kept under `runtime.adopt_stale_config` keeps its state file unchanged |
| `registry/storage/<run id>/<process id>.json` | capability probe record and counters of one process of the run (`storage_probe.v1`; `<process id>` is 32 random hex digits per `Storage.open`, so processes of one run never write the same key; the record also names `scratch_tier`, the TLS mode `disabled` / `certifi` / `ca_bundle` and the process id) |
| `registry/probes/<run id>/<process id>/...` | probe scratch objects of that process, deleted when the probe ends, also when a probe is interrupted (each process cleans only its own prefix). **A process that is killed during the probe cannot clean up** and leaves its prefix: a few bytes on posix, up to about 10 MiB on object (the `multipart_copy` source and copy are 5 MiB + 1 byte each). Nothing reads them and nothing removes them automatically (the smaller change; a sweep of old prefixes was not built). Operator action: delete `registry/probes/` objects older than a day, or add a bucket lifecycle rule for that prefix |
| `registry/clock/<32 hex>` | a marker written and deleted by `store.store_time()` to read the store's own clock; the sweep removes one that a killed process left once it is older than `orphan_min_age_s` |

**Commit.** A writer writes every data file under its own attempt directory (each file atomically: temporary name and `os.replace` on `posix`, staged file and one upload on `object`), checks that each file is present with the size it wrote, then writes the state file as one atomic replace or PUT. Until that write, a reader sees the previous result (or none); after it, the new one. A reader and the resume check trust only listed keys. No lock, lock file or in-process state takes part.

**Resume.** `resume_check` is done when `runtime.resume` is true, the state file parses, its `stage_hash` and `input_digest` equal the caller's, and every listed file exists with the listed size (one parallel size check per file on the read pool). **A size check does not detect a corruption that keeps the size.** `verify_shard` re-reads every listed file and compares size and sha256; run it on demand: an audit, an experiment, before a shard leaves the store (the apply script), after a copy, or when a store is suspected of silent corruption. It is not part of the resume path, so it costs nothing per start.

### Two writers of one shard (decision 92)

Two processes may run the same stage on the same shard (a restarted Pod while the old one lives; two nodes with overlapping work lists). The layer's contract:

**Guaranteed**

- Every writer writes only below its own attempt directory, so two writers never write the same data key.
- The state file is written last, as one atomic single-key replace (posix) or PUT (object), so a reader never sees a partial state file.
- The final state file is exactly one writer's complete file list: the one whose state write came last, never a mix of two lists.
- Every file that list names exists with its recorded size and sha256 unless something outside the layer removed it (then the resume check reports `file_missing` or `size_mismatch`, and the shard is redone).
- A writer killed after its data files and before its state file leaves the previous result (or none) and leaves orphans only below its own attempt directory.

**Not guaranteed**

- Which writer wins. The later state write wins; for same-input work the two results are equivalent, but their bytes and attempt ids differ.
- That the work is not duplicated: both writers may run in full.
- That the loser's files disappear at once. `sweep_orphans` removes them after `storage.write.orphan_min_age_s`; correctness never depends on the sweep.
- Durable directory entries on Windows and on NFS (see the durability limits below).
- Order against a **stale writer**: a writer that started with an older `stage_hash` (an older profile) and finishes last overwrites the state file of a newer one. A later resume check then reads a `stage_hash_mismatch` and redoes the shard: this costs work, never a mixed or corrupt result.

**Open item (follow-up, not built).** A conditional put (S3 `If-None-Match: *` on create and `If-Match: <etag>` on replace) would let the second writer detect that a state file already exists. It is documented by AWS (<https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes.html>, [N110](note/N110-s3-conditional-writes.md)) but S3-compatible stores differ, and the posix backend has no equivalent without locks; the layer does not use it. If duplicated work becomes costly, a conditional put would be added behind a probed capability.

### Orphan sweep

`sweep_orphans(stage, shard)` deletes only (a) files below `<shard dir>/<32 hex attempt id>/` of an attempt that the committed state file does not name, and (b) `registry/state/<stage>/<shard>.json.<32 hex>.tmp` temporaries. It never follows a link (the posix backend does not list links, junctions included), never touches anything outside the data root or an input root, leaves a foreign file beside the attempt directories alone, and does nothing when the state file is unreadable. Emptied attempt directories are removed.

**What it will not remove** (each rule is a test in `tests/storage/test_storage_sweep.py`):

- **The attempt the state file names at the moment of deletion.** The state is read before the listing and read again immediately before each attempt's removal; a named attempt is skipped (a writer that committed during the sweep keeps its files).
- **An attempt still progressing.** An attempt is aged as a whole by its newest file; it is kept as young while that file is younger than `storage.write.orphan_min_age_s`.
- **The previous result while a reader may still read it.** An unnamed attempt may be a result that was just replaced, so it also ages from the state file's own modification time (the replace is the moment it was superseded), not from its files' old times.
- **A young state temporary.**

**The clock is the store's.** "Now" is read from the store itself (`store.store_time()` writes a marker, reads its modification time and deletes it; on posix that is the file system's clock, on object the server's `Last-Modified`), never from the machine that runs the sweep, so a node whose clock is hours ahead cannot make live files look old.

**What `orphan_min_age_s` must exceed.** The longest gap between two files landing in one attempt (a slow upload or a slow producer, up to the last file and the state write that commits) **and** the longest time a reader may keep reading a result after a newer state file replaced it. The layer holds no heartbeat for a writer, so a gap longer than the age is a configuration error, not a detected one. **Check it from evidence:** every process's run record carries `counters.commit.max_gap_ms`, the longest gap (milliseconds, that process's monotonic clock) between two landed files of one attempt and between the last file and the state write; set `orphan_min_age_s` well above the largest value over the runs (the longest read of a superseded result is the caller's and is not measured). A process that is killed writes no final record, so its values are lost (the record written at open has no counters yet). Correctness never depends on the sweep: a mistaken removal costs a redo through the resume check (`file_missing`), but the rules above exist so that it does not happen in normal operation.

### Durability limits

Data files are flushed (`fsync`) before their rename. The directory entry is flushed on Linux, and every directory the layer creates is flushed into its parent (proven by the next CI run; `not_run` on Windows, where it is not possible); **on Windows and on NFS the layer cannot make the rename itself durable** ([N111](note/N111-os-replace-fsync-flock.md)), so after a power loss the state file may be missing even though it was acknowledged: the shard is then redone. A reader still never sees a partial result.

### Scratch (node-local cache)

`storage.scratch` is a size-limited cache of verified copies (name = key, size and sha256) on the node's disk, evicted least-recently-used (`evict: lru`, by modification time, files in use are never evicted). Everything it knows is in files of its own folder; no in-process state decides anything.

- **Claims.** A fill is claimed with an exclusively created claim file holding a random token. **Progress, not mere life, keeps a claim:** every `claim_stale_s / 3` a timer looks at the part file's modification time and refreshes the claim only if the part file was written since the last look (a fill writes it per block and touches it after every checksum chunk, `mark_progress`), and only while the claim still holds the owner's token. A waiter looks every `claim_poll_s`. A claim not refreshed for `claim_stale_s` belongs to a dead **or stalled** owner: the taker renames it away, checks that the token is the one it read and that the claim is still stale, and otherwise gives it back. The owner removes only a claim that still holds its own token. **An owner whose claim was taken notices before it publishes** (it re-reads the token) **and publishes with an exclusive hard link**, so it never replaces the new owner's result (`scratch.claims_lost` counts it); a takeover costs at most one repeated download. A slow fill that keeps progressing is never taken over. **`claim_stale_s` must be at least twice the longest time between two writes of a fill**: one ranged read of `read.range_read_mb` with its retries and backoff (`object.timeouts.read_s` times `request_retries.max + 1` plus the backoff), and one checksum chunk. A smaller value makes every owner look stalled and the fills repeat. Ages come from the scratch folder's own clock (a touched file), not the local one.
- **Leases.** A lease holds an advisory lock (`flock` on Linux, delete sharing on Windows) while a file is in use.
- **Quota.** `max_gb` counts cache entries, partial fills and staged uploads, all by real size (`os.stat` of each file, since Windows keeps a directory entry stale while a file is open for writing). A staged upload reserves each growth step before writing it, checks the total afterwards (another process may have reserved at the same moment) and rolls the step back when the limit is passed (the admission is optimistic: a concurrent scan, from another thread or process, can see the total above the limit between a reservation and its rollback by at most the growth step of every staged writer in flight, or the whole size of every cache fill in flight, and only until that rollback; no byte is written above the limit, because a step is written only after its check passed, and the same transient can make a neighbour evict one unheld entry too many or refuse once, which a cache accepts); then `QuotaError` names the key `storage.scratch.max_gb` and splits the bytes into cache entries and fills or uploads still running.
- **Leftovers of dead processes.** A `.part` file not written for `claim_stale_s` and a `.stage` file that is also not held open are reclaimed and counted (`scratch.dead_reclaimed`) before a quota error is raised. **A staged upload is held open (and flocked on Linux) from its creation until it is discarded, through the whole upload with its retries and backoff**, so a live upload is never reclaimed; a killed process's handle ends with it. A `<name>.stale-<hex>` copy that a killed taker left is removed after `claim_stale_s` (`scratch.taker_leftovers_removed`).
- **Paths.** On Windows a scratch or staging path that could pass 259 characters is refused when the cache is built (`StorageConfigError`).

**Scratch claims and leases are a one-node cache mechanism. No durable result and no shard ownership depends on them**, and they are never shared as a lock between nodes: with `tier: pvc_rwx` (a folder shared between nodes) `one_writer_per_file` must be true ([N091](note/N091-nfs-close-to-open.md): weak coherence between clients).

## Interface

Import from `curation.storage`; a stage never imports `boto3`, never calls `os.replace` and never builds a scratch path. Settings come from the profile only: `StorageSettings.from_config(config)` validates the `storage` block and `runtime.resume` (a missing key, a sentinel, a wrong type or an out-of-range value raises `StorageConfigError` naming the key; the block of the backend that is not selected is not read).

| Call | Arguments | Returns / effect | Errors |
| --- | --- | --- | --- |
| `Storage.open(settings, project_root, run_id)` | validated settings, project root, run id (one path component) | builds the backend, probes it under this process's own prefix, stores this process's probe record; the backend is closed again when probing or the record write fails; `store.process_id` names the process | `StorageConfigError` (settings, paths, key file, an environment that would redirect the client), `StorageKeyError`, `StorageError` (a probe could not clean up or the record could not be written) |
| `Storage.close(run_id=None)` | optional run id | stores the final record with counters, stops pools and the client | |
| `store.capabilities`, `store.require(name)` | capability name | the record; `require` stops unless `supported` | `CapabilityError` (name, backend, status `unsupported` / `not_probed` / `unknown`) |
| `store.shard_writer(stage, shard, stage_hash, input_digest)` | stage name, shard id, config hash, digest of the inputs | `ShardWriter`, a context manager: `write_bytes`, `write_parquet`, `write_arrow`, `open(name)`; leaving the block commits; `.result` is the committed `ShardState` | `CommitError` (a file is missing or has another size: nothing became visible), `CapabilityError`, `StorageKeyError` |
| `store.read_state(stage, shard)` | | `ShardState` or `None` | `StateFileError` for a malformed file or one larger than the size cap (checked before it is read) |
| `store.resume_check(stage, shard, stage_hash, input_digest)` | | `ResumeVerdict(done, reason, state)`; reasons: `done`, `resume_disabled`, `no_state_file`, `invalid_state_file: ...`, `stage_hash_mismatch`, `input_digest_mismatch`, `file_missing: <key>`, `size_mismatch: <key>` | |
| `store.verify_shard(state)` | a `ShardState` | `VerifyReport(ok, problems)` after re-hashing every file | |
| `store.sweep_orphans(stage, shard)` | | `SweepReport(deleted, kept_young, skipped_reason)`; rules above; no `now` argument | `StateFileError` is reported as `skipped_reason`, not raised |
| `store.store_time()` | | the store's own clock in seconds (marker written, read, deleted) | `StorageError` |
| `store.read_listed(state, key)` | a listed key | whole file, checked against size and sha256 | `NotListedError`, `StorageError` |
| `store.open_listed(state, key)` | a listed key | a seekable read-only file: a verified scratch copy (`read.cache: scratch`) or ranged reads (`direct`); close by leaving the block | `NotListedError`, `QuotaError`, `CapabilityError` (`range_get` on object), `ObjectNotFound`, `StorageError` (a listed file is gone or its size differs) |
| `store.open_parquet(state, key)`, `store.read_arrow(state, key)`, `store.read_table(state, key)` | a listed key | `pyarrow.parquet.ParquetFile` (context manager), an Arrow IPC table, or a table of either format (`read_table` decides by the first bytes: `PAR1` Parquet, `ARROW1` Arrow IPC file) | as `open_listed`; `read_table` raises `StorageError` naming both formats and the bytes found for any other file or a body the table library cannot decode. **The guard against silent corruption is not the table library:** flipped bytes inside a Parquet or Arrow body can still decode without an error. The real guard is the size and sha256 check of the state file's entry, which `open_listed` makes before it hands out a file (a verified scratch copy under `read.cache: scratch`, the checksum pass of `_download`) and `read_listed` and `verify_shard` repeat; under `read.cache: direct` the ranged reads are not hashed, so `verify_shard` is what re-checks them |
| `store.prefetch(items, load)` | items, a loader | yields results in order with `read.prefetch_shards` loads in flight; on an early exit or a failed load it waits for the running loads and closes the results nobody received | the loader's |
| `store.map_reads(fn, items)`, `store.map_writes(fn, items)` | | results in order on the bounded read / write pool (`parallel_reads`, `parallel_writes`); on a failure it cancels what has not started, **waits for what is running**, and raises the failure of the lowest input index; a map called from a task of the same pool runs inline (no deadlock) | the first failure |
| `store.list_pages(prefix="", *, shallow=False)` | a prefix of the data root | pages of `ObjectInfo` in full-key order; `shallow` lists one folder level (`Page.items` and `Page.prefixes`) | `StorageKeyError` |
| `store.stat(key)`, `store.delete(key)`, `store.remove_empty_dir(key)`, `store.open_writer(key)`, `store.local_root()` | a data-root key | size and time or `None`; delete (a missing key is fine); remove an empty folder (a no-op on object); a sink for one file outside any shard (run-level tables; T-007a: guarded like `delete`); the data root as a `Path` on posix, `None` on object | `StorageKeyError` (a bad key; for `delete`, `remove_empty_dir` and `open_writer` also a key whose first component is `registry` or `shards` in any case spelling (`Registry`, `SHARDS`: a case-folding file system reaches the same folder), and on posix a key that resolves through a link or junction into either; these are the layer's. The refusal is stricter than needed on a case-sensitive file system or an object store, where `Registry/x` is another path: kept on purpose, because the data root's file system is not known to the layer). **Known limit (T-007a):** `Storage.backend` is a public attribute and the backend's own `open_writer` and `delete` have no such guard (the layer's writers use them); a caller that reaches for `store.backend` is outside the layer's contract and is not stopped. The attribute is not hidden or renamed here |
| `store.input_view(location)` | a path or `s3://` URI of an input root | read-only view: `read`, `read_range`, `stat`, `list_pages(prefix, *, shallow)`, `open_reader` (no write, delete or copy call exists); input-name rules below | `StorageConfigError`, `StorageKeyError` |
| `store.shard_target_bytes` | | `write.shard_target_mb` in bytes; a stage packs shards to this size | |

**A stage must:** derive shard ids with `shard_id_for`; pass a `stage_hash` that changes with its configuration and model revision and an `input_digest` of its inputs; write every result through `shard_writer`; read results only through the state file's list; call `resume_check` before work and skip only on `done`; call `sweep_orphans` after a commit when it wants the space back; read inputs through `input_view`; stop on `CapabilityError` and report its text. **A stage must not:** pick a backend or branch on its name; write a file outside `shard_writer` and `open_writer` (which is for run-level tables); trust a file the state file does not list; delete or rewrite a committed attempt; write under an input root; rely on scratch for anything durable; catch `StorageError` to fall back to another way of storing.

### Listing order and input names (T-005c)

**One order on every backend:** the UTF-8 bytes of the full key (what an object store returns; the posix walk sorts each directory by `name/` for a folder and `name` for a file, so `a.txt` comes before `a/x`). The object listing is never re-sorted; the posix walk is iterative and streamed, and holds in memory one entry list per directory on the path from the root to the directory being read (the sum of their entry counts, not the whole tree and not only the widest directory). A page holds at most 1,000 entries on both backends. **A listing is not a snapshot:** each posix directory is read once, so an entry created after its directory was read is missed and no key repeats; on Linux a file removed meanwhile is skipped, on Windows it may still be listed (directory data is cached); on an object store a key added behind the cursor is missed and one ahead is seen. A stage that needs a fixed set lists once and persists the cut (the shard ids do that). A **shallow** listing (`shallow=True`) returns the objects directly below the prefix and the sub-folder prefixes (`/`-terminated); listing each prefix in the order of the entries reproduces the full order, so a caller can split a listing by prefix and run the parts in parallel. An object listing drops keys ending in `/` (console folder markers) and counts them in `object.list_folder_markers_skipped`; directory buckets (S3 Express) promise no order and are outside this guarantee ([N115](note/N115-object-listing-order-and-multipart-date.md)).

**Input names (read-only views only; the data root keeps the portable rules for every write):** every key must be non-empty, valid UTF-8 text, without NUL, not absolute, with no empty, `.` or `..` component, and (posix) must resolve under the root after links are resolved. Beyond that the view accepts what its backend holds: on an **object store** any key up to 1,024 bytes (no component limit); on **Linux** any name the file system holds (`:`, `?`, `\`, a trailing dot or space, a device name, 255 bytes); on **Windows** a local input root keeps the portability rules because Windows would open a different file or a device under such a name (`a:b` is an alternate data stream of `a`, `a.` is `a`, `CON` is a device), and each refusal names its reason. **Known limit:** a name that is not valid UTF-8 (undecodable bytes on Linux) is listed but refused by `read` and `stat` ("not valid UTF-8 text"), because a Parquet manifest cannot hold it; a stage records it instead of dropping it, and a byte-preserving form is a later design task. A downstream consumer that copies a `relative_path` onto Windows must validate it itself (the apply script).

**Reads during a replace:** on Windows a read of a file that another process is replacing with `os.replace` can fail for an instant with `PermissionError`; `PosixBackend.read` and `read_range` retry it with the profile's `storage.posix.replace_retries` (bounded, counted as `posix.read.retries` and `posix.read.retries_exhausted`). An input root's backend does not retry (the layer never replaces an input file). On Linux the retry is off. **Known limit:** on Windows the retry cannot tell a replace in progress from a `PermissionError` that is not one (a file locked by another program, an access-control denial), so a data-root read that is denied for such a reason waits the full retry bound (`max` retries with the doubling backoff) before the error reaches the caller; no code change was made (the delay is bounded by profile values and every retry is counted).

Not built here (later tasks): the stages, the curate command, the apply script (copy, move, quarantine) and the storage benchmark that fits the `fit_from_bench` values.

## Object backend

`boto3` with an explicit key file and no machine configuration. The client is built from `isolated_session()`: **every entry of botocore's session-variable table** (37 in botocore 1.44.0: profile, region, retry mode and attempts, defaults mode, certificate bundle, metadata-service settings, endpoint and checksum settings, and the rest) is rewritten so that it has no environment name and no config-file name, the shared config and credentials files are the null device, and the data loader searches only botocore's and boto3's own `data` folders (no `~/.aws/models`, no `AWS_DATA_PATH`). Two settings stay explicit literals in the client configuration: the retry mode `standard` with `total_max_attempts: 1` (the layer's own loop does the retrying; the number of attempts is a profile value) and `defaults_mode: legacy`; both are safety-bound, not deployment choices. An `SSLKEYLOGFILE` in the environment is **refused** with a `StorageConfigError`, because botocore would otherwise write the session's TLS keys to that file; `REQUESTS_CA_BUNDLE` and `AWS_CA_BUNDLE` are not read because `verify` is always given explicitly. A decoy test plants a home folder, a model folder, every variable of the table and the proxy and endpoint overrides and shows that none is used. Requests go to `storage.object.endpoint_url` only. Retries are the layer's own bounded loop (`request_retries.max`, doubling backoff from `backoff_s`; statuses 408, 429, 500, 502, 503 and 504 and connection errors), counted in the run record with a separate 503 counter. Timeouts are `timeouts.connect_s` and `read_s`. Uploads use one `put_object` below `multipart.threshold_mb` and multipart above it with `multipart.part_mb` parts (at least 5 MiB). Trailing request and response checksums are set to `when_required` (several S3-compatible stores reject them); the sha256 in the state file is the integrity check.

**Key file.** The profile names a file (under `.secrets/`, decision 59); the code reads it only at run time and never logs it. No earlier document defined its format, so T-005a proposes (PM decision pending review) a UTF-8 JSON object: `{"access_key_id": "...", "secret_access_key": "...", "session_token": "..."}`; `session_token` is optional, unknown fields are refused, errors never echo content. Tests use owned dummy files under a temporary folder.

**TLS.** `tls.verify: true` with `ca_bundle: null` trusts the bundle shipped with botocore (certifi), **not the operating system store**; a private CA goes into `ca_bundle` (a file path). `verify: false` disables verification and should be used only on a closed test network. The mode in force is written to every run record (`tls`: `disabled`, `certifi` or `ca_bundle`).

**Lifecycle rule.** An interrupted multipart upload leaves parts that cost storage until aborted; the layer aborts its own uploads on failure, but a killed process cannot. Configure the bucket to abort incomplete multipart uploads after some days (an S3 lifecycle rule; the layer cannot set it).

## Running against a real store (not_run so far)

Every object-store test of the default suite uses `moto` in a loopback server, a **test double** of S3 (never a real store); the NFS, PVC and real S3-compatible paths are `not_run` until the user runs the real-store check. It commits a shard, resumes it, verifies it, lets a second writer replace it, sweeps the first attempt's orphans and deletes everything it wrote (keys under its own random stage name only). With a `ready` profile whose `storage` block selects the store (for `object`: `backend: object`, an `s3://bucket/prefix` `data_root`, endpoint, region, URL style, and a key file under `.secrets/` in the format above), run from the repository root:

```
CURATION_REAL_STORE_PROFILE=<profile.yaml> <project .venv python> -B tools/agent-workflow/test_slot.py -- <project .venv python> -m pytest tests/storage/test_real_store.py -q
```

On PowerShell set `$env:CURATION_REAL_STORE_PROFILE = '<profile.yaml>'` first. Without the variable the test is skipped as `not_run`. The module was dry-run once on a posix folder profile (1 passed); that is not evidence for a real store. Report the output, plus the store's vendor and version, so the PM can record it.

## Not verified

Rate limits of S3-compatible vendors and S3 Express; WebDataset S3 usage beyond the README's pipe statement; default block sizes of s3fs and read-ahead of pyarrow; any official statement on PVC performance; whether the user's store is AWS S3 or another vendor. The user's MinIO edition and version, the PVC backend (NFS, CephFS or other), raw size and file count, and the CPU and memory limits of the GPU pods. Open questions: question 11 in [tasks/STATUS.md](../tasks/STATUS.md).
