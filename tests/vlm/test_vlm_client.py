"""The VLM client end to end against loopback TEST DOUBLES of the three provider families.

Linux and Python 3.11 reasoning (every test): the doubles bind 127.0.0.1 on an OS-chosen port, `ThreadPoolExecutor`,
`threading` and `urllib3` behave the same on 3.11 and 3.12; waits are injected (`sleep=`) or bounded by the double's
`stop_event`, never real backoff; the posix storage backend commits by atomic replace on Linux and Windows. A double is
never live evidence: it shows what the client sends and does with an answer of the assumed shape."""

from __future__ import annotations

import base64
import io
import itertools
import logging
import re
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from curation.storage import Storage
from curation.vlm import (
    BudgetExhausted,
    CapabilityMismatch,
    ImageTransportUnsupported,
    LedgerError,
    MalformedResponse,
    Outcome,
    ProviderRejected,
    ProviderUnavailable,
    QuotaExhausted,
    UnexpectedFailure,
    VlmClient,
    VlmConfigError,
    VlmError,
    VlmRequest,
    VlmResult,
    VlmSettings,
)
from curation.vlm.adapters.anthropic import AnthropicAdapter
from curation.vlm.client import Dispatch
from curation.vlm.ledger import CallLedger, ProbeRecord, StorageLedgerStore
from curation.vlm.types import (
    MODE_FIRST_TOKEN,
    NON_LETTER_FIRST_TOKEN,
    OK,
    PARAM_OVERRIDDEN,
    PARAM_UNSUPPORTED,
    REFUSED,
    SCHEMA_INVALID,
    SCORING_FALLBACK,
)
from doubles import STRUCTURED_OK, Double, Received, Reply, anthropic_reply, gemini_reply, openai_reply
from vlm_helpers import DUMMY_KEYS, FOUR, LETTERS, image_bytes, make_profile, write_key

KEY = "sk-DUMMY-client-4242"
IMG = image_bytes((64, 32), "PNG")
OK_LLAMA = lambda r: Reply(200, openai_reply(FOUR))  # noqa: E731


def req(
    i: int = 0, *, image: bytes | None = IMG, fallback: str | None = None, role: str = "scorer"
) -> VlmRequest:
    return VlmRequest(
        request_id=f"r{i}",
        role=role,
        prompt_text="Which option?",
        image=image,
        answer_letters=LETTERS,
        fallback_prompt_text=fallback,
    )


class Rig:
    """One profile, one storage layer, one client; the sleeps the client asked for are recorded, never slept."""

    def __init__(
        self, root: Path, store: Storage, *, roles: tuple[str, ...] = ("scorer",), **profile_args: Any
    ) -> None:
        self.root, self.store = root, store
        self.sleeps: list[float] = []
        self.settings: VlmSettings = VlmSettings.from_config(make_profile(root, **profile_args), root, roles)
        self.client = self.new_client()

    def new_client(self) -> VlmClient:
        return VlmClient(self.settings, self.store, sleep=self.sleeps.append)

    @property
    def backend(self) -> Any:
        return self.settings.backends[self.settings.roles["scorer"].backend]

    def spent(self) -> int:
        return CallLedger(StorageLedgerStore(self.store), self.settings.ledger_folder).count(self.backend)

    def one(self, request: VlmRequest | None = None) -> Outcome:
        (out,) = self.client.run([request or req()])
        return out


@pytest.fixture
def rigs() -> Iterator[Callable[..., Rig]]:
    made: list[Rig] = []

    def factory(root: Path, store: Storage, **kw: Any) -> Rig:
        rig = Rig(root, store, **kw)
        made.append(rig)
        return rig

    yield factory
    for rig in made:
        rig.client.close()


def main_rig(
    rigs: Callable[..., Rig], root: Path, store: Storage, d: Double, budget: int = 100, **kw: Any
) -> Rig:
    kw.setdefault("budgets", {"main": budget})
    return rigs(root, store, urls={"main": d.url}, **kw)


def claude_rig(
    rigs: Callable[..., Rig], root: Path, store: Storage, d: Double, budget: int = 100, **kw: Any
) -> Rig:
    write_key(root, DUMMY_KEYS["cloud_claude"], KEY)
    return rigs(
        root,
        store,
        urls={"cloud_claude": d.url},
        scorer="cloud_claude",
        budgets={"cloud_claude": budget},
        **kw,
    )


def result_of(out: Outcome) -> VlmResult:
    assert out.error is None, repr(out.error)
    assert out.result is not None and out.sent
    return out.result


def tweak_backend(backend: str, **values: Any) -> Callable[[dict[str, Any]], None]:
    def apply(data: dict[str, Any]) -> None:
        target = data["vlm"]["backends"][backend]
        for key, value in values.items():
            # `retries` and `admission` are blocks: a test names the keys it changes and keeps the helper's other values
            target[key] = {**target[key], **value} if key in ("retries", "admission") else value

    return apply


# ---- first-token scoring and the probe ---------------------------------------------------------------------------------


def test_vlm_client_first_token_flow_probe_is_the_first_real_request(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK_LLAMA)
    rig = main_rig(rigs, root, posix_store, d)
    out = rig.client.run([req(0), req(1)])
    a, b = result_of(out[0]), result_of(out[1])
    assert (a.probe, b.probe) == (True, False)  # the probe is the first real request: no extra call
    assert d.count == 2 and rig.spent() == 2
    assert a.scoring_mode == "score_first_token" and a.status == OK and a.structured is None
    ft = a.first_token
    assert ft is not None and ft.first_token == "C" and ft.p is not None
    assert ft.p["C"] == pytest.approx(0.7) and sum(ft.p.values()) == pytest.approx(1.0)
    assert (a.attempts, a.budget_used, a.endpoint_index) == (1, 1, 0) and a.provider == "openai_compatible"
    body = d.received[0].json
    assert (
        d.received[0].path == "/v1/chat/completions" and body["max_tokens"] == 1 and body["logprobs"] is True
    )
    assert body["chat_template_kwargs"] == {"enable_thinking": False}  # thinking off in every request
    url = body["messages"][0]["content"][0]["image_url"]["url"]
    assert base64.b64decode(url.split(",", 1)[1]) == IMG  # image_max_side null: the original bytes
    assert a.raw["body"]["choices"][0]["message"]["content"] == "C"  # the scrubbed record of the answer


def test_vlm_client_second_run_reuses_the_plan_without_a_probe(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK_LLAMA)
    rig = main_rig(rigs, root, posix_store, d)
    assert result_of(rig.one()).probe is True
    again = result_of(rig.one(req(1)))
    assert again.probe is False and d.count == 2
    assert rig.client.call(req(2)).probe is False and d.count == 3


def test_vlm_client_missing_logprobs_at_the_probe_fall_back_to_a_structured_answer_in_two_calls(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(lambda r: Reply(200, openai_reply(None, content=STRUCTURED_OK)))
    d.script.append(
        Reply(200, openai_reply(None, content="C"))
    )  # the probe's first call: an answer with no logprobs
    rig = main_rig(rigs, root, posix_store, d)
    a = result_of(rig.one(req(0, fallback="Answer in JSON.")))
    assert d.count == 2 and rig.spent() == 2 and a.budget_used == 2  # the probe and its fallback both count
    assert a.scoring_mode == "structured_answer" and a.first_token is None and a.probe is True
    assert a.structured is not None and a.structured.choice == "C"
    assert a.structured.verbal_confidence["C"] == pytest.approx(0.7)
    assert SCORING_FALLBACK in {w.code for w in a.warnings}
    second = d.received[1].json
    assert second["max_tokens"] == rig.backend.structured_max_tokens and "logprobs" not in second
    assert second["response_format"]["type"] == "json_schema"
    assert "Answer in JSON." in second["messages"][0]["content"][1]["text"]  # the caller's fallback prompt
    assert [w.code for _, w in rig.client.run_warnings()].count(SCORING_FALLBACK) == 1
    nxt = result_of(rig.one(req(1)))  # the fallback is now the plan: one call, no probe
    assert nxt.scoring_mode == "structured_answer" and nxt.probe is False and d.count == 3


def test_vlm_client_a_new_client_reuses_the_stored_probe_record(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(lambda r: Reply(200, openai_reply(None, content=STRUCTURED_OK)))
    rig = main_rig(rigs, root, posix_store, d)
    result_of(rig.one())  # no logprobs at all: probe, then the fallback
    before = d.count
    resumed = rig.new_client()
    try:
        (out,) = resumed.run([req(5)])
    finally:
        resumed.close()
    r = result_of(out)
    assert d.count == before + 1  # exactly one call: the stored record said "structured_answer", no new probe
    assert r.probe is False and r.scoring_mode == "structured_answer" and r.budget_used == before + 1


def test_vlm_client_a_stored_probe_record_that_the_role_cannot_use_is_refused_before_any_send(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK_LLAMA)
    rig = main_rig(rigs, root, posix_store, d)
    role = rig.settings.roles["scorer"]
    shape = rig.client._shape(role, rig.backend)  # noqa: SLF001 - the key a probe record is stored under
    rig.client._ledger.save_probe(  # noqa: SLF001
        rig.backend,
        ProbeRecord(shape, "main", rig.backend.provider, rig.backend.model_id, "generate", True, {}),
    )
    out = rig.one()
    assert isinstance(out.error, LedgerError) and out.sent is False and d.count == 0


def test_vlm_client_anthropic_has_no_logprobs_so_the_fallback_is_static_and_one_call(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(lambda r: Reply(200, anthropic_reply(STRUCTURED_OK)))
    rig = claude_rig(rigs, root, posix_store, d)
    r = result_of(rig.one())
    assert d.count == 1 and r.scoring_mode == "structured_answer" and r.structured is not None
    assert SCORING_FALLBACK in {w.code for w in r.warnings}
    got = d.received[0]
    assert got.path == "/v1/messages" and got.headers["x-api-key"] == KEY and got.headers["anthropic-version"]
    body = got.json
    assert body["thinking"] == {"type": "disabled"} and "output_config" in body and "logprobs" not in body
    assert body["max_tokens"] == rig.backend.structured_max_tokens
    assert KEY not in got.path and KEY.encode() not in got.body


def test_vlm_client_gemini_scores_first_token_with_a_header_key_and_a_small_budget(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    probs = {"C": 0.7, "A": 0.05, "B": 0.1, "D": 0.15}
    d = make_double(lambda r: Reply(200, gemini_reply("C", probs=probs)))
    write_key(root, DUMMY_KEYS["cloud_gemini"], KEY)
    rig = rigs(
        root,
        posix_store,
        urls={"cloud_gemini": d.url},
        scorer="cloud_gemini",
        budgets={"cloud_gemini": 2},
        tweak=tweak_backend(
            "cloud_gemini", logprobs="probe"
        ),  # the dev example says unsupported for this model
    )
    out = rig.client.run([req(0), req(1), req(2)])
    done = [o for o in out if o.sent]
    assert len(done) == 2 and isinstance(out[2].error, BudgetExhausted) and d.count == 2
    r = result_of(out[0])
    assert (
        r.first_token is not None
        and r.first_token.p is not None
        and r.first_token.p["C"] == pytest.approx(0.7)
    )
    got = d.received[0]
    assert (
        got.path.endswith(":generateContent")
        and got.headers["x-goog-api-key"] == KEY
        and "key=" not in got.path
    )


def test_vlm_client_probe_off_and_logprobs_missing_is_a_capability_mismatch_never_a_silent_switch(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(lambda r: Reply(200, openai_reply(None, content="C")))
    rig = main_rig(
        rigs, root, posix_store, d, tweak=tweak_backend("main", capability_probe=False, logprobs="supported")
    )
    out = rig.one()
    assert isinstance(out.error, CapabilityMismatch) and out.sent is True and d.count == 1


def test_vlm_client_a_400_that_rejects_the_logprobs_field_is_a_fallback_at_the_probe_and_a_mismatch_after(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    rejected = Reply(400, {"error": {"param": "logprobs", "message": "logprobs is not supported"}})
    d = make_double(lambda r: Reply(200, openai_reply(None, content=STRUCTURED_OK)))
    d.script.append(rejected)
    first = main_rig(rigs, root, posix_store, d)
    r = result_of(first.one())  # probe: the provider refuses logprobs outright
    assert (
        r.scoring_mode == "structured_answer"
        and d.count == 2
        and SCORING_FALLBACK in {w.code for w in r.warnings}
    )
    # the drop itself is reported once per client (log and run_warnings); the result's own warnings carry the fallback
    assert [(w.code, w.field) for _, w in first.client.run_warnings()][0] == (
        PARAM_UNSUPPORTED,
        "logprobs.enabled",
    )
    other = make_double(OK_LLAMA)
    other.script.append(rejected)
    rig = main_rig(
        rigs,
        root,
        posix_store,
        other,
        tweak=tweak_backend("main", capability_probe=False, logprobs="supported"),
    )
    out = rig.one()  # no probe was allowed: the mode was decided, so the drop is a named mismatch
    assert isinstance(out.error, CapabilityMismatch) and other.count == 1


def test_vlm_client_probe_off_with_logprobs_just_scores(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK_LLAMA)
    rig = main_rig(
        rigs, root, posix_store, d, tweak=tweak_backend("main", capability_probe=False, logprobs="supported")
    )
    r = result_of(rig.one())
    assert r.probe is False and r.first_token is not None and d.count == 1


# ---- field drops, rejections and non-answers -----------------------------------------------------------------------------


def test_vlm_client_a_400_naming_a_droppable_field_drops_it_warns_and_is_remembered(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK_LLAMA)
    d.script.append(Reply(400, {"error": {"param": "top_k", "message": "top_k is not supported"}}))
    rig = main_rig(rigs, root, posix_store, d)
    r = result_of(rig.one())
    assert d.count == 2 and r.attempts == 2 and r.budget_used == 2  # the rejected call counted
    assert "top_k" in d.received[0].json and "top_k" not in d.received[1].json
    assert [(w.code, w.field) for w in r.warnings] == [(PARAM_UNSUPPORTED, "sampling.top_k")]
    assert ("main", r.warnings[0]) in rig.client.run_warnings()
    resumed = rig.new_client()
    try:
        (again,) = resumed.run([req(1)])
    finally:
        resumed.close()
    assert "top_k" not in d.received[2].json  # the probe record carried the drop: no second rejection
    assert d.count == 3 and result_of(again).warnings[0].field == "sampling.top_k"


@pytest.mark.parametrize(
    "body",
    [
        {"error": {"message": "invalid request"}},
        {"error": {"param": "max_tokens", "message": "max_tokens too large"}},  # required: never dropped
        {"error": {"param": "chat_template_kwargs", "message": "bad"}},  # the thinking switch: never dropped
        {"error": {"message": "temperature and seed are both wrong"}},  # two fields named: nothing is guessed
        b"<html>bad gateway page</html>",
    ],
)
def test_vlm_client_a_400_that_names_nothing_droppable_is_a_named_rejection(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double], body: Any
) -> None:
    d = make_double(lambda r: Reply(400, body))
    rig = main_rig(rigs, root, posix_store, d)
    out = rig.one()
    assert isinstance(out.error, ProviderRejected) and out.error.status == 400 and out.sent
    assert d.count == 1  # no retry of a request the provider called wrong


@pytest.mark.parametrize("status", [401, 403, 404, 422, 301])
def test_vlm_client_other_client_errors_and_redirects_are_final(
    rigs: Callable[..., Rig],
    root: Path,
    posix_store: Storage,
    make_double: Callable[..., Double],
    status: int,
) -> None:
    d = make_double(
        lambda r: Reply(status, {"error": {"message": "no"}}, {"location": "http://127.0.0.1:1/x"})
    )
    out = main_rig(rigs, root, posix_store, d).one()
    assert isinstance(out.error, ProviderRejected) and out.error.status == status and d.count == 1


def test_vlm_client_transient_statuses_are_retried_and_every_attempt_is_counted(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK_LLAMA)
    d.script.extend([Reply(503, {"error": {"message": "busy"}}), Reply(529, b"over")])
    rig = main_rig(
        rigs, root, posix_store, d, tweak=tweak_backend("main", retries={"max": 2, "backoff_s": 0.5})
    )
    r = result_of(rig.one())
    assert r.attempts == 3 and d.count == 3 and rig.spent() == 3 and r.budget_used == 3
    assert rig.sleeps == [0.5, 1.0]  # backoff_s * attempt: injected sleep, nothing slept


def test_vlm_client_the_exponential_backoff_shape_doubles_the_wait_of_each_retry(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    """Item 5: with `retries.backoff_shape: exponential` the wait before retry n is `backoff_s * 2 ** (n - 1)`."""
    d = make_double(OK_LLAMA)
    d.script.extend([Reply(503, {"error": {"message": "busy"}})] * 3)
    rig = main_rig(
        rigs,
        root,
        posix_store,
        d,
        tweak=tweak_backend("main", retries={"max": 3, "backoff_s": 0.5, "backoff_shape": "exponential"}),
    )
    assert result_of(rig.one()).attempts == 4
    assert rig.sleeps == [0.5, 1.0, 2.0]  # linear would be 0.5, 1.0, 1.5


@pytest.mark.parametrize(
    ("status", "error"), [(503, ProviderUnavailable), (500, ProviderUnavailable), (429, QuotaExhausted)]
)
def test_vlm_client_retries_stop_at_the_configured_maximum(
    rigs: Callable[..., Rig],
    root: Path,
    posix_store: Storage,
    make_double: Callable[..., Double],
    status: int,
    error: type,
) -> None:
    d = make_double(lambda r: Reply(status, {"error": {"message": "slow down"}}))
    rig = main_rig(rigs, root, posix_store, d)  # retries.max 2
    out = rig.one()
    assert isinstance(out.error, error) and getattr(out.error, "attempts", None) == 3
    assert d.count == 3 and rig.spent() == 3


def test_vlm_client_retry_after_is_honoured_up_to_the_profile_limit(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK_LLAMA)
    d.script.extend([Reply(429, {}, {"retry-after": "2"}), Reply(429, {}, {"retry-after": "20"})])
    rig = main_rig(
        rigs, root, posix_store, d, tweak=tweak_backend("main", retries={"max": 2, "backoff_s": 0.5})
    )
    result_of(rig.one())
    assert rig.sleeps == [2.0, 20.0]  # longer than timeout_s (5) and still waited in full: the limit is 30


@pytest.mark.parametrize(("status", "error"), [(429, QuotaExhausted), (503, ProviderUnavailable)])
def test_vlm_client_retry_after_above_the_profile_limit_gives_up_without_another_send(
    rigs: Callable[..., Rig],
    root: Path,
    posix_store: Storage,
    make_double: Callable[..., Double],
    status: int,
    error: type,
) -> None:
    """P3-4: waiting less would send an early retry, which is another counted call."""
    d = make_double(OK_LLAMA)
    d.script.append(Reply(status, {"error": {"message": "later"}}, {"retry-after": "31"}))
    rig = main_rig(rigs, root, posix_store, d, tweak=tweak_backend("main", retries={"max": 2}))
    out = rig.one()
    assert type(out.error) is error and "longer than retries.max_retry_after_s (30 s)" in str(out.error)
    assert d.count == 1 and rig.spent() == 1 and rig.sleeps == [] and out.attempts_sent == 1
    # the limit is a profile value: 31 s is fine when the profile allows 60
    ok = make_double(OK_LLAMA)
    ok.script.append(Reply(status, {}, {"retry-after": "31"}))
    rig2 = main_rig(
        rigs, root, posix_store, ok, tweak=tweak_backend("main", retries={"max": 2, "max_retry_after_s": 60})
    )
    result_of(rig2.one())
    assert rig2.sleeps == [31.0]


@pytest.mark.parametrize("retry_without_hint", [True, False])
def test_vlm_client_a_429_without_retry_after_follows_the_profile(
    rigs: Callable[..., Rig],
    root: Path,
    posix_store: Storage,
    make_double: Callable[..., Double],
    retry_without_hint: bool,
) -> None:
    d = make_double(OK_LLAMA)
    d.script.append(Reply(429, {"error": {"message": "spend cap"}}))
    rig = main_rig(
        rigs,
        root,
        posix_store,
        d,
        tweak=tweak_backend("main", retries={"retry_429_without_retry_after": retry_without_hint}),
    )
    out = rig.one()
    if retry_without_hint:
        assert result_of(out).attempts == 2 and d.count == 2
    else:
        assert isinstance(out.error, QuotaExhausted) and out.error.attempts == 1 and d.count == 1
        assert "no Retry-After is final" in str(out.error) and rig.spent() == 1


def test_vlm_client_backoff_jitter_is_spread_per_request_and_repeatable(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    """The jitter is derived from the request id and the retry number: no random source, so a rerun waits the same."""
    waits: dict[str, list[float]] = {}
    for request_id in ("a", "b", "a"):
        d = make_double(OK_LLAMA)
        d.script.extend([Reply(503, {}), Reply(503, {})])
        rig = main_rig(
            rigs,
            root,
            posix_store,
            d,
            tweak=tweak_backend("main", retries={"max": 2, "backoff_s": 1.0, "jitter": 0.5}),
        )
        request = VlmRequest(
            request_id=request_id, role="scorer", prompt_text="Which?", image=IMG, answer_letters=LETTERS
        )
        result_of(rig.one(request))
        if request_id in waits:
            assert rig.sleeps == waits[request_id]  # repeatable
        waits[request_id] = rig.sleeps
    first, second = waits["a"], waits["b"]
    assert 1.0 <= first[0] < 1.5 and 2.0 <= first[1] < 3.0 and 1.0 <= second[0] < 1.5
    assert first != second  # different requests wait differently


def test_vlm_client_a_request_timeout_is_retried_then_named(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK_LLAMA)
    d.script.extend([Reply(hang=True), Reply(hang=True)])
    rig = main_rig(
        rigs,
        root,
        posix_store,
        d,
        # the hanging answer can only be ended by the deadline; 1 s leaves a loopback connect ample time first, so
        # the double always sees both requests (the count below)
        tweak=tweak_backend("main", timeout_s=1.0, retries={"max": 1, "backoff_s": 0.0}),
    )
    out = rig.one()
    assert isinstance(out.error, ProviderUnavailable) and out.error.status is None and out.error.attempts == 2
    assert d.count == 2 and rig.spent() == 2


@pytest.mark.parametrize("body", [b"not json at all", {"choices": []}, {"unexpected": 1}])
def test_vlm_client_a_malformed_success_is_named_and_not_retried(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double], body: Any
) -> None:
    d = make_double(lambda r: Reply(200, body))
    out = main_rig(rigs, root, posix_store, d).one()
    assert isinstance(out.error, MalformedResponse) and d.count == 1


def test_vlm_client_a_refusal_is_a_status_not_a_fallback(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(lambda r: Reply(200, openai_reply(None, content="", refusal="I cannot help")))
    r = result_of(main_rig(rigs, root, posix_store, d).one())
    assert r.status == REFUSED and r.first_token is None and r.structured is None and d.count == 1
    assert "PROVIDER_REFUSED" in {w.code for w in r.warnings}


def test_vlm_client_a_non_letter_first_token_is_recorded_and_not_retried(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(lambda r: Reply(200, openai_reply({"The": 0.9, "Sure": 0.1})))
    r = result_of(main_rig(rigs, root, posix_store, d).one())
    assert (
        r.status == NON_LETTER_FIRST_TOKEN and r.first_token is None and d.count == 1
    )  # no letter in the top tokens
    mixed = make_double(lambda r: Reply(200, openai_reply({"The": 0.9, "A": 0.1})))
    m = result_of(main_rig(rigs, root, posix_store, mixed).one())
    ft = m.first_token  # a letter is among the top tokens: scored, with the mass outside the letters reported
    assert m.status == OK and ft is not None and ft.outside_mass == pytest.approx(0.9) and ft.p is None
    assert ft.incomplete_letters == ("B", "C", "D")


@pytest.mark.parametrize(
    "text", ["not json", '{"choice": "Z", "confidence": {"A": 1, "B": 0, "C": 0, "D": 0}}', '{"choice": "A"}']
)
def test_vlm_client_a_structured_answer_that_breaks_the_schema_is_recorded_never_repaired(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double], text: str
) -> None:
    d = make_double(lambda r: Reply(200, anthropic_reply(text)))
    r = result_of(claude_rig(rigs, root, posix_store, d).one())
    assert r.status == SCHEMA_INVALID and r.structured is None and r.text == text and d.count == 1


# ---- budgets -------------------------------------------------------------------------------------------------------------


def test_vlm_client_budget_is_hard_across_threads_and_clients(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK_LLAMA)
    rig = main_rig(rigs, root, posix_store, d, budget=7)
    out = rig.client.run([req(i) for i in range(20)])
    sent = [o for o in out if o.sent]
    spent_out = [o for o in out if not o.sent]
    assert len(sent) == 7 and d.count == 7 and rig.spent() == 7  # exactly the budget, never one more
    assert all(isinstance(o.error, BudgetExhausted) for o in spent_out) and len(spent_out) == 13
    other = rig.new_client()  # a later run, a new client: the ledger on the shared storage remembers
    try:
        (late,) = other.run([req(99)])
        with pytest.raises(BudgetExhausted):
            other.call(req(100))
    finally:
        other.close()
    assert isinstance(late.error, BudgetExhausted) and late.sent is False and d.count == 7


def test_vlm_client_a_retry_is_refused_when_it_would_pass_the_budget(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK_LLAMA)
    d.script.append(Reply(503, {"error": {"message": "busy"}}))
    rig = main_rig(rigs, root, posix_store, d, budget=1)
    out = rig.one()
    assert (
        isinstance(out.error, BudgetExhausted) and d.count == 1 and rig.spent() == 1
    )  # no refund, no extra call


def test_vlm_client_two_clients_on_one_storage_share_one_budget_while_running_together(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    """Budget 9, two clients (two ledgers, as two processes) with 30 requests each: never more than 9 calls, and every
    request that was not sent has a true reason.

    CI window 16 ended at 8 of 9. Three defects could do that, each guarded by its own DETERMINISTIC test:
    R-A (contenders in lockstep refused each other on every try:
    `test_vlm_ledger_two_contenders_that_refuse_each_other_in_lockstep_...` forces the interleaving), R-B (a
    contender's transient object was counted as a spent budget and stopped a client:
    `test_vlm_ledger_a_transient_object_of_a_contender_is_not_a_spent_budget`) and R-C (an admitted attempt was
    withheld by a budget trip: `test_vlm_client_an_admitted_request_is_sent_when_the_budget_itself_tripped_...`).

    This test runs the real clients with real pauses (`time.sleep`, `admission.pause_s` above zero) and asserts only
    what the code guarantees under any scheduling: the hard budget, `sent == what reached the server`, every counted
    call is in the ledger, and an unsent request ends as `BudgetExhausted` (the budget was found spent) or
    `LedgerError` (contention, nothing sent, not a spent budget). Spending the WHOLE budget is not asserted: it is
    probabilistic (random pauses, a removal that outlasts the settle wait and, with three or more contenders, new tries
    written during it: the two causes of the residual risk, `CallLedger._settle`). Each client
    has 30 requests for 9 units, so a run of `LedgerError` could not use the work up in any case."""
    d = make_double(OK_LLAMA)
    rig = main_rig(
        rigs,
        root,
        posix_store,
        d,
        budget=9,
        tweak=tweak_backend(
            "main",
            capability_probe=False,
            logprobs="supported",
            admission={"max_tries": 6, "pause_s": 0.02, "block_calls": 1},
        ),
    )
    clients = [VlmClient(rig.settings, posix_store, sleep=time.sleep) for _ in range(2)]  # real pauses (R-A)
    results: list[list[Outcome]] = []
    try:
        threads = [
            threading.Thread(target=lambda c=c: results.append(c.run([req(i) for i in range(30)])))
            for c in clients
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=120)
            assert not t.is_alive()  # a join that timed out would hide behind a truncated `results`
    finally:
        for c in clients:
            c.close()
    outcomes = [o for batch in results for o in batch]
    assert len(results) == 2 and len(outcomes) == 60
    sent = sum(o.attempts_sent for o in outcomes)  # one attempt per request here: no retries are scripted
    assert sent <= 9  # the hard budget (decision 88)
    assert d.count == sent  # no attempt reached the server unrecorded, none recorded and not sent
    assert rig.spent() >= sent  # every sent attempt was counted first (a failed removal could only add)
    for o in outcomes:
        if not o.sent:
            assert isinstance(o.error, BudgetExhausted | LedgerError), o.error


# ---- concurrency, endpoints, images --------------------------------------------------------------------------------------


def test_vlm_client_requests_run_concurrently_up_to_the_backend_limit_and_no_more(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    # No sleep and no wall-clock assertion: every request after the probe waits at a barrier for a partner, so two
    # requests are in flight at the same moment on any machine, however slow; a client that sent them one by one
    # would never fill the barrier (the wait is bounded by 30 s and then the test fails on the broken barrier).
    pair = threading.Barrier(2, timeout=30)
    calls = itertools.count()

    def answer(r: Received) -> Reply:
        if next(calls) > 0:  # the first request is the probe: it runs alone, before the rest
            pair.wait()
        return Reply(200, openai_reply(FOUR))

    d = make_double(answer)
    rig = main_rig(rigs, root, posix_store, d, tweak=tweak_backend("main", max_concurrency=2))
    out = rig.client.run([req(i) for i in range(9)])  # the probe plus four pairs
    assert all(o.sent and o.error is None for o in out) and d.count == 9
    assert d.max_in_flight == 2  # concurrent (not one by one) and never above max_concurrency


def test_vlm_client_attempts_rotate_over_the_configured_base_urls(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    a, b = make_double(OK_LLAMA), make_double(OK_LLAMA)
    rig = rigs(
        root,
        posix_store,
        budgets={"main": 50},
        tweak=tweak_backend("main", base_urls=[a.url + "/v1", b.url + "/v1"], max_concurrency=1),
    )
    out = rig.client.run([req(i) for i in range(6)])
    assert (a.count, b.count) == (3, 3)
    assert sorted(result_of(o).endpoint_index for o in out) == [0, 0, 0, 1, 1, 1]


def decoded_image(d: Double, index: int = 0) -> tuple[Image.Image, str]:
    url = d.received[index].json["messages"][0]["content"][0]["image_url"]["url"]
    head, data = url.split(",", 1)
    return Image.open(io.BytesIO(base64.b64decode(data))), head


def set_max_side(value: int | None) -> Callable[[dict[str, Any]], None]:
    def apply(data: dict[str, Any]) -> None:
        data["vlm"]["image_max_side"] = value

    return apply


def test_vlm_client_image_is_downscaled_to_the_profile_side_and_never_upscaled(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK_LLAMA)
    rig = main_rig(rigs, root, posix_store, d, tweak=set_max_side(32))
    result_of(rig.one(req(0, image=image_bytes((128, 64), "PNG"))))
    img, head = decoded_image(d, 0)
    assert (
        img.size == (32, 16) and head == "data:image/jpeg;base64"
    )  # role format applies to a downscaled copy
    small = image_bytes((20, 10), "PNG")
    result_of(rig.one(req(1, image=small)))
    sent = base64.b64decode(
        d.received[1].json["messages"][0]["content"][0]["image_url"]["url"].split(",", 1)[1]
    )
    assert sent == small  # at most max_side: the original bytes


def test_vlm_client_a_text_only_role_refuses_an_image_and_an_image_role_needs_one(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK_LLAMA)
    rig = main_rig(rigs, root, posix_store, d)
    out = rig.one(req(0, image=None))
    assert isinstance(out.error, VlmConfigError) and out.sent is False and d.count == 0
    bad = rig.one(VlmRequest("x", "nobody", "p", None, None, LETTERS))
    assert isinstance(bad.error, VlmConfigError) and "nobody" in str(bad.error) and bad.sent is False


def test_vlm_client_answer_letters_come_from_the_caller_never_from_the_client(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(lambda r: Reply(200, openai_reply({"X": 0.6, "Y": 0.4})))
    rig = main_rig(rigs, root, posix_store, d)
    out = rig.one(VlmRequest("x", "scorer", "Which option?", IMG, None, ()))
    assert isinstance(out.error, VlmConfigError) and "answer_letters" in str(out.error)
    assert (
        out.sent is False and d.count == 0 and rig.spent() == 0
    )  # refused before the probe, nothing counted
    two = rig.one(VlmRequest("y", "scorer", "Pick one", IMG, None, ("X", "Y")))  # any letters the prompt uses
    ft = result_of(two).first_token
    assert ft is not None and ft.p is not None and set(ft.p) == {"X", "Y"} and d.count == 1
    assert ft.p["X"] == pytest.approx(0.6) and ft.p["Y"] == pytest.approx(0.4)


def test_vlm_client_a_failed_probe_stops_the_rest_of_its_role(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK_LLAMA)
    d.script.append(Reply(401, {"error": {"message": "bad key"}}))
    rig = main_rig(rigs, root, posix_store, d)
    out = rig.client.run([req(i) for i in range(4)])
    assert d.count == 1 and all(isinstance(o.error, ProviderRejected) for o in out)
    assert [o.sent for o in out] == [True, False, False, False]


def test_vlm_client_call_raises_the_named_error(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(lambda r: Reply(500, {}))
    rig = main_rig(rigs, root, posix_store, d)
    with pytest.raises(ProviderUnavailable) as err:
        rig.client.call(req())
    assert err.value.status == 500


# ---- construction, lifecycle, hashes -------------------------------------------------------------------------------------


def test_vlm_client_file_url_is_refused_on_a_cloud_provider_at_construction(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK_LLAMA)

    def file_url(data: dict[str, Any]) -> None:
        data["vlm"]["roles"]["scorer"]["image"]["transport"] = "file_url"

    main_rig(rigs, root, posix_store, d, tweak=file_url)  # allowed: the user's own backend reads its own disk
    write_key(root, DUMMY_KEYS["cloud_claude"], KEY)
    with pytest.raises(ImageTransportUnsupported, match="cloud API cannot read"):
        claude_rig(rigs, root, posix_store, d, tweak=file_url)


def test_vlm_client_close_leaves_no_client_thread_behind(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK_LLAMA)
    settings = VlmSettings.from_config(
        make_profile(root, urls={"main": d.url}, budgets={"main": 20}), root, ("scorer",)
    )
    with VlmClient(settings, posix_store) as client:
        assert all(o.sent for o in client.run([req(i) for i in range(5)]))
    assert not any(t.name.startswith("vlm-client") and t.is_alive() for t in threading.enumerate())


def test_vlm_client_request_hash_follows_the_sent_request(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK_LLAMA)
    rig = main_rig(rigs, root, posix_store, d)
    base = result_of(rig.one())
    assert result_of(rig.one(req(1))).request_hash == base.request_hash  # same config, same hash
    sized = main_rig(rigs, root, posix_store, d, tweak=set_max_side(32))
    assert result_of(sized.one()).request_hash != base.request_hash  # image_max_side is part of it
    dropping = make_double(OK_LLAMA)
    dropping.script.append(Reply(400, {"error": {"param": "top_k", "message": "no"}}))
    other = rigs(
        root,
        posix_store,
        urls={"main": dropping.url},
        budgets={"main": 100},
        tweak=tweak_backend("main", model={"id": "Qwen3.5-4B", "revision": "rev-2"}),
    )
    assert (
        result_of(other.one()).request_hash != base.request_hash
    )  # a dropped field and a revision change it


# ---- credentials -----------------------------------------------------------------------------------------------------------


def all_text(exc: BaseException | None) -> str:
    seen: list[str] = []
    while exc is not None and len(seen) < 10:
        seen.append(repr(exc) + str(exc) + repr(exc.args))
        exc = exc.__cause__ or exc.__context__
    return "\n".join(seen)


@contextmanager
def debug_logs(caplog: pytest.LogCaptureFixture) -> Iterator[None]:
    with caplog.at_level(logging.DEBUG):
        yield


def test_vlm_client_the_key_never_reaches_logs_errors_records_files_or_the_url(
    rigs: Callable[..., Rig],
    root: Path,
    posix_store: Storage,
    make_double: Callable[..., Double],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A provider that echoes the key back in an error body and in an answer must not make it reach any output."""
    seen: list[Received] = []

    def echo(r: Received) -> Reply:
        seen.append(r)
        if len(seen) == 1:
            return Reply(400, {"error": {"message": f"invalid x-api-key {KEY}"}})
        return Reply(200, anthropic_reply(STRUCTURED_OK.replace('"choice"', f'"note": "{KEY}", "choice"')))

    d = make_double(echo)
    with debug_logs(caplog):
        rig = claude_rig(rigs, root, posix_store, d)
        bad = rig.one()
        assert isinstance(bad.error, ProviderRejected)
        good = rig.one(req(1))
    texts = [
        all_text(bad.error),
        caplog.text,
        repr(good),
        repr(good.result),
        repr(good.result.raw if good.result else ""),
    ]
    for text in texts:
        assert KEY not in text, text[:200]
    for got in d.received:
        assert KEY not in got.path and KEY.encode() not in got.body
        assert sum(KEY in v for v in got.headers.values()) == 1  # the auth header only
    assert (
        good.result is not None and good.result.status == SCHEMA_INVALID
    )  # the echo broke the schema: recorded
    key_file = (root / DUMMY_KEYS["cloud_claude"]).resolve()
    for path in root.rglob("*"):
        if path.is_file() and path.resolve() != key_file:
            assert KEY.encode() not in path.read_bytes(), path  # ledger objects, probe records, configs


def test_vlm_client_the_key_file_is_read_once_per_client_and_a_missing_file_fails_at_construction(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK_LLAMA)
    with pytest.raises(Exception) as err:  # CredentialError; no key file was written for this backend
        rigs(
            root,
            posix_store,
            urls={"cloud_claude": d.url},
            scorer="cloud_claude",
            budgets={"cloud_claude": 5},
        )
    assert type(err.value).__name__ == "CredentialError" and re.search(r"api_key_file", str(err.value))


def test_vlm_client_runs_on_the_object_storage_backend_too(
    rigs: Callable[..., Rig], root: Path, object_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK_LLAMA)
    rig = main_rig(rigs, root, object_store, d, budget=3)
    out = rig.client.run([req(i) for i in range(5)])
    assert sum(o.sent for o in out) == 3 and d.count == 3 and rig.spent() == 3
    resumed = rig.new_client()
    try:
        (late,) = resumed.run([req(9)])
    finally:
        resumed.close()
    assert isinstance(late.error, BudgetExhausted) and d.count == 3


# ---- fix round 1: credentials at a cut, circuit breaker, unexpected failures, `sent`, merged profile values ------------------


def echo_at(offset: int, echo: str) -> bytes:
    """A plain-text (not JSON) provider body that holds the key, or the start of it, at `offset` characters."""
    text = "x" * offset + (KEY if echo == "whole" else KEY[:12])
    return text.encode()


@pytest.mark.parametrize("echo", ["whole", "start"])
@pytest.mark.parametrize("status", [400, 429])
@pytest.mark.parametrize("offset", [0, 100, 185, 190, 199, 200, 201, 250])
def test_vlm_client_a_key_echoed_at_the_error_text_cut_never_reaches_the_error(
    rigs: Callable[..., Rig],
    root: Path,
    posix_store: Storage,
    make_double: Callable[..., Double],
    offset: int,
    status: int,
    echo: str,
) -> None:
    """P1-1: the text was cut to 200 characters BEFORE the scrub, so a key straddling the cut survived as a prefix."""
    d = make_double(lambda r: Reply(status, echo_at(offset, echo)))
    rig = claude_rig(rigs, root, posix_store, d, tweak=tweak_backend("cloud_claude", retries={"max": 0}))
    out = rig.one()
    assert isinstance(out.error, (ProviderRejected, QuotaExhausted)), repr(out.error)
    text = all_text(out.error)
    assert KEY not in text and KEY[:8] not in text and "sk-DUMM" not in text
    assert not any(str(out.error).endswith(KEY[:size]) for size in range(1, len(KEY)))


def test_vlm_client_the_key_is_scrubbed_from_a_refusal_reason_usage_and_first_token_entries(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    """The class sweep: provider text that reaches a record (not only an error) is scrubbed too."""
    reply = anthropic_reply(f"cannot help with {KEY}", stop_reason="refusal")
    reply["usage"] = {"note": f"billed to {KEY}", "input_tokens": 7}
    reply["stop_details"] = {"explanation": f"declined for {KEY}"}
    d = make_double(lambda r: Reply(200, reply))
    rig = claude_rig(rigs, root, posix_store, d)
    out = rig.one()
    result = result_of(out)
    assert result.status == REFUSED
    for text in (repr(out), repr(result), repr(result.raw), repr(result.usage), repr(result.warnings)):
        assert KEY not in text, text[:200]
    # the same for the OpenAI-compatible and Gemini shapes: provider text that reaches a refusal reason is cut by
    # the same scrub (a key is only configured for the cloud backends)
    echo = gemini_reply("C", probs={"C": 0.7, "A": 0.05, "B": 0.1, "D": 0.15})
    echo["promptFeedback"] = {"blockReason": f"BLOCKED {KEY}"}
    echo["candidates"][0]["finishReason"] = f"SAFETY {KEY}"
    g = make_double(lambda r: Reply(200, echo))
    write_key(root, DUMMY_KEYS["cloud_gemini"], KEY)
    grig = rigs(
        root,
        posix_store,
        urls={"cloud_gemini": g.url},
        scorer="cloud_gemini",
        budgets={"cloud_gemini": 5},
        tweak=tweak_backend("cloud_gemini", capability_probe=False, logprobs="supported"),
    )
    gout = grig.one()
    for text in (repr(gout), all_text(gout.error)):
        assert KEY not in text, text[:200]


def test_vlm_client_a_deeply_nested_body_is_a_named_error_not_a_crash(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    """P2-2: `json.loads` raises RecursionError on a body nested deeper than the interpreter allows."""
    nested = b"[" * 100_000 + b"]" * 100_000
    d = make_double(lambda r: Reply(200, nested))
    out = main_rig(
        rigs, root, posix_store, d, tweak=tweak_backend("main", capability_probe=False, logprobs="supported")
    ).one()
    assert isinstance(out.error, MalformedResponse) and d.count == 1
    bad = make_double(lambda r: Reply(500, nested))
    out = main_rig(
        rigs,
        root,
        posix_store,
        bad,
        tweak=tweak_backend("main", capability_probe=False, logprobs="supported", retries={"max": 0}),
    ).one()
    assert isinstance(out.error, ProviderUnavailable)


@pytest.mark.parametrize("finish", [["STOP"], {"a": 1}, 7, 1.5, None, True, 10**400])
def test_vlm_client_a_gemini_finish_reason_of_any_json_type_is_an_outcome_never_an_exception(
    rigs: Callable[..., Rig],
    root: Path,
    posix_store: Storage,
    make_double: Callable[..., Double],
    finish: Any,
) -> None:
    """P2-2: an unhashable `finishReason` raised TypeError out of `run()` and lost every other request."""
    good = gemini_reply("C", probs={"C": 0.7, "A": 0.05, "B": 0.1, "D": 0.15})
    bad = gemini_reply("C", probs={"C": 0.7, "A": 0.05, "B": 0.1, "D": 0.15})
    bad["candidates"][0]["finishReason"] = finish
    write_key(root, DUMMY_KEYS["cloud_gemini"], KEY)
    d = make_double(lambda r: Reply(200, bad if b"r1" in r.body else good))
    rig = rigs(
        root,
        posix_store,
        urls={"cloud_gemini": d.url},
        scorer="cloud_gemini",
        budgets={"cloud_gemini": 20},
        tweak=tweak_backend("cloud_gemini", capability_probe=False, logprobs="supported"),
    )
    out = rig.client.run([req(0), req(1), req(2)])
    assert [o.request_id for o in out] == ["r0", "r1", "r2"] and out[0].error is None and out[2].error is None
    assert out[1].error is None or isinstance(out[1].error, MalformedResponse)


def test_vlm_client_a_bug_in_one_request_is_that_requests_outcome_and_the_run_goes_on(
    rigs: Callable[..., Rig],
    root: Path,
    posix_store: Storage,
    make_double: Callable[..., Double],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    d = make_double(lambda r: Reply(200, anthropic_reply(STRUCTURED_OK)))
    rig = claude_rig(rigs, root, posix_store, d)
    real = rig.client._prepare  # noqa: SLF001

    def prepare(request: VlmRequest, role: Any, adapter: Any) -> Any:
        if request.request_id == "r1":
            raise ZeroDivisionError(f"injected bug while holding {KEY}")
        return real(request, role, adapter)

    monkeypatch.setattr(rig.client, "_prepare", prepare)
    out = rig.client.run([req(0), req(1), req(2)])
    assert out[0].error is None and out[2].error is None
    bug = out[1].error
    assert isinstance(bug, UnexpectedFailure) and "ZeroDivisionError" in str(bug) and KEY not in str(bug)
    assert out[1].sent is False and d.count == 2


def test_vlm_client_an_interrupt_stops_what_is_still_queued_and_leaves_no_thread(
    rigs: Callable[..., Rig],
    root: Path,
    posix_store: Storage,
    make_double: Callable[..., Double],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A BaseException (KeyboardInterrupt) is not an outcome: it propagates, and buffered requests are never sent.

    The probe is off so that r0 runs at once in the pool; with a probe the first request would run alone and the
    interrupt would never meet a buffer (the test would pass without testing anything). T-RESOPT-VLM: the pools are
    long-lived, so the hook is `Dispatch.stop` (it drops the buffer) instead of the per-run pool's `shutdown`; the
    running workers are let go only after the buffer was dropped, so no timer decides how many requests were running.
    The pool threads end at `close()`, not at the end of the run."""
    d = make_double(lambda r: Reply(200, anthropic_reply(STRUCTURED_OK)))
    rig = claude_rig(rigs, root, posix_store, d, tweak=tweak_backend("cloud_claude", capability_probe=False))
    real = rig.client._prepare  # noqa: SLF001
    gate = threading.Event()

    def prepare(request: VlmRequest, role: Any, adapter: Any) -> Any:
        if request.request_id == "r0":
            raise KeyboardInterrupt
        gate.wait(timeout=20)  # the other workers wait here until the buffer was dropped
        return real(request, role, adapter)

    dropped: list[list[int]] = []
    real_stop = Dispatch.stop

    def stop(self: Dispatch) -> None:
        real_stop(self)  # the buffered requests are dropped first ...
        dropped.append(list(self.dropped))
        gate.set()  # ... only then are the running workers let go

    monkeypatch.setattr(Dispatch, "stop", stop)
    monkeypatch.setattr(rig.client, "_prepare", prepare)
    try:
        with pytest.raises(KeyboardInterrupt):
            rig.client.run([req(i) for i in range(40)])
    finally:
        gate.set()
    width = rig.settings.backends["cloud_claude"].max_concurrency
    assert (
        dropped and len(dropped[0]) >= 40 - width
    )  # the interrupt took the stop path: the buffer was dropped
    assert d.count <= width - 1  # only the requests already running beside r0 were sent
    assert rig.spent() == d.count  # nothing dropped was counted
    rig.client.close()
    assert not [t for t in threading.enumerate() if t.name.startswith("vlm-client")]


@pytest.mark.parametrize("retry_without_hint", [True, False])
def test_vlm_client_a_rate_limit_storm_stops_the_backend_and_later_requests_are_not_sent(
    rigs: Callable[..., Rig],
    root: Path,
    posix_store: Storage,
    make_double: Callable[..., Double],
    retry_without_hint: bool,
) -> None:
    """P2-1: every request of a run used to spend its own retries on an answer that would not change."""
    d = make_double(lambda r: Reply(429, {"error": {"message": "spend cap reached"}}))
    rig = claude_rig(
        rigs,
        root,
        posix_store,
        d,
        tweak=tweak_backend(
            "cloud_claude",
            max_concurrency=1,
            retries={"retry_429_without_retry_after": retry_without_hint, "max": 2},
        ),
    )
    first = rig.client.run([req(0)])[0]
    sends = 3 if retry_without_hint else 1  # the rule gives the 429 its retries, or ends it at once
    assert isinstance(first.error, QuotaExhausted) and first.attempts_sent == sends and d.count == sends
    later = rig.client.run([req(i) for i in range(1, 6)])
    assert all(isinstance(o.error, QuotaExhausted) and o.attempts_sent == 0 and not o.sent for o in later)
    assert d.count == sends and rig.spent() == sends  # nothing more was sent or counted


def test_vlm_client_requests_queued_behind_a_final_429_are_not_sent_in_the_same_run(
    rigs: Callable[..., Rig],
    root: Path,
    posix_store: Storage,
    make_double: Callable[..., Double],
) -> None:
    """N-6: a request queued behind a final 429 is neither sent nor counted.

    T-RESOPT-VLM: each backend has its own pool of `max_concurrency` workers and the dispatcher hands a backend its
    next request only when one of its requests has finished, so the four queued Claude requests start after the 429
    tripped the breaker; the other backend's workers never take them (the old test made five workers race for one
    slot; that race no longer exists). The breaker read before the count withholds them uncounted."""
    d = make_double(lambda r: Reply(429, {"error": {"message": "spend cap"}}))
    write_key(root, DUMMY_KEYS["cloud_claude"], KEY)

    def tweak(data: dict[str, Any]) -> None:
        # a second backend gives the pool more workers (1 + 4) than the Claude backend has slots (1)
        data["vlm"]["roles"]["teacher"]["backend"] = "main"
        tweak_backend(
            "cloud_claude",
            max_concurrency=1,
            capability_probe=False,
            retries={"retry_429_without_retry_after": False},
        )(data)

    rig = rigs(
        root,
        posix_store,
        roles=("scorer", "teacher"),
        urls={"cloud_claude": d.url, "main": "http://127.0.0.1:9"},
        scorer="cloud_claude",
        budgets={"cloud_claude": 100},
        tweak=tweak,
    )
    peaks: list[dict[str, int]] = []
    with rig.client.dispatch([req(i) for i in range(5)], buffer=5) as dsp:
        out = [o for _, o in dsp]
        peaks.append(dict(dsp.peak))
    assert len(out) == 5 and all(isinstance(o.error, QuotaExhausted) for o in out)
    assert d.count == 1 and rig.spent() == 1 and sum(o.attempts_sent for o in out) == 1
    assert peaks == [{"cloud_claude": 1, "main": 0}]  # the 429's backend never had two in flight


@pytest.mark.parametrize("block_calls", [1, 16])
def test_vlm_client_a_request_that_reaches_the_count_after_a_provider_trip_is_neither_counted_nor_sent(
    rigs: Callable[..., Rig],
    root: Path,
    posix_store: Storage,
    make_double: Callable[..., Double],
    monkeypatch: pytest.MonkeyPatch,
    block_calls: int,
) -> None:
    """PM 2026-11-17 (R-001, decision 88): the breaker is read right before the ledger count. Two workers: r0 is sent
    and refused (401); r1 has passed every earlier check and is held in its request build until the breaker holds
    the 401. It must come back unsent and uncounted (ledger 1, not 2), with a per-attempt admission and a lease.
    Without the check before the count, r1 is counted and then withheld by the post-admission check (ledger 2)."""
    r1_building, tripped = threading.Event(), threading.Event()
    d = make_double(lambda r: (r1_building.wait(30), Reply(401, {"error": {"message": "key refused"}}))[1])
    rig = claude_rig(
        rigs,
        root,
        posix_store,
        d,
        tweak=tweak_backend(
            "cloud_claude", max_concurrency=2, capability_probe=False, admission={"block_calls": block_calls}
        ),
    )
    adapter = rig.client._adapters["cloud_claude"]  # noqa: SLF001
    real_build, real_stop, real_prepare = adapter.build, rig.client._maybe_stop, rig.client._prepare  # noqa: SLF001
    r1_thread: list[int] = []

    def prepare(request: VlmRequest, role: Any, adapter: Any) -> Any:
        if request.request_id == "r1":  # the build has no request id: the worker thread names r1
            r1_thread.append(threading.get_ident())
        return real_prepare(request, role, adapter)

    def build(inp: Any) -> Any:
        if threading.get_ident() in r1_thread:
            r1_building.set()
            tripped.wait(timeout=30)
        return real_build(inp)

    def maybe_stop(backend_name: str, exc: VlmError) -> None:
        real_stop(backend_name, exc)
        if backend_name in rig.client._stopped:  # noqa: SLF001
            tripped.set()

    monkeypatch.setattr(adapter, "build", build)
    monkeypatch.setattr(rig.client, "_prepare", prepare)
    monkeypatch.setattr(rig.client, "_maybe_stop", maybe_stop)
    first, second = rig.client.run([req(0), req(1)])
    assert isinstance(first.error, ProviderRejected) and first.attempts_sent == 1
    assert second.error is first.error and second.attempts_sent == 0 and not second.sent
    assert d.count == 1 and rig.spent() == 1  # r1 was neither sent nor counted


def test_vlm_client_an_admitted_request_is_not_sent_when_another_slot_tripped_the_breaker_meanwhile(
    rigs: Callable[..., Rig],
    root: Path,
    posix_store: Storage,
    make_double: Callable[..., Double],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """N-4: with two slots, a request that passed the slot-entry check can still be inside admission when another
    request's final answer trips the breaker. It stays counted (no refunds, decision 121) but is not sent."""
    second_in_admission, tripped = threading.Event(), threading.Event()
    d = make_double(
        lambda r: (second_in_admission.wait(30), Reply(401, {"error": {"message": "key refused"}}))[1]
    )
    rig = claude_rig(
        rigs,
        root,
        posix_store,
        d,
        # one ledger object per attempt (`block_calls: 1`), so `admit` is where the attempt is counted; the lease
        # path of the same guarantee: `tests/vlm/test_resopt_vlm.py` P10
        tweak=tweak_backend(
            "cloud_claude", max_concurrency=2, capability_probe=False, admission={"block_calls": 1}
        ),
    )
    real_admit, real_stop = rig.client._ledger.admit, rig.client._maybe_stop  # noqa: SLF001

    def admit(backend: Any, request_id: str, kind: str) -> Any:
        if request_id == "r1":  # held inside admission until the other request has tripped the breaker
            second_in_admission.set()
            tripped.wait(timeout=30)
        return real_admit(backend, request_id, kind)

    def maybe_stop(backend_name: str, exc: VlmError) -> None:
        real_stop(backend_name, exc)
        if backend_name in rig.client._stopped:  # noqa: SLF001
            tripped.set()

    monkeypatch.setattr(rig.client._ledger, "admit", admit)  # noqa: SLF001
    monkeypatch.setattr(rig.client, "_maybe_stop", maybe_stop)
    first, second = rig.client.run([req(0), req(1)])
    assert (
        isinstance(first.error, ProviderRejected) and first.error.status == 401 and first.attempts_sent == 1
    )
    assert second.error is first.error and second.attempts_sent == 0 and not second.sent
    assert d.count == 1  # the second request never left the client ...
    assert rig.spent() == 2  # ... but its admission was counted


def test_vlm_client_an_admitted_request_is_sent_when_the_budget_itself_tripped_the_breaker_meanwhile(
    rigs: Callable[..., Rig],
    root: Path,
    posix_store: Storage,
    make_double: Callable[..., Double],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """R-C (CI window 16): budget 1, two slots. r0 takes the only unit; r1 finds none and trips the breaker with
    `BudgetExhausted` before r0 reaches its post-admission check. r0 is inside the budget, so it is sent: the budget
    is spent exactly (ledger 1, one send), not under-spent. Events decide the order, no clock."""
    d = make_double(OK_LLAMA)
    rig = main_rig(
        rigs,
        root,
        posix_store,
        d,
        budget=1,
        tweak=tweak_backend(  # one ledger object per attempt: `admit` is the count (the lease: P1, P10)
            "main",
            max_concurrency=2,
            capability_probe=False,
            logprobs="supported",
            admission={"block_calls": 1},
        ),
    )
    real_admit = rig.client._ledger.admit  # noqa: SLF001
    first_done = threading.Event()

    def admit(backend: Any, request_id: str, kind: str) -> Any:
        admission = real_admit(backend, request_id, kind)  # only the winner returns; the loser raises
        first_done.set()
        deadline = time.monotonic() + 30  # fail-safe only: the loser trips the breaker at once
        while not rig.client._stopped and time.monotonic() < deadline:  # noqa: SLF001
            time.sleep(0.005)
        return admission

    monkeypatch.setattr(rig.client._ledger, "admit", admit)  # noqa: SLF001
    outs = rig.client.run([req(0), req(1)])
    won = [o for o in outs if o.error is None]
    lost = [o for o in outs if o.error is not None]
    assert first_done.is_set() and len(won) == 1 and len(lost) == 1
    assert won[0].attempts_sent == 1 and d.count == 1 and rig.spent() == 1
    assert isinstance(lost[0].error, BudgetExhausted) and lost[0].attempts_sent == 0


def test_vlm_client_a_provider_stop_after_a_budget_trip_still_withholds_an_admitted_attempt(
    rigs: Callable[..., Rig],
    root: Path,
    posix_store: Storage,
    make_double: Callable[..., Double],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """F2 (T-012b review): the breaker keeps its first reason, but a provider stop replaces a stored `BudgetExhausted`.
    Budget 2, three slots, three requests: W1 and W2 are admitted, L finds the budget spent and trips the breaker with
    `BudgetExhausted`. W1 is sent (R-C: an admitted attempt is inside the budget) and the provider answers 401. W2
    then reaches its post-admission check: the key is refused, so it must be withheld (counted, not sent). With
    `setdefault` the stored `BudgetExhausted` hid the 401 and W2 was sent. Events decide the order, no clock; the
    waits are fail-safes that a green run never reaches."""
    d = make_double(OK_LLAMA)
    d.script.append(Reply(401, {"error": {"message": "key refused"}}))  # the first request that arrives
    rig = main_rig(
        rigs,
        root,
        posix_store,
        d,
        budget=2,
        tweak=tweak_backend(  # one ledger object per attempt: `admit` is the count (the lease: P10)
            "main",
            max_concurrency=3,
            capability_probe=False,
            logprobs="supported",
            admission={"block_calls": 1},
        ),
    )
    real_admit, real_stop = rig.client._ledger.admit, rig.client._maybe_stop  # noqa: SLF001
    turns: list[str] = []
    turn_lock = threading.Lock()
    budget_tripped, provider_stopped = threading.Event(), threading.Event()

    def admit(backend: Any, request_id: str, kind: str) -> Any:
        admission = real_admit(backend, request_id, kind)  # admissions are serialised: the third one raises
        with turn_lock:
            turns.append(request_id)
            turn = len(turns)
        if turn == 1:
            budget_tripped.wait(timeout=20)  # W1 is sent only once the breaker holds L's budget trip
        else:
            provider_stopped.wait(timeout=20)  # W2 goes on only after W1's 401 reached the breaker
        return admission

    def maybe_stop(backend_name: str, exc: VlmError) -> None:
        real_stop(backend_name, exc)
        held = rig.client._stopped.get(backend_name)  # noqa: SLF001
        if isinstance(held, BudgetExhausted):
            budget_tripped.set()
        elif held is not None:
            provider_stopped.set()

    monkeypatch.setattr(rig.client._ledger, "admit", admit)  # noqa: SLF001
    monkeypatch.setattr(rig.client, "_maybe_stop", maybe_stop)
    outs = {o.request_id: o for o in rig.client.run([req(0), req(1), req(2)])}
    assert len(turns) == 2 and len(outs) == 3  # `turns` holds the two admitted requests; the third raised
    first, second = (outs[i] for i in turns)  # W1 and W2 in admission order
    (third,) = (o for i, o in outs.items() if i not in turns)  # L
    assert isinstance(third.error, BudgetExhausted) and third.attempts_sent == 0
    assert (
        isinstance(first.error, ProviderRejected) and first.error.status == 401 and first.attempts_sent == 1
    )
    assert second.error is first.error and second.attempts_sent == 0  # withheld: the provider refuses us
    assert d.count == 1  # W2 never left the client ...
    assert rig.spent() == 2  # ... but its admission was counted (no refunds, decision 121)
    assert isinstance(rig.client._stopped["main"], ProviderRejected)  # noqa: SLF001


def test_vlm_client_the_breaker_keeps_the_first_reason_except_that_a_provider_stop_replaces_a_budget_trip(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    """Every store of a stop reason goes through `_maybe_stop`: first wins, a provider stop outranks `BudgetExhausted`."""
    rig = main_rig(rigs, root, posix_store, make_double(OK_LLAMA))
    client = rig.client
    budget_a, budget_b = BudgetExhausted("a"), BudgetExhausted("b")
    key_refused = ProviderRejected("401", status=401)
    quota = QuotaExhausted("429", status=429, attempts=1)

    def held() -> (
        VlmError
    ):  # read afresh each time (a bare subscript would be narrowed by the earlier asserts)
        return client._stopped["main"]  # noqa: SLF001

    def stop(exc: VlmError) -> None:
        client._maybe_stop("main", exc)  # noqa: SLF001

    stop(budget_a)
    stop(budget_b)
    assert held() is budget_a  # the first budget trip stays
    stop(ProviderRejected("400", status=400))  # an ordinary rejection is no stop
    assert held() is budget_a
    stop(key_refused)
    assert held() is key_refused  # a provider stop replaces the budget trip ...
    stop(budget_b)
    stop(quota)
    assert held() is key_refused  # ... and is never replaced afterwards


@pytest.mark.parametrize("status", [401, 402, 403])
def test_vlm_client_a_refused_key_stops_the_backend_for_the_rest_of_the_run(
    rigs: Callable[..., Rig],
    root: Path,
    posix_store: Storage,
    make_double: Callable[..., Double],
    status: int,
) -> None:
    d = make_double(lambda r: Reply(200, anthropic_reply(STRUCTURED_OK)))
    d.script.append(Reply(200, anthropic_reply(STRUCTURED_OK)))
    d.script.append(Reply(status, {"error": {"message": "key refused"}}))
    rig = claude_rig(rigs, root, posix_store, d, tweak=tweak_backend("cloud_claude", max_concurrency=1))
    assert rig.client.run([req(0)])[0].error is None
    refused = rig.client.run([req(1)])[0]
    assert isinstance(refused.error, ProviderRejected) and refused.error.status == status
    later = rig.client.run([req(2), req(3)])
    assert all(o.error is refused.error and o.attempts_sent == 0 for o in later)
    assert d.count == 2 and rig.spent() == 2
    with pytest.raises(ProviderRejected):  # `call()` honours the same stop
        rig.client.call(req(4))
    assert d.count == 2


def test_vlm_client_an_ordinary_rejection_does_not_stop_the_backend(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(lambda r: Reply(200, anthropic_reply(STRUCTURED_OK)))
    d.script.append(Reply(400, {"error": {"message": "this one request is malformed"}}))
    rig = claude_rig(rigs, root, posix_store, d, tweak=tweak_backend("cloud_claude", max_concurrency=1))
    bad = rig.client.run([req(0)])[0]
    assert isinstance(bad.error, ProviderRejected) and bad.error.status == 400
    assert rig.client.run([req(1)])[0].error is None and d.count == 2


def test_vlm_client_sent_means_an_attempt_reached_the_transport(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    """P3-3: `sent` is derived from the attempts that left the client, never set by the kind of error."""
    d = make_double(OK_LLAMA)
    d.script.append(Reply(503, {"error": {"message": "busy"}}))
    refused_retry = main_rig(rigs, root, posix_store, d, budget=1).one()
    assert isinstance(refused_retry.error, BudgetExhausted)
    assert refused_retry.sent is True and refused_retry.attempts_sent == 1  # the first attempt WAS sent
    # a stored record that says the provider has no logprobs, for a role that needs them: refused before any send
    other = make_double(OK_LLAMA)
    rig = main_rig(rigs, root, posix_store, other)
    role = rig.settings.roles["scorer"]
    shape = rig.client._shape(role, rig.backend)  # noqa: SLF001
    rig.client._ledger.save_probe(  # noqa: SLF001
        rig.backend,
        ProbeRecord(
            shape,
            "main",
            rig.backend.provider,
            rig.backend.model_id,
            MODE_FIRST_TOKEN,
            True,
            {"logprobs.enabled": "recorded at an earlier probe"},
        ),
    )
    out = rig.one()
    assert isinstance(out.error, CapabilityMismatch) and out.sent is False and out.attempts_sent == 0
    assert other.count == 0


def test_vlm_client_the_thinking_off_value_on_the_wire_is_the_profile_value(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    """Choice B: the source types no provider value; the profile names the body fragment that is sent."""
    d = make_double(lambda r: Reply(200, anthropic_reply(STRUCTURED_OK)))
    wire = {"thinking": {"type": "between_tools", "note": "profile value"}}
    rig = claude_rig(rigs, root, posix_store, d, tweak=tweak_backend("cloud_claude", thinking_off_wire=wire))
    result_of(rig.one())
    assert d.received[0].json["thinking"] == wire["thinking"]


def test_vlm_client_a_profile_override_of_a_required_field_is_refused_at_construction_and_a_plain_one_is_warned(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK_LLAMA)
    with pytest.raises(VlmConfigError, match=r"extra_body.*reasoning\.mode"):
        main_rig(
            rigs,
            root,
            posix_store,
            d,
            tweak=tweak_backend("main", extra_body={"chat_template_kwargs": {"enable_thinking": True}}),
        )
    assert d.count == 0
    rig = main_rig(rigs, root, posix_store, d, tweak=tweak_backend("main", extra_body={"temperature": 0.9}))
    result = result_of(rig.one())
    overridden = [w for w in result.warnings if w.code == PARAM_OVERRIDDEN]
    assert len(overridden) == 1 and overridden[0].field == "vlm.backends.main.extra_body.temperature"
    assert d.received[0].json["temperature"] == 0.9


# ---- `vlm.backends.<name>.accepted_image_formats` (T-012a follow-up) ----------------------------------------------
def test_vlm_client_a_format_the_backend_does_not_list_is_sent_as_the_role_copy_and_recorded(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    """The phase B defect: a WebP within `image_max_side` reached a decoder that cannot read it. Listed: the original
    bytes; not listed: the role's JPEG copy at the same size. `image_sent` records what was put on the wire."""
    d = make_double(OK_LLAMA)
    webp = image_bytes((64, 32), "WEBP")
    unlisted = main_rig(
        rigs, root, posix_store, d, tweak=tweak_backend("main", accepted_image_formats=["jpeg", "png"])
    )
    first = result_of(unlisted.one(req(0, image=webp)))
    img, head = decoded_image(d, 0)
    assert head == "data:image/jpeg;base64" and img.size == (64, 32)
    sent = first.image_sent
    assert sent is not None and (sent.mime, sent.width, sent.height, sent.resized) == (
        "image/jpeg",
        64,
        32,
        True,
    )
    wire = d.received[0].json["messages"][0]["content"][0]["image_url"]["url"].split(",", 1)[1]
    assert sent.size_bytes == len(base64.b64decode(wire))
    listed = main_rig(
        rigs,
        root,
        posix_store,
        d,
        tweak=tweak_backend("main", accepted_image_formats=["jpeg", "png", "webp"]),
    )
    second = result_of(listed.one(req(1, image=webp)))
    url = d.received[1].json["messages"][0]["content"][0]["image_url"]["url"]
    assert url.startswith("data:image/webp;base64,") and base64.b64decode(url.split(",", 1)[1]) == webp
    assert second.image_sent is not None and second.image_sent.resized is False
    assert second.image_sent.mime == "image/webp" and second.image_sent.size_bytes == len(webp)


def test_vlm_client_the_request_hash_holds_the_accepted_formats_as_a_set(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    """Pre-mortem 5: the list decides which bytes are sent, so it is part of the request hash; its order is not."""
    d = make_double(OK_LLAMA)
    hashes = []
    for i, formats in enumerate((["jpeg", "png"], ["png", "jpeg"], ["jpeg", "png", "webp"])):
        rig = main_rig(
            rigs, root, posix_store, d, tweak=tweak_backend("main", accepted_image_formats=formats)
        )
        hashes.append(result_of(rig.one(req(i))).request_hash)
    assert hashes[0] == hashes[1] and hashes[0] != hashes[2]


def test_vlm_client_a_listed_format_the_provider_api_does_not_take_is_refused_at_construction(
    rigs: Callable[..., Rig],
    root: Path,
    posix_store: Storage,
    make_double: Callable[..., Double],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Pre-mortem 6: the static media types of an adapter are a second guard (a configuration check, no send)."""
    d = make_double(lambda r: Reply(200, anthropic_reply("D")))
    monkeypatch.setattr(AnthropicAdapter, "media_types", frozenset({"image/jpeg"}))
    # the first listed format the adapter does not take is named (sorted list: gif), never one it takes (jpeg)
    with pytest.raises(VlmConfigError, match=r"accepted_image_formats.*does not take image/gif"):
        claude_rig(rigs, root, posix_store, d)
    assert d.count == 0
    # a list inside the adapter's media types constructs
    monkeypatch.setattr(
        AnthropicAdapter, "media_types", frozenset({"image/jpeg", "image/png", "image/gif", "image/webp"})
    )
    claude_rig(rigs, root, posix_store, d)
