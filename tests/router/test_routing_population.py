"""T-POPCHECK2 (R-031, R-001): S7 and S8 read the S6 index through `RoutingReader`, which refuses an index built for other
sources than the profile's and pins the attempt it checked.

The index (`router_index/all`) is data-root wide. The decode pass, S5 and S6 are the real stages (free-style sources); the
only labelled double is `S5Memory` (the S5 numeric inputs). The legitimate-orphan path (an `*` entry in the index) is read
by `test_s6_router.py::test_s6_a_representative_no_score_shard_holds_is_routed_uncertain_and_reported`, which goes through
the same reader. Sources: a (2 images), b (3 images), e (an empty folder, decoded, no shard)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from test_s6_population import NAMES, ORDER, build_s5, route, source

from curation.decode import DecodeSettings
from curation.router import RouterInputError, RouterPopulationError, RoutingReader, read_routing
from curation.router.tables import INDEX_SHARD, INDEX_STAGE
from curation.storage import Storage
from stage_helpers import jpeg, open_store, profile_values, run_inline, write_tree


def decode(root: Path, ids: list[str]) -> None:
    """Decode the sources `ids` of `root/in/<id>` (the images of `NAMES`; a source without names stays an empty folder)."""
    seed = 0
    for sid in ids:
        (root / "in" / sid).mkdir(parents=True, exist_ok=True)
        for n in NAMES.get(sid, []):
            seed += 1
            write_tree(root / "in" / sid, {f"{n}.jpg": jpeg(seed=seed)})
    values = profile_values(root, root / "in")
    values["input"]["sources"] = [source(root, s) for s in ids]
    store = open_store(root)
    run_inline(store, DecodeSettings.from_values(values))
    store.close()


@pytest.fixture
def world(root: Path) -> Path:
    decode(root, ["a", "b"])
    return root


def reader_for(root: Path, ids: list[str]) -> RoutingReader:
    return RoutingReader(open_store(root), ids)


def routed_for(root: Path, ids: list[str], digest: str = "sha256:test-inputs-1") -> None:
    build_s5(root, ids, ORDER, digest)
    route(root, ids)


def test_an_index_built_for_the_profile_is_read_and_a_rerun_is_accepted(world: Path) -> None:
    routed_for(world, ["a", "b"])
    first = reader_for(world, ["a", "b"])
    tables, digest = first()
    assert sorted(r["cluster_id"] for t in tables for r in t.to_pylist()) == [
        "sha256:a1",
        "sha256:a2",
        "sha256:b1",
        "sha256:b2",
        "sha256:b3",
    ]
    assert first()[1] == digest  # the pinned attempt is read again without refusal
    routed_for(world, ["a", "b"])  # S5 and S6 resume: the same attempts
    assert reader_for(world, ["a", "b"])()[1] == digest


def test_an_index_built_for_another_population_is_refused_naming_both_sets(world: Path) -> None:
    routed_for(world, ["b"])  # S6 run for b; S7/S8 run for a
    with pytest.raises(RouterPopulationError) as err:
        reader_for(world, ["a"])()
    text = str(err.value)
    assert (
        "profile sources: a;" in text
        and "sources in the index: b;" in text
        and "not in the profile: b" in text
    )
    assert "source 'a' has no routing shard" in text and "python -m curation route" in text
    assert str(world) not in text  # no path in the message


def test_an_index_built_for_a_subset_is_refused(world: Path) -> None:
    routed_for(world, ["a"])
    with pytest.raises(RouterPopulationError) as err:
        reader_for(world, ["a", "b"])()
    text = str(err.value)
    assert "profile sources: a, b" in text and "sources in the index: a;" in text
    assert "source 'b' has no routing shard and its decode index lists 1 shard(s)" in text
    assert "not in the profile" not in text


def test_an_index_built_for_a_superset_is_refused(world: Path) -> None:
    routed_for(world, ["a", "b"])
    with pytest.raises(RouterPopulationError, match="not in the profile: b"):
        reader_for(world, ["a"])()


def test_read_routing_is_checked_the_same_way(world: Path) -> None:
    routed_for(world, ["a", "b"])
    store = open_store(world)
    assert read_routing(store, ["b", "a"])[0]  # the order of the ids does not matter
    with pytest.raises(RouterPopulationError):
        read_routing(store, ["a"])
    store.close()


def test_without_an_index_the_reader_refuses_as_before(world: Path) -> None:
    with pytest.raises(RouterInputError, match="no committed index"):
        reader_for(world, ["a"])()


def test_a_source_with_no_routing_shard_is_accepted_when_its_decode_index_lists_no_shard(root: Path) -> None:
    """An empty source (decoded, no image) has no job in a folder-mode run and nothing to lose (R-001): not an error."""
    decode(root, ["a", "e"])
    routed_for(root, ["a"])  # the index holds no entry of e
    assert reader_for(root, ["a", "e"])()[0]
    s = open_store(root)
    entry_sources = {r["source_id"] for r in s.read_table(_index_state(s), _index_key(s)).to_pylist()}
    s.close()
    assert entry_sources == {"a"}  # the pin of the behaviour: e really has no entry


def _index_state(store: Storage) -> Any:
    state = store.read_state(INDEX_STAGE, INDEX_SHARD)
    assert state is not None
    return state


def _index_key(store: Storage) -> str:
    return str(next(f.key for f in _index_state(store).files if f.key.endswith(".parquet")))


def test_a_source_that_has_images_but_no_routing_shard_is_refused(world: Path) -> None:
    routed_for(world, ["a"])
    with pytest.raises(
        RouterPopulationError, match=r"source 'b' has no routing shard and its decode index lists 1"
    ):
        reader_for(world, ["a", "b"])()


def test_a_source_whose_emptiness_cannot_be_shown_is_refused_by_name(root: Path) -> None:
    decode(root, ["a"])
    routed_for(root, ["a"])
    with pytest.raises(RouterPopulationError) as err:
        reader_for(root, ["a", "never_decoded"])()  # no decode index at all: not shown to be empty
    text = str(err.value)
    assert "source 'never_decoded' has no routing shard" in text
    assert "its decode index cannot be read" in text and "not shown to hold no image" in text


def test_a_foreign_source_is_refused_even_when_the_profile_source_is_empty(root: Path) -> None:
    decode(root, ["a", "e"])
    routed_for(root, ["a"])
    with pytest.raises(RouterPopulationError, match="not in the profile: a"):
        reader_for(root, ["e"])()


def test_an_index_replaced_for_other_sources_between_two_reads_is_refused(world: Path) -> None:
    routed_for(world, ["a"])
    reader = reader_for(world, ["a"])
    reader()
    routed_for(world, ["b"])  # S6 commits an index for b after the first read
    with pytest.raises(RouterPopulationError, match="not in the profile: b"):
        reader()


def test_an_index_replaced_for_the_same_sources_between_two_reads_is_refused(world: Path) -> None:
    routed_for(world, ["a"])
    reader = reader_for(world, ["a"])
    first = reader()[1]
    routed_for(world, ["a"], digest="sha256:test-inputs-2")  # a new attempt of the same sources
    with pytest.raises(RouterInputError, match="changed during this run") as err:
        reader()
    assert not isinstance(err.value, RouterPopulationError)
    assert reader_for(world, ["a"])()[1] != first  # a new run (a new reader) accepts the new attempt
