"""The verdict import: idempotent, order independent, every refusal names its file, and the whole loop (export, judge, import,
decide) resolves the queue."""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest
from hypothesis import given
from hypothesis import strategies as st
from s8_helpers import MemInputs, jpeg, settings, values, world

import curation.decode
from curation.decision import DecisionInputError, run_decisions
from curation.decision.errors import DecisionConfigError
from curation.decision.verdicts import JUDGE_SCHEMA, panel
from curation.review import ImportReport, ReviewSettings, export_review, import_verdicts
from curation.review.export import read_parquet
from curation.storage import Storage, shard_id_for
from curation.storage.tables import write_parquet
from stage_helpers import open_store

D = settings()
RS = ReviewSettings.from_values(values())


@pytest.fixture(autouse=True)
def thumbnails(monkeypatch: pytest.MonkeyPatch) -> None:
    """TEST DOUBLE of `curation.decode.read_thumbnail`."""
    monkeypatch.setattr(curation.decode, "read_thumbnail", lambda store, shard, offset: ("m.jpg", jpeg()))


def judged(path: str, verdict: str = "keep", tags: list[str] | None = None, **kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "occurrence_id": {"source_id": "a" if path.startswith("dogs") else "f", "relative_path": path},
        "batch_id": "1",
        "verdict": verdict,
        "tags": tags if tags is not None else (["Dog"] if verdict == "keep" else []),
        "source": "agent",
        "agent": "judge-1",
        "model": "m",
        "effort": "low",
        "prompt_id": "p1",
        "reason": "looks like a dog",
        "reviewed_at": "2026-11-12T10:00:00+00:00",
    }
    base.update(kw)
    return base


def put(store: Storage, key: str, rows: list[dict[str, Any]], schema: pa.Schema = JUDGE_SCHEMA) -> None:
    writer = store.open_writer(key)
    write_parquet(writer, pa.Table.from_pylist(rows, schema=schema))
    writer.commit()


def ready(root: Path, **gt: Any) -> tuple[Storage, MemInputs]:
    store, w = open_store(root), world()
    run_decisions(store, D, w, run_id="r1")
    export_review(store, D, RS, w, "run-a", **gt)
    return store, w


def reviews_bytes(store: Storage) -> bytes:
    state = store.read_state("agent_reviews", shard_id_for("agent_reviews", "all"))
    assert state is not None
    return store.read_listed(
        state, next(f.key for f in state.files if f.key.endswith("agent_reviews.parquet"))
    )


def stored(store: Storage) -> list[dict[str, Any]]:
    state = store.read_state("agent_reviews", shard_id_for("agent_reviews", "all"))
    assert state is not None
    return list(
        store.read_table(
            state, next(f.key for f in state.files if f.key.endswith("agent_reviews.parquet"))
        ).to_pylist()
    )


def test_the_loop_export_judge_import_decide_resolves_the_queue(root: Path) -> None:
    store, w = ready(root)
    put(store, "review/run-a/verdicts-1.parquet", [judged("dogs/2.jpg"), judged("free/2.jpg", "reject", [])])
    report = import_verdicts(store, D, RS, w, "run-a")
    assert isinstance(report, ImportReport) and report.committed and (report.n_rows, report.n_new) == (2, 2)
    rows = stored(store)
    assert [(r["occurrence_id"]["relative_path"], r["verdict"], r["tags"], r["run_id"]) for r in rows] == [
        ("dogs/2.jpg", "keep", ["Dog"], "run-a"),
        ("free/2.jpg", "reject", [], "run-a"),
    ]
    batch_digest = set(read_parquet(store, "review/run-a/batch-1.parquet")["inputs_digest"].to_pylist())
    assert {r["inputs_digest"] for r in rows} == batch_digest and len(
        batch_digest
    ) == 1  # copied from the batch
    w.verdict_rows, w.digest = rows, "g1+v"
    run_decisions(store, D, w, run_id="r2")
    out = {k[1]: v for k, v in _outcomes(store, w).items()}
    # decision 375: a lone agent reject never removes; it waits for a second judge
    assert out["dogs/2.jpg"] == ("keep", ["Dog"]) and out["free/2.jpg"][0] == "review"
    second = {**rows[1], "agent": "judge-2", "reviewed_at": "2026-11-12T10:30:00+00:00"}  # another family
    w.verdict_rows, w.digest = [*rows, second], "g1+v2"
    run_decisions(store, D, w, run_id="r3")
    out = {k[1]: v for k, v in _outcomes(store, w).items()}
    assert out["dogs/2.jpg"] == ("keep", ["Dog"]) and out["free/2.jpg"] == ("reject", [])
    assert export_review(store, D, RS, w, "run-a").items == 0  # nothing left to send


def _outcomes(store: Storage, w: MemInputs) -> dict[tuple[str, str], tuple[str, list[str]]]:
    from curation.decision.run import shard_id

    out = {}
    for ref in w.shards():
        state = store.read_state("decisions", shard_id(ref))
        assert state is not None
        key = next(f.key for f in state.files if f.key.endswith("decisions.parquet"))
        for r in store.read_table(state, key).to_pylist():
            out[(r["occurrence_id"]["source_id"], r["occurrence_id"]["relative_path"])] = (
                r["outcome"],
                r["tags"],
            )
    return out


def test_importing_the_same_files_twice_commits_nothing_the_second_time(root: Path) -> None:
    store, w = ready(root)
    put(store, "review/run-a/verdicts-1.parquet", [judged("dogs/2.jpg")])
    assert import_verdicts(store, D, RS, w, "run-a").committed
    first = reviews_bytes(store)
    state = store.read_state("agent_reviews", shard_id_for("agent_reviews", "all"))
    w.verdict_rows = stored(store)
    again = import_verdicts(store, D, RS, w, "run-a")
    assert (again.committed, again.n_new) == (False, 0)
    assert reviews_bytes(store) == first
    assert store.read_state("agent_reviews", shard_id_for("agent_reviews", "all")) == state


def test_the_files_in_any_order_give_the_same_bytes(tmp_path_factory: pytest.TempPathFactory) -> None:
    results = []
    for order in ((1, 2), (2, 1)):
        project = tmp_path_factory.mktemp("o") / "p"
        project.mkdir()
        store, w = ready(project)
        put(
            store,
            "review/run-a/verdicts-1.parquet",
            [judged("dogs/2.jpg", reviewed_at="2026-11-12T09:00:00+00:00")],
        )
        # a second batch of the same run holds the other item
        export_review(
            store,
            D,
            ReviewSettings.from_values(values() | {"review": {**values()["review"], "batch_size": 1}}),
            w,
            "run-b",
        )
        put(
            store,
            "review/run-b/verdicts-1.parquet",
            [judged("dogs/2.jpg", "reject", [], reviewed_at="2026-11-12T11:00:00+00:00")],
        )
        put(
            store,
            "review/run-b/verdicts-2.parquet",
            [judged("free/2.jpg", batch_id="2", tags=[], verdict="keep")],  # a free-style item has no keyword
        )
        for run in ("run-a", "run-b")[:: 1 if order == (1, 2) else -1]:
            import_verdicts(store, D, RS, w, run)
            w.verdict_rows = stored(store)
        results.append(hashlib.sha256(reviews_bytes(store)).hexdigest())
    assert results[0] == results[1]


def test_a_rejudged_file_with_a_later_date_replaces_the_verdict(root: Path) -> None:
    store, w = ready(root)
    put(store, "review/run-a/verdicts-1.parquet", [judged("dogs/2.jpg", "unsure", [])])
    import_verdicts(store, D, RS, w, "run-a")
    w.verdict_rows = stored(store)
    put(
        store,
        "review/run-a/verdicts-1.parquet",
        [judged("dogs/2.jpg", reviewed_at="2026-11-13T10:00:00+00:00")],
    )
    report = import_verdicts(store, D, RS, w, "run-a")
    assert report.committed and report.n_new == 1
    assert [(r["verdict"], r["tags"]) for r in stored(store)] == [("keep", ["Dog"])]


def test_tags_are_stored_in_the_runs_spelling_and_a_user_verdict_needs_no_agent(root: Path) -> None:
    store, w = ready(root)
    put(
        store,
        "review/run-a/user/verdicts-1.parquet",
        [judged("dogs/2.jpg", tags=["dog", "DOG"], source="user", agent=None)],
    )
    import_verdicts(store, D, RS, w, "run-a")
    assert [(r["tags"], r["source"], r["agent"]) for r in stored(store)] == [(["Dog"], "user", None)]


def test_user_folder_override_retains_the_agent_vote_and_reimports_idempotently(root: Path) -> None:
    store, w = ready(root)
    vals = values()
    vals["review"]["user_path"]["folder"] = "owner"
    rs = ReviewSettings.from_values(vals)
    agent_key = "review/run-a/verdicts-1.parquet"
    user_key = "review/run-a/owner/verdicts-1.parquet"
    put(store, agent_key, [judged("dogs/2.jpg", "reject")])
    put(store, "review/run-a/user/verdicts-1.parquet", [judged("free/2.jpg", "reject", source="user")])
    put(store, user_key, [judged("dogs/2.jpg", "reject", source="user", agent=None)])
    first = import_verdicts(store, D, rs, w, "run-a")
    assert (first.files, first.n_new) == ([agent_key, user_key], 2)
    w.verdict_rows = stored(store)
    (judges,) = panel(w.verdict_rows).values()
    assert [(j["source"], j["verdict"]) for j in judges] == [("user", "reject"), ("agent", "reject")]
    again = import_verdicts(store, D, rs, w, "run-a")
    assert not again.committed and again.n_new == 0


@pytest.mark.parametrize("in_agent_path", [True, False])
def test_source_mismatch_refuses_the_import_and_records_the_file(root: Path, in_agent_path: bool) -> None:
    store, w = ready(root)
    agent_key = "review/run-a/verdicts-1.parquet"
    user_key = "review/run-a/user/verdicts-1.parquet"
    if in_agent_path:
        key, declared, expected = agent_key, "user", "agent"
        # A mixed file is refused even after a valid row.
        put(store, key, [judged("dogs/2.jpg"), judged("free/2.jpg", "reject", source=declared)])
    else:
        key, declared, expected = user_key, "agent", "user"
        put(store, agent_key, [judged("dogs/2.jpg")])  # earlier valid file must not commit
        put(store, key, [judged("free/2.jpg", "reject")])
    with pytest.raises(DecisionInputError, match=f"source '{declared}' is refused") as refused:
        import_verdicts(store, D, RS, w, "run-a")
    record = read_parquet(store, "review/run-a/import-refusals.parquet").to_pylist()
    recorded_at = record[0].pop("refused_at")
    assert datetime.fromisoformat(recorded_at).utcoffset() == timedelta(0)
    assert record == [
        {
            "file": key,
            "expected_source": expected,
            "declared_source": declared,
            "reason": str(refused.value),
            "file_sha256": hashlib.sha256(store.backend.read(key)).hexdigest(),
        }
    ]
    for stage in ("agent_reviews", "audit_reviews"):
        assert store.read_state(stage, shard_id_for(stage, "all")) is None


@pytest.mark.parametrize(("configured", "present"), [("User", "user"), ("owner", "user")])
def test_listed_verdict_outside_configured_paths_is_reported_without_authority(
    root: Path, configured: str, present: str
) -> None:
    store, w = ready(root)
    vals = values()
    vals["review"]["user_path"]["folder"] = configured
    key = f"review/run-a/{present}/verdicts-1.parquet"
    put(store, key, [judged("dogs/2.jpg", "reject", source="user", agent=None)])
    report = import_verdicts(store, D, ReviewSettings.from_values(vals), w, "run-a")
    assert report.files == [] and stored(store) == []
    assert len(report.notes) == 1 and report.notes[0].endswith(key)


@pytest.mark.parametrize("legacy", [False, True])
def test_refusal_history_appends_and_success_keeps_it(root: Path, legacy: bool) -> None:
    store, w = ready(root)
    history_key = "review/run-a/import-refusals.parquet"
    key = "review/run-a/verdicts-1.parquet"
    user = judged("dogs/2.jpg", "reject", source="user", agent=None)
    put(store, key, [user])
    digest = hashlib.sha256(store.backend.read(key)).hexdigest()
    if legacy:
        row = dict(
            file=key, expected_source="agent", declared_source="user", reason="legacy", file_sha256=digest
        )
        writer = store.open_writer(history_key)
        write_parquet(writer, pa.Table.from_pylist([row]))
        writer.commit()
    for _ in range(2):
        with pytest.raises(DecisionInputError, match="source 'user' is refused"):
            import_verdicts(store, D, RS, w, "run-a")
    history = read_parquet(store, history_key).to_pylist()
    assert len(history) == 2 + legacy
    if legacy:
        assert history[0]["reason"] == "legacy" and history[0]["refused_at"] is None
    assert [row["file_sha256"] for row in history] == [digest] * len(history)
    assert all(datetime.fromisoformat(row["refused_at"]).utcoffset() == timedelta(0) for row in history[-2:])
    saved = store.backend.read(history_key)
    store.backend.delete(key)
    put(store, "review/run-a/user/verdicts-1.parquet", [user])
    report = import_verdicts(store, D, RS, w, "run-a")
    assert report.committed and report.n_rows == 1
    assert report.notes == [f"earlier source refusals are recorded in {history_key}"]
    assert store.backend.read(history_key) == saved


def test_legacy_user_file_requires_move_and_preserves_an_already_stored_row(root: Path) -> None:
    store, w = ready(root)
    user = judged("dogs/2.jpg", "reject", source="user", agent=None)
    w.verdict_rows = [
        {**user, "run_id": "run-a", "content_id": "c4", "inputs_digest": "old", "stage_hash": "old"}
    ]
    assert import_verdicts(store, D, RS, w, "run-a").committed
    initial = reviews_bytes(store)
    agent_key = "review/run-a/verdicts-1.parquet"
    put(store, agent_key, [user])
    with pytest.raises(DecisionInputError, match=r"Move legacy user verdict files to review/run-a/user/"):
        import_verdicts(store, D, RS, w, "run-a")
    assert reviews_bytes(store) == initial


def test_t025_only_the_user_folder_writes_receipts_and_a_resubmitted_legacy_row_is_vouched(
    root: Path,
) -> None:
    """T-025 fix round 1 F1: a stored legacy user row has no receipt; an agent-folder import writes none; re-submitting the
    same verdict through the user folder records one that vouches for the stored row, and `agent_reviews` is unchanged."""
    from curation.decision.verdicts import stored_key
    from curation.review.receipts import by_slot, read_receipts, vouched

    store, w = ready(root)
    user = judged("dogs/2.jpg", "reject", source="user", agent=None)
    # a legacy row imported earlier from this same batch: same batch digest (R1-2), an older stage hash
    [batch_digest] = set(read_parquet(store, "review/run-a/batch-1.parquet")["inputs_digest"].to_pylist())
    w.verdict_rows = [
        {**user, "run_id": "run-a", "content_id": "c4", "inputs_digest": batch_digest, "stage_hash": "old"}
    ]
    put(store, "review/run-a/verdicts-1.parquet", [judged("dogs/2.jpg")])  # an agent verdict, agent folder
    assert import_verdicts(store, D, RS, w, "run-a").committed
    assert read_receipts(store) == []
    initial = reviews_bytes(store)
    legacy = next(r for r in _reviews(store) if r["source"] == "user")
    assert not vouched(legacy, by_slot(read_receipts(store)), "review")
    put(store, "review/run-a/user/verdicts-1.parquet", [user])
    import_verdicts(store, D, RS, w, "run-a")
    [receipt] = read_receipts(store)
    assert receipt["review_kind"] == "review" and receipt["file"] == "review/run-a/user/verdicts-1.parquet"
    assert stored_key(receipt) == stored_key(legacy)
    assert reviews_bytes(store) == initial  # the import's own table and S8's input are unchanged
    assert vouched(legacy, by_slot(read_receipts(store)), "review")
    changed = {**legacy, "verdict": "keep", "tags": ["dogs"]}
    assert vouched(changed, by_slot(read_receipts(store)), "review") is False
    # R1-2: the same answer stored from another batch's evidence stays unverified
    assert vouched({**legacy, "inputs_digest": "old"}, by_slot(read_receipts(store)), "review") is False


def test_t025_r1_1_a_refused_import_publishes_no_receipt(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """R1-1: the production storage reader refuses an `agent_reviews` table written before `content_id`; the user-folder
    verdicts of that import were read and validated, yet no receipt is published. After the table is rebuilt, the same
    files import and the receipt is recorded."""
    from types import SimpleNamespace
    from typing import cast

    from curation.decision.inputs import StorageDecisionInputs
    from curation.decision.verdicts import REVIEWS_SCHEMA
    from curation.review.receipts import SHARD as RECEIPTS_SHARD
    from curation.review.receipts import STAGE as RECEIPTS_STAGE
    from curation.review.receipts import read_receipts

    store, w = ready(root)
    shard = shard_id_for("agent_reviews", "all")
    pre_content = pa.schema([f for f in REVIEWS_SCHEMA if f.name != "content_id"])
    with store.shard_writer("agent_reviews", shard, "sha256:old", "sha256:old") as writer:
        writer.write_parquet("agent_reviews.parquet", pa.Table.from_pylist([], schema=pre_content))
    old_state = store.read_state("agent_reviews", shard)
    # the production method on the real store (it reads only `self.store`); the rest of the inputs stay the world double
    production = cast(StorageDecisionInputs, SimpleNamespace(store=store))
    monkeypatch.setattr(w, "verdicts", lambda: StorageDecisionInputs.verdicts(production), raising=False)
    refused = judged("dogs/2.jpg", "reject", source="user", agent=None)
    put(store, "review/run-a/user/verdicts-1.parquet", [refused])
    with pytest.raises(DecisionInputError, match="no `content_id` column"):
        import_verdicts(store, D, RS, w, "run-a")
    assert store.read_state(RECEIPTS_STAGE, RECEIPTS_SHARD) is None and read_receipts(store) == []
    assert store.read_state("agent_reviews", shard) == old_state
    # control: with a current table the same import publishes the receipt
    with store.shard_writer("agent_reviews", shard, "sha256:new", "sha256:new") as writer:
        writer.write_parquet("agent_reviews.parquet", pa.Table.from_pylist([], schema=REVIEWS_SCHEMA))
    import_verdicts(store, D, RS, w, "run-a")
    assert [r["source"] for r in read_receipts(store)] == ["user"]


def _reviews(store: Storage) -> list[dict[str, Any]]:
    state = store.read_state("agent_reviews", shard_id_for("agent_reviews", "all"))
    assert state is not None
    key = next(f.key for f in state.files if f.key.endswith("agent_reviews.parquet"))
    rows: list[dict[str, Any]] = store.read_table(state, key).to_pylist()
    return rows


def test_a_number_alias_cannot_hide_a_misdeclared_source(root: Path) -> None:
    store, w = ready(root)
    key = "review/run-a/verdicts-01.parquet"
    put(store, key, [judged("dogs/2.jpg", "reject", source="user")])
    put(store, "review/run-a/verdicts-1.parquet", [judged("dogs/2.jpg")])
    with pytest.raises(DecisionInputError, match="source 'user' is refused"):
        import_verdicts(store, D, RS, w, "run-a")
    assert read_parquet(store, "review/run-a/import-refusals.parquet")["file"].to_pylist() == [key]
    assert store.read_state("agent_reviews", shard_id_for("agent_reviews", "all")) is None


def test_user_folder_is_required_in_runtime_settings() -> None:
    vals = values()
    del vals["review"]["user_path"]["folder"]
    with pytest.raises(DecisionConfigError, match=r"review\.user_path\.folder"):
        ReviewSettings.from_values(vals)


@given(
    st.sampled_from(["dispatch", "dispatch-keyword", "audit-report", "batch-1", "verdicts-7"]), st.booleans()
)
def test_user_folder_refuses_review_artifact_names(name: str, upper: bool) -> None:
    vals = values()
    vals["review"]["user_path"]["folder"] = name.upper() if upper else name
    with pytest.raises(DecisionConfigError, match=r"review\.user_path\.folder.*reserved"):
        ReviewSettings.from_values(vals)


@given(st.sampled_from([".", "/", "\\", ":"]), st.text(max_size=20))
def test_user_folder_refuses_nonportable_or_colliding_components(mark: str, rest: str) -> None:
    vals = values()
    vals["review"]["user_path"]["folder"] = f"a{mark}{rest}"
    with pytest.raises(DecisionConfigError, match=r"review\.user_path\.folder"):
        ReviewSettings.from_values(vals)


def test_a_file_with_no_verdict_files_imports_nothing(root: Path) -> None:
    store, w = ready(root)
    report = import_verdicts(store, D, RS, w, "run-a")
    assert (report.files, report.n_rows, report.committed) == (
        [],
        0,
        True,
    )  # an empty table is committed once
    w.verdict_rows = []
    assert not import_verdicts(store, D, RS, w, "run-a").committed


# ---- refusals ------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("rows", "message"),
    [
        ([judged("dogs/1.jpg")], "not in the batch"),
        ([judged("dogs/2.jpg"), judged("dogs/2.jpg")], "appears twice"),
        ([judged("dogs/2.jpg", batch_id="9")], "batch_id"),
        ([judged("dogs/2.jpg", "maybe", [])], "verdict 'maybe'"),
        ([judged("dogs/2.jpg", source="robot")], "source 'robot'"),
        ([judged("dogs/2.jpg", tags=["Unicorn"])], "not a keyword of this run"),
        ([judged("dogs/2.jpg", tags=[])], "at least one tag"),
        ([judged("dogs/2.jpg", agent=None)], "names its `agent`"),
        ([judged("dogs/2.jpg", reviewed_at="soon")], "ISO 8601"),
        ([judged("dogs/2.jpg", agent="annotator-x")], "answer key"),
    ],
)
def test_a_bad_verdict_file_is_refused_with_the_file_named(
    root: Path, rows: list[dict[str, Any]], message: str
) -> None:
    silver = {
        "occurrence_id": {"source_id": "a", "relative_path": "dogs/2.jpg"},
        "tier": "silver",
        "annotator": "annotator-x",
    }
    store, w = ready(root, labels_gt=pa.Table.from_pylist([silver]))
    put(store, "review/run-a/verdicts-1.parquet", rows)
    with pytest.raises(DecisionInputError, match=message) as err:
        import_verdicts(store, D, RS, w, "run-a")
    assert "verdicts-1.parquet" in str(err.value)
    assert (
        store.read_state("agent_reviews", shard_id_for("agent_reviews", "all")) is None
    )  # nothing was committed


def test_wrong_columns_a_missing_batch_and_unreadable_bytes_are_refused(root: Path) -> None:
    store, w = ready(root)
    schema = JUDGE_SCHEMA.remove(JUDGE_SCHEMA.get_field_index("reason"))
    put(
        store,
        "review/run-a/verdicts-1.parquet",
        [{k: v for k, v in judged("dogs/2.jpg").items() if k != "reason"}],
        schema,
    )
    with pytest.raises(DecisionInputError, match="columns must be exactly"):
        import_verdicts(store, D, RS, w, "run-a")
    put(store, "review/run-a/verdicts-1.parquet", [judged("dogs/2.jpg")])
    put(store, "review/run-a/verdicts-5.parquet", [judged("dogs/2.jpg")])
    with pytest.raises(DecisionInputError, match="no batch-5.parquet"):
        import_verdicts(store, D, RS, w, "run-a")
    writer = store.open_writer("review/run-a/verdicts-5.parquet")
    writer.write(b"junk")
    writer.commit()
    with pytest.raises(DecisionInputError):
        import_verdicts(store, D, RS, w, "run-a")


# ---- free-style items and the content a verdict judged (T-012 piece 3 fix round 1, F2 and F3) --------------------------------------
def test_a_keep_with_no_tags_is_accepted_for_an_item_whose_batch_row_lists_no_concept(root: Path) -> None:
    store, w = ready(root)
    put(store, "review/run-a/verdicts-1.parquet", [judged("free/2.jpg", "keep", [])])
    assert import_verdicts(store, D, RS, w, "run-a").committed
    rows = stored(store)
    assert [(r["occurrence_id"]["relative_path"], r["verdict"], r["tags"]) for r in rows] == [
        ("free/2.jpg", "keep", [])
    ]
    w.verdict_rows, w.digest = rows, "g1+v"
    run_decisions(store, D, w, run_id="r2")
    assert _outcomes(store, w)[("f", "free/2.jpg")] == ("keep", [])
    assert export_review(store, D, RS, w, "run-a").items == 1  # the other item remains unanswered
    assert [r["occurrence_id"]["relative_path"] for r in batch_rows_of(store, 2)] == ["dogs/2.jpg"]


def test_a_keep_with_no_tags_is_still_refused_when_the_batch_row_lists_a_concept(root: Path) -> None:
    store, w = ready(root)
    put(store, "review/run-a/verdicts-1.parquet", [judged("dogs/2.jpg", "keep", [])])
    with pytest.raises(DecisionInputError, match="at least one tag"):
        import_verdicts(store, D, RS, w, "run-a")


@pytest.mark.parametrize("status", ["unprocessed", "too_large"])
def test_a_folder_item_without_a_route_must_be_tagged_with_its_folder_concept(
    root: Path, status: str
) -> None:
    """T-FUP-B: the batch row of `dogs/9.jpg` (no route) lists the concept of its folder, so a `keep` with no tag is refused
    and a `keep` naming that concept's keyword tags the item (before the fix: accepted and left untagged)."""
    from s8_helpers import file_row, set_in

    store, w = open_store(root), world()
    w.data["s1"].files.append(file_row("a", "dogs/9.jpg", None, status=status))
    run_decisions(store, D, w, run_id="r1")
    big = ReviewSettings.from_values(
        set_in(set_in(values(), "review.batch_size", 5), "review.contact_sheet.grid", [1, 5])
    )
    export_review(store, D, big, w, "run-a")
    put(store, "review/run-a/verdicts-1.parquet", [judged("dogs/9.jpg", "keep", [])])
    with pytest.raises(DecisionInputError, match="at least one tag"):
        import_verdicts(store, D, big, w, "run-a")
    put(store, "review/run-a/verdicts-1.parquet", [judged("dogs/9.jpg", "keep", ["Dog"])])
    assert import_verdicts(store, D, big, w, "run-a").committed
    w.verdict_rows, w.digest = stored(store), "g1+v"
    run_decisions(store, D, w, run_id="r2")
    assert _outcomes(store, w)[("a", "dogs/9.jpg")] == ("keep", ["Dog"])


def _recrawl(w: MemInputs, path: str, old: str, new: str) -> None:
    """The bytes at `path` changed between two crawls: a new content id everywhere S8 reads one (TEST helper)."""
    shard = w.data["s1"]
    for row in shard.files:
        if row["relative_path"] == path:
            row["content_id"] = new
    shard.features[new] = {**shard.features.pop(old), "content_id": new}
    for row in w.cluster_rows:
        if row["occurrence_id"]["relative_path"] == path:
            row["content_id"] = new
    rows = w.routing_tables[0].to_pylist()
    for r in rows:
        if r["content_id"] == old:
            r["content_id"] = new
    w.routing_tables = [pa.Table.from_pylist(rows, schema=w.routing_tables[0].schema)]
    w.digest += "+recrawl"


def test_a_verdict_judges_the_content_of_its_batch_and_not_a_later_file_at_the_same_path(root: Path) -> None:
    store, w = ready(root)
    put(store, "review/run-a/verdicts-1.parquet", [judged("dogs/2.jpg", "reject", [])])
    import_verdicts(store, D, RS, w, "run-a")
    rows = stored(store)
    assert [r["content_id"] for r in rows] == ["c4"]  # copied from the batch row
    w.verdict_rows, w.digest = rows, "g1+v"
    run_decisions(store, D, w, run_id="r2")
    assert (
        _outcomes(store, w)[("a", "dogs/2.jpg")][0] == "review"
    )  # decision 375: one agent reject is not enough
    second = {**rows[0], "agent": "judge-2", "reviewed_at": "2026-11-12T10:30:00+00:00"}  # another family
    w.verdict_rows, w.digest = [*rows, second], "g1+v2"
    run_decisions(store, D, w, run_id="r2b")
    assert _outcomes(store, w)[("a", "dogs/2.jpg")][0] == "reject"  # two families agree
    _recrawl(w, "dogs/2.jpg", "c4", "c9")
    summary = run_decisions(store, D, w, run_id="r3")
    assert _outcomes(store, w)[("a", "dogs/2.jpg")][0] == "review"  # the new pixels were never judged
    assert summary.warnings["ORPHAN_VERDICT"] == 1 and summary.counts.get("verdict:applied") is None
    resent = export_review(store, D, RS, w, "run-a")  # the item goes back to review, with its new content
    assert resent.items == 2
    assert {(r["occurrence_id"]["relative_path"], r["content_id"]) for r in batch_rows_of(store, 2)} == {
        ("dogs/2.jpg", "c9"),
        ("free/2.jpg", "c7"),
    }


def batch_rows_of(store: Storage, n: int) -> list[dict[str, Any]]:
    return list(read_parquet(store, f"review/run-a/batch-{n}.parquet").to_pylist())


def test_a_verdict_of_the_new_content_is_not_outranked_by_a_user_verdict_of_the_old_one(root: Path) -> None:
    store, w = ready(root)
    old = {**judged("dogs/2.jpg", "reject", [], source="user", agent=None), "content_id": "c4"}
    new = {
        **judged("dogs/2.jpg", "keep", ["Dog"], reviewed_at="2026-11-01T00:00:00+00:00"),
        "content_id": "c9",
    }
    rows = [{**r, "run_id": "run-a", "inputs_digest": "d", "stage_hash": "h"} for r in (old, new)]
    _recrawl(w, "dogs/2.jpg", "c4", "c9")
    w.verdict_rows, w.digest = rows, w.digest + "+v"
    run_decisions(store, D, w, run_id="r2")
    assert _outcomes(store, w)[("a", "dogs/2.jpg")] == (
        "keep",
        ["Dog"],
    )  # the old user verdict is another image's


def test_a_verdict_file_must_belong_to_the_batch_of_the_same_number(root: Path) -> None:
    store, w = ready(root)
    assert read_parquet(store, "review/run-a/batch-1.parquet").num_rows == 2
    put(store, "review/run-a/verdicts-2.parquet", [judged("dogs/2.jpg")])
    with pytest.raises(DecisionInputError, match="no batch-2.parquet"):
        import_verdicts(store, D, RS, w, "run-a")


# ---- T-P3B item 4: the concept-tree review's own verdict files are not stray ------------------------------------------------
@pytest.mark.parametrize("reserved", ["concept-tree/src-a", "concept-tree", "dispatch/x"])
def test_verdict_files_under_a_reserved_folder_are_not_reported_as_ignored(root: Path, reserved: str) -> None:
    store, w = ready(root)
    put(store, f"review/run-a/{reserved}/verdicts-1.parquet", [judged("dogs/2.jpg")])
    stray = "review/run-a/elsewhere/verdicts-1.parquet"  # a user-made folder: still reported
    put(store, stray, [judged("dogs/2.jpg")])
    report = import_verdicts(store, D, RS, w, "run-a")
    assert report.files == [] and len(report.notes) == 1 and report.notes[0].endswith(stray)


def test_a_folder_that_only_resembles_a_reserved_name_is_still_reported(root: Path) -> None:
    store, w = ready(root)
    near = [
        "review/run-a/concept-tree-old/verdicts-1.parquet",
        "review/run-a/Concept-Tree/verdicts-1.parquet",
    ]
    for key in near:
        put(store, key, [judged("dogs/2.jpg")])
    report = import_verdicts(store, D, RS, w, "run-a")
    assert sorted(n.rpartition(": ")[2] for n in report.notes if "ignored verdict file" in n) == sorted(near)


# ---- T-P3B item 5: a blank agent identity is refused at import and recorded --------------------------------------------------
@pytest.mark.parametrize("agent", ["", "   ", "\t\n"])
def test_a_blank_agent_is_refused_whole_and_recorded(root: Path, agent: str) -> None:
    store, w = ready(root)
    key = "review/run-a/verdicts-1.parquet"
    put(store, key, [judged("dogs/2.jpg"), judged("free/2.jpg", "reject", agent=agent)])
    with pytest.raises(DecisionInputError, match="blank `agent`") as refused:
        import_verdicts(store, D, RS, w, "run-a")
    (record,) = read_parquet(store, "review/run-a/import-refusals.parquet").to_pylist()
    assert (record["file"], record["expected_source"], record["declared_source"]) == (key, "agent", "agent")
    assert record["reason"] == str(refused.value)
    assert record["file_sha256"] == hashlib.sha256(store.backend.read(key)).hexdigest()
    assert (
        store.read_state("agent_reviews", shard_id_for("agent_reviews", "all")) is None
    )  # nothing was committed


def test_a_named_agent_and_a_user_row_without_one_still_import(root: Path) -> None:
    store, w = ready(root)
    put(store, "review/run-a/verdicts-1.parquet", [judged("dogs/2.jpg", agent=" judge-1 ")])
    put(
        store,
        "review/run-a/user/verdicts-1.parquet",
        [judged("free/2.jpg", "reject", source="user", agent=None)],
    )
    report = import_verdicts(store, D, RS, w, "run-a")
    assert report.n_rows == 2 and report.committed
