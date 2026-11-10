# Storage backends and I/O speed

Requirement R-025 (decision 15): the pipeline must work fast on a local SSD, on S3-compatible object storage and on Kubernetes PVC volumes. **Design decision 60; nothing here was measured.** Facts come from notes N058, N059, N082 to N088 and are tagged; the rest is the PM's design. Configuration: the `storage` block of [configs/curation.example.yaml](../configs/curation.example.yaml).

## Principles

1. **Read each original once.** S0 and S1 read the raw images once and pack thumbnails into large sequential tar shards ([N045](note/N045-webdataset.md)); every later stage reads shards, Parquet and fp16 embedding files, never millions of small objects [P].
2. **Two capability classes behind one layer.** `posix` (local SSD, NFS or PVC mount) and `object` (S3-compatible). Capabilities (rename, append, random write, server-side copy) are **probed at start** and recorded in the run; a stage that needs a missing capability stops with a clear message instead of falling back silently.
3. **Node-local scratch.** `storage.scratch` on local NVMe or an `emptyDir` ([N084](note/N084-k8s-emptydir.md)) holds the hot working set: the thumbnail shards being read and the embedding shards loaded into GPU memory. Scratch is lost when a Pod leaves its node, so every result is committed to the durable store before the stage is marked done.
4. **Commit by manifest on object stores.** S3 updates a single key atomically but has no atomic update across keys ([N059](note/N059-s3-semantics.md)); a multi-file result is therefore written data first and a manifest object last (keys, sizes, checksums), and readers trust only keys listed in a manifest. This is the PM's design; common in table formats but not an official S3 recommendation ([N088](note/N088-manifest-commit-practice.md)). On `posix` use a temporary file and rename.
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

## Not verified

Rate limits of S3-compatible vendors and S3 Express; WebDataset S3 usage beyond the README's pipe statement; default block sizes of s3fs and read-ahead of pyarrow; any official statement on PVC performance; whether the user's store is AWS S3 or another vendor. The user's MinIO edition and version, the PVC backend (NFS, CephFS or other), raw size and file count, and the CPU and memory limits of the GPU pods. Open questions: question 11 in [tasks/STATUS.md](../tasks/STATUS.md).
