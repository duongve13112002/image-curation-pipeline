# N198 Several images in one VLM request: Anthropic Messages, OpenAI-style chat, Gemini, llama-server

- **Verified by:** T-CTXGEN build step 1 worker, 2026-11-18 (public pages fetched; no provider call).
- **Used in:** T-CTXGEN design (`context_writer` role: k or m images in one `generate` request); later `src/curation/vlm/adapters/*.py`, `src/curation/vlm/types.py`.
- **Installed code:** no provider SDK is installed in `.venv`; the adapters build the JSON body themselves and send it over urllib3 (`src/curation/vlm/transport.py`, N130). Today every adapter sends at most one image, image part(s) first, then the text part (`openai_compatible.py:121-136`, `anthropic.py:78-88`, `gemini.py:69-77`): source-verified.

## Anthropic Messages (`/v1/messages`)

- **Source:** https://platform.claude.com/docs/en/build-with-claude/vision, section "Multiple images" and the limits section; the whole page was saved and the lines below were read in it.
- **Class:** source-verified (verbatim lines of the saved page).
- "You can include multiple images in a single request, and Claude analyzes them jointly." "When sending several images, introduce each one with a short text label (`Image 1:`, `Image 2:`, and so on)". The examples put a text block `Image 1:` before each image block.
- "Although the API supports up to 600 images for each request, request size limits can be reached first. The limit is 128 MB on the first-party Claude API, and other platforms have their own limits." "The maximum dimensions for each image are 8000x8000 px." Some cloud platforms: "Only base64 image sources; per-image limit 5 MB (base64-encoded) and a lower total request size."

## OpenAI-style Chat Completions (OpenAI reference)

- **Source:** https://developers.openai.com/api/docs/guides/images-vision (redirect target of platform.openai.com/docs/guides/images-vision).
- **Class:** documented (summary fetch; the page shows no Chat Completions multi-image example, only the general `content` array).
- Several images go in one request as several image entries of the message `content` array. Limits table: "Up to 1,500 images per request", "Up to 512 MB total payload per request"; an image above the patch limit is rejected, not resized. `detail`: "Supported values depend on the model: `low`, `high`, `original`, or `auto`", default `auto` (the adapter sends no `detail`).
- A user backend in this dialect (vLLM and others) has its own limits; none is assumed here.

## Gemini `generateContent` (`/v1beta/models/{model}:generateContent`)

- **Source:** https://aistudio.google.com/api-reference/generate-content (redirect target of ai.google.dev/api/generate-content): endpoint confirmed; `Content.parts`: "Ordered `Parts` that constitute a single message. Parts may have different MIME types." https://aistudio.google.com/docs/image-understanding (redirect target of ai.google.dev/gemini-api/docs/image-understanding): "Gemini models support a maximum of 3,600 image files per request." "Inline image data limits your total request size (text prompts, system instructions, and inline bytes) to 20MB." "When using a single image with text, place the text prompt *before* the image".
- **Class:** documented (summary fetch). **Caveat:** the image-understanding page's examples use an `input` array of another request form, not `contents[].parts[]`; that the 3,600 and 20 MB figures apply to `generateContent` with `inlineData` parts is an assumption until re-read. The reference page was read to character 100000 of 103162.

## llama-server (llama.cpp tag `b12329`, the dev build of N171)

- **Sources:** https://raw.githubusercontent.com/ggml-org/llama.cpp/b12329/tools/server/server-common.cpp (`oaicompat_content_load_media`, called by `oaicompat_chat_params_parse`); https://raw.githubusercontent.com/ggml-org/llama.cpp/master/tools/server/README.md; https://raw.githubusercontent.com/ggml-org/llama.cpp/master/docs/multimodal.md.
- **Class:** documented (the source file at the pinned tag was read through a summarizing fetch, not line by line; the README and multimodal pages are `master`, not the tag).
- The parser loops over every content part (`for (auto & p : content)`); each `image_url` part is loaded by `handle_media(out_files, url, opt.media_path)` and replaced in place by a `media_marker` part, so the images keep the array order. No count limit in that code; a remote URL download is capped at 10 MB; `opt.allow_image` false (no projector loaded) refuses images. README: `image_url.url` "can be a remote URL, base64 (raw or URI-encoded via `data:image/...;base64`) or path to local file"; a local file needs `--media-path` and a `file://` prefix. Multimodal needs `-hf` with a supported model or `-m model.gguf` with `--mmproj file.gguf` (multimodal.md).
- Not established: how many images the loaded model's context holds (each image costs projector tokens: depends on the model and `--ctx-size`); a live smoke with k = 3 is `not_run`.

## What the design takes from this

- Every backend accepts several image parts in one user message, in order; three images are far below every stated count. The binding limit is bytes (Gemini 20 MB inline, Anthropic 128 MB, OpenAI 512 MB) and, on llama-server, the context size: the client should check the summed prepared bytes against a per-backend profile value before sending (a profile key, never a constant; exact key decided in the build).
- Anthropic recommends a text label before each image; the prompt layout (labels, text before or after images) belongs to the prompt contract `concept_context_v0`, sent as separate text parts by the adapter.
