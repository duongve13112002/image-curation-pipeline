"""T-POPCHECK2 (R-031): S8 refuses a representative table or a router index that was not built for the profile's sources, and
pins the attempts it checked, so the digest and the tables of one run come from one attempt.

The decode pass, S5 and S6 are the real stages over free-style sources (`tests/router/test_s6_population.py` helpers); the
only labelled double is `S5Memory` (the S5 numeric inputs). Root-only folder-mode sources (decision 307) go through
`tests/concepts/test_rootfree_chain.py`, which now passes the profile's hash and sources."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from test_routing_population import decode
from test_s6_population import ORDER, build_s5, route, s5_for, sources

from c_helpers import s3_settings
from curation.decision import DecisionInputError, DecisionNotRun, DecisionPopulationError
from curation.decision.inputs import StorageDecisionInputs
from curation.flags import rep_hash
from stage_helpers import open_store


@pytest.fixture
def world(root: Path) -> Path:
    decode(root, ["a", "b"])
    return root


def reader(root: Path, ids: list[str]) -> StorageDecisionInputs:
    return StorageDecisionInputs(
        open_store(root),
        ids,
        s3_settings(root, **sources(root, ids)),
        chunk_set=None,
        rep_stage_hash=rep_hash(s5_for(root, ids, ORDER)),
    )


def built(root: Path, ids: list[str], digest: str = "sha256:test-inputs-1") -> None:
    build_s5(root, ids, ORDER, digest)
    route(root, ids)


def test_a_table_and_an_index_built_for_the_profile_are_read_and_a_rerun_is_accepted(world: Path) -> None:
    built(world, ["a", "b"])
    r = reader(world, ["a", "b"])
    digest = r.global_digest()
    assert sorted(set(r.clusters()["cluster_id"].to_pylist())) == [
        f"sha256:{n}" for n in ("a1", "a2", "b1", "b2", "b3")
    ]
    assert sum(t.num_rows for t in r.routing()) == 5
    built(world, ["a", "b"])  # every stage resumes: same attempts
    assert reader(world, ["a", "b"]).global_digest() == digest


@pytest.mark.parametrize(
    ("table_for", "profile", "found"),
    [
        (["b"], ["a"], "sources in the table: b (3 clusters)"),  # another population
        (["a"], ["a", "b"], "sources in the table: a (2 clusters)"),  # subset
        (["a", "b"], ["a"], "sources in the table: a (2 clusters), b (3 clusters)"),  # superset
    ],
)
def test_a_representative_table_for_another_population_is_refused_before_anything_is_written(
    world: Path, table_for: list[str], profile: list[str], found: str
) -> None:
    built(world, ["a", "b"])  # the router index is the profile-wide one; only the S5 table changes
    build_s5(world, table_for)
    r = reader(world, profile)
    for call in (r.global_digest, r.clusters):
        with pytest.raises(DecisionPopulationError) as err:
            call()
        text = str(err.value)
        assert found in text and f"profile sources: {', '.join(profile)}" in text
        assert "python -m curation score" in text and str(world) not in text


def test_the_same_sources_under_another_representative_order_are_refused(world: Path) -> None:
    built(world, ["a", "b"])
    other = ["resolution", "file_bytes", "iqa"]
    build_s5(world, ["a", "b"], other)
    with pytest.raises(DecisionPopulationError, match="the sources match"):
        reader(world, ["a", "b"]).clusters()


def test_a_router_index_for_another_population_fails_the_step_it_is_not_a_not_run(world: Path) -> None:
    built(world, ["b"])  # S6 for b
    build_s5(world, ["a", "b"])  # S5 for the profile: the representative table is fine
    r = reader(world, ["a", "b"])
    for call in (r.global_digest, r.routing):
        with pytest.raises(DecisionPopulationError) as err:
            call()
        assert not isinstance(err.value, DecisionNotRun)
        assert "source 'a' has no routing shard" in str(
            err.value
        ) and "run `python -m curation route`" in str(err.value)


def test_a_missing_index_is_still_a_not_run(world: Path) -> None:
    build_s5(world, ["a", "b"])
    with pytest.raises(DecisionNotRun, match="no committed index"):
        reader(world, ["a", "b"]).global_digest()


def test_a_representative_state_for_other_sources_committed_after_the_digest_is_refused(world: Path) -> None:
    built(world, ["a", "b"])
    r = reader(world, ["a", "b"])
    r.global_digest()
    build_s5(world, ["b"])  # S5 commits a table for b after the digest was read
    with pytest.raises(DecisionPopulationError, match="sources in the table: b"):
        r.clusters()


def test_a_new_representative_attempt_for_the_same_sources_after_the_digest_is_refused(world: Path) -> None:
    built(world, ["a", "b"])
    r = reader(world, ["a", "b"])
    r.global_digest()
    build_s5(world, ["a", "b"], digest="sha256:test-inputs-2")
    with pytest.raises(DecisionInputError, match="changed during this run") as err:
        r.clusters()
    assert not isinstance(err.value, DecisionPopulationError)
    assert reader(world, ["a", "b"]).clusters().num_rows == 5  # a new run pins the new attempt


@pytest.mark.parametrize("other_sources", [True, False])
def test_the_routing_index_replaced_between_the_digest_and_the_tables_is_refused(
    world: Path, other_sources: bool
) -> None:
    built(world, ["a", "b"])
    r = reader(world, ["a", "b"])
    r.global_digest()
    if other_sources:
        built(world, ["b"])
        expected: type[Exception] = DecisionPopulationError
    else:
        built(world, ["a", "b"], digest="sha256:test-inputs-2")
        expected = (
            DecisionNotRun  # the existing mapping of a stale router input, now also for a replaced attempt
        )
    with pytest.raises(expected):
        r.routing()


def test_a_reader_that_reads_the_same_attempts_again_is_never_refused(world: Path) -> None:
    built(world, ["a", "b"])
    r = reader(world, ["a", "b"])
    calls: list[Callable[[], object]] = [
        r.global_digest,
        r.clusters,
        r.routing,
        r.global_digest,
        r.clusters,
        r.routing,
    ]
    for call in calls:
        call()
