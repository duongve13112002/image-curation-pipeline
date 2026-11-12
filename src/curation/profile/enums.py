"""Contract enumerations shared by the profile spec and the record schemas (contracts/README.md#enums).

One place, so the decision record, the manifest and the profile cannot disagree about a name.
"""

from __future__ import annotations

from collections.abc import Mapping

OUTCOMES: tuple[str, ...] = ("keep", "no_match", "review", "reject", "duplicate", "non_image", "invalid")

FLAGS: tuple[str, ...] = (
    "watermark_slight",
    "watermark_medium",
    "watermark_obvious",
    "text_heavy",
    "screenshot_document",
    "nsfw_suggestive",
    "nsfw_explicit",
    "ai_metadata",
    "ai_detected",
    "low_quality",
    "blur",
    "over_compressed",
    "too_large",
    "multi_frame",
    "possible_dup",
)

REASON_CODES: tuple[str, ...] = (
    "NON_IMAGE",
    "CORRUPT",
    "TRUNCATED",
    "ANIMATED",
    "ZERO_VARIANCE",
    "TOO_SMALL",
    "EXACT_DUP",
    "NEAR_DUP",
    "NO_MATCH",
    "RETAGGED",
    "KEYWORD_SUBSET",
    "MULTI_CONCEPT",
    "UNCERTAIN_CONCEPT",
    "FOLDER_UNHEALTHY",
    "WATERMARK",
    "TEXT_HEAVY",
    "NSFW",
    "AI_METADATA",
    "AI_DETECTED",
    "LOW_QUALITY",
    "REVIEW_REJECT",
    "UNRESOLVED_REVIEW",
)

ACTIONS: tuple[str, ...] = ("flag", "review", "reject")
# targets of `filters.nsfw.level_map`: what the model's own label stands for (docs/stages/S5-soft-flags.md)
NSFW_LEVEL_TARGETS: tuple[str, ...] = ("none", "nsfw_suggestive", "nsfw_explicit", "review")
RELATIONS: tuple[str, ...] = ("same", "parent", "child", "sibling", "related", "unrelated")
MANIFEST_EXTRA_COLUMNS: tuple[str, ...] = ("outcome", "reasons", "content_id", "run_id", "config_hash")

# protocol-bound: the loader kinds of the S2 GPU pass (`models.<id>.adapter`). Each is code in `curation.gpu_pass`;
# a model is never inferred from a file name, the profile names the kind (docs/stages/S2-gpu-pass.md).
GPU_ADAPTERS: tuple[str, ...] = (
    "siglip2_vision",
    "torchscript_descriptor",
    "hf_image_classifier",
    "pyiqa_metric",
    "siglip2_text",  # S3 (T-009): the text tower of the main embedding artifact, one embedding space with `siglip2_vision`
    "qwen3vl_embedding_vision",  # T-020a (A4): image side of Qwen3-VL-Embedding (one decoder serves both sides)
    "qwen3vl_embedding_text",  # T-020a (A4): its S3 query side, same checkpoint
)
# protocol-bound: the adapters that write a vector (`output_dim` is required for them, refused for the others), and the
# image/text pairs that share one embedding space: the S2 main-embedding adapter and the S3 adapter that must go with it.
GPU_VECTOR_ADAPTERS: tuple[str, ...] = (
    "siglip2_vision",
    "torchscript_descriptor",
    "siglip2_text",
    "qwen3vl_embedding_vision",
    "qwen3vl_embedding_text",
)
EMBEDDING_TEXT_PAIRS: dict[str, str] = {
    "siglip2_vision": "siglip2_text",
    "qwen3vl_embedding_vision": "qwen3vl_embedding_text",
}
# protocol-bound: adapters whose `input` block carries `max_pixels` and `system_prompt` (required there, refused elsewhere)
GPU_PROMPTED_ADAPTERS: tuple[str, ...] = ("qwen3vl_embedding_vision", "qwen3vl_embedding_text")
# protocol-bound: the query texts S3 can build for a concept (docs/stages/S3-concept-scores.md): its keywords joined, or
# its keywords joined with its description.
CONCEPT_QUERY_KINDS: tuple[str, ...] = ("name", "name_and_description")
# protocol-bound: where the files of a registry entry come from when they must be downloaded (decision 122): a
# Hugging Face repository at a pinned revision, or one pinned URL (a file the authors publish outside the hub).
GPU_SOURCES: tuple[str, ...] = ("huggingface", "url")
GPU_PRECISIONS: tuple[str, ...] = ("fp16", "bf16", "fp32")
GPU_RESIZES: tuple[str, ...] = ("squash", "short_side", "pad", "none")
GPU_COMPUTE: tuple[str, ...] = ("gpu", "cpu")
# protocol-bound: the approximate nearest-neighbour engines S4 implements (src/curation/dedup/search.py); a new engine adds its name here
DEDUP_INDEX_METHODS: tuple[str, ...] = ("faiss",)
# protocol-bound: how faiss places one index on several GPUs (`GpuMultipleClonerOptions.shard` false/true, N156)
DEDUP_GPU_LAYOUTS: tuple[str, ...] = ("replicate", "shard")

# protocol-bound: storage backend -> object-store URI schemes it accepts. The one registry: a new backend adds
# its scheme here and nowhere else. A backend without schemes stores data at a path.
STORAGE_BACKENDS: Mapping[str, tuple[str, ...]] = {"posix": (), "object": ("s3",)}
