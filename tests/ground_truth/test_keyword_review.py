"""The keyword-visibility selection and sheets (T-022d, decision 182): which gold images are asked, in which order, with which
caps, and the idempotent sheet export. Pure functions of plain answer-key rows plus the export on a temporary store."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from s8_helpers import jpeg, set_in, values

from curation.ground_truth.keyword_review import (
    KEYWORD_BATCH_FILE,
    KEYWORD_BATCH_SCHEMA,
    KeywordCandidate,
    KeywordJudgingError,
    KeywordJudgingSettings,
    export_keyword_review,
    folder_of,
    select_keyword_candidates,
)
from curation.review import ReviewSettings
from curation.review.export import numbered, read_parquet
from stage_helpers import open_store


@pytest.fixture
def root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    project = tmp_path_factory.mktemp("r") / "p"
    project.mkdir()
    return project


def row(
    path: str, tags: list[str], split: str = "dev", source: str = "s", certainty: str = "gold_exact"
) -> dict[str, Any]:
    return {
        "tier": "gold",
        "annotator": "user",
        "label_certainty": certainty,
        "occurrence_id": {"source_id": source, "relative_path": path},
        "split": split,
        "expected_tags": tags,
    }


def settings(split: int | None = None, folder: int | None = None, seed: int = 0) -> KeywordJudgingSettings:
    return KeywordJudgingSettings(split, folder, seed)


ROWS = [
    row("a/1.jpg", ["x", "y"]),
    row("a/2.jpg", ["x", "y"]),
    row("a/3.jpg", ["x", "y"]),
    row("b/1.jpg", ["z"]),  # a single keyword: never asked
    row("c/1.jpg", ["p", "q", "p"], "test"),  # a repeated keyword counts once
    row("c/2.jpg", ["p", "q"], "test"),
    row("d/1.jpg", ["m", "n"], "test", certainty="gold_partial"),  # not a gold_exact row
]


def test_only_gold_exact_images_of_multi_keyword_folders_are_candidates_and_keywords_are_distinct() -> None:
    got, counts = select_keyword_candidates(ROWS, settings())
    assert sorted(c.relative_path for c in got) == ["a/1.jpg", "a/2.jpg", "a/3.jpg", "c/1.jpg", "c/2.jpg"]
    assert {c.relative_path: c.keywords for c in got}["c/1.jpg"] == ("p", "q")
    assert {c.relative_path: (c.split, c.folder) for c in got}["c/1.jpg"] == ("test", "c")
    assert counts["gold_images"] == 6 and counts["single_keyword_or_none"] == 1 and counts["asked"] == 5
    assert counts["keyword_questions"] == 10 and counts["asked_by_split"] == {"dev": 3, "test": 2}


def test_the_order_is_the_seeded_hash_order_and_another_seed_changes_it() -> None:
    a, _ = select_keyword_candidates(ROWS, settings(seed=0))
    b, _ = select_keyword_candidates(ROWS, settings(seed=1))
    expected = sorted(
        a,
        key=lambda c: (
            hashlib.sha256(f"0|{c.source_id}|{c.relative_path}".encode()).hexdigest(),
            c.relative_path,
        ),
    )
    assert a == expected
    assert [c.relative_path for c in a] != [c.relative_path for c in b] or len(a) < 3


def test_the_folder_cap_applies_first_and_the_split_cap_to_each_split_apart() -> None:
    got, counts = select_keyword_candidates(ROWS, settings(folder=1))
    assert sorted(c.folder for c in got) == ["a", "c"] and counts["not_asked_folder_cap"] == 3
    got, counts = select_keyword_candidates(ROWS, settings(split=2))
    assert sum(c.split == "dev" for c in got) == 2 and sum(c.split == "test" for c in got) == 2
    assert counts["not_asked_split_cap"] == 1 and counts["asked_by_split"] == {"dev": 2, "test": 2}
    got, _ = select_keyword_candidates(ROWS, settings(split=1, folder=1))
    assert sorted(c.split for c in got) == ["dev", "test"]


def test_a_cap_never_takes_an_image_another_cap_left_out_and_never_exceeds_the_pool() -> None:
    got, _ = select_keyword_candidates(ROWS, settings(split=100, folder=100))
    assert len(got) == 5


def test_a_label_with_an_unknown_split_is_refused() -> None:
    with pytest.raises(KeywordJudgingError, match="split"):
        select_keyword_candidates([row("a/1.jpg", ["x", "y"], "holdout")], settings())


def test_one_occurrence_is_listed_once() -> None:
    got, _ = select_keyword_candidates([ROWS[0], ROWS[0]], settings())
    assert len(got) == 1


@given(
    st.lists(st.integers(0, 6), min_size=0, max_size=7, unique=True),
    st.one_of(st.none(), st.integers(1, 4)),
    st.one_of(st.none(), st.integers(1, 4)),
)
def test_caps_bound_each_group_and_the_pool_is_never_grown(
    idx: list[int], split: int | None, folder: int | None
) -> None:
    rows = [ROWS[i] for i in idx]
    got, counts = select_keyword_candidates(rows, settings(split, folder))
    if folder is not None:
        by: dict[tuple[str, str], int] = {}
        for c in got:
            by[(c.split, c.folder)] = by.get((c.split, c.folder), 0) + 1
        assert all(n <= folder for n in by.values())
    if split is not None:
        assert all(sum(c.split == s for c in got) <= split for s in ("dev", "test"))
    assert counts["asked"] == len(got) <= counts["multi_keyword_images"]


@pytest.mark.parametrize("bad", [0, -1, True, 1.5, "3"])
def test_a_bad_cap_is_refused_naming_its_key(bad: Any) -> None:
    for key in ("max_images_per_split", "max_images_per_folder"):
        vals = {
            "ground_truth": {
                "seed": 0,
                "keyword_judging": {"max_images_per_split": None, "max_images_per_folder": None, key: bad},
            }
        }
        with pytest.raises(KeywordJudgingError, match=f"ground_truth.keyword_judging.{key}"):
            KeywordJudgingSettings.from_values(vals)


def test_settings_read_the_caps_and_the_seed_from_the_profile() -> None:
    vals = {
        "ground_truth": {
            "seed": 7,
            "keyword_judging": {"max_images_per_split": 3, "max_images_per_folder": None},
        }
    }
    assert KeywordJudgingSettings.from_values(vals) == KeywordJudgingSettings(3, None, 7)
    for gone in ("keyword_judging", "seed"):
        broken = {"ground_truth": {k: v for k, v in vals["ground_truth"].items() if k != gone}}
        with pytest.raises(KeywordJudgingError, match=gone):
            KeywordJudgingSettings.from_values(broken)
    with pytest.raises(KeywordJudgingError, match="ground_truth.seed"):
        KeywordJudgingSettings.from_values({"ground_truth": {**vals["ground_truth"], "seed": -1}})


def test_the_folder_is_the_path_up_to_the_last_slash() -> None:
    assert folder_of("a/b/c.jpg") == "a/b" and folder_of("c.jpg") == ""


# ---- the export ---------------------------------------------------------------------------------------------------------
CANDS = [
    KeywordCandidate("s", f"f/{i}.jpg", "dev" if i % 2 == 0 else "test", "f", ("x", "y")) for i in range(5)
]


def review(batch_size: int) -> ReviewSettings:
    return ReviewSettings.from_values(set_in(values(), "review.batch_size", batch_size))


def test_the_export_writes_sheets_then_batches_and_a_rerun_writes_nothing(root: Path) -> None:
    store = open_store(root)
    first = export_keyword_review(store, review(2), "kr", CANDS, lambda s, p: jpeg())
    assert first.images == 5 and len(first.written) == 3 and first.skipped_in_batch == 0
    held = numbered(store, "review/kr", KEYWORD_BATCH_FILE)
    assert sorted(held) == [1, 2, 3]
    table = read_parquet(store, held[1])
    assert table.schema.equals(KEYWORD_BATCH_SCHEMA, check_metadata=False)
    r = table.to_pylist()[0]
    assert (r["batch_id"], r["sheet_index"], r["keywords"], r["exclude_agents"], r["keyword_run_id"]) == (
        "1",
        1,
        ["x", "y"],
        [],
        "kr",
    )
    assert store.backend.read(r["sheet_file"])
    assert (
        r["content_id"] == "sha256:" + hashlib.sha256(jpeg()).hexdigest()
    )  # the S0 `content_id` of the same bytes
    again = export_keyword_review(store, review(2), "kr", CANDS, lambda s, p: jpeg())
    assert again.written == [] and again.images == 0 and again.skipped_in_batch == 5


def test_a_later_export_adds_only_the_new_images_in_new_batches(root: Path) -> None:
    store = open_store(root)
    export_keyword_review(store, review(2), "kr", CANDS[:3], lambda s, p: jpeg())
    more = export_keyword_review(store, review(2), "kr", CANDS, lambda s, p: jpeg())
    assert (
        more.images == 2
        and more.skipped_in_batch == 3
        and sorted(numbered(store, "review/kr", KEYWORD_BATCH_FILE)) == [1, 2, 3]
    )


def test_the_batch_file_pattern_matches_only_keyword_batches() -> None:
    assert KEYWORD_BATCH_FILE.fullmatch("keyword-12.parquet")
    for name in (
        "batch-1.parquet",
        "silver-1.parquet",
        "keyword-verdicts-1-aaaaaaaaaaaaaaaa.parquet",
        "keyword-1.png",
    ):
        assert KEYWORD_BATCH_FILE.fullmatch(name) is None
