"""The silver disagreement judge and import (T-022c, R-007, R-034, decision 177): sheets -> agent CLI -> judgments -> agent labels.
Every CLI is `silver_double.py`, a labelled TEST DOUBLE: no real agent CLI, network or GPU is touched."""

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
from s8_helpers import jpeg, set_in, values

from curation.ground_truth.errors import SameFamilyError, SilverError
from curation.ground_truth.silver_agent_labels import (
    AGENT_EXCLUDED_SCHEMA,
    AGENT_LABELS_SCHEMA,
    REASON_DISAGREE,
    REASON_NOT_JUDGED,
    REASON_UNSURE,
    agent_for_scorer,
    read_agent_labels,
)
from curation.ground_truth.silver_agent_labels import (
    import_silver_judgments as _import_silver_judgments,
)
from curation.ground_truth.silver_judge import (
    JUDGMENT_SCHEMA,
    UNSURE,
    agent_key,
    judgment_files,
    plan_silver_judge,
    run_silver_judge,
)
from curation.ground_truth.silver_prompt import FIELD_SPECS, OPTIONS
from curation.ground_truth.silver_review import export_silver_review
from curation.review import AgentSettings, ReviewRunError, ReviewSettings
from curation.review.export import _put_table, read_parquet
from curation.review.run import BUDGET_SPENT, NO_ELIGIBLE_PROVIDER, load_attempts
from curation.storage import Storage
from curation.storage.keys import WINDOWS_MAX_PATH_CHARS
from stage_helpers import open_store

REPO = Path(__file__).resolve().parents[2]
DOUBLE = Path(__file__).with_name("silver_double.py")
FIXED = datetime(2026, 11, 13, 9, 0, tzinfo=UTC)
RUN = "silver-run-a"
PREFIX = f"review/{RUN}"
TEACHER = "vlm:teacher"


# Longest path below `root` these tests write (a shard attempt key plus its temporary suffix, also under `root/second`),
# measured on Windows with `--basetemp` of growing length: the run with a 95 character root hit 261, so 166 is the tail.
LONGEST_TAIL_CHARS = 166  # test-only


@pytest.fixture
def root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A project root that is the shortest path pytest can give (the `mktemp` counter of its own prefix counts this file's
    tests only, where the shared review root grew to `r300` and `p` on top), refused early and plainly where Windows would refuse a shard key halfway through a
    test: the storage layer rejects any path over MAX_PATH (no long-path support), and a deep `--basetemp` or checkout
    pushes the longest silver shard key past it (the `StorageKeyError` of T-CIFIX-44's probe runs, not a hidden folder)."""
    root = tmp_path_factory.mktemp("j")
    room = WINDOWS_MAX_PATH_CHARS - LONGEST_TAIL_CHARS
    if sys.platform == "win32" and len(str(root)) > room:
        pytest.fail(
            f"the project root {str(root)!r} is {len(str(root))} characters; on Windows these tests need at most {room} "
            f"(MAX_PATH {WINDOWS_MAX_PATH_CHARS} minus a {LONGEST_TAIL_CHARS} character shard key): "
            "pass a shorter --basetemp or run from a shorter checkout path",
            pytrace=False,
        )
    return root


def project(root: Path, prompt: str = "silver_review_v0") -> Path:
    """A project root holding the repository's real silver answer schema and prompt (the runner reads both from the root)."""
    (root / "contracts" / "schemas").mkdir(parents=True, exist_ok=True)
    (root / "prompts").mkdir(exist_ok=True)
    shutil.copy(
        REPO / "contracts" / "schemas" / "silver_review_answer.v0.schema.json", root / "contracts" / "schemas"
    )
    shutil.copy(REPO / "prompts" / "silver_review_v0.md", root / "prompts" / f"{prompt}.md")
    return root


def provider(
    who: str, mode: str, log: Path, pick: str = "first", dump: Path | None = None, **over: Any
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


def silver_agents(
    root: Path, providers: dict[str, dict[str, Any]], prompt: str = "silver_review_v0"
) -> AgentSettings:
    block = {
        "prompt_id": "unused_s8_prompt",
        "work_dir": "work",
        "max_capture_bytes": 100000,
        "kill_wait_s": 10,
        "providers": providers,
    }
    vals = set_in(set_in(values(), "review.agents", block), "review.silver_judge", {"prompt_id": prompt})
    return AgentSettings.from_values(vals, root, silver=True)


def item(path: str, name: str, forward: str, reverse: str, split: str = "dev") -> dict[str, Any]:
    return {
        "source_id": "s1",
        "relative_path": path,
        "split": split,
        "keywords": ["kw"],
        "field": name,
        "answer_forward": forward,
        "answer_reverse": reverse,
        "reason": "order_disagreement",
        "annotator": TEACHER,
        "silver_run_id": RUN,
    }


ITEMS = [
    item("f/0.jpg", "blur", "none", "mild"),
    item("f/0.jpg", "watermark", "slight", "none"),
    item("f/1.jpg", "blur", "none", "mild", "test"),
    item("f/2.jpg", "image_type", "other", "document"),
]


def exported(root: Path, items: list[dict[str, Any]] | None = None, batch_size: int = 2) -> Storage:
    """The silver run's sheets exported (two images per sheet: sheet 1 holds f/0 and f/1, sheet 2 holds f/2)."""
    store = open_store(root)
    review = ReviewSettings.from_values(set_in(values(), "review.batch_size", batch_size))
    export_silver_review(store, review, RUN, items or ITEMS, lambda source, path: jpeg())
    return store


# decision 190: a family is only what the map says, so the test providers' models are mapped one family each
OWN_FAMILIES = {f"model-{who}": f"model-{who}" for who in "ABCDEF"}


def judge(store: Storage, root: Path, providers: dict[str, dict[str, Any]], **kw: Any) -> Any:
    return run_silver_judge(
        store,
        silver_agents(root, providers),
        RUN,
        project_root=project(root),
        families=OWN_FAMILIES,
        now=lambda: FIXED,
        **kw,
    )


def import_silver_judgments(store: Storage, run_id: str, items: Any) -> Any:
    return _import_silver_judgments(store, run_id, items, OWN_FAMILIES)


def rows_of(store: Storage, n: int, who: str) -> list[dict[str, Any]]:
    return list(read_parquet(store, f"{PREFIX}/silver-verdicts-{n}-{agent_key(who)}.parquet").to_pylist())


# ---- the judge ------------------------------------------------------------------------------------------------------------
def test_each_sheet_is_judged_and_every_row_carries_its_provenance(root: Path) -> None:
    store, log = exported(root), root / "calls.log"
    report = judge(store, root, {"A": provider("A", "ok", log)})
    assert (report.answered, report.already_answered, report.failed, report.not_run) == ([1, 2], [], {}, {})
    assert sorted(recorded(log)) == ["A 1", "A 2"]
    prompt_hash = hashlib.sha256((REPO / "prompts" / "silver_review_v0.md").read_bytes()).hexdigest()
    rows = rows_of(store, 1, "A")
    assert [(r["source_id"], r["relative_path"], r["field"], r["value"]) for r in rows] == [
        ("s1", "f/0.jpg", "blur", "none"),
        ("s1", "f/0.jpg", "watermark", "none"),
        ("s1", "f/1.jpg", "blur", "none"),
    ]
    first = rows[0]
    assert (first["agent"], first["model"], first["effort"], first["prompt_id"], first["prompt_hash"]) == (
        "A",
        "model-A",
        "low",
        "silver_review_v0",
        prompt_hash,
    )
    assert (
        first["batch_id"],
        first["sheet_index"],
        first["sheet_file"],
        first["silver_run_id"],
        first["split"],
    ) == (
        "1",
        1,
        f"{PREFIX}/silver-1.png",
        RUN,
        "dev",
    )
    assert first["schema_id"] == "silver_review_answer.v0" and first["judged_at"] == FIXED.isoformat()
    assert read_parquet(store, f"{PREFIX}/silver-verdicts-1-{agent_key('A')}.parquet").schema.equals(
        JUDGMENT_SCHEMA, check_metadata=False
    )


def test_the_question_names_the_fields_and_options_but_never_the_teachers_answers(root: Path) -> None:
    store, log, dump = exported(root), root / "calls.log", root / "dump"
    judge(store, root, {"A": provider("A", "ok", log, dump=dump)})
    batch = json.loads((root / "dump-1").read_text(encoding="utf-8"))
    assert set(batch) == {"batch_id", "binding", "sheet_image", "items"}
    first = batch["items"][0]
    assert set(first) == {"sheet_index", "fields"}
    assert [f["field"] for f in first["fields"]] == ["blur", "watermark"]
    for f in first["fields"]:
        assert set(f) == {"field", "question", "options"} and f["options"] == list(OPTIONS[f["field"]])
    assert "answer_forward" not in json.dumps(batch) and "order_disagreement" not in json.dumps(batch)


def test_a_rerun_sends_nothing_because_the_verdict_files_answer_the_sheets(root: Path) -> None:
    store, log = exported(root), root / "calls.log"
    judge(store, root, {"A": provider("A", "ok", log)})
    report = judge(store, root, {"A": provider("A", "ok", log)})
    assert (report.answered, report.already_answered, report.calls) == ([], [1, 2], {})
    assert len(recorded(log)) == 2


def test_the_silver_records_do_not_mix_with_the_s8_dispatch_records(root: Path) -> None:
    store, log = exported(root), root / "calls.log"
    judge(store, root, {"A": provider("A", "ok", log)})
    assert len(load_attempts(store, PREFIX, "dispatch-silver")) == 2 and load_attempts(store, PREFIX) == {}


@pytest.mark.parametrize(
    ("mode", "code"),
    [
        ("other_field", "answer_mismatch"),
        ("missing_field", "answer_mismatch"),
        ("twice_field", "answer_mismatch"),
        ("wrong_batch", "answer_mismatch"),
        ("no_json", "no_json"),
        ("exit1", "nonzero_exit"),
    ],
)
def test_an_unusable_answer_fails_the_sheet_and_writes_no_judgment(root: Path, mode: str, code: str) -> None:
    store, log = exported(root), root / "calls.log"
    report = judge(store, root, {"A": provider("A", mode, log)})
    assert report.failed == {1: code, 2: code} or report.failed == {
        1: code
    }  # sheet 2 has one field: some modes cannot break it
    assert judgment_files(store, PREFIX) == {} or set(judgment_files(store, PREFIX)) <= {2}


def test_unsure_is_a_judgment_not_a_failure(root: Path) -> None:
    store, log = exported(root), root / "calls.log"
    report = judge(store, root, {"A": provider("A", "unsure", log)})
    assert report.answered == [1, 2] and {r["value"] for r in rows_of(store, 1, "A")} == {UNSURE}


def test_the_teacher_family_never_judges_its_own_sheet_by_agent_or_alias(root: Path) -> None:
    store, log = exported(root), root / "calls.log"
    report = judge(store, root, {"T": provider(TEACHER, "ok", log)})
    assert report.not_run == {NO_ELIGIBLE_PROVIDER: [1, 2]} and recorded(log) == []
    report = judge(store, root, {"T": provider("claude-x", "ok", log, annotator_aliases=[TEACHER])})
    assert report.not_run == {NO_ELIGIBLE_PROVIDER: [1, 2]} and recorded(log) == []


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
    lines = plan_silver_judge(
        store, silver_agents(project(root), {"A": provider("A", "ok", log, call_budget=1)}), RUN
    )
    text = "\n".join(lines)
    assert "2 sheet(s)" in text and "2 call(s) needed" in text and "would send 1 now" in text
    assert recorded(log) == [] and load_attempts(store, PREFIX, "dispatch-silver") == {}


# ---- a second judge later -------------------------------------------------------------------------------------------------
def test_a_second_judge_added_later_judges_every_sheet_once_and_the_first_is_not_called_again(
    root: Path,
) -> None:
    store, log = exported(root), root / "calls.log"
    judge(store, root, {"A": provider("A", "ok", log)})
    report = judge(store, root, {"A": provider("A", "ok", log), "B": provider("B", "ok", log, pick="last")})
    assert report.answered == [1, 2] and report.calls == {"B": 2}
    assert sorted(recorded(log)) == ["A 1", "A 2", "B 1", "B 2"]
    assert set(judgment_files(store, PREFIX)[1]) == {agent_key("A"), agent_key("B")}


def test_two_judges_that_agree_make_a_label_and_two_that_differ_exclude_the_field(root: Path) -> None:
    store, log = exported(root), root / "calls.log"
    judge(store, root, {"A": provider("A", "ok", log), "B": provider("B", "ok", log, pick="first")})
    report = import_silver_judgments(store, RUN, ITEMS)
    assert report.labels == 4 and report.excluded == {} and report.judges == ["A", "B"]
    labels = read_agent_labels(store, RUN).labels
    assert all([j["agent"] for j in r["judges"]] == ["A", "B"] for r in labels)
    store2 = exported(root / "second")
    judge(
        store2, root / "second", {"A": provider("A", "ok", log), "B": provider("B", "ok", log, pick="last")}
    )
    report = import_silver_judgments(store2, RUN, ITEMS)
    assert report.labels == 0 and report.excluded == {REASON_DISAGREE: 4}


# ---- the import -----------------------------------------------------------------------------------------------------------
def test_one_judge_makes_labels_with_provenance_and_the_import_is_idempotent(root: Path) -> None:
    store, log = exported(root), root / "calls.log"
    judge(store, root, {"A": provider("A", "ok", log)})
    report = import_silver_judgments(store, RUN, ITEMS)
    assert (report.labels, report.excluded, report.judgments, report.judgment_files, report.resumed) == (
        4,
        {},
        4,
        2,
        False,
    )
    got = read_agent_labels(store, RUN)
    assert (
        got.record["judges"][0]["agent"] == "A" and got.record["labels"] == 4 and got.record["excluded"] == {}
    )
    row = next(r for r in got.labels if r["field"] == "watermark")
    assert (row["relative_path"], row["value"], row["sheet_index"], row["batch_id"], row["split"]) == (
        "f/0.jpg",
        "none",
        1,
        "1",
        "dev",
    )
    assert row["judges"][0] == {
        "agent": "A",
        "model": "model-A",
        "family": "model-A",
        "effort": "low",
        "prompt_id": "silver_review_v0",
        "prompt_hash": hashlib.sha256((REPO / "prompts" / "silver_review_v0.md").read_bytes()).hexdigest(),
    }
    assert row["sheet_file"] == f"{PREFIX}/silver-1.png"
    assert import_silver_judgments(store, RUN, ITEMS).resumed is True


def test_unsure_and_unjudged_fields_are_excluded_and_counted_never_labels(root: Path) -> None:
    store, log = exported(root), root / "calls.log"
    judge(
        store, root, {"A": provider("A", "unsure", log, call_budget=1)}
    )  # sheet 1 unsure, sheet 2 never judged
    report = import_silver_judgments(store, RUN, ITEMS)
    assert report.labels == 0 and report.excluded == {REASON_UNSURE: 3, REASON_NOT_JUDGED: 1}
    got = read_agent_labels(store, RUN)
    assert got.labels == [] and sorted(r["reason"] for r in got.excluded) == [
        REASON_NOT_JUDGED,
        *[REASON_UNSURE] * 3,
    ]


def test_an_item_no_sheet_holds_is_counted_as_not_judged(root: Path) -> None:
    store, log = exported(root), root / "calls.log"
    judge(store, root, {"A": provider("A", "ok", log)})
    extra = [*ITEMS, item("f/9.jpg", "blur", "none", "mild")]
    report = import_silver_judgments(store, RUN, extra)
    assert report.not_exported == 1 and report.excluded == {REASON_NOT_JUDGED: 1} and report.labels == 4


def test_reading_before_any_import_is_refused_never_read_as_empty(root: Path) -> None:
    store = exported(root)
    with pytest.raises(SilverError, match="no imported agent judgments"):
        read_agent_labels(store, RUN)


def test_an_import_without_sheets_is_refused(root: Path) -> None:
    with pytest.raises(SilverError, match="no silver batch"):
        import_silver_judgments(open_store(root), RUN, ITEMS)


def test_sheets_that_are_not_the_runs_disagreements_are_refused(root: Path) -> None:
    store = exported(root)
    with pytest.raises(SilverError, match="is not a disagreement of silver run"):
        import_silver_judgments(store, RUN, ITEMS[:-1])
    with pytest.raises(SilverError, match="is not a disagreement of silver run"):
        import_silver_judgments(store, RUN, [*ITEMS[:-1], item("f/2.jpg", "image_type", "other", "logo")])


def tamper(store: Storage, n: int, who: str, change: Any) -> None:
    key = f"{PREFIX}/silver-verdicts-{n}-{agent_key(who)}.parquet"
    rows = change(read_parquet(store, key).to_pylist())
    _put_table(store, key, pa.Table.from_pylist(rows, schema=JUDGMENT_SCHEMA))


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda rows: [{**rows[0], "value": "nonsense"}, *rows[1:]], "is not an option of blur"),
        (lambda rows: [{**rows[0], "agent": TEACHER}, *rows[1:]], "does not name the one agent"),
        (lambda rows: rows[:-1], "does not cover its batch"),
        (lambda rows: [*rows, rows[0]], "is judged twice"),
        (
            lambda rows: [{**rows[0], "field": "compression"}, *rows[1:]],
            "is not an image and field of batch 1",
        ),
        (lambda rows: [{**rows[0], "sheet_index": 7}, *rows[1:]], "does not carry its batch row"),
        (lambda rows: [{**rows[0], "schema_id": "other.v9"}, *rows[1:]], "is not 'silver_review_answer.v0'"),
    ],
)
def test_a_judgment_that_does_not_match_its_batch_is_refused_and_never_repaired(
    root: Path, change: Any, message: str
) -> None:
    store, log = exported(root), root / "calls.log"
    judge(store, root, {"A": provider("A", "ok", log)})
    tamper(store, 1, "A", change)
    with pytest.raises(SilverError, match=message):
        import_silver_judgments(store, RUN, ITEMS)


def test_a_judge_named_in_exclude_agents_is_refused_at_import_even_if_a_file_exists(root: Path) -> None:
    store, log = exported(root), root / "calls.log"
    judge(store, root, {"A": provider("A", "ok", log)})
    key = f"{PREFIX}/silver-verdicts-1-{agent_key(TEACHER)}.parquet"
    rows = [{**r, "agent": TEACHER} for r in rows_of(store, 1, "A")]
    _put_table(store, key, pa.Table.from_pylist(rows, schema=JUDGMENT_SCHEMA))
    with pytest.raises(SilverError, match=r"in the exclude_agents of .* \(R-007\)"):
        import_silver_judgments(store, RUN, ITEMS)


def test_a_case_or_space_variant_of_the_teacher_family_is_barred_at_import_and_in_the_plan(
    root: Path,
) -> None:
    store, log = exported(root), root / "calls.log"
    variant = f" {TEACHER.upper()} "
    plan = "\n".join(
        plan_silver_judge(store, silver_agents(project(root), {"V": provider(variant, "ok", log)}), RUN)
    )
    assert "eligible []" in plan and "2 call(s) needed" not in plan
    judge(store, root, {"A": provider("A", "ok", log)})
    key = f"{PREFIX}/silver-verdicts-1-{agent_key(variant)}.parquet"
    rows = [{**r, "agent": variant} for r in rows_of(store, 1, "A")]
    _put_table(store, key, pa.Table.from_pylist(rows, schema=JUDGMENT_SCHEMA))
    with pytest.raises(SilverError, match=r"in the exclude_agents of .* \(R-007\)"):
        import_silver_judgments(store, RUN, ITEMS)


def test_judgments_of_a_batch_that_does_not_exist_are_refused(root: Path) -> None:
    store, log = exported(root), root / "calls.log"
    judge(store, root, {"A": provider("A", "ok", log)})
    rows = rows_of(store, 1, "A")
    _put_table(
        store,
        f"{PREFIX}/silver-verdicts-9-{agent_key('A')}.parquet",
        pa.Table.from_pylist(rows, schema=JUDGMENT_SCHEMA),
    )
    with pytest.raises(SilverError, match="batch 9, which does not exist"):
        import_silver_judgments(store, RUN, ITEMS)


def test_a_file_with_other_columns_is_refused(root: Path) -> None:
    store, log = exported(root), root / "calls.log"
    judge(store, root, {"A": provider("A", "ok", log)})
    key = f"{PREFIX}/silver-verdicts-1-{agent_key('A')}.parquet"
    _put_table(store, key, read_parquet(store, key).drop_columns(["evidence"]))
    with pytest.raises(SilverError, match="the columns are not the contract's"):
        import_silver_judgments(store, RUN, ITEMS)


# ---- the family guard and the contracts -----------------------------------------------------------------------------------
def labels_by(model: str) -> Any:
    from curation.ground_truth.silver_agent_labels import AgentLabels

    judge_row = {
        "agent": "a",
        "model": model,
        "family": model,
        "effort": None,
        "prompt_id": "p",
        "prompt_hash": "h",
    }
    return AgentLabels(RUN, [{"judges": [judge_row]}], [], {})


def test_a_judge_of_a_scorers_family_is_refused_and_another_family_passes() -> None:
    own = {"sonnet": "sonnet", "scorer-model": "scorer-model", "same": "same"}
    assert agent_for_scorer(labels_by("sonnet"), ["scorer-model"], own) == [
        {"judges": labels_by("sonnet").labels[0]["judges"]}
    ]
    with pytest.raises(SameFamilyError, match="R-007"):
        agent_for_scorer(
            labels_by("sonnet"), ["scorer-model"], {"sonnet": "sonnet", "scorer-model": "sonnet"}
        )
    with pytest.raises(SameFamilyError):
        agent_for_scorer(labels_by("same"), ["same"], own)
    # decision 235: an id with no entry is its own family (one warning), so another unmapped scorer passes
    assert agent_for_scorer(labels_by("sonnet"), ["scorer-model"], {}) == labels_by("sonnet").labels


def test_the_answer_schema_options_are_the_teacher_schemas() -> None:
    schema = json.loads(
        (REPO / "contracts" / "schemas" / "silver_review_answer.v0.schema.json").read_text(encoding="utf-8")
    )
    answer = schema["properties"]["judgments"]["items"]["properties"]["answers"]["items"]["properties"]
    assert schema["$id"] == "silver_review_answer.v0"
    assert set(answer["field"]["enum"]) == {name for name, _, _ in FIELD_SPECS if name != "concept"}
    union = {v for name, options, _ in FIELD_SPECS if name != "concept" for v in options}
    assert set(answer["value"]["enum"]) == union | {UNSURE}


def test_fresh_export_judge_seal_import_and_fit_join(root: Path) -> None:
    from curation.fit.soft_inputs import join_soft_data
    from curation.ground_truth.judgment_seal import seal_key

    store = exported(root)
    judge(store, root, {"A": provider("A", "ok", root / "calls.log")})
    key = f"{PREFIX}/silver-verdicts-1-{agent_key('A')}.parquet"
    assert store.backend.read(seal_key(key))
    import_silver_judgments(store, RUN, ITEMS)
    labels = agent_for_scorer(
        read_agent_labels(store, RUN), ["other-scorer"], {**OWN_FAMILIES, "other-scorer": "x"}
    )
    files = [
        {"source_id": "s1", "relative_path": f"f/{i}.jpg", "content_id": str(i), "status": "ok"}
        for i in range(3)
    ]
    joined = join_soft_data([], ITEMS, files, {}, {}, labels)
    assert joined.counts["agent_labels"] == 4
    assert next(dict(i.labels) for i in joined.images if i.content_id == "0")["blur"] == "none"


def test_changed_sheet_and_verdict_are_refused_even_on_resume(root: Path) -> None:
    from curation.ground_truth.silver_review import _put

    store = exported(root)
    judge(store, root, {"A": provider("A", "ok", root / "calls.log")})
    import_silver_judgments(store, RUN, ITEMS)
    tamper(store, 1, "A", lambda rows: [{**rows[0], "value": "mild"}, *rows[1:]])
    with pytest.raises(SilverError, match="judgment rows differ"):
        import_silver_judgments(store, RUN, ITEMS)
    sheet = read_parquet(store, f"{PREFIX}/silver-1.parquet").to_pylist()[0]["sheet_file"]
    _put(store, sheet, b"changed")
    with pytest.raises(SilverError, match="sheet bytes differ"):
        import_silver_judgments(store, RUN, ITEMS)


def test_missing_seal_and_missing_stored_family_are_refused(root: Path) -> None:
    from curation.ground_truth.judgment_seal import seal_key
    from curation.ground_truth.silver_review import _put

    store = exported(root)
    judge(store, root, {"A": provider("A", "ok", root / "calls.log")})
    key = f"{PREFIX}/silver-verdicts-1-{agent_key('A')}.parquet"
    _put(store, seal_key(key), b"{}")
    with pytest.raises(SilverError, match="seal file is not"):
        import_silver_judgments(store, RUN, ITEMS)
    labels = labels_by("model")
    del labels.labels[0]["judges"][0]["family"]
    with pytest.raises(SilverError, match="recorded with family None"):
        agent_for_scorer(labels, ["other"], {"model": "model", "other": "other"})


def test_silver_judge_stores_profile_family_and_refuses_changed_mapping(root: Path) -> None:
    store = exported(root)
    family = {"model-A": "family-A"}
    run_silver_judge(
        store,
        silver_agents(root, {"A": provider("A", "ok", root / "calls.log")}),
        RUN,
        project_root=project(root),
        families=family,
        now=lambda: FIXED,
    )
    assert {row["family"] for row in rows_of(store, 1, "A")} == {"family-A"}
    _import_silver_judgments(store, RUN, ITEMS, family)
    assert read_agent_labels(store, RUN).labels[0]["judges"][0]["family"] == "family-A"
    with pytest.raises(SilverError, match="family differs from profile"):
        _import_silver_judgments(store, RUN, ITEMS, {"model-A": "different"})


def test_sheet_identity_refuses_mixed_and_missing_evidence() -> None:
    from hypothesis import given
    from hypothesis import strategies as st

    from curation.ground_truth.silver_judge import sheet_identity

    @given(st.text(min_size=1), st.text(min_size=1), st.text(min_size=1))
    def check(key: str, digest: str, other: str) -> None:
        row = {"sheet_file": key, "sheet_sha256": digest}
        assert sheet_identity([row, row]) == (key, digest)
        with pytest.raises(SilverError):
            sheet_identity([row, {"sheet_file": key, "sheet_sha256": digest + other}])
        with pytest.raises(SilverError):
            sheet_identity([{"sheet_file": key}])

    check()


def test_the_table_schemas_are_the_contracts() -> None:
    from schema_helpers import row_schema

    meta = {"$schema", "$id", "title", "$comment"}
    for name, table in (
        ("silver_judgment.v0", JUDGMENT_SCHEMA),
        ("silver_agent_label.v0", AGENT_LABELS_SCHEMA),
        ("silver_agent_excluded.v0", AGENT_EXCLUDED_SCHEMA),
    ):
        loaded = json.loads(
            (REPO / "contracts" / "schemas" / f"{name}.schema.json").read_text(encoding="utf-8")
        )
        assert loaded["$id"] == name
        assert {k: v for k, v in loaded.items() if k not in meta} == row_schema(table)


def test_a_denied_tool_call_fails_the_sheet_through_the_configured_envelope(root: Path) -> None:
    """T-REVRUN: the silver judge reads through the same `pick`, so the provider's `envelope` applies to it too."""
    store, log = exported(root), root / "calls.log"
    envelope = {
        "status_key": "status",
        "ok_values": ["SUCCESS"],
        "denied_key": "denied_actions",
        "denied_absent": "ignore",
    }
    guarded = provider("A", "env_denied", log, answer_key="response", envelope=envelope)
    report = judge(store, root, {"A": guarded})
    assert report.failed and set(report.failed.values()) == {"envelope_denied"}
    assert judgment_files(store, PREFIX) == {}
    unguarded = provider("A", "env_denied", log, answer_key="response")  # no envelope configured: not checked
    assert judge(store, root, {"A": unguarded}).failed == {}


def test_a_stderr_text_named_by_the_provider_fails_the_sheet(root: Path) -> None:
    """T-P3B: the silver judge applies the provider's `stderr_fail_text` like the S8 runner does."""
    store, log = exported(root), root / "calls.log"
    flagged = provider("A", "stderr_partial", log, stderr_fail_text="partial output")
    report = judge(store, root, {"A": flagged})
    assert report.failed and set(report.failed.values()) == {"stderr_reported"}
    assert judgment_files(store, PREFIX) == {}
    assert judge(store, root, {"A": provider("A", "stderr_partial", log)}).failed == {}  # null: not checked
