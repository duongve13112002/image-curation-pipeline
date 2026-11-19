import json
from pathlib import Path
from typing import Any, cast

import pytest

from experiments.aesthetic.profile import load_profile


@pytest.mark.parametrize("value", ["float32", "float16"])
def test_storage_dtype_accepts_each_arrow_native_value(tmp_path: Path, value: str) -> None:
    data = _ready_profile()
    data["embedding"]["storage_dtype"] = value
    path = tmp_path / "profile.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    assert load_profile(path, tmp_path)["embedding"]["storage_dtype"] == value


@pytest.mark.parametrize("value", ["float64", "bfloat16", "FLOAT16", "", 16, None, ["float16"]])
def test_storage_dtype_refuses_unknown_values(tmp_path: Path, value: object) -> None:
    data = _ready_profile()
    data["embedding"]["storage_dtype"] = value
    path = tmp_path / "profile.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="storage_dtype"):
        load_profile(path, tmp_path)


def test_storage_dtype_has_no_silent_default(tmp_path: Path) -> None:
    data = _ready_profile()
    del data["embedding"]["storage_dtype"]
    path = tmp_path / "profile.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="storage_dtype"):
        load_profile(path, tmp_path)


def _load_scoring(tmp_path: Path, **changes: object) -> dict[str, Any]:
    data = _ready_profile()
    data["scoring"].update(changes)
    path = tmp_path / "profile.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return load_profile(path, tmp_path)


def test_embedding_table_sha256_accepts_null_and_a_digest_for_embedding_candidates(tmp_path: Path) -> None:
    assert _load_scoring(tmp_path)["scoring"]["embedding_table_sha256"] is None
    assert (
        _load_scoring(tmp_path, embedding_table_sha256="a" * 64)["scoring"]["embedding_table_sha256"]
        == "a" * 64
    )


@pytest.mark.parametrize("value", ["A" * 64, "a" * 63, "a" * 65, "", 5, ["a" * 64], "sha256:" + "a" * 64])
def test_embedding_table_sha256_refuses_malformed_values(tmp_path: Path, value: object) -> None:
    with pytest.raises(ValueError, match="embedding_table_sha256"):
        _load_scoring(tmp_path, embedding_table_sha256=value)


def test_embedding_table_sha256_must_be_null_without_embeddings(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="without embeddings"):
        _load_scoring(tmp_path, candidate=4, embedding_table_sha256="a" * 64)


def test_embedding_table_sha256_has_no_silent_default(tmp_path: Path) -> None:
    data = _ready_profile()
    del data["scoring"]["embedding_table_sha256"]
    path = tmp_path / "profile.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="embedding_table_sha256"):
        load_profile(path, tmp_path)


def test_profile_rejects_unpinned_example(tmp_path: Path) -> None:
    example = Path(__file__).with_name("profile.example.json")
    path = tmp_path / "profile.json"
    path.write_text(example.read_text(encoding="utf-8"), encoding="utf-8")
    with pytest.raises(ValueError):
        load_profile(path, tmp_path)


def _ready_profile() -> dict[str, Any]:
    example = Path(__file__).with_name("profile.example.json")
    data = json.loads(example.read_text(encoding="utf-8"))
    for name in ("vlm", "qjudger"):
        data[name].update(endpoint="http://localhost:1234/v1", model="local")
    data["vlm"].update(
        prompt="score",
        fallback_prompt="choose",
        swap_prompt="score, reversed order",
        swap_fallback_prompt="choose, reversed order",
    )
    data["metrics"] = {"human_low_cut": 2.0, "flag_cut": 3.0}
    data["artifacts"] = [
        {
            "id": name,
            "path": f"models/aesthetic/{name}/x.bin",
            "revision": "a" * 40,
            "filename": "x.bin",
            "size": 8,
            "sha256": "b" * 64,
            "url": "https://example.org/x",
            "category": "model",
        }
        for name in ("siglip2", "laion", "v25")
    ]
    data["models"] = {name: [name] for name in ("siglip2", "laion", "v25")}
    data["embedding"]["artifact_ids"] = ["siglip2"]
    data["scoring"]["leak_source"] = "fixture"
    return cast(dict[str, Any], data)


def test_profile_overrides_and_missing_setting(tmp_path: Path) -> None:
    data = _ready_profile()
    data["runtime"]["batch_size"] = 7
    path = tmp_path / "profile.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    assert load_profile(path, tmp_path)["runtime"]["batch_size"] == 7
    del data["runtime"]["batch_size"]
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError):
        load_profile(path, tmp_path)


def test_qjudger_preparation_overrides_and_refusal(tmp_path: Path) -> None:
    data = _ready_profile()
    data["qjudger"].update(image_mode="keep_ratio_max_side", image_max_side=256, top_p=0.8)
    path = tmp_path / "profile.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    result = load_profile(path, tmp_path)["qjudger"]
    assert (result["image_mode"], result["image_max_side"], result["top_p"]) == (
        "keep_ratio_max_side",
        256,
        0.8,
    )
    for key, value in (
        ("image_mode", "other"),
        ("image_max_side", 0),
        ("top_p", 2),
        ("repetition_penalty", 0),
        ("prompt_sha256", "wrong"),
        ("image_format", "other"),
        ("jpeg_quality", 101),
    ):
        invalid = _ready_profile()
        invalid["qjudger"][key] = value
        path.write_text(json.dumps(invalid), encoding="utf-8")
        with pytest.raises(ValueError):
            load_profile(path, tmp_path)


def test_candidate_bindings_override_and_refusals(tmp_path: Path) -> None:
    data = _ready_profile()
    head = dict(data["artifacts"][1])
    head.update(id="head", path="models/aesthetic/head/x.bin")
    data["artifacts"].append(head)
    data["models"]["laion"] = ["laion", "head"]
    data["embedding"].update(tower_kind="clip", artifact_ids=["laion"])
    data["scoring"].update(candidate=2, head_artifact_id="head")
    path = tmp_path / "profile.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    assert load_profile(path, tmp_path)["scoring"]["candidate"] == 2
    data["embedding"]["tower_kind"] = "siglip"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="incompatible"):
        load_profile(path, tmp_path)
    data["embedding"]["tower_kind"] = "clip"
    data["scoring"]["head_artifact_id"] = "laion"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="distinct"):
        load_profile(path, tmp_path)


def test_profile_refuses_missing_nested_fields(tmp_path: Path) -> None:
    path = tmp_path / "profile.json"
    reference = _ready_profile()
    for section in (
        "paths",
        "download",
        "head",
        "runtime",
        "embedding",
        "scoring",
        "vlm",
        "qjudger",
        "metrics",
        "models",
    ):
        for key in reference[section]:
            data = _ready_profile()
            del data[section][key]
            path.write_text(json.dumps(data), encoding="utf-8")
            with pytest.raises(ValueError):
                load_profile(path, tmp_path)
    for key in reference["artifacts"][0]:
        data = _ready_profile()
        del data["artifacts"][0][key]
        path.write_text(json.dumps(data), encoding="utf-8")
        with pytest.raises(ValueError):
            load_profile(path, tmp_path)


def test_profile_refuses_unsafe_budget_precision_and_missing_model(tmp_path: Path) -> None:
    path = tmp_path / "profile.json"
    for section, key, value in [
        ("download", "budget_bytes", 20_000_000_001),
        ("runtime", "precision", "invalid"),
        ("models", "v25", ["unlisted"]),
        ("vlm", "thinking", True),
        ("qjudger", "thinking", True),
        ("qjudger", "provider", "other"),
    ]:
        data = _ready_profile()
        data[section][key] = value
        path.write_text(json.dumps(data), encoding="utf-8")
        with pytest.raises(ValueError):
            load_profile(path, tmp_path)
    data = _ready_profile()
    data["artifacts"][0]["path"] = "other/x.bin"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="storage root"):
        load_profile(path, tmp_path)
