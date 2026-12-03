"""F-033, model-storage contract: a competing wrong destination must never be overwritten."""

import hashlib
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest

from curation.gpu_pass import fetch
from curation.gpu_pass.errors import ArtifactError
from curation.gpu_pass.settings import ArtifactFile, DownloadSettings, ModelSpec


def test_competing_file_is_preserved(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    good, other = b"good artifact", b"wrong artifact"
    dest = tmp_path / "weights.bin"
    entry = ArtifactFile("weights.bin", len(good), hashlib.sha256(good).hexdigest())

    # test double: simulate a transfer and a competing writer without network access.
    def transfer(url: Any, token: Any, registered: Any, part: Path, config: Any) -> tuple[int, int]:
        part.write_bytes(good)
        dest.write_bytes(other)
        return len(good), 0

    monkeypatch.setattr(fetch, "_transfer", transfer)
    # test double: the fetch path needs only these model fields.
    spec = SimpleNamespace(model_id="synthetic", source="url", repository="https://example.invalid/a")
    cfg = DownloadSettings(True, 1024, "https://example.invalid", None, 1024, 1, 1, 1, 0, 0, 30, 0.01, 1)
    with pytest.raises(ArtifactError):
        fetch.fetch_file(cast(ModelSpec, spec), entry, dest, cfg, None)
    assert dest.read_bytes() == other


def test_adoption_never_replaces_a_competing_part(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    dest = tmp_path / "weights.bin"
    token = "0123456789abcdef"
    dead = dest.with_name(f"{dest.name}{fetch.PART_INFIX}{token}")
    mine = tmp_path / "competing-part"
    dead.write_bytes(b"old")
    mine.write_bytes(b"competitor")
    entry = ArtifactFile("weights.bin", 100, hashlib.sha256(b"model").hexdigest())
    # Test double selects POSIX publication; os.link itself is real on the runner.
    monkeypatch.setattr(fetch, "os", SimpleNamespace(name="posix", link=os.link, path=os.path))
    with pytest.raises(ArtifactError, match="part already exists"):
        fetch._adopt_dead_part(dest, mine, entry, token)
    assert mine.read_bytes() == b"competitor"
    assert dead.read_bytes() == b"old"


@pytest.mark.parametrize("replace_source", [False, True])
def test_claim_restore_preserves_both_files_if_link_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, replace_source: bool
) -> None:
    seized, claim, rival = (tmp_path / name for name in ("seized", "claim", "rival"))
    seized.write_bytes(b"original")
    rival.write_bytes(b"rival")

    def link_then_replace(src: Path, dst: Path) -> None:
        os.link(src, dst)
        os.replace(rival, seized if replace_source else claim)

    monkeypatch.setattr(fetch, "os", SimpleNamespace(link=link_then_replace, path=os.path))
    fetch._put_back(seized, claim)
    assert seized.read_bytes() == (b"rival" if replace_source else b"original")
    assert claim.read_bytes() == (b"original" if replace_source else b"rival")


@pytest.mark.parametrize("replace_source", [False, True])
def test_adoption_preserves_both_files_if_link_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, replace_source: bool
) -> None:
    dest = tmp_path / "weights.bin"
    token = "0123456789abcdef"
    dead = dest.with_name(f"{dest.name}{fetch.PART_INFIX}{token}")
    mine, rival = tmp_path / "mine", tmp_path / "rival"
    dead.write_bytes(b"original")
    rival.write_bytes(b"rival")
    entry = ArtifactFile("weights.bin", 100, hashlib.sha256(b"model").hexdigest())

    def link_then_replace(src: Path, dst: Path) -> None:
        os.link(src, dst)
        os.replace(rival, dead if replace_source else mine)

    monkeypatch.setattr(fetch, "os", SimpleNamespace(name="posix", link=link_then_replace, path=os.path))
    with pytest.raises(ArtifactError, match="adopted download part changed"):
        fetch._adopt_dead_part(dest, mine, entry, token)
    assert dead.read_bytes() == (b"rival" if replace_source else b"original")
    assert mine.read_bytes() == (b"original" if replace_source else b"rival")
