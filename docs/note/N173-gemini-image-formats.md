# N173 Gemini API: image MIME types supported for image input

- **Source:** https://ai.google.dev/gemini-api/docs/image-understanding (HTTP 301 to https://aistudio.google.com/docs/image-understanding), fetched 2026-11-13.
- **Class:** documented, read through a summarising fetch (the tool answered a question about the page; the page was not read raw). A reader who needs more than this list re-reads the page.
- **Verified by:** T-012a follow-up worker, 2026-11-13.
- **Used in:** `vlm.backends.cloud_gemini.accepted_image_formats` of `configs/curation.example.yaml`.

## What this project relies on

"Gemini supports the following image format MIME types:" PNG `image/png`, JPEG `image/jpeg`, WEBP `image/webp`, HEIC `image/heic`, HEIF `image/heif`. GIF is not listed. The profile therefore lists `[jpeg, png, webp]` for the Gemini backend; a GIF is sent as the role's re-encoded copy. HEIC and HEIF are documented but the client has no decoder for them (Pillow without a plugin), so they take the existing "decodable or refused" path unchanged and are not part of the closed set of names.

## Caveats

Per-image size and count limits were not read. The Gemini adapter declares no static media types (`media_types = None`), so the profile list is the only place the formats are stated for this provider.
