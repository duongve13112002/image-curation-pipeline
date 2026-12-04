"""AUD1-02, R-032: concept candidate search must not choose exhaustive search below the cutoff."""

import numpy as np

from curation.concepts.tree.neighbors import find_neighbors
from curation.concepts.tree.settings import SearchSettings, TreeSettings


def test_concepts_do_not_use_exact_all_pairs() -> None:
    v = np.eye(4, dtype=np.float32)
    search = SearchSettings("faiss", 5, 2, "IVF2,Flat", 1, 4)
    settings = TreeSettings(1, ("parent", "child"), "relation_labeler", True, search, 2, 2, 0)
    scores, ids, engine = find_neighbors(v, settings)
    assert scores.shape == ids.shape == (4, 1)
    assert engine != "exact", "all concept pairs were scored below the cutoff"
