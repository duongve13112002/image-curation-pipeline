"""T-FAM190 (decisions 190 and 235, R-007): the family guards recompute the family from the recorded model id through the map.

An id with no entry is its own family and warns once; a stored family that conflicts is a provenance conflict and is refused.
The label tables below are TEST DOUBLES (plain rows shaped like the committed tables): they prove the guards' logic, not a
judge's or a scorer's behaviour."""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from curation.ground_truth.errors import SameFamilyError, SilverError
from curation.ground_truth.keyword_agent_labels import (
    KeywordLabels,
    keyword_for_scorer,
    keyword_labels_for_scorer,
    keyword_labels_of_families,
)
from curation.ground_truth.silver import SilverTables, family_of, recorded_family, silver_for_scorer
from curation.ground_truth.silver_agent_labels import AgentLabels, agent_for_scorer
from curation.profile import families as profile_families

HAIKU, SONNET, CODEX = "claude-haiku-5-5", "claude-sonnet-5-5", "gpt-6.1-sol"
FAMILIES = {HAIKU: "claude", SONNET: "claude", CODEX: "codex", "Qwen3.5-4B": "qwen"}
LOGGER = "curation.profile.families"


@pytest.fixture(autouse=True)
def fresh_warnings() -> Iterator[None]:
    profile_families.reset_warned()
    yield
    profile_families.reset_warned()


def judge(model: str, family: str | None, value: str = "visible") -> dict[str, Any]:
    return {
        "agent": f"agent-{model}",
        "model": model,
        "family": family,
        "value": value,
        "effort": "low",
        "prompt_id": "prompt",
        "prompt_hash": "hash",
    }


def kw_row(*judges: dict[str, Any]) -> dict[str, Any]:
    return {
        "source_id": "s",
        "relative_path": "a/1.jpg",
        "keyword": "dog",
        "value": "visible",
        "judges": list(judges),
    }


def keyword_labels(*rows: dict[str, Any], excluded: list[dict[str, Any]] | None = None) -> KeywordLabels:
    provenance = {"batch_id": "batch", "sheet_index": 0, "sheet_file": "sheet", "schema_id": "schema"}
    return KeywordLabels(
        "run-1", list(rows), [{**provenance, **r} for r in excluded or []], {"min_judges": 1}
    )


def agent_labels(*rows: dict[str, Any]) -> AgentLabels:
    return AgentLabels("run-1", list(rows), [], {})


def silver_tables(model_id: str) -> SilverTables:
    return SilverTables("run-1", [{"model_id": model_id, "provider": "anthropic"}], [], {})


def warned_ids(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [str(r.args[0]) for r in caplog.records if r.name == LOGGER and r.levelno == logging.WARNING]  # type: ignore[index]


# ---- a different Claude id judging is refused for a Claude scorer, at every caller -------------------------------------


def test_a_family_map_that_joins_two_claude_ids_refuses_the_clash() -> None:
    """The non-default override: the map names `claude` for both ids, so a Sonnet label never reaches a Haiku scorer."""
    with pytest.raises(SameFamilyError, match="claude"):
        silver_for_scorer(silver_tables(SONNET), [HAIKU], FAMILIES)
    with pytest.raises(SameFamilyError, match="claude"):
        agent_for_scorer(agent_labels(kw_row(judge(SONNET, "claude"))), [HAIKU], FAMILIES)
    with pytest.raises(SameFamilyError, match="claude"):
        keyword_for_scorer(keyword_labels(kw_row(judge(SONNET, "claude"))), [HAIKU], FAMILIES)
    with pytest.raises(SameFamilyError, match="no keyword label"):
        keyword_labels_for_scorer(keyword_labels(kw_row(judge(SONNET, "claude"))), HAIKU, FAMILIES)
    rows = [kw_row(judge(CODEX, "codex"))]
    assert agent_for_scorer(agent_labels(*rows), [HAIKU], FAMILIES) == rows  # another family passes
    assert keyword_for_scorer(keyword_labels(*rows), [HAIKU], FAMILIES) == rows
    assert silver_for_scorer(silver_tables("Qwen3.5-4B"), [HAIKU], FAMILIES)


def test_labels_stored_under_an_empty_map_are_compared_by_the_recomputed_family() -> None:
    """A Sonnet label stored its own id as family (`{}` at judging time); once the map names `claude` the guards ignore the
    stored column, refuse it for Haiku and still accept it for a scorer of another family."""
    legacy = judge(SONNET, SONNET)
    with pytest.raises(SameFamilyError):
        agent_for_scorer(agent_labels(kw_row(legacy)), [HAIKU], FAMILIES)
    with pytest.raises(SameFamilyError):
        keyword_for_scorer(keyword_labels(kw_row(legacy)), [HAIKU], FAMILIES)
    with pytest.raises(SameFamilyError, match="no keyword label"):
        keyword_labels_for_scorer(keyword_labels(kw_row(legacy)), HAIKU, FAMILIES)
    rows = [kw_row(legacy)]
    assert agent_for_scorer(agent_labels(*rows), [CODEX], FAMILIES) == rows
    assert keyword_for_scorer(keyword_labels(*rows), [CODEX], FAMILIES) == rows
    assert keyword_labels_of_families(keyword_labels(*rows), ["claude"], FAMILIES)[0]["judges"] == [legacy]


# ---- a model id with no entry is its own family and warns once (decision 235) ------------------------------------------


def test_an_unmapped_id_passes_as_its_own_family_with_one_warning(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING, logger=LOGGER)
    labels = [kw_row(judge(SONNET, SONNET))]
    assert silver_for_scorer(silver_tables(SONNET), [HAIKU], {}) == silver_tables(SONNET).labels
    assert agent_for_scorer(agent_labels(*labels), [HAIKU], {}) == labels
    assert keyword_for_scorer(keyword_labels(*labels), [HAIKU], {}) == labels
    assert keyword_labels_for_scorer(keyword_labels(*labels), HAIKU, {}) == labels
    assert sorted(warned_ids(caplog)) == sorted([HAIKU, SONNET])  # each id once, however many guards met it
    assert all(SONNET in r.getMessage() or HAIKU in r.getMessage() for r in caplog.records)


def test_the_same_unmapped_id_on_both_sides_still_clashes_as_its_own_family() -> None:
    with pytest.raises(SameFamilyError):
        silver_for_scorer(silver_tables("x-1"), ["x-1"], {})
    with pytest.raises(SameFamilyError):
        keyword_for_scorer(keyword_labels(kw_row(judge("x-1", "x-1"))), ["x-1"], {})


def test_an_empty_family_name_is_an_unmapped_id(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.WARNING, logger=LOGGER)
    assert family_of(HAIKU, {HAIKU: ""}) == HAIKU
    assert warned_ids(caplog) == [HAIKU]


# ---- a stored family that conflicts is a provenance conflict, refused naming both --------------------------------------


def test_a_stored_family_that_conflicts_with_the_map_is_refused() -> None:
    stale = judge(CODEX, "an-old-name")  # neither the recomputed `codex` nor the model id itself
    calls: list[Callable[[], object]] = [
        lambda: agent_for_scorer(agent_labels(kw_row(stale)), [HAIKU], FAMILIES),
        lambda: keyword_for_scorer(keyword_labels(kw_row(stale)), [HAIKU], FAMILIES),
        lambda: keyword_labels_for_scorer(keyword_labels(kw_row(stale)), HAIKU, FAMILIES),
        lambda: keyword_labels_of_families(keyword_labels(kw_row(stale)), ["codex"], FAMILIES),
    ]
    for call in calls:
        with pytest.raises(SilverError, match="an-old-name") as excinfo:
            call()
        assert not isinstance(excinfo.value, SameFamilyError)  # a stale record, not a same-family finding
        assert "'codex'" in str(excinfo.value)
    with pytest.raises(SilverError, match="recorded with family None"):  # a missing stored family
        agent_for_scorer(agent_labels(kw_row(judge(CODEX, None))), [HAIKU], FAMILIES)
    # a stored family that equals the scorer's but not the map's is a conflict, not a clash
    with pytest.raises(SilverError, match="recorded with family 'claude'"):
        keyword_for_scorer(keyword_labels(kw_row(judge(CODEX, "claude"))), [HAIKU], FAMILIES)


def test_the_scorer_selection_keeps_only_judges_of_other_families() -> None:
    codex_yes = kw_row(judge(CODEX, "codex"), judge(SONNET, "claude", "not_visible"))
    claude_only = kw_row(judge(SONNET, "claude"))
    excluded = {
        "source_id": "s",
        "relative_path": "b/2.jpg",
        "keyword": "cat",
        "reason": "judges_disagree",
        "answers": [judge(CODEX, "codex", "visible"), judge(SONNET, "claude", "not_visible")],
    }
    got = keyword_labels_for_scorer(
        keyword_labels(codex_yes, claude_only, excluded=[excluded]), HAIKU, FAMILIES
    )
    assert [r["relative_path"] for r in got] == ["a/1.jpg", "b/2.jpg"]  # the Claude-only row is gone
    assert all(
        {j["family"] for j in r["judges"]} == {"codex"} for r in got
    )  # no Claude judgment is left in a row
    assert got[1]["value"] == "visible"  # the excluded keyword is resolved from the Codex answer alone


def test_an_excluded_answer_stored_under_its_own_model_id_is_selected_by_the_recomputed_family() -> None:
    """Fix round 1 (review M2): a legacy excluded answer stores the model id as its family (`{}` at judging time). The excluded
    branch must select it by the family recomputed through the current map (`codex`), not by the stored column."""
    legacy_codex = judge(CODEX, CODEX, "visible")  # stored family = the model id itself
    excluded = {
        "source_id": "s",
        "relative_path": "c/3.jpg",
        "keyword": "bird",
        "reason": "judges_disagree",
        "answers": [legacy_codex, judge(SONNET, SONNET, "not_visible")],
    }
    labels = keyword_labels(excluded=[excluded])
    got = keyword_labels_for_scorer(labels, HAIKU, FAMILIES)
    assert [r["relative_path"] for r in got] == [
        "c/3.jpg"
    ]  # the Codex answer is kept, the Sonnet one is dropped
    assert got[0]["value"] == "visible" and got[0]["judges"] == [legacy_codex]
    assert keyword_labels_of_families(labels, ["codex"], FAMILIES)[0]["judges"] == [legacy_codex]
    assert keyword_labels_of_families(labels, ["claude"], FAMILIES)[0]["judges"][0]["model"] == SONNET


# ---- the lookup itself -------------------------------------------------------------------------------------------------


def test_families_accept_a_dotted_model_id() -> None:
    assert family_of("Qwen3.5-4B", FAMILIES) == "qwen"
    assert family_of(CODEX, FAMILIES) == "codex"


_IDS = st.text(alphabet="abcdefgh0123.-_", min_size=1, max_size=8)


@settings(
    derandomize=True, max_examples=60, deadline=None
)  # the derandomized `ci` profile of AGENTS.md section 7
@given(maps=st.dictionaries(_IDS, st.text(alphabet="xyz", min_size=1, max_size=3), max_size=5), model=_IDS)
def test_a_model_id_resolves_through_the_map_or_is_its_own_family(maps: dict[str, str], model: str) -> None:
    """Property: the family is the mapped name, else the id itself; a stored family is accepted only as one of those two."""
    profile_families.reset_warned()
    family = maps.get(model, model)
    assert family_of(model, maps) == family
    assert recorded_family(family, model, maps, "t") == family
    assert recorded_family(model, model, maps, "t") == family  # what a judge with no entry stored
    with pytest.raises(SilverError):
        recorded_family(family + "!" + model, model, maps, "t")  # a stored family that conflicts is refused
