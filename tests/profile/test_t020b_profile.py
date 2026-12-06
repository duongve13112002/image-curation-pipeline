"""T-020b: the main embedding as a profile choice. The Qwen dev profile switches every coupled key in one file and reaches
the S2 and S3 settings; a switch that forgets the text side (or names a non-main adapter) is refused at load; the
bake-off options and the pinned split are validated keys of both example profiles."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from curation.profile import ProfileError, load_profile, thaw
from profile_helpers import READY_VALUES, REPO, load_data, problems_of, set_path

QWEN_DEV = "configs/curation.dev.qwen3vl.example.yaml"


@pytest.mark.parametrize(
    ("name", "main"),
    [
        ("curation.dev.example.yaml", "mistral-multimodal-embed-1b"),
        ("curation.server.proposal.yaml", "mistral-multimodal-embed-1b"),
        ("curation.dev.clipstral.example.yaml", "mistral-multimodal-embed-1b"),
        ("curation.dev.siglip.example.yaml", "siglip2-so400m"),
        ("curation.dev.fitted.yaml", "mistral-multimodal-embed-1b"),
        ("curation.dev.siglip.fitted.yaml", "siglip2-so400m"),
        ("curation.server.fitted.yaml", "siglip2-so400m"),
        ("curation.server.siglip.fitted.yaml", "siglip2-so400m"),
        ("curation.production.fitted.example.yaml", "siglip2-so400m"),
        ("curation.dev.qwen3vl.example.yaml", "qwen3-vl-embedding-2b"),
    ],
)
def test_example_embedding_selections(name: str, main: str) -> None:
    config = load_profile(REPO / "configs" / name, project_root=REPO)
    siglip = main == "siglip2-so400m"
    assert config.get("embedding.main_model.chosen") == main
    assert config.get("concepts.text_model") == main + "-text"
    assert list(config.get("embedding.concept_queries")) == (
        ["name", "name_and_description"] if siglip else ["name_and_description"]
    )
    assert config.get("embedding.query_pooling") == ("mean" if siglip else "max")
    assert config.get("embedding.query_instruction") is None
    assert config.get("concepts.query_text.lowercase") is siglip


def test_clipstral_fitted_profile_uses_confirmed_router_values_and_the_scorer_family() -> None:
    from curation.ground_truth.silver import family_of

    config = load_profile(REPO / "configs/curation.dev.fitted.yaml", project_root=REPO)
    evidence = REPO / "evidence/fit/routerv1-clipfit-2026-12-06/fit_result.json"
    record = json.loads(evidence.read_text(encoding="utf-8"))
    router_values = {key: config.get(key) for key in config.get("fitted.keys") if key.startswith("router.")}
    assert router_values == record["values"]
    sentinels = {entry.path: entry.name for entry in config.sentinels}
    for key in (
        "router.present_p_min",
        "router.candidate_p_min",
        "router.candidate_strong_p_min",
        "concepts.health.coherence_rank_fraction",
        "concepts.health.min_coherence",
    ):
        assert sentinels[key] == "fit_from_gt"
    families = config.get("ground_truth.silver.families")
    assert family_of(config.get("embedding.main_model.chosen"), families) == "mistral"


def test_the_qwen_dev_profile_switches_the_main_embedding_through_s2_and_s3(root: Path) -> None:
    from curation.concepts.settings import ConceptsSettings
    from curation.gpu_pass.settings import GpuPassSettings

    def resolve_clock(parent: str) -> Path:
        child = root / f"ready-{Path(parent).name}"
        child.write_text(
            f"schema_version: 1\nextends: {parent}\nstatus: ready\npurpose: smoke\n"
            f"runtime: {{teardown_timeout_s: {READY_VALUES['runtime.teardown_timeout_s']}}}\n"
            # T-GPUSTART: the lifecycle bounds the dev example leaves `deploy_required` (test-only values)
            "gpu_pass: {worker_start_timeout_s: 30, worker_exit_timeout_s: 30}\n"
            "concepts: {run: {worker_start_timeout_s: 30, worker_exit_timeout_s: 30}}\n",
            encoding="utf-8",
        )
        return child

    siglip = load_profile(resolve_clock("configs/curation.dev.siglip.example.yaml"), project_root=root)
    qwen = load_profile(resolve_clock(QWEN_DEV), project_root=root)
    values = thaw(qwen.values)
    assert values["embedding"]["main_model"]["chosen"] == "qwen3-vl-embedding-2b"
    assert values["concepts"]["text_model"] == "qwen3-vl-embedding-2b-text"
    assert values["concepts"]["query_text"]["lowercase"] is False
    assert values["embedding"]["query_instruction"] is None and values["purpose"] == "smoke"
    # a switch is a new run of these stages, never a resume of the other model's shards
    for stage in ("S2", "S3"):
        assert qwen.stage_hash_input(stage) != siglip.stage_hash_input(stage), stage
    gpu = GpuPassSettings.from_config(qwen)
    main = next(s.model for s in gpu.slots if s.slot == "main_embedding")
    assert (main.model_id, main.adapter) == ("qwen3-vl-embedding-2b", "qwen3vl_embedding_vision")
    s3 = ConceptsSettings.from_config(qwen)
    assert (s3.main.adapter, s3.text.adapter) == ("qwen3vl_embedding_vision", "qwen3vl_embedding_text")
    assert ConceptsSettings.from_config(siglip).text.adapter == "siglip2_text"


def test_a_switch_that_forgets_the_text_side_is_refused_at_load(root: Path, ready: dict[str, Any]) -> None:
    # concepts.text_model stays SigLIP's
    set_path(ready, "embedding.main_model.chosen", "qwen3-vl-embedding-2b")
    problems = problems_of(root, ready)
    assert any(
        p.path == "concepts.text_model" and "needs its text twin 'qwen3vl_embedding_text'" in p.message
        for p in problems
    ), problems
    set_path(ready, "concepts.text_model", "qwen3-vl-embedding-2b-text")
    loaded = load_data(root, ready)  # control: both switched
    assert loaded.get("concepts.text_model") == "qwen3-vl-embedding-2b-text"


def test_a_main_model_that_is_not_a_main_embedding_adapter_is_refused(
    root: Path, ready: dict[str, Any]
) -> None:
    set_path(ready, "embedding.main_model.candidates", ["siglip2-so400m", "sscd-disc-mixup"])
    set_path(ready, "embedding.main_model.chosen", "sscd-disc-mixup")
    problems = problems_of(root, ready)
    assert any(
        p.path == "embedding.main_model.chosen" and "not a main-embedding adapter" in p.message
        for p in problems
    ), problems


def test_a_text_model_that_is_not_a_key_is_refused(root: Path, ready: dict[str, Any]) -> None:
    set_path(ready, "concepts.text_model", "no-such-model")
    assert any(
        p.path == "concepts.text_model" and "not a key of models" in p.message
        for p in problems_of(root, ready)
    )


# ---- bake-off options and the pinned split ------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("path", "value"),
    [
        ("embedding.bakeoff.primary.siblings", "exclude"),
        ("embedding.bakeoff.verdict_on", "pooled"),
        ("ground_truth.split.pinned", "evidence/a4/split_pin_run1.parquet"),
    ],
)
def test_a_non_default_option_reaches_the_config(
    root: Path, ready: dict[str, Any], path: str, value: Any
) -> None:
    set_path(ready, path, value)
    assert load_data(root, ready).get(path) == value


def test_the_unpinned_scope_loads_with_a_pin(root: Path, ready: dict[str, Any]) -> None:
    set_path(ready, "ground_truth.split.pinned", "evidence/a4/pin.parquet")
    set_path(ready, "embedding.bakeoff.verdict_on", "unpinned")
    assert load_data(root, ready).get("embedding.bakeoff.verdict_on") == "unpinned"


@pytest.mark.parametrize(
    ("changes", "path", "needle"),
    [
        ({"embedding.bakeoff.primary.siblings": "drop"}, "embedding.bakeoff.primary.siblings", ""),
        ({"embedding.bakeoff.verdict_on": "new_only"}, "embedding.bakeoff.verdict_on", ""),
        (
            {"embedding.bakeoff.primary.siblings": "exclude", "embedding.bakeoff.primary.level": "concept"},
            "embedding.bakeoff.primary.siblings",
            "keyword level only",
        ),
        (
            {"embedding.bakeoff.verdict_on": "unpinned"},
            "embedding.bakeoff.verdict_on",
            "needs ground_truth.split.pinned",
        ),
        ({"ground_truth.split.pinned": "/abs/pin.parquet"}, "ground_truth.split.pinned", "relative"),
        ({"ground_truth.split.pinned": "../pin.parquet"}, "ground_truth.split.pinned", ".."),
    ],
)
def test_a_bad_option_is_refused_naming_the_key(
    root: Path, ready: dict[str, Any], changes: dict[str, Any], path: str, needle: str
) -> None:
    for dotted, value in changes.items():
        set_path(ready, dotted, value)
    problems = problems_of(root, ready)
    assert any(p.path == path and needle in p.message for p in problems), problems


@pytest.mark.parametrize("missing", ["siblings", "verdict_on", "pinned"])
def test_a_missing_option_is_refused_not_defaulted(root: Path, ready: dict[str, Any], missing: str) -> None:
    block = {
        "siblings": ready["embedding"]["bakeoff"]["primary"],
        "verdict_on": ready["embedding"]["bakeoff"],
        "pinned": ready["ground_truth"]["split"],
    }[missing]
    del block[missing]
    with pytest.raises(ProfileError, match=f"missing key '{missing}'"):
        load_data(root, ready)


def test_both_example_profiles_keep_the_pre_registered_rule(root: Path) -> None:
    for name in ("configs/curation.example.yaml", "configs/curation.dev.example.yaml", QWEN_DEV):
        values = thaw(load_profile(name, project_root=root).values)
        assert values["embedding"]["bakeoff"]["primary"]["siblings"] == "count", name
        assert values["embedding"]["bakeoff"]["verdict_on"] == "pooled", name
        assert values["ground_truth"]["split"]["pinned"] is None, name
