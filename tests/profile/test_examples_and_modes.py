"""The three shipped example files: inspect level accepts them, run modes refuse the sentinels they read."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from curation.profile import MODES, SENTINEL_NAMES, ProfileError, load_profile
from profile_helpers import (
    ALL_EXAMPLES,
    DEV_EXAMPLE,
    EXAMPLE,
    OVERLAY,
    SENTINELS,
    has_problem,
    load_data,
    problems_of,
    text_of,
)

STATUS_MESSAGE = "set `status: ready`"


@pytest.mark.parametrize("cap", [None, True, -1])
def test_monitor_cap_rejects_invalid_profile_values(root: Path, ready: dict[str, Any], cap: Any) -> None:
    ready["review"]["monitor_sample_max"] = cap
    assert any(p.path == "review.monitor_sample_max" for p in problems_of(root, ready))


def test_monitor_cap_is_required_by_profile(root: Path, ready: dict[str, Any]) -> None:
    del ready["review"]["monitor_sample_max"]
    assert has_problem(problems_of(root, ready), "review.monitor_sample_max", "missing_key")


def test_sentinel_names_match_the_contract() -> None:
    assert tuple(SENTINEL_NAMES) == SENTINELS


@pytest.mark.parametrize("name", ALL_EXAMPLES)
def test_inspect_level_accepts_example_and_lists_sentinels_by_key_path(root: Path, name: str) -> None:
    config = load_profile(name, project_root=root)
    assert config["review"]["user_path"]["folder"] == "user"
    assert config.sentinels, "a template example carries sentinels"
    for use in config.sentinels:
        assert use.name in SENTINELS
        assert use.path and not use.path.startswith("."), use
        assert use.origin.startswith("configs/") and ":" in use.origin, use  # file:line of the value


def test_review_user_folder_is_required_by_the_profile(root: Path, ready: dict[str, Any]) -> None:
    del ready["review"]["user_path"]["folder"]
    assert has_problem(problems_of(root, ready), "review.user_path.folder", "missing_key")


@pytest.mark.parametrize(
    ("folder", "code"),
    [("audit-report.parquet", "pattern"), ("CON", "name"), ("dispatch", "name"), ("DiSpAtCh", "name")],
)
def test_review_user_folder_must_be_portable_and_cannot_shadow_a_file(
    root: Path, ready: dict[str, Any], folder: str, code: str
) -> None:
    ready["review"]["user_path"]["folder"] = folder
    assert has_problem(problems_of(root, ready), "review.user_path.folder", code)


def test_base_example_lists_known_sentinels_by_path(root: Path) -> None:
    uses = {u.path: u.name for u in load_profile(EXAMPLE, project_root=root).sentinels}
    assert uses["integrity.min_side_px"] == "fit_from_gt"
    assert "models.topiq-nr.revision" not in uses  # pinned from the PM's download record (decision 124)
    assert "models.siglip2-so400m.revision" not in uses  # pinned from the downloaded files
    assert uses["apply.output_root"] == "deploy_required"
    assert uses["vlm.roles.teacher.max_tokens"] == "design_required"
    assert uses["vlm.roles.scorer.sampling.seed"] == "design_required"


def test_sentinel_origin_names_the_file_that_set_the_value(root: Path) -> None:
    uses = {u.path: u for u in load_profile(DEV_EXAMPLE, project_root=root).sentinels}
    assert uses["vlm.backends.main.base_urls[0]"].origin.startswith("configs/curation.dev.example.yaml:")
    assert uses["integrity.min_side_px"].origin.startswith("configs/curation.example.yaml:")


def test_overlay_merges_over_its_parent(root: Path) -> None:
    config = load_profile(OVERLAY, project_root=root)
    assert config["storage"]["backend"] == "object"
    assert config["storage"]["scratch"]["tier"] == "pvc_rwx"
    assert "pvc" in config.values
    assert [f.name for f in config.files] == [EXAMPLE, OVERLAY]


@pytest.mark.parametrize("name", ALL_EXAMPLES)
@pytest.mark.parametrize("mode", sorted(MODES))
def test_run_level_refuses_each_example_and_names_every_sentinel_the_mode_reads(
    root: Path, name: str, mode: str
) -> None:
    inspect = load_profile(name, project_root=root)
    with pytest.raises(ProfileError) as info:
        load_profile(name, project_root=root, mode=mode)
    refused = {p.path for p in info.value.problems if p.code == "sentinel"}
    assert any(p.code == "status" for p in info.value.problems), "template status is refused"
    for path in refused:
        assert path in {u.path for u in inspect.sentinels}
    # `refusals()` is the single source: the problem list is exactly what the mode reads
    from curation.profile import reads

    expected = {r.path for r in reads.refusals(inspect.values, mode)}
    assert refused == expected


def test_template_status_message_says_how_a_profile_becomes_ready(root: Path) -> None:
    with pytest.raises(ProfileError) as info:
        load_profile(EXAMPLE, project_root=root, mode="decide")
    status = [p for p in info.value.problems if p.code == "status"]
    assert len(status) == 1
    assert STATUS_MESSAGE in status[0].message and "copy it" in status[0].message
    assert "status" == status[0].path


def test_ready_profile_loads_at_inspect_level_without_sentinels(root: Path, ready: dict[str, Any]) -> None:
    config = load_data(root, ready)
    assert config.sentinels == ()
    assert config["status"] == "ready"


@pytest.mark.parametrize("mode", sorted(MODES))
def test_ready_profile_runs_every_mode(root: Path, ready: dict[str, Any], mode: str) -> None:
    assert problems_of(root, ready, mode) == []


def test_template_status_is_refused_even_when_no_sentinel_is_left(root: Path, ready: dict[str, Any]) -> None:
    ready["status"] = "template"
    assert problems_of(root, ready) == []
    problems = problems_of(root, ready, "score")
    assert [p.code for p in problems] == ["status"]


@pytest.mark.parametrize(
    ("mode", "path", "sentinel"),
    [
        ("score", "paths.thumb_long_side", "fit_from_bench"),
        ("score", "storage.read.parallel_reads", "fit_from_bench"),
        ("route", "vlm.roles.scorer.sampling.seed", "design_required"),
        ("route", "vlm.backends.main.base_urls", "deploy_required"),
        ("route", "router.present_p_min", "fit_from_gt"),
        (
            "decide",
            "router.candidate_p_min",
            "fit_from_gt",
        ),  # S8 reads it; `present_p_min` it no longer reads (T-CANDKEYS)
        ("review-export", "review.batch_size", "fit_from_pilot"),
        ("apply", "apply.output_root", "deploy_required"),
    ],
)
def test_a_mode_refuses_a_sentinel_in_a_key_it_reads(
    root: Path, ready: dict[str, Any], mode: str, path: str, sentinel: str
) -> None:
    from profile_helpers import set_path

    if path == "router.present_p_min":
        set_path(ready, "router.present_auto_accept", True)
    set_path(ready, path, [sentinel] if path.endswith("base_urls") else sentinel)
    assert problems_of(root, ready) == []  # inspect level always accepts a sentinel here
    problems = problems_of(root, ready, mode)
    found = [p for p in problems if p.code == "sentinel" and p.path.split("[")[0] == path]
    assert found, text_of(problems)
    assert sentinel in found[0].message


@pytest.mark.parametrize(
    "mode", ["route"]
)  # S6 only: S8 reads `router.candidate_strong_p_min` instead (T-CANDKEYS)
def test_unfitted_present_cut_is_allowed_only_when_auto_accept_is_off(
    root: Path, ready: dict[str, Any], mode: str
) -> None:
    from profile_helpers import set_path

    set_path(ready, "router.present_p_min", "fit_from_gt")
    set_path(ready, "router.present_auto_accept", False)
    assert not [p for p in problems_of(root, ready, mode) if p.path == "router.present_p_min"]
    set_path(ready, "router.present_auto_accept", True)
    assert any(p.path == "router.present_p_min" for p in problems_of(root, ready, mode))


def test_route_allows_unfitted_absent_cuts_only_with_unfitted_present(
    root: Path, ready: dict[str, Any]
) -> None:
    from profile_helpers import set_path

    set_path(ready, "router.present_auto_accept", False)
    for path in ("router.present_p_min", "router.absent_p_max", "router.absent_proto_cos_max"):
        set_path(ready, path, "fit_from_gt")
    assert not [p for p in problems_of(root, ready, "route") if p.path.startswith("router.")]
    set_path(ready, "router.present_p_min", 0.9)
    assert any(p.path == "router.absent_p_max" for p in problems_of(root, ready, "route"))


def test_keyword_auto_accept_true_with_present_auto_accept_false_is_refused_by_the_profile(
    root: Path, ready: dict[str, Any]
) -> None:
    from profile_helpers import set_path

    set_path(ready, "router.present_auto_accept", False)
    set_path(ready, "router.keyword_auto_accept", False)
    assert not [p for p in problems_of(root, ready) if p.path == "router.keyword_auto_accept"]
    set_path(ready, "router.keyword_auto_accept", True)
    found = [p for p in problems_of(root, ready) if p.path == "router.keyword_auto_accept"]
    assert found and "present_auto_accept" in found[0].message, text_of(problems_of(root, ready))
    set_path(ready, "router.present_auto_accept", True)  # both on: today's behaviour, allowed
    assert not [p for p in problems_of(root, ready) if p.path == "router.keyword_auto_accept"]


def test_the_examples_ship_the_keyword_switch_off_and_no_is_own_in_the_keyword_head(
    root: Path, ready: dict[str, Any]
) -> None:
    from curation.profile import load_profile

    for name in ("curation.example.yaml", "curation.dev.example.yaml"):
        values = load_profile(root / "configs" / name, project_root=root).values
        assert values["router"]["keyword_auto_accept"] is False, name  # decision 210 for keywords
        assert "is_own" not in values["router"]["calibrator"]["keyword_features"], name


def test_decide_router_absent_sentinel_scope_and_stage_hash(root: Path, ready: dict[str, Any]) -> None:
    from curation.decision import DecisionSettings
    from curation.profile.reads import refusals
    from curation.profile.sentinels import Sentinel
    from profile_helpers import set_path

    numeric = load_data(root, ready, "decide")
    set_path(ready, "router.absent_p_max", "fit_from_gt")
    unfitted = load_data(root, ready, "decide")
    assert DecisionSettings.from_config(unfitted).router_absent_p_max is None
    assert (
        DecisionSettings.from_config(unfitted).stage_hash != DecisionSettings.from_config(numeric).stage_hash
    )
    assert any(p.path == "router.absent_p_max" for p in problems_of(root, ready, "route"))
    set_path(ready, "router.absent_proto_cos_max", "fit_from_gt")
    assert not [p for p in problems_of(root, ready, "decide") if p.path.startswith("router.absent_")]
    for key in ("vlm_present_p_min", "vlm_absent_p_max"):
        bad = {"decision": {key: Sentinel("fit_from_gt")}}
        assert any(r.path == f"decision.{key}" for r in refusals(bad, "decide"))
    for key in ("absent_p_max", "absent_proto_cos_max"):
        assert any(
            r.path == f"router.{key}"
            for r in refusals({"router": {key: Sentinel("fit_from_bench")}}, "decide")
        )


def test_dev_example_with_both_absent_cuts_unfitted_loads_for_decide(
    root: Path, ready: dict[str, Any]
) -> None:
    from profile_helpers import set_path

    for key in ("absent_p_max", "absent_proto_cos_max"):
        set_path(ready, f"router.{key}", "fit_from_gt")
    config = load_data(root, ready, "decide")
    assert all(
        config.get(f"router.{key}").name == "fit_from_gt" for key in ("absent_p_max", "absent_proto_cos_max")
    )


@pytest.mark.parametrize(
    ("mode", "path", "sentinel"),
    [
        ("score", "router.present_p_min", "fit_from_gt"),  # read by S6 only
        (
            "decide",
            "router.present_p_min",
            "fit_from_gt",
        ),  # S8 reads its own candidate_strong_p_min (T-CANDKEYS)
        ("route", "apply.output_root", "deploy_required"),
        ("decide", "paths.thumb_long_side", "fit_from_bench"),
        ("apply", "vlm.roles.teacher.max_tokens", "design_required"),
        ("review-export", "storage.read.parallel_reads", "fit_from_bench"),
    ],
)
def test_a_mode_ignores_a_sentinel_in_a_key_it_does_not_read(
    root: Path, ready: dict[str, Any], mode: str, path: str, sentinel: str
) -> None:
    from profile_helpers import set_path

    set_path(ready, path, sentinel)
    assert problems_of(root, ready, mode) == []


def test_fit_mode_never_refuses_a_fit_sentinel_but_refuses_other_sentinels(
    root: Path, ready: dict[str, Any]
) -> None:
    from profile_helpers import set_path

    set_path(ready, "router.present_p_min", "fit_from_gt")
    set_path(ready, "decision.recall_target", 0.98)
    assert problems_of(root, ready, "fit") == []
    set_path(ready, "ground_truth.min_items_per_class", "design_required")
    problems = problems_of(root, ready, "fit")
    assert has_problem(problems, "ground_truth.min_items_per_class", "sentinel")


def test_score_tolerates_fit_sentinels_in_pending_rows_but_labels_them(
    root: Path, ready: dict[str, Any]
) -> None:
    """The execution.md rows: `score` tolerates a fit_from_* threshold (the stage-doc conflict is a PM question)."""
    from profile_helpers import set_path

    set_path(ready, "filters.blur.threshold", "fit_from_gt")
    set_path(ready, "dedup.near_dup.phash_hamming_max", "fit_from_audit")
    assert problems_of(root, ready, "score") == []
    # `decide` (S8) applies the same keys, so it refuses them, and the message carries the pending question
    set_path(ready, "integrity.min_side_px", "fit_from_gt")
    found = [p for p in problems_of(root, ready, "decide") if p.path == "integrity.min_side_px"]
    assert found and "PENDING (PM)" in found[0].message


def test_the_crop_copies_keys_have_owners_with_the_option_on_or_off_and_the_modes_treat_the_band_as_pending(
    root: Path, ready: dict[str, Any]
) -> None:
    """T-CROP (decision 213): the band is read by S4 only while the option is on, but it keeps an unconditional owner row
    (`ReadRule.when` compares text and the switch is a bool; `stage_hash_input` feeds S8 only, S4's own hashes enter
    only while on, tests/dedup/test_crop_copies.py). The sweep therefore needs no conditional rule: both keys have
    owners whatever the switch says, `score` tolerates the unfitted band, and `fit` never reads it (it fits it)."""
    from curation.profile import reads
    from profile_helpers import set_path

    for switch in (False, True):
        set_path(ready, "dedup.crop_copies.enabled", switch)
        config = load_data(root, ready)
        assert reads.readers("dedup.crop_copies.enabled", config.values) == {"S4", "FIT"}
        assert reads.readers("dedup.crop_copies.band", config.values) == {"S4"}
        set_path(ready, "dedup.crop_copies.band", "fit_from_audit")
        assert problems_of(root, ready, "score") == []  # pending: the clusters phase reports `not_run`
        assert problems_of(root, ready, "fit") == []  # the fit mode produces it, so it never reads it
        refused = {p.path for p in problems_of(root, ready, "decide") if p.code == "sentinel"}
        assert "dedup.crop_copies.band" not in refused  # S8 does not read it
        set_path(ready, "dedup.crop_copies.band", {"sscd_cosine_min": 0.88, "semantic_cosine_min": 0.7})
        assert problems_of(root, ready, "score") == []


def test_the_fit_mode_accepts_the_fit_sentinels_it_produces_and_other_modes_refuse_them(
    root: Path, ready: dict[str, Any]
) -> None:
    from profile_helpers import set_path

    set_path(ready, "router.calibrator.kind", "fit_from_gt")
    set_path(ready, "router.precision_target", "fit_from_gt")
    assert problems_of(root, ready, "fit") == []
    refused = {p.path for p in problems_of(root, ready, "route") if p.code == "sentinel"}
    assert {"router.calibrator.kind", "router.precision_target"} <= refused


def test_a_fit_sentinel_is_tolerated_only_when_every_rule_that_reads_the_key_tolerates_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test double: a synthetic rule table (no shipped key has two rules), so the all-rules condition is exercised."""
    from curation.profile import Sentinel, reads

    values = {"x": {"y": Sentinel("fit_from_gt")}}
    lenient = reads.ReadRule("x.y", ("S5",), tolerant_in=("score",))
    strict = reads.ReadRule("x.*", ("S4",))
    monkeypatch.setattr(reads, "READ_RULES", (lenient,))
    assert reads.refusals(values, "score") == []
    monkeypatch.setattr(reads, "READ_RULES", (lenient, strict))
    assert [r.path for r in reads.refusals(values, "score")] == ["x.y"]
    assert reads.refusals(values, "fit") == []  # the fit mode produces the value


def test_object_storage_sentinels_are_read_only_when_the_backend_is_object(
    root: Path, ready: dict[str, Any]
) -> None:
    from profile_helpers import set_path

    set_path(ready, "storage.object.region", "deploy_required")
    assert problems_of(root, ready, "score") == []  # backend posix: the object block is not read
    set_path(ready, "storage.backend", "object")
    set_path(ready, "storage.data_root", "s3://bucket/prefix")
    problems = problems_of(root, ready, "score")
    assert has_problem(problems, "storage.object.region", "sentinel")


def test_decide_refuses_a_missing_verdict_schema_file(root: Path, ready: dict[str, Any]) -> None:
    (root / "contracts" / "schemas" / "agent_review.v0.schema.json").unlink()
    problems = problems_of(root, ready, "decide")
    assert has_problem(problems, "review.verdict_schema", "schema_ref")
    assert problems_of(root, ready, "score") == []  # `score` does not read it


def test_decide_refuses_an_invalid_verdict_schema_file(root: Path, ready: dict[str, Any]) -> None:
    (root / "contracts" / "schemas" / "agent_review.v0.schema.json").write_text('{"type": 12}', "utf-8")
    assert has_problem(problems_of(root, ready, "decide"), "review.verdict_schema", "schema_ref")


def test_unknown_mode_is_a_programming_error(root: Path) -> None:
    config = load_profile(EXAMPLE, project_root=root)
    with pytest.raises(ValueError, match="unknown run mode"):
        config.check_mode("nonsense", root)


def test_all_problems_are_listed_not_only_the_first(root: Path, ready: dict[str, Any]) -> None:
    from profile_helpers import set_path

    set_path(ready, "decision.recall_target", 7)
    set_path(ready, "export.format", "csv")
    set_path(ready, "features.phash_bits", "many")
    problems = problems_of(root, ready)
    assert {p.path for p in problems} >= {"decision.recall_target", "export.format", "features.phash_bits"}
