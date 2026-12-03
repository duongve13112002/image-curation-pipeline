"""T-AESSCORE phase B2: the `vlm` source and an end-to-end `run_export` with the column on, for each source.

Labelled doubles: `DoubleClient` stands in for `VlmClient.dispatch` (no network, no paid call: its answers are scripted and
its budget is a counter), the S8 decisions come from the `MemInputs` double of the decision tests, the head and the fitted
letter scores are tiny synthetic Parquet files written here (never a fitted artifact), and the S2 vectors are synthetic."""

from __future__ import annotations

import copy
import hashlib
import json
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from s8_helpers import settings as s8_settings
from s8_helpers import world
from s9_helpers import export_block
from test_aesthetic_column import ACTIVE, MODEL_REF, binding_of, vectors_table, write_head

from curation.aesthetic import AestheticConfigError, column_scores, load_source
from curation.aesthetic import vlm as V
from curation.aesthetic.settings import VlmRef
from curation.aesthetic.vlm_stage import decision_items, run_aesthetic_vlm
from curation.decision import run_decisions
from curation.decision.inputs import ShardRef
from curation.decision.run import committed_shards
from curation.decode.digest import projected_digest
from curation.export import ExportSettings, run_export
from curation.export.errors import ExportConfigError
from curation.gpu_pass import GpuPassSettings, stage_hash_of
from curation.gpu_pass.plan import input_digest_of
from curation.vlm.errors import BudgetExhausted
from curation.vlm.stage_answers import Answer
from curation.vlm.types import Outcome, StructuredAnswer, VlmRequest, VlmResult
from gp_helpers import gp_values
from stage_helpers import open_store

REPO = Path(__file__).resolve().parents[2]
S8 = s8_settings()
PROMPT_FILE = REPO / "prompts" / "aesthetic_abcd_anchored_v1.md"
# artifact-bound: `prompts_sha256` the part 2 experiment recorded for the two v3 texts (evidence aesscore-vlm-v3.json run)
V3_PROMPTS_SHA256 = "18c4c07986bf4d93d37b525e0e0ea1ca34d093fcb767866538082a15566bf352"
IDENT: dict[str, Any] = {
    "role": {
        "name": "aesthetic_scorer",
        "backend": "b",
        "mode": "structured_answer",
        "prompt_id": "aesthetic_abcd_anchored_v1",
    },
    "backend": {"provider": "anthropic", "model_id": "model-1", "revision": None},
    "image": {"max_side": 1024, "resample": "lanczos", "max_pixels": 100000000, "source": "original"},
}
LETTER_SCORES = [5.0, 5.0, 5.5, 6.0]


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _prompt_text() -> str:
    return PROMPT_FILE.read_text(encoding="utf-8")


def write_scores(path: Path, **override: Any) -> str:
    """The record layout of the experiment's `vlm_fit.write_artifact`, tiny and synthetic."""
    prompt = V.parse_prompt(PROMPT_FILE.read_bytes(), "0" * 64)
    record: dict[str, Any] = {
        "letters": ["A", "B", "C", "D"],
        "provider": "anthropic",
        "model_id": "model-1",
        "prompt_id": "aesthetic_abcd_anchored_v1",
        "prompts_sha256": V.prompts_digest(prompt.first_token, prompt.structured),
        "pipeline_profile_sha256": "p" * 64,
        "identity_sha256": V.identity_digest(IDENT),
        "image_max_side": 1024,
        "mode": "structured_answer",
        "form": "confidence",
        "lambda": 10.0,
        "scores": LETTER_SCORES,
    }
    record |= override
    pq.write_table(pa.Table.from_pylist([record]), path)
    return _sha(path)


def vlm_block(root: Path, **changes: Any) -> dict[str, Any]:
    (root / "prompts").mkdir(exist_ok=True)
    prompt = root / "prompts" / PROMPT_FILE.name
    prompt.write_bytes(PROMPT_FILE.read_bytes())
    scores = root / "scores.parquet"
    block: dict[str, Any] = {
        "enabled": True,
        "source": "vlm",
        "vlm": {
            "role": "aesthetic_scorer",
            "prompt": {"path": f"prompts/{PROMPT_FILE.name}", "sha256": _sha(prompt)},
            "scores": {"path": "scores.parquet", "sha256": write_scores(scores)},
        },
    }
    return block | changes


def vlm_settings(block: dict[str, Any], identity: dict[str, Any] | None = None) -> ExportSettings:
    return ExportSettings.from_values(
        {"purpose": "smoke", "export": export_block(), "aesthetic": block}, None, None, identity or IDENT
    )


# ---- the labelled double of the client ---------------------------------------------------------------------------------
class DoubleClient:
    """TEST DOUBLE of `VlmClient.dispatch`: sequential, scripted answers, a counter budget; sends nothing anywhere."""

    def __init__(self, answers: dict[str, dict[str, float]], budget: int | None = None) -> None:
        self.answers, self.budget, self.sent, self.asked = answers, budget, 0, []
        self.settings = SimpleNamespace(backends={})

    @contextmanager
    def dispatch(self, requests: Any, *, buffer: int) -> Iterator[Any]:
        client = self

        class _D:
            stopped = False
            in_flight = 0  # sequential: nothing is in flight between two outcomes
            peak: dict[str, int] = {}

            def __iter__(self) -> Iterator[tuple[int, Outcome]]:
                for pos, request in enumerate(requests):
                    if self.stopped:
                        return
                    client.asked.append(request)
                    yield pos, client._outcome(request)

            def stop(self) -> None:
                self.stopped = True

            def drain(self) -> list[tuple[int, Outcome]]:
                return []

        yield _D()

    def _outcome(self, request: VlmRequest) -> Outcome:
        if self.budget is not None and self.sent >= self.budget:
            return Outcome(request.request_id, None, BudgetExhausted("at least N calls were found"), 0)
        self.sent += 1
        conf = self.answers[request.request_id]
        best = max(conf, key=lambda k: conf[k])
        result = VlmResult(
            request.request_id, request.role, "b", "anthropic", "model-1", "structured_answer", "ok", None,
            StructuredAnswer(best, conf), None, None, (), "h", 1.0, 1, 0, None, 1, False,
        )  # fmt: skip
        return Outcome(request.request_id, result, None, 1)


def _ref(settings: ExportSettings) -> VlmRef:
    assert settings.aesthetic is not None and settings.aesthetic.vlm is not None
    return settings.aesthetic.vlm


def _confidences(ref: VlmRef, ids: list[str]) -> dict[str, dict[str, float]]:
    return {
        V.ask_key(ref, cid): {"A": 0.1, "B": 0.2, "C": 0.6 - 0.05 * i, "D": 0.1 + 0.05 * i}
        for i, cid in enumerate(ids)
    }


def expected_score(conf: dict[str, float]) -> float:
    total = sum(conf.values())
    return sum(conf[k] / total * s for k, s in zip("ABCD", LETTER_SCORES, strict=True))


def _decided(root: Path, *, with_decode: bool = False) -> tuple[Any, Any, list[Any]]:
    store, w = open_store(root), world()
    paths = ("cats/1.jpg", "cats/2.jpg", "dogs/1.jpg", "dogs/2.jpg", "dogs/3.jpg", "free/1.jpg", "free/2.jpg")
    ids = {
        f"c{i}": "sha256:" + hashlib.sha256(b"img:" + path.encode()).hexdigest()
        for i, path in enumerate(paths, 1)
    }

    def replace_ids(value: Any) -> Any:
        if isinstance(value, str):
            return ids.get(value, value)
        if isinstance(value, list):
            return [replace_ids(v) for v in value]
        if isinstance(value, dict):
            return {replace_ids(k): replace_ids(v) for k, v in value.items()}
        return value

    for data in w.data.values():
        data.files = replace_ids(data.files)
        data.features = replace_ids(data.features)
    w.cluster_rows = replace_ids(w.cluster_rows)
    w.flag_rows = replace_ids(w.flag_rows)
    w.vlm = replace_ids(w.vlm)
    w.routing_tables = [
        pa.Table.from_pylist(replace_ids(t.to_pylist()), schema=t.schema) for t in w.routing_tables
    ]
    if with_decode:
        refs = []
        for ref in w.refs:
            with store.shard_writer("decode", ref.shard_id, "decode-hash", "decode-input") as writer:
                writer.write_parquet(
                    "features.parquet", pa.table({"content_id": [], "thumb_shard": [], "thumb_offset": []})
                )
            state = store.read_state("decode", ref.shard_id)
            refs.append(ShardRef(ref.source_id, ref.shard_id, state.attempt_id))
        w.refs = refs
    w.vlm = [
        dict(r, warnings=[]) for r in w.vlm
    ]  # the double's `vlm_calls` rows carry the real table's warnings column
    assert run_decisions(store, S8, w, run_id="r1").status == "done"
    return store, w, committed_shards(store, S8, w)


def _manifest(root: Path, source: str = "a", run: str = "r1") -> pa.Table:
    doc = json.loads((root / "data" / "exports" / "latest.json").read_bytes())
    assert doc["run_id"] == run
    return pq.read_table(root / "data" / doc["manifests"][source])


def _column(table: pa.Table) -> dict[str, float | None]:
    return dict(zip(table["relative_path"].to_pylist(), table["aesthetic_score"].to_pylist(), strict=True))


def _stage(store: Any, settings: ExportSettings, shards: list[Any], client: DoubleClient, root: Path) -> Any:
    ref = _ref(settings)
    assets = load_source(root, settings.aesthetic)  # type: ignore[arg-type]
    assert isinstance(assets, V.VlmAssets)
    return run_aesthetic_vlm(
        store, ref, assets, decision_items(store, shards), client, role_mode="structured_answer",
        read_image=lambda source, rel: b"img:" + rel.encode(), prefetch=2, commit=2,
    )  # fmt: skip


# ---- end to end: the head source ---------------------------------------------------------------------------------------
def test_run_export_head_source_writes_the_column(root: Path) -> None:
    store, w, shards = _decided(root, with_decode=True)
    head_file = root / "h.parquet"
    sha = write_head(head_file, weights=[1.0, 2.0, 3.0], bias=0.25, binding=binding_of(ACTIVE))
    ids = [i.content_id for i in decision_items(store, shards)]
    vectors = {cid: np.array([i + 1.0, 0.0, 1.0], np.float32) for i, cid in enumerate(ids)}
    table = vectors_table(ids, np.stack([vectors[c] for c in ids]))
    gpu_settings = GpuPassSettings.from_values(gp_values(root))
    for ref, _ in shards:  # the S2 shard of every decode shard (the double writes every id into each)
        decode = store.read_state("decode", ref.shard_id)
        projection = projected_digest(
            store, decode, "features.parquet", ("content_id", "thumb_shard", "thumb_offset"), thumbnails=True
        )
        with store.shard_writer(
            "gpu_pass", ref.shard_id, stage_hash_of(gpu_settings), input_digest_of(ref.shard_id, projection)
        ) as writer:
            writer.write_parquet("embedding.parquet", table)
    block = {"enabled": True, "source": "head", "head": {"path": "h.parquet", "sha256": sha}}
    on = ExportSettings.from_values(
        {"purpose": "smoke", "export": export_block(), "aesthetic": block}, ACTIVE, MODEL_REF
    )
    assert on.aesthetic is not None
    on = replace(on, aesthetic=replace(on.aesthetic, gpu_settings=gpu_settings))
    assert run_export(store, on, S8, w, run_id="r1").status == "done"
    column = _column(_manifest(root))
    assert column["cats/1.jpg"] == pytest.approx(
        float(vectors[V_ID("cats/1.jpg", store, shards)] @ [1, 2, 3]) + 0.25
    )
    assert column["notes.txt"] is None  # never decoded: no content id, no vector, null (never 0)
    assert _manifest(root).schema.field("aesthetic_score").type == pa.float32()
    assert (
        run_export(store, on, S8, w, run_id="r2").status == "resumed"
    )  # same head, same vectors: nothing rebuilt


def V_ID(path: str, store: Any, shards: list[Any]) -> str:
    return next(i.content_id for i in decision_items(store, shards) if i.relative_path == path)


# ---- end to end: the vlm source ----------------------------------------------------------------------------------------
def test_run_export_vlm_source_budget_stop_resume_and_nulls(root: Path) -> None:
    store, w, shards = _decided(root)
    settings = vlm_settings(vlm_block(root))
    ref = _ref(settings)
    ids = [i.content_id for i in decision_items(store, shards)]
    assert len(ids) == 7  # c1..c7: the exact duplicate (cats/3) shares c1, so it is asked once
    answers = _confidences(ref, ids)
    first = DoubleClient(answers, budget=3)
    summary = _stage(store, settings, shards, first, root)
    assert len(first.asked) == 4  # three answered and the one the ledger refused: the stop pulls nothing more
    assert (
        first.asked[0].image == b"img:cats/1.jpg"
    )  # c1 is read from its first occurrence, not from its copy cats/3
    assert (summary.n_answered, summary.n_sent, summary.stop) == (3, 3, "BUDGET_EXHAUSTED")
    assert summary.reasons == {"no_answer": 4} and not summary.done
    assert (
        run_export(store, settings, S8, w, run_id="r1").status == "done"
    )  # a partial export is built: nulls, no guess
    column = _column(_manifest(root)) | _column(_manifest(root, "f"))
    scored = {p: v for p, v in column.items() if v is not None}
    assert (
        len(scored) == 4
    )  # c1, c2, c3 answered (content-id order); cats/3 is a copy of c1 and shares its score
    assert (
        column["cats/1.jpg"]
        == column["cats/3.jpg"]
        == pytest.approx(expected_score(answers[V.ask_key(ref, V_ID("cats/1.jpg", store, shards))]))
    )
    assert (
        column["dogs/2.jpg"] is None and column["notes.txt"] is None
    )  # c4 was never asked: null, not a guess
    # resume: only the four unanswered images are asked, and S9 rebuilds because the answer shards changed
    second = DoubleClient(answers)
    done = _stage(store, settings, shards, second, root)
    assert (done.n_stored, done.n_asked, done.n_answered, done.stop, done.reasons) == (3, 4, 4, None, {})
    assert {r.request_id for r in second.asked} == {
        V.ask_key(ref, c) for c in ids[3:]
    }  # exactly the unanswered ones
    assert run_export(store, settings, S8, w, run_id="r2").status == "done"
    full = _column(_manifest(root, "a", "r2")) | _column(
        _manifest(root, "f", "r2")
    )  # the rebuild is published under r2
    assert (
        sum(v is not None for v in full.values()) == 8 and full["notes.txt"] is None
    )  # 9 rows, only notes.txt null
    assert run_export(store, settings, S8, w, run_id="r3").status == "resumed"
    third = DoubleClient(answers)
    assert (
        _stage(store, settings, shards, third, root).n_asked == 0 and third.sent == 0
    )  # a finished run sends nothing


def test_stage_marks_unreadable_images_and_stores_nothing_for_them(root: Path) -> None:
    store, _w, shards = _decided(root)
    settings = vlm_settings(vlm_block(root))
    ref = _ref(settings)
    assets = load_source(root, settings.aesthetic)  # type: ignore[arg-type]
    assert isinstance(assets, V.VlmAssets)
    items = decision_items(store, shards)
    client = DoubleClient(_confidences(ref, [i.content_id for i in items]))

    def read(source: str, rel: str) -> bytes:
        if rel == "cats/2.jpg":
            raise OSError("mount gone")
        return b"img:" + rel.encode()

    summary = run_aesthetic_vlm(
        store,
        ref,
        assets,
        items,
        client,
        role_mode="structured_answer",
        read_image=read,
        prefetch=1,
        commit=5,
    )
    assert summary.n_unreadable == 1 and not summary.done
    assert summary.reasons == {"image_unreadable": 1} and summary.n_answered == len(items) - 1


# ---- settings, assets and scoring --------------------------------------------------------------------------------------
def test_v3_prompt_file_reproduces_the_experiment_digest_and_texts() -> None:
    prompt = V.parse_prompt(PROMPT_FILE.read_bytes(), "0" * 64)
    assert prompt.id == "aesthetic_abcd_anchored_v1" and prompt.letters == ("A", "B", "C", "D")
    assert V.prompts_digest(prompt.first_token, prompt.structured) == V3_PROMPTS_SHA256
    assert prompt.first_token.endswith("Answer with one letter.") and "\n" not in prompt.first_token


def test_vlm_keys_override_changes_the_stage_hash_and_off_is_unchanged(root: Path) -> None:
    base = ExportSettings.from_values({"export": export_block()}).stage_hash
    block = vlm_block(root)
    on = vlm_settings(block)
    assert on.stage_hash != base
    other_role = copy.deepcopy(IDENT) | {"backend": IDENT["backend"] | {"model_id": "model-2"}}
    changed = {
        "identity": vlm_settings(block, other_role),
        "role": vlm_settings(block | {"vlm": block["vlm"] | {"role": "other"}}),
        "prompt": vlm_settings(
            block | {"vlm": block["vlm"] | {"prompt": {"path": "p2.md", "sha256": "b" * 64}}}
        ),
        "scores": vlm_settings(
            block | {"vlm": block["vlm"] | {"scores": {"path": "s2.parquet", "sha256": "c" * 64}}}
        ),
    }
    assert len({s.stage_hash for s in changed.values()} | {on.stage_hash}) == 5  # every key reaches the hash
    disabled = block | {"enabled": False}
    assert ExportSettings.from_values({"export": export_block(), "aesthetic": disabled}).stage_hash == base


@pytest.mark.parametrize(
    ("change", "text"),
    [
        ({"vlm": None}, "aesthetic.vlm is required"),
        ({"vlm": {"role": "r"}}, "aesthetic.vlm.prompt is missing"),
        (
            {
                "vlm": {
                    "role": "",
                    "prompt": {"path": "p", "sha256": "a" * 64},
                    "scores": {"path": "s", "sha256": "a" * 64},
                }
            },
            "role",
        ),
        (
            {
                "vlm": {
                    "role": "r",
                    "prompt": {"path": "p", "sha256": "xyz"},
                    "scores": {"path": "s", "sha256": "a" * 64},
                }
            },
            "64 lowercase hex",
        ),
        (
            {"vlm": {"role": "r", "prompt": {"path": "p", "sha256": "a" * 64}, "scores": {"path": "s"}}},
            "mapping with keys",
        ),
        (
            {
                "vlm": {
                    "role": "r",
                    "prompt": {"path": "p", "sha256": "a" * 64},
                    "scores": {"path": "s", "sha256": "a" * 64},
                    "x": 1,
                }
            },
            "unknown keys",
        ),
    ],
)
def test_vlm_block_refusals(change: dict[str, Any], text: str, root: Path) -> None:
    block = vlm_block(root) | change
    with pytest.raises(ExportConfigError, match=text):
        vlm_settings(block)


def test_vlm_enabled_needs_the_profile_identity(root: Path) -> None:
    with pytest.raises(ExportConfigError, match="profile config"):
        ExportSettings.from_values({"export": export_block(), "aesthetic": vlm_block(root)})


def test_assets_refuse_a_swapped_or_unbound_file(root: Path) -> None:
    block = vlm_block(root)
    ref = _ref(vlm_settings(block))
    assert isinstance(V.load_assets(root, ref), V.VlmAssets)
    for rel, sha, what in (
        ("prompts/x.md", ref.prompt_sha256, "is not a file"),
        ("../outside", ref.prompt_sha256, "outside"),
    ):
        with pytest.raises(AestheticConfigError, match=what):
            V.load_assets(root, VlmRef(ref.role, rel, sha, ref.scores_path, ref.scores_sha256, ref.identity))
    with pytest.raises(AestheticConfigError, match="pins"):
        V.load_assets(
            root,
            VlmRef(ref.role, ref.prompt_path, "d" * 64, ref.scores_path, ref.scores_sha256, ref.identity),
        )
    for override, text in (
        ({"provider": "gemini"}, "another provider"),
        ({"model_id": "model-9"}, "another model_id"),
        ({"image_max_side": 512}, "another image_max_side"),
        ({"prompts_sha256": "e" * 64}, "another prompts_sha256"),
        ({"letters": ["A", "B", "C", "E"]}, "another letters"),
        ({"form": "choice"}, "serves confidence only"),
        ({"mode": "generate"}, "malformed"),
        ({"scores": [6.0, 5.0, 5.5, 6.0]}, "malformed"),
        ({"scores": [5.0, 5.0, 5.5, float("nan")]}, "malformed"),
    ):
        sha = write_scores(root / "scores.parquet", **override)
        with pytest.raises(AestheticConfigError, match=text):
            V.load_assets(
                root,
                VlmRef(ref.role, ref.prompt_path, ref.prompt_sha256, "scores.parquet", sha, ref.identity),
            )
    wrong = IDENT | {"role": IDENT["role"] | {"prompt_id": "another_v1"}}
    sha = write_scores(root / "scores.parquet", prompt_id="another_v1")
    with pytest.raises(AestheticConfigError, match="prompt file is"):
        V.load_assets(
            root, VlmRef(ref.role, ref.prompt_path, ref.prompt_sha256, "scores.parquet", sha, wrong)
        )


def test_score_answer_forms_modes_and_reasons() -> None:
    conf = V.ScoreMap(("A", "B", "C", "D"), "structured_answer", "confidence", tuple(LETTER_SCORES), "s" * 64)
    probs = V.ScoreMap(("A", "B", "C", "D"), "score_first_token", "expected", tuple(LETTER_SCORES), "s" * 64)

    def answer(
        mode: str, p: tuple[float | None, ...], status: str = "ok", reason: str | None = None
    ) -> Answer:
        return Answer(
            "k", status, 1, reason=reason, scoring_mode=mode, p_a=p[0], p_b=p[1], p_c=p[2], p_d=p[3]
        )

    unnormalised = answer(
        "structured_answer", (0.2, 0.4, 1.2, 0.2)
    )  # sums to 2: confidences are normalised first
    assert V.score_answer(conf, unnormalised)[0] == pytest.approx(0.1 * 5 + 0.2 * 5 + 0.6 * 5.5 + 0.1 * 6)
    assert V.score_answer(probs, answer("score_first_token", (0.0, 0.0, 0.0, 1.0)))[0] == pytest.approx(6.0)
    assert V.score_answer(conf, answer("score_first_token", (0.1, 0.1, 0.1, 0.7))) == (None, V.MODE_MISMATCH)
    assert V.score_answer(conf, answer("structured_answer", (0.0, 0.0, 0.0, 0.0))) == (None, V.UNUSABLE)
    assert V.score_answer(conf, answer("structured_answer", (0.5, None, 0.2, 0.3))) == (None, V.UNUSABLE)
    assert V.score_answer(conf, answer("structured_answer", (-0.1, 0.5, 0.3, 0.3))) == (None, V.UNUSABLE)
    assert V.score_answer(conf, answer("structured_answer", (0, 0, 0, 0), "failed", "REQUEST_REJECTED")) == (
        None,
        "failed:REQUEST_REJECTED",
    )
    assert V.score_answer(conf, answer("structured_answer", (0, 0, 0, 0), "refused")) == (None, "refused")


def test_ask_key_binds_what_is_asked_and_not_how_it_is_read(root: Path) -> None:
    ref = _ref(vlm_settings(vlm_block(root)))
    key = V.ask_key(ref, "c1")
    assert key == V.ask_key(ref, "c1") and key != V.ask_key(ref, "c2")
    other_model = VlmRef(
        ref.role,
        ref.prompt_path,
        ref.prompt_sha256,
        ref.scores_path,
        ref.scores_sha256,
        IDENT | {"backend": {"provider": "anthropic", "model_id": "m2", "revision": None}},
    )
    assert V.ask_key(other_model, "c1") != key
    other_prompt = VlmRef(
        ref.role, ref.prompt_path, "f" * 64, ref.scores_path, ref.scores_sha256, ref.identity
    )
    assert V.ask_key(other_prompt, "c1") != key
    refit = VlmRef(ref.role, ref.prompt_path, ref.prompt_sha256, "other.parquet", "9" * 64, ref.identity)
    assert V.ask_key(refit, "c1") == key  # a refit reinterprets the stored answers and buys nothing


def test_column_scores_refuse_the_wrong_loaded_kind(root: Path) -> None:
    store, _w, shards = _decided(root)
    settings = vlm_settings(vlm_block(root))
    assert settings.aesthetic is not None
    head = write_head(root / "h.parquet", weights=[1.0], bias=0.0)
    from curation.aesthetic import load_head

    block = {"enabled": True, "source": "head", "head": {"path": "h.parquet", "sha256": head}}
    head_settings = ExportSettings.from_values(
        {"export": export_block(), "aesthetic": block}, ACTIVE, MODEL_REF
    )
    assert head_settings.aesthetic is not None
    loaded_head = load_head(root, head_settings.aesthetic)
    with pytest.raises(AestheticConfigError, match="prompt and letter scores"):
        column_scores(store, settings.aesthetic, shards, loaded_head)
    assets = load_source(root, settings.aesthetic)
    with pytest.raises(AestheticConfigError, match="head file"):
        column_scores(store, head_settings.aesthetic, shards, assets)


def test_digest_binds_the_scores_pin_and_every_answer_shard() -> None:
    entry = SimpleNamespace(key="aesthetic_vlm/s/a/answers.parquet", size=3, sha256="1" * 64)
    state = SimpleNamespace(shard="s0", attempt_id="a1", stage_hash=V.LAYOUT, input_digest="d", files=[entry])
    base = V.digest_parts("5" * 64, [state])  # type: ignore[list-item]
    assert base[:2] == ["aesthetic_vlm", "5" * 64] and entry.sha256 in "".join(base)
    assert V.digest_parts("6" * 64, [state]) != base  # type: ignore[list-item]
    assert V.digest_parts("5" * 64, [state, state]) != base  # type: ignore[list-item]
    entry2 = SimpleNamespace(key=entry.key, size=3, sha256="2" * 64)
    other = SimpleNamespace(
        shard="s0", attempt_id="a1", stage_hash=V.LAYOUT, input_digest="d", files=[entry2]
    )
    assert V.digest_parts("5" * 64, [other]) != base  # type: ignore[list-item]
    assert json.dumps(base)  # plain strings only
