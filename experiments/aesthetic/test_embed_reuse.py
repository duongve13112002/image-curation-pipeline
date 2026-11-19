"""Stage-scoped embedding identity and scoring from a finished embedding table bound by SHA-256 (R-031)."""

import copy
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

pytest.importorskip("torch")  # absent from the CPU CI profile
pytest.importorskip("transformers")

from experiments.aesthetic import score_cli
from experiments.aesthetic.embed_cli import embed_profile, embedding_stage_config
from experiments.aesthetic.fit_cli import fit_profile_head
from experiments.aesthetic.locking import file_digest
from experiments.aesthetic.score_cli import score_profile
from experiments.aesthetic.stage_harness import World, build_tower, make_world
from experiments.aesthetic.storage import cast_embedding_table


@pytest.fixture(scope="module")
def tower(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build_tower(tmp_path_factory.mktemp("tower"))


def _forbid_embedder(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Labelled double: records a call to the embedder and fails the test."""
    calls: list[int] = []

    def refuse(*args: object, **kwargs: object) -> Path:
        calls.append(1)
        raise AssertionError("embed_profile must not run when a table digest is configured")

    monkeypatch.setattr(score_cli, "embed_profile", refuse)
    return calls


def _fresh_outputs(w: World, name: str) -> None:
    """New head and score outputs so a refit and a rescore run again on the same embedding inputs."""
    state = w.base / "state"
    w.p["paths"].update(
        head_artifact=state / f"{name}-head.parquet",
        score_table=state / f"{name}-scores.parquet",
        score_shards=state / f"{name}-score-shards",
    )


def _use_table(w: World, table_path: Path) -> str:
    w.p["paths"]["embedding_table"] = table_path
    digest = file_digest(table_path, 4096)
    w.p["scoring"]["embedding_table_sha256"] = digest
    return digest


def test_stage_config_lists_exactly_the_vector_changing_fields(tower: Path, tmp_path: Path) -> None:
    w = make_world(tmp_path / "w", tower)
    base = embedding_stage_config(w.p)
    assert set(base) == {"tower_kind", "precision", "max_image_pixels", "storage_dtype"}
    for section, key, value in (
        ("embedding", "tower_kind", "clip"),
        ("runtime", "precision", "bfloat16"),
        ("runtime", "max_image_pixels", 7),
        ("embedding", "storage_dtype", "float32"),
    ):
        other = copy.deepcopy(w.p)
        other[section][key] = value
        assert embedding_stage_config(other) != base, (section, key)
    ignored: tuple[tuple[str, str, Any], ...] = (
        ("head", "epochs", 100),
        ("scoring", "run_id", "other"),
        ("metrics", "flag_cut", 1.0),
        ("runtime", "device", "cuda:0"),
        ("runtime", "batch_size", 3),
    )
    for section, key, value in ignored:
        other = copy.deepcopy(w.p)
        other[section][key] = value
        assert embedding_stage_config(other) == base, (section, key)


def test_head_only_change_keeps_embedding_shards_valid(tower: Path, tmp_path: Path) -> None:
    w = make_world(tmp_path / "w", tower)
    table = embed_profile(w.p, w.profile_path)
    shards = sorted(w.p["paths"]["embedding_shards"].glob("*.json"))
    before = [path.read_bytes() for path in shards]
    w.p["head"]["epochs"] = 100
    w.p["scoring"]["run_id"] = "refit"
    w.profile_path.write_text('{"head": {"epochs": 100}}', encoding="utf-8")
    written: list[int] = []
    assert embed_profile(w.p, w.profile_path, on_shard=written.append) == table
    assert written == [] and [path.read_bytes() for path in shards] == before
    w.p["runtime"]["precision"] = "float16"  # a field of the stage itself does invalidate the shards
    with pytest.raises(ValueError, match="does not match current inputs"):
        embed_profile(w.p, w.profile_path)


def test_reuse_with_the_right_digest_scores_without_the_embedder(
    tower: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = make_world(tmp_path / "w", tower)
    table = embed_profile(w.p, w.profile_path)
    _fresh_outputs(w, "r")
    _use_table(w, table)
    calls = _forbid_embedder(monkeypatch)
    fit_profile_head(w.p, w.profile_path)
    scored = score_profile(w.p, w.profile_path, w.base)
    assert calls == [] and pq.read_table(scored).num_rows > 0


def test_reuse_with_a_wrong_digest_is_refused(
    tower: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = make_world(tmp_path / "w", tower)
    table = embed_profile(w.p, w.profile_path)
    _fresh_outputs(w, "r")
    _use_table(w, table)
    fit_profile_head(w.p, w.profile_path)
    w.p["scoring"]["embedding_table_sha256"] = "0" * 64
    calls = _forbid_embedder(monkeypatch)
    with pytest.raises(ValueError, match="does not match scoring.embedding_table_sha256"):
        score_profile(w.p, w.profile_path, w.base)
    assert calls == []


def test_reuse_refuses_a_table_missing_a_dataset_identity(
    tower: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = make_world(tmp_path / "w", tower)
    full = pq.read_table(embed_profile(w.p, w.profile_path))
    short = tmp_path / "short.parquet"
    pq.write_table(full.slice(0, full.num_rows - 1), short)
    _fresh_outputs(w, "r")
    _use_table(w, short)
    _forbid_embedder(monkeypatch)
    with pytest.raises(ValueError, match="identities"):
        score_profile(w.p, w.profile_path, w.base)


@pytest.mark.parametrize("missing", ["split", "score"])
def test_reuse_refuses_a_table_missing_a_required_column_even_with_the_right_digest(
    tower: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, missing: str
) -> None:
    w = make_world(tmp_path / "w", tower)
    full = pq.read_table(embed_profile(w.p, w.profile_path))
    narrow = tmp_path / f"no-{missing}.parquet"
    pq.write_table(full.drop_columns([missing]), narrow)
    _fresh_outputs(w, "r")
    _use_table(w, narrow)  # the digest is the file's own, so only the column check can refuse
    calls = _forbid_embedder(monkeypatch)
    with pytest.raises(ValueError, match="reused embedding table columns are invalid"):
        score_profile(w.p, w.profile_path, w.base)
    assert calls == []


def _legacy_float64(source: Path, destination: Path) -> None:
    table = pq.read_table(source)
    index = table.schema.get_field_index("embedding")
    column = table.column("embedding").cast(pa.list_(pa.float64()))
    pq.write_table(
        table.set_column(index, pa.field("embedding", pa.list_(pa.float64())), column), destination
    )


def test_legacy_float64_table_is_reused_by_digest(
    tower: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = make_world(tmp_path / "w", tower)
    legacy = tmp_path / "legacy.parquet"
    _legacy_float64(embed_profile(w.p, w.profile_path), legacy)
    assert pq.read_table(legacy).schema.field("embedding").type == pa.list_(pa.float64())
    _fresh_outputs(w, "legacy")
    _use_table(w, legacy)
    calls = _forbid_embedder(monkeypatch)
    fit_profile_head(w.p, w.profile_path)
    assert calls == [] and pq.read_table(score_profile(w.p, w.profile_path, w.base)).num_rows > 0
    assert calls == []


def test_float16_cast_copy_of_a_legacy_table_refits_and_scores_by_digest(
    tower: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    w = make_world(tmp_path / "w", tower)
    legacy, cast = tmp_path / "legacy.parquet", tmp_path / "cast.parquet"
    _legacy_float64(embed_profile(w.p, w.profile_path), legacy)
    digest = cast_embedding_table(legacy, cast, "float16", chunk_bytes=4096)
    assert digest == file_digest(cast, 4096)
    copy_ = pq.read_table(cast)
    assert copy_.schema.field("embedding").type == pa.list_(pa.float16())
    assert copy_.column("identity").to_pylist() == pq.read_table(legacy).column("identity").to_pylist()
    assert cast.stat().st_size < legacy.stat().st_size
    with pytest.raises(ValueError, match="new destination"):
        cast_embedding_table(legacy, cast, "float16", chunk_bytes=4096)
    _fresh_outputs(w, "cast")
    assert _use_table(w, cast) == digest
    calls = _forbid_embedder(monkeypatch)
    fit_profile_head(w.p, w.profile_path)
    assert pq.read_table(score_profile(w.p, w.profile_path, w.base)).num_rows > 0 and calls == []


def test_cast_refuses_a_value_that_overflows_half_precision(tmp_path: Path) -> None:
    source = tmp_path / "big.parquet"
    pq.write_table(
        pa.table({"identity": ["a"], "embedding": pa.array([[1.0e6, 1.0]], type=pa.list_(pa.float64()))}),
        source,
    )
    with pytest.raises(ValueError, match="not finite"):
        cast_embedding_table(source, tmp_path / "out.parquet", "float16", chunk_bytes=64)
    assert not (tmp_path / "out.parquet").exists()
    assert len(cast_embedding_table(source, tmp_path / "out32.parquet", "float32", chunk_bytes=64)) == 64


def _legacy_source(tmp_path: Path) -> Path:
    source = tmp_path / "legacy.parquet"
    pq.write_table(
        pa.table({"identity": ["a"], "embedding": pa.array([[0.5, 1.0]], type=pa.list_(pa.float64()))}),
        source,
    )
    return source


def test_interrupted_cast_leaves_no_temporary_and_the_rerun_succeeds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source, out = _legacy_source(tmp_path), tmp_path / "out.parquet"
    real = pq.write_table

    def interrupted(table: pa.Table, stream: Any) -> None:
        stream.write(b"partial")  # bytes reach the temporary before the failure
        raise RuntimeError("simulated interruption")

    monkeypatch.setattr(pq, "write_table", interrupted)
    with pytest.raises(RuntimeError, match="simulated interruption"):
        cast_embedding_table(source, out, "float16", chunk_bytes=64)
    assert not out.exists() and not out.with_suffix(".parquet.tmp").exists()
    monkeypatch.setattr(pq, "write_table", real)
    digest = cast_embedding_table(source, out, "float16", chunk_bytes=64)
    assert digest == file_digest(out, 64)


def test_cast_refuses_a_stale_temporary_and_leaves_it_alone(tmp_path: Path) -> None:
    source, out = _legacy_source(tmp_path), tmp_path / "out.parquet"
    stale = out.with_suffix(".parquet.tmp")
    stale.write_bytes(b"someone else")
    with pytest.raises(ValueError, match=r"out\.parquet\.tmp already exists"):
        cast_embedding_table(source, out, "float16", chunk_bytes=64)
    assert stale.read_bytes() == b"someone else" and not out.exists()
