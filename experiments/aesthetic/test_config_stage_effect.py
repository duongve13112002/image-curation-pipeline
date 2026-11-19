"""Behavioral override-effect tests for the embed, fit and score stages (labelled doubles, CPU only).

Every case builds two fresh worlds, runs the real stage with a baseline and with one profile field
overridden, and requires the recorded observation (calls, arguments, outputs, errors) to differ in the
way the field means. Hash sensitivity is not used as evidence here.
"""

import dataclasses
import json
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

pytest.importorskip("torch")  # absent from the CPU CI profile
pytest.importorskip("transformers")
import torch
from PIL import Image as PILImage

import experiments.aesthetic.score_cli as score_mod
from experiments.aesthetic import head as head_mod
from experiments.aesthetic import local_models, towers
from experiments.aesthetic.embed_cli import embed_profile
from experiments.aesthetic.fit_cli import fit_profile_head
from experiments.aesthetic.locking import file_digest
from experiments.aesthetic.qjudger_client import JudgeResult
from experiments.aesthetic.score_cli import score_profile
from experiments.aesthetic.stage_harness import (
    Concurrency,
    Stop,
    World,
    build_tower,
    make_world,
    read_sizes,
)
from experiments.aesthetic.vlm_fit import ScoreKey
from experiments.aesthetic.vlm_pipeline import PipelineVlm, effective_max_tokens, require_matching_vlm


@pytest.fixture(scope="module")
def tower(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build_tower(tmp_path_factory.mktemp("tower"))


Mutation = Callable[[World], None]

# The unpatched functions, captured once so that spies of one run never wrap those of an earlier run.
_REAL = SimpleNamespace(
    enforce=towers.enforce_vram_budget,
    load=local_models.load_local_tower,
    features=towers.image_features,
    digest=file_digest,
    open=PILImage.open,
    as_tensor=torch.as_tensor,
    read_bytes=Path.read_bytes,
)


def _frozen(rec: dict[str, Any]) -> dict[str, Any]:
    """Copy the collections so an earlier run's still-installed spies cannot add to this observation."""
    return {
        k: list(v) if isinstance(v, list) else set(v) if isinstance(v, set) else v for k, v in rec.items()
    }


def _count(path: Path) -> int:
    return len(list(path.glob("*.parquet")))


def run_embed(w: World, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    rec: dict[str, Any] = {"enforce": [], "load": [], "batches": [], "digest_chunks": set(), "dtype": None}
    pool = Concurrency()
    real_enforce, real_load, real_features, real_digest = (
        _REAL.enforce,
        _REAL.load,
        _REAL.features,
        _REAL.digest,
    )

    def enforce(device: str, budget: int) -> None:
        rec["enforce"].append((device, budget))
        if device.startswith("cuda"):
            raise Stop  # double of the absent GPU
        real_enforce(device, budget)

    def load(directory: Path, entries: list[dict[str, Any]], **kw: Any) -> Any:
        rec["load"].append({k: kw[k] for k in ("kind", "device", "precision", "cache_dir", "chunk_bytes")})
        if kw["kind"] != "siglip":
            raise Stop  # the tiny local tower is SigLIP only
        model, processor = real_load(directory, entries, **kw)
        rec["dtype"] = str(next(model.parameters()).dtype)
        return model, processor

    def features(model: Any, processor: Any, images: Any, **kw: Any) -> Any:
        rec["batches"].append(len(images))
        return real_features(model, processor, images, **kw)

    def digest(path: Path, chunk: int) -> str:
        rec["digest_chunks"].add(chunk)
        return str(real_digest(path, chunk))

    target = "experiments.aesthetic.embed_cli."
    monkeypatch.setattr(target + "enforce_vram_budget", enforce)
    monkeypatch.setattr(target + "load_local_tower", load)
    monkeypatch.setattr(target + "image_features", features)
    monkeypatch.setattr(target + "file_digest", pool.wrap(digest, lambda path, chunk: path.suffix == ".png"))
    try:
        result = embed_profile(w.p, w.profile_path)
        rec["result"] = result
        rec["rows"] = [
            (row["identity"], row["score"], [round(x, 5) for x in row["embedding"]])
            for row in pq.read_table(result).to_pylist()
        ]
    except Stop:
        rec["stopped"] = True
    except ValueError as error:
        rec["error"] = str(error)
    rec["peak"] = pool.peak
    rec["shard_dir"] = w.p["paths"]["embedding_shards"]
    rec["shards"] = _count(w.p["paths"]["embedding_shards"]) if rec["shard_dir"].is_dir() else 0
    return _frozen(rec)


def _observe(
    tmp_path: Path, tower: Path, monkeypatch: pytest.MonkeyPatch, name: str, mutate: Mutation | None
) -> dict[str, Any]:
    w = make_world(tmp_path / name, tower)
    if mutate is not None:
        mutate(w)
    return run_embed(w, monkeypatch)


def _runtime(**values: Any) -> Mutation:
    return lambda w: w.p["runtime"].update(values)


def _paths(**values: Any) -> Mutation:
    return lambda w: w.p["paths"].update(values)


def _entry(**values: Any) -> Mutation:
    return lambda w: w.p["artifacts"][0].update(values)


def _alt(name: str) -> Callable[[World], Path]:
    return lambda w: w.base / "state" / name


def _alt_images(w: World) -> None:
    w.p["paths"]["images"] = w.alt_images


def _alt_table(w: World) -> None:
    w.p["paths"]["dataset_table"] = w.alt_table


def _alt_shards(w: World) -> None:
    w.p["paths"]["embedding_shards"] = w.base / "state" / "alt-shards"


def _alt_output(w: World) -> None:
    w.p["paths"]["embedding_table"] = w.base / "state" / "alt-all.parquet"


def _clip(w: World) -> None:
    w.p["embedding"]["tower_kind"] = "clip"


def _drop_artifact_id(w: World) -> None:
    w.p["embedding"]["artifact_ids"] = w.p["embedding"]["artifact_ids"][:-1]


def _rename_artifact(w: World) -> None:
    w.p["artifacts"][0]["id"] = "renamed"


def _missing_file(w: World) -> None:
    entry = w.p["artifacts"][0]
    entry["path"] = entry["path"].with_name("absent.bin")


def _check(field: str, base: dict[str, Any], over: dict[str, Any]) -> None:
    if field == "runtime.batch_size":
        assert base["batches"] == [1] * 8 and over["batches"] == [2] * 4
    elif field == "runtime.shard_size":
        assert (base["shards"], over["shards"]) == (2, 4)
    elif field == "runtime.decode_workers":
        assert base["peak"] == 1 and over["peak"] >= 2
    elif field == "runtime.device":
        assert base["enforce"][0][0] == "cpu" and over["enforce"][0][0] == "cuda:0" and over["stopped"]
    elif field == "runtime.vram_budget_bytes":
        assert base["enforce"][0][1] == 4096 and over["enforce"][0][1] == 8192
    elif field == "runtime.precision":
        assert (base["dtype"], over["dtype"]) == ("torch.float32", "torch.bfloat16")
    elif field == "runtime.max_image_pixels":
        assert "error" not in base and "pixel limit" in over["error"]
    elif field == "download.chunk_bytes":
        assert base["digest_chunks"] == {128} and over["digest_chunks"] == {256}
        assert base["load"][0]["chunk_bytes"] == 128 and over["load"][0]["chunk_bytes"] == 256
    elif field == "paths.cache":
        assert str(over["load"][0]["cache_dir"]).endswith("alt-cache")
        assert not str(base["load"][0]["cache_dir"]).endswith("alt-cache")
    elif field in {"paths.images", "paths.dataset_table"}:
        index = 2 if field == "paths.images" else 1
        assert [row[index] for row in base["rows"]] != [row[index] for row in over["rows"]]
    elif field == "paths.embedding_shards":
        assert over["shard_dir"].name == "alt-shards" and over["shards"] == 2 and base["shards"] == 2
        assert base["shard_dir"].name == "shards"
    elif field == "paths.embedding_table":
        assert base["result"].name == "all.parquet" and over["result"].name == "alt-all.parquet"
    elif field == "embedding.tower_kind":
        assert base["load"][0]["kind"] == "siglip" and over["load"][0]["kind"] == "clip"
    elif field in {
        "embedding.artifact_ids",
        "artifacts.sha256",
        "artifacts.size",
        "artifacts.path",
        "artifacts.id",
        "artifacts.category",
    }:
        assert "error" not in base and over["error"]
        assert over["error"] != base.get("error")
    else:
        raise AssertionError(field)


_CASES: dict[str, Mutation] = {
    "runtime.batch_size": _runtime(batch_size=2),
    "runtime.shard_size": _runtime(shard_size=2),
    "runtime.decode_workers": _runtime(decode_workers=4),
    "runtime.device": _runtime(device="cuda:0"),
    "runtime.vram_budget_bytes": _runtime(vram_budget_bytes=8192),
    "runtime.precision": _runtime(precision="bfloat16"),
    "runtime.max_image_pixels": _runtime(max_image_pixels=100),
    "download.chunk_bytes": lambda w: w.p["download"].update(chunk_bytes=256),
    "paths.cache": lambda w: w.p["paths"].update(cache=w.base / "alt-cache"),
    "paths.images": _alt_images,
    "paths.dataset_table": _alt_table,
    "paths.embedding_shards": _alt_shards,
    "paths.embedding_table": _alt_output,
    "embedding.tower_kind": _clip,
    "embedding.artifact_ids": _drop_artifact_id,
    "artifacts.sha256": _entry(sha256="0" * 64),
    "artifacts.size": lambda w: w.p["artifacts"][0].update(size=w.p["artifacts"][0]["size"] + 1),
    "artifacts.path": _missing_file,
    "artifacts.id": _rename_artifact,
    "artifacts.category": _entry(category="dataset"),
}


@pytest.mark.parametrize("field", sorted(_CASES))
def test_embed_field_override_changes_observed_behavior(
    field: str, tmp_path: Path, tower: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = _observe(tmp_path, tower, monkeypatch, "base", None)
    assert "error" not in base and base["rows"]
    _check(field, base, _observe(tmp_path, tower, monkeypatch, "over", _CASES[field]))


def test_artifact_revision_is_part_of_the_embedding_identity(
    tmp_path: Path, tower: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = make_world(tmp_path / "w", tower)
    assert "error" not in run_embed(w, monkeypatch)
    w.p["artifacts"][0]["revision"] = "b" * 40
    assert "state" in run_embed(w, monkeypatch)["error"]


# ---- fit stage ----------------------------------------------------------------------------------


def _fit_world(base: Path, tower: Path) -> World:
    w = make_world(base, tower)
    rng_rows: list[dict[str, Any]] = []
    for index, split in enumerate(("train",) * 8 + ("tune",) * 4):
        vector = [((index + 1) * (k + 3)) % 7 / 7 for k in range(6)]
        rng_rows.append(
            {"identity": f"i{index}", "split": split, "score": float(sum(vector)), "embedding": vector}
        )
    w.p["paths"]["embedding_table"] = base / "state" / "fit-input.parquet"
    pq.write_table(pa.Table.from_pylist(rng_rows), w.p["paths"]["embedding_table"])
    alt = [dict(row, score=row["score"] * -1.5 + 2) for row in rng_rows]
    pq.write_table(pa.Table.from_pylist(alt), base / "state" / "fit-alt.parquet")
    return w


def run_fit(w: World, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    seen: list[Any] = []
    real = head_mod.fit_head

    def fit(*args: Any) -> Any:
        seen.append(args[4])
        # Double of the absent GPU: train on the CPU but keep the requested device in the settings.
        return real(args[0], args[1], args[2], args[3], dataclasses.replace(args[4], device="cpu"))

    monkeypatch.setattr("experiments.aesthetic.fit_cli.fit_head", fit)
    sizes = read_sizes(monkeypatch)
    out = fit_profile_head(w.p, w.profile_path)
    record = pq.read_table(out).to_pylist()[0]
    return {"record": record, "settings": seen[0], "path": out, "sizes": set(sizes)}


_FIT: dict[str, Callable[[World], None]] = {
    "head.seed": lambda w: w.p["head"].update(seed=6),
    "head.epochs": lambda w: w.p["head"].update(epochs=6),
    "head.learning_rate": lambda w: w.p["head"].update(learning_rate=0.05),
    "head.batch_size": lambda w: w.p["head"].update(batch_size=4),
    "runtime.device": lambda w: w.p["runtime"].update(device="cuda:0"),
    "download.chunk_bytes": lambda w: w.p["download"].update(chunk_bytes=64),
    "paths.embedding_table": lambda w: w.p["paths"].update(
        embedding_table=w.base / "state" / "fit-alt.parquet"
    ),
    "paths.head_artifact": lambda w: w.p["paths"].update(head_artifact=w.base / "state" / "alt-head.parquet"),
}


@pytest.mark.parametrize("field", sorted(_FIT))
def test_fit_field_override_changes_observed_behavior(
    field: str, tmp_path: Path, tower: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = _fit_world(tmp_path / "base", tower)
    base = run_fit(w, monkeypatch)
    o = _fit_world(tmp_path / "over", tower)
    _FIT[field](o)
    over = run_fit(o, monkeypatch)
    if field.startswith("head."):
        key = field.removeprefix("head.")
        assert over["record"][key] != base["record"][key]
        assert (
            over["record"]["weights"] != base["record"]["weights"]
            or over["record"]["best_epoch"] != base["record"]["best_epoch"]
        )
    elif field == "runtime.device":
        assert (base["record"]["device"], over["record"]["device"]) == ("cpu", "cuda:0")
    elif field == "download.chunk_bytes":
        assert base["sizes"] == {128} and over["sizes"] == {64}
    elif field == "paths.embedding_table":
        assert over["record"]["weights"] != base["record"]["weights"]
        assert over["record"]["embedding_sha256"] != base["record"]["embedding_sha256"]
    else:
        assert base["path"].name == "head.parquet" and over["path"].name == "alt-head.parquet"
    assert base["record"]["embedding_sha256"]


# ---- score stage ----------------------------------------------------------------------------------


def _pipeline(w: World, monkeypatch: pytest.MonkeyPatch) -> None:
    """Embed and fit with the world's profile; the score observations start after this."""
    embed_profile(w.p, w.profile_path)
    fit_profile_head(w.p, w.profile_path)


class VlmDouble:
    """Labelled double of the pipeline VLM client (generate mode: a parsed object with the score)."""

    def __init__(self) -> None:
        self.requests: list[Any] = []

    def run(self, requests: Any) -> list[Any]:
        self.requests.extend(requests)
        return [
            SimpleNamespace(
                request_id=request.request_id,
                error=None,
                result=SimpleNamespace(status="ok", parsed={"quality": 3.0, "alt": 9.0}),
            )
            for request in requests
        ]


def _pipeline_vlm(w: World, client: Any) -> PipelineVlm | None:
    """The client with the identity the pipeline construction would give it (labelled double)."""
    if client is None:
        return None
    key = ScoreKey(
        tuple(w.p["vlm"]["choice_letters"]), "openai_compatible", "m", "p0", "p" * 64, "0" * 64, None
    )
    return PipelineVlm(client, w.p["scoring"]["pipeline_role"], key)


class JudgeDouble:
    """Labelled double of the Q-Judger client."""

    def score(self, images: dict[str, Any]) -> dict[str, JudgeResult]:
        return {key: JudgeResult(1.0, False, (), 1) for key in images}

    def close(self) -> None:
        pass


def _score(
    w: World,
    monkeypatch: pytest.MonkeyPatch,
    *,
    vlm: Any = None,
    judge: Any = None,
    prepare: bool = True,
) -> dict[str, Any]:
    if prepare:
        _pipeline(w, monkeypatch)
    rec: dict[str, Any] = {"enforce": [], "batches": [], "chunks": set(), "peak": 0}
    pool = Concurrency()
    real_enforce, real_digest, real_open, real_as_tensor, real_read = (
        _REAL.enforce,
        _REAL.digest,
        _REAL.open,
        _REAL.as_tensor,
        _REAL.read_bytes,
    )

    def enforce(device: str, budget: int) -> None:
        rec["enforce"].append((device, budget))
        if device.startswith("cuda"):
            raise Stop
        real_enforce(device, budget)

    def digest(path: Path, chunk: int) -> str:
        rec["chunks"].add(chunk)
        return str(real_digest(path, chunk))

    def as_tensor(data: Any, *args: Any, **kwargs: Any) -> Any:
        if isinstance(data, np.ndarray) and data.ndim == 2 and data.dtype == np.float32:
            rec["batches"].append(len(data))
        return real_as_tensor(data, *args, **kwargs)

    monkeypatch.setattr("experiments.aesthetic.score_cli.enforce_vram_budget", enforce)
    monkeypatch.setattr("experiments.aesthetic.score_cli.file_digest", digest)
    monkeypatch.setattr(torch, "as_tensor", as_tensor)
    monkeypatch.setattr(PILImage, "open", pool.wrap(real_open))
    monkeypatch.setattr(Path, "read_bytes", pool.wrap(real_read, lambda self: self.suffix == ".png"))
    try:
        result = score_profile(w.p, w.profile_path, w.base, vlm=_pipeline_vlm(w, vlm), judge_client=judge)
        table = pq.read_table(result)
        rec["result"] = result
        rec["rows"] = table.to_pylist()
        rec["run"] = json.loads(table.schema.metadata[b"aesthetic_run"])
    except Stop:
        rec["stopped"] = True
    except ValueError as error:
        rec["error"] = str(error)
    rec["peak"] = pool.peak
    rec["shards"] = _count(w.p["paths"]["score_shards"])
    return _frozen(rec)


def _candidate(number: int) -> Mutation:
    return lambda w: w.p["scoring"].update(candidate=number)


_SCORE: dict[str, Mutation] = {
    "runtime.batch_size": _runtime(batch_size=2),
    "runtime.shard_size": _runtime(shard_size=2),
    "download.chunk_bytes": lambda w: w.p["download"].update(chunk_bytes=256),
    "scoring.leak": lambda w: w.p["scoring"].update(leak="yes"),
    "scoring.leak_source": lambda w: w.p["scoring"].update(leak_source="other source"),
    "paths.score_table": _paths(score_table=Path("alt-scores.parquet")),
    "paths.score_shards": _paths(score_shards=Path("alt-score-shards")),
    "paths.head_artifact": _paths(head_artifact=Path("alt-head.parquet")),
    "paths.embedding_table": _paths(embedding_table=Path("alt-all.parquet")),
}


@pytest.mark.parametrize("field", sorted(_SCORE))
def test_score_field_override_changes_observed_behavior(
    field: str, tmp_path: Path, tower: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    base_world = make_world(tmp_path / "base", tower)
    base = _score(base_world, monkeypatch)
    over_world = make_world(tmp_path / "over", tower)
    _SCORE[field](over_world)
    for key in ("score_table", "score_shards", "head_artifact", "embedding_table"):
        value = over_world.p["paths"][key]
        if not value.is_absolute():
            over_world.p["paths"][key] = over_world.base / "state" / value
    over = _score(over_world, monkeypatch)
    assert "error" not in base and "error" not in over, (base.get("error"), over.get("error"))
    if field == "runtime.batch_size":
        assert base["batches"] == [1, 1, 1] and over["batches"] == [2, 1]
    elif field == "runtime.shard_size":
        assert (base["shards"], over["shards"]) == (1, 2)
    elif field == "download.chunk_bytes":
        assert base["chunks"] == {128} and over["chunks"] == {256}
    elif field == "scoring.leak":
        assert (base["run"]["leak"], over["run"]["leak"]) == ("unknown", "yes")
    elif field == "scoring.leak_source":
        assert (base["run"]["leak_source"], over["run"]["leak_source"]) == ("fixture", "other source")
    else:
        name = {
            "paths.score_table": "alt-scores.parquet",
            "paths.score_shards": None,
            "paths.head_artifact": None,
            "paths.embedding_table": None,
        }[field]
        if name is not None:
            assert (base["result"].name, over["result"].name) == ("scores.parquet", name)
        elif field == "paths.score_shards":
            assert base["shards"] == 1 and over["shards"] == 1
            assert (over_world.base / "state" / "alt-score-shards").is_dir()
        else:
            assert (over_world.base / "state" / over_world.p["paths"]["head_artifact"].name).is_file()
            assert not (over_world.base / "state" / "head.parquet").exists() or field != "paths.head_artifact"


@pytest.mark.parametrize("field", ["runtime.device", "runtime.vram_budget_bytes"])
def test_score_device_and_vram_budget_reach_the_budget_enforcer(
    field: str, tmp_path: Path, tower: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = make_world(tmp_path / "w", tower)
    _pipeline(w, monkeypatch)  # embeddings and head exist; only the score stage sees the override
    base = _score(w, monkeypatch, prepare=False)
    assert base["enforce"] == [("cpu", 4096)]
    # Fresh score outputs so the stage computes again (a finished shard never reaches the enforcer).
    w.p["paths"].update(score_table=w.base / "state" / "s2.parquet", score_shards=w.base / "state" / "s2")
    w.p["runtime"].update(device="cuda:0") if field == "runtime.device" else w.p["runtime"].update(
        vram_budget_bytes=8192
    )
    over = _score(w, monkeypatch, prepare=False)
    if field == "runtime.device":
        assert over["enforce"] == [("cuda:0", 4096)] and over["stopped"]
    else:
        assert over["enforce"] == [("cpu", 8192)] and "error" not in over


def test_score_decode_workers_and_pixel_limit_with_judge_double(
    tmp_path: Path, tower: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def run(name: str, **runtime: Any) -> dict[str, Any]:
        w = make_world(tmp_path / name, tower)
        w.p["scoring"]["candidate"] = 5
        w.p["runtime"].update(runtime)
        return _score(w, monkeypatch, judge=JudgeDouble(), prepare=False)

    base, many, small = run("base"), run("many", decode_workers=3), run("small", max_image_pixels=100)
    assert base["peak"] == 1 and many["peak"] >= 2
    assert "error" not in base and "pixel limit" in small["error"]
    assert base["run"]["candidate"] == "5"


def test_candidate_selection_and_vlm_fields_reach_the_requests(
    tmp_path: Path, tower: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def run(name: str, mutate: Mutation | None = None) -> tuple[dict[str, Any], Any]:
        w = make_world(tmp_path / name, tower)
        w.p["scoring"]["candidate"] = 4
        if mutate is not None:
            mutate(w)
        client = VlmDouble()
        return _score(w, monkeypatch, vlm=client, prepare=False), client

    base, base_client = run("base")
    assert base["run"]["candidate"] == "4" and [r["predicted"] for r in base["rows"]] == [3.0] * 3
    request = base_client.requests[0]
    assert (request.role, request.prompt_text, request.fallback_prompt_text, request.answer_letters) == (
        "judge",
        "rate it",
        "pick one",
        ("A", "B"),
    )
    cases: dict[str, tuple[Mutation, Callable[[dict[str, Any], Any], Any]]] = {
        "scoring.pipeline_role": (
            lambda w: w.p["scoring"].update(pipeline_role="other-role"),
            lambda o, c: c.requests[0].role == "other-role" or pytest.fail("role not used"),
        ),
        "vlm.prompt": (
            lambda w: w.p["vlm"].update(prompt="other prompt"),
            lambda o, c: c.requests[0].prompt_text == "other prompt" or pytest.fail("prompt not used"),
        ),
        "vlm.fallback_prompt": (
            lambda w: w.p["vlm"].update(fallback_prompt="other fallback"),
            lambda o, c: c.requests[0].fallback_prompt_text == "other fallback" or pytest.fail("not used"),
        ),
        "vlm.score_key": (
            lambda w: w.p["vlm"].update(score_key="alt"),
            lambda o, c: [r["predicted"] for r in o["rows"]] == [9.0] * 3 or pytest.fail("key not used"),
        ),
    }
    for field, (mutate, check) in cases.items():
        over, client = run(field, mutate)
        assert "error" not in over, (field, over.get("error"))
        check(over, client)
    _, letters_client = run("letters", lambda w: w.p["vlm"].update(choice_letters=["A", "C"]))
    assert letters_client.requests[0].answer_letters == ("A", "C")
    # Workers reading the image files: peak concurrency follows runtime.decode_workers.
    w = make_world(tmp_path / "workers", tower)
    w.p["scoring"]["candidate"] = 4
    w.p["runtime"]["decode_workers"] = 3
    assert _score(w, monkeypatch, vlm=VlmDouble(), prepare=False)["peak"] >= 2
    assert base["peak"] == 1


def test_pipeline_profile_content_is_bound_to_the_score_shards(
    tmp_path: Path, tower: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = make_world(tmp_path / "w", tower)
    w.p["scoring"]["candidate"] = 4
    assert "error" not in _score(w, monkeypatch, vlm=VlmDouble(), prepare=False)
    w.p["paths"]["score_table"].unlink()
    w.p["scoring"]["pipeline_profile"].write_text("pipeline: two\n", encoding="utf-8")
    assert "state" in _score(w, monkeypatch, vlm=VlmDouble(), prepare=False)["error"]


def test_head_artifact_id_selects_the_pinned_head_file(
    tmp_path: Path, tower: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def run(name: str, candidate: int, head_id: str) -> str:
        w = make_world(tmp_path / name, tower)
        for letter in "ab":
            directory = w.base / f"head-{letter}"
            directory.mkdir()
            file = directory / f"{letter}.pth"
            file.write_bytes(letter.encode())
            import hashlib

            w.p["artifacts"].append(
                {
                    "id": f"head-{letter}",
                    "category": "model",
                    "path": file,
                    "size": 1,
                    "sha256": hashlib.sha256(letter.encode()).hexdigest(),
                    "revision": "a" * 40,
                    "filename": file.name,
                    "url": "https://example.org/h",
                }
            )
        w.p["scoring"].update(candidate=candidate, head_artifact_id=head_id)
        loaded: list[str] = []

        def loader(directory: Path, entries: list[Any], *, filename: str, **kw: Any) -> Any:
            loaded.append(filename)
            return torch.nn.Linear(16, 1)

        monkeypatch.setattr("experiments.aesthetic.score_cli.load_laion_head", loader)
        monkeypatch.setattr("experiments.aesthetic.score_cli.load_v25_head", loader)
        w.p["embedding"]["artifact_ids"] = [e["id"] for e in w.p["artifacts"] if "head" not in e["id"]]
        result = _score(w, monkeypatch, prepare=False)
        assert "error" not in result, result.get("error")
        return loaded[0]

    for candidate in (2, 3):
        assert run(f"a{candidate}", candidate, "head-a") == "a.pth"
        assert run(f"b{candidate}", candidate, "head-b") == "b.pth"


# ---- candidate 4 wiring (pipeline profile, run id, matching settings) ----------------------------------


def test_score_with_profile_uses_the_configured_pipeline_profile_and_run_id(
    tmp_path: Path, tower: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from curation.storage import Storage, StorageSettings
    from curation.vlm.settings import VlmSettings

    seen: list[Any] = []

    def run(name: str, mutate: Mutation | None) -> list[Any]:
        w = make_world(tmp_path / name, tower)
        w.p["scoring"]["candidate"] = 4
        w.p["vlm"].update(_MATCHING)
        if mutate is not None:
            mutate(w)
        (w.base / "other.yaml").write_text("pipeline: other\n", encoding="utf-8")
        role = SimpleNamespace(
            name="scorer",
            mode="generate",
            prompt_id="p0",
            max_tokens=64,
            sampling={"temperature": 0.0, "top_k": 1, "seed": 3},
            reasoning={"mode": "off"},
            backend="b",
        )
        backend = SimpleNamespace(
            provider="openai_compatible",
            base_urls=("http://127.0.0.1:1/v1",),
            model_id="m",
            timeout_s=7,
            retries_max=1,
            max_concurrency=1,
            budget=10,
            structured_max_tokens=128,
        )
        seen.clear()

        def fake_load(path: Path, **kw: Any) -> str:
            seen.append(("profile", Path(path).name))
            return "cfg"

        monkeypatch.setattr("experiments.aesthetic.vlm_pipeline.load_pipeline_profile", fake_load)
        monkeypatch.setattr(
            VlmSettings,
            "from_config",
            staticmethod(
                lambda config, root, roles: SimpleNamespace(
                    roles={roles[0]: role}, backends={"b": backend}, image_max_side=1024
                )
            ),
        )
        monkeypatch.setattr(StorageSettings, "from_config", staticmethod(lambda config: "storage-settings"))

        def opened(settings: Any, root: Path, run_id: str) -> Any:
            seen.append(("run_id", run_id))
            raise Stop

        monkeypatch.setattr(Storage, "open", staticmethod(opened))
        with pytest.raises(Stop):
            score_mod.score_with_profile(w.p, w.profile_path, w.base)
        return list(seen)

    base = run("base", None)
    assert base == [("profile", "pipeline.yaml"), ("run_id", "r1")]
    other = run(
        "other",
        lambda w: w.p["scoring"].update(pipeline_profile=w.base / "other.yaml", run_id="r2"),
    )
    assert other == [("profile", "other.yaml"), ("run_id", "r2")]


_MATCHING: dict[str, Any] = {
    "provider": "openai_compatible",
    "mode": "generate",
    "endpoint": "http://127.0.0.1:1/v1",
    "model": "m",
    "timeout_seconds": 7,
    "retries": 1,
    "concurrency": 1,
    "call_budget": 10,
    "max_tokens": 64,
    "structured_max_tokens": 128,
    "temperature": 0.0,
    "top_k": 1,
    "seed": 3,
    "thinking": False,
    "image_max_side": 1024,
    "prompt_id": "p0",
}
_MISMATCH: dict[str, Any] = {
    "provider": "anthropic",
    "mode": "structured_answer",
    "endpoint": "http://127.0.0.1:2/v1",
    "model": "other",
    "timeout_seconds": 8,
    "retries": 2,
    "concurrency": 2,
    "call_budget": 11,
    "max_tokens": 65,
    "structured_max_tokens": 129,
    "temperature": 0.5,
    "top_k": 2,
    "seed": 4,
    "thinking": True,
    "image_max_side": 512,
    "prompt_id": "p1",
}


def _matching_pair(provider: str = "openai_compatible") -> tuple[Any, Any, dict[str, Any]]:
    cloud = provider != "openai_compatible"
    backend = SimpleNamespace(
        provider=provider,
        base_urls=() if cloud else ("http://127.0.0.1:1/v1",),
        model_id="m",
        timeout_s=7,
        retries_max=1,
        max_concurrency=1,
        budget=10,
        structured_max_tokens=128,
    )
    sampling = (
        {"temperature": None, "top_k": None, "seed": None}
        if cloud
        else {"temperature": 0.0, "top_k": 1, "seed": 3}
    )
    role = SimpleNamespace(mode="generate", prompt_id="p0", sampling=sampling, reasoning={"mode": "off"})
    requested = {**_MATCHING, "provider": provider, **sampling}
    if cloud:
        requested["endpoint"] = None
    return role, backend, requested


@pytest.mark.parametrize("field", sorted(_MISMATCH))
def test_pipeline_vlm_must_match_each_vlm_field(field: str) -> None:
    role, backend, requested = _matching_pair()
    require_matching_vlm(role, backend, 64, requested, 1024)  # the baseline agrees
    requested[field] = _MISMATCH[field]
    with pytest.raises(ValueError, match=rf"differ from the experiment profile: .*\b{field}\b"):
        require_matching_vlm(role, backend, 64, requested, 1024)


def test_effective_max_tokens_follows_the_role_mode() -> None:
    """P3-3 (m1): a structured-answer role sends `structured_max_tokens`; any other mode sends the role's `max_tokens`."""
    backend = SimpleNamespace(structured_max_tokens=128)
    assert effective_max_tokens(SimpleNamespace(mode="structured_answer", max_tokens=1), backend) == 128
    assert effective_max_tokens(SimpleNamespace(mode="score_first_token", max_tokens=1), backend) == 1
    assert effective_max_tokens(SimpleNamespace(mode="generate", max_tokens=64), backend) == 64


@pytest.mark.parametrize("provider", ["anthropic", "gemini"])
def test_a_cloud_backend_with_configured_base_urls_is_refused_when_the_profile_endpoint_is_null(
    provider: str,
) -> None:
    """P3-3 (m2): null endpoint means the adapter owns it, so a pipeline backend that carries URLs differs."""
    role, backend, requested = _matching_pair(provider)
    backend.base_urls = ("https://configured.example/v1",)
    with pytest.raises(ValueError, match="endpoint"):
        require_matching_vlm(role, backend, 64, requested, 1024)


@pytest.mark.parametrize("provider", ["anthropic", "gemini"])
def test_pipeline_vlm_match_holds_for_cloud_providers(provider: str) -> None:
    role, backend, requested = _matching_pair(provider)
    require_matching_vlm(role, backend, 64, requested, 1024)
    with pytest.raises(
        ValueError, match="endpoint"
    ):  # a cloud backend owns its endpoint: a URL is a difference
        require_matching_vlm(role, backend, 64, {**requested, "endpoint": "https://example.org/v1"}, 1024)
    with pytest.raises(
        ValueError, match="provider"
    ):  # the profile's provider must be the backend's, whichever it is
        require_matching_vlm(role, backend, 64, {**requested, "provider": "openai_compatible"}, 1024)
    with pytest.raises(ValueError, match="image_max_side"):
        require_matching_vlm(role, backend, 64, requested, None)
