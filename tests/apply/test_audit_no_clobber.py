"""F-023, R-002: a fallback publication must preserve a competing destination."""

import os
from types import SimpleNamespace

import pytest

from curation.apply import fsops


def test_fallback_does_not_overwrite_competitor(tmp_path, monkeypatch):
    part, dest, other = (tmp_path / n for n in ("part", "destination", "other"))
    part.write_bytes(b"our bytes")
    other.write_bytes(b"foreign bytes")

    def compete(*_):
        os.replace(other, dest)
        return "exists"

    # Test double: schedule the competitor at the atomic publication boundary.
    fake_os = SimpleNamespace(
        name="posix",
        O_CREAT=os.O_CREAT,
        O_EXCL=os.O_EXCL,
        O_WRONLY=os.O_WRONLY,
        open=os.open,
        close=os.close,
        replace=os.replace,
    )
    monkeypatch.setattr(fsops, "os", fake_os)
    monkeypatch.setattr(fsops, "hard_link", compete)
    assert fsops.publish(part, dest) is False
    assert dest.read_bytes() == b"foreign bytes"
    assert part.read_bytes() == b"our bytes"


def test_unsupported_hard_links_refuse_without_placeholder(tmp_path, monkeypatch):
    part, dest = tmp_path / "part", tmp_path / "destination"
    part.write_bytes(b"our bytes")
    monkeypatch.setattr(fsops, "os", SimpleNamespace(name="posix"))
    monkeypatch.setattr(fsops, "hard_link", lambda *_: "unsupported")
    with pytest.raises(OSError):
        fsops.publish(part, dest)
    assert part.read_bytes() == b"our bytes"
    assert not dest.exists()
