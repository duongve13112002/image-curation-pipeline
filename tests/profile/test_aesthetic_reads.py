"""The `aesthetic_score` column binds every profile key its source reads to the S9 stage view (T-AESSCORE fix round 1,
R-031): a key the column reads but the read table does not bind to S9 would let a resumed run reuse answers or scores made
under other settings. With the column off (or the other source on) none of these keys moves S9.

The `vlm` source is checked two ways: every key the settings objects read (recorded through `Config.get`) has S9 as a reader,
and changing each key changes the S9 stage input. The `head` source reads whole value trees (`thaw(config.values)`), so its
keys are checked by effect: the vector settings and the model reference the head binding uses move with each key.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from curation.aesthetic.head import active_vector_settings, model_ref_of
from curation.aesthetic.vlm import identity_of
from curation.aesthetic.vlm_stage import _positive, storage_reader
from curation.profile import Config, FrozenDict, reads, thaw
from curation.vlm.stage_settings import COMMIT_ANSWERS_KEY, PREFETCH_REQUESTS_KEY
from profile_helpers import load_data, set_path

ROLE = "scorer"
DIGEST = "0" * 64
PROJECT_ROOT = (
    Path(__file__).resolve().parents[2]
)  # the settings reader only stores it; no file under it is read here
VLM_BLOCK = {
    "enabled": True,
    "source": "vlm",
    "vlm": {
        "role": ROLE,
        "prompt": {"path": "prompts/p.md", "sha256": DIGEST},
        "scores": {"path": "s.parquet", "sha256": DIGEST},
    },
}
HEAD_BLOCK = {"enabled": True, "source": "head", "head": {"path": "h.parquet", "sha256": DIGEST}}


def _config(root: Path, ready: dict[str, Any], block: dict[str, Any] | None) -> Config:
    # the S2 settings reader (`head` source) wants the url-sourced copy descriptor to name a URL; the READY value is a dummy
    set_path(ready, "models.sscd-disc-mixup.repository", "https://example.invalid/sscd.pt")
    set_path(ready, "models.sscd-disc-mixup.revision", "sha256:" + "a" * 64)
    set_path(ready, "models.sscd-disc-mixup.files[0].sha256", "a" * 64)
    if block is not None:
        set_path(ready, "aesthetic", block)
    return load_data(root, ready)


def _with(config: Config, path: str, new: Any) -> Config:
    data = thaw(config.values)
    cur: Any = data
    steps: list[str | int] = []
    for chunk in path.split("."):
        name, *indexes = chunk.split("[")
        steps.append(name)
        steps.extend(int(i.rstrip("]")) for i in indexes)
    for step in steps[:-1]:
        cur = cur[step]
    cur[steps[-1]] = new
    return Config(values=FrozenDict(data), origins=config.origins, files=config.files)


def _changed(value: Any) -> Any:
    if isinstance(value, bool):
        return not value
    if isinstance(value, int):
        return value + 1
    if isinstance(value, float):
        return value + 0.5
    if isinstance(value, str):
        return value + "x"
    return "x" if value is None else ["x"]


def _leaves_under(config: Config, prefix: str) -> list[str]:
    return [
        p
        for p, _ in reads.iter_leaves(config.values)
        if p == prefix or p.startswith((prefix + ".", prefix + "["))
    ]


class Recorder:
    """A `Config` stand-in that records every dotted key a settings reader asks for (`get` only)."""

    def __init__(self, config: Config) -> None:
        self.config = config
        self.seen: list[str] = []

    def get(self, dotted: str) -> Any:
        value = self.config.get(dotted)
        self.seen.append(dotted)
        return value


def _vlm_paths(config: Config) -> list[str]:
    """Every key the `vlm` source reads, as leaf paths: the keys the settings readers ask for, expanded to their leaves."""
    rec = Recorder(config)
    identity_of(rec, ROLE, PROJECT_ROOT)
    _positive(rec, PREFETCH_REQUESTS_KEY)
    _positive(rec, COMMIT_ANSWERS_KEY)
    storage_reader(None, rec)  # type: ignore[arg-type]  # only the profile is read here, never the store
    out: list[str] = []
    for key in dict.fromkeys(rec.seen):
        if key == "input.sources":  # the reader uses the id and root of each source, nothing else of it
            out += [
                f"input.sources[{i}].{leaf}" for i in range(len(config.get(key))) for leaf in ("id", "root")
            ]
        else:
            out += _leaves_under(config, key) or [key]
    return list(dict.fromkeys(out))


def test_the_vlm_source_reads_the_keys_the_probe_expects(root: Path, ready: dict[str, Any]) -> None:
    paths = _vlm_paths(_config(root, ready, VLM_BLOCK))
    for must in (
        "vlm.image_max_side",
        "vlm.image_resample",
        "vlm.budget_ledger",
        "vlm.image_memo_bytes",
        PREFETCH_REQUESTS_KEY,
        COMMIT_ANSWERS_KEY,
        "integrity.max_image_pixels",
        "input.sources[0].root",
        f"vlm.roles.{ROLE}.prompt_id",
    ):
        assert must in paths, f"the recorder did not see {must}: the probe is stale"
    assert any(
        p.startswith("vlm.backends.main.") for p in paths
    )  # the role binds `main` in the example profile


def test_vlm_source_every_key_read_is_bound_to_s9_and_moves_its_input(
    root: Path, ready: dict[str, Any]
) -> None:
    config = _config(root, ready, VLM_BLOCK)
    base = config.stage_hash_input("S9")
    failures: list[str] = []
    for path in _vlm_paths(config):
        if "S9" not in reads.readers(path, config.values):
            failures.append(f"{path}: S9 is not a reader")
            continue
        if _with(config, path, _changed(_leaf(config, path))).stage_hash_input("S9") == base:
            failures.append(f"{path}: the S9 input did not change")
    assert not failures, "\n".join(failures[:30])


def _leaf(config: Config, path: str) -> Any:
    return next(v for p, v in reads.iter_leaves(config.values) if p == path)


def _s9_without_the_column(path: str) -> bool:
    """True when a row that does not depend on the column already names S9 for this key (`input.sources[].id`)."""
    norm = reads.normalize(path)
    return any(
        "S9" in r.stages for r in reads.READ_RULES if not r.aesthetic and reads._matches(r.pattern, norm)
    )


@pytest.mark.parametrize("block", [None, {**VLM_BLOCK, "enabled": False}, HEAD_BLOCK])
def test_vlm_keys_move_nothing_in_s9_when_the_column_is_off_or_the_head_is_the_source(
    root: Path, ready: dict[str, Any], block: dict[str, Any] | None
) -> None:
    config = _config(root, ready, block)
    vlm_paths = _vlm_paths(_config(root, dict(ready) | {"aesthetic": VLM_BLOCK}, None))
    base = config.stage_hash_input("S9")
    moved = [
        p
        for p in vlm_paths
        if _with(config, p, _changed(_leaf(config, p))).stage_hash_input("S9") != base
        and not _s9_without_the_column(p)
    ]
    assert not moved, moved[:10]


def test_the_other_roles_and_backends_do_not_move_s9(root: Path, ready: dict[str, Any]) -> None:
    config = _config(root, ready, VLM_BLOCK)
    base = config.stage_hash_input("S9")
    for path in (
        "vlm.roles.keyword_scorer.prompt_id",
        "vlm.roles.teacher.prompt_id",
        "vlm.backends.cloud_claude.timeout_s",
    ):
        leaf = _leaf(config, path)
        assert _with(config, path, _changed(leaf)).stage_hash_input("S9") == base, path


def test_the_s8_and_s7_views_do_not_move_with_the_column(root: Path, ready: dict[str, Any]) -> None:
    off, on = _config(root, ready, None), _config(root, dict(ready) | {"aesthetic": VLM_BLOCK}, None)
    for stage in ("S7", "S8", "S3", "S2"):
        assert off.stage_hash_input(stage) == on.stage_hash_input(stage), stage


# ---- source head -----------------------------------------------------------------------------------------------------------
def _head_changes(config: Config) -> list[tuple[str, Any]]:
    chosen = config.get("embedding.main_model.chosen")
    out: list[tuple[str, Any]] = [
        ("paths.thumb_long_side", config.get("paths.thumb_long_side") + 1),
        ("paths.thumb_jpeg_quality", config.get("paths.thumb_jpeg_quality") - 1),
        (f"models.{chosen}.revision", config.get(f"models.{chosen}.revision") + "x"),
    ]
    return out


def test_head_source_binds_the_choice_of_the_main_model(root: Path, ready: dict[str, Any]) -> None:
    config = _config(root, ready, HEAD_BLOCK)
    chosen = config.get("embedding.main_model.chosen")
    entry = thaw(config.get(f"models.{chosen}"))
    entry["revision"] = "rev-other"
    with_alt = _with(
        config, "models.alt-main", entry
    )  # a second registry entry, so only the choice differs below
    switched = _with(with_alt, "embedding.main_model.chosen", "alt-main")
    assert model_ref_of(switched) != model_ref_of(
        with_alt
    )  # premise: the choice changes what the head is bound to
    assert "S9" in reads.readers("embedding.main_model.chosen", config.values)
    assert switched.stage_hash_input("S9") != with_alt.stage_hash_input("S9")


def test_head_source_binds_the_vector_keys_and_each_moves_the_binding_too(
    root: Path, ready: dict[str, Any]
) -> None:
    config = _config(root, ready, HEAD_BLOCK)
    base = config.stage_hash_input("S9")
    vectors, ref = active_vector_settings(config), model_ref_of(config)
    for path, new in _head_changes(config):
        changed = _with(config, path, new)
        # premise: this key changes what the head is bound to (vector settings or the model reference)
        assert (active_vector_settings(changed), model_ref_of(changed)) != (vectors, ref), path
        assert "S9" in reads.readers(path, config.values), path
        assert changed.stage_hash_input("S9") != base, path
    for path in ("paths.thumb_color.alpha", "paths.thumb_resample", "paths.thumb_jpeg_subsampling"):
        assert "S9" in reads.readers(path, config.values), path


@pytest.mark.parametrize("block", [None, {**HEAD_BLOCK, "enabled": False}, VLM_BLOCK])
def test_head_keys_move_nothing_in_s9_when_the_column_is_off_or_the_vlm_is_the_source(
    root: Path, ready: dict[str, Any], block: dict[str, Any] | None
) -> None:
    config = _config(root, ready, block)
    base = config.stage_hash_input("S9")
    for path, new in _head_changes(_config(root, dict(ready) | {"aesthetic": HEAD_BLOCK}, None)):
        assert _with(config, path, new).stage_hash_input("S9") == base, path


def test_the_vlm_identity_takes_the_given_project_root_and_never_the_working_directory(
    root: Path, ready: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from curation.export import ExportSettings
    from curation.export.errors import ExportConfigError

    config = _config(root, ready, VLM_BLOCK)

    def no_cwd() -> Path:
        raise AssertionError("the ambient working directory was read")

    with monkeypatch.context() as patched:  # only around the calls: pytest itself reads the working directory
        patched.setattr(Path, "cwd", staticmethod(no_cwd))
        with pytest.raises(ExportConfigError, match="project root"):
            ExportSettings.from_config(config)
        settings = ExportSettings.from_config(config, root)
        expected = identity_of(config, ROLE, root)
    assert settings.aesthetic is not None and settings.aesthetic.vlm is not None
    assert settings.aesthetic.vlm.identity == expected


# keys of the `vlm` source that decide how fast or how much, never what an answer means: they stay out of the identity
# (and so out of the fitted letter scores' digest); every other key the source reads must move it
_SPEED_OR_VOLUME = (
    ".max_concurrency",
    ".timeout_s",
    ".retries",
    "vlm.budget_calls.",
    "vlm.budget_ledger",
    "vlm.image_memo_bytes",
    PREFETCH_REQUESTS_KEY,
    COMMIT_ANSWERS_KEY,
    "input.sources",
    ".base_urls",
    ".max_request_image_bytes",
    ".api_key_file",  # where the credential is read from, never what is asked
    ".admission.",  # pacing of the first requests of a backend
)


def test_the_identity_digest_moves_with_every_key_that_changes_what_the_model_sees_or_how_it_answers(
    root: Path, ready: dict[str, Any]
) -> None:
    from curation.aesthetic.vlm import identity_digest, role_identity

    config = _config(root, ready, VLM_BLOCK)
    base = identity_digest(role_identity(config, ROLE, PROJECT_ROOT))
    moving: set[str] = set()
    still: list[str] = []
    for path in _vlm_paths(config):
        changed = _with(config, path, _changed(_leaf(config, path)))
        try:
            digest = identity_digest(role_identity(changed, ROLE, PROJECT_ROOT))
        except Exception:  # a changed value the settings reader refuses is a refusal, not an unseen change
            continue
        if digest != base:
            moving.add(path)
        elif not any(s in path for s in _SPEED_OR_VOLUME):
            still.append(path)
    assert not still, f"keys the identity digest ignores: {still}"
    for name in (
        "model.revision",
        "model.id",
        "image_max_side",
        "max_image_pixels",
        "logprobs.enabled",
        "reasoning.mode",
        "sampling.temperature",
        "output.format",
    ):
        assert any(p.endswith(name) for p in moving), f"{name} does not move the identity: {sorted(moving)}"
    # `_changed` makes an invalid resample name, so this one is moved by hand with another valid filter
    other = "nearest" if config.get("vlm.image_resample") != "nearest" else "bilinear"
    resampled = identity_digest(role_identity(_with(config, "vlm.image_resample", other), ROLE, PROJECT_ROOT))
    assert resampled != base
