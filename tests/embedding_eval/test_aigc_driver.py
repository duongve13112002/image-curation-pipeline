"""Synthetic labelled vectors for the pilot's split and scoring orchestration."""

from pathlib import Path
from typing import Any, cast

import pyarrow as pa
import pytest

from curation.embedding_eval.aigc_config import PilotConfig
from curation.embedding_eval.aigc_driver import (
    PilotRow,
    augment_manifest,
    evaluate_population,
    join_s2_manifest,
    resolve_model_profile,
    run_models,
    validate_existing_store,
    validate_materialized_splits,
    write_report,
)


def test_main_wires_cuts_search_and_grouping(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import sys
    from types import SimpleNamespace

    import pyarrow.parquet as pq

    from curation.embedding_eval import aigc_driver, aigc_near, aigc_s2
    from curation.profile import load_profile
    from curation.storage import Storage, StorageSettings

    del load_profile
    for name in ("pilot.json", "manifest.parquet", "search.yaml", "model.yaml"):
        (tmp_path / name).write_text("{}")
    model = SimpleNamespace(name="m", identity="tower@rev", pipeline_profile="model.yaml")
    monkeypatch.setattr(PilotConfig, "from_dict", lambda _v: SimpleNamespace(models=[model]))
    monkeypatch.setattr(aigc_driver, "validate_materialized_splits", lambda *_: None)
    manifest = pa.Table.from_pylist([{"source_id": "ai", "status": "ok", "family": "f"}])
    monkeypatch.setattr(pq, "read_table", lambda *_: manifest)
    observed: dict[str, Any] = {}
    monkeypatch.setattr(aigc_near, "fitted_cuts", lambda root, path: (2, 0.9, {"source": path}))
    profile = SimpleNamespace(canonical_json=lambda: b"{}")
    monkeypatch.setattr("curation.profile.load_profile", lambda *_a, **_k: profile)
    monkeypatch.setattr(aigc_driver, "validate_existing_store", lambda *_: object())
    monkeypatch.setattr(StorageSettings, "from_config", lambda *_: object())
    monkeypatch.setattr(Storage, "open_read_only", lambda *_: SimpleNamespace(close=lambda: None))
    monkeypatch.setattr(aigc_s2, "require_fresh_s2", lambda *_: None)
    monkeypatch.setattr(aigc_s2, "collect_s2_vectors", lambda *_: pa.table({"x": [1]}))
    monkeypatch.setattr(aigc_driver, "augment_manifest", lambda *_: manifest)

    def merge(*args: Any) -> tuple[pa.Table, dict[str, int]]:
        observed["cuts"] = args[-2:]
        return manifest, {"near_edges": 0}

    monkeypatch.setattr(aigc_near, "merge_groups", merge)

    def run(*_args: Any, **kwargs: Any) -> dict[str, dict[str, bool]]:
        observed["evidence"] = kwargs["near_evidence"]
        return {"m": {"passed": True}}

    monkeypatch.setattr(aigc_driver, "run_models", run)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "aigc_driver",
            "--project-root",
            str(tmp_path),
            "--profile",
            "pilot.json",
            "--manifest",
            "manifest.parquet",
            "--fitted-cuts-profile",
            "cuts.yaml",
            "--dedup-search-profile",
            "search.yaml",
            "--run-id-prefix",
            "pilot",
            "--real-source",
            "real",
            "--presumed-source",
            "presumed",
        ],
    )
    aigc_driver.main()
    assert observed["cuts"] == (2, 0.9)
    assert observed["evidence"]["m"]["source"] == "cuts.yaml"
    assert observed["evidence"]["m"]["search_profile"] == "search.yaml"


def test_existing_store_accepts_original_sentinel_but_refuses_nonisolated() -> None:
    from types import SimpleNamespace

    from curation.profile import load_profile, thaw

    root = Path(__file__).resolve().parents[2]
    pipeline = load_profile(root / "experiments/aigc_pilot.siglip.example.yaml", project_root=root)
    assert validate_existing_store(pipeline, root).compute == "gpu"
    values = thaw(pipeline.values)
    values["storage"]["data_root"] = "data"
    wrapper = SimpleNamespace(values=values, get=lambda _key: values["storage"]["data_root"])
    with pytest.raises(ValueError, match="dedicated"):
        validate_existing_store(wrapper, root)


def test_search_profile_nondefault_setting_and_missing_key() -> None:
    from curation.dedup.settings import DedupSettings
    from curation.profile import load_profile, thaw

    root = Path(__file__).resolve().parents[2]
    pipeline = load_profile(root / "experiments/aigc_pilot.siglip.example.yaml", project_root=root)
    search = load_profile(root / "configs/curation.dev.smoke.yaml", project_root=root)
    values = thaw(pipeline.values)
    values["dedup"]["candidate_search"] = thaw(search.values["dedup"]["candidate_search"])
    values["dedup"]["candidate_search"]["k"] += 1
    assert DedupSettings.from_values(values).k == search.get("dedup.candidate_search.k") + 1
    del values["dedup"]["candidate_search"]["k"]
    with pytest.raises(ValueError, match="candidate_search.k"):
        DedupSettings.from_values(values)
    values["dedup"]["candidate_search"]["k"] = 7
    values["dedup"]["candidate_search"]["exact_below_occurrences"] = 17
    assert DedupSettings.from_values(values).exact_below_occurrences == 17
    del values["dedup"]["candidate_search"]["exact_below_occurrences"]
    with pytest.raises(ValueError, match="exact_below_occurrences"):
        DedupSettings.from_values(values)


def test_model_profile_is_project_relative_and_confined(tmp_path: Path) -> None:
    profiles = tmp_path / "pilot"
    profiles.mkdir()
    (profiles / "model.yaml").write_text("schema_version: 1\n", encoding="utf-8")
    assert resolve_model_profile(tmp_path, "pilot/model.yaml") == (profiles / "model.yaml").resolve()
    for name in ("../outside.yaml", str((profiles / "model.yaml").resolve())):
        with pytest.raises(ValueError, match="relative|escape"):
            resolve_model_profile(tmp_path, name)


def test_model_profile_refuses_symlink_escape(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    outside = tmp_path / "outside.yaml"
    outside.write_text("schema_version: 1\n", encoding="utf-8")
    try:
        (root / "link.yaml").symlink_to(outside)
    except OSError:
        pytest.skip("symbolic links are unavailable")
    with pytest.raises(ValueError, match="escapes"):
        resolve_model_profile(root, "link.yaml")


def test_augment_manifest_adds_real_and_presumed_but_excludes_rejections() -> None:
    positive = pa.Table.from_pylist(
        [
            {
                "source_id": "diffusion",
                "relative_path": "a.png",
                "family": "diffusion",
                "group": "a",
                "role": "ai",
                "status": "ok",
            },
            {
                "source_id": "diffusion",
                "relative_path": None,
                "family": "diffusion",
                "group": "b",
                "role": "ai",
                "status": "rejected",
            },
        ]
    )
    features = pa.Table.from_pylist(
        [
            {"source_id": "voc", "relative_path": "r.jpg", "content_id": "sha256:" + "a" * 64},
            {"source_id": "gold", "relative_path": "g.jpg", "content_id": "sha256:" + "b" * 64},
        ]
    )
    rows = augment_manifest(positive, features, {"voc": "real", "gold": "presumed"}).to_pylist()
    assert len(rows) == 3
    assert {row["role"] for row in rows} == {"ai", "real", "presumed"}
    with pytest.raises(ValueError, match="source"):
        augment_manifest(positive, features, {"voc": "real", "diffusion": "presumed"})


def test_negative_groups_use_voc_image_id_and_gold_folder() -> None:
    positive = pa.Table.from_pylist(
        [
            {
                "source_id": "ai",
                "relative_path": "a.png",
                "family": "ai",
                "group": "a",
                "role": "ai",
                "status": "ok",
            }
        ]
    )
    features = pa.Table.from_pylist(
        [
            {"source_id": "voc", "relative_path": "images/2007_000001.jpg", "content_id": "sha256:a"},
            {"source_id": "gold", "relative_path": "cats/a.jpg", "content_id": "sha256:b"},
            {"source_id": "gold", "relative_path": "cats/b.jpg", "content_id": "sha256:c"},
        ]
    )
    rows = augment_manifest(positive, features, {"voc": "real", "gold": "presumed"}).to_pylist()
    assert rows[1]["group"] == "voc:2007_000001"
    assert rows[2]["group"] == rows[3]["group"] == "gold:cats"


def test_negative_groups_refuse_invalid_source_paths() -> None:
    positive = pa.Table.from_pylist(
        [
            {
                "source_id": "ai",
                "relative_path": "a.png",
                "family": "ai",
                "group": "a",
                "role": "ai",
                "status": "ok",
            }
        ]
    )
    features = pa.Table.from_pylist(
        [{"source_id": "voc", "relative_path": "../escape.jpg", "content_id": "sha256:a"}]
    )
    with pytest.raises(ValueError, match="path"):
        augment_manifest(positive, features, {"voc": "real"})


def test_identical_voc_content_is_counted_once() -> None:
    positive = pa.Table.from_pylist(
        [
            {
                "source_id": "ai",
                "relative_path": "a.png",
                "family": "ai",
                "group": "a",
                "role": "ai",
                "status": "ok",
            }
        ]
    )
    features = pa.Table.from_pylist(
        [
            {
                "source_id": "voc",
                "relative_path": "cat/2007_000001.jpg",
                "content_id": "sha256:a",
                "model_id": "tower",
                "vector": [1.0],
            },
            {
                "source_id": "voc",
                "relative_path": "dog/2007_000001.jpg",
                "content_id": "sha256:a",
                "model_id": "tower",
                "vector": [1.0],
            },
        ]
    )
    manifest = augment_manifest(positive, features, {"voc": "real"})
    ai = pa.Table.from_pylist(
        [
            {
                "source_id": "ai",
                "relative_path": "a.png",
                "content_id": "sha256:b",
                "model_id": "tower",
                "vector": [0.0],
            }
        ]
    )
    rows = join_s2_manifest(pa.concat_tables([ai, features]), manifest, "tower")
    assert len(rows) == 2


def test_rejects_manifest_split_that_disagrees_with_pilot_profile() -> None:
    from types import SimpleNamespace

    config = SimpleNamespace(seed=4, dev_fraction=0.2, test_fraction=0.2, heldout_family="dalle3")
    positive = pa.Table.from_pylist(
        [
            {"group": "g", "family": "dalle3", "status": "ok", "split": "train"},
        ]
    )
    with pytest.raises(ValueError, match="split"):
        validate_materialized_splits(positive, cast(PilotConfig, config))


def test_pilot_holds_out_generator_and_reports_real_and_presumed() -> None:
    values = {
        "models": [{"name": "x", "identity": "tower@rev", "pipeline_profile": "configs/a.yaml"}],
        "download_budget_bytes": 2500000000,
        "seed": 4,
        "heldout_family": "heldout",
        "dev_fraction": 0.3,
        "test_fraction": 0.3,
        "dev_fpr_budget": 0.05,
        "confidence": 0.95,
        "max_fpr": 0.8,
        "min_recall": 0.8,
        "l2": 0.1,
        "max_iter": 100,
        "tolerance": 1e-8,
        "output_dir": "runs/t021p",
    }
    config = PilotConfig.from_dict(values)
    rows = []
    for family, role, vector in (
        ("train", "ai", [2.0]),
        ("real", "real", [-2.0]),
        ("gold", "presumed", [-1.5]),
        ("heldout", "ai", [1.5]),
    ):
        for i in range(30):
            key = f"{family}-{i}"
            rows.append(PilotRow(key, key, family, role, tuple(vector)))
    result = evaluate_population(rows, config)
    assert result["heldout_family"] == "heldout"
    assert result["positive_count"] == 30
    assert result["real_count"] > 0
    assert result["presumed_count"] > 0


def test_duplicate_content_cannot_cross_groups() -> None:
    row = PilotRow("same", "one", "x", "ai", (1.0,))
    duplicate = PilotRow("same", "two", "heldout", "ai", (1.0,))
    with pytest.raises(ValueError, match="group"):
        evaluate_population([row, duplicate], None)  # type: ignore[arg-type]


def test_duplicate_content_cannot_have_conflicting_labels() -> None:
    row = PilotRow("same", "group", "family", "ai", (1.0,))
    duplicate = PilotRow("same", "group", "family", "real", (1.0,))
    with pytest.raises(ValueError, match="conflicting"):
        evaluate_population([row, duplicate], None)  # type: ignore[arg-type]


def test_duplicate_content_is_not_counted_twice() -> None:
    row = PilotRow("same", "group", "family", "ai", (1.0,))
    with pytest.raises(ValueError, match="duplicate"):
        evaluate_population([row, row], None)  # type: ignore[arg-type]


def test_join_requires_exact_source_paths_and_model() -> None:
    features = pa.Table.from_pylist(
        [
            {
                "source_id": "positive",
                "relative_path": "image.png",
                "content_id": "sha256:" + "a" * 64,
                "model_id": "tower@rev",
                "vector": [1.0, 2.0],
            }
        ]
    )
    manifest = pa.Table.from_pylist(
        [
            {
                "source_id": "positive",
                "relative_path": "image.png",
                "group": "g",
                "family": "diffusion",
                "role": "ai",
            }
        ]
    )
    rows = join_s2_manifest(features, manifest, "tower@rev")
    assert rows[0].content_id == "sha256:" + "a" * 64
    with pytest.raises(ValueError, match="model"):
        join_s2_manifest(features, manifest, "other@rev")
    with pytest.raises(ValueError, match="manifest"):
        join_s2_manifest(features, pa.Table.from_pylist([]), "tower@rev")


def test_duplicate_join_selects_lexicographically_first_path() -> None:
    features = pa.Table.from_pylist(
        [
            {"source_id": "s", "relative_path": path, "content_id": "same", "model_id": "m", "vector": vector}
            for path, vector in [("b", [0.99, 0.01]), ("a", [1.0, 0.0])]
        ]
    )
    manifest = pa.Table.from_pylist(
        [
            {"source_id": "s", "relative_path": path, "group": "g", "family": "f", "role": "ai"}
            for path in ("b", "a")
        ]
    )
    assert join_s2_manifest(features, manifest, "m")[0].vector == (1.0, 0.0)


def test_report_is_model_specific_and_project_confined(tmp_path: Path) -> None:
    path = write_report(tmp_path, "runs/t021p", "model-a", {"passed": False})
    assert path.read_text(encoding="utf-8").find('"passed": false') >= 0
    with pytest.raises(ValueError):
        write_report(tmp_path, "runs/t021p", "../escape", {"passed": False})
    alternate = write_report(tmp_path, "runs/t021p/alternate", "model-a", {"passed": True})
    assert alternate.parent == tmp_path / "runs/t021p/alternate"
    with pytest.raises(ValueError):
        write_report(tmp_path, "runs/elsewhere", "model-a", {"passed": True})


def test_two_models_are_fit_and_reported_separately(tmp_path: Path) -> None:
    values = {
        "models": [
            {"name": "a", "identity": "tower@a", "pipeline_profile": "configs/a.yaml"},
            {"name": "b", "identity": "tower@b", "pipeline_profile": "configs/b.yaml"},
        ],
        "download_budget_bytes": 1000,
        "seed": 4,
        "heldout_family": "heldout",
        "dev_fraction": 0.3,
        "test_fraction": 0.3,
        "dev_fpr_budget": 0.05,
        "confidence": 0.95,
        "max_fpr": 0.8,
        "min_recall": 0.8,
        "l2": 0.1,
        "max_iter": 100,
        "tolerance": 1e-8,
        "output_dir": "runs/t021p",
    }
    manifest = []
    features: dict[str, list[dict[str, Any]]] = {"a": [], "b": []}
    for family, role, value in (
        ("train", "ai", 2.0),
        ("real", "real", -2.0),
        ("gold", "presumed", -1.5),
        ("heldout", "ai", 1.5),
    ):
        for i in range(30):
            name = f"{family}-{i}"
            manifest.append(
                {"source_id": family, "relative_path": name, "group": name, "family": family, "role": role}
            )
            for model in features:
                features[model].append(
                    {
                        "source_id": family,
                        "relative_path": name,
                        "content_id": f"sha256:{family}-{i}",
                        "model_id": f"tower@{model}",
                        "vector": [value],
                    }
                )
    manifest.append({**manifest[0], "relative_path": "train-0-z"})
    for items in features.values():
        items.append({**items[0], "relative_path": "train-0-z", "vector": [2.01]})
    result = run_models(
        tmp_path,
        PilotConfig.from_dict(values),
        pa.Table.from_pylist(manifest),
        {name: pa.Table.from_pylist(items) for name, items in features.items()},
    )
    assert set(result) == {"a", "b"}
    assert all((tmp_path / "runs/t021p" / f"{model}.json").is_file() for model in result)
    assert all(result[model]["embedding_duplicates"]["identities"][0]["count"] == 2 for model in result)
    assert all(
        result[model]["embedding_duplicates"]["identities"][0]["max_absolute_difference"]
        == pytest.approx(0.01)
        for model in result
    )
