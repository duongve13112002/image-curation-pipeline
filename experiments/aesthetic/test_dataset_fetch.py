"""Dataset orchestration tests using a labelled loopback file-server double."""

import hashlib
import io
import json
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

import pytest

from experiments.aesthetic.bounded import stop_server
from experiments.aesthetic.dataset_fetch import _extract_zip, fetch_datasets


def test_download_extract_budget_and_server_double(tmp_path: Path) -> None:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr("nested/image.txt", "sample")
    payload = data.getvalue()
    seen: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            seen.append(self.path)
            self.send_response(200)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format: str, *args: Any) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    root = tmp_path / "data" / "datasets"
    root.mkdir(parents=True)
    ledger = root / "ledger.json"
    entry = {
        "category": "dataset",
        "path": root / "tiny.zip",
        "url": "https://example.org/tiny.zip",
        "revision": "a" * 40,
        "filename": "tiny.zip",
        "size": len(payload),
        "sha256": hashlib.sha256(payload).hexdigest(),
    }
    settings = {
        "budget_bytes": len(payload),
        "extract_budget_bytes": 1000,
        "workers": 2,
        "retries": 0,
        "timeout_seconds": 5,
        "chunk_bytes": 7,
    }

    def opener(request: Request, timeout: float) -> Any:
        local = Request(
            f"http://127.0.0.1:{server.server_port}/fixture", headers=dict(request.header_items())
        )
        return urlopen(local, timeout=timeout)

    try:
        result = fetch_datasets(tmp_path, [entry], settings, ledger, opener=opener)
        assert (result[0] / "nested" / "image.txt").read_text() == "sample"
        assert not (root / "tiny.zip").exists()
        assert json.loads(ledger.read_text())["reserved_bytes"] == len(payload)
        assert seen == ["/fixture"]
        assert fetch_datasets(tmp_path, [entry], settings, ledger, opener=opener) == result
        assert seen == ["/fixture"]
        entry = dict(entry, path=root / "other.zip", filename="other.zip")
        with pytest.raises(ValueError, match="budget"):
            fetch_datasets(tmp_path, [entry], settings, ledger, opener=opener)
        assert seen == ["/fixture"]
    finally:
        stop_server(server, thread, 30)


@pytest.mark.parametrize("entry", ["../escape", "/absolute", "dir/../../escape"])
def test_extraction_refuses_path_escape(tmp_path: Path, entry: str) -> None:
    archive = tmp_path / "bad.zip"
    with zipfile.ZipFile(archive, "w") as output:
        output.writestr(entry, "content")
    with pytest.raises(ValueError, match="unsafe"):
        _extract_zip(archive, tmp_path / "out", 100, {})
    assert not (tmp_path / "out").exists()
    assert not (tmp_path / "escape").exists()


def test_extraction_refuses_expanded_size_over_budget(tmp_path: Path) -> None:
    archive = tmp_path / "big.zip"
    with zipfile.ZipFile(archive, "w") as output:
        output.writestr("item", "too big")
    with pytest.raises(ValueError, match="extraction budget"):
        _extract_zip(archive, tmp_path / "out", 2, {})
    assert archive.is_file()
