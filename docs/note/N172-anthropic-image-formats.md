# N172 Anthropic API: image formats accepted for image content blocks

- **Source:** https://platform.claude.com/docs/en/build-with-claude/vision (section "Supported formats" and the request examples), fetched 2026-11-13.
- **Class:** documented (the page text was fetched whole by the tool and the statement below was read in the saved page, not only in a summary).
- **Verified by:** T-012a follow-up worker, 2026-11-13.
- **Used in:** `vlm.backends.cloud_claude.accepted_image_formats` of `configs/curation.example.yaml`; the adapter's own static check `MEDIA_TYPES` in `src/curation/vlm/adapters/anthropic.py` (N127).

## What this project relies on

"Claude supports JPEG, PNG, GIF, and WebP images (`image/jpeg`, `image/png`, `image/gif`, `image/webp`). Animations are unsupported, and only the first frame is used." The page also advises that compressing images with a lossy format before sending lowers latency but can add artifacts, and that multiple compression passes hurt tasks such as reading text. The profile therefore lists `[jpeg, png, gif, webp]` for the Anthropic backend: every one of them is sent as the original bytes when the image is within `vlm.image_max_side`.

## Caveats

The page states per-image size limits that depend on the platform (for example 5 MB per base64 image on some cloud platforms); this project's cap is `vlm.image_max_side` in pixels, not bytes, and a byte limit is not checked by the client. An animated GIF is a hard reason before S7 (R-003), so only a single-frame GIF reaches this list.
