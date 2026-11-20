"""T-AESSCORE phase B: the `aesthetic` block, the head binding, the head loader, the scoring rule and the manifest column.

Test doubles are labelled: `FakeStore` stands in for the storage layer's `read_table`; the head files are tiny synthetic
Parquet files written here (never a fitted head)."""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from hypothesis import given
from hypothesis import strategies as st

from curation.aesthetic import (
    AestheticConfigError,
    AestheticSettings,
    check_binding,
    digest_parts,
    load_head,
    read_scores,
    score_vectors,
)
from curation.decision.tables import DECISIONS_SCHEMA
from curation.export import ExportSettings
from curation.export.errors import ExportConfigError
from curation.export.manifest import ManifestError, build_manifest, check_manifest

ACTIVE: dict[str, Any] = {
    "model_id": "siglip2-so400m",
    "revision": "e8e48729",
    "precision": "fp16",
    "input": ["squash", 384, "bilinear", [0.5, 0.5, 0.5], [0.5, 0.5, 0.5]],
    "thumb_long_side": 640,
    "thumb_jpeg_quality": 95,
    "thumb_resample": "lanczos",
    "thumb_jpeg_subsampling": "4:2:0",
    "thumb_color": ["flatten", [255, 255, 255], "srgb"],
    "normalisation": "l2",
    "stored": "float16",
}
MODEL_REF = "google/siglip2@e8e48729:0123456789abcdef"
EXPORT = {
    "format": "parquet",
    "untagged_folder": "_untagged",
    "extra_columns": ["content_id"],
    "remove": {"outcomes": ["reject"], "no_match": False, "unresolved_review": False, "flags": []},
}


def binding_of(vectors: dict[str, Any] | None) -> dict[str, Any]:
    config: dict[str, Any] = {"tower_kind": "siglip", "precision": "float16"}
    if vectors is not None:
        config["vector_source"] = {"kind": "pipeline_s2", "settings": vectors}
    return {"artifacts": [], "config": config}


def write_head(
    path: Path, *, weights: list[float], bias: float = 0.5, binding: dict[str, Any] | None = None
) -> str:
    binding = binding if binding is not None else binding_of(ACTIVE)
    canonical = json.dumps(binding, sort_keys=True, separators=(",", ":"))
    table = pa.table(
        {
            "weights": pa.array([weights], pa.list_(pa.float32())),
            "bias": [bias],
            "tower_binding": [json.dumps(binding)],
            "binding_sha256": [hashlib.sha256(canonical.encode()).hexdigest()],
        }
    )
    pq.write_table(table, path)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def settings_for(path: str, sha: str, **overrides: Any) -> AestheticSettings:
    block = {"enabled": True, "source": "head", "head": {"path": path, "sha256": sha}} | overrides
    found = AestheticSettings.from_values({"aesthetic": block}, ACTIVE, MODEL_REF)
    assert found is not None
    return found


# ---- settings ----------------------------------------------------------------------------------------------------
def test_absent_or_disabled_block_is_off() -> None:
    assert AestheticSettings.from_values({}, None) is None
    off = {"aesthetic": {"enabled": False, "source": "vlm"}}
    assert (
        AestheticSettings.from_values(off, None) is None
    )  # disabled: nothing is bound or built, whatever the source


@pytest.mark.parametrize(
    ("block", "text"),
    [
        ({"enabled": "yes", "source": "head"}, "enabled must be true or false"),
        ({"enabled": True, "source": "other"}, "aesthetic.source must be one of"),
        ({"enabled": True, "source": "vlm"}, "aesthetic.vlm is required"),
        ({"enabled": True, "source": "head"}, "aesthetic.head is required"),
        (
            {"enabled": True, "source": "head", "head": {"path": "h.parquet", "sha256": "zz"}},
            "64 lowercase hex",
        ),
        ({"enabled": True, "source": "head", "head": {"path": " ", "sha256": "0" * 64}}, "non-empty text"),
        (
            {"enabled": True, "source": "head", "head": {"path": "h", "sha256": "0" * 64}, "extra": 1},
            "unknown keys",
        ),
        ({"source": "head"}, "aesthetic.enabled is missing"),
    ],
)
def test_block_refusals(block: dict[str, Any], text: str) -> None:
    with pytest.raises(AestheticConfigError, match=text):
        AestheticSettings.from_values({"aesthetic": block}, ACTIVE, MODEL_REF)


def test_enabled_needs_profile_values() -> None:
    block = {"enabled": True, "source": "head", "head": {"path": "h", "sha256": "0" * 64}}
    with pytest.raises(AestheticConfigError, match="build its settings from the profile config"):
        AestheticSettings.from_values({"aesthetic": block}, None)


def test_stage_hash_off_unchanged_and_on_bound() -> None:
    base = ExportSettings.from_values({"export": EXPORT}).stage_hash
    disabled = {"export": EXPORT, "aesthetic": {"enabled": False, "source": "head"}}
    assert ExportSettings.from_values(disabled).stage_hash == base  # off = byte-identical hash
    block = {"enabled": True, "source": "head", "head": {"path": "h.parquet", "sha256": "a" * 64}}
    on = ExportSettings.from_values({"export": EXPORT, "aesthetic": block}, ACTIVE, MODEL_REF)
    assert on.stage_hash != base and on.aesthetic is not None
    other_head = {
        **block,
        "head": {"path": "h.parquet", "sha256": "b" * 64},
    }  # non-default override: another head
    assert (
        ExportSettings.from_values({"export": EXPORT, "aesthetic": other_head}, ACTIVE, MODEL_REF).stage_hash
        != on.stage_hash
    )
    thumb = {**ACTIVE, "thumb_long_side": 512}  # another thumbnail size is another vector: another hash
    assert (
        ExportSettings.from_values({"export": EXPORT, "aesthetic": block}, thumb, MODEL_REF).stage_hash
        != on.stage_hash
    )
    with pytest.raises(
        ExportConfigError, match="aesthetic.vlm is required"
    ):  # the vlm source needs its own block
        ExportSettings.from_values(
            {"export": EXPORT, "aesthetic": {**block, "source": "vlm"}}, ACTIVE, MODEL_REF
        )


# ---- binding -----------------------------------------------------------------------------------------------------
def test_binding_equal_accepts_and_raw_head_refused() -> None:
    check_binding(binding_of(copy.deepcopy(ACTIVE)), ACTIVE)
    with pytest.raises(AestheticConfigError, match="not fitted on pipeline S2 vectors"):
        check_binding(binding_of(None), ACTIVE)
    with pytest.raises(AestheticConfigError, match="not fitted on pipeline S2 vectors"):
        check_binding("not a mapping", ACTIVE)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("thumb_long_side", 512),
        ("thumb_jpeg_quality", 90),
        ("revision", "other"),
        ("model_id", "other"),
        ("precision", "fp32"),
    ],
)
def test_binding_refuses_a_changed_value(key: str, value: Any) -> None:
    with pytest.raises(AestheticConfigError, match=f"vector_source.{key} is"):
        check_binding(binding_of({**ACTIVE, key: value}), ACTIVE)


_VALUES = st.one_of(st.integers(), st.text(max_size=8), st.booleans(), st.lists(st.integers(), max_size=3))


@given(key=st.sampled_from(sorted(ACTIVE)), value=_VALUES)
def test_binding_property_any_single_difference_is_refused(key: str, value: Any) -> None:
    changed = {**ACTIVE, key: value}
    if changed == ACTIVE:
        check_binding(binding_of(changed), ACTIVE)
    else:
        with pytest.raises(AestheticConfigError):
            check_binding(binding_of(changed), ACTIVE)


@given(extra=st.text(min_size=1, max_size=6).filter(lambda k: k not in ACTIVE), value=_VALUES)
def test_binding_property_extra_or_missing_key_is_refused(extra: str, value: Any) -> None:
    with pytest.raises(AestheticConfigError):
        check_binding(binding_of({**ACTIVE, extra: value}), ACTIVE)
    dropped = {k: v for k, v in ACTIVE.items() if k != "thumb_jpeg_quality"}
    with pytest.raises(AestheticConfigError):
        check_binding(binding_of(dropped), ACTIVE)


# ---- head file ---------------------------------------------------------------------------------------------------
def test_load_head_ok_and_refusals(tmp_path: Path) -> None:
    head = tmp_path / "head.parquet"
    sha = write_head(head, weights=[1.0, 2.0, 3.0])
    loaded = load_head(tmp_path, settings_for("head.parquet", sha))
    assert loaded.sha256 == sha and loaded.weights.tolist() == [1.0, 2.0, 3.0] and loaded.bias == 0.5
    with pytest.raises(AestheticConfigError, match="pins"):
        load_head(tmp_path, settings_for("head.parquet", "0" * 64))
    with pytest.raises(AestheticConfigError, match="outside the project"):
        load_head(tmp_path / "sub", settings_for("../head.parquet", sha))
    with pytest.raises(AestheticConfigError, match="is not a file"):
        load_head(tmp_path, settings_for("missing.parquet", sha))
    bad = tmp_path / "nan.parquet"
    nan_sha = write_head(bad, weights=[1.0, float("nan"), 3.0])
    with pytest.raises(AestheticConfigError, match="finite"):
        load_head(tmp_path, settings_for("nan.parquet", nan_sha))
    thumb = tmp_path / "thumb.parquet"
    thumb_sha = write_head(thumb, weights=[1.0], binding=binding_of({**ACTIVE, "thumb_long_side": 512}))
    with pytest.raises(AestheticConfigError, match="thumb_long_side"):
        load_head(tmp_path, settings_for("thumb.parquet", thumb_sha))
    raw = tmp_path / "raw.parquet"
    raw_sha = write_head(raw, weights=[1.0], binding=binding_of(None))
    with pytest.raises(AestheticConfigError, match="not fitted on pipeline S2 vectors"):
        load_head(tmp_path, settings_for("raw.parquet", raw_sha))


def test_load_head_refuses_an_edited_binding(tmp_path: Path) -> None:
    head = tmp_path / "edited.parquet"
    write_head(head, weights=[1.0])
    table = pq.read_table(head)
    edited = table.set_column(
        table.column_names.index("tower_binding"),
        "tower_binding",
        pa.array([json.dumps(binding_of(ACTIVE) | {"x": 1})]),
    )
    pq.write_table(edited, head)
    with pytest.raises(AestheticConfigError, match="binding_sha256 does not match"):
        load_head(tmp_path, settings_for("edited.parquet", hashlib.sha256(head.read_bytes()).hexdigest()))


# ---- scoring -----------------------------------------------------------------------------------------------------
class FakeStore:
    """Test double of `Storage.read_table` for one table per key."""

    def __init__(self, tables: dict[str, pa.Table]) -> None:
        self.tables = tables

    def read_table(self, state: Any, key: str) -> pa.Table:
        return self.tables[key]


def embedding_state(shard: str) -> Any:
    entry = SimpleNamespace(key=f"gpu_pass/{shard}/a1/embedding.parquet", sha256="f" * 64, size=10)
    return SimpleNamespace(shard=shard, attempt_id="a1", stage_hash="sha256:s2", files=[entry])


def vectors_table(ids: list[str], vectors: np.ndarray[Any, Any], model_id: str = MODEL_REF) -> pa.Table:
    flat = pa.array(vectors.astype(np.float16).reshape(-1), pa.float16())
    return pa.table(
        {
            "content_id": ids,
            "model_id": [model_id] * len(ids),
            "vector": pa.FixedSizeListArray.from_arrays(flat, vectors.shape[1]),
            "stage_hash": ["sha256:s2"] * len(ids),
        }
    )


def test_scores_equal_w_dot_x_plus_b_and_refusals(tmp_path: Path) -> None:
    write_head(tmp_path / "h.parquet", weights=[1.0, 2.0, 3.0], bias=0.25)
    sha = hashlib.sha256((tmp_path / "h.parquet").read_bytes()).hexdigest()
    head = load_head(tmp_path, settings_for("h.parquet", sha))
    vectors = np.array([[0.5, 0.0, 0.5], [1.0, 1.0, -1.0]], np.float32)
    assert score_vectors(vectors, head).tolist() == pytest.approx([2.25, 0.25])
    assert score_vectors(vectors, head).dtype == np.float32
    with pytest.raises(AestheticConfigError, match="width"):
        score_vectors(np.zeros((1, 2), np.float32), head)
    state = embedding_state("s1")
    store = FakeStore({state.files[0].key: vectors_table(["c1", "c2"], vectors)})
    assert read_scores(store, [state], head, MODEL_REF) == pytest.approx({"c1": 2.25, "c2": 0.25})  # type: ignore[arg-type]
    with pytest.raises(AestheticConfigError, match="another model"):
        read_scores(store, [state], head, "other@rev:0")  # type: ignore[arg-type]
    assert digest_parts(sha, [state])[:2] == ["aesthetic", sha] and "sha256:s2" in digest_parts(sha, [state])


# ---- manifest column ---------------------------------------------------------------------------------------------
def decisions(contents: list[str | None]) -> pa.Table:
    rows = [
        {
            "occurrence_id": {"source_id": "a", "relative_path": f"p{i}.jpg"},
            "run_id": "r0",
            "content_id": c,
            "cluster_id": None,
            "outcome": "keep",
            "tags": [],
            "flags": [],
            "reasons": [],
            "model_ids": [],
            "config_hash": "sha256:" + "1" * 64,
            "stage_hash": "sha256:s8",
            "generated_tags": [],
        }
        for i, c in enumerate(contents)
    ]
    return pa.Table.from_pylist(rows, schema=DECISIONS_SCHEMA)


def on_settings() -> ExportSettings:
    block = {"enabled": True, "source": "head", "head": {"path": "h.parquet", "sha256": "a" * 64}}
    return ExportSettings.from_values({"export": EXPORT, "aesthetic": block}, ACTIVE, MODEL_REF)


def test_manifest_column_float32_nullable_and_off_has_none() -> None:
    table = build_manifest("a", [decisions(["c1", "c2", None])], on_settings(), scores={"c1": 2.5})
    assert table.schema.field("aesthetic_score").type == pa.float32()
    assert table["aesthetic_score"].to_pylist() == [2.5, None, None]  # no vector or never decoded: null
    assert table.column_names.index("aesthetic_score") < table.column_names.index("content_id")
    check_manifest(table, name="t")
    off = ExportSettings.from_values({"export": EXPORT})
    plain = build_manifest("a", [decisions(["c1"])], off)
    assert "aesthetic_score" not in plain.column_names
    with pytest.raises(ManifestError, match="exactly when"):
        build_manifest("a", [decisions(["c1"])], off, scores={"c1": 1.0})
    with pytest.raises(ManifestError, match="exactly when"):
        build_manifest("a", [decisions(["c1"])], on_settings())


def test_reader_refuses_a_wrong_column_type() -> None:
    table = build_manifest("a", [decisions(["c1"])], on_settings(), scores={"c1": 1.0})
    wrong = table.set_column(
        table.column_names.index("aesthetic_score"), "aesthetic_score", pa.array([1.0], pa.float64())
    )
    with pytest.raises(
        ManifestError, match="m.parquet: column 'aesthetic_score' has type double, expected float32"
    ):
        check_manifest(wrong, name="m.parquet")
