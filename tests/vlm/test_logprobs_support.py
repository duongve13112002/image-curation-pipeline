# ruff: noqa: F811  (the `rigs` fixture is imported from test_vlm_client and then named as a test parameter)
"""T-LOGPROBFB: `vlm.backends.<n>.logprobs` (supported, unsupported, probe), one structured-answer token limit, and
the usage counts stored with every answer. Labelled doubles only: a loopback HTTP double stands in for each provider,
no network, no provider call, no real key (a dummy key file in the test's own root). The reply bodies are the shapes
the tests assume (N127, N128, N185), not proof that a provider sends them."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from s7s_helpers import OK, S7Inputs, settings_for, uncertain
from test_vlm_client import KEY, Rig, main_rig, req, result_of, rigs, tweak_backend  # noqa: F401 (rigs: a fixture)

from curation.profile.problems import ProfileError
from curation.storage import Storage
from curation.storage.keys import shard_id_for
from curation.vlm import CapabilityMismatch, ProviderRejected, VlmConfigError, VlmSettings
from curation.vlm.adapters.anthropic import AnthropicAdapter
from curation.vlm.adapters.base import count_at, count_of
from curation.vlm.adapters.gemini import GeminiAdapter
from curation.vlm.adapters.openai_compatible import OpenAICompatibleAdapter
from curation.vlm.settings import LOGPROBS_SUPPORT, _choice
from curation.vlm.stage import run_adjudication
from curation.vlm.stage_answers import ANSWERS_FILE, STAGE, Answer, AnswerStore, answers_table
from curation.vlm.types import SCORING_FALLBACK
from doubles import STRUCTURED_OK, Double, Reply, anthropic_reply, gemini_reply, openai_reply
from vlm_helpers import DUMMY_KEYS, DictConfig, dict_config, make_profile, write_key

# The text of the live 400 of T-ROW8B `row8g-route-1` (gemini-3.1-flash-lite): it names no request field.
GEMINI_NO_LOGPROBS = {
    "error": {"code": 400, "message": "Logprobs is not enabled for this model", "status": "INVALID_ARGUMENT"}
}
NO_LOGPROBS_ANSWER = lambda r: Reply(200, openai_reply(None, content=STRUCTURED_OK))  # noqa: E731


def _gemini_rig(rigs: Callable[..., Rig], root: Path, store: Storage, d: Double, **backend: Any) -> Rig:
    write_key(root, DUMMY_KEYS["cloud_gemini"], KEY)
    return rigs(
        root,
        store,
        urls={"cloud_gemini": d.url},
        scorer="cloud_gemini",
        budgets={"cloud_gemini": 10},
        tweak=tweak_backend("cloud_gemini", **backend),
    )


# ---- defect 1: a model that has no logprobs ----------------------------------------------------------------------------


def test_logprobs_probe_leaves_a_400_that_names_no_field_a_final_rejection(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    """The recorded defect: the provider's text names no field, so `probe` cannot read it (no rule on provider text)."""
    d = make_double(lambda r: Reply(400, GEMINI_NO_LOGPROBS))
    rig = _gemini_rig(rigs, root, posix_store, d, logprobs="probe")
    out = rig.one()
    assert isinstance(out.error, ProviderRejected) and d.count == 1  # one paid request, no fallback


def test_logprobs_unsupported_goes_straight_to_the_structured_answer_with_no_wasted_call(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(lambda r: Reply(200, gemini_reply(STRUCTURED_OK)))
    rig = _gemini_rig(rigs, root, posix_store, d, logprobs="unsupported")
    r = result_of(rig.one(req(0, fallback="Answer in JSON.")))
    assert d.count == 1 and rig.spent() == 1  # no probe call, no first-token call
    assert r.scoring_mode == "structured_answer" and r.structured is not None
    assert SCORING_FALLBACK in {w.code for w in r.warnings}
    body = d.received[0].json
    gen = body["generationConfig"]
    assert "responseLogprobs" not in gen and "logprobs" not in gen  # no logprobs field was asked for
    assert gen["maxOutputTokens"] == rig.backend.structured_max_tokens
    assert "Answer in JSON." in body["contents"][0]["parts"][1]["text"]  # the caller's fallback prompt


@pytest.mark.parametrize("probe", [True, False])
def test_logprobs_unsupported_needs_no_capability_probe_to_skip_the_first_token_request(
    rigs: Callable[..., Rig],
    root: Path,
    posix_store: Storage,
    make_double: Callable[..., Double],
    probe: bool,
) -> None:
    d = make_double(NO_LOGPROBS_ANSWER)
    rig = main_rig(
        rigs,
        root,
        posix_store,
        d,
        tweak=tweak_backend("main", capability_probe=probe, logprobs="unsupported"),
    )
    r = result_of(rig.one())
    assert d.count == 1 and r.scoring_mode == "structured_answer" and "logprobs" not in d.received[0].json
    assert r.probe is probe  # the first request is the capability probe only when the profile asks for one


def test_logprobs_supported_refuses_a_response_without_logprobs_even_at_the_first_request(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    """`supported` is the user's statement: the mode never switches, not even at the capability probe."""
    d = make_double(lambda r: Reply(200, openai_reply(None, content="C")))
    rig = main_rig(rigs, root, posix_store, d, tweak=tweak_backend("main", logprobs="supported"))
    out = rig.one()
    assert isinstance(out.error, CapabilityMismatch) and out.sent is True and d.count == 1


def test_logprobs_probe_still_falls_back_at_its_probe_request(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(NO_LOGPROBS_ANSWER)
    d.script.append(Reply(200, openai_reply(None, content="C")))
    rig = main_rig(rigs, root, posix_store, d, tweak=tweak_backend("main", logprobs="probe"))
    r = result_of(rig.one(req(0, fallback="Answer in JSON.")))
    assert d.count == 2 and r.scoring_mode == "structured_answer" and r.probe is True


def test_logprobs_value_is_part_of_the_probe_record_key(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    """A stored probe of `probe` is never read under `unsupported` or `supported`."""
    d = make_double(NO_LOGPROBS_ANSWER)
    shapes = set()
    for value in LOGPROBS_SUPPORT:
        rig = main_rig(rigs, root, posix_store, d, tweak=tweak_backend("main", logprobs=value))
        shapes.add(rig.client._shape(rig.settings.roles["scorer"], rig.backend))  # noqa: SLF001
    assert len(shapes) == 3


# ---- defect 3: one token limit for every structured request ----------------------------------------------------------


def test_a_direct_structured_answer_role_sends_the_backends_structured_limit(
    rigs: Callable[..., Rig], root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    def tweak(data: dict[str, Any]) -> None:
        role = data["vlm"]["roles"]["scorer"]
        role["mode"], role["max_tokens"] = "structured_answer", 1
        role["output"]["format"] = "json_schema"
        data["vlm"]["backends"]["main"]["structured_max_tokens"] = 321  # a non-default value

    d = make_double(NO_LOGPROBS_ANSWER)
    rig = main_rig(rigs, root, posix_store, d, tweak=tweak)
    r = result_of(rig.one())
    assert r.scoring_mode == "structured_answer" and d.received[0].json["max_tokens"] == 321


@pytest.mark.parametrize("limit", [2, 512])
def test_a_structured_answer_role_cannot_hold_a_limit_that_would_be_ignored(root: Path, limit: int) -> None:
    def tweak(data: dict[str, Any]) -> None:
        role = data["vlm"]["roles"]["scorer"]
        role["mode"], role["max_tokens"] = "structured_answer", limit
        role["output"]["format"] = "json_schema"

    with pytest.raises(ProfileError):  # the profile schema refuses it at load
        make_profile(root, tweak=tweak)
    cfg = dict_config(root)  # the settings loader refuses it as well (a config that skipped the profile)
    cfg.set("vlm.roles.scorer.mode", "structured_answer").set("vlm.roles.scorer.max_tokens", limit)
    cfg.set("vlm.roles.scorer.output.format", "json_schema")
    with pytest.raises(VlmConfigError, match="structured_max_tokens"):
        VlmSettings.from_config(cfg, root, ("scorer",))


# ---- fix round 1: a generate role on an `unsupported` backend, and the construction-time build -------------------------


def test_a_generate_role_cannot_ask_for_logprobs_on_an_unsupported_backend_settings(root: Path) -> None:
    cfg = dict_config(root)
    cfg.set("vlm.backends.main.logprobs", "unsupported").set("vlm.roles.teacher.logprobs.enabled", True)
    with pytest.raises(VlmConfigError, match=r"vlm\.roles\.teacher\.logprobs\.enabled.*unsupported"):
        VlmSettings.from_config(cfg, root, ("teacher",))
    cfg.set(
        "vlm.roles.teacher.logprobs.enabled", False
    )  # the same backend with no logprobs asked for is fine
    assert VlmSettings.from_config(cfg, root, ("teacher",)).roles["teacher"].logprobs["enabled"] is False
    cfg.set("vlm.backends.main.logprobs", "supported").set("vlm.roles.teacher.logprobs.enabled", True)
    assert VlmSettings.from_config(cfg, root, ("teacher",)).roles["teacher"].logprobs["enabled"] is True


def test_a_generate_role_cannot_ask_for_logprobs_on_an_unsupported_backend_profile(root: Path) -> None:
    def tweak(data: dict[str, Any], backend_value: str) -> None:
        data["vlm"]["backends"]["main"]["logprobs"] = backend_value
        data["vlm"]["roles"]["teacher"]["logprobs"]["enabled"] = True

    with pytest.raises(ProfileError) as err:
        make_profile(root, tweak=lambda d: tweak(d, "unsupported"))
    assert any(p.path == "vlm.roles.teacher.logprobs.enabled" for p in err.value.problems)
    make_profile(root, tweak=lambda d: tweak(d, "supported"))  # accepted: the model returns them


@pytest.mark.parametrize(
    ("provider_backend", "adapter_class"),
    [("main", OpenAICompatibleAdapter), ("cloud_claude", AnthropicAdapter)],
)
def test_the_construction_time_build_is_the_request_the_role_sends_first(
    rigs: Callable[..., Rig],
    root: Path,
    posix_store: Storage,
    make_double: Callable[..., Double],
    monkeypatch: pytest.MonkeyPatch,
    provider_backend: str,
    adapter_class: type,
) -> None:
    """A first-token role on an `unsupported` backend starts on the structured answer, so that is what the dry build
    at construction checks (a conflicting `extra_body` is then refused before any counted call). Labelled spy."""
    seen: list[Any] = []
    real = adapter_class.build

    def spy(self: Any, inp: Any) -> Any:
        seen.append(inp)
        return real(self, inp)

    monkeypatch.setattr(adapter_class, "build", spy)
    write_key(root, DUMMY_KEYS["cloud_claude"], KEY)
    d = make_double(NO_LOGPROBS_ANSWER)
    rigs(
        root,
        posix_store,
        urls={provider_backend: d.url},
        scorer=provider_backend,
        budgets={provider_backend: 5},
        tweak=tweak_backend(provider_backend, logprobs="unsupported"),
    )
    assert d.count == 0 and len(seen) == 1  # nothing was sent
    inp = seen[0]
    assert inp.effective_mode == "structured_answer" and inp.output_format == "json_schema"
    assert inp.logprobs_requested is False and inp.schema is not None
    backend = inp.backend
    assert inp.max_tokens == backend.structured_max_tokens


def test_the_construction_time_build_of_a_supported_first_token_role_stays_first_token(
    rigs: Callable[..., Rig],
    root: Path,
    posix_store: Storage,
    make_double: Callable[..., Double],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[Any] = []
    real = OpenAICompatibleAdapter.build

    def spy(self: Any, inp: Any) -> Any:
        seen.append(inp)
        return real(self, inp)

    monkeypatch.setattr(OpenAICompatibleAdapter, "build", spy)
    main_rig(
        rigs,
        root,
        posix_store,
        make_double(NO_LOGPROBS_ANSWER),
        tweak=tweak_backend("main", logprobs="probe"),
    )
    assert (
        len(seen) == 1
        and seen[0].effective_mode == "score_first_token"
        and seen[0].logprobs_requested is True
    )


# ---- the profile value: override and refusal ---------------------------------------------------------------------------


@pytest.mark.parametrize("value", LOGPROBS_SUPPORT)
def test_logprobs_value_reaches_the_settings(root: Path, value: str) -> None:
    cfg = dict_config(root)
    cfg.set("vlm.backends.main.logprobs", value)
    assert VlmSettings.from_config(cfg, root, ("scorer",)).backends["main"].logprobs == value


@pytest.mark.parametrize("bad", ["maybe", "", "Supported", None, True, 1, ["probe"]])
def test_logprobs_a_missing_or_unknown_value_is_refused(root: Path, bad: Any) -> None:
    cfg: DictConfig = dict_config(root)
    cfg.set("vlm.backends.main.logprobs", bad)
    with pytest.raises(VlmConfigError, match="vlm.backends.main.logprobs"):
        VlmSettings.from_config(cfg, root, ("scorer",))
    cfg.delete("vlm.backends.main.logprobs")
    with pytest.raises(VlmConfigError, match="logprobs: missing"):
        VlmSettings.from_config(cfg, root, ("scorer",))


@pytest.mark.parametrize("value", ["supported", "probe"])
def test_logprobs_an_anthropic_backend_must_be_unsupported(root: Path, value: str) -> None:
    cfg = dict_config(root, scorer="cloud_claude")  # settings are built for the backends the named roles use
    cfg.set("vlm.backends.cloud_claude.logprobs", value)
    with pytest.raises(VlmConfigError, match="no token logprobs"):
        VlmSettings.from_config(cfg, root, ("scorer",))
    with pytest.raises(ProfileError):  # the profile rule says the same
        make_profile(root, tweak=lambda d: d["vlm"]["backends"]["cloud_claude"].update(logprobs=value))


def test_logprobs_probe_needs_the_capability_probe(root: Path) -> None:
    cfg = dict_config(root)
    cfg.set("vlm.backends.main.logprobs", "probe").set("vlm.backends.main.capability_probe", False)
    with pytest.raises(VlmConfigError, match="needs vlm.backends.main.capability_probe true"):
        VlmSettings.from_config(cfg, root, ("scorer",))
    with pytest.raises(ProfileError):
        make_profile(
            root,
            tweak=lambda d: d["vlm"]["backends"]["main"].update(logprobs="probe", capability_probe=False),
        )


@given(st.text())
def test_logprobs_property_only_the_three_names_are_accepted(text: str) -> None:
    cfg = DictConfig({"x": text})
    if text in LOGPROBS_SUPPORT:
        assert _choice(cfg, "x", LOGPROBS_SUPPORT) == text
    else:
        with pytest.raises(VlmConfigError):
            _choice(cfg, "x", LOGPROBS_SUPPORT)


# ---- defect 2: the usage counts ----------------------------------------------------------------------------------------


def test_usage_anthropic_reads_its_documented_fields() -> None:
    doc = anthropic_reply("x")
    doc["usage"] = {
        "input_tokens": 12,
        "output_tokens": 9,
        "output_tokens_details": {"thinking_tokens": 4},
        "cache_read_input_tokens": 99,  # not stored
    }
    t = AnthropicAdapter().parse(doc).tokens
    assert (t.input, t.output, t.thinking) == (12, 9, 4)
    doc["usage"] = {"input_tokens": 12, "output_tokens": 9}  # no details object: thinking stays null
    t = AnthropicAdapter().parse(doc).tokens
    assert (t.input, t.output, t.thinking) == (12, 9, None)


def test_usage_gemini_reads_its_documented_fields_and_a_block_without_candidates() -> None:
    doc = gemini_reply("x")
    doc["usageMetadata"] = {
        "promptTokenCount": 20,
        "candidatesTokenCount": 3,
        "thoughtsTokenCount": 7,
        "totalTokenCount": 30,
    }
    t = GeminiAdapter().parse(doc).tokens
    assert (t.input, t.output, t.thinking) == (20, 3, 7)  # verbatim: output does not hold the thoughts here
    blocked = {"promptFeedback": {"blockReason": "SAFETY"}, "usageMetadata": {"promptTokenCount": 8}}
    t = GeminiAdapter().parse(blocked).tokens
    assert (t.input, t.output, t.thinking) == (8, None, None)


def test_usage_openai_style_reads_its_documented_fields() -> None:
    doc = openai_reply(None, content="x")
    doc["usage"] = {
        "prompt_tokens": 7,
        "completion_tokens": 5,
        "total_tokens": 12,
        "completion_tokens_details": {"reasoning_tokens": 2},
    }
    t = OpenAICompatibleAdapter().parse(doc).tokens
    assert (t.input, t.output, t.thinking) == (7, 5, 2)
    del doc["usage"]
    t = OpenAICompatibleAdapter().parse(doc).tokens
    assert (t.input, t.output, t.thinking) == (None, None, None)


@pytest.mark.parametrize("bad", [True, False, 1.5, -1, "7", None, [7], {"n": 7}])
def test_usage_a_value_that_is_not_a_count_is_null(bad: Any) -> None:
    doc = openai_reply(None, content="x")
    doc["usage"] = {"prompt_tokens": bad, "completion_tokens": bad, "completion_tokens_details": bad}
    t = OpenAICompatibleAdapter().parse(doc).tokens
    assert (t.input, t.output, t.thinking) == (None, None, None)


@given(
    st.one_of(
        st.integers(),
        st.booleans(),
        st.floats(allow_nan=True),
        st.text(),
        st.none(),
        st.lists(st.integers()),
        st.dictionaries(st.text(), st.integers()),
    )
)
def test_usage_property_a_count_is_a_non_negative_int_or_null(value: Any) -> None:
    got = count_of(value)
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        assert got == value and type(got) is int
    else:
        assert got is None
    assert count_at({"a": {"b": value}}, "a", "b") == got
    assert count_at(value, "a") is None or isinstance(value, dict)


def test_usage_lands_in_the_answer_store_and_a_v2_shard_is_never_read(
    root: Path, posix_store: Storage, make_double: Callable[..., Double]
) -> None:
    d = make_double(OK)
    s = settings_for(root, posix_store, d)
    run_adjudication(posix_store, s, S7Inputs(uncertain(1)))
    store = AnswerStore(posix_store)
    store.load()
    (answer,) = store.answers.values()
    assert answer.status == "ok"
    assert (answer.usage_input_tokens, answer.usage_output_tokens, answer.usage_thinking_tokens) == (
        7,
        1,
        None,
    )

    # a shard another layout wrote stays unread, and the numbering moves past it (resume after the bump)
    with posix_store.shard_writer(STAGE, shard_id_for(STAGE, "1"), "vlm_answers.v2", "old") as writer:
        writer.write_parquet(ANSWERS_FILE, answers_table([Answer("old-key", "ok", 1)]))
    again = AnswerStore(posix_store)
    again.load()
    assert "old-key" not in again.answers and again.next_shard == 2


def test_usage_is_null_when_the_provider_sent_none_and_counted_for_a_failed_answer() -> None:
    a = Answer("k", "failed", 1, reason="REQUEST_REJECTED")
    assert (a.usage_input_tokens, a.usage_output_tokens, a.usage_thinking_tokens) == (None, None, None)
    row = answers_table([a]).to_pylist()[0]
    assert row["usage_input_tokens"] is None and row["usage_thinking_tokens"] is None
