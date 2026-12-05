"""Configuration audit of the GPU pass: every profile key it reads has a non-default override that reaches the settings
and a refusal that names the key (AGENTS.md section 5). Plus a property test of the validator.

Platform note (Linux and Python 3.11): pure data validation; no file system, process or OS call except
`PIL.Image.Resampling` names (same on every platform); no 3.12-only syntax."""

from __future__ import annotations

import copy
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from curation.gpu_pass import GpuPassConfigError, GpuPassSettings
from curation.gpu_pass.host import pack_groups
from curation.gpu_pass.stagehash import stage_hash_of
from curation.profile.sentinels import Sentinel
from gp_helpers import SIGLIP_DIM, deleted, download_values, gp_values, settings_of

Get = Callable[[GpuPassSettings], Any]


def _model(s: GpuPassSettings, model_id: str) -> Any:
    return next(m for m in s.models() if m.model_id == model_id)


def _slots(s: GpuPassSettings) -> list[str]:
    return [x.slot for x in s.slots]


def _extra_model(values: dict[str, Any], new_id: str, like: str) -> None:
    values["models"][new_id] = copy.deepcopy(values["models"][like])


# (path, accepted non-default value, getter -> expected). The example/dev profiles hold the defaults of these keys.
OVERRIDES: list[Any] = [
    ("paths.models_dir", "models/alt", lambda s: s.models_dir, "models/alt"),
    ("runtime.gpus", [0, 1], lambda s: s.gpus, (0, 1)),
    ("runtime.gpus", "auto", lambda s: s.gpus, None),
    ("runtime.vram_budget_gb", 24, lambda s: s.vram_budget_gb, 24.0),
    ("runtime.retry_limit", 3, lambda s: s.retry_limit, 3),
    ("runtime.vram_check.tolerance_mb", 32, lambda s: s.vram_check.tolerance_mb, 32.0),
    ("runtime.vram_check.wait_timeout_s", 1, lambda s: s.vram_check.wait_timeout_s, 1.0),
    ("runtime.vram_check.poll_s", 2, lambda s: s.vram_check.poll_s, 2.0),
    ("runtime.vram_check.query_timeout_s", 9, lambda s: s.vram_check.query_timeout_s, 9.0),
    ("gpu_pass.compute", "cpu", lambda s: s.compute, "cpu"),
    ("gpu_pass.cpu_processes", 3, lambda s: s.cpu_processes, 3),
    ("gpu_pass.decode_threads", 8, lambda s: s.decode_threads, 8),
    ("gpu_pass.prefetch_batches", 5, lambda s: s.prefetch_batches, 5),
    ("gpu_pass.prepared_buffer_mb", 17, lambda s: s.prepared_buffer_mb, 17),
    ("gpu_pass.cpu_head_workers", 0, lambda s: s.cpu_head_workers, 0),
    ("gpu_pass.cpu_head_workers", 5, lambda s: s.cpu_head_workers, 5),
    ("gpu_pass.shard_timeout_s", 7, lambda s: s.shard_timeout_s, 7.0),
    ("gpu_pass.worker_stop_s", 3, lambda s: s.worker_stop_s, 3.0),
    ("gpu_pass.worker_start_timeout_s", 4.5, lambda s: s.worker_bounds.start_s, 4.5),  # T-GPUSTART
    ("gpu_pass.worker_exit_timeout_s", 6.5, lambda s: s.worker_bounds.exit_s, 6.5),  # T-GPUSTART
    (
        "gpu_pass.heads.iqa.enabled",
        False,
        _slots,
        ["main_embedding", "copy_descriptor", "nsfw_level", "watermark_p"],
    ),
    ("gpu_pass.heads.watermark_p.positive_label", "wm", lambda s: s.slots[-1].positive_label, "wm"),
    (
        "models.siglip2-so400m.repository",
        "other/repo",
        lambda s: _model(s, "siglip2-so400m").repository,
        "other/repo",
    ),
    ("models.siglip2-so400m.revision", "rev-z", lambda s: _model(s, "siglip2-so400m").revision, "rev-z"),
    ("models.siglip2-so400m.precision", "bf16", lambda s: _model(s, "siglip2-so400m").precision, "bf16"),
    ("models.siglip2-so400m.batch_size", 16, lambda s: _model(s, "siglip2-so400m").batch_size, 16),
    ("models.siglip2-so400m.vram_gb", 2.5, lambda s: _model(s, "siglip2-so400m").vram_gb, 2.5),
    ("models.siglip2-so400m.output_dim", 32, lambda s: _model(s, "siglip2-so400m").output_dim, 32),
    (
        "models.siglip2-so400m.files[0].size_bytes",
        99,
        lambda s: _model(s, "siglip2-so400m").files[0].size_bytes,
        99,
    ),
    (
        "models.siglip2-so400m.files[0].sha256",
        "a" * 64,
        lambda s: _model(s, "siglip2-so400m").files[0].sha256,
        "a" * 64,
    ),
    (
        "models.siglip2-so400m.files[0].path",
        "x/y.bin",
        lambda s: _model(s, "siglip2-so400m").files[0].path,
        "x/y.bin",
    ),
    ("models.siglip2-so400m.input.resize", "pad", lambda s: _model(s, "siglip2-so400m").input.resize, "pad"),
    ("models.siglip2-so400m.input.size", 20, lambda s: _model(s, "siglip2-so400m").input.size, 20),
    (
        "models.siglip2-so400m.input.resample",
        "LANCZOS",
        lambda s: _model(s, "siglip2-so400m").input.resample,
        "LANCZOS",
    ),
    (
        "models.siglip2-so400m.input.mean",
        [0.1, 0.2, 0.3],
        lambda s: _model(s, "siglip2-so400m").input.mean,
        (0.1, 0.2, 0.3),
    ),
    (
        "models.siglip2-so400m.input.std",
        [1, 2, 3],
        lambda s: _model(s, "siglip2-so400m").input.std,
        (1.0, 2.0, 3.0),
    ),
    ("models.siglip2-so400m.input.mean", None, lambda s: _model(s, "siglip2-so400m").input.mean, None),
    ("models.topiq-nr.metric", "other_metric", lambda s: _model(s, "topiq-nr").metric, "other_metric"),
    ("models.topiq-nr.adapter", "pyiqa_metric", lambda s: _model(s, "topiq-nr").adapter, "pyiqa_metric"),
    ("paths.cache_dir", "cache2", lambda s: s.cache_dir, "cache2"),
    ("models.siglip2-so400m.path", "mine", lambda s: _model(s, "siglip2-so400m").path, "mine"),
    ("model_store.download.enabled", False, lambda s: s.download.enabled, False),
    ("model_store.download.max_total_gb", 5, lambda s: s.download.max_total_bytes, 5 * 1024**3),
    (
        "model_store.download.hub_endpoint",
        "https://mirror.example/",
        lambda s: s.download.hub_endpoint,
        "https://mirror.example",
    ),
    (
        "model_store.download.token_key_file",
        ".secrets/x.key",
        lambda s: s.download.token_key_file,
        ".secrets/x.key",
    ),
    ("model_store.download.block_kb", 8, lambda s: s.download.block_bytes, 8192),
    ("model_store.download.parallel_files", 3, lambda s: s.download.parallel_files, 3),
    ("model_store.download.timeouts.connect_s", 7, lambda s: s.download.connect_s, 7.0),
    ("model_store.download.timeouts.read_s", 9, lambda s: s.download.read_s, 9.0),
    ("model_store.download.retries.max", 5, lambda s: s.download.retries, 5),
    ("model_store.download.retries.backoff_s", 0.5, lambda s: s.download.backoff_s, 0.5),
    ("model_store.download.claim.stale_s", 30, lambda s: s.download.claim_stale_s, 30.0),
    ("model_store.download.claim.poll_s", 1.5, lambda s: s.download.claim_poll_s, 1.5),
    ("model_store.download.claim.wait_timeout_s", 99, lambda s: s.download.claim_wait_timeout_s, 99.0),
]


@pytest.mark.parametrize(
    ("path", "value", "get", "expected"), OVERRIDES, ids=[f"{o[0]}={o[1]!r}"[:70] for o in OVERRIDES]
)
def test_a_non_default_value_is_accepted_and_reaches_the_settings(
    root: Path, path: str, value: Any, get: Get, expected: Any
) -> None:
    values = gp_values(root)
    base = GpuPassSettings.from_values(values)
    assert get(base) != expected or path.endswith("adapter"), "the override must differ from the default"
    assert get(settings_of(root, **{path: value})) == expected


def test_the_slot_bindings_follow_the_profile(root: Path) -> None:
    values = gp_values(root)
    _extra_model(values, "siglip-b", "siglip2-so400m")
    _extra_model(values, "sscd-b", "sscd-disc-mixup")
    _extra_model(values, "nsfw-b", "watermark-siglip2")
    values["embedding"]["main_model"]["chosen"] = "siglip-b"
    values["embedding"]["copy_descriptor"]["model"] = "sscd-b"
    values["gpu_pass"]["heads"]["nsfw_level"]["model"] = "nsfw-b"
    s = GpuPassSettings.from_values(values)
    got = {x.slot: x.model.model_id for x in s.slots}
    assert got == {
        "main_embedding": "siglip-b",
        "copy_descriptor": "sscd-b",
        "iqa": "topiq-nr",
        "nsfw_level": "nsfw-b",
        "watermark_p": "watermark-siglip2",
    }


def test_a_registry_entry_no_slot_names_is_not_validated(root: Path) -> None:
    """S2 reads only the models a slot names: the example profile keeps `topiq-nr` full of sentinels while `iqa` is off."""
    values = gp_values(root)
    values["gpu_pass"]["heads"]["iqa"]["enabled"] = False
    values["models"]["topiq-nr"]["revision"] = Sentinel("pin_required")
    values["models"]["topiq-nr"]["files"] = [{"path": Sentinel("pin_required")}]
    assert "iqa" not in _slots(GpuPassSettings.from_values(values))
    values["gpu_pass"]["heads"]["iqa"]["enabled"] = True  # named by a slot again: now it is refused
    _refuse(values, "models.topiq-nr")


def _refuse(values: dict[str, Any], key: str) -> None:
    with pytest.raises(GpuPassConfigError) as caught:
        GpuPassSettings.from_values(values)
    assert key in str(caught.value), str(caught.value)


def _download_block(values: dict[str, Any]) -> dict[str, Any]:
    block: dict[str, Any] = values["model_store"]["download"]
    return block


@pytest.mark.parametrize(
    "endpoint",
    ["http://hub.example", "http://10.0.0.5:8080", "http://127.0.0.1.example.org", "http://[2001:db8::1]"],
)
def test_a_token_file_with_a_plain_http_remote_endpoint_is_refused(root: Path, endpoint: str) -> None:
    # review F4: the token would travel in clear text
    values = gp_values(root)
    _download_block(values).update(hub_endpoint=endpoint, token_key_file=".secrets/x.key")
    _refuse(values, "clear text")


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://hub.example",
        "http://127.0.0.1:9",
        "http://localhost:8080",
        "http://[::1]:80",
        "http://127.8.8.8",
    ],
)
def test_a_token_file_is_allowed_with_https_or_a_loopback_endpoint(root: Path, endpoint: str) -> None:
    values = gp_values(root)
    _download_block(values).update(hub_endpoint=endpoint, token_key_file=".secrets/x.key")
    assert GpuPassSettings.from_values(values).download.token_key_file == ".secrets/x.key"


def test_a_plain_http_remote_endpoint_without_a_token_is_still_allowed(root: Path) -> None:
    values = gp_values(root)
    _download_block(values).update(hub_endpoint="http://mirror.example", token_key_file=None)
    assert GpuPassSettings.from_values(values).download.hub_endpoint == "http://mirror.example"


@pytest.mark.parametrize(
    ("stale", "poll", "wait", "ok"),
    [(60, 1, 61.5, True), (60, 1, 61, False), (60, 1, 60, False), (10, 0.5, 600, True), (300, 2, 8, False)],
)
def test_the_wait_timeout_must_exceed_the_stale_time_plus_a_poll(
    root: Path, stale: float, poll: float, wait: float, ok: bool
) -> None:
    # a waiter that gives up before a dead owner's claim can be taken over would never take it over
    values = gp_values(root)
    _download_block(values)["claim"] = {"stale_s": stale, "poll_s": poll, "wait_timeout_s": wait}
    if ok:
        assert GpuPassSettings.from_values(values).download.claim_wait_timeout_s == wait
    else:
        _refuse(values, "must exceed claim.stale_s + claim.poll_s")


def _with(root: Path, path: str, value: Any) -> dict[str, Any]:
    values = gp_values(root)
    cur: Any = values
    parts = path.replace("[0]", ".0").split(".")
    for part in parts[:-1]:
        cur = cur[int(part)] if part.isdigit() else cur[part]
    last = parts[-1]
    if isinstance(cur, list):
        cur[int(last)] = value
    else:
        cur[last] = value
    return values


REFUSALS: list[Any] = [
    ("gpu_pass.prepared_buffer_mb", 0, "prepared_buffer_mb"),
    ("gpu_pass.prepared_buffer_mb", -1, "prepared_buffer_mb"),
    ("gpu_pass.prepared_buffer_mb", True, "prepared_buffer_mb"),
    ("gpu_pass.prepared_buffer_mb", 1.5, "prepared_buffer_mb"),
    ("gpu_pass.cpu_head_workers", -1, "gpu_pass.cpu_head_workers"),
    ("gpu_pass.cpu_head_workers", True, "gpu_pass.cpu_head_workers"),
    ("gpu_pass.cpu_head_workers", 1.5, "gpu_pass.cpu_head_workers"),
    ("gpu_pass.cpu_head_workers", "auto", "gpu_pass.cpu_head_workers"),
    ("paths.models_dir", None, "paths.models_dir"),
    ("paths.models_dir", "", "paths.models_dir"),
    ("runtime.gpus", [], "runtime.gpus"),
    ("runtime.gpus", [0, 0], "runtime.gpus"),
    ("runtime.gpus", [-1], "runtime.gpus"),
    ("runtime.gpus", "all", "runtime.gpus"),
    ("runtime.vram_budget_gb", 0, "runtime.vram_budget_gb"),
    ("runtime.vram_budget_gb", "big", "runtime.vram_budget_gb"),
    ("runtime.vram_budget_gb", 0.5, "vram_gb"),  # a model larger than the budget
    ("runtime.retry_limit", -1, "runtime.retry_limit"),
    ("runtime.retry_limit", 1.5, "runtime.retry_limit"),
    ("runtime.vram_check.tolerance_mb", -1, "tolerance_mb"),
    ("runtime.vram_check.wait_timeout_s", -1, "wait_timeout_s"),
    ("runtime.vram_check.poll_s", 0, "poll_s"),
    ("runtime.vram_check.query_timeout_s", 0, "query_timeout_s"),
    ("runtime.vram_check.before", "yes", "runtime.vram_check.before"),
    ("gpu_pass.compute", "tpu", "gpu_pass.compute"),
    ("gpu_pass.cpu_processes", 0, "gpu_pass.cpu_processes"),
    ("gpu_pass.decode_threads", 0, "gpu_pass.decode_threads"),
    ("gpu_pass.prefetch_batches", 0, "gpu_pass.prefetch_batches"),
    ("gpu_pass.shard_timeout_s", 0, "gpu_pass.shard_timeout_s"),
    ("gpu_pass.worker_stop_s", -3, "gpu_pass.worker_stop_s"),
    # T-GPUSTART: zero, negative, bool and string of each new lifecycle key
    *(
        (f"gpu_pass.{key}", bad, f"gpu_pass.{key}")
        for key in ("worker_start_timeout_s", "worker_exit_timeout_s")
        for bad in (0, -1, True, "soon")
    ),
    ("gpu_pass.heads.iqa.enabled", "yes", "gpu_pass.heads.iqa.enabled"),
    ("gpu_pass.heads.iqa.model", "ghost", "not a key of models"),
    ("gpu_pass.heads.iqa.model", "freepik-nsfw", "needs 'pyiqa_metric'"),  # wrong adapter for the slot
    ("gpu_pass.heads.watermark_p.positive_label", "", "positive_label"),
    ("embedding.main_model.chosen", "ghost", "not a key of models"),
    (
        "embedding.main_model.chosen",
        "sscd-disc-mixup",
        "needs one of ['siglip2_vision', 'qwen3vl_embedding_vision', 'mistral_embedding_vision']",
    ),
    ("embedding.copy_descriptor.model", "topiq-nr", "needs 'torchscript_descriptor'"),
    ("models.siglip2-so400m.adapter", "guess", "adapter"),
    ("models.siglip2-so400m.repository", "", "repository"),
    ("models.siglip2-so400m.revision", None, "revision"),
    ("models.siglip2-so400m.precision", "int4", "precision"),
    ("models.siglip2-so400m.batch_size", 0, "batch_size"),
    ("models.siglip2-so400m.vram_gb", 0, "vram_gb"),
    ("models.siglip2-so400m.output_dim", 0, "output_dim"),
    ("models.siglip2-so400m.files", [], "files"),
    ("models.siglip2-so400m.files[0].size_bytes", 0, "size_bytes"),
    ("models.siglip2-so400m.files[0].sha256", "ABCD", "sha256"),
    ("models.siglip2-so400m.files[0].sha256", "g" * 64, "sha256"),
    ("models.siglip2-so400m.files[0].path", "", "path"),
    ("models.siglip2-so400m.input.resize", "stretch", "resize"),
    ("models.siglip2-so400m.input.size", 0, "size"),
    ("models.siglip2-so400m.input.size", None, "size"),
    ("models.siglip2-so400m.input.resample", "TRILINEAR", "resample"),
    ("models.siglip2-so400m.input.mean", [0.5], "mean"),
    ("models.siglip2-so400m.input.std", [0.5, 0, 0.5], "std"),
    ("models.siglip2-so400m.input.std", ["a", "b", "c"], "std"),
    ("models.topiq-nr.metric", None, "metric"),
    ("models.topiq-nr.input.size", 12, "input.size"),  # resize none takes no size
    (
        "models.topiq-nr.input.mean",
        [0.5, 0.5, 0.5],
        "pyiqa_metric",
    ),  # the metric normalises inside, input in [0, 1]
    ("models.topiq-nr.input.std", [0.5, 0.5, 0.5], "pyiqa_metric"),
    ("paths.cache_dir", None, "paths.cache_dir"),
    ("paths.cache_dir", "", "paths.cache_dir"),
    ("models.siglip2-so400m.source", "ftp", "source"),
    ("models.siglip2-so400m.path", "", "path"),
    ("models.siglip2-so400m.path", 5, "path"),
    ("model_store.download.enabled", "yes", "enabled"),
    ("model_store.download.max_total_gb", 0, "max_total_gb"),
    ("model_store.download.max_total_gb", "big", "max_total_gb"),
    ("model_store.download.hub_endpoint", "ftp://hub", "hub_endpoint"),
    ("model_store.download.hub_endpoint", None, "hub_endpoint"),
    ("model_store.download.token_key_file", "", "token_key_file"),
    ("model_store.download.token_key_file", 5, "token_key_file"),
    ("model_store.download.block_kb", 0, "block_kb"),
    ("model_store.download.parallel_files", 0, "parallel_files"),
    ("model_store.download.timeouts.connect_s", 0, "connect_s"),
    ("model_store.download.timeouts.read_s", -1, "read_s"),
    ("model_store.download.retries.max", -1, "retries"),
    ("model_store.download.retries.backoff_s", -1, "backoff_s"),
    ("model_store.download.claim.stale_s", 0, "stale_s"),
    ("model_store.download.claim.poll_s", 0, "poll_s"),
    ("model_store.download.claim.wait_timeout_s", 0, "wait_timeout_s"),
]


@pytest.mark.parametrize(("path", "value", "key"), REFUSALS, ids=[f"{o[0]}={o[1]!r}"[:70] for o in REFUSALS])
def test_an_invalid_value_is_refused_naming_the_key(root: Path, path: str, value: Any, key: str) -> None:
    _refuse(_with(root, path, value), key)


MISSING = [
    "gpu_pass.prepared_buffer_mb",
    "gpu_pass.cpu_head_workers",
    "paths.models_dir",
    "runtime.gpus",
    "runtime.vram_budget_gb",
    "runtime.retry_limit",
    "runtime.vram_check.tolerance_mb",
    "runtime.vram_check.wait_timeout_s",
    "runtime.vram_check.poll_s",
    "runtime.vram_check.query_timeout_s",
    "runtime.vram_check.before",
    "gpu_pass.compute",
    "gpu_pass.cpu_processes",
    "gpu_pass.decode_threads",
    "gpu_pass.prefetch_batches",
    "gpu_pass.shard_timeout_s",
    "gpu_pass.worker_stop_s",
    "gpu_pass.worker_start_timeout_s",
    "gpu_pass.worker_exit_timeout_s",
    "gpu_pass.heads.iqa.enabled",
    "gpu_pass.heads.iqa.model",
    "gpu_pass.heads.watermark_p.positive_label",
    "embedding.main_model.chosen",
    "embedding.copy_descriptor.model",
    "models.siglip2-so400m.adapter",
    "models.siglip2-so400m.repository",
    "models.siglip2-so400m.revision",
    "models.siglip2-so400m.files",
    "models.siglip2-so400m.precision",
    "models.siglip2-so400m.batch_size",
    "models.siglip2-so400m.vram_gb",
    "models.siglip2-so400m.input",
    "models.siglip2-so400m.input.resize",
    "models.siglip2-so400m.input.size",
    "models.siglip2-so400m.input.resample",
    "models.siglip2-so400m.input.mean",
    "models.siglip2-so400m.input.std",
    "models.siglip2-so400m.output_dim",
    "models.topiq-nr.metric",
    "paths.cache_dir",
    "models.siglip2-so400m.source",
    "models.siglip2-so400m.path",
    "model_store.download.enabled",
    "model_store.download.max_total_gb",
    "model_store.download.hub_endpoint",
    "model_store.download.token_key_file",
    "model_store.download.block_kb",
    "model_store.download.parallel_files",
    "model_store.download.timeouts.connect_s",
    "model_store.download.timeouts.read_s",
    "model_store.download.retries.max",
    "model_store.download.retries.backoff_s",
    "model_store.download.claim.stale_s",
    "model_store.download.claim.poll_s",
    "model_store.download.claim.wait_timeout_s",
]


@pytest.mark.parametrize("path", MISSING)
def test_an_absent_key_is_refused_never_defaulted(root: Path, path: str) -> None:
    _refuse(deleted(gp_values(root), path), path.split(".")[-1])


SENTINEL_KEYS = [
    "runtime.vram_budget_gb",
    "runtime.retry_limit",
    "runtime.vram_check.tolerance_mb",
    "runtime.vram_check.wait_timeout_s",
    "runtime.vram_check.poll_s",
    "runtime.vram_check.query_timeout_s",
    "gpu_pass.shard_timeout_s",
    "gpu_pass.worker_stop_s",
    "gpu_pass.heads.watermark_p.positive_label",
    "embedding.main_model.chosen",
    "models.siglip2-so400m.repository",
    "models.siglip2-so400m.revision",
    "models.siglip2-so400m.batch_size",
    "models.siglip2-so400m.vram_gb",
    "models.siglip2-so400m.output_dim",
    "models.siglip2-so400m.files[0].path",
    "models.siglip2-so400m.files[0].size_bytes",
    "models.siglip2-so400m.files[0].sha256",
    "models.siglip2-so400m.input.size",
    "models.siglip2-so400m.input.mean",
    "models.siglip2-so400m.input.std",
    "paths.cache_dir",
    "models.siglip2-so400m.source",
    "model_store.download.max_total_gb",
    "model_store.download.hub_endpoint",
    "model_store.download.token_key_file",
    "model_store.download.timeouts.connect_s",
    "model_store.download.timeouts.read_s",
    "model_store.download.retries.max",
    "model_store.download.retries.backoff_s",
    "model_store.download.claim.stale_s",
    "model_store.download.claim.poll_s",
    "model_store.download.claim.wait_timeout_s",
]


@pytest.mark.parametrize("path", SENTINEL_KEYS)
def test_a_sentinel_left_in_a_read_key_is_refused(root: Path, path: str) -> None:
    _refuse(_with(root, path, Sentinel("pin_required")), path.split(".")[-1].split("[")[0])


@pytest.mark.parametrize("path", ["gpu_pass.worker_start_timeout_s", "gpu_pass.worker_exit_timeout_s"])
def test_a_sentinel_in_a_worker_key_loads_and_is_refused_by_the_s2_worker_bounds(
    root: Path, path: str
) -> None:
    # T-GPUSTART fix round 1 R2-5: a mode that starts no GPU worker loads these settings too; the S2 builder refuses
    settings = GpuPassSettings.from_values(_with(root, path, Sentinel("deploy_required")))
    with pytest.raises(GpuPassConfigError, match=f"{path} still holds its sentinel"):
        settings.worker_bounds  # noqa: B018 - the property is the builder's read


def test_vram_check_after_needs_before(root: Path) -> None:
    values = _with(root, "runtime.vram_check.before", False)
    _refuse(values, "needs runtime.vram_check.before")
    values["runtime"]["vram_check"]["after_must_match_baseline"] = False
    assert GpuPassSettings.from_values(values).vram_check.before is False


def test_source_ids_must_be_unique_and_present(root: Path) -> None:
    values = gp_values(root)
    values["input"]["sources"].append(
        {"id": "main", "root": "x", "mode": "folder", "concept_csv": None, "info_root": None}
    )
    _refuse(values, "unique")
    values = gp_values(root)
    values["input"]["sources"] = []
    _refuse(values, "input.sources")
    values = gp_values(root)
    values["input"]["sources"].append(
        {"id": "second", "root": "x", "mode": "folder", "concept_csv": None, "info_root": None}
    )
    assert GpuPassSettings.from_values(values).source_ids == ("main", "second")


def test_a_url_source_is_one_pinned_file_whose_digest_is_its_revision(root: Path) -> None:
    values = gp_values(root)
    entry = values["models"]["sscd-disc-mixup"]
    entry["source"] = "url"
    _refuse(values, "http(s) URL")  # the repository is still a repository id
    entry["repository"] = "https://files.example/sscd.pt"
    _refuse(values, "sha256:")  # the revision must be the file's own digest
    entry["revision"] = f"sha256:{entry['files'][0]['sha256']}"
    spec = _model(GpuPassSettings.from_values(values), "sscd-disc-mixup")
    assert spec.source == "url" and spec.repository.startswith("https://")
    entry["files"].append({"path": "second.bin", "size_bytes": 1, "sha256": "1" * 64})
    _refuse(values, "exactly one file")


def test_a_registry_path_listed_twice_is_refused(root: Path) -> None:
    values = gp_values(root)
    values["models"]["siglip2-so400m"]["files"].append(dict(values["models"]["siglip2-so400m"]["files"][0]))
    _refuse(values, "twice")


def test_the_stage_hash_follows_what_changes_a_result_and_nothing_else(root: Path) -> None:
    base = stage_hash_of(settings_of(root), {})
    for path, value in [
        ("models.siglip2-so400m.revision", "rev-z"),
        ("models.siglip2-so400m.precision", "bf16"),
        ("models.siglip2-so400m.files[0].sha256", "b" * 64),
        ("models.siglip2-so400m.input.size", 24),
        ("models.siglip2-so400m.input.mean", [0.1, 0.1, 0.1]),
        ("models.topiq-nr.metric", "other"),
        ("gpu_pass.heads.watermark_p.positive_label", "wm"),
        ("gpu_pass.heads.iqa.enabled", False),
    ]:
        assert stage_hash_of(settings_of(root, **{path: value}), {}) != base, path
    for path, value in [  # not results: resources, devices, retries, batch sizes
        ("runtime.gpus", [0, 1]),
        ("runtime.vram_budget_gb", 16),
        ("runtime.retry_limit", 5),
        ("gpu_pass.decode_threads", 9),
        ("gpu_pass.prefetch_batches", 9),
        ("gpu_pass.prepared_buffer_mb", 9),
        ("gpu_pass.cpu_head_workers", 0),  # T-S2OVERLAP: the order of the heads is not a result
        ("gpu_pass.shard_timeout_s", 9),
        ("gpu_pass.worker_stop_s", 9),
        ("gpu_pass.compute", "cpu"),
        ("models.siglip2-so400m.batch_size", 2),
        ("models.siglip2-so400m.vram_gb", 3.0),
        ("models.siglip2-so400m.path", "mine"),  # where the files are is a location, not a result
        ("paths.cache_dir", "cache2"),
        ("model_store.download.enabled", False),
        ("model_store.download.max_total_gb", 5),
        ("model_store.download.hub_endpoint", "https://mirror.example"),
        ("model_store.download.parallel_files", 7),
    ]:
        assert stage_hash_of(settings_of(root, **{path: value}), {}) == base, path
    assert stage_hash_of(settings_of(root), {"torch": "2.0"}) != base  # a library version is part of the hash


def test_models_are_packed_into_groups_within_the_budget_in_slot_order(root: Path) -> None:
    s = settings_of(root, **{"runtime.vram_budget_gb": 2})  # five models of 1 GiB each
    groups = pack_groups(s.models(), s.vram_budget_gb)
    assert [[m.model_id for m in g] for g in groups] == [
        ["siglip2-so400m", "sscd-disc-mixup"],
        ["topiq-nr", "freepik-nsfw"],
        ["watermark-siglip2"],
    ]
    one = pack_groups(s.models(), 100)
    assert len(one) == 1 and len(one[0]) == 5


@given(
    path=st.sampled_from([p for p in MISSING if not p.endswith(".input")]),
    value=st.one_of(
        st.none(),
        st.booleans(),
        st.integers(-5, 10**6),
        st.floats(allow_nan=True, allow_infinity=True),
        st.text(max_size=8),
        st.lists(st.one_of(st.integers(), st.text(max_size=3), st.none()), max_size=4),
        st.dictionaries(st.text(max_size=3), st.integers(), max_size=2),
    ),
)
def test_the_validator_only_ever_raises_its_own_error(path: str, value: Any) -> None:
    """Property: whatever a leaf holds, `from_values` returns settings or raises `GpuPassConfigError`, never another
    exception (a type slip must not escape as a TypeError or an AttributeError)."""
    values = _values_for_property()
    cur: Any = values
    parts = path.replace("[0]", ".0").split(".")
    for part in parts[:-1]:
        cur = cur[int(part)] if part.isdigit() else cur[part]
    last = parts[-1]
    if isinstance(cur, list):
        cur[int(last)] = value
    else:
        cur[last] = value
    try:
        GpuPassSettings.from_values(values)
    except GpuPassConfigError:
        pass


def _values_for_property() -> dict[str, Any]:
    # the registry entries are built without writing files: the validator never touches the file system
    from gp_helpers import _ADAPTER, MODEL_IDS

    registry: dict[str, Any] = {}
    for model_id in MODEL_IDS:
        adapter = _ADAPTER[model_id]
        entry: dict[str, Any] = {
            "adapter": adapter,
            "source": "huggingface",
            "path": None,
            "repository": "r",
            "revision": "v",
            "files": [{"path": "w.bin", "size_bytes": 3, "sha256": "0" * 64}],
            "precision": "fp16",
            "batch_size": 4,
            "vram_gb": 1.0,
            "input": {
                "resize": "squash",
                "size": 12,
                "resample": "BILINEAR",
                "mean": [0.5] * 3,
                "std": [0.2] * 3,
            },
        }
        if adapter in ("siglip2_vision", "torchscript_descriptor"):
            entry["output_dim"] = SIGLIP_DIM
        if adapter == "pyiqa_metric":
            entry["metric"] = "m"
            entry["input"] = {
                "resize": "none",
                "size": None,
                "resample": "BICUBIC",
                "mean": None,
                "std": None,
            }
        registry[model_id] = entry
    return {
        "input": {"sources": [{"id": "main"}]},
        "paths": {"models_dir": "models", "cache_dir": ".cache"},
        "model_store": {"download": download_values()},
        "runtime": {
            "gpus": [0],
            "vram_budget_gb": 8,
            "retry_limit": 1,
            "vram_check": {
                "before": True,
                "after_must_match_baseline": True,
                "tolerance_mb": 1,
                "wait_timeout_s": 1,
                "poll_s": 1,
                "query_timeout_s": 1,
            },
        },
        "models": registry,
        "embedding": {
            "main_model": {"chosen": "siglip2-so400m"},
            "copy_descriptor": {"model": "sscd-disc-mixup"},
        },
        "gpu_pass": {
            "compute": "gpu",
            "cpu_processes": 1,
            "decode_threads": 1,
            "prefetch_batches": 1,
            "schedule": {"mode": "eager"},
            "shard_timeout_s": 1,
            "worker_stop_s": 1,
            "heads": {
                "iqa": {"enabled": True, "model": "topiq-nr"},
                "nsfw_level": {"enabled": True, "model": "freepik-nsfw"},
                "watermark_p": {"enabled": True, "model": "watermark-siglip2", "positive_label": "watermark"},
                "nudenet": {"enabled": False},
            },
        },
    }
