# GPU execution

Design and estimates only; nothing here was measured (AGENTS.md section 8, R-033). No hardware is assumed: GPU ids, count, VRAM budget, CPU workers and concurrency are profile values (`runtime.*`). Timings come from FLOP counts at stated utilisation, per million images and per GPU, and must be replaced by measurements.

## Scheduling

- **One scheduler for one GPU or many.** A dynamic queue over shards (`runtime.shard_size`); one worker process per configured GPU pulls the next shard when it finishes, so a fast GPU is never idle while a slow one works. CPU stages (S0, S1, S5, S8) use a process pool sized to the CPU limit actually available (cgroup limit inside a pod).
- **Parallel stages.** Stages that do not depend on each other run at the same time: S2a, S2b and S2c on the same thumbnail batch; S3, S4 and S5 after S2; the concept tree from the start; agent review batches alongside the VLM queue.
- **Models per VRAM budget.** A worker loads every model that fits `runtime.vram_budget_gb` of its GPU; on a smaller GPU it runs them one after another and releases VRAM between them. The VLM runs on the user's backend or a cloud API (outside this repository); the client keeps up to `max_concurrency` requests in flight per backend and rotates its attempts over the endpoints in `base_urls`; its concurrency limit is tested against a loopback double, its speed-up is not measured ([S7](stages/S7-vlm.md)). The client holds no GPU and starts no server; a call is counted in the shared budget ledger before it is sent.
- **Resumable.** Stage state is idempotent per (stage, shard, config hash, model revision); an interrupted run resumes at the first unfinished shard and never recomputes a finished one.

## Implemented in T-008 (S2; unmeasured until the dev-GPU smoke)

The executor is `src/curation/gpu_pass/run.py` ([S2](stages/S2-gpu-pass.md) for the whole description). It is the one scheduler of this section: the parent resolves `runtime.gpus` (`auto` or ids), reads `nvidia-smi` through a parsed CSV, starts one **spawned** process per GPU (never fork: a CUDA context does not survive it, and Windows has only spawn), hands out shards through a queue and stops every process it started by handle on every path. Each worker sees one GPU through `CUDA_VISIBLE_DEVICES` and `CUDA_DEVICE_ORDER=PCI_BUS_ID`, so ids equal `nvidia-smi`'s. Keys: `runtime.{gpus,vram_budget_gb,retry_limit,vram_check.*}`, `gpu_pass.{compute,cpu_processes,decode_threads,prefetch_batches,shard_timeout_s,worker_stop_s}`.
- **Models first.** Before it reads a GPU or starts a worker, the parent makes sure every model's files exist (a given path, else the default folder, else a verified download when `model_store.download.enabled`, else a refusal that lists the files to upload; [model-storage](model-storage.md)). A pass with nothing left to do does not even look. Downloads are not GPU work and happen once in the parent, not once per worker.
- **Prepared inputs across model groups (T-RESOPT-GPU).** One VRAM group keeps the existing streaming prefetcher and does not allocate a shared shard buffer. With multiple groups, each worker reads thumbnail headers and estimates the shard's prepared float32 inputs plus concurrent preparation workspace before loading its first group. Required positive integer `gpu_pass.prepared_buffer_mb` sets the per-worker MiB bound (examples: 4096). An oversized shard is refused before pixel decode or model load, naming the shard, required and configured MiB; reduce the configured decode shard size or increase the bound before rerunning. There is no disk spill, row dropping or repeat-decode fallback. Once admitted, each readable thumbnail is decoded once and prepared once per distinct selected model; all groups reuse the arrays with their original chunk/batch cuts and classifier/detector order. Later group transitions need no decode/preparation refill. Loads remain sequential, unloading the previous group first. The buffer is scoped to one shard attempt and does not grow with dataset size; aggregate RAM scales with worker count. Its bound excludes Python/allocator metadata, compressed thumbnails, model/adapter batches and output tables. Resource bounds stay outside the GPU pass's semantic stage hash, preserving resume identity. CPU doubles cover the contract; GPU throughput is unmeasured.
- **Busy GPU.** With `runtime.vram_check.before`, the parent waits (`poll_s`, up to `wait_timeout_s`) until each device has at least `runtime.vram_budget_gb` free, otherwise `DeviceBusy`; it never switches to the CPU. `gpu_pass.compute: cpu` is the explicit CPU choice.
- **After the pass** (any outcome) `VramNotReturned` is raised when a device holds more than its baseline plus `runtime.vram_check.tolerance_mb`; the committed shards stay, the report carries both readings.
- **Hung or dead worker.** A worker that holds a shard longer than `gpu_pass.shard_timeout_s` is killed; a dead worker counts as a failed attempt of its shard; a pass whose workers are all gone ends with `GpuPassError` naming the unfinished shards, and a rerun resumes.
- **Tested** (`tests/gpu_pass`, labelled model doubles and a scripted `nvidia-smi` double, real spawned processes): normal end, crash and resume, kill after the timeout, a worker that ignores the stop message, a failed second start, two workers on one queue. **Not tested** (`not_run`, needs the install and the dev GPU): real CUDA contexts, the real `nvidia-smi`, the environment variables' effect on torch.

## VRAM discipline

1. Before a GPU job: record per-device used VRAM and the processes holding it (`nvidia-smi --query-gpu=index,memory.used,memory.total --format=csv` and `--query-compute-apps`). Another session's process means wait and recheck (standing rule S07), never kill.
2. During the job: sample peak VRAM per device; stay within `runtime.vram_budget_gb`.
3. After the job (also after failure, timeout or cancellation): stop every process you started, then confirm per-device VRAM is back at the step 1 baseline and no process of yours holds a GPU. A difference is a defect to report; clearing a cache is not proof.

## Estimates [P, unmeasured]

| Stage | Basis | Estimate per million images |
| --- | --- | --- |
| S0 and S1 | 40 to 80 ms per image including resize, hashes, thumbnail | 11 to 22 CPU-hours, divided by the workers running in parallel |
| S2 | FLOP / (989 TFLOPS x 35%) on one GPU, times 2 to 3 for reality | SigLIP 2 about 27 min, Qwen-2B about 58 min, Qwen-8B about 3.8 h per GPU at the ideal; divide by the GPUs |
| S3 | 2 x N x C x d | about 2.3e12 FLOP per thousand concepts at 1152-d: seconds |
| S4 | approximate kNN index build and query, 512-d | minutes per GPU (to measure) |
| S7 | 2.2e13 FLOP per request / (989 TFLOPS x 10 to 35%) | 17 to 60 GPU-hours per million requests |

S7 sensitivity: only clusters in the middle bands (`uncertain`, and `partial` for multi-keyword concepts) reach the VLM, a partial cluster costing up to one call per keyword under `per_keyword_calls` ([S7](stages/S7-vlm.md)); if 5%, 15% or 30% of a million clusters do, that is 50K, 150K or 450K requests (about 0.9 to 3, 2.6 to 9 or 8 to 27 GPU-hours). The middle-band shares (and the keyword count of partial clusters), the CPU workers and the storage throughput dominate the uncertainty. 989 TFLOPS is a dense BF16 peak used only to scale the estimate; the real GPU's figure replaces it.

## Bottlenecks and mitigations

Slow storage (parallel reads, node-local scratch, shard packing, [storage-backends](storage-backends.md)); CPU decode (JPEG `draft`, process per shard, GPU decode with DALI only for JPEG: [N046](note/N046-dali.md)); thumbnail disk (sequential shards, regenerate if short on space); GPU idle on data (DataLoader workers, several models per batch); Qwen embedding cost (start with 2B, cap image tokens); VLM throughput (FP8, small images, `max_tokens=1`, priority queue with a call budget); agent review throughput (subscription quota, batches, PM_POLICY section 1); `topk` (blocked fp16 matmul); environment conflicts (separate profiles, see [dependencies](dependencies-and-environments.md)). For several machines, Ray and an approximate index shared across them ([N048](note/N048-faiss-gpu.md), cuVS); nothing here was tested at that size.
