"""S3 scoring hash components (T-ADOPTSTALE): the models are identity, the query, rule and scale keys are `config`, and the
stage hash itself is unchanged. The global concepts stages are not adoptable, so a query change is caught by the
scoring input digest instead (tested in the S3 adoption test)."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from c_helpers import s3_settings
from curation.concepts import plan
from curation.concepts.adopt import CONFIG_KEYS, MODEL_KEYS, STAGE, adoption_of, hash_parts
from curation.concepts.plan import stage_hash
from curation.concepts.settings import ConceptsSettings
from curation.concepts.tables import STAGE_SCORES
from curation.profile.adopt import ADOPTABLE_STAGES
from curation.storage.adopt import CONFIG, classify
from curation.storage.state import ShardState

VERSIONS = {"numpy": "1.0", "pyarrow": "2.0", "Pillow": "3.0"}


def _parts(s: ConceptsSettings) -> dict[str, str]:
    return hash_parts(s, VERSIONS)


def changed(a: ConceptsSettings, b: ConceptsSettings) -> set[str]:
    pa, pb = _parts(a), _parts(b)
    diff = {n for n in set(pa) | set(pb) if pa.get(n) != pb.get(n)}
    assert (stage_hash(a, STAGE_SCORES, VERSIONS) != stage_hash(b, STAGE_SCORES, VERSIONS)) == bool(diff)
    return diff


def test_the_stage_name_is_the_scoring_stage_and_is_listed() -> None:
    assert STAGE == STAGE_SCORES and STAGE in ADOPTABLE_STAGES


def test_the_declared_keys_are_exactly_the_view_keys(tmp_path: Path) -> None:
    view = set(s3_settings(tmp_path).scores_view())
    assert view == set(MODEL_KEYS) | set(CONFIG_KEYS)  # a new view key needs a decision here


@pytest.mark.parametrize(
    "change",
    [
        {"top_k": 7},
        {"mad_scale": 2.5},
        {"pooling": "max"},
        {"queries": ("name",)},
    ],
)
def test_query_and_scale_keys_are_config_only(tmp_path: Path, change: dict[str, object]) -> None:
    base = s3_settings(tmp_path)
    assert changed(base, dataclasses.replace(base, **change)) == {CONFIG}  # type: ignore[arg-type]


def test_query_text_and_rules_are_config_only(tmp_path: Path) -> None:
    base = s3_settings(tmp_path)
    qt = dataclasses.replace(base.query_text, lowercase=not base.query_text.lowercase)
    assert changed(base, dataclasses.replace(base, query_text=qt)) == {CONFIG}
    rules = dataclasses.replace(base.rules, csv_match=dataclasses.replace(base.rules.csv_match, trim=False))
    assert changed(base, dataclasses.replace(base, rules=rules)) == {CONFIG}


def test_a_concepts_v1_shard_is_refused_never_adopted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T-ROOTFREE (decision 307, R-031): `concepts.v2` drops the root concept and the root files from S3. A shard of the
    v1 code differs only in the `code` component, which is identity: listed for adoption, it is still recomputed."""
    assert plan.CODE_VERSION == "concepts.v2"
    base = s3_settings(tmp_path)
    listed = dataclasses.replace(
        base, gpu=dataclasses.replace(base.gpu, adopt_stale_config=("concept_scores",))
    )
    adoption = adoption_of(listed, VERSIONS)
    assert adoption is not None
    now = stage_hash(listed, STAGE_SCORES, VERSIONS)
    monkeypatch.setattr(plan, "CODE_VERSION", "concepts.v1")
    old = ShardState(
        STAGE,
        "x",
        stage_hash(listed, STAGE_SCORES, VERSIONS),
        "d",
        "a" * 32,
        "2026-01-01T00:00:00+00:00",
        (),
        hash_parts=tuple(sorted(_parts(listed).items())),
    )
    monkeypatch.undo()
    assert old.stage_hash != now
    result = classify(old, now, "d", adoption)
    assert result.kind == "identity_changed" and "stage code version changed" in result.detail


@pytest.mark.parametrize("which", ["main", "text"])
@pytest.mark.parametrize("field", ["revision", "repository", "precision"])
def test_a_model_change_is_one_model_component(tmp_path: Path, which: str, field: str) -> None:
    base = s3_settings(tmp_path)
    model = getattr(base, which)
    other = dataclasses.replace(
        base, **{which: dataclasses.replace(model, **{field: getattr(model, field) + "-x"})}
    )
    assert changed(base, other) == {f"model.{which}"}


def test_library_and_code_versions_are_identity(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    base = s3_settings(tmp_path)
    before = _parts(base)
    after = hash_parts(base, {**VERSIONS, "numpy": "9"})
    assert {n for n in before if before[n] != after[n]} == {"libraries"}
    monkeypatch.setattr(plan, "CODE_VERSION", "concepts.v999")
    assert {n for n in before if before[n] != _parts(base)[n]} == {"code"}


def test_adoption_is_none_unless_listed_and_decides_by_component(tmp_path: Path) -> None:
    base = s3_settings(tmp_path)
    assert adoption_of(base, VERSIONS) is None
    listed = dataclasses.replace(
        base, gpu=dataclasses.replace(base.gpu, adopt_stale_config=("concept_scores",))
    )
    assert listed.adopt_stale_config == ("concept_scores",)
    adoption = adoption_of(listed, VERSIONS)
    assert adoption is not None

    def state(of: ConceptsSettings) -> ShardState:
        return ShardState(
            STAGE,
            "x",
            stage_hash(of, STAGE_SCORES, VERSIONS),
            "d",
            "a" * 32,
            "2026-01-01T00:00:00+00:00",
            (),
            hash_parts=tuple(sorted(_parts(of).items())),
        )

    now = stage_hash(listed, STAGE_SCORES, VERSIONS)
    old = dataclasses.replace(base, top_k=base.top_k + 1)
    assert classify(state(old), now, "d", adoption).kind == "adopt"
    other_model = dataclasses.replace(
        base, main=dataclasses.replace(base.main, revision=base.main.revision + "-x")
    )
    result = classify(state(other_model), now, "d", adoption)
    assert result.kind == "identity_changed" and "model identity or revision changed: main" in result.detail
