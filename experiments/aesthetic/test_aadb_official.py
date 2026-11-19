"""AADB official-label reader, its profile keys and the plain-file fetch (synthetic MAT v5 fixtures, no network)."""

import hashlib
import json
import math
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from scipy.io import savemat

from experiments.aesthetic.bounded import stop_server
from experiments.aesthetic.dataset_fetch import fetch_datasets
from experiments.aesthetic.dataset_profile import load_aadb_profile
from experiments.aesthetic.datasets import aadb_name, aadb_score, read_aadb_official

PROPERTY = settings(derandomize=True, max_examples=200, deadline=None)


def _write_mat(path: Path, names: list[str], scores: list[float], **extra: Any) -> None:
    cells = np.empty((1, len(names)), dtype=object)
    for index, name in enumerate(names):
        cells[0, index] = np.array([name])
    savemat(path, {"testNameList": cells, "testScore": np.array([scores]), **extra})


def test_reader_layout_override_and_refusals(tmp_path: Path) -> None:
    path = tmp_path / "info.mat"
    _write_mat(path, ["a.jpg", "b.jpg"], [0.25, 0.75])
    rows = read_aadb_official(path, group="g1", score_min=0.0, score_max=1.0)
    assert [(r.identity, r.score, r.themes, r.split) for r in rows] == [
        ("a.jpg", 0.25, ("g1",), "test"),
        ("b.jpg", 0.75, ("g1",), "test"),
    ]
    assert read_aadb_official(path, group="other", score_min=0.0, score_max=0.5 + 0.25)[0].themes == (
        "other",
    )
    with pytest.raises(ValueError, match="outside the declared range"):
        read_aadb_official(path, group="g", score_min=0.0, score_max=0.5)
    with pytest.raises(ValueError, match="group"):
        read_aadb_official(path, group="", score_min=0.0, score_max=1.0)
    _write_mat(path, ["a.jpg", "a.jpg"], [0.1, 0.2])
    with pytest.raises(ValueError, match="unique"):
        read_aadb_official(path, group="g", score_min=0.0, score_max=1.0)
    savemat(path, {"testScore": np.array([[0.1]])})
    with pytest.raises(ValueError, match="testNameList"):
        read_aadb_official(path, group="g", score_min=0.0, score_max=1.0)
    cells = np.empty((1, 2), dtype=object)
    cells[0, 0], cells[0, 1] = np.array(["a.jpg"]), np.array(["b.jpg"])
    savemat(path, {"testNameList": cells, "testScore": np.array([[0.1]])})
    with pytest.raises(ValueError, match="counts differ"):
        read_aadb_official(path, group="g", score_min=0.0, score_max=1.0)
    _write_mat(path, [], [])
    with pytest.raises(ValueError):
        read_aadb_official(path, group="g", score_min=0.0, score_max=1.0)


@PROPERTY
@given(st.text(min_size=1, max_size=40))
def test_name_parser_accepts_only_plain_names(name: str) -> None:
    plain = name == name.strip() and not any(c in name for c in "/\\:") and name not in {".", ".."}
    if plain:
        assert aadb_name(name) == name
        assert aadb_name(np.array([name])) == name
    else:
        with pytest.raises(ValueError):
            aadb_name(name)


@PROPERTY
@given(st.floats(allow_nan=True, allow_infinity=True), st.floats(-5, 5), st.floats(0.001, 5))
def test_score_parser_respects_the_declared_range(value: float, low: float, width: float) -> None:
    high = low + width
    if math.isfinite(value) and low <= value <= high:
        assert aadb_score(value, low, high) == value
        assert aadb_score(np.array([[value]]), low, high) == value
    else:
        with pytest.raises(ValueError):
            aadb_score(value, low, high)


def test_score_parser_refuses_bad_shapes_and_ranges() -> None:
    for bad in (np.array([0.1, 0.2]), "0.5", True, None):
        with pytest.raises(ValueError):
            aadb_score(bad, 0.0, 1.0)
    for low, high in ((1.0, 1.0), (2.0, 1.0), (math.nan, 1.0), (0.0, math.inf)):
        with pytest.raises(ValueError, match="min below max"):
            aadb_score(1.0, low, high)
    with pytest.raises(ValueError):
        aadb_name(np.array(["a.jpg", "b.jpg"]))


def test_aadb_profile_override_and_refusals(tmp_path: Path) -> None:
    path = tmp_path / "aadb.json"
    good = {"labels": "data/AADBinfo.mat", "group": "grp", "score_min": 1, "score_max": 10.5}
    path.write_text(json.dumps(good), encoding="utf-8")
    profile = load_aadb_profile(path, tmp_path)
    assert (profile.group, profile.score_min, profile.score_max) == ("grp", 1.0, 10.5)
    assert profile.labels == tmp_path / "data" / "AADBinfo.mat"
    for change in (
        {"labels": "../outside"},
        {"labels": "/abs/x.mat"},
        {"labels": ""},
        {"group": ""},
        {"group": 3},
        {"score_min": True},
        {"score_min": "0"},
        {"score_max": 1},
        {"score_max": float("inf")},
    ):
        path.write_text(json.dumps({**good, **change}), encoding="utf-8")
        with pytest.raises(ValueError):
            load_aadb_profile(path, tmp_path)
    for broken in ({k: v for k, v in good.items() if k != "group"}, {**good, "seed": 1}):
        path.write_text(json.dumps(broken), encoding="utf-8")
        with pytest.raises(ValueError, match="exactly"):
            load_aadb_profile(path, tmp_path)
    path.write_text('{"labels":"d","group":"g","group":"h","score_min":0,"score_max":1}', encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate"):
        load_aadb_profile(path, tmp_path)


def test_plain_label_file_is_fetched_verified_and_kept(tmp_path: Path) -> None:
    payload = b"MATLAB 5.0 MAT-file, synthetic"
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
    (root / "labels").mkdir(parents=True)
    entry: dict[str, Any] = {
        "category": "dataset",
        "path": root / "labels" / "AADBinfo.mat",
        "url": "https://example.org/AADBinfo.mat",
        "revision": "b" * 40,
        "filename": "AADBinfo.mat",
        "size": len(payload),
        "sha256": hashlib.sha256(payload).hexdigest(),
    }
    settings_ = {
        "budget_bytes": 10 * len(payload),
        "extract_budget_bytes": 10,
        "workers": 1,
        "retries": 0,
        "timeout_seconds": 5,
        "chunk_bytes": 8,
    }

    def opener(request: Request, timeout: float) -> Any:
        return urlopen(f"http://127.0.0.1:{server.server_port}/f", timeout=timeout)

    try:
        ledger = root / "ledger.json"
        assert fetch_datasets(tmp_path, [entry], settings_, ledger, opener=opener) == [entry["path"]]
        assert entry["path"].read_bytes() == payload
        assert fetch_datasets(tmp_path, [entry], settings_, ledger, opener=opener) == [entry["path"]]
        assert seen == ["/f"]  # the second call verified the file and sent nothing
        assert json.loads(ledger.read_text())["reserved_bytes"] == len(payload)
        entry["path"].write_bytes(b"tampered")
        with pytest.raises(ValueError, match="mismatch"):
            fetch_datasets(tmp_path, [entry], settings_, ledger, opener=opener)
        entry["path"].unlink()
        bad = dict(entry, sha256="0" * 64)
        with pytest.raises(ValueError, match="mismatch"):
            fetch_datasets(tmp_path, [bad], settings_, ledger, opener=opener)
        assert not entry["path"].exists()
    finally:
        stop_server(server, thread, 30)
