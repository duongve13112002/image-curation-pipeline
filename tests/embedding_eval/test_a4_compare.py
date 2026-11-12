"""T-020a: the bake-off settings (every key validated, overridden), the snapshot files, and the comparison on synthetic arms:
a winner only when dev separates and test replicates, otherwise "cannot separate". TEST DOUBLES: arms are built from
synthetic vectors; no model, no GPU."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from curation.embedding_eval import (
    Arm,
    BakeoffConfigError,
    BakeoffSettings,
    CompareError,
    KeyRow,
    SnapshotError,
    compare,
    load_arm,
    save_arm,
    verdict,
)
from curation.embedding_eval.compare import common_units

VALUES: dict[str, Any] = {
    "embedding": {
        "bakeoff": {
            "scenario": "gold_baseline",
            "primary": {"level": "keyword", "k": 1, "siblings": "count"},
            "verdict_on": "pooled",
            "top_ks": [1, 3],
            "query_forms": [
                {"kinds": ["name"], "pooling": "max"},
                {"kinds": ["name", "name_and_description"], "pooling": "mean"},
            ],
            "bootstrap": {"resamples": 200, "seed": 5},
        }
    },
    "ground_truth": {"intervals": {"method": "wilson", "confidence": 0.95}, "split": {"pinned": None}},
}


def values(**over: Any) -> dict[str, Any]:
    v = copy.deepcopy(VALUES)
    for dotted, value in over.items():
        cur: Any = v
        *parents, last = dotted.split(".")
        for part in parents:
            cur = cur[part]
        cur[last] = value
    return v


def test_the_settings_expose_every_value_and_accept_non_default_ones() -> None:
    s = BakeoffSettings.from_values(values())
    assert (s.scenario, s.primary_level, s.primary_k, s.top_ks) == ("gold_baseline", "keyword", 1, (1, 3))
    assert [f.label() for f in s.forms] == ["name/max", "name+name_and_description/mean"]
    assert (s.resamples, s.seed, s.interval_method, s.confidence) == (200, 5, "wilson", 0.95)
    o = BakeoffSettings.from_values(
        values(
            **{
                "embedding.bakeoff.scenario": "split_folder",
                "embedding.bakeoff.primary": {"level": "concept", "k": 3, "siblings": "count"},
                "embedding.bakeoff.bootstrap": {"resamples": 7, "seed": 9},
                "ground_truth.intervals": {"method": "normal", "confidence": 0.9},
            }
        )
    )
    assert (
        o.scenario,
        o.primary_level,
        o.primary_k,
        o.resamples,
        o.seed,
        o.interval_method,
        o.confidence,
    ) == ("split_folder", "concept", 3, 7, 9, "normal", 0.9)


@pytest.mark.parametrize(
    ("path", "bad", "key"),
    [
        ("embedding.bakeoff.scenario", "", "scenario"),
        ("embedding.bakeoff.primary", {"level": "language", "k": 1, "siblings": "count"}, "primary.level"),
        ("embedding.bakeoff.primary", {"level": "keyword", "k": 2, "siblings": "count"}, "primary.k"),
        ("embedding.bakeoff.top_ks", [], "top_ks"),
        ("embedding.bakeoff.top_ks", [1, 1], "top_ks"),
        ("embedding.bakeoff.top_ks", [0, 1], "top_ks"),
        ("embedding.bakeoff.query_forms", [], "query_forms"),
        ("embedding.bakeoff.query_forms", [{"kinds": ["x"], "pooling": "max"}], "kinds"),
        ("embedding.bakeoff.query_forms", [{"kinds": ["name"], "pooling": "sum"}], "pooling"),
        ("embedding.bakeoff.query_forms", [{"kinds": ["name"], "pooling": "max"}] * 2, "twice"),
        ("embedding.bakeoff.bootstrap", {"resamples": 0, "seed": 0}, "resamples"),
        ("embedding.bakeoff.bootstrap", {"resamples": 5, "seed": -1}, "seed"),
        ("ground_truth.intervals", {"method": "wald", "confidence": 0.95}, "intervals.method"),
        ("ground_truth.intervals", {"method": "wilson", "confidence": 1}, "intervals.confidence"),
    ],
)
def test_an_invalid_value_is_refused_naming_its_key(path: str, bad: Any, key: str) -> None:
    with pytest.raises(BakeoffConfigError, match=key):
        BakeoffSettings.from_values(values(**{path: bad}))


@pytest.mark.parametrize("missing", ["scenario", "primary", "top_ks", "query_forms", "bootstrap"])
def test_a_missing_key_is_refused_not_defaulted(missing: str) -> None:
    v = values()
    del v["embedding"]["bakeoff"][missing]
    with pytest.raises(BakeoffConfigError, match=missing):
        BakeoffSettings.from_values(v)


def test_the_example_profile_carries_a_valid_block() -> None:
    from curation.profile import load_profile, thaw

    repo = Path(__file__).resolve().parents[2]
    config = load_profile(repo / "configs" / "curation.dev.example.yaml", project_root=repo)
    s = BakeoffSettings.from_values(thaw(config.values))
    assert s.primary_k in s.top_ks and s.resamples >= 1


# ---- synthetic arms -----------------------------------------------------------------------------------------------
FOLDERS = ("f0", "f1", "f2", "f3")
DIM = 8


def make_arm(
    name: str, model: str, noise: float, seed: int, n_per: int = 12, test_noise: float | None = None
) -> Arm:
    """Concept c is axis c; keyword texts: one per folder; an image is its axis plus `noise` times random vectors
    (`test_noise` replaces it for the folders `make_key` puts on the test split)."""
    rng = np.random.default_rng(seed)
    paths, folders, rows = [], [], []
    for c, f in enumerate(FOLDERS):
        for i in range(n_per):
            level = noise if test_noise is None or c < 2 else test_noise
            v = np.eye(DIM)[c] + level * rng.standard_normal(DIM)
            paths.append(f"{f}/{i}.jpg")
            folders.append(f)
            rows.append(v / np.linalg.norm(v))
    axes = np.eye(DIM, dtype=np.float32)[: len(FOLDERS)]
    return Arm(
        name=name,
        image_model=model,
        text_model=model + "-text",
        profile_sha256="0" * 64,
        paths=tuple(paths),
        folders=tuple(folders),
        images=np.stack(rows).astype(np.float32),
        folder_order=FOLDERS,
        concept_keywords=tuple((c,) for c in range(len(FOLDERS))),
        keyword_texts=tuple(f"kw{c}" for c in range(len(FOLDERS))),
        keyword_vectors=axes,
        concept_vectors={"name": axes, "name_and_description": axes},
        concept_texts={"name": tuple(FOLDERS), "name_and_description": tuple(FOLDERS)},
    )


def make_key(n_per: int = 12) -> dict[str, KeyRow]:
    key: dict[str, KeyRow] = {}
    for c, f in enumerate(FOLDERS):
        for i in range(n_per):
            key[f"{f}/{i}.jpg"] = KeyRow("dev" if c < 2 else "test", f"grp{c}-{i // 4}", f)
    return key


def test_a_clearly_better_model_wins_when_dev_separates_and_test_replicates() -> None:
    arms = [make_arm("good", "m-good", 0.1, 1), make_arm("bad", "m-bad", 1.6, 2)]
    result = compare(arms, make_key(), BakeoffSettings.from_values(values()))
    assert result["verdict"]["winner"] == "good" and result["verdict"]["separated"] is True
    assert result["chosen_arms"]["a"] == "bad" or result["chosen_arms"]["b"] == "bad"
    assert result["per_language"].startswith("not reported")


def test_two_equal_models_are_not_separated() -> None:
    same = make_arm("a", "m-a", 0.4, 3)
    twin = make_arm("b", "m-b", 0.4, 3)
    result = compare([same, twin], make_key(), BakeoffSettings.from_values(values()))
    assert result["verdict"]["winner"] is None and result["verdict"]["separated"] is False


def test_the_better_arm_of_one_model_is_chosen_on_dev_only() -> None:
    """The dev-best arm is better on dev and clearly worse on test: a choice made on test would pick the other one."""
    arms = [
        make_arm("m1-dev-best", "m1", 0.1, 4, test_noise=1.6),
        make_arm("m1-test-best", "m1", 1.6, 5, test_noise=0.1),
        make_arm("m2", "m2", 0.8, 6),
    ]
    result = compare(arms, make_key(), BakeoffSettings.from_values(values()))
    assert "m1-dev-best" in (result["chosen_arms"]["a"], result["chosen_arms"]["b"])
    assert "m1-test-best" not in (result["chosen_arms"]["a"], result["chosen_arms"]["b"])


def test_the_verdict_needs_the_dev_interval_to_exclude_zero_and_the_same_sign_on_test() -> None:
    def d(diff: float, lo: float, hi: float) -> dict[str, float]:
        return {"diff": diff, "low": lo, "high": hi}

    assert verdict({"dev": d(0.1, 0.02, 0.2), "test": d(0.05, -0.1, 0.2)}, "a", "b")["winner"] == "a"
    assert verdict({"dev": d(-0.1, -0.2, -0.02), "test": d(-0.01, -0.1, 0.1)}, "a", "b")["winner"] == "b"
    assert (
        verdict({"dev": d(0.1, -0.02, 0.2), "test": d(0.05, 0.01, 0.2)}, "a", "b")["winner"] is None
    )  # dev overlaps
    assert (
        verdict({"dev": d(0.1, 0.02, 0.2), "test": d(-0.05, -0.2, 0.1)}, "a", "b")["winner"] is None
    )  # sign flips
    assert (
        verdict({"dev": d(0.1, 0.02, 0.2), "test": d(0.0, -0.1, 0.1)}, "a", "b")["winner"] is None
    )  # no replication
    # an interval that only touches 0 does not separate: the edge is exclusive
    assert verdict({"dev": d(0.1, 0.0, 0.2), "test": d(0.05, 0.01, 0.2)}, "a", "b")["winner"] is None
    assert verdict({"dev": d(-0.1, -0.2, 0.0), "test": d(-0.05, -0.2, -0.01)}, "a", "b")["winner"] is None


def test_a_comparison_needs_two_models_and_matching_concepts() -> None:
    settings = BakeoffSettings.from_values(values())
    with pytest.raises(CompareError, match="two models"):
        compare([make_arm("a", "m", 0.1, 1), make_arm("b", "m", 0.2, 2)], make_key(), settings)
    odd = make_arm("c", "m-c", 0.1, 3)
    odd = Arm(**{**{f: getattr(odd, f) for f in odd.__slots__}, "keyword_texts": ("x", "y", "z", "w")})
    with pytest.raises(CompareError, match="keyword texts"):
        compare([make_arm("a", "m-a", 0.1, 1), odd], make_key(), settings)


def test_a_cased_arm_scores_the_same_keywords_as_a_lowercased_one() -> None:
    """The `lowercase` query form changes only the letter case of the encoded keyword text: not a different keyword."""
    base = make_arm("a", "m-a", 0.1, 1)
    cased = Arm(
        **{
            **{f: getattr(base, f) for f in base.__slots__},
            "name": "b",
            "keyword_texts": tuple(t.upper() for t in base.keyword_texts),
        }
    )
    assert (
        common_units([base, cased], make_key()).image_paths
        == common_units([base, base], make_key()).image_paths
    )


def test_a_snapshot_round_trips_and_an_inconsistent_one_is_refused(tmp_path: Path) -> None:
    arm = make_arm("a", "m-a", 0.3, 1)
    save_arm(arm, tmp_path / "a")
    back = load_arm(tmp_path / "a")
    assert back.paths == arm.paths and np.array_equal(back.images, arm.images)
    assert back.concept_keywords == arm.concept_keywords and set(back.concept_vectors) == {
        "name",
        "name_and_description",
    }
    with pytest.raises(SnapshotError):
        load_arm(tmp_path / "missing")
    broken = Arm(**{**{f: getattr(arm, f) for f in arm.__slots__}, "folders": arm.folders[:-1]})
    with pytest.raises(SnapshotError, match="one distinct path"):
        save_arm(broken, tmp_path / "b")
