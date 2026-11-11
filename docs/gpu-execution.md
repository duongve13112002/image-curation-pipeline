# GPU execution

Design and estimates only; nothing here was measured (AGENTS.md section 8, R-033). No hardware is assumed: GPU ids, count, VRAM budget, CPU workers and concurrency are profile values (`runtime.*`). Timings come from FLOP counts at stated utilisation, per million images and per GPU, and must be replaced by measurements.

## Scheduling

- **One scheduler for one GPU or many.** A dynamic queue over shards (`runtime.shard_size`); one worker process per configured GPU pulls the next shard when it finishes, so a fast GPU is never idle while a slow one works. CPU stages (S0, S1, S5, S8) use a process pool sized to the CPU limit actually available (cgroup limit inside a pod).
- **Parallel stages.** Stages that do not depend on each other run at the same time: S2a, S2b and S2c on the same thumbnail batch; S3, S4 and S5 after S2; the concept tree from the start; agent review batches alongside the VLM queue.
- **Models per VRAM budget.** A worker loads every model that fits `runtime.vram_budget_gb` of its GPU; on a smaller GPU it runs them one after another and releases VRAM between them. The VLM runs on the user's backend or a cloud API (outside this repository); the client keeps up to `max_concurrency` requests in flight per backend and rotates its attempts over the endpoints in `base_urls`; its concurrency limit is tested against a loopback double, its speed-up is not measured ([S7](stages/S7-vlm.md)). The client holds no GPU and starts no server; a call is counted in the shared budget ledger before it is sent.
- **Resumable.** Stage state is idempotent per (stage, shard, config hash, model revision); an interrupted run resumes at the first unfinished shard and never recomputes a finished one.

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
