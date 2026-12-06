"""Which stage reads which profile key, and which run mode refuses which sentinel.

Data, not logic: `READ_RULES` maps key-path patterns to stages (derived from the stage documents under
docs/stages/, one row per key group), `MODES` maps a run mode to its stages (docs/execution.md#run-modes). A
mode refuses a sentinel only in a key one of its stages reads. `tests/profile/test_config_key_effect.py` fails
when a profile key has no owner stage or when changing a key does not change its stage's view, so the table
cannot silently fall behind the schema.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from typing import Any

from .sentinels import FIT_SENTINELS, Sentinel

PIPELINE_STAGES: tuple[str, ...] = (
    "S0",
    "S1",
    "S2",
    "S3",
    "S4",
    "S5",
    "S6",
    "S7",
    "S8",
    "S9",
    "G",  # ground-truth builder (docs/stages/G-ground-truth.md)
    "FIT",  # `fit` mode experiments
    "RX",  # `review-export` mode
    "RI",  # `review-import` mode
    "RV",  # `review-run` mode (T-013c: agent CLI jobs on the exported batches)
    "SJ",  # `silver-judge` mode (T-022c: agent CLI jobs on the silver disagreement sheets)
    "KJ",  # `keyword-judge` mode (T-022d: agent CLI jobs on the keyword-visibility sheets)
    "APPLY",  # separate apply script
    "RT",  # `python -m curation.ground_truth review-truth` (T-025: the evaluation-only review_truth table)
)
ALL_STAGES: tuple[str, ...] = (*PIPELINE_STAGES, "CORE", "GUIDE")

# Offline language evaluation does not change pipeline or fit artifacts (R-031).
EVALUATION_LANGUAGE_PREFIX = "embedding.bakeoff.language."

# docs/execution.md#run-modes. `G` has no run mode yet (its build command is named by T-003b), so its keys
# are never refused by a mode today; adding its mode is a change to this table only. `GUIDE` is the run-guide
# writer (T-013a): it reads the deployment keys and refuses nothing.
MODES: dict[str, tuple[str, ...]] = {
    "score": ("CORE", "S0", "S1", "S2", "S3", "S4", "S5"),
    "fit": ("CORE", "FIT"),
    "route": ("CORE", "S6", "S7"),
    # T-023: the S3 concept tree alone (neighbour pairs, relation labels, review batches) over a finished `score` run
    "tree": ("CORE", "S3"),
    "review-export": ("CORE", "RX"),
    "review-run": ("CORE", "RV"),
    "silver-judge": ("CORE", "SJ"),
    "keyword-judge": ("CORE", "KJ"),
    "decide": ("CORE", "S8", "S9"),
    "apply": ("CORE", "APPLY"),
}
DECIDE_MODE = "decide"  # protocol-bound: the run mode name of S8 and S9 in `MODES`
TREE_MODE = "tree"  # protocol-bound: the run mode name of the S3 concept tree in `MODES`
# protocol-bound: backend keys read only by image-sending roles (`vlm/settings.py`); the `tree` mode sends text
# only (`concepts/tree/settings.py`), so its mode check does not refuse sentinels in them (decision 606)
BACKEND_IMAGE_KEYS = frozenset({"accepted_image_formats", "max_request_image_bytes"})

# protocol-bound (user decision 327): the backend of a role whose `backend` key is absent or null
DEFAULT_ROLE_BACKEND = "main"
# The documented VLM role identities and the stage that calls each (docs/stages/S3, S7, G).
ROLE_STAGE: dict[str, str] = {
    "scorer": "S7",
    "keyword_scorer": "S7",  # T-012 piece 2: per-keyword requests of the partial band carry their own prompt id
    "teacher": "G",
    "relation_labeler": "S3",
    # T-CTXGEN: the `concept_context` step writes the concept text of folders without one, before S3 reads the texts
    "context_writer": "S3",
}


@dataclass(frozen=True)
class ReadRule:
    """`pattern`: dotted path, `*` one segment, trailing `**` any depth, `[]` a list item.

    `bound`: a backend key, read by the stages of the roles bound to that backend.
    `when`: (key path, value) the rule applies only when that key has that value.
    `tolerant_in`: modes that tolerate a `fit_from_*` sentinel here although a stage of the mode reads the key.
    `pending`: a stage document and docs/execution.md disagree; the row follows execution.md until the PM decides.
    `aesthetic`: `head` or `vlm`: the row applies only while `aesthetic.enabled` is true with that `aesthetic.source`
    (T-AESSCORE fix round 1: the keys the column's source reads, so a resumed run never reuses a score made under others).
    `own_role`: the key sits under `vlm.roles.<name>` and the row applies to the role `aesthetic.vlm.role` names only.
    """

    pattern: str
    stages: tuple[str, ...] = ()
    bound: bool = False
    when: tuple[str, str | bool] | None = None
    tolerant_in: tuple[str, ...] = ()
    pending: str = ""
    aesthetic: str = ""
    own_role: bool = False


_P = "PENDING (PM): docs/stages/{doc} applies this value in a stage of `score`, docs/execution.md says `score` tolerates fit_from_* thresholds"
_PEND_S1 = _P.format(doc="S1-features.md")
_PEND_S3 = _P.format(doc="S3-concept-scores.md")
_PEND_S5 = _P.format(doc="S5-soft-flags.md")

_FILTER_THRESHOLDS = (
    "flag_below",
    "flag_above",
    "threshold",
    "slight_min",
    "medium_min",
    "obvious_min",
    "level_map",
    "nudenet_cuts",  # T-008c
    "safe_labels",  # T-NSFWFIT2
    "safe_probability_max",  # T-NSFWFIT2
)

READ_RULES: tuple[ReadRule, ...] = (
    ReadRule("schema_version", ("CORE",)),
    ReadRule("status", ("CORE",)),
    ReadRule("runtime.teardown_timeout_s", ("CORE",)),
    ReadRule("storage.map_timeout_s", ("CORE",)),
    ReadRule("storage.claim_lease_s", ("CORE",)),
    ReadRule("purpose", ("CORE",)),
    ReadRule("deployment.**", ("GUIDE",)),
    ReadRule("pvc.**", ("GUIDE",)),
    # input
    # S7 reads the representative's original (decision 89); APPLY acts on the originals and never on concept files.
    # S3 opens the root too (concept files) but is not listed: its input digests cover what the root yields (concept
    # file bytes, folder counts, keywords incl. the root folder's name), so a changed root recomputes S3 exactly when
    # its outputs can change (T-FUP3, tests/concepts/test_s3_keyword_sources.py)
    ReadRule("input.sources[].root", ("S0", "S1", "S7", "APPLY")),
    ReadRule("input.sources[].id", ("S0", "S2", "S3", "S5", "S6", "S8", "S9", "APPLY")),
    ReadRule("input.sources[].mode", ("S0", "S3", "S5", "S6", "S8", "S9", "APPLY")),
    ReadRule("input.sources[].concept_csv", ("S0", "S3", "APPLY")),
    ReadRule("input.sources[].info_root", ("S0", "S3")),
    # G (ground-truth builder, docs/stages/G-ground-truth.md) reads concept files and keywords the way S3 does
    ReadRule("input.folder_mode.concept_text_file.**", ("S0", "S3", "G", "APPLY")),
    ReadRule("input.folder_mode.concept_csv.**", ("S0", "S3", "G", "APPLY")),
    # the reference folder (decisions 273, 274): S0 lists its images apart, S3 attaches them, G reads them in gold
    ReadRule("input.folder_mode.reference_folder.**", ("S0", "S3", "G")),
    ReadRule("input.folder_mode.keyword_separator", ("S3", "G")),
    ReadRule("input.folder_mode.folder_name_format", ("S3", "G")),
    # S0 compares folder names with the reference folder name after these rules
    ReadRule("input.folder_mode.keyword_compare.**", ("S0", "S3", "S8", "G")),
    ReadRule("input.folder_mode.csv_match.**", ("S3",)),
    ReadRule("input.folder_mode.precedence", ("S3", "G")),
    ReadRule("input.folder_mode.create_context.enabled", ("S3",)),
    ReadRule(
        "input.folder_mode.create_context.**",
        ("S3",),
        when=("input.folder_mode.create_context.enabled", True),
    ),
    ReadRule("input.listing.**", ("S0",)),
    # paths, runtime
    ReadRule("paths.models_dir", ("S2", "S3")),
    ReadRule("paths.cache_dir", ("S2", "S3")),
    ReadRule("model_store.**", ("S2", "S3")),  # decision 122: where model files come from, downloads, caches
    ReadRule("paths.thumb_long_side", ("S1",)),
    ReadRule("paths.thumb_jpeg_quality", ("S1",)),
    ReadRule("paths.thumb_color.**", ("S1",)),
    ReadRule("paths.thumb_resample", ("S1",)),
    ReadRule("paths.thumb_jpeg_subsampling", ("S1",)),
    ReadRule("runtime.gpus", ("S2", "S3", "S4")),
    ReadRule("runtime.vram_budget_gb", ("S2", "S3", "S4")),
    ReadRule("runtime.vram_check.**", ("S2", "S3", "S4")),
    ReadRule("runtime.cpu_workers", ("S0", "S1", "S5", "S6")),
    ReadRule("runtime.parallel_stages", PIPELINE_STAGES),
    ReadRule("runtime.resume", PIPELINE_STAGES),
    ReadRule(
        "runtime.shard_size", ("S0", "S1", "S3", "S5", "G")
    ),  # S2 works on the decode shards, whose size S1 owns
    ReadRule("runtime.retry_limit", PIPELINE_STAGES),
    ReadRule("runtime.redo_undecided_shards", ("S0", "S1")),
    # read by the resume of S0/S1, S2 and the S3 scoring and by the S9 report (T-ADOPTSTALE); in no stage hash
    ReadRule("runtime.adopt_stale_config", ("S0", "S1", "S2", "S3", "S9")),
    # storage
    ReadRule("storage.data_root", PIPELINE_STAGES),
    ReadRule("storage.backend", PIPELINE_STAGES),
    ReadRule("storage.capabilities", PIPELINE_STAGES),
    ReadRule("storage.object.**", PIPELINE_STAGES, when=("storage.backend", "object")),
    ReadRule("storage.scratch.**", ("S0", "S1", "S2", "S3", "S4")),
    ReadRule("storage.read.**", ("S0", "S1", "S2", "S3", "S4", "S6", "S7")),
    ReadRule("storage.posix.**", PIPELINE_STAGES, when=("storage.backend", "posix")),
    ReadRule("storage.write.commit", PIPELINE_STAGES),
    ReadRule("storage.write.parallel_writes", PIPELINE_STAGES),
    ReadRule("storage.write.orphan_min_age_s", PIPELINE_STAGES),
    ReadRule("storage.write.shard_target_mb", ("S1",)),
    ReadRule("storage.write.key_prefix_spread", ("S1",)),
    # integrity, features
    ReadRule("integrity.max_image_pixels", ("S0", "S2", "S7")),
    ReadRule("integrity.decode_fallbacks", ("S0",)),
    ReadRule("integrity.animated_formats", ("S0",)),
    ReadRule("integrity.other_multi_frame", ("S0",)),
    ReadRule("integrity.decode_time_limit_s", ("S0",)),
    ReadRule("integrity.worker_start_timeout_s", ("S0",)),
    ReadRule("integrity.max_file_bytes", ("S0",)),
    ReadRule("integrity.min_side_px", ("S1", "S8"), tolerant_in=("score",), pending=_PEND_S1),
    ReadRule("features.phash_bits", ("S1", "S4", "S5")),  # S5 bounds the possible-duplicate band by it
    ReadRule("features.working_size_long_side", ("S1",)),
    # embedding, concepts
    ReadRule("embedding.main_model.**", ("S2", "S3")),
    ReadRule("embedding.concept_queries", ("S2", "S3")),
    ReadRule("embedding.query_pooling", ("S3",)),
    ReadRule("embedding.query_instruction", ("S3",)),
    ReadRule("embedding.bakeoff.scenario", ("FIT",)),
    ReadRule("embedding.bakeoff.primary.**", ("FIT",)),
    ReadRule("embedding.bakeoff.verdict_on", ("FIT",)),
    ReadRule("embedding.bakeoff.top_ks", ("FIT",)),
    ReadRule("embedding.bakeoff.query_forms[].**", ("FIT",)),
    ReadRule("embedding.bakeoff.bootstrap.**", ("FIT",)),
    # The standalone language CLI validates these settings before opening the model.
    ReadRule(f"{EVALUATION_LANGUAGE_PREFIX}**", ("A5",)),
    ReadRule("embedding.copy_descriptor.**", ("S2", "S4")),
    ReadRule(
        "models.**", ("S2", "S3")
    ),  # the artifact registry; S3 reads the text tower of the main embedding
    ReadRule("gpu_pass.**", ("S2",)),
    # T-GPUSTART fix round 1 (R2-5): S4's VRAM return window is the S2 exit key (`dedup/vram.py`)
    ReadRule("gpu_pass.worker_exit_timeout_s", ("S2", "S4")),
    ReadRule("concepts.top_k", ("S3", "S6")),
    ReadRule("concepts.text_model", ("S3",)),
    ReadRule("concepts.query_text.**", ("S3",)),
    ReadRule("concepts.stats.**", ("S3",)),
    ReadRule("concepts.run.**", ("S3",)),
    # `tree` (T-023) tolerates the fit sentinels of the health and reference cuts as `score` does: the shared S3 settings
    # parse them (to None) and its source preparation hashes their views, but the tree locates only the `concept_text`
    # and `concepts` shards, whose stage hashes hold neither cut, so they never enter its text, concept or request
    # identities (`tests/concepts/test_s3t_cli_stage.py`); any other sentinel there stays refused
    ReadRule("concepts.health.**", ("S3", "S6"), tolerant_in=("score", "tree"), pending=_PEND_S3),
    ReadRule("concepts.references.**", ("S3",), tolerant_in=("score", "tree")),
    ReadRule("concepts.tree.**", ("S3",)),
    # T-032 (decision 461): the probe stage runs in `score` after S3 and S4; S6 reads its scores and settings (the
    # calibrator is bound to them); the fit trains the calibrator on its scores. S8 reads only `decision.probe`: the switch
    # reaches it through the probe salt (`decision.settings`), so an inert S8 keeps its `e1300ca5` view (RV2-2). While the
    # probe is off, `config.hashed_values` leaves every probe key out of every view
    ReadRule("concepts.probe.**", ("S3", "S6", "FIT")),
    ReadRule("concepts.max_tags", ("S8",)),
    ReadRule("concepts.add_parent_tag", ("S8",)),
    # dedup
    ReadRule("dedup.candidate_search.**", ("S4",)),
    # S4 (T-011): `score` tolerates a fit_from_* value here because the pairs phase needs none of them; the
    # clusters phase then reports `not_run: thresholds unfitted` instead of inventing one (docs/stages/S4-dedup.md)
    ReadRule("dedup.near_dup.phash_hamming_max", ("S4",), tolerant_in=("score",)),
    ReadRule("dedup.near_dup.sscd_cosine_min", ("S4",), tolerant_in=("score",)),
    ReadRule("dedup.near_dup.start.**", ("S4", "FIT")),  # the search envelope of S4, the starting point of A7
    ReadRule("dedup.max_cluster_size", ("S4",), tolerant_in=("score",)),
    ReadRule("dedup.medoid_cosine_min", ("S4",), tolerant_in=("score",)),
    # applied after S5: how close a possible pair must be to raise `possible_dup`, and the representative choice
    # T-CROP (decision 213): S4 reads the switch always and the band when the switch is on; the owner row is
    # unconditional (`when` compares text, and a key the stage owns but ignores while off is only a view, not a hash).
    # The fit reads the switch (does the audit carry the semantic cosine?) and FITS the band, so it never reads it.
    ReadRule("dedup.crop_copies.enabled", ("S4", "FIT")),
    ReadRule("dedup.crop_copies.band.**", ("S4",), tolerant_in=("score",)),
    ReadRule("dedup.possible_dup_band.**", ("S5",), tolerant_in=("score",)),
    ReadRule("dedup.possible_dup_action", ("S5", "S8")),
    ReadRule("dedup.representative_order", ("S5",)),
    # filters
    ReadRule("filters.*.enabled", ("S5", "S8")),
    ReadRule("filters.*.actions.**", ("S5", "S8")),
    ReadRule(
        "filters.*.signals", ("S5", "S8")
    ),  # S8 counts the signals a `blur` reject stands for (decision 214)
    ReadRule("filters.*.signal", ("S5",)),  # T-008b: the score `filters.text_heavy` reads
    ReadRule("filters.*.start", ("FIT",)),
    ReadRule("filters.nsfw.uncertain", ("S5", "S8")),
    ReadRule("filters.nsfw.reject_requires_two_models", ("S5", "S8")),
    *(
        ReadRule(f"filters.*.{key}.**", ("S5", "S8"), tolerant_in=("score",), pending=_PEND_S5)
        for key in _FILTER_THRESHOLDS
    ),
    # router
    ReadRule("router.calibrator.**", ("S6", "FIT")),
    # T-REFINFO B5: the candidate set of S6 and the fit rows; never S2 or S3 (S3 writes every ANN hit regardless)
    ReadRule("router.candidates.**", ("S6", "FIT")),
    # T-REFFALLBACK (decision 292): the reference branch's head and cuts
    ReadRule("router.reference.**", ("S6", "FIT")),
    ReadRule("router.present_auto_accept", ("S6",)),
    ReadRule("router.keyword_auto_accept", ("S6", "S7", "S8")),
    ReadRule(
        "router.present_p_min", ("S6",)
    ),  # S8 no longer reads it: its retag evidence is `candidate_strong_p_min`
    ReadRule("router.absent_p_max", ("S6", "S8")),
    ReadRule("router.absent_proto_cos_max", ("S6", "S8")),
    ReadRule("router.candidate_p_min", ("S6", "S8")),
    # T-CANDKEYS: S8 only; a `fit_from_gt` sentinel is tolerated in `decide` (see `refusals`)
    ReadRule("router.candidate_strong_p_min", ("S8",)),
    ReadRule("router.candidate_recall_target", ("FIT",)),  # the recall `candidate_p_min` is fitted against
    ReadRule("router.keyword_present_p_min", ("S6", "S8")),
    ReadRule("router.precision_target", ("S6", "FIT")),
    # T-032 (decision 461): use A's cuts; a `fit_from_gt` sentinel is inert (the use never fires), so `route` tolerates it
    ReadRule("router.probe.**", ("S6",), tolerant_in=("route",)),
    # vlm
    ReadRule("vlm.backends.*.**", bound=True),
    ReadRule("vlm.budget_calls.*", bound=True),
    # every stage that owns a role: the ledger is shared by all
    ReadRule("vlm.budget_ledger", ("S3", "S7", "G")),
    ReadRule("vlm.image_max_side", ("S7", "G")),
    ReadRule("vlm.image_resample", ("S7", "G")),
    ReadRule("vlm.image_memo_bytes", ("S7", "G")),  # T-RESOPT-VLM: prepared-image memo
    ReadRule(
        "vlm.max_calls_per_cluster", ("S7", "S8")
    ),  # S8 rebuilds the S7 queue: "not asked" vs "unadjudicated"
    ReadRule("vlm.keyword_verification.**", ("S7",)),
    ReadRule("vlm.stage.**", ("S7",)),
    ReadRule("vlm.stage.chunk_set", ("S8",)),  # S8 reads the chunks of the set S7 wrote (T-VLMFITID)
    # T-VLMCAL F4: S8 refuses a `collect` profile and chunks written under another calibration binding
    ReadRule("vlm.stage.calibration_use", ("S8",)),
    ReadRule("vlm.stage.calibration_sha256", ("S8",)),
    ReadRule("vlm.roles.scorer.**", (ROLE_STAGE["scorer"],)),
    ReadRule("vlm.roles.scorer.prompt_id", ("S8",)),  # the call ids of the S7 queue name the prompt
    ReadRule("vlm.roles.keyword_scorer.**", (ROLE_STAGE["keyword_scorer"],)),
    ReadRule("vlm.roles.keyword_scorer.prompt_id", ("S8",)),
    ReadRule("vlm.roles.teacher.**", (ROLE_STAGE["teacher"],)),
    ReadRule("vlm.roles.relation_labeler.**", (ROLE_STAGE["relation_labeler"],)),
    ReadRule(
        "vlm.roles.context_writer.**",
        (ROLE_STAGE["context_writer"],),
        when=("input.folder_mode.create_context.enabled", True),
    ),
    # review, decision, export, apply, ground truth
    ReadRule(
        "review.verdict_schema", ("RX", "RV", "S8")
    ),  # `decide` reads only the verdict format (T-012 piece 3)
    ReadRule("review.batch_size", ("RX",)),
    ReadRule("review.user_path.folder", ("RI", "RX")),
    # T-025: the review-truth builder only; never FIT (decision 402: no fit reads the table)
    ReadRule("review.truth.**", ("RT",)),
    ReadRule("review.contact_sheet.format", ("RX",)),
    ReadRule("review.contact_sheet.jpeg_quality", ("RX",), when=("review.contact_sheet.format", "jpeg")),
    ReadRule("review.contact_sheet.grid", ("RX",)),
    ReadRule("review.contact_sheet.thumb_long_side", ("RX",)),
    ReadRule("review.contact_sheet.background_rgb", ("RX",)),
    ReadRule("review.contact_sheet.label_px", ("RX",)),
    ReadRule("review.cross_family_check_fraction", ("RX",)),
    ReadRule("review.cross_family_seed", ("RX",)),
    ReadRule("review.monitor_sample_max", ("RX",)),  # T-NOREVIEW: drawn at export, so S8 never reruns for it
    ReadRule("review.monitor_sample_seed", ("RX",)),
    ReadRule("review.audit.enabled", ("RX",)),  # T-024: drawn at export, so S8 never reruns for it
    ReadRule("review.audit.per_reason_max", ("RX",)),
    ReadRule("review.audit.seed", ("RX",)),
    ReadRule(
        "review.audit.prompt_id", ("RV",)
    ),  # the audit prompt of the runner; recorded in every audit verdict
    ReadRule("review.run.workers", ("RX",)),
    ReadRule("review.run.read_ahead_batches", ("RX",)),  # T-RESOPT-CONCEPTS: export thumbnail read-ahead
    ReadRule("review.run.timeout_s", ("RX",)),
    ReadRule("review.agents.prompt_id", ("RV",)),  # the S8 prompt; the silver judge has its own
    ReadRule("review.agents.work_dir", ("RV", "SJ", "KJ")),
    ReadRule("review.agents.max_capture_bytes", ("RV", "SJ", "KJ")),
    ReadRule("review.agents.kill_wait_s", ("RV", "SJ", "KJ")),
    ReadRule(
        "review.agents.providers.**", ("RV", "SJ", "KJ")
    ),  # the same agent CLIs judge every kind of batch
    ReadRule("review.silver_judge.**", ("SJ",)),
    ReadRule("review.keyword_judge.**", ("KJ",)),
    ReadRule("decision.recall_target", ("S8", "S9", "FIT")),
    ReadRule("decision.review_budget_fraction", ("S8", "S9", "FIT")),
    ReadRule("decision.vlm_present_p_min", ("S8",)),  # fitted by `fit`, refused while a sentinel in `decide`
    ReadRule("decision.vlm_absent_p_max", ("S8",)),
    ReadRule("decision.vlm_candidate_present_p_min", ("S8",)),  # T-VLMKINDS: the candidate kind's cuts
    ReadRule("decision.vlm_candidate_absent_p_max", ("S8",)),
    ReadRule(
        "decision.reject_min_judges", ("S8",)
    ),  # decision 375: a review reject needs this many independent judges
    ReadRule("decision.user_reject_final", ("S8",)),  # decision 387: the user's own review reject is final
    ReadRule("decision.run.workers", ("S8",)),
    ReadRule("decision.run.timeout_s", ("S8",)),
    ReadRule("decision.run.cluster_index_max_bytes", ("S8",)),
    ReadRule("decision.uncertain_action.**", ("S8",)),  # T-NOREVIEW (decision 291)
    # T-032 (decision 461): uses B and C; a `fit_from_gt` sentinel is inert, so `decide` tolerates it
    ReadRule("decision.probe.**", ("S8",), tolerant_in=("decide",)),
    ReadRule("export.untagged_folder", ("S9", "APPLY")),
    # APPLY compares the S9 stage hash (the whole export block) with `exports/latest.json` (T-013b check b)
    ReadRule("export.format", ("S9", "APPLY")),
    ReadRule("export.extra_columns", ("S9", "APPLY")),
    # T-024: `review-export` reads the removal rules (what the audit calls removed); unconditional, as `when` compares text
    ReadRule("export.remove.**", ("S9", "APPLY", "RX")),
    # T-AESSCORE (decision 379): the ranking column is built by S9 only; S8 never reads it (decision 301); APPLY compares
    # the S9 stage hash, which binds the block when enabled
    ReadRule("aesthetic.**", ("S9", "APPLY")),
    # source `head`: the S2 vector values and the model identity the head is bound to (`aesthetic.head.active_vector_settings`,
    # `model_ref_of`): the thumbnail settings, the chosen main model and its registry entry
    ReadRule("paths.thumb_long_side", ("S9",), aesthetic="head"),
    ReadRule("paths.thumb_jpeg_quality", ("S9",), aesthetic="head"),
    ReadRule("paths.thumb_color.**", ("S9",), aesthetic="head"),
    ReadRule("paths.thumb_resample", ("S9",), aesthetic="head"),
    ReadRule("paths.thumb_jpeg_subsampling", ("S9",), aesthetic="head"),
    ReadRule("embedding.main_model.chosen", ("S9",), aesthetic="head"),
    ReadRule("models.**", ("S9",), aesthetic="head"),
    # source `vlm`: what the `aesthetic_vlm` stage reads through `VlmSettings.from_config` (role, backend, image preparation,
    # ledger), the original reader (`input.sources[].root`, `storage.read.**`) and the request stream sizes; the backend keys
    # (`vlm.backends.*`, `vlm.budget_calls.*`) bind through `_bound_stages`
    ReadRule("vlm.roles.*.**", ("S9",), aesthetic="vlm", own_role=True),
    ReadRule("vlm.budget_ledger", ("S9",), aesthetic="vlm"),
    ReadRule("vlm.image_max_side", ("S9",), aesthetic="vlm"),
    ReadRule("vlm.image_resample", ("S9",), aesthetic="vlm"),
    ReadRule("vlm.image_memo_bytes", ("S9",), aesthetic="vlm"),
    ReadRule("vlm.stage.prefetch_requests", ("S9",), aesthetic="vlm"),
    ReadRule("vlm.stage.commit_answers", ("S9",), aesthetic="vlm"),
    ReadRule("integrity.max_image_pixels", ("S9",), aesthetic="vlm"),
    ReadRule("input.sources[].root", ("S9",), aesthetic="vlm"),
    ReadRule("storage.read.**", ("S9",), aesthetic="vlm"),
    ReadRule("apply.**", ("APPLY",)),
    ReadRule("ground_truth.**", ("G", "FIT")),
    ReadRule("ground_truth.silver.families.**", ("SJ", "KJ")),
    # T-022a: the fit mode's own block, and the provenance of the values it wrote (checked by every mode at load)
    ReadRule("fit.**", ("FIT",)),
    ReadRule("fitted.**", ("CORE",)),
)

_INDEX = re.compile(r"\[\d+\]")


@cache
def normalize(path: str) -> str:
    """`input.sources[0].root` -> `input.sources[].root`."""
    return _INDEX.sub("[]", path)


@cache
def _parts(dotted: str) -> tuple[str, ...]:
    return tuple(dotted.split("."))


def _matches(pattern: str, path: str) -> bool:
    pat, got = _parts(pattern), _parts(path)
    last = len(got) - 1
    for i, seg in enumerate(pat):
        if seg == "**":
            return True
        if i >= len(got):
            return False
        item = got[i]
        if i == last and item.endswith("[]") and seg == item[:-2]:
            continue  # the items of a list are read together with the list key
        if seg != "*" and seg != item:
            return False
    return len(pat) == len(got)


def get_path(values: Mapping[str, Any], dotted: str) -> Any:
    cur: Any = values
    for part in dotted.split("."):
        if not isinstance(cur, Mapping) or part not in cur:
            return None
        cur = cur[part]
    return cur


def _bound_stages(norm_path: str, values: Mapping[str, Any]) -> set[str]:
    """Stages of the roles bound to the backend named in `vlm.backends.<name>...` or `vlm.budget_calls.<name>`."""
    name = norm_path.split(".")[2]
    roles = get_path(values, "vlm.roles") or {}
    stages = {
        ROLE_STAGE[r]
        for r, body in roles.items()
        if r in ROLE_STAGE
        and isinstance(body, Mapping)
        and role_backend_name(body) == name
        and (r != "context_writer" or get_path(values, "input.folder_mode.create_context.enabled") is True)
    }
    own = aesthetic_role(values)  # the `aesthetic_vlm` stage reads the backend of its own role (S9)
    body = roles.get(own) if own is not None else None
    if isinstance(body, Mapping) and role_backend_name(body) == name:
        stages.add("S9")
    return stages


def aesthetic_source(values: Mapping[str, Any]) -> str | None:
    """`aesthetic.source` while the column is on (`aesthetic.enabled` true), else None."""
    block = values.get("aesthetic")
    if isinstance(block, Mapping) and block.get("enabled") is True:
        source = block.get("source")
        return source if isinstance(source, str) else None
    return None


def aesthetic_role(values: Mapping[str, Any]) -> str | None:
    """The role `aesthetic.vlm.role` names while the column is on with source `vlm`, else None."""
    if aesthetic_source(values) != "vlm":
        return None
    block = values["aesthetic"].get("vlm")
    role = block.get("role") if isinstance(block, Mapping) else None
    return role if isinstance(role, str) else None


def role_backend_name(role: Mapping[str, Any]) -> Any:
    """The backend a role binds: its `backend` value, or `vlm.backends.main` when the key is absent or null (decision
    327; the same default as `curation.vlm.settings.DEFAULT_BACKEND`)."""
    name = role.get("backend")
    return DEFAULT_ROLE_BACKEND if name is None else name


def matching_rules(path: str, values: Mapping[str, Any]) -> list[ReadRule]:
    norm = normalize(path)
    out = []
    for rule in READ_RULES:
        if not _matches(rule.pattern, norm):
            continue
        if rule.when is not None and get_path(values, rule.when[0]) != rule.when[1]:
            continue
        if rule.aesthetic and aesthetic_source(values) != rule.aesthetic:
            continue
        if rule.own_role and norm.split(".")[2] != aesthetic_role(values):
            continue
        out.append(rule)
    return out


def static_owners(path: str) -> set[str]:
    """Owner stages of a key independent of any binding: for backend keys, every role's stage."""
    norm = normalize(path)
    owners: set[str] = set()
    for rule in READ_RULES:
        if _matches(rule.pattern, norm):
            owners.update(ROLE_STAGE.values() if rule.bound else rule.stages)
    return owners


def readers(path: str, values: Mapping[str, Any]) -> set[str]:
    """Stages that read this key in this configuration."""
    out: set[str] = set()
    for rule in matching_rules(path, values):
        out.update(_bound_stages(normalize(path), values) if rule.bound else rule.stages)
    return out


def iter_leaves(value: Any, path: str = "") -> Iterator[tuple[str, Any]]:
    """Every leaf of a value tree with its key path; an empty map or list is itself a leaf."""
    if isinstance(value, Mapping):
        if not value:
            yield path, value
        for key, item in value.items():
            yield from iter_leaves(item, f"{path}.{key}" if path else str(key))
    elif isinstance(value, Sequence) and not isinstance(value, str):
        if not value:
            yield path, value
        for i, item in enumerate(value):
            yield from iter_leaves(item, f"{path}[{i}]")
    else:
        yield path, value


@dataclass(frozen=True, slots=True)
class Refusal:
    path: str
    sentinel: str
    stages: tuple[str, ...]
    pending: str


def refusals(values: Mapping[str, Any], mode: str) -> list[Refusal]:
    """Sentinels a run mode refuses: those in keys read by one of its stages (tolerated ones excepted)."""
    mode_stages = set(MODES[mode])
    out: list[Refusal] = []
    for path, leaf in iter_leaves(values):
        if not isinstance(leaf, Sentinel):
            continue
        tree_reader = False
        if mode == TREE_MODE:
            if path.startswith("input.folder_mode.create_context."):
                continue
            tree_role = get_path(values, "concepts.tree.role")
            if isinstance(tree_role, str):
                parts = normalize(path).split(".")
                if len(parts) >= 3 and parts[:2] == ["vlm", "roles"] and parts[2] != tree_role:
                    continue
                if len(parts) >= 3 and parts[:2] == ["vlm", "roles"] and parts[2] == tree_role:
                    tree_reader = True
                if len(parts) >= 3 and parts[:2] in (["vlm", "backends"], ["vlm", "budget_calls"]):
                    role = get_path(values, f"vlm.roles.{tree_role}")
                    if isinstance(role, Mapping) and role_backend_name(role) != parts[2]:
                        continue
                    tree_reader = isinstance(role, Mapping)
        hit = [
            (rule, tuple(sorted(_stages_of(rule, path, values) & mode_stages)))
            for rule in matching_rules(path, values)
        ]
        hit = [(rule, st) for rule, st in hit if st]
        if tree_reader:
            hit.append((ReadRule(path, ("S3",)), ("S3",)))
        if not hit:
            continue
        if mode == "fit" and leaf.name in FIT_SENTINELS:
            continue  # the `fit` mode produces these values
        if mode == TREE_MODE and _is_backend_image_key(path):
            continue  # decision 606: the concept tree sends text only and never reads backend image keys
        if (
            mode == "decide"
            and path
            in ("router.absent_p_max", "router.absent_proto_cos_max", "router.candidate_strong_p_min")
            and leaf.name == "fit_from_gt"
        ):
            continue  # S8 reads each as "no such evidence yet"; `candidate_strong_p_min` sends the candidates to review
        router = values.get("router", {})
        if isinstance(router, Mapping) and router.get("present_auto_accept") is False:
            present = router.get("present_p_min")
            if isinstance(present, Sentinel) and present.name == "fit_from_gt" and leaf.name == "fit_from_gt":
                if path == "router.present_p_min" and mode == "route":
                    continue
                if mode == "route" and path in ("router.absent_p_max", "router.absent_proto_cos_max"):
                    continue
            ref = router.get("reference")
            ref_present = ref.get("present_p_min") if isinstance(ref, Mapping) else None
            if (
                mode == "route"
                and isinstance(ref_present, Sentinel)
                and ref_present.name == "fit_from_gt"
                and leaf.name == "fit_from_gt"
                and path
                in (
                    "router.reference.present_p_min",
                    "router.reference.absent_p_max",
                    "router.reference.absent_proto_cos_max",
                )
            ):
                continue  # decision 223 for the reference branch (T-REFFALLBACK): unfitted while auto-accept is off
        if (
            isinstance(router, Mapping)
            and router.get("keyword_auto_accept") is False
            and path == "router.keyword_present_p_min"
            and leaf.name == "fit_from_gt"
            and mode in ("route", "decide")
        ):
            continue  # T-REFITFIX: with auto-accept off the keyword cut drives no decision (decision 223 analogue)
        if leaf.name in FIT_SENTINELS and all(mode in rule.tolerant_in for rule, _ in hit):
            continue
        vlm_stage = (values.get("vlm") or {}).get("stage") if isinstance(values.get("vlm"), Mapping) else None
        from .enums import FIT_FROM_GT, USE_COLLECT, VLM_DIGEST_KEY, VLM_USE_KEY  # leaf module, no cycle

        if (
            path == VLM_DIGEST_KEY
            and leaf.name == FIT_FROM_GT
            and isinstance(vlm_stage, Mapping)
            and vlm_stage.get(VLM_USE_KEY.rpartition(".")[2]) == USE_COLLECT
            and mode != DECIDE_MODE
        ):
            continue  # T-VLMCAL F2: a collection run consumes no probability, so it runs before the fit adopts a digest
        stages = tuple(sorted({s for _, st in hit for s in st}))
        out.append(Refusal(path, leaf.name, stages, next((r.pending for r, _ in hit if r.pending), "")))
    return out


def _is_backend_image_key(path: str) -> bool:
    parts = _parts(normalize(path))
    if len(parts) < 4 or parts[0] != "vlm" or parts[1] != "backends":
        return False
    leaf = parts[3]
    return leaf in BACKEND_IMAGE_KEYS or (leaf.endswith("[]") and leaf[:-2] in BACKEND_IMAGE_KEYS)


def _stages_of(rule: ReadRule, path: str, values: Mapping[str, Any]) -> set[str]:
    return _bound_stages(normalize(path), values) if rule.bound else set(rule.stages)


def _hash_leaves(values: Mapping[str, Any]) -> Iterator[tuple[str, Any]]:
    # These clocks control execution and readiness. None changes any produced artifact (the GPU worker start and
    # exit bounds of T-GPUSTART included, so adding them moved no stage hash).
    for path, leaf in iter_leaves(values):
        if (
            path not in UNHASHED_CLOCKS
            and path not in UNHASHED_RESOURCES
            and not path.startswith(EVALUATION_LANGUAGE_PREFIX)
        ):
            yield path, leaf


# Resource keys that only reorder work whose bytes are proven equal to the serial order (T-S2OVERLAP, decision 717:
# CPU-provider ONNX heads beside the device models). They change the full profile identity, never a stage view.
UNHASHED_RESOURCES = ("gpu_pass.cpu_head_workers",)

UNHASHED_CLOCKS = (
    "decision.run.timeout_s",  # Pool waits leave completed shards eligible for resume.
    "fit.timeout_s",
    "review.run.timeout_s",  # The export deadline does not change a completed batch.
    "ground_truth.voc_import.timeout_s",  # Import deadline does not change completed output bytes.
    "runtime.teardown_timeout_s",
    "apply.teardown_timeout_s",  # T-APPLYSTOP: bounds a stop of the apply script; changes no file it writes
    "apply.spool_unlink_timeout_s",  # Spool cleanup timing does not change artifacts.
    "storage.map_timeout_s",
    "storage.claim_lease_s",
    "gpu_pass.worker_start_timeout_s",
    "gpu_pass.worker_exit_timeout_s",
    "concepts.run.worker_start_timeout_s",
    "concepts.run.worker_exit_timeout_s",
)


def stage_view(values: Mapping[str, Any], stage: str) -> dict[str, Any]:
    """The keys a stage reads, as {path: value}: exactly what `docs/execution.md#stage-hash` hashes."""
    return {
        path: leaf
        for path, leaf in _hash_leaves(values)
        if stage in readers(path, values)
        and not (stage == "S8" and path in {"decision.run.workers", "decision.run.cluster_index_max_bytes"})
        and path != "concepts.probe.population_cache_max_bytes"
        # decision 713: the filesystem allowlist only admits or refuses a write location; no artifact changes with it
        and not path.startswith(FILESYSTEM_ALLOWLIST + "[")
    }


FILESYSTEM_ALLOWLIST = "storage.posix.filesystems"  # protocol-bound: profile key name (leaves are `<key>[i]`)


def stage_views(values: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """`stage_view` of every stage in one pass over the keys."""
    out: dict[str, dict[str, Any]] = {stage: {} for stage in ALL_STAGES}
    for path, leaf in _hash_leaves(values):
        for stage in readers(path, values):
            if stage == "S8" and path in {"decision.run.workers", "decision.run.cluster_index_max_bytes"}:
                continue
            if path == "concepts.probe.population_cache_max_bytes" or path.startswith(
                FILESYSTEM_ALLOWLIST + "["
            ):
                continue
            out.setdefault(stage, {})[path] = leaf
    return out
