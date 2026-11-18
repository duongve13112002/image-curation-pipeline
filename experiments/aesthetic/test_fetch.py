import hashlib
import io
from pathlib import Path
from typing import Any
from urllib.request import Request

import pytest

from experiments.aesthetic.fetch import fetch
from experiments.aesthetic.manifest import Artifact


class Response(io.BytesIO):
    def __init__(self, payload: bytes, status: int, headers: dict[str, str]) -> None:
        super().__init__(payload)
        self.status = status
        self.headers = headers


class InterruptedResponse(Response):
    def read(self, size: int | None = -1) -> bytes:
        if self.tell() >= 4:
            raise OSError("simulated interrupted connection")
        return super().read(size)


def test_resume_and_checksum_refusal(tmp_path: Path) -> None:
    payload = b"abcdefghij"
    artifact = Artifact(
        "https://example.org/data", "a" * 40, "data.bin", len(payload), hashlib.sha256(payload).hexdigest()
    )
    with pytest.raises(OSError, match="simulated"):
        fetch(
            artifact,
            tmp_path,
            timeout=3,
            chunk_bytes=2,
            opener=lambda req, timeout: InterruptedResponse(payload, 200, {}),
        )
    assert (tmp_path / "data.bin.part").read_bytes() == payload[:4]

    def resumed(request: Request, timeout: float) -> Any:
        assert timeout == 3
        assert request.get_header("Range") == "bytes=4-"
        return Response(payload[4:], 206, {"Content-Range": "bytes 4-9/10"})

    assert fetch(artifact, tmp_path, timeout=3, chunk_bytes=2, opener=resumed).read_bytes() == payload
    bad = Artifact(artifact.url, artifact.revision, "bad.bin", len(payload), "0" * 64)
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        fetch(bad, tmp_path, timeout=3, chunk_bytes=2, opener=lambda req, timeout: Response(payload, 200, {}))
    assert not (tmp_path / "bad.bin").exists()
