"""Worst-case member cosines of labelled groups: the input of the chaining-guard fits (T-022b, experiment A7).

The chaining guard of `clusters.py` keeps a member of a suspect component when its cosine to the component's approximate
medoid is at least `medoid_cosine_min`. That medoid is always a member of the component (`_approximate_medoid` returns
the centred descriptor of the member nearest the centroid) and the guard runs only on a component larger than the cap,
so the medoid is NOT the group's own medoid: it is whichever member the chained component's centroid favours. When it is
a member of the legitimate group, a member's cosine to it is at least its smallest cosine to any other member of the
group. This reader returns exactly that, per member, with the guard's own `cosine_to` on the same centred descriptors
(each member taken in turn as the candidate medoid, so no last-bit difference at the boundary). A medoid outside the
group (a stranger, or a member of another bridged group) is not bounded: gold labels legitimate groups only.

It opens the committed corpus (the S2 descriptors of every configured source and the centering of the committed
`dedup_center`) exactly as the pairs phase does, refuses a corpus that changed since the centering, and answers per group
of content ids. Read only: no stage is run or written."""

from __future__ import annotations

from collections.abc import Callable, Sequence

import numpy as np
from numpy.typing import NDArray

from curation.storage import Storage
from curation.storage.keys import shard_id_for

from .clusters import cosine_to
from .corpus import OK, Corpus, StorageInputs
from .errors import DedupStale
from .run import ids_digest, key_of
from .settings import DedupSettings
from .stagehash import center_hash
from .tables import CENTER_STAGE, CENTERING_FILE

GroupCosines = Callable[[Sequence[str]], dict[str, float]]


def group_cosine_reader(store: Storage, settings: DedupSettings) -> GroupCosines:
    """A function from the content ids of one group to `{content_id: the member's smallest cosine to any other member}`.
    Contents without a usable descriptor (absent, degenerate or not finite) are left out, and a group left with fewer
    than two members answers `{}` (a medoid of one member is itself)."""
    center = store.read_state(CENTER_STAGE, shard_id_for(CENTER_STAGE, "corpus"))
    if center is None:
        raise DedupStale("no committed dedup_center: run stage S4 first")
    inputs = StorageInputs(store, settings)
    if center.input_digest != inputs.digest() or center.stage_hash != center_hash(settings):
        raise DedupStale("dedup_center belongs to different inputs or settings; run stage S4 again")
    row = store.read_table(center, key_of(center, CENTERING_FILE)).to_pylist()[0]
    corpus = Corpus(inputs.load(int(settings.max_resident_gb * 2**30)))
    if center.input_digest != inputs.digest():
        raise DedupStale("dedup inputs changed while loading; run stage S4 again")
    if corpus.n != int(row["nodes"]) or ids_digest(corpus.content_ids) != str(row["ids_digest"]):
        raise DedupStale(
            "the corpus differs from the committed dedup_center (node count or content id order); run stage S4 again"
        )
    corpus.apply_mean(np.array(row["mean"], dtype=np.float64), settings.block_rows)
    node_of = {cid: i for i, cid in enumerate(corpus.content_ids)}

    def cosines(contents: Sequence[str]) -> dict[str, float]:
        nodes = np.array(
            [node_of[c] for c in contents if c in node_of and corpus.status[node_of[c]] == OK], dtype=np.int64
        )
        if nodes.size == 0:
            return {}
        # a NaN raw descriptor is not "degenerate" to the centering (its norm compares False) and centres to a zero
        # vector: it would read as cosine 0 to every medoid, so it is left out here, on the raw descriptor
        nodes = nodes[np.isfinite(corpus.vectors[corpus.vec_row[nodes]]).all(axis=1)]
        if nodes.size < 2:
            return {}
        worst = worst_member_cosines(corpus, nodes, settings.block_rows)
        return {corpus.content_ids[int(n)]: float(c) for n, c in zip(nodes, worst, strict=True)}

    return cosines


def worst_member_cosines(corpus: Corpus, nodes: NDArray[np.int64], block_rows: int) -> NDArray[np.float32]:
    """For each of the (at least two, finite, centred) `nodes`: its smallest cosine to any other of them. Each node is
    taken in turn as the candidate medoid; groups are small, so this is never all pairs of a corpus."""
    worst = np.full(nodes.size, np.inf, dtype=np.float32)
    for j in range(nodes.size):
        medoid = corpus.centered(nodes[j : j + 1])[
            0
        ]  # what `_approximate_medoid` returns once it picked member j
        cos = cosine_to(corpus, nodes, medoid, block_rows)
        cos[j] = np.inf  # a member is its own medoid with cosine 1: it constrains no other member
        worst = np.minimum(worst, cos)
    return worst
