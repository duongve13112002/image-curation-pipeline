"""F-032, AGENTS section 6: writable cache nested inside an input root must be refused."""

import os
import subprocess
from pathlib import Path

import pytest

from curation.profile import ProfileError
from curation.profile.problems import Ctx, PathUse, Problem
from curation.profile.rules import _paths
from curation.profile.yamlio import Mark
from profile_helpers import load_data, make_root, ready_data, set_path


def test_cache_inside_input_is_refused(tmp_path: Path) -> None:
    (tmp_path / "crawl").mkdir()
    mark = Mark("profile.yaml", 1, 1)
    ctx = Ctx(
        path_uses=[
            PathUse("input.sources[0].root", "location_input", "crawl", mark),
            PathUse("paths.cache_dir", "project_dir_write", "crawl/cache", mark),
        ]
    )
    _paths({"storage": {"backend": "posix"}}, ctx, tmp_path)
    assert any(p.path == "paths.cache_dir" for p in ctx.problems), "writable cache accepted in input"
    assert not (tmp_path / "crawl" / "cache").exists()


@pytest.mark.parametrize("absolute", [False, True])
def test_data_relative_write_uses_data_root(tmp_path: Path, absolute: bool) -> None:
    root = tmp_path / "project"
    root.mkdir()
    data = root / "other-data"
    data.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    link = root / "redirect"
    if os.name == "nt":
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(outside)], check=True, capture_output=True
        )
    else:
        link.symlink_to(outside, target_is_directory=True)
    mark = Mark("profile.yaml", 1, 1)
    values = {"storage": {"backend": "posix", "data_root": str(data) if absolute else "other-data"}}

    def check() -> list[Problem]:
        ctx = Ctx(path_uses=[PathUse("test.output", "data_relative_write", "redirect", mark)])
        _paths(values, ctx, root)
        return ctx.problems

    assert not check()
    nested = data / "redirect"
    if os.name == "nt":
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(nested), str(outside)], check=True, capture_output=True
        )
    else:
        nested.symlink_to(outside, target_is_directory=True)
    assert any(p.path == "test.output" for p in check())


def test_read_only_project_directory_is_not_a_write(tmp_path: Path) -> None:
    mark = Mark("profile.yaml", 1, 1)
    ctx = Ctx(
        path_uses=[
            PathUse("input.sources[0].root", "location_input", "crawl", mark),
            PathUse("ground_truth.gold_source.root", "project_dir", "crawl/gold", mark),
        ]
    )
    _paths({"storage": {"backend": "posix"}}, ctx, tmp_path)
    assert not ctx.problems


@pytest.mark.parametrize(
    "key",
    [
        "ground_truth.voc_import.target_root",
        "ground_truth.voc_import.labels_file",
        "fit.report_root",
        "fit.evidence_root",
        "paths.cache_dir",
        "paths.models_dir",
        "review.agents.work_dir",
    ],
)
def test_writable_profile_path_inside_input_is_refused(tmp_path: Path, key: str) -> None:
    root = make_root(tmp_path / "project")
    config = ready_data(root)
    config["input"]["sources"][0]["root"] = "crawl"
    if key.startswith("ground_truth.voc_import."):
        config["ground_truth"]["voc_import"] = {
            "source_root": "voc",
            "target_root": "gold",
            "labels_file": "labels.parquet",
            "images_dir": "JPEGImages",
            "annotations_dir": "Annotations",
            "image_sets_dir": "ImageSets/Main",
            "image_set": "train",
            "image_suffix": ".jpg",
            "label_source": "class_files",
            "classes": 1,
            "images_per_class": 1,
            "multi_label_fraction": 0.0,
            "seed": 1,
            "workers": 1,
            "timeout_s": 60,
        }
    set_path(config, key, "alternate/output")
    load_data(root, config, mode="score")
    set_path(config, key, "crawl/output")
    with pytest.raises(ProfileError) as exc:
        load_data(root, config, mode="score")
    assert any(problem.path == key and "read-only" in problem.message for problem in exc.value.problems)


def test_explicit_model_path_in_input_is_read_only(tmp_path: Path) -> None:
    root = make_root(tmp_path / "project")
    config = ready_data(root)
    config["input"]["sources"][0]["root"] = "crawl"
    set_path(config, "models.siglip2-so400m.path", "crawl/model")
    load_data(root, config, mode="score")


@pytest.mark.parametrize(
    "key",
    [
        "ground_truth.output.root",
        "input.folder_mode.create_context.export_dir",
        "concepts.probe.calibrator_artifact",
        "router.calibrator.artifact",
        "router.reference.artifact",
        "vlm.budget_ledger",
        "fit.vlm_artifact",
    ],
)
def test_data_rooted_output_junction_inside_input_is_refused(tmp_path: Path, key: str) -> None:
    root = make_root(tmp_path / "project")
    config = ready_data(root)
    config["input"]["sources"][0]["root"] = "crawl"
    config["storage"]["data_root"] = "data"
    if key == "router.reference.artifact":
        config["router"]["reference"] = {
            "features": ["z", "ref_max_z"],
            "artifact": "router_reference_calibrator.json",
            "present_p_min": 0.95,
            "absent_p_max": 0.05,
            "absent_proto_cos_max": 0.1,
            "candidate_p_min": 0.3,
        }
    set_path(config, key, "redirect")
    (root / "crawl").mkdir(exist_ok=True)
    (root / "data").mkdir(exist_ok=True)
    load_data(root, config, mode="score")
    link = root / "data" / "redirect"
    try:
        link.symlink_to(root / "crawl", target_is_directory=True)
    except OSError as exc:
        if os.name != "nt":
            pytest.skip(f"directory symlink unavailable: {exc}")
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(root / "crawl")], check=True, capture_output=True
        )
    with pytest.raises(ProfileError) as caught:
        load_data(root, config, mode="score")
    assert any(
        p.path == key and ("read-only" in p.message or "outside" in p.message) for p in caught.value.problems
    )


@pytest.mark.parametrize("name", ["..", "/absolute", "nested/name", "nested\\name"])
def test_untagged_component_refuses_unsafe_names(tmp_path: Path, name: str) -> None:
    root = make_root(tmp_path / "project")
    config = ready_data(root)
    config["export"]["untagged_folder"] = name
    with pytest.raises(ProfileError) as exc:
        load_data(root, config, mode="score")
    assert any(p.path == "export.untagged_folder" for p in exc.value.problems)


@pytest.mark.parametrize("destination", ["crawl", "elsewhere", "output"])
def test_untagged_component_refuses_resolved_escape(tmp_path: Path, destination: str) -> None:
    root = make_root(tmp_path / "project")
    config = ready_data(root)
    config["input"]["sources"][0]["root"] = "crawl"
    config["apply"]["output_root"] = "output"
    config["export"]["untagged_folder"] = "other-untagged"
    for name in ("crawl", "output", "elsewhere"):
        (root / name).mkdir(exist_ok=True)
    load_data(root, config, mode="score")
    link = root / "output" / "other-untagged"
    try:
        link.symlink_to(root / destination, target_is_directory=True)
    except OSError as exc:
        if os.name != "nt":
            pytest.skip(f"directory symlink unavailable: {exc}")
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(root / destination)], check=True, capture_output=True
        )
    with pytest.raises(ProfileError) as caught:
        load_data(root, config, mode="score")
    assert any(p.path == "export.untagged_folder" for p in caught.value.problems)


def test_untagged_component_is_compared_to_input_roots(tmp_path: Path) -> None:
    mark = Mark("profile.yaml", 1, 1)
    ctx = Ctx(
        path_uses=[
            PathUse("input.sources[0].root", "location_input", "output/kept", mark),
            PathUse("export.untagged_folder", "component_write:apply.output_root", "kept", mark),
        ]
    )
    _paths({"storage": {"backend": "posix"}, "apply": {"output_root": "output"}}, ctx, tmp_path)
    assert any(p.path == "export.untagged_folder" and "read-only" in p.message for p in ctx.problems)


def test_context_in_place_is_opt_in(tmp_path: Path) -> None:
    root = make_root(tmp_path / "project")
    config = load_data(root, ready_data(root), mode="score")
    assert config.get("input.folder_mode.create_context.enabled") is False
    assert config.get("input.folder_mode.create_context.output") == "export"


@pytest.mark.parametrize("name", ["../escape", "/absolute", "a\\b"])
def test_model_artifact_component_refuses_invalid_path(tmp_path: Path, name: str) -> None:
    root = make_root(tmp_path / "project")
    config = ready_data(root)
    config["models"]["siglip2-so400m"]["files"][0]["path"] = name
    with pytest.raises(ProfileError) as exc:
        load_data(root, config, mode="score")
    assert any(p.path == "models.siglip2-so400m.files[0].path" for p in exc.value.problems)


@pytest.mark.parametrize("destination", ["crawl", "elsewhere"])
def test_model_artifact_component_refuses_junction_escape(tmp_path: Path, destination: str) -> None:
    root = make_root(tmp_path / "project")
    config = ready_data(root)
    config["input"]["sources"][0]["root"] = "crawl"
    config["models"]["siglip2-so400m"]["files"][0]["path"] = "redirect/config.json"
    folder = root / config["paths"]["models_dir"] / "siglip2-so400m"
    folder.mkdir(parents=True, exist_ok=True)
    (root / "crawl").mkdir(exist_ok=True)
    (root / "elsewhere").mkdir(exist_ok=True)
    load_data(root, config, mode="score")
    link = folder / "redirect"
    try:
        link.symlink_to(root / destination, target_is_directory=True)
    except OSError as exc:
        if os.name != "nt":
            pytest.skip(f"directory symlink unavailable: {exc}")
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(root / destination)], check=True, capture_output=True
        )
    with pytest.raises(ProfileError) as caught:
        load_data(root, config, mode="score")
    assert any(p.path == "models.siglip2-so400m.files[0].path" for p in caught.value.problems)
