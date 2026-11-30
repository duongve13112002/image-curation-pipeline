"""Pinned download helper tests with an in-memory HTTP double."""

import hashlib
import io
import json
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

import pytest

from curation.embedding_eval.aigc_fetch import _HttpsRedirectHandler, fetch_files, resolve_dataset
from curation.embedding_eval.aigc_offline import FilePlan, plan_fetch


class FakeResponse(io.BytesIO):
    status = 200


@pytest.mark.parametrize(
    ("field", "valid", "invalid"),
    [
        ("url", "https://example.invalid/alternate", "http://example.invalid/file"),
        ("revision", "alternate-revision", ""),
        ("licence", "alternate-licence", ""),
        ("filename", "alternate.bin", "../escape"),
        ("size", 6, 0),
        ("sha256", hashlib.sha256(b"longer").hexdigest(), "not-a-sha256"),
    ],
)
def test_each_file_metadata_override_is_recorded_and_invalid_value_refused(
    tmp_path: Path, field: str, valid: Any, invalid: Any
) -> None:
    target = tmp_path / "data/datasets/pilot"
    target.mkdir(parents=True)
    original = b"data"
    plan = FilePlan(
        "https://example.invalid/file",
        "revision",
        "licence",
        "file.bin",
        4,
        hashlib.sha256(original).hexdigest(),
    )
    body = b"longer" if field in {"size", "sha256"} else original
    overrides = {field: valid}
    if field in {"size", "sha256"}:
        overrides.update(size=len(body), sha256=hashlib.sha256(body).hexdigest())
    changed = replace(plan, **overrides)
    with pytest.raises(ValueError):
        plan_fetch([replace(plan, **{field: invalid})], 100)
    fetch_files(
        tmp_path,
        "data/datasets/pilot",
        [changed],
        100,
        timeout=1,
        chunk_bytes=3,
        dry_run=False,
        opener=lambda *_args, **_kwargs: FakeResponse(body),
    )
    assert (target / changed.filename).read_bytes() == body
    assert json.loads((target / "provenance.json").read_text(encoding="utf-8")) == [asdict(changed)]


def test_resolve_pins_revision_lfs_hash_and_refuses_size_change() -> None:
    from types import SimpleNamespace

    class FakeApi:
        def dataset_info(self, repo_id: str, **kwargs: object) -> object:
            assert repo_id == "org/set"
            assert kwargs["token"] is False and kwargs["files_metadata"] is True
            assert kwargs["timeout"] == 3
            sibling = SimpleNamespace(rfilename="data/file.zip", size=4, lfs=SimpleNamespace(sha256="a" * 64))
            return SimpleNamespace(sha="b" * 40, siblings=[sibling])

    files = resolve_dataset(FakeApi(), "org/set", "cc0-1.0", {"data/file.zip": 4}, timeout=3)
    assert files[0].revision == "b" * 40
    assert files[0].sha256 == "a" * 64
    assert files[0].size == 4
    with pytest.raises(ValueError, match="size"):
        resolve_dataset(FakeApi(), "org/set", "cc0-1.0", {"data/file.zip": 5}, timeout=3)


def test_dataset_identity_and_licence_override_resolution() -> None:
    from types import SimpleNamespace

    class FakeApi:
        def dataset_info(self, repo_id: str, **_kwargs: object) -> object:
            assert repo_id == "alternate/dataset"
            sibling = SimpleNamespace(
                rfilename="folder/alternate.zip", size=3, lfs=SimpleNamespace(sha256="c" * 64)
            )
            return SimpleNamespace(sha="d" * 40, siblings=[sibling])

    result = resolve_dataset(
        FakeApi(), "alternate/dataset", "alternate-licence", {"folder/alternate.zip": 3}, timeout=4
    )
    assert result[0].licence == "alternate-licence"
    assert result[0].revision == "d" * 40
    assert "/alternate/dataset/" in result[0].url and result[0].filename == "alternate.zip"
    for repo_id, licence, files in (
        ("bad", "licence", {"a": 1}),
        ("org/set", "", {"a": 1}),
        ("org/set", "licence", {}),
    ):
        with pytest.raises(ValueError, match="identity"):
            resolve_dataset(FakeApi(), repo_id, licence, files, timeout=4)


def test_transfer_chunk_and_timeout_overrides_are_used(tmp_path: Path) -> None:
    target = tmp_path / "data/datasets/pilot"
    target.mkdir(parents=True)
    body = b"abcdef"
    item = FilePlan(
        "https://example.invalid/file", "rev", "license", "file", 6, hashlib.sha256(body).hexdigest()
    )
    observed: list[int] = []

    class RecordingResponse(FakeResponse):
        def read(self, size: int | None = -1) -> bytes:
            assert size is not None
            observed.append(size)
            return super().read(size)

    def opener(*_args: object, **kwargs: object) -> RecordingResponse:
        assert kwargs["timeout"] == 7
        return RecordingResponse(body)

    fetch_files(
        tmp_path, "data/datasets/pilot", [item], 10, timeout=7, chunk_bytes=3, dry_run=False, opener=opener
    )
    assert observed and set(observed) == {3}
    for timeout, chunk in ((0, 3), (7, 0)):
        with pytest.raises(ValueError):
            fetch_files(
                tmp_path, "data/datasets/pilot", [item], 10, timeout=timeout, chunk_bytes=chunk, dry_run=True
            )


def test_resume_partial_and_never_refetch_verified_file(tmp_path: Path) -> None:
    target = tmp_path / "data" / "datasets" / "pilot"
    target.mkdir(parents=True)
    body = b"abcd"
    item = FilePlan(
        "https://example.invalid/rev/file", "rev", "licence", "file", 4, hashlib.sha256(body).hexdigest()
    )

    class Interrupted(FakeResponse):
        def read(self, size: int | None = -1) -> bytes:
            if self.tell() >= 2:
                raise OSError("interrupted")
            return super().read(size)

    with pytest.raises(OSError, match="interrupted"):
        fetch_files(
            tmp_path,
            "data/datasets/pilot",
            [item],
            8,
            timeout=1,
            chunk_bytes=2,
            dry_run=False,
            opener=lambda *_a, **_k: Interrupted(body),
        )
    assert (target / "file.part").read_bytes() == b"ab"

    class Partial(FakeResponse):
        status = 206
        headers = {"Content-Range": "bytes 2-3/4"}

    def resume(request: object, **_kwargs: object) -> Partial:
        assert request.get_header("Range") == "bytes=2-"  # type: ignore[attr-defined]
        return Partial(b"cd")

    fetch_files(
        tmp_path, "data/datasets/pilot", [item], 8, timeout=1, chunk_bytes=2, dry_run=False, opener=resume
    )
    assert (target / "file").read_bytes() == body
    fetch_files(
        tmp_path,
        "data/datasets/pilot",
        [item],
        8,
        timeout=1,
        chunk_bytes=2,
        dry_run=False,
        opener=lambda *_a, **_k: pytest.fail("verified file must not be fetched"),
    )


def test_dry_run_and_pinned_provenance(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    target = tmp_path / "data" / "datasets" / "pilot"
    target.mkdir(parents=True)
    body = b"synthetic image bytes"
    digest = hashlib.sha256(body).hexdigest()
    item = FilePlan(
        "https://example.invalid/revision/file", "revision", "license: test", "file", len(body), digest
    )

    def opener(*args: object, **kwargs: object) -> FakeResponse:
        return FakeResponse(body)

    fetch_files(
        tmp_path, "data/datasets/pilot", [item], 1000, timeout=2, chunk_bytes=4, dry_run=True, opener=opener
    )
    assert "file" in capsys.readouterr().out
    assert not list(target.iterdir())
    fetch_files(
        tmp_path, "data/datasets/pilot", [item], 1000, timeout=2, chunk_bytes=4, dry_run=False, opener=opener
    )
    assert (target / "file").read_bytes() == body
    assert json.loads((target / "provenance.json").read_text(encoding="utf-8"))[0]["sha256"] == digest


def test_download_failure_does_not_publish(tmp_path: Path) -> None:
    target = tmp_path / "data" / "datasets" / "pilot"
    target.mkdir(parents=True)
    item = FilePlan("https://example.invalid/revision/file", "revision", "license: test", "file", 4, "a" * 64)
    with pytest.raises(ValueError):
        fetch_files(
            tmp_path,
            "data/datasets/pilot",
            [item],
            4,
            timeout=2,
            chunk_bytes=4,
            dry_run=False,
            opener=lambda *_a, **_k: FakeResponse(b"test"),
        )
    assert not (target / "file").exists()
    assert not (target / "provenance.json").exists()


def test_over_budget_prints_plan_and_never_opens_network(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "data" / "datasets" / "pilot").mkdir(parents=True)
    item = FilePlan("https://example.invalid/revision/file", "revision", "license", "file", 5, "a" * 64)
    with pytest.raises(ValueError, match="budget"):
        fetch_files(
            tmp_path,
            "data/datasets/pilot",
            [item],
            4,
            timeout=1,
            chunk_bytes=2,
            dry_run=True,
            opener=lambda *_a, **_k: pytest.fail("network must not be opened"),
        )
    assert "5 bytes" in capsys.readouterr().out


def test_redirect_rejects_http() -> None:
    with pytest.raises(ValueError, match="HTTPS"):
        _HttpsRedirectHandler().redirect_request(None, None, 302, "Found", {}, "http://example.invalid")


def test_ledger_rejects_changed_budget(tmp_path: Path) -> None:
    target = tmp_path / "data/datasets/pilot"
    target.mkdir(parents=True)
    body = b"test"
    item = FilePlan(
        "https://example.invalid/file", "revision", "license", "file", 4, hashlib.sha256(body).hexdigest()
    )
    kwargs: dict[str, Any] = dict(
        timeout=1, chunk_bytes=4, dry_run=False, opener=lambda *_a, **_k: FakeResponse(body)
    )
    fetch_files(tmp_path, "data/datasets/pilot", [item], 8, **kwargs)
    assert json.loads((target / "transfer-ledger.json").read_text())["budget_bytes"] == 8
    with pytest.raises(ValueError, match="budget mismatch"):
        fetch_files(tmp_path, "data/datasets/pilot", [item], 9, **kwargs)
