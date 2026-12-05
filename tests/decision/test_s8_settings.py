"""`DecisionSettings`: every value comes from the profile fragment, each refusal names its dotted key, a `fit_from_*` sentinel
is refused (R-004), and a non-default value reaches the policy (override test)."""

from __future__ import annotations

from typing import Any

import pytest
from s8_helpers import CONFIG_HASH, STAGE_INPUT, set_in, settings, values

from curation.decision import DecisionConfigError, DecisionSettings
from curation.profile.sentinels import Sentinel


class _InputsDouble:
    """TEST DOUBLE: the two readers `build_policy` uses."""

    def relations(self) -> None:
        return None

    def concept_keywords(self) -> dict[tuple[str, int], tuple[str, ...]]:
        return {("a", 0): ("cat",)}

    def generated_concepts(self) -> frozenset[tuple[str, int]]:
        return frozenset()


@pytest.mark.parametrize("switch", [True, False])
def test_the_policy_carries_the_keyword_switch_and_the_candidate_strong_cut(switch: bool) -> None:
    from curation.decision.run import build_policy

    v = set_in(set_in(values(), "router.keyword_auto_accept", switch), "router.candidate_strong_p_min", 0.7)
    policy, _ = build_policy(settings(v), _InputsDouble())  # type: ignore[arg-type]
    assert policy.keyword_auto_accept is switch and policy.candidate_strong_p_min == 0.7


def test_an_unfitted_strong_cut_loads_as_none_and_the_run_warns_naming_it() -> None:
    from curation.decision.run import CANDIDATE_STRONG_UNFITTED, build_policy

    s = settings(set_in(values(), "router.candidate_strong_p_min", Sentinel("fit_from_gt")))
    assert s.candidate_strong_p_min is None
    policy, warnings = build_policy(s, _InputsDouble())  # type: ignore[arg-type]
    assert policy.candidate_strong_p_min is None and CANDIDATE_STRONG_UNFITTED in warnings
    assert CANDIDATE_STRONG_UNFITTED not in build_policy(settings(), _InputsDouble())[1]  # type: ignore[arg-type]


def test_values_are_read_from_the_profile() -> None:
    s = settings()
    assert (s.vlm_present_p_min, s.vlm_absent_p_max, s.router_absent_p_max) == (0.8, 0.2, 0.1)
    assert (s.workers, s.max_tags, s.add_parent_tag, s.review_budget_fraction) == (2, None, False, 0.5)
    assert (s.scorer_prompt_id, s.keyword_prompt_id, s.max_calls_per_cluster) == ("score_v1", "kw_v1", 4)
    assert s.source_mode("a") == "folder" and s.source_mode("f") == "free_style"
    assert s.verdict_schema == "agent_review.v0" and s.config_hash == CONFIG_HASH
    assert s.chunk_set is None  # the test profile names no chunk set: the unnamed layout


@pytest.mark.parametrize(
    ("path", "value", "check"),
    [
        ("decision.vlm_present_p_min", 0.9, lambda s: s.vlm_present_p_min == 0.9),
        ("decision.vlm_absent_p_max", 0.05, lambda s: s.vlm_absent_p_max == 0.05),
        ("decision.vlm_candidate_present_p_min", 0.95, lambda s: s.vlm_candidate_present_p_min == 0.95),
        ("decision.vlm_candidate_absent_p_max", 0.01, lambda s: s.vlm_candidate_absent_p_max == 0.01),
        ("decision.run.workers", 7, lambda s: s.workers == 7),
        ("decision.run.cluster_index_max_bytes", 2000000, lambda s: s.cluster_index_max_bytes == 2000000),
        ("decision.review_budget_fraction", 0.01, lambda s: s.review_budget_fraction == 0.01),
        ("router.absent_p_max", 0.3, lambda s: s.router_absent_p_max == 0.3),
        ("router.candidate_strong_p_min", 0.7, lambda s: s.candidate_strong_p_min == 0.7),
        ("router.keyword_auto_accept", False, lambda s: s.keyword_auto_accept is False),
        ("concepts.max_tags", 3, lambda s: s.max_tags == 3),
        ("concepts.add_parent_tag", True, lambda s: s.add_parent_tag is True),
        ("vlm.max_calls_per_cluster", 9, lambda s: s.max_calls_per_cluster == 9),
        ("vlm.stage.chunk_set", "sc-a5b96892", lambda s: s.chunk_set == "sc-a5b96892"),  # T-VLMFITID
        ("vlm.roles.scorer.prompt_id", "other_prompt", lambda s: s.scorer_prompt_id == "other_prompt"),
        ("review.verdict_schema", "agent_review.v1", lambda s: s.verdict_schema == "agent_review.v1"),
        ("input.folder_mode.keyword_compare.case_fold", False, lambda s: not s.compare.case_fold),
        (
            "input.folder_mode.keyword_compare.unicode_normalization",
            "NFKC",
            lambda s: s.compare.normalization == "NFKC",
        ),
    ],
)
def test_a_non_default_value_is_taken(path: str, value: Any, check: Any) -> None:
    assert check(settings(set_in(values(), path, value)))


@pytest.mark.parametrize(
    ("path", "value", "message"),
    [
        ("decision.vlm_present_p_min", Sentinel("fit_from_gt"), "sentinel"),
        ("decision.vlm_absent_p_max", Sentinel("fit_from_gt"), "sentinel"),
        ("router.absent_p_max", Sentinel("fit_from_bench"), "sentinel"),
        ("router.absent_p_max", -0.1, "in \\[0, 1\\]"),
        ("router.candidate_strong_p_min", 1.5, "in \\[0, 1\\]"),
        ("router.candidate_strong_p_min", Sentinel("fit_from_bench"), "sentinel"),
        ("router.candidate_strong_p_min", True, "in \\[0, 1\\]"),
        ("router.keyword_auto_accept", "yes", "true or false"),
        ("router.keyword_auto_accept", 1, "true or false"),
        ("router.keyword_auto_accept", Sentinel("fit_from_gt"), "sentinel"),
        ("decision.vlm_present_p_min", None, "must not be null"),
        ("decision.vlm_present_p_min", 1.5, "in \\[0, 1\\]"),
        ("decision.vlm_absent_p_max", -0.1, "in \\[0, 1\\]"),
        ("decision.vlm_absent_p_max", float("nan"), "in \\[0, 1\\]"),
        ("decision.vlm_present_p_min", True, "in \\[0, 1\\]"),
        ("decision.vlm_present_p_min", "0.8", "in \\[0, 1\\]"),
        ("decision.vlm_candidate_present_p_min", 1.5, "in \\[0, 1\\]"),
        ("decision.vlm_candidate_absent_p_max", -0.1, "in \\[0, 1\\]"),
        ("decision.vlm_candidate_absent_p_max", True, "in \\[0, 1\\]"),
        ("decision.vlm_candidate_present_p_min", "0.7", "in \\[0, 1\\]"),
        ("decision.vlm_candidate_present_p_min", Sentinel("fit_from_bench"), "sentinel"),
        ("decision.run.workers", 0, ">= 1"),
        ("decision.run.workers", 1.5, ">= 1"),
        ("decision.review_budget_fraction", 2, "in \\[0, 1\\]"),
        ("concepts.max_tags", 0, "null or an integer >= 1"),
        ("concepts.add_parent_tag", "yes", "true or false"),
        ("vlm.max_calls_per_cluster", -1, ">= 0"),
        ("vlm.stage.chunk_set", "12345", "vlm.stage.chunk_set"),  # only digits: read as a chunk index
        ("vlm.stage.chunk_set", "a/b", "vlm.stage.chunk_set"),
        ("vlm.stage.chunk_set", "", "vlm.stage.chunk_set"),
        ("vlm.stage.chunk_set", "a" * 65, "vlm.stage.chunk_set"),
        ("vlm.stage.chunk_set", 7, "vlm.stage.chunk_set"),
        ("vlm.stage.chunk_set", Sentinel("fit_from_gt"), "vlm.stage.chunk_set"),
        ("vlm.roles.scorer.prompt_id", "  ", "non-empty text"),
        ("input.sources", [], "non-empty list"),
        ("input.sources", [{"id": "a", "mode": "wild"}], "folder or free_style"),
        ("input.sources", [{"id": "a", "mode": "folder"}, {"id": "a", "mode": "folder"}], "unique"),
        ("input.folder_mode.keyword_compare.unicode_normalization", "NFX", "one of NFC"),
        ("input.folder_mode.keyword_compare.case_fold", "no", "true or false"),
    ],
)
def test_a_bad_value_is_refused_with_its_key(path: str, value: Any, message: str) -> None:
    with pytest.raises(DecisionConfigError, match=message):
        settings(set_in(values(), path, value))


@pytest.mark.parametrize(
    ("path", "value", "check"),
    [
        ("filters.nsfw.reject_requires_two_models", False, lambda s: s.signal_weights["nsfw_explicit"] == 1),
        ("filters.blur.signals", ["lap_fixed"], lambda s: s.signal_weights["blur"] == 1),
        ("filters.blur.signals", ["a", "b", "c"], lambda s: s.signal_weights["blur"] == 3),
    ],
)
def test_the_fused_signal_weights_follow_the_profile(path: str, value: Any, check: Any) -> None:
    default = settings().signal_weights
    assert default == {
        "nsfw_explicit": 2,
        "blur": 2,
    }  # the test profile: two models required, two blur signals
    assert check(settings(set_in(values(), path, value)))


@pytest.mark.parametrize(
    ("path", "value", "message"),
    [
        ("filters.nsfw.reject_requires_two_models", "yes", "true or false"),
        ("filters.nsfw.reject_requires_two_models", None, "must not be null"),
        ("filters.blur.signals", [], "non-empty list of distinct"),
        ("filters.blur.signals", ["iqa", "iqa"], "non-empty list of distinct"),
        ("filters.blur.signals", "iqa", "non-empty list of distinct"),
        ("filters.blur.signals", Sentinel("fit_from_gt"), "sentinel"),
    ],
)
def test_a_bad_fused_signal_value_is_refused_with_its_key(path: str, value: Any, message: str) -> None:
    with pytest.raises(DecisionConfigError, match=message):
        settings(set_in(values(), path, value))


@pytest.mark.parametrize(
    "path",
    [
        "filters",
        "filters.blur",
        "filters.blur.signals",
        "filters.nsfw",
        "filters.nsfw.reject_requires_two_models",
    ],
)
def test_a_missing_fused_signal_key_is_refused_and_never_defaulted(path: str) -> None:
    v = values()
    *head, last = path.split(".")
    cur = v
    for part in head:
        cur = cur[part]
    del cur[last]
    with pytest.raises(DecisionConfigError, match="missing"):
        settings(v)


def test_the_vlm_bands_must_not_overlap() -> None:
    bad = set_in(set_in(values(), "decision.vlm_present_p_min", 0.4), "decision.vlm_absent_p_max", 0.4)
    with pytest.raises(DecisionConfigError, match="must be below decision.vlm_present_p_min"):
        settings(bad)


def test_the_candidate_vlm_bands_must_not_overlap_and_are_independent_of_the_own_bands() -> None:
    bad = set_in(
        set_in(values(), "decision.vlm_candidate_present_p_min", 0.4),
        "decision.vlm_candidate_absent_p_max",
        0.4,
    )
    with pytest.raises(DecisionConfigError, match="must be below decision.vlm_candidate_present_p_min"):
        settings(bad)
    # a candidate pair that would overlap the own pair is fine: it is another map's scale
    ok = set_in(
        set_in(values(), "decision.vlm_candidate_present_p_min", 0.5),
        "decision.vlm_candidate_absent_p_max",
        0.4,
    )
    s = settings(ok)
    assert (s.vlm_candidate_present_p_min, s.vlm_candidate_absent_p_max) == (0.5, 0.4)
    assert (s.vlm_present_p_min, s.vlm_absent_p_max) == (0.8, 0.2)


def test_unfitted_candidate_cuts_load_as_none_and_the_run_warns_naming_the_kind() -> None:
    from curation.decision.run import CANDIDATE_VLM_UNFITTED, build_policy

    for key in ("decision.vlm_candidate_present_p_min", "decision.vlm_candidate_absent_p_max"):
        s = settings(set_in(values(), key, Sentinel("fit_from_gt")))
        assert getattr(s, key.split(".")[1]) is None
        policy, warnings = build_policy(s, _InputsDouble())  # type: ignore[arg-type]
        assert CANDIDATE_VLM_UNFITTED in warnings
        assert getattr(policy, key.split(".")[1]) is None
    assert CANDIDATE_VLM_UNFITTED not in build_policy(settings(), _InputsDouble())[1]  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "missing",
    ["decision", "router", "concepts", "vlm", "input", "review"],
)
def test_a_missing_block_is_refused(missing: str) -> None:
    v = values()
    del v[missing]
    with pytest.raises(DecisionConfigError, match="is missing"):
        settings(v)


@pytest.mark.parametrize(
    "path",
    [
        "decision.vlm_present_p_min",
        "decision.vlm_candidate_present_p_min",
        "decision.vlm_candidate_absent_p_max",
        "router.absent_p_max",
        "router.candidate_strong_p_min",
        "router.keyword_auto_accept",
        "decision.run",
        "concepts.max_tags",
        "concepts.add_parent_tag",
        "vlm.max_calls_per_cluster",
        "vlm.stage.chunk_set",  # T-VLMFITID: required, never read as null
        "review.verdict_schema",
    ],
)
def test_a_missing_key_is_refused_and_never_defaulted(path: str) -> None:
    v = values()
    *head, last = path.split(".")
    cur = v
    for part in head:
        cur = cur[part]
    del cur[last]
    with pytest.raises(DecisionConfigError, match="missing"):
        settings(v)


def test_the_stage_hash_follows_the_stage_view_only() -> None:
    a = DecisionSettings.from_values(values(), config_hash="h1", stage_input=STAGE_INPUT)
    b = DecisionSettings.from_values(values(), config_hash="h2", stage_input=STAGE_INPUT)
    c = DecisionSettings.from_values(values(), config_hash="h1", stage_input=b"other")
    assert a.stage_hash == b.stage_hash != c.stage_hash


def test_numeric_stage_hash_matches_94a11e0() -> None:
    # re-pinned by T-CANDKEYS: the policy salt is v4 (the retag evidence is the candidate-population cut; was v3, T-KWLEAK)
    # re-pinned by T-VLMKINDS: the policy salt is v5 (the candidate kind has its own present and absent cuts; was v4)
    # re-pinned by T-NOREVIEW: the policy salt is v6 (doubt may be kept with the `uncertain` flag; was v5)
    # re-pinned by T-ROOTFREE: the policy salt is v7 (a file directly in a folder-mode root is free-style, decision 307;
    # was v6 `sha256:c1ba6843fe2f1a814227e1a5b1f8924d0c3f1543329ea5b4af979b31840ca81a`), so a v6 decision never resumes
    # re-pinned by T-CTXGEN: the policy salt is v8 (the decisions table gains `generated_tags`; was v7
    # `sha256:ed72a29c1bcf9791ae9ca8e838f9e62b9eee76d2257e674b755fe8ed4a9aefb7`), so a v7 decision never resumes. This
    # move is deliberate: the salt alone changed, no S8 setting did.
    # v9 (decision 397): S8 gives user-only removals their own reason code.
    # v10 (T-KWFIX): the present cuts count a value one rounding error below the cut at the cut (`cuts.at_or_above`);
    # was v9 `sha256:04a3776bce66020ade36c0a8acb04260309009407c53f1dcc90b0e90272967b2`, so a v9 decision never resumes
    # v11 (T-SCANFIX): a confirmed direct child displaces its parent.
    # v12: reviewed keeps enforce the tag limit and reject stale empty tags.
    assert settings().stage_hash == "sha256:96fe4c4ad45096c64c74559982fe8acffed55e8f29d9e4db78230931927801b3"


def test_unfitted_router_absent_cut_loads() -> None:
    assert (
        settings(set_in(values(), "router.absent_p_max", Sentinel("fit_from_gt"))).router_absent_p_max is None
    )
