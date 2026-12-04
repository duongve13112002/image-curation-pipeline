"""Stage-hash components of S2 (T-ADOPTSTALE, decision 265).

What a shard stores, per `gpu_pass/shard.py`: a model's output under its preprocessing and precision (`model.<slot>`: the
whole artifact identity), the `watermark_p` column picks one probability by `positive_label` (shard.py:469), and the
detector's score rows are the maximum over the classes of a level (shard.py:443-451). A changed label or class map changes
what a stored column means, so they are `format.` components and are refused. The detector's gate
(`run_on.mode` and `min_nsfw_level`, shard.py:286-304) decides which images get a row and never what a row means, so it is the
`config` component: a kept shard simply has the rows its own gate produced. After a gate is lowered, a kept shard lacks
detector rows for the images between the two cuts (a missing row is doubt in S5, never a pass); the run report counts the
kept shards so this is visible.
"""

from __future__ import annotations

from typing import Any

from curation.profile.enums import SCHEDULE_LAZY
from curation.storage.adopt import FORMAT_PREFIX, MODEL_PREFIX, StageAdoption, build_parts

from . import stagehash
from .settings import GpuPassSettings

STAGE = "gpu_pass"  # protocol-bound: the state stage name (`gpu_pass.plan.STAGE`; a test keeps them equal)


def hash_parts(
    settings: GpuPassSettings, versions: dict[str, str] | None = None, *, code: str | None = None
) -> dict[str, str]:
    """Components of the S2 stage hash. Every value of `GpuPassSettings.hash_view()` lands in exactly one of them.
    `code` is the code version of the pass: None reads `stagehash.CODE_VERSION` at call time, as before the parameter
    existed; the late pass of lazy mode passes its own (`gpu_pass/passes.py`)."""
    gate: dict[str, Any] = {}
    identity: dict[str, Any] = {f"{FORMAT_PREFIX}integrity.max_image_pixels": settings.max_image_pixels}
    for s in settings.slots:
        identity[f"{MODEL_PREFIX}{s.slot}"] = {"model": s.model.model_id, "identity": s.model.identity()}
        base = f"{FORMAT_PREFIX}gpu_pass.heads.{s.slot}"
        identity[f"{base}.positive_label"] = s.positive_label
        if s.detector is not None:
            identity[f"{base}.class_levels"] = [list(pair) for pair in s.detector.class_levels]
            gate[s.slot] = {"run_mode": s.detector.run_mode, "min_nsfw_level": s.detector.min_nsfw_level}
    if settings.schedule_mode == SCHEDULE_LAZY:
        # T-030 Part 3: the mode is identity, present in lazy parts only (eager parts keep their bytes). A component on
        # one side only counts as changed (`storage/adopt.py` `identity_changes`), so no shard is kept across a mode change
        identity[f"{FORMAT_PREFIX}gpu_pass.schedule.mode"] = settings.schedule_mode
    return build_parts(
        config=gate,
        identity=identity,
        libraries=versions if versions is not None else stagehash.library_versions(settings),
        code=code if code is not None else stagehash.CODE_VERSION,
    )


def adoption_of(settings: GpuPassSettings, versions: dict[str, str] | None = None) -> StageAdoption | None:
    if STAGE not in settings.adopt_stale_config:
        return None
    return StageAdoption.of(hash_parts(settings, versions))
