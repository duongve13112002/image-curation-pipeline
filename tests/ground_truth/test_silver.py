"""The silver-label step: prompt against schema, settings, candidates, the run with its gold check, resume, provenance,
the same-family guard and the review export. The client is a labelled double; no model is called."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pytest
from hypothesis import given
from hypothesis import strategies as st
from silver_helpers import (
    IMAGES_ID,
    TEACHER,
    DeadClient,
    ScriptedClient,
    answer,
    candidates,
    gold_row,
    jpeg_bytes,
    silver_settings,
    silver_values,
)

import curation.ground_truth.silver_prompt as prompt_module
from curation.ground_truth.build import read_rows
from curation.ground_truth.errors import GroundTruthConfigError, SameFamilyError, SilverError, TeacherRejected
from curation.ground_truth.silver import (
    Candidate,
    SilverSettings,
    SilverTables,
    Teacher,
    _final_shard,
    gold_check,
    pairs_of,
    planned_calls,
    read_silver,
    run_silver,
    select_candidates,
    silver_for_scorer,
)
from curation.ground_truth.silver_prompt import (
    CONCEPT,
    FIELD_SPECS,
    ORDER_FORWARD,
    ORDER_REVERSE,
    SCHEMA_ID,
    SILVER_FIELDS,
    TEACHER_PROMPT,
    answer_values,
    ordered,
    prompt_hash,
    render_prompt,
)
from curation.ground_truth.silver_review import SILVER_BATCH_FILE, export_silver_review
from curation.ground_truth.silver_tables import CHECK_FILE, CHECK_SCHEMA, RUN_FILE
from curation.review.export import BATCH_FILE, read_parquet
from curation.review.settings import ReviewSettings
from curation.storage import Storage
from curation.vlm.errors import VlmConfigError

SCHEMA_PATH = Path(__file__).resolve().parents[2] / "contracts" / "schemas" / "teacher_label.v0.schema.json"


def read_image(c: Candidate) -> bytes:
    return b"image-" + c.relative_path.encode()


# ---- prompt ------------------------------------------------------------------------------------------------------
def test_the_prompt_options_are_the_schema_enums_in_the_schema_order() -> None:
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    props = schema["properties"]
    assert set(schema["required"]) >= {name for name, _, _ in FIELD_SPECS}
    for name, options, _ in FIELD_SPECS:
        wanted = props[name]["enum"] if "enum" in props[name] else ["true", "false"]
        assert list(options) == [str(w).lower() if isinstance(w, bool) else w for w in wanted], name
    assert schema.get("$id", SCHEMA_ID).endswith(SCHEMA_ID) or SCHEMA_ID in json.dumps(schema)


def test_the_reverse_order_lists_every_options_oppositely_and_the_keywords_verbatim() -> None:
    forward = render_prompt(("Chùa cổ", "temple"), ORDER_FORWARD)
    reverse = render_prompt(("Chùa cổ", "temple"), ORDER_REVERSE)
    assert 'Concept: "Chùa cổ | temple"' in forward and 'Concept: "Chùa cổ | temple"' in reverse
    for name, options, _ in FIELD_SPECS:
        assert f"{name}: " in forward
        assert " | ".join(options) in forward and " | ".join(reversed(options)) in reverse
    assert ordered(("a", "b", "c"), ORDER_REVERSE) == ("c", "b", "a")
    with pytest.raises(ValueError, match="unknown answer order"):
        ordered(("a",), "sideways")
    with pytest.raises(ValueError, match="keywords"):
        render_prompt((), ORDER_FORWARD)


def test_a_changed_wording_changes_the_prompt_hash(monkeypatch: pytest.MonkeyPatch) -> None:
    before = prompt_hash()
    assert len(before) == 64 and prompt_hash() == before
    monkeypatch.setattr(prompt_module, "_INTRO", "Look closely and answer with one JSON object.")
    assert prompt_hash() != before


def test_an_answer_needs_every_field_set_to_one_of_its_options() -> None:
    assert answer_values(answer())["text_heavy"] == "false"  # type: ignore[index]
    assert answer_values({**answer(), "blur": "extreme"}) is None
    assert answer_values({k: v for k, v in answer().items() if k != "nsfw_level"}) is None
    assert answer_values("nope") is None


# ---- settings ------------------------------------------------------------------------------------------------------
def test_settings_read_the_profile_values() -> None:
    s = silver_settings()
    assert (s.recall_target, s.false_flag_budget, s.chunk_images, s.max_images) == (0.9, 0.2, 4, None)
    assert s.view() != silver_settings(**{"fit.false_flag_budget.silver": 0.3}).view()
    # decision 313: the doubt rate is not silver's budget, so changing it alone changes nothing
    other = silver_settings(**{"decision.review_budget_fraction": 0.9})
    assert other == s and other.view() == s.view()
    assert silver_settings(**{"ground_truth.silver.max_images": 9}).max_images == 9
    assert silver_settings(**{"ground_truth.silver.families": {"a": "f"}}).families == {"a": "f"}


@pytest.mark.parametrize(
    ("dotted", "bad"),
    [
        ("decision.recall_target", 0),
        ("fit.false_flag_budget.silver", 1.5),
        ("fit.false_flag_budget.silver", -0.1),
        ("fit.false_flag_budget.silver", True),
        ("fit.false_flag_budget.silver", "0.05"),
        (
            "fit.false_flag_budget.silver",
            10**400,
        ),  # beyond float range: a keyed refusal, never an OverflowError
        ("fit.false_flag_budget.silver", -(10**400)),
        ("decision.recall_target", 10**400),
        ("ground_truth.intervals.confidence", 10**400),
        ("ground_truth.silver.max_images", 0),
        ("ground_truth.silver.chunk_images", 0),
        ("ground_truth.silver.chunk_images", True),
        ("ground_truth.silver.families", {"a": ""}),
        ("ground_truth.min_items_per_class", 0),
        ("ground_truth.seed", -1),
        ("fit.confirm", "median"),
        ("ground_truth.intervals.confidence", 1),
    ],
)
def test_a_bad_value_is_refused_with_its_key(dotted: str, bad: Any) -> None:
    with pytest.raises(GroundTruthConfigError, match=dotted):
        SilverSettings.from_values(silver_values(**{dotted: bad}))


@pytest.mark.parametrize(
    "dotted",
    [
        "ground_truth.silver",
        "ground_truth.silver.chunk_images",
        "fit.confirm",
        "fit.false_flag_budget",
        "fit.false_flag_budget.silver",
    ],
)
def test_a_missing_value_is_refused(dotted: str) -> None:
    values = silver_values()
    cur = values
    *parents, leaf = dotted.split(".")
    for p in parents:
        cur = cur[p]
    del cur[leaf]
    with pytest.raises(GroundTruthConfigError, match=leaf):
        SilverSettings.from_values(values)


def teacher_spec(
    backend_over: Mapping[str, Any] | None = None, top: Mapping[str, Any] | None = None, **over: Any
) -> Any:
    """A labelled double of validated `VlmSettings` with every field `Teacher.from_vlm` reads; `over` changes the role,
    `backend_over` the backend and `top` the settings themselves."""
    spec = {
        "prompt_id": TEACHER_PROMPT,
        "mode": "generate",
        "output": {"format": "json_schema", "schema_id": SCHEMA_ID},
        "reasoning": {"mode": "off"},
        "backend": "b",
        "max_tokens": 512,
        "image": SimpleNamespace(format="jpeg", jpeg_quality=90, transport="data_uri"),
        "sampling": {"temperature": 0.0, "seed": 1},
        "logprobs": {"enabled": False},
        **over,
    }
    backend = {
        "name": "b",
        "provider": "local",
        "model_id": "model-a",
        "model_revision": None,
        "dialect": None,
        "thinking_off_wire": None,
        "accepted_image_formats": ("jpeg", "png"),
        "extra_body": {"a": {"x": 1}},
        "extra_headers": {"X-Team": "t"},
        **(backend_over or {}),
    }
    settings = {"image_max_side": 1024, "image_resample": "LANCZOS", "max_image_pixels": 10**8, **(top or {})}
    return SimpleNamespace(
        roles={"teacher": SimpleNamespace(**spec)}, backends={"b": SimpleNamespace(**backend)}, **settings
    )


def test_the_teacher_role_must_fit_the_step_and_its_identity_is_recorded() -> None:
    # SimpleNamespace stands in for validated `VlmSettings` (labelled double)
    teacher = Teacher.from_vlm(teacher_spec(), "teacher")
    assert teacher.annotator == "vlm:local:model-a" and teacher.as_json()["model_id"] == "model-a"
    for over, message in (
        ({"prompt_id": "scorer_v0"}, "prompt_id"),
        ({"mode": "score_first_token"}, "mode must be generate"),
        ({"output": {"format": "json_schema", "schema_id": "other.v0"}}, "json_schema"),
        ({"reasoning": {"mode": "on"}}, "reasoning.mode must be off"),
    ):
        with pytest.raises(SilverError, match=message):
            Teacher.from_vlm(teacher_spec(**over), "teacher")


# every setting the model's answer depends on moves the fingerprint; one it does not depend on leaves it alone
ANSWER_SETTINGS: dict[str, dict[str, Any]] = {
    "max_tokens": {"max_tokens": 256},
    "sampling": {"sampling": {"temperature": 0.7, "seed": 1}},
    "sampling_seed": {"sampling": {"temperature": 0.0, "seed": 2}},
    "logprobs": {"logprobs": {"enabled": True}},
    "reasoning_effort": {
        "reasoning": {"mode": "off", "effort": "low"}
    },  # the role may still carry other reasoning keys
    "image_quality": {"image": SimpleNamespace(format="jpeg", jpeg_quality=70, transport="data_uri")},
    "image_transport": {"image": SimpleNamespace(format="jpeg", jpeg_quality=90, transport="file_url")},
    "image_format": {"image": SimpleNamespace(format="png", jpeg_quality=90, transport="data_uri")},
    "image_none": {"image": None},
    "backend_dialect": {"backend_over": {"dialect": "llama_server"}},
    "backend_revision": {"backend_over": {"model_revision": "rev-2"}},
    "thinking_off_wire": {"backend_over": {"thinking_off_wire": {"think": False}}},
    # which bytes the image is sent as: a backend that takes WebP unchanged sends other bytes than one that does not
    "accepted_image_formats": {"backend_over": {"accepted_image_formats": ("jpeg", "png", "webp")}},
    "extra_body": {"backend_over": {"extra_body": {"a": {"x": 2}}}},
    "extra_header_name": {"backend_over": {"extra_headers": {"X-Other": "t"}}},
    "image_max_side": {"top": {"image_max_side": 512}},
    "image_resample": {"top": {"image_resample": "BICUBIC"}},
    "max_image_pixels": {"top": {"max_image_pixels": 10**6}},
}


@pytest.mark.parametrize("name", sorted(ANSWER_SETTINGS))
def test_an_answer_affecting_setting_changes_the_request_fingerprint(name: str) -> None:
    base = Teacher.from_vlm(teacher_spec(), "teacher")
    changed = Teacher.from_vlm(teacher_spec(**ANSWER_SETTINGS[name]), "teacher")
    assert changed.request_fingerprint != base.request_fingerprint
    assert base.request_fingerprint.startswith("sha256:")


def test_a_setting_the_answer_does_not_depend_on_keeps_the_request_fingerprint() -> None:
    base = Teacher.from_vlm(teacher_spec(), "teacher")
    # a header value (a secret never reaches the hash; only the names do) and the order of body keys
    same = Teacher.from_vlm(
        teacher_spec(
            backend_over={
                "extra_headers": {"X-Team": "other"},
                "extra_body": {"a": {"x": 1}},
                "accepted_image_formats": ("png", "jpeg"),  # the same set in another order
            }
        ),
        "teacher",
    )
    assert same.request_fingerprint == base.request_fingerprint
    assert same.as_json()["request_fingerprint"] == base.request_fingerprint
    nested = Teacher.from_vlm(
        teacher_spec(sampling={"seed": 1, "temperature": 0.0}), "teacher"
    )  # the order of keys is not content
    assert nested.request_fingerprint == base.request_fingerprint


def test_a_text_only_teacher_backend_is_refused_before_any_request(store: Storage) -> None:
    spec = teacher_spec(
        image=None,
        backend="text_only",
        backend_over={"name": "text_only", "accepted_image_formats": None},
    )
    spec.roles["alt_teacher"] = spec.roles.pop("teacher")
    spec.backends["text_only"] = spec.backends.pop("b")
    client = DeadClient()
    with pytest.raises(VlmConfigError) as exc_info:
        teacher = Teacher.from_vlm(spec, "alt_teacher")
        run(store, client, n=1, teacher=teacher)
    message = str(exc_info.value)
    assert "alt_teacher" in message and "text_only" in message
    assert store.read_state("silver", _final_shard("s1")) is None
    # Also refused when spec.image is set on a backend without accepted_image_formats.
    with pytest.raises(VlmConfigError) as exc_only_backend:
        Teacher.from_vlm(teacher_spec(backend_over={"accepted_image_formats": None}), "teacher")
    assert "teacher" in str(exc_only_backend.value) and "'b'" in str(exc_only_backend.value)
    # Passing control: an image-capable backend keeps the exact request fingerprint of the fixture.
    control = Teacher.from_vlm(teacher_spec(), "teacher")
    equivalent = Teacher.from_vlm(
        teacher_spec(backend_over={"accepted_image_formats": ("png", "jpeg")}), "teacher"
    )
    assert control.request_fingerprint.startswith("sha256:")
    assert control.request_fingerprint == equivalent.request_fingerprint


# ---- candidates ----------------------------------------------------------------------------------------------------
def test_candidates_are_the_gold_exact_images_in_a_seeded_order() -> None:
    rows = [gold_row(f"f/{i}.jpg") for i in range(20)]
    rows += [
        gold_row("f/silver.jpg", annotator="vlm:x:y"),
        gold_row("f/near.jpg", label_certainty="near_dup"),
    ]
    rows += [gold_row("f/0.jpg"), gold_row("f/empty.jpg", tags=())]  # a repeat and an image with no keyword
    got, counts = select_candidates(rows, silver_settings())
    assert len(got) == 20 and counts == {"gold_images": 21, "no_keywords": 1, "not_asked_cap": 0, "asked": 20}
    assert [c.relative_path for c in got] != [f"f/{i}.jpg" for i in range(20)]  # hash order, not list order
    assert select_candidates(rows, silver_settings())[0] == got
    assert select_candidates(rows, silver_settings(**{"ground_truth.seed": 8}))[0] != got
    capped, counts = select_candidates(rows, silver_settings(**{"ground_truth.silver.max_images": 6}))
    assert capped == got[:6] and counts["not_asked_cap"] == 14
    with pytest.raises(SilverError, match="split"):
        select_candidates([gold_row("f/x.jpg", split="val")], silver_settings())


# ---- the run -------------------------------------------------------------------------------------------------------
def agree(path: str, order: str) -> dict[str, Any]:
    return answer()


def run(
    store: Storage,
    client: Any,
    n: int = 12,
    run_id: str = "s1",
    over: dict[str, Any] | None = None,
    teacher: Teacher = TEACHER,
    images_id: str = IMAGES_ID,
) -> Any:
    return run_silver(
        store,
        client,
        teacher,
        silver_settings(**(over or {})),
        candidates(n),
        read_image,
        run_id,
        images_id=images_id,
    )


def test_an_accepted_teacher_gives_labels_with_provenance_and_review_items(store: Storage) -> None:
    def script(path: str, order: str) -> dict[str, Any]:
        if path == "f/003.jpg":  # the two orders disagree about the watermark and the blur
            return answer(
                watermark="slight" if order == ORDER_FORWARD else "obvious",
                blur="none" if order == ORDER_FORWARD else "severe",
            )
        return answer()

    client = ScriptedClient(script)
    exported: list[tuple[str, int]] = []

    def export(run_id: str, items: Sequence[Mapping[str, Any]]) -> list[str]:
        exported.append((run_id, len(items)))
        return ["review/s1/silver-1.parquet"]

    report = run_silver(
        store,
        client,
        TEACHER,
        silver_settings(),
        candidates(12),
        read_image,
        "s1",
        export,
        images_id=IMAGES_ID,
    )
    assert report.accepted and len(client.requests) == planned_calls(12) == 24
    assert report.chunks == 3 and report.resumed_chunks == 0
    assert report.review_items == 2 and exported == [("s1", 2)] and report.review_files
    assert report.labels == 12 * len(SILVER_FIELDS) - 2
    tables = read_silver(store, "s1")
    assert len(tables.labels) == report.labels and {i["field"] for i in tables.review_items} == {
        "watermark",
        "blur",
    }
    one = next(r for r in tables.labels if r["relative_path"] == "f/000.jpg" and r["field"] == "blur")
    assert (one["annotator"], one["model_id"], one["model_revision"], one["tier"]) == (
        "vlm:local:model-a",
        "model-a",
        "rev-1",
        "silver",
    )
    assert (one["prompt_id"], one["prompt_hash"], one["schema_id"]) == (
        TEACHER_PROMPT,
        prompt_hash(),
        SCHEMA_ID,
    )
    assert one["request_hash_forward"] != one["request_hash_reverse"]
    assert not any(
        r["field"] == CONCEPT for r in tables.labels
    )  # gold labels the concept; it is only checked
    assert tables.record["parts"] and tables.record["teacher"]["annotator"] == "vlm:local:model-a"
    assert {r["relative_path"] for r in tables.labels if r["field"] == "watermark"} == {
        f"f/{i:03d}.jpg" for i in range(12) if i != 3
    }


def test_both_orders_are_asked_with_the_options_in_opposite_order(store: Storage) -> None:
    client = ScriptedClient(agree)
    run(store, client, n=1, over={"ground_truth.min_items_per_class": 1})
    by_order = {r.request_id.rsplit("|", 1)[1]: r.prompt_text for r in client.requests}
    assert set(by_order) == {ORDER_FORWARD, ORDER_REVERSE}
    assert by_order[ORDER_FORWARD] == render_prompt(("hoa sen", "Lotus"), ORDER_FORWARD)
    assert by_order[ORDER_REVERSE] == render_prompt(("hoa sen", "Lotus"), ORDER_REVERSE)
    assert all(r.role == "teacher" and r.image == b"image-f/000.jpg" for r in client.requests)


def test_a_rerun_resumes_every_chunk_and_asks_nothing(store: Storage) -> None:
    first = run(store, ScriptedClient(agree))
    again = run(store, DeadClient())
    assert (again.resumed_chunks, again.chunks, again.labels) == (3, 3, first.labels)
    assert read_silver(store, "s1").labels == read_silver(store, "s1").labels


def test_a_finished_silver_2_run_stays_readable_and_a_new_run_asks_again(
    store: Storage, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Decision 313: the version bump stops a chunk resuming across the key change, but a finished run built under
    `silver-2` (the old budget key) is still read by its consumers, so its labels are never asked for again."""
    import curation.ground_truth.silver as silver_module

    # the silver-2 check schema (CD3): the budget column was `review_budget_fraction` there, `false_flag_budget` now
    old_schema = pa.schema(
        [f.with_name("review_budget_fraction") if f.name == "false_flag_budget" else f for f in CHECK_SCHEMA]
    )
    current_row = silver_module._check_row

    def silver_2_row(*a: Any, **k: Any) -> dict[str, Any]:
        row = current_row(*a, **k)
        row["review_budget_fraction"] = row.pop("false_flag_budget")
        return row

    with monkeypatch.context() as m:
        m.setattr(silver_module, "FORMAT_VERSION", "silver-2")
        m.setattr(silver_module, "CHECK_SCHEMA", old_schema)
        m.setattr(silver_module, "_check_row", silver_2_row)
        old = run(store, ScriptedClient(agree))
    assert old.accepted
    old_check = committed_check(store, "s1")
    assert (
        old_check["review_budget_fraction"] == 0.2 and "false_flag_budget" not in old_check
    )  # the old schema
    tables = read_silver(store, "s1")  # no version check on the read side
    assert len(tables.labels) == old.labels and tables.labels
    own = {"model-a": "fam-a", "other-model": "fam-b"}
    assert silver_for_scorer(tables, ["other-model"], own) == tables.labels
    again = ScriptedClient(agree)
    new = run(store, again)  # the same run id under silver-3 asks every chunk again
    assert new.resumed_chunks == 0 and len(again.requests) == planned_calls(12)


def test_the_check_row_carries_the_silver_budget_under_its_new_name(store: Storage) -> None:
    run(store, ScriptedClient(agree))
    row = committed_check(store, "s1")
    assert row["false_flag_budget"] == 0.2 and "review_budget_fraction" not in row
    assert "review_budget_fraction" not in silver_settings().view()


def test_a_changed_request_configuration_asks_again_instead_of_resuming_old_answers(store: Storage) -> None:
    run(store, ScriptedClient(agree))
    # the same backend, model and revision, but another token cap or seed: the old answers are not this teacher's
    other = replace(TEACHER, request_fingerprint="fp-2")
    again = ScriptedClient(agree)
    report = run(store, again, teacher=other)
    assert report.resumed_chunks == 0 and len(again.requests) == planned_calls(12)
    assert {r["request_fingerprint"] for r in read_silver(store, "s1").labels} == {"fp-2"}
    check = committed_check(store, "s1")
    assert check["request_fingerprint"] == "fp-2"


def test_the_fingerprint_a_run_resumes_under_is_the_one_the_label_records(store: Storage) -> None:
    run(store, ScriptedClient(agree))
    tables = read_silver(store, "s1")
    assert {r["request_fingerprint"] for r in tables.labels} == {TEACHER.request_fingerprint}
    assert tables.record["teacher"]["request_fingerprint"] == TEACHER.request_fingerprint


def test_other_image_bytes_ask_again_even_for_the_same_paths(store: Storage) -> None:
    run(store, ScriptedClient(agree))
    rebuilt = ScriptedClient(agree)
    report = run(
        store, rebuilt, images_id="crawl-2"
    )  # a rebuilt scenario: same relative paths, a new crawl copy
    assert report.resumed_chunks == 0 and len(rebuilt.requests) == planned_calls(12)
    assert run(store, DeadClient(), images_id="crawl-2").resumed_chunks == 3  # unchanged inputs still resume


def test_a_failed_request_commits_nothing_of_its_chunk_and_a_rerun_asks_only_that_chunk(
    store: Storage,
) -> None:
    broken = ScriptedClient(agree, fail_paths=["f/005.jpg"])  # image 5 is in the second chunk of four
    with pytest.raises(SilverError, match="produced no outcome"):
        run(store, broken)
    assert store.read_state("silver", _final_shard("s1")) is None
    with pytest.raises(SilverError, match="not finished"):
        read_silver(store, "s1")
    good = ScriptedClient(agree)
    report = run(store, good)
    assert report.resumed_chunks == 1  # the first chunk was committed before the second failed
    assert len(good.requests) == planned_calls(12) - planned_calls(4)


def test_a_refused_or_invalid_answer_is_counted_and_gives_no_label(store: Storage) -> None:
    def script(path: str, order: str) -> Any:
        if path == "f/001.jpg":
            return "refused"
        if path == "f/002.jpg" and order == ORDER_REVERSE:
            return None
        return answer()

    report = run(store, ScriptedClient(script))
    assert (report.check.pairs_refused, report.check.pairs_invalid, report.check.pairs_valid) == (1, 1, 10)
    labels = read_silver(store, "s1").labels
    assert not {r["relative_path"] for r in labels} & {"f/001.jpg", "f/002.jpg"}


def committed_check(store: Storage, run_id: str) -> dict[str, Any]:
    state = store.read_state("silver", _final_shard(run_id))
    assert state is not None
    return read_rows(store, state, CHECK_FILE)[0]


def test_a_teacher_that_misses_gold_images_is_rejected_but_its_check_is_written(store: Storage) -> None:
    def script(path: str, order: str) -> dict[str, Any]:
        return answer(
            concept="no" if int(path[2:5]) % 2 else "yes"
        )  # half of the gold images unseen in both orders

    with pytest.raises(TeacherRejected, match="recall_target"):
        run(store, ScriptedClient(script))
    check = committed_check(store, "s1")
    assert check["accepted"] is False and check["concept_recall"] == 0.5 and check["concept_agreed"] == 12
    assert check["recall_target"] == 0.9 and check["prompt_hash"] == prompt_hash()
    with pytest.raises(TeacherRejected, match="failed its gold check"):
        read_silver(store, "s1")  # a rejected teacher's labels are never read
    # and none were written: its shard lists the check and the run record only (R-007), although every other field agreed
    state = store.read_state("silver", _final_shard("s1"))
    assert state is not None
    assert {e.key.rsplit("/", 1)[-1] for e in state.files} == {CHECK_FILE, RUN_FILE}


def test_the_confirm_rule_decides_a_recall_that_is_close(store: Storage) -> None:
    def script(path: str, order: str) -> dict[str, Any]:
        return answer(concept="no" if path == "f/000.jpg" else "yes")  # 11 of 12 = 0.9167

    assert run(store, ScriptedClient(script), run_id="p").accepted  # point estimate meets 0.9
    with pytest.raises(TeacherRejected):  # its lower Wilson bound does not
        run(store, ScriptedClient(script), run_id="c", over={"fit.confirm": "ci_lower"})


def test_too_many_order_disagreements_reject_the_teacher_by_the_review_budget(store: Storage) -> None:
    def script(path: str, order: str) -> dict[str, Any]:
        flip = int(path[2:5]) % 2 == 1  # six of twelve concepts differ with the order
        return answer(concept=("yes" if order == ORDER_FORWARD else "no") if flip else "yes")

    with pytest.raises(TeacherRejected, match="fit.false_flag_budget.silver"):
        run(store, ScriptedClient(script))
    assert run(
        store, ScriptedClient(script), run_id="wide", over={"fit.false_flag_budget.silver": 0.6}
    ).accepted


def test_too_few_agreed_gold_images_reject_the_teacher(store: Storage) -> None:
    with pytest.raises(TeacherRejected, match="min_items_per_class"):
        run(store, ScriptedClient(agree), n=3)
    assert run(
        store, ScriptedClient(agree), n=3, run_id="ok", over={"ground_truth.min_items_per_class": 3}
    ).accepted


def test_a_run_with_no_candidate_or_a_bad_run_id_is_refused(store: Storage) -> None:
    with pytest.raises(SilverError, match="no candidate"):
        run(store, ScriptedClient(agree), n=0)
    for bad in ("", ".hidden", "a/b"):
        with pytest.raises(SilverError, match="run id"):
            run(store, ScriptedClient(agree), run_id=bad)


@given(st.integers(0, 12), st.integers(0, 12), st.integers(0, 12))
def test_the_gold_check_is_the_arithmetic_of_its_counts(yes: int, no: int, flipped: int) -> None:
    """With the point-estimate rule: accepted iff enough agreed images, yes/agreed >= recall_target and the flipped share
    of valid pairs is at most the review budget (0.2)."""

    def pair(i: int, concept_f: str, concept_r: str) -> dict[str, Any]:
        base = {"source_id": "s", "relative_path": f"{i}", "split": "dev", "keywords": ["k"], "status": "ok"}
        return {
            "forward": {
                **base,
                "answer": json.dumps(answer(concept_f), sort_keys=True),
                "order": ORDER_FORWARD,
            },
            "reverse": {
                **base,
                "answer": json.dumps(answer(concept_r), sort_keys=True),
                "order": ORDER_REVERSE,
            },
        }

    rows: list[dict[str, Any]] = []
    for i in range(yes + no + flipped):
        if i < yes:
            p = pair(i, "yes", "yes")
        elif i < yes + no:
            p = pair(i, "no", "no")
        else:
            p = pair(i, "yes", "no")
        rows += [p["forward"], p["reverse"]]
    check = gold_check(pairs_of([{**r, "request_hash": "h"} for r in rows]), silver_settings())
    agreed, valid = yes + no, yes + no + flipped
    expected = (
        agreed >= 5 and yes / agreed >= 0.9 - 1e-9 and valid > 0 and (valid - flipped) / valid >= 0.8 - 1e-9
    )
    assert check.accepted == expected
    assert (check.concept_agreed, check.concept_yes, check.concept_disagree) == (agreed, yes, flipped)


# ---- same-family guard -----------------------------------------------------------------------------------------------
def tables(model_id: str = "model-a") -> SilverTables:
    return SilverTables("s1", [{"model_id": model_id, "field": "blur", "value": "none"}], [], {})


def test_a_scorer_of_the_teachers_family_never_reads_its_labels() -> None:
    own = {"model-a": "model-a", "other-model": "other-model"}
    with pytest.raises(SameFamilyError, match="R-007"):
        silver_for_scorer(tables(), ["model-a"], own)  # the same model clashes
    assert silver_for_scorer(tables(), ["other-model"], own) == tables().labels
    # decision 235: an id with no entry is its own family (one warning), so another unmapped scorer passes
    assert silver_for_scorer(tables(), ["other-model"], {}) == tables().labels
    families = {"model-a": "fam", "model-b": "fam"}
    with pytest.raises(SameFamilyError, match="family fam"):
        silver_for_scorer(tables(), ["model-b"], families)  # two ids, one family
    assert silver_for_scorer(tables(), ["model-c"], {**families, "model-c": "other-fam"}) == tables().labels


# ---- review export -------------------------------------------------------------------------------------------------------
REVIEW_VALUES = {
    "runtime": {"teardown_timeout_s": 5},
    "review": {
        "batch_size": 2,
        "contact_sheet": {
            "grid": [1, 2],
            "thumb_long_side": 32,
            "format": "png",
            "jpeg_quality": 80,
            "background_rgb": [250, 250, 250],
            "label_px": 10,
        },
        "cross_family_check_fraction": 0.5,
        "cross_family_seed": 7,
        "monitor_sample_max": 3,  # T-NOREVIEW: required by ReviewSettings (test-only values)
        "monitor_sample_seed": 0,
        "audit": {"enabled": False, "per_reason_max": 2, "seed": 0, "prompt_id": "review_audit_v0"},  # T-024
        "run": {"workers": 2, "read_ahead_batches": 1, "timeout_s": 60},
        "verdict_schema": "agent_review.v0",
        "user_path": {"folder": "user"},
    },
}


def items(n: int) -> list[dict[str, Any]]:
    return [
        {
            "source_id": "src",
            "relative_path": f"f/{i}.jpg",
            "split": "dev",
            "keywords": ["k"],
            "field": field,
            "answer_forward": "a",
            "answer_reverse": "b",
            "reason": "order_disagreement",
            "annotator": "vlm:local:model-a",
            "silver_run_id": "s1",
        }
        for i in range(n)
        for field in ("blur", "watermark")
    ]


def test_disagreements_are_exported_in_batches_of_their_own_and_never_twice(store: Storage) -> None:
    rs = ReviewSettings.from_values(REVIEW_VALUES)
    first = export_silver_review(store, rs, "s1", items(3), lambda s, p: jpeg_bytes())
    assert first.written == ["review/s1/silver-1.parquet", "review/s1/silver-2.parquet"] and first.images == 3
    assert not any(
        BATCH_FILE.fullmatch(k.rsplit("/", 1)[1]) for k in first.written
    )  # S8's export never sees them
    assert all(SILVER_BATCH_FILE.fullmatch(k.rsplit("/", 1)[1]) for k in first.written)
    again = export_silver_review(store, rs, "s1", items(3), lambda s, p: jpeg_bytes())
    assert again.written == [] and again.skipped_in_batch == 3
    more = export_silver_review(store, rs, "s1", items(5), lambda s, p: jpeg_bytes())
    assert more.written == ["review/s1/silver-3.parquet"]  # only the two new images, numbering continues
    row = read_parquet(store, "review/s1/silver-1.parquet").to_pylist()[0]
    assert row["exclude_agents"] == ["vlm:local:model-a"] and row["silver_run_id"] == "s1"
    assert [d["field"] for d in row["disagreements"]] == ["blur", "watermark"]
