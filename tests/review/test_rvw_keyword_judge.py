"""The keyword-visibility judge and import (T-022d, R-007, R-034, decision 182): sheets -> agent CLI -> judgments -> agent labels.
Every CLI is `keyword_double.py`, a labelled TEST DOUBLE: no real agent CLI, network or GPU is touched."""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest
from cli_double import recorded
from hypothesis import given
from hypothesis import strategies as st
from s8_helpers import jpeg, set_in, values

from curation.decision.errors import DecisionConfigError
from curation.ground_truth.errors import SameFamilyError, SilverError
from curation.ground_truth.keyword_agent_labels import (
    KEYWORD_EXCLUDED_SCHEMA,
    KEYWORD_LABELS_SCHEMA,
    REASON_DISAGREE,
    REASON_NOT_JUDGED,
    REASON_UNSURE,
    KeywordLabels,
    keyword_for_scorer,
    keyword_labels_of_families,
    read_keyword_labels,
    resolve,
)
from curation.ground_truth.keyword_agent_labels import import_keyword_judgments as _import
from curation.ground_truth.keyword_judge import (
    JUDGMENT_SCHEMA,
    UNSURE,
    VALUES,
    agent_key,
    judgment_files,
    judgment_rows,
    min_judges_of,
    plan_keyword_judge,
    run_keyword_judge,
)
from curation.ground_truth.keyword_review import KeywordCandidate, export_keyword_review
from curation.review import AgentSettings, ReviewRunError, ReviewSettings
from curation.review.answer import AnswerError
from curation.review.export import _put_table, numbered, read_parquet
from curation.review.run import BUDGET_SPENT, load_attempts
from curation.storage import Storage
from stage_helpers import open_store

OWN_FAMILIES = {
    name: name for name in ("model-A", "model-B", "model-C", "model-D", "model-E", "model-F", "same")
}

REPO = Path(__file__).resolve().parents[2]
DOUBLE = Path(__file__).with_name("keyword_double.py")
FIXED = datetime(2026, 11, 14, 9, 0, tzinfo=UTC)
RUN = "keyword-run-a"
PREFIX = f"review/{RUN}"
CANDIDATES = [
    KeywordCandidate("s1", "f/0.jpg", "dev", "f", ("red", "blue", "green")),
    KeywordCandidate("s1", "f/1.jpg", "test", "f", ("red", "blue")),
    KeywordCandidate("s1", "g/2.jpg", "dev", "g", ("cat", "dog")),
]


def project(root: Path, prompt: str = "keyword_visibility_v0") -> Path:
    """A project root holding the repository's real keyword answer schema and prompt (the runner reads both from the root)."""
    (root / "contracts" / "schemas").mkdir(parents=True, exist_ok=True)
    (root / "prompts").mkdir(exist_ok=True)
    shutil.copy(
        REPO / "contracts" / "schemas" / "keyword_visibility_answer.v0.schema.json",
        root / "contracts" / "schemas",
    )
    shutil.copy(REPO / "prompts" / "keyword_visibility_v0.md", root / "prompts" / f"{prompt}.md")
    return root


def provider(
    who: str, mode: str, log: Path, pick: str = "visible", dump: Path | None = None, **over: Any
) -> dict[str, Any]:
    command = [sys.executable, str(DOUBLE), "--mode", mode, "--log", str(log), "--who", who, "--pick", pick]
    if dump is not None:
        command += ["--dump", str(dump)]
    base: dict[str, Any] = {
        "agent": who,
        "annotator_aliases": [],
        "command": [*command, "--prompt-file", "{prompt_file}"],
        "stdin": "none",
        "answer_key": None,
        "envelope": None,
        "stderr_fail_text": None,
        "model": f"model-{who}",
        "effort": "low",
        "timeout_s": 60,
        "concurrency": 1,
        "call_budget": 10,
        "retries": 0,
    }
    base.update(over)
    return base


def review_values(
    providers: dict[str, dict[str, Any]],
    prompt: str = "keyword_visibility_v0",
    min_judges: int = 1,
    families: dict[str, str] | None = None,
) -> Any:
    block = {
        "prompt_id": "unused_s8_prompt",
        "work_dir": "work",
        "max_capture_bytes": 100000,
        "kill_wait_s": 10,
        "providers": providers,
    }
    vals = set_in(values(), "review.agents", block)
    vals = set_in(vals, "review.keyword_judge", {"prompt_id": prompt, "min_judges": min_judges})
    return {
        **vals,
        "ground_truth": {"silver": {"families": {**OWN_FAMILIES, **(families or {})}}},
    }  # decision 190: a family is only what the map says; the default maps each test model to itself


def keyword_agents(
    root: Path, providers: dict[str, dict[str, Any]], prompt: str = "keyword_visibility_v0"
) -> AgentSettings:
    return AgentSettings.from_values(review_values(providers, prompt), root, keyword=True)


def exported(root: Path, candidates: list[KeywordCandidate] | None = None, batch_size: int = 2) -> Storage:
    """The keyword run's sheets exported (two images per sheet: sheet 1 holds f/0 and f/1, sheet 2 holds g/2)."""
    store = open_store(root)
    review = ReviewSettings.from_values(set_in(values(), "review.batch_size", batch_size))
    export_keyword_review(store, review, RUN, candidates or CANDIDATES, lambda source, path: jpeg())
    return store


def judge(
    store: Storage,
    root: Path,
    providers: dict[str, dict[str, Any]],
    families: dict[str, str] | None = None,
    **kw: Any,
) -> Any:
    return run_keyword_judge(
        store,
        keyword_agents(root, providers),
        RUN,
        project_root=project(root),
        families={**OWN_FAMILIES, **(families or {})},
        now=lambda: FIXED,
        **kw,
    )


def import_keyword_judgments(
    store: Storage, run_id: str, min_judges: Any, families: dict[str, str] | None = None
) -> Any:
    """The import with the profile's families (default: each test model mapped to itself, as in `review_values`)."""
    return _import(store, run_id, min_judges, {**OWN_FAMILIES, **(families or {})})


def rows_of(store: Storage, n: int, who: str) -> list[dict[str, Any]]:
    return list(read_parquet(store, f"{PREFIX}/keyword-verdicts-{n}-{agent_key(who)}.parquet").to_pylist())


# ---- the judge ------------------------------------------------------------------------------------------------------------
def test_each_sheet_is_judged_and_every_row_carries_its_provenance(root: Path) -> None:
    store, log = exported(root), root / "calls.log"
    report = judge(store, root, {"A": provider("A", "ok", log)})
    assert (report.answered, report.already_answered, report.failed, report.not_run) == ([1, 2], [], {}, {})
    assert sorted(recorded(log)) == ["A 1", "A 2"]
    prompt_hash = hashlib.sha256((REPO / "prompts" / "keyword_visibility_v0.md").read_bytes()).hexdigest()
    rows = rows_of(store, 1, "A")
    assert [(r["relative_path"], r["keyword_index"], r["keyword"], r["value"]) for r in rows] == [
        ("f/0.jpg", 0, "red", "visible"),
        ("f/0.jpg", 1, "blue", "visible"),
        ("f/0.jpg", 2, "green", "visible"),
        ("f/1.jpg", 0, "red", "visible"),
        ("f/1.jpg", 1, "blue", "visible"),
    ]
    first = rows[0]
    assert (first["agent"], first["model"], first["effort"], first["prompt_id"], first["prompt_hash"]) == (
        "A",
        "model-A",
        "low",
        "keyword_visibility_v0",
        prompt_hash,
    )
    assert (first["batch_id"], first["sheet_index"], first["sheet_file"], first["keyword_run_id"]) == (
        "1",
        1,
        f"{PREFIX}/keyword-1.png",
        RUN,
    )
    assert first["schema_id"] == "keyword_visibility_answer.v0" and first["judged_at"] == FIXED.isoformat()
    assert {r["split"] for r in rows} == {"dev", "test"}


def test_the_question_lists_the_keywords_verbatim_with_their_index_and_nothing_else(root: Path) -> None:
    store, log, dump = exported(root), root / "calls.log", root / "dump"
    judge(store, root, {"A": provider("A", "ok", log, dump=dump)})
    batch = json.loads((root / "dump-1").read_text(encoding="utf-8"))
    assert set(batch) == {"batch_id", "binding", "sheet_image", "items"}
    first = batch["items"][0]
    assert set(first) == {"sheet_index", "keywords"}
    assert first["keywords"] == [
        {"keyword_index": 0, "keyword": "red"},
        {"keyword_index": 1, "keyword": "blue"},
        {"keyword_index": 2, "keyword": "green"},
    ]
    text = json.dumps(batch)
    assert "relative_path" not in text and "folder" not in text and "split" not in text


def test_keywords_in_any_language_reach_the_agent_verbatim(root: Path) -> None:
    store = exported(root, [KeywordCandidate("s1", "f/0.jpg", "dev", "f", ("mèo đen", "犬"))], batch_size=1)
    log, dump = root / "calls.log", root / "dump"
    judge(store, root, {"A": provider("A", "ok", log, dump=dump)})
    batch = json.loads((root / "dump-1").read_text(encoding="utf-8"))
    assert [k["keyword"] for k in batch["items"][0]["keywords"]] == ["mèo đen", "犬"]
    assert [r["keyword"] for r in rows_of(store, 1, "A")] == ["mèo đen", "犬"]


def test_a_rerun_sends_nothing_because_the_verdict_files_answer_the_sheets(root: Path) -> None:
    store, log = exported(root), root / "calls.log"
    judge(store, root, {"A": provider("A", "ok", log)})
    report = judge(store, root, {"A": provider("A", "ok", log)})
    assert (report.answered, report.already_answered, report.calls) == ([], [1, 2], {})
    assert len(recorded(log)) == 2


def test_the_keyword_records_and_files_do_not_mix_with_the_s8_or_silver_ones(root: Path) -> None:
    from curation.ground_truth.silver_review import SILVER_BATCH_FILE
    from curation.review.export import BATCH_FILE

    store, log = exported(root), root / "calls.log"
    judge(store, root, {"A": provider("A", "ok", log)})
    assert len(load_attempts(store, PREFIX, "dispatch-keyword")) == 2
    assert load_attempts(store, PREFIX) == {} and load_attempts(store, PREFIX, "dispatch-silver") == {}
    assert numbered(store, PREFIX, BATCH_FILE) == {} and numbered(store, PREFIX, SILVER_BATCH_FILE) == {}


@pytest.mark.parametrize(
    ("mode", "code"),
    [
        ("bad_value", "schema_invalid"),
        ("missing_keyword", "answer_mismatch"),
        ("twice_keyword", "answer_mismatch"),
        ("wrong_batch", "answer_mismatch"),
        (
            "foreign_binding",
            "answer_mismatch",
        ),  # review round 1: well-formed, right batch id, another sheet's binding
        ("no_json", "no_json"),
        ("exit1", "nonzero_exit"),
    ],
)
def test_an_unusable_answer_fails_the_sheet_and_writes_no_judgment(root: Path, mode: str, code: str) -> None:
    store, log = exported(root), root / "calls.log"
    report = judge(store, root, {"A": provider("A", mode, log)})
    assert report.failed == {1: code, 2: code}
    assert judgment_files(store, PREFIX) == {}


def test_unsure_is_a_judgment_not_a_failure(root: Path) -> None:
    store, log = exported(root), root / "calls.log"
    report = judge(store, root, {"A": provider("A", "unsure", log)})
    assert report.answered == [1, 2] and {r["value"] for r in rows_of(store, 1, "A")} == {UNSURE}


def test_the_call_budget_bounds_the_run_and_the_rest_is_reported(root: Path) -> None:
    store, log = exported(root), root / "calls.log"
    report = judge(store, root, {"A": provider("A", "ok", log, call_budget=1)})
    assert report.answered == [1] and report.not_run == {BUDGET_SPENT: [2]} and report.spent == {"A": 1}


def test_a_provider_with_no_executable_is_refused_before_any_call(root: Path) -> None:
    store = exported(root)
    bad = provider("A", "ok", root / "x.log")
    bad["command"] = ["no-such-agent-cli", "{prompt_file}"]
    with pytest.raises(ReviewRunError, match="not on PATH"):
        judge(store, root, {"A": bad})


def test_the_plan_reads_only_and_counts_the_calls_the_budget_allows(root: Path) -> None:
    store, log = exported(root), root / "calls.log"
    lines = plan_keyword_judge(
        store, keyword_agents(project(root), {"A": provider("A", "ok", log, call_budget=1)}), RUN
    )
    text = "\n".join(lines)
    assert "2 sheet(s)" in text and "5 keyword question(s)" in text and "2 keyword question(s)" in text
    assert "2 call(s) needed" in text and "would send 1 now" in text
    assert recorded(log) == [] and load_attempts(store, PREFIX, "dispatch-keyword") == {}


def test_a_second_judge_added_later_judges_every_sheet_once_and_the_first_is_not_called_again(
    root: Path,
) -> None:
    store, log = exported(root), root / "calls.log"
    judge(store, root, {"A": provider("A", "ok", log)})
    report = judge(store, root, {"A": provider("A", "ok", log), "B": provider("B", "ok", log)})
    assert report.answered == [1, 2] and report.calls == {"B": 2}
    assert set(judgment_files(store, PREFIX)[1]) == {agent_key("A"), agent_key("B")}


# ---- the import -----------------------------------------------------------------------------------------------------------
def test_one_judge_makes_labels_with_provenance_and_the_import_is_idempotent(root: Path) -> None:
    store, log = exported(root), root / "calls.log"
    judge(store, root, {"A": provider("A", "alternate", log)})
    report = import_keyword_judgments(store, RUN, 1)
    assert (report.labels, report.excluded, report.judgments, report.judgment_files, report.resumed) == (
        7,
        {},
        7,
        2,
        False,
    )
    assert report.labels_by_value == {"visible": 4, "not_visible": 3}
    got = read_keyword_labels(store, RUN)
    assert got.record["judges"][0]["agent"] == "A" and got.record["min_judges"] == 1
    row = next(r for r in got.labels if r["relative_path"] == "f/0.jpg" and r["keyword_index"] == 1)
    assert (row["keyword"], row["value"], row["sheet_index"], row["batch_id"], row["split"]) == (
        "blue",
        "not_visible",
        1,
        "1",
        "dev",
    )
    assert row["judges"][0] == {
        "agent": "A",
        "model": "model-A",
        "family": "model-A",  # no mapping in the profile: the model is its own family
        "effort": "low",
        "prompt_id": "keyword_visibility_v0",
        "prompt_hash": hashlib.sha256(
            (REPO / "prompts" / "keyword_visibility_v0.md").read_bytes()
        ).hexdigest(),
        "value": "not_visible",
    }
    assert row["content_id"] == "sha256:" + hashlib.sha256(jpeg()).hexdigest()
    assert import_keyword_judgments(store, RUN, 1).resumed is True


def test_two_judges_that_agree_make_a_label_and_two_that_differ_exclude_the_keyword(root: Path) -> None:
    store, log = exported(root), root / "calls.log"
    judge(store, root, {"A": provider("A", "ok", log), "B": provider("B", "ok", log)})
    report = import_keyword_judgments(store, RUN, 2)
    assert report.labels == 7 and report.excluded == {} and report.judges == ["A", "B"]
    assert all(
        [j["agent"] for j in r["judges"]] == ["A", "B"] for r in read_keyword_labels(store, RUN).labels
    )
    second = root.parent / "q"  # short: the storage layer refuses a Windows path over its limit
    second.mkdir()
    store2 = exported(second)
    judge(store2, second, {"A": provider("A", "ok", log), "B": provider("B", "ok", log, pick="not_visible")})
    report = import_keyword_judgments(store2, RUN, 2)
    assert report.labels == 0 and report.excluded == {REASON_DISAGREE: 7}


def test_min_judges_above_the_judges_that_answered_leaves_every_keyword_not_judged(root: Path) -> None:
    store, log = exported(root), root / "calls.log"
    judge(store, root, {"A": provider("A", "ok", log)})
    report = import_keyword_judgments(store, RUN, 2)
    assert report.labels == 0 and report.excluded == {REASON_NOT_JUDGED: 7}
    assert read_keyword_labels(store, RUN).record["min_judges"] == 2
    # the rule is part of the shard identity: another `min_judges` recomputes instead of resuming
    again = import_keyword_judgments(store, RUN, 1)
    assert again.resumed is False and again.labels == 7


def test_unsure_and_unjudged_keywords_are_excluded_and_counted_never_labels(root: Path) -> None:
    store, log = exported(root), root / "calls.log"
    judge(
        store, root, {"A": provider("A", "unsure", log, call_budget=1)}
    )  # sheet 1 unsure, sheet 2 never judged
    report = import_keyword_judgments(store, RUN, 1)
    assert report.labels == 0 and report.excluded == {REASON_UNSURE: 5, REASON_NOT_JUDGED: 2}
    got = read_keyword_labels(store, RUN)
    assert got.labels == [] and len(got.excluded) == 7


def test_reading_before_any_import_is_refused_never_read_as_empty(root: Path) -> None:
    with pytest.raises(SilverError, match="no imported judgments"):
        read_keyword_labels(exported(root), RUN)


def test_an_import_without_sheets_is_refused(root: Path) -> None:
    with pytest.raises(SilverError, match="no keyword batch"):
        import_keyword_judgments(open_store(root), RUN, 1)


@pytest.mark.parametrize("bad", [0, -1, True, 1.5, "2"])
def test_an_import_refuses_a_bad_min_judges(root: Path, bad: Any) -> None:
    with pytest.raises(SilverError, match="min_judges"):
        import_keyword_judgments(exported(root), RUN, bad)


def tamper(store: Storage, n: int, who: str, change: Any) -> None:
    key = f"{PREFIX}/keyword-verdicts-{n}-{agent_key(who)}.parquet"
    rows = change(read_parquet(store, key).to_pylist())
    _put_table(store, key, pa.Table.from_pylist(rows, schema=JUDGMENT_SCHEMA))


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda rows: [{**rows[0], "value": "nonsense"}, *rows[1:]], "is not one of"),
        (lambda rows: [{**rows[0], "agent": "T"}, *rows[1:]], "does not name the one agent"),
        (lambda rows: rows[:-1], "does not cover its batch"),
        (lambda rows: [*rows, rows[0]], "is judged twice"),
        (lambda rows: [{**rows[0], "keyword_index": 9}, *rows[1:]], "is not an image and keyword of batch 1"),
        (lambda rows: [{**rows[0], "keyword": "altered"}, *rows[1:]], "does not carry its batch row"),
        (lambda rows: [{**rows[0], "sheet_index": 7}, *rows[1:]], "does not carry its batch row"),
        (lambda rows: [{**rows[0], "split": "test"}, *rows[1:]], "does not carry its batch row"),
        (
            lambda rows: [{**rows[0], "schema_id": "other.v9"}, *rows[1:]],
            "is not 'keyword_visibility_answer.v0'",
        ),
    ],
)
def test_a_judgment_that_does_not_match_its_batch_is_refused_and_never_repaired(
    root: Path, change: Any, message: str
) -> None:
    store, log = exported(root), root / "calls.log"
    judge(store, root, {"A": provider("A", "ok", log)})
    tamper(store, 1, "A", change)
    with pytest.raises(SilverError, match=message):
        import_keyword_judgments(store, RUN, 1)


def test_a_judge_named_in_exclude_agents_is_refused_at_import_even_if_a_file_exists(root: Path) -> None:
    store, log = exported(root), root / "calls.log"
    judge(store, root, {"A": provider("A", "ok", log)})
    key = f"{PREFIX}/keyword-1.parquet"
    batch = read_parquet(store, key)
    rows = [{**r, "exclude_agents": ["A"]} for r in batch.to_pylist()]
    _put_table(store, key, pa.Table.from_pylist(rows, schema=batch.schema))
    with pytest.raises(SilverError, match=r"in the exclude_agents of .* \(R-007\)"):
        import_keyword_judgments(store, RUN, 1)


def test_a_case_or_space_variant_of_a_barred_family_is_barred_at_import_and_in_the_plan(root: Path) -> None:
    store, log = exported(root), root / "calls.log"
    judge(store, root, {"A": provider("A", "ok", log)})
    key = f"{PREFIX}/keyword-1.parquet"
    batch = read_parquet(store, key)
    rows = [{**r, "exclude_agents": [" a "]} for r in batch.to_pylist()]
    _put_table(store, key, pa.Table.from_pylist(rows, schema=batch.schema))
    plan = "\n".join(
        plan_keyword_judge(store, keyword_agents(project(root), {"A": provider("A", "ok", log)}), RUN)
    )
    assert "sheet 1:" in plan and "eligible []" in plan.split("sheet 1:")[1].split("sheet 2:")[0]
    with pytest.raises(SilverError, match=r"in the exclude_agents of .* \(R-007\)"):
        import_keyword_judgments(store, RUN, 1)


def test_judgments_of_a_batch_that_does_not_exist_are_refused(root: Path) -> None:
    store, log = exported(root), root / "calls.log"
    judge(store, root, {"A": provider("A", "ok", log)})
    _put_table(
        store,
        f"{PREFIX}/keyword-verdicts-9-{agent_key('A')}.parquet",
        pa.Table.from_pylist(rows_of(store, 1, "A"), schema=JUDGMENT_SCHEMA),
    )
    with pytest.raises(SilverError, match="batch 9, which does not exist"):
        import_keyword_judgments(store, RUN, 1)


def test_a_file_with_other_columns_is_refused(root: Path) -> None:
    store, log = exported(root), root / "calls.log"
    judge(store, root, {"A": provider("A", "ok", log)})
    key = f"{PREFIX}/keyword-verdicts-1-{agent_key('A')}.parquet"
    _put_table(store, key, read_parquet(store, key).drop_columns(["evidence"]))
    with pytest.raises(SilverError, match="the columns are not the contract's"):
        import_keyword_judgments(store, RUN, 1)


# ---- review round 1, finding 1: the answer evidence is bound to its run, sheet, questions and judge -------------------------
def _flip(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{**r, "value": "not_visible"} for r in rows]


def test_edited_verdict_files_that_still_look_valid_are_refused_at_the_second_import(root: Path) -> None:
    """Two agreeing judges are imported; both files are then edited `visible` -> `not_visible` (a valid, matching structure)."""
    store, log = exported(root), root / "calls.log"
    judge(store, root, {"A": provider("A", "ok", log), "B": provider("B", "ok", log)})
    first = import_keyword_judgments(store, RUN, 2)
    assert first.labels_by_value == {"visible": 7}
    for who in ("A", "B"):
        for n in (1, 2):
            tamper(store, n, who, _flip)
    with pytest.raises(SilverError, match="edited after the call"):
        import_keyword_judgments(store, RUN, 2)


def test_plan_and_run_bar_the_same_teacher_family(root: Path) -> None:
    store, log = exported(root), root / "calls.log"
    key = f"{PREFIX}/keyword-1.parquet"
    batch = read_parquet(store, key)
    rows = [{**row, "exclude_agents": ["vlm:provider:teacher"]} for row in batch.to_pylist()]
    _put_table(store, key, pa.Table.from_pylist(rows, schema=batch.schema))
    providers = {"A": provider("A", "ok", log), "B": provider("B", "ok", log)}
    families = {"teacher": "same-family", "model-A": "same-family", "model-B": "other"}
    ags = keyword_agents(project(root), providers)
    plan = "\n".join(plan_keyword_judge(store, ags, RUN, families=families))
    assert "eligible ['B']" in plan.split("sheet 1:")[1].split("sheet 2:")[0]
    judge(store, root, providers, families=families)
    assert agent_key("A") not in judgment_files(store, PREFIX).get(1, {})
    assert agent_key("B") in judgment_files(store, PREFIX)[1]


def test_a_judgment_file_without_its_seal_is_refused(root: Path) -> None:
    store, log = exported(root), root / "calls.log"
    judge(store, root, {"A": provider("A", "ok", log)})
    store.backend.delete(f"{PREFIX}/keyword-verdicts-1-{agent_key('A')}.seal.json")
    with pytest.raises(SilverError, match="no seal file"):
        import_keyword_judgments(store, RUN, 1)


def test_a_seal_that_was_edited_or_belongs_to_another_sheet_is_refused(root: Path) -> None:
    store, log = exported(root), root / "calls.log"
    judge(store, root, {"A": provider("A", "ok", log)})
    seal1 = f"{PREFIX}/keyword-verdicts-1-{agent_key('A')}.seal.json"
    seal2 = f"{PREFIX}/keyword-verdicts-2-{agent_key('A')}.seal.json"
    good1, good2 = store.backend.read(seal1), store.backend.read(seal2)
    edited = json.loads(good1)
    edited["answer"]["judgments"][0]["answers"][0]["value"] = (
        "not_visible"  # the hash no longer matches the answer
    )
    _write(store, seal1, json.dumps(edited).encode())
    with pytest.raises(SilverError, match="seal does not match its content"):
        import_keyword_judgments(store, RUN, 1)
    _write(store, seal1, good2)  # another sheet's seal (valid in itself) on sheet 1
    with pytest.raises(SilverError, match="another run, sheet, question list or judge"):
        import_keyword_judgments(store, RUN, 1)


def test_the_stored_answer_must_be_the_one_the_rows_came_from(root: Path) -> None:
    """Rows and seal are both consistent with each other, but the stored raw answer says otherwise: refused."""
    from curation.ground_truth.judgment_seal import digest

    store, log = exported(root), root / "calls.log"
    judge(store, root, {"A": provider("A", "ok", log)})
    seal_path = f"{PREFIX}/keyword-verdicts-1-{agent_key('A')}.seal.json"
    seal = json.loads(store.backend.read(seal_path))
    rows = _flip(rows_of(store, 1, "A"))
    tamper(store, 1, "A", _flip)
    seal["rows_digest"] = digest(
        [
            dict(r)
            for r in read_parquet(store, f"{PREFIX}/keyword-verdicts-1-{agent_key('A')}.parquet").to_pylist()
        ]
    )
    seal["seal"] = digest({k: v for k, v in seal.items() if k != "seal"})
    _write(store, seal_path, json.dumps(seal).encode())
    assert rows
    with pytest.raises(SilverError, match="differs from the answer the judge stored"):
        import_keyword_judgments(store, RUN, 1)


def _write(store: Storage, key: str, data: bytes) -> None:
    from curation.ground_truth.silver_review import _put

    _put(store, key, data)


# ---- review round 2, finding 1: the sheet is evidence by its bytes, not by its key ---------------------------------------
SHEET1 = f"{PREFIX}/keyword-1.png"


def _another_sheet(store: Storage) -> bytes:
    """A different, valid PNG (the exported one with one more byte of trailing data) to put under the same key."""
    return store.backend.read(SHEET1) + b"\0"


def test_the_export_records_the_hash_of_the_sheet_bytes_and_the_seal_carries_it(root: Path) -> None:
    from curation.ground_truth.judgment_seal import sheet_digest

    store, log = exported(root), root / "calls.log"
    want = sheet_digest(store.backend.read(SHEET1))
    batch = read_parquet(store, f"{PREFIX}/keyword-1.parquet").to_pylist()
    assert {r["sheet_sha256"] for r in batch} == {want}
    judge(store, root, {"A": provider("A", "ok", log)})
    seal = json.loads(store.backend.read(f"{PREFIX}/keyword-verdicts-1-{agent_key('A')}.seal.json"))
    assert seal["sheet_sha256"] == want


def test_a_sheet_replaced_before_judging_is_never_shown_to_a_judge(root: Path) -> None:
    """Reproduction (runner copy, on 1cad8e7 the replaced PNG was copied and judged without a check)."""
    store, log = exported(root), root / "calls.log"
    _write(store, SHEET1, _another_sheet(store))
    report = judge(store, root, {"A": provider("A", "ok", log)})
    assert report.failed == {1: "sheet_changed"} and report.answered == [2]
    assert len(recorded(log)) == 1  # only sheet 2 reached the agent
    assert set(judgment_files(store, PREFIX)) == {2}


def test_a_sheet_replaced_after_judging_is_refused_at_import_and_on_the_resumed_import(root: Path) -> None:
    """Reproduction: import valid sealed judgments, replace the sheet under the same key, import again (1cad8e7: two labels
    accepted, `resumed=True`)."""
    store, log = exported(root), root / "calls.log"
    judge(store, root, {"A": provider("A", "ok", log)})
    first = import_keyword_judgments(store, RUN, 1)
    assert first.labels == 7 and not first.resumed
    _write(store, SHEET1, _another_sheet(store))
    with pytest.raises(SilverError, match="is not the one exported"):
        import_keyword_judgments(store, RUN, 1)  # would have been the resumed import


def test_a_sheet_replaced_before_the_first_import_is_refused(root: Path) -> None:
    store, log = exported(root), root / "calls.log"
    judge(store, root, {"A": provider("A", "ok", log)})
    _write(store, SHEET1, _another_sheet(store))
    with pytest.raises(SilverError, match="is not the one exported"):
        import_keyword_judgments(store, RUN, 1)


def test_a_missing_sheet_is_refused_at_import(root: Path) -> None:
    store, log = exported(root), root / "calls.log"
    judge(store, root, {"A": provider("A", "ok", log)})
    store.backend.delete(SHEET1)
    with pytest.raises(SilverError, match="sheet .* is missing"):
        import_keyword_judgments(store, RUN, 1)


def test_a_replaced_sheet_with_the_batch_hash_rewritten_still_fails_the_seal_binding(root: Path) -> None:
    """The batch parquet carries no secret either: whoever rewrites it to match the new sheet is stopped by the seal and the
    binding, which hold the hash the judge saw."""
    from curation.ground_truth.judgment_seal import sheet_digest

    store, log = exported(root), root / "calls.log"
    judge(store, root, {"A": provider("A", "ok", log)})
    new = _another_sheet(store)
    _write(store, SHEET1, new)
    batch = read_parquet(store, f"{PREFIX}/keyword-1.parquet").to_pylist()
    batch = [{**r, "sheet_sha256": sheet_digest(new)} for r in batch]
    from curation.ground_truth.keyword_review import KEYWORD_BATCH_SCHEMA

    _put_table(store, f"{PREFIX}/keyword-1.parquet", pa.Table.from_pylist(batch, schema=KEYWORD_BATCH_SCHEMA))
    with pytest.raises(SilverError, match="another run, sheet"):
        import_keyword_judgments(store, RUN, 1)


def test_a_batch_without_a_sheet_hash_or_with_rows_naming_different_sheets_is_refused(root: Path) -> None:
    from curation.ground_truth.keyword_review import KEYWORD_BATCH_SCHEMA, KeywordJudgingError, sheet_identity

    store, log = exported(root), root / "calls.log"
    judge(store, root, {"A": provider("A", "ok", log)})
    key = f"{PREFIX}/keyword-1.parquet"
    rows = read_parquet(store, key).to_pylist()
    with pytest.raises(KeywordJudgingError, match="records no sheet hash"):
        sheet_identity([{k: v for k, v in r.items() if k != "sheet_sha256"} for r in rows])
    with pytest.raises(KeywordJudgingError, match="do not name one sheet"):
        sheet_identity([rows[0], {**rows[1], "sheet_sha256": "sha256:other"}])
    mixed = [rows[0], {**rows[1], "sheet_sha256": "sha256:other"}]
    _put_table(store, key, pa.Table.from_pylist(mixed, schema=KEYWORD_BATCH_SCHEMA))
    with pytest.raises(SilverError, match="do not name one sheet"):
        import_keyword_judgments(store, RUN, 1)
    # the runner too: a batch whose rows disagree is a failed sheet, not a crash
    report = judge(store, root, {"B": provider("B", "ok", log)})
    assert report.failed == {1: "sheet_changed"}


# ---- review round 1, finding 3: the judge's family is recorded and selectable ---------------------------------------------
def test_every_judgment_and_label_records_the_family_the_profile_gives_the_model(root: Path) -> None:
    store, log = exported(root), root / "calls.log"
    fam = {"model-A": "claude-family", "model-B": "codex-family"}
    judge(store, root, {"A": provider("A", "ok", log), "B": provider("B", "ok", log)}, families=fam)
    assert {r["family"] for r in rows_of(store, 1, "A")} == {"claude-family"}
    assert {r["family"] for r in rows_of(store, 1, "B")} == {"codex-family"}
    import_keyword_judgments(store, RUN, 2, fam)
    got = read_keyword_labels(store, RUN)
    assert {(j["agent"], j["family"]) for r in got.labels for j in r["judges"]} == {
        ("A", "claude-family"),
        ("B", "codex-family"),
    }
    assert {j["family"] for j in got.record["judges"]} == {"claude-family", "codex-family"}


def test_a_family_that_differs_from_the_profiles_is_refused_at_import(root: Path) -> None:
    store, log = exported(root), root / "calls.log"
    judge(store, root, {"A": provider("A", "ok", log)}, families={"model-A": "one"})
    with pytest.raises(SilverError, match="names family 'one' for model 'model-A'"):
        import_keyword_judgments(store, RUN, 1, {"model-A": "two"})


def test_labels_can_be_selected_by_the_family_of_their_judges(root: Path) -> None:
    """Decision 190: a verifier of one family is measured on the other family's labels only."""
    store, log = exported(root), root / "calls.log"
    fam = {"model-A": "claude-family", "model-B": "codex-family"}
    judge(
        store,
        root,
        {"A": provider("A", "ok", log), "B": provider("B", "ok", log, pick="not_visible")},
        families=fam,
    )
    import_keyword_judgments(store, RUN, 2, fam)
    got = read_keyword_labels(store, RUN)
    assert got.labels == [] and len(got.excluded) == 7  # the two families disagree on every keyword
    only_codex = keyword_labels_of_families(got, ["codex-family"], fam)
    assert only_codex == []  # decision 675: one retained family cannot meet the run minimum of two
    assert keyword_labels_of_families(got, ["claude-family"], fam) == []
    assert keyword_labels_of_families(got, ["nobody"], fam) == []


# ---- review round 1, finding 4: two judges of one family are one judge --------------------------------------------------------
def test_two_agent_names_on_one_model_do_not_satisfy_min_judges_two(root: Path) -> None:
    providers = {
        "A": provider("A", "ok", root / "l", model="same"),
        "B": provider("B", "ok", root / "l", model="same"),
    }
    vals = review_values(providers, min_judges=2)
    ags = AgentSettings.from_values(vals, root, keyword=True)
    with pytest.raises(DecisionConfigError, match="1 family"):
        min_judges_of(vals, ags)
    # two models the profile maps to one family are one judge as well; mapped to two families they are two
    same = review_values(
        {"A": provider("A", "ok", root / "l"), "B": provider("B", "ok", root / "l")},
        min_judges=2,
        families={"model-A": "f", "model-B": "f"},
    )
    with pytest.raises(DecisionConfigError, match="1 family"):
        min_judges_of(same, AgentSettings.from_values(same, root, keyword=True))
    apart = review_values(
        {"A": provider("A", "ok", root / "l"), "B": provider("B", "ok", root / "l")},
        min_judges=2,
        families={"model-A": "f", "model-B": "g"},
    )
    assert min_judges_of(apart, AgentSettings.from_values(apart, root, keyword=True)) == 2


def test_the_import_counts_judges_by_family_so_one_family_never_makes_a_label_of_min_judges_two(
    root: Path,
) -> None:
    store, log = exported(root), root / "calls.log"
    fam = {"model-A": "f", "model-B": "f"}
    judge(store, root, {"A": provider("A", "ok", log), "B": provider("B", "ok", log)}, families=fam)
    report = import_keyword_judgments(store, RUN, 2, fam)
    assert report.labels == 0 and report.excluded == {REASON_NOT_JUDGED: 7}
    # a family that contradicts itself is a disagreement, never a label
    second = root.parent / "r"
    second.mkdir()
    store2 = exported(second)
    judge(
        store2,
        second,
        {"A": provider("A", "ok", log), "B": provider("B", "ok", log, pick="not_visible")},
        families=fam,
    )
    assert import_keyword_judgments(store2, RUN, 1, fam).excluded == {REASON_DISAGREE: 7}


def test_the_resolution_counts_one_value_per_family() -> None:
    from curation.ground_truth.keyword_agent_labels import family_values

    row = {"value": "visible"}
    assert family_values([{**row, "family": "a"}, {**row, "family": "a"}]) == ["visible"]
    assert family_values([{**row, "family": "a"}, {"value": "not_visible", "family": "a"}]) == [
        "not_visible",
        "visible",
    ]


# ---- min_judges, the family guard and the contracts -----------------------------------------------------------------------
@pytest.mark.parametrize(("n", "ok"), [(1, True), (2, True), (3, False), (0, False)])
def test_min_judges_may_not_exceed_the_providers(root: Path, n: int, ok: bool) -> None:
    providers = {"A": provider("A", "ok", root / "l"), "B": provider("B", "ok", root / "l")}
    vals = review_values(providers, min_judges=n)
    ags = AgentSettings.from_values(vals, root, keyword=True)
    if ok:
        assert min_judges_of(vals, ags) == n
    else:
        with pytest.raises(DecisionConfigError, match="min_judges"):
            min_judges_of(vals, ags)


def test_the_silver_and_the_keyword_prompts_are_read_from_their_own_keys(root: Path) -> None:
    vals = review_values({"A": provider("A", "ok", root / "l")}, prompt="keyword_visibility_v9")
    assert AgentSettings.from_values(vals, root, keyword=True).prompt_id == "keyword_visibility_v9"
    assert (
        AgentSettings.from_values(vals, root, keyword=True).verdict_schema == "keyword_visibility_answer.v0"
    )
    with pytest.raises(DecisionConfigError, match="not both"):
        AgentSettings.from_values(vals, root, silver=True, keyword=True)


def labels_by(model: str, family: str | None = None) -> KeywordLabels:
    judge_row = {
        "agent": "a",
        "model": model,
        "family": family or model,
        "effort": None,
        "prompt_id": "p",
        "prompt_hash": "h",
        "value": "visible",
    }
    return KeywordLabels(RUN, [{"judges": [judge_row]}], [], {})


def test_a_judge_of_the_scorers_family_is_refused_and_another_family_passes() -> None:
    own = {"sonnet": "sonnet", "siglip": "siglip", "same": "same"}
    assert keyword_for_scorer(labels_by("sonnet"), ["siglip"], own) == labels_by("sonnet").labels
    with pytest.raises(SameFamilyError, match="R-007"):
        keyword_for_scorer(labels_by("sonnet", "fam"), ["siglip"], {"sonnet": "fam", "siglip": "fam"})
    with pytest.raises(SameFamilyError):
        keyword_for_scorer(labels_by("same"), ["same"], own)


# ---- review round 2, finding 2: the guard reads the family stored on the label, not the current mapping --------------------
def test_the_guard_never_trusts_the_stored_family_when_the_mapping_is_omitted() -> None:
    """Reproduction on 1cad8e7: labels judged by family `Claude`, the judge-model mapping left out of the profile: the guard
    recomputed the judge's family as its model id and accepted a scorer of family `Claude`. Decisions 190 and 235 supersede the
    first fix (trust the stored family): the family is always recomputed from the model id (an omitted entry is the id itself)
    and a stored family that is neither that nor the id is a conflict, refused."""
    labels = labels_by("claude-x", "Claude")
    with pytest.raises(SilverError, match="recorded with family 'Claude'"):
        keyword_for_scorer(labels, ["new-scorer"], {"new-scorer": "Claude"})
    with pytest.raises(SameFamilyError):  # also with the mapping present and consistent
        keyword_for_scorer(labels, ["new-scorer"], {"new-scorer": "Claude", "claude-x": "Claude"})
    assert keyword_for_scorer(labels, ["new-scorer"], {"new-scorer": "Other", "claude-x": "Claude"})


@pytest.mark.parametrize("stored", [None, "", 7])
def test_labels_without_a_stored_family_are_refused_never_guessed(stored: Any) -> None:
    labels = labels_by("m")
    for r in labels.labels:
        for j in r["judges"]:
            if stored is None:
                del j["family"]
            else:
                j["family"] = stored
    with pytest.raises(SilverError, match="recorded with family"):
        keyword_for_scorer(labels, ["siglip"], {"m": "m", "siglip": "siglip"})


def test_a_stored_family_that_differs_from_the_profiles_is_refused() -> None:
    with pytest.raises(SilverError, match="import the judgments again"):
        keyword_for_scorer(labels_by("m", "old"), ["siglip"], {"m": "new", "siglip": "siglip"})
    with pytest.raises(
        SilverError, match="recorded with family 'old'"
    ):  # an unmapped id is its own family `m`
        keyword_for_scorer(labels_by("m", "old"), ["siglip"], {})


def test_the_answer_schema_values_are_the_code_values() -> None:
    schema = json.loads(
        (REPO / "contracts" / "schemas" / "keyword_visibility_answer.v0.schema.json").read_text(
            encoding="utf-8"
        )
    )
    answer = schema["properties"]["judgments"]["items"]["properties"]["answers"]["items"]["properties"]
    assert schema["$id"] == "keyword_visibility_answer.v0"
    assert answer["value"]["enum"] == list(VALUES)


def test_the_table_schemas_are_the_contracts() -> None:
    from schema_helpers import row_schema

    meta = {"$schema", "$id", "title", "$comment"}
    for name, table in (
        ("keyword_judgment.v0", JUDGMENT_SCHEMA),
        ("keyword_agent_label.v0", KEYWORD_LABELS_SCHEMA),
        ("keyword_agent_excluded.v1", KEYWORD_EXCLUDED_SCHEMA),
    ):
        loaded = json.loads(
            (REPO / "contracts" / "schemas" / f"{name}.schema.json").read_text(encoding="utf-8")
        )
        assert loaded["$id"] == name
        assert {k: v for k, v in loaded.items() if k not in meta} == row_schema(table)


# ---- properties of the answer validator and of the resolution ------------------------------------------------------------
class _P:
    agent, model, effort = "P", "m", "low"


def _batch_table() -> pa.Table:
    rows = [
        {
            "batch_id": "1",
            "sheet_index": i + 1,
            "source_id": "s",
            "relative_path": f"f/{i}.jpg",
            "split": "dev",
            "folder": "f",
            "keywords": words,
            "exclude_agents": [],
            "keyword_run_id": "r",
            "sheet_file": "review/r/keyword-1.png",
            "sheet_sha256": "sha256:sheet",
            "content_id": f"sha256:{i}",
        }
        for i, words in enumerate([["a", "b"], ["c"], ["d", "e", "f"]])
    ]
    from curation.ground_truth.keyword_review import KEYWORD_BATCH_SCHEMA

    return pa.Table.from_pylist(rows, schema=KEYWORD_BATCH_SCHEMA)


SIZES = [2, 1, 3]


@given(st.lists(st.sampled_from(VALUES), min_size=6, max_size=6))
def test_a_complete_answer_gives_one_row_per_keyword_with_the_given_value(vals: list[str]) -> None:
    flat = iter(vals)
    answer = {
        "batch_id": "1",
        "binding": "b" * 16,
        "judgments": [
            {
                "sheet_index": i + 1,
                "answers": [{"keyword_index": k, "value": next(flat)} for k in range(n)],
            }
            for i, n in enumerate(SIZES)
        ],
    }
    rows = judgment_rows(
        answer,
        _batch_table(),
        _P(),  # type: ignore[arg-type]
        prompt_id="p",
        prompt_hash="h",
        judged_at=FIXED,
        family="fam",
        binding="b" * 16,
    )
    assert [r["value"] for r in rows] == vals
    assert {r["family"] for r in rows} == {"fam"} and [r["content_id"] for r in rows][:2] == ["sha256:0"] * 2
    assert [(r["sheet_index"], r["keyword_index"]) for r in rows] == [
        (i + 1, k) for i, n in enumerate(SIZES) for k in range(n)
    ]


@given(
    st.integers(0, 2),
    st.sampled_from(["drop_item", "extra_item", "drop_keyword", "extra_keyword", "dup_keyword"]),
)
def test_an_answer_that_does_not_cover_exactly_the_batch_is_refused(item: int, how: str) -> None:
    judgments: list[dict[str, Any]] = [
        {"sheet_index": i + 1, "answers": [{"keyword_index": k, "value": "visible"} for k in range(n)]}
        for i, n in enumerate(SIZES)
    ]
    if how == "drop_item":
        del judgments[item]
    elif how == "extra_item":
        judgments.append({"sheet_index": 9, "answers": [{"keyword_index": 0, "value": "visible"}]})
    elif how == "drop_keyword":
        judgments[item]["answers"].pop()
        if not judgments[item]["answers"]:
            judgments[item]["answers"].append({"keyword_index": 5, "value": "visible"})
    elif how == "extra_keyword":
        judgments[item]["answers"].append({"keyword_index": 7, "value": "visible"})
    else:
        judgments[item]["answers"].append(dict(judgments[item]["answers"][0]))
    with pytest.raises(AnswerError):
        judgment_rows(
            {"batch_id": "1", "binding": "b" * 16, "judgments": judgments},
            _batch_table(),
            _P(),  # type: ignore[arg-type]
            prompt_id="p",
            prompt_hash="h",
            judged_at=FIXED,
            family="fam",
            binding="b" * 16,
        )


@given(st.lists(st.sampled_from(VALUES), max_size=4), st.integers(1, 4))
def test_the_resolution_rule(given_values: list[str], minimum: int) -> None:
    got = resolve(given_values, minimum)
    if len(given_values) < minimum:
        assert got == REASON_NOT_JUDGED
    elif UNSURE in given_values:
        assert got == REASON_UNSURE
    elif len(set(given_values)) > 1:
        assert got == REASON_DISAGREE
    else:
        assert got is None and len(set(given_values)) == 1


def test_a_denied_tool_call_fails_the_sheet_through_the_configured_envelope(root: Path) -> None:
    """T-REVRUN: the keyword judge reads through the same `pick`, so the provider's `envelope` applies to it too."""
    store, log = exported(root), root / "calls.log"
    envelope = {
        "status_key": "status",
        "ok_values": ["SUCCESS"],
        "denied_key": "denied_actions",
        "denied_absent": "ignore",
    }
    guarded = provider("A", "env_denied", log, answer_key="response", envelope=envelope)
    report = judge(store, root, {"A": guarded})
    assert set(report.failed.values()) == {"envelope_denied"} and judgment_files(store, PREFIX) == {}
    unguarded = provider("A", "env_denied", log, answer_key="response")  # no envelope configured: not checked
    assert judge(store, root, {"A": unguarded}).failed == {}


def test_a_stderr_text_named_by_the_provider_fails_the_sheet(root: Path) -> None:
    """T-P3B: the keyword judge applies the provider's `stderr_fail_text` like the S8 runner does."""
    store, log = exported(root), root / "calls.log"
    flagged = provider("A", "stderr_partial", log, stderr_fail_text="partial output")
    report = judge(store, root, {"A": flagged})
    assert report.failed and set(report.failed.values()) == {"stderr_reported"}
    assert judgment_files(store, PREFIX) == {}
    assert judge(store, root, {"A": provider("A", "stderr_partial", log)}).failed == {}  # null: not checked
