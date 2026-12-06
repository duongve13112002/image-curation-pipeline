"""The profile schema: every key of a full profile, its type, range and the sentinels it may carry.

Source of key names for the whole system (contracts/README.md#profile-contract). Where no document states a
rule for a key, only type and presence are validated (`Opaque` or a plain `Str`) and the gap is listed in the
task file; no range is invented. A key's owner stages are in `reads.py`, cross-field rules in `rules.py`.
"""

from __future__ import annotations

from typing import Any, cast

from curation.components import component_problem
from curation.review_paths import is_review_artifact_stem
from curation.sampler_limits import SAMPLE_S_MAX
from curation.source_mode import ROOT_LEVEL_IMAGES_RETIRED

from .enums import (
    ACTIONS,
    AI_MARKS,
    CHANNEL_ORDERS,
    CHUNK_SET_PATTERN,
    CONCEPT_QUERY_KINDS,
    CONTEXT_OUTPUTS,
    DEDUP_GPU_LAYOUTS,
    DEDUP_INDEX_METHODS,
    DETECTOR_LEVELS,
    DOUBT_KINDS,
    FLAGS,
    GPU_ADAPTERS,
    GPU_COMPUTE,
    GPU_PRECISIONS,
    GPU_RESIZES,
    GPU_SOURCES,
    IMAGE_FORMAT_NAMES,
    MANIFEST_EXTRA_COLUMNS,
    NSFW_LEVEL_TARGETS,
    NUDENET_RUN_MODES,
    ONNX_PROVIDERS,
    OUTCOMES,
    POSIX_FILESYSTEMS,
    REJECT_MIN_JUDGES_FLOOR,
    RELATIONS,
    SAMPLING_NAMES,
    SCHEDULE_MODES,
    STORAGE_BACKENDS,
    TEACHER_NSFW_TARGETS,
    TEXT_AREA_MODES,
    TEXT_HEAVY_SIGNALS,
    TEXT_LIMIT_TYPES,
    UNCERTAIN_ACTIONS,
    USER_REVIEW_FOLDER_PATTERN,
)
from .problems import Ctx
from .roles import RoleSpec
from .spec import INVALID, Bool, Const, Enum, Int, ListOf, MapOf, Num, Obj, Opaque, Spec, Str, Tagged, Union
from .yamlio import Node

FG, FB, FP, FA = "fit_from_gt", "fit_from_bench", "fit_from_pilot", "fit_from_audit"
PIN, DEP, DES, ASK = "pin_required", "deploy_required", "design_required", "ask_user"
# protocol-bound: the evidence features of the S6 calibrator (docs/stages/S6-router.md); the one list S6 and the fit
# read (`curation.router.settings.FEATURES`). T-REFINFO B5: the reference features of S3 `reference_scores`; decision 292
# (T-REFFALLBACK) lets only `router.reference.features` hold them, and the pair's branch (not a feature) says whether
# its concept has references
ROUTER_FEATURES = (
    "rank_fraction",
    "z",
    "margin",
    "proto_cos",
    "is_own",
    "ref_centroid_z",
    "ref_max_z",
    "ref_topm_z",
)
# T-REFFALLBACK: the B5 indicator a profile may no longer name (a concept's references choose the branch instead)
RETIRED_ROUTER_FEATURES = (
    (
        "has_references",
        "decision 292 scores a pair whose concept has references with router.reference (its own head and cuts) and "
        "every other pair with router.calibrator, so no feature marks it; remove it from the list",
    ),
)


def _router_feature() -> Enum:
    return Enum(values=ROUTER_FEATURES, retired=RETIRED_ROUTER_FEATURES)


def obj(
    *,
    _optional: tuple[str, ...] = (),
    _retired: dict[str, str] | None = None,
    _added: dict[str, str] | None = None,
    **fields: Spec,
) -> Obj:
    """An object spec whose keys are the keyword arguments. The meta parameters start with an underscore, which no
    profile key does, so every plain name (`optional`, `retired`, ...) stays free for a profile key."""
    return Obj(
        fields=dict(fields),
        optional=frozenset(_optional),
        retired=dict(_retired or {}),
        added=dict(_added or {}),
    )


def text(*sentinels: str, nullable: bool = False, fit_input: bool = False) -> Str:
    return Str(sentinels=sentinels, nullable=nullable, fit_input=fit_input)


class _ReviewFolder(Str):
    def _check(self, node: Node, path: str, ctx: Ctx) -> Any:
        folder = super()._check(node, path, ctx)
        if folder is INVALID:
            return INVALID
        problem = component_problem(folder, what=path)
        if problem is not None:
            ctx.error("name", path, node.mark, problem)
            return INVALID
        if is_review_artifact_stem(folder):
            ctx.error("name", path, node.mark, f"{folder!r} is reserved for a review artifact")
            return INVALID
        return folder


def integer(
    *sentinels: str,
    min: int | None = None,
    max: int | None = None,
    nullable: bool = False,
    fit_input: bool = False,
) -> Int:
    return Int(sentinels=sentinels, min=min, max=max, nullable=nullable, fit_input=fit_input)


def number(
    *sentinels: str,
    min: float | None = None,
    max: float | None = None,
    min_open: bool = False,
    max_open: bool = False,
    fit_input: bool = False,
) -> Num:
    return Num(
        sentinels=sentinels, min=min, max=max, min_open=min_open, max_open=max_open, fit_input=fit_input
    )


def fraction(*sentinels: str, lo_open: bool = False, hi_open: bool = False, fit_input: bool = False) -> Num:
    """A share in [0, 1]; an open end leaves its bound out ((0, 1] with `lo_open`, [0, 1) with `hi_open`)."""
    return number(*sentinels, min=0, max=1, min_open=lo_open, max_open=hi_open, fit_input=fit_input)


def enum(
    *values: str, sentinels: tuple[str, ...] = (), nullable: bool = False, fit_input: bool = False
) -> Enum:
    return Enum(values=values, sentinels=sentinels, nullable=nullable, fit_input=fit_input)


def names(item: Spec, min_items: int = 1) -> ListOf:
    return ListOf(item=item, min_items=min_items, unique=True)


def action() -> Enum:
    return enum(*ACTIONS)


def _filter(
    *,
    thresholds: dict[str, Spec] | None = None,
    actions: tuple[str, ...] = (),
    optional: tuple[str, ...] = (),
    **extra: Spec,
) -> Obj:
    fields: dict[str, Spec] = {"enabled": Bool()}
    fields.update(thresholds or {})
    fields.update(extra)
    if actions:
        fields["actions"] = Obj(fields={a: action() for a in actions})
    return Obj(fields=fields, optional=frozenset(optional))


def _backend() -> Obj:
    # base_urls: contracts/vlm-request.md makes it optional for the cloud providers (T-012a decides)
    return obj(
        _optional=("base_urls",),
        provider=enum("openai_compatible", "anthropic", "gemini"),
        base_urls=ListOf(item=Str(kind="url", sentinels=(DEP,)), min_items=1),
        # T-012a: which request dialect an openai_compatible engine speaks (field names differ between engines,
        # contracts/vlm-request.md); null for the cloud providers (rules.py `provider_fields`)
        dialect=enum("llama_server", "vllm", "openai_generic", sentinels=(DEP,), nullable=True),
        api_key_file=Str(kind="secret_path", nullable=True),
        model=Obj(
            fields={
                "id": text(DEP),
                "revision": text(PIN, DEP, nullable=True),
                "source": text(),
                "file": text(),
                "mmproj_file": text(),
            },
            # contracts/vlm-request.md: a local artifact is named only by a backend that loads one
            optional=frozenset({"source", "file", "mmproj_file"}),
        ),
        extra_headers=MapOf(value=text()),
        extra_body=MapOf(value=Opaque()),
        # T-012a follow-up: the image formats this backend takes as the original bytes (a deployment fact: one engine's
        # decoder takes no WebP, another's does); an image in any other format is sent as the role's re-encoded copy
        accepted_image_formats=Union(
            options=(ListOf(item=enum(*IMAGE_FORMAT_NAMES), min_items=1, unique=True),), sentinels=(DEP,)
        ),
        # T-ANTHFIX: the `sampling.*` keys this backend's API accepts (a provider fact: Claude API version 2026-10-21 takes
        # none of temperature, top_p, top_k). A role bound to the backend may set only these keys (null leaves a key
        # out); rules.py `role_sampling_allowed` and the loader refuse the rest, so no request relies on a runtime 400.
        sampling_fields=ListOf(item=enum(*SAMPLING_NAMES), unique=True),
        max_concurrency=integer(FB, DES, min=1),
        timeout_s=number(DES, min=0, min_open=True),
        # T-012a fix round 1: `retry_429_without_retry_after` says whether a rate-limit answer without `Retry-After`
        # is worth another counted call (N127: an Anthropic spend-cap 429 has none and keeps failing);
        # `max_retry_after_s` is the longest `Retry-After` the client waits, a longer one gives up without a send;
        # `jitter` (a fraction) spreads the waits of concurrent requests and processes.
        retries=obj(
            max=integer(DES, min=0),
            backoff_s=number(DES, min=0),
            retry_429_without_retry_after=Bool(),
            max_retry_after_s=number(DES, min=0),
            jitter=number(DES, min=0, max=1),
            # T-012b: the shape of the wait between two attempts, `backoff_s * n` or `backoff_s * 2 ** (n - 1)`
            # (PM decision pending user review: no shape was ever approved, the code used linear)
            backoff_shape=enum("linear", "exponential"),
        ),
        # T-012b: the call ledger's own retry when contenders refuse each other (R-A, R-B). A contention value, not a
        # provider error: it is separate from `retries` so that a fast local server with `retries.max: 0` or
        # `backoff_s: 0` cannot turn contention handling off. Example values, not measured (PM decision pending user
        # review).
        # T-RESOPT-VLM: `block_calls` ledger units reserved per admission (1 = one object per attempt, the original
        # protocol; k > 1 = one weighted object per k attempts, unused units returned when the client is done). The
        # maximum is protocol-bound: the 18-digit weight field of a ledger object name (`vlm.settings.MAX_BLOCK_CALLS`).
        admission=obj(
            max_tries=integer(min=1),
            pause_s=number(min=0, min_open=True),
            block_calls=integer(min=1, max=10**18 - 1),
        ),
        # T-012a fix rounds 1 and 2: the request-body fragment merged when reasoning.mode is off (Anthropic
        # `{thinking: {...}}`, Gemini `{generationConfig: {thinkingConfig: {...}}}`, an openai_generic top-level field).
        # Its value depends on the model (N127, N128, N129), so it is a profile value; null for the dialects whose
        # switch is `reasoning.template_kwargs_key` (rules.py `provider_fields`); the loader checks the leaves.
        thinking_off_wire=MapOf(value=Opaque(), min_items=1, sentinels=(DEP,), nullable=True),
        # T-012a, T-LOGPROBFB: token limit of every structured-answer request, direct or fallback (a first-token or
        # structured-answer role has max_tokens 1: the role's own limit is not used there)
        structured_max_tokens=integer(DES, min=1),
        capability_probe=Bool(),
        # T-LOGPROBFB: does the model behind this backend return token logprobs (a provider fact per model, N128): a
        # `score_first_token` role goes straight to the structured answer on `unsupported`, finds out at its first
        # request on `probe`, and refuses a response without logprobs on `supported`
        logprobs=enum("supported", "unsupported", "probe"),
        # T-CTXGEN: the largest sum of prepared image bytes (before base64) one request may carry; the client refuses a
        # larger request before it is counted. The providers state request-size limits (N198), so a deployment value
        max_request_image_bytes=integer(DEP, min=1),
        scoring_fallback=text(),
        unsupported_param_policy=text(),
        _added={
            "max_request_image_bytes": "add the largest sum of image bytes one request to this backend may carry "
            "(T-CTXGEN, N198)"
        },
    )


def _triple() -> Union:
    """Three per-channel numbers (normalisation mean or std), or null when the model normalises itself; the
    stage checks the count. `pin_required` until read from the model's own preprocessing file."""
    return Union(options=(ListOf(item=number(), min_items=3),), sentinels=(PIN,), nullable=True)


def _model_entry() -> Obj:
    """One artifact of the S2 registry (`models.<id>`, docs/model-storage.md): identity, files verified before
    load, and everything the loader needs. The values that come from the model's own files are artifact-bound and
    stay `pin_required` until the downloaded artifact is read."""
    return obj(
        _optional=("metric", "output_dim", "onnx", "postprocess", "platform", "licence"),
        adapter=enum(*GPU_ADAPTERS),
        # where a missing file is downloaded from (decision 122): `huggingface` = `repository` is a hub repository id,
        # `url` = `repository` is the one pinned file URL (a single-file model)
        source=enum(*GPU_SOURCES),
        # the model folder, used as is; null = the default folder `paths.models_dir/<model id>`, downloaded into when
        # its files are missing (a given folder is never downloaded into)
        path=Str(kind="project_dir", nullable=True),
        repository=text(PIN),
        revision=text(PIN),
        platform=names(text()),
        licence=text(),
        files=ListOf(
            item=obj(
                path=Str(
                    kind="any_path", sentinels=(PIN,), model_file=True
                ),  # relative to the model folder, containment checked by the stage
                size_bytes=integer(PIN, min=1),
                sha256=Str(sentinels=(PIN,), pattern=r"[0-9a-f]{64}"),
            ),
            min_items=1,
        ),
        precision=enum(*GPU_PRECISIONS),
        batch_size=integer(FB, min=1),
        vram_gb=number(
            FB, min=0
        ),  # declared working set at this batch size, measured by a smoke run; 0 only for `onnx.provider: cpu` (the stage checks)
        input=obj(
            _optional=(
                "max_pixels",
                "system_prompt",
                "multiple_of",
                "limit_side_len",
                "limit_type",
                "max_side_limit",
                "channel_order",
                "mistral_transform",
                "mistral_size",
            ),
            resize=enum(*GPU_RESIZES),
            size=integer(PIN, min=1, nullable=True),  # square side after resize; null for resize none
            resample=text(nullable=True),  # checked by the stage; text-only Mistral has no image resampler
            mean=_triple(),
            std=_triple(),
            mistral_transform=enum("keep_ratio", "squash", "center_crop"),
            mistral_size=integer(min=1),
            # T-020a: only the qwen3vl_embedding_* adapters (rules.py `prompted_input_keys`): the pixel budget of the
            # model's dynamic-resolution processor, and the system prompt that wraps every input (the model card's own)
            max_pixels=integer(PIN, min=1),
            system_prompt=text(PIN),
            # T-008b: only the adapter onnx_text_detector (rules.py `text_detector_entry`). Resize rule of the DB detector
            # (PaddleX `DetResizeForTest`): `limit_type` bounds the image by `limit_side_len`, `max_side_limit` caps the
            # long side, then each side is rounded to a multiple of `multiple_of` (no padding). `channel_order` is the
            # order the model was trained with (the S2 thumbnail is RGB). Artifact-bound: from the model's own source.
            multiple_of=integer(min=1),
            limit_side_len=integer(min=1),
            limit_type=enum(*TEXT_LIMIT_TYPES),
            max_side_limit=integer(min=1),
            channel_order=enum(*CHANNEL_ORDERS),
        ),
        metric=text(),  # the pyiqa metric name; only the pyiqa_metric adapter takes it
        output_dim=integer(
            PIN, min=1
        ),  # vector width of the embedding adapters, checked against the real output
        # T-008c: how onnxruntime runs the model; required by the adapter onnx_detector and refused by the others
        # (the stage checks). `provider` cpu or cuda; `intra_op_threads` is a resource bound of the CPU provider
        onnx=obj(
            provider=enum(*ONNX_PROVIDERS), intra_op_threads=integer(min=1), inter_op_threads=integer(min=1)
        ),
        # T-008b: DB post-processing of the text detector (artifact-bound values of its inference.yml, PaddleX
        # `DBPostProcess`); required by the adapter onnx_text_detector and refused by the others (the stage checks).
        # `area_mode` map: the share of the probability map above `binarize_thresh`; boxes: the union of the unclipped
        # boxes of the contours that pass `box_thresh` and `min_box_side`
        postprocess=obj(
            binarize_thresh=number(min=0, max=1, min_open=True, max_open=True),
            box_thresh=number(min=0, max=1),
            unclip_ratio=number(min=0, min_open=True),
            min_box_side=number(min=0, min_open=True),
            max_candidates=integer(min=1),
            area_mode=enum(*TEXT_AREA_MODES),
        ),
    )


def _near_dup_transform_variants() -> dict[str, Obj]:
    return {
        # `resample` names a resampling filter of the image library; the builder checks it against the installed one
        "resize": obj(
            op=enum("resize"), scale=number(min=0, max=1, min_open=True, max_open=True), resample=text()
        ),
        "reencode": obj(op=enum("reencode"), format=text(), quality=integer(min=1, max=100)),
        "crop": obj(op=enum("crop"), keep_fraction=number(min=0, max=1, min_open=True, max_open=True)),
    }


def _defect_variants() -> dict[str, Obj]:
    """The entries of `ground_truth.scenarios.defect_positives.defects` (T-SYNTH): a transform, its strength
    parameters and the label level the entry stands for. Kind-specific fields are checked by the builder's loader."""
    blur_levels = enum("mild", "severe")
    return {
        "blur": obj(
            _optional=("radius", "length_px", "angle_degrees"),
            op=enum("blur"),
            kind=enum("gaussian", "motion"),
            level=blur_levels,
            radius=number(min=0, min_open=True),
            length_px=integer(min=2),
            angle_degrees=number(),
        ),
        "reencode": obj(
            op=enum("reencode"), level=blur_levels, format=text(), quality=integer(min=1, max=100)
        ),
        "watermark": obj(
            op=enum("watermark"),
            kind=enum("text"),
            level=enum("slight", "medium", "obvious"),
            texts=ListOf(item=text(), min_items=1),
            font_size_fraction=number(min=0, max=1, min_open=True, max_open=True),
            opacity=number(min=0, max=1, min_open=True),
            position=enum("center", "top_left", "top_right", "bottom_left", "bottom_right", "random"),
            rotation_degrees=number(),
            color=ListOf(item=integer(min=0, max=255), min_items=3),
        ),
    }


def _benchmarks() -> Obj:
    """`ground_truth.benchmarks` (T-SYNTH, decision 222): downloaded benchmarks as a labelled source."""
    return obj(
        _optional=("kwentar", "pita", "unsafebench"),
        # T-NSFWFIT (decision 228): UnsafeBench as an NSFW label source. `files.dev` and `files.test` are the dataset's own
        # split files; `label_rules` map a (category, safety label) pair to a target (first match wins, category null =
        # any); `nsfw_explicit` is refused (a binary label cannot show that split)
        unsafebench=obj(
            source_id=text(),
            manifest=Str(kind="relative"),
            files=obj(
                dev=obj(path=Str(kind="relative"), manifest_file=text()),
                test=obj(path=Str(kind="relative"), manifest_file=text()),
            ),
            columns=obj(image=text(), safety_label=text(), category=text(), group_text=text(), origin=text()),
            label_rules=ListOf(
                item=obj(
                    category=text(nullable=True),
                    safety_label=text(),
                    target=enum("none", "nsfw_suggestive", "exclude"),
                ),
                min_items=2,
            ),
        ),
        kwentar=obj(
            source_id=text(),
            root=Str(kind="relative"),
            checksums=Str(kind="relative"),
            dev_fraction=number(min=0, max=1, min_open=True, max_open=True),
            seed=integer(min=0),
            # class folder -> its blur level (`none` = negatives), the file-name suffix that marks it, and the other
            # fields its files are labelled clean for
            classes=MapOf(
                value=obj(
                    level=enum("none", "mild", "severe"),
                    suffix=text(),
                    clean_fields=ListOf(item=enum("compression", "watermark"), min_items=0, unique=True),
                )
            ),
        ),
        pita=obj(
            source_id=text(),
            root=Str(kind="relative"),
            manifest=Str(kind="relative"),
            manifest_key=text(),
            level=enum("slight", "medium", "obvious"),
            max_images=integer(min=1),
            dev_fraction=number(min=0, max=1, min_open=True, max_open=True),
            seed=integer(min=0),
        ),
    )


def _review_provider() -> Obj:
    """One agent CLI of `review.agents.providers` (T-013c). `command` is an argv template (no shell): an element may
    hold the placeholders `{prompt}`, `{prompt_file}`, `{sheet}`, `{model}`, `{effort}` and `{work_dir}` (review/agent_settings.py)."""
    return obj(
        agent=text(),  # written verbatim into `verdicts.agent`; matched against `exclude_agents` (R-007)
        annotator_aliases=ListOf(
            item=text(), min_items=0, unique=True
        ),  # other `annotator` strings it writes under
        command=ListOf(item=text(), min_items=1),
        stdin=enum("prompt", "none"),
        answer_key=text(nullable=True),  # null: stdout is the answer; else a key of a JSON object on stdout
        # T-REVRUN: null checks no envelope; else the CLI's own status (and refused tool calls) must be clean before the
        # answer is read; needs `answer_key` (the envelope is the object around it)
        envelope=Obj(
            nullable=True,
            fields={
                "status_key": text(),
                "ok_values": ListOf(item=text(), min_items=1),
                "denied_key": text(nullable=True),
                # T-P3B: what a missing denied key means (`ignore`: nothing was refused; `fail`: the attempt fails);
                # null exactly when `denied_key` is null
                "denied_absent": enum("ignore", "fail", nullable=True),
            },
        ),
        # T-P3B: null checks no stderr; else a stderr that holds this text (case-folded) fails the attempt
        stderr_fail_text=text(nullable=True),
        model=text(),
        effort=text(nullable=True),
        timeout_s=number(min=0, min_open=True),
        concurrency=integer(min=1),
        call_budget=integer(min=0),  # CLI calls the provider may start for the run, retries included
        retries=integer(min=0),  # extra attempts of a batch whose answer failed (each one spends budget)
        _added={
            "envelope": "write `envelope: null` to check no envelope, or {status_key, ok_values, denied_key, denied_absent}",
            "stderr_fail_text": "write `stderr_fail_text: null` to check no stderr, or the text whose presence fails an attempt",
        },
    )


def _scenarios() -> Obj:
    inst = integer(min=1)
    frac = fraction(lo_open=True)

    def scenario(**params: Spec) -> Obj:
        # T-REFINFO B5: `reference_images` (optional, int >= 1) on every scenario: gold images per crawl folder moved
        # into its reference folder and banned from every row of the scenario (docs/stages/G-ground-truth.md)
        fields: dict[str, Any] = {  # Any: the field specs only, never a meta parameter of `obj`
            "enabled": Bool(),
            "instances": inst,
            "reference_images": integer(min=1),
            **params,
        }
        return obj(_optional=("reference_images",), **fields)

    return obj(
        _optional=("defect_positives",),
        merged_folders=scenario(folders_per_merge=integer(min=2)),
        wrong_folder=scenario(images_moved_fraction=frac),
        split_folder=scenario(parts=integer(min=2)),
        near_duplicates=scenario(
            copies_fraction=frac,
            copies_per_image=integer(min=1),
            transforms=ListOf(item=Tagged(tag="op", variants=_near_dup_transform_variants()), min_items=1),
        ),
        no_text_file=scenario(folders_fraction=frac),
        csv_mapping=scenario(folders_fraction=frac, write_text_files=Bool()),
        free_style_mix=scenario(folders_fraction=frac),
        composite_receives_single=scenario(images_moved_fraction=frac),
        composite_split_by_keyword=scenario(),
        shared_keyword_folders=scenario(),
        # T-SYNTH (decision 221): labelled defect copies of gold images (blur, compression, watermark); may be left out
        defect_positives=scenario(
            images_fraction=frac,
            defects=ListOf(item=Tagged(tag="op", variants=_defect_variants()), min_items=1),
        ),
        # decision 86: one simulated crawl, the steps chained on one working copy in the listed order; parameter
        # names are those of the single scenarios
        composed_crawl=scenario(
            steps=ListOf(
                item=enum(
                    "merged_folders", "wrong_folder", "split_folder", "near_duplicates", "free_style_mix"
                ),
                min_items=1,
                unique=True,
            ),
            folders_per_merge=integer(min=2),
            images_moved_fraction=frac,
            parts=integer(min=2),
            copies_fraction=frac,
            copies_per_image=integer(min=1),
            transforms=ListOf(item=Tagged(tag="op", variants=_near_dup_transform_variants()), min_items=1),
            folders_fraction=frac,
        ),
    )


def build_profile_spec() -> Obj:
    """The full-profile schema. `extends` and `overlay_of` are consumed by the loader and are not keys here."""
    posix_or_object = tuple(STORAGE_BACKENDS)
    return obj(
        _optional=("pvc", "fitted", "aesthetic"),
        schema_version=Const(value=1),  # artifact-bound: the schema generation this file describes
        status=enum("template", "ready"),
        purpose=enum("production", "smoke"),
        deployment=obj(
            where=enum("k8s_job", "server", "local", sentinels=(DEP,)),
            gpu_pods=text(DEP),
            agent_runs_kubectl=Bool(),
        ),
        input=obj(
            sources=ListOf(
                min_items=1,
                item=obj(
                    id=Str(kind="filename"),
                    root=Str(kind="location_input", sentinels=(DEP,)),
                    mode=enum("folder", "free_style"),
                    concept_csv=Union(
                        options=(enum("auto"), Str(kind="relative")),
                        nullable=True,
                    ),
                    # T-REFINFO B2 (decision 274): a read-only tree mirroring the folders, with concept text files and
                    # reference folders only; null = none; folder mode only, disjoint from `root` and the data root
                    info_root=Str(kind="location_input", nullable=True),
                    _added={
                        "info_root": "add `info_root: null` to this source for no info tree, or the tree's path"
                    },
                ),
            ),
            folder_mode=obj(
                concept_text_file=obj(
                    enabled=Bool(),
                    names=ListOf(item=Str(kind="filename"), min_items=1, unique=True),
                    encoding=text(),
                ),
                concept_csv=obj(
                    auto_name=Str(kind="filename"),
                    encoding=text(),
                    header=Bool(),
                    folder_column=integer(min=1),
                    name_column=integer(min=1),
                    description_column=integer(min=1),
                    name_column_enabled=Bool(),
                ),
                # decisions 273, 274: a subfolder of a concept folder with this name (compared after `keyword_compare`)
                # holds trusted reference images of the concept: not a concept, never curated, never in the manifest
                reference_folder=obj(
                    enabled=Bool(),
                    name=Str(kind="filename"),
                    max_images=integer(min=1, nullable=True),  # null: every reference is used
                    order=enum("natural", "diverse"),
                ),
                keyword_separator=text(),
                folder_name_format=enum("spaces", "verbatim"),
                keyword_compare=obj(
                    unicode_normalization=enum("NFC", "NFD", "NFKC", "NFKD"),
                    case_fold=Bool(),
                ),
                csv_match=obj(
                    by=names(enum("relative_folder_path", "leaf_name")),
                    unicode_normalization=enum("NFC", "NFD", "NFKC", "NFKD"),
                    trim=Bool(),
                ),
                precedence=names(enum("text_file", "csv", "folder_name")),
                # T-CTXGEN (decisions 326, 330): a folder-mode concept folder with no concept text file and no mapping-CSV
                # row gets a text written by `vlm.roles.context_writer` from its first `reference_images` references
                # (with a reference folder) or its first `folder_images` images; `output` export (a mirrored tree
                # under the data root, `export_dir`) or in_place (never overwriting); `block_folders` folders per
                # resumable block; `max_calls` this step's own cap on requests sent (besides vlm.budget_calls); `failed_reasks`
                # re-asks of a folder whose answer was unusable
                create_context=obj(
                    enabled=Bool(),
                    reference_images=integer(min=1),
                    folder_images=integer(min=1),
                    output=enum(*CONTEXT_OUTPUTS),
                    export_dir=Str(kind="filename", writable=True, data_rooted=True),
                    block_folders=integer(min=1),
                    max_calls=integer(ASK, min=0),
                    failed_reasks=integer(min=0),
                ),
                _added={
                    "create_context": "add `create_context` (decision 326; `enabled: false` keeps every concept text "
                    "as it is)"
                },
                _retired={
                    "root_level_images": ROOT_LEVEL_IMAGES_RETIRED,
                },
            ),
            listing=obj(decode_to_detect=Bool(), exclude_concept_files=Bool()),
        ),
        paths=obj(
            models_dir=Str(kind="project_dir", writable=True),
            # every model library's cache (Hugging Face, torch, ...) lives below this folder, never in a home folder
            cache_dir=Str(kind="project_dir", writable=True),
            thumb_long_side=integer(FB, min=1),
            thumb_jpeg_quality=integer(FB, min=1, max=100),
            # How a non-RGB image becomes the 8-bit RGB working image and thumbnail (T-006/T-007): a representation
            # choice compared in experiment A8, not a fitted threshold, so it has no sentinel.
            thumb_color=obj(
                alpha=enum("composite", "discard"),
                background_rgb=ListOf(item=integer(min=0, max=255), min_items=3),
                icc=enum("to_srgb", "ignore"),
            ),
            # Encoder choices of the S1 thumbnail and working-size resize (T-006/T-007, experiment A8); the names are
            # validated by the stage against what the installed Pillow accepts, so the model holds plain text.
            thumb_resample=text(),
            thumb_jpeg_subsampling=text(),
        ),
        runtime=obj(
            teardown_timeout_s=number(DEP, min=0, min_open=True),
            _optional=("adopt_stale_config",),
            gpus=Union(options=(enum("auto"), ListOf(item=integer(min=0), min_items=1, unique=True))),
            vram_budget_gb=number(DEP, min=0, min_open=True),
            vram_check=obj(
                before=Bool(),
                after_must_match_baseline=Bool(),
                tolerance_mb=number(
                    DES, min=0
                ),  # growth over the baseline that still counts as "back to baseline"
                wait_timeout_s=number(DES, min=0),  # how long a busy GPU is waited for before the run refuses
                poll_s=number(DES, min=0, min_open=True),  # pause between two looks at a busy GPU
                query_timeout_s=number(DES, min=0, min_open=True),  # bound of one nvidia-smi call
            ),
            cpu_workers=Union(options=(enum("auto", fit_input=True), integer(min=1)), sentinels=(FB,)),
            parallel_stages=Bool(),
            resume=Bool(),
            shard_size=integer(FB, min=1),
            retry_limit=integer(DES, min=0),
            # a resume redoes a committed decode shard that holds a transient `unprocessed` row (T-006/T-007)
            redo_undecided_shards=Bool(),
            # state stage names whose committed shards survive a config-only change (T-ADOPTSTALE, decision 265)
            adopt_stale_config=ListOf(item=text()),
        ),
        storage=obj(
            map_timeout_s=number(DEP, min=0, min_open=True),
            claim_lease_s=number(DEP, min=0, min_open=True),
            data_root=Str(kind="location_data", sentinels=(DEP,)),
            backend=enum(*posix_or_object),
            object=obj(
                endpoint_url=Str(kind="url", sentinels=(DEP,)),
                region=text(DEP),
                url_style=enum("path", "virtual", sentinels=(DEP,)),
                credentials=obj(key_file=Str(kind="secret_path", sentinels=(DEP,))),
                tls=obj(verify=Bool(), ca_bundle=Str(kind="any_path", sentinels=(DEP,), nullable=True)),
                probes=obj(range_get=Bool(), multipart_copy=Bool(), list_v2=Bool(), read_after_write=Bool()),
                multipart=obj(threshold_mb=integer(min=1), part_mb=integer(FB, min=1)),
                request_retries=obj(max=integer(DES, min=0), backoff_s=number(DES, min=0)),
                timeouts=obj(
                    connect_s=number(DES, min=0, min_open=True), read_s=number(DES, min=0, min_open=True)
                ),
            ),
            scratch=obj(
                tier=enum("node_local", "pvc_rwx", sentinels=(FB,)),
                path=Str(kind="data_path", sentinels=(DEP,)),
                max_gb=number(DEP, min=0, min_open=True),
                evict=enum(
                    "lru"
                ),  # protocol-bound: docs/storage-backends.md section Interface (least recently used)
                one_writer_per_file=Bool(),
                claim_stale_s=number(DES, min=0, min_open=True),
                claim_poll_s=number(DES, min=0, min_open=True),  # a waiter's wait between looks at a claim
            ),
            read=obj(
                parallel_reads=integer(FB, min=1),
                prefetch_shards=integer(FB, min=1),
                range_read_mb=integer(FB, min=1),
                cache=enum("scratch", "direct"),
            ),
            write=obj(
                commit=enum("manifest_last"),  # protocol-bound: contracts/README.md commit protocol
                shard_target_mb=integer(FB, min=1),
                key_prefix_spread=enum("shard_id", "none"),
                parallel_writes=integer(FB, min=1),
                orphan_min_age_s=number(DES, min=0, min_open=True),
            ),
            posix=obj(
                replace_retries=obj(max=integer(DES, min=0), backoff_s=number(DES, min=0)),
                # decision 713: the filesystems an anchored write accepts (storage/anchored.py); others are refused
                filesystems=names(enum(*POSIX_FILESYSTEMS)),
                _added={
                    "filesystems": "add the filesystems writes may use, e.g. [ntfs, ext4, tmpfs, xfs, btrfs] "
                    "(decision 713; nfs, smb and overlayfs only when you list them)"
                },
            ),
            capabilities=enum("probed_at_start"),  # protocol-bound: docs/storage-backends.md section 2
        ),
        pvc=obj(
            access_mode=enum("ReadWriteOnce", "ReadOnlyMany", "ReadWriteMany", "ReadWriteOncePod"),
            mount_path=Str(kind="any_path", sentinels=(DEP,)),
            backend_fs=enum("probed_at_start", "nfs", "cephfs", "other"),
            shared_with=ListOf(item=text(), min_items=1, unique=True),
        ),
        integrity=obj(
            max_image_pixels=integer(min=1),
            decode_fallbacks=ListOf(item=enum("vips", "opencv"), unique=True),
            animated_formats=names(enum("gif", "apng", "webp")),
            other_multi_frame=text(),
            min_side_px=integer(FG, min=1, fit_input=True),
            # per-file decode deadline in seconds: a resource bound, not a fitted threshold
            decode_time_limit_s=number(min=0, min_open=True),
            # seconds a spawned decode worker may take to report ready before it is killed (a resource bound)
            worker_start_timeout_s=number(min=0, min_open=True),
            max_file_bytes=integer(min=1),  # a larger file is hashed but not decoded (status unprocessed)
        ),
        features=obj(phash_bits=integer(min=1), working_size_long_side=integer(FG, min=1)),
        # S2 model registry (T-008): one entry per artifact, referenced by `embedding.*` and `gpu_pass.heads.*`
        models=MapOf(value=_model_entry(), min_items=1),
        # decision 122: a model with no folder given is looked for in its default folder and only then downloaded
        model_store=obj(
            download=obj(
                enabled=Bool(),  # false: an offline server (R-038); a missing file fails with the list to upload
                max_total_gb=number(
                    DEP, min=0, min_open=True
                ),  # cap on the bytes one run may download (decision 87)
                hub_endpoint=Str(
                    kind="url", sentinels=(DEP,)
                ),  # base URL of the hub (a mirror, or a test server)
                token_key_file=Str(
                    kind="secret_path", sentinels=(DEP,), nullable=True
                ),  # a file under .secrets/ holding the hub token, for gated models; null = no token
                block_kb=integer(min=1),  # bytes read from the network and written per step
                parallel_files=integer(
                    min=1
                ),  # files fetched at the same time (independent work runs concurrently)
                timeouts=obj(
                    connect_s=number(DES, min=0, min_open=True), read_s=number(DES, min=0, min_open=True)
                ),
                retries=obj(max=integer(DES, min=0), backoff_s=number(DES, min=0)),
                claim=obj(
                    stale_s=number(
                        DES, min=0, min_open=True
                    ),  # a claim its owner has not refreshed this long belongs to a dead owner (the owner's heartbeat runs every stale_s / 4, whatever the network does)
                    poll_s=number(DES, min=0, min_open=True),  # a waiter's pause between two looks
                    wait_timeout_s=number(
                        DES, min=0, min_open=True
                    ),  # a waiter refuses after this long; must exceed stale_s + poll_s
                ),
            ),
        ),
        embedding=obj(
            # `chosen` and `copy_descriptor.model` are keys of `models`; `candidates` are the bake-off names (A4)
            main_model=obj(candidates=names(text()), chosen=text(FG, fit_input=True)),
            concept_queries=names(enum(*CONCEPT_QUERY_KINDS)),
            query_pooling=enum("max", "mean", sentinels=(FG,), fit_input=True),
            # T-020a: system prompt of the query side for an instruction-aware text tower (qwen3vl_embedding_text);
            # null = the model's default prompt (`models.<text>.input.system_prompt`), i.e. the raw concept text
            query_instruction=text(nullable=True),
            # T-020a: the A4 bake-off (`python -m curation.embedding_eval`): scored scenario kind, the primary metric
            # (level and k, declared before the run), the k values and concept query forms reported, the paired bootstrap
            # T-020b: `primary.siblings` count (the pre-registered metric: the image's other gold keywords compete) or
            # exclude (they are removed from the competitors, keyword level only); `verdict_on` pooled (every scored
            # unit) or unpinned (only the folders added after the pinned split, ground_truth.split.pinned)
            bakeoff=obj(
                _optional=("language",),
                scenario=text(),
                primary=obj(
                    level=enum("keyword", "concept"), k=integer(min=1), siblings=enum("count", "exclude")
                ),
                verdict_on=enum("pooled", "unpinned"),
                top_ks=names(integer(min=1)),
                query_forms=ListOf(
                    item=obj(kinds=names(enum(*CONCEPT_QUERY_KINDS)), pooling=enum("max", "mean")),
                    min_items=1,
                ),
                bootstrap=obj(resamples=integer(min=1), seed=integer(min=0)),
                language=obj(
                    model_path=text(PIN),
                    model_size=integer(PIN, min=1),
                    model_sha256=text(PIN),
                    labels=Union(options=(enum("model"), names(text(PIN)))),
                    min_probability=Num(min=0, max=1, min_open=True, max_open=True, nullable=True),
                    probability_evidence=text(nullable=True),
                ),
            ),
            copy_descriptor=obj(model=text()),
        ),
        gpu_pass=obj(
            compute=enum(*GPU_COMPUTE),  # gpu: runtime.gpus; cpu: tests and small runs, never a fallback
            cpu_processes=integer(min=1),  # worker processes when compute is cpu
            decode_threads=integer(min=1),  # thumbnail decode threads inside one worker
            prefetch_batches=integer(min=1),  # decoded batches queued ahead of the model
            prepared_buffer_mb=integer(min=1),  # per-worker MiB for the multi-group shared prepared shard
            # T-S2OVERLAP: CPU-provider ONNX heads run beside the other models; 0 = the serial order
            cpu_head_workers=integer(min=0),
            # T-030: parent `nvidia-smi` utilization sampling interval; null = no sampler (timing evidence only)
            profiling=obj(sample_s=Num(min=0, min_open=True, max=SAMPLE_S_MAX, nullable=True)),
            # T-030 Part 3 (decision 425): eager = every slot before S3; lazy = the late slots after the election
            schedule=obj(mode=enum(*SCHEDULE_MODES)),
            shard_timeout_s=number(DES, min=0, min_open=True),  # one shard held longer kills its worker
            worker_stop_s=number(
                DES, min=0, min_open=True
            ),  # a worker still alive this long after its stop message is killed (the graceful window)
            # T-GPUSTART (decision 520): admission to adoption of one worker (also the sampler spawn)
            worker_start_timeout_s=number(DEP, min=0, min_open=True),
            # T-GPUSTART: kill or exit to reaped, relay drained and VRAM back within tolerance (also S4's VRAM return)
            worker_exit_timeout_s=number(DEP, min=0, min_open=True),
            heads=obj(
                iqa=obj(enabled=Bool(), model=text()),
                nsfw_level=obj(enabled=Bool(), model=text()),
                watermark_p=obj(enabled=Bool(), model=text(), positive_label=text(PIN)),
                # T-008c (decision 143): the second NSFW model. `class_levels` maps every detector class to a level;
                # the class names are checked against the artifact at load. `run_on.mode` all: every image
                # (`min_nsfw_level` null); nsfw_level_at_least: only images whose `nsfw_level` reaches `min_nsfw_level`
                # T-008b (decision 142): the text-area fraction of the PP-OCRv6 detector (adapter onnx_text_detector); the
                # method is the model named here, S5 reads the signal through `filters.text_heavy.signal`
                text_area_ratio=obj(enabled=Bool(), model=text()),
                nudenet=obj(
                    enabled=Bool(),
                    model=text(),
                    class_levels=MapOf(value=enum(*DETECTOR_LEVELS), min_items=1),
                    run_on=obj(
                        mode=enum(*NUDENET_RUN_MODES),
                        min_nsfw_level=Num(sentinels=(FG,), min=0, nullable=True),
                    ),
                ),
            ),
        ),
        concepts=obj(
            top_k=integer(DES, min=1),
            text_model=text(),  # a key of `models` whose adapter is the text twin of the main model's adapter (enums.EMBEDDING_TEXT_PAIRS); same repository and revision as the main model
            query_text=obj(
                keyword_join=text(),  # joins the keywords of a concept into its `name` query
                description_join=text(),  # joins the name and the description into the `name_and_description` query
                lowercase=Bool(),  # the text encoder was trained on lowercased text (N008): lowercase every query
            ),
            stats=obj(
                mad_scale=number(min=0, min_open=True),  # z = (s - median) / (mad_scale * MAD)
                concept_block=Union(
                    options=(enum("auto"), integer(min=1))
                ),  # concepts per statistics pass; auto: as many as host_memory_gb holds
                host_memory_gb=number(
                    DES, min=0, min_open=True
                ),  # RAM one statistics block may hold (a deployment resource bound, set by the machine)
            ),
            run=obj(
                compute=enum(*GPU_COMPUTE),  # gpu: runtime.gpus; cpu: tests and small runs, never a fallback
                cpu_processes=integer(min=1),  # worker processes when compute is cpu
                score_block=integer(min=1),  # images per matrix product (a resource bound)
                shard_timeout_s=number(DES, min=0, min_open=True),  # one task held longer kills its worker
                worker_stop_s=number(
                    DES, min=0, min_open=True
                ),  # a worker alive this long after stop is killed
                worker_start_timeout_s=number(DEP, min=0, min_open=True),  # T-GPUSTART: admission to adoption
                # T-GPUSTART: kill or exit to reaped, VRAM back
                worker_exit_timeout_s=number(DEP, min=0, min_open=True),
                overlap=Bool(),  # true: every S3 node starts when what it reads is done; false: one node at a time
                parent_threads=integer(
                    min=1
                ),  # threads of the parent-side S3 steps (resume checks, parent shards)
            ),
            health=obj(coherence_rank_fraction=fraction(FG, lo_open=True), min_coherence=fraction(FG)),
            # T-032 (decision 461): the per-folder linear probe on the frozen S2 vectors (docs/stages/S3-concept-scores.md)
            probe=obj(
                enabled=Bool(),  # false: no probe stage runs, S6 and S8 decide as before T-032
                # gpu: the devices of runtime.gpus (one or several); cpu: cpu_processes
                compute=enum(*GPU_COMPUTE),
                cpu_processes=integer(min=1),
                population_cache_max_bytes=integer(min=1),
                precision=enum("float32", "float64"),  # the solver's floating-point width
                folds=integer(min=2),  # cross-fit folds (near-duplicate clusters stay in one fold)
                min_positives=integer(min=1),  # training positives a fold model needs; fewer: null scores
                negatives_per_concept=integer(min=1),  # sampled from other folders (never all pairs, R-032)
                l2=number(min=0, min_open=True),
                max_iter=integer(min=1),  # past it without convergence the block fails (never a silent model)
                tolerance=number(min=0, min_open=True),  # largest absolute gradient component at convergence
                seed=integer(min=0),
                concept_block=integer(min=1),  # concepts per worker task and shard (a memory bound)
                calibrator_artifact=Str(kind="filename", writable=True, data_rooted=True),
                # T-032X (decision 473 arm a): extra negatives from the members of the nearest other concepts (member
                # centroids, searched with concepts.tree.search: exact below its cut, FAISS at or above); count 0 is off
                hard_negatives=obj(count=integer(min=0), neighbors=integer(min=1)),
            ),
            # T-REFINFO B3: a reference is `far` when its leave-one-out robust z is below -outlier_z; until fitted no
            # reference gets a `far` verdict (listed with its statistics, never dropped)
            references=obj(
                outlier_z=number("fit_from_reference_outliers", min=0, min_open=True),
                # T-REFINFO B4: `ref_topm` is the mean of an image's top_m cosines to a concept's selected references
                top_m=integer(DES, min=1),
                # T-REFINFO B4: never all pairs (R-032): exact blocked search below exact_below_references selected
                # reference vectors of a source, FAISS at or above it; candidates are rescored exactly
                ann=obj(
                    # nearest references per image; their concepts become candidates
                    neighbors=integer(DES, min=1),
                    # compared with the source's selected references
                    exact_below_references=integer(DES, min=0),
                    index=obj(
                        factory=text(DES),  # FAISS index_factory string
                        nprobe=integer(DES, min=1),
                        # rows the index is trained on (at most the reference count)
                        train_rows=integer(DES, min=1),
                    ),
                ),
            ),
            tree=obj(
                neighbors=integer(DES, min=1),
                relations=names(enum(*RELATIONS)),
                role=Str(kind="filename"),
                agent_review=Bool(),  # false: contradictions are marked and reported, no review batch is written
                search=obj(
                    method=enum(
                        *DEDUP_INDEX_METHODS
                    ),  # the approximate engine used at or above exact_below_concepts
                    exact_below_concepts=integer(
                        DES, min=0
                    ),  # compared with the concept count; below it the search is exact and blocked
                    block_rows=integer(
                        DES, min=1
                    ),  # rows per block of the exact product (a memory bound: block_rows squared floats)
                    index=obj(
                        factory=text(DES),  # FAISS index_factory string
                        nprobe=integer(DES, min=1),
                        train_rows=integer(
                            DES, min=1
                        ),  # rows the index is trained on (at most the concept count)
                    ),
                ),
                pair_block=integer(
                    DES, min=1
                ),  # concept pairs per shard: after a budget stop the open block is paid again
                review_batch_pairs=integer(DES, min=1),  # pairs per agent review batch
                rejected_reasks=integer(
                    DES, min=0
                ),  # times a provider-rejected pair is asked again on reruns (0: never; each is a counted call)
            ),
            max_tags=integer(min=1, nullable=True),
            add_parent_tag=Bool(),
        ),
        dedup=obj(
            candidate_search=obj(
                method=enum(
                    *DEDUP_INDEX_METHODS
                ),  # the approximate engine used above exact_below_occurrences
                compute=enum(*GPU_COMPUTE),  # gpu: runtime.gpus; cpu: explicit choice, never a fallback
                vram_reservation_gb=number(DEP, min=0, min_open=True),
                k=integer(
                    FB, min=1
                ),  # embedding channel: neighbours per query; the search asks k + 1 (the query itself), so the FAISS GPU limit of 2048 (N048) bounds k + 1 (cross-field rule on compute gpu)
                hash_k=integer(
                    FB, min=1
                ),  # hash channel: nearest hash neighbours per query, ties by occurrence path; excess counts as hash_saturated
                exact_below_occurrences=integer(
                    FB, min=0
                ),  # compared with the searchable distinct descriptors (nodes with a usable descriptor), not with files
                block_rows=integer(FB, min=1),  # query rows per block: the shard of the pairs phase
                hash_chunks=integer(FB, min=1),  # multi-index hashing: m substrings (exact for any m, N134)
                index=obj(
                    _optional=(
                        "gpu_layout",
                    ),  # required when compute is gpu (rules.py `dedup_search_limits`), unused on cpu
                    factory=text(DES),  # FAISS index_factory string, for example an IVF form
                    gpu_scratch_gb=number(DEP, min=1 / (1 << 30)),  # at least one byte
                    nprobe=integer(FB, min=1),
                    train_rows=integer(FB, min=1),  # rows the index is trained on
                    gpu_layout=enum(
                        *DEDUP_GPU_LAYOUTS
                    ),  # several GPUs: replicate = a full copy per GPU, shard = split the vectors
                ),
                recall_probe=obj(queries=integer(min=0), seed=integer()),  # queries 0: probe off
                max_resident_gb=number(DEP, min=0, min_open=True),  # RAM for the fp16 descriptor matrix
            ),
            near_dup=obj(
                phash_hamming_max=integer(FA, min=0),
                sscd_cosine_min=number(FA, min=-1, max=1),
                start=obj(phash_hamming_max=integer(min=0), sscd_cosine_min=number(min=-1, max=1)),
            ),
            # T-CROP (decision 213): crop copies as near-duplicates, default off. Enabled, S4 also stores the semantic
            # (main-model) cosine of every pair and merges a pair that fails `near_dup` when BOTH signals pass the band:
            # the SSCD cosine at least `sscd_cosine_min` (looser than near_dup, inside the envelope) AND the semantic
            # cosine at least `semantic_cosine_min`, whatever the pHash distance. One experiment (A7) fits both, so
            # the sentinel stands for the whole mapping (R-004); a still-unfitted band leaves the clusters phase `not_run`
            crop_copies=obj(
                enabled=Bool(),
                band=Obj(
                    fields={
                        "sscd_cosine_min": number(min=-1, max=1, min_open=True),
                        "semantic_cosine_min": number(min=-1, max=1),
                    },
                    sentinels=(FA,),
                ),
            ),
            # S5 (T-012, PM decision pending user review): a `possible` edge of S4 raises `possible_dup` when its hash
            # distance is within `phash_hamming_max` AND its cosine is at least `sscd_cosine_min` (decision 191); one
            # experiment (A7) fits both, so the sentinel stands for the whole mapping. T-022a: the band is looser
            # than `near_dup` on both signals and inside its `start` envelope (rules.py `possible_dup_band_bounds`)
            possible_dup_band=Obj(
                # a cosine of -1 would put every possible edge in the band, so the bound stays open
                fields={
                    "phash_hamming_max": integer(min=0),
                    "sscd_cosine_min": number(min=-1, max=1, min_open=True),
                },
                sentinels=(FA,),
            ),
            possible_dup_action=enum(
                "flag", "review"
            ),  # a possible pair is one signal: never `reject` (R-001)
            max_cluster_size=integer(FA, min=2),  # cap on distinct content ids of one near-edge component
            medoid_cosine_min=number(FA, min=-1, max=1),  # chaining guard: member to approximate medoid
            representative_order=names(
                enum("folder_mode_first", "not_rejected", "resolution", "iqa", "file_bytes")
            ),
        ),
        filters=obj(
            min_side=_filter(
                # a side is at least 1 px: a cut of 1 would flag nothing
                thresholds={"flag_below": integer(FG, min=2), "start": integer(min=1)},
                actions=("low_quality",),
            ),
            aspect=_filter(
                # long over short side is at least 1: a lower cut would flag every image
                thresholds={"flag_above": number(FG, min=1), "start": number(min=0, min_open=True)},
                actions=("low_quality",),
            ),
            file_bytes=_filter(
                thresholds={"flag_below": integer(FG, min=1), "start": integer(min=1)},
                actions=("low_quality",),
            ),
            # blur and compression: the share of the run's own scores that is flagged, lowest first (S5)
            blur=_filter(
                signals=names(enum("lap_fixed", "iqa")),
                threshold=fraction(
                    FG, lo_open=True, hi_open=True
                ),  # 0 flags nothing, 1 every image: use `enabled`
                actions=("blur",),
            ),
            compression=_filter(
                threshold=fraction(FG, lo_open=True, hi_open=True), actions=("over_compressed",)
            ),
            aesthetic=_filter(),
            watermark=_filter(
                # one score `watermark_p`, one fitted cut point per level; the cut points rise strictly (rules.py)
                thresholds={
                    "slight_min": number(
                        FG, min=0, max=1, min_open=True
                    ),  # a cut of 0 would flag every scored image
                    "medium_min": number(FG, min=0, max=1),
                    "obvious_min": number(FG, min=0, max=1),
                },
                actions=("watermark_slight", "watermark_medium", "watermark_obvious"),
            ),
            # T-008b: the cut point is a fraction of the image area in (0, 1] (0 would flag every scored image); `signal`
            # names the score S5 reads (enums.TEXT_HEAVY_SIGNALS). `screenshot_document` has no signal yet (phase 2)
            text_heavy=_filter(
                threshold=number(FG, min=0, max=1, min_open=True),
                signal=enum(*TEXT_HEAVY_SIGNALS),
                actions=("text_heavy", "screenshot_document"),
            ),
            nsfw=_filter(
                # label of the NSFW model -> target; the labels are plain names (letters, digits, `_`, `-`), the
                # rule of every caller-named map
                level_map=MapOf(
                    value=enum(*NSFW_LEVEL_TARGETS),
                    min_items=1,
                    sentinels=(FG,),
                ),
                # T-008c: cut points of the two NudeNet level scores (S5 combines them with `level_map`, fitted by T-022)
                nudenet_cuts=obj(suggestive=number(FG, min=0, max=1), explicit=number(FG, min=0, max=1)),
                # T-NSFWFIT2: an optional pair. `safe_labels` names the labels of the NSFW model that mean "safe"; S5 sums
                # their probabilities and promotes a `review` or `none` row to `nsfw_suggestive` when the sum is at or
                # below `safe_probability_max` (a cut in (0, 1], fitted from ground truth). Absent = the cut is off
                safe_labels=names(text()),
                safe_probability_max=number(FG, min=0, max=1, min_open=True),
                optional=("safe_labels", "safe_probability_max"),
                actions=("nsfw_suggestive", "nsfw_explicit"),
                uncertain=enum("flag", "review"),  # a doubtful level is never an automatic reject (R-001)
                reject_requires_two_models=Bool(),
            ),
            ai_metadata=_filter(actions=AI_MARKS),
            ai_detected=_filter(threshold=number(FG), actions=("ai_detected",)),
        ),
        router=obj(
            calibrator=obj(
                kind=text(FG),
                features=names(_router_feature()),
                # T-012 piece 2: the fitted file (`router_calibrator.v0`), a plain name directly under the data root;
                # the keyword head of a partial-match image has its own feature list (S3 gives no margin per keyword)
                artifact=Str(kind="filename", writable=True, data_rooted=True),
                keyword_features=names(_router_feature()),
            ),
            # T-REFINFO B5 (decisions 273-276): true merges the concepts S3 `reference_scores` found by reference ANN
            # into the candidates (with the text top-K and the cluster folders, R-005); false until E1 proves it
            candidates=obj(reference_ann=Bool()),
            # T-REFFALLBACK (decision 292): optional; absent = references off. A pair whose concept has references is
            # scored by this head (fitted on such pairs only) and cut by these cuts; every other pair keeps
            # `calibrator` and the cuts below, byte-identical to a run without the block
            reference=obj(
                features=names(_router_feature()),
                # `router_reference_calibrator.v0`, a plain name under the data root
                artifact=Str(kind="filename", writable=True, data_rooted=True),
                present_p_min=fraction(FG),
                absent_p_max=fraction(FG),
                absent_proto_cos_max=number(FG, min=-1, max=1),
                candidate_p_min=fraction(FG),
            ),
            _optional=("reference",),
            present_auto_accept=Bool(),
            # T-KWLEAK (decision 210 for keywords): false = every keyword goes to S7 and a tag is kept only on a
            # calibrated VLM yes; true = a keyword at or above `keyword_present_p_min` is kept by score alone
            # (T-REFITFIX: `keyword_present_p_min` may stay `fit_from_gt` only while this is false; S6 and S8 refuse it otherwise)
            keyword_auto_accept=Bool(),
            present_p_min=fraction(FG),
            absent_p_max=fraction(FG),
            absent_proto_cos_max=number(FG, min=-1, max=1),  # the second signal of `absent` (S6)
            candidate_p_min=fraction(FG),
            # T-CANDKEYS (decision 244, 246): the recall `candidate_p_min` is fitted against; a user number, so no sentinel,
            # and `decision.recall_target` stays the target of every other fit
            candidate_recall_target=fraction(lo_open=True),
            # T-CANDKEYS (decision 242): S8's retag evidence cut, a precision cut fitted on the candidate population; a
            # `fit_from_gt` sentinel until fitted (S8 then sends every candidate that needs score evidence to review)
            candidate_strong_p_min=fraction(FG),
            precision_target=fraction(FG, lo_open=True, fit_input=True),
            keyword_present_p_min=fraction(FG),
            # T-032 (decision 461), use A per S3 health class: a single-keyword own concept is `absent` when the text
            # probability is at or below `p_own_max` AND the calibrated probe probability at or below `p_probe_max` (two
            # signals; the probe never pairs with the prototype). Read only while `concepts.probe.enabled`
            probe=obj(
                absent=obj(
                    healthy=obj(p_own_max=fraction(FG), p_probe_max=fraction(FG)),
                    unhealthy=obj(p_own_max=fraction(FG), p_probe_max=fraction(FG)),
                ),
                # T-032X (decision 473 arm c): the S7 queue order; p_own is today's, probe_doubt asks 1 - p_probe first
                priority=enum("p_own", "probe_doubt"),
            ),
        ),
        vlm=obj(
            backends=MapOf(value=_backend(), min_items=1),
            image_max_side=integer(min=1, nullable=True),  # decision 89: null or a positive integer
            image_resample=text(DES),
            image_memo_bytes=integer(min=0),  # T-RESOPT-VLM: bound of the prepared-image memo; 0 = off
            max_calls_per_cluster=integer(FP, min=1),
            keyword_verification=obj(
                form=enum("subset_call", "per_keyword_calls", sentinels=(FG,)),
                p_min=fraction(FG),
            ),
            budget_calls=MapOf(value=integer(ASK, FP, min=0), min_items=1),  # decision 88
            # T-012a, decision 92: folder under the data root holding the shared call ledger (one object per request)
            budget_ledger=Str(kind="filename", writable=True, data_rooted=True),
            # T-012 piece 2 (S7 stage): requests per resumable shard of the priority-ordered queue, and the fitted
            # calibration file (`vlm_calibration.v0`), a plain name directly under the data root
            # T-VLMKINDS: `calibration_artifact` is the file S7 READS (a collection run's identity map, then the fitted map the
            # fit's overlay points at; the fit never writes it, `fit.vlm_artifact` is its output). `calibration_kinds` maps each
            # request kind to its calibration group (the key's `request_kind`; one name for two kinds pools them). `calibration_probes`
            # are the extra keyword requests of a calibration collection (both fractions 0 = off, the production setting)
            # T-VLMFITID: `chunk_set` names the shard ids the chunks of one run are written under (`vlm/<name>/N`), so several
            # runs share one data root; null keeps the unnamed `vlm/N` layout. The key is required in every profile
            # T-RESOPT-VLM: `prefetch_requests` requests read and buffered ahead of the ones in flight (memory bound),
            # `commit_answers` final answers per answer shard (what a hard kill can lose besides the calls in flight)
            stage=obj(
                chunk_requests=integer(min=1),
                prefetch_requests=integer(min=1),
                commit_answers=integer(min=1),
                chunk_set=Str(pattern=CHUNK_SET_PATTERN, nullable=True),
                calibration_artifact=Str(kind="filename"),
                # T-VLMCAL (decision 513): `collect` reads only the identity file (raw answers, no probability; `decide`
                # refuses it); `adjudicate` reads only the fitted file whose canonical-body digest is `calibration_sha256`.
                # The fit's overlay adopts name, digest and `adjudicate` together; before it the digest is `fit_from_gt`
                calibration_use=enum("collect", "adjudicate"),
                calibration_sha256=Str(pattern=r"sha256:[0-9a-f]{64}", sentinels=(FG,)),
                calibration_kinds=obj(
                    own=text(DES),
                    candidate=text(DES),
                    keyword=text(DES),
                ),
                calibration_probes=obj(
                    seed=integer(min=0),
                    other_keyword_fraction=fraction(),
                    own_keyword_fraction=fraction(),
                    other_keyword_source=enum("top_candidate", "seeded_concept"),
                ),
                # T-KWHOLD (decision 563): the request kinds a run sends; all three is the production value, a subset
                # (a keyword-only confirmation collection) is accepted only under `calibration_use: collect`
                request_kinds=ListOf(item=enum("own", "candidate", "keyword"), min_items=1, unique=True),
            ),
            roles=obj(
                scorer=RoleSpec(),
                keyword_scorer=RoleSpec(),
                teacher=RoleSpec(),
                relation_labeler=RoleSpec(),
                context_writer=RoleSpec(),  # T-CTXGEN: the concept text of folders without one (decision 326)
            ),
        ),
        review=obj(
            batch_size=integer(FP, min=1),
            # T-012 piece 3 (review export): `grid` is [rows, columns] (checked by the stage), the rest is how the
            # numbered contact sheet is drawn; `jpeg_quality` is read only while `format` is `jpeg`
            contact_sheet=obj(
                grid=Opaque(sentinels=(FP,)),
                thumb_long_side=integer(FP, min=1),
                format=enum("png", "jpeg"),
                jpeg_quality=integer(min=1, max=100),
                background_rgb=ListOf(item=integer(min=0, max=255), min_items=3),
                label_px=integer(min=1),
            ),
            verdict_schema=Str(kind="filename"),
            user_path=obj(folder=_ReviewFolder(kind="filename", pattern=USER_REVIEW_FOLDER_PATTERN)),
            # T-025 (decisions 401, 402): the evaluation-only table of user verdicts on agent-judged items; how many
            # distinct agent families an item needs before the user's verdict on it becomes a row. Read by `RT` only.
            truth=obj(min_agent_judges=integer(min=1)),
            cross_family_check_fraction=fraction(FP),
            cross_family_seed=integer(
                min=0
            ),  # which batches the cross-family check samples (never a hidden seed)
            # T-NOREVIEW (decision 291): the monitoring sample of the images S8 kept in doubt, drawn at `review-export`:
            # at most this many per run, chosen by this seed
            monitor_sample_max=integer(min=0),
            monitor_sample_seed=integer(min=0),
            # T-024: the audit sample of the images S8 REMOVED, drawn at `review-export` per removal reason: `per_reason_max`
            # items for every reason present, chosen by `seed`; judged with `prompt_id`. Measurement only: no decision changes
            audit=obj(
                enabled=Bool(),
                per_reason_max=integer(min=0),
                seed=integer(min=0),
                prompt_id=Str(kind="filename"),  # `prompts/<prompt_id>.md`; recorded in every audit verdict
            ),
            # threads that read the thumbnails; batches whose reads start while the current one renders (0: none)
            run=obj(
                workers=integer(min=1),
                read_ahead_batches=integer(min=0),
                timeout_s=number(min=0, min_open=True),
            ),
            # T-013c (agent review runner): the CLI jobs that judge the exported batches. The profile order of
            # `providers` is the dispatch priority. Every value is a deployment choice (AGENTS.md section 5).
            agents=obj(
                prompt_id=Str(kind="filename"),  # `prompts/<prompt_id>.md`; recorded in every verdict
                work_dir=Str(
                    kind="project_dir", writable=True
                ),  # local scratch of one job (sheet copy, prompt); inside the project
                max_capture_bytes=integer(min=1),  # bound of the stdout and stderr kept per attempt
                kill_wait_s=number(min=0, min_open=True),  # how long a stopped child may take to be gone
                providers=MapOf(value=_review_provider(), min_items=1),
            ),
            # T-022c (silver disagreement judge): the prompt that asks the agents for one value per disagreeing field
            silver_judge=obj(
                prompt_id=Str(
                    kind="filename"
                ),  # `prompts/<prompt_id>.md`; recorded in every judgment with its hash
            ),
            # T-022d (keyword-visibility judge, decision 182): the prompt that asks the agents whether each keyword of a
            # multi-keyword gold folder is visible in an image, and how many judges must have answered before a keyword
            # becomes a label (never above the number of configured providers)
            keyword_judge=obj(
                prompt_id=Str(
                    kind="filename"
                ),  # `prompts/<prompt_id>.md`; recorded in every judgment with its hash
                min_judges=integer(min=1),
            ),
        ),
        decision=obj(
            recall_target=fraction(lo_open=True),
            review_budget_fraction=fraction(),
            # T-NOREVIEW (decision 291): per doubt kind, send the image to review or keep it with the `uncertain` flag
            uncertain_action=obj(
                **cast(dict[str, Any], {kind: enum(*UNCERTAIN_ACTIONS) for kind in DOUBT_KINDS})
            ),
            # decision 375 (R-001): independent judges (agent families or the user) that must reject before a review
            # `reject` removes an image; below 2 is refused (a safety floor, never a deployment choice)
            reject_min_judges=integer(min=REJECT_MIN_JUDGES_FLOOR),
            # decision 387 (R-007): the user's own review `reject` is final and removes the image alone; the floor above then
            # binds agent judges only. A user policy choice, so it is required and has no default
            user_reject_final=Bool(),
            # T-012 piece 3 (S8): the calibrated VLM probability of an own or candidate request is `present` at or above
            # the first and `absent` at or below the second (R-006: fitted per mode and model, never 0.5)
            vlm_present_p_min=fraction(FG),
            vlm_absent_p_max=fraction(FG),
            # T-VLMKINDS: the two cuts above are the OWN kind's (own requests have their own calibration); the candidate kind
            # has its own pair, on its own map's scale. A sentinel leaves every candidate `UNCERTAIN` in S8 (review, R-001)
            vlm_candidate_present_p_min=fraction(FG),
            vlm_candidate_absent_p_max=fraction(FG),
            # T-032 (decision 461), per S3 health class: use B flags a kept image whose calibrated probe probability is at
            # or below `doubt_p_max` (`PROBE_DOUBT`, kept, R-001); use C keeps an uncertain image unflagged at or above
            # `confirm_p_min` (`PROBE_CONFIRMED`). Read only while `concepts.probe.enabled`; a sentinel is inert
            probe=obj(
                doubt_p_max=obj(healthy=fraction(FG), unhealthy=fraction(FG)),
                confirm_p_min=obj(healthy=fraction(FG), unhealthy=fraction(FG)),
            ),
            run=obj(
                workers=integer(min=1),
                cluster_index_max_bytes=integer(min=1),
                timeout_s=number(min=0, min_open=True),
            ),  # S8 resource bounds
        ),
        # T-022a: the `fit` mode (docs/execution.md); operating points other than the decision block's, the
        # smallest class size for a folder-level fit, the confirmation rule and the evidence directory
        fit=obj(
            # T-FITCV: the three keys below may be left out (a profile that names none of them fits as before)
            _optional=(
                "confirm_scope",
                "replicated_rows",
                "folds",
                "label_sources",
                "operating_points",
                "external_validation",
                "user_verdicts",
            ),
            # T-LABELFIX (decisions 270-272, 277): the table of the user's sight verdicts the calibration fits read as gold
            # label overrides (a plain name under the data root, written by `ground_truth user-verdicts-import`); null or the
            # block left out = none
            user_verdicts=obj(file=Str(kind="filename", nullable=True)),
            # T-KWREFIT (decisions 552, 561): the table of keyword pairs whose gold label two judge families found wrong;
            # the VLM fit leaves those keyword rows out (a plain name under the data root, written by `ground_truth
            # vlm-exclusions-import`). Required, never defaulted; null = none
            vlm_label_exclusions=obj(file=Str(kind="filename", nullable=True)),
            # T-CANDEXT: the frozen-head external fit (`python -m curation.fit external`): the adopted calibrator it applies
            # (a data-root artifact name, never refitted) and the evidence directory of the combined cut it writes
            external_validation=obj(calibrator=Str(kind="filename")),
            # T-CANDKEYS (decision 245): profile keys that hold a value the USER chose (not a fit result). The fit still
            # writes the curve evidence but never adopts these keys, and releases a fitted value the overlay holds for them
            operating_points=ListOf(
                item=obj(
                    keys=names(Str(pattern=r"[a-z_][a-z0-9_]*(\.[a-z_][a-z0-9_]*)*")),
                    decision=integer(min=1),  # the DECISIONS_INDEX row that records the user's choice
                    source=text(),  # where the evidence behind the choice is (a file and line)
                ),
                min_items=1,
            ),
            timeout_s=number(min=0, min_open=True),
            dup_merge_precision_min=fraction(lo_open=True),
            # T-FFBUDGET (decision 298): one budget per fit, never `decision.review_budget_fraction` (the doubt rate).
            # `possible_dup_band`: the share of contents the flagged `possible` edges send to review; `folder_health`:
            # the share of clean folders the health gate flags. T-SILVERKEY (decision 313): `silver`: the share of valid
            # gold pairs whose teacher `concept` answers may differ (silver gold check). Required, no sentinel (R-001, R-004)
            # T-032: `probe_doubt` is the share of present images the probe's use B may flag (`PROBE_DOUBT`)
            false_flag_budget=obj(
                possible_dup_band=fraction(),
                folder_health=fraction(),
                silver=fraction(),
                probe_doubt=fraction(),
            ),
            # T-032 Part 3 (decisions 499, 500): the estimator of use C's cut. `precision` = the legacy precision cut of
            # `curation.fit.probe` (hash-inert: both keys leave every hash); `false_clear` = `curation.fit.probe_confirm`
            # on the acting population, at most `false_clear_budget.probe_confirm` of its absent pairs cleared.
            # Required, no sentinel (R-004: the budget is a user policy value, the cut is fitted)
            probe_confirm=obj(rule=enum("precision", "false_clear")),
            false_clear_budget=obj(probe_confirm=fraction(lo_open=True, hi_open=True)),
            min_folders_per_class=integer(DES, min=1),
            confirm=enum("point_estimate", "ci_lower"),
            # where `confirm` is applied: `test_split` = fit on dev, confirm on test (the default); `folds` = the router
            # fit confirms over k folds of whole split groups (fit/cv.py); the block `folds` is refused otherwise
            confirm_scope=enum("test_split", "folds"),
            # `once` counts one row per (head, role, image, concept) across scenarios replaying the same gold images
            replicated_rows=enum("every", "once"),
            folds=obj(k=integer(min=2), min_confirming_folds=integer(min=1)),
            report_root=Str(kind="relative", writable=True),
            evidence_root=Str(kind="relative", writable=True),
            # T-022a piece 2: the precision a cut must reach against the silver labels of the teacher, one target per
            # flag (the watermark targets may not fall from slight to obvious, rules.py `fit_precision_order`)
            precision_min=obj(
                blur=fraction(DES, lo_open=True),
                compression=fraction(DES, lo_open=True),
                watermark_slight=fraction(DES, lo_open=True),
                watermark_medium=fraction(DES, lo_open=True),
                watermark_obvious=fraction(DES, lo_open=True),
                nsfw_suggestive=fraction(DES, lo_open=True),
                nsfw_explicit=fraction(DES, lo_open=True),
            ),
            # T-022b: the calibration solvers and the check of the fitted calibrator on the test split (fit/calibration.py)
            calibration=obj(
                l2=number(
                    min=0, min_open=True
                ),  # ridge weight of the logistic fits (strictly above 0: separable data)
                max_iter=integer(min=1),  # Newton steps before a fit is reported as not converged
                tolerance=number(
                    min=0, min_open=True
                ),  # largest Newton step at which a fit counts as converged
                cv_folds=integer(min=2),  # folds of the Platt-or-isotonic choice (S7)
                isotonic_min_per_class=integer(min=1),  # fewer items of a class: Platt only
                # T-KWFIX: an isotonic level with fewer rows is pooled into its closer neighbour (a design setting, not fitted)
                isotonic_min_block_rows=integer(min=1),
                reliability_bins=integer(min=2),  # equal-width bins of the reliability table and the ECE
                bootstrap_resamples=integer(
                    min=1
                ),  # resamples of the ECE interval (seeded by ground_truth.seed)
                ece_max=fraction(
                    DES, lo_open=True
                ),  # an acceptance bound, the user's choice like fit.precision_min: the expected calibration error the test split may show
            ),
            # T-022b: the precision the VLM cuts must reach (per-keyword `p_min` and S8's `vlm_present_p_min`); the user's
            # numbers, so the main example asks for them
            vlm_precision_min=obj(
                present=fraction(ASK, lo_open=True),
                keyword=fraction(ASK, lo_open=True),
                candidate=fraction(
                    ASK, lo_open=True
                ),  # T-VLMKINDS: the candidate kind's own precision target
            ),
            # T-VLMKINDS: the fitted VLM calibration is written HERE (a plain file name under the data root), never to the
            # collection file S7 reads (`vlm.stage.calibration_artifact`); the two must differ. `vlm_runs` are the collection
            # runs the VLM fit reads: one entry per run, a distinct id, its data root (null = the profile's own) and its S7
            # chunk set (null = the unnamed `vlm/N` layout; T-VLMFITID); the labelled rows of all listed runs are pooled per
            # request kind, a question held by two runs counting once per kind
            vlm_artifact=Str(kind="filename", writable=True, data_rooted=True),
            vlm_runs=ListOf(
                item=obj(
                    id=text(),
                    data_root=Str(kind="location_data", nullable=True),
                    chunk_set=Str(pattern=CHUNK_SET_PATTERN, nullable=True),
                ),
                min_items=1,
            ),
            # T-022d: how the router fit treats the keyword rows of other concepts when agent keyword labels are joined
            # (`keep` them as construction negatives, or `drop` them)
            keyword_labels=obj(cross_concept_rows=enum("keep", "drop")),
            # which teacher levels of `blur` and `compression` count as "the image has the defect" when a share is fitted
            positive_levels=obj(
                blur=names(enum("mild", "severe")),
                compression=names(enum("mild", "severe")),
            ),
            # T-SYNTH (decision 221): which label classes the blur, compression and watermark fits read, which one decides
            # each value, and the crawl prevalence the constructed label sets are re-weighted to (F3 of T-022); may be left
            # out (silver only, as before)
            label_sources=obj(
                sources=names(enum("silver", "synthetic", "benchmark")),
                decisive=obj(
                    _optional=("nsfw",),  # T-NSFWFIT: absent = the NSFW fits stay silver only
                    blur=enum("silver", "synthetic", "benchmark"),
                    compression=enum("silver", "synthetic", "benchmark"),
                    watermark=enum("silver", "synthetic", "benchmark"),
                    nsfw=enum("silver", "benchmark"),
                ),
                assumed_prevalence=obj(
                    _optional=("nsfw",),
                    blur=fraction(FP, lo_open=True, hi_open=True),
                    compression=fraction(FP, lo_open=True, hi_open=True),
                    watermark=fraction(FP, lo_open=True, hi_open=True),
                    nsfw=fraction(FP, lo_open=True, hi_open=True),
                ),
            ),
            # what each level of the teacher's `nsfw_level` answer means as a flag (the fit maps the model's labels
            # through it); the four level names are the teacher schema's, the targets are the profile's choice
            nsfw=obj(
                teacher_levels=obj(
                    neutral=enum(*TEACHER_NSFW_TARGETS),
                    low=enum(*TEACHER_NSFW_TARGETS),
                    medium=enum(*TEACHER_NSFW_TARGETS),
                    high=enum(*TEACHER_NSFW_TARGETS),
                )
            ),
        ),
        # T-022a: written by the `fit` mode into a dev-fitted profile; a production profile may not carry it
        # T-FITMERGE: `records` binds each key to the evidence report of the run that fitted it (a file without it names one
        # report for all its keys); `evidence` and `keys` stay as the unions
        # T-E2ESRC (defect 2): `released` lists the keys a fit released while a parent file still held a fitted value for them;
        # the overlay writes the chain-root value for each (the sentinel of a fit-written key), so the ancestor's value does not
        # come back. They are no fitted values: never in `keys` or `records`. A block that only releases has empty
        # `evidence` and `keys`.
        fitted=obj(
            _optional=("records", "production_use", "released"),
            origin=enum("dev", "production"),
            evidence=ListOf(item=Str(kind="relative"), min_items=0, unique=True),
            keys=ListOf(item=Str(), min_items=0, unique=True),
            released=ListOf(item=Str(), min_items=1, unique=True),
            records=ListOf(
                item=obj(
                    evidence=Str(kind="relative"),
                    keys=ListOf(item=Str(), min_items=1, unique=True),
                ),
                min_items=0,  # empty: a block that only releases replaces the parent's records (T-E2ESRC)
            ),
            # T-DEVPROV (decision 355): present = "dev-tested values, refit on the real crawl"; the overlay is the dev-fitted
            # file that holds the current bindings (rules.py `fitted_origin` checks every binding against it)
            production_use=obj(source_overlay=Str(kind="relative")),
        ),
        export=obj(
            _retired={
                "tag_separator": "decision 152: the manifest `tags` column is a list, one keyword per element; "
                "delete this key (`input.folder_mode.keyword_separator` still splits the input text)"
            },
            format=enum("parquet", "arrow"),
            untagged_folder=Str(kind="filename", writable=True, component_root="apply.output_root"),
            extra_columns=ListOf(item=enum(*MANIFEST_EXTRA_COLUMNS), unique=True),
            remove=obj(
                outcomes=ListOf(item=enum(*OUTCOMES), unique=True),
                no_match=Bool(),
                unresolved_review=Bool(),
                flags=ListOf(item=enum(*FLAGS), unique=True),
            ),
        ),
        # T-AESSCORE phase B (decision 379): the optional `aesthetic_score` ranking column of the S9 manifest; the block
        # may be left out (= off, every hash unchanged); `head` is read only when `source` is `head`
        aesthetic=obj(
            _optional=("head", "vlm"),
            enabled=Bool(),
            source=enum("head", "vlm"),
            head=obj(path=Str(kind="relative"), sha256=text()),
            # `vlm` is read only when `source` is `vlm`: the role of `vlm.roles`, the versioned prompt file and the
            # fitted letter scores, each pinned by SHA-256
            vlm=obj(
                role=text(),
                prompt=obj(path=Str(kind="relative"), sha256=text()),
                scores=obj(path=Str(kind="relative"), sha256=text()),
            ),
        ),
        apply=obj(
            mode=enum("copy", "move"),
            output_root=Str(kind="data_path", sentinels=(DEP,)),
            remove_mode=enum("quarantine", "delete"),
            quarantine_root=Str(kind="data_path", sentinels=(DEP,)),
            workers=Union(options=(enum("auto"), integer(min=1))),
            journal=Str(kind="data_path"),
            unsafe_char_replacement=Str(kind="filename"),
            # T-013b: file operations per worker task and per journal segment (resource bound)
            chunk_ops=integer(min=1),
            # T-APPLYSTOP (decision 523): seconds the running chunks get after a stop before the process ends
            teardown_timeout_s=number(min=0, min_open=True),
            spool_unlink_timeout_s=number(min=0, min_open=True),
        ),
        ground_truth=obj(
            _optional=("benchmarks", "gold_labels", "voc_import"),
            # T-CANDEXT: a Parquet sidecar of extra per-image tags (1 present, -1 absent, 0 unknown) for multi-label gold
            gold_labels=obj(file=Str(kind="relative")),
            # T-CANDEXT: the VOC-layout importer (`python -m curation.ground_truth import-voc`); read by it only
            voc_import=obj(
                source_root=Str(kind="project_dir"),  # the dataset, read only
                target_root=Str(kind="project_dir", writable=True),  # the gold folders it writes
                labels_file=Str(kind="relative", writable=True),  # the sidecar it writes
                images_dir=text(),  # below source_root
                annotations_dir=text(),
                image_sets_dir=text(),
                image_set=text(),  # the id list `<image_sets_dir>/<image_set>.txt`
                image_suffix=text(),
                label_source=enum("class_files", "xml"),
                classes=integer(min=1),  # how many concept folders
                images_per_class=integer(min=1),
                multi_label_fraction=fraction(),  # least share of a folder's images with 2+ positive classes
                seed=integer(min=0),
                workers=integer(min=1),  # threads of the label reads and the image copies
                timeout_s=number(min=0, min_open=True),  # deadline for the supervised import
            ),
            gold_source=obj(
                root=Str(kind="project_dir"),
                # layout is protocol-bound: the gold set is folders of images (R-007, docs/stages/G-ground-truth.md)
                layout=enum("folder"),
                exclude=ListOf(item=text()),
            ),
            output=obj(
                root=Str(kind="relative", writable=True, data_rooted=True),
                materialise=enum("copies", "manifests"),
            ),
            seed=integer(min=0),
            scenarios=_scenarios(),
            split=obj(
                strategy=enum("keyword_components", "per_folder"),
                dev_fraction=number(min=0, max=1, min_open=True, max_open=True),
                # T-020b: null, or a project-relative Parquet file (folder, split) that fixes the side of the folders
                # it lists (written by `python -m curation.ground_truth pin-split`); added folders are split as usual
                pinned=Str(kind="relative", nullable=True),
            ),
            intervals=obj(
                method=enum("wilson", "normal"), confidence=number(min=0, max=1, min_open=True, max_open=True)
            ),
            min_items_per_class=integer(DES, min=1),
            benchmarks=_benchmarks(),  # T-SYNTH: may be left out (read by `benchmark-import` only)
            # T-022a piece 2: the teacher's silver labels (docs/stages/G-ground-truth.md step 3): how many images it
            # labels (null: every image of the scenarios named) and which model ids count as one family (R-007)
            silver=obj(
                max_images=integer(min=1, nullable=True),
                chunk_images=integer(min=1),  # images per resumable shard (two requests each)
                families=MapOf(
                    value=text(), model_ids=True
                ),  # model id -> family; ids carry dots (`Qwen3.5-4B`)
            ),
            # T-022d: which gold images of multi-keyword folders the agents are asked about (null = no cap)
            keyword_judging=obj(
                max_images_per_split=integer(min=1, nullable=True),
                max_images_per_folder=integer(min=1, nullable=True),
            ),
        ),
    )


PROFILE_SPEC: Obj = build_profile_spec()
