"""The fitted cut and the S4 guard compare the same quantity (T-022b fix round 1, finding P2-1).

The guard (`clusters.cluster`) compares a member's cosine to the approximate medoid of the WHOLE suspect component; the fit
measures each member's smallest cosine to another member of its legitimate group (`groups.worst_member_cosines`). The
probes below run S4's own `cluster` on chained legitimate groups with a controlled mean (zero), so the geometry of the
test is the geometry of the assertion."""

from __future__ import annotations

import numpy as np
from test_guard import arc_corpus, chain_edges, t

from curation.dedup.clusters import G_DISSOLVED, G_KEPT, G_SPLIT, cluster
from curation.dedup.groups import worst_member_cosines

GROUP = [-40, -20, 0, 20, 40]  # a legitimate group: neighbours at 20 degrees, the ends 80 degrees apart


def cut_of(corpus_angles: list[float], groups: list[range]) -> float:
    corpus = arc_corpus(corpus_angles)
    return min(
        float(worst_member_cosines(corpus, np.array(list(g), dtype=np.int64), 4).min()) for g in groups
    )


def test_the_worst_case_cosine_of_a_member_is_its_smallest_cosine_to_another_member() -> None:
    corpus = arc_corpus(GROUP)
    worst = worst_member_cosines(corpus, np.arange(5, dtype=np.int64), 4)
    cosine = lambda a, b: float(np.cos(np.radians(a - b)))  # noqa: E731 - a one-line geometry helper of the test
    expected = [min(cosine(a, b) for b in GROUP if b != a) for a in GROUP]
    assert np.allclose(worst, expected, atol=2e-3)  # descriptors are stored as float16
    assert worst.min() < 0.18  # the two ends: cos 80 degrees; the old own-medoid cut was 0.766


def test_a_far_stranger_chained_to_the_group_is_split_off_and_every_member_is_kept() -> None:
    angles = [*GROUP, 170]  # the stranger is on the other side of the circle
    corpus = arc_corpus(angles)
    cut = cut_of(angles, [range(5)])
    a, b, near = chain_edges(6)
    result = cluster(corpus, a, b, near, t(cap=5, medoid=cut), 4)  # a component of 6 over the cap of 5
    assert result.guard.tolist() == [G_KEPT] * 5 + [
        G_SPLIT
    ]  # the reviewer's probe: no member split by the cut


def test_a_near_stranger_the_cut_cannot_tell_apart_dissolves_the_component_never_splits_a_member() -> None:
    angles = [*GROUP, 90]  # the reviewer's probe p1: the stranger is 50 degrees from the group's last member
    corpus = arc_corpus(angles)
    cut = cut_of(angles, [range(5)])  # about cos 80 degrees: the lenient floor of a lower bound
    a, b, near = chain_edges(6)
    result = cluster(corpus, a, b, near, t(cap=5, medoid=cut), 4)
    assert G_SPLIT not in result.guard[:5].tolist()  # the old cut (0.766) split two legitimate members here
    assert result.guard.tolist() == [G_DISSOLVED] * 6  # all stay as singletons: no image is lost (R-001)


def test_the_stated_limit_a_medoid_outside_the_group_can_split_legitimate_members() -> None:
    other = [100 + d for d in (-4, -3, -2, -1, 0, 1, 2, 3, 4)]  # a tight group of nine that holds the medoid
    angles = [*GROUP, *other]
    corpus = arc_corpus(angles)
    cut = cut_of(angles, [range(5), range(5, 14)])
    a, b, near = chain_edges(
        14
    )  # one bridge, between the last member of the group and the first of the other
    result = cluster(corpus, a, b, near, t(cap=9, medoid=cut), 4)  # the cap is the largest legitimate group
    assert G_SPLIT in result.guard[:5].tolist()  # the evidence and the docs say gold cannot bound this case
