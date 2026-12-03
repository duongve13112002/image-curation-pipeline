"""The representative election (R-005): one occurrence per cluster, ordered by `dedup.representative_order`, a total
order with the occurrence id last. Test values only."""

from __future__ import annotations

import random
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st

from curation.flags.rep import elect
from curation.flags.tables import REP_SCHEMA
from s5_helpers import S5Image, cid, s5_inputs, s5_settings


def pick(
    root: Path, images: list[S5Image], order: list[str], *, rejected: set[str] | None = None, **extra: Any
) -> str:
    """The relative path of the elected occurrence when every image sits in one cluster."""
    s = s5_settings(root, **{"dedup.representative_order": order, **extra})
    x = s5_inputs(images, clusters={img.name: "X" for img in images})
    mask = np.array([img.name in (rejected or set()) for img in images], dtype=bool)
    table = elect(s, x, mask).table
    reps = [r for r in table.to_pylist() if r["is_rep"]]
    assert len(reps) == 1
    return str(reps[0]["occurrence_id"]["relative_path"])


def test_s5_rep_resolution_larger_first_then_ties_by_occurrence_id(root: Path) -> None:
    images = [
        S5Image("a", width=100, height=100),
        S5Image("b", width=200, height=200),
        S5Image("c", width=150, height=150),
    ]
    assert pick(root, images, ["resolution"]) == "b.jpg"
    same = [S5Image("z"), S5Image("m"), S5Image("q")]
    assert pick(root, same, ["resolution"]) == "m.jpg"  # nothing separates them: the smallest path


def test_s5_rep_iqa_higher_first_and_a_missing_score_last(root: Path) -> None:
    images = [S5Image("a", iqa=None), S5Image("b", iqa=0.2), S5Image("c", iqa=0.7)]
    assert pick(root, images, ["iqa"]) == "c.jpg"
    assert (
        pick(root, [S5Image("a", iqa=None), S5Image("b", iqa=-5.0)], ["iqa"]) == "b.jpg"
    )  # any score beats none


def test_s5_rep_file_bytes_larger_first(root: Path) -> None:
    images = [S5Image("a", size=10), S5Image("b", size=300), S5Image("c", size=20)]
    assert pick(root, images, ["file_bytes"]) == "b.jpg"


def test_s5_rep_the_criteria_apply_in_the_order_of_the_profile(root: Path) -> None:
    images = [S5Image("a", width=100, height=100, iqa=0.9), S5Image("b", width=200, height=200, iqa=0.1)]
    assert pick(root, images, ["iqa", "resolution"]) == "a.jpg"
    assert pick(root, images, ["resolution", "iqa"]) == "b.jpg"
    assert pick(root, images, ["file_bytes"]) == "a.jpg"  # only the listed criteria count, then the path


def test_s5_rep_a_rejected_member_ranks_after_the_others(root: Path) -> None:
    images = [S5Image("big", width=900, height=900), S5Image("small", width=100, height=100)]
    order = ["not_rejected", "resolution"]
    assert pick(root, images, order) == "big.jpg"
    assert pick(root, images, order, rejected={"big"}) == "small.jpg"  # an S5 reject-action flag
    assert pick(root, images, ["resolution"], rejected={"big"}) == "big.jpg"  # not listed: not applied
    flat = [S5Image("big", width=900, height=900, zero=True), S5Image("small")]
    assert pick(root, flat, order) == "small.jpg"  # a technical fact S1 stored
    low = [S5Image("big", width=900, height=900, below=True), S5Image("small")]
    assert pick(root, low, order) == "small.jpg"
    gone = [S5Image("big", width=900, height=900, files=(("main", "big.gif", "animated"),)), S5Image("small")]
    assert pick(root, gone, order) == "small.jpg"  # a file whose status is not ok


def test_s5_rep_folder_mode_comes_first_and_free_style_last(root: Path) -> None:
    sources = [
        {"id": "main", "root": str(root / "in"), "mode": "folder", "concept_csv": "auto", "info_root": None},
        {
            "id": "free",
            "root": str(root / "in2"),
            "mode": "free_style",
            "concept_csv": None,
            "info_root": None,
        },
    ]
    images = [
        S5Image("hi", width=900, height=900, files=(("free", "hi.jpg", "ok"),)),
        S5Image("lo", width=100, height=100, files=(("main", "c/lo.jpg", "ok"),)),
    ]
    extra: dict[str, Any] = {"input.sources": sources}
    assert pick(root, images, ["folder_mode_first", "resolution"], **extra) == "c/lo.jpg"
    assert pick(root, images, ["resolution"], **extra) == "hi.jpg"


def test_s5_rep_a_root_file_of_a_folder_source_ranks_as_free_style(root: Path) -> None:
    """Decision 307: under `folder_mode_first` a file directly in a folder-mode root ranks with the free-style files,
    so the election over (root file, free-style file, subfolder file) equals the one where the root file sits in a
    free-style source."""
    sources = [
        {"id": "main", "root": str(root / "in"), "mode": "folder", "concept_csv": "auto", "info_root": None},
        {
            "id": "free",
            "root": str(root / "in2"),
            "mode": "free_style",
            "concept_csv": None,
            "info_root": None,
        },
    ]
    extra: dict[str, Any] = {"input.sources": sources}
    order = ["folder_mode_first", "resolution"]
    root_file = [
        S5Image("big", width=900, height=900, files=(("main", "big.jpg", "ok"),)),
        S5Image("mid", width=500, height=500, files=(("free", "mid.jpg", "ok"),)),
    ]
    as_free = [
        S5Image("big", width=900, height=900, files=(("free", "big.jpg", "ok"),)),
        S5Image("mid", width=500, height=500, files=(("free", "mid.jpg", "ok"),)),
    ]
    assert pick(root, root_file, order, **extra) == pick(root, as_free, order, **extra) == "big.jpg"
    sub = S5Image("small", width=100, height=100, files=(("main", "cats/small.jpg", "ok"),))
    assert (
        pick(root, [*root_file, sub], order, **extra) == "cats/small.jpg"
    )  # a concept folder still comes first
    assert pick(root, [*as_free, sub], order, **extra) == "cats/small.jpg"


def test_s5_rep_the_decision_307_code_version_changes_both_stage_hashes(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An S5 shard of the `flags.v3` code (root files ranked as folder mode) never resumes under `flags.v4`."""
    from curation.flags import run as flags_run

    s = s5_settings(root)
    assert flags_run.CODE_VERSION == "flags.v6"  # suggestive rejection now requires detector agreement
    now = (flags_run.rep_hash(s), flags_run.flags_hash(s))
    monkeypatch.setattr(flags_run, "CODE_VERSION", "flags.v4")
    old = (flags_run.rep_hash(s), flags_run.flags_hash(s))
    assert now[0] != old[0] and now[1] != old[1]


def test_s5_rep_an_exact_duplicate_keeps_every_occurrence_and_one_representative(root: Path) -> None:
    images = [
        S5Image("a", files=(("main", "z/a.jpg", "ok"), ("main", "b/a_copy.jpg", "ok"))),
        S5Image("b", width=100, height=100),
    ]
    s = s5_settings(root)
    x = s5_inputs(images, clusters={"a": "X", "b": "X"})
    r = elect(s, x, np.zeros(2, dtype=bool))
    rows = r.table.to_pylist()
    assert r.table.schema == REP_SCHEMA and r.occurrences == 3 and r.clusters == 1
    assert [row["occurrence_id"]["relative_path"] for row in rows] == ["b.jpg", "b/a_copy.jpg", "z/a.jpg"]
    assert [row["is_rep"] for row in rows] == [False, True, False]  # the larger image, then the smaller path
    assert {row["rep_occurrence_id"]["relative_path"] for row in rows} == {"b/a_copy.jpg"}
    assert {row["cluster_id"] for row in rows} == {cid("X")} and rows[0]["content_id"] == cid("b")


def test_s5_rep_one_representative_per_cluster_across_clusters(root: Path) -> None:
    images = [S5Image(n, width=100 + 10 * i, height=100) for i, n in enumerate("abcdef")]
    clusters = {"a": "P", "b": "P", "c": "Q", "d": "Q", "e": "R", "f": "P"}
    r = elect(s5_settings(root), s5_inputs(images, clusters=clusters), np.zeros(6, dtype=bool))
    rows = r.table.to_pylist()
    assert r.clusters == 3 and sum(row["is_rep"] for row in rows) == 3
    assert {row["cluster_id"]: row["rep_occurrence_id"]["relative_path"] for row in rows} == {
        cid("P"): "f.jpg",
        cid("Q"): "d.jpg",
        cid("R"): "e.jpg",
    }
    assert r.rejected_representatives == 0


def test_s5_rep_counts_the_clusters_whose_representative_is_itself_rejected(root: Path) -> None:
    images = [S5Image("a", zero=True), S5Image("b", zero=True), S5Image("c")]
    r = elect(
        s5_settings(root), s5_inputs(images, clusters={"a": "P", "b": "P", "c": "Q"}), np.zeros(3, dtype=bool)
    )
    assert r.clusters == 2 and r.rejected_representatives == 1


def test_s5_rep_needs_the_s4_clusters(root: Path) -> None:
    with pytest.raises(ValueError, match="clusters are needed"):
        elect(s5_settings(root), s5_inputs([S5Image("a")], clusters=None), np.zeros(1, dtype=bool))


@given(
    st.lists(
        st.tuples(
            st.integers(1, 5), st.integers(1, 5), st.one_of(st.none(), st.integers(0, 3)), st.booleans()
        ),
        min_size=1,
        max_size=7,
    ),
    st.integers(0, 10_000),
)
def test_s5_property_the_representative_does_not_depend_on_the_order_the_tables_are_read(
    root: Path, specs: list[tuple[int, int, int | None, bool]], seed: int
) -> None:
    settings = s5_settings(root)
    images = [
        S5Image(f"i{n}", width=w * 10, height=h * 10, iqa=None if q is None else float(q), zero=z)
        for n, (w, h, q, z) in enumerate(specs)
    ]
    shuffled = images[:]
    random.Random(seed).shuffle(shuffled)

    def chosen(imgs: list[S5Image]) -> str:
        x = s5_inputs(imgs, clusters={i.name: "X" for i in imgs})
        table = elect(settings, x, np.zeros(len(imgs), dtype=bool)).table
        return str(next(r for r in table.to_pylist() if r["is_rep"])["occurrence_id"]["relative_path"])

    assert chosen(images) == chosen(shuffled)
