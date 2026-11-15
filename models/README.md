# Models

Local model artifacts only; everything except this file is Git-ignored. Upload weights here in advance (the server is offline) and record each one's repository, revision, filenames, sizes, SHA-256 and licence in the model manifest before use; on the dev machine the PM downloads them itself from the pinned source into this folder (decision 82) ([docs/model-storage.md](../docs/model-storage.md)).

## Dev machine records (T-008 smoke models, decision 120, downloaded 2026-11-11 by the PM)

Public repositories, fetched without a token. SigLIP 2 So400m is a provisional smoke choice (decision 120); the main model is chosen in T-020. The `.cache/` folder `huggingface_hub` leaves beside each Hugging Face download is download metadata, not a model file.

| Name (folder) | Source | Revision | File | Size (bytes) | SHA-256 | Licence |
|---|---|---|---|---|---|---|
| `siglip2-so400m` | Hugging Face `google/siglip2-so400m-patch14-384` | `e8e487298228002f3d8a82e0cd5c8ea9c567f57f` | `config.json` | 559 | `73477b47ae9a395f008f993ebd8fb5c16ce0b5e8419ffdf2f5b2183b260f9cff` | apache-2.0 |
| | | | `preprocessor_config.json` | 394 | `fb2817d3523ca3b666c859f15320c7138416bc38ffc515e2963f78c868c51c90` | |
| | | | `model.safetensors` | 4544143072 | `9f4f4a49f908ef0c979bce8ff5a5c0e88882dc6c5dc4304387cbbd152558e2c2` | |
| | | | `tokenizer.json` (text tower, T-009, downloaded 2026-11-12) | 34363039 | `cb9140fae3ac5122c972d37adf83e1248471a38147ad76f8215c8872c6fd8322` | |
| | | | `tokenizer_config.json` | 47164 | `14afe629fe4959b9e0d51e1852b8d9f7ad074f90a1a7125a4fcdd17f06e78fc8` | |
| | | | `special_tokens_map.json` | 636 | `baec30ea10906f16adb8c18af7a34023002c1746542612b8b41c9f09e1351351` | |
| | | | `tokenizer.model` | 4241003 | `61a7b147390c64585d6c3543dd6fc636906c9af3865a5548f27f31aee1d4c8e2` | |
| `freepik-nsfw` | Hugging Face `Freepik/nsfw_image_detector` | `15b85477e4fd2000db76ae9aae0f89a72f95e2e3` | `config.json` | 989 | `39f53e86cc4868e0e11396b523c906f376621f54c1025ffc9ee2ee840542a41b` | mit |
| | | | `model.safetensors` | 172725672 | `024a9d4818fae2656403bf626c9f8c9e7789c2da274749fbebb1060d8fdaa7ab` | |
| `watermark-siglip2` | Hugging Face `prithivMLmods/Watermark-Detection-SigLIP2` | `ce32ed8fe48872dd7d15e1db2602a0d50ddceae0` | `config.json` | 1133 | `ea97d917884a70ca1f543a0ea4a916b86704c69e13797246db130f73be26685b` | apache-2.0 |
| | | | `preprocessor_config.json` | 394 | `9b36b57ebaf20f09bf4c22100ccc21877ea6bfe5aead0c00c59f8af8ccefacfc` | |
| | | | `model.safetensors` | 371567992 | `c0cbfb77eb98b584a4f5d3aabe2ad6d96b546958cd2d9a0587f4c9793b4a42ff` | |
| `sscd-disc-mixup` | `https://dl.fbaipublicfiles.com/sscd-copy-detection/sscd_disc_mixup.torchscript.pt`, the URL in the model table of the `facebookresearch/sscd-copy-detection` README read at commit `95902662f2217a5f4aa45f2a3fc70a01dfd3b66a` | the file's SHA-256 (not versioned upstream) | `sscd_disc_mixup.torchscript.pt` | 98791638 | `9f26bd4c848cc19b73d2ae92eea6e04886f61a7b764ceb7a13aeee62e6a6db56` | mit (SSCD codebase, per its README) |
| `topiq-nr` | Hugging Face `chaofengc/IQA-PyTorch-Weights` (used by `pyiqa 0.1.16`, code licence PolyForm-Noncommercial-1.0.0) | `f480f1d8f73dfa374670097cb4098d4a13704165` | `cfanet_nr_koniq_res50-9a73138b.pth` | 181196009 | `9a73138beb3748dd6a83365610ac88fa1cd53225342c77fc9ed44a3be461354c` | cc-by-nc-sa-4.0 (non-commercial; accepted for this research project, decision 129) |
| `qwen3-vl-embedding-2b` (qwen3-vl-embedding-2b) | Hugging Face `Qwen/Qwen3-VL-Embedding-2B` | `9f2f7e710d6d81056aa5c0a4f04764fec6bb7bda` | `config.json` | 1570 | `9172f55b0b9cce70b7f67b10c58a408ccf3ec15c587e6efd4d5f41631237fded` | apache-2.0 (model card front matter at the pinned revision) |
| | | | `preprocessor_config.json` | 783 | `d75c1f9f474add87cb0188d43c4fbf5c232d2af64f156fcefc5311089049100d` | |
| | | | `video_preprocessor_config.json` | 817 | `59c5c9eb52182eb14c06ffb10ca9effd29adce5f238a95de23ca14a38dbd2cb1` | |
| | | | `tokenizer.json` | 11423705 | `def76fb086971c7867b829c23a26261e38d9d74e02139253b38aeb9df8b4b50a` | |
| | | | `tokenizer_config.json` | 5404 | `355f2b4e5bad7b01f11ef6cb68ebc176f61b95c3276092ea225b1bea0e01e95c` | |
| | | | `vocab.json` | 2776833 | `ca10d7e9fb3ed18575dd1e277a2579c16d108e32f27439684afa0e10b1440910` | |
| | | | `merges.txt` | 1671853 | `8831e4f1a044471340f7c0a83d7bd71306a5b867e95fd870f74d0c5308a904d5` | |
| | | | `special_tokens_map.json` | 613 | `76862e765266b85aa9459767e33cbaf13970f327a0e88d1c65846c2ddd3a1ecd` | |
| | | | `added_tokens.json` | 707 | `c0284b582e14987fbd3d5a2cb2bd139084371ed9acbae488829a1c900833c680` | |
| | | | `chat_template.jinja` | 5519 | `a47e6afb389f86f45be7810f17d2686fd42b2bec7ba6e6958abf85845af258c5` | |
| | | | `model.safetensors` | 4255140312 | `c73fa9caeddeb3ff831d46c085a7a5708343248ca777e90f2d486964464509c1` | |
| `nudenet` (nudenet-320n) | `https://github.com/notAI-tech/NudeNet/releases/download/v3.4-weights/320n.onnx` | `sha256:c15d8273adad2d0a92f014cc69ab2d6c311a06777a55545f2c4eb46f51911f0f` | `320n.onnx` | 12150158 | `c15d8273adad2d0a92f014cc69ab2d6c311a06777a55545f2c4eb46f51911f0f` | AGPL-3.0 (N157; accepted for research use, PM answer pending user review) |
| `nudenet` (nudenet-640m) | `https://github.com/notAI-tech/NudeNet/releases/download/v3.4-weights/640m.onnx` | `sha256:04fe3d77980780c1f8297dc6d7f942fd5b3abe6942a188f742a85241e4f634eb` | `640m.onnx` | 103538690 | `04fe3d77980780c1f8297dc6d7f942fd5b3abe6942a188f742a85241e4f634eb` | AGPL-3.0 (N157) |

### Server-only pin: `qwen3-vl-embedding-8b` (T-QWEN8B, decision 232; nothing is downloaded on the dev machine)

Hugging Face `Qwen/Qwen3-VL-Embedding-8B`, revision `2c4565515e0f265c6511776e7193b22c0968ddc7` (hub commit read 2026-11-15; licence not re-read for this pin, check the model card before use). Folder `models/qwen3-vl-embedding-8b/` on the server, 15 files (image and text entries share the list). The hub's LFS SHA-256 is used for the shards and `tokenizer.json`; the other files are SHA-256 of the bytes downloaded for this pin. Authoritative values: `models.qwen3-vl-embedding-8b.files` in `configs/curation.server.qwen8b.example.yaml` (a server-only profile that extends the production example; no dev profile has the entry).

| File | Size (bytes) | SHA-256 |
|---|---|---|
| `model-00001-of-00004.safetensors` | 4998056552 | `79ef275ec5f751d5fb59357c00d473268f9fd74abf5e38aa30137d268e7733c4` |
| `model-00002-of-00004.safetensors` | 4915962464 | `a4da61f512e84fc0f0b80bcb7bcc5137eb3bf25b658a7d55f84f4056078545f0` |
| `model-00003-of-00004.safetensors` | 4915962496 | `7fb17cf8f06d6fe5aaacf114e85c4e6d8318799f24b517f50d1ec154a8d47007` |
| `model-00004-of-00004.safetensors` | 1459698112 | `000213b6d1d03ed9023fac23716da51ec4c5be221a04526c2f732d31d8fed1f5` |
| `model.safetensors.index.json` | 67737 | `f8656aa4a0a666568f6f6befe980a2ba02d9702eb909bd4c211d6f5db1f980ea` |

### Dev test VLM and server build (T-022a phase A, downloaded 2026-11-13 by the T-022a worker under decisions 82, 87, 13)

Files live in the canonical project `models/` (shared by all worktrees). The server listens on loopback only; N171 holds the flags and the smoke.

| Name (folder) | Source | Revision | File | Size (bytes) | SHA-256 | Licence |
|---|---|---|---|---|---|---|
| `qwen3.5-4b-gguf` | Hugging Face `unsloth/Qwen3.5-4B-GGUF` (anonymous) | `e87f176479d0855a907a41277aca2f8ee7a09523` | `Qwen3.5-4B-UD-Q2_K_XL.gguf` | 1940825248 | `79aa0b583c888976013002f66b9f617070d91cf8de6a09dc775983640ac59463` | apache-2.0 (hub metadata) |
| | | | `mmproj-F16.gguf` | 672423616 | `cd88edcf8d031894960bb0c9c5b9b7e1fea6ebee02b9f7ce925a00d12891f864` | |
| `llama.cpp-b12329-win-cuda` | GitHub release `ggml-org/llama.cpp` tag `b12329` (commit `0d69255c5205c3af9eb15d8a7fc027594848041f`), asset `llama-b12329-bin-win-cuda-13.5-x64.zip` | the published asset digest | zip (extracted; `llama-server.exe` SHA-256 `384981a0f0ecaa464520604bc52dc37c5b78e039982468063ef3045eb5d713c1`) | 178114552 | `acc68408a5e450fcd18fc3b62c64923f1fe70087e4ab0096a16411c5862080be` | MIT ([N171](../docs/note/N171-llama-cpp-dev-build.md)) |
| | same release | | `cudart-llama-bin-win-cuda-13.5-x64.zip` (extracted into the same folder: CUDA 13 runtime DLLs) | 426314199 | `c2bf4cc202bfbaaa7a0b75f5082457c3811326947bb216059b72839d844e9cba` | NVIDIA runtime terms (not read) |

The TOPIQ-NR file is a pickle; the `pyiqa_metric` adapter loads it with `torch.load(..., weights_only=True)` and only after its size and SHA-256 match. `facexlib 0.3.0` is installed with `--no-deps` because pyiqa's TOPIQ module imports it.

Neither Hugging Face classifier needs remote code: `config.json` has no `auto_map`; the architectures are `TimmWrapperForImageClassification` (Freepik, timm `eva02_base_patch14_448`, no `preprocessor_config.json`: preprocessing comes from `pretrained_cfg` in `config.json`) and `SiglipForImageClassification` (watermark).

**Note for users: run `sscd-disc-mixup` in `fp32` (the default, decision 132).** In `fp16` or `bf16` on CUDA every picture gets the same copy descriptor, so near-duplicate detection silently stops working ([N131](../docs/note/N131-s2-model-loaders-installed-source.md), PM probe of 2026-11-11). Keep `models.sscd-disc-mixup.precision: fp32` in every profile; the dev-GPU smoke with all five models and SSCD in `fp32` peaked at 1966 MiB reserved per shard (a smoke value, not a measurement).
