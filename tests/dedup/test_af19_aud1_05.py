"""AUD1-05, decision 632 and R-032: bounded S4 exact search is explicitly permitted and returns neighbors."""

from pathlib import Path
from types import SimpleNamespace

import numpy as np

from curation.dedup.search import make_searcher


def test_bounded_s4_exact_search_is_authorized(tmp_path):
    vectors = np.eye(4, dtype=np.float32)

    # test double: centered corpus supplies tiny deterministic descriptors to the real search engine; since T-AF-15 the
    # engine also ranks ties by the smallest relative path (decision 675 F-059), read from `raw`, `n` and `content_ids`.
    class Corpus:
        n = 4
        content_ids = [f"c{i}" for i in range(4)]
        raw = SimpleNamespace(min_path=None, first_path=[f"p{i}.jpg" for i in range(4)])

        def centered(self, indices):
            return vectors[indices]

    settings = SimpleNamespace(exact_below_occurrences=5, compute="cpu", block_rows=2)
    ids = np.arange(4, dtype=np.int64)
    search = make_searcher(Corpus(), ids, settings)
    scores, neighbors = search.search(ids, 1)
    assert search.name == "exact_numpy"
    assert neighbors[:, 0].tolist() == ids.tolist()
    np.testing.assert_allclose(scores[:, 0], 1)
    text = (Path(__file__).resolve().parents[2] / "configs/curation.example.yaml").read_text(encoding="utf-8")
    comment = next(line for line in text.splitlines() if "# S4 (docs/stages/S4-dedup.md)" in line)
    assert "never all pairs" not in comment
