"""The enumerated pair table is checked against active build identities."""

from pathlib import Path
from typing import Any, cast

import pytest
from hypothesis import given
from hypothesis import strategies as st

from curation.fit.pairs import concept_key_of
from curation.ground_truth.concept_pairs import (
    PAIR_VERSION,
    pair_table,
    questions_and_membership,
    resolve_concept,
    validate_pairs,
)
from curation.ground_truth.concept_review import sealed_questions, validate_membership
from curation.ground_truth.errors import SilverError
from curation.ground_truth.judgment_seal import binding_of, check_seal, make_seal


def example() -> tuple[dict[str, Any], dict[tuple[str, str], dict[str, Any]]]:
    row: dict[str, Any] = {
        "version": PAIR_VERSION,
        "content_id": "c",
        "source_id": "s",
        "relative_path": "a/b.jpg",
        "concept_key": concept_key_of(["cat"], None, 0),
        "keywords": ["cat"],
        "split": "dev",
        "role": "candidate",
    }
    active = {(row["content_id"], row["concept_key"]): {**row, "gold_label": False}}
    return row, active


def test_active_pair_and_writer() -> None:
    row, active = example()
    assert validate_pairs(pair_table([row]), active) == [row]


@pytest.mark.parametrize(
    "change",
    ["duplicate", "unknown", "keywords", "positive", "version", "split", "role", "source", "path", "content"],
)
def test_invalid_pairs_are_refused(change: str) -> None:
    row, active = example()
    rows = [row]
    if change == "duplicate":
        rows.append(row)
    elif change == "unknown":
        active = {}
    elif change == "keywords":
        row["keywords"] = ["dog"]
    elif change == "positive":
        active[(row["content_id"], row["concept_key"])]["gold_label"] = True
    elif change == "split":
        row["split"] = "test"
    elif change == "role":
        row["role"] = "unknown"
    elif change == "source":
        row["source_id"] = "other"
    elif change == "path":
        row["relative_path"] = "other.jpg"
    elif change == "content":
        row["content_id"] = "other"
    else:
        row["version"] = "other"
    with pytest.raises(SilverError):
        validate_pairs(pair_table(rows), active)


@pytest.mark.parametrize(
    "fault",
    [
        "wrong_schema",
        "empty",
        "null",
        "empty_id",
        "empty_keywords",
        "empty_word",
        "bad_key",
        "bad_occurrence",
    ],
)
def test_pair_schema_and_identity_guards(fault: str) -> None:
    import json

    import pyarrow as pa

    row, active = example()
    if fault == "wrong_schema":
        table = pa.table({"x": [1]})
    elif fault == "empty":
        table = pair_table([])
    else:
        if fault == "null":
            row["source_id"] = None
        elif fault == "empty_id":
            row["source_id"] = ""
        elif fault == "empty_keywords":
            row["keywords"] = []
        elif fault == "empty_word":
            row["keywords"] = [""]
        elif fault == "bad_key":
            row["concept_key"] = "not-json"
        else:
            row["concept_key"] = json.dumps({"keywords": ["cat"], "keyword_index": None, "occurrence": -1})
        table = pair_table([row])
    with pytest.raises(SilverError):
        validate_pairs(table, active)


def test_resolver_refuses_unknown_value() -> None:
    with pytest.raises(SilverError, match="invalid judge value"):
        resolve_concept([["visible", "unknown"]])


@given(st.lists(st.text(min_size=1), min_size=1, max_size=4), st.integers(min_value=0, max_value=100))
def test_pair_key_round_trip(words: list[str], occurrence: int) -> None:
    row, _ = example()
    row["keywords"] = words
    row["concept_key"] = concept_key_of(words, None, occurrence)
    active = {(row["content_id"], row["concept_key"]): {**row, "gold_label": False}}
    assert validate_pairs(pair_table([row]), active) == [row]


@given(st.lists(st.sampled_from(["visible", "not_visible", "unsure"]), min_size=1, max_size=8))
def test_concept_consensus_requires_every_keyword_to_agree(values: list[str]) -> None:
    result, reason = resolve_concept([[value, value] for value in values])
    if "unsure" in values:
        assert (result, reason) == (None, "unsure")
    elif len(set(values)) > 1:
        assert (result, reason) == (None, "mixed")
    else:
        assert (result, reason) == (values[0] == "visible", None)


def test_missing_and_disagreeing_judges_are_excluded() -> None:
    assert resolve_concept([["visible"]]) == (None, "not_judged")
    assert resolve_concept([["visible", "not_visible"]]) == (None, "judges_disagree")


def test_shared_and_repeated_keywords_keep_pair_positions_without_order_leak() -> None:
    row, _ = example()
    second = {
        **row,
        "concept_key": concept_key_of(["cat", "cat", "dog"], None, 0),
        "keywords": ["cat", "cat", "dog"],
        "role": "control_negative",
    }
    result = questions_and_membership([row, second], 7)
    assert result == questions_and_membership([second, row], 7)
    item = result[0]
    assert set(item["keywords"]) == {"cat", "dog"}
    members = {member["concept_key"]: member for member in item["members"]}
    positions = members[second["concept_key"]]["positions"]
    assert [item["keywords"][index] for index in positions] == second["keywords"]
    with pytest.raises(SilverError, match="seed"):
        questions_and_membership([row], -1)


def test_membership_must_cover_questions_and_match_ordered_concept_key() -> None:
    row: dict[str, Any] = {
        "sheet_index": 1,
        "batch_id": "1",
        "keyword_run_id": "r",
        "content_id": "c",
        "keywords": ["cat", "dog"],
        "members": [
            {"concept_key": concept_key_of(["cat", "dog"], None, 0), "role": "candidate", "positions": [0, 1]}
        ],
    }
    validate_membership([row], 1, "r")
    for positions in ([1, 0], [0], [0, 2]):
        invalid = {**row, "members": [{**row["members"][0], "positions": positions}]}
        with pytest.raises(SilverError):
            validate_membership([invalid], 1, "r")


@pytest.mark.parametrize(
    "fault",
    [
        "index",
        "batch",
        "run",
        "empty_words",
        "duplicate_words",
        "empty_members",
        "role",
        "duplicate_pair",
        "unreferenced",
    ],
)
def test_membership_refuses_invalid_structure(fault: str) -> None:
    member = {"concept_key": concept_key_of(["cat"], None, 0), "role": "candidate", "positions": [0]}
    row: dict[str, Any] = {
        "sheet_index": 1,
        "batch_id": "1",
        "keyword_run_id": "r",
        "content_id": "c",
        "keywords": ["cat"],
        "members": [member],
    }
    if fault == "index":
        row["sheet_index"] = 2
    elif fault == "batch":
        row["batch_id"] = "other"
    elif fault == "run":
        row["keyword_run_id"] = "other"
    elif fault == "empty_words":
        row["keywords"] = []
    elif fault == "duplicate_words":
        row["keywords"] = ["cat", "cat"]
    elif fault == "empty_members":
        row["members"] = []
    elif fault == "role":
        row["members"] = [{**member, "role": "other"}]
    elif fault == "duplicate_pair":
        row["members"] = [member, member]
    else:
        row["keywords"] = ["cat", "dog"]
    with pytest.raises(SilverError):
        validate_membership([row], 1, "r")


def test_binding_changes_when_hidden_membership_changes() -> None:
    row: dict[str, Any] = {
        "sheet_index": 1,
        "source_id": "s",
        "relative_path": "a.jpg",
        "content_id": "c",
        "keywords": ["cat"],
        "members": [{"concept_key": concept_key_of(["cat"], None, 0), "role": "candidate", "positions": [0]}],
    }
    changed = {**row, "members": [{**row["members"][0], "role": "control_negative"}]}
    first = binding_of("r", "1", "sheet", "hash", sealed_questions([row]))
    second = binding_of("r", "1", "sheet", "hash", sealed_questions([changed]))
    assert first != second


def test_pair_cli_reports_a_ground_truth_refusal(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    from curation.ground_truth import concept_judge_cli

    def refuse(*args: Any, **kwargs: Any) -> None:
        raise SilverError("bad pair")

    monkeypatch.setattr(concept_judge_cli, "load_profile", refuse)
    assert concept_judge_cli.run_command("pair-export", tmp_path / "p", tmp_path, "r") == 2
    assert "bad pair" in capsys.readouterr().err


def test_seed_override_changes_pair_order() -> None:
    row, _ = example()
    rows = [{**row, "content_id": f"image-{i}", "relative_path": f"{i}.jpg"} for i in range(20)]
    first = [x["content_id"] for x in questions_and_membership(rows, 0)]
    second = [x["content_id"] for x in questions_and_membership(rows, 73)]
    assert first != second and set(first) == set(second)


@pytest.mark.parametrize("fault", ["missing", "truncated", "wrong_run", "wrong_membership", "wrong_question"])
def test_malformed_seal_matrix_refuses(fault: str) -> None:
    row: dict[str, Any] = {
        "sheet_index": 1,
        "source_id": "s",
        "relative_path": "a.jpg",
        "content_id": "c",
        "keywords": ["cat"],
        "members": [{"concept_key": concept_key_of(["cat"], None, 0), "role": "candidate", "positions": [0]}],
    }
    questions = sealed_questions([row])
    args: dict[str, Any] = {
        "run_id": "r",
        "batch_id": "1",
        "sheet_file": "sheet",
        "sheet_sha256": "hash",
        "questions": questions,
        "judge": {"agent": "a"},
        "prompt_hash": "p",
        "rows": [{"value": "visible"}],
    }
    seal: bytes | None = make_seal(**args, answer={"value": "visible"})
    if fault == "missing":
        seal = None
    elif fault == "truncated":
        seal = cast(bytes, seal)[:10]
    elif fault == "wrong_run":
        args["run_id"] = "another"
    elif fault == "wrong_membership":
        args["questions"] = sealed_questions(
            [{**row, "members": [{**row["members"][0], "role": "control_negative"}]}]
        )
    else:
        args["questions"] = sealed_questions([{**row, "keywords": ["dog"]}])
    with pytest.raises(SilverError):
        check_seal("verdict", seal, **args)


@pytest.mark.parametrize(
    "field", ["run_id", "batch_id", "sheet_file", "sheet_sha256", "questions", "judge", "prompt_hash", "rows"]
)
def test_seal_refuses_changed_bound_fields(field: str) -> None:
    args: dict[str, Any] = {
        "run_id": "r",
        "batch_id": "1",
        "sheet_file": "sheet",
        "sheet_sha256": "hash",
        "questions": ["q"],
        "judge": {"agent": "a"},
        "prompt_hash": "p",
        "rows": [{"value": "visible"}],
    }
    seal = make_seal(**args, answer={"value": "visible"})
    args[field] = (
        {"agent": "other"}
        if field == "judge"
        else (
            [{"value": "changed"}]
            if field == "rows"
            else (["changed"] if field == "questions" else "changed")
        )
    )
    with pytest.raises(SilverError):
        check_seal("verdict", seal, **args)


@pytest.mark.parametrize("fault", ["format", "integrity", "answer"])
def test_seal_refuses_corrupt_envelope(fault: str) -> None:
    import json

    from curation.ground_truth.judgment_seal import digest

    args: dict[str, Any] = {
        "run_id": "r",
        "batch_id": "1",
        "sheet_file": "sheet",
        "sheet_sha256": "hash",
        "questions": ["q"],
        "judge": {"agent": "a"},
        "prompt_hash": "p",
        "rows": [{"value": "visible"}],
    }
    body = json.loads(make_seal(**args, answer={"value": "visible"}))
    if fault == "format":
        body["format"] = "other"
    elif fault == "answer":
        body["answer"] = {"value": "not_visible"}
    if fault != "integrity":
        body["seal"] = digest({k: v for k, v in body.items() if k != "seal"})
    else:
        body["seal"] = "broken"
    with pytest.raises(SilverError):
        check_seal("verdict", json.dumps(body).encode(), **args)


@pytest.mark.parametrize(
    "field",
    [
        "run_id",
        "batch_id",
        "sheet_file",
        "sheet_sha256",
        "questions_digest",
        "binding",
        "judge",
        "prompt_hash",
        "answer_digest",
        "rows_digest",
    ],
)
def test_each_seal_field_is_checked_independently(field: str) -> None:
    import json

    from curation.ground_truth.judgment_seal import digest

    args: dict[str, Any] = {
        "run_id": "r",
        "batch_id": "1",
        "sheet_file": "sheet",
        "sheet_sha256": "hash",
        "questions": ["q"],
        "judge": {"agent": "a"},
        "prompt_hash": "p",
        "rows": [{"value": "visible"}],
    }
    seal = json.loads(make_seal(**args, answer={"value": "visible"}))
    seal[field] = "changed"
    seal["seal"] = digest({k: v for k, v in seal.items() if k != "seal"})
    with pytest.raises(SilverError):
        check_seal("verdict", json.dumps(seal).encode(), **args)
