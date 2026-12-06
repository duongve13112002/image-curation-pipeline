"""Validated settings of the review export (`review.*`, docs/execution.md "Agent review hand-off"). Every value comes from
the profile; a missing, mistyped, out-of-range or `fit_from_*` value is refused with its dotted key (AGENTS.md section 5).
The export is a `RX` stage: it needs the fitted batch size, sheet grid and cross-family fraction, `decide` does not."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from curation.components import component_problem
from curation.decision.errors import DecisionConfigError
from curation.decision.settings import block_at, fraction_at, int_at, is_int, text_at, value_at
from curation.profile.enums import USER_REVIEW_FOLDER_PATTERN
from curation.profile.waits import local_interval
from curation.review_paths import is_review_artifact_stem

FORMATS = ("png", "jpeg")  # protocol-bound: contact sheet encodings (Pillow format names, lower case)
CHANNEL_MAX = 255  # protocol-bound: an 8-bit colour channel


@dataclass(frozen=True, slots=True)
class ReviewSettings:
    batch_size: int
    rows: int
    cols: int
    thumb_long_side: int
    format: str
    jpeg_quality: int | None  # read only while the format is jpeg
    background_rgb: tuple[int, int, int]
    label_px: int
    cross_family_fraction: float
    cross_family_seed: int
    workers: int
    timeout_s: float
    teardown_timeout_s: float
    # T-RESOPT-CONCEPTS (decision 296): batches whose thumbnail reads start while the current batch renders (0: none)
    read_ahead_batches: int
    verdict_schema: str
    user_folder: str
    # T-NOREVIEW (decision 291): the monitoring sample of the occurrences S8 kept in doubt, per run.
    monitor_sample_max: int
    monitor_sample_seed: int
    # T-024: the audit sample of the REMOVED occurrences, per removal reason (`review.audit.*`); measurement only
    audit_enabled: bool
    audit_per_reason_max: int
    audit_seed: int

    @classmethod
    def from_values(cls, values: Mapping[str, Any]) -> ReviewSettings:
        review = block_at(values, "review")
        sheet = block_at(review, "review.contact_sheet", name="contact_sheet")
        where = "review.contact_sheet"
        grid = value_at(sheet, where, "grid")
        if (
            not isinstance(grid, list | tuple)
            or len(grid) != 2
            or not all(is_int(g) and g >= 1 for g in grid)
        ):
            raise DecisionConfigError(
                f"{where}.grid must be [rows, columns], two integers >= 1, got {grid!r}"
            )
        batch = int_at(review, "review", "batch_size", 1)
        if batch > grid[0] * grid[1]:
            raise DecisionConfigError(
                f"review.batch_size ({batch}) exceeds the cells of review.contact_sheet.grid ({grid[0]} x {grid[1]}): "
                "one batch is one sheet"
            )
        fmt = value_at(sheet, where, "format")
        if fmt not in FORMATS:
            raise DecisionConfigError(f"{where}.format must be one of {', '.join(FORMATS)}, got {fmt!r}")
        quality = None
        if fmt == "jpeg":
            quality = int_at(sheet, where, "jpeg_quality", 1)
            if quality > 100:
                raise DecisionConfigError(f"{where}.jpeg_quality must be 1 to 100, got {quality}")
        rgb = value_at(sheet, where, "background_rgb")
        if (
            not isinstance(rgb, list | tuple)
            or len(rgb) != 3
            or not all(is_int(c) and 0 <= c <= CHANNEL_MAX for c in rgb)
        ):
            raise DecisionConfigError(f"{where}.background_rgb must be three integers 0 to 255, got {rgb!r}")
        seed = int_at(review, "review", "cross_family_seed", 0)
        run = block_at(review, "review.run", name="run")
        runtime = block_at(values, "runtime")
        audit = block_at(review, "review.audit", name="audit")
        user_path = block_at(review, "review.user_path", name="user_path")
        user_folder = text_at(user_path, "review.user_path", "folder")
        problem = component_problem(user_folder, what="review.user_path.folder")
        if problem is not None:
            raise DecisionConfigError(problem)
        if re.fullmatch(USER_REVIEW_FOLDER_PATTERN, user_folder) is None:
            raise DecisionConfigError("review.user_path.folder must use letters, digits, '-' or '_'")
        if is_review_artifact_stem(user_folder):
            raise DecisionConfigError(
                f"review.user_path.folder {user_folder!r} is reserved for a review artifact"
            )
        enabled = value_at(audit, "review.audit", "enabled")
        if not isinstance(enabled, bool):
            raise DecisionConfigError(f"review.audit.enabled must be true or false, got {enabled!r}")
        return cls(
            batch_size=batch,
            rows=int(grid[0]),
            cols=int(grid[1]),
            thumb_long_side=int_at(sheet, where, "thumb_long_side", 1),
            format=fmt,
            jpeg_quality=quality,
            background_rgb=(int(rgb[0]), int(rgb[1]), int(rgb[2])),
            label_px=int_at(sheet, where, "label_px", 1),
            cross_family_fraction=fraction_at(review, "review", "cross_family_check_fraction"),
            cross_family_seed=seed,
            workers=int_at(run, "review.run", "workers", 1),
            timeout_s=local_interval(
                value_at(run, "review.run", "timeout_s"), "review.run.timeout_s", DecisionConfigError
            ),
            teardown_timeout_s=local_interval(
                value_at(runtime, "runtime", "teardown_timeout_s"),
                "runtime.teardown_timeout_s",
                DecisionConfigError,
            ),
            read_ahead_batches=int_at(run, "review.run", "read_ahead_batches", 0),
            verdict_schema=text_at(review, "review", "verdict_schema"),
            user_folder=user_folder,
            monitor_sample_max=int_at(review, "review", "monitor_sample_max", 0),
            monitor_sample_seed=int_at(review, "review", "monitor_sample_seed", 0),
            audit_enabled=enabled,
            audit_per_reason_max=int_at(audit, "review.audit", "per_reason_max", 0),
            audit_seed=int_at(audit, "review.audit", "seed", 0),
        )

    @classmethod
    def from_config(cls, config: Any) -> ReviewSettings:
        from curation.profile import thaw

        return cls.from_values(thaw(config.values))
