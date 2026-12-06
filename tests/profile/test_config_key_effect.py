"""Every profile key has an owner stage, and changing it changes that stage's hash input (and no other's).

`reads.py` is a table maintained by hand from the stage documents; this test fails when a key is added to the
schema without an owner row, or a row names the wrong stage, so the per-stage hash (docs/execution.md#stage-hash)
cannot silently ignore a key. The variant profile binds every backend to a role and uses the object backend and
the PVC tier, so keys that are read only under those settings are covered too.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from curation.profile import MODES, Config, FrozenDict, reads, thaw
from curation.profile.config import hashed_values
from profile_helpers import load_data, set_path

STAGES = tuple(sorted({s for stages in MODES.values() for s in stages} | set(reads.PIPELINE_STAGES)))


@pytest.fixture
def variant(root: Path, ready: dict[str, Any]) -> Config:
    set_path(ready, "storage.backend", "object")
    set_path(ready, "storage.data_root", "s3://bucket/prefix")
    set_path(ready, "storage.scratch.tier", "pvc_rwx")
    set_path(
        ready,
        "pvc",
        {
            "access_mode": "ReadWriteMany",
            "mount_path": "/mnt/shared",
            "backend_fs": "nfs",
            "shared_with": ["pod-a"],
        },
    )
    set_path(ready, "vlm.roles.teacher.backend", "cloud_claude")
    set_path(ready, "vlm.roles.relation_labeler.backend", "cloud_gemini")
    set_path(ready, "filters.nsfw.safe_labels", ["neutral"])  # T-NSFWFIT2: the optional pair, given whole
    set_path(ready, "filters.nsfw.safe_probability_max", 0.0002)
    # T-REFFALLBACK (decision 292): the optional reference block, given whole so every check here sees its keys; its cuts
    # are the profile's own router cuts (the example profiles leave the block out: references stay off)
    router = ready["router"]
    set_path(
        ready,
        "router.reference",
        {"features": ["z", "ref_max_z"], "artifact": "router_reference_calibrator.json"},
    )
    for cut in ("present_p_min", "absent_p_max", "absent_proto_cos_max", "candidate_p_min"):
        set_path(ready, f"router.reference.{cut}", copy.deepcopy(router[cut]))
    evidence = root / "evidence" / "fit" / "r1" / "fit_evidence.md"  # the `fitted` block cites a report
    evidence.parent.mkdir(parents=True)
    evidence.write_text("# evidence", encoding="utf-8")
    start = ready["filters"]["min_side"]["start"]  # and the record of the run that adopted the listed value
    (evidence.parent / "fit_result.json").write_text(
        json.dumps({"origin": "dev", "values": {"filters.min_side.start": start}}), encoding="utf-8"
    )
    set_path(
        ready,
        "fitted",
        {
            "origin": "dev",
            "evidence": ["evidence/fit/r1/fit_evidence.md"],
            "keys": ["filters.min_side.start"],
        },
    )
    return load_data(root, ready)


def _changed(value: Any) -> Any:
    if isinstance(value, bool):
        return not value
    if isinstance(value, int):
        return value + 1
    if isinstance(value, float):
        return value + 0.5
    if isinstance(value, str):
        return value + "x"
    if value is None:
        return "x"
    if isinstance(value, (list, tuple)):
        return ["x"]
    return {"x": 1}  # an empty map


def _with_leaf(config: Config, path: str, new: Any) -> Config:
    data = thaw(config.values)
    cur: Any = data
    parts = _split(path)
    families = "ground_truth.silver.families."
    if path.startswith(
        families
    ):  # a model id is a key and may carry dots (`gpt-6.1-sol`): it is one path part
        parts = [*_split(families.rstrip(".")), path[len(families) :]]
    for part in parts[:-1]:
        cur = cur[part]
    cur[parts[-1]] = new
    return Config(values=FrozenDict(data), origins=config.origins, files=config.files)


def _split(path: str) -> list[str | int]:
    out: list[str | int] = []
    for chunk in path.split("."):
        name, *indexes = chunk.split("[")
        out.append(name)
        out.extend(int(i.rstrip("]")) for i in indexes)
    return out


def _leaves(config: Config) -> list[tuple[str, Any]]:
    return list(reads.iter_leaves(config.values))


@pytest.mark.parametrize(
    "leaf", ["model_path", "model_size", "model_sha256", "labels", "min_probability", "probability_evidence"]
)
def test_language_evaluation_changes_profile_not_stage_hashes(variant: Config, leaf: str) -> None:
    path = "embedding.bakeoff.language." + leaf
    original = variant.values["embedding"]["bakeoff"]["language"][leaf]
    changed = _with_leaf(variant, path, _changed(original))
    for config in (variant, changed):
        for key, _ in reads.iter_leaves(config.get(path), path):
            assert reads.static_owners(key) == reads.readers(key, config.values) == {"A5"}
    assert variant.config_hash() != changed.config_hash()
    assert variant.stage_hash_inputs() == changed.stage_hash_inputs()
    assert all(variant.stage_view(stage) == changed.stage_view(stage) for stage in STAGES)


def test_pixel_limit_changes_s2_stage_view_and_hash_input(variant: Config) -> None:
    value = variant.values["integrity"]["max_image_pixels"]
    changed = _with_leaf(variant, "integrity.max_image_pixels", value + 1)
    assert "S2" in reads.readers("integrity.max_image_pixels", variant.values)
    assert variant.stage_view("S2") != changed.stage_view("S2")
    assert variant.stage_hash_input("S2") != changed.stage_hash_input("S2")


@pytest.mark.parametrize(
    ("pattern", "path", "expected"),
    [
        ("a.b", "a.b", True),
        ("a.b", "a.b.c", False),  # a rule for a leaf never claims a deeper key
        ("a.b.c", "a.b", False),
        ("a.*", "a.x", True),
        ("a.*", "a.x.y", False),
        ("a.*.c", "a.x.c", True),
        ("a.**", "a.x.y.z", True),
        ("a.**", "b.x", False),
        ("a.b", "a.b[]", True),  # the items of a list are read with the list key
        ("a.b", "a.c[]", False),
    ],
)
def test_a_read_rule_pattern_matches_exactly_the_keys_it_names(
    pattern: str, path: str, expected: bool
) -> None:
    assert reads._matches(pattern, path) is expected


def _inactive_by_condition(path: str, values: Any) -> bool:
    """A key that only a conditional rule (`when`) governs, whose condition is false here: for example
    `storage.posix.**` while `storage.backend` is `object`. No stage reads it in this configuration."""
    for rule in reads.READ_RULES:
        if rule.when is not None and reads._matches(rule.pattern, reads.normalize(path)):
            return not any(r is rule for r in reads.matching_rules(path, values))
    return False


def test_every_leaf_of_the_profile_has_an_owner_stage(variant: Config) -> None:
    unowned = [
        p
        for p, _ in _leaves(variant)
        if not reads.readers(p, variant.values) and not _inactive_by_condition(p, variant.values)
    ]
    assert not unowned, f"keys no stage reads (add a READ_RULES row): {unowned}"


def test_every_read_rule_matches_some_key_of_the_profile(variant: Config) -> None:
    paths = [p for p, _ in _leaves(variant)]
    dead = [
        r.pattern
        for r in reads.READ_RULES
        if not any(reads._matches(r.pattern, reads.normalize(p)) for p in paths)
    ]
    assert dead == [], f"rows matching no key (stale after a schema change): {dead}"


def test_changing_a_key_changes_its_owner_stage_input_and_no_other_stage(variant: Config) -> None:
    leaves = _leaves(variant)
    baseline = variant.stage_hash_inputs()
    assert baseline == {stage: variant.stage_hash_input(stage) for stage in baseline}  # both forms agree
    assert set(STAGES) <= set(baseline)
    failures: list[str] = []
    for path, value in leaves:
        changed = _with_leaf(variant, path, _changed(value))
        # Operational clocks are validated by CORE and change only the full profile identity; an inert key that
        # `hashed_values` leaves out before and after the change (T-032: a probe key while the probe is off) moves none.
        # T-GPUSTART: the GPU worker lifecycle bounds are operational clocks too (`reads.UNHASHED_CLOCKS`)
        owners = (
            set()
            # T-S2OVERLAP: a reordering resource proven byte-equal (`reads.UNHASHED_RESOURCES`) is outside the views too
            if path in reads.UNHASHED_CLOCKS
            or path in reads.UNHASHED_RESOURCES
            or path.startswith(reads.EVALUATION_LANGUAGE_PREFIX)
            or _left_out_of_hashes(variant, changed, path)
            else reads.readers(path, variant.values)
        )
        if path == "decision.run.workers":
            owners.discard("S8")  # worker count controls scheduling, not S8 results
        if path in {
            "decision.run.cluster_index_max_bytes",
            "concepts.probe.population_cache_max_bytes",
        } or path.startswith(reads.FILESYSTEM_ALLOWLIST + "["):
            owners.clear()  # admission controls (memory, filesystem allowlist) change resources, not stage results
        after = changed.stage_hash_inputs()
        for stage in STAGES:
            moved = after[stage] != baseline[stage]
            if stage in owners and not moved:
                failures.append(f"{path}: owner {stage} input did not change")
            if stage not in owners and moved and not _rebinds(path):
                failures.append(f"{path}: {stage} input changed but it is not an owner")
    assert not failures, "\n".join(failures[:40])


def test_reference_ann_moves_s6_and_fit_only(variant: Config) -> None:
    """T-REFINFO B5 finish check: `router.candidates.reference_ann` reruns S6 and later readers, never S2 or S3."""
    baseline = variant.stage_hash_inputs()
    after = _with_leaf(variant, "router.candidates.reference_ann", True).stage_hash_inputs()
    moved = {stage for stage in baseline if after[stage] != baseline[stage]}
    assert moved == {"S6", "FIT"}
    assert reads.readers("router.candidates.reference_ann", variant.values) == {"S6", "FIT"}


def test_reference_block_moves_s6_and_fit_only(variant: Config) -> None:
    """T-REFFALLBACK (decision 292): the `router.reference` block reruns S6 and the fit, never S2 or S3. The variant holds
    the block, so the baseline is the variant without it (references off)."""
    data = thaw(variant.values)
    del data["router"]["reference"]
    off = Config(values=FrozenDict(data), origins=variant.origins, files=variant.files)
    baseline = off.stage_hash_inputs()
    after = variant.stage_hash_inputs()
    assert {stage for stage in baseline if after[stage] != baseline[stage]} == {"S6", "FIT"}
    assert reads.readers("router.reference.candidate_p_min", variant.values) == {"S6", "FIT"}


@pytest.mark.parametrize(
    ("path", "value"), [("decision.user_reject_final", False), ("decision.reject_min_judges", 3)]
)
def test_the_review_reject_rules_move_s8_only(variant: Config, path: str, value: Any) -> None:
    """Decisions 375 and 387: the keys that decide when a review reject removes an image rerun S8 and nothing else. The
    owner is pinned here because the generic owner test reads it from the same read table it checks."""
    baseline = variant.stage_hash_inputs()
    after = _with_leaf(variant, path, value).stage_hash_inputs()
    assert {stage for stage in baseline if after[stage] != baseline[stage]} == {"S8"}
    assert reads.readers(path, variant.values) == {"S8"}


def _rebinds(path: str) -> bool:
    """Changing which backend a role uses (or the storage backend) legitimately moves other keys between stages; so does
    the probe switch (T-032), which brings the fitted `decision.probe` cuts into the S8 view."""
    return path.endswith(".backend") or path in ("storage.backend", "concepts.probe.enabled")


def _left_out_of_hashes(before: Config, after: Config, path: str) -> bool:
    def hashed(c: Config) -> set[str]:
        return {p for p, _ in reads.iter_leaves(hashed_values(c.values))}

    return path not in hashed(before) and path not in hashed(after)


def test_stage_inputs_are_independent_of_unrelated_keys(variant: Config) -> None:
    far = _with_leaf(variant, "ground_truth.seed", 12345)
    assert far.stage_hash_input("S4") == variant.stage_hash_input("S4")
    assert far.stage_hash_input("G") != variant.stage_hash_input("G")


@pytest.mark.parametrize(
    ("path", "g_reads"),
    [
        ("input.folder_mode.keyword_separator", True),
        ("input.folder_mode.keyword_compare.case_fold", True),
        ("input.folder_mode.keyword_compare.unicode_normalization", True),
        ("input.folder_mode.concept_text_file.names[0]", True),
        ("input.folder_mode.concept_csv.folder_column", True),
        ("input.folder_mode.precedence[0]", True),
        ("input.folder_mode.csv_match.trim", False),  # the builder never matches folder names to CSV rows
    ],
)
def test_the_ground_truth_stage_reads_the_folder_mode_keys_the_builder_uses(
    variant: Config, path: str, g_reads: bool
) -> None:
    """The builder shares S3's concept-file and keyword rules, so a change there must rebuild its scenarios."""
    leaves = dict(_leaves(variant))
    assert path in leaves, f"{path} is not a leaf of the example profile"
    assert ("G" in reads.readers(path, variant.values)) is g_reads, path
    changed = _with_leaf(variant, path, _changed(leaves[path]))
    assert (changed.stage_hash_input("G") != variant.stage_hash_input("G")) is g_reads, path


def test_stage_hash_input_names_the_stage_and_its_keys(variant: Config) -> None:
    text = variant.stage_hash_input("S6").decode("utf-8")
    assert text.startswith('{"keys":{') and '"stage":"S6"' in text
    assert "router.present_p_min" in text and "ground_truth" not in text


def test_the_stage_hash_input_does_not_depend_on_dict_order(root: Path, ready: dict[str, Any]) -> None:
    first = load_data(root, ready)
    shuffled = copy.deepcopy(ready)
    shuffled["vlm"] = dict(reversed(list(shuffled["vlm"].items())))
    shuffled["router"] = dict(reversed(list(shuffled["router"].items())))
    second = load_data(root, shuffled)
    assert first.canonical_json() == second.canonical_json()
    assert first.stage_hash_input("S7") == second.stage_hash_input("S7")
    assert first.config_hash() == second.config_hash()
