"""S3 scoring `runtime.adopt_stale_config` behaviour (T-ADOPTSTALE, decision 265): a listed `concept_scores` keeps committed
scoring shards when only `top_k` or `mad_scale` changed, redoes (never keeps) them when a global stage's attempt moved,
refuses a corpus that holds a shard of another identity, and an unlisted run is unchanged. Labelled doubles of the model
interface and thread workers; no GPU."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from threading import Lock
from typing import Any

import pytest

from c_helpers import Project, ThreadLauncher, build_project, factory_for, idle_probe
from curation.concepts import ConceptsStale, open_chain, run_concepts
from curation.concepts import compute as compute_mod
from curation.concepts import plan as plan_mod
from curation.concepts.adopt import hash_parts
from curation.concepts.tables import STAGE_CONCEPTS, STAGE_SCORES, STAGE_STATS, STAGE_TEXT
from curation.storage.adopt import AdoptRefused
from gp_doubles import FaultPlan

ADOPT = "runtime.adopt_stale_config"
LISTED: dict[str, Any] = {ADOPT: ["concept_scores"]}


@pytest.fixture
def proj(root: Path) -> Iterator[Project]:
    project = build_project(root)
    try:
        yield project
    finally:
        project.store.close()


def run(p: Project, launcher: ThreadLauncher | None = None, **overrides: Any) -> Any:
    return run_concepts(
        p.store,
        p.settings(**overrides),
        run_id="run-s3",
        adapter_factory=factory_for(FaultPlan(str(p.log_dir)), None, None),
        backend_name="numpy",
        launcher=launcher if launcher is not None else ThreadLauncher(),
        probe=idle_probe(),
        sleep=lambda s: None,
    )


def score_states(p: Project, **overrides: Any) -> dict[str, Any]:
    chain = open_chain(p.store, p.settings(**overrides), "main")
    return {s.shard: s for s in chain.scores}


@pytest.mark.parametrize("key", ["concepts.top_k", "concepts.stats.mad_scale"])
def test_a_top_k_or_mad_scale_change_keeps_the_scoring_shards_and_the_readers_accept_them(
    proj: Project, key: str
) -> None:
    base_value = (
        proj.settings().top_k if key.endswith("top_k") else proj.settings().mad_scale
    )  # profile base: 3 and 1.4826
    run(proj)
    before = score_states(proj)
    assert len(before) >= 2 and all(s.hash_parts is not None for s in before.values())
    new = {key: base_value + 1 if key.endswith("top_k") else base_value * 2.0, **LISTED}
    launcher = ThreadLauncher()
    report = run(proj, launcher, **new)
    rep = report.sources["main"]
    assert rep.done_before == [STAGE_TEXT, STAGE_CONCEPTS, STAGE_STATS, STAGE_SCORES] and rep.ran == [
        "concept_health"
    ]
    assert rep.adopted == {
        STAGE_SCORES: {"current": 0, "kept_stale": len(before), "no_parts": 0, "redo": 0, "ran_new": 0}
    }
    assert launcher.started == []  # nothing was recomputed: the scoring shards were kept
    assert (
        score_states(proj, **new) == before
    )  # the reader accepts the kept shards, with their old attempts and hashes
    with pytest.raises(ConceptsStale):  # the same profile unlisted is refused by the reader, as today
        open_chain(proj.store, proj.settings(**{key: new[key]}), "main")


def test_an_unlisted_or_empty_list_redoes_the_scoring_shards_and_reports_no_adoption(proj: Project) -> None:
    run(proj)
    listings: tuple[list[str] | None, ...] = (None, [])
    for listing in listings:
        extra: dict[str, Any] = {"concepts.top_k": 2 if listing is None else 4}  # the profile base is 3
        if listing is not None:
            extra[ADOPT] = listing
        rep = run(proj, **extra).sources["main"]
        assert rep.ran == [STAGE_SCORES, "concept_health"] and rep.adopted == {}


def test_a_listed_change_of_a_global_stage_redoes_the_scoring_shards_and_does_not_refuse(
    proj: Project,
) -> None:
    """`pooling` moves the global statistics: every scoring digest changes, so nothing is kept and nothing is refused."""
    run(proj)
    rep = run(proj, **{"embedding.query_pooling": "max", **LISTED}).sources["main"]
    assert STAGE_SCORES in rep.ran
    counts = rep.adopted[STAGE_SCORES]
    assert counts["kept_stale"] == 0 and counts["ran_new"] == counts["redo"] > 0


def test_a_code_version_change_redoes_every_stage_and_keeps_no_scoring_shard(
    proj: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    run(proj)
    monkeypatch.setattr(plan_mod, "CODE_VERSION", "concepts.v0-test")
    rep = run(proj, **LISTED).sources["main"]
    assert (
        rep.ran[:3] == [STAGE_TEXT, STAGE_CONCEPTS, STAGE_STATS]
        and rep.adopted[STAGE_SCORES]["kept_stale"] == 0
    )


def test_a_v1_scoring_state_is_redone_without_a_refusal(
    proj: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(compute_mod, "hash_parts", lambda s: None)  # a state written before storage_state.v2
    run(proj)
    monkeypatch.undo()
    before = score_states(proj)
    assert all(s.hash_parts is None for s in before.values())
    rep = run(proj, **{"concepts.top_k": 2, **LISTED}).sources["main"]
    counts = rep.adopted[STAGE_SCORES]
    assert counts["no_parts"] == len(before) and counts["kept_stale"] == 0 and STAGE_SCORES in rep.ran


def test_one_scoring_shard_of_another_identity_refuses_the_stage_and_keeps_nothing(
    proj: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The digests of the shards still match (no global stage moved), one shard was made under another model identity: the
    pre-flight refuses before any scoring write, so the config-stale shard is not kept either."""
    calls: list[int] = []
    lock = Lock()

    def one_foreign(s: Any) -> dict[str, str]:
        with lock:
            calls.append(1)
            n = len(calls)
        parts = hash_parts(s)
        if n == 2:
            parts["model.main"] = "sha256:" + "0" * 64
        return parts

    monkeypatch.setattr(compute_mod, "hash_parts", one_foreign)
    run(proj)
    monkeypatch.undo()
    before = score_states(proj)
    assert len(before) >= 2 and len(calls) == len(before)
    launcher = ThreadLauncher()
    with pytest.raises(
        AdoptRefused, match=r"1 committed shard\(s\).*model identity or revision changed: main"
    ):
        run(proj, launcher, **{"concepts.top_k": 2, **LISTED})
    assert launcher.started == []
    assert score_states(proj) == before  # the unlisted settings still read the untouched shards
