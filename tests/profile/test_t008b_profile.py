"""T-008b profile keys: the text-area head, the text detector's registry entry (`input` resize keys, `postprocess`) and
`filters.text_heavy.signal` with its cut. Each key has an accepted non-default value that reaches the config and a refusal
that names the key (AGENTS.md section 5), plus the cross-field rule `text_detector_entry`.

Platform note (Linux and Python 3.11): pure data validation of YAML text; no file system or OS call beyond the project
root fixture; nothing 3.12-only."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from curation.profile import Sentinel, thaw
from profile_helpers import del_path, get_path, has_problem, load_data, problems_of, set_path

_HEAD = "gpu_pass.heads.text_area_ratio"
_MODEL = "models.ppocrv6-small-det"
_FILTER = "filters.text_heavy"


def _case(path: str, value: Any, label: str) -> Any:
    return pytest.param(path, value, id=f"{path}={label}")


# (path, accepted non-default value): the example's value differs
OVERRIDES = [
    _case(f"{_HEAD}.enabled", False, "off"),
    _case(f"{_HEAD}.model", "ppocrv6-medium-det", "the medium tier"),
    _case(f"{_HEAD}.model", "ppocrv6-tiny-det", "the tiny tier"),
    _case(f"{_MODEL}.input.multiple_of", 16, "16"),
    _case(f"{_MODEL}.input.limit_side_len", 640, "640"),
    _case(f"{_MODEL}.input.limit_type", "min", "min"),
    _case(f"{_MODEL}.input.limit_type", "resize_long", "resize_long"),
    _case(f"{_MODEL}.input.max_side_limit", 2000, "2000"),
    _case(f"{_MODEL}.input.channel_order", "rgb", "rgb"),
    _case(f"{_MODEL}.postprocess.binarize_thresh", 0.3, "0.3"),
    _case(f"{_MODEL}.postprocess.box_thresh", 0.6, "0.6"),
    _case(f"{_MODEL}.postprocess.unclip_ratio", 2.0, "2.0"),
    _case(f"{_MODEL}.postprocess.min_box_side", 5, "5"),
    _case(f"{_MODEL}.postprocess.max_candidates", 1000, "1000"),
    _case(f"{_MODEL}.postprocess.area_mode", "boxes", "boxes"),
    _case(f"{_MODEL}.onnx.intra_op_threads", 8, "eight threads"),
    _case(f"{_FILTER}.signal", "text_area_ratio", "the only signal"),
    _case(f"{_FILTER}.threshold", 0.25, "0.25"),
    _case(f"{_FILTER}.threshold", 1, "1"),
    _case(f"{_FILTER}.threshold", "fit_from_gt", "unfitted"),
    _case(f"{_FILTER}.actions.text_heavy", "review", "review"),
]

# (path, refused value)
REFUSALS = [
    _case(f"{_HEAD}.enabled", "yes", "not a bool"),
    _case(f"{_HEAD}.model", "ghost", "not in the registry"),
    _case(f"{_MODEL}.input.multiple_of", 0, "zero"),
    _case(f"{_MODEL}.input.limit_side_len", 0, "zero"),
    _case(f"{_MODEL}.input.limit_type", "longest", "unknown"),
    _case(f"{_MODEL}.input.max_side_limit", 0, "zero"),
    _case(f"{_MODEL}.input.channel_order", "gbr", "unknown"),
    _case(f"{_MODEL}.input.resize", "none", "another resize"),
    _case(f"{_MODEL}.postprocess.binarize_thresh", 1, "one"),
    _case(f"{_MODEL}.postprocess.binarize_thresh", 0, "zero"),
    _case(f"{_MODEL}.postprocess.binarize_thresh", "fit_from_gt", "a sentinel"),
    _case(f"{_MODEL}.postprocess.box_thresh", 1.5, "above 1"),
    _case(f"{_MODEL}.postprocess.unclip_ratio", 0, "zero"),
    _case(f"{_MODEL}.postprocess.min_box_side", 0, "zero"),
    _case(f"{_MODEL}.postprocess.max_candidates", 0, "zero"),
    _case(f"{_MODEL}.postprocess.area_mode", "poly", "unknown"),
    _case(f"{_MODEL}.postprocess.ghost", 1, "an unknown key"),
    _case(f"{_MODEL}.onnx.provider", "tpu", "unknown provider"),
    _case(f"{_FILTER}.signal", "text_probe_p", "an unbuilt signal"),
    _case(f"{_FILTER}.signal", "fit_from_gt", "a sentinel"),
    _case(f"{_FILTER}.threshold", 0, "zero"),
    _case(f"{_FILTER}.threshold", 1.5, "above 1"),
    _case(f"{_FILTER}.threshold", -0.1, "negative"),
    _case(f"{_FILTER}.threshold", "high", "text"),
]


@pytest.mark.parametrize(("path", "value"), OVERRIDES)
def test_t008b_a_non_default_value_is_accepted_and_reaches_the_config(
    root: Path, ready: dict[str, Any], path: str, value: Any
) -> None:
    set_path(ready, path, value)
    got = get_path(thaw(load_data(root, ready).values), path)
    assert (got.name if isinstance(got, Sentinel) else got) == value


@pytest.mark.parametrize(("path", "value"), REFUSALS)
def test_t008b_an_invalid_value_is_refused_naming_the_key(
    root: Path, ready: dict[str, Any], path: str, value: Any
) -> None:
    set_path(ready, path, value)
    problems = problems_of(root, ready)
    assert any(p.path == path or p.path.startswith((path + ".", path + "[")) for p in problems), problems


@pytest.mark.parametrize("key", ["enabled", "model"])
def test_t008b_every_head_key_is_required(root: Path, ready: dict[str, Any], key: str) -> None:
    del_path(ready, f"{_HEAD}.{key}")
    assert has_problem(problems_of(root, ready), f"{_HEAD}.{key}", "missing_key")


@pytest.mark.parametrize(
    "key",
    ["multiple_of", "limit_side_len", "limit_type", "max_side_limit", "channel_order"],
)
def test_t008b_every_input_key_of_the_text_detector_is_required(
    root: Path, ready: dict[str, Any], key: str
) -> None:
    del_path(ready, f"{_MODEL}.input.{key}")
    assert has_problem(problems_of(root, ready), f"{_MODEL}.input.{key}", "cross")


@pytest.mark.parametrize(
    "key", ["binarize_thresh", "box_thresh", "unclip_ratio", "min_box_side", "max_candidates", "area_mode"]
)
def test_t008b_every_postprocess_key_is_required(root: Path, ready: dict[str, Any], key: str) -> None:
    del_path(ready, f"{_MODEL}.postprocess.{key}")
    assert has_problem(problems_of(root, ready), f"{_MODEL}.postprocess.{key}", "missing_key")


def test_t008b_the_postprocess_block_is_required_by_the_text_detector_and_refused_by_the_others(
    root: Path, ready: dict[str, Any]
) -> None:
    post = dict(get_path(ready, f"{_MODEL}.postprocess"))
    set_path(ready, "models.freepik-nsfw.postprocess", post)
    assert has_problem(problems_of(root, ready), "models.freepik-nsfw.postprocess", "cross")
    del_path(ready, "models.freepik-nsfw.postprocess")
    assert problems_of(root, ready) == []
    del_path(ready, f"{_MODEL}.postprocess")
    assert has_problem(problems_of(root, ready), f"{_MODEL}.postprocess", "cross")


def test_t008b_the_resize_keys_belong_to_the_text_detector_alone(root: Path, ready: dict[str, Any]) -> None:
    set_path(ready, "models.freepik-nsfw.input.multiple_of", 32)
    assert has_problem(problems_of(root, ready), "models.freepik-nsfw.input.multiple_of", "cross")
    del_path(ready, "models.freepik-nsfw.input.multiple_of")
    set_path(ready, "models.freepik-nsfw.input.resize", "multiple_of")
    set_path(ready, "models.freepik-nsfw.input.size", None)
    assert has_problem(problems_of(root, ready), "models.freepik-nsfw.input.resize", "cross")


def test_t008b_the_text_detector_needs_a_mean_and_std_and_the_multiple_of_resize(
    root: Path, ready: dict[str, Any]
) -> None:
    set_path(ready, f"{_MODEL}.input.mean", None)
    assert has_problem(problems_of(root, ready), f"{_MODEL}.input", "cross")
    set_path(ready, f"{_MODEL}.input.mean", [0.485, 0.456, 0.406])
    set_path(ready, f"{_MODEL}.input.resize", "squash")
    set_path(ready, f"{_MODEL}.input.size", 320)
    assert has_problem(problems_of(root, ready), f"{_MODEL}.input.resize", "cross")


def test_t008b_a_side_multiple_above_the_cap_is_refused(root: Path, ready: dict[str, Any]) -> None:
    set_path(ready, f"{_MODEL}.input.multiple_of", 64)
    set_path(ready, f"{_MODEL}.input.max_side_limit", 32)
    assert has_problem(problems_of(root, ready), f"{_MODEL}.input.multiple_of", "cross")


def test_t008b_the_text_detector_keeps_the_onnx_contract(root: Path, ready: dict[str, Any]) -> None:
    set_path(ready, f"{_MODEL}.precision", "fp16")
    assert has_problem(problems_of(root, ready), f"{_MODEL}.precision", "cross")
    set_path(ready, f"{_MODEL}.precision", "fp32")
    del_path(ready, f"{_MODEL}.onnx")
    assert has_problem(problems_of(root, ready), f"{_MODEL}.onnx", "cross")


def test_t008b_a_zero_working_set_needs_the_cpu_provider_for_the_text_detector(
    root: Path, ready: dict[str, Any]
) -> None:
    set_path(ready, f"{_MODEL}.vram_gb", 0)
    set_path(ready, f"{_MODEL}.onnx.provider", "cuda")
    assert has_problem(problems_of(root, ready), f"{_MODEL}.vram_gb", "cross")
    set_path(ready, f"{_MODEL}.vram_gb", 0.5)
    assert problems_of(root, ready) == []  # cuda with a declared working set is accepted


def test_t008b_the_example_profile_enables_the_small_tier_and_leaves_the_cut_unfitted(
    root: Path, ready: dict[str, Any]
) -> None:
    assert (
        get_path(ready, f"{_HEAD}.enabled") is True
        and get_path(ready, f"{_HEAD}.model") == "ppocrv6-small-det"
    )
    assert get_path(ready, f"{_FILTER}.signal") == "text_area_ratio"
    assert get_path(ready, f"{_MODEL}.input.resize") == "multiple_of"
