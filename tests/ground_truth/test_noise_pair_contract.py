"""The enumerated pair table is checked against active build identities."""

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


def example():
    row = {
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


def test_active_pair_and_writer():
    row, active = example()
    assert validate_pairs(pair_table([row]), active) == [row]


@pytest.mark.parametrize("change", ["duplicate", "unknown", "keywords", "positive", "version"])
def test_invalid_pairs_are_refused(change):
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
    else:
        row["version"] = "other"
    with pytest.raises(SilverError):
        validate_pairs(pair_table(rows), active)


@given(st.lists(st.text(min_size=1), min_size=1, max_size=4), st.integers(min_value=0, max_value=100))
def test_pair_key_round_trip(words, occurrence):
    row, _ = example()
    row["keywords"] = words
    row["concept_key"] = concept_key_of(words, None, occurrence)
    active = {(row["content_id"], row["concept_key"]): {**row, "gold_label": False}}
    assert validate_pairs(pair_table([row]), active) == [row]


@given(st.lists(st.sampled_from(["visible", "not_visible", "unsure"]), min_size=1, max_size=8))
def test_concept_consensus_requires_every_keyword_to_agree(values):
    result, reason = resolve_concept([[value, value] for value in values])
    if "unsure" in values:
        assert (result, reason) == (None, "unsure")
    elif len(set(values)) > 1:
        assert (result, reason) == (None, "mixed")
    else:
        assert (result, reason) == (values[0] == "visible", None)


def test_missing_and_disagreeing_judges_are_excluded():
    assert resolve_concept([["visible"]]) == (None, "not_judged")
    assert resolve_concept([["visible", "not_visible"]]) == (None, "judges_disagree")


def test_shared_and_repeated_keywords_keep_pair_positions_without_order_leak():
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


def test_membership_must_cover_questions_and_match_ordered_concept_key():
    row = {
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


def test_binding_changes_when_hidden_membership_changes():
    row = {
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


def test_pair_cli_reports_a_ground_truth_refusal(monkeypatch, capsys, tmp_path):
    from curation.ground_truth import concept_judge_cli

    def refuse(*args, **kwargs):
        raise SilverError("bad pair")

    monkeypatch.setattr(concept_judge_cli, "load_profile", refuse)
    assert concept_judge_cli.run_command("pair-export", tmp_path / "p", tmp_path, "r") == 2
    assert "bad pair" in capsys.readouterr().err


def test_seed_override_changes_pair_order():
    row, _ = example()
    rows = [{**row, "content_id": f"image-{i}", "relative_path": f"{i}.jpg"} for i in range(20)]
    first = [x["content_id"] for x in questions_and_membership(rows, 0)]
    second = [x["content_id"] for x in questions_and_membership(rows, 73)]
    assert first != second and set(first) == set(second)


@pytest.mark.parametrize("fault", ["missing", "truncated", "wrong_run", "wrong_membership", "wrong_question"])
def test_malformed_seal_matrix_refuses(fault):
    row = {
        "sheet_index": 1,
        "source_id": "s",
        "relative_path": "a.jpg",
        "content_id": "c",
        "keywords": ["cat"],
        "members": [{"concept_key": concept_key_of(["cat"], None, 0), "role": "candidate", "positions": [0]}],
    }
    questions = sealed_questions([row])
    args = {
        "run_id": "r",
        "batch_id": "1",
        "sheet_file": "sheet",
        "sheet_sha256": "hash",
        "questions": questions,
        "judge": {"agent": "a"},
        "prompt_hash": "p",
        "rows": [{"value": "visible"}],
    }
    seal = make_seal(**args, answer={"value": "visible"})
    if fault == "missing":
        seal = None
    elif fault == "truncated":
        seal = seal[:10]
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
