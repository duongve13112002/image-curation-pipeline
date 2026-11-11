"""The VLM client end to end against loopback TEST DOUBLES of the three provider families.

Linux and Python 3.11 reasoning (every test): the doubles bind 127.0.0.1 on an OS-chosen port, `ThreadPoolExecutor`,
`threading` and `urllib3` behave the same on 3.11 and 3.12; waits are injected (`sleep=`) or bounded by the double's
`stop_event`, never real backoff; the posix storage backend commits by atomic replace on Linux and Windows. A double is
never live evidence: it shows what the client sends and does with an answer of the assumed shape."""

from __future__ import annotations

import base64
import io
import logging
import re
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from doubles import STRUCTURED_OK, Double, Received, Reply, anthropic_reply, gemini_reply, openai_reply
from PIL import Image
from vlm_helpers import DUMMY_KEYS, FOUR, LETTERS, image_bytes, make_profile, write_key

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
    VlmClient,
    VlmConfigError,
    VlmRequest,
    VlmResult,
    VlmSettings,
)
from curation.vlm.ledger import CallLedger, ProbeRecord, StorageLedgerStore
from curation.vlm.types import (
    NON_LETTER_FIRST_TOKEN,
    OK,
    PARAM_UNSUPPORTED,
    REFUSED,
    SCHEMA_INVALID,
    SCORING_FALLBACK,
)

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

    def __init__(self, root: Path, store: Storage, **profile_args: Any) -> None:
        self.root, self.store = root, store
        self.sleeps: list[float] = []
        self.settings: VlmSettings = VlmSettings.from_config(
            make_profile(root, **profile_args), root, ("scorer",)
        )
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
        data["vlm"]["backends"][backend].update(values)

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
        root, posix_store, urls={"cloud_gemini": d.url}, scorer="cloud_gemini", budgets={"cloud_gemini": 2}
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
    rig = main_rig(rigs, root, posix_store, d, tweak=tweak_backend("main", capability_probe=False))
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
    rig = main_rig(rigs, root, posix_store, other, tweak=tweak_backend("main", capability_probe=False))
    out = rig.one()  # no probe was allowed: the mode was decided, so the drop is a named mismatch
    assert isinstance(out.error, CapabilityMismatch) and other.count == 1


def test_vlm_client_probe_off_with_logprobs_just_scores(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK_LLAMA)
    rig = main_rig(rigs, root, posix_store, d, tweak=tweak_backend("main", capability_probe=False))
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
    assert isinstance(out.error, error) and out.error.attempts == 3 and d.count == 3 and rig.spent() == 3  # type: ignore[attr-defined]


def test_vlm_client_retry_after_is_honoured_but_never_longer_than_one_request_may_take(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK_LLAMA)
    d.script.extend([Reply(429, {}, {"retry-after": "2"}), Reply(429, {}, {"retry-after": "1000"})])
    rig = main_rig(
        rigs, root, posix_store, d, tweak=tweak_backend("main", retries={"max": 2, "backoff_s": 0.5})
    )
    result_of(rig.one())
    assert rig.sleeps == [2.0, 5.0]  # timeout_s is 5 in the test profile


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
        tweak=tweak_backend("main", timeout_s=0.3, retries={"max": 1, "backoff_s": 0.0}),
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
    d = make_double(OK_LLAMA)
    rig = main_rig(rigs, root, posix_store, d, budget=9, tweak=tweak_backend("main", capability_probe=False))
    other = rig.new_client()
    results: list[list[Outcome]] = []
    try:
        threads = [
            threading.Thread(target=lambda c=c: results.append(c.run([req(i) for i in range(10)])))
            for c in (rig.client, other)
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=60)
    finally:
        other.close()
    assert sum(o.sent for batch in results for o in batch) == 9 and d.count == 9 and rig.spent() == 9


# ---- concurrency, endpoints, images --------------------------------------------------------------------------------------


def test_vlm_client_requests_run_concurrently_up_to_the_backend_limit_and_no_more(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(lambda r: Reply(200, openai_reply(FOUR), delay_s=0.15))
    rig = main_rig(rigs, root, posix_store, d, tweak=tweak_backend("main", max_concurrency=2))
    out = rig.client.run([req(i) for i in range(8)])
    assert all(o.sent and o.error is None for o in out) and d.count == 8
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
    assert ft is not None and ft.p == {"X": pytest.approx(0.6), "Y": pytest.approx(0.4)} and d.count == 1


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
