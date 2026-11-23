"""Both S5 readers retain an eligible failure behind an earlier blocked input."""

from __future__ import annotations

import threading
from contextlib import nullcontext
from types import SimpleNamespace
from typing import Any, cast

import pytest

from curation.flags import inputs
from curation.flags.chain import PinnedInputs
from curation.flags.errors import FlagsInputError


@pytest.mark.parametrize("route", ["eager", "pinned-early", "pinned-late"])
def test_score_tables_retain_eligible_failure(route: str, monkeypatch: pytest.MonkeyPatch) -> None:
    entered, release, ended = (threading.Event() for _ in range(3))
    jobs = [SimpleNamespace(shard_id=str(i)) for i in range(2)]

    def read(index: str) -> Any:
        if index == "0":
            entered.set()
            try:
                assert release.wait(5)
            finally:
                ended.set()
        else:
            assert entered.wait(4)
            raise FlagsInputError("invalid eligible shard")

    store = SimpleNamespace(
        settings=SimpleNamespace(map_timeout_s=0.25, teardown_timeout_s=0.1),
        read_pool=SimpleNamespace(writer_gate=None),
        lease=nullcontext,
        read_state=lambda stage, shard: read(shard),
    )
    reader: Any
    if route == "eager":
        reader = inputs.StorageFlagInputs(
            cast(Any, store), cast(Any, SimpleNamespace(workers=2, gpu_pass=None))
        )
        monkeypatch.setattr(inputs, "check_current", lambda *args: None)
        monkeypatch.setattr(inputs, "plan_jobs", lambda *args: jobs)
    else:
        pins = [(job, None) for job in jobs]
        late = route == "pinned-late"
        for job in jobs:
            job.source_id = "fixture"
        reader = PinnedInputs.__new__(PinnedInputs)
        reader.store, reader.settings = store, SimpleNamespace(workers=2)
        reader.snapshot = SimpleNamespace(
            sources=[SimpleNamespace(source_id="fixture", early=[] if late else pins)], late=pins
        )
        reader.with_late = late
        reader._read_scores = lambda pin, is_late: read(pin[0].shard_id)
    try:
        with pytest.raises(FlagsInputError, match="invalid eligible shard") as caught:
            reader._score_tables("fixture")
        assert not ended.is_set()
        assert any("unresolved indices [0]" in line for line in caught.value.__notes__)
    finally:
        release.set()
    assert ended.wait(3)
