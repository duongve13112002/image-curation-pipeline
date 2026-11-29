"""The S5 rules over tiny synthetic tables: signal -> level -> action from the settings, `not_run` while a cut point is a
sentinel, no reject on one model (R-001), the `possible_dup` band over S4's `possible` edges. Test values only."""

from __future__ import annotations

import json
import math
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from curation.flags import FlagsInputError, FlagsSettings, ScoreColumn
from curation.flags.filters import FlagsResult, compute_flags, lowest_fraction
from s5_helpers import FIT, NSFW_LABELS, S5Image, cid, s5_inputs, s5_settings, s5_unfitted_settings


def run(settings: FlagsSettings, images: list[S5Image], **kw: Any) -> FlagsResult:
    return compute_flags(settings, s5_inputs(images, **kw))


def table(result: FlagsResult, images: list[S5Image]) -> dict[tuple[str, str], tuple[str, str, str, float]]:
    return {
        (result_name(images, r.node), r.flag): (r.filter, r.level, r.action, r.signal_value)
        for r in result.rows
    }


def result_name(images: list[S5Image], node: int) -> str:
    return images[node].name


def outcome(result: FlagsResult, name: str) -> tuple[str, str]:
    o = next(o for o in result.outcomes if o.name == name)
    return o.status, o.reason


def only(settings: FlagsSettings, keep: str) -> FlagsSettings:
    """Settings in which every filter but `keep` is disabled (the possible_dup band is left as it is)."""
    import dataclasses

    filters = {
        n: dataclasses.replace(f, enabled=f.enabled and n == keep) for n, f in settings.filters.items()
    }
    return dataclasses.replace(settings, filters=filters)


# ---- the share of the run's own scores ------------------------------------------------------------------------------


def test_s5_lowest_fraction_flags_the_lowest_values_and_leaves_a_tie_at_the_cut_unflagged() -> None:
    values = np.array([5.0, 1.0, 3.0, 2.0, 4.0, 3.0, np.nan, 9.0])  # 7 finite: k = floor(0.5 * 7) = 3
    flagged = lowest_fraction(values, 0.5)
    assert flagged.tolist() == [
        False,
        True,
        False,
        True,
        False,
        False,
        False,
        False,
    ]  # 1, 2 (the cut is 3: ties stay)
    assert not lowest_fraction(values, 0.0).any()
    assert lowest_fraction(values, 1.0).tolist() == np.isfinite(values).tolist()


@given(
    st.lists(st.one_of(st.floats(-1e6, 1e6), st.just(float("nan"))), max_size=40),
    st.floats(0, 1),
    st.floats(0, 1),
)
def test_s5_property_lowest_fraction_never_exceeds_its_share_and_only_grows_with_it(
    raw: list[float], f1: float, f2: float
) -> None:
    values = np.array(raw, dtype=np.float64)
    lo, hi = sorted((f1, f2))
    a, b = lowest_fraction(values, lo), lowest_fraction(values, hi)
    finite = np.isfinite(values)
    n = int(finite.sum())
    assert int(a.sum()) <= math.floor(lo * n) + 1 and not (a & ~finite).any()
    assert not (a & ~b).any()  # a larger share flags at least what a smaller one flagged
    if a.any() and (finite & ~a).any():
        assert values[a].max() <= values[finite & ~a].min()  # flagged are never above an unflagged value


# ---- resolution and size ----------------------------------------------------------------------------------------------


def test_s5_resolution_and_size_filters_share_one_flag_row_with_the_worst_action(root: Path) -> None:
    images = [
        S5Image("ok"),
        S5Image("small", width=200, height=300),  # shorter side 200 < 256
        S5Image("wide", width=3000, height=500, size=9000),  # long over short 6 > 3.0
        S5Image("thin", width=100, height=800, size=4000),  # side 100 < 256, ratio 8 > 3.0, 4000 B < 5120
    ]
    s = s5_settings(root, **{"filters.aspect.actions.low_quality": "review"})
    got = table(run(s, images), images)
    assert ("ok", "low_quality") not in got
    assert got[("small", "low_quality")] == ("min_side", "below", "flag", 200.0)
    assert got[("wide", "low_quality")][:3] == ("aspect", "above", "review")
    assert got[("wide", "low_quality")][3] == 6.0
    thin = got[("thin", "low_quality")]
    assert thin[:3] == ("min_side+aspect+file_bytes", "below+above+below", "review") and thin[3] == 100.0


def test_s5_the_aspect_rule_reads_a_tall_image_like_a_wide_one(root: Path) -> None:
    images = [S5Image("tall", width=100, height=700), S5Image("wide", width=700, height=100)]
    got = table(run(only(s5_settings(root), "aspect"), images), images)
    assert got[("tall", "low_quality")][3] == got[("wide", "low_quality")][3] == 7.0


def test_s5_an_unknown_size_is_never_flagged(root: Path) -> None:
    images = [S5Image("x", width=-1, height=-1, size=-1, aspect=float("nan"))]
    assert run(s5_settings(root), images).rows == []


# ---- blur and compression -----------------------------------------------------------------------------------------------


def blur_images(lap: Sequence[float], iqa: Sequence[float | None]) -> list[S5Image]:
    return [S5Image(f"i{n}", blur=b, iqa=q) for n, (b, q) in enumerate(zip(lap, iqa, strict=True))]


def test_s5_blur_flags_an_image_only_when_every_listed_signal_puts_it_in_the_lowest_share(root: Path) -> None:
    lap = [1, 2, 3, 4, 5, 6, 7, 8]
    images = blur_images(lap, [float(v) for v in lap])
    got = table(run(only(s5_settings(root), "blur"), images), images)
    assert sorted(k[0] for k in got) == ["i0", "i1"]  # 0.25 of 8 = 2 images
    assert got[("i0", "blur")] == ("blur", "lap_fixed+iqa", "flag", 1.0)
    opposed = blur_images(lap, [float(v) for v in reversed(lap)])
    assert table(run(only(s5_settings(root), "blur"), opposed), opposed) == {}  # the two signals disagree
    missing = blur_images(lap, [None, 2.0, 3, 4, 5, 6, 7, 8])
    got = table(run(only(s5_settings(root), "blur"), missing), missing)
    assert ("i0", "blur") not in got  # an image without the second signal is never flagged (R-001)


def test_s5_blur_honours_the_signal_list_and_the_share(root: Path) -> None:
    images = blur_images([1, 2, 3, 4], [4.0, 3.0, 2.0, 1.0])
    s = s5_settings(root, **{"filters.blur.signals": ["iqa"], "filters.blur.threshold": 0.5})
    got = table(run(only(s, "blur"), images), images)
    assert sorted(k[0] for k in got) == ["i2", "i3"] and got[("i3", "blur")][1] == "iqa"


def test_s5_blur_is_not_run_when_a_listed_signal_has_no_values(root: Path) -> None:
    no_iqa = blur_images([1, 2, 3, 4], [None] * 4)
    r = run(only(s5_settings(root), "blur"), no_iqa)
    assert outcome(r, "blur")[0] == "not_run" and "iqa" in outcome(r, "blur")[1] and r.rows == []
    no_lap = [S5Image(f"i{n}", blur=None, iqa=float(n)) for n in range(4)]
    r = run(only(s5_settings(root), "blur"), no_lap)
    assert outcome(r, "blur") == ("not_run", "signal lap_fixed has no values in this run")


def test_s5_compression_flags_the_lowest_bytes_per_pixel(root: Path) -> None:
    images = [S5Image(f"i{n}", bpp=b) for n, b in enumerate([0.1, 0.2, 0.9, 1.0, 1.1, 1.2, 2.0, 3.0])]
    got = table(run(only(s5_settings(root), "compression"), images), images)
    assert sorted(k[0] for k in got) == ["i0", "i1"]
    assert got[("i0", "over_compressed")] == ("compression", "bytes_per_pixel", "flag", 0.1)
    s = s5_settings(
        root,
        **{"filters.compression.actions.over_compressed": "review", "filters.compression.threshold": 0.05},
    )
    assert (
        run(only(s, "compression"), images).rows == []
    )  # 0.05 of 8 images is less than one: nothing flagged


# ---- watermark ---------------------------------------------------------------------------------------------------------------


def test_s5_watermark_three_ordered_levels_each_image_gets_exactly_the_highest_it_reaches(root: Path) -> None:
    # cut points of the test profile: slight 0.2, medium 0.4, obvious 0.8 (a score on a cut point reaches that level)
    scores = [0.1, 0.2, 0.39, 0.4, 0.79, 0.8, 0.95]
    images = [S5Image(f"i{n}", watermark=w) for n, w in enumerate(scores)]
    got = table(run(only(s5_settings(root), "watermark"), images), images)
    assert ("i0", "watermark_slight") not in got  # below every cut point: no flag
    assert got[("i1", "watermark_slight")] == ("watermark", "slight", "flag", 0.2)
    assert got[("i2", "watermark_slight")][1:3] == ("slight", "flag")
    assert got[("i3", "watermark_medium")] == ("watermark", "medium", "review", 0.4)
    assert got[("i4", "watermark_medium")][1:3] == ("medium", "review")
    assert got[("i5", "watermark_obvious")] == ("watermark", "obvious", "reject", 0.8)
    assert got[("i6", "watermark_obvious")][1:3] == ("obvious", "reject")
    # exactly one flag per flagged image: the levels never stack
    assert len(got) == 6 and sorted({name for name, _ in got}) == [f"i{n}" for n in range(1, 7)]
    s = s5_settings(
        root,
        **{
            "filters.watermark.slight_min": 0.9,
            "filters.watermark.medium_min": 0.92,
            "filters.watermark.obvious_min": 0.99,
            "filters.watermark.actions.watermark_slight": "review",
            "filters.watermark.actions.watermark_medium": "reject",
        },
    )
    got = table(run(only(s, "watermark"), images), images)
    assert got == {
        ("i6", "watermark_medium"): ("watermark", "medium", "reject", 0.95)
    }  # 0.95 is between two cuts
    r = run(only(s5_settings(root), "watermark"), [S5Image("a")])
    assert outcome(r, "watermark")[0] == "not_run" and "watermark_p" in outcome(r, "watermark")[1]
    assert run(only(s5_settings(root), "watermark"), [S5Image("a", watermark=None), *images[:1]]).rows == []


@given(
    # the lowest cut point is above 0 (a cut of 0 flags every scored image and the profile refuses it)
    st.lists(st.floats(0, 1, exclude_min=True), min_size=3, max_size=3, unique=True).map(sorted),
    st.lists(st.one_of(st.none(), st.floats(0, 1, allow_nan=False)), min_size=1, max_size=8),
)
def test_s5_property_the_watermark_level_is_the_highest_cut_point_the_score_reaches(
    root: Path, cuts: list[float], scores: list[float | None]
) -> None:
    s = s5_settings(
        root,
        **{
            "filters.watermark.slight_min": cuts[0],
            "filters.watermark.medium_min": cuts[1],
            "filters.watermark.obvious_min": cuts[2],
        },
    )
    images = [S5Image(f"i{n}", watermark=v) for n, v in enumerate(scores)]
    got = table(run(only(s, "watermark"), images), images)
    highest_first = (("obvious", cuts[2]), ("medium", cuts[1]), ("slight", cuts[0]))
    for n, v in enumerate(scores):
        level = None if v is None else next((lv for lv, c in highest_first if v >= c), None)
        have = [f for (name, f) in got if name == f"i{n}"]
        assert have == ([] if level is None else [f"watermark_{level}"])


# ---- nsfw ---------------------------------------------------------------------------------------------------------------------

P_NEUTRAL = (0.7, 0.1, 0.1, 0.1)
P_LOW = (0.1, 0.7, 0.1, 0.1)
P_MEDIUM = (0.1, 0.1, 0.7, 0.1)
P_HIGH = (0.05, 0.05, 0.1, 0.8)


def nsfw_images() -> list[S5Image]:
    return [
        S5Image(n, nsfw=p)
        for n, p in (("neutral", P_NEUTRAL), ("low", P_LOW), ("medium", P_MEDIUM), ("high", P_HIGH))
    ]


def test_s5_nsfw_maps_the_models_own_label_to_a_flag_and_one_model_never_rejects(root: Path) -> None:
    images = nsfw_images()
    r = run(only(s5_settings(root), "nsfw"), images)
    got = table(r, images)
    assert sorted(got) == [("high", "nsfw_explicit"), ("medium", "nsfw_suggestive")]
    assert got[("medium", "nsfw_suggestive")][:3] == ("nsfw", "medium", "flag")
    explicit = got[("high", "nsfw_explicit")]
    assert explicit[2] == "review" and explicit[1] == "high"  # profile says reject; one model: review (R-001)
    assert math.isclose(explicit[3], 0.05 + 2 * 0.1 + 3 * 0.8)  # the stored probability-weighted level
    assert next(o for o in r.outcomes if o.name == "nsfw").notes == {"capped_to_review": 1, "uncertain": 0}


def test_s5_nsfw_rejects_when_the_profile_does_not_require_a_second_model(root: Path) -> None:
    images = nsfw_images()
    s = s5_settings(root, **{"filters.nsfw.reject_requires_two_models": False})
    assert table(run(only(s, "nsfw"), images), images)[("high", "nsfw_explicit")][2] == "reject"


def test_s5_nsfw_unfitted_nudenet_cuts_do_not_lift_the_reject_cap(root: Path) -> None:
    """Unfitted detector cuts cannot authorize a reject, even when both score rows exist (R-004)."""
    from curation.flags.filters import NSFW_SIGNALS

    assert "nudenet_explicit" in NSFW_SIGNALS
    images = nsfw_images()
    x = s5_inputs(images)
    for signal in ("nudenet_suggestive", "nudenet_explicit"):
        x.scores[signal] = ScoreColumn(np.array([3]), np.array([1.0]), [None], "repo/nudenet@rev:0")
    got = compute_flags(only(s5_settings(root), "nsfw"), x)
    assert next(r for r in got.rows if r.flag == "nsfw_explicit").action == "review"
    assert next(o for o in got.outcomes if o.name == "nsfw").notes["capped_to_review"] == 1


@pytest.mark.parametrize(
    ("nodes", "scores", "action"),
    [([3], [0.9], "reject"), ([3], [0.7], "reject"), ([3], [0.1], "review"), ([2], [0.9], "review")],
)
def test_s5_explicit_requires_fitted_per_image_detector_agreement(
    root: Path, nodes: list[int], scores: list[float], action: str
) -> None:
    images = nsfw_images()
    x = s5_inputs(images)
    x.scores["nudenet_explicit"] = ScoreColumn(
        np.array(nodes), np.array(scores), [None], "repo/nudenet@rev:0"
    )
    s = s5_settings(root, **{"filters.nsfw.nudenet_cuts": {"suggestive": 0.4, "explicit": 0.7}})
    got = compute_flags(only(s, "nsfw"), x)
    assert next(r for r in got.rows if r.node == 3 and r.flag == "nsfw_explicit").action == action


@given(
    action=st.sampled_from(["flag", "review", "reject"]),
    uncertain=st.sampled_from(["flag", "review"]),
    single_source=st.sampled_from(["classifier", "detector", "detector_only"]),
)
def test_explicit_agreement_action_is_monotone(
    root: Path, action: str, uncertain: str, single_source: str
) -> None:
    s = only(
        s5_settings(
            root,
            **{
                "filters.nsfw.nudenet_cuts": {"suggestive": 0.4, "explicit": 0.7},
                "filters.nsfw.actions.nsfw_explicit": action,
                "filters.nsfw.uncertain": uncertain,
            },
        ),
        "nsfw",
    )
    results = []
    for detector_score in (0.2, 0.9):
        image = nsfw_images()[0 if single_source == "detector" and detector_score == 0.2 else 3]
        x = s5_inputs([image])
        if single_source == "detector_only" and detector_score == 0.2:
            del x.scores["nsfw_level"]
        score = 0.9 if single_source == "detector_only" else detector_score
        if single_source == "detector" and detector_score == 0.2:
            score = 0.9
        x.scores["nudenet_explicit"] = ScoreColumn(
            np.array([0]), np.array([score]), [None], "repo/nudenet@rev:0"
        )
        result = compute_flags(s, x)
        row = next(r for r in result.rows if r.node == 0 and r.flag == "nsfw_explicit")
        if single_source == "classifier" and detector_score == 0.2:
            assert row.level == "uncertain:high"
        results.append(
            (row.action, next(o for o in result.outcomes if o.name == "nsfw").notes["capped_to_review"])
        )
    expected_single = "review" if action == "reject" else action
    assert results[0] == (expected_single, int(action == "reject"))
    assert results[1] == (action, 0)


@pytest.mark.parametrize("cuts", [{"suggestive": FIT, "explicit": 0.7}, {"suggestive": 0.4, "explicit": FIT}])
def test_s5_nudenet_suggestive_and_unfitted_cut(root: Path, cuts: dict[str, Any]) -> None:
    images = nsfw_images()
    x = s5_inputs(images)
    x.scores["nudenet_suggestive"] = ScoreColumn(np.array([0]), np.array([0.6]), [None], "repo/nudenet@rev:0")
    fitted = s5_settings(root, **{"filters.nsfw.nudenet_cuts": {"suggestive": 0.4, "explicit": 0.7}})
    assert any(
        r.node == 0 and r.flag == "nsfw_suggestive" for r in compute_flags(only(fitted, "nsfw"), x).rows
    )
    held = s5_settings(root, **{"filters.nsfw.nudenet_cuts": cuts})
    assert not any(r.node == 0 for r in compute_flags(only(held, "nsfw"), x).rows)


def test_s5_suggestive_detector_does_not_lower_explicit_classifier(root: Path) -> None:
    x = s5_inputs(nsfw_images())
    x.scores["nudenet_suggestive"] = ScoreColumn(np.array([3]), np.array([0.6]), [None], "repo/nudenet@rev:0")
    s = s5_settings(root, **{"filters.nsfw.nudenet_cuts": {"suggestive": 0.4, "explicit": 0.7}})
    row = next(r for r in compute_flags(only(s, "nsfw"), x).rows if r.node == 3)
    assert (row.flag, row.action) == ("nsfw_explicit", "review")


def test_s5_nudenet_without_classifier_is_uncertain(root: Path) -> None:
    x = s5_inputs(nsfw_images())
    del x.scores["nsfw_level"]
    x.scores["nudenet_explicit"] = ScoreColumn(np.array([3]), np.array([0.9]), [None], "repo/nudenet@rev:0")
    s = s5_settings(root, **{"filters.nsfw.nudenet_cuts": {"suggestive": 0.4, "explicit": 0.7}})
    row = next(r for r in compute_flags(only(s, "nsfw"), x).rows if r.node == 3)
    assert (row.flag, row.action) == ("nsfw_explicit", "review")


def test_s5_nsfw_a_label_mapped_to_review_uses_the_uncertain_action(root: Path) -> None:
    images = nsfw_images()
    s = s5_settings(
        root,
        **{
            "filters.nsfw.level_map": {
                "neutral": "none",
                "low": "review",
                "medium": "nsfw_suggestive",
                "high": "nsfw_explicit",
            },
            "filters.nsfw.uncertain": "flag",
        },
    )
    got = table(run(only(s, "nsfw"), images), images)
    assert got[("low", "nsfw_suggestive")][:3] == ("nsfw", "uncertain:low", "flag")
    s = s5_settings(
        root,
        **{"filters.nsfw.level_map": {"neutral": "none", "low": "review", "medium": "none", "high": "none"}},
    )
    assert table(run(only(s, "nsfw"), images), images)[("low", "nsfw_suggestive")][2] == "review"


def test_s5_nsfw_a_tie_between_labels_takes_the_first_label(root: Path) -> None:
    images = [S5Image("tie", nsfw=(0.25, 0.25, 0.25, 0.25))]
    assert run(only(s5_settings(root), "nsfw"), images).rows == []  # `neutral` maps to none


def test_s5_nsfw_refuses_a_level_map_that_does_not_match_the_models_labels_or_a_malformed_row(
    root: Path,
) -> None:
    s = s5_settings(root, **{"filters.nsfw.level_map": {"safe": "none", "unsafe": "nsfw_explicit"}})
    with pytest.raises(FlagsInputError, match="exactly one target per label"):
        run(only(s, "nsfw"), nsfw_images())
    x = s5_inputs(nsfw_images())
    x.scores["nsfw_level"].extra[1] = "not json"
    with pytest.raises(FlagsInputError, match="no labels and probabilities"):
        compute_flags(only(s5_settings(root), "nsfw"), x)
    x = s5_inputs(nsfw_images())
    x.scores["nsfw_level"].extra[2] = json.dumps({"labels": list(NSFW_LABELS), "p": [1.0]})
    with pytest.raises(FlagsInputError, match="4 labels for 1 values"):
        compute_flags(only(s5_settings(root), "nsfw"), x)
    x = s5_inputs(nsfw_images())
    x.scores["nsfw_level"].extra[2] = json.dumps({"labels": ["a", "b", "c", "d"], "p": [0.1, 0.2, 0.3, 0.4]})
    with pytest.raises(FlagsInputError, match="differ from the others"):
        compute_flags(only(s5_settings(root), "nsfw"), x)
    r = run(only(s5_settings(root), "nsfw"), [S5Image("a")])
    assert outcome(r, "nsfw")[0] == "not_run" and "nsfw_level" in outcome(r, "nsfw")[1]


# ---- metadata, disabled and not_run ---------------------------------------------------------------------------------------


def test_s5_ai_metadata_needs_no_fitted_value_and_runs_while_the_others_are_not_run(root: Path) -> None:
    images = [S5Image("plain"), S5Image("made", ai_meta=("png_parameters", "c2pa"))]
    r = run(s5_unfitted_settings(root), images)
    assert table(r, images) == {
        ("made", "ai_metadata_png_parameters"): ("ai_metadata", "png_parameters", "review", 1.0),
        ("made", "ai_metadata_c2pa"): ("ai_metadata", "c2pa", "review", 1.0),
    }
    assert outcome(r, "ai_metadata")[0] == "ran"
    assert outcome(r, "min_side") == ("not_run", "not fitted: filters.min_side.flag_below")
    assert outcome(r, "watermark") == (
        "not_run",
        "not fitted: filters.watermark.slight_min, filters.watermark.medium_min, filters.watermark.obvious_min",
    )
    assert outcome(r, "nsfw") == ("not_run", "not fitted: filters.nsfw.level_map")
    assert outcome(r, "blur") == ("not_run", "not fitted: filters.blur.threshold")
    assert outcome(r, "possible_dup") == ("not_run", "not fitted: dedup.possible_dup_band")
    assert outcome(r, "aesthetic")[0] == "disabled"


def test_metadata_actions_are_independent_per_mark(root: Path) -> None:
    settings = only(s5_settings(root, **{"filters.ai_metadata.actions.c2pa": "reject"}), "ai_metadata")
    images = [
        S5Image("software", ai_meta=("exif_software",)),
        S5Image("both", ai_meta=("exif_software", "c2pa")),
    ]
    rows = table(run(settings, images), images)
    assert rows[("software", "ai_metadata_exif_software")][2] == "flag"
    assert rows[("both", "ai_metadata_exif_software")][2] == "flag"
    assert rows[("both", "ai_metadata_c2pa")][2] == "reject"


@pytest.mark.parametrize(
    "mark",
    ("png_parameters", "png_prompt", "png_workflow", "exif_software", "xmp_digital_source_type", "c2pa"),
)
def test_each_metadata_action_override_controls_its_mark(root: Path, mark: str) -> None:
    settings = only(s5_settings(root, **{f"filters.ai_metadata.actions.{mark}": "reject"}), "ai_metadata")
    images = [S5Image("image", ai_meta=(mark,))]
    assert table(run(settings, images), images)[("image", f"ai_metadata_{mark}")][2] == "reject"


def test_metadata_marks_from_images_follow_actions(root: Path) -> None:
    import io
    from dataclasses import replace

    import yaml
    from PIL import Image

    from curation.decision import Facts, Policy, TagBook, decide
    from curation.decision.policy import FlagFact
    from curation.decode.features import ai_marks
    from curation.ground_truth.keywords import Compare

    image = Image.new("RGB", (4, 4))
    exif = Image.Exif()
    exif[0x0131] = "An editor"
    buf = io.BytesIO()
    image.save(buf, format="JPEG", exif=exif)
    raw = buf.getvalue()
    with Image.open(io.BytesIO(raw)) as decoded:
        software = ai_marks(decoded, raw)
    assert software == ("exif_software",)

    buf = io.BytesIO()
    image.save(buf, format="PNG")
    raw = buf.getvalue()
    # PNG caBX chunk with valid CRC; S1 detects presence, not its contents.
    import struct
    import zlib

    chunk = b"caBX" + b"test"
    raw = raw[:-12] + struct.pack(">I", 4) + chunk + struct.pack(">I", zlib.crc32(chunk)) + raw[-12:]
    with Image.open(io.BytesIO(raw)) as decoded:
        c2pa = ai_marks(decoded, raw)
    assert c2pa == ("c2pa",)
    images = [S5Image("software", ai_meta=software), S5Image("c2pa", ai_meta=c2pa)]
    example = Path(__file__).resolve().parents[2] / "configs" / "curation.example.yaml"
    actions = yaml.safe_load(example.read_text(encoding="utf-8"))["filters"]["ai_metadata"]["actions"]
    settings = only(s5_settings(root), "ai_metadata")
    settings.filters["ai_metadata"] = replace(settings.filters["ai_metadata"], actions=actions)
    rows = table(run(settings, images), images)
    assert rows[("software", "ai_metadata_exif_software")][2] == "flag"
    assert rows[("c2pa", "ai_metadata_c2pa")][2] == "review"
    policy = Policy(
        0.8, 0.2, 0.8, 0.2, 0.1, 0.9, True, None, False, TagBook({}, Compare("NFC", True))
    )  # test-only values (the candidate kind's cuts equal the own kind's)

    def decision_for(name: str, current: FlagsSettings) -> Any:
        flags = tuple(
            FlagFact(row.flag, row.action)
            for row in run(current, images).rows
            if images[row.node].name == name
        )
        return decide(
            Facts(
                status="ok", source_mode="free_style", zero_variance=False, below_min_side=False, flags=flags
            ),
            policy,
        )

    assert decision_for("software", settings).outcome == "keep"
    assert decision_for("c2pa", settings).outcome == "review"
    actions = {**actions, "c2pa": "reject"}
    settings.filters["ai_metadata"] = replace(settings.filters["ai_metadata"], actions=actions)
    # one metadata signal is one signal: even a `reject` action goes to review (decision 214, R-001)
    lone = decision_for("c2pa", settings)
    assert (lone.outcome, lone.queue_reason) == ("review", "single_signal_reject")


def test_s5_every_fitted_key_decides_its_own_filter_and_no_other(root: Path) -> None:
    from s5_helpers import UNFITTED

    for key in (k for k in UNFITTED if k.startswith("filters.")):
        name = key.split(".")[1]
        s = s5_settings(root, **{key: UNFITTED[key]})
        r = compute_flags(s, s5_inputs([S5Image("a")]))
        not_run = {o.name for o in r.outcomes if o.status == "not_run" and "not fitted:" in o.reason}
        assert not_run == {name}, key


def test_s5_a_filter_without_a_model_is_not_run_with_its_reason_never_flagged(root: Path) -> None:
    r = run(s5_settings(root), [S5Image("a")])
    assert outcome(r, "text_heavy")[0] == "not_run" and "text_area_ratio" in outcome(r, "text_heavy")[1]
    assert outcome(r, "ai_detected")[0] == "not_run" and "aigc_p" in outcome(r, "ai_detected")[1]
    r = run(s5_settings(root, **{"filters.aesthetic.enabled": True}), [S5Image("a")])
    assert outcome(r, "aesthetic")[0] == "not_run"
    assert not any(row.flag in ("text_heavy", "screenshot_document", "ai_detected") for row in r.rows)


def test_s5_a_disabled_filter_writes_nothing(root: Path) -> None:
    images = [S5Image("small", width=10, height=10)]
    s = s5_settings(root, **{"filters.min_side.enabled": False, "filters.aspect.enabled": False})
    r = run(s, images)
    assert outcome(r, "min_side") == ("disabled", "") and r.rows == []


# ---- possible_dup ---------------------------------------------------------------------------------------------------------------


def dup_images() -> list[S5Image]:
    return [S5Image(n) for n in "ABCDE"]


def test_s5_possible_dup_flags_the_images_of_a_possible_edge_inside_the_band(root: Path) -> None:
    images = dup_images()
    clusters = {"A": "A", "B": "A", "C": "C", "D": "D", "E": "E"}
    edges = [
        ("A", "C", "possible", 10, 0.5),  # hash within 12, cosine far below 0.8: the failing signal is far
        (
            "B",
            "D",
            "possible",
            40,
            0.9,
        ),  # cosine within the band, hash far past 12: the failing signal is far
        ("A", "B", "possible", 5, 0.99),  # one cluster already: no news
        ("C", "D", "possible", 3, 0.95),  # both bounds
        ("D", "E", "near", 1, 0.99),  # a near edge is S4's business
        ("C", "E", "possible", 20, None),  # no descriptor and too far: outside the band
        ("B", "E", "possible", 10, 0.85),  # hash-only near edge whose cosine is also close: inside
    ]
    r = run(s5_settings(root), images, clusters=clusters, edges=edges)
    got = {k: v for k, v in table(r, images).items() if k[1] == "possible_dup"}
    assert got == {
        ("B", "possible_dup"): ("possible_dup", "phash+sscd", "flag", 0.85),
        ("C", "possible_dup"): ("possible_dup", "phash+sscd", "flag", 0.95),
        ("D", "possible_dup"): ("possible_dup", "phash+sscd", "flag", 0.95),
        ("E", "possible_dup"): ("possible_dup", "phash+sscd", "flag", 0.85),
    }
    assert next(o for o in r.outcomes if o.name == "possible_dup").notes == {"edges_in_band": 2}


def test_s5_possible_dup_follows_the_band_and_the_action_of_the_profile(root: Path) -> None:
    images = dup_images()
    clusters = {n: n for n in "ABCDE"}
    edges = [("A", "B", "possible", 10, 0.7)]

    def flagged(**band: float) -> list[str]:
        s = s5_settings(root, **{"dedup.possible_dup_action": "review", "dedup.possible_dup_band": band})
        return [
            r.action for r in run(s, images, clusters=clusters, edges=edges).rows if r.flag == "possible_dup"
        ]

    assert flagged(phash_hamming_max=9, sscd_cosine_min=0.6) == []  # the hash limit excludes it
    assert flagged(phash_hamming_max=10, sscd_cosine_min=0.8) == []  # the cosine limit excludes it
    assert (
        flagged(phash_hamming_max=10, sscd_cosine_min=0.6) == ["review"] * 2
    )  # both limits hold: action from profile


def test_s5_possible_dup_a_value_on_either_bound_is_inside_the_band(root: Path) -> None:
    """Both bounds are inclusive ("within" and "reaches"); 0.75 is exact in float32, so the stored cosine equals the
    profile value."""
    images = dup_images()
    clusters = {n: n for n in "ABCDE"}
    s = s5_settings(root, **{"dedup.possible_dup_band": {"phash_hamming_max": 3, "sscd_cosine_min": 0.75}})
    on_both = run(s, images, clusters=clusters, edges=[("A", "B", "possible", 3, 0.75)])
    assert [(r.level, r.signal_value) for r in on_both.rows if r.flag == "possible_dup"] == [
        ("phash+sscd", 0.75)
    ] * 2
    past_cos = run(s, images, clusters=clusters, edges=[("A", "B", "possible", 3, 0.5)])
    assert [r for r in past_cos.rows if r.flag == "possible_dup"] == []
    past_hash = run(s, images, clusters=clusters, edges=[("A", "B", "possible", 4, 0.75)])
    assert [r for r in past_hash.rows if r.flag == "possible_dup"] == []
    no_descriptor = run(s, images, clusters=clusters, edges=[("A", "B", "possible", 3, None)])
    assert [r for r in no_descriptor.rows if r.flag == "possible_dup"] == []


def test_s5_possible_dup_is_not_run_while_s4_has_no_clusters(root: Path) -> None:
    r = run(s5_settings(root), dup_images(), clusters=None)
    status, reason = outcome(r, "possible_dup")
    assert status == "not_run" and "S4" in reason


def test_s5_the_rows_are_sorted_by_content_id_then_flag_and_unique(root: Path) -> None:
    images = [S5Image(n, width=10, height=10, ai_meta=("c2pa",)) for n in ("c", "a", "b")]
    r = run(s5_settings(root), images)
    keys = [(cid(images[x.node].name), x.flag) for x in r.rows]
    assert keys == sorted(keys) and len(set(keys)) == len(keys)
    assert [k[1] for k in keys[:2]] == ["ai_metadata_c2pa", "low_quality"]
