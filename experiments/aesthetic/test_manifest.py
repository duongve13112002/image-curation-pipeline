from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest

from experiments.aesthetic.manifest import Artifact


def test_manifest_override_and_refusals(tmp_path: Path) -> None:
    artifact = Artifact("https://example.org/object", "a" * 40, "labels.zip", 12, "a" * 64)
    assert artifact.destination(tmp_path) == tmp_path / "labels.zip"
    assert replace(artifact, filename="alternate.zip").destination(tmp_path).name == "alternate.zip"
    changes: list[Callable[[], Artifact]] = [
        lambda: replace(artifact, url="http://example.org"),
        lambda: replace(artifact, revision="main"),
        lambda: replace(artifact, filename="../x"),
        lambda: replace(artifact, size=0),
        lambda: replace(artifact, sha256=""),
    ]
    for change in changes:
        with pytest.raises(ValueError):
            change()
