# Documentation index

| Document | Content | Status |
| --- | --- | --- |
| [architecture.md](architecture.md) | Principles, flow, outcomes, cost model | proposal, not yet implemented |
| [execution.md](execution.md) | Run modes, shards, stage hash, resume, agent-review hand-off, apply script | design |
| [run-guide.md](run-guide.md) | `python -m curation <mode>` commands in order, the server profile overlay, VRAM check, resume, expected outputs, agent review hand-off | implemented (T-013a); apply script: T-013b |
| [stages/README.md](stages/README.md) | One document per stage with inputs, outputs, methods, failure modes, experiments | proposal |
| [storage-backends.md](storage-backends.md) | SSD, S3-compatible object storage and PVC: layer, commit, views, benchmark | design proposal, nothing measured |
| [gpu-execution.md](gpu-execution.md) | Multi-GPU scheduling and cost estimates | estimates only |
| [model-storage.md](model-storage.md) | Where models, thumbnails, embeddings and tables live | proposal |
| [dependencies-and-environments.md](dependencies-and-environments.md) | Environment profiles and version facts | facts verified, no lockfile |
| [dev-machine.md](dev-machine.md) | Small-VRAM dev machine, 2-bit Qwen3.5-4B test VLM, VRAM before and after | smoke only |
| [test-plan.md](test-plan.md) | CPU and GPU test plan | plan |
| [rules/PLATFORM_GPU_RULES.md](rules/PLATFORM_GPU_RULES.md) | Binding detail of AGENTS.md sections 4, 6, 7, 8 | binding |
| [rules/VLM_VERIFIER_RULES.md](rules/VLM_VERIFIER_RULES.md) | Binding rules for S7, verifier prompts and calibration | binding |
| [implementation-notes.md](implementation-notes.md) | Decisions, deviations, assumptions, risks | maintained |
| [note/README.md](note/README.md) | Index of research notes with verification class | maintained |
| [agents/README.md](agents/README.md) | How agents work here, setup, quota, focus rules | maintained |
| [agents/research.md](agents/research.md) | Research behind the agent setup | maintained |

Language rule: everything is English except verbatim multilingual data (AGENTS.md section 1). The Vietnamese opening prompt lives outside the repository (`../user-prompts/session-start.vi.md`).
