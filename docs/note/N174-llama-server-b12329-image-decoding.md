# N174 llama-server build b12329: which image formats its multimodal loader decodes

- **Source:** the T-022a runs of 2026-11-13 on the dev machine: `llama-server` build 12329 (commit `0d69255c5`, [N171](N171-llama-cpp-dev-build.md)) with `Qwen3.5-4B-UD-Q2_K_XL.gguf` and `mmproj-F16.gguf`; server log `.tmp/T-022a-teacher/server-b.err.log` (Git-ignored scratch of the T-022a worktree); the server README on stb_image formats ([N055](N055-llama-cpp-server.md)).
- **Class:** experiment (WebP is refused; JPEG answered in phase A and B), documented (PNG, through N055: the chat route accepts "formats from stb_image such as jpeg, png, bmp, gif"; PNG was not in a sent sample of these runs).
- **Verified by:** T-022a phase B worker, recorded by the T-012a follow-up worker, 2026-11-13.
- **Used in:** `vlm.backends.main.accepted_image_formats: [jpeg, png]` of `configs/curation.dev.example.yaml` (the dev `openai_compatible` backend).

## Evidence

Phase B sent the first 16 gold images (32 requests, two answer orders) with `vlm.image_max_side: 1024`; `prepare_image` sent each image within the cap as its original bytes. The server answered 22 requests and rejected 10 with HTTP 400 "Failed to load image or audio file"; the log holds exactly 10 lines `mtmd_helper_bitmap_init_from_buf: failed to decode webp buffer` (the log also holds `probe: failed to launch ffprobe` lines at the same moments, which suggests the loader falls back to a video probe when the image decoders fail; not investigated), which equals 5 WebP images times two orders. No other error occurred. The gold set holds 79 `.webp`, 831 `.jpg`, 26 `.png` files. Phase A answered three JPEG images (resized copies). The silver command discarded the whole chunk because a request had no outcome.

## What this project relies on

For this build, WebP input fails and JPEG is decoded; PNG is documented as decodable but not exercised here. A profile that lists WebP for this backend would reproduce the failure, so the dev list is `[jpeg, png]` and every other decodable format (WebP, single-frame GIF, TIFF, ...) is sent as the role's re-encoded copy.

## Caveats

Other llama.cpp builds, other engines behind `openai_compatible` and the `llama-server` option set were not tested for WebP; the list is a per-backend profile value for that reason. Whether the loader accepts GIF was not tested (so GIF is not listed).
