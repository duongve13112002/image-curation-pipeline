# N165 PP-OCRv6 text-detector ONNX exports: hub repositories, revisions, file sizes and SHA-256

- **Source:** the Hugging Face hub repositories `PaddlePaddle/PP-OCRv6_tiny_det_onnx`, `PaddlePaddle/PP-OCRv6_small_det_onnx`, `PaddlePaddle/PP-OCRv6_medium_det_onnx` (https://huggingface.co/PaddlePaddle/PP-OCRv6_small_det_onnx and the two siblings), read by the PM from the hub API with `blobs=true` on 2026-11-12 and downloaded into `models/ppocrv6-{tiny,small,medium}-det/` of the main checkout. The developer re-hashed the three `inference.yml` files from those downloads on 2026-11-13 (`sha256sum`, byte counts below).
- **Class:** **source-verified** (revision, file list, sizes and SHA-256 as the PM read them from the hub API; licence from the hub card). The hashes of the `.onnx` files are the PM's values; the developer's own measurements of the files are in N167 (graph facts).
- **Checked:** 2026-11-12 (hub API, PM); 2026-11-13 (`inference.yml` hashes, developer)
- **Used in:** S2c (`src/curation/gpu_pass/adapters/onnx_text_detector.py`), configs/curation.example.yaml (`models.ppocrv6-tiny-det`, `ppocrv6-small-det`, `ppocrv6-medium-det`), docs/model-storage.md, tasks/active/T-008b-text-area-signal.md

## Facts

| Tier | Repository | Revision (commit) | `inference.onnx` bytes | `inference.onnx` SHA-256 | `inference.yml` bytes | `inference.yml` SHA-256 |
| --- | --- | --- | --- | --- | --- | --- |
| tiny | `PaddlePaddle/PP-OCRv6_tiny_det_onnx` | `2ba1506c0380b8f0b03dd142459aac66d4421f6c` | 1780590 | `193bab7a04fca699a6c82e6abb5b81bdb28177f0abd4062552b04908dafb19f8` | 883 | `3ac018be6f97499a08faa3bbdeb33640968d9307f6736d152902747a9f259593` |
| small | `PaddlePaddle/PP-OCRv6_small_det_onnx` | `28fe5895c24fd108c19eb3e8479f4ab385fbfc62` | 9880512 | `d73e0058b7a8086bbd57f3d10b8bcd4ff95363f67e06e2762b5e814fe9c9410e` | 885 | `193f435274bf9f0b5f71a929bbfbcf148282df7e633b34e7c373e8f44741b516` |
| medium | `PaddlePaddle/PP-OCRv6_medium_det_onnx` | `61323801669c338b7891481ec7bac61ce31b576a` | 62032837 | `eb13b44b25bb36f89528b68720af8a61d9cf381176107f465db1757b65d086e1` | 886 | `7298d5ead546584af2504d03355f881ac7a7bc0eb1e282d3e159277c1d0af871` |

- **Licence:** Apache-2.0, from the hub card of each repository.
- **What the registry lists.** Each registry entry lists `inference.onnx` only (repository, revision, size, SHA-256). `inference.yml` is **not** listed: no code reads it at run time; its numbers (`PostProcess` thresholds, mean, std, BGR order) are copied into the entry's `postprocess` and `input` blocks, which enter the stage hash, so a change of those numbers changes the hash. The yml hashes above are recorded here so a reviewer can check the copy against the pinned revision. Adding the yml as a second `files[]` entry would make the model store fetch and hash a file nothing uses, and the entry contract for this adapter allows one file.
- **Numbers copied from the yml files** (883 to 886 bytes each): `PostProcess` `thresh` 0.2, `unclip_ratio` 1.4, `max_candidates` 3000 and `box_thresh` 0.4 (tiny) or 0.45 (small, medium); `PreProcess` `DecodeImage` `img_mode: BGR`, `DetResizeForTest: null`, `NormalizeImage` mean 0.485/0.456/0.406, std 0.229/0.224/0.225, scale 1/255. What the null resize means is in N166.

## What is not verified

- The hub API response itself was read by the PM; the developer did not repeat the call (no network use in T-008b). The `.onnx` hashes were not recomputed by the developer.
- That the ONNX exports reproduce the Paddle models' outputs: no parity run against the PaddleX or PaddleOCR reference was made (no `paddleocr` install). The measured behaviour on three synthetic images is in tasks/active/T-008b-text-area-signal.md (experiment).
