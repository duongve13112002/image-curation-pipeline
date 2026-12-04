"""F-050: parallel failures retain cancellation."""

from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any

import pytest

from curation import cancel
from curation.gpu_pass import modelstore
from curation.gpu_pass.errors import ArtifactError


@pytest.mark.parametrize("genuine_terminal", [False, True])
def test_terminal_parallel_failure_wins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, genuine_terminal: bool
) -> None:
    entries = [NS(path="one", size_bytes=1), NS(path="two", size_bytes=1)]
    spec: Any = NS(model_id="tiny", path=None, source="local", files=entries)
    settings: Any = NS(
        models_dir="models", download=NS(enabled=True, hub_endpoint="", max_total_bytes=10, parallel_files=2)
    )
    monkeypatch.setattr(
        modelstore,
        "resolve_files",
        lambda root, directory, spec: {e.path: tmp_path / e.path for e in entries},
    )
    monkeypatch.setattr(
        modelstore, "inspect_files", lambda *a, **kw: [NS(entry=e, kind="missing") for e in entries]
    )
    monkeypatch.setattr(modelstore, "source_url", lambda *a: ("local", None))

    def fetch(spec: Any, entry: Any, *args: Any, **kwargs: Any) -> None:
        if entry.path == "one":
            raise ArtifactError("ordinary")
        if genuine_terminal:
            raise KeyboardInterrupt("interrupt")
        raise cancel.Cancelled("cancelled")

    monkeypatch.setattr(modelstore, "fetch_file", fetch)
    expected = KeyboardInterrupt if genuine_terminal else cancel.Cancelled
    with pytest.raises(expected) as caught:
        modelstore.ensure_models(tmp_path, settings, (spec,))
    assert type(caught.value) is expected
    assert any("ordinary" in note for note in caught.value.__notes__)
