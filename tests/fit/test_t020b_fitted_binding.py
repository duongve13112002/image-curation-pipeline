"""T-020b: values fitted on the main embedding's scores (`concepts.health.*`, `router.*`) name the model they were fitted
on, and a profile whose main model differs (key, repository or revision) is refused with both models named. Values
that do not depend on the embedding (technical cuts, dedup) carry no such binding."""

from __future__ import annotations

import json
from pathlib import Path

from test_fit_profile import EVIDENCE, load, local, refusal

from curation.profile import load_profile

REPO = Path(__file__).resolve().parents[2]
SIGLIP = load_profile(REPO / "configs/curation.dev.siglip.example.yaml", project_root=REPO)
ENTRY = SIGLIP.get("models.siglip2-so400m")
DEV_EMBEDDING = {"model": "siglip2-so400m", "repository": ENTRY["repository"], "revision": ENTRY["revision"]}

HEALTH = {"concepts.health.coherence_rank_fraction": 0.2, "concepts.health.min_coherence": 0.3}
KEYS = "[concepts.health.coherence_rank_fraction, concepts.health.min_coherence]"
BODY = (
    "concepts:\n  health: {coherence_rank_fraction: 0.2, min_coherence: 0.3}\n"
    f"fitted: {{origin: dev, evidence: [{EVIDENCE}], keys: {KEYS}}}\n"
)
QWEN = "embedding:\n  main_model: {chosen: qwen3-vl-embedding-2b}\nconcepts:\n  text_model: qwen3-vl-embedding-2b-text\n"
CLIPSTRAL = (
    "embedding:\n  main_model: {chosen: mistral-multimodal-embed-1b}\n"
    "concepts:\n  text_model: mistral-multimodal-embed-1b-text\n"
)


def record(project: Path, embedding: object, values: dict[str, object] | None = None) -> None:
    f = project / EVIDENCE
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("# evidence\n", encoding="utf-8")
    body = {"origin": "dev", "values": HEALTH if values is None else values, "embedding_model": embedding}
    (f.parent / "fit_result.json").write_text(json.dumps(body), encoding="utf-8")


# every test here declares its own `fitted` block, so it takes `unfitted` (a live file after real fits would add `records`)
def test_health_values_fitted_on_the_chosen_model_load(project: Path, unfitted: Path) -> None:
    record(project, DEV_EMBEDDING)
    values = load(project, local(unfitted, BODY, name="fitted.yaml"))
    assert values["concepts"]["health"] == {"coherence_rank_fraction": 0.2, "min_coherence": 0.3}


def test_a_profile_that_switches_the_main_model_is_refused_naming_both(project: Path, unfitted: Path) -> None:
    record(project, DEV_EMBEDDING)
    local(unfitted, BODY, name="fitted.yaml")
    text = refusal(project, local(unfitted, QWEN, parent="fitted.yaml", name="qwen.yaml"))
    assert f"were fitted on embedding model '{DEV_EMBEDDING['model']}'" in text
    assert "embedding.main_model.chosen is 'qwen3-vl-embedding-2b'" in text and "refit them" in text


def test_clipstral_refuses_siglip_fitted_values(project: Path, unfitted: Path) -> None:
    record(project, DEV_EMBEDDING)
    local(unfitted, BODY, name="fitted.yaml")
    text = refusal(project, local(unfitted, CLIPSTRAL, parent="fitted.yaml", name="clipstral.yaml"))
    assert f"were fitted on embedding model '{DEV_EMBEDDING['model']}'" in text
    assert "embedding.main_model.chosen is 'mistral-multimodal-embed-1b'" in text and "refit them" in text


def test_another_revision_of_the_same_model_is_refused(project: Path, unfitted: Path) -> None:
    record(project, {**DEV_EMBEDDING, "revision": "0" * 40})
    text = refusal(project, local(unfitted, BODY, name="fitted.yaml"))
    assert "were fitted on embedding model" in text and "0" * 40 in text


def test_a_record_that_names_no_embedding_model_is_refused(project: Path, unfitted: Path) -> None:
    for bad in (None, {"model": "siglip2-so400m"}, "siglip2-so400m"):
        record(project, bad)
        assert "names no embedding model they were fitted on" in refusal(
            project, local(unfitted, BODY, name="fitted.yaml")
        )


def test_values_independent_of_the_embedding_need_no_binding(project: Path, unfitted: Path) -> None:
    record(project, None, values={"filters.min_side.flag_below": 200})
    body = (
        "filters:\n  min_side: {flag_below: 200}\n"
        f"fitted: {{origin: dev, evidence: [{EVIDENCE}], keys: [filters.min_side.flag_below]}}\n"
    )
    local(unfitted, body, name="fitted.yaml")
    switched = load(project, local(unfitted, QWEN, parent="fitted.yaml", name="qwen.yaml"))
    # the switch loads: no embedding-bound value is inherited
    assert switched["filters"]["min_side"]["flag_below"] == 200
    assert switched["embedding"]["main_model"]["chosen"] == "qwen3-vl-embedding-2b"
