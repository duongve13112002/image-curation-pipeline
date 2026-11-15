"""Synthetic sealed pair-review round trip; no agent process is started."""

import hashlib
from datetime import UTC, datetime

import pyarrow as pa
import pytest
from s8_helpers import jpeg, set_in, values
from test_rvw_keyword_judge import keyword_agents, provider

from curation.fit.pairs import ImageTruth, concept_key_of, router_pairs
from curation.ground_truth.concept_pairs import PAIR_VERSION
from curation.ground_truth.concept_review import (
    PAIR_BATCH_FILE,
    export_pairs,
    import_pairs,
    read_concept_labels,
    sealed_questions,
)
from curation.ground_truth.errors import SilverError
from curation.ground_truth.judgment_seal import binding_of, make_seal, seal_key
from curation.ground_truth.keyword_judge import JUDGMENT_SCHEMA, agent_key, judge_identity, judgment_rows
from curation.ground_truth.silver_review import _put
from curation.review.export import _put_table, numbered, read_parquet
from curation.review.settings import ReviewSettings
from stage_helpers import open_store

# decision 190: a family is only what the map says; each test judge model is mapped to itself
OWN_FAMILIES = {f"model-{who}": f"model-{who}" for who in "ABCD"}


def test_blind_export_sealed_import_and_resume(root):
    store = open_store(root)
    data = jpeg()
    content = "sha256:" + hashlib.sha256(data).hexdigest()
    row = {
        "version": PAIR_VERSION,
        "content_id": content,
        "source_id": "s",
        "relative_path": "a.jpg",
        "concept_key": concept_key_of(["cat"], None, 0),
        "keywords": ["cat"],
        "split": "dev",
        "role": "candidate",
    }
    review = ReviewSettings.from_values(set_in(values(), "review.batch_size", 2))
    written = export_pairs(store, review, "noise", [row], 7, lambda *_: data)
    assert len(written) == 1
    assert export_pairs(store, review, "noise", [row], 7, lambda *_: data) == []
    batch = read_parquet(store, numbered(store, "review/noise", PAIR_BATCH_FILE)[1])
    first = batch.to_pylist()[0]
    questions = sealed_questions(batch.to_pylist())
    binding = binding_of("noise", "1", first["sheet_file"], first["sheet_sha256"], questions)
    agents = keyword_agents(root, {name: provider(name, "ok", root / "log") for name in ("A", "B")})
    for agent in agents.providers:
        answer = {
            "batch_id": "1",
            "binding": binding,
            "judgments": [{"sheet_index": 1, "answers": [{"keyword_index": 0, "value": "visible"}]}],
        }
        rows = judgment_rows(
            answer,
            batch,
            agent,
            prompt_id="p",
            prompt_hash="h",
            judged_at=datetime(2026, 1, 1, tzinfo=UTC),
            family=agent.model,
            binding=binding,
        )
        key = f"review/noise/concept-pair-verdicts-1-{agent_key(agent.agent)}.parquet"
        table = pa.Table.from_pylist(rows, schema=JUDGMENT_SCHEMA)
        seal = make_seal(
            run_id="noise",
            batch_id="1",
            sheet_file=first["sheet_file"],
            sheet_sha256=first["sheet_sha256"],
            questions=questions,
            judge=judge_identity(rows[0]),
            prompt_hash="h",
            answer=answer,
            rows=table.to_pylist(),
        )
        _put(store, seal_key(key), seal)
        _put_table(store, key, table)
    report = import_pairs(store, "noise", OWN_FAMILIES, 2)
    assert report["by_role"] == {"candidate": {"visible": 1}}
    verdicts, _ = read_concept_labels(store, "noise")
    assert verdicts[0]["value"] is True
    concepts = [
        {"concept_ordinal": 0, "folder": "dogs", "keywords": ["dog"]},
        {"concept_ordinal": 1, "folder": "cats", "keywords": ["cat"]},
    ]
    score = {
        "content_id": content,
        "own_concept_ids": [0],
        "own_rank": [1],
        "own_z": [3.0],
        "own_margin": [0.2],
        "proto_cos_own": [None],
        "topk_concept_ids": [0, 1],
        "topk_scores": [0.9, 0.5],
        "topk_z": [3.0, 1.0],
    }
    pairs, _ = router_pairs(
        "s",
        {content: ImageTruth("dev", "dogs", frozenset({"dog"}), frozenset())},
        concepts,
        [score],
        [],
        features=["rank_fraction", "z", "margin", "proto_cos", "is_own"],
        keyword_features=["rank_fraction", "z", "is_own"],
        top_k=2,
        n_keyword_texts=2,
        concept_verdicts={(v["content_id"], v["concept_key"]): v["value"] for v in verdicts},
    )
    assert [(pair.role, pair.label) for pair in pairs] == [("own", True), ("candidate", True)]
    with pytest.raises(SilverError):
        export_pairs(store, review, "noise", [{**row, "role": "control_negative"}], 7, lambda *_: data)
    store.close("run-1")


def test_export_resumes_after_interrupted_second_batch(root):
    store = open_store(root)
    images = {"a.jpg": jpeg() + b"a", "b.jpg": jpeg() + b"b"}
    rows = [
        {
            "version": PAIR_VERSION,
            "content_id": "sha256:" + hashlib.sha256(data).hexdigest(),
            "source_id": "s",
            "relative_path": path,
            "concept_key": concept_key_of(["cat"], None, 0),
            "keywords": ["cat"],
            "split": "dev",
            "role": "candidate",
        }
        for path, data in images.items()
    ]
    settings = ReviewSettings.from_values(set_in(values(), "review.batch_size", 1))
    calls = 0

    def interrupted(_source, path):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("interrupted")
        return images[path]

    with pytest.raises(OSError, match="interrupted"):
        export_pairs(store, settings, "noise", rows, 7, interrupted)
    assert len(numbered(store, "review/noise", PAIR_BATCH_FILE)) == 1
    assert len(export_pairs(store, settings, "noise", rows, 7, lambda _, path: images[path])) == 1
    assert len(numbered(store, "review/noise", PAIR_BATCH_FILE)) == 2
    store.close("run-1")


@pytest.mark.parametrize("fault", ["missing", "truncated", "wrong_run", "wrong_membership", "wrong_question"])
def test_import_refuses_malformed_seal(root, fault):
    store = open_store(root)
    data = jpeg()
    row = {
        "version": PAIR_VERSION,
        "content_id": "sha256:" + hashlib.sha256(data).hexdigest(),
        "source_id": "s",
        "relative_path": "a.jpg",
        "concept_key": concept_key_of(["cat"], None, 0),
        "keywords": ["cat"],
        "split": "dev",
        "role": "candidate",
    }
    settings = ReviewSettings.from_values(set_in(values(), "review.batch_size", 2))
    export_pairs(store, settings, "noise", [row], 7, lambda *_: data)
    batch = read_parquet(store, numbered(store, "review/noise", PAIR_BATCH_FILE)[1])
    item = batch.to_pylist()[0]
    questions = sealed_questions([item])
    binding = binding_of("noise", "1", item["sheet_file"], item["sheet_sha256"], questions)
    agent = keyword_agents(root, {"A": provider("A", "ok", root / "log")}).providers[0]
    answer = {
        "batch_id": "1",
        "binding": binding,
        "judgments": [{"sheet_index": 1, "answers": [{"keyword_index": 0, "value": "visible"}]}],
    }
    rows = judgment_rows(
        answer,
        batch,
        agent,
        prompt_id="p",
        prompt_hash="h",
        judged_at=datetime(2026, 1, 1, tzinfo=UTC),
        family=agent.model,
        binding=binding,
    )
    key = f"review/noise/concept-pair-verdicts-1-{agent_key(agent.agent)}.parquet"
    table = pa.Table.from_pylist(rows, schema=JUDGMENT_SCHEMA)
    seal_questions = questions
    if fault == "wrong_membership":
        seal_questions = sealed_questions(
            [{**item, "members": [{**item["members"][0], "role": "control_negative"}]}]
        )
    elif fault == "wrong_question":
        seal_questions = sealed_questions([{**item, "keywords": ["dog"]}])
    seal = make_seal(
        run_id="other" if fault == "wrong_run" else "noise",
        batch_id="1",
        sheet_file=item["sheet_file"],
        sheet_sha256=item["sheet_sha256"],
        questions=seal_questions,
        judge=judge_identity(rows[0]),
        prompt_hash="h",
        answer=answer,
        rows=table.to_pylist(),
    )
    if fault != "missing":
        _put(store, seal_key(key), seal[:12] if fault == "truncated" else seal)
    _put_table(store, key, table)
    with pytest.raises(SilverError):
        import_pairs(store, "noise", OWN_FAMILIES, 2)
    store.close("run-1")


@pytest.mark.parametrize("judge_count", [0, 1, 2])
def test_import_requires_a_judgment_and_counts_distinct_families(root, judge_count):
    store = open_store(root)
    data = jpeg()
    row = {
        "version": PAIR_VERSION,
        "content_id": "sha256:" + hashlib.sha256(data).hexdigest(),
        "source_id": "s",
        "relative_path": "a.jpg",
        "concept_key": concept_key_of(["cat"], None, 0),
        "keywords": ["cat"],
        "split": "dev",
        "role": "candidate",
    }
    settings = ReviewSettings.from_values(set_in(values(), "review.batch_size", 2))
    export_pairs(store, settings, "noise", [row], 7, lambda *_: data)
    batch = read_parquet(store, numbered(store, "review/noise", PAIR_BATCH_FILE)[1])
    item = batch.to_pylist()[0]
    questions = sealed_questions([item])
    binding = binding_of("noise", "1", item["sheet_file"], item["sheet_sha256"], questions)
    agents = keyword_agents(root, {name: provider(name, "ok", root / "log") for name in ("A", "B")})
    families = {agent.model: "shared-family" for agent in agents.providers}
    for agent in agents.providers[:judge_count]:
        answer = {
            "batch_id": "1",
            "binding": binding,
            "judgments": [{"sheet_index": 1, "answers": [{"keyword_index": 0, "value": "visible"}]}],
        }
        rows = judgment_rows(
            answer,
            batch,
            agent,
            prompt_id="p",
            prompt_hash="h",
            judged_at=datetime(2026, 1, 1, tzinfo=UTC),
            family="shared-family",
            binding=binding,
        )
        key = f"review/noise/concept-pair-verdicts-1-{agent_key(agent.agent)}.parquet"
        table = pa.Table.from_pylist(rows, schema=JUDGMENT_SCHEMA)
        seal = make_seal(
            run_id="noise",
            batch_id="1",
            sheet_file=item["sheet_file"],
            sheet_sha256=item["sheet_sha256"],
            questions=questions,
            judge=judge_identity(rows[0]),
            prompt_hash="h",
            answer=answer,
            rows=table.to_pylist(),
        )
        _put(store, seal_key(key), seal)
        _put_table(store, key, table)
    if judge_count == 0:
        with pytest.raises(SilverError, match="no judgment file"):
            import_pairs(store, "noise", families, 2)
    else:
        record = import_pairs(store, "noise", families, 2)
        verdicts, persisted = read_concept_labels(store, "noise")
        assert verdicts[0]["value"] is None and verdicts[0]["reason"] == "not_judged"
        assert record["not_judged"] == persisted["not_judged"] == 1
    store.close("run-1")


@pytest.mark.parametrize("minimum", [0, 1, True])
def test_import_refuses_invalid_minimum_before_reading_store(minimum):
    with pytest.raises(SilverError, match="at least two"):
        import_pairs(None, "noise", {}, minimum)


def test_import_refuses_a_run_without_batches(root):
    store = open_store(root)
    with pytest.raises(SilverError, match="no exported batches"):
        import_pairs(store, "noise", OWN_FAMILIES, 2)
    store.close("run-1")
