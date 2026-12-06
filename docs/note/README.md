# Research notes index

Purpose: one note per external reference or research finding, so an agent can cite a claim and see how far it was verified. Usage: before using an external number, API behaviour or threshold, find its note here; if none exists, research it from the primary source and add one in the same change (AGENTS.md sections 2 and 3, requirement R-008). Update this index on every note change: purpose, usage, verification status.

Classes: **source-verified** = a PM or agent read the primary source itself and recorded the exact figure; **documented** = a research agent read the primary page and the PM did not re-read it; **experiment** = measured in this repository; **assumption** = secondary source, search snippet or proposal. A `documented` number is a lead, not evidence, until a task re-reads the source.

Counts (recounted 2026-11-12 from the 131 rows below; a note with several classes counts under each): assumption 14, documented 92, source-verified 17, experiment 22. Rows with exactly one class: assumption 9, documented 87, source-verified 11, experiment 11. Notes added after this recount (N155 to N162 among them) are not in these numbers.

| ID | Note | Class | Used in |
| --- | --- | --- | --- |
| N229 | [T-021P DiffusionDB and DALL·E 3 pilot source cards](N229-t021p-pilot-dataset-cards.md) (renumbered from a duplicate N218) | documented (PM card observations), experiment (archive metadata) | T-021P dataset planning |
| N205 | [Codex hook input schemas: PostModelRequest keys, rust-v0.169.0 versus rust-v0.171.0](N205-codex-hook-model-request-schema.md) | source-verified (generated schemas of both tags; `TokenUsage` types through a summarising fetch) | `codex_guard.py` PostModelRequest shape and types, `codex_hook_probe.py` (T-CDXHOOK, decisions 60, 403) |
| N204 | [Oxford-IIIT Pet (`timm/oxford-iiit-pet`): revision, shard hashes, counts, breed names, licence](N204-oxford-iiit-pet-download.md) | documented (card), experiment (hashes, counts) | large E2E test sources (T-E2ELARGE, decisions 362, 363) |
| N203 | [Oxford Flowers 102 (`nkirschi/oxford-flowers`): revision, shard hashes, counts, numeric labels, licence](N203-oxford-flowers102-download.md) | documented (card), experiment (hashes, counts) | large E2E test sources (T-E2ELARGE, decisions 362, 363) |
| N202 | [Food-101 validation split (`ethz/food101`): revision, shard hashes, counts, labels, licence](N202-food101-validation-download.md) | documented (card), experiment (hashes, counts) | large E2E test sources (T-E2ELARGE, decisions 362, 363) |
| N201 | [PASCAL VOC2012 trainval archive: URL, redirect, size, SHA-256, extraction](N201-voc2012-trainval-download.md) | experiment | T-CANDEXT VOC run (decisions 162, 222, 261, 351) |
| N200 | [Anthropic Messages request for the aesthetic judge (system, text, image, text)](N200-anthropic-judge-request.md) | source-verified (installed adapter), documented (N127, N172, N198), assumption (image downscale) | T-QJCLOUD (cloud judge route) |
| N199 | [AADB test set: third-party mirror, official label file, layout](N199-aadb-mirror-and-official-labels.md) | source-verified (Hub API, `AADBinfo.mat` layout), documented (terms), assumption (paper score definition) | T-AESAADB (mirror label: not checked against the official file) |
| N198 | [Several images in one VLM request: Anthropic, OpenAI-style chat, Gemini, llama-server b12329](N198-multi-image-requests.md) | source-verified (Anthropic page lines, adapters), documented (OpenAI, Gemini, llama-server summaries), assumption (Gemini limits for `generateContent`) | T-CTXGEN design, `src/curation/vlm/adapters/*.py` |
| N197 | [OS file locks: Win32 LockFileEx and _locking, flock(2), Python msvcrt and fcntl](N197-os-file-lock-semantics.md) | source-verified, experiment | T-AESTHETIC run and ledger locks |
| N196 | [Qwen-Image-Bench judge script contract](N196-qwen-image-bench-judge-contract.md) | documented | T-AESTHETIC candidate 5 (Q-Judger client) |
| N195 | [Public aesthetic heads on SigLIP and SigLIP 2](N195-siglip-aesthetic-heads.md) | documented | T-AESTHETIC candidate 1 |
| N194 | [Q-Align / OneAlign aesthetic scorer](N194-q-align-one-align.md) | documented | T-AESTHETIC leak reference |
| N193 | [Q-Judger (Qwen/Qwen-Image-Bench) 27B T2I judge](N193-q-judger-qwen-image-bench.md) | documented | T-AESTHETIC candidate 5 |
| N192 | [AADB aesthetics and attributes database](N192-aadb-dataset.md) | documented | T-AESTHETIC small set |
| N191 | [AVA aesthetic dataset: routes, sizes, hash, split](N191-ava-dataset.md) | documented | T-AESTHETIC anchor |
| N190 | [PARA personalized aesthetics dataset](N190-para-dataset.md) | documented | T-AESTHETIC audit set |
| N189 | [TAD66K aesthetic dataset: routes, sizes, hashes, terms](N189-tad66k-dataset.md) | documented | T-AESTHETIC test set |
| N188 | [Prepared-input ownership and accounting (T-RESOPT-GPU)](N188-prepared-input-buffer.md) | source-verified, documented | S2 shared prepared buffer (`gpu_pass.prepared_buffer_mb`) |
| N185 | [OpenAI-style chat completion `usage` (OpenAI, llama-server, vLLM)](N185-openai-style-usage.md) | documented (OpenAI, llama-server), assumption (vLLM) | `src/curation/vlm/adapters/openai_compatible.py`, answer store usage columns |
| N184 | [Gitleaks 8.30.1 release](N184-gitleaks-8-30-1.md) | source-verified (PM) | CI visibility window |
| N000 | [Origin of this repository's pipeline design](N000-proposal-provenance.md) | assumption | all stages |
| N001 | [Institutional Books: Visual Elements (arXiv 2608.18957)](N001-institutional-books-ve.md) | source-verified | S1, S2b, S4 |
| N002 | [SSCD: self-supervised descriptor for copy detection (CVPR 2022)](N002-sscd.md) | documented (crops: see N179) | S2b, S4 |
| N003 | [SemDeDup (arXiv 2303.09540)](N003-semdedup.md) | documented | S4 (explicitly not used to merge) |
| N004 | [Z-Image technical report (arXiv 2511.22699)](N004-z-image.md) | documented | S1, S4, S5 |
| N005 | [Qwen-Image technical report (arXiv 2508.02324)](N005-qwen-image.md) | documented | S1, S5 |
| N006 | [HunyuanImage 3.0 technical report (arXiv 2509.23951)](N006-hunyuanimage-3.md) | documented | S1, S4, S5 |
| N007 | [Seedream 3.0 technical report (arXiv 2504.11346)](N007-seedream-3.md) | documented | S5 |
| N008 | [SigLIP 2 (arXiv 2502.14786) and transformers documentation](N008-siglip2.md) | documented | S2a, S3 |
| N009 | [Meta CLIP 2 (arXiv 2507.22062)](N009-meta-clip-2.md) | documented | S2a |
| N010 | [Qwen3-VL-Embedding (arXiv 2601.04720)](N010-qwen3-vl-embedding.md) | documented | S2a, S3 |
| N011 | [Perception Encoder (arXiv 2504.13181)](N011-perception-encoder.md) | documented | S2a candidate, AIGC probe |
| N012 | [jina-clip-v2 model card](N012-jina-clip-v2.md) | documented | S2a candidate (not planned) |
| N013 | [DINOv3 repository](N013-dinov3.md) | documented | S4 candidate, AIGC probe |
| N014 | [Qwen3.8-27B model card and Hugging Face API record](N014-qwen3-8-27b.md) | source-verified | background only: the repository names no production VLM (decision 52) |
| N015 | [Qwen3.8-Flash-Next model card](N015-qwen3-8-flash-next.md) | documented | background only: the repository names no production VLM (decision 52) |
| N016 | [vLLM 0.33.0 requirements on PyPI](N016-vllm-torch-pin.md) | source-verified | background only: the repository names no production VLM (decision 52) |
| N017 | [vLLM SamplingParams and V1 guide](N017-vllm-sampling-params.md) | documented | background only: the repository names no production VLM (decision 52) |
| N018 | [vLLM recipe for Qwen3.5](N018-vllm-qwen35-recipe.md) | documented | background only: the repository names no production VLM (decision 52) |
| N019 | [VQAScore (arXiv 2404.01291, ECCV 2024)](N019-vqascore.md) | documented | S7 |
| N020 | [POPE: object hallucination in vision-language models (arXiv 2305.10355)](N020-pope.md) | documented | S7 calibration |
| N021 | [SAM 3 repository](N021-sam3.md) | documented | S7 optional |
| N022 | [OWLv2 (arXiv 2306.09683)](N022-owlv2.md) | documented | S7 fallback detector |
| N023 | [pyiqa / IQA-PyTorch benchmark tables](N023-pyiqa.md) | documented | S2c, S5 |
| N024 | [Q-ReAlign repository](N024-q-realign.md) | documented | S2c optional |
| N025 | [LAION improved-aesthetic-predictor](N025-laion-aesthetic-predictor.md) | documented | S2c optional |
| N026 | [aesthetic-predictor-v2.5](N026-aesthetic-predictor-v2-5.md) | documented | rejected default |
| N027 | [Audit of the LAION-Aesthetics Predictor (arXiv 2601.09896)](N027-laion-aesthetics-audit.md) | documented | S5 aesthetic default off |
| N028 | [DataComp (arXiv 2304.14108)](N028-datacomp.md) | documented | S5 size flags |
| N029 | [COYO-700M repository](N029-coyo-700m.md) | documented | S5 size flags |
| N030 | [LAION-5B (arXiv 2210.08402) and blog](N030-laion-5b.md) | documented | S5 |
| N031 | [UnsafeBench (arXiv 2405.03486)](N031-unsafebench.md) | documented | S2c, S5 |
| N032 | [NSFW classifiers on art (arXiv 2409.17156)](N032-art-nsfw-study.md) | documented | S5 |
| N033 | [LAION CLIP-based NSFW detector](N033-laion-clip-nsfw.md) | documented | S2c optional |
| N034 | [Freepik nsfw_image_detector](N034-freepik-nsfw.md) | documented | S2c, S5 |
| N035 | [NudeNet v3](N035-nudenet.md) | documented | S2c, S5 |
| N036 | [ShieldGemma-2-4b-it](N036-shieldgemma-2.md) | documented | S5 optional |
| N037 | [Watermark-Detection-SigLIP2 model card](N037-watermark-detection-siglip2.md) | documented | S2c baseline |
| N038 | [qwertyforce/watermark_detection](N038-qwertyforce-watermark.md) | documented | S2c baseline |
| N039 | [PaddleOCR 3.x](N039-paddleocr.md) | documented | S2c |
| N040 | [How well do open AIGI detectors work out of the box (arXiv 2602.07814)](N040-aigc-benchmark-2602-07814.md) | documented | S5 |
| N041 | [FOX (arXiv 2611.04111)](N041-fox.md) | documented | S5 (not usable yet) |
| N042 | [Simplicity Prevails (arXiv 2602.01738)](N042-simplicity-prevails.md) | documented | S5 AIGC probe |
| N043 | [HEDGE (arXiv 2604.03555)](N043-hedge.md) | documented | S5 reference |
| N044 | [NVIDIA NeMo Curator image pipeline](N044-nemo-curator.md) | documented | architecture reference |
| N045 | [WebDataset](N045-webdataset.md) | documented | S1 thumbnail shards |
| N046 | [NVIDIA DALI](N046-dali.md) | documented | Phase 3 decode |
| N047 | [Lance format](N047-lance.md) | assumption | Phase 3 storage option |
| N048 | [FAISS on the GPU (wiki)](N048-faiss-gpu.md) | documented | S4 |
| N049 | [Open VLM alternatives (Hugging Face model cards)](N049-vlm-alternatives.md) | documented | S7 bake-off, G teacher panel |
| N050 | [Pillow image-decoding behaviour](N050-pillow-limits.md) | documented | S0, S1 |
| N051 | [Community Forensics detector](N051-community-forensics.md) | documented | S5 optional |
| N052 | [Hugging Face AIGC detectors (Organika, umm-maybe)](N052-aigc-hf-detectors.md) | documented | rejected |
| N053 | [Generation metadata in image files](N053-ai-generation-metadata.md) | assumption | S1 `ai_meta_flag` |
| N054 | [T-MARS (arXiv 2307.03132)](N054-t-mars.md) | assumption | S2c text detection |
| N055 | [llama.cpp server README (llama-server)](N055-llama-cpp-server.md) | source-verified | dev machine S7 backend |
| N056 | [unsloth/Qwen3.5-4B-GGUF file list](N056-unsloth-qwen3-5-4b-gguf.md) | source-verified | dev machine S7 test model |
| N057 | [vLLM OpenAI-compatible server and multimodal inputs](N057-vllm-openai-server.md) | source-verified | S7 client protocol |
| N058 | [Amazon S3 request rates and parallelism](N058-s3-performance.md) | documented | storage backends |
| N059 | [Amazon S3 consistency, atomicity, listing, copy and multipart](N059-s3-semantics.md) | documented | storage backends |
| N082 | [Amazon S3 Inventory](N082-s3-inventory.md) | documented | storage backends (input listing) |
| N083 | [Kubernetes PersistentVolumes access modes](N083-k8s-pvc-access-modes.md) | documented | storage backends |
| N084 | [Kubernetes emptyDir and local ephemeral storage](N084-k8s-emptydir.md) | documented | storage backends (scratch) |
| N085 | [fsspec caching and s3fs](N085-fsspec-s3fs-caching.md) | documented | storage backends |
| N086 | [pyarrow S3FileSystem and DuckDB httpfs](N086-pyarrow-duckdb-s3.md) | documented | storage backends (tables) |
| N087 | [Mountpoint for Amazon S3 semantics](N087-mountpoint-s3.md) | documented | storage backends |
| N088 | [Commit by manifest on object stores (common practice)](N088-manifest-commit-practice.md) | assumption | storage backends (commit) |
| N089 | [MinIO repository status and licence](N089-minio-repository-status.md) | documented | storage backends (risk) |
| N090 | [MinIO S3 API compatibility page](N090-minio-s3-compatibility.md) | documented | storage backends |
| N091 | [nfs(5): close-to-open consistency](N091-nfs-close-to-open.md) | documented | storage backends (RWX PVC) |
| N092 | [code-server Helm chart](N092-code-server-helm.md) | documented | deployment context |
| N060 | [Claude Code memory (CLAUDE.md)](N060-claude-code-memory.md) | documented | docs/agents/research.md |
| N061 | [Claude Code subagents](N061-claude-code-sub-agents.md) | documented | docs/agents/research.md |
| N062 | [Claude Code hooks](N062-claude-code-hooks.md) | documented | docs/agents/research.md |
| N063 | [Claude Code settings and permissions](N063-claude-code-settings-permissions.md) | documented | docs/agents/research.md |
| N064 | [Claude Code headless mode and CLI reference](N064-claude-code-headless.md) | documented | tools/agent-workflow/cli_worker.py |
| N065 | [Claude Code skills](N065-claude-code-skills.md) | documented | .agents/skills |
| N066 | [Claude Code best practices](N066-claude-code-best-practices.md) | documented | docs/agents/research.md |
| N067 | [AGENTS.md specification](N067-agents-md.md) | documented | docs/agents/research.md |
| N068 | [Codex AGENTS.md loading](N068-codex-agents-md.md) | documented | docs/agents/research.md |
| N069 | [Effective context engineering for AI agents](N069-anthropic-context-engineering.md) | documented | docs/agents/research.md |
| N070 | [Building effective agents](N070-anthropic-building-effective-agents.md) | documented | docs/agents/research.md |
| N071 | [How we built our multi-agent research system](N071-anthropic-multi-agent-research.md) | documented | docs/agents/research.md |
| N072 | [Effective harnesses for long-running agents](N072-anthropic-long-running-harness.md) | documented | docs/agents/research.md |
| N073 | [Writing effective tools for agents](N073-anthropic-writing-tools.md) | documented | tools/agent-workflow |
| N074 | [Large language models cannot self-correct reasoning yet (arXiv 2310.01798)](N074-self-correction-limits.md) | documented | review rules |
| N075 | [LLM evaluators recognise and favour their own generations (arXiv 2404.13076)](N075-self-preference.md) | assumption | review rules |
| N076 | [GitHub Spec Kit](N076-spec-kit.md) | documented | docs/agents/research.md |
| N077 | [IFScale: instruction-following at scale (arXiv 2507.11538)](N077-ifscale.md) | documented | docs/agents/research.md |
| N078 | [Lost in the middle (arXiv 2307.03172)](N078-lost-in-the-middle.md) | documented | docs/agents/research.md |
| N079 | [Fabricated references and plausible-but-wrong results in agent work](N079-agent-provenance-failures.md) | assumption | R-008 |
| N080 | [Audit of the two earlier research documents](N080-research-report-audit.md) | source-verified | R-008 |
| N093 | [Which Claude model to build with (Anthropic blog)](N093-claude-model-selection.md) | documented | .agents/policy/PM_POLICY.md |
| N094 | [OpenAI models and reasoning effort in Codex CLI](N094-openai-codex-models.md) | documented | .agents/policy/PM_POLICY.md |
| N095 | [Gemini models, thinking level and agy settings](N095-gemini-agy-models.md) | documented | .agents/policy/PM_POLICY.md |
| N096 | [One instruction file and one skills folder for three agent CLIs](N096-agent-instruction-files.md) | assumption | CLAUDE.md, AGENTS.md, setup_project.py |
| N097 | [Keeping agents on target: context loss, goal drift and side work](N097-agent-focus-and-drift.md) | documented | PM_POLICY section 7, brief footer rule 17, task template |
| N098 | [PDQ perceptual hash: size, match distance, quality](N098-pdq-hash.md) | assumption | S5, STATUS P18 |
| N099 | [GitHub Actions CI and the `gh` commands behind the visibility window](N099-github-actions-ci.md) | source-verified | .github/workflows/ci.yml, tools/ci |
| N100 | [Consequences of switching repository visibility, and forking control](N100-repository-visibility-consequences.md) | documented | tools/ci/README.md, decision 75 |
| N101 | [Claude Code SessionStart hook output and parallel hooks](N101-claude-code-sessionstart-output.md) | documented | hooks/ci_visibility.py |
| N102 | [`jsonschema` (Python): draft 2020-12 validation, registry, licence, wheels](N102-jsonschema-python.md) | source-verified | src/curation/profile, requirements-cpu.txt |
| N103 | [PyYAML: duplicate keys, YAML 1.1 coercion, event API](N103-pyyaml-events-and-duplicates.md) | experiment | src/curation/profile/yamlio.py |
| N104 | [Path containment: resolving links, Windows drive-less paths, junctions](N104-path-containment-and-links.md) | experiment | src/curation/profile/paths.py |
| N105 | [Canonical JSON for the config hash](N105-canonical-json-for-hashing.md) | experiment | src/curation/profile/config.py |
| N106 | [Hostile scalars: the integer string limit, non-finite floats, nesting](N106-hostile-scalars-and-int-limit.md) | experiment | src/curation/profile/yamlio.py |
| N107 | [boto3 and botocore 1.44.0: what the client reads from the machine, pinned settings](N107-boto3-botocore-client-behaviour.md) | source-verified, experiment | src/curation/storage/object_store.py |
| N108 | [pyarrow 26.0.1: tables over file-likes; why S3FileSystem is not the object backend](N108-pyarrow-s3-filesystem-limits.md) | documented, experiment | src/curation/storage/tables.py |
| N109 | [moto 5.2.5 ThreadedMotoServer: a loopback S3 test double](N109-moto-threaded-server.md) | source-verified, experiment | tests/storage |
| N110 | [S3 conditional writes (If-None-Match, If-Match)](N110-s3-conditional-writes.md) | documented | docs/storage-backends.md (open item) |
| N111 | [os.replace, os.fsync and flock(2)](N111-os-replace-fsync-flock.md) | documented, experiment | src/curation/storage/posix.py, scratch.py |
| N112 | [Python `random`: what a seed guarantees across versions](N112-python-random-reproducibility.md) | documented, experiment | src/curation/ground_truth/rng.py |
| N113 | [Pillow 13.0.0: header sniff, metadata on save, modes, determinism, wheels](N113-pillow-13-save-behaviour.md) | experiment, source-verified | src/curation/ground_truth/transforms.py, requirements-cpu.txt |
| N114 | [Reading and copying gold files without changing them](N114-reading-gold-without-changing-it.md) | experiment, assumption | src/curation/ground_truth/gold.py |
| N115 | [Listing order, delimiter listing, multipart object date, Windows read during a replace, Parquet versus Arrow magic](N115-object-listing-order-and-multipart-date.md) | documented, experiment, assumption | src/curation/storage/posix.py, object_store.py, tables.py |
| N120 | [Pillow 13.0.0 decode behaviour](N120-pillow-13-decode-behaviour.md) | experiment | src/curation/decode/analyse.py, S0 |
| N121 | [Pillow mode conversions: 16-bit clipping, hidden colour under alpha](N121-pillow-mode-conversion-clipping.md) | experiment | src/curation/decode/features.py, S1 |
| N122 | [Fallback decoders: OpenCV works, libvips does not](N122-libvips-wheels.md) | experiment, assumption | requirements-cpu.txt, src/curation/decode/settings.py |
| N123 | [Thumbnail shards: ustar tar, member offsets, ranged read-back](N123-thumbnail-tar-shards.md) | experiment | src/curation/decode/thumbs.py, shard.py |
| N124 | [Decode determinism and worker-pool lifecycle](N124-decode-determinism-and-pool-lifecycle.md) | experiment | src/curation/decode/features.py, pool.py, run.py |
| N125 | [OpenCV pixel guard: `OPENCV_IO_MAX_IMAGE_PIXELS` is read at import](N125-opencv-pixel-guard-env.md) | experiment | src/curation/decode/analyse.py |
| N126 | [A state file read or stat-ed while another writer replaces it (Windows)](N126-state-file-read-during-replace.md) | experiment | src/curation/decode/shard.py, index.py |
| N127 | [Anthropic Messages API request fields, error responses and response `usage`](N127-anthropic-messages-and-errors.md) | documented | src/curation/vlm/adapters/anthropic.py, docs/stages/S7-vlm.md, contracts/vlm-request.md |
| N128 | [Gemini `generateContent`: request fields, logprobs, thinking, `usageMetadata`, per-model logprobs experiment (auth header and error body not confirmed)](N128-gemini-generate-content.md) | documented | src/curation/vlm/adapters/gemini.py, docs/stages/S7-vlm.md |
| N129 | [llama-server chat route and the OpenAI reference (reference page not readable: assumption)](N129-llama-server-chat-route-and-openai-reference.md) | documented, assumption | src/curation/vlm/adapters/openai_compatible.py, tests/vlm |
| N130 | [urllib3 2.8.0: what the VLM transport relies on](N130-urllib3-request-behaviour.md) | source-verified (one assumption row: R2-3) | src/curation/vlm/transport.py, tests/vlm/test_vlm_transport.py |
| N131 | [How the installed libraries load and run the S2 models](N131-s2-model-loaders-installed-source.md) | source-verified, experiment | src/curation/gpu_pass/adapters/, configs/curation.example.yaml |
| N132 | [What `topiq_nr` needs in the installed pyiqa 0.1.16](N132-pyiqa-0-1-16-topiq-nr-path.md) | source-verified, experiment | tasks/active/T-008-s2-gpu-pass.md |
| N133 | [How a model file is fetched from the Hugging Face hub: URL, redirect, token, resume](N133-hub-file-download-protocol.md) | source-verified, assumption | src/curation/gpu_pass/fetch.py, modelstore.py |
| N134 | [Multi-index hashing: exact Hamming-radius search (Norouzi, Punjani, Fleet)](N134-multi-index-hashing.md) | source-verified | src/curation/dedup/mih.py |
| N135 | [What the installed faiss-cpu 1.16.0, numpy 2.4.6 and torch 2.14.0 do, as S4 uses them](N135-faiss-and-numpy-facts-for-s4.md) | experiment | src/curation/dedup/search.py, mih.py, requirements-cpu.txt, requirements-base.txt |
| N136 | [The SigLIP text tower in the installed transformers and the numeric facts S3 relies on](N136-siglip-text-tower-and-s3-numerics.md) | source-verified, experiment | src/curation/gpu_pass/adapters/siglip2_text.py, src/curation/concepts/, tests/concepts |
| N137 | [What a platform accepts as a wait: Timer, Event.wait, socket.settimeout, a process join, time.sleep](N137-platform-limits-of-timers-sockets-and-waits.md) | experiment | src/curation/profile/waits.py, tests/profile/test_wait_limits.py |
| N138 | [urllib3 2.8.0 releases the connection inside resp.read(); a closed pooled connection fails the next request](N138-urllib3-releases-the-connection-inside-the-read.md) | source-verified, experiment | src/curation/vlm/transport.py |
| N139 | [CPython time.sleep on POSIX sleeps to monotonic + timeout in an int64: TIMEOUT_MAX overflows it](N139-time-sleep-deadline-overflow-on-posix.md) | source-verified, experiment | src/curation/profile/waits.py, tests/profile/test_wait_limits.py |
| N140 | [The S7 client in generate mode, as the concept tree uses it](N140-s7-client-generate-mode-as-the-concept-tree-uses-it.md) | source-verified, experiment (loopback double) | src/curation/concepts/tree/run.py, tests/concepts |
| N141 | [Concept neighbour search for the tree, and why the S4 engine is not imported](N141-concept-neighbour-search-and-why-s4-engine-is-not-imported.md) | source-verified, experiment | src/curation/concepts/tree/neighbors.py, pairs.py, tests/concepts |
| N142 | [llama-server structured output and thinking-off for the relation labeler](N142-llama-server-json-schema-and-thinking-off-for-the-relation-labeler.md) | assumption (live smoke `not_run`) | configs/curation.dev.example.yaml, docs/stages/S3-concept-scores.md |
| N149 | [Wilson score interval, its closed forms, and why the fit minimums are 30 images and 8 folders](N149-wilson-interval-and-fit-class-minimums.md) | assumption (citation), experiment | src/curation/fit/intervals.py, configs/curation.dev.fitted.yaml |
| N150 | [How the fit mode chooses and confirms a value](N150-fit-rules-and-confirmation.md) | source-verified, assumption | src/curation/fit/, tests/fit |
| N151 | [The dev-fitted overlay and the `fitted` provenance block](N151-fit-overlay-and-fitted-provenance.md) | source-verified, assumption | src/curation/fit/overlay.py, src/curation/profile/rules.py |
| N152 | [Qwen3-VL-Embedding-2B: prompt, pooling and input facts at the pinned revision](N152-qwen3-vl-embedding-model-card-prompt-pooling.md) | documented | src/curation/gpu_pass/adapters/qwen3vl_embedding*.py, configs/*.example.yaml |
| N153 | [A4 statistics: the binomial interval, the paired group bootstrap and the verdict rule](N153-a4-intervals-and-paired-group-bootstrap.md) | documented, experiment, assumption | src/curation/embedding_eval/ |
| N154 | [Qwen3-VL-Embedding in the installed transformers 5.22.2, and the A4 run facts](N154-qwen3-vl-embedding-installed-loader-and-a4-run.md) | source-verified, experiment | src/curation/gpu_pass/adapters/qwen3vl_embedding*.py, runs/a4/report.md |
| N155 | [Which faiss GPU builds exist per platform, and what installs into the project `.venv`](N155-faiss-gpu-distributions-per-platform.md) | documented, source-verified, experiment, assumption | requirements-base.txt, requirements-cpu.txt, requirements-gpu.txt, docs/dependencies-and-environments.md |
| N156 | [The faiss 1.16.0 GPU index API that S4 relies on (library sources)](N156-faiss-gpu-index-api-v1-16-0.md) | source-verified, experiment, assumption (rows 9 and 10) | src/curation/dedup/search.py, src/curation/profile/rules.py |
| N157 | [NudeNet v3: the official artifact, its metadata, the reference implementation and the licence](N157-nudenet-v3-artifact-and-reference.md) | source-verified, experiment | S2c, S5, src/curation/gpu_pass/adapters/onnx_detector.py |
| N158 | [onnxruntime 1.31.1: wheels, CPU and CUDA builds, and how the adapter checks the provider](N158-onnxruntime-1-31-1-wheels-and-cuda-provider.md) | source-verified, documented, experiment | src/curation/gpu_pass/adapters/onnx_detector.py, requirements-cpu.txt |
| N159 | [pyarrow 26.0.1: a `list<string>` column in Parquet and Arrow (all-empty inference, null versus empty, field names)](N159-pyarrow-list-string-columns-in-parquet-and-arrow.md) | experiment | contracts/README.md Manifest, docs/stages/S9-export.md |
| N160 | [Pillow 13.0.0: the drawing calls of the review contact sheet (`ImageFont.load_default(size=)`, `ImageDraw.textbbox`, `Image.thumbnail`)](N160-pillow-13-contact-sheet-drawing-api.md) | source-verified, experiment | src/curation/review/export.py, docs/execution.md |
| N161 | [pyarrow 26.0.1: writing one table to Parquet twice gives identical bytes, also from concurrent threads](N161-parquet-byte-determinism-of-repeated-writes.md) | experiment | docs/stages/S8-policy.md, src/curation/decision/run.py, src/curation/review/import_.py |
| N162 | [Agent review verdicts: the merge, orphan, exclusion and idempotence rules of S8 (PM proposal)](N162-agent-verdict-merge-and-import-rules.md) | assumption | docs/stages/S8-policy.md, docs/execution.md, contracts/README.md |
| N163 | [Caltech-256 v1.0 (CaltechDATA nyy15-4j048): record, licence, archive hash and measured counts](N163-caltech-256-v1-0-record-archive-and-measured-counts.md) | documented, experiment | tasks/active/T-020d-a4-public-dataset.md, runs/a4-public/ |
| N164 | [PowerShell `Start-Process -RedirectStandardOutput` writes the file asynchronously on Unix; .NET `WaitForExit(Int32)` does not wait for it](N164-powershell-start-process-redirection-and-waitforexit.md) | source-verified, documented | tools/agent-workflow/pm-supervisor.ps1, tools/agent-workflow/tests/test_pm_supervisor.py |
| N165 | [PP-OCRv6 text-detector ONNX exports: hub repositories, revisions, file sizes and SHA-256 (tiny, small, medium)](N165-pp-ocrv6-det-onnx-hub-pins.md) | source-verified | S2c, configs/curation.example.yaml (`models.ppocrv6-*-det`), docs/model-storage.md |
| N166 | [PaddleX v3.7.2: the text-detection resize defaults for the PP-OCRv6 names and the DB post-processing](N166-paddlex-3-7-2-text-detection-resize-and-db-postprocess.md) | source-verified, experiment (resize filter, one image), assumption (residual unclip differences) | src/curation/gpu_pass/preprocess.py, adapters/onnx_text_detector.py, configs/curation.example.yaml |
| N167 | [PP-OCRv6 text-detector ONNX graphs: tensor names, shapes, empty metadata, and the measured text fraction on three images](N167-pp-ocrv6-det-onnx-graph-facts-and-measured-fractions.md) | experiment | src/curation/gpu_pass/adapters/onnx_text_detector.py, tests/gpu_pass/test_t008b_real_detector.py |
| N168 | [CPython 3.12: which file operations replace an existing destination (the apply script's no-clobber rules)](N168-python-no-clobber-file-operations.md) | source-verified, experiment, assumption | src/curation/apply/fsops.py, src/curation/apply/lock.py, src/curation/apply/recover.py, docs/execution.md |
| N169 | [T-008b Job 2 text-area benchmark files: sources, pinned revisions, licences and SHA-256](N169-t008b-text-area-benchmark-downloads.md) | experiment (hashes), documented (licences) | T-008b Job 2, data/datasets/t008b/ (Git-ignored) |
| N170 | [Owning an agent CLI's process tree: Windows job objects, POSIX sessions and process groups, and what each does not cover](N170-process-tree-ownership-job-objects-and-process-groups.md) | documented, source-verified, assumption, experiment | src/curation/review/process.py, tests/review/test_rvw_process.py (T-013c fix round 1) |
| N171 | [llama.cpp b12329 Windows CUDA 13.5 build for the dev VLM: release and CUDA choice, asset digests, phase A smoke](N171-llama-cpp-dev-build.md) | documented (assets, driver rule), source-verified (build files), experiment (digests, smoke) | docs/dev-machine.md, T-022a, models/llama.cpp-b12329-win-cuda/ (Git-ignored) |
| N172 | [Anthropic API: image formats accepted for image content blocks](N172-anthropic-image-formats.md) | documented | configs/curation.example.yaml (`cloud_claude.accepted_image_formats`), src/curation/vlm/adapters/anthropic.py |
| N173 | [Gemini API: image MIME types supported for image input](N173-gemini-image-formats.md) | documented (summary fetch) | configs/curation.example.yaml (`cloud_gemini.accepted_image_formats`) |
| N174 | [llama-server b12329: which image formats the multimodal loader decodes (WebP fails)](N174-llama-server-b12329-image-decoding.md) | experiment (WebP refused, JPEG answered), documented (PNG, N055) | configs/curation.dev.example.yaml (`main.accepted_image_formats`), T-022a phase B |
| N175 | [T-022a watermark benchmark candidates: scenery_watermarks, PITA, Watermark-or-Not-20K, langminer v18 (hub records, licences, counts, sizes)](N175-t022a-watermark-benchmark-candidates.md) | source-verified (hub API and cards), assumption (level mapping) | tasks/active/T-022a-benchmarks.md (decision 175) |
| N176 | [T-022a blur and JPEG-compression benchmark candidates: KADID-10k, CERTH, ImageNet-C, RealBlur, GoPro, KonIQ](N176-t022a-blur-and-compression-benchmark-candidates.md) | source-verified (hub API, HTTP header), documented (project pages), assumption (CERTH contents, KADID naming, teacher outcome) | tasks/active/T-022a-benchmarks.md (decision 175) |
| N177 | [T-022a NSFW benchmark candidates (UnsafeBench, DiffusionDB) and the rejected sets with reasons](N177-t022a-nsfw-benchmark-candidates-and-rejections.md) | source-verified (hub API, cards), documented (paper), assumption (Sexual count) | tasks/active/T-022a-benchmarks.md (decision 175), R-009 |
| N178 | [T-022a soft-fit benchmark pools: downloaded files, pinned revisions and SHA-256](N178-t022a-benchmark-pool-downloads.md) | experiment (hashes re-read and equal to the hub LFS record) | data/datasets/t022a/manifest.json (decisions 175, 180) |
| N179 | [SSCD and crops: no crop-robustness claim in the primary text read; the smoke record's three crop cosines](N179-sscd-crop-robustness-not-documented.md) | assumption, documented (abstract, README), experiment (run record) | S4 `dedup.crop_copies` (decision 213) |
| N180 | [The stored main-model embedding as the second crop signal](N180-main-embedding-as-the-second-crop-signal.md) | source-verified, assumption (independence from SSCD) | S4 `dedup.crop_copies` (decision 213) |
| N181 | [PITA visible-watermark dataset: pinned revision, hashes, split counts (every image watermarked)](N181-pita-watermark-dataset-download.md) | documented (card, API), experiment (hashes, counts, decode), assumption (category id meaning) | watermark fit (decisions 162, 222) |
| N182 | [Kwentar blur dataset: Drive zip, 350 triplets, per-file hashes](N182-kwentar-blur-dataset-download.md) | documented (README), experiment (hashes, counts, decode) | blur fit (decisions 162, 222) |
| N183 | [Pillow 13.0.0 blur, convolution kernel (3x3 or 5x5 only) and text overlay API](N183-pillow-blur-and-text-overlay-api.md) | source-verified (installed signatures) | `defect_positives` ops (decision 221) |
| N186 | [Windows error mode (SetErrorMode) and child inheritance](N186-windows-error-mode.md) | documented, source-verified, experiment | `test_slot.py` child error mode (T-SEMODE) |
| N187 | [PASCAL VOC devkit layout and label codes](N187-voc-devkit-format.md) | experiment (layout, label values, trainval count re-read on the extraction 2026-11-19), documented (label meanings), assumption | `import-voc` and the external validation (T-CANDEXT) |
| N206 | [CPython `subprocess` reader threads, `Thread.start`, executor shutdown and spawn order](N206-cpython-subprocess-reader-threads-and-thread-start.md) | source-verified (installed CPython 3.12.10), experiment, assumption (POSIX `_communicate`) | teardown and close paths (T-030, T-030PP) |
| N207 | [`nvidia-smi` loop query answers a field it could not read with a bracketed message](N207-nvidia-smi-loop-query-unreported-field.md) | experiment (dev machine, driver 616.92), unmeasured (PM benchmark lines, driver cause) | GPU utilization sampler parser (T-030PP) |
| N208 | [CPython process queue: an unbounded frame read behind `get_nowait`; the kill of an exited process](N208-cpython-process-queue-frame-read-and-kill-of-exited-process.md) | source-verified (installed CPython 3.12.10), unmeasured (native POSIX run, win32 cut message) | GPU pass late-message read, decode worker reap (T-030PP review 1, R2 and R4) |
| N209 | [`tempfile.mkdtemp` on Windows creates an owner-only directory (Python 3.12.10)](N209-windows-mkdtemp-owner-only-directory.md) | source-verified (`tempfile.py`), experiment (DACL), assumption (the CPython release note, not re-read) | `decode/generation.py` frames folder, `exit_record.py` (T-TESTHYG H6) |
| N210 | [CPython exit joins every executor worker and non-daemon thread without a timeout; `os._exit` skips `atexit`](N210-cpython-exit-joins-and-skipped-atexit-handlers.md) | source-verified (installed CPython 3.12.10 and `.venv` site-packages) | hard entry `_hard_end`, abandoned-worker exit, `teardown.await_settled` (T-HANG) |
| N211 | [Linux parent death signal across `setsid`/`execve`; a non-reaping `waitid` exit wait](N211-linux-parent-death-signal-and-non-reaping-wait.md) | documented (man pages, not re-read) and source-verified (project) | review child `_Group`/`_Custody` (T-REVLINUX) |
| N212 | [Headless `agy -p` wrapped in third-party agents is not supported on consumer plans](N212-antigravity-headless-consumer-plan-terms.md) | documented (Antigravity FAQ); terms and forum case are leads | every agy job, T-AGYPEER hold |
| N213 | [Antigravity Gemini 4 models; Gemini 3.8 Flash removed 2026-11-30](N213-antigravity-gemini-4-models-and-3-8-flash-removal.md) | documented (models page); experiment (`agy models` 1.5.16) | PM_POLICY section 2, `agy_profiles.json`, `gemini-review.ps1` (T-AGYPEER) |
| N214 | [Antigravity CLI terminal sandbox, modes and headless permissions (agy 1.5.16)](N214-antigravity-cli-terminal-sandbox.md) | documented (`agy --help`, `agy changelog` 1.5.16); live tool fields and ancestor ACL effects are leads; every confinement claim is a probe question | T-AGYBUILD, `agy_backend.py`, `hooks/agy_guard.py` |
| N215 | [agy 1.5.16 tool-argument strings, Win32 job accounting size, `codex sandbox` grammar](N215-agy-tool-schema-strings-and-job-accounting-size.md) | source-verified (binary strings), experiment (Job probe), documented (`--help`); per-tool key mapping is a lead | T-AGYBUILD fix round 1, `hooks/agy_guard.py`, `agy_backend.py` |
| N216 | [Antigravity hooks page: file, stdin fields, deny reply, tool names](N216-antigravity-hooks-page-contract.md) | documented (page summary, 2026-11-25); experiment (capture, T-AGYVER) | `agy_guard.TOOL_ARGS`, `agy_probe.py capture` (T-AGYVER) |
| N217 | [GPU worker start, exit and VRAM-return durations on the dev machine](N217-gpustart-worker-lifecycle-dev-measurement.md) | experiment (dev machine, smoke only; S2 kill-path reap n 3, S3 kill-path reap not measured) | `configs/curation.dev.example.yaml` worker bounds, `docs/gpu-execution.md` (T-GPUSTART) |
| N218 | [Pinned host launch: CPython getpath inputs, Win32 executable search, agy 1.5.17 lead](N218-pinned-launch-cpython-getpath-and-win32-search.md) | source-verified (frozen getpath, `subprocess.py` grep); experiment (base folder, DLLs, cwd search, harness env); documented-not-re-read (Win32 search rules, DotLocal, OpenSSL, `waitid`); peer (agy 1.5.17) | T-AGYBUILD2, `agy_backend` pins and `pinned_env`, `agy_pins.py` |
| N219 | [Win32 Job process-list query semantics used by the agy guard](N219-win32-job-process-list-query-semantics.md) | documented (`QueryInformationJobObject` Learn page, re-read 2026-11-27: NULL handle, immediate Job, return value); experiment (nested Jobs listed, venv launcher Job; one machine); assumption (buffer-too-small return, structure layout page not re-read) | T-AGYBUILD2, `hooks/agy_guard.py` `job_images`, `agy_contain.py` |
| N220 | [agy 1.5.18 `checkpoint` step record and the unmeasured hook order of one model step](N220-agy-checkpoint-step-and-hook-order.md) | experiment (one recorded `checkpoint` record); assumption (its meaning and usage, the hook order, the PostToolUse time point) | T-AGYMATRIX, `agy_backend.STEP_SHAPES`, `hooks/agy_guard.py`, `cli_worker.CommandSlotHolder` |
| N221 | [Codex 0.172.0 Windows sandbox with `network.enabled=false` does not block loopback (H11-net); part 2: web search and fetch for Codex and agy workers (decision 578)](N221-codex-windows-sandbox-loopback-network.md) | documented (docs, upstream issues #48856 #49840 #57134: reporters' claims); source-verified (binary strings, `main` filter specs); experiment (read-only firewall rules, wave-1 probe); options are a proposal | T-AGYMATRIX H11-net, `agy_backend.test_overrides`, PM decision on the loopback residual |
| N222 | [A Win32 DACL write re-inherits the parent's ACEs into a DACL that is not auto-inherited; verbatim root write](N222-win32-dacl-reinheritance-on-restore.md) | documented (`SetNamedSecurityInfoW`, `SetFileSecurityA` Learn pages, re-read 2026-11-29); experiment (scratch folders, one machine) | T-AGYACLFIX, T-AGYACLFIX2 (reset guard), `agy_backend.py` `settle_dacl`, `reset_is_exact`, `WinDacl.reset` |
| N223 | [CPython releases whose Windows `os.mkdir(path, 0o700)` restricts the directory: 3.11.10 and 3.12.4](N223-cpython-windows-mkdir-0o700-first-releases.md) | documented (`os.mkdir` docs of 3.11 and 3.12, re-read 2026-11-29); experiment (CI run 46204967046); assumption (3.13+) | `tests/test_scratch_dirs.py` `MKDTEMP_OWNER_ONLY` |
| N224 | [agy 1.5.20 search and web tools: hook names, keys, default-toolset retirement](N224-agy-search-and-web-tool-names-1-5-20.md) | experiment (`search_web{query}` receipts; no legacy search tool in 727 receipts); documented (changelog 1.2.7 retirement); source-verified (binary strings); hook keys of the search tools and the URL reader are leads | T-AGYTOOLS, `hooks/agy_guard.py`, `agy_backend.py` |
| N225 | [agy 1.5.20 M0 capture of the search and web tools: residuals and the first two runs](N225-agy-m0-capture-tools-1-5-20.md) | experiment (six hook-recorded tools on the default agent; a custom agent naming an unregistered tool never starts; session deny still reaches the hook); assumption (registry presence of the search tools, URL reader unmeasured, fail closed); source-verified (public mode lexical) | T-AGYTOOLS, `agy_probe.py`, `hooks/agy_guard.py` |
| N226 | [Copydays: source, rights notice, sizes and the mirror used](N226-copydays-source-licence-size.md) | documented (INRIA page: copyright INRIA, no licence named, sizes); experiment (official host timeout, mirror sizes and SHA-256, JPEG 403, 157 + 229 files); documented (SSCD trained on ImageNet or DISC2021, Copydays evaluation only) | T-NDCONFIRM (U-22, decision 645) |
| N227 | [agy 1.5.21 and 1.5.22 hook input: `rootConversationId`, PostToolUse `result`, multi-edit `edit_file`](N227-agy-1-5-22-hook-input-keys.md) | documented (changelog 1.5.21, 1.5.22 bullets); experiment (two 1.5.22 capture jobs: the new keys, types, `root == conversation`); assumption (subagent root differs; multi-edit argument shape unmeasured) | T-AGYVER5, T-AGYGUARD522, `hooks/agy_guard.py` `HOOK_INPUT_EXTRA`, `agy_probe.measure_capture` |
| N228 | [No-replace publication in CPython 3.12.10](N228-no-replace-publication.md) | source-verified docstrings; experiment; documented-not-re-read | T-AF-04 apply and model fetch |
| N230 | [Linux process identity from `/proc`: `starttime` ticks plus `boot_id`](N230-linux-proc-process-identity.md) | documented (proc_pid_stat(5), random(4), proc_stat(5) on man7.org, 2026-12-04); assumption (`boot_id` new per boot, `comm` parsing rule) | T-AF-13, `review/process.py` |
| N231 | [Mistral Multimodal Embed 1B candidate](N231-mistral-multimodal-embed.md) | documented; source-verified; assumption; vendor benchmark claims unverified | T-EMB-CLIPSTRAL |
| N232 | [Anchored filesystem writes, research status](N232-anchored-filesystem-writes.md) | source-verified; platform capabilities require native verification | T-ANCHORWRITE |
| N233 | [huggingface_hub 2.4.0 local-dir metadata under `.cache/huggingface/`](N233-hub-local-dir-metadata.md) | source-verified (`_local_folder.py`, `_tree_cache.py`); experiment (CPython 3.12.10 `os.walk` enters junctions) | T-CLIPCACHE, `mistral_embedding._HUB_LOCAL_DIR_METADATA` |
| N234 | [fastText language identification model](N234-fasttext-language-identification.md) | documented (PM-saved primary-source quotations); source-verified (installed wrapper); experiment (local file identity) | A5 language evaluation |
| N235 | [Antigravity CLI auto-update opt-out variable](N235-agy-auto-update-variable.md) | documented (official troubleshooting page); reported with logs (issue #1046: `1` does not work, only `true`); observed (two self-updates with `1`) | agy matrix, worker launches |
