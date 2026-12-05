"""T-030 Part 3 (decision 425): the profile key `gpu_pass.schedule.mode`.

The key is required, `eager` in every shipped profile, and an eager profile keeps every hash it had before the key
existed (design D4): the four pinned values below were measured at `4abaf2a`, before the change.

Platform note (Linux and Python 3.11): pure data validation of YAML text; no OS call beyond the project root fixture."""

from __future__ import annotations

import hashlib
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from curation.profile import load_profile, thaw
from curation.profile.config import SCHEDULE_PATH, canonical_bytes, hashed_values
from profile_helpers import REPO, del_path, has_problem, load_data, problems_of, set_path


@pytest.mark.parametrize(
    "key,value", [("resize", "shortest_edge"), ("mean", [0.5, 0.5, 0.5]), ("std", [0.5, 0.5, 0.5])]
)
def test_mistral_geometry_refused_for_unselected_entry(
    root: Path, ready: dict[str, Any], key: str, value: Any
) -> None:
    path = f"models.mistral-multimodal-embed-1b.input.{key}"
    set_path(ready, path, value)
    assert has_problem(problems_of(root, ready), path)


def test_mistral_keys_refused_on_other_adapter(root: Path, ready: dict[str, Any]) -> None:
    path = "models.siglip2-so400m.input.mistral_size"
    set_path(ready, path, 448)
    assert has_problem(problems_of(root, ready), path)


# measured at 4abaf2a with `python -B -m curation.profile <file> --project-root .` (tasks/active/T-030.md, design D4)
PINNED = {
    "configs/curation.example.yaml": "sha256:c135d809b9a6a575859813896a8d1289392b3114b2d00e75f3855e2d68be5760",
    "configs/curation.dev.example.yaml": "sha256:e24f2727c99bca297185f2755b87852953952cdd6e0fe2dc918191c534126dcb",
    "configs/curation.server.proposal.yaml": "sha256:6137ba13445cda8b73ce83e8f1c3f6ad9423322c7286f4fc6f6157f50eb8c975",
    "configs/curation.dev.e2elarge.yaml": "sha256:29b3b90d4cac7045ddb46ac70bdea934106573667f91cfff99b1c810e9d9485d",
}


# Full profile identity includes the deployment clocks (decision 445 sets only the dev family) and, since decision 480,
# the user's credential file names and, since T-VLMCAL (decision 513), `vlm.stage.calibration_use` and
# `calibration_sha256`; measured after T-VLMCAL with `config_hash()` (`.tmp/T-VLMCAL/pins.py`). T-032 (decision 461)
# adds the probe keys, which every shipped profile holds disabled, so `hashed_values` leaves them out and these values
# do not move (fix round 1, RV2-2). T-KWFIX added `fit.calibration.isotonic_min_block_rows` in the example (all four
# inherit it); T-GPUSTART (decisions 520, 521, 527) added the four GPU worker lifecycle keys (measured dev values in the
# dev family). The merge of main a804c232 into T-GPUSTART re-measured every row (both key groups present) with
# `python -B -m curation.profile <file> --project-root .`. The legacy pin below still holds once the later key groups
# are removed (no other value moved). T-KWREFIT added `fit.vlm_label_exclusions` in the example (all four inherit it; was
# 39cb0283..., c5f1cac2..., 3813344d..., e18b914c...; with only that key removed the old values come back,
# `.tmp/T-KWREFIT/pins2.py`).
# T-AF-15: the explicit S4 reservation changes each full profile identity (decision 681).
# T-AF-02: `storage.claim_lease_s` is an operational clock (`reads.UNHASHED_CLOCKS`): it moves these whole-profile
# hashes only, never a stage hash. T-AF-08 (merged on top): representative priority and doubt actions move all four.
# T-AF-25: gpu_scratch_gb enters the full profile identity; removing it restores each previous pin.
# T-AF-26 (merged on top of T-AF-25): the new required key `models.*.onnx.inter_op_threads` in the shared base
# profile moves all four again.
# T-ANCHORWRITE + T-AF-23b (merged together): `storage.posix.filesystems` (decision 713; left out of every stage view)
# and the admission budgets `concepts.probe.population_cache_max_bytes`, `decision.run.cluster_index_max_bytes` move all
# four whole-profile hashes only (was 153c632d..., a003739d..., e4aeacac..., 65666cb5...).
# T-APPLYSTOP (`apply.teardown_timeout_s`, an unhashed clock) and T-S2OVERLAP (`gpu_pass.cpu_head_workers`, outside
# every stage view) move all four whole-profile hashes only (was e425def2..., a97be468..., 21c44769..., 4a46735d...).
WITH_CLOCKS = {
    "configs/curation.example.yaml": "sha256:ffcc6b859a5057f32f7a4ddefb5133a6927a42b54c3422243aece4626118e9c2",
    "configs/curation.dev.example.yaml": "sha256:85d4ed65abda5f10dc918a315827f28444bf88c1e7d4cac627146212095002a1",
    "configs/curation.server.proposal.yaml": "sha256:bd45f2637193534d6f186a38175e92ca44cad4aad581197945e3d96b25c887de",
    "configs/curation.dev.e2elarge.yaml": "sha256:4dc9b01c92369ade865adaa6c370bbe0670fb1928fbbba4d3cad4e61f2d93078",
}
GPU_LIFECYCLE = (("gpu_pass",), ("concepts", "run"))  # T-GPUSTART: blocks holding the two new keys each
# T-032: the keys added after 4abaf2a; with the probe off none of them reaches a hash
LATER_KEYS = (
    ("concepts", "probe"),
    ("router", "probe"),
    ("decision", "probe"),
    ("fit", "false_flag_budget", "probe_doubt"),
    ("fit", "probe_confirm"),  # T-032 Part 3: hash-inert under `rule: precision` and while the probe is off
    ("fit", "false_clear_budget"),
)

# Decision 480 renamed the credential files after the 4abaf2a pins; the legacy check restores the earlier names, so
# any other change still moves PINNED. The dev family already named the user's cloud key files (decisions 233, 236).
PRE_480_BASE = {
    ("vlm", "backends", "cloud_claude", "api_key_file"): ".secrets/anthropic.key",
    ("vlm", "backends", "cloud_gemini", "api_key_file"): ".secrets/gemini.key",
}
PRE_480_DEV = {("model_store", "download", "token_key_file"): None}


def _restore_pre_480(legacy: dict[str, Any], name: str) -> None:
    for path, old in (PRE_480_DEV if "curation.dev." in name else PRE_480_BASE).items():
        node = legacy
        for part in path[:-1]:
            node = node[part]
        node[path[-1]] = old


@pytest.mark.parametrize("name", sorted(PINNED))
def test_deployment_clocks_apply_only_to_the_dev_profile_family(name: str) -> None:
    values = load_profile(REPO / name, project_root=REPO)
    clocks = ("runtime.teardown_timeout_s", "storage.map_timeout_s")
    if "curation.dev." in name:
        assert tuple(values.get(key) for key in clocks) == (0.3, 1.7)
    else:
        assert all(values.get(key).name == "deploy_required" for key in clocks)
    different = thaw(values.values)
    for key in clocks:
        set_path(different, key, 2.25)
    other = replace(values, values=different)
    assert values.config_hash() != other.config_hash()
    assert values.stage_hash_inputs() == other.stage_hash_inputs()
    assert all(
        values.stage_hash_input(stage) == other.stage_hash_input(stage)
        for stage in values.stage_hash_inputs()
    )


@pytest.mark.parametrize("name", sorted(PINNED))
def test_a_shipped_profile_is_eager_and_keeps_its_hash(name: str) -> None:
    config = load_profile(REPO / name, project_root=REPO)
    assert config.get(SCHEDULE_PATH) == "eager"
    assert config.config_hash() == WITH_CLOCKS[name]
    legacy = thaw(hashed_values(config.values))
    # T-EMB-CLIPSTRAL adds a candidate after the historical pins.
    del legacy["models"]["mistral-multimodal-embed-1b"]
    del legacy["models"]["mistral-multimodal-embed-1b-text"]
    legacy["embedding"]["main_model"]["candidates"].remove("mistral-multimodal-embed-1b")
    # Decision 681 added this after the legacy pins.
    del legacy["dedup"]["candidate_search"]["vram_reservation_gb"]
    del legacy["dedup"]["candidate_search"]["index"]["gpu_scratch_gb"]
    del legacy["runtime"]["teardown_timeout_s"], legacy["storage"]["map_timeout_s"]
    del legacy["storage"]["claim_lease_s"]
    del legacy["apply"]["teardown_timeout_s"]  # T-APPLYSTOP, after the pins
    del legacy["gpu_pass"]["cpu_head_workers"]  # T-S2OVERLAP (decision 717), after the pins
    assert "cluster_index_max_bytes" not in legacy["decision"]["run"]  # operational budget is not identity
    for block in GPU_LIFECYCLE:
        node = legacy
        for part in block:
            node = node[part]
        del node["worker_start_timeout_s"], node["worker_exit_timeout_s"]
    for *parents, leaf in LATER_KEYS:
        node = legacy
        for part in parents:
            node = node[part]
        assert leaf not in node
    # T-VLMCAL keys came after the 4abaf2a pins; any other change still moves PINNED
    del legacy["vlm"]["stage"]["calibration_use"], legacy["vlm"]["stage"]["calibration_sha256"]
    del legacy["fit"]["calibration"]["isotonic_min_block_rows"]  # T-KWFIX (decision 545), after the pins too
    del legacy["fit"]["vlm_label_exclusions"]  # T-KWREFIT (decision 561), after the pins too
    del legacy["input"]["folder_mode"]["folder_name_format"]  # T-AF-19, decision 675
    for model in legacy["models"].values():  # T-AF-26 (PF-011) added `onnx.inter_op_threads` after the pins
        if isinstance(model, dict) and isinstance(model.get("onnx"), dict):
            del model["onnx"]["inter_op_threads"]
    del legacy["storage"]["posix"]["filesystems"]  # T-ANCHORWRITE (decision 713), after the pins
    if not legacy["storage"]["posix"]:
        del legacy["storage"]["posix"]
    legacy["concepts"].get("probe", {}).pop("population_cache_max_bytes", None)  # T-AF-23b, after the pins
    if "curation.dev." not in name:
        legacy["ground_truth"]["silver"]["families"] = {}  # T-AF-19 base example mapping
    _restore_pre_480(legacy, name)
    assert "sha256:" + hashlib.sha256(canonical_bytes(legacy)).hexdigest() == PINNED[name]


def test_an_eager_profile_hashes_no_schedule_key_and_lazy_does(root: Path, ready: dict[str, Any]) -> None:
    eager = load_data(root, ready)
    set_path(ready, SCHEDULE_PATH, "lazy")
    lazy = load_data(root, ready)  # the non-default value is accepted at the inspect level
    assert lazy.get(SCHEDULE_PATH) == "lazy"
    assert b'"schedule"' not in eager.canonical_json()
    assert b'"schedule":{"mode":"lazy"}' in lazy.canonical_json()
    assert eager.config_hash() != lazy.config_hash()
    assert SCHEDULE_PATH not in eager.stage_view("S2")
    assert lazy.stage_view("S2")[SCHEDULE_PATH] == "lazy"
    views_eager, views_lazy = eager.stage_hash_inputs(), lazy.stage_hash_inputs()
    assert b"schedule" not in views_eager["S2"]
    assert views_eager["S2"] != views_lazy["S2"]
    # the key is read by S2 only: no other stage's hash input moves with it
    assert {s for s in views_eager if views_eager[s] != views_lazy[s]} == {"S2"}


def test_hashed_values_drops_only_the_eager_block() -> None:
    eager: dict[str, Any] = {"gpu_pass": {"compute": "gpu", "schedule": {"mode": "eager"}}, "x": 1}
    lazy = {"gpu_pass": {"compute": "gpu", "schedule": {"mode": "lazy"}}, "x": 1}
    assert hashed_values(eager) == {"gpu_pass": {"compute": "gpu"}, "x": 1}
    assert eager["gpu_pass"]["schedule"] == {"mode": "eager"}  # the input is not changed
    assert hashed_values(lazy) is lazy
    assert hashed_values({"x": 1}) == {"x": 1}  # no block: left alone (the loader refuses it)


@pytest.mark.parametrize("value", ["sometimes", None, True, 1, {"mode": "eager"}], ids=repr)
def test_another_value_is_refused(root: Path, ready: dict[str, Any], value: Any) -> None:
    set_path(ready, SCHEDULE_PATH, value)
    assert has_problem(problems_of(root, ready), SCHEDULE_PATH)


@pytest.mark.parametrize("path", [SCHEDULE_PATH, "gpu_pass.schedule"])
def test_a_missing_key_is_refused_by_name(root: Path, ready: dict[str, Any], path: str) -> None:
    del_path(ready, path)
    assert has_problem(problems_of(root, ready), path)


def test_an_unknown_key_of_the_block_is_refused(root: Path, ready: dict[str, Any]) -> None:
    set_path(ready, "gpu_pass.schedule.late", ["watermark_p"])  # the late slots are derived, never typed
    assert has_problem(problems_of(root, ready), "gpu_pass.schedule.late")


def test_lazy_is_refused_in_fit_mode_and_names_the_key(root: Path, ready: dict[str, Any]) -> None:
    set_path(ready, SCHEDULE_PATH, "lazy")
    found = [p for p in problems_of(root, ready, "fit") if p.path == SCHEDULE_PATH]
    assert found and "reads the scores of every content" in found[0].message
    set_path(ready, SCHEDULE_PATH, "eager")
    assert not has_problem(problems_of(root, ready, "fit"), SCHEDULE_PATH)


@pytest.mark.parametrize("mode", ["score", "route", "decide"])
def test_lazy_is_accepted_in_score_route_and_decide(root: Path, ready: dict[str, Any], mode: str) -> None:
    """The late pass, the S5 split and the freshness chain exist: only `fit` refuses the lazy schedule."""
    set_path(ready, SCHEDULE_PATH, "lazy")
    assert not has_problem(problems_of(root, ready, mode), SCHEDULE_PATH)
    assert not problems_of(root, ready, mode)  # nothing else of the ready profile depends on the mode
