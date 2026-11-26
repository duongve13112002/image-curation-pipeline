"""`ConceptsSettings`: every key S3 reads is validated (a refusal test with the dotted key in the message), every key
accepts a non-default value, and a fitted health value may stay a sentinel (R-004) while every other sentinel is refused.
Pure validation: no model, no GPU, no files."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from c_helpers import s3_values
from curation.concepts.errors import ConceptsConfigError
from curation.concepts.settings import ConceptsSettings
from curation.profile.sentinels import Sentinel

ROOT = Path(".")  # the working directory: a temporary one (`temp_cwd`), never the checkout (T-012e)
pytestmark = pytest.mark.usefixtures("temp_cwd")


def load(**overrides: Any) -> ConceptsSettings:
    return ConceptsSettings.from_values(s3_values(ROOT, **overrides))


def test_the_test_profile_loads_and_exposes_every_value() -> None:
    s = load()
    assert (s.top_k, s.pooling, s.queries) == (3, "mean", ("name", "name_and_description"))
    assert (s.query_text.keyword_join, s.query_text.description_join, s.query_text.lowercase) == (
        ", ",
        ". ",
        True,
    )
    assert (s.mad_scale, s.concept_block, s.host_memory_gb) == (1.4826, None, 1.0)
    assert (s.run.compute, s.run.cpu_processes, s.run.score_block) == ("cpu", 2, 4)
    assert (s.run.shard_timeout_s, s.run.worker_stop_s) == (60.0, 10.0)
    assert (s.health.coherence_rank_fraction, s.health.min_coherence) == (0.5, 0.5)
    assert s.text.model_id == "siglip2-so400m-text" and s.main.model_id == "siglip2-so400m"
    assert s.models() == (s.text,) and s.resume is True


@pytest.mark.parametrize(
    ("dotted", "value", "attr", "expected"),
    [
        ("concepts.top_k", 7, "top_k", 7),
        ("embedding.query_pooling", "max", "pooling", "max"),
        ("embedding.concept_queries", ["name_and_description"], "queries", ("name_and_description",)),
        ("concepts.stats.mad_scale", 1.0, "mad_scale", 1.0),
        ("concepts.stats.concept_block", 16, "concept_block", 16),
        ("concepts.stats.host_memory_gb", 8.5, "host_memory_gb", 8.5),
        ("runtime.resume", False, "resume", False),
    ],
)
def test_a_non_default_value_is_accepted_and_reaches_the_settings(
    dotted: str, value: Any, attr: str, expected: Any
) -> None:
    assert getattr(load(**{dotted: value}), attr) == expected


def test_nested_non_default_values_reach_their_groups() -> None:
    s = load(
        **{
            "concepts.query_text.keyword_join": " / ",
            "concepts.query_text.description_join": " - ",
            "concepts.query_text.lowercase": False,
            "concepts.run.cpu_processes": 5,
            "concepts.run.score_block": 99,
            "concepts.run.shard_timeout_s": 7.5,
            "concepts.run.worker_stop_s": 3,
            "concepts.run.overlap": False,  # c_helpers: true
            "concepts.run.parent_threads": 7,  # c_helpers: 2
            "concepts.run.worker_start_timeout_s": 4.5,  # T-GPUSTART; c_helpers: 10
            "concepts.run.worker_exit_timeout_s": 6.5,  # T-GPUSTART; c_helpers: 10
            "concepts.health.coherence_rank_fraction": 0.25,
            "concepts.health.min_coherence": 1.0,
        }
    )
    assert (s.query_text.keyword_join, s.query_text.description_join, s.query_text.lowercase) == (
        " / ",
        " - ",
        False,
    )
    assert (s.run.cpu_processes, s.run.score_block, s.run.shard_timeout_s, s.run.worker_stop_s) == (
        5,
        99,
        7.5,
        3.0,
    )
    assert (s.run.overlap, s.run.parent_threads) == (False, 7)
    assert (s.run.worker_start_timeout_s, s.run.worker_exit_timeout_s) == (4.5, 6.5)
    assert (s.health.coherence_rank_fraction, s.health.min_coherence) == (0.25, 1.0)


def test_the_gpu_compute_choice_is_a_profile_value() -> None:
    assert load(**{"concepts.run.compute": "gpu"}).run.compute == "gpu"


@pytest.mark.parametrize(
    ("dotted", "value", "message"),
    [
        ("concepts.top_k", 0, "concepts.top_k"),
        ("concepts.top_k", True, "concepts.top_k"),
        ("concepts.top_k", 2.5, "concepts.top_k"),
        ("concepts.top_k", Sentinel("fit_from_gt"), "concepts.top_k"),
        ("concepts.text_model", "", "concepts.text_model"),
        ("concepts.text_model", "no-such-model", "not a key of models"),
        ("concepts.text_model", "siglip2-so400m", "S3 needs"),  # an image adapter is not a text tower
        ("concepts.query_text.keyword_join", "", "keyword_join"),
        ("concepts.query_text.description_join", 3, "description_join"),
        ("concepts.query_text.lowercase", "yes", "lowercase"),
        ("concepts.stats.mad_scale", 0, "mad_scale"),
        ("concepts.stats.mad_scale", float("nan"), "mad_scale"),
        ("concepts.stats.concept_block", 0, "concept_block"),
        ("concepts.stats.concept_block", "many", "concept_block"),
        ("concepts.stats.host_memory_gb", -1, "host_memory_gb"),
        ("concepts.stats.host_memory_gb", Sentinel("design_required"), "design_required"),
        ("concepts.run.compute", "tpu", "concepts.run.compute"),
        ("concepts.run.cpu_processes", 0, "cpu_processes"),
        ("concepts.run.score_block", 0, "score_block"),
        ("concepts.run.shard_timeout_s", 0, "shard_timeout_s"),
        ("concepts.run.worker_stop_s", "soon", "worker_stop_s"),
        # T-GPUSTART: zero, negative, bool and string of each new lifecycle key (a sentinel: the test below)
        *(
            (f"concepts.run.{key}", bad, f"concepts.run.{key}")
            for key in ("worker_start_timeout_s", "worker_exit_timeout_s")
            for bad in (0, -1, True, "soon")
        ),
        ("concepts.run.overlap", "yes", "concepts.run.overlap"),
        ("concepts.run.overlap", 1, "concepts.run.overlap"),
        ("concepts.run.parent_threads", 0, "concepts.run.parent_threads"),
        ("concepts.run.parent_threads", True, "concepts.run.parent_threads"),
        ("concepts.run.parent_threads", 1.5, "concepts.run.parent_threads"),
        ("concepts.health.coherence_rank_fraction", 0, "coherence_rank_fraction"),
        ("concepts.health.coherence_rank_fraction", 1.5, "coherence_rank_fraction"),
        ("concepts.health.min_coherence", -0.1, "min_coherence"),
        ("embedding.query_pooling", Sentinel("fit_from_gt"), "query_pooling"),
        ("embedding.query_pooling", "median", "query_pooling"),
        ("embedding.concept_queries", [], "concept_queries"),
        ("embedding.concept_queries", ["name", "name"], "concept_queries"),
        ("embedding.concept_queries", ["description_only"], "concept_queries"),
        ("runtime.resume", "yes", "runtime.resume"),
    ],
)
def test_a_bad_value_is_refused_with_its_dotted_key(dotted: str, value: Any, message: str) -> None:
    with pytest.raises(ConceptsConfigError, match=message):
        load(**{dotted: value})


@pytest.mark.parametrize("key", ["worker_start_timeout_s", "worker_exit_timeout_s"])
def test_an_unmeasured_worker_key_loads_and_is_refused_where_s3_builds_its_workers(key: str) -> None:
    # T-GPUSTART fix round 1 (R2-5): a mode without S3 builds these settings too, so only `run.bounds` refuses it
    run = load(**{f"concepts.run.{key}": Sentinel("deploy_required")}).run
    with pytest.raises(ConceptsConfigError, match=rf"concepts\.run\.{key}"):
        run.bounds(0.3)


@pytest.mark.parametrize(
    "block", ["concepts", "concepts.query_text", "concepts.stats", "concepts.run", "concepts.health"]
)
def test_a_missing_block_is_refused_not_defaulted(block: str) -> None:
    values = s3_values(ROOT)
    node: Any = values
    parts = block.split(".")
    for part in parts[:-1]:
        node = node[part]
    del node[parts[-1]]
    with pytest.raises(ConceptsConfigError, match=block.replace(".", r"\.")):
        ConceptsSettings.from_values(values)


@pytest.mark.parametrize(
    ("block", "key"),
    [
        ("concepts", "top_k"),
        ("concepts", "text_model"),
        ("concepts.stats", "mad_scale"),
        ("concepts.stats", "host_memory_gb"),
        ("concepts.run", "cpu_processes"),
        ("concepts.run", "score_block"),
        ("concepts.run", "overlap"),  # T-RESOPT-CONCEPTS: never defaulted
        ("concepts.run", "parent_threads"),
        ("concepts.run", "worker_start_timeout_s"),  # T-GPUSTART
        ("concepts.run", "worker_exit_timeout_s"),  # T-GPUSTART
        ("concepts.health", "min_coherence"),
        ("concepts.query_text", "lowercase"),
        ("embedding", "query_pooling"),
        ("embedding", "concept_queries"),
    ],
)
def test_a_missing_field_is_refused_with_its_key(block: str, key: str) -> None:
    values = s3_values(ROOT)
    node: Any = values
    for part in block.split("."):
        node = node[part]
    del node[key]
    with pytest.raises(ConceptsConfigError, match=f"{block}.{key}".replace(".", r"\.") + " is missing"):
        ConceptsSettings.from_values(values)


def test_fitted_health_values_may_stay_sentinels_and_are_then_none() -> None:
    s = load(
        **{
            "concepts.health.coherence_rank_fraction": Sentinel("fit_from_gt"),
            "concepts.health.min_coherence": Sentinel("fit_from_gt"),
        }
    )
    assert (s.health.coherence_rank_fraction, s.health.min_coherence) == (None, None)


def test_the_text_tower_must_share_the_checkpoint_and_the_width_of_the_main_model() -> None:
    values = s3_values(ROOT)
    values["models"]["siglip2-so400m-text"]["revision"] = "0" * 40
    with pytest.raises(ConceptsConfigError, match="same checkpoint"):
        ConceptsSettings.from_values(values)
    values = s3_values(ROOT)
    values["models"]["siglip2-so400m-text"]["output_dim"] = 32
    with pytest.raises(ConceptsConfigError, match="output_dim"):
        ConceptsSettings.from_values(values)


def test_a_text_tower_that_does_not_fit_the_vram_budget_is_refused_only_for_gpu() -> None:
    values = s3_values(ROOT, **{"concepts.run.compute": "gpu"})
    values["models"]["siglip2-so400m-text"]["vram_gb"] = 10_000.0
    with pytest.raises(ConceptsConfigError, match="vram_gb"):
        ConceptsSettings.from_values(values)
    values["concepts"]["run"]["compute"] = "cpu"
    assert ConceptsSettings.from_values(values).text.vram_gb == 10_000.0


def test_every_result_input_changes_a_view_and_no_resource_value_does() -> None:
    base = load()
    results = {
        "embedding.query_pooling": ("concepts_view", "max"),
        "concepts.query_text.keyword_join": ("concepts_view", " / "),
        "concepts.query_text.lowercase": ("concepts_view", False),
        "embedding.concept_queries": ("concepts_view", ["name"]),
        "concepts.top_k": ("scores_view", 5),
        "concepts.stats.mad_scale": ("scores_view", 1.0),
        "concepts.health.min_coherence": ("health_view", 0.75),
        "concepts.health.coherence_rank_fraction": ("health_view", 0.75),
    }
    for dotted, (view, value) in results.items():
        other = load(**{dotted: value})
        assert getattr(other, view)() != getattr(base, view)(), dotted
    # top_k is not an input of the concepts or their statistics; the health thresholds are not an input of the scores
    assert load(**{"concepts.top_k": 5}).concepts_view() == base.concepts_view()
    assert load(**{"concepts.health.min_coherence": 0.75}).scores_view() == base.scores_view()
    for dotted, value in (
        ("concepts.stats.concept_block", 2),
        ("concepts.stats.host_memory_gb", 3.0),
        ("concepts.run.cpu_processes", 1),
        ("concepts.run.score_block", 1),
        ("concepts.run.shard_timeout_s", 5),
        ("concepts.run.worker_stop_s", 5),
        ("concepts.run.compute", "gpu"),
        ("runtime.resume", False),
    ):
        other = load(**{dotted: value})
        assert other.health_view() == base.health_view(), dotted
