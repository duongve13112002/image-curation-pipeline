"""Shared helpers for the profile tests (test-only code, never imported by the package).

The tests build profiles as plain dictionaries, dump them to YAML under a temporary project root and load them
with the real loader. The dictionary merge here is written independently of the loader's merge, so loading
`extends` chains is also checked against it.
"""

from __future__ import annotations

import copy
import functools
import json
import multiprocessing
import multiprocessing.connection
import re
import socket
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml
from tracked_copy import copy_tracked

from curation.profile import Config, Problem, ProfileError, load_profile
from curation.profile.waits import POLL_MAX_S, sleep_limit_s

REPO = Path(__file__).resolve().parents[2]
EXAMPLE = "configs/curation.example.yaml"
DEV_EXAMPLE = "configs/curation.dev.example.yaml"
OVERLAY = "configs/overlays/k8s-minio-pvc.example.yaml"
ALL_EXAMPLES = (EXAMPLE, DEV_EXAMPLE, OVERLAY)

SENTINELS = (
    "fit_from_gt",
    "fit_from_bench",
    "fit_from_pilot",
    "fit_from_audit",
    "fit_from_reference_outliers",  # T-REFINFO B3: concepts.references.outlier_z only
    "pin_required",
    "deploy_required",
    "design_required",
    "ask_user",
)

# test-only: one concrete value per sentinel key of the dev example, so the profile becomes `ready`.
# The values are arbitrary valid ones; none is a recommendation or a fitted number.
_SAMPLING = {
    "temperature": 0.2,
    "top_p": 0.9,
    "top_k": 40,
    "min_p": 0.0,
    "presence_penalty": 0.0,
    "frequency_penalty": 0.0,
    "repetition_penalty": 1.0,
    "seed": 1,
}
READY_VALUES: dict[str, Any] = {
    "embedding.bakeoff.language.model_path": "models/language.bin",
    "embedding.bakeoff.language.model_size": 10,
    "embedding.bakeoff.language.model_sha256": "0" * 64,
    "embedding.bakeoff.language.labels": ["vi", "en"],
    "embedding.bakeoff.language.min_probability": 0.5,
    "embedding.bakeoff.language.probability_evidence": "evidence/fit.md",
    "runtime.teardown_timeout_s": 5,
    "storage.map_timeout_s": 30,
    "storage.claim_lease_s": 3600,
    # T-GPUSTART: the GPU worker lifecycle keys (`deploy_required` in the dev example until measured)
    "gpu_pass.worker_start_timeout_s": 30,
    "gpu_pass.worker_exit_timeout_s": 30,
    "concepts.run.worker_start_timeout_s": 30,
    "concepts.run.worker_exit_timeout_s": 30,
    "deployment.gpu_pods": "separate_jobs",
    "paths.thumb_long_side": 256,
    "paths.thumb_jpeg_quality": 85,
    "runtime.retry_limit": 3,
    "storage.object.endpoint_url": "https://object.example.invalid",
    "storage.object.region": "region-1",
    "storage.object.url_style": "path",
    "storage.object.credentials.key_file": ".secrets/object-store.json",
    "storage.object.multipart.part_mb": 16,
    "storage.object.request_retries.max": 3,
    "storage.object.request_retries.backoff_s": 0.5,
    "storage.object.timeouts.connect_s": 5,
    "storage.object.timeouts.read_s": 30,
    "storage.scratch.tier": "node_local",
    "storage.scratch.path": "data/scratch",
    "storage.scratch.max_gb": 20,
    "storage.read.parallel_reads": 4,
    "storage.read.prefetch_shards": 2,
    "storage.read.range_read_mb": 8,
    "storage.write.shard_target_mb": 64,
    "storage.write.parallel_writes": 4,
    "storage.write.orphan_min_age_s": 3600,
    "storage.posix.replace_retries.max": 5,
    "storage.posix.replace_retries.backoff_s": 0.05,
    "storage.scratch.claim_stale_s": 600,
    "storage.scratch.claim_poll_s": 5,
    "integrity.min_side_px": 32,
    "features.working_size_long_side": 512,
    "embedding.main_model.chosen": "siglip2-so400m",
    "concepts.text_model": "siglip2-so400m-text",
    "embedding.query_pooling": "max",
    "gpu_pass.heads.watermark_p.positive_label": "label-test",
    "concepts.top_k": 5,
    "concepts.health.coherence_rank_fraction": 0.2,
    "concepts.health.min_coherence": 0.3,
    "concepts.references.outlier_z": 2.0,
    "concepts.tree.neighbors": 8,
    "dedup.candidate_search.k": 10,
    "dedup.candidate_search.hash_k": 10,
    "dedup.candidate_search.exact_below_occurrences": 1000,
    "dedup.candidate_search.block_rows": 256,
    "dedup.candidate_search.hash_chunks": 8,
    "dedup.candidate_search.index.factory": "IVF16,Flat",
    "dedup.candidate_search.index.nprobe": 4,
    "dedup.candidate_search.index.train_rows": 1000,
    "dedup.candidate_search.max_resident_gb": 4.0,
    "dedup.medoid_cosine_min": 0.8,
    "dedup.near_dup.phash_hamming_max": 6,
    "dedup.near_dup.sscd_cosine_min": 0.9,
    "dedup.possible_dup_band": {"phash_hamming_max": 12, "sscd_cosine_min": 0.88},
    "dedup.crop_copies.band": {"sscd_cosine_min": 0.88, "semantic_cosine_min": 0.7},
    "dedup.max_cluster_size": 50,
    "filters.min_side.flag_below": 256,
    "filters.aspect.flag_above": 4.0,
    "filters.file_bytes.flag_below": 2048,
    "filters.blur.threshold": 0.1,
    "filters.compression.threshold": 0.5,
    "filters.watermark.slight_min": 0.2,
    "filters.watermark.medium_min": 0.5,
    "filters.watermark.obvious_min": 0.8,
    "filters.text_heavy.threshold": 0.5,
    "filters.nsfw.level_map": {
        "neutral": "none",
        "low": "none",
        "medium": "nsfw_suggestive",
        "high": "nsfw_explicit",
    },
    "filters.ai_detected.threshold": 0.9,
    "router.calibrator.kind": "logistic",
    "router.present_p_min": 0.9,
    "router.absent_p_max": 0.1,
    "router.absent_proto_cos_max": 0.2,
    "router.candidate_p_min": 0.3,
    "router.candidate_recall_target": 0.975,  # T-CANDKEYS
    "router.candidate_strong_p_min": 0.7,  # T-CANDKEYS
    "router.precision_target": 0.95,
    "router.keyword_present_p_min": 0.8,
    # T-032: the probe cuts (test values; doubt below confirm in each class, as the settings require)
    "router.probe.absent.healthy.p_own_max": 0.1,
    "router.probe.absent.healthy.p_probe_max": 0.1,
    "router.probe.absent.unhealthy.p_own_max": 0.1,
    "router.probe.absent.unhealthy.p_probe_max": 0.1,
    "decision.probe.doubt_p_max.healthy": 0.2,
    "decision.probe.doubt_p_max.unhealthy": 0.2,
    "decision.probe.confirm_p_min.healthy": 0.9,
    "decision.probe.confirm_p_min.unhealthy": 0.9,
    "decision.vlm_present_p_min": 0.8,  # T-012 piece 3
    "decision.vlm_absent_p_max": 0.2,
    "decision.vlm_candidate_present_p_min": 0.85,  # T-VLMKINDS: the candidate kind's own pair
    "decision.vlm_candidate_absent_p_max": 0.15,
    "vlm.stage.calibration_kinds.own": "own",  # T-VLMKINDS: one calibration group per request kind
    "vlm.stage.calibration_kinds.candidate": "candidate",
    "vlm.stage.calibration_kinds.keyword": "keyword",
    "vlm.stage.request_kinds": ["own", "candidate", "keyword"],  # T-KWHOLD: every kind (production)
    # T-VLMCAL: the ready profile is an adjudicating one; its digest is test-only (a well-formed value no file has; the
    # fit overlay sets the real one), so every mode loads without a sentinel
    "vlm.stage.calibration_use": "adjudicate",
    "vlm.stage.calibration_sha256": "sha256:" + "0" * 64,
    "vlm.backends.main.base_urls": ["http://127.0.0.1:8080/v1"],
    "vlm.backends.main.model.revision": "rev-test",
    "vlm.backends.main.timeout_s": 60,
    "vlm.backends.main.retries.max": 2,
    "vlm.backends.main.retries.backoff_s": 1.0,
    "vlm.backends.main.max_request_image_bytes": 50_000_000,  # T-CTXGEN: test-only value, far above every fixture
    "vlm.image_resample": "lanczos",
    "vlm.keyword_verification.form": "per_keyword_calls",
    "vlm.keyword_verification.p_min": 0.8,
    "vlm.roles.scorer.sampling.seed": 0,
    "vlm.roles.keyword_scorer.sampling.seed": 0,
    "vlm.roles.teacher.prompt_id": "teacher_test",
    "vlm.roles.teacher.max_tokens": 512,
    "vlm.roles.teacher.reasoning.effort": "low",
    "vlm.roles.teacher.reasoning.budget_tokens": 1024,
    "vlm.roles.relation_labeler.max_tokens": 256,
    "vlm.roles.relation_labeler.reasoning.mode": "off",
    "vlm.roles.relation_labeler.reasoning.effort": "backend_default",
    "vlm.roles.relation_labeler.reasoning.budget_tokens": None,
    "vlm.roles.context_writer.max_tokens": 256,  # T-CTXGEN: test-only values for the new role
    "input.folder_mode.create_context.max_calls": 10,
    "review.batch_size": 12,  # not above the 4 x 4 cells below: one batch is one sheet (checked by the review export)
    "review.contact_sheet.grid": [4, 4],
    "review.contact_sheet.thumb_long_side": 256,
    "review.cross_family_check_fraction": 0.1,
    "ground_truth.min_items_per_class": 5,
    "fit.min_folders_per_class": 3,  # T-022a
    "fit.label_sources.assumed_prevalence.blur": 0.1,  # T-SYNTH
    "fit.label_sources.assumed_prevalence.compression": 0.1,
    "fit.label_sources.assumed_prevalence.watermark": 0.1,
    "fit.label_sources.assumed_prevalence.nsfw": 0.1,  # T-NSFWFIT
    # T-022a piece 2: test values, never a recommendation
    "fit.precision_min.blur": 0.9,
    "fit.precision_min.compression": 0.9,
    "fit.precision_min.watermark_slight": 0.8,
    "fit.precision_min.watermark_medium": 0.85,
    "fit.precision_min.watermark_obvious": 0.9,
    "fit.precision_min.nsfw_suggestive": 0.8,
    "fit.precision_min.nsfw_explicit": 0.9,
    # T-022b: the user's numbers (`ask_user` in the main example); test values, never a recommendation
    "fit.calibration.ece_max": 0.05,  # design_required in the main example (T-022b fix round 1)
    "fit.vlm_precision_min.present": 0.9,
    "fit.vlm_precision_min.keyword": 0.9,
    "fit.vlm_precision_min.candidate": 0.9,  # T-VLMKINDS
}
# test-only: the S2 registry of the dev example, every pinned or benchmarked value replaced by an arbitrary valid one
for _model in ("siglip2-so400m", "sscd-disc-mixup", "topiq-nr", "freepik-nsfw", "watermark-siglip2"):
    _prefix = f"models.{_model}"
    READY_VALUES[f"{_prefix}.revision"] = "rev-test"
    READY_VALUES[f"{_prefix}.files[0].path"] = f"{_model}/weights.bin"
    READY_VALUES[f"{_prefix}.files[0].size_bytes"] = 10
    READY_VALUES[f"{_prefix}.files[0].sha256"] = "0" * 64
    READY_VALUES[f"{_prefix}.batch_size"] = 4
    READY_VALUES[f"{_prefix}.vram_gb"] = 1.0
    if _model == "siglip2-so400m":
        READY_VALUES[f"{_prefix}.output_dim"] = 16
    if _model != "topiq-nr":
        READY_VALUES[f"{_prefix}.input.size"] = 64
        READY_VALUES[f"{_prefix}.input.mean"] = [0.5, 0.5, 0.5]
        READY_VALUES[f"{_prefix}.input.std"] = [0.5, 0.5, 0.5]
    if _model in ("siglip2-so400m", "sscd-disc-mixup", "topiq-nr"):
        READY_VALUES[f"{_prefix}.repository"] = "repo-test"
for _model in (
    "nudenet-320n",
    "nudenet-640m",
):  # T-008c: identity and input are real values; only the benchmarked ones are filled
    READY_VALUES[f"models.{_model}.batch_size"] = 4
    READY_VALUES[f"models.{_model}.vram_gb"] = 1.0
READY_VALUES["filters.nsfw.nudenet_cuts.suggestive"] = 0.3
READY_VALUES["filters.nsfw.nudenet_cuts.explicit"] = 0.7
for _role in ("teacher", "relation_labeler", "context_writer"):
    for _key, _val in _SAMPLING.items():
        READY_VALUES[f"vlm.roles.{_role}.sampling.{_key}"] = _val
for _backend in ("cloud_claude", "cloud_gemini"):
    READY_VALUES[f"vlm.backends.{_backend}.max_concurrency"] = 2
    READY_VALUES[f"vlm.backends.{_backend}.timeout_s"] = 60
    READY_VALUES[f"vlm.backends.{_backend}.retries.max"] = 2
    READY_VALUES[f"vlm.backends.{_backend}.retries.backoff_s"] = 1.0
    READY_VALUES[f"vlm.backends.{_backend}.structured_max_tokens"] = 128
    # test-only: every sampling key allowed, so the adapter-level tests can bind the example roles' neutral sampling
    # values to a cloud backend and pin each provider's wire names; the shipped example lists what each API takes
    READY_VALUES[f"vlm.backends.{_backend}.sampling_fields"] = [
        "temperature",
        "top_p",
        "top_k",
        "min_p",
        "presence_penalty",
        "frequency_penalty",
        "repetition_penalty",
        "seed",
        "stop",
    ]
for _backend in ("main", "cloud_claude", "cloud_gemini"):  # T-012a fix round 1
    READY_VALUES[f"vlm.backends.{_backend}.retries.max_retry_after_s"] = 30
    READY_VALUES[f"vlm.backends.{_backend}.retries.jitter"] = 0.25
# test-only values (the repository names no real model's switch): a body fragment per provider that needs one
READY_VALUES["vlm.backends.cloud_claude.thinking_off_wire"] = {"thinking": {"type": "disabled"}}
READY_VALUES["vlm.backends.cloud_gemini.thinking_off_wire"] = {
    "generationConfig": {"thinkingConfig": {"thinkingBudget": 0}}
}


def deep_merge(base: Any, over: Any) -> Any:
    """Maps merge by key, anything else replaces (the documented merge rule, written again for the tests)."""
    if isinstance(base, dict) and isinstance(over, dict):
        out = copy.deepcopy(base)
        for key, value in over.items():
            out[key] = deep_merge(out[key], value) if key in out else copy.deepcopy(value)
        return out
    return copy.deepcopy(over)


_PART = re.compile(r"([^.\[\]]+)|\[(\d+)\]")


def _steps(dotted: str) -> list[str | int]:
    """`a.b[1].c` -> ['a', 'b', 1, 'c']."""
    return [m.group(1) if m.group(1) is not None else int(m.group(2)) for m in _PART.finditer(dotted)]


def set_path(data: dict[str, Any], dotted: str, value: Any) -> None:
    """Set `a.b[0].c` inside nested containers, creating the maps on the way."""
    cur: Any = data
    *head, last = _steps(dotted)
    for part in head:
        cur = cur[part] if isinstance(part, int) else cur.setdefault(part, {})
    cur[last] = value


def get_path(data: Any, dotted: str) -> Any:
    cur = data
    for part in _steps(dotted):
        cur = cur[part]
    return cur


def del_path(data: dict[str, Any], dotted: str) -> None:
    cur: Any = data
    *head, last = _steps(dotted)
    for part in head:
        cur = cur[part]
    del cur[last]


def read_yaml(root: Path, name: str) -> dict[str, Any]:
    loaded = yaml.safe_load((root / name).read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def make_root(target: Path) -> Path:
    """A project root with the shipped configs and schemas, plus a dummy `agent_review.v0` schema."""
    (target / "contracts").mkdir(parents=True)
    copy_tracked(
        REPO, target, ("contracts/schemas", "configs")
    )  # Git-listed files only, never an ignored local one
    dummy = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "agent_review.v0",
        "type": "object",
    }
    (target / "contracts" / "schemas" / "agent_review.v0.schema.json").write_text(json.dumps(dummy), "utf-8")
    return target


def ready_data(root: Path) -> dict[str, Any]:
    """The dev example merged by hand with every sentinel replaced, status `ready`: one standalone profile."""
    base = read_yaml(root, EXAMPLE)
    dev = read_yaml(root, DEV_EXAMPLE)
    dev.pop("extends")
    data: dict[str, Any] = deep_merge(base, dev)
    for path, value in READY_VALUES.items():
        set_path(data, path, value)
    data["status"] = "ready"
    return data


def write_profile(root: Path, data: dict[str, Any], name: str = "profile.yaml") -> Path:
    file = root / name
    file.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return file


def load_data(root: Path, data: dict[str, Any], mode: str | None = None) -> Config:
    return load_profile(write_profile(root, data), project_root=root, mode=mode)


def problems_of(root: Path, data: dict[str, Any], mode: str | None = None) -> list[Problem]:
    """Every problem the loader reports for `data` (empty when it is accepted)."""
    try:
        load_data(root, data, mode)
    except ProfileError as exc:
        return list(exc.problems)
    return []


def _bisect_largest(accepted: Callable[[float], bool]) -> float:
    """The largest float in [1, 1e12] that `accepted` takes, by bisection (200 steps reach adjacent floats)."""
    low, high = 1.0, 1e12  # 1 s is accepted everywhere
    if accepted(high):
        return high  # 1e12 s exceeds `threading.TIMEOUT_MAX` on every platform, so the tests' `min()` clamps to it
    for _ in range(200):
        middle = (low + high) / 2
        if accepted(middle):
            low = middle
        else:
            high = middle
    return low


# The real primitives, taken at import: a test double that replaces `socket.socketpair` or `multiprocessing.connection.wait`
# for one test must not decide the platform bound the helpers below keep for the whole process.
_REAL_SOCKETPAIR = socket.socketpair
_REAL_CONNECTION_WAIT = multiprocessing.connection.wait


@functools.cache
def largest_socket_timeout_s() -> float:
    """TEST-ONLY: the largest value a blocking socket call takes on this machine, found by bisection with `recv` on a
    ready `socketpair` after `settimeout` (no constant names it: Windows takes up to 2147483.647 s, N137). The
    wait-limit tests build their boundary rows from it, so they hold on every platform without a typed-in limit. When
    the platform takes everything up to 1e12 s the helper returns 1e12, which is above `threading.TIMEOUT_MAX`, so
    callers clamp it with `min()`; it is not the platform's true limit then. Kept per process: the limit cannot change
    while it runs, and each bisection opens about 200 socket pairs (on Windows loopback TCP connections that leave
    ports in TIME_WAIT: the port exhaustion of CI window 20, T-012c round 3)."""

    def accepted(value: float) -> bool:
        first, second = _REAL_SOCKETPAIR()
        with first, second:
            second.send(b"x")
            try:
                first.settimeout(value)
                first.recv(1)
            except OverflowError:
                return False
        return True

    return _bisect_largest(accepted)


LINUX_TIMEOUT_MAX = 9.223372036854775e9  # TEST-ONLY: the figure the CI log printed for Linux (9.22337e+09 s)
START_NS = 10**15  # TEST-ONLY: a fake monotonic clock, a machine up for about 11.6 days


def patch_linux_sleep_limits(monkeypatch: Any) -> list[int]:
    """TEST DOUBLE of a Linux machine for the sleep limit: the thread limit is Linux's and the monotonic clock `waits`
    reads is a fake that starts at `START_NS`. Returns the one-item list that holds the clock (nanoseconds), so a
    test can run it on. Used by every test that needs the Linux-only limit on any platform."""
    from curation.profile import waits as waits_module

    clock = [START_NS]
    monkeypatch.setattr(waits_module, "monotonic_ns", lambda: clock[0])
    monkeypatch.setattr(waits_module, "TIMEOUT_MAX", LINUX_TIMEOUT_MAX)
    return clock


def largest_accepted_socket_s() -> float:
    """TEST-ONLY: the largest socket timeout the load rule accepts on this machine, the one every socket boundary row
    uses: the bisected platform limit, never above the protocol limit the source applies first (`waits.POLL_MAX_S`:
    a CPython that clamps silently answers 1e12 to the bisection, so the raw helper alone is a bound the source no
    longer uses; the CI failure of T-012c round 2)."""
    return min(largest_socket_timeout_s(), POLL_MAX_S)


# TEST-ONLY slack for the sleep rows: the sleep limit falls with the machine's clock, so a value read now must still be
# startable a moment later (1e-9 of 4.6e9 s is about 4 s; the clock moves microseconds between two reads).
SLEEP_SLACK = 1e-9


def startable_sleep_s() -> float:
    """TEST-ONLY: a sleep the rule accepts now and a moment later (the limit minus the slack)."""
    return sleep_limit_s() * (1 - SLEEP_SLACK)


def unstartable_sleep_s() -> float:
    """TEST-ONLY: a sleep the rule refuses now and later (the limit only falls)."""
    return sleep_limit_s() * (1 + SLEEP_SLACK)


@functools.cache
def largest_process_wait_s() -> float:
    """TEST-ONLY: the largest timeout `multiprocessing.connection.wait` takes on a ready pipe (the primitive of a process
    join and, on POSIX, of a captured subprocess wait), by bisection. Windows takes any value here (it wraps), so the
    helper returns 1e12 and callers clamp it to `threading.TIMEOUT_MAX`; Linux stops at the `poll()` limit. Kept per
    process, like `largest_socket_timeout_s`."""

    def accepted(value: float) -> bool:
        reader, writer = multiprocessing.Pipe(duplex=False)
        try:
            writer.send(1)
            _REAL_CONNECTION_WAIT([reader], timeout=value)
        except OverflowError:
            return False
        finally:
            reader.close()
            writer.close()
        return True

    return _bisect_largest(accepted)


def text_of(problems: list[Problem]) -> str:
    return "\n".join(p.format() for p in problems)


def has_problem(problems: list[Problem], path: str, code: str | None = None) -> bool:
    return any(p.path == path and (code is None or p.code == code) for p in problems)
