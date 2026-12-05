"""Contract enumerations shared by the profile spec and the record schemas (contracts/README.md#enums).

One place, so the decision record, the manifest and the profile cannot disagree about a name.
"""

from __future__ import annotations

from collections.abc import Mapping

# protocol-bound (T-VLMFITID): a `vlm.stage.chunk_set` name is a short shard-id-safe token (letters, digits, `_`, `-`; a letter
# or digit first; not only digits). `vlm/chunk_sets.py` checks hand-built settings against the same pattern.
CHUNK_SET_MAX_LEN = 64
CHUNK_SET_PATTERN = r"(?!\d+$)[A-Za-z0-9][A-Za-z0-9_-]{0," + str(CHUNK_SET_MAX_LEN - 1) + "}"

# artifact-bound (T-CTXGEN, decision 326): the prompt and the answer schema the `concept_context` step implements
# (prompts/concept_context_v0.md, contracts/schemas/concept_context.v0.schema.json); a new wording or shape is a new id
CONTEXT_PROMPT_ID = "concept_context_v0"
CONTEXT_SCHEMA_ID = "concept_context.v0"
# protocol-bound: where a generated concept text goes (decision 326 point 5): a mirrored tree under the data root, or
# the info tree / dataset folder itself (never overwriting a file)
CONTEXT_OUTPUTS: tuple[str, ...] = ("export", "in_place")

OUTCOMES: tuple[str, ...] = ("keep", "no_match", "review", "reject", "duplicate", "non_image", "invalid")

# Protocol-bound S1 metadata mark names.
AI_MARKS: tuple[str, ...] = (
    "png_parameters",
    "png_prompt",
    "png_workflow",
    "exif_software",
    "xmp_digital_source_type",
    "c2pa",
)

FLAGS: tuple[str, ...] = (
    "watermark_slight",
    "watermark_medium",
    "watermark_obvious",
    "text_heavy",
    "screenshot_document",
    "nsfw_suggestive",
    "nsfw_explicit",
    *(f"ai_metadata_{mark}" for mark in AI_MARKS),
    "ai_detected",
    "low_quality",
    "blur",
    "over_compressed",
    "too_large",
    "multi_frame",
    "possible_dup",
    "metadata_invalid",  # S0 auxiliary metadata could not be interpreted; decoded pixels remain usable
    # T-NOREVIEW (decision 291): not a filter flag; S8 writes it on an occurrence it kept in doubt
    "uncertain",
)
# T-NOREVIEW: the doubt kinds of `decision.uncertain_action` (the `review_queue.queue_reason` values a doubt produces) and
# what each may do. `unprocessed` and `too_large` are not listed: an image never examined always goes to review.
DOUBT_KINDS: tuple[str, ...] = (
    "filter",
    "single_signal_reject",
    "uncertain_concept",
    "unrouted",
    "folder_unhealthy",
)
UNCERTAIN_ACTIONS: tuple[str, ...] = ("review", "keep_flagged")
# safety-bound: R-001 and decision 375: one agent `reject` never removes an image. `decision.reject_min_judges`, the
# number of independent judges that must reject, may not go below this floor (profile schema, settings and policy)
REJECT_MIN_JUDGES_FLOOR = 2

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
    *(f"AI_METADATA_{mark.upper()}" for mark in AI_MARKS),
    "AI_DETECTED",
    "LOW_QUALITY",
    "REVIEW_REJECT",
    "USER_REJECT",
    "UNRESOLVED_REVIEW",
    # decision 375: kept in doubt although a judge rejected it, until a second independent judge also rejects it
    "UNCONFIRMED_REJECT",
    # T-032 (decision 461): the per-folder probe's uses A (second absent signal), B (doubt flag) and C (doubt cleared)
    "PROBE_ABSENT",
    "PROBE_DOUBT",
    "PROBE_CONFIRMED",
)

# Protocol-bound: a review directory cannot alias a sibling's extension-bearing review artifact.
USER_REVIEW_FOLDER_PATTERN = r"[A-Za-z0-9_-]+"

ACTIONS: tuple[str, ...] = ("flag", "review", "reject")
# protocol-bound: the image format names a VLM backend may list as taken unchanged (vlm.backends.<name>.accepted_image_formats)
IMAGE_FORMAT_NAMES: tuple[str, ...] = ("jpeg", "png", "webp", "gif")
# protocol-bound: the `vlm.roles.<role>.sampling` keys; a backend lists the ones its request may carry in
# `vlm.backends.<name>.sampling_fields` (contracts/vlm-request.md)
SAMPLING_NAMES: tuple[str, ...] = (
    "temperature",
    "top_p",
    "top_k",
    "min_p",
    "presence_penalty",
    "frequency_penalty",
    "repetition_penalty",
    "seed",
    "stop",
)
# targets of `filters.nsfw.level_map`: what the model's own label stands for (docs/stages/S5-soft-flags.md)
NSFW_LEVEL_TARGETS: tuple[str, ...] = ("none", "nsfw_suggestive", "nsfw_explicit", "review")
# protocol-bound: what a level of the teacher's `nsfw_level` answer can mean as a flag (`review` is a fit outcome for a
# label that cannot be fitted, never a meaning of a teacher level)
TEACHER_NSFW_TARGETS: tuple[str, ...] = ("none", "nsfw_suggestive", "nsfw_explicit")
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
    "mistral_embedding_vision",
    "mistral_embedding_text",
    "onnx_detector",  # T-008c: a YOLO-style body-part detector in an ONNX file, run with onnxruntime (NudeNet v3)
    "onnx_text_detector",  # T-008b: a DB text detector (PP-OCRv6 det) in an ONNX file; writes the text-area fraction
)
# protocol-bound (T-008b): the adapters that run an ONNX file (`models.<id>.onnx` is required for them, refused for the others)
ONNX_ADAPTERS: tuple[str, ...] = ("onnx_detector", "onnx_text_detector")
# protocol-bound (T-008b): the adapter whose `input` block carries the no-padding resize keys and the channel order, and
# whose entry carries a `postprocess` block (required there, refused elsewhere)
TEXT_DETECTOR_ADAPTERS: tuple[str, ...] = ("onnx_text_detector",)
# protocol-bound (T-008b): the DB pre-processing vocabulary of the PaddleX source the detector was trained with
# (`limit_type`: how `limit_side_len` bounds the image) and the channel order of the model's input
TEXT_LIMIT_TYPES: tuple[str, ...] = ("max", "min", "resize_long")
CHANNEL_ORDERS: tuple[str, ...] = ("rgb", "bgr")
# protocol-bound (T-008b): how a probability map becomes the per-image text-area fraction (docs/stages/S2-gpu-pass.md)
TEXT_AREA_MODES: tuple[str, ...] = ("map", "boxes")
# protocol-bound (T-008b): the signals `filters.text_heavy.signal` can name, i.e. what S2 writes for that filter; the
# embedding probe and the VLM refiner would add their names here when they are built
TEXT_HEAVY_SIGNALS: tuple[str, ...] = ("text_area_ratio",)
# protocol-bound: the adapters that write a vector (`output_dim` is required for them, refused for the others), and the
# image/text pairs that share one embedding space: the S2 main-embedding adapter and the S3 adapter that must go with it.
GPU_VECTOR_ADAPTERS: tuple[str, ...] = (
    "siglip2_vision",
    "torchscript_descriptor",
    "siglip2_text",
    "qwen3vl_embedding_vision",
    "qwen3vl_embedding_text",
    "mistral_embedding_vision",
    "mistral_embedding_text",
)
EMBEDDING_TEXT_PAIRS: dict[str, str] = {
    "siglip2_vision": "siglip2_text",
    "qwen3vl_embedding_vision": "qwen3vl_embedding_text",
    "mistral_embedding_vision": "mistral_embedding_text",
}
# protocol-bound (T-020b): the fitted profile keys whose value is computed from the main embedding's scores (S3 concept
# scores and everything fitted on them). A fit record that adopts one names the embedding model it was fitted on, and
# the loader refuses it under another main model (rules.py `fitted_origin`). Prefixes of dotted keys.
EMBEDDING_FITTED_PREFIXES: tuple[str, ...] = ("concepts.health.", "router.")
# protocol-bound (T-RESID, P5): the fitted keys computed from the copy descriptor's (SSCD) scores; a fit record that adopts
# one names that model (`dedup_model`: model, repository, revision, file hashes), and the loader refuses a profile whose
# descriptor differs. Prefixes of dotted keys.
DEDUP_FITTED_PREFIXES: tuple[str, ...] = ("dedup.",)
# protocol-bound (T-RESID, T-DEVPROV Q3): the sentinels the fit mode produces (sentinels.py); `fit_from_bench` and
# `fit_from_pilot` have other producers. `curation.fit.overlay.FIT_WRITTEN_SENTINELS` is this value.
FIT_WRITTEN_SENTINELS: tuple[str, ...] = ("fit_from_gt", "fit_from_audit")
FIT_FROM_GT = FIT_WRITTEN_SENTINELS[0]  # protocol-bound: the ground-truth fit sentinel (`sentinels.py`)
# protocol-bound (T-VLMCAL, decision 513): the S7 calibration binding keys and `calibration_use` tokens, defined once here
# (the profile reads them; `curation.vlm.stage_calibration` and `curation.fit` import them)
VLM_ARTIFACT_KEY = "vlm.stage.calibration_artifact"
VLM_DIGEST_KEY = "vlm.stage.calibration_sha256"
VLM_USE_KEY = "vlm.stage.calibration_use"
USE_COLLECT, USE_ADJUDICATE = "collect", "adjudicate"
# protocol-bound: the fitted cuts on the probability scale of the VLM calibration file (`curation.fit.owned.SCALE_BOUND`)
VLM_CUT_KEYS: tuple[str, ...] = (
    "decision.vlm_present_p_min",
    "decision.vlm_absent_p_max",
    "decision.vlm_candidate_present_p_min",
    "decision.vlm_candidate_absent_p_max",
    "vlm.keyword_verification.p_min",
)
# protocol-bound: a fit record's `info` member {artifact name: canonical-body sha256 it wrote or froze}
CALIBRATOR_ARTIFACTS = "calibrator_artifacts"
# protocol-bound: adapters whose `input` block carries `max_pixels` and `system_prompt` (required there, refused elsewhere)
GPU_PROMPTED_ADAPTERS: tuple[str, ...] = ("qwen3vl_embedding_vision", "qwen3vl_embedding_text")
# protocol-bound (T-008c): the onnxruntime execution providers the adapter `onnx_detector` can request; the profile
# chooses one per model, a provider that did not load is refused (never a silent CPU run)
ONNX_PROVIDERS: tuple[str, ...] = ("cpu", "cuda")
# protocol-bound (T-008c): what a detector class counts as in the per-image NSFW signals of S2c; the profile maps every
# class of the artifact to one of them (`gpu_pass.heads.nudenet.class_levels`)
DETECTOR_LEVELS: tuple[str, ...] = ("ignore", "suggestive", "explicit")
# protocol-bound (T-008c): on which images the detector runs: every image, or those whose `nsfw_level` is high enough
NUDENET_RUN_ALL = "all"  # the mode with no gate (read by `curation.schedule`, rule R4)
NUDENET_RUN_MODES: tuple[str, ...] = (NUDENET_RUN_ALL, "nsfw_level_at_least")
# protocol-bound: the query texts S3 can build for a concept (docs/stages/S3-concept-scores.md): its keywords joined, or
# its keywords joined with its description.
CONCEPT_QUERY_KINDS: tuple[str, ...] = ("name", "name_and_description")
# protocol-bound: where the files of a registry entry come from when they must be downloaded (decision 122): a
# Hugging Face repository at a pinned revision, or one pinned URL (a file the authors publish outside the hub).
GPU_SOURCES: tuple[str, ...] = ("huggingface", "url")
GPU_PRECISIONS: tuple[str, ...] = ("fp16", "bf16", "fp32")
# `multiple_of` (T-008b): no padding, each side rounded to a multiple of `input.multiple_of` (the DB detector's stride)
GPU_RESIZES: tuple[str, ...] = ("squash", "short_side", "pad", "none", "multiple_of")
GPU_COMPUTE: tuple[str, ...] = ("gpu", "cpu")
# protocol-bound (T-030 Part 3, decision 425): when the S2 heads run (`gpu_pass.schedule.mode`). eager: every enabled
# slot on every content, before S3. lazy: the slots nothing before the election reads run after it, on representatives
SCHEDULE_EAGER = "eager"
SCHEDULE_LAZY = "lazy"
SCHEDULE_MODES: tuple[str, ...] = (SCHEDULE_EAGER, SCHEDULE_LAZY)
# protocol-bound: the approximate nearest-neighbour engines S4 implements (src/curation/dedup/search.py); a new engine adds its name here
DEDUP_INDEX_METHODS: tuple[str, ...] = ("faiss",)
# protocol-bound: how faiss places one index on several GPUs (`GpuMultipleClonerOptions.shard` false/true, N156)
DEDUP_GPU_LAYOUTS: tuple[str, ...] = ("replicate", "shard")

# protocol-bound: storage backend -> object-store URI schemes it accepts. The one registry: a new backend adds
# its scheme here and nowhere else. A backend without schemes stores data at a path.
STORAGE_BACKENDS: Mapping[str, tuple[str, ...]] = {"posix": (), "object": ("s3",)}
# protocol-bound: the filesystem names `storage.posix.filesystems` may list (decision 713); each maps to its native
# identity in `curation.storage.anchored` (Windows volume name, Linux statfs magic). `ext4` covers ext2/3/4 (one
# magic). Which of them a deployment accepts is the profile's choice.
POSIX_FILESYSTEMS: tuple[str, ...] = ("ntfs", "ext4", "tmpfs", "xfs", "btrfs", "nfs", "smb", "overlayfs")
