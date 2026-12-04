"""AUD1-03, R-032 and R-037: reference candidates must not use image-by-reference exhaustive search."""

from typing import Any

import numpy as np
import pytest

from curation.concepts.refscores import ReferenceSearch, ReferenceSet
from curation.concepts.settings import ReferenceAnnSettings


def test_reference_candidates_do_not_use_exhaustive_search(monkeypatch: pytest.MonkeyPatch) -> None:
    refs = ReferenceSet.build([0, 1, 2, 3], [0, 0, 0, 0], ["r0", "r1", "r2", "r3"], np.eye(4), 4)
    search = ReferenceSearch(refs, ReferenceAnnSettings(1, 5, "IVF2,Flat", 1, 4))
    calls: list[tuple[int, int]] = []
    original = ReferenceSearch._exact

    # test double: spy delegates to the real exact engine to observe caller routing.
    def spy(self: ReferenceSearch, xs: Any, content_ids: Any, block: int) -> Any:
        calls.append((len(xs), len(self.refs)))
        return original(self, xs, content_ids, block)

    monkeypatch.setattr(ReferenceSearch, "_exact", spy)
    found = search.nearest(np.eye(4), ["i0", "i1", "i2", "i3"], 2)
    assert len(found) == 4
    assert not calls, f"exhaustive image/reference search executed: {calls}"
