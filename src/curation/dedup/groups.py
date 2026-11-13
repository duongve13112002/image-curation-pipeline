"""Member-to-medoid cosines of labelled groups: the input of the chaining-guard fits (T-022b, experiment A7).

The chaining guard of `clusters.py` keeps a member of a suspect component when its cosine to the component's approximate
medoid is at least `medoid_cosine_min`. The fit of that value measures the same quantity on legitimate groups, with the
same functions on the same centred descriptors: this reader opens the committed corpus (the S2 descriptors of every
configured source and the centering of the committed `dedup_center`) exactly as the pairs phase does, refuses a corpus
that changed since the centering, and answers per group of content ids. Read only: no stage is run or written."""

from __future__ import annotations

from collections.abc import Callable, Sequence

import numpy as np

from curation.storage import Storage
from curation.storage.keys import shard_id_for

from .clusters import _approximate_medoid, _cosine_to
from .corpus import OK, Corpus, StorageInputs
from .errors import DedupStale
from .run import ids_digest, key_of
from .settings import DedupSettings
from .tables import CENTER_STAGE, CENTERING_FILE

GroupCosines = Callable[[Sequence[str]], dict[str, float]]


def group_cosine_reader(store: Storage, settings: DedupSettings) -> GroupCosines:
    """A function from the content ids of one group to `{content_id: cosine to the group's approximate medoid}`.
    Contents without a usable descriptor (absent, degenerate or not finite after centering) are left out, and a group
    left with fewer than two members answers `{}` (a medoid of one member is itself)."""
    center = store.read_state(CENTER_STAGE, shard_id_for(CENTER_STAGE, "corpus"))
    if center is None:
        raise DedupStale("no committed dedup_center: run stage S4 first")
    row = store.read_table(center, key_of(center, CENTERING_FILE)).to_pylist()[0]
    corpus = Corpus(StorageInputs(store, settings).load(int(settings.max_resident_gb * 2**30)))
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
        medoid = _approximate_medoid(corpus, nodes, settings.block_rows)
        cos = _cosine_to(corpus, nodes, medoid, settings.block_rows)
        return {corpus.content_ids[int(n)]: float(c) for n, c in zip(nodes, cos, strict=True)}

    return cosines
