"""T-AESSCORE fix round 2: a stage that cannot make progress is not done, and a fitted letter-score artifact is accepted only
under the identity it was fitted on.

Labelled doubles: `ScriptedClient` stands in for `VlmClient.dispatch` (no network, no paid call; its outcomes are scripted
per request), the S8 decisions come from the decision tests' `MemInputs` double, the fitted letter scores are tiny
synthetic Parquet files written by `write_scores` (never a fitted artifact)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pyarrow as pa
import pytest
from test_aesthetic_sources_e2e import (
    IDENT,
    DoubleClient,
    _confidences,
    _decided,
    _ref,
    _stage,
    vlm_block,
    vlm_settings,
    write_scores,
)

from curation.aesthetic import AestheticConfigError
from curation.aesthetic import vlm as V
from curation.aesthetic.head import EMBEDDING_FILE
from curation.aesthetic.head import read_scores as head_read_scores
from curation.aesthetic.settings import VlmRef
from curation.aesthetic.vlm_stage import decision_items
from curation.vlm.errors import LedgerError, ProviderUnavailable, RequestTooLarge, TransportError
from curation.vlm.stage import BACKEND_DOWN
from curation.vlm.types import Outcome, VlmRequest


class ScriptedClient(DoubleClient):
    """TEST DOUBLE: the n-th request (0-based) gets `plan(n)`: None answers it, an exception fails it with `attempts`."""

    def __init__(
        self, answers: dict[str, dict[str, float]], plan: Callable[[int], Exception | None], attempts: int = 3
    ):
        super().__init__(answers)
        self.plan, self.attempts, self.calls = plan, attempts, 0
        self.settings = SimpleNamespace(backends={"b": SimpleNamespace(max_concurrency=2)})

    def _outcome(self, request: VlmRequest) -> Outcome:
        n, self.calls = self.calls, self.calls + 1
        error = self.plan(n)
        if error is None:
            return super()._outcome(request)
        sent = 0 if isinstance(error, LedgerError | RequestTooLarge) else self.attempts
        self.sent += sent
        return Outcome(request.request_id, None, error, sent)


def _unavailable() -> Exception:
    return ProviderUnavailable("down", status=503, attempts=3)


# ---- F1/G1: a down backend stops the stage, a retryable no-answer keeps it not done ------------------------------------
def test_a_down_backend_stops_the_stage_with_the_s7_reason_and_keeps_the_paid_answers(root: Path) -> None:
    store, _w, shards = _decided(root)
    settings = vlm_settings(vlm_block(root))
    ref = _ref(settings)
    ids = [i.content_id for i in decision_items(store, shards)]
    assert len(ids) >= 4
    client = ScriptedClient(_confidences(ref, ids), lambda n: None if n < 2 else _unavailable())
    summary = _stage(store, settings, shards, client, root)
    assert summary.stop == BACKEND_DOWN and not summary.done
    assert summary.n_answered == 2  # the answers paid before the window are stored
    assert (
        client.calls == 3 and summary.n_sent == 2 + 3
    )  # one failed request of 3 attempts, then nothing more is asked
    assert summary.retryable == {"PROVIDER_UNAVAILABLE": 1}
    assert "stopped: BACKEND_DOWN" in summary.lines()
    # the rerun with a healthy backend asks only the rest and finishes
    healthy = ScriptedClient(_confidences(ref, ids), lambda n: None)
    again = _stage(store, settings, shards, healthy, root)
    assert healthy.calls == len(ids) - 2 and again.stop is None and again.done


def test_a_transport_error_window_stops_too(root: Path) -> None:
    store, _w, shards = _decided(root)
    settings = vlm_settings(vlm_block(root))
    ids = [i.content_id for i in decision_items(store, shards)]
    client = ScriptedClient(
        _confidences(_ref(settings), ids), lambda n: TransportError("connect", "refused"), attempts=1
    )
    summary = _stage(store, settings, shards, client, root)
    assert summary.stop == BACKEND_DOWN and not summary.done and client.calls == 1 and summary.n_sent == 1


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (LedgerError("busy"), "LEDGER_CONTENTION"),
        (RequestTooLarge("too big"), "CLIENT_CONFIG"),
    ],
)
def test_a_retryable_no_answer_without_a_stop_leaves_the_step_not_done(
    root: Path, error: Exception, reason: str
) -> None:
    store, _w, shards = _decided(root)
    settings = vlm_settings(vlm_block(root))
    ref = _ref(settings)
    ids = [i.content_id for i in decision_items(store, shards)]
    client = ScriptedClient(_confidences(ref, ids), lambda n: error if n == 1 else None)
    summary = _stage(store, settings, shards, client, root)
    assert summary.stop is None and summary.retryable == {reason: 1}
    assert summary.reasons == {V.NO_ANSWER: 1} and summary.n_unanswered == 1
    assert not summary.done  # one image has no stored answer: the step is NOT_RUN, not DONE
    assert client.calls == len(ids)
    healthy = ScriptedClient(_confidences(ref, ids), lambda n: None)
    assert _stage(store, settings, shards, healthy, root).done and healthy.calls == 1


# ---- F2, F3/G2: the fitted artifact is accepted only under the identity it was fitted on --------------------------------
def _refuse(root: Path, identity: dict[str, Any], match: str, **record: Any) -> None:
    ref = _ref(vlm_settings(vlm_block(root)))
    sha = write_scores(root / "scores.parquet", **record)
    changed = VlmRef(ref.role, ref.prompt_path, ref.prompt_sha256, "scores.parquet", sha, identity)
    with pytest.raises(AestheticConfigError, match=match):
        V.load_assets(root, changed)


def _with_identity(path: tuple[str, ...], value: Any) -> dict[str, Any]:
    import copy

    out: dict[str, Any] = copy.deepcopy(IDENT)
    cur = out
    for step in path[:-1]:
        cur = cur[step]
    cur[path[-1]] = value
    return out


@pytest.mark.parametrize(
    "change",
    [
        (("backend", "revision"), "another-revision"),
        (("backend", "logprobs"), "required"),
        (("backend", "extra_body"), {"k": 1}),
        (("backend", "thinking_off_wire"), {"thinking": {"type": "disabled"}}),
        (("backend", "dialect"), "other"),
        (("backend", "structured_max_tokens"), 77),
        (("image", "resample"), "nearest"),
        (("image", "max_pixels"), 1000),
        (("role", "sampling"), {"temperature": 0.7}),
        (("role", "reasoning"), {"mode": "on"}),
    ],
    ids=lambda c: ".".join(c[0]) if isinstance(c, tuple) and c and isinstance(c[0], tuple) else None,
)
def test_the_fitted_artifact_is_refused_when_any_identity_field_differs(
    root: Path, change: tuple[tuple[str, ...], Any]
) -> None:
    # the artifact below records the digest of `IDENT`; the profile's identity differs in exactly one field
    _refuse(root, _with_identity(*change), "another identity_sha256")


def test_an_artifact_without_the_identity_digest_is_refused_with_the_refit_command(root: Path) -> None:
    ref = _ref(vlm_settings(vlm_block(root)))
    import pyarrow.parquet as pq

    path = root / "scores.parquet"
    write_scores(path)
    row = pq.read_table(path).to_pylist()[0]
    del row[V.IDENTITY_FIELD]  # the layout of an artifact fitted before the digest existed
    pq.write_table(pa.Table.from_pylist([row]), path)
    import hashlib

    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    old = VlmRef(ref.role, ref.prompt_path, ref.prompt_sha256, "scores.parquet", sha, ref.identity)
    with pytest.raises(AestheticConfigError, match=r"identity_sha256 \(None\).*fit-vlm"):
        V.load_assets(root, old)


def test_the_fitted_artifact_is_accepted_under_its_own_identity(root: Path) -> None:
    ref = _ref(vlm_settings(vlm_block(root)))
    assert isinstance(V.load_assets(root, ref), V.VlmAssets)


def test_a_role_mode_that_cannot_produce_the_fitted_mode_is_refused_before_any_call(root: Path) -> None:
    ref = _ref(vlm_settings(vlm_block(root)))
    first_token = _with_identity(("role", "mode"), "score_first_token")
    # the fit saw the structured answer; the role would send first-token requests: refused at load, nothing is asked
    _refuse(root, first_token, "answer mode 'structured_answer'")
    # and the other way round: a first-token fit under a structured role
    sha = write_scores(root / "scores.parquet", mode="score_first_token", form="expected")
    structured = VlmRef(ref.role, ref.prompt_path, ref.prompt_sha256, "scores.parquet", sha, ref.identity)
    with pytest.raises(AestheticConfigError, match="'score_first_token'"):
        V.load_assets(root, structured)


# ---- F5: a null model id is not the model ------------------------------------------------------------------------------
def test_a_null_model_id_in_a_vector_row_is_refused(tmp_path: Path) -> None:
    class _Store:
        def read_table(self, state: Any, key: str) -> pa.Table:
            return pa.table(
                {
                    "content_id": ["a", "b"],
                    "model_id": ["m", None],
                    "vector": pa.array([[1.0, 2.0], [3.0, 4.0]], pa.list_(pa.float32(), 2)),
                }
            )

    state = SimpleNamespace(shard="s0", files=[SimpleNamespace(key="x/" + EMBEDDING_FILE)])
    with pytest.raises(AestheticConfigError, match="another model"):
        head_read_scores(_Store(), [state], SimpleNamespace(), "m")  # type: ignore[arg-type, list-item]
