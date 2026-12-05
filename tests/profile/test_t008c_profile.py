"""T-008c profile keys: the second NSFW model's registry options, head and cut points. Each key has an accepted non-default
value that reaches the config and a refusal that names the key (AGENTS.md section 5). Plus the one cross-field rule of
the task (a declared working set of 0 only for the CPU provider).

Platform note (Linux and Python 3.11): pure data validation of YAML text; no file system or OS call beyond the project
root fixture; nothing 3.12-only."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from curation.profile import Sentinel, thaw
from profile_helpers import del_path, get_path, has_problem, load_data, problems_of, set_path

_HEAD = "gpu_pass.heads.nudenet"
_MODEL = "models.nudenet-320n"
_GATED = {"mode": "nsfw_level_at_least", "min_nsfw_level": 1.5}


def _case(path: str, value: Any, label: str) -> Any:
    return pytest.param(path, value, id=f"{path}={label}")


# (path, accepted non-default value): the example's value differs
OVERRIDES = [
    _case(f"{_HEAD}.enabled", False, "off"),
    _case(f"{_HEAD}.model", "nudenet-640m", "the larger detector"),
    _case(
        f"{_HEAD}.class_levels", {"FACE": "ignore", "BODY": "explicit", "COVER": "suggestive"}, "another map"
    ),
    _case(f"{_HEAD}.run_on", _GATED, "gated"),
    _case(
        f"{_HEAD}.run_on", {"mode": "nsfw_level_at_least", "min_nsfw_level": "fit_from_gt"}, "gated, unfitted"
    ),
    _case(f"{_MODEL}.onnx.provider", "cuda", "cuda"),
    _case(f"{_MODEL}.onnx.intra_op_threads", 8, "eight threads"),
    _case(f"{_MODEL}.onnx.inter_op_threads", 3, "three inter-op threads"),
    _case(f"{_MODEL}.input.size", 640, "another size"),
    _case(f"{_MODEL}.vram_gb", 0, "zero on the cpu provider"),
    _case("filters.nsfw.nudenet_cuts.suggestive", 0.2, "0.2"),
    _case("filters.nsfw.nudenet_cuts.explicit", 0.95, "0.95"),
]

# (path, refused value, path the problem is reported at when it is not the key itself)
REFUSALS = [
    _case(f"{_HEAD}.enabled", "yes", "not a bool"),
    _case(f"{_HEAD}.model", "ghost", "not in the registry"),
    _case(f"{_HEAD}.class_levels", {}, "empty map"),
    _case(f"{_HEAD}.class_levels", {"FACE": "high"}, "unknown level"),
    _case(f"{_HEAD}.class_levels", ["FACE"], "a list"),
    _case(f"{_HEAD}.run_on.mode", "sometimes", "unknown mode"),
    _case(f"{_HEAD}.run_on.min_nsfw_level", -1, "negative"),
    _case(f"{_HEAD}.run_on.min_nsfw_level", "high", "text"),
    _case(f"{_MODEL}.onnx", {"provider": "cpu"}, "no thread count"),
    _case(f"{_MODEL}.onnx.provider", "tpu", "unknown provider"),
    _case(f"{_MODEL}.onnx.intra_op_threads", 0, "zero threads"),
    _case(f"{_MODEL}.onnx.inter_op_threads", 0, "zero inter-op threads"),
    _case(f"{_MODEL}.vram_gb", -1, "negative"),
    _case("filters.nsfw.nudenet_cuts.suggestive", 1.5, "above 1"),
    _case("filters.nsfw.nudenet_cuts.explicit", -0.1, "below 0"),
    _case("filters.nsfw.nudenet_cuts", {"suggestive": 0.5}, "no explicit cut"),
]


@pytest.mark.parametrize(("path", "value"), OVERRIDES)
def test_t008c_a_non_default_value_is_accepted_and_reaches_the_config(
    root: Path, ready: dict[str, Any], path: str, value: Any
) -> None:
    set_path(ready, path, value)
    config = load_data(root, ready)
    got = get_path(thaw(config.values), path)
    if isinstance(got, dict):
        got = {k: (v.name if isinstance(v, Sentinel) else v) for k, v in got.items()}
    assert (got.name if isinstance(got, Sentinel) else got) == value


@pytest.mark.parametrize(("path", "value"), REFUSALS)
def test_t008c_an_invalid_value_is_refused_naming_the_key(
    root: Path, ready: dict[str, Any], path: str, value: Any
) -> None:
    set_path(ready, path, value)
    problems = problems_of(root, ready)
    assert any(p.path == path or p.path.startswith((path + ".", path + "[")) for p in problems), problems


@pytest.mark.parametrize("key", ["class_levels", "run_on", "enabled", "model"])
def test_t008c_every_head_key_is_required(root: Path, ready: dict[str, Any], key: str) -> None:
    del_path(ready, f"{_HEAD}.{key}")
    assert has_problem(problems_of(root, ready), f"{_HEAD}.{key}", "missing_key")


def test_inter_op_threads_is_required(root: Path, ready: dict[str, Any]) -> None:
    del_path(ready, f"{_MODEL}.onnx.inter_op_threads")
    assert has_problem(problems_of(root, ready), f"{_MODEL}.onnx.inter_op_threads", "missing_key")


def test_t008c_the_cut_points_must_not_be_reversed(root: Path, ready: dict[str, Any]) -> None:
    set_path(ready, "filters.nsfw.nudenet_cuts", {"suggestive": 0.9, "explicit": 0.4})
    assert has_problem(problems_of(root, ready), "filters.nsfw.nudenet_cuts", "cross")


def test_t008c_the_cut_points_may_stay_unfitted_in_a_template(root: Path, ready: dict[str, Any]) -> None:
    set_path(ready, "filters.nsfw.nudenet_cuts", {"suggestive": "fit_from_gt", "explicit": "fit_from_gt"})
    config = load_data(root, ready, "score")  # a sentinel is a template value until T-022 fits it (R-004)
    assert config is not None


def test_t008c_a_zero_working_set_needs_the_cpu_provider(root: Path, ready: dict[str, Any]) -> None:
    set_path(ready, f"{_MODEL}.vram_gb", 0)
    set_path(ready, f"{_MODEL}.onnx.provider", "cuda")
    assert has_problem(problems_of(root, ready), f"{_MODEL}.vram_gb", "cross")
    set_path(ready, f"{_MODEL}.onnx.provider", "cpu")
    assert problems_of(root, ready) == []
    # another adapter never gets a zero working set, whatever the example's other keys say
    set_path(ready, "models.freepik-nsfw.vram_gb", 0)
    assert has_problem(problems_of(root, ready), "models.freepik-nsfw.vram_gb", "cross")


def test_t008c_a_zero_working_set_is_refused_for_another_adapter_even_with_an_onnx_cpu_block(
    root: Path, ready: dict[str, Any]
) -> None:
    """T-FUP-B (T-008c review F5, mutant m3): the adapter test of the zero-working-set rule must hold on its own; the
    entry carries `onnx: {provider: cpu}` so only the adapter tells it from a detector."""
    set_path(ready, "models.freepik-nsfw.vram_gb", 0)
    set_path(
        ready, "models.freepik-nsfw.onnx", {"provider": "cpu", "intra_op_threads": 1, "inter_op_threads": 1}
    )
    problems = problems_of(root, ready)
    assert has_problem(problems, "models.freepik-nsfw.vram_gb", "cross")
    assert has_problem(problems, "models.freepik-nsfw.onnx", "cross")  # the presence rule fires as well


def test_t008c_the_onnx_block_belongs_to_the_detector_adapter_alone(
    root: Path, ready: dict[str, Any]
) -> None:
    """The stage refuses both directions at load; `curation validate` now agrees (T-008c review F5)."""
    set_path(
        ready, "models.freepik-nsfw.onnx", {"provider": "cpu", "intra_op_threads": 1, "inter_op_threads": 1}
    )
    assert has_problem(problems_of(root, ready), "models.freepik-nsfw.onnx", "cross")
    del_path(ready, "models.freepik-nsfw.onnx")
    assert problems_of(root, ready) == []
    del_path(ready, f"{_MODEL}.onnx")
    assert has_problem(problems_of(root, ready), f"{_MODEL}.onnx", "cross")


@pytest.mark.parametrize(
    ("key", "value", "path"),
    [
        pytest.param("precision", "fp16", "precision", id="half precision"),
        pytest.param("input.resize", "none", "input", id="no resize"),
        pytest.param("input.resize", "short_side", "input", id="short side resize"),
        pytest.param("input.mean", [0.5, 0.5, 0.5], "input", id="a mean"),
        pytest.param("input.std", [0.2, 0.2, 0.2], "input", id="a std"),
        pytest.param("files", [], "files", id="no file"),
    ],
)
def test_t008c_the_detector_entry_keeps_the_contract_the_stage_enforces(
    root: Path, ready: dict[str, Any], key: str, value: Any, path: str
) -> None:
    set_path(ready, f"{_MODEL}.{key}", value)
    assert has_problem(problems_of(root, ready), f"{_MODEL}.{path}", "cross")


def test_t008c_a_detector_entry_with_two_files_is_refused(root: Path, ready: dict[str, Any]) -> None:
    files = get_path(ready, f"{_MODEL}.files")
    set_path(ready, f"{_MODEL}.files", [files[0], {**files[0], "path": "other.onnx"}])
    assert has_problem(problems_of(root, ready), f"{_MODEL}.files", "cross")


def test_t008c_the_enabled_head_is_checked_like_the_stage_checks_it(
    root: Path, ready: dict[str, Any]
) -> None:
    set_path(ready, f"{_HEAD}.class_levels", {"FACE": "ignore", "BODY": "suggestive"})
    assert has_problem(problems_of(root, ready), f"{_HEAD}.class_levels", "cross")  # no explicit class
    set_path(ready, f"{_HEAD}.enabled", False)
    assert problems_of(root, ready) == []  # a disabled head is not read, by the stage either


def test_t008c_the_gate_cut_and_the_run_mode_must_agree(root: Path, ready: dict[str, Any]) -> None:
    set_path(ready, f"{_HEAD}.run_on", {"mode": "all", "min_nsfw_level": 1.0})
    assert has_problem(problems_of(root, ready), f"{_HEAD}.run_on.min_nsfw_level", "cross")
    set_path(ready, f"{_HEAD}.run_on", {"mode": "nsfw_level_at_least", "min_nsfw_level": None})
    assert has_problem(problems_of(root, ready), f"{_HEAD}.run_on.min_nsfw_level", "cross")
    set_path(ready, f"{_HEAD}.run_on", _GATED)
    assert problems_of(root, ready) == []


def test_t008c_the_gate_needs_the_classifier_head_at_profile_load(root: Path, ready: dict[str, Any]) -> None:
    set_path(ready, f"{_HEAD}.run_on", _GATED)
    set_path(ready, "gpu_pass.heads.nsfw_level.enabled", False)
    assert has_problem(problems_of(root, ready), f"{_HEAD}.run_on.mode", "cross")
    set_path(ready, f"{_HEAD}.run_on", {"mode": "all", "min_nsfw_level": None})
    assert problems_of(root, ready) == []  # the classifier head is not needed when every image goes through


def test_t008c_the_examples_name_the_detector_and_every_class(ready: dict[str, Any]) -> None:
    head = get_path(ready, _HEAD)
    assert head["enabled"] is True and head["model"] == "nudenet-320n"
    assert head["run_on"] == {"mode": "all", "min_nsfw_level": None}  # the dev example runs it on every image
    assert set(head["class_levels"].values()) == {"ignore", "suggestive", "explicit"}
    assert len(head["class_levels"]) == 18  # the classes of the pinned v3 files (N157)
    for name in ("nudenet-320n", "nudenet-640m"):
        entry = get_path(ready, f"models.{name}")
        assert entry["adapter"] == "onnx_detector" and entry["source"] == "url"
        assert entry["revision"] == "sha256:" + entry["files"][0]["sha256"]
