"""Canonical form (decision 92): byte-identical anywhere, no process-local state; immutability; the command line."""

from __future__ import annotations

import copy
import dataclasses
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from curation.profile import FrozenDict, ProfileError, Sentinel, canonical_bytes, load_profile, thaw
from curation.profile.__main__ import main
from curation.profile.config import SCHEDULE_PATH, hashed_values
from profile_helpers import DEV_EXAMPLE, EXAMPLE, REPO, load_data, make_root, set_path, write_profile

SRC = REPO / "src"


def test_two_loads_from_different_working_directories_are_byte_identical(
    root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first_dir, second_dir = tmp_path / "cwd-one", tmp_path / "cwd-two" / "deeper"
    first_dir.mkdir()
    second_dir.mkdir(parents=True)
    results = []
    for cwd in (first_dir, second_dir):
        monkeypatch.chdir(cwd)
        config = load_profile(DEV_EXAMPLE, project_root=root)  # relative to the explicit root, never the cwd
        results.append((config.canonical_json(), config.config_hash(), config.stage_hash_inputs()))
    assert results[0] == results[1]


def test_the_same_files_in_two_places_give_the_same_bytes(root: Path, tmp_path: Path) -> None:
    other = make_root(tmp_path / "elsewhere" / "another-name")
    a = load_profile(DEV_EXAMPLE, project_root=root)
    b = load_profile(DEV_EXAMPLE, project_root=other)
    assert a.canonical_json() == b.canonical_json()
    assert a.origins == b.origins and a.files == b.files


def _cli_hash(cwd: Path, root: Path, profile: str, seed: str) -> str:
    env = {
        **os.environ,
        "PYTHONPATH": str(SRC),
        "PYTHONHASHSEED": seed,
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1",
    }
    done = subprocess.run(
        [sys.executable, "-B", "-m", "curation.profile", profile, "--project-root", str(root)],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout.splitlines()[0]


def test_two_processes_with_different_hash_seeds_and_directories_print_the_same_hash(
    root: Path, tmp_path: Path
) -> None:
    one, two = tmp_path / "p1", tmp_path / "p2"
    one.mkdir()
    two.mkdir()
    first = _cli_hash(one, root, str(root / DEV_EXAMPLE), "0")
    second = _cli_hash(two, root, str(root / DEV_EXAMPLE), "12345")
    assert first == second and "sha256:" in first


def test_canonical_form_has_a_fixed_shape(root: Path, ready: dict[str, Any]) -> None:
    config = load_data(root, ready)
    raw = config.canonical_json()
    # the hashed form omits `gpu_pass.schedule` in eager mode (T-030 Part 3 design D4: eager keeps its old hashes)
    assert raw == canonical_bytes(hashed_values(config.values))
    assert config.get(SCHEDULE_PATH) == "eager" and raw != canonical_bytes(config.values)
    parsed = json.loads(raw)
    assert list(parsed) == sorted(parsed)
    assert raw == json.dumps(parsed, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode(
        "utf-8"
    )
    assert config.config_hash().startswith("sha256:") and len(config.config_hash()) == len("sha256:") + 64


def test_a_sentinel_never_equals_a_string_in_the_canonical_form(root: Path) -> None:
    config = load_profile(EXAMPLE, project_root=root)
    assert b'{"$sentinel":"fit_from_gt"}' in config.canonical_json()
    assert canonical_bytes(Sentinel("deploy_required")) != canonical_bytes("deploy_required")


def test_text_values_are_not_normalised_in_the_canonical_bytes(root: Path, ready: dict[str, Any]) -> None:
    composed, decomposed = "Áo", "Áo"  # NFC vs NFD spellings of one keyword: data is never normalised
    ready["embedding"]["main_model"]["candidates"] = ["siglip2-so400m", composed]
    one = load_data(root, ready).canonical_json()
    ready["embedding"]["main_model"]["candidates"] = ["siglip2-so400m", decomposed]
    two = load_data(root, ready).canonical_json()
    assert one != two and composed.encode() in one and decomposed.encode() in two


def test_a_change_of_any_value_changes_the_hash_and_a_comment_does_not(
    root: Path, ready: dict[str, Any]
) -> None:
    first = load_data(root, ready)
    file = write_profile(root, ready)
    file.write_text("# a comment that is not configuration\n" + file.read_text("utf-8"), "utf-8")
    assert load_profile(file.name, project_root=root).config_hash() == first.config_hash()
    set_path(ready, "decision.recall_target", 0.97)
    assert load_data(root, ready).config_hash() != first.config_hash()


def test_the_config_is_immutable_and_holds_only_values(root: Path, ready: dict[str, Any]) -> None:
    config = load_data(root, ready)
    assert {f.name for f in dataclasses.fields(config)} == {"values", "origins", "files"}
    assert set(vars(config)) == {"values", "origins", "files"}  # no lock, cache, path or process state
    with pytest.raises(dataclasses.FrozenInstanceError):
        config.values = FrozenDict({})  # type: ignore[misc]
    with pytest.raises(TypeError):
        config["status"] = "template"  # type: ignore[index]
    with pytest.raises(TypeError):
        config.values["vlm"]["image_max_side"] = 1
    assert isinstance(config["vlm"]["backends"]["main"]["base_urls"], tuple)
    assert not hasattr(config.values, "__dict__")


def test_the_config_survives_copy_and_a_round_trip_through_plain_data(
    root: Path, ready: dict[str, Any]
) -> None:
    config = load_data(root, ready)
    assert copy.deepcopy(config).canonical_json() == config.canonical_json()
    assert canonical_bytes(hashed_values(thaw(config.values))) == config.canonical_json()


def test_the_load_never_modifies_the_profile_files(root: Path) -> None:
    before = {p: p.read_bytes() for p in (root / "configs").rglob("*.yaml")}
    load_profile(DEV_EXAMPLE, project_root=root, mode=None)
    assert {p: p.read_bytes() for p in before} == before


# --- command line -------------------------------------------------------------------------------------------


def test_cli_accepts_a_template_at_inspect_level_and_lists_sentinels(
    root: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(root / "configs")
    assert main([os.path.join("..", DEV_EXAMPLE), "--project-root", str(root)]) == 0
    out = capsys.readouterr().out
    assert out.startswith("accepted at inspect level: template profile, hash sha256:")
    assert "sentinel fit_from_gt" in out and "integrity.min_side_px" in out


def test_cli_refuses_a_run_mode_and_prints_every_problem(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([str(root / EXAMPLE), "--project-root", str(root), "--mode", "route"]) == 1
    err = capsys.readouterr().err
    assert err.startswith("profile refused: ") and "status 'template'" in err
    assert err.count("[sentinel]") >= 5


def test_cli_rejects_a_bad_command_line(root: Path) -> None:
    with pytest.raises(SystemExit) as info:
        main([str(root / EXAMPLE), "--project-root", str(root), "--mode", "bogus"])
    assert info.value.code == 2
    with pytest.raises(SystemExit) as info:
        main([str(root / EXAMPLE)])  # the project root is never guessed
    assert info.value.code == 2


def test_a_missing_project_root_and_a_missing_file_are_refused(tmp_path: Path) -> None:
    with pytest.raises(ProfileError) as info:
        load_profile("x.yaml", project_root=tmp_path / "nope")
    assert info.value.problems[0].code == "root"
    with pytest.raises(ProfileError) as info:
        load_profile("x.yaml", project_root=tmp_path)
    assert info.value.problems[0].code == "file"


def test_extends_cycles_missing_parents_and_both_parent_keys_are_refused(root: Path) -> None:
    cases = {
        "a.yaml": "schema_version: 1\nextends: b.yaml\n",
        "b.yaml": "schema_version: 1\nextends: a.yaml\n",
        "missing.yaml": "schema_version: 1\nextends: nowhere.yaml\n",
        "both.yaml": "schema_version: 1\nextends: configs/curation.example.yaml\noverlay_of: configs/curation.example.yaml\n",
        "wide-overlay.yaml": "schema_version: 1\noverlay_of: configs/curation.example.yaml\nvlm: {image_max_side: 1}\n",
        "bad-parent.yaml": "schema_version: 1\nextends: [a, b]\n",
    }
    expected = {
        "a.yaml": "parent_cycle",
        "missing.yaml": "parent_missing",
        "both.yaml": "parent",
        "wide-overlay.yaml": "overlay",
        "bad-parent.yaml": "parent",
    }
    for name, text in cases.items():
        (root / name).write_text(text, encoding="utf-8")
    for name, code in expected.items():
        with pytest.raises(ProfileError) as info:
            load_profile(name, project_root=root)
        assert code in {p.code for p in info.value.problems}, (name, info.value)


def test_an_overlay_cannot_carry_a_model_threshold_or_prompt_block(root: Path) -> None:
    (root / "o.yaml").write_text(
        "schema_version: 1\noverlay_of: configs/curation.example.yaml\nrouter: {present_p_min: 0.5}\n"
        "filters: {}\nembedding: {}\n",
        encoding="utf-8",
    )
    with pytest.raises(ProfileError) as info:
        load_profile("o.yaml", project_root=root)
    refused = {p.path for p in info.value.problems if p.code == "overlay"}
    assert refused == {"router", "filters", "embedding"}


def test_a_parent_path_is_relative_to_the_file_that_names_it(root: Path) -> None:
    nested = root / "profiles" / "team"
    nested.mkdir(parents=True)
    shutil.copy(root / DEV_EXAMPLE, nested / "dev.yaml")
    shutil.copy(root / EXAMPLE, nested / "curation.example.yaml")
    config = load_profile("profiles/team/dev.yaml", project_root=root)
    assert [f.name for f in config.files] == ["profiles/team/curation.example.yaml", "profiles/team/dev.yaml"]
    assert config.canonical_json() == load_profile(DEV_EXAMPLE, project_root=root).canonical_json()
