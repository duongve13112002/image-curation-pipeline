"""T-030 Part 3 (decision 425), code turn 2: the late planner and the pass spec of `gpu_pass.schedule.mode: lazy`.

Covered here: the digest tags, `plan_late_jobs` over a really decoded synthetic tree, and the identity of the early
and the late pass. The shared pass body and the late run are tested in `test_t030p3_late_pass.py`.

Platform note (Linux and Python 3.11): the decode pass runs inline in this process; no GPU, spawn or OS-specific call."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from curation.gpu_pass import GpuPassConfigError, GpuPassSettings, plan_jobs, stage_hash_of
from curation.gpu_pass.adopt import hash_parts
from curation.gpu_pass.passes import (
    EARLY_SAFE_POINT,
    LATE_CODE_VERSION,
    LATE_SAFE_POINT,
    early_spec,
    late_spec,
    late_view,
)
from curation.gpu_pass.plan import LATE_STAGE, LATE_TAG, REFERENCE_TAG, STAGE, input_digest_of, plan_late_jobs
from curation.gpu_pass.stagehash import CODE_VERSION
from curation.profile import load_profile, thaw
from curation.storage.adopt import build_parts
from gp_helpers import build_decoded, gp_values

REPO = Path(__file__).resolve().parents[2]
VERSIONS = (CODE_VERSION, LATE_CODE_VERSION)


def _values(root: Path, mode: str) -> dict[str, Any]:
    """`gp_values` plus the blocks the lazy partition reads, taken from the shipped dev profile (validated values, so
    the partition sees a real profile shape: `watermark` only flags, so its head is the one late slot here)."""
    shipped = thaw(load_profile(REPO / "configs/curation.dev.example.yaml", project_root=REPO).values)
    values = gp_values(root)
    values["gpu_pass"]["schedule"] = {"mode": mode}
    for block in ("filters", "dedup", "export"):
        values[block] = shipped[block]
    return values


def _settings(root: Path, mode: str) -> GpuPassSettings:
    return GpuPassSettings.from_values(_values(root, mode))


def test_the_reference_digest_keeps_its_bytes_and_a_late_list_never_equals_a_reference_list() -> None:
    cids = ("sha256:a", "sha256:b")
    image = input_digest_of("shard-1", "sha256:thumbs")
    assert input_digest_of("shard-1", "sha256:thumbs", cids) == input_digest_of(
        "shard-1", "sha256:thumbs", cids, REFERENCE_TAG
    )
    reference = input_digest_of("shard-1", "sha256:thumbs", cids)
    late = input_digest_of("shard-1", "sha256:thumbs", cids, LATE_TAG)
    assert len({image, reference, late}) == 3
    # an empty late list is still a late job: it must not look like the whole-shard image job
    assert input_digest_of("shard-1", "sha256:thumbs", (), LATE_TAG) != image
    # pinned: the bytes every committed reference shard was hashed with
    assert REFERENCE_TAG == "gpu_pass.reference.v1"


def test_eager_has_no_late_pass_and_its_spec_is_the_identity_the_readers_use(root: Path) -> None:
    eager = _settings(root, "eager")
    spec = early_spec(eager)
    assert (spec.stage, spec.stage_hash, spec.safe_point) == (STAGE, stage_hash_of(eager), EARLY_SAFE_POINT)
    assert spec.parts == hash_parts(eager) and spec.settings is eager and not spec.selected_only
    assert eager.late == ()
    with pytest.raises(GpuPassConfigError, match="only under gpu_pass.schedule.mode: lazy"):
        late_view(eager)
    with pytest.raises(GpuPassConfigError):
        late_spec(eager)


def test_the_late_spec_has_its_own_stage_hash_parts_and_no_adoption(root: Path) -> None:
    lazy = _settings(root, "lazy")
    assert [s.slot for s in lazy.late] == ["watermark_p"]  # gp_values enables iqa, nsfw_level and watermark_p
    early, late = early_spec(lazy), late_spec(lazy)
    assert early.stage == STAGE and late.stage == LATE_STAGE == "gpu_pass_late"
    assert late.safe_point == LATE_SAFE_POINT != early.safe_point
    assert late.selected_only and late.adopt is None
    assert [s.slot for s in late.settings.slots] == ["watermark_p"] and late.settings.late == ()
    early_slots = [s.slot for s in early.settings.slots]
    assert early_slots == ["main_embedding", "copy_descriptor", "iqa", "nsfw_level"]
    assert len({early.stage_hash, late.stage_hash, stage_hash_of(_settings(root, "eager"))}) == 3
    # the late parts carry the late code version and the late slot only
    assert late.parts["code"] != early.parts["code"]
    code_part = {v: build_parts(config={}, identity={}, libraries={}, code=v)["code"] for v in VERSIONS}
    assert late.parts["code"] == code_part[LATE_CODE_VERSION]
    assert early.parts["code"] == code_part[CODE_VERSION]
    assert any(name.endswith("watermark_p") for name in late.parts)
    assert not any(name.endswith(".iqa") or name.endswith("main_embedding") for name in late.parts)


def test_a_listed_stage_gives_the_early_pass_an_adoption_and_the_late_pass_none(root: Path) -> None:
    values = _values(root, "lazy")
    values["runtime"]["adopt_stale_config"] = ["gpu_pass"]
    lazy = GpuPassSettings.from_values(values)
    assert early_spec(lazy).adopt is not None
    assert late_spec(lazy).adopt is None


def test_late_jobs_hold_the_wanted_contents_of_each_image_shard_and_bind_the_list(root: Path) -> None:
    store, _, _ = build_decoded(root, count=10)  # shards of 4: three decode shards
    lazy = _settings(root, "lazy")
    image_jobs = plan_jobs(store, lazy)
    assert len(image_jobs) == 3
    held: dict[str, list[str]] = {}
    for job in image_jobs:
        state = store.read_state("decode", job.shard_id)
        assert state is not None
        key = next(f.key for f in state.files if f.key.endswith("/features.parquet"))
        held[job.shard_id] = store.read_table(state, key).column("content_id").to_pylist()
    first, second, third = (held[j.shard_id] for j in image_jobs)
    wanted = {first[0], first[2], third[0]}  # nothing of the second shard
    jobs = plan_late_jobs(store, lazy, wanted)
    # one late job per image shard, in the same order
    assert [j.shard_id for j in jobs] == [j.shard_id for j in image_jobs]
    assert jobs[0].content_ids == tuple(sorted({first[0], first[2]}))
    assert jobs[1].content_ids == ()  # an empty job, never None: the parent commits it with no model
    assert jobs[2].content_ids == (third[0],)
    assert all(j.content_ids is not None for j in jobs)
    # a late digest never equals the image job's, and it binds the list
    assert all(a.input_digest != b.input_digest for a, b in zip(jobs, image_jobs, strict=True))
    moved = plan_late_jobs(store, lazy, (wanted - {first[2]}) | {second[1]})
    changed = [a.shard_id for a, b in zip(jobs, moved, strict=True) if a.input_digest != b.input_digest]
    assert changed == [jobs[0].shard_id, jobs[1].shard_id]  # only the shards whose list changed
    assert plan_late_jobs(store, lazy, wanted) == jobs  # deterministic
    # a content no shard holds selects nothing
    assert [j.content_ids for j in plan_late_jobs(store, lazy, {"sha256:absent"})] == [(), (), ()]
    # the sorted tuple `wanted_of` returns, in any order, plans the same jobs (and digests) as the set
    as_tuple = tuple(sorted(wanted))
    assert plan_late_jobs(store, lazy, as_tuple) == plan_late_jobs(store, lazy, as_tuple[::-1]) == jobs


def test_p3c3_a_wanted_tuple_is_hashed_once_and_never_scanned_per_image_row(root: Path) -> None:
    """Fix round 1 (review finding P3C3): the callers hand the planner a tuple; a membership scan of it per image row
    costs rows x contents comparisons. Counted here with a string type that records every `==`."""
    store, _, _ = build_decoded(root, count=10)
    lazy = _settings(root, "lazy")

    class Counted(str):
        checks = 0
        __hash__ = str.__hash__

        def __eq__(self, other: object) -> bool:
            Counted.checks += 1
            return super().__eq__(other)

    counts = []
    for size in (100, 200):
        absent = tuple(Counted(f"sha256:{i:064x}") for i in range(size))  # contents held by no shard here
        Counted.checks = 0
        assert [j.content_ids for j in plan_late_jobs(store, lazy, absent)] == [(), (), ()]
        counts.append(Counted.checks)
    assert counts == [0, 0]  # a tuple scan makes one comparison per (image row, wanted content)


def test_the_late_stage_cannot_be_listed_for_adoption_and_the_refusal_names_it(root: Path) -> None:
    """Design D3: a late shard is current only under its exact hash, so `runtime.adopt_stale_config` refuses the
    stage at load: in the pure validator (the profile rule calls it) and in the S2 settings."""
    from curation.profile.adopt import ADOPTABLE_STAGES, adopt_problems, parse_adopt_list

    assert STAGE in ADOPTABLE_STAGES and LATE_STAGE not in ADOPTABLE_STAGES
    assert adopt_problems([STAGE]) == []
    [(index, message)] = adopt_problems([STAGE, LATE_STAGE])
    assert index == 1 and repr(LATE_STAGE) in message and "cannot have shards kept" in message
    with pytest.raises(ValueError, match=r"adopt_stale_config\[0\]: 'gpu_pass_late' cannot have shards kept"):
        parse_adopt_list({"adopt_stale_config": [LATE_STAGE]})
    for mode in ("eager", "lazy"):
        values = _values(root, mode)
        values["runtime"]["adopt_stale_config"] = [LATE_STAGE]
        with pytest.raises(GpuPassConfigError, match="'gpu_pass_late' cannot have shards kept"):
            GpuPassSettings.from_values(values)
        values["runtime"]["adopt_stale_config"] = [STAGE]  # the control: the early stage is accepted
        assert GpuPassSettings.from_values(values).adopt_stale_config == (STAGE,)
